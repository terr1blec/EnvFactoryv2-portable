"""RedstoneOneCall: Redstone County's one-call ticket desk for the 2026 excavation season."""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, model_validator

from src.utils.decorator import tool

try:  # America/Denver from the system time-zone database, fixed MDT offset as a fallback.
    from zoneinfo import ZoneInfo

    _DENVER_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover - only when no tz database is installed
    _DENVER_TZ = timezone(timedelta(hours=-6), "America/Denver")


# --------------------------------------------------------------------------- constants

REQUIRED_UTILITIES = ("ELEC", "GAS", "WATER")

UTILITY_NAMES = {
    "ELEC": "Redstone Power & Light",
    "GAS": "Redstone Gas Company",
    "WATER": "City of Redstone Water Utility",
}

WORK_TYPES = (
    "WATER_LINE_REPAIR",
    "FIBER_CONDUIT_INSTALL",
    "GAS_SERVICE_REPLACEMENT",
    "ROAD_REPAIR",
    "OTHER",
)

RESPONSE_STATUSES = ("MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED")

REQUEST_TYPES = ("NEW", "REVISION", "CANCELLATION")

UTAH_HOLIDAYS_2026 = (
    "2026-05-25",  # Memorial Day
    "2026-07-03",  # Independence Day observed
    "2026-07-24",  # Pioneer Day
    "2026-09-07",  # Labor Day
    "2026-11-26",  # Thanksgiving
    "2026-11-27",  # Day after Thanksgiving
)

# Ticket snapshot fields copied verbatim into every routed notification.
_COPIED_TICKET_FIELDS = (
    "request_type",
    "site_address",
    "county",
    "work_type",
    "dig_start_date",
    "dig_duration_days",
    "dig_area_description",
    "contact_name",
    "contact_phone",
    "remarks",
)

_STATE_COLLECTIONS = (
    "tickets",
    "notifications",
    "responses",
    "ticket_status_snapshots",
    "member_utilities",
    "excavators",
)

_TICKET_ID_RE = re.compile(r"LOC-\d{4}-\d{4}")
_NOTIFICATION_ID_RE = re.compile(r"NTF-\d{4}-\d{4}-(?:ELEC|GAS|WATER)")
_RESPONSE_ID_RE = re.compile(r"RSP-\d{4}-\d{4}-(?:ELEC|GAS|WATER)")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


# --------------------------------------------------------------------------- helpers


def _parse_utc(value: str) -> datetime:
    """Parse an ISO 8601 timestamp that carries a UTC offset and normalise it to UTC."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("timestamp must be a non-empty ISO 8601 string with a UTC offset.")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{value!r} is not an ISO 8601 timestamp.") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{value!r} must carry a UTC offset, for example 2026-04-09T14:00:00Z.")
    return parsed.astimezone(timezone.utc)


def _format_utc(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sort_ts(value: str) -> datetime:
    try:
        return _parse_utc(value)
    except ValueError:
        return datetime.min.replace(tzinfo=timezone.utc)


def _parse_local_date(value: str, field_name: str = "date") -> date:
    if not isinstance(value, str) or _DATE_RE.fullmatch(value) is None:
        raise ValueError(f"{field_name} must be a YYYY-MM-DD calendar date.")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a real calendar date in YYYY-MM-DD form; {value!r} is not.") from exc


def _local_date(moment: datetime) -> date:
    return moment.astimezone(_DENVER_TZ).date()


def _is_business_day(day: date) -> bool:
    return day.weekday() < 5 and day.isoformat() not in UTAH_HOLIDAYS_2026


def _must_be_located_by(dig_start: date) -> date:
    """Local date two business days before dig_start_date (Sat/Sun and Utah holidays excluded)."""
    remaining = 2
    cursor = dig_start
    while remaining > 0:
        cursor = cursor - timedelta(days=1)
        if _is_business_day(cursor):
            remaining -= 1
    return cursor


def _work_window_end(dig_start: str, dig_duration_days: int) -> date:
    return _parse_local_date(dig_start, "dig_start_date") + timedelta(days=dig_duration_days - 1)


def _ticket_key(ticket_id: str, version: int) -> str:
    return f"{ticket_id}#{version}"


def _notification_key(notification_id: str, version: int) -> str:
    return f"{notification_id}#{version}"


def _response_key(response_id: str, version: int) -> str:
    return f"{response_id}#{version}"


def _notification_id(ticket_id: str, utility_code: str) -> str:
    suffix = ticket_id[4:] if isinstance(ticket_id, str) and ticket_id.startswith("LOC-") else str(ticket_id)
    return f"NTF-{suffix}-{utility_code}"


def _response_id(ticket_id: str, utility_code: str) -> str:
    suffix = ticket_id[4:] if isinstance(ticket_id, str) and ticket_id.startswith("LOC-") else str(ticket_id)
    return f"RSP-{suffix}-{utility_code}"


def _error(code: str, message: str, field: str) -> dict:
    return {"success": False, "error": {"code": code, "message": message, "field": field}}


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


# --------------------------------------------------------------------------- schema


class LocateTicket(BaseModel):
    """The center's registered copy of one version of an excavator locate request."""

    ticket_id: str = Field(
        ...,
        pattern=r"^LOC-\d{4}-\d{4}$",
        description="Common business identifier in LOC-YYYY-NNNN form, shared by all versions.",
    )
    ticket_version: int = Field(
        ...,
        ge=1,
        description="Positive version; version 1 is the initial NEW request and each later version adds exactly one.",
    )
    request_type: Literal["NEW", "REVISION", "CANCELLATION"] = Field(
        ...,
        description="NEW for version 1; REVISION or CANCELLATION for later versions. CANCELLATION is terminal.",
    )
    excavator_id: Literal["EXC-0017"] = Field(
        ...,
        description="Registered excavator member ID; only EXC-0017 (Wasatch Excavating LLC) is in scope.",
    )
    site_address: str = Field(..., description="Free-text site address preserved verbatim; no site master exists.")
    county: Literal["Redstone County"] = Field(..., description="Literal Redstone County; other counties are refused.")
    work_type: Literal[
        "WATER_LINE_REPAIR",
        "FIBER_CONDUIT_INSTALL",
        "GAS_SERVICE_REPLACEMENT",
        "ROAD_REPAIR",
        "OTHER",
    ] = Field(..., description="Closed work-type vocabulary for the locate request.")
    dig_start_date: str = Field(
        ...,
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Local America/Denver calendar date (YYYY-MM-DD) of the first day of the work window.",
    )
    dig_duration_days: int = Field(..., ge=1, description="Integer count of calendar days, at least 1.")
    dig_area_description: str = Field(
        ..., description="Free-text description of the area to be marked; responses do not authorize work outside it."
    )
    contact_name: str = Field(..., description="Field contact name for the excavation.")
    contact_phone: str = Field(..., description="Reachable field contact phone number.")
    submitted_at: str = Field(
        ..., description="ISO 8601 UTC timestamp when the excavator submitted this version of the request."
    )
    remarks: Optional[str] = Field(default=None, description="Optional free text; null means no remark.")
    status: Literal["SUBMITTED"] = Field(default="SUBMITTED", description="Request status; always SUBMITTED.")


class LocateNotification(BaseModel):
    """The center's routing record for one utility-ticket pair at one notification version."""

    notification_id: str = Field(
        ...,
        pattern=r"^NTF-\d{4}-\d{4}-(ELEC|GAS|WATER)$",
        description="NTF-YYYY-NNNN-UTIL business identifier derived from ticket_id and utility_code; stable across versions.",
    )
    notification_version: int = Field(
        ..., ge=1, description="Positive version; the highest version for a notification_id is current and actionable."
    )
    ticket_id: str = Field(..., pattern=r"^LOC-\d{4}-\d{4}$", description="Ticket business identifier copied from the routed ticket version.")
    ticket_version: int = Field(..., ge=1, description="Exact ticket version snapshotted into this notification.")
    request_type: Literal["NEW", "REVISION", "CANCELLATION"] = Field(
        ..., description="Request type copied from the routed ticket version."
    )
    utility_code: Literal["ELEC", "GAS", "WATER"] = Field(..., description="Routing destination: ELEC, GAS or WATER.")
    site_address: str = Field(..., description="Site address copied verbatim from the ticket snapshot.")
    county: Literal["Redstone County"] = Field(..., description="Literal Redstone County copied from the ticket snapshot.")
    work_type: Literal[
        "WATER_LINE_REPAIR",
        "FIBER_CONDUIT_INSTALL",
        "GAS_SERVICE_REPLACEMENT",
        "ROAD_REPAIR",
        "OTHER",
    ] = Field(..., description="Work type copied from the ticket snapshot.")
    dig_start_date: str = Field(..., description="Local America/Denver dig start date copied from the ticket snapshot.")
    dig_duration_days: int = Field(..., ge=1, description="Calendar-day duration copied from the ticket snapshot.")
    dig_area_description: str = Field(..., description="Marking-area description copied from the ticket snapshot.")
    contact_name: str = Field(..., description="Contact name copied from the ticket snapshot.")
    contact_phone: str = Field(..., description="Contact phone copied from the ticket snapshot.")
    issued_at: str = Field(..., description="ISO 8601 UTC timestamp stamped from the center's current time when issued.")
    must_be_located_by: str = Field(
        ...,
        description="Local America/Denver date two business days before dig_start_date, excluding weekends and Utah state holidays.",
    )
    priority: Literal["NORMAL", "EMERGENCY"] = Field(
        ..., description="NORMAL or EMERGENCY; the declared locate-request wire carries no priority, so the center stamps NORMAL."
    )
    remarks: Optional[str] = Field(default=None, description="Optional free text or null copied from the ticket snapshot.")
    status: Literal["SENT", "CANCELLED"] = Field(
        ..., description="SENT for a normal or revised notice; CANCELLED for a cancellation notice."
    )


class PositiveResponse(BaseModel):
    """The center's received copy of one version of a utility's positive response."""

    response_id: str = Field(
        ...,
        pattern=r"^RSP-\d{4}-\d{4}-(ELEC|GAS|WATER)$",
        description="RSP-YYYY-NNNN-UTIL business identifier derived from ticket_id and utility_code; stable across versions.",
    )
    response_version: int = Field(
        ..., ge=1, description="Positive version; the highest version for a response_id is current."
    )
    notification_id: str = Field(..., pattern=r"^NTF-\d{4}-\d{4}-(ELEC|GAS|WATER)$", description="Notification business identifier the response addresses.")
    notification_version: int = Field(..., ge=1, description="Exact notification version the utility acted on.")
    ticket_id: str = Field(..., pattern=r"^LOC-\d{4}-\d{4}$", description="Ticket business identifier copied from the addressed notification.")
    ticket_version: int = Field(..., ge=1, description="Exact ticket version the response addresses.")
    utility_code: Literal["ELEC", "GAS", "WATER"] = Field(..., description="Utility that authored the response; must match the notification.")
    status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"] = Field(
        ..., description="MARKED, NO_CONFLICT, DELAYED, NOT_MARKED or CANCELLED."
    )
    completed_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC completion timestamp, or null only for DELAYED and CANCELLED."
    )
    expected_completion_date: Optional[str] = Field(
        default=None, description="YYYY-MM-DD expected completion date, or null; non-null only for DELAYED."
    )
    marked_by: Optional[str] = Field(
        default=None, description="Marker identity; required for MARKED and null for every other status."
    )
    remarks: Optional[str] = Field(default=None, description="Optional free text or null.")
    responded_at: str = Field(..., description="ISO 8601 UTC timestamp when the utility posted the response.")

    @model_validator(mode="after")
    def _check_status_null_rules(self):
        if self.status == "MARKED":
            if not self.marked_by:
                raise ValueError("marked_by is required when status is MARKED.")
            if self.completed_at is None:
                raise ValueError("completed_at is required when status is MARKED.")
            if self.expected_completion_date is not None:
                raise ValueError("expected_completion_date must be null unless status is DELAYED.")
        elif self.status in ("NO_CONFLICT", "NOT_MARKED"):
            if self.marked_by is not None:
                raise ValueError(f"marked_by must be null when status is {self.status}.")
            if self.completed_at is None:
                raise ValueError(f"completed_at is required when status is {self.status}.")
            if self.expected_completion_date is not None:
                raise ValueError("expected_completion_date must be null unless status is DELAYED.")
        elif self.status == "DELAYED":
            if self.marked_by is not None:
                raise ValueError("marked_by must be null when status is DELAYED.")
            if self.completed_at is not None:
                raise ValueError("completed_at must be null when status is DELAYED.")
            if self.expected_completion_date is None:
                raise ValueError("expected_completion_date is required when status is DELAYED.")
        else:
            if self.marked_by is not None or self.completed_at is not None or self.expected_completion_date is not None:
                raise ValueError("marked_by, completed_at and expected_completion_date must all be null when status is CANCELLED.")
        return self


class TicketStatusResponseEntry(BaseModel):
    """One utility's current response as carried by a published ticket status snapshot."""

    notification_id: str = Field(..., description="Notification business identifier the response addresses.")
    notification_version: int = Field(..., ge=1, description="Notification version the response addresses.")
    utility_code: Literal["ELEC", "GAS", "WATER"] = Field(..., description="Utility that authored the response.")
    response_version: int = Field(..., ge=1, description="Version of the response that counts for this snapshot.")
    status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"] = Field(
        ..., description="Response status."
    )
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 UTC completion timestamp or null.")
    expected_completion_date: Optional[str] = Field(default=None, description="YYYY-MM-DD expected completion date or null.")


class TicketStatusSnapshot(BaseModel):
    """One published, immutable point-in-time compiled ticket status."""

    ticket_id: str = Field(..., pattern=r"^LOC-\d{4}-\d{4}$", description="Ticket business identifier.")
    ticket_version: int = Field(..., ge=1, description="Current highest ticket version at publication time.")
    status: Literal["RECEIVED", "PENDING_RESPONSES", "RESPONSES_COMPLETE", "EXPIRED", "CANCELLED"] = Field(
        ..., description="Compiled ticket status."
    )
    as_of: str = Field(..., description="ISO 8601 UTC publication timestamp stamped from the center's current time.")
    required_utilities: List[Literal["ELEC", "GAS", "WATER"]] = Field(
        default_factory=lambda: list(REQUIRED_UTILITIES),
        description="Utility codes required for this Redstone County ticket; always ELEC, GAS and WATER.",
    )
    responses: List[TicketStatusResponseEntry] = Field(
        default_factory=list,
        description="Current per-utility response entries in ELEC, GAS, WATER order; utilities without a current response are omitted.",
    )


class MemberUtility(BaseModel):
    """A member utility that is a routing destination and an accepted response source."""

    utility_code: Literal["ELEC", "GAS", "WATER"] = Field(..., description="ELEC, GAS or WATER.")
    legal_name: str = Field(..., description="Legal name of the member utility.")


class Excavator(BaseModel):
    """A registered excavator member that may author locate requests."""

    excavator_id: Literal["EXC-0017"] = Field(..., description="Registered excavator member ID.")
    legal_name: str = Field(..., description="Legal name of the excavator member.")


# --------------------------------------------------------------------------- opening fixtures


def _opening_tickets() -> Dict[str, LocateTicket]:
    record = LocateTicket(
        ticket_id="LOC-2026-0042",
        ticket_version=1,
        request_type="NEW",
        excavator_id="EXC-0017",
        site_address="1845 West Granite Avenue, Redstone, UT 84701",
        county="Redstone County",
        work_type="WATER_LINE_REPAIR",
        dig_start_date="2026-04-14",
        dig_duration_days=5,
        dig_area_description="25 ft by 40 ft trench along the north curb",
        contact_name="Dana Whitlock",
        contact_phone="+1-435-555-0148",
        submitted_at="2026-04-08T16:10:00Z",
        remarks="Replace failing 8-inch cast-iron service lateral.",
        status="SUBMITTED",
    )
    return {_ticket_key(record.ticket_id, record.ticket_version): record}


def _opening_notifications() -> Dict[str, LocateNotification]:
    shared = dict(
        ticket_id="LOC-2026-0042",
        ticket_version=1,
        request_type="NEW",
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
    rows: Dict[str, LocateNotification] = {}
    for code in REQUIRED_UTILITIES:
        record = LocateNotification(
            notification_id=_notification_id("LOC-2026-0042", code),
            notification_version=1,
            utility_code=code,
            **shared,
        )
        rows[_notification_key(record.notification_id, record.notification_version)] = record
    return rows


def _opening_utilities() -> Dict[str, MemberUtility]:
    return {code: MemberUtility(utility_code=code, legal_name=UTILITY_NAMES[code]) for code in REQUIRED_UTILITIES}


def _opening_excavators() -> Dict[str, Excavator]:
    return {"EXC-0017": Excavator(excavator_id="EXC-0017", legal_name="Wasatch Excavating LLC")}


class RedstoneOneCallState(BaseModel):
    """Complete RedstoneOneCall ticket-desk state."""

    current_time: str = Field(
        default="2026-04-09T14:00:00+00:00",
        description="The center's clock as an ISO 8601 UTC timestamp; the runtime advances it and tools read it.",
    )
    tickets: Dict[str, LocateTicket] = Field(
        default_factory=_opening_tickets,
        description="Every received ticket version keyed by a local database key of ticket_id and version.",
    )
    notifications: Dict[str, LocateNotification] = Field(
        default_factory=_opening_notifications,
        description="Every routed notification version keyed by a local database key of notification_id and version.",
    )
    responses: Dict[str, PositiveResponse] = Field(
        default_factory=dict,
        description="Every received positive response version keyed by a local database key of response_id and version.",
    )
    ticket_status_snapshots: Dict[str, TicketStatusSnapshot] = Field(
        default_factory=dict,
        description="Published ticket status snapshots keyed by ticket_id and publication sequence.",
    )
    member_utilities: Dict[str, MemberUtility] = Field(
        default_factory=_opening_utilities,
        description="Member utility reference rows keyed by utility_code.",
    )
    excavators: Dict[str, Excavator] = Field(
        default_factory=_opening_excavators,
        description="Registered excavator reference rows keyed by excavator_id.",
    )


DATABASE_SCHEMA = [
    LocateTicket,
    LocateNotification,
    PositiveResponse,
    TicketStatusResponseEntry,
    TicketStatusSnapshot,
    MemberUtility,
    Excavator,
    RedstoneOneCallState,
]


AUTHORING_POLICY = {
    "seed": [
        "/member_utilities",
        "/excavators",
        "/tickets",
        "/notifications",
        "/responses",
        "/ticket_status_snapshots",
    ],
    "advance": [
        "/notifications",
        "/responses",
        "/ticket_status_snapshots",
    ],
    "protected": [
        "/tickets/*/ticket_id",
        "/tickets/*/ticket_version",
        "/notifications/*/notification_id",
        "/notifications/*/notification_version",
        "/responses/*/response_id",
        "/responses/*/response_version",
        "/member_utilities/*/utility_code",
        "/excavators/*/excavator_id",
    ],
    "collections": {},
}


# --------------------------------------------------------------------------- authoring hook


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Seed/Advance edits against the center's ticket, routing and response invariants."""
    for collection in _STATE_COLLECTIONS:
        previous = before.get(collection) or {}
        current = after.get(collection) or {}
        for key, row in previous.items():
            if key not in current:
                raise ValueError(
                    f"{collection}[{key}] is committed history and cannot be deleted; keep it and add a new version instead."
                )
            if current[key] != row:
                raise ValueError(
                    f"{collection}[{key}] is committed history and cannot be rewritten; add a new version instead."
                )

    tickets = after.get("tickets") or {}
    notifications = after.get("notifications") or {}
    responses = after.get("responses") or {}

    ticket_index: Dict[tuple, dict] = {}
    by_ticket: Dict[str, List[dict]] = {}
    for key, row in tickets.items():
        ticket_id = row.get("ticket_id")
        version = row.get("ticket_version")
        if not isinstance(ticket_id, str) or not _is_int(version):
            raise ValueError(f"tickets[{key}] must declare ticket_id and ticket_version.")
        ticket_index[(ticket_id, version)] = row
        by_ticket.setdefault(ticket_id, []).append(row)

    for ticket_id, rows in by_ticket.items():
        rows.sort(key=lambda r: r["ticket_version"])
        versions = [r["ticket_version"] for r in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(f"ticket {ticket_id} must hold versions 1..{len(versions)} with no gaps; found {versions}.")
        first = rows[0]
        if first.get("request_type") != "NEW":
            raise ValueError(f"ticket {ticket_id} version 1 must be request_type NEW; found {first.get('request_type')!r}.")
        for row in rows[1:]:
            if row.get("request_type") not in ("REVISION", "CANCELLATION"):
                raise ValueError(
                    f"ticket {ticket_id} version {row['ticket_version']} must be REVISION or CANCELLATION; found {row.get('request_type')!r}."
                )
            if row.get("excavator_id") != first.get("excavator_id"):
                raise ValueError(
                    f"ticket {ticket_id} version {row['ticket_version']} must keep excavator_id {first.get('excavator_id')!r}; found {row.get('excavator_id')!r}."
                )
        for row in rows[:-1]:
            if row.get("request_type") == "CANCELLATION":
                raise ValueError(
                    f"ticket {ticket_id} version {row['ticket_version']} is a terminal CANCELLATION; no later version is accepted and new work needs a new ticket_id."
                )

    notification_index: Dict[tuple, dict] = {}
    by_notification: Dict[str, List[dict]] = {}
    for key, row in notifications.items():
        notification_id = row.get("notification_id")
        version = row.get("notification_version")
        if not isinstance(notification_id, str) or not _is_int(version):
            raise ValueError(f"notifications[{key}] must declare notification_id and notification_version.")
        expected_id = _notification_id(row.get("ticket_id") or "", row.get("utility_code") or "")
        if notification_id != expected_id:
            raise ValueError(
                f"notifications[{key}] notification_id must be {expected_id!r} for ticket_id {row.get('ticket_id')!r} and utility_code {row.get('utility_code')!r}; found {notification_id!r}."
            )
        ticket = ticket_index.get((row.get("ticket_id"), row.get("ticket_version")))
        if ticket is None:
            raise ValueError(
                f"notifications[{key}] references ticket {row.get('ticket_id')!r} version {row.get('ticket_version')!r}, which does not exist."
            )
        for field_name in _COPIED_TICKET_FIELDS:
            if row.get(field_name) != ticket.get(field_name):
                raise ValueError(
                    f"notifications[{key}] {field_name} must copy ticket {ticket.get('ticket_id')} version {ticket.get('ticket_version')}: expected {ticket.get(field_name)!r}, found {row.get(field_name)!r}."
                )
        notification_index[(notification_id, version)] = row
        by_notification.setdefault(notification_id, []).append(row)

    for notification_id, rows in by_notification.items():
        rows.sort(key=lambda r: r["notification_version"])
        versions = [r["notification_version"] for r in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"notification {notification_id} must hold versions 1..{len(versions)} with no gaps; found {versions}."
            )

    by_response: Dict[str, List[dict]] = {}
    for key, row in responses.items():
        response_id = row.get("response_id")
        version = row.get("response_version")
        if not isinstance(response_id, str) or not _is_int(version):
            raise ValueError(f"responses[{key}] must declare response_id and response_version.")
        expected_id = _response_id(row.get("ticket_id") or "", row.get("utility_code") or "")
        if response_id != expected_id:
            raise ValueError(
                f"responses[{key}] response_id must be {expected_id!r} for ticket_id {row.get('ticket_id')!r} and utility_code {row.get('utility_code')!r}; found {response_id!r}."
            )
        notification = notification_index.get((row.get("notification_id"), row.get("notification_version")))
        if notification is None:
            raise ValueError(
                f"responses[{key}] references notification {row.get('notification_id')!r} version {row.get('notification_version')!r}, which does not exist."
            )
        for field_name in ("utility_code", "ticket_id", "ticket_version"):
            if row.get(field_name) != notification.get(field_name):
                raise ValueError(
                    f"responses[{key}] {field_name} must match notification {notification.get('notification_id')} version {notification.get('notification_version')}: expected {notification.get(field_name)!r}, found {row.get(field_name)!r}."
                )
        by_response.setdefault(response_id, []).append(row)

    for response_id, rows in by_response.items():
        rows.sort(key=lambda r: r["response_version"])
        versions = [r["response_version"] for r in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(f"response {response_id} must hold versions 1..{len(versions)} with no gaps; found {versions}.")

    for key, row in (after.get("ticket_status_snapshots") or {}).items():
        if row.get("required_utilities") != list(REQUIRED_UTILITIES):
            raise ValueError(
                f"ticket_status_snapshots[{key}] required_utilities must be {list(REQUIRED_UTILITIES)}; found {row.get('required_utilities')!r}."
            )
        if (row.get("ticket_id"), row.get("ticket_version")) not in ticket_index:
            raise ValueError(
                f"ticket_status_snapshots[{key}] references ticket {row.get('ticket_id')!r} version {row.get('ticket_version')!r}, which does not exist."
            )


def advance(state: dict, new_time: str) -> dict:
    """Move the center's clock to new_time; RedstoneOneCall applies no other time-driven transition."""
    parsed = _parse_utc(new_time)
    updated = dict(state)
    updated["current_time"] = _format_utc(parsed)
    return updated


# --------------------------------------------------------------------------- payload builders


def _ticket_payload(ticket: LocateTicket) -> dict:
    return {
        "ticket_id": ticket.ticket_id,
        "ticket_version": ticket.ticket_version,
        "request_type": ticket.request_type,
        "excavator_id": ticket.excavator_id,
        "site_address": ticket.site_address,
        "county": ticket.county,
        "work_type": ticket.work_type,
        "dig_start_date": ticket.dig_start_date,
        "dig_duration_days": ticket.dig_duration_days,
        "dig_area_description": ticket.dig_area_description,
        "contact_name": ticket.contact_name,
        "contact_phone": ticket.contact_phone,
        "submitted_at": ticket.submitted_at,
        "remarks": ticket.remarks,
        "status": ticket.status,
    }


def _notification_payload(notification: LocateNotification, is_current: Optional[bool] = None) -> dict:
    payload = {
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
    if is_current is not None:
        payload["is_current_notification"] = is_current
    return payload


def _response_payload(response: PositiveResponse, is_current: Optional[bool] = None) -> dict:
    payload = {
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
    if is_current is not None:
        payload["is_current_response"] = is_current
    return payload


def _status_entry_payload(entry: TicketStatusResponseEntry) -> dict:
    return {
        "notification_id": entry.notification_id,
        "notification_version": entry.notification_version,
        "utility_code": entry.utility_code,
        "response_version": entry.response_version,
        "status": entry.status,
        "completed_at": entry.completed_at,
        "expected_completion_date": entry.expected_completion_date,
    }


def _snapshot_payload(snapshot: TicketStatusSnapshot) -> dict:
    return {
        "ticket_id": snapshot.ticket_id,
        "ticket_version": snapshot.ticket_version,
        "status": snapshot.status,
        "as_of": snapshot.as_of,
        "required_utilities": list(snapshot.required_utilities),
        "responses": [_status_entry_payload(entry) for entry in snapshot.responses],
    }


def _snapshot_sequence(key: str) -> int:
    try:
        return int(key.rsplit("#snap", 1)[1])
    except (IndexError, ValueError):
        return 0


# --------------------------------------------------------------------------- environment


class RedstoneOneCall:
    """Redstone County's one-call ticket desk: registers locate requests, routes per-utility
    notification versions, receives versioned positive responses and publishes compiled
    ticket status snapshots.
    """

    def __init__(self, config: dict):
        self.config = RedstoneOneCallState(**config)

    # ------------------------------------------------------------------ internal helpers

    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time)

    def _clone(self) -> RedstoneOneCallState:
        return RedstoneOneCallState(**self.config.model_dump())

    def _install(self, candidate: RedstoneOneCallState) -> None:
        self.config = RedstoneOneCallState(**candidate.model_dump())

    def _ticket_versions(self, ticket_id: str) -> List[LocateTicket]:
        rows = [t for t in self.config.tickets.values() if t.ticket_id == ticket_id]
        rows.sort(key=lambda t: t.ticket_version)
        return rows

    def _current_ticket(self, ticket_id: str) -> Optional[LocateTicket]:
        rows = self._ticket_versions(ticket_id)
        return rows[-1] if rows else None

    def _notification_versions(self, notification_id: str) -> List[LocateNotification]:
        rows = [n for n in self.config.notifications.values() if n.notification_id == notification_id]
        rows.sort(key=lambda n: n.notification_version)
        return rows

    def _current_notification(self, notification_id: str) -> Optional[LocateNotification]:
        rows = self._notification_versions(notification_id)
        return rows[-1] if rows else None

    def _response_versions(self, response_id: str) -> List[PositiveResponse]:
        rows = [r for r in self.config.responses.values() if r.response_id == response_id]
        rows.sort(key=lambda r: r.response_version)
        return rows

    def _current_response_for(
        self, ticket_id: str, utility_code: str, notification: LocateNotification
    ) -> Optional[PositiveResponse]:
        rows = [
            r
            for r in self._response_versions(_response_id(ticket_id, utility_code))
            if r.notification_version == notification.notification_version
        ]
        return rows[-1] if rows else None

    def _is_current_notification(self, notification: LocateNotification) -> bool:
        current_ticket = self._current_ticket(notification.ticket_id)
        if current_ticket is None or notification.ticket_version != current_ticket.ticket_version:
            return False
        current = self._current_notification(notification.notification_id)
        return current is not None and current.notification_version == notification.notification_version

    def _is_current_response(self, response: PositiveResponse) -> bool:
        current = self._current_notification(response.notification_id)
        if current is None or response.notification_version != current.notification_version:
            return False
        if not self._is_current_notification(current):
            return False
        rows = [
            r
            for r in self._response_versions(response.response_id)
            if r.notification_version == current.notification_version
        ]
        if not rows:
            return False
        return rows[-1].response_version == response.response_version

    # ------------------------------------------------------------------ tools

    @tool
    def import_locate_request(
        self,
        ticket_id: str,
        ticket_version: int,
        request_type: Literal["NEW", "REVISION", "CANCELLATION"],
        excavator_id: str,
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
        submitted_at: str,
        remarks: Optional[str],
        status: Literal["SUBMITTED"],
    ) -> dict:
        """Register one version of a WasatchExcavating locate-request export; registration does not route.

        Args:
            ticket_id: Business identifier in LOC-YYYY-NNNN form, e.g. LOC-2026-0051. A new ticket_id must arrive as version 1 NEW.
            ticket_version: Positive integer; 1 for a new ticket_id, otherwise exactly one more than the version held.
            request_type: NEW for version 1; REVISION or CANCELLATION for later versions. CANCELLATION is terminal.
            excavator_id: Registered excavator member; only EXC-0017 (Wasatch Excavating LLC) is accepted.
            site_address: Free-text site address preserved verbatim.
            county: Must be the literal "Redstone County".
            work_type: WATER_LINE_REPAIR, FIBER_CONDUIT_INSTALL, GAS_SERVICE_REPLACEMENT, ROAD_REPAIR or OTHER.
            dig_start_date: Local America/Denver first work day as YYYY-MM-DD.
            dig_duration_days: Integer count of calendar days, at least 1.
            dig_area_description: Free-text description of the area to be marked.
            contact_name: Field contact name.
            contact_phone: Field contact phone number.
            submitted_at: ISO 8601 UTC submission instant; not later than the center's current time.
            remarks: Free text, or explicit null for no remark.
            status: Must be SUBMITTED.

        Returns:
            {"ticket": {...stored wire fields...}, "required_utilities": ["ELEC","GAS","WATER"]}. Refusals return {"success": false, "error": {...}} and change nothing.
        """
        if not isinstance(ticket_id, str) or _TICKET_ID_RE.fullmatch(ticket_id) is None:
            return _error("invalid_ticket_id", "ticket_id must match LOC-YYYY-NNNN, for example LOC-2026-0051.", "ticket_id")
        if not _is_int(ticket_version) or ticket_version < 1:
            return _error("invalid_ticket_version", "ticket_version must be a positive integer.", "ticket_version")
        if not isinstance(request_type, str) or request_type not in REQUEST_TYPES:
            return _error("invalid_request_type", "request_type must be NEW, REVISION or CANCELLATION.", "request_type")
        if not isinstance(excavator_id, str) or excavator_id not in self.config.excavators:
            return _error(
                "unregistered_excavator",
                "excavator_id must be a registered excavator member; EXC-0017 (Wasatch Excavating LLC) is the only one in scope.",
                "excavator_id",
            )
        if not isinstance(county, str) or county != "Redstone County":
            return _error("invalid_county", "county must be the literal Redstone County.", "county")
        if not isinstance(work_type, str) or work_type not in WORK_TYPES:
            return _error(
                "invalid_work_type",
                "work_type must be one of WATER_LINE_REPAIR, FIBER_CONDUIT_INSTALL, GAS_SERVICE_REPLACEMENT, ROAD_REPAIR or OTHER.",
                "work_type",
            )
        if not isinstance(status, str) or status != "SUBMITTED":
            return _error("invalid_status", "status must be SUBMITTED for a locate request.", "status")
        for field_name, value in (
            ("site_address", site_address),
            ("dig_area_description", dig_area_description),
            ("contact_name", contact_name),
            ("contact_phone", contact_phone),
        ):
            if not _is_text(value):
                return _error("missing_content", f"{field_name} is required and must be non-empty text.", field_name)
        if remarks is not None and not isinstance(remarks, str):
            return _error("invalid_remarks", "remarks must be a string or explicit null.", "remarks")
        try:
            start = _parse_local_date(dig_start_date, "dig_start_date")
        except ValueError as exc:
            return _error("invalid_dig_start_date", str(exc), "dig_start_date")
        if not _is_int(dig_duration_days) or dig_duration_days < 1:
            return _error(
                "invalid_dig_duration_days", "dig_duration_days must be an integer count of calendar days, at least 1.", "dig_duration_days"
            )
        try:
            submitted = _parse_utc(submitted_at)
        except ValueError as exc:
            return _error("invalid_submitted_at", str(exc), "submitted_at")
        if submitted > self._now():
            return _error(
                "invalid_submitted_at",
                f"submitted_at ({submitted_at}) cannot be later than the center's current time ({self.config.current_time}).",
                "submitted_at",
            )

        existing = self._ticket_versions(ticket_id)
        predecessor = existing[-1] if existing else None
        if predecessor is None:
            if ticket_version != 1:
                return _error(
                    "version_gap", f"A new ticket_id must arrive as ticket_version 1; ticket {ticket_id} is not held.", "ticket_version"
                )
            if request_type != "NEW":
                return _error(
                    "invalid_request_type", "A new ticket_id must arrive as request_type NEW at version 1.", "request_type"
                )
        else:
            if predecessor.request_type == "CANCELLATION":
                return _error(
                    "ticket_cancelled",
                    f"Ticket {ticket_id} version {predecessor.ticket_version} is a terminal CANCELLATION; submit new work under a new ticket_id.",
                    "ticket_id",
                )
            if ticket_version < predecessor.ticket_version:
                return _error(
                    "stale_version",
                    f"ticket_version {ticket_version} is older than the held version {predecessor.ticket_version} for ticket {ticket_id}.",
                    "ticket_version",
                )
            if ticket_version == predecessor.ticket_version:
                return _error("duplicate_import", "The supplied ticket version is already held.", "ticket_version")
            if ticket_version > predecessor.ticket_version + 1:
                return _error(
                    "version_gap",
                    f"Ticket {ticket_id} requires ticket_version {predecessor.ticket_version + 1} next; {ticket_version} would skip a version.",
                    "ticket_version",
                )
            if request_type not in ("REVISION", "CANCELLATION"):
                return _error(
                    "invalid_request_type",
                    f"Ticket {ticket_id} version {ticket_version} must be REVISION or CANCELLATION; only version 1 is NEW.",
                    "request_type",
                )
            if submitted < _sort_ts(predecessor.submitted_at):
                return _error(
                    "invalid_submitted_at",
                    f"submitted_at ({submitted_at}) cannot precede the predecessor version's submitted_at ({predecessor.submitted_at}).",
                    "submitted_at",
                )
            if request_type == "REVISION":
                changed = any(
                    (
                        site_address != predecessor.site_address,
                        work_type != predecessor.work_type,
                        start.isoformat() != predecessor.dig_start_date,
                        dig_duration_days != predecessor.dig_duration_days,
                        dig_area_description != predecessor.dig_area_description,
                        contact_name != predecessor.contact_name,
                        contact_phone != predecessor.contact_phone,
                        remarks != predecessor.remarks,
                    )
                )
                if not changed:
                    return _error(
                        "no_change",
                        "A REVISION must change at least one of site_address, work_type, dig_start_date, dig_duration_days, dig_area_description, contact_name, contact_phone or remarks.",
                        "request_type",
                    )

        try:
            record = LocateTicket(
                ticket_id=ticket_id,
                ticket_version=ticket_version,
                request_type=request_type,
                excavator_id=excavator_id,
                site_address=site_address,
                county=county,
                work_type=work_type,
                dig_start_date=start.isoformat(),
                dig_duration_days=dig_duration_days,
                dig_area_description=dig_area_description,
                contact_name=contact_name,
                contact_phone=contact_phone,
                submitted_at=submitted_at,
                remarks=remarks,
                status=status,
            )
        except ValidationError as exc:
            return _error("invalid_request", exc.errors()[0].get("msg", "The locate request is invalid."), "ticket")

        key = _ticket_key(ticket_id, ticket_version)
        candidate = self._clone()
        candidate.tickets[key] = record
        self._install(candidate)
        return {
            "ticket": _ticket_payload(self.config.tickets[key]),
            "required_utilities": list(REQUIRED_UTILITIES),
        }

    @tool
    def export_locate_notification(
        self,
        ticket_id: str,
        ticket_version: int,
        utility_code: Literal["ELEC", "GAS", "WATER"],
    ) -> dict:
        """Issue the next versioned notification for one member utility from the current ticket version.

        Args:
            ticket_id: Business identifier of the registered ticket, LOC-YYYY-NNNN.
            ticket_version: The current highest ticket version to route; the version must be the highest held.
            utility_code: Routing destination: ELEC, GAS or WATER.

        Returns:
            The notification wire object (notification_id, notification_version, ticket snapshot, issued_at, must_be_located_by, priority, remarks, status). Refusals return {"success": false, "error": {...}} and change nothing.
        """
        if not isinstance(ticket_id, str) or _TICKET_ID_RE.fullmatch(ticket_id) is None:
            return _error("invalid_ticket_id", "ticket_id must match LOC-YYYY-NNNN, for example LOC-2026-0042.", "ticket_id")
        if not _is_int(ticket_version) or ticket_version < 1:
            return _error("invalid_ticket_version", "ticket_version must be a positive integer.", "ticket_version")
        if not isinstance(utility_code, str) or utility_code not in REQUIRED_UTILITIES:
            return _error(
                "invalid_utility_code", "utility_code must be one of the member utilities ELEC, GAS or WATER.", "utility_code"
            )
        current = self._current_ticket(ticket_id)
        if current is None:
            return _error("ticket_not_found", f"No ticket exists for ticket_id {ticket_id}.", "ticket_id")
        if ticket_version > current.ticket_version:
            return _error(
                "ticket_not_found",
                f"Ticket {ticket_id} has no version {ticket_version}; the current version is {current.ticket_version}.",
                "ticket_version",
            )
        if ticket_version < current.ticket_version:
            return _error(
                "stale_version",
                f"Ticket {ticket_id} version {ticket_version} is superseded by version {current.ticket_version}; only the current version can be routed.",
                "ticket_version",
            )
        notification_id = _notification_id(current.ticket_id, utility_code)
        existing = self._notification_versions(notification_id)
        if any(n.ticket_version == current.ticket_version for n in existing):
            return _error(
                "duplicate_notification",
                f"Ticket {ticket_id} version {current.ticket_version} is already routed to {utility_code} as {notification_id}.",
                "ticket_version",
            )
        next_version = (max(n.notification_version for n in existing) + 1) if existing else 1
        try:
            record = LocateNotification(
                notification_id=notification_id,
                notification_version=next_version,
                ticket_id=current.ticket_id,
                ticket_version=current.ticket_version,
                request_type=current.request_type,
                utility_code=utility_code,
                site_address=current.site_address,
                county=current.county,
                work_type=current.work_type,
                dig_start_date=current.dig_start_date,
                dig_duration_days=current.dig_duration_days,
                dig_area_description=current.dig_area_description,
                contact_name=current.contact_name,
                contact_phone=current.contact_phone,
                issued_at=_format_utc(self._now()),
                must_be_located_by=_must_be_located_by(_parse_local_date(current.dig_start_date, "dig_start_date")).isoformat(),
                priority="NORMAL",
                remarks=current.remarks,
                status="CANCELLED" if current.request_type == "CANCELLATION" else "SENT",
            )
        except (ValidationError, ValueError) as exc:
            message = (
                exc.errors()[0].get("msg", "The notification could not be built.")
                if isinstance(exc, ValidationError)
                else str(exc)
            )
            return _error("invalid_notification", message, "notification")

        key = _notification_key(notification_id, next_version)
        candidate = self._clone()
        candidate.notifications[key] = record
        self._install(candidate)
        return _notification_payload(self.config.notifications[key])

    @tool
    def import_positive_response(
        self,
        response_id: str,
        response_version: int,
        notification_id: str,
        notification_version: int,
        ticket_id: str,
        ticket_version: int,
        utility_code: Literal["ELEC", "GAS", "WATER"],
        status: Literal["MARKED", "NO_CONFLICT", "DELAYED", "NOT_MARKED", "CANCELLED"],
        completed_at: Optional[str],
        expected_completion_date: Optional[str],
        marked_by: Optional[str],
        remarks: Optional[str],
        responded_at: str,
    ) -> dict:
        """Receive a utility's versioned positive response for one notification version and preserve it verbatim.

        Args:
            response_id: Business identifier in RSP-YYYY-NNNN-UTIL form derived from the ticket and utility, e.g. RSP-2026-0042-ELEC.
            response_version: Positive integer; 1 for a new response_id, otherwise exactly one more than the version held.
            notification_id: Notification being answered, as returned by export_locate_notification.
            notification_version: Exact notification version the utility acted on.
            ticket_id: Ticket identifier copied from that notification, LOC-YYYY-NNNN.
            ticket_version: Exact ticket version the notification carried.
            utility_code: ELEC, GAS or WATER; must match the notification.
            status: MARKED, NO_CONFLICT, DELAYED, NOT_MARKED or CANCELLED.
            completed_at: ISO 8601 UTC completion time; required except for DELAYED and CANCELLED, where it must be null.
            expected_completion_date: YYYY-MM-DD, required for DELAYED and null otherwise.
            marked_by: Marker identity, required for MARKED and null for every other status.
            remarks: Free text or explicit null.
            responded_at: ISO 8601 UTC posting instant; at or after the notification issued_at and not later than the center's current time.

        Returns:
            {"response": {...stored wire fields...}, "is_current_response": bool}, where the flag is true only for the highest version against the current notification and ticket version. Refusals change nothing.
        """
        if not isinstance(response_id, str) or _RESPONSE_ID_RE.fullmatch(response_id) is None:
            return _error(
                "invalid_response_id", "response_id must match RSP-YYYY-NNNN-UTIL, for example RSP-2026-0042-ELEC.", "response_id"
            )
        if not _is_int(response_version) or response_version < 1:
            return _error("invalid_response_version", "response_version must be a positive integer.", "response_version")
        if not isinstance(notification_id, str) or _NOTIFICATION_ID_RE.fullmatch(notification_id) is None:
            return _error(
                "invalid_notification_id", "notification_id must match NTF-YYYY-NNNN-UTIL, for example NTF-2026-0042-ELEC.", "notification_id"
            )
        if not _is_int(notification_version) or notification_version < 1:
            return _error("invalid_notification_version", "notification_version must be a positive integer.", "notification_version")
        if not isinstance(ticket_id, str) or _TICKET_ID_RE.fullmatch(ticket_id) is None:
            return _error("invalid_ticket_id", "ticket_id must match LOC-YYYY-NNNN, for example LOC-2026-0042.", "ticket_id")
        if not _is_int(ticket_version) or ticket_version < 1:
            return _error("invalid_ticket_version", "ticket_version must be a positive integer.", "ticket_version")
        if not isinstance(utility_code, str) or utility_code not in REQUIRED_UTILITIES:
            return _error(
                "invalid_utility_code", "utility_code must be one of the member utilities ELEC, GAS or WATER.", "utility_code"
            )
        if not isinstance(status, str) or status not in RESPONSE_STATUSES:
            return _error(
                "invalid_status", "status must be MARKED, NO_CONFLICT, DELAYED, NOT_MARKED or CANCELLED.", "status"
            )
        for field_name, value in (
            ("completed_at", completed_at),
            ("expected_completion_date", expected_completion_date),
            ("marked_by", marked_by),
            ("remarks", remarks),
        ):
            if value is not None and not isinstance(value, str):
                return _error(f"invalid_{field_name}", f"{field_name} must be a string or explicit null.", field_name)

        notification = self.config.notifications.get(_notification_key(notification_id, notification_version))
        if notification is None:
            return _error(
                "notification_not_found",
                f"No notification {notification_id} version {notification_version} is held by the center.",
                "notification_id",
            )
        if utility_code != notification.utility_code:
            return _error(
                "notification_mismatch",
                f"Notification {notification_id} version {notification_version} was routed to {notification.utility_code}, not {utility_code}.",
                "utility_code",
            )
        if ticket_id != notification.ticket_id or ticket_version != notification.ticket_version:
            return _error(
                "notification_mismatch",
                f"Notification {notification_id} version {notification_version} addresses ticket {notification.ticket_id} version {notification.ticket_version}.",
                "ticket_version",
            )
        expected_response_id = _response_id(notification.ticket_id, notification.utility_code)
        if response_id != expected_response_id:
            return _error(
                "invalid_response_id",
                f"response_id must be {expected_response_id} for ticket {notification.ticket_id} and utility {notification.utility_code}.",
                "response_id",
            )

        held = self._response_versions(response_id)
        if held:
            highest = held[-1].response_version
            if response_version < highest:
                return _error(
                    "stale_version",
                    f"response_version {response_version} is older than the held version {highest} for {response_id}.",
                    "response_version",
                )
            if response_version == highest:
                return _error("duplicate_import", "The supplied response version is already held.", "response_version")
            if response_version > highest + 1:
                return _error(
                    "version_gap",
                    f"{response_id} requires response_version {highest + 1} next; {response_version} would skip a version.",
                    "response_version",
                )
        elif response_version != 1:
            return _error(
                "version_gap", f"A new response_id must arrive as response_version 1; {response_id} is not held.", "response_version"
            )

        if status == "MARKED":
            if not _is_text(marked_by):
                return _error("invalid_marked_by", "marked_by is required when status is MARKED.", "marked_by")
            if completed_at is None:
                return _error("invalid_completed_at", "completed_at is required when status is MARKED.", "completed_at")
            if expected_completion_date is not None:
                return _error(
                    "invalid_expected_completion_date", "expected_completion_date must be null unless status is DELAYED.", "expected_completion_date"
                )
        elif status in ("NO_CONFLICT", "NOT_MARKED"):
            if marked_by is not None:
                return _error("invalid_marked_by", f"marked_by must be null when status is {status}.", "marked_by")
            if completed_at is None:
                return _error("invalid_completed_at", f"completed_at is required when status is {status}.", "completed_at")
            if expected_completion_date is not None:
                return _error(
                    "invalid_expected_completion_date", "expected_completion_date must be null unless status is DELAYED.", "expected_completion_date"
                )
        elif status == "DELAYED":
            if marked_by is not None:
                return _error("invalid_marked_by", "marked_by must be null when status is DELAYED.", "marked_by")
            if completed_at is not None:
                return _error("invalid_completed_at", "completed_at must be null when status is DELAYED.", "completed_at")
            if expected_completion_date is None:
                return _error(
                    "invalid_expected_completion_date", "expected_completion_date is required when status is DELAYED.", "expected_completion_date"
                )
        else:  # CANCELLED
            if marked_by is not None or completed_at is not None or expected_completion_date is not None:
                return _error(
                    "invalid_status_fields",
                    "marked_by, completed_at and expected_completion_date must all be null when status is CANCELLED.",
                    "status",
                )

        try:
            issued = _parse_utc(notification.issued_at)
        except ValueError as exc:
            return _error("invalid_notification", str(exc), "notification_id")
        try:
            responded = _parse_utc(responded_at)
        except ValueError as exc:
            return _error("invalid_responded_at", str(exc), "responded_at")
        if responded < issued:
            return _error(
                "invalid_responded_at",
                f"responded_at ({responded_at}) cannot precede the notification issued_at ({notification.issued_at}).",
                "responded_at",
            )
        if responded > self._now():
            return _error(
                "invalid_responded_at",
                f"responded_at ({responded_at}) cannot be later than the center's current time ({self.config.current_time}).",
                "responded_at",
            )
        if completed_at is not None:
            try:
                completed = _parse_utc(completed_at)
            except ValueError as exc:
                return _error("invalid_completed_at", str(exc), "completed_at")
            if completed < issued or completed > responded:
                return _error(
                    "invalid_completed_at",
                    f"completed_at ({completed_at}) must fall between the notification issued_at ({notification.issued_at}) and responded_at ({responded_at}).",
                    "completed_at",
                )
        if expected_completion_date is not None:
            try:
                _parse_local_date(expected_completion_date, "expected_completion_date")
            except ValueError as exc:
                return _error("invalid_expected_completion_date", str(exc), "expected_completion_date")

        try:
            record = PositiveResponse(
                response_id=response_id,
                response_version=response_version,
                notification_id=notification_id,
                notification_version=notification_version,
                ticket_id=ticket_id,
                ticket_version=ticket_version,
                utility_code=utility_code,
                status=status,
                completed_at=completed_at,
                expected_completion_date=expected_completion_date,
                marked_by=marked_by,
                remarks=remarks,
                responded_at=responded_at,
            )
        except ValidationError as exc:
            return _error("invalid_response", exc.errors()[0].get("msg", "The positive response is invalid."), "response")

        key = _response_key(response_id, response_version)
        candidate = self._clone()
        candidate.responses[key] = record
        self._install(candidate)
        stored = self.config.responses[key]
        return {"response": _response_payload(stored), "is_current_response": self._is_current_response(stored)}

    @tool
    def export_ticket_status(self, ticket_id: str) -> dict:
        """Compile and publish an immutable point-in-time ticket status snapshot for the excavator.

        Args:
            ticket_id: Business identifier of the registered ticket, LOC-YYYY-NNNN; the current highest ticket version is used.

        Returns:
            The published snapshot: ticket_id, ticket_version, status, as_of, required_utilities and the current per-utility responses entries. Refusals return {"success": false, "error": {...}} and change nothing.
        """
        if not isinstance(ticket_id, str) or _TICKET_ID_RE.fullmatch(ticket_id) is None:
            return _error("invalid_ticket_id", "ticket_id must match LOC-YYYY-NNNN, for example LOC-2026-0042.", "ticket_id")
        current = self._current_ticket(ticket_id)
        if current is None:
            return _error("ticket_not_found", f"No ticket exists for ticket_id {ticket_id}.", "ticket_id")
        now = self._now()

        per_utility: Dict[str, tuple] = {}
        for code in REQUIRED_UTILITIES:
            notification = self._current_notification(_notification_id(current.ticket_id, code))
            if notification is not None and notification.ticket_version != current.ticket_version:
                notification = None
            response = None
            if notification is not None:
                response = self._current_response_for(current.ticket_id, code, notification)
            per_utility[code] = (notification, response)

        try:
            window_end = _work_window_end(current.dig_start_date, current.dig_duration_days)
        except ValueError as exc:
            return _error("invalid_ticket", str(exc), "dig_start_date")
        if current.request_type == "CANCELLATION":
            status = "CANCELLED"
        elif _local_date(now) > window_end:
            status = "EXPIRED"
        elif not any(per_utility[code][0] is not None for code in REQUIRED_UTILITIES):
            status = "RECEIVED"
        elif all(
            per_utility[code][0] is not None
            and per_utility[code][0].status == "SENT"
            and per_utility[code][1] is not None
            and per_utility[code][1].status in ("MARKED", "NO_CONFLICT")
            for code in REQUIRED_UTILITIES
        ):
            status = "RESPONSES_COMPLETE"
        else:
            status = "PENDING_RESPONSES"

        entries: List[TicketStatusResponseEntry] = []
        for code in REQUIRED_UTILITIES:
            notification, response = per_utility[code]
            if notification is None or response is None:
                continue
            entries.append(
                TicketStatusResponseEntry(
                    notification_id=notification.notification_id,
                    notification_version=notification.notification_version,
                    utility_code=code,
                    response_version=response.response_version,
                    status=response.status,
                    completed_at=response.completed_at,
                    expected_completion_date=response.expected_completion_date,
                )
            )

        try:
            snapshot = TicketStatusSnapshot(
                ticket_id=current.ticket_id,
                ticket_version=current.ticket_version,
                status=status,
                as_of=_format_utc(now),
                required_utilities=list(REQUIRED_UTILITIES),
                responses=entries,
            )
        except ValidationError as exc:
            return _error("invalid_snapshot", exc.errors()[0].get("msg", "The snapshot could not be built."), "ticket_status")

        existing = [k for k, s in self.config.ticket_status_snapshots.items() if s.ticket_id == ticket_id]
        key = f"{ticket_id}#snap{len(existing) + 1}"
        candidate = self._clone()
        candidate.ticket_status_snapshots[key] = snapshot
        self._install(candidate)
        return _snapshot_payload(self.config.ticket_status_snapshots[key])

    @tool
    def get_locate_ticket(self, ticket_id: str, ticket_version: Optional[int] = None) -> dict:
        """Read one ticket's received, routed and answered history by business ID, with currentness flags.

        Args:
            ticket_id: Business identifier to read, LOC-YYYY-NNNN.
            ticket_version: Optional version filter; when omitted every version and all related records are returned.

        Returns:
            {"ticket_id", "tickets", "notifications", "responses", "status_snapshots"}; each notification carries is_current_notification and each response is_current_response. Unknown ticket_id returns {"success": false, "error": {...}}.
        """
        if not isinstance(ticket_id, str) or _TICKET_ID_RE.fullmatch(ticket_id) is None:
            return _error("invalid_ticket_id", "ticket_id must match LOC-YYYY-NNNN, for example LOC-2026-0042.", "ticket_id")
        if ticket_version is not None and (not _is_int(ticket_version) or ticket_version < 1):
            return _error("invalid_ticket_version", "ticket_version must be a positive integer when supplied.", "ticket_version")
        tickets = self._ticket_versions(ticket_id)
        if not tickets:
            return _error("ticket_not_found", f"No ticket exists for ticket_id {ticket_id}.", "ticket_id")
        current_ticket_version = tickets[-1].ticket_version
        if ticket_version is not None:
            tickets = [t for t in tickets if t.ticket_version == ticket_version]

        notifications = [
            n
            for n in self.config.notifications.values()
            if n.ticket_id == ticket_id and (ticket_version is None or n.ticket_version == ticket_version)
        ]
        notifications.sort(key=lambda n: (REQUIRED_UTILITIES.index(n.utility_code), n.notification_version))

        responses = [
            r
            for r in self.config.responses.values()
            if r.ticket_id == ticket_id and (ticket_version is None or r.ticket_version == ticket_version)
        ]
        responses.sort(
            key=lambda r: (REQUIRED_UTILITIES.index(r.utility_code), r.notification_version, r.response_version)
        )

        snapshots = [
            (key, s)
            for key, s in self.config.ticket_status_snapshots.items()
            if s.ticket_id == ticket_id and (ticket_version is None or s.ticket_version == ticket_version)
        ]
        snapshots.sort(key=lambda item: (_sort_ts(item[1].as_of), _snapshot_sequence(item[0])))

        return {
            "ticket_id": ticket_id,
            "tickets": [_ticket_payload(t) for t in tickets],
            "notifications": [
                _notification_payload(
                    n,
                    is_current=(
                        n.ticket_version == current_ticket_version
                        and self._current_notification(n.notification_id) is not None
                        and self._current_notification(n.notification_id).notification_version == n.notification_version
                    ),
                )
                for n in notifications
            ],
            "responses": [_response_payload(r, is_current=self._is_current_response(r)) for r in responses],
            "status_snapshots": [_snapshot_payload(s) for _, s in snapshots],
        }

    @tool
    def list_locate_tickets(self, excavator_id: Optional[str] = None) -> dict:
        """List the current version of every registered ticket, ordered by submission time.

        Args:
            excavator_id: Optional author filter; EXC-0017 (Wasatch Excavating LLC) is the only registered excavator in scope.

        Returns:
            {"tickets": [...]} with one entry per ticket_id carrying its current ticket version's wire fields, ordered by submitted_at then ticket_id. An unregistered filter returns {"success": false, "error": {...}}.
        """
        if excavator_id is not None:
            if not isinstance(excavator_id, str) or excavator_id not in self.config.excavators:
                return _error(
                    "invalid_filter",
                    "The excavator filter is not a registered member; EXC-0017 (Wasatch Excavating LLC) is the only one in scope.",
                    "excavator_id",
                )
        current: Dict[str, LocateTicket] = {}
        for ticket in self.config.tickets.values():
            held = current.get(ticket.ticket_id)
            if held is None or ticket.ticket_version > held.ticket_version:
                current[ticket.ticket_id] = ticket
        rows = [t for t in current.values() if excavator_id is None or t.excavator_id == excavator_id]
        rows.sort(key=lambda t: (_sort_ts(t.submitted_at), t.ticket_id))
        return {"tickets": [_ticket_payload(t) for t in rows]}

    @tool
    def list_member_utilities(self) -> dict:
        """List the three member utilities that notifications are routed to and responses accepted from.

        Returns:
            {"utilities": [{"utility_code", "legal_name"}, ...]} in ELEC, GAS, WATER order. Returns {"success": false, "error": {...}} if the reference data is unavailable.
        """
        utilities = []
        for code in REQUIRED_UTILITIES:
            member = self.config.member_utilities.get(code)
            if member is not None:
                utilities.append({"utility_code": member.utility_code, "legal_name": member.legal_name})
        if len(utilities) != len(REQUIRED_UTILITIES):
            return _error("unavailable", "Member utility reference data is unavailable.", "utilities")
        return {"utilities": utilities}


TOOL_CLASS = RedstoneOneCall
