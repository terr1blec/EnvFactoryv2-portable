"""Blue River Courier dispatch-and-custody environment (CRL-032, Larkspur, Indiana)."""

import base64
import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool


DEFAULT_CURRENT_TIME = "2026-08-03T13:00:00Z"
DEFAULT_TIME_ZONE = "America/Indiana/Indianapolis"

TemperatureControl = Literal["AMBIENT", "REFRIGERATED", "FROZEN"]
ExceptionCode = Literal["NO_ANSWER", "REFUSED", "DAMAGED", "WRONG_ADDRESS"]
RequestStatus = Literal["REQUESTED", "CANCELLED"]
AssignmentStatus = Literal["ASSIGNED", "PICKED_UP", "COMPLETED", "CANCELLED"]
CustodyStatus = Literal["RECORDED", "VOIDED"]
ConfirmationStatus = Literal["DELIVERED", "EXCEPTION", "CANCELLED"]
ExportState = Literal["DRAFT", "EXPORTED"]
DutyStatus = Literal["ON_DUTY", "OFF_DUTY"]

TEMPERATURE_CONTROL_VALUES: List[str] = ["AMBIENT", "REFRIGERATED", "FROZEN"]
EXCEPTION_CODE_VALUES: List[str] = ["NO_ANSWER", "REFUSED", "DAMAGED", "WRONG_ADDRESS"]

_INSTANT_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the native refusal envelope."""
    return {"error": {"code": code, "message": message, "field": field}}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    return math.isfinite(float(value))


def _is_text(value) -> bool:
    return isinstance(value, str)


def _parse_instant(value):
    """Parse an ISO 8601 UTC instant into an aware datetime; raise ValueError otherwise."""
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO 8601 UTC string")
    text = value.strip()
    if not _INSTANT_RE.match(text):
        raise ValueError("timestamp must be an ISO 8601 UTC instant such as 2026-08-03T21:00:00Z")
    normalised = text[:-1] + "+00:00" if text.endswith("Z") else text
    parsed = datetime.fromisoformat(normalised)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return parsed.astimezone(timezone.utc)


def _parse_calendar_date(value):
    """Parse a YYYY-MM-DD calendar date; raise ValueError otherwise."""
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise ValueError("date must use YYYY-MM-DD")
    return date.fromisoformat(value.strip())


def _nth_sunday(year: int, month: int, index: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (index - 1))


def _local_date(instant: str, time_zone: str) -> str:
    """Local calendar date of an instant in the named zone."""
    moment = _parse_instant(instant)
    try:
        zone = ZoneInfo(time_zone)
    except Exception:
        zone = None
    if zone is not None:
        return moment.astimezone(zone).date().isoformat()
    year = moment.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), time(7, 0), tzinfo=timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), time(6, 0), tzinfo=timezone.utc)
    offset_hours = -4 if dst_start <= moment < dst_end else -5
    return moment.astimezone(timezone(timedelta(hours=offset_hours))).date().isoformat()


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------

class DeliveryRequest(BaseModel):
    delivery_id: str = Field(default="", description="Stable pharmacy delivery identity across request versions.")
    request_version: int = Field(default=1, ge=1, description="Request version starting at 1; the highest version for a delivery_id is current.")
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Null only for version 1; later versions name the prior current request_version.")
    pharmacy_id: str = Field(default="PHM-014", description="Pharmacy that issued the request; always PHM-014.")
    patient_id: str = Field(default="", description="Pseudonymous patient identifier copied into delivery confirmations.")
    prescription_id: str = Field(default="", description="Pharmacy prescription identity cited by the request.")
    prescription_version: int = Field(default=1, ge=1, description="Exact prescription version cited by the request.")
    package_count: int = Field(default=1, ge=1, description="Integer package count of at least 1, copied into pickup custody and confirmations.")
    temperature_control: TemperatureControl = Field(default="AMBIENT", description="Temperature control required for this delivery.")
    delivery_address_id: str = Field(default="", description="Address key supplied by the pharmacy.")
    delivery_address_line1: str = Field(default="", description="Authoritative delivery street line supplied by the pharmacy.")
    delivery_city: str = Field(default="", description="Authoritative delivery city supplied by the pharmacy.")
    delivery_state: str = Field(default="", description="Authoritative delivery state supplied by the pharmacy.")
    delivery_postal_code: str = Field(default="", description="Authoritative delivery postal code supplied by the pharmacy.")
    delivery_instructions: Optional[str] = Field(default=None, description="Courier instruction string, or null when there is no instruction.")
    requested_window_start: str = Field(default="", description="ISO 8601 UTC instant for the requested delivery window start.")
    requested_window_end: str = Field(default="", description="ISO 8601 UTC instant for the requested delivery window end; must be after the start.")
    contact_phone: str = Field(default="", description="Contact phone supplied by the pharmacy.")
    status: RequestStatus = Field(default="REQUESTED", description="REQUESTED, or CANCELLED which is terminal for that request version and never dispatchable.")
    notes: Optional[str] = Field(default=None, description="Pharmacy note string, or null when there is no note.")
    received_at: str = Field(default=DEFAULT_CURRENT_TIME, description="Local ISO 8601 UTC instant when the courier stored this request version.")


class DispatchAssignment(BaseModel):
    assignment_id: str = Field(default="", description="Local assignment identifier used by pickup and cancellation tools.")
    delivery_id: str = Field(default="", description="Delivery request identity being dispatched.")
    request_version: int = Field(default=1, ge=1, description="Exact request version being dispatched.")
    route_id: str = Field(default="", description="Local route selected from the reference catalog.")
    driver_id: str = Field(default="", description="Local driver selected from the reference catalog.")
    vehicle_id: str = Field(default="", description="Local vehicle selected from the reference catalog.")
    assigned_at: str = Field(default=DEFAULT_CURRENT_TIME, description="ISO 8601 UTC instant when the assignment was created.")
    stop_sequence: Optional[int] = Field(default=None, ge=1, description="Optional local stop number of at least 1, or null.")
    status: AssignmentStatus = Field(default="ASSIGNED", description="ASSIGNED, PICKED_UP, COMPLETED or CANCELLED.")
    cancelled_at: Optional[str] = Field(default=None, description="ISO 8601 UTC cancellation instant, or null when not cancelled.")
    cancel_reason: Optional[str] = Field(default=None, description="Non-empty reason when CANCELLED; otherwise null.")


class PickupCustody(BaseModel):
    custody_id: str = Field(default="", description="Local pickup custody identifier.")
    delivery_id: str = Field(default="", description="Delivery request identity whose packages were picked up.")
    request_version: int = Field(default=1, ge=1, description="Exact request version actually picked up.")
    assignment_id: str = Field(default="", description="Dispatch assignment under which pickup occurred.")
    picked_up_at: str = Field(default=DEFAULT_CURRENT_TIME, description="ISO 8601 UTC pickup instant at PHM-014.")
    package_count: int = Field(default=1, ge=1, description="Package count at pickup; must equal the request package count.")
    temperature_at_pickup_c: Optional[float] = Field(default=None, description="Optional decimal pickup temperature in Celsius, or null when no reading was taken.")
    status: CustodyStatus = Field(default="RECORDED", description="RECORDED or VOIDED.")
    recorded_at: str = Field(default=DEFAULT_CURRENT_TIME, description="ISO 8601 UTC instant when this custody record was created.")
    voided_at: Optional[str] = Field(default=None, description="ISO 8601 UTC void instant, or null when RECORDED.")
    void_reason: Optional[str] = Field(default=None, description="Non-empty reason when VOIDED; otherwise null.")
    supersedes_custody_id: Optional[str] = Field(default=None, description="Prior custody_id when this record is a correction; null for an original pickup.")


class DeliveryConfirmation(BaseModel):
    delivery_id: str = Field(default="", description="Delivery request identity confirmed by this record.")
    request_version: int = Field(default=1, ge=1, description="Exact request version documented by this confirmation.")
    confirmation_version: int = Field(default=1, ge=1, description="Version number starting at 1 for each exact request version.")
    supersedes_confirmation_version: Optional[int] = Field(default=None, ge=1, description="Null only for version 1; later versions name the prior current exported version.")
    pharmacy_id: str = Field(default="PHM-014", description="Copied from the request; always PHM-014.")
    patient_id: str = Field(default="", description="Copied from the request; pseudonymous patient identifier.")
    status: ConfirmationStatus = Field(default="DELIVERED", description="DELIVERED, EXCEPTION or CANCELLED.")
    delivered_at: Optional[str] = Field(default=None, description="ISO 8601 UTC delivery instant for DELIVERED; null otherwise.")
    recipient_name: str = Field(default="", description="Person or role accepting the package; non-empty for DELIVERED and may be empty for EXCEPTION or CANCELLED.")
    signature_captured: bool = Field(default=False, description="True only when signature evidence was captured.")
    package_count: int = Field(default=1, ge=1, description="Copied from the request package count.")
    temperature_at_delivery_c: Optional[float] = Field(default=None, description="Decimal delivery temperature in Celsius, or null only when no reading was taken.")
    exception_code: Optional[ExceptionCode] = Field(default=None, description="Null for DELIVERED or CANCELLED; for EXCEPTION one of NO_ANSWER, REFUSED, DAMAGED or WRONG_ADDRESS.")
    exception_note: Optional[str] = Field(default=None, description="Null when DELIVERED; non-empty explanation for EXCEPTION; required cancellation reason for CANCELLED.")
    export_state: ExportState = Field(default="DRAFT", description="DRAFT or EXPORTED; drafts never affect a peer.")
    recorded_at: str = Field(default=DEFAULT_CURRENT_TIME, description="ISO 8601 UTC instant when the draft was created.")
    exported_at: Optional[str] = Field(default=None, description="ISO 8601 UTC instant when the wire was exported, or null for a draft.")


class Driver(BaseModel):
    driver_id: str = Field(default="", description="Local driver identifier such as DRV-01.")
    name: str = Field(default="", description="Driver display name.")
    duty_status: DutyStatus = Field(default="OFF_DUTY", description="ON_DUTY or OFF_DUTY.")
    active: bool = Field(default=True, description="Whether the driver may be assigned at all.")
    phone: Optional[str] = Field(default=None, description="Optional driver phone, or null.")


class Vehicle(BaseModel):
    vehicle_id: str = Field(default="", description="Local vehicle identifier such as VEH-12.")
    description: str = Field(default="", description="Vehicle description.")
    temperature_capabilities: List[TemperatureControl] = Field(default_factory=list, description="Supported temperature_control values.")
    active: bool = Field(default=True, description="Whether the vehicle may be assigned.")


class Route(BaseModel):
    route_id: str = Field(default="", description="Local route identifier such as ROUTE-NORTH.")
    name: str = Field(default="", description="Route display name.")
    service_area: str = Field(default="", description="Local service-area description.")
    planned_service_date: str = Field(default="", description="Local calendar date in America/Indiana/Indianapolis that the route serves.")
    active: bool = Field(default=True, description="Whether the route may be assigned.")


class DeliveryAddress(BaseModel):
    delivery_address_id: str = Field(default="", description="Address key such as ADDR-008431-01.")
    line1: str = Field(default="", description="Street line.")
    city: str = Field(default="", description="City.")
    state: str = Field(default="", description="State code.")
    postal_code: str = Field(default="", description="Postal code.")


class CourierAccount(BaseModel):
    courier_id: str = Field(default="CRL-032", description="Courier account identity.")
    name: str = Field(default="Blue River Courier", description="Courier account name.")


class PickupLocation(BaseModel):
    pharmacy_id: str = Field(default="PHM-014", description="Pharmacy pickup location identity.")
    name: str = Field(default="Larkspur Community Pharmacy", description="Pharmacy pickup location name.")


class BlueRiverCourierState(BaseModel):
    current_time: str = Field(default=DEFAULT_CURRENT_TIME, description="Runtime-owned ISO 8601 UTC instant used as now for every tool.")
    time_zone: str = Field(default=DEFAULT_TIME_ZONE, description="IANA time zone used for every local calendar boundary.")
    courier_account: CourierAccount = Field(default_factory=CourierAccount, description="Producing courier account CRL-032.")
    pickup_location: PickupLocation = Field(default_factory=PickupLocation, description="Pharmacy pickup location PHM-014.")
    delivery_addresses: Dict[str, DeliveryAddress] = Field(default_factory=lambda: {
        "ADDR-008431-01": DeliveryAddress(delivery_address_id="ADDR-008431-01", line1="1427 Wren Street",
                                          city="Larkspur", state="IN", postal_code="46077"),
    }, description="Local delivery address reference rows keyed by delivery_address_id.")
    drivers: Dict[str, Driver] = Field(default_factory=lambda: {
        "DRV-01": Driver(driver_id="DRV-01", name="M. Alvarez", duty_status="ON_DUTY", active=True, phone=None),
        "DRV-02": Driver(driver_id="DRV-02", name="J. Whitfield", duty_status="ON_DUTY", active=True, phone=None),
        "DRV-03": Driver(driver_id="DRV-03", name="S. Chen", duty_status="OFF_DUTY", active=True, phone=None),
    }, description="Local driver reference rows keyed by driver_id.")
    vehicles: Dict[str, Vehicle] = Field(default_factory=lambda: {
        "VEH-12": Vehicle(vehicle_id="VEH-12", description="Refrigerated van",
                          temperature_capabilities=["AMBIENT", "REFRIGERATED"], active=True),
        "VEH-08": Vehicle(vehicle_id="VEH-08", description="Ambient sedan",
                          temperature_capabilities=["AMBIENT"], active=True),
        "VEH-21": Vehicle(vehicle_id="VEH-21", description="Freezer van",
                          temperature_capabilities=["FROZEN", "REFRIGERATED"], active=True),
    }, description="Local vehicle reference rows keyed by vehicle_id.")
    routes: Dict[str, Route] = Field(default_factory=lambda: {
        "ROUTE-NORTH": Route(route_id="ROUTE-NORTH", name="North Larkspur",
                             service_area="North Larkspur / Wren Street",
                             planned_service_date="2026-08-03", active=True),
        "ROUTE-SOUTH": Route(route_id="ROUTE-SOUTH", name="South Larkspur",
                             service_area="South Larkspur",
                             planned_service_date="2026-08-03", active=True),
    }, description="Local route reference rows keyed by route_id.")
    delivery_requests: Dict[str, DeliveryRequest] = Field(default_factory=dict,
                                                          description="Received delivery request versions keyed by delivery_id plus version.")
    dispatch_assignments: Dict[str, DispatchAssignment] = Field(default_factory=dict,
                                                                description="Local dispatch assignments keyed by assignment_id.")
    pickup_custody: Dict[str, PickupCustody] = Field(default_factory=dict,
                                                     description="Local pickup custody records keyed by custody_id.")
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(default_factory=dict,
                                                                    description="Delivery confirmation versions keyed by delivery_id, request version and confirmation version.")
    assignment_seq: int = Field(default=0, ge=0, description="Counter for local assignment identifiers.")
    custody_seq: int = Field(default=0, ge=0, description="Counter for local pickup custody identifiers.")


DATABASE_SCHEMA = [
    DeliveryRequest,
    DispatchAssignment,
    PickupCustody,
    DeliveryConfirmation,
    Driver,
    Vehicle,
    Route,
    DeliveryAddress,
    CourierAccount,
    PickupLocation,
    BlueRiverCourierState,
]


AUTHORING_POLICY = {
    "seed": [
        "/courier_account",
        "/pickup_location",
        "/delivery_addresses",
        "/drivers",
        "/vehicles",
        "/routes",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/time_zone",
        "/assignment_seq",
        "/custody_seq",
        "/delivery_requests",
        "/dispatch_assignments",
        "/pickup_custody",
        "/delivery_confirmations",
    ],
    "collections": {
        "/delivery_addresses": {"key": "delivery_address_id"},
        "/drivers": {"key": "driver_id"},
        "/vehicles": {"key": "vehicle_id"},
        "/routes": {"key": "route_id"},
        "/dispatch_assignments": {"key": "assignment_id", "counter": "/assignment_seq", "counter_prefix": "ASG-"},
        "/pickup_custody": {"key": "custody_id", "counter": "/custody_seq", "counter_prefix": "CUS-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for authored seed/advance states; never mutates its inputs."""
    drivers = after.get("drivers") or {}
    for key, row in drivers.items():
        if not isinstance(row, dict):
            raise ValueError(f"drivers[{key}] must be an object")
        if row.get("driver_id") != key:
            raise ValueError(f"drivers[{key}].driver_id is {row.get('driver_id')!r}; it must equal the key {key!r}")
        if row.get("duty_status") not in ("ON_DUTY", "OFF_DUTY"):
            raise ValueError(f"drivers[{key}].duty_status is {row.get('duty_status')!r}; accepted values are ON_DUTY, OFF_DUTY")

    vehicles = after.get("vehicles") or {}
    for key, row in vehicles.items():
        if not isinstance(row, dict):
            raise ValueError(f"vehicles[{key}] must be an object")
        if row.get("vehicle_id") != key:
            raise ValueError(f"vehicles[{key}].vehicle_id is {row.get('vehicle_id')!r}; it must equal the key {key!r}")
        capabilities = row.get("temperature_capabilities") or []
        unknown = [c for c in capabilities if c not in TEMPERATURE_CONTROL_VALUES]
        if unknown:
            raise ValueError(f"vehicles[{key}].temperature_capabilities contains {unknown!r}; accepted values are {TEMPERATURE_CONTROL_VALUES}")

    routes = after.get("routes") or {}
    for key, row in routes.items():
        if not isinstance(row, dict):
            raise ValueError(f"routes[{key}] must be an object")
        if row.get("route_id") != key:
            raise ValueError(f"routes[{key}].route_id is {row.get('route_id')!r}; it must equal the key {key!r}")
        try:
            _parse_calendar_date(row.get("planned_service_date"))
        except ValueError:
            raise ValueError(f"routes[{key}].planned_service_date is {row.get('planned_service_date')!r}; it must be a YYYY-MM-DD calendar date")

    addresses = after.get("delivery_addresses") or {}
    for key, row in addresses.items():
        if not isinstance(row, dict):
            raise ValueError(f"delivery_addresses[{key}] must be an object")
        if row.get("delivery_address_id") != key:
            raise ValueError(f"delivery_addresses[{key}].delivery_address_id is {row.get('delivery_address_id')!r}; it must equal the key {key!r}")

    assignments = after.get("dispatch_assignments") or {}
    for key, row in assignments.items():
        if not isinstance(row, dict):
            raise ValueError(f"dispatch_assignments[{key}] must be an object")
        if row.get("status") not in ("ASSIGNED", "PICKED_UP"):
            continue
        if row.get("driver_id") not in drivers:
            raise ValueError(f"dispatch_assignments[{key}].driver_id is {row.get('driver_id')!r}; it must reference a seeded driver")
        if row.get("vehicle_id") not in vehicles:
            raise ValueError(f"dispatch_assignments[{key}].vehicle_id is {row.get('vehicle_id')!r}; it must reference a seeded vehicle")
        if row.get("route_id") not in routes:
            raise ValueError(f"dispatch_assignments[{key}].route_id is {row.get('route_id')!r}; it must reference a seeded route")


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class BlueRiverCourier:
    """Blue River Courier dispatch-and-custody console for CRL-032."""

    def __init__(self, config: dict):
        self.config = BlueRiverCourierState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self):
        return _parse_instant(self.config.current_time)

    @staticmethod
    def _req_key(delivery_id: str, request_version: int) -> str:
        return f"{delivery_id}#{request_version}"

    @staticmethod
    def _conf_key(delivery_id: str, request_version: int, confirmation_version: int) -> str:
        return f"{delivery_id}#{request_version}#{confirmation_version}"

    def _get_request(self, delivery_id: str, request_version: int):
        return self.config.delivery_requests.get(self._req_key(delivery_id, request_version))

    def _request_versions(self, delivery_id: str) -> List[DeliveryRequest]:
        rows = [r for r in self.config.delivery_requests.values() if r.delivery_id == delivery_id]
        rows.sort(key=lambda r: r.request_version)
        return rows

    def _current_request(self, delivery_id: str):
        rows = self._request_versions(delivery_id)
        return rows[-1] if rows else None

    def _is_current_request(self, request: DeliveryRequest) -> bool:
        current = self._current_request(request.delivery_id)
        return current is not None and current.request_version == request.request_version

    def _chain(self, delivery_id: str, request_version: int) -> List[DeliveryConfirmation]:
        rows = [c for c in self.config.delivery_confirmations.values()
                if c.delivery_id == delivery_id and c.request_version == request_version]
        rows.sort(key=lambda c: c.confirmation_version)
        return rows

    def _draft_for(self, delivery_id: str, request_version: int):
        drafts = [c for c in self._chain(delivery_id, request_version) if c.export_state == "DRAFT"]
        return drafts[-1] if drafts else None

    def _exported_for(self, delivery_id: str, request_version: int) -> List[DeliveryConfirmation]:
        return [c for c in self._chain(delivery_id, request_version) if c.export_state == "EXPORTED"]

    def _current_exported_for(self, delivery_id: str, request_version: int):
        exported = self._exported_for(delivery_id, request_version)
        return exported[-1] if exported else None

    def _recorded_custody(self, delivery_id: str, request_version: int):
        rows = [c for c in self.config.pickup_custody.values()
                if c.delivery_id == delivery_id and c.request_version == request_version and c.status == "RECORDED"]
        rows.sort(key=lambda c: (c.recorded_at, c.custody_id))
        return rows[-1] if rows else None

    def _next_assignment_id(self) -> str:
        seq = self.config.assignment_seq
        taken = set(self.config.dispatch_assignments.keys())
        while True:
            seq += 1
            candidate = f"ASG-{seq:04d}"
            if candidate not in taken:
                break
        self.config.assignment_seq = seq
        return candidate

    def _next_custody_id(self) -> str:
        seq = self.config.custody_seq
        taken = set(self.config.pickup_custody.keys())
        while True:
            seq += 1
            candidate = f"CUS-{seq:04d}"
            if candidate not in taken:
                break
        self.config.custody_seq = seq
        return candidate

    def _request_wire(self, request: DeliveryRequest) -> dict:
        return {
            "delivery_id": request.delivery_id,
            "request_version": request.request_version,
            "supersedes_version": request.supersedes_version,
            "pharmacy_id": request.pharmacy_id,
            "patient_id": request.patient_id,
            "prescription_id": request.prescription_id,
            "prescription_version": request.prescription_version,
            "package_count": request.package_count,
            "temperature_control": request.temperature_control,
            "delivery_address_id": request.delivery_address_id,
            "delivery_address_line1": request.delivery_address_line1,
            "delivery_city": request.delivery_city,
            "delivery_state": request.delivery_state,
            "delivery_postal_code": request.delivery_postal_code,
            "delivery_instructions": request.delivery_instructions,
            "requested_window_start": request.requested_window_start,
            "requested_window_end": request.requested_window_end,
            "contact_phone": request.contact_phone,
            "status": request.status,
            "notes": request.notes,
        }

    def _request_row(self, request: DeliveryRequest) -> dict:
        row = self._request_wire(request)
        row["received_at"] = request.received_at
        row["is_current"] = self._is_current_request(request)
        return row

    @staticmethod
    def _assignment_row(assignment: DispatchAssignment) -> dict:
        return {
            "assignment_id": assignment.assignment_id,
            "delivery_id": assignment.delivery_id,
            "request_version": assignment.request_version,
            "route_id": assignment.route_id,
            "driver_id": assignment.driver_id,
            "vehicle_id": assignment.vehicle_id,
            "assigned_at": assignment.assigned_at,
            "stop_sequence": assignment.stop_sequence,
            "status": assignment.status,
            "cancelled_at": assignment.cancelled_at,
            "cancel_reason": assignment.cancel_reason,
        }

    @staticmethod
    def _custody_row(custody: PickupCustody) -> dict:
        return {
            "custody_id": custody.custody_id,
            "delivery_id": custody.delivery_id,
            "request_version": custody.request_version,
            "assignment_id": custody.assignment_id,
            "picked_up_at": custody.picked_up_at,
            "package_count": custody.package_count,
            "temperature_at_pickup_c": custody.temperature_at_pickup_c,
            "status": custody.status,
            "recorded_at": custody.recorded_at,
            "voided_at": custody.voided_at,
            "void_reason": custody.void_reason,
            "supersedes_custody_id": custody.supersedes_custody_id,
        }

    @staticmethod
    def _confirmation_wire(confirmation: DeliveryConfirmation) -> dict:
        return {
            "delivery_id": confirmation.delivery_id,
            "request_version": confirmation.request_version,
            "confirmation_version": confirmation.confirmation_version,
            "supersedes_confirmation_version": confirmation.supersedes_confirmation_version,
            "pharmacy_id": confirmation.pharmacy_id,
            "patient_id": confirmation.patient_id,
            "status": confirmation.status,
            "delivered_at": confirmation.delivered_at,
            "recipient_name": confirmation.recipient_name,
            "signature_captured": confirmation.signature_captured,
            "package_count": confirmation.package_count,
            "temperature_at_delivery_c": confirmation.temperature_at_delivery_c,
            "exception_code": confirmation.exception_code,
            "exception_note": confirmation.exception_note,
        }

    def _confirmation_row(self, confirmation: DeliveryConfirmation, include_current: bool = False) -> dict:
        row = self._confirmation_wire(confirmation)
        row["export_state"] = confirmation.export_state
        row["recorded_at"] = confirmation.recorded_at
        row["exported_at"] = confirmation.exported_at
        if include_current:
            current = self._current_exported_for(confirmation.delivery_id, confirmation.request_version)
            row["is_current"] = (
                confirmation.export_state == "EXPORTED"
                and current is not None
                and current.confirmation_version == confirmation.confirmation_version
            )
        return row

    @staticmethod
    def _paginate(rows: List[dict], limit, cursor):
        if not _is_int(limit) or limit < 1 or limit > 100:
            return None, _error("INVALID_LIMIT", "limit must be an integer between 1 and 100.", "limit")
        start = 0
        if cursor is not None:
            if not _is_text(cursor) or not cursor:
                return None, _error("INVALID_CURSOR", "The pagination cursor is not valid.", "cursor")
            try:
                raw = base64.urlsafe_b64decode(cursor.encode("utf-8")).decode("utf-8")
            except Exception:
                return None, _error("INVALID_CURSOR", "The pagination cursor is not valid.", "cursor")
            if not raw.startswith("o:"):
                return None, _error("INVALID_CURSOR", "The pagination cursor is not valid.", "cursor")
            try:
                start = int(raw[2:])
            except ValueError:
                return None, _error("INVALID_CURSOR", "The pagination cursor is not valid.", "cursor")
            if start < 0:
                return None, _error("INVALID_CURSOR", "The pagination cursor is not valid.", "cursor")
        page = rows[start:start + limit]
        has_more = start + limit < len(rows)
        next_cursor = None
        if has_more:
            next_cursor = base64.urlsafe_b64encode(f"o:{start + limit}".encode("utf-8")).decode("utf-8")
        return {"data": page, "next_cursor": next_cursor, "has_more": has_more}, None

    @staticmethod
    def _check_evidence(request: DeliveryRequest, status, delivered_at, recipient_name,
                        signature_captured, temperature_at_delivery_c, exception_code,
                        exception_note, earliest=None, latest=None):
        if not isinstance(signature_captured, bool):
            return _error("INVALID_SIGNATURE_FLAG", "signature_captured must be a boolean.", "signature_captured")
        if not _is_text(recipient_name):
            return _error("INVALID_RECIPIENT_NAME", "recipient_name must be a string; pass an empty string when no recipient was encountered.", "recipient_name")
        if status == "DELIVERED":
            if delivered_at is None:
                return _error("DELIVERED_AT_REQUIRED", "A DELIVERED confirmation requires delivered_at as an ISO 8601 UTC instant.", "delivered_at")
            try:
                moment = _parse_instant(delivered_at)
            except ValueError:
                return _error("INVALID_TIMESTAMP", "delivered_at must be an ISO 8601 UTC instant such as 2026-08-03T22:14:00Z.", "delivered_at")
            if earliest is not None and moment < earliest:
                return _error("DELIVERED_BEFORE_PICKUP", "delivered_at must not precede the recorded pickup time.", "delivered_at")
            if latest is not None and moment > latest:
                return _error("DELIVERED_IN_FUTURE", "delivered_at must not be after current_time.", "delivered_at")
            if not recipient_name.strip():
                return _error("RECIPIENT_NAME_REQUIRED", "A DELIVERED confirmation requires a non-empty recipient_name.", "recipient_name")
            if exception_code is not None:
                return _error("EXCEPTION_CODE_NOT_ALLOWED", "exception_code must be null for DELIVERED.", "exception_code")
            if exception_note is not None:
                return _error("EXCEPTION_NOTE_NOT_ALLOWED", "exception_note must be null for DELIVERED.", "exception_note")
        elif status == "EXCEPTION":
            if delivered_at is not None:
                return _error("EXCEPTION_HAS_DELIVERED_AT", "delivered_at must be null for EXCEPTION.", "delivered_at")
            if exception_code not in EXCEPTION_CODE_VALUES:
                return _error("INVALID_EXCEPTION_CODE", "exception_code must be one of NO_ANSWER, REFUSED, DAMAGED or WRONG_ADDRESS for EXCEPTION.", "exception_code")
            if not isinstance(exception_note, str) or not exception_note.strip():
                return _error("EXCEPTION_NOTE_REQUIRED", "A non-empty exception_note is required for EXCEPTION.", "exception_note")
            if signature_captured is not False:
                return _error("SIGNATURE_NOT_ALLOWED", "signature_captured must be false for EXCEPTION.", "signature_captured")
        elif status == "CANCELLED":
            if delivered_at is not None:
                return _error("CANCELLED_HAS_DELIVERED_AT", "delivered_at must be null for CANCELLED.", "delivered_at")
            if exception_code is not None:
                return _error("CANCELLED_HAS_EXCEPTION_CODE", "exception_code must be null for CANCELLED.", "exception_code")
            if not isinstance(exception_note, str) or not exception_note.strip():
                return _error("CANCELLATION_REASON_REQUIRED", "A non-empty exception_note stating the cancellation reason is required for CANCELLED.", "exception_note")
            if signature_captured is not False:
                return _error("SIGNATURE_NOT_ALLOWED", "signature_captured must be false for CANCELLED.", "signature_captured")
        else:
            return _error("INVALID_CONFIRMATION_STATUS", "status must be DELIVERED, EXCEPTION or CANCELLED.", "status")

        if temperature_at_delivery_c is not None and not _is_number(temperature_at_delivery_c):
            return _error("INVALID_TEMPERATURE", "temperature_at_delivery_c must be a finite decimal Celsius reading or null.", "temperature_at_delivery_c")
        if status in ("DELIVERED", "EXCEPTION") and request.temperature_control in ("REFRIGERATED", "FROZEN"):
            if temperature_at_delivery_c is None:
                return _error("TEMPERATURE_READING_REQUIRED",
                              f"A numeric temperature_at_delivery_c is required for {request.temperature_control} deliveries.",
                              "temperature_at_delivery_c")
        return None

    def _superseded_blocks_delivery(self, request: DeliveryRequest, delivered_at: str) -> bool:
        """True when a first DELIVERED confirmation is blocked by a newer request version."""
        current = self._current_request(request.delivery_id)
        if current is None or current.request_version == request.request_version:
            return False
        try:
            moment = _parse_instant(delivered_at)
            received = _parse_instant(current.received_at)
        except ValueError:
            return True
        return moment >= received

    # -- reference data -----------------------------------------------------

    @tool
    def list_reference_data(self) -> dict:
        """Return the courier account, pickup location, address catalog, drivers, vehicles, routes and closed vocabularies.

        Read-only discovery call used before dispatch: it lists every driver with its current duty status and active
        flag, every vehicle with its temperature capabilities, every route with its planned local service date, and the
        fixed temperature-control and exception-code vocabularies.

        Returns:
            dict: courier_account, pickup_location, delivery_addresses, drivers, vehicles, routes,
            temperature_control_values, exception_codes and time_zone. No state changes.
        """
        drivers = [self.config.drivers[key] for key in sorted(self.config.drivers.keys())]
        vehicles = [self.config.vehicles[key] for key in sorted(self.config.vehicles.keys())]
        routes = [self.config.routes[key] for key in sorted(self.config.routes.keys())]
        addresses = [self.config.delivery_addresses[key] for key in sorted(self.config.delivery_addresses.keys())]
        return {
            "courier_account": {
                "courier_id": self.config.courier_account.courier_id,
                "name": self.config.courier_account.name,
            },
            "pickup_location": {
                "pharmacy_id": self.config.pickup_location.pharmacy_id,
                "name": self.config.pickup_location.name,
            },
            "delivery_addresses": [
                {
                    "delivery_address_id": row.delivery_address_id,
                    "line1": row.line1,
                    "city": row.city,
                    "state": row.state,
                    "postal_code": row.postal_code,
                }
                for row in addresses
            ],
            "drivers": [
                {
                    "driver_id": row.driver_id,
                    "name": row.name,
                    "duty_status": row.duty_status,
                    "active": row.active,
                    "phone": row.phone,
                }
                for row in drivers
            ],
            "vehicles": [
                {
                    "vehicle_id": row.vehicle_id,
                    "description": row.description,
                    "temperature_capabilities": list(row.temperature_capabilities),
                    "active": row.active,
                }
                for row in vehicles
            ],
            "routes": [
                {
                    "route_id": row.route_id,
                    "name": row.name,
                    "service_area": row.service_area,
                    "planned_service_date": row.planned_service_date,
                    "active": row.active,
                }
                for row in routes
            ],
            "temperature_control_values": list(TEMPERATURE_CONTROL_VALUES),
            "exception_codes": list(EXCEPTION_CODE_VALUES),
            "time_zone": self.config.time_zone,
        }

    @tool
    def set_driver_duty_status(self, driver_id: str, duty_status: Literal["ON_DUTY", "OFF_DUTY"]) -> dict:
        """Change a driver's ON_DUTY or OFF_DUTY status so dispatch uses current eligibility.

        Args:
            driver_id: Driver identifier from list_reference_data.
            duty_status: ON_DUTY or OFF_DUTY. OFF_DUTY is refused while the driver holds an ASSIGNED or
                PICKED_UP assignment.

        Returns:
            dict: The updated driver with driver_id, name, duty_status, active and phone, or an error envelope with
            code DRIVER_HAS_ACTIVE_ASSIGNMENT when the driver still holds an active assignment.
        """
        if not _is_text(driver_id) or not driver_id.strip():
            return _error("INVALID_DRIVER_ID", "driver_id must be a non-empty identifier from list_reference_data.", "driver_id")
        if duty_status not in ("ON_DUTY", "OFF_DUTY"):
            return _error("INVALID_DUTY_STATUS", "duty_status must be ON_DUTY or OFF_DUTY.", "duty_status")
        driver = self.config.drivers.get(driver_id)
        if driver is None:
            return _error("DRIVER_NOT_FOUND", f"No driver {driver_id} exists in the reference catalog.", "driver_id")
        if driver.duty_status == duty_status:
            return {
                "driver_id": driver.driver_id,
                "name": driver.name,
                "duty_status": driver.duty_status,
                "active": driver.active,
                "phone": driver.phone,
            }
        if duty_status == "OFF_DUTY":
            for assignment in self.config.dispatch_assignments.values():
                if assignment.driver_id == driver_id and assignment.status in ("ASSIGNED", "PICKED_UP"):
                    return _error("DRIVER_HAS_ACTIVE_ASSIGNMENT",
                                  f"Driver {driver_id} still holds active assignment {assignment.assignment_id} "
                                  f"({assignment.status}); cancel or complete it before setting OFF_DUTY.",
                                  "duty_status")
        driver.duty_status = duty_status
        return {
            "driver_id": driver.driver_id,
            "name": driver.name,
            "duty_status": driver.duty_status,
            "active": driver.active,
            "phone": driver.phone,
        }

    @tool
    def set_route_service_date(self, route_id: str, planned_service_date: str) -> dict:
        """Set a route's planned local service date so dispatch can match a delivery window's local date.

        Args:
            route_id: Route identifier from list_reference_data.
            planned_service_date: Calendar date in YYYY-MM-DD interpreted in America/Indiana/Indianapolis.

        Returns:
            dict: The updated route with route_id, name, service_area, planned_service_date and active, or an error
            envelope with code ROUTE_HAS_ACTIVE_ASSIGNMENT while the route holds an active assignment.
        """
        if not _is_text(route_id) or not route_id.strip():
            return _error("INVALID_ROUTE_ID", "route_id must be a non-empty identifier from list_reference_data.", "route_id")
        try:
            _parse_calendar_date(planned_service_date)
        except ValueError:
            return _error("INVALID_SERVICE_DATE", "planned_service_date must be a YYYY-MM-DD calendar date.", "planned_service_date")
        route = self.config.routes.get(route_id)
        if route is None:
            return _error("ROUTE_NOT_FOUND", f"No route {route_id} exists in the reference catalog.", "route_id")
        if route.planned_service_date == planned_service_date:
            return {
                "route_id": route.route_id,
                "name": route.name,
                "service_area": route.service_area,
                "planned_service_date": route.planned_service_date,
                "active": route.active,
            }
        for assignment in self.config.dispatch_assignments.values():
            if assignment.route_id == route_id and assignment.status in ("ASSIGNED", "PICKED_UP"):
                return _error("ROUTE_HAS_ACTIVE_ASSIGNMENT",
                              f"Route {route_id} still holds active assignment {assignment.assignment_id} "
                              f"({assignment.status}); its service date cannot change.",
                              "planned_service_date")
        route.planned_service_date = planned_service_date.strip()
        return {
            "route_id": route.route_id,
            "name": route.name,
            "service_area": route.service_area,
            "planned_service_date": route.planned_service_date,
            "active": route.active,
        }

    # -- delivery request intake -------------------------------------------

    @tool
    def import_delivery_request(self, delivery_id: str, request_version: int, supersedes_version: Optional[int],
                                pharmacy_id: str, patient_id: str, prescription_id: str,
                                prescription_version: int, package_count: int,
                                temperature_control: Literal["AMBIENT", "REFRIGERATED", "FROZEN"],
                                delivery_address_id: str, delivery_address_line1: str, delivery_city: str,
                                delivery_state: str, delivery_postal_code: str,
                                delivery_instructions: Optional[str], requested_window_start: str,
                                requested_window_end: str, contact_phone: str,
                                status: Literal["REQUESTED", "CANCELLED"], notes: Optional[str]) -> dict:
        """Receive one versioned delivery request wire from Larkspur Community Pharmacy and store it verbatim.

        Accepts only the declared wire keys. pharmacy_id must be PHM-014; a first version must be 1 with
        supersedes_version null, and a later version must be higher than every stored version and name the prior
        current request_version. Any ASSIGNED assignment for the superseded version is cancelled with reason
        SUPERSEDED_BY_REQUEST; a PICKED_UP assignment stays tied to the version actually picked up.

        Args:
            delivery_id: Stable pharmacy delivery identity.
            request_version: Request version starting at 1.
            supersedes_version: Null only for version 1; later versions name the prior current request_version.
            pharmacy_id: Must be PHM-014.
            patient_id: Pseudonymous patient identifier.
            prescription_id: Pharmacy prescription identity cited by the request.
            prescription_version: Exact prescription version cited by the request.
            package_count: Integer package count of at least 1.
            temperature_control: AMBIENT, REFRIGERATED or FROZEN.
            delivery_address_id: Address key supplied by the pharmacy.
            delivery_address_line1: Authoritative street line.
            delivery_city: Authoritative city.
            delivery_state: Authoritative state code.
            delivery_postal_code: Authoritative postal code.
            delivery_instructions: Instruction string, or null when there is no instruction.
            requested_window_start: ISO 8601 UTC window start.
            requested_window_end: ISO 8601 UTC window end, after the start.
            contact_phone: Contact phone supplied by the pharmacy.
            status: REQUESTED, or CANCELLED which is terminal for that version.
            notes: Pharmacy note, or null when there is no note.

        Returns:
            dict: The stored request with every wire field plus received_at and is_current, or an error envelope such
            as DUPLICATE_IMPORT or VERSION_CONFLICT with no write.
        """
        if not _is_text(delivery_id) or not delivery_id.strip():
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if not _is_int(request_version) or request_version < 1:
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        if supersedes_version is not None and (not _is_int(supersedes_version) or supersedes_version < 1):
            return _error("INVALID_SUPERSEDES_VERSION", "supersedes_version must be null or an integer of at least 1.", "supersedes_version")
        for name, value in (("pharmacy_id", pharmacy_id), ("patient_id", patient_id),
                            ("prescription_id", prescription_id), ("delivery_address_id", delivery_address_id),
                            ("delivery_address_line1", delivery_address_line1), ("delivery_city", delivery_city),
                            ("delivery_state", delivery_state), ("delivery_postal_code", delivery_postal_code),
                            ("contact_phone", contact_phone)):
            if not _is_text(value) or not value.strip():
                return _error("INVALID_" + name.upper(), f"{name} must be a non-empty string.", name)
        if pharmacy_id.strip() != "PHM-014":
            return _error("INVALID_PHARMACY_ID", f"pharmacy_id must be PHM-014; received {pharmacy_id!r}.", "pharmacy_id")
        if not _is_int(prescription_version) or prescription_version < 1:
            return _error("INVALID_PRESCRIPTION_VERSION", "prescription_version must be an integer of at least 1.", "prescription_version")
        if not _is_int(package_count) or package_count < 1:
            return _error("INVALID_PACKAGE_COUNT", "package_count must be an integer of at least 1.", "package_count")
        if temperature_control not in TEMPERATURE_CONTROL_VALUES:
            return _error("INVALID_TEMPERATURE_CONTROL", "temperature_control must be AMBIENT, REFRIGERATED or FROZEN.", "temperature_control")
        if delivery_instructions is not None and not _is_text(delivery_instructions):
            return _error("INVALID_DELIVERY_INSTRUCTIONS", "delivery_instructions must be a string or null.", "delivery_instructions")
        if notes is not None and not _is_text(notes):
            return _error("INVALID_NOTES", "notes must be a string or null.", "notes")
        if status not in ("REQUESTED", "CANCELLED"):
            return _error("INVALID_STATUS", "status must be REQUESTED or CANCELLED.", "status")
        try:
            window_start = _parse_instant(requested_window_start)
            window_end = _parse_instant(requested_window_end)
        except ValueError:
            return _error("INVALID_TIMESTAMP", "requested_window_start and requested_window_end must be ISO 8601 UTC instants.", "requested_window_start")
        if window_end <= window_start:
            return _error("INVALID_REQUEST_WINDOW", "requested_window_end must be after requested_window_start.", "requested_window_end")

        incoming = {
            "delivery_id": delivery_id,
            "request_version": request_version,
            "supersedes_version": supersedes_version,
            "pharmacy_id": pharmacy_id,
            "patient_id": patient_id,
            "prescription_id": prescription_id,
            "prescription_version": prescription_version,
            "package_count": package_count,
            "temperature_control": temperature_control,
            "delivery_address_id": delivery_address_id,
            "delivery_address_line1": delivery_address_line1,
            "delivery_city": delivery_city,
            "delivery_state": delivery_state,
            "delivery_postal_code": delivery_postal_code,
            "delivery_instructions": delivery_instructions,
            "requested_window_start": requested_window_start,
            "requested_window_end": requested_window_end,
            "contact_phone": contact_phone,
            "status": status,
            "notes": notes,
        }

        existing = self._request_versions(delivery_id)
        prior = existing[-1] if existing else None
        same = self._get_request(delivery_id, request_version)
        if same is not None:
            stored = {key: getattr(same, key) for key in incoming}
            if stored == incoming:
                return _error("DUPLICATE_IMPORT",
                              f"Delivery request {delivery_id} version {request_version} is already stored with identical values.",
                              "request_version")
            return _error("VERSION_CONFLICT",
                          f"Delivery request {delivery_id} version {request_version} is already stored with different values.",
                          "request_version")
        if prior is not None and request_version < prior.request_version:
            return _error("VERSION_CONFLICT",
                          f"Delivery request {delivery_id} already stores version {prior.request_version}; "
                          f"version {request_version} is stale.",
                          "request_version")
        if prior is None:
            if request_version != 1:
                return _error("INVALID_REQUEST_VERSION",
                              f"The first request version for delivery {delivery_id} must be 1.", "request_version")
            if supersedes_version is not None:
                return _error("INVALID_SUPERSEDES_VERSION",
                              "supersedes_version must be null for request version 1.", "supersedes_version")
        else:
            if supersedes_version != prior.request_version:
                return _error("INVALID_SUPERSEDES_VERSION",
                              f"supersedes_version must be {prior.request_version} for request version "
                              f"{request_version} of delivery {delivery_id}.", "supersedes_version")

        record = DeliveryRequest(
            delivery_id=delivery_id,
            request_version=request_version,
            supersedes_version=supersedes_version,
            pharmacy_id=pharmacy_id,
            patient_id=patient_id,
            prescription_id=prescription_id,
            prescription_version=prescription_version,
            package_count=package_count,
            temperature_control=temperature_control,
            delivery_address_id=delivery_address_id,
            delivery_address_line1=delivery_address_line1,
            delivery_city=delivery_city,
            delivery_state=delivery_state,
            delivery_postal_code=delivery_postal_code,
            delivery_instructions=delivery_instructions,
            requested_window_start=requested_window_start,
            requested_window_end=requested_window_end,
            contact_phone=contact_phone,
            status=status,
            notes=notes,
            received_at=self.config.current_time,
        )
        cancelled = []
        if prior is not None:
            for assignment in self.config.dispatch_assignments.values():
                if (assignment.delivery_id == delivery_id
                        and assignment.request_version == prior.request_version
                        and assignment.status == "ASSIGNED"):
                    cancelled.append(assignment.assignment_id)

        self.config.delivery_requests[self._req_key(delivery_id, request_version)] = record
        for assignment_id in cancelled:
            assignment = self.config.dispatch_assignments[assignment_id]
            assignment.status = "CANCELLED"
            assignment.cancelled_at = self.config.current_time
            assignment.cancel_reason = "SUPERSEDED_BY_REQUEST"
        return self._request_row(record)

    @tool
    def list_delivery_requests(self, delivery_id: Optional[str] = None, request_version: Optional[int] = None,
                               status: Optional[Literal["REQUESTED", "CANCELLED"]] = None,
                               patient_id: Optional[str] = None,
                               requested_window_start_from: Optional[str] = None,
                               requested_window_start_to: Optional[str] = None,
                               limit: int = 50, cursor: Optional[str] = None) -> dict:
        """List every received delivery request version, including superseded and cancelled versions.

        Args:
            delivery_id: Exact delivery identity filter.
            request_version: Exact request version filter.
            status: REQUESTED or CANCELLED filter.
            patient_id: Exact pseudonymous patient identifier filter.
            requested_window_start_from: Inclusive ISO 8601 UTC lower bound on requested_window_start.
            requested_window_start_to: Inclusive ISO 8601 UTC upper bound on requested_window_start.
            limit: Page size, default 50, maximum 100.
            cursor: Opaque cursor from a prior page.

        Returns:
            dict: data rows holding every wire field plus received_at and is_current, with next_cursor and has_more,
            or an error envelope with code INVALID_CURSOR or INVALID_LIMIT.
        """
        if delivery_id is not None and (not _is_text(delivery_id) or not delivery_id.strip()):
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if request_version is not None and (not _is_int(request_version) or request_version < 1):
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        if status is not None and status not in ("REQUESTED", "CANCELLED"):
            return _error("INVALID_STATUS", "status must be REQUESTED or CANCELLED.", "status")
        if patient_id is not None and (not _is_text(patient_id) or not patient_id.strip()):
            return _error("INVALID_PATIENT_ID", "patient_id must be a non-empty string.", "patient_id")
        lower = upper = None
        if requested_window_start_from is not None:
            try:
                lower = _parse_instant(requested_window_start_from)
            except ValueError:
                return _error("INVALID_TIMESTAMP", "requested_window_start_from must be an ISO 8601 UTC instant.", "requested_window_start_from")
        if requested_window_start_to is not None:
            try:
                upper = _parse_instant(requested_window_start_to)
            except ValueError:
                return _error("INVALID_TIMESTAMP", "requested_window_start_to must be an ISO 8601 UTC instant.", "requested_window_start_to")

        rows = []
        for request in self.config.delivery_requests.values():
            if delivery_id is not None and request.delivery_id != delivery_id:
                continue
            if request_version is not None and request.request_version != request_version:
                continue
            if status is not None and request.status != status:
                continue
            if patient_id is not None and request.patient_id != patient_id:
                continue
            if lower is not None or upper is not None:
                try:
                    moment = _parse_instant(request.requested_window_start)
                except ValueError:
                    continue
                if lower is not None and moment < lower:
                    continue
                if upper is not None and moment > upper:
                    continue
            rows.append(self._request_row(request))
        rows.sort(key=lambda row: (row["delivery_id"], row["request_version"]))
        payload, error = self._paginate(rows, limit, cursor)
        return error if error is not None else payload

    # -- dispatch assignment ------------------------------------------------

    @tool
    def create_dispatch_assignment(self, delivery_id: str, request_version: int, route_id: str, driver_id: str,
                                   vehicle_id: str, stop_sequence: Optional[int]) -> dict:
        """Assign one current, dispatchable delivery request version to a route, driver and vehicle.

        The request version must be the highest stored version for its delivery_id, status REQUESTED, and its
        requested_window_end must still be after current_time. The route must be active and planned for the local
        service date of requested_window_start in America/Indiana/Indianapolis, the driver active and ON_DUTY, and the
        vehicle active with a matching temperature capability.

        Args:
            delivery_id: Delivery identity from list_delivery_requests.
            request_version: Exact current request version to dispatch.
            route_id: Route identifier from list_reference_data.
            driver_id: Driver identifier from list_reference_data.
            vehicle_id: Vehicle identifier from list_reference_data.
            stop_sequence: Optional stop number of at least 1, or null when no stop sequence is assigned.

        Returns:
            dict: The ASSIGNED assignment with assignment_id, assigned_at and status, or an error envelope such as
            REQUEST_WINDOW_ENDED, ASSIGNMENT_ALREADY_ACTIVE, ROUTE_DATE_MISMATCH or VEHICLE_TEMPERATURE_MISMATCH.
        """
        if not _is_text(delivery_id) or not delivery_id.strip():
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if not _is_int(request_version) or request_version < 1:
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        for name, value in (("route_id", route_id), ("driver_id", driver_id), ("vehicle_id", vehicle_id)):
            if not _is_text(value) or not value.strip():
                return _error("INVALID_" + name.upper(), f"{name} must be a non-empty identifier from list_reference_data.", name)
        if stop_sequence is not None and (not _is_int(stop_sequence) or stop_sequence < 1):
            return _error("INVALID_STOP_SEQUENCE", "stop_sequence must be null or an integer of at least 1.", "stop_sequence")

        request = self._get_request(delivery_id, request_version)
        if request is None:
            return _error("DELIVERY_REQUEST_NOT_FOUND",
                          f"No stored delivery request {delivery_id} version {request_version}.", "delivery_id")
        current = self._current_request(delivery_id)
        if current is None or current.request_version != request_version:
            return _error("REQUEST_VERSION_SUPERSEDED",
                          f"Delivery {delivery_id} version {request_version} is not current; current version is "
                          f"{current.request_version if current is not None else 'none'}.", "request_version")
        if request.status != "REQUESTED":
            return _error("REQUEST_NOT_DISPATCHABLE",
                          f"Delivery {delivery_id} version {request_version} has status {request.status} and is not dispatchable.",
                          "delivery_id")
        try:
            window_end = _parse_instant(request.requested_window_end)
        except ValueError:
            return _error("INVALID_REQUEST_WINDOW", "The stored request window is not a valid ISO 8601 instant.", "requested_window_end")
        if window_end <= self._now():
            return _error("REQUEST_WINDOW_ENDED",
                          f"The requested window ended at {request.requested_window_end}, before current_time "
                          f"{self.config.current_time}; the request can no longer be assigned.", "delivery_id")
        for assignment in self.config.dispatch_assignments.values():
            if (assignment.delivery_id == delivery_id and assignment.request_version == request_version
                    and assignment.status in ("ASSIGNED", "PICKED_UP")):
                return _error("ASSIGNMENT_ALREADY_ACTIVE",
                              f"Assignment {assignment.assignment_id} already covers request {delivery_id} version "
                              f"{request_version} with status {assignment.status}.", "request_version")

        route = self.config.routes.get(route_id)
        if route is None:
            return _error("ROUTE_NOT_FOUND", f"No route {route_id} exists in the reference catalog.", "route_id")
        if not route.active:
            return _error("ROUTE_INACTIVE", f"Route {route_id} is inactive and cannot be assigned.", "route_id")
        try:
            service_date = _local_date(request.requested_window_start, self.config.time_zone)
        except ValueError:
            return _error("INVALID_REQUEST_WINDOW", "The stored request window is not a valid ISO 8601 instant.", "requested_window_start")
        if route.planned_service_date != service_date:
            return _error("ROUTE_DATE_MISMATCH",
                          f"Route {route_id} is planned for {route.planned_service_date} but the requested window falls on "
                          f"{service_date} in {self.config.time_zone}.", "route_id")

        driver = self.config.drivers.get(driver_id)
        if driver is None:
            return _error("DRIVER_NOT_FOUND", f"No driver {driver_id} exists in the reference catalog.", "driver_id")
        if not driver.active:
            return _error("DRIVER_INACTIVE", f"Driver {driver_id} is inactive and cannot be assigned.", "driver_id")
        if driver.duty_status != "ON_DUTY":
            return _error("DRIVER_OFF_DUTY",
                          f"Driver {driver_id} is {driver.duty_status} and cannot be assigned.", "driver_id")

        vehicle = self.config.vehicles.get(vehicle_id)
        if vehicle is None:
            return _error("VEHICLE_NOT_FOUND", f"No vehicle {vehicle_id} exists in the reference catalog.", "vehicle_id")
        if not vehicle.active:
            return _error("VEHICLE_INACTIVE", f"Vehicle {vehicle_id} is inactive and cannot be assigned.", "vehicle_id")
        if request.temperature_control not in vehicle.temperature_capabilities:
            return _error("VEHICLE_TEMPERATURE_MISMATCH",
                          f"Vehicle {vehicle_id} supports {list(vehicle.temperature_capabilities)} and cannot carry a "
                          f"{request.temperature_control} delivery.", "vehicle_id")

        assignment_id = self._next_assignment_id()
        assignment = DispatchAssignment(
            assignment_id=assignment_id,
            delivery_id=delivery_id,
            request_version=request_version,
            route_id=route_id,
            driver_id=driver_id,
            vehicle_id=vehicle_id,
            assigned_at=self.config.current_time,
            stop_sequence=stop_sequence,
            status="ASSIGNED",
            cancelled_at=None,
            cancel_reason=None,
        )
        self.config.dispatch_assignments[assignment_id] = assignment
        return self._assignment_row(assignment)

    @tool
    def cancel_dispatch_assignment(self, assignment_id: str, cancel_reason: str) -> dict:
        """Cancel a local dispatch assignment before pickup so the request can be reassigned.

        Args:
            assignment_id: ASSIGNED assignment identifier from create_dispatch_assignment.
            cancel_reason: Non-empty local cancellation reason.

        Returns:
            dict: The cancelled assignment with status CANCELLED, cancelled_at and cancel_reason, or an error envelope
            with code PICKUP_ALREADY_RECORDED or ASSIGNMENT_NOT_CANCELLABLE. The pharmacy request is unchanged.
        """
        if not _is_text(assignment_id) or not assignment_id.strip():
            return _error("INVALID_ASSIGNMENT_ID", "assignment_id must be a non-empty identifier from list_dispatch_assignments.", "assignment_id")
        if not _is_text(cancel_reason) or not cancel_reason.strip():
            return _error("INVALID_CANCEL_REASON", "cancel_reason must be a non-empty string.", "cancel_reason")
        assignment = self.config.dispatch_assignments.get(assignment_id)
        if assignment is None:
            return _error("ASSIGNMENT_NOT_FOUND", f"No assignment {assignment_id} exists.", "assignment_id")
        if assignment.status != "ASSIGNED":
            if assignment.status == "PICKED_UP":
                return _error("PICKUP_ALREADY_RECORDED",
                              f"Assignment {assignment_id} is PICKED_UP and cannot be cancelled after pickup custody exists.",
                              "assignment_id")
            return _error("ASSIGNMENT_NOT_CANCELLABLE",
                          f"Assignment {assignment_id} has status {assignment.status} and cannot be cancelled.",
                          "assignment_id")
        if self._recorded_custody(assignment.delivery_id, assignment.request_version) is not None:
            return _error("PICKUP_ALREADY_RECORDED",
                          f"A recorded pickup custody exists for delivery {assignment.delivery_id} version "
                          f"{assignment.request_version}; void or correct it before cancelling the assignment.",
                          "assignment_id")
        assignment.status = "CANCELLED"
        assignment.cancelled_at = self.config.current_time
        assignment.cancel_reason = cancel_reason
        return self._assignment_row(assignment)

    @tool
    def list_dispatch_assignments(self, delivery_id: Optional[str] = None, request_version: Optional[int] = None,
                                  status: Optional[Literal["ASSIGNED", "PICKED_UP", "COMPLETED", "CANCELLED"]] = None,
                                  route_id: Optional[str] = None, driver_id: Optional[str] = None,
                                  limit: int = 50, cursor: Optional[str] = None) -> dict:
        """List local dispatch assignment history, including cancelled and completed records.

        Args:
            delivery_id: Exact delivery identity filter.
            request_version: Exact request version filter.
            status: ASSIGNED, PICKED_UP, COMPLETED or CANCELLED filter.
            route_id: Exact route identifier filter.
            driver_id: Exact driver identifier filter.
            limit: Page size, default 50, maximum 100.
            cursor: Opaque cursor from a prior page.

        Returns:
            dict: data rows holding every assignment field ordered by assigned_at then assignment_id, with
            next_cursor and has_more, or an error envelope with code INVALID_CURSOR or INVALID_LIMIT.
        """
        if delivery_id is not None and (not _is_text(delivery_id) or not delivery_id.strip()):
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if request_version is not None and (not _is_int(request_version) or request_version < 1):
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        if status is not None and status not in ("ASSIGNED", "PICKED_UP", "COMPLETED", "CANCELLED"):
            return _error("INVALID_STATUS", "status must be ASSIGNED, PICKED_UP, COMPLETED or CANCELLED.", "status")
        if route_id is not None and (not _is_text(route_id) or not route_id.strip()):
            return _error("INVALID_ROUTE_ID", "route_id must be a non-empty identifier.", "route_id")
        if driver_id is not None and (not _is_text(driver_id) or not driver_id.strip()):
            return _error("INVALID_DRIVER_ID", "driver_id must be a non-empty identifier.", "driver_id")

        rows = []
        for assignment in self.config.dispatch_assignments.values():
            if delivery_id is not None and assignment.delivery_id != delivery_id:
                continue
            if request_version is not None and assignment.request_version != request_version:
                continue
            if status is not None and assignment.status != status:
                continue
            if route_id is not None and assignment.route_id != route_id:
                continue
            if driver_id is not None and assignment.driver_id != driver_id:
                continue
            rows.append(self._assignment_row(assignment))
        rows.sort(key=lambda row: (row["assigned_at"], row["assignment_id"]))
        payload, error = self._paginate(rows, limit, cursor)
        return error if error is not None else payload

    # -- pickup custody -----------------------------------------------------

    @tool
    def record_pickup_custody(self, assignment_id: str, picked_up_at: str, package_count: int,
                              temperature_at_pickup_c: Optional[float]) -> dict:
        """Record the custody handoff from PHM-014 to CRL-032 for an ASSIGNED request version.

        The assignment must be ASSIGNED and its request version must still be current and REQUESTED, with no other
        recorded custody for that version. picked_up_at must be at or after assigned_at and not after current_time,
        and package_count must equal the request package count.

        Args:
            assignment_id: ASSIGNED assignment identifier from create_dispatch_assignment.
            picked_up_at: ISO 8601 UTC pickup instant at the pharmacy.
            package_count: Package count at pickup; must equal the request package_count.
            temperature_at_pickup_c: Optional decimal Celsius reading, or null when none was taken.

        Returns:
            dict: The RECORDED custody row with custody_id, recorded_at and status, or an error envelope such as
            PACKAGE_COUNT_MISMATCH or PICKUP_ALREADY_RECORDED. The assignment becomes PICKED_UP; no confirmation exists.
        """
        if not _is_text(assignment_id) or not assignment_id.strip():
            return _error("INVALID_ASSIGNMENT_ID", "assignment_id must be a non-empty identifier from list_dispatch_assignments.", "assignment_id")
        try:
            pickup_moment = _parse_instant(picked_up_at)
        except ValueError:
            return _error("INVALID_TIMESTAMP", "picked_up_at must be an ISO 8601 UTC instant.", "picked_up_at")
        if not _is_int(package_count) or package_count < 1:
            return _error("INVALID_PACKAGE_COUNT", "package_count must be an integer of at least 1.", "package_count")
        if temperature_at_pickup_c is not None and not _is_number(temperature_at_pickup_c):
            return _error("INVALID_TEMPERATURE", "temperature_at_pickup_c must be a finite decimal Celsius reading or null.", "temperature_at_pickup_c")

        assignment = self.config.dispatch_assignments.get(assignment_id)
        if assignment is None:
            return _error("ASSIGNMENT_NOT_FOUND", f"No assignment {assignment_id} exists.", "assignment_id")
        if assignment.status != "ASSIGNED":
            if assignment.status == "PICKED_UP":
                return _error("PICKUP_ALREADY_RECORDED",
                              f"Assignment {assignment_id} is already PICKED_UP.", "assignment_id")
            return _error("ASSIGNMENT_NOT_ACTIVE",
                          f"Assignment {assignment_id} has status {assignment.status} and cannot take custody.",
                          "assignment_id")
        request = self._get_request(assignment.delivery_id, assignment.request_version)
        if request is None:
            return _error("DELIVERY_REQUEST_NOT_FOUND",
                          f"No stored delivery request for assignment {assignment_id}.", "assignment_id")
        if not self._is_current_request(request):
            return _error("REQUEST_VERSION_SUPERSEDED",
                          f"Delivery {request.delivery_id} version {request.request_version} is no longer current.",
                          "assignment_id")
        if request.status != "REQUESTED":
            return _error("REQUEST_NOT_DISPATCHABLE",
                          f"Delivery {request.delivery_id} version {request.request_version} has status "
                          f"{request.status} and is not dispatchable.", "assignment_id")
        if self._recorded_custody(request.delivery_id, request.request_version) is not None:
            return _error("PICKUP_ALREADY_RECORDED",
                          f"A recorded pickup custody already exists for delivery {request.delivery_id} version "
                          f"{request.request_version}.", "assignment_id")
        try:
            assigned_moment = _parse_instant(assignment.assigned_at)
        except ValueError:
            return _error("INVALID_TIMESTAMP", "The stored assignment time is not a valid instant.", "assignment_id")
        if pickup_moment < assigned_moment:
            return _error("PICKUP_BEFORE_ASSIGNMENT",
                          f"picked_up_at {picked_up_at} precedes assigned_at {assignment.assigned_at}.", "picked_up_at")
        if pickup_moment > self._now():
            return _error("PICKUP_IN_FUTURE",
                          f"picked_up_at {picked_up_at} is after current_time {self.config.current_time}.", "picked_up_at")
        if package_count != request.package_count:
            return _error("PACKAGE_COUNT_MISMATCH",
                          f"Pickup package_count {package_count} must equal the request package_count "
                          f"{request.package_count}.", "package_count")

        custody_id = self._next_custody_id()
        custody = PickupCustody(
            custody_id=custody_id,
            delivery_id=request.delivery_id,
            request_version=request.request_version,
            assignment_id=assignment_id,
            picked_up_at=picked_up_at,
            package_count=package_count,
            temperature_at_pickup_c=temperature_at_pickup_c,
            status="RECORDED",
            recorded_at=self.config.current_time,
            voided_at=None,
            void_reason=None,
            supersedes_custody_id=None,
        )
        self.config.pickup_custody[custody_id] = custody
        assignment.status = "PICKED_UP"
        return self._custody_row(custody)

    @tool
    def correct_pickup_custody(self, custody_id: str, picked_up_at: str, package_count: int,
                               temperature_at_pickup_c: Optional[float], correction_reason: str) -> dict:
        """Correct a recorded pickup's time, package count or temperature, voiding the prior record into audit.

        Allowed only while no confirmation draft or exported confirmation exists for the exact delivery and request
        version. The prior custody is voided with the supplied reason and a replacement RECORDED custody links to it
        through supersedes_custody_id; the assignment stays PICKED_UP.

        Args:
            custody_id: Current RECORDED custody identifier from list_pickup_custody.
            picked_up_at: Corrected ISO 8601 UTC pickup instant, at or after assigned_at and not after current_time.
            package_count: Corrected package count; must equal the request package_count.
            temperature_at_pickup_c: Corrected decimal Celsius reading, or null when none was taken.
            correction_reason: Non-empty reason recorded on the voided prior custody.

        Returns:
            dict: The replacement RECORDED custody row with its new custody_id and supersedes_custody_id, or an error
            envelope such as CONFIRMATION_DRAFT_EXISTS or CONFIRMATION_ALREADY_EXPORTED.
        """
        if not _is_text(custody_id) or not custody_id.strip():
            return _error("INVALID_CUSTODY_ID", "custody_id must be a non-empty identifier from list_pickup_custody.", "custody_id")
        if not _is_text(correction_reason) or not correction_reason.strip():
            return _error("INVALID_CORRECTION_REASON", "correction_reason must be a non-empty string.", "correction_reason")
        try:
            pickup_moment = _parse_instant(picked_up_at)
        except ValueError:
            return _error("INVALID_TIMESTAMP", "picked_up_at must be an ISO 8601 UTC instant.", "picked_up_at")
        if not _is_int(package_count) or package_count < 1:
            return _error("INVALID_PACKAGE_COUNT", "package_count must be an integer of at least 1.", "package_count")
        if temperature_at_pickup_c is not None and not _is_number(temperature_at_pickup_c):
            return _error("INVALID_TEMPERATURE", "temperature_at_pickup_c must be a finite decimal Celsius reading or null.", "temperature_at_pickup_c")

        custody = self.config.pickup_custody.get(custody_id)
        if custody is None:
            return _error("CUSTODY_NOT_FOUND", f"No pickup custody {custody_id} exists.", "custody_id")
        if custody.status != "RECORDED":
            return _error("CUSTODY_NOT_RECORDED",
                          f"Pickup custody {custody_id} has status {custody.status} and cannot be corrected.", "custody_id")
        chain = self._chain(custody.delivery_id, custody.request_version)
        if any(row.export_state == "DRAFT" for row in chain):
            return _error("CONFIRMATION_DRAFT_EXISTS",
                          f"Discard the existing confirmation draft for delivery {custody.delivery_id} version "
                          f"{custody.request_version} before correcting pickup custody.", "custody_id")
        if any(row.export_state == "EXPORTED" for row in chain):
            return _error("CONFIRMATION_ALREADY_EXPORTED",
                          f"A delivery confirmation has already been exported for delivery {custody.delivery_id} "
                          f"version {custody.request_version}; export a new confirmation version instead.",
                          "custody_id")
        request = self._get_request(custody.delivery_id, custody.request_version)
        if request is None:
            return _error("DELIVERY_REQUEST_NOT_FOUND",
                          f"No stored delivery request {custody.delivery_id} version {custody.request_version}.",
                          "custody_id")
        assignment = self.config.dispatch_assignments.get(custody.assignment_id)
        if assignment is None:
            return _error("ASSIGNMENT_NOT_FOUND",
                          f"No assignment {custody.assignment_id} exists for this custody record.", "custody_id")
        try:
            assigned_moment = _parse_instant(assignment.assigned_at)
        except ValueError:
            return _error("INVALID_TIMESTAMP", "The stored assignment time is not a valid instant.", "custody_id")
        if pickup_moment < assigned_moment:
            return _error("PICKUP_BEFORE_ASSIGNMENT",
                          f"picked_up_at {picked_up_at} precedes assigned_at {assignment.assigned_at}.", "picked_up_at")
        if pickup_moment > self._now():
            return _error("PICKUP_IN_FUTURE",
                          f"picked_up_at {picked_up_at} is after current_time {self.config.current_time}.", "picked_up_at")
        if package_count != request.package_count:
            return _error("PACKAGE_COUNT_MISMATCH",
                          f"Pickup package_count {package_count} must equal the request package_count "
                          f"{request.package_count}.", "package_count")

        replacement_id = self._next_custody_id()
        replacement = PickupCustody(
            custody_id=replacement_id,
            delivery_id=custody.delivery_id,
            request_version=custody.request_version,
            assignment_id=custody.assignment_id,
            picked_up_at=picked_up_at,
            package_count=package_count,
            temperature_at_pickup_c=temperature_at_pickup_c,
            status="RECORDED",
            recorded_at=self.config.current_time,
            voided_at=None,
            void_reason=None,
            supersedes_custody_id=custody_id,
        )
        custody.status = "VOIDED"
        custody.voided_at = self.config.current_time
        custody.void_reason = correction_reason
        self.config.pickup_custody[replacement_id] = replacement
        if assignment.status == "ASSIGNED":
            assignment.status = "PICKED_UP"
        return self._custody_row(replacement)

    @tool
    def void_pickup_custody(self, custody_id: str, void_reason: str) -> dict:
        """Void erroneous pickup custody before any confirmation draft or export exists.

        Args:
            custody_id: Current RECORDED custody identifier from list_pickup_custody.
            void_reason: Non-empty reason recorded on the voided row.

        Returns:
            dict: The voided custody row with status VOIDED, voided_at and void_reason; a PICKED_UP assignment with no
            remaining recorded custody returns to ASSIGNED. Errors use codes CONFIRMATION_DRAFT_EXISTS or
            CONFIRMATION_ALREADY_EXPORTED.
        """
        if not _is_text(custody_id) or not custody_id.strip():
            return _error("INVALID_CUSTODY_ID", "custody_id must be a non-empty identifier from list_pickup_custody.", "custody_id")
        if not _is_text(void_reason) or not void_reason.strip():
            return _error("INVALID_VOID_REASON", "void_reason must be a non-empty string.", "void_reason")
        custody = self.config.pickup_custody.get(custody_id)
        if custody is None:
            return _error("CUSTODY_NOT_FOUND", f"No pickup custody {custody_id} exists.", "custody_id")
        if custody.status != "RECORDED":
            return _error("CUSTODY_NOT_RECORDED",
                          f"Pickup custody {custody_id} has status {custody.status} and is not current.", "custody_id")
        chain = self._chain(custody.delivery_id, custody.request_version)
        if any(row.export_state == "DRAFT" for row in chain):
            return _error("CONFIRMATION_DRAFT_EXISTS",
                          f"Discard the confirmation draft for delivery {custody.delivery_id} version "
                          f"{custody.request_version} before voiding pickup custody.", "custody_id")
        if any(row.export_state == "EXPORTED" for row in chain):
            return _error("CONFIRMATION_ALREADY_EXPORTED",
                          f"Exported confirmation evidence cannot be retired by voiding pickup custody for delivery "
                          f"{custody.delivery_id} version {custody.request_version}.", "custody_id")
        custody.status = "VOIDED"
        custody.voided_at = self.config.current_time
        custody.void_reason = void_reason
        if self._recorded_custody(custody.delivery_id, custody.request_version) is None:
            assignment = self.config.dispatch_assignments.get(custody.assignment_id)
            if assignment is not None and assignment.status == "PICKED_UP":
                assignment.status = "ASSIGNED"
        return self._custody_row(custody)

    @tool
    def list_pickup_custody(self, delivery_id: Optional[str] = None, request_version: Optional[int] = None,
                            assignment_id: Optional[str] = None,
                            status: Optional[Literal["RECORDED", "VOIDED"]] = None,
                            limit: int = 50, cursor: Optional[str] = None) -> dict:
        """List pickup custody history, including voided and superseded local records.

        Args:
            delivery_id: Exact delivery identity filter.
            request_version: Exact request version filter.
            assignment_id: Exact assignment identifier filter.
            status: RECORDED or VOIDED filter.
            limit: Page size, default 50, maximum 100.
            cursor: Opaque cursor from a prior page.

        Returns:
            dict: data rows holding every custody field ordered by recorded_at then custody_id, with next_cursor and
            has_more, or an error envelope with code INVALID_CURSOR or INVALID_LIMIT.
        """
        if delivery_id is not None and (not _is_text(delivery_id) or not delivery_id.strip()):
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if request_version is not None and (not _is_int(request_version) or request_version < 1):
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        if assignment_id is not None and (not _is_text(assignment_id) or not assignment_id.strip()):
            return _error("INVALID_ASSIGNMENT_ID", "assignment_id must be a non-empty identifier.", "assignment_id")
        if status is not None and status not in ("RECORDED", "VOIDED"):
            return _error("INVALID_STATUS", "status must be RECORDED or VOIDED.", "status")

        rows = []
        for custody in self.config.pickup_custody.values():
            if delivery_id is not None and custody.delivery_id != delivery_id:
                continue
            if request_version is not None and custody.request_version != request_version:
                continue
            if assignment_id is not None and custody.assignment_id != assignment_id:
                continue
            if status is not None and custody.status != status:
                continue
            rows.append(self._custody_row(custody))
        rows.sort(key=lambda row: (row["recorded_at"], row["custody_id"]))
        payload, error = self._paginate(rows, limit, cursor)
        return error if error is not None else payload

    # -- delivery confirmations --------------------------------------------

    @tool
    def record_delivery_outcome(self, delivery_id: str, request_version: int,
                                status: Literal["DELIVERED", "EXCEPTION"],
                                delivered_at: Optional[str], recipient_name: str, signature_captured: bool,
                                temperature_at_delivery_c: Optional[float],
                                exception_code: Optional[Literal["NO_ANSWER", "REFUSED", "DAMAGED", "WRONG_ADDRESS"]],
                                exception_note: Optional[str]) -> dict:
        """Create the first unsent confirmation draft for a picked-up request version: a delivery or a failed attempt.

        Requires current RECORDED pickup custody and a PICKED_UP assignment for the exact delivery and request version,
        plus no existing draft or exported confirmation for that chain. DELIVERED needs delivered_at at or after
        pickup and not after current_time, a non-empty recipient_name, null exception fields and a boolean signature
        flag; EXCEPTION needs delivered_at null, one of the four fixed exception codes, a non-empty exception_note and
        signature_captured false. REFRIGERATED and FROZEN requests additionally need a numeric temperature reading.

        Args:
            delivery_id: Delivery identity with current recorded pickup custody.
            request_version: Exact picked-up request version.
            status: DELIVERED or EXCEPTION.
            delivered_at: ISO 8601 UTC delivery instant for DELIVERED; null for EXCEPTION.
            recipient_name: Person or role accepting the package; may be empty for EXCEPTION.
            signature_captured: True only when signature evidence was captured.
            temperature_at_delivery_c: Decimal Celsius reading, required for REFRIGERATED or FROZEN.
            exception_code: Null for DELIVERED; NO_ANSWER, REFUSED, DAMAGED or WRONG_ADDRESS for EXCEPTION.
            exception_note: Null for DELIVERED; non-empty explanation for EXCEPTION.

        Returns:
            dict: The local DRAFT confirmation with confirmation_version 1, supersedes_confirmation_version null and
            export_state DRAFT, or an error envelope such as NO_PICKUP_CUSTODY or CONFIRMATION_DRAFT_EXISTS.
        """
        if not _is_text(delivery_id) or not delivery_id.strip():
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if not _is_int(request_version) or request_version < 1:
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        if status not in ("DELIVERED", "EXCEPTION"):
            return _error("INVALID_CONFIRMATION_STATUS", "status must be DELIVERED or EXCEPTION; use prepare_confirmation_cancellation for CANCELLED.", "status")
        request = self._get_request(delivery_id, request_version)
        if request is None:
            return _error("DELIVERY_REQUEST_NOT_FOUND",
                          f"No stored delivery request {delivery_id} version {request_version}.", "delivery_id")
        chain = self._chain(delivery_id, request_version)
        if any(row.export_state == "DRAFT" for row in chain):
            return _error("CONFIRMATION_DRAFT_EXISTS",
                          f"An unsent confirmation draft already exists for delivery {delivery_id} version "
                          f"{request_version}; export or discard it first.", "request_version")
        if any(row.export_state == "EXPORTED" for row in chain):
            return _error("CONFIRMATION_ALREADY_EXPORTED",
                          f"A confirmation has already been exported for delivery {delivery_id} version "
                          f"{request_version}; use create_confirmation_correction instead.", "request_version")
        custody = self._recorded_custody(delivery_id, request_version)
        if custody is None:
            return _error("NO_PICKUP_CUSTODY",
                          f"A current recorded pickup custody is required before a delivery outcome for {delivery_id} "
                          f"version {request_version}; record the custody handoff at PHM-014 first.",
                          "request_version")
        assignment = self.config.dispatch_assignments.get(custody.assignment_id)
        if assignment is None or assignment.status != "PICKED_UP":
            return _error("ASSIGNMENT_NOT_PICKED_UP",
                          f"Assignment {custody.assignment_id} is not PICKED_UP and cannot produce a delivery outcome.",
                          "request_version")
        try:
            earliest = _parse_instant(custody.picked_up_at)
        except ValueError:
            return _error("INVALID_TIMESTAMP", "The stored pickup time is not a valid instant.", "request_version")
        latest = self._now()
        error = self._check_evidence(request, status, delivered_at, recipient_name, signature_captured,
                                     temperature_at_delivery_c, exception_code, exception_note,
                                     earliest=earliest, latest=latest)
        if error is not None:
            return error
        if status == "DELIVERED" and self._superseded_blocks_delivery(request, delivered_at):
            return _error("SUPERSEDED_REQUEST_VERSION",
                          f"A first DELIVERED confirmation cannot be recorded for superseded delivery {delivery_id} "
                          f"version {request_version} when delivery happened at or after the replacement version "
                          f"arrived; record an EXCEPTION or prepare a terminal CANCELLED confirmation.", "status")
        draft = DeliveryConfirmation(
            delivery_id=delivery_id,
            request_version=request_version,
            confirmation_version=1,
            supersedes_confirmation_version=None,
            pharmacy_id=request.pharmacy_id,
            patient_id=request.patient_id,
            status=status,
            delivered_at=delivered_at,
            recipient_name=recipient_name,
            signature_captured=signature_captured,
            package_count=request.package_count,
            temperature_at_delivery_c=temperature_at_delivery_c,
            exception_code=exception_code,
            exception_note=exception_note,
            export_state="DRAFT",
            recorded_at=self.config.current_time,
            exported_at=None,
        )
        self.config.delivery_confirmations[self._conf_key(delivery_id, request_version, 1)] = draft
        return self._confirmation_row(draft)

    @tool
    def create_confirmation_correction(self, delivery_id: str, request_version: int,
                                       status: Literal["DELIVERED", "EXCEPTION"],
                                       delivered_at: Optional[str], recipient_name: str,
                                       signature_captured: bool, temperature_at_delivery_c: Optional[float],
                                       exception_code: Optional[Literal["NO_ANSWER", "REFUSED", "DAMAGED", "WRONG_ADDRESS"]],
                                       exception_note: Optional[str]) -> dict:
        """Create a new unsent confirmation version that corrects or replaces the current exported evidence.

        Requires an exported current confirmation for the exact delivery and request version, no unsent draft, and a
        prior current status that is not CANCELLED. The draft gets the next confirmation_version and names the prior
        current version in supersedes_confirmation_version. A prior DELIVERED must stay DELIVERED with the identical
        delivered_at; a prior EXCEPTION may become DELIVERED with the actual later delivery time.

        Args:
            delivery_id: Delivery identity whose current exported confirmation is corrected.
            request_version: Exact request version whose confirmation is corrected.
            status: DELIVERED or EXCEPTION; CANCELLED uses prepare_confirmation_cancellation.
            delivered_at: ISO 8601 UTC delivery instant; preserved for a prior DELIVERED, later for a replacing
                DELIVERED after an EXCEPTION, and null for EXCEPTION.
            recipient_name: Corrected recipient or accepting role; non-empty for DELIVERED.
            signature_captured: Corrected signature-evidence flag.
            temperature_at_delivery_c: Corrected decimal Celsius reading, or null only when no reading was taken.
            exception_code: Null for DELIVERED; one of the four codes for EXCEPTION.
            exception_note: Null for DELIVERED; non-empty explanation for EXCEPTION.

        Returns:
            dict: The new DRAFT confirmation with export_state DRAFT, or an error envelope such as
            NO_EXPORTED_CONFIRMATION, DELIVERED_MUST_PRESERVE_EVENT or CONFIRMATION_CANCELLED_TERMINAL.
        """
        if not _is_text(delivery_id) or not delivery_id.strip():
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if not _is_int(request_version) or request_version < 1:
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        if status not in ("DELIVERED", "EXCEPTION"):
            return _error("INVALID_CONFIRMATION_STATUS",
                          "status must be DELIVERED or EXCEPTION; use prepare_confirmation_cancellation for CANCELLED.",
                          "status")
        request = self._get_request(delivery_id, request_version)
        if request is None:
            return _error("DELIVERY_REQUEST_NOT_FOUND",
                          f"No stored delivery request {delivery_id} version {request_version}.", "delivery_id")
        chain = self._chain(delivery_id, request_version)
        if any(row.export_state == "DRAFT" for row in chain):
            return _error("CONFIRMATION_DRAFT_EXISTS",
                          f"An unsent confirmation draft already exists for delivery {delivery_id} version "
                          f"{request_version}; export or discard it first.", "request_version")
        prior = self._current_exported_for(delivery_id, request_version)
        if prior is None:
            return _error("NO_EXPORTED_CONFIRMATION",
                          f"No exported confirmation exists yet for delivery {delivery_id} version {request_version}; "
                          f"use record_delivery_outcome.", "request_version")
        if prior.status == "CANCELLED":
            return _error("CONFIRMATION_CANCELLED_TERMINAL",
                          f"The current confirmation for delivery {delivery_id} version {request_version} is already "
                          f"CANCELLED, which is terminal for this confirmation chain.", "request_version")
        custody = self._recorded_custody(delivery_id, request_version)
        try:
            earliest = _parse_instant(custody.picked_up_at) if custody is not None else None
        except ValueError:
            earliest = None
        latest = self._now()
        error = self._check_evidence(request, status, delivered_at, recipient_name, signature_captured,
                                     temperature_at_delivery_c, exception_code, exception_note,
                                     earliest=earliest, latest=latest)
        if error is not None:
            return error
        if prior.status == "DELIVERED":
            if status != "DELIVERED":
                return _error("DELIVERED_STATUS_REQUIRED",
                              "A correction of a DELIVERED confirmation must remain DELIVERED; use "
                              "prepare_confirmation_cancellation to retire it.", "status")
            try:
                prior_moment = _parse_instant(prior.delivered_at)
                new_moment = _parse_instant(delivered_at)
            except ValueError:
                return _error("INVALID_TIMESTAMP", "delivered_at must be an ISO 8601 UTC instant.", "delivered_at")
            if new_moment != prior_moment:
                return _error("DELIVERED_MUST_PRESERVE_EVENT",
                              f"A correction of a DELIVERED confirmation must preserve its delivered_at "
                              f"{prior.delivered_at}.", "delivered_at")
        else:
            if status == "DELIVERED":
                try:
                    new_moment = _parse_instant(delivered_at)
                    prior_export = _parse_instant(prior.exported_at if prior.exported_at else prior.recorded_at)
                except ValueError:
                    return _error("INVALID_TIMESTAMP", "delivered_at must be an ISO 8601 UTC instant.", "delivered_at")
                if new_moment < prior_export:
                    return _error("DELIVERED_BEFORE_PRIOR_EXCEPTION",
                                  f"A replacement DELIVERED confirmation must record a delivery at or after the prior "
                                  f"attempt exported at {prior.exported_at}.", "delivered_at")
                if self._superseded_blocks_delivery(request, delivered_at):
                    current = self._current_request(delivery_id)
                    same_patient = current is not None and current.patient_id == request.patient_id
                    same_address = (
                        current is not None
                        and current.delivery_address_id == request.delivery_address_id
                        and current.delivery_address_line1 == request.delivery_address_line1
                        and current.delivery_city == request.delivery_city
                        and current.delivery_state == request.delivery_state
                        and current.delivery_postal_code == request.delivery_postal_code
                    )
                    if not (same_patient and same_address):
                        return _error("SUPERSEDED_REQUEST_VERSION",
                                      f"A DELIVERED correction cannot be created for superseded delivery {delivery_id} "
                                      f"version {request_version}: the replacement request version changed the patient "
                                      f"or delivery address.", "status")
        version = prior.confirmation_version + 1
        draft = DeliveryConfirmation(
            delivery_id=delivery_id,
            request_version=request_version,
            confirmation_version=version,
            supersedes_confirmation_version=prior.confirmation_version,
            pharmacy_id=request.pharmacy_id,
            patient_id=request.patient_id,
            status=status,
            delivered_at=delivered_at,
            recipient_name=recipient_name,
            signature_captured=signature_captured,
            package_count=request.package_count,
            temperature_at_delivery_c=temperature_at_delivery_c,
            exception_code=exception_code,
            exception_note=exception_note,
            export_state="DRAFT",
            recorded_at=self.config.current_time,
            exported_at=None,
        )
        self.config.delivery_confirmations[self._conf_key(delivery_id, request_version, version)] = draft
        return self._confirmation_row(draft)

    @tool
    def prepare_confirmation_cancellation(self, delivery_id: str, request_version: int, cancellation_reason: str) -> dict:
        """Create an unsent CANCELLED confirmation version to retire erroneous evidence or document a return to PHM-014.

        Requires current recorded pickup custody for the exact delivery and request version and no unsent draft. If an
        exported current confirmation exists it must not already be CANCELLED; the draft then takes the next
        confirmation_version and supersedes that version, otherwise it is version 1. The reason is placed in
        exception_note. The pharmacy request itself is never cancelled by this call.

        Args:
            delivery_id: Delivery identity with current recorded pickup custody.
            request_version: Exact request version whose confirmation chain is being cancelled.
            cancellation_reason: Non-empty cancellation reason placed in exception_note.

        Returns:
            dict: The new DRAFT confirmation with status CANCELLED, delivered_at null and export_state DRAFT, or an
            error envelope such as CONFIRMATION_CANCELLED_TERMINAL or NO_PICKUP_CUSTODY.
        """
        if not _is_text(delivery_id) or not delivery_id.strip():
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if not _is_int(request_version) or request_version < 1:
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        if not _is_text(cancellation_reason) or not cancellation_reason.strip():
            return _error("INVALID_CANCELLATION_REASON", "cancellation_reason must be a non-empty string.", "cancellation_reason")
        request = self._get_request(delivery_id, request_version)
        if request is None:
            return _error("DELIVERY_REQUEST_NOT_FOUND",
                          f"No stored delivery request {delivery_id} version {request_version}.", "delivery_id")
        chain = self._chain(delivery_id, request_version)
        if any(row.export_state == "DRAFT" for row in chain):
            return _error("CONFIRMATION_DRAFT_EXISTS",
                          f"An unsent confirmation draft already exists for delivery {delivery_id} version "
                          f"{request_version}; export or discard it first.", "request_version")
        prior = self._current_exported_for(delivery_id, request_version)
        if prior is not None and prior.status == "CANCELLED":
            return _error("CONFIRMATION_CANCELLED_TERMINAL",
                          f"The current confirmation for delivery {delivery_id} version {request_version} is already "
                          f"CANCELLED, which is terminal for this confirmation chain.", "request_version")
        if self._recorded_custody(delivery_id, request_version) is None:
            return _error("NO_PICKUP_CUSTODY",
                          f"A current recorded pickup custody is required before a cancellation confirmation for "
                          f"{delivery_id} version {request_version}.", "request_version")
        version = 1 if prior is None else prior.confirmation_version + 1
        draft = DeliveryConfirmation(
            delivery_id=delivery_id,
            request_version=request_version,
            confirmation_version=version,
            supersedes_confirmation_version=None if prior is None else prior.confirmation_version,
            pharmacy_id=request.pharmacy_id,
            patient_id=request.patient_id,
            status="CANCELLED",
            delivered_at=None,
            recipient_name="",
            signature_captured=False,
            package_count=request.package_count,
            temperature_at_delivery_c=None,
            exception_code=None,
            exception_note=cancellation_reason,
            export_state="DRAFT",
            recorded_at=self.config.current_time,
            exported_at=None,
        )
        self.config.delivery_confirmations[self._conf_key(delivery_id, request_version, version)] = draft
        return self._confirmation_row(draft)

    @tool
    def discard_confirmation_draft(self, delivery_id: str, request_version: int) -> dict:
        """Discard the current unsent confirmation draft without producing any peer wire.

        Args:
            delivery_id: Delivery identity of the draft to discard.
            request_version: Exact request version of the draft to discard.

        Returns:
            dict: delivery_id, request_version, confirmation_version and discarded true; exported versions, the
            assignment and the pickup custody are unchanged. Errors use code NO_UNSENT_DRAFT.
        """
        if not _is_text(delivery_id) or not delivery_id.strip():
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if not _is_int(request_version) or request_version < 1:
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        draft = self._draft_for(delivery_id, request_version)
        if draft is None:
            return _error("NO_UNSENT_DRAFT",
                          f"There is no unsent confirmation draft for delivery {delivery_id} version {request_version}.",
                          "request_version")
        del self.config.delivery_confirmations[self._conf_key(delivery_id, request_version, draft.confirmation_version)]
        return {
            "delivery_id": delivery_id,
            "request_version": request_version,
            "confirmation_version": draft.confirmation_version,
            "discarded": True,
        }

    @tool
    def export_delivery_confirmation(self, delivery_id: str, request_version: int) -> dict:
        """Send the current unsent confirmation draft to Larkspur Community Pharmacy and return the exact wire object.

        Revalidates status, event time, temperature, package count and version-chain rules against the stored request
        and pickup custody before anything is written. A first DELIVERED confirmation for a request version that has
        since been superseded is refused when delivery happened at or after the replacement version arrived; a
        terminal EXCEPTION or CANCELLED confirmation remains exportable. Export marks the draft EXPORTED and completes
        the matching assignment.

        Args:
            delivery_id: Delivery identity of the unsent draft.
            request_version: Exact request version of the unsent draft.

        Returns:
            dict: Exactly the delivery-confirmation wire object with delivery_id, request_version,
            confirmation_version, supersedes_confirmation_version, pharmacy_id, patient_id, status, delivered_at,
            recipient_name, signature_captured, package_count, temperature_at_delivery_c, exception_code and
            exception_note. Errors use DUPLICATE_EXPORT or NO_UNSENT_DRAFT with no write.
        """
        if not _is_text(delivery_id) or not delivery_id.strip():
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if not _is_int(request_version) or request_version < 1:
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        request = self._get_request(delivery_id, request_version)
        if request is None:
            return _error("DELIVERY_REQUEST_NOT_FOUND",
                          f"No stored delivery request {delivery_id} version {request_version}.", "delivery_id")
        draft = self._draft_for(delivery_id, request_version)
        if draft is None:
            if self._exported_for(delivery_id, request_version):
                return _error("DUPLICATE_EXPORT",
                              f"Confirmation versions for delivery {delivery_id} version {request_version} have already "
                              f"been exported; there is nothing pending to send.", "confirmation_version")
            return _error("NO_UNSENT_DRAFT",
                          f"There is no unsent confirmation draft for delivery {delivery_id} version {request_version}.",
                          "request_version")
        prior = self._current_exported_for(delivery_id, request_version)
        if prior is None:
            if draft.confirmation_version != 1 or draft.supersedes_confirmation_version is not None:
                return _error("CONFIRMATION_CHAIN_INVALID",
                              f"The first exported confirmation for delivery {delivery_id} version {request_version} "
                              f"must be version 1 with supersedes_confirmation_version null.", "confirmation_version")
        else:
            if prior.status == "CANCELLED":
                return _error("CONFIRMATION_CANCELLED_TERMINAL",
                              f"The current confirmation for delivery {delivery_id} version {request_version} is "
                              f"CANCELLED, which is terminal for this confirmation chain.", "request_version")
            if (draft.confirmation_version != prior.confirmation_version + 1
                    or draft.supersedes_confirmation_version != prior.confirmation_version):
                return _error("CONFIRMATION_CHAIN_INVALID",
                              f"Confirmation version {draft.confirmation_version} must be "
                              f"{prior.confirmation_version + 1} and must supersede "
                              f"{prior.confirmation_version}.", "confirmation_version")
        custody = self._recorded_custody(delivery_id, request_version)
        earliest = None
        if custody is not None:
            try:
                earliest = _parse_instant(custody.picked_up_at)
            except ValueError:
                earliest = None
        error = self._check_evidence(request, draft.status, draft.delivered_at, draft.recipient_name,
                                     draft.signature_captured, draft.temperature_at_delivery_c,
                                     draft.exception_code, draft.exception_note,
                                     earliest=earliest, latest=self._now())
        if error is not None:
            return error
        if draft.package_count != request.package_count:
            return _error("PACKAGE_COUNT_MISMATCH",
                          f"Confirmation package_count {draft.package_count} must equal the request package_count "
                          f"{request.package_count}.", "package_count")
        if draft.status != "CANCELLED" and custody is None:
            return _error("NO_PICKUP_CUSTODY",
                          f"A recorded pickup custody is required for delivery {delivery_id} version {request_version}.",
                          "request_version")
        if draft.status == "DELIVERED" and prior is None:
            if self._superseded_blocks_delivery(request, draft.delivered_at):
                return _error("SUPERSEDED_REQUEST_VERSION",
                              f"A first DELIVERED confirmation cannot be exported for superseded delivery {delivery_id} "
                              f"version {request_version} when delivery happened at or after the replacement version "
                              f"arrived; export a terminal EXCEPTION or CANCELLED confirmation instead.", "status")

        key = self._conf_key(delivery_id, request_version, draft.confirmation_version)
        exported = draft.model_copy(update={"export_state": "EXPORTED", "exported_at": self.config.current_time})
        completed = []
        for assignment in self.config.dispatch_assignments.values():
            if (assignment.delivery_id == delivery_id and assignment.request_version == request_version
                    and assignment.status in ("ASSIGNED", "PICKED_UP")):
                completed.append(assignment.assignment_id)
        self.config.delivery_confirmations[key] = exported
        for assignment_id in completed:
            assignment = self.config.dispatch_assignments[assignment_id]
            assignment.status = "COMPLETED"
        return self._confirmation_wire(exported)

    @tool
    def list_delivery_confirmations(self, delivery_id: Optional[str] = None, request_version: Optional[int] = None,
                                    confirmation_version: Optional[int] = None,
                                    status: Optional[Literal["DELIVERED", "EXCEPTION", "CANCELLED"]] = None,
                                    export_state: Optional[Literal["DRAFT", "EXPORTED"]] = None,
                                    exported_from: Optional[str] = None, exported_to: Optional[str] = None,
                                    limit: int = 50, cursor: Optional[str] = None) -> dict:
        """List every confirmation version, including drafts, prior exported versions and cancelled outcomes.

        Args:
            delivery_id: Exact delivery identity filter.
            request_version: Exact request version filter.
            confirmation_version: Exact confirmation version filter.
            status: DELIVERED, EXCEPTION or CANCELLED filter.
            export_state: DRAFT or EXPORTED filter.
            exported_from: Inclusive ISO 8601 UTC lower bound on exported_at; drafts never match.
            exported_to: Inclusive ISO 8601 UTC upper bound on exported_at; drafts never match.
            limit: Page size, default 50, maximum 100.
            cursor: Opaque cursor from a prior page.

        Returns:
            dict: data rows holding every wire field plus export_state, recorded_at, exported_at and is_current (true
            only for the highest exported version of that delivery and request version), with next_cursor and
            has_more, or an error envelope with code INVALID_CURSOR or INVALID_LIMIT.
        """
        if delivery_id is not None and (not _is_text(delivery_id) or not delivery_id.strip()):
            return _error("INVALID_DELIVERY_ID", "delivery_id must be a non-empty string.", "delivery_id")
        if request_version is not None and (not _is_int(request_version) or request_version < 1):
            return _error("INVALID_REQUEST_VERSION", "request_version must be an integer of at least 1.", "request_version")
        if confirmation_version is not None and (not _is_int(confirmation_version) or confirmation_version < 1):
            return _error("INVALID_CONFIRMATION_VERSION", "confirmation_version must be an integer of at least 1.", "confirmation_version")
        if status is not None and status not in ("DELIVERED", "EXCEPTION", "CANCELLED"):
            return _error("INVALID_STATUS", "status must be DELIVERED, EXCEPTION or CANCELLED.", "status")
        if export_state is not None and export_state not in ("DRAFT", "EXPORTED"):
            return _error("INVALID_EXPORT_STATE", "export_state must be DRAFT or EXPORTED.", "export_state")
        lower = upper = None
        if exported_from is not None:
            try:
                lower = _parse_instant(exported_from)
            except ValueError:
                return _error("INVALID_TIMESTAMP", "exported_from must be an ISO 8601 UTC instant.", "exported_from")
        if exported_to is not None:
            try:
                upper = _parse_instant(exported_to)
            except ValueError:
                return _error("INVALID_TIMESTAMP", "exported_to must be an ISO 8601 UTC instant.", "exported_to")

        rows = []
        for confirmation in self.config.delivery_confirmations.values():
            if delivery_id is not None and confirmation.delivery_id != delivery_id:
                continue
            if request_version is not None and confirmation.request_version != request_version:
                continue
            if confirmation_version is not None and confirmation.confirmation_version != confirmation_version:
                continue
            if status is not None and confirmation.status != status:
                continue
            if export_state is not None and confirmation.export_state != export_state:
                continue
            if lower is not None or upper is not None:
                if confirmation.exported_at is None:
                    continue
                try:
                    moment = _parse_instant(confirmation.exported_at)
                except ValueError:
                    continue
                if lower is not None and moment < lower:
                    continue
                if upper is not None and moment > upper:
                    continue
            rows.append(self._confirmation_row(confirmation, include_current=True))
        rows.sort(key=lambda row: (row["delivery_id"], row["request_version"], row["confirmation_version"]))
        payload, error = self._paginate(rows, limit, cursor)
        return error if error is not None else payload


TOOL_CLASS = BlueRiverCourier
