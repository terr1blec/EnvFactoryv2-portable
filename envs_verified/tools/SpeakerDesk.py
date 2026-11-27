"""SpeakerDesk — program coordinator's speaker-relations desk for the 2026 Watershed Practice Forum."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Closed catalogs and fixed engagement facts
# ---------------------------------------------------------------------------

DIETARY_CODES: List[str] = ["NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"]
ACCESSIBILITY_CODES: List[str] = ["NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER"]
MEETING_KINDS: List[str] = ["KEYNOTE", "ROUNDTABLE", "BRIEFING"]
PARTICIPANT_ROLES: List[str] = ["SPEAKER", "PANELIST", "INVITEE", "STAFF", "PRESS"]
CHANGE_REASON_CODES: List[str] = [
    "INITIAL_CONFIRMATION",
    "SPEAKER_REQUEST",
    "DIETARY_CHANGE",
    "ACCESSIBILITY_CHANGE",
    "ARRIVAL_CHANGE",
    "WINDOW_CHANGE",
    "CORRECTION_OF_ERROR",
]
REVISION_REASON_CODES: List[str] = [
    "SPEAKER_REQUEST",
    "DIETARY_CHANGE",
    "ACCESSIBILITY_CHANGE",
    "ARRIVAL_CHANGE",
    "WINDOW_CHANGE",
    "CORRECTION_OF_ERROR",
]
WITHDRAWAL_REASON_CODES: List[str] = ["SPEAKER_CANCELLED", "ENGAGEMENT_CANCELLED", "ISSUED_IN_ERROR"]
INVITATION_STATUSES: List[str] = ["INVITED", "ACCEPTED", "DECLINED"]
VISIT_STATUSES: List[str] = ["ACTIVE", "WITHDRAWN"]

ENGAGEMENT_NAME = "2026 Watershed Practice Forum"
VENUE_NAME = "Kettler Hall"
ENGAGEMENT_CITY = "Bloomington, Indiana, USA"
LOCAL_TIME_ZONE = "America/Indiana/Indianapolis"
UTC_OFFSET_HOURS = -4
LOCAL_OFFSET = timezone(timedelta(hours=UTC_OFFSET_HOURS))

FORUM_STARTS_ON = "2026-08-06"
FORUM_ENDS_ON = "2026-08-07"
KEYNOTE_START_LOCAL = "2026-08-07T09:00:00"
KEYNOTE_END_LOCAL = "2026-08-07T10:00:00"
ROUNDTABLE_START_LOCAL = "2026-08-07T12:30:00"
ROUNDTABLE_END_LOCAL = "2026-08-07T13:30:00"

ARRIVAL_FLOOR_LOCAL = "2026-08-05T00:00:00"
DEPARTURE_CEILING_LOCAL = "2026-08-09T00:00:00"

INITIAL_TIME = "2026-07-20T14:00:00+00:00"

LOCAL_FMT = "%Y-%m-%dT%H:%M:%S"


# ---------------------------------------------------------------------------
# Local parsing / formatting helpers
# ---------------------------------------------------------------------------


class DeskError(Exception):
    """Business refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _fail(code: str, message: str, field: str) -> dict:
    return DeskError(code, message, field).envelope()


def parse_local(value: str, field: str) -> datetime:
    """Parse a strict Bloomington-local date-time YYYY-MM-DDTHH:MM:SS."""
    if not isinstance(value, str):
        raise DeskError("INVALID_LOCAL_DATE_TIME", f"{field} must be a string of the form YYYY-MM-DDTHH:MM:SS", field)
    try:
        parsed = datetime.strptime(value, LOCAL_FMT)
    except ValueError:
        raise DeskError("INVALID_LOCAL_DATE_TIME", f"{field} must be YYYY-MM-DDTHH:MM:SS, got {value!r}", field)
    if parsed.strftime(LOCAL_FMT) != value:
        raise DeskError("INVALID_LOCAL_DATE_TIME", f"{field} must be YYYY-MM-DDTHH:MM:SS, got {value!r}", field)
    return parsed


def local_to_utc(value: str, field: str) -> str:
    parsed = parse_local(value, field)
    aware = parsed.replace(tzinfo=LOCAL_OFFSET)
    return aware.astimezone(timezone.utc).isoformat()


def parse_date(value: str, field: str) -> date:
    if not isinstance(value, str):
        raise DeskError("INVALID_DATE", f"{field} must be a YYYY-MM-DD date", field)
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise DeskError("INVALID_DATE", f"{field} must be YYYY-MM-DD, got {value!r}", field)
    if parsed.isoformat() != value:
        raise DeskError("INVALID_DATE", f"{field} must be YYYY-MM-DD, got {value!r}", field)
    return parsed


def utc_now_instant(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(timezone.utc)


def local_date_of_instant(value: str) -> str:
    return utc_now_instant(value).astimezone(LOCAL_OFFSET).date().isoformat()


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str):
        raise DeskError("INVALID_ARGUMENT", f"{field} must be a string", field)
    if value.strip() == "":
        raise DeskError("INVALID_ARGUMENT", f"{field} must not be blank", field)
    return value


def _require_code(value: str, allowed: List[str], field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise DeskError(
            "INVALID_" + field.upper(),
            f"{field} must be one of " + ", ".join(allowed),
            field,
        )
    return value


# ---------------------------------------------------------------------------
# Pydantic v2 state models
# ---------------------------------------------------------------------------


class Speaker(BaseModel):
    speaker_reference: str = Field(description="Local identifier SPK-0001.")
    full_name: str = Field(description="Display name exactly as recorded.")
    affiliation: str = Field(description="Home organisation.")
    home_city: str = Field(description="Origin city the travel coordinator books from.")
    home_time_zone: str = Field(description="IANA zone of the home city.")
    email: str = Field(description="Unique contact email.")
    phone: Optional[str] = Field(default=None, description="Contact phone as supplied.")
    created_at: str = Field(description="UTC instant the speaker record was created.")


class AcceptanceCorrection(BaseModel):
    corrected_at: str = Field(description="UTC instant of the correction.")
    correction_reason_code: str = Field(description="Coded reason for the correction.")
    correction_note: str = Field(description="Operator note describing the correction.")
    previous_responded_on: Optional[str] = Field(default=None)
    previous_dietary_code: Optional[str] = Field(default=None)
    previous_accessibility_code: Optional[str] = Field(default=None)
    previous_arrival_not_before_local: Optional[str] = Field(default=None)
    previous_arrival_not_after_local: Optional[str] = Field(default=None)
    previous_departure_not_before_local: Optional[str] = Field(default=None)
    previous_departure_not_after_local: Optional[str] = Field(default=None)


class Invitation(BaseModel):
    invitation_reference: str = Field(description="Local identifier INV-0001.")
    speaker_reference: str = Field(description="Speaker this invitation is for.")
    engagement_name: str = Field(default=ENGAGEMENT_NAME)
    invited_role: str = Field(default="SPEAKER")
    invited_meeting_kinds: List[str] = Field(default_factory=list)
    invitation_status: str = Field(default="INVITED")
    invited_on: str = Field(description="Local date the invitation was sent.")
    responded_on: Optional[str] = Field(default=None)
    response_note: Optional[str] = Field(default=None)
    time_zone: str = Field(default=LOCAL_TIME_ZONE)
    dietary_code: Optional[str] = Field(default=None)
    accessibility_code: Optional[str] = Field(default=None)
    arrival_not_before_local: Optional[str] = Field(default=None)
    arrival_not_before_at_utc: Optional[str] = Field(default=None)
    arrival_not_after_local: Optional[str] = Field(default=None)
    arrival_not_after_at_utc: Optional[str] = Field(default=None)
    departure_not_before_local: Optional[str] = Field(default=None)
    departure_not_before_at_utc: Optional[str] = Field(default=None)
    departure_not_after_local: Optional[str] = Field(default=None)
    departure_not_after_at_utc: Optional[str] = Field(default=None)
    visit_reference: Optional[str] = Field(default=None)
    acceptance_corrections: List[AcceptanceCorrection] = Field(default_factory=list)


class Visit(BaseModel):
    visit_reference: str = Field(description="Shared cited reference VIS-2026-0001.")
    invitation_reference: str = Field(description="Accepted invitation the visit was issued from.")
    speaker_reference: str = Field(description="Speaker the visit belongs to.")
    engagement_name: str = Field(default=ENGAGEMENT_NAME)
    visit_status: str = Field(default="ACTIVE")
    current_version_number: int = Field(default=1)
    issued_at: str = Field(description="UTC instant the reference was minted.")
    withdrawn_at: Optional[str] = Field(default=None)
    withdrawal_reason_code: Optional[str] = Field(default=None)
    withdrawal_note: Optional[str] = Field(default=None)


class VisitVersion(BaseModel):
    version_number: int = Field(description="1-based version number within the visit.")
    version_status: str = Field(default="CURRENT")
    supersedes_version_number: Optional[int] = Field(default=None)
    superseded_by_version_number: Optional[int] = Field(default=None)
    time_zone: str = Field(default=LOCAL_TIME_ZONE)
    arrival_not_before_local: str = Field(description="Local date-time the arrival window opens.")
    arrival_not_before_at_utc: str = Field(description="UTC instant of the arrival lower bound.")
    arrival_not_after_local: Optional[str] = Field(default=None)
    arrival_not_after_at_utc: Optional[str] = Field(default=None)
    departure_not_before_local: Optional[str] = Field(default=None)
    departure_not_before_at_utc: Optional[str] = Field(default=None)
    departure_not_after_local: str = Field(description="Local date-time the departure window closes.")
    departure_not_after_at_utc: str = Field(description="UTC instant of the departure upper bound.")
    dietary_code: str = Field(description="Dietary code recorded for the visit.")
    accessibility_code: str = Field(description="Accessibility code recorded for the visit.")
    meeting_kinds: List[str] = Field(default_factory=list)
    late_arrival_note: Optional[str] = Field(default=None)
    change_reason_code: str = Field(default="INITIAL_CONFIRMATION")
    change_summary: str = Field(description="Operator summary of what changed.")
    recorded_at: str = Field(description="UTC instant the version was written.")


class TravelBookingMirror(BaseModel):
    travel_booking_reference: str = Field(description="Cited reference supplied by TravelBook.")
    visit_reference: str = Field(description="Visit the booking is mirrored onto.")
    visit_version_number: int = Field(description="Visit version current when mirrored.")
    rail_description: str = Field(description="Rail segment exactly as reported by TravelBook.")
    booked_arrival_local: str = Field(description="Local date-time of the booked arrival.")
    booked_arrival_at_utc: str = Field(description="UTC instant of the booked arrival.")
    booked_departure_local: Optional[str] = Field(default=None)
    booked_departure_at_utc: Optional[str] = Field(default=None)
    lodging_name: str = Field(description="Hotel name as reported by TravelBook.")
    lodging_street_address: str = Field(description="Street address of the lodging.")
    lodging_check_in_date: str = Field(description="Local date of the first hotel night.")
    lodging_check_out_date: str = Field(description="Local date the guest checks out.")
    late_arrival_note: Optional[str] = Field(default=None)
    booking_status: str = Field(default="CURRENT")
    replaces_travel_booking_reference: Optional[str] = Field(default=None)
    received_at: str = Field(description="UTC instant the mirror row was recorded.")


class VisitEvent(BaseModel):
    event_reference: str = Field(description="Sequential identifier EVT-000001.")
    event_kind: str = Field(description="Kind of write that produced the event.")
    invitation_reference: str = Field(description="Invitation the event concerns.")
    visit_reference: Optional[str] = Field(default=None)
    version_number: Optional[int] = Field(default=None)
    occurred_at: str = Field(description="UTC instant of the write.")
    reason_code: Optional[str] = Field(default=None)
    note: Optional[str] = Field(default=None)
    changed_fields: List[str] = Field(default_factory=list)


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Environment clock, UTC ISO-8601.")
    speaker_seq: int = Field(default=0)
    invitation_seq: int = Field(default=0)
    visit_seq: int = Field(default=0)
    event_seq: int = Field(default=0)
    speakers: Dict[str, Speaker] = Field(default_factory=dict)
    invitations: Dict[str, Invitation] = Field(default_factory=dict)
    visits: Dict[str, Visit] = Field(default_factory=dict)
    visit_versions: Dict[str, List[VisitVersion]] = Field(default_factory=dict)
    travel_bookings: Dict[str, TravelBookingMirror] = Field(default_factory=dict)
    visit_events: Dict[str, VisitEvent] = Field(default_factory=dict)


DATABASE_SCHEMA = [
    Speaker,
    AcceptanceCorrection,
    Invitation,
    Visit,
    VisitVersion,
    TravelBookingMirror,
    VisitEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/speakers",
        "/invitations",
    ],
    "advance": [
        "/travel_bookings",
    ],
    "protected": [
        "/current_time",
        "/speaker_seq",
        "/invitation_seq",
        "/visit_seq",
        "/event_seq",
    ],
    "collections": {
        "/speakers": {"key": "speaker_reference", "counter": "/speaker_seq"},
        "/invitations": {"key": "invitation_reference", "counter": "/invitation_seq"},
        "/visits": {"key": "visit_reference", "counter": "/visit_seq"},
        "/travel_bookings": {"key": "travel_booking_reference"},
    },
}


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _opening_config() -> dict:
    return {
        "current_time": INITIAL_TIME,
        "speaker_seq": 1,
        "invitation_seq": 1,
        "visit_seq": 0,
        "event_seq": 2,
        "speakers": {
            "SPK-0001": {
                "speaker_reference": "SPK-0001",
                "full_name": "Dr. Lena Kowalski",
                "affiliation": "Midwestern Water Institute",
                "home_city": "Chicago",
                "home_time_zone": "America/Chicago",
                "email": "l.kowalski@mwi.example.org",
                "phone": "+1-312-555-0142",
                "created_at": "2026-06-10T15:00:00+00:00",
            }
        },
        "invitations": {
            "INV-0001": {
                "invitation_reference": "INV-0001",
                "speaker_reference": "SPK-0001",
                "engagement_name": ENGAGEMENT_NAME,
                "invited_role": "SPEAKER",
                "invited_meeting_kinds": ["KEYNOTE", "ROUNDTABLE"],
                "invitation_status": "ACCEPTED",
                "invited_on": "2026-06-15",
                "responded_on": "2026-06-22",
                "response_note": "Delighted to give the keynote; step-free stage access needed.",
                "time_zone": LOCAL_TIME_ZONE,
                "dietary_code": "VEGETARIAN",
                "accessibility_code": "STEP_FREE",
                "arrival_not_before_local": "2026-08-06T18:00:00",
                "arrival_not_before_at_utc": "2026-08-06T22:00:00+00:00",
                "arrival_not_after_local": None,
                "arrival_not_after_at_utc": None,
                "departure_not_before_local": None,
                "departure_not_before_at_utc": None,
                "departure_not_after_local": "2026-08-08T14:00:00",
                "departure_not_after_at_utc": "2026-08-08T18:00:00+00:00",
                "visit_reference": None,
                "acceptance_corrections": [],
            }
        },
        "visits": {},
        "visit_versions": {},
        "travel_bookings": {},
        "visit_events": {
            "EVT-000001": {
                "event_reference": "EVT-000001",
                "event_kind": "INVITATION_RECORDED",
                "invitation_reference": "INV-0001",
                "visit_reference": None,
                "version_number": None,
                "occurred_at": "2026-06-15T15:00:00+00:00",
                "reason_code": None,
                "note": None,
                "changed_fields": ["invited_role", "invited_meeting_kinds"],
            },
            "EVT-000002": {
                "event_reference": "EVT-000002",
                "event_kind": "RESPONSE_RECORDED",
                "invitation_reference": "INV-0001",
                "visit_reference": None,
                "version_number": None,
                "occurred_at": "2026-06-22T16:00:00+00:00",
                "reason_code": None,
                "note": "Delighted to give the keynote; step-free stage access needed.",
                "changed_fields": [
                    "invitation_status",
                    "responded_on",
                    "dietary_code",
                    "accessibility_code",
                    "arrival_not_before_local",
                    "departure_not_after_local",
                ],
            },
        },
    }


# ---------------------------------------------------------------------------
# Window validation
# ---------------------------------------------------------------------------


def validate_windows(
    arrival_not_before_local: Optional[str],
    arrival_not_after_local: Optional[str],
    departure_not_before_local: Optional[str],
    departure_not_after_local: Optional[str],
    require_arrival_lower: bool,
    require_departure_upper: bool,
) -> None:
    """Validate window bounds against the fixed program anchors (G7)."""
    keynote_start = datetime.strptime(KEYNOTE_START_LOCAL, LOCAL_FMT)
    roundtable_end = datetime.strptime(ROUNDTABLE_END_LOCAL, LOCAL_FMT)
    arrival_floor = datetime.strptime(ARRIVAL_FLOOR_LOCAL, LOCAL_FMT)
    departure_ceiling = datetime.strptime(DEPARTURE_CEILING_LOCAL, LOCAL_FMT)

    arr_low = (
        parse_local(arrival_not_before_local, "arrival_not_before_local")
        if arrival_not_before_local is not None
        else None
    )
    arr_high = (
        parse_local(arrival_not_after_local, "arrival_not_after_local")
        if arrival_not_after_local is not None
        else None
    )
    dep_low = (
        parse_local(departure_not_before_local, "departure_not_before_local")
        if departure_not_before_local is not None
        else None
    )
    dep_high = (
        parse_local(departure_not_after_local, "departure_not_after_local")
        if departure_not_after_local is not None
        else None
    )

    if require_arrival_lower and arr_low is None:
        raise DeskError(
            "MISSING_ACCEPTANCE_DETAILS",
            "arrival_not_before_local is required",
            "arrival_not_before_local",
        )
    if require_departure_upper and dep_high is None:
        raise DeskError(
            "MISSING_ACCEPTANCE_DETAILS",
            "departure_not_after_local is required",
            "departure_not_after_local",
        )

    if arr_low is not None and arr_low < arrival_floor:
        raise DeskError(
            "WINDOW_VIOLATES_PROGRAM",
            f"arrival_not_before_local {arrival_not_before_local} is before {ARRIVAL_FLOOR_LOCAL} local",
            "arrival_not_before_local",
        )
    if arr_low is not None and arr_low >= keynote_start:
        raise DeskError(
            "WINDOW_VIOLATES_PROGRAM",
            f"arrival_not_before_local {arrival_not_before_local} is not before the keynote start {KEYNOTE_START_LOCAL}",
            "arrival_not_before_local",
        )
    if arr_high is not None and arr_high >= keynote_start:
        raise DeskError(
            "WINDOW_VIOLATES_PROGRAM",
            f"arrival_not_after_local {arrival_not_after_local} is not strictly before the keynote start {KEYNOTE_START_LOCAL}",
            "arrival_not_after_local",
        )
    if arr_low is not None and arr_high is not None and arr_high <= arr_low:
        raise DeskError(
            "WINDOW_VIOLATES_PROGRAM",
            f"arrival_not_after_local {arrival_not_after_local} must be later than arrival_not_before_local {arrival_not_before_local}",
            "arrival_not_after_local",
        )

    if dep_high is not None:
        if dep_high <= roundtable_end:
            raise DeskError(
                "WINDOW_VIOLATES_PROGRAM",
                f"departure_not_after_local {departure_not_after_local} ends before the roundtable ends at {ROUNDTABLE_END_LOCAL}",
                "departure_not_after_local",
            )
        if dep_high > departure_ceiling:
            raise DeskError(
                "WINDOW_VIOLATES_PROGRAM",
                f"departure_not_after_local {departure_not_after_local} is later than {DEPARTURE_CEILING_LOCAL} local",
                "departure_not_after_local",
            )
    if dep_low is not None:
        if dep_low <= roundtable_end:
            raise DeskError(
                "WINDOW_VIOLATES_PROGRAM",
                f"departure_not_before_local {departure_not_before_local} is not after the roundtable end {ROUNDTABLE_END_LOCAL}",
                "departure_not_before_local",
            )
        if dep_high is not None and dep_low > dep_high:
            raise DeskError(
                "WINDOW_VIOLATES_PROGRAM",
                f"departure_not_before_local {departure_not_before_local} is after departure_not_after_local {departure_not_after_local}",
                "departure_not_before_local",
            )


def _utc_or_none(value: Optional[str], field: str) -> Optional[str]:
    return local_to_utc(value, field) if value is not None else None


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class SpeakerDesk:
    """Speaker-relations desk: invitations, acceptances, visit references and numbered versions."""

    def __init__(self, config: dict) -> None:
        if not config:
            self.config = MainModel(**_opening_config())
        else:
            self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _commit(self, candidate: MainModel) -> None:
        """Install a validated candidate state, never rolling a counter backwards."""
        candidate.speaker_seq = max(candidate.speaker_seq, self.config.speaker_seq)
        candidate.invitation_seq = max(candidate.invitation_seq, self.config.invitation_seq)
        candidate.visit_seq = max(candidate.visit_seq, self.config.visit_seq)
        candidate.event_seq = max(candidate.event_seq, self.config.event_seq)
        self.config = candidate

    # The allocators are pure: they return the reference and the counter value the
    # caller must install on the candidate state, so a refused request never moves
    # an identifier counter.

    def _next_speaker_reference(self) -> Tuple[str, int]:
        seq = self.config.speaker_seq
        while True:
            seq += 1
            ref = f"SPK-{seq:04d}"
            if ref not in self.config.speakers:
                return ref, seq

    def _next_invitation_reference(self) -> Tuple[str, int]:
        seq = self.config.invitation_seq
        while True:
            seq += 1
            ref = f"INV-{seq:04d}"
            if ref not in self.config.invitations:
                return ref, seq

    def _next_visit_reference(self) -> Tuple[str, int]:
        seq = self.config.visit_seq
        while True:
            seq += 1
            ref = f"VIS-2026-{seq:04d}"
            if ref not in self.config.visits:
                return ref, seq

    def _next_event_reference(self) -> Tuple[str, int]:
        seq = self.config.event_seq
        while True:
            seq += 1
            ref = f"EVT-{seq:06d}"
            if ref not in self.config.visit_events:
                return ref, seq

    def _speaker(self, reference: str) -> Speaker:
        speaker = self.config.speakers.get(reference)
        if speaker is None:
            raise DeskError("SPEAKER_NOT_FOUND", f"No speaker with reference {reference}", "speaker_reference")
        return speaker

    def _invitation(self, reference: str) -> Invitation:
        invitation = self.config.invitations.get(reference)
        if invitation is None:
            raise DeskError(
                "INVITATION_NOT_FOUND", f"No invitation with reference {reference}", "invitation_reference"
            )
        return invitation

    def _visit(self, reference: str) -> Visit:
        visit = self.config.visits.get(reference)
        if visit is None:
            raise DeskError("VISIT_NOT_FOUND", f"No visit with reference {reference}", "visit_reference")
        return visit

    def _versions(self, visit_reference: str) -> List[VisitVersion]:
        return self.config.visit_versions.get(visit_reference, [])

    def _current_version(self, visit: Visit) -> VisitVersion:
        for version in self._versions(visit.visit_reference):
            if version.version_number == visit.current_version_number:
                return version
        raise DeskError(
            "VISIT_NOT_FOUND",
            f"Visit {visit.visit_reference} has no version {visit.current_version_number}",
            "visit_reference",
        )

    def _mirrors(self, visit_reference: str) -> List[TravelBookingMirror]:
        rows = [row for row in self.config.travel_bookings.values() if row.visit_reference == visit_reference]
        rows.sort(key=lambda row: (row.received_at, row.travel_booking_reference))
        return rows

    def _events_for(
        self, invitation_reference: Optional[str], visit_reference: Optional[str]
    ) -> List[VisitEvent]:
        rows = [
            event
            for event in self.config.visit_events.values()
            if (invitation_reference is None or event.invitation_reference == invitation_reference)
            and (visit_reference is None or event.visit_reference == visit_reference)
        ]
        rows.sort(key=lambda event: event.event_reference)
        return rows

    def _blocking_visit(self, invitation_reference: str) -> Optional[Visit]:
        """The visit that still freezes an invitation's accepted facts, if any."""
        for visit in self.config.visits.values():
            if visit.invitation_reference != invitation_reference:
                continue
            if visit.visit_status == "ACTIVE":
                return visit
            if visit.withdrawal_reason_code != "ISSUED_IN_ERROR":
                return visit
        return None

    def _terminal_visit(self, invitation_reference: str) -> Optional[Visit]:
        """A visit withdrawn as cancelled ends all further issuance for its invitation."""
        for visit in self.config.visits.values():
            if visit.invitation_reference != invitation_reference:
                continue
            if visit.visit_status == "WITHDRAWN" and visit.withdrawal_reason_code in (
                "SPEAKER_CANCELLED",
                "ENGAGEMENT_CANCELLED",
            ):
                return visit
        return None

    def _issuance_blockers(self, invitation: Invitation) -> List[str]:
        blockers: List[str] = []
        if invitation.invitation_status == "DECLINED":
            blockers.append("NO_VISIT_POSSIBLE_FROM_DECLINED")
            return blockers
        if invitation.invitation_status != "ACCEPTED":
            blockers.append("INVITATION_NOT_ACCEPTED")
            return blockers
        if self._blocking_visit(invitation.invitation_reference) is not None:
            blockers.append("VISIT_ALREADY_ISSUED")
            return blockers
        if self._terminal_visit(invitation.invitation_reference) is not None:
            blockers.append("VISIT_WITHDRAWN")
            return blockers
        if invitation.dietary_code is None or invitation.accessibility_code is None:
            blockers.append("MISSING_CODES")
        if invitation.arrival_not_before_local is None or invitation.departure_not_after_local is None:
            blockers.append("MISSING_WINDOWS")
        if not blockers:
            try:
                validate_windows(
                    invitation.arrival_not_before_local,
                    invitation.arrival_not_after_local,
                    invitation.departure_not_before_local,
                    invitation.departure_not_after_local,
                    True,
                    True,
                )
            except DeskError:
                blockers.append("WINDOW_VIOLATES_PROGRAM")
        return blockers

    # -- serializers --------------------------------------------------------

    def _speaker_row(self, speaker: Speaker) -> dict:
        return {
            "speaker_reference": speaker.speaker_reference,
            "full_name": speaker.full_name,
            "affiliation": speaker.affiliation,
            "home_city": speaker.home_city,
            "home_time_zone": speaker.home_time_zone,
            "email": speaker.email,
            "phone": speaker.phone,
            "created_at": speaker.created_at,
        }

    def _correction_row(self, correction: AcceptanceCorrection) -> dict:
        row = {
            "corrected_at": correction.corrected_at,
            "correction_reason_code": correction.correction_reason_code,
            "correction_note": correction.correction_note,
        }
        for name in (
            "previous_responded_on",
            "previous_dietary_code",
            "previous_accessibility_code",
            "previous_arrival_not_before_local",
            "previous_arrival_not_after_local",
            "previous_departure_not_before_local",
            "previous_departure_not_after_local",
        ):
            value = getattr(correction, name)
            if value is not None:
                row[name] = value
        return row

    def _invitation_row(self, invitation: Invitation) -> dict:
        return {
            "invitation_reference": invitation.invitation_reference,
            "speaker_reference": invitation.speaker_reference,
            "engagement_name": invitation.engagement_name,
            "invited_role": invitation.invited_role,
            "invited_meeting_kinds": list(invitation.invited_meeting_kinds),
            "invitation_status": invitation.invitation_status,
            "invited_on": invitation.invited_on,
            "responded_on": invitation.responded_on,
            "response_note": invitation.response_note,
            "time_zone": invitation.time_zone,
            "dietary_code": invitation.dietary_code,
            "accessibility_code": invitation.accessibility_code,
            "arrival_not_before_local": invitation.arrival_not_before_local,
            "arrival_not_before_at_utc": invitation.arrival_not_before_at_utc,
            "arrival_not_after_local": invitation.arrival_not_after_local,
            "arrival_not_after_at_utc": invitation.arrival_not_after_at_utc,
            "departure_not_before_local": invitation.departure_not_before_local,
            "departure_not_before_at_utc": invitation.departure_not_before_at_utc,
            "departure_not_after_local": invitation.departure_not_after_local,
            "departure_not_after_at_utc": invitation.departure_not_after_at_utc,
            "visit_reference": invitation.visit_reference,
            "acceptance_corrections": [self._correction_row(c) for c in invitation.acceptance_corrections],
        }

    def _version_row(self, version: VisitVersion) -> dict:
        return {
            "version_number": version.version_number,
            "version_status": version.version_status,
            "supersedes_version_number": version.supersedes_version_number,
            "superseded_by_version_number": version.superseded_by_version_number,
            "time_zone": version.time_zone,
            "arrival_not_before_local": version.arrival_not_before_local,
            "arrival_not_before_at_utc": version.arrival_not_before_at_utc,
            "arrival_not_after_local": version.arrival_not_after_local,
            "arrival_not_after_at_utc": version.arrival_not_after_at_utc,
            "departure_not_before_local": version.departure_not_before_local,
            "departure_not_before_at_utc": version.departure_not_before_at_utc,
            "departure_not_after_local": version.departure_not_after_local,
            "departure_not_after_at_utc": version.departure_not_after_at_utc,
            "dietary_code": version.dietary_code,
            "accessibility_code": version.accessibility_code,
            "meeting_kinds": list(version.meeting_kinds),
            "late_arrival_note": version.late_arrival_note,
            "change_reason_code": version.change_reason_code,
            "change_summary": version.change_summary,
            "recorded_at": version.recorded_at,
        }

    def _mirror_row(self, row: TravelBookingMirror, version: Optional[VisitVersion]) -> dict:
        conflict = False
        if version is not None:
            arrival = row.booked_arrival_local
            if arrival < version.arrival_not_before_local:
                conflict = True
            if version.arrival_not_after_local is not None and arrival > version.arrival_not_after_local:
                conflict = True
            if row.booked_departure_local is not None:
                dep = row.booked_departure_local
                if version.departure_not_before_local is not None and dep < version.departure_not_before_local:
                    conflict = True
                if dep > version.departure_not_after_local:
                    conflict = True
        return {
            "travel_booking_reference": row.travel_booking_reference,
            "visit_reference": row.visit_reference,
            "visit_version_number": row.visit_version_number,
            "rail_description": row.rail_description,
            "booked_arrival_local": row.booked_arrival_local,
            "booked_arrival_at_utc": row.booked_arrival_at_utc,
            "booked_departure_local": row.booked_departure_local,
            "booked_departure_at_utc": row.booked_departure_at_utc,
            "lodging_name": row.lodging_name,
            "lodging_street_address": row.lodging_street_address,
            "lodging_check_in_date": row.lodging_check_in_date,
            "lodging_check_out_date": row.lodging_check_out_date,
            "late_arrival_note": row.late_arrival_note,
            "booking_status": row.booking_status,
            "replaces_travel_booking_reference": row.replaces_travel_booking_reference,
            "received_at": row.received_at,
            "window_conflict": conflict,
        }

    def _event_row(self, event: VisitEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "event_kind": event.event_kind,
            "invitation_reference": event.invitation_reference,
            "visit_reference": event.visit_reference,
            "version_number": event.version_number,
            "occurred_at": event.occurred_at,
            "reason_code": event.reason_code,
            "note": event.note,
            "changed_fields": list(event.changed_fields),
        }

    def _visit_detail(self, visit: Visit) -> dict:
        speaker = self.config.speakers.get(visit.speaker_reference)
        versions = self._versions(visit.visit_reference)
        current = self._current_version(visit)
        blockers: List[str] = []
        if visit.visit_status != "ACTIVE":
            blockers.append("VISIT_WITHDRAWN")
        return {
            "visit_reference": visit.visit_reference,
            "invitation_reference": visit.invitation_reference,
            "speaker_reference": visit.speaker_reference,
            "speaker_name": speaker.full_name if speaker else None,
            "engagement_name": visit.engagement_name,
            "visit_status": visit.visit_status,
            "current_version_number": visit.current_version_number,
            "issued_at": visit.issued_at,
            "withdrawn_at": visit.withdrawn_at,
            "withdrawal_reason_code": visit.withdrawal_reason_code,
            "withdrawal_note": visit.withdrawal_note,
            "current_version": self._version_row(current),
            "versions": [self._version_row(v) for v in versions],
            "travel_bookings": [self._mirror_row(row, current) for row in self._mirrors(visit.visit_reference)],
            "events": [
                self._event_row(e)
                for e in self._events_for(visit.invitation_reference, None)
                if e.visit_reference in (None, visit.visit_reference)
            ],
            "usage_check": {"citable": visit.visit_status == "ACTIVE", "blocking_reasons": blockers},
        }

    # -- tools: reference data and speakers ---------------------------------

    @tool
    def get_reference_data(self) -> dict:
        """Return the closed code sets, fixed engagement context and window-timing constraints.

        Use before any write so valid codes and window bounds are chosen rather than guessed.

        Returns:
            dict: The four shared closed catalogs, the local change and withdrawal reason codes,
            the engagement block with the Bloomington time zone and program anchors, the
            window timing constraints applied on every write, and the status vocabularies.
        """
        return {
            "dietary_codes": list(DIETARY_CODES),
            "accessibility_codes": list(ACCESSIBILITY_CODES),
            "meeting_kinds": list(MEETING_KINDS),
            "participant_roles": list(PARTICIPANT_ROLES),
            "change_reason_codes": list(CHANGE_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "engagement": {
                "name": ENGAGEMENT_NAME,
                "venue": VENUE_NAME,
                "city": ENGAGEMENT_CITY,
                "time_zone": LOCAL_TIME_ZONE,
                "utc_offset_hours": UTC_OFFSET_HOURS,
                "starts_on": FORUM_STARTS_ON,
                "ends_on": FORUM_ENDS_ON,
                "keynote": {"start_local": KEYNOTE_START_LOCAL, "end_local": KEYNOTE_END_LOCAL},
                "roundtable": {"start_local": ROUNDTABLE_START_LOCAL, "end_local": ROUNDTABLE_END_LOCAL},
            },
            "timing_constraints": {
                "arrival_not_before_local": f"on or after {ARRIVAL_FLOOR_LOCAL} local",
                "arrival_upper_bound_local": f"if given, strictly before keynote start {KEYNOTE_START_LOCAL} local",
                "departure_upper_bound_local": (
                    f"required, after roundtable end {ROUNDTABLE_END_LOCAL} and no later than "
                    f"{DEPARTURE_CEILING_LOCAL} local"
                ),
                "departure_lower_bound_local": (
                    f"if given, after roundtable end {ROUNDTABLE_END_LOCAL} and not after the departure upper bound"
                ),
            },
            "invitation_statuses": list(INVITATION_STATUSES),
            "visit_statuses": list(VISIT_STATUSES),
        }

    @tool
    def create_speaker(
        self,
        full_name: str,
        affiliation: str,
        home_city: str,
        home_time_zone: str,
        email: str,
        phone: Optional[str] = None,
    ) -> dict:
        """Register an invited individual so an invitation can name her by speaker_reference.

        Args:
            full_name: Name as it should appear on invitations and visit reads, e.g. Dr. Lena Kowalski.
            affiliation: Home organisation, e.g. Midwestern Water Institute.
            home_city: Origin city the travel coordinator books from, e.g. Chicago.
            home_time_zone: IANA zone of the home city, e.g. America/Chicago; visit times stay Bloomington local.
            email: Unique contact email containing @; a second speaker with the same email is refused.
            phone: Optional contact phone stored as supplied.

        Returns:
            dict: The speaker record with its new speaker_reference (SPK-####) and created_at, or an
            error envelope with code SPEAKER_EMAIL_EXISTS or INVALID_TIME_ZONE when refused.
        """
        try:
            _require_text(full_name, "full_name")
            _require_text(affiliation, "affiliation")
            _require_text(home_city, "home_city")
            _require_text(home_time_zone, "home_time_zone")
            _require_text(email, "email")
            if phone is not None and not isinstance(phone, str):
                raise DeskError("INVALID_ARGUMENT", "phone must be a string", "phone")
            if "@" not in email:
                raise DeskError("INVALID_EMAIL", "email must contain @", "email")
            try:
                from zoneinfo import ZoneInfo

                ZoneInfo(home_time_zone)
            except Exception:
                raise DeskError(
                    "INVALID_TIME_ZONE",
                    f"home_time_zone must be an IANA zone name, got {home_time_zone!r}",
                    "home_time_zone",
                )
            for speaker in self.config.speakers.values():
                if speaker.email == email:
                    raise DeskError(
                        "SPEAKER_EMAIL_EXISTS",
                        f"A speaker with this email already exists: {speaker.speaker_reference}",
                        "email",
                    )
            reference, speaker_seq = self._next_speaker_reference()
            speaker = Speaker(
                speaker_reference=reference,
                full_name=full_name,
                affiliation=affiliation,
                home_city=home_city,
                home_time_zone=home_time_zone,
                email=email,
                phone=phone,
                created_at=self._now(),
            )
            candidate = self.config.model_copy(deep=True)
            candidate.speaker_seq = speaker_seq
            candidate.speakers[reference] = speaker
            self._commit(candidate)
            return self._speaker_row(speaker)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_speakers(self, search: Optional[str] = None) -> dict:
        """List the speaker registry, optionally narrowed by a case-insensitive substring.

        Args:
            search: Optional case-insensitive substring matched against full_name, affiliation,
                home_city and email; omit to list every speaker.

        Returns:
            dict: A speakers array oldest first plus count; an unmatched search returns an empty
            array with count 0 rather than an error.
        """
        try:
            if search is not None and not isinstance(search, str):
                raise DeskError("INVALID_ARGUMENT", "search must be a string", "search")
            rows = sorted(self.config.speakers.values(), key=lambda s: s.speaker_reference)
            if search is not None:
                needle = search.lower()
                rows = [
                    s
                    for s in rows
                    if needle in s.full_name.lower()
                    or needle in s.affiliation.lower()
                    or needle in s.home_city.lower()
                    or needle in s.email.lower()
                ]
            return {"speakers": [self._speaker_row(s) for s in rows], "count": len(rows)}
        except DeskError as exc:
            return exc.envelope()

    # -- tools: invitations -------------------------------------------------

    @tool
    def create_invitation(
        self,
        speaker_reference: str,
        invited_role: str,
        invited_meeting_kinds: List[str],
        invited_on: str,
        engagement_name: Optional[str] = None,
        dietary_code: Optional[str] = None,
        accessibility_code: Optional[str] = None,
        arrival_not_before_local: Optional[str] = None,
        arrival_not_after_local: Optional[str] = None,
        departure_not_before_local: Optional[str] = None,
        departure_not_after_local: Optional[str] = None,
    ) -> dict:
        """Record that a speaker has been invited to the forum, creating the pre-visit record.

        Args:
            speaker_reference: Speaker being invited, from create_speaker or list_speakers, e.g. SPK-0001.
            invited_role: Role offered: SPEAKER, PANELIST, INVITEE, STAFF or PRESS.
            invited_meeting_kinds: Non-empty subset of KEYNOTE, ROUNDTABLE, BRIEFING; carried into
                visit version 1 at issuance.
            invited_on: Local date the invitation was sent, YYYY-MM-DD, not later than today in Bloomington.
            engagement_name: Engagement the invitation belongs to; defaults to 2026 Watershed Practice Forum.
            dietary_code: Optional dietary code already stated: NONE, VEGETARIAN, VEGAN, GLUTEN_FREE, NUT_FREE.
            accessibility_code: Optional accessibility code already stated: NONE, STEP_FREE,
                WHEELCHAIR_SPACE, SIGN_INTERPRETER.
            arrival_not_before_local: Optional proposed earliest arrival, YYYY-MM-DDTHH:MM:SS local.
            arrival_not_after_local: Optional proposed latest arrival bound, or null for no upper bound.
            departure_not_before_local: Optional proposed earliest departure, or null for no lower bound.
            departure_not_after_local: Optional proposed latest departure, YYYY-MM-DDTHH:MM:SS local.

        Returns:
            dict: The new invitation in status INVITED with its invitation_reference (INV-####), the
            stored codes and window bounds with their UTC copies, and visit_reference null; or an
            error envelope such as INVITATION_EXISTS, SPEAKER_NOT_FOUND or WINDOW_VIOLATES_PROGRAM.
        """
        try:
            speaker = self._speaker(speaker_reference)
            _require_code(invited_role, PARTICIPANT_ROLES, "invited_role")
            if not isinstance(invited_meeting_kinds, list) or not invited_meeting_kinds:
                raise DeskError(
                    "INVALID_INVITED_MEETING_KINDS",
                    "invited_meeting_kinds must be a non-empty array of KEYNOTE, ROUNDTABLE, BRIEFING",
                    "invited_meeting_kinds",
                )
            for kind in invited_meeting_kinds:
                _require_code(kind, MEETING_KINDS, "invited_meeting_kinds")
            kinds = list(dict.fromkeys(invited_meeting_kinds))
            engagement = engagement_name if engagement_name is not None else ENGAGEMENT_NAME
            _require_text(engagement, "engagement_name")
            parse_date(invited_on, "invited_on")
            if invited_on > local_date_of_instant(self._now()):
                raise DeskError(
                    "INVITED_ON_IN_FUTURE",
                    f"invited_on {invited_on} is later than today in Bloomington {local_date_of_instant(self._now())}",
                    "invited_on",
                )
            if dietary_code is not None:
                _require_code(dietary_code, DIETARY_CODES, "dietary_code")
            if accessibility_code is not None:
                _require_code(accessibility_code, ACCESSIBILITY_CODES, "accessibility_code")
            validate_windows(
                arrival_not_before_local,
                arrival_not_after_local,
                departure_not_before_local,
                departure_not_after_local,
                False,
                False,
            )
            for invitation in self.config.invitations.values():
                if (
                    invitation.speaker_reference == speaker.speaker_reference
                    and invitation.engagement_name == engagement
                    and invitation.invited_role == invited_role
                ):
                    raise DeskError(
                        "INVITATION_EXISTS",
                        f"{speaker.speaker_reference} already holds an invitation for {engagement} as "
                        f"{invited_role}: {invitation.invitation_reference}",
                        "speaker_reference",
                    )
            reference, invitation_seq = self._next_invitation_reference()
            invitation = Invitation(
                invitation_reference=reference,
                speaker_reference=speaker.speaker_reference,
                engagement_name=engagement,
                invited_role=invited_role,
                invited_meeting_kinds=kinds,
                invitation_status="INVITED",
                invited_on=invited_on,
                responded_on=None,
                response_note=None,
                time_zone=LOCAL_TIME_ZONE,
                dietary_code=dietary_code,
                accessibility_code=accessibility_code,
                arrival_not_before_local=arrival_not_before_local,
                arrival_not_before_at_utc=_utc_or_none(arrival_not_before_local, "arrival_not_before_local"),
                arrival_not_after_local=arrival_not_after_local,
                arrival_not_after_at_utc=_utc_or_none(arrival_not_after_local, "arrival_not_after_local"),
                departure_not_before_local=departure_not_before_local,
                departure_not_before_at_utc=_utc_or_none(departure_not_before_local, "departure_not_before_local"),
                departure_not_after_local=departure_not_after_local,
                departure_not_after_at_utc=_utc_or_none(departure_not_after_local, "departure_not_after_local"),
                visit_reference=None,
                acceptance_corrections=[],
            )
            changed = ["invited_role", "invited_meeting_kinds", "invited_on"]
            if dietary_code is not None:
                changed.append("dietary_code")
            if accessibility_code is not None:
                changed.append("accessibility_code")
            for name in (
                "arrival_not_before_local",
                "arrival_not_after_local",
                "departure_not_before_local",
                "departure_not_after_local",
            ):
                if getattr(invitation, name) is not None:
                    changed.append(name)
            event_reference, event_seq = self._next_event_reference()
            candidate = self.config.model_copy(deep=True)
            candidate.invitation_seq = invitation_seq
            candidate.event_seq = event_seq
            candidate.invitations[reference] = invitation
            candidate.visit_events[event_reference] = VisitEvent(
                event_reference=event_reference,
                event_kind="INVITATION_RECORDED",
                invitation_reference=reference,
                visit_reference=None,
                version_number=None,
                occurred_at=self._now(),
                reason_code=None,
                note=None,
                changed_fields=changed,
            )
            self._commit(candidate)
            return self._invitation_row(invitation)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def record_invitation_response(
        self,
        invitation_reference: str,
        response: str,
        responded_on: str,
        response_note: Optional[str] = None,
        dietary_code: Optional[str] = None,
        accessibility_code: Optional[str] = None,
        arrival_not_before_local: Optional[str] = None,
        arrival_not_after_local: Optional[str] = None,
        departure_not_before_local: Optional[str] = None,
        departure_not_after_local: Optional[str] = None,
    ) -> dict:
        """Record the speaker's answer to an invitation, capturing the codes and windows on acceptance.

        Args:
            invitation_reference: Invitation being answered, e.g. INV-0001.
            response: ACCEPT or DECLINE. DECLINE is terminal for that invitation.
            responded_on: Local date the speaker answered, YYYY-MM-DD; not before invited_on, not after today.
            response_note: Optional note from the response.
            dietary_code: Required on ACCEPT: NONE, VEGETARIAN, VEGAN, GLUTEN_FREE or NUT_FREE.
            accessibility_code: Required on ACCEPT: NONE, STEP_FREE, WHEELCHAIR_SPACE or SIGN_INTERPRETER.
            arrival_not_before_local: Required on ACCEPT: local date-time the arrival window opens.
            arrival_not_after_local: Optional latest arrival bound, or null for no upper bound.
            departure_not_before_local: Optional earliest departure, or null for no lower bound.
            departure_not_after_local: Required on ACCEPT: local date-time the departure window closes.

        Returns:
            dict: The updated invitation in status ACCEPTED or DECLINED with the stored codes and
            window bounds plus their UTC copies and visit_reference null; or an error envelope such
            as INVITATION_ALREADY_ANSWERED, INVALID_DIETARY_CODE or WINDOW_VIOLATES_PROGRAM.
        """
        try:
            invitation = self._invitation(invitation_reference)
            if invitation.invitation_status != "INVITED":
                raise DeskError(
                    "INVITATION_ALREADY_ANSWERED",
                    f"Invitation {invitation.invitation_reference} is already "
                    f"{invitation.invitation_status}; only an INVITED invitation can be answered",
                    "invitation_reference",
                )
            if not isinstance(response, str) or response not in ("ACCEPT", "DECLINE"):
                raise DeskError("INVALID_RESPONSE", "response must be ACCEPT or DECLINE", "response")
            parse_date(responded_on, "responded_on")
            if responded_on < invitation.invited_on:
                raise DeskError(
                    "INVALID_RESPONDED_ON",
                    f"responded_on {responded_on} is earlier than invited_on {invitation.invited_on}",
                    "responded_on",
                )
            if responded_on > local_date_of_instant(self._now()):
                raise DeskError(
                    "INVALID_RESPONDED_ON",
                    f"responded_on {responded_on} is later than today in Bloomington "
                    f"{local_date_of_instant(self._now())}",
                    "responded_on",
                )
            if response_note is not None and not isinstance(response_note, str):
                raise DeskError("INVALID_ARGUMENT", "response_note must be a string", "response_note")

            updated = invitation.model_copy(deep=True)
            changed: List[str] = ["invitation_status", "responded_on", "response_note"]
            if response == "DECLINE":
                updated.invitation_status = "DECLINED"
                updated.responded_on = responded_on
                updated.response_note = response_note
            else:
                if dietary_code is None:
                    raise DeskError(
                        "MISSING_ACCEPTANCE_DETAILS", "dietary_code is required on ACCEPT", "dietary_code"
                    )
                if accessibility_code is None:
                    raise DeskError(
                        "MISSING_ACCEPTANCE_DETAILS",
                        "accessibility_code is required on ACCEPT",
                        "accessibility_code",
                    )
                if arrival_not_before_local is None:
                    raise DeskError(
                        "MISSING_ACCEPTANCE_DETAILS",
                        "arrival_not_before_local is required on ACCEPT",
                        "arrival_not_before_local",
                    )
                if departure_not_after_local is None:
                    raise DeskError(
                        "MISSING_ACCEPTANCE_DETAILS",
                        "departure_not_after_local is required on ACCEPT",
                        "departure_not_after_local",
                    )
                _require_code(dietary_code, DIETARY_CODES, "dietary_code")
                _require_code(accessibility_code, ACCESSIBILITY_CODES, "accessibility_code")
                validate_windows(
                    arrival_not_before_local,
                    arrival_not_after_local,
                    departure_not_before_local,
                    departure_not_after_local,
                    True,
                    True,
                )
                updated.invitation_status = "ACCEPTED"
                updated.responded_on = responded_on
                updated.response_note = response_note
                updated.dietary_code = dietary_code
                updated.accessibility_code = accessibility_code
                updated.arrival_not_before_local = arrival_not_before_local
                updated.arrival_not_before_at_utc = local_to_utc(
                    arrival_not_before_local, "arrival_not_before_local"
                )
                updated.arrival_not_after_local = arrival_not_after_local
                updated.arrival_not_after_at_utc = _utc_or_none(arrival_not_after_local, "arrival_not_after_local")
                updated.departure_not_before_local = departure_not_before_local
                updated.departure_not_before_at_utc = _utc_or_none(
                    departure_not_before_local, "departure_not_before_local"
                )
                updated.departure_not_after_local = departure_not_after_local
                updated.departure_not_after_at_utc = local_to_utc(
                    departure_not_after_local, "departure_not_after_local"
                )
                changed.extend(
                    [
                        "dietary_code",
                        "accessibility_code",
                        "arrival_not_before_local",
                        "arrival_not_after_local",
                        "departure_not_before_local",
                        "departure_not_after_local",
                    ]
                )

            event_reference, event_seq = self._next_event_reference()
            candidate = self.config.model_copy(deep=True)
            candidate.event_seq = event_seq
            candidate.invitations[invitation.invitation_reference] = updated
            candidate.visit_events[event_reference] = VisitEvent(
                event_reference=event_reference,
                event_kind="RESPONSE_RECORDED",
                invitation_reference=invitation.invitation_reference,
                visit_reference=None,
                version_number=None,
                occurred_at=self._now(),
                reason_code=response,
                note=response_note,
                changed_fields=changed,
            )
            self._commit(candidate)
            return self._invitation_row(updated)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def correct_acceptance(
        self,
        invitation_reference: str,
        correction_reason_code: str,
        correction_note: str,
        responded_on: Optional[str] = None,
        dietary_code: Optional[str] = None,
        accessibility_code: Optional[str] = None,
        arrival_not_before_local: Optional[str] = None,
        arrival_not_after_local: Optional[str] = None,
        departure_not_before_local: Optional[str] = None,
        departure_not_after_local: Optional[str] = None,
        clear_arrival_not_after: bool = False,
        clear_departure_not_before: bool = False,
    ) -> dict:
        """Correct a mis-recorded acceptance before any visit reference exists for the invitation.

        Args:
            invitation_reference: Accepted invitation to correct, e.g. INV-0001.
            correction_reason_code: CORRECTION_OF_ERROR, SPEAKER_REQUEST, DIETARY_CHANGE,
                ACCESSIBILITY_CHANGE, ARRIVAL_CHANGE or WINDOW_CHANGE.
            correction_note: What was wrong and what the speaker actually said.
            responded_on: Replacement local response date YYYY-MM-DD within invited_on and today.
            dietary_code: Replacement dietary code: NONE, VEGETARIAN, VEGAN, GLUTEN_FREE or NUT_FREE.
            accessibility_code: Replacement accessibility code: NONE, STEP_FREE, WHEELCHAIR_SPACE or
                SIGN_INTERPRETER.
            arrival_not_before_local: Replacement local date-time the arrival window opens.
            arrival_not_after_local: Replacement latest arrival bound, YYYY-MM-DDTHH:MM:SS local.
            departure_not_before_local: Replacement earliest departure bound, YYYY-MM-DDTHH:MM:SS local.
            departure_not_after_local: Replacement local date-time the departure window closes.
            clear_arrival_not_after: Set true to remove the arrival upper bound instead of replacing it;
                the previous value is copied into the correction trail.
            clear_departure_not_before: Set true to remove the departure lower bound; the previous value
                is copied into the correction trail.

        Returns:
            dict: The corrected invitation with its appended acceptance_corrections entry and
            visit_reference still null; or an error envelope such as VISIT_ALREADY_ISSUED,
            INVITATION_NOT_ACCEPTED, NO_REPLACEMENT_VALUES or WINDOW_VIOLATES_PROGRAM.
        """
        try:
            invitation = self._invitation(invitation_reference)
            if invitation.invitation_status != "ACCEPTED":
                raise DeskError(
                    "INVITATION_NOT_ACCEPTED",
                    f"Invitation {invitation.invitation_reference} is {invitation.invitation_status}; "
                    "only an ACCEPTED invitation can be corrected",
                    "invitation_reference",
                )
            active = self._blocking_visit(invitation.invitation_reference)
            if active is not None:
                raise DeskError(
                    "VISIT_ALREADY_ISSUED",
                    f"Invitation {invitation.invitation_reference} is already cited by visit "
                    f"{active.visit_reference}; revise the visit instead",
                    "invitation_reference",
                )
            _require_code(correction_reason_code, REVISION_REASON_CODES, "correction_reason_code")
            _require_text(correction_note, "correction_note")
            for name, flag in (
                ("clear_arrival_not_after", clear_arrival_not_after),
                ("clear_departure_not_before", clear_departure_not_before),
            ):
                if not isinstance(flag, bool):
                    raise DeskError("INVALID_ARGUMENT", f"{name} must be a boolean", name)
            if clear_arrival_not_after and arrival_not_after_local is not None:
                raise DeskError(
                    "INVALID_ARGUMENT",
                    "supply arrival_not_after_local or clear_arrival_not_after, not both",
                    "arrival_not_after_local",
                )
            if clear_departure_not_before and departure_not_before_local is not None:
                raise DeskError(
                    "INVALID_ARGUMENT",
                    "supply departure_not_before_local or clear_departure_not_before, not both",
                    "departure_not_before_local",
                )

            replacements: Dict[str, Optional[str]] = {
                "responded_on": responded_on,
                "dietary_code": dietary_code,
                "accessibility_code": accessibility_code,
                "arrival_not_before_local": arrival_not_before_local,
                "arrival_not_after_local": arrival_not_after_local,
                "departure_not_before_local": departure_not_before_local,
                "departure_not_after_local": departure_not_after_local,
            }
            supplied: Dict[str, Optional[str]] = {
                name: value for name, value in replacements.items() if value is not None
            }
            if clear_arrival_not_after:
                supplied["arrival_not_after_local"] = None
            if clear_departure_not_before:
                supplied["departure_not_before_local"] = None
            if not supplied:
                raise DeskError(
                    "NO_REPLACEMENT_VALUES",
                    "supply at least one replacement value among dietary_code, accessibility_code, "
                    "responded_on, arrival_not_before_local, arrival_not_after_local, "
                    "departure_not_before_local, departure_not_after_local, or set "
                    "clear_arrival_not_after or clear_departure_not_before",
                    "dietary_code",
                )
            if supplied.get("dietary_code") is not None:
                _require_code(supplied["dietary_code"], DIETARY_CODES, "dietary_code")
            if supplied.get("accessibility_code") is not None:
                _require_code(supplied["accessibility_code"], ACCESSIBILITY_CODES, "accessibility_code")

            updated = invitation.model_copy(deep=True)
            previous: Dict[str, Optional[str]] = {name: getattr(invitation, name) for name in supplied}

            if supplied.get("responded_on") is not None:
                parse_date(supplied["responded_on"], "responded_on")
                if supplied["responded_on"] < invitation.invited_on:
                    raise DeskError(
                        "INVALID_RESPONDED_ON",
                        f"responded_on {supplied['responded_on']} is earlier than invited_on "
                        f"{invitation.invited_on}",
                        "responded_on",
                    )
                if supplied["responded_on"] > local_date_of_instant(self._now()):
                    raise DeskError(
                        "INVALID_RESPONDED_ON",
                        f"responded_on {supplied['responded_on']} is later than today in Bloomington "
                        f"{local_date_of_instant(self._now())}",
                        "responded_on",
                    )

            for name in (
                "responded_on",
                "dietary_code",
                "accessibility_code",
                "arrival_not_before_local",
                "arrival_not_after_local",
                "departure_not_before_local",
                "departure_not_after_local",
            ):
                if name in supplied:
                    setattr(updated, name, supplied[name])

            validate_windows(
                updated.arrival_not_before_local,
                updated.arrival_not_after_local,
                updated.departure_not_before_local,
                updated.departure_not_after_local,
                True,
                True,
            )
            updated.arrival_not_before_at_utc = local_to_utc(
                updated.arrival_not_before_local, "arrival_not_before_local"
            )
            updated.arrival_not_after_at_utc = _utc_or_none(
                updated.arrival_not_after_local, "arrival_not_after_local"
            )
            updated.departure_not_before_at_utc = _utc_or_none(
                updated.departure_not_before_local, "departure_not_before_local"
            )
            updated.departure_not_after_at_utc = local_to_utc(
                updated.departure_not_after_local, "departure_not_after_local"
            )

            correction = AcceptanceCorrection(
                corrected_at=self._now(),
                correction_reason_code=correction_reason_code,
                correction_note=correction_note,
                previous_responded_on=previous.get("responded_on"),
                previous_dietary_code=previous.get("dietary_code"),
                previous_accessibility_code=previous.get("accessibility_code"),
                previous_arrival_not_before_local=previous.get("arrival_not_before_local"),
                previous_arrival_not_after_local=previous.get("arrival_not_after_local"),
                previous_departure_not_before_local=previous.get("departure_not_before_local"),
                previous_departure_not_after_local=previous.get("departure_not_after_local"),
            )
            updated.acceptance_corrections = list(invitation.acceptance_corrections) + [correction]

            event_reference, event_seq = self._next_event_reference()
            candidate = self.config.model_copy(deep=True)
            candidate.event_seq = event_seq
            candidate.invitations[invitation.invitation_reference] = updated
            candidate.visit_events[event_reference] = VisitEvent(
                event_reference=event_reference,
                event_kind="ACCEPTANCE_CORRECTED",
                invitation_reference=invitation.invitation_reference,
                visit_reference=None,
                version_number=None,
                occurred_at=self._now(),
                reason_code=correction_reason_code,
                note=correction_note,
                changed_fields=sorted(supplied.keys()),
            )
            self._commit(candidate)
            return self._invitation_row(updated)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_invitations(
        self,
        invitation_status: Optional[str] = None,
        speaker_reference: Optional[str] = None,
        engagement_name: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """List invitation rows newest first, filtered by status, speaker or engagement.

        Args:
            invitation_status: Filter by INVITED, ACCEPTED or DECLINED; omit for all statuses.
            speaker_reference: Filter to one speaker, e.g. SPK-0001.
            engagement_name: Filter to one engagement, e.g. 2026 Watershed Practice Forum.
            limit: Maximum rows to return, 1-100; defaults to 25.

        Returns:
            dict: An invitations array (identity, status, codes, arrival lower bound, departure upper
            bound, visit_reference) plus count; an unmatched filter returns an empty array.
        """
        try:
            if invitation_status is not None:
                _require_code(invitation_status, INVITATION_STATUSES, "invitation_status")
            for name, value in (
                ("speaker_reference", speaker_reference),
                ("engagement_name", engagement_name),
            ):
                if value is not None and not isinstance(value, str):
                    raise DeskError("INVALID_ARGUMENT", f"{name} must be a string", name)
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise DeskError("INVALID_ARGUMENT", "limit must be an integer between 1 and 100", "limit")
            if limit < 1 or limit > 100:
                raise DeskError("INVALID_ARGUMENT", "limit must be between 1 and 100", "limit")

            rows = [
                invitation
                for invitation in self.config.invitations.values()
                if (invitation_status is None or invitation.invitation_status == invitation_status)
                and (speaker_reference is None or invitation.speaker_reference == speaker_reference)
                and (engagement_name is None or invitation.engagement_name == engagement_name)
            ]
            rows.sort(key=lambda i: (i.invited_on, i.invitation_reference), reverse=True)
            rows = rows[:limit]
            out = []
            for invitation in rows:
                speaker = self.config.speakers.get(invitation.speaker_reference)
                out.append(
                    {
                        "invitation_reference": invitation.invitation_reference,
                        "speaker_reference": invitation.speaker_reference,
                        "speaker_name": speaker.full_name if speaker else None,
                        "engagement_name": invitation.engagement_name,
                        "invited_role": invitation.invited_role,
                        "invited_meeting_kinds": list(invitation.invited_meeting_kinds),
                        "invitation_status": invitation.invitation_status,
                        "responded_on": invitation.responded_on,
                        "dietary_code": invitation.dietary_code,
                        "accessibility_code": invitation.accessibility_code,
                        "arrival_not_before_local": invitation.arrival_not_before_local,
                        "departure_not_after_local": invitation.departure_not_after_local,
                        "visit_reference": invitation.visit_reference,
                    }
                )
            return {"invitations": out, "count": len(out)}
        except DeskError as exc:
            return exc.envelope()

    @tool
    def get_invitation(self, invitation_reference: str) -> dict:
        """Read one invitation in full, including its correction trail and whether issuance is possible.

        Args:
            invitation_reference: Invitation to read, e.g. INV-0001, from create_invitation or
                list_invitations.

        Returns:
            dict: The complete invitation record with all four window bounds and their UTC copies,
            the acceptance_corrections trail, and an issuance_check naming issuable and
            blocking_reasons; or an error envelope INVITATION_NOT_FOUND.
        """
        try:
            invitation = self._invitation(invitation_reference)
            row = self._invitation_row(invitation)
            blockers = self._issuance_blockers(invitation)
            row["issuance_check"] = {"issuable": not blockers, "blocking_reasons": blockers}
            return row
        except DeskError as exc:
            return exc.envelope()

    # -- tools: visits ------------------------------------------------------

    @tool
    def issue_visit(self, invitation_reference: str) -> dict:
        """Mint the visit reference every other desk must cite, freezing accepted facts into version 1.

        Args:
            invitation_reference: Accepted invitation to issue, e.g. INV-0001, verified first with
                get_invitation.

        Returns:
            dict: The new ACTIVE visit with its visit_reference (VIS-2026-####) and version 1 history
            carrying the windows with UTC copies and the codes; or an error envelope such as
            VISIT_ALREADY_ISSUED or WINDOW_VIOLATES_PROGRAM.
        """
        try:
            invitation = self._invitation(invitation_reference)
            if invitation.invitation_status == "DECLINED":
                raise DeskError(
                    "INVITATION_NOT_ACCEPTED",
                    f"Invitation {invitation.invitation_reference} was declined and can never yield a visit",
                    "invitation_reference",
                )
            if invitation.invitation_status != "ACCEPTED":
                raise DeskError(
                    "INVITATION_NOT_ACCEPTED",
                    f"Invitation {invitation.invitation_reference} is {invitation.invitation_status}; "
                    "only an ACCEPTED invitation can be issued",
                    "invitation_reference",
                )
            blocking = self._blocking_visit(invitation.invitation_reference)
            if blocking is not None:
                raise DeskError(
                    "VISIT_ALREADY_ISSUED",
                    f"Invitation {invitation.invitation_reference} already yielded visit "
                    f"{blocking.visit_reference}; revise or withdraw that visit instead",
                    "invitation_reference",
                )
            terminal = self._terminal_visit(invitation.invitation_reference)
            if terminal is not None:
                raise DeskError(
                    "VISIT_ALREADY_ISSUED",
                    f"Invitation {invitation.invitation_reference} yielded visit "
                    f"{terminal.visit_reference}, withdrawn as {terminal.withdrawal_reason_code}; "
                    "no further visit can be issued",
                    "invitation_reference",
                )
            if invitation.dietary_code is None or invitation.accessibility_code is None:
                raise DeskError(
                    "MISSING_ACCEPTANCE_DETAILS",
                    "the acceptance has no dietary_code or accessibility_code; record or correct it first",
                    "dietary_code",
                )
            _require_code(invitation.dietary_code, DIETARY_CODES, "dietary_code")
            _require_code(invitation.accessibility_code, ACCESSIBILITY_CODES, "accessibility_code")
            if invitation.arrival_not_before_local is None or invitation.departure_not_after_local is None:
                raise DeskError(
                    "MISSING_ACCEPTANCE_DETAILS",
                    "the acceptance has no arrival_not_before_local or departure_not_after_local",
                    "arrival_not_before_local",
                )
            validate_windows(
                invitation.arrival_not_before_local,
                invitation.arrival_not_after_local,
                invitation.departure_not_before_local,
                invitation.departure_not_after_local,
                True,
                True,
            )

            reference, visit_seq = self._next_visit_reference()
            now = self._now()
            visit = Visit(
                visit_reference=reference,
                invitation_reference=invitation.invitation_reference,
                speaker_reference=invitation.speaker_reference,
                engagement_name=invitation.engagement_name,
                visit_status="ACTIVE",
                current_version_number=1,
                issued_at=now,
                withdrawn_at=None,
                withdrawal_reason_code=None,
                withdrawal_note=None,
            )
            version = VisitVersion(
                version_number=1,
                version_status="CURRENT",
                supersedes_version_number=None,
                superseded_by_version_number=None,
                time_zone=LOCAL_TIME_ZONE,
                arrival_not_before_local=invitation.arrival_not_before_local,
                arrival_not_before_at_utc=local_to_utc(
                    invitation.arrival_not_before_local, "arrival_not_before_local"
                ),
                arrival_not_after_local=invitation.arrival_not_after_local,
                arrival_not_after_at_utc=_utc_or_none(
                    invitation.arrival_not_after_local, "arrival_not_after_local"
                ),
                departure_not_before_local=invitation.departure_not_before_local,
                departure_not_before_at_utc=_utc_or_none(
                    invitation.departure_not_before_local, "departure_not_before_local"
                ),
                departure_not_after_local=invitation.departure_not_after_local,
                departure_not_after_at_utc=local_to_utc(
                    invitation.departure_not_after_local, "departure_not_after_local"
                ),
                dietary_code=invitation.dietary_code,
                accessibility_code=invitation.accessibility_code,
                meeting_kinds=list(invitation.invited_meeting_kinds),
                late_arrival_note=None,
                change_reason_code="INITIAL_CONFIRMATION",
                change_summary="Initial confirmed windows and codes from the accepted invitation.",
                recorded_at=now,
            )

            updated_invitation = invitation.model_copy(deep=True)
            updated_invitation.visit_reference = reference
            event_reference, event_seq = self._next_event_reference()
            candidate = self.config.model_copy(deep=True)
            candidate.visit_seq = visit_seq
            candidate.event_seq = event_seq
            candidate.visits[reference] = visit
            candidate.visit_versions[reference] = [version]
            candidate.invitations[invitation.invitation_reference] = updated_invitation
            candidate.visit_events[event_reference] = VisitEvent(
                event_reference=event_reference,
                event_kind="VISIT_ISSUED",
                invitation_reference=invitation.invitation_reference,
                visit_reference=reference,
                version_number=1,
                occurred_at=now,
                reason_code="INITIAL_CONFIRMATION",
                note=None,
                changed_fields=["visit_reference", "current_version_number"],
            )
            self._commit(candidate)
            return self._visit_detail(visit)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_visits(
        self,
        visit_status: Optional[str] = None,
        speaker_reference: Optional[str] = None,
        invitation_reference: Optional[str] = None,
        engagement_name: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """List visit rows newest first, filtered by status, speaker, invitation or engagement.

        Args:
            visit_status: Filter by ACTIVE or WITHDRAWN; omit for both.
            speaker_reference: Filter to one speaker, e.g. SPK-0001.
            invitation_reference: Filter to visits issued from one invitation, e.g. INV-0001.
            engagement_name: Filter to one engagement, e.g. 2026 Watershed Practice Forum.
            limit: Maximum rows to return, 1-100; defaults to 25.

        Returns:
            dict: A visits array (identity, status, current_version_number, speaker name, current
            codes and windows, CURRENT travel booking reference) plus count; an unmatched filter
            returns an empty array.
        """
        try:
            if visit_status is not None:
                _require_code(visit_status, VISIT_STATUSES, "visit_status")
            for name, value in (
                ("speaker_reference", speaker_reference),
                ("invitation_reference", invitation_reference),
                ("engagement_name", engagement_name),
            ):
                if value is not None and not isinstance(value, str):
                    raise DeskError("INVALID_ARGUMENT", f"{name} must be a string", name)
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise DeskError("INVALID_ARGUMENT", "limit must be an integer between 1 and 100", "limit")
            if limit < 1 or limit > 100:
                raise DeskError("INVALID_ARGUMENT", "limit must be between 1 and 100", "limit")

            rows = [
                visit
                for visit in self.config.visits.values()
                if (visit_status is None or visit.visit_status == visit_status)
                and (speaker_reference is None or visit.speaker_reference == speaker_reference)
                and (invitation_reference is None or visit.invitation_reference == invitation_reference)
                and (engagement_name is None or visit.engagement_name == engagement_name)
            ]
            rows.sort(key=lambda v: (v.issued_at, v.visit_reference), reverse=True)
            rows = rows[:limit]
            out = []
            for visit in rows:
                speaker = self.config.speakers.get(visit.speaker_reference)
                current = self._current_version(visit)
                current_booking = None
                for row in self._mirrors(visit.visit_reference):
                    if row.booking_status == "CURRENT":
                        current_booking = row.travel_booking_reference
                out.append(
                    {
                        "visit_reference": visit.visit_reference,
                        "speaker_reference": visit.speaker_reference,
                        "speaker_name": speaker.full_name if speaker else None,
                        "invitation_reference": visit.invitation_reference,
                        "engagement_name": visit.engagement_name,
                        "visit_status": visit.visit_status,
                        "current_version_number": visit.current_version_number,
                        "dietary_code": current.dietary_code,
                        "accessibility_code": current.accessibility_code,
                        "arrival_not_before_local": current.arrival_not_before_local,
                        "departure_not_after_local": current.departure_not_after_local,
                        "current_travel_booking_reference": current_booking,
                        "issued_at": visit.issued_at,
                    }
                )
            return {"visits": out, "count": len(out)}
        except DeskError as exc:
            return exc.envelope()

    @tool
    def get_visit(self, visit_reference: str) -> dict:
        """Read one visit: identity, current version, full version history, travel mirrors and events.

        Args:
            visit_reference: Visit to read, e.g. VIS-2026-0001, from issue_visit or list_visits.

        Returns:
            dict: The visit with its status, current_version, every version oldest first with
            supersession links, the travel_bookings array oldest first including REPLACED rows with
            a window_conflict flag, the events array, and a usage_check naming citable; or an error
            envelope VISIT_NOT_FOUND.
        """
        try:
            visit = self._visit(visit_reference)
            return self._visit_detail(visit)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def revise_visit(
        self,
        visit_reference: str,
        expected_version_number: int,
        change_reason_code: str,
        change_summary: str,
        dietary_code: Optional[str] = None,
        accessibility_code: Optional[str] = None,
        arrival_not_before_local: Optional[str] = None,
        arrival_not_after_local: Optional[str] = None,
        departure_not_before_local: Optional[str] = None,
        departure_not_after_local: Optional[str] = None,
        late_arrival_note: Optional[str] = None,
        meeting_kinds: Optional[List[str]] = None,
        clear_arrival_not_after: bool = False,
        clear_departure_not_before: bool = False,
        clear_late_arrival_note: bool = False,
    ) -> dict:
        """Change a visit's windows, codes, meeting kinds or late-arrival note as a new numbered version.

        Args:
            visit_reference: ACTIVE visit to revise, e.g. VIS-2026-0001.
            expected_version_number: The current_version_number the coordinator read; a mismatch is
                refused rather than overwriting a concurrent change.
            change_reason_code: SPEAKER_REQUEST, DIETARY_CHANGE, ACCESSIBILITY_CHANGE,
                ARRIVAL_CHANGE, WINDOW_CHANGE or CORRECTION_OF_ERROR.
            change_summary: Operator summary of what changed and why; stored on the new version.
            dietary_code: Replacement dietary code, or omit to keep the current value.
            accessibility_code: Replacement accessibility code, or omit to keep the current value.
            arrival_not_before_local: Replacement local date-time the arrival window opens.
            arrival_not_after_local: Replacement latest arrival bound, YYYY-MM-DDTHH:MM:SS local.
            departure_not_before_local: Replacement earliest departure bound.
            departure_not_after_local: Replacement local date-time the departure window closes.
            late_arrival_note: Replacement note for the hotel about a late arrival, e.g. Arriving
                22:15, please hold the room.
            meeting_kinds: Replacement non-empty subset of KEYNOTE, ROUNDTABLE, BRIEFING.
            clear_arrival_not_after: Set true to remove the arrival upper bound instead of replacing it.
            clear_departure_not_before: Set true to remove the departure lower bound.
            clear_late_arrival_note: Set true to remove the late-arrival note.

        Returns:
            dict: The visit_reference, visit_status, the new current_version_number, the written
            version object, previous_version_number and travel_bookings_flagged; or an error envelope
            such as STALE_VERSION, VISIT_WITHDRAWN or WINDOW_VIOLATES_PROGRAM.
        """
        try:
            visit = self._visit(visit_reference)
            if visit.visit_status != "ACTIVE":
                raise DeskError(
                    "VISIT_WITHDRAWN",
                    f"Visit {visit.visit_reference} was withdrawn at {visit.withdrawn_at}; "
                    "no further version can be recorded",
                    "visit_reference",
                )
            if isinstance(expected_version_number, bool) or not isinstance(expected_version_number, int):
                raise DeskError(
                    "INVALID_ARGUMENT", "expected_version_number must be an integer", "expected_version_number"
                )
            if expected_version_number != visit.current_version_number:
                raise DeskError(
                    "STALE_VERSION",
                    f"expected_version_number {expected_version_number} but the visit is at version "
                    f"{visit.current_version_number}",
                    "expected_version_number",
                )
            _require_code(change_reason_code, REVISION_REASON_CODES, "change_reason_code")
            _require_text(change_summary, "change_summary")
            for name, flag in (
                ("clear_arrival_not_after", clear_arrival_not_after),
                ("clear_departure_not_before", clear_departure_not_before),
                ("clear_late_arrival_note", clear_late_arrival_note),
            ):
                if not isinstance(flag, bool):
                    raise DeskError("INVALID_ARGUMENT", f"{name} must be a boolean", name)

            current = self._current_version(visit)
            supplied = [
                name
                for name, value in (
                    ("dietary_code", dietary_code),
                    ("accessibility_code", accessibility_code),
                    ("arrival_not_before_local", arrival_not_before_local),
                    ("arrival_not_after_local", arrival_not_after_local),
                    ("departure_not_before_local", departure_not_before_local),
                    ("departure_not_after_local", departure_not_after_local),
                    ("late_arrival_note", late_arrival_note),
                    ("meeting_kinds", meeting_kinds),
                )
                if value is not None
            ]
            if clear_arrival_not_after:
                supplied.append("arrival_not_after_local")
            if clear_departure_not_before:
                supplied.append("departure_not_before_local")
            if clear_late_arrival_note:
                supplied.append("late_arrival_note")
            if not supplied:
                raise DeskError(
                    "NO_REPLACEMENT_VALUES",
                    "supply at least one of dietary_code, accessibility_code, the four window bounds, "
                    "late_arrival_note or meeting_kinds",
                    "change_summary",
                )
            if clear_arrival_not_after and arrival_not_after_local is not None:
                raise DeskError(
                    "INVALID_ARGUMENT",
                    "supply arrival_not_after_local or clear_arrival_not_after, not both",
                    "arrival_not_after_local",
                )
            if clear_departure_not_before and departure_not_before_local is not None:
                raise DeskError(
                    "INVALID_ARGUMENT",
                    "supply departure_not_before_local or clear_departure_not_before, not both",
                    "departure_not_before_local",
                )
            if clear_late_arrival_note and late_arrival_note is not None:
                raise DeskError(
                    "INVALID_ARGUMENT",
                    "supply late_arrival_note or clear_late_arrival_note, not both",
                    "late_arrival_note",
                )

            new_dietary = dietary_code if dietary_code is not None else current.dietary_code
            new_accessibility = (
                accessibility_code if accessibility_code is not None else current.accessibility_code
            )
            _require_code(new_dietary, DIETARY_CODES, "dietary_code")
            _require_code(new_accessibility, ACCESSIBILITY_CODES, "accessibility_code")

            new_arr_low = (
                arrival_not_before_local if arrival_not_before_local is not None else current.arrival_not_before_local
            )
            if clear_arrival_not_after:
                new_arr_high: Optional[str] = None
            elif arrival_not_after_local is not None:
                new_arr_high = arrival_not_after_local
            else:
                new_arr_high = current.arrival_not_after_local
            if clear_departure_not_before:
                new_dep_low: Optional[str] = None
            elif departure_not_before_local is not None:
                new_dep_low = departure_not_before_local
            else:
                new_dep_low = current.departure_not_before_local
            new_dep_high = (
                departure_not_after_local
                if departure_not_after_local is not None
                else current.departure_not_after_local
            )
            validate_windows(new_arr_low, new_arr_high, new_dep_low, new_dep_high, True, True)

            if meeting_kinds is not None:
                if not isinstance(meeting_kinds, list) or not meeting_kinds:
                    raise DeskError(
                        "INVALID_MEETING_KINDS",
                        "meeting_kinds must be a non-empty array of KEYNOTE, ROUNDTABLE, BRIEFING",
                        "meeting_kinds",
                    )
                for kind in meeting_kinds:
                    _require_code(kind, MEETING_KINDS, "meeting_kinds")
                new_kinds = list(dict.fromkeys(meeting_kinds))
            else:
                new_kinds = list(current.meeting_kinds)

            if clear_late_arrival_note:
                new_note: Optional[str] = None
            elif late_arrival_note is not None:
                new_note = late_arrival_note
            else:
                new_note = current.late_arrival_note

            new_number = visit.current_version_number + 1
            version = VisitVersion(
                version_number=new_number,
                version_status="CURRENT",
                supersedes_version_number=visit.current_version_number,
                superseded_by_version_number=None,
                time_zone=LOCAL_TIME_ZONE,
                arrival_not_before_local=new_arr_low,
                arrival_not_before_at_utc=local_to_utc(new_arr_low, "arrival_not_before_local"),
                arrival_not_after_local=new_arr_high,
                arrival_not_after_at_utc=_utc_or_none(new_arr_high, "arrival_not_after_local"),
                departure_not_before_local=new_dep_low,
                departure_not_before_at_utc=_utc_or_none(new_dep_low, "departure_not_before_local"),
                departure_not_after_local=new_dep_high,
                departure_not_after_at_utc=local_to_utc(new_dep_high, "departure_not_after_local"),
                dietary_code=new_dietary,
                accessibility_code=new_accessibility,
                meeting_kinds=new_kinds,
                late_arrival_note=new_note,
                change_reason_code=change_reason_code,
                change_summary=change_summary,
                recorded_at=self._now(),
            )

            previous = current.model_copy(deep=True)
            previous.version_status = "SUPERSEDED"
            previous.superseded_by_version_number = new_number

            event_reference, event_seq = self._next_event_reference()
            candidate = self.config.model_copy(deep=True)
            candidate.event_seq = event_seq
            existing = list(candidate.visit_versions.get(visit.visit_reference, []))
            rewritten = [previous if v.version_number == previous.version_number else v for v in existing]
            rewritten.append(version)
            candidate.visit_versions[visit.visit_reference] = rewritten
            updated_visit = visit.model_copy(deep=True)
            updated_visit.current_version_number = new_number
            candidate.visits[visit.visit_reference] = updated_visit
            candidate.visit_events[event_reference] = VisitEvent(
                event_reference=event_reference,
                event_kind="VERSION_RECORDED",
                invitation_reference=visit.invitation_reference,
                visit_reference=visit.visit_reference,
                version_number=new_number,
                occurred_at=self._now(),
                reason_code=change_reason_code,
                note=change_summary,
                changed_fields=sorted(set(supplied)),
            )
            self._commit(candidate)

            flagged = []
            for row in self._mirrors(visit.visit_reference):
                rendered = self._mirror_row(row, version)
                if rendered["window_conflict"]:
                    flagged.append(rendered)
            return {
                "visit_reference": visit.visit_reference,
                "visit_status": "ACTIVE",
                "current_version_number": new_number,
                "version": self._version_row(version),
                "previous_version_number": previous.version_number,
                "previous_version_status": "SUPERSEDED",
                "travel_bookings_flagged": flagged,
            }
        except DeskError as exc:
            return exc.envelope()

    @tool
    def record_travel_booking(
        self,
        visit_reference: str,
        travel_booking_reference: str,
        rail_description: str,
        booked_arrival_local: str,
        lodging_name: str,
        lodging_street_address: str,
        lodging_check_in_date: str,
        lodging_check_out_date: str,
        booked_departure_local: Optional[str] = None,
        late_arrival_note: Optional[str] = None,
        replaces_travel_booking_reference: Optional[str] = None,
    ) -> dict:
        """Mirror the travel coordinator's booking onto an ACTIVE visit.

        Args:
            visit_reference: ACTIVE visit the booking belongs to, e.g. VIS-2026-0001.
            travel_booking_reference: The travel coordinator's cited reference from TravelBook, e.g.
                TRV-2026-0451; unique across all visits.
            rail_description: Rail segment exactly as reported by TravelBook.
            booked_arrival_local: Local date-time YYYY-MM-DDTHH:MM:SS of the booked arrival; must fall
                inside the current version's arrival window.
            lodging_name: Hotel name as reported by TravelBook.
            lodging_street_address: Hotel street address as reported by TravelBook.
            lodging_check_in_date: Local check-in date YYYY-MM-DD of the first hotel night.
            lodging_check_out_date: Local check-out date YYYY-MM-DD; later than check-in.
            booked_departure_local: Optional local date-time of the booked departure, inside the
                current departure window.
            late_arrival_note: Optional note for the hotel about a late arrival, stored on this row only.
            replaces_travel_booking_reference: The CURRENT mirror row this booking supersedes after a
                rebooking; required once a CURRENT row already exists.

        Returns:
            dict: The stored mirror row with its booked arrival and departure in local and UTC form, the
            lodging address, booking_status CURRENT and received_at; or an error envelope such as
            BOOKED_ARRIVAL_OUTSIDE_WINDOW, TRAVEL_BOOKING_ALREADY_MIRRORED or VISIT_WITHDRAWN.
        """
        try:
            visit = self._visit(visit_reference)
            if visit.visit_status != "ACTIVE":
                raise DeskError(
                    "VISIT_WITHDRAWN",
                    f"Visit {visit.visit_reference} was withdrawn at {visit.withdrawn_at}; no booking can be mirrored",
                    "visit_reference",
                )
            for name, value in (
                ("travel_booking_reference", travel_booking_reference),
                ("rail_description", rail_description),
                ("lodging_name", lodging_name),
                ("lodging_street_address", lodging_street_address),
            ):
                _require_text(value, name)
            for name, value in (
                ("late_arrival_note", late_arrival_note),
                ("replaces_travel_booking_reference", replaces_travel_booking_reference),
            ):
                if value is not None and not isinstance(value, str):
                    raise DeskError("INVALID_ARGUMENT", f"{name} must be a string", name)

            current = self._current_version(visit)
            parse_local(booked_arrival_local, "booked_arrival_local")
            if booked_arrival_local < current.arrival_not_before_local:
                raise DeskError(
                    "BOOKED_ARRIVAL_OUTSIDE_WINDOW",
                    f"booked_arrival_local {booked_arrival_local} is before the arrival window opens at "
                    f"{current.arrival_not_before_local}",
                    "booked_arrival_local",
                )
            if (
                current.arrival_not_after_local is not None
                and booked_arrival_local > current.arrival_not_after_local
            ):
                raise DeskError(
                    "BOOKED_ARRIVAL_OUTSIDE_WINDOW",
                    f"booked_arrival_local {booked_arrival_local} is after the arrival window closes at "
                    f"{current.arrival_not_after_local}",
                    "booked_arrival_local",
                )
            if booked_departure_local is not None:
                parse_local(booked_departure_local, "booked_departure_local")
                if (
                    current.departure_not_before_local is not None
                    and booked_departure_local < current.departure_not_before_local
                ):
                    raise DeskError(
                        "BOOKED_DEPARTURE_OUTSIDE_WINDOW",
                        f"booked_departure_local {booked_departure_local} is before the departure window "
                        f"opens at {current.departure_not_before_local}",
                        "booked_departure_local",
                    )
                if booked_departure_local > current.departure_not_after_local:
                    raise DeskError(
                        "BOOKED_DEPARTURE_OUTSIDE_WINDOW",
                        f"booked_departure_local {booked_departure_local} is after the departure window "
                        f"closes at {current.departure_not_after_local}",
                        "booked_departure_local",
                    )
            parse_date(lodging_check_in_date, "lodging_check_in_date")
            parse_date(lodging_check_out_date, "lodging_check_out_date")
            if lodging_check_out_date <= lodging_check_in_date:
                raise DeskError(
                    "INVALID_LODGING_DATES",
                    f"lodging_check_out_date {lodging_check_out_date} must be later than "
                    f"lodging_check_in_date {lodging_check_in_date}",
                    "lodging_check_out_date",
                )
            for existing in self.config.travel_bookings.values():
                if existing.travel_booking_reference == travel_booking_reference:
                    raise DeskError(
                        "TRAVEL_BOOKING_ALREADY_MIRRORED",
                        f"Travel booking {travel_booking_reference} is already mirrored on visit "
                        f"{existing.visit_reference}",
                        "travel_booking_reference",
                    )

            mirrors = self._mirrors(visit.visit_reference)
            current_rows = [row for row in mirrors if row.booking_status == "CURRENT"]
            replaced: Optional[TravelBookingMirror] = None
            if replaces_travel_booking_reference is not None:
                for row in current_rows:
                    if row.travel_booking_reference == replaces_travel_booking_reference:
                        replaced = row
                if replaced is None:
                    raise DeskError(
                        "REPLACED_BOOKING_NOT_FOUND",
                        f"{replaces_travel_booking_reference} is not a CURRENT travel booking of visit "
                        f"{visit.visit_reference}",
                        "replaces_travel_booking_reference",
                    )
            elif current_rows:
                raise DeskError(
                    "REPLACEMENT_REQUIRED",
                    "visit already has a CURRENT travel booking "
                    f"{current_rows[0].travel_booking_reference}; name it in "
                    "replaces_travel_booking_reference to mirror a rebooking",
                    "replaces_travel_booking_reference",
                )

            row = TravelBookingMirror(
                travel_booking_reference=travel_booking_reference,
                visit_reference=visit.visit_reference,
                visit_version_number=visit.current_version_number,
                rail_description=rail_description,
                booked_arrival_local=booked_arrival_local,
                booked_arrival_at_utc=local_to_utc(booked_arrival_local, "booked_arrival_local"),
                booked_departure_local=booked_departure_local,
                booked_departure_at_utc=_utc_or_none(booked_departure_local, "booked_departure_local"),
                lodging_name=lodging_name,
                lodging_street_address=lodging_street_address,
                lodging_check_in_date=lodging_check_in_date,
                lodging_check_out_date=lodging_check_out_date,
                late_arrival_note=late_arrival_note,
                booking_status="CURRENT",
                replaces_travel_booking_reference=replaces_travel_booking_reference,
                received_at=self._now(),
            )
            event_reference, event_seq = self._next_event_reference()
            candidate = self.config.model_copy(deep=True)
            candidate.event_seq = event_seq
            if replaced is not None:
                updated_replaced = replaced.model_copy(deep=True)
                updated_replaced.booking_status = "REPLACED"
                candidate.travel_bookings[replaced.travel_booking_reference] = updated_replaced
            candidate.travel_bookings[row.travel_booking_reference] = row
            changed = ["travel_booking_reference", "booked_arrival_local", "lodging_street_address"]
            if replaces_travel_booking_reference is not None:
                changed.append("replaces_travel_booking_reference")
            candidate.visit_events[event_reference] = VisitEvent(
                event_reference=event_reference,
                event_kind="TRAVEL_BOOKING_MIRRORED",
                invitation_reference=visit.invitation_reference,
                visit_reference=visit.visit_reference,
                version_number=visit.current_version_number,
                occurred_at=self._now(),
                reason_code=None,
                note=late_arrival_note,
                changed_fields=changed,
            )
            self._commit(candidate)
            return self._mirror_row(row, current)
        except DeskError as exc:
            return exc.envelope()

    @tool
    def withdraw_visit(
        self, visit_reference: str, withdrawal_reason_code: str, withdrawal_note: str
    ) -> dict:
        """Terminate a visit reference, keeping every version, booking mirror and event readable.

        Args:
            visit_reference: ACTIVE visit to withdraw, e.g. VIS-2026-0001.
            withdrawal_reason_code: SPEAKER_CANCELLED, ENGAGEMENT_CANCELLED or ISSUED_IN_ERROR. Only
                ISSUED_IN_ERROR allows a replacement visit for the same invitation.
            withdrawal_note: Operator note explaining the withdrawal.

        Returns:
            dict: The withdrawn visit with withdrawn_at, the reason code and note, plus
            versions_preserved and travel_bookings_preserved; or an error envelope such as
            ALREADY_WITHDRAWN or INVALID_WITHDRAWAL_REASON_CODE.
        """
        try:
            visit = self._visit(visit_reference)
            if visit.visit_status == "WITHDRAWN":
                raise DeskError(
                    "ALREADY_WITHDRAWN",
                    f"Visit {visit.visit_reference} was withdrawn at {visit.withdrawn_at}",
                    "visit_reference",
                )
            _require_code(withdrawal_reason_code, WITHDRAWAL_REASON_CODES, "withdrawal_reason_code")
            _require_text(withdrawal_note, "withdrawal_note")

            updated = visit.model_copy(deep=True)
            updated.visit_status = "WITHDRAWN"
            updated.withdrawn_at = self._now()
            updated.withdrawal_reason_code = withdrawal_reason_code
            updated.withdrawal_note = withdrawal_note

            event_reference, event_seq = self._next_event_reference()
            candidate = self.config.model_copy(deep=True)
            candidate.event_seq = event_seq
            candidate.visits[visit.visit_reference] = updated
            candidate.visit_events[event_reference] = VisitEvent(
                event_reference=event_reference,
                event_kind="VISIT_WITHDRAWN",
                invitation_reference=visit.invitation_reference,
                visit_reference=visit.visit_reference,
                version_number=visit.current_version_number,
                occurred_at=self._now(),
                reason_code=withdrawal_reason_code,
                note=withdrawal_note,
                changed_fields=["visit_status", "withdrawn_at"],
            )
            self._commit(candidate)
            return {
                "visit_reference": updated.visit_reference,
                "invitation_reference": updated.invitation_reference,
                "speaker_reference": updated.speaker_reference,
                "engagement_name": updated.engagement_name,
                "visit_status": updated.visit_status,
                "current_version_number": updated.current_version_number,
                "issued_at": updated.issued_at,
                "withdrawn_at": updated.withdrawn_at,
                "withdrawal_reason_code": updated.withdrawal_reason_code,
                "withdrawal_note": updated.withdrawal_note,
                "versions_preserved": len(self._versions(updated.visit_reference)),
                "travel_bookings_preserved": len(self._mirrors(updated.visit_reference)),
            }
        except DeskError as exc:
            return exc.envelope()

    @tool
    def list_visit_events(
        self,
        invitation_reference: Optional[str] = None,
        visit_reference: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """Show the append-only audit trail for an invitation or a visit, oldest first.

        Args:
            invitation_reference: Return events for this invitation, including events written before
                any visit existed, e.g. INV-0001.
            visit_reference: Return events for this visit, e.g. VIS-2026-0001.
            limit: Maximum rows to return, 1-200; defaults to 50.

        Returns:
            dict: An events array of event_reference, event_kind, invitation_reference,
            visit_reference, version_number, occurred_at, reason_code, note and changed_fields, plus
            count; or an error envelope INVALID_FILTER when neither identifier is supplied.
        """
        try:
            for name, value in (
                ("invitation_reference", invitation_reference),
                ("visit_reference", visit_reference),
            ):
                if value is not None and not isinstance(value, str):
                    raise DeskError("INVALID_ARGUMENT", f"{name} must be a string", name)
            if invitation_reference is None and visit_reference is None:
                raise DeskError(
                    "INVALID_FILTER",
                    "supply invitation_reference or visit_reference",
                    "invitation_reference",
                )
            if isinstance(limit, bool) or not isinstance(limit, int):
                raise DeskError("INVALID_ARGUMENT", "limit must be an integer between 1 and 200", "limit")
            if limit < 1 or limit > 200:
                raise DeskError("INVALID_ARGUMENT", "limit must be between 1 and 200", "limit")
            rows = self._events_for(invitation_reference, visit_reference)[:limit]
            return {"events": [self._event_row(e) for e in rows], "count": len(rows)}
        except DeskError as exc:
            return exc.envelope()


# ---------------------------------------------------------------------------
# Runtime hooks
# ---------------------------------------------------------------------------


def advance(state: dict, new_time: str) -> dict:
    """Advance the environment clock; SpeakerDesk has no time-driven transitions of its own."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants an authoring Seed or Advance could break."""
    speakers = after.get("speakers", {}) or {}
    invitations = after.get("invitations", {}) or {}
    visits = after.get("visits", {}) or {}
    versions = after.get("visit_versions", {}) or {}
    bookings = after.get("travel_bookings", {}) or {}
    events = after.get("visit_events", {}) or {}

    for key, invitation in invitations.items():
        if invitation.get("speaker_reference") not in speakers:
            raise ValueError(
                f"invitation {key} field speaker_reference {invitation.get('speaker_reference')!r} names no "
                f"speaker; use one of {sorted(speakers)} or seed the speaker first"
            )
        if invitation.get("invitation_status") not in INVITATION_STATUSES:
            raise ValueError(
                f"invitation {key} field invitation_status {invitation.get('invitation_status')!r} is not one "
                f"of {INVITATION_STATUSES}"
            )
        dietary = invitation.get("dietary_code")
        if dietary is not None and dietary not in DIETARY_CODES:
            raise ValueError(f"invitation {key} field dietary_code {dietary!r} is not one of {DIETARY_CODES}")
        access = invitation.get("accessibility_code")
        if access is not None and access not in ACCESSIBILITY_CODES:
            raise ValueError(
                f"invitation {key} field accessibility_code {access!r} is not one of {ACCESSIBILITY_CODES}"
            )
        for kind in invitation.get("invited_meeting_kinds", []) or []:
            if kind not in MEETING_KINDS:
                raise ValueError(f"invitation {key} field invited_meeting_kinds holds {kind!r}, not one of {MEETING_KINDS}")
        visit_reference = invitation.get("visit_reference")
        if visit_reference is not None and visit_reference not in visits:
            raise ValueError(
                f"invitation {key} field visit_reference {visit_reference!r} names no visit; issue it with "
                "issue_visit instead of authoring it"
            )

    for key, visit in visits.items():
        if visit.get("invitation_reference") not in invitations:
            raise ValueError(
                f"visit {key} field invitation_reference {visit.get('invitation_reference')!r} names no invitation"
            )
        if visit.get("speaker_reference") not in speakers:
            raise ValueError(f"visit {key} field speaker_reference {visit.get('speaker_reference')!r} names no speaker")
        rows = versions.get(key, []) or []
        numbers = [row.get("version_number") for row in rows]
        if sorted(numbers) != list(range(1, len(numbers) + 1)):
            raise ValueError(
                f"visit {key} field versions must be numbered 1..{len(numbers)} without gaps, got {numbers}"
            )
        if visit.get("current_version_number") not in numbers:
            raise ValueError(
                f"visit {key} field current_version_number {visit.get('current_version_number')!r} names no "
                f"stored version; stored versions are {numbers}"
            )

    for key, row in bookings.items():
        if row.get("visit_reference") not in visits:
            raise ValueError(
                f"travel booking {key} field visit_reference {row.get('visit_reference')!r} names no visit"
            )
        if row.get("booking_status") not in ("CURRENT", "REPLACED"):
            raise ValueError(
                f"travel booking {key} field booking_status {row.get('booking_status')!r} must be CURRENT or REPLACED"
            )

    for key, event in events.items():
        if event.get("invitation_reference") not in invitations:
            raise ValueError(
                f"visit event {key} field invitation_reference {event.get('invitation_reference')!r} names no invitation"
            )
        visit_reference = event.get("visit_reference")
        if visit_reference is not None and visit_reference not in visits:
            raise ValueError(f"visit event {key} field visit_reference {visit_reference!r} names no visit")


TOOL_CLASS = SpeakerDesk
