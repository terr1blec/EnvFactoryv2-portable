"""SessionBoard: the program manager's versioned schedule of record.

SessionBoard holds the 2026 Watershed Practice Forum meetings, pins the peer-owned
SpeakerDesk visit references and VenueBook room booking references, and publishes
numbered immutable schedule versions.  Every write appends one revision; published
versions are never edited.
"""

import functools
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Constants and closed code sets
# --------------------------------------------------------------------------- #

TIME_ZONE = "America/Indiana/Indianapolis"
UTC_OFFSET = "-04:00"
FORUM_START_DATE = "2026-08-06"
FORUM_END_DATE = "2026-08-07"
FORUM_DATES = (FORUM_START_DATE, FORUM_END_DATE)
INITIAL_TIME = "2026-07-20T14:00:00+00:00"
_OFFSET = timezone(timedelta(hours=-4))

KEYNOTE_REFERENCE = "watershed-2026-keynote@kettler.example.edu"
ROUNDTABLE_REFERENCE = "watershed-2026-roundtable@kettler.example.edu"
_OPENING_RECORDED_AT = "2026-07-14T15:00:00Z"
_OPENING_PUBLISHED_AT = "2026-07-20T14:00:00Z"

MeetingKind = Literal["KEYNOTE", "ROUNDTABLE", "BRIEFING"]
SessionStatus = Literal["SCHEDULED", "CANCELLED"]
ChangeType = Literal[
    "CREATION",
    "PIN",
    "MOVE",
    "CORRECTION",
    "PLACES_CHANGE",
    "CANCELLATION",
    "REINSTATEMENT",
]
ReasonCode = Literal[
    "SPEAKER_REQUEST",
    "PROGRAMME_REVISION",
    "ROOM_CHANGE",
    "VISIT_WITHDRAWN",
    "ROOM_BOOKING_RELEASED",
    "MIS_KEYED",
    "RAIL_TIMETABLE_CHANGE",
]
VisitStanding = Literal["ACTIVE", "WITHDRAWN"]
BookingStatus = Literal["PROVISIONAL", "CONFIRMED", "RELEASED"]
VersionStatus = Literal["CURRENT", "SUPERSEDED"]

MEETING_KINDS = ["KEYNOTE", "ROUNDTABLE", "BRIEFING"]
SESSION_STATUSES = ["SCHEDULED", "CANCELLED"]
CHANGE_TYPES = [
    "CREATION",
    "PIN",
    "MOVE",
    "CORRECTION",
    "PLACES_CHANGE",
    "CANCELLATION",
    "REINSTATEMENT",
]
REASON_CODES = [
    "SPEAKER_REQUEST",
    "PROGRAMME_REVISION",
    "ROOM_CHANGE",
    "VISIT_WITHDRAWN",
    "ROOM_BOOKING_RELEASED",
    "MIS_KEYED",
    "RAIL_TIMETABLE_CHANGE",
]
BLOCKING_FINDING_CODES = [
    "UNPINNED_ROOM",
    "UNPINNED_VISIT",
    "VISIT_NOT_ACTIVE",
    "PINNED_REFERENCE_VOIDED",
    "ROOM_BOOKING_RELEASED",
    "SESSION_OUTSIDE_BOOKED_WINDOW",
    "PLACES_EXCEED_CAPACITY",
    "ROOM_OVERLAP",
    "VISIT_DOUBLE_BOOKED",
    "OUTSIDE_FORUM_WINDOW",
    "NO_CHANGE_SINCE_VERSION",
]

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}$")


# --------------------------------------------------------------------------- #
# Small pure helpers
# --------------------------------------------------------------------------- #


def _derive_utc(local_date: str, local_time: str) -> str:
    """Derive the UTC instant of a local wall-clock time in the forum time zone."""
    day = date.fromisoformat(local_date)
    hour = int(local_time[0:2])
    minute = int(local_time[3:5])
    instant = datetime(day.year, day.month, day.day, hour, minute, tzinfo=_OFFSET)
    return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _valid_date(value: str) -> bool:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _valid_time(value: str) -> bool:
    if not isinstance(value, str) or not _TIME_RE.match(value):
        return False
    hour, minute = int(value[0:2]), int(value[3:5])
    return 0 <= hour <= 23 and 0 <= minute <= 59


def _minutes(value: str) -> int:
    return int(value[0:2]) * 60 + int(value[3:5])


def _finding(
    code: str,
    reference: Optional[str],
    detail: str,
    severity: str = "BLOCKING",
    conflicting: Optional[str] = None,
) -> Dict[str, Any]:
    item: Dict[str, Any] = {
        "code": code,
        "severity": severity,
        "session_reference": reference,
        "detail": detail,
    }
    if conflicting is not None:
        item["conflicting_session_reference"] = conflicting
    return item


class _Refusal(Exception):
    """Internal control-flow exception carrying the public error envelope."""

    def __init__(
        self,
        code: str,
        message: str,
        field: Optional[str] = None,
        **extra: Any,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def envelope(self) -> Dict[str, Any]:
        error: Dict[str, Any] = {
            "code": self.code,
            "message": self.message,
            "field": self.field,
        }
        error.update(self.extra)
        return {"error": error}


def _guarded(method: Any) -> Any:
    @functools.wraps(method)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Dict[str, Any]:
        try:
            return method(self, *args, **kwargs)
        except _Refusal as refusal:
            return refusal.envelope()
        except ValidationError as exc:
            return {
                "error": {
                    "code": "INVALID_ARGUMENT",
                    "message": str(exc)[:500],
                    "field": None,
                }
            }

    return wrapper


def _require_int(value: Any, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", field + " must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT", field + " must be at least " + str(minimum) + ".", field
        )
    return value


def _require_str(value: Any, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", field + " must be a string.", field)
    return value


def _require_choice(value: Any, field: str, allowed: List[str]) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal(
            "INVALID_ARGUMENT",
            field + " must be one of: " + ", ".join(allowed) + ".",
            field,
        )
    return value


def _require_flag(value: Any, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", field + " must be a boolean.", field)
    return value


# --------------------------------------------------------------------------- #
# Pydantic state models
# --------------------------------------------------------------------------- #


class Meeting(BaseModel):
    session_reference: str = Field(
        description="Stable UID-form identifier, assigned once and never reissued."
    )
    session_status: SessionStatus = Field(
        description="SCHEDULED or CANCELLED as carried by the current revision."
    )
    current_revision_number: int = Field(
        ge=1, description="Number of the latest SessionRevision."
    )
    created_at: str = Field(description="ISO-8601 UTC creation timestamp.")
    updated_at: str = Field(
        description="ISO-8601 UTC timestamp of the most recent revision."
    )


class SessionRevision(BaseModel):
    revision_id: str = Field(
        description="Row key: '<session_reference>#<revision_number>'."
    )
    session_reference: str = Field(description="The meeting this revision belongs to.")
    revision_number: int = Field(ge=1, description="Monotonic per session, from 1.")
    supersedes_revision_number: Optional[int] = Field(
        default=None, description="The revision this one replaces; null on revision 1."
    )
    recorded_at: str = Field(description="ISO-8601 UTC stamp of recording.")
    session_status: SessionStatus = Field(
        description="SCHEDULED or CANCELLED as carried by this revision."
    )
    change_type: ChangeType = Field(description="Why this revision exists.")
    change_reason_code: Optional[ReasonCode] = Field(
        default=None, description="Caller reason code; null on CREATION."
    )
    note: Optional[str] = Field(default=None, description="Optional internal note.")
    meeting_kind: MeetingKind = Field(description="KEYNOTE, ROUNDTABLE or BRIEFING.")
    title: str = Field(description="Public title.")
    public_summary: Optional[str] = Field(default=None, description="Public blurb.")
    local_date: str = Field(description="Local date YYYY-MM-DD inside the forum window.")
    start_local_time: str = Field(description="Local start HH:MM, 24-hour.")
    end_local_time: str = Field(description="Local non-inclusive end HH:MM, same date.")
    time_zone: str = Field(default=TIME_ZONE, description="Forum time zone.")
    start_at_utc: str = Field(description="Derived UTC start instant.")
    end_at_utc: str = Field(description="Derived UTC end instant.")
    room_booking_reference: Optional[str] = Field(
        default=None, description="Pinned VenueBook room booking reference."
    )
    room_name: Optional[str] = Field(
        default=None, description="Display copy of the pinned room name."
    )
    visit_reference: Optional[str] = Field(
        default=None, description="Pinned SpeakerDesk visit reference."
    )
    speaker_display_name: Optional[str] = Field(
        default=None, description="Display copy of the pinned speaker name."
    )
    places: Optional[int] = Field(
        default=None, description="Program-side published place count."
    )
    previous_local_date: Optional[str] = Field(
        default=None, description="MOVE only: local date before the move."
    )
    previous_start_local_time: Optional[str] = Field(
        default=None, description="MOVE only: start time before the move."
    )
    previous_end_local_time: Optional[str] = Field(
        default=None, description="MOVE only: end time before the move."
    )
    previous_room_booking_reference: Optional[str] = Field(
        default=None, description="MOVE only: room booking reference before the move."
    )
    previous_room_name: Optional[str] = Field(
        default=None, description="MOVE only: room name before the move."
    )


class VisitPriorRead(BaseModel):
    visit_version_number: int = Field(ge=1, description="Version of the earlier read.")
    speaker_display_name: str = Field(description="Speaker name as read then.")
    visit_standing: VisitStanding = Field(description="Standing as read then.")
    received_at: str = Field(description="When that read was recorded, ISO-8601 UTC.")
    voided_at: Optional[str] = Field(default=None, description="When it was voided.")
    void_reason_code: Optional[ReasonCode] = Field(
        default=None, description="Reason the earlier read was voided."
    )


class BookedWindowLine(BaseModel):
    local_date: str = Field(description="Booked local date YYYY-MM-DD.")
    start_local_time: str = Field(description="Booked window start HH:MM.")
    end_local_time: str = Field(description="Booked window non-inclusive end HH:MM.")


class RoomPriorRead(BaseModel):
    booking_version_number: int = Field(
        ge=1, description="Version of the earlier read."
    )
    room_code: str = Field(description="Room code as read then.")
    room_name: str = Field(description="Room name as read then.")
    capacity: int = Field(ge=1, description="Capacity as read then.")
    booking_status: BookingStatus = Field(description="Booking status as read then.")
    booked_window_lines: List[BookedWindowLine] = Field(
        default_factory=list, description="Booked window lines as read then."
    )
    received_at: str = Field(description="When that read was recorded, ISO-8601 UTC.")
    voided_at: Optional[str] = Field(default=None, description="When it was voided.")
    void_reason_code: Optional[ReasonCode] = Field(
        default=None, description="Reason the earlier read was voided."
    )


class VisitMirror(BaseModel):
    visit_reference: str = Field(description="SpeakerDesk visit reference as read.")
    speaker_display_name: str = Field(description="Speaker name as read.")
    visit_version_number: int = Field(ge=1, description="Version of SpeakerDesk read.")
    visit_standing: VisitStanding = Field(description="ACTIVE or WITHDRAWN as read.")
    received_at: str = Field(description="ISO-8601 UTC stamp of the read.")
    is_voided: bool = Field(default=False, description="True once retired by voiding.")
    void_reason_code: Optional[ReasonCode] = Field(
        default=None, description="Reason code of the void."
    )
    voided_at: Optional[str] = Field(default=None, description="ISO-8601 UTC void stamp.")
    prior_reads: List[VisitPriorRead] = Field(
        default_factory=list, description="Append-only trail of earlier reads and voids."
    )


class RoomBookingMirror(BaseModel):
    room_booking_reference: str = Field(
        description="VenueBook room booking reference as read."
    )
    room_code: str = Field(description="VenueBook short room code.")
    room_name: str = Field(description="Room name as read.")
    capacity: int = Field(ge=1, description="Seat capacity as read.")
    delivery_address: str = Field(description="Delivery address carried by the booking.")
    booking_status: BookingStatus = Field(
        description="PROVISIONAL, CONFIRMED or RELEASED as read."
    )
    booking_version_number: int = Field(ge=1, description="Version of VenueBook read.")
    booked_window_lines: List[BookedWindowLine] = Field(
        default_factory=list, description="Booked window lines as read."
    )
    received_at: str = Field(description="ISO-8601 UTC stamp of the read.")
    is_voided: bool = Field(default=False, description="True once retired by voiding.")
    void_reason_code: Optional[ReasonCode] = Field(
        default=None, description="Reason code of the void."
    )
    voided_at: Optional[str] = Field(default=None, description="ISO-8601 UTC void stamp.")
    prior_reads: List[RoomPriorRead] = Field(
        default_factory=list, description="Append-only trail of earlier reads and voids."
    )


class ScheduleVersion(BaseModel):
    schedule_version_number: int = Field(ge=1, description="Monotonic version number.")
    published_at: str = Field(description="ISO-8601 UTC publication stamp.")
    status: VersionStatus = Field(description="CURRENT or SUPERSEDED.")
    supersedes_schedule_version_number: Optional[int] = Field(
        default=None, description="The version this one replaced; null for version 1."
    )
    superseded_by_schedule_version_number: Optional[int] = Field(
        default=None, description="The version that replaced this one; null while CURRENT."
    )
    publication_note: Optional[str] = Field(
        default=None, description="Optional publisher note."
    )
    entry_count: int = Field(ge=0, description="Number of frozen entries in this version.")


class ScheduleEntry(BaseModel):
    entry_id: str = Field(
        description="Row key: '<schedule_version_number>#<session_reference>'."
    )
    schedule_version_number: int = Field(ge=1, description="Owning published version.")
    session_reference: str = Field(description="The meeting this entry snapshots.")
    revision_number: int = Field(ge=1, description="Session revision snapshotted.")
    meeting_kind: MeetingKind = Field(description="Kind as published.")
    title: str = Field(description="Public title as published.")
    public_summary: Optional[str] = Field(default=None, description="Public blurb.")
    local_date: str = Field(description="Local date as published.")
    start_local_time: str = Field(description="Local start as published.")
    end_local_time: str = Field(description="Local non-inclusive end as published.")
    time_zone: str = Field(default=TIME_ZONE, description="Forum time zone.")
    start_at_utc: str = Field(description="Derived UTC start as published.")
    end_at_utc: str = Field(description="Derived UTC end as published.")
    room_booking_reference: Optional[str] = Field(
        default=None, description="Room pin as published (operator view only)."
    )
    room_name: Optional[str] = Field(default=None, description="Room name as published.")
    visit_reference: Optional[str] = Field(
        default=None, description="Visit pin as published (operator view only)."
    )
    speaker_display_name: Optional[str] = Field(
        default=None, description="Speaker name as published."
    )
    places: Optional[int] = Field(default=None, description="Published place count.")
    entry_status: SessionStatus = Field(
        description="SCHEDULED or CANCELLED as published."
    )


# --------------------------------------------------------------------------- #
# Opening world fixtures
# --------------------------------------------------------------------------- #


def _opening_revision(
    reference: str,
    kind: str,
    title: str,
    summary: Optional[str],
    start: str,
    end: str,
    places: int,
) -> SessionRevision:
    return SessionRevision(
        revision_id=reference + "#1",
        session_reference=reference,
        revision_number=1,
        supersedes_revision_number=None,
        recorded_at=_OPENING_RECORDED_AT,
        session_status="SCHEDULED",
        change_type="CREATION",
        change_reason_code=None,
        note=None,
        meeting_kind=kind,
        title=title,
        public_summary=summary,
        local_date=FORUM_END_DATE,
        start_local_time=start,
        end_local_time=end,
        time_zone=TIME_ZONE,
        start_at_utc=_derive_utc(FORUM_END_DATE, start),
        end_at_utc=_derive_utc(FORUM_END_DATE, end),
        room_booking_reference=None,
        room_name=None,
        visit_reference=None,
        speaker_display_name=None,
        places=places,
    )


def _opening_revisions() -> Dict[str, SessionRevision]:
    keynote = _opening_revision(
        KEYNOTE_REFERENCE,
        "KEYNOTE",
        "Watershed Practice Forum - Keynote",
        None,
        "09:00",
        "10:00",
        40,
    )
    roundtable = _opening_revision(
        ROUNDTABLE_REFERENCE,
        "ROUNDTABLE",
        "Watershed Practice Forum - Practitioner Roundtable",
        "Practitioners and researchers on watershed monitoring practice.",
        "12:30",
        "13:30",
        20,
    )
    return {revision.revision_id: revision for revision in (keynote, roundtable)}


def _opening_sessions() -> Dict[str, Meeting]:
    sessions: Dict[str, Meeting] = {}
    for revision in _opening_revisions().values():
        sessions[revision.session_reference] = Meeting(
            session_reference=revision.session_reference,
            session_status="SCHEDULED",
            current_revision_number=1,
            created_at=_OPENING_RECORDED_AT,
            updated_at=_OPENING_RECORDED_AT,
        )
    return sessions


def _opening_versions() -> Dict[str, ScheduleVersion]:
    return {
        "1": ScheduleVersion(
            schedule_version_number=1,
            published_at=_OPENING_PUBLISHED_AT,
            status="CURRENT",
            supersedes_schedule_version_number=None,
            superseded_by_schedule_version_number=None,
            publication_note=None,
            entry_count=2,
        )
    }


def _opening_entries() -> Dict[str, ScheduleEntry]:
    entries: Dict[str, ScheduleEntry] = {}
    for revision in _opening_revisions().values():
        entry = ScheduleEntry(
            entry_id="1#" + revision.session_reference,
            schedule_version_number=1,
            session_reference=revision.session_reference,
            revision_number=revision.revision_number,
            meeting_kind=revision.meeting_kind,
            title=revision.title,
            public_summary=revision.public_summary,
            local_date=revision.local_date,
            start_local_time=revision.start_local_time,
            end_local_time=revision.end_local_time,
            time_zone=TIME_ZONE,
            start_at_utc=revision.start_at_utc,
            end_at_utc=revision.end_at_utc,
            room_booking_reference=None,
            room_name=None,
            visit_reference=None,
            speaker_display_name=None,
            places=revision.places,
            entry_status="SCHEDULED",
        )
        entries[entry.entry_id] = entry
    return entries


class MainModel(BaseModel):
    current_time: str = Field(
        default=INITIAL_TIME, description="Environment clock, ISO-8601 with offset."
    )
    sessions: Dict[str, Meeting] = Field(
        default_factory=_opening_sessions, description="Meetings keyed by session_reference."
    )
    session_revisions: Dict[str, SessionRevision] = Field(
        default_factory=_opening_revisions, description="Revisions keyed by revision_id."
    )
    visit_mirrors: Dict[str, VisitMirror] = Field(
        default_factory=dict, description="SpeakerDesk visit reads keyed by visit_reference."
    )
    room_booking_mirrors: Dict[str, RoomBookingMirror] = Field(
        default_factory=dict,
        description="VenueBook room booking reads keyed by room_booking_reference.",
    )
    schedule_versions: Dict[str, ScheduleVersion] = Field(
        default_factory=_opening_versions,
        description="Published versions keyed by str(schedule_version_number).",
    )
    schedule_entries: Dict[str, ScheduleEntry] = Field(
        default_factory=_opening_entries, description="Frozen entries keyed by entry_id."
    )


AUTHORING_POLICY = {
    "seed": [
        "/sessions",
        "/session_revisions",
        "/visit_mirrors",
        "/room_booking_mirrors",
        "/schedule_versions",
        "/schedule_entries",
    ],
    "advance": [],
    "protected": [],
    "collections": {
        "/sessions": {"key": "session_reference"},
        "/session_revisions": {"key": "revision_id"},
        "/visit_mirrors": {"key": "visit_reference"},
        "/room_booking_mirrors": {"key": "room_booking_reference"},
        "/schedule_entries": {"key": "entry_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links Seed/Advance could break; raise ValueError on a defect."""
    sessions = after.get("sessions") or {}
    revisions = after.get("session_revisions") or {}
    versions = after.get("schedule_versions") or {}
    entries = after.get("schedule_entries") or {}
    visits = after.get("visit_mirrors") or {}
    rooms = after.get("room_booking_mirrors") or {}

    for key, meeting in sessions.items():
        reference = meeting.get("session_reference")
        if reference != key:
            raise ValueError(
                "session row " + key + ": session_reference must equal its key, got "
                + str(reference)
            )
        numbers = sorted(
            revision.get("revision_number")
            for revision in revisions.values()
            if revision.get("session_reference") == key
        )
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                "session " + key + ": revision numbers must run 1..n, got " + str(numbers)
            )
        if meeting.get("current_revision_number") not in numbers:
            raise ValueError(
                "session " + key + ": current_revision_number "
                + str(meeting.get("current_revision_number"))
                + " has no revision row"
            )

    for key, revision in revisions.items():
        reference = revision.get("session_reference")
        if reference not in sessions:
            raise ValueError(
                "revision " + key + ": session_reference " + str(reference)
                + " does not name a meeting"
            )
        if key != str(reference) + "#" + str(revision.get("revision_number")):
            raise ValueError(
                "revision row " + key + ": key must be '<session_reference>#<n>'"
            )
        room_reference = revision.get("room_booking_reference")
        if room_reference is not None and room_reference not in rooms:
            raise ValueError(
                "revision " + key + ": room_booking_reference " + str(room_reference)
                + " has no recorded mirror row"
            )
        visit_reference = revision.get("visit_reference")
        if visit_reference is not None and visit_reference not in visits:
            raise ValueError(
                "revision " + key + ": visit_reference " + str(visit_reference)
                + " has no recorded mirror row"
            )
        places = revision.get("places")
        if room_reference is not None and places is not None:
            capacity = rooms[room_reference].get("capacity")
            if isinstance(capacity, int) and places > capacity:
                raise ValueError(
                    "revision " + key + ": places " + str(places)
                    + " exceed capacity " + str(capacity) + " of " + str(room_reference)
                )

    for key, version in versions.items():
        if key != str(version.get("schedule_version_number")):
            raise ValueError("version row " + key + ": key must equal its number")
        count = sum(
            1
            for entry in entries.values()
            if str(entry.get("schedule_version_number")) == key
        )
        if count != version.get("entry_count"):
            raise ValueError(
                "version " + key + ": entry_count " + str(version.get("entry_count"))
                + " but " + str(count) + " entry rows exist"
            )
        supersedes = version.get("supersedes_schedule_version_number")
        if supersedes is not None and str(supersedes) not in versions:
            raise ValueError(
                "version " + key + ": supersedes unknown version " + str(supersedes)
            )

    for key, entry in entries.items():
        version_key = str(entry.get("schedule_version_number"))
        if version_key not in versions:
            raise ValueError(
                "entry " + key + ": schedule_version_number " + version_key
                + " is not a published version"
            )
        if key != version_key + "#" + str(entry.get("session_reference")):
            raise ValueError(
                "entry row " + key + ": key must be '<version>#<session_reference>'"
            )


class SessionBoard:
    """Program manager's schedule of record for the 2026 Watershed Practice Forum."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _now(self) -> str:
        raw = self.config.current_time
        try:
            instant = datetime.fromisoformat(raw)
        except (TypeError, ValueError):
            return raw
        if instant.tzinfo is None:
            instant = instant.replace(tzinfo=timezone.utc)
        return instant.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    def _meeting(self, reference: Any) -> Meeting:
        _require_str(reference, "session_reference")
        meeting = self.config.sessions.get(reference)
        if meeting is None:
            raise _Refusal(
                "SESSION_NOT_FOUND",
                "no meeting exists with session_reference " + str(reference) + ".",
                "session_reference",
            )
        return meeting

    def _revision_of(self, meeting: Meeting) -> SessionRevision:
        revision = self.config.session_revisions.get(
            meeting.session_reference + "#" + str(meeting.current_revision_number)
        )
        if revision is None:
            raise _Refusal(
                "REVISION_NOT_FOUND",
                "session " + meeting.session_reference + " has no revision "
                + str(meeting.current_revision_number) + ".",
                "revision_number",
            )
        return revision

    def _check_expected_revision(self, meeting: Meeting, expected: Any) -> None:
        value = _require_int(expected, "expected_revision_number", 1)
        if value != meeting.current_revision_number:
            raise _Refusal(
                "REVISION_CONFLICT",
                "session " + meeting.session_reference + " is at revision "
                + str(meeting.current_revision_number) + ", not " + str(value) + ".",
                "expected_revision_number",
            )

    def _current_version(self) -> Optional[ScheduleVersion]:
        current: Optional[ScheduleVersion] = None
        for version in self.config.schedule_versions.values():
            if version.status != "CURRENT":
                continue
            if current is None or version.schedule_version_number > current.schedule_version_number:
                current = version
        if current is None and self.config.schedule_versions:
            current = max(
                self.config.schedule_versions.values(),
                key=lambda item: item.schedule_version_number,
            )
        return current

    def _entries_of(self, number: int) -> List[ScheduleEntry]:
        rows = [
            entry
            for entry in self.config.schedule_entries.values()
            if entry.schedule_version_number == number
        ]
        rows.sort(key=lambda item: (item.local_date, item.start_local_time, item.session_reference))
        return rows

    def _published_in(self, reference: str) -> Optional[Dict[str, Any]]:
        current = self._current_version()
        if current is None:
            return None
        entry = self.config.schedule_entries.get(
            str(current.schedule_version_number) + "#" + reference
        )
        if entry is None:
            return None
        return {
            "schedule_version_number": current.schedule_version_number,
            "revision_number": entry.revision_number,
        }

    def _room_view(self, reference: Optional[str]) -> Optional[Dict[str, Any]]:
        if reference is None:
            return None
        mirror = self.config.room_booking_mirrors.get(reference)
        if mirror is None:
            return None
        return {
            "room_booking_reference": mirror.room_booking_reference,
            "room_code": mirror.room_code,
            "room_name": mirror.room_name,
            "capacity": mirror.capacity,
            "delivery_address": mirror.delivery_address,
            "booking_status": mirror.booking_status,
            "booking_version_number": mirror.booking_version_number,
            "is_voided": mirror.is_voided,
            "booked_window_lines": [
                line.model_dump() for line in mirror.booked_window_lines
            ],
        }

    def _visit_view(self, reference: Optional[str]) -> Optional[Dict[str, Any]]:
        if reference is None:
            return None
        mirror = self.config.visit_mirrors.get(reference)
        if mirror is None:
            return None
        return {
            "visit_reference": mirror.visit_reference,
            "speaker_display_name": mirror.speaker_display_name,
            "visit_version_number": mirror.visit_version_number,
            "visit_standing": mirror.visit_standing,
            "is_voided": mirror.is_voided,
        }

    def _revision_view(self, revision: SessionRevision) -> Dict[str, Any]:
        return {
            "revision_number": revision.revision_number,
            "supersedes_revision_number": revision.supersedes_revision_number,
            "recorded_at": revision.recorded_at,
            "change_type": revision.change_type,
            "change_reason_code": revision.change_reason_code,
            "note": revision.note,
            "session_status": revision.session_status,
            "meeting_kind": revision.meeting_kind,
            "title": revision.title,
            "public_summary": revision.public_summary,
            "local_date": revision.local_date,
            "start_local_time": revision.start_local_time,
            "end_local_time": revision.end_local_time,
            "time_zone": revision.time_zone,
            "start_at_utc": revision.start_at_utc,
            "end_at_utc": revision.end_at_utc,
            "room_booking_reference": revision.room_booking_reference,
            "room_name": revision.room_name,
            "visit_reference": revision.visit_reference,
            "speaker_display_name": revision.speaker_display_name,
            "places": revision.places,
            "previous_local_date": revision.previous_local_date,
            "previous_start_local_time": revision.previous_start_local_time,
            "previous_end_local_time": revision.previous_end_local_time,
            "previous_room_booking_reference": revision.previous_room_booking_reference,
            "previous_room_name": revision.previous_room_name,
        }

    def _session_view(self, meeting: Meeting) -> Dict[str, Any]:
        revision = self._revision_of(meeting)
        chain: List[Dict[str, Any]] = []
        for number in range(1, meeting.current_revision_number):
            earlier = self.config.session_revisions.get(
                meeting.session_reference + "#" + str(number)
            )
            if earlier is None:
                continue
            chain.append(
                {
                    "revision_number": earlier.revision_number,
                    "change_type": earlier.change_type,
                    "session_status": earlier.session_status,
                    "recorded_at": earlier.recorded_at,
                    "supersedes_revision_number": earlier.supersedes_revision_number,
                }
            )
        published = self._published_in(meeting.session_reference)
        return {
            "session_reference": meeting.session_reference,
            "session_status": meeting.session_status,
            "current_revision_number": meeting.current_revision_number,
            "created_at": meeting.created_at,
            "updated_at": meeting.updated_at,
            "current_revision": self._revision_view(revision),
            "revision_chain": chain,
            "peer_mirrors": {
                "visit": self._visit_view(revision.visit_reference),
                "room_booking": self._room_view(revision.room_booking_reference),
            },
            "published_in": published,
            "has_unpublished_changes": published is None
            or published["revision_number"] != meeting.current_revision_number,
        }

    def _version_view(self, version: ScheduleVersion) -> Dict[str, Any]:
        return {
            "schedule_version_number": version.schedule_version_number,
            "published_at": version.published_at,
            "status": version.status,
            "supersedes_schedule_version_number": version.supersedes_schedule_version_number,
            "superseded_by_schedule_version_number": version.superseded_by_schedule_version_number,
            "publication_note": version.publication_note,
            "entry_count": version.entry_count,
            "entries": [
                entry.model_dump()
                for entry in self._entries_of(version.schedule_version_number)
            ],
        }

    # ------------------------------------------------------------------ #
    # Shared validation helpers
    # ------------------------------------------------------------------ #

    def _page(
        self, rows: List[Dict[str, Any]], limit: Optional[int], offset: Optional[int]
    ) -> Dict[str, Any]:
        size = 50 if limit is None else _require_int(limit, "limit", 1)
        if size > 200:
            raise _Refusal("INVALID_ARGUMENT", "limit must be at most 200.", "limit")
        skip = 0 if offset is None else _require_int(offset, "offset", 0)
        return {
            "items": rows[skip : skip + size],
            "total": len(rows),
            "limit": size,
            "offset": skip,
        }

    def _room_mirror(self, reference: str) -> RoomBookingMirror:
        _require_str(reference, "room_booking_reference")
        mirror = self.config.room_booking_mirrors.get(reference)
        if mirror is None:
            raise _Refusal(
                "ROOM_BOOKING_NOT_FOUND",
                "no room booking reference " + reference
                + " has been recorded; record it first.",
                "room_booking_reference",
            )
        if mirror.is_voided:
            raise _Refusal(
                "REFERENCE_VOIDED",
                "room booking reference " + reference + " is voided and cannot be pinned.",
                "room_booking_reference",
            )
        if mirror.booking_status == "RELEASED":
            raise _Refusal(
                "ROOM_BOOKING_RELEASED",
                "room booking reference " + reference + " is RELEASED in VenueBook.",
                "room_booking_reference",
            )
        return mirror

    def _visit_mirror(self, reference: str) -> VisitMirror:
        _require_str(reference, "visit_reference")
        mirror = self.config.visit_mirrors.get(reference)
        if mirror is None:
            raise _Refusal(
                "VISIT_NOT_FOUND",
                "no visit reference " + reference
                + " has been recorded; record it first.",
                "visit_reference",
            )
        if mirror.is_voided:
            raise _Refusal(
                "REFERENCE_VOIDED",
                "visit reference " + reference + " is voided and cannot be pinned.",
                "visit_reference",
            )
        if mirror.visit_standing == "WITHDRAWN":
            raise _Refusal(
                "VISIT_NOT_ACTIVE",
                "visit reference " + reference + " is WITHDRAWN in SpeakerDesk.",
                "visit_reference",
            )
        return mirror

    def _live_revisions(self, exclude: Optional[str] = None) -> List[SessionRevision]:
        rows: List[SessionRevision] = []
        for meeting in self.config.sessions.values():
            if meeting.session_reference == exclude:
                continue
            if meeting.session_status != "SCHEDULED":
                continue
            revision = self.config.session_revisions.get(
                meeting.session_reference + "#" + str(meeting.current_revision_number)
            )
            if revision is not None:
                rows.append(revision)
        return rows

    def _validate_candidate(
        self, reference: str, candidate: Dict[str, Any]
    ) -> Dict[str, Any]:
        local_date = candidate["local_date"]
        start = candidate["start_local_time"]
        end = candidate["end_local_time"]
        if local_date not in FORUM_DATES:
            raise _Refusal(
                "OUTSIDE_FORUM_WINDOW",
                "local_date " + str(local_date) + " is outside the forum window "
                + FORUM_START_DATE + ".." + FORUM_END_DATE + ".",
                "local_date",
            )
        if _minutes(end) <= _minutes(start):
            raise _Refusal(
                "INVALID_TIME_RANGE",
                "end_local_time " + end + " must be later than start_local_time "
                + start + " on the same local date.",
                "end_local_time",
            )
        places = candidate.get("places")
        if places is not None:
            _require_int(places, "places", 0)
        room_reference = candidate.get("room_booking_reference")
        visit_reference = candidate.get("visit_reference")
        room: Optional[RoomBookingMirror] = None
        if room_reference is not None:
            room = self._room_mirror(room_reference)
            line = next(
                (
                    item
                    for item in room.booked_window_lines
                    if item.local_date == local_date
                ),
                None,
            )
            if line is None:
                raise _Refusal(
                    "SESSION_OUTSIDE_BOOKED_WINDOW",
                    "room booking " + room_reference + " has no booked window line on "
                    + local_date + ".",
                    "local_date",
                )
            if _minutes(start) < _minutes(line.start_local_time) or _minutes(
                end
            ) > _minutes(line.end_local_time):
                raise _Refusal(
                    "SESSION_OUTSIDE_BOOKED_WINDOW",
                    "session window " + start + "-" + end + " on " + local_date
                    + " is not inside booked window " + line.start_local_time + "-"
                    + line.end_local_time + " of " + room_reference + ".",
                    "start_local_time",
                )
            if places is not None and places > room.capacity:
                raise _Refusal(
                    "PLACES_EXCEED_CAPACITY",
                    "places " + str(places) + " exceed capacity " + str(room.capacity)
                    + " of room booking " + room_reference + ".",
                    "places",
                )
        if visit_reference is not None:
            self._visit_mirror(visit_reference)
        candidate_start = _minutes(start)
        candidate_end = _minutes(end)
        for other in self._live_revisions(exclude=reference):
            if other.local_date != local_date:
                continue
            if not (
                candidate_start < _minutes(other.end_local_time)
                and _minutes(other.start_local_time) < candidate_end
            ):
                continue
            if room is not None and other.room_booking_reference is not None:
                other_room = self.config.room_booking_mirrors.get(
                    other.room_booking_reference
                )
                if other_room is not None and other_room.room_code == room.room_code:
                    raise _Refusal(
                        "ROOM_OVERLAP",
                        "room " + room.room_code + " is already used by "
                        + other.session_reference + " over the same window.",
                        "room_booking_reference",
                        conflicting_session_reference=other.session_reference,
                    )
            if (
                visit_reference is not None
                and other.visit_reference == visit_reference
            ):
                raise _Refusal(
                    "VISIT_DOUBLE_BOOKED",
                    "visit " + visit_reference + " is already pinned to "
                    + other.session_reference + " over the same window.",
                    "visit_reference",
                    conflicting_session_reference=other.session_reference,
                )
        return candidate

    def _append_revision(
        self,
        meeting: Meeting,
        previous: SessionRevision,
        change_type: str,
        reason_code: Optional[str],
        note: Optional[str],
        fields: Dict[str, Any],
    ) -> SessionRevision:
        number = meeting.current_revision_number + 1
        revision = SessionRevision(
            revision_id=meeting.session_reference + "#" + str(number),
            session_reference=meeting.session_reference,
            revision_number=number,
            supersedes_revision_number=previous.revision_number,
            recorded_at=self._now(),
            session_status=fields["session_status"],
            change_type=change_type,
            change_reason_code=reason_code,
            note=note,
            meeting_kind=fields["meeting_kind"],
            title=fields["title"],
            public_summary=fields.get("public_summary"),
            local_date=fields["local_date"],
            start_local_time=fields["start_local_time"],
            end_local_time=fields["end_local_time"],
            time_zone=TIME_ZONE,
            start_at_utc=_derive_utc(fields["local_date"], fields["start_local_time"]),
            end_at_utc=_derive_utc(fields["local_date"], fields["end_local_time"]),
            room_booking_reference=fields.get("room_booking_reference"),
            room_name=fields.get("room_name"),
            visit_reference=fields.get("visit_reference"),
            speaker_display_name=fields.get("speaker_display_name"),
            places=fields.get("places"),
            previous_local_date=fields.get("previous_local_date"),
            previous_start_local_time=fields.get("previous_start_local_time"),
            previous_end_local_time=fields.get("previous_end_local_time"),
            previous_room_booking_reference=fields.get(
                "previous_room_booking_reference"
            ),
            previous_room_name=fields.get("previous_room_name"),
        )
        updated = meeting.model_copy(
            update={
                "current_revision_number": number,
                "session_status": fields["session_status"],
                "updated_at": revision.recorded_at,
            }
        )
        self.config.sessions[meeting.session_reference] = updated
        self.config.session_revisions[revision.revision_id] = revision
        return revision

    # ------------------------------------------------------------------ #
    # Reads
    # ------------------------------------------------------------------ #

    @tool
    @_guarded
    def get_reference_data(self) -> Dict[str, Any]:
        """Return the closed code sets and calendar constants every write validates against.

        Returns the shared meeting kinds, session and entry statuses, change types, reason
        codes, the forum window, the schedule time zone with its UTC offset for 6-8 August
        2026, the revision and publication ordering rule and the blocking finding codes used
        by preview_schedule_version.
        """
        return {
            "meeting_kinds": list(MEETING_KINDS),
            "session_statuses": list(SESSION_STATUSES),
            "entry_statuses": list(SESSION_STATUSES),
            "change_types": list(CHANGE_TYPES),
            "reason_codes": list(REASON_CODES),
            "time_zone": TIME_ZONE,
            "utc_offset": UTC_OFFSET,
            "forum_window": {
                "start_date": FORUM_START_DATE,
                "end_date": FORUM_END_DATE,
            },
            "ordering_rule": (
                "revision_number and schedule_version_number increase by exactly 1; "
                "published versions are never edited"
            ),
            "blocking_finding_codes": list(BLOCKING_FINDING_CODES),
        }

    def _pinned_room(self, reference: str) -> Optional[str]:
        meeting = self.config.sessions.get(reference)
        if meeting is None:
            return None
        return self._revision_of(meeting).room_booking_reference

    @tool
    @_guarded
    def list_sessions(
        self,
        meeting_kind: Optional[MeetingKind] = None,
        local_date: Optional[str] = None,
        session_status: Optional[SessionStatus] = None,
        visit_reference: Optional[str] = None,
        room_booking_reference: Optional[str] = None,
        published_only: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List forum meetings by kind, date, status, pinned reference or publication state.

        Args:
            meeting_kind: Optional filter, one of KEYNOTE, ROUNDTABLE, BRIEFING.
            local_date: Optional filter on the current revision's local date, YYYY-MM-DD.
            session_status: Optional filter, SCHEDULED or CANCELLED.
            visit_reference: Optional filter on the visit reference pinned now.
            room_booking_reference: Optional filter on the room booking reference pinned now.
            published_only: True keeps only meetings whose current revision is in the CURRENT
                published version.
            limit: Page size, 1-200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            items (each carrying session_reference, current_revision_number, meeting_kind,
            local_date, start/end local time, room_name, speaker_display_name, places and
            published_in_schedule_version), total, limit and offset.
        """
        rows: List[Dict[str, Any]] = []
        for meeting in self.config.sessions.values():
            revision = self._revision_of(meeting)
            published = self._published_in(meeting.session_reference)
            published_number = (
                published["schedule_version_number"] if published else None
            )
            if published_only and (
                published is None
                or published["revision_number"] != meeting.current_revision_number
            ):
                continue
            rows.append(
                {
                    "session_reference": meeting.session_reference,
                    "session_status": meeting.session_status,
                    "current_revision_number": meeting.current_revision_number,
                    "meeting_kind": revision.meeting_kind,
                    "title": revision.title,
                    "local_date": revision.local_date,
                    "start_local_time": revision.start_local_time,
                    "end_local_time": revision.end_local_time,
                    "time_zone": revision.time_zone,
                    "room_name": revision.room_name,
                    "visit_reference": revision.visit_reference,
                    "speaker_display_name": revision.speaker_display_name,
                    "places": revision.places,
                    "published_in_schedule_version": published_number,
                }
            )
        rows.sort(
            key=lambda row: (
                row["local_date"],
                row["start_local_time"],
                row["session_reference"],
            )
        )
        if meeting_kind is not None:
            wanted = _require_choice(meeting_kind, "meeting_kind", MEETING_KINDS)
            rows = [row for row in rows if row["meeting_kind"] == wanted]
        if local_date is not None:
            wanted_date = _require_str(local_date, "local_date")
            rows = [row for row in rows if row["local_date"] == wanted_date]
        if session_status is not None:
            wanted_status = _require_choice(
                session_status, "session_status", SESSION_STATUSES
            )
            rows = [row for row in rows if row["session_status"] == wanted_status]
        if visit_reference is not None:
            wanted_visit = _require_str(visit_reference, "visit_reference")
            rows = [row for row in rows if row["visit_reference"] == wanted_visit]
        if room_booking_reference is not None:
            wanted_room = _require_str(
                room_booking_reference, "room_booking_reference"
            )
            rows = [
                row
                for row in rows
                if self._pinned_room(row["session_reference"]) == wanted_room
            ]
        if published_only is not None:
            _require_flag(published_only, "published_only")
        return self._page(rows, limit, offset)

    @tool
    @_guarded
    def get_session(self, session_reference: str) -> Dict[str, Any]:
        """Read one full session record by its stable reference.

        Args:
            session_reference: The meeting's stable identifier, e.g.
                'watershed-2026-roundtable@kettler.example.edu', from list_sessions or
                get_published_schedule.

        Returns:
            The identity, status, complete current revision, a summary of every earlier
            revision, the peer mirrors behind the pins, and published_in naming the CURRENT
            schedule version and revision number the meeting is published in (null if not),
            plus has_unpublished_changes.
        """
        meeting = self._meeting(session_reference)
        return self._session_view(meeting)

    @tool
    @_guarded
    def get_session_revision(
        self, session_reference: str, revision_number: int
    ) -> Dict[str, Any]:
        """Read one exact frozen revision of a meeting, as recorded.

        Args:
            session_reference: The meeting's stable identifier.
            revision_number: The exact revision to read, 1..current_revision_number.

        Returns:
            That revision with change type, reason code, note, derived UTC instants and any
            previous_* move trail; a number above the current one is refused with
            REVISION_NOT_FOUND.
        """
        meeting = self._meeting(session_reference)
        number = _require_int(revision_number, "revision_number", 1)
        revision = self.config.session_revisions.get(
            meeting.session_reference + "#" + str(number)
        )
        if revision is None or number > meeting.current_revision_number:
            raise _Refusal(
                "REVISION_NOT_FOUND",
                "session " + meeting.session_reference + " has no revision "
                + str(number) + "; the current revision is "
                + str(meeting.current_revision_number) + ".",
                "revision_number",
            )
        view = self._revision_view(revision)
        view["session_reference"] = revision.session_reference
        return view

    @tool
    @_guarded
    def list_peer_references(
        self,
        kind: Literal["VISIT", "ROOM_BOOKING"],
        include_voided: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> Dict[str, Any]:
        """List the recorded SpeakerDesk visit and VenueBook room booking mirrors.

        Args:
            kind: Which mirrors to list: VISIT or ROOM_BOOKING.
            include_voided: Include rows retired by void_peer_reference; default false.
            limit: Page size, 1-200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            kind, items (each reference with the version read, its display facts, is_voided,
            void_reason_code and, for room bookings, room_code, capacity and booked window
            lines), total, limit and offset.
        """
        wanted = _require_choice(kind, "kind", ["VISIT", "ROOM_BOOKING"])
        show_voided = False
        if include_voided is not None:
            show_voided = _require_flag(include_voided, "include_voided")
        rows: List[Dict[str, Any]] = []
        if wanted == "VISIT":
            for mirror in self.config.visit_mirrors.values():
                if mirror.is_voided and not show_voided:
                    continue
                rows.append(
                    {
                        "visit_reference": mirror.visit_reference,
                        "speaker_display_name": mirror.speaker_display_name,
                        "visit_version_number": mirror.visit_version_number,
                        "visit_standing": mirror.visit_standing,
                        "received_at": mirror.received_at,
                        "is_voided": mirror.is_voided,
                        "void_reason_code": mirror.void_reason_code,
                        "voided_at": mirror.voided_at,
                    }
                )
        else:
            for mirror in self.config.room_booking_mirrors.values():
                if mirror.is_voided and not show_voided:
                    continue
                rows.append(
                    {
                        "room_booking_reference": mirror.room_booking_reference,
                        "room_code": mirror.room_code,
                        "room_name": mirror.room_name,
                        "capacity": mirror.capacity,
                        "delivery_address": mirror.delivery_address,
                        "booking_status": mirror.booking_status,
                        "booking_version_number": mirror.booking_version_number,
                        "booked_window_lines": [
                            line.model_dump() for line in mirror.booked_window_lines
                        ],
                        "received_at": mirror.received_at,
                        "is_voided": mirror.is_voided,
                        "void_reason_code": mirror.void_reason_code,
                        "voided_at": mirror.voided_at,
                    }
                )
        rows.sort(
            key=lambda row: (
                row["received_at"],
                row.get("visit_reference") or row.get("room_booking_reference") or "",
            )
        )
        page = self._page(rows, limit, offset)
        return {
            "kind": wanted,
            "items": page["items"],
            "total": page["total"],
            "limit": page["limit"],
            "offset": page["offset"],
        }

    @tool
    @_guarded
    def record_visit_reference(
        self,
        visit_reference: str,
        speaker_display_name: str,
        visit_version_number: int,
        visit_standing: VisitStanding,
    ) -> Dict[str, Any]:
        """Record the operator's read of a SpeakerDesk visit reference for pinning.

        Args:
            visit_reference: The reference SpeakerDesk issued, e.g. 'SD-VISIT-2026-0007'.
            speaker_display_name: Speaker name exactly as read, e.g. 'Dr. Lena Kowalski'.
            visit_version_number: The SpeakerDesk record version read; it must exceed any
                version already recorded for this reference, otherwise STALE_VERSION.
            visit_standing: The visit standing read: ACTIVE or WITHDRAWN.

        Returns:
            The stored mirror row (visit_reference, speaker_display_name,
            visit_version_number, visit_standing, received_at, is_voided, void fields and
            prior_reads). No session revision or published version changes.
        """
        reference = _require_str(visit_reference, "visit_reference")
        name = _require_str(speaker_display_name, "speaker_display_name")
        version = _require_int(visit_version_number, "visit_version_number", 1)
        standing = _require_choice(
            visit_standing, "visit_standing", ["ACTIVE", "WITHDRAWN"]
        )
        now = self._now()
        existing = self.config.visit_mirrors.get(reference)
        prior: List[VisitPriorRead] = []
        if existing is not None:
            if version <= existing.visit_version_number:
                raise _Refusal(
                    "STALE_VERSION",
                    "visit_version_number " + str(version)
                    + " must be greater than the version already recorded for "
                    + reference + " (" + str(existing.visit_version_number) + ").",
                    "visit_version_number",
                )
            prior = list(existing.prior_reads)
            already_trailed = any(
                row.visit_version_number == existing.visit_version_number
                and row.voided_at == existing.voided_at
                and row.void_reason_code == existing.void_reason_code
                for row in prior
            )
            if not already_trailed:
                prior.append(
                    VisitPriorRead(
                        visit_version_number=existing.visit_version_number,
                        speaker_display_name=existing.speaker_display_name,
                        visit_standing=existing.visit_standing,
                        received_at=existing.received_at,
                        voided_at=existing.voided_at,
                        void_reason_code=existing.void_reason_code,
                    )
                )
        mirror = VisitMirror(
            visit_reference=reference,
            speaker_display_name=name,
            visit_version_number=version,
            visit_standing=standing,
            received_at=now,
            is_voided=False,
            void_reason_code=None,
            voided_at=None,
            prior_reads=prior,
        )
        self.config.visit_mirrors[reference] = mirror
        return mirror.model_dump()

    @tool
    @_guarded
    def record_room_booking_reference(
        self,
        room_booking_reference: str,
        room_code: str,
        room_name: str,
        capacity: int,
        delivery_address: str,
        booking_status: BookingStatus,
        booking_version_number: int,
        booked_window_lines: List[Dict[str, str]],
    ) -> Dict[str, Any]:
        """Record the operator's read of a VenueBook room booking reference for pinning.

        Args:
            room_booking_reference: The reference VenueBook issued, e.g. 'VB-2026-0814'.
            room_code: VenueBook's short room code; equal codes denote the same room.
            room_name: Display room name as read, e.g. 'Kettler Hall, Room 214'.
            capacity: Seat capacity as read; published places may not exceed it.
            delivery_address: Delivery address carried by the booking, as read.
            booking_status: The status read: PROVISIONAL, CONFIRMED or RELEASED.
            booking_version_number: The VenueBook record version read; it must exceed any
                version already recorded for this reference, otherwise STALE_VERSION.
            booked_window_lines: List of objects each with local_date (YYYY-MM-DD),
                start_local_time (HH:MM) and end_local_time (HH:MM), end after start.

        Returns:
            The stored mirror row (reference, room_code, room_name, capacity,
            delivery_address, booking_status, version, booked_window_lines, received_at,
            void fields and prior_reads). No session revision or published version changes.
        """
        reference = _require_str(room_booking_reference, "room_booking_reference")
        code = _require_str(room_code, "room_code")
        name = _require_str(room_name, "room_name")
        seats = _require_int(capacity, "capacity", 1)
        address = _require_str(delivery_address, "delivery_address")
        status = _require_choice(
            booking_status, "booking_status", ["PROVISIONAL", "CONFIRMED", "RELEASED"]
        )
        version = _require_int(booking_version_number, "booking_version_number", 1)
        if not isinstance(booked_window_lines, list) or not booked_window_lines:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "booked_window_lines must be a non-empty list of window objects.",
                "booked_window_lines",
            )
        lines: List[BookedWindowLine] = []
        for index, raw in enumerate(booked_window_lines):
            field = "booked_window_lines[" + str(index) + "]"
            if not isinstance(raw, dict):
                raise _Refusal(
                    "INVALID_ARGUMENT", field + " must be an object.", "booked_window_lines"
                )
            day = raw.get("local_date")
            start = raw.get("start_local_time")
            end = raw.get("end_local_time")
            if not _valid_date(day):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    field + ".local_date must be a calendar date in YYYY-MM-DD form.",
                    "booked_window_lines",
                )
            if not _valid_time(start) or not _valid_time(end):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    field + ".start_local_time and .end_local_time must be HH:MM.",
                    "booked_window_lines",
                )
            if _minutes(end) <= _minutes(start):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    field + ".end_local_time must be later than .start_local_time.",
                    "booked_window_lines",
                )
            lines.append(
                BookedWindowLine(
                    local_date=day, start_local_time=start, end_local_time=end
                )
            )
        now = self._now()
        existing = self.config.room_booking_mirrors.get(reference)
        prior: List[RoomPriorRead] = []
        if existing is not None:
            if version <= existing.booking_version_number:
                raise _Refusal(
                    "STALE_VERSION",
                    "booking_version_number " + str(version)
                    + " must be greater than the version already recorded for "
                    + reference + " (" + str(existing.booking_version_number) + ").",
                    "booking_version_number",
                )
            prior = list(existing.prior_reads)
            already_trailed = any(
                row.booking_version_number == existing.booking_version_number
                and row.voided_at == existing.voided_at
                and row.void_reason_code == existing.void_reason_code
                for row in prior
            )
            if not already_trailed:
                prior.append(
                    RoomPriorRead(
                        booking_version_number=existing.booking_version_number,
                        room_code=existing.room_code,
                        room_name=existing.room_name,
                        capacity=existing.capacity,
                        booking_status=existing.booking_status,
                        booked_window_lines=list(existing.booked_window_lines),
                        received_at=existing.received_at,
                        voided_at=existing.voided_at,
                        void_reason_code=existing.void_reason_code,
                    )
                )
        mirror = RoomBookingMirror(
            room_booking_reference=reference,
            room_code=code,
            room_name=name,
            capacity=seats,
            delivery_address=address,
            booking_status=status,
            booking_version_number=version,
            booked_window_lines=lines,
            received_at=now,
            is_voided=False,
            void_reason_code=None,
            voided_at=None,
            prior_reads=prior,
        )
        self.config.room_booking_mirrors[reference] = mirror
        return mirror.model_dump()

    @tool
    @_guarded
    def void_peer_reference(
        self,
        kind: Literal["VISIT", "ROOM_BOOKING"],
        reference: str,
        reason_code: ReasonCode,
    ) -> Dict[str, Any]:
        """Retire a mis-keyed or withdrawn peer mirror while keeping it readable.

        Args:
            kind: Which mirror to retire: VISIT or ROOM_BOOKING.
            reference: The visit reference or room booking reference to retire.
            reason_code: Why the read is retired: MIS_KEYED, VISIT_WITHDRAWN,
                ROOM_BOOKING_RELEASED or another code from get_reference_data.

        Returns:
            kind, reference, is_voided, void_reason_code, voided_at and prior_reads. No
            session pin changes; preview_schedule_version reports PINNED_REFERENCE_VOIDED
            until the operator repins or cancels.
        """
        wanted = _require_choice(kind, "kind", ["VISIT", "ROOM_BOOKING"])
        key = _require_str(reference, "reference")
        reason = _require_choice(
            reason_code,
            "reason_code",
            ["MIS_KEYED", "VISIT_WITHDRAWN", "ROOM_BOOKING_RELEASED"],
        )
        now = self._now()
        if wanted == "VISIT":
            mirror = self.config.visit_mirrors.get(key)
            if mirror is None:
                raise _Refusal(
                    "VISIT_NOT_FOUND",
                    "no visit reference " + key + " has been recorded.",
                    "reference",
                )
            if mirror.is_voided:
                raise _Refusal(
                    "ALREADY_VOIDED",
                    "visit reference " + key + " is already voided.",
                    "reference",
                )
            prior = list(mirror.prior_reads)
            prior.append(
                VisitPriorRead(
                    visit_version_number=mirror.visit_version_number,
                    speaker_display_name=mirror.speaker_display_name,
                    visit_standing=mirror.visit_standing,
                    received_at=mirror.received_at,
                    voided_at=now,
                    void_reason_code=reason,
                )
            )
            updated = mirror.model_copy(
                update={
                    "is_voided": True,
                    "void_reason_code": reason,
                    "voided_at": now,
                    "prior_reads": prior,
                }
            )
            self.config.visit_mirrors[key] = updated
            return {
                "kind": "VISIT",
                "reference": key,
                "is_voided": updated.is_voided,
                "void_reason_code": updated.void_reason_code,
                "voided_at": updated.voided_at,
                "prior_reads": [row.model_dump() for row in updated.prior_reads],
            }
        room = self.config.room_booking_mirrors.get(key)
        if room is None:
            raise _Refusal(
                "ROOM_BOOKING_NOT_FOUND",
                "no room booking reference " + key + " has been recorded.",
                "reference",
            )
        if room.is_voided:
            raise _Refusal(
                "ALREADY_VOIDED",
                "room booking reference " + key + " is already voided.",
                "reference",
            )
        prior = list(room.prior_reads)
        prior.append(
            RoomPriorRead(
                booking_version_number=room.booking_version_number,
                room_code=room.room_code,
                room_name=room.room_name,
                capacity=room.capacity,
                booking_status=room.booking_status,
                booked_window_lines=list(room.booked_window_lines),
                received_at=room.received_at,
                voided_at=now,
                void_reason_code=reason,
            )
        )
        updated_room = room.model_copy(
            update={
                "is_voided": True,
                "void_reason_code": reason,
                "voided_at": now,
                "prior_reads": prior,
            }
        )
        self.config.room_booking_mirrors[key] = updated_room
        return {
            "kind": "ROOM_BOOKING",
            "reference": key,
            "is_voided": updated_room.is_voided,
            "void_reason_code": updated_room.void_reason_code,
            "voided_at": updated_room.voided_at,
            "prior_reads": [row.model_dump() for row in updated_room.prior_reads],
        }

    def _base_fields(self, revision: SessionRevision) -> Dict[str, Any]:
        return {
            "session_status": revision.session_status,
            "meeting_kind": revision.meeting_kind,
            "title": revision.title,
            "public_summary": revision.public_summary,
            "local_date": revision.local_date,
            "start_local_time": revision.start_local_time,
            "end_local_time": revision.end_local_time,
            "room_booking_reference": revision.room_booking_reference,
            "room_name": revision.room_name,
            "visit_reference": revision.visit_reference,
            "speaker_display_name": revision.speaker_display_name,
            "places": revision.places,
        }

    def _pin_room(self, fields: Dict[str, Any], reference: Optional[str]) -> None:
        if reference is None:
            fields["room_booking_reference"] = None
            fields["room_name"] = None
            return
        mirror = self._room_mirror(reference)
        fields["room_booking_reference"] = mirror.room_booking_reference
        fields["room_name"] = mirror.room_name

    def _pin_visit(self, fields: Dict[str, Any], reference: Optional[str]) -> None:
        if reference is None:
            fields["visit_reference"] = None
            fields["speaker_display_name"] = None
            return
        mirror = self._visit_mirror(reference)
        fields["visit_reference"] = mirror.visit_reference
        fields["speaker_display_name"] = mirror.speaker_display_name

    def _preview(self) -> Dict[str, Any]:
        findings: List[Dict[str, Any]] = []
        warnings: List[Dict[str, Any]] = []
        current = self._current_version()
        live: List[SessionRevision] = []
        for reference in sorted(self.config.sessions):
            meeting = self.config.sessions[reference]
            revision = self._revision_of(meeting)
            if revision.session_status == "SCHEDULED":
                live.append(revision)
            if revision.local_date not in FORUM_DATES:
                findings.append(
                    _finding(
                        "OUTSIDE_FORUM_WINDOW",
                        reference,
                        "local_date " + revision.local_date
                        + " is outside " + FORUM_START_DATE + ".." + FORUM_END_DATE,
                    )
                )
            if revision.session_status != "SCHEDULED":
                continue
            if revision.room_booking_reference is None:
                findings.append(
                    _finding("UNPINNED_ROOM", reference, "no room booking reference pinned")
                )
            else:
                room = self.config.room_booking_mirrors.get(
                    revision.room_booking_reference
                )
                if room is None:
                    findings.append(
                        _finding(
                            "PINNED_REFERENCE_VOIDED",
                            reference,
                            "no recorded mirror for room booking "
                            + revision.room_booking_reference,
                        )
                    )
                elif room.is_voided:
                    findings.append(
                        _finding(
                            "PINNED_REFERENCE_VOIDED",
                            reference,
                            "room booking " + room.room_booking_reference
                            + " was voided (" + str(room.void_reason_code) + ")",
                        )
                    )
                else:
                    if room.booking_status == "RELEASED":
                        findings.append(
                            _finding(
                                "ROOM_BOOKING_RELEASED",
                                reference,
                                "room booking " + room.room_booking_reference
                                + " is RELEASED",
                            )
                        )
                    elif room.booking_status == "PROVISIONAL":
                        warnings.append(
                            _finding(
                                "PROVISIONAL_ROOM_BOOKING",
                                reference,
                                "booking status PROVISIONAL for "
                                + room.room_booking_reference,
                                severity="WARNING",
                            )
                        )
                    line = next(
                        (
                            item
                            for item in room.booked_window_lines
                            if item.local_date == revision.local_date
                        ),
                        None,
                    )
                    if line is None:
                        findings.append(
                            _finding(
                                "SESSION_OUTSIDE_BOOKED_WINDOW",
                                reference,
                                "no booked window line on " + revision.local_date,
                            )
                        )
                    elif _minutes(revision.start_local_time) < _minutes(
                        line.start_local_time
                    ) or _minutes(revision.end_local_time) > _minutes(
                        line.end_local_time
                    ):
                        findings.append(
                            _finding(
                                "SESSION_OUTSIDE_BOOKED_WINDOW",
                                reference,
                                "session window " + revision.start_local_time + "-"
                                + revision.end_local_time + " is outside booked window "
                                + line.start_local_time + "-" + line.end_local_time,
                            )
                        )
                    if revision.places is not None and revision.places > room.capacity:
                        findings.append(
                            _finding(
                                "PLACES_EXCEED_CAPACITY",
                                reference,
                                "places " + str(revision.places)
                                + " exceed capacity " + str(room.capacity),
                            )
                        )
            if revision.visit_reference is None:
                findings.append(
                    _finding("UNPINNED_VISIT", reference, "no visit reference pinned")
                )
            else:
                visit = self.config.visit_mirrors.get(revision.visit_reference)
                if visit is None:
                    findings.append(
                        _finding(
                            "PINNED_REFERENCE_VOIDED",
                            reference,
                            "no recorded mirror for visit " + revision.visit_reference,
                        )
                    )
                elif visit.is_voided:
                    findings.append(
                        _finding(
                            "PINNED_REFERENCE_VOIDED",
                            reference,
                            "visit " + visit.visit_reference + " was voided ("
                            + str(visit.void_reason_code) + ")",
                        )
                    )
                elif visit.visit_standing != "ACTIVE":
                    findings.append(
                        _finding(
                            "VISIT_NOT_ACTIVE",
                            reference,
                            "visit " + visit.visit_reference + " is "
                            + visit.visit_standing,
                        )
                    )
        for index, first in enumerate(live):
            for second in live[index + 1 :]:
                if first.local_date != second.local_date:
                    continue
                if not (
                    _minutes(first.start_local_time) < _minutes(second.end_local_time)
                    and _minutes(second.start_local_time)
                    < _minutes(first.end_local_time)
                ):
                    continue
                if (
                    first.room_booking_reference is not None
                    and second.room_booking_reference is not None
                ):
                    first_room = self.config.room_booking_mirrors.get(
                        first.room_booking_reference
                    )
                    second_room = self.config.room_booking_mirrors.get(
                        second.room_booking_reference
                    )
                    if (
                        first_room is not None
                        and second_room is not None
                        and first_room.room_code == second_room.room_code
                    ):
                        findings.append(
                            _finding(
                                "ROOM_OVERLAP",
                                first.session_reference,
                                "room " + first_room.room_code
                                + " is double-booked with " + second.session_reference,
                                conflicting=second.session_reference,
                            )
                        )
                if (
                    first.visit_reference is not None
                    and first.visit_reference == second.visit_reference
                ):
                    findings.append(
                        _finding(
                            "VISIT_DOUBLE_BOOKED",
                            first.session_reference,
                            "visit " + str(first.visit_reference)
                            + " is pinned to overlapping session "
                            + second.session_reference,
                            conflicting=second.session_reference,
                        )
                    )
        unchanged = current is not None
        if current is not None:
            for reference, meeting in self.config.sessions.items():
                entry = self.config.schedule_entries.get(
                    str(current.schedule_version_number) + "#" + reference
                )
                if entry is None or entry.revision_number != meeting.current_revision_number:
                    unchanged = False
                    break
        else:
            unchanged = False
        if unchanged:
            findings.append(
                _finding(
                    "NO_CHANGE_SINCE_VERSION",
                    None,
                    "no meeting revision differs from schedule version "
                    + str(current.schedule_version_number if current else 0),
                )
            )
        blocking = [item for item in findings if item["severity"] == "BLOCKING"]
        return {
            "publishable": not blocking,
            "current_schedule_version_number": (
                current.schedule_version_number if current else None
            ),
            "entries_that_would_be_published": len(self.config.sessions),
            "findings": findings,
            "warnings": warnings,
        }

    def _new_reference(self, kind: str) -> str:
        base = "watershed-2026-" + kind.lower()
        candidate = base + "@kettler.example.edu"
        suffix = 2
        while candidate in self.config.sessions:
            candidate = base + "-" + str(suffix) + "@kettler.example.edu"
            suffix += 1
        return candidate

    @tool
    @_guarded
    def create_session(
        self,
        meeting_kind: MeetingKind,
        title: str,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        public_summary: Optional[str] = None,
        places: Optional[int] = None,
        room_booking_reference: Optional[str] = None,
        visit_reference: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Add a further forum meeting, assigning its stable reference and revision 1.

        Args:
            meeting_kind: KEYNOTE, ROUNDTABLE or BRIEFING.
            title: Public title, e.g. 'Watershed Practice Forum - Methods Briefing'.
            local_date: Local date YYYY-MM-DD inside the forum window 2026-08-06..2026-08-07.
            start_local_time: Local start HH:MM, 24-hour.
            end_local_time: Local non-inclusive end HH:MM on the same date, later than start.
            public_summary: Optional public blurb; omitted means null.
            places: Program-side place count; may not exceed the pinned room's capacity.
            room_booking_reference: Optional already-recorded room booking reference; the
                session window must lie inside that booking's window line for the date.
            visit_reference: Optional already-recorded, non-voided, ACTIVE visit reference.

        Returns:
            The new meeting in the get_session shape, with session_reference, revision 1
            (change_type CREATION), published_in null and has_unpublished_changes true.
        """
        kind = _require_choice(meeting_kind, "meeting_kind", MEETING_KINDS)
        heading = _require_str(title, "title")
        day = _require_str(local_date, "local_date")
        start = _require_str(start_local_time, "start_local_time")
        end = _require_str(end_local_time, "end_local_time")
        if not _valid_date(day):
            raise _Refusal(
                "INVALID_ARGUMENT", "local_date must be a calendar date in YYYY-MM-DD form.",
                "local_date",
            )
        if not _valid_time(start) or not _valid_time(end):
            raise _Refusal(
                "INVALID_ARGUMENT",
                "start_local_time and end_local_time must be HH:MM, 24-hour.",
                "start_local_time",
            )
        summary: Optional[str] = None
        if public_summary is not None:
            summary = _require_str(public_summary, "public_summary")
        seat_count: Optional[int] = None
        if places is not None:
            seat_count = _require_int(places, "places", 0)
        room_key: Optional[str] = None
        if room_booking_reference is not None:
            room_key = _require_str(room_booking_reference, "room_booking_reference")
        visit_key: Optional[str] = None
        if visit_reference is not None:
            visit_key = _require_str(visit_reference, "visit_reference")
        reference = self._new_reference(kind)
        fields: Dict[str, Any] = {
            "session_status": "SCHEDULED",
            "meeting_kind": kind,
            "title": heading,
            "public_summary": summary,
            "local_date": day,
            "start_local_time": start,
            "end_local_time": end,
            "room_booking_reference": None,
            "room_name": None,
            "visit_reference": None,
            "speaker_display_name": None,
            "places": seat_count,
        }
        self._pin_room(fields, room_key)
        self._pin_visit(fields, visit_key)
        self._validate_candidate(reference, fields)
        now = self._now()
        revision = SessionRevision(
            revision_id=reference + "#1",
            session_reference=reference,
            revision_number=1,
            supersedes_revision_number=None,
            recorded_at=now,
            session_status="SCHEDULED",
            change_type="CREATION",
            change_reason_code=None,
            note=None,
            meeting_kind=fields["meeting_kind"],
            title=fields["title"],
            public_summary=fields["public_summary"],
            local_date=fields["local_date"],
            start_local_time=fields["start_local_time"],
            end_local_time=fields["end_local_time"],
            time_zone=TIME_ZONE,
            start_at_utc=_derive_utc(fields["local_date"], fields["start_local_time"]),
            end_at_utc=_derive_utc(fields["local_date"], fields["end_local_time"]),
            room_booking_reference=fields["room_booking_reference"],
            room_name=fields["room_name"],
            visit_reference=fields["visit_reference"],
            speaker_display_name=fields["speaker_display_name"],
            places=fields["places"],
        )
        meeting = Meeting(
            session_reference=reference,
            session_status="SCHEDULED",
            current_revision_number=1,
            created_at=now,
            updated_at=now,
        )
        self.config.sessions[reference] = meeting
        self.config.session_revisions[revision.revision_id] = revision
        return self._session_view(self.config.sessions[reference])

    @tool
    @_guarded
    def pin_session_references(
        self,
        session_reference: str,
        expected_revision_number: int,
        reason_code: ReasonCode,
        visit_reference: Optional[str] = None,
        room_booking_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Pin a recorded visit reference and/or room booking reference as the next revision.

        Args:
            session_reference: The meeting to pin, from list_sessions.
            expected_revision_number: The revision number last read; a mismatch is refused
                with REVISION_CONFLICT and nothing is written.
            reason_code: PROGRAMME_REVISION, ROOM_CHANGE, SPEAKER_REQUEST,
                RAIL_TIMETABLE_CHANGE, VISIT_WITHDRAWN, ROOM_BOOKING_RELEASED or MIS_KEYED.
            visit_reference: Visit reference to pin, already recorded and not voided; omit
                to leave the speaker pin unchanged.
            room_booking_reference: Room booking reference to pin, already recorded, not
                voided and not RELEASED; omit to leave the room pin unchanged.
            note: Optional internal note on the revision; never published.

        Returns:
            The meeting in the get_session shape with the new current revision (change_type
            PIN), published_in still naming the earlier version and
            has_unpublished_changes true.
        """
        reason = _require_choice(
            reason_code,
            "reason_code",
            [
                "PROGRAMME_REVISION",
                "ROOM_CHANGE",
                "SPEAKER_REQUEST",
                "RAIL_TIMETABLE_CHANGE",
                "VISIT_WITHDRAWN",
                "ROOM_BOOKING_RELEASED",
                "MIS_KEYED",
            ],
        )
        meeting = self._meeting(session_reference)
        self._check_expected_revision(meeting, expected_revision_number)
        previous = self._revision_of(meeting)
        if previous.session_status != "SCHEDULED":
            raise _Refusal(
                "SESSION_CANCELLED",
                "session " + meeting.session_reference
                + " is CANCELLED; reinstate it before pinning references.",
                "session_reference",
            )
        if visit_reference is None and room_booking_reference is None:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "supply visit_reference, room_booking_reference or both to pin.",
                "visit_reference",
            )
        fields = self._base_fields(previous)
        if visit_reference is not None:
            self._pin_visit(fields, _require_str(visit_reference, "visit_reference"))
        if room_booking_reference is not None:
            self._pin_room(
                fields, _require_str(room_booking_reference, "room_booking_reference")
            )
        self._validate_candidate(meeting.session_reference, fields)
        text: Optional[str] = None
        if note is not None:
            text = _require_str(note, "note")
        self._append_revision(meeting, previous, "PIN", reason, text, fields)
        return self._session_view(self.config.sessions[meeting.session_reference])

    def _apply_time_and_room(
        self,
        fields: Dict[str, Any],
        local_date: Optional[str],
        start_local_time: Optional[str],
        end_local_time: Optional[str],
        room_booking_reference: Optional[str],
        visit_reference: Optional[str] = None,
    ) -> None:
        if local_date is not None:
            day = _require_str(local_date, "local_date")
            if not _valid_date(day):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "local_date must be a calendar date in YYYY-MM-DD form.",
                    "local_date",
                )
            fields["local_date"] = day
        if start_local_time is not None:
            start = _require_str(start_local_time, "start_local_time")
            if not _valid_time(start):
                raise _Refusal(
                    "INVALID_ARGUMENT", "start_local_time must be HH:MM, 24-hour.",
                    "start_local_time",
                )
            fields["start_local_time"] = start
        if end_local_time is not None:
            end = _require_str(end_local_time, "end_local_time")
            if not _valid_time(end):
                raise _Refusal(
                    "INVALID_ARGUMENT", "end_local_time must be HH:MM, 24-hour.",
                    "end_local_time",
                )
            fields["end_local_time"] = end
        if room_booking_reference is not None:
            self._pin_room(fields, _require_str(room_booking_reference, "room_booking_reference"))
        if visit_reference is not None:
            self._pin_visit(fields, _require_str(visit_reference, "visit_reference"))

    @tool
    @_guarded
    def move_session(
        self,
        session_reference: str,
        expected_revision_number: int,
        reason_code: ReasonCode,
        local_date: Optional[str] = None,
        start_local_time: Optional[str] = None,
        end_local_time: Optional[str] = None,
        room_booking_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Move a meeting to a new local date, time or pinned room as a MOVE revision.

        Args:
            session_reference: The meeting to move.
            expected_revision_number: The revision number last read; a mismatch is refused
                with REVISION_CONFLICT and nothing is written.
            reason_code: SPEAKER_REQUEST, PROGRAMME_REVISION, ROOM_CHANGE,
                RAIL_TIMETABLE_CHANGE, VISIT_WITHDRAWN or ROOM_BOOKING_RELEASED.
            local_date: New local date YYYY-MM-DD inside the forum window; omit to keep it.
            start_local_time: New local start HH:MM; omit to keep the current start.
            end_local_time: New local non-inclusive end HH:MM; omit to keep the current end.
            room_booking_reference: Room booking reference to move into, already recorded and
                not voided; a room can only be changed in VenueBook first.
            note: Optional internal note, e.g. a late-arrival remark; never published.

        Returns:
            The meeting in the get_session shape with the new MOVE revision, its
            previous_local_date/previous_start_local_time/previous_end_local_time/
            previous_room_booking_reference/previous_room_name trail, and
            has_unpublished_changes true until the next publication.
        """
        reason = _require_choice(
            reason_code,
            "reason_code",
            [
                "SPEAKER_REQUEST",
                "PROGRAMME_REVISION",
                "ROOM_CHANGE",
                "RAIL_TIMETABLE_CHANGE",
                "VISIT_WITHDRAWN",
                "ROOM_BOOKING_RELEASED",
            ],
        )
        meeting = self._meeting(session_reference)
        self._check_expected_revision(meeting, expected_revision_number)
        previous = self._revision_of(meeting)
        if previous.session_status != "SCHEDULED":
            raise _Refusal(
                "SESSION_CANCELLED",
                "session " + meeting.session_reference
                + " is CANCELLED; reinstate it before moving it.",
                "session_reference",
            )
        if (
            local_date is None
            and start_local_time is None
            and end_local_time is None
            and room_booking_reference is None
        ):
            raise _Refusal(
                "INVALID_ARGUMENT",
                "supply a new local_date, start/end time or room_booking_reference to move.",
                "local_date",
            )
        fields = self._base_fields(previous)
        self._apply_time_and_room(
            fields,
            local_date,
            start_local_time,
            end_local_time,
            room_booking_reference,
        )
        self._validate_candidate(meeting.session_reference, fields)
        fields["previous_local_date"] = previous.local_date
        fields["previous_start_local_time"] = previous.start_local_time
        fields["previous_end_local_time"] = previous.end_local_time
        fields["previous_room_booking_reference"] = previous.room_booking_reference
        fields["previous_room_name"] = previous.room_name
        text: Optional[str] = None
        if note is not None:
            text = _require_str(note, "note")
        self._append_revision(meeting, previous, "MOVE", reason, text, fields)
        return self._session_view(self.config.sessions[meeting.session_reference])

    @tool
    @_guarded
    def correct_session(
        self,
        session_reference: str,
        expected_revision_number: int,
        reason_code: ReasonCode,
        meeting_kind: Optional[MeetingKind] = None,
        title: Optional[str] = None,
        public_summary: Optional[str] = None,
        local_date: Optional[str] = None,
        start_local_time: Optional[str] = None,
        end_local_time: Optional[str] = None,
        places: Optional[int] = None,
        visit_reference: Optional[str] = None,
        room_booking_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Repair a mis-keyed detail as a CORRECTION or PLACES_CHANGE revision.

        Args:
            session_reference: The meeting whose current revision is mis-keyed.
            expected_revision_number: The revision number last read; a mismatch is refused
                with REVISION_CONFLICT and nothing is written.
            reason_code: MIS_KEYED, PROGRAMME_REVISION, SPEAKER_REQUEST, ROOM_CHANGE or
                RAIL_TIMETABLE_CHANGE.
            meeting_kind: Corrected kind: KEYNOTE, ROUNDTABLE or BRIEFING; omit to keep it.
            title: Corrected public title; omit to keep the current title.
            public_summary: Corrected public blurb; omit to keep the current summary.
            local_date: Corrected local date YYYY-MM-DD; omit to keep the current date.
            start_local_time: Corrected local start HH:MM; omit to keep the current start.
            end_local_time: Corrected local non-inclusive end HH:MM; omit to keep it.
            places: Corrected place count; may not exceed the pinned room's capacity.
            visit_reference: Corrected visit reference, already recorded and not voided.
            room_booking_reference: Corrected room booking reference, already recorded and
                not voided.
            note: Optional internal note describing what was wrong; never published.

        Returns:
            The meeting in the get_session shape with the corrected current revision; the
            change_type is PLACES_CHANGE when only places changed, otherwise CORRECTION,
            and no previous_* move trail is set.
        """
        reason = _require_choice(
            reason_code,
            "reason_code",
            [
                "MIS_KEYED",
                "PROGRAMME_REVISION",
                "SPEAKER_REQUEST",
                "ROOM_CHANGE",
                "RAIL_TIMETABLE_CHANGE",
            ],
        )
        meeting = self._meeting(session_reference)
        self._check_expected_revision(meeting, expected_revision_number)
        previous = self._revision_of(meeting)
        if previous.session_status != "SCHEDULED":
            raise _Refusal(
                "SESSION_CANCELLED",
                "session " + meeting.session_reference
                + " is CANCELLED; reinstate it before correcting it.",
                "session_reference",
            )
        touched = [
            value
            for value in (
                meeting_kind,
                title,
                public_summary,
                local_date,
                start_local_time,
                end_local_time,
                places,
                visit_reference,
                room_booking_reference,
            )
            if value is not None
        ]
        if not touched:
            raise _Refusal(
                "INVALID_ARGUMENT",
                "supply at least one field to correct.",
                None,
            )
        fields = self._base_fields(previous)
        if meeting_kind is not None:
            fields["meeting_kind"] = _require_choice(
                meeting_kind, "meeting_kind", MEETING_KINDS
            )
        if title is not None:
            fields["title"] = _require_str(title, "title")
        if public_summary is not None:
            fields["public_summary"] = _require_str(public_summary, "public_summary")
        if places is not None:
            fields["places"] = _require_int(places, "places", 0)
        self._apply_time_and_room(
            fields,
            local_date,
            start_local_time,
            end_local_time,
            room_booking_reference,
            visit_reference,
        )
        self._validate_candidate(meeting.session_reference, fields)
        places_only = places is not None and len(touched) == 1
        change = "PLACES_CHANGE" if places_only else "CORRECTION"
        text: Optional[str] = None
        if note is not None:
            text = _require_str(note, "note")
        self._append_revision(meeting, previous, change, reason, text, fields)
        return self._session_view(self.config.sessions[meeting.session_reference])

    @tool
    @_guarded
    def cancel_session(
        self,
        session_reference: str,
        expected_revision_number: int,
        reason_code: ReasonCode,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Cancel a meeting as a CANCELLATION revision that keeps its detail readable.

        Args:
            session_reference: The meeting to cancel.
            expected_revision_number: The revision number last read; a mismatch is refused
                with REVISION_CONFLICT and nothing is written.
            reason_code: SPEAKER_REQUEST, PROGRAMME_REVISION, VISIT_WITHDRAWN or
                ROOM_BOOKING_RELEASED.
            note: Optional internal note; never published.

        Returns:
            The meeting in the get_session shape with session_status CANCELLED, its retained
            time, room and speaker detail, and has_unpublished_changes true; the next
            publication lists it with entry_status CANCELLED.
        """
        reason = _require_choice(
            reason_code,
            "reason_code",
            [
                "SPEAKER_REQUEST",
                "PROGRAMME_REVISION",
                "VISIT_WITHDRAWN",
                "ROOM_BOOKING_RELEASED",
            ],
        )
        meeting = self._meeting(session_reference)
        self._check_expected_revision(meeting, expected_revision_number)
        previous = self._revision_of(meeting)
        if previous.session_status == "CANCELLED":
            raise _Refusal(
                "ALREADY_CANCELLED",
                "session " + meeting.session_reference + " is already CANCELLED.",
                "session_reference",
            )
        fields = self._base_fields(previous)
        fields["session_status"] = "CANCELLED"
        text: Optional[str] = None
        if note is not None:
            text = _require_str(note, "note")
        self._append_revision(meeting, previous, "CANCELLATION", reason, text, fields)
        return self._session_view(self.config.sessions[meeting.session_reference])

    @tool
    @_guarded
    def reinstate_session(
        self,
        session_reference: str,
        expected_revision_number: int,
        reason_code: ReasonCode,
        local_date: Optional[str] = None,
        start_local_time: Optional[str] = None,
        end_local_time: Optional[str] = None,
        room_booking_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Restore a cancelled meeting to SCHEDULED with an optional new time and room.

        Args:
            session_reference: The cancelled meeting to reinstate.
            expected_revision_number: The revision number last read; a mismatch is refused
                with REVISION_CONFLICT and nothing is written.
            reason_code: PROGRAMME_REVISION, SPEAKER_REQUEST, ROOM_CHANGE or MIS_KEYED.
            local_date: Optional new local date YYYY-MM-DD; omit to keep the cancelled one.
            start_local_time: Optional new local start HH:MM; omit to keep the existing one.
            end_local_time: Optional new local non-inclusive end HH:MM; omit to keep it.
            room_booking_reference: Optional room booking reference to pin, already recorded
                and not voided; omit to keep the existing room pin.
            note: Optional internal note; never published.

        Returns:
            The meeting in the get_session shape with a REINSTATEMENT revision and
            session_status SCHEDULED; the earlier CANCELLATION revision and any version that
            published it stay readable.
        """
        reason = _require_choice(
            reason_code,
            "reason_code",
            ["PROGRAMME_REVISION", "SPEAKER_REQUEST", "ROOM_CHANGE", "MIS_KEYED"],
        )
        meeting = self._meeting(session_reference)
        self._check_expected_revision(meeting, expected_revision_number)
        previous = self._revision_of(meeting)
        if previous.session_status != "CANCELLED":
            raise _Refusal(
                "NOT_CANCELLED",
                "session " + meeting.session_reference
                + " is not CANCELLED, so it cannot be reinstated.",
                "session_reference",
            )
        fields = self._base_fields(previous)
        fields["session_status"] = "SCHEDULED"
        self._apply_time_and_room(
            fields,
            local_date,
            start_local_time,
            end_local_time,
            room_booking_reference,
        )
        self._validate_candidate(meeting.session_reference, fields)
        text: Optional[str] = None
        if note is not None:
            text = _require_str(note, "note")
        self._append_revision(meeting, previous, "REINSTATEMENT", reason, text, fields)
        return self._session_view(self.config.sessions[meeting.session_reference])

    @tool
    @_guarded
    def preview_schedule_version(self) -> Dict[str, Any]:
        """Validate what publishing would produce without allocating a version number.

        Returns:
            publishable (true only when no blocking finding exists),
            current_schedule_version_number, entries_that_would_be_published, findings (each
            with code, severity, session_reference and detail, plus
            conflicting_session_reference for overlaps) and warnings such as
            PROVISIONAL_ROOM_BOOKING. Nothing is written.
        """
        return self._preview()

    @tool
    @_guarded
    def publish_schedule_version(
        self,
        expected_schedule_version_number: int,
        publication_note: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Allocate the next schedule version and freeze every meeting's current revision.

        Args:
            expected_schedule_version_number: The CURRENT version number last read, from
                list_schedule_versions or get_published_schedule; a mismatch is refused with
                SCHEDULE_VERSION_CONFLICT and nothing is written.
            publication_note: Optional note recorded on the version; omitted means null.

        Returns:
            The new version in the get_schedule_version shape: schedule_version_number,
            published_at, status CURRENT, supersedes_schedule_version_number,
            publication_note, entry_count and every frozen entry. An unchanged schedule is
            refused with NO_CHANGE_SINCE_VERSION and no number is consumed.
        """
        expected = _require_int(
            expected_schedule_version_number, "expected_schedule_version_number", 1
        )
        current = self._current_version()
        actual = current.schedule_version_number if current else None
        if actual != expected:
            raise _Refusal(
                "SCHEDULE_VERSION_CONFLICT",
                "the CURRENT schedule version is " + str(actual) + ", not "
                + str(expected) + ".",
                "expected_schedule_version_number",
            )
        note: Optional[str] = None
        if publication_note is not None:
            note = _require_str(publication_note, "publication_note")
        report = self._preview()
        blocking = [
            item for item in report["findings"] if item["severity"] == "BLOCKING"
        ]
        if blocking:
            raise _Refusal(
                "PUBLICATION_BLOCKED",
                "publication is blocked by: "
                + ", ".join(item["code"] for item in blocking) + ".",
                None,
                findings=blocking,
            )
        number = expected + 1
        now = self._now()
        rows: List[ScheduleEntry] = []
        for reference in sorted(self.config.sessions):
            meeting = self.config.sessions[reference]
            revision = self._revision_of(meeting)
            rows.append(
                ScheduleEntry(
                    entry_id=str(number) + "#" + reference,
                    schedule_version_number=number,
                    session_reference=reference,
                    revision_number=revision.revision_number,
                    meeting_kind=revision.meeting_kind,
                    title=revision.title,
                    public_summary=revision.public_summary,
                    local_date=revision.local_date,
                    start_local_time=revision.start_local_time,
                    end_local_time=revision.end_local_time,
                    time_zone=TIME_ZONE,
                    start_at_utc=revision.start_at_utc,
                    end_at_utc=revision.end_at_utc,
                    room_booking_reference=revision.room_booking_reference,
                    room_name=revision.room_name,
                    visit_reference=revision.visit_reference,
                    speaker_display_name=revision.speaker_display_name,
                    places=revision.places,
                    entry_status=revision.session_status,
                )
            )
        version = ScheduleVersion(
            schedule_version_number=number,
            published_at=now,
            status="CURRENT",
            supersedes_schedule_version_number=expected,
            superseded_by_schedule_version_number=None,
            publication_note=note,
            entry_count=len(rows),
        )
        if current is not None:
            self.config.schedule_versions[str(expected)] = current.model_copy(
                update={
                    "status": "SUPERSEDED",
                    "superseded_by_schedule_version_number": number,
                }
            )
        self.config.schedule_versions[str(number)] = version
        for row in rows:
            self.config.schedule_entries[row.entry_id] = row
        return self._version_view(self.config.schedule_versions[str(number)])

    @tool
    @_guarded
    def list_schedule_versions(
        self, limit: Optional[int] = None, offset: Optional[int] = None
    ) -> Dict[str, Any]:
        """List every published schedule version newest first, with supersession links.

        Args:
            limit: Page size, 1-200; default 50.
            offset: Rows to skip; default 0.

        Returns:
            items (each with schedule_version_number, published_at, status, the
            supersedes/superseded_by pointers, publication_note and entry_count), total,
            limit and offset. Versions are never withdrawn or removed.
        """
        rows = [
            {
                "schedule_version_number": version.schedule_version_number,
                "published_at": version.published_at,
                "status": version.status,
                "supersedes_schedule_version_number": version.supersedes_schedule_version_number,
                "superseded_by_schedule_version_number": version.superseded_by_schedule_version_number,
                "publication_note": version.publication_note,
                "entry_count": version.entry_count,
            }
            for version in self.config.schedule_versions.values()
        ]
        rows.sort(key=lambda row: row["schedule_version_number"], reverse=True)
        return self._page(rows, limit, offset)

    @tool
    @_guarded
    def get_schedule_version(self, schedule_version_number: int) -> Dict[str, Any]:
        """Read one numbered published version exactly as published, operator view.

        Args:
            schedule_version_number: The version number to read, e.g. 2.

        Returns:
            The version header plus every frozen entry, including visit_reference,
            room_booking_reference, public_summary and entry_status. An unpublished number is
            refused with SCHEDULE_VERSION_NOT_FOUND.
        """
        number = _require_int(schedule_version_number, "schedule_version_number", 1)
        version = self.config.schedule_versions.get(str(number))
        if version is None:
            raise _Refusal(
                "SCHEDULE_VERSION_NOT_FOUND",
                "schedule version " + str(number) + " has never been published.",
                "schedule_version_number",
            )
        return self._version_view(version)

    @tool
    @_guarded
    def get_published_schedule(
        self, schedule_version_number: Optional[int] = None
    ) -> Dict[str, Any]:
        """Read the public-safe published schedule, current or one numbered version.

        Args:
            schedule_version_number: Optional version to read; omitted serves the CURRENT
                published version.

        Returns:
            schedule_version_number to cite, published_at, is_current, the
            superseded_by_schedule_version_number pointer (null when current), time_zone,
            utc_offset and entries ordered by local date then start time. Each entry exposes
            session_reference, meeting_kind, title, public_summary, local date and times,
            start_at_utc, end_at_utc, room_name, speaker_display_name, places and
            entry_status; peer references and internal notes are never exposed.
        """
        if schedule_version_number is None:
            version = self._current_version()
            if version is None:
                raise _Refusal(
                    "SCHEDULE_VERSION_NOT_FOUND",
                    "no schedule version has been published yet.",
                    "schedule_version_number",
                )
        else:
            number = _require_int(
                schedule_version_number, "schedule_version_number", 1
            )
            version = self.config.schedule_versions.get(str(number))
            if version is None:
                raise _Refusal(
                    "SCHEDULE_VERSION_NOT_FOUND",
                    "schedule version " + str(number) + " has never been published.",
                    "schedule_version_number",
                )
        entries: List[Dict[str, Any]] = []
        for entry in self._entries_of(version.schedule_version_number):
            entries.append(
                {
                    "session_reference": entry.session_reference,
                    "meeting_kind": entry.meeting_kind,
                    "title": entry.title,
                    "public_summary": entry.public_summary,
                    "local_date": entry.local_date,
                    "start_local_time": entry.start_local_time,
                    "end_local_time": entry.end_local_time,
                    "time_zone": entry.time_zone,
                    "utc_offset": UTC_OFFSET,
                    "start_at_utc": entry.start_at_utc,
                    "end_at_utc": entry.end_at_utc,
                    "room_name": entry.room_name,
                    "speaker_display_name": entry.speaker_display_name,
                    "places": entry.places,
                    "entry_status": entry.entry_status,
                }
            )
        return {
            "schedule_version_number": version.schedule_version_number,
            "published_at": version.published_at,
            "is_current": version.status == "CURRENT",
            "superseded_by_schedule_version_number": version.superseded_by_schedule_version_number,
            "time_zone": TIME_ZONE,
            "utc_offset": UTC_OFFSET,
            "entries": entries,
        }

    # TOOL_MARKER


DATABASE_SCHEMA = [
    Meeting,
    SessionRevision,
    VisitPriorRead,
    BookedWindowLine,
    RoomPriorRead,
    VisitMirror,
    RoomBookingMirror,
    ScheduleVersion,
    ScheduleEntry,
    MainModel,
]

TOOL_CLASS = SessionBoard
