"""ContoocookHauling: the log-transport dispatch workspace for the Cold Brook Tract 7 sale.

Contoocook Log Transport (HAUL-0009) imports North Branch Logging load tickets, assigns
trucks, trailers and drivers, records landing pickup custody, exports delivery
confirmations to Kearsarge Sawmill, and reconciles the mill's scale tickets.
"""

import math
from datetime import date, datetime, time as dtime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

UTC = timezone.utc

try:  # pragma: no cover - zoneinfo may be unavailable without tzdata
    from zoneinfo import ZoneInfo

    _EASTERN_ZONE = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN_ZONE = None


# --------------------------------------------------------------------------- errors
class _Refusal(Exception):
    """Internal controlled refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


# --------------------------------------------------------------------------- time
def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _eastern_date(dt: datetime) -> date:
    """America/New_York calendar date of a UTC instant."""
    if _EASTERN_ZONE is not None:
        try:
            return dt.astimezone(_EASTERN_ZONE).date()
        except Exception:  # pragma: no cover
            pass
    start = datetime.combine(_nth_sunday(dt.year, 3, 2), dtime(7, 0), tzinfo=UTC)
    end = datetime.combine(_nth_sunday(dt.year, 11, 1), dtime(6, 0), tzinfo=UTC)
    hours = -4 if start <= dt < end else -5
    return (dt + timedelta(hours=hours)).date()


def _parse_iso(value, field: str) -> datetime:
    """Parse an ISO 8601 UTC timestamp into an aware UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_input", f"{field} must be an ISO 8601 UTC timestamp string.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_input",
            f"{field} must be an ISO 8601 timestamp such as 2026-06-18T12:30:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal("invalid_input", f"{field} must carry a UTC offset, for example 2026-06-18T12:30:00Z.", field)
    if parsed.utcoffset() != timedelta(0):
        raise _Refusal("invalid_input", f"{field} must be UTC (offset +00:00).", field)
    return parsed.astimezone(UTC)


def _fmt(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _check_tons(value, field: str) -> float:
    """Validate a one-decimal US short ton quantity and return it as a float."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("invalid_input", f"{field} must be a decimal number of US short tons.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("invalid_input", f"{field} must be a finite number.", field)
    if number < 0:
        raise _Refusal("invalid_input", f"{field} cannot be negative.", field)
    try:
        decimal_value = _dec(value)
        quantized = decimal_value.quantize(Decimal("0.1"))
    except (InvalidOperation, ArithmeticError):
        raise _Refusal("invalid_input", f"{field} is out of range for a US short ton quantity.", field)
    if decimal_value != quantized:
        raise _Refusal(
            "invalid_input",
            f"{field} must be given to one decimal place of a US short ton, for example 24.8.",
            field,
        )
    return number


# --------------------------------------------------------------------------- schema
class Truck(BaseModel):
    truck_id: str = Field(description="Local truck identifier.")
    plate: str = Field(description="Local plate label.")
    configuration: str = Field(description="Local tractor configuration description.")
    active: bool = Field(default=True, description="Whether the truck may be assigned.")


class Trailer(BaseModel):
    trailer_id: str = Field(description="Local trailer identifier.")
    plate: str = Field(description="Local plate label.")
    trailer_type: str = Field(default="LOG_POLE", description="Trailer type; log pole trailers haul logs.")
    active: bool = Field(default=True, description="Whether the trailer may be assigned.")


class Driver(BaseModel):
    driver_id: str = Field(description="Local driver identifier.")
    name: str = Field(description="Driver display name.")
    cdl_class: str = Field(description="CDL class label.")
    cdl_expires_on: str = Field(description="CDL expiry calendar date, YYYY-MM-DD, evaluated in America/New_York.")
    active: bool = Field(default=True, description="Whether the driver may be assigned.")


class HaulScopeReference(BaseModel):
    sale_id: str = Field(default="TS-2026-014", description="Shared sale identifier.")
    tract_id: str = Field(default="MR-07", description="Shared tract identifier.")
    landowner_id: str = Field(default="OWN-0042", description="Shared landowner identifier.")
    logger_id: str = Field(default="LOG-0018", description="Shared logger identifier.")
    hauler_id: str = Field(default="HAUL-0009", description="Shared hauler identifier.")
    mill_id: str = Field(default="MILL-0003", description="Shared destination mill identifier.")
    town_id: str = Field(default="TOWN-MAPLE-RIDGE", description="Shared town identifier.")
    acres: float = Field(default=42.5, ge=0, description="Sale acreage.")
    harvest_start_date: str = Field(default="2026-06-15", description="Harvest window start calendar date.")
    harvest_end_date: str = Field(default="2026-08-31", description="Harvest window end calendar date.")
    species_codes: List[Literal["SPF", "HEM", "HWD"]] = Field(
        default_factory=lambda: ["SPF", "HEM", "HWD"],
        description="Species codes authorized for this sale.",
    )
    product_codes: List[Literal["SAWLOG", "PULP"]] = Field(
        default_factory=lambda: ["SAWLOG", "PULP"],
        description="Product codes authorized for this sale.",
    )
    currency: str = Field(default="USD", description="Settlement currency of the sale.")
    mill_name: str = Field(default="Kearsarge Sawmill", description="Destination mill display name.")
    mill_time_zone: str = Field(default="America/New_York", description="Destination mill IANA time zone.")


class LoadTicketVersion(BaseModel):
    load_ticket_id: str = Field(description="Logger-owned load-ticket business identifier.")
    ticket_version: int = Field(ge=1, description="Version of this load_ticket_id; the highest is current.")
    sale_id: str = Field(description="Shared sale identifier.")
    tract_id: str = Field(description="Shared tract identifier.")
    logger_id: str = Field(description="Logger identifier.")
    hauler_id: str = Field(description="Hauler identifier.")
    mill_id: str = Field(description="Destination mill identifier.")
    species_code: Literal["SPF", "HEM", "HWD"] = Field(description="Species code authorized for this sale.")
    product_code: Literal["SAWLOG", "PULP"] = Field(description="Product code authorized for this sale.")
    volume_bf: int = Field(ge=1, description="Integer board feet under the International 1/4-inch rule.")
    loaded_at: str = Field(description="Loading event time, ISO 8601 UTC.")
    load_status: Literal["LOADED", "VOID"] = Field(description="LOADED or VOID.")
    received_at: str = Field(description="Local import time, ISO 8601 UTC.")
    is_current: bool = Field(default=False, description="True only for the highest stored ticket_version.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately lower version, or null.")


class HaulAssignment(BaseModel):
    assignment_id: str = Field(description="Local dispatch identifier.")
    load_ticket_id: str = Field(description="Bound load-ticket business identifier.")
    ticket_version: int = Field(ge=1, description="Exact load-ticket version bound at assignment.")
    truck_id: str = Field(description="Assigned active truck reference.")
    trailer_id: str = Field(description="Assigned active log-pole trailer reference.")
    driver_id: str = Field(description="Assigned active driver reference.")
    assigned_at: str = Field(description="Assignment time, ISO 8601 UTC.")
    status: Literal["ACTIVE", "CANCELLED"] = Field(default="ACTIVE", description="ACTIVE or CANCELLED.")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation time, ISO 8601 UTC, or null.")
    cancel_reason: Optional[str] = Field(default=None, description="Reason supplied on cancellation, or null.")


class PickupCustody(BaseModel):
    custody_id: str = Field(description="Local pickup-custody identifier.")
    custody_version: int = Field(ge=1, description="Version of this custody_id; the highest is current.")
    assignment_id: str = Field(description="Assignment that authorized the pickup.")
    load_ticket_id: str = Field(description="Load-ticket business identifier.")
    ticket_version: int = Field(ge=1, description="Load-ticket version current at pickup.")
    picked_up_at: str = Field(description="Landing pickup time, ISO 8601 UTC.")
    seal_number: Optional[str] = Field(default=None, description="Seal applied at pickup, or null.")
    truck_id: str = Field(description="Truck snapshot at pickup.")
    trailer_id: str = Field(description="Trailer snapshot at pickup.")
    driver_id: str = Field(description="Driver snapshot at pickup.")
    recorded_at: str = Field(description="Local record time, ISO 8601 UTC.")
    status: Literal["ACTIVE", "VOID"] = Field(default="ACTIVE", description="ACTIVE or VOID.")
    voided_at: Optional[str] = Field(default=None, description="Void time, ISO 8601 UTC, or null.")
    void_reason: Optional[str] = Field(default=None, description="Reason recorded on void, or null.")
    is_current: bool = Field(default=False, description="True only for the highest custody_version.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately lower custody_version, or null.")


class DeliveryConfirmation(BaseModel):
    delivery_id: str = Field(description="Hauler-owned delivery-confirmation business identifier.")
    delivery_version: int = Field(ge=1, description="Version of this delivery_id.")
    load_ticket_id: str = Field(description="Source load-ticket business identifier.")
    load_ticket_version: int = Field(ge=1, description="Load-ticket version cited by this delivery version.")
    sale_id: str = Field(description="Copied shared sale identifier.")
    tract_id: str = Field(description="Copied shared tract identifier.")
    logger_id: str = Field(description="Copied logger identifier.")
    hauler_id: str = Field(description="Copied hauler identifier.")
    mill_id: str = Field(description="Copied destination mill identifier.")
    species_code: Literal["SPF", "HEM", "HWD"] = Field(description="Copied load-ticket species code.")
    product_code: Literal["SAWLOG", "PULP"] = Field(description="Copied load-ticket product code.")
    volume_bf: int = Field(ge=0, description="Copied load-ticket volume in board feet.")
    weight_tons: float = Field(ge=0, description="Hauler-declared US short tons to one decimal place.")
    seal_number: Optional[str] = Field(default=None, description="Seal copied from pickup custody, or null.")
    delivered_at: str = Field(description="Mill scale-house delivery time, ISO 8601 UTC.")
    custody_status: Literal["DELIVERED", "REJECTED", "SHORT"] = Field(description="Custody outcome at the mill.")
    state: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(default="DRAFT", description="Local state.")
    pickup_custody_id: str = Field(description="Pickup custody used to prepare this version.")
    pickup_custody_version: int = Field(ge=1, description="Pickup custody version cited by this version.")
    created_at: str = Field(description="Local creation time, ISO 8601 UTC.")
    updated_at: str = Field(description="Local last-update time, ISO 8601 UTC.")
    exported_at: Optional[str] = Field(default=None, description="Export time, ISO 8601 UTC, or null.")
    discarded_at: Optional[str] = Field(default=None, description="Discard time, ISO 8601 UTC, or null.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately lower exported version, or null.")
    is_current: bool = Field(default=False, description="True only for the highest exported version.")


class ScaleTicketVersion(BaseModel):
    scale_ticket_id: str = Field(description="Mill-owned scale-ticket business identifier.")
    scale_version: int = Field(ge=1, description="Version of this scale_ticket_id; the highest is current.")
    delivery_id: str = Field(description="Cited delivery-confirmation business identifier.")
    delivery_version: int = Field(ge=1, description="Cited delivery-confirmation version.")
    load_ticket_id: str = Field(description="Cited load-ticket business identifier.")
    load_ticket_version: int = Field(ge=1, description="Cited load-ticket version.")
    sale_id: str = Field(description="Shared sale identifier.")
    tract_id: str = Field(description="Shared tract identifier.")
    logger_id: str = Field(description="Logger identifier.")
    hauler_id: str = Field(description="Hauler identifier.")
    mill_id: str = Field(description="Mill identifier.")
    species_code: Literal["SPF", "HEM", "HWD"] = Field(description="Mill-cited species code.")
    product_code: Literal["SAWLOG", "PULP"] = Field(description="Mill-cited product code.")
    scale_volume_bf: int = Field(ge=0, description="Integer scaled board feet, International 1/4-inch rule.")
    weight_tons: float = Field(ge=0, description="Mill scale weight in US short tons to one decimal place.")
    grade_code: Literal["F1", "F2", "F3", "PULP"] = Field(description="Mill grade code.")
    disposition: Literal["ACCEPTED", "DOWNGRADED", "REJECTED"] = Field(description="Mill disposition.")
    rejection_reason: Optional[str] = Field(default=None, description="Null when ACCEPTED; otherwise the reason.")
    scaled_at: str = Field(description="Mill scaling time, ISO 8601 UTC.")
    received_at: str = Field(description="Local import time, ISO 8601 UTC.")
    is_current: bool = Field(default=False, description="True only for the highest scale_version.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately lower scale_version, or null.")


FindingFlag = Literal[
    "MISSING_SCALE",
    "STALE_DELIVERY_VERSION",
    "VOLUME_VARIANCE",
    "WEIGHT_VARIANCE",
    "SPECIES_MISMATCH",
    "PRODUCT_MISMATCH",
    "DOWNGRADED",
    "REJECTED",
    "DUPLICATE_SCALE",
]


class ReconciliationFinding(BaseModel):
    finding_id: str = Field(description="Local finding identifier.")
    delivery_id: str = Field(description="Compared delivery business identifier.")
    delivery_version: int = Field(ge=1, description="Compared current exported delivery version.")
    scale_ticket_id: Optional[str] = Field(default=None, description="Selected scale-ticket identifier, or null.")
    scale_version: Optional[int] = Field(default=None, description="Selected current scale version, or null.")
    load_ticket_id: str = Field(description="Load-ticket business identifier.")
    load_ticket_version: int = Field(ge=1, description="Current load-ticket version at finding time.")
    declared_volume_bf: int = Field(ge=0, description="Delivery volume in board feet.")
    scaled_volume_bf: Optional[int] = Field(default=None, description="Scaled volume in board feet, or null.")
    volume_variance_bf: Optional[int] = Field(default=None, description="Signed scaled minus declared board feet.")
    declared_weight_tons: float = Field(ge=0, description="Delivery weight in US short tons.")
    scaled_weight_tons: Optional[float] = Field(default=None, description="Scaled weight in US short tons, or null.")
    weight_variance_tons: Optional[float] = Field(default=None, description="Signed scaled minus declared tons.")
    species_product_match: Optional[bool] = Field(default=None, description="True when species and product match.")
    grade_code: Optional[str] = Field(default=None, description="Scale grade code, or null.")
    disposition: Optional[str] = Field(default=None, description="Scale disposition, or null.")
    rejection_reason: Optional[str] = Field(default=None, description="Scale rejection reason, or null.")
    flags: List[FindingFlag] = Field(default_factory=list, description="Finding flags for this snapshot.")
    created_at: str = Field(description="Finding time, ISO 8601 UTC.")
    is_stale: bool = Field(default=False, description="True when later evidence invalidated this snapshot.")
    stale_reasons: List[str] = Field(default_factory=list, description="Local reasons this finding became stale.")


def _default_scope() -> HaulScopeReference:
    return HaulScopeReference()


def _default_trucks() -> Dict[str, Truck]:
    rows = [
        Truck(truck_id="T-101", plate="NH-T101", configuration="tandem-axle tractor", active=True),
        Truck(truck_id="T-102", plate="NH-T102", configuration="tandem-axle tractor", active=True),
        Truck(truck_id="T-103", plate="NH-T103", configuration="tri-axle tractor", active=True),
    ]
    return {row.truck_id: row for row in rows}


def _default_trailers() -> Dict[str, Trailer]:
    rows = [
        Trailer(trailer_id="TR-21", plate="NH-TR21", trailer_type="LOG_POLE", active=True),
        Trailer(trailer_id="TR-22", plate="NH-TR22", trailer_type="LOG_POLE", active=True),
    ]
    return {row.trailer_id: row for row in rows}


def _default_drivers() -> Dict[str, Driver]:
    rows = [
        Driver(driver_id="D-07", name="Marcus Hale", cdl_class="A", cdl_expires_on="2028-04-30", active=True),
        Driver(driver_id="D-08", name="Elena Pratt", cdl_class="A", cdl_expires_on="2027-11-15", active=True),
    ]
    return {row.driver_id: row for row in rows}


class HaulState(BaseModel):
    current_time: str = Field(default="2026-06-15T11:00:00Z", description="Current instant of the workspace, ISO 8601 UTC.")
    scope: HaulScopeReference = Field(default_factory=_default_scope, description="Immutable sale, party and mill scope copy.")
    trucks: Dict[str, Truck] = Field(default_factory=_default_trucks, description="Local truck reference keyed by truck_id.")
    trailers: Dict[str, Trailer] = Field(default_factory=_default_trailers, description="Local trailer reference keyed by trailer_id.")
    drivers: Dict[str, Driver] = Field(default_factory=_default_drivers, description="Local driver reference keyed by driver_id.")
    load_tickets: Dict[str, LoadTicketVersion] = Field(
        default_factory=dict,
        description="Imported load-ticket versions keyed by load_ticket_id and ticket_version.",
    )
    haul_assignments: Dict[str, HaulAssignment] = Field(
        default_factory=dict,
        description="Local dispatch assignments keyed by assignment_id.",
    )
    pickup_custody: Dict[str, PickupCustody] = Field(
        default_factory=dict,
        description="Local pickup-custody versions keyed by custody_id and custody_version.",
    )
    deliveries: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Delivery-confirmation versions keyed by delivery_id and delivery_version.",
    )
    scale_tickets: Dict[str, ScaleTicketVersion] = Field(
        default_factory=dict,
        description="Imported scale-ticket versions keyed by scale_ticket_id and scale_version.",
    )
    findings: Dict[str, ReconciliationFinding] = Field(
        default_factory=dict,
        description="Local reconciliation findings keyed by finding_id.",
    )
    assignment_seq: int = Field(default=0, ge=0, description="Last issued local haul-assignment sequence number.")
    custody_seq: int = Field(default=0, ge=0, description="Last issued local pickup-custody sequence number.")
    delivery_seq: int = Field(default=0, ge=0, description="Last issued local delivery-confirmation sequence number.")
    finding_seq: int = Field(default=0, ge=0, description="Last issued local reconciliation-finding sequence number.")


# --------------------------------------------------------------------------- serializers
def _lt_key(load_ticket_id: str, version: int) -> str:
    return f"{load_ticket_id}#v{version}"


def _st_key(scale_ticket_id: str, version: int) -> str:
    return f"{scale_ticket_id}#v{version}"


def _pc_key(custody_id: str, version: int) -> str:
    return f"{custody_id}#v{version}"


def _dc_key(delivery_id: str, version: int) -> str:
    return f"{delivery_id}#v{version}"


def _lt_wire(row: LoadTicketVersion) -> dict:
    return {
        "load_ticket_id": row.load_ticket_id,
        "ticket_version": row.ticket_version,
        "sale_id": row.sale_id,
        "tract_id": row.tract_id,
        "logger_id": row.logger_id,
        "hauler_id": row.hauler_id,
        "mill_id": row.mill_id,
        "species_code": row.species_code,
        "product_code": row.product_code,
        "volume_bf": row.volume_bf,
        "loaded_at": row.loaded_at,
        "load_status": row.load_status,
    }


def _st_wire(row: ScaleTicketVersion) -> dict:
    return {
        "scale_ticket_id": row.scale_ticket_id,
        "scale_version": row.scale_version,
        "delivery_id": row.delivery_id,
        "delivery_version": row.delivery_version,
        "load_ticket_id": row.load_ticket_id,
        "load_ticket_version": row.load_ticket_version,
        "sale_id": row.sale_id,
        "tract_id": row.tract_id,
        "logger_id": row.logger_id,
        "hauler_id": row.hauler_id,
        "mill_id": row.mill_id,
        "species_code": row.species_code,
        "product_code": row.product_code,
        "scale_volume_bf": row.scale_volume_bf,
        "weight_tons": row.weight_tons,
        "grade_code": row.grade_code,
        "disposition": row.disposition,
        "rejection_reason": row.rejection_reason,
        "scaled_at": row.scaled_at,
    }


def _dc_wire(row: DeliveryConfirmation) -> dict:
    return {
        "delivery_id": row.delivery_id,
        "delivery_version": row.delivery_version,
        "load_ticket_id": row.load_ticket_id,
        "load_ticket_version": row.load_ticket_version,
        "sale_id": row.sale_id,
        "tract_id": row.tract_id,
        "logger_id": row.logger_id,
        "hauler_id": row.hauler_id,
        "mill_id": row.mill_id,
        "species_code": row.species_code,
        "product_code": row.product_code,
        "volume_bf": row.volume_bf,
        "weight_tons": row.weight_tons,
        "seal_number": row.seal_number,
        "delivered_at": row.delivered_at,
        "custody_status": row.custody_status,
    }


def _dc_row(row: DeliveryConfirmation, pickup_current: bool, load_current: bool) -> dict:
    payload = _dc_wire(row)
    payload.update(
        {
            "state": row.state,
            "pickup_custody_id": row.pickup_custody_id,
            "pickup_custody_version": row.pickup_custody_version,
            "pickup_current": pickup_current,
            "load_current": load_current,
            "predecessor_version": row.predecessor_version,
            "is_current": row.is_current,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
            "exported_at": row.exported_at,
            "discarded_at": row.discarded_at,
        }
    )
    return payload


def _pc_row(row: PickupCustody, load_version_changed: bool, is_effective: bool) -> dict:
    return {
        "custody_id": row.custody_id,
        "custody_version": row.custody_version,
        "assignment_id": row.assignment_id,
        "load_ticket_id": row.load_ticket_id,
        "ticket_version": row.ticket_version,
        "picked_up_at": row.picked_up_at,
        "seal_number": row.seal_number,
        "truck_id": row.truck_id,
        "trailer_id": row.trailer_id,
        "driver_id": row.driver_id,
        "recorded_at": row.recorded_at,
        "status": row.status,
        "voided_at": row.voided_at,
        "void_reason": row.void_reason,
        "is_current": row.is_current,
        "predecessor_version": row.predecessor_version,
        "load_version_changed_after_pickup": load_version_changed,
        "is_effective_for_load": is_effective,
    }


def _finding_row(row: ReconciliationFinding) -> dict:
    return {
        "finding_id": row.finding_id,
        "delivery_id": row.delivery_id,
        "delivery_version": row.delivery_version,
        "scale_ticket_id": row.scale_ticket_id,
        "scale_version": row.scale_version,
        "load_ticket_id": row.load_ticket_id,
        "load_ticket_version": row.load_ticket_version,
        "declared_volume_bf": row.declared_volume_bf,
        "scaled_volume_bf": row.scaled_volume_bf,
        "volume_variance_bf": row.volume_variance_bf,
        "declared_weight_tons": row.declared_weight_tons,
        "scaled_weight_tons": row.scaled_weight_tons,
        "weight_variance_tons": row.weight_variance_tons,
        "species_product_match": row.species_product_match,
        "grade_code": row.grade_code,
        "disposition": row.disposition,
        "rejection_reason": row.rejection_reason,
        "flags": list(row.flags),
        "created_at": row.created_at,
        "is_stale": row.is_stale,
        "stale_reasons": list(row.stale_reasons),
    }


# --------------------------------------------------------------------------- authoring
AUTHORING_POLICY = {
    "seed": [
        "/scope",
        "/trucks",
        "/trailers",
        "/drivers",
        "/load_tickets",
        "/scale_tickets",
    ],
    "advance": [
        "/load_tickets",
        "/scale_tickets",
    ],
    "protected": [
        "/scope/sale_id",
        "/scope/tract_id",
        "/scope/landowner_id",
        "/scope/logger_id",
        "/scope/hauler_id",
        "/scope/mill_id",
        "/scope/town_id",
        "/scope/acres",
        "/scope/harvest_start_date",
        "/scope/harvest_end_date",
        "/trucks/*/truck_id",
        "/trailers/*/trailer_id",
        "/drivers/*/driver_id",
    ],
    "collections": {
        "/trucks": {"key": "truck_id"},
        "/trailers": {"key": "trailer_id"},
        "/drivers": {"key": "driver_id"},
    },
}


def _authoring_ts(value, where: str) -> datetime:
    try:
        return _parse_iso(value, where)
    except _Refusal:
        raise ValueError(f"{where}: {value!r} is not an ISO 8601 UTC timestamp.")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of Contoocook Hauling state."""
    scope = after.get("scope") or {}
    tickets = after.get("load_tickets") or {}
    custodies = after.get("pickup_custody") or {}
    assignments = after.get("haul_assignments") or {}
    deliveries = after.get("deliveries") or {}
    scales = after.get("scale_tickets") or {}

    scope_pairs = (
        ("sale_id", scope.get("sale_id")),
        ("tract_id", scope.get("tract_id")),
        ("logger_id", scope.get("logger_id")),
        ("hauler_id", scope.get("hauler_id")),
        ("mill_id", scope.get("mill_id")),
    )
    species = list(scope.get("species_codes") or [])
    products = list(scope.get("product_codes") or [])

    for key, row in tickets.items():
        where = f"load_tickets/{key}"
        for field, expected in scope_pairs:
            if row.get(field) != expected:
                raise ValueError(
                    f"{where}.{field}: {row.get(field)!r} is outside this hauler's scope; accepted value is {expected!r}."
                )
        if row.get("species_code") not in species:
            raise ValueError(
                f"{where}.species_code: {row.get('species_code')!r} is not authorized; accepted values are {species}."
            )
        if row.get("product_code") not in products:
            raise ValueError(
                f"{where}.product_code: {row.get('product_code')!r} is not authorized; accepted values are {products}."
            )
        version = row.get("ticket_version")
        if not isinstance(version, int) or isinstance(version, bool) or version < 1:
            raise ValueError(f"{where}.ticket_version: {version!r} must be a positive integer.")
        volume = row.get("volume_bf")
        if not isinstance(volume, int) or isinstance(volume, bool) or volume < 1:
            raise ValueError(f"{where}.volume_bf: {volume!r} must be a positive integer board-foot volume.")
        if row.get("load_status") not in ("LOADED", "VOID"):
            raise ValueError(f"{where}.load_status: {row.get('load_status')!r} must be LOADED or VOID.")
        _authoring_ts(row.get("loaded_at"), f"{where}.loaded_at")

    for key, row in assignments.items():
        where = f"haul_assignments/{key}"
        target = _lt_key(str(row.get("load_ticket_id")), row.get("ticket_version"))
        if target not in tickets:
            raise ValueError(
                f"{where}.ticket_version: load ticket {row.get('load_ticket_id')!r} version {row.get('ticket_version')!r} is not stored."
            )
        if row.get("status") not in ("ACTIVE", "CANCELLED"):
            raise ValueError(f"{where}.status: {row.get('status')!r} must be ACTIVE or CANCELLED.")

    for key, row in custodies.items():
        where = f"pickup_custody/{key}"
        target = _lt_key(str(row.get("load_ticket_id")), row.get("ticket_version"))
        ticket = tickets.get(target)
        if ticket is None:
            raise ValueError(
                f"{where}.ticket_version: load ticket {row.get('load_ticket_id')!r} version {row.get('ticket_version')!r} is not stored."
            )
        picked = _authoring_ts(row.get("picked_up_at"), f"{where}.picked_up_at")
        loaded = _authoring_ts(ticket.get("loaded_at"), f"load_tickets/{target}.loaded_at")
        if picked < loaded:
            raise ValueError(
                f"{where}.picked_up_at: {row.get('picked_up_at')!r} is before the load's loaded_at {ticket.get('loaded_at')!r}."
            )
        custody_status = row.get("status")
        if custody_status not in ("ACTIVE", "VOID"):
            raise ValueError(f"{where}.status: {custody_status!r} must be ACTIVE or VOID.")
        if custody_status == "VOID":
            if not (isinstance(row.get("void_reason"), str) and row.get("void_reason").strip()):
                raise ValueError(
                    f"{where}.void_reason: a non-empty reason is required when the pickup custody is VOID."
                )
            _authoring_ts(row.get("voided_at"), f"{where}.voided_at")
        else:
            if row.get("voided_at") is not None or row.get("void_reason") is not None:
                raise ValueError(
                    f"{where}.voided_at: must be null when the pickup custody is ACTIVE; VOID voids require a reason."
                )
            if ticket.get("load_status") == "VOID":
                raise ValueError(
                    f"{where}.load_ticket_id: load ticket {row.get('load_ticket_id')!r} version {row.get('ticket_version')!r} is VOID and cannot carry ACTIVE pickup custody."
                )

    for key, row in deliveries.items():
        where = f"deliveries/{key}"
        target = _lt_key(str(row.get("load_ticket_id")), row.get("load_ticket_version"))
        ticket = tickets.get(target)
        if ticket is None:
            raise ValueError(
                f"{where}.load_ticket_version: load ticket {row.get('load_ticket_id')!r} version {row.get('load_ticket_version')!r} is not stored."
            )
        for field in ("sale_id", "tract_id", "logger_id", "hauler_id", "mill_id", "species_code", "product_code", "volume_bf"):
            if row.get(field) != ticket.get(field):
                raise ValueError(
                    f"{where}.{field}: {row.get(field)!r} must copy load ticket {target} value {ticket.get(field)!r}."
                )
        custody_key = _pc_key(str(row.get("pickup_custody_id")), row.get("pickup_custody_version"))
        custody = custodies.get(custody_key)
        if custody is None:
            raise ValueError(
                f"{where}.pickup_custody_version: pickup custody {row.get('pickup_custody_id')!r} version {row.get('pickup_custody_version')!r} is not stored."
            )
        if row.get("seal_number") != custody.get("seal_number"):
            raise ValueError(
                f"{where}.seal_number: {row.get('seal_number')!r} must match pickup custody {custody_key} seal {custody.get('seal_number')!r}."
            )
        if row.get("state") == "EXPORTED" and custody.get("status") == "VOID":
            raise ValueError(
                f"{where}.pickup_custody_id: an EXPORTED delivery cannot cite voided pickup custody {custody_key}; accepted value is a stored ACTIVE custody version."
            )
        delivered = _authoring_ts(row.get("delivered_at"), f"{where}.delivered_at")
        picked = _authoring_ts(custody.get("picked_up_at"), f"pickup_custody/{custody_key}.picked_up_at")
        if delivered < picked:
            raise ValueError(
                f"{where}.delivered_at: {row.get('delivered_at')!r} is before the cited pickup {custody.get('picked_up_at')!r}."
            )
        if row.get("custody_status") not in ("DELIVERED", "REJECTED", "SHORT"):
            raise ValueError(
                f"{where}.custody_status: {row.get('custody_status')!r} must be DELIVERED, REJECTED or SHORT."
            )
        if row.get("state") not in ("DRAFT", "EXPORTED", "DISCARDED"):
            raise ValueError(f"{where}.state: {row.get('state')!r} must be DRAFT, EXPORTED or DISCARDED.")

    for key, row in scales.items():
        where = f"scale_tickets/{key}"
        delivery_key = _dc_key(str(row.get("delivery_id")), row.get("delivery_version"))
        if delivery_key not in deliveries:
            raise ValueError(
                f"{where}.delivery_version: delivery {row.get('delivery_id')!r} version {row.get('delivery_version')!r} is not stored."
            )
        disposition = row.get("disposition")
        reason = row.get("rejection_reason")
        if disposition == "ACCEPTED" and reason is not None:
            raise ValueError(f"{where}.rejection_reason: must be null when disposition is ACCEPTED.")
        if disposition in ("DOWNGRADED", "REJECTED") and not (isinstance(reason, str) and reason.strip()):
            raise ValueError(
                f"{where}.rejection_reason: a non-empty reason is required when disposition is {disposition}."
            )
        if row.get("grade_code") not in ("F1", "F2", "F3", "PULP"):
            raise ValueError(f"{where}.grade_code: {row.get('grade_code')!r} must be F1, F2, F3 or PULP.")


# --------------------------------------------------------------------------- environment
class ContoocookHauling:
    """Log-transport dispatch workspace for Contoocook Log Transport on the Cold Brook Tract 7 sale."""

    def __init__(self, config: dict):
        self.config = HaulState(**config)

    # ---------------------------------------------------------------- validation
    @staticmethod
    def _err(code: str, message: str, field: Optional[str] = None) -> dict:
        payload = {"code": code, "message": message}
        if field is not None:
            payload["field"] = field
        return {"error": payload, "success": False}

    @staticmethod
    def _require_id(value, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal("invalid_input", f"{field} must be a non-empty string identifier.", field)
        return value

    @staticmethod
    def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("invalid_input", f"{field} must be an integer.", field)
        if minimum is not None and value < minimum:
            raise _Refusal("invalid_input", f"{field} must be at least {minimum}.", field)
        return value

    @staticmethod
    def _require_text(value, field: str) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_input", f"{field} must be a string.", field)
        if not value.strip():
            raise _Refusal("invalid_input", f"{field} must be a non-empty string.", field)
        return value

    @staticmethod
    def _require_bool(value, field: str) -> bool:
        if not isinstance(value, bool):
            raise _Refusal("invalid_input", f"{field} must be true or false.", field)
        return value

    @staticmethod
    def _require_enum(value, allowed, field: str) -> str:
        if not isinstance(value, str) or value not in allowed:
            listed = ", ".join(allowed)
            raise _Refusal("invalid_input", f"{field} must be one of {listed}.", field)
        return value

    def _now(self) -> datetime:
        return _parse_iso(self.config.current_time, "current_time")

    def _require_scope(self, sale_id, tract_id, logger_id, hauler_id, mill_id) -> None:
        scope = self.config.scope
        pairs = (
            ("sale_id", sale_id, scope.sale_id),
            ("tract_id", tract_id, scope.tract_id),
            ("logger_id", logger_id, scope.logger_id),
            ("hauler_id", hauler_id, scope.hauler_id),
            ("mill_id", mill_id, scope.mill_id),
        )
        for field, value, expected in pairs:
            self._require_id(value, field)
            if value != expected:
                raise _Refusal(
                    "out_of_scope",
                    f"{field} must be {expected} for this hauler's sale; {value!r} is not this hauler's record.",
                    field,
                )

    def _require_species(self, value) -> str:
        self._require_id(value, "species_code")
        allowed = list(self.config.scope.species_codes)
        if value not in allowed:
            raise _Refusal(
                "out_of_scope",
                f"species_code {value!r} is not authorized for {self.config.scope.sale_id}; authorized codes are {', '.join(allowed)}.",
                "species_code",
            )
        return value

    def _require_product(self, value) -> str:
        self._require_id(value, "product_code")
        allowed = list(self.config.scope.product_codes)
        if value not in allowed:
            raise _Refusal(
                "out_of_scope",
                f"product_code {value!r} is not authorized for {self.config.scope.sale_id}; authorized products are {', '.join(allowed)}.",
                "product_code",
            )
        return value

    def _check_harvest_window(self, moment: datetime, field: str) -> None:
        start = date.fromisoformat(self.config.scope.harvest_start_date)
        end = date.fromisoformat(self.config.scope.harvest_end_date)
        local = _eastern_date(moment)
        if local < start or local > end:
            raise _Refusal(
                "out_of_scope",
                f"{field} falls on {local.isoformat()} in {self.config.scope.mill_time_zone}, outside the {start.isoformat()} to {end.isoformat()} harvest window.",
                field,
            )

    # ---------------------------------------------------------------- lookups
    def _load_versions(self, load_ticket_id: str) -> List[LoadTicketVersion]:
        return [r for r in self.config.load_tickets.values() if r.load_ticket_id == load_ticket_id]

    def _load(self, load_ticket_id: str, version: int) -> Optional[LoadTicketVersion]:
        return self.config.load_tickets.get(_lt_key(load_ticket_id, version))

    def _current_load(self, load_ticket_id: str) -> Optional[LoadTicketVersion]:
        rows = self._load_versions(load_ticket_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.ticket_version)

    def _max_ticket_version(self, load_ticket_id: str) -> int:
        rows = self._load_versions(load_ticket_id)
        return max((r.ticket_version for r in rows), default=0)

    def _custody_versions(self, custody_id: str) -> List[PickupCustody]:
        return [r for r in self.config.pickup_custody.values() if r.custody_id == custody_id]

    def _current_custody(self, custody_id: str) -> Optional[PickupCustody]:
        rows = self._custody_versions(custody_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.custody_version)

    def _active_pickup(self, load_ticket_id: str) -> Optional[PickupCustody]:
        rows = [
            r
            for r in self.config.pickup_custody.values()
            if r.load_ticket_id == load_ticket_id and r.is_current and r.status == "ACTIVE"
        ]
        if not rows:
            return None
        return max(rows, key=lambda r: (r.recorded_at, r.custody_id, r.custody_version))

    def _is_effective_pickup(self, row: PickupCustody) -> bool:
        if row.status != "ACTIVE" or not row.is_current:
            return False
        active = self._active_pickup(row.load_ticket_id)
        return (
            active is not None
            and active.custody_id == row.custody_id
            and active.custody_version == row.custody_version
        )

    def _discard_drafts_for_load(self, load_ticket_id: str) -> None:
        touched: List[str] = []
        for row in self.config.deliveries.values():
            if row.load_ticket_id == load_ticket_id and row.state == "DRAFT":
                row.state = "DISCARDED"
                row.discarded_at = self.config.current_time
                row.updated_at = self.config.current_time
                if row.delivery_id not in touched:
                    touched.append(row.delivery_id)
        for delivery_id in sorted(touched):
            self._refresh_delivery_current(delivery_id)

    def _has_active_assignment(self, load_ticket_id: str) -> bool:
        return any(
            a.load_ticket_id == load_ticket_id and a.status == "ACTIVE"
            for a in self.config.haul_assignments.values()
        )

    def _delivery_versions(self, delivery_id: str) -> List[DeliveryConfirmation]:
        return [r for r in self.config.deliveries.values() if r.delivery_id == delivery_id]

    def _delivery(self, delivery_id: str, version: int) -> Optional[DeliveryConfirmation]:
        return self.config.deliveries.get(_dc_key(delivery_id, version))

    def _max_exported_version(self, delivery_id: str) -> int:
        versions = [r.delivery_version for r in self._delivery_versions(delivery_id) if r.state == "EXPORTED"]
        return max(versions) if versions else 0

    def _current_delivery(self, delivery_id: str) -> Optional[DeliveryConfirmation]:
        top = self._max_exported_version(delivery_id)
        if top == 0:
            return None
        return self._delivery(delivery_id, top)

    def _delivery_for_load(self, load_ticket_id: str) -> Optional[str]:
        for row in self.config.deliveries.values():
            if row.load_ticket_id == load_ticket_id:
                return row.delivery_id
        return None

    def _has_exported_delivery(self, load_ticket_id: str) -> bool:
        return any(
            row.load_ticket_id == load_ticket_id and row.state == "EXPORTED"
            for row in self.config.deliveries.values()
        )

    def _assignment_holds(self, assignment: HaulAssignment) -> bool:
        if assignment.status != "ACTIVE":
            return False
        ticket = self._current_load(assignment.load_ticket_id)
        if ticket is None or ticket.load_status != "LOADED":
            return False
        if self._has_exported_delivery(assignment.load_ticket_id):
            return False
        return True

    def _scale_versions(self, scale_ticket_id: str) -> List[ScaleTicketVersion]:
        return [r for r in self.config.scale_tickets.values() if r.scale_ticket_id == scale_ticket_id]

    def _current_scale(self, scale_ticket_id: str) -> Optional[ScaleTicketVersion]:
        rows = self._scale_versions(scale_ticket_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.scale_version)

    def _allocate(self, counter_field: str, prefix: str, taken: set):
        seq = getattr(self.config, counter_field)
        while True:
            seq += 1
            candidate = f"{prefix}{seq:04d}"
            if candidate not in taken:
                return seq, candidate

    def _mark_findings_stale_for_delivery(self, delivery_id: str, reason: str) -> None:
        for finding in self.config.findings.values():
            if finding.delivery_id != delivery_id:
                continue
            finding.is_stale = True
            if reason not in finding.stale_reasons:
                finding.stale_reasons.append(reason)

    def _mark_findings_stale_for_load(self, load_ticket_id: str, reason: str) -> None:
        delivery_ids = sorted(
            {row.delivery_id for row in self.config.deliveries.values() if row.load_ticket_id == load_ticket_id}
        )
        for delivery_id in delivery_ids:
            self._mark_findings_stale_for_delivery(delivery_id, reason)

    def _refresh_load_current(self, load_ticket_id: str) -> None:
        rows = self._load_versions(load_ticket_id)
        if not rows:
            return
        top = max(r.ticket_version for r in rows)
        for row in rows:
            row.is_current = row.ticket_version == top

    def _refresh_scale_current(self, scale_ticket_id: str) -> None:
        rows = self._scale_versions(scale_ticket_id)
        if not rows:
            return
        top = max(r.scale_version for r in rows)
        for row in rows:
            row.is_current = row.scale_version == top

    def _refresh_custody_current(self, custody_id: str) -> None:
        rows = self._custody_versions(custody_id)
        if not rows:
            return
        top = max(r.custody_version for r in rows)
        for row in rows:
            row.is_current = row.custody_version == top

    def _refresh_delivery_current(self, delivery_id: str) -> None:
        rows = self._delivery_versions(delivery_id)
        exported = [r for r in rows if r.state == "EXPORTED"]
        top = max((r.delivery_version for r in exported), default=0)
        for row in rows:
            row.is_current = row.state == "EXPORTED" and row.delivery_version == top

    def _check_driver_qualification(self, driver_id: str, moment: datetime, field: str = "driver_id") -> Driver:
        driver = self.config.drivers.get(driver_id)
        if driver is None:
            known = ", ".join(sorted(self.config.drivers))
            raise _Refusal("unknown_reference", f"{field} {driver_id!r} is not a known driver; known drivers are {known}.", field)
        if not driver.active:
            raise _Refusal("invalid_state", f"{field} {driver_id!r} is not active and cannot be dispatched.", field)
        try:
            expiry = date.fromisoformat(driver.cdl_expires_on)
        except ValueError:
            raise _Refusal("invalid_state", f"{field} {driver_id!r} has an unreadable CDL expiry date.", field)
        if expiry < _eastern_date(moment):
            raise _Refusal(
                "invalid_state",
                f"{field} {driver_id!r} CDL expired on {expiry.isoformat()}; the driver must hold a valid CDL on the dispatch date.",
                field,
            )
        return driver

    def _check_truck(self, truck_id: str, field: str = "truck_id") -> Truck:
        truck = self.config.trucks.get(truck_id)
        if truck is None:
            known = ", ".join(sorted(self.config.trucks))
            raise _Refusal("unknown_reference", f"{field} {truck_id!r} is not a known truck; known trucks are {known}.", field)
        if not truck.active:
            raise _Refusal("invalid_state", f"{field} {truck_id!r} is not active and cannot be dispatched.", field)
        return truck

    def _check_trailer(self, trailer_id: str, field: str = "trailer_id") -> Trailer:
        trailer = self.config.trailers.get(trailer_id)
        if trailer is None:
            known = ", ".join(sorted(self.config.trailers))
            raise _Refusal(
                "unknown_reference", f"{field} {trailer_id!r} is not a known trailer; known trailers are {known}.", field
            )
        if not trailer.active:
            raise _Refusal("invalid_state", f"{field} {trailer_id!r} is not active and cannot be dispatched.", field)
        if trailer.trailer_type != "LOG_POLE":
            raise _Refusal(
                "invalid_state", f"{field} {trailer_id!r} is a {trailer.trailer_type} trailer; only LOG_POLE trailers haul logs.", field
            )
        return trailer

    # ---------------------------------------------------------------- load tickets
    @tool
    def import_load_ticket(
        self,
        load_ticket_id: str,
        ticket_version: int,
        sale_id: str,
        tract_id: str,
        logger_id: str,
        hauler_id: str,
        mill_id: str,
        species_code: Literal["SPF", "HEM", "HWD"],
        product_code: Literal["SAWLOG", "PULP"],
        volume_bf: int,
        loaded_at: str,
        load_status: Literal["LOADED", "VOID"],
    ) -> dict:
        """Import one North Branch Logging load-ticket version as this hauler's dispatch demand.

        Args:
            load_ticket_id: Logger-owned load-ticket identifier, for example LT-2026-0001.
            ticket_version: Positive version number; the highest version of an identifier is current.
            sale_id: Must be TS-2026-014.
            tract_id: Must be MR-07.
            logger_id: Must be LOG-0018.
            hauler_id: Must be HAUL-0009.
            mill_id: Must be MILL-0003.
            species_code: SPF, HEM or HWD; other catalogue codes are not authorized for this sale.
            product_code: SAWLOG or PULP; VENEER is not authorized for this sale.
            volume_bf: Integer board feet under the International 1/4-inch rule; must be positive.
            loaded_at: Landing loading time, ISO 8601 UTC such as 2026-06-18T12:30:00Z; not later than the current time and inside the 2026-06-15 to 2026-08-31 America/New_York harvest window.
            load_status: LOADED or VOID. A VOID version is refused while the load has a current ACTIVE pickup or an exported delivery.

        Returns:
            The stored load-ticket version with every wire field plus received_at, is_current and predecessor_version, or an error envelope carrying a top-level error and success false. A VOID current version cancels any active assignment for the load.
        """
        try:
            ltid = self._require_id(load_ticket_id, "load_ticket_id")
            version = self._require_int(ticket_version, "ticket_version", 1)
            self._require_scope(sale_id, tract_id, logger_id, hauler_id, mill_id)
            species = self._require_species(species_code)
            product = self._require_product(product_code)
            volume = self._require_int(volume_bf, "volume_bf", 1)
            loaded = _parse_iso(loaded_at, "loaded_at")
            status = self._require_enum(load_status, ("LOADED", "VOID"), "load_status")
            now = self._now()
            if loaded > now:
                raise _Refusal(
                    "invalid_input",
                    f"loaded_at {_fmt(loaded)} is later than the current time {self.config.current_time}; a load cannot be imported before it was loaded.",
                    "loaded_at",
                )
            self._check_harvest_window(loaded, "loaded_at")

            key = _lt_key(ltid, version)
            candidate = {
                "load_ticket_id": ltid,
                "ticket_version": version,
                "sale_id": sale_id,
                "tract_id": tract_id,
                "logger_id": logger_id,
                "hauler_id": hauler_id,
                "mill_id": mill_id,
                "species_code": species,
                "product_code": product,
                "volume_bf": volume,
                "loaded_at": _fmt(loaded),
                "load_status": status,
            }
            existing = self.config.load_tickets.get(key)
            if existing is not None:
                if _lt_wire(existing) == candidate:
                    raise _Refusal(
                        "duplicate_record",
                        f"Load ticket {ltid} version {version} was already imported; no changes were made.",
                        "ticket_version",
                    )
                raise _Refusal(
                    "immutability_conflict",
                    f"Load ticket {ltid} version {version} already exists with different values; a correction must arrive as a higher ticket_version.",
                    "ticket_version",
                )

            prior_current = self._current_load(ltid)
            active_pickup = self._active_pickup(ltid)
            if status == "VOID" and (active_pickup is not None or self._has_exported_delivery(ltid)):
                raise _Refusal(
                    "invalid_state",
                    f"Load ticket {ltid} has a current ACTIVE pickup or an exported delivery, so a VOID version cannot be imported; void the pickup first or send a corrected LOADED version.",
                    "load_status",
                )
            if active_pickup is not None and loaded > _parse_iso(active_pickup.picked_up_at, "picked_up_at"):
                raise _Refusal(
                    "invalid_state",
                    f"loaded_at {_fmt(loaded)} is later than the current ACTIVE pickup {active_pickup.picked_up_at} for load {ltid}.",
                    "loaded_at",
                )

            record = LoadTicketVersion(
                **candidate,
                received_at=self.config.current_time,
                is_current=False,
                predecessor_version=version - 1 if version > 1 else None,
            )
            self.config.load_tickets[key] = record
            self._refresh_load_current(ltid)
            record = self.config.load_tickets[key]

            if record.is_current and status == "VOID":
                for assignment in self.config.haul_assignments.values():
                    if assignment.load_ticket_id == ltid and assignment.status == "ACTIVE":
                        assignment.status = "CANCELLED"
                        assignment.cancelled_at = self.config.current_time
                        assignment.cancel_reason = "load_ticket_void"
                self._discard_drafts_for_load(ltid)
            if (
                record.is_current
                and status == "LOADED"
                and prior_current is not None
                and prior_current.load_status == "LOADED"
                and (
                    prior_current.volume_bf,
                    prior_current.species_code,
                    prior_current.product_code,
                )
                != (record.volume_bf, record.species_code, record.product_code)
            ):
                self._mark_findings_stale_for_load(ltid, "LOAD_VERSION_CHANGED")

            payload = _lt_wire(record)
            payload.update(
                {
                    "received_at": record.received_at,
                    "is_current": record.is_current,
                    "predecessor_version": record.predecessor_version,
                }
            )
            return payload
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The load ticket could not be imported: {exc}")

    @tool
    def list_load_tickets(
        self,
        load_ticket_id: Optional[str] = None,
        current_only: Optional[bool] = False,
        load_status: Optional[Literal["LOADED", "VOID"]] = None,
        loaded_from: Optional[str] = None,
        loaded_to: Optional[str] = None,
    ) -> dict:
        """List imported load-ticket versions with their wire values and currentness metadata.

        Args:
            load_ticket_id: Exact load-ticket identifier filter; omit for all identifiers.
            current_only: When true, return only the highest ticket_version per load_ticket_id; default false.
            load_status: LOADED or VOID filter; omit for all statuses.
            loaded_from: Inclusive loaded_at lower bound, ISO 8601 UTC; omit for unbounded.
            loaded_to: Inclusive loaded_at upper bound, ISO 8601 UTC; omit for unbounded.

        Returns:
            Object with load_tickets, each row carrying every wire field plus received_at, is_current, predecessor_version and computed missing_predecessor, and count. Rows are ordered by load_ticket_id then ticket_version.
        """
        try:
            want_current = False if current_only is None else self._require_bool(current_only, "current_only")
            if load_ticket_id is not None:
                self._require_id(load_ticket_id, "load_ticket_id")
            if load_status is not None:
                self._require_enum(load_status, ("LOADED", "VOID"), "load_status")
            lower = _parse_iso(loaded_from, "loaded_from") if loaded_from is not None else None
            upper = _parse_iso(loaded_to, "loaded_to") if loaded_to is not None else None

            rows: List[dict] = []
            for row in sorted(
                self.config.load_tickets.values(), key=lambda r: (r.load_ticket_id, r.ticket_version)
            ):
                if load_ticket_id is not None and row.load_ticket_id != load_ticket_id:
                    continue
                if load_status is not None and row.load_status != load_status:
                    continue
                loaded = _parse_iso(row.loaded_at, "loaded_at")
                if lower is not None and loaded < lower:
                    continue
                if upper is not None and loaded > upper:
                    continue
                if want_current and not row.is_current:
                    continue
                payload = _lt_wire(row)
                payload.update(
                    {
                        "received_at": row.received_at,
                        "is_current": row.is_current,
                        "predecessor_version": row.predecessor_version,
                        "missing_predecessor": row.ticket_version > 1
                        and self._load(row.load_ticket_id, row.ticket_version - 1) is None,
                    }
                )
                rows.append(payload)
            return {"load_tickets": rows, "count": len(rows)}
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The load-ticket list could not be produced: {exc}")

    @tool
    def list_dispatch_resources(self) -> dict:
        """Read the immutable sale scope and the local truck, trailer and driver references.

        Returns:
            Object with scope (shared sale, tract, party and mill identifiers plus the harvest window and authorized codes), mill (identifier, name and time zone) and the trucks, trailers and drivers that may be dispatched.
        """
        try:
            scope = self.config.scope
            scope_payload = {
                "sale_id": scope.sale_id,
                "tract_id": scope.tract_id,
                "landowner_id": scope.landowner_id,
                "logger_id": scope.logger_id,
                "hauler_id": scope.hauler_id,
                "mill_id": scope.mill_id,
                "town_id": scope.town_id,
                "acres": scope.acres,
                "harvest_start_date": scope.harvest_start_date,
                "harvest_end_date": scope.harvest_end_date,
                "species_codes": list(scope.species_codes),
                "product_codes": list(scope.product_codes),
                "currency": scope.currency,
            }
            mill = {"mill_id": scope.mill_id, "name": scope.mill_name, "time_zone": scope.mill_time_zone}
            trucks = [
                {
                    "truck_id": row.truck_id,
                    "plate": row.plate,
                    "configuration": row.configuration,
                    "active": row.active,
                }
                for row in sorted(self.config.trucks.values(), key=lambda r: r.truck_id)
            ]
            trailers = [
                {
                    "trailer_id": row.trailer_id,
                    "plate": row.plate,
                    "trailer_type": row.trailer_type,
                    "active": row.active,
                }
                for row in sorted(self.config.trailers.values(), key=lambda r: r.trailer_id)
            ]
            drivers = [
                {
                    "driver_id": row.driver_id,
                    "name": row.name,
                    "cdl_class": row.cdl_class,
                    "cdl_expires_on": row.cdl_expires_on,
                    "active": row.active,
                }
                for row in sorted(self.config.drivers.values(), key=lambda r: r.driver_id)
            ]
            return {"scope": scope_payload, "mill": mill, "trucks": trucks, "trailers": trailers, "drivers": drivers}
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_state", f"Dispatch references could not be produced: {exc}")

    # ---------------------------------------------------------------- assignments
    @tool
    def create_haul_assignment(
        self,
        load_ticket_id: str,
        ticket_version: int,
        truck_id: str,
        trailer_id: str,
        driver_id: str,
    ) -> dict:
        """Bind the current LOADED load-ticket version to a truck, log-pole trailer and qualified driver.

        Args:
            load_ticket_id: Load-ticket identifier whose current version is LOADED and not yet picked up.
            ticket_version: Exact current ticket_version to bind; a superseded or VOID version is refused.
            truck_id: Active truck_id from list_dispatch_resources.
            trailer_id: Active LOG_POLE trailer_id from list_dispatch_resources.
            driver_id: Active driver_id whose CDL is valid on the load's America/New_York loading date.

        Returns:
            The ACTIVE assignment with assignment_id, bound load version, resources, assigned_at and empty cancellation fields, or an error envelope. Truck, trailer and driver are held until the delivery is exported, the load is voided, or the assignment is cancelled.
        """
        try:
            ltid = self._require_id(load_ticket_id, "load_ticket_id")
            version = self._require_int(ticket_version, "ticket_version", 1)
            truck = self._require_id(truck_id, "truck_id")
            trailer = self._require_id(trailer_id, "trailer_id")
            driver = self._require_id(driver_id, "driver_id")

            ticket = self._load(ltid, version)
            if ticket is None:
                raise _Refusal(
                    "unknown_record", f"Load ticket {ltid} version {version} has not been imported.", "load_ticket_id"
                )
            current = self._current_load(ltid)
            if current is None or current.ticket_version != version:
                top = current.ticket_version if current is not None else 0
                raise _Refusal(
                    "invalid_state",
                    f"Load ticket {ltid} version {version} is not current; the current version is {top}.",
                    "ticket_version",
                )
            if current.load_status != "LOADED":
                raise _Refusal(
                    "invalid_state", f"Load ticket {ltid} version {version} is VOID and cannot be dispatched.", "load_ticket_id"
                )
            if self._active_pickup(ltid) is not None:
                raise _Refusal(
                    "invalid_state", f"Load {ltid} already has a current ACTIVE pickup; the load can no longer be assigned.", "load_ticket_id"
                )
            if self._has_active_assignment(ltid):
                raise _Refusal(
                    "invalid_state", f"Load {ltid} already has an ACTIVE assignment; cancel it before reassigning.", "load_ticket_id"
                )

            self._check_truck(truck)
            self._check_trailer(trailer)
            self._check_driver_qualification(driver, _parse_iso(current.loaded_at, "loaded_at"))

            for field, resource in (("truck_id", truck), ("trailer_id", trailer), ("driver_id", driver)):
                for assignment in self.config.haul_assignments.values():
                    if getattr(assignment, field) != resource:
                        continue
                    if self._assignment_holds(assignment):
                        raise _Refusal(
                            "resource_conflict",
                            f"{field} {resource!r} is already held by assignment {assignment.assignment_id} for load {assignment.load_ticket_id}.",
                            field,
                        )

            seq, assignment_id = self._allocate(
                "assignment_seq", "ASG-2026-", set(self.config.haul_assignments)
            )
            record = HaulAssignment(
                assignment_id=assignment_id,
                load_ticket_id=ltid,
                ticket_version=version,
                truck_id=truck,
                trailer_id=trailer,
                driver_id=driver,
                assigned_at=self.config.current_time,
                status="ACTIVE",
                cancelled_at=None,
                cancel_reason=None,
            )
            self.config.assignment_seq = seq
            self.config.haul_assignments[assignment_id] = record
            return {
                "assignment_id": record.assignment_id,
                "load_ticket_id": record.load_ticket_id,
                "ticket_version": record.ticket_version,
                "truck_id": record.truck_id,
                "trailer_id": record.trailer_id,
                "driver_id": record.driver_id,
                "assigned_at": record.assigned_at,
                "status": record.status,
                "cancelled_at": record.cancelled_at,
                "cancel_reason": record.cancel_reason,
            }
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The haul assignment could not be created: {exc}")

    @tool
    def cancel_haul_assignment(self, assignment_id: str, cancel_reason: str) -> dict:
        """Cancel an ACTIVE haul assignment before pickup to release its truck, trailer and driver.

        Args:
            assignment_id: Assignment identifier from create_haul_assignment or list_haul_assignments.
            cancel_reason: Non-empty reason retained on the cancelled assignment.

        Returns:
            The updated assignment with status CANCELLED, cancelled_at set to the current time and the retained cancel_reason, or an error envelope when pickup already happened or the assignment is not ACTIVE.
        """
        try:
            aid = self._require_id(assignment_id, "assignment_id")
            reason = self._require_text(cancel_reason, "cancel_reason")
            assignment = self.config.haul_assignments.get(aid)
            if assignment is None:
                raise _Refusal("unknown_record", f"Assignment {aid!r} does not exist.", "assignment_id")
            if assignment.status != "ACTIVE":
                raise _Refusal("invalid_state", f"Assignment {aid} is already {assignment.status}.", "assignment_id")
            if self._active_pickup(assignment.load_ticket_id) is not None:
                raise _Refusal(
                    "invalid_state",
                    f"Assignment {aid} cannot be cancelled because a current ACTIVE pickup exists for load {assignment.load_ticket_id}.",
                    "assignment_id",
                )
            assignment.status = "CANCELLED"
            assignment.cancelled_at = self.config.current_time
            assignment.cancel_reason = reason
            return {
                "assignment_id": assignment.assignment_id,
                "load_ticket_id": assignment.load_ticket_id,
                "ticket_version": assignment.ticket_version,
                "truck_id": assignment.truck_id,
                "trailer_id": assignment.trailer_id,
                "driver_id": assignment.driver_id,
                "assigned_at": assignment.assigned_at,
                "status": assignment.status,
                "cancelled_at": assignment.cancelled_at,
                "cancel_reason": assignment.cancel_reason,
            }
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The assignment could not be cancelled: {exc}")

    @tool
    def list_haul_assignments(
        self,
        status: Optional[Literal["ACTIVE", "CANCELLED"]] = None,
        load_ticket_id: Optional[str] = None,
        truck_id: Optional[str] = None,
        driver_id: Optional[str] = None,
    ) -> dict:
        """List dispatch assignments with their status and whether they still hold capacity.

        Args:
            status: ACTIVE or CANCELLED filter; omit for all statuses.
            load_ticket_id: Exact load-ticket identifier filter; omit for all.
            truck_id: Exact truck identifier filter; omit for all.
            driver_id: Exact driver identifier filter; omit for all.

        Returns:
            Object with assignments, each row carrying the assignment fields plus computed resource_held (true only while ACTIVE, the load is still LOADED, and no delivery has been exported for it), and count.
        """
        try:
            if status is not None:
                self._require_enum(status, ("ACTIVE", "CANCELLED"), "status")
            for field, value in (("load_ticket_id", load_ticket_id), ("truck_id", truck_id), ("driver_id", driver_id)):
                if value is not None:
                    self._require_id(value, field)

            rows: List[dict] = []
            for key in sorted(self.config.haul_assignments):
                row = self.config.haul_assignments[key]
                if status is not None and row.status != status:
                    continue
                if load_ticket_id is not None and row.load_ticket_id != load_ticket_id:
                    continue
                if truck_id is not None and row.truck_id != truck_id:
                    continue
                if driver_id is not None and row.driver_id != driver_id:
                    continue
                rows.append(
                    {
                        "assignment_id": row.assignment_id,
                        "load_ticket_id": row.load_ticket_id,
                        "ticket_version": row.ticket_version,
                        "truck_id": row.truck_id,
                        "trailer_id": row.trailer_id,
                        "driver_id": row.driver_id,
                        "assigned_at": row.assigned_at,
                        "status": row.status,
                        "cancelled_at": row.cancelled_at,
                        "cancel_reason": row.cancel_reason,
                        "resource_held": self._assignment_holds(row),
                    }
                )
            return {"assignments": rows, "count": len(rows)}
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The assignment list could not be produced: {exc}")

    # ---------------------------------------------------------------- pickup custody
    @tool
    def record_pickup_custody(self, assignment_id: str, picked_up_at: str, seal_number: Optional[str] = None) -> dict:
        """Record landing pickup so custody passes from the logger to Contoocook and a delivery can be prepared.

        Args:
            assignment_id: ACTIVE assignment identifier whose load has no recorded pickup yet.
            picked_up_at: Landing pickup time, ISO 8601 UTC; on or after the load's loaded_at and not after the current time.
            seal_number: Optional seal applied at pickup; omit or pass null when no seal is applied.

        Returns:
            Custody version 1 with custody_id, the resource snapshot, the load-ticket version current at pickup, recorded_at, is_current and predecessor_version, or an error envelope. Inactive resources or an expired CDL on the pickup date are refused.
        """
        try:
            aid = self._require_id(assignment_id, "assignment_id")
            picked = _parse_iso(picked_up_at, "picked_up_at")
            seal = None
            if seal_number is not None:
                if not isinstance(seal_number, str):
                    raise _Refusal("invalid_input", "seal_number must be a string or null.", "seal_number")
                seal = seal_number if seal_number.strip() else None

            assignment = self.config.haul_assignments.get(aid)
            if assignment is None:
                raise _Refusal("unknown_record", f"Assignment {aid!r} does not exist.", "assignment_id")
            if assignment.status != "ACTIVE":
                raise _Refusal("invalid_state", f"Assignment {aid} is {assignment.status} and cannot authorize pickup.", "assignment_id")
            if self._active_pickup(assignment.load_ticket_id) is not None:
                raise _Refusal(
                    "invalid_state",
                    f"Load {assignment.load_ticket_id} already has a current ACTIVE pickup; use correct_pickup_custody to amend it.",
                    "assignment_id",
                )
            current = self._current_load(assignment.load_ticket_id)
            if current is None:
                raise _Refusal("unknown_record", f"Load ticket {assignment.load_ticket_id} is not imported.", "assignment_id")
            if current.load_status != "LOADED":
                raise _Refusal(
                    "invalid_state",
                    f"Load ticket {current.load_ticket_id} version {current.ticket_version} is VOID; pickup cannot be recorded.",
                    "assignment_id",
                )
            loaded = _parse_iso(current.loaded_at, "loaded_at")
            if picked < loaded:
                raise _Refusal(
                    "invalid_input",
                    f"picked_up_at {_fmt(picked)} is before the load's loaded_at {current.loaded_at}.",
                    "picked_up_at",
                )
            if picked > self._now():
                raise _Refusal(
                    "invalid_input",
                    f"picked_up_at {_fmt(picked)} is later than the current time {self.config.current_time}.",
                    "picked_up_at",
                )
            self._check_truck(assignment.truck_id)
            self._check_trailer(assignment.trailer_id)
            self._check_driver_qualification(assignment.driver_id, picked)

            taken = {row.custody_id for row in self.config.pickup_custody.values()}
            seq, custody_id = self._allocate("custody_seq", "CUS-2026-", taken)
            record = PickupCustody(
                custody_id=custody_id,
                custody_version=1,
                assignment_id=aid,
                load_ticket_id=current.load_ticket_id,
                ticket_version=current.ticket_version,
                picked_up_at=_fmt(picked),
                seal_number=seal,
                truck_id=assignment.truck_id,
                trailer_id=assignment.trailer_id,
                driver_id=assignment.driver_id,
                recorded_at=self.config.current_time,
                status="ACTIVE",
                voided_at=None,
                void_reason=None,
                is_current=True,
                predecessor_version=None,
            )
            self.config.custody_seq = seq
            self.config.pickup_custody[_pc_key(custody_id, 1)] = record
            return _pc_row(record, False, True)
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"Pickup custody could not be recorded: {exc}")

    @tool
    def correct_pickup_custody(
        self,
        custody_id: str,
        assignment_id: Optional[str] = None,
        picked_up_at: Optional[str] = None,
        seal_number: Optional[str] = None,
        clear_seal: Optional[bool] = False,
        truck_id: Optional[str] = None,
        trailer_id: Optional[str] = None,
        driver_id: Optional[str] = None,
    ) -> dict:
        """Correct pickup evidence, including a wrong assignment or load subject, as a new custody version.

        Args:
            custody_id: Custody identifier returned by record_pickup_custody or list_pickup_custody; its current version must be ACTIVE.
            assignment_id: ACTIVE assignment identifier that re-points the pickup to another load and cancels the prior assignment with reason pickup_reassigned; omit or repeat the current assignment to keep the subject. When it differs, truck_id, trailer_id and driver_id must be omitted.
            picked_up_at: Corrected pickup time, ISO 8601 UTC; omit to keep the prior time. It must be on or after the effective load's loaded_at and not later than the current time or the delivered_at of any delivery exported from this pickup.
            seal_number: A non-empty string sets the seal; an empty string clears it; omit or pass null to keep the prior seal. Use clear_seal true to clear a seal without supplying a value.
            clear_seal: When true the seal is cleared and seal_number must be omitted or empty; defaults to false.
            truck_id: Corrected active truck_id when the subject is unchanged; omit to keep the prior truck.
            trailer_id: Corrected active LOG_POLE trailer_id when the subject is unchanged; omit to keep the prior trailer.
            driver_id: Corrected active driver_id whose CDL is valid on the pickup date when the subject is unchanged; omit to keep the prior driver.

        Returns:
            The new current custody version with all snapshot fields, status ACTIVE and predecessor_version, or an error envelope. Findings for deliveries using this pickup become stale, and an already exported delivery must be re-exported as a higher version.
        """
        try:
            cid = self._require_id(custody_id, "custody_id")
            clearing = False if clear_seal is None else self._require_bool(clear_seal, "clear_seal")
            requested_assignment = None
            if assignment_id is not None:
                requested_assignment = self._require_id(assignment_id, "assignment_id")
            if clearing and seal_number is not None:
                if not isinstance(seal_number, str):
                    raise _Refusal("invalid_input", "seal_number must be a string or null.", "seal_number")
                if seal_number.strip():
                    raise _Refusal(
                        "invalid_input",
                        "clear_seal true cannot be combined with a non-empty seal_number; omit seal_number or pass an empty string.",
                        "seal_number",
                    )

            current = self._current_custody(cid)
            if current is None:
                raise _Refusal("unknown_record", f"Pickup custody {cid!r} does not exist.", "custody_id")
            if not current.is_current:
                raise _Refusal("invalid_state", f"Pickup custody {cid} has no current version.", "custody_id")
            if current.status != "ACTIVE":
                raise _Refusal(
                    "invalid_state",
                    f"Pickup custody {cid} version {current.custody_version} is VOID; record a new pickup instead of correcting it.",
                    "custody_id",
                )

            changed = False
            new_assignment = current.assignment_id
            new_load_ticket = current.load_ticket_id
            new_ticket_version = current.ticket_version
            new_truck = current.truck_id
            new_trailer = current.trailer_id
            new_driver = current.driver_id
            prior_assignment_id = None

            if requested_assignment is not None and requested_assignment != current.assignment_id:
                if truck_id is not None or trailer_id is not None or driver_id is not None:
                    raise _Refusal(
                        "invalid_input",
                        "truck_id, trailer_id and driver_id must be omitted when assignment_id re-points the pickup subject.",
                        "assignment_id",
                    )
                target = self.config.haul_assignments.get(requested_assignment)
                if target is None:
                    raise _Refusal(
                        "unknown_record", f"Assignment {requested_assignment!r} does not exist.", "assignment_id"
                    )
                if target.status != "ACTIVE":
                    raise _Refusal(
                        "invalid_state",
                        f"Assignment {requested_assignment} is {target.status} and cannot receive the pickup.",
                        "assignment_id",
                    )
                target_load = self._current_load(target.load_ticket_id)
                if target_load is None:
                    raise _Refusal(
                        "unknown_record",
                        f"Load ticket {target.load_ticket_id} bound by assignment {requested_assignment} is not imported.",
                        "assignment_id",
                    )
                if target_load.load_status != "LOADED":
                    raise _Refusal(
                        "invalid_state",
                        f"Load ticket {target.load_ticket_id} version {target_load.ticket_version} is VOID; the pickup cannot be re-pointed to it.",
                        "assignment_id",
                    )
                if target_load.ticket_version != target.ticket_version:
                    raise _Refusal(
                        "invalid_state",
                        f"Assignment {requested_assignment} binds load ticket version {target.ticket_version} but the current version is {target_load.ticket_version}.",
                        "assignment_id",
                    )
                other_pickup = self._active_pickup(target.load_ticket_id)
                if other_pickup is not None and other_pickup.custody_id != cid:
                    raise _Refusal(
                        "invalid_state",
                        f"Load {target.load_ticket_id} already has ACTIVE pickup {other_pickup.custody_id}.",
                        "assignment_id",
                    )
                prior_assignment_id = current.assignment_id
                new_assignment = target.assignment_id
                new_load_ticket = target.load_ticket_id
                new_ticket_version = target.ticket_version
                new_truck = target.truck_id
                new_trailer = target.trailer_id
                new_driver = target.driver_id
                changed = True

            picked_dt = _parse_iso(current.picked_up_at, "picked_up_at")
            new_picked = current.picked_up_at
            if picked_up_at is not None:
                picked_dt = _parse_iso(picked_up_at, "picked_up_at")
                new_picked = _fmt(picked_dt)
                changed = changed or new_picked != current.picked_up_at

            new_seal = current.seal_number
            if clearing:
                new_seal = None
                changed = changed or current.seal_number is not None
            elif seal_number is not None:
                if not isinstance(seal_number, str):
                    raise _Refusal("invalid_input", "seal_number must be a string or null.", "seal_number")
                new_seal = seal_number.strip() or None
                changed = changed or new_seal != current.seal_number

            if prior_assignment_id is None:
                if truck_id is not None:
                    new_truck = self._require_id(truck_id, "truck_id")
                    changed = changed or new_truck != current.truck_id
                if trailer_id is not None:
                    new_trailer = self._require_id(trailer_id, "trailer_id")
                    changed = changed or new_trailer != current.trailer_id
                if driver_id is not None:
                    new_driver = self._require_id(driver_id, "driver_id")
                    changed = changed or new_driver != current.driver_id

            if not changed:
                raise _Refusal(
                    "invalid_input",
                    "No field changed; supply at least one different value to correct pickup custody.",
                    "custody_id",
                )

            load = self._current_load(new_load_ticket)
            if load is None:
                raise _Refusal("unknown_record", f"Load ticket {new_load_ticket} is not imported.", "custody_id")
            if load.load_status != "LOADED":
                raise _Refusal(
                    "invalid_state",
                    f"Load ticket {new_load_ticket} version {load.ticket_version} is VOID; pickup custody cannot cite it.",
                    "custody_id",
                )
            loaded = _parse_iso(load.loaded_at, "loaded_at")
            if picked_dt < loaded:
                raise _Refusal(
                    "invalid_input",
                    f"picked_up_at {_fmt(picked_dt)} is before load {new_load_ticket} version {load.ticket_version} loaded_at {load.loaded_at}.",
                    "picked_up_at",
                )
            if picked_dt > self._now():
                raise _Refusal(
                    "invalid_input",
                    f"picked_up_at {_fmt(picked_dt)} is later than the current time {self.config.current_time}.",
                    "picked_up_at",
                )
            for delivery in self.config.deliveries.values():
                if delivery.pickup_custody_id != cid or delivery.state != "EXPORTED":
                    continue
                if picked_dt > _parse_iso(delivery.delivered_at, "delivered_at"):
                    raise _Refusal(
                        "invalid_input",
                        f"picked_up_at {_fmt(picked_dt)} is later than delivery {delivery.delivery_id} version {delivery.delivery_version} delivered_at {delivery.delivered_at}.",
                        "picked_up_at",
                    )
            self._check_truck(new_truck)
            self._check_trailer(new_trailer)
            self._check_driver_qualification(new_driver, picked_dt)

            version = current.custody_version + 1
            record = PickupCustody(
                custody_id=cid,
                custody_version=version,
                assignment_id=new_assignment,
                load_ticket_id=new_load_ticket,
                ticket_version=new_ticket_version,
                picked_up_at=new_picked,
                seal_number=new_seal,
                truck_id=new_truck,
                trailer_id=new_trailer,
                driver_id=new_driver,
                recorded_at=self.config.current_time,
                status="ACTIVE",
                voided_at=None,
                void_reason=None,
                is_current=True,
                predecessor_version=current.custody_version,
            )
            self.config.pickup_custody[_pc_key(cid, version)] = record
            self._refresh_custody_current(cid)

            if prior_assignment_id is not None:
                old_assignment = self.config.haul_assignments.get(prior_assignment_id)
                if old_assignment is not None and old_assignment.status == "ACTIVE":
                    old_assignment.status = "CANCELLED"
                    old_assignment.cancelled_at = self.config.current_time
                    old_assignment.cancel_reason = "pickup_reassigned"
                for delivery_id_value in sorted(
                    {row.delivery_id for row in self.config.deliveries.values() if row.pickup_custody_id == cid}
                ):
                    self._mark_findings_stale_for_delivery(delivery_id_value, "PICKUP_SUBJECT_CORRECTED")
            else:
                self._mark_findings_stale_for_load(current.load_ticket_id, "PICKUP_CORRECTED")
            return _pc_row(
                record, self._max_ticket_version(record.load_ticket_id) > record.ticket_version, True
            )
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"Pickup custody could not be corrected: {exc}")

    @tool
    def void_pickup_custody(self, custody_id: str, void_reason: str) -> dict:
        """Void a current ACTIVE pickup before export so its load can be reassigned and picked up again.

        Args:
            custody_id: Custody identifier whose current version is ACTIVE.
            void_reason: Non-empty reason retained on the voided pickup.

        Returns:
            The voided custody version with status VOID, voided_at and void_reason, or an error envelope. The linked ACTIVE assignment is cancelled with reason pickup_void, unsent delivery drafts for the load are discarded, and prior findings become stale.
        """
        try:
            cid = self._require_id(custody_id, "custody_id")
            reason = self._require_text(void_reason, "void_reason")
            current = self._current_custody(cid)
            if current is None:
                raise _Refusal("unknown_record", f"Pickup custody {cid!r} does not exist.", "custody_id")
            if current.status != "ACTIVE":
                raise _Refusal(
                    "invalid_state",
                    f"Pickup custody {cid} version {current.custody_version} is already VOID.",
                    "custody_id",
                )
            for delivery in self.config.deliveries.values():
                if delivery.state == "EXPORTED" and delivery.pickup_custody_id == cid:
                    raise _Refusal(
                        "invalid_state",
                        f"Delivery {delivery.delivery_id} version {delivery.delivery_version} was already exported from pickup {cid}; use correct_pickup_custody and export a higher delivery version.",
                        "custody_id",
                    )
            if self._has_exported_delivery(current.load_ticket_id):
                raise _Refusal(
                    "invalid_state",
                    f"Load {current.load_ticket_id} already has an exported delivery; correct the pickup instead of voiding it.",
                    "custody_id",
                )
            current.status = "VOID"
            current.voided_at = self.config.current_time
            current.void_reason = reason
            assignment = self.config.haul_assignments.get(current.assignment_id)
            if assignment is not None and assignment.status == "ACTIVE":
                assignment.status = "CANCELLED"
                assignment.cancelled_at = self.config.current_time
                assignment.cancel_reason = "pickup_void"
            self._discard_drafts_for_load(current.load_ticket_id)
            self._mark_findings_stale_for_load(current.load_ticket_id, "PICKUP_VOIDED")
            return _pc_row(
                current, self._max_ticket_version(current.load_ticket_id) > current.ticket_version, False
            )
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"Pickup custody could not be voided: {exc}")

    @tool
    def list_pickup_custody(
        self,
        custody_id: Optional[str] = None,
        load_ticket_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List pickup-custody versions with status, currentness and post-pickup load-ticket changes.

        Args:
            custody_id: Exact custody identifier filter; omit for all.
            load_ticket_id: Exact load-ticket identifier filter; omit for all.
            status: ACTIVE or VOID filter; omit for all statuses.
            current_only: When true, return only the highest custody_version per custody_id; default false.

        Returns:
            Object with pickups, each row carrying the custody snapshot plus status, voided_at, void_reason, is_current, predecessor_version, computed load_version_changed_after_pickup and is_effective_for_load (true only for the single current ACTIVE pickup of its load), and count.
        """
        try:
            if custody_id is not None:
                self._require_id(custody_id, "custody_id")
            if load_ticket_id is not None:
                self._require_id(load_ticket_id, "load_ticket_id")
            if status is not None:
                self._require_enum(status, ("ACTIVE", "VOID"), "status")
            want_current = False if current_only is None else self._require_bool(current_only, "current_only")

            rows: List[dict] = []
            for row in sorted(
                self.config.pickup_custody.values(), key=lambda r: (r.custody_id, r.custody_version)
            ):
                if custody_id is not None and row.custody_id != custody_id:
                    continue
                if load_ticket_id is not None and row.load_ticket_id != load_ticket_id:
                    continue
                if status is not None and row.status != status:
                    continue
                if want_current and not row.is_current:
                    continue
                changed = self._max_ticket_version(row.load_ticket_id) > row.ticket_version
                rows.append(_pc_row(row, changed, self._is_effective_pickup(row)))
            return {"pickups": rows, "count": len(rows)}
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The pickup-custody list could not be produced: {exc}")

    # ---------------------------------------------------------------- deliveries
    @tool
    def prepare_delivery_draft(
        self,
        custody_id: str,
        delivered_at: str,
        weight_tons: float,
        custody_status: Literal["DELIVERED", "REJECTED", "SHORT"],
        delivery_id: Optional[str] = None,
    ) -> dict:
        """Create or update the unsent delivery version for a load from current pickup and load evidence.

        Args:
            custody_id: Current ACTIVE pickup-custody identifier; its load must be current LOADED.
            delivered_at: Scale-house delivery time, ISO 8601 UTC; on or after pickup and not after the current time.
            weight_tons: Hauler platform-scale weight in US short tons to one decimal place, for example 24.8.
            custody_status: DELIVERED, REJECTED or SHORT.
            delivery_id: Delivery identifier to revise; it must already have a version prepared from this custody. Omit to reuse the load's existing delivery or generate one.

        Returns:
            The DRAFT delivery version carrying copied sale, party, species, product and volume values plus the pickup seal, its delivery_id, delivery_version and local timestamps, or an error envelope.
        """
        try:
            cid = self._require_id(custody_id, "custody_id")
            delivered = _parse_iso(delivered_at, "delivered_at")
            weight = _check_tons(weight_tons, "weight_tons")
            status = self._require_enum(custody_status, ("DELIVERED", "REJECTED", "SHORT"), "custody_status")

            custody = self._current_custody(cid)
            if custody is None:
                raise _Refusal("unknown_record", f"Pickup custody {cid!r} does not exist.", "custody_id")
            if not custody.is_current:
                raise _Refusal(
                    "invalid_state", f"Pickup custody {cid} version {custody.custody_version} is not current.", "custody_id"
                )
            if custody.status != "ACTIVE":
                raise _Refusal(
                    "invalid_state",
                    f"Pickup custody {cid} version {custody.custody_version} is VOID; a voided pickup cannot support a delivery.",
                    "custody_id",
                )
            load = self._current_load(custody.load_ticket_id)
            if load is None:
                raise _Refusal("unknown_record", f"Load ticket {custody.load_ticket_id} is not imported.", "custody_id")
            if load.load_status != "LOADED":
                raise _Refusal(
                    "invalid_state",
                    f"Load ticket {load.load_ticket_id} version {load.ticket_version} is VOID; no delivery can be prepared.",
                    "custody_id",
                )
            pickup_dt = _parse_iso(custody.picked_up_at, "picked_up_at")
            if delivered < pickup_dt:
                raise _Refusal(
                    "invalid_input",
                    f"delivered_at {_fmt(delivered)} is before pickup {custody.picked_up_at}.",
                    "delivered_at",
                )
            if delivered > self._now():
                raise _Refusal(
                    "invalid_input",
                    f"delivered_at {_fmt(delivered)} is later than the current time {self.config.current_time}.",
                    "delivered_at",
                )

            did = self._delivery_for_load(load.load_ticket_id)
            if delivery_id is not None:
                supplied_delivery = self._require_id(delivery_id, "delivery_id")
                prepared_from_custody = [
                    row for row in self._delivery_versions(supplied_delivery) if row.pickup_custody_id == cid
                ]
                if not prepared_from_custody:
                    raise _Refusal(
                        "invalid_input",
                        f"Delivery {supplied_delivery} has no version prepared from pickup custody {cid}; omit delivery_id to reuse the load's delivery or generate one.",
                        "delivery_id",
                    )
                did = supplied_delivery
            seq = None
            if did is None:
                taken = {row.delivery_id for row in self.config.deliveries.values()}
                seq, did = self._allocate("delivery_seq", "DEL-2026-", taken)
            version = self._max_exported_version(did) + 1
            existing = self._delivery(did, version)
            if existing is not None and existing.state == "EXPORTED":
                raise _Refusal(
                    "invalid_state",
                    f"Delivery {did} version {version} is already exported; prepare a new higher version.",
                    "custody_id",
                )
            lower = [
                row.delivery_version
                for row in self._delivery_versions(did)
                if row.state == "EXPORTED" and row.delivery_version < version
            ]
            predecessor = max(lower) if lower else None
            now_text = self.config.current_time
            created_at = existing.created_at if existing is not None else now_text

            record = DeliveryConfirmation(
                delivery_id=did,
                delivery_version=version,
                load_ticket_id=load.load_ticket_id,
                load_ticket_version=load.ticket_version,
                sale_id=load.sale_id,
                tract_id=load.tract_id,
                logger_id=load.logger_id,
                hauler_id=load.hauler_id,
                mill_id=load.mill_id,
                species_code=load.species_code,
                product_code=load.product_code,
                volume_bf=load.volume_bf,
                weight_tons=weight,
                seal_number=custody.seal_number,
                delivered_at=_fmt(delivered),
                custody_status=status,
                state="DRAFT",
                pickup_custody_id=custody.custody_id,
                pickup_custody_version=custody.custody_version,
                created_at=created_at,
                updated_at=now_text,
                exported_at=None,
                discarded_at=None,
                predecessor_version=predecessor,
                is_current=False,
            )
            if seq is not None:
                self.config.delivery_seq = seq
            self._refresh_delivery_current(did)
            self.config.deliveries[_dc_key(did, version)] = record
            return _dc_row(record, True, True)
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The delivery draft could not be prepared: {exc}")

    @tool
    def discard_delivery_draft(self, delivery_id: str, delivery_version: int) -> dict:
        """Discard an unsent delivery draft without sending a wire or consuming a sent version.

        Args:
            delivery_id: Delivery identifier returned by prepare_delivery_draft or list_delivery_confirmations.
            delivery_version: Unsent DRAFT delivery_version to discard.

        Returns:
            Object with delivery_id, delivery_version, state DISCARDED and discarded_at, or an error envelope when the version is exported or already discarded. The delivery_id stays reserved for the load and may be reactivated by prepare_delivery_draft.
        """
        try:
            did = self._require_id(delivery_id, "delivery_id")
            version = self._require_int(delivery_version, "delivery_version", 1)
            record = self._delivery(did, version)
            if record is None:
                raise _Refusal("unknown_record", f"Delivery {did} version {version} does not exist.", "delivery_version")
            if record.state == "EXPORTED":
                raise _Refusal(
                    "invalid_state",
                    f"Delivery {did} version {version} was already exported; a correction must be exported as a higher version.",
                    "delivery_version",
                )
            if record.state == "DISCARDED":
                raise _Refusal("invalid_state", f"Delivery {did} version {version} is already discarded.", "delivery_version")
            record.state = "DISCARDED"
            record.discarded_at = self.config.current_time
            record.updated_at = self.config.current_time
            self._refresh_delivery_current(did)
            return {
                "delivery_id": record.delivery_id,
                "delivery_version": record.delivery_version,
                "state": record.state,
                "discarded_at": record.discarded_at,
            }
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The delivery draft could not be discarded: {exc}")

    @tool
    def export_delivery_confirmation(self, delivery_id: str, delivery_version: int) -> dict:
        """Export an unsent delivery draft to Kearsarge Sawmill as the exact delivery-confirmation wire.

        Args:
            delivery_id: Delivery identifier returned by prepare_delivery_draft or list_delivery_confirmations.
            delivery_version: DRAFT version to send; it must be one higher than the highest exported version.

        Returns:
            Only the wire object: delivery_id, delivery_version, load_ticket_id, load_ticket_version, sale_id, tract_id, logger_id, hauler_id, mill_id, species_code, product_code, volume_bf, weight_tons, seal_number, delivered_at and custody_status. REJECTED and SHORT custody are successful outcomes.
        """
        try:
            did = self._require_id(delivery_id, "delivery_id")
            version = self._require_int(delivery_version, "delivery_version", 1)
            record = self._delivery(did, version)
            if record is None:
                raise _Refusal("unknown_record", f"Delivery {did} version {version} does not exist.", "delivery_version")
            if record.state != "DRAFT":
                raise _Refusal(
                    "invalid_state", f"Delivery {did} version {version} is {record.state}; only a DRAFT can be exported.", "delivery_version"
                )
            expected = self._max_exported_version(did) + 1
            if version != expected:
                raise _Refusal(
                    "invalid_state",
                    f"Delivery {did} version {version} cannot be exported; the next exportable version is {expected}.",
                    "delivery_version",
                )

            custody = self._current_custody(record.pickup_custody_id)
            if custody is None or custody.custody_version != record.pickup_custody_version:
                current_version = custody.custody_version if custody is not None else 0
                raise _Refusal(
                    "invalid_state",
                    f"Pickup custody {record.pickup_custody_id} version {record.pickup_custody_version} is no longer current (current is {current_version}); prepare a refreshed delivery version.",
                    "delivery_version",
                )
            if custody.status != "ACTIVE":
                raise _Refusal(
                    "invalid_state",
                    f"Pickup custody {record.pickup_custody_id} version {record.pickup_custody_version} is VOID; prepare the delivery from the current ACTIVE pickup.",
                    "delivery_version",
                )
            load = self._current_load(record.load_ticket_id)
            if load is None:
                raise _Refusal("unknown_record", f"Load ticket {record.load_ticket_id} is not imported.", "delivery_version")
            if load.load_status != "LOADED" or load.ticket_version != record.load_ticket_version:
                raise _Refusal(
                    "invalid_state",
                    f"Delivery {did} cites load ticket {record.load_ticket_id} version {record.load_ticket_version}, but the current version is {load.ticket_version} ({load.load_status}); prepare a refreshed delivery version.",
                    "delivery_version",
                )
            for field in ("sale_id", "tract_id", "logger_id", "hauler_id", "mill_id", "species_code", "product_code", "volume_bf"):
                if getattr(record, field) != getattr(load, field):
                    raise _Refusal(
                        "invalid_state",
                        f"Delivery {did} version {version} {field} no longer matches the current load ticket; prepare a refreshed delivery version.",
                        "delivery_version",
                    )
            if record.seal_number != custody.seal_number:
                raise _Refusal(
                    "invalid_state",
                    f"Delivery {did} version {version} seal {record.seal_number!r} does not match current pickup custody seal {custody.seal_number!r}; prepare a refreshed delivery version.",
                    "delivery_version",
                )
            delivered = _parse_iso(record.delivered_at, "delivered_at")
            pickup_dt = _parse_iso(custody.picked_up_at, "picked_up_at")
            if delivered < pickup_dt:
                raise _Refusal(
                    "invalid_state",
                    f"delivered_at {record.delivered_at} is before pickup {custody.picked_up_at}.",
                    "delivery_version",
                )
            if delivered > self._now():
                raise _Refusal(
                    "invalid_state",
                    f"delivered_at {record.delivered_at} is later than the current time {self.config.current_time}.",
                    "delivery_version",
                )
            _check_tons(record.weight_tons, "weight_tons")
            self._require_enum(record.custody_status, ("DELIVERED", "REJECTED", "SHORT"), "custody_status")

            lower = [
                row.delivery_version
                for row in self._delivery_versions(did)
                if row.state == "EXPORTED" and row.delivery_version < version
            ]
            record.predecessor_version = max(lower) if lower else None
            record.state = "EXPORTED"
            record.exported_at = self.config.current_time
            record.updated_at = self.config.current_time
            self._refresh_delivery_current(did)
            self._mark_findings_stale_for_delivery(did, "SUPERSEDED_DELIVERY_VERSION")
            return _dc_wire(record)
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The delivery confirmation could not be exported: {exc}")

    @tool
    def list_delivery_confirmations(
        self,
        delivery_id: Optional[str] = None,
        load_ticket_id: Optional[str] = None,
        state: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """List delivery drafts and exported versions with their wire values and source currentness.

        Args:
            delivery_id: Exact delivery identifier filter; omit for all.
            load_ticket_id: Exact load-ticket identifier filter; omit for all.
            state: DRAFT, EXPORTED or DISCARDED filter; omit for all states.
            current_only: When true, return only the highest EXPORTED version per delivery_id; default false.

        Returns:
            Object with delivery_confirmations, each row carrying every wire field plus state, cited pickup custody, computed pickup_current (true only when the cited custody version is current and ACTIVE), computed load_current, predecessor_version, is_current and local timestamps, and count.
        """
        try:
            for field, value in (("delivery_id", delivery_id), ("load_ticket_id", load_ticket_id)):
                if value is not None:
                    self._require_id(value, field)
            if state is not None:
                self._require_enum(state, ("DRAFT", "EXPORTED", "DISCARDED"), "state")
            want_current = False if current_only is None else self._require_bool(current_only, "current_only")

            rows: List[dict] = []
            for row in sorted(
                self.config.deliveries.values(), key=lambda r: (r.delivery_id, r.delivery_version)
            ):
                if delivery_id is not None and row.delivery_id != delivery_id:
                    continue
                if load_ticket_id is not None and row.load_ticket_id != load_ticket_id:
                    continue
                if state is not None and row.state != state:
                    continue
                if want_current and not (row.state == "EXPORTED" and row.is_current):
                    continue
                custody = self._current_custody(row.pickup_custody_id)
                pickup_current = (
                    custody is not None
                    and custody.status == "ACTIVE"
                    and custody.custody_version == row.pickup_custody_version
                )
                load_current = self._max_ticket_version(row.load_ticket_id) == row.load_ticket_version
                rows.append(_dc_row(row, pickup_current, load_current))
            return {"delivery_confirmations": rows, "count": len(rows)}
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The delivery list could not be produced: {exc}")

    # ---------------------------------------------------------------- scale tickets
    @tool
    def import_scale_ticket(
        self,
        scale_ticket_id: str,
        scale_version: int,
        delivery_id: str,
        delivery_version: int,
        load_ticket_id: str,
        load_ticket_version: int,
        sale_id: str,
        tract_id: str,
        logger_id: str,
        hauler_id: str,
        mill_id: str,
        species_code: Literal["SPF", "HEM", "HWD"],
        product_code: Literal["SAWLOG", "PULP"],
        scale_volume_bf: int,
        weight_tons: float,
        grade_code: Literal["F1", "F2", "F3", "PULP"],
        disposition: Literal["ACCEPTED", "DOWNGRADED", "REJECTED"],
        rejection_reason: Optional[str],
        scaled_at: str,
    ) -> dict:
        """Import one Kearsarge Sawmill scale-ticket version for a delivery this hauler exported.

        Args:
            scale_ticket_id: Mill-owned scale-ticket identifier, for example ST-2026-0042.
            scale_version: Positive version number; the highest version of an identifier is current.
            delivery_id: Delivery-confirmation identifier this hauler exported.
            delivery_version: Exported delivery_version the mill scaled; a superseded version is accepted and flagged stale at reconciliation.
            load_ticket_id: Load-ticket identifier cited by the mill; must match the cited delivery version.
            load_ticket_version: Load-ticket version cited by the mill; must match the cited delivery version.
            sale_id: Must be TS-2026-014.
            tract_id: Must be MR-07.
            logger_id: Must be LOG-0018.
            hauler_id: Must be HAUL-0009.
            mill_id: Must be MILL-0003.
            species_code: SPF, HEM or HWD; must match the cited delivery.
            product_code: SAWLOG or PULP; must match the cited delivery.
            scale_volume_bf: Integer scaled board feet, International 1/4-inch rule; zero or more.
            weight_tons: Mill scale weight in US short tons to one decimal place, for example 24.6.
            grade_code: F1, F2, F3 or PULP.
            disposition: ACCEPTED, DOWNGRADED or REJECTED.
            rejection_reason: Null for ACCEPTED; a non-empty reason for DOWNGRADED or REJECTED.
            scaled_at: Mill scaling time, ISO 8601 UTC; not before the cited delivery's delivered_at and not after the current time.

        Returns:
            The stored scale-ticket version with every wire field plus received_at, is_current and predecessor_version, or an error envelope. Prior findings for the delivery become stale.
        """
        try:
            stid = self._require_id(scale_ticket_id, "scale_ticket_id")
            sversion = self._require_int(scale_version, "scale_version", 1)
            did = self._require_id(delivery_id, "delivery_id")
            dversion = self._require_int(delivery_version, "delivery_version", 1)
            ltid = self._require_id(load_ticket_id, "load_ticket_id")
            ltversion = self._require_int(load_ticket_version, "load_ticket_version", 1)
            self._require_scope(sale_id, tract_id, logger_id, hauler_id, mill_id)
            species = self._require_species(species_code)
            product = self._require_product(product_code)
            volume = self._require_int(scale_volume_bf, "scale_volume_bf", 0)
            weight = _check_tons(weight_tons, "weight_tons")
            grade = self._require_enum(grade_code, ("F1", "F2", "F3", "PULP"), "grade_code")
            disposition_value = self._require_enum(disposition, ("ACCEPTED", "DOWNGRADED", "REJECTED"), "disposition")
            if rejection_reason is not None and not isinstance(rejection_reason, str):
                raise _Refusal("invalid_input", "rejection_reason must be a string or null.", "rejection_reason")
            reason = rejection_reason
            if disposition_value == "ACCEPTED":
                if reason is not None and reason.strip():
                    raise _Refusal(
                        "invalid_input", "rejection_reason must be null when disposition is ACCEPTED.", "rejection_reason"
                    )
                reason = None
            else:
                if reason is None or not reason.strip():
                    raise _Refusal(
                        "invalid_input",
                        f"rejection_reason must be a non-empty explanation when disposition is {disposition_value}.",
                        "rejection_reason",
                    )
            scaled = _parse_iso(scaled_at, "scaled_at")
            now = self._now()
            if scaled > now:
                raise _Refusal(
                    "invalid_input",
                    f"scaled_at {_fmt(scaled)} is later than the current time {self.config.current_time}.",
                    "scaled_at",
                )

            delivery = self._delivery(did, dversion)
            if delivery is None or delivery.state != "EXPORTED":
                raise _Refusal(
                    "unknown_record",
                    f"Delivery {did} version {dversion} is not an exported delivery confirmation of this hauler.",
                    "delivery_id",
                )
            pairs = (
                ("load_ticket_id", ltid, delivery.load_ticket_id),
                ("load_ticket_version", ltversion, delivery.load_ticket_version),
                ("sale_id", sale_id, delivery.sale_id),
                ("tract_id", tract_id, delivery.tract_id),
                ("logger_id", logger_id, delivery.logger_id),
                ("hauler_id", hauler_id, delivery.hauler_id),
                ("mill_id", mill_id, delivery.mill_id),
                ("species_code", species, delivery.species_code),
                ("product_code", product, delivery.product_code),
            )
            for field, value, expected in pairs:
                if value != expected:
                    raise _Refusal(
                        "invalid_input",
                        f"{field} {value!r} does not match delivery {did} version {dversion} value {expected!r}.",
                        field,
                    )
            delivered_at = _parse_iso(delivery.delivered_at, "delivered_at")
            if scaled < delivered_at:
                raise _Refusal(
                    "invalid_input",
                    f"scaled_at {_fmt(scaled)} is before delivery {did} version {dversion} delivered_at {delivery.delivered_at}.",
                    "scaled_at",
                )

            key = _st_key(stid, sversion)
            candidate = {
                "scale_ticket_id": stid,
                "scale_version": sversion,
                "delivery_id": did,
                "delivery_version": dversion,
                "load_ticket_id": ltid,
                "load_ticket_version": ltversion,
                "sale_id": sale_id,
                "tract_id": tract_id,
                "logger_id": logger_id,
                "hauler_id": hauler_id,
                "mill_id": mill_id,
                "species_code": species,
                "product_code": product,
                "scale_volume_bf": volume,
                "weight_tons": weight,
                "grade_code": grade,
                "disposition": disposition_value,
                "rejection_reason": reason,
                "scaled_at": _fmt(scaled),
            }
            existing = self.config.scale_tickets.get(key)
            if existing is not None:
                if _st_wire(existing) == candidate:
                    raise _Refusal(
                        "duplicate_record",
                        f"Scale ticket {stid} version {sversion} was already imported; no changes were made.",
                        "scale_version",
                    )
                raise _Refusal(
                    "immutability_conflict",
                    f"Scale ticket {stid} version {sversion} already exists with different values; a correction must arrive as a higher scale_version.",
                    "scale_version",
                )

            record = ScaleTicketVersion(
                **candidate,
                received_at=self.config.current_time,
                is_current=False,
                predecessor_version=sversion - 1 if sversion > 1 else None,
            )
            self.config.scale_tickets[key] = record
            self._refresh_scale_current(stid)
            record = self.config.scale_tickets[key]
            self._mark_findings_stale_for_delivery(did, "NEW_SCALE_VERSION")

            payload = _st_wire(record)
            payload.update(
                {
                    "received_at": record.received_at,
                    "is_current": record.is_current,
                    "predecessor_version": record.predecessor_version,
                }
            )
            return payload
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The scale ticket could not be imported: {exc}")

    @tool
    def list_scale_tickets(
        self,
        scale_ticket_id: Optional[str] = None,
        delivery_id: Optional[str] = None,
        current_only: Optional[bool] = False,
        disposition: Optional[Literal["ACCEPTED", "DOWNGRADED", "REJECTED"]] = None,
    ) -> dict:
        """List imported scale-ticket versions with their wire values and currentness metadata.

        Args:
            scale_ticket_id: Exact scale-ticket identifier filter; omit for all.
            delivery_id: Exact delivery identifier filter; omit for all.
            current_only: When true, return only the highest scale_version per scale_ticket_id; default false.
            disposition: ACCEPTED, DOWNGRADED or REJECTED filter; omit for all dispositions.

        Returns:
            Object with scale_tickets, each row carrying every wire field plus received_at, is_current and predecessor_version, and count. Rows are ordered by scale_ticket_id then scale_version.
        """
        try:
            for field, value in (("scale_ticket_id", scale_ticket_id), ("delivery_id", delivery_id)):
                if value is not None:
                    self._require_id(value, field)
            if disposition is not None:
                self._require_enum(disposition, ("ACCEPTED", "DOWNGRADED", "REJECTED"), "disposition")
            want_current = False if current_only is None else self._require_bool(current_only, "current_only")

            rows: List[dict] = []
            for row in sorted(
                self.config.scale_tickets.values(), key=lambda r: (r.scale_ticket_id, r.scale_version)
            ):
                if scale_ticket_id is not None and row.scale_ticket_id != scale_ticket_id:
                    continue
                if delivery_id is not None and row.delivery_id != delivery_id:
                    continue
                if disposition is not None and row.disposition != disposition:
                    continue
                if want_current and not row.is_current:
                    continue
                payload = _st_wire(row)
                payload.update(
                    {
                        "received_at": row.received_at,
                        "is_current": row.is_current,
                        "predecessor_version": row.predecessor_version,
                    }
                )
                rows.append(payload)
            return {"scale_tickets": rows, "count": len(rows)}
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The scale-ticket list could not be produced: {exc}")

    # ---------------------------------------------------------------- reconciliation
    @tool
    def reconcile_delivery(self, delivery_id: str) -> dict:
        """Compare the current exported delivery version with the current mill scale ticket for that delivery.

        Args:
            delivery_id: Delivery identifier with a current EXPORTED version.

        Returns:
            A new finding with finding_id, source identifiers and versions, declared and scaled volume and weight, signed scaled-minus-declared variances, species_product_match, grade, disposition, flags and created_at. It records no payment, title or settlement obligation.
        """
        try:
            did = self._require_id(delivery_id, "delivery_id")
            delivery = self._current_delivery(did)
            if delivery is None:
                raise _Refusal(
                    "invalid_state",
                    f"Delivery {did} has no exported version; export a delivery confirmation before reconciling.",
                    "delivery_id",
                )
            current_ticket = self._current_load(delivery.load_ticket_id)
            load_version = (
                current_ticket.ticket_version if current_ticket is not None else delivery.load_ticket_version
            )

            candidates: List[ScaleTicketVersion] = []
            scale_ids = sorted(
                {row.scale_ticket_id for row in self.config.scale_tickets.values() if row.delivery_id == did}
            )
            for stid in scale_ids:
                current_scale = self._current_scale(stid)
                if current_scale is not None and current_scale.delivery_id == did:
                    candidates.append(current_scale)
            candidates.sort(
                key=lambda r: (r.delivery_version, _parse_iso(r.scaled_at, "scaled_at"), r.scale_ticket_id)
            )
            selected = candidates[-1] if candidates else None

            flags: List[str] = []
            if selected is None:
                flags.append("MISSING_SCALE")
            else:
                declared_volume = delivery.volume_bf
                scaled_volume = selected.scale_volume_bf
                volume_variance = scaled_volume - declared_volume
                declared_weight = _dec(delivery.weight_tons)
                scaled_weight = _dec(selected.weight_tons)
                weight_variance = scaled_weight - declared_weight
                species_match = selected.species_code == delivery.species_code
                product_match = selected.product_code == delivery.product_code
                if volume_variance != 0:
                    flags.append("VOLUME_VARIANCE")
                if weight_variance != 0:
                    flags.append("WEIGHT_VARIANCE")
                if not species_match:
                    flags.append("SPECIES_MISMATCH")
                if not product_match:
                    flags.append("PRODUCT_MISMATCH")
                if selected.delivery_version != delivery.delivery_version or selected.load_ticket_version != load_version:
                    flags.append("STALE_DELIVERY_VERSION")
                if selected.disposition == "DOWNGRADED":
                    flags.append("DOWNGRADED")
                if selected.disposition == "REJECTED":
                    flags.append("REJECTED")
                if any(
                    row.delivery_id == did and row.scale_ticket_id != selected.scale_ticket_id
                    for row in self.config.scale_tickets.values()
                ):
                    flags.append("DUPLICATE_SCALE")

            taken = set(self.config.findings)
            seq, finding_id = self._allocate("finding_seq", "RF-2026-", taken)
            if selected is None:
                finding = ReconciliationFinding(
                    finding_id=finding_id,
                    delivery_id=did,
                    delivery_version=delivery.delivery_version,
                    scale_ticket_id=None,
                    scale_version=None,
                    load_ticket_id=delivery.load_ticket_id,
                    load_ticket_version=load_version,
                    declared_volume_bf=delivery.volume_bf,
                    scaled_volume_bf=None,
                    volume_variance_bf=None,
                    declared_weight_tons=delivery.weight_tons,
                    scaled_weight_tons=None,
                    weight_variance_tons=None,
                    species_product_match=None,
                    grade_code=None,
                    disposition=None,
                    rejection_reason=None,
                    flags=flags,
                    created_at=self.config.current_time,
                    is_stale=False,
                    stale_reasons=[],
                )
            else:
                finding = ReconciliationFinding(
                    finding_id=finding_id,
                    delivery_id=did,
                    delivery_version=delivery.delivery_version,
                    scale_ticket_id=selected.scale_ticket_id,
                    scale_version=selected.scale_version,
                    load_ticket_id=delivery.load_ticket_id,
                    load_ticket_version=load_version,
                    declared_volume_bf=delivery.volume_bf,
                    scaled_volume_bf=selected.scale_volume_bf,
                    volume_variance_bf=selected.scale_volume_bf - delivery.volume_bf,
                    declared_weight_tons=delivery.weight_tons,
                    scaled_weight_tons=selected.weight_tons,
                    weight_variance_tons=float(
                        _dec(selected.weight_tons) - _dec(delivery.weight_tons)
                    ),
                    species_product_match=(
                        selected.species_code == delivery.species_code
                        and selected.product_code == delivery.product_code
                    ),
                    grade_code=selected.grade_code,
                    disposition=selected.disposition,
                    rejection_reason=selected.rejection_reason,
                    flags=flags,
                    created_at=self.config.current_time,
                    is_stale=False,
                    stale_reasons=[],
                )
            self.config.finding_seq = seq
            self.config.findings[finding_id] = finding
            return _finding_row(finding)
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The reconciliation finding could not be produced: {exc}")

    @tool
    def list_reconciliation_findings(
        self,
        delivery_id: Optional[str] = None,
        load_ticket_id: Optional[str] = None,
        is_stale: Optional[bool] = None,
    ) -> dict:
        """List reconciliation findings, including stale snapshots with their source versions and variances.

        Args:
            delivery_id: Exact delivery identifier filter; omit for all.
            load_ticket_id: Exact load-ticket identifier filter; omit for all.
            is_stale: When supplied, return only findings with this stale flag; omit for all.

        Returns:
            Object with findings, each row carrying the delivery and scale source identities, declared and scaled values, signed variances, flags, grade, disposition, created_at, is_stale and stale_reasons, and count.
        """
        try:
            for field, value in (("delivery_id", delivery_id), ("load_ticket_id", load_ticket_id)):
                if value is not None:
                    self._require_id(value, field)
            if is_stale is not None:
                self._require_bool(is_stale, "is_stale")

            rows: List[dict] = []
            for row in sorted(self.config.findings.values(), key=lambda r: r.finding_id):
                if delivery_id is not None and row.delivery_id != delivery_id:
                    continue
                if load_ticket_id is not None and row.load_ticket_id != load_ticket_id:
                    continue
                if is_stale is not None and row.is_stale != is_stale:
                    continue
                rows.append(_finding_row(row))
            return {"findings": rows, "count": len(rows)}
        except _Refusal as exc:
            return self._err(exc.code, exc.message, exc.field)
        except (ValueError, TypeError, KeyError) as exc:
            return self._err("invalid_input", f"The finding list could not be produced: {exc}")


DATABASE_SCHEMA = [
    Truck,
    Trailer,
    Driver,
    HaulScopeReference,
    LoadTicketVersion,
    HaulAssignment,
    PickupCustody,
    DeliveryConfirmation,
    ScaleTicketVersion,
    ReconciliationFinding,
    HaulState,
]

TOOL_CLASS = ContoocookHauling
