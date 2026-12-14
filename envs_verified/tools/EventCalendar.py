from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


EDT = timezone(timedelta(hours=-4), name="EDT")
UTC = timezone.utc

EVENT_KINDS = ("club_session", "time_trial", "race")
LIFECYCLE_STATUSES = ("draft", "published", "cancelled", "retired")
REVISION_REASON_CODES = (
    "RESCHEDULE_DATE",
    "RESCHEDULE_TIME",
    "VENUE_CHANGE",
    "ROUTE_CHANGE",
    "SESSION_PLAN_UPDATE",
    "ENTRY_DEADLINE_CHANGE",
    "ENTRY_CLOSED_EARLY",
    "DETAIL_CORRECTION",
    "CANCELLATION_WEATHER",
    "CANCELLATION_DUPLICATE",
    "CANCELLATION_PUBLISHED_IN_ERROR",
    "REINSTATEMENT",
    "RETIREMENT",
)
CANCELLATION_REASON_CODES = (
    "CANCELLATION_WEATHER",
    "CANCELLATION_DUPLICATE",
    "CANCELLATION_PUBLISHED_IN_ERROR",
)
ACTIVITY_KINDS = (
    "draft_created",
    "draft_updated",
    "draft_discarded",
    "published",
    "revised",
    "cancelled",
    "reinstated",
    "registration_closed",
    "retired",
)


class _InputError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field


class _UnsetType(str):
    """Sentinel default distinguishing 'not supplied' from an explicit null."""


UNSET = _UnsetType("__unset__")


def _is_unset(value) -> bool:
    return value is UNSET or value == "__unset__"


def _optional_string(value, field: str) -> Optional[str]:
    if _is_unset(value) or value is None:
        return None
    if not isinstance(value, str):
        raise _InputError("invalid_parameter", f"{field} must be a string", field)
    return value


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    return {"error": {"code": code, "message": message, "field": field}}


def _iso_z(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise _InputError("invalid_parameter", "instant must be an ISO 8601 string", "current_time")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise _InputError("invalid_parameter", f"invalid ISO 8601 instant: {value}", "current_time") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _require_string(value, field: str, nullable: bool = False) -> Optional[str]:
    if value is None:
        if nullable:
            return None
        raise _InputError("invalid_parameter", f"{field} is required and must be a string", field)
    if not isinstance(value, str):
        raise _InputError("invalid_parameter", f"{field} must be a string", field)
    return value


def _strict_date(value, field: str) -> date:
    text = _require_string(value, field)
    if len(text) != 10 or text[4] != "-" or text[7] != "-":
        raise _InputError("invalid_parameter", f"{field} must be YYYY-MM-DD", field)
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError as exc:
        raise _InputError("invalid_parameter", f"{field} is not a valid calendar date: {text}", field) from exc
    if parsed.strftime("%Y-%m-%d") != text:
        raise _InputError("invalid_parameter", f"{field} must be YYYY-MM-DD", field)
    return parsed


def _strict_time(value, field: str) -> time:
    text = _require_string(value, field)
    if len(text) != 5 or text[2] != ":":
        raise _InputError("invalid_parameter", f"{field} must be HH:MM in 24-hour time", field)
    try:
        parsed = datetime.strptime(text, "%H:%M").time()
    except ValueError as exc:
        raise _InputError("invalid_parameter", f"{field} is not a valid 24-hour time: {text}", field) from exc
    if parsed.strftime("%H:%M") != text:
        raise _InputError("invalid_parameter", f"{field} must be HH:MM in 24-hour time", field)
    return parsed


def _strict_deadline(value, field: str) -> datetime:
    text = _require_string(value, field)
    if len(text) != 16 or text[4] != "-" or text[7] != "-" or text[10] != "T" or text[13] != ":":
        raise _InputError("invalid_parameter", f"{field} must be YYYY-MM-DDTHH:MM", field)
    try:
        parsed = datetime.strptime(text, "%Y-%m-%dT%H:%M")
    except ValueError as exc:
        raise _InputError("invalid_parameter", f"{field} is not a valid local date and time: {text}", field) from exc
    if parsed.strftime("%Y-%m-%dT%H:%M") != text:
        raise _InputError("invalid_parameter", f"{field} must be YYYY-MM-DDTHH:MM", field)
    return parsed


def _local_instant(local_date: str, local_time: str) -> datetime:
    day = _strict_date(local_date, "local_date")
    clock = _strict_time(local_time, "start_local_time")
    return datetime(day.year, day.month, day.day, clock.hour, clock.minute, tzinfo=EDT)


def _deadline_instant(value: str) -> datetime:
    parsed = _strict_deadline(value, "registration_deadline_local")
    return parsed.replace(tzinfo=EDT)


class Venue(BaseModel):
    venue_code: str
    name: str
    street_address: str
    municipality: str = "Elmridge, MA"
    facility_kind: Literal["track", "road", "trail", "fairground"]
    default_meeting_point: str
    notes: Optional[str] = None


class SeasonBlock(BaseModel):
    code: Literal["SUM2026", "AUT2026"]
    name: str
    start_date: str
    end_date: str
    typical_slots: str


class ClubEvent(BaseModel):
    event_reference: str
    event_kind: Literal["club_session", "time_trial", "race"]
    season_block_code: Literal["SUM2026", "AUT2026"]
    lifecycle_status: Literal["draft", "published", "cancelled", "retired"]
    current_revision_number: int = Field(ge=1)
    created_at_utc: str
    updated_at_utc: str


class EventRevision(BaseModel):
    revision_id: str
    event_reference: str
    revision_number: int = Field(ge=1)
    revision_status: Literal["confirmed", "cancelled"]
    published_at_utc: str
    local_date: str
    start_local_time: str
    end_local_time: str
    start_at_utc: str
    time_zone: str = "America/New_York"
    utc_offset: str = "-04:00"
    venue_code: str
    location_detail: Optional[str] = None
    location_text: str
    title: str
    session_focus: Optional[str] = None
    distance_km: Optional[float] = Field(default=None, ge=0)
    registration_deadline_local: Optional[str] = None
    registration_state: Literal["not_applicable", "open", "closed"] = "not_applicable"
    public_notes: Optional[str] = None
    organizer_notes: Optional[str] = None
    reason_code: Optional[Literal[
        "RESCHEDULE_DATE",
        "RESCHEDULE_TIME",
        "VENUE_CHANGE",
        "ROUTE_CHANGE",
        "SESSION_PLAN_UPDATE",
        "ENTRY_DEADLINE_CHANGE",
        "ENTRY_CLOSED_EARLY",
        "DETAIL_CORRECTION",
        "CANCELLATION_WEATHER",
        "CANCELLATION_DUPLICATE",
        "CANCELLATION_PUBLISHED_IN_ERROR",
        "REINSTATEMENT",
        "RETIREMENT",
    ]] = None
    change_summary: Optional[str] = None
    supersedes_revision_number: Optional[int] = None


class EventDraft(BaseModel):
    draft_id: str
    event_kind: Literal["club_session", "time_trial", "race"]
    season_block_code: Literal["SUM2026", "AUT2026"]
    title: str
    local_date: str
    start_local_time: str
    end_local_time: str
    venue_code: str
    location_detail: Optional[str] = None
    session_focus: Optional[str] = None
    distance_km: Optional[float] = Field(default=None, ge=0)
    registration_deadline_local: Optional[str] = None
    public_notes: Optional[str] = None
    organizer_notes: Optional[str] = None
    created_at_utc: str
    updated_at_utc: str


class EventActivity(BaseModel):
    activity_id: int = Field(ge=1)
    activity_kind: Literal[
        "draft_created",
        "draft_updated",
        "draft_discarded",
        "published",
        "revised",
        "cancelled",
        "reinstated",
        "registration_closed",
        "retired",
    ]
    event_reference: Optional[str] = None
    draft_id: Optional[str] = None
    revision_number: Optional[int] = None
    occurred_at_utc: str
    reason_code: Optional[str] = None
    note: Optional[str] = None


def _default_venues() -> Dict[str, Venue]:
    rows = [
        Venue(
            venue_code="TRACK-ELM",
            name="Elmridge High School Track",
            street_address="45 Ridge Street, Elmridge, MA",
            facility_kind="track",
            default_meeting_point="North gate by the equipment shed",
            notes="Lights until 20:30; parking in the Ridge Street lot.",
        ),
        Venue(
            venue_code="COMMON-ELM",
            name="Elmridge Common",
            street_address="Main Street & Maple Avenue, Elmridge, MA",
            facility_kind="road",
            default_meeting_point="Bandstand",
            notes="No parking on the common; use the library lot.",
        ),
        Venue(
            venue_code="MILLPOND",
            name="Mill Pond Loop",
            street_address="Mill Pond parking lot, Elmridge, MA",
            facility_kind="trail",
            default_meeting_point="Lot entrance kiosk",
            notes="Shared-use path; keep right.",
        ),
        Venue(
            venue_code="FAIR-HARVEST",
            name="Elmridge Harvest Fairgrounds",
            street_address="1200 County Road, Elmridge, MA",
            facility_kind="fairground",
            default_meeting_point="Grandstand steps",
            notes="Race-day parking opens at 07:00.",
        ),
    ]
    return {row.venue_code: row for row in rows}


def _default_season_blocks() -> Dict[str, SeasonBlock]:
    rows = [
        SeasonBlock(
            code="SUM2026",
            name="Summer session block",
            start_date="2026-07-20",
            end_date="2026-08-30",
            typical_slots="Thu 18:30 track, Sat 08:00 long run",
        ),
        SeasonBlock(
            code="AUT2026",
            name="Autumn build to Harvest 10K",
            start_date="2026-08-31",
            end_date="2026-10-04",
            typical_slots="Tue 18:30 tempo, Sun 09:00 long run",
        ),
    ]
    return {row.code: row for row in rows}


def _opening_revision(
    event_reference: str,
    local_date: str,
    start_local_time: str,
    end_local_time: str,
    venue_code: str,
    location_detail: str,
    location_text: str,
    title: str,
    session_focus: Optional[str],
    distance_km: Optional[float],
    registration_deadline_local: Optional[str],
    registration_state: Literal["not_applicable", "open", "closed"],
    public_notes: Optional[str],
    organizer_notes: Optional[str],
    published_at_utc: str = "2026-07-01T13:00:00Z",
) -> EventRevision:
    start_dt = _local_instant(local_date, start_local_time)
    return EventRevision(
        revision_id=f"{event_reference}#1",
        event_reference=event_reference,
        revision_number=1,
        revision_status="confirmed",
        published_at_utc=published_at_utc,
        local_date=local_date,
        start_local_time=start_local_time,
        end_local_time=end_local_time,
        start_at_utc=_iso_z(start_dt),
        venue_code=venue_code,
        location_detail=location_detail,
        location_text=location_text,
        title=title,
        session_focus=session_focus,
        distance_km=distance_km,
        registration_deadline_local=registration_deadline_local,
        registration_state=registration_state,
        public_notes=public_notes,
        organizer_notes=organizer_notes,
        reason_code=None,
        change_summary="Initial publication",
        supersedes_revision_number=None,
    )


def _default_events() -> Dict[str, ClubEvent]:
    rows = [
        ClubEvent(
            event_reference="EVT-2026-0001",
            event_kind="club_session",
            season_block_code="SUM2026",
            lifecycle_status="published",
            current_revision_number=1,
            created_at_utc="2026-07-01T13:00:00Z",
            updated_at_utc="2026-07-01T13:00:00Z",
        ),
        ClubEvent(
            event_reference="EVT-2026-0002",
            event_kind="club_session",
            season_block_code="SUM2026",
            lifecycle_status="published",
            current_revision_number=1,
            created_at_utc="2026-07-01T13:00:00Z",
            updated_at_utc="2026-07-01T13:00:00Z",
        ),
        ClubEvent(
            event_reference="EVT-2026-0003",
            event_kind="time_trial",
            season_block_code="SUM2026",
            lifecycle_status="published",
            current_revision_number=1,
            created_at_utc="2026-07-01T13:00:00Z",
            updated_at_utc="2026-07-01T13:00:00Z",
        ),
        ClubEvent(
            event_reference="EVT-2026-0004",
            event_kind="race",
            season_block_code="AUT2026",
            lifecycle_status="published",
            current_revision_number=1,
            created_at_utc="2026-07-01T13:00:00Z",
            updated_at_utc="2026-07-01T13:00:00Z",
        ),
    ]
    return {row.event_reference: row for row in rows}


def _default_revisions() -> Dict[str, EventRevision]:
    rows = [
        _opening_revision(
            "EVT-2026-0001",
            "2026-07-23",
            "18:30",
            "19:45",
            "TRACK-ELM",
            "North gate by the equipment shed",
            "Elmridge High School Track, 45 Ridge Street, Elmridge, MA",
            "Track session — 8×400 m",
            "8×400 m on the track, spikes optional",
            None,
            None,
            "not_applicable",
            "All paces welcome.",
            "Confirm lights with facilities.",
        ),
        _opening_revision(
            "EVT-2026-0002",
            "2026-07-25",
            "08:00",
            "09:00",
            "COMMON-ELM",
            "Bandstand",
            "Elmridge Common, Main Street & Maple Avenue, Elmridge, MA",
            "Easy 8K social run",
            "Easy 8K on the common loop",
            8.0,
            None,
            "not_applicable",
            "All paces welcome; coffee after.",
            "Bring the club banner.",
        ),
        _opening_revision(
            "EVT-2026-0003",
            "2026-08-08",
            "09:00",
            "10:00",
            "MILLPOND",
            "Lot entrance kiosk",
            "Mill Pond Loop, Mill Pond parking lot, Elmridge, MA",
            "Mill Pond 5K time trial",
            "5K time trial on the Mill Pond loop",
            5.0,
            "2026-08-06T18:00",
            "open",
            "Arrive 15 minutes early to warm up.",
            "Confirm timing volunteers.",
        ),
        _opening_revision(
            "EVT-2026-0004",
            "2026-10-04",
            "09:00",
            "11:00",
            "FAIR-HARVEST",
            "Grandstand steps",
            "Elmridge Harvest Fairgrounds, 1200 County Road, Elmridge, MA",
            "Elmridge Harvest 10K",
            None,
            10.0,
            "2026-09-25T23:59",
            "open",
            "Target race for the summer and autumn blocks.",
            "Confirm finish-line timing crew.",
        ),
    ]
    return {row.revision_id: row for row in rows}


def _default_drafts() -> Dict[str, EventDraft]:
    row = EventDraft(
        draft_id="DRF-0001",
        event_kind="club_session",
        season_block_code="SUM2026",
        title="Hill session — Ridge Street repeats",
        local_date="2026-08-20",
        start_local_time="18:30",
        end_local_time="19:30",
        venue_code="COMMON-ELM",
        location_detail="Bandstand",
        session_focus="6×3 min uphill",
        distance_km=None,
        registration_deadline_local=None,
        public_notes=None,
        organizer_notes="Awaiting confirmation of road closure.",
        created_at_utc="2026-07-20T13:05:00Z",
        updated_at_utc="2026-07-20T13:05:00Z",
    )
    return {row.draft_id: row}


def _default_activities() -> Dict[str, EventActivity]:
    rows = [
        EventActivity(
            activity_id=1,
            activity_kind="draft_created",
            event_reference=None,
            draft_id="DRF-0001",
            revision_number=None,
            occurred_at_utc="2026-07-20T13:05:00Z",
            reason_code=None,
            note="Hill session — Ridge Street repeats",
        ),
        EventActivity(
            activity_id=2,
            activity_kind="published",
            event_reference="EVT-2026-0001",
            draft_id=None,
            revision_number=1,
            occurred_at_utc="2026-07-01T13:00:00Z",
            reason_code=None,
            note="Initial publication",
        ),
        EventActivity(
            activity_id=3,
            activity_kind="published",
            event_reference="EVT-2026-0002",
            draft_id=None,
            revision_number=1,
            occurred_at_utc="2026-07-01T13:00:00Z",
            reason_code=None,
            note="Initial publication",
        ),
        EventActivity(
            activity_id=4,
            activity_kind="published",
            event_reference="EVT-2026-0003",
            draft_id=None,
            revision_number=1,
            occurred_at_utc="2026-07-01T13:00:00Z",
            reason_code=None,
            note="Initial publication",
        ),
        EventActivity(
            activity_id=5,
            activity_kind="published",
            event_reference="EVT-2026-0004",
            draft_id=None,
            revision_number=1,
            occurred_at_utc="2026-07-01T13:00:00Z",
            reason_code=None,
            note="Initial publication",
        ),
    ]
    return {str(row.activity_id): row for row in rows}


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    venues: Dict[str, Venue] = Field(default_factory=_default_venues)
    season_blocks: Dict[str, SeasonBlock] = Field(default_factory=_default_season_blocks)
    events: Dict[str, ClubEvent] = Field(default_factory=_default_events)
    revisions: Dict[str, EventRevision] = Field(default_factory=_default_revisions)
    drafts: Dict[str, EventDraft] = Field(default_factory=_default_drafts)
    activities: Dict[str, EventActivity] = Field(default_factory=_default_activities)
    event_seq: int = 4
    draft_seq: int = 1
    activity_seq: int = 5


AUTHORING_POLICY = {
    "seed": [
        "/venues",
        "/season_blocks",
        "/events",
        "/revisions",
        "/drafts",
        "/activities",
    ],
    "advance": ["/events", "/revisions", "/drafts", "/activities"],
    "protected": [
        "/events/*/event_reference",
        "/events/*/created_at_utc",
        "/revisions/*/revision_id",
        "/revisions/*/event_reference",
        "/revisions/*/revision_number",
        "/revisions/*/published_at_utc",
    ],
    "collections": {
        "/events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_pattern": r"EVT-\d{4}-(\d+)$",
        },
        "/drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-",
        },
        "/revisions": {"key": "revision_id"},
        "/venues": {"key": "venue_code"},
        "/season_blocks": {"key": "code"},
    },
}


def _auth_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _auth_deadline(value: str) -> datetime:
    return datetime.strptime(value, "%Y-%m-%dT%H:%M")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    events = after.get("events", {})
    revisions = after.get("revisions", {})
    drafts = after.get("drafts", {})
    venues = after.get("venues", {})
    blocks = after.get("season_blocks", {})
    activities = after.get("activities", {})

    for key, event in events.items():
        if event.get("event_reference") != key:
            raise ValueError(f"event {key}: event_reference field must equal its collection key")
        if event.get("season_block_code") not in blocks:
            raise ValueError(
                f"event {key}: season_block_code {event.get('season_block_code')!r} is unknown; "
                f"accepted values are {sorted(blocks)}"
            )
        current = event.get("current_revision_number")
        history = [
            rev for rev in revisions.values()
            if rev.get("event_reference") == key
        ]
        numbers = [rev.get("revision_number") for rev in history]
        if current not in numbers:
            raise ValueError(
                f"event {key}: current_revision_number {current!r} has no matching revision; "
                f"existing revisions are {sorted(numbers)}"
            )
        if current != max(numbers):
            raise ValueError(
                f"event {key}: current_revision_number {current!r} must be the highest revision, "
                f"which is {max(numbers)}"
            )
        current_rev = next(rev for rev in history if rev.get("revision_number") == current)
        status = event.get("lifecycle_status")
        if status in ("cancelled", "retired") and current_rev.get("revision_status") != "cancelled":
            raise ValueError(
                f"event {key}: lifecycle_status {status!r} requires the current revision to be cancelled"
            )
        if status == "published" and current_rev.get("revision_status") != "confirmed":
            raise ValueError(
                f"event {key}: lifecycle_status 'published' requires the current revision to be confirmed"
            )

    for key, rev in revisions.items():
        ref = rev.get("event_reference")
        number = rev.get("revision_number")
        expected_key = f"{ref}#{number}"
        if key != expected_key:
            raise ValueError(f"revision {key}: revision_id must be {expected_key!r}")
        if ref not in events:
            raise ValueError(f"revision {key}: event_reference {ref!r} does not name an existing event")
        if rev.get("venue_code") not in venues:
            raise ValueError(
                f"revision {key}: venue_code {rev.get('venue_code')!r} is unknown; "
                f"accepted values are {sorted(venues)}"
            )
        block = blocks.get(events[ref].get("season_block_code"))
        if block is None:
            raise ValueError(f"revision {key}: owning event has an unknown season block")
        local_day = _auth_date(rev.get("local_date"))
        if not (_auth_date(block["start_date"]) <= local_day <= _auth_date(block["end_date"])):
            raise ValueError(
                f"revision {key}: local_date {rev.get('local_date')} is outside season block "
                f"{block['code']} ({block['start_date']} to {block['end_date']})"
            )
        start = _local_instant(rev.get("local_date"), rev.get("start_local_time"))
        end = _local_instant(rev.get("local_date"), rev.get("end_local_time"))
        if end <= start:
            raise ValueError(f"revision {key}: end_local_time must be later than start_local_time")
        deadline = rev.get("registration_deadline_local")
        kind = events[ref].get("event_kind")
        if kind == "club_session" and deadline is not None:
            raise ValueError(f"revision {key}: registration_deadline_local must be null for club_session")
        if deadline is not None:
            deadline_dt = _auth_deadline(deadline).replace(tzinfo=EDT)
            if deadline_dt >= start:
                raise ValueError(
                    f"revision {key}: registration_deadline_local must be strictly earlier than the start instant"
                )
        if kind in ("time_trial", "race") and rev.get("distance_km") is None:
            raise ValueError(f"revision {key}: distance_km is required for {kind}")
        if number == 1:
            if rev.get("supersedes_revision_number") is not None:
                raise ValueError(f"revision {key}: revision 1 must not supersede another revision")
        else:
            if rev.get("supersedes_revision_number") != number - 1:
                raise ValueError(
                    f"revision {key}: supersedes_revision_number must be {number - 1}"
                )
            prior = revisions.get(f"{ref}#{number - 1}")
            if prior is None:
                raise ValueError(f"revision {key}: predecessor {ref}#{number - 1} is missing")

    for key, draft in drafts.items():
        if draft.get("draft_id") != key:
            raise ValueError(f"draft {key}: draft_id field must equal its collection key")
        if draft.get("venue_code") not in venues:
            raise ValueError(
                f"draft {key}: venue_code {draft.get('venue_code')!r} is unknown; "
                f"accepted values are {sorted(venues)}"
            )
        block = blocks.get(draft.get("season_block_code"))
        if block is None:
            raise ValueError(f"draft {key}: season_block_code is unknown")
        local_day = _auth_date(draft.get("local_date"))
        if not (_auth_date(block["start_date"]) <= local_day <= _auth_date(block["end_date"])):
            raise ValueError(
                f"draft {key}: local_date {draft.get('local_date')} is outside season block "
                f"{block['code']} ({block['start_date']} to {block['end_date']})"
            )
        start = _local_instant(draft.get("local_date"), draft.get("start_local_time"))
        end = _local_instant(draft.get("local_date"), draft.get("end_local_time"))
        if end <= start:
            raise ValueError(f"draft {key}: end_local_time must be later than start_local_time")
        deadline = draft.get("registration_deadline_local")
        if draft.get("event_kind") == "club_session" and deadline is not None:
            raise ValueError(f"draft {key}: registration_deadline_local must be null for club_session")
        if deadline is not None and _auth_deadline(deadline).replace(tzinfo=EDT) >= start:
            raise ValueError(
                f"draft {key}: registration_deadline_local must be strictly earlier than the start instant"
            )
        if draft.get("event_kind") in ("time_trial", "race") and draft.get("distance_km") is None:
            raise ValueError(f"draft {key}: distance_km is required for {draft.get('event_kind')}")

    for key, activity in activities.items():
        ref = activity.get("event_reference")
        if ref is not None and ref not in events:
            raise ValueError(f"activity {key}: event_reference {ref!r} does not name an existing event")


class EventCalendar:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _local_now(self) -> datetime:
        return self._now().astimezone(EDT)

    def _guard(self, func, *args, **kwargs) -> dict:
        try:
            return func(*args, **kwargs)
        except _InputError as exc:
            return _error(exc.code, exc.message, exc.field)
        except Exception as exc:  # noqa: BLE001 - never leave state half-written or crash the caller
            return _error("internal_error", f"request could not be completed: {exc}", None)

    def _commit(self, mutate) -> None:
        before = self.config.model_dump()
        data = self.config.model_dump()
        mutate(data)
        candidate = MainModel(**data)
        after = candidate.model_dump()
        validate_authoring(before, after, "advance")
        self.config = candidate

    def _build_revision(
        self,
        event_reference: str,
        number: int,
        fields: dict,
        revision_status: str,
        reason_code: Optional[str],
        change_summary: Optional[str],
        supersedes: Optional[int],
    ) -> EventRevision:
        return EventRevision(
            revision_id=f"{event_reference}#{number}",
            event_reference=event_reference,
            revision_number=number,
            revision_status=revision_status,
            published_at_utc=_iso_z(self._now()),
            local_date=fields["local_date"],
            start_local_time=fields["start_local_time"],
            end_local_time=fields["end_local_time"],
            start_at_utc=fields.get("start_at_utc")
            or _iso_z(_local_instant(fields["local_date"], fields["start_local_time"])),
            venue_code=fields["venue_code"],
            location_detail=fields["location_detail"],
            location_text=fields["location_text"],
            title=fields["title"],
            session_focus=fields["session_focus"],
            distance_km=fields["distance_km"],
            registration_deadline_local=fields["registration_deadline_local"],
            registration_state=self._registration_state(fields["registration_deadline_local"]),
            public_notes=fields["public_notes"],
            organizer_notes=fields["organizer_notes"],
            reason_code=reason_code,
            change_summary=change_summary,
            supersedes_revision_number=supersedes,
        )

    def _detail_fields(self, revision: EventRevision) -> dict:
        venue = self._venue(revision.venue_code)
        return {
            "event_kind": None,
            "season_block_code": None,
            "title": revision.title,
            "local_date": revision.local_date,
            "start_local_time": revision.start_local_time,
            "end_local_time": revision.end_local_time,
            "start_at_utc": _iso_z(
                _local_instant(revision.local_date, revision.start_local_time)
            ),
            "venue_code": revision.venue_code,
            "location_detail": revision.location_detail,
            "location_text": f"{venue.name}, {venue.street_address}",
            "session_focus": revision.session_focus,
            "distance_km": revision.distance_km,
            "registration_deadline_local": revision.registration_deadline_local,
            "public_notes": revision.public_notes,
            "organizer_notes": revision.organizer_notes,
        }

    def _checked_fields(
        self,
        event_kind: str,
        season_block_code: str,
        fields: dict,
        require_future: bool = True,
    ) -> dict:
        checked = self._validate_detail(
            event_kind,
            season_block_code,
            fields["local_date"],
            fields["start_local_time"],
            fields["end_local_time"],
            fields["venue_code"],
            fields["distance_km"],
            fields["registration_deadline_local"],
            require_future=require_future,
        )
        venue = self._venue(fields["venue_code"])
        detail = fields["location_detail"]
        if detail is None:
            detail = venue.default_meeting_point
        out = dict(fields)
        out["location_detail"] = detail
        out["location_text"] = checked["location_text"]
        out["start_at_utc"] = checked["start_at_utc"]
        out["distance_km"] = checked["distance_km"]
        out["registration_deadline_local"] = checked["registration_deadline_local"]
        return out

    def _peek_event_reference(self) -> tuple:
        year = self._local_now().year
        number = self.config.event_seq
        taken = set(self.config.events.keys())
        while True:
            number += 1
            candidate = f"EVT-{year}-{number:04d}"
            if candidate not in taken and not any(
                rev.event_reference == candidate for rev in self.config.revisions.values()
            ):
                return candidate, number

    def _peek_draft_id(self) -> tuple:
        number = self.config.draft_seq
        while True:
            number += 1
            candidate = f"DRF-{number:04d}"
            if candidate not in self.config.drafts:
                return candidate, number

    def _append_activity(
        self,
        data: dict,
        activity_kind: str,
        event_reference: Optional[str] = None,
        draft_id: Optional[str] = None,
        revision_number: Optional[int] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
    ) -> None:
        number = data["activity_seq"] + 1
        data["activity_seq"] = number
        data["activities"][str(number)] = EventActivity(
            activity_id=number,
            activity_kind=activity_kind,
            event_reference=event_reference,
            draft_id=draft_id,
            revision_number=revision_number,
            occurred_at_utc=_iso_z(self._now()),
            reason_code=reason_code,
            note=note,
        ).model_dump()

    def _block(self, code: str) -> SeasonBlock:
        block = self.config.season_blocks.get(code)
        if block is None:
            raise _InputError(
                "invalid_parameter",
                f"Unknown season_block_code {code}; accepted values are {sorted(self.config.season_blocks)}",
                "season_block_code",
            )
        return block

    def _venue(self, code: str) -> Venue:
        venue = self.config.venues.get(code)
        if venue is None:
            raise _InputError(
                "invalid_parameter",
                f"Unknown venue_code {code}; accepted values are {sorted(self.config.venues)}",
                "venue_code",
            )
        return venue

    def _validate_detail(
        self,
        event_kind: str,
        season_block_code: str,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        venue_code: str,
        distance_km,
        registration_deadline_local,
        require_future: bool = True,
    ) -> dict:
        if event_kind not in EVENT_KINDS:
            raise _InputError(
                "invalid_parameter",
                f"event_kind must be one of {', '.join(EVENT_KINDS)}",
                "event_kind",
            )
        block = self._block(season_block_code)
        day = _strict_date(local_date, "local_date")
        if not (_auth_date(block.start_date) <= day <= _auth_date(block.end_date)):
            raise _InputError(
                "invalid_parameter",
                f"local_date {local_date} falls outside season block {block.code} "
                f"({block.start_date} to {block.end_date})",
                "local_date",
            )
        start_clock = _strict_time(start_local_time, "start_local_time")
        end_clock = _strict_time(end_local_time, "end_local_time")
        if end_clock <= start_clock:
            raise _InputError(
                "invalid_parameter",
                "end_local_time must be later than start_local_time",
                "end_local_time",
            )
        venue = self._venue(venue_code)
        if distance_km is not None:
            if isinstance(distance_km, bool) or not isinstance(distance_km, (int, float)):
                raise _InputError("invalid_parameter", "distance_km must be a number", "distance_km")
            if not math.isfinite(float(distance_km)) or float(distance_km) < 0:
                raise _InputError(
                    "invalid_parameter",
                    "distance_km must be a finite number greater than or equal to 0",
                    "distance_km",
                )
            distance_value = float(distance_km)
        else:
            distance_value = None
        if event_kind in ("time_trial", "race") and distance_value is None:
            raise _InputError(
                "invalid_parameter",
                f"distance_km is required for {event_kind} events",
                "distance_km",
            )
        start_dt = datetime(
            day.year, day.month, day.day, start_clock.hour, start_clock.minute, tzinfo=EDT
        )
        end_dt = datetime(
            day.year, day.month, day.day, end_clock.hour, end_clock.minute, tzinfo=EDT
        )
        if require_future and start_dt <= self._now():
            raise _InputError(
                "invalid_parameter",
                f"start instant {local_date}T{start_local_time} must be after current_time "
                f"{self.config.current_time}",
                "local_date",
            )
        deadline_value = None
        if registration_deadline_local is not None:
            if event_kind == "club_session":
                raise _InputError(
                    "invalid_parameter",
                    "registration_deadline_local must be omitted for club_session events",
                    "registration_deadline_local",
                )
            deadline_dt = _deadline_instant(registration_deadline_local)
            if deadline_dt >= start_dt:
                raise _InputError(
                    "invalid_parameter",
                    "registration_deadline_local must be strictly earlier than the start instant",
                    "registration_deadline_local",
                )
            deadline_value = registration_deadline_local
        elif event_kind == "race":
            raise _InputError(
                "invalid_parameter",
                "registration_deadline_local is required for race events",
                "registration_deadline_local",
            )
        location_text = f"{venue.name}, {venue.street_address}"
        return {
            "start_dt": start_dt,
            "end_dt": end_dt,
            "start_at_utc": _iso_z(start_dt),
            "location_text": location_text,
            "distance_km": distance_value,
            "registration_deadline_local": deadline_value,
        }

    def _registration_state(self, deadline: Optional[str]) -> str:
        if deadline is None:
            return "not_applicable"
        return "closed" if _deadline_instant(deadline) <= self._now() else "open"

    def _revision_public(self, revision: EventRevision) -> dict:
        return {
            "revision_number": revision.revision_number,
            "revision_status": revision.revision_status,
            "published_at_utc": revision.published_at_utc,
            "local_date": revision.local_date,
            "start_local_time": revision.start_local_time,
            "end_local_time": revision.end_local_time,
            "start_at_utc": revision.start_at_utc,
            "time_zone": revision.time_zone,
            "utc_offset": revision.utc_offset,
            "venue_code": revision.venue_code,
            "location_detail": revision.location_detail,
            "location_text": revision.location_text,
            "title": revision.title,
            "session_focus": revision.session_focus,
            "distance_km": revision.distance_km,
            "registration_deadline_local": revision.registration_deadline_local,
            "registration_state": self._registration_state(revision.registration_deadline_local),
            "public_notes": revision.public_notes,
            "organizer_notes": revision.organizer_notes,
            "reason_code": revision.reason_code,
            "change_summary": revision.change_summary,
            "supersedes_revision_number": revision.supersedes_revision_number,
        }

    def _current_revision(self, event: ClubEvent) -> EventRevision:
        revision = self.config.revisions.get(
            f"{event.event_reference}#{event.current_revision_number}"
        )
        if revision is None:
            raise _InputError(
                "internal_error",
                f"Event {event.event_reference} has no revision {event.current_revision_number}",
                "event_reference",
            )
        return revision

    def _event_public(self, event: ClubEvent) -> dict:
        revision = self._current_revision(event)
        start_dt = _parse_instant(revision.start_at_utc)
        return {
            "event_reference": event.event_reference,
            "event_kind": event.event_kind,
            "season_block_code": event.season_block_code,
            "lifecycle_status": event.lifecycle_status,
            "current_revision_number": event.current_revision_number,
            "has_started": start_dt <= self._now(),
            "created_at_utc": event.created_at_utc,
            "updated_at_utc": event.updated_at_utc,
            "current_revision": self._revision_public(revision),
        }

    def _event_row(self, event: ClubEvent) -> dict:
        revision = self._current_revision(event)
        row = {
            "event_reference": event.event_reference,
            "event_kind": event.event_kind,
            "season_block_code": event.season_block_code,
            "lifecycle_status": event.lifecycle_status,
            "current_revision_number": event.current_revision_number,
            "is_past": _parse_instant(revision.start_at_utc) <= self._now(),
            "created_at_utc": event.created_at_utc,
            "updated_at_utc": event.updated_at_utc,
        }
        row.update(self._revision_public(revision))
        return row

    def _draft_public(self, draft: EventDraft) -> dict:
        start_dt = _local_instant(draft.local_date, draft.start_local_time)
        return {
            "draft_id": draft.draft_id,
            "event_kind": draft.event_kind,
            "season_block_code": draft.season_block_code,
            "title": draft.title,
            "local_date": draft.local_date,
            "start_local_time": draft.start_local_time,
            "end_local_time": draft.end_local_time,
            "start_at_utc": _iso_z(start_dt),
            "venue_code": draft.venue_code,
            "location_detail": draft.location_detail,
            "session_focus": draft.session_focus,
            "distance_km": draft.distance_km,
            "registration_deadline_local": draft.registration_deadline_local,
            "public_notes": draft.public_notes,
            "organizer_notes": draft.organizer_notes,
            "created_at_utc": draft.created_at_utc,
            "updated_at_utc": draft.updated_at_utc,
            "event_reference": None,
        }

    def _page(self, items: List[dict], page_size, page_token) -> dict:
        if page_size is None:
            size = 20
        else:
            if isinstance(page_size, bool) or not isinstance(page_size, int):
                raise _InputError("invalid_parameter", "page_size must be an integer", "page_size")
            if page_size < 1 or page_size > 100:
                raise _InputError("invalid_parameter", "page_size must be between 1 and 100", "page_size")
            size = page_size
        if page_token is None:
            offset = 0
        else:
            if not isinstance(page_token, str) or not page_token.isdigit():
                raise _InputError(
                    "invalid_parameter",
                    "page_token is not a token returned by a previous page",
                    "page_token",
                )
            offset = int(page_token)
        total = len(items)
        page = items[offset:offset + size]
        next_token = str(offset + size) if offset + size < total else None
        return {"rows": page, "next_page_token": next_token, "total_count": total}

    def _find_event(self, event_reference: str) -> ClubEvent:
        _require_string(event_reference, "event_reference")
        event = self.config.events.get(event_reference)
        if event is None:
            raise _InputError(
                "not_found",
                f"No event with reference {event_reference}",
                "event_reference",
            )
        return event

    def _check_overlap(
        self,
        venue_code: str,
        start_dt: datetime,
        end_dt: datetime,
        exclude_event_reference: Optional[str] = None,
    ) -> List[dict]:
        conflicts: List[dict] = []
        for event in self.config.events.values():
            if event.lifecycle_status != "published":
                continue
            if exclude_event_reference is not None and event.event_reference == exclude_event_reference:
                continue
            revision = self._current_revision(event)
            if revision.venue_code != venue_code:
                continue
            other_start = _parse_instant(revision.start_at_utc)
            other_end = _local_instant(revision.local_date, revision.end_local_time)
            if other_start < end_dt and other_end > start_dt:
                conflicts.append(
                    {
                        "event_reference": event.event_reference,
                        "title": revision.title,
                        "local_date": revision.local_date,
                        "start_local_time": revision.start_local_time,
                        "end_local_time": revision.end_local_time,
                        "current_revision_number": event.current_revision_number,
                    }
                )
        conflicts.sort(key=lambda row: (row["local_date"], row["start_local_time"], row["event_reference"]))
        return conflicts


    @tool
    def get_reference_data(self) -> dict:
        """Return every closed catalogue and fixed scheduling rule used by this schedule.

        Returns:
            dict: event_kinds, venues, season_blocks, reason_codes, cancellation_reason_codes,
            activity_kinds, time_zone, utc_offset, event_reference_format, distance_unit and rules;
            use the codes as argument values for the write tools. Read-only.
        """
        return self._guard(self._body_get_reference_data)

    def _body_get_reference_data(self) -> dict:
        """Return every closed catalogue and fixed scheduling rule used by this schedule.

        Returns:
            dict: event_kinds, venues, season_blocks, reason_codes, cancellation_reason_codes,
            activity_kinds, time_zone, utc_offset, event_reference_format, distance_unit and rules;
            use the codes as argument values for the write tools. Read-only.
        """
        return {
            "event_kinds": list(EVENT_KINDS),
            "venues": [
                self.config.venues[code].model_dump()
                for code in sorted(self.config.venues)
            ],
            "season_blocks": [
                self.config.season_blocks[code].model_dump()
                for code in sorted(self.config.season_blocks)
            ],
            "reason_codes": list(REVISION_REASON_CODES),
            "cancellation_reason_codes": list(CANCELLATION_REASON_CODES),
            "activity_kinds": list(ACTIVITY_KINDS),
            "time_zone": "America/New_York",
            "utc_offset": "-04:00",
            "event_reference_format": "EVT-YYYY-NNNN",
            "distance_unit": "km",
            "rules": {
                "event_reference": "minted once at first publication, immutable, never reused",
                "time": "America/New_York, UTC-04:00 for every date in this season; US daylight time ends 1 November 2026",
                "distance": "distance_km is in kilometres; no conversion and no miles field",
                "registration": "deadline strictly before the start instant; required for race, optional for time_trial, null for club_session; registration_state is derived from the deadline against current local time",
                "revisions": "the highest revision_number is the effective schedule; every mutation must present expected_revision",
                "venue_overlap": "a published, non-retired event at the same venue may not overlap in time",
            },
        }

    @tool
    def list_events(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        event_kind: Optional[Literal["club_session", "time_trial", "race"]] = None,
        lifecycle_status: Optional[Literal["published", "cancelled", "retired"]] = None,
        season_block_code: Optional[Literal["SUM2026", "AUT2026"]] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
    ) -> dict:
        """Browse published events by local date window, kind, lifecycle status and season block.

        Drafts never appear. Omitting lifecycle_status returns published events only.

        Args:
            from_date: earliest local date to include, YYYY-MM-DD; omit for no lower bound.
            to_date: latest local date to include, YYYY-MM-DD; omit for no upper bound.
            event_kind: club_session, time_trial or race; omit for all kinds.
            lifecycle_status: published, cancelled or retired; omit for published only.
            season_block_code: SUM2026 or AUT2026; omit for both.
            page_size: rows per page, 1-100; defaults to 20.
            page_token: opaque next_page_token from a previous list_events call.

        Returns:
            dict: events (current revision snapshot per row with is_past and registration_state),
            next_page_token and total_count; rows are ordered by start instant. Read-only.
        """
        return self._guard(
            self._body_list_events,
            from_date,
            to_date,
            event_kind,
            lifecycle_status,
            season_block_code,
            page_size,
            page_token,
        )

    def _body_list_events(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        event_kind: Optional[Literal["club_session", "time_trial", "race"]] = None,
        lifecycle_status: Optional[Literal["published", "cancelled", "retired"]] = None,
        season_block_code: Optional[Literal["SUM2026", "AUT2026"]] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
    ) -> dict:
        """Browse published events by local date window, kind, lifecycle status and season block.

        Drafts never appear. Omitting lifecycle_status returns published events only.

        Args:
            from_date: earliest local date to include, YYYY-MM-DD; omit for no lower bound.
            to_date: latest local date to include, YYYY-MM-DD; omit for no upper bound.
            event_kind: club_session, time_trial or race; omit for all kinds.
            lifecycle_status: published, cancelled or retired; omit for published only.
            season_block_code: SUM2026 or AUT2026; omit for both.
            page_size: rows per page, 1-100; defaults to 20.
            page_token: opaque next_page_token from a previous list_events call.

        Returns:
            dict: events (current revision snapshot per row with is_past and registration_state),
            next_page_token and total_count; rows are ordered by start instant. Read-only.
        """
        lower = _strict_date(from_date, "from_date") if from_date is not None else None
        upper = _strict_date(to_date, "to_date") if to_date is not None else None
        if lower is not None and upper is not None and lower > upper:
            raise _InputError(
                "invalid_parameter", "from_date must not be later than to_date", "from_date"
            )
        if event_kind is not None and event_kind not in EVENT_KINDS:
            raise _InputError(
                "invalid_parameter",
                f"event_kind must be one of {', '.join(EVENT_KINDS)}",
                "event_kind",
            )
        if lifecycle_status is not None and lifecycle_status not in (
            "published",
            "cancelled",
            "retired",
        ):
            raise _InputError(
                "invalid_parameter",
                "lifecycle_status must be one of published, cancelled, retired",
                "lifecycle_status",
            )
        if season_block_code is not None:
            self._block(season_block_code)
        wanted = (lifecycle_status,) if lifecycle_status is not None else ("published",)
        rows: List[dict] = []
        for event in self.config.events.values():
            if event.lifecycle_status not in wanted:
                continue
            revision = self._current_revision(event)
            day = _auth_date(revision.local_date)
            if lower is not None and day < lower:
                continue
            if upper is not None and day > upper:
                continue
            if event_kind is not None and event.event_kind != event_kind:
                continue
            if season_block_code is not None and event.season_block_code != season_block_code:
                continue
            rows.append(self._event_row(event))
        rows.sort(key=lambda row: (row["start_at_utc"], row["event_reference"]))
        page = self._page(rows, page_size, page_token)
        return {
            "events": page["rows"],
            "next_page_token": page["next_page_token"],
            "total_count": page["total_count"],
        }

    @tool
    def get_event(self, event_reference: str) -> dict:
        """Resolve one event reference to its identity, lifecycle status and full current schedule.

        Args:
            event_reference: reference issued at first publication, format EVT-YYYY-NNNN.

        Returns:
            dict: event_reference, event_kind, season_block_code, lifecycle_status,
            current_revision_number, has_started, timestamps and current_revision (all schedule
            detail including the cancelling or retiring reason). Cancelled and retired references
            still resolve. Read-only.
        """
        return self._guard(self._body_get_event, event_reference)

    def _body_get_event(self, event_reference: str) -> dict:
        """Resolve one event reference to its identity, lifecycle status and full current schedule.

        Args:
            event_reference: reference issued at first publication, format EVT-YYYY-NNNN.

        Returns:
            dict: event_reference, event_kind, season_block_code, lifecycle_status,
            current_revision_number, has_started, timestamps and current_revision (all schedule
            detail including the cancelling or retiring reason). Cancelled and retired references
            still resolve. Read-only.
        """
        event = self._find_event(event_reference)
        return self._event_public(event)

    @tool
    def list_event_revisions(self, event_reference: str, limit: Optional[int] = None) -> dict:
        """List every published revision of one event, newest first, as full snapshots.

        Args:
            event_reference: reference issued at first publication, format EVT-YYYY-NNNN.
            limit: maximum revisions to return, 1-100, newest first; omit for all.

        Returns:
            dict: event_reference, current_revision_number and revisions ordered by descending
            revision_number with revision_status, reason_code and change_summary. Read-only.
        """
        return self._guard(self._body_list_event_revisions, event_reference, limit)

    def _body_list_event_revisions(self, event_reference: str, limit: Optional[int] = None) -> dict:
        """List every published revision of one event, newest first, as full snapshots.

        Args:
            event_reference: reference issued at first publication, format EVT-YYYY-NNNN.
            limit: maximum revisions to return, 1-100, newest first; omit for all.

        Returns:
            dict: event_reference, current_revision_number and revisions ordered by descending
            revision_number with revision_status, reason_code and change_summary. Read-only.
        """
        event = self._find_event(event_reference)
        if limit is not None:
            if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
                raise _InputError(
                    "invalid_parameter", "limit must be an integer between 1 and 100", "limit"
                )
        revisions = sorted(
            (
                rev
                for rev in self.config.revisions.values()
                if rev.event_reference == event.event_reference
            ),
            key=lambda rev: -rev.revision_number,
        )
        if limit is not None:
            revisions = revisions[:limit]
        return {
            "event_reference": event.event_reference,
            "current_revision_number": event.current_revision_number,
            "revisions": [self._revision_public(rev) for rev in revisions],
        }


    @tool
    def get_public_schedule(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        event_kind: Optional[Literal["club_session", "time_trial", "race"]] = None,
        include_cancelled: Optional[bool] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
    ) -> dict:
        """Serve the public-safe club schedule for a local date window, without drafts or internal notes.

        Args:
            from_date: earliest local date to include, YYYY-MM-DD; omit for no lower bound.
            to_date: latest local date to include, YYYY-MM-DD; omit for no upper bound.
            event_kind: club_session, time_trial or race; omit for all kinds.
            include_cancelled: include cancelled events flagged cancelled; defaults to false.
            page_size: rows per page, 1-100; defaults to 20.
            page_token: opaque next_page_token from a previous get_public_schedule call.

        Returns:
            dict: time_zone, entries (reference, kind, status, date, local times, venue, distance,
            deadline, derived registration_state, public_notes), next_page_token and total_count.
            Retired events never appear. Read-only.
        """
        return self._guard(
            self._body_get_public_schedule,
            from_date,
            to_date,
            event_kind,
            include_cancelled,
            page_size,
            page_token,
        )

    def _body_get_public_schedule(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        event_kind: Optional[Literal["club_session", "time_trial", "race"]] = None,
        include_cancelled: Optional[bool] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
    ) -> dict:
        lower = _strict_date(from_date, "from_date") if from_date is not None else None
        upper = _strict_date(to_date, "to_date") if to_date is not None else None
        if lower is not None and upper is not None and lower > upper:
            raise _InputError(
                "invalid_parameter", "from_date must not be later than to_date", "from_date"
            )
        if event_kind is not None and event_kind not in EVENT_KINDS:
            raise _InputError(
                "invalid_parameter",
                f"event_kind must be one of {', '.join(EVENT_KINDS)}",
                "event_kind",
            )
        if include_cancelled is not None and not isinstance(include_cancelled, bool):
            raise _InputError(
                "invalid_parameter", "include_cancelled must be a boolean", "include_cancelled"
            )
        statuses = ["published"] + (["cancelled"] if include_cancelled else [])
        rows: List[dict] = []
        for event in self.config.events.values():
            if event.lifecycle_status not in statuses:
                continue
            revision = self._current_revision(event)
            day = _auth_date(revision.local_date)
            if lower is not None and day < lower:
                continue
            if upper is not None and day > upper:
                continue
            if event_kind is not None and event.event_kind != event_kind:
                continue
            rows.append(
                {
                    "event_reference": event.event_reference,
                    "event_kind": event.event_kind,
                    "lifecycle_status": event.lifecycle_status,
                    "current_revision_number": event.current_revision_number,
                    "title": revision.title,
                    "local_date": revision.local_date,
                    "start_local_time": revision.start_local_time,
                    "end_local_time": revision.end_local_time,
                    "venue_code": revision.venue_code,
                    "location_text": revision.location_text,
                    "distance_km": revision.distance_km,
                    "registration_deadline_local": revision.registration_deadline_local,
                    "registration_state": self._registration_state(
                        revision.registration_deadline_local
                    ),
                    "public_notes": revision.public_notes,
                }
            )
        rows.sort(key=lambda row: (row["local_date"], row["start_local_time"], row["event_reference"]))
        page = self._page(rows, page_size, page_token)
        return {
            "time_zone": "America/New_York",
            "entries": page["rows"],
            "next_page_token": page["next_page_token"],
            "total_count": page["total_count"],
        }

    @tool
    def check_venue_availability(
        self,
        venue_code: str,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        exclude_event_reference: Optional[str] = None,
    ) -> dict:
        """Preview whether a venue and local time slot clashes with any live published event.

        Args:
            venue_code: venue to check, e.g. TRACK-ELM; codes come from get_reference_data.
            local_date: proposed local date YYYY-MM-DD.
            start_local_time: proposed local start time HH:MM, 24-hour.
            end_local_time: proposed local end time HH:MM, later than start_local_time.
            exclude_event_reference: event reference to ignore, normally the event being revised.

        Returns:
            dict: venue_code, proposed_start_at_utc, proposed_end_at_utc, has_conflict and conflicts
            (reference, title, date, local times, current_revision_number). Cancelled, retired and
            draft events never count. Read-only.
        """
        return self._guard(
            self._body_check_venue_availability,
            venue_code,
            local_date,
            start_local_time,
            end_local_time,
            exclude_event_reference,
        )

    def _body_check_venue_availability(
        self,
        venue_code: str,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        exclude_event_reference: Optional[str] = None,
    ) -> dict:
        self._venue(venue_code)
        day = _strict_date(local_date, "local_date")
        start_clock = _strict_time(start_local_time, "start_local_time")
        end_clock = _strict_time(end_local_time, "end_local_time")
        if end_clock <= start_clock:
            raise _InputError(
                "invalid_parameter",
                "end_local_time must be later than start_local_time",
                "end_local_time",
            )
        start_dt = datetime(
            day.year, day.month, day.day, start_clock.hour, start_clock.minute, tzinfo=EDT
        )
        end_dt = datetime(
            day.year, day.month, day.day, end_clock.hour, end_clock.minute, tzinfo=EDT
        )
        if exclude_event_reference is not None:
            _require_string(exclude_event_reference, "exclude_event_reference")
        conflicts = self._check_overlap(
            venue_code, start_dt, end_dt, exclude_event_reference
        )
        return {
            "venue_code": venue_code,
            "proposed_start_at_utc": _iso_z(start_dt),
            "proposed_end_at_utc": _iso_z(end_dt),
            "has_conflict": bool(conflicts),
            "conflicts": conflicts,
        }

    @tool
    def list_event_drafts(
        self,
        event_kind: Optional[Literal["club_session", "time_trial", "race"]] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
    ) -> dict:
        """List the unsent drafts still staged, newest first, so one can be updated, published or discarded.

        Args:
            event_kind: club_session, time_trial or race; omit for all kinds.
            page_size: rows per page, 1-100; defaults to 20.
            page_token: opaque next_page_token from a previous list_event_drafts call.

        Returns:
            dict: drafts (full draft fields with event_reference always null), next_page_token and
            total_count. Published events never appear here. Read-only.
        """
        return self._guard(self._body_list_event_drafts, event_kind, page_size, page_token)

    def _body_list_event_drafts(
        self,
        event_kind: Optional[Literal["club_session", "time_trial", "race"]] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
    ) -> dict:
        if event_kind is not None and event_kind not in EVENT_KINDS:
            raise _InputError(
                "invalid_parameter",
                f"event_kind must be one of {', '.join(EVENT_KINDS)}",
                "event_kind",
            )
        drafts = [
            draft
            for draft in self.config.drafts.values()
            if event_kind is None or draft.event_kind == event_kind
        ]
        drafts.sort(key=lambda draft: (draft.created_at_utc, draft.draft_id), reverse=True)
        page = self._page([self._draft_public(draft) for draft in drafts], page_size, page_token)
        return {
            "drafts": page["rows"],
            "next_page_token": page["next_page_token"],
            "total_count": page["total_count"],
        }

    @tool
    def list_activity(
        self,
        event_reference: Optional[str] = None,
        activity_kind: Optional[str] = None,
        from_utc: Optional[str] = None,
        to_utc: Optional[str] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
    ) -> dict:
        """List the append-only organizer action trail, newest first, filtered by subject, kind and time.

        Args:
            event_reference: restrict to one event; omit for all subjects including draft-only rows.
            activity_kind: draft_created, draft_updated, draft_discarded, published, revised,
                cancelled, reinstated, registration_closed or retired; omit for all.
            from_utc: earliest occurred_at_utc to include, ISO 8601 with Z offset.
            to_utc: latest occurred_at_utc to include, ISO 8601 with Z offset.
            page_size: rows per page, 1-100; defaults to 20.
            page_token: opaque next_page_token from a previous list_activity call.

        Returns:
            dict: activities (activity_id, activity_kind, event_reference, draft_id,
            revision_number, occurred_at_utc, reason_code, note), next_page_token, total_count. Read-only.
        """
        return self._guard(
            self._body_list_activity,
            event_reference,
            activity_kind,
            from_utc,
            to_utc,
            page_size,
            page_token,
        )

    def _body_list_activity(
        self,
        event_reference: Optional[str] = None,
        activity_kind: Optional[str] = None,
        from_utc: Optional[str] = None,
        to_utc: Optional[str] = None,
        page_size: Optional[int] = None,
        page_token: Optional[str] = None,
    ) -> dict:
        if event_reference is not None:
            _require_string(event_reference, "event_reference")
        if activity_kind is not None:
            if not isinstance(activity_kind, str) or activity_kind not in ACTIVITY_KINDS:
                raise _InputError(
                    "invalid_parameter",
                    f"activity_kind must be one of {', '.join(ACTIVITY_KINDS)}",
                    "activity_kind",
                )
        lower = _parse_instant(from_utc) if from_utc is not None else None
        upper = _parse_instant(to_utc) if to_utc is not None else None
        rows: List[dict] = []
        for activity in self.config.activities.values():
            if event_reference is not None and activity.event_reference != event_reference:
                continue
            if activity_kind is not None and activity.activity_kind != activity_kind:
                continue
            occurred = _parse_instant(activity.occurred_at_utc)
            if lower is not None and occurred < lower:
                continue
            if upper is not None and occurred > upper:
                continue
            rows.append(activity.model_dump())
        rows.sort(key=lambda row: -row["activity_id"])
        page = self._page(rows, page_size, page_token)
        return {
            "activities": page["rows"],
            "next_page_token": page["next_page_token"],
            "total_count": page["total_count"],
        }

    @tool
    def create_event_draft(
        self,
        event_kind: Literal["club_session", "time_trial", "race"],
        season_block_code: Literal["SUM2026", "AUT2026"],
        title: str,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        venue_code: str,
        location_detail: Optional[str] = None,
        session_focus: Optional[str] = None,
        distance_km: Optional[float] = None,
        registration_deadline_local: Optional[str] = None,
        public_notes: Optional[str] = None,
        organizer_notes: Optional[str] = None,
    ) -> dict:
        """Stage an unsent event draft with no event reference so it can be reviewed before publication.

        Nothing appears in list_events, get_event or get_public_schedule until publish_event_draft.
        The start must be after current_time, the entry deadline strictly before the start and null
        for club_session, and distance_km required for time_trial and race.

        Args:
            event_kind: club_session, time_trial or race.
            season_block_code: SUM2026 (2026-07-20 to 2026-08-30) or AUT2026 (2026-08-31 to 2026-10-04).
            title: public title, e.g. 'Track session — 6×800 m'.
            local_date: local date YYYY-MM-DD inside the season block.
            start_local_time: local start time HH:MM, 24-hour.
            end_local_time: local end time HH:MM, later than start_local_time.
            venue_code: TRACK-ELM, COMMON-ELM, MILLPOND or FAIR-HARVEST.
            location_detail: optional meeting point inside the venue; the venue default applies when omitted.
            session_focus: optional organizer plan or route.
            distance_km: kilometres; required for time_trial and race, optional for club_session.
            registration_deadline_local: entry deadline YYYY-MM-DDTHH:MM, strictly before the start;
                required for race, optional for time_trial, must be omitted for club_session.
            public_notes: optional notes safe for the public schedule.
            organizer_notes: optional internal notes excluded from every public projection.

        Returns:
            dict: the stored draft with draft_id, start_at_utc, timestamps and event_reference null;
            pass draft_id to update_event_draft, publish_event_draft or discard_event_draft.
        """
        return self._guard(
            self._body_create_event_draft,
            event_kind,
            season_block_code,
            title,
            local_date,
            start_local_time,
            end_local_time,
            venue_code,
            location_detail,
            session_focus,
            distance_km,
            registration_deadline_local,
            public_notes,
            organizer_notes,
        )

    def _body_create_event_draft(
        self,
        event_kind: str,
        season_block_code: str,
        title: str,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        venue_code: str,
        location_detail: Optional[str],
        session_focus: Optional[str],
        distance_km: Optional[float],
        registration_deadline_local: Optional[str],
        public_notes: Optional[str],
        organizer_notes: Optional[str],
    ) -> dict:
        _require_string(title, "title")
        detail = _optional_string(location_detail, "location_detail")
        focus = _optional_string(session_focus, "session_focus")
        notes = _optional_string(public_notes, "public_notes")
        internal = _optional_string(organizer_notes, "organizer_notes")
        deadline = _optional_string(registration_deadline_local, "registration_deadline_local")
        checked = self._validate_detail(
            event_kind,
            season_block_code,
            local_date,
            start_local_time,
            end_local_time,
            venue_code,
            distance_km,
            deadline,
            require_future=True,
        )
        draft_id, number = self._peek_draft_id()
        now_iso = _iso_z(self._now())
        draft = EventDraft(
            draft_id=draft_id,
            event_kind=event_kind,
            season_block_code=season_block_code,
            title=title,
            local_date=local_date,
            start_local_time=start_local_time,
            end_local_time=end_local_time,
            venue_code=venue_code,
            location_detail=detail,
            session_focus=focus,
            distance_km=checked["distance_km"],
            registration_deadline_local=checked["registration_deadline_local"],
            public_notes=notes,
            organizer_notes=internal,
            created_at_utc=now_iso,
            updated_at_utc=now_iso,
        )

        def mutate(data: dict) -> None:
            data["draft_seq"] = number
            data["drafts"][draft_id] = draft.model_dump()
            self._append_activity(
                data, "draft_created", draft_id=draft_id, note=title
            )

        self._commit(mutate)
        return self._draft_public(draft)

    @tool
    def update_event_draft(
        self,
        draft_id: str,
        event_kind: Optional[str] = None,
        season_block_code: Optional[str] = None,
        title: Optional[str] = None,
        local_date: Optional[str] = None,
        start_local_time: Optional[str] = None,
        end_local_time: Optional[str] = None,
        venue_code: Optional[str] = None,
        location_detail: Optional[str] = UNSET,
        session_focus: Optional[str] = UNSET,
        distance_km: Optional[float] = UNSET,
        registration_deadline_local: Optional[str] = UNSET,
        public_notes: Optional[str] = UNSET,
        organizer_notes: Optional[str] = UNSET,
    ) -> dict:
        """Correct a staged draft in place, keeping the same draft_id and consuming no event reference.

        Only supplied fields change; omitted fields keep their stored values, and the full resulting
        record is re-validated. Pass null to a nullable field (location_detail, session_focus,
        distance_km, registration_deadline_local, public_notes, organizer_notes) to clear it.

        Args:
            draft_id: draft identifier from create_event_draft or list_event_drafts.
            event_kind: club_session, time_trial or race.
            season_block_code: SUM2026 or AUT2026.
            title: public title.
            local_date: local date YYYY-MM-DD inside the season block.
            start_local_time: local start time HH:MM; the start instant must stay in the future.
            end_local_time: local end time HH:MM, later than start_local_time.
            venue_code: venue code from get_reference_data.
            location_detail: meeting point inside the venue, or null.
            session_focus: organizer plan or route, or null.
            distance_km: kilometres, or null where the kind allows it.
            registration_deadline_local: entry deadline YYYY-MM-DDTHH:MM, or null.
            public_notes: notes safe for the public schedule, or null.
            organizer_notes: internal notes, or null.

        Returns:
            dict: the updated draft with its draft_id, new updated_at_utc, start_at_utc and
            event_reference null; read it again with list_event_drafts.
        """
        return self._guard(
            self._body_update_event_draft,
            draft_id,
            event_kind,
            season_block_code,
            title,
            local_date,
            start_local_time,
            end_local_time,
            venue_code,
            location_detail,
            session_focus,
            distance_km,
            registration_deadline_local,
            public_notes,
            organizer_notes,
        )

    def _body_update_event_draft(
        self,
        draft_id: str,
        event_kind: Optional[str],
        season_block_code: Optional[str],
        title: Optional[str],
        local_date: Optional[str],
        start_local_time: Optional[str],
        end_local_time: Optional[str],
        venue_code: Optional[str],
        location_detail,
        session_focus,
        distance_km,
        registration_deadline_local,
        public_notes,
        organizer_notes,
    ) -> dict:
        _require_string(draft_id, "draft_id")
        current = self.config.drafts.get(draft_id)
        if current is None:
            raise _InputError("not_found", f"No draft with id {draft_id}", "draft_id")
        fields = {
            "event_kind": current.event_kind,
            "season_block_code": current.season_block_code,
            "title": current.title,
            "local_date": current.local_date,
            "start_local_time": current.start_local_time,
            "end_local_time": current.end_local_time,
            "venue_code": current.venue_code,
            "location_detail": current.location_detail,
            "session_focus": current.session_focus,
            "distance_km": current.distance_km,
            "registration_deadline_local": current.registration_deadline_local,
            "public_notes": current.public_notes,
            "organizer_notes": current.organizer_notes,
        }
        supplied = {
            "event_kind": event_kind,
            "season_block_code": season_block_code,
            "title": title,
            "local_date": local_date,
            "start_local_time": start_local_time,
            "end_local_time": end_local_time,
            "venue_code": venue_code,
            "location_detail": location_detail,
            "session_focus": session_focus,
            "distance_km": distance_km,
            "registration_deadline_local": registration_deadline_local,
            "public_notes": public_notes,
            "organizer_notes": organizer_notes,
        }
        nullable = {
            "location_detail",
            "session_focus",
            "distance_km",
            "registration_deadline_local",
            "public_notes",
            "organizer_notes",
        }
        for key, value in supplied.items():
            if _is_unset(value):
                continue
            if key in nullable:
                fields[key] = _optional_string(value, key)
            else:
                if value is None:
                    continue
                fields[key] = _require_string(value, key)
        checked = self._validate_detail(
            fields["event_kind"],
            fields["season_block_code"],
            fields["local_date"],
            fields["start_local_time"],
            fields["end_local_time"],
            fields["venue_code"],
            fields["distance_km"],
            fields["registration_deadline_local"],
            require_future=True,
        )
        updated = EventDraft(
            draft_id=draft_id,
            event_kind=fields["event_kind"],
            season_block_code=fields["season_block_code"],
            title=fields["title"],
            local_date=fields["local_date"],
            start_local_time=fields["start_local_time"],
            end_local_time=fields["end_local_time"],
            venue_code=fields["venue_code"],
            location_detail=fields["location_detail"],
            session_focus=fields["session_focus"],
            distance_km=checked["distance_km"],
            registration_deadline_local=checked["registration_deadline_local"],
            public_notes=fields["public_notes"],
            organizer_notes=fields["organizer_notes"],
            created_at_utc=current.created_at_utc,
            updated_at_utc=_iso_z(self._now()),
        )

        def mutate(data: dict) -> None:
            data["drafts"][draft_id] = updated.model_dump()
            self._append_activity(
                data, "draft_updated", draft_id=draft_id, note=updated.title
            )

        self._commit(mutate)
        return self._draft_public(updated)

    @tool
    def discard_event_draft(self, draft_id: str) -> dict:
        """Remove a staged draft that should never be prepared, consuming no event reference.

        Args:
            draft_id: draft identifier from create_event_draft or list_event_drafts.

        Returns:
            dict: draft_id, discarded true and event_reference null; afterwards the draft appears in
            no read and no reference was allocated or reused.
        """
        return self._guard(self._body_discard_event_draft, draft_id)

    def _body_discard_event_draft(self, draft_id: str) -> dict:
        _require_string(draft_id, "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            raise _InputError("not_found", f"No draft with id {draft_id}", "draft_id")

        def mutate(data: dict) -> None:
            data["drafts"].pop(draft_id, None)
            self._append_activity(
                data, "draft_discarded", draft_id=draft_id, note=draft.title
            )

        self._commit(mutate)
        return {"draft_id": draft_id, "discarded": True, "event_reference": None}


    def _require_expected(self, event: ClubEvent, expected_revision) -> None:
        if isinstance(expected_revision, bool) or not isinstance(expected_revision, int):
            raise _InputError(
                "invalid_parameter", "expected_revision must be an integer", "expected_revision"
            )
        if expected_revision != event.current_revision_number:
            raise _InputError(
                "revision_conflict",
                f"expected_revision {expected_revision} is stale; current revision is "
                f"{event.current_revision_number} — read the event again",
                "expected_revision",
            )

    @tool
    def publish_event_draft(self, draft_id: str) -> dict:
        """Publish a staged draft, minting the immutable event reference and writing revision 1.

        The full draft is re-validated and the slot is refused if it overlaps another published
        event at the same venue. On refusal the draft and reference pool are unchanged.

        Args:
            draft_id: draft identifier from create_event_draft or list_event_drafts.

        Returns:
            dict: the new event_reference (format EVT-YYYY-NNNN), kind, season block, lifecycle
            status published, current_revision_number 1 and current_revision with the full schedule;
            the reference is what the coach cites downstream.
        """
        return self._guard(self._body_publish_event_draft, draft_id)

    def _body_publish_event_draft(self, draft_id: str) -> dict:
        _require_string(draft_id, "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            raise _InputError("not_found", f"No draft with id {draft_id}", "draft_id")
        fields = {
            "title": draft.title,
            "local_date": draft.local_date,
            "start_local_time": draft.start_local_time,
            "end_local_time": draft.end_local_time,
            "venue_code": draft.venue_code,
            "location_detail": draft.location_detail,
            "session_focus": draft.session_focus,
            "distance_km": draft.distance_km,
            "registration_deadline_local": draft.registration_deadline_local,
            "public_notes": draft.public_notes,
            "organizer_notes": draft.organizer_notes,
        }
        checked = self._checked_fields(
            draft.event_kind, draft.season_block_code, fields, require_future=True
        )
        conflicts = self._check_overlap(
            checked["venue_code"],
            _parse_instant(checked["start_at_utc"]),
            _local_instant(checked["local_date"], checked["end_local_time"]),
        )
        if conflicts:
            first = conflicts[0]
            raise _InputError(
                "venue_conflict",
                f"{checked['venue_code']} on {checked['local_date']} "
                f"{checked['start_local_time']}-{checked['end_local_time']} overlaps published event "
                f"{first['event_reference']}",
                "draft_id",
            )
        reference, number = self._peek_event_reference()
        now_iso = _iso_z(self._now())
        event = ClubEvent(
            event_reference=reference,
            event_kind=draft.event_kind,
            season_block_code=draft.season_block_code,
            lifecycle_status="published",
            current_revision_number=1,
            created_at_utc=now_iso,
            updated_at_utc=now_iso,
        )
        revision = self._build_revision(
            reference, 1, checked, "confirmed", None, "Initial publication", None
        )

        def mutate(data: dict) -> None:
            data["event_seq"] = number
            data["events"][reference] = event.model_dump()
            data["revisions"][revision.revision_id] = revision.model_dump()
            data["drafts"].pop(draft_id, None)
            self._append_activity(
                data, "published", event_reference=reference, revision_number=1, note=draft.title
            )

        self._commit(mutate)
        return self._event_public(self.config.events[reference])

    @tool
    def revise_event(
        self,
        event_reference: str,
        expected_revision: int,
        reason_code: Literal[
            "RESCHEDULE_DATE",
            "RESCHEDULE_TIME",
            "VENUE_CHANGE",
            "ROUTE_CHANGE",
            "SESSION_PLAN_UPDATE",
            "ENTRY_DEADLINE_CHANGE",
            "DETAIL_CORRECTION",
        ],
        change_summary: str,
        title: Optional[str] = None,
        local_date: Optional[str] = None,
        start_local_time: Optional[str] = None,
        end_local_time: Optional[str] = None,
        venue_code: Optional[str] = None,
        location_detail: Optional[str] = UNSET,
        session_focus: Optional[str] = UNSET,
        distance_km: Optional[float] = UNSET,
        registration_deadline_local: Optional[str] = UNSET,
        public_notes: Optional[str] = UNSET,
        organizer_notes: Optional[str] = UNSET,
    ) -> dict:
        """Amend a published event by writing the next numbered revision, keeping every earlier one.

        Only supplied fields change. expected_revision must equal the current revision or the call
        is refused with revision_conflict and nothing is written. Refused for cancelled or retired
        events and once the event's start instant has passed, and refused when the resulting slot
        overlaps another published event at the same venue.

        Args:
            event_reference: reference issued at first publication, format EVT-YYYY-NNNN.
            expected_revision: the current_revision_number the organizer believes is effective.
            reason_code: RESCHEDULE_DATE, RESCHEDULE_TIME, VENUE_CHANGE, ROUTE_CHANGE,
                SESSION_PLAN_UPDATE, ENTRY_DEADLINE_CHANGE or DETAIL_CORRECTION.
            change_summary: short description of what changed, stored on the new revision.
            title: new public title.
            local_date: new local date YYYY-MM-DD inside the event's season block.
            start_local_time: new local start time HH:MM.
            end_local_time: new local end time HH:MM, later than the start.
            venue_code: new venue code from get_reference_data.
            location_detail: new meeting point, or null.
            session_focus: new organizer plan or route, or null.
            distance_km: new distance in kilometres; explicit null clears it for club_session only.
            registration_deadline_local: new entry deadline YYYY-MM-DDTHH:MM, or null; it must stay
                strictly before the start and cannot be null for a race.
            public_notes: new notes safe for the public schedule, or null.
            organizer_notes: new internal notes, or null.

        Returns:
            dict: the event with lifecycle_status, bumped current_revision_number, has_started and
            the new current_revision snapshot; list_event_revisions still shows the earlier ones.
        """
        return self._guard(
            self._body_revise_event,
            event_reference,
            expected_revision,
            reason_code,
            change_summary,
            title,
            local_date,
            start_local_time,
            end_local_time,
            venue_code,
            location_detail,
            session_focus,
            distance_km,
            registration_deadline_local,
            public_notes,
            organizer_notes,
        )

    def _body_revise_event(
        self,
        event_reference: str,
        expected_revision: int,
        reason_code: str,
        change_summary: str,
        title: Optional[str],
        local_date: Optional[str],
        start_local_time: Optional[str],
        end_local_time: Optional[str],
        venue_code: Optional[str],
        location_detail,
        session_focus,
        distance_km,
        registration_deadline_local,
        public_notes,
        organizer_notes,
    ) -> dict:
        event = self._find_event(event_reference)
        self._require_expected(event, expected_revision)
        if event.lifecycle_status == "cancelled":
            raise _InputError(
                "invalid_state",
                f"Event {event.event_reference} is cancelled; reinstate it before revising",
                "event_reference",
            )
        if event.lifecycle_status == "retired":
            raise _InputError(
                "invalid_state",
                f"Event {event.event_reference} is retired and can no longer be revised",
                "event_reference",
            )
        current = self._current_revision(event)
        if _parse_instant(current.start_at_utc) <= self._now():
            raise _InputError(
                "start_passed",
                f"Event {event.event_reference} started at {current.local_date}T"
                f"{current.start_local_time}; only cancellation or retirement remain",
                "event_reference",
            )
        if not isinstance(reason_code, str) or reason_code not in (
            "RESCHEDULE_DATE",
            "RESCHEDULE_TIME",
            "VENUE_CHANGE",
            "ROUTE_CHANGE",
            "SESSION_PLAN_UPDATE",
            "ENTRY_DEADLINE_CHANGE",
            "DETAIL_CORRECTION",
        ):
            raise _InputError(
                "invalid_parameter",
                "reason_code must be a revision reason such as RESCHEDULE_DATE, VENUE_CHANGE, "
                "SESSION_PLAN_UPDATE or DETAIL_CORRECTION",
                "reason_code",
            )
        summary = _require_string(change_summary, "change_summary")
        fields = self._detail_fields(current)
        fields["event_kind"] = event.event_kind
        fields["season_block_code"] = event.season_block_code
        supplied = {
            "title": title,
            "local_date": local_date,
            "start_local_time": start_local_time,
            "end_local_time": end_local_time,
            "venue_code": venue_code,
            "location_detail": location_detail,
            "session_focus": session_focus,
            "distance_km": distance_km,
            "registration_deadline_local": registration_deadline_local,
            "public_notes": public_notes,
            "organizer_notes": organizer_notes,
        }
        nullable = {
            "location_detail",
            "session_focus",
            "distance_km",
            "registration_deadline_local",
            "public_notes",
            "organizer_notes",
        }
        for key, value in supplied.items():
            if _is_unset(value):
                continue
            if key in nullable:
                fields[key] = _optional_string(value, key)
            else:
                if value is None:
                    continue
                fields[key] = _require_string(value, key)
        checked = self._checked_fields(
            event.event_kind, event.season_block_code, fields, require_future=True
        )
        conflicts = self._check_overlap(
            checked["venue_code"],
            _parse_instant(checked["start_at_utc"]),
            _local_instant(checked["local_date"], checked["end_local_time"]),
            exclude_event_reference=event.event_reference,
        )
        if conflicts:
            first = conflicts[0]
            raise _InputError(
                "venue_conflict",
                f"{checked['venue_code']} on {checked['local_date']} "
                f"{checked['start_local_time']}-{checked['end_local_time']} overlaps published event "
                f"{first['event_reference']}",
                "event_reference",
            )
        number = event.current_revision_number + 1
        revision = self._build_revision(
            event.event_reference,
            number,
            checked,
            "confirmed",
            reason_code,
            summary,
            event.current_revision_number,
        )
        now_iso = _iso_z(self._now())

        def mutate(data: dict) -> None:
            data["revisions"][revision.revision_id] = revision.model_dump()
            row = data["events"][event.event_reference]
            row["current_revision_number"] = number
            row["updated_at_utc"] = now_iso
            self._append_activity(
                data,
                "revised",
                event_reference=event.event_reference,
                revision_number=number,
                reason_code=reason_code,
                note=summary,
            )

        self._commit(mutate)
        return self._event_public(self.config.events[event.event_reference])

    @tool
    def cancel_event(
        self,
        event_reference: str,
        expected_revision: int,
        reason_code: Literal[
            "CANCELLATION_WEATHER",
            "CANCELLATION_DUPLICATE",
            "CANCELLATION_PUBLISHED_IN_ERROR",
        ],
        change_summary: str,
    ) -> dict:
        """Cancel a published event by writing a cancelled revision; nothing is deleted.

        The same event reference still resolves afterwards, reporting lifecycle_status cancelled
        with the cancelling reason, and every earlier revision stays readable. Allowed even after
        the start instant has passed; an already cancelled or retired event is refused.

        Args:
            event_reference: reference of the published event to cancel.
            expected_revision: the current_revision_number the organizer believes is effective.
            reason_code: CANCELLATION_WEATHER, CANCELLATION_DUPLICATE or CANCELLATION_PUBLISHED_IN_ERROR.
            change_summary: short cancellation note, e.g. 'Lightning at the track'.

        Returns:
            dict: the event with lifecycle_status cancelled, bumped current_revision_number and the
            cancelling current_revision (revision_status cancelled, reason_code, change_summary).
        """
        return self._guard(
            self._body_cancel_event, event_reference, expected_revision, reason_code, change_summary
        )

    def _body_cancel_event(
        self, event_reference: str, expected_revision: int, reason_code: str, change_summary: str
    ) -> dict:
        event = self._find_event(event_reference)
        self._require_expected(event, expected_revision)
        if event.lifecycle_status == "cancelled":
            raise _InputError(
                "invalid_state",
                f"Event {event.event_reference} is already cancelled",
                "event_reference",
            )
        if event.lifecycle_status == "retired":
            raise _InputError(
                "invalid_state",
                f"Event {event.event_reference} is retired and cannot be cancelled again",
                "event_reference",
            )
        if not isinstance(reason_code, str) or reason_code not in CANCELLATION_REASON_CODES:
            raise _InputError(
                "invalid_parameter",
                "reason_code must be one of " + ", ".join(CANCELLATION_REASON_CODES),
                "reason_code",
            )
        summary = _require_string(change_summary, "change_summary")
        current = self._current_revision(event)
        fields = self._detail_fields(current)
        number = event.current_revision_number + 1
        revision = self._build_revision(
            event.event_reference,
            number,
            fields,
            "cancelled",
            reason_code,
            summary,
            event.current_revision_number,
        )
        now_iso = _iso_z(self._now())

        def mutate(data: dict) -> None:
            data["revisions"][revision.revision_id] = revision.model_dump()
            row = data["events"][event.event_reference]
            row["current_revision_number"] = number
            row["lifecycle_status"] = "cancelled"
            row["updated_at_utc"] = now_iso
            self._append_activity(
                data,
                "cancelled",
                event_reference=event.event_reference,
                revision_number=number,
                reason_code=reason_code,
                note=summary,
            )

        self._commit(mutate)
        return self._event_public(self.config.events[event.event_reference])

    @tool
    def reinstate_event(
        self,
        event_reference: str,
        expected_revision: int,
        change_summary: str,
        local_date: Optional[str] = None,
        start_local_time: Optional[str] = None,
        end_local_time: Optional[str] = None,
        venue_code: Optional[str] = None,
    ) -> dict:
        """Bring a cancelled event back with a new confirmed revision, optionally moving it forward.

        The resulting start instant must be strictly after current_time: when the stored start has
        passed, supply local_date, start_local_time and end_local_time together to move it. Venue
        overlaps with another published event are refused.

        Args:
            event_reference: reference of the cancelled event.
            expected_revision: the current_revision_number the organizer believes is effective.
            change_summary: short note explaining the reinstatement, stored on the new revision.
            local_date: new local date YYYY-MM-DD, needed when the stored start has passed.
            start_local_time: new local start time HH:MM, supplied with local_date and end_local_time.
            end_local_time: new local end time HH:MM, later than the start.
            venue_code: optional new venue code if the reinstated event moves.

        Returns:
            dict: the event with lifecycle_status published, bumped current_revision_number and the
            new confirmed current_revision carrying reason_code REINSTATEMENT.
        """
        return self._guard(
            self._body_reinstate_event,
            event_reference,
            expected_revision,
            change_summary,
            local_date,
            start_local_time,
            end_local_time,
            venue_code,
        )

    def _body_reinstate_event(
        self,
        event_reference: str,
        expected_revision: int,
        change_summary: str,
        local_date: Optional[str],
        start_local_time: Optional[str],
        end_local_time: Optional[str],
        venue_code: Optional[str],
    ) -> dict:
        event = self._find_event(event_reference)
        self._require_expected(event, expected_revision)
        if event.lifecycle_status != "cancelled":
            raise _InputError(
                "invalid_state",
                f"Event {event.event_reference} is {event.lifecycle_status}; only a cancelled event "
                "can be reinstated",
                "event_reference",
            )
        summary = _require_string(change_summary, "change_summary")
        moves = [local_date, start_local_time, end_local_time]
        supplied = [value for value in moves if value is not None]
        if supplied and len(supplied) != 3:
            raise _InputError(
                "invalid_parameter",
                "local_date, start_local_time and end_local_time must be supplied together",
                "local_date",
            )
        current = self._current_revision(event)
        fields = self._detail_fields(current)
        fields["event_kind"] = event.event_kind
        fields["season_block_code"] = event.season_block_code
        if len(supplied) == 3:
            fields["local_date"] = _require_string(local_date, "local_date")
            fields["start_local_time"] = _require_string(start_local_time, "start_local_time")
            fields["end_local_time"] = _require_string(end_local_time, "end_local_time")
        if venue_code is not None:
            fields["venue_code"] = _require_string(venue_code, "venue_code")
        checked = self._checked_fields(
            event.event_kind, event.season_block_code, fields, require_future=False
        )
        start_dt = _parse_instant(checked["start_at_utc"])
        if start_dt <= self._now():
            raise _InputError(
                "start_passed",
                f"Stored start {checked['local_date']}T{checked['start_local_time']} is in the past; "
                "supply local_date, start_local_time and end_local_time to reinstate into the future",
                "local_date",
            )
        conflicts = self._check_overlap(
            checked["venue_code"],
            start_dt,
            _local_instant(checked["local_date"], checked["end_local_time"]),
            exclude_event_reference=event.event_reference,
        )
        if conflicts:
            first = conflicts[0]
            raise _InputError(
                "venue_conflict",
                f"{checked['venue_code']} on {checked['local_date']} "
                f"{checked['start_local_time']}-{checked['end_local_time']} overlaps published event "
                f"{first['event_reference']}",
                "event_reference",
            )
        number = event.current_revision_number + 1
        revision = self._build_revision(
            event.event_reference,
            number,
            checked,
            "confirmed",
            "REINSTATEMENT",
            summary,
            event.current_revision_number,
        )
        now_iso = _iso_z(self._now())

        def mutate(data: dict) -> None:
            data["revisions"][revision.revision_id] = revision.model_dump()
            row = data["events"][event.event_reference]
            row["current_revision_number"] = number
            row["lifecycle_status"] = "published"
            row["updated_at_utc"] = now_iso
            self._append_activity(
                data,
                "reinstated",
                event_reference=event.event_reference,
                revision_number=number,
                reason_code="REINSTATEMENT",
                note=summary,
            )

        self._commit(mutate)
        return self._event_public(self.config.events[event.event_reference])

    @tool
    def close_event_registration(
        self,
        event_reference: str,
        expected_revision: int,
        change_summary: str,
        close_now: Optional[bool] = None,
        registration_deadline_local: Optional[str] = None,
    ) -> dict:
        """Close entry early for a time trial or race, or reopen it with a new future deadline.

        Supply exactly one of close_now or registration_deadline_local. Either way a new revision
        replaces the deadline, the derived registration_state changes, and the earlier deadline
        stays readable in list_event_revisions.

        Args:
            event_reference: reference of the time trial or race.
            expected_revision: the current_revision_number the organizer believes is effective.
            change_summary: short note stored on the new revision, e.g. 'Entries full'.
            close_now: true closes entry immediately by setting the deadline to the current local
                time with reason ENTRY_CLOSED_EARLY.
            registration_deadline_local: new entry deadline YYYY-MM-DDTHH:MM, strictly before the
                start instant, used to reopen or move the deadline with reason ENTRY_DEADLINE_CHANGE.

        Returns:
            dict: the event with bumped current_revision_number and the new current_revision showing
            registration_deadline_local and the derived registration_state. Refused for club_session.
        """
        return self._guard(
            self._body_close_event_registration,
            event_reference,
            expected_revision,
            change_summary,
            close_now,
            registration_deadline_local,
        )

    def _body_close_event_registration(
        self,
        event_reference: str,
        expected_revision: int,
        change_summary: str,
        close_now: Optional[bool],
        registration_deadline_local: Optional[str],
    ) -> dict:
        event = self._find_event(event_reference)
        self._require_expected(event, expected_revision)
        if event.lifecycle_status != "published":
            raise _InputError(
                "invalid_state",
                f"Event {event.event_reference} is {event.lifecycle_status}; entry can only be closed "
                "on a published event",
                "event_reference",
            )
        if event.event_kind == "club_session":
            raise _InputError(
                "invalid_state",
                "Registration deadlines do not apply to club_session events",
                "event_reference",
            )
        if close_now is not None and not isinstance(close_now, bool):
            raise _InputError("invalid_parameter", "close_now must be a boolean", "close_now")
        wants_close = close_now is True
        new_deadline = _optional_string(
            registration_deadline_local, "registration_deadline_local"
        )
        if wants_close and new_deadline is not None:
            raise _InputError(
                "invalid_parameter",
                "supply either close_now or registration_deadline_local, not both",
                "registration_deadline_local",
            )
        if not wants_close and new_deadline is None:
            raise _InputError(
                "invalid_parameter",
                "supply close_now=true or registration_deadline_local to change the entry deadline",
                "registration_deadline_local",
            )
        summary = _require_string(change_summary, "change_summary")
        current = self._current_revision(event)
        if _parse_instant(current.start_at_utc) <= self._now():
            raise _InputError(
                "start_passed",
                f"Event {event.event_reference} started at {current.local_date}T"
                f"{current.start_local_time}; its entry state can no longer be revised",
                "event_reference",
            )
        fields = self._detail_fields(current)
        fields["event_kind"] = event.event_kind
        fields["season_block_code"] = event.season_block_code
        if wants_close:
            fields["registration_deadline_local"] = self._local_now().strftime("%Y-%m-%dT%H:%M")
            reason_code = "ENTRY_CLOSED_EARLY"
            activity_kind = "registration_closed"
        else:
            fields["registration_deadline_local"] = new_deadline
            reason_code = "ENTRY_DEADLINE_CHANGE"
            activity_kind = "revised"
        checked = self._checked_fields(
            event.event_kind, event.season_block_code, fields, require_future=False
        )
        number = event.current_revision_number + 1
        revision = self._build_revision(
            event.event_reference,
            number,
            checked,
            "confirmed",
            reason_code,
            summary,
            event.current_revision_number,
        )
        now_iso = _iso_z(self._now())

        def mutate(data: dict) -> None:
            data["revisions"][revision.revision_id] = revision.model_dump()
            row = data["events"][event.event_reference]
            row["current_revision_number"] = number
            row["updated_at_utc"] = now_iso
            self._append_activity(
                data,
                activity_kind,
                event_reference=event.event_reference,
                revision_number=number,
                reason_code=reason_code,
                note=summary,
            )

        self._commit(mutate)
        return self._event_public(self.config.events[event.event_reference])

    @tool
    def retire_event(
        self, event_reference: str, expected_revision: int, change_summary: str
    ) -> dict:
        """Terminally retire a cancelled or already-past event, keeping its reference and history readable.

        After retirement get_event and list_event_revisions still resolve the reference, while
        get_public_schedule and the venue-conflict check omit it. A published future event is refused.

        Args:
            event_reference: reference of the cancelled or past event to retire.
            expected_revision: the current_revision_number the organizer believes is effective.
            change_summary: short note explaining the retirement, stored on the new revision.

        Returns:
            dict: the event with lifecycle_status retired, bumped current_revision_number and the
            final current_revision carrying reason_code RETIREMENT.
        """
        return self._guard(
            self._body_retire_event, event_reference, expected_revision, change_summary
        )

    def _body_retire_event(
        self, event_reference: str, expected_revision: int, change_summary: str
    ) -> dict:
        event = self._find_event(event_reference)
        self._require_expected(event, expected_revision)
        if event.lifecycle_status == "retired":
            raise _InputError(
                "invalid_state",
                f"Event {event.event_reference} is already retired",
                "event_reference",
            )
        current = self._current_revision(event)
        started = _parse_instant(current.start_at_utc) <= self._now()
        if event.lifecycle_status != "cancelled" and not started:
            raise _InputError(
                "invalid_state",
                f"Event {event.event_reference} is published and has not started; cancel it first "
                "or wait until it is past",
                "event_reference",
            )
        summary = _require_string(change_summary, "change_summary")
        fields = self._detail_fields(current)
        number = event.current_revision_number + 1
        revision = self._build_revision(
            event.event_reference,
            number,
            fields,
            "cancelled",
            "RETIREMENT",
            summary,
            event.current_revision_number,
        )
        now_iso = _iso_z(self._now())

        def mutate(data: dict) -> None:
            data["revisions"][revision.revision_id] = revision.model_dump()
            row = data["events"][event.event_reference]
            row["current_revision_number"] = number
            row["lifecycle_status"] = "retired"
            row["updated_at_utc"] = now_iso
            self._append_activity(
                data,
                "retired",
                event_reference=event.event_reference,
                revision_number=number,
                reason_code="RETIREMENT",
                note=summary,
            )

        self._commit(mutate)
        return self._event_public(self.config.events[event.event_reference])


TOOL_CLASS = EventCalendar
DATABASE_SCHEMA = [
    Venue,
    SeasonBlock,
    ClubEvent,
    EventRevision,
    EventDraft,
    EventActivity,
    MainModel,
]
