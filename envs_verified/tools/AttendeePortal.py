"""AttendeePortal: the invitee's self-service portal for the 2026 Watershed Practice Forum.

One signed-in invitee reads the published schedule mirror, registers or joins a
waitlist, withdraws, declares dietary and accessibility codes and reads her own
registration status. Every record is hers; no tool accepts another invitee.
"""

from datetime import datetime
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

MeetingKind = Literal["KEYNOTE", "ROUNDTABLE", "BRIEFING"]
MeetingStatus = Literal["SCHEDULED", "CANCELLED"]
DietaryCode = Literal["NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"]
AccessibilityCode = Literal["NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER"]
RegistrationStatus = Literal["CONFIRMED", "WAITLISTED", "WITHDRAWN"]
WithdrawalReason = Literal["SCHEDULE_CONFLICT", "MEETING_CANCELLED", "NO_LONGER_ATTENDING"]

MEETING_KINDS = ("KEYNOTE", "ROUNDTABLE", "BRIEFING")
MEETING_STATUSES = ("SCHEDULED", "CANCELLED")
DIETARY_CODES = ("NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE")
ACCESSIBILITY_CODES = ("NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER")
REGISTRATION_STATUSES = ("CONFIRMED", "WAITLISTED", "WITHDRAWN")
WITHDRAWAL_REASONS = ("SCHEDULE_CONFLICT", "MEETING_CANCELLED", "NO_LONGER_ATTENDING")
REGISTRATION_REFUSALS = (
    "NO_PLACES_NO_WAITLIST",
    "REGISTRATION_CLOSED",
    "NO_AVAILABILITY_READ",
    "UNKNOWN_SESSION",
    "SUPERSEDED_SCHEDULE_VERSION",
    "INVALID_CODE",
    "DUPLICATE_REGISTRATION",
    "MEETING_CANCELLED",
)
TIME_ZONE = "America/Indiana/Indianapolis"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"


class Meeting(BaseModel):
    """One meeting carried by a mirrored published schedule version."""

    session_reference: str = Field(description="Shared SessionBoard session reference, e.g. WPF-RT-01.")
    kind: MeetingKind = Field(description="KEYNOTE, ROUNDTABLE or BRIEFING.")
    local_start: str = Field(description="Local start, ISO-8601 with the Indianapolis offset.")
    local_end: str = Field(description="Local end, ISO-8601 with the Indianapolis offset.")
    room_name: Optional[str] = Field(default=None, description="Room name, null while no room booking is pinned.")
    room_booking_reference: Optional[str] = Field(default=None, description="Cited VenueBook reference, when pinned.")
    confirmed_places: Optional[int] = Field(default=None, description="Confirmed places the version states, else null.")
    status: MeetingStatus = Field(default="SCHEDULED", description="SCHEDULED or CANCELLED.")


class ScheduleMirror(BaseModel):
    """Immutable mirror of exactly one published SessionBoard schedule version."""

    version_number: int = Field(description="Shared schedule version number; unique and never reused.")
    published_at: str = Field(description="Instant the program manager published this version.")
    meetings: List[Meeting] = Field(default_factory=list, description="Meetings carried by the version.")


class AvailabilityRead(BaseModel):
    """Mirror of the registration coordinator's roster fact for one session."""

    read_reference: str = Field(description="Portal-local reference of this roster read.")
    session_reference: str = Field(description="Session the roster fact covers.")
    places: int = Field(ge=0, description="Total places stated for the session.")
    confirmed_count: int = Field(ge=0, description="Participants stated as already confirmed.")
    held_count: int = Field(ge=0, description="Places withheld from invitee registration.")
    waitlist_count: int = Field(ge=0, description="Invitees stated as waitlisted.")
    registration_open: bool = Field(description="Whether registrations are currently accepted.")
    waitlist_open: bool = Field(description="Whether waitlist joins are currently accepted.")
    as_of: str = Field(description="Instant at which the coordinator stated the fact.")
    source_roster_reference: str = Field(description="Opaque coordinator roster or headcount reference.")
    waitlist_position: Optional[int] = Field(default=None, description="Her 1-based waitlist position when stated.")


class InviteeProfile(BaseModel):
    """The signed-in invitee's own portal account."""

    invitee_reference: str = Field(description="Portal-local invitee reference, fixed at seed.")
    display_name: str = Field(description="Her name as shown in her own portal.")
    email: str = Field(description="Her contact email.")
    affiliation: str = Field(description="Her organization or agency.")
    updated_at: str = Field(description="Instant of the last profile change.")


class Registration(BaseModel):
    """The invitee's own registration for one session."""

    registration_reference: str = Field(description="Portal-local reference, minted once and never reused.")
    invitee_reference: str = Field(description="The invitee the registration belongs to.")
    session_reference: str = Field(description="Session registered for, as published in the schedule mirror.")
    schedule_version_number: int = Field(description="Schedule version current when she registered.")
    status: RegistrationStatus = Field(description="CONFIRMED, WAITLISTED or WITHDRAWN.")
    waitlist_position: Optional[int] = Field(default=None, description="1-based position while WAITLISTED, else null.")
    registered_at: str = Field(description="Instant of registration, taken from current_time.")
    withdrawn_at: Optional[str] = Field(default=None, description="Instant of withdrawal, null unless WITHDRAWN.")
    withdrawal_reason: Optional[WithdrawalReason] = Field(default=None, description="Stated withdrawal reason, if any.")
    current_statement_version: int = Field(description="Version number of the live dietary/accessibility declaration.")


class StatementVersion(BaseModel):
    """One numbered dietary and accessibility declaration on a registration."""

    registration_reference: str = Field(description="The registration this declaration belongs to.")
    version_number: int = Field(ge=1, description="1 at registration, incremented by each correction.")
    dietary_code: DietaryCode = Field(description="Exact shared dietary code.")
    accessibility_code: AccessibilityCode = Field(description="Exact shared accessibility code.")
    recorded_at: str = Field(description="Instant this version was recorded.")
    superseded_by_version: Optional[int] = Field(default=None, description="Version that replaced this one, else null.")


def _opening_profile() -> InviteeProfile:
    return InviteeProfile(
        invitee_reference="INV-2026-0001",
        display_name="Maya Ellison",
        email="m.ellison@hoosierrivers.org",
        affiliation="Hoosier Rivers Coalition",
        updated_at="2026-07-20T10:00:00-04:00",
    )


def _opening_schedules() -> Dict[str, ScheduleMirror]:
    version = ScheduleMirror(
        version_number=1,
        published_at="2026-07-18T16:00:00-04:00",
        meetings=[
            Meeting(
                session_reference="WPF-KEY-01",
                kind="KEYNOTE",
                local_start="2026-08-07T09:00:00-04:00",
                local_end="2026-08-07T10:00:00-04:00",
                room_name=None,
                room_booking_reference=None,
                confirmed_places=40,
                status="SCHEDULED",
            ),
            Meeting(
                session_reference="WPF-RT-01",
                kind="ROUNDTABLE",
                local_start="2026-08-07T12:30:00-04:00",
                local_end="2026-08-07T13:30:00-04:00",
                room_name=None,
                room_booking_reference=None,
                confirmed_places=20,
                status="SCHEDULED",
            ),
        ],
    )
    return {str(version.version_number): version}


def _opening_reads() -> Dict[str, AvailabilityRead]:
    keynote = AvailabilityRead(
        read_reference="AVR-2026-0001",
        session_reference="WPF-KEY-01",
        places=40,
        confirmed_count=0,
        held_count=0,
        waitlist_count=0,
        registration_open=True,
        waitlist_open=False,
        as_of="2026-07-20T10:00:00-04:00",
        source_roster_reference="GL-ROSTER-2026-0720-01",
        waitlist_position=None,
    )
    roundtable = AvailabilityRead(
        read_reference="AVR-2026-0002",
        session_reference="WPF-RT-01",
        places=20,
        confirmed_count=18,
        held_count=2,
        waitlist_count=3,
        registration_open=True,
        waitlist_open=True,
        as_of="2026-07-20T10:00:00-04:00",
        source_roster_reference="GL-ROSTER-2026-0720-02",
        waitlist_position=None,
    )
    return {key.read_reference: key for key in (keynote, roundtable)}


class AttendeePortalState(BaseModel):
    """Complete portal state: one invitee, mirrored schedule, roster reads and her records."""

    current_time: str = Field(default=OPENING_INSTANT, description="Current instant in state; the runtime advances it.")
    profile: InviteeProfile = Field(default_factory=_opening_profile)
    schedule_versions: Dict[str, ScheduleMirror] = Field(default_factory=_opening_schedules)
    availability_reads: Dict[str, AvailabilityRead] = Field(default_factory=_opening_reads)
    registrations: Dict[str, Registration] = Field(default_factory=dict)
    statements: Dict[str, StatementVersion] = Field(default_factory=dict)
    registration_seq: int = Field(default=0, ge=0, description="Last issued registration sequence number.")
    availability_read_seq: int = Field(default=2, ge=0, description="Last issued roster read sequence number.")


DATABASE_SCHEMA = [
    Meeting,
    ScheduleMirror,
    AvailabilityRead,
    InviteeProfile,
    Registration,
    StatementVersion,
    AttendeePortalState,
]

AUTHORING_POLICY = {
    "seed": ["/profile", "/schedule_versions", "/availability_reads"],
    "advance": ["/availability_reads"],
    "protected": ["/profile/invitee_reference", "/registrations", "/statements"],
    "collections": {
        "/schedule_versions": {"key": "version_number"},
        "/availability_reads": {"key": "read_reference", "counter": "/availability_read_seq", "counter_prefix": "AVR-2026-"},
    },
}


def _error(status: int, code: str, description: str, field: Optional[str] = None) -> dict:
    body = {"status_code": status, "error": code, "error_description": description}
    if field is not None:
        body["field"] = field
    return body


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _aware(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a UTC offset")
    return parsed


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states that break the portal's links, copies or committed history."""
    before_profile = before.get("profile") or {}
    after_profile = after.get("profile") or {}
    if before_profile and after_profile.get("invitee_reference") != before_profile.get("invitee_reference"):
        raise ValueError(
            "profile.invitee_reference is fixed at INV-2026-0001; the signed-in invitee cannot be rebound."
        )

    before_versions = before.get("schedule_versions") or {}
    after_versions = after.get("schedule_versions") or {}
    for key, row in before_versions.items():
        if after_versions.get(key) != row:
            raise ValueError(
                f"schedule_versions['{key}'] is immutable: a schedule change must arrive as a new version_number, "
                f"so version {key} must stay exactly as published."
            )

    before_reads = before.get("availability_reads") or {}
    after_reads = after.get("availability_reads") or {}
    for key, row in before_reads.items():
        if after_reads.get(key) != row:
            raise ValueError(
                f"availability_reads['{key}'] is immutable: a newer roster fact must arrive as a new read, "
                f"so the read as of {row.get('as_of')} must stay exactly as stated."
            )
    latest_before: Dict[str, datetime] = {}
    for row in before_reads.values():
        session = row.get("session_reference")
        stamp = _aware(row.get("as_of", ""))
        if session not in latest_before or stamp > latest_before[session]:
            latest_before[session] = stamp
    for key, row in after_reads.items():
        if key in before_reads:
            continue
        session = row.get("session_reference")
        places = row.get("places")
        confirmed = row.get("confirmed_count")
        held = row.get("held_count")
        if not all(_is_int(value) for value in (places, confirmed, held)):
            raise ValueError(f"availability_reads['{key}'] must state integer places, confirmed_count and held_count.")
        if min(places, confirmed, held) < 0 or confirmed + held > places:
            raise ValueError(
                f"availability_reads['{key}'] for {session} is inconsistent: confirmed_count {confirmed} + "
                f"held_count {held} must not exceed places {places}."
            )
        stamp = _aware(row.get("as_of", ""))
        previous = latest_before.get(session)
        if previous is not None and stamp <= previous:
            raise ValueError(
                f"availability_reads['{key}'] for {session} must have an as_of later than "
                f"{previous.isoformat()}, the latest read already held for that session."
            )

    after_statements = after.get("statements") or {}
    after_registrations = after.get("registrations") or {}
    for key, statement in after_statements.items():
        registration = after_registrations.get(statement.get("registration_reference"))
        if registration is None:
            raise ValueError(
                f"statements['{key}'] cites registration '{statement.get('registration_reference')}', which does not exist."
            )
    for key, registration in after_registrations.items():
        current = registration.get("current_statement_version")
        if not any(
            row.get("registration_reference") == key and row.get("version_number") == current
            for row in after_statements.values()
        ):
            raise ValueError(
                f"registrations['{key}'] points at statement version {current}, which is not present in statements."
            )
    if mode == "advance":
        before_registrations = before.get("registrations") or {}
        for key, row in before_registrations.items():
            if after_registrations.get(key) != row:
                raise ValueError(
                    f"registrations['{key}'] is her own record and only her portal calls may change it; "
                    f"Advance may only add availability_reads."
                )


class AttendeePortal:
    """Invitee self-service portal for the 2026 Watershed Practice Forum at Kettler Hall."""

    def __init__(self, config: dict):
        self.config = AttendeePortalState(**config)

    # ------------------------------------------------------------------ helpers
    def _invitee(self) -> str:
        return self.config.profile.invitee_reference

    def _current_version_number(self) -> Optional[int]:
        if not self.config.schedule_versions:
            return None
        return max(mirror.version_number for mirror in self.config.schedule_versions.values())

    def _current_version(self) -> Optional[ScheduleMirror]:
        number = self._current_version_number()
        if number is None:
            return None
        return self.config.schedule_versions.get(str(number))

    def _version(self, number: int) -> Optional[ScheduleMirror]:
        return self.config.schedule_versions.get(str(number))

    @staticmethod
    def _meeting_in(mirror: Optional[ScheduleMirror], session_reference: str) -> Optional[Meeting]:
        if mirror is None:
            return None
        for meeting in mirror.meetings:
            if meeting.session_reference == session_reference:
                return meeting
        return None

    def _latest_read(self, session_reference: str) -> Optional[AvailabilityRead]:
        candidates = [
            read
            for read in self.config.availability_reads.values()
            if read.session_reference == session_reference
        ]
        if not candidates:
            return None
        return max(candidates, key=lambda read: (_aware(read.as_of), read.read_reference))

    def _active_registration(self, session_reference: str) -> Optional[Registration]:
        for registration in self.config.registrations.values():
            if registration.session_reference == session_reference and registration.status in ("CONFIRMED", "WAITLISTED"):
                return registration
        return None

    def _statement_key(self, registration_reference: str, version_number: int) -> str:
        return f"{registration_reference}#{version_number:04d}"

    def _current_statement(self, registration: Registration) -> Optional[StatementVersion]:
        return self.config.statements.get(
            self._statement_key(registration.registration_reference, registration.current_statement_version)
        )

    def _statement_count(self, registration_reference: str) -> int:
        prefix = f"{registration_reference}#"
        return sum(1 for key in self.config.statements if key.startswith(prefix))

    @staticmethod
    def _open_places(read: AvailabilityRead) -> int:
        return read.places - read.confirmed_count - read.held_count

    def _paging(self, page, page_size):
        page = 1 if page is None else page
        page_size = 50 if page_size is None else page_size
        if not _is_int(page) or page < 1:
            return None, None, _error(400, "INVALID_PAGINATION", "page must be an integer of at least 1.", "page")
        if not _is_int(page_size) or page_size < 1 or page_size > 100:
            return None, None, _error(400, "INVALID_PAGINATION", "page_size must be an integer from 1 to 100.", "page_size")
        return page, page_size, None

    @staticmethod
    def _paginate(rows: List[dict], page: int, page_size: int):
        total = len(rows)
        page_count = (total + page_size - 1) // page_size if total else 0
        start = (page - 1) * page_size
        return rows[start:start + page_size], {
            "object_count": total,
            "page_number": page,
            "page_size": page_size,
            "page_count": page_count,
            "has_more_items": page < page_count,
        }

    def _profile_payload(self) -> dict:
        profile = self.config.profile
        return {
            "invitee_reference": profile.invitee_reference,
            "display_name": profile.display_name,
            "email": profile.email,
            "affiliation": profile.affiliation,
            "updated_at": profile.updated_at,
        }

    @staticmethod
    def _meeting_payload(meeting: Meeting) -> dict:
        return {
            "session_reference": meeting.session_reference,
            "kind": meeting.kind,
            "local_start": meeting.local_start,
            "local_end": meeting.local_end,
            "room_name": meeting.room_name,
            "room_booking_reference": meeting.room_booking_reference,
            "confirmed_places": meeting.confirmed_places,
            "status": meeting.status,
        }

    def _schedule_payload(self, mirror: ScheduleMirror) -> dict:
        return {
            "version_number": mirror.version_number,
            "published_at": mirror.published_at,
            "is_current": mirror.version_number == self._current_version_number(),
            "meetings": [self._meeting_payload(meeting) for meeting in mirror.meetings],
        }

    @staticmethod
    def _availability_payload(read: AvailabilityRead, include_source: bool = True) -> dict:
        payload = {
            "as_of": read.as_of,
            "places": read.places,
            "confirmed_count": read.confirmed_count,
            "held_count": read.held_count,
            "open_places": read.places - read.confirmed_count - read.held_count,
            "waitlist_count": read.waitlist_count,
            "waitlist_position": read.waitlist_position,
            "registration_open": read.registration_open,
            "waitlist_open": read.waitlist_open,
        }
        if include_source:
            payload["source_roster_reference"] = read.source_roster_reference
        return payload

    @staticmethod
    def _statement_payload(statement: StatementVersion) -> dict:
        return {
            "version_number": statement.version_number,
            "dietary_code": statement.dietary_code,
            "accessibility_code": statement.accessibility_code,
            "recorded_at": statement.recorded_at,
            "superseded_by_version": statement.superseded_by_version,
        }

    def _registration_payload(self, registration: Registration) -> dict:
        statement = self._current_statement(registration)
        return {
            "registration_reference": registration.registration_reference,
            "session_reference": registration.session_reference,
            "schedule_version_number": registration.schedule_version_number,
            "status": registration.status,
            "waitlist_position": registration.waitlist_position,
            "registered_at": registration.registered_at,
            "withdrawn_at": registration.withdrawn_at,
            "withdrawal_reason": registration.withdrawal_reason,
            "statement": self._statement_payload(statement) if statement else None,
        }

    def _meeting_changed(self, registration: Registration) -> bool:
        current_mirror = self._current_version()
        current = self._meeting_in(current_mirror, registration.session_reference)
        cited = self._meeting_in(self._version(registration.schedule_version_number), registration.session_reference)
        if current is None:
            return True
        if current.status == "CANCELLED":
            return True
        if cited is None:
            return True
        return (
            current.kind != cited.kind
            or current.local_start != cited.local_start
            or current.local_end != cited.local_end
            or current.room_name != cited.room_name
        )

    # ------------------------------------------------------------------- tools
    @tool
    def get_profile(self) -> dict:
        """Shows the signed-in invitee her own portal account.

        Returns the profile of the invitee fixed by this session: invitee_reference,
        display_name, email, affiliation and updated_at. Takes no identifier and never
        changes state.
        """
        return self._profile_payload()

    @tool
    def update_profile(
        self,
        display_name: Optional[str] = None,
        email: Optional[str] = None,
        affiliation: Optional[str] = None,
    ) -> dict:
        """Corrects fields on the signed-in invitee's own profile.

        Only the supplied fields are replaced and updated_at is stamped with the current
        instant; registrations, statements and schedule data are untouched.

        Args:
            display_name: New full name; must not be blank. Omit to leave unchanged.
            email: New contact email; must contain "@". Omit to leave unchanged.
            affiliation: New organization or agency; must not be blank. Omit to leave unchanged.

        Returns:
            The complete profile object, or an error envelope naming the offending field.
        """
        supplied = {
            "display_name": display_name,
            "email": email,
            "affiliation": affiliation,
        }
        if all(value is None for value in supplied.values()):
            return _error(
                400,
                "NO_FIELDS_TO_UPDATE",
                "Supply at least one of display_name, email or affiliation.",
            )
        for field, value in supplied.items():
            if value is None:
                continue
            if not isinstance(value, str):
                return _error(400, "INVALID_PROFILE_FIELD", f"{field} must be a string.", field)
            if field == "email":
                if "@" not in value:
                    return _error(400, "INVALID_PROFILE_FIELD", "email must contain an @ sign.", field)
            elif not value.strip():
                return _error(400, "INVALID_PROFILE_FIELD", f"{field} must not be empty.", field)
        profile = self.config.profile
        updated = profile.model_dump()
        for field, value in supplied.items():
            if value is not None:
                updated[field] = value
        updated["updated_at"] = self.config.current_time
        self.config.profile = InviteeProfile(**updated)
        return self._profile_payload()

    @tool
    def get_reference_data(self) -> dict:
        """Serves the closed catalogues and forum facts the portal enforces.

        Returns time_zone, utc_offset, forum_dates, meeting_kinds, dietary_codes,
        accessibility_codes, registration_statuses, withdrawal_reasons and
        registration_refusal_reasons exactly as matched (case-sensitive, no aliases).
        Takes no parameters and never changes state.
        """
        return {
            "time_zone": TIME_ZONE,
            "utc_offset": "-04:00",
            "forum_dates": ["2026-08-06", "2026-08-07"],
            "meeting_kinds": list(MEETING_KINDS),
            "dietary_codes": list(DIETARY_CODES),
            "accessibility_codes": list(ACCESSIBILITY_CODES),
            "registration_statuses": list(REGISTRATION_STATUSES),
            "withdrawal_reasons": list(WITHDRAWAL_REASONS),
            "registration_refusal_reasons": list(REGISTRATION_REFUSALS),
        }

    @tool
    def list_schedule_versions(self, page: Optional[int] = None, page_size: Optional[int] = None) -> dict:
        """Lists every mirrored published schedule version, newest first.

        Rows carry the version number, published_at, a derived is_current flag (true only
        for the highest version held) and meeting_count; use get_schedule for the meetings.

        Args:
            page: 1-based page number; defaults to 1.
            page_size: Rows per page from 1 to 100; defaults to 50.

        Returns:
            A pagination object and a schedule_versions array; a page past the last returns
            an empty array with object_count unchanged.
        """
        page, page_size, refusal = self._paging(page, page_size)
        if refusal is not None:
            return refusal
        current = self._current_version_number()
        ordered = sorted(self.config.schedule_versions.values(), key=lambda mirror: mirror.version_number, reverse=True)
        rows = [
            {
                "version_number": mirror.version_number,
                "published_at": mirror.published_at,
                "is_current": mirror.version_number == current,
                "meeting_count": len(mirror.meetings),
            }
            for mirror in ordered
        ]
        rows, pagination = self._paginate(rows, page, page_size)
        return {"pagination": pagination, "schedule_versions": rows}

    @tool
    def get_schedule(self, version_number: Optional[int] = None) -> dict:
        """Returns one mirrored published schedule version in full.

        Args:
            version_number: Schedule version to read; omit for the current version.

        Returns:
            version_number, published_at, is_current and the meetings array with each
            session_reference, kind, local times, room fields, confirmed_places and status.
            An unknown version is refused with UNKNOWN_SCHEDULE_VERSION.
        """
        if version_number is None:
            mirror = self._current_version()
            if mirror is None:
                return _error(404, "UNKNOWN_SCHEDULE_VERSION", "No published schedule version is mirrored yet.")
            return self._schedule_payload(mirror)
        if not _is_int(version_number):
            return _error(400, "INVALID_ARGUMENT", "version_number must be an integer.", "version_number")
        mirror = self._version(version_number)
        if mirror is None:
            return _error(
                400,
                "UNKNOWN_SCHEDULE_VERSION",
                f"No mirrored schedule version {version_number} exists.",
                "version_number",
            )
        return self._schedule_payload(mirror)

    def _my_registration_summary(self, session_reference: str) -> Optional[dict]:
        registration = self._active_registration(session_reference)
        if registration is None:
            return None
        return {
            "registration_reference": registration.registration_reference,
            "status": registration.status,
            "waitlist_position": registration.waitlist_position,
            "schedule_version_number": registration.schedule_version_number,
        }

    @tool
    def list_meetings(
        self,
        version_number: Optional[int] = None,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Lists the meetings of a published schedule version with availability and her standing.

        Each row carries the meeting fields plus availability from the governing roster read
        (with computed open_places; null when no read exists) and my_registration, her active
        registration summary for that session or null.

        Args:
            version_number: Version whose meetings to list; omit for the current version.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page from 1 to 100; defaults to 50.

        Returns:
            A pagination object and a meetings array; an unknown version_number is refused
            with UNKNOWN_SCHEDULE_VERSION.
        """
        page, page_size, refusal = self._paging(page, page_size)
        if refusal is not None:
            return refusal
        if version_number is None:
            mirror = self._current_version()
            if mirror is None:
                return _error(404, "UNKNOWN_SCHEDULE_VERSION", "No published schedule version is mirrored yet.")
        else:
            if not _is_int(version_number):
                return _error(400, "INVALID_ARGUMENT", "version_number must be an integer.", "version_number")
            mirror = self._version(version_number)
            if mirror is None:
                return _error(
                    400,
                    "UNKNOWN_SCHEDULE_VERSION",
                    f"No mirrored schedule version {version_number} exists.",
                    "version_number",
                )
        rows = []
        for meeting in mirror.meetings:
            row = self._meeting_payload(meeting)
            read = self._latest_read(meeting.session_reference)
            row["availability"] = self._availability_payload(read) if read is not None else None
            row["my_registration"] = self._my_registration_summary(meeting.session_reference)
            rows.append(row)
        rows, pagination = self._paginate(rows, page, page_size)
        return {"pagination": pagination, "meetings": rows}

    @tool
    def get_meeting(self, session_reference: str) -> dict:
        """Returns one meeting of the current published schedule version with her standing.

        Args:
            session_reference: Session reference as listed by list_meetings, e.g. WPF-RT-01.

        Returns:
            The meeting as currently published with schedule_version_number, availability from
            the governing roster read (null when none), my_registration and
            versions_where_meeting_appears. A reference not in the current version is refused
            with UNKNOWN_SESSION.
        """
        if not isinstance(session_reference, str):
            return _error(400, "INVALID_ARGUMENT", "session_reference must be a string.", "session_reference")
        current = self._current_version()
        meeting = self._meeting_in(current, session_reference)
        if meeting is None or current is None:
            return _error(
                404,
                "UNKNOWN_SESSION",
                f"Session reference {session_reference} is not in the current published schedule version.",
                "session_reference",
            )
        payload = self._meeting_payload(meeting)
        payload = {"session_reference": payload.pop("session_reference"),
                   "schedule_version_number": current.version_number,
                   **payload}
        read = self._latest_read(session_reference)
        payload["availability"] = self._availability_payload(read) if read is not None else None
        payload["my_registration"] = self._my_registration_summary(session_reference)
        payload["versions_where_meeting_appears"] = sorted(
            mirror.version_number
            for mirror in self.config.schedule_versions.values()
            if self._meeting_in(mirror, session_reference) is not None
        )
        return payload

    def _parse_meeting(self, raw, position: int):
        if not isinstance(raw, dict):
            return None, _error(
                400,
                "INVALID_MEETING",
                f"meetings[{position}] must be an object with session_reference, kind, local_start and local_end.",
                "meetings",
            )
        session_reference = raw.get("session_reference")
        if not isinstance(session_reference, str) or not session_reference.strip():
            return None, _error(
                400,
                "INVALID_MEETING",
                f"meetings[{position}].session_reference must be a non-empty string.",
                "meetings",
            )
        kind = raw.get("kind")
        if kind not in MEETING_KINDS:
            return None, _error(
                400,
                "INVALID_CODE",
                f"meetings[{position}].kind must be one of {', '.join(MEETING_KINDS)}; codes are case-sensitive.",
                "meetings",
            )
        status = raw.get("status", "SCHEDULED")
        if status not in MEETING_STATUSES:
            return None, _error(
                400,
                "INVALID_CODE",
                f"meetings[{position}].status must be one of {', '.join(MEETING_STATUSES)}; codes are case-sensitive.",
                "meetings",
            )
        local_start = raw.get("local_start")
        local_end = raw.get("local_end")
        try:
            start_instant = _aware(local_start) if isinstance(local_start, str) else None
            end_instant = _aware(local_end) if isinstance(local_end, str) else None
        except ValueError:
            return None, _error(
                400,
                "INVALID_MEETING_WINDOW",
                f"meetings[{position}] local_start and local_end must be ISO-8601 instants carrying an offset.",
                "meetings",
            )
        if start_instant is None or end_instant is None:
            return None, _error(
                400,
                "INVALID_MEETING_WINDOW",
                f"meetings[{position}] local_start and local_end must be ISO-8601 instants carrying an offset.",
                "meetings",
            )
        if end_instant <= start_instant:
            return None, _error(
                400,
                "INVALID_MEETING_WINDOW",
                f"meetings[{position}].local_end must be after local_start ({local_start}).",
                "meetings",
            )
        room_name = raw.get("room_name")
        if room_name is not None and not isinstance(room_name, str):
            return None, _error(400, "INVALID_MEETING", f"meetings[{position}].room_name must be a string or null.", "meetings")
        room_reference = raw.get("room_booking_reference")
        if room_reference is not None and not isinstance(room_reference, str):
            return None, _error(
                400,
                "INVALID_MEETING",
                f"meetings[{position}].room_booking_reference must be a string or null.",
                "meetings",
            )
        confirmed_places = raw.get("confirmed_places")
        if confirmed_places is not None and (not _is_int(confirmed_places) or confirmed_places < 0):
            return None, _error(
                400,
                "INVALID_MEETING",
                f"meetings[{position}].confirmed_places must be a whole number of at least 0, or null.",
                "meetings",
            )
        try:
            meeting = Meeting(
                session_reference=session_reference,
                kind=kind,
                local_start=local_start,
                local_end=local_end,
                room_name=room_name,
                room_booking_reference=room_reference,
                confirmed_places=confirmed_places,
                status=status,
            )
        except Exception:
            return None, _error(400, "INVALID_MEETING", f"meetings[{position}] could not be accepted as published.", "meetings")
        return meeting, None

    @tool
    def import_schedule_version(
        self,
        version_number: int,
        published_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        meetings: List[Dict[str, Union[str, int, bool, None]]],
    ) -> dict:
        """Mirrors one program manager's published SessionBoard schedule version immutably.

        The new mirror becomes the current version; an earlier version stays readable as
        superseded. Nothing is stored when the request is refused.

        Args:
            version_number: Published version number; must not already be mirrored.
            published_at: ISO-8601 instant with offset when it was published; not later than
                the current instant.
            meetings: Objects with session_reference, kind (KEYNOTE|ROUNDTABLE|BRIEFING),
                local_start and local_end (ISO-8601 with offset, end after start), optional
                room_name, room_booking_reference, confirmed_places and status
                (SCHEDULED|CANCELLED, default SCHEDULED).

        Returns:
            The stored version in the get_schedule shape, or an error envelope such as
            DUPLICATE_SCHEDULE_VERSION, PUBLISHED_AT_IN_FUTURE, INVALID_CODE,
            INVALID_MEETING_WINDOW or CONFLICTING_SESSION_ENTRY.
        """
        if not _is_int(version_number) or version_number < 1:
            return _error(400, "INVALID_ARGUMENT", "version_number must be a whole number of at least 1.", "version_number")
        if str(version_number) in self.config.schedule_versions:
            return _error(
                409,
                "DUPLICATE_SCHEDULE_VERSION",
                f"Schedule version {version_number} is already mirrored.",
                "version_number",
            )
        if not isinstance(published_at, str):
            return _error(400, "INVALID_ARGUMENT", "published_at must be an ISO-8601 instant with offset.", "published_at")
        try:
            published_instant = _aware(published_at)
        except ValueError:
            return _error(400, "INVALID_ARGUMENT", "published_at must be an ISO-8601 instant with offset.", "published_at")
        if published_instant > _aware(self.config.current_time):
            return _error(
                400,
                "PUBLISHED_AT_IN_FUTURE",
                f"published_at {published_at} is later than the current instant {self.config.current_time}.",
                "published_at",
            )
        if not isinstance(meetings, list):
            return _error(400, "INVALID_ARGUMENT", "meetings must be an array of meeting objects.", "meetings")
        parsed: List[Meeting] = []
        seen: Dict[str, Meeting] = {}
        for position, raw in enumerate(meetings):
            meeting, refusal = self._parse_meeting(raw, position)
            if refusal is not None:
                return refusal
            if meeting.session_reference in seen:
                return _error(
                    409,
                    "CONFLICTING_SESSION_ENTRY",
                    f"session_reference {meeting.session_reference} appears more than once in schedule version "
                    f"{version_number}; publish it once with its kind, time and room.",
                    "meetings",
                )
            seen[meeting.session_reference] = meeting
            parsed.append(meeting)
        try:
            mirror = ScheduleMirror(version_number=version_number, published_at=published_at, meetings=parsed)
        except Exception:
            return _error(400, "INVALID_ARGUMENT", "The supplied schedule version could not be accepted.", "meetings")
        self.config.schedule_versions[str(version_number)] = mirror
        return self._schedule_payload(mirror)

    def _next_read_reference(self) -> str:
        taken = set(self.config.availability_reads)
        sequence = self.config.availability_read_seq
        for reference in taken:
            if reference.startswith("AVR-2026-"):
                suffix = reference[len("AVR-2026-"):]
                if suffix.isdigit():
                    sequence = max(sequence, int(suffix))
        candidate = sequence + 1
        while f"AVR-2026-{candidate:04d}" in taken:
            candidate += 1
        return f"AVR-2026-{candidate:04d}"

    @tool
    def import_availability_read(
        self,
        session_reference: str,
        places: int,
        confirmed_count: int,
        held_count: int,
        waitlist_count: int,
        registration_open: bool,
        waitlist_open: bool,
        as_of: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        source_roster_reference: str,
        waitlist_position: Optional[int] = None,
    ) -> dict:
        """Mirrors the registration coordinator's roster fact as the governing availability read.

        The new read governs later registration decisions for that session and never rewrites
        an existing registration's status; a stated waitlist_position is copied onto her active
        WAITLISTED registration. Nothing is stored when the request is refused.

        Args:
            session_reference: Session the fact covers, as published in the current version.
            places: Total places stated; not more than the current version's confirmed_places.
            confirmed_count: Participants stated as already confirmed.
            held_count: Places withheld from invitee registration (speaker, panelists).
            waitlist_count: Invitees stated as waitlisted.
            registration_open: Whether registrations are currently accepted.
            waitlist_open: Whether waitlist joins are currently accepted.
            as_of: ISO-8601 instant with offset of the coordinator's statement; later than the
                previous read for this session and not later than the current instant.
            source_roster_reference: The coordinator's roster or headcount reference, e.g.
                GL-ROSTER-2026-0720-02.
            waitlist_position: Her 1-based waitlist position when the coordinator states it.

        Returns:
            The stored read with computed open_places and superseded_as_of, or an error envelope
            such as UNKNOWN_SESSION, STALE_AVAILABILITY_READ, AS_OF_IN_FUTURE,
            INCONSISTENT_COUNTS or PLACES_EXCEED_SCHEDULE_CAPACITY.
        """
        current = self._current_version()
        if not isinstance(session_reference, str) or self._meeting_in(current, session_reference) is None:
            return _error(
                404,
                "UNKNOWN_SESSION",
                f"Session reference {session_reference} is not in the current published schedule version.",
                "session_reference",
            )
        counts = {
            "places": places,
            "confirmed_count": confirmed_count,
            "held_count": held_count,
            "waitlist_count": waitlist_count,
        }
        for field, value in counts.items():
            if not _is_int(value) or value < 0:
                return _error(
                    400,
                    "INCONSISTENT_COUNTS",
                    f"{field} must be a whole number of at least 0.",
                    field,
                )
        if confirmed_count + held_count > places:
            return _error(
                400,
                "INCONSISTENT_COUNTS",
                f"confirmed_count {confirmed_count} + held_count {held_count} exceeds places {places}.",
                "confirmed_count",
            )
        if not isinstance(registration_open, bool) or not isinstance(waitlist_open, bool):
            return _error(400, "INVALID_ARGUMENT", "registration_open and waitlist_open must be booleans.", "registration_open")
        if not isinstance(source_roster_reference, str) or not source_roster_reference.strip():
            return _error(
                400,
                "INVALID_ARGUMENT",
                "source_roster_reference must be a non-empty coordinator reference.",
                "source_roster_reference",
            )
        if waitlist_position is not None and (not _is_int(waitlist_position) or waitlist_position < 1):
            return _error(400, "INVALID_CODE", "waitlist_position must be a whole number of at least 1.", "waitlist_position")
        if not isinstance(as_of, str):
            return _error(400, "INVALID_ARGUMENT", "as_of must be an ISO-8601 instant with offset.", "as_of")
        try:
            as_of_instant = _aware(as_of)
        except ValueError:
            return _error(400, "INVALID_ARGUMENT", "as_of must be an ISO-8601 instant with offset.", "as_of")
        if as_of_instant > _aware(self.config.current_time):
            return _error(
                400,
                "AS_OF_IN_FUTURE",
                f"as_of {as_of} is later than the current instant {self.config.current_time}.",
                "as_of",
            )
        latest = self._latest_read(session_reference)
        if latest is not None and as_of_instant <= _aware(latest.as_of):
            return _error(
                409,
                "STALE_AVAILABILITY_READ",
                f"as_of must be later than the latest read for this session ({latest.as_of}).",
                "as_of",
            )
        published_places = self._meeting_in(current, session_reference).confirmed_places
        if published_places is not None and places > published_places:
            return _error(
                400,
                "PLACES_EXCEED_SCHEDULE_CAPACITY",
                f"places {places} exceeds the {published_places} places the current schedule version publishes for "
                f"{session_reference}.",
                "places",
            )
        read_reference = self._next_read_reference()
        try:
            read = AvailabilityRead(
                read_reference=read_reference,
                session_reference=session_reference,
                places=places,
                confirmed_count=confirmed_count,
                held_count=held_count,
                waitlist_count=waitlist_count,
                registration_open=registration_open,
                waitlist_open=waitlist_open,
                as_of=as_of,
                source_roster_reference=source_roster_reference,
                waitlist_position=waitlist_position,
            )
        except Exception:
            return _error(400, "INVALID_ARGUMENT", "The supplied roster read could not be accepted.", "session_reference")
        self.config.availability_reads[read_reference] = read
        self.config.availability_read_seq = int(read_reference[len("AVR-2026-"):])
        if waitlist_position is not None:
            for key, registration in list(self.config.registrations.items()):
                if registration.session_reference == session_reference and registration.status == "WAITLISTED":
                    updated = registration.model_dump()
                    updated["waitlist_position"] = waitlist_position
                    self.config.registrations[key] = Registration(**updated)
        payload = {"session_reference": session_reference, "as_of": read.as_of}
        payload.update(
            {
                "places": read.places,
                "confirmed_count": read.confirmed_count,
                "held_count": read.held_count,
                "open_places": self._open_places(read),
                "waitlist_count": read.waitlist_count,
                "waitlist_position": read.waitlist_position,
                "registration_open": read.registration_open,
                "waitlist_open": read.waitlist_open,
                "source_roster_reference": read.source_roster_reference,
                "read_reference": read.read_reference,
                "superseded_as_of": latest.as_of if latest is not None else None,
            }
        )
        return payload

    def _next_registration_reference(self) -> str:
        taken = set(self.config.registrations)
        sequence = self.config.registration_seq
        for reference in taken:
            if reference.startswith("REG-2026-"):
                suffix = reference[len("REG-2026-"):]
                if suffix.isdigit():
                    sequence = max(sequence, int(suffix))
        candidate = sequence + 1
        while f"REG-2026-{candidate:04d}" in taken:
            candidate += 1
        return f"REG-2026-{candidate:04d}"

    @tool
    def register_for_meeting(
        self,
        session_reference: str,
        schedule_version_number: int,
        dietary_code: str,
        accessibility_code: str,
    ) -> dict:
        """Registers the signed-in invitee for a meeting she found in the published schedule.

        Standing is decided only from the current published version, the governing roster read
        and her own active registrations: a free place with registration open confirms her, no
        free place with the waitlist open waitlists her, otherwise the request is refused and
        nothing is stored. Her dietary and accessibility codes become statement version 1.

        Args:
            session_reference: Session to register for, from list_meetings or get_schedule.
            schedule_version_number: The version she is reading; must be the current one or the
                request is refused so she re-reads.
            dietary_code: One of NONE, VEGETARIAN, VEGAN, GLUTEN_FREE, NUT_FREE; case-sensitive.
            accessibility_code: One of NONE, STEP_FREE, WHEELCHAIR_SPACE, SIGN_INTERPRETER;
                case-sensitive.

        Returns:
            The new registration with its statement version 1, or an error envelope such as
            UNKNOWN_SESSION, SUPERSEDED_SCHEDULE_VERSION, MEETING_CANCELLED,
            DUPLICATE_REGISTRATION, NO_AVAILABILITY_READ, INVALID_CODE,
            REGISTRATION_CLOSED or NO_PLACES_NO_WAITLIST.
        """
        current = self._current_version()
        if not isinstance(session_reference, str):
            return _error(400, "INVALID_ARGUMENT", "session_reference must be a string.", "session_reference")
        meeting = self._meeting_in(current, session_reference)
        if meeting is None:
            return _error(
                404,
                "UNKNOWN_SESSION",
                f"Session reference {session_reference} is not in the current published schedule version.",
                "session_reference",
            )
        if not _is_int(schedule_version_number):
            return _error(
                400,
                "INVALID_ARGUMENT",
                "schedule_version_number must be a whole number.",
                "schedule_version_number",
            )
        if schedule_version_number != current.version_number:
            return _error(
                409,
                "SUPERSEDED_SCHEDULE_VERSION",
                f"Schedule version {schedule_version_number} is not current; version "
                f"{current.version_number} is published now, so re-read it and register again.",
                "schedule_version_number",
            )
        if meeting.status == "CANCELLED":
            return _error(
                409,
                "MEETING_CANCELLED",
                f"Session {session_reference} is published as CANCELLED in version {current.version_number}.",
                "session_reference",
            )
        existing = self._active_registration(session_reference)
        if existing is not None:
            return _error(
                409,
                "DUPLICATE_REGISTRATION",
                f"Registration {existing.registration_reference} is already {existing.status} for "
                f"{session_reference}.",
                "session_reference",
            )
        read = self._latest_read(session_reference)
        if read is None:
            return _error(
                409,
                "NO_AVAILABILITY_READ",
                f"No roster read is mirrored for {session_reference}, so no place can be offered.",
                "session_reference",
            )
        if dietary_code not in DIETARY_CODES:
            return _error(
                400,
                "INVALID_CODE",
                f"dietary_code must be one of {', '.join(DIETARY_CODES)}; codes are case-sensitive.",
                "dietary_code",
            )
        if accessibility_code not in ACCESSIBILITY_CODES:
            return _error(
                400,
                "INVALID_CODE",
                f"accessibility_code must be one of {', '.join(ACCESSIBILITY_CODES)}; codes are case-sensitive.",
                "accessibility_code",
            )
        open_places = self._open_places(read)
        if open_places > 0 and read.registration_open:
            status = "CONFIRMED"
            position = None
        elif open_places <= 0 and read.waitlist_open:
            status = "WAITLISTED"
            position = read.waitlist_position
        elif open_places > 0:
            return _error(
                409,
                "REGISTRATION_CLOSED",
                f"Registration for {session_reference} is closed as of {read.as_of}.",
                "session_reference",
            )
        else:
            return _error(
                409,
                "NO_PLACES_NO_WAITLIST",
                f"No place and no waitlist are open for {session_reference} as of {read.as_of}.",
                "session_reference",
            )
        reference = self._next_registration_reference()
        now = self.config.current_time
        try:
            registration = Registration(
                registration_reference=reference,
                invitee_reference=self._invitee(),
                session_reference=session_reference,
                schedule_version_number=schedule_version_number,
                status=status,
                waitlist_position=position,
                registered_at=now,
                withdrawn_at=None,
                withdrawal_reason=None,
                current_statement_version=1,
            )
            statement = StatementVersion(
                registration_reference=reference,
                version_number=1,
                dietary_code=dietary_code,
                accessibility_code=accessibility_code,
                recorded_at=now,
                superseded_by_version=None,
            )
        except Exception:
            return _error(400, "INVALID_ARGUMENT", "The registration could not be accepted.", "session_reference")
        self.config.registrations[reference] = registration
        self.config.statements[self._statement_key(reference, 1)] = statement
        self.config.registration_seq = int(reference[len("REG-2026-"):])
        return self._registration_payload(registration)

    @tool
    def withdraw_registration(
        self,
        registration_reference: str,
        reason: Optional[str] = None,
    ) -> dict:
        """Ends one of her own active registrations as WITHDRAWN.

        Withdrawal is terminal for that record: the frozen schedule version, the registration
        instant and every statement version stay readable, and no roster count changes, so only
        a new roster read refreshes the coordinator's numbers.

        Args:
            registration_reference: Her registration, from register_for_meeting or
                list_my_registrations.
            reason: Optional code, one of SCHEDULE_CONFLICT, MEETING_CANCELLED or
                NO_LONGER_ATTENDING; omit to record no reason.

        Returns:
            The complete registration with status WITHDRAWN, or an error envelope such as
            UNKNOWN_REGISTRATION, ALREADY_WITHDRAWN or INVALID_CODE.
        """
        if not isinstance(registration_reference, str):
            return _error(400, "INVALID_ARGUMENT", "registration_reference must be a string.", "registration_reference")
        registration = self.config.registrations.get(registration_reference)
        if registration is None or registration.invitee_reference != self._invitee():
            return _error(
                404,
                "UNKNOWN_REGISTRATION",
                f"Registration {registration_reference} does not exist for this invitee.",
                "registration_reference",
            )
        if registration.status == "WITHDRAWN":
            return _error(
                409,
                "ALREADY_WITHDRAWN",
                f"Registration {registration_reference} is already withdrawn.",
                "registration_reference",
            )
        if reason is not None and reason not in WITHDRAWAL_REASONS:
            return _error(
                400,
                "INVALID_CODE",
                f"reason must be one of {', '.join(WITHDRAWAL_REASONS)}; codes are case-sensitive.",
                "reason",
            )
        updated = registration.model_dump()
        updated["status"] = "WITHDRAWN"
        updated["waitlist_position"] = None
        updated["withdrawn_at"] = self.config.current_time
        updated["withdrawal_reason"] = reason
        try:
            ended = Registration(**updated)
        except Exception:
            return _error(400, "INVALID_ARGUMENT", "The withdrawal could not be accepted.", "registration_reference")
        self.config.registrations[registration_reference] = ended
        return self._registration_payload(ended)

    @tool
    def record_statement(
        self,
        registration_reference: str,
        dietary_code: str,
        accessibility_code: str,
    ) -> dict:
        """Records a corrected dietary and accessibility declaration as a new statement version.

        Both codes are written together; the previous version is marked superseded and stays
        readable through get_statement_history. A withdrawn registration accepts no correction.

        Args:
            registration_reference: Her active registration, e.g. REG-2026-0001.
            dietary_code: One of NONE, VEGETARIAN, VEGAN, GLUTEN_FREE, NUT_FREE; case-sensitive.
            accessibility_code: One of NONE, STEP_FREE, WHEELCHAIR_SPACE, SIGN_INTERPRETER;
                case-sensitive.

        Returns:
            The registration reference, session, status and the new current statement with the
            version it superseded, or an error envelope such as UNKNOWN_REGISTRATION,
            REGISTRATION_WITHDRAWN or INVALID_CODE.
        """
        if not isinstance(registration_reference, str):
            return _error(400, "INVALID_ARGUMENT", "registration_reference must be a string.", "registration_reference")
        registration = self.config.registrations.get(registration_reference)
        if registration is None or registration.invitee_reference != self._invitee():
            return _error(
                404,
                "UNKNOWN_REGISTRATION",
                f"Registration {registration_reference} does not exist for this invitee.",
                "registration_reference",
            )
        if registration.status == "WITHDRAWN":
            return _error(
                409,
                "REGISTRATION_WITHDRAWN",
                f"Registration {registration_reference} is withdrawn; register again to declare new codes.",
                "registration_reference",
            )
        if dietary_code not in DIETARY_CODES:
            return _error(
                400,
                "INVALID_CODE",
                f"dietary_code must be one of {', '.join(DIETARY_CODES)}; codes are case-sensitive.",
                "dietary_code",
            )
        if accessibility_code not in ACCESSIBILITY_CODES:
            return _error(
                400,
                "INVALID_CODE",
                f"accessibility_code must be one of {', '.join(ACCESSIBILITY_CODES)}; codes are case-sensitive.",
                "accessibility_code",
            )
        previous_number = registration.current_statement_version
        previous = self._current_statement(registration)
        new_number = previous_number + 1
        now = self.config.current_time
        try:
            statement = StatementVersion(
                registration_reference=registration_reference,
                version_number=new_number,
                dietary_code=dietary_code,
                accessibility_code=accessibility_code,
                recorded_at=now,
                superseded_by_version=None,
            )
            updated_registration = registration.model_dump()
            updated_registration["current_statement_version"] = new_number
            updated = Registration(**updated_registration)
            superseded = None
            if previous is not None:
                superseded_dump = previous.model_dump()
                superseded_dump["superseded_by_version"] = new_number
                superseded = StatementVersion(**superseded_dump)
        except Exception:
            return _error(400, "INVALID_ARGUMENT", "The declaration could not be accepted.", "registration_reference")
        if superseded is not None:
            self.config.statements[self._statement_key(registration_reference, previous_number)] = superseded
        self.config.statements[self._statement_key(registration_reference, new_number)] = statement
        self.config.registrations[registration_reference] = updated
        return {
            "registration_reference": registration_reference,
            "session_reference": updated.session_reference,
            "status": updated.status,
            "statement": self._statement_payload(statement),
            "superseded_statement_version": previous_number if superseded is not None else None,
        }

    def _current_meeting_payload(self, session_reference: str) -> Optional[dict]:
        current = self._current_version()
        meeting = self._meeting_in(current, session_reference)
        if meeting is None or current is None:
            return None
        return {
            "version_number": current.version_number,
            "kind": meeting.kind,
            "local_start": meeting.local_start,
            "local_end": meeting.local_end,
            "room_name": meeting.room_name,
            "room_booking_reference": meeting.room_booking_reference,
            "meeting_status": meeting.status,
        }

    def _registered_under_payload(self, registration: Registration) -> Optional[dict]:
        mirror = self._version(registration.schedule_version_number)
        meeting = self._meeting_in(mirror, registration.session_reference)
        if meeting is None or mirror is None:
            return None
        return {
            "version_number": mirror.version_number,
            "published_at": mirror.published_at,
            "kind": meeting.kind,
            "local_start": meeting.local_start,
            "local_end": meeting.local_end,
            "room_name": meeting.room_name,
        }

    def _ordered_registrations(self, include_withdrawn: bool) -> List[Registration]:
        rows = [
            registration
            for registration in self.config.registrations.values()
            if registration.invitee_reference == self._invitee()
            and (include_withdrawn or registration.status != "WITHDRAWN")
        ]
        return sorted(rows, key=lambda registration: registration.registration_reference)

    @tool
    def list_my_registrations(
        self,
        include_withdrawn: bool = False,
        page: Optional[int] = None,
        page_size: Optional[int] = None,
    ) -> dict:
        """Lists only the signed-in invitee's own registrations with her standing.

        Each row carries her status and waitlist position, the schedule version she registered
        under, the meeting as currently published (null when the current version no longer lists
        it), a meeting_changed flag and her current statement codes.

        Args:
            include_withdrawn: When true, also returns WITHDRAWN registrations; defaults to false.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page from 1 to 100; defaults to 50.

        Returns:
            A pagination object and a registrations array; there is no parameter selecting
            another invitee.
        """
        page, page_size, refusal = self._paging(page, page_size)
        if refusal is not None:
            return refusal
        if not isinstance(include_withdrawn, bool):
            return _error(
                400,
                "INVALID_ARGUMENT",
                "include_withdrawn must be a boolean.",
                "include_withdrawn",
            )
        current_number = self._current_version_number()
        rows = []
        for registration in self._ordered_registrations(include_withdrawn):
            statement = self._current_statement(registration)
            rows.append(
                {
                    "registration_reference": registration.registration_reference,
                    "session_reference": registration.session_reference,
                    "status": registration.status,
                    "waitlist_position": registration.waitlist_position,
                    "registered_at": registration.registered_at,
                    "withdrawn_at": registration.withdrawn_at,
                    "withdrawal_reason": registration.withdrawal_reason,
                    "schedule_version_number": registration.schedule_version_number,
                    "current_version_number": current_number,
                    "current_meeting": self._current_meeting_payload(registration.session_reference),
                    "meeting_changed": self._meeting_changed(registration),
                    "statement": self._statement_payload(statement) if statement else None,
                }
            )
        rows, pagination = self._paginate(rows, page, page_size)
        return {"pagination": pagination, "registrations": rows}

    @tool
    def get_my_registration(self, registration_reference: str) -> dict:
        """Returns one of her own registrations in full.

        Args:
            registration_reference: Her registration, from register_for_meeting or
                list_my_registrations, e.g. REG-2026-0001.

        Returns:
            Status, waitlist position, withdrawal details, the meeting snapshot as published in
            the version she registered under (registered_under), the meeting as now published
            (current_meeting), a meeting_changed flag, the governing availability summary, her
            current statement and statement_version_count. Never changes state.
        """
        if not isinstance(registration_reference, str):
            return _error(400, "INVALID_ARGUMENT", "registration_reference must be a string.", "registration_reference")
        registration = self.config.registrations.get(registration_reference)
        if registration is None or registration.invitee_reference != self._invitee():
            return _error(
                404,
                "UNKNOWN_REGISTRATION",
                f"Registration {registration_reference} does not exist for this invitee.",
                "registration_reference",
            )
        statement = self._current_statement(registration)
        read = self._latest_read(registration.session_reference)
        payload = self._registration_payload(registration)
        payload.pop("statement", None)
        payload["registered_under"] = self._registered_under_payload(registration)
        payload["current_meeting"] = self._current_meeting_payload(registration.session_reference)
        payload["meeting_changed"] = self._meeting_changed(registration)
        payload["availability"] = self._availability_payload(read, include_source=False) if read is not None else None
        payload["statement"] = self._statement_payload(statement) if statement else None
        payload["statement_version_count"] = self._statement_count(registration_reference)
        return payload

    @tool
    def get_statement_history(self, registration_reference: str) -> dict:
        """Lists every declaration recorded on one of her registrations, oldest first.

        Args:
            registration_reference: Her registration whose declarations to list, e.g.
                REG-2026-0001.

        Returns:
            registration_reference, current_version_number and a statements array with each
            version_number, dietary_code, accessibility_code, recorded_at and
            superseded_by_version. Withdrawn registrations keep their readable history.
        """
        if not isinstance(registration_reference, str):
            return _error(400, "INVALID_ARGUMENT", "registration_reference must be a string.", "registration_reference")
        registration = self.config.registrations.get(registration_reference)
        if registration is None or registration.invitee_reference != self._invitee():
            return _error(
                404,
                "UNKNOWN_REGISTRATION",
                f"Registration {registration_reference} does not exist for this invitee.",
                "registration_reference",
            )
        prefix = f"{registration_reference}#"
        versions = sorted(
            (statement for key, statement in self.config.statements.items() if key.startswith(prefix)),
            key=lambda statement: statement.version_number,
        )
        return {
            "registration_reference": registration_reference,
            "current_version_number": registration.current_statement_version,
            "statements": [self._statement_payload(statement) for statement in versions],
        }


TOOL_CLASS = AttendeePortal
