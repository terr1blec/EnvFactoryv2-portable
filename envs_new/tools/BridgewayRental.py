"""Bridgeway Rental rental coordinator desk for the RochesterCollision network.

Bridgeway Rental reserves rental classes for collision-claim vehicles.  The desk
imports North Star Collision's versioned rental request wires, checks class
capacity, and exports versioned rental confirmations (reservations) and their
corrections or cancellations.  A confirmation is a reservation, never vehicle
custody.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

DEFAULT_CURRENT_TIME = "2026-04-15T13:00:00+00:00"
DEFAULT_TIME_ZONE = "America/Chicago"
BRIDGEWAY_LOCATION_ID = "LOC-001"
BRIDGEWAY_LOCATION_NAME = "Bridgeway Rental"
BRIDGEWAY_LOCATION_ADDRESS = "815 Civic Center Dr NW, Rochester, MN 55901"
RENTAL_STATUSES = ("REQUESTED", "CANCELLED")
CONFIRMATION_STATUSES = ("CONFIRMED", "CANCELLED")

_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CONFIRMATION_ID = re.compile(r"^RC-2026-(\d+)$")
_RESERVATION_ID = re.compile(r"^BR-(\d+)$")


class ToolRefusal(Exception):
    """A controlled refusal: returned to the caller, and no state is written."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _iso_z(value: datetime) -> str:
    """Render an aware datetime as an exact ISO-8601 UTC instant ending in Z."""
    dt = value.astimezone(timezone.utc)
    if dt.microsecond:
        fraction = f"{dt.microsecond:06d}".rstrip("0")
        return dt.strftime("%Y-%m-%dT%H:%M:%S.") + fraction + "Z"
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc_timestamp(value: object, field: str) -> datetime:
    """Parse a wire timestamp; it must carry an explicit UTC offset."""
    if not isinstance(value, str) or not value.strip():
        raise ToolRefusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO-8601 UTC timestamp string such as 2026-04-16T16:00:00Z.",
            field,
        )
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith(("Z", "z")) else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise ToolRefusal(
            "INVALID_TIMESTAMP",
            f"{field} value {value!r} is not an ISO-8601 timestamp; use the UTC form such as 2026-04-16T16:00:00Z.",
            field,
        )
    if parsed.tzinfo is None:
        raise ToolRefusal(
            "INVALID_TIMESTAMP",
            f"{field} value {value!r} has no UTC offset; use the trailing Z form.",
            field,
        )
    if parsed.utcoffset() != timedelta(0):
        raise ToolRefusal(
            "INVALID_TIMESTAMP",
            f"{field} value {value!r} is not UTC; all wire timestamps are ISO-8601 UTC.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_date_value(value: object, field: str) -> date:
    """Parse a date-only calendar value in YYYY-MM-DD form."""
    if not isinstance(value, str) or not _DATE_ONLY.match(value):
        raise ToolRefusal(
            "INVALID_DATE",
            f"{field} must be a date-only YYYY-MM-DD string (America/Chicago calendar date).",
            field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ToolRefusal(
            "INVALID_DATE",
            f"{field} value {value!r} is not a real calendar date.",
            field,
        )


def _central_offset(moment: datetime) -> timezone:
    """US Central offset for a UTC instant, derived from the DST rules (no tzdata)."""
    year = moment.year
    march_first = datetime(year, 3, 1, tzinfo=timezone.utc)
    first_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7)
    dst_start = first_sunday_march + timedelta(days=7, hours=8)
    november_first = datetime(year, 11, 1, tzinfo=timezone.utc)
    first_sunday_november = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    dst_end = first_sunday_november + timedelta(hours=7)
    if dst_start <= moment < dst_end:
        return timezone(timedelta(hours=-5))
    return timezone(timedelta(hours=-6))


def _local_date(moment: datetime, tz_name: str) -> date:
    """Calendar date of a UTC instant in the stored member time zone."""
    try:
        from zoneinfo import ZoneInfo

        return moment.astimezone(ZoneInfo(tz_name)).date()
    except Exception:
        pass
    if tz_name == DEFAULT_TIME_ZONE:
        return (moment + _central_offset(moment)).date()
    return moment.astimezone(timezone.utc).date()


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise ToolRefusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not value:
        raise ToolRefusal("INVALID_ARGUMENT", f"{field} must not be empty.", field)
    return value


def _optional_str(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _require_str(value, field)


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolRefusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise ToolRefusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return value


def _optional_int(value: object, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _require_int(value, field, minimum=minimum)


def _validation_payload(exc: ValidationError) -> dict:
    errors = exc.errors()
    first = errors[0] if errors else {}
    location = ".".join(str(part) for part in first.get("loc", ())) or "payload"
    return {
        "success": False,
        "error": {
            "code": "INVALID_ARGUMENT",
            "message": first.get("msg", "The submitted values are not accepted."),
            "field": location,
        },
    }


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class RentalLocation(BaseModel):
    location_id: str = Field(
        default=BRIDGEWAY_LOCATION_ID,
        description="Rental location identifier; LOC-001 is the seeded Bridgeway counter.",
    )
    name: str = Field(default=BRIDGEWAY_LOCATION_NAME, description="Location name.")
    address: str = Field(
        default=BRIDGEWAY_LOCATION_ADDRESS,
        description="Street address copied into the confirmation pickup_location string.",
    )


class RentalClass(BaseModel):
    class_code: str = Field(default="MIDSIZE", description="Rental class code such as MIDSIZE.")
    description: str = Field(default="Midsize car", description="Human readable class description.")
    daily_rate: float = Field(default=52.0, ge=0, description="USD per rental day for the class.")
    currency: Literal["USD"] = Field(default="USD", description="Currency of the daily rate; always USD.")
    active: bool = Field(default=True, description="Whether the class may be confirmed.")


class FleetVehicle(BaseModel):
    unit_id: str = Field(default="BR-MID-01", description="Fleet unit identifier.")
    class_code: str = Field(default="MIDSIZE", description="Rental class of the unit.")
    operational_status: Literal["AVAILABLE", "MAINTENANCE"] = Field(
        default="AVAILABLE",
        description="Only AVAILABLE units count as serviceable class capacity.",
    )
    home_location_id: str = Field(
        default=BRIDGEWAY_LOCATION_ID,
        description="Location where the unit is serviceable; LOC-001 for the seeded fleet.",
    )


class RentalRequest(BaseModel):
    row_key: str = Field(
        default="",
        description="Local storage key '<rental_request_id>:v<request_version>' for this imported version.",
    )
    rental_request_id: str = Field(default="", description="Stable identity of the rental request chain.")
    request_version: int = Field(
        default=1, ge=1, description="Version counter for this request ID; highest stored version is current."
    )
    predecessor_version: Optional[int] = Field(
        default=None,
        description="Null only for version 1, otherwise exactly request_version - 1.",
    )
    claim_id: str = Field(default="", description="Opaque insurer claim reference; fixed across versions.")
    vehicle_vin: str = Field(
        default="", description="Damaged vehicle VIN from the claim assignment; fixed across versions."
    )
    driver_name: str = Field(default="", description="Driver name carried by the request wire.")
    requested_vehicle_class: str = Field(default="MIDSIZE", description="Requested rental class code.")
    requested_pickup_date: str = Field(default="", description="Date-only pickup date in America/Chicago.")
    requested_return_date: str = Field(
        default="", description="Date-only return date; must not precede the pickup date."
    )
    requested_at: str = Field(default="", description="UTC ISO-8601 request event time; fixed across versions.")
    status: Literal["REQUESTED", "CANCELLED"] = Field(
        default="REQUESTED", description="Status of this request version."
    )
    received_at: str = Field(default="", description="Local audit timestamp of the import instant.")


class RentalConfirmation(BaseModel):
    row_key: str = Field(
        default="",
        description="Local storage key '<rental_confirmation_id>:v<confirmation_version>'.",
    )
    rental_confirmation_id: str = Field(default="", description="Stable identity of the confirmation chain.")
    confirmation_version: int = Field(
        default=1, ge=1, description="Version counter for this confirmation ID; highest version is current."
    )
    predecessor_version: Optional[int] = Field(
        default=None, description="Null only for version 1, otherwise the immediately prior version."
    )
    rental_request_id: str = Field(default="", description="Request chain this confirmation was issued against.")
    claim_id: str = Field(default="", description="Claim reference copied from the request; fixed across versions.")
    reservation_id: str = Field(default="", description="Bridgeway reservation identifier; fixed across versions.")
    vehicle_class: str = Field(default="MIDSIZE", description="Reserved class code; fixed across versions.")
    pickup_location: str = Field(
        default="", description="Exact seeded Bridgeway location string; fixed across versions."
    )
    pickup_date: str = Field(default="", description="Date-only pickup date in America/Chicago.")
    return_date: str = Field(default="", description="Date-only return date; must not precede pickup.")
    daily_rate: float = Field(default=52.0, ge=0, description="USD per day; the active class rate.")
    currency: Literal["USD"] = Field(default="USD", description="Currency of the daily rate; always USD.")
    confirmed_at: str = Field(
        default="", description="UTC confirmation event time set at first export; fixed across versions."
    )
    status: Literal["CONFIRMED", "CANCELLED"] = Field(
        default="CONFIRMED", description="CONFIRMED or CANCELLED; CANCELLED is terminal for this ID."
    )
    accepted_request_version: int = Field(
        default=1, ge=1, description="Local audit field: request version used for this confirmation version."
    )
    cancelled_at: Optional[str] = Field(
        default=None, description="Local audit timestamp of the cancellation export; not on the wire."
    )


class RentalReservation(BaseModel):
    reservation_id: str = Field(default="", description="Bridgeway reservation identifier.")
    rental_request_id: str = Field(default="", description="Request chain that produced the reservation.")
    claim_id: str = Field(default="", description="Claim reference carried from the request.")
    vehicle_class: str = Field(default="MIDSIZE", description="Reserved class code.")
    pickup_location: str = Field(default="", description="Seeded Bridgeway pickup location string.")
    pickup_date: str = Field(default="", description="Date-only pickup date in America/Chicago.")
    return_date: str = Field(default="", description="Date-only return date in America/Chicago.")
    daily_rate: float = Field(default=52.0, ge=0, description="USD per day for the reserved class.")
    currency: Literal["USD"] = Field(default="USD", description="Currency of the daily rate; always USD.")
    status: Literal["CONFIRMED", "CANCELLED"] = Field(
        default="CONFIRMED", description="Mirrors the current confirmation version; CONFIRMED holds capacity."
    )
    accepted_request_version: int = Field(
        default=1, ge=1, description="Most recent request version accepted into a confirmation version."
    )
    current_confirmation_id: str = Field(default="", description="Confirmation chain governing this reservation.")
    created_at: str = Field(default="", description="Local UTC timestamp when the reservation was created.")
    updated_at: str = Field(default="", description="Local UTC timestamp when the reservation last changed.")


def _seed_rental_classes() -> Dict[str, RentalClass]:
    return {
        "MIDSIZE": RentalClass(
            class_code="MIDSIZE",
            description="Midsize car",
            daily_rate=52.0,
            currency="USD",
            active=True,
        )
    }


def _seed_rental_locations() -> Dict[str, RentalLocation]:
    return {
        BRIDGEWAY_LOCATION_ID: RentalLocation(
            location_id=BRIDGEWAY_LOCATION_ID,
            name=BRIDGEWAY_LOCATION_NAME,
            address=BRIDGEWAY_LOCATION_ADDRESS,
        )
    }


def _seed_fleet_units() -> Dict[str, FleetVehicle]:
    units: Dict[str, FleetVehicle] = {}
    for index in range(1, 9):
        unit_id = f"BR-MID-{index:02d}"
        units[unit_id] = FleetVehicle(
            unit_id=unit_id,
            class_code="MIDSIZE",
            operational_status="AVAILABLE",
            home_location_id=BRIDGEWAY_LOCATION_ID,
        )
    return units


class MainModel(BaseModel):
    current_time: str = Field(
        default=DEFAULT_CURRENT_TIME,
        description="Current instant of the environment as an ISO-8601 UTC timestamp.",
    )
    time_zone: Literal["America/Chicago"] = Field(
        default=DEFAULT_TIME_ZONE,
        description="IANA time zone used for the date-only pickup and return calendar dates.",
    )
    rental_classes: Dict[str, RentalClass] = Field(
        default_factory=_seed_rental_classes, description="Rental class rate reference records keyed by class code."
    )
    locations: Dict[str, RentalLocation] = Field(
        default_factory=_seed_rental_locations, description="Rental locations keyed by location ID."
    )
    fleet_units: Dict[str, FleetVehicle] = Field(
        default_factory=_seed_fleet_units, description="Fleet units keyed by unit ID; no unit is assigned on the wire."
    )
    rental_requests: Dict[str, RentalRequest] = Field(
        default_factory=dict,
        description="Imported rental request versions keyed by '<rental_request_id>:v<version>'.",
    )
    rental_confirmations: Dict[str, RentalConfirmation] = Field(
        default_factory=dict,
        description="Exported confirmation versions keyed by '<rental_confirmation_id>:v<version>'.",
    )
    reservations: Dict[str, RentalReservation] = Field(
        default_factory=dict, description="Local reservations keyed by reservation ID."
    )


# --------------------------------------------------------------------------- #
# authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/rental_classes",
        "/locations",
        "/fleet_units",
        "/rental_requests",
        "/rental_confirmations",
        "/reservations",
    ],
    "advance": ["/rental_requests"],
    "protected": [
        "/rental_classes/*/class_code",
        "/locations/*/location_id",
        "/fleet_units/*/unit_id",
    ],
    "collections": {
        "/rental_classes": {"key": "class_code"},
        "/locations": {"key": "location_id"},
        "/fleet_units": {"key": "unit_id"},
        "/reservations": {"key": "reservation_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check Bridgeway's domain invariants for authored state; it never mutates its inputs."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode {mode!r}; expected 'seed' or 'advance'")

    classes = after.get("rental_classes") or {}
    locations = after.get("locations") or {}
    fleet = after.get("fleet_units") or {}
    requests = after.get("rental_requests") or {}
    confirmations = after.get("rental_confirmations") or {}
    reservations = after.get("reservations") or {}

    for unit_id, unit in fleet.items():
        code = unit.get("class_code")
        if code not in classes:
            raise ValueError(
                f"fleet unit {unit_id}: field class_code {code!r} is not a defined rental class; "
                f"accepted values are {sorted(classes)}"
            )
        home = unit.get("home_location_id")
        if home not in locations:
            raise ValueError(
                f"fleet unit {unit_id}: field home_location_id {home!r} is not a defined rental location; "
                f"accepted values are {sorted(locations)}"
            )

    request_chains: Dict[str, List[dict]] = {}
    for key, row in requests.items():
        request_id = row.get("rental_request_id")
        version = row.get("request_version")
        expected_key = f"{request_id}:v{version}"
        if key != expected_key:
            raise ValueError(
                f"rental request row {key!r}: storage key must be {expected_key!r} formed from "
                f"rental_request_id and request_version"
            )
        wanted = None if version == 1 else version - 1
        if row.get("predecessor_version") != wanted:
            raise ValueError(
                f"rental request {request_id} version {version}: field predecessor_version is "
                f"{row.get('predecessor_version')!r} but must be {wanted!r}"
            )
        request_chains.setdefault(str(request_id), []).append(row)

    for request_id, rows in request_chains.items():
        ordered = sorted(rows, key=lambda item: item["request_version"])
        first = ordered[0]
        for row in ordered[1:]:
            for field in ("claim_id", "requested_at", "vehicle_vin"):
                if row.get(field) != first.get(field):
                    raise ValueError(
                        f"rental request {request_id} version {row['request_version']}: field {field} is "
                        f"{row.get(field)!r} but must stay fixed at {first.get(field)!r}; a changed {field} "
                        f"needs a new rental_request_id"
                    )
        for row in ordered:
            try:
                pickup = date.fromisoformat(row.get("requested_pickup_date", ""))
                ret = date.fromisoformat(row.get("requested_return_date", ""))
            except (TypeError, ValueError):
                raise ValueError(
                    f"rental request {request_id} version {row['request_version']}: "
                    f"requested_pickup_date/requested_return_date must be date-only YYYY-MM-DD values"
                )
            if ret < pickup:
                raise ValueError(
                    f"rental request {request_id} version {row['request_version']}: field "
                    f"requested_return_date {ret.isoformat()} precedes requested_pickup_date {pickup.isoformat()}"
                )

    confirmation_chains: Dict[str, List[dict]] = {}
    for key, row in confirmations.items():
        confirmation_id = row.get("rental_confirmation_id")
        version = row.get("confirmation_version")
        expected_key = f"{confirmation_id}:v{version}"
        if key != expected_key:
            raise ValueError(
                f"confirmation row {key!r}: storage key must be {expected_key!r} formed from "
                f"rental_confirmation_id and confirmation_version"
            )
        wanted = None if version == 1 else version - 1
        if row.get("predecessor_version") != wanted:
            raise ValueError(
                f"confirmation {confirmation_id} version {version}: field predecessor_version is "
                f"{row.get('predecessor_version')!r} but must be {wanted!r}"
            )
        confirmation_chains.setdefault(str(confirmation_id), []).append(row)

    for confirmation_id, rows in confirmation_chains.items():
        ordered = sorted(rows, key=lambda item: item["confirmation_version"])
        first = ordered[0]
        for row in ordered[1:]:
            for field in (
                "rental_request_id",
                "claim_id",
                "reservation_id",
                "vehicle_class",
                "pickup_location",
                "confirmed_at",
            ):
                if row.get(field) != first.get(field):
                    raise ValueError(
                        f"confirmation {confirmation_id} version {row['confirmation_version']}: field {field} "
                        f"is {row.get(field)!r} but must stay fixed at {first.get(field)!r}; cancel and issue a "
                        f"new rental_confirmation_id instead"
                    )
        for row in ordered:
            request_id = row.get("rental_request_id")
            if request_id not in request_chains:
                raise ValueError(
                    f"confirmation {confirmation_id} version {row['confirmation_version']}: field "
                    f"rental_request_id {request_id!r} has no imported rental request; accepted values are "
                    f"{sorted(request_chains)}"
                )
            reservation_id = row.get("reservation_id")
            if reservation_id not in reservations:
                raise ValueError(
                    f"confirmation {confirmation_id} version {row['confirmation_version']}: field "
                    f"reservation_id {reservation_id!r} has no local reservation; accepted values are "
                    f"{sorted(reservations)}"
                )

    for reservation_id, reservation in reservations.items():
        if reservation.get("reservation_id") != reservation_id:
            raise ValueError(
                f"reservation row {reservation_id!r}: field reservation_id is "
                f"{reservation.get('reservation_id')!r} but rows are stored under that field's value"
            )
        request_id = reservation.get("rental_request_id")
        if request_id not in request_chains:
            raise ValueError(
                f"reservation {reservation_id}: field rental_request_id {request_id!r} has no imported rental "
                f"request; accepted values are {sorted(request_chains)}"
            )
        confirmation_id = reservation.get("current_confirmation_id")
        if confirmation_id not in confirmation_chains:
            raise ValueError(
                f"reservation {reservation_id}: field current_confirmation_id {confirmation_id!r} has no "
                f"confirmation chain; accepted values are {sorted(confirmation_chains)}"
            )
        latest = max(confirmation_chains[str(confirmation_id)], key=lambda item: item["confirmation_version"])
        if latest.get("reservation_id") != reservation_id:
            raise ValueError(
                f"reservation {reservation_id}: field current_confirmation_id {confirmation_id!r} names "
                f"confirmation version {latest['confirmation_version']} whose reservation_id is "
                f"{latest.get('reservation_id')!r}"
            )
        for field in ("claim_id", "vehicle_class", "pickup_location", "daily_rate", "currency", "status"):
            if reservation.get(field) != latest.get(field):
                raise ValueError(
                    f"reservation {reservation_id}: field {field} is {reservation.get(field)!r} but the current "
                    f"version of confirmation {confirmation_id} has {latest.get(field)!r}"
                )

    if mode == "advance":
        for field in ("rental_classes", "locations", "fleet_units", "rental_confirmations", "reservations"):
            if (before.get(field) or {}) != (after.get(field) or {}):
                raise ValueError(
                    f"advance mode may only record inbound rental request wires; /{field} is operator-owned and "
                    f"must not change"
                )


def advance(state: dict, new_time: str) -> dict:
    """Move the Bridgeway clock to a new UTC instant; there are no time-driven domain effects."""
    try:
        parsed = _parse_utc_timestamp(new_time, "new_time")
    except ToolRefusal as exc:
        raise ValueError(exc.message)
    updated = dict(state)
    updated["current_time"] = _iso_z(parsed)
    return updated


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class BridgewayRental:
    """Bridgeway Rental's rental coordinator desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        return _parse_utc_timestamp(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _local_date(self._now(), self.config.time_zone)

    def _pickup_location_string(self) -> str:
        location = self.config.locations.get(BRIDGEWAY_LOCATION_ID)
        if location is None:
            raise ToolRefusal(
                "LOCATION_NOT_CONFIGURED",
                f"Reference location {BRIDGEWAY_LOCATION_ID} is missing from the rental location table.",
            )
        return f"{location.name}, {location.address}"

    def _active_class(self, class_code: str) -> RentalClass:
        rental_class = self.config.rental_classes.get(class_code)
        if rental_class is None:
            raise ToolRefusal(
                "UNKNOWN_RENTAL_CLASS",
                f"Rental class {class_code!r} is not offered; accepted values are "
                f"{sorted(self.config.rental_classes)}.",
                "vehicle_class",
            )
        if not rental_class.active:
            raise ToolRefusal(
                "INACTIVE_RENTAL_CLASS",
                f"Rental class {class_code!r} is not active and cannot be confirmed.",
                "vehicle_class",
            )
        return rental_class

    def _current_request(self, rental_request_id: str) -> Optional[RentalRequest]:
        best: Optional[RentalRequest] = None
        for row in self.config.rental_requests.values():
            if row.rental_request_id != rental_request_id:
                continue
            if best is None or row.request_version > best.request_version:
                best = row
        return best

    def _current_confirmation(self, rental_confirmation_id: str) -> Optional[RentalConfirmation]:
        best: Optional[RentalConfirmation] = None
        for row in self.config.rental_confirmations.values():
            if row.rental_confirmation_id != rental_confirmation_id:
                continue
            if best is None or row.confirmation_version > best.confirmation_version:
                best = row
        return best

    def _current_confirmations(self) -> List[RentalConfirmation]:
        identifiers = sorted({row.rental_confirmation_id for row in self.config.rental_confirmations.values()})
        current: List[RentalConfirmation] = []
        for identifier in identifiers:
            row = self._current_confirmation(identifier)
            if row is not None:
                current.append(row)
        return current

    def _active_confirmation_for_request(self, rental_request_id: str) -> Optional[RentalConfirmation]:
        for row in self._current_confirmations():
            if row.rental_request_id == rental_request_id and row.status == "CONFIRMED":
                return row
        return None

    def _serviceable_units(self, class_code: str) -> int:
        return sum(
            1
            for unit in self.config.fleet_units.values()
            if unit.class_code == class_code
            and unit.operational_status == "AVAILABLE"
            and unit.home_location_id == BRIDGEWAY_LOCATION_ID
        )

    def _count_holds(
        self,
        vehicle_class: str,
        pickup: date,
        ret: date,
        exclude_reservation_id: Optional[str] = None,
    ) -> int:
        pickup_location = self._pickup_location_string()
        effective_return = ret if ret > pickup else pickup + timedelta(days=1)
        holds = 0
        for row in self._current_confirmations():
            if row.status != "CONFIRMED":
                continue
            if row.vehicle_class != vehicle_class or row.pickup_location != pickup_location:
                continue
            if exclude_reservation_id is not None and row.reservation_id == exclude_reservation_id:
                continue
            held_pickup = date.fromisoformat(row.pickup_date)
            held_return = date.fromisoformat(row.return_date)
            if held_return <= held_pickup:
                held_return = held_pickup + timedelta(days=1)
            if held_pickup < effective_return and pickup < held_return:
                holds += 1
        return holds

    def _allocate_confirmation_id(self) -> str:
        taken = {row.rental_confirmation_id for row in self.config.rental_confirmations.values()}
        sequence = 0
        for identifier in taken:
            match = _CONFIRMATION_ID.match(identifier)
            if match:
                sequence = max(sequence, int(match.group(1)))
        sequence += 1
        while f"RC-2026-{sequence:04d}" in taken:
            sequence += 1
        return f"RC-2026-{sequence:04d}"

    def _allocate_reservation_id(self) -> str:
        taken = set(self.config.reservations)
        sequence = 700000
        for identifier in taken:
            match = _RESERVATION_ID.match(identifier)
            if match:
                sequence = max(sequence, int(match.group(1)))
        sequence += 1
        while f"BR-{sequence:06d}" in taken:
            sequence += 1
        return f"BR-{sequence:06d}"

    @staticmethod
    def _request_wire(row: RentalRequest) -> dict:
        return {
            "rental_request_id": row.rental_request_id,
            "request_version": row.request_version,
            "predecessor_version": row.predecessor_version,
            "claim_id": row.claim_id,
            "vehicle_vin": row.vehicle_vin,
            "driver_name": row.driver_name,
            "requested_vehicle_class": row.requested_vehicle_class,
            "requested_pickup_date": row.requested_pickup_date,
            "requested_return_date": row.requested_return_date,
            "requested_at": row.requested_at,
            "status": row.status,
        }

    @staticmethod
    def _confirmation_wire(row: RentalConfirmation) -> dict:
        return {
            "rental_confirmation_id": row.rental_confirmation_id,
            "confirmation_version": row.confirmation_version,
            "predecessor_version": row.predecessor_version,
            "rental_request_id": row.rental_request_id,
            "claim_id": row.claim_id,
            "reservation_id": row.reservation_id,
            "vehicle_class": row.vehicle_class,
            "pickup_location": row.pickup_location,
            "pickup_date": row.pickup_date,
            "return_date": row.return_date,
            "daily_rate": row.daily_rate,
            "currency": row.currency,
            "confirmed_at": row.confirmed_at,
            "status": row.status,
        }

    @staticmethod
    def _reservation_view(row: RentalReservation) -> dict:
        return {
            "reservation_id": row.reservation_id,
            "rental_request_id": row.rental_request_id,
            "claim_id": row.claim_id,
            "vehicle_class": row.vehicle_class,
            "pickup_location": row.pickup_location,
            "pickup_date": row.pickup_date,
            "return_date": row.return_date,
            "daily_rate": row.daily_rate,
            "currency": row.currency,
            "status": row.status,
            "accepted_request_version": row.accepted_request_version,
            "current_confirmation_id": row.current_confirmation_id,
            "created_at": row.created_at,
            "updated_at": row.updated_at,
        }

    def _eligibility_flags(self, row: RentalRequest, is_current: bool) -> List[str]:
        flags: List[str] = []
        if row.status != "REQUESTED":
            flags.append("REQUEST_NOT_REQUESTED")
        rental_class = self.config.rental_classes.get(row.requested_vehicle_class)
        if rental_class is None:
            flags.append("UNKNOWN_RENTAL_CLASS")
        elif not rental_class.active:
            flags.append("INACTIVE_RENTAL_CLASS")
        try:
            if date.fromisoformat(row.requested_pickup_date) < self._today():
                flags.append("PAST_PICKUP_DATE")
        except (TypeError, ValueError):
            flags.append("INVALID_PICKUP_DATE")
        try:
            if _parse_utc_timestamp(row.requested_at, "requested_at") > self._now():
                flags.append("REQUESTED_AT_AFTER_CURRENT_TIME")
        except ToolRefusal:
            flags.append("INVALID_REQUESTED_AT")
        if is_current and self._active_confirmation_for_request(row.rental_request_id) is not None:
            flags.append("CONFIRMED_RESERVATION_EXISTS")
        return flags

    @staticmethod
    def _page(rows: List[dict], limit: int, offset: int) -> dict:
        return {
            "items": rows[offset : offset + limit],
            "total": len(rows),
            "limit": limit,
            "offset": offset,
        }

    # -- tools --------------------------------------------------------------
    @tool
    def import_rental_request(
        self,
        rental_request_id: str,
        request_version: int,
        predecessor_version: Optional[int],
        claim_id: str,
        vehicle_vin: str,
        driver_name: str,
        requested_vehicle_class: str,
        requested_pickup_date: str,
        requested_return_date: str,
        requested_at: str,
        status: Literal["REQUESTED", "CANCELLED"],
    ) -> dict:
        """Import one versioned rental request wire from North Star Collision and store it verbatim.

        Args:
            rental_request_id: Stable request chain identity from the producer wire.
            request_version: Version counter for this request ID; at least 1.
            predecessor_version: Null only for version 1, otherwise exactly request_version - 1.
            claim_id: Opaque insurer claim reference; fixed across versions.
            vehicle_vin: Damaged vehicle VIN; fixed across versions and not a fleet unit.
            driver_name: Driver name carried by the request wire.
            requested_vehicle_class: Requested rental class code such as MIDSIZE.
            requested_pickup_date: Date-only pickup date (YYYY-MM-DD, America/Chicago).
            requested_return_date: Date-only return date (YYYY-MM-DD); not before the pickup date.
            requested_at: UTC ISO-8601 request event time, for example 2026-04-16T16:00:00Z.
            status: REQUESTED or CANCELLED.

        Returns:
            dict: the stored request wire exactly as received, or an error envelope with success
            false for duplicate imports, version conflicts, illegal fixed-field changes and
            malformed values. Nothing is written when a call is refused.
        """
        try:
            request_identifier = _require_str(rental_request_id, "rental_request_id")
            version = _require_int(request_version, "request_version", minimum=1)
            if predecessor_version is not None:
                _require_int(predecessor_version, "predecessor_version", minimum=1)
            wanted_predecessor = None if version == 1 else version - 1
            if predecessor_version != wanted_predecessor:
                raise ToolRefusal(
                    "INVALID_PREDECESSOR",
                    f"predecessor_version is {predecessor_version!r} but must be {wanted_predecessor!r} for "
                    f"request_version {version}.",
                    "predecessor_version",
                )
            claim = _require_str(claim_id, "claim_id")
            vin = _require_str(vehicle_vin, "vehicle_vin")
            driver = _require_str(driver_name, "driver_name")
            requested_class = _require_str(requested_vehicle_class, "requested_vehicle_class")
            pickup = _parse_date_value(requested_pickup_date, "requested_pickup_date")
            ret = _parse_date_value(requested_return_date, "requested_return_date")
            if ret < pickup:
                raise ToolRefusal(
                    "INVALID_DATE_RANGE",
                    f"requested_return_date {ret.isoformat()} precedes requested_pickup_date "
                    f"{pickup.isoformat()}.",
                    "requested_return_date",
                )
            requested_instant = _parse_utc_timestamp(requested_at, "requested_at")
            status_value = status if isinstance(status, str) else None
            if status_value not in RENTAL_STATUSES:
                raise ToolRefusal(
                    "INVALID_STATUS",
                    f"status must be one of {list(RENTAL_STATUSES)}.",
                    "status",
                )

            incoming = {
                "rental_request_id": request_identifier,
                "request_version": version,
                "predecessor_version": predecessor_version,
                "claim_id": claim,
                "vehicle_vin": vin,
                "driver_name": driver,
                "requested_vehicle_class": requested_class,
                "requested_pickup_date": pickup.isoformat(),
                "requested_return_date": ret.isoformat(),
                "requested_at": _iso_z(requested_instant),
                "status": status_value,
            }

            row_key = f"{request_identifier}:v{version}"
            existing = self.config.rental_requests.get(row_key)
            if existing is not None:
                if self._request_wire(existing) == incoming:
                    raise ToolRefusal(
                        "DUPLICATE_IMPORT",
                        f"Rental request {request_identifier} version {version} is already stored with "
                        f"identical values.",
                        "request_version",
                    )
                raise ToolRefusal(
                    "VERSION_CONFLICT",
                    f"Rental request {request_identifier} version {version} is already stored with different "
                    f"values; a stored version cannot be rewritten.",
                    "request_version",
                )

            for other in self.config.rental_requests.values():
                if other.rental_request_id != request_identifier:
                    continue
                for field, incoming_value, stored_value in (
                    ("claim_id", claim, other.claim_id),
                    ("requested_at", incoming["requested_at"], other.requested_at),
                    ("vehicle_vin", vin, other.vehicle_vin),
                ):
                    if incoming_value != stored_value:
                        raise ToolRefusal(
                            "ILLEGAL_VERSION_CHANGE",
                            f"Rental request {request_identifier} version {other.request_version} stores "
                            f"{field} {stored_value!r}; version {version} carries {incoming_value!r}. Field "
                            f"{field} is fixed across versions, so the producer must issue a new "
                            f"rental_request_id.",
                            field,
                        )

            row = RentalRequest(
                row_key=row_key,
                rental_request_id=request_identifier,
                request_version=version,
                predecessor_version=predecessor_version,
                claim_id=claim,
                vehicle_vin=vin,
                driver_name=driver,
                requested_vehicle_class=requested_class,
                requested_pickup_date=pickup.isoformat(),
                requested_return_date=ret.isoformat(),
                requested_at=incoming["requested_at"],
                status=status_value,
                received_at=_iso_z(self._now()),
            )
            self.config.rental_requests[row_key] = row
            return self._request_wire(row)
        except ToolRefusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def list_rental_requests(
        self,
        rental_request_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        status: Optional[Literal["REQUESTED", "CANCELLED"]] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every imported rental request version with wire values, audit metadata and currentness.

        Args:
            rental_request_id: Optional exact request chain ID filter.
            claim_id: Optional exact claim ID filter.
            status: Optional exact status filter; REQUESTED or CANCELLED.
            version: Optional exact request_version filter.
            limit: Maximum rows to return; defaults to 50.
            offset: Pagination offset; defaults to 0.

        Returns:
            dict: items sorted by rental_request_id then request_version, each with the request
            wire, received_at, is_current (highest version of its chain) and eligibility_flags,
            plus total, limit and offset. Read-only.
        """
        try:
            request_filter = _optional_str(rental_request_id, "rental_request_id")
            claim_filter = _optional_str(claim_id, "claim_id")
            if status is not None and status not in RENTAL_STATUSES:
                raise ToolRefusal("INVALID_STATUS", f"status must be one of {list(RENTAL_STATUSES)}.", "status")
            version_filter = _optional_int(version, "version", minimum=1)
            page_limit = _require_int(limit, "limit", minimum=1)
            page_offset = _require_int(offset, "offset", minimum=0)

            rows = sorted(
                self.config.rental_requests.values(),
                key=lambda row: (row.rental_request_id, row.request_version),
            )
            current_by_chain: Dict[str, int] = {}
            for row in rows:
                known = current_by_chain.get(row.rental_request_id)
                if known is None or row.request_version > known:
                    current_by_chain[row.rental_request_id] = row.request_version

            items: List[dict] = []
            for row in rows:
                if request_filter is not None and row.rental_request_id != request_filter:
                    continue
                if claim_filter is not None and row.claim_id != claim_filter:
                    continue
                if status is not None and row.status != status:
                    continue
                if version_filter is not None and row.request_version != version_filter:
                    continue
                is_current = current_by_chain.get(row.rental_request_id) == row.request_version
                item = self._request_wire(row)
                item["received_at"] = row.received_at
                item["is_current"] = is_current
                item["eligibility_flags"] = self._eligibility_flags(row, is_current)
                items.append(item)
            return self._page(items, page_limit, page_offset)
        except ToolRefusal as exc:
            return exc.payload()

    @tool
    def list_rental_reference_data(self) -> dict:
        """List Bridgeway's seeded rental classes, locations and fleet units.

        Args: none.

        Returns:
            dict: rental_classes (class_code, description, daily_rate, currency, active),
            locations (location_id, name, address) and fleet_units (unit_id, class_code,
            operational_status, home_location_id), each sorted by identifier. Read-only.
        """
        return {
            "rental_classes": [
                {
                    "class_code": row.class_code,
                    "description": row.description,
                    "daily_rate": row.daily_rate,
                    "currency": row.currency,
                    "active": row.active,
                }
                for row in sorted(self.config.rental_classes.values(), key=lambda item: item.class_code)
            ],
            "locations": [
                {
                    "location_id": row.location_id,
                    "name": row.name,
                    "address": row.address,
                }
                for row in sorted(self.config.locations.values(), key=lambda item: item.location_id)
            ],
            "fleet_units": [
                {
                    "unit_id": row.unit_id,
                    "class_code": row.class_code,
                    "operational_status": row.operational_status,
                    "home_location_id": row.home_location_id,
                }
                for row in sorted(self.config.fleet_units.values(), key=lambda item: item.unit_id)
            ],
        }

    @tool
    def get_rental_availability(
        self,
        vehicle_class: str,
        pickup_date: str,
        return_date: str,
    ) -> dict:
        """Preview class-level capacity for a date range without holding any capacity.

        Args:
            vehicle_class: Rental class code to check, such as MIDSIZE.
            pickup_date: Date-only pickup date (YYYY-MM-DD, America/Chicago).
            return_date: Date-only return date (YYYY-MM-DD); not before the pickup date.

        Returns:
            dict: vehicle_class, pickup_date, return_date, daily_rate, currency, pickup_location,
            serviceable_units, confirmed_holds, free_units, is_available and
            ineligibility_reasons such as PICKUP_DATE_IN_PAST or NO_SERVICEABLE_CAPACITY.
            Read-only; no reservation is created.
        """
        try:
            class_code = _require_str(vehicle_class, "vehicle_class")
            pickup = _parse_date_value(pickup_date, "pickup_date")
            ret = _parse_date_value(return_date, "return_date")
            if ret < pickup:
                raise ToolRefusal(
                    "INVALID_DATE_RANGE",
                    f"return_date {ret.isoformat()} precedes pickup_date {pickup.isoformat()}.",
                    "return_date",
                )
            rental_class = self._active_class(class_code)
            serviceable = self._serviceable_units(class_code)
            holds = self._count_holds(class_code, pickup, ret)
            free_units = serviceable - holds
            today = self._today()
            reasons: List[str] = []
            if pickup < today:
                reasons.append("PICKUP_DATE_IN_PAST")
            if free_units <= 0:
                reasons.append("NO_SERVICEABLE_CAPACITY")
            return {
                "vehicle_class": class_code,
                "pickup_date": pickup.isoformat(),
                "return_date": ret.isoformat(),
                "daily_rate": rental_class.daily_rate,
                "currency": rental_class.currency,
                "pickup_location": self._pickup_location_string(),
                "serviceable_units": serviceable,
                "confirmed_holds": holds,
                "free_units": free_units,
                "is_available": free_units > 0 and pickup >= today,
                "ineligibility_reasons": reasons,
            }
        except ToolRefusal as exc:
            return exc.payload()

    @tool
    def export_rental_confirmation(
        self,
        rental_request_id: str,
        status: Literal["CONFIRMED", "CANCELLED"],
        rental_confirmation_id: Optional[str] = None,
    ) -> dict:
        """Export a new confirmation version 1, a later revision, or a cancellation.

        Args:
            rental_request_id: Request chain from list_rental_requests; its current version (highest
                request_version) supplies claim_id, class and dates.
            status: CONFIRMED to create version 1 or revise the current confirmation; CANCELLED to
                cancel a current CONFIRMED confirmation, which is terminal for that ID.
            rental_confirmation_id: Existing chain from list_rental_confirmations; omit to create a
                new version 1 with a new confirmation ID and reservation ID.

        Returns:
            dict: the exported confirmation wire (id, version, predecessor_version, request/claim/
            reservation ids, class, pickup_location, dates, daily_rate, currency, confirmed_at,
            status), or an error envelope with success false. Capacity is held or released atomically.
        """
        try:
            request_identifier = _require_str(rental_request_id, "rental_request_id")
            status_value = status if isinstance(status, str) else None
            if status_value not in CONFIRMATION_STATUSES:
                raise ToolRefusal(
                    "INVALID_STATUS",
                    f"status must be one of {list(CONFIRMATION_STATUSES)}.",
                    "status",
                )
            confirmation_identifier = _optional_str(rental_confirmation_id, "rental_confirmation_id")

            request_row = self._current_request(request_identifier)
            if request_row is None:
                raise ToolRefusal(
                    "REQUEST_NOT_FOUND",
                    f"No rental request {request_identifier} has been imported; import the producer wire "
                    f"before exporting a confirmation.",
                    "rental_request_id",
                )
            now = self._now()
            now_text = _iso_z(now)

            if confirmation_identifier is None:
                if status_value != "CONFIRMED":
                    raise ToolRefusal(
                        "INVALID_STATUS",
                        "status CANCELLED requires an existing rental_confirmation_id; omit it only to create "
                        "a new CONFIRMED confirmation version 1.",
                        "status",
                    )
                if request_row.status != "REQUESTED":
                    raise ToolRefusal(
                        "REQUEST_NOT_REQUESTED",
                        f"Rental request {request_identifier} version {request_row.request_version} has status "
                        f"{request_row.status}; only a current REQUESTED request can be confirmed.",
                        "status",
                    )
                rental_class = self._active_class(request_row.requested_vehicle_class)
                active = self._active_confirmation_for_request(request_identifier)
                if active is not None:
                    raise ToolRefusal(
                        "REQUEST_ALREADY_CONFIRMED",
                        f"Rental request {request_identifier} already has current CONFIRMED confirmation "
                        f"{active.rental_confirmation_id}; revise it with that ID or cancel it first.",
                        "rental_request_id",
                    )
                pickup = _parse_date_value(request_row.requested_pickup_date, "requested_pickup_date")
                ret = _parse_date_value(request_row.requested_return_date, "requested_return_date")
                if ret < pickup:
                    raise ToolRefusal(
                        "INVALID_DATE_RANGE",
                        f"Current request return date {ret.isoformat()} precedes pickup date "
                        f"{pickup.isoformat()}.",
                        "requested_return_date",
                    )
                if pickup < self._today():
                    raise ToolRefusal(
                        "PICKUP_DATE_IN_PAST",
                        f"Requested pickup date {pickup.isoformat()} is before today in "
                        f"{self.config.time_zone}; a confirmation cannot be exported for it.",
                        "requested_pickup_date",
                    )
                if now < _parse_utc_timestamp(request_row.requested_at, "requested_at"):
                    raise ToolRefusal(
                        "CONFIRMATION_TIME_BEFORE_REQUEST",
                        f"The confirmation instant {now_text} precedes the request instant "
                        f"{request_row.requested_at}.",
                        "status",
                    )
                serviceable = self._serviceable_units(rental_class.class_code)
                holds = self._count_holds(rental_class.class_code, pickup, ret)
                if serviceable - holds <= 0:
                    raise ToolRefusal(
                        "NO_CAPACITY",
                        f"Class {rental_class.class_code} has {serviceable} serviceable units and {holds} "
                        f"current CONFIRMED holds overlapping {pickup.isoformat()} to {ret.isoformat()}.",
                        "status",
                    )

                new_confirmation_id = self._allocate_confirmation_id()
                new_reservation_id = self._allocate_reservation_id()
                pickup_location = self._pickup_location_string()
                confirmation_row = RentalConfirmation(
                    row_key=f"{new_confirmation_id}:v1",
                    rental_confirmation_id=new_confirmation_id,
                    confirmation_version=1,
                    predecessor_version=None,
                    rental_request_id=request_identifier,
                    claim_id=request_row.claim_id,
                    reservation_id=new_reservation_id,
                    vehicle_class=rental_class.class_code,
                    pickup_location=pickup_location,
                    pickup_date=pickup.isoformat(),
                    return_date=ret.isoformat(),
                    daily_rate=rental_class.daily_rate,
                    currency=rental_class.currency,
                    confirmed_at=now_text,
                    status="CONFIRMED",
                    accepted_request_version=request_row.request_version,
                    cancelled_at=None,
                )
                reservation_row = RentalReservation(
                    reservation_id=new_reservation_id,
                    rental_request_id=request_identifier,
                    claim_id=request_row.claim_id,
                    vehicle_class=rental_class.class_code,
                    pickup_location=pickup_location,
                    pickup_date=pickup.isoformat(),
                    return_date=ret.isoformat(),
                    daily_rate=rental_class.daily_rate,
                    currency=rental_class.currency,
                    status="CONFIRMED",
                    accepted_request_version=request_row.request_version,
                    current_confirmation_id=new_confirmation_id,
                    created_at=now_text,
                    updated_at=now_text,
                )
                self.config.rental_confirmations[confirmation_row.row_key] = confirmation_row
                self.config.reservations[reservation_row.reservation_id] = reservation_row
                return self._confirmation_wire(confirmation_row)

            current = self._current_confirmation(confirmation_identifier)
            if current is None:
                raise ToolRefusal(
                    "CONFIRMATION_NOT_FOUND",
                    f"No rental confirmation {confirmation_identifier} exists; omit rental_confirmation_id "
                    f"to create a new confirmation version 1.",
                    "rental_confirmation_id",
                )
            if current.rental_request_id != request_identifier:
                raise ToolRefusal(
                    "CHAIN_MISMATCH",
                    f"Confirmation {confirmation_identifier} was issued against rental request "
                    f"{current.rental_request_id}, not {request_identifier}.",
                    "rental_request_id",
                )
            if current.status == "CANCELLED":
                raise ToolRefusal(
                    "CONFIRMATION_CANCELLED_TERMINAL",
                    f"Confirmation {confirmation_identifier} version {current.confirmation_version} is "
                    f"CANCELLED; that ID is terminal and replacement requires a new rental_confirmation_id.",
                    "rental_confirmation_id",
                )
            reservation_row = self.config.reservations.get(current.reservation_id)
            if reservation_row is None:
                raise ToolRefusal(
                    "RESERVATION_NOT_FOUND",
                    f"Confirmation {confirmation_identifier} names reservation {current.reservation_id}, "
                    f"which is missing from Bridgeway's reservation records.",
                    "rental_confirmation_id",
                )

            if status_value == "CANCELLED":
                cancellation_row = RentalConfirmation(
                    **{
                        **current.model_dump(),
                        "row_key": f"{confirmation_identifier}:v{current.confirmation_version + 1}",
                        "confirmation_version": current.confirmation_version + 1,
                        "predecessor_version": current.confirmation_version,
                        "status": "CANCELLED",
                        "cancelled_at": now_text,
                    }
                )
                cancelled_reservation = RentalReservation(
                    **{
                        **reservation_row.model_dump(),
                        "status": "CANCELLED",
                        "updated_at": now_text,
                    }
                )
                self.config.rental_confirmations[cancellation_row.row_key] = cancellation_row
                self.config.reservations[cancelled_reservation.reservation_id] = cancelled_reservation
                return self._confirmation_wire(cancellation_row)

            if request_row.status != "REQUESTED":
                raise ToolRefusal(
                    "REQUEST_NOT_REQUESTED",
                    f"Rental request {request_identifier} version {request_row.request_version} has status "
                    f"{request_row.status}; a CONFIRMED revision needs a current REQUESTED request.",
                    "status",
                )
            rental_class = self._active_class(request_row.requested_vehicle_class)
            if request_row.requested_vehicle_class != current.vehicle_class:
                raise ToolRefusal(
                    "CLASS_CHANGE_REQUIRES_NEW_CONFIRMATION",
                    f"Confirmation {confirmation_identifier} reserves class {current.vehicle_class} but the "
                    f"current request asks for {request_row.requested_vehicle_class}; cancel this confirmation "
                    f"and issue a new rental_confirmation_id.",
                    "rental_confirmation_id",
                )
            pickup = _parse_date_value(request_row.requested_pickup_date, "requested_pickup_date")
            ret = _parse_date_value(request_row.requested_return_date, "requested_return_date")
            if ret < pickup:
                raise ToolRefusal(
                    "INVALID_DATE_RANGE",
                    f"Current request return date {ret.isoformat()} precedes pickup date {pickup.isoformat()}.",
                    "requested_return_date",
                )
            if pickup < self._today():
                raise ToolRefusal(
                    "PICKUP_DATE_IN_PAST",
                    f"Requested pickup date {pickup.isoformat()} is before today in "
                    f"{self.config.time_zone}; the revision cannot be exported for it.",
                    "requested_pickup_date",
                )
            if now < _parse_utc_timestamp(request_row.requested_at, "requested_at"):
                raise ToolRefusal(
                    "CONFIRMATION_TIME_BEFORE_REQUEST",
                    f"The revision instant {now_text} precedes the request instant "
                    f"{request_row.requested_at}.",
                    "status",
                )
            serviceable = self._serviceable_units(rental_class.class_code)
            holds = self._count_holds(
                rental_class.class_code,
                pickup,
                ret,
                exclude_reservation_id=current.reservation_id,
            )
            if serviceable - holds <= 0:
                raise ToolRefusal(
                    "NO_CAPACITY",
                    f"Revised dates {pickup.isoformat()} to {ret.isoformat()} exceed class "
                    f"{rental_class.class_code} capacity: {serviceable} serviceable units and {holds} other "
                    f"current CONFIRMED holds overlap that interval. The previous version stays current.",
                    "status",
                )

            revision_row = RentalConfirmation(
                **{
                    **current.model_dump(),
                    "row_key": f"{confirmation_identifier}:v{current.confirmation_version + 1}",
                    "confirmation_version": current.confirmation_version + 1,
                    "predecessor_version": current.confirmation_version,
                    "pickup_date": pickup.isoformat(),
                    "return_date": ret.isoformat(),
                    "daily_rate": rental_class.daily_rate,
                    "status": "CONFIRMED",
                    "accepted_request_version": request_row.request_version,
                    "cancelled_at": None,
                }
            )
            revised_reservation = RentalReservation(
                **{
                    **reservation_row.model_dump(),
                    "pickup_date": pickup.isoformat(),
                    "return_date": ret.isoformat(),
                    "daily_rate": rental_class.daily_rate,
                    "status": "CONFIRMED",
                    "accepted_request_version": request_row.request_version,
                    "updated_at": now_text,
                }
            )
            self.config.rental_confirmations[revision_row.row_key] = revision_row
            self.config.reservations[revised_reservation.reservation_id] = revised_reservation
            return self._confirmation_wire(revision_row)
        except ToolRefusal as exc:
            return exc.payload()
        except ValidationError as exc:
            return _validation_payload(exc)

    @tool
    def list_rental_confirmations(
        self,
        rental_confirmation_id: Optional[str] = None,
        reservation_id: Optional[str] = None,
        rental_request_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        status: Optional[Literal["CONFIRMED", "CANCELLED"]] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List every exported rental confirmation version with wire values and local audit metadata.

        Args:
            rental_confirmation_id: Optional exact confirmation chain ID filter.
            reservation_id: Optional exact reservation ID filter.
            rental_request_id: Optional exact request chain ID filter.
            claim_id: Optional exact claim ID filter.
            status: Optional exact status filter; CONFIRMED or CANCELLED.
            version: Optional exact confirmation_version filter.
            limit: Maximum rows to return; defaults to 50.
            offset: Pagination offset; defaults to 0.

        Returns:
            dict: items sorted by rental_confirmation_id then confirmation_version, each with the
            confirmation wire plus accepted_request_version, cancelled_at and is_current (highest
            version of its chain), plus total, limit and offset. Read-only.
        """
        try:
            confirmation_filter = _optional_str(rental_confirmation_id, "rental_confirmation_id")
            reservation_filter = _optional_str(reservation_id, "reservation_id")
            request_filter = _optional_str(rental_request_id, "rental_request_id")
            claim_filter = _optional_str(claim_id, "claim_id")
            if status is not None and status not in CONFIRMATION_STATUSES:
                raise ToolRefusal(
                    "INVALID_STATUS",
                    f"status must be one of {list(CONFIRMATION_STATUSES)}.",
                    "status",
                )
            version_filter = _optional_int(version, "version", minimum=1)
            page_limit = _require_int(limit, "limit", minimum=1)
            page_offset = _require_int(offset, "offset", minimum=0)

            rows = sorted(
                self.config.rental_confirmations.values(),
                key=lambda row: (row.rental_confirmation_id, row.confirmation_version),
            )
            current_by_chain: Dict[str, int] = {}
            for row in rows:
                known = current_by_chain.get(row.rental_confirmation_id)
                if known is None or row.confirmation_version > known:
                    current_by_chain[row.rental_confirmation_id] = row.confirmation_version

            items: List[dict] = []
            for row in rows:
                if confirmation_filter is not None and row.rental_confirmation_id != confirmation_filter:
                    continue
                if reservation_filter is not None and row.reservation_id != reservation_filter:
                    continue
                if request_filter is not None and row.rental_request_id != request_filter:
                    continue
                if claim_filter is not None and row.claim_id != claim_filter:
                    continue
                if status is not None and row.status != status:
                    continue
                if version_filter is not None and row.confirmation_version != version_filter:
                    continue
                item = self._confirmation_wire(row)
                item["accepted_request_version"] = row.accepted_request_version
                item["cancelled_at"] = row.cancelled_at
                item["is_current"] = (
                    current_by_chain.get(row.rental_confirmation_id) == row.confirmation_version
                )
                items.append(item)
            return self._page(items, page_limit, page_offset)
        except ToolRefusal as exc:
            return exc.payload()

    @tool
    def list_rental_reservations(
        self,
        reservation_id: Optional[str] = None,
        rental_request_id: Optional[str] = None,
        claim_id: Optional[str] = None,
        status: Optional[Literal["CONFIRMED", "CANCELLED"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local reservations and whether each still holds class capacity.

        Args:
            reservation_id: Optional exact reservation ID filter.
            rental_request_id: Optional exact request chain ID filter.
            claim_id: Optional exact claim ID filter.
            status: Optional exact status filter; CONFIRMED holds capacity, CANCELLED releases it.
            limit: Maximum rows to return; defaults to 50.
            offset: Pagination offset; defaults to 0.

        Returns:
            dict: items sorted by reservation_id with reservation_id, rental_request_id, claim_id,
            vehicle_class, pickup_location, dates, daily_rate, currency, status,
            accepted_request_version, current_confirmation_id, created_at and updated_at, plus
            total, limit and offset. Read-only; a reservation is not custody.
        """
        try:
            reservation_filter = _optional_str(reservation_id, "reservation_id")
            request_filter = _optional_str(rental_request_id, "rental_request_id")
            claim_filter = _optional_str(claim_id, "claim_id")
            if status is not None and status not in CONFIRMATION_STATUSES:
                raise ToolRefusal(
                    "INVALID_STATUS",
                    f"status must be one of {list(CONFIRMATION_STATUSES)}.",
                    "status",
                )
            page_limit = _require_int(limit, "limit", minimum=1)
            page_offset = _require_int(offset, "offset", minimum=0)

            items: List[dict] = []
            for row in sorted(self.config.reservations.values(), key=lambda item: item.reservation_id):
                if reservation_filter is not None and row.reservation_id != reservation_filter:
                    continue
                if request_filter is not None and row.rental_request_id != request_filter:
                    continue
                if claim_filter is not None and row.claim_id != claim_filter:
                    continue
                if status is not None and row.status != status:
                    continue
                items.append(self._reservation_view(row))
            return self._page(items, page_limit, page_offset)
        except ToolRefusal as exc:
            return exc.payload()


DATABASE_SCHEMA = [
    RentalLocation,
    RentalClass,
    FleetVehicle,
    RentalRequest,
    RentalConfirmation,
    RentalReservation,
    MainModel,
]

TOOL_CLASS = BridgewayRental
