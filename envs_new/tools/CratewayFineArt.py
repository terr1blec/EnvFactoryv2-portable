"""CratewayFineArt — climate-controlled fine-art logistics desk for the Harborlight exhibition.

The carrier receives Harborlight Museum's versioned transport requests, schedules
climate-controlled pickup at Kingsport Museum's loading dock, records signed custody and
temperature evidence, and exports versioned shipment confirmations. It never adjudicates
loan-agreement or insurance status.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------
# Time helpers (calendar dates are evaluated in America/New_York, wire timestamps in UTC)
# --------------------------------------------------------------------------------------

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UTC = timezone.utc

try:  # pragma: no cover - zoneinfo ships with the interpreter on supported platforms
    from zoneinfo import ZoneInfo

    _NY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _NY_TZ = None


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    first_sunday = first + timedelta(days=(6 - first.weekday()) % 7)
    return first_sunday + timedelta(days=7 * (n - 1))


def _ny_offset_fallback(dt_utc: datetime) -> timedelta:
    year = dt_utc.year
    starts = datetime.combine(_nth_sunday(year, 3, 2), time(7, 0), tzinfo=_UTC)
    ends = datetime.combine(_nth_sunday(year, 11, 1), time(6, 0), tzinfo=_UTC)
    if starts <= dt_utc < ends:
        return timedelta(hours=-4)
    return timedelta(hours=-5)


def _to_ny(dt_utc: datetime) -> datetime:
    if _NY_TZ is not None:
        return dt_utc.astimezone(_NY_TZ)
    return dt_utc + _ny_offset_fallback(dt_utc)


def _ny_date(dt_utc: datetime) -> date:
    return _to_ny(dt_utc).date()


def _ny_midnight_utc(day: date) -> datetime:
    if _NY_TZ is not None:
        return datetime.combine(day, time(0, 0), tzinfo=_NY_TZ).astimezone(_UTC)
    ref = datetime.combine(day, time(12, 0), tzinfo=_UTC)
    naive = datetime.combine(day, time(0, 0), tzinfo=_UTC)
    return naive - _ny_offset_fallback(ref)


def _parse_ts(value: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO 8601 string")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"not an ISO 8601 timestamp: {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_UTC)
    return parsed.astimezone(_UTC)


def _fmt_ts(dt: datetime) -> str:
    dt = dt.astimezone(_UTC)
    if dt.microsecond:
        return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value: str) -> date:
    if not isinstance(value, str) or not _ISO_DATE_RE.match(value.strip()):
        raise ValueError(f"not a YYYY-MM-DD calendar date: {value!r}")
    return date.fromisoformat(value.strip())


def _validate_ts_text(value: str) -> str:
    if value == "":
        return value
    _parse_ts(value)
    return value


def _validate_opt_ts_text(value: Optional[str]) -> Optional[str]:
    if value is None or value == "":
        return value
    _parse_ts(value)
    return value


# --------------------------------------------------------------------------------------
# Refusal envelope
# --------------------------------------------------------------------------------------


class _Refusal(Exception):
    def __init__(self, status: int, field: str, code: str, message: str) -> None:
        self.payload = {
            "status": status,
            "errors": [{"field": field, "code": code, "message": message}],
        }
        super().__init__(message)


def _need_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(422, field, "invalid_type", f"{field} must be a string; got {type(value).__name__}.")
    return value


def _need_nonempty_str(value: object, field: str) -> str:
    text = _need_str(value, field)
    if not text.strip():
        raise _Refusal(422, field, "invalid_value", f"{field} must be a non-empty string.")
    return text


def _need_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(422, field, "invalid_type", f"{field} must be an integer; got {type(value).__name__}.")
    if minimum is not None and value < minimum:
        raise _Refusal(422, field, "invalid_value", f"{field} must be >= {minimum}; got {value}.")
    return value


def _need_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal(422, field, "invalid_type", f"{field} must be a boolean; got {type(value).__name__}.")
    return value


def _need_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(422, field, "invalid_type", f"{field} must be a number; got {type(value).__name__}.")
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal(422, field, "invalid_number", f"{field} must be a finite number.")
    return number


def _need_one_decimal(value: object, field: str) -> float:
    number = _need_number(value, field)
    scaled = Decimal(str(number))
    if scaled != scaled.quantize(Decimal("0.1")):
        raise _Refusal(
            422,
            field,
            "invalid_temperature",
            f"{field} must be degrees Celsius to exactly one decimal; got {number!r}.",
        )
    return number


def _need_str_list(value: object, field: str) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal(422, field, "invalid_type", f"{field} must be an array of strings; got {type(value).__name__}.")
    out: List[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise _Refusal(422, field, "invalid_type", f"{field}[{index}] must be a string; got {type(item).__name__}.")
        out.append(item)
    return out


def _need_date_str(value: object, field: str) -> str:
    text = _need_nonempty_str(value, field)
    if not _ISO_DATE_RE.match(text.strip()):
        raise _Refusal(422, field, "invalid_date", f"{field} must be a calendar date in YYYY-MM-DD; got {text!r}.")
    try:
        date.fromisoformat(text.strip())
    except ValueError as exc:
        raise _Refusal(422, field, "invalid_date", f"{field} is not a real calendar date: {text!r}.") from exc
    return text.strip()


def _need_ts_str(value: object, field: str) -> str:
    text = _need_nonempty_str(value, field)
    try:
        _parse_ts(text)
    except ValueError as exc:
        raise _Refusal(422, field, "invalid_timestamp", f"{field} must be an ISO 8601 timestamp; got {text!r}.") from exc
    return text


# --------------------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------------------


class ReferenceAttributes(BaseModel):
    """Type-specific read-only attributes of a reference row."""

    description: Optional[str] = Field(default=None, description="Short human description of the reference row.")
    climate_controlled: Optional[bool] = Field(default=None, description="Vehicle can hold a controlled climate band.")
    setpoint_c: Optional[float] = Field(default=None, description="Vehicle operating setpoint in degrees Celsius.")
    capacity_crates: Optional[int] = Field(default=None, description="Maximum number of crates the vehicle carries.")
    active: Optional[bool] = Field(default=None, description="Resource is currently in service.")
    crate_class: Optional[str] = Field(default=None, description="Crate class such as climate_crate.")
    dimensions_cm: Optional[str] = Field(default=None, description="Crate interior dimensions.")
    max_kg: Optional[float] = Field(default=None, description="Crate maximum load in kilograms.")
    appointment_required: Optional[bool] = Field(default=None, description="Site requires a booked appointment.")
    access: Optional[str] = Field(default=None, description="Site access note.")
    role: Optional[str] = Field(default=None, description="Courier role on Crateway crews.")


class ReferenceItem(BaseModel):
    """Read-only local museum, site, object, vehicle, crate or courier."""

    kind: Literal["museum", "site", "object", "vehicle", "crate", "courier"] = Field(
        default="museum", description="Reference kind."
    )
    code: str = Field(default="", description="Reference code such as KM-LOADING-1 or CRW-V01.")
    name: str = Field(default="", description="Display name or role.")
    attributes: ReferenceAttributes = Field(
        default_factory=ReferenceAttributes, description="Type-specific read-only attributes."
    )


class ClimateBand(BaseModel):
    """Local climate operating band (not a shared wire field)."""

    setpoint_min_c: float = Field(default=18.0, description="Lowest acceptable vehicle setpoint in degrees Celsius.")
    setpoint_max_c: float = Field(default=22.0, description="Highest acceptable vehicle setpoint in degrees Celsius.")
    rh_min_pct: int = Field(default=45, description="Target minimum relative humidity in percent.")
    rh_max_pct: int = Field(default=55, description="Target maximum relative humidity in percent.")


class TransportRequest(BaseModel):
    """Immutable receipt of one version of Harborlight Museum's transport-request wire."""

    transport_request_id: str = Field(default="", description="Business ID of the producer's transport request.")
    version: int = Field(default=1, ge=1, description="Version of this business ID; increments by 1.")
    predecessor_version: Optional[int] = Field(
        default=None, description="Immediately prior version of this same ID; null only at version 1."
    )
    replaces_id: Optional[str] = Field(
        default=None, description="Terminal prior business ID when this record is a replacement; null otherwise."
    )
    status: Literal["REQUESTED", "CANCELLED"] = Field(
        default="REQUESTED", description="REQUESTED or CANCELLED; CANCELLED is terminal for this ID."
    )
    loan_agreement_id: str = Field(default="", description="Opaque loan-agreement reference copied from the wire.")
    loan_agreement_version: int = Field(default=1, ge=1, description="Opaque loan-agreement version copied from the wire.")
    certificate_id: str = Field(default="", description="Opaque coverage-certificate reference copied from the wire.")
    certificate_version: int = Field(default=1, ge=1, description="Opaque coverage-certificate version copied from the wire.")
    lender_museum_id: str = Field(default="", description="Lender museum ID; KM-GB-014 in the shared reference.")
    object_ids: List[str] = Field(default_factory=list, description="Object IDs in received order.")
    pickup_site_id: str = Field(default="", description="Origin site ID; KM-LOADING-1 in the shared reference.")
    pickup_date: str = Field(default="", description="Calendar pickup date evaluated in America/New_York.")
    delivery_site_id: str = Field(default="", description="Destination site ID; HM-GALLERY-2 in the shared reference.")
    delivery_date: str = Field(default="", description="Calendar delivery date evaluated in America/New_York.")
    crate_count: int = Field(default=0, description="Required number of unique crates.")
    climate_control_required: bool = Field(default=False, description="Whether the assigned vehicle must be climate-controlled.")
    requested_at: str = Field(default="", description="Producer's ISO 8601 UTC issuance timestamp.")
    received_at: str = Field(default="", description="Local ISO 8601 UTC receipt timestamp taken from current_time.")
    is_current: bool = Field(default=False, description="True only for the highest version of this business ID.")
    validation_issues: List[str] = Field(
        default_factory=list, description="Local blocking or informational flags raised on the received wire."
    )

    @field_validator("pickup_date", "delivery_date")
    @classmethod
    def _check_date(cls, value: str) -> str:
        if value == "":
            return value
        _parse_date(value)
        return value

    @field_validator("requested_at", "received_at")
    @classmethod
    def _check_ts(cls, value: str) -> str:
        return _validate_ts_text(value)


class PickupSchedule(BaseModel):
    """Local vehicle, courier and crate assignment against a current transport request."""

    schedule_id: str = Field(default="", description="Local schedule ID allocated by schedule_pickup.")
    transport_request_id: str = Field(default="", description="Authorizing transport request business ID.")
    transport_request_version: int = Field(default=1, ge=1, description="Authorizing request version.")
    pickup_window_start: str = Field(default="", description="ISO 8601 UTC start of the planned pickup appointment.")
    pickup_window_end: str = Field(default="", description="ISO 8601 UTC end of the planned pickup appointment.")
    vehicle_id: str = Field(default="", description="Assigned Crateway fleet vehicle ID.")
    courier_name: str = Field(default="", description="Assigned lead Crateway courier or art handler.")
    crate_ids: List[str] = Field(default_factory=list, description="Assigned unique crate IDs.")
    climate_setpoint_c: Optional[float] = Field(default=None, description="Vehicle setpoint in degrees Celsius; null for a non-climate vehicle.")
    status: Literal["PLANNED", "CANCELLED", "COMPLETED"] = Field(default="PLANNED", description="PLANNED, CANCELLED or COMPLETED.")
    pickup_recorded_at: Optional[str] = Field(default=None, description="ISO 8601 UTC pickup instant once pickup is recorded.")
    created_at: str = Field(default="", description="ISO 8601 UTC creation timestamp from current_time.")
    updated_at: str = Field(default="", description="ISO 8601 UTC last update timestamp from current_time.")

    @field_validator("pickup_window_start", "pickup_window_end", "created_at", "updated_at")
    @classmethod
    def _check_ts(cls, value: str) -> str:
        return _validate_ts_text(value)

    @field_validator("pickup_recorded_at")
    @classmethod
    def _check_opt_ts(cls, value: Optional[str]) -> Optional[str]:
        return _validate_opt_ts_text(value)


class CustodyEvent(BaseModel):
    """Signed local custody evidence for a pickup or a delivery handoff."""

    custody_event_id: str = Field(default="", description="Local custody event ID.")
    draft_id: str = Field(default="", description="Draft that owns this custody event.")
    event_type: Literal["PICKUP", "DELIVERY"] = Field(default="PICKUP", description="PICKUP or DELIVERY.")
    occurred_at: str = Field(default="", description="ISO 8601 UTC signed handoff instant.")
    site_id: str = Field(default="", description="Site where the handoff happened.")
    signed_by_name: str = Field(default="", description="Origin or destination contact who signed the handoff.")
    courier_name: str = Field(default="", description="Crateway courier present at the handoff.")
    temperature_reading_id: str = Field(default="", description="Linked temperature reading for this event.")

    @field_validator("occurred_at")
    @classmethod
    def _check_ts(cls, value: str) -> str:
        return _validate_ts_text(value)


class TemperatureReading(BaseModel):
    """Local temperature log entry tied to a custody event."""

    reading_id: str = Field(default="", description="Local temperature reading ID.")
    draft_id: str = Field(default="", description="Draft that owns this reading.")
    phase: Literal["PICKUP", "DELIVERY"] = Field(default="PICKUP", description="PICKUP or DELIVERY.")
    recorded_at: str = Field(default="", description="ISO 8601 UTC reading timestamp.")
    temperature_c: float = Field(default=0.0, description="Degrees Celsius to exactly one decimal.")

    @field_validator("recorded_at")
    @classmethod
    def _check_ts(cls, value: str) -> str:
        return _validate_ts_text(value)


class ShipmentDraft(BaseModel):
    """Unsent staging record; exported only by export_shipment_confirmation."""

    draft_id: str = Field(default="", description="Local draft ID.")
    draft_kind: Literal["PICKUP", "DELIVERY", "CORRECTION", "VOID", "REPLACEMENT"] = Field(
        default="PICKUP", description="PICKUP, DELIVERY, CORRECTION, VOID or REPLACEMENT."
    )
    shipment_id: Optional[str] = Field(default=None, description="Existing shipment ID for a delivery/correction/void draft.")
    replaces_id: Optional[str] = Field(default=None, description="Terminal voided shipment ID for a replacement draft.")
    transport_request_id: str = Field(default="", description="Authorizing transport request business ID.")
    transport_request_version: int = Field(default=1, ge=1, description="Authorizing request version frozen for this draft.")
    proposed_status: Literal["PICKED_UP", "DELIVERED", "VOID"] = Field(default="PICKED_UP", description="Proposed wire status.")
    pickup_at: str = Field(default="", description="ISO 8601 UTC pickup instant.")
    delivered_at: Optional[str] = Field(default=None, description="ISO 8601 UTC delivery instant; null until delivery.")
    crate_ids: List[str] = Field(default_factory=list, description="Unique crate IDs in intended wire order.")
    courier_name: str = Field(default="", description="Crateway courier for the wire.")
    temperature_c: float = Field(default=0.0, description="Event-appropriate degrees Celsius to exactly one decimal.")
    condition_on_arrival: Optional[Literal["GOOD", "MINOR_DAMAGE", "MAJOR_DAMAGE"]] = Field(
        default=None, description="Arrival condition; null before delivery."
    )
    source_custody_event_ids: List[str] = Field(default_factory=list, description="Local custody evidence reused by this draft.")
    state: Literal["OPEN", "EXPORTED", "SUPERSEDED"] = Field(
        default="OPEN", description="OPEN while exportable, EXPORTED once published, SUPERSEDED when replaced by a newer draft."
    )
    updated_at: str = Field(default="", description="ISO 8601 UTC last local update timestamp from current_time.")

    @field_validator("pickup_at", "updated_at")
    @classmethod
    def _check_ts(cls, value: str) -> str:
        return _validate_ts_text(value)

    @field_validator("delivered_at")
    @classmethod
    def _check_opt_ts(cls, value: Optional[str]) -> Optional[str]:
        return _validate_opt_ts_text(value)


class ShipmentConfirmation(BaseModel):
    """Exported, immutable, versioned shipment wire owned by Crateway and sent to Harborlight."""

    shipment_id: str = Field(default="", description="Crateway shipment business ID.")
    version: int = Field(default=1, ge=1, description="Version of this shipment_id; increments by 1.")
    predecessor_version: Optional[int] = Field(default=None, description="Immediately prior version of this same ID; null only at version 1.")
    replaces_id: Optional[str] = Field(default=None, description="Terminal prior shipment ID when this is a replacement.")
    status: Literal["PICKED_UP", "DELIVERED", "VOID"] = Field(default="PICKED_UP", description="PICKED_UP, DELIVERED or VOID.")
    transport_request_id: str = Field(default="", description="Authorizing transport request business ID.")
    transport_request_version: int = Field(default=1, ge=1, description="Authorizing transport request version.")
    loan_agreement_id: str = Field(default="", description="Copied from the authorizing transport request; never interpreted.")
    object_ids: List[str] = Field(default_factory=list, description="Copied in order from the authorizing transport request.")
    crate_ids: List[str] = Field(default_factory=list, description="Unique crate IDs in exported order.")
    pickup_at: str = Field(default="", description="ISO 8601 UTC pickup instant.")
    delivered_at: Optional[str] = Field(default=None, description="ISO 8601 UTC delivery instant; null on a pickup-only record.")
    temperature_c: float = Field(default=0.0, description="Degrees Celsius to exactly one decimal for the exported event.")
    condition_on_arrival: Optional[Literal["GOOD", "MINOR_DAMAGE", "MAJOR_DAMAGE"]] = Field(
        default=None, description="Arrival condition; null before delivery."
    )
    courier_name: str = Field(default="", description="Crateway courier for the wire.")
    exported_at: str = Field(default="", description="Local export timestamp from current_time; not part of the wire.")
    is_current: bool = Field(default=False, description="True only for the highest version of this shipment_id.")
    source_custody_event_ids: List[str] = Field(default_factory=list, description="Internal custody evidence references.")

    @field_validator("pickup_at", "exported_at")
    @classmethod
    def _check_ts(cls, value: str) -> str:
        return _validate_ts_text(value)

    @field_validator("delivered_at")
    @classmethod
    def _check_opt_ts(cls, value: Optional[str]) -> Optional[str]:
        return _validate_opt_ts_text(value)


def _default_reference() -> Dict[str, ReferenceItem]:
    rows = [
        ReferenceItem(
            kind="museum",
            code="HM-US-001",
            name="Harborlight Museum",
            attributes=ReferenceAttributes(description="Borrower museum, Harborlight, Massachusetts, United States."),
        ),
        ReferenceItem(
            kind="museum",
            code="KM-GB-014",
            name="Kingsport Museum",
            attributes=ReferenceAttributes(description="Lender museum and owner of the loaned objects."),
        ),
        ReferenceItem(
            kind="site",
            code="KM-LOADING-1",
            name="Kingsport Museum loading dock",
            attributes=ReferenceAttributes(
                appointment_required=True, access="Origin release point; appointment required."
            ),
        ),
        ReferenceItem(
            kind="site",
            code="HM-GALLERY-2",
            name="Harborlight Gallery 2",
            attributes=ReferenceAttributes(
                appointment_required=True, access="Destination gallery; ground-floor accessible."
            ),
        ),
        ReferenceItem(
            kind="object",
            code="OBJ-K-114",
            name="Bronze sextant 1841",
            attributes=ReferenceAttributes(description="Bronze sextant, 1841, Kingsport Museum collection."),
        ),
        ReferenceItem(
            kind="object",
            code="OBJ-K-118",
            name="Whaling logbook 1837",
            attributes=ReferenceAttributes(description="Whaling logbook, 1837, Kingsport Museum collection."),
        ),
        ReferenceItem(
            kind="object",
            code="OBJ-K-121",
            name="Harbor chart 1852",
            attributes=ReferenceAttributes(description="Harbor chart, 1852, Kingsport Museum collection."),
        ),
        ReferenceItem(
            kind="vehicle",
            code="CRW-V01",
            name="ClimateGuard 26 ft",
            attributes=ReferenceAttributes(
                climate_controlled=True, setpoint_c=20.0, capacity_crates=6, active=True
            ),
        ),
        ReferenceItem(
            kind="vehicle",
            code="CRW-V02",
            name="ClimateGuard 20 ft",
            attributes=ReferenceAttributes(
                climate_controlled=True, setpoint_c=20.0, capacity_crates=4, active=True
            ),
        ),
        ReferenceItem(
            kind="vehicle",
            code="CRW-V03",
            name="Dry van 24 ft",
            attributes=ReferenceAttributes(
                climate_controlled=False, capacity_crates=8, active=True
            ),
        ),
        ReferenceItem(
            kind="crate",
            code="CRATE-8841",
            name="Climate crate 120 x 80 x 90 cm",
            attributes=ReferenceAttributes(
                crate_class="climate_crate", dimensions_cm="120 x 80 x 90", max_kg=150.0, active=True
            ),
        ),
        ReferenceItem(
            kind="crate",
            code="CRATE-8842",
            name="Climate crate 120 x 80 x 90 cm",
            attributes=ReferenceAttributes(
                crate_class="climate_crate", dimensions_cm="120 x 80 x 90", max_kg=150.0, active=True
            ),
        ),
        ReferenceItem(
            kind="crate",
            code="CRATE-8843",
            name="Climate crate 120 x 80 x 90 cm",
            attributes=ReferenceAttributes(
                crate_class="climate_crate", dimensions_cm="120 x 80 x 90", max_kg=150.0, active=True
            ),
        ),
        ReferenceItem(
            kind="crate",
            code="CRATE-8850",
            name="Climate crate 120 x 80 x 90 cm",
            attributes=ReferenceAttributes(
                crate_class="climate_crate", dimensions_cm="120 x 80 x 90", max_kg=150.0, active=True
            ),
        ),
        ReferenceItem(
            kind="courier",
            code="M. Alvarez",
            name="M. Alvarez",
            attributes=ReferenceAttributes(role="Lead art handler", active=True),
        ),
        ReferenceItem(
            kind="courier",
            code="J. Okafor",
            name="J. Okafor",
            attributes=ReferenceAttributes(role="Driver", active=True),
        ),
        ReferenceItem(
            kind="courier",
            code="L. Pratt",
            name="L. Pratt",
            attributes=ReferenceAttributes(role="Art handler", active=True),
        ),
    ]
    return {f"{row.kind}:{row.code}": row for row in rows}


class CratewayFineArtConfig(BaseModel):
    """Complete Crateway Fine Art logistics state."""

    current_time: str = Field(
        default="2026-08-03T13:00:00+00:00", description="Simulated present instant in ISO 8601 UTC."
    )
    climate_band: ClimateBand = Field(default_factory=ClimateBand, description="Local climate operating band.")
    reference_data: Dict[str, ReferenceItem] = Field(
        default_factory=_default_reference, description="Read-only museums, sites, objects, vehicles, crates and couriers."
    )
    transport_requests: Dict[str, TransportRequest] = Field(
        default_factory=dict, description="Received transport-request versions keyed by business ID and version."
    )
    pickup_schedules: Dict[str, PickupSchedule] = Field(
        default_factory=dict, description="Local pickup schedules keyed by schedule_id."
    )
    custody_events: Dict[str, CustodyEvent] = Field(
        default_factory=dict, description="Signed custody events keyed by custody_event_id."
    )
    temperature_readings: Dict[str, TemperatureReading] = Field(
        default_factory=dict, description="Temperature readings keyed by reading_id."
    )
    shipment_drafts: Dict[str, ShipmentDraft] = Field(
        default_factory=dict, description="Unsent shipment drafts keyed by draft_id."
    )
    shipments: Dict[str, ShipmentConfirmation] = Field(
        default_factory=dict, description="Exported shipment confirmations keyed by shipment ID and version."
    )
    schedule_seq: int = Field(default=0, ge=0, description="Last issued schedule number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft number.")
    custody_seq: int = Field(default=0, ge=0, description="Last issued custody event number.")
    reading_seq: int = Field(default=0, ge=0, description="Last issued temperature reading number.")
    shipment_seq: int = Field(default=0, ge=0, description="Last issued shipment number.")


# --------------------------------------------------------------------------------------
# Authoring policy and hook
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/reference_data",
        "/climate_band",
        "/transport_requests",
        "/pickup_schedules",
        "/custody_events",
        "/temperature_readings",
        "/shipment_drafts",
        "/shipments",
    ],
    "advance": ["/transport_requests", "/shipments"],
    "protected": [
        "/transport_requests/*/transport_request_id",
        "/transport_requests/*/version",
        "/transport_requests/*/predecessor_version",
        "/shipments/*/shipment_id",
        "/shipments/*/version",
        "/shipments/*/predecessor_version",
        "/pickup_schedules/*/schedule_id",
        "/shipment_drafts/*/draft_id",
        "/custody_events/*/custody_event_id",
        "/temperature_readings/*/reading_id",
    ],
    "collections": {
        "/pickup_schedules": {"key": "schedule_id", "counter": "/schedule_seq"},
        "/shipment_drafts": {"key": "draft_id", "counter": "/draft_seq"},
        "/custody_events": {"key": "custody_event_id", "counter": "/custody_seq"},
        "/temperature_readings": {"key": "reading_id", "counter": "/reading_seq"},
    },
}

_REQ_WIRE_FIELDS = (
    "status",
    "loan_agreement_id",
    "loan_agreement_version",
    "certificate_id",
    "certificate_version",
    "lender_museum_id",
    "object_ids",
    "pickup_site_id",
    "pickup_date",
    "delivery_site_id",
    "delivery_date",
    "crate_count",
    "climate_control_required",
    "requested_at",
)

_SHIP_WIRE_FIELDS = (
    "status",
    "transport_request_id",
    "transport_request_version",
    "loan_agreement_id",
    "object_ids",
    "crate_ids",
    "pickup_at",
    "delivered_at",
    "temperature_c",
    "condition_on_arrival",
    "courier_name",
    "replaces_id",
)

_SUBJECT_FIELDS = (
    "lender_museum_id",
    "pickup_site_id",
    "delivery_site_id",
    "pickup_date",
    "delivery_date",
)


def _as_rows(container: object, name: str) -> Dict[str, dict]:
    if container is None:
        return {}
    if not isinstance(container, dict):
        raise ValueError(f"{name} must be an object keyed by record ID")
    out: Dict[str, dict] = {}
    for key, row in container.items():
        if not isinstance(row, dict):
            raise ValueError(f"{name}[{key!r}] must be an object")
        out[key] = row
    return out


def _check_request_rows(after: dict, frozen: Optional[dict]) -> Dict[str, List[dict]]:
    rows = _as_rows(after.get("transport_requests"), "transport_requests")
    by_id: Dict[str, List[dict]] = {}
    for key, row in rows.items():
        tid = row.get("transport_request_id")
        ver = row.get("version")
        if not isinstance(tid, str) or not tid:
            raise ValueError(f"transport_requests[{key!r}].transport_request_id must be a non-empty string")
        if isinstance(ver, bool) or not isinstance(ver, int) or ver < 1:
            raise ValueError(f"transport request {tid}: version must be an integer >= 1, got {ver!r}")
        by_id.setdefault(tid, []).append(row)
    for tid, versions in by_id.items():
        versions.sort(key=lambda r: r["version"])
        numbers = [r["version"] for r in versions]
        if len(set(numbers)) != len(numbers):
            raise ValueError(f"transport request {tid} stores a version more than once")
        base = versions[0]
        for row in versions:
            ver = row["version"]
            pred = row.get("predecessor_version")
            if ver == 1:
                if pred is not None:
                    raise ValueError(
                        f"transport request {tid} v1: predecessor_version must be null, got {pred!r}"
                    )
            elif pred != ver - 1:
                raise ValueError(
                    f"transport request {tid} v{ver}: predecessor_version must be {ver - 1}, got {pred!r}"
                )
            if ver > 1:
                for field in _SUBJECT_FIELDS:
                    if row.get(field) != base.get(field):
                        raise ValueError(
                            f"transport request {tid} v{ver}: {field} must stay {base.get(field)!r} across "
                            f"versions of the same ID; withdraw and issue a replacement with a new ID"
                        )
                if list(row.get("object_ids") or []) != list(base.get("object_ids") or []):
                    raise ValueError(
                        f"transport request {tid} v{ver}: object_ids must keep the received order and values "
                        f"{list(base.get('object_ids') or [])!r}; issue a replacement with a new ID"
                    )
            for field in ("pickup_date", "delivery_date"):
                try:
                    _parse_date(str(row.get(field)))
                except ValueError as exc:
                    raise ValueError(
                        f"transport request {tid} v{ver}: {field} must be YYYY-MM-DD, got {row.get(field)!r}"
                    ) from exc
        for row in versions[:-1]:
            if row.get("status") == "CANCELLED":
                raise ValueError(
                    f"transport request {tid} v{row['version']} is CANCELLED but a later version "
                    f"v{versions[-1]['version']} exists; CANCELLED is terminal and requires a replacement "
                    f"with a new ID and replaces_id {tid}"
                )
        for row in versions:
            rep = row.get("replaces_id")
            if not rep:
                continue
            if rep == tid:
                raise ValueError(f"transport request {tid} v{row['version']}: replaces_id must name another ID")
            prior = by_id.get(rep)
            if prior is not None:
                current = max(prior, key=lambda r: r["version"])
                if current.get("status") != "CANCELLED":
                    raise ValueError(
                        f"transport request {tid} v{row['version']}: replaces_id {rep} is "
                        f"{current.get('status')!r} at version {current['version']}; a replacement may only "
                        f"name a CANCELLED prior ID"
                    )
    if frozen is not None:
        old = _as_rows(frozen.get("transport_requests"), "transport_requests")
        for key, row in old.items():
            if key not in rows:
                raise ValueError(
                    f"advance may not delete received transport request "
                    f"{row.get('transport_request_id')} v{row.get('version')}"
                )
            new = rows[key]
            for field in _REQ_WIRE_FIELDS:
                if new.get(field) != row.get(field):
                    raise ValueError(
                        f"advance may not edit received transport request {row.get('transport_request_id')} "
                        f"v{row.get('version')}: {field} reads {row.get(field)!r} and must stay unchanged"
                    )
    return by_id


def _check_shipment_rows(after: dict, frozen: Optional[dict], requests: Dict[str, List[dict]]) -> None:
    rows = _as_rows(after.get("shipments"), "shipments")
    by_id: Dict[str, List[dict]] = {}
    for key, row in rows.items():
        sid = row.get("shipment_id")
        ver = row.get("version")
        if not isinstance(sid, str) or not sid:
            raise ValueError(f"shipments[{key!r}].shipment_id must be a non-empty string")
        if isinstance(ver, bool) or not isinstance(ver, int) or ver < 1:
            raise ValueError(f"shipment {sid}: version must be an integer >= 1, got {ver!r}")
        by_id.setdefault(sid, []).append(row)
    for sid, versions in by_id.items():
        versions.sort(key=lambda r: r["version"])
        numbers = [r["version"] for r in versions]
        if len(set(numbers)) != len(numbers):
            raise ValueError(f"shipment {sid} stores a version more than once")
        root_replaces = versions[0].get("replaces_id")
        for row in versions:
            ver = row["version"]
            pred = row.get("predecessor_version")
            if ver == 1:
                if pred is not None:
                    raise ValueError(f"shipment {sid} v1: predecessor_version must be null, got {pred!r}")
            elif pred != ver - 1:
                raise ValueError(f"shipment {sid} v{ver}: predecessor_version must be {ver - 1}, got {pred!r}")
            if ver > 1 and row.get("replaces_id") != root_replaces:
                raise ValueError(
                    f"shipment {sid} v{ver}: replaces_id must stay {root_replaces!r} for every version of the ID"
                )
            tid = row.get("transport_request_id")
            tver = row.get("transport_request_version")
            if tid not in requests:
                raise ValueError(
                    f"shipment {sid} v{ver}: transport_request_id {tid!r} is not a received transport request"
                )
            if isinstance(tver, bool) or not isinstance(tver, int) or tver not in [
                r["version"] for r in requests[tid]
            ]:
                raise ValueError(
                    f"shipment {sid} v{ver}: transport_request_version {tver!r} of {tid} is not a received version"
                )
            try:
                _parse_ts(str(row.get("pickup_at")))
            except ValueError as exc:
                raise ValueError(f"shipment {sid} v{ver}: pickup_at must be ISO 8601, got {row.get('pickup_at')!r}") from exc
            if row.get("delivered_at") is not None:
                try:
                    _parse_ts(str(row.get("delivered_at")))
                except ValueError as exc:
                    raise ValueError(
                        f"shipment {sid} v{ver}: delivered_at must be ISO 8601 or null, got {row.get('delivered_at')!r}"
                    ) from exc
        for row in versions[:-1]:
            if row.get("status") == "VOID":
                raise ValueError(
                    f"shipment {sid} v{row['version']} is VOID but a later version v{versions[-1]['version']} "
                    f"exists; VOID is terminal and requires a replacement with a new ID and replaces_id {sid}"
                )
        if root_replaces:
            if root_replaces == sid:
                raise ValueError(f"shipment {sid}: replaces_id must name another ID")
            prior = by_id.get(root_replaces)
            if prior is not None:
                current = max(prior, key=lambda r: r["version"])
                if current.get("status") != "VOID":
                    raise ValueError(
                        f"shipment {sid}: replaces_id {root_replaces} is {current.get('status')!r} at version "
                        f"{current['version']}; only a VOID shipment may be replaced"
                    )
    if frozen is not None:
        old = _as_rows(frozen.get("shipments"), "shipments")
        for key, row in old.items():
            if key not in rows:
                raise ValueError(f"advance may not delete exported shipment {row.get('shipment_id')} v{row.get('version')}")
            new = rows[key]
            for field in _SHIP_WIRE_FIELDS + ("exported_at",):
                if new.get(field) != row.get(field):
                    raise ValueError(
                        f"advance may not edit exported shipment {row.get('shipment_id')} v{row.get('version')}: "
                        f"{field} reads {row.get(field)!r} and must stay unchanged"
                    )


def _check_draft_and_schedule_rows(after: dict, requests: Dict[str, List[dict]]) -> None:
    drafts = _as_rows(after.get("shipment_drafts"), "shipment_drafts")
    shipments = _as_rows(after.get("shipments"), "shipments")
    custody = _as_rows(after.get("custody_events"), "custody_events")
    shipment_ids = {row.get("shipment_id") for row in shipments.values()}
    for key, row in drafts.items():
        sid = row.get("shipment_id")
        if sid is not None and sid not in shipment_ids:
            raise ValueError(
                f"shipment_drafts[{key!r}] ({row.get('draft_id')}): shipment_id {sid!r} is not an exported shipment"
            )
        for cid in row.get("source_custody_event_ids") or []:
            if cid not in custody:
                raise ValueError(
                    f"shipment_drafts[{key!r}] ({row.get('draft_id')}): source custody event {cid!r} is not recorded"
                )
    schedules = _as_rows(after.get("pickup_schedules"), "pickup_schedules")
    for key, row in schedules.items():
        tid = row.get("transport_request_id")
        tver = row.get("transport_request_version")
        if tid not in requests:
            raise ValueError(
                f"pickup_schedules[{key!r}] ({row.get('schedule_id')}): transport_request_id {tid!r} "
                f"is not a received transport request"
            )
        match = [r for r in requests[tid] if r["version"] == tver]
        if not match:
            raise ValueError(
                f"pickup_schedules[{key!r}] ({row.get('schedule_id')}): transport_request_version {tver!r} "
                f"of {tid} is not a received version"
            )
        crates = list(row.get("crate_ids") or [])
        required = match[0].get("crate_count")
        if len(crates) != required:
            raise ValueError(
                f"pickup_schedules[{key!r}] ({row.get('schedule_id')}): crate_ids must hold exactly "
                f"{required} crates for {tid} v{tver}, got {crates!r}"
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance snapshots against Crateway's version and evidence invariants."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring snapshots must be dicts")
    frozen = before if mode == "advance" else None
    requests = _check_request_rows(after, frozen)
    _check_shipment_rows(after, frozen, requests)
    _check_draft_and_schedule_rows(after, requests)


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

_BLOCKING_ISSUES = (
    "unknown_site",
    "unknown_object",
    "unknown_lender_museum",
    "missing_loan_reference",
    "missing_certificate_reference",
    "empty_object_ids",
    "invalid_crate_count",
    "delivery_before_pickup",
    "predecessor_not_terminal",
)

_KIND_ORDER = {"museum": 0, "site": 1, "object": 2, "vehicle": 3, "crate": 4, "courier": 5}


class CratewayFineArt:
    """Climate-controlled fine-art logistics desk for the Harborlight exhibition."""

    def __init__(self, config: dict):
        self.config = CratewayFineArtConfig(**config)

    # ---------------------------------------------------------------- helpers

    def _now_dt(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _now_str(self) -> str:
        return _fmt_ts(self._now_dt())

    def _ref(self, kind: str, code: str) -> Optional[ReferenceItem]:
        return self.config.reference_data.get(f"{kind}:{code}")

    def _request_versions(self, tid: str) -> List[TransportRequest]:
        rows = [r for r in self.config.transport_requests.values() if r.transport_request_id == tid]
        rows.sort(key=lambda r: r.version)
        return rows

    def _request_row(self, tid: str, ver: int) -> Optional[TransportRequest]:
        for row in self._request_versions(tid):
            if row.version == ver:
                return row
        return None

    def _current_request(self, tid: str) -> Optional[TransportRequest]:
        rows = self._request_versions(tid)
        return rows[-1] if rows else None

    def _shipment_versions(self, sid: str) -> List[ShipmentConfirmation]:
        rows = [r for r in self.config.shipments.values() if r.shipment_id == sid]
        rows.sort(key=lambda r: r.version)
        return rows

    def _current_shipment(self, sid: str) -> Optional[ShipmentConfirmation]:
        rows = self._shipment_versions(sid)
        return rows[-1] if rows else None

    def _request_has_pickup(self, tid: str) -> bool:
        for schedule in self.config.pickup_schedules.values():
            if schedule.transport_request_id == tid and schedule.pickup_recorded_at:
                return True
        for draft in self.config.shipment_drafts.values():
            if draft.transport_request_id == tid and draft.pickup_at:
                return True
        for shipment in self.config.shipments.values():
            if shipment.transport_request_id == tid and shipment.pickup_at:
                return True
        return False

    def _compute_issues(self, req: TransportRequest) -> List[str]:
        issues: List[str] = []
        if not req.object_ids:
            issues.append("empty_object_ids")
        if req.crate_count < 1:
            issues.append("invalid_crate_count")
        for oid in req.object_ids:
            if self._ref("object", oid) is None:
                issues.append("unknown_object")
                break
        if self._ref("site", req.pickup_site_id) is None or self._ref("site", req.delivery_site_id) is None:
            issues.append("unknown_site")
        if self._ref("museum", req.lender_museum_id) is None:
            issues.append("unknown_lender_museum")
        if not req.loan_agreement_id.strip():
            issues.append("missing_loan_reference")
        if not req.certificate_id.strip():
            issues.append("missing_certificate_reference")
        try:
            if _parse_date(req.delivery_date) < _parse_date(req.pickup_date):
                issues.append("delivery_before_pickup")
        except ValueError:
            issues.append("invalid_request_date")
        if req.replaces_id:
            prior = self._current_request(req.replaces_id)
            if prior is None:
                issues.append("missing_predecessor")
            elif prior.status != "CANCELLED":
                issues.append("predecessor_not_terminal")
            if self._request_has_pickup(req.replaces_id):
                issues.append("replacement_after_pickup")
        return issues

    def _refresh_request_flags(self) -> None:
        for row in self.config.transport_requests.values():
            current = self._current_request(row.transport_request_id)
            row.is_current = current is not None and current.version == row.version
            row.validation_issues = self._compute_issues(row)

    def _refresh_shipment_flags(self) -> None:
        for row in self.config.shipments.values():
            current = self._current_shipment(row.shipment_id)
            row.is_current = current is not None and current.version == row.version

    def _taken_schedule_ids(self) -> List[str]:
        return [s.schedule_id for s in self.config.pickup_schedules.values()]

    def _taken_draft_ids(self) -> List[str]:
        return [d.draft_id for d in self.config.shipment_drafts.values()]

    def _taken_custody_ids(self) -> List[str]:
        return [c.custody_event_id for c in self.config.custody_events.values()]

    def _taken_reading_ids(self) -> List[str]:
        return [r.reading_id for r in self.config.temperature_readings.values()]

    def _taken_shipment_ids(self) -> List[str]:
        ids = [s.shipment_id for s in self.config.shipments.values()]
        ids += [d.shipment_id for d in self.config.shipment_drafts.values() if d.shipment_id]
        ids += [d.replaces_id for d in self.config.shipment_drafts.values() if d.replaces_id]
        ids += [s.replaces_id for s in self.config.shipments.values() if s.replaces_id]
        return ids

    def _alloc_id(self, counter_attr: str, prefix_kind: str, taken: List[str]) -> str:
        year = _ny_date(self._now_dt()).year
        prefix = f"{prefix_kind}-{year}-"
        taken_set = set(taken)
        number = getattr(self.config, counter_attr) + 1
        while f"{prefix}{number:04d}" in taken_set:
            number += 1
        setattr(self.config, counter_attr, number)
        return f"{prefix}{number:04d}"

    def _require_version(self, tid: str, ver: int) -> TransportRequest:
        current = self._current_request(tid)
        if current is None:
            raise _Refusal(404, "transport_request_id", "unknown_transport_request",
                           f"transport request {tid!r} has not been received.")
        row = self._request_row(tid, ver)
        if row is None:
            raise _Refusal(404, "version", "unknown_version",
                           f"transport request {tid!r} version {ver} has not been received.")
        if current.version != ver:
            raise _Refusal(422, "transport_request_version", "stale_transport_request",
                           f"transport request {tid!r} is current at version {current.version}; "
                           f"version {ver} is a retained earlier version.")
        return row

    def _require_schedulable(self, req: TransportRequest) -> None:
        if req.status != "REQUESTED":
            raise _Refusal(422, "status", "request_cancelled",
                           f"transport request {req.transport_request_id} v{req.version} is CANCELLED; "
                           f"only a REQUESTED current version can be scheduled.")
        blocking = [i for i in self._compute_issues(req) if i in _BLOCKING_ISSUES]
        if blocking:
            raise _Refusal(422, "transport_request_id", "blocking_validation_issues",
                           f"transport request {req.transport_request_id} v{req.version} carries blocking issues "
                           f"{blocking}; correct the request upstream and re-import it.")

    def _validate_assignment(
        self,
        req: TransportRequest,
        pickup_window_start: object,
        pickup_window_end: object,
        vehicle_id: object,
        courier_name: object,
        crate_ids: object,
        exclude_schedule_id: Optional[str] = None,
    ):
        start_text = _need_ts_str(pickup_window_start, "pickup_window_start")
        end_text = _need_ts_str(pickup_window_end, "pickup_window_end")
        start = _parse_ts(start_text)
        end = _parse_ts(end_text)
        if end <= start:
            raise _Refusal(422, "pickup_window_end", "invalid_window",
                           f"pickup_window_end {end_text} must be after pickup_window_start {start_text}.")
        now = self._now_dt()
        if end <= now:
            raise _Refusal(422, "pickup_window_end", "pickup_window_in_past",
                           f"pickup_window_end must be after current_time {self._now_str()}.")
        pickup_day = _parse_date(req.pickup_date)
        if _ny_date(start) != pickup_day or _ny_date(end) != pickup_day:
            raise _Refusal(422, "pickup_window_start", "window_not_on_pickup_date",
                           f"both window instants must fall on {req.pickup_date} in America/New_York.")
        vid = _need_nonempty_str(vehicle_id, "vehicle_id")
        vehicle = self._ref("vehicle", vid)
        if vehicle is None:
            raise _Refusal(422, "vehicle_id", "unknown_vehicle",
                           f"vehicle {vid!r} is not in the Crateway fleet.")
        if vehicle.attributes.active is False:
            raise _Refusal(422, "vehicle_id", "inactive_vehicle", f"vehicle {vid!r} is not active.")
        if req.climate_control_required and not vehicle.attributes.climate_controlled:
            raise _Refusal(422, "vehicle_id", "climate_control_required",
                           f"transport request {req.transport_request_id} v{req.version} requires a "
                           f"climate-controlled vehicle; {vid!r} is not climate-controlled.")
        capacity = vehicle.attributes.capacity_crates
        if capacity is not None and req.crate_count > capacity:
            raise _Refusal(422, "vehicle_id", "vehicle_capacity_exceeded",
                           f"vehicle {vid!r} carries at most {capacity} crates; "
                           f"{req.transport_request_id} v{req.version} requires {req.crate_count}.")
        setpoint = vehicle.attributes.setpoint_c if vehicle.attributes.climate_controlled else None
        if req.climate_control_required:
            band = self.config.climate_band
            if setpoint is None or not (band.setpoint_min_c <= setpoint <= band.setpoint_max_c):
                raise _Refusal(422, "vehicle_id", "setpoint_out_of_band",
                               f"vehicle {vid!r} has setpoint {setpoint!r}; a climate-controlled assignment "
                               f"requires a setpoint between {band.setpoint_min_c} and {band.setpoint_max_c} C.")
        cname = _need_nonempty_str(courier_name, "courier_name")
        courier = self._ref("courier", cname)
        if courier is None:
            raise _Refusal(422, "courier_name", "unknown_courier",
                           f"courier {cname!r} is not on the Crateway roster.")
        if courier.attributes.active is False:
            raise _Refusal(422, "courier_name", "inactive_courier", f"courier {cname!r} is not active.")
        crates = _need_str_list(crate_ids, "crate_ids")
        if len(set(crates)) != len(crates):
            raise _Refusal(422, "crate_ids", "duplicate_crate",
                           f"crate_ids must be unique; got {crates!r}.")
        if len(crates) != req.crate_count:
            raise _Refusal(422, "crate_ids", "crate_count_mismatch",
                           f"transport request {req.transport_request_id} v{req.version} requires exactly "
                           f"{req.crate_count} crates; got {len(crates)}.")
        for code in crates:
            crate = self._ref("crate", code)
            if crate is None:
                raise _Refusal(422, "crate_ids", "unknown_crate", f"crate {code!r} is not in the Crateway crate catalog.")
            if crate.attributes.active is False:
                raise _Refusal(422, "crate_ids", "inactive_crate", f"crate {code!r} is not available.")
        reserve_end = _ny_midnight_utc(_parse_date(req.delivery_date) + timedelta(days=1))
        for other in self.config.pickup_schedules.values():
            if other.status != "PLANNED" or other.schedule_id == exclude_schedule_id:
                continue
            try:
                other_start = _parse_ts(other.pickup_window_start)
            except ValueError:
                continue
            other_req = self._request_row(other.transport_request_id, other.transport_request_version)
            if other_req is not None:
                try:
                    other_end = _ny_midnight_utc(_parse_date(other_req.delivery_date) + timedelta(days=1))
                except ValueError:
                    other_end = other_start + timedelta(days=1)
            else:
                other_end = other_start + timedelta(days=1)
            if not (start < other_end and other_start < reserve_end):
                continue
            if other.vehicle_id == vid:
                raise _Refusal(422, "vehicle_id", "resource_conflict",
                               f"vehicle {vid!r} is reserved by schedule {other.schedule_id} from "
                               f"{other.pickup_window_start} through end of {other_req.delivery_date if other_req else 'its delivery date'}.")
            if other.courier_name == cname:
                raise _Refusal(422, "courier_name", "resource_conflict",
                               f"courier {cname!r} is reserved by schedule {other.schedule_id} from "
                               f"{other.pickup_window_start}.")
            clash = sorted(set(other.crate_ids) & set(crates))
            if clash:
                raise _Refusal(422, "crate_ids", "resource_conflict",
                               f"crates {clash} are reserved by schedule {other.schedule_id} from "
                               f"{other.pickup_window_start}.")
        return start, end, setpoint

    # ---------------------------------------------------------------- serializers

    def _req_out(self, req: TransportRequest) -> dict:
        current = self._current_request(req.transport_request_id)
        return {
            "transport_request_id": req.transport_request_id,
            "version": req.version,
            "predecessor_version": req.predecessor_version,
            "replaces_id": req.replaces_id,
            "status": req.status,
            "loan_agreement_id": req.loan_agreement_id,
            "loan_agreement_version": req.loan_agreement_version,
            "certificate_id": req.certificate_id,
            "certificate_version": req.certificate_version,
            "lender_museum_id": req.lender_museum_id,
            "object_ids": list(req.object_ids),
            "pickup_site_id": req.pickup_site_id,
            "pickup_date": req.pickup_date,
            "delivery_site_id": req.delivery_site_id,
            "delivery_date": req.delivery_date,
            "crate_count": req.crate_count,
            "climate_control_required": req.climate_control_required,
            "requested_at": req.requested_at,
            "received_at": req.received_at,
            "is_current": current is not None and current.version == req.version,
            "validation_issues": self._compute_issues(req),
        }

    def _sched_out(self, schedule: PickupSchedule) -> dict:
        return {
            "schedule_id": schedule.schedule_id,
            "transport_request_id": schedule.transport_request_id,
            "transport_request_version": schedule.transport_request_version,
            "pickup_window_start": schedule.pickup_window_start,
            "pickup_window_end": schedule.pickup_window_end,
            "vehicle_id": schedule.vehicle_id,
            "courier_name": schedule.courier_name,
            "crate_ids": list(schedule.crate_ids),
            "climate_setpoint_c": schedule.climate_setpoint_c,
            "status": schedule.status,
            "pickup_recorded_at": schedule.pickup_recorded_at,
            "created_at": schedule.created_at,
            "updated_at": schedule.updated_at,
        }

    def _custody_out(self, draft: ShipmentDraft) -> List[dict]:
        events: List[dict] = []
        for cid in draft.source_custody_event_ids:
            event = self.config.custody_events.get(cid)
            if event is None:
                continue
            reading = self.config.temperature_readings.get(event.temperature_reading_id)
            events.append(
                {
                    "custody_event_id": event.custody_event_id,
                    "draft_id": event.draft_id,
                    "event_type": event.event_type,
                    "occurred_at": event.occurred_at,
                    "site_id": event.site_id,
                    "signed_by_name": event.signed_by_name,
                    "courier_name": event.courier_name,
                    "temperature_reading_id": event.temperature_reading_id,
                    "recorded_at": reading.recorded_at if reading is not None else None,
                    "temperature_c": reading.temperature_c if reading is not None else None,
                }
            )
        return events

    def _draft_out(self, draft: ShipmentDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "draft_kind": draft.draft_kind,
            "shipment_id": draft.shipment_id,
            "replaces_id": draft.replaces_id,
            "transport_request_id": draft.transport_request_id,
            "transport_request_version": draft.transport_request_version,
            "proposed_status": draft.proposed_status,
            "pickup_at": draft.pickup_at,
            "delivered_at": draft.delivered_at,
            "crate_ids": list(draft.crate_ids),
            "courier_name": draft.courier_name,
            "temperature_c": draft.temperature_c,
            "condition_on_arrival": draft.condition_on_arrival,
            "source_custody_event_ids": list(draft.source_custody_event_ids),
            "custody_events": self._custody_out(draft),
            "state": draft.state,
            "updated_at": draft.updated_at,
        }

    def _wire(self, shipment: ShipmentConfirmation) -> dict:
        return {
            "shipment_id": shipment.shipment_id,
            "version": shipment.version,
            "predecessor_version": shipment.predecessor_version,
            "replaces_id": shipment.replaces_id,
            "status": shipment.status,
            "transport_request_id": shipment.transport_request_id,
            "transport_request_version": shipment.transport_request_version,
            "loan_agreement_id": shipment.loan_agreement_id,
            "object_ids": list(shipment.object_ids),
            "crate_ids": list(shipment.crate_ids),
            "pickup_at": shipment.pickup_at,
            "delivered_at": shipment.delivered_at,
            "temperature_c": shipment.temperature_c,
            "condition_on_arrival": shipment.condition_on_arrival,
            "courier_name": shipment.courier_name,
        }

    def _ship_out(self, shipment: ShipmentConfirmation) -> dict:
        out = self._wire(shipment)
        current = self._current_shipment(shipment.shipment_id)
        out["exported_at"] = shipment.exported_at
        out["is_current"] = current is not None and current.version == shipment.version
        return out

    @staticmethod
    def _wire_equal(left: dict, right: dict) -> bool:
        for field in (
            "status",
            "transport_request_id",
            "transport_request_version",
            "loan_agreement_id",
            "object_ids",
            "crate_ids",
            "temperature_c",
            "condition_on_arrival",
            "courier_name",
            "replaces_id",
        ):
            left_value = left.get(field)
            right_value = right.get(field)
            if isinstance(left_value, list) or isinstance(right_value, list):
                if list(left_value or []) != list(right_value or []):
                    return False
            elif left_value != right_value:
                return False
        for field in ("pickup_at", "delivered_at"):
            lval, rval = left.get(field), right.get(field)
            if (lval is None) != (rval is None):
                return False
            if lval is not None and _parse_ts(lval) != _parse_ts(rval):
                return False
        return True

    def _paginate(self, items: List[dict], page: object, page_size: object) -> dict:
        page_number = _need_int(page, "page", minimum=1)
        size = _need_int(page_size, "page_size", minimum=1)
        if size > 50:
            raise _Refusal(422, "page_size", "invalid_page_size",
                           f"page_size must be between 1 and 50; got {size}.")
        total = len(items)
        total_pages = (total + size - 1) // size if total else 0
        start = (page_number - 1) * size
        return {
            "items": items[start:start + size],
            "metadata": {
                "page": page_number,
                "page_size": size,
                "total": total,
                "total_pages": total_pages,
            },
        }

    def _supersede_drafts(
        self,
        kind: str,
        shipment_id: Optional[str],
        replaces_id: Optional[str],
        now: str,
        transport_request_id: Optional[str] = None,
    ) -> None:
        for draft in self.config.shipment_drafts.values():
            if (
                draft.state == "OPEN"
                and draft.draft_kind == kind
                and draft.shipment_id == shipment_id
                and draft.replaces_id == replaces_id
                and (transport_request_id is None or draft.transport_request_id == transport_request_id)
            ):
                draft.state = "SUPERSEDED"
                draft.updated_at = now

    # ---------------------------------------------------------------- receive and inspect

    @tool
    def import_transport_request(
        self,
        transport_request_id: str,
        version: int,
        predecessor_version: Optional[int],
        replaces_id: Optional[str],
        status: Literal["REQUESTED", "CANCELLED"],
        loan_agreement_id: str,
        loan_agreement_version: int,
        certificate_id: str,
        certificate_version: int,
        lender_museum_id: str,
        object_ids: List[str],
        pickup_site_id: str,
        pickup_date: str,
        delivery_site_id: str,
        delivery_date: str,
        crate_count: int,
        climate_control_required: bool,
        requested_at: str,
    ) -> dict:
        """Imports one version of Harborlight Museum's transport-request wire into the carrier's receipt history.

        Each version is stored immutably and currentness is the highest version of the same
        business ID. An exact duplicate receipt, a same-version collision, a later version on a
        CANCELLED ID, or a change to a subject identifier on the same ID is refused with no write.
        A pre-pickup CANCELLED current version cancels that request's planned schedule and
        supersedes its open drafts.

        Args:
            transport_request_id: Business ID from Harborlight's wire.
            version: Version of this business ID; >= 1 and increments by 1.
            predecessor_version: Immediately prior version of the same ID; null only at version 1.
            replaces_id: Terminal prior business ID when this wire is a replacement; null otherwise.
            status: REQUESTED or CANCELLED; CANCELLED is terminal for this ID.
            loan_agreement_id: Opaque loan-agreement reference; empty string is retained and flagged.
            loan_agreement_version: Opaque loan-agreement version; >= 1.
            certificate_id: Opaque coverage-certificate reference; empty string is retained and flagged.
            certificate_version: Opaque coverage-certificate version; >= 1.
            lender_museum_id: Lender museum ID such as KM-GB-014.
            object_ids: Object IDs in received order.
            pickup_site_id: Origin site ID such as KM-LOADING-1.
            pickup_date: Calendar pickup date in YYYY-MM-DD, evaluated in America/New_York.
            delivery_site_id: Destination site ID such as HM-GALLERY-2.
            delivery_date: Calendar delivery date in YYYY-MM-DD, evaluated in America/New_York.
            crate_count: Required number of unique crates.
            climate_control_required: Whether the assigned vehicle must be climate-controlled.
            requested_at: Producer's ISO 8601 UTC issuance timestamp; must not be later than current_time.

        Returns:
            The stored version with received_at, is_current and validation_issues; a refusal carries
            status plus errors[field, code, message] and writes nothing.
        """
        try:
            tid = _need_nonempty_str(transport_request_id, "transport_request_id")
            ver = _need_int(version, "version", minimum=1)
            pred = None if predecessor_version is None else _need_int(predecessor_version, "predecessor_version", minimum=1)
            rep = None if replaces_id is None else _need_nonempty_str(replaces_id, "replaces_id")
            if status not in ("REQUESTED", "CANCELLED"):
                raise _Refusal(422, "status", "invalid_status", "status must be REQUESTED or CANCELLED.")
            la_id = _need_str(loan_agreement_id, "loan_agreement_id")
            la_ver = _need_int(loan_agreement_version, "loan_agreement_version", minimum=1)
            cert_id = _need_str(certificate_id, "certificate_id")
            cert_ver = _need_int(certificate_version, "certificate_version", minimum=1)
            lender = _need_nonempty_str(lender_museum_id, "lender_museum_id")
            objs = _need_str_list(object_ids, "object_ids")
            p_site = _need_nonempty_str(pickup_site_id, "pickup_site_id")
            p_date = _need_date_str(pickup_date, "pickup_date")
            d_site = _need_nonempty_str(delivery_site_id, "delivery_site_id")
            d_date = _need_date_str(delivery_date, "delivery_date")
            crate_count_value = _need_int(crate_count, "crate_count")
            climate = _need_bool(climate_control_required, "climate_control_required")
            req_at = _need_ts_str(requested_at, "requested_at")
            if _parse_ts(req_at) > self._now_dt():
                raise _Refusal(422, "requested_at", "requested_at_in_future",
                               f"requested_at {req_at} must not be later than current_time {self._now_str()}.")
            if ver == 1 and pred is not None:
                raise _Refusal(422, "predecessor_version", "invalid_predecessor",
                               "predecessor_version must be null at version 1.")
            if ver > 1 and pred != ver - 1:
                raise _Refusal(422, "predecessor_version", "invalid_predecessor",
                               f"predecessor_version must equal {ver - 1} for version {ver}.")
            if rep is not None and rep == tid:
                raise _Refusal(422, "replaces_id", "invalid_replaces_id",
                               "replaces_id must name a different transport request ID.")
            incoming = {
                "status": status,
                "loan_agreement_id": la_id,
                "loan_agreement_version": la_ver,
                "certificate_id": cert_id,
                "certificate_version": cert_ver,
                "lender_museum_id": lender,
                "object_ids": objs,
                "pickup_site_id": p_site,
                "pickup_date": p_date,
                "delivery_site_id": d_site,
                "delivery_date": d_date,
                "crate_count": crate_count_value,
                "climate_control_required": climate,
                "requested_at": req_at,
            }
            existing = self._request_versions(tid)
            for row in existing:
                if row.version != ver:
                    continue
                stored = {
                    "status": row.status,
                    "loan_agreement_id": row.loan_agreement_id,
                    "loan_agreement_version": row.loan_agreement_version,
                    "certificate_id": row.certificate_id,
                    "certificate_version": row.certificate_version,
                    "lender_museum_id": row.lender_museum_id,
                    "object_ids": list(row.object_ids),
                    "pickup_site_id": row.pickup_site_id,
                    "pickup_date": row.pickup_date,
                    "delivery_site_id": row.delivery_site_id,
                    "delivery_date": row.delivery_date,
                    "crate_count": row.crate_count,
                    "climate_control_required": row.climate_control_required,
                    "requested_at": _parse_ts(row.requested_at),
                }
                compare = dict(incoming)
                compare["requested_at"] = _parse_ts(req_at)
                if stored == compare:
                    raise _Refusal(422, "version", "duplicate_import",
                                   f"transport_request_id {tid} version {ver} has already been received with an "
                                   f"identical payload.")
                raise _Refusal(422, "version", "version_collision",
                               f"transport_request_id {tid} version {ver} is already stored with different "
                               f"content; send the next version for a correction.")
            current = existing[-1] if existing else None
            if current is not None:
                if current.status == "CANCELLED":
                    raise _Refusal(422, "status", "terminal_transport_request",
                                   f"transport request {tid} is CANCELLED at version {current.version} and accepts "
                                   f"no later same-ID version; issue a replacement with a new ID and "
                                   f"replaces_id {tid}.")
                for field in _SUBJECT_FIELDS:
                    if incoming[field] != getattr(current, field):
                        raise _Refusal(422, field, "subject_identifier_immutable",
                                       f"{field} is {getattr(current, field)!r} on {tid} v{current.version} and "
                                       f"must stay fixed; withdraw the request and issue a replacement with a new "
                                       f"ID and replaces_id {tid}.")
                if incoming["object_ids"] != list(current.object_ids):
                    raise _Refusal(422, "object_ids", "subject_identifier_immutable",
                                   f"object_ids are {list(current.object_ids)!r} on {tid} v{current.version} and "
                                   f"must keep the received order; withdraw the request and issue a replacement "
                                   f"with a new ID and replaces_id {tid}.")
            if rep is not None:
                prior = self._current_request(rep)
                if prior is not None and prior.status != "CANCELLED":
                    raise _Refusal(422, "replaces_id", "predecessor_not_terminal",
                                   f"transport request {rep} is {prior.status} at version {prior.version}; only a "
                                   f"CANCELLED prior ID may be replaced.")
            record = TransportRequest(
                transport_request_id=tid,
                version=ver,
                predecessor_version=pred,
                replaces_id=rep,
                status=status,
                loan_agreement_id=la_id,
                loan_agreement_version=la_ver,
                certificate_id=cert_id,
                certificate_version=cert_ver,
                lender_museum_id=lender,
                object_ids=list(objs),
                pickup_site_id=p_site,
                pickup_date=p_date,
                delivery_site_id=d_site,
                delivery_date=d_date,
                crate_count=crate_count_value,
                climate_control_required=climate,
                requested_at=req_at,
                received_at=self._now_str(),
                is_current=True,
                validation_issues=[],
            )
            record.validation_issues = self._compute_issues(record)
            self.config.transport_requests[f"{tid}#v{ver}"] = record
            self._refresh_request_flags()
            if record.is_current and record.status == "CANCELLED" and not self._request_has_pickup(tid):
                now = self._now_str()
                for schedule in self.config.pickup_schedules.values():
                    if schedule.transport_request_id == tid and schedule.status == "PLANNED" and not schedule.pickup_recorded_at:
                        schedule.status = "CANCELLED"
                        schedule.updated_at = now
                for draft in self.config.shipment_drafts.values():
                    if draft.transport_request_id == tid and draft.state == "OPEN":
                        draft.state = "SUPERSEDED"
                        draft.updated_at = now
            return self._req_out(record)
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_transport_request(self, transport_request_id: str, version: Optional[int] = None) -> dict:
        """Reads one received transport-request version by business ID and optional version.

        Args:
            transport_request_id: Transport-request business ID to read.
            version: Specific version to read; omit to read the current highest version.

        Returns:
            The full stored wire plus received_at, is_current and validation_issues; an unknown ID or
            version returns a 404 envelope.
        """
        try:
            tid = _need_nonempty_str(transport_request_id, "transport_request_id")
            rows = self._request_versions(tid)
            if not rows:
                raise _Refusal(404, "transport_request_id", "unknown_transport_request",
                               f"transport request {tid!r} has not been received.")
            if version is None:
                return self._req_out(rows[-1])
            ver = _need_int(version, "version", minimum=1)
            row = self._request_row(tid, ver)
            if row is None:
                raise _Refusal(404, "version", "unknown_version",
                               f"transport request {tid!r} version {ver} has not been received.")
            return self._req_out(row)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_transport_requests(
        self,
        transport_request_id: Optional[str] = None,
        status: Optional[Literal["REQUESTED", "CANCELLED"]] = None,
        current_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Lists received transport-request versions for discovery and currentness checks.

        Args:
            transport_request_id: Optional business ID filter.
            status: Optional status filter, REQUESTED or CANCELLED.
            current_only: When true, return only the highest version of each business ID; default false.
            page: Page number, 1-based; default 1.
            page_size: Page size, 1 to 50; default 20.

        Returns:
            {items, metadata} where each item is a full stored record with received_at, is_current and
            validation_issues; metadata carries page, page_size, total and total_pages.
        """
        try:
            only_current = _need_bool(current_only, "current_only")
            if status is not None and status not in ("REQUESTED", "CANCELLED"):
                raise _Refusal(422, "status", "invalid_status", "status must be REQUESTED or CANCELLED.")
            tid_filter = None if transport_request_id is None else _need_nonempty_str(transport_request_id, "transport_request_id")
            rows = sorted(
                self.config.transport_requests.values(),
                key=lambda r: (r.transport_request_id, r.version),
            )
            items: List[dict] = []
            for row in rows:
                out = self._req_out(row)
                if tid_filter is not None and out["transport_request_id"] != tid_filter:
                    continue
                if status is not None and out["status"] != status:
                    continue
                if only_current and not out["is_current"]:
                    continue
                items.append(out)
            return self._paginate(items, page, page_size)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_reference_data(
        self,
        kind: Optional[Literal["museum", "site", "object", "vehicle", "crate", "courier"]] = None,
    ) -> dict:
        """Reads local museums, sites, objects, vehicles, crates and couriers plus the climate band.

        Args:
            kind: Optional reference kind filter: museum, site, object, vehicle, crate or courier.

        Returns:
            {items, climate_band} where each item carries kind, code, name and its read-only attributes.
        """
        try:
            if kind is not None and kind not in _KIND_ORDER:
                raise _Refusal(422, "kind", "invalid_kind",
                               "kind must be museum, site, object, vehicle, crate or courier.")
            rows = sorted(
                self.config.reference_data.values(),
                key=lambda r: (_KIND_ORDER.get(r.kind, 99), r.code),
            )
            items = []
            for row in rows:
                if kind is not None and row.kind != kind:
                    continue
                items.append(
                    {
                        "kind": row.kind,
                        "code": row.code,
                        "name": row.name,
                        "attributes": row.attributes.model_dump(exclude_none=True),
                    }
                )
            return {"items": items, "climate_band": self.config.climate_band.model_dump()}
        except _Refusal as exc:
            return exc.payload

    # ---------------------------------------------------------------- schedule

    @tool
    def schedule_pickup(
        self,
        transport_request_id: str,
        transport_request_version: int,
        pickup_window_start: str,
        pickup_window_end: str,
        vehicle_id: str,
        courier_name: str,
        crate_ids: List[str],
    ) -> dict:
        """Reserves a vehicle, courier and crates for the current REQUESTED transport request.

        The named version must be the current version of a REQUESTED request free of blocking
        validation issues. The window must fall on the request's pickup_date in America/New_York
        and end after current_time; the vehicle, courier and crates must be free over the request's
        pickup-to-delivery reservation interval. No wire is written.

        Args:
            transport_request_id: Current transport-request business ID to schedule.
            transport_request_version: The current version of that transport request.
            pickup_window_start: ISO 8601 UTC start of the planned pickup appointment.
            pickup_window_end: ISO 8601 UTC end of the planned pickup appointment.
            vehicle_id: Active vehicle code from list_reference_data, climate-controlled when required.
            courier_name: Active courier name from list_reference_data.
            crate_ids: Exactly crate_count unique crate codes from list_reference_data.

        Returns:
            The PLANNED schedule with schedule_id, resources, climate_setpoint_c and timestamps; pass
            schedule_id to record_pickup, update_pickup_schedule or cancel_pickup_schedule.
        """
        try:
            tid = _need_nonempty_str(transport_request_id, "transport_request_id")
            ver = _need_int(transport_request_version, "transport_request_version", minimum=1)
            req = self._require_version(tid, ver)
            self._require_schedulable(req)
            crate_list = _need_str_list(crate_ids, "crate_ids")
            start, end, setpoint = self._validate_assignment(
                req, pickup_window_start, pickup_window_end, vehicle_id, courier_name, crate_list
            )
            for schedule in self.config.pickup_schedules.values():
                if schedule.transport_request_id == tid and schedule.status == "PLANNED":
                    raise _Refusal(422, "transport_request_id", "schedule_exists",
                                   f"schedule {schedule.schedule_id} is already PLANNED for {tid}; update or "
                                   f"cancel it first.")
            if self._request_has_pickup(tid):
                raise _Refusal(422, "transport_request_id", "pickup_already_recorded",
                               f"pickup is already recorded for {tid}; a second shipment cannot be scheduled "
                               f"for the same transport request.")
            sid = self._alloc_id("schedule_seq", "SCH", self._taken_schedule_ids())
            now = self._now_str()
            schedule = PickupSchedule(
                schedule_id=sid,
                transport_request_id=tid,
                transport_request_version=ver,
                pickup_window_start=_fmt_ts(start),
                pickup_window_end=_fmt_ts(end),
                vehicle_id=_need_nonempty_str(vehicle_id, "vehicle_id"),
                courier_name=_need_nonempty_str(courier_name, "courier_name"),
                crate_ids=list(crate_list),
                climate_setpoint_c=setpoint,
                status="PLANNED",
                pickup_recorded_at=None,
                created_at=now,
                updated_at=now,
            )
            self.config.pickup_schedules[sid] = schedule
            return self._sched_out(schedule)
        except _Refusal as exc:
            return exc.payload

    @tool
    def update_pickup_schedule(
        self,
        schedule_id: str,
        pickup_window_start: str,
        pickup_window_end: str,
        vehicle_id: str,
        courier_name: str,
        crate_ids: List[str],
    ) -> dict:
        """Replaces the editable assignment of an unpicked PLANNED schedule.

        Revalidates against the current version of the same transport request, rebases the schedule
        to that version, and applies the same eligibility, window, resource and climate rules as
        schedule_pickup with this schedule excluded from conflict checks. Refused after pickup or
        when the current request is CANCELLED or carries blocking issues.

        Args:
            schedule_id: Schedule ID from schedule_pickup or list_pickup_schedules.
            pickup_window_start: New ISO 8601 UTC pickup-window start on the current request's pickup_date.
            pickup_window_end: New ISO 8601 UTC pickup-window end after the start and after current_time.
            vehicle_id: New active vehicle code.
            courier_name: New active courier name.
            crate_ids: New unique crate codes, exactly the current request's crate_count.

        Returns:
            The updated PLANNED schedule with its rebased transport_request_version and updated_at.
        """
        try:
            sid = _need_nonempty_str(schedule_id, "schedule_id")
            schedule = self.config.pickup_schedules.get(sid)
            if schedule is None:
                raise _Refusal(404, "schedule_id", "unknown_schedule", f"schedule {sid!r} does not exist.")
            if schedule.status != "PLANNED" or schedule.pickup_recorded_at:
                raise _Refusal(422, "schedule_id", "schedule_locked",
                               f"schedule {sid} is {schedule.status}"
                               f"{' with pickup recorded' if schedule.pickup_recorded_at else ''}; only a "
                               f"PLANNED schedule without pickup can be changed.")
            tid = schedule.transport_request_id
            current = self._current_request(tid)
            if current is None:
                raise _Refusal(422, "schedule_id", "missing_transport_request",
                               f"transport request {tid!r} is no longer held; the schedule cannot be revalidated.")
            self._require_schedulable(current)
            crate_list = _need_str_list(crate_ids, "crate_ids")
            start, end, setpoint = self._validate_assignment(
                current,
                pickup_window_start,
                pickup_window_end,
                vehicle_id,
                courier_name,
                crate_list,
                exclude_schedule_id=sid,
            )
            schedule.transport_request_version = current.version
            schedule.pickup_window_start = _fmt_ts(start)
            schedule.pickup_window_end = _fmt_ts(end)
            schedule.vehicle_id = _need_nonempty_str(vehicle_id, "vehicle_id")
            schedule.courier_name = _need_nonempty_str(courier_name, "courier_name")
            schedule.crate_ids = list(crate_list)
            schedule.climate_setpoint_c = setpoint
            schedule.updated_at = self._now_str()
            return self._sched_out(schedule)
        except _Refusal as exc:
            return exc.payload

    @tool
    def cancel_pickup_schedule(self, schedule_id: str) -> dict:
        """Cancels an unpicked PLANNED schedule and releases its vehicle, courier and crates.

        The transport request itself is not cancelled. A schedule that is already CANCELLED or
        COMPLETED, or that has a recorded pickup, is refused with no state change.

        Args:
            schedule_id: Schedule ID to cancel.

        Returns:
            The CANCELLED schedule with its released resources and updated_at.
        """
        try:
            sid = _need_nonempty_str(schedule_id, "schedule_id")
            schedule = self.config.pickup_schedules.get(sid)
            if schedule is None:
                raise _Refusal(404, "schedule_id", "unknown_schedule", f"schedule {sid!r} does not exist.")
            if schedule.status != "PLANNED" or schedule.pickup_recorded_at:
                raise _Refusal(422, "schedule_id", "schedule_locked",
                               f"schedule {sid} is {schedule.status}"
                               f"{' with pickup recorded' if schedule.pickup_recorded_at else ''}; only an "
                               f"unpicked PLANNED schedule can be cancelled.")
            schedule.status = "CANCELLED"
            schedule.updated_at = self._now_str()
            return self._sched_out(schedule)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_pickup_schedules(
        self,
        transport_request_id: Optional[str] = None,
        status: Optional[Literal["PLANNED", "CANCELLED", "COMPLETED"]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Lists local pickup schedules to recover schedule IDs and inspect resource commitments.

        Args:
            transport_request_id: Optional transport-request business ID filter.
            status: Optional status filter: PLANNED, CANCELLED or COMPLETED.
            page: Page number, 1-based; default 1.
            page_size: Page size, 1 to 50; default 20.

        Returns:
            {items, metadata} where each item carries the schedule fields; metadata holds page,
            page_size, total and total_pages.
        """
        try:
            if status is not None and status not in ("PLANNED", "CANCELLED", "COMPLETED"):
                raise _Refusal(422, "status", "invalid_status",
                               "status must be PLANNED, CANCELLED or COMPLETED.")
            tid_filter = None if transport_request_id is None else _need_nonempty_str(transport_request_id, "transport_request_id")
            rows = sorted(self.config.pickup_schedules.values(), key=lambda s: s.schedule_id)
            items = []
            for row in rows:
                if tid_filter is not None and row.transport_request_id != tid_filter:
                    continue
                if status is not None and row.status != status:
                    continue
                items.append(self._sched_out(row))
            return self._paginate(items, page, page_size)
        except _Refusal as exc:
            return exc.payload

    # ---------------------------------------------------------------- custody

    @tool
    def record_pickup(
        self,
        schedule_id: str,
        pickup_at: str,
        signed_by_name: str,
        crate_ids: List[str],
        temperature_c: float,
    ) -> dict:
        """Records signed release at the origin dock and stages a PICKED_UP shipment draft.

        The schedule must be PLANNED without a recorded pickup and must still reference the current
        REQUESTED version. pickup_at must not be later than current_time, must fall on the request's
        pickup_date in America/New_York and not precede the schedule's creation. The actual crate
        set must equal the scheduled set. Writes a PICKUP custody event, a pickup temperature reading
        and an OPEN PICKUP draft; no wire is produced.

        Args:
            schedule_id: PLANNED schedule ID from schedule_pickup.
            pickup_at: Signed release instant in ISO 8601 UTC.
            signed_by_name: Origin contact who signed release of the crates.
            crate_ids: Actual unique crate codes, equal to the scheduled crate set.
            temperature_c: Pickup temperature in degrees Celsius to exactly one decimal.

        Returns:
            The OPEN PICKUP draft with draft_id, source_custody_event_ids, custody_events carrying
            the signed release and proposed_status PICKED_UP; pass draft_id to record_delivery,
            update_shipment_draft or export_shipment_confirmation.
        """
        try:
            sid = _need_nonempty_str(schedule_id, "schedule_id")
            schedule = self.config.pickup_schedules.get(sid)
            if schedule is None:
                raise _Refusal(404, "schedule_id", "unknown_schedule", f"schedule {sid!r} does not exist.")
            if schedule.status != "PLANNED":
                raise _Refusal(422, "schedule_id", "schedule_not_planned",
                               f"schedule {sid} is {schedule.status}; only a PLANNED schedule can be picked up.")
            if schedule.pickup_recorded_at:
                raise _Refusal(422, "schedule_id", "duplicate_pickup",
                               f"pickup is already recorded for schedule {sid} at {schedule.pickup_recorded_at}.")
            tid = schedule.transport_request_id
            req = self._require_version(tid, schedule.transport_request_version)
            self._require_schedulable(req)
            if self._request_has_pickup(tid):
                raise _Refusal(422, "schedule_id", "duplicate_pickup",
                               f"pickup is already recorded for transport request {tid}.")
            pickup_text = _need_ts_str(pickup_at, "pickup_at")
            pickup_dt = _parse_ts(pickup_text)
            now = self._now_dt()
            if pickup_dt > now:
                raise _Refusal(422, "pickup_at", "pickup_in_future",
                               f"pickup_at {pickup_text} must not be later than current_time {self._now_str()}.")
            if _ny_date(pickup_dt) != _parse_date(req.pickup_date):
                raise _Refusal(422, "pickup_at", "pickup_date_mismatch",
                               f"pickup_at must fall on {req.pickup_date} in America/New_York; "
                               f"{pickup_text} is {_ny_date(pickup_dt).isoformat()} there.")
            if schedule.created_at and pickup_dt < _parse_ts(schedule.created_at):
                raise _Refusal(422, "pickup_at", "pickup_before_schedule",
                               f"pickup_at must be at or after the schedule creation "
                               f"{schedule.created_at}.")
            signer = _need_nonempty_str(signed_by_name, "signed_by_name")
            actual_crates = _need_str_list(crate_ids, "crate_ids")
            if len(set(actual_crates)) != len(actual_crates):
                raise _Refusal(422, "crate_ids", "duplicate_crate",
                               f"crate_ids must be unique; got {actual_crates!r}.")
            if set(actual_crates) != set(schedule.crate_ids) or len(actual_crates) != req.crate_count:
                raise _Refusal(422, "crate_ids", "crate_mismatch",
                               f"actual crates {sorted(actual_crates)!r} must equal the scheduled crate set "
                               f"{sorted(schedule.crate_ids)!r} with {req.crate_count} entries.")
            temperature = _need_one_decimal(temperature_c, "temperature_c")
            now_text = self._now_str()
            draft_id = self._alloc_id("draft_seq", "DFT", self._taken_draft_ids())
            custody_id = self._alloc_id("custody_seq", "CUS", self._taken_custody_ids())
            reading_id = self._alloc_id("reading_seq", "TEMP", self._taken_reading_ids())
            self._supersede_drafts("PICKUP", None, None, now_text, transport_request_id=tid)
            self.config.custody_events[custody_id] = CustodyEvent(
                custody_event_id=custody_id,
                draft_id=draft_id,
                event_type="PICKUP",
                occurred_at=pickup_text,
                site_id=req.pickup_site_id,
                signed_by_name=signer,
                courier_name=schedule.courier_name,
                temperature_reading_id=reading_id,
            )
            self.config.temperature_readings[reading_id] = TemperatureReading(
                reading_id=reading_id,
                draft_id=draft_id,
                phase="PICKUP",
                recorded_at=pickup_text,
                temperature_c=temperature,
            )
            draft = ShipmentDraft(
                draft_id=draft_id,
                draft_kind="PICKUP",
                shipment_id=None,
                replaces_id=None,
                transport_request_id=tid,
                transport_request_version=req.version,
                proposed_status="PICKED_UP",
                pickup_at=pickup_text,
                delivered_at=None,
                crate_ids=list(actual_crates),
                courier_name=schedule.courier_name,
                temperature_c=temperature,
                condition_on_arrival=None,
                source_custody_event_ids=[custody_id],
                state="OPEN",
                updated_at=now_text,
            )
            self.config.shipment_drafts[draft_id] = draft
            schedule.pickup_recorded_at = pickup_text
            schedule.updated_at = now_text
            return self._draft_out(draft)
        except _Refusal as exc:
            return exc.payload

    @tool
    def record_delivery(
        self,
        delivered_at: str,
        signed_by_name: str,
        temperature_c: float,
        condition_on_arrival: Literal["GOOD", "MINOR_DAMAGE", "MAJOR_DAMAGE"],
        draft_id: Optional[str] = None,
        shipment_id: Optional[str] = None,
    ) -> dict:
        """Records signed receipt at the destination and completes a DELIVERED shipment draft.

        Supply exactly one of draft_id (an OPEN PICKUP draft) or shipment_id (the current PICKED_UP
        confirmation, which yields a new OPEN DELIVERY draft). The delivery instant must not be later
        than current_time, must not precede the recorded pickup, and must fall on the authorizing
        request version's delivery_date in America/New_York. Delivery stays allowed after a post-pickup
        request cancellation or replacement. Writes a DELIVERY custody event, a delivery temperature
        reading and the DELIVERED draft, and completes the matching PLANNED schedule.

        Args:
            delivered_at: Signed receipt instant in ISO 8601 UTC.
            signed_by_name: Destination contact who signed receipt of the crates.
            temperature_c: Delivery temperature in degrees Celsius to exactly one decimal.
            condition_on_arrival: GOOD, MINOR_DAMAGE or MAJOR_DAMAGE.
            draft_id: OPEN PICKUP draft ID; supply exactly one of draft_id or shipment_id.
            shipment_id: Current PICKED_UP shipment-confirmation ID.

        Returns:
            The OPEN DELIVERY draft with draft_id, delivered_at, condition_on_arrival,
            source_custody_event_ids and custody_events carrying both signed handoffs; export it
            with export_shipment_confirmation.
        """
        try:
            if (draft_id is None) == (shipment_id is None):
                raise _Refusal(422, "draft_id", "invalid_target",
                               "supply exactly one of draft_id or shipment_id.")
            condition_text = _need_str(condition_on_arrival, "condition_on_arrival")
            if condition_text not in ("GOOD", "MINOR_DAMAGE", "MAJOR_DAMAGE"):
                raise _Refusal(422, "condition_on_arrival", "invalid_condition",
                               "condition_on_arrival must be GOOD, MINOR_DAMAGE or MAJOR_DAMAGE.")
            delivered_text = _need_ts_str(delivered_at, "delivered_at")
            delivered_dt = _parse_ts(delivered_text)
            signer = _need_nonempty_str(signed_by_name, "signed_by_name")
            temperature = _need_one_decimal(temperature_c, "temperature_c")
            now = self._now_dt()
            if delivered_dt > now:
                raise _Refusal(422, "delivered_at", "delivery_in_future",
                               f"delivered_at {delivered_text} must not be later than current_time "
                               f"{self._now_str()}.")
            source_events: List[str] = []
            from_shipment = False
            if draft_id is not None:
                did = _need_nonempty_str(draft_id, "draft_id")
                draft = self.config.shipment_drafts.get(did)
                if draft is None:
                    raise _Refusal(404, "draft_id", "unknown_draft", f"draft {did!r} does not exist.")
                if draft.state != "OPEN":
                    raise _Refusal(422, "draft_id", "draft_not_open",
                                   f"draft {did} is {draft.state}; only an OPEN draft can receive a delivery.")
                if draft.draft_kind != "PICKUP" or draft.proposed_status != "PICKED_UP":
                    raise _Refusal(422, "draft_id", "invalid_draft_kind",
                                   f"draft {did} is {draft.draft_kind} with status {draft.proposed_status}; a "
                                   f"delivery requires an OPEN PICKUP draft.")
                pickup_evidence = [
                    cid for cid in draft.source_custody_event_ids
                    if cid in self.config.custody_events
                    and self.config.custody_events[cid].event_type == "PICKUP"
                ]
                if not pickup_evidence:
                    raise _Refusal(422, "draft_id", "missing_pickup_evidence",
                                   f"draft {did} has no recorded PICKUP custody event.")
                source_events = list(draft.source_custody_event_ids)
                target_draft = draft
            else:
                shid = _need_nonempty_str(shipment_id, "shipment_id")
                current = self._current_shipment(shid)
                if current is None:
                    raise _Refusal(404, "shipment_id", "unknown_shipment", f"shipment {shid!r} does not exist.")
                if current.status == "VOID":
                    raise _Refusal(422, "shipment_id", "terminal_shipment",
                                   f"shipment {shid} is VOID at version {current.version}; a voided shipment "
                                   f"cannot receive a delivery.")
                if current.status == "DELIVERED":
                    raise _Refusal(422, "shipment_id", "duplicate_delivery",
                                   f"shipment {shid} v{current.version} already records a delivery.")
                now_text = self._now_str()
                from_shipment = True
                target_draft = ShipmentDraft(
                    draft_id="",
                    draft_kind="DELIVERY",
                    shipment_id=shid,
                    replaces_id=None,
                    transport_request_id=current.transport_request_id,
                    transport_request_version=current.transport_request_version,
                    proposed_status="PICKED_UP",
                    pickup_at=current.pickup_at,
                    delivered_at=None,
                    crate_ids=list(current.crate_ids),
                    courier_name=current.courier_name,
                    temperature_c=current.temperature_c,
                    condition_on_arrival=None,
                    source_custody_event_ids=list(current.source_custody_event_ids),
                    state="OPEN",
                    updated_at=now_text,
                )
                source_events = list(current.source_custody_event_ids)
            req = self._request_row(target_draft.transport_request_id, target_draft.transport_request_version)
            if req is None:
                raise _Refusal(422, "draft_id", "missing_transport_request",
                               f"authorizing transport request {target_draft.transport_request_id} v"
                               f"{target_draft.transport_request_version} is not held.")
            pickup_dt = _parse_ts(target_draft.pickup_at)
            if delivered_dt < pickup_dt:
                raise _Refusal(422, "delivered_at", "delivery_before_pickup",
                               f"delivered_at {delivered_text} must not precede pickup_at {target_draft.pickup_at}.")
            if _ny_date(delivered_dt) != _parse_date(req.delivery_date):
                raise _Refusal(422, "delivered_at", "delivery_date_mismatch",
                               f"delivered_at must fall on {req.delivery_date} in America/New_York; "
                               f"{delivered_text} is {_ny_date(delivered_dt).isoformat()} there.")
            if target_draft.draft_id == "":
                target_draft.draft_id = self._alloc_id("draft_seq", "DFT", self._taken_draft_ids())
            custody_id = self._alloc_id("custody_seq", "CUS", self._taken_custody_ids())
            reading_id = self._alloc_id("reading_seq", "TEMP", self._taken_reading_ids())
            now_text = self._now_str()
            self.config.custody_events[custody_id] = CustodyEvent(
                custody_event_id=custody_id,
                draft_id=target_draft.draft_id,
                event_type="DELIVERY",
                occurred_at=delivered_text,
                site_id=req.delivery_site_id,
                signed_by_name=signer,
                courier_name=target_draft.courier_name,
                temperature_reading_id=reading_id,
            )
            self.config.temperature_readings[reading_id] = TemperatureReading(
                reading_id=reading_id,
                draft_id=target_draft.draft_id,
                phase="DELIVERY",
                recorded_at=delivered_text,
                temperature_c=temperature,
            )
            target_draft.draft_kind = "DELIVERY"
            target_draft.proposed_status = "DELIVERED"
            target_draft.delivered_at = delivered_text
            target_draft.temperature_c = temperature
            target_draft.condition_on_arrival = condition_text
            target_draft.source_custody_event_ids = source_events + [custody_id]
            target_draft.state = "OPEN"
            target_draft.updated_at = now_text
            if from_shipment:
                self._supersede_drafts(
                    "DELIVERY",
                    target_draft.shipment_id,
                    None,
                    now_text,
                    transport_request_id=target_draft.transport_request_id,
                )
            self.config.shipment_drafts[target_draft.draft_id] = target_draft
            for schedule in self.config.pickup_schedules.values():
                if (
                    schedule.transport_request_id == target_draft.transport_request_id
                    and schedule.status == "PLANNED"
                    and schedule.pickup_recorded_at
                ):
                    schedule.status = "COMPLETED"
                    schedule.updated_at = now_text
            return self._draft_out(target_draft)
        except _Refusal as exc:
            return exc.payload

    @tool
    def update_shipment_draft(
        self,
        draft_id: str,
        pickup_at: Optional[str] = None,
        delivered_at: Optional[str] = None,
        crate_ids: Optional[List[str]] = None,
        courier_name: Optional[str] = None,
        temperature_c: Optional[float] = None,
        condition_on_arrival: Optional[Literal["GOOD", "MINOR_DAMAGE", "MAJOR_DAMAGE"]] = None,
    ) -> dict:
        """Corrects an unsent PICKUP or DELIVERY draft's event data before export.

        Only an OPEN PICKUP or DELIVERY draft can be edited, and at least one field must be supplied.
        Event instants must stay on the authorizing request's pickup_date or delivery_date in
        America/New_York, not be later than current_time, and keep delivered_at at or after pickup_at.
        Crate corrections must be unique catalog crates matching the request's crate_count, and
        condition_on_arrival is accepted only on a DELIVERED draft. The linked custody event,
        temperature reading and schedule crate set are updated with the draft; no wire is produced.

        Args:
            draft_id: OPEN PICKUP or DELIVERY draft ID.
            pickup_at: Corrected ISO 8601 UTC pickup instant.
            delivered_at: Corrected ISO 8601 UTC delivery instant.
            crate_ids: Corrected unique crate codes, exactly the request crate_count.
            courier_name: Corrected active courier name.
            temperature_c: Corrected event temperature in degrees Celsius to exactly one decimal.
            condition_on_arrival: Corrected arrival condition on a DELIVERED draft.

        Returns:
            The updated OPEN draft with its new values and updated_at.
        """
        try:
            did = _need_nonempty_str(draft_id, "draft_id")
            draft = self.config.shipment_drafts.get(did)
            if draft is None:
                raise _Refusal(404, "draft_id", "unknown_draft", f"draft {did!r} does not exist.")
            if draft.state != "OPEN":
                raise _Refusal(422, "draft_id", "draft_not_open",
                               f"draft {did} is {draft.state}; only an OPEN draft can be edited.")
            if draft.draft_kind not in ("PICKUP", "DELIVERY"):
                raise _Refusal(422, "draft_id", "invalid_draft_kind",
                               f"draft {did} is {draft.draft_kind}; prepared CORRECTION, VOID and REPLACEMENT "
                               f"drafts are published through export_shipment_confirmation without local edits.")
            if all(
                value is None
                for value in (pickup_at, delivered_at, crate_ids, courier_name, temperature_c, condition_on_arrival)
            ):
                raise _Refusal(422, "draft_id", "no_changes",
                               "supply at least one of pickup_at, delivered_at, crate_ids, courier_name, "
                               "temperature_c or condition_on_arrival.")
            req = self._request_row(draft.transport_request_id, draft.transport_request_version)
            if req is None:
                raise _Refusal(422, "draft_id", "missing_transport_request",
                               f"authorizing transport request {draft.transport_request_id} v"
                               f"{draft.transport_request_version} is not held.")
            now = self._now_dt()
            new_pickup = draft.pickup_at
            new_delivered = draft.delivered_at
            if pickup_at is not None:
                text = _need_ts_str(pickup_at, "pickup_at")
                parsed = _parse_ts(text)
                if parsed > now:
                    raise _Refusal(422, "pickup_at", "pickup_in_future",
                                   f"pickup_at must not be later than current_time {self._now_str()}.")
                if _ny_date(parsed) != _parse_date(req.pickup_date):
                    raise _Refusal(422, "pickup_at", "pickup_date_mismatch",
                                   f"pickup_at must fall on {req.pickup_date} in America/New_York.")
                new_pickup = text
            if delivered_at is not None:
                if draft.proposed_status != "DELIVERED":
                    raise _Refusal(422, "delivered_at", "invalid_field_combination",
                                   "delivered_at cannot be set on a PICKED_UP draft; record the delivery with "
                                   "record_delivery.")
                text = _need_ts_str(delivered_at, "delivered_at")
                parsed = _parse_ts(text)
                if parsed > now:
                    raise _Refusal(422, "delivered_at", "delivery_in_future",
                                   f"delivered_at must not be later than current_time {self._now_str()}.")
                if _ny_date(parsed) != _parse_date(req.delivery_date):
                    raise _Refusal(422, "delivered_at", "delivery_date_mismatch",
                                   f"delivered_at must fall on {req.delivery_date} in America/New_York.")
                new_delivered = text
            if new_delivered is not None and _parse_ts(new_delivered) < _parse_ts(new_pickup):
                raise _Refusal(422, "delivered_at", "delivery_before_pickup",
                               f"delivered_at {new_delivered} must not precede pickup_at {new_pickup}.")
            new_crates = list(draft.crate_ids)
            if crate_ids is not None:
                crates = _need_str_list(crate_ids, "crate_ids")
                if len(set(crates)) != len(crates):
                    raise _Refusal(422, "crate_ids", "duplicate_crate", f"crate_ids must be unique; got {crates!r}.")
                if len(crates) != req.crate_count:
                    raise _Refusal(422, "crate_ids", "crate_count_mismatch",
                                   f"transport request {req.transport_request_id} v{req.version} requires "
                                   f"{req.crate_count} crates; got {len(crates)}.")
                for code in crates:
                    if self._ref("crate", code) is None:
                        raise _Refusal(422, "crate_ids", "unknown_crate",
                                       f"crate {code!r} is not in the Crateway crate catalog.")
                new_crates = crates
            new_courier = draft.courier_name
            if courier_name is not None:
                cname = _need_nonempty_str(courier_name, "courier_name")
                courier = self._ref("courier", cname)
                if courier is None:
                    raise _Refusal(422, "courier_name", "unknown_courier",
                                   f"courier {cname!r} is not on the Crateway roster.")
                if courier.attributes.active is False:
                    raise _Refusal(422, "courier_name", "inactive_courier", f"courier {cname!r} is not active.")
                new_courier = cname
            new_temperature = draft.temperature_c
            if temperature_c is not None:
                new_temperature = _need_one_decimal(temperature_c, "temperature_c")
            new_condition = draft.condition_on_arrival
            if condition_on_arrival is not None:
                condition_text = _need_str(condition_on_arrival, "condition_on_arrival")
                if condition_text not in ("GOOD", "MINOR_DAMAGE", "MAJOR_DAMAGE"):
                    raise _Refusal(422, "condition_on_arrival", "invalid_condition",
                                   "condition_on_arrival must be GOOD, MINOR_DAMAGE or MAJOR_DAMAGE.")
                if draft.proposed_status != "DELIVERED":
                    raise _Refusal(422, "condition_on_arrival", "invalid_field_combination",
                                   "condition_on_arrival belongs to a DELIVERED draft only.")
                new_condition = condition_text
            now_text = self._now_str()
            phase = "PICKUP" if draft.proposed_status == "PICKED_UP" else "DELIVERY"
            event_type = "PICKUP" if phase == "PICKUP" else "DELIVERY"
            for cid in draft.source_custody_event_ids:
                event = self.config.custody_events.get(cid)
                if event is None:
                    continue
                event.courier_name = new_courier
                if event.event_type == event_type:
                    if event_type == "PICKUP":
                        event.occurred_at = new_pickup
                    else:
                        event.occurred_at = new_delivered or event.occurred_at
                reading = self.config.temperature_readings.get(event.temperature_reading_id)
                if reading is not None and reading.phase == phase:
                    reading.temperature_c = new_temperature
                    reading.recorded_at = event.occurred_at
            draft.pickup_at = new_pickup
            draft.delivered_at = new_delivered
            draft.crate_ids = new_crates
            draft.courier_name = new_courier
            draft.temperature_c = new_temperature
            draft.condition_on_arrival = new_condition
            draft.updated_at = now_text
            if crate_ids is not None:
                for schedule in self.config.pickup_schedules.values():
                    if (
                        schedule.transport_request_id == draft.transport_request_id
                        and schedule.pickup_recorded_at
                        and schedule.status in ("PLANNED", "COMPLETED")
                    ):
                        schedule.crate_ids = list(new_crates)
                        schedule.updated_at = now_text
            return self._draft_out(draft)
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_shipment_draft(self, draft_id: str) -> dict:
        """Reads an unsent or exported shipment draft by local draft ID.

        Args:
            draft_id: Local draft ID from record_pickup, record_delivery or prepare_shipment_revision.

        Returns:
            The full local draft with proposed_status, event data, source custody event IDs,
            custody_events (each with signed_by_name, site_id, occurred_at and temperature_c) and
            state; an unknown ID returns a 404 envelope.
        """
        try:
            did = _need_nonempty_str(draft_id, "draft_id")
            draft = self.config.shipment_drafts.get(did)
            if draft is None:
                raise _Refusal(404, "draft_id", "unknown_draft", f"draft {did!r} does not exist.")
            return self._draft_out(draft)
        except _Refusal as exc:
            return exc.payload

    # ---------------------------------------------------------------- export and revisions

    @tool
    def export_shipment_confirmation(self, draft_id: str) -> dict:
        """Publishes an open shipment draft as the next full shipment-confirmation wire.

        A draft without a shipment_id receives the next SHIP business ID at version 1; a draft that
        names one receives the next version with predecessor_version equal to the current version and
        preserves the current replaces_id. A VOID current version is terminal. The wire copies
        loan_agreement_id and object_ids from the authorizing transport request version, carries
        PICKED_UP with delivered_at and condition_on_arrival null, DELIVERED with both set, and
        requires event-appropriate custody evidence and a one-decimal temperature. An export that
        matches the current version exactly is refused rather than published.

        Args:
            draft_id: OPEN draft ID from record_pickup, record_delivery or prepare_shipment_revision.

        Returns:
            The published wire with shipment_id, version, predecessor_version, replaces_id, status,
            transport-request references, object_ids, crate_ids, pickup_at, delivered_at,
            temperature_c, condition_on_arrival and courier_name.
        """
        try:
            did = _need_nonempty_str(draft_id, "draft_id")
            draft = self.config.shipment_drafts.get(did)
            if draft is None:
                raise _Refusal(404, "draft_id", "unknown_draft", f"draft {did!r} does not exist.")
            if draft.state != "OPEN":
                raise _Refusal(422, "draft_id", "draft_not_open",
                               f"draft {did} is {draft.state}; only an OPEN draft can be exported.")
            req = self._request_row(draft.transport_request_id, draft.transport_request_version)
            if req is None:
                raise _Refusal(422, "draft_id", "missing_transport_request",
                               f"authorizing transport request {draft.transport_request_id} v"
                               f"{draft.transport_request_version} is not held.")
            for cid in draft.source_custody_event_ids:
                if cid not in self.config.custody_events:
                    raise _Refusal(422, "source_custody_event_ids", "missing_custody_evidence",
                                   f"custody event {cid!r} is not recorded; record the handoff before export.")
            crates = list(draft.crate_ids)
            if len(set(crates)) != len(crates):
                raise _Refusal(422, "crate_ids", "duplicate_crate", f"crate_ids must be unique; got {crates!r}.")
            if len(crates) != req.crate_count:
                raise _Refusal(422, "crate_ids", "crate_count_mismatch",
                               f"transport request {req.transport_request_id} v{req.version} requires "
                               f"{req.crate_count} crates; the draft carries {len(crates)}.")
            temperature = _need_one_decimal(draft.temperature_c, "temperature_c")
            now = self._now_dt()
            status = draft.proposed_status
            delivered_at = draft.delivered_at
            condition = draft.condition_on_arrival
            if status in ("PICKED_UP", "DELIVERED"):
                pickup_dt = _parse_ts(draft.pickup_at)
                if pickup_dt > now:
                    raise _Refusal(422, "pickup_at", "pickup_in_future",
                                   f"pickup_at {draft.pickup_at} is later than current_time {self._now_str()}.")
                if _ny_date(pickup_dt) != _parse_date(req.pickup_date):
                    raise _Refusal(422, "pickup_at", "pickup_date_mismatch",
                                   f"pickup_at must fall on {req.pickup_date} in America/New_York.")
                if status == "PICKED_UP":
                    if delivered_at is not None or condition is not None:
                        raise _Refusal(422, "delivered_at", "invalid_pickup_payload",
                                       "a PICKED_UP confirmation carries delivered_at null and "
                                       "condition_on_arrival null.")
                    delivered_at = None
                    condition = None
                else:
                    if delivered_at is None or condition is None:
                        raise _Refusal(422, "delivered_at", "missing_delivery_evidence",
                                       "a DELIVERED confirmation requires delivered_at and condition_on_arrival.")
                    delivery_dt = _parse_ts(delivered_at)
                    if delivery_dt < pickup_dt:
                        raise _Refusal(422, "delivered_at", "delivery_before_pickup",
                                       f"delivered_at {delivered_at} must not precede pickup_at {draft.pickup_at}.")
                    if delivery_dt > now:
                        raise _Refusal(422, "delivered_at", "delivery_in_future",
                                       f"delivered_at {delivered_at} is later than current_time {self._now_str()}.")
                    if _ny_date(delivery_dt) != _parse_date(req.delivery_date):
                        raise _Refusal(422, "delivered_at", "delivery_date_mismatch",
                                       f"delivered_at must fall on {req.delivery_date} in America/New_York.")
            now_text = self._now_str()
            if draft.shipment_id is None:
                shipment_id = self._alloc_id("shipment_seq", "SHIP", self._taken_shipment_ids())
                version = 1
                predecessor = None
                replaces = draft.replaces_id
            else:
                current = self._current_shipment(draft.shipment_id)
                if current is None:
                    raise _Refusal(404, "shipment_id", "unknown_shipment",
                                   f"shipment {draft.shipment_id!r} does not exist.")
                if current.status == "VOID":
                    raise _Refusal(422, "shipment_id", "terminal_shipment",
                                   f"shipment {current.shipment_id} is VOID at version {current.version}; issue a "
                                   f"replacement with a new ID instead of a later same-ID version.")
                shipment_id = current.shipment_id
                version = current.version + 1
                predecessor = current.version
                replaces = current.replaces_id
                if self._wire_equal(
                    {
                        "status": status,
                        "transport_request_id": req.transport_request_id,
                        "transport_request_version": req.version,
                        "loan_agreement_id": req.loan_agreement_id,
                        "object_ids": list(req.object_ids),
                        "crate_ids": crates,
                        "temperature_c": temperature,
                        "condition_on_arrival": condition,
                        "courier_name": draft.courier_name,
                        "replaces_id": replaces,
                        "pickup_at": draft.pickup_at,
                        "delivered_at": delivered_at,
                    },
                    self._wire(current),
                ):
                    raise _Refusal(422, "draft_id", "unchanged_export",
                                   f"the draft matches shipment {shipment_id} v{current.version} exactly; a "
                                   f"correction or status change is required before a new version is published.")
            record = ShipmentConfirmation(
                shipment_id=shipment_id,
                version=version,
                predecessor_version=predecessor,
                replaces_id=replaces,
                status=status,
                transport_request_id=req.transport_request_id,
                transport_request_version=req.version,
                loan_agreement_id=req.loan_agreement_id,
                object_ids=list(req.object_ids),
                crate_ids=crates,
                pickup_at=draft.pickup_at,
                delivered_at=delivered_at,
                temperature_c=temperature,
                condition_on_arrival=condition,
                courier_name=draft.courier_name,
                exported_at=now_text,
                is_current=True,
                source_custody_event_ids=list(draft.source_custody_event_ids),
            )
            self.config.shipments[f"{shipment_id}#v{version}"] = record
            self._refresh_shipment_flags()
            draft.state = "EXPORTED"
            draft.shipment_id = shipment_id
            draft.updated_at = now_text
            return self._wire(record)
        except _Refusal as exc:
            return exc.payload

    @tool
    def prepare_shipment_revision(
        self,
        mode: Literal["CORRECTION", "VOID", "REPLACEMENT"],
        shipment_id: str,
        crate_ids: Optional[List[str]] = None,
        courier_name: Optional[str] = None,
        temperature_c: Optional[float] = None,
        condition_on_arrival: Optional[Literal["GOOD", "MINOR_DAMAGE", "MAJOR_DAMAGE"]] = None,
        pickup_at: Optional[str] = None,
        delivered_at: Optional[str] = None,
        transport_request_id: Optional[str] = None,
        transport_request_version: Optional[int] = None,
    ) -> dict:
        """Stages a same-ID correction or void, or a new-ID replacement, for an exported shipment.

        Nothing is published until export_shipment_confirmation runs. CORRECTION keeps the shipment
        ID and next version and accepts only crate_ids, courier_name, temperature_c and
        condition_on_arrival changes; pickup_at, delivered_at and the authorizing request require a
        void plus replacement. VOID keeps the same ID, preserves the last known event values and
        accepts no correction fields. REPLACEMENT requires the current VOID version, publishes under a
        new shipment ID at version 1 with replaces_id naming the voided ID, keeps the voided record's
        status, and may correct crate, courier, temperature, condition and event instants plus the
        authorizing request ID and version. A later preparation for the same target and mode
        supersedes the existing open draft.

        Args:
            mode: CORRECTION, VOID or REPLACEMENT.
            shipment_id: Current shipment ID for a correction or void; the current VOID ID for a replacement.
            crate_ids: Corrected unique crate codes matching the selected request's crate_count.
            courier_name: Corrected active courier name.
            temperature_c: Corrected temperature in degrees Celsius to exactly one decimal.
            condition_on_arrival: Corrected arrival condition; DELIVERED records only.
            pickup_at: Corrected pickup instant; REPLACEMENT only.
            delivered_at: Corrected delivery instant; REPLACEMENT of a delivered record only.
            transport_request_id: Corrected authorizing request ID; REPLACEMENT only, with its version.
            transport_request_version: Corrected authorizing request version; must be the current REQUESTED version.

        Returns:
            The OPEN draft with draft_id, draft_kind, proposed_status and values to be published;
            pass draft_id to export_shipment_confirmation.
        """
        try:
            if mode not in ("CORRECTION", "VOID", "REPLACEMENT"):
                raise _Refusal(422, "mode", "invalid_mode", "mode must be CORRECTION, VOID or REPLACEMENT.")
            shid = _need_nonempty_str(shipment_id, "shipment_id")
            current = self._current_shipment(shid)
            if current is None:
                raise _Refusal(404, "shipment_id", "unknown_shipment", f"shipment {shid!r} does not exist.")
            now = self._now_dt()
            now_text = self._now_str()
            correction_fields = {
                "crate_ids": crate_ids,
                "courier_name": courier_name,
                "temperature_c": temperature_c,
                "condition_on_arrival": condition_on_arrival,
                "pickup_at": pickup_at,
                "delivered_at": delivered_at,
                "transport_request_id": transport_request_id,
                "transport_request_version": transport_request_version,
            }
            if mode == "VOID":
                supplied = [name for name, value in correction_fields.items() if value is not None]
                if supplied:
                    raise _Refusal(422, supplied[0], "field_not_allowed",
                                   f"mode VOID preserves the last known values and accepts no correction fields; "
                                   f"remove {supplied[0]}.")
                if current.status == "VOID":
                    raise _Refusal(422, "shipment_id", "terminal_shipment",
                                   f"shipment {shid} is already VOID at version {current.version}.")
                self._supersede_drafts("VOID", shid, None, now_text)
                draft = ShipmentDraft(
                    draft_id=self._alloc_id("draft_seq", "DFT", self._taken_draft_ids()),
                    draft_kind="VOID",
                    shipment_id=shid,
                    replaces_id=None,
                    transport_request_id=current.transport_request_id,
                    transport_request_version=current.transport_request_version,
                    proposed_status="VOID",
                    pickup_at=current.pickup_at,
                    delivered_at=current.delivered_at,
                    crate_ids=list(current.crate_ids),
                    courier_name=current.courier_name,
                    temperature_c=current.temperature_c,
                    condition_on_arrival=current.condition_on_arrival,
                    source_custody_event_ids=list(current.source_custody_event_ids),
                    state="OPEN",
                    updated_at=now_text,
                )
                self.config.shipment_drafts[draft.draft_id] = draft
                return self._draft_out(draft)
            if mode == "CORRECTION":
                if current.status == "VOID":
                    raise _Refusal(422, "shipment_id", "terminal_shipment",
                                   f"shipment {shid} is VOID at version {current.version}; a voided ID accepts no "
                                   f"correction, issue a replacement with replaces_id {shid}.")
                for name in ("pickup_at", "delivered_at", "transport_request_id", "transport_request_version"):
                    if correction_fields[name] is not None:
                        raise _Refusal(422, name, "field_requires_replacement",
                                       f"{name} cannot be corrected on the same shipment ID; prepare a VOID, "
                                       f"export it, then prepare a REPLACEMENT with replaces_id {shid}.")
                req = self._request_row(current.transport_request_id, current.transport_request_version)
                if req is None:
                    raise _Refusal(422, "shipment_id", "missing_transport_request",
                                   f"authorizing transport request {current.transport_request_id} v"
                                   f"{current.transport_request_version} is not held.")
                new_crates = list(current.crate_ids)
                changed = False
                if crate_ids is not None:
                    crates = _need_str_list(crate_ids, "crate_ids")
                    if len(set(crates)) != len(crates):
                        raise _Refusal(422, "crate_ids", "duplicate_crate", f"crate_ids must be unique; got {crates!r}.")
                    if len(crates) != req.crate_count:
                        raise _Refusal(422, "crate_ids", "crate_count_mismatch",
                                       f"transport request {req.transport_request_id} v{req.version} requires "
                                       f"{req.crate_count} crates; got {len(crates)}.")
                    for code in crates:
                        if self._ref("crate", code) is None:
                            raise _Refusal(422, "crate_ids", "unknown_crate",
                                           f"crate {code!r} is not in the Crateway crate catalog.")
                    changed = changed or crates != list(current.crate_ids)
                    new_crates = crates
                new_courier = current.courier_name
                if courier_name is not None:
                    cname = _need_nonempty_str(courier_name, "courier_name")
                    courier = self._ref("courier", cname)
                    if courier is None:
                        raise _Refusal(422, "courier_name", "unknown_courier",
                                       f"courier {cname!r} is not on the Crateway roster.")
                    if courier.attributes.active is False:
                        raise _Refusal(422, "courier_name", "inactive_courier", f"courier {cname!r} is not active.")
                    changed = changed or cname != current.courier_name
                    new_courier = cname
                new_temperature = current.temperature_c
                if temperature_c is not None:
                    new_temperature = _need_one_decimal(temperature_c, "temperature_c")
                    changed = changed or new_temperature != current.temperature_c
                new_condition = current.condition_on_arrival
                if condition_on_arrival is not None:
                    condition_text = _need_str(condition_on_arrival, "condition_on_arrival")
                    if condition_text not in ("GOOD", "MINOR_DAMAGE", "MAJOR_DAMAGE"):
                        raise _Refusal(422, "condition_on_arrival", "invalid_condition",
                                       "condition_on_arrival must be GOOD, MINOR_DAMAGE or MAJOR_DAMAGE.")
                    if current.delivered_at is None:
                        raise _Refusal(422, "condition_on_arrival", "invalid_field_combination",
                                       f"shipment {shid} v{current.version} is PICKED_UP and has no arrival "
                                       f"condition to correct.")
                    changed = changed or condition_text != current.condition_on_arrival
                    new_condition = condition_text
                if not changed:
                    raise _Refusal(422, "shipment_id", "unchanged_correction",
                                   f"the correction does not change any value of shipment {shid} v{current.version}.")
                self._supersede_drafts("CORRECTION", shid, None, now_text)
                draft = ShipmentDraft(
                    draft_id=self._alloc_id("draft_seq", "DFT", self._taken_draft_ids()),
                    draft_kind="CORRECTION",
                    shipment_id=shid,
                    replaces_id=None,
                    transport_request_id=current.transport_request_id,
                    transport_request_version=current.transport_request_version,
                    proposed_status=current.status,
                    pickup_at=current.pickup_at,
                    delivered_at=current.delivered_at,
                    crate_ids=new_crates,
                    courier_name=new_courier,
                    temperature_c=new_temperature,
                    condition_on_arrival=new_condition,
                    source_custody_event_ids=list(current.source_custody_event_ids),
                    state="OPEN",
                    updated_at=now_text,
                )
                self.config.shipment_drafts[draft.draft_id] = draft
                return self._draft_out(draft)
            # REPLACEMENT
            if current.status != "VOID":
                raise _Refusal(422, "shipment_id", "predecessor_not_terminal",
                               f"shipment {shid} is {current.status} at version {current.version}; only a VOID "
                               f"shipment can be replaced.")
            if (transport_request_id is None) != (transport_request_version is None):
                raise _Refusal(422, "transport_request_id", "invalid_field_combination",
                               "supply both transport_request_id and transport_request_version when changing the "
                               "authorizing request.")
            if transport_request_id is not None:
                tid = _need_nonempty_str(transport_request_id, "transport_request_id")
                ver = _need_int(transport_request_version, "transport_request_version", minimum=1)
                req = self._require_version(tid, ver)
                self._require_schedulable(req)
            else:
                req = self._request_row(current.transport_request_id, current.transport_request_version)
                if req is None:
                    raise _Refusal(422, "shipment_id", "missing_transport_request",
                                   f"authorizing transport request {current.transport_request_id} v"
                                   f"{current.transport_request_version} is not held.")
            proposed = "DELIVERED" if current.delivered_at is not None else "PICKED_UP"
            new_pickup = current.pickup_at
            if pickup_at is not None:
                text = _need_ts_str(pickup_at, "pickup_at")
                parsed = _parse_ts(text)
                if parsed > now:
                    raise _Refusal(422, "pickup_at", "pickup_in_future",
                                   f"pickup_at must not be later than current_time {self._now_str()}.")
                if _ny_date(parsed) != _parse_date(req.pickup_date):
                    raise _Refusal(422, "pickup_at", "pickup_date_mismatch",
                                   f"pickup_at must fall on {req.pickup_date} in America/New_York for "
                                   f"{req.transport_request_id} v{req.version}.")
                new_pickup = text
            new_delivered = current.delivered_at
            if delivered_at is not None:
                if proposed != "DELIVERED":
                    raise _Refusal(422, "delivered_at", "invalid_field_combination",
                                   f"shipment {shid} recorded no delivery, so a replacement stays PICKED_UP with "
                                   f"delivered_at null; record the delivery before replacing.")
                text = _need_ts_str(delivered_at, "delivered_at")
                parsed = _parse_ts(text)
                if parsed > now:
                    raise _Refusal(422, "delivered_at", "delivery_in_future",
                                   f"delivered_at must not be later than current_time {self._now_str()}.")
                if _ny_date(parsed) != _parse_date(req.delivery_date):
                    raise _Refusal(422, "delivered_at", "delivery_date_mismatch",
                                   f"delivered_at must fall on {req.delivery_date} in America/New_York for "
                                   f"{req.transport_request_id} v{req.version}.")
                new_delivered = text
            if new_delivered is not None and _parse_ts(new_delivered) < _parse_ts(new_pickup):
                raise _Refusal(422, "delivered_at", "delivery_before_pickup",
                               f"delivered_at {new_delivered} must not precede pickup_at {new_pickup}.")
            new_crates = list(current.crate_ids)
            if crate_ids is not None:
                crates = _need_str_list(crate_ids, "crate_ids")
                if len(set(crates)) != len(crates):
                    raise _Refusal(422, "crate_ids", "duplicate_crate", f"crate_ids must be unique; got {crates!r}.")
                if len(crates) != req.crate_count:
                    raise _Refusal(422, "crate_ids", "crate_count_mismatch",
                                   f"transport request {req.transport_request_id} v{req.version} requires "
                                   f"{req.crate_count} crates; got {len(crates)}.")
                for code in crates:
                    if self._ref("crate", code) is None:
                        raise _Refusal(422, "crate_ids", "unknown_crate",
                                       f"crate {code!r} is not in the Crateway crate catalog.")
                new_crates = crates
            new_courier = current.courier_name
            if courier_name is not None:
                cname = _need_nonempty_str(courier_name, "courier_name")
                courier = self._ref("courier", cname)
                if courier is None:
                    raise _Refusal(422, "courier_name", "unknown_courier",
                                   f"courier {cname!r} is not on the Crateway roster.")
                if courier.attributes.active is False:
                    raise _Refusal(422, "courier_name", "inactive_courier", f"courier {cname!r} is not active.")
                new_courier = cname
            new_temperature = current.temperature_c
            if temperature_c is not None:
                new_temperature = _need_one_decimal(temperature_c, "temperature_c")
            new_condition = current.condition_on_arrival if proposed == "DELIVERED" else None
            if condition_on_arrival is not None:
                condition_text = _need_str(condition_on_arrival, "condition_on_arrival")
                if condition_text not in ("GOOD", "MINOR_DAMAGE", "MAJOR_DAMAGE"):
                    raise _Refusal(422, "condition_on_arrival", "invalid_condition",
                                   "condition_on_arrival must be GOOD, MINOR_DAMAGE or MAJOR_DAMAGE.")
                if proposed != "DELIVERED":
                    raise _Refusal(422, "condition_on_arrival", "invalid_field_combination",
                                   f"shipment {shid} recorded no delivery, so a replacement stays PICKED_UP with "
                                   f"condition_on_arrival null.")
                new_condition = condition_text
            self._supersede_drafts("REPLACEMENT", None, shid, now_text)
            draft = ShipmentDraft(
                draft_id=self._alloc_id("draft_seq", "DFT", self._taken_draft_ids()),
                draft_kind="REPLACEMENT",
                shipment_id=None,
                replaces_id=shid,
                transport_request_id=req.transport_request_id,
                transport_request_version=req.version,
                proposed_status=proposed,
                pickup_at=new_pickup,
                delivered_at=new_delivered if proposed == "DELIVERED" else None,
                crate_ids=new_crates,
                courier_name=new_courier,
                temperature_c=new_temperature,
                condition_on_arrival=new_condition,
                source_custody_event_ids=list(current.source_custody_event_ids),
                state="OPEN",
                updated_at=now_text,
            )
            self.config.shipment_drafts[draft.draft_id] = draft
            return self._draft_out(draft)
        except _Refusal as exc:
            return exc.payload

    @tool
    def get_shipment(self, shipment_id: str, version: Optional[int] = None) -> dict:
        """Reads one exported shipment-confirmation version by shipment ID and optional version.

        Args:
            shipment_id: Shipment business ID to read.
            version: Specific version to read; omit to read the current highest version.

        Returns:
            The full wire plus exported_at and is_current; an unknown ID or version returns a 404 envelope.
        """
        try:
            shid = _need_nonempty_str(shipment_id, "shipment_id")
            rows = self._shipment_versions(shid)
            if not rows:
                raise _Refusal(404, "shipment_id", "unknown_shipment", f"shipment {shid!r} does not exist.")
            if version is None:
                return self._ship_out(rows[-1])
            ver = _need_int(version, "version", minimum=1)
            for row in rows:
                if row.version == ver:
                    return self._ship_out(row)
            raise _Refusal(404, "version", "unknown_version",
                           f"shipment {shid!r} version {ver} has not been exported.")
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_shipments(
        self,
        shipment_id: Optional[str] = None,
        transport_request_id: Optional[str] = None,
        status: Optional[Literal["PICKED_UP", "DELIVERED", "VOID"]] = None,
        current_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Lists exported shipment-confirmation versions for currentness, status and request lookup.

        Args:
            shipment_id: Optional shipment business ID filter.
            transport_request_id: Optional authorizing transport-request ID filter.
            status: Optional status filter: PICKED_UP, DELIVERED or VOID.
            current_only: When true, return only the highest version of each shipment ID; default false.
            page: Page number, 1-based; default 1.
            page_size: Page size, 1 to 50; default 20.

        Returns:
            {items, metadata} where each item is a full wire plus exported_at and is_current; metadata
            holds page, page_size, total and total_pages.
        """
        try:
            only_current = _need_bool(current_only, "current_only")
            if status is not None and status not in ("PICKED_UP", "DELIVERED", "VOID"):
                raise _Refusal(422, "status", "invalid_status", "status must be PICKED_UP, DELIVERED or VOID.")
            sid_filter = None if shipment_id is None else _need_nonempty_str(shipment_id, "shipment_id")
            tid_filter = None if transport_request_id is None else _need_nonempty_str(transport_request_id, "transport_request_id")
            rows = sorted(
                self.config.shipments.values(),
                key=lambda r: (r.shipment_id, r.version),
            )
            items = []
            for row in rows:
                if sid_filter is not None and row.shipment_id != sid_filter:
                    continue
                if tid_filter is not None and row.transport_request_id != tid_filter:
                    continue
                if status is not None and row.status != status:
                    continue
                out = self._ship_out(row)
                if only_current and not out["is_current"]:
                    continue
                items.append(out)
            return self._paginate(items, page, page_size)
        except _Refusal as exc:
            return exc.payload


DATABASE_SCHEMA = [
    ReferenceAttributes,
    ReferenceItem,
    ClimateBand,
    TransportRequest,
    PickupSchedule,
    CustodyEvent,
    TemperatureReading,
    ShipmentDraft,
    ShipmentConfirmation,
    CratewayFineArtConfig,
]

TOOL_CLASS = CratewayFineArt
