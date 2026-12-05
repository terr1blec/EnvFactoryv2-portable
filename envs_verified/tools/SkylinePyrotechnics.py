"""Skyline Pyrotechnics show-control console for the 2026 Longview Lake display.

Local state model plus the public tools for the display supervisor: permit and
site-use submissions, imports of fire-marshal / parks / supplier wires, product
orders, magazine custody, setup records and the post-display report.
"""

from __future__ import annotations

import functools
import inspect
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata normally present
    from zoneinfo import ZoneInfo

    _CHICAGO_TZ: Optional["ZoneInfo"] = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO_TZ = None


# --------------------------------------------------------------------------- #
# Shared reference constants
# --------------------------------------------------------------------------- #

SHOW_ID = "SHW-GV-2026-0704"
SITE_ID = "SITE-LLP-04"
DISPLAY_DATE = "2026-07-04"
SETUP_START = "2026-07-03T20:00:00Z"
TEARDOWN_END = "2026-07-05T04:00:00Z"
OPENING_TIME = "2026-06-22T14:00:00+00:00"
MAGAZINE_ID = "MAG-SKY-02"
DISPLAY_COMPANY = "Skyline Pyrotechnics"
DISPLAY_LICENSE = "MO-PYRO-2026-0142"
LEAD_OPERATOR = "Marisol Vega"
LEAD_OPERATOR_LICENSE = "PYRO-MO-4471"
DISPLAY_NAME = "Grandview Independence Day Display 2026"
STAGING_AREA_CODE = "NORTH-LAWN"
ACCESS_CODES = ("GATE-3", "HYDRANT-N2", "TEMP-FENCE-24")
AERIAL_ITEM_CODES = ("SHELL-8-BROCADE", "SHELL-6-PEONY")
GROUND_ITEM_CODES = ("CAKE-25S",)

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
OptionalDateTimeStr = Optional[DateTimeStr]


# --------------------------------------------------------------------------- #
# Small validation helpers
# --------------------------------------------------------------------------- #


class _Refusal(Exception):
    """Internal control-flow exception carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def response(self) -> dict:
        payload: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            payload["field"] = self.field
        return {"error": payload, "success": False}


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, str] = {"code": code, "message": message}
    if field:
        payload["field"] = field
    return {"error": payload, "success": False}


def _guarded(fn):
    """Turn internal refusals / validation failures into native error envelopes."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _Refusal as exc:
            return exc.response()
        except ValidationError as exc:
            parts = []
            for err in exc.errors():
                loc = ".".join(str(p) for p in err.get("loc", ()))
                parts.append(f"{loc}: {err.get('msg')}")
            return _error("INVALID_ARGUMENT", "Invalid record: " + "; ".join(parts))
        except ValueError as exc:
            return _error("INVALID_ARGUMENT", str(exc))
        except (TypeError, KeyError) as exc:
            return _error("INVALID_ARGUMENT", str(exc))

    try:
        wrapper.__signature__ = inspect.signature(fn)
    except (TypeError, ValueError):  # pragma: no cover - never expected
        pass
    return wrapper


def _dec(value) -> Decimal:
    """Decimal pounds from a JSON number or decimal text, at 2dp HALF_UP."""
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _safe_dec(value, label: str) -> Decimal:
    try:
        return _dec(value)
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError(f"{label} must be a decimal number; received {value!r}")


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 instant string; received {value!r}.",
            field,
        )
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text[-1] in ("Z", "z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a timezone-aware ISO 8601 instant such as 2026-07-05T02:10:00Z; received {value!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be timezone-aware (include Z or a UTC offset); received {value!r}.",
            field,
        )
    return parsed


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a calendar date in YYYY-MM-DD form (America/Chicago); received {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} is not a real calendar date; received {value!r}.",
            field,
        )


def _require_str(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string; received {value!r}.", field)
    if not allow_empty and not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value if allow_empty else value.strip()


def _require_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer; received {value!r}.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}; received {value}.", field)
    if maximum is not None and value > maximum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at most {maximum}; received {value}.", field)
    return value


def _require_number(value, field: str, minimum: Optional[Decimal] = None) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number; received {value!r}.", field)
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be finite; received {value!r}.", field)
    try:
        parsed = _dec(value)
    except (InvalidOperation, ValueError):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a decimal number; received {value!r}.", field)
    if minimum is not None and parsed < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}; received {parsed}.", field)
    return parsed


def _require_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list) or any(not isinstance(item, str) for item in value):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an array of strings (empty allowed).", field)
    return list(value)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _chicago_date(dt: datetime) -> date:
    if _CHICAGO_TZ is not None:
        return dt.astimezone(_CHICAGO_TZ).date()
    year = dt.year
    start = datetime.combine(_nth_sunday(year, 3, 2), dtime(8, 0), tzinfo=timezone.utc)
    end = datetime.combine(_nth_sunday(year, 11, 1), dtime(7, 0), tzinfo=timezone.utc)
    utc_dt = dt.astimezone(timezone.utc)
    offset = timedelta(hours=5) if start <= utc_dt < end else timedelta(hours=6)
    return (utc_dt - offset).date()


def _rec_key(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


def _next_sequence_id(current: int, prefix: str, taken: set[str]) -> Tuple[str, int]:
    sequence = current
    while True:
        sequence += 1
        candidate = f"{prefix}{sequence:04d}"
        if candidate not in taken:
            return candidate, sequence


# --------------------------------------------------------------------------- #
# Reference data
# --------------------------------------------------------------------------- #


class ItemReference(BaseModel):
    item_code: str = Field(description="Shared item code (Bluestem and Skyline).")
    description: str = Field(description="Shared item description.")
    hazard_class: Literal["1.3G"] = Field(default="1.3G", description="Hazard class; 1.3G for every shared item.")
    unit: Literal["each"] = Field(default="each", description="Unit of measure; each.")
    unit_new_lb: float = Field(description="Net explosive weight in pounds per unit (decimal lb).")


ITEM_REFERENCE: Dict[str, ItemReference] = {
    "SHELL-8-BROCADE": ItemReference(
        item_code="SHELL-8-BROCADE",
        description="8 in brocade aerial shell",
        unit_new_lb=4.25,
    ),
    "SHELL-6-PEONY": ItemReference(
        item_code="SHELL-6-PEONY",
        description="6 in peony aerial shell",
        unit_new_lb=2.10,
    ),
    "CAKE-25S": ItemReference(
        item_code="CAKE-25S",
        description="25-shot cake",
        unit_new_lb=0.85,
    ),
}


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #


class Show(BaseModel):
    show_id: str = Field(default=SHOW_ID, description="SHW-GV-2026-0704; shared show identity.")
    display_name: str = Field(default=DISPLAY_NAME, description="Grandview Independence Day Display 2026.")
    site_id: str = Field(default=SITE_ID, description="SITE-LLP-04; Longview Lake Park, North Lawn and Boat Ramp 4.")
    display_date: str = Field(default=DISPLAY_DATE, description="2026-07-04; America/Chicago calendar date (YYYY-MM-DD).")
    setup_start_at: str = Field(default=SETUP_START, description="2026-07-03T20:00:00Z; start of on-site setup (instant).")
    teardown_end_at: str = Field(default=TEARDOWN_END, description="2026-07-05T04:00:00Z; end of teardown (instant).")
    display_company: str = Field(default=DISPLAY_COMPANY, description="Skyline Pyrotechnics.")
    display_license: str = Field(default=DISPLAY_LICENSE, description="MO-PYRO-2026-0142; Skyline's state fireworks license.")
    lead_operator: str = Field(default=LEAD_OPERATOR, description="Marisol Vega; licensed on-site display operator.")
    lead_operator_license: str = Field(default=LEAD_OPERATOR_LICENSE, description="PYRO-MO-4471; lead operator's license.")


class PermitApplication(BaseModel):
    application_id: str = Field(description="Permit application business ID, e.g. PYR-2026-0031.")
    application_version: int = Field(ge=1, description="Positive integer version; highest version is current.")
    show_id: str = Field(description="SHW-GV-2026-0704, copied from the show plan.")
    site_id: str = Field(description="SITE-LLP-04, copied from the show plan.")
    display_company: str = Field(description="Skyline Pyrotechnics, copied from the show plan.")
    display_license: str = Field(description="MO-PYRO-2026-0142, copied from the show plan.")
    display_date: str = Field(description="2026-07-04; America/Chicago calendar date.")
    setup_start_at: str = Field(description="Setup start instant, copied from the show plan.")
    teardown_end_at: str = Field(description="Teardown end instant, copied from the show plan.")
    fallout_radius_ft: int = Field(ge=1, description="Requested closed fallout-zone radius from the launch area, in feet.")
    aerial_shell_count: int = Field(ge=0, description="Number of aerial shells requested.")
    ground_device_count: int = Field(ge=0, description="Number of ground devices requested.")
    largest_shell_in: int = Field(ge=1, description="Largest aerial shell diameter in inches.")
    net_explosive_weight_lb: float = Field(ge=0, description="Net explosive weight in decimal pounds.")
    lead_operator: str = Field(description="Marisol Vega, copied from the show plan.")
    lead_operator_license: str = Field(description="PYRO-MO-4471, copied from the show plan.")
    submitted_at: Optional[str] = Field(default=None, description="Instant submitted; null for DRAFT, retained on WITHDRAWN.")
    status: Literal["DRAFT", "SUBMITTED", "WITHDRAWN"] = Field(
        default="DRAFT", description="DRAFT (unsent), SUBMITTED, or WITHDRAWN (terminal for that version)."
    )

    @model_validator(mode="after")
    def check_submission_stamp(self):
        if self.status == "DRAFT" and self.submitted_at is not None:
            raise ValueError("submitted_at must be null while status is DRAFT")
        if self.status in ("SUBMITTED", "WITHDRAWN") and self.submitted_at is None:
            raise ValueError("submitted_at is required for SUBMITTED and WITHDRAWN versions")
        return self


class PermitDecision(BaseModel):
    decision_id: str = Field(description="Fire-marshal decision business ID.")
    decision_version: int = Field(ge=1, description="Positive integer; later versions supersede earlier ones.")
    application_id: str = Field(description="Exact Skyline permit application ID this decision names.")
    application_version: int = Field(ge=1, description="Exact application version this decision authorizes.")
    show_id: str = Field(description="Show ID carried verbatim from the marshal wire.")
    site_id: str = Field(description="Site ID carried verbatim from the marshal wire.")
    decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"] = Field(description="Marshal decision enum.")
    conditions: List[str] = Field(default_factory=list, description="Array of condition strings; empty allowed.")
    effective_from: Optional[str] = Field(default=None, description="Effective instant for APPROVED/CONDITIONAL; null otherwise.")
    effective_until: Optional[str] = Field(default=None, description="Expiry instant for APPROVED/CONDITIONAL; null otherwise.")
    decided_at: str = Field(description="Instant the marshal decided.")
    decision_note: str = Field(default="", description="Free-text note; empty allowed.")
    status: Literal["ISSUED"] = Field(default="ISSUED", description="ISSUED.")

    @model_validator(mode="after")
    def check_effective_window(self):
        if self.decision in ("APPROVED", "CONDITIONAL"):
            if self.effective_from is None or self.effective_until is None:
                raise ValueError("effective_from and effective_until are required for APPROVED/CONDITIONAL decisions")
        elif self.effective_from is not None or self.effective_until is not None:
            raise ValueError("effective_from and effective_until must be null for DENIED/REVOKED decisions")
        return self


class SiteUseRequest(BaseModel):
    request_id: str = Field(description="Site-use request business ID, e.g. SUA-2026-0022.")
    request_version: int = Field(ge=1, description="Positive integer version; highest version is current.")
    show_id: str = Field(description="SHW-GV-2026-0704, copied from the show plan.")
    site_id: str = Field(description="SITE-LLP-04, copied from the show plan.")
    display_date: str = Field(description="2026-07-04; America/Chicago calendar date.")
    setup_start_at: str = Field(description="Setup start instant, copied from the show plan.")
    teardown_end_at: str = Field(description="Teardown end instant, copied from the show plan.")
    staging_area_code: Literal["NORTH-LAWN"] = Field(default=STAGING_AREA_CODE, description="Staging area code; NORTH-LAWN.")
    access_needs: List[str] = Field(default_factory=list, description="Access codes needed; empty allowed.")
    submitted_at: Optional[str] = Field(default=None, description="Instant submitted; null for DRAFT, retained on WITHDRAWN.")
    status: Literal["DRAFT", "SUBMITTED", "WITHDRAWN"] = Field(
        default="DRAFT", description="DRAFT (unsent), SUBMITTED, or WITHDRAWN (terminal for that version)."
    )

    @model_validator(mode="after")
    def check_submission_stamp(self):
        if self.status == "DRAFT" and self.submitted_at is not None:
            raise ValueError("submitted_at must be null while status is DRAFT")
        if self.status in ("SUBMITTED", "WITHDRAWN") and self.submitted_at is None:
            raise ValueError("submitted_at is required for SUBMITTED and WITHDRAWN versions")
        for code in self.access_needs:
            if code not in ACCESS_CODES:
                raise ValueError(f"access_needs entry {code!r} must be one of {list(ACCESS_CODES)}")
        return self


class SiteAuthorization(BaseModel):
    authorization_id: str = Field(description="Longview Parks authorization business ID.")
    authorization_version: int = Field(ge=1, description="Positive integer; later versions supersede earlier ones.")
    request_id: str = Field(description="Exact Skyline site-use request ID this authorization names.")
    request_version: int = Field(ge=1, description="Exact site-use request version this authorization names.")
    show_id: str = Field(description="Show ID carried verbatim from the parks wire.")
    site_id: str = Field(description="Site ID carried verbatim from the parks wire.")
    decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"] = Field(description="Parks decision enum.")
    conditions: List[str] = Field(default_factory=list, description="Array of condition strings; empty allowed.")
    access_window_start: Optional[str] = Field(default=None, description="Access-window start for APPROVED/CONDITIONAL; null otherwise.")
    access_window_end: Optional[str] = Field(default=None, description="Access-window end for APPROVED/CONDITIONAL; null otherwise.")
    decided_at: str = Field(description="Instant Longview Parks decided.")
    decision_note: str = Field(default="", description="Free-text note; empty allowed.")
    status: Literal["ISSUED"] = Field(default="ISSUED", description="ISSUED.")

    @model_validator(mode="after")
    def check_access_window(self):
        if self.decision in ("APPROVED", "CONDITIONAL"):
            if self.access_window_start is None or self.access_window_end is None:
                raise ValueError("access_window_start and access_window_end are required for APPROVED/CONDITIONAL authorizations")
        elif self.access_window_start is not None or self.access_window_end is not None:
            raise ValueError("access_window_start and access_window_end must be null for DENIED/REVOKED authorizations")
        return self


class ProductOrderLine(BaseModel):
    item_code: str = Field(description="Shared item code from the product reference.")
    quantity: int = Field(ge=1, description="Positive integer quantity in units of 'each'.")
    unit: Literal["each"] = Field(default="each", description="Unit of measure; each.")
    hazard_class: Literal["1.3G"] = Field(default="1.3G", description="Hazard class; 1.3G.")
    unit_new_lb: float = Field(description="Net explosive weight per unit in decimal pounds, from the shared item reference.")


class ProductOrder(BaseModel):
    order_id: str = Field(description="Product order business ID, e.g. ORD-2026-0451.")
    order_version: int = Field(ge=1, description="Positive integer version; highest version is current.")
    show_id: str = Field(description="SHW-GV-2026-0704, copied from the show plan.")
    delivery_site_id: str = Field(description="SITE-LLP-04, copied from the show plan.")
    magazine_id: str = Field(default=MAGAZINE_ID, description="MAG-SKY-02.")
    requested_delivery_date: str = Field(description="Requested delivery date, YYYY-MM-DD in America/Chicago.")
    lines: List[ProductOrderLine] = Field(default_factory=list, description="Non-empty array of product lines.")
    total_net_explosive_weight_lb: float = Field(ge=0, description="Decimal sum of quantity x unit_new_lb.")
    ordered_at: Optional[str] = Field(default=None, description="Instant submitted; null for DRAFT, retained on CANCELLED.")
    status: Literal["DRAFT", "SUBMITTED", "CANCELLED"] = Field(
        default="DRAFT", description="DRAFT (unsent), SUBMITTED, or CANCELLED (terminal for that version)."
    )

    @model_validator(mode="after")
    def check_lines_and_total(self):
        if not self.lines:
            raise ValueError("lines must contain at least one product line")
        total = Decimal("0.00")
        for line in self.lines:
            total += _dec(line.unit_new_lb) * line.quantity
        if _dec(self.total_net_explosive_weight_lb) != total:
            raise ValueError(
                f"total_net_explosive_weight_lb must equal the sum of quantity x unit_new_lb ({total})"
            )
        if self.status == "DRAFT" and self.ordered_at is not None:
            raise ValueError("ordered_at must be null while status is DRAFT")
        if self.status in ("SUBMITTED", "CANCELLED") and self.ordered_at is None:
            raise ValueError("ordered_at is required for SUBMITTED and CANCELLED versions")
        return self


class ShipmentLine(BaseModel):
    item_code: str = Field(description="Shared item code shipped.")
    lot_id: str = Field(description="Supplier lot identifier assigned by Bluestem.")
    quantity: int = Field(ge=1, description="Positive integer quantity in units of 'each'.")
    unit: Literal["each"] = Field(default="each", description="Unit of measure; each.")
    hazard_class: Literal["1.3G"] = Field(default="1.3G", description="Hazard class; 1.3G.")
    line_new_lb: float = Field(description="Supplier-declared net explosive weight total for this line, decimal pounds.")


class ShipmentConfirmation(BaseModel):
    shipment_id: str = Field(description="Bluestem shipment business ID.")
    shipment_version: int = Field(ge=1, description="Positive integer; later versions supersede earlier ones.")
    order_id: str = Field(description="Exact Skyline order ID this shipment fulfils.")
    order_version: int = Field(ge=1, description="Exact order version this shipment names.")
    show_id: str = Field(description="Show ID carried verbatim from the supplier wire.")
    delivery_site_id: str = Field(description="Delivery site ID carried verbatim from the supplier wire.")
    magazine_id: str = Field(default=MAGAZINE_ID, description="MAG-SKY-02.")
    carrier_name: str = Field(description="Carrier name carried verbatim.")
    vehicle_id: str = Field(description="Vehicle ID carried verbatim.")
    seal_number: str = Field(description="Seal number carried verbatim.")
    ship_date: str = Field(description="Ship date, YYYY-MM-DD in America/Chicago.")
    lines: List[ShipmentLine] = Field(default_factory=list, description="SHIPPED: non-empty lot lines; VOID: empty array.")
    total_net_explosive_weight_lb: float = Field(ge=0, description="Sum of line_new_lb for SHIPPED; 0.0 for VOID.")
    confirmed_at: str = Field(description="Instant Bluestem confirmed the shipment.")
    status: Literal["SHIPPED", "VOID"] = Field(description="SHIPPED or VOID.")

    @model_validator(mode="after")
    def check_shipment_shape(self):
        total = Decimal("0.00")
        for line in self.lines:
            total += _dec(line.line_new_lb)
        if self.status == "SHIPPED":
            if not self.lines:
                raise ValueError("a SHIPPED confirmation requires at least one line")
            if _dec(self.total_net_explosive_weight_lb) != total:
                raise ValueError(f"total_net_explosive_weight_lb must equal the sum of line_new_lb ({total})")
        else:
            if self.lines:
                raise ValueError("a VOID confirmation must carry an empty lines array")
            if _dec(self.total_net_explosive_weight_lb) != Decimal("0.00"):
                raise ValueError("a VOID confirmation must carry total_net_explosive_weight_lb 0.0")
        return self


class MovementLine(BaseModel):
    item_code: str = Field(description="Shared item code moved.")
    lot_id: str = Field(description="Supplier lot identifier.")
    quantity: Optional[int] = Field(default=None, ge=1, description="RECEIPT only: quantity received.")
    unit: Optional[Literal["each"]] = Field(default=None, description="RECEIPT only: unit of measure.")
    hazard_class: Optional[Literal["1.3G"]] = Field(default=None, description="RECEIPT only: hazard class.")
    fired_quantity: Optional[int] = Field(default=None, ge=0, description="CONSUMPTION only: devices fired.")
    misfire_quantity: Optional[int] = Field(default=None, ge=0, description="CONSUMPTION only: devices misfired.")
    dud_recovered_quantity: Optional[int] = Field(default=None, ge=0, description="CONSUMPTION only: duds recovered.")
    unfired_returned_quantity: Optional[int] = Field(default=None, ge=0, description="CONSUMPTION only: unfired devices returned.")


class MagazineMovement(BaseModel):
    movement_id: str = Field(description="Local movement ID, e.g. MM-2026-0001.")
    movement_type: Literal["RECEIPT", "CONSUMPTION"] = Field(description="RECEIPT (custody in) or CONSUMPTION (display use).")
    status: Literal["RECORDED", "VOID"] = Field(default="RECORDED", description="RECORDED or VOID.")
    magazine_id: str = Field(default=MAGAZINE_ID, description="MAG-SKY-02.")
    show_id: str = Field(default=SHOW_ID, description="SHW-GV-2026-0704.")
    shipment_id: Optional[str] = Field(default=None, description="Shipment business ID for a RECEIPT; null for CONSUMPTION.")
    shipment_version: Optional[int] = Field(default=None, description="Shipment version for a RECEIPT; null for CONSUMPTION.")
    order_id: Optional[str] = Field(default=None, description="Order business ID for a RECEIPT; null for CONSUMPTION.")
    order_version: Optional[int] = Field(default=None, description="Order version for a RECEIPT; null for CONSUMPTION.")
    received_at: Optional[str] = Field(default=None, description="Actual receipt instant for a RECEIPT; null for CONSUMPTION.")
    recorded_at: str = Field(description="Instant the movement record was created.")
    receiving_operator: Optional[str] = Field(default=None, description="Receiving operator for a RECEIPT; null for CONSUMPTION.")
    lines: List[MovementLine] = Field(default_factory=list, description="Receipt quantities or consumption quantities per item/lot.")
    voided_at: Optional[str] = Field(default=None, description="Instant of voiding; null while RECORDED.")


class SetupRecord(BaseModel):
    setup_id: str = Field(description="Local setup record ID, e.g. SET-2026-0001.")
    show_id: str = Field(default=SHOW_ID, description="SHW-GV-2026-0704.")
    site_id: str = Field(default=SITE_ID, description="SITE-LLP-04.")
    setup_started_at: str = Field(description="Instant setup began.")
    setup_completed_at: str = Field(description="Instant setup completed.")
    recorded_at: str = Field(description="Instant the record was created.")
    status: Literal["READY", "VOID"] = Field(default="READY", description="READY or VOID.")
    voided_at: Optional[str] = Field(default=None, description="Instant of voiding; null while READY.")


class DisplayReport(BaseModel):
    report_id: str = Field(description="Display report business ID, e.g. PDR-2026-0031.")
    report_version: int = Field(ge=1, description="Positive integer; CORRECTED or VOID creates the next version.")
    show_id: str = Field(default=SHOW_ID, description="SHW-GV-2026-0704.")
    site_id: str = Field(default=SITE_ID, description="SITE-LLP-04.")
    permit_decision_id: str = Field(description="Exact received fire-marshal decision ID under which the display was conducted.")
    permit_decision_version: int = Field(ge=1, description="Exact received decision version.")
    display_date: str = Field(description="2026-07-04; America/Chicago calendar date.")
    first_shell_at: Optional[str] = Field(default=None, description="Instant of the first shell; null for VOID.")
    last_shell_at: Optional[str] = Field(default=None, description="Instant of the last shell; null for VOID.")
    aerial_shells_fired: int = Field(default=0, ge=0, description="Aerial shells fired; 0 for VOID.")
    ground_devices_fired: int = Field(default=0, ge=0, description="Ground devices fired; 0 for VOID.")
    misfire_count: int = Field(default=0, ge=0, description="Misfires; 0 for VOID.")
    duds_recovered: int = Field(default=0, ge=0, description="Duds recovered; 0 for VOID.")
    unfired_returned_count: int = Field(default=0, ge=0, description="Unfired devices returned; 0 for VOID.")
    site_sweep_completed_at: Optional[str] = Field(default=None, description="Instant the site sweep completed; null for VOID.")
    status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="FINAL, CORRECTED, or VOID.")

    @model_validator(mode="after")
    def check_report_shape(self):
        if self.status == "VOID":
            if any(v is not None for v in (self.first_shell_at, self.last_shell_at, self.site_sweep_completed_at)):
                raise ValueError("a VOID report must null first_shell_at, last_shell_at and site_sweep_completed_at")
            if any(
                v != 0
                for v in (
                    self.aerial_shells_fired,
                    self.ground_devices_fired,
                    self.misfire_count,
                    self.duds_recovered,
                    self.unfired_returned_count,
                )
            ):
                raise ValueError("a VOID report must zero all counts")
        else:
            if any(v is None for v in (self.first_shell_at, self.last_shell_at, self.site_sweep_completed_at)):
                raise ValueError("FINAL/CORRECTED reports require first_shell_at, last_shell_at and site_sweep_completed_at")
        return self


def _seed_permit_applications() -> Dict[str, PermitApplication]:
    record = PermitApplication(
        application_id="PYR-2026-0031",
        application_version=1,
        show_id=SHOW_ID,
        site_id=SITE_ID,
        display_company=DISPLAY_COMPANY,
        display_license=DISPLAY_LICENSE,
        display_date=DISPLAY_DATE,
        setup_start_at=SETUP_START,
        teardown_end_at=TEARDOWN_END,
        fallout_radius_ft=420,
        aerial_shell_count=60,
        ground_device_count=20,
        largest_shell_in=8,
        net_explosive_weight_lb=194.6,
        lead_operator=LEAD_OPERATOR,
        lead_operator_license=LEAD_OPERATOR_LICENSE,
        submitted_at="2026-06-19T20:15:00Z",
        status="SUBMITTED",
    )
    return {_rec_key(record.application_id, record.application_version): record}


def _seed_site_use_requests() -> Dict[str, SiteUseRequest]:
    record = SiteUseRequest(
        request_id="SUA-2026-0022",
        request_version=1,
        show_id=SHOW_ID,
        site_id=SITE_ID,
        display_date=DISPLAY_DATE,
        setup_start_at=SETUP_START,
        teardown_end_at=TEARDOWN_END,
        staging_area_code=STAGING_AREA_CODE,
        access_needs=["GATE-3", "HYDRANT-N2", "TEMP-FENCE-24"],
        submitted_at=None,
        status="DRAFT",
    )
    return {_rec_key(record.request_id, record.request_version): record}


class SkylinePyrotechnicsState(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Current instant, timezone-aware ISO 8601 (America/Chicago show clock).")
    show: Show = Field(default_factory=Show, description="Fixed show plan for SHW-GV-2026-0704.")
    permit_applications: Dict[str, PermitApplication] = Field(
        default_factory=_seed_permit_applications, description="Permit application versions keyed by application_id#version."
    )
    permit_decisions: Dict[str, PermitDecision] = Field(
        default_factory=dict, description="Received fire-marshal decision versions keyed by decision_id#version."
    )
    site_use_requests: Dict[str, SiteUseRequest] = Field(
        default_factory=_seed_site_use_requests, description="Site-use request versions keyed by request_id#version."
    )
    site_authorizations: Dict[str, SiteAuthorization] = Field(
        default_factory=dict, description="Received Longview Parks authorization versions keyed by authorization_id#version."
    )
    product_orders: Dict[str, ProductOrder] = Field(
        default_factory=dict, description="Product order versions keyed by order_id#version."
    )
    shipment_confirmations: Dict[str, ShipmentConfirmation] = Field(
        default_factory=dict, description="Received supplier shipment versions keyed by shipment_id#version."
    )
    magazine_movements: Dict[str, MagazineMovement] = Field(
        default_factory=dict, description="Magazine receipt and consumption movements keyed by movement_id."
    )
    setup_records: Dict[str, SetupRecord] = Field(
        default_factory=dict, description="Local setup records keyed by setup_id."
    )
    display_reports: Dict[str, DisplayReport] = Field(
        default_factory=dict, description="Display report versions keyed by report_id#version."
    )
    application_seq: int = Field(default=31, ge=0, description="Last allocated PYR-2026-NNNN number.")
    request_seq: int = Field(default=22, ge=0, description="Last allocated SUA-2026-NNNN number.")
    order_seq: int = Field(default=0, ge=0, description="Last allocated ORD-2026-NNNN number.")
    movement_seq: int = Field(default=0, ge=0, description="Last allocated MM-2026-NNNN number.")
    setup_seq: int = Field(default=0, ge=0, description="Last allocated SET-2026-NNNN number.")
    report_seq: int = Field(default=0, ge=0, description="Last allocated PDR-2026-NNNN number.")


# --------------------------------------------------------------------------- #
# Authoring policy + domain invariant hook
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/show",
        "/permit_applications",
        "/permit_decisions",
        "/site_use_requests",
        "/site_authorizations",
        "/product_orders",
        "/shipment_confirmations",
        "/magazine_movements",
        "/setup_records",
        "/display_reports",
        "/application_seq",
        "/request_seq",
        "/order_seq",
        "/movement_seq",
        "/setup_seq",
        "/report_seq",
    ],
    "advance": [],
    "protected": ["/current_time", "/show/show_id", "/show/display_date"],
    "collections": {
        "/magazine_movements": {"key": "movement_id", "counter": "/movement_seq"},
        "/setup_records": {"key": "setup_id", "counter": "/setup_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the Skyline show console."""
    show = after.get("show") or {}
    applications = after.get("permit_applications") or {}
    decisions = after.get("permit_decisions") or {}
    requests = after.get("site_use_requests") or {}
    authorizations = after.get("site_authorizations") or {}
    orders = after.get("product_orders") or {}
    shipments = after.get("shipment_confirmations") or {}
    movements = after.get("magazine_movements") or {}
    reports = after.get("display_reports") or {}

    for key, row in applications.items():
        for field_name in (
            "show_id",
            "site_id",
            "display_company",
            "display_license",
            "display_date",
            "setup_start_at",
            "teardown_end_at",
            "lead_operator",
            "lead_operator_license",
        ):
            if row.get(field_name) != show.get(field_name):
                raise ValueError(
                    f"permit_applications[{key}].{field_name} must copy show.{field_name} "
                    f"({show.get(field_name)!r}); got {row.get(field_name)!r}"
                )

    for key, row in requests.items():
        for field_name in ("show_id", "site_id", "display_date", "setup_start_at", "teardown_end_at"):
            if row.get(field_name) != show.get(field_name):
                raise ValueError(
                    f"site_use_requests[{key}].{field_name} must copy show.{field_name} "
                    f"({show.get(field_name)!r}); got {row.get(field_name)!r}"
                )
        for code in row.get("access_needs") or []:
            if code not in ACCESS_CODES:
                raise ValueError(f"site_use_requests[{key}].access_needs entry {code!r} must be one of {list(ACCESS_CODES)}")

    for key, row in decisions.items():
        if row.get("status") != "ISSUED":
            raise ValueError(f"permit_decisions[{key}].status {row.get('status')!r} must be 'ISSUED'")
        named = _rec_key(row.get("application_id") or "", row.get("application_version") or 0)
        if named not in applications:
            raise ValueError(
                f"permit_decisions[{key}] names application {row.get('application_id')} "
                f"v{row.get('application_version')} which does not exist in permit_applications"
            )

    for key, row in authorizations.items():
        if row.get("status") != "ISSUED":
            raise ValueError(f"site_authorizations[{key}].status {row.get('status')!r} must be 'ISSUED'")
        named = _rec_key(row.get("request_id") or "", row.get("request_version") or 0)
        if named not in requests:
            raise ValueError(
                f"site_authorizations[{key}] names request {row.get('request_id')} "
                f"v{row.get('request_version')} which does not exist in site_use_requests"
            )

    for key, row in orders.items():
        if row.get("show_id") != show.get("show_id") or row.get("delivery_site_id") != show.get("site_id"):
            raise ValueError(f"product_orders[{key}] must carry show_id {show.get('show_id')!r} and delivery_site_id {show.get('site_id')!r}")
        if row.get("magazine_id") != MAGAZINE_ID:
            raise ValueError(f"product_orders[{key}].magazine_id must be {MAGAZINE_ID!r}")
        lines = row.get("lines") or []
        if not lines:
            raise ValueError(f"product_orders[{key}].lines must contain at least one line")
        total = Decimal("0.00")
        for index, line in enumerate(lines):
            reference = ITEM_REFERENCE.get(line.get("item_code") or "")
            if reference is None:
                raise ValueError(
                    f"product_orders[{key}].lines[{index}].item_code {line.get('item_code')!r} must be one of {sorted(ITEM_REFERENCE)}"
                )
            if line.get("unit") != reference.unit or line.get("hazard_class") != reference.hazard_class:
                raise ValueError(
                    f"product_orders[{key}].lines[{index}] must use unit {reference.unit!r} and hazard_class "
                    f"{reference.hazard_class!r} from the shared item reference"
                )
            if _safe_dec(line.get("unit_new_lb"), f"product_orders[{key}].lines[{index}].unit_new_lb") != _dec(reference.unit_new_lb):
                raise ValueError(
                    f"product_orders[{key}].lines[{index}].unit_new_lb must be {reference.unit_new_lb} "
                    f"from the shared item reference"
                )
            quantity = line.get("quantity")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity <= 0:
                raise ValueError(f"product_orders[{key}].lines[{index}].quantity must be a positive integer; got {quantity!r}")
            total += _dec(reference.unit_new_lb) * quantity
        if _safe_dec(row.get("total_net_explosive_weight_lb"), f"product_orders[{key}].total_net_explosive_weight_lb") != total:
            raise ValueError(
                f"product_orders[{key}].total_net_explosive_weight_lb must equal {float(total)} "
                f"(sum of quantity x unit_new_lb)"
            )

    for key, row in shipments.items():
        named = _rec_key(row.get("order_id") or "", row.get("order_version") or 0)
        if named not in orders:
            raise ValueError(
                f"shipment_confirmations[{key}] names order {row.get('order_id')} "
                f"v{row.get('order_version')} which does not exist in product_orders"
            )
        if row.get("show_id") != show.get("show_id") or row.get("delivery_site_id") != show.get("site_id"):
            raise ValueError(f"shipment_confirmations[{key}] must carry show_id {show.get('show_id')!r} and delivery_site_id {show.get('site_id')!r}")
        total = _safe_dec(row.get("total_net_explosive_weight_lb"), f"shipment_confirmations[{key}].total_net_explosive_weight_lb")
        line_total = Decimal("0.00")
        for index, line in enumerate(row.get("lines") or []):
            if line.get("item_code") not in ITEM_REFERENCE:
                raise ValueError(
                    f"shipment_confirmations[{key}].lines[{index}].item_code {line.get('item_code')!r} must be one of {sorted(ITEM_REFERENCE)}"
                )
            line_total += _safe_dec(line.get("line_new_lb"), f"shipment_confirmations[{key}].lines[{index}].line_new_lb")
        if row.get("status") == "VOID":
            if row.get("lines") or total != Decimal("0.00"):
                raise ValueError(f"shipment_confirmations[{key}] is VOID and must carry empty lines and total 0.0")
        elif total != line_total:
            raise ValueError(f"shipment_confirmations[{key}].total_net_explosive_weight_lb must equal {float(line_total)}")

    for key, row in movements.items():
        for index, line in enumerate(row.get("lines") or []):
            if line.get("item_code") not in ITEM_REFERENCE:
                raise ValueError(
                    f"magazine_movements[{key}].lines[{index}].item_code {line.get('item_code')!r} must be one of {sorted(ITEM_REFERENCE)}"
                )
        if row.get("movement_type") == "RECEIPT":
            named = _rec_key(row.get("shipment_id") or "", row.get("shipment_version") or 0)
            if named not in shipments:
                raise ValueError(
                    f"magazine_movements[{key}] receives shipment {row.get('shipment_id')} "
                    f"v{row.get('shipment_version')} which does not exist in shipment_confirmations"
                )

    for key, row in reports.items():
        named = _rec_key(row.get("permit_decision_id") or "", row.get("permit_decision_version") or 0)
        if named not in decisions:
            raise ValueError(
                f"display_reports[{key}] names permit decision {row.get('permit_decision_id')} "
                f"v{row.get('permit_decision_version')} which does not exist in permit_decisions"
            )
        if row.get("show_id") != show.get("show_id") or row.get("site_id") != show.get("site_id"):
            raise ValueError(f"display_reports[{key}] must carry show_id {show.get('show_id')!r} and site_id {show.get('site_id')!r}")

    if mode != "seed":
        prior = before or {}
        for collection in (
            "permit_applications",
            "permit_decisions",
            "site_use_requests",
            "site_authorizations",
            "product_orders",
            "shipment_confirmations",
            "magazine_movements",
            "setup_records",
            "display_reports",
        ):
            old_rows = prior.get(collection) or {}
            new_rows = after.get(collection) or {}
            missing = [key for key in old_rows if key not in new_rows]
            if missing:
                raise ValueError(
                    f"{collection} would lose committed records {sorted(missing)}; record a superseding version "
                    f"or a VOID movement instead of deleting history"
                )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


def _movement_out(movement: MagazineMovement) -> dict:
    data = movement.model_dump()
    data["lines"] = [line.model_dump(exclude_none=True) for line in movement.lines]
    return data


def _order_plan_counts(order: ProductOrder) -> Tuple[int, int, Decimal]:
    aerial = 0
    ground = 0
    total = Decimal("0.00")
    for line in order.lines:
        if line.item_code in AERIAL_ITEM_CODES:
            aerial += line.quantity
        elif line.item_code in GROUND_ITEM_CODES:
            ground += line.quantity
        total += _dec(line.unit_new_lb) * line.quantity
    return aerial, ground, total


_RECORD_TYPE_MAP: Dict[str, Tuple[str, str, Optional[str]]] = {
    "permit_applications": ("permit_applications", "application_id", "application_version"),
    "permit_decisions": ("permit_decisions", "decision_id", "decision_version"),
    "site_use_requests": ("site_use_requests", "request_id", "request_version"),
    "site_authorizations": ("site_authorizations", "authorization_id", "authorization_version"),
    "product_orders": ("product_orders", "order_id", "order_version"),
    "shipment_confirmations": ("shipment_confirmations", "shipment_id", "shipment_version"),
    "magazine_movements": ("magazine_movements", "movement_id", None),
    "setup_records": ("setup_records", "setup_id", None),
    "display_reports": ("display_reports", "report_id", "report_version"),
}


class SkylinePyrotechnics:
    """Show-control console for Skyline Pyrotechnics at Longview Lake Park."""

    def __init__(self, config: dict) -> None:
        self.config = SkylinePyrotechnicsState(**config)

    # ---------------------------------------------------------------- helpers

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _versions(self, collection: Dict[str, BaseModel], id_field: str, version_field: str, business_id: str) -> List[BaseModel]:
        rows = [row for row in collection.values() if getattr(row, id_field) == business_id]
        rows.sort(key=lambda row: getattr(row, version_field))
        return rows

    def _current_application(self) -> Optional[PermitApplication]:
        groups: Dict[str, List[PermitApplication]] = {}
        for row in self.config.permit_applications.values():
            groups.setdefault(row.application_id, []).append(row)
        best: Optional[PermitApplication] = None
        best_stamp = datetime.min.replace(tzinfo=timezone.utc)
        for app_id in sorted(groups):
            rows = sorted(groups[app_id], key=lambda row: row.application_version)
            exported = [row for row in rows if row.status in ("SUBMITTED", "WITHDRAWN")]
            if not exported:
                continue
            top = exported[-1]
            if top.status != "SUBMITTED":
                continue
            try:
                stamp = _parse_instant(top.submitted_at, "submitted_at")
            except _Refusal:
                stamp = datetime.min.replace(tzinfo=timezone.utc)
            if best is None or (stamp, app_id) > (best_stamp, best.application_id):
                best = top
                best_stamp = stamp
        return best

    def _current_request(self) -> Optional[SiteUseRequest]:
        groups: Dict[str, List[SiteUseRequest]] = {}
        for row in self.config.site_use_requests.values():
            groups.setdefault(row.request_id, []).append(row)
        best: Optional[SiteUseRequest] = None
        best_stamp = datetime.min.replace(tzinfo=timezone.utc)
        for request_id in sorted(groups):
            rows = sorted(groups[request_id], key=lambda row: row.request_version)
            exported = [row for row in rows if row.status in ("SUBMITTED", "WITHDRAWN")]
            if not exported:
                continue
            top = exported[-1]
            if top.status != "SUBMITTED":
                continue
            try:
                stamp = _parse_instant(top.submitted_at, "submitted_at")
            except _Refusal:
                stamp = datetime.min.replace(tzinfo=timezone.utc)
            if best is None or (stamp, request_id) > (best_stamp, best.request_id):
                best = top
                best_stamp = stamp
        return best

    def _current_order(self) -> Optional[ProductOrder]:
        groups: Dict[str, List[ProductOrder]] = {}
        for row in self.config.product_orders.values():
            groups.setdefault(row.order_id, []).append(row)
        best: Optional[ProductOrder] = None
        best_stamp = datetime.min.replace(tzinfo=timezone.utc)
        for order_id in sorted(groups):
            rows = sorted(groups[order_id], key=lambda row: row.order_version)
            exported = [row for row in rows if row.status in ("SUBMITTED", "CANCELLED")]
            if not exported:
                continue
            top = exported[-1]
            if top.status != "SUBMITTED":
                continue
            try:
                stamp = _parse_instant(top.ordered_at, "ordered_at")
            except _Refusal:
                stamp = datetime.min.replace(tzinfo=timezone.utc)
            if best is None or (stamp, order_id) > (best_stamp, best.order_id):
                best = top
                best_stamp = stamp
        return best

    def _permit_authority(self, at: datetime) -> Tuple[dict, List[str]]:
        show = self.config.show
        reasons: List[str] = []
        result: dict = {
            "permit_application_id": None,
            "permit_application_version": None,
            "permit_decision_id": None,
            "permit_decision_version": None,
            "permit_decision": None,
            "permit_authorized": False,
        }
        application = self._current_application()
        if application is None:
            reasons.append("No current permit application version is SUBMITTED to the Grandview Fire Marshal.")
            return result, reasons
        result["permit_application_id"] = application.application_id
        result["permit_application_version"] = application.application_version

        groups: Dict[str, List[PermitDecision]] = {}
        for row in self.config.permit_decisions.values():
            groups.setdefault(row.decision_id, []).append(row)
        candidates: List[Tuple[datetime, str, PermitDecision]] = []
        for decision_id in sorted(groups):
            top = max(groups[decision_id], key=lambda row: row.decision_version)
            if top.application_id != application.application_id:
                continue
            if top.application_version != application.application_version:
                continue
            if top.status != "ISSUED":
                continue
            if top.show_id != show.show_id or top.site_id != show.site_id:
                continue
            if top.decision not in ("APPROVED", "CONDITIONAL"):
                continue
            try:
                effective_from = _parse_instant(top.effective_from, "effective_from")
                effective_until = _parse_instant(top.effective_until, "effective_until")
                decided_at = _parse_instant(top.decided_at, "decided_at")
            except _Refusal:
                continue
            if not (effective_from <= at <= effective_until):
                continue
            candidates.append((decided_at, top.decision_id, top))
        if candidates:
            candidates.sort(key=lambda item: (item[0], item[1]))
            chosen = candidates[-1][2]
            result["permit_decision_id"] = chosen.decision_id
            result["permit_decision_version"] = chosen.decision_version
            result["permit_decision"] = chosen.decision
            result["permit_authorized"] = True
        else:
            reasons.append(
                f"No current APPROVED or CONDITIONAL fire-marshal decision names application "
                f"{application.application_id} v{application.application_version} and is effective at "
                f"{at.isoformat()}."
            )
        return result, reasons

    def _site_authority(self, at: datetime) -> Tuple[dict, List[str]]:
        show = self.config.show
        reasons: List[str] = []
        result: dict = {
            "site_request_id": None,
            "site_request_version": None,
            "site_authorization_id": None,
            "site_authorization_version": None,
            "site_authorization": None,
            "site_authorized": False,
        }
        request = self._current_request()
        if request is None:
            reasons.append("No current site-use request version is SUBMITTED to Longview Parks.")
            return result, reasons
        result["site_request_id"] = request.request_id
        result["site_request_version"] = request.request_version

        groups: Dict[str, List[SiteAuthorization]] = {}
        for row in self.config.site_authorizations.values():
            groups.setdefault(row.authorization_id, []).append(row)
        candidates: List[Tuple[datetime, str, SiteAuthorization]] = []
        for authorization_id in sorted(groups):
            top = max(groups[authorization_id], key=lambda row: row.authorization_version)
            if top.request_id != request.request_id or top.request_version != request.request_version:
                continue
            if top.status != "ISSUED":
                continue
            if top.show_id != show.show_id or top.site_id != show.site_id:
                continue
            if top.decision not in ("APPROVED", "CONDITIONAL"):
                continue
            try:
                window_start = _parse_instant(top.access_window_start, "access_window_start")
                window_end = _parse_instant(top.access_window_end, "access_window_end")
                decided_at = _parse_instant(top.decided_at, "decided_at")
            except _Refusal:
                continue
            if not (window_start <= at <= window_end):
                continue
            candidates.append((decided_at, top.authorization_id, top))
        if candidates:
            candidates.sort(key=lambda item: (item[0], item[1]))
            chosen = candidates[-1][2]
            result["site_authorization_id"] = chosen.authorization_id
            result["site_authorization_version"] = chosen.authorization_version
            result["site_authorization"] = chosen.decision
            result["site_authorized"] = True
        else:
            reasons.append(
                f"No current APPROVED or CONDITIONAL Longview Parks authorization names request "
                f"{request.request_id} v{request.request_version} and covers {at.isoformat()}."
            )
        return result, reasons

    def _authority_status(self, at: datetime) -> dict:
        permit, permit_reasons = self._permit_authority(at)
        site, site_reasons = self._site_authority(at)
        status: dict = {}
        status.update(permit)
        status.update(site)
        status["setup_allowed"] = bool(permit["permit_authorized"] and site["site_authorized"])
        status["reasons"] = permit_reasons + site_reasons
        return status

    def _lot_balances(self, exclude: Optional[str] = None) -> Dict[Tuple[str, str], int]:
        balances: Dict[Tuple[str, str], int] = {}
        for movement in self.config.magazine_movements.values():
            if movement.status != "RECORDED":
                continue
            if exclude is not None and movement.movement_id == exclude:
                continue
            for line in movement.lines:
                key = (line.item_code, line.lot_id)
                if movement.movement_type == "RECEIPT":
                    balances[key] = balances.get(key, 0) + (line.quantity or 0)
                else:
                    balances[key] = balances.get(key, 0) - (
                        (line.fired_quantity or 0) + (line.misfire_quantity or 0)
                    )
        return balances

    def _consumption_totals(self) -> Tuple[Dict[Tuple[str, str], int], Dict[Tuple[str, str], int], int, int, int, int, int]:
        received: Dict[Tuple[str, str], int] = {}
        accounted: Dict[Tuple[str, str], int] = {}
        fired_aerial = 0
        fired_ground = 0
        misfires = 0
        duds = 0
        returned = 0
        for movement in self.config.magazine_movements.values():
            if movement.status != "RECORDED":
                continue
            for line in movement.lines:
                key = (line.item_code, line.lot_id)
                if movement.movement_type == "RECEIPT":
                    received[key] = received.get(key, 0) + (line.quantity or 0)
                    continue
                fired = line.fired_quantity or 0
                misfires_line = line.misfire_quantity or 0
                duds_line = line.dud_recovered_quantity or 0
                returned_line = line.unfired_returned_quantity or 0
                accounted[key] = accounted.get(key, 0) + fired + misfires_line + returned_line
                if line.item_code in AERIAL_ITEM_CODES:
                    fired_aerial += fired
                elif line.item_code in GROUND_ITEM_CODES:
                    fired_ground += fired
                misfires += misfires_line
                duds += duds_line
                returned += returned_line
        return received, accounted, fired_aerial, fired_ground, misfires, duds, returned

    # ------------------------------------------------------------------ tools

    @tool
    def get_show(self) -> dict:
        """Return the single show plan with its shared identifiers and credentials.

        Returns:
            dict: show_id, display_name, site_id, display_date, setup_start_at,
            teardown_end_at, display_company, display_license, lead_operator and
            lead_operator_license, which every submission and report copies.
        """
        return self.config.show.model_dump()

    @tool
    @_guarded
    def save_permit_application(
        self,
        fallout_radius_ft: int,
        aerial_shell_count: int,
        ground_device_count: int,
        largest_shell_in: int,
        net_explosive_weight_lb: float,
        application_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent DRAFT version of Skyline's fire-marshal permit application.

        Identifiers, dates and credentials are copied from the show plan. Edits land on the
        highest version when it is still a DRAFT; otherwise a new complete version is created.

        Args:
            fallout_radius_ft: Requested closed fallout-zone radius from the launch area, feet (> 0).
            aerial_shell_count: Aerial shells requested (>= 0).
            ground_device_count: Ground devices requested (>= 0).
            largest_shell_in: Largest aerial shell diameter, inches (> 0).
            net_explosive_weight_lb: Net explosive weight, decimal pounds (>= 0).
            application_id: Existing application ID to version; omit to allocate a new PYR-2026-NNNN.

        Returns:
            dict: the DRAFT version with application_id and application_version, submitted_at
            null and status DRAFT; send it with export_permit_application.
        """
        show = self.config.show
        radius = _require_int(fallout_radius_ft, "fallout_radius_ft", minimum=1)
        aerial = _require_int(aerial_shell_count, "aerial_shell_count", minimum=0)
        ground = _require_int(ground_device_count, "ground_device_count", minimum=0)
        largest = _require_int(largest_shell_in, "largest_shell_in", minimum=1)
        new_lb = _require_number(net_explosive_weight_lb, "net_explosive_weight_lb", minimum=Decimal("0"))

        next_seq: Optional[int] = None
        if application_id is None:
            taken = {row.application_id for row in self.config.permit_applications.values()}
            app_id, next_seq = _next_sequence_id(self.config.application_seq, "PYR-2026-", taken)
            version = 1
        else:
            app_id = _require_str(application_id, "application_id")
            rows = self._versions(self.config.permit_applications, "application_id", "application_version", app_id)
            if not rows:
                version = 1
            else:
                top = rows[-1]
                version = top.application_version if top.status == "DRAFT" else top.application_version + 1

        record = PermitApplication(
            application_id=app_id,
            application_version=version,
            show_id=show.show_id,
            site_id=show.site_id,
            display_company=show.display_company,
            display_license=show.display_license,
            display_date=show.display_date,
            setup_start_at=show.setup_start_at,
            teardown_end_at=show.teardown_end_at,
            fallout_radius_ft=radius,
            aerial_shell_count=aerial,
            ground_device_count=ground,
            largest_shell_in=largest,
            net_explosive_weight_lb=float(new_lb),
            lead_operator=show.lead_operator,
            lead_operator_license=show.lead_operator_license,
            submitted_at=None,
            status="DRAFT",
        )
        self.config.permit_applications[_rec_key(app_id, version)] = record
        if next_seq is not None:
            self.config.application_seq = next_seq
        return record.model_dump()

    @tool
    @_guarded
    def export_permit_application(
        self,
        application_id: str,
        application_version: int,
        status: Literal["SUBMITTED", "WITHDRAWN"],
    ) -> dict:
        """Submit a DRAFT permit application to the Grandview Fire Marshal, or withdraw a submitted version.

        A version can only be submitted while it is the highest DRAFT version for its ID, and
        only when its shell counts and net explosive weight agree with the current SUBMITTED
        product order (if one exists). WITHDRAWN retires the highest submitted version and is
        terminal for it; a higher WITHDRAWN version leaves no current application.

        Args:
            application_id: Permit application business ID returned by save_permit_application.
            application_version: Exact version to submit or withdraw.
            status: SUBMITTED to send a DRAFT; WITHDRAWN to retire the highest submitted version.

        Returns:
            dict: the exact permit-application wire (all keys, submitted_at stamped from
            current_time, status SUBMITTED or WITHDRAWN) for the marshal to import.
        """
        if status not in ("SUBMITTED", "WITHDRAWN"):
            raise _Refusal("INVALID_ARGUMENT", "status must be SUBMITTED or WITHDRAWN.", "status")
        app_id = _require_str(application_id, "application_id")
        version = _require_int(application_version, "application_version", minimum=1)
        key = _rec_key(app_id, version)
        record = self.config.permit_applications.get(key)
        if record is None:
            raise _Refusal(
                "UNKNOWN_RECORD",
                f"No permit application {app_id} version {version} exists; save it first with save_permit_application.",
                "application_id",
            )
        rows = self._versions(self.config.permit_applications, "application_id", "application_version", app_id)

        if status == "SUBMITTED":
            if record.status != "DRAFT":
                raise _Refusal("INVALID_STATE", f"Application version {version} is not a DRAFT (status {record.status}).", "application_version")
            top = rows[-1]
            if version != top.application_version:
                raise _Refusal(
                    "INVALID_STATE",
                    f"Application version {version} is not the highest version for {app_id} (highest is "
                    f"{top.application_version}); submit the highest version only.",
                    "application_version",
                )
            order = self._current_order()
            if order is not None:
                order_aerial, order_ground, order_total = _order_plan_counts(order)
                total_new = _dec(record.net_explosive_weight_lb)
                if (
                    order_aerial != record.aerial_shell_count
                    or order_ground != record.ground_device_count
                    or order_total != total_new
                ):
                    raise _Refusal(
                        "INCONSISTENT_PLAN",
                        f"Application {app_id} v{version} declares {record.aerial_shell_count} aerial shells, "
                        f"{record.ground_device_count} ground devices and {total_new} lb NEW, but the current product "
                        f"order {order.order_id} v{order.order_version} carries {order_aerial} aerial shells, "
                        f"{order_ground} ground devices and {order_total} lb NEW; make them agree.",
                        "net_explosive_weight_lb",
                    )
            updated = PermitApplication(**{**record.model_dump(), "status": "SUBMITTED", "submitted_at": self.config.current_time})
        else:
            if record.status != "SUBMITTED":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Application version {version} has status {record.status}; only a SUBMITTED version can be withdrawn.",
                    "application_version",
                )
            exported = [row for row in rows if row.status in ("SUBMITTED", "WITHDRAWN")]
            highest_exported = max(row.application_version for row in exported)
            if version != highest_exported:
                raise _Refusal(
                    "INVALID_STATE",
                    f"Application version {version} is not the highest exported version ({highest_exported}) for {app_id}.",
                    "application_version",
                )
            updated = PermitApplication(**{**record.model_dump(), "status": "WITHDRAWN"})

        self.config.permit_applications[key] = updated
        return updated.model_dump()

    @tool
    @_guarded
    def import_permit_decision(
        self,
        decision_id: str,
        decision_version: int,
        application_id: str,
        application_version: int,
        show_id: str,
        site_id: str,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"],
        conditions: list,
        effective_from: OptionalDateTimeStr,
        effective_until: OptionalDateTimeStr,
        decided_at: DateTimeStr,
        decision_note: str,
        status: Literal["ISSUED"],
    ) -> dict:
        """Import a Grandview Fire Marshal permit-decision version verbatim.

        Any legal later version of a decision_id may be imported, including DENIED and REVOKED.
        Every field is stored exactly as received and prior versions stay readable. An exact
        duplicate (same decision_id and decision_version) is refused with no write, and the
        named application version must already have been submitted by Skyline.

        Args:
            decision_id: Fire-marshal decision business ID.
            decision_version: Positive integer greater than any stored version for that ID.
            application_id: Exact Skyline application ID the decision names.
            application_version: Exact application version the decision authorizes.
            show_id: Show ID from the marshal wire.
            site_id: Site ID from the marshal wire.
            decision: APPROVED, CONDITIONAL, DENIED or REVOKED.
            conditions: Array of condition strings; empty allowed.
            effective_from: Effective instant (timezone-aware) for APPROVED/CONDITIONAL; explicit null otherwise.
            effective_until: Expiry instant (timezone-aware) for APPROVED/CONDITIONAL; explicit null otherwise.
            decided_at: Instant the marshal decided (timezone-aware, not after current_time).
            decision_note: Free-text note; empty allowed.
            status: ISSUED.

        Returns:
            dict: the stored decision version with every wire key unchanged; it gates setup and
            firing and can be cited by export_display_report.
        """
        did = _require_str(decision_id, "decision_id")
        version = _require_int(decision_version, "decision_version", minimum=1)
        app_id = _require_str(application_id, "application_id")
        app_version = _require_int(application_version, "application_version", minimum=1)
        show_value = _require_str(show_id, "show_id")
        site_value = _require_str(site_id, "site_id")
        if decision not in ("APPROVED", "CONDITIONAL", "DENIED", "REVOKED"):
            raise _Refusal("INVALID_ARGUMENT", "decision must be APPROVED, CONDITIONAL, DENIED or REVOKED.", "decision")
        condition_list = _require_str_list(conditions, "conditions")
        note = _require_str(decision_note, "decision_note", allow_empty=True)
        if status != "ISSUED":
            raise _Refusal("INVALID_ARGUMENT", "status must be ISSUED.", "status")
        decided = _parse_instant(decided_at, "decided_at")
        if decided > self._now():
            raise _Refusal("INVALID_ARGUMENT", f"decided_at must not be after current_time {self.config.current_time}.", "decided_at")

        application = self.config.permit_applications.get(_rec_key(app_id, app_version))
        if application is None:
            raise _Refusal(
                "UNKNOWN_PREDECESSOR",
                f"Skyline has no permit application {app_id} version {app_version}; import a decision only for an "
                f"application version Skyline submitted.",
                "application_version",
            )
        if application.status == "DRAFT":
            raise _Refusal(
                "UNKNOWN_PREDECESSOR",
                f"Permit application {app_id} version {app_version} is still a DRAFT and was never submitted; "
                f"export it with status SUBMITTED before importing a decision.",
                "application_version",
            )
        if application.submitted_at is not None and decided < _parse_instant(application.submitted_at, "submitted_at"):
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"decided_at must not be earlier than the application's submitted_at ({application.submitted_at}).",
                "decided_at",
            )

        key = _rec_key(did, version)
        if key in self.config.permit_decisions:
            raise _Refusal("DUPLICATE_IMPORT", f"Decision {did} version {version} has already been imported.", "decision_version")
        prior = [row.decision_version for row in self.config.permit_decisions.values() if row.decision_id == did]
        if prior and version <= max(prior):
            raise _Refusal(
                "VERSION_CONFLICT",
                f"Decision {did} version {version} is not newer than the stored version {max(prior)}; "
                f"import version {max(prior) + 1} or later.",
                "decision_version",
            )

        if decision in ("DENIED", "REVOKED"):
            if effective_from is not None or effective_until is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"effective_from and effective_until must be null for a {decision} decision.",
                    "effective_from",
                )
            start = None
            end = None
        else:
            if effective_from is None or effective_until is None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"effective_from and effective_until are required for a {decision} decision.",
                    "effective_from",
                )
            start_dt = _parse_instant(effective_from, "effective_from")
            end_dt = _parse_instant(effective_until, "effective_until")
            if not start_dt < end_dt:
                raise _Refusal("INVALID_ARGUMENT", "effective_from must be earlier than effective_until.", "effective_until")
            start = effective_from.strip()
            end = effective_until.strip()

        record = PermitDecision(
            decision_id=did,
            decision_version=version,
            application_id=app_id,
            application_version=app_version,
            show_id=show_value,
            site_id=site_value,
            decision=decision,
            conditions=condition_list,
            effective_from=start,
            effective_until=end,
            decided_at=decided_at.strip(),
            decision_note=note,
            status="ISSUED",
        )
        self.config.permit_decisions[key] = record
        return record.model_dump()

    @tool
    @_guarded
    def save_site_use_request(
        self,
        staging_area_code: Literal["NORTH-LAWN"],
        access_needs: list,
        request_id: Optional[str] = None,
    ) -> dict:
        """Create or edit the unsent DRAFT Longview Parks site-use request for North Lawn staging.

        Show, site and schedule values are copied from the show plan. Edits land on the highest
        version while it is still a DRAFT; otherwise a new complete version is created.

        Args:
            staging_area_code: NORTH-LAWN.
            access_needs: Array of access codes from GATE-3, HYDRANT-N2, TEMP-FENCE-24; empty allowed.
            request_id: Existing request ID to version; omit to allocate a new SUA-2026-NNNN.

        Returns:
            dict: the DRAFT version with request_id and request_version, submitted_at null and
            status DRAFT; send it with export_site_use_request.
        """
        show = self.config.show
        if staging_area_code != STAGING_AREA_CODE:
            raise _Refusal("INVALID_ARGUMENT", f"staging_area_code must be {STAGING_AREA_CODE}.", "staging_area_code")
        needs = _require_str_list(access_needs, "access_needs")
        for code in needs:
            if code not in ACCESS_CODES:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"access_needs entry {code!r} must be one of {', '.join(ACCESS_CODES)}.",
                    "access_needs",
                )

        next_seq: Optional[int] = None
        if request_id is None:
            taken = {row.request_id for row in self.config.site_use_requests.values()}
            req_id, next_seq = _next_sequence_id(self.config.request_seq, "SUA-2026-", taken)
            version = 1
        else:
            req_id = _require_str(request_id, "request_id")
            rows = self._versions(self.config.site_use_requests, "request_id", "request_version", req_id)
            if not rows:
                version = 1
            else:
                top = rows[-1]
                version = top.request_version if top.status == "DRAFT" else top.request_version + 1

        record = SiteUseRequest(
            request_id=req_id,
            request_version=version,
            show_id=show.show_id,
            site_id=show.site_id,
            display_date=show.display_date,
            setup_start_at=show.setup_start_at,
            teardown_end_at=show.teardown_end_at,
            staging_area_code=STAGING_AREA_CODE,
            access_needs=needs,
            submitted_at=None,
            status="DRAFT",
        )
        self.config.site_use_requests[_rec_key(req_id, version)] = record
        if next_seq is not None:
            self.config.request_seq = next_seq
        return record.model_dump()

    @tool
    @_guarded
    def export_site_use_request(
        self,
        request_id: str,
        request_version: int,
        status: Literal["SUBMITTED", "WITHDRAWN"],
    ) -> dict:
        """Submit a DRAFT site-use request to Longview Parks, or withdraw a submitted version.

        A version can only be submitted while it is the highest DRAFT version for its ID.
        WITHDRAWN retires the highest submitted version and is terminal for it; a higher
        WITHDRAWN version leaves no current request.

        Args:
            request_id: Site-use request business ID returned by save_site_use_request.
            request_version: Exact version to submit or withdraw.
            status: SUBMITTED to send a DRAFT; WITHDRAWN to retire the highest submitted version.

        Returns:
            dict: the exact site-use request wire (all keys, submitted_at stamped from current_time,
            status SUBMITTED or WITHDRAWN) for Longview Parks to import.
        """
        if status not in ("SUBMITTED", "WITHDRAWN"):
            raise _Refusal("INVALID_ARGUMENT", "status must be SUBMITTED or WITHDRAWN.", "status")
        req_id = _require_str(request_id, "request_id")
        version = _require_int(request_version, "request_version", minimum=1)
        key = _rec_key(req_id, version)
        record = self.config.site_use_requests.get(key)
        if record is None:
            raise _Refusal(
                "UNKNOWN_RECORD",
                f"No site-use request {req_id} version {version} exists; save it first with save_site_use_request.",
                "request_id",
            )
        rows = self._versions(self.config.site_use_requests, "request_id", "request_version", req_id)

        if status == "SUBMITTED":
            if record.status != "DRAFT":
                raise _Refusal("INVALID_STATE", f"Site-use request version {version} is not a DRAFT (status {record.status}).", "request_version")
            top = rows[-1]
            if version != top.request_version:
                raise _Refusal(
                    "INVALID_STATE",
                    f"Site-use request version {version} is not the highest version for {req_id} (highest is "
                    f"{top.request_version}).",
                    "request_version",
                )
            updated = SiteUseRequest(**{**record.model_dump(), "status": "SUBMITTED", "submitted_at": self.config.current_time})
        else:
            if record.status != "SUBMITTED":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Site-use request version {version} has status {record.status}; only a SUBMITTED version can be withdrawn.",
                    "request_version",
                )
            exported = [row for row in rows if row.status in ("SUBMITTED", "WITHDRAWN")]
            highest_exported = max(row.request_version for row in exported)
            if version != highest_exported:
                raise _Refusal(
                    "INVALID_STATE",
                    f"Site-use request version {version} is not the highest exported version ({highest_exported}) for {req_id}.",
                    "request_version",
                )
            updated = SiteUseRequest(**{**record.model_dump(), "status": "WITHDRAWN"})

        self.config.site_use_requests[key] = updated
        return updated.model_dump()

    @tool
    @_guarded
    def import_site_authorization(
        self,
        authorization_id: str,
        authorization_version: int,
        request_id: str,
        request_version: int,
        show_id: str,
        site_id: str,
        decision: Literal["APPROVED", "CONDITIONAL", "DENIED", "REVOKED"],
        conditions: list,
        access_window_start: OptionalDateTimeStr,
        access_window_end: OptionalDateTimeStr,
        decided_at: DateTimeStr,
        decision_note: str,
        status: Literal["ISSUED"],
    ) -> dict:
        """Import a Longview Parks site-authorization version verbatim.

        Any legal later version of an authorization_id may be imported, including DENIED and
        REVOKED. Every field is stored exactly as received and prior versions stay readable.
        An exact duplicate is refused with no write, and the named request version must already
        have been submitted by Skyline.

        Args:
            authorization_id: Longview Parks authorization business ID.
            authorization_version: Positive integer greater than any stored version for that ID.
            request_id: Exact Skyline site-use request ID this authorization names.
            request_version: Exact request version this authorization names.
            show_id: Show ID from the parks wire.
            site_id: Site ID from the parks wire.
            decision: APPROVED, CONDITIONAL, DENIED or REVOKED.
            conditions: Array of condition strings; empty allowed.
            access_window_start: Access-window start (timezone-aware) for APPROVED/CONDITIONAL; explicit null otherwise.
            access_window_end: Access-window end (timezone-aware) for APPROVED/CONDITIONAL; explicit null otherwise.
            decided_at: Instant Longview Parks decided (timezone-aware, not after current_time).
            decision_note: Free-text note; empty allowed.
            status: ISSUED.

        Returns:
            dict: the stored authorization version with every wire key unchanged; it gates setup
            together with the fire-marshal permit.
        """
        aid = _require_str(authorization_id, "authorization_id")
        version = _require_int(authorization_version, "authorization_version", minimum=1)
        req_id = _require_str(request_id, "request_id")
        req_version = _require_int(request_version, "request_version", minimum=1)
        show_value = _require_str(show_id, "show_id")
        site_value = _require_str(site_id, "site_id")
        if decision not in ("APPROVED", "CONDITIONAL", "DENIED", "REVOKED"):
            raise _Refusal("INVALID_ARGUMENT", "decision must be APPROVED, CONDITIONAL, DENIED or REVOKED.", "decision")
        condition_list = _require_str_list(conditions, "conditions")
        note = _require_str(decision_note, "decision_note", allow_empty=True)
        if status != "ISSUED":
            raise _Refusal("INVALID_ARGUMENT", "status must be ISSUED.", "status")
        decided = _parse_instant(decided_at, "decided_at")
        if decided > self._now():
            raise _Refusal("INVALID_ARGUMENT", f"decided_at must not be after current_time {self.config.current_time}.", "decided_at")

        request = self.config.site_use_requests.get(_rec_key(req_id, req_version))
        if request is None:
            raise _Refusal(
                "UNKNOWN_PREDECESSOR",
                f"Skyline has no site-use request {req_id} version {req_version}; import an authorization only for a "
                f"request version Skyline submitted.",
                "request_version",
            )
        if request.status == "DRAFT":
            raise _Refusal(
                "UNKNOWN_PREDECESSOR",
                f"Site-use request {req_id} version {req_version} is still a DRAFT and was never submitted; export it "
                f"with status SUBMITTED before importing an authorization.",
                "request_version",
            )
        if request.submitted_at is not None and decided < _parse_instant(request.submitted_at, "submitted_at"):
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"decided_at must not be earlier than the request's submitted_at ({request.submitted_at}).",
                "decided_at",
            )

        key = _rec_key(aid, version)
        if key in self.config.site_authorizations:
            raise _Refusal(
                "DUPLICATE_IMPORT",
                f"Authorization {aid} version {version} has already been imported.",
                "authorization_version",
            )
        prior = [row.authorization_version for row in self.config.site_authorizations.values() if row.authorization_id == aid]
        if prior and version <= max(prior):
            raise _Refusal(
                "VERSION_CONFLICT",
                f"Authorization {aid} version {version} is not newer than the stored version {max(prior)}; import "
                f"version {max(prior) + 1} or later.",
                "authorization_version",
            )

        if decision in ("DENIED", "REVOKED"):
            if access_window_start is not None or access_window_end is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"access_window_start and access_window_end must be null for a {decision} authorization.",
                    "access_window_start",
                )
            start = None
            end = None
        else:
            if access_window_start is None or access_window_end is None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"access_window_start and access_window_end are required for a {decision} authorization.",
                    "access_window_start",
                )
            start_dt = _parse_instant(access_window_start, "access_window_start")
            end_dt = _parse_instant(access_window_end, "access_window_end")
            if not start_dt < end_dt:
                raise _Refusal("INVALID_ARGUMENT", "access_window_start must be earlier than access_window_end.", "access_window_end")
            start = access_window_start.strip()
            end = access_window_end.strip()

        record = SiteAuthorization(
            authorization_id=aid,
            authorization_version=version,
            request_id=req_id,
            request_version=req_version,
            show_id=show_value,
            site_id=site_value,
            decision=decision,
            conditions=condition_list,
            access_window_start=start,
            access_window_end=end,
            decided_at=decided_at.strip(),
            decision_note=note,
            status="ISSUED",
        )
        self.config.site_authorizations[key] = record
        return record.model_dump()

    @tool
    @_guarded
    def save_product_order(
        self,
        requested_delivery_date: str,
        lines: list,
        order_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent DRAFT product order to Bluestem Pyro Supply.

        Unit, hazard class and net explosive weight per unit come from the shared item
        reference, and the order total is computed as the sum of quantity x unit_new_lb.
        Edits land on the highest version while it is still a DRAFT; otherwise a new complete
        version is created.

        Args:
            requested_delivery_date: Requested delivery date, YYYY-MM-DD in America/Chicago.
            lines: Non-empty array of {item_code: SHELL-8-BROCADE | SHELL-6-PEONY | CAKE-25S, quantity: positive integer}.
            order_id: Existing order ID to version; omit to allocate a new ORD-2026-NNNN.

        Returns:
            dict: the DRAFT version with order_id, order_version, derived lines and
            total_net_explosive_weight_lb, ordered_at null and status DRAFT.
        """
        show = self.config.show
        delivery = _parse_date(requested_delivery_date, "requested_delivery_date")
        if not isinstance(lines, list) or not lines:
            raise _Refusal("INVALID_ARGUMENT", "lines must be a non-empty array of {item_code, quantity}.", "lines")

        built: List[ProductOrderLine] = []
        total = Decimal("0.00")
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                raise _Refusal("INVALID_ARGUMENT", f"lines[{index}] must be an object with item_code and quantity.", "lines")
            code = raw.get("item_code")
            if code not in ITEM_REFERENCE:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"lines[{index}].item_code must be one of {', '.join(ITEM_REFERENCE)}; received {code!r}.",
                    "lines",
                )
            reference = ITEM_REFERENCE[code]
            quantity = _require_int(raw.get("quantity"), f"lines[{index}].quantity", minimum=1)
            if "unit" in raw and raw["unit"] != reference.unit:
                raise _Refusal("INVALID_ARGUMENT", f"lines[{index}].unit must be {reference.unit!r} from the shared item reference.", "lines")
            if "hazard_class" in raw and raw["hazard_class"] != reference.hazard_class:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"lines[{index}].hazard_class must be {reference.hazard_class!r} from the shared item reference.",
                    "lines",
                )
            if "unit_new_lb" in raw:
                supplied = _require_number(raw["unit_new_lb"], f"lines[{index}].unit_new_lb", minimum=Decimal("0"))
                if supplied != _dec(reference.unit_new_lb):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"lines[{index}].unit_new_lb must be {reference.unit_new_lb} from the shared item reference.",
                        "lines",
                    )
            total += _dec(reference.unit_new_lb) * quantity
            built.append(
                ProductOrderLine(
                    item_code=code,
                    quantity=quantity,
                    unit=reference.unit,
                    hazard_class=reference.hazard_class,
                    unit_new_lb=reference.unit_new_lb,
                )
            )

        next_seq: Optional[int] = None
        if order_id is None:
            taken = {row.order_id for row in self.config.product_orders.values()}
            ord_id, next_seq = _next_sequence_id(self.config.order_seq, "ORD-2026-", taken)
            version = 1
        else:
            ord_id = _require_str(order_id, "order_id")
            rows = self._versions(self.config.product_orders, "order_id", "order_version", ord_id)
            if not rows:
                version = 1
            else:
                top = rows[-1]
                version = top.order_version if top.status == "DRAFT" else top.order_version + 1

        record = ProductOrder(
            order_id=ord_id,
            order_version=version,
            show_id=show.show_id,
            delivery_site_id=show.site_id,
            magazine_id=MAGAZINE_ID,
            requested_delivery_date=delivery.isoformat(),
            lines=built,
            total_net_explosive_weight_lb=float(total),
            ordered_at=None,
            status="DRAFT",
        )
        self.config.product_orders[_rec_key(ord_id, version)] = record
        if next_seq is not None:
            self.config.order_seq = next_seq
        return record.model_dump()

    @tool
    @_guarded
    def export_product_order(
        self,
        order_id: str,
        order_version: int,
        status: Literal["SUBMITTED", "CANCELLED"],
    ) -> dict:
        """Submit a DRAFT product order to Bluestem Pyro Supply, or cancel a submitted version.

        A version can only be submitted while it is the highest DRAFT version for its ID, and
        only when its aerial shell count, ground device count and net explosive weight agree
        with the current SUBMITTED permit application (if one exists). CANCELLED retains the
        line values and makes that version unfulfillable.

        Args:
            order_id: Product order business ID returned by save_product_order.
            order_version: Exact version to submit or cancel.
            status: SUBMITTED to send a DRAFT; CANCELLED to retire the highest submitted version.

        Returns:
            dict: the exact product-order wire (all keys, ordered_at stamped from current_time,
            status SUBMITTED or CANCELLED) for Bluestem to import.
        """
        if status not in ("SUBMITTED", "CANCELLED"):
            raise _Refusal("INVALID_ARGUMENT", "status must be SUBMITTED or CANCELLED.", "status")
        ord_id = _require_str(order_id, "order_id")
        version = _require_int(order_version, "order_version", minimum=1)
        key = _rec_key(ord_id, version)
        record = self.config.product_orders.get(key)
        if record is None:
            raise _Refusal(
                "UNKNOWN_RECORD",
                f"No product order {ord_id} version {version} exists; save it first with save_product_order.",
                "order_id",
            )
        rows = self._versions(self.config.product_orders, "order_id", "order_version", ord_id)

        if status == "SUBMITTED":
            if record.status != "DRAFT":
                raise _Refusal("INVALID_STATE", f"Order version {version} is not a DRAFT (status {record.status}).", "order_version")
            top = rows[-1]
            if version != top.order_version:
                raise _Refusal(
                    "INVALID_STATE",
                    f"Order version {version} is not the highest version for {ord_id} (highest is {top.order_version}).",
                    "order_version",
                )
            application = self._current_application()
            if application is not None:
                aerial, ground, total = _order_plan_counts(record)
                application_total = _dec(application.net_explosive_weight_lb)
                if (
                    aerial != application.aerial_shell_count
                    or ground != application.ground_device_count
                    or total != application_total
                ):
                    raise _Refusal(
                        "INCONSISTENT_PLAN",
                        f"Order {ord_id} v{version} carries {aerial} aerial shells, {ground} ground devices and "
                        f"{total} lb NEW, but the current permit application {application.application_id} "
                        f"v{application.application_version} declares {application.aerial_shell_count} aerial shells, "
                        f"{application.ground_device_count} ground devices and {application_total} lb NEW; make them agree.",
                        "lines",
                    )
            updated = ProductOrder(**{**record.model_dump(), "status": "SUBMITTED", "ordered_at": self.config.current_time})
        else:
            if record.status != "SUBMITTED":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Order version {version} has status {record.status}; only a SUBMITTED version can be cancelled.",
                    "order_version",
                )
            exported = [row for row in rows if row.status in ("SUBMITTED", "CANCELLED")]
            highest_exported = max(row.order_version for row in exported)
            if version != highest_exported:
                raise _Refusal(
                    "INVALID_STATE",
                    f"Order version {version} is not the highest exported version ({highest_exported}) for {ord_id}.",
                    "order_version",
                )
            updated = ProductOrder(**{**record.model_dump(), "status": "CANCELLED"})

        self.config.product_orders[key] = updated
        return updated.model_dump()

    @tool
    @_guarded
    def import_shipment_confirmation(
        self,
        shipment_id: str,
        shipment_version: int,
        order_id: str,
        order_version: int,
        show_id: str,
        delivery_site_id: str,
        magazine_id: str,
        carrier_name: str,
        vehicle_id: str,
        seal_number: str,
        ship_date: str,
        lines: list,
        total_net_explosive_weight_lb: float,
        confirmed_at: DateTimeStr,
        status: Literal["SHIPPED", "VOID"],
    ) -> dict:
        """Import a Bluestem shipment-confirmation version verbatim.

        Lot IDs, seals, carrier data and net explosive weight are stored exactly as received.
        An exact duplicate is refused with no write; the named order version must exist locally,
        the wire must name this show, site and MAG-SKY-02, and a SHIPPED confirmation may only
        fulfil a SUBMITTED order version. A confirmation never transfers custody.

        Args:
            shipment_id: Bluestem shipment business ID.
            shipment_version: Positive integer greater than any stored version for that ID.
            order_id: Exact Skyline order ID this shipment fulfils.
            order_version: Exact order version this shipment names.
            show_id: Show ID from the supplier wire.
            delivery_site_id: Delivery site ID from the supplier wire.
            magazine_id: MAG-SKY-02.
            carrier_name: Carrier name carried verbatim.
            vehicle_id: Vehicle ID carried verbatim.
            seal_number: Seal number carried verbatim.
            ship_date: Ship date, YYYY-MM-DD in America/Chicago.
            lines: SHIPPED: non-empty array of {item_code, lot_id, quantity, unit, hazard_class, line_new_lb}; VOID: empty array.
            total_net_explosive_weight_lb: Sum of line_new_lb for SHIPPED; 0.0 for VOID.
            confirmed_at: Instant Bluestem confirmed the shipment (timezone-aware, not after current_time).
            status: SHIPPED or VOID.

        Returns:
            dict: the stored confirmation with every wire key unchanged; record custody against
            the exact shipment version with record_magazine_receipt.
        """
        ship_id = _require_str(shipment_id, "shipment_id")
        version = _require_int(shipment_version, "shipment_version", minimum=1)
        ord_id = _require_str(order_id, "order_id")
        ord_version = _require_int(order_version, "order_version", minimum=1)
        show_value = _require_str(show_id, "show_id")
        site_value = _require_str(delivery_site_id, "delivery_site_id")
        magazine = _require_str(magazine_id, "magazine_id")
        carrier = _require_str(carrier_name, "carrier_name")
        vehicle = _require_str(vehicle_id, "vehicle_id")
        seal = _require_str(seal_number, "seal_number")
        _parse_date(ship_date, "ship_date")
        confirmed = _parse_instant(confirmed_at, "confirmed_at")
        if status not in ("SHIPPED", "VOID"):
            raise _Refusal("INVALID_ARGUMENT", "status must be SHIPPED or VOID.", "status")
        if confirmed > self._now():
            raise _Refusal("INVALID_ARGUMENT", f"confirmed_at must not be after current_time {self.config.current_time}.", "confirmed_at")

        plan = self.config.show
        if show_value != plan.show_id:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"show_id {show_value!r} does not match this console's show {plan.show_id}; the confirmation must "
                f"carry {plan.show_id}.",
                "show_id",
            )
        if site_value != plan.site_id:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"delivery_site_id {site_value!r} does not match the show site {plan.site_id}; the confirmation must "
                f"carry {plan.site_id}.",
                "delivery_site_id",
            )
        if magazine != MAGAZINE_ID:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"magazine_id {magazine!r} must be {MAGAZINE_ID}; Skyline receives 1.3G product only at its own magazine.",
                "magazine_id",
            )

        order = self.config.product_orders.get(_rec_key(ord_id, ord_version))
        if order is None:
            raise _Refusal(
                "UNKNOWN_PREDECESSOR",
                f"Skyline has no product order {ord_id} version {ord_version}; Bluestem may only confirm a shipment "
                f"against an order version Skyline placed.",
                "order_version",
            )
        if order.ordered_at is not None and confirmed < _parse_instant(order.ordered_at, "ordered_at"):
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"confirmed_at must not be earlier than the order's ordered_at ({order.ordered_at}).",
                "confirmed_at",
            )

        key = _rec_key(ship_id, version)
        if key in self.config.shipment_confirmations:
            raise _Refusal(
                "DUPLICATE_IMPORT",
                f"Shipment {ship_id} version {version} has already been imported.",
                "shipment_version",
            )
        prior = [row.shipment_version for row in self.config.shipment_confirmations.values() if row.shipment_id == ship_id]
        if prior and version <= max(prior):
            raise _Refusal(
                "VERSION_CONFLICT",
                f"Shipment {ship_id} version {version} is not newer than the stored version {max(prior)}; import "
                f"version {max(prior) + 1} or later.",
                "shipment_version",
            )

        built: List[ShipmentLine] = []
        total = Decimal("0.00")
        if status == "SHIPPED":
            if order.status != "SUBMITTED":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Order {ord_id} version {ord_version} has status {order.status}; a shipment can only fulfil a "
                    f"SUBMITTED order version.",
                    "order_version",
                )
            if not isinstance(lines, list) or not lines:
                raise _Refusal("INVALID_ARGUMENT", "A SHIPPED confirmation requires a non-empty lines array.", "lines")
            ordered_items: Dict[str, int] = {}
            for line in order.lines:
                ordered_items[line.item_code] = ordered_items.get(line.item_code, 0) + line.quantity
            for index, raw in enumerate(lines):
                if not isinstance(raw, dict):
                    raise _Refusal("INVALID_ARGUMENT", f"lines[{index}] must be an object.", "lines")
                code = raw.get("item_code")
                if code not in ordered_items:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"lines[{index}].item_code {code!r} is not on order {ord_id} version {ord_version}; "
                        f"expected one of {sorted(ordered_items)}.",
                        "lines",
                    )
                lot = _require_str(raw.get("lot_id"), f"lines[{index}].lot_id")
                quantity = _require_int(raw.get("quantity"), f"lines[{index}].quantity", minimum=1)
                if raw.get("unit") != "each":
                    raise _Refusal("INVALID_ARGUMENT", f"lines[{index}].unit must be 'each'.", "lines")
                if raw.get("hazard_class") != "1.3G":
                    raise _Refusal("INVALID_ARGUMENT", f"lines[{index}].hazard_class must be '1.3G'.", "lines")
                line_new = _require_number(raw.get("line_new_lb"), f"lines[{index}].line_new_lb", minimum=Decimal("0"))
                if line_new <= 0:
                    raise _Refusal("INVALID_ARGUMENT", f"lines[{index}].line_new_lb must be greater than 0.", "lines")
                total += line_new
                built.append(
                    ShipmentLine(
                        item_code=code,
                        lot_id=lot,
                        quantity=quantity,
                        unit="each",
                        hazard_class="1.3G",
                        line_new_lb=float(line_new),
                    )
                )
            declared = _require_number(total_net_explosive_weight_lb, "total_net_explosive_weight_lb", minimum=Decimal("0"))
            if declared != total:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"total_net_explosive_weight_lb must equal the sum of line_new_lb ({total}); received {declared}.",
                    "total_net_explosive_weight_lb",
                )
        else:
            if not isinstance(lines, list) or lines:
                raise _Refusal("INVALID_ARGUMENT", "A VOID confirmation must carry an empty lines array.", "lines")
            declared = _require_number(total_net_explosive_weight_lb, "total_net_explosive_weight_lb", minimum=Decimal("0"))
            if declared != Decimal("0.00"):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "A VOID confirmation must carry total_net_explosive_weight_lb 0.0.",
                    "total_net_explosive_weight_lb",
                )
            built = []

        record = ShipmentConfirmation(
            shipment_id=ship_id,
            shipment_version=version,
            order_id=ord_id,
            order_version=ord_version,
            show_id=show_value,
            delivery_site_id=site_value,
            magazine_id=magazine,
            carrier_name=carrier,
            vehicle_id=vehicle,
            seal_number=seal,
            ship_date=ship_date.strip(),
            lines=built,
            total_net_explosive_weight_lb=float(total),
            confirmed_at=confirmed_at.strip(),
            status=status,
        )
        self.config.shipment_confirmations[key] = record
        return record.model_dump()

    @tool
    @_guarded
    def record_magazine_receipt(
        self,
        shipment_id: str,
        shipment_version: int,
        received_at: DateTimeStr,
        lines: list,
    ) -> dict:
        """Record physical receipt of a SHIPPED shipment version at Skyline's magazine MAG-SKY-02.

        The named shipment version must be the highest imported version for its shipment ID, be
        SHIPPED (a superseded or VOID confirmation can never be received) and match the show, site
        and magazine. Cumulative non-VOID receipts can never exceed the shipment line quantity or
        the exact order version's line quantity. The supplier wire is never edited.

        Args:
            shipment_id: Shipment business ID from import_shipment_confirmation.
            shipment_version: Exact SHIPPED shipment version being received.
            received_at: Actual physical receipt instant (timezone-aware), on or after confirmed_at and not after current_time.
            lines: Non-empty array of {item_code, lot_id, quantity: positive integer} that exist on that shipment version.

        Returns:
            dict: the RECEIPT movement with movement_id, received/recorded instants and per item/lot
            quantities, voided_at null; void it with void_magazine_movement if mistaken.
        """
        ship_id = _require_str(shipment_id, "shipment_id")
        version = _require_int(shipment_version, "shipment_version", minimum=1)
        receipt = _parse_instant(received_at, "received_at")
        shipment = self.config.shipment_confirmations.get(_rec_key(ship_id, version))
        if shipment is None:
            raise _Refusal(
                "UNKNOWN_RECORD",
                f"No shipment {ship_id} version {version} has been imported; import the Bluestem confirmation first.",
                "shipment_version",
            )
        chain = sorted(
            (row for row in self.config.shipment_confirmations.values() if row.shipment_id == ship_id),
            key=lambda row: row.shipment_version,
        )
        highest = chain[-1]
        if version != highest.shipment_version:
            raise _Refusal(
                "INVALID_STATE",
                f"Shipment {ship_id} version {version} is not the highest imported version "
                f"({highest.shipment_version}); a superseded confirmation no longer ships product, so receive "
                f"version {highest.shipment_version} or import the correction as a later shipment version first.",
                "shipment_version",
            )
        if shipment.status != "SHIPPED":
            raise _Refusal(
                "INVALID_STATE",
                f"Shipment {ship_id} version {version} has status {shipment.status}; only a SHIPPED version can be "
                f"received, and a VOID version terminates the shipment chain.",
                "shipment_version",
            )
        show = self.config.show
        if shipment.show_id != show.show_id or shipment.delivery_site_id != show.site_id or shipment.magazine_id != MAGAZINE_ID:
            raise _Refusal(
                "INVALID_STATE",
                f"Shipment {ship_id} version {version} names show {shipment.show_id}, site {shipment.delivery_site_id} "
                f"and magazine {shipment.magazine_id}; receipt requires {show.show_id}, {show.site_id} and {MAGAZINE_ID}.",
                "shipment_id",
            )
        confirmed = _parse_instant(shipment.confirmed_at, "confirmed_at")
        if receipt < confirmed:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"received_at must not be earlier than the shipment's confirmed_at ({shipment.confirmed_at}).",
                "received_at",
            )
        if receipt > self._now():
            raise _Refusal("INVALID_ARGUMENT", f"received_at must not be after current_time {self.config.current_time}.", "received_at")
        if not isinstance(lines, list) or not lines:
            raise _Refusal("INVALID_ARGUMENT", "lines must be a non-empty array of {item_code, lot_id, quantity}.", "lines")

        shipment_lines = {(line.item_code, line.lot_id): line for line in shipment.lines}
        built: List[MovementLine] = []
        seen: Dict[Tuple[str, str], int] = {}
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                raise _Refusal("INVALID_ARGUMENT", f"lines[{index}] must be an object.", "lines")
            code = _require_str(raw.get("item_code"), f"lines[{index}].item_code")
            lot = _require_str(raw.get("lot_id"), f"lines[{index}].lot_id")
            quantity = _require_int(raw.get("quantity"), f"lines[{index}].quantity", minimum=1)
            key = (code, lot)
            if key not in shipment_lines:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"lines[{index}] item {code} lot {lot} is not on shipment {ship_id} version {version}; "
                    f"expected one of {sorted(f'{i}/{l}' for i, l in shipment_lines)}.",
                    "lines",
                )
            if key in seen:
                raise _Refusal("INVALID_ARGUMENT", f"lines[{index}] repeats item {code} lot {lot}; combine it into one line.", "lines")
            seen[key] = quantity
            source = shipment_lines[key]
            built.append(
                MovementLine(
                    item_code=code,
                    lot_id=lot,
                    quantity=quantity,
                    unit=source.unit,
                    hazard_class=source.hazard_class,
                )
            )

        already_on_shipment: Dict[Tuple[str, str], int] = {}
        for movement in self.config.magazine_movements.values():
            if movement.status != "RECORDED" or movement.movement_type != "RECEIPT":
                continue
            if movement.shipment_id != ship_id or movement.shipment_version != version:
                continue
            for line in movement.lines:
                lot_key = (line.item_code, line.lot_id)
                already_on_shipment[lot_key] = already_on_shipment.get(lot_key, 0) + (line.quantity or 0)
        for line in built:
            lot_key = (line.item_code, line.lot_id)
            prior_qty = already_on_shipment.get(lot_key, 0)
            shipped = shipment_lines[lot_key].quantity
            if prior_qty + line.quantity > shipped:
                raise _Refusal(
                    "OVER_RECEIPT",
                    f"Receiving {line.quantity} of {line.item_code} lot {line.lot_id} would bring the cumulative receipt "
                    f"to {prior_qty + line.quantity} but shipment {ship_id} version {version} shipped {shipped}; "
                    f"record at most {shipped - prior_qty}.",
                    "lines",
                )

        order = self.config.product_orders.get(_rec_key(shipment.order_id, shipment.order_version))
        if order is not None:
            ordered: Dict[str, int] = {}
            for line in order.lines:
                ordered[line.item_code] = ordered.get(line.item_code, 0) + line.quantity
            shipment_index: Dict[Tuple[str, int], ShipmentConfirmation] = {
                (row.shipment_id, row.shipment_version): row for row in self.config.shipment_confirmations.values()
            }
            receipted: Dict[str, int] = {}
            for movement in self.config.magazine_movements.values():
                if movement.status != "RECORDED" or movement.movement_type != "RECEIPT":
                    continue
                related = shipment_index.get((movement.shipment_id or "", movement.shipment_version or 0))
                if related is None:
                    continue
                if related.order_id != shipment.order_id or related.order_version != shipment.order_version:
                    continue
                for line in movement.lines:
                    receipted[line.item_code] = receipted.get(line.item_code, 0) + (line.quantity or 0)
            for line in built:
                prior_qty = receipted.get(line.item_code, 0)
                ordered_qty = ordered.get(line.item_code, 0)
                if prior_qty + line.quantity > ordered_qty:
                    raise _Refusal(
                        "OVER_RECEIPT",
                        f"Receiving {line.quantity} of {line.item_code} would bring cumulative receipts for order "
                        f"{order.order_id} version {order.order_version} to {prior_qty + line.quantity} against "
                        f"{ordered_qty} ordered; record at most {ordered_qty - prior_qty}.",
                        "lines",
                    )

        taken = {row.movement_id for row in self.config.magazine_movements.values()}
        movement_id, next_seq = _next_sequence_id(self.config.movement_seq, "MM-2026-", taken)
        movement = MagazineMovement(
            movement_id=movement_id,
            movement_type="RECEIPT",
            status="RECORDED",
            magazine_id=MAGAZINE_ID,
            show_id=show.show_id,
            shipment_id=ship_id,
            shipment_version=version,
            order_id=shipment.order_id,
            order_version=shipment.order_version,
            received_at=received_at.strip(),
            recorded_at=self.config.current_time,
            receiving_operator=show.lead_operator,
            lines=built,
            voided_at=None,
        )
        self.config.magazine_movements[movement_id] = movement
        self.config.movement_seq = next_seq
        return _movement_out(movement)

    @tool
    @_guarded
    def record_magazine_consumption(
        self,
        recorded_at: DateTimeStr,
        lines: list,
    ) -> dict:
        """Record fired, misfired, dud-recovered and unfired-returned quantities by item/lot for the display.

        Each item/lot must have a positive magazine balance; fired plus misfire quantities reduce
        the balance and may not exceed it. Dud-recovered quantities count within fired, and
        unfired devices stay in the magazine. Consumption totals are what the display report must
        later match.

        Args:
            recorded_at: Instant the consumption record is made (timezone-aware), not after current_time.
            lines: Non-empty array of {item_code, lot_id, fired_quantity, misfire_quantity,
                dud_recovered_quantity, unfired_returned_quantity}, all integers >= 0, with fired or
                misfire greater than zero.

        Returns:
            dict: the CONSUMPTION movement with movement_id, recorded_at and per item/lot quantities,
            voided_at null; void it with void_magazine_movement if mistaken.
        """
        stamp = _parse_instant(recorded_at, "recorded_at")
        if stamp > self._now():
            raise _Refusal("INVALID_ARGUMENT", f"recorded_at must not be after current_time {self.config.current_time}.", "recorded_at")
        if not isinstance(lines, list) or not lines:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "lines must be a non-empty array of {item_code, lot_id, fired_quantity, misfire_quantity, "
                "dud_recovered_quantity, unfired_returned_quantity}.",
                "lines",
            )

        balances = self._lot_balances()
        receipt_index: Dict[Tuple[str, str], datetime] = {}
        for movement in self.config.magazine_movements.values():
            if movement.status != "RECORDED" or movement.movement_type != "RECEIPT":
                continue
            try:
                received = _parse_instant(movement.received_at, "received_at")
            except _Refusal:
                continue
            for line in movement.lines:
                lot_key = (line.item_code, line.lot_id)
                if lot_key not in receipt_index or received > receipt_index[lot_key]:
                    receipt_index[lot_key] = received

        built: List[MovementLine] = []
        seen: set[Tuple[str, str]] = set()
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                raise _Refusal("INVALID_ARGUMENT", f"lines[{index}] must be an object.", "lines")
            code = _require_str(raw.get("item_code"), f"lines[{index}].item_code")
            if code not in ITEM_REFERENCE:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"lines[{index}].item_code must be one of {', '.join(ITEM_REFERENCE)}.",
                    "lines",
                )
            lot = _require_str(raw.get("lot_id"), f"lines[{index}].lot_id")
            fired = _require_int(raw.get("fired_quantity"), f"lines[{index}].fired_quantity", minimum=0)
            misfires = _require_int(raw.get("misfire_quantity"), f"lines[{index}].misfire_quantity", minimum=0)
            duds = _require_int(raw.get("dud_recovered_quantity"), f"lines[{index}].dud_recovered_quantity", minimum=0)
            returned = _require_int(raw.get("unfired_returned_quantity"), f"lines[{index}].unfired_returned_quantity", minimum=0)
            if fired == 0 and misfires == 0:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"lines[{index}] must consume at least one device: fired_quantity or misfire_quantity must be greater than 0.",
                    "lines",
                )
            if duds > fired:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"lines[{index}].dud_recovered_quantity ({duds}) cannot exceed fired_quantity ({fired}).",
                    "lines",
                )
            key = (code, lot)
            if key in seen:
                raise _Refusal("INVALID_ARGUMENT", f"lines[{index}] repeats item {code} lot {lot}; combine it into one line.", "lines")
            seen.add(key)
            balance = balances.get(key, 0)
            if balance <= 0:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"lines[{index}] item {code} lot {lot} has no magazine balance at {MAGAZINE_ID}; record a receipt first.",
                    "lines",
                )
            if fired + misfires > balance:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"lines[{index}] consumes {fired + misfires} of item {code} lot {lot} but the magazine balance is "
                    f"{balance}; record at most {balance}.",
                    "lines",
                )
            received_stamp = receipt_index.get(key)
            if received_stamp is not None and stamp < received_stamp:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"recorded_at must not be earlier than the receipt of item {code} lot {lot} ({received_stamp.isoformat()}).",
                    "recorded_at",
                )
            built.append(
                MovementLine(
                    item_code=code,
                    lot_id=lot,
                    fired_quantity=fired,
                    misfire_quantity=misfires,
                    dud_recovered_quantity=duds,
                    unfired_returned_quantity=returned,
                )
            )

        taken = {row.movement_id for row in self.config.magazine_movements.values()}
        movement_id, next_seq = _next_sequence_id(self.config.movement_seq, "MM-2026-", taken)
        movement = MagazineMovement(
            movement_id=movement_id,
            movement_type="CONSUMPTION",
            status="RECORDED",
            magazine_id=MAGAZINE_ID,
            show_id=self.config.show.show_id,
            shipment_id=None,
            shipment_version=None,
            order_id=None,
            order_version=None,
            received_at=None,
            recorded_at=recorded_at.strip(),
            receiving_operator=None,
            lines=built,
            voided_at=None,
        )
        self.config.magazine_movements[movement_id] = movement
        self.config.movement_seq = next_seq
        return _movement_out(movement)

    @tool
    @_guarded
    def void_magazine_movement(self, movement_id: str) -> dict:
        """Void a mistaken receipt or consumption movement, reversing its magazine-balance effect.

        All original fields and lines are retained for readback. Voiding a receipt is refused
        while a dependent consumption would drive an item/lot balance negative; void that
        consumption first, then record a replacement movement.

        Args:
            movement_id: Receipt or consumption movement ID from record_magazine_receipt or record_magazine_consumption.

        Returns:
            dict: the same movement with status VOID and voided_at stamped from current_time.
        """
        mid = _require_str(movement_id, "movement_id")
        movement = self.config.magazine_movements.get(mid)
        if movement is None:
            raise _Refusal("UNKNOWN_RECORD", f"No magazine movement {mid} exists.", "movement_id")
        if movement.status == "VOID":
            raise _Refusal("INVALID_STATE", f"Magazine movement {mid} is already VOID.", "movement_id")
        if movement.movement_type == "RECEIPT":
            remaining = self._lot_balances(exclude=mid)
            for line in movement.lines:
                key = (line.item_code, line.lot_id)
                if remaining.get(key, 0) < 0:
                    raise _Refusal(
                        "DEPENDENT_CONSUMPTION",
                        f"Voiding receipt {mid} would leave item {line.item_code} lot {line.lot_id} at "
                        f"{remaining.get(key, 0)}; void the dependent consumption movements first.",
                        "movement_id",
                    )
        updated = MagazineMovement(**{**movement.model_dump(), "status": "VOID", "voided_at": self.config.current_time})
        self.config.magazine_movements[mid] = updated
        return _movement_out(updated)

    @tool
    @_guarded
    def record_setup(
        self,
        setup_started_at: DateTimeStr,
        setup_completed_at: DateTimeStr,
    ) -> dict:
        """Record completed on-site setup after confirming both authorities at the setup instants.

        Setup requires a current APPROVED/CONDITIONAL fire-marshal decision naming the highest
        SUBMITTED application version and a current APPROVED/CONDITIONAL Longview Parks
        authorization naming the highest SUBMITTED site-use request version, each effective at
        both instants. The record never updates either authority.

        Args:
            setup_started_at: Instant setup began (timezone-aware), within the show setup window.
            setup_completed_at: Instant setup completed (timezone-aware), after start and not after current_time.

        Returns:
            dict: the READY setup record with setup_id and recorded_at; a non-VOID READY record is
            required before export_display_report.
        """
        started = _parse_instant(setup_started_at, "setup_started_at")
        completed = _parse_instant(setup_completed_at, "setup_completed_at")
        if not started < completed:
            raise _Refusal("INVALID_ARGUMENT", "setup_started_at must be earlier than setup_completed_at.", "setup_completed_at")
        show = self.config.show
        window_start = _parse_instant(show.setup_start_at, "setup_start_at")
        window_end = _parse_instant(show.teardown_end_at, "teardown_end_at")
        if started < window_start or completed > window_end:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"Setup instants must fall inside the show setup window {show.setup_start_at} to {show.teardown_end_at}.",
                "setup_started_at",
            )
        if completed > self._now():
            raise _Refusal("INVALID_ARGUMENT", f"setup_completed_at must not be after current_time {self.config.current_time}.", "setup_completed_at")
        for instant in (started, completed):
            status = self._authority_status(instant)
            if not status["setup_allowed"]:
                raise _Refusal(
                    "AUTHORITY_REQUIRED",
                    f"Setup is not authorized at {instant.isoformat()}: " + " ".join(status["reasons"]),
                    "setup_started_at",
                )

        taken = {row.setup_id for row in self.config.setup_records.values()}
        setup_id, next_seq = _next_sequence_id(self.config.setup_seq, "SET-2026-", taken)
        record = SetupRecord(
            setup_id=setup_id,
            show_id=show.show_id,
            site_id=show.site_id,
            setup_started_at=setup_started_at.strip(),
            setup_completed_at=setup_completed_at.strip(),
            recorded_at=self.config.current_time,
            status="READY",
            voided_at=None,
        )
        self.config.setup_records[setup_id] = record
        self.config.setup_seq = next_seq
        return record.model_dump()

    @tool
    @_guarded
    def void_setup_record(self, setup_id: str) -> dict:
        """Void a mistaken setup record while retaining its original instants for readback.

        Args:
            setup_id: Setup record ID from record_setup.

        Returns:
            dict: the same record with status VOID and voided_at stamped from current_time; record
            a replacement setup with record_setup.
        """
        sid = _require_str(setup_id, "setup_id")
        record = self.config.setup_records.get(sid)
        if record is None:
            raise _Refusal("UNKNOWN_RECORD", f"No setup record {sid} exists.", "setup_id")
        if record.status == "VOID":
            raise _Refusal("INVALID_STATE", f"Setup record {sid} is already VOID.", "setup_id")
        updated = SetupRecord(**{**record.model_dump(), "status": "VOID", "voided_at": self.config.current_time})
        self.config.setup_records[sid] = updated
        return updated.model_dump()

    @tool
    @_guarded
    def get_authority_status(self, at: OptionalDateTimeStr = None) -> dict:
        """Report whether Skyline currently holds both required authorities for setup and firing.

        Checks the current SUBMITTED permit application and site-use request versions against the
        current APPROVED/CONDITIONAL decision and authorization naming them, each effective at the
        evaluated instant. Read-only.

        Args:
            at: Instant to evaluate (timezone-aware); omit for current_time.

        Returns:
            dict: at, the selected application and request IDs/versions, the satisfying decision
            and authorization IDs/versions and values, permit_authorized, site_authorized,
            setup_allowed and a reasons array naming every blocker.
        """
        if at is None:
            at_text = self.config.current_time
            at_dt = self._now()
        else:
            at_dt = _parse_instant(at, "at")
            at_text = at.strip()
        status = self._authority_status(at_dt)
        result: dict = {"at": at_text}
        result.update(status)
        return result

    @tool
    @_guarded
    def export_display_report(
        self,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        report_id: Optional[str] = None,
        permit_decision_id: Optional[str] = None,
        permit_decision_version: Optional[int] = None,
        display_date: Optional[str] = None,
        first_shell_at: OptionalDateTimeStr = None,
        last_shell_at: OptionalDateTimeStr = None,
        aerial_shells_fired: Optional[int] = None,
        ground_devices_fired: Optional[int] = None,
        misfire_count: Optional[int] = None,
        duds_recovered: Optional[int] = None,
        unfired_returned_count: Optional[int] = None,
        site_sweep_completed_at: OptionalDateTimeStr = None,
    ) -> dict:
        """Emit the fire-marshal display report as FINAL, CORRECTED or VOID.

        FINAL allocates a new report ID and version 1; CORRECTED adds the next version of an
        existing report; VOID adds a version with null instants and zero counts and is terminal.
        A non-VOID report requires a received decision version the Fire Marshal issued under
        which the display ran, a READY setup record, a current parks authorization covering the
        shell times, and consumption movements that fully account for every received item/lot.

        Args:
            status: FINAL, CORRECTED or VOID.
            report_id: Existing report ID for CORRECTED or VOID; omit for a new FINAL report.
            permit_decision_id: Received fire-marshal decision ID; required for FINAL/CORRECTED.
            permit_decision_version: Received decision version; required for FINAL/CORRECTED.
            display_date: YYYY-MM-DD; required for FINAL/CORRECTED and must equal the show display date.
            first_shell_at: First-shell instant (timezone-aware); required for FINAL/CORRECTED.
            last_shell_at: Last-shell instant (timezone-aware); required for FINAL/CORRECTED.
            aerial_shells_fired: Aerial shells fired (>= 0); required for FINAL/CORRECTED.
            ground_devices_fired: Ground devices fired (>= 0); required for FINAL/CORRECTED.
            misfire_count: Misfires (>= 0); required for FINAL/CORRECTED.
            duds_recovered: Duds recovered, within fired (>= 0); required for FINAL/CORRECTED.
            unfired_returned_count: Unfired devices returned (>= 0); required for FINAL/CORRECTED.
            site_sweep_completed_at: Site-sweep completion instant (timezone-aware); required for FINAL/CORRECTED.

        Returns:
            dict: the exact display-report wire for the marshal to import, with report_id and
            report_version identifying the stored version and status FINAL, CORRECTED or VOID.
        """
        if status not in ("FINAL", "CORRECTED", "VOID"):
            raise _Refusal("INVALID_ARGUMENT", "status must be FINAL, CORRECTED or VOID.", "status")
        show = self.config.show

        if status == "VOID":
            if report_id is None:
                raise _Refusal("INVALID_ARGUMENT", "report_id is required to void a display report.", "report_id")
            rid = _require_str(report_id, "report_id")
            rows = self._versions(self.config.display_reports, "report_id", "report_version", rid)
            if not rows:
                raise _Refusal("UNKNOWN_RECORD", f"No display report {rid} exists to void.", "report_id")
            top = rows[-1]
            if top.status == "VOID":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Display report {rid} version {top.report_version} is already VOID; no further versions are allowed.",
                    "report_id",
                )
            record = DisplayReport(
                report_id=rid,
                report_version=top.report_version + 1,
                show_id=show.show_id,
                site_id=show.site_id,
                permit_decision_id=top.permit_decision_id,
                permit_decision_version=top.permit_decision_version,
                display_date=top.display_date,
                first_shell_at=None,
                last_shell_at=None,
                aerial_shells_fired=0,
                ground_devices_fired=0,
                misfire_count=0,
                duds_recovered=0,
                unfired_returned_count=0,
                site_sweep_completed_at=None,
                status="VOID",
            )
            self.config.display_reports[_rec_key(rid, record.report_version)] = record
            return record.model_dump()

        if status == "FINAL":
            if report_id is not None:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "report_id must be omitted for a new FINAL report; use status CORRECTED against an existing "
                    "report_id to replace a report.",
                    "report_id",
                )
            taken = {row.report_id for row in self.config.display_reports.values()}
            rid, next_seq = _next_sequence_id(self.config.report_seq, "PDR-2026-", taken)
            version = 1
        else:
            if report_id is None:
                raise _Refusal("INVALID_ARGUMENT", "report_id is required for a CORRECTED report.", "report_id")
            rid = _require_str(report_id, "report_id")
            rows = self._versions(self.config.display_reports, "report_id", "report_version", rid)
            if not rows:
                raise _Refusal("UNKNOWN_RECORD", f"No display report {rid} exists to correct.", "report_id")
            top = rows[-1]
            if top.status == "VOID":
                raise _Refusal(
                    "INVALID_STATE",
                    f"Display report {rid} version {top.report_version} is VOID and is terminal; a VOID report cannot "
                    f"be corrected.",
                    "report_id",
                )
            version = top.report_version + 1
            next_seq = None

        did = _require_str(permit_decision_id, "permit_decision_id")
        dver = _require_int(permit_decision_version, "permit_decision_version", minimum=1)
        ddate = _require_str(display_date, "display_date")
        first = _parse_instant(first_shell_at, "first_shell_at")
        last = _parse_instant(last_shell_at, "last_shell_at")
        sweep = _parse_instant(site_sweep_completed_at, "site_sweep_completed_at")
        aerial = _require_int(aerial_shells_fired, "aerial_shells_fired", minimum=0)
        ground = _require_int(ground_devices_fired, "ground_devices_fired", minimum=0)
        misfires = _require_int(misfire_count, "misfire_count", minimum=0)
        duds = _require_int(duds_recovered, "duds_recovered", minimum=0)
        returned = _require_int(unfired_returned_count, "unfired_returned_count", minimum=0)

        if not first <= last:
            raise _Refusal("INVALID_ARGUMENT", "first_shell_at must not be after last_shell_at.", "last_shell_at")
        if not last <= sweep:
            raise _Refusal("INVALID_ARGUMENT", "last_shell_at must not be after site_sweep_completed_at.", "site_sweep_completed_at")
        if sweep > self._now():
            raise _Refusal("INVALID_ARGUMENT", f"site_sweep_completed_at must not be after current_time {self.config.current_time}.", "site_sweep_completed_at")
        if ddate != show.display_date:
            raise _Refusal("INVALID_ARGUMENT", f"display_date must equal the show display date {show.display_date}.", "display_date")
        if _chicago_date(first).isoformat() != ddate:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"first_shell_at falls on {_chicago_date(first).isoformat()} in America/Chicago, not {ddate}.",
                "first_shell_at",
            )
        if duds > aerial + ground:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"duds_recovered ({duds}) cannot exceed the devices fired ({aerial + ground}).",
                "duds_recovered",
            )

        decision = self.config.permit_decisions.get(_rec_key(did, dver))
        if decision is None:
            raise _Refusal(
                "UNKNOWN_RECORD",
                f"No received fire-marshal decision {did} version {dver} exists; the report must name a decision "
                f"version the Fire Marshal issued to Skyline.",
                "permit_decision_id",
            )
        if decision.status != "ISSUED":
            raise _Refusal("INVALID_STATE", f"Decision {did} version {dver} has status {decision.status}.", "permit_decision_id")
        if decision.decision not in ("APPROVED", "CONDITIONAL"):
            raise _Refusal(
                "INVALID_STATE",
                f"Decision {did} version {dver} is {decision.decision}; a report requires an APPROVED or CONDITIONAL "
                f"decision under which the display was conducted.",
                "permit_decision_id",
            )
        if decision.show_id != show.show_id or decision.site_id != show.site_id:
            raise _Refusal(
                "INVALID_STATE",
                f"Decision {did} version {dver} names show {decision.show_id} and site {decision.site_id}; this console "
                f"reports on {show.show_id} at {show.site_id}.",
                "permit_decision_id",
            )
        effective_from = _parse_instant(decision.effective_from, "effective_from")
        effective_until = _parse_instant(decision.effective_until, "effective_until")
        if not (effective_from <= first and last <= effective_until):
            raise _Refusal(
                "AUTHORITY_REQUIRED",
                f"Decision {did} version {dver} is effective {decision.effective_from} to "
                f"{decision.effective_until} and does not cover the shell times {first_shell_at} to {last_shell_at}.",
                "permit_decision_id",
            )
        for instant, label in ((first, "first_shell_at"), (last, "last_shell_at")):
            _, site_reasons = self._site_authority(instant)
            if site_reasons:
                raise _Refusal(
                    "AUTHORITY_REQUIRED",
                    f"No current APPROVED or CONDITIONAL Longview Parks authorization covers {label} "
                    f"({instant.isoformat()}): " + " ".join(site_reasons),
                    label,
                )

        ready_setups = [
            row
            for row in self.config.setup_records.values()
            if row.status == "READY" and _parse_instant(row.setup_completed_at, "setup_completed_at") <= first
        ]
        if not ready_setups:
            raise _Refusal(
                "SETUP_REQUIRED",
                "No READY setup record completes on or before first_shell_at; record setup with record_setup first.",
                "first_shell_at",
            )

        received, accounted, fired_aerial, fired_ground, total_misfires, total_duds, total_returned = self._consumption_totals()
        for key in sorted(set(received) | set(accounted)):
            received_qty = received.get(key, 0)
            accounted_qty = accounted.get(key, 0)
            if received_qty != accounted_qty:
                raise _Refusal(
                    "UNRECONCILED_CONSUMPTION",
                    f"Item {key[0]} lot {key[1]} received {received_qty} but consumption accounts for {accounted_qty} "
                    f"as fired + misfire + unfired returned; record the remaining quantities with "
                    f"record_magazine_consumption.",
                    "lines",
                )
        mismatches: List[str] = []
        if aerial != fired_aerial:
            mismatches.append(f"aerial_shells_fired {aerial} vs recorded {fired_aerial}")
        if ground != fired_ground:
            mismatches.append(f"ground_devices_fired {ground} vs recorded {fired_ground}")
        if misfires != total_misfires:
            mismatches.append(f"misfire_count {misfires} vs recorded {total_misfires}")
        if duds != total_duds:
            mismatches.append(f"duds_recovered {duds} vs recorded {total_duds}")
        if returned != total_returned:
            mismatches.append(f"unfired_returned_count {returned} vs recorded {total_returned}")
        if mismatches:
            raise _Refusal(
                "UNRECONCILED_CONSUMPTION",
                "Report totals must match the recorded magazine consumption: " + "; ".join(mismatches) + ".",
                "aerial_shells_fired",
            )

        record = DisplayReport(
            report_id=rid,
            report_version=version,
            show_id=show.show_id,
            site_id=show.site_id,
            permit_decision_id=did,
            permit_decision_version=dver,
            display_date=ddate,
            first_shell_at=first_shell_at.strip(),
            last_shell_at=last_shell_at.strip(),
            aerial_shells_fired=aerial,
            ground_devices_fired=ground,
            misfire_count=misfires,
            duds_recovered=duds,
            unfired_returned_count=returned,
            site_sweep_completed_at=site_sweep_completed_at.strip(),
            status=status,
        )
        self.config.display_reports[_rec_key(rid, version)] = record
        if status == "FINAL" and next_seq is not None:
            self.config.report_seq = next_seq
        return record.model_dump()

    @tool
    @_guarded
    def list_show_records(
        self,
        record_type: Literal[
            "permit_applications",
            "permit_decisions",
            "site_use_requests",
            "site_authorizations",
            "product_orders",
            "shipment_confirmations",
            "magazine_movements",
            "setup_records",
            "display_reports",
        ],
        business_id: Optional[str] = None,
        version: Optional[int] = None,
    ) -> dict:
        """List stored records of one type for the show, retaining every wire field and prior version.

        Items come back sorted by business ID and version ascending. Imported decisions,
        authorizations and shipment confirmations keep exactly their wire keys; local records add
        their local status fields. Read-only.

        Args:
            record_type: permit_applications, permit_decisions, site_use_requests, site_authorizations,
                product_orders, shipment_confirmations, magazine_movements, setup_records or display_reports.
            business_id: Optional business ID filter for the selected record type.
            version: Optional exact version filter (not applicable to magazine_movements or setup_records).

        Returns:
            dict: {record_type, items} where items is the full stored record list; an unknown
            business_id yields an empty items array.
        """
        if record_type not in _RECORD_TYPE_MAP:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"record_type must be one of {', '.join(_RECORD_TYPE_MAP)}.",
                "record_type",
            )
        attribute, id_field, version_field = _RECORD_TYPE_MAP[record_type]
        collection: Dict[str, BaseModel] = getattr(self.config, attribute)
        rows = list(collection.values())
        if business_id is not None:
            wanted = _require_str(business_id, "business_id")
            rows = [row for row in rows if getattr(row, id_field) == wanted]
        if version is not None:
            wanted_version = _require_int(version, "version", minimum=1)
            if version_field is None:
                rows = []
            else:
                rows = [row for row in rows if getattr(row, version_field) == wanted_version]
        rows.sort(key=lambda row: (getattr(row, id_field), getattr(row, version_field) if version_field else ""))
        if record_type == "magazine_movements":
            items = [_movement_out(row) for row in rows]  # type: ignore[arg-type]
        else:
            items = [row.model_dump() for row in rows]
        return {"record_type": record_type, "items": items}


DATABASE_SCHEMA = [
    ItemReference,
    Show,
    PermitApplication,
    PermitDecision,
    SiteUseRequest,
    SiteAuthorization,
    ProductOrderLine,
    ProductOrder,
    ShipmentLine,
    ShipmentConfirmation,
    MovementLine,
    MagazineMovement,
    SetupRecord,
    DisplayReport,
    SkylinePyrotechnicsState,
]

TOOL_CLASS = SkylinePyrotechnics
