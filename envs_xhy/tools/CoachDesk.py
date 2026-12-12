"""CoachDesk: the Elmridge Running Club coach's session-planning desk."""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union, get_args

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------
# Closed catalogs
# --------------------------------------------------------------------------

SessionFocusCode = Literal[
    "track_interval",
    "hill_repeats",
    "tempo",
    "easy_run",
    "long_run",
    "time_trial",
    "race",
    "social_run",
    "recovery_run",
]
PaceReferenceCode = Literal[
    "goal_10k_pace", "threshold_pace", "5k_pace", "easy_pace", "effort_only"
]
RecoveryKind = Literal["jog", "walk", "float", "rest"]
ChangeReasonCode = Literal[
    "initial_plan",
    "volume_below_plan",
    "interval_shortfall",
    "summary_superseded",
    "event_revised",
    "workout_rebalance",
    "injury_precaution",
    "weather",
    "coach_correction",
    "citation_corrected",
    "member_feedback",
]
CancelReasonCode = Literal[
    "event_cancelled",
    "weather",
    "venue_unavailable",
    "low_takeup",
    "coach_unavailable",
    "wrong_event_cited",
]
EventKindCode = Literal["club_session", "time_trial", "race"]
SessionStatusCode = Literal["scheduled", "cancelled"]
PlanningBasisStatus = Literal[
    "current",
    "stale_summary_superseded",
    "stale_summary_withdrawn",
    "stale_event_revised",
    "stale_event_cancelled",
]

SESSION_FOCUS_CODES = list(get_args(SessionFocusCode))
PACE_REFERENCE_CODES = list(get_args(PaceReferenceCode))
RECOVERY_KINDS = list(get_args(RecoveryKind))
CHANGE_REASON_CODES = list(get_args(ChangeReasonCode))
CANCEL_REASON_CODES = list(get_args(CancelReasonCode))
EVENT_KIND_CODES = list(get_args(EventKindCode))
SESSION_STATUSES = list(get_args(SessionStatusCode))

INTERVAL_WORKOUT_TYPES = ("track_interval", "hill_repeats")
CLUB_TIME_ZONE = "America/New_York"
CLUB_OFFSET = "-04:00"

DateTimeString = Annotated[str, Field(json_schema_extra={"format": "date-time"})]
NestedScalar = Union[str, int, float, bool, None]
NestedRow = Dict[str, NestedScalar]
NestedValue = Union[NestedScalar, List[NestedRow], Dict[str, int]]
NestedPayload = Dict[str, NestedValue]

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"


# --------------------------------------------------------------------------
# Records
# --------------------------------------------------------------------------


class CoachProfile(BaseModel):
    coach_reference: str = Field(description="Opaque coach identifier.")
    display_name: str = Field(description="Coach name shown in readbacks.")
    club_name: str = Field(description="Club the coach works for.")
    time_zone: str = Field(description="Zone every local date and time is expressed in.")
    home_location: str = Field(description="Club home location.")


class WeekBucket(BaseModel):
    week_start: str = Field(description="First local date of the week (YYYY-MM-DD).")
    week_end: str = Field(description="Last local date of the week (YYYY-MM-DD).")
    distance_km: float = Field(description="Distance run in the week, kilometres.")
    session_count: int = Field(description="Sessions logged in the week.")


class PinnedEntry(BaseModel):
    entry_id: str = Field(description="RunnerLog entry identifier.")
    source_revision_number: int = Field(description="RunnerLog revision used.")
    entry_date: str = Field(description="Entry date (YYYY-MM-DD).")
    workout_type: str = Field(description="RunnerLog workout type.")
    distance_km: Optional[float] = Field(default=None, description="Distance in km.")


class SummaryBody(BaseModel):
    window_start: str
    window_end: str
    week_buckets: List[WeekBucket] = Field(default_factory=list)
    total_distance_km: float
    session_count: int
    distance_bearing_session_count: int
    average_pace_min_per_km: Optional[float] = None
    average_pace_display: Optional[str] = None
    longest_run_km: Optional[float] = None
    sessions_by_workout_type: Dict[str, int] = Field(default_factory=dict)
    voided_entry_count: int = 0
    pinned_entries: List[PinnedEntry] = Field(default_factory=list)
    runner_note: Optional[str] = None


class GoalContext(BaseModel):
    goal_reference: str
    goal_version: int
    goal_kind: str
    target_event_reference: str
    target_event_name: str
    target_event_date: str
    target_finish_time: str
    target_finish_seconds: int
    planned_weekly_distance_km: float
    planned_sessions_per_week: int
    goal_note: Optional[str] = None


class SharedSummaryMirror(BaseModel):
    share_reference: str = Field(description="GoalBoard share identifier.")
    summary_reference: str = Field(description="Summary version family identifier.")
    version_number: int = Field(ge=1, description="Version within the family.")
    member_reference: str = Field(description="Runner the summary covers.")
    shared_with_coach_reference: str = Field(description="Coach the share is addressed to.")
    shared_at: str = Field(description="Instant GoalBoard issued the share.")
    share_note: Optional[str] = None
    share_status: Literal["issued", "withdrawn"]
    summary_status: Literal["current", "superseded", "withdrawn"]
    supersedes_summary_reference: Optional[str] = None
    superseded_by_summary_reference: Optional[str] = None
    window_start: str
    window_end: str
    week_buckets: List[WeekBucket] = Field(default_factory=list)
    total_distance_km: float
    session_count: int = Field(ge=0)
    distance_bearing_session_count: int = Field(ge=0)
    average_pace_min_per_km: Optional[float] = None
    average_pace_display: Optional[str] = None
    longest_run_km: Optional[float] = None
    sessions_by_workout_type: Dict[str, int] = Field(default_factory=dict)
    voided_entry_count: int = Field(ge=0)
    pinned_entries: List[PinnedEntry] = Field(default_factory=list)
    runner_note: Optional[str] = None
    goal_reference: str
    goal_version: int = Field(ge=1)
    goal_kind: str
    target_event_reference: str
    target_event_name: str
    target_event_date: str
    target_finish_time: str
    target_finish_seconds: int = Field(ge=0)
    planned_weekly_distance_km: float
    planned_sessions_per_week: int = Field(ge=0)
    goal_note: Optional[str] = None
    received_at: str = Field(description="Instant the coach recorded the share.")


class EventReferenceMirror(BaseModel):
    event_reference: str = Field(description="EventCalendar event identifier.")
    revision_number: int = Field(ge=1, description="EventCalendar revision.")
    is_current: bool = Field(description="True for the newest mirrored revision.")
    event_kind: EventKindCode
    lifecycle_status: Literal["published", "cancelled"]
    title: str
    local_date: str = Field(description="Local event date (YYYY-MM-DD).")
    start_local_time: str = Field(description="Local start time (HH:MM).")
    end_local_time: Optional[str] = Field(default=None, description="Local end time (HH:MM).")
    start_at_utc: str = Field(description="Start instant in UTC (ISO-8601).")
    time_zone: str = Field(description="Zone of the local times.")
    utc_offset: str = Field(description="Offset in force, e.g. -04:00.")
    venue_code: str
    location_text: str = Field(description="Venue text exactly as EventCalendar holds it.")
    session_focus: Optional[str] = None
    distance_km: Optional[float] = None
    registration_deadline_local: Optional[str] = None
    public_notes: Optional[str] = None
    received_at: str


class CoachSession(BaseModel):
    session_reference: str = Field(description="Opaque session identifier, stable across revisions.")
    event_reference: str = Field(
        description=(
            "The EventCalendar event this session is planned for; at most one scheduled "
            "session exists per event_reference, while a cancelled session is retained as "
            "evidence and no longer blocks a fresh session for the same event."
        )
    )
    coach_reference: str = Field(description="Owning coach.")
    planning_member_reference: str
    planning_share_reference: str
    planning_summary_reference: str
    planning_summary_version: int
    session_local_date: str
    start_local_time: str
    end_local_time: Optional[str] = None
    start_at_utc: str
    time_zone: str
    utc_offset: str
    venue_code: str
    location_name: str
    current_revision_number: int = Field(ge=1)
    session_status: SessionStatusCode
    planning_basis_status: PlanningBasisStatus
    published_at: str
    cancelled_at: Optional[str] = None
    cancel_reason_code: Optional[CancelReasonCode] = None
    cancel_note: Optional[str] = None


class SessionRevision(BaseModel):
    session_reference: str
    revision_number: int = Field(ge=1)
    revision_status: Literal["current", "superseded"]
    supersedes_revision_number: Optional[int] = None
    superseded_by_revision_number: Optional[int] = None
    session_status: SessionStatusCode
    session_focus_code: SessionFocusCode
    workout_type_code: SessionFocusCode
    rep_count: Optional[int] = None
    rep_distance_m: Optional[int] = None
    target_pace_reference_code: PaceReferenceCode
    target_pace_min_per_km: Optional[float] = None
    target_rpe_low: int = Field(ge=0, le=10)
    target_rpe_high: int = Field(ge=0, le=10)
    recovery_kind: Optional[RecoveryKind] = None
    recovery_minutes: Optional[float] = None
    warmup_note: Optional[str] = None
    cooldown_note: Optional[str] = None
    session_distance_km: Optional[float] = None
    workout_summary: str
    intensity_note: str
    coach_note: Optional[str] = None
    planning_share_reference: str
    planning_summary_reference: str
    planning_summary_version: int
    planning_member_reference: str
    event_reference: str
    event_revision_number: int
    change_reason_code: Optional[str] = None
    change_summary: Optional[str] = None
    published_at: str


class SessionDraft(BaseModel):
    draft_id: str
    draft_status: Literal["staged", "published"] = "staged"
    published_session_reference: Optional[str] = None
    event_reference: str
    event_revision_number: int
    planning_share_reference: str
    planning_summary_reference: str
    planning_summary_version: int
    planning_member_reference: str
    session_focus_code: SessionFocusCode
    workout_type_code: SessionFocusCode
    rep_count: Optional[int] = None
    rep_distance_m: Optional[int] = None
    target_pace_reference_code: PaceReferenceCode
    target_pace_min_per_km: Optional[float] = None
    target_rpe_low: int = Field(ge=0, le=10)
    target_rpe_high: int = Field(ge=0, le=10)
    recovery_kind: Optional[RecoveryKind] = None
    recovery_minutes: Optional[float] = None
    warmup_note: Optional[str] = None
    cooldown_note: Optional[str] = None
    session_distance_km: Optional[float] = None
    workout_summary: str
    intensity_note: str
    coach_note: Optional[str] = None
    change_reason_code: ChangeReasonCode
    change_summary: str
    created_at: str
    updated_at: str


class SessionEvent(BaseModel):
    event_id: str
    event_kind: Literal[
        "share_recorded",
        "share_withdrawn",
        "event_recorded",
        "draft_saved",
        "draft_updated",
        "draft_discarded",
        "session_published",
        "session_revised",
        "session_cancelled",
    ]
    session_reference: Optional[str] = None
    draft_id: Optional[str] = None
    revision_number: Optional[int] = None
    occurred_at: str
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)


def _opening_events() -> Dict[str, EventReferenceMirror]:
    rows = [
        EventReferenceMirror(
            event_reference="evt_elmridge_track_20260723",
            revision_number=1,
            is_current=True,
            event_kind="club_session",
            lifecycle_status="published",
            title="Thursday track session",
            local_date="2026-07-23",
            start_local_time="18:30",
            end_local_time="19:45",
            start_at_utc="2026-07-23T22:30:00+00:00",
            time_zone=CLUB_TIME_ZONE,
            utc_offset=CLUB_OFFSET,
            venue_code="elmridge_track",
            location_text="Elmridge Track, Elmridge, MA",
            session_focus="track_interval",
            distance_km=None,
            registration_deadline_local=None,
            public_notes="Club track session, all paces welcome.",
            received_at=OPENING_INSTANT,
        ),
        EventReferenceMirror(
            event_reference="evt_elmridge_social_20260725",
            revision_number=1,
            is_current=True,
            event_kind="club_session",
            lifecycle_status="published",
            title="Saturday social run",
            local_date="2026-07-25",
            start_local_time="08:00",
            end_local_time="09:15",
            start_at_utc="2026-07-25T12:00:00+00:00",
            time_zone=CLUB_TIME_ZONE,
            utc_offset=CLUB_OFFSET,
            venue_code="elmridge_town_common",
            location_text="Elmridge Town Common, Elmridge, MA",
            session_focus="social_run",
            distance_km=None,
            registration_deadline_local=None,
            public_notes="Easy social loop, coffee afterwards.",
            received_at=OPENING_INSTANT,
        ),
        EventReferenceMirror(
            event_reference="evt_elmridge_timetrial_20260808",
            revision_number=1,
            is_current=True,
            event_kind="time_trial",
            lifecycle_status="published",
            title="Summer time trial",
            local_date="2026-08-08",
            start_local_time="09:00",
            end_local_time="10:00",
            start_at_utc="2026-08-08T13:00:00+00:00",
            time_zone=CLUB_TIME_ZONE,
            utc_offset=CLUB_OFFSET,
            venue_code="elmridge_river_loop",
            location_text="Elmridge River Loop, Elmridge, MA",
            session_focus="time_trial",
            distance_km=5.0,
            registration_deadline_local="2026-08-06 18:00",
            public_notes="5 km time trial on the river loop; arrive by 08:30.",
            received_at=OPENING_INSTANT,
        ),
        EventReferenceMirror(
            event_reference="evt_elmridge_harvest10k_20261004",
            revision_number=1,
            is_current=True,
            event_kind="race",
            lifecycle_status="published",
            title="Elmridge Harvest 10K",
            local_date="2026-10-04",
            start_local_time="09:00",
            end_local_time="11:00",
            start_at_utc="2026-10-04T13:00:00+00:00",
            time_zone=CLUB_TIME_ZONE,
            utc_offset=CLUB_OFFSET,
            venue_code="elmridge_village_green",
            location_text="Elmridge Village Green, Elmridge, MA",
            session_focus="race",
            distance_km=10.0,
            registration_deadline_local="2026-09-25 23:59",
            public_notes="Club target race; registration closes 25 September.",
            received_at=OPENING_INSTANT,
        ),
    ]
    return {f"{row.event_reference}::{row.revision_number}": row for row in rows}


class CoachDeskState(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Current instant in state.")
    coach_profile: CoachProfile = Field(
        default_factory=lambda: CoachProfile(
            coach_reference="ERC-COACH-01",
            display_name="Dana Whitfield",
            club_name="Elmridge Running Club",
            time_zone=CLUB_TIME_ZONE,
            home_location="Elmridge, Massachusetts, USA",
        )
    )
    shares: Dict[str, SharedSummaryMirror] = Field(default_factory=dict)
    event_revisions: Dict[str, EventReferenceMirror] = Field(default_factory=_opening_events)
    sessions: Dict[str, CoachSession] = Field(default_factory=dict)
    session_revisions: Dict[str, SessionRevision] = Field(default_factory=dict)
    session_drafts: Dict[str, SessionDraft] = Field(default_factory=dict)
    session_events: Dict[str, SessionEvent] = Field(default_factory=dict)
    session_seq: int = 0
    draft_seq: int = 0
    event_seq: int = 0


AUTHORING_POLICY = {
    "seed": [
        "/coach_profile",
        "/event_revisions",
        "/shares",
        "/sessions",
        "/session_revisions",
        "/session_drafts",
        "/session_events",
    ],
    "advance": ["/event_revisions", "/shares"],
    "protected": [
        "/current_time",
        "/coach_profile/coach_reference",
        "/sessions/*/session_reference",
        "/session_revisions/*/session_reference",
        "/session_revisions/*/revision_number",
    ],
    "collections": {
        "/sessions": {
            "key": "session_reference",
            "counter": "/session_seq",
            "counter_prefix": "sess_elmridge_",
            "counter_base": 10,
            "counter_offset": 1,
        },
        "/session_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "draft_",
            "counter_base": 10,
            "counter_offset": 1,
        },
        "/session_events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "audit_",
            "counter_base": 10,
            "counter_offset": 1,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authored state."""
    coach_reference = (after.get("coach_profile") or {}).get("coach_reference")
    events = after.get("event_revisions") or {}
    current_by_event: Dict[str, int] = {}
    for key, row in events.items():
        expected = f"{row.get('event_reference')}::{row.get('revision_number')}"
        if key != expected:
            raise ValueError(
                f"event_revisions[{key}] must be keyed '{expected}' (event_reference::revision_number)."
            )
        if row.get("is_current"):
            event_reference = row.get("event_reference")
            previous = current_by_event.get(event_reference)
            if previous is not None:
                raise ValueError(
                    f"event_revisions[{key}] is_current is set but revision {previous} of "
                    f"{event_reference} is also current; exactly one current revision is allowed."
                )
            current_by_event[event_reference] = row.get("revision_number")
    for event_reference, revision in current_by_event.items():
        highest = max(
            row.get("revision_number")
            for row in events.values()
            if row.get("event_reference") == event_reference
        )
        if revision != highest:
            raise ValueError(
                f"event_revisions current revision {revision} of {event_reference} is not the "
                f"highest mirrored revision ({highest}); mark the newest revision current."
            )

    for key, row in (after.get("shares") or {}).items():
        if key != row.get("share_reference"):
            raise ValueError(f"shares[{key}] must be keyed by its share_reference.")
        if row.get("shared_with_coach_reference") != coach_reference:
            raise ValueError(
                f"shares[{key}].shared_with_coach_reference "
                f"'{row.get('shared_with_coach_reference')}' must equal the desk coach "
                f"'{coach_reference}'."
            )

    revisions = after.get("session_revisions") or {}
    for key, row in revisions.items():
        expected = f"{row.get('session_reference')}::{row.get('revision_number')}"
        if key != expected:
            raise ValueError(f"session_revisions[{key}] must be keyed '{expected}'.")

    by_event: Dict[str, str] = {}
    for key, row in (after.get("sessions") or {}).items():
        reference = row.get("session_reference")
        if key != reference:
            raise ValueError(f"sessions[{key}] must be keyed by its session_reference.")
        event_reference = row.get("event_reference")
        if event_reference not in current_by_event:
            raise ValueError(
                f"sessions[{key}].event_reference '{event_reference}' has no mirrored event "
                f"revision; mirror the EventCalendar revision first."
            )
        if row.get("session_status") != "cancelled":
            if event_reference in by_event:
                raise ValueError(
                    f"sessions[{key}] schedules event_reference '{event_reference}' that "
                    f"{by_event[event_reference]} already schedules; only a cancelled session may "
                    f"be replaced by a fresh session for the same event."
                )
            by_event[event_reference] = reference
        numbers = sorted(
            r.get("revision_number")
            for r in revisions.values()
            if r.get("session_reference") == reference
        )
        if numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"sessions[{key}] revisions must be numbered 1..n without gaps; found {numbers}."
            )
        if row.get("current_revision_number") not in numbers:
            raise ValueError(
                f"sessions[{key}].current_revision_number {row.get('current_revision_number')} "
                f"has no session_revisions row."
            )
        current_rows = [
            r
            for r in revisions.values()
            if r.get("session_reference") == reference and r.get("revision_status") == "current"
        ]
        if len(current_rows) != 1 or current_rows[0].get("revision_number") != row.get(
            "current_revision_number"
        ):
            raise ValueError(
                f"sessions[{key}] must have exactly one current revision matching "
                f"current_revision_number {row.get('current_revision_number')}."
            )

    for key, row in (after.get("session_drafts") or {}).items():
        if key != row.get("draft_id"):
            raise ValueError(f"session_drafts[{key}] must be keyed by its draft_id.")


# --------------------------------------------------------------------------
# Errors and small validators
# --------------------------------------------------------------------------


class _ToolError(Exception):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^\d{2}:\d{2}$")
_OFFSET_RE = re.compile(r"^[+-]\d{2}:\d{2}$")


def _as_str(value, field, code="INVALID_ARGUMENT") -> str:
    if not isinstance(value, str):
        raise _ToolError(code, f"{field} must be a string.", field)
    return value


def _as_int(value, field, code="INVALID_ARGUMENT") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError(code, f"{field} must be an integer.", field)
    return value


def _as_num(value, field, code="INVALID_ARGUMENT") -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _ToolError(code, f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _ToolError(code, f"{field} must be a finite number.", field)
    return number


def _as_bool(value, field, code="INVALID_ARGUMENT") -> bool:
    if not isinstance(value, bool):
        raise _ToolError(code, f"{field} must be a boolean.", field)
    return value


def _opt_str(value, field, code="INVALID_ARGUMENT"):
    return None if value is None else _as_str(value, field, code)


def _opt_int(value, field, code="INVALID_ARGUMENT"):
    return None if value is None else _as_int(value, field, code)


def _opt_num(value, field, code="INVALID_ARGUMENT"):
    return None if value is None else _as_num(value, field, code)


def _check_places(value, places: int, field: str) -> float:
    number = _as_num(value, field)
    exponent = -Decimal(str(number)).as_tuple().exponent
    if exponent > places:
        raise _ToolError(
            "INVALID_PRECISION", f"{field} allows at most {places} decimal places.", field
        )
    return number


def _parse_local_date(value, field) -> date:
    text = _as_str(value, field)
    if not _DATE_RE.match(text):
        raise _ToolError("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise _ToolError("INVALID_DATE", f"{field} is not a real calendar date.", field)
    if parsed.isoformat() != text:
        raise _ToolError("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form.", field)
    return parsed


def _parse_clock(value, field) -> time:
    text = _as_str(value, field)
    if not _TIME_RE.match(text):
        raise _ToolError("INVALID_TIME", f"{field} must be a local time in HH:MM form.", field)
    try:
        return time.fromisoformat(text)
    except ValueError:
        raise _ToolError("INVALID_TIME", f"{field} is not a real clock time.", field)


def _parse_offset(value, field) -> timezone:
    text = _as_str(value, field)
    if not _OFFSET_RE.match(text):
        raise _ToolError("INVALID_OFFSET", f"{field} must be an offset such as -04:00.", field)
    sign = 1 if text[0] == "+" else -1
    hours = int(text[1:3])
    minutes = int(text[4:6])
    if hours > 23 or minutes > 59:
        raise _ToolError("INVALID_OFFSET", f"{field} must be an offset such as -04:00.", field)
    return timezone(sign * timedelta(hours=hours, minutes=minutes))


def _parse_instant(value, field) -> datetime:
    text = _as_str(value, field)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError("INVALID_DATETIME", f"{field} must be an ISO-8601 date-time.", field)
    if parsed.tzinfo is None:
        raise _ToolError("INVALID_DATETIME", f"{field} must carry a UTC offset.", field)
    return parsed


def _utc(value: datetime) -> datetime:
    return value.astimezone(timezone.utc)


def _deadline_local_ok(value) -> bool:
    if value is None:
        return True
    parts = value.split(" ")
    if len(parts) != 2:
        return False
    try:
        _parse_local_date(parts[0], "registration_deadline_local")
        _parse_clock(parts[1], "registration_deadline_local")
    except _ToolError:
        return False
    return True


class CoachDesk:
    """The coach's session-planning desk for the Elmridge Running Club."""

    def __init__(self, config: dict):
        self.config = CoachDeskState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _utc(_parse_instant(self.config.current_time, "current_time"))

    def _coach_reference(self) -> str:
        return self.config.coach_profile.coach_reference

    def _event_key(self, event_reference: str, revision_number: int) -> str:
        return f"{event_reference}::{revision_number}"

    def _event_revisions(self, event_reference: str) -> List[EventReferenceMirror]:
        return sorted(
            (
                row
                for row in self.config.event_revisions.values()
                if row.event_reference == event_reference
            ),
            key=lambda row: row.revision_number,
        )

    def _current_event(self, event_reference: str) -> Optional[EventReferenceMirror]:
        for row in self.config.event_revisions.values():
            if row.event_reference == event_reference and row.is_current:
                return row
        return None

    def _revision_key(self, session_reference: str, revision_number: int) -> str:
        return f"{session_reference}::{revision_number}"

    def _session_revisions(self, session_reference: str) -> List[SessionRevision]:
        return sorted(
            (
                row
                for row in self.config.session_revisions.values()
                if row.session_reference == session_reference
            ),
            key=lambda row: row.revision_number,
        )

    def _current_revision(self, session: CoachSession) -> SessionRevision:
        return self.config.session_revisions[
            self._revision_key(session.session_reference, session.current_revision_number)
        ]

    def _sessions_for_event(self, event_reference: str) -> List[CoachSession]:
        return sorted(
            (
                session
                for session in self.config.sessions.values()
                if session.event_reference == event_reference
            ),
            key=lambda session: session.session_reference,
        )

    def _active_session_for_event(self, event_reference: str) -> Optional[CoachSession]:
        """The scheduled session for an event, if any.

        A cancelled session stays terminal for its own session_reference but no longer blocks a
        fresh plan for the same event, so only a non-cancelled session is returned here.
        """
        for session in self._sessions_for_event(event_reference):
            if session.session_status != "cancelled":
                return session
        return None

    def _next_id(self, kind: str) -> str:
        if kind == "session":
            counter = self.config.session_seq
            while True:
                counter += 1
                candidate = f"sess_elmridge_{counter:04d}"
                if candidate not in self.config.sessions:
                    break
            self.config.session_seq = counter
            return candidate
        if kind == "draft":
            counter = self.config.draft_seq
            while True:
                counter += 1
                candidate = f"draft_{counter:04d}"
                if candidate not in self.config.session_drafts:
                    break
            self.config.draft_seq = counter
            return candidate
        counter = self.config.event_seq
        while True:
            counter += 1
            candidate = f"audit_{counter:04d}"
            if candidate not in self.config.session_events:
                break
        self.config.event_seq = counter
        return candidate

    def _append_event(
        self,
        event_kind: str,
        note: Optional[str] = None,
        session_reference: Optional[str] = None,
        draft_id: Optional[str] = None,
        revision_number: Optional[int] = None,
        reason_code: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> None:
        event_id = self._next_id("event")
        self.config.session_events[event_id] = SessionEvent(
            event_id=event_id,
            event_kind=event_kind,
            session_reference=session_reference,
            draft_id=draft_id,
            revision_number=revision_number,
            occurred_at=self._now(),
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields or [],
        )

    def _is_planning_basis(self, share: Optional[SharedSummaryMirror]) -> bool:
        return bool(
            share is not None
            and share.share_status == "issued"
            and share.summary_status == "current"
        )

    def _cited_by_sessions(self, share: SharedSummaryMirror) -> List[dict]:
        rows = []
        for session in self.config.sessions.values():
            revision = self._current_revision(session)
            if (
                revision.planning_share_reference == share.share_reference
                or revision.planning_summary_reference == share.summary_reference
            ):
                rows.append(
                    {
                        "session_reference": session.session_reference,
                        "revision_number": revision.revision_number,
                        "planning_basis_status": session.planning_basis_status,
                    }
                )
        return sorted(rows, key=lambda row: row["session_reference"])

    def _comparison(self, share: SharedSummaryMirror) -> dict:
        buckets = share.week_buckets
        if buckets:
            count = Decimal(len(buckets))
            avg_distance = sum(Decimal(str(b.distance_km)) for b in buckets) / count
            avg_sessions = sum(Decimal(str(b.session_count)) for b in buckets) / count
        else:
            avg_distance = Decimal(0)
            avg_sessions = Decimal(0)
        planned_distance = Decimal(str(share.planned_weekly_distance_km))
        planned_sessions = Decimal(share.planned_sessions_per_week)

        def _round(value: Decimal) -> float:
            return float(value.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP))

        return {
            "average_weekly_distance_km": _round(avg_distance),
            "weekly_distance_gap_km": _round(avg_distance - planned_distance),
            "average_weekly_session_count": _round(avg_sessions),
            "session_count_gap": _round(avg_sessions - planned_sessions),
            "interval_session_count": int(
                share.sessions_by_workout_type.get("track_interval", 0)
                + share.sessions_by_workout_type.get("hill_repeats", 0)
            ),
        }

    def _goal_block(self, share: SharedSummaryMirror) -> dict:
        return {
            "goal_reference": share.goal_reference,
            "goal_version": share.goal_version,
            "goal_kind": share.goal_kind,
            "target_event_reference": share.target_event_reference,
            "target_event_name": share.target_event_name,
            "target_event_date": share.target_event_date,
            "target_finish_time": share.target_finish_time,
            "target_finish_seconds": share.target_finish_seconds,
            "planned_weekly_distance_km": share.planned_weekly_distance_km,
            "planned_sessions_per_week": share.planned_sessions_per_week,
            "goal_note": share.goal_note,
        }

    def _share_view(self, share: SharedSummaryMirror) -> dict:
        data = share.model_dump()
        data["goal"] = self._goal_block(share)
        data["comparison"] = self._comparison(share)
        data["is_planning_basis"] = self._is_planning_basis(share)
        data["cited_by_sessions"] = self._cited_by_sessions(share)
        return data

    def _handoff(self, session: CoachSession, revision: SessionRevision) -> dict:
        return {
            "session_reference": session.session_reference,
            "session_revision_number": session.current_revision_number,
            "event_reference": session.event_reference,
            "session_local_date": session.session_local_date,
            "start_local_time": session.start_local_time,
            "location_name": session.location_name,
            "workout_summary": revision.workout_summary,
            "session_status": session.session_status,
            "published_at": revision.published_at,
            "coach_note": revision.coach_note,
        }

    def _session_view(self, session: CoachSession) -> dict:
        revisions = self._session_revisions(session.session_reference)
        current = self._current_revision(session)
        share = self.config.shares.get(session.planning_share_reference)
        data = session.model_dump()
        data["workout_summary"] = current.workout_summary
        data["event_revision_number"] = current.event_revision_number
        data["current_revision"] = current.model_dump()
        data["revisions"] = [row.model_dump() for row in revisions]
        data["cited_summary_status"] = share.summary_status if share else None
        data["is_planning_basis"] = self._is_planning_basis(share)
        data["handoff"] = self._handoff(session, current)
        return data

    def _require_share(self, share_reference: str) -> SharedSummaryMirror:
        share = self.config.shares.get(share_reference)
        if share is None:
            raise _ToolError(
                "SUMMARY_NOT_FOUND",
                f"No mirrored share matches '{share_reference}'.",
                "share_reference",
            )
        return share

    def _require_usable_share(self, share_reference: str, field: str) -> SharedSummaryMirror:
        share = self._require_share(share_reference)
        if share.share_status == "withdrawn" or share.summary_status == "withdrawn":
            raise _ToolError(
                "SUMMARY_WITHDRAWN",
                f"Share '{share.share_reference}' was withdrawn and cannot be a planning basis.",
                field,
            )
        if share.shared_with_coach_reference != self._coach_reference():
            raise _ToolError(
                "SHARE_NOT_ADDRESSED_TO_COACH",
                f"Share '{share.share_reference}' is addressed to "
                f"'{share.shared_with_coach_reference}', not to this coach.",
                field,
            )
        if share.summary_status != "current":
            raise _ToolError(
                "SUMMARY_SUPERSEDED",
                f"Summary '{share.summary_reference}' version {share.version_number} is "
                f"'{share.summary_status}', not the current planning basis; read the current "
                f"share first.",
                field,
            )
        return share

    def _check_code(self, value, catalog: List[str], field: str) -> str:
        text = _as_str(value, field, "INVALID_CODE")
        if text not in catalog:
            raise _ToolError(
                "INVALID_CODE", f"{field} must be one of {catalog}.", field
            )
        return text

    def _validate_workout(
        self,
        session_focus_code: str,
        workout_type_code: str,
        rep_count: Optional[int],
        rep_distance_m: Optional[int],
        recovery_kind: Optional[str],
        recovery_minutes: Optional[float],
        target_pace_min_per_km: Optional[float],
        session_distance_km: Optional[float],
        target_rpe_low: int,
        target_rpe_high: int,
    ) -> None:
        if target_rpe_low > target_rpe_high:
            raise _ToolError(
                "INVALID_RPE_BAND",
                "target_rpe_low must not exceed target_rpe_high.",
                "target_rpe_low",
            )
        if rep_count is not None and rep_count < 1:
            raise _ToolError("INVALID_ARGUMENT", "rep_count must be at least 1.", "rep_count")
        if rep_distance_m is not None and rep_distance_m < 1:
            raise _ToolError(
                "INVALID_ARGUMENT", "rep_distance_m must be at least 1.", "rep_distance_m"
            )
        if recovery_minutes is not None and recovery_minutes <= 0:
            raise _ToolError(
                "INVALID_ARGUMENT",
                "recovery_minutes must be greater than 0.",
                "recovery_minutes",
            )
        if workout_type_code in INTERVAL_WORKOUT_TYPES:
            missing = [
                name
                for name, value in (
                    ("rep_count", rep_count),
                    ("rep_distance_m", rep_distance_m),
                    ("recovery_kind", recovery_kind),
                    ("recovery_minutes", recovery_minutes),
                )
                if value is None
            ]
            if missing:
                raise _ToolError(
                    "INCOMPLETE_WORKOUT",
                    f"An interval workout needs {', '.join(missing)} as well; "
                    f"'{workout_type_code}' was given without them.",
                    missing[0],
                )

    # ------------------------------------------------------------------
    # Nested body validation
    # ------------------------------------------------------------------

    def _summary_body(self, payload) -> SummaryBody:
        if not isinstance(payload, dict):
            raise _ToolError("INVALID_ARGUMENT", "summary must be an object.", "summary")
        window_start = _parse_local_date(payload.get("window_start"), "summary.window_start")
        window_end = _parse_local_date(payload.get("window_end"), "summary.window_end")
        if window_start > window_end:
            raise _ToolError(
                "INVALID_DATE",
                "summary.window_start must be on or before summary.window_end.",
                "summary.window_start",
            )
        buckets_raw = payload.get("week_buckets", [])
        if not isinstance(buckets_raw, list):
            raise _ToolError(
                "INVALID_ARGUMENT", "summary.week_buckets must be a list.", "summary.week_buckets"
            )
        buckets: List[WeekBucket] = []
        for index, row in enumerate(buckets_raw):
            if not isinstance(row, dict):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"summary.week_buckets[{index}] must be an object.",
                    "summary.week_buckets",
                )
            bucket_start = _parse_local_date(
                row.get("week_start"), f"summary.week_buckets[{index}].week_start"
            )
            bucket_end = _parse_local_date(
                row.get("week_end"), f"summary.week_buckets[{index}].week_end"
            )
            if bucket_start > bucket_end:
                raise _ToolError(
                    "INVALID_DATE",
                    f"summary.week_buckets[{index}].week_start must be on or before week_end.",
                    "summary.week_buckets",
                )
            buckets.append(
                WeekBucket(
                    week_start=bucket_start.isoformat(),
                    week_end=bucket_end.isoformat(),
                    distance_km=_as_num(
                        row.get("distance_km"), f"summary.week_buckets[{index}].distance_km"
                    ),
                    session_count=_as_int(
                        row.get("session_count"), f"summary.week_buckets[{index}].session_count"
                    ),
                )
            )
        pinned_raw = payload.get("pinned_entries", [])
        if not isinstance(pinned_raw, list):
            raise _ToolError(
                "INVALID_ARGUMENT",
                "summary.pinned_entries must be a list.",
                "summary.pinned_entries",
            )
        pinned: List[PinnedEntry] = []
        for index, row in enumerate(pinned_raw):
            if not isinstance(row, dict):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    f"summary.pinned_entries[{index}] must be an object.",
                    "summary.pinned_entries",
                )
            pinned.append(
                PinnedEntry(
                    entry_id=_as_str(
                        row.get("entry_id"), f"summary.pinned_entries[{index}].entry_id"
                    ),
                    source_revision_number=_as_int(
                        row.get("source_revision_number"),
                        f"summary.pinned_entries[{index}].source_revision_number",
                    ),
                    entry_date=_parse_local_date(
                        row.get("entry_date"), f"summary.pinned_entries[{index}].entry_date"
                    ).isoformat(),
                    workout_type=_as_str(
                        row.get("workout_type"), f"summary.pinned_entries[{index}].workout_type"
                    ),
                    distance_km=_opt_num(
                        row.get("distance_km"),
                        f"summary.pinned_entries[{index}].distance_km",
                    ),
                )
            )
        counts_raw = payload.get("sessions_by_workout_type", {})
        if not isinstance(counts_raw, dict):
            raise _ToolError(
                "INVALID_ARGUMENT",
                "summary.sessions_by_workout_type must be an object.",
                "summary.sessions_by_workout_type",
            )
        counts: Dict[str, int] = {}
        for key, value in counts_raw.items():
            if not isinstance(key, str):
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "summary.sessions_by_workout_type keys must be strings.",
                    "summary.sessions_by_workout_type",
                )
            counts[key] = _as_int(
                value, f"summary.sessions_by_workout_type.{key}"
            )
        return SummaryBody(
            window_start=window_start.isoformat(),
            window_end=window_end.isoformat(),
            week_buckets=buckets,
            total_distance_km=_as_num(
                payload.get("total_distance_km"), "summary.total_distance_km"
            ),
            session_count=_as_int(payload.get("session_count"), "summary.session_count"),
            distance_bearing_session_count=(
                _as_int(payload.get("session_count"), "summary.session_count")
                if payload.get("distance_bearing_session_count") is None
                else _as_int(
                    payload.get("distance_bearing_session_count"),
                    "summary.distance_bearing_session_count",
                )
            ),
            average_pace_min_per_km=_opt_num(
                payload.get("average_pace_min_per_km"), "summary.average_pace_min_per_km"
            ),
            average_pace_display=_opt_str(
                payload.get("average_pace_display"), "summary.average_pace_display"
            ),
            longest_run_km=_opt_num(payload.get("longest_run_km"), "summary.longest_run_km"),
            sessions_by_workout_type=counts,
            voided_entry_count=(
                0
                if payload.get("voided_entry_count") is None
                else _as_int(
                    payload.get("voided_entry_count"), "summary.voided_entry_count"
                )
            ),
            pinned_entries=pinned,
            runner_note=_opt_str(payload.get("runner_note"), "summary.runner_note"),
        )

    def _goal_context(self, payload) -> GoalContext:
        if not isinstance(payload, dict):
            raise _ToolError("INVALID_ARGUMENT", "goal must be an object.", "goal")
        goal_version = _as_int(payload.get("goal_version"), "goal.goal_version")
        if goal_version < 1:
            raise _ToolError("INVALID_ARGUMENT", "goal.goal_version must be at least 1.", "goal.goal_version")
        return GoalContext(
            goal_reference=_as_str(payload.get("goal_reference"), "goal.goal_reference"),
            goal_version=goal_version,
            goal_kind=_as_str(payload.get("goal_kind"), "goal.goal_kind"),
            target_event_reference=_as_str(
                payload.get("target_event_reference"), "goal.target_event_reference"
            ),
            target_event_name=_as_str(
                payload.get("target_event_name"), "goal.target_event_name"
            ),
            target_event_date=_parse_local_date(
                payload.get("target_event_date"), "goal.target_event_date"
            ).isoformat(),
            target_finish_time=_as_str(
                payload.get("target_finish_time"), "goal.target_finish_time"
            ),
            target_finish_seconds=_as_int(
                payload.get("target_finish_seconds"), "goal.target_finish_seconds"
            ),
            planned_weekly_distance_km=_as_num(
                payload.get("planned_weekly_distance_km"), "goal.planned_weekly_distance_km"
            ),
            planned_sessions_per_week=_as_int(
                payload.get("planned_sessions_per_week"), "goal.planned_sessions_per_week"
            ),
            goal_note=_opt_str(payload.get("goal_note"), "goal.goal_note"),
        )

    # === PUBLIC TOOLS ===

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed catalogs, units and time rules used by every write.

        Returns:
            dict: units, time_zone and utc_offset, the session_status, revision_status,
            session_focus_code, target_pace_reference_code, recovery_kind, change_reason_code,
            cancel_reason_code and event_kind catalogs, and the target_rpe_bands on the Borg
            CR-10 scale. No state is changed.
        """
        return {
            "units": {
                "distance": "km",
                "pace": "min_per_km",
                "rep_distance": "metres",
                "body_mass": "kg",
            },
            "time_zone": CLUB_TIME_ZONE,
            "utc_offset": CLUB_OFFSET,
            "session_status": SESSION_STATUSES,
            "revision_status": ["current", "superseded"],
            "session_focus_code": SESSION_FOCUS_CODES,
            "workout_type_code": SESSION_FOCUS_CODES,
            "target_pace_reference_code": PACE_REFERENCE_CODES,
            "recovery_kind": RECOVERY_KINDS,
            "change_reason_code": CHANGE_REASON_CODES,
            "cancel_reason_code": CANCEL_REASON_CODES,
            "target_rpe_bands": [
                {"label": "easy", "low": 2, "high": 4},
                {"label": "steady", "low": 5, "high": 6},
                {"label": "threshold", "low": 7, "high": 7},
                {"label": "interval_10k_pace", "low": 8, "high": 8},
                {"label": "hard", "low": 9, "high": 9},
            ],
            "event_kind": EVENT_KIND_CODES,
        }

    @tool
    def get_coach_profile(self) -> dict:
        """Return the signed-in coach's reference and club context.

        Returns:
            dict: coach_reference (the value a GoalBoard share's shared_with_coach_reference
            must equal), display_name, club_name, time_zone and home_location.
        """
        return self.config.coach_profile.model_dump()

    @tool
    def record_shared_summary(
        self,
        share_reference: str,
        shared_with_coach_reference: str,
        summary_reference: str,
        version_number: int,
        member_reference: str,
        shared_at: DateTimeString,
        share_status: Literal["issued", "withdrawn"],
        summary_status: Literal["current", "superseded", "withdrawn"],
        summary: NestedPayload,
        goal: NestedPayload,
        share_note: Optional[str] = None,
        supersedes_summary_reference: Optional[str] = None,
    ) -> dict:
        """Mirror one GoalBoard summary share so a session can cite it.

        Args:
            share_reference: GoalBoard share identifier; sessions store it as
                planning_share_reference.
            shared_with_coach_reference: Coach the share is addressed to; must equal this desk's
                coach_reference.
            summary_reference: GoalBoard summary version family identifier.
            version_number: Version within that family, starting at 1.
            member_reference: Runner whose entries the summary covers.
            shared_at: ISO-8601 date-time GoalBoard issued the share, stored unchanged.
            share_status: issued or withdrawn; withdrawn makes the share unusable as a basis.
            summary_status: current, superseded or withdrawn as GoalBoard reports it.
            summary: Copied body with window_start, window_end, week_buckets, total_distance_km,
                session_count, distance_bearing_session_count, average_pace_min_per_km,
                average_pace_display, longest_run_km, sessions_by_workout_type,
                voided_entry_count, pinned_entries and runner_note.
            goal: Goal context with goal_reference, goal_version, goal_kind,
                target_event_reference, target_event_name, target_event_date,
                target_finish_time, target_finish_seconds, planned_weekly_distance_km,
                planned_sessions_per_week and goal_note.
            share_note: Runner's note attached to the share; null when none.
            supersedes_summary_reference: summary_reference this share replaces; null on a first
                share.

        Returns:
            dict: the mirrored share identity, share_status, summary_status, is_planning_basis,
            supersession links, the summary window, stale_sessions_flagged (sessions whose basis
            this intake retired) and received_at.
        """
        try:
            share_ref = _as_str(share_reference, "share_reference")
            coach_ref = _as_str(
                shared_with_coach_reference, "shared_with_coach_reference"
            )
            if coach_ref != self._coach_reference():
                raise _ToolError(
                    "SHARE_NOT_ADDRESSED_TO_COACH",
                    f"The share is addressed to '{coach_ref}', not to this desk's coach "
                    f"'{self._coach_reference()}'.",
                    "shared_with_coach_reference",
                )
            summary_ref = _as_str(summary_reference, "summary_reference")
            version = _as_int(version_number, "version_number")
            if version < 1:
                raise _ToolError(
                    "INVALID_ARGUMENT", "version_number must be at least 1.", "version_number"
                )
            member_ref = _as_str(member_reference, "member_reference")
            shared_at_text = _as_str(shared_at, "shared_at")
            _parse_instant(shared_at_text, "shared_at")
            if share_status not in ("issued", "withdrawn"):
                raise _ToolError(
                    "INVALID_CODE",
                    "share_status must be issued or withdrawn.",
                    "share_status",
                )
            if summary_status not in ("current", "superseded", "withdrawn"):
                raise _ToolError(
                    "INVALID_CODE",
                    "summary_status must be current, superseded or withdrawn.",
                    "summary_status",
                )
            note = _opt_str(share_note, "share_note")
            supersedes = _opt_str(
                supersedes_summary_reference, "supersedes_summary_reference"
            )
            body = self._summary_body(summary)
            goal_ctx = self._goal_context(goal)

            existing = self.config.shares.get(share_ref)
            if existing is not None and (
                existing.summary_reference != summary_ref or existing.version_number != version
            ):
                raise _ToolError(
                    "SHARE_ALREADY_RECORDED",
                    f"Share '{share_ref}' is already mirrored for summary '{existing.summary_reference}' "
                    f"version {existing.version_number}; a different identity cannot reuse it.",
                    "share_reference",
                )
            for other in self.config.shares.values():
                if (
                    other.share_reference != share_ref
                    and other.summary_reference == summary_ref
                    and other.version_number > version
                ):
                    raise _ToolError(
                        "SUMMARY_VERSION_OUT_OF_ORDER",
                        f"Version {version} of summary '{summary_ref}' is older than mirrored "
                        f"version {other.version_number}; record the newer version instead.",
                        "version_number",
                    )

            record = SharedSummaryMirror(
                share_reference=share_ref,
                summary_reference=summary_ref,
                version_number=version,
                member_reference=member_ref,
                shared_with_coach_reference=coach_ref,
                shared_at=shared_at_text,
                share_note=note,
                share_status=share_status,
                summary_status=summary_status,
                supersedes_summary_reference=supersedes,
                superseded_by_summary_reference=None,
                window_start=body.window_start,
                window_end=body.window_end,
                week_buckets=body.week_buckets,
                total_distance_km=body.total_distance_km,
                session_count=body.session_count,
                distance_bearing_session_count=body.distance_bearing_session_count,
                average_pace_min_per_km=body.average_pace_min_per_km,
                average_pace_display=body.average_pace_display,
                longest_run_km=body.longest_run_km,
                sessions_by_workout_type=body.sessions_by_workout_type,
                voided_entry_count=body.voided_entry_count,
                pinned_entries=body.pinned_entries,
                runner_note=body.runner_note,
                goal_reference=goal_ctx.goal_reference,
                goal_version=goal_ctx.goal_version,
                goal_kind=goal_ctx.goal_kind,
                target_event_reference=goal_ctx.target_event_reference,
                target_event_name=goal_ctx.target_event_name,
                target_event_date=goal_ctx.target_event_date,
                target_finish_time=goal_ctx.target_finish_time,
                target_finish_seconds=goal_ctx.target_finish_seconds,
                planned_weekly_distance_km=goal_ctx.planned_weekly_distance_km,
                planned_sessions_per_week=goal_ctx.planned_sessions_per_week,
                goal_note=goal_ctx.goal_note,
                received_at=self._now(),
            )

            retired: List[SharedSummaryMirror] = []
            if supersedes:
                for other in self.config.shares.values():
                    if (
                        other.share_reference != share_ref
                        and other.summary_reference == supersedes
                    ):
                        retired.append(other)
            flagged: List[dict] = []
            new_shares = dict(self.config.shares)
            for other in retired:
                copy = other.model_copy(
                    update={
                        "summary_status": "superseded",
                        "superseded_by_summary_reference": summary_ref,
                    }
                )
                new_shares[other.share_reference] = copy
            new_shares[share_ref] = record

            retire_status: Optional[str] = None
            if record.share_status == "withdrawn" or record.summary_status == "withdrawn":
                retire_status = "stale_summary_withdrawn"
            elif record.summary_status == "superseded":
                retire_status = "stale_summary_superseded"

            new_sessions = dict(self.config.sessions)
            for session in self.config.sessions.values():
                revision = self._current_revision(session)
                stale_for = None
                if retire_status and revision.planning_share_reference == share_ref:
                    stale_for = retire_status
                elif retired and revision.planning_summary_reference == supersedes:
                    stale_for = "stale_summary_superseded"
                if stale_for:
                    new_sessions[session.session_reference] = session.model_copy(
                        update={"planning_basis_status": stale_for}
                    )
                    flagged.append(
                        {
                            "session_reference": session.session_reference,
                            "planning_basis_status": stale_for,
                        }
                    )

            self.config.shares = new_shares
            self.config.sessions = new_sessions
            self._append_event(
                "share_withdrawn" if record.share_status == "withdrawn" else "share_recorded",
                note=(
                    f"Mirrored share {share_ref} of summary {summary_ref} version {version}"
                    + (f" superseding {supersedes}" if supersedes else "")
                ),
                reason_code=None,
                changed_fields=["shares"],
            )
            return {
                "share_reference": record.share_reference,
                "summary_reference": record.summary_reference,
                "version_number": record.version_number,
                "member_reference": record.member_reference,
                "shared_with_coach_reference": record.shared_with_coach_reference,
                "share_status": record.share_status,
                "summary_status": record.summary_status,
                "is_planning_basis": self._is_planning_basis(record),
                "supersedes_summary_reference": record.supersedes_summary_reference,
                "superseded_by_summary_reference": record.superseded_by_summary_reference,
                "window_start": record.window_start,
                "window_end": record.window_end,
                "stale_sessions_flagged": flagged,
                "received_at": record.received_at,
            }
        except _ToolError as error:
            return error.payload()

    @tool
    def get_shared_summary(
        self,
        share_reference: Optional[str] = None,
        summary_reference: Optional[str] = None,
        version_number: Optional[int] = None,
    ) -> dict:
        """Read one mirrored share, including its comparison against the goal plan.

        Args:
            share_reference: Share to read; supply this, or summary_reference with
                version_number.
            summary_reference: Summary family to read when share_reference is omitted.
            version_number: Version to read with summary_reference.

        Returns:
            dict: the mirrored share with its window metrics, week_buckets, workout-type counts,
            pinned_entries, runner note, goal plan attributes, a comparison block (average weekly
            distance and sessions versus the plan, interval_session_count),
            is_planning_basis and cited_by_sessions.
        """
        try:
            share: Optional[SharedSummaryMirror] = None
            if share_reference is not None:
                share = self._require_share(_as_str(share_reference, "share_reference"))
            elif summary_reference is not None and version_number is not None:
                summary_ref = _as_str(summary_reference, "summary_reference")
                version = _as_int(version_number, "version_number")
                for row in self.config.shares.values():
                    if row.summary_reference == summary_ref and row.version_number == version:
                        share = row
                        break
                if share is None:
                    raise _ToolError(
                        "SUMMARY_NOT_FOUND",
                        f"No mirrored share holds summary '{summary_ref}' version {version}.",
                        "summary_reference",
                    )
            else:
                raise _ToolError(
                    "INVALID_ARGUMENT",
                    "Supply share_reference, or summary_reference together with version_number.",
                    "share_reference",
                )
            return self._share_view(share)
        except _ToolError as error:
            return error.payload()

    @tool
    def list_shared_summaries(
        self,
        member_reference: Optional[str] = None,
        window_start: Optional[str] = None,
        window_end: Optional[str] = None,
        summary_status: Optional[Literal["current", "superseded", "withdrawn"]] = None,
        only_planning_basis: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List mirrored shares, newest first, so a planning basis can be chosen.

        Args:
            member_reference: Restrict to one runner's shares.
            window_start: Only shares whose summary window starts on or after this date
                (YYYY-MM-DD).
            window_end: Only shares whose summary window ends on or before this date (YYYY-MM-DD).
            summary_status: current, superseded or withdrawn.
            only_planning_basis: When true, keep only shares that are issued and current.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-50; default 20.

        Returns:
            dict: items of share rows (identity, member, window, total_distance_km,
            session_count, share_status, summary_status, is_planning_basis, received_at) with
            total, page and page_size.
        """
        try:
            start = None if window_start is None else _parse_local_date(window_start, "window_start")
            end = None if window_end is None else _parse_local_date(window_end, "window_end")
            if start and end and start > end:
                raise _ToolError(
                    "INVALID_FILTER",
                    "window_start must be on or before window_end.",
                    "window_start",
                )
            member = _opt_str(member_reference, "member_reference")
            flag = _as_bool(only_planning_basis, "only_planning_basis")
            if summary_status is not None and summary_status not in (
                "current",
                "superseded",
                "withdrawn",
            ):
                raise _ToolError(
                    "INVALID_FILTER",
                    "summary_status must be current, superseded or withdrawn.",
                    "summary_status",
                )
            rows = []
            for share in self.config.shares.values():
                if member is not None and share.member_reference != member:
                    continue
                if start is not None and date.fromisoformat(share.window_start) < start:
                    continue
                if end is not None and date.fromisoformat(share.window_end) > end:
                    continue
                if summary_status is not None and share.summary_status != summary_status:
                    continue
                if flag and not self._is_planning_basis(share):
                    continue
                rows.append(share)
            rows.sort(key=lambda row: (row.received_at, row.share_reference), reverse=True)
            paged, page_no, size = self._page(rows, page, page_size, "page")
            return {
                "items": [
                    {
                        "share_reference": row.share_reference,
                        "summary_reference": row.summary_reference,
                        "version_number": row.version_number,
                        "member_reference": row.member_reference,
                        "window_start": row.window_start,
                        "window_end": row.window_end,
                        "total_distance_km": row.total_distance_km,
                        "session_count": row.session_count,
                        "share_status": row.share_status,
                        "summary_status": row.summary_status,
                        "is_planning_basis": self._is_planning_basis(row),
                        "received_at": row.received_at,
                    }
                    for row in paged
                ],
                "total": len(rows),
                "page": page_no,
                "page_size": size,
            }
        except _ToolError as error:
            return error.payload()

    @tool
    def record_event_reference(
        self,
        event_reference: str,
        revision_number: int,
        lifecycle_status: Literal["published", "cancelled"],
        event_kind: EventKindCode,
        title: str,
        local_date: str,
        start_local_time: str,
        start_at_utc: DateTimeString,
        utc_offset: str,
        venue_code: str,
        location_text: str,
        end_local_time: Optional[str] = None,
        session_focus: Optional[str] = None,
        distance_km: Optional[float] = None,
        registration_deadline_local: Optional[str] = None,
        public_notes: Optional[str] = None,
    ) -> dict:
        """Mirror one EventCalendar event revision, the sole schedule a session may cite.

        Args:
            event_reference: EventCalendar event identifier.
            revision_number: EventCalendar revision, starting at 1 and strictly increasing.
            lifecycle_status: published or cancelled.
            event_kind: club_session, time_trial or race.
            title: Event title as published.
            local_date: Local event date (YYYY-MM-DD).
            start_local_time: Local start time (HH:MM, America/New_York).
            start_at_utc: Start instant in UTC (ISO-8601); must equal local date and start time at
                utc_offset.
            utc_offset: Offset in force, e.g. -04:00.
            venue_code: EventCalendar venue code.
            location_text: Venue text exactly as published.
            end_local_time: Local end time (HH:MM); null when not published.
            session_focus: Organizer focus label; null when none.
            distance_km: Published distance in km for a time trial or race; null for a club session.
            registration_deadline_local: Local deadline as 'YYYY-MM-DD HH:MM'; null when none.
            public_notes: Organizer notes; null when none.

        Returns:
            dict: the mirrored revision with is_current, stale_sessions_flagged (sessions whose
            cited event revision this intake superseded or cancelled) and received_at.
        """
        try:
            reference = _as_str(event_reference, "event_reference")
            revision = _as_int(revision_number, "revision_number")
            if revision < 1:
                raise _ToolError(
                    "INVALID_ARGUMENT", "revision_number must be at least 1.", "revision_number"
                )
            if lifecycle_status not in ("published", "cancelled"):
                raise _ToolError(
                    "INVALID_CODE",
                    "lifecycle_status must be published or cancelled.",
                    "lifecycle_status",
                )
            kind = self._check_code(event_kind, EVENT_KIND_CODES, "event_kind")
            title_text = _as_str(title, "title")
            day = _parse_local_date(local_date, "local_date")
            start_clock = _parse_clock(start_local_time, "start_local_time")
            end_text = _opt_str(end_local_time, "end_local_time")
            if end_text is not None:
                _parse_clock(end_text, "end_local_time")
            start_utc_text = _as_str(start_at_utc, "start_at_utc")
            start_instant = _parse_instant(start_utc_text, "start_at_utc")
            offset = _parse_offset(utc_offset, "utc_offset")
            expected = datetime.combine(day, start_clock, tzinfo=offset)
            if _utc(expected) != _utc(start_instant):
                raise _ToolError(
                    "SCHEDULE_INCONSISTENT",
                    f"start_at_utc {start_utc_text} does not equal {day.isoformat()} "
                    f"{start_clock.strftime('%H:%M')} at offset {utc_offset} "
                    f"({_utc(expected).isoformat()}).",
                    "start_at_utc",
                )
            venue = _as_str(venue_code, "venue_code")
            location = _as_str(location_text, "location_text")
            focus = _opt_str(session_focus, "session_focus")
            distance = _opt_num(distance_km, "distance_km")
            if distance is not None:
                _check_places(distance, 3, "distance_km")
            deadline = _opt_str(registration_deadline_local, "registration_deadline_local")
            if not _deadline_local_ok(deadline):
                raise _ToolError(
                    "INVALID_DATE",
                    "registration_deadline_local must be 'YYYY-MM-DD HH:MM'.",
                    "registration_deadline_local",
                )
            notes = _opt_str(public_notes, "public_notes")

            mirrored = self._event_revisions(reference)
            if mirrored and revision <= mirrored[-1].revision_number:
                raise _ToolError(
                    "EVENT_REVISION_OUT_OF_ORDER",
                    f"Revision {revision} is not newer than mirrored revision "
                    f"{mirrored[-1].revision_number} of '{reference}'.",
                    "revision_number",
                )
            record = EventReferenceMirror(
                event_reference=reference,
                revision_number=revision,
                is_current=True,
                event_kind=kind,
                lifecycle_status=lifecycle_status,
                title=title_text,
                local_date=day.isoformat(),
                start_local_time=start_clock.strftime("%H:%M"),
                end_local_time=end_text,
                start_at_utc=start_utc_text,
                time_zone=CLUB_TIME_ZONE,
                utc_offset=utc_offset,
                venue_code=venue,
                location_text=location,
                session_focus=focus,
                distance_km=distance,
                registration_deadline_local=deadline,
                public_notes=notes,
                received_at=self._now(),
            )
            new_events = dict(self.config.event_revisions)
            for row in mirrored:
                new_events[self._event_key(reference, row.revision_number)] = row.model_copy(
                    update={"is_current": False}
                )
            new_events[self._event_key(reference, revision)] = record

            flagged: List[dict] = []
            new_sessions = dict(self.config.sessions)
            for session in self.config.sessions.values():
                if session.event_reference != reference:
                    continue
                current = self._current_revision(session)
                if lifecycle_status == "cancelled":
                    stale_for = "stale_event_cancelled"
                elif current.event_revision_number < revision:
                    stale_for = "stale_event_revised"
                else:
                    stale_for = None
                if stale_for:
                    new_sessions[session.session_reference] = session.model_copy(
                        update={"planning_basis_status": stale_for}
                    )
                    flagged.append(
                        {
                            "session_reference": session.session_reference,
                            "planning_basis_status": stale_for,
                        }
                    )
            self.config.event_revisions = new_events
            self.config.sessions = new_sessions
            self._append_event(
                "event_recorded",
                note=f"Mirrored {reference} revision {revision} ({lifecycle_status}).",
                changed_fields=["event_revisions"],
            )
            return {
                "event_reference": record.event_reference,
                "revision_number": record.revision_number,
                "is_current": record.is_current,
                "lifecycle_status": record.lifecycle_status,
                "event_kind": record.event_kind,
                "title": record.title,
                "local_date": record.local_date,
                "start_local_time": record.start_local_time,
                "end_local_time": record.end_local_time,
                "start_at_utc": record.start_at_utc,
                "time_zone": record.time_zone,
                "utc_offset": record.utc_offset,
                "venue_code": record.venue_code,
                "location_text": record.location_text,
                "session_focus": record.session_focus,
                "distance_km": record.distance_km,
                "registration_deadline_local": record.registration_deadline_local,
                "public_notes": record.public_notes,
                "stale_sessions_flagged": flagged,
                "received_at": record.received_at,
            }
        except _ToolError as error:
            return error.payload()

    @tool
    def get_event_reference(
        self, event_reference: str, revision_number: Optional[int] = None
    ) -> dict:
        """Resolve one event reference to its current mirrored revision.

        Args:
            event_reference: Event to resolve, from list_event_references.
            revision_number: Return this retained revision instead of the current one.

        Returns:
            dict: every mirrored field of the revision with is_current, revision_history and
            cited_by_sessions (session_reference, revision_number, planning_basis_status).
        """
        try:
            reference = _as_str(event_reference, "event_reference")
            rows = self._event_revisions(reference)
            if not rows:
                raise _ToolError(
                    "EVENT_NOT_FOUND",
                    f"No mirrored event matches '{reference}'.",
                    "event_reference",
                )
            if revision_number is None:
                row = rows[-1]
            else:
                wanted = _as_int(revision_number, "revision_number")
                matches = [item for item in rows if item.revision_number == wanted]
                if not matches:
                    raise _ToolError(
                        "EVENT_NOT_FOUND",
                        f"Event '{reference}' has no mirrored revision {wanted}.",
                        "revision_number",
                    )
                row = matches[0]
            data = row.model_dump()
            data["revision_history"] = [
                {
                    "revision_number": item.revision_number,
                    "lifecycle_status": item.lifecycle_status,
                    "local_date": item.local_date,
                    "start_local_time": item.start_local_time,
                    "received_at": item.received_at,
                }
                for item in rows
            ]
            cited = []
            for session in self.config.sessions.values():
                if session.event_reference != reference:
                    continue
                current = self._current_revision(session)
                cited.append(
                    {
                        "session_reference": session.session_reference,
                        "revision_number": current.event_revision_number,
                        "planning_basis_status": session.planning_basis_status,
                    }
                )
            data["cited_by_sessions"] = sorted(cited, key=lambda item: item["session_reference"])
            return data
        except _ToolError as error:
            return error.payload()

    @tool
    def list_event_references(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        event_kind: Optional[EventKindCode] = None,
        lifecycle_status: Optional[Literal["published", "cancelled"]] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List mirrored events (current revision only) sorted by local date and start time.

        Args:
            from_date: Only events on or after this local date (YYYY-MM-DD).
            to_date: Only events on or before this local date (YYYY-MM-DD).
            event_kind: club_session, time_trial or race.
            lifecycle_status: published or cancelled.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-50; default 20.

        Returns:
            dict: items of events with event_reference, kind, title, local date and start time,
            lifecycle_status, venue, location_text, distance_km, revision_number and the
            session_reference of the scheduled session for the event (null when the event has no
            scheduled session; cancelled sessions are found through list_sessions), plus total,
            page and page_size.
        """
        try:
            start = None if from_date is None else _parse_local_date(from_date, "from_date")
            end = None if to_date is None else _parse_local_date(to_date, "to_date")
            if start and end and start > end:
                raise _ToolError(
                    "INVALID_FILTER", "from_date must be on or before to_date.", "from_date"
                )
            if event_kind is not None:
                self._check_code(event_kind, EVENT_KIND_CODES, "event_kind")
            if lifecycle_status is not None and lifecycle_status not in (
                "published",
                "cancelled",
            ):
                raise _ToolError(
                    "INVALID_FILTER",
                    "lifecycle_status must be published or cancelled.",
                    "lifecycle_status",
                )
            rows = []
            for event in self.config.event_revisions.values():
                if not event.is_current:
                    continue
                if start and date.fromisoformat(event.local_date) < start:
                    continue
                if end and date.fromisoformat(event.local_date) > end:
                    continue
                if event_kind is not None and event.event_kind != event_kind:
                    continue
                if lifecycle_status is not None and event.lifecycle_status != lifecycle_status:
                    continue
                rows.append(event)
            rows.sort(key=lambda row: (row.local_date, row.start_local_time, row.event_reference))
            paged, page_no, size = self._page(rows, page, page_size, "page")
            items = []
            for event in paged:
                session = self._active_session_for_event(event.event_reference)
                items.append(
                    {
                        "event_reference": event.event_reference,
                        "event_kind": event.event_kind,
                        "title": event.title,
                        "local_date": event.local_date,
                        "start_local_time": event.start_local_time,
                        "lifecycle_status": event.lifecycle_status,
                        "venue_code": event.venue_code,
                        "location_text": event.location_text,
                        "distance_km": event.distance_km,
                        "revision_number": event.revision_number,
                        "session_reference": (
                            session.session_reference if session is not None else None
                        ),
                    }
                )
            return {
                "items": items,
                "total": len(rows),
                "page": page_no,
                "page_size": size,
            }
        except _ToolError as error:
            return error.payload()

    def _page(self, rows: List, page, page_size, field: str):
        page_no = _as_int(page, "page")
        size = _as_int(page_size, "page_size")
        if page_no < 1:
            raise _ToolError("INVALID_FILTER", "page must be at least 1.", "page")
        if size < 1 or size > 50:
            raise _ToolError("INVALID_FILTER", "page_size must be between 1 and 50.", "page_size")
        start = (page_no - 1) * size
        return rows[start : start + size], page_no, size

    def _draft_citation(
        self, share_reference: str, summary_reference, version_number, field: str
    ) -> SharedSummaryMirror:
        share = self._require_usable_share(_as_str(share_reference, field), field)
        summary_ref = _as_str(summary_reference, "planning_summary_reference")
        version = _as_int(version_number, "planning_summary_version")
        if share.summary_reference != summary_ref or share.version_number != version:
            raise _ToolError(
                "SUMMARY_VERSION_MISMATCH",
                f"Share '{share.share_reference}' names summary '{share.summary_reference}' "
                f"version {share.version_number}, not '{summary_ref}' version {version}.",
                "planning_summary_reference",
            )
        return share

    def _published_event(self, event_reference: str, field: str) -> EventReferenceMirror:
        reference = _as_str(event_reference, field)
        current = self._current_event(reference)
        if current is None:
            raise _ToolError(
                "EVENT_NOT_FOUND",
                f"No mirrored event matches '{reference}'.",
                field,
            )
        if current.lifecycle_status != "published":
            raise _ToolError(
                "EVENT_NOT_LIVE",
                f"Event '{reference}' is '{current.lifecycle_status}' in EventCalendar and cannot "
                f"carry a plan.",
                field,
            )
        return current

    def _workout_fields(
        self,
        session_focus_code,
        workout_type_code,
        workout_summary,
        target_pace_reference_code,
        target_rpe_low,
        target_rpe_high,
        intensity_note,
        rep_count=None,
        rep_distance_m=None,
        target_pace_min_per_km=None,
        recovery_kind=None,
        recovery_minutes=None,
        warmup_note=None,
        cooldown_note=None,
        session_distance_km=None,
        coach_note=None,
    ) -> dict:
        focus = self._check_code(session_focus_code, SESSION_FOCUS_CODES, "session_focus_code")
        workout = self._check_code(workout_type_code, SESSION_FOCUS_CODES, "workout_type_code")
        pace_code = self._check_code(
            target_pace_reference_code, PACE_REFERENCE_CODES, "target_pace_reference_code"
        )
        summary_text = _as_str(workout_summary, "workout_summary")
        intensity = _as_str(intensity_note, "intensity_note")
        reps = _opt_int(rep_count, "rep_count")
        rep_metres = _opt_int(rep_distance_m, "rep_distance_m")
        pace = _opt_num(target_pace_min_per_km, "target_pace_min_per_km")
        if pace is not None:
            _check_places(pace, 2, "target_pace_min_per_km")
        recovery_kind_value = (
            None
            if recovery_kind is None
            else self._check_code(recovery_kind, RECOVERY_KINDS, "recovery_kind")
        )
        recovery_value = _opt_num(recovery_minutes, "recovery_minutes")
        warmup = _opt_str(warmup_note, "warmup_note")
        cooldown = _opt_str(cooldown_note, "cooldown_note")
        distance = _opt_num(session_distance_km, "session_distance_km")
        if distance is not None:
            _check_places(distance, 3, "session_distance_km")
        note = _opt_str(coach_note, "coach_note")
        low = _as_int(target_rpe_low, "target_rpe_low")
        high = _as_int(target_rpe_high, "target_rpe_high")
        if low < 0 or low > 10 or high < 0 or high > 10:
            raise _ToolError(
                "INVALID_RPE_BAND",
                "target_rpe_low and target_rpe_high must sit on the 0-10 CR-10 scale.",
                "target_rpe_low",
            )
        self._validate_workout(
            focus,
            workout,
            reps,
            rep_metres,
            recovery_kind_value,
            recovery_value,
            pace,
            distance,
            low,
            high,
        )
        return {
            "session_focus_code": focus,
            "workout_type_code": workout,
            "rep_count": reps,
            "rep_distance_m": rep_metres,
            "target_pace_reference_code": pace_code,
            "target_pace_min_per_km": pace,
            "target_rpe_low": low,
            "target_rpe_high": high,
            "recovery_kind": recovery_kind_value,
            "recovery_minutes": recovery_value,
            "warmup_note": warmup,
            "cooldown_note": cooldown,
            "session_distance_km": distance,
            "workout_summary": summary_text,
            "intensity_note": intensity,
            "coach_note": note,
        }

    @tool
    def save_session_draft(
        self,
        event_reference: str,
        planning_share_reference: str,
        planning_summary_reference: str,
        planning_summary_version: int,
        session_focus_code: SessionFocusCode,
        workout_type_code: SessionFocusCode,
        workout_summary: str,
        target_pace_reference_code: PaceReferenceCode,
        target_rpe_low: int,
        target_rpe_high: int,
        intensity_note: str,
        change_reason_code: ChangeReasonCode,
        change_summary: str,
        rep_count: Optional[int] = None,
        rep_distance_m: Optional[int] = None,
        target_pace_min_per_km: Optional[float] = None,
        recovery_kind: Optional[RecoveryKind] = None,
        recovery_minutes: Optional[float] = None,
        warmup_note: Optional[str] = None,
        cooldown_note: Optional[str] = None,
        session_distance_km: Optional[float] = None,
        coach_note: Optional[str] = None,
    ) -> dict:
        """Stage an adjusted session plan against one share and one event revision.

        Args:
            event_reference: Event the session is planned for, from list_event_references.
            planning_share_reference: Share to cite, from get_shared_summary; it must be issued,
                current and addressed to this coach.
            planning_summary_reference: Summary reference the cited share names; must match it.
            planning_summary_version: Summary version the cited share names; must match it.
            session_focus_code: Focus code from get_reference_data.
            workout_type_code: Workout structure type from the same catalog.
            workout_summary: One-line description handed downstream, e.g.
                '6 x 800 m at 10K pace, 2 min jog recovery'.
            target_pace_reference_code: goal_10k_pace, threshold_pace, 5k_pace, easy_pace or
                effort_only.
            target_rpe_low: Lower Borg CR-10 bound, 0-10.
            target_rpe_high: Upper Borg CR-10 bound, 0-10, not below target_rpe_low.
            intensity_note: Intensity instruction, e.g. '10K pace, controlled not all out'.
            change_reason_code: Reason recorded with the publication.
            change_summary: One-line explanation recorded with the publication.
            rep_count: Repetitions, e.g. 6; required for track_interval and hill_repeats.
            rep_distance_m: Rep distance in whole metres, e.g. 800; required for interval work.
            target_pace_min_per_km: Explicit pace in min/km to 2 dp; null when by feel.
            recovery_kind: jog, walk, float or rest; required for interval work.
            recovery_minutes: Recovery minutes between reps; required for interval work.
            warmup_note: Warm-up instruction; null when none.
            cooldown_note: Cool-down instruction; null when none.
            session_distance_km: Planned total distance in km to 3 dp; null when not stated.
            coach_note: Logistics or guidance for the group; null when none.

        Returns:
            dict: the staged draft with its draft_id (no session_reference), citations,
            workout fields, created_at and updated_at.
        """
        try:
            share = self._draft_citation(
                planning_share_reference,
                planning_summary_reference,
                planning_summary_version,
                "planning_share_reference",
            )
            event = self._published_event(event_reference, "event_reference")
            workout = self._workout_fields(
                session_focus_code,
                workout_type_code,
                workout_summary,
                target_pace_reference_code,
                target_rpe_low,
                target_rpe_high,
                intensity_note,
                rep_count,
                rep_distance_m,
                target_pace_min_per_km,
                recovery_kind,
                recovery_minutes,
                warmup_note,
                cooldown_note,
                session_distance_km,
                coach_note,
            )
            reason = self._check_code(
                change_reason_code, CHANGE_REASON_CODES, "change_reason_code"
            )
            reason_text = _as_str(change_summary, "change_summary")
            draft_id = self._next_id("draft")
            draft = SessionDraft(
                draft_id=draft_id,
                event_reference=event.event_reference,
                event_revision_number=event.revision_number,
                planning_share_reference=share.share_reference,
                planning_summary_reference=share.summary_reference,
                planning_summary_version=share.version_number,
                planning_member_reference=share.member_reference,
                change_reason_code=reason,
                change_summary=reason_text,
                created_at=self._now(),
                updated_at=self._now(),
                **workout,
            )
            self.config.session_drafts[draft_id] = draft
            self._append_event(
                "draft_saved",
                note=f"Staged {draft_id} for {event.event_reference} citing {share.share_reference}.",
                draft_id=draft_id,
                changed_fields=["session_drafts"],
            )
            return draft.model_dump()
        except _ToolError as error:
            return error.payload()

    @tool
    def update_session_draft(
        self,
        draft_id: str,
        event_reference: Optional[str] = None,
        planning_share_reference: Optional[str] = None,
        session_focus_code: Optional[SessionFocusCode] = None,
        workout_type_code: Optional[SessionFocusCode] = None,
        workout_summary: Optional[str] = None,
        rep_count: Optional[int] = None,
        rep_distance_m: Optional[int] = None,
        target_pace_reference_code: Optional[PaceReferenceCode] = None,
        target_pace_min_per_km: Optional[float] = None,
        target_rpe_low: Optional[int] = None,
        target_rpe_high: Optional[int] = None,
        recovery_kind: Optional[RecoveryKind] = None,
        recovery_minutes: Optional[float] = None,
        warmup_note: Optional[str] = None,
        cooldown_note: Optional[str] = None,
        session_distance_km: Optional[float] = None,
        intensity_note: Optional[str] = None,
        coach_note: Optional[str] = None,
        change_reason_code: Optional[ChangeReasonCode] = None,
        change_summary: Optional[str] = None,
    ) -> dict:
        """Correct a staged draft that has not been published.

        Omitted fields keep their stored values. The draft's pinned event revision is refreshed to
        the event's current mirrored revision and every publication precondition is re-checked.

        Args:
            draft_id: Draft to correct, from save_session_draft or list_session_drafts.
            event_reference: Replacement event; must be a mirrored published event.
            planning_share_reference: Replacement share; summary reference, version and member
                reference are re-derived from it.
            session_focus_code: Replacement focus code.
            workout_type_code: Replacement workout type code.
            workout_summary: Replacement downstream one-liner.
            rep_count: Replacement repetition count.
            rep_distance_m: Replacement rep distance in metres.
            target_pace_reference_code: Replacement pace reference code.
            target_pace_min_per_km: Replacement pace in min/km to 2 dp.
            target_rpe_low: Replacement lower CR-10 bound.
            target_rpe_high: Replacement upper CR-10 bound.
            recovery_kind: Replacement recovery kind.
            recovery_minutes: Replacement recovery minutes.
            warmup_note: Replacement warm-up note.
            cooldown_note: Replacement cool-down note.
            session_distance_km: Replacement planned total distance in km.
            intensity_note: Replacement intensity instruction.
            coach_note: Replacement coach note.
            change_reason_code: Replacement reason code recorded at publication.
            change_summary: Replacement reason line.

        Returns:
            dict: the updated draft with changed_fields and updated_at.
        """
        try:
            key = _as_str(draft_id, "draft_id")
            draft = self.config.session_drafts.get(key)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND", f"No draft matches '{key}'.", "draft_id"
                )
            if draft.draft_status != "staged":
                raise _ToolError(
                    "DRAFT_ALREADY_PUBLISHED",
                    f"Draft '{key}' was already published as "
                    f"'{draft.published_session_reference}' and cannot be edited.",
                    "draft_id",
                )
            changed: List[str] = []
            updates: dict = {}
            share = None
            if planning_share_reference is not None:
                share = self._require_usable_share(
                    _as_str(planning_share_reference, "planning_share_reference"),
                    "planning_share_reference",
                )
                updates.update(
                    {
                        "planning_share_reference": share.share_reference,
                        "planning_summary_reference": share.summary_reference,
                        "planning_summary_version": share.version_number,
                        "planning_member_reference": share.member_reference,
                    }
                )
                changed.append("planning_share_reference")
            if event_reference is not None:
                event = self._published_event(event_reference, "event_reference")
                updates["event_reference"] = event.event_reference
                updates["event_revision_number"] = event.revision_number
                changed.append("event_reference")
            else:
                current_event = self._current_event(draft.event_reference)
                if current_event is not None:
                    updates["event_revision_number"] = current_event.revision_number

            simple = {
                "session_focus_code": session_focus_code,
                "workout_type_code": workout_type_code,
                "workout_summary": workout_summary,
                "target_pace_reference_code": target_pace_reference_code,
                "change_reason_code": change_reason_code,
                "change_summary": change_summary,
            }
            for name, value in simple.items():
                if value is not None:
                    updates[name] = value
                    changed.append(name)
            optional_fields = {
                "rep_count": rep_count,
                "rep_distance_m": rep_distance_m,
                "target_pace_min_per_km": target_pace_min_per_km,
                "target_rpe_low": target_rpe_low,
                "target_rpe_high": target_rpe_high,
                "recovery_kind": recovery_kind,
                "recovery_minutes": recovery_minutes,
                "warmup_note": warmup_note,
                "cooldown_note": cooldown_note,
                "session_distance_km": session_distance_km,
                "intensity_note": intensity_note,
                "coach_note": coach_note,
            }
            for name, value in optional_fields.items():
                if value is not None:
                    updates[name] = value
                    changed.append(name)

            merged = draft.model_dump()
            merged.update(updates)
            workout = self._workout_fields(
                merged["session_focus_code"],
                merged["workout_type_code"],
                merged["workout_summary"],
                merged["target_pace_reference_code"],
                merged["target_rpe_low"],
                merged["target_rpe_high"],
                merged["intensity_note"],
                merged["rep_count"],
                merged["rep_distance_m"],
                merged["target_pace_min_per_km"],
                merged["recovery_kind"],
                merged["recovery_minutes"],
                merged["warmup_note"],
                merged["cooldown_note"],
                merged["session_distance_km"],
                merged["coach_note"],
            )
            merged.update(workout)
            merged["change_reason_code"] = self._check_code(
                merged["change_reason_code"], CHANGE_REASON_CODES, "change_reason_code"
            )
            merged["change_summary"] = _as_str(
                merged["change_summary"], "change_summary"
            )
            merged["updated_at"] = self._now()
            candidate = SessionDraft(**merged)
            self.config.session_drafts[key] = candidate
            self._append_event(
                "draft_updated",
                note=f"Updated draft {key}.",
                draft_id=key,
                changed_fields=changed,
            )
            data = candidate.model_dump()
            data["changed_fields"] = changed
            return data
        except _ToolError as error:
            return error.payload()

    @tool
    def publish_session(self, draft_id: str) -> dict:
        """Publish a staged draft as revision 1 and mint its session reference.

        The schedule is copied from the draft's cited EventCalendar revision; no date, time or
        location is accepted from the caller. An event that already carries a scheduled session
        is refused with SESSION_EXISTS so the adjustment is a revision of that session; an event
        whose only session was cancelled keeps its cancelled record and may carry a fresh
        session reference.

        Args:
            draft_id: Staged draft to publish, from save_session_draft or list_session_drafts.

        Returns:
            dict: the session with session_reference, current_revision_number, session_status,
            planning_basis_status, derived schedule, citations and a handoff block carrying the
            fields ReminderDesk consumes.
        """
        try:
            key = _as_str(draft_id, "draft_id")
            draft = self.config.session_drafts.get(key)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND", f"No draft matches '{key}'.", "draft_id"
                )
            if draft.draft_status != "staged":
                raise _ToolError(
                    "DRAFT_ALREADY_PUBLISHED",
                    f"Draft '{key}' was already published as "
                    f"'{draft.published_session_reference}'.",
                    "draft_id",
                )
            share = self._require_usable_share(
                draft.planning_share_reference, "planning_share_reference"
            )
            event = self._published_event(draft.event_reference, "event_reference")
            if event.revision_number != draft.event_revision_number:
                raise _ToolError(
                    "EVENT_REVISION_STALE",
                    f"Draft '{key}' is pinned to {draft.event_reference} revision "
                    f"{draft.event_revision_number} but revision {event.revision_number} is "
                    f"current; update the draft first.",
                    "draft_id",
                )
            scheduled = self._active_session_for_event(event.event_reference)
            if scheduled is not None:
                raise _ToolError(
                    "SESSION_EXISTS",
                    f"Session '{scheduled.session_reference}' is already scheduled for "
                    f"'{event.event_reference}'; revise it instead, or cancel it first if a "
                    f"fresh session is wanted.",
                    "draft_id",
                )
            start_instant = _utc(_parse_instant(event.start_at_utc, "start_at_utc"))
            if self._now_dt() >= start_instant:
                raise _ToolError(
                    "SESSION_STARTED",
                    f"{event.event_reference} starts at {event.start_at_utc}, which is not in the "
                    f"future; nothing can be published for it.",
                    "draft_id",
                )
            session_reference = self._next_id("session")
            now = self._now()
            session = CoachSession(
                session_reference=session_reference,
                event_reference=event.event_reference,
                coach_reference=self._coach_reference(),
                planning_member_reference=share.member_reference,
                planning_share_reference=share.share_reference,
                planning_summary_reference=share.summary_reference,
                planning_summary_version=share.version_number,
                session_local_date=event.local_date,
                start_local_time=event.start_local_time,
                end_local_time=event.end_local_time,
                start_at_utc=event.start_at_utc,
                time_zone=event.time_zone,
                utc_offset=event.utc_offset,
                venue_code=event.venue_code,
                location_name=event.location_text,
                current_revision_number=1,
                session_status="scheduled",
                planning_basis_status="current",
                published_at=now,
            )
            revision = SessionRevision(
                session_reference=session_reference,
                revision_number=1,
                revision_status="current",
                supersedes_revision_number=None,
                superseded_by_revision_number=None,
                session_status="scheduled",
                session_focus_code=draft.session_focus_code,
                workout_type_code=draft.workout_type_code,
                rep_count=draft.rep_count,
                rep_distance_m=draft.rep_distance_m,
                target_pace_reference_code=draft.target_pace_reference_code,
                target_pace_min_per_km=draft.target_pace_min_per_km,
                target_rpe_low=draft.target_rpe_low,
                target_rpe_high=draft.target_rpe_high,
                recovery_kind=draft.recovery_kind,
                recovery_minutes=draft.recovery_minutes,
                warmup_note=draft.warmup_note,
                cooldown_note=draft.cooldown_note,
                session_distance_km=draft.session_distance_km,
                workout_summary=draft.workout_summary,
                intensity_note=draft.intensity_note,
                coach_note=draft.coach_note,
                planning_share_reference=share.share_reference,
                planning_summary_reference=share.summary_reference,
                planning_summary_version=share.version_number,
                planning_member_reference=share.member_reference,
                event_reference=event.event_reference,
                event_revision_number=event.revision_number,
                change_reason_code=draft.change_reason_code,
                change_summary=draft.change_summary,
                published_at=now,
            )
            self.config.sessions[session_reference] = session
            self.config.session_revisions[
                self._revision_key(session_reference, 1)
            ] = revision
            self.config.session_drafts[key] = draft.model_copy(
                update={
                    "draft_status": "published",
                    "published_session_reference": session_reference,
                    "updated_at": now,
                }
            )
            self._append_event(
                "session_published",
                note=(
                    f"Published revision 1 citing {share.share_reference} version "
                    f"{share.version_number} and {event.event_reference} revision "
                    f"{event.revision_number}."
                ),
                session_reference=session_reference,
                draft_id=key,
                revision_number=1,
                reason_code=draft.change_reason_code,
                changed_fields=["session_status", "current_revision_number"],
            )
            return self._session_view(session)
        except _ToolError as error:
            return error.payload()

    @tool
    def revise_session(
        self,
        session_reference: str,
        expected_revision_number: int,
        planning_share_reference: str,
        session_focus_code: SessionFocusCode,
        workout_type_code: SessionFocusCode,
        workout_summary: str,
        target_pace_reference_code: PaceReferenceCode,
        target_rpe_low: int,
        target_rpe_high: int,
        intensity_note: str,
        change_reason_code: ChangeReasonCode,
        change_summary: str,
        rep_count: Optional[int] = None,
        rep_distance_m: Optional[int] = None,
        target_pace_min_per_km: Optional[float] = None,
        recovery_kind: Optional[RecoveryKind] = None,
        recovery_minutes: Optional[float] = None,
        warmup_note: Optional[str] = None,
        cooldown_note: Optional[str] = None,
        session_distance_km: Optional[float] = None,
        coach_note: Optional[str] = None,
    ) -> dict:
        """Publish the next numbered revision of an existing session.

        The cited share must be issued, current and addressed to this coach, and the schedule is
        re-derived from the event's current mirrored revision.

        Args:
            session_reference: Session to revise, from list_sessions or get_session.
            expected_revision_number: The revision number the coach believes is current.
            planning_share_reference: Current share being cited; its summary reference, version
                and member reference are copied from the share.
            session_focus_code: Focus code for the new revision.
            workout_type_code: Workout type code for the new revision.
            workout_summary: New downstream one-liner.
            target_pace_reference_code: Pace reference code for the new revision.
            target_rpe_low: Lower CR-10 bound, 0-10.
            target_rpe_high: Upper CR-10 bound, 0-10, not below target_rpe_low.
            intensity_note: Intensity instruction for the new revision.
            change_reason_code: Reason code for the change.
            change_summary: One-line description of what changed and why.
            rep_count: Repetitions; required for track_interval and hill_repeats.
            rep_distance_m: Rep distance in metres; required for interval work.
            target_pace_min_per_km: Explicit pace in min/km to 2 dp; null when by feel.
            recovery_kind: jog, walk, float or rest; required for interval work.
            recovery_minutes: Recovery minutes between reps; required for interval work.
            warmup_note: Warm-up instruction; null when none.
            cooldown_note: Cool-down instruction; null when none.
            session_distance_km: Planned total distance in km to 3 dp; null when not stated.
            coach_note: Logistics or guidance note; null when none.

        Returns:
            dict: the session with current_revision_number, every revision, citations,
            planning_basis_status and the refreshed handoff block.
        """
        try:
            reference = _as_str(session_reference, "session_reference")
            session = self.config.sessions.get(reference)
            if session is None:
                raise _ToolError(
                    "SESSION_NOT_FOUND",
                    f"No session matches '{reference}'.",
                    "session_reference",
                )
            expected = _as_int(expected_revision_number, "expected_revision_number")
            if expected != session.current_revision_number:
                raise _ToolError(
                    "REVISION_CONFLICT",
                    f"Session '{reference}' is at revision {session.current_revision_number}, not "
                    f"{expected}; read the session again before revising.",
                    "expected_revision_number",
                )
            if session.session_status == "cancelled":
                raise _ToolError(
                    "SESSION_CANCELLED",
                    f"Session '{reference}' is cancelled; its revisions stay readable but it "
                    f"cannot be revised.",
                    "session_reference",
                )
            share = self._require_usable_share(
                planning_share_reference, "planning_share_reference"
            )
            event = self._current_event(session.event_reference)
            if event is None or event.lifecycle_status != "published":
                raise _ToolError(
                    "EVENT_NOT_LIVE",
                    f"Event '{session.event_reference}' is no longer published in EventCalendar; "
                    f"cancel the session instead of revising it.",
                    "session_reference",
                )
            now_dt = self._now_dt()
            if now_dt >= _utc(_parse_instant(session.start_at_utc, "start_at_utc")) or now_dt >= _utc(
                _parse_instant(event.start_at_utc, "start_at_utc")
            ):
                raise _ToolError(
                    "SESSION_STARTED",
                    f"Session '{reference}' has reached its start time; the last published "
                    f"revision stands.",
                    "session_reference",
                )
            workout = self._workout_fields(
                session_focus_code,
                workout_type_code,
                workout_summary,
                target_pace_reference_code,
                target_rpe_low,
                target_rpe_high,
                intensity_note,
                rep_count,
                rep_distance_m,
                target_pace_min_per_km,
                recovery_kind,
                recovery_minutes,
                warmup_note,
                cooldown_note,
                session_distance_km,
                coach_note,
            )
            reason = self._check_code(
                change_reason_code, CHANGE_REASON_CODES, "change_reason_code"
            )
            reason_text = _as_str(change_summary, "change_summary")
            previous = self._current_revision(session)
            new_number = session.current_revision_number + 1
            now = self._now()
            revision = SessionRevision(
                session_reference=reference,
                revision_number=new_number,
                revision_status="current",
                supersedes_revision_number=previous.revision_number,
                superseded_by_revision_number=None,
                session_status="scheduled",
                planning_share_reference=share.share_reference,
                planning_summary_reference=share.summary_reference,
                planning_summary_version=share.version_number,
                planning_member_reference=share.member_reference,
                event_reference=event.event_reference,
                event_revision_number=event.revision_number,
                change_reason_code=reason,
                change_summary=reason_text,
                published_at=now,
                **workout,
            )
            changed = [
                name
                for name, value in workout.items()
                if getattr(previous, name) != value
            ]
            for name in (
                "planning_share_reference",
                "planning_summary_version",
                "event_revision_number",
            ):
                if getattr(previous, name) != getattr(revision, name):
                    changed.append(name)
            self.config.session_revisions[
                self._revision_key(reference, previous.revision_number)
            ] = previous.model_copy(
                update={
                    "revision_status": "superseded",
                    "superseded_by_revision_number": new_number,
                }
            )
            self.config.session_revisions[self._revision_key(reference, new_number)] = revision
            updated_session = session.model_copy(
                update={
                    "planning_member_reference": share.member_reference,
                    "planning_share_reference": share.share_reference,
                    "planning_summary_reference": share.summary_reference,
                    "planning_summary_version": share.version_number,
                    "session_local_date": event.local_date,
                    "start_local_time": event.start_local_time,
                    "end_local_time": event.end_local_time,
                    "start_at_utc": event.start_at_utc,
                    "time_zone": event.time_zone,
                    "utc_offset": event.utc_offset,
                    "venue_code": event.venue_code,
                    "location_name": event.location_text,
                    "current_revision_number": new_number,
                    "planning_basis_status": "current",
                    "published_at": now,
                }
            )
            self.config.sessions[reference] = updated_session
            self._append_event(
                "session_revised",
                note=(
                    f"Revision {new_number} cites {share.share_reference} version "
                    f"{share.version_number} and {event.event_reference} revision "
                    f"{event.revision_number}."
                ),
                session_reference=reference,
                revision_number=new_number,
                reason_code=reason,
                changed_fields=changed,
            )
            return self._session_view(updated_session)
        except _ToolError as error:
            return error.payload()

    @tool
    def cancel_session(
        self,
        session_reference: str,
        expected_revision_number: int,
        cancel_reason_code: CancelReasonCode,
        cancel_note: str,
    ) -> dict:
        """Cancel a session before its start instant, keeping its workout text and reference.

        Args:
            session_reference: Session to cancel.
            expected_revision_number: The revision number the coach believes is current.
            cancel_reason_code: event_cancelled, weather, venue_unavailable, low_takeup,
                coach_unavailable or wrong_event_cited.
            cancel_note: Coach explanation recorded with the cancellation.

        Returns:
            dict: the session with a new cancellation revision, session_status cancelled,
            cancelled_at, the cancel reason and a handoff block reporting session_status
            cancelled. The cancelled record and its revisions stay readable, and a fresh session
            may later be published for the same event.
        """
        try:
            reference = _as_str(session_reference, "session_reference")
            session = self.config.sessions.get(reference)
            if session is None:
                raise _ToolError(
                    "SESSION_NOT_FOUND",
                    f"No session matches '{reference}'.",
                    "session_reference",
                )
            expected = _as_int(expected_revision_number, "expected_revision_number")
            if expected != session.current_revision_number:
                raise _ToolError(
                    "REVISION_CONFLICT",
                    f"Session '{reference}' is at revision {session.current_revision_number}, not "
                    f"{expected}; read the session again before cancelling.",
                    "expected_revision_number",
                )
            if session.session_status == "cancelled":
                raise _ToolError(
                    "SESSION_ALREADY_CANCELLED",
                    f"Session '{reference}' was already cancelled at "
                    f"{session.cancelled_at}.",
                    "session_reference",
                )
            reason = self._check_code(
                cancel_reason_code, CANCEL_REASON_CODES, "cancel_reason_code"
            )
            note = _as_str(cancel_note, "cancel_note")
            if self._now_dt() >= _utc(_parse_instant(session.start_at_utc, "start_at_utc")):
                raise _ToolError(
                    "SESSION_STARTED",
                    f"Session '{reference}' has reached its start time; the last published "
                    f"revision stands.",
                    "session_reference",
                )
            previous = self._current_revision(session)
            new_number = session.current_revision_number + 1
            now = self._now()
            revision = SessionRevision(
                session_reference=reference,
                revision_number=new_number,
                revision_status="current",
                supersedes_revision_number=previous.revision_number,
                superseded_by_revision_number=None,
                session_status="cancelled",
                session_focus_code=previous.session_focus_code,
                workout_type_code=previous.workout_type_code,
                rep_count=previous.rep_count,
                rep_distance_m=previous.rep_distance_m,
                target_pace_reference_code=previous.target_pace_reference_code,
                target_pace_min_per_km=previous.target_pace_min_per_km,
                target_rpe_low=previous.target_rpe_low,
                target_rpe_high=previous.target_rpe_high,
                recovery_kind=previous.recovery_kind,
                recovery_minutes=previous.recovery_minutes,
                warmup_note=previous.warmup_note,
                cooldown_note=previous.cooldown_note,
                session_distance_km=previous.session_distance_km,
                workout_summary=previous.workout_summary,
                intensity_note=previous.intensity_note,
                coach_note=note,
                planning_share_reference=previous.planning_share_reference,
                planning_summary_reference=previous.planning_summary_reference,
                planning_summary_version=previous.planning_summary_version,
                planning_member_reference=previous.planning_member_reference,
                event_reference=previous.event_reference,
                event_revision_number=previous.event_revision_number,
                change_reason_code=None,
                change_summary=note,
                published_at=now,
            )
            self.config.session_revisions[
                self._revision_key(reference, previous.revision_number)
            ] = previous.model_copy(
                update={
                    "revision_status": "superseded",
                    "superseded_by_revision_number": new_number,
                }
            )
            self.config.session_revisions[self._revision_key(reference, new_number)] = revision
            updated_session = session.model_copy(
                update={
                    "current_revision_number": new_number,
                    "session_status": "cancelled",
                    "published_at": now,
                    "cancelled_at": now,
                    "cancel_reason_code": reason,
                    "cancel_note": note,
                }
            )
            self.config.sessions[reference] = updated_session
            self._append_event(
                "session_cancelled",
                note=note,
                session_reference=reference,
                revision_number=new_number,
                reason_code=reason,
                changed_fields=["session_status", "current_revision_number"],
            )
            return self._session_view(updated_session)
        except _ToolError as error:
            return error.payload()

    @tool
    def discard_session_draft(self, draft_id: str) -> dict:
        """Discard a staged draft so no session reference is ever consumed.

        Args:
            draft_id: Draft to discard, from save_session_draft or list_session_drafts.

        Returns:
            dict: draft_id, discarded true, and discarded_at.
        """
        try:
            key = _as_str(draft_id, "draft_id")
            draft = self.config.session_drafts.get(key)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND", f"No draft matches '{key}'.", "draft_id"
                )
            if draft.draft_status != "staged":
                raise _ToolError(
                    "DRAFT_ALREADY_PUBLISHED",
                    f"Draft '{key}' was already published as "
                    f"'{draft.published_session_reference}' and cannot be discarded.",
                    "draft_id",
                )
            del self.config.session_drafts[key]
            self._append_event(
                "draft_discarded",
                note=f"Discarded draft {key} before publication.",
                draft_id=key,
                changed_fields=["session_drafts"],
            )
            return {"draft_id": key, "discarded": True, "discarded_at": self._now()}
        except _ToolError as error:
            return error.payload()

    @tool
    def list_session_drafts(
        self,
        event_reference: Optional[str] = None,
        member_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List staged drafts, newest first, so a draft_id can be updated, published or discarded.

        Args:
            event_reference: Restrict to drafts for one event.
            member_reference: Restrict to drafts citing one runner's summary.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-50; default 20.

        Returns:
            dict: items of draft rows (draft_id, event_reference, citations, workout summary, rep
            count and distance, change reason, created_at, updated_at) with total, page and
            page_size.
        """
        try:
            event_ref = _opt_str(event_reference, "event_reference")
            member = _opt_str(member_reference, "member_reference")
            rows = [
                draft
                for draft in self.config.session_drafts.values()
                if (event_ref is None or draft.event_reference == event_ref)
                and (member is None or draft.planning_member_reference == member)
            ]
            rows.sort(key=lambda row: (row.created_at, row.draft_id), reverse=True)
            paged, page_no, size = self._page(rows, page, page_size, "page")
            return {
                "items": [
                    {
                        "draft_id": row.draft_id,
                        "event_reference": row.event_reference,
                        "event_revision_number": row.event_revision_number,
                        "planning_share_reference": row.planning_share_reference,
                        "planning_summary_version": row.planning_summary_version,
                        "planning_member_reference": row.planning_member_reference,
                        "workout_summary": row.workout_summary,
                        "rep_count": row.rep_count,
                        "rep_distance_m": row.rep_distance_m,
                        "change_reason_code": row.change_reason_code,
                        "created_at": row.created_at,
                        "updated_at": row.updated_at,
                    }
                    for row in paged
                ],
                "total": len(rows),
                "page": page_no,
                "page_size": size,
            }
        except _ToolError as error:
            return error.payload()

    @tool
    def get_session(self, session_reference: str) -> dict:
        """Read one session: current revision, revision history, citations and handoff.

        Args:
            session_reference: Session to read, from publish_session or list_sessions.

        Returns:
            dict: the session header with its event-derived schedule, current_revision_number,
            session_status, planning_basis_status, cancellation fields, the current_revision,
            every earlier revision with its supersession link, cited_summary_status,
            is_planning_basis and the handoff block ReminderDesk consumes.
        """
        try:
            reference = _as_str(session_reference, "session_reference")
            session = self.config.sessions.get(reference)
            if session is None:
                raise _ToolError(
                    "SESSION_NOT_FOUND",
                    f"No session matches '{reference}'.",
                    "session_reference",
                )
            return self._session_view(session)
        except _ToolError as error:
            return error.payload()

    @tool
    def list_sessions(
        self,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        session_status: Optional[Literal["scheduled", "cancelled"]] = None,
        event_reference: Optional[str] = None,
        member_reference: Optional[str] = None,
        stale_only: bool = False,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """List published sessions sorted by local date and start time.

        Args:
            from_date: Only sessions on or after this local date (YYYY-MM-DD).
            to_date: Only sessions on or before this local date (YYYY-MM-DD).
            session_status: scheduled or cancelled.
            event_reference: Only sessions for one event.
            member_reference: Only sessions planned from one runner's summary.
            stale_only: When true, keep only sessions whose planning basis is not current.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-50; default 20.

        Returns:
            dict: items of session rows (reference, event, local date and start time, location,
            current_revision_number, workout_summary, session_status, planning_basis_status,
            planning_member_reference, published_at) with total, page and page_size.
        """
        try:
            start = None if from_date is None else _parse_local_date(from_date, "from_date")
            end = None if to_date is None else _parse_local_date(to_date, "to_date")
            if start and end and start > end:
                raise _ToolError(
                    "INVALID_FILTER", "from_date must be on or before to_date.", "from_date"
                )
            if session_status is not None and session_status not in SESSION_STATUSES:
                raise _ToolError(
                    "INVALID_FILTER",
                    "session_status must be scheduled or cancelled.",
                    "session_status",
                )
            event_ref = _opt_str(event_reference, "event_reference")
            member = _opt_str(member_reference, "member_reference")
            flag = _as_bool(stale_only, "stale_only")
            rows = []
            for session in self.config.sessions.values():
                if start and date.fromisoformat(session.session_local_date) < start:
                    continue
                if end and date.fromisoformat(session.session_local_date) > end:
                    continue
                if session_status is not None and session.session_status != session_status:
                    continue
                if event_ref is not None and session.event_reference != event_ref:
                    continue
                if member is not None and session.planning_member_reference != member:
                    continue
                if flag and session.planning_basis_status == "current":
                    continue
                rows.append(session)
            rows.sort(
                key=lambda row: (
                    row.session_local_date,
                    row.start_local_time,
                    row.session_reference,
                )
            )
            paged, page_no, size = self._page(rows, page, page_size, "page")
            items = []
            for session in paged:
                current = self._current_revision(session)
                items.append(
                    {
                        "session_reference": session.session_reference,
                        "event_reference": session.event_reference,
                        "session_local_date": session.session_local_date,
                        "start_local_time": session.start_local_time,
                        "location_name": session.location_name,
                        "current_revision_number": session.current_revision_number,
                        "workout_summary": current.workout_summary,
                        "session_status": session.session_status,
                        "planning_basis_status": session.planning_basis_status,
                        "planning_member_reference": session.planning_member_reference,
                        "published_at": session.published_at,
                    }
                )
            return {
                "items": items,
                "total": len(rows),
                "page": page_no,
                "page_size": size,
            }
        except _ToolError as error:
            return error.payload()

    @tool
    def list_session_events(
        self,
        session_reference: Optional[str] = None,
        draft_id: Optional[str] = None,
        occurred_from: Optional[DateTimeString] = None,
        occurred_to: Optional[DateTimeString] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read the append-only audit of intake, draft, publication and revision events.

        Args:
            session_reference: Restrict to one session's history.
            draft_id: Restrict to one draft's history.
            occurred_from: Only events at or after this ISO-8601 instant.
            occurred_to: Only events at or before this ISO-8601 instant.
            page: 1-based page number; default 1.
            page_size: Rows per page, 1-50; default 20.

        Returns:
            dict: items of audit rows (event_kind, session_reference, draft_id, revision_number,
            occurred_at, reason_code, note, changed_fields) oldest first, with total, page and
            page_size.
        """
        try:
            reference = _opt_str(session_reference, "session_reference")
            draft_key = _opt_str(draft_id, "draft_id")
            lower = (
                None
                if occurred_from is None
                else _utc(_parse_instant(occurred_from, "occurred_from"))
            )
            upper = (
                None if occurred_to is None else _utc(_parse_instant(occurred_to, "occurred_to"))
            )
            if lower and upper and lower > upper:
                raise _ToolError(
                    "INVALID_FILTER",
                    "occurred_from must be on or before occurred_to.",
                    "occurred_from",
                )
            rows = []
            for event in self.config.session_events.values():
                if reference is not None and event.session_reference != reference:
                    continue
                if draft_key is not None and event.draft_id != draft_key:
                    continue
                moment = _utc(_parse_instant(event.occurred_at, "occurred_at"))
                if lower and moment < lower:
                    continue
                if upper and moment > upper:
                    continue
                rows.append(event)
            rows.sort(key=lambda row: (row.occurred_at, row.event_id))
            paged, page_no, size = self._page(rows, page, page_size, "page")
            return {
                "items": [
                    {
                        "event_kind": row.event_kind,
                        "session_reference": row.session_reference,
                        "draft_id": row.draft_id,
                        "revision_number": row.revision_number,
                        "occurred_at": row.occurred_at,
                        "reason_code": row.reason_code,
                        "note": row.note,
                        "changed_fields": row.changed_fields,
                    }
                    for row in paged
                ],
                "total": len(rows),
                "page": page_no,
                "page_size": size,
            }
        except _ToolError as error:
            return error.payload()


DATABASE_SCHEMA = [
    CoachProfile,
    WeekBucket,
    PinnedEntry,
    SummaryBody,
    GoalContext,
    SharedSummaryMirror,
    EventReferenceMirror,
    CoachSession,
    SessionRevision,
    SessionDraft,
    SessionEvent,
    CoachDeskState,
]

TOOL_CLASS = CoachDesk
