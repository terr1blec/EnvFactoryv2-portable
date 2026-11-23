"""RedstoneWater — City of Redstone Water Utility locate desk (utility_code WATER).

Part of the RedstoneOneCall 811 ecosystem for the 2026 Redstone County, Utah
excavation season. This world holds the water utility's own copy of
center-routed WATER notifications, its locate crews and water plant records,
its local scheduling / plant-check / marking evidence, and the versioned
positive responses it exports back to RedstoneOneCall.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Time helpers (America/Denver, no tzdata dependency, UTC wire timestamps)
# ---------------------------------------------------------------------------

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_UTC = timezone.utc

_UNSET_TEXT = "__UNSET__"


class _Unset(str):
    """Argument default marking an omitted parameter, distinct from an explicit null."""


_UNSET = _Unset(_UNSET_TEXT)


def _is_unset(value: object) -> bool:
    return isinstance(value, _Unset) or value == _UNSET_TEXT


class _Refusal(Exception):
    """Internal refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _parse_date(value: str, field: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise _Refusal(
            "invalid_date",
            f"{field} must be a YYYY-MM-DD calendar date; received {value!r}.",
            field,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal("invalid_date", f"{field} is not a real calendar date: {value!r}.", field)


def _parse_dt(value: str, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 UTC timestamp string; received {value!r}.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 timestamp such as 2026-04-09T14:00:00Z; received {value!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "invalid_timestamp",
            f"{field} must carry a UTC offset such as 2026-04-09T14:00:00Z; received {value!r}.",
            field,
        )
    return parsed.astimezone(_UTC)


def _fmt_dt(value: datetime) -> str:
    value = value.astimezone(_UTC)
    if value.microsecond:
        return value.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def _nth_weekday(year: int, month: int, weekday: int, nth: int) -> date:
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (nth - 1))


def _dst_start_date(year: int) -> date:
    return _nth_weekday(year, 3, 6, 2)  # second Sunday of March


def _dst_end_date(year: int) -> date:
    return _nth_weekday(year, 11, 6, 1)  # first Sunday of November


def _denver_offset_hours(value: datetime) -> int:
    """Hours behind UTC (6 for MDT, 7 for MST) at a UTC instant."""
    value = value.astimezone(_UTC)
    start = datetime.combine(_dst_start_date(value.year), datetime.min.time(), tzinfo=_UTC) + timedelta(hours=9)
    end = datetime.combine(_dst_end_date(value.year), datetime.min.time(), tzinfo=_UTC) + timedelta(hours=8)
    return 6 if start <= value < end else 7


def _local_date(value: datetime) -> date:
    value = value.astimezone(_UTC)
    return (value - timedelta(hours=_denver_offset_hours(value))).date()


def _local_midnight_utc(day: date) -> datetime:
    hours = 6 if _dst_start_date(day.year) < day <= _dst_end_date(day.year) else 7
    return datetime.combine(day, datetime.min.time(), tzinfo=_UTC) + timedelta(hours=hours)


def _suffix(identifier: str) -> int:
    if not isinstance(identifier, str):
        return -1
    match = re.search(r"(\d+)(?!.*\d)", identifier)
    return int(match.group(1)) if match else -1


def _derive_response_id(ticket_id: str) -> str:
    text = ticket_id.strip()
    if text.upper().startswith("LOC-"):
        return f"RSP-{text[4:]}-WATER"
    return f"RSP-{text}-WATER"


def _require_choice(value: str, allowed: tuple, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            f"invalid_{field}",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field,
        )
    return value


def _require_positive_int(value: int, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise _Refusal(f"invalid_{field}", f"{field} must be a positive integer; received {value!r}.", field)
    return value


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal(f"invalid_{field}", f"{field} must be a non-empty string; received {value!r}.", field)
    return value


def _wire_payload(response: "PositiveResponse") -> dict:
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


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ReceivedWaterNotification(BaseModel):
    """Verbatim center-routed WATER notification version (immutable after receipt)."""

    notification_id: str = Field(description="Center business identifier NTF-YYYY-NNNN-UTIL, stored verbatim.")
    notification_version: int = Field(ge=1, description="Positive integer; highest received version is current.")
    ticket_id: str = Field(description="One-call ticket identifier LOC-YYYY-NNNN.")
    ticket_version: int = Field(ge=1, description="Ticket version cited by this notification and by any response.")
    request_type: Literal["NEW", "REVISION", "CANCELLATION"] = Field(
        description="NEW, REVISION or CANCELLATION as received from the center."
    )
    utility_code: Literal["WATER"] = Field(description="Always WATER for this desk.")
    site_address: str = Field(description="Free-text site address preserved verbatim.")
    county: str = Field(description="Literal Redstone County.")
    work_type: Literal[
        "WATER_LINE_REPAIR",
        "FIBER_CONDUIT_INSTALL",
        "GAS_SERVICE_REPLACEMENT",
        "ROAD_REPAIR",
        "OTHER",
    ] = Field(description="Excavation work type as received.")
    dig_start_date: str = Field(description="YYYY-MM-DD America/Denver date; first day of the work window.")
    dig_duration_days: int = Field(ge=1, description="Calendar days, at least 1.")
    dig_area_description: str = Field(description="Free-text excavation area; scope of any response assertion.")
    contact_name: str = Field(description="Caller contact name.")
    contact_phone: str = Field(description="Caller contact phone.")
    issued_at: str = Field(description="ISO 8601 UTC notification issue time, stored verbatim.")
    must_be_located_by: str = Field(description="YYYY-MM-DD locate due date received from the center; never recomputed.")
    priority: Literal["NORMAL", "EMERGENCY"] = Field(description="NORMAL or EMERGENCY.")
    remarks: Optional[str] = Field(default=None, description="Notification remark as received, or null.")
    status: Literal["SENT", "CANCELLED"] = Field(description="SENT or CANCELLED; CANCELLED is terminal.")


class LocateCrew(BaseModel):
    """Local locate crew reference row."""

    crew_id: str = Field(description="Local crew identifier.")
    crew_name: str = Field(description="Crew display name.")
    lead_name: str = Field(description="Crew lead name used in derived marked_by.")
    coverage_area: str = Field(description="Local coverage description.")
    shift: str = Field(description="Shift description.")
    active: bool = Field(description="Whether the crew may be scheduled or used for marking.")


class LocateAssignment(BaseModel):
    """Local crew schedule for one received notification version; never exported."""

    assignment_id: str = Field(description="Local assignment identifier.")
    notification_id: str = Field(description="Notification business identifier being scheduled.")
    notification_version: int = Field(ge=1, description="Exact notification version being scheduled.")
    crew_id: str = Field(description="Assigned active crew.")
    planned_locate_date: str = Field(description="YYYY-MM-DD America/Denver planned locate date.")
    scheduled_at: str = Field(description="ISO 8601 UTC time the assignment was recorded.")
    state: Literal["SCHEDULED", "SUPERSEDED"] = Field(description="SCHEDULED or SUPERSEDED.")


class WaterPlantRecord(BaseModel):
    """Water plant inventory row used to decide MARKED vs NO_CONFLICT."""

    plant_id: str = Field(description="Local plant record identifier.")
    facility_type: Literal[
        "DISTRIBUTION_MAIN",
        "TRANSMISSION_MAIN",
        "SERVICE_LATERAL",
        "HYDRANT",
        "VALVE",
        "METER_SET",
    ] = Field(description="Water facility type.")
    pipe_size_in: Optional[Union[int, float]] = Field(default=None, description="Pipe size in inches, or null.")
    material: Optional[str] = Field(default=None, description="Pipe or facility material, or null.")
    install_year: Optional[int] = Field(default=None, description="Install year, or null.")
    street_reference: str = Field(description="Street or address reference text.")
    from_to: Optional[str] = Field(default=None, description="From-to extent text, or null.")
    depth_cover_in: Optional[Union[int, float]] = Field(default=None, description="Depth of cover in inches, or null.")
    status: Literal["IN_SERVICE", "ABANDONED", "RETIRED"] = Field(description="IN_SERVICE, ABANDONED or RETIRED.")
    location_note: Optional[str] = Field(default=None, description="Free-text location note, or null.")


class PlantCheck(BaseModel):
    """Local plant-review evidence for one notification version."""

    check_id: str = Field(description="Local plant-check identifier.")
    notification_id: str = Field(description="Notification being checked.")
    notification_version: int = Field(ge=1, description="Exact notification version checked.")
    determination: Literal["FACILITIES_PRESENT", "NO_FACILITIES_IN_AREA"] = Field(
        description="FACILITIES_PRESENT or NO_FACILITIES_IN_AREA."
    )
    plant_record_ids: List[str] = Field(
        description="Cited plant_id values; empty for NO_FACILITIES_IN_AREA, non-empty for FACILITIES_PRESENT."
    )
    reviewer: str = Field(description="Person or desk that performed the review.")
    checked_at: str = Field(description="ISO 8601 UTC review completion time.")


class MarkingRecord(BaseModel):
    """Local field-marking evidence backing a MARKED response."""

    marking_record_id: str = Field(description="Local marking-record identifier.")
    notification_id: str = Field(description="Notification being marked.")
    notification_version: int = Field(ge=1, description="Exact notification version marked.")
    crew_id: str = Field(description="Active crew that performed the marking.")
    marked_at: str = Field(description="ISO 8601 UTC marking completion time.")
    mark_method: Literal["PAINT", "FLAG", "STAKE"] = Field(description="PAINT, FLAG or STAKE.")
    mark_color: Literal["BLUE"] = Field(default="BLUE", description="Always BLUE for potable water.")


class PositiveResponse(BaseModel):
    """Utility-owned versioned positive response exported to RedstoneOneCall."""

    response_id: str = Field(description="RSP-YYYY-NNNN-WATER; derived from the ticket_id.")
    response_version: int = Field(ge=1, description="Positive integer; highest version for a response_id is current.")
    notification_id: str = Field(description="Notification business identifier answered.")
    notification_version: int = Field(ge=1, description="Exact notification version answered.")
    ticket_id: str = Field(description="One-call ticket identifier.")
    ticket_version: int = Field(ge=1, description="Exact ticket version answered.")
    utility_code: Literal["WATER"] = Field(description="Always WATER.")
    status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"] = Field(
        description="Positive-response status."
    )
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 UTC completion time; null only for DELAYED and CANCELLED.")
    expected_completion_date: Optional[str] = Field(
        default=None, description="YYYY-MM-DD expected completion date; non-null only for DELAYED."
    )
    marked_by: Optional[str] = Field(default=None, description="Crew-derived marking identity for MARKED; null otherwise.")
    remarks: Optional[str] = Field(default=None, description="Response remark, or null.")
    responded_at: str = Field(description="ISO 8601 UTC export time.")
    amended_since_export: bool = Field(default=False, description="True after an in-place amendment until re-export.")
    amended_at: Optional[str] = Field(default=None, description="ISO 8601 UTC time of the last in-place amendment, or null.")


class ResponseDraft(BaseModel):
    """Unsent, editable positive response reserving one response_id and version."""

    response_id: str = Field(description="RSP-YYYY-NNNN-WATER; derived from the ticket_id.")
    response_version: int = Field(ge=1, description="Reserved positive version for the pending export.")
    notification_id: str = Field(description="Notification business identifier answered.")
    notification_version: int = Field(ge=1, description="Exact notification version answered.")
    ticket_id: str = Field(description="One-call ticket identifier.")
    ticket_version: int = Field(ge=1, description="Exact ticket version answered.")
    utility_code: Literal["WATER"] = Field(description="Always WATER.")
    status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"] = Field(
        description="Positive-response status."
    )
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 UTC completion time; null only for DELAYED and CANCELLED.")
    expected_completion_date: Optional[str] = Field(
        default=None, description="YYYY-MM-DD expected completion date; non-null only for DELAYED."
    )
    marked_by: Optional[str] = Field(default=None, description="Crew-derived marking identity for MARKED; null otherwise.")
    remarks: Optional[str] = Field(default=None, description="Response remark, or null.")
    updated_at: str = Field(description="ISO 8601 UTC time the draft was last saved.")


# ---------------------------------------------------------------------------
# Reference / opening fixtures
# ---------------------------------------------------------------------------


def _opening_notifications() -> Dict[str, ReceivedWaterNotification]:
    record = ReceivedWaterNotification(
        notification_id="NTF-2026-0042-WATER",
        notification_version=1,
        ticket_id="LOC-2026-0042",
        ticket_version=1,
        request_type="NEW",
        utility_code="WATER",
        site_address="1845 West Granite Avenue, Redstone, UT 84701",
        county="Redstone County",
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
    return {"NTF-2026-0042-WATER@v1": record}


def _reference_crews() -> Dict[str, LocateCrew]:
    rows = [
        LocateCrew(
            crew_id="CRW-W1",
            crew_name="Water Locate 1",
            lead_name="A. Cordova",
            coverage_area="Redstone central/north",
            shift="day",
            active=True,
        ),
        LocateCrew(
            crew_id="CRW-W2",
            crew_name="Water Locate 2",
            lead_name="M. Yazzie",
            coverage_area="Redstone south/industrial",
            shift="day",
            active=True,
        ),
        LocateCrew(
            crew_id="CRW-W3",
            crew_name="Contract Locate — Basin Utility Services",
            lead_name="J. Phipps",
            coverage_area="overflow",
            shift="day",
            active=True,
        ),
    ]
    return {row.crew_id: row for row in rows}


def _reference_plants() -> Dict[str, WaterPlantRecord]:
    rows = [
        WaterPlantRecord(
            plant_id="WPL-0142",
            facility_type="DISTRIBUTION_MAIN",
            pipe_size_in=8,
            material="cast iron",
            install_year=1962,
            street_reference="1845 West Granite Ave — north curb",
            from_to=None,
            depth_cover_in=42,
            status="IN_SERVICE",
            location_note=None,
        ),
        WaterPlantRecord(
            plant_id="WPL-0143",
            facility_type="SERVICE_LATERAL",
            pipe_size_in=1,
            material="copper",
            install_year=1962,
            street_reference="1845 West Granite Ave — north curb to meter",
            from_to=None,
            depth_cover_in=36,
            status="IN_SERVICE",
            location_note=None,
        ),
        WaterPlantRecord(
            plant_id="WPL-0144",
            facility_type="HYDRANT",
            pipe_size_in=None,
            material=None,
            install_year=None,
            street_reference="1843 West Granite Ave",
            from_to=None,
            depth_cover_in=None,
            status="IN_SERVICE",
            location_note="Hydrant on the north curb west of the service lateral.",
        ),
        WaterPlantRecord(
            plant_id="WPL-0145",
            facility_type="VALVE",
            pipe_size_in=8,
            material="cast iron",
            install_year=1962,
            street_reference="Granite Ave at West 1850 South",
            from_to=None,
            depth_cover_in=48,
            status="IN_SERVICE",
            location_note="8-inch gate valve feeding the 1845 West Granite Ave lateral.",
        ),
        WaterPlantRecord(
            plant_id="WPL-0146",
            facility_type="DISTRIBUTION_MAIN",
            pipe_size_in=6,
            material="cast iron",
            install_year=1928,
            street_reference="1845 West Granite Ave — alley alignment",
            from_to=None,
            depth_cover_in=None,
            status="ABANDONED",
            location_note="Abandoned 1928 main left in place in the alley alignment.",
        ),
        WaterPlantRecord(
            plant_id="WPL-0161",
            facility_type="DISTRIBUTION_MAIN",
            pipe_size_in=12,
            material="ductile iron",
            install_year=2011,
            street_reference="902 South Carbon St — east side",
            from_to=None,
            depth_cover_in=48,
            status="IN_SERVICE",
            location_note=None,
        ),
        WaterPlantRecord(
            plant_id="WPL-0162",
            facility_type="VALVE",
            pipe_size_in=12,
            material="ductile iron",
            install_year=2011,
            street_reference="Carbon St at 9th South",
            from_to=None,
            depth_cover_in=60,
            status="IN_SERVICE",
            location_note="12-inch gate valve south of the Carbon Street crossing.",
        ),
    ]
    return {row.plant_id: row for row in rows}


class RedstoneWaterModel(BaseModel):
    """Complete RedstoneWater state."""

    current_time: str = Field(
        default="2026-04-09T14:00:00+00:00",
        description="Authoritative ISO 8601 UTC instant; the runtime advances it.",
    )
    notifications: Dict[str, ReceivedWaterNotification] = Field(
        default_factory=_opening_notifications,
        description="Received WATER notification versions keyed by '<notification_id>@v<version>'.",
    )
    crews: Dict[str, LocateCrew] = Field(
        default_factory=_reference_crews, description="Locate crew reference rows keyed by crew_id."
    )
    plants: Dict[str, WaterPlantRecord] = Field(
        default_factory=_reference_plants, description="Water plant inventory rows keyed by plant_id."
    )
    assignments: Dict[str, LocateAssignment] = Field(
        default_factory=dict, description="Local locate assignments keyed by assignment_id."
    )
    plant_checks: Dict[str, PlantCheck] = Field(
        default_factory=dict, description="Local plant checks keyed by check_id."
    )
    marking_records: Dict[str, MarkingRecord] = Field(
        default_factory=dict, description="Local marking evidence keyed by marking_record_id."
    )
    responses: Dict[str, PositiveResponse] = Field(
        default_factory=dict,
        description="Exported positive response versions keyed by '<response_id>@v<version>'.",
    )
    drafts: Dict[str, ResponseDraft] = Field(
        default_factory=dict, description="Open unsent response drafts keyed by response_id."
    )


DATABASE_SCHEMA = [
    ReceivedWaterNotification,
    LocateCrew,
    LocateAssignment,
    WaterPlantRecord,
    PlantCheck,
    MarkingRecord,
    PositiveResponse,
    ResponseDraft,
    RedstoneWaterModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/notifications",
        "/crews",
        "/plants",
        "/assignments",
        "/plant_checks",
        "/marking_records",
        "/responses",
        "/drafts",
    ],
    "advance": [],
    "protected": [],
    "collections": {
        "/crews": {"key": "crew_id"},
        "/plants": {"key": "plant_id"},
        "/assignments": {"key": "assignment_id"},
        "/plant_checks": {"key": "check_id"},
        "/marking_records": {"key": "marking_record_id"},
        "/drafts": {"key": "response_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (pure; never mutates inputs)."""
    before_notifications = before.get("notifications") or {}
    after_notifications = after.get("notifications") or {}

    for key, row in after_notifications.items():
        if key in before_notifications:
            if row != before_notifications[key]:
                raise ValueError(
                    f"received notification {key} is immutable after receipt: stored "
                    f"{before_notifications[key]!r}, would become {row!r}"
                )
            continue
        nid = row.get("notification_id")
        version = row.get("notification_version")
        if row.get("utility_code") != "WATER":
            raise ValueError(
                f"notification {key} has utility_code {row.get('utility_code')!r}; this desk stores only 'WATER'"
            )
        siblings = [
            other.get("notification_version")
            for other_key, other in after_notifications.items()
            if other_key != key and other.get("notification_id") == nid
        ]
        expected = (max(siblings) + 1) if siblings else 1
        if version != expected:
            raise ValueError(
                f"notification {nid} version {version} refused: the next acceptable version is {expected}"
            )

    plants = after.get("plants") or {}
    crews = after.get("crews") or {}
    checks = after.get("plant_checks") or {}
    before_checks = before.get("plant_checks") or {}

    for key, row in checks.items():
        if before_checks.get(key) == row:
            continue
        cited = row.get("plant_record_ids") or []
        missing = [pid for pid in cited if pid not in plants]
        if missing:
            raise ValueError(
                f"plant check {key} cites unknown plant_id(s) {missing}; cite plant_id values present in /plants"
            )
        if row.get("determination") == "FACILITIES_PRESENT" and not cited:
            raise ValueError(
                f"plant check {key} is FACILITIES_PRESENT but cites no plant_id; cite at least one /plants row"
            )
        if row.get("determination") == "NO_FACILITIES_IN_AREA" and cited:
            raise ValueError(
                f"plant check {key} is NO_FACILITIES_IN_AREA but cites {cited}; an empty plant_record_ids list is required"
            )

    before_markings = before.get("marking_records") or {}
    for key, row in (after.get("marking_records") or {}).items():
        if before_markings.get(key) == row:
            continue
        crew = crews.get(row.get("crew_id"))
        if crew is None or not crew.get("active"):
            raise ValueError(
                f"marking record {key} cites crew_id {row.get('crew_id')!r}; an active crew from /crews is required"
            )
        if row.get("mark_color") != "BLUE":
            raise ValueError(
                f"marking record {key} has mark_color {row.get('mark_color')!r}; potable water is marked BLUE"
            )
        relevant = [
            check
            for check in checks.values()
            if check.get("notification_id") == row.get("notification_id")
            and check.get("notification_version") == row.get("notification_version")
        ]
        relevant.sort(key=lambda check: _suffix(check.get("check_id")))
        if not relevant or relevant[-1].get("determination") != "FACILITIES_PRESENT":
            raise ValueError(
                f"marking record {key} has no current FACILITIES_PRESENT plant check for "
                f"{row.get('notification_id')} version {row.get('notification_version')}"
            )

    before_responses = before.get("responses") or {}
    after_responses = after.get("responses") or {}

    for key, row in after_responses.items():
        if key in before_responses:
            old = before_responses[key]
            allowed = {"completed_at", "remarks", "amended_since_export", "amended_at"}
            changed = {name for name in set(row) | set(old) if row.get(name) != old.get(name)}
            illegal = changed - allowed
            if illegal:
                raise ValueError(
                    f"response {key} is already exported; only completed_at/remarks may be amended in place, "
                    f"not {sorted(illegal)}"
                )
            continue
        nid = row.get("notification_id")
        version = row.get("notification_version")
        notif = next(
            (
                other
                for other in after_notifications.values()
                if other.get("notification_id") == nid and other.get("notification_version") == version
            ),
            None,
        )
        if notif is None:
            raise ValueError(
                f"response {key} cites {nid} version {version}, which is not a received notification"
            )
        if row.get("ticket_id") != notif.get("ticket_id") or row.get("ticket_version") != notif.get("ticket_version"):
            raise ValueError(
                f"response {key} cites ticket {row.get('ticket_id')} v{row.get('ticket_version')} but {nid} "
                f"version {version} carries ticket {notif.get('ticket_id')} v{notif.get('ticket_version')}"
            )
        clash = [
            other_key
            for other_key, other in after_responses.items()
            if other_key != key
            and other.get("response_id") == row.get("response_id")
            and other.get("response_version") == row.get("response_version")
        ]
        if clash:
            raise ValueError(
                f"response {row.get('response_id')} version {row.get('response_version')} already exists; "
                f"a new version must be one higher"
            )
        status = row.get("status")
        if status in ("DELAYED", "CANCELLED") and row.get("completed_at") is not None:
            raise ValueError(f"response {key} is {status} and must carry completed_at null")
        if status not in ("DELAYED", "CANCELLED") and row.get("completed_at") is None:
            raise ValueError(f"response {key} is {status} and must carry a non-null completed_at")
        if status == "MARKED" and not row.get("marked_by"):
            raise ValueError(f"response {key} is MARKED and must carry the crew-derived marked_by")
        if status != "MARKED" and row.get("marked_by") is not None:
            raise ValueError(f"response {key} is {status} and must carry marked_by null")

    for key, row in (after.get("drafts") or {}).items():
        clash = [
            other_key
            for other_key, other in after_responses.items()
            if other.get("response_id") == row.get("response_id")
            and other.get("response_version") == row.get("response_version")
        ]
        if clash:
            raise ValueError(
                f"draft {key} reserves {row.get('response_id')} version {row.get('response_version')}, "
                f"which is already an exported response"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class RedstoneWater:
    """City of Redstone Water Utility locate desk (utility_code WATER)."""

    def __init__(self, config: dict) -> None:
        self.config = RedstoneWaterModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _local_date(self._now())

    def _notifications_for(self, notification_id: str) -> List[ReceivedWaterNotification]:
        rows = [n for n in self.config.notifications.values() if n.notification_id == notification_id]
        return sorted(rows, key=lambda n: n.notification_version)

    def _notification(self, notification_id: str, version: int) -> Optional[ReceivedWaterNotification]:
        for row in self._notifications_for(notification_id):
            if row.notification_version == version:
                return row
        return None

    def _current_version(self, notification_id: str) -> int:
        return max((n.notification_version for n in self._notifications_for(notification_id)), default=0)

    def _require_notification(self, notification_id: str, version: int) -> ReceivedWaterNotification:
        if not isinstance(notification_id, str) or not notification_id.strip():
            raise _Refusal(
                "invalid_notification_id",
                "notification_id must be a non-empty NTF-YYYY-NNNN-WATER string.",
                "notification_id",
            )
        _require_positive_int(version, "notification_version")
        row = self._notification(notification_id, version)
        if row is None:
            raise _Refusal(
                "unknown_notification",
                f"No stored notification {notification_id} version {version}; "
                f"import it with import_locate_notification first.",
                "notification_version",
            )
        return row

    def _require_current_notification(self, notification_id: str, version: int) -> ReceivedWaterNotification:
        row = self._require_notification(notification_id, version)
        current = self._current_version(row.notification_id)
        if row.notification_version != current:
            raise _Refusal(
                "stale_notification_version",
                f"Notification {row.notification_id} version {row.notification_version} is superseded by "
                f"version {current}; act on the current version.",
                "notification_version",
            )
        return row

    def _require_current_sent(self, notification_id: str, version: int) -> ReceivedWaterNotification:
        row = self._require_current_notification(notification_id, version)
        if row.status != "SENT":
            raise _Refusal(
                "notification_cancelled",
                f"Notification {row.notification_id} version {row.notification_version} has status {row.status}; "
                f"only a CANCELLED response may be authored for it.",
                "notification_id",
            )
        return row

    def _checks_for(self, notification_id: str, version: int) -> List[PlantCheck]:
        rows = [
            check
            for check in self.config.plant_checks.values()
            if check.notification_id == notification_id and check.notification_version == version
        ]
        return sorted(rows, key=lambda check: (_suffix(check.check_id), check.checked_at))

    def _current_check(self, notification_id: str, version: int) -> Optional[PlantCheck]:
        rows = self._checks_for(notification_id, version)
        return rows[-1] if rows else None

    def _markings_for(self, notification_id: str, version: int) -> List[MarkingRecord]:
        rows = [
            row
            for row in self.config.marking_records.values()
            if row.notification_id == notification_id and row.notification_version == version
        ]
        return sorted(rows, key=lambda row: (_suffix(row.marking_record_id), row.marked_at))

    def _current_marking(self, notification_id: str, version: int) -> Optional[MarkingRecord]:
        rows = self._markings_for(notification_id, version)
        return rows[-1] if rows else None

    def _current_assignment(self, notification_id: str, version: int) -> Optional[LocateAssignment]:
        rows = [
            row
            for row in self.config.assignments.values()
            if row.notification_id == notification_id
            and row.notification_version == version
            and row.state == "SCHEDULED"
        ]
        rows.sort(key=lambda row: _suffix(row.assignment_id))
        return rows[-1] if rows else None

    def _derived_marked_by(self, crew_id: str) -> Optional[str]:
        crew = self.config.crews.get(crew_id)
        if crew is None or not crew.active:
            return None
        return f"{crew.crew_name} / {crew.lead_name}"

    def _responses_for(self, response_id: str) -> List[PositiveResponse]:
        rows = [r for r in self.config.responses.values() if r.response_id == response_id]
        return sorted(rows, key=lambda r: r.response_version)

    def _max_response_version(self, response_id: str) -> int:
        return max((r.response_version for r in self._responses_for(response_id)), default=0)

    def _find_response(self, response_id: str, version: int) -> Optional[PositiveResponse]:
        for row in self._responses_for(response_id):
            if row.response_version == version:
                return row
        return None

    def _store_response(self, response: PositiveResponse) -> None:
        updated: Dict[str, PositiveResponse] = {}
        stored = False
        for key, row in self.config.responses.items():
            if row.response_id == response.response_id and row.response_version == response.response_version:
                updated[key] = response
                stored = True
            else:
                updated[key] = row
        if not stored:
            key = f"{response.response_id}@v{response.response_version}"
            while key in updated:
                key = f"{key}-b"
            updated[key] = response
        self.config.responses = updated

    def _next_id(self, collection: Dict[str, BaseModel], prefix: str, id_field: str) -> str:
        taken = set()
        for key, row in collection.items():
            taken.add(key)
            value = getattr(row, id_field, None)
            if isinstance(value, str):
                taken.add(value)
        number = 1
        while f"{prefix}-{number:04d}" in taken:
            number += 1
        return f"{prefix}-{number:04d}"

    def _notification_overdue(self, notification: ReceivedWaterNotification) -> bool:
        if notification.status != "SENT":
            return False
        try:
            due = _parse_date(notification.must_be_located_by, "must_be_located_by")
        except _Refusal:
            return False
        return self._now() >= _local_midnight_utc(due + timedelta(days=1))

    def _notification_row(self, notification: ReceivedWaterNotification) -> dict:
        row = notification.model_dump()
        row["is_current"] = notification.notification_version == self._current_version(notification.notification_id)
        row["is_overdue"] = self._notification_overdue(notification)
        return row

    def _response_flags(self, response: PositiveResponse) -> dict:
        notification = self._notification(response.notification_id, response.notification_version)
        is_current = response.response_version == self._max_response_version(response.response_id)
        evidence_stale = False
        stale = notification is None
        if notification is not None:
            current_version = self._current_version(response.notification_id)
            if response.notification_version < current_version:
                stale = True
            if is_current:
                check = self._current_check(response.notification_id, response.notification_version)
                if response.status == "MARKED":
                    marking = self._current_marking(response.notification_id, response.notification_version)
                    derived = self._derived_marked_by(marking.crew_id) if marking is not None else None
                    if check is None or check.determination != "FACILITIES_PRESENT" or derived != response.marked_by:
                        evidence_stale = True
                elif response.status == "NO_CONFLICT":
                    if check is None or check.determination != "NO_FACILITIES_IN_AREA":
                        evidence_stale = True
        if evidence_stale:
            stale = True
        late = False
        if notification is not None and response.status != "CANCELLED":
            effective = response.completed_at or response.responded_at
            try:
                due = _parse_date(notification.must_be_located_by, "must_be_located_by")
                late = _parse_dt(effective, "completed_at") >= _local_midnight_utc(due + timedelta(days=1))
            except _Refusal:
                late = False
        return {
            "is_current": is_current,
            "is_stale": stale,
            "evidence_stale": evidence_stale,
            "is_late": late,
            "amended_since_export": response.amended_since_export,
            "amended_at": response.amended_at,
        }

    def _response_row(self, response: PositiveResponse) -> dict:
        row = response.model_dump()
        row.update(self._response_flags(response))
        return row

    def _response_values(
        self,
        notification: ReceivedWaterNotification,
        status: str,
        completed_at: Optional[str],
        expected_completion_date: Optional[str],
        remarks: Optional[str],
    ) -> dict:
        """Validate one would-be response against the notification and local evidence."""
        if completed_at is not None and not isinstance(completed_at, str):
            raise _Refusal(
                "invalid_completed_at", "completed_at must be an ISO 8601 UTC timestamp string or null.", "completed_at"
            )
        if expected_completion_date is not None and not isinstance(expected_completion_date, str):
            raise _Refusal(
                "invalid_expected_completion_date",
                "expected_completion_date must be a YYYY-MM-DD string or null.",
                "expected_completion_date",
            )
        if remarks is not None and not isinstance(remarks, str):
            raise _Refusal("invalid_remarks", "remarks must be a string or null.", "remarks")

        now = self._now()
        issued = _parse_dt(notification.issued_at, "issued_at")

        if status == "CANCELLED":
            if notification.status != "CANCELLED":
                raise _Refusal(
                    "notification_not_cancelled",
                    f"Notification {notification.notification_id} version {notification.notification_version} has "
                    f"status {notification.status}; a CANCELLED response requires a CANCELLED notification.",
                    "status",
                )
        elif notification.status != "SENT":
            raise _Refusal(
                "notification_cancelled",
                f"Notification {notification.notification_id} version {notification.notification_version} is "
                f"CANCELLED; only a CANCELLED response may be authored for it.",
                "status",
            )

        if status in ("DELAYED", "CANCELLED"):
            if completed_at is not None:
                raise _Refusal(
                    "invalid_completed_at",
                    f"A {status} response requires completed_at to be null.",
                    "completed_at",
                )
        elif completed_at is None:
            raise _Refusal(
                "missing_completed_at",
                f"A {status} response requires a non-null completed_at.",
                "completed_at",
            )

        normalized_completed: Optional[str] = None
        if completed_at is not None:
            completed_dt = _parse_dt(completed_at, "completed_at")
            if completed_dt < issued:
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {completed_at} precedes the notification issued_at {notification.issued_at}.",
                    "completed_at",
                )
            if completed_dt > now:
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {completed_at} is after current_time {self.config.current_time}.",
                    "completed_at",
                )
            normalized_completed = _fmt_dt(completed_dt)

        if status == "DELAYED":
            if expected_completion_date is None:
                raise _Refusal(
                    "missing_expected_completion_date",
                    "A DELAYED response requires expected_completion_date.",
                    "expected_completion_date",
                )
            expected_date = _parse_date(expected_completion_date, "expected_completion_date")
            if expected_date < self._today():
                raise _Refusal(
                    "invalid_expected_completion_date",
                    f"expected_completion_date {expected_completion_date} precedes the current America/Denver date "
                    f"{self._today().isoformat()}.",
                    "expected_completion_date",
                )
        elif expected_completion_date is not None:
            raise _Refusal(
                "invalid_expected_completion_date",
                f"expected_completion_date must be null for a {status} response.",
                "expected_completion_date",
            )

        marked_by: Optional[str] = None
        if status == "MARKED":
            check = self._current_check(notification.notification_id, notification.notification_version)
            if check is None or check.determination != "FACILITIES_PRESENT":
                raise _Refusal(
                    "missing_plant_check",
                    f"MARKED requires a current FACILITIES_PRESENT plant check for "
                    f"{notification.notification_id} version {notification.notification_version}; "
                    f"record it with record_plant_check.",
                    "status",
                )
            marking = self._current_marking(notification.notification_id, notification.notification_version)
            if marking is None:
                raise _Refusal(
                    "missing_marking_record",
                    f"MARKED requires a current marking record for {notification.notification_id} "
                    f"version {notification.notification_version}; record it with record_marking_record.",
                    "status",
                )
            marked_by = self._derived_marked_by(marking.crew_id)
            if marked_by is None:
                raise _Refusal(
                    "missing_crew",
                    f"The current marking record cites crew_id {marking.crew_id}, which is not an active crew.",
                    "status",
                )
            completed_dt = _parse_dt(completed_at, "completed_at")
            if completed_dt < _parse_dt(check.checked_at, "checked_at"):
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {completed_at} precedes the current plant check time {check.checked_at}.",
                    "completed_at",
                )
            if completed_dt < _parse_dt(marking.marked_at, "marked_at"):
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {completed_at} precedes the marking time {marking.marked_at}.",
                    "completed_at",
                )
        elif status == "NO_CONFLICT":
            check = self._current_check(notification.notification_id, notification.notification_version)
            if check is None or check.determination != "NO_FACILITIES_IN_AREA":
                raise _Refusal(
                    "missing_plant_check",
                    f"NO_CONFLICT requires a current NO_FACILITIES_IN_AREA plant check for "
                    f"{notification.notification_id} version {notification.notification_version}; "
                    f"record it with record_plant_check.",
                    "status",
                )
            if _parse_dt(completed_at, "completed_at") < _parse_dt(check.checked_at, "checked_at"):
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {completed_at} precedes the plant check time {check.checked_at}.",
                    "completed_at",
                )
        elif status == "NOT_MARKED":
            if remarks is None or not remarks.strip():
                raise _Refusal(
                    "missing_remarks", "NOT_MARKED requires a non-empty remarks reason.", "remarks"
                )

        return {
            "completed_at": normalized_completed,
            "expected_completion_date": expected_completion_date,
            "marked_by": marked_by,
            "remarks": remarks,
        }

    # -- handoff: receive ---------------------------------------------------

    @tool
    def import_locate_notification(
        self,
        notification_id: str,
        notification_version: int,
        ticket_id: str,
        ticket_version: int,
        request_type: Literal["NEW", "REVISION", "CANCELLATION"],
        utility_code: Literal["WATER"],
        site_address: str,
        county: str,
        work_type: Literal[
            "WATER_LINE_REPAIR",
            "FIBER_CONDUIT_INSTALL",
            "GAS_SERVICE_REPLACEMENT",
            "ROAD_REPAIR",
            "OTHER",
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
        """Receive one RedstoneOneCall WATER notification version and store it verbatim.

        The stored values are the sole authority for scheduling, plant checks, marking and
        responses for that version; must_be_located_by is kept exactly as received. Only
        utility_code WATER and county Redstone County are accepted, and for one
        notification_id only version 1 (first receipt) or exactly the next version is taken.

        Args:
            notification_id: Center identifier NTF-YYYY-NNNN-UTIL, stored verbatim.
            notification_version: Positive version; 1 for a new notification_id, otherwise exactly max+1.
            ticket_id: One-call ticket identifier LOC-YYYY-NNNN.
            ticket_version: Positive ticket version cited by this notification.
            request_type: NEW, REVISION or CANCELLATION.
            utility_code: Must be WATER.
            site_address: Free-text site address, preserved verbatim.
            county: Must be Redstone County.
            work_type: WATER_LINE_REPAIR, FIBER_CONDUIT_INSTALL, GAS_SERVICE_REPLACEMENT, ROAD_REPAIR or OTHER.
            dig_start_date: YYYY-MM-DD America/Denver dig start date.
            dig_duration_days: Calendar-day duration, at least 1.
            dig_area_description: Free-text excavation area, preserved verbatim.
            contact_name: Caller contact name.
            contact_phone: Caller contact phone.
            issued_at: ISO 8601 UTC issue timestamp.
            must_be_located_by: YYYY-MM-DD center-assigned due date, stored exactly as received.
            priority: NORMAL or EMERGENCY.
            remarks: Notification remark, or null.
            status: SENT or CANCELLED.

        Returns:
            The stored notification with every wire field plus is_current. A duplicate,
            lower or gapped version is refused with an error envelope and no write.
        """
        try:
            _require_text(notification_id, "notification_id")
            _require_positive_int(notification_version, "notification_version")
            _require_text(ticket_id, "ticket_id")
            _require_positive_int(ticket_version, "ticket_version")
            _require_choice(request_type, ("NEW", "REVISION", "CANCELLATION"), "request_type")
            if utility_code != "WATER":
                raise _Refusal(
                    "wrong_utility_code",
                    f"utility_code must be WATER; received {utility_code!r}. This desk accepts only its own WATER notifications.",
                    "utility_code",
                )
            _require_text(site_address, "site_address")
            if county != "Redstone County":
                raise _Refusal(
                    "wrong_county", f"county must be Redstone County; received {county!r}.", "county"
                )
            _require_choice(
                work_type,
                (
                    "WATER_LINE_REPAIR",
                    "FIBER_CONDUIT_INSTALL",
                    "GAS_SERVICE_REPLACEMENT",
                    "ROAD_REPAIR",
                    "OTHER",
                ),
                "work_type",
            )
            _parse_date(dig_start_date, "dig_start_date")
            _require_positive_int(dig_duration_days, "dig_duration_days")
            _require_text(dig_area_description, "dig_area_description")
            _require_text(contact_name, "contact_name")
            _require_text(contact_phone, "contact_phone")
            _parse_dt(issued_at, "issued_at")
            _parse_date(must_be_located_by, "must_be_located_by")
            _require_choice(priority, ("NORMAL", "EMERGENCY"), "priority")
            if remarks is not None and not isinstance(remarks, str):
                raise _Refusal("invalid_remarks", "remarks must be a string or null.", "remarks")
            _require_choice(status, ("SENT", "CANCELLED"), "status")

            existing = self._notifications_for(notification_id)
            if existing:
                highest = max(n.notification_version for n in existing)
                if notification_version == highest:
                    raise _Refusal(
                        "duplicate_notification",
                        f"Notification version already received: {notification_id} version {notification_version}.",
                        "notification_version",
                    )
                expected = highest + 1
                if notification_version != expected:
                    raise _Refusal(
                        "invalid_notification_version",
                        f"Notification {notification_id} currently ends at version {highest}; "
                        f"only version {expected} may be imported next, not {notification_version}.",
                        "notification_version",
                    )
            elif notification_version != 1:
                raise _Refusal(
                    "invalid_notification_version",
                    f"Notification {notification_id} has not been received before; only version 1 may be imported.",
                    "notification_version",
                )

            record = ReceivedWaterNotification(
                notification_id=notification_id,
                notification_version=notification_version,
                ticket_id=ticket_id,
                ticket_version=ticket_version,
                request_type=request_type,
                utility_code="WATER",
                site_address=site_address,
                county=county,
                work_type=work_type,
                dig_start_date=dig_start_date,
                dig_duration_days=dig_duration_days,
                dig_area_description=dig_area_description,
                contact_name=contact_name,
                contact_phone=contact_phone,
                issued_at=issued_at,
                must_be_located_by=must_be_located_by,
                priority=priority,
                remarks=remarks,
                status=status,
            )
            key = f"{notification_id}@v{notification_version}"
            if key in self.config.notifications:
                raise _Refusal(
                    "duplicate_notification",
                    f"Notification version already received: {notification_id} version {notification_version}.",
                    "notification_version",
                )
            updated = dict(self.config.notifications)
            updated[key] = record
            self.config.notifications = updated
            return self._notification_row(record)
        except _Refusal as exc:
            return exc.payload()

    # -- reads --------------------------------------------------------------

    @tool
    def list_locate_notifications(
        self, notification_id: Optional[str] = None, current_only: bool = False
    ) -> dict:
        """List received WATER notification versions with every stored wire value.

        Rows are ordered by notification_id then notification_version and carry is_current
        (highest version for that notification_id) and is_overdue (SENT notifications only,
        true once current_time is past 23:59:59.999 America/Denver on the received
        must_be_located_by date, which is never recomputed).

        Args:
            notification_id: Optional NTF-YYYY-NNNN-WATER filter; an unknown value returns an empty list.
            current_only: If true, return only the highest notification_version per notification_id.

        Returns:
            {"notifications": [...]} with all wire fields plus is_current and is_overdue per row.
        """
        try:
            if notification_id is not None and not isinstance(notification_id, str):
                raise _Refusal(
                    "invalid_notification_id", "notification_id must be a string when supplied.", "notification_id"
                )
            if not isinstance(current_only, bool):
                raise _Refusal(
                    "invalid_current_only", "current_only must be a boolean.", "current_only"
                )
            rows = sorted(
                self.config.notifications.values(),
                key=lambda n: (n.notification_id, n.notification_version),
            )
            output = []
            for row in rows:
                if notification_id is not None and row.notification_id != notification_id:
                    continue
                if current_only and row.notification_version != self._current_version(row.notification_id):
                    continue
                output.append(self._notification_row(row))
            return {"notifications": output}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_water_plants(
        self,
        street_query: Optional[str] = None,
        facility_type: Optional[
            Literal["DISTRIBUTION_MAIN", "TRANSMISSION_MAIN", "SERVICE_LATERAL", "HYDRANT", "VALVE", "METER_SET"]
        ] = None,
        status: Optional[Literal["IN_SERVICE", "ABANDONED", "RETIRED"]] = None,
    ) -> dict:
        """Search the local water plant inventory for facilities near the free-text dig area.

        Matching is a case-insensitive substring test of street_query over street_reference,
        from_to and location_note; there is no geocoding or address normalization. ABANDONED
        and RETIRED rows are returned as well as IN_SERVICE ones because abandoned water
        facilities in the area change the response remark, not its status.

        Args:
            street_query: Optional free-text filter; omit to match every row.
            facility_type: Optional DISTRIBUTION_MAIN, TRANSMISSION_MAIN, SERVICE_LATERAL, HYDRANT, VALVE or METER_SET filter.
            status: Optional IN_SERVICE, ABANDONED or RETIRED filter.

        Returns:
            {"plants": [...]} ordered by plant_id; cite these plant_id values in record_plant_check.
        """
        try:
            if street_query is not None and not isinstance(street_query, str):
                raise _Refusal(
                    "invalid_street_query", "street_query must be a string when supplied.", "street_query"
                )
            if facility_type is not None:
                _require_choice(
                    facility_type,
                    ("DISTRIBUTION_MAIN", "TRANSMISSION_MAIN", "SERVICE_LATERAL", "HYDRANT", "VALVE", "METER_SET"),
                    "facility_type",
                )
            if status is not None:
                _require_choice(status, ("IN_SERVICE", "ABANDONED", "RETIRED"), "status")
            needle = street_query.strip().lower() if isinstance(street_query, str) else None
            output = []
            for plant in sorted(self.config.plants.values(), key=lambda p: p.plant_id):
                if facility_type is not None and plant.facility_type != facility_type:
                    continue
                if status is not None and plant.status != status:
                    continue
                if needle:
                    haystack = " | ".join(
                        part for part in (plant.street_reference, plant.from_to, plant.location_note) if part
                    ).lower()
                    if needle not in haystack:
                        continue
                output.append(plant.model_dump())
            return {"plants": output}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_locate_crews(self, active_only: bool = True) -> dict:
        """List locate crews available for dispatch and for the derived marked_by identity.

        marked_by exported on a MARKED response is derived as crew_name + ' / ' + lead_name
        from the crew cited on the current marking record, so only active crews may be
        scheduled or used for marking.

        Args:
            active_only: If true (default), return only active crews.

        Returns:
            {"crews": [...]} ordered by crew_id with crew_id, crew_name, lead_name, coverage_area, shift and active.
        """
        try:
            if not isinstance(active_only, bool):
                raise _Refusal("invalid_active_only", "active_only must be a boolean.", "active_only")
            rows = sorted(self.config.crews.values(), key=lambda c: c.crew_id)
            crew_rows = [crew.model_dump() for crew in rows if crew.active or not active_only]
            return {"crews": crew_rows}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_positive_responses(
        self, response_id: Optional[str] = None, notification_id: Optional[str] = None
    ) -> dict:
        """List exported positive-response versions with every wire value and audit flags.

        is_current marks the highest response_version for a response_id. evidence_stale marks
        a current MARKED response whose current plant check is not FACILITIES_PRESENT or whose
        crew-derived marked_by no longer matches, and a current NO_CONFLICT response whose
        current plant check is not NO_FACILITIES_IN_AREA. is_stale marks a notification_version
        below the current received one or stale evidence. is_late compares completed_at (or
        responded_at when completed_at is null) with 23:59:59.999 America/Denver on the
        notification's must_be_located_by; CANCELLED is never late.

        Args:
            response_id: Optional RSP-YYYY-NNNN-WATER filter.
            notification_id: Optional NTF-YYYY-NNNN-WATER filter.

        Returns:
            {"responses": [...]} ordered by response_id then response_version, each with its wire
            fields plus is_current, is_stale, evidence_stale, is_late, amended_since_export and amended_at.
        """
        try:
            if response_id is not None and not isinstance(response_id, str):
                raise _Refusal("invalid_response_id", "response_id must be a string when supplied.", "response_id")
            if notification_id is not None and not isinstance(notification_id, str):
                raise _Refusal(
                    "invalid_notification_id", "notification_id must be a string when supplied.", "notification_id"
                )
            rows = sorted(self.config.responses.values(), key=lambda r: (r.response_id, r.response_version))
            output = []
            for row in rows:
                if response_id is not None and row.response_id != response_id:
                    continue
                if notification_id is not None and row.notification_id != notification_id:
                    continue
                output.append(self._response_row(row))
            return {"responses": output}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_notification_workbench(self, notification_id: str, notification_version: int) -> dict:
        """Read one notification version with all local evidence and response history.

        Returns the received notification with every wire field plus is_current/is_overdue,
        every local assignment, plant check and marking record for that exact version (each
        flagged is_current, marking records also carrying the derived marked_by), the open
        unsent response draft for the derived response_id (or null), and every exported
        response version for that response_id with the same flags as list_positive_responses.

        Args:
            notification_id: Received WATER notification identifier.
            notification_version: Exact notification version to inspect.

        Returns:
            A workbench object with notification, assignments, plant_checks, marking_records,
            response_draft and responses; an unknown version is refused without a write.
        """
        try:
            notification = self._require_notification(notification_id, notification_version)
            nid = notification.notification_id
            ver = notification.notification_version

            assignments = sorted(
                (
                    row
                    for row in self.config.assignments.values()
                    if row.notification_id == nid and row.notification_version == ver
                ),
                key=lambda row: _suffix(row.assignment_id),
            )
            current_assignment = self._current_assignment(nid, ver)
            assignment_rows = []
            for row in assignments:
                payload = row.model_dump()
                payload["is_current"] = current_assignment is not None and row.assignment_id == current_assignment.assignment_id
                assignment_rows.append(payload)

            checks = self._checks_for(nid, ver)
            current_check = self._current_check(nid, ver)
            check_rows = []
            for row in checks:
                payload = row.model_dump()
                payload["is_current"] = current_check is not None and row.check_id == current_check.check_id
                check_rows.append(payload)

            markings = self._markings_for(nid, ver)
            current_marking = self._current_marking(nid, ver)
            marking_rows = []
            for row in markings:
                payload = row.model_dump()
                payload["marked_by"] = self._derived_marked_by(row.crew_id)
                payload["is_current"] = current_marking is not None and row.marking_record_id == current_marking.marking_record_id
                marking_rows.append(payload)

            response_id = _derive_response_id(notification.ticket_id)
            draft = self.config.drafts.get(response_id)
            if draft is not None and (
                draft.notification_id != nid or draft.notification_version != ver
            ):
                draft = None
            responses = [self._response_row(row) for row in self._responses_for(response_id)]

            return {
                "notification": self._notification_row(notification),
                "assignments": assignment_rows,
                "plant_checks": check_rows,
                "marking_records": marking_rows,
                "response_draft": draft.model_dump() if draft is not None else None,
                "responses": responses,
            }
        except _Refusal as exc:
            return exc.payload()

    # -- local workflow -----------------------------------------------------

    @tool
    def schedule_locate(
        self,
        notification_id: str,
        notification_version: int,
        crew_id: str,
        planned_locate_date: str,
    ) -> dict:
        """Schedule or reassign a locate crew for the current SENT notification version.

        Purely local: no wire value and no response is created or changed. Any assignment
        currently SCHEDULED for that exact notification version becomes SUPERSEDED and is kept
        for audit. A superseded (non-current) or CANCELLED notification is refused.

        Args:
            notification_id: Received WATER notification identifier from list_locate_notifications.
            notification_version: Current notification version to schedule.
            crew_id: Active crew_id from list_locate_crews.
            planned_locate_date: YYYY-MM-DD America/Denver date, on or after the current local date.

        Returns:
            The new assignment with assignment_id, notification_id, notification_version, crew_id,
            planned_locate_date, scheduled_at and state SCHEDULED.
        """
        try:
            notification = self._require_current_sent(notification_id, notification_version)
            _require_text(crew_id, "crew_id")
            crew = self.config.crews.get(crew_id)
            if crew is None:
                raise _Refusal(
                    "unknown_crew", f"Unknown crew_id {crew_id!r}; use a crew_id from list_locate_crews.", "crew_id"
                )
            if not crew.active:
                raise _Refusal(
                    "inactive_crew", f"Crew {crew_id} is not active and cannot be scheduled.", "crew_id"
                )
            planned = _parse_date(planned_locate_date, "planned_locate_date")
            if planned < self._today():
                raise _Refusal(
                    "invalid_planned_locate_date",
                    f"planned_locate_date {planned_locate_date} precedes the current America/Denver date "
                    f"{self._today().isoformat()}.",
                    "planned_locate_date",
                )

            assignment_id = self._next_id(self.config.assignments, "ASN", "assignment_id")
            assignment = LocateAssignment(
                assignment_id=assignment_id,
                notification_id=notification.notification_id,
                notification_version=notification.notification_version,
                crew_id=crew_id,
                planned_locate_date=planned_locate_date,
                scheduled_at=_fmt_dt(self._now()),
                state="SCHEDULED",
            )
            updated: Dict[str, LocateAssignment] = {}
            for key, row in self.config.assignments.items():
                if (
                    row.notification_id == notification.notification_id
                    and row.notification_version == notification.notification_version
                    and row.state == "SCHEDULED"
                ):
                    updated[key] = row.model_copy(update={"state": "SUPERSEDED"})
                else:
                    updated[key] = row
            updated[assignment_id] = assignment
            self.config.assignments = updated
            return assignment.model_dump()
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_plant_check(
        self,
        notification_id: str,
        notification_version: int,
        determination: Literal["FACILITIES_PRESENT", "NO_FACILITIES_IN_AREA"],
        plant_record_ids: List[str],
        reviewer: str,
        checked_at: str,
    ) -> dict:
        """Record the plant-review determination that authorizes MARKED or NO_CONFLICT.

        The new check replaces the prior current check for that notification version, which
        stays readable as audit evidence. FACILITIES_PRESENT needs at least one existing
        plant_id; NO_FACILITIES_IN_AREA needs an empty list. checked_at must be an ISO 8601 UTC
        time at or after the notification issued_at and at or before current_time.

        Args:
            notification_id: Received WATER notification identifier.
            notification_version: Current notification version being reviewed.
            determination: FACILITIES_PRESENT or NO_FACILITIES_IN_AREA.
            plant_record_ids: plant_id values from list_water_plants; non-empty for FACILITIES_PRESENT, empty otherwise.
            reviewer: Non-empty name of the reviewer or desk.
            checked_at: ISO 8601 UTC review completion timestamp.

        Returns:
            The stored check with check_id, cited plant_record_ids, reviewer, checked_at and is_current=true.
        """
        try:
            notification = self._require_current_sent(notification_id, notification_version)
            _require_choice(determination, ("FACILITIES_PRESENT", "NO_FACILITIES_IN_AREA"), "determination")
            if not isinstance(plant_record_ids, list) or any(not isinstance(pid, str) for pid in plant_record_ids):
                raise _Refusal(
                    "invalid_plant_record_ids",
                    "plant_record_ids must be a list of plant_id strings.",
                    "plant_record_ids",
                )
            cited: List[str] = []
            for pid in plant_record_ids:
                if pid not in cited:
                    cited.append(pid)
            unknown = [pid for pid in cited if pid not in self.config.plants]
            if unknown:
                raise _Refusal(
                    "unknown_plant_record",
                    f"Unknown plant_id(s) {unknown}; cite plant_id values returned by list_water_plants.",
                    "plant_record_ids",
                )
            if determination == "FACILITIES_PRESENT" and not cited:
                raise _Refusal(
                    "missing_plant_records",
                    "FACILITIES_PRESENT requires at least one cited plant_id.",
                    "plant_record_ids",
                )
            if determination == "NO_FACILITIES_IN_AREA" and cited:
                raise _Refusal(
                    "unexpected_plant_records",
                    "NO_FACILITIES_IN_AREA requires an empty plant_record_ids list.",
                    "plant_record_ids",
                )
            _require_text(reviewer, "reviewer")
            checked_dt = _parse_dt(checked_at, "checked_at")
            if checked_dt < _parse_dt(notification.issued_at, "issued_at"):
                raise _Refusal(
                    "invalid_checked_at",
                    f"checked_at {checked_at} precedes the notification issued_at {notification.issued_at}.",
                    "checked_at",
                )
            if checked_dt > self._now():
                raise _Refusal(
                    "invalid_checked_at",
                    f"checked_at {checked_at} is after current_time {self.config.current_time}.",
                    "checked_at",
                )

            check_id = self._next_id(self.config.plant_checks, "CHK", "check_id")
            record = PlantCheck(
                check_id=check_id,
                notification_id=notification.notification_id,
                notification_version=notification.notification_version,
                determination=determination,
                plant_record_ids=cited,
                reviewer=reviewer,
                checked_at=_fmt_dt(checked_dt),
            )
            updated = dict(self.config.plant_checks)
            updated[check_id] = record
            self.config.plant_checks = updated
            payload = record.model_dump()
            payload["is_current"] = True
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def record_marking_record(
        self,
        notification_id: str,
        notification_version: int,
        crew_id: str,
        marked_at: str,
        mark_method: Literal["PAINT", "FLAG", "STAKE"],
    ) -> dict:
        """Record blue field-marking evidence that backs a MARKED response.

        Requires a current FACILITIES_PRESENT plant check for the same notification version and
        an active crew; the new record replaces the prior current marking record, which stays
        readable. marked_at must be ISO 8601 UTC, at or after the plant check checked_at and at
        or before current_time. The water utility always marks BLUE.

        Args:
            notification_id: Received WATER notification identifier.
            notification_version: Current notification version being marked.
            crew_id: Active crew_id from list_locate_crews.
            marked_at: ISO 8601 UTC marking completion timestamp.
            mark_method: PAINT, FLAG or STAKE.

        Returns:
            The stored record with marking_record_id, mark_color BLUE, the derived marked_by and is_current.
        """
        try:
            notification = self._require_current_sent(notification_id, notification_version)
            _require_text(crew_id, "crew_id")
            crew = self.config.crews.get(crew_id)
            if crew is None:
                raise _Refusal(
                    "unknown_crew", f"Unknown crew_id {crew_id!r}; use a crew_id from list_locate_crews.", "crew_id"
                )
            if not crew.active:
                raise _Refusal(
                    "inactive_crew", f"Crew {crew_id} is not active and cannot supply marked_by.", "crew_id"
                )
            _require_choice(mark_method, ("PAINT", "FLAG", "STAKE"), "mark_method")
            check = self._current_check(notification.notification_id, notification.notification_version)
            if check is None or check.determination != "FACILITIES_PRESENT":
                raise _Refusal(
                    "missing_plant_check",
                    f"Marking requires a current FACILITIES_PRESENT plant check for "
                    f"{notification.notification_id} version {notification.notification_version}; "
                    f"record it with record_plant_check.",
                    "notification_version",
                )
            marked_dt = _parse_dt(marked_at, "marked_at")
            if marked_dt < _parse_dt(check.checked_at, "checked_at"):
                raise _Refusal(
                    "invalid_marked_at",
                    f"marked_at {marked_at} precedes the plant check time {check.checked_at}.",
                    "marked_at",
                )
            if marked_dt > self._now():
                raise _Refusal(
                    "invalid_marked_at",
                    f"marked_at {marked_at} is after current_time {self.config.current_time}.",
                    "marked_at",
                )

            marking_record_id = self._next_id(self.config.marking_records, "MRK", "marking_record_id")
            record = MarkingRecord(
                marking_record_id=marking_record_id,
                notification_id=notification.notification_id,
                notification_version=notification.notification_version,
                crew_id=crew_id,
                marked_at=_fmt_dt(marked_dt),
                mark_method=mark_method,
                mark_color="BLUE",
            )
            updated = dict(self.config.marking_records)
            updated[marking_record_id] = record
            self.config.marking_records = updated
            payload = record.model_dump()
            payload["marked_by"] = self._derived_marked_by(crew_id)
            payload["is_current"] = True
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def save_response_draft(
        self,
        notification_id: str,
        notification_version: int,
        status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"],
        completed_at: Optional[str],
        expected_completion_date: Optional[str],
        remarks: Optional[str],
    ) -> dict:
        """Author or revise the unsent positive response for the current notification version.

        response_id is derived from the ticket_id as RSP-YYYY-NNNN-WATER and one
        response_version is reserved: the existing open draft's version when it answers this
        same notification version (updated in place), otherwise max exported version + 1. A
        draft that answers another notification version must be discarded first. MARKED needs a
        current FACILITIES_PRESENT check plus a current marking record and derives marked_by;
        NO_CONFLICT needs a current NO_FACILITIES_IN_AREA check; DELAYED needs completed_at null
        and an expected_completion_date not before the current America/Denver date; NOT_MARKED
        needs a non-empty remarks reason; CANCELLED requires a CANCELLED notification. Non-null
        completed_at must fall between issued_at and current_time.

        Args:
            notification_id: Received WATER notification identifier.
            notification_version: Current notification version being answered.
            status: MARKED, NO_CONFLICT, DELAYED, NOT_MARKED or CANCELLED.
            completed_at: ISO 8601 UTC completion timestamp, normalized to UTC; null only for DELAYED and CANCELLED.
            expected_completion_date: YYYY-MM-DD promise date; non-null only for DELAYED.
            remarks: Response remark or null; NOT_MARKED requires a non-empty reason.

        Returns:
            The stored draft with response_id, reserved response_version, all wire values,
            the derived marked_by and updated_at. Nothing is sent to RedstoneOneCall yet.
        """
        try:
            notification = self._require_current_notification(notification_id, notification_version)
            _require_choice(status, ("MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"), "status")
            values = self._response_values(
                notification, status, completed_at, expected_completion_date, remarks
            )

            response_id = _derive_response_id(notification.ticket_id)
            existing = self.config.drafts.get(response_id)
            if existing is not None:
                if (
                    existing.notification_id != notification.notification_id
                    or existing.notification_version != notification.notification_version
                ):
                    raise _Refusal(
                        "draft_targets_other_version",
                        f"Open draft {response_id} v{existing.response_version} answers "
                        f"{existing.notification_id} version {existing.notification_version}; discard it with "
                        f"discard_response_draft before answering {notification.notification_id} "
                        f"version {notification.notification_version}.",
                        "notification_version",
                    )
                version = existing.response_version
            else:
                version = self._max_response_version(response_id) + 1

            draft = ResponseDraft(
                response_id=response_id,
                response_version=version,
                notification_id=notification.notification_id,
                notification_version=notification.notification_version,
                ticket_id=notification.ticket_id,
                ticket_version=notification.ticket_version,
                utility_code="WATER",
                status=status,
                completed_at=values["completed_at"],
                expected_completion_date=values["expected_completion_date"],
                marked_by=values["marked_by"],
                remarks=values["remarks"],
                updated_at=_fmt_dt(self._now()),
            )
            updated = dict(self.config.drafts)
            updated[response_id] = draft
            self.config.drafts = updated
            return draft.model_dump()
        except _Refusal as exc:
            return exc.payload()

    @tool
    def discard_response_draft(self, response_id: str) -> dict:
        """Discard an open unsent draft so a mistaken response never reaches the center.

        Only the unsent draft is deleted; exported response versions are untouched and the
        reserved response_version becomes reusable for the next save_response_draft.

        Args:
            response_id: RSP-YYYY-NNNN-WATER from save_response_draft or get_notification_workbench.

        Returns:
            {"response_id", "response_version", "discarded": true, "version_released": true};
            no open draft for that response_id is refused without a write.
        """
        try:
            _require_text(response_id, "response_id")
            draft = self.config.drafts.get(response_id)
            if draft is None:
                raise _Refusal(
                    "no_open_draft",
                    f"No open response draft {response_id} exists; nothing was discarded.",
                    "response_id",
                )
            updated = dict(self.config.drafts)
            updated.pop(response_id, None)
            self.config.drafts = updated
            return {
                "response_id": draft.response_id,
                "response_version": draft.response_version,
                "discarded": True,
                "version_released": True,
            }
        except _Refusal as exc:
            return exc.payload()

    # -- handoff: produce ---------------------------------------------------

    @tool
    def export_positive_response(self, response_id: str, response_version: int) -> dict:
        """Export the declared RedstoneOneCall positive-response handoff for one response version.

        With a matching open draft, every rule of save_response_draft is revalidated against the
        current notification version and the current plant check / marking evidence; on success
        the positive response is created with responded_at = current_time and the draft is
        removed. With no draft, it re-emits the same version only when that version is the
        highest for the response_id, is the current received notification version and carries a
        pending in-place amendment (amend_response), clearing the flag. Superseded notifications,
        cancellation mismatches, stale evidence, passed expected_completion_date and missing
        drafts all refuse without writing.

        Args:
            response_id: RSP-YYYY-NNNN-WATER from save_response_draft or amend_response.
            response_version: Reserved or existing positive response version to export.

        Returns:
            The flat 13-key wire payload (response_id, response_version, notification_id,
            notification_version, ticket_id, ticket_version, utility_code, status, completed_at,
            expected_completion_date, marked_by, remarks, responded_at).
        """
        try:
            _require_text(response_id, "response_id")
            _require_positive_int(response_version, "response_version")

            draft = self.config.drafts.get(response_id)
            if draft is not None and draft.response_version != response_version:
                raise _Refusal(
                    "draft_version_mismatch",
                    f"The open draft for {response_id} reserves response_version "
                    f"{draft.response_version}, not {response_version}; export the reserved version.",
                    "response_version",
                )
            if draft is not None:
                notification = self._require_current_notification(
                    draft.notification_id, draft.notification_version
                )
                values = self._response_values(
                    notification,
                    draft.status,
                    draft.completed_at,
                    draft.expected_completion_date,
                    draft.remarks,
                )
                response = PositiveResponse(
                    response_id=draft.response_id,
                    response_version=draft.response_version,
                    notification_id=notification.notification_id,
                    notification_version=notification.notification_version,
                    ticket_id=notification.ticket_id,
                    ticket_version=notification.ticket_version,
                    utility_code="WATER",
                    status=draft.status,
                    completed_at=values["completed_at"],
                    expected_completion_date=values["expected_completion_date"],
                    marked_by=values["marked_by"],
                    remarks=values["remarks"],
                    responded_at=_fmt_dt(self._now()),
                    amended_since_export=False,
                    amended_at=None,
                )
                updated_drafts = dict(self.config.drafts)
                updated_drafts.pop(response_id, None)
                self._store_response(response)
                self.config.drafts = updated_drafts
                return _wire_payload(response)

            existing = self._find_response(response_id, response_version)
            if existing is None:
                raise _Refusal(
                    "no_pending_export",
                    f"There is no open draft and no exported response {response_id} version "
                    f"{response_version} to export.",
                    "response_id",
                )
            if existing.response_version != self._max_response_version(response_id):
                raise _Refusal(
                    "superseded_response",
                    f"Response {response_id} version {response_version} is superseded by version "
                    f"{self._max_response_version(response_id)}; amend the current version or export a new draft.",
                    "response_version",
                )
            if not existing.amended_since_export:
                raise _Refusal(
                    "no_pending_export",
                    f"Response {response_id} version {response_version} has no pending amendment; "
                    f"save and export a new draft to change status, scope or expected date.",
                    "response_version",
                )
            notification = self._require_current_notification(
                existing.notification_id, existing.notification_version
            )
            self._revalidate_amended(existing, notification)
            refreshed = existing.model_copy(update={"amended_since_export": False})
            self._store_response(refreshed)
            return _wire_payload(refreshed)
        except _Refusal as exc:
            return exc.payload()

    def _require_causal_completion(
        self, response: PositiveResponse, completed_dt: datetime, completed_text: str
    ) -> None:
        """A completion time may not precede the local evidence that supports the response."""
        nid = response.notification_id
        ver = response.notification_version
        if response.status == "MARKED":
            check = self._current_check(nid, ver)
            if check is None or check.determination != "FACILITIES_PRESENT":
                raise _Refusal(
                    "missing_plant_check",
                    f"A MARKED response requires a current FACILITIES_PRESENT plant check for "
                    f"{nid} version {ver}; record it with record_plant_check.",
                    "completed_at",
                )
            marking = self._current_marking(nid, ver)
            if marking is None:
                raise _Refusal(
                    "missing_marking_record",
                    f"A MARKED response requires a current marking record for {nid} version {ver}; "
                    f"record it with record_marking_record.",
                    "completed_at",
                )
            if completed_dt < _parse_dt(check.checked_at, "checked_at"):
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {completed_text} precedes the current plant check time {check.checked_at}.",
                    "completed_at",
                )
            if completed_dt < _parse_dt(marking.marked_at, "marked_at"):
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {completed_text} precedes the current marking time {marking.marked_at}.",
                    "completed_at",
                )
        elif response.status == "NO_CONFLICT":
            check = self._current_check(nid, ver)
            if check is None or check.determination != "NO_FACILITIES_IN_AREA":
                raise _Refusal(
                    "missing_plant_check",
                    f"A NO_CONFLICT response requires a current NO_FACILITIES_IN_AREA plant check for "
                    f"{nid} version {ver}; record it with record_plant_check.",
                    "completed_at",
                )
            if completed_dt < _parse_dt(check.checked_at, "checked_at"):
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {completed_text} precedes the current plant check time {check.checked_at}.",
                    "completed_at",
                )

    def _revalidate_amended(
        self, response: PositiveResponse, notification: ReceivedWaterNotification
    ) -> None:
        if response.status == "CANCELLED":
            if notification.status != "CANCELLED":
                raise _Refusal(
                    "notification_not_cancelled",
                    f"Response {response.response_id} v{response.response_version} is CANCELLED but "
                    f"{notification.notification_id} version {notification.notification_version} has status "
                    f"{notification.status}.",
                    "status",
                )
        elif notification.status != "SENT":
            raise _Refusal(
                "notification_cancelled",
                f"Notification {notification.notification_id} version {notification.notification_version} is "
                f"CANCELLED; only a CANCELLED response may be exported for it.",
                "status",
            )
        if response.completed_at is not None:
            completed = _parse_dt(response.completed_at, "completed_at")
            if completed < _parse_dt(notification.issued_at, "issued_at"):
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {response.completed_at} precedes the notification issued_at {notification.issued_at}.",
                    "completed_at",
                )
            if completed > self._now():
                raise _Refusal(
                    "invalid_completed_at",
                    f"completed_at {response.completed_at} is after current_time {self.config.current_time}.",
                    "completed_at",
                )
            self._require_causal_completion(response, completed, response.completed_at)
        if response.status == "DELAYED":
            expected = _parse_date(response.expected_completion_date, "expected_completion_date")
            if expected < self._today():
                raise _Refusal(
                    "expected_date_passed",
                    f"expected_completion_date {response.expected_completion_date} has already passed "
                    f"(current America/Denver date {self._today().isoformat()}); save a new draft to promise a new date.",
                    "response_version",
                )
        if response.status == "NOT_MARKED" and (response.remarks is None or not response.remarks.strip()):
            raise _Refusal(
                "missing_remarks", "A NOT_MARKED response requires a non-empty remarks reason.", "remarks"
            )
        if self._response_flags(response)["evidence_stale"]:
            raise _Refusal(
                "evidence_stale",
                f"The plant check or marking evidence behind {response.response_id} version "
                f"{response.response_version} is no longer current; author a new draft and export a new version.",
                "response_version",
            )

    @tool
    def amend_response(
        self,
        response_id: str,
        response_version: int,
        completed_at: Optional[str] = _UNSET,
        remarks: Optional[str] = _UNSET,
    ) -> dict:
        """Amend only a mis-recorded completed_at or remark on the highest response version.

        response_version and responded_at are preserved; status, scope, marked_by and expected
        date cannot be changed here (author and export a new draft for those). A corrected
        completed_at must stay at or after the notification issued_at, at or before current_time
        and at or after the current plant-check and marking evidence times; an explicit null is
        refused for MARKED, NO_CONFLICT and NOT_MARKED. Omitting an argument leaves that field
        unchanged; an explicit null remarks clears the stored remark (NOT_MARKED must keep
        non-empty text). The same-version re-emit preconditions are verified before anything is
        written, so an amendment that export_positive_response would refuse is rejected here
        instead of being left pending; only a real change sets amended_since_export, and no
        center update happens until export_positive_response re-emits the same response_version.

        Args:
            response_id: RSP-YYYY-NNNN-WATER from list_positive_responses or export_positive_response.
            response_version: Highest response_version for that response_id.
            completed_at: Omitted leaves it unchanged; a corrected ISO 8601 UTC time must be status-valid, not precede current evidence, and null is refused where a completion time is required.
            remarks: Omitted leaves it unchanged; a string replaces the remark and an explicit null clears it (not for NOT_MARKED).

        Returns:
            The amended response with every wire field plus amended_since_export and amended_at;
            superseded versions and status-invalid values are refused without a write.
        """
        try:
            _require_text(response_id, "response_id")
            _require_positive_int(response_version, "response_version")
            completed_supplied = not _is_unset(completed_at)
            remarks_supplied = not _is_unset(remarks)
            if completed_supplied and completed_at is not None and not isinstance(completed_at, str):
                raise _Refusal(
                    "invalid_completed_at",
                    "completed_at must be an ISO 8601 UTC timestamp string, null, or omitted.",
                    "completed_at",
                )
            if remarks_supplied and remarks is not None and not isinstance(remarks, str):
                raise _Refusal("invalid_remarks", "remarks must be a string, null, or omitted.", "remarks")

            existing = self._find_response(response_id, response_version)
            if existing is None:
                raise _Refusal(
                    "unknown_response",
                    f"No exported response {response_id} version {response_version} exists.",
                    "response_version",
                )
            highest = self._max_response_version(response_id)
            if response_version != highest:
                raise _Refusal(
                    "superseded_response",
                    f"Response {response_id} version {response_version} is superseded by version {highest}; "
                    f"amend the current version instead.",
                    "response_version",
                )
            notification = self._notification(existing.notification_id, existing.notification_version)
            if notification is None:
                raise _Refusal(
                    "unknown_notification",
                    f"Notification {existing.notification_id} version {existing.notification_version} is not stored.",
                    "response_version",
                )
            if not completed_supplied and not remarks_supplied:
                raise _Refusal(
                    "no_changes",
                    "Provide a corrected completed_at and/or remarks; both were omitted.",
                    "completed_at",
                )

            updates: dict = {}
            if completed_supplied:
                if completed_at is None:
                    if existing.status not in ("DELAYED", "CANCELLED"):
                        raise _Refusal(
                            "invalid_completed_at",
                            f"A {existing.status} response must carry a completion time; completed_at cannot be "
                            f"cleared to null.",
                            "completed_at",
                        )
                else:
                    if existing.status in ("DELAYED", "CANCELLED"):
                        raise _Refusal(
                            "invalid_completed_at",
                            f"A {existing.status} response keeps completed_at null; only MARKED, NO_CONFLICT and "
                            f"NOT_MARKED carry a completion time.",
                            "completed_at",
                        )
                    completed_dt = _parse_dt(completed_at, "completed_at")
                    if completed_dt < _parse_dt(notification.issued_at, "issued_at"):
                        raise _Refusal(
                            "invalid_completed_at",
                            f"completed_at {completed_at} precedes the notification issued_at {notification.issued_at}.",
                            "completed_at",
                        )
                    if completed_dt > self._now():
                        raise _Refusal(
                            "invalid_completed_at",
                            f"completed_at {completed_at} is after current_time {self.config.current_time}.",
                            "completed_at",
                        )
                    self._require_causal_completion(existing, completed_dt, completed_at)
                    updates["completed_at"] = _fmt_dt(completed_dt)
            if remarks_supplied:
                if remarks is None and existing.status == "NOT_MARKED":
                    raise _Refusal(
                        "missing_remarks",
                        "A NOT_MARKED response must keep a non-empty remarks reason; null cannot clear it.",
                        "remarks",
                    )
                if remarks is not None and existing.status == "NOT_MARKED" and not remarks.strip():
                    raise _Refusal(
                        "missing_remarks", "A NOT_MARKED response requires a non-empty remarks reason.", "remarks"
                    )
                updates["remarks"] = remarks

            changed = {name: value for name, value in updates.items() if getattr(existing, name) != value}
            if not changed:
                return existing.model_dump()

            candidate = existing.model_copy(update=changed)
            current_notification = self._require_current_notification(
                candidate.notification_id, candidate.notification_version
            )
            self._revalidate_amended(candidate, current_notification)

            changed["amended_since_export"] = True
            changed["amended_at"] = _fmt_dt(self._now())

            amended = existing.model_copy(update=changed)
            self._store_response(amended)
            return amended.model_dump()
        except _Refusal as exc:
            return exc.payload()


TOOL_CLASS = RedstoneWater
