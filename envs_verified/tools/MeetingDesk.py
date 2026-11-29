"""MeetingDesk environment for the Ridgeline Project Office team lead."""

import functools
from datetime import datetime, time, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

MeetingKind = Literal["STEERING", "SPRINT_PLANNING_REVIEW", "RE_BASELINE", "OTHER"]
MeetingStatus = Literal["confirmed", "tentative", "cancelled"]
InvitationRole = Literal["ORGANIZER", "REQUIRED", "OPTIONAL"]
ResponseCode = Literal["needsAction", "accepted", "tentative", "declined"]
DecisionState = Literal["APPROVED", "SUSPENDED", "WITHDRAWN"]
CitationKind = Literal["TASK", "DECISION", "DOCUMENT", "WIKI_PAGE"]
AttendanceCode = Literal["attended", "absent", "excused"]
InvitationStatus = Literal["sent", "withdrawn"]
MinutesStatus = Literal["draft", "issued", "superseded", "withdrawn"]
SeriesStatus = Literal["active", "retired"]

MEETING_KINDS = ["STEERING", "SPRINT_PLANNING_REVIEW", "RE_BASELINE", "OTHER"]
MEETING_STATUSES = ["confirmed", "tentative", "cancelled"]
INVITATION_ROLES = ["ORGANIZER", "REQUIRED", "OPTIONAL"]
RESPONSE_CODES = ["needsAction", "accepted", "tentative", "declined"]
DECISION_STATES = ["APPROVED", "SUSPENDED", "WITHDRAWN"]
CITATION_KINDS = ["TASK", "DECISION", "DOCUMENT", "WIKI_PAGE"]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
OFFICE_START = "08:30"
OFFICE_END = "17:30"
LOCAL_DATE_FORMAT = "%Y-%m-%d"

CitationDict = Dict[str, Union[str, int, None]]
AgendaItemDict = Dict[str, Union[str, int, None, List[CitationDict]]]


class _Refusal(Exception):
    """Internal signal carrying the native error envelope."""

    def __init__(self, code: int, status: str, message: str, field: str = "", reason: str = ""):
        super().__init__(message)
        self.code = code
        self.status = status
        self.message = message
        self.field = field
        self.reason = reason or {400: "invalid", 404: "notFound", 409: "failedPrecondition"}.get(code, "invalid")

    def payload(self) -> dict:
        return {
            "error": {
                "code": self.code,
                "status": self.status,
                "message": self.message,
                "errors": [{"reason": self.reason, "field": self.field, "message": self.message}],
            }
        }


# ----------------------------------------------------------------------------
# State models
# ----------------------------------------------------------------------------


def _envelope(func):
    """Return the native error envelope instead of raising a refusal to the caller."""

    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except _Refusal as exc:
            return exc.payload()
        except ValidationError as exc:
            first = exc.errors()[0]
            field = ".".join(str(part) for part in first.get("loc", ()))
            return _Refusal(400, "INVALID_ARGUMENT", f"Invalid value for {field or 'input'}: "
                             f"{first.get('msg', 'validation failed')}", field).payload()

    return wrapper


class OfficeHours(BaseModel):
    start: str = OFFICE_START
    end: str = OFFICE_END
    days: List[str] = Field(default_factory=lambda: list(WEEKDAYS))


class DeskContext(BaseModel):
    office_name: str = "Ridgeline Project Office"
    time_zone: str = "America/Denver"
    office_hours: OfficeHours = Field(default_factory=OfficeHours)
    operator_contact_id: str = "CT-001"
    calendar_id: str = "office-calendar"
    meeting_reference_prefix: str = "MTG-"
    next_meeting_number: int = 119


class Room(BaseModel):
    code: str
    name: str
    seats: Optional[int] = None
    is_virtual: bool = False


class Contact(BaseModel):
    contact_id: str
    display_name: str
    email: str
    organization: str
    is_external: bool = False
    role_label: str


class SeriesAttendee(BaseModel):
    contact_id: str
    role: Literal["REQUIRED", "OPTIONAL"] = "REQUIRED"


class MeetingSeries(BaseModel):
    series_id: str
    name: str
    engagement_code: str
    kind: MeetingKind
    recurrence: str
    default_duration_minutes: int = 60
    default_location: str = "VIRTUAL"
    attendee_template: List[SeriesAttendee] = Field(default_factory=list)
    owner_contact_id: str = "CT-001"
    status: SeriesStatus = "active"


class Citation(BaseModel):
    reference_kind: CitationKind
    reference: str
    version: Optional[int] = None


class ProposedTime(BaseModel):
    local_date: str
    start_time: str
    end_time: str
    time_zone: str = "America/Denver"


class ResponseEntry(BaseModel):
    response: ResponseCode
    responded_at: Optional[str] = None
    response_comment: Optional[str] = None
    proposed_new_time: Optional[ProposedTime] = None
    correction_reason: Optional[str] = None


class Invitation(BaseModel):
    invitation_id: str
    meeting_reference: str
    contact_id: str
    role: InvitationRole
    response: ResponseCode = "needsAction"
    responded_at: Optional[str] = None
    response_comment: Optional[str] = None
    proposed_new_time: Optional[ProposedTime] = None
    invitation_status: InvitationStatus = "sent"
    invited_at: str
    withdrawn_at: Optional[str] = None
    withdrawal_reason: Optional[str] = None
    revision: int = 1
    response_history: List[ResponseEntry] = Field(default_factory=list)


class AgendaSnapshot(BaseModel):
    title: Optional[str] = None
    presenter_contact_id: Optional[str] = None
    citations: Optional[List[Citation]] = None


class AgendaHistoryEntry(BaseModel):
    changed_at: str
    changed_by_contact_id: str
    change: str
    before: Optional[AgendaSnapshot] = None
    after: Optional[AgendaSnapshot] = None
    reason: Optional[str] = None


class AgendaItem(BaseModel):
    item_id: str
    meeting_reference: str
    position: int
    title: str
    presenter_contact_id: Optional[str] = None
    citations: List[Citation] = Field(default_factory=list)
    status: Literal["active", "withdrawn"] = "active"
    withdrawn_reason: Optional[str] = None
    history: List[AgendaHistoryEntry] = Field(default_factory=list)


class MeetingSnapshot(BaseModel):
    summary: Optional[str] = None
    description: Optional[str] = None
    kind: Optional[str] = None
    engagement_code: Optional[str] = None
    location: Optional[str] = None
    series_id: Optional[str] = None
    status: Optional[str] = None
    start_local_date: Optional[str] = None
    start_local_time: Optional[str] = None
    end_local_time: Optional[str] = None
    start_utc: Optional[str] = None
    end_utc: Optional[str] = None
    minutes_version: Optional[int] = None


class MeetingHistoryEntry(BaseModel):
    sequence: int
    changed_at: str
    changed_by_contact_id: str
    change: str
    before: Optional[MeetingSnapshot] = None
    after: Optional[MeetingSnapshot] = None
    reason: Optional[str] = None


class AttendanceLine(BaseModel):
    contact_id: str
    attendance: AttendanceCode
    joined_at: Optional[str] = None


class DecisionLine(BaseModel):
    decision_reference: str
    summary: str
    state: DecisionState


class ActionItem(BaseModel):
    description: str
    owner_contact_id: str
    due_date: str
    task_key: Optional[str] = None


class MinutesRecord(BaseModel):
    meeting_reference: str
    version: int
    status: MinutesStatus = "draft"
    held: bool = True
    attendance: List[AttendanceLine] = Field(default_factory=list)
    discussion: str = ""
    decisions: List[DecisionLine] = Field(default_factory=list)
    action_items: List[ActionItem] = Field(default_factory=list)
    correction_reason: Optional[str] = None
    issued_at: Optional[str] = None
    issued_by_contact_id: Optional[str] = None
    supersedes_version: Optional[int] = None
    superseded_by_version: Optional[int] = None
    withdrawal_reason: Optional[str] = None


class Meeting(BaseModel):
    meeting_reference: str
    series_id: Optional[str] = None
    kind: MeetingKind
    engagement_code: str
    summary: str
    description: Optional[str] = None
    start_local_date: str
    start_local_time: str
    end_local_time: str
    time_zone: str = "America/Denver"
    start_utc: str
    end_utc: str
    location: str
    organizer_contact_id: str
    status: MeetingStatus = "confirmed"
    sequence: int = 0
    created_at: str
    updated_at: str
    cancelled_at: Optional[str] = None
    cancellation_reason: Optional[str] = None
    history: List[MeetingHistoryEntry] = Field(default_factory=list)
    agenda_items: List[AgendaItem] = Field(default_factory=list)
    invitations: List[Invitation] = Field(default_factory=list)
    minutes: List[MinutesRecord] = Field(default_factory=list)


class DecisionStandingHistory(BaseModel):
    state: DecisionState
    effective_date: str
    source_meeting_reference: str
    note: Optional[str] = None
    recorded_at: str


class DecisionStandingMirror(BaseModel):
    decision_reference: str
    state: DecisionState
    effective_date: str
    source_meeting_reference: str
    note: Optional[str] = None
    recorded_at: str
    history: List[DecisionStandingHistory] = Field(default_factory=list)


# ----------------------------------------------------------------------------
# Opening fixtures
# ----------------------------------------------------------------------------


def _fixture_rooms() -> Dict[str, Room]:
    rows = [
        Room(code="CANYON", name="Canyon Room", seats=10, is_virtual=False),
        Room(code="POUDRE", name="Poudre Room", seats=6, is_virtual=False),
        Room(code="VIRTUAL", name="Video bridge", seats=None, is_virtual=True),
    ]
    return {row.code: row for row in rows}


def _fixture_contacts() -> Dict[str, Contact]:
    rows = [
        Contact(contact_id="CT-001", display_name="Priya Raman", email="priya.raman@ridgeline.example",
                organization="Ridgeline Project Office", is_external=False, role_label="team lead"),
        Contact(contact_id="CT-002", display_name="Nia Okafor", email="nia.okafor@ridgeline.example",
                organization="Ridgeline Project Office", is_external=False, role_label="delivery coordinator"),
        Contact(contact_id="CT-003", display_name="Dana Whitfield", email="dana.whitfield@ridgeline.example",
                organization="Ridgeline Project Office", is_external=False, role_label="documentation editor"),
        Contact(contact_id="CT-004", display_name="Marisol Vega", email="marisol.vega@ridgeline.example",
                organization="Ridgeline Project Office", is_external=False, role_label="correspondence coordinator"),
        Contact(contact_id="CT-005", display_name="Owen Baptiste", email="owen.baptiste@ridgeline.example",
                organization="Ridgeline Project Office", is_external=False, role_label="records clerk"),
        Contact(contact_id="CT-006", display_name="R. Sandoval", email="r.sandoval@tamarack.example",
                organization="Tamarack Utilities", is_external=True, role_label="client approver"),
        Contact(contact_id="CT-007", display_name="M. Alvarez", email="m.alvarez@tamarack.example",
                organization="Tamarack Utilities", is_external=True, role_label="client finance contact"),
    ]
    return {row.contact_id: row for row in rows}


def _fixture_series() -> Dict[str, MeetingSeries]:
    rows = [
        MeetingSeries(
            series_id="SER-001",
            name="Tamarack Utilities steering call",
            engagement_code="MP-2026",
            kind="STEERING",
            recurrence="RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=TH",
            default_duration_minutes=60,
            default_location="VIRTUAL",
            attendee_template=[
                SeriesAttendee(contact_id="CT-002", role="REQUIRED"),
                SeriesAttendee(contact_id="CT-003", role="REQUIRED"),
                SeriesAttendee(contact_id="CT-006", role="REQUIRED"),
            ],
            owner_contact_id="CT-001",
            status="active",
        ),
        MeetingSeries(
            series_id="SER-002",
            name="MP-2026 sprint review",
            engagement_code="MP-2026",
            kind="SPRINT_PLANNING_REVIEW",
            recurrence="RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=WE",
            default_duration_minutes=60,
            default_location="VIRTUAL",
            attendee_template=[
                SeriesAttendee(contact_id="CT-002", role="REQUIRED"),
                SeriesAttendee(contact_id="CT-006", role="REQUIRED"),
            ],
            owner_contact_id="CT-001",
            status="active",
        ),
    ]
    return {row.series_id: row for row in rows}


def _fixture_meetings() -> Dict[str, Meeting]:
    invited_at = "2026-07-13T16:00:00Z"
    invitations = [
        Invitation(invitation_id="INV-118-1", meeting_reference="MTG-118", contact_id="CT-001",
                   role="ORGANIZER", response="accepted", responded_at=invited_at,
                   invitation_status="sent", invited_at=invited_at),
        Invitation(invitation_id="INV-118-2", meeting_reference="MTG-118", contact_id="CT-002",
                   role="REQUIRED", response="accepted", responded_at="2026-07-13T17:10:00Z",
                   invitation_status="sent", invited_at=invited_at,
                   response_history=[ResponseEntry(response="accepted", responded_at="2026-07-13T17:10:00Z")]),
        Invitation(invitation_id="INV-118-3", meeting_reference="MTG-118", contact_id="CT-003",
                   role="REQUIRED", response="accepted", responded_at="2026-07-13T17:22:00Z",
                   invitation_status="sent", invited_at=invited_at,
                   response_history=[ResponseEntry(response="accepted", responded_at="2026-07-13T17:22:00Z")]),
        Invitation(invitation_id="INV-118-4", meeting_reference="MTG-118", contact_id="CT-006",
                   role="REQUIRED", response="accepted", responded_at="2026-07-14T15:05:00Z",
                   invitation_status="sent", invited_at=invited_at,
                   response_history=[ResponseEntry(response="accepted", responded_at="2026-07-14T15:05:00Z")]),
    ]
    agenda = [
        AgendaItem(item_id="AG-118-1", meeting_reference="MTG-118", position=1,
                   title="Meter data migration progress", presenter_contact_id="CT-002",
                   citations=[Citation(reference_kind="TASK", reference="MP-148")]),
        AgendaItem(item_id="AG-118-2", meeting_reference="MTG-118", position=2,
                   title="Confirm scope change TAM-SC-014 and decision D-7", presenter_contact_id="CT-001",
                   citations=[Citation(reference_kind="DECISION", reference="D-7")]),
    ]
    minutes = [
        MinutesRecord(
            meeting_reference="MTG-118",
            version=1,
            status="issued",
            held=True,
            attendance=[
                AttendanceLine(contact_id="CT-001", attendance="attended", joined_at="2026-07-16T20:00:00Z"),
                AttendanceLine(contact_id="CT-002", attendance="attended", joined_at="2026-07-16T20:01:00Z"),
                AttendanceLine(contact_id="CT-003", attendance="attended", joined_at="2026-07-16T20:02:00Z"),
                AttendanceLine(contact_id="CT-006", attendance="attended", joined_at="2026-07-16T20:00:00Z"),
            ],
            discussion=("Reviewed meter data migration progress and the client's scope-change letter "
                        "TAM-SC-014; agreed to move MP-148 to Sprint 12."),
            decisions=[
                DecisionLine(
                    decision_reference="D-7",
                    summary=("Move MP-148 to Sprint 12 with revised due date 2026-07-31; client approver "
                             "R. Sandoval; posted in #tamarack-meter-portal at 16:05 MDT"),
                    state="APPROVED",
                )
            ],
            action_items=[
                ActionItem(description="File signed scope-change letter TAM-SC-014 and update the decision log",
                           owner_contact_id="CT-002", due_date="2026-07-22", task_key="MP-148")
            ],
            issued_at="2026-07-16T22:10:00Z",
            issued_by_contact_id="CT-001",
        )
    ]
    meeting = Meeting(
        meeting_reference="MTG-118",
        series_id="SER-001",
        kind="STEERING",
        engagement_code="MP-2026",
        summary="Tamarack Utilities steering call",
        description="Scope change TAM-SC-014 / decision D-7",
        start_local_date="2026-07-16",
        start_local_time="14:00",
        end_local_time="15:00",
        time_zone="America/Denver",
        start_utc="2026-07-16T20:00:00Z",
        end_utc="2026-07-16T21:00:00Z",
        location="VIRTUAL",
        organizer_contact_id="CT-001",
        status="confirmed",
        sequence=0,
        created_at=invited_at,
        updated_at="2026-07-16T22:10:00Z",
        history=[
            MeetingHistoryEntry(
                sequence=0,
                changed_at=invited_at,
                changed_by_contact_id="CT-001",
                change="created",
                after=MeetingSnapshot(summary="Tamarack Utilities steering call", kind="STEERING",
                                      engagement_code="MP-2026", status="confirmed", location="VIRTUAL",
                                      series_id="SER-001", start_local_date="2026-07-16",
                                      start_local_time="14:00", end_local_time="15:00",
                                      start_utc="2026-07-16T20:00:00Z", end_utc="2026-07-16T21:00:00Z"),
            )
        ],
        agenda_items=agenda,
        invitations=invitations,
        minutes=minutes,
    )
    return {meeting.meeting_reference: meeting}


class MainModel(BaseModel):
    desk: DeskContext = Field(default_factory=DeskContext)
    rooms: Dict[str, Room] = Field(default_factory=_fixture_rooms)
    contacts: Dict[str, Contact] = Field(default_factory=_fixture_contacts)
    meeting_series: Dict[str, MeetingSeries] = Field(default_factory=_fixture_series)
    meetings: Dict[str, Meeting] = Field(default_factory=_fixture_meetings)
    decision_standings: Dict[str, DecisionStandingMirror] = Field(default_factory=dict)
    current_time: str = "2026-07-20T15:00:00+00:00"


DATABASE_SCHEMA = [
    OfficeHours,
    DeskContext,
    Room,
    Contact,
    SeriesAttendee,
    MeetingSeries,
    Citation,
    ProposedTime,
    ResponseEntry,
    Invitation,
    AgendaSnapshot,
    AgendaHistoryEntry,
    AgendaItem,
    MeetingSnapshot,
    MeetingHistoryEntry,
    AttendanceLine,
    DecisionLine,
    ActionItem,
    MinutesRecord,
    Meeting,
    DecisionStandingHistory,
    DecisionStandingMirror,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": ["/rooms", "/contacts", "/meeting_series", "/meetings", "/decision_standings"],
    "advance": ["/current_time"],
    "protected": [
        "/desk/office_name",
        "/desk/time_zone",
        "/desk/office_hours",
        "/desk/operator_contact_id",
        "/desk/calendar_id",
        "/desk/meeting_reference_prefix",
        "/meetings/*/meeting_reference",
        "/meetings/*/organizer_contact_id",
        "/meetings/*/minutes",
    ],
    "collections": {
        "/meetings": {"key": "meeting_reference"},
        "/decision_standings": {"key": "decision_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check for Seed/Advance edits."""
    meetings = after.get("meetings") or {}
    contacts = after.get("contacts") or {}
    series = after.get("meeting_series") or {}
    operator = (after.get("desk") or {}).get("operator_contact_id")

    for ref, row in meetings.items():
        if row.get("meeting_reference") != ref:
            raise ValueError(
                f"meeting /meetings/{ref}: meeting_reference must be {ref}, got {row.get('meeting_reference')!r}"
            )
        sid = row.get("series_id")
        if sid:
            linked = series.get(sid)
            if linked is None:
                raise ValueError(f"meeting {ref}: series_id {sid} is not a known meeting series")
            if linked.get("engagement_code") != row.get("engagement_code"):
                raise ValueError(
                    f"meeting {ref}: series {sid} belongs to engagement {linked.get('engagement_code')}, "
                    f"not {row.get('engagement_code')}"
                )
            if linked.get("kind") != row.get("kind"):
                raise ValueError(
                    f"meeting {ref}: series {sid} kind is {linked.get('kind')}, meeting kind is {row.get('kind')}"
                )
        org = row.get("organizer_contact_id")
        if org not in contacts:
            raise ValueError(f"meeting {ref}: organizer_contact_id {org} is not a known contact")
        if operator and org != operator:
            raise ValueError(f"meeting {ref}: organizer_contact_id must be the signed-in team lead {operator}")
        for inv in row.get("invitations") or []:
            if inv.get("contact_id") not in contacts:
                raise ValueError(
                    f"meeting {ref}: invitation {inv.get('invitation_id')} names unknown contact "
                    f"{inv.get('contact_id')}"
                )
        for item in row.get("agenda_items") or []:
            presenter = item.get("presenter_contact_id")
            if presenter and presenter not in contacts:
                raise ValueError(
                    f"meeting {ref}: agenda item {item.get('item_id')} presenter {presenter} is not a known contact"
                )
        for record in row.get("minutes") or []:
            for line in record.get("attendance") or []:
                if line.get("contact_id") not in contacts:
                    raise ValueError(
                        f"meeting {ref}: minutes v{record.get('version')} attendance names unknown contact "
                        f"{line.get('contact_id')}"
                    )
            for item in record.get("action_items") or []:
                if item.get("owner_contact_id") not in contacts:
                    raise ValueError(
                        f"meeting {ref}: minutes v{record.get('version')} action item owner "
                        f"{item.get('owner_contact_id')} is not a known contact"
                    )

    for ref, row in (after.get("decision_standings") or {}).items():
        if row.get("decision_reference") != ref:
            raise ValueError(
                f"decision /decision_standings/{ref}: decision_reference must be {ref}, "
                f"got {row.get('decision_reference')!r}"
            )
        if row.get("state") not in DECISION_STATES:
            raise ValueError(f"decision {ref}: state must be one of {', '.join(DECISION_STATES)}")
        source = row.get("source_meeting_reference")
        source_row = meetings.get(source)
        if source_row is None:
            raise ValueError(f"decision {ref}: source_meeting_reference {source} is not a known meeting")
        if source_row.get("kind") != "STEERING":
            raise ValueError(f"decision {ref}: source meeting {source} must be a STEERING meeting")


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock advance; no scheduled transition is time-driven on this desk."""
    state["current_time"] = new_time
    return state


class MeetingDesk:
    """Meeting desk of the Ridgeline Project Office team lead."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # internals
    # ------------------------------------------------------------------
    @staticmethod
    def _fail(code: int, status: str, message: str, field: str = ""):
        raise _Refusal(code, status, message, field)

    @staticmethod
    def _parse_utc(value: str) -> datetime:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)

    @staticmethod
    def _utc_str(value: datetime) -> str:
        return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _now(self) -> datetime:
        return self._parse_utc(self.config.current_time)

    def _now_iso(self) -> str:
        return self.config.current_time

    def _tz(self) -> ZoneInfo:
        return ZoneInfo(self.config.desk.time_zone)

    def _local(self, value: str) -> datetime:
        return self._parse_utc(value).astimezone(self._tz())

    def _date(self, value, field: str):
        if not isinstance(value, str):
            self._fail(400, "INVALID_ARGUMENT", f"{field} must be a YYYY-MM-DD string", field)
        try:
            parsed = datetime.strptime(value, LOCAL_DATE_FORMAT).date()
        except ValueError:
            self._fail(400, "INVALID_ARGUMENT", f"{field} must be a valid YYYY-MM-DD date, got {value!r}", field)
        if parsed.isoformat() != value:
            self._fail(400, "INVALID_ARGUMENT", f"{field} must be a valid YYYY-MM-DD date, got {value!r}", field)
        return parsed

    def _time(self, value, field: str):
        if not isinstance(value, str):
            self._fail(400, "INVALID_ARGUMENT", f"{field} must be an HH:MM string", field)
        try:
            parsed = datetime.strptime(value, "%H:%M").time()
        except ValueError:
            self._fail(400, "INVALID_ARGUMENT", f"{field} must be a valid HH:MM time, got {value!r}", field)
        if parsed.strftime("%H:%M") != value:
            self._fail(400, "INVALID_ARGUMENT", f"{field} must be a valid HH:MM time, got {value!r}", field)
        return parsed

    def _slot(self, local_date, start_time, end_time, prefix: str = ""):
        day = self._date(local_date, f"{prefix}local_date")
        start = self._time(start_time, f"{prefix}start_time")
        end = self._time(end_time, f"{prefix}end_time")
        if day.weekday() > 4:
            self._fail(400, "INVALID_ARGUMENT",
                       f"{prefix}local_date {local_date} is a {day.strftime('%A')}; meetings book Monday-Friday",
                       f"{prefix}local_date")
        if start < self._time(OFFICE_START, "office_hours.start") or end > self._time(OFFICE_END, "office_hours.end"):
            self._fail(400, "INVALID_ARGUMENT",
                       f"meeting times must fall inside office hours {OFFICE_START}-{OFFICE_END}",
                       f"{prefix}start_time")
        start_dt = datetime.combine(day, start, tzinfo=self._tz())
        end_dt = datetime.combine(day, end, tzinfo=self._tz())
        if end_dt - start_dt < timedelta(minutes=15):
            self._fail(400, "INVALID_ARGUMENT", "a meeting must last at least 15 minutes", f"{prefix}end_time")
        return day, start_dt.astimezone(timezone.utc), end_dt.astimezone(timezone.utc)

    def _room(self, location) -> Room:
        if not isinstance(location, str) or location not in self.config.rooms:
            self._fail(400, "INVALID_ARGUMENT",
                       f"Unknown location {location!r}; use a room code from get_desk_context", "location")
        return self.config.rooms[location]

    def _check_seats(self, location: str, count: int) -> None:
        room = self._room(location)
        if room.seats is not None and count > room.seats:
            self._fail(409, "FAILED_PRECONDITION",
                       f"Room {location} seats {room.seats} and the meeting would need {count} places",
                       "location")

    def _meeting(self, reference) -> Meeting:
        if not isinstance(reference, str) or not reference:
            self._fail(400, "INVALID_ARGUMENT", "meeting_reference must be a non-empty string", "meeting_reference")
        meeting = self.config.meetings.get(reference)
        if meeting is None:
            self._fail(404, "NOT_FOUND", f"No meeting with reference {reference}", "meeting_reference")
        return meeting

    def _open_meeting(self, reference) -> Meeting:
        meeting = self._meeting(reference)
        if meeting.status == "cancelled":
            self._fail(409, "FAILED_PRECONDITION",
                       f"Meeting {meeting.meeting_reference} is cancelled and cannot be changed; book a new meeting",
                       "meeting_reference")
        return meeting

    def _check_conflicts(self, start_utc: datetime, end_utc: datetime, location: str,
                         contact_ids: List[str], exclude_ref: Optional[str] = None,
                         field: str = "start_local_time") -> None:
        for row in sorted(self.config.meetings.values(), key=lambda m: m.meeting_reference):
            if row.status == "cancelled":
                continue
            if exclude_ref and row.meeting_reference == exclude_ref:
                continue
            if not (self._parse_utc(row.start_utc) < end_utc and self._parse_utc(row.end_utc) > start_utc):
                continue
            if row.organizer_contact_id == self.config.desk.operator_contact_id:
                self._fail(409, "FAILED_PRECONDITION",
                           f"The organizer is already booked in {row.meeting_reference} at that time", field)
            if location != "VIRTUAL" and row.location == location:
                self._fail(409, "FAILED_PRECONDITION",
                           f"Room {location} is already booked in {row.meeting_reference} at that time", "location")
            invited = [i.contact_id for i in row.invitations if i.invitation_status == "sent"]
            clash = [c for c in contact_ids if c in invited]
            if clash:
                self._fail(409, "FAILED_PRECONDITION",
                           f"Contact {clash[0]} is already in {row.meeting_reference} at that time", "guests")

    def _citations(self, raw, field: str = "citations") -> List[Citation]:
        if not isinstance(raw, list) or not raw:
            self._fail(400, "INVALID_ARGUMENT", f"{field} must be a non-empty list of citations", field)
        out: List[Citation] = []
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict):
                self._fail(400, "INVALID_ARGUMENT",
                           f"{field}[{index}] must be an object with reference_kind, reference and version", field)
            kind = entry.get("reference_kind")
            reference = entry.get("reference")
            version = entry.get("version")
            if kind not in CITATION_KINDS:
                self._fail(400, "INVALID_ARGUMENT",
                           f"{field}[{index}].reference_kind must be one of {', '.join(CITATION_KINDS)}",
                           f"{field}[{index}].reference_kind")
            if not isinstance(reference, str) or not reference:
                self._fail(400, "INVALID_ARGUMENT",
                           f"{field}[{index}].reference must be a non-empty string", f"{field}[{index}].reference")
            if kind == "WIKI_PAGE":
                if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                    self._fail(400, "INVALID_ARGUMENT", "A WIKI_PAGE citation requires a version",
                               f"{field}[{index}].version")
            elif version is not None:
                if not isinstance(version, int) or isinstance(version, bool) or version < 1:
                    self._fail(400, "INVALID_ARGUMENT",
                               f"{field}[{index}].version must be a positive integer or null",
                               f"{field}[{index}].version")
            out.append(Citation(reference_kind=kind, reference=reference, version=version))
        return out

    def _decision_gate(self, kind: str, citations: List[Citation], guests: List[str],
                       field: str = "kind", require_decision: bool = True) -> None:
        decisions = [c for c in citations if c.reference_kind == "DECISION"]
        if kind == "SPRINT_PLANNING_REVIEW":
            if not decisions:
                if require_decision:
                    self._fail(400, "INVALID_ARGUMENT",
                               "A SPRINT_PLANNING_REVIEW must cite at least one DECISION", field)
                return
            for citation in decisions:
                mirror = self.config.decision_standings.get(citation.reference)
                if mirror is None:
                    self._fail(409, "FAILED_PRECONDITION",
                               f"No mirrored standing for decision {citation.reference}; record it with "
                               f"record_decision_standing first", field)
                if mirror.state != "APPROVED":
                    self._fail(409, "FAILED_PRECONDITION",
                               f"A SPRINT_PLANNING_REVIEW requires an APPROVED decision; decision "
                               f"{citation.reference} is {mirror.state} — book a RE_BASELINE session instead",
                               field)
        elif kind == "RE_BASELINE":
            if not decisions and require_decision:
                self._fail(400, "INVALID_ARGUMENT",
                           "A RE_BASELINE session must cite the SUSPENDED or WITHDRAWN decision", field)
            for citation in decisions:
                mirror = self.config.decision_standings.get(citation.reference)
                if mirror is None:
                    self._fail(409, "FAILED_PRECONDITION",
                               f"No mirrored standing for decision {citation.reference}; record it with "
                               f"record_decision_standing first", field)
                if mirror.state == "APPROVED":
                    self._fail(409, "FAILED_PRECONDITION",
                               f"A RE_BASELINE session requires a SUSPENDED or WITHDRAWN decision; decision "
                               f"{citation.reference} is APPROVED", field)
            if not any(self.config.contacts[c].is_external for c in guests if c in self.config.contacts):
                self._fail(400, "INVALID_ARGUMENT",
                           "A RE_BASELINE session requires at least one external guest, such as the client "
                           "finance contact", "guests")

    def _guests(self, raw) -> List[tuple]:
        if not isinstance(raw, list) or not raw:
            self._fail(400, "INVALID_ARGUMENT",
                       "guests must be a non-empty list of {contact_id, role}", "guests")
        out = []
        seen: List[str] = []
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict):
                self._fail(400, "INVALID_ARGUMENT",
                           f"guests[{index}] must be an object with contact_id and role", "guests")
            contact_id = entry.get("contact_id")
            role = entry.get("role")
            if not isinstance(contact_id, str) or not contact_id:
                self._fail(400, "INVALID_ARGUMENT",
                           f"guests[{index}].contact_id must be a non-empty string", "guests")
            if contact_id not in self.config.contacts:
                self._fail(400, "INVALID_ARGUMENT",
                           f"Unknown contact_id {contact_id}; use a contact id from get_desk_context", "guests")
            if contact_id == self.config.desk.operator_contact_id:
                self._fail(400, "INVALID_ARGUMENT",
                           "The organizer is invited automatically and cannot be listed as a guest", "guests")
            if role not in ("REQUIRED", "OPTIONAL"):
                self._fail(400, "INVALID_ARGUMENT",
                           f"guests[{index}].role must be REQUIRED or OPTIONAL", f"guests[{index}].role")
            if contact_id in seen:
                self._fail(400, "INVALID_ARGUMENT", f"Contact {contact_id} appears twice in guests", "guests")
            seen.append(contact_id)
            out.append((contact_id, role))
        return out

    def _agenda_items(self, raw) -> List[dict]:
        if not isinstance(raw, list):
            self._fail(400, "INVALID_ARGUMENT", "agenda_items must be a list", "agenda_items")
        out = []
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict):
                self._fail(400, "INVALID_ARGUMENT", f"agenda_items[{index}] must be an object", "agenda_items")
            title = entry.get("title")
            if not isinstance(title, str) or not title.strip():
                self._fail(400, "INVALID_ARGUMENT",
                           f"agenda_items[{index}].title must be a non-empty string",
                           f"agenda_items[{index}].title")
            presenter = entry.get("presenter_contact_id")
            if presenter is not None:
                if not isinstance(presenter, str) or presenter not in self.config.contacts:
                    self._fail(400, "INVALID_ARGUMENT",
                               f"agenda_items[{index}].presenter_contact_id {presenter!r} is not a known contact",
                               f"agenda_items[{index}].presenter_contact_id")
            citations = self._citations(entry.get("citations"), f"agenda_items[{index}].citations")
            out.append({"title": title, "presenter": presenter, "citations": citations})
        return out

    def _hist(self, meeting: Meeting, change: str, before: Optional[MeetingSnapshot],
              after: Optional[MeetingSnapshot], reason: Optional[str] = None) -> None:
        meeting.sequence += 1
        meeting.updated_at = self._now_iso()
        meeting.history.append(MeetingHistoryEntry(
            sequence=meeting.sequence,
            changed_at=self._now_iso(),
            changed_by_contact_id=self.config.desk.operator_contact_id,
            change=change,
            before=before,
            after=after,
            reason=reason,
        ))

    def _snapshot(self, meeting: Meeting, keys: List[str]) -> MeetingSnapshot:
        data = {key: getattr(meeting, key) for key in keys}
        return MeetingSnapshot(**data)

    # ------------------------------------------------------------------
    # serializers
    # ------------------------------------------------------------------
    @staticmethod
    def _room_dict(room: Room) -> dict:
        return {"code": room.code, "name": room.name, "seats": room.seats, "is_virtual": room.is_virtual}

    @staticmethod
    def _contact_dict(contact: Contact) -> dict:
        return {
            "contact_id": contact.contact_id,
            "display_name": contact.display_name,
            "email": contact.email,
            "organization": contact.organization,
            "is_external": contact.is_external,
            "role_label": contact.role_label,
        }

    @staticmethod
    def _series_dict(series: MeetingSeries) -> dict:
        return {
            "series_id": series.series_id,
            "name": series.name,
            "engagement_code": series.engagement_code,
            "kind": series.kind,
            "recurrence": series.recurrence,
            "default_duration_minutes": series.default_duration_minutes,
            "default_location": series.default_location,
            "attendee_template": [{"contact_id": a.contact_id, "role": a.role} for a in series.attendee_template],
            "owner_contact_id": series.owner_contact_id,
            "status": series.status,
        }

    def _invitation_dict(self, invitation: Invitation) -> dict:
        contact = self.config.contacts.get(invitation.contact_id)
        return {
            "invitation_id": invitation.invitation_id,
            "meeting_reference": invitation.meeting_reference,
            "contact_id": invitation.contact_id,
            "display_name": contact.display_name if contact else None,
            "role": invitation.role,
            "response": invitation.response,
            "responded_at": invitation.responded_at,
            "response_comment": invitation.response_comment,
            "proposed_new_time": invitation.proposed_new_time.model_dump() if invitation.proposed_new_time else None,
            "invitation_status": invitation.invitation_status,
            "invited_at": invitation.invited_at,
            "withdrawn_at": invitation.withdrawn_at,
            "withdrawal_reason": invitation.withdrawal_reason,
            "revision": invitation.revision,
            "response_history": [entry.model_dump() for entry in invitation.response_history],
        }

    @staticmethod
    def _agenda_dict(item: AgendaItem) -> dict:
        return {
            "item_id": item.item_id,
            "meeting_reference": item.meeting_reference,
            "position": item.position,
            "title": item.title,
            "presenter_contact_id": item.presenter_contact_id,
            "citations": [c.model_dump() for c in item.citations],
            "status": item.status,
            "withdrawn_reason": item.withdrawn_reason,
            "history": [h.model_dump() for h in item.history],
        }

    @staticmethod
    def _minutes_dict(record: MinutesRecord) -> dict:
        return record.model_dump()

    @staticmethod
    def _standing_dict(row: DecisionStandingMirror) -> dict:
        return {
            "decision_reference": row.decision_reference,
            "state": row.state,
            "effective_date": row.effective_date,
            "source_meeting_reference": row.source_meeting_reference,
            "note": row.note,
            "recorded_at": row.recorded_at,
            "history": [entry.model_dump() for entry in row.history],
        }

    def _row(self, meeting: Meeting) -> dict:
        sent = [i for i in meeting.invitations if i.invitation_status == "sent"]
        return {
            "meeting_reference": meeting.meeting_reference,
            "series_id": meeting.series_id,
            "kind": meeting.kind,
            "engagement_code": meeting.engagement_code,
            "summary": meeting.summary,
            "start": {
                "local_date": meeting.start_local_date,
                "local_time": meeting.start_local_time,
                "time_zone": meeting.time_zone,
                "utc": meeting.start_utc,
            },
            "end": {"local_time": meeting.end_local_time, "utc": meeting.end_utc},
            "location": meeting.location,
            "organizer_contact_id": meeting.organizer_contact_id,
            "status": meeting.status,
            "sequence": meeting.sequence,
            "agenda_item_count": len([a for a in meeting.agenda_items if a.status == "active"]),
            "invitation_count": len(sent),
            "accepted_count": len([i for i in sent if i.response == "accepted"]),
            "latest_minutes_version": max([m.version for m in meeting.minutes], default=None),
        }

    def _full(self, meeting: Meeting) -> dict:
        return {
            "meeting_reference": meeting.meeting_reference,
            "series_id": meeting.series_id,
            "kind": meeting.kind,
            "engagement_code": meeting.engagement_code,
            "summary": meeting.summary,
            "description": meeting.description,
            "start": {
                "local_date": meeting.start_local_date,
                "local_time": meeting.start_local_time,
                "time_zone": meeting.time_zone,
                "utc": meeting.start_utc,
            },
            "end": {"local_time": meeting.end_local_time, "utc": meeting.end_utc},
            "location": meeting.location,
            "organizer_contact_id": meeting.organizer_contact_id,
            "status": meeting.status,
            "sequence": meeting.sequence,
            "created_at": meeting.created_at,
            "updated_at": meeting.updated_at,
            "cancelled_at": meeting.cancelled_at,
            "cancellation_reason": meeting.cancellation_reason,
            "history": [entry.model_dump() for entry in meeting.history],
            "agenda_items": [self._agenda_dict(item) for item in meeting.agenda_items],
            "invitations": [self._invitation_dict(inv) for inv in meeting.invitations],
            "minutes": [self._minutes_dict(record) for record in meeting.minutes],
        }

    def _paginate(self, rows: List[dict], page_size, page_token):
        if page_size is None:
            page_size = 25
        if not isinstance(page_size, int) or isinstance(page_size, bool) or page_size < 1 or page_size > 100:
            self._fail(400, "INVALID_ARGUMENT", "page_size must be between 1 and 100", "page_size")
        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str) or not page_token.isdigit():
                self._fail(400, "INVALID_ARGUMENT", f"page_token {page_token!r} is not valid", "page_token")
            offset = int(page_token)
            if offset > len(rows):
                self._fail(400, "INVALID_ARGUMENT", f"page_token {page_token!r} is beyond the result set",
                           "page_token")
        page = rows[offset:offset + page_size]
        following = offset + page_size
        return page, (str(following) if following < len(rows) else None)

    # ------------------------------------------------------------------
    # discovery reads
    # ------------------------------------------------------------------
    @tool
    @_envelope
    def get_desk_context(self) -> dict:
        """Read the meeting desk before any write: office identity, time zone, office hours, calendar, operator, code sets, rooms, contacts and meeting series.

        Returns the office record with operator (the signed-in team lead who organizes every booking), calendar_id, meeting_reference_prefix, current_time, the closed meeting_kinds, meeting_statuses, invitation_roles, response_codes, decision_states and citation_kinds, plus the rooms, contacts and meeting_series catalogues every other tool draws its ids from.
        """
        desk = self.config.desk
        operator = self.config.contacts.get(desk.operator_contact_id)
        return {
            "office_name": desk.office_name,
            "time_zone": desk.time_zone,
            "office_hours": desk.office_hours.model_dump(),
            "operator": self._contact_dict(operator) if operator else None,
            "calendar_id": desk.calendar_id,
            "meeting_reference_prefix": desk.meeting_reference_prefix,
            "current_time": self.config.current_time,
            "meeting_kinds": list(MEETING_KINDS),
            "meeting_statuses": list(MEETING_STATUSES),
            "invitation_roles": list(INVITATION_ROLES),
            "response_codes": list(RESPONSE_CODES),
            "decision_states": list(DECISION_STATES),
            "citation_kinds": list(CITATION_KINDS),
            "rooms": [self._room_dict(self.config.rooms[code]) for code in sorted(self.config.rooms)],
            "contacts": [self._contact_dict(self.config.contacts[cid]) for cid in sorted(self.config.contacts)],
            "meeting_series": [self._series_dict(self.config.meeting_series[sid])
                               for sid in sorted(self.config.meeting_series)],
        }

    @tool
    @_envelope
    def list_meetings(
        self,
        engagement_code: Optional[str] = None,
        kind: Optional[Literal["STEERING", "SPRINT_PLANNING_REVIEW", "RE_BASELINE", "OTHER"]] = None,
        status: Optional[Literal["confirmed", "tentative", "cancelled"]] = None,
        series_id: Optional[str] = None,
        from_local_date: Optional[str] = None,
        to_local_date: Optional[str] = None,
        page_size: Optional[int] = 25,
        page_token: Optional[str] = None,
    ) -> dict:
        """Find bookings on the office calendar, including cancelled meetings kept for audit.

        Args:
            engagement_code: Engagement to filter on, e.g. MP-2026; omit for all engagements.
            kind: Purpose filter: STEERING, SPRINT_PLANNING_REVIEW, RE_BASELINE or OTHER.
            status: Status filter: confirmed, tentative or cancelled; omit to include all statuses.
            series_id: Meeting-series id from get_desk_context, e.g. SER-001.
            from_local_date: Inclusive earliest America/Denver start date, YYYY-MM-DD.
            to_local_date: Inclusive latest America/Denver start date, YYYY-MM-DD.
            page_size: Rows per page, 1-100; default 25.
            page_token: next_page_token from a previous call; omit for the first page.

        Returns:
            {meetings: [...], next_page_token}: each row carries meeting_reference, kind, engagement_code,
            summary, start {local_date, local_time, time_zone, utc}, end, location, status, sequence,
            agenda_item_count, invitation_count, accepted_count and latest_minutes_version, sorted by start.
        """
        if engagement_code is not None and not isinstance(engagement_code, str):
            self._fail(400, "INVALID_ARGUMENT", "engagement_code must be a string", "engagement_code")
        if kind is not None and kind not in MEETING_KINDS:
            self._fail(400, "INVALID_ARGUMENT",
                       f"kind must be one of {', '.join(MEETING_KINDS)}", "kind")
        if status is not None and status not in MEETING_STATUSES:
            self._fail(400, "INVALID_ARGUMENT",
                       f"status must be one of {', '.join(MEETING_STATUSES)}", "status")
        if series_id is not None and not isinstance(series_id, str):
            self._fail(400, "INVALID_ARGUMENT", "series_id must be a string", "series_id")
        lower = self._date(from_local_date, "from_local_date").isoformat() if from_local_date is not None else None
        upper = self._date(to_local_date, "to_local_date").isoformat() if to_local_date is not None else None
        if lower and upper and lower > upper:
            self._fail(400, "INVALID_ARGUMENT", "from_local_date must not be after to_local_date",
                       "from_local_date")
        rows = []
        for meeting in sorted(self.config.meetings.values(), key=lambda m: m.meeting_reference):
            if engagement_code is not None and meeting.engagement_code != engagement_code:
                continue
            if kind is not None and meeting.kind != kind:
                continue
            if status is not None and meeting.status != status:
                continue
            if series_id is not None and meeting.series_id != series_id:
                continue
            if lower and meeting.start_local_date < lower:
                continue
            if upper and meeting.start_local_date > upper:
                continue
            rows.append(meeting)
        rows.sort(key=lambda m: (m.start_utc, m.meeting_reference))
        page, token = self._paginate([self._row(m) for m in rows], page_size, page_token)
        return {"meetings": page, "next_page_token": token}

    @tool
    @_envelope
    def get_meeting(self, meeting_reference: str) -> dict:
        """Read one booking in full, including cancelled meetings, withdrawn agenda items and every minutes version.

        Args:
            meeting_reference: Meeting reference such as MTG-118 or a newly minted MTG-119, from
                list_meetings or a booking result.

        Returns:
            The meeting header with start/end in local and UTC form, status, sequence, history, ordered
            agenda_items with citations, invitations with current response and history, and minutes versions.
            An unknown reference is refused with 404.
        """
        return self._full(self._meeting(meeting_reference))

    @tool
    @_envelope
    def list_steering_records(
        self,
        engagement_code: Optional[str] = None,
        page_size: Optional[int] = 25,
        page_token: Optional[str] = None,
    ) -> dict:
        """Find steering-meeting records, newest first, with the decision lines in their issued minutes.

        Args:
            engagement_code: Engagement filter, e.g. MP-2026; omit for all engagements.
            page_size: Rows per page, 1-100; default 25.
            page_token: next_page_token from a previous call; omit for the first page.

        Returns:
            {steering_records: [...], next_page_token}: each row carries meeting_reference, engagement_code,
            summary, series_id, start/end, status, location, the current issued minutes {version, issued_at,
            held} and that version's decisions and action_items. Use the decision lines to mirror a standing.
        """
        if engagement_code is not None and not isinstance(engagement_code, str):
            self._fail(400, "INVALID_ARGUMENT", "engagement_code must be a string", "engagement_code")
        rows = [m for m in self.config.meetings.values() if m.kind == "STEERING"]
        if engagement_code is not None:
            rows = [m for m in rows if m.engagement_code == engagement_code]
        rows.sort(key=lambda m: (m.start_utc, m.meeting_reference), reverse=True)
        payload = []
        for meeting in rows:
            issued = [r for r in meeting.minutes if r.status == "issued"]
            current = max(issued, key=lambda r: r.version) if issued else None
            payload.append({
                "meeting_reference": meeting.meeting_reference,
                "engagement_code": meeting.engagement_code,
                "summary": meeting.summary,
                "series_id": meeting.series_id,
                "start": {
                    "local_date": meeting.start_local_date,
                    "local_time": meeting.start_local_time,
                    "time_zone": meeting.time_zone,
                    "utc": meeting.start_utc,
                },
                "end": {"local_time": meeting.end_local_time, "utc": meeting.end_utc},
                "status": meeting.status,
                "location": meeting.location,
                "minutes": ({"version": current.version, "issued_at": current.issued_at,
                             "held": current.held} if current else None),
                "decisions": ([line.model_dump() for line in current.decisions] if current else []),
                "action_items": ([item.model_dump() for item in current.action_items] if current else []),
            })
        page, token = self._paginate(payload, page_size, page_token)
        return {"steering_records": page, "next_page_token": token}

    @tool
    @_envelope
    def check_availability(
        self,
        window_local_date: str,
        items: List[str],
        window_start_time: Optional[str] = "08:30",
        window_end_time: Optional[str] = "17:30",
    ) -> dict:
        """Read the busy blocks of the office calendar, the organizer, rooms and colleagues inside a local window.

        Args:
            window_local_date: America/Denver calendar date to inspect, YYYY-MM-DD, e.g. 2026-07-22.
            items: Ids to check: office-calendar (organizer availability), a room code (CANYON, POUDRE,
                VIRTUAL) or a contact_id from get_desk_context.
            window_start_time: Local window start HH:MM inside office hours; default 08:30.
            window_end_time: Local window end HH:MM inside office hours; default 17:30.

        Returns:
            {time_min, time_max, time_zone, calendars: {<id>: {busy: [{start, end, utc, meeting_reference,
            summary}]}}}. Cancelled meetings never appear, VIRTUAL is always free, and unknown ids are refused.
        """
        day, start_dt, end_dt = self._slot(window_local_date, window_start_time, window_end_time)
        if not isinstance(items, list) or not items:
            self._fail(400, "INVALID_ARGUMENT", "items must be a non-empty list of ids to check", "items")
        scopes: List[str] = []
        for item in items:
            if not isinstance(item, str) or not item:
                self._fail(400, "INVALID_ARGUMENT", "items entries must be non-empty strings", "items")
            if item == self.config.desk.calendar_id or item in self.config.rooms or item in self.config.contacts:
                if item not in scopes:
                    scopes.append(item)
                continue
            self._fail(400, "INVALID_ARGUMENT",
                       f"Unknown item {item!r}; use {self.config.desk.calendar_id}, a room code or a contact_id",
                       "items")
        calendars = {}
        for scope in scopes:
            busy = []
            if scope != "VIRTUAL":
                for meeting in sorted(self.config.meetings.values(), key=lambda m: m.meeting_reference):
                    if meeting.status == "cancelled":
                        continue
                    if scope == self.config.desk.calendar_id:
                        relevant = meeting.organizer_contact_id == self.config.desk.operator_contact_id
                    elif scope in self.config.rooms:
                        relevant = meeting.location == scope
                    else:
                        relevant = meeting.organizer_contact_id == scope or any(
                            inv.contact_id == scope and inv.invitation_status == "sent"
                            for inv in meeting.invitations)
                    if not relevant:
                        continue
                    m_start = self._parse_utc(meeting.start_utc)
                    m_end = self._parse_utc(meeting.end_utc)
                    if not (m_start < end_dt and m_end > start_dt):
                        continue
                    local_start = self._local(meeting.start_utc)
                    local_end = self._local(meeting.end_utc)
                    busy.append({
                        "start": local_start.strftime("%Y-%m-%dT%H:%M"),
                        "end": local_end.strftime("%Y-%m-%dT%H:%M"),
                        "utc": meeting.start_utc,
                        "meeting_reference": meeting.meeting_reference,
                        "summary": meeting.summary,
                    })
            calendars[scope] = {"busy": busy}
        return {
            "time_min": self._utc_str(start_dt),
            "time_max": self._utc_str(end_dt),
            "time_zone": self.config.desk.time_zone,
            "calendars": calendars,
        }

    @tool
    @_envelope
    def record_decision_standing(
        self,
        decision_reference: str,
        state: Literal["APPROVED", "SUSPENDED", "WITHDRAWN"],
        effective_date: str,
        source_meeting_reference: str,
        note: Optional[str] = None,
        allow_earlier_effective_date: bool = False,
    ) -> dict:
        """Mirror the standing of a ChannelDesk decision so a change review can be gated on APPROVED.

        Args:
            decision_reference: Peer decision identifier exactly as carried from the channel, e.g. D-7.
            state: Mirrored standing: APPROVED, SUSPENDED or WITHDRAWN.
            effective_date: America/Denver calendar date the standing took effect, YYYY-MM-DD, e.g. 2026-07-16;
                it must not be later than the desk's current local date.
            source_meeting_reference: Steering meeting reference the standing was decided in, e.g. MTG-118
                from list_steering_records, whose issued minutes must carry that decision.
            note: Optional operator note, e.g. the withdrawal pending finance sign-off.
            allow_earlier_effective_date: Set true only to record an explicit correction whose effective_date
                predates the stored standing; default false.

        Returns:
            The mirror record with decision_reference, state, effective_date, source_meeting_reference, note,
            recorded_at and the full history. A standing whose effective date predates the stored one is
            refused unless the correction flag is set; an exact repeat changes nothing.
        """
        if not isinstance(decision_reference, str) or not decision_reference:
            self._fail(400, "INVALID_ARGUMENT", "decision_reference must be a non-empty string",
                       "decision_reference")
        if state not in DECISION_STATES:
            self._fail(400, "INVALID_ARGUMENT",
                       f"state must be one of {', '.join(DECISION_STATES)}", "state")
        day = self._date(effective_date, "effective_date")
        today_local = self._local(self.config.current_time).date()
        if day > today_local:
            self._fail(400, "INVALID_ARGUMENT",
                       f"effective_date {effective_date} is later than the desk's current local date "
                       f"{today_local.isoformat()}", "effective_date")
        source = self._meeting(source_meeting_reference)
        if source.kind != "STEERING":
            self._fail(409, "FAILED_PRECONDITION",
                       f"Meeting {source.meeting_reference} is a {source.kind}; a decision standing must be "
                       f"recorded from a STEERING meeting", "source_meeting_reference")
        issued = [r for r in source.minutes if r.status == "issued"]
        if not issued:
            self._fail(409, "FAILED_PRECONDITION",
                       f"Meeting {source.meeting_reference} has no issued minutes carrying {decision_reference}",
                       "source_meeting_reference")
        current_minutes = max(issued, key=lambda r: r.version)
        if not any(line.decision_reference == decision_reference for line in current_minutes.decisions):
            self._fail(409, "FAILED_PRECONDITION",
                       f"Issued minutes version {current_minutes.version} of {source.meeting_reference} does not "
                       f"carry decision {decision_reference}", "source_meeting_reference")
        if note is not None and not isinstance(note, str):
            self._fail(400, "INVALID_ARGUMENT", "note must be a string or null", "note")
        if not isinstance(allow_earlier_effective_date, bool):
            self._fail(400, "INVALID_ARGUMENT", "allow_earlier_effective_date must be a boolean",
                       "allow_earlier_effective_date")

        existing = self.config.decision_standings.get(decision_reference)
        if existing is not None:
            if (existing.state == state and existing.effective_date == effective_date
                    and existing.source_meeting_reference == source_meeting_reference
                    and existing.note == note):
                return self._standing_dict(existing)
            if day.isoformat() < existing.effective_date and not allow_earlier_effective_date:
                self._fail(409, "FAILED_PRECONDITION",
                           f"effective_date {effective_date} predates the stored standing "
                           f"{existing.effective_date}; set allow_earlier_effective_date to record an explicit "
                           f"correction", "effective_date")

        entry = DecisionStandingHistory(
            state=state,
            effective_date=effective_date,
            source_meeting_reference=source_meeting_reference,
            note=note,
            recorded_at=self.config.current_time,
        )
        if existing is None:
            record = DecisionStandingMirror(
                decision_reference=decision_reference,
                state=state,
                effective_date=effective_date,
                source_meeting_reference=source_meeting_reference,
                note=note,
                recorded_at=self.config.current_time,
                history=[entry],
            )
        else:
            record = existing.model_copy(deep=True)
            record.history.append(entry)
            record.state = state
            record.effective_date = effective_date
            record.source_meeting_reference = source_meeting_reference
            record.note = note
            record.recorded_at = self.config.current_time
        self.config.decision_standings[decision_reference] = record
        return self._standing_dict(record)

    @tool
    @_envelope
    def list_decision_standings(
        self,
        decision_reference: Optional[str] = None,
        source_meeting_reference: Optional[str] = None,
    ) -> dict:
        """Read the mirrored decision standings, newest effective date first.

        Args:
            decision_reference: Decision reference to read, e.g. D-7; omit for all mirrored standings.
            source_meeting_reference: Restrict to standings recorded from this steering meeting, e.g. MTG-118.

        Returns:
            {standings: [...]} with each row's decision_reference, current state, effective_date,
            source_meeting_reference, note, recorded_at and full history. An empty list is a success; use the
            current state to choose a change review (APPROVED) or a re-baseline session.
        """
        if decision_reference is not None and (not isinstance(decision_reference, str) or not decision_reference):
            self._fail(400, "INVALID_ARGUMENT", "decision_reference must be a non-empty string",
                       "decision_reference")
        if source_meeting_reference is not None and (
                not isinstance(source_meeting_reference, str) or not source_meeting_reference):
            self._fail(400, "INVALID_ARGUMENT", "source_meeting_reference must be a non-empty string",
                       "source_meeting_reference")
        rows = list(self.config.decision_standings.values())
        if decision_reference is not None:
            rows = [r for r in rows if r.decision_reference == decision_reference]
        if source_meeting_reference is not None:
            rows = [r for r in rows if r.source_meeting_reference == source_meeting_reference]
        rows.sort(key=lambda r: (r.effective_date, r.decision_reference), reverse=True)
        return {"standings": [self._standing_dict(r) for r in rows]}

    @tool
    @_envelope
    def book_meeting(
        self,
        engagement_code: str,
        kind: Literal["STEERING", "SPRINT_PLANNING_REVIEW", "RE_BASELINE", "OTHER"],
        summary: str,
        start_local_date: str,
        start_local_time: str,
        end_local_time: str,
        location: str,
        guests: List[Dict[str, str]],
        description: Optional[str] = None,
        series_id: Optional[str] = None,
        status: Literal["confirmed", "tentative"] = "confirmed",
        agenda_items: Optional[List[AgendaItemDict]] = None,
    ) -> dict:
        """Book a meeting in one guarded write, minting its reference and issuing organizer and guest invitations.

        Args:
            engagement_code: Engagement handle from the shared case, e.g. MP-2026.
            kind: Purpose: STEERING, SPRINT_PLANNING_REVIEW, RE_BASELINE or OTHER.
            summary: Calendar title, e.g. "MP-2026 sprint planning review".
            start_local_date: America/Denver start date YYYY-MM-DD, e.g. 2026-07-22; not in the past.
            start_local_time: Local start HH:MM, e.g. 10:00, inside office hours 08:30-17:30.
            end_local_time: Local end HH:MM on the same date, at most 17:30 and at least 15 minutes later.
            location: Room code from get_desk_context: CANYON, POUDRE or VIRTUAL.
            guests: Invitees as [{contact_id, role}] with role REQUIRED or OPTIONAL and contact ids from
                get_desk_context; at least one guest must be REQUIRED. The organizer is invited automatically.
            description: Optional note, e.g. "Scope change TAM-SC-014 / decision D-7".
            series_id: Optional series id, e.g. SER-002 for the MP-2026 sprint review; omit for a one-off.
            status: confirmed (default) or tentative while the slot is held pending the client's answer.
            agenda_items: Ordered agenda as [{title, presenter_contact_id?, citations:
                [{reference_kind, reference, version?}]}]; version is required for WIKI_PAGE.

        Returns:
            The complete meeting in get_meeting shape with its minted meeting_reference, sequence, invitations
            and agenda items. Conflicts, seat limits and a non-APPROVED decision for a change review are refused
            with no state change.
        """
        if not isinstance(engagement_code, str) or not engagement_code.strip():
            self._fail(400, "INVALID_ARGUMENT", "engagement_code must be a non-empty string", "engagement_code")
        if kind not in MEETING_KINDS:
            self._fail(400, "INVALID_ARGUMENT", f"kind must be one of {', '.join(MEETING_KINDS)}", "kind")
        if not isinstance(summary, str) or not summary.strip():
            self._fail(400, "INVALID_ARGUMENT", "summary must be a non-empty string", "summary")
        if description is not None and not isinstance(description, str):
            self._fail(400, "INVALID_ARGUMENT", "description must be a string or null", "description")
        if status not in ("confirmed", "tentative"):
            self._fail(400, "INVALID_ARGUMENT", "status must be confirmed or tentative", "status")
        day, start_utc, end_utc = self._slot(start_local_date, start_local_time, end_local_time)
        if start_utc < self._now():
            self._fail(400, "INVALID_ARGUMENT",
                       f"start {start_local_date} {start_local_time} is earlier than the desk's current instant "
                       f"{self.config.current_time}; bookings cannot be backdated", "start_local_date")
        self._room(location)
        guest_rows = self._guests(guests)
        guest_ids = [c for c, _ in guest_rows]
        if not any(role == "REQUIRED" for _, role in guest_rows):
            self._fail(400, "INVALID_ARGUMENT",
                       "At least one guest must have role REQUIRED", "guests")
        self._check_seats(location, 1 + len(guest_ids))
        if series_id is not None:
            if not isinstance(series_id, str) or series_id not in self.config.meeting_series:
                self._fail(400, "INVALID_ARGUMENT",
                           f"Unknown series_id {series_id!r}; use a series id from get_desk_context", "series_id")
            series = self.config.meeting_series[series_id]
            if series.status != "active":
                self._fail(409, "FAILED_PRECONDITION",
                           f"Series {series_id} is {series.status} and cannot be linked to a new booking",
                           "series_id")
            if series.engagement_code != engagement_code:
                self._fail(409, "FAILED_PRECONDITION",
                           f"Series {series_id} belongs to engagement {series.engagement_code}, not "
                           f"{engagement_code}", "series_id")
            if series.kind != kind:
                self._fail(409, "FAILED_PRECONDITION",
                           f"Series {series_id} is a {series.kind} series and cannot hold a {kind} booking",
                           "series_id")
        prepared = self._agenda_items(agenda_items) if agenda_items else []
        all_citations = [c for item in prepared for c in item["citations"]]
        self._decision_gate(kind, all_citations, guest_ids, require_decision=True)
        self._check_conflicts(start_utc, end_utc, location, guest_ids)

        prefix = self.config.desk.meeting_reference_prefix
        number = max(1, self.config.desk.next_meeting_number)
        for existing in self.config.meetings:
            if existing.startswith(prefix):
                suffix = existing[len(prefix):]
                if suffix.isdigit() and int(suffix) + 1 > number:
                    number = int(suffix) + 1
        while f"{prefix}{number}" in self.config.meetings:
            number += 1
        reference = f"{prefix}{number}"
        now = self.config.current_time
        organizer = self.config.desk.operator_contact_id
        invitations = [Invitation(
            invitation_id=f"INV-{number}-1",
            meeting_reference=reference,
            contact_id=organizer,
            role="ORGANIZER",
            response="accepted",
            responded_at=now,
            invitation_status="sent",
            invited_at=now,
        )]
        for index, (contact_id, role) in enumerate(guest_rows, start=2):
            invitations.append(Invitation(
                invitation_id=f"INV-{number}-{index}",
                meeting_reference=reference,
                contact_id=contact_id,
                role=role,
                response="needsAction",
                invitation_status="sent",
                invited_at=now,
            ))
        items = [AgendaItem(
            item_id=f"AG-{number}-{index}",
            meeting_reference=reference,
            position=index,
            title=item["title"],
            presenter_contact_id=item["presenter"],
            citations=item["citations"],
        ) for index, item in enumerate(prepared, start=1)]
        meeting = Meeting(
            meeting_reference=reference,
            series_id=series_id,
            kind=kind,
            engagement_code=engagement_code,
            summary=summary,
            description=description,
            start_local_date=start_local_date,
            start_local_time=start_local_time,
            end_local_time=end_local_time,
            time_zone=self.config.desk.time_zone,
            start_utc=self._utc_str(start_utc),
            end_utc=self._utc_str(end_utc),
            location=location,
            organizer_contact_id=organizer,
            status=status,
            sequence=0,
            created_at=now,
            updated_at=now,
            agenda_items=items,
            invitations=invitations,
        )
        meeting.history.append(MeetingHistoryEntry(
            sequence=0,
            changed_at=now,
            changed_by_contact_id=organizer,
            change="created",
            after=MeetingSnapshot(
                summary=summary, description=description, kind=kind, engagement_code=engagement_code,
                location=location, series_id=series_id, status=status,
                start_local_date=start_local_date, start_local_time=start_local_time,
                end_local_time=end_local_time, start_utc=meeting.start_utc, end_utc=meeting.end_utc,
            ),
        ))
        self.config.meetings[reference] = meeting
        self.config.desk.next_meeting_number = number + 1
        return self._full(meeting)

    @tool
    @_envelope
    def reschedule_meeting(
        self,
        meeting_reference: str,
        start_local_date: str,
        start_local_time: str,
        end_local_time: str,
        change_reason: str,
        location: Optional[str] = None,
    ) -> dict:
        """Move a booking to a new local date and time, optionally a different room, keeping its reference.

        Args:
            meeting_reference: Meeting to move, e.g. MTG-119.
            start_local_date: New America/Denver date YYYY-MM-DD, Monday-Friday and not in the past.
            start_local_time: New local start HH:MM inside office hours 08:30-17:30.
            end_local_time: New local end HH:MM on the same date, no later than 17:30.
            change_reason: Why the meeting moved; stored in the history entry.
            location: Optional new room code CANYON, POUDRE or VIRTUAL; omit to keep the current room.

        Returns:
            The complete meeting in get_meeting shape with the new start/end, the incremented sequence and
            every sent guest invitation reset to needsAction. Cancelled meetings and conflicts are refused.
        """
        meeting = self._open_meeting(meeting_reference)
        if not isinstance(change_reason, str) or not change_reason.strip():
            self._fail(400, "INVALID_ARGUMENT", "change_reason must be a non-empty string", "change_reason")
        day, start_utc, end_utc = self._slot(start_local_date, start_local_time, end_local_time)
        if start_utc < self._now():
            self._fail(400, "INVALID_ARGUMENT",
                       f"start {start_local_date} {start_local_time} is earlier than the desk's current instant "
                       f"{self.config.current_time}", "start_local_date")
        new_location = location if location is not None else meeting.location
        self._room(new_location)
        sent = [i for i in meeting.invitations if i.invitation_status == "sent"]
        self._check_seats(new_location, len(sent))
        guest_ids = [i.contact_id for i in sent if i.role != "ORGANIZER"]
        self._check_conflicts(start_utc, end_utc, new_location, guest_ids, exclude_ref=meeting.meeting_reference)

        before = MeetingSnapshot(
            start_local_date=meeting.start_local_date, start_local_time=meeting.start_local_time,
            end_local_time=meeting.end_local_time, start_utc=meeting.start_utc, end_utc=meeting.end_utc,
            location=meeting.location,
        )
        meeting.start_local_date = start_local_date
        meeting.start_local_time = start_local_time
        meeting.end_local_time = end_local_time
        meeting.start_utc = self._utc_str(start_utc)
        meeting.end_utc = self._utc_str(end_utc)
        meeting.location = new_location
        after = MeetingSnapshot(
            start_local_date=start_local_date, start_local_time=start_local_time,
            end_local_time=end_local_time, start_utc=meeting.start_utc, end_utc=meeting.end_utc,
            location=new_location,
        )
        for invitation in sent:
            if invitation.role == "ORGANIZER":
                continue
            invitation.response_history.append(ResponseEntry(
                response=invitation.response,
                responded_at=invitation.responded_at,
                response_comment=invitation.response_comment,
                proposed_new_time=invitation.proposed_new_time,
                correction_reason="reset by reschedule",
            ))
            invitation.response = "needsAction"
            invitation.responded_at = None
            invitation.response_comment = None
            invitation.proposed_new_time = None
        self._hist(meeting, "rescheduled", before, after, change_reason)
        return self._full(meeting)

    @tool
    @_envelope
    def update_meeting(
        self,
        meeting_reference: str,
        change_reason: str,
        summary: Optional[str] = None,
        description: Optional[str] = None,
        kind: Optional[Literal["STEERING", "SPRINT_PLANNING_REVIEW", "RE_BASELINE", "OTHER"]] = None,
        engagement_code: Optional[str] = None,
        location: Optional[str] = None,
        series_id: Optional[str] = None,
    ) -> dict:
        """Correct a booking's header facts, keeping before and after values and bumping the sequence.

        Args:
            meeting_reference: Meeting to correct, e.g. MTG-119.
            change_reason: Why the header is corrected; stored in the history entry.
            summary: New calendar title; omit to keep.
            description: New description text; omit to keep.
            kind: New purpose STEERING, SPRINT_PLANNING_REVIEW, RE_BASELINE or OTHER; omit to keep.
            engagement_code: Corrected engagement handle, e.g. MP-2026; omit to keep.
            location: New room code CANYON, POUDRE or VIRTUAL; omit to keep.
            series_id: Series id to link, e.g. SER-002; omit to keep the current link, or pass an empty string
                to unlink the series.

        Returns:
            The complete meeting in get_meeting shape with the incremented sequence and the history entry.
            Times move only through reschedule_meeting; a purpose change re-checks the decision gate and a room
            change re-checks seats and overlap.
        """
        meeting = self._open_meeting(meeting_reference)
        if not isinstance(change_reason, str) or not change_reason.strip():
            self._fail(400, "INVALID_ARGUMENT", "change_reason must be a non-empty string", "change_reason")
        if summary is not None and (not isinstance(summary, str) or not summary.strip()):
            self._fail(400, "INVALID_ARGUMENT", "summary must be a non-empty string", "summary")
        if description is not None and not isinstance(description, str):
            self._fail(400, "INVALID_ARGUMENT", "description must be a string", "description")
        if kind is not None and kind not in MEETING_KINDS:
            self._fail(400, "INVALID_ARGUMENT", f"kind must be one of {', '.join(MEETING_KINDS)}", "kind")
        if engagement_code is not None and (not isinstance(engagement_code, str) or not engagement_code.strip()):
            self._fail(400, "INVALID_ARGUMENT", "engagement_code must be a non-empty string", "engagement_code")
        if series_id is not None and not isinstance(series_id, str):
            self._fail(400, "INVALID_ARGUMENT",
                       "series_id must be a series id from get_desk_context, or an empty string to unlink the "
                       "series", "series_id")

        before = MeetingSnapshot(summary=meeting.summary, description=meeting.description, kind=meeting.kind,
                                 engagement_code=meeting.engagement_code, location=meeting.location,
                                 series_id=meeting.series_id)
        new_summary = summary if summary is not None else meeting.summary
        new_description = description if description is not None else meeting.description
        new_kind = kind if kind is not None else meeting.kind
        new_engagement = engagement_code if engagement_code is not None else meeting.engagement_code
        new_location = location if location is not None else meeting.location
        if series_id is None:
            new_series = meeting.series_id
        else:
            new_series = series_id or None
        if (new_summary == meeting.summary and new_description == meeting.description
                and new_kind == meeting.kind and new_engagement == meeting.engagement_code
                and new_location == meeting.location and new_series == meeting.series_id):
            self._fail(400, "INVALID_ARGUMENT", "No header field differs from the stored meeting", "summary")

        self._room(new_location)
        sent = [i for i in meeting.invitations if i.invitation_status == "sent"]
        self._check_seats(new_location, len(sent))
        guest_ids = [i.contact_id for i in sent if i.role != "ORGANIZER"]
        self._check_conflicts(self._parse_utc(meeting.start_utc), self._parse_utc(meeting.end_utc),
                              new_location, guest_ids, exclude_ref=meeting.meeting_reference)
        active_citations = [c for item in meeting.agenda_items if item.status == "active" for c in item.citations]
        if kind is not None:
            self._decision_gate(new_kind, active_citations, guest_ids, field="kind", require_decision=True)
        if new_series is not None:
            series = self.config.meeting_series.get(new_series)
            if series is None:
                self._fail(400, "INVALID_ARGUMENT",
                           f"Unknown series_id {new_series!r}; use a series id from get_desk_context, or an "
                           f"empty string to unlink the series", "series_id")
            if series.status != "active":
                self._fail(409, "FAILED_PRECONDITION",
                           f"Series {series.series_id} is {series.status} and cannot hold a booking", "series_id")
            if series.engagement_code != new_engagement:
                self._fail(409, "FAILED_PRECONDITION",
                           f"Series {series.series_id} belongs to engagement {series.engagement_code}, not "
                           f"{new_engagement}; pass series_id '' to unlink the series", "series_id")
            if series.kind != new_kind:
                self._fail(409, "FAILED_PRECONDITION",
                           f"Series {series.series_id} is a {series.kind} series and cannot hold a "
                           f"{new_kind} booking; pass series_id '' to unlink the series", "series_id")

        meeting.summary = new_summary
        meeting.description = new_description
        meeting.kind = new_kind
        meeting.engagement_code = new_engagement
        meeting.location = new_location
        meeting.series_id = new_series
        after = MeetingSnapshot(summary=meeting.summary, description=meeting.description, kind=meeting.kind,
                                engagement_code=meeting.engagement_code, location=meeting.location,
                                series_id=meeting.series_id)
        self._hist(meeting, "header_updated", before, after, change_reason)
        return self._full(meeting)

    @tool
    @_envelope
    def confirm_meeting(self, meeting_reference: str, note: Optional[str] = None) -> dict:
        """Turn a tentative hold into a confirmed booking, re-applying every booking guard at confirmation time.

        Args:
            meeting_reference: Tentative meeting to confirm, e.g. MTG-119.
            note: Optional confirmation note, e.g. who agreed the slot.

        Returns:
            The complete meeting in get_meeting shape with status confirmed and the incremented sequence. An
            already confirmed or cancelled meeting is refused, as is a slot that now conflicts or no longer
            passes the decision gate.
        """
        meeting = self._open_meeting(meeting_reference)
        if meeting.status != "tentative":
            self._fail(409, "FAILED_PRECONDITION",
                       f"Meeting {meeting.meeting_reference} is already {meeting.status}", "meeting_reference")
        if note is not None and not isinstance(note, str):
            self._fail(400, "INVALID_ARGUMENT", "note must be a string or null", "note")
        day = self._date(meeting.start_local_date, "start_local_date")
        start_dt = datetime.combine(day, self._time(meeting.start_local_time, "start_local_time"),
                                    tzinfo=self._tz()).astimezone(timezone.utc)
        end_dt = datetime.combine(day, self._time(meeting.end_local_time, "end_local_time"),
                                  tzinfo=self._tz()).astimezone(timezone.utc)
        if start_dt < self._now():
            self._fail(409, "FAILED_PRECONDITION",
                       f"Meeting {meeting.meeting_reference} starts at {meeting.start_utc}, before the desk's "
                       f"current instant {self.config.current_time}", "meeting_reference")
        self._room(meeting.location)
        sent = [i for i in meeting.invitations if i.invitation_status == "sent"]
        self._check_seats(meeting.location, len(sent))
        guest_ids = [i.contact_id for i in sent if i.role != "ORGANIZER"]
        self._check_conflicts(start_dt, end_dt, meeting.location, guest_ids,
                              exclude_ref=meeting.meeting_reference)
        active_citations = [c for item in meeting.agenda_items if item.status == "active" for c in item.citations]
        self._decision_gate(meeting.kind, active_citations, guest_ids, field="kind", require_decision=True)
        before = MeetingSnapshot(status=meeting.status)
        meeting.status = "confirmed"
        self._hist(meeting, "confirmed", before, MeetingSnapshot(status="confirmed"), note)
        return self._full(meeting)

    @tool
    @_envelope
    def cancel_meeting(self, meeting_reference: str, reason: str) -> dict:
        """Cancel a booking, recording the instant and reason while keeping the record fully readable.

        Args:
            meeting_reference: Meeting to cancel, e.g. MTG-119.
            reason: Why the meeting is cancelled; stored as cancellation_reason and in history.

        Returns:
            The complete meeting in get_meeting shape with status cancelled, cancelled_at, the reason and the
            incremented sequence. Cancellation is terminal: the reference, agenda, invitations and minutes stay
            readable but every later change is refused, so book a new meeting instead.
        """
        meeting = self._open_meeting(meeting_reference)
        if not isinstance(reason, str) or not reason.strip():
            self._fail(400, "INVALID_ARGUMENT", "reason must be a non-empty string", "reason")
        before = MeetingSnapshot(status=meeting.status)
        meeting.status = "cancelled"
        meeting.cancelled_at = self.config.current_time
        meeting.cancellation_reason = reason
        self._hist(meeting, "cancelled", before, MeetingSnapshot(status="cancelled"), reason)
        return self._full(meeting)

    @tool
    @_envelope
    def invite_attendee(
        self,
        meeting_reference: str,
        contact_id: str,
        role: Literal["REQUIRED", "OPTIONAL"],
    ) -> dict:
        """Add a guest to an existing booking, issuing a fresh needsAction invitation.

        Args:
            meeting_reference: Meeting to add the guest to, e.g. MTG-119.
            contact_id: Contact id from get_desk_context, e.g. CT-007 for the Tamarack finance contact.
            role: REQUIRED or OPTIONAL; ORGANIZER is refused because the organizer is fixed.

        Returns:
            {meeting_reference, meeting_status, sequence, invitation}: the new invitation with its id, response
            needsAction and history. A cancelled meeting, a duplicate sent invitation, a full room or a
            conflicting slot is refused with no state change.
        """
        meeting = self._open_meeting(meeting_reference)
        if not isinstance(contact_id, str) or contact_id not in self.config.contacts:
            self._fail(400, "INVALID_ARGUMENT",
                       f"Unknown contact_id {contact_id!r}; use a contact id from get_desk_context", "contact_id")
        if role not in ("REQUIRED", "OPTIONAL"):
            self._fail(400, "INVALID_ARGUMENT", "role must be REQUIRED or OPTIONAL", "role")
        if contact_id == self.config.desk.operator_contact_id:
            self._fail(409, "FAILED_PRECONDITION",
                       "The organizer is already invited and cannot be added again", "contact_id")
        if any(i.contact_id == contact_id and i.invitation_status == "sent" for i in meeting.invitations):
            self._fail(409, "FAILED_PRECONDITION",
                       f"Contact {contact_id} already holds a sent invitation on {meeting.meeting_reference}",
                       "contact_id")
        sent = [i for i in meeting.invitations if i.invitation_status == "sent"]
        self._check_seats(meeting.location, len(sent) + 1)
        self._check_conflicts(self._parse_utc(meeting.start_utc), self._parse_utc(meeting.end_utc),
                              meeting.location, [contact_id], exclude_ref=meeting.meeting_reference,
                              field="contact_id")
        number = meeting.meeting_reference.replace(self.config.desk.meeting_reference_prefix, "")
        invitation = Invitation(
            invitation_id=f"INV-{number}-{len(meeting.invitations) + 1}",
            meeting_reference=meeting.meeting_reference,
            contact_id=contact_id,
            role=role,
            response="needsAction",
            invitation_status="sent",
            invited_at=self.config.current_time,
        )
        meeting.invitations.append(invitation)
        self._hist(meeting, "invitation_added", None, None, f"invited {contact_id} as {role}")
        return {
            "meeting_reference": meeting.meeting_reference,
            "meeting_status": meeting.status,
            "sequence": meeting.sequence,
            "invitation": self._invitation_dict(invitation),
        }

    @tool
    @_envelope
    def withdraw_invitation(self, meeting_reference: str, contact_id: str, reason: str) -> dict:
        """Retire an invitation issued to the wrong person, keeping it and its response history readable.

        Args:
            meeting_reference: Meeting holding the invitation, e.g. MTG-119.
            contact_id: Contact id whose sent invitation is withdrawn, e.g. CT-005.
            reason: Why the invitation is withdrawn, e.g. "wrong contact - the finance contact should attend".

        Returns:
            {meeting_reference, sequence, invitation}: the withdrawn invitation with withdrawn_at and the
            reason. The organizer invitation, a cancelled meeting and an attendee already recorded as attended in
            issued minutes are refused; re-invite the contact afterwards for a fresh needsAction invitation.
        """
        meeting = self._open_meeting(meeting_reference)
        if not isinstance(reason, str) or not reason.strip():
            self._fail(400, "INVALID_ARGUMENT", "reason must be a non-empty string", "reason")
        if not isinstance(contact_id, str) or not contact_id:
            self._fail(400, "INVALID_ARGUMENT", "contact_id must be a non-empty string", "contact_id")
        invitation = next((i for i in meeting.invitations
                           if i.contact_id == contact_id and i.invitation_status == "sent"), None)
        if invitation is None:
            self._fail(409, "FAILED_PRECONDITION",
                       f"Contact {contact_id} has no sent invitation on {meeting.meeting_reference}",
                       "contact_id")
        if invitation.role == "ORGANIZER":
            self._fail(409, "FAILED_PRECONDITION",
                       "The organizer invitation cannot be withdrawn; the organizer is fixed", "contact_id")
        for record in meeting.minutes:
            if record.status != "issued":
                continue
            if any(line.contact_id == contact_id and line.attendance == "attended" for line in record.attendance):
                self._fail(409, "FAILED_PRECONDITION",
                           f"Issued minutes version {record.version} of {meeting.meeting_reference} records "
                           f"{contact_id} as attended, so the invitation cannot be withdrawn", "contact_id")
        invitation.invitation_status = "withdrawn"
        invitation.withdrawn_at = self.config.current_time
        invitation.withdrawal_reason = reason
        self._hist(meeting, "invitation_withdrawn", None, None, f"withdrew invitation for {contact_id}: {reason}")
        return {
            "meeting_reference": meeting.meeting_reference,
            "sequence": meeting.sequence,
            "invitation": self._invitation_dict(invitation),
        }

    @tool
    @_envelope
    def record_response(
        self,
        meeting_reference: str,
        contact_id: str,
        response: Literal["needsAction", "accepted", "tentative", "declined"],
        comment: Optional[str] = None,
        proposed_new_time: Optional[Dict[str, str]] = None,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Record an attendee's answer to an invitation, or correct a verdict while preserving the prior value.

        Args:
            meeting_reference: Meeting whose invitation is answered, e.g. MTG-119.
            contact_id: Contact id of the answering attendee, e.g. CT-006 for R. Sandoval; the contact must hold
                a sent invitation on that meeting.
            response: accepted, tentative, declined, or needsAction to clear an answer back to unanswered.
            comment: Optional attendee comment stored with the response.
            proposed_new_time: Optional suggestion {local_date, start_time, end_time, time_zone} recorded only;
                it never moves the meeting.
            correction_reason: Required when changing an existing verdict other than needsAction.

        Returns:
            {meeting_reference, sequence, invitation}: the invitation with its current response, responded_at,
            proposed_new_time, revision and full response_history. Uninvited contacts, withdrawn invitations,
            cancelled meetings and the organizer's own invitation are refused.
        """
        meeting = self._open_meeting(meeting_reference)
        if not isinstance(contact_id, str) or not contact_id:
            self._fail(400, "INVALID_ARGUMENT", "contact_id must be a non-empty string", "contact_id")
        if response not in RESPONSE_CODES:
            self._fail(400, "INVALID_ARGUMENT",
                       f"response must be one of {', '.join(RESPONSE_CODES)}", "response")
        if comment is not None and not isinstance(comment, str):
            self._fail(400, "INVALID_ARGUMENT", "comment must be a string or null", "comment")
        if correction_reason is not None and not isinstance(correction_reason, str):
            self._fail(400, "INVALID_ARGUMENT", "correction_reason must be a string or null", "correction_reason")
        proposed = None
        if proposed_new_time is not None:
            if not isinstance(proposed_new_time, dict):
                self._fail(400, "INVALID_ARGUMENT",
                           "proposed_new_time must be an object with local_date, start_time, end_time and "
                           "time_zone", "proposed_new_time")
            local_date = proposed_new_time.get("local_date")
            start_time = proposed_new_time.get("start_time")
            end_time = proposed_new_time.get("end_time")
            zone = proposed_new_time.get("time_zone", self.config.desk.time_zone)
            self._date(local_date, "proposed_new_time.local_date")
            start = self._time(start_time, "proposed_new_time.start_time")
            end = self._time(end_time, "proposed_new_time.end_time")
            if end <= start:
                self._fail(400, "INVALID_ARGUMENT",
                           "proposed_new_time.end_time must be after start_time", "proposed_new_time.end_time")
            if not isinstance(zone, str) or not zone:
                self._fail(400, "INVALID_ARGUMENT", "proposed_new_time.time_zone must be a non-empty string",
                           "proposed_new_time.time_zone")
            proposed = ProposedTime(local_date=local_date, start_time=start_time, end_time=end_time, time_zone=zone)
        invitation = next((i for i in meeting.invitations
                           if i.contact_id == contact_id and i.invitation_status == "sent"), None)
        if invitation is None:
            self._fail(409, "FAILED_PRECONDITION",
                       f"{contact_id} has no sent invitation on {meeting.meeting_reference}; invite the contact "
                       f"first", "contact_id")
        if invitation.role == "ORGANIZER":
            self._fail(409, "FAILED_PRECONDITION",
                       "The organizer's own response cannot be recorded here", "contact_id")
        correcting = invitation.response != "needsAction"
        if correcting and (not isinstance(correction_reason, str) or not correction_reason.strip()):
            self._fail(400, "INVALID_ARGUMENT",
                       f"correction_reason is required to change the existing verdict "
                       f"{invitation.response} on {meeting.meeting_reference}", "correction_reason")
        invitation.response_history.append(ResponseEntry(
            response=response,
            responded_at=self.config.current_time,
            response_comment=comment,
            proposed_new_time=proposed,
            correction_reason=correction_reason,
        ))
        invitation.response = response
        invitation.responded_at = None if response == "needsAction" else self.config.current_time
        invitation.response_comment = comment
        invitation.proposed_new_time = proposed
        if correcting:
            invitation.revision += 1
        self._hist(meeting, "response_recorded", None, None,
                   f"{contact_id} response {response}" + (f": {correction_reason}" if correction_reason else ""))
        return {
            "meeting_reference": meeting.meeting_reference,
            "sequence": meeting.sequence,
            "invitation": self._invitation_dict(invitation),
        }

    @tool
    @_envelope
    def add_agenda_item(
        self,
        meeting_reference: str,
        title: str,
        citations: List[CitationDict],
        presenter_contact_id: Optional[str] = None,
    ) -> dict:
        """Append an agenda line carrying the peer citations that name an exact case record.

        Args:
            meeting_reference: Meeting receiving the item, e.g. MTG-119.
            title: Agenda line text, e.g. "Confirm scope change TAM-SC-014".
            citations: Non-empty [{reference_kind, reference, version?}]; reference_kind is TASK, DECISION,
                DOCUMENT or WIKI_PAGE, reference is the peer identifier verbatim, and version is required for
                WIKI_PAGE and optional for DOCUMENT.
            presenter_contact_id: Optional Contact id of the presenter from get_desk_context.

        Returns:
            {meeting_reference, sequence, agenda_item}: the new item at its position with its citations and empty
            history. A cancelled meeting, a missing wiki version or a decision that is not APPROVED (change
            review) or not SUSPENDED/WITHDRAWN (re-baseline) is refused.
        """
        meeting = self._open_meeting(meeting_reference)
        if not isinstance(title, str) or not title.strip():
            self._fail(400, "INVALID_ARGUMENT", "title must be a non-empty string", "title")
        if presenter_contact_id is not None and (not isinstance(presenter_contact_id, str)
                                                 or presenter_contact_id not in self.config.contacts):
            self._fail(400, "INVALID_ARGUMENT",
                       f"Unknown presenter_contact_id {presenter_contact_id!r}", "presenter_contact_id")
        parsed = self._citations(citations)
        guests = [i.contact_id for i in meeting.invitations if i.invitation_status == "sent"]
        active_citations = [c for item in meeting.agenda_items if item.status == "active" for c in item.citations]
        self._decision_gate(meeting.kind, active_citations + parsed, guests, field="citations",
                            require_decision=True)
        position = max([item.position for item in meeting.agenda_items], default=0) + 1
        number = meeting.meeting_reference.replace(self.config.desk.meeting_reference_prefix, "")
        item = AgendaItem(
            item_id=f"AG-{number}-{position}",
            meeting_reference=meeting.meeting_reference,
            position=position,
            title=title,
            presenter_contact_id=presenter_contact_id,
            citations=parsed,
        )
        meeting.agenda_items.append(item)
        self._hist(meeting, "agenda_item_added", None, None, f"added agenda position {position}")
        return {
            "meeting_reference": meeting.meeting_reference,
            "sequence": meeting.sequence,
            "agenda_item": self._agenda_dict(item),
        }

    @tool
    @_envelope
    def update_agenda_item(
        self,
        meeting_reference: str,
        position: int,
        change_reason: str,
        title: Optional[str] = None,
        presenter_contact_id: Optional[str] = None,
        citations: Optional[List[CitationDict]] = None,
    ) -> dict:
        """Correct an agenda line whose title, presenter or citation was mis-keyed, keeping the prior values.

        Args:
            meeting_reference: Meeting owning the item, e.g. MTG-119.
            position: 1-based position of the item to correct, as shown in get_meeting.
            change_reason: Why the item is corrected, e.g. "wiki page version 4 published after booking".
            title: Corrected agenda line text; omit to keep.
            presenter_contact_id: Corrected presenter Contact id; omit to keep.
            citations: Replacement citation list [{reference_kind, reference, version?}]; omit to keep the
                current citations. WIKI_PAGE needs a version.

        Returns:
            {meeting_reference, sequence, agenda_item}: the corrected item with the prior title, presenter and
            citation list in its history. A withdrawn item, a missing position or a failed decision gate is
            refused with no state change.
        """
        meeting = self._open_meeting(meeting_reference)
        if not isinstance(position, int) or isinstance(position, bool):
            self._fail(400, "INVALID_ARGUMENT", "position must be an integer", "position")
        if not isinstance(change_reason, str) or not change_reason.strip():
            self._fail(400, "INVALID_ARGUMENT", "change_reason must be a non-empty string", "change_reason")
        item = next((a for a in meeting.agenda_items if a.position == position), None)
        if item is None:
            self._fail(400, "INVALID_ARGUMENT",
                       f"position {position} does not exist on {meeting.meeting_reference}", "position")
        if item.status != "active":
            self._fail(409, "FAILED_PRECONDITION",
                       f"Agenda item at position {position} on {meeting.meeting_reference} is withdrawn",
                       "position")
        if title is None and presenter_contact_id is None and citations is None:
            self._fail(400, "INVALID_ARGUMENT",
                       "Supply at least one of title, presenter_contact_id or citations", "title")
        if title is not None and (not isinstance(title, str) or not title.strip()):
            self._fail(400, "INVALID_ARGUMENT", "title must be a non-empty string", "title")
        if presenter_contact_id is not None and (not isinstance(presenter_contact_id, str)
                                                 or presenter_contact_id not in self.config.contacts):
            self._fail(400, "INVALID_ARGUMENT",
                       f"Unknown presenter_contact_id {presenter_contact_id!r}", "presenter_contact_id")
        parsed = self._citations(citations) if citations is not None else None
        guests = [i.contact_id for i in meeting.invitations if i.invitation_status == "sent"]
        other_citations = [c for other in meeting.agenda_items
                           if other.status == "active" and other is not item for c in other.citations]
        self._decision_gate(meeting.kind, other_citations + (parsed if parsed is not None else item.citations),
                            guests, field="citations", require_decision=True)
        before = AgendaSnapshot(title=item.title, presenter_contact_id=item.presenter_contact_id,
                                citations=[c.model_copy(deep=True) for c in item.citations])
        changed = []
        if title is not None and title != item.title:
            item.title = title
            changed.append("title")
        if presenter_contact_id is not None and presenter_contact_id != item.presenter_contact_id:
            item.presenter_contact_id = presenter_contact_id
            changed.append("presenter")
        if parsed is not None:
            item.citations = parsed
            changed.append("citations")
        if not changed:
            self._fail(400, "INVALID_ARGUMENT", "No agenda field differs from the stored item", "title")
        after = AgendaSnapshot(title=item.title, presenter_contact_id=item.presenter_contact_id,
                               citations=[c.model_copy(deep=True) for c in item.citations])
        item.history.append(AgendaHistoryEntry(
            changed_at=self.config.current_time,
            changed_by_contact_id=self.config.desk.operator_contact_id,
            change=("citations_replaced" if changed == ["citations"] else "_".join(changed) + "_replaced"),
            before=before,
            after=after,
            reason=change_reason,
        ))
        self._hist(meeting, "agenda_item_updated", None, None,
                   f"corrected agenda position {position}: {change_reason}")
        return {
            "meeting_reference": meeting.meeting_reference,
            "sequence": meeting.sequence,
            "agenda_item": self._agenda_dict(item),
        }

    @tool
    @_envelope
    def withdraw_agenda_item(self, meeting_reference: str, position: int, reason: str) -> dict:
        """Retire an agenda line while keeping its text, citations and history readable.

        Args:
            meeting_reference: Meeting owning the item, e.g. MTG-119.
            position: 1-based position of the item to withdraw.
            reason: Why the item is withdrawn, e.g. "decision D-7 withdrawn pending finance sign-off".

        Returns:
            {meeting_reference, sequence, agenda_item}: the item with status withdrawn and its withdrawn_reason.
            Later positions keep their numbers so citations still address the same lines; an already withdrawn
            item or a cancelled meeting is refused.
        """
        meeting = self._open_meeting(meeting_reference)
        if not isinstance(position, int) or isinstance(position, bool):
            self._fail(400, "INVALID_ARGUMENT", "position must be an integer", "position")
        if not isinstance(reason, str) or not reason.strip():
            self._fail(400, "INVALID_ARGUMENT", "reason must be a non-empty string", "reason")
        item = next((a for a in meeting.agenda_items if a.position == position), None)
        if item is None:
            self._fail(400, "INVALID_ARGUMENT",
                       f"position {position} does not exist on {meeting.meeting_reference}", "position")
        if item.status == "withdrawn":
            self._fail(409, "FAILED_PRECONDITION",
                       f"Agenda item at position {position} on {meeting.meeting_reference} is already withdrawn",
                       "position")
        item.status = "withdrawn"
        item.withdrawn_reason = reason
        self._hist(meeting, "agenda_item_withdrawn", None, None,
                   f"withdrew agenda position {position}: {reason}")
        return {
            "meeting_reference": meeting.meeting_reference,
            "sequence": meeting.sequence,
            "agenda_item": self._agenda_dict(item),
        }

    def _minutes_inputs(self, meeting: Meeting, held, attendance, discussion, decisions, action_items):
        if not isinstance(held, bool):
            self._fail(400, "INVALID_ARGUMENT", "held must be a boolean", "held")
        if not isinstance(discussion, str) or not discussion.strip():
            self._fail(400, "INVALID_ARGUMENT", "discussion must be a non-empty string", "discussion")
        if not isinstance(attendance, list):
            self._fail(400, "INVALID_ARGUMENT",
                       "attendance must be a list of {contact_id, attendance, joined_at?}", "attendance")
        sent = {i.contact_id for i in meeting.invitations if i.invitation_status == "sent"}
        lines: List[AttendanceLine] = []
        seen: List[str] = []
        for index, entry in enumerate(attendance):
            if not isinstance(entry, dict):
                self._fail(400, "INVALID_ARGUMENT", f"attendance[{index}] must be an object", "attendance")
            contact_id = entry.get("contact_id")
            code = entry.get("attendance")
            joined_at = entry.get("joined_at")
            if not isinstance(contact_id, str) or not contact_id:
                self._fail(400, "INVALID_ARGUMENT",
                           f"attendance[{index}].contact_id must be a non-empty string", "attendance")
            if contact_id not in self.config.contacts:
                self._fail(400, "INVALID_ARGUMENT",
                           f"attendance[{index}].contact_id {contact_id} is not a known contact", "attendance")
            if code not in ("attended", "absent", "excused"):
                self._fail(400, "INVALID_ARGUMENT",
                           f"attendance[{index}].attendance must be attended, absent or excused", "attendance")
            if contact_id not in sent:
                self._fail(409, "FAILED_PRECONDITION",
                           f"Attendance names {contact_id}, who holds no sent invitation on "
                           f"{meeting.meeting_reference}", "attendance")
            if contact_id in seen:
                self._fail(400, "INVALID_ARGUMENT",
                           f"attendance names {contact_id} more than once", "attendance")
            if joined_at is not None:
                if not isinstance(joined_at, str) or not joined_at:
                    self._fail(400, "INVALID_ARGUMENT",
                               f"attendance[{index}].joined_at must be an RFC 3339 string or null", "attendance")
                try:
                    self._parse_utc(joined_at)
                except ValueError:
                    self._fail(400, "INVALID_ARGUMENT",
                               f"attendance[{index}].joined_at must be an RFC 3339 instant", "attendance")
            seen.append(contact_id)
            lines.append(AttendanceLine(contact_id=contact_id, attendance=code, joined_at=joined_at))

        decision_rows: List[DecisionLine] = []
        if decisions is not None:
            if not isinstance(decisions, list):
                self._fail(400, "INVALID_ARGUMENT", "decisions must be a list", "decisions")
            for index, entry in enumerate(decisions):
                if not isinstance(entry, dict):
                    self._fail(400, "INVALID_ARGUMENT", f"decisions[{index}] must be an object", "decisions")
                reference = entry.get("decision_reference")
                summary = entry.get("summary")
                state = entry.get("state")
                if not isinstance(reference, str) or not reference:
                    self._fail(400, "INVALID_ARGUMENT",
                               f"decisions[{index}].decision_reference must be a non-empty string", "decisions")
                if not isinstance(summary, str) or not summary.strip():
                    self._fail(400, "INVALID_ARGUMENT",
                               f"decisions[{index}].summary must be a non-empty string", "decisions")
                if state not in DECISION_STATES:
                    self._fail(400, "INVALID_ARGUMENT",
                               f"decisions[{index}].state must be one of {', '.join(DECISION_STATES)}",
                               "decisions")
                decision_rows.append(DecisionLine(decision_reference=reference, summary=summary, state=state))

        action_rows: List[ActionItem] = []
        if action_items is not None:
            if not isinstance(action_items, list):
                self._fail(400, "INVALID_ARGUMENT", "action_items must be a list", "action_items")
            for index, entry in enumerate(action_items):
                if not isinstance(entry, dict):
                    self._fail(400, "INVALID_ARGUMENT", f"action_items[{index}] must be an object", "action_items")
                description = entry.get("description")
                owner = entry.get("owner_contact_id")
                due = entry.get("due_date")
                task_key = entry.get("task_key")
                if not isinstance(description, str) or not description.strip():
                    self._fail(400, "INVALID_ARGUMENT",
                               f"action_items[{index}].description must be a non-empty string", "action_items")
                if not isinstance(owner, str) or owner not in self.config.contacts:
                    self._fail(400, "INVALID_ARGUMENT",
                               f"action_items[{index}].owner_contact_id {owner!r} is not a known contact",
                               "action_items")
                self._date(due, f"action_items[{index}].due_date")
                if task_key is not None and (not isinstance(task_key, str) or not task_key):
                    self._fail(400, "INVALID_ARGUMENT",
                               f"action_items[{index}].task_key must be a non-empty string or null",
                               "action_items")
                action_rows.append(ActionItem(description=description, owner_contact_id=owner,
                                              due_date=due, task_key=task_key))
        return held, lines, discussion, decision_rows, action_rows

    def _require_started(self, meeting: Meeting) -> None:
        if self._parse_utc(meeting.start_utc) > self._now():
            self._fail(409, "FAILED_PRECONDITION",
                       f"Minutes cannot be staged before {meeting.meeting_reference} starts at "
                       f"{meeting.start_utc}", "meeting_reference")

    @tool
    @_envelope
    def stage_minutes(
        self,
        meeting_reference: str,
        held: bool,
        attendance: List[Dict[str, str]],
        discussion: str,
        decisions: Optional[List[Dict[str, str]]] = None,
        action_items: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Author the minutes of a meeting that has already started, creating version 1 as a draft.

        Args:
            meeting_reference: Meeting the minutes belong to, e.g. MTG-118 or MTG-119.
            held: Whether the meeting was held as booked; must be false for a cancelled meeting.
            attendance: Lines [{contact_id, attendance, joined_at?}] with attendance attended, absent or excused;
                each contact must hold a sent invitation on the meeting.
            discussion: Free-text summary of what was discussed.
            decisions: Lines [{decision_reference, summary, state}] with state APPROVED, SUSPENDED or
                WITHDRAWN; recording a line does not change the standing mirror.
            action_items: Lines [{description, owner_contact_id, due_date, task_key?}] with due_date a Denver
                calendar date and task_key the peer task key such as MP-148.

        Returns:
            The draft minutes record with meeting_reference, version, status draft, the stored lines and null
            issued_at. A meeting that has not started, an outstanding draft or an attendance line for a
            withdrawn invitation is refused with no state change.
        """
        meeting = self._meeting(meeting_reference)
        self._require_started(meeting)
        if any(record.status == "draft" for record in meeting.minutes):
            draft = max((r for r in meeting.minutes if r.status == "draft"), key=lambda r: r.version)
            self._fail(409, "FAILED_PRECONDITION",
                       f"Draft minutes version {draft.version} of {meeting.meeting_reference} is outstanding; "
                       f"issue it or withdraw it before staging another", "meeting_reference")
        if meeting.status == "cancelled" and held:
            self._fail(409, "FAILED_PRECONDITION",
                       f"Meeting {meeting.meeting_reference} is cancelled; minutes may only be a cancellation "
                       f"note with held false", "held")
        issued = [r for r in meeting.minutes if r.status == "issued"]
        if issued:
            self._fail(409, "FAILED_PRECONDITION",
                       f"{meeting.meeting_reference} already has issued minutes version "
                       f"{max(r.version for r in issued)}; correct it with revise_minutes", "meeting_reference")
        next_version = max([r.version for r in meeting.minutes], default=0) + 1
        held, lines, discussion, decision_rows, action_rows = self._minutes_inputs(
            meeting, held, attendance, discussion, decisions, action_items)
        record = MinutesRecord(
            meeting_reference=meeting.meeting_reference,
            version=next_version,
            status="draft",
            held=held,
            attendance=lines,
            discussion=discussion,
            decisions=decision_rows,
            action_items=action_rows,
        )
        meeting.minutes.append(record)
        self._hist(meeting, "minutes_staged", None, None, f"staged minutes version {next_version}")
        return self._minutes_dict(record)

    @tool
    @_envelope
    def issue_minutes(self, meeting_reference: str, version: int) -> dict:
        """Freeze a staged draft as an immutable numbered minutes version.

        Args:
            meeting_reference: Meeting whose draft is issued, e.g. MTG-119.
            version: Draft version number to issue, e.g. 1.

        Returns:
            The issued minutes record with status issued, issued_at, issued_by_contact_id and the prior version
            marked superseded when this version supersedes it. A meeting that has not started, a version that is
            not a draft, or attendance naming a withdrawn invitee is refused.
        """
        meeting = self._meeting(meeting_reference)
        if not isinstance(version, int) or isinstance(version, bool):
            self._fail(400, "INVALID_ARGUMENT", "version must be an integer", "version")
        record = next((r for r in meeting.minutes if r.version == version), None)
        if record is None:
            self._fail(404, "NOT_FOUND",
                       f"{meeting.meeting_reference} has no minutes version {version}", "version")
        if record.status != "draft":
            self._fail(409, "FAILED_PRECONDITION",
                       f"Minutes version {version} of {meeting.meeting_reference} is {record.status}, not a draft",
                       "version")
        self._require_started(meeting)
        if meeting.status == "cancelled" and (record.held or record.decisions):
            self._fail(409, "FAILED_PRECONDITION",
                       f"Meeting {meeting.meeting_reference} is cancelled; only a cancellation note (held false, no "
                       f"decisions) may be issued", "version")
        sent = {i.contact_id for i in meeting.invitations if i.invitation_status == "sent"}
        for line in record.attendance:
            if line.contact_id not in sent:
                self._fail(409, "FAILED_PRECONDITION",
                           f"Attendance names {line.contact_id}, whose invitation on "
                           f"{meeting.meeting_reference} was withdrawn", "attendance")
        record.status = "issued"
        record.issued_at = self.config.current_time
        record.issued_by_contact_id = self.config.desk.operator_contact_id
        if record.supersedes_version is not None:
            prior = next((r for r in meeting.minutes if r.version == record.supersedes_version), None)
            if prior is not None and prior.status == "issued":
                prior.status = "superseded"
                prior.superseded_by_version = record.version
        self._hist(meeting, "minutes_issued", None, None, f"issued minutes version {version}")
        return self._minutes_dict(record)

    @tool
    @_envelope
    def revise_minutes(
        self,
        meeting_reference: str,
        correction_reason: str,
        held: bool,
        attendance: List[Dict[str, str]],
        discussion: str,
        decisions: Optional[List[Dict[str, str]]] = None,
        action_items: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Correct issued minutes by authoring version n+1 that cites the reason, leaving version n readable.

        Args:
            meeting_reference: Meeting whose minutes are corrected, e.g. MTG-118.
            correction_reason: Why this version replaces the previous one, e.g. "due date corrected to
                2026-07-31".
            held: Corrected held flag.
            attendance: Corrected attendance lines [{contact_id, attendance, joined_at?}].
            discussion: Corrected discussion text.
            decisions: Corrected decision lines [{decision_reference, summary, state}].
            action_items: Corrected action items [{description, owner_contact_id, due_date, task_key?}].

        Returns:
            The new draft minutes record with version n+1, supersedes_version pointing at the highest issued
            version and the correction_reason. The prior version is untouched until the new one is issued; a
            meeting with no issued version is refused.
        """
        meeting = self._meeting(meeting_reference)
        if not isinstance(correction_reason, str) or not correction_reason.strip():
            self._fail(400, "INVALID_ARGUMENT", "correction_reason must be a non-empty string",
                       "correction_reason")
        if any(record.status == "draft" for record in meeting.minutes):
            draft = max((r for r in meeting.minutes if r.status == "draft"), key=lambda r: r.version)
            self._fail(409, "FAILED_PRECONDITION",
                       f"Version {draft.version} of {meeting.meeting_reference} is still a draft; issue or withdraw "
                       f"it before revising", "meeting_reference")
        issued = [r for r in meeting.minutes if r.status == "issued"]
        if not issued:
            self._fail(409, "FAILED_PRECONDITION",
                       f"{meeting.meeting_reference} has no issued minutes to revise; stage and issue minutes "
                       f"first", "meeting_reference")
        latest = max(issued, key=lambda r: r.version)
        self._require_started(meeting)
        if meeting.status == "cancelled" and held:
            self._fail(409, "FAILED_PRECONDITION",
                       f"Meeting {meeting.meeting_reference} is cancelled; minutes may only be a cancellation note "
                       f"with held false", "held")
        held, lines, discussion, decision_rows, action_rows = self._minutes_inputs(
            meeting, held, attendance, discussion, decisions, action_items)
        next_version = max(r.version for r in meeting.minutes) + 1
        record = MinutesRecord(
            meeting_reference=meeting.meeting_reference,
            version=next_version,
            status="draft",
            held=held,
            attendance=lines,
            discussion=discussion,
            decisions=decision_rows,
            action_items=action_rows,
            correction_reason=correction_reason,
            supersedes_version=latest.version,
        )
        meeting.minutes.append(record)
        self._hist(meeting, "minutes_staged", None, None,
                   f"staged minutes version {record.version} superseding version {latest.version}")
        return self._minutes_dict(record)

    @tool
    @_envelope
    def withdraw_minutes(self, meeting_reference: str, version: int, reason: str) -> dict:
        """Retire a minutes version, recording the reason while keeping its text readable.

        Args:
            meeting_reference: Meeting whose minutes version is withdrawn, e.g. MTG-119.
            version: Version number to withdraw.
            reason: Why the version is withdrawn, e.g. "meeting cancelled; cancellation note issued instead".

        Returns:
            The withdrawn minutes record with status withdrawn and withdrawal_reason, its text still readable. A
            version already withdrawn or superseded by a later version is refused, and withdrawing a draft lets
            the meeting be re-staged.
        """
        meeting = self._meeting(meeting_reference)
        if not isinstance(version, int) or isinstance(version, bool):
            self._fail(400, "INVALID_ARGUMENT", "version must be an integer", "version")
        if not isinstance(reason, str) or not reason.strip():
            self._fail(400, "INVALID_ARGUMENT", "reason must be a non-empty string", "reason")
        record = next((r for r in meeting.minutes if r.version == version), None)
        if record is None:
            self._fail(404, "NOT_FOUND",
                       f"{meeting.meeting_reference} has no minutes version {version}", "version")
        if record.status == "withdrawn":
            self._fail(409, "FAILED_PRECONDITION",
                       f"Minutes version {version} of {meeting.meeting_reference} is already withdrawn", "version")
        if record.status == "superseded":
            self._fail(409, "FAILED_PRECONDITION",
                       f"Version {version} of {meeting.meeting_reference} is superseded by version "
                       f"{record.superseded_by_version} and cannot be withdrawn", "version")
        later = [r for r in meeting.minutes if r.supersedes_version == version and r.status != "withdrawn"]
        if later:
            self._fail(409, "FAILED_PRECONDITION",
                       f"Version {version} of {meeting.meeting_reference} is superseded by version "
                       f"{max(r.version for r in later)} and cannot be withdrawn", "version")
        record.status = "withdrawn"
        record.withdrawal_reason = reason
        self._hist(meeting, "minutes_withdrawn", None, None,
                   f"withdrew minutes version {version}: {reason}")
        return self._minutes_dict(record)


TOOL_CLASS = MeetingDesk
