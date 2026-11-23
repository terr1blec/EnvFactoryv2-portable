"""RoutewiseTransport — routing-supervisor workspace of a Cedar Valley
specialized student-transportation carrier.

Carrier-owned state only: routes, fleet units, drivers/aides, imported district
transport-request versions, carrier run assignments and exported versioned
boarding/delivery attendance.
"""

import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------
SCHOOL_CODES = ("CV-LINCOLN", "CV-HOLMES", "CV-WEST")
DAY_CODES = ("MON", "TUE", "WED", "THU", "FRI")
ACCOMMODATION_CODES = ("WHEELCHAIR_LIFT", "ADULT_AIDE", "HARNESS", "DOOR_TO_DOOR")
BOARDING_CODES = ("BOARDED", "NO_SHOW", "ABSENT_EXCUSED")
REQUEST_STATUS_CODES = ("ACTIVE", "WITHDRAWN")
ATTENDANCE_STATUS_CODES = ("FINAL", "VOID")
ASSIGNMENT_STATUS_CODES = ("ACTIVE", "SUSPENDED")
STAFF_ROLE_CODES = ("DRIVER", "AIDE")

SCHOOL_YEAR_START = date(2026, 8, 24)
SCHOOL_YEAR_END = date(2027, 6, 4)
LOCAL_TZ = ZoneInfo("America/Chicago")

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
HHMM_PATTERN = r"^([01]\d|2[0-3]):[0-5]\d$"
_HM_RE = re.compile(HHMM_PATTERN)

SchoolCode = Literal["CV-LINCOLN", "CV-HOLMES", "CV-WEST"]
DayCode = Literal["MON", "TUE", "WED", "THU", "FRI"]
AccommodationCode = Literal["WHEELCHAIR_LIFT", "ADULT_AIDE", "HARNESS", "DOOR_TO_DOOR"]
BoardingStatus = Literal["BOARDED", "NO_SHOW", "ABSENT_EXCUSED"]
RequestStatus = Literal["ACTIVE", "WITHDRAWN"]
AttendanceStatus = Literal["FINAL", "VOID"]
AssignmentStatus = Literal["ACTIVE", "SUSPENDED"]
SuspensionReason = Literal["SUPERSEDED_REQUEST_VERSION", "REQUEST_WITHDRAWN"]
StaffRole = Literal["DRIVER", "AIDE"]


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------
class TransportRequestVersion(BaseModel):
    """One immutable received version of a district transport request wire."""

    transport_request_id: str = Field(
        description="District business identifier for the request, such as TRN-2026-0088."
    )
    version: int = Field(
        ge=1, description="Version number starting at 1; currentness is the highest version received."
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately preceding version of the same transport_request_id; null only at version 1.",
    )
    student_ref: str = Field(description="Opaque district student reference carried unchanged.")
    iep_id: str = Field(description="Opaque district IEP reference carried unchanged.")
    school_code: SchoolCode = Field(description="Shared school reference served by the request.")
    effective_from: str = Field(
        pattern=DATE_PATTERN, description="First local service date (YYYY-MM-DD) under this version."
    )
    effective_to: str = Field(
        pattern=DATE_PATTERN, description="Last local service date (YYYY-MM-DD) under this version."
    )
    days_of_week: List[DayCode] = Field(
        default_factory=list, description="Days of the week carriage is requested for this version."
    )
    pickup_window_start: str = Field(
        pattern=HHMM_PATTERN, description="Earliest local America/Chicago pickup time in HH:MM."
    )
    pickup_window_end: str = Field(
        pattern=HHMM_PATTERN, description="Latest local America/Chicago pickup time in HH:MM."
    )
    accommodations: List[AccommodationCode] = Field(
        default_factory=list, description="Accommodation codes required for this request version."
    )
    status: RequestStatus = Field(description="ACTIVE or WITHDRAWN.")


class TransportRequestRecord(BaseModel):
    """All received versions of one district transport request business ID."""

    transport_request_id: str = Field(description="District request business identifier.")
    versions: List[TransportRequestVersion] = Field(
        default_factory=list, description="Received versions sorted ascending by version number."
    )


class Route(BaseModel):
    """Carrier-owned route plan."""

    route_code: str = Field(description="Carrier route identifier such as RT-14 or RT-09.")
    route_name: str = Field(description="Human-readable route name used by dispatch.")
    school_code: SchoolCode = Field(description="School served by the route.")
    operating_days: List[DayCode] = Field(
        default_factory=list, description="Days the route operates."
    )
    planned_ride_minutes: int = Field(
        ge=0, description="Planned morning ride duration in minutes; planning information only."
    )
    door_to_door_capable: bool = Field(
        description="Whether the route can serve a residence stop for DOOR_TO_DOOR accommodation."
    )


class Vehicle(BaseModel):
    """Carrier fleet unit."""

    vehicle_unit: str = Field(description="Carrier fleet unit identifier such as 214 or 33.")
    seat_capacity: int = Field(ge=1, description="Rated passenger seat capacity; standees prohibited.")
    lift_equipped: bool = Field(description="Whether the unit has an operable wheelchair lift or ramp.")
    harness_anchors: bool = Field(description="Whether the unit has child-safety-restraint harness anchors.")


class StaffMember(BaseModel):
    """Driver or aide on the carrier roster."""

    staff_id: str = Field(description="Carrier staff identifier used on run assignments.")
    name: str = Field(description="Display name for dispatch.")
    role: StaffRole = Field(description="DRIVER or AIDE.")
    school_bus_authorization_expires_on: Optional[str] = Field(
        default=None,
        pattern=DATE_PATTERN,
        description="Driver school-bus authorization expiry as YYYY-MM-DD; null for aides.",
    )
    physical_exam_expires_on: Optional[str] = Field(
        default=None,
        pattern=DATE_PATTERN,
        description="Driver physical-examination expiry as YYYY-MM-DD; null for aides.",
    )


class RunAssignment(BaseModel):
    """Carrier-local join of a named current request version to route, vehicle and staff."""

    assignment_id: str = Field(description="Carrier-generated assignment identifier.")
    transport_request_id: str = Field(description="Request business ID the assignment relies on.")
    transport_request_version: int = Field(
        ge=1, description="Exact request version the assignment relies on."
    )
    student_ref: str = Field(description="Student reference derived from the named request version.")
    route_code: str = Field(description="Assigned route code.")
    vehicle_unit: str = Field(description="Assigned vehicle unit.")
    driver_id: str = Field(description="Assigned driver staff_id.")
    aide_id: Optional[str] = Field(
        default=None, description="Assigned aide staff_id; null when no aide is assigned."
    )
    status: AssignmentStatus = Field(description="ACTIVE or SUSPENDED; SUSPENDED is terminal.")
    suspension_reason: Optional[SuspensionReason] = Field(
        default=None,
        description="SUPERSEDED_REQUEST_VERSION or REQUEST_WITHDRAWN when suspended; null when ACTIVE.",
    )
    effective_from: str = Field(
        pattern=DATE_PATTERN, description="Inherited first service date of the named request version."
    )
    effective_to: str = Field(
        pattern=DATE_PATTERN, description="Inherited last service date of the named request version."
    )
    days_of_week: List[DayCode] = Field(
        default_factory=list, description="Inherited days of week of the named request version."
    )


class AttendanceVersion(BaseModel):
    """One immutable exported version of a transport attendance wire."""

    attendance_id: str = Field(description="Carrier-generated attendance business identifier.")
    version: int = Field(ge=1, description="Version number starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately preceding version of the same attendance_id; null only at version 1.",
    )
    transport_request_id: str = Field(description="Request business ID relied on for this attendance.")
    transport_request_version: int = Field(
        ge=1, description="Request version relied on; preserved across corrections and voids."
    )
    student_ref: str = Field(description="Student reference derived from the request version.")
    service_date: str = Field(pattern=DATE_PATTERN, description="Local America/Chicago service date.")
    route_code: str = Field(description="Route actually assigned for the attendance.")
    boarding_status: BoardingStatus = Field(description="BOARDED, NO_SHOW or ABSENT_EXCUSED.")
    delivered_to_school_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC delivery instant; null unless BOARDED."
    )
    minutes_on_bus: int = Field(ge=0, description="Integer minutes on the bus.")
    status: AttendanceStatus = Field(description="FINAL or VOID; VOID is terminal for the ID.")


class AttendanceRecord(BaseModel):
    """All exported versions of one attendance business ID."""

    attendance_id: str = Field(description="Attendance business identifier.")
    versions: List[AttendanceVersion] = Field(
        default_factory=list, description="Exported versions sorted ascending by version number."
    )


def _seed_routes() -> Dict[str, Route]:
    rows = [
        Route(
            route_code="RT-14",
            route_name="Holmes AM 14",
            school_code="CV-HOLMES",
            operating_days=["MON", "TUE", "WED", "THU", "FRI"],
            planned_ride_minutes=24,
            door_to_door_capable=True,
        ),
        Route(
            route_code="RT-09",
            route_name="West AM 09",
            school_code="CV-WEST",
            operating_days=["MON", "TUE", "WED", "THU", "FRI"],
            planned_ride_minutes=38,
            door_to_door_capable=False,
        ),
    ]
    return {row.route_code: row for row in rows}


def _seed_vehicles() -> Dict[str, Vehicle]:
    rows = [
        Vehicle(vehicle_unit="214", seat_capacity=16, lift_equipped=True, harness_anchors=True),
        Vehicle(vehicle_unit="219", seat_capacity=12, lift_equipped=True, harness_anchors=False),
        Vehicle(vehicle_unit="33", seat_capacity=48, lift_equipped=False, harness_anchors=False),
    ]
    return {row.vehicle_unit: row for row in rows}


def _seed_staff() -> Dict[str, StaffMember]:
    rows = [
        StaffMember(
            staff_id="DRV-001",
            name="D. Whitcomb",
            role="DRIVER",
            school_bus_authorization_expires_on="2028-01-31",
            physical_exam_expires_on="2027-08-15",
        ),
        StaffMember(
            staff_id="DRV-002",
            name="R. Vance",
            role="DRIVER",
            school_bus_authorization_expires_on="2027-06-30",
            physical_exam_expires_on="2027-02-28",
        ),
        StaffMember(
            staff_id="DRV-003",
            name="K. Ames",
            role="DRIVER",
            school_bus_authorization_expires_on="2026-12-31",
            physical_exam_expires_on="2026-07-31",
        ),
        StaffMember(
            staff_id="AIDE-001",
            name="M. Ruiz",
            role="AIDE",
            school_bus_authorization_expires_on=None,
            physical_exam_expires_on=None,
        ),
        StaffMember(
            staff_id="AIDE-002",
            name="T. Bell",
            role="AIDE",
            school_bus_authorization_expires_on=None,
            physical_exam_expires_on=None,
        ),
    ]
    return {row.staff_id: row for row in rows}


class MainModel(BaseModel):
    """Complete carrier state."""

    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Carrier clock as an ISO 8601 UTC instant; the only source of 'now'.",
    )
    transport_requests: Dict[str, TransportRequestRecord] = Field(
        default_factory=dict, description="Received transport requests keyed by transport_request_id."
    )
    routes: Dict[str, Route] = Field(default_factory=_seed_routes, description="Carrier routes keyed by route_code.")
    vehicles: Dict[str, Vehicle] = Field(
        default_factory=_seed_vehicles, description="Fleet units keyed by vehicle_unit."
    )
    staff: Dict[str, StaffMember] = Field(
        default_factory=_seed_staff, description="Drivers and aides keyed by staff_id."
    )
    assignments: Dict[str, RunAssignment] = Field(
        default_factory=dict, description="Run assignments keyed by assignment_id."
    )
    attendances: Dict[str, AttendanceRecord] = Field(
        default_factory=dict, description="Exported attendances keyed by attendance_id."
    )
    assignment_seq: int = Field(default=0, ge=0, description="Last issued run-assignment sequence number.")
    attendance_seq: int = Field(default=0, ge=0, description="Last issued attendance sequence number.")


DATABASE_SCHEMA = [
    TransportRequestVersion,
    TransportRequestRecord,
    Route,
    Vehicle,
    StaffMember,
    RunAssignment,
    AttendanceVersion,
    AttendanceRecord,
    MainModel,
]


# ---------------------------------------------------------------------------
# Refusals and input guards
# ---------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal that leaves state untouched."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        out = {"success": False, "code": self.code, "message": self.message}
        if self.field is not None:
            out["field"] = self.field
        return out


def _need_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("invalid_argument", f"{field} must be a non-empty string; received {value!r}.", field)
    return value.strip()


def _need_optional_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _need_str(value, field)


def _need_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("invalid_argument", f"{field} must be an integer; received {value!r}.", field)
    return value


def _need_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("invalid_argument", f"{field} must be a boolean; received {value!r}.", field)
    return value


def _need_choice(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "invalid_argument",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field,
        )
    return value


def _need_code_list(value, field: str, allowed) -> List[str]:
    if not isinstance(value, list):
        raise _Refusal("invalid_argument", f"{field} must be an array of strings; received {value!r}.", field)
    out: List[str] = []
    for item in value:
        if not isinstance(item, str) or item not in allowed:
            raise _Refusal(
                "invalid_argument",
                f"every entry of {field} must be one of {', '.join(allowed)}; received {item!r}.",
                field,
            )
        out.append(item)
    return out


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str) or not re.match(DATE_PATTERN, value.strip()):
        raise _Refusal("invalid_date", f"{field} must be a calendar date in YYYY-MM-DD form; received {value!r}.", field)
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal("invalid_date", f"{field} is not an existing calendar date; received {value!r}.", field) from None


def _parse_hm(value, field: str) -> time:
    if not isinstance(value, str) or not _HM_RE.match(value.strip()):
        raise _Refusal(
            "invalid_time",
            f"{field} must be a local America/Chicago time of day in HH:MM form such as 07:15; received {value!r}.",
            field,
        )
    return time.fromisoformat(value.strip())


def _read_instant(text: str) -> datetime:
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        raise ValueError("timestamp has no time zone")
    return parsed.astimezone(timezone.utc)


def _parse_instant(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-09-22T12:41:00Z; received {value!r}.",
            field,
        )
    try:
        parsed = _read_instant(value)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-09-22T12:41:00Z; received {value!r}.",
            field,
        ) from None
    if parsed.microsecond:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must not carry sub-second precision; received {value!r}.",
            field,
        )
    return parsed


def _format_instant(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_date(instant: datetime) -> date:
    return instant.astimezone(LOCAL_TZ).date()


def _local_time(instant: datetime) -> time:
    return instant.astimezone(LOCAL_TZ).timetz().replace(tzinfo=None)


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------
class RoutewiseTransport:
    """Routing-supervisor workspace of a Cedar Valley student-transportation carrier."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------
    def _now(self) -> datetime:
        try:
            return _read_instant(self.config.current_time)
        except ValueError:
            raise _Refusal(
                "invalid_state_clock",
                f"state current_time {self.config.current_time!r} is not an ISO 8601 UTC instant.",
                "current_time",
            ) from None

    @staticmethod
    def _current_request_version(record: TransportRequestRecord) -> TransportRequestVersion:
        return max(record.versions, key=lambda item: item.version)

    @staticmethod
    def _current_attendance_version(record: AttendanceRecord) -> AttendanceVersion:
        return max(record.versions, key=lambda item: item.version)

    def _commit(self, candidate: MainModel) -> MainModel:
        rebuilt = MainModel(**candidate.model_dump())
        self.config = rebuilt
        return rebuilt

    def _validate_boarding_window(
        self,
        request_version: TransportRequestVersion,
        service_date: date,
        boarding_status: str,
        delivered: Optional[datetime],
        minutes: int,
        now: datetime,
    ) -> None:
        if boarding_status == "BOARDED":
            if delivered is None:
                raise _Refusal(
                    "boarding_status_mismatch",
                    f"boarding_status BOARDED requires delivered_to_school_at, an ISO 8601 UTC instant inside the pickup window for {service_date.isoformat()}.",
                    "delivered_to_school_at",
                )
            if minutes < 1:
                raise _Refusal(
                    "boarding_status_mismatch",
                    f"boarding_status BOARDED requires minutes_on_bus of at least 1; received {minutes}.",
                    "minutes_on_bus",
                )
            if delivered > now:
                raise _Refusal(
                    "future_evidence",
                    f"delivered_to_school_at {_format_instant(delivered)} is later than the carrier clock {_format_instant(now)}; record the delivery once it has happened.",
                    "delivered_to_school_at",
                )
            delivered_local_date = _local_date(delivered)
            if delivered_local_date != service_date:
                raise _Refusal(
                    "service_date_mismatch",
                    f"delivered_to_school_at {_format_instant(delivered)} falls on {delivered_local_date.isoformat()} in America/Chicago but service_date is {service_date.isoformat()}.",
                    "service_date",
                )
            boarding_instant = delivered - timedelta(minutes=minutes)
            boarding_local = _local_time(boarding_instant)
            window_start = _parse_hm(request_version.pickup_window_start, "pickup_window_start")
            window_end = _parse_hm(request_version.pickup_window_end, "pickup_window_end")
            if not (window_start <= boarding_local <= window_end):
                raise _Refusal(
                    "pickup_window_violation",
                    (
                        "implied boarding time "
                        f"{boarding_local.strftime('%H:%M')} (delivered {_format_instant(delivered)} minus {minutes} minutes, "
                        f"America/Chicago) is outside the pickup window {request_version.pickup_window_start}-{request_version.pickup_window_end} "
                        f"of transport request version {request_version.transport_request_id} v{request_version.version}."
                    ),
                    "delivered_to_school_at",
                )
        else:
            if delivered is not None:
                raise _Refusal(
                    "boarding_status_mismatch",
                    f"boarding_status {boarding_status} requires delivered_to_school_at to be null; received {_format_instant(delivered)}.",
                    "delivered_to_school_at",
                )
            if minutes != 0:
                raise _Refusal(
                    "boarding_status_mismatch",
                    f"boarding_status {boarding_status} requires minutes_on_bus 0; received {minutes}.",
                    "minutes_on_bus",
                )

    def _validate_service_date(
        self,
        request_version: TransportRequestVersion,
        service_date: date,
        now: datetime,
    ) -> None:
        if not (SCHOOL_YEAR_START <= service_date <= SCHOOL_YEAR_END):
            raise _Refusal(
                "service_date_out_of_year",
                f"service_date {service_date.isoformat()} is outside the 2026-27 school year {SCHOOL_YEAR_START.isoformat()}..{SCHOOL_YEAR_END.isoformat()}.",
                "service_date",
            )
        if service_date > _local_date(now):
            raise _Refusal(
                "future_evidence",
                f"service_date {service_date.isoformat()} is later than the current America/Chicago date {_local_date(now).isoformat()}; attendance is recorded after the run.",
                "service_date",
            )
        start = date.fromisoformat(request_version.effective_from)
        end = date.fromisoformat(request_version.effective_to)
        if not (start <= service_date <= end):
            raise _Refusal(
                "service_date_out_of_window",
                (
                    f"service_date {service_date.isoformat()} is outside the effective window {request_version.effective_from}..{request_version.effective_to} "
                    f"of transport request version {request_version.transport_request_id} v{request_version.version}."
                ),
                "service_date",
            )
        weekday = DAY_CODES[service_date.weekday()]
        if weekday not in request_version.days_of_week:
            raise _Refusal(
                "service_date_not_scheduled",
                (
                    f"service_date {service_date.isoformat()} is a {weekday} and transport request version "
                    f"{request_version.transport_request_id} v{request_version.version} is scheduled only on "
                    f"{', '.join(request_version.days_of_week)}."
                ),
                "service_date",
            )

    def _find_active_assignment(self, candidate: MainModel, request_id: str, version: int):
        for assignment in candidate.assignments.values():
            if (
                assignment.transport_request_id == request_id
                and assignment.transport_request_version == version
                and assignment.status == "ACTIVE"
            ):
                return assignment
        return None

    def _check_driver_credentials(self, candidate: MainModel, driver_id: str, reference_date: date) -> None:
        driver = candidate.staff.get(driver_id)
        if driver is None:
            raise _Refusal(
                "staff_not_found",
                f"driver_id {driver_id!r} is not on the carrier roster; choose a DRIVER from list_staff.",
                "driver_id",
            )
        if driver.role != "DRIVER":
            raise _Refusal(
                "invalid_role",
                f"staff member {driver_id} is a {driver.role}; driver_id must name a DRIVER.",
                "driver_id",
            )
        authorization = driver.school_bus_authorization_expires_on
        physical = driver.physical_exam_expires_on
        if authorization is None or date.fromisoformat(authorization) < reference_date:
            raise _Refusal(
                "driver_credential_expired",
                (
                    f"driver {driver_id} school-bus authorization expires {authorization} and is not valid on {reference_date.isoformat()}; "
                    "choose a driver whose authorization and physical examination are both current."
                ),
                "driver_id",
            )
        if physical is None or date.fromisoformat(physical) < reference_date:
            raise _Refusal(
                "driver_credential_expired",
                (
                    f"driver {driver_id} physical examination expires {physical} and is not valid on {reference_date.isoformat()}; "
                    "choose a driver whose authorization and physical examination are both current."
                ),
                "driver_id",
            )

    @staticmethod
    def _windows_overlap(start_a: date, end_a: date, start_b: date, end_b: date) -> bool:
        return not (start_a > end_b or end_a < start_b)

    # -- handoff: receive transport requests --------------------------------
    @tool
    def import_transport_request(
        self,
        transport_request_id: str,
        version: int,
        supersedes_version: Optional[int],
        student_ref: str,
        iep_id: str,
        school_code: str,
        effective_from: str,
        effective_to: str,
        days_of_week: List[str],
        pickup_window_start: str,
        pickup_window_end: str,
        accommodations: List[str],
        status: str,
    ) -> dict:
        """Import one version of the district transport-request wire and store it verbatim.

        The version chain must be legal (supersedes_version null at v1, otherwise version-1) and the
        window, days, school and codes must be valid. Repeated receipt of the same ID and version is
        refused; a differing payload for a stored version is refused. A stored version is never
        rewritten, and a lower version arriving later stays history. When the received version
        becomes current, ACTIVE run assignments on lower versions are suspended
        (SUPERSEDED_REQUEST_VERSION), or all ACTIVE assignments for the request when it is WITHDRAWN.

        Args:
            transport_request_id: District request business identifier, such as TRN-2026-0088.
            version: Request version starting at 1.
            supersedes_version: Immediately preceding version of the same request; must be null at version 1.
            student_ref: Opaque district student reference.
            iep_id: Opaque district IEP reference.
            school_code: CV-LINCOLN, CV-HOLMES or CV-WEST.
            effective_from: First local America/Chicago service date in YYYY-MM-DD.
            effective_to: Last local America/Chicago service date in YYYY-MM-DD.
            days_of_week: Non-empty array drawn from MON, TUE, WED, THU, FRI.
            pickup_window_start: Earliest local pickup time in HH:MM.
            pickup_window_end: Latest local pickup time in HH:MM.
            accommodations: Array drawn from WHEELCHAIR_LIFT, ADULT_AIDE, HARNESS, DOOR_TO_DOOR; may be empty.
            status: ACTIVE or WITHDRAWN.

        Returns:
            The stored transport-request version with every wire key, or an error envelope with
            success false and a code such as duplicate_import or version_conflict.
        """
        try:
            request_id = _need_str(transport_request_id, "transport_request_id")
            number = _need_int(version, "version")
            supersedes = None if supersedes_version is None else _need_int(supersedes_version, "supersedes_version")
            student = _need_str(student_ref, "student_ref")
            iep = _need_str(iep_id, "iep_id")
            school = _need_choice(school_code, SCHOOL_CODES, "school_code")
            start = _parse_date(effective_from, "effective_from")
            end = _parse_date(effective_to, "effective_to")
            days = _need_code_list(days_of_week, "days_of_week", DAY_CODES)
            window_start = _parse_hm(pickup_window_start, "pickup_window_start")
            window_end = _parse_hm(pickup_window_end, "pickup_window_end")
            accommodation_list = _need_code_list(accommodations, "accommodations", ACCOMMODATION_CODES)
            request_status = _need_choice(status, REQUEST_STATUS_CODES, "status")

            if number < 1:
                raise _Refusal("invalid_argument", f"version must be at least 1; received {number}.", "version")
            if number == 1:
                if supersedes is not None:
                    raise _Refusal(
                        "invalid_version_chain",
                        f"version 1 must carry supersedes_version null; received {supersedes}.",
                        "supersedes_version",
                    )
            elif supersedes != number - 1:
                raise _Refusal(
                    "invalid_version_chain",
                    f"version {number} must carry supersedes_version {number - 1}; received {supersedes}.",
                    "supersedes_version",
                )
            if start > end:
                raise _Refusal(
                    "invalid_argument",
                    f"effective_from {start.isoformat()} is after effective_to {end.isoformat()}.",
                    "effective_from",
                )
            if not days:
                raise _Refusal(
                    "invalid_argument",
                    "days_of_week must list at least one of MON, TUE, WED, THU, FRI.",
                    "days_of_week",
                )
            if window_start >= window_end:
                raise _Refusal(
                    "invalid_argument",
                    f"pickup_window_start {window_start.strftime('%H:%M')} must be earlier than pickup_window_end {window_end.strftime('%H:%M')}.",
                    "pickup_window_start",
                )

            wire = TransportRequestVersion(
                transport_request_id=request_id,
                version=number,
                supersedes_version=supersedes,
                student_ref=student,
                iep_id=iep,
                school_code=school,
                effective_from=start.isoformat(),
                effective_to=end.isoformat(),
                days_of_week=days,
                pickup_window_start=window_start.strftime("%H:%M"),
                pickup_window_end=window_end.strftime("%H:%M"),
                accommodations=accommodation_list,
                status=request_status,
            )

            candidate = self.config.model_copy(deep=True)
            existing = candidate.transport_requests.get(request_id)
            if existing is not None:
                for stored in existing.versions:
                    if stored.version == number:
                        if stored.model_dump() == wire.model_dump():
                            raise _Refusal(
                                "duplicate_import",
                                f"transport request {request_id} version {number} was already received with these values; no write performed.",
                                "version",
                            )
                        raise _Refusal(
                            "version_conflict",
                            (
                                f"transport request {request_id} version {number} is already stored with different values; received versions are immutable, "
                                "send a later version instead."
                            ),
                            "version",
                        )

            if existing is None:
                existing = TransportRequestRecord(transport_request_id=request_id, versions=[])
                candidate.transport_requests[request_id] = existing
            existing.versions.append(wire)
            existing.versions.sort(key=lambda item: item.version)
            current = self._current_request_version(existing)

            if current.version == number:
                if current.status == "WITHDRAWN":
                    for assignment in candidate.assignments.values():
                        if assignment.transport_request_id == request_id and assignment.status == "ACTIVE":
                            assignment.status = "SUSPENDED"
                            assignment.suspension_reason = "REQUEST_WITHDRAWN"
                else:
                    for assignment in candidate.assignments.values():
                        if (
                            assignment.transport_request_id == request_id
                            and assignment.status == "ACTIVE"
                            and assignment.transport_request_version < number
                        ):
                            assignment.status = "SUSPENDED"
                            assignment.suspension_reason = "SUPERSEDED_REQUEST_VERSION"

            self._commit(candidate)
            return wire.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return {"success": False, "code": "invalid_argument", "message": str(error)}

    # -- reads: transport requests -----------------------------------------
    @tool
    def get_transport_request(self, transport_request_id: str, include_all_versions: bool = False) -> dict:
        """Read the received versions of one transport request and its current-version marker.

        Args:
            transport_request_id: District request business identifier, from list_transport_requests.
            include_all_versions: When true return every received version ascending; when false return only the current highest version. Defaults to false.

        Returns:
            transport_request_id, current_version and a versions array whose objects carry every wire
            key, or an error envelope with code not_found.
        """
        try:
            request_id = _need_str(transport_request_id, "transport_request_id")
            all_versions = _need_bool(include_all_versions, "include_all_versions")
            record = self.config.transport_requests.get(request_id)
            if record is None:
                raise _Refusal(
                    "not_found",
                    f"no transport request {request_id!r} has been received; import the district wire first.",
                    "transport_request_id",
                )
            versions = sorted(record.versions, key=lambda item: item.version)
            current = versions[-1]
            payload = [item.model_dump() for item in versions] if all_versions else [current.model_dump()]
            return {
                "transport_request_id": record.transport_request_id,
                "current_version": current.version,
                "versions": payload,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_transport_requests(self, student_ref: Optional[str] = None, status: Optional[str] = None) -> dict:
        """List the current version of every received transport request, optionally filtered.

        Args:
            student_ref: Optional opaque district student reference to filter on.
            status: Optional current-version status filter: ACTIVE or WITHDRAWN.

        Returns:
            A requests array of the current wire record for each received transport_request_id,
            sorted by transport_request_id.
        """
        try:
            student = _need_optional_str(student_ref, "student_ref")
            status_filter = None if status is None else _need_choice(status, REQUEST_STATUS_CODES, "status")
            rows = []
            for request_id in sorted(self.config.transport_requests):
                record = self.config.transport_requests[request_id]
                if not record.versions:
                    continue
                current = self._current_request_version(record)
                if student is not None and current.student_ref != student:
                    continue
                if status_filter is not None and current.status != status_filter:
                    continue
                rows.append(current.model_dump())
            return {"requests": rows}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- reads: carrier reference data --------------------------------------
    @tool
    def list_routes(self) -> dict:
        """List carrier routes with their school, operating days, planned minutes and door-to-door capability.

        Returns:
            A routes array sorted by route_code, each with route_code, route_name, school_code,
            operating_days, planned_ride_minutes and door_to_door_capable.
        """
        return {"routes": [self.config.routes[code].model_dump() for code in sorted(self.config.routes)]}

    @tool
    def list_vehicles(self) -> dict:
        """List fleet units with seating and equipment for accommodation and capacity decisions.

        Returns:
            A vehicles array sorted by vehicle_unit, each with vehicle_unit, seat_capacity,
            lift_equipped and harness_anchors.
        """
        return {"vehicles": [self.config.vehicles[unit].model_dump() for unit in sorted(self.config.vehicles)]}

    @tool
    def list_staff(self, role: Optional[str] = None) -> dict:
        """List drivers and aides with credential expiry so a route can be staffed legally.

        Args:
            role: Optional role filter: DRIVER or AIDE.

        Returns:
            A staff array sorted by staff_id, each with staff_id, name, role,
            school_bus_authorization_expires_on and physical_exam_expires_on (both null for aides).
        """
        try:
            role_filter = None if role is None else _need_choice(role, STAFF_ROLE_CODES, "role")
            rows = []
            for staff_id in sorted(self.config.staff):
                member = self.config.staff[staff_id]
                if role_filter is not None and member.role != role_filter:
                    continue
                rows.append(member.model_dump())
            return {"staff": rows}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- run assignment -----------------------------------------------------
    @tool
    def assign_transport_route(
        self,
        transport_request_id: str,
        transport_request_version: int,
        route_code: str,
        vehicle_unit: str,
        driver_id: str,
        aide_id: Optional[str] = None,
    ) -> dict:
        """Assign a named current request version to a carrier route, vehicle, driver and aide.

        The named version must be the current received version, ACTIVE, and match the route's school
        and operating days; the driver's school-bus authorization and physical examination must be
        current on the later of today and the request start date; WHEELCHAIR_LIFT needs a lift-equipped
        unit, HARNESS needs harness anchors, ADULT_AIDE needs an AIDE, DOOR_TO_DOOR needs a
        door-to-door capable route; ACTIVE assignments sharing the route and vehicle must not exceed
        seat capacity. An existing ACTIVE assignment for the same version is updated in place;
        assignments on other versions of the same request are suspended.

        Args:
            transport_request_id: Request business ID from list_transport_requests.
            transport_request_version: Exact current request version to rely on.
            route_code: Route code from list_routes serving the request school and days.
            vehicle_unit: Vehicle unit from list_vehicles satisfying accommodations and capacity.
            driver_id: DRIVER staff_id from list_staff with current authorization and physical exam.
            aide_id: AIDE staff_id from list_staff; required when ADULT_AIDE is requested.

        Returns:
            The run assignment with assignment_id, transport_request_id, transport_request_version,
            student_ref, route_code, vehicle_unit, driver_id, aide_id, status, suspension_reason and
            the inherited effective_from, effective_to and days_of_week.
        """
        try:
            request_id = _need_str(transport_request_id, "transport_request_id")
            number = _need_int(transport_request_version, "transport_request_version")
            route_key = _need_str(route_code, "route_code")
            vehicle_key = _need_str(vehicle_unit, "vehicle_unit")
            driver_key = _need_str(driver_id, "driver_id")
            aide_key = _need_optional_str(aide_id, "aide_id")

            candidate = self.config.model_copy(deep=True)
            record = candidate.transport_requests.get(request_id)
            if record is None:
                raise _Refusal(
                    "not_found",
                    f"no transport request {request_id!r} has been received; import the district wire first.",
                    "transport_request_id",
                )
            request_version = next((item for item in record.versions if item.version == number), None)
            if request_version is None:
                accepted = ", ".join(str(item.version) for item in sorted(record.versions, key=lambda x: x.version))
                raise _Refusal(
                    "not_found",
                    f"transport request {request_id} has no received version {number}; received versions are {accepted}.",
                    "transport_request_version",
                )
            current = self._current_request_version(record)
            if current.version != request_version.version:
                raise _Refusal(
                    "request_not_current",
                    f"transport request {request_id} version {number} is not current; the current version is {current.version}.",
                    "transport_request_version",
                )
            if request_version.status != "ACTIVE":
                raise _Refusal(
                    "request_withdrawn",
                    f"transport request {request_id} version {number} is {request_version.status}; no student may be assigned for carriage under it.",
                    "transport_request_version",
                )

            route = candidate.routes.get(route_key)
            if route is None:
                raise _Refusal(
                    "route_not_found",
                    f"route_code {route_key!r} is not a carrier route; available routes are {', '.join(sorted(candidate.routes))}.",
                    "route_code",
                )
            if route.school_code != request_version.school_code:
                raise _Refusal(
                    "school_mismatch",
                    f"route {route_key} serves {route.school_code} but transport request {request_id} v{number} names school {request_version.school_code}.",
                    "route_code",
                )
            missing_days = [day for day in request_version.days_of_week if day not in route.operating_days]
            if missing_days:
                raise _Refusal(
                    "day_mismatch",
                    (
                        f"route {route_key} operates on {', '.join(route.operating_days)} and cannot cover "
                        f"{', '.join(missing_days)} requested by transport request {request_id} v{number}."
                    ),
                    "route_code",
                )

            vehicle = candidate.vehicles.get(vehicle_key)
            if vehicle is None:
                raise _Refusal(
                    "vehicle_not_found",
                    f"vehicle_unit {vehicle_key!r} is not in the fleet; available units are {', '.join(sorted(candidate.vehicles))}.",
                    "vehicle_unit",
                )

            now = self._now()
            start = date.fromisoformat(request_version.effective_from)
            end = date.fromisoformat(request_version.effective_to)
            reference_date = max(_local_date(now), start)
            self._check_driver_credentials(candidate, driver_key, reference_date)

            if "ADULT_AIDE" in request_version.accommodations and aide_key is None:
                raise _Refusal(
                    "aide_required",
                    f"transport request {request_id} v{number} requires ADULT_AIDE; supply aide_id naming an AIDE from list_staff.",
                    "aide_id",
                )
            if aide_key is not None:
                aide = candidate.staff.get(aide_key)
                if aide is None:
                    raise _Refusal(
                        "staff_not_found",
                        f"aide_id {aide_key!r} is not on the carrier roster; choose an AIDE from list_staff.",
                        "aide_id",
                    )
                if aide.role != "AIDE":
                    raise _Refusal(
                        "invalid_role",
                        f"staff member {aide_key} is a {aide.role}; aide_id must name an AIDE.",
                        "aide_id",
                    )

            if "WHEELCHAIR_LIFT" in request_version.accommodations and not vehicle.lift_equipped:
                raise _Refusal(
                    "accommodation_unsatisfied",
                    f"transport request {request_id} v{number} requires WHEELCHAIR_LIFT and vehicle {vehicle_key} is not lift equipped.",
                    "vehicle_unit",
                )
            if "HARNESS" in request_version.accommodations and not vehicle.harness_anchors:
                raise _Refusal(
                    "accommodation_unsatisfied",
                    f"transport request {request_id} v{number} requires HARNESS and vehicle {vehicle_key} has no harness anchors.",
                    "vehicle_unit",
                )
            if "DOOR_TO_DOOR" in request_version.accommodations and not route.door_to_door_capable:
                raise _Refusal(
                    "accommodation_unsatisfied",
                    f"transport request {request_id} v{number} requires DOOR_TO_DOOR and route {route_key} is not door-to-door capable.",
                    "route_code",
                )

            target = None
            for assignment in candidate.assignments.values():
                if assignment.transport_request_id != request_id:
                    continue
                if assignment.transport_request_version != number:
                    continue
                if assignment.status == "SUSPENDED":
                    raise _Refusal(
                        "assignment_terminal",
                        (
                            f"assignment {assignment.assignment_id} for transport request {request_id} v{number} is SUSPENDED and cannot be "
                            "updated or reactivated; a later current ACTIVE request version and a new assignment are required."
                        ),
                        "transport_request_version",
                    )
                target = assignment

            for day in request_version.days_of_week:
                sharing = 0
                for assignment in candidate.assignments.values():
                    if assignment.status != "ACTIVE":
                        continue
                    if target is not None and assignment.assignment_id == target.assignment_id:
                        continue
                    if assignment.route_code != route_key or assignment.vehicle_unit != vehicle_key:
                        continue
                    if day not in assignment.days_of_week:
                        continue
                    if not self._windows_overlap(
                        date.fromisoformat(assignment.effective_from),
                        date.fromisoformat(assignment.effective_to),
                        start,
                        end,
                    ):
                        continue
                    sharing += 1
                if sharing + 1 > vehicle.seat_capacity:
                    raise _Refusal(
                        "capacity_exceeded",
                        (
                            f"route {route_key} with vehicle {vehicle_key} would carry {sharing + 1} students on {day} but the unit has "
                            f"{vehicle.seat_capacity} seats; standees are prohibited."
                        ),
                        "vehicle_unit",
                    )

            requested_days = list(request_version.days_of_week)
            for assignment in candidate.assignments.values():
                if assignment.status != "ACTIVE":
                    continue
                if target is not None and assignment.assignment_id == target.assignment_id:
                    continue
                if assignment.route_code == route_key:
                    continue
                if not self._windows_overlap(
                    date.fromisoformat(assignment.effective_from),
                    date.fromisoformat(assignment.effective_to),
                    start,
                    end,
                ):
                    continue
                if not any(day in assignment.days_of_week for day in requested_days):
                    continue
                if assignment.driver_id == driver_key:
                    raise _Refusal(
                        "staff_conflict",
                        (
                            f"driver {driver_key} is already ACTIVE on route {assignment.route_code} for assignment {assignment.assignment_id} "
                            f"on an overlapping day; a driver may not work two routes at once."
                        ),
                        "driver_id",
                    )
                if aide_key is not None and assignment.aide_id == aide_key:
                    raise _Refusal(
                        "staff_conflict",
                        (
                            f"aide {aide_key} is already ACTIVE on route {assignment.route_code} for assignment {assignment.assignment_id} "
                            f"on an overlapping day; an aide may not work two routes at once."
                        ),
                        "aide_id",
                    )

            for assignment in candidate.assignments.values():
                if (
                    assignment.transport_request_id == request_id
                    and assignment.status == "ACTIVE"
                    and assignment.transport_request_version != number
                ):
                    assignment.status = "SUSPENDED"
                    assignment.suspension_reason = "SUPERSEDED_REQUEST_VERSION"

            if target is not None:
                target.student_ref = request_version.student_ref
                target.route_code = route_key
                target.vehicle_unit = vehicle_key
                target.driver_id = driver_key
                target.aide_id = aide_key
                target.status = "ACTIVE"
                target.suspension_reason = None
                target.effective_from = request_version.effective_from
                target.effective_to = request_version.effective_to
                target.days_of_week = requested_days
                result = target
            else:
                sequence = candidate.assignment_seq
                while True:
                    sequence += 1
                    new_id = f"ASN-2026-{sequence:05d}"
                    if new_id not in candidate.assignments:
                        break
                candidate.assignment_seq = sequence
                result = RunAssignment(
                    assignment_id=new_id,
                    transport_request_id=request_id,
                    transport_request_version=number,
                    student_ref=request_version.student_ref,
                    route_code=route_key,
                    vehicle_unit=vehicle_key,
                    driver_id=driver_key,
                    aide_id=aide_key,
                    status="ACTIVE",
                    suspension_reason=None,
                    effective_from=request_version.effective_from,
                    effective_to=request_version.effective_to,
                    days_of_week=requested_days,
                )
                candidate.assignments[new_id] = result

            self._commit(candidate)
            return result.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return {"success": False, "code": "invalid_argument", "message": str(error)}

    @tool
    def list_run_assignments(
        self,
        transport_request_id: Optional[str] = None,
        student_ref: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List carrier run assignments, including suspensions caused by newer or withdrawn request versions.

        Args:
            transport_request_id: Optional request business ID filter.
            student_ref: Optional student reference filter.
            status: Optional assignment status filter: ACTIVE or SUSPENDED.

        Returns:
            An assignments array sorted by assignment_id with assignment_id, transport_request_id,
            transport_request_version, student_ref, route_code, vehicle_unit, driver_id, aide_id,
            status, suspension_reason and the inherited effective_from, effective_to, days_of_week.
        """
        try:
            request_filter = _need_optional_str(transport_request_id, "transport_request_id")
            student_filter = _need_optional_str(student_ref, "student_ref")
            status_filter = None if status is None else _need_choice(status, ASSIGNMENT_STATUS_CODES, "status")
            rows = []
            for assignment_id in sorted(self.config.assignments):
                assignment = self.config.assignments[assignment_id]
                if request_filter is not None and assignment.transport_request_id != request_filter:
                    continue
                if student_filter is not None and assignment.student_ref != student_filter:
                    continue
                if status_filter is not None and assignment.status != status_filter:
                    continue
                rows.append(assignment.model_dump())
            return {"assignments": rows}
        except _Refusal as refusal:
            return refusal.envelope()

    # -- handoff: produce transport attendance ------------------------------
    @tool
    def export_transport_attendance(
        self,
        transport_request_id: str,
        transport_request_version: int,
        service_date: str,
        boarding_status: str,
        delivered_to_school_at: Optional[str],
        minutes_on_bus: int,
        status: str,
        attendance_id: Optional[str] = None,
    ) -> dict:
        """Record one student's daily boarding outcome and export the versioned attendance wire.

        Omit attendance_id to append version 1 of a new attendance: the named request version must be
        the current ACTIVE version with an ACTIVE run assignment, the service date must sit inside
        that version's window and days and not be in the future, and the assigned driver's credentials
        must be current that day. For BOARDED the delivery instant must already have passed, map to
        the service date in America/Chicago, and imply a boarding time inside the pickup window.
        Supplying attendance_id appends the next version: FINAL for a value fix (request ID, version,
        service date, student and route preserved), VOID to retire the record, which is terminal.

        Args:
            transport_request_id: Request business ID from list_transport_requests.
            transport_request_version: Current request version for a new attendance, or the preserved version for a correction or void.
            service_date: Local America/Chicago service date in YYYY-MM-DD.
            boarding_status: BOARDED, NO_SHOW or ABSENT_EXCUSED; for a VOID it must repeat the current status.
            delivered_to_school_at: ISO 8601 UTC delivery instant such as 2026-09-22T12:41:00Z; required for BOARDED, otherwise null.
            minutes_on_bus: Integer minutes on the bus; at least 1 for BOARDED and 0 otherwise.
            status: FINAL for a new record or a value fix, VOID to retire an existing FINAL record.
            attendance_id: Existing attendance ID for a correction or void; omit to create one.

        Returns:
            The exported attendance version with every wire key and its version, supersedes_version and
            status, or an error envelope explaining the refusal.
        """
        try:
            request_id = _need_str(transport_request_id, "transport_request_id")
            number = _need_int(transport_request_version, "transport_request_version")
            service = _parse_date(service_date, "service_date")
            boarding = _need_choice(boarding_status, BOARDING_CODES, "boarding_status")
            minutes = _need_int(minutes_on_bus, "minutes_on_bus")
            attendance_status = _need_choice(status, ATTENDANCE_STATUS_CODES, "status")
            if delivered_to_school_at is not None and not isinstance(delivered_to_school_at, str):
                raise _Refusal(
                    "invalid_timestamp",
                    f"delivered_to_school_at must be an ISO 8601 UTC string or null; received {delivered_to_school_at!r}.",
                    "delivered_to_school_at",
                )
            delivered = None if delivered_to_school_at is None else _parse_instant(delivered_to_school_at, "delivered_to_school_at")
            existing_id = _need_optional_str(attendance_id, "attendance_id")
            if minutes < 0:
                raise _Refusal("invalid_argument", f"minutes_on_bus must be zero or more; received {minutes}.", "minutes_on_bus")

            candidate = self.config.model_copy(deep=True)
            now = self._now()

            record = candidate.transport_requests.get(request_id)
            if record is None:
                raise _Refusal(
                    "not_found",
                    f"no transport request {request_id!r} has been received; import the district wire first.",
                    "transport_request_id",
                )
            request_version = next((item for item in record.versions if item.version == number), None)
            if request_version is None:
                accepted = ", ".join(str(item.version) for item in sorted(record.versions, key=lambda x: x.version))
                raise _Refusal(
                    "not_found",
                    f"transport request {request_id} has no received version {number}; received versions are {accepted}.",
                    "transport_request_version",
                )

            self._validate_service_date(request_version, service, now)

            if existing_id is None:
                if attendance_status != "FINAL":
                    raise _Refusal(
                        "invalid_argument",
                        "a new attendance must be exported with status FINAL; omit attendance_id only when recording a new FINAL attendance.",
                        "status",
                    )
                current_version = self._current_request_version(record)
                if current_version.version != request_version.version:
                    raise _Refusal(
                        "request_not_current",
                        f"transport request {request_id} version {number} is not current; the current version is {current_version.version}.",
                        "transport_request_version",
                    )
                if request_version.status != "ACTIVE":
                    raise _Refusal(
                        "request_withdrawn",
                        f"transport request {request_id} version {number} is {request_version.status}; attendance cannot be exported under it.",
                        "transport_request_version",
                    )
                assignment = self._find_active_assignment(candidate, request_id, number)
                if assignment is None:
                    raise _Refusal(
                        "no_active_assignment",
                        f"transport request {request_id} v{number} has no ACTIVE run assignment; call assign_transport_route first.",
                        "transport_request_version",
                    )
                student = request_version.student_ref
                route_code = assignment.route_code
                self._check_driver_credentials(candidate, assignment.driver_id, service)

                self._validate_boarding_window(request_version, service, boarding, delivered, minutes, now)
                for other in candidate.attendances.values():
                    latest = self._current_attendance_version(other)
                    if latest.status != "FINAL":
                        continue
                    if latest.student_ref == student and latest.service_date == service.isoformat():
                        raise _Refusal(
                            "duplicate_attendance",
                            (
                                f"attendance {latest.attendance_id} already records a FINAL run for student {student} on {service.isoformat()}; "
                                "correct that attendance_id instead of recording a second one."
                            ),
                            "service_date",
                        )

                sequence = candidate.attendance_seq
                while True:
                    sequence += 1
                    new_id = f"ATT-2026-{sequence:05d}"
                    if new_id not in candidate.attendances:
                        break
                candidate.attendance_seq = sequence
                version = AttendanceVersion(
                    attendance_id=new_id,
                    version=1,
                    supersedes_version=None,
                    transport_request_id=request_id,
                    transport_request_version=number,
                    student_ref=student,
                    service_date=service.isoformat(),
                    route_code=route_code,
                    boarding_status=boarding,
                    delivered_to_school_at=None if delivered is None else _format_instant(delivered),
                    minutes_on_bus=minutes,
                    status="FINAL",
                )
                candidate.attendances[new_id] = AttendanceRecord(attendance_id=new_id, versions=[version])
                self._commit(candidate)
                return version.model_dump()

            attendance_record = candidate.attendances.get(existing_id)
            if attendance_record is None:
                raise _Refusal(
                    "not_found",
                    f"no attendance {existing_id!r} has been exported; omit attendance_id to create a new record.",
                    "attendance_id",
                )
            current = self._current_attendance_version(attendance_record)
            if current.status == "VOID":
                raise _Refusal(
                    "attendance_voided",
                    f"attendance {existing_id} version {current.version} is VOID and terminal; record the correct day under a new attendance_id.",
                    "attendance_id",
                )
            if current.transport_request_id != request_id or current.transport_request_version != number:
                raise _Refusal(
                    "immutable_reference",
                    (
                        f"attendance {existing_id} relies on transport request {current.transport_request_id} v{current.transport_request_version}; "
                        "a correction must name the same request ID and version as stored. Use a VOID version and a new attendance_id to change it."
                    ),
                    "transport_request_version",
                )
            if current.service_date != service.isoformat():
                raise _Refusal(
                    "immutable_reference",
                    (
                        f"attendance {existing_id} records service date {current.service_date}; a correction cannot change it. "
                        f"Export a VOID version and create a new attendance_id for {service.isoformat()}."
                    ),
                    "service_date",
                )

            if attendance_status == "FINAL":
                if request_version.status != "ACTIVE":
                    raise _Refusal(
                        "request_withdrawn",
                        f"transport request {request_id} version {number} is {request_version.status}; a FINAL correction cannot be exported under it.",
                        "transport_request_version",
                    )
                self._validate_boarding_window(request_version, service, boarding, delivered, minutes, now)
                for other in candidate.attendances.values():
                    if other.attendance_id == existing_id:
                        continue
                    latest = self._current_attendance_version(other)
                    if latest.status != "FINAL":
                        continue
                    if latest.student_ref == current.student_ref and latest.service_date == service.isoformat():
                        raise _Refusal(
                            "duplicate_attendance",
                            (
                                f"attendance {latest.attendance_id} already records a FINAL run for student {current.student_ref} on {service.isoformat()}; "
                                "correct that attendance_id instead of recording a second one."
                            ),
                            "service_date",
                        )
            else:
                if boarding != current.boarding_status:
                    raise _Refusal(
                        "invalid_argument",
                        f"a VOID version must repeat boarding_status {current.boarding_status} of attendance {existing_id} version {current.version}; received {boarding}.",
                        "boarding_status",
                    )
                if delivered is not None:
                    raise _Refusal(
                        "invalid_argument",
                        f"a VOID version must carry delivered_to_school_at null; received {_format_instant(delivered)}.",
                        "delivered_to_school_at",
                    )
                if minutes != 0:
                    raise _Refusal(
                        "invalid_argument",
                        f"a VOID version must carry minutes_on_bus 0; received {minutes}.",
                        "minutes_on_bus",
                    )

            version = AttendanceVersion(
                attendance_id=existing_id,
                version=current.version + 1,
                supersedes_version=current.version,
                transport_request_id=current.transport_request_id,
                transport_request_version=current.transport_request_version,
                student_ref=current.student_ref,
                service_date=current.service_date,
                route_code=current.route_code,
                boarding_status=boarding,
                delivered_to_school_at=None if delivered is None else _format_instant(delivered),
                minutes_on_bus=minutes,
                status=attendance_status,
            )
            attendance_record.versions.append(version)
            attendance_record.versions.sort(key=lambda item: item.version)
            self._commit(candidate)
            return version.model_dump()
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as error:
            return {"success": False, "code": "invalid_argument", "message": str(error)}

    # -- reads: attendance --------------------------------------------------
    @tool
    def get_transport_attendance(self, attendance_id: str, include_all_versions: bool = False) -> dict:
        """Read the exported versions of one attendance record and its current-version marker.

        Args:
            attendance_id: Attendance business identifier from list_transport_attendances.
            include_all_versions: When true return every version ascending; when false return only the current highest version. Defaults to false.

        Returns:
            attendance_id, current_version and a versions array whose objects carry every wire key,
            or an error envelope with code not_found.
        """
        try:
            attendance_key = _need_str(attendance_id, "attendance_id")
            all_versions = _need_bool(include_all_versions, "include_all_versions")
            record = self.config.attendances.get(attendance_key)
            if record is None:
                raise _Refusal(
                    "not_found",
                    f"no attendance {attendance_key!r} has been exported; list_transport_attendances shows existing IDs.",
                    "attendance_id",
                )
            versions = sorted(record.versions, key=lambda item: item.version)
            current = versions[-1]
            payload = [item.model_dump() for item in versions] if all_versions else [current.model_dump()]
            return {
                "attendance_id": record.attendance_id,
                "current_version": current.version,
                "versions": payload,
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_transport_attendances(
        self,
        student_ref: Optional[str] = None,
        service_date: Optional[str] = None,
        route_code: Optional[str] = None,
        include_voided: bool = False,
    ) -> dict:
        """List the current version of each exported attendance, optionally filtered.

        Args:
            student_ref: Optional student reference filter.
            service_date: Optional local America/Chicago service date filter in YYYY-MM-DD.
            route_code: Optional route code filter.
            include_voided: When true include current terminal VOID records; when false omit them. Defaults to false.

        Returns:
            An attendances array sorted by attendance_id holding the current wire record of each
            attendance.
        """
        try:
            student = _need_optional_str(student_ref, "student_ref")
            date_filter = None if service_date is None else _parse_date(service_date, "service_date").isoformat()
            route_filter = _need_optional_str(route_code, "route_code")
            include = _need_bool(include_voided, "include_voided")
            rows = []
            for attendance_key in sorted(self.config.attendances):
                record = self.config.attendances[attendance_key]
                if not record.versions:
                    continue
                current = self._current_attendance_version(record)
                if not include and current.status == "VOID":
                    continue
                if student is not None and current.student_ref != student:
                    continue
                if date_filter is not None and current.service_date != date_filter:
                    continue
                if route_filter is not None and current.route_code != route_filter:
                    continue
                rows.append(current.model_dump())
            return {"attendances": rows}
        except _Refusal as refusal:
            return refusal.envelope()


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------
AUTHORING_POLICY = {
    "seed": [
        "/routes",
        "/vehicles",
        "/staff",
        "/transport_requests",
        "/assignments",
        "/attendances",
    ],
    "advance": [],
    "protected": [
        "/transport_requests/*/transport_request_id",
        "/transport_requests/*/versions/*/transport_request_id",
        "/transport_requests/*/versions/*/version",
        "/transport_requests/*/versions/*/supersedes_version",
        "/attendances/*/attendance_id",
        "/attendances/*/versions/*/attendance_id",
        "/attendances/*/versions/*/version",
        "/attendances/*/versions/*/supersedes_version",
        "/assignments/*/assignment_id",
    ],
    "collections": {
        "/assignments": {
            "key": "assignment_id",
            "counter": "/assignment_seq",
            "counter_prefix": "ASN-2026-",
        },
        "/attendances": {
            "key": "attendance_id",
            "counter": "/attendance_seq",
            "counter_prefix": "ATT-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check carrier domain invariants for authored state without mutating the inputs."""
    after = after or {}
    before = before or {}
    requests = after.get("transport_requests") or {}
    routes = after.get("routes") or {}
    vehicles = after.get("vehicles") or {}
    staff = after.get("staff") or {}
    assignments = after.get("assignments") or {}
    attendances = after.get("attendances") or {}
    before_requests = before.get("transport_requests") or {}
    before_attendances = before.get("attendances") or {}

    request_current: Dict[str, int] = {}
    for request_id in sorted(requests):
        record = requests[request_id] or {}
        if record.get("transport_request_id") != request_id:
            raise ValueError(
                f"transport_requests[{request_id!r}] stores transport_request_id "
                f"{record.get('transport_request_id')!r}; the collection key and the field must match"
            )
        versions = record.get("versions") or []
        if not versions:
            raise ValueError(f"transport request {request_id} has no versions; store at least version 1")
        seen: List[int] = []
        for version in versions:
            number = version.get("version")
            if version.get("transport_request_id") != request_id:
                raise ValueError(
                    f"transport request {request_id} version {number} stores transport_request_id "
                    f"{version.get('transport_request_id')!r}; it must equal {request_id}"
                )
            if number in seen:
                raise ValueError(f"transport request {request_id} stores version {number} more than once")
            seen.append(number)
            if number == 1:
                if version.get("supersedes_version") is not None:
                    raise ValueError(
                        f"transport request {request_id} version 1 must carry supersedes_version null; "
                        f"received {version.get('supersedes_version')!r}"
                    )
            elif version.get("supersedes_version") != number - 1:
                raise ValueError(
                    f"transport request {request_id} version {number} must carry supersedes_version {number - 1}; "
                    f"received {version.get('supersedes_version')!r}"
                )
        request_current[request_id] = max(seen)
        if mode != "seed":
            previous = before_requests.get(request_id) or {}
            stored = {item.get("version"): item for item in (previous.get("versions") or [])}
            for version in versions:
                earlier = stored.get(version.get("version"))
                if earlier is not None and earlier != version:
                    raise ValueError(
                        f"transport request {request_id} version {version.get('version')} was already received with "
                        "different values; received versions are immutable, so import a new version instead"
                    )

    for assignment_id in sorted(assignments):
        assignment = assignments[assignment_id] or {}
        if assignment.get("assignment_id") != assignment_id:
            raise ValueError(
                f"assignments[{assignment_id!r}] stores assignment_id {assignment.get('assignment_id')!r}; "
                "the collection key and the field must match"
            )
        request_id = assignment.get("transport_request_id")
        record = requests.get(request_id)
        if record is None:
            raise ValueError(
                f"assignment {assignment_id} names transport request {request_id!r} which is not stored; "
                "import the request wire before assigning it"
            )
        versions = {item.get("version"): item for item in (record.get("versions") or [])}
        named = versions.get(assignment.get("transport_request_version"))
        if named is None:
            raise ValueError(
                f"assignment {assignment_id} names transport_request_version "
                f"{assignment.get('transport_request_version')!r} which is not stored for {request_id}; "
                f"accepted versions are {sorted(versions)}"
            )
        if assignment.get("student_ref") != named.get("student_ref"):
            raise ValueError(
                f"assignment {assignment_id} student_ref {assignment.get('student_ref')!r} must equal "
                f"{named.get('student_ref')!r} from transport request {request_id} "
                f"v{assignment.get('transport_request_version')}"
            )
        for field in ("effective_from", "effective_to", "days_of_week"):
            if assignment.get(field) != named.get(field):
                raise ValueError(
                    f"assignment {assignment_id} field {field} must be inherited from transport request "
                    f"{request_id} v{assignment.get('transport_request_version')} as {named.get(field)!r}; "
                    f"received {assignment.get(field)!r}"
                )
        if assignment.get("route_code") not in routes:
            raise ValueError(
                f"assignment {assignment_id} route_code {assignment.get('route_code')!r} is not a carrier route; "
                f"accepted routes are {sorted(routes)}"
            )
        if assignment.get("vehicle_unit") not in vehicles:
            raise ValueError(
                f"assignment {assignment_id} vehicle_unit {assignment.get('vehicle_unit')!r} is not in the fleet; "
                f"accepted units are {sorted(vehicles)}"
            )
        driver = staff.get(assignment.get("driver_id")) or {}
        if driver.get("role") != "DRIVER":
            raise ValueError(
                f"assignment {assignment_id} driver_id {assignment.get('driver_id')!r} must name a DRIVER; "
                f"accepted drivers are {sorted(k for k, v in staff.items() if (v or {}).get('role') == 'DRIVER')}"
            )
        aide_id = assignment.get("aide_id")
        if aide_id is not None:
            aide = staff.get(aide_id) or {}
            if aide.get("role") != "AIDE":
                raise ValueError(
                    f"assignment {assignment_id} aide_id {aide_id!r} must name an AIDE; "
                    f"accepted aides are {sorted(k for k, v in staff.items() if (v or {}).get('role') == 'AIDE')}"
                )
        status = assignment.get("status")
        if status == "ACTIVE":
            if assignment.get("suspension_reason") is not None:
                raise ValueError(
                    f"assignment {assignment_id} is ACTIVE and must carry suspension_reason null; "
                    f"received {assignment.get('suspension_reason')!r}"
                )
            if assignment.get("transport_request_version") != request_current[request_id]:
                raise ValueError(
                    f"assignment {assignment_id} is ACTIVE on transport request {request_id} "
                    f"v{assignment.get('transport_request_version')} but the current version is "
                    f"{request_current[request_id]}; suspend it with SUPERSEDED_REQUEST_VERSION"
                )
            if named.get("status") != "ACTIVE":
                raise ValueError(
                    f"assignment {assignment_id} is ACTIVE but transport request {request_id} "
                    f"v{assignment.get('transport_request_version')} is {named.get('status')}; "
                    "suspend it with REQUEST_WITHDRAWN"
                )
        elif status == "SUSPENDED":
            if assignment.get("suspension_reason") not in ("SUPERSEDED_REQUEST_VERSION", "REQUEST_WITHDRAWN"):
                raise ValueError(
                    f"assignment {assignment_id} is SUSPENDED and must carry suspension_reason "
                    "SUPERSEDED_REQUEST_VERSION or REQUEST_WITHDRAWN; received "
                    f"{assignment.get('suspension_reason')!r}"
                )
        else:
            raise ValueError(
                f"assignment {assignment_id} status must be ACTIVE or SUSPENDED; received {status!r}"
            )

    for attendance_id in sorted(attendances):
        record = attendances[attendance_id] or {}
        if record.get("attendance_id") != attendance_id:
            raise ValueError(
                f"attendances[{attendance_id!r}] stores attendance_id {record.get('attendance_id')!r}; "
                "the collection key and the field must match"
            )
        versions = record.get("versions") or []
        if not versions:
            raise ValueError(f"attendance {attendance_id} has no versions; store at least version 1")
        seen = []
        for version in versions:
            number = version.get("version")
            if version.get("attendance_id") != attendance_id:
                raise ValueError(
                    f"attendance {attendance_id} version {number} stores attendance_id "
                    f"{version.get('attendance_id')!r}; it must equal {attendance_id}"
                )
            if number in seen:
                raise ValueError(f"attendance {attendance_id} stores version {number} more than once")
            seen.append(number)
            if number == 1:
                if version.get("supersedes_version") is not None:
                    raise ValueError(
                        f"attendance {attendance_id} version 1 must carry supersedes_version null; "
                        f"received {version.get('supersedes_version')!r}"
                    )
            elif version.get("supersedes_version") != number - 1:
                raise ValueError(
                    f"attendance {attendance_id} version {number} must carry supersedes_version {number - 1}; "
                    f"received {version.get('supersedes_version')!r}"
                )
            request_id = version.get("transport_request_id")
            request_record = requests.get(request_id)
            if request_record is None:
                raise ValueError(
                    f"attendance {attendance_id} version {number} names transport request {request_id!r} "
                    "which is not stored; import the request wire first"
                )
            request_versions = {
                item.get("version"): item for item in (request_record.get("versions") or [])
            }
            named = request_versions.get(version.get("transport_request_version"))
            if named is None:
                raise ValueError(
                    f"attendance {attendance_id} version {number} names transport_request_version "
                    f"{version.get('transport_request_version')!r} which is not stored for {request_id}; "
                    f"accepted versions are {sorted(request_versions)}"
                )
            if version.get("student_ref") != named.get("student_ref"):
                raise ValueError(
                    f"attendance {attendance_id} version {number} student_ref "
                    f"{version.get('student_ref')!r} must equal {named.get('student_ref')!r} from transport "
                    f"request {request_id} v{version.get('transport_request_version')}"
                )
            if version.get("route_code") not in routes:
                raise ValueError(
                    f"attendance {attendance_id} version {number} route_code "
                    f"{version.get('route_code')!r} is not a carrier route; accepted routes are {sorted(routes)}"
                )
            if version.get("status") == "VOID":
                if version.get("delivered_to_school_at") is not None or version.get("minutes_on_bus") != 0:
                    raise ValueError(
                        f"attendance {attendance_id} version {number} is VOID and must carry "
                        "delivered_to_school_at null and minutes_on_bus 0; received "
                        f"{version.get('delivered_to_school_at')!r} and {version.get('minutes_on_bus')!r}"
                    )
        for earlier in versions[:-1]:
            if earlier.get("status") == "VOID":
                raise ValueError(
                    f"attendance {attendance_id} version {earlier.get('version')} is VOID and terminal; "
                    "no later version of the same attendance_id is accepted"
                )
        if mode != "seed":
            previous = before_attendances.get(attendance_id) or {}
            stored = {item.get("version"): item for item in (previous.get("versions") or [])}
            for version in versions:
                earlier = stored.get(version.get("version"))
                if earlier is not None and earlier != version:
                    raise ValueError(
                        f"attendance {attendance_id} version {version.get('version')} was already exported with "
                        "different values; exported versions are immutable, so export a new version instead"
                    )


TOOL_CLASS = RoutewiseTransport
