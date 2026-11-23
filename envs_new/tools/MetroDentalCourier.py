"""Metro Dental Courier — dispatch supervisor custody workspace (TwinCitiesDental).

The dispatcher imports versioned shipment requests from StoneArch Dental Lab, plans
route/driver/vehicle runs, records pickup and delivery custody (or a delivery
exception), and exports versioned delivery confirmations to Riverview Dental.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo ships with supported runtimes
    from zoneinfo import ZoneInfo as _ZoneInfo

    _CHICAGO_TZ = _ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover - deterministic US Central fallback
    _CHICAGO_TZ = None


COURIER_ID = "COURIER-004"
LAB_ID = "LAB-003"

REQUEST_STATUSES = ("READY", "CORRECTED", "CANCELLED")
CONDITIONS = ("SEALED_INTACT", "SEAL_BROKEN", "DAMAGED")
CONFIRMATION_STATUSES = ("DELIVERED", "DELIVERY_EXCEPTION")
CUSTODY_STATUSES = ("IN_CUSTODY", "DELIVERED", "DELIVERY_EXCEPTION")
EXCEPTION_REASONS = (
    "SITE_CLOSED",
    "RECIPIENT_UNAVAILABLE",
    "REFUSED",
    "WRONG_SITE",
    "SEAL_BROKEN",
    "PACKAGE_DAMAGED",
    "OTHER",
)

REQUEST_WIRE_FIELDS = (
    "shipment_request_id",
    "shipment_request_version",
    "supersedes_version",
    "status",
    "case_id",
    "case_version",
    "lab_id",
    "practice_id",
    "site_id",
    "package_count",
    "declared_value_usd",
    "custody_seal",
    "ready_at",
    "delivery_due_date",
)

CONFIRMATION_WIRE_FIELDS = (
    "shipment_id",
    "confirmation_version",
    "supersedes_version",
    "status",
    "shipment_request_id",
    "shipment_request_version",
    "case_id",
    "case_version",
    "courier_id",
    "delivered_at",
    "received_by",
    "package_count",
    "condition",
    "signature_ref",
)

# Fields that may never change inside one shipment's confirmation chain.
CONFIRMATION_FIXED_FIELDS = (
    "shipment_request_id",
    "shipment_request_version",
    "case_id",
    "case_version",
    "courier_id",
    "package_count",
)


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #


class _Refusal(Exception):
    """A refused request; carries the native error envelope payload."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _error_envelope(exc: Exception) -> dict:
    if isinstance(exc, _Refusal):
        return exc.envelope()
    return {
        "success": False,
        "error": {
            "code": "INVALID_ARGUMENT",
            "message": "The supplied values did not satisfy the record contract; nothing was written.",
        },
    }


def _text(value, field: str) -> str:
    if not isinstance(value, str) or value == "":
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _nonblank(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _int_at_least(value, field: str, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an integer of at least {minimum}, got {type(value).__name__}.",
            field,
        )
    if value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer of at least {minimum}, got {value}.", field)
    return value


def _money(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number of US dollars.", field)
    amount = float(value)
    if not math.isfinite(amount):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number of US dollars.", field)
    if amount < 0:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must not be negative.", field)
    return amount


def _choice(value, allowed: Tuple[str, ...], field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be one of {', '.join(allowed)}.", field)
    return value


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str) or value == "":
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC instant such as 2026-08-05T14:00:00Z.",
            field,
        )
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} is not a valid ISO 8601 instant: {value!r}. Accepted format: 2026-08-05T14:00:00Z.",
            field,
        ) from None
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must include a UTC offset, for example a trailing Z: {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _fmt_instant(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    text = moment.strftime("%Y-%m-%dT%H:%M:%S")
    if moment.microsecond:
        text = f"{text}.{moment.microsecond:06d}"
    return text + "Z"


def _calendar_date(value, field: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a calendar date in YYYY-MM-DD format, got {value!r}.",
            field,
        )
    try:
        date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date: {value!r}.", field) from None
    return value


def _safe_instant(value) -> datetime:
    try:
        return _parse_instant(value, "timestamp")
    except _Refusal:
        return datetime.min.replace(tzinfo=timezone.utc)


def _chicago_offset_hours(moment: datetime) -> int:
    """US Central offset (CDT -5 / CST -6) used only if tzdata is unavailable."""
    year = moment.year
    march = date(year, 3, 8)
    while march.weekday() != 6:
        march += timedelta(days=1)
    november = date(year, 11, 1)
    while november.weekday() != 6:
        november += timedelta(days=1)
    dst_start = datetime(march.year, march.month, march.day, 8, 0, tzinfo=timezone.utc)
    dst_end = datetime(november.year, november.month, november.day, 7, 0, tzinfo=timezone.utc)
    return -5 if dst_start <= moment < dst_end else -6


def _chicago_date(moment: datetime) -> date:
    moment = moment.astimezone(timezone.utc)
    if _CHICAGO_TZ is not None:
        return moment.astimezone(_CHICAGO_TZ).date()
    return (moment + timedelta(hours=_chicago_offset_hours(moment))).date()


def _apply(model: BaseModel, **updates):
    """Return a revalidated copy of ``model`` with ``updates`` applied."""
    payload = model.model_dump()
    payload.update(updates)
    return type(model)(**payload)


# --------------------------------------------------------------------------- #
# Database schema
# --------------------------------------------------------------------------- #


class LabOrigin(BaseModel):
    lab_id: str = Field(default=LAB_ID, description="Lab origin identity; the pickup location for every request.")
    display_name: str = Field(default="StoneArch Dental Lab", description="Lab display name shown to dispatch.")
    city: str = Field(default="Minneapolis", description="Pickup city.")
    state: str = Field(default="MN", description="Pickup state.")


class DeliverySite(BaseModel):
    site_id: str = Field(default="SITE-02", description="Shared site identity carried on the shipment request wire.")
    practice_id: str = Field(default="PRAC-014", description="Practice that owns the site.")
    display_name: str = Field(default="Riverview Dental - Edina", description="Site name shown to dispatch.")
    street_address: str = Field(default="7100 York Ave S", description="Street address used by dispatch; local only.")
    city: str = Field(default="Edina", description="Site city.")
    state: str = Field(default="MN", description="Site state.")
    postal_code: str = Field(default="55435", description="Site postal code; local only.")
    receiving_hours: str = Field(
        default="Mon-Fri 08:00-17:00 America/Chicago",
        description="Local receiving window read by dispatch.",
    )
    access_notes: str = Field(
        default="Suite 210; use rear courier entrance.",
        description="Local delivery access instruction read by dispatch.",
    )
    active: bool = Field(default=True, description="False blocks new dispatch assignments to this site.")


class Driver(BaseModel):
    driver_id: str = Field(default="DRV-118", description="Local driver identity, for example DRV-118.")
    display_name: str = Field(default="Avery Chen", description="Driver name shown to dispatch.")
    duty_status: Literal["ON_DUTY", "OFF_DUTY"] = Field(
        default="ON_DUTY",
        description="ON_DUTY or OFF_DUTY; assignment requires ON_DUTY.",
    )
    vehicle_class: str = Field(default="Van or sedan", description="Driver qualification or usual vehicle class.")
    contact: str = Field(default="dispatch radio 118", description="Dispatch contact detail.")


class Vehicle(BaseModel):
    vehicle_id: str = Field(default="VEH-07", description="Local vehicle identity, for example VEH-07.")
    label: str = Field(default="Courier Van 07", description="Dispatch label for the vehicle.")
    vehicle_type: str = Field(default="compact van", description="Vehicle class or body type used by dispatch.")
    plate: str = Field(default="MN-DMC-07", description="Representative plate or fleet identifier.")
    active: bool = Field(default=True, description="False blocks new dispatch assignments.")


class Route(BaseModel):
    route_id: str = Field(default="RTE-MPLS-EDINA-AM", description="Local route identity.")
    label: str = Field(default="Minneapolis to Edina morning loop", description="Human route name shown to dispatch.")
    service_area: str = Field(default="Minneapolis-Saint Paul", description="Geographic service area label.")


class ReceivedShipmentRequest(BaseModel):
    shipment_request_id: str = Field(
        default="",
        description="Lab-owned shipment request identity preserved verbatim from the wire.",
    )
    shipment_request_version: int = Field(
        default=1,
        ge=1,
        description="Version counter starting at 1; the highest integer version for the identity is current.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Prior shipment_request_version named by this version; null on version 1.",
    )
    status: Literal["READY", "CORRECTED", "CANCELLED"] = Field(
        default="READY",
        description="READY, CORRECTED, or CANCELLED; READY and CORRECTED authorize pickup.",
    )
    case_id: str = Field(default="", description="Practice case identity copied from the wire; never edited here.")
    case_version: int = Field(default=1, ge=1, description="Practice case version copied from the wire.")
    lab_id: str = Field(default="", description="Lab origin identity copied from the wire.")
    practice_id: str = Field(default="", description="Practice identity copied from the wire.")
    site_id: str = Field(default="", description="Delivery site identity resolved through DeliverySite.")
    package_count: int = Field(default=1, ge=1, description="Lab-declared package count, at least 1.")
    declared_value_usd: float = Field(
        default=0.0,
        ge=0.0,
        description="Declared value in USD stored as received; the courier performs no arithmetic on it.",
    )
    custody_seal: str = Field(default="", description="Lab seal identity that must match the seal observed at pickup.")
    ready_at: str = Field(default="", description="ISO 8601 UTC instant when the lab releases custody.")
    delivery_due_date: str = Field(
        default="",
        description="America/Chicago calendar due date (YYYY-MM-DD) used only for derived lateness.",
    )
    received_at: str = Field(
        default="",
        description="Courier-local ISO 8601 UTC receipt instant taken from current_time; never retransmitted.",
    )


class DispatchAssignment(BaseModel):
    assignment_id: str = Field(default="", description="Local assignment identity, format ASN-2026-NNNN.")
    shipment_request_id: str = Field(default="", description="Shipment request being planned.")
    shipment_request_version: int = Field(
        default=1,
        ge=1,
        description="Request version the plan was validated against; pickup requires it to remain current.",
    )
    route_id: str = Field(default="", description="Selected route identity.")
    driver_id: str = Field(default="", description="Selected driver identity; must be ON_DUTY and non-conflicting.")
    vehicle_id: str = Field(default="", description="Selected vehicle identity; must be active and non-conflicting.")
    planned_pickup_start: str = Field(default="", description="ISO 8601 UTC planned window start, start-inclusive.")
    planned_pickup_end: str = Field(default="", description="ISO 8601 UTC planned window end, end-exclusive.")
    status: Literal["PLANNED", "CANCELLED", "REASSIGNED", "COMPLETED"] = Field(
        default="PLANNED",
        description="PLANNED, CANCELLED, REASSIGNED, or COMPLETED; only PLANNED can be used for pickup.",
    )


class Shipment(BaseModel):
    shipment_id: str = Field(default="", description="Courier custody identity, format MDC-2026-NNNN; immutable.")
    shipment_request_id: str = Field(default="", description="Accepted request identity pinned at pickup.")
    shipment_request_version: int = Field(default=1, ge=1, description="Accepted request version pinned at pickup.")
    case_id: str = Field(default="", description="Case identity copied from the accepted request version.")
    case_version: int = Field(default=1, ge=1, description="Case version copied from the accepted request version.")
    lab_id: str = Field(default="", description="Pickup lab identity copied from the accepted request version.")
    site_id: str = Field(default="", description="Delivery site identity copied from the accepted request version.")
    delivery_due_date: str = Field(default="", description="America/Chicago due date used for derived lateness.")
    pickup_package_count: int = Field(default=1, ge=1, description="Observed package count at pickup, at least 1.")
    custody_seal: str = Field(default="", description="Observed seal at pickup.")
    picked_up_at: str = Field(default="", description="ISO 8601 UTC pickup instant.")
    handed_over_by: str = Field(default="", description="Lab-side person who handed over custody.")
    route_id: str = Field(default="", description="Route from the completed assignment.")
    driver_id: str = Field(default="", description="Driver from the completed assignment.")
    vehicle_id: str = Field(default="", description="Vehicle from the completed assignment.")
    custody_status: Literal["IN_CUSTODY", "DELIVERED", "DELIVERY_EXCEPTION"] = Field(
        default="IN_CUSTODY",
        description="IN_CUSTODY, DELIVERED, or DELIVERY_EXCEPTION.",
    )
    delivery_package_count: Optional[int] = Field(
        default=None,
        description="Observed package count at successful delivery; null until delivered.",
    )
    delivered_at: Optional[str] = Field(default=None, description="ISO 8601 UTC delivery instant; null unless delivered.")
    received_by: Optional[str] = Field(default=None, description="Site-side receiver name; null unless delivered.")
    condition: Optional[Literal["SEALED_INTACT", "SEAL_BROKEN", "DAMAGED"]] = Field(
        default=None,
        description="Observed delivery condition SEALED_INTACT, SEAL_BROKEN, or DAMAGED; null unless delivered.",
    )
    signature_ref: Optional[str] = Field(default=None, description="Signature reference; null unless delivered.")
    last_confirmation_version: Optional[int] = Field(
        default=None,
        description="Highest exported confirmation_version for this shipment, or null before first export.",
    )


class DeliveryException(BaseModel):
    exception_id: str = Field(default="", description="Local exception identity, format EXC-2026-NNNN.")
    shipment_id: str = Field(default="", description="Shipment whose custody handoff failed.")
    attempted_at: str = Field(default="", description="ISO 8601 UTC attempt instant.")
    reason_code: Literal[
        "SITE_CLOSED",
        "RECIPIENT_UNAVAILABLE",
        "REFUSED",
        "WRONG_SITE",
        "SEAL_BROKEN",
        "PACKAGE_DAMAGED",
        "OTHER",
    ] = Field(
        default="OTHER",
        description="SITE_CLOSED, RECIPIENT_UNAVAILABLE, REFUSED, WRONG_SITE, SEAL_BROKEN, PACKAGE_DAMAGED, or OTHER; local only.",
    )
    condition: Literal["SEALED_INTACT", "SEAL_BROKEN", "DAMAGED"] = Field(
        default="SEALED_INTACT",
        description="Observed package condition carried on the exception confirmation.",
    )
    observed_package_count: int = Field(default=1, ge=1, description="Observed package count at the failed attempt.")
    notes: str = Field(default="", description="Local free-text dispatch note; never put on the wire.")


class DeliveryConfirmation(BaseModel):
    shipment_id: str = Field(default="", description="Courier custody identity; fixed under confirmation corrections.")
    confirmation_version: int = Field(default=1, ge=1, description="Starts at 1 and increases per changed confirmation.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Prior confirmation_version named by this version; null on version 1.",
    )
    status: Literal["DELIVERED", "DELIVERY_EXCEPTION"] = Field(
        default="DELIVERED",
        description="DELIVERED or DELIVERY_EXCEPTION.",
    )
    shipment_request_id: str = Field(default="", description="Accepted shipment request identity copied from the shipment.")
    shipment_request_version: int = Field(default=1, ge=1, description="Accepted shipment request version.")
    case_id: str = Field(default="", description="Case identity copied from the accepted shipment request.")
    case_version: int = Field(default=1, ge=1, description="Case version copied from the accepted shipment request.")
    courier_id: str = Field(default=COURIER_ID, description="Always COURIER-004 for this environment.")
    delivered_at: Optional[str] = Field(default=None, description="ISO 8601 UTC delivery instant; null for an exception.")
    received_by: Optional[str] = Field(default=None, description="Site receiver for DELIVERED; null for an exception.")
    package_count: int = Field(default=1, ge=1, description="Observed delivery or exception package count.")
    condition: Literal["SEALED_INTACT", "SEAL_BROKEN", "DAMAGED"] = Field(
        default="SEALED_INTACT",
        description="SEALED_INTACT, SEAL_BROKEN, or DAMAGED.",
    )
    signature_ref: Optional[str] = Field(default=None, description="Signature reference for DELIVERED; null for an exception.")


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Authoritative ISO 8601 clock; tools read now from here and never advance it.",
    )
    lab_origin: LabOrigin = Field(default_factory=LabOrigin, description="Pickup lab reference data.")
    delivery_sites: Dict[str, DeliverySite] = Field(
        default_factory=lambda: {"SITE-02": DeliverySite()},
        description="Delivery site reference data keyed by site_id.",
    )
    drivers: Dict[str, Driver] = Field(
        default_factory=lambda: {
            "DRV-118": Driver(
                driver_id="DRV-118",
                display_name="Avery Chen",
                duty_status="ON_DUTY",
                vehicle_class="Van or sedan",
                contact="dispatch radio 118",
            ),
            "DRV-121": Driver(
                driver_id="DRV-121",
                display_name="Jordan Patel",
                duty_status="OFF_DUTY",
                vehicle_class="Sedan",
                contact="dispatch radio 121",
            ),
        },
        description="Driver reference data keyed by driver_id.",
    )
    vehicles: Dict[str, Vehicle] = Field(
        default_factory=lambda: {
            "VEH-07": Vehicle(
                vehicle_id="VEH-07",
                label="Courier Van 07",
                vehicle_type="compact van",
                plate="MN-DMC-07",
                active=True,
            ),
            "VEH-12": Vehicle(
                vehicle_id="VEH-12",
                label="Courier Sedan 12",
                vehicle_type="sedan",
                plate="MN-DMC-12",
                active=True,
            ),
        },
        description="Vehicle reference data keyed by vehicle_id.",
    )
    routes: Dict[str, Route] = Field(
        default_factory=lambda: {
            "RTE-MPLS-EDINA-AM": Route(
                route_id="RTE-MPLS-EDINA-AM",
                label="Minneapolis to Edina morning loop",
                service_area="Minneapolis-Saint Paul",
            ),
            "RTE-MPLS-EDINA-PM": Route(
                route_id="RTE-MPLS-EDINA-PM",
                label="Minneapolis to Edina afternoon loop",
                service_area="Minneapolis-Saint Paul",
            ),
        },
        description="Route reference data keyed by route_id.",
    )
    shipment_requests: Dict[str, ReceivedShipmentRequest] = Field(
        default_factory=dict,
        description="Received shipment request versions keyed by '<shipment_request_id>@<version>'.",
    )
    assignments: Dict[str, DispatchAssignment] = Field(
        default_factory=dict,
        description="Dispatch assignments keyed by assignment_id.",
    )
    shipments: Dict[str, Shipment] = Field(
        default_factory=dict,
        description="Courier custody units keyed by shipment_id.",
    )
    exceptions: Dict[str, DeliveryException] = Field(
        default_factory=dict,
        description="Local delivery exception records keyed by exception_id.",
    )
    confirmations: Dict[str, DeliveryConfirmation] = Field(
        default_factory=dict,
        description="Exported confirmation versions keyed by '<shipment_id>@<confirmation_version>'.",
    )
    assignment_seq: int = Field(default=0, ge=0, description="Last issued ASN-2026-NNNN sequence number.")
    shipment_seq: int = Field(default=0, ge=0, description="Last issued MDC-2026-NNNN sequence number.")
    exception_seq: int = Field(default=0, ge=0, description="Last issued EXC-2026-NNNN sequence number.")


DATABASE_SCHEMA = [
    LabOrigin,
    DeliverySite,
    Driver,
    Vehicle,
    Route,
    ReceivedShipmentRequest,
    DispatchAssignment,
    Shipment,
    DeliveryException,
    DeliveryConfirmation,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/lab_origin",
        "/delivery_sites",
        "/drivers",
        "/vehicles",
        "/routes",
        "/shipment_requests",
    ],
    "advance": ["/shipment_requests"],
    "protected": [
        "/shipments",
        "/assignments",
        "/exceptions",
        "/confirmations",
        "/shipment_requests/*/shipment_request_id",
        "/shipment_requests/*/shipment_request_version",
        "/shipment_requests/*/received_at",
    ],
    "collections": {
        "/shipments": {"key": "shipment_id", "counter": "/shipment_seq", "counter_prefix": "MDC-2026-"},
        "/assignments": {"key": "assignment_id", "counter": "/assignment_seq", "counter_prefix": "ASN-2026-"},
        "/exceptions": {"key": "exception_id", "counter": "/exception_seq", "counter_prefix": "EXC-2026-"},
    },
}


def _authoring_instant(value, where: str) -> None:
    try:
        _parse_instant(value, where)
    except _Refusal as exc:
        raise ValueError(
            f"{where}: {exc.message} Accepted value: an ISO 8601 UTC instant such as 2026-08-05T14:00:00Z."
        ) from None


def _authoring_date(value, where: str) -> None:
    try:
        _calendar_date(value, where)
    except _Refusal as exc:
        raise ValueError(f"{where}: {exc.message} Accepted value: a real calendar date in YYYY-MM-DD form.") from None


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks courier custody links or received wires."""
    before = before or {}
    after = after or {}
    before_requests = before.get("shipment_requests") or {}
    after_requests = after.get("shipment_requests") or {}
    shipments = after.get("shipments") or {}
    exceptions = after.get("exceptions") or {}
    confirmations = after.get("confirmations") or {}
    assignments = after.get("assignments") or {}
    drivers = after.get("drivers") or {}
    vehicles = after.get("vehicles") or {}
    routes = after.get("routes") or {}
    sites = after.get("delivery_sites") or {}

    for site_key, site in sites.items():
        if site_key != site.get("site_id"):
            raise ValueError(
                f"delivery_sites[{site_key}].site_id: the row key must equal site_id; accepted value '{site_key}'."
            )

    for key, row in before_requests.items():
        if key not in after_requests:
            raise ValueError(
                f"shipment_requests[{key}]: a received shipment request version cannot be removed; "
                "keep the stored wire values unchanged."
            )
        if after_requests[key] != row:
            raise ValueError(
                f"shipment_requests[{key}]: received wire values are immutable; author a new "
                "shipment_request_version instead of editing this row."
            )

    known_request_ids = set()
    for key, row in after_requests.items():
        rid = row.get("shipment_request_id", "")
        ver = row.get("shipment_request_version", 0)
        if key != f"{rid}@{ver}":
            raise ValueError(
                f"shipment_requests[{key}]: key must equal '<shipment_request_id>@<shipment_request_version>', "
                f"i.e. '{rid}@{ver}'."
            )
        known_request_ids.add(rid)
        if not isinstance(ver, int) or isinstance(ver, bool) or ver < 1:
            raise ValueError(f"shipment_requests[{key}].shipment_request_version: must be an integer >= 1, got {ver!r}.")
        supersedes = row.get("supersedes_version")
        if ver == 1:
            if supersedes is not None:
                raise ValueError(f"shipment_requests[{key}].supersedes_version: version 1 must carry null, got {supersedes!r}.")
        elif not isinstance(supersedes, int) or supersedes < 1 or supersedes >= ver:
            raise ValueError(
                f"shipment_requests[{key}].supersedes_version: version {ver} must name an earlier version "
                f"between 1 and {ver - 1}, got {supersedes!r}."
            )
        package_count = row.get("package_count")
        if not isinstance(package_count, int) or isinstance(package_count, bool) or package_count < 1:
            raise ValueError(f"shipment_requests[{key}].package_count: must be an integer >= 1, got {package_count!r}.")
        if row.get("status") not in REQUEST_STATUSES:
            raise ValueError(f"shipment_requests[{key}].status: must be one of {', '.join(REQUEST_STATUSES)}.")
        _authoring_instant(row.get("ready_at"), f"shipment_requests[{key}].ready_at")
        _authoring_instant(row.get("received_at"), f"shipment_requests[{key}].received_at")
        _authoring_date(row.get("delivery_due_date"), f"shipment_requests[{key}].delivery_due_date")

    for assignment_key, assignment in assignments.items():
        if assignment_key != assignment.get("assignment_id"):
            raise ValueError(
                f"assignments[{assignment_key}].assignment_id: the row key must equal assignment_id; "
                f"accepted value '{assignment_key}'."
            )
        request_id = assignment.get("shipment_request_id")
        if request_id not in known_request_ids:
            raise ValueError(
                f"assignments[{assignment_key}].shipment_request_id: no received shipment request has this "
                f"identity; accepted values are {sorted(known_request_ids) or 'none yet'}."
            )
        for field, table, label in (
            ("driver_id", drivers, "driver"),
            ("vehicle_id", vehicles, "vehicle"),
            ("route_id", routes, "route"),
        ):
            if assignment.get(field) not in table:
                raise ValueError(
                    f"assignments[{assignment_key}].{field}: unknown {label}; accepted values are "
                    f"{sorted(table) or 'none yet'}."
                )

    for shipment_key, shipment in shipments.items():
        if shipment_key != shipment.get("shipment_id"):
            raise ValueError(
                f"shipments[{shipment_key}].shipment_id: the row key must equal shipment_id; "
                f"accepted value '{shipment_key}'."
            )
        request_key = f"{shipment.get('shipment_request_id')}@{shipment.get('shipment_request_version')}"
        accepted = after_requests.get(request_key)
        if accepted is None:
            raise ValueError(
                f"shipments[{shipment_key}].shipment_request_version: no accepted shipment request version "
                f"{request_key}; accepted values are {sorted(after_requests) or 'none yet'}."
            )
        for field in ("case_id", "case_version", "lab_id", "site_id", "delivery_due_date"):
            if shipment.get(field) != accepted.get(field):
                raise ValueError(
                    f"shipments[{shipment_key}].{field}: must copy '{accepted.get(field)}' from accepted "
                    f"shipment request {request_key}, got {shipment.get(field)!r}."
                )
        if shipment.get("custody_status") not in CUSTODY_STATUSES:
            raise ValueError(
                f"shipments[{shipment_key}].custody_status: must be one of {', '.join(CUSTODY_STATUSES)}."
            )

    for exception_key, exception in exceptions.items():
        if exception_key != exception.get("exception_id"):
            raise ValueError(
                f"exceptions[{exception_key}].exception_id: the row key must equal exception_id; "
                f"accepted value '{exception_key}'."
            )
        if exception.get("shipment_id") not in shipments:
            raise ValueError(
                f"exceptions[{exception_key}].shipment_id: unknown shipment; accepted values are "
                f"{sorted(shipments) or 'none yet'}."
            )
        if exception.get("reason_code") not in EXCEPTION_REASONS:
            raise ValueError(
                f"exceptions[{exception_key}].reason_code: must be one of {', '.join(EXCEPTION_REASONS)}."
            )

    for confirmation_key, confirmation in confirmations.items():
        expected_key = f"{confirmation.get('shipment_id')}@{confirmation.get('confirmation_version')}"
        if confirmation_key != expected_key:
            raise ValueError(
                f"confirmations[{confirmation_key}]: key must equal '<shipment_id>@<confirmation_version>', "
                f"i.e. '{expected_key}'."
            )
        shipment = shipments.get(confirmation.get("shipment_id"))
        if shipment is None:
            raise ValueError(
                f"confirmations[{confirmation_key}].shipment_id: unknown shipment; accepted values are "
                f"{sorted(shipments) or 'none yet'}."
            )
        for field in ("shipment_request_id", "shipment_request_version", "case_id", "case_version"):
            if confirmation.get(field) != shipment.get(field):
                raise ValueError(
                    f"confirmations[{confirmation_key}].{field}: must copy '{shipment.get(field)}' from "
                    f"shipment {shipment.get('shipment_id')}, got {confirmation.get(field)!r}."
                )
        if confirmation.get("courier_id") != COURIER_ID:
            raise ValueError(
                f"confirmations[{confirmation_key}].courier_id: must be '{COURIER_ID}', "
                f"got {confirmation.get('courier_id')!r}."
            )
        if confirmation.get("status") not in CONFIRMATION_STATUSES:
            raise ValueError(
                f"confirmations[{confirmation_key}].status: must be one of {', '.join(CONFIRMATION_STATUSES)}."
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class MetroDentalCourier:
    """Metro Dental Courier (COURIER-004) dispatch custody workspace."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------- #

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _request_rows(self, shipment_request_id: str) -> List[ReceivedShipmentRequest]:
        return [
            row
            for row in self.config.shipment_requests.values()
            if row.shipment_request_id == shipment_request_id
        ]

    def _current_request(self, shipment_request_id: str) -> Optional[ReceivedShipmentRequest]:
        rows = self._request_rows(shipment_request_id)
        if not rows:
            return None
        return max(rows, key=lambda row: row.shipment_request_version)

    def _is_current_request(self, shipment_request_id: str, version: int) -> bool:
        current = self._current_request(shipment_request_id)
        return current is not None and current.shipment_request_version == version

    def _assignment_is_stale(self, assignment: DispatchAssignment) -> bool:
        if assignment.status != "PLANNED":
            return False
        current = self._current_request(assignment.shipment_request_id)
        if current is None:
            return True
        if current.shipment_request_version != assignment.shipment_request_version:
            return True
        return current.status == "CANCELLED"

    def _exception_rows(self, shipment_id: str) -> List[DeliveryException]:
        return [row for row in self.config.exceptions.values() if row.shipment_id == shipment_id]

    def _latest_exception(self, shipment_id: str) -> Optional[DeliveryException]:
        rows = self._exception_rows(shipment_id)
        if not rows:
            return None
        return sorted(rows, key=lambda row: (_safe_instant(row.attempted_at), row.exception_id))[-1]

    def _confirmation_rows(self, shipment_id: str) -> List[DeliveryConfirmation]:
        rows = [row for row in self.config.confirmations.values() if row.shipment_id == shipment_id]
        return sorted(rows, key=lambda row: row.confirmation_version)

    def _latest_confirmation(self, shipment_id: str) -> Optional[DeliveryConfirmation]:
        rows = self._confirmation_rows(shipment_id)
        return rows[-1] if rows else None

    def _alloc(self, seq_field: str, prefix: str, taken) -> Tuple[int, str]:
        sequence = int(getattr(self.config, seq_field))
        taken_ids = set(taken)
        while True:
            sequence += 1
            candidate = f"{prefix}{sequence:04d}"
            if candidate not in taken_ids:
                return sequence, candidate

    def _shipment_id_taken(self) -> List[str]:
        taken = list(self.config.shipments.keys())
        taken.extend(row.shipment_id for row in self.config.confirmations.values())
        return taken

    def _projection(self, shipment: Shipment) -> Optional[dict]:
        """Current exportable confirmation evidence, or None when none exists."""
        base = {
            "shipment_request_id": shipment.shipment_request_id,
            "shipment_request_version": shipment.shipment_request_version,
            "case_id": shipment.case_id,
            "case_version": shipment.case_version,
            "courier_id": COURIER_ID,
        }
        if shipment.custody_status == "DELIVERED":
            if not (
                shipment.delivered_at
                and shipment.received_by
                and shipment.signature_ref
                and shipment.condition
                and shipment.delivery_package_count
            ):
                return None
            projection = dict(base)
            projection.update(
                {
                    "status": "DELIVERED",
                    "delivered_at": shipment.delivered_at,
                    "received_by": shipment.received_by,
                    "package_count": shipment.delivery_package_count,
                    "condition": shipment.condition,
                    "signature_ref": shipment.signature_ref,
                }
            )
            return projection
        if shipment.custody_status == "DELIVERY_EXCEPTION":
            latest = self._latest_exception(shipment.shipment_id)
            if latest is None:
                return None
            projection = dict(base)
            projection.update(
                {
                    "status": "DELIVERY_EXCEPTION",
                    "delivered_at": None,
                    "received_by": None,
                    "package_count": latest.observed_package_count,
                    "condition": latest.condition,
                    "signature_ref": None,
                }
            )
            return projection
        return None

    def _confirmation_evidence(self, confirmation: DeliveryConfirmation) -> dict:
        data = confirmation.model_dump()
        evidence = {"shipment_id": data["shipment_id"]}
        for field in CONFIRMATION_WIRE_FIELDS:
            if field in ("shipment_id", "confirmation_version", "supersedes_version"):
                continue
            evidence[field] = data[field]
        return evidence

    def _request_view(self, row: ReceivedShipmentRequest) -> dict:
        data = row.model_dump()
        view = {field: data[field] for field in REQUEST_WIRE_FIELDS}
        view["received_at"] = data["received_at"]
        view["is_current"] = self._is_current_request(row.shipment_request_id, row.shipment_request_version)
        return view

    @staticmethod
    def _assignment_view(row: DispatchAssignment) -> dict:
        return {
            "assignment_id": row.assignment_id,
            "shipment_request_id": row.shipment_request_id,
            "shipment_request_version": row.shipment_request_version,
            "route_id": row.route_id,
            "driver_id": row.driver_id,
            "vehicle_id": row.vehicle_id,
            "planned_pickup_start": row.planned_pickup_start,
            "planned_pickup_end": row.planned_pickup_end,
            "status": row.status,
        }

    @staticmethod
    def _exception_view(row: DeliveryException) -> dict:
        return {
            "exception_id": row.exception_id,
            "shipment_id": row.shipment_id,
            "attempted_at": row.attempted_at,
            "reason_code": row.reason_code,
            "condition": row.condition,
            "observed_package_count": row.observed_package_count,
            "notes": row.notes,
        }

    @staticmethod
    def _nested_exception_view(row: DeliveryException) -> dict:
        return {
            "exception_id": row.exception_id,
            "attempted_at": row.attempted_at,
            "reason_code": row.reason_code,
            "condition": row.condition,
            "observed_package_count": row.observed_package_count,
            "notes": row.notes,
        }

    def _shipment_view(self, shipment: Shipment) -> dict:
        view = shipment.model_dump()
        exceptions = sorted(
            self._exception_rows(shipment.shipment_id),
            key=lambda row: (_safe_instant(row.attempted_at), row.exception_id),
        )
        view["exceptions"] = [self._nested_exception_view(row) for row in exceptions]
        return view

    @staticmethod
    def _confirmation_view(row: DeliveryConfirmation) -> dict:
        return {field: getattr(row, field) for field in CONFIRMATION_WIRE_FIELDS}

    # -- tools -------------------------------------------------------------- #

    @tool
    def import_shipment_request(
        self,
        shipment_request_id: str,
        shipment_request_version: int,
        supersedes_version: Optional[int],
        status: Literal["READY", "CORRECTED", "CANCELLED"],
        case_id: str,
        case_version: int,
        lab_id: str,
        practice_id: str,
        site_id: str,
        package_count: int,
        declared_value_usd: float,
        custody_seal: str,
        ready_at: str,
        delivery_due_date: str,
    ) -> dict:
        """Receive one complete versioned shipment request from StoneArch Dental Lab.

        Stores every wire version verbatim; the highest integer version of an identity is
        current. Re-importing the same version with identical values is refused, the same
        version with different values is a conflict, and a lower later-arriving version is
        stored but is not current. No peer field is ever edited, merged, or repaired.

        Args:
            shipment_request_id: Lab-owned request identity, for example SHPREQ-2026-0084.
            shipment_request_version: Version counter starting at 1.
            supersedes_version: Prior version named by this version; null on version 1.
            status: READY, CORRECTED, or CANCELLED.
            case_id: Practice case identity copied verbatim from the wire.
            case_version: Practice case version copied verbatim from the wire.
            lab_id: Lab origin identity, LAB-003 for this network.
            practice_id: Practice identity, PRAC-014 for SITE-02.
            site_id: Delivery site identity resolved through delivery site reference data.
            package_count: Lab-declared package count, at least 1.
            declared_value_usd: Declared value in USD, stored as received without rounding.
            custody_seal: Lab seal identity that must be observed at pickup.
            ready_at: ISO 8601 UTC instant when the lab releases custody.
            delivery_due_date: America/Chicago calendar due date in YYYY-MM-DD form.

        Returns:
            The stored shipment_request wire object plus received_at and is_current, or an
            error envelope naming the refusal code and field.
        """
        try:
            rid = _text(shipment_request_id, "shipment_request_id")
            version = _int_at_least(shipment_request_version, "shipment_request_version", 1)
            supersedes: Optional[int]
            if supersedes_version is None:
                supersedes = None
                if version != 1:
                    raise _Refusal(
                        "INVALID_SUPERSEDES_VERSION",
                        f"Version {version} must name the version it supersedes; only version 1 carries null. "
                        f"Accepted value: an integer between 1 and {version - 1}.",
                        "supersedes_version",
                    )
            else:
                supersedes = _int_at_least(supersedes_version, "supersedes_version", 1)
                if supersedes >= version:
                    raise _Refusal(
                        "INVALID_SUPERSEDES_VERSION",
                        f"supersedes_version {supersedes} must be earlier than shipment_request_version {version}.",
                        "supersedes_version",
                    )
            state = _choice(status, REQUEST_STATUSES, "status")
            case = _text(case_id, "case_id")
            case_ver = _int_at_least(case_version, "case_version", 1)
            lab = _text(lab_id, "lab_id")
            practice = _text(practice_id, "practice_id")
            site = _text(site_id, "site_id")
            packages = _int_at_least(package_count, "package_count", 1)
            value_usd = _money(declared_value_usd, "declared_value_usd")
            seal = _text(custody_seal, "custody_seal")
            ready = _fmt_instant(_parse_instant(ready_at, "ready_at"))
            due_date = _calendar_date(delivery_due_date, "delivery_due_date")

            wire = {
                "shipment_request_id": rid,
                "shipment_request_version": version,
                "supersedes_version": supersedes,
                "status": state,
                "case_id": case,
                "case_version": case_ver,
                "lab_id": lab,
                "practice_id": practice,
                "site_id": site,
                "package_count": packages,
                "declared_value_usd": value_usd,
                "custody_seal": seal,
                "ready_at": ready,
                "delivery_due_date": due_date,
            }

            key = f"{rid}@{version}"
            existing = self.config.shipment_requests.get(key)
            if existing is not None:
                stored = {field: getattr(existing, field) for field in REQUEST_WIRE_FIELDS}
                if stored == wire:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"{key} and all of its wire values have already been imported.",
                        "shipment_request_id",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"{key} was already imported with different wire values; a version number cannot carry "
                    "two payloads. Accepted action: import the lab's next integer version.",
                    "shipment_request_version",
                )

            record = ReceivedShipmentRequest(
                **wire,
                received_at=_fmt_instant(self._now()),
            )
            new_requests = dict(self.config.shipment_requests)
            new_requests[key] = record
            self.config.shipment_requests = new_requests
            is_current = self._is_current_request(rid, version)
            return {
                "shipment_request": {field: getattr(record, field) for field in REQUEST_WIRE_FIELDS},
                "received_at": record.received_at,
                "is_current": is_current,
            }
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def list_shipment_requests(
        self,
        shipment_request_id: Optional[str] = None,
        case_id: Optional[str] = None,
        site_id: Optional[str] = None,
        status: Optional[Literal["READY", "CORRECTED", "CANCELLED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported shipment request versions for dispatch discovery.

        Returns every stored wire value with received_at and is_current, sorted by
        shipment_request_id then descending version. Filters are exact-match.

        Args:
            shipment_request_id: Exact request identity filter.
            case_id: Exact practice case identity filter.
            site_id: Exact delivery site identity filter.
            status: READY, CORRECTED, or CANCELLED exact status filter.
            current_only: True returns only the highest version per request identity.

        Returns:
            A records array of shipment request versions with is_current, or an error
            envelope when a filter value is not a valid status or flag.
        """
        try:
            if not isinstance(current_only, bool):
                raise _Refusal("INVALID_ARGUMENT", "current_only must be true or false.", "current_only")
            wanted_status = None if status is None else _choice(status, REQUEST_STATUSES, "status")
            rows = [
                row
                for row in self.config.shipment_requests.values()
                if (shipment_request_id is None or row.shipment_request_id == shipment_request_id)
                and (case_id is None or row.case_id == case_id)
                and (site_id is None or row.site_id == site_id)
                and (wanted_status is None or row.status == wanted_status)
            ]
            records = []
            for row in sorted(rows, key=lambda r: (r.shipment_request_id, -r.shipment_request_version)):
                view = self._request_view(row)
                if current_only and not view["is_current"]:
                    continue
                records.append(view)
            return {"records": records}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def list_dispatch_resources(self) -> dict:
        """List reference data and assignment history used to plan courier runs.

        Returns the lab origin, delivery sites, drivers, vehicles, routes, and every
        assignment with its derived is_stale flag. is_stale is true only for a PLANNED
        assignment whose request is missing, is no longer current, or is CANCELLED.

        Returns:
            An object with lab_origin, delivery_sites, drivers, vehicles, routes, and
            assignments arrays; use the ids to plan, cancel, or record pickup.
        """
        try:
            assignments = []
            for row in sorted(self.config.assignments.values(), key=lambda a: a.assignment_id):
                view = self._assignment_view(row)
                view["is_stale"] = self._assignment_is_stale(row)
                assignments.append(view)
            return {
                "lab_origin": self.config.lab_origin.model_dump(),
                "delivery_sites": [
                    self.config.delivery_sites[key].model_dump()
                    for key in sorted(self.config.delivery_sites)
                ],
                "drivers": [self.config.drivers[key].model_dump() for key in sorted(self.config.drivers)],
                "vehicles": [self.config.vehicles[key].model_dump() for key in sorted(self.config.vehicles)],
                "routes": [self.config.routes[key].model_dump() for key in sorted(self.config.routes)],
                "assignments": assignments,
            }
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def set_driver_duty_status(
        self,
        driver_id: str,
        duty_status: Literal["ON_DUTY", "OFF_DUTY"],
    ) -> dict:
        """Set a courier driver's duty status for assignment eligibility.

        Setting the same status is a successful no-op. Switching to OFF_DUTY is refused
        while the driver still holds a PLANNED assignment; cancel or reassign that plan
        first. ON_DUTY always succeeds.

        Args:
            driver_id: Driver identity discovered through list_dispatch_resources.
            duty_status: ON_DUTY or OFF_DUTY.

        Returns:
            The driver object with driver_id, display_name, duty_status, vehicle_class,
            and contact.
        """
        try:
            driver_key = _text(driver_id, "driver_id")
            wanted = _choice(duty_status, ("ON_DUTY", "OFF_DUTY"), "duty_status")
            driver = self.config.drivers.get(driver_key)
            if driver is None:
                raise _Refusal(
                    "UNKNOWN_DRIVER",
                    f"No driver '{driver_key}' exists. Accepted values are {sorted(self.config.drivers)}.",
                    "driver_id",
                )
            if driver.duty_status == wanted:
                return {"driver": driver.model_dump()}
            if wanted == "OFF_DUTY":
                planned = sorted(
                    row.assignment_id
                    for row in self.config.assignments.values()
                    if row.driver_id == driver_key and row.status == "PLANNED"
                )
                if planned:
                    raise _Refusal(
                        "DRIVER_HAS_ACTIVE_ASSIGNMENT",
                        f"Driver {driver_key} still holds PLANNED assignment(s) {', '.join(planned)}; "
                        "cancel or reassign them before going off duty.",
                        "duty_status",
                    )
            updated = _apply(driver, duty_status=wanted)
            new_drivers = dict(self.config.drivers)
            new_drivers[driver_key] = updated
            self.config.drivers = new_drivers
            return {"driver": updated.model_dump()}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def assign_dispatch(
        self,
        shipment_request_id: str,
        shipment_request_version: int,
        route_id: str,
        driver_id: str,
        vehicle_id: str,
        planned_pickup_start: str,
        planned_pickup_end: str,
    ) -> dict:
        """Plan a current shipment request version onto a route, driver, vehicle, and window.

        The request version must be the current READY or CORRECTED version, the site must
        be known and active, the driver ON_DUTY, the vehicle active, and neither may
        overlap another PLANNED assignment. An existing PLANNED plan for the same request
        is marked REASSIGNED only after all checks pass.

        Args:
            shipment_request_id: Request identity from list_shipment_requests.
            shipment_request_version: Version being planned; must be the current one.
            route_id: Route identity from list_dispatch_resources.
            driver_id: Driver identity; must be ON_DUTY and non-conflicting.
            vehicle_id: Vehicle identity; must be active and non-conflicting.
            planned_pickup_start: ISO 8601 UTC window start, not before the request ready_at.
            planned_pickup_end: ISO 8601 UTC window end, after the start.

        Returns:
            The new assignment with assignment_id, request version, route, driver,
            vehicle, planned window, and status PLANNED.
        """
        try:
            rid = _text(shipment_request_id, "shipment_request_id")
            version = _int_at_least(shipment_request_version, "shipment_request_version", 1)
            route_key = _text(route_id, "route_id")
            driver_key = _text(driver_id, "driver_id")
            vehicle_key = _text(vehicle_id, "vehicle_id")
            start = _parse_instant(planned_pickup_start, "planned_pickup_start")
            end = _parse_instant(planned_pickup_end, "planned_pickup_end")
            if start >= end:
                raise _Refusal(
                    "INVALID_WINDOW",
                    "planned_pickup_start must be strictly before planned_pickup_end.",
                    "planned_pickup_start",
                )

            request = self.config.shipment_requests.get(f"{rid}@{version}")
            current = self._current_request(rid)
            if request is None or current is None or current.shipment_request_version != version:
                accepted = "none" if current is None else str(current.shipment_request_version)
                raise _Refusal(
                    "NOT_CURRENT_REQUEST",
                    f"{rid} version {version} is not the current version of that request. "
                    f"Accepted shipment_request_version: {accepted}.",
                    "shipment_request_version",
                )
            if request.status == "CANCELLED":
                raise _Refusal(
                    "REQUEST_CANCELLED",
                    f"{rid} version {version} is CANCELLED and authorizes no dispatch or pickup.",
                    "shipment_request_version",
                )
            site = self.config.delivery_sites.get(request.site_id)
            if site is None:
                raise _Refusal(
                    "SITE_UNKNOWN",
                    f"Delivery site '{request.site_id}' is not in delivery site reference data; the imported "
                    "wire is preserved but cannot be dispatched.",
                    "shipment_request_id",
                )
            if not site.active:
                raise _Refusal(
                    "SITE_INACTIVE",
                    f"Delivery site {site.site_id} is inactive and cannot receive new assignments.",
                    "shipment_request_id",
                )
            if route_key not in self.config.routes:
                raise _Refusal(
                    "UNKNOWN_ROUTE",
                    f"No route '{route_key}' exists. Accepted values are {sorted(self.config.routes)}.",
                    "route_id",
                )
            driver = self.config.drivers.get(driver_key)
            if driver is None:
                raise _Refusal(
                    "UNKNOWN_DRIVER",
                    f"No driver '{driver_key}' exists. Accepted values are {sorted(self.config.drivers)}.",
                    "driver_id",
                )
            if driver.duty_status != "ON_DUTY":
                raise _Refusal(
                    "DRIVER_OFF_DUTY",
                    f"Driver {driver_key} is {driver.duty_status}; only ON_DUTY drivers may be assigned.",
                    "driver_id",
                )
            vehicle = self.config.vehicles.get(vehicle_key)
            if vehicle is None:
                raise _Refusal(
                    "UNKNOWN_VEHICLE",
                    f"No vehicle '{vehicle_key}' exists. Accepted values are {sorted(self.config.vehicles)}.",
                    "vehicle_id",
                )
            if not vehicle.active:
                raise _Refusal(
                    "VEHICLE_INACTIVE",
                    f"Vehicle {vehicle_key} is inactive and cannot be assigned.",
                    "vehicle_id",
                )
            if start < _parse_instant(request.ready_at, "ready_at"):
                raise _Refusal(
                    "PICKUP_WINDOW_BEFORE_READY",
                    f"The window opens before the lab releases custody at {request.ready_at} on {rid} "
                    f"version {version}.",
                    "planned_pickup_start",
                )

            for row in sorted(self.config.assignments.values(), key=lambda a: a.assignment_id):
                if row.status != "PLANNED" or row.shipment_request_id == rid:
                    continue
                other_start = _parse_instant(row.planned_pickup_start, "planned_pickup_start")
                other_end = _parse_instant(row.planned_pickup_end, "planned_pickup_end")
                if not (start < other_end and end > other_start):
                    continue
                if row.driver_id == driver_key:
                    raise _Refusal(
                        "DRIVER_TIME_CONFLICT",
                        f"Driver {driver_key} is already PLANNED on {row.assignment_id} for "
                        f"{row.planned_pickup_start} to {row.planned_pickup_end}; choose another driver or window.",
                        "driver_id",
                    )
                if row.vehicle_id == vehicle_key:
                    raise _Refusal(
                        "VEHICLE_TIME_CONFLICT",
                        f"Vehicle {vehicle_key} is already PLANNED on {row.assignment_id} for "
                        f"{row.planned_pickup_start} to {row.planned_pickup_end}; choose another vehicle or window.",
                        "vehicle_id",
                    )

            sequence, assignment_id = self._alloc(
                "assignment_seq", "ASN-2026-", list(self.config.assignments.keys())
            )
            record = DispatchAssignment(
                assignment_id=assignment_id,
                shipment_request_id=rid,
                shipment_request_version=version,
                route_id=route_key,
                driver_id=driver_key,
                vehicle_id=vehicle_key,
                planned_pickup_start=_fmt_instant(start),
                planned_pickup_end=_fmt_instant(end),
                status="PLANNED",
            )
            new_assignments = {}
            for key, row in self.config.assignments.items():
                if row.shipment_request_id == rid and row.status == "PLANNED":
                    new_assignments[key] = _apply(row, status="REASSIGNED")
                else:
                    new_assignments[key] = row
            new_assignments[assignment_id] = record
            self.config.assignments = new_assignments
            self.config.assignment_seq = sequence
            return {"assignment": self._assignment_view(record)}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def cancel_dispatch_assignment(self, assignment_id: str) -> dict:
        """Cancel a planned run before pickup so route, driver, and vehicle free up.

        PLANNED becomes CANCELLED; an already CANCELLED or REASSIGNED plan is returned
        unchanged as a successful no-op. A COMPLETED plan cannot be cancelled because
        pickup already consumed it and physical custody cannot be retracted.

        Args:
            assignment_id: Assignment identity discovered through list_dispatch_resources.

        Returns:
            The assignment with its resulting status, or an error envelope for an unknown
            or already consumed assignment.
        """
        try:
            key = _text(assignment_id, "assignment_id")
            assignment = self.config.assignments.get(key)
            if assignment is None:
                raise _Refusal(
                    "UNKNOWN_ASSIGNMENT",
                    f"No assignment '{key}' exists. Accepted values are {sorted(self.config.assignments)}.",
                    "assignment_id",
                )
            if assignment.status == "COMPLETED":
                raise _Refusal(
                    "ASSIGNMENT_ALREADY_USED",
                    f"Assignment {key} was consumed by a recorded pickup; physical custody cannot be retracted.",
                    "assignment_id",
                )
            if assignment.status in ("CANCELLED", "REASSIGNED"):
                return {"assignment": self._assignment_view(assignment)}
            updated = _apply(assignment, status="CANCELLED")
            new_assignments = dict(self.config.assignments)
            new_assignments[key] = updated
            self.config.assignments = new_assignments
            return {"assignment": self._assignment_view(updated)}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def record_pickup_custody(
        self,
        shipment_request_id: str,
        shipment_request_version: int,
        assignment_id: str,
        picked_up_at: str,
        handed_over_by: str,
        observed_package_count: int,
        observed_custody_seal: str,
    ) -> dict:
        """Accept physical custody at the lab and allocate the stable shipment_id.

        Requires the current READY or CORRECTED request version, its matching PLANNED
        assignment, a pickup instant at or after the lab ready_at and no later than
        current_time, the declared seal, and at least one observed package. The
        assignment becomes COMPLETED and one shipment is opened per accepted version.

        Args:
            shipment_request_id: Request identity from list_shipment_requests.
            shipment_request_version: Version being collected; refused if not current.
            assignment_id: PLANNED assignment matching that request and version.
            picked_up_at: ISO 8601 UTC pickup instant at or after the request ready_at.
            handed_over_by: Lab-side person who handed over the packages.
            observed_package_count: Observed package count, at least 1.
            observed_custody_seal: Observed seal, exactly equal to the declared seal.

        Returns:
            The new shipment with shipment_id, pinned request and case references, site,
            due date, observed pickup facts, route/driver/vehicle, and custody_status.
        """
        try:
            rid = _text(shipment_request_id, "shipment_request_id")
            version = _int_at_least(shipment_request_version, "shipment_request_version", 1)
            assignment_key = _text(assignment_id, "assignment_id")
            handover = _nonblank(handed_over_by, "handed_over_by")
            packages = _int_at_least(observed_package_count, "observed_package_count", 1)
            seal = _text(observed_custody_seal, "observed_custody_seal")

            request = self.config.shipment_requests.get(f"{rid}@{version}")
            current = self._current_request(rid)
            if request is None or current is None or current.shipment_request_version != version:
                accepted = "none" if current is None else str(current.shipment_request_version)
                raise _Refusal(
                    "NOT_CURRENT_REQUEST",
                    f"{rid} version {version} is not the current version of that request. "
                    f"Accepted shipment_request_version: {accepted}.",
                    "shipment_request_version",
                )
            if request.status == "CANCELLED":
                raise _Refusal(
                    "REQUEST_CANCELLED",
                    f"{rid} version {version} is CANCELLED and authorizes no pickup.",
                    "shipment_request_version",
                )
            assignment = self.config.assignments.get(assignment_key)
            if assignment is None or assignment.status != "PLANNED":
                state = "missing" if assignment is None else assignment.status
                raise _Refusal(
                    "ASSIGNMENT_NOT_PLANNED",
                    f"Assignment {assignment_key} is {state}; pickup requires a PLANNED assignment for this "
                    "request. Accepted status: PLANNED.",
                    "assignment_id",
                )
            if assignment.shipment_request_id != rid:
                raise _Refusal(
                    "ASSIGNMENT_NOT_PLANNED",
                    f"Assignment {assignment_key} plans {assignment.shipment_request_id}, not {rid}.",
                    "assignment_id",
                )
            if assignment.shipment_request_version != version or self._assignment_is_stale(assignment):
                raise _Refusal(
                    "ASSIGNMENT_STALE",
                    f"Assignment {assignment_key} was validated against {rid} version "
                    f"{assignment.shipment_request_version}, which is no longer the current version; "
                    "re-plan dispatch against the current version first.",
                    "assignment_id",
                )
            for row in self.config.shipments.values():
                if row.shipment_request_id == rid and row.shipment_request_version == version:
                    raise _Refusal(
                        "DUPLICATE_CUSTODY",
                        f"Custody under {rid} version {version} was already accepted as {row.shipment_id}; "
                        "one physical handoff cannot be recorded twice.",
                        "shipment_request_id",
                    )
            pickup = _parse_instant(picked_up_at, "picked_up_at")
            if pickup < _parse_instant(request.ready_at, "ready_at"):
                raise _Refusal(
                    "PICKUP_TOO_EARLY",
                    f"picked_up_at {picked_up_at} is before the lab releases custody at {request.ready_at}.",
                    "picked_up_at",
                )
            if pickup > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"picked_up_at {picked_up_at} is after current_time {self.config.current_time}.",
                    "picked_up_at",
                )
            if seal != request.custody_seal:
                raise _Refusal(
                    "SEAL_MISMATCH",
                    f"observed_custody_seal {seal!r} does not match the declared seal "
                    f"{request.custody_seal!r} on {rid} version {version}.",
                    "observed_custody_seal",
                )

            sequence, shipment_id = self._alloc(
                "shipment_seq", "MDC-2026-", self._shipment_id_taken()
            )
            shipment = Shipment(
                shipment_id=shipment_id,
                shipment_request_id=request.shipment_request_id,
                shipment_request_version=request.shipment_request_version,
                case_id=request.case_id,
                case_version=request.case_version,
                lab_id=request.lab_id,
                site_id=request.site_id,
                delivery_due_date=request.delivery_due_date,
                pickup_package_count=packages,
                custody_seal=seal,
                picked_up_at=_fmt_instant(pickup),
                handed_over_by=handover,
                route_id=assignment.route_id,
                driver_id=assignment.driver_id,
                vehicle_id=assignment.vehicle_id,
                custody_status="IN_CUSTODY",
                delivery_package_count=None,
                delivered_at=None,
                received_by=None,
                condition=None,
                signature_ref=None,
                last_confirmation_version=None,
            )
            completed = _apply(assignment, status="COMPLETED")
            new_assignments = dict(self.config.assignments)
            new_assignments[assignment_key] = completed
            new_shipments = dict(self.config.shipments)
            new_shipments[shipment_id] = shipment
            self.config.assignments = new_assignments
            self.config.shipments = new_shipments
            self.config.shipment_seq = sequence
            return {"shipment": self._shipment_view(shipment)}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def correct_pickup_custody(
        self,
        shipment_id: str,
        picked_up_at: str,
        handed_over_by: str,
        observed_custody_seal: str,
        observed_package_count: int,
    ) -> dict:
        """Repair a mis-keyed local pickup entry without changing the shipment identity.

        Replaces the pickup instant, handover person, observed seal, and observed pickup
        package count. The instant must be at or after the accepted request ready_at, not
        after current_time, and not after any recorded delivery or exception event. This
        is local evidence only: the received request and exported confirmations are never
        edited, and the accepted request version and shipment_id stay fixed.

        Args:
            shipment_id: Courier custody identity from list_shipments.
            picked_up_at: Corrected ISO 8601 UTC pickup instant.
            handed_over_by: Corrected lab-side handover person.
            observed_custody_seal: Corrected observed seal at pickup.
            observed_package_count: Corrected observed pickup package count, at least 1.

        Returns:
            The full shipment record with corrected pickup facts, or an error envelope
            naming the refused field.
        """
        try:
            sid = _text(shipment_id, "shipment_id")
            handover = _nonblank(handed_over_by, "handed_over_by")
            seal = _text(observed_custody_seal, "observed_custody_seal")
            packages = _int_at_least(observed_package_count, "observed_package_count", 1)
            shipment = self.config.shipments.get(sid)
            if shipment is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"No shipment '{sid}' exists. Accepted values are {sorted(self.config.shipments)}.",
                    "shipment_id",
                )
            request = self.config.shipment_requests.get(
                f"{shipment.shipment_request_id}@{shipment.shipment_request_version}"
            )
            pickup = _parse_instant(picked_up_at, "picked_up_at")
            if request is not None and pickup < _parse_instant(request.ready_at, "ready_at"):
                raise _Refusal(
                    "PICKUP_TOO_EARLY",
                    f"picked_up_at {picked_up_at} is before the accepted request ready_at {request.ready_at}.",
                    "picked_up_at",
                )
            if pickup > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"picked_up_at {picked_up_at} is after current_time {self.config.current_time}.",
                    "picked_up_at",
                )
            event_times = [row.attempted_at for row in self._exception_rows(sid)]
            if shipment.delivered_at:
                event_times.append(shipment.delivered_at)
            for stamp in event_times:
                if pickup > _parse_instant(stamp, "event timestamp"):
                    raise _Refusal(
                        "INVALID_EVENT_TIME",
                        f"picked_up_at {picked_up_at} is after the recorded custody event at {stamp}; "
                        "pickup must precede delivery and delivery attempts.",
                        "picked_up_at",
                    )
            updated = _apply(
                shipment,
                picked_up_at=_fmt_instant(pickup),
                handed_over_by=handover,
                custody_seal=seal,
                pickup_package_count=packages,
            )
            new_shipments = dict(self.config.shipments)
            new_shipments[sid] = updated
            self.config.shipments = new_shipments
            return {"shipment": self._shipment_view(updated)}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def record_delivery_custody(
        self,
        shipment_id: str,
        delivered_at: str,
        received_by: str,
        signature_ref: str,
        condition: Literal["SEALED_INTACT", "SEAL_BROKEN", "DAMAGED"],
        observed_package_count: int,
    ) -> dict:
        """Record custody passing to the receiving site and enable a DELIVERED confirmation.

        The shipment must be IN_CUSTODY or DELIVERY_EXCEPTION, so a shipment that
        previously failed can later clear. Delivery is recorded at the accepted site with
        no site override; the instant must be at or after pickup, after any failed
        attempt, and not after current_time. A receiver and signature reference are
        required; the observed condition is recorded independently of the outcome.

        Args:
            shipment_id: Courier custody identity from list_shipments.
            delivered_at: ISO 8601 UTC delivery instant at or after pickup.
            received_by: Site-side person who accepted custody.
            signature_ref: Signature reference proving receipt.
            condition: SEALED_INTACT, SEAL_BROKEN, or DAMAGED.
            observed_package_count: Observed delivery package count, at least 1.

        Returns:
            The shipment with custody_status DELIVERED, delivery facts, and its exception
            history, or an error envelope naming the refused field.
        """
        try:
            sid = _text(shipment_id, "shipment_id")
            receiver = _nonblank(received_by, "received_by")
            signature = _nonblank(signature_ref, "signature_ref")
            observed = _choice(condition, CONDITIONS, "condition")
            packages = _int_at_least(observed_package_count, "observed_package_count", 1)
            shipment = self.config.shipments.get(sid)
            if shipment is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"No shipment '{sid}' exists. Accepted values are {sorted(self.config.shipments)}.",
                    "shipment_id",
                )
            if shipment.custody_status == "DELIVERED":
                raise _Refusal(
                    "DELIVERY_ALREADY_RECORDED",
                    f"Shipment {sid} already records delivery at {shipment.delivered_at}; use "
                    "correct_delivery_custody to amend the local evidence.",
                    "shipment_id",
                )
            if shipment.custody_status not in ("IN_CUSTODY", "DELIVERY_EXCEPTION"):
                raise _Refusal(
                    "CUSTODY_NOT_HELD",
                    f"Shipment {sid} custody_status is {shipment.custody_status}; custody must be held to deliver.",
                    "shipment_id",
                )
            delivered = _parse_instant(delivered_at, "delivered_at")
            pickup = _parse_instant(shipment.picked_up_at, "picked_up_at")
            if delivered < pickup:
                raise _Refusal(
                    "INVALID_EVENT_TIME",
                    f"delivered_at {delivered_at} is before the recorded pickup at {shipment.picked_up_at}.",
                    "delivered_at",
                )
            for row in self._exception_rows(sid):
                if delivered < _parse_instant(row.attempted_at, "attempted_at"):
                    raise _Refusal(
                        "INVALID_EVENT_TIME",
                        f"delivered_at {delivered_at} is before failed attempt {row.exception_id} at "
                        f"{row.attempted_at}; the successful handoff must follow the attempt.",
                        "delivered_at",
                    )
            if delivered > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"delivered_at {delivered_at} is after current_time {self.config.current_time}.",
                    "delivered_at",
                )
            updated = _apply(
                shipment,
                custody_status="DELIVERED",
                delivery_package_count=packages,
                delivered_at=_fmt_instant(delivered),
                received_by=receiver,
                condition=observed,
                signature_ref=signature,
            )
            new_shipments = dict(self.config.shipments)
            new_shipments[sid] = updated
            self.config.shipments = new_shipments
            return {"shipment": self._shipment_view(updated)}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def correct_delivery_custody(
        self,
        shipment_id: str,
        delivered_at: str,
        received_by: str,
        signature_ref: str,
        condition: Literal["SEALED_INTACT", "SEAL_BROKEN", "DAMAGED"],
        observed_package_count: int,
    ) -> dict:
        """Correct local delivery evidence for an already delivered shipment.

        Replaces the delivery instant, receiver, signature reference, observed condition,
        and delivered package count. A later export_delivery_confirmation retransmits the
        corrected evidence as the next immutable confirmation version on the same
        shipment_id. Once a confirmation has been exported the package count is frozen by
        the shared correction scope.

        Args:
            shipment_id: Courier custody identity from list_shipments.
            delivered_at: Corrected ISO 8601 UTC delivery instant.
            received_by: Corrected site-side receiver.
            signature_ref: Corrected signature reference.
            condition: SEALED_INTACT, SEAL_BROKEN, or DAMAGED.
            observed_package_count: Corrected delivery package count, at least 1.

        Returns:
            The full shipment record with corrected delivery evidence, or an error
            envelope naming the refused field.
        """
        try:
            sid = _text(shipment_id, "shipment_id")
            receiver = _nonblank(received_by, "received_by")
            signature = _nonblank(signature_ref, "signature_ref")
            observed = _choice(condition, CONDITIONS, "condition")
            packages = _int_at_least(observed_package_count, "observed_package_count", 1)
            shipment = self.config.shipments.get(sid)
            if shipment is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"No shipment '{sid}' exists. Accepted values are {sorted(self.config.shipments)}.",
                    "shipment_id",
                )
            if shipment.custody_status != "DELIVERED":
                raise _Refusal(
                    "DELIVERY_NOT_RECORDED",
                    f"Shipment {sid} custody_status is {shipment.custody_status}; record delivery before "
                    "correcting it.",
                    "shipment_id",
                )
            delivered = _parse_instant(delivered_at, "delivered_at")
            if delivered < _parse_instant(shipment.picked_up_at, "picked_up_at"):
                raise _Refusal(
                    "INVALID_EVENT_TIME",
                    f"delivered_at {delivered_at} is before the recorded pickup at {shipment.picked_up_at}.",
                    "delivered_at",
                )
            for row in self._exception_rows(sid):
                if delivered < _parse_instant(row.attempted_at, "attempted_at"):
                    raise _Refusal(
                        "INVALID_EVENT_TIME",
                        f"delivered_at {delivered_at} is before failed attempt {row.exception_id} at "
                        f"{row.attempted_at}.",
                        "delivered_at",
                    )
            if delivered > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"delivered_at {delivered_at} is after current_time {self.config.current_time}.",
                    "delivered_at",
                )
            if (
                shipment.last_confirmation_version is not None
                and shipment.delivery_package_count is not None
                and packages != shipment.delivery_package_count
            ):
                raise _Refusal(
                    "IMMUTABLE_CONFIRMATION_FIELD",
                    f"package_count was exported on confirmation version {shipment.last_confirmation_version} "
                    f"as {shipment.delivery_package_count} and cannot change inside the same shipment; "
                    "accepted value: "
                    f"{shipment.delivery_package_count}.",
                    "observed_package_count",
                )
            updated = _apply(
                shipment,
                delivery_package_count=packages,
                delivered_at=_fmt_instant(delivered),
                received_by=receiver,
                condition=observed,
                signature_ref=signature,
            )
            new_shipments = dict(self.config.shipments)
            new_shipments[sid] = updated
            self.config.shipments = new_shipments
            return {"shipment": self._shipment_view(updated)}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def record_delivery_exception(
        self,
        shipment_id: str,
        attempted_at: str,
        reason_code: Literal[
            "SITE_CLOSED",
            "RECIPIENT_UNAVAILABLE",
            "REFUSED",
            "WRONG_SITE",
            "SEAL_BROKEN",
            "PACKAGE_DAMAGED",
            "OTHER",
        ],
        condition: Literal["SEALED_INTACT", "SEAL_BROKEN", "DAMAGED"],
        observed_package_count: int,
        notes: str,
    ) -> dict:
        """Record a failed custody handoff as a stored business outcome.

        The shipment must be IN_CUSTODY or DELIVERY_EXCEPTION; a delivered shipment is
        refused. The attempt instant must be at or after pickup and not after
        current_time. The reason code and notes stay local because the confirmation wire
        carries only status and the observed condition; the outcome is a success, not an
        error envelope.

        Args:
            shipment_id: Courier custody identity from list_shipments.
            attempted_at: ISO 8601 UTC failed attempt instant at or after pickup.
            reason_code: SITE_CLOSED, RECIPIENT_UNAVAILABLE, REFUSED, WRONG_SITE,
                SEAL_BROKEN, PACKAGE_DAMAGED, or OTHER.
            condition: SEALED_INTACT, SEAL_BROKEN, or DAMAGED.
            observed_package_count: Observed package count at the attempt, at least 1.
            notes: Local dispatch note; may be empty but is always stored.

        Returns:
            The shipment with custody_status DELIVERY_EXCEPTION and its full exception
            history including the new exception_id.
        """
        try:
            sid = _text(shipment_id, "shipment_id")
            reason = _choice(reason_code, EXCEPTION_REASONS, "reason_code")
            observed = _choice(condition, CONDITIONS, "condition")
            packages = _int_at_least(observed_package_count, "observed_package_count", 1)
            if not isinstance(notes, str):
                raise _Refusal("INVALID_ARGUMENT", "notes must be a string and may be empty.", "notes")
            shipment = self.config.shipments.get(sid)
            if shipment is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"No shipment '{sid}' exists. Accepted values are {sorted(self.config.shipments)}.",
                    "shipment_id",
                )
            if shipment.custody_status == "DELIVERED":
                raise _Refusal(
                    "CUSTODY_ALREADY_PASSED",
                    f"Shipment {sid} was delivered at {shipment.delivered_at}; a passed handoff cannot be "
                    "turned into an exception.",
                    "shipment_id",
                )
            if shipment.custody_status not in ("IN_CUSTODY", "DELIVERY_EXCEPTION"):
                raise _Refusal(
                    "CUSTODY_NOT_HELD",
                    f"Shipment {sid} custody_status is {shipment.custody_status}; custody must be held to attempt "
                    "delivery.",
                    "shipment_id",
                )
            attempted = _parse_instant(attempted_at, "attempted_at")
            if attempted < _parse_instant(shipment.picked_up_at, "picked_up_at"):
                raise _Refusal(
                    "INVALID_EVENT_TIME",
                    f"attempted_at {attempted_at} is before the recorded pickup at {shipment.picked_up_at}.",
                    "attempted_at",
                )
            if attempted > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"attempted_at {attempted_at} is after current_time {self.config.current_time}.",
                    "attempted_at",
                )
            sequence, exception_id = self._alloc(
                "exception_seq", "EXC-2026-", list(self.config.exceptions.keys())
            )
            exception = DeliveryException(
                exception_id=exception_id,
                shipment_id=sid,
                attempted_at=_fmt_instant(attempted),
                reason_code=reason,
                condition=observed,
                observed_package_count=packages,
                notes=notes,
            )
            updated = _apply(
                shipment,
                custody_status="DELIVERY_EXCEPTION",
                delivery_package_count=None,
                delivered_at=None,
                received_by=None,
                condition=None,
                signature_ref=None,
            )
            new_exceptions = dict(self.config.exceptions)
            new_exceptions[exception_id] = exception
            new_shipments = dict(self.config.shipments)
            new_shipments[sid] = updated
            self.config.exceptions = new_exceptions
            self.config.shipments = new_shipments
            self.config.exception_seq = sequence
            return {"shipment": self._shipment_view(updated)}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def correct_delivery_exception(
        self,
        exception_id: str,
        attempted_at: str,
        reason_code: Literal[
            "SITE_CLOSED",
            "RECIPIENT_UNAVAILABLE",
            "REFUSED",
            "WRONG_SITE",
            "SEAL_BROKEN",
            "PACKAGE_DAMAGED",
            "OTHER",
        ],
        condition: Literal["SEALED_INTACT", "SEAL_BROKEN", "DAMAGED"],
        observed_package_count: int,
        notes: str,
    ) -> dict:
        """Correct a local exception record's time, reason, condition, count, or notes.

        The attempt instant must be at or after the shipment pickup, at or before any
        recorded delivery, and not after current_time. When the shipment is currently a
        delivery exception, this record drives the exported confirmation, so its observed
        package count is frozen once a confirmation version exists.

        Args:
            exception_id: Exception identity discovered in list_shipments.
            attempted_at: Corrected ISO 8601 UTC attempt instant.
            reason_code: SITE_CLOSED, RECIPIENT_UNAVAILABLE, REFUSED, WRONG_SITE,
                SEAL_BROKEN, PACKAGE_DAMAGED, or OTHER.
            condition: SEALED_INTACT, SEAL_BROKEN, or DAMAGED.
            observed_package_count: Corrected observed package count, at least 1.
            notes: Corrected local dispatch note; may be empty.

        Returns:
            The corrected exception record with its shipment_id, attempt instant, reason,
            condition, observed count, and notes.
        """
        try:
            eid = _text(exception_id, "exception_id")
            reason = _choice(reason_code, EXCEPTION_REASONS, "reason_code")
            observed = _choice(condition, CONDITIONS, "condition")
            packages = _int_at_least(observed_package_count, "observed_package_count", 1)
            if not isinstance(notes, str):
                raise _Refusal("INVALID_ARGUMENT", "notes must be a string and may be empty.", "notes")
            exception = self.config.exceptions.get(eid)
            if exception is None:
                raise _Refusal(
                    "UNKNOWN_EXCEPTION",
                    f"No exception '{eid}' exists. Accepted values are {sorted(self.config.exceptions)}.",
                    "exception_id",
                )
            shipment = self.config.shipments.get(exception.shipment_id)
            if shipment is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"Exception {eid} references missing shipment {exception.shipment_id}.",
                    "exception_id",
                )
            attempted = _parse_instant(attempted_at, "attempted_at")
            if attempted < _parse_instant(shipment.picked_up_at, "picked_up_at"):
                raise _Refusal(
                    "INVALID_EVENT_TIME",
                    f"attempted_at {attempted_at} is before the recorded pickup at {shipment.picked_up_at}.",
                    "attempted_at",
                )
            if shipment.delivered_at and attempted > _parse_instant(shipment.delivered_at, "delivered_at"):
                raise _Refusal(
                    "INVALID_EVENT_TIME",
                    f"attempted_at {attempted_at} is after the recorded delivery at {shipment.delivered_at}.",
                    "attempted_at",
                )
            if attempted > self._now():
                raise _Refusal(
                    "FUTURE_TIMESTAMP",
                    f"attempted_at {attempted_at} is after current_time {self.config.current_time}.",
                    "attempted_at",
                )
            latest = self._latest_exception(shipment.shipment_id)
            if (
                shipment.custody_status == "DELIVERY_EXCEPTION"
                and latest is not None
                and latest.exception_id == eid
                and shipment.last_confirmation_version is not None
            ):
                confirmation = self._latest_confirmation(shipment.shipment_id)
                if confirmation is not None and packages != confirmation.package_count:
                    raise _Refusal(
                        "IMMUTABLE_CONFIRMATION_FIELD",
                        f"package_count was exported on confirmation version {confirmation.confirmation_version} "
                        f"as {confirmation.package_count} and cannot change for this attempt; "
                        f"accepted value: {confirmation.package_count}.",
                        "observed_package_count",
                    )
            updated = _apply(
                exception,
                attempted_at=_fmt_instant(attempted),
                reason_code=reason,
                condition=observed,
                observed_package_count=packages,
                notes=notes,
            )
            new_exceptions = dict(self.config.exceptions)
            new_exceptions[eid] = updated
            self.config.exceptions = new_exceptions
            return {"exception": self._exception_view(updated)}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def export_delivery_confirmation(self, shipment_id: str) -> dict:
        """Export the next immutable delivery confirmation version to Riverview Dental.

        Builds the wire from recorded custody evidence: DELIVERED uses the delivery facts,
        DELIVERY_EXCEPTION uses the latest failed attempt with null delivery fields. First
        export is version 1; later changed evidence creates the next version naming the
        prior one on the same shipment_id. Request, case, courier, and package count never
        change inside a shipment; identical evidence is refused, not re-sent.

        Args:
            shipment_id: Courier custody identity from list_shipments; it is also the
                delivery_id Riverview Dental later cites.

        Returns:
            Exactly the fourteen confirmation wire keys for the new current version, or an
            error envelope naming the refusal code and field.
        """
        try:
            sid = _text(shipment_id, "shipment_id")
            shipment = self.config.shipments.get(sid)
            if shipment is None:
                raise _Refusal(
                    "UNKNOWN_SHIPMENT",
                    f"No shipment '{sid}' exists. Accepted values are {sorted(self.config.shipments)}.",
                    "shipment_id",
                )
            projection = self._projection(shipment)
            if projection is None:
                raise _Refusal(
                    "NO_DELIVERY_EVIDENCE",
                    f"Shipment {sid} custody_status is {shipment.custody_status} with no usable delivery or "
                    "exception evidence; record delivery custody or a delivery exception first.",
                    "shipment_id",
                )
            latest = self._latest_confirmation(sid)
            if latest is None:
                version = 1
                supersedes: Optional[int] = None
            else:
                previous = self._confirmation_evidence(latest)
                if previous == dict(projection, shipment_id=sid):
                    raise _Refusal(
                        "NO_NEW_CONFIRMATION_EVIDENCE",
                        f"Confirmation version {latest.confirmation_version} already carries this exact evidence; "
                        "correct the local custody record before exporting again.",
                        "shipment_id",
                    )
                for field in CONFIRMATION_FIXED_FIELDS:
                    if getattr(latest, field) != projection[field]:
                        raise _Refusal(
                            "IMMUTABLE_CONFIRMATION_FIELD",
                            f"{field} is fixed inside shipment {sid}: exported value "
                            f"{getattr(latest, field)!r} cannot become {projection[field]!r}. A different request "
                            "or case needs a new physical shipment with a new shipment_id.",
                            field,
                        )
                if latest.status == "DELIVERED" and projection["status"] == "DELIVERY_EXCEPTION":
                    raise _Refusal(
                        "INVALID_DELIVERY_EVIDENCE",
                        f"Shipment {sid} already exported DELIVERED confirmation version "
                        f"{latest.confirmation_version}; a delivered custody handoff cannot revert to an exception.",
                        "shipment_id",
                    )
                version = latest.confirmation_version + 1
                supersedes = latest.confirmation_version

            record = DeliveryConfirmation(
                shipment_id=sid,
                confirmation_version=version,
                supersedes_version=supersedes,
                status=projection["status"],
                shipment_request_id=projection["shipment_request_id"],
                shipment_request_version=projection["shipment_request_version"],
                case_id=projection["case_id"],
                case_version=projection["case_version"],
                courier_id=COURIER_ID,
                delivered_at=projection["delivered_at"],
                received_by=projection["received_by"],
                package_count=projection["package_count"],
                condition=projection["condition"],
                signature_ref=projection["signature_ref"],
            )
            updated_shipment = _apply(shipment, last_confirmation_version=version)
            new_confirmations = dict(self.config.confirmations)
            new_confirmations[f"{sid}@{version}"] = record
            new_shipments = dict(self.config.shipments)
            new_shipments[sid] = updated_shipment
            self.config.confirmations = new_confirmations
            self.config.shipments = new_shipments
            return self._confirmation_view(record)
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def list_shipments(
        self,
        shipment_id: Optional[str] = None,
        case_id: Optional[str] = None,
        shipment_request_id: Optional[str] = None,
        custody_status: Optional[Literal["IN_CUSTODY", "DELIVERED", "DELIVERY_EXCEPTION"]] = None,
    ) -> dict:
        """List courier custody units with pickup, delivery, and exception history.

        Each record carries every shipment field, its exception history, derived is_late
        (delivered local America/Chicago date later than the due date, null before
        delivery), and confirmation_up_to_date (whether the latest exported confirmation
        matches current local evidence, null before any evidence exists).

        Args:
            shipment_id: Exact courier custody identity filter.
            case_id: Exact practice case identity filter.
            shipment_request_id: Exact accepted shipment request identity filter.
            custody_status: IN_CUSTODY, DELIVERED, or DELIVERY_EXCEPTION exact filter.

        Returns:
            A shipments array sorted by shipment_id with exceptions and derived flags, or an
            error envelope when a filter value is invalid.
        """
        try:
            wanted_status = (
                None if custody_status is None else _choice(custody_status, CUSTODY_STATUSES, "custody_status")
            )
            rows = [
                row
                for row in self.config.shipments.values()
                if (shipment_id is None or row.shipment_id == shipment_id)
                and (case_id is None or row.case_id == case_id)
                and (shipment_request_id is None or row.shipment_request_id == shipment_request_id)
                and (wanted_status is None or row.custody_status == wanted_status)
            ]
            shipments = []
            for row in sorted(rows, key=lambda r: r.shipment_id):
                view = self._shipment_view(row)
                if row.delivered_at:
                    delivered_local = _chicago_date(_parse_instant(row.delivered_at, "delivered_at"))
                    view["is_late"] = delivered_local > date.fromisoformat(row.delivery_due_date)
                else:
                    view["is_late"] = None
                projection = self._projection(row)
                if projection is None:
                    view["confirmation_up_to_date"] = None
                else:
                    latest = self._latest_confirmation(row.shipment_id)
                    if latest is None:
                        view["confirmation_up_to_date"] = False
                    else:
                        view["confirmation_up_to_date"] = (
                            self._confirmation_evidence(latest) == dict(projection, shipment_id=row.shipment_id)
                        )
                shipments.append(view)
            return {"shipments": shipments}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)

    @tool
    def list_delivery_confirmations(
        self,
        shipment_id: Optional[str] = None,
        shipment_request_id: Optional[str] = None,
        case_id: Optional[str] = None,
        status: Optional[Literal["DELIVERED", "DELIVERY_EXCEPTION"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported delivery confirmation versions for custody evidence auditing.

        Returns every immutable wire version sorted by shipment_id then ascending
        confirmation_version, each with is_current true only for the highest version of
        that shipment. Superseded versions stay readable; filters are exact-match.

        Args:
            shipment_id: Exact courier custody identity filter.
            shipment_request_id: Exact accepted shipment request identity filter.
            case_id: Exact practice case identity filter.
            status: DELIVERED or DELIVERY_EXCEPTION exact status filter.
            current_only: True returns only the highest version per shipment_id.

        Returns:
            A confirmations array of all fourteen wire keys plus is_current, or an error
            envelope when a filter value is invalid.
        """
        try:
            if not isinstance(current_only, bool):
                raise _Refusal("INVALID_ARGUMENT", "current_only must be true or false.", "current_only")
            wanted_status = None if status is None else _choice(status, CONFIRMATION_STATUSES, "status")
            rows = [
                row
                for row in self.config.confirmations.values()
                if (shipment_id is None or row.shipment_id == shipment_id)
                and (shipment_request_id is None or row.shipment_request_id == shipment_request_id)
                and (case_id is None or row.case_id == case_id)
                and (wanted_status is None or row.status == wanted_status)
            ]
            highest: Dict[str, int] = {}
            for row in self.config.confirmations.values():
                if row.shipment_id not in highest or row.confirmation_version > highest[row.shipment_id]:
                    highest[row.shipment_id] = row.confirmation_version
            confirmations = []
            for row in sorted(rows, key=lambda r: (r.shipment_id, r.confirmation_version)):
                view = self._confirmation_view(row)
                view["is_current"] = highest.get(row.shipment_id) == row.confirmation_version
                if current_only and not view["is_current"]:
                    continue
                confirmations.append(view)
            return {"confirmations": confirmations}
        except (_Refusal, ValidationError) as exc:
            return _error_envelope(exc)


TOOL_CLASS = MetroDentalCourier
