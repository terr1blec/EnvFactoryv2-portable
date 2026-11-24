"""PrairieHaul - livestock transport dispatcher's console for the Cedar County Fair market-livestock sale.

The console imports versioned HeartlandLivestockAuction transport requests, assigns local
trucks, trailers and drivers, records pickup and delivery custody, and exports versioned
delivery confirmations back to the auction. It owns dispatch and custody evidence only.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

try:  # pragma: no cover - depends on the availability of the IANA tz database
    from zoneinfo import ZoneInfo

    _CHICAGO = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CHICAGO = timezone(timedelta(hours=-6))

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared type aliases
# ---------------------------------------------------------------------------

ExceptionCodeLiteral = Literal[
    "DEAD_ON_ARRIVAL",
    "INJURY",
    "COUNT_SHORTAGE",
    "WRONG_ANIMAL",
    "BUYER_REFUSED",
    "OTHER",
]
DatetimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

TRANSPORT_STATUSES = ("REQUESTED", "CANCELLED")
CONFIRMATION_STATUSES = ("DELIVERED", "EXCEPTION", "VOID")
DELIVERY_CUSTODY_STATUSES = ("DELIVERED", "EXCEPTION")
EXCEPTION_CODES = (
    "DEAD_ON_ARRIVAL",
    "INJURY",
    "COUNT_SHORTAGE",
    "WRONG_ANIMAL",
    "BUYER_REFUSED",
    "OTHER",
)

# ---------------------------------------------------------------------------
# Reference entities
# ---------------------------------------------------------------------------


class Truck(BaseModel):
    truck_id: str = Field(description="Local truck ID, e.g. TRK-14.")
    plate: str = Field(default="", description="Nebraska license plate text.")
    configuration: str = Field(default="", description="Short truck configuration description.")
    cdl_required: bool = Field(default=False, description="True when the truck requires a CDL-qualified driver.")
    active: bool = Field(default=True, description="Only active trucks are offered for assignment.")


class Trailer(BaseModel):
    trailer_id: str = Field(description="Local trailer ID, e.g. TRL-22.")
    plate: str = Field(default="", description="Nebraska license plate text.")
    trailer_type: Literal["LIVESTOCK"] = Field(default="LIVESTOCK", description="LIVESTOCK for the fair trailers.")
    head_capacity: int = Field(default=0, ge=0, description="Generic maximum head count; species is not carried on the request wire.")
    active: bool = Field(default=True, description="Only active trailers are offered for assignment.")


class Driver(BaseModel):
    driver_id: str = Field(description="Local driver ID, e.g. DRV-118.")
    name: str = Field(default="", description="Driver display name.")
    cdl_class: Optional[Literal["A", "B", "C"]] = Field(default=None, description="CDL class, or null when the driver holds no CDL.")
    cdl_expires_on: Optional[str] = Field(default=None, description="CDL expiration calendar date in YYYY-MM-DD form, or null when the driver holds no CDL.")
    active: bool = Field(default=True, description="Only active drivers are offered for assignment.")


class Location(BaseModel):
    location_code: str = Field(description="Exact shared code, e.g. LOADING-DOCK or HARTINGTON-FEEDLOT.")
    display_name: str = Field(default="", description="Human-readable location name.")
    role: Literal["PICKUP", "DELIVERY"] = Field(default="PICKUP", description="PICKUP or DELIVERY.")


class ExceptionCode(BaseModel):
    code: ExceptionCodeLiteral = Field(description="Local closed exception catalog code.")
    description: str = Field(default="", description="Short meaning of the exception code.")


# ---------------------------------------------------------------------------
# Received peer wire (verbatim, immutable)
# ---------------------------------------------------------------------------


class TransportRequestVersion(BaseModel):
    transport_request_id: str = Field(description="Peer-owned business object ID, exact and case-sensitive, stable across versions.")
    version: int = Field(default=1, ge=1, description="Version number, at least 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null only on version 1; otherwise the immediate predecessor version.")
    sale_id: str = Field(default="", description="Auction sale reference copied verbatim from the producer wire.")
    sale_result_id: str = Field(default="", description="Auction sale-result reference copied verbatim.")
    sale_result_version: int = Field(default=1, ge=1, description="Exact sale-result version cited by the auction.")
    sale_lot_id: str = Field(default="", description="Sale lot identity copied verbatim; subject key for delivery confirmation identity.")
    sale_eligibility_version: int = Field(default=1, ge=1, description="Exact sale-eligibility version cited by the auction.")
    animal_id: str = Field(default="", description="Animal/lot identity supplied by the auction; subject key for delivery confirmation identity.")
    buyer_id: str = Field(default="", description="Buyer identity supplied by the auction; not carried on the delivery confirmation.")
    head_count: int = Field(default=1, ge=1, description="Authorized head count, integer greater than 0.")
    pickup_location: str = Field(default="", description="Exact pickup location code from the wire; shared reference normally LOADING-DOCK.")
    delivery_location: str = Field(default="", description="Exact delivery location code from the wire; shared reference normally HARTINGTON-FEEDLOT.")
    pickup_window_start: str = Field(default="", description="Start of the planned pickup window as an ISO 8601 timezone-aware instant.")
    pickup_window_end: str = Field(default="", description="End of the planned pickup window as an ISO 8601 timezone-aware instant; after the start.")
    transport_status: Literal["REQUESTED", "CANCELLED"] = Field(default="REQUESTED", description="REQUESTED or CANCELLED; CANCELLED arrives as a new version.")
    cancellation_reason: Optional[str] = Field(default=None, description="Null unless transport_status is CANCELLED.")
    special_handling: Optional[str] = Field(default=None, description="Free-text handling note or null; no shared closed vocabulary.")
    requested_at: str = Field(default="", description="Auction's request instant as an ISO 8601 timezone-aware instant.")
    received_at: str = Field(default="", description="Local receipt instant set from current_time when the version was imported; not a wire field.")
    is_current: bool = Field(default=False, description="True only for the highest stored version of the transport_request_id.")


# ---------------------------------------------------------------------------
# Local dispatch and custody evidence
# ---------------------------------------------------------------------------


class DispatchAssignment(BaseModel):
    assignment_id: str = Field(description="Local assignment identifier allocated at creation.")
    transport_request_id: str = Field(default="", description="Received transport request business ID.")
    transport_request_version: int = Field(default=1, ge=1, description="Exact request version bound by the assignment.")
    truck_id: str = Field(default="", description="Local truck resource ID.")
    trailer_id: str = Field(default="", description="Local trailer resource ID.")
    driver_id: str = Field(default="", description="Local driver resource ID.")
    assigned_at: str = Field(default="", description="Instant the assignment was created, from current_time.")
    status: Literal["ACTIVE", "CANCELLED"] = Field(default="ACTIVE", description="ACTIVE or CANCELLED.")
    cancelled_at: Optional[str] = Field(default=None, description="Null while ACTIVE; instant the assignment was cancelled.")
    cancellation_reason: Optional[str] = Field(default=None, description="Null while ACTIVE; required text when status is CANCELLED.")
    is_stale: bool = Field(default=False, description="True when the assignment's transport_request_version is no longer the current request version.")


class PickupCustody(BaseModel):
    pickup_custody_id: str = Field(description="Local pickup custody business object ID, stable across versions.")
    version: int = Field(default=1, ge=1, description="Local version number, at least 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null only on version 1; otherwise the immediate predecessor local version.")
    status: Literal["ACTIVE", "VOIDED"] = Field(default="ACTIVE", description="ACTIVE or VOIDED; VOIDED is terminal for this pickup_custody_id.")
    assignment_id: str = Field(default="", description="Local assignment that authorized the pickup.")
    transport_request_id: str = Field(default="", description="Transport request business ID copied from the assignment.")
    transport_request_version: int = Field(default=1, ge=1, description="Exact request version that authorized the pickup.")
    pickup_at: str = Field(default="", description="Actual pickup instant as an ISO 8601 timezone-aware instant.")
    head_count_picked_up: int = Field(default=1, ge=1, description="Head count physically picked up; never more than the authorized count.")
    truck_id: str = Field(default="", description="Actual truck resource ID used for pickup.")
    trailer_id: str = Field(default="", description="Actual trailer resource ID used for pickup; copied to the confirmation wire.")
    driver_id: str = Field(default="", description="Actual driver resource ID used for pickup; copied to the confirmation wire.")
    released_by_name: str = Field(default="", description="Name of the fair/auction person releasing custody.")
    voided_at: Optional[str] = Field(default=None, description="Null unless status is VOIDED; instant the pickup custody was voided.")
    void_reason: Optional[str] = Field(default=None, description="Null unless status is VOIDED; required text when VOIDED.")
    recorded_at: str = Field(default="", description="Instant this local version was recorded, from current_time.")


class DeliveryCustody(BaseModel):
    delivery_custody_id: str = Field(description="Local delivery custody business object ID, stable across versions.")
    version: int = Field(default=1, ge=1, description="Local version number, at least 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null only on version 1; otherwise the immediate predecessor local version.")
    status: Literal["DELIVERED", "EXCEPTION", "VOID"] = Field(default="DELIVERED", description="DELIVERED, EXCEPTION or VOID; VOID is terminal for this delivery_custody_id.")
    pickup_custody_id: str = Field(default="", description="Pickup custody business object ID this delivery continues.")
    pickup_custody_version: int = Field(default=1, ge=1, description="Pickup custody version cited when this delivery version was recorded or last corrected.")
    transport_request_id: str = Field(default="", description="Transport request business ID copied from the pickup custody.")
    transport_request_version: int = Field(default=1, ge=1, description="Exact request version that authorized the pickup.")
    delivered_at: Optional[str] = Field(default=None, description="Delivery instant for DELIVERED; null for EXCEPTION and VOID.")
    head_count_delivered: int = Field(default=0, ge=0, description="Live head accepted at destination; preserved as the prior count when status becomes VOID.")
    exception_code: Optional[ExceptionCodeLiteral] = Field(default=None, description="Null for DELIVERED and VOID; catalog code for EXCEPTION.")
    exception_note: Optional[str] = Field(default=None, description="Null except when needed for an EXCEPTION; required non-empty text when exception_code is OTHER.")
    received_by_name: str = Field(default="", description="Name of the buyer/feedlot person receiving custody.")
    voided_at: Optional[str] = Field(default=None, description="Null unless status is VOID; instant the delivery custody was voided.")
    void_reason: Optional[str] = Field(default=None, description="Null unless status is VOID; required text when VOID.")
    recorded_at: str = Field(default="", description="Instant this local version was recorded, from current_time.")


class DeliveryConfirmation(BaseModel):
    delivery_confirmation_id: str = Field(description="Locally allocated business object ID, stable across correction versions.")
    version: int = Field(default=1, ge=1, description="Version number, at least 1; highest version is current.")
    supersedes_version: Optional[int] = Field(default=None, description="Null only on version 1; otherwise the immediate predecessor version.")
    transport_request_id: str = Field(default="", description="Transport request business ID copied from the pickup-authorizing request version.")
    transport_request_version: int = Field(default=1, ge=1, description="Exact request version that authorized pickup.")
    sale_lot_id: str = Field(default="", description="Sale lot ID copied from the pickup-authorizing request version.")
    animal_id: str = Field(default="", description="Animal ID copied from the pickup-authorizing request version.")
    pickup_at: str = Field(default="", description="Pickup instant copied from current pickup custody.")
    delivered_at: Optional[str] = Field(default=None, description="Delivery instant for DELIVERED; null for EXCEPTION and VOID.")
    delivery_status: Literal["DELIVERED", "EXCEPTION", "VOID"] = Field(default="DELIVERED", description="DELIVERED, EXCEPTION or VOID.")
    exception_code: Optional[ExceptionCodeLiteral] = Field(default=None, description="Null for DELIVERED and VOID; catalog code for EXCEPTION.")
    driver_id: str = Field(default="", description="Driver ID copied from current pickup custody.")
    trailer_id: str = Field(default="", description="Trailer ID copied from current pickup custody.")
    head_count_delivered: int = Field(default=0, ge=0, description="Delivered head count copied from current delivery custody; always present.")
    exported_at: str = Field(default="", description="Local instant the confirmation version was exported, from current_time; not a wire field.")
    is_current: bool = Field(default=False, description="True only for the highest version of the delivery_confirmation_id.")
    is_stale: bool = Field(default=False, description="True for a current non-VOID confirmation when current custody projects different wire values or the current request subject differs.")


# ---------------------------------------------------------------------------
# Default reference data (present from an empty config)
# ---------------------------------------------------------------------------


def _default_trucks() -> Dict[str, Truck]:
    rows = [
        Truck(truck_id="TRK-14", plate="NE-14-TRK", configuration="Gooseneck livestock", cdl_required=True, active=True),
        Truck(truck_id="TRK-19", plate="NE-19-TRK", configuration="Gooseneck livestock", cdl_required=True, active=True),
        Truck(truck_id="TRK-23", plate="NE-23-TRK", configuration="Straight livestock body", cdl_required=False, active=True),
    ]
    return {row.truck_id: row for row in rows}


def _default_trailers() -> Dict[str, Trailer]:
    rows = [
        Trailer(trailer_id="TRL-22", plate="NE-22-TRL", trailer_type="LIVESTOCK", head_capacity=20, active=True),
        Trailer(trailer_id="TRL-27", plate="NE-27-TRL", trailer_type="LIVESTOCK", head_capacity=24, active=True),
    ]
    return {row.trailer_id: row for row in rows}


def _default_drivers() -> Dict[str, Driver]:
    rows = [
        Driver(driver_id="DRV-118", name="Alex Rivera", cdl_class="A", cdl_expires_on="2028-04-30", active=True),
        Driver(driver_id="DRV-121", name="Morgan Lee", cdl_class="A", cdl_expires_on="2027-11-15", active=True),
        Driver(driver_id="DRV-126", name="Casey Brandt", cdl_class=None, cdl_expires_on=None, active=True),
    ]
    return {row.driver_id: row for row in rows}


def _default_locations() -> Dict[str, Location]:
    rows = [
        Location(location_code="LOADING-DOCK", display_name="Fairgrounds Livestock Loading Dock", role="PICKUP"),
        Location(location_code="HARTINGTON-FEEDLOT", display_name="Hartington Feedlot, Hartington, Nebraska", role="DELIVERY"),
    ]
    return {row.location_code: row for row in rows}


def _default_exception_codes() -> Dict[str, ExceptionCode]:
    rows = [
        ExceptionCode(code="DEAD_ON_ARRIVAL", description="One or more head dead at arrival"),
        ExceptionCode(code="INJURY", description="Injury discovered at arrival"),
        ExceptionCode(code="COUNT_SHORTAGE", description="Fewer live head than authorized"),
        ExceptionCode(code="WRONG_ANIMAL", description="Animal/lot identity does not match request"),
        ExceptionCode(code="BUYER_REFUSED", description="Buyer/feedlot refused acceptance"),
        ExceptionCode(code="OTHER", description="See local exception note"),
    ]
    return {row.code: row for row in rows}


# ---------------------------------------------------------------------------
# Main state model
# ---------------------------------------------------------------------------


class PrairieHaulState(BaseModel):
    current_time: str = Field(default="2026-07-20T13:00:00+00:00", description="Current instant of this console, ISO 8601 timezone-aware; owned by the runtime.")
    transport_requests: Dict[str, TransportRequestVersion] = Field(default_factory=dict, description="Received transport-request versions keyed by '<transport_request_id>#<version>'.")
    assignments: Dict[str, DispatchAssignment] = Field(default_factory=dict, description="Local dispatch assignments keyed by assignment_id.")
    pickups: Dict[str, PickupCustody] = Field(default_factory=dict, description="Pickup custody versions keyed by '<pickup_custody_id>#<version>'.")
    deliveries: Dict[str, DeliveryCustody] = Field(default_factory=dict, description="Delivery custody versions keyed by '<delivery_custody_id>#<version>'.")
    delivery_confirmations: Dict[str, DeliveryConfirmation] = Field(default_factory=dict, description="Delivery confirmation versions keyed by '<delivery_confirmation_id>#<version>'.")
    trucks: Dict[str, Truck] = Field(default_factory=_default_trucks, description="Local truck reference resources.")
    trailers: Dict[str, Trailer] = Field(default_factory=_default_trailers, description="Local trailer reference resources.")
    drivers: Dict[str, Driver] = Field(default_factory=_default_drivers, description="Local driver reference resources.")
    locations: Dict[str, Location] = Field(default_factory=_default_locations, description="Shared pickup and delivery location codes.")
    exception_codes: Dict[str, ExceptionCode] = Field(default_factory=_default_exception_codes, description="Local closed exception-code catalog.")
    assignment_seq: int = Field(default=0, ge=0, description="Last issued local assignment sequence number.")
    pickup_seq: int = Field(default=0, ge=0, description="Last issued local pickup custody sequence number.")
    delivery_seq: int = Field(default=0, ge=0, description="Last issued local delivery custody sequence number.")
    confirmation_seq: int = Field(default=0, ge=0, description="Last issued delivery confirmation sequence number.")


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/trucks", "/trailers", "/drivers", "/locations", "/exception_codes"],
    "advance": ["/transport_requests"],
    "protected": [
        "/current_time",
        "/assignments",
        "/pickups",
        "/deliveries",
        "/delivery_confirmations",
        "/assignment_seq",
        "/pickup_seq",
        "/delivery_seq",
        "/confirmation_seq",
        "/transport_requests/*/transport_request_id",
        "/transport_requests/*/version",
        "/transport_requests/*/supersedes_version",
    ],
    # Every operational collection is produced by public tools and carries structured IDs,
    # so no automatic counter-driven row authoring is granted.
    "collections": {},
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Internal carrier for a controlled refusal envelope."""

    def __init__(self, error: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.payload: Dict[str, str] = {"error": error, "message": message}
        if field is not None:
            self.payload["field"] = field


_DATETIME_FIELDS = frozenset(
    {
        "pickup_window_start",
        "pickup_window_end",
        "requested_at",
        "assigned_at",
        "pickup_at",
        "delivered_at",
        "recorded_at",
        "voided_at",
        "cancelled_at",
        "exported_at",
    }
)


def _row_key(object_id: str, version: int) -> str:
    return "{}#{}".format(object_id, version)


def _parse_instant(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("VALIDATION_ERROR", "{} must be an ISO 8601 timezone-aware instant".format(field), field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", "{} must be an ISO 8601 timezone-aware instant".format(field), field)
    if parsed.tzinfo is None:
        raise _Refusal("VALIDATION_ERROR", "{} must include a UTC offset".format(field), field)
    return parsed.astimezone(timezone.utc)


def _parse_date(value: str, field: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise _Refusal("VALIDATION_ERROR", "{} must be a calendar date in YYYY-MM-DD form".format(field), field)


def _values_equal(field: str, left, right) -> bool:
    if left is None or right is None:
        return left is None and right is None
    if field in _DATETIME_FIELDS and isinstance(left, str) and isinstance(right, str):
        try:
            return _parse_instant(left, field) == _parse_instant(right, field)
        except _Refusal:
            return left == right
    return left == right


def _req_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", "{} must be a string".format(field), field)
    if value == "":
        raise _Refusal("VALIDATION_ERROR", "{} must be a non-empty string".format(field), field)
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", "{} must be a string or null".format(field), field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("VALIDATION_ERROR", "{} must be an integer".format(field), field)
    if minimum is not None and value < minimum:
        raise _Refusal("VALIDATION_ERROR", "{} must be at least {}".format(field, minimum), field)
    if maximum is not None and value > maximum:
        raise _Refusal("VALIDATION_ERROR", "{} must be at most {}".format(field, maximum), field)
    return value


def _req_enum(value, field: str, allowed: Tuple[str, ...]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "VALIDATION_ERROR",
            "{} must be one of {}".format(field, ", ".join(allowed)),
            field,
        )
    return value


def _req_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("VALIDATION_ERROR", "{} must be a boolean".format(field), field)
    return value


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PrairieHaul:
    """Livestock transport dispatcher's console for the 2026 Cedar County Fair market-livestock sale."""

    def __init__(self, config: dict):
        self.config = PrairieHaulState(**config)

    # -- clock -------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    # -- received transport requests ---------------------------------------

    def _tr_rows(self, request_id: str) -> List[TransportRequestVersion]:
        rows = [r for r in self.config.transport_requests.values() if r.transport_request_id == request_id]
        rows.sort(key=lambda r: r.version)
        return rows

    def _request_version(self, request_id: str, version: int) -> Optional[TransportRequestVersion]:
        return self.config.transport_requests.get(_row_key(request_id, version))

    def _tr_current_version(self, request_id: str) -> int:
        rows = self._tr_rows(request_id)
        return rows[-1].version if rows else 0

    @staticmethod
    def _tr_wire(row: TransportRequestVersion) -> Dict[str, object]:
        return {
            "transport_request_id": row.transport_request_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "sale_id": row.sale_id,
            "sale_result_id": row.sale_result_id,
            "sale_result_version": row.sale_result_version,
            "sale_lot_id": row.sale_lot_id,
            "sale_eligibility_version": row.sale_eligibility_version,
            "animal_id": row.animal_id,
            "buyer_id": row.buyer_id,
            "head_count": row.head_count,
            "pickup_location": row.pickup_location,
            "delivery_location": row.delivery_location,
            "pickup_window_start": row.pickup_window_start,
            "pickup_window_end": row.pickup_window_end,
            "transport_status": row.transport_status,
            "cancellation_reason": row.cancellation_reason,
            "special_handling": row.special_handling,
            "requested_at": row.requested_at,
        }

    def _tr_view(self, row: TransportRequestVersion) -> Dict[str, object]:
        data = self._tr_wire(row)
        data["received_at"] = row.received_at
        data["is_current"] = row.version == self._tr_current_version(row.transport_request_id)
        return data

    def _tr_wire_equal(self, row: TransportRequestVersion, candidate: Dict[str, object]) -> bool:
        for field, value in self._tr_wire(row).items():
            if not _values_equal(field, value, candidate.get(field)):
                return False
        return True

    # -- assignments --------------------------------------------------------

    def _assignment_view(self, row: DispatchAssignment) -> Dict[str, object]:
        return {
            "assignment_id": row.assignment_id,
            "transport_request_id": row.transport_request_id,
            "transport_request_version": row.transport_request_version,
            "truck_id": row.truck_id,
            "trailer_id": row.trailer_id,
            "driver_id": row.driver_id,
            "assigned_at": row.assigned_at,
            "status": row.status,
            "cancelled_at": row.cancelled_at,
            "cancellation_reason": row.cancellation_reason,
            "is_stale": row.transport_request_version != self._tr_current_version(row.transport_request_id),
        }

    # -- pickup custody -----------------------------------------------------

    def _pickup_rows_for_request(self, request_id: str) -> List[PickupCustody]:
        rows = [r for r in self.config.pickups.values() if r.transport_request_id == request_id]
        rows.sort(key=lambda r: (r.pickup_custody_id, r.version))
        return rows

    def _pickup_versions(self, pickup_custody_id: str) -> List[PickupCustody]:
        rows = [r for r in self.config.pickups.values() if r.pickup_custody_id == pickup_custody_id]
        rows.sort(key=lambda r: r.version)
        return rows

    def _current_pickup(self, pickup_custody_id: str) -> Optional[PickupCustody]:
        rows = self._pickup_versions(pickup_custody_id)
        return rows[-1] if rows else None

    @staticmethod
    def _latest_by_recorded_at(rows: List[object], id_field: str) -> Optional[object]:
        if not rows:
            return None
        ordered = sorted(
            rows,
            key=lambda r: (
                _parse_instant(getattr(r, "recorded_at"), "recorded_at"),
                getattr(r, id_field),
            ),
        )
        return ordered[-1]

    def _latest_pickup_for_request(self, request_id: str) -> Optional[PickupCustody]:
        current: Dict[str, PickupCustody] = {}
        for row in self._pickup_rows_for_request(request_id):
            current[row.pickup_custody_id] = row
        latest = self._latest_by_recorded_at(list(current.values()), "pickup_custody_id")
        return latest  # type: ignore[return-value]

    def _pickup_for_request_version(self, request_id: str, version: int) -> Optional[PickupCustody]:
        current: Dict[str, PickupCustody] = {}
        for row in self._pickup_rows_for_request(request_id):
            if row.transport_request_version == version:
                current[row.pickup_custody_id] = row
        latest = self._latest_by_recorded_at(list(current.values()), "pickup_custody_id")
        return latest  # type: ignore[return-value]

    @staticmethod
    def _pickup_view(row: PickupCustody) -> Dict[str, object]:
        return row.model_dump()

    # -- delivery custody ---------------------------------------------------

    def _delivery_versions(self, delivery_custody_id: str) -> List[DeliveryCustody]:
        rows = [r for r in self.config.deliveries.values() if r.delivery_custody_id == delivery_custody_id]
        rows.sort(key=lambda r: r.version)
        return rows

    def _current_delivery(self, delivery_custody_id: str) -> Optional[DeliveryCustody]:
        rows = self._delivery_versions(delivery_custody_id)
        return rows[-1] if rows else None

    def _latest_delivery_for_pickup(self, pickup_custody_id: str) -> Optional[DeliveryCustody]:
        current: Dict[str, DeliveryCustody] = {}
        for row in sorted(
            [r for r in self.config.deliveries.values() if r.pickup_custody_id == pickup_custody_id],
            key=lambda r: (r.delivery_custody_id, r.version),
        ):
            current[row.delivery_custody_id] = row
        latest = self._latest_by_recorded_at(list(current.values()), "delivery_custody_id")
        return latest  # type: ignore[return-value]

    def _deliveries_for_pickup(self, pickup_custody_id: str) -> List[DeliveryCustody]:
        rows = [r for r in self.config.deliveries.values() if r.pickup_custody_id == pickup_custody_id]
        rows.sort(key=lambda r: (r.delivery_custody_id, r.version))
        return rows

    @staticmethod
    def _delivery_view(row: DeliveryCustody) -> Dict[str, object]:
        return row.model_dump()

    # -- delivery confirmations --------------------------------------------

    def _confirmation_versions(self, confirmation_id: str) -> List[DeliveryConfirmation]:
        rows = [r for r in self.config.delivery_confirmations.values() if r.delivery_confirmation_id == confirmation_id]
        rows.sort(key=lambda r: r.version)
        return rows

    def _confirmation_current(self, confirmation_id: str) -> Optional[DeliveryConfirmation]:
        rows = self._confirmation_versions(confirmation_id)
        return rows[-1] if rows else None

    @staticmethod
    def _confirmation_wire(row: DeliveryConfirmation) -> Dict[str, object]:
        return {
            "delivery_confirmation_id": row.delivery_confirmation_id,
            "version": row.version,
            "supersedes_version": row.supersedes_version,
            "transport_request_id": row.transport_request_id,
            "transport_request_version": row.transport_request_version,
            "sale_lot_id": row.sale_lot_id,
            "animal_id": row.animal_id,
            "pickup_at": row.pickup_at,
            "delivered_at": row.delivered_at,
            "delivery_status": row.delivery_status,
            "exception_code": row.exception_code,
            "driver_id": row.driver_id,
            "trailer_id": row.trailer_id,
            "head_count_delivered": row.head_count_delivered,
        }

    _CONFIRMATION_COMPARE_FIELDS = (
        "transport_request_id",
        "transport_request_version",
        "sale_lot_id",
        "animal_id",
        "pickup_at",
        "delivered_at",
        "delivery_status",
        "exception_code",
        "driver_id",
        "trailer_id",
        "head_count_delivered",
    )

    def _open_confirmation(self, request_id: str) -> Optional[DeliveryConfirmation]:
        current: Dict[str, DeliveryConfirmation] = {}
        for row in sorted(
            [r for r in self.config.delivery_confirmations.values() if r.transport_request_id == request_id],
            key=lambda r: (r.delivery_confirmation_id, r.version),
        ):
            current[row.delivery_confirmation_id] = row
        open_rows = [r for r in current.values() if r.delivery_status != "VOID"]
        if not open_rows:
            return None
        open_rows.sort(key=lambda r: (_parse_instant(r.exported_at, "exported_at"), r.delivery_confirmation_id))
        return open_rows[-1]

    def _project(self, pickup: PickupCustody, delivery: DeliveryCustody) -> Optional[Dict[str, object]]:
        request = self._request_version(pickup.transport_request_id, pickup.transport_request_version)
        if request is None:
            return None
        return {
            "transport_request_id": pickup.transport_request_id,
            "transport_request_version": pickup.transport_request_version,
            "sale_lot_id": request.sale_lot_id,
            "animal_id": request.animal_id,
            "pickup_at": pickup.pickup_at,
            "delivered_at": delivery.delivered_at,
            "delivery_status": delivery.status,
            "exception_code": delivery.exception_code,
            "driver_id": pickup.driver_id,
            "trailer_id": pickup.trailer_id,
            "head_count_delivered": delivery.head_count_delivered,
        }

    def _current_projection(self, request_id: str) -> Optional[Dict[str, object]]:
        pickup = self._latest_pickup_for_request(request_id)
        if pickup is None:
            return None
        delivery = self._latest_delivery_for_pickup(pickup.pickup_custody_id)
        if delivery is None:
            return None
        return self._project(pickup, delivery)

    def _confirmation_is_current(self, row: DeliveryConfirmation) -> bool:
        current = self._confirmation_current(row.delivery_confirmation_id)
        return current is not None and current.version == row.version

    def _confirmation_is_stale(self, row: DeliveryConfirmation) -> bool:
        if row.delivery_status == "VOID":
            return False
        if not self._confirmation_is_current(row):
            return False
        wire = self._confirmation_wire(row)
        projection = self._current_projection(row.transport_request_id)
        if projection is None:
            return True
        for field in self._CONFIRMATION_COMPARE_FIELDS:
            if not _values_equal(field, wire[field], projection.get(field)):
                return True
        current_request = self._request_version(
            row.transport_request_id, self._tr_current_version(row.transport_request_id)
        )
        if current_request is not None and (
            current_request.sale_lot_id != row.sale_lot_id or current_request.animal_id != row.animal_id
        ):
            return True
        return False

    def _confirmation_view(self, row: DeliveryConfirmation) -> Dict[str, object]:
        data = self._confirmation_wire(row)
        data["exported_at"] = row.exported_at
        data["is_current"] = self._confirmation_is_current(row)
        data["is_stale"] = self._confirmation_is_stale(row)
        return data

    def _sync_confirmation_flags(self) -> None:
        for confirmation_id in sorted({r.delivery_confirmation_id for r in self.config.delivery_confirmations.values()}):
            rows = self._confirmation_versions(confirmation_id)
            top = rows[-1].version
            for row in rows:
                row.is_current = row.version == top
            for row in rows:
                row.is_stale = self._confirmation_is_stale(row)

    # -- id allocation ------------------------------------------------------

    def _next_assignment_id(self) -> str:
        while True:
            self.config.assignment_seq += 1
            candidate = "ASN-2026-{:04d}".format(self.config.assignment_seq)
            if candidate not in self.config.assignments:
                return candidate

    def _next_pickup_id(self) -> str:
        while True:
            self.config.pickup_seq += 1
            candidate = "PCUS-2026-{:04d}".format(self.config.pickup_seq)
            if not any(r.pickup_custody_id == candidate for r in self.config.pickups.values()):
                return candidate

    def _next_delivery_id(self) -> str:
        while True:
            self.config.delivery_seq += 1
            candidate = "DCUS-2026-{:04d}".format(self.config.delivery_seq)
            if not any(r.delivery_custody_id == candidate for r in self.config.deliveries.values()):
                return candidate

    def _next_confirmation_id(self) -> str:
        while True:
            self.config.confirmation_seq += 1
            candidate = "DCON-2026-{:04d}".format(self.config.confirmation_seq)
            if not any(r.delivery_confirmation_id == candidate for r in self.config.delivery_confirmations.values()):
                return candidate

    # -- shared resource validation ----------------------------------------

    def _active_truck(self, truck_id: str) -> Truck:
        truck = self.config.trucks.get(truck_id)
        if truck is None:
            raise _Refusal("NOT_FOUND", "Unknown truck_id {}; use list_reference_data".format(truck_id), "truck_id")
        if not truck.active:
            raise _Refusal("INACTIVE_RESOURCE", "Truck {} is not active".format(truck_id), "truck_id")
        return truck

    def _active_trailer(self, trailer_id: str) -> Trailer:
        trailer = self.config.trailers.get(trailer_id)
        if trailer is None:
            raise _Refusal("NOT_FOUND", "Unknown trailer_id {}; use list_reference_data".format(trailer_id), "trailer_id")
        if not trailer.active:
            raise _Refusal("INACTIVE_RESOURCE", "Trailer {} is not active".format(trailer_id), "trailer_id")
        if trailer.trailer_type != "LIVESTOCK":
            raise _Refusal(
                "TRAILER_NOT_LIVESTOCK",
                "Trailer {} has trailer_type {}; only LIVESTOCK trailers may carry a fair lot".format(
                    trailer_id, trailer.trailer_type
                ),
                "trailer_id",
            )
        return trailer

    def _active_driver(self, driver_id: str) -> Driver:
        driver = self.config.drivers.get(driver_id)
        if driver is None:
            raise _Refusal("NOT_FOUND", "Unknown driver_id {}; use list_reference_data".format(driver_id), "driver_id")
        if not driver.active:
            raise _Refusal("INACTIVE_RESOURCE", "Driver {} is not active".format(driver_id), "driver_id")
        return driver

    @staticmethod
    def _require_cdl(truck: Truck, driver: Driver, local_date: date) -> None:
        if not truck.cdl_required:
            return
        if driver.cdl_class is None or driver.cdl_expires_on is None:
            raise _Refusal(
                "CDL_REQUIRED",
                "Truck {} requires a CDL driver; driver {} holds no CDL".format(truck.truck_id, driver.driver_id),
                "driver_id",
            )
        expiry = _parse_date(driver.cdl_expires_on, "cdl_expires_on")
        if expiry < local_date:
            raise _Refusal(
                "CDL_EXPIRED",
                "Driver {} CDL expires {} which is before the required date {} (America/Chicago); use a driver whose CDL is valid through that date".format(
                    driver.driver_id, driver.cdl_expires_on, local_date.isoformat()
                ),
                "driver_id",
            )

    # -- custody helpers ----------------------------------------------------

    def _authorized_head_count(self, pickup: PickupCustody) -> int:
        request = self._request_version(pickup.transport_request_id, pickup.transport_request_version)
        if request is None:
            raise _Refusal(
                "NOT_FOUND",
                "Transport request {} version {} cited by pickup {} was not found".format(
                    pickup.transport_request_id, pickup.transport_request_version, pickup.pickup_custody_id
                ),
                "pickup_custody_id",
            )
        return request.head_count

    def _validate_delivery_outcome(
        self,
        pickup: PickupCustody,
        delivery_status: str,
        delivered_at: Optional[str],
        head_count_delivered: int,
        exception_code: Optional[str],
        exception_note: Optional[str],
        received_by_name: str,
    ) -> Dict[str, object]:
        authorized = self._authorized_head_count(pickup)
        picked_up = pickup.head_count_picked_up
        status = _req_enum(delivery_status, "delivery_status", DELIVERY_CUSTODY_STATUSES)
        receiver = _req_str(received_by_name, "received_by_name")
        count = _req_int(head_count_delivered, "head_count_delivered", minimum=0)
        note = _opt_str(exception_note, "exception_note")
        code = _opt_str(exception_code, "exception_code")

        if status == "DELIVERED":
            if delivered_at is None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "delivered_at is required when delivery_status is DELIVERED",
                    "delivered_at",
                )
            delivered = _parse_instant(delivered_at, "delivered_at")
            pickup_instant = _parse_instant(pickup.pickup_at, "pickup_at")
            if delivered < pickup_instant:
                raise _Refusal(
                    "CAUSAL_TIME_ERROR",
                    "delivered_at {} cannot precede pickup_at {}".format(delivered_at, pickup.pickup_at),
                    "delivered_at",
                )
            if delivered > self._now():
                raise _Refusal(
                    "CAUSAL_TIME_ERROR",
                    "delivered_at {} cannot be after current_time {}".format(delivered_at, self.config.current_time),
                    "delivered_at",
                )
            if count != authorized:
                raise _Refusal(
                    "COUNT_ERROR",
                    "DELIVERED requires head_count_delivered equal to the authorized head_count {}; accept {} head as EXCEPTION instead".format(
                        authorized, count
                    ),
                    "head_count_delivered",
                )
            if count > picked_up:
                raise _Refusal(
                    "COUNT_ERROR",
                    "head_count_delivered {} cannot exceed head_count_picked_up {}".format(count, picked_up),
                    "head_count_delivered",
                )
            if code is not None or note is not None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "exception_code and exception_note must be null when delivery_status is DELIVERED",
                    "exception_code" if code is not None else "exception_note",
                )
            return {
                "status": "DELIVERED",
                "delivered_at": delivered_at,
                "head_count_delivered": count,
                "exception_code": None,
                "exception_note": None,
                "received_by_name": receiver,
            }

        # EXCEPTION path
        if delivered_at is not None:
            raise _Refusal(
                "VALIDATION_ERROR",
                "delivered_at must be null when delivery_status is EXCEPTION",
                "delivered_at",
            )
        if code is None or code not in EXCEPTION_CODES:
            raise _Refusal(
                "INVALID_EXCEPTION_CODE",
                "exception_code must be one of {}".format(", ".join(EXCEPTION_CODES)),
                "exception_code",
            )
        limit = min(authorized, picked_up)
        if count > limit:
            raise _Refusal(
                "COUNT_ERROR",
                "EXCEPTION requires head_count_delivered between 0 and {} (min of authorized and picked up)".format(limit),
                "head_count_delivered",
            )
        if code == "OTHER" and (note is None or note.strip() == ""):
            raise _Refusal(
                "NOTE_REQUIRED",
                "exception_note must be non-empty text when exception_code is OTHER",
                "exception_note",
            )
        return {
            "status": "EXCEPTION",
            "delivered_at": None,
            "head_count_delivered": count,
            "exception_code": code,
            "exception_note": note,
            "received_by_name": receiver,
        }

    # ==================================================================
    # Public tools
    # ==================================================================

    @tool
    def import_transport_request(
        self,
        transport_request_id: str,
        version: int,
        supersedes_version: Optional[int],
        sale_id: str,
        sale_result_id: str,
        sale_result_version: int,
        sale_lot_id: str,
        sale_eligibility_version: int,
        animal_id: str,
        buyer_id: str,
        head_count: int,
        pickup_location: str,
        delivery_location: str,
        pickup_window_start: DatetimeStr,
        pickup_window_end: DatetimeStr,
        transport_status: Literal["REQUESTED", "CANCELLED"],
        cancellation_reason: Optional[str],
        special_handling: Optional[str],
        requested_at: DatetimeStr,
    ) -> dict:
        """Receive one flat HeartlandLivestockAuction transport-request wire and retain it verbatim.

        The call does not require a local sale, eligibility, health or buyer record. A version
        greater than 1 must name the immediately preceding version, which must already be stored.
        The highest stored version becomes current; a lower version arriving late is retained as
        history only. An exact duplicate or a conflicting re-use of a stored version writes nothing.

        Args:
            transport_request_id: Peer-owned business object ID, exact and case-sensitive.
            version: Version number, at least 1.
            supersedes_version: Null on version 1; otherwise version - 1, which must already exist.
            sale_id: Auction sale reference.
            sale_result_id: Auction sale-result reference.
            sale_result_version: Exact sale-result version cited, at least 1.
            sale_lot_id: Sale lot identity.
            sale_eligibility_version: Exact sale-eligibility version cited, at least 1.
            animal_id: Animal identity.
            buyer_id: Buyer identity; not carried on the delivery confirmation.
            head_count: Authorized head count, greater than 0.
            pickup_location: Exact pickup location code, normally LOADING-DOCK.
            delivery_location: Exact delivery location code, normally HARTINGTON-FEEDLOT.
            pickup_window_start: ISO 8601 timezone-aware start of the planned pickup window.
            pickup_window_end: ISO 8601 timezone-aware end of the planned pickup window, after the start.
            transport_status: REQUESTED or CANCELLED.
            cancellation_reason: Null unless transport_status is CANCELLED.
            special_handling: Free-text handling note or null.
            requested_at: ISO 8601 timezone-aware instant the auction requested the move.

        Returns:
            The stored version with every wire field plus received_at and is_current. Use
            transport_request_id with get_transport_status before dispatch.
        """
        try:
            request_id = _req_str(transport_request_id, "transport_request_id")
            request_version = _req_int(version, "version", minimum=1)
            predecessor = (
                None
                if supersedes_version is None
                else _req_int(supersedes_version, "supersedes_version", minimum=1)
            )
            sale_ref = _req_str(sale_id, "sale_id")
            result_ref = _req_str(sale_result_id, "sale_result_id")
            result_version = _req_int(sale_result_version, "sale_result_version", minimum=1)
            lot_id = _req_str(sale_lot_id, "sale_lot_id")
            eligibility_version = _req_int(sale_eligibility_version, "sale_eligibility_version", minimum=1)
            animal = _req_str(animal_id, "animal_id")
            buyer = _req_str(buyer_id, "buyer_id")
            heads = _req_int(head_count, "head_count", minimum=1)
            pickup_code = _req_str(pickup_location, "pickup_location")
            delivery_code = _req_str(delivery_location, "delivery_location")
            window_start = _parse_instant(pickup_window_start, "pickup_window_start")
            window_end = _parse_instant(pickup_window_end, "pickup_window_end")
            status = _req_enum(transport_status, "transport_status", TRANSPORT_STATUSES)
            cancel_reason = _opt_str(cancellation_reason, "cancellation_reason")
            handling = _opt_str(special_handling, "special_handling")
            _parse_instant(requested_at, "requested_at")

            if window_end <= window_start:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "pickup_window_end must be after pickup_window_start",
                    "pickup_window_end",
                )
            if request_version == 1:
                if predecessor is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "supersedes_version must be null on version 1",
                        "supersedes_version",
                    )
            else:
                if predecessor is None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "supersedes_version must be {} on version {}".format(request_version - 1, request_version),
                        "supersedes_version",
                    )
                if predecessor != request_version - 1:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "supersedes_version must name the immediate predecessor {} on version {}".format(
                            request_version - 1, request_version
                        ),
                        "supersedes_version",
                    )
                if self._request_version(request_id, predecessor) is None:
                    raise _Refusal(
                        "PREDECESSOR_NOT_FOUND",
                        "Transport request {} version {} has not been received; version {} cannot be recorded yet".format(
                            request_id, predecessor, request_version
                        ),
                        "supersedes_version",
                    )
            if status == "REQUESTED" and cancel_reason is not None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "cancellation_reason must be null unless transport_status is CANCELLED",
                    "cancellation_reason",
                )

            candidate = {
                "transport_request_id": request_id,
                "version": request_version,
                "supersedes_version": predecessor,
                "sale_id": sale_ref,
                "sale_result_id": result_ref,
                "sale_result_version": result_version,
                "sale_lot_id": lot_id,
                "sale_eligibility_version": eligibility_version,
                "animal_id": animal,
                "buyer_id": buyer,
                "head_count": heads,
                "pickup_location": pickup_code,
                "delivery_location": delivery_code,
                "pickup_window_start": pickup_window_start,
                "pickup_window_end": pickup_window_end,
                "transport_status": status,
                "cancellation_reason": cancel_reason,
                "special_handling": handling,
                "requested_at": requested_at,
            }

            existing = self._request_version(request_id, request_version)
            if existing is not None:
                if self._tr_wire_equal(existing, candidate):
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        "Transport request {} version {} already exists with identical values".format(
                            request_id, request_version
                        ),
                        "transport_request_id",
                    )
                raise _Refusal(
                    "CONFLICT",
                    "Transport request {} version {} already exists with different values; send a new version instead".format(
                        request_id, request_version
                    ),
                    "transport_request_id",
                )

            row = TransportRequestVersion(
                **candidate,
                received_at=self.config.current_time,
                is_current=True,
            )
            for stored in self._tr_rows(request_id):
                stored.is_current = False
            self.config.transport_requests[_row_key(request_id, request_version)] = row
            return self._tr_view(row)
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def list_transport_requests(
        self,
        transport_request_id: Optional[str] = None,
        transport_status: Optional[Literal["REQUESTED", "CANCELLED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List stored transport-request versions with their wire values, receipt time and currentness.

        Read-only. Filters combine; an omitted filter does not restrict. Every stored version is
        returned, ordered by transport_request_id then version. A status filter matches the
        version's own transport_status, so a cancelled version and its requested predecessor are
        both discoverable.

        Args:
            transport_request_id: Optional exact transport_request_id filter; returns all its versions.
            transport_status: Optional exact REQUESTED or CANCELLED filter.
            current_only: When true, return only the highest version of each transport_request_id.

        Returns:
            An object with items (each carrying every wire field plus received_at and is_current)
            and total, the number of returned versions.
        """
        try:
            request_filter = _opt_str(transport_request_id, "transport_request_id")
            status_filter = (
                None
                if transport_status is None
                else _req_enum(transport_status, "transport_status", TRANSPORT_STATUSES)
            )
            only_current = _req_bool(current_only, "current_only")
            rows = sorted(
                self.config.transport_requests.values(),
                key=lambda r: (r.transport_request_id, r.version),
            )
            items: List[Dict[str, object]] = []
            for row in rows:
                if request_filter is not None and row.transport_request_id != request_filter:
                    continue
                if status_filter is not None and row.transport_status != status_filter:
                    continue
                view = self._tr_view(row)
                if only_current and not view["is_current"]:
                    continue
                items.append(view)
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def get_transport_status(self, transport_request_id: str) -> dict:
        """Show one transport request's whole local picture: request, assignments, custody and confirmations.

        Read-only. Use it before dispatch, pickup, delivery, correction or export. Confirmations
        report is_current and is_stale computed against the custody and request that exist now.

        Args:
            transport_request_id: Exact transport_request_id whose local picture is requested.

        Returns:
            An object with current_request, assignments, pickup_custodies, delivery_custodies and
            confirmations lists, ordered by record identifier then version.
        """
        try:
            request_id = _req_str(transport_request_id, "transport_request_id")
            rows = self._tr_rows(request_id)
            if not rows:
                raise _Refusal(
                    "NOT_FOUND",
                    "No transport request versions exist for transport_request_id {}".format(request_id),
                    "transport_request_id",
                )
            assignments = [
                self._assignment_view(a)
                for a in sorted(
                    [a for a in self.config.assignments.values() if a.transport_request_id == request_id],
                    key=lambda a: a.assignment_id,
                )
            ]
            confirmations = [
                self._confirmation_view(c)
                for c in sorted(
                    [c for c in self.config.delivery_confirmations.values() if c.transport_request_id == request_id],
                    key=lambda c: (c.delivery_confirmation_id, c.version),
                )
            ]
            return {
                "transport_request_id": request_id,
                "current_request": self._tr_view(rows[-1]),
                "assignments": assignments,
                "pickup_custodies": [self._pickup_view(p) for p in self._pickup_rows_for_request(request_id)],
                "delivery_custodies": [
                    self._delivery_view(d)
                    for d in sorted(
                        [
                            d
                            for d in self.config.deliveries.values()
                            if d.transport_request_id == request_id
                        ],
                        key=lambda d: (d.pickup_custody_id, d.delivery_custody_id, d.version),
                    )
                ],
                "confirmations": confirmations,
            }
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def list_reference_data(self) -> dict:
        """List the active trucks, trailers and drivers plus shared locations and local exception codes.

        Read-only discovery for dispatch and custody: use the returned identifiers as the truck_id,
        trailer_id and driver_id arguments of assign_dispatch, and pick an exception_code for an
        EXCEPTION delivery. Driver records include CDL class and expiry; trailers include the
        generic head capacity used because the transport request carries no species.

        Returns:
            An object with trucks, trailers, drivers, locations and exception_codes lists, each
            item carrying its identifier, descriptive fields and operational flags.
        """
        try:
            trucks = [
                {
                    "truck_id": t.truck_id,
                    "plate": t.plate,
                    "configuration": t.configuration,
                    "cdl_required": t.cdl_required,
                    "active": t.active,
                }
                for t in sorted(self.config.trucks.values(), key=lambda t: t.truck_id)
                if t.active
            ]
            trailers = [
                {
                    "trailer_id": t.trailer_id,
                    "plate": t.plate,
                    "trailer_type": t.trailer_type,
                    "head_capacity": t.head_capacity,
                    "active": t.active,
                }
                for t in sorted(self.config.trailers.values(), key=lambda t: t.trailer_id)
                if t.active
            ]
            drivers = [
                {
                    "driver_id": d.driver_id,
                    "name": d.name,
                    "cdl_class": d.cdl_class,
                    "cdl_expires_on": d.cdl_expires_on,
                    "active": d.active,
                }
                for d in sorted(self.config.drivers.values(), key=lambda d: d.driver_id)
                if d.active
            ]
            locations = [
                {
                    "location_code": loc.location_code,
                    "display_name": loc.display_name,
                    "role": loc.role,
                }
                for loc in sorted(self.config.locations.values(), key=lambda loc: loc.location_code)
            ]
            exception_codes = [
                {"code": code.code, "description": code.description}
                for code in sorted(self.config.exception_codes.values(), key=lambda c: c.code)
            ]
            return {
                "trucks": trucks,
                "trailers": trailers,
                "drivers": drivers,
                "locations": locations,
                "exception_codes": exception_codes,
            }
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def assign_dispatch(
        self,
        transport_request_id: str,
        transport_request_version: int,
        truck_id: str,
        trailer_id: str,
        driver_id: str,
    ) -> dict:
        """Bind the current REQUESTED transport-request version to an active truck, trailer and driver.

        The cited version must be the current one and still REQUESTED. The trailer must be
        LIVESTOCK with head_capacity at least the authorized head_count. An active assignment for
        the same truck, trailer or driver must not overlap the request pickup window, treated as
        the half-open interval [pickup_window_start, pickup_window_end); cancelled assignments
        release their resources. A truck that requires a CDL needs a driver whose CDL expires on or
        after the pickup-window start date in America/Chicago. Only a local plan is created; no
        wire is emitted and no custody changes.

        Args:
            transport_request_id: Received transport request business ID.
            transport_request_version: Exact request version to bind; must be current and REQUESTED.
            truck_id: Active truck ID from list_reference_data.
            trailer_id: Active LIVESTOCK trailer ID from list_reference_data.
            driver_id: Active driver ID from list_reference_data.

        Returns:
            The new assignment with assignment_id, resources, assigned_at, status ACTIVE and
            is_stale. Pass assignment_id to record_pickup_custody or cancel_dispatch.
        """
        try:
            request_id = _req_str(transport_request_id, "transport_request_id")
            request_version = _req_int(transport_request_version, "transport_request_version", minimum=1)
            truck_key = _req_str(truck_id, "truck_id")
            trailer_key = _req_str(trailer_id, "trailer_id")
            driver_key = _req_str(driver_id, "driver_id")

            rows = self._tr_rows(request_id)
            if not rows:
                raise _Refusal(
                    "NOT_FOUND",
                    "No transport request versions exist for transport_request_id {}".format(request_id),
                    "transport_request_id",
                )
            request = self._request_version(request_id, request_version)
            if request is None:
                raise _Refusal(
                    "REQUEST_VERSION_NOT_FOUND",
                    "Transport request {} version {} has not been received".format(request_id, request_version),
                    "transport_request_version",
                )
            current = rows[-1]
            if current.version != request_version:
                raise _Refusal(
                    "REQUEST_VERSION_NOT_CURRENT",
                    "Version {} of {} is not current; the current version is {} - dispatch that version instead".format(
                        request_version, request_id, current.version
                    ),
                    "transport_request_version",
                )
            if request.transport_status != "REQUESTED":
                raise _Refusal(
                    "REQUEST_NOT_REQUESTED",
                    "Transport request {} version {} is {} and cannot be dispatched".format(
                        request_id, request_version, request.transport_status
                    ),
                    "transport_request_id",
                )

            truck = self._active_truck(truck_key)
            trailer = self._active_trailer(trailer_key)
            driver = self._active_driver(driver_key)
            if trailer.head_capacity < request.head_count:
                raise _Refusal(
                    "CAPACITY_EXCEEDED",
                    "Trailer {} head_capacity {} is below the authorized head_count {}".format(
                        trailer_key, trailer.head_capacity, request.head_count
                    ),
                    "trailer_id",
                )
            window_start = _parse_instant(request.pickup_window_start, "pickup_window_start")
            window_end = _parse_instant(request.pickup_window_end, "pickup_window_end")
            self._require_cdl(truck, driver, window_start.astimezone(_CHICAGO).date())

            for assignment in sorted(self.config.assignments.values(), key=lambda a: a.assignment_id):
                if assignment.status != "ACTIVE":
                    continue
                if (
                    assignment.transport_request_id == request_id
                    and assignment.transport_request_version == request_version
                ):
                    raise _Refusal(
                        "DUPLICATE_ASSIGNMENT",
                        "Transport request {} version {} already has active assignment {}; cancel it before reassigning".format(
                            request_id, request_version, assignment.assignment_id
                        ),
                        "transport_request_id",
                    )

            for assignment in sorted(self.config.assignments.values(), key=lambda a: a.assignment_id):
                if assignment.status != "ACTIVE":
                    continue
                other = self._request_version(assignment.transport_request_id, assignment.transport_request_version)
                if other is None:
                    continue
                other_start = _parse_instant(other.pickup_window_start, "pickup_window_start")
                other_end = _parse_instant(other.pickup_window_end, "pickup_window_end")
                if not (other_start < window_end and window_start < other_end):
                    continue
                checks = (
                    ("truck_id", truck_key, "Truck", assignment.truck_id),
                    ("trailer_id", trailer_key, "Trailer", assignment.trailer_id),
                    ("driver_id", driver_key, "Driver", assignment.driver_id),
                )
                for field, value, label, assigned_value in checks:
                    if assigned_value == value:
                        raise _Refusal(
                            "RESOURCE_CONFLICT",
                            "{} {} is already assigned to overlapping pickup window {} .. {} by assignment {}".format(
                                label,
                                value,
                                other.pickup_window_start,
                                other.pickup_window_end,
                                assignment.assignment_id,
                            ),
                            field,
                        )

            assignment_id = self._next_assignment_id()
            row = DispatchAssignment(
                assignment_id=assignment_id,
                transport_request_id=request_id,
                transport_request_version=request_version,
                truck_id=truck_key,
                trailer_id=trailer_key,
                driver_id=driver_key,
                assigned_at=self.config.current_time,
                status="ACTIVE",
                cancelled_at=None,
                cancellation_reason=None,
                is_stale=False,
            )
            self.config.assignments[assignment_id] = row
            return self._assignment_view(row)
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def cancel_dispatch(self, assignment_id: str, cancellation_reason: str) -> dict:
        """Release a planned assignment before any active pickup custody exists.

        Cancelling frees the truck, trailer and driver for another assignment and emits no wire;
        no peer record changes. The assignment must still be ACTIVE and must not have active
        pickup custody against it.

        Args:
            assignment_id: Local assignment ID to release, from assign_dispatch or get_transport_status.
            cancellation_reason: Required non-empty reason recorded with the cancelled assignment.

        Returns:
            The cancelled assignment with status CANCELLED, cancelled_at, cancellation_reason and
            is_stale.
        """
        try:
            key = _req_str(assignment_id, "assignment_id")
            reason = _req_str(cancellation_reason, "cancellation_reason")
            assignment = self.config.assignments.get(key)
            if assignment is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "No assignment exists for assignment_id {}; use get_transport_status".format(key),
                    "assignment_id",
                )
            if assignment.status != "ACTIVE":
                raise _Refusal(
                    "ALREADY_CANCELLED",
                    "Assignment {} is already CANCELLED".format(key),
                    "assignment_id",
                )
            for pickup in self.config.pickups.values():
                if pickup.assignment_id != key:
                    continue
                current = self._current_pickup(pickup.pickup_custody_id)
                if current is not None and current.status == "ACTIVE":
                    raise _Refusal(
                        "ACTIVE_PICKUP_EXISTS",
                        "Assignment cannot be cancelled after active pickup custody {} exists; void that pickup custody first".format(
                            current.pickup_custody_id
                        ),
                        "assignment_id",
                    )
            assignment.status = "CANCELLED"
            assignment.cancelled_at = self.config.current_time
            assignment.cancellation_reason = reason
            return self._assignment_view(assignment)
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def record_pickup_custody(
        self,
        assignment_id: str,
        pickup_at: DatetimeStr,
        head_count_picked_up: int,
        truck_id: str,
        trailer_id: str,
        driver_id: str,
        released_by_name: str,
    ) -> dict:
        """Record physical pickup at the loading dock and create the local custody evidence.

        The assignment must be ACTIVE for the current REQUESTED request version, and no other
        active pickup may exist for the same transport request. pickup_at must be at or after the
        auction's requested_at and the assignment's assigned_at, and no later than current_time.
        The truck, trailer and driver must match the assignment. No wire is emitted.

        Args:
            assignment_id: Active local assignment authorizing the pickup.
            pickup_at: ISO 8601 timezone-aware actual pickup instant.
            head_count_picked_up: Head counted on the trailer, from 1 through the authorized head_count.
            truck_id: Actual truck ID; must match the assignment truck.
            trailer_id: Actual trailer ID; must match the assignment trailer.
            driver_id: Actual driver ID; must match the assignment driver.
            released_by_name: Non-empty name of the fair/auction person releasing custody.

        Returns:
            The new pickup custody version with pickup_custody_id, version 1, ACTIVE status and
            recorded_at. Pass pickup_custody_id to record_delivery_custody.
        """
        try:
            key = _req_str(assignment_id, "assignment_id")
            pickup_instant = _parse_instant(pickup_at, "pickup_at")
            heads = _req_int(head_count_picked_up, "head_count_picked_up", minimum=1)
            truck_key = _req_str(truck_id, "truck_id")
            trailer_key = _req_str(trailer_id, "trailer_id")
            driver_key = _req_str(driver_id, "driver_id")
            releaser = _req_str(released_by_name, "released_by_name")

            assignment = self.config.assignments.get(key)
            if assignment is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "No assignment exists for assignment_id {}; use get_transport_status".format(key),
                    "assignment_id",
                )
            if assignment.status != "ACTIVE":
                raise _Refusal(
                    "ASSIGNMENT_CANCELLED",
                    "Assignment {} is {}; assign dispatch again before recording pickup".format(key, assignment.status),
                    "assignment_id",
                )
            if assignment.transport_request_version != self._tr_current_version(assignment.transport_request_id):
                raise _Refusal(
                    "STALE_ASSIGNMENT",
                    "Assignment cites transport request version {} that is no longer current; re-dispatch the current version".format(
                        assignment.transport_request_version
                    ),
                    "assignment_id",
                )
            request = self._request_version(assignment.transport_request_id, assignment.transport_request_version)
            if request is None or request.transport_status != "REQUESTED":
                raise _Refusal(
                    "REQUEST_NOT_REQUESTED",
                    "Transport request {} version {} is not a current REQUESTED request".format(
                        assignment.transport_request_id, assignment.transport_request_version
                    ),
                    "assignment_id",
                )
            if heads > request.head_count:
                raise _Refusal(
                    "COUNT_ERROR",
                    "head_count_picked_up {} exceeds the authorized head_count {}".format(heads, request.head_count),
                    "head_count_picked_up",
                )
            for existing in self.config.pickups.values():
                if existing.transport_request_id != assignment.transport_request_id:
                    continue
                current = self._current_pickup(existing.pickup_custody_id)
                if current is not None and current.status == "ACTIVE":
                    raise _Refusal(
                        "DUPLICATE_PICKUP",
                        "Active pickup custody {} already exists for transport request {}; correct or void it instead".format(
                            current.pickup_custody_id, assignment.transport_request_id
                        ),
                        "assignment_id",
                    )
            if pickup_instant < _parse_instant(request.requested_at, "requested_at"):
                raise _Refusal(
                    "CAUSAL_TIME_ERROR",
                    "pickup_at {} cannot precede the auction requested_at {}".format(pickup_at, request.requested_at),
                    "pickup_at",
                )
            if pickup_instant < _parse_instant(assignment.assigned_at, "assigned_at"):
                raise _Refusal(
                    "CAUSAL_TIME_ERROR",
                    "pickup_at {} cannot precede the assignment assigned_at {}".format(
                        pickup_at, assignment.assigned_at
                    ),
                    "pickup_at",
                )
            if pickup_instant > self._now():
                raise _Refusal(
                    "CAUSAL_TIME_ERROR",
                    "pickup_at {} cannot be after current_time {}".format(pickup_at, self.config.current_time),
                    "pickup_at",
                )
            if truck_key != assignment.truck_id:
                raise _Refusal(
                    "RESOURCE_MISMATCH",
                    "truck_id {} does not match the assignment truck {}".format(truck_key, assignment.truck_id),
                    "truck_id",
                )
            if trailer_key != assignment.trailer_id:
                raise _Refusal(
                    "RESOURCE_MISMATCH",
                    "trailer_id {} does not match the assignment trailer {}".format(
                        trailer_key, assignment.trailer_id
                    ),
                    "trailer_id",
                )
            if driver_key != assignment.driver_id:
                raise _Refusal(
                    "RESOURCE_MISMATCH",
                    "driver_id {} does not match the assignment driver {}".format(driver_key, assignment.driver_id),
                    "driver_id",
                )

            pickup_id = self._next_pickup_id()
            row = PickupCustody(
                pickup_custody_id=pickup_id,
                version=1,
                supersedes_version=None,
                status="ACTIVE",
                assignment_id=key,
                transport_request_id=assignment.transport_request_id,
                transport_request_version=assignment.transport_request_version,
                pickup_at=pickup_at,
                head_count_picked_up=heads,
                truck_id=truck_key,
                trailer_id=trailer_key,
                driver_id=driver_key,
                released_by_name=releaser,
                voided_at=None,
                void_reason=None,
                recorded_at=self.config.current_time,
            )
            self.config.pickups[_row_key(pickup_id, 1)] = row
            return self._pickup_view(row)
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def correct_pickup_custody(
        self,
        pickup_custody_id: str,
        pickup_at: DatetimeStr,
        head_count_picked_up: int,
        truck_id: str,
        trailer_id: str,
        driver_id: str,
        released_by_name: str,
    ) -> dict:
        """Append a corrected pickup custody version for a wrong time, count, truck, trailer, driver or releaser.

        The current pickup version must still be ACTIVE. The corrected pickup_at must stay at or
        after the request requested_at and the assignment assigned_at, at or before current_time,
        and at or before the current DELIVERED delivery instant when one exists. The corrected
        count must be 1 through the authorized head_count and must not fall below the live head
        already accepted by the current delivery. Corrected resources must be active with a
        LIVESTOCK trailer large enough and, for a CDL truck, a CDL valid on the corrected pickup
        date in America/Chicago. No wire is emitted; export again if a confirmation exists.

        Args:
            pickup_custody_id: Pickup custody business object ID to correct.
            pickup_at: Corrected ISO 8601 timezone-aware pickup instant.
            head_count_picked_up: Corrected head count, 1 through the authorized head_count.
            truck_id: Corrected actual truck ID.
            trailer_id: Corrected actual trailer ID.
            driver_id: Corrected actual driver ID.
            released_by_name: Corrected non-empty releaser name.

        Returns:
            The appended pickup custody version with its new version, supersedes_version and
            recorded_at; the confirmation becomes stale until it is exported again.
        """
        try:
            key = _req_str(pickup_custody_id, "pickup_custody_id")
            pickup_instant = _parse_instant(pickup_at, "pickup_at")
            heads = _req_int(head_count_picked_up, "head_count_picked_up", minimum=1)
            truck_key = _req_str(truck_id, "truck_id")
            trailer_key = _req_str(trailer_id, "trailer_id")
            driver_key = _req_str(driver_id, "driver_id")
            releaser = _req_str(released_by_name, "released_by_name")

            current = self._current_pickup(key)
            if current is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "No pickup custody exists for pickup_custody_id {}; use get_transport_status".format(key),
                    "pickup_custody_id",
                )
            if current.status != "ACTIVE":
                raise _Refusal(
                    "PICKUP_VOIDED",
                    "Pickup custody {} is VOIDED and cannot be corrected; record a new pickup instead".format(key),
                    "pickup_custody_id",
                )
            request = self._request_version(current.transport_request_id, current.transport_request_version)
            if request is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "Transport request {} version {} was not found".format(
                        current.transport_request_id, current.transport_request_version
                    ),
                    "pickup_custody_id",
                )
            assignment = self.config.assignments.get(current.assignment_id)
            if heads > request.head_count:
                raise _Refusal(
                    "COUNT_ERROR",
                    "head_count_picked_up {} exceeds the authorized head_count {}".format(heads, request.head_count),
                    "head_count_picked_up",
                )
            delivery = self._latest_delivery_for_pickup(key)
            if delivery is not None and delivery.status in DELIVERY_CUSTODY_STATUSES:
                if heads < delivery.head_count_delivered:
                    raise _Refusal(
                        "COUNT_ERROR",
                        "head_count_picked_up {} cannot be below the live head already accepted {}".format(
                            heads, delivery.head_count_delivered
                        ),
                        "head_count_picked_up",
                    )
                if (
                    delivery.status == "DELIVERED"
                    and delivery.delivered_at is not None
                    and pickup_instant > _parse_instant(delivery.delivered_at, "delivered_at")
                ):
                    raise _Refusal(
                        "CAUSAL_TIME_ERROR",
                        "Corrected pickup_at cannot be after the active delivery delivered_at {}".format(
                            delivery.delivered_at
                        ),
                        "pickup_at",
                    )
            if pickup_instant < _parse_instant(request.requested_at, "requested_at"):
                raise _Refusal(
                    "CAUSAL_TIME_ERROR",
                    "pickup_at {} cannot precede the auction requested_at {}".format(pickup_at, request.requested_at),
                    "pickup_at",
                )
            if assignment is not None and pickup_instant < _parse_instant(assignment.assigned_at, "assigned_at"):
                raise _Refusal(
                    "CAUSAL_TIME_ERROR",
                    "pickup_at {} cannot precede the assignment assigned_at {}".format(
                        pickup_at, assignment.assigned_at
                    ),
                    "pickup_at",
                )
            if pickup_instant > self._now():
                raise _Refusal(
                    "CAUSAL_TIME_ERROR",
                    "pickup_at {} cannot be after current_time {}".format(pickup_at, self.config.current_time),
                    "pickup_at",
                )
            truck = self._active_truck(truck_key)
            trailer = self._active_trailer(trailer_key)
            driver = self._active_driver(driver_key)
            if trailer.head_capacity < heads:
                raise _Refusal(
                    "CAPACITY_EXCEEDED",
                    "Trailer {} head_capacity {} is below head_count_picked_up {}".format(
                        trailer_key, trailer.head_capacity, heads
                    ),
                    "trailer_id",
                )
            self._require_cdl(truck, driver, pickup_instant.astimezone(_CHICAGO).date())

            row = PickupCustody(
                pickup_custody_id=key,
                version=current.version + 1,
                supersedes_version=current.version,
                status="ACTIVE",
                assignment_id=current.assignment_id,
                transport_request_id=current.transport_request_id,
                transport_request_version=current.transport_request_version,
                pickup_at=pickup_at,
                head_count_picked_up=heads,
                truck_id=truck_key,
                trailer_id=trailer_key,
                driver_id=driver_key,
                released_by_name=releaser,
                voided_at=None,
                void_reason=None,
                recorded_at=self.config.current_time,
            )
            self.config.pickups[_row_key(key, row.version)] = row
            self._sync_confirmation_flags()
            return self._pickup_view(row)
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def void_pickup_custody(self, pickup_custody_id: str, void_reason: str) -> dict:
        """Retire a mistaken active pickup custody, preserving every prior local version.

        The current pickup version must be ACTIVE, with no current delivery custody in DELIVERED
        or EXCEPTION status for that pickup and no current non-VOID delivery confirmation for its
        transport request. Voiding emits no wire; a replacement move needs new pickup and delivery
        custody and a new confirmation identifier.

        Args:
            pickup_custody_id: Pickup custody business object ID to void.
            void_reason: Required non-empty reason recorded with the VOIDED version.

        Returns:
            The appended pickup custody version with status VOIDED, voided_at, void_reason and
            recorded_at, retaining the prior pickup evidence.
        """
        try:
            key = _req_str(pickup_custody_id, "pickup_custody_id")
            reason = _req_str(void_reason, "void_reason")
            current = self._current_pickup(key)
            if current is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "No pickup custody exists for pickup_custody_id {}; use get_transport_status".format(key),
                    "pickup_custody_id",
                )
            if current.status != "ACTIVE":
                raise _Refusal(
                    "ALREADY_VOID",
                    "Pickup custody {} is already VOIDED".format(key),
                    "pickup_custody_id",
                )
            for delivery in self._deliveries_for_pickup(key):
                active = self._current_delivery(delivery.delivery_custody_id)
                if active is not None and active.status in DELIVERY_CUSTODY_STATUSES:
                    raise _Refusal(
                        "ACTIVE_DELIVERY_EXISTS",
                        "Void the active delivery custody {} before voiding pickup custody {}".format(
                            active.delivery_custody_id, key
                        ),
                        "pickup_custody_id",
                    )
            for confirmation in self.config.delivery_confirmations.values():
                if confirmation.transport_request_id != current.transport_request_id:
                    continue
                if not self._confirmation_is_current(confirmation):
                    continue
                if confirmation.delivery_status in DELIVERY_CUSTODY_STATUSES:
                    raise _Refusal(
                        "ACTIVE_CONFIRMATION_EXISTS",
                        "Void delivery confirmation {} before voiding pickup custody {}".format(
                            confirmation.delivery_confirmation_id, key
                        ),
                        "pickup_custody_id",
                    )

            row = PickupCustody(
                pickup_custody_id=key,
                version=current.version + 1,
                supersedes_version=current.version,
                status="VOIDED",
                assignment_id=current.assignment_id,
                transport_request_id=current.transport_request_id,
                transport_request_version=current.transport_request_version,
                pickup_at=current.pickup_at,
                head_count_picked_up=current.head_count_picked_up,
                truck_id=current.truck_id,
                trailer_id=current.trailer_id,
                driver_id=current.driver_id,
                released_by_name=current.released_by_name,
                voided_at=self.config.current_time,
                void_reason=reason,
                recorded_at=self.config.current_time,
            )
            self.config.pickups[_row_key(key, row.version)] = row
            self._sync_confirmation_flags()
            return self._pickup_view(row)
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def record_delivery_custody(
        self,
        pickup_custody_id: str,
        delivery_status: Literal["DELIVERED", "EXCEPTION"],
        delivered_at: Optional[DatetimeStr],
        head_count_delivered: int,
        exception_code: Optional[str],
        exception_note: Optional[str],
        received_by_name: str,
    ) -> dict:
        """Record the delivery outcome at the feedlot and create the local delivery evidence.

        The current pickup custody version must be ACTIVE; the underlying request may be cancelled
        or superseded after pickup. No other current delivery may already exist for that pickup.
        DELIVERED requires a timezone-aware delivered_at at or after pickup_at and no later than
        current_time, head_count_delivered equal to the authorized head_count and no greater than
        the picked-up count, and null exception fields. EXCEPTION requires a null delivered_at, a
        catalog exception_code, a count from 0 through min(authorized, picked up), and a non-empty
        note when the code is OTHER. No wire is emitted.

        Args:
            pickup_custody_id: Current ACTIVE pickup custody business object ID.
            delivery_status: DELIVERED or EXCEPTION.
            delivered_at: ISO 8601 timezone-aware delivery instant for DELIVERED; null for EXCEPTION.
            head_count_delivered: Live head accepted at the destination.
            exception_code: Null for DELIVERED; DEAD_ON_ARRIVAL, INJURY, COUNT_SHORTAGE, WRONG_ANIMAL, BUYER_REFUSED or OTHER for EXCEPTION.
            exception_note: Null for DELIVERED; required non-empty when exception_code is OTHER.
            received_by_name: Non-empty name of the buyer/feedlot person receiving custody.

        Returns:
            The new delivery custody version with delivery_custody_id, version 1, status and
            recorded_at. Export the confirmation for the transport request id next.
        """
        try:
            key = _req_str(pickup_custody_id, "pickup_custody_id")
            pickup = self._current_pickup(key)
            if pickup is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "No pickup custody exists for pickup_custody_id {}; use get_transport_status".format(key),
                    "pickup_custody_id",
                )
            if pickup.status != "ACTIVE":
                raise _Refusal(
                    "PICKUP_VOIDED",
                    "Pickup custody {} is VOIDED and cannot receive a delivery".format(key),
                    "pickup_custody_id",
                )
            for delivery in self._deliveries_for_pickup(key):
                active = self._current_delivery(delivery.delivery_custody_id)
                if active is not None and active.status in DELIVERY_CUSTODY_STATUSES:
                    raise _Refusal(
                        "DUPLICATE_DELIVERY",
                        "Current delivery custody {} already exists for pickup {}; correct or void it instead".format(
                            active.delivery_custody_id, key
                        ),
                        "pickup_custody_id",
                    )
            outcome = self._validate_delivery_outcome(
                pickup,
                delivery_status,
                delivered_at,
                head_count_delivered,
                exception_code,
                exception_note,
                received_by_name,
            )
            delivery_id = self._next_delivery_id()
            row = DeliveryCustody(
                delivery_custody_id=delivery_id,
                version=1,
                supersedes_version=None,
                status=outcome["status"],
                pickup_custody_id=key,
                pickup_custody_version=pickup.version,
                transport_request_id=pickup.transport_request_id,
                transport_request_version=pickup.transport_request_version,
                delivered_at=outcome["delivered_at"],
                head_count_delivered=outcome["head_count_delivered"],
                exception_code=outcome["exception_code"],
                exception_note=outcome["exception_note"],
                received_by_name=outcome["received_by_name"],
                voided_at=None,
                void_reason=None,
                recorded_at=self.config.current_time,
            )
            self.config.deliveries[_row_key(delivery_id, 1)] = row
            self._sync_confirmation_flags()
            return self._delivery_view(row)
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def correct_delivery_custody(
        self,
        delivery_custody_id: str,
        delivery_status: Literal["DELIVERED", "EXCEPTION"],
        delivered_at: Optional[DatetimeStr],
        head_count_delivered: int,
        exception_code: Optional[str],
        exception_note: Optional[str],
        received_by_name: str,
    ) -> dict:
        """Append a corrected delivery custody version for a wrong time, status, count or exception.

        The current delivery version must be DELIVERED or EXCEPTION; a VOID version cannot be
        corrected. The current pickup custody version must still be ACTIVE. Outcome rules match
        record_delivery_custody: DELIVERED needs a timezone-aware delivered_at at or after
        pickup_at and no later than current_time, the authorized head_count and no more than the
        picked-up count, with null exception fields; EXCEPTION needs a null delivered_at, a catalog
        exception_code and a count from 0 through min(authorized, picked up). The new version cites
        the current pickup version. No wire is emitted; export again if a confirmation exists.

        Args:
            delivery_custody_id: Delivery custody business object ID to correct.
            delivery_status: Corrected DELIVERED or EXCEPTION status.
            delivered_at: Corrected ISO 8601 timezone-aware delivery instant for DELIVERED; null for EXCEPTION.
            head_count_delivered: Corrected live head accepted at the destination.
            exception_code: Null for DELIVERED; a catalog code for EXCEPTION.
            exception_note: Null for DELIVERED; required non-empty when exception_code is OTHER.
            received_by_name: Corrected non-empty receiver name.

        Returns:
            The appended delivery custody version with its new version, supersedes_version,
            pickup_custody_version and recorded_at.
        """
        try:
            key = _req_str(delivery_custody_id, "delivery_custody_id")
            current = self._current_delivery(key)
            if current is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "No delivery custody exists for delivery_custody_id {}; use get_transport_status".format(key),
                    "delivery_custody_id",
                )
            if current.status not in DELIVERY_CUSTODY_STATUSES:
                raise _Refusal(
                    "VOID_DELIVERY",
                    "A VOID delivery custody version cannot be corrected; record new delivery custody instead",
                    "delivery_custody_id",
                )
            pickup = self._current_pickup(current.pickup_custody_id)
            if pickup is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "Pickup custody {} was not found".format(current.pickup_custody_id),
                    "delivery_custody_id",
                )
            if pickup.status != "ACTIVE":
                raise _Refusal(
                    "PICKUP_VOIDED",
                    "Pickup custody {} is VOIDED; delivery custody {} cannot be corrected against it".format(
                        pickup.pickup_custody_id, key
                    ),
                    "delivery_custody_id",
                )
            outcome = self._validate_delivery_outcome(
                pickup,
                delivery_status,
                delivered_at,
                head_count_delivered,
                exception_code,
                exception_note,
                received_by_name,
            )
            row = DeliveryCustody(
                delivery_custody_id=key,
                version=current.version + 1,
                supersedes_version=current.version,
                status=outcome["status"],
                pickup_custody_id=pickup.pickup_custody_id,
                pickup_custody_version=pickup.version,
                transport_request_id=pickup.transport_request_id,
                transport_request_version=pickup.transport_request_version,
                delivered_at=outcome["delivered_at"],
                head_count_delivered=outcome["head_count_delivered"],
                exception_code=outcome["exception_code"],
                exception_note=outcome["exception_note"],
                received_by_name=outcome["received_by_name"],
                voided_at=None,
                void_reason=None,
                recorded_at=self.config.current_time,
            )
            self.config.deliveries[_row_key(key, row.version)] = row
            self._sync_confirmation_flags()
            return self._delivery_view(row)
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def void_delivery_custody(self, delivery_custody_id: str, void_reason: str) -> dict:
        """Retire mistaken delivery evidence, preserving the prior local versions.

        The current delivery version must be DELIVERED or EXCEPTION. The VOID version keeps the
        prior head count and receiver, sets delivered_at and exception fields to null, and is
        terminal for that delivery_custody_id. Voiding locally emits no wire; export the
        confirmation afterwards to send the VOID to the auction.

        Args:
            delivery_custody_id: Delivery custody business object ID to void.
            void_reason: Required non-empty reason recorded with the VOID version.

        Returns:
            The appended delivery custody version with status VOID, voided_at, void_reason and
            the preserved head_count_delivered.
        """
        try:
            key = _req_str(delivery_custody_id, "delivery_custody_id")
            reason = _req_str(void_reason, "void_reason")
            current = self._current_delivery(key)
            if current is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "No delivery custody exists for delivery_custody_id {}; use get_transport_status".format(key),
                    "delivery_custody_id",
                )
            if current.status not in DELIVERY_CUSTODY_STATUSES:
                raise _Refusal(
                    "ALREADY_VOID",
                    "Delivery custody {} is already VOID".format(key),
                    "delivery_custody_id",
                )
            row = DeliveryCustody(
                delivery_custody_id=key,
                version=current.version + 1,
                supersedes_version=current.version,
                status="VOID",
                pickup_custody_id=current.pickup_custody_id,
                pickup_custody_version=current.pickup_custody_version,
                transport_request_id=current.transport_request_id,
                transport_request_version=current.transport_request_version,
                delivered_at=None,
                head_count_delivered=current.head_count_delivered,
                exception_code=None,
                exception_note=None,
                received_by_name=current.received_by_name,
                voided_at=self.config.current_time,
                void_reason=reason,
                recorded_at=self.config.current_time,
            )
            self.config.deliveries[_row_key(key, row.version)] = row
            self._sync_confirmation_flags()
            return self._delivery_view(row)
        except _Refusal as refusal:
            return dict(refusal.payload)

    @tool
    def export_delivery_confirmation(self, transport_request_id: str) -> dict:
        """Emit the flat delivery-confirmation handoff for a transport request to HeartlandLivestockAuction.

        The latest pickup custody for the request and its latest delivery custody must already
        exist. A non-VOID export needs an ACTIVE pickup and a DELIVERED or EXCEPTION delivery, and
        refuses when the current request version's sale_lot_id or animal_id differs from the
        pickup-authorizing version. A confirmation identifier is allocated on first export; later
        corrections append a new version with the same identifier and the immediate predecessor. An
        unchanged custody picture is refused as a duplicate. Once the latest delivery is VOID, the
        call appends a terminal VOID version to the open confirmation instead. The returned object
        is exactly the shared wire payload; local identifiers and metadata are not added.

        Args:
            transport_request_id: Transport request business ID whose latest pickup and delivery custody should be exported.

        Returns:
            The 14 shared wire keys: delivery_confirmation_id, version, supersedes_version, transport
            request identity and version, sale_lot_id, animal_id, pickup_at, delivered_at,
            delivery_status, exception_code, driver_id, trailer_id and head_count_delivered.
        """
        try:
            request_id = _req_str(transport_request_id, "transport_request_id")
            rows = self._tr_rows(request_id)
            if not rows:
                raise _Refusal(
                    "NOT_FOUND",
                    "No transport request versions exist for transport_request_id {}".format(request_id),
                    "transport_request_id",
                )
            current_request = rows[-1]
            pickup = self._latest_pickup_for_request(request_id)
            if pickup is None:
                raise _Refusal(
                    "NO_CUSTODY",
                    "No pickup custody has been recorded for transport request {}; record pickup and delivery custody first".format(
                        request_id
                    ),
                    "transport_request_id",
                )
            delivery = self._latest_delivery_for_pickup(pickup.pickup_custody_id)
            if delivery is None:
                raise _Refusal(
                    "NO_DELIVERY_CUSTODY",
                    "Delivery custody must be recorded for pickup {} before a confirmation can be exported".format(
                        pickup.pickup_custody_id
                    ),
                    "transport_request_id",
                )
            open_confirmation = self._open_confirmation(request_id)

            if delivery.status == "VOID":
                if open_confirmation is None:
                    raise _Refusal(
                        "NO_CONFIRMATION_TO_VOID",
                        "No open delivery confirmation exists for transport request {} to void".format(request_id),
                        "transport_request_id",
                    )
                void_pickup = (
                    self._pickup_for_request_version(request_id, open_confirmation.transport_request_version)
                    or pickup
                )
                void_delivery = self._latest_delivery_for_pickup(void_pickup.pickup_custody_id) or delivery
                return self._emit_void_confirmation(open_confirmation, void_pickup, void_delivery)

            if pickup.status != "ACTIVE":
                raise _Refusal(
                    "PICKUP_VOIDED",
                    "Pickup custody {} is VOIDED; no non-VOID confirmation can cite it".format(
                        pickup.pickup_custody_id
                    ),
                    "transport_request_id",
                )
            projection = self._project(pickup, delivery)
            if projection is None:
                raise _Refusal(
                    "NOT_FOUND",
                    "Transport request {} version {} cited by pickup {} was not found".format(
                        request_id, pickup.transport_request_version, pickup.pickup_custody_id
                    ),
                    "transport_request_id",
                )
            if (
                current_request.sale_lot_id != projection["sale_lot_id"]
                or current_request.animal_id != projection["animal_id"]
            ):
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    "Current request sale_lot_id or animal_id differs from the pickup-authorizing version; void delivery custody and export the VOID confirmation, then record new custody under the correct subject",
                    "transport_request_id",
                )

            if open_confirmation is not None:
                open_subject = (
                    open_confirmation.transport_request_id,
                    open_confirmation.sale_lot_id,
                    open_confirmation.animal_id,
                )
                projected_subject = (
                    projection["transport_request_id"],
                    projection["sale_lot_id"],
                    projection["animal_id"],
                )
                if open_subject != projected_subject:
                    old_pickup = self._pickup_for_request_version(
                        request_id, open_confirmation.transport_request_version
                    )
                    old_delivery = (
                        self._latest_delivery_for_pickup(old_pickup.pickup_custody_id) if old_pickup else None
                    )
                    if old_delivery is not None and old_delivery.status == "VOID":
                        return self._emit_void_confirmation(open_confirmation, old_pickup, old_delivery)
                    raise _Refusal(
                        "SUBJECT_MISMATCH",
                        "Open confirmation {} cites sale_lot_id {} and animal_id {}; void its delivery custody and export the VOID before reissuing under the correct subject".format(
                            open_confirmation.delivery_confirmation_id,
                            open_confirmation.sale_lot_id,
                            open_confirmation.animal_id,
                        ),
                        "transport_request_id",
                    )
                if self._confirmation_matches(open_confirmation, projection):
                    raise _Refusal(
                        "DUPLICATE_EXPORT",
                        "Delivery confirmation {} version {} already carries these delivery values".format(
                            open_confirmation.delivery_confirmation_id, open_confirmation.version
                        ),
                        "transport_request_id",
                    )
                confirmation_id = open_confirmation.delivery_confirmation_id
                new_version = open_confirmation.version + 1
                predecessor = open_confirmation.version
            else:
                confirmation_id = self._next_confirmation_id()
                new_version = 1
                predecessor = None

            row = DeliveryConfirmation(
                delivery_confirmation_id=confirmation_id,
                version=new_version,
                supersedes_version=predecessor,
                transport_request_id=projection["transport_request_id"],
                transport_request_version=projection["transport_request_version"],
                sale_lot_id=projection["sale_lot_id"],
                animal_id=projection["animal_id"],
                pickup_at=projection["pickup_at"],
                delivered_at=projection["delivered_at"],
                delivery_status=projection["delivery_status"],
                exception_code=projection["exception_code"],
                driver_id=projection["driver_id"],
                trailer_id=projection["trailer_id"],
                head_count_delivered=projection["head_count_delivered"],
                exported_at=self.config.current_time,
                is_current=True,
                is_stale=False,
            )
            for stored in self._confirmation_versions(confirmation_id):
                stored.is_current = False
            self.config.delivery_confirmations[_row_key(confirmation_id, new_version)] = row
            self._sync_confirmation_flags()
            return self._confirmation_wire(row)
        except _Refusal as refusal:
            return dict(refusal.payload)

    def _confirmation_matches(
        self, row: DeliveryConfirmation, projection: Dict[str, object]
    ) -> bool:
        wire = self._confirmation_wire(row)
        for field in self._CONFIRMATION_COMPARE_FIELDS:
            if not _values_equal(field, wire[field], projection.get(field)):
                return False
        return True

    def _emit_void_confirmation(
        self,
        open_confirmation: DeliveryConfirmation,
        pickup: PickupCustody,
        delivery: DeliveryCustody,
    ) -> Dict[str, object]:
        confirmation_id = open_confirmation.delivery_confirmation_id
        new_version = open_confirmation.version + 1
        row = DeliveryConfirmation(
            delivery_confirmation_id=confirmation_id,
            version=new_version,
            supersedes_version=open_confirmation.version,
            transport_request_id=open_confirmation.transport_request_id,
            transport_request_version=open_confirmation.transport_request_version,
            sale_lot_id=open_confirmation.sale_lot_id,
            animal_id=open_confirmation.animal_id,
            pickup_at=pickup.pickup_at,
            delivered_at=None,
            delivery_status="VOID",
            exception_code=None,
            driver_id=pickup.driver_id,
            trailer_id=pickup.trailer_id,
            head_count_delivered=delivery.head_count_delivered,
            exported_at=self.config.current_time,
            is_current=True,
            is_stale=False,
        )
        for stored in self._confirmation_versions(confirmation_id):
            stored.is_current = False
        self.config.delivery_confirmations[_row_key(confirmation_id, new_version)] = row
        self._sync_confirmation_flags()
        return self._confirmation_wire(row)

    @tool
    def list_delivery_confirmations(
        self,
        delivery_confirmation_id: Optional[str] = None,
        transport_request_id: Optional[str] = None,
        delivery_status: Optional[Literal["DELIVERED", "EXCEPTION", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported delivery-confirmation versions with exact wire values, currentness and staleness.

        Read-only. Filters combine; an omitted filter does not restrict. Items are ordered by
        delivery_confirmation_id then version. is_current is true only for the highest version of
        an identifier; is_stale is true only for a current non-VOID confirmation whose current
        custody projects different wire values or whose current request subject differs.

        Args:
            delivery_confirmation_id: Optional exact delivery_confirmation_id filter; returns all its versions.
            transport_request_id: Optional exact transport_request_id filter.
            delivery_status: Optional exact DELIVERED, EXCEPTION or VOID filter.
            current_only: When true, return only the highest version of each delivery_confirmation_id.

        Returns:
            An object with items (each carrying the wire fields plus exported_at, is_current and
            is_stale) and total, the number of returned versions.
        """
        try:
            id_filter = _opt_str(delivery_confirmation_id, "delivery_confirmation_id")
            request_filter = _opt_str(transport_request_id, "transport_request_id")
            status_filter = (
                None
                if delivery_status is None
                else _req_enum(delivery_status, "delivery_status", CONFIRMATION_STATUSES)
            )
            only_current = _req_bool(current_only, "current_only")
            rows = sorted(
                self.config.delivery_confirmations.values(),
                key=lambda r: (r.delivery_confirmation_id, r.version),
            )
            items: List[Dict[str, object]] = []
            for row in rows:
                if id_filter is not None and row.delivery_confirmation_id != id_filter:
                    continue
                if request_filter is not None and row.transport_request_id != request_filter:
                    continue
                if status_filter is not None and row.delivery_status != status_filter:
                    continue
                view = self._confirmation_view(row)
                if only_current and not view["is_current"]:
                    continue
                items.append(view)
            return {"items": items, "total": len(items)}
        except _Refusal as refusal:
            return dict(refusal.payload)


# ---------------------------------------------------------------------------
# Authoring invariants (Seed / Advance)
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants for authored state without mutating the inputs."""
    requests = after.get("transport_requests") or {}
    assignments = after.get("assignments") or {}
    pickups = after.get("pickups") or {}
    deliveries = after.get("deliveries") or {}
    confirmations = after.get("delivery_confirmations") or {}

    for key, row in requests.items():
        version = row.get("version")
        supersedes = row.get("supersedes_version")
        if version == 1:
            if supersedes is not None:
                raise ValueError(
                    "transport request version {} {} has supersedes_version {}; version 1 must use null".format(
                        row.get("transport_request_id"), version, supersedes
                    )
                )
        else:
            if supersedes != version - 1:
                raise ValueError(
                    "transport request version {} {} has supersedes_version {}; it must name the immediate predecessor {}".format(
                        row.get("transport_request_id"), version, supersedes, version - 1
                    )
                )
            if _row_key(row.get("transport_request_id"), supersedes) not in requests:
                raise ValueError(
                    "transport request version {} {} supersedes version {} which is not stored".format(
                        row.get("transport_request_id"), version, supersedes
                    )
                )

    for key, row in pickups.items():
        if row.get("assignment_id") not in assignments:
            raise ValueError(
                "pickup custody {} version {} cites assignment_id {} which is not stored".format(
                    row.get("pickup_custody_id"), row.get("version"), row.get("assignment_id")
                )
            )
        if _row_key(row.get("transport_request_id"), row.get("transport_request_version")) not in requests:
            raise ValueError(
                "pickup custody {} version {} cites transport request {} version {} which is not stored".format(
                    row.get("pickup_custody_id"),
                    row.get("version"),
                    row.get("transport_request_id"),
                    row.get("transport_request_version"),
                )
            )

    for key, row in deliveries.items():
        parent = _row_key(row.get("pickup_custody_id"), row.get("pickup_custody_version"))
        if parent not in pickups:
            raise ValueError(
                "delivery custody {} version {} cites pickup custody {} version {} which is not stored".format(
                    row.get("delivery_custody_id"),
                    row.get("version"),
                    row.get("pickup_custody_id"),
                    row.get("pickup_custody_version"),
                )
            )

    for key, row in confirmations.items():
        cited = _row_key(row.get("transport_request_id"), row.get("transport_request_version"))
        request = requests.get(cited)
        if request is None:
            raise ValueError(
                "delivery confirmation {} version {} cites transport request {} version {} which is not stored".format(
                    row.get("delivery_confirmation_id"),
                    row.get("version"),
                    row.get("transport_request_id"),
                    row.get("transport_request_version"),
                )
            )
        if row.get("sale_lot_id") != request.get("sale_lot_id") or row.get("animal_id") != request.get("animal_id"):
            raise ValueError(
                "delivery confirmation {} version {} copies sale_lot_id {} and animal_id {}; the cited request version carries sale_lot_id {} and animal_id {}".format(
                    row.get("delivery_confirmation_id"),
                    row.get("version"),
                    row.get("sale_lot_id"),
                    row.get("animal_id"),
                    request.get("sale_lot_id"),
                    request.get("animal_id"),
                )
            )


DATABASE_SCHEMA = [
    Truck,
    Trailer,
    Driver,
    Location,
    ExceptionCode,
    TransportRequestVersion,
    DispatchAssignment,
    PickupCustody,
    DeliveryCustody,
    DeliveryConfirmation,
    PrairieHaulState,
]

TOOL_CLASS = PrairieHaul
