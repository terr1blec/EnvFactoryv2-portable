"""Redstone Gas Company locate-desk environment (utility_code GAS).

Redstone County, Utah 2026 excavation season. This member receives GAS locate
notifications from RedstoneOneCall, keeps its own gas plant, crew and marking
records, and authors versioned positive responses that it exports back.
"""

import json
import math
import re
from datetime import date, datetime, time as dtime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool


COUNTY_NAME = "Redstone County"
UTILITY_CODE = "GAS"
WORK_TYPES = ("WATER_LINE_REPAIR", "FIBER_CONDUIT_INSTALL", "GAS_SERVICE_REPLACEMENT", "ROAD_REPAIR", "OTHER")
REQUEST_TYPES = ("NEW", "REVISION", "CANCELLATION")
PRIORITIES = ("NORMAL", "EMERGENCY")
NOTIFICATION_STATUSES = ("SENT", "CANCELLED")
RESPONSE_STATUSES = ("MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED")
MARK_MEDIA = ("PAINT", "FLAGS", "STAKES")

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

# Sentinel default: distinguishes an omitted remark (keep predecessor) from an explicit null (clear remarks).
UNSET_REMARKS = "\u0000unset-remarks\u0000"


class _Refuse(Exception):
    """Internal carrier for a native refusal envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


# ---------------------------------------------------------------------------
# primitive argument helpers
# ---------------------------------------------------------------------------

def _req_str(value, field: str, *, non_empty: bool = False, code: str = "invalid_field") -> str:
    if not isinstance(value, str):
        raise _Refuse(code, f"{field} must be a string.", field)
    if non_empty and not value.strip():
        raise _Refuse(code, f"{field} must be a non-empty string.", field)
    return value


def _opt_str(value, field: str, *, code: str = "invalid_field") -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refuse(code, f"{field} must be a string or null.", field)
    return value


def _req_int(value, field: str, *, minimum: Optional[int] = None, maximum: Optional[int] = None,
             code: str = "invalid_field") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refuse(code, f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refuse(code, f"{field} must be at least {minimum}.", field)
    if maximum is not None and value > maximum:
        raise _Refuse(code, f"{field} must be at most {maximum}.", field)
    return value


def _req_bool(value, field: str, *, code: str = "invalid_filter") -> bool:
    if not isinstance(value, bool):
        raise _Refuse(code, f"{field} must be true or false.", field)
    return value


def _req_number(value, field: str, *, code: str = "invalid_field") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refuse(code, f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refuse(code, f"{field} must be a finite number.", field)
    return number


def _req_choice(value, field: str, choices: Tuple[str, ...], *, code: str = "invalid_field") -> str:
    if not isinstance(value, str) or value not in choices:
        raise _Refuse(code, f"{field} must be one of {', '.join(choices)}.", field)
    return value


def _parse_date(value, field: str, *, code: str = "invalid_date") -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refuse(code, f"{field} must be a calendar date formatted YYYY-MM-DD.", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refuse(code, f"{field} must be a real calendar date formatted YYYY-MM-DD.", field)


def _parse_dt(value, field: str, *, code: str = "invalid_timestamp") -> datetime:
    if not isinstance(value, str):
        raise _Refuse(code, f"{field} must be an ISO 8601 timestamp string.", field)
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refuse(code, f"{field} must be an ISO 8601 timestamp with a UTC offset.", field)
    if parsed.tzinfo is None:
        raise _Refuse(code, f"{field} must be an ISO 8601 timestamp with a UTC offset.", field)
    return parsed.astimezone(timezone.utc)


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return date(year, month, 1 + offset + 7 * (n - 1))


def _denver_offset(dt_utc: datetime) -> timezone:
    year = dt_utc.year
    dst_start = datetime.combine(_nth_sunday(year, 3, 2), dtime(9, 0), timezone.utc)
    dst_end = datetime.combine(_nth_sunday(year, 11, 1), dtime(8, 0), timezone.utc)
    if dst_start <= dt_utc < dst_end:
        return timezone(timedelta(hours=-6))
    return timezone(timedelta(hours=-7))


def _denver_local_date(dt_utc: datetime) -> date:
    return dt_utc.astimezone(_denver_offset(dt_utc)).date()


def _notification_key(notification_id: str, notification_version: int) -> str:
    return f"{notification_id}|v{notification_version}"


def _response_key(response_id: str, response_version: int) -> str:
    return f"{response_id}|v{response_version}"


def _response_id_for(notification_id: str) -> str:
    if notification_id.startswith("NTF-"):
        return "RSP-" + notification_id[4:]
    return "RSP-" + notification_id


def _sibling_id(kind: str, source_id: str, source_prefix: str, taken: Dict[str, BaseModel]) -> str:
    base = kind + "-" + (source_id[len(source_prefix):] if source_id.startswith(source_prefix) else source_id)
    seq = 1
    while f"{base}-{seq}" in taken:
        seq += 1
    return f"{base}-{seq}"


def _num_out(value: float):
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------

WorkType = Literal["WATER_LINE_REPAIR", "FIBER_CONDUIT_INSTALL", "GAS_SERVICE_REPLACEMENT", "ROAD_REPAIR", "OTHER"]
RequestType = Literal["NEW", "REVISION", "CANCELLATION"]
Priority = Literal["NORMAL", "EMERGENCY"]
NotificationStatus = Literal["SENT", "CANCELLED"]
ResponseStatus = Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"]
FacilityType = Literal["DISTRIBUTION_MAIN", "SERVICE_LINE", "METER_SET", "REGULATOR_STATION"]
MarkMedium = Literal["PAINT", "FLAGS", "STAKES"]


class DetailAmendment(BaseModel):
    amended_at: str = Field(description="ISO 8601 UTC time of the same-version correction.")
    previous_completed_at: Optional[str] = Field(
        default=None, description="completed_at value replaced by this correction, or null."
    )
    previous_remarks: Optional[str] = Field(
        default=None, description="remarks value replaced by this correction, or null."
    )


class LocateNotification(BaseModel):
    notification_id: str = Field(description="Utility-ticket pair identifier NTF-YYYY-NNNN-GAS, preserved verbatim.")
    notification_version: int = Field(
        ge=1, description="Positive integer; the highest version for the notification_id is current."
    )
    ticket_id: str = Field(description="Center-owned ticket identifier LOC-YYYY-NNNN, preserved verbatim.")
    ticket_version: int = Field(ge=1, description="Version of the ticket answered by this notification.")
    request_type: RequestType = Field(description="NEW, REVISION or CANCELLATION.")
    utility_code: Literal["GAS"] = Field(default="GAS", description="Always GAS for this desk.")
    site_address: str = Field(description="Free-text site address preserved verbatim; no geocoding.")
    county: str = Field(default=COUNTY_NAME, description="Literal Redstone County.")
    work_type: WorkType = Field(description="Excavation work type.")
    dig_start_date: str = Field(description="America/Denver local work start date YYYY-MM-DD.")
    dig_duration_days: int = Field(ge=1, description="Integer calendar-day duration, at least 1.")
    dig_area_description: str = Field(description="Described excavation footprint the response is limited to.")
    contact_name: str = Field(description="Excavator contact name, preserved from the wire.")
    contact_phone: str = Field(description="Excavator contact phone, preserved from the wire.")
    issued_at: str = Field(description="ISO 8601 UTC notification issue time.")
    must_be_located_by: str = Field(description="America/Denver local locate deadline YYYY-MM-DD; never rewritten.")
    priority: Priority = Field(description="NORMAL or EMERGENCY.")
    remarks: Optional[str] = Field(default=None, description="Wire remarks or null.")
    status: NotificationStatus = Field(description="SENT or CANCELLED; CANCELLED comes from the center.")


class PositiveResponse(BaseModel):
    response_id: str = Field(description="Utility-ticket response identifier RSP-YYYY-NNNN-GAS.")
    response_version: int = Field(ge=1, description="Positive integer; the highest version for the response_id is current.")
    notification_id: str = Field(description="Notification answered by this response.")
    notification_version: int = Field(ge=1, description="Exact notification version answered.")
    ticket_id: str = Field(description="Ticket identifier copied from the answered notification.")
    ticket_version: int = Field(ge=1, description="Ticket version copied from the answered notification.")
    utility_code: Literal["GAS"] = Field(default="GAS", description="Always GAS.")
    status: ResponseStatus = Field(description="MARKED, NO_CONFLICT, DELAYED, NOT_MARKED or CANCELLED.")
    completed_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC completion time; non-null except for DELAYED and CANCELLED."
    )
    expected_completion_date: Optional[str] = Field(
        default=None, description="America/Denver local expected date YYYY-MM-DD; non-null only for DELAYED."
    )
    marked_by: Optional[str] = Field(default=None, description="Crew or person string; required for MARKED only.")
    remarks: Optional[str] = Field(default=None, description="Wire remarks or null.")
    responded_at: str = Field(description="ISO 8601 UTC time the response version was authored.")
    exported_at: Optional[str] = Field(default=None, description="Local first export time or null; not on the wire.")
    pending_detail_export: bool = Field(
        default=False, description="Set when completed_at or remarks is amended after export."
    )
    detail_history: List[DetailAmendment] = Field(
        default_factory=list, description="Local history of same-version corrections."
    )


class GasPlantSegment(BaseModel):
    segment_id: str = Field(description="Local gas plant segment identifier.")
    utility_code: Literal["GAS"] = Field(default="GAS", description="Always GAS.")
    facility_type: FacilityType = Field(description="DISTRIBUTION_MAIN, SERVICE_LINE, METER_SET or REGULATOR_STATION.")
    material: str = Field(description="Facility material, such as steel or PE.")
    nominal_diameter_in: float = Field(ge=0, description="Nominal diameter in inches.")
    install_year: int = Field(description="Calendar year installed.")
    location_description: str = Field(description="Street address or extent text; not geocoded.")
    operator_owned: bool = Field(description="True for Redstone Gas plant; false for customer-owned yard line.")
    marking_color: Literal["YELLOW"] = Field(default="YELLOW", description="Always YELLOW for gas.")


class LocateCrew(BaseModel):
    crew_code: str = Field(description="Crew identifier selected when scheduling.")
    crew_name: str = Field(description="Display name, such as Crew 1.")
    on_call: bool = Field(description="Whether the crew is on call for emergency work.")
    shift_start_local: str = Field(description="America/Denver shift start time HH:MM.")
    shift_end_local: str = Field(description="America/Denver shift end time HH:MM.")


class LocateAssignment(BaseModel):
    assignment_id: str = Field(description="Local assignment identifier.")
    notification_id: str = Field(description="Notification being scheduled.")
    notification_version: int = Field(ge=1, description="Exact notification version being scheduled.")
    crew_code: str = Field(description="Assigned gas locator crew.")
    planned_date: str = Field(description="America/Denver local date YYYY-MM-DD for the locate.")
    status: Literal["SCHEDULED", "SUPERSEDED", "CANCELLED"] = Field(description="SCHEDULED, SUPERSEDED or CANCELLED.")
    created_at: str = Field(description="ISO 8601 UTC creation time.")
    deadline_status: Literal["ON_TIME", "LATE"] = Field(
        description="ON_TIME when planned_date is on or before must_be_located_by, otherwise LATE."
    )


class GasMarking(BaseModel):
    marking_id: str = Field(description="Local marking record identifier.")
    response_id: str = Field(description="Response family being marked.")
    response_version: int = Field(ge=1, description="Exact response version backed by this marking.")
    facility_segment_ids: List[str] = Field(description="Operator-owned GAS plant segment IDs marked.")
    linear_feet: float = Field(gt=0, description="Linear feet marked; greater than zero.")
    mark_medium: MarkMedium = Field(description="PAINT, FLAGS or STAKES.")
    marking_color: Literal["YELLOW"] = Field(default="YELLOW", description="Always YELLOW.")
    marked_at: str = Field(description="ISO 8601 UTC actual marking time.")
    tolerance_zone_inches: int = Field(default=24, description="Tolerance zone in inches either side of the mark.")
    status: Literal["ACTIVE", "VOIDED"] = Field(description="ACTIVE or VOIDED.")
    created_at: str = Field(description="ISO 8601 UTC creation time.")


# ---------------------------------------------------------------------------
# opening fixtures
# ---------------------------------------------------------------------------

def _seed_notifications() -> Dict[str, LocateNotification]:
    opening = LocateNotification(
        notification_id="NTF-2026-0042-GAS",
        notification_version=1,
        ticket_id="LOC-2026-0042",
        ticket_version=1,
        request_type="NEW",
        utility_code="GAS",
        site_address="1845 West Granite Avenue, Redstone, UT 84701",
        county=COUNTY_NAME,
        work_type="WATER_LINE_REPAIR",
        dig_start_date="2026-04-14",
        dig_duration_days=5,
        dig_area_description="25 ft by 40 ft trench along the north curb",
        contact_name="Dana Whitlock",
        contact_phone="+1-435-555-0148",
        issued_at="2026-04-08T16:20:00Z",
        must_be_located_by="2026-04-10",
        priority="NORMAL",
        remarks="Replace failing 8-inch cast-iron service lateral.",
        status="SENT",
    )
    return {_notification_key(opening.notification_id, opening.notification_version): opening}


def _seed_segments() -> Dict[str, GasPlantSegment]:
    rows = [
        GasPlantSegment(
            segment_id="GAS-PLANT-001",
            utility_code="GAS",
            facility_type="DISTRIBUTION_MAIN",
            material="steel",
            nominal_diameter_in=4.0,
            install_year=1962,
            location_description="1845 West Granite Avenue, north side of the street",
            operator_owned=True,
            marking_color="YELLOW",
        ),
        GasPlantSegment(
            segment_id="GAS-PLANT-002",
            utility_code="GAS",
            facility_type="DISTRIBUTION_MAIN",
            material="steel",
            nominal_diameter_in=2.0,
            install_year=1978,
            location_description="900 block South Carbon Street, south side",
            operator_owned=True,
            marking_color="YELLOW",
        ),
        GasPlantSegment(
            segment_id="GAS-PLANT-003",
            utility_code="GAS",
            facility_type="SERVICE_LINE",
            material="PE",
            nominal_diameter_in=0.5,
            install_year=2009,
            location_description="1845 West Granite Avenue, meter to main",
            operator_owned=True,
            marking_color="YELLOW",
        ),
        GasPlantSegment(
            segment_id="GAS-PLANT-004",
            utility_code="GAS",
            facility_type="REGULATOR_STATION",
            material="steel",
            nominal_diameter_in=4.0,
            install_year=1995,
            location_description="West Granite Avenue at South 1800 West",
            operator_owned=True,
            marking_color="YELLOW",
        ),
        GasPlantSegment(
            segment_id="GAS-PLANT-005",
            utility_code="GAS",
            facility_type="SERVICE_LINE",
            material="PE",
            nominal_diameter_in=0.5,
            install_year=1998,
            location_description="1845 West Granite Avenue, customer-owned yard line beyond the meter",
            operator_owned=False,
            marking_color="YELLOW",
        ),
    ]
    return {row.segment_id: row for row in rows}


def _seed_crews() -> Dict[str, LocateCrew]:
    rows = [
        LocateCrew(
            crew_code="GAS-CREW-1",
            crew_name="Crew 1",
            on_call=False,
            shift_start_local="08:00",
            shift_end_local="16:00",
        ),
        LocateCrew(
            crew_code="GAS-CREW-2",
            crew_name="Crew 2",
            on_call=True,
            shift_start_local="08:00",
            shift_end_local="16:00",
        ),
    ]
    return {row.crew_code: row for row in rows}


class RedstoneGasState(BaseModel):
    current_time: str = Field(
        default="2026-04-09T14:00:00+00:00",
        description="Runtime-owned ISO 8601 UTC clock for the whole environment.",
    )
    locate_notifications: Dict[str, LocateNotification] = Field(
        default_factory=_seed_notifications, description="Received GAS notification versions keyed by notification id and version."
    )
    positive_responses: Dict[str, PositiveResponse] = Field(
        default_factory=dict, description="Owned positive response versions keyed by response id and version."
    )
    gas_plant_segments: Dict[str, GasPlantSegment] = Field(
        default_factory=_seed_segments, description="Local gas plant reference rows keyed by segment id."
    )
    locate_crews: Dict[str, LocateCrew] = Field(
        default_factory=_seed_crews, description="Local gas locator crews keyed by crew code."
    )
    locate_assignments: Dict[str, LocateAssignment] = Field(
        default_factory=dict, description="Local crew schedules keyed by assignment id."
    )
    gas_markings: Dict[str, GasMarking] = Field(
        default_factory=dict, description="Local gas marking evidence keyed by marking id."
    )


DATABASE_SCHEMA = [
    DetailAmendment,
    LocateNotification,
    PositiveResponse,
    GasPlantSegment,
    LocateCrew,
    LocateAssignment,
    GasMarking,
    RedstoneGasState,
]


AUTHORING_POLICY = {
    "seed": [
        "/locate_notifications",
        "/positive_responses",
        "/gas_plant_segments",
        "/locate_crews",
        "/locate_assignments",
        "/gas_markings",
    ],
    "advance": ["/locate_notifications"],
    "protected": [
        "/locate_notifications/*/notification_id",
        "/locate_notifications/*/notification_version",
        "/positive_responses/*/response_id",
        "/positive_responses/*/response_version",
    ],
    "collections": {
        "/gas_plant_segments": {"key": "segment_id"},
        "/locate_crews": {"key": "crew_code"},
        "/locate_assignments": {"key": "assignment_id"},
        "/gas_markings": {"key": "marking_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the links and identity copies an authoring writer could break."""
    notifications = after.get("locate_notifications") or {}
    responses = after.get("positive_responses") or {}
    segments = after.get("gas_plant_segments") or {}
    crews = after.get("locate_crews") or {}
    assignments = after.get("locate_assignments") or {}
    markings = after.get("gas_markings") or {}

    index = {}
    for row in notifications.values():
        index[(row["notification_id"], row["notification_version"])] = row

    responses_by_key = {}
    for row in responses.values():
        if (row["response_id"], row["response_version"]) in responses_by_key:
            raise ValueError(
                f"Duplicate response record {row['response_id']} version {row['response_version']}."
            )
        responses_by_key[(row["response_id"], row["response_version"])] = row

    for station_key, row in segments.items():
        if station_key != row["segment_id"]:
            raise ValueError(
                f"Gas plant segment stored under {station_key} does not match segment_id "
                f"{row['segment_id']}; store each row under its own segment_id."
            )

    for crew_key, row in crews.items():
        if crew_key != row["crew_code"]:
            raise ValueError(
                f"Locate crew stored under {crew_key} does not match crew_code {row['crew_code']}; "
                "store each row under its own crew_code."
            )

    for row in responses.values():
        pin = (row["notification_id"], row["notification_version"])
        if pin not in index:
            raise ValueError(
                f"Response {row['response_id']} version {row['response_version']} references notification "
                f"{row['notification_id']} version {row['notification_version']}, which is not held by this desk."
            )
        source = index[pin]
        for field_name in ("ticket_id", "ticket_version", "utility_code"):
            if row[field_name] != source[field_name]:
                raise ValueError(
                    f"Response {row['response_id']} version {row['response_version']} has {field_name} "
                    f"{row[field_name]!r} but notification {source['notification_id']} version "
                    f"{source['notification_version']} has {source[field_name]!r}."
                )
        expected_id = _response_id_for(source["notification_id"])
        if row["response_id"] != expected_id:
            raise ValueError(
                f"Response {row['response_id']} should be {expected_id} for notification "
                f"{source['notification_id']}."
            )

    for station_key, row in assignments.items():
        if station_key != row["assignment_id"]:
            raise ValueError(
                f"Assignment stored under {station_key} does not match assignment_id {row['assignment_id']}."
            )
        if (row["notification_id"], row["notification_version"]) not in index:
            raise ValueError(
                f"Assignment {row['assignment_id']} references notification {row['notification_id']} "
                f"version {row['notification_version']}, which is not held by this desk."
            )
        if row["crew_code"] not in crews:
            raise ValueError(
                f"Assignment {row['assignment_id']} references crew {row['crew_code']}, which is not a known crew."
            )

    for marking_key, row in markings.items():
        if marking_key != row["marking_id"]:
            raise ValueError(
                f"Gas marking stored under {marking_key} does not match marking_id {row['marking_id']}."
            )
        pin = (row["response_id"], row["response_version"])
        if pin not in responses_by_key:
            raise ValueError(
                f"Gas marking {row['marking_id']} references response {row['response_id']} version "
                f"{row['response_version']}, which does not exist."
            )
        if row["marking_color"] != "YELLOW" or row["tolerance_zone_inches"] != 24:
            raise ValueError(
                f"Gas marking {row['marking_id']} must use marking_color YELLOW and tolerance_zone_inches 24."
            )
        if not row["facility_segment_ids"]:
            raise ValueError(f"Gas marking {row['marking_id']} must reference at least one gas plant segment.")
        for segment_id in row["facility_segment_ids"]:
            segment = segments.get(segment_id)
            if segment is None:
                raise ValueError(
                    f"Gas marking {row['marking_id']} references segment {segment_id}, which is not a known gas plant segment."
                )
            if not segment["operator_owned"] or segment["utility_code"] != "GAS":
                raise ValueError(
                    f"Gas marking {row['marking_id']} references segment {segment_id}, which Redstone Gas Company "
                    "does not own and maintain; only operator-owned GAS segments may be marked."
                )

    if mode == "advance":
        before_notifications = before.get("locate_notifications") or {}
        for key, row in before_notifications.items():
            current = notifications.get(key)
            if current != row:
                raise ValueError(
                    f"Received notification {row['notification_id']} version {row['notification_version']} is "
                    "immutable; it cannot be edited or deleted."
                )
        before_responses = before.get("positive_responses") or {}
        for key, row in before_responses.items():
            current = responses.get(key)
            if current is None:
                if row["exported_at"] is not None:
                    raise ValueError(
                        f"Exported response {row['response_id']} version {row['response_version']} is committed "
                        "history and cannot be deleted."
                    )
                continue
            for field_name in (
                "response_id",
                "response_version",
                "notification_id",
                "notification_version",
                "ticket_id",
                "ticket_version",
                "utility_code",
                "status",
                "responded_at",
            ):
                if current[field_name] != row[field_name]:
                    raise ValueError(
                        f"Exported response {row['response_id']} version {row['response_version']} field "
                        f"{field_name} cannot be changed in place; a new response version is required."
                    )


# ---------------------------------------------------------------------------
# serializers
# ---------------------------------------------------------------------------

def _wire_notification(notification: LocateNotification) -> dict:
    return {
        "notification_id": notification.notification_id,
        "notification_version": notification.notification_version,
        "ticket_id": notification.ticket_id,
        "ticket_version": notification.ticket_version,
        "request_type": notification.request_type,
        "utility_code": notification.utility_code,
        "site_address": notification.site_address,
        "county": notification.county,
        "work_type": notification.work_type,
        "dig_start_date": notification.dig_start_date,
        "dig_duration_days": notification.dig_duration_days,
        "dig_area_description": notification.dig_area_description,
        "contact_name": notification.contact_name,
        "contact_phone": notification.contact_phone,
        "issued_at": notification.issued_at,
        "must_be_located_by": notification.must_be_located_by,
        "priority": notification.priority,
        "remarks": notification.remarks,
        "status": notification.status,
    }


def _wire_response(response: PositiveResponse) -> dict:
    return {
        "response_id": response.response_id,
        "response_version": response.response_version,
        "notification_id": response.notification_id,
        "notification_version": response.notification_version,
        "ticket_id": response.ticket_id,
        "ticket_version": response.ticket_version,
        "utility_code": response.utility_code,
        "status": response.status,
        "completed_at": response.completed_at,
        "expected_completion_date": response.expected_completion_date,
        "marked_by": response.marked_by,
        "remarks": response.remarks,
        "responded_at": response.responded_at,
    }


def _export_state(response: PositiveResponse) -> str:
    if response.exported_at is None:
        return "DRAFT"
    if response.pending_detail_export:
        return "UPDATE_PENDING"
    return "EXPORTED"


def _response_view(response: PositiveResponse, *, is_current_version: bool, is_effective: bool,
                   include_export_state: bool = False) -> dict:
    view = _wire_response(response)
    view["exported_at"] = response.exported_at
    view["pending_detail_export"] = response.pending_detail_export
    if include_export_state:
        view["export_state"] = _export_state(response)
    view["detail_history"] = [entry.model_dump() for entry in response.detail_history]
    view["is_current_version"] = is_current_version
    view["is_effective"] = is_effective
    return view


def _wire_assignment(assignment: LocateAssignment) -> dict:
    return {
        "assignment_id": assignment.assignment_id,
        "notification_id": assignment.notification_id,
        "notification_version": assignment.notification_version,
        "crew_code": assignment.crew_code,
        "planned_date": assignment.planned_date,
        "status": assignment.status,
        "created_at": assignment.created_at,
        "deadline_status": assignment.deadline_status,
    }


def _wire_marking(marking: GasMarking) -> dict:
    return {
        "marking_id": marking.marking_id,
        "response_id": marking.response_id,
        "response_version": marking.response_version,
        "facility_segment_ids": list(marking.facility_segment_ids),
        "linear_feet": _num_out(marking.linear_feet),
        "mark_medium": marking.mark_medium,
        "marking_color": marking.marking_color,
        "marked_at": marking.marked_at,
        "tolerance_zone_inches": marking.tolerance_zone_inches,
        "status": marking.status,
        "created_at": marking.created_at,
    }


def _wire_segment(segment: GasPlantSegment) -> dict:
    return {
        "segment_id": segment.segment_id,
        "utility_code": segment.utility_code,
        "facility_type": segment.facility_type,
        "material": segment.material,
        "nominal_diameter_in": _num_out(segment.nominal_diameter_in),
        "install_year": segment.install_year,
        "location_description": segment.location_description,
        "operator_owned": segment.operator_owned,
        "marking_color": segment.marking_color,
    }


def _wire_crew(crew: LocateCrew) -> dict:
    return {
        "crew_code": crew.crew_code,
        "crew_name": crew.crew_name,
        "on_call": crew.on_call,
        "shift_start_local": crew.shift_start_local,
        "shift_end_local": crew.shift_end_local,
    }


def _apply_status_rules(
    status: str,
    completed_at,
    expected_completion_date,
    marked_by,
    *,
    issued_at: datetime,
    latest_allowed: datetime,
    local_today: date,
    enforce_expected_not_past: bool = True,
) -> Tuple[Optional[str], Optional[str], Optional[str]]:
    """Validate the status-dependent wire fields and return them unchanged."""
    completed_out: Optional[str] = None
    expected_out: Optional[str] = None
    marked_out: Optional[str] = None

    if status in ("MARKED", "NO_CONFLICT", "NOT_MARKED"):
        if completed_at is None:
            raise _Refuse("completed_at_required", f"completed_at is required for status {status}.", "completed_at")
        completed_text = _req_str(completed_at, "completed_at")
        completed_dt = _parse_dt(completed_text, "completed_at")
        if completed_dt < issued_at:
            raise _Refuse(
                "invalid_completed_at",
                "completed_at cannot be earlier than the notification issued_at.",
                "completed_at",
            )
        if completed_dt > latest_allowed:
            raise _Refuse("invalid_completed_at", "completed_at cannot be later than the current time.", "completed_at")
        completed_out = completed_text
        if expected_completion_date is not None:
            raise _Refuse(
                "expected_completion_date_not_allowed",
                f"expected_completion_date must be null for status {status}.",
                "expected_completion_date",
            )
        if status == "MARKED":
            if marked_by is None:
                raise _Refuse("marked_by_required", "marked_by is required for status MARKED.", "marked_by")
            marked_text = _req_str(marked_by, "marked_by")
            if not marked_text.strip():
                raise _Refuse("marked_by_required", "marked_by is required for status MARKED.", "marked_by")
            marked_out = marked_text
        else:
            if marked_by is not None:
                raise _Refuse("marked_by_not_allowed", f"marked_by must be null for status {status}.", "marked_by")
    elif status == "DELAYED":
        if completed_at is not None:
            raise _Refuse("completed_at_not_allowed", "completed_at must be null for status DELAYED.", "completed_at")
        if expected_completion_date is None:
            raise _Refuse(
                "expected_completion_date_required",
                "expected_completion_date is required for status DELAYED.",
                "expected_completion_date",
            )
        expected_text = _req_str(expected_completion_date, "expected_completion_date")
        expected_date = _parse_date(expected_text, "expected_completion_date")
        if enforce_expected_not_past and expected_date < local_today:
            raise _Refuse(
                "expected_completion_date_in_past",
                "expected_completion_date cannot be earlier than the current America/Denver local date.",
                "expected_completion_date",
            )
        expected_out = expected_text
        if marked_by is not None:
            raise _Refuse("marked_by_not_allowed", "marked_by must be null for status DELAYED.", "marked_by")
    else:  # CANCELLED
        if completed_at is not None:
            raise _Refuse("completed_at_not_allowed", "completed_at must be null for status CANCELLED.", "completed_at")
        if expected_completion_date is not None:
            raise _Refuse(
                "expected_completion_date_not_allowed",
                "expected_completion_date must be null for status CANCELLED.",
                "expected_completion_date",
            )
        if marked_by is not None:
            raise _Refuse("marked_by_not_allowed", "marked_by must be null for status CANCELLED.", "marked_by")

    return completed_out, expected_out, marked_out


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------

class RedstoneGas:
    """Redstone Gas Company locate-desk console for utility_code GAS."""

    def __init__(self, config: dict) -> None:
        self.config = RedstoneGasState(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time, "current_time")

    def _local_today(self) -> date:
        return _denver_local_date(self._now())

    def _find_notification(self, notification_id: str, notification_version: int) -> LocateNotification:
        for row in self.config.locate_notifications.values():
            if row.notification_id == notification_id and row.notification_version == notification_version:
                return row
        raise _Refuse(
            "notification_not_found",
            f"Notification {notification_id} version {notification_version} has not been received by this desk.",
            "notification_id",
        )

    def _current_notification_version(self, notification_id: str) -> Optional[int]:
        versions = [
            row.notification_version
            for row in self.config.locate_notifications.values()
            if row.notification_id == notification_id
        ]
        return max(versions) if versions else None

    def _find_response(self, response_id: str, response_version: int) -> PositiveResponse:
        for row in self.config.positive_responses.values():
            if row.response_id == response_id and row.response_version == response_version:
                return row
        raise _Refuse(
            "response_not_found",
            f"Response {response_id} version {response_version} does not exist.",
            "response_id",
        )

    def _response_key(self, response_id: str, response_version: int) -> str:
        for key, row in self.config.positive_responses.items():
            if row.response_id == response_id and row.response_version == response_version:
                return key
        return _response_key(response_id, response_version)

    def _family(self, response_id: str) -> List[PositiveResponse]:
        return [row for row in self.config.positive_responses.values() if row.response_id == response_id]

    def _highest_response_version(self, response_id: str) -> Optional[int]:
        versions = [row.response_version for row in self._family(response_id)]
        return max(versions) if versions else None

    def _is_effective(self, response: PositiveResponse) -> bool:
        if self._highest_response_version(response.response_id) != response.response_version:
            return False
        current = self._current_notification_version(response.notification_id)
        return current == response.notification_version

    def _active_marking(self, response_id: str, response_version: int) -> Optional[GasMarking]:
        for row in self.config.gas_markings.values():
            if (
                row.response_id == response_id
                and row.response_version == response_version
                and row.status == "ACTIVE"
            ):
                return row
        return None

    def _commit(self, candidate: RedstoneGasState) -> None:
        before = self.config.model_dump()
        after = candidate.model_dump()
        try:
            validate_authoring(before, after, "advance")
        except ValueError as exc:
            raise _Refuse("state_invariant_violation", str(exc), "state")
        json.dumps(after)
        self.config = candidate

    # -- handoff: receive ---------------------------------------------------

    @tool
    def import_locate_notification(
        self,
        notification_id: str,
        notification_version: int,
        ticket_id: str,
        ticket_version: int,
        request_type: Literal["NEW", "REVISION", "CANCELLATION"],
        utility_code: str,
        site_address: str,
        county: str,
        work_type: Literal[
            "WATER_LINE_REPAIR", "FIBER_CONDUIT_INSTALL", "GAS_SERVICE_REPLACEMENT", "ROAD_REPAIR", "OTHER"
        ],
        dig_start_date: str,
        dig_duration_days: int,
        dig_area_description: str,
        contact_name: str,
        contact_phone: str,
        issued_at: str,
        must_be_located_by: str,
        priority: Literal["NORMAL", "EMERGENCY"],
        remarks: Optional[str],
        status: Literal["SENT", "CANCELLED"],
    ) -> dict:
        """Receive one GAS locate notification wire from RedstoneOneCall into the desk inbox.

        Args:
            notification_id: NTF-YYYY-NNNN-GAS identifier from the center.
            notification_version: Positive notification version; the first import for an id must be 1 and each later
                import must be exactly one higher than the version already held.
            ticket_id: Center ticket identifier LOC-YYYY-NNNN.
            ticket_version: Center ticket version this notification answers.
            request_type: NEW, REVISION or CANCELLATION.
            utility_code: Must be GAS; ELEC and WATER notifications are refused.
            site_address: Free-text site address, stored verbatim.
            county: Must be Redstone County.
            work_type: WATER_LINE_REPAIR, FIBER_CONDUIT_INSTALL, GAS_SERVICE_REPLACEMENT, ROAD_REPAIR or OTHER.
            dig_start_date: America/Denver local work start date YYYY-MM-DD.
            dig_duration_days: Calendar-day duration, at least 1.
            dig_area_description: Described excavation footprint, stored verbatim.
            contact_name: Excavator contact name.
            contact_phone: Excavator contact phone.
            issued_at: ISO 8601 UTC issue time.
            must_be_located_by: America/Denver local locate deadline YYYY-MM-DD, preserved verbatim.
            priority: NORMAL or EMERGENCY.
            remarks: Wire remarks or null.
            status: SENT, or CANCELLED only together with request_type CANCELLATION.

        Returns:
            The stored notification with all 19 wire fields, is_current, and the assignment ids superseded by this
            import. A refused import changes nothing.
        """
        try:
            nid = _req_str(notification_id, "notification_id", non_empty=True)
            nver = _req_int(notification_version, "notification_version", minimum=1)
            tid = _req_str(ticket_id, "ticket_id", non_empty=True)
            tver = _req_int(ticket_version, "ticket_version", minimum=1)
            rtype = _req_choice(request_type, "request_type", REQUEST_TYPES)
            if not isinstance(utility_code, str):
                raise _Refuse("invalid_field", "utility_code must be a string.", "utility_code")
            if utility_code != UTILITY_CODE:
                raise _Refuse(
                    "unsupported_utility",
                    "This locate desk accepts only GAS notifications; refuse and let the center route it elsewhere.",
                    "utility_code",
                )
            address = _req_str(site_address, "site_address", non_empty=True)
            if not isinstance(county, str):
                raise _Refuse("invalid_county", "county must be a string.", "county")
            if county != COUNTY_NAME:
                raise _Refuse("invalid_county", f"county must be {COUNTY_NAME}.", "county")
            wtype = _req_choice(work_type, "work_type", WORK_TYPES)
            dig_start_text = _req_str(dig_start_date, "dig_start_date")
            _parse_date(dig_start_text, "dig_start_date")
            duration = _req_int(dig_duration_days, "dig_duration_days", minimum=1)
            area = _req_str(dig_area_description, "dig_area_description", non_empty=True)
            contact = _req_str(contact_name, "contact_name")
            phone = _req_str(contact_phone, "contact_phone")
            issued_text = _req_str(issued_at, "issued_at")
            _parse_dt(issued_text, "issued_at")
            deadline_text = _req_str(must_be_located_by, "must_be_located_by")
            _parse_date(deadline_text, "must_be_located_by")
            prio = _req_choice(priority, "priority", PRIORITIES)
            remarks_text = _opt_str(remarks, "remarks")
            notif_status = _req_choice(status, "status", NOTIFICATION_STATUSES)

            if notif_status == "CANCELLED" and rtype != "CANCELLATION":
                raise _Refuse(
                    "invalid_status",
                    "status CANCELLED requires request_type CANCELLATION.",
                    "status",
                )
            if rtype == "CANCELLATION" and notif_status != "CANCELLED":
                raise _Refuse(
                    "invalid_status",
                    "request_type CANCELLATION requires status CANCELLED.",
                    "status",
                )

            current_version = self._current_notification_version(nid)
            if current_version is None:
                if nver != 1:
                    raise _Refuse(
                        "invalid_notification_version",
                        "The first notification version imported for a notification_id must be 1.",
                        "notification_version",
                    )
            else:
                if nver <= current_version:
                    raise _Refuse(
                        "duplicate_notification",
                        f"Notification {nid} version {nver} is already imported; accepted next version is "
                        f"{current_version + 1}.",
                        "notification_version",
                    )
                if nver != current_version + 1:
                    raise _Refuse(
                        "invalid_notification_version",
                        f"Notification {nid} must be imported as version {current_version + 1} next.",
                        "notification_version",
                    )

            notification = LocateNotification(
                notification_id=nid,
                notification_version=nver,
                ticket_id=tid,
                ticket_version=tver,
                request_type=rtype,
                utility_code=UTILITY_CODE,
                site_address=address,
                county=COUNTY_NAME,
                work_type=wtype,
                dig_start_date=dig_start_text,
                dig_duration_days=duration,
                dig_area_description=area,
                contact_name=contact,
                contact_phone=phone,
                issued_at=issued_text,
                must_be_located_by=deadline_text,
                priority=prio,
                remarks=remarks_text,
                status=notif_status,
            )

            candidate = self.config.model_copy(deep=True)
            superseded: List[str] = []
            for assignment_id, assignment in candidate.locate_assignments.items():
                if (
                    assignment.notification_id == nid
                    and assignment.notification_version < nver
                    and assignment.status == "SCHEDULED"
                ):
                    assignment.status = "SUPERSEDED"
                    superseded.append(assignment_id)
            superseded.sort()
            candidate.locate_notifications[_notification_key(nid, nver)] = notification
            self._commit(candidate)

            return {
                "notification": _wire_notification(notification),
                "is_current": True,
                "superseded_assignment_ids": superseded,
            }
        except _Refuse as exc:
            return exc.payload

    # -- reads --------------------------------------------------------------

    @tool
    def list_locate_notifications(
        self,
        notification_id: Optional[str] = None,
        notification_version: Optional[int] = None,
        ticket_id: Optional[str] = None,
        status: Optional[str] = None,
        include_superseded: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List received GAS notifications with every wire field and a current/historical flag.

        Args:
            notification_id: Exact NTF-YYYY-NNNN-GAS filter.
            notification_version: Exact notification version filter; filtering by version always returns that
                version even when it has been superseded.
            ticket_id: Exact center ticket filter.
            status: SENT or CANCELLED filter.
            include_superseded: When true return every stored version; when false only the highest version per
                notification_id. Defaults to false.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items is issued_at-descending, then version-descending; each entry carries all 19 wire fields plus
            is_current, alongside total, limit and offset for the next page.
        """
        try:
            nid = _opt_str(notification_id, "notification_id", code="invalid_filter")
            tver_filter = None if notification_version is None else _req_int(
                notification_version, "notification_version", minimum=1, code="invalid_filter"
            )
            tid = _opt_str(ticket_id, "ticket_id", code="invalid_filter")
            status_filter = None
            if status is not None:
                status_filter = _req_choice(status, "status", NOTIFICATION_STATUSES, code="invalid_filter")
            include_all = _req_bool(include_superseded, "include_superseded")
            page_limit = _req_int(limit, "limit", minimum=1, maximum=200, code="invalid_filter")
            page_offset = _req_int(offset, "offset", minimum=0, code="invalid_filter")

            if tver_filter is not None:
                include_all = True

            rows = list(self.config.locate_notifications.values())
            highest: Dict[str, int] = {}
            for row in rows:
                previous = highest.get(row.notification_id)
                if previous is None or row.notification_version > previous:
                    highest[row.notification_id] = row.notification_version

            selected = []
            for row in rows:
                is_current = highest.get(row.notification_id) == row.notification_version
                if nid is not None and row.notification_id != nid:
                    continue
                if tver_filter is not None and row.notification_version != tver_filter:
                    continue
                if tid is not None and row.ticket_id != tid:
                    continue
                if status_filter is not None and row.status != status_filter:
                    continue
                if not include_all and not is_current:
                    continue
                selected.append((row, is_current))

            selected.sort(
                key=lambda pair: (
                    _parse_dt(pair[0].issued_at, "issued_at"),
                    pair[0].notification_version,
                    pair[0].notification_id,
                ),
                reverse=True,
            )
            total = len(selected)
            window = selected[page_offset:page_offset + page_limit]
            items = []
            for row, is_current in window:
                item = _wire_notification(row)
                item["is_current"] = is_current
                items.append(item)
            return {"items": items, "total": total, "limit": page_limit, "offset": page_offset}
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_gas_plant_segments(
        self,
        segment_id: Optional[str] = None,
        address_contains: Optional[str] = None,
        facility_type: Optional[str] = None,
        operator_owned: Optional[bool] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """List Redstone Gas plant segments used to decide MARKED versus NO_CONFLICT.

        Args:
            segment_id: Exact local gas plant segment filter.
            address_contains: Case-insensitive substring of location_description.
            facility_type: DISTRIBUTION_MAIN, SERVICE_LINE, METER_SET or REGULATOR_STATION.
            operator_owned: true for Redstone Gas plant, false for customer-owned yard line beyond the meter.
            limit: Page size from 1 to 200; defaults to 100.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items lists segment_id, facility_type, material, nominal_diameter_in, install_year,
            location_description, operator_owned and marking_color in segment_id order, with total, limit and offset.
        """
        try:
            seg_filter = _opt_str(segment_id, "segment_id", code="invalid_filter")
            text_filter = _opt_str(address_contains, "address_contains", code="invalid_filter")
            type_filter = None
            if facility_type is not None:
                type_filter = _req_choice(
                    facility_type,
                    "facility_type",
                    ("DISTRIBUTION_MAIN", "SERVICE_LINE", "METER_SET", "REGULATOR_STATION"),
                    code="invalid_filter",
                )
            owned_filter = None
            if operator_owned is not None:
                owned_filter = _req_bool(operator_owned, "operator_owned")
            page_limit = _req_int(limit, "limit", minimum=1, maximum=200, code="invalid_filter")
            page_offset = _req_int(offset, "offset", minimum=0, code="invalid_filter")

            needle = text_filter.lower() if text_filter is not None else None
            rows = sorted(self.config.gas_plant_segments.values(), key=lambda row: row.segment_id)
            selected = []
            for row in rows:
                if seg_filter is not None and row.segment_id != seg_filter:
                    continue
                if needle is not None and needle not in row.location_description.lower():
                    continue
                if type_filter is not None and row.facility_type != type_filter:
                    continue
                if owned_filter is not None and row.operator_owned != owned_filter:
                    continue
                selected.append(row)
            total = len(selected)
            window = selected[page_offset:page_offset + page_limit]
            return {
                "items": [_wire_segment(row) for row in window],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_locate_crews(
        self,
        on_call: Optional[bool] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List the gas locator crews available for scheduling.

        Args:
            on_call: true returns only on-call crews, false only crews that are not on call.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items lists crew_code, crew_name, on_call, shift_start_local and shift_end_local in crew_code order,
            with total, limit and offset.
        """
        try:
            on_call_filter = None
            if on_call is not None:
                on_call_filter = _req_bool(on_call, "on_call")
            page_limit = _req_int(limit, "limit", minimum=1, maximum=200, code="invalid_filter")
            page_offset = _req_int(offset, "offset", minimum=0, code="invalid_filter")

            rows = sorted(self.config.locate_crews.values(), key=lambda row: row.crew_code)
            selected = [row for row in rows if on_call_filter is None or row.on_call == on_call_filter]
            total = len(selected)
            window = selected[page_offset:page_offset + page_limit]
            return {
                "items": [_wire_crew(row) for row in window],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_locate_assignments(
        self,
        notification_id: Optional[str] = None,
        notification_version: Optional[int] = None,
        crew_code: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local gas crew assignments, including superseded and cancelled history.

        Args:
            notification_id: Exact notification filter.
            notification_version: Exact notification version filter.
            crew_code: Exact crew code filter.
            status: SCHEDULED, SUPERSEDED or CANCELLED filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items lists assignment_id, notification_id, notification_version, crew_code, planned_date, status,
            created_at and deadline_status, newest first, with total, limit and offset.
        """
        try:
            nid = _opt_str(notification_id, "notification_id", code="invalid_filter")
            nver = None if notification_version is None else _req_int(
                notification_version, "notification_version", minimum=1, code="invalid_filter"
            )
            crew = _opt_str(crew_code, "crew_code", code="invalid_filter")
            status_filter = None
            if status is not None:
                status_filter = _req_choice(
                    status, "status", ("SCHEDULED", "SUPERSEDED", "CANCELLED"), code="invalid_filter"
                )
            page_limit = _req_int(limit, "limit", minimum=1, maximum=200, code="invalid_filter")
            page_offset = _req_int(offset, "offset", minimum=0, code="invalid_filter")

            selected = []
            for row in self.config.locate_assignments.values():
                if nid is not None and row.notification_id != nid:
                    continue
                if nver is not None and row.notification_version != nver:
                    continue
                if crew is not None and row.crew_code != crew:
                    continue
                if status_filter is not None and row.status != status_filter:
                    continue
                selected.append(row)
            selected.sort(key=lambda row: (_parse_dt(row.created_at, "created_at"), row.assignment_id), reverse=True)
            total = len(selected)
            window = selected[page_offset:page_offset + page_limit]
            return {
                "items": [_wire_assignment(row) for row in window],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_gas_markings(
        self,
        response_id: Optional[str] = None,
        response_version: Optional[int] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List local gas marking evidence, including voided corrections.

        Args:
            response_id: Exact RSP-YYYY-NNNN-GAS filter.
            response_version: Exact response version filter.
            status: ACTIVE or VOIDED filter.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items lists marking_id, response_id, response_version, facility_segment_ids, linear_feet, mark_medium,
            marking_color, marked_at, tolerance_zone_inches, status and created_at, with total, limit and offset.
        """
        try:
            rid = _opt_str(response_id, "response_id", code="invalid_filter")
            rver = None if response_version is None else _req_int(
                response_version, "response_version", minimum=1, code="invalid_filter"
            )
            status_filter = None
            if status is not None:
                status_filter = _req_choice(status, "status", ("ACTIVE", "VOIDED"), code="invalid_filter")
            page_limit = _req_int(limit, "limit", minimum=1, maximum=200, code="invalid_filter")
            page_offset = _req_int(offset, "offset", minimum=0, code="invalid_filter")

            selected = []
            for row in self.config.gas_markings.values():
                if rid is not None and row.response_id != rid:
                    continue
                if rver is not None and row.response_version != rver:
                    continue
                if status_filter is not None and row.status != status_filter:
                    continue
                selected.append(row)
            selected.sort(key=lambda row: (_parse_dt(row.created_at, "created_at"), row.marking_id))
            total = len(selected)
            window = selected[page_offset:page_offset + page_limit]
            return {
                "items": [_wire_marking(row) for row in window],
                "total": total,
                "limit": page_limit,
                "offset": page_offset,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_positive_responses(
        self,
        response_id: Optional[str] = None,
        response_version: Optional[int] = None,
        notification_id: Optional[str] = None,
        ticket_id: Optional[str] = None,
        status: Optional[str] = None,
        export_state: Optional[str] = None,
        current_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List stored gas positive response versions with wire values, export state and effectivity.

        Args:
            response_id: Exact RSP-YYYY-NNNN-GAS filter.
            response_version: Exact response version filter.
            notification_id: Exact notification filter.
            ticket_id: Exact center ticket filter.
            status: MARKED, NO_CONFLICT, DELAYED, NOT_MARKED or CANCELLED filter.
            export_state: DRAFT, EXPORTED or UPDATE_PENDING filter.
            current_only: true returns only the highest response_version per response_id; defaults to false.
            limit: Page size from 1 to 200; defaults to 50.
            offset: Zero-based page offset; defaults to 0.

        Returns:
            items carries every wire field plus exported_at, pending_detail_export, export_state, detail_history,
            is_current_version and is_effective, ordered by response_id then version, with total, limit and offset.
        """
        try:
            rid = _opt_str(response_id, "response_id", code="invalid_filter")
            rver = None if response_version is None else _req_int(
                response_version, "response_version", minimum=1, code="invalid_filter"
            )
            nid = _opt_str(notification_id, "notification_id", code="invalid_filter")
            tid = _opt_str(ticket_id, "ticket_id", code="invalid_filter")
            status_filter = None
            if status is not None:
                status_filter = _req_choice(status, "status", RESPONSE_STATUSES, code="invalid_filter")
            state_filter = None
            if export_state is not None:
                state_filter = _req_choice(
                    export_state, "export_state", ("DRAFT", "EXPORTED", "UPDATE_PENDING"), code="invalid_filter"
                )
            only_current = _req_bool(current_only, "current_only")
            page_limit = _req_int(limit, "limit", minimum=1, maximum=200, code="invalid_filter")
            page_offset = _req_int(offset, "offset", minimum=0, code="invalid_filter")

            highest: Dict[str, int] = {}
            for row in self.config.positive_responses.values():
                previous = highest.get(row.response_id)
                if previous is None or row.response_version > previous:
                    highest[row.response_id] = row.response_version

            selected = []
            for row in self.config.positive_responses.values():
                is_current = highest.get(row.response_id) == row.response_version
                if rid is not None and row.response_id != rid:
                    continue
                if rver is not None and row.response_version != rver:
                    continue
                if nid is not None and row.notification_id != nid:
                    continue
                if tid is not None and row.ticket_id != tid:
                    continue
                if status_filter is not None and row.status != status_filter:
                    continue
                if state_filter is not None and _export_state(row) != state_filter:
                    continue
                if only_current and not is_current:
                    continue
                selected.append((row, is_current))
            selected.sort(key=lambda pair: (pair[0].response_id, pair[0].response_version))
            total = len(selected)
            window = selected[page_offset:page_offset + page_limit]
            items = [
                _response_view(row, is_current_version=is_current, is_effective=self._is_effective(row),
                               include_export_state=True)
                for row, is_current in window
            ]
            return {"items": items, "total": total, "limit": page_limit, "offset": page_offset}
        except _Refuse as exc:
            return exc.payload

    # -- scheduling ---------------------------------------------------------

    @tool
    def schedule_locate_crew(
        self,
        notification_id: str,
        notification_version: int,
        crew_code: str,
        planned_date: str,
    ) -> dict:
        """Assign a gas locator crew to the current received notification version.

        Args:
            notification_id: Current GAS notification identifier.
            notification_version: Exact notification version; must be the highest version held for that id.
            crew_code: Crew code from list_locate_crews.
            planned_date: America/Denver local locate date YYYY-MM-DD, not earlier than the current local date.

        Returns:
            assignment carries the new schedule with deadline_status ON_TIME or LATE against the received
            must_be_located_by, plus superseded_assignment_ids replaced by this schedule.
        """
        try:
            nid = _req_str(notification_id, "notification_id", non_empty=True)
            nver = _req_int(notification_version, "notification_version", minimum=1)
            crew = _req_str(crew_code, "crew_code", non_empty=True)
            planned_text = _req_str(planned_date, "planned_date")
            planned = _parse_date(planned_text, "planned_date")

            notification = self._find_notification(nid, nver)
            if self._current_notification_version(nid) != nver:
                raise _Refuse(
                    "notification_not_current",
                    f"Notification {nid} version {nver} is superseded; schedule the highest version instead.",
                    "notification_version",
                )
            if notification.status != "SENT":
                raise _Refuse(
                    "notification_cancelled",
                    "A cancelled notification cannot be scheduled for locating.",
                    "notification_id",
                )
            if crew not in self.config.locate_crews:
                raise _Refuse("unknown_crew", f"Crew {crew} is not a known gas locator crew.", "crew_code")
            if planned < self._local_today():
                raise _Refuse(
                    "planned_date_in_past",
                    "planned_date cannot be earlier than the current America/Denver local date.",
                    "planned_date",
                )

            deadline = _parse_date(notification.must_be_located_by, "must_be_located_by")
            deadline_status = "ON_TIME" if planned <= deadline else "LATE"

            candidate = self.config.model_copy(deep=True)
            superseded: List[str] = []
            for assignment_id, assignment in candidate.locate_assignments.items():
                if (
                    assignment.notification_id == nid
                    and assignment.notification_version == nver
                    and assignment.status == "SCHEDULED"
                ):
                    assignment.status = "SUPERSEDED"
                    superseded.append(assignment_id)
            superseded.sort()

            assignment_id = _sibling_id("ASN", nid, "NTF-", candidate.locate_assignments)
            assignment = LocateAssignment(
                assignment_id=assignment_id,
                notification_id=nid,
                notification_version=nver,
                crew_code=crew,
                planned_date=planned_text,
                status="SCHEDULED",
                created_at=self.config.current_time,
                deadline_status=deadline_status,
            )
            candidate.locate_assignments[assignment_id] = assignment
            self._commit(candidate)
            return {"assignment": _wire_assignment(assignment), "superseded_assignment_ids": superseded}
        except _Refuse as exc:
            return exc.payload

    @tool
    def cancel_locate_assignment(self, assignment_id: str) -> dict:
        """Cancel a scheduled gas locator crew assignment without touching the notification.

        Args:
            assignment_id: Assignment identifier from schedule_locate_crew or list_locate_assignments.

        Returns:
            assignment carries the cancelled assignment row; only a SCHEDULED assignment can be cancelled and a
            refused cancellation changes nothing.
        """
        try:
            aid = _req_str(assignment_id, "assignment_id", non_empty=True)
            assignment = self.config.locate_assignments.get(aid)
            if assignment is None:
                raise _Refuse("assignment_not_found", f"Assignment {aid} does not exist.", "assignment_id")
            if assignment.status != "SCHEDULED":
                raise _Refuse(
                    "assignment_not_cancellable",
                    f"Assignment {aid} is {assignment.status}; only a SCHEDULED assignment can be cancelled.",
                    "assignment_id",
                )
            candidate = self.config.model_copy(deep=True)
            candidate.locate_assignments[aid].status = "CANCELLED"
            self._commit(candidate)
            return {"assignment": _wire_assignment(candidate.locate_assignments[aid])}
        except _Refuse as exc:
            return exc.payload

    # -- positive responses -------------------------------------------------

    @tool
    def record_positive_response(
        self,
        notification_id: str,
        notification_version: int,
        status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"],
        completed_at: Optional[str] = None,
        expected_completion_date: Optional[str] = None,
        marked_by: Optional[str] = None,
        remarks: Optional[str] = None,
    ) -> dict:
        """Record an unexported gas positive response draft pinned to one notification and ticket version.

        Args:
            notification_id: Current GAS notification identifier.
            notification_version: Exact notification version; must be the highest version held for that id.
            status: MARKED, NO_CONFLICT, DELAYED, NOT_MARKED or CANCELLED.
            completed_at: ISO 8601 UTC completion time; required except for DELAYED and CANCELLED, and it must fall
                between the notification issued_at and the current time.
            expected_completion_date: America/Denver local date YYYY-MM-DD, required for DELAYED and not earlier than
                the current local date; null otherwise.
            marked_by: Crew or person string, required for MARKED; null for every other status.
            remarks: Wire remarks or null.

        Returns:
            The draft response with wire fields plus exported_at, pending_detail_export, detail_history,
            is_current_version and is_effective. Discard the draft before recording another for the same family.
        """
        try:
            nid = _req_str(notification_id, "notification_id", non_empty=True)
            nver = _req_int(notification_version, "notification_version", minimum=1)
            response_status = _req_choice(status, "status", RESPONSE_STATUSES)
            remarks_text = _opt_str(remarks, "remarks")

            notification = self._find_notification(nid, nver)
            if self._current_notification_version(nid) != nver:
                raise _Refuse(
                    "notification_not_current",
                    f"Notification {nid} version {nver} is superseded; respond to the highest version instead.",
                    "notification_version",
                )

            response_id = _response_id_for(nid)
            family = self._family(response_id)
            if any(row.notification_version == nver for row in family):
                raise _Refuse(
                    "response_exists_for_notification_version",
                    f"Response {response_id} already answers notification version {nver}; correct it instead.",
                    "notification_version",
                )
            stale_drafts = sorted(row.response_version for row in family if row.exported_at is None)
            if stale_drafts:
                raise _Refuse(
                    "response_draft_exists",
                    f"Response {response_id} version {stale_drafts[0]} is an unexported draft; discard it with "
                    "discard_response_draft before creating another response.",
                    "notification_id",
                )

            if response_status == "CANCELLED" and notification.status != "CANCELLED":
                raise _Refuse(
                    "cancelled_response_requires_cancelled_notification",
                    "A CANCELLED response is only allowed when the current notification status is CANCELLED.",
                    "status",
                )
            if notification.status == "CANCELLED" and response_status != "CANCELLED":
                raise _Refuse(
                    "notification_cancelled",
                    "This notification version is cancelled; the only acceptable response status is CANCELLED.",
                    "status",
                )

            issued_at = _parse_dt(notification.issued_at, "issued_at")
            now = self._now()
            completed_out, expected_out, marked_out = _apply_status_rules(
                response_status,
                completed_at,
                expected_completion_date,
                marked_by,
                issued_at=issued_at,
                latest_allowed=now,
                local_today=self._local_today(),
            )

            next_version = 1 if not family else max(row.response_version for row in family) + 1
            response = PositiveResponse(
                response_id=response_id,
                response_version=next_version,
                notification_id=notification.notification_id,
                notification_version=notification.notification_version,
                ticket_id=notification.ticket_id,
                ticket_version=notification.ticket_version,
                utility_code=UTILITY_CODE,
                status=response_status,
                completed_at=completed_out,
                expected_completion_date=expected_out,
                marked_by=marked_out,
                remarks=remarks_text,
                responded_at=self.config.current_time,
                exported_at=None,
                pending_detail_export=False,
                detail_history=[],
            )
            candidate = self.config.model_copy(deep=True)
            candidate.positive_responses[_response_key(response_id, next_version)] = response
            self._commit(candidate)
            return _response_view(response, is_current_version=True, is_effective=True)
        except _Refuse as exc:
            return exc.payload

    @tool
    def correct_positive_response(
        self,
        response_id: str,
        response_version: int,
        status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"],
        completed_at: Optional[str] = None,
        expected_completion_date: Optional[str] = None,
        marked_by: Optional[str] = None,
        remarks: Optional[str] = UNSET_REMARKS,
    ) -> dict:
        """Replace any settled decision, crew identity or remark with the next response version.

        Args:
            response_id: Response family RSP-YYYY-NNNN-GAS.
            response_version: Exact current response version being corrected; it may still be an unexported draft.
            status: MARKED, NO_CONFLICT, DELAYED, NOT_MARKED or CANCELLED; it may repeat the stored status when only
                marked_by, remarks, completed_at or expected_completion_date is being repaired.
            completed_at: ISO 8601 UTC completion time required by the new status; when omitted for MARKED,
                NO_CONFLICT or NOT_MARKED the predecessor's stored completion time is reused. Null for DELAYED and
                CANCELLED.
            expected_completion_date: America/Denver local date YYYY-MM-DD required for DELAYED; null otherwise.
            marked_by: Crew or person string required for MARKED and null for every other status; pass the corrected
                crew identity here to repair a wrongly recorded marker.
            remarks: Replacement wire remarks; omit to keep the predecessor's remarks unchanged, or pass an explicit
                null to clear remarks to null.

        Returns:
            The new unexported response version with wire fields plus exported_at, pending_detail_export,
            detail_history, is_current_version and is_effective; an exported predecessor stays as audit history,
            while an unexported draft predecessor is retired because no wire trace existed for it.
        """
        try:
            rid = _req_str(response_id, "response_id", non_empty=True)
            rver = _req_int(response_version, "response_version", minimum=1)
            response_status = _req_choice(status, "status", RESPONSE_STATUSES)
            remarks_supplied = remarks is not UNSET_REMARKS
            remarks_text = _opt_str(remarks, "remarks") if remarks_supplied else None

            response = self._find_response(rid, rver)
            if self._highest_response_version(rid) != rver:
                raise _Refuse(
                    "not_current_response_version",
                    f"Response {rid} version {rver} is not the highest version; correct version "
                    f"{self._highest_response_version(rid)} instead.",
                    "response_version",
                )
            notification = self._find_notification(response.notification_id, response.notification_version)
            if self._current_notification_version(response.notification_id) != response.notification_version:
                raise _Refuse(
                    "notification_not_current",
                    f"Notification {response.notification_id} version {response.notification_version} is superseded; "
                    "record a fresh response for the current notification version instead.",
                    "notification_id",
                )
            expected_text = _opt_str(expected_completion_date, "expected_completion_date")
            if expected_text is not None:
                _parse_date(expected_text, "expected_completion_date")
            supplied_marked_by = _opt_str(marked_by, "marked_by")
            completed_text = _opt_str(completed_at, "completed_at")
            completed_changed = completed_text is not None and (
                response.completed_at is None
                or _parse_dt(completed_text, "completed_at")
                != _parse_dt(response.completed_at, "completed_at")
            )
            unchanged = (
                response_status == response.status
                and expected_text == response.expected_completion_date
                and supplied_marked_by == response.marked_by
                and (not remarks_supplied or remarks_text == response.remarks)
                and not completed_changed
            )
            if unchanged:
                raise _Refuse(
                    "no_decision_change",
                    f"Response {rid} version {rver} already stores this status, expected_completion_date, "
                    "marked_by, completed_at and remarks; supply at least one different value.",
                    "status",
                )

            if response_status == "CANCELLED" and notification.status != "CANCELLED":
                raise _Refuse(
                    "cancelled_response_requires_cancelled_notification",
                    "A CANCELLED response is only allowed when the current notification status is CANCELLED.",
                    "status",
                )
            if notification.status == "CANCELLED" and response_status != "CANCELLED":
                raise _Refuse(
                    "notification_cancelled",
                    "This notification version is cancelled; the only acceptable response status is CANCELLED.",
                    "status",
                )

            settled_completed_at = completed_at
            if (
                settled_completed_at is None
                and response_status in ("MARKED", "NO_CONFLICT", "NOT_MARKED")
                and response.completed_at is not None
            ):
                settled_completed_at = response.completed_at

            completed_out, expected_out, marked_out = _apply_status_rules(
                response_status,
                settled_completed_at,
                expected_completion_date,
                marked_by,
                issued_at=_parse_dt(notification.issued_at, "issued_at"),
                latest_allowed=self._now(),
                local_today=self._local_today(),
            )

            new_version = rver + 1
            replacement = PositiveResponse(
                response_id=rid,
                response_version=new_version,
                notification_id=response.notification_id,
                notification_version=response.notification_version,
                ticket_id=response.ticket_id,
                ticket_version=response.ticket_version,
                utility_code=UTILITY_CODE,
                status=response_status,
                completed_at=completed_out,
                expected_completion_date=expected_out,
                marked_by=marked_out,
                remarks=remarks_text if remarks_supplied else response.remarks,
                responded_at=self.config.current_time,
                exported_at=None,
                pending_detail_export=False,
                detail_history=[],
            )

            candidate = self.config.model_copy(deep=True)
            predecessor_key = self._response_key(rid, rver)
            if response.exported_at is None and not response.pending_detail_export:
                # The predecessor never reached the wire, so it is retired instead of lingering as a dead draft.
                del candidate.positive_responses[predecessor_key]
                for marking_key in [
                    key
                    for key, row in candidate.gas_markings.items()
                    if row.response_id == rid and row.response_version == rver
                ]:
                    del candidate.gas_markings[marking_key]
            else:
                candidate.positive_responses[predecessor_key].pending_detail_export = False
            candidate.positive_responses[_response_key(rid, new_version)] = replacement
            self._commit(candidate)
            return _response_view(replacement, is_current_version=True, is_effective=True)
        except _Refuse as exc:
            return exc.payload

    @tool
    def amend_response_details(
        self,
        response_id: str,
        response_version: int,
        completed_at: Optional[str] = None,
        remarks: Optional[str] = None,
        clear_remarks: bool = False,
    ) -> dict:
        """Correct a response completion time or remark in place, preserving the original response version.

        Args:
            response_id: Response family RSP-YYYY-NNNN-GAS.
            response_version: Exact current response version being corrected.
            completed_at: Corrected ISO 8601 UTC completion time; only for MARKED, NO_CONFLICT and NOT_MARKED, at or
                after the notification issued_at, at or before responded_at, and for MARKED no earlier than the
                active marking. Omit to leave the current value.
            remarks: Corrected wire remarks text. Omit to leave the current value.
            clear_remarks: true returns remarks to null while keeping this response version; cannot be combined with
                a remarks text. Defaults to false.

        Returns:
            The same response version with the corrected values, appended detail_history and pending_detail_export
            true when it was already exported so the next export re-sends the same version.
        """
        try:
            rid = _req_str(response_id, "response_id", non_empty=True)
            rver = _req_int(response_version, "response_version", minimum=1)

            response = self._find_response(rid, rver)
            if self._highest_response_version(rid) != rver:
                raise _Refuse(
                    "not_current_response_version",
                    f"Response {rid} version {rver} is not the highest version; amend version "
                    f"{self._highest_response_version(rid)} instead.",
                    "response_version",
                )
            notification = self._find_notification(response.notification_id, response.notification_version)
            if self._current_notification_version(response.notification_id) != response.notification_version:
                raise _Refuse(
                    "notification_not_current",
                    f"Notification {response.notification_id} version {response.notification_version} is superseded; "
                    "this response is stale history and cannot be amended.",
                    "notification_id",
                )
            clear_flag = _req_bool(clear_remarks, "clear_remarks", code="invalid_field")
            if completed_at is None and remarks is None and not clear_flag:
                raise _Refuse(
                    "no_update_provided",
                    "Supply a corrected completed_at, a corrected remarks text, or clear_remarks true.",
                    "remarks",
                )
            if clear_flag and remarks is not None:
                raise _Refuse(
                    "conflicting_remarks",
                    "Supply either a corrected remarks text or clear_remarks true, not both.",
                    "remarks",
                )

            new_completed = response.completed_at
            new_remarks = response.remarks
            changed = False

            if completed_at is not None:
                if response.status in ("DELAYED", "CANCELLED"):
                    raise _Refuse(
                        "completed_at_not_allowed",
                        f"A {response.status} response must keep completed_at null.",
                        "completed_at",
                    )
                completed_text = _req_str(completed_at, "completed_at")
                completed_dt = _parse_dt(completed_text, "completed_at")
                if completed_dt < _parse_dt(notification.issued_at, "issued_at"):
                    raise _Refuse(
                        "invalid_completed_at",
                        "completed_at cannot be earlier than the notification issued_at.",
                        "completed_at",
                    )
                if completed_dt > _parse_dt(response.responded_at, "responded_at"):
                    raise _Refuse(
                        "invalid_completed_at",
                        "completed_at cannot be later than the response responded_at.",
                        "completed_at",
                    )
                if response.status == "MARKED":
                    marking = self._active_marking(rid, rver)
                    if marking is not None and completed_dt < _parse_dt(marking.marked_at, "marked_at"):
                        raise _Refuse(
                            "invalid_completed_at",
                            "For a MARKED response completed_at cannot be earlier than the active marking marked_at.",
                            "completed_at",
                        )
                if completed_text != response.completed_at:
                    changed = True
                new_completed = completed_text

            if clear_flag:
                if response.remarks is not None:
                    changed = True
                new_remarks = None
            elif remarks is not None:
                remarks_text = _req_str(remarks, "remarks")
                if remarks_text != response.remarks:
                    changed = True
                new_remarks = remarks_text

            if not changed:
                raise _Refuse(
                    "no_change",
                    "The supplied values already match the stored response; supply a different value.",
                    "remarks",
                )

            candidate = self.config.model_copy(deep=True)
            target = candidate.positive_responses[self._response_key(rid, rver)]
            target.detail_history.append(
                DetailAmendment(
                    amended_at=self.config.current_time,
                    previous_completed_at=response.completed_at,
                    previous_remarks=response.remarks,
                )
            )
            target.completed_at = new_completed
            target.remarks = new_remarks
            if target.exported_at is not None:
                target.pending_detail_export = True
            self._commit(candidate)
            updated = candidate.positive_responses[self._response_key(rid, rver)]
            return _response_view(
                updated,
                is_current_version=True,
                is_effective=self._is_effective(updated),
            )
        except _Refuse as exc:
            return exc.payload

    @tool
    def discard_response_draft(self, response_id: str, response_version: int) -> dict:
        """Delete an unexported response version and its markings without leaving a wire trace.

        Args:
            response_id: Response family RSP-YYYY-NNNN-GAS.
            response_version: Exact unexported response version to discard; a stale non-highest draft is also
                accepted so it cannot block a fresh response.

        Returns:
            discarded_response_id and discarded_response_version, plus remaining_current_response_version which is
            the highest version still stored for the family or null when the family is empty again.
        """
        try:
            rid = _req_str(response_id, "response_id", non_empty=True)
            rver = _req_int(response_version, "response_version", minimum=1)

            response = self._find_response(rid, rver)
            if response.exported_at is not None:
                raise _Refuse(
                    "response_already_exported",
                    f"Response {rid} version {rver} has already been exported and cannot be discarded.",
                    "response_version",
                )
            if response.pending_detail_export:
                raise _Refuse(
                    "response_update_pending",
                    f"Response {rid} version {rver} has a pending same-version correction and cannot be discarded.",
                    "response_version",
                )

            candidate = self.config.model_copy(deep=True)
            response_key = self._response_key(rid, rver)
            del candidate.positive_responses[response_key]
            marking_keys = [
                key
                for key, row in candidate.gas_markings.items()
                if row.response_id == rid and row.response_version == rver
            ]
            for key in marking_keys:
                del candidate.gas_markings[key]
            remaining = [
                row.response_version
                for row in candidate.positive_responses.values()
                if row.response_id == rid
            ]
            self._commit(candidate)
            return {
                "discarded_response_id": rid,
                "discarded_response_version": rver,
                "remaining_current_response_version": max(remaining) if remaining else None,
            }
        except _Refuse as exc:
            return exc.payload

    # -- markings -----------------------------------------------------------

    @tool
    def record_gas_marking(
        self,
        response_id: str,
        response_version: int,
        facility_segment_ids: List[str],
        linear_feet: float,
        mark_medium: Literal["PAINT", "FLAGS", "STAKES"],
        marked_at: str,
    ) -> dict:
        """Record or re-record the gas marking evidence backing a current MARKED response version.

        The version must be unexported or awaiting a same-version detail-correction export; re-recording voids the
        earlier active marking and keeps it readable.

        Args:
            response_id: Current MARKED response family RSP-YYYY-NNNN-GAS.
            response_version: Exact current MARKED response version.
            facility_segment_ids: Non-empty list of unique operator-owned GAS plant segment ids from
                list_gas_plant_segments.
            linear_feet: Linear feet marked, greater than zero.
            mark_medium: PAINT, FLAGS or STAKES.
            marked_at: ISO 8601 UTC actual marking time, at or after the notification issued_at and at or before both
                the response completed_at and the current time.

        Returns:
            marking carries the new ACTIVE marking row with marking_color YELLOW and tolerance_zone_inches 24, plus
            voided_marking_ids for any earlier active marking it replaced.
        """
        try:
            rid = _req_str(response_id, "response_id", non_empty=True)
            rver = _req_int(response_version, "response_version", minimum=1)
            if not isinstance(facility_segment_ids, list) or not facility_segment_ids:
                raise _Refuse(
                    "invalid_facility_segment",
                    "facility_segment_ids must be a non-empty list of gas plant segment ids.",
                    "facility_segment_ids",
                )
            segment_ids: List[str] = []
            for raw in facility_segment_ids:
                text = _req_str(raw, "facility_segment_ids", non_empty=True, code="invalid_facility_segment")
                if text in segment_ids:
                    raise _Refuse(
                        "invalid_facility_segment",
                        f"Segment {text} appears more than once; list each marked segment once.",
                        "facility_segment_ids",
                    )
                segment_ids.append(text)
            feet = _req_number(linear_feet, "linear_feet")
            if feet <= 0:
                raise _Refuse("invalid_linear_feet", "linear_feet must be greater than zero.", "linear_feet")
            medium = _req_choice(mark_medium, "mark_medium", MARK_MEDIA)
            marked_text = _req_str(marked_at, "marked_at")
            marked_dt = _parse_dt(marked_text, "marked_at")

            response = self._find_response(rid, rver)
            if self._highest_response_version(rid) != rver:
                raise _Refuse(
                    "marking_not_allowed",
                    f"Response {rid} version {rver} is not the current response version.",
                    "response_version",
                )
            if response.status != "MARKED":
                raise _Refuse(
                    "marking_not_allowed",
                    "Marking evidence can only be recorded for an unexported MARKED response.",
                    "response_version",
                )
            if self._current_notification_version(response.notification_id) != response.notification_version:
                raise _Refuse(
                    "notification_not_current",
                    f"Notification {response.notification_id} version {response.notification_version} is superseded.",
                    "notification_id",
                )
            if response.exported_at is not None and not response.pending_detail_export:
                raise _Refuse(
                    "marking_not_allowed",
                    "Marking evidence can only be recorded for an unexported MARKED response or one awaiting a "
                    "pending same-version correction export.",
                    "response_version",
                )

            for segment_id in segment_ids:
                segment = self.config.gas_plant_segments.get(segment_id)
                if segment is None:
                    raise _Refuse(
                        "invalid_facility_segment",
                        f"Segment {segment_id} is not a known gas plant segment.",
                        "facility_segment_ids",
                    )
                if not segment.operator_owned or segment.utility_code != "GAS":
                    raise _Refuse(
                        "invalid_facility_segment",
                        f"Segment {segment_id} is not Redstone Gas Company plant and cannot be marked by this desk.",
                        "facility_segment_ids",
                    )

            notification = self._find_notification(response.notification_id, response.notification_version)
            if marked_dt < _parse_dt(notification.issued_at, "issued_at"):
                raise _Refuse(
                    "invalid_marked_at",
                    "marked_at cannot be earlier than the notification issued_at.",
                    "marked_at",
                )
            if response.completed_at is None:
                raise _Refuse(
                    "marking_not_allowed",
                    "A MARKED response must carry a completed_at before marking evidence is recorded.",
                    "response_version",
                )
            if marked_dt > _parse_dt(response.completed_at, "completed_at"):
                raise _Refuse(
                    "invalid_marked_at",
                    "marked_at cannot be later than the response completed_at.",
                    "marked_at",
                )
            if marked_dt > self._now():
                raise _Refuse("invalid_marked_at", "marked_at cannot be later than the current time.", "marked_at")

            candidate = self.config.model_copy(deep=True)
            voided: List[str] = []
            for marking_id, marking in candidate.gas_markings.items():
                if (
                    marking.response_id == rid
                    and marking.response_version == rver
                    and marking.status == "ACTIVE"
                ):
                    marking.status = "VOIDED"
                    voided.append(marking_id)
            voided.sort()

            marking_id = _sibling_id("MRK", rid, "RSP-", candidate.gas_markings)
            marking = GasMarking(
                marking_id=marking_id,
                response_id=rid,
                response_version=rver,
                facility_segment_ids=segment_ids,
                linear_feet=feet,
                mark_medium=medium,
                marking_color="YELLOW",
                marked_at=marked_text,
                tolerance_zone_inches=24,
                status="ACTIVE",
                created_at=self.config.current_time,
            )
            candidate.gas_markings[marking_id] = marking
            self._commit(candidate)
            return {"marking": _wire_marking(marking), "voided_marking_ids": voided}
        except _Refuse as exc:
            return exc.payload

    # -- handoff: produce ---------------------------------------------------

    @tool
    def export_positive_response(self, response_id: str, response_version: int) -> dict:
        """Produce the current gas positive response wire for RedstoneOneCall.

        Args:
            response_id: Response family RSP-YYYY-NNNN-GAS.
            response_version: Exact current response version to export; it must be the highest version and must pin
                the current notification version.

        Returns:
            The 13 wire keys response_id through responded_at. A first export marks the version sent; a pending
            completed_at or remarks correction re-sends the same version; an already sent version is refused.
        """
        try:
            rid = _req_str(response_id, "response_id", non_empty=True)
            rver = _req_int(response_version, "response_version", minimum=1)

            response = self._find_response(rid, rver)
            if self._highest_response_version(rid) != rver:
                raise _Refuse(
                    "not_current_response_version",
                    f"Response {rid} version {rver} is not the highest version and cannot be exported.",
                    "response_version",
                )
            notification = self._find_notification(response.notification_id, response.notification_version)
            if self._current_notification_version(response.notification_id) != response.notification_version:
                raise _Refuse(
                    "notification_not_current",
                    f"Notification {response.notification_id} version {response.notification_version} is superseded; "
                    "record a fresh response for the current notification version.",
                    "notification_id",
                )
            if response.exported_at is not None and not response.pending_detail_export:
                raise _Refuse(
                    "already_exported",
                    f"Response {rid} version {rver} is already exported and has no pending correction.",
                    "response_version",
                )
            if response.status == "CANCELLED" and notification.status != "CANCELLED":
                raise _Refuse(
                    "cancelled_response_requires_cancelled_notification",
                    "A CANCELLED response is only allowed when the current notification status is CANCELLED.",
                    "status",
                )

            _apply_status_rules(
                response.status,
                response.completed_at,
                response.expected_completion_date,
                response.marked_by,
                issued_at=_parse_dt(notification.issued_at, "issued_at"),
                latest_allowed=_parse_dt(response.responded_at, "responded_at"),
                local_today=self._local_today(),
                enforce_expected_not_past=False,
            )

            if response.status == "MARKED":
                marking = self._active_marking(rid, rver)
                if marking is None:
                    raise _Refuse(
                        "marking_required",
                        "A MARKED response needs one ACTIVE gas marking for this exact response version before export.",
                        "response_version",
                    )
                if _parse_dt(marking.marked_at, "marked_at") > _parse_dt(response.completed_at, "completed_at"):
                    raise _Refuse(
                        "marking_required",
                        "The active gas marking marked_at is later than the response completed_at.",
                        "response_version",
                    )

            candidate = self.config.model_copy(deep=True)
            target = candidate.positive_responses[self._response_key(rid, rver)]
            if target.exported_at is None:
                target.exported_at = self.config.current_time
            target.pending_detail_export = False
            self._commit(candidate)
            return _wire_response(candidate.positive_responses[self._response_key(rid, rver)])
        except _Refuse as exc:
            return exc.payload


TOOL_CLASS = RedstoneGas
