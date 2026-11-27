"""GuestList — registration coordinator's roster of record for the 2026 Watershed Practice Forum.

Kettler Hall, Bloomington, Indiana (America/Indiana/Indianapolis, EDT/UTC-4).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

FORUM_TZ = "America/Indiana/Indianapolis"
LOCAL_OFFSET = "-04:00"
UTC_OFFSET = timedelta(hours=4)

MEETING_KINDS = ["KEYNOTE", "ROUNDTABLE", "BRIEFING"]
DIETARY_CODES = ["NONE", "VEGETARIAN", "VEGAN", "GLUTEN_FREE", "NUT_FREE"]
ACCESSIBILITY_CODES = ["NONE", "STEP_FREE", "WHEELCHAIR_SPACE", "SIGN_INTERPRETER"]
PARTICIPANT_ROLES = ["SPEAKER", "PANELIST", "INVITEE", "STAFF", "PRESS"]
REGISTRATION_STATUSES = ["CONFIRMED", "WAITLISTED", "WITHDRAWN", "VOIDED"]
REGISTRATION_SOURCES = ["PORTAL_SELF_SERVICE", "COORDINATOR_ENTRY"]
CONFIRMATION_STATUSES = ["CURRENT", "SUPERSEDED", "VOIDED"]
SESSION_STATUSES = ["SCHEDULED", "CANCELLED"]
STATEMENT_CHANGE_REASONS = [
    "INITIAL_STATEMENT",
    "DIETARY_CHANGED",
    "ACCESSIBILITY_CHANGED",
    "BOTH_CHANGED",
    "IDENTITY_CORRECTED",
]
WITHDRAWAL_REASONS = ["WITHDRAWN_BY_INVITEE", "NO_LONGER_ATTENDING", "MEETING_CANCELLED"]
MIRROR_VOID_REASONS = ["MIS_KEYED_SESSION", "WRONG_SCHEDULE_VERSION", "DUPLICATE_MIRROR"]
REGISTRATION_VOID_REASONS = [
    "MIS_KEYED_SESSION",
    "MIS_KEYED_IDENTITY",
    "DUPLICATE_REGISTRATION",
]
CONFIRMATION_VOID_REASONS = ["WRONG_SESSION", "WRONG_CUTOFF", "DUPLICATE_CONFIRMATION"]
MIRROR_READ_REASONS = ["CORRECTED_READ", "STALE_VERSION_NOTICE"]

RT_SESSION = "SES-2026-RT01"
KN_SESSION = "SES-2026-KN01"


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _parse_utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        raise ValueError("timestamp must carry an offset")
    return dt.astimezone(timezone.utc)


def _to_utc_str(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _to_local_str(dt: datetime) -> str:
    local = dt.astimezone(timezone.utc) - UTC_OFFSET
    return local.strftime("%Y-%m-%dT%H:%M:%S") + LOCAL_OFFSET


def _local_naive(dt: datetime) -> str:
    local = dt.astimezone(timezone.utc) - UTC_OFFSET
    return local.strftime("%Y-%m-%dT%H:%M:%S")


def _parse_local_naive(value: str) -> datetime:
    """Parse a YYYY-MM-DDTHH:MM:SS local forum instant into a UTC datetime."""
    text = value.strip()
    dt = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S")
    return dt.replace(tzinfo=timezone.utc) + UTC_OFFSET


def _parse_date(value: str) -> str:
    dt = datetime.strptime(value.strip(), "%Y-%m-%d")
    if dt.strftime("%Y-%m-%d") != value.strip():
        raise ValueError("bad date")
    return value.strip()


def _parse_clock(value: str) -> str:
    text = value.strip()
    datetime.strptime(text, "%H:%M:%S")
    if len(text) != 8:
        raise ValueError("bad clock")
    return text


def _error(status_code: int, error: str, description: str, field: Optional[str] = None) -> dict:
    return {
        "status_code": status_code,
        "error": error,
        "error_description": description,
        "field": field,
    }


def _instant_triple(local_naive: str, utc_dt: datetime) -> Dict[str, str]:
    return {
        "time_zone": FORUM_TZ,
        "local": local_naive,
        "utc": _to_utc_str(utc_dt),
    }


def _local_to_utc(local_date: str, clock: str) -> datetime:
    naive = datetime.strptime(f"{local_date}T{clock}", "%Y-%m-%dT%H:%M:%S")
    return naive.replace(tzinfo=timezone.utc) + UTC_OFFSET


def _paginate(total: int, page_size: int, continuation: Optional[str]) -> dict:
    start = 0
    if continuation is not None and str(continuation).strip() != "":
        try:
            start = int(str(continuation).strip())
        except ValueError:
            start = 0
        if start < 0:
            start = 0
    page_count = (total + page_size - 1) // page_size if total else 0
    page_number = (start // page_size) + 1 if total else 1
    end = start + page_size
    has_more = end < total
    return {
        "pagination": {
            "object_count": total,
            "page_number": page_number,
            "page_size": page_size,
            "page_count": page_count,
            "continuation": str(end) if has_more else None,
            "has_more_items": has_more,
        },
        "start": start,
        "end": end,
    }


def _email_key(email: str) -> str:
    return email.strip().lower()


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #
class Instant(BaseModel):
    time_zone: str = FORUM_TZ
    local: str
    utc: str


class PriorRead(BaseModel):
    schedule_version_number: int
    title: str
    local_date: str
    start: Instant
    end: Instant
    room_name: Optional[str] = None
    places: int
    places_held: int
    session_status: str
    recorded_at: str


class SessionMirror(BaseModel):
    mirror_id: str
    session_reference: str
    schedule_version_number: int
    meeting_kind: str
    title: str
    local_date: str
    start: Instant
    end: Instant
    room_name: Optional[str] = None
    places: int
    places_held: int = 0
    session_status: str = "SCHEDULED"
    recorded_at: str
    is_voided: bool = False
    void_reason_code: Optional[str] = None
    voided_at: Optional[str] = None
    void_note: Optional[str] = None
    roster_revision: int = 0
    waitlist_seq: int = 0
    prior_reads: List[PriorRead] = Field(default_factory=list)


class Registration(BaseModel):
    registration_reference: str
    session_reference: str
    schedule_version_number: int
    full_name: str
    email: str
    organisation: Optional[str] = None
    role: str
    status: str
    waitlist_position: Optional[int] = None
    registered_at: str
    source: str
    source_reference: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason_code: Optional[str] = None
    void_reason_code: Optional[str] = None
    voided_at: Optional[str] = None
    current_statement_version_number: int = 1


class ParticipantStatement(BaseModel):
    registration_reference: str
    statement_version_number: int
    supersedes_statement_version_number: Optional[int] = None
    dietary_code: str
    accessibility_code: str
    note: Optional[str] = None
    change_reason_code: str
    recorded_at: str


class ConfirmationLine(BaseModel):
    registration_reference: str
    full_name: str
    role: str
    dietary_code: str
    accessibility_code: str
    statement_version_number: int


class HeadcountConfirmation(BaseModel):
    headcount_confirmation_reference: str
    session_reference: str
    meeting_kind: str
    schedule_version_number: int
    confirmed_count: int
    waitlisted_count: int
    places: int
    places_held: int
    as_of_local: Instant
    cut_off_note: Optional[str] = None
    roster_revision_at_issue: int
    status: str = "CURRENT"
    supersedes_headcount_confirmation_reference: Optional[str] = None
    superseded_by_headcount_confirmation_reference: Optional[str] = None
    issued_at: str
    void_reason_code: Optional[str] = None
    voided_at: Optional[str] = None
    void_note: Optional[str] = None
    lines: List[ConfirmationLine] = Field(default_factory=list)


class RegistrationEvent(BaseModel):
    event_reference: str
    event_kind: str
    registration_reference: Optional[str] = None
    session_reference: str
    headcount_confirmation_reference: Optional[str] = None
    occurred_at: str
    reason_code: Optional[str] = None
    note: Optional[str] = None
    changed_fields: List[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# opening fixtures
# --------------------------------------------------------------------------- #
FORUM_MEETINGS = [
    {
        "session_reference": RT_SESSION,
        "meeting_kind": "ROUNDTABLE",
        "title": "Practitioner Roundtable",
        "local_date": "2026-08-07",
        "start_local_time": "12:30:00",
        "end_local_time": "13:30:00",
        "places": 20,
    },
    {
        "session_reference": KN_SESSION,
        "meeting_kind": "KEYNOTE",
        "title": "Watershed Practice Keynote",
        "local_date": "2026-08-07",
        "start_local_time": "09:00:00",
        "end_local_time": "10:00:00",
        "places": 40,
    },
]

_OPENING_ROSTER = [
    ("REG-2026-000001", "Alice Thornton", "alice.thornton@example.org", "NONE", "NONE", "2026-07-14T09:12:04-04:00", "Hoosier Watershed Alliance"),
    ("REG-2026-000002", "Ben Okafor", "ben.okafor@example.org", "NONE", "NONE", "2026-07-14T09:48:37-04:00", None),
    ("REG-2026-000003", "Carla Mendes", "carla.mendes@example.org", "VEGAN", "NONE", "2026-07-14T10:15:52-04:00", "Bloomington Food Policy Council"),
    ("REG-2026-000004", "Marta Reyes", "marta.reyes@example.org", "VEGETARIAN", "NONE", "2026-07-14T11:02:11-04:00", None),
    ("REG-2026-000005", "Devon Clarke", "devon.clarke@example.org", "NONE", "STEP_FREE", "2026-07-14T11:41:29-04:00", "Indiana Rivers Trust"),
    ("REG-2026-000006", "Yuki Tanaka", "yuki.tanaka@example.org", "GLUTEN_FREE", "NONE", "2026-07-14T13:20:08-04:00", None),
    ("REG-2026-000007", "Samuel Ortiz", "samuel.ortiz@example.org", "NONE", "NONE", "2026-07-15T08:31:45-04:00", "Kettler Hall Facilities"),
    ("REG-2026-000008", "Nadia Haddad", "nadia.haddad@example.org", "NONE", "NONE", "2026-07-15T09:55:16-04:00", None),
    ("REG-2026-000009", "Priya Nair", "priya.nair@example.org", "VEGETARIAN", "WHEELCHAIR_SPACE", "2026-07-15T11:07:33-04:00", "Midwestern Water Institute"),
    ("REG-2026-000010", "Thomas Berg", "thomas.berg@example.org", "NONE", "NONE", "2026-07-15T14:22:59-04:00", None),
    ("REG-2026-000011", "Grace Lindqvist", "grace.lindqvist@example.org", "NUT_FREE", "NONE", "2026-07-16T08:44:02-04:00", "Lake Monroe Conservancy"),
    ("REG-2026-000012", "Omar Farouk", "omar.farouk@example.org", "NONE", "NONE", "2026-07-16T10:09:48-04:00", None),
    ("REG-2026-000013", "Helen Brooks", "helen.brooks@example.org", "NONE", "NONE", "2026-07-16T13:37:21-04:00", "University Conference Services"),
    ("REG-2026-000014", "Ruben Castillo", "ruben.castillo@example.org", "NONE", "NONE", "2026-07-17T09:03:57-04:00", None),
    ("REG-2026-000015", "Ingrid Sollberg", "ingrid.sollberg@example.org", "VEGETARIAN", "NONE", "2026-07-17T11:26:40-04:00", "Watershed Practitioners Network"),
    ("REG-2026-000016", "Marcus Webb", "marcus.webb@example.org", "NONE", "NONE", "2026-07-17T15:12:05-04:00", None),
    ("REG-2026-000017", "Ivana Petrov", "ivana.petrov@example.org", "NONE", "NONE", "2026-07-18T10:18:33-04:00", "White River Alliance"),
    ("REG-2026-000018", "Aiko Mori", "aiko.mori@example.org", "NONE", "NONE", "2026-07-19T09:41:12-04:00", None),
]

RT_MIRROR_RECORDED_AT = "2026-07-13T09:30:00-04:00"


def _opening_mirrors() -> Dict[str, SessionMirror]:
    start_utc = _local_to_utc("2026-08-07", "12:30:00")
    end_utc = _local_to_utc("2026-08-07", "13:30:00")
    mirror = SessionMirror(
        mirror_id="MIR-0001",
        session_reference=RT_SESSION,
        schedule_version_number=1,
        meeting_kind="ROUNDTABLE",
        title="Practitioner Roundtable",
        local_date="2026-08-07",
        start=Instant(local="2026-08-07T12:30:00", utc=_to_utc_str(start_utc)),
        end=Instant(local="2026-08-07T13:30:00", utc=_to_utc_str(end_utc)),
        room_name=None,
        places=20,
        places_held=2,
        session_status="SCHEDULED",
        recorded_at=RT_MIRROR_RECORDED_AT,
        roster_revision=18,
        prior_reads=[],
    )
    return {RT_SESSION: mirror}


def _opening_registrations() -> Dict[str, Registration]:
    rows: Dict[str, Registration] = {}
    for ref, name, email, dietary, access, registered_at, org in _OPENING_ROSTER:
        rows[ref] = Registration(
            registration_reference=ref,
            session_reference=RT_SESSION,
            schedule_version_number=1,
            full_name=name,
            email=email,
            organisation=org,
            role="INVITEE",
            status="CONFIRMED",
            waitlist_position=None,
            registered_at=registered_at,
            source="PORTAL_SELF_SERVICE",
            source_reference="PORTAL-REQ-" + ref[-6:],
            current_statement_version_number=1,
        )
    return rows


def _opening_statements() -> Dict[str, ParticipantStatement]:
    rows: Dict[str, ParticipantStatement] = {}
    for ref, name, email, dietary, access, registered_at, org in _OPENING_ROSTER:
        rows[f"{ref}#1"] = ParticipantStatement(
            registration_reference=ref,
            statement_version_number=1,
            supersedes_statement_version_number=None,
            dietary_code=dietary,
            accessibility_code=access,
            note=None,
            change_reason_code="INITIAL_STATEMENT",
            recorded_at=registered_at,
        )
    return rows


def _opening_events() -> Dict[str, RegistrationEvent]:
    rows: Dict[str, RegistrationEvent] = {}
    for index, row in enumerate(_OPENING_ROSTER, start=1):
        ref, name, email, dietary, access, registered_at, org = row
        event_ref = f"EVT-{index:06d}"
        rows[event_ref] = RegistrationEvent(
            event_reference=event_ref,
            event_kind="REGISTERED",
            registration_reference=ref,
            session_reference=RT_SESSION,
            headcount_confirmation_reference=None,
            occurred_at=registered_at,
            reason_code=None,
            note=None,
            changed_fields=["status", "waitlist_position"],
        )
    return rows


class GuestListConfig(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    mirror_seq: int = 1
    registration_seq: int = 18
    event_seq: int = 18
    confirmation_seq: int = 0
    session_mirrors: Dict[str, SessionMirror] = Field(default_factory=_opening_mirrors)
    registrations: Dict[str, Registration] = Field(default_factory=_opening_registrations)
    participant_statements: Dict[str, ParticipantStatement] = Field(
        default_factory=_opening_statements
    )
    headcount_confirmations: Dict[str, HeadcountConfirmation] = Field(default_factory=dict)
    registration_events: Dict[str, RegistrationEvent] = Field(default_factory=_opening_events)


AUTHORING_POLICY = {
    "seed": [
        "/session_mirrors",
        "/registrations",
        "/participant_statements",
        "/registration_events",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/mirror_seq",
        "/registration_seq",
        "/event_seq",
        "/confirmation_seq",
        "/session_mirrors/*/mirror_id",
        "/session_mirrors/*/session_reference",
        "/registrations/*/registration_reference",
        "/headcount_confirmations/*/headcount_confirmation_reference",
    ],
    "collections": {
        "/session_mirrors": {
            "key": "session_reference",
            "counter": "/mirror_seq",
            "counter_prefix": "MIR-",
        },
        "/registrations": {
            "key": "registration_reference",
            "counter": "/registration_seq",
            "counter_pattern": r"REG-2026-(\d+)",
        },
        "/registration_events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
        },
        "/headcount_confirmations": {
            "key": "headcount_confirmation_reference",
            "counter": "/confirmation_seq",
            "counter_pattern": r"HCC-2026-(\d+)",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits (the host owns paths and counters)."""
    mirrors = after.get("session_mirrors") or {}
    regs = after.get("registrations") or {}
    statements = after.get("participant_statements") or {}
    events = after.get("registration_events") or {}
    confirmations = after.get("headcount_confirmations") or {}

    for key, reg in regs.items():
        if reg.get("registration_reference") != key:
            raise ValueError(
                f"registration {key}: registration_reference must equal its key, got {reg.get('registration_reference')!r}"
            )
        if reg.get("session_reference") not in mirrors:
            raise ValueError(
                f"registration {key}: session_reference {reg.get('session_reference')!r} has no session mirror; record the mirror first"
            )
    for key, stmt in statements.items():
        if stmt.get("registration_reference") not in regs:
            raise ValueError(
                f"participant statement {key}: registration_reference {stmt.get('registration_reference')!r} does not exist"
            )
    for key, event in events.items():
        ref = event.get("registration_reference")
        if ref is not None and ref not in regs:
            raise ValueError(
                f"registration event {key}: registration_reference {ref!r} does not exist"
            )
        if event.get("session_reference") not in mirrors:
            raise ValueError(
                f"registration event {key}: session_reference {event.get('session_reference')!r} has no session mirror"
            )

    for session, mirror in mirrors.items():
        confirmed = sum(
            1
            for r in regs.values()
            if r.get("session_reference") == session and r.get("status") == "CONFIRMED"
        )
        if confirmed + int(mirror.get("places_held") or 0) > int(mirror.get("places") or 0):
            raise ValueError(
                f"session mirror {session}: {confirmed} confirmed + {mirror.get('places_held')} held places exceed places={mirror.get('places')}; withdraw or void a registration, or raise places"
            )

    for key, conf in confirmations.items():
        lines = conf.get("lines") or []
        if conf.get("session_reference") not in mirrors:
            raise ValueError(
                f"headcount confirmation {key}: session_reference {conf.get('session_reference')!r} has no session mirror"
            )
        if int(conf.get("confirmed_count") or 0) != len(lines):
            raise ValueError(
                f"headcount confirmation {key}: confirmed_count {conf.get('confirmed_count')} does not match {len(lines)} frozen lines"
            )
        for line in lines:
            if line.get("registration_reference") not in regs:
                raise ValueError(
                    f"headcount confirmation {key}: line registration_reference {line.get('registration_reference')!r} does not exist"
                )

    before_regs = before.get("registrations") or {}
    for key, old in before_regs.items():
        new = regs.get(key)
        if new is None:
            raise ValueError(
                f"registration {key}: committed rows cannot be deleted; record a withdrawal or void instead"
            )
        if old.get("status") in ("WITHDRAWN", "VOIDED") and old != new:
            raise ValueError(
                f"registration {key}: a terminal ({old.get('status')}) registration cannot be edited; register afresh under a new reference"
            )
    for key, old in (before.get("participant_statements") or {}).items():
        if statements.get(key) != old:
            raise ValueError(
                f"participant statement {key}: statement versions are append-only and cannot be edited"
            )
    for key, old in (before.get("headcount_confirmations") or {}).items():
        new = confirmations.get(key)
        if new is None:
            raise ValueError(
                f"headcount confirmation {key}: confirmations are never deleted; void one instead"
            )
        for field in ("confirmed_count", "waitlisted_count", "places", "places_held", "as_of_local", "lines"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"headcount confirmation {key}: frozen field {field} cannot change; issue a new confirmation reference"
                )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class GuestList:
    """Registration coordinator's roster of record for the 2026 Watershed Practice Forum."""

    def __init__(self, config: dict):
        self.config = GuestListConfig(**config)

    # ------------------------------------------------------------------ #
    # internal helpers (not tools)
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return _parse_utc(self.config.current_time)

    def _now_local(self) -> str:
        return _to_local_str(self._now())

    def _commit(self, data: dict) -> GuestListConfig:
        model = GuestListConfig.model_validate(data)
        self.config = model
        return model

    def _mirror(self, session_reference: str) -> Optional[SessionMirror]:
        return self.config.session_mirrors.get(session_reference)

    def _active_mirror(self, session_reference: str) -> Optional[SessionMirror]:
        mirror = self._mirror(session_reference)
        if mirror is None or mirror.is_voided:
            return None
        return mirror

    def _regs_for(self, session_reference: str) -> List[Registration]:
        rows = [
            r
            for r in self.config.registrations.values()
            if r.session_reference == session_reference
        ]
        rows.sort(key=lambda r: (_parse_utc(r.registered_at), r.registration_reference))
        return rows

    def _confirmed(self, session_reference: str) -> List[Registration]:
        return [r for r in self._regs_for(session_reference) if r.status == "CONFIRMED"]

    def _waitlisted(self, session_reference: str) -> List[Registration]:
        rows = [r for r in self._regs_for(session_reference) if r.status == "WAITLISTED"]
        rows.sort(
            key=lambda r: (
                r.waitlist_position if r.waitlist_position is not None else 10**9,
                r.registration_reference,
            )
        )
        return rows

    def _alloc_waitlist_position(self, data: dict, session_reference: str) -> int:
        """Allocate one greater than the highest waitlist position ever assigned."""
        mirror = data["session_mirrors"][session_reference]
        highest = int(mirror.get("waitlist_seq") or 0)
        for row in data["registrations"].values():
            if row["session_reference"] != session_reference:
                continue
            position = row.get("waitlist_position")
            if position is not None and int(position) > highest:
                highest = int(position)
        mirror["waitlist_seq"] = highest + 1
        return highest + 1

    def _counts(self, mirror: SessionMirror) -> dict:
        confirmed = len(self._confirmed(mirror.session_reference))
        waitlisted = len(self._waitlisted(mirror.session_reference))
        return {
            "places": mirror.places,
            "places_held": mirror.places_held,
            "confirmed_count": confirmed,
            "waitlisted_count": waitlisted,
            "available_places": mirror.places - mirror.places_held - confirmed,
        }

    def _statements_for(self, registration_reference: str) -> List[ParticipantStatement]:
        rows = [
            s
            for s in self.config.participant_statements.values()
            if s.registration_reference == registration_reference
        ]
        rows.sort(key=lambda s: s.statement_version_number, reverse=True)
        return rows

    def _statement_at(
        self, registration_reference: str, version: int
    ) -> Optional[ParticipantStatement]:
        return self.config.participant_statements.get(f"{registration_reference}#{version}")

    def _statement_as_of(
        self, registration_reference: str, as_of: datetime
    ) -> Optional[ParticipantStatement]:
        candidates = [
            s
            for s in self._statements_for(registration_reference)
            if _parse_utc(s.recorded_at) <= as_of
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda s: s.statement_version_number, reverse=True)
        return candidates[0]

    def _events_for(
        self,
        registration_reference: Optional[str] = None,
        session_reference: Optional[str] = None,
        confirmation_reference: Optional[str] = None,
    ) -> List[RegistrationEvent]:
        rows = list(self.config.registration_events.values())
        if registration_reference is not None:
            rows = [e for e in rows if e.registration_reference == registration_reference]
        if session_reference is not None:
            rows = [e for e in rows if e.session_reference == session_reference]
        if confirmation_reference is not None:
            rows = [
                e
                for e in rows
                if e.headcount_confirmation_reference == confirmation_reference
            ]
        rows.sort(key=lambda e: e.event_reference)
        return rows

    def _alloc_mirror_id(self, data: dict) -> str:
        seq = int(data["mirror_seq"])
        taken = set(data["session_mirrors"].keys())
        existing = {m["mirror_id"] for m in data["session_mirrors"].values()}
        while True:
            seq += 1
            candidate = f"MIR-{seq:04d}"
            if candidate not in existing:
                break
        data["mirror_seq"] = seq
        return candidate

    def _alloc_registration_ref(self, data: dict) -> str:
        seq = int(data["registration_seq"])
        taken = set(data["registrations"].keys())
        while True:
            seq += 1
            candidate = f"REG-2026-{seq:06d}"
            if candidate not in taken:
                break
        data["registration_seq"] = seq
        return candidate

    def _alloc_event_ref(self, data: dict) -> str:
        seq = int(data["event_seq"])
        taken = set(data["registration_events"].keys())
        while True:
            seq += 1
            candidate = f"EVT-{seq:06d}"
            if candidate not in taken:
                break
        data["event_seq"] = seq
        return candidate

    def _alloc_confirmation_ref(self, data: dict) -> str:
        seq = int(data["confirmation_seq"])
        taken = set(data["headcount_confirmations"].keys())
        while True:
            seq += 1
            candidate = f"HCC-2026-{seq:04d}"
            if candidate not in taken:
                break
        data["confirmation_seq"] = seq
        return candidate

    def _add_event(
        self,
        data: dict,
        event_kind: str,
        session_reference: str,
        registration_reference: Optional[str] = None,
        confirmation_reference: Optional[str] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        changed_fields: Optional[List[str]] = None,
    ) -> str:
        ref = self._alloc_event_ref(data)
        data["registration_events"][ref] = {
            "event_reference": ref,
            "event_kind": event_kind,
            "registration_reference": registration_reference,
            "session_reference": session_reference,
            "headcount_confirmation_reference": confirmation_reference,
            "occurred_at": _to_local_str(_parse_utc(data["current_time"])),
            "reason_code": reason_code,
            "note": note,
            "changed_fields": list(changed_fields or []),
        }
        return ref

    def _bump_revision(self, data: dict, session_reference: str) -> int:
        mirror = data["session_mirrors"][session_reference]
        mirror["roster_revision"] = int(mirror["roster_revision"]) + 1
        return mirror["roster_revision"]

    def _current_confirmation(
        self, session_reference: str
    ) -> Optional[HeadcountConfirmation]:
        rows = [
            c
            for c in self.config.headcount_confirmations.values()
            if c.session_reference == session_reference and c.status == "CURRENT"
        ]
        if not rows:
            return None
        rows.sort(key=lambda c: c.headcount_confirmation_reference)
        return rows[-1]

    def _cutoff_floor(self, mirror: SessionMirror) -> datetime:
        """Earliest instant the coordinator has read the mirrored schedule version.

        A no-change re-read of the same version must not retire a cut-off the coordinator
        already covered, so the floor is the first read of this version, not the latest one.
        """
        floor = _parse_utc(mirror.recorded_at)
        for prior in mirror.prior_reads:
            if prior.schedule_version_number != mirror.schedule_version_number:
                continue
            candidate = _parse_utc(prior.recorded_at)
            if candidate < floor:
                floor = candidate
        return floor

    def _confirmation_stale(self, confirmation: HeadcountConfirmation) -> bool:
        mirror = self._mirror(confirmation.session_reference)
        if mirror is None:
            return False
        return mirror.roster_revision > confirmation.roster_revision_at_issue

    def _confirmation_payload(self, confirmation: HeadcountConfirmation) -> dict:
        mirror = self._mirror(confirmation.session_reference)
        stale = self._confirmation_stale(confirmation)
        cancelled = bool(mirror is not None and mirror.session_status == "CANCELLED")
        voided_mirror = bool(mirror is None or mirror.is_voided)
        return {
            "headcount_confirmation_reference": confirmation.headcount_confirmation_reference,
            "session_reference": confirmation.session_reference,
            "meeting_kind": confirmation.meeting_kind,
            "schedule_version_number": confirmation.schedule_version_number,
            "confirmed_count": confirmation.confirmed_count,
            "waitlisted_count": confirmation.waitlisted_count,
            "places": confirmation.places,
            "places_held": confirmation.places_held,
            "as_of_local": confirmation.as_of_local.model_dump(),
            "cut_off_note": confirmation.cut_off_note,
            "roster_revision_at_issue": confirmation.roster_revision_at_issue,
            "current_roster_revision": mirror.roster_revision if mirror is not None else None,
            "status": confirmation.status,
            "supersedes_headcount_confirmation_reference": confirmation.supersedes_headcount_confirmation_reference,
            "superseded_by_headcount_confirmation_reference": confirmation.superseded_by_headcount_confirmation_reference,
            "issued_at": confirmation.issued_at,
            "void_reason_code": confirmation.void_reason_code,
            "voided_at": confirmation.voided_at,
            "void_note": confirmation.void_note,
            "lines": [line.model_dump() for line in confirmation.lines],
            "stale": stale,
            "session_cancelled": cancelled,
            "session_mirror_voided": voided_mirror,
            "citable": confirmation.status == "CURRENT" and not stale and not cancelled and not voided_mirror,
        }

    def _registration_payload(self, registration: Registration) -> dict:
        statement = self._statement_at(
            registration.registration_reference,
            registration.current_statement_version_number,
        )
        return {
            "registration_reference": registration.registration_reference,
            "session_reference": registration.session_reference,
            "schedule_version_number": registration.schedule_version_number,
            "full_name": registration.full_name,
            "email": registration.email,
            "organisation": registration.organisation,
            "role": registration.role,
            "status": registration.status,
            "waitlist_position": registration.waitlist_position,
            "registered_at": registration.registered_at,
            "source": registration.source,
            "source_reference": registration.source_reference,
            "withdrawn_at": registration.withdrawn_at,
            "withdrawal_reason_code": registration.withdrawal_reason_code,
            "void_reason_code": registration.void_reason_code,
            "voided_at": registration.voided_at,
            "current_statement_version_number": registration.current_statement_version_number,
            "current_statement": statement.model_dump() if statement is not None else None,
        }

    def _session_summary(self, mirror: SessionMirror) -> dict:
        return {
            "session_reference": mirror.session_reference,
            "meeting_kind": mirror.meeting_kind,
            "title": mirror.title,
            "local_date": mirror.local_date,
            "start": mirror.start.model_dump(),
            "end": mirror.end.model_dump(),
            "room_name": mirror.room_name,
            "schedule_version_number": mirror.schedule_version_number,
            "session_status": mirror.session_status,
            "is_voided": mirror.is_voided,
            "roster_revision": mirror.roster_revision,
        }

    def _require_active_mirror(
        self, session_reference: str
    ) -> Union[SessionMirror, dict]:
        mirror = self._mirror(session_reference)
        if mirror is None:
            return _error(
                404,
                "SESSION_NOT_MIRRORED",
                "No session mirror exists for this session reference.",
                "session_reference",
            )
        if mirror.is_voided:
            return _error(
                409,
                "SESSION_MIRROR_VOIDED",
                "The session mirror is voided; record a corrected read with record_session_mirror before roster work.",
                "session_reference",
            )
        return mirror

    def _mirror_payload(self, mirror: SessionMirror) -> dict:
        counts = self._counts(mirror)
        current = self._current_confirmation(mirror.session_reference)
        return {
            "mirror_id": mirror.mirror_id,
            "session_reference": mirror.session_reference,
            "schedule_version_number": mirror.schedule_version_number,
            "meeting_kind": mirror.meeting_kind,
            "title": mirror.title,
            "local_date": mirror.local_date,
            "start": mirror.start.model_dump(),
            "end": mirror.end.model_dump(),
            "room_name": mirror.room_name,
            "places": mirror.places,
            "places_held": mirror.places_held,
            "session_status": mirror.session_status,
            "recorded_at": mirror.recorded_at,
            "is_voided": mirror.is_voided,
            "void_reason_code": mirror.void_reason_code,
            "voided_at": mirror.voided_at,
            "void_note": mirror.void_note,
            "roster_revision": mirror.roster_revision,
            "confirmed_count": counts["confirmed_count"],
            "waitlisted_count": counts["waitlisted_count"],
            "available_places": counts["available_places"],
            "current_headcount_confirmation_reference": (
                current.headcount_confirmation_reference if current is not None else None
            ),
            "current_confirmation_stale": (
                self._confirmation_stale(current) if current is not None else False
            ),
            "prior_reads": [p.model_dump() for p in mirror.prior_reads],
        }

    def _promotable_reference(self, session_reference: str) -> Optional[str]:
        mirror = self._active_mirror(session_reference)
        if mirror is None or mirror.session_status == "CANCELLED":
            return None
        counts = self._counts(mirror)
        if counts["available_places"] < 1:
            return None
        waitlisted = self._waitlisted(session_reference)
        return waitlisted[0].registration_reference if waitlisted else None

    def _active_duplicate(
        self, data: dict, session_reference: str, email_key: str, exclude: Optional[str] = None
    ) -> Optional[str]:
        for ref, row in data["registrations"].items():
            if ref == exclude:
                continue
            if row["session_reference"] != session_reference:
                continue
            if row["status"] not in ("CONFIRMED", "WAITLISTED"):
                continue
            if _email_key(row["email"]) == email_key:
                return ref
        return None

    # ------------------------------------------------------------------ #
    # reference data
    # ------------------------------------------------------------------ #
    @tool
    def get_reference_data(self) -> dict:
        """Reads the closed code sets, forum constants, current clock and published meetings.

        Returns:
            dict: `forum` constants, `current_time` in `utc` and `local` form, every closed
            `code_sets` vocabulary, the two published `forum_meetings` with their session
            references, capacities and whether a mirror is already recorded, and the
            `capacity_rule` used by the capacity checks.
        """
        now = self._now()
        meetings = []
        for entry in FORUM_MEETINGS:
            mirror = self._active_mirror(entry["session_reference"])
            row = dict(entry)
            row["mirror_recorded"] = mirror is not None
            meetings.append(row)
        return {
            "forum": {
                "name": "2026 Watershed Practice Forum",
                "dates": "2026-08-06/2026-08-07",
                "venue": "Kettler Hall, Bloomington, Indiana, USA",
                "time_zone": FORUM_TZ,
                "utc_offset": LOCAL_OFFSET,
            },
            "current_time": {"utc": _to_utc_str(now), "local": _to_local_str(now)},
            "code_sets": {
                "meeting_kind": list(MEETING_KINDS),
                "dietary_code": list(DIETARY_CODES),
                "accessibility_code": list(ACCESSIBILITY_CODES),
                "participant_role": list(PARTICIPANT_ROLES),
                "registration_status": list(REGISTRATION_STATUSES),
                "registration_source": list(REGISTRATION_SOURCES),
                "confirmation_status": list(CONFIRMATION_STATUSES),
                "session_status": list(SESSION_STATUSES),
                "statement_change_reason_code": list(STATEMENT_CHANGE_REASONS),
                "withdrawal_reason_code": list(WITHDRAWAL_REASONS),
                "mirror_void_reason_code": list(MIRROR_VOID_REASONS),
                "registration_void_reason_code": list(REGISTRATION_VOID_REASONS),
                "confirmation_void_reason_code": list(CONFIRMATION_VOID_REASONS),
                "mirror_read_reason_code": list(MIRROR_READ_REASONS),
            },
            "forum_meetings": meetings,
            "capacity_rule": (
                "available_places = places - places_held - confirmed_count; CONFIRMED when "
                "available_places >= 1, otherwise WAITLISTED at the next position"
            ),
        }

    @tool
    def record_session_mirror(
        self,
        session_reference: str,
        schedule_version_number: int,
        meeting_kind: str,
        title: str,
        local_date: str,
        start_local_time: str,
        end_local_time: str,
        places: int,
        room_name: Optional[str],
        places_held: int = 0,
        session_status: str = "SCHEDULED",
        reason_code: Optional[str] = None,
    ) -> dict:
        """Records the coordinator's read of one published SessionBoard session.

        The read is the precondition for every roster write and headcount confirmation on
        that session. A first call creates the single mirror; a later call replaces version,
        title, times, room, capacity and status and keeps the replaced values in
        `prior_reads`, leaving registrations, statements and confirmations untouched. A read
        naming an older schedule version needs `reason_code`, and a read on a voided session
        reactivates it.

        Args:
            session_reference: Published session reference from get_reference_data.
            schedule_version_number: Published schedule version being read, >= 1.
            meeting_kind: KEYNOTE, ROUNDTABLE or BRIEFING.
            title: Published meeting title.
            local_date: Meeting date in the forum time zone, YYYY-MM-DD.
            start_local_time: Local start, HH:MM:SS in America/Indiana/Indianapolis.
            end_local_time: Local end, HH:MM:SS; must be after the start.
            places: Registration capacity from the published entry (40 keynote, 20 roundtable).
            room_name: Room on the published version, or null when none is pinned.
            places_held: Places reserved outside registration, not registrable; defaults to 0
                and must be lower than `places`. The roundtable mirror uses 2.
            session_status: SCHEDULED (default) or CANCELLED as published.
            reason_code: CORRECTED_READ or STALE_VERSION_NOTICE; required only when naming a
                lower schedule version than the one already mirrored.

        Returns:
            dict: the mirror with derived `confirmed_count`, `waitlisted_count`,
            `available_places`, `roster_revision` and `prior_reads`.
        """
        if not isinstance(session_reference, str) or not session_reference.strip():
            return _error(400, "MISSING_SESSION_REFERENCE", "session_reference is required.", "session_reference")
        if not isinstance(schedule_version_number, int) or isinstance(schedule_version_number, bool):
            return _error(400, "INVALID_SCHEDULE_VERSION", "schedule_version_number must be an integer >= 1.", "schedule_version_number")
        if schedule_version_number < 1:
            return _error(400, "INVALID_SCHEDULE_VERSION", "schedule_version_number must be an integer >= 1.", "schedule_version_number")
        known = {entry["session_reference"] for entry in FORUM_MEETINGS}
        if session_reference not in known:
            return _error(
                404,
                "UNKNOWN_SESSION_REFERENCE",
                "session_reference is not a published forum meeting; read get_reference_data forum_meetings.",
                "session_reference",
            )
        if meeting_kind not in MEETING_KINDS:
            return _error(400, "INVALID_MEETING_KIND", "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING.", "meeting_kind")
        if session_status not in SESSION_STATUSES:
            return _error(400, "INVALID_SESSION_STATUS", "session_status must be SCHEDULED or CANCELLED.", "session_status")
        if not isinstance(title, str) or not title.strip():
            return _error(400, "MISSING_TITLE", "title is required.", "title")
        try:
            local_date = _parse_date(local_date)
        except (ValueError, TypeError):
            return _error(400, "INVALID_LOCAL_DATE", "local_date must be YYYY-MM-DD.", "local_date")
        try:
            start_clock = _parse_clock(start_local_time)
            end_clock = _parse_clock(end_local_time)
        except (ValueError, TypeError):
            return _error(400, "INVALID_LOCAL_TIME", "start_local_time and end_local_time must be HH:MM:SS.", "start_local_time")
        start_dt = _local_to_utc(local_date, start_clock)
        end_dt = _local_to_utc(local_date, end_clock)
        if end_dt <= start_dt:
            return _error(400, "INVALID_TIME_RANGE", "end must be after start.", "end_local_time")
        if not isinstance(places, int) or isinstance(places, bool) or places <= 0:
            return _error(400, "INVALID_PLACES", "places must be an integer greater than 0.", "places")
        if not isinstance(places_held, int) or isinstance(places_held, bool) or places_held < 0:
            return _error(400, "INVALID_PLACES_HELD", "places_held must be an integer >= 0.", "places_held")
        if places_held >= places:
            return _error(400, "INVALID_PLACES_HELD", "places_held must be lower than places.", "places_held")
        if reason_code is not None and reason_code not in MIRROR_READ_REASONS:
            return _error(400, "INVALID_REASON_CODE", "reason_code must be CORRECTED_READ or STALE_VERSION_NOTICE.", "reason_code")
        if room_name is not None and not isinstance(room_name, str):
            return _error(400, "INVALID_ROOM_NAME", "room_name must be a string or null.", "room_name")

        data = self.config.model_dump()
        existing = data["session_mirrors"].get(session_reference)
        recorded_at = _to_local_str(self._now())
        if existing is None:
            mirror_id = self._alloc_mirror_id(data)
            data["session_mirrors"][session_reference] = {
                "mirror_id": mirror_id,
                "session_reference": session_reference,
                "schedule_version_number": schedule_version_number,
                "meeting_kind": meeting_kind,
                "title": title,
                "local_date": local_date,
                "start": {
                    "time_zone": FORUM_TZ,
                    "local": f"{local_date}T{start_clock}",
                    "utc": _to_utc_str(start_dt),
                },
                "end": {
                    "time_zone": FORUM_TZ,
                    "local": f"{local_date}T{end_clock}",
                    "utc": _to_utc_str(end_dt),
                },
                "room_name": room_name,
                "places": places,
                "places_held": places_held,
                "session_status": session_status,
                "recorded_at": recorded_at,
                "is_voided": False,
                "void_reason_code": None,
                "voided_at": None,
                "void_note": None,
                "roster_revision": 0,
                "waitlist_seq": 0,
                "prior_reads": [],
            }
        else:
            if schedule_version_number < int(existing["schedule_version_number"]) and reason_code is None:
                return _error(
                    400,
                    "INVALID_SCHEDULE_READ",
                    "A schedule version lower than the one already mirrored requires reason_code CORRECTED_READ or STALE_VERSION_NOTICE.",
                    "schedule_version_number",
                )
            prior = {
                "schedule_version_number": existing["schedule_version_number"],
                "title": existing["title"],
                "local_date": existing["local_date"],
                "start": existing["start"],
                "end": existing["end"],
                "room_name": existing["room_name"],
                "places": existing["places"],
                "places_held": existing["places_held"],
                "session_status": existing["session_status"],
                "recorded_at": existing["recorded_at"],
            }
            existing["prior_reads"] = [prior] + list(existing["prior_reads"])
            existing["schedule_version_number"] = schedule_version_number
            existing["meeting_kind"] = meeting_kind
            existing["title"] = title
            existing["local_date"] = local_date
            existing["start"] = {
                "time_zone": FORUM_TZ,
                "local": f"{local_date}T{start_clock}",
                "utc": _to_utc_str(start_dt),
            }
            existing["end"] = {
                "time_zone": FORUM_TZ,
                "local": f"{local_date}T{end_clock}",
                "utc": _to_utc_str(end_dt),
            }
            existing["room_name"] = room_name
            existing["places"] = places
            existing["places_held"] = places_held
            existing["session_status"] = session_status
            existing["recorded_at"] = recorded_at
            existing["is_voided"] = False
            existing["void_reason_code"] = None
            existing["voided_at"] = None
            existing["void_note"] = None

        confirmed = sum(
            1
            for r in data["registrations"].values()
            if r["session_reference"] == session_reference and r["status"] == "CONFIRMED"
        )
        if confirmed + places_held > places:
            return _error(
                409,
                "CAPACITY_BELOW_ROSTER",
                "The published capacity cannot hold the existing roster: withdraw or void registrations before mirroring a smaller capacity.",
                "places",
            )

        model = self._commit(data)
        mirror = model.session_mirrors[session_reference]
        payload = self._mirror_payload(mirror)
        return payload

    @tool
    def list_session_mirrors(
        self,
        meeting_kind: Optional[str] = None,
        session_reference: Optional[str] = None,
        local_date: Optional[str] = None,
        include_voided: bool = False,
        page_size: int = 50,
        continuation: Optional[str] = None,
    ) -> dict:
        """Lists mirrored sessions with capacities, live counts and their current confirmation.

        Args:
            meeting_kind: KEYNOTE, ROUNDTABLE or BRIEFING; omit for all kinds.
            session_reference: Restrict to one session reference.
            local_date: Restrict to mirrors on this local date, YYYY-MM-DD.
            include_voided: Include voided mirrors; defaults to false.
            page_size: Rows per page, 1-200; defaults to 50.
            continuation: Continuation token from the previous page; omit for the first page.

        Returns:
            dict: `pagination` with `continuation`, and `session_mirrors` rows carrying the
            mirror, its `confirmed_count`, `waitlisted_count`, `available_places`,
            `roster_revision` and `current_headcount_confirmation_reference`.
        """
        if meeting_kind is not None and meeting_kind not in MEETING_KINDS:
            return _error(400, "INVALID_FILTER", "meeting_kind must be KEYNOTE, ROUNDTABLE or BRIEFING.", "meeting_kind")
        if local_date is not None:
            try:
                local_date = _parse_date(local_date)
            except (ValueError, TypeError):
                return _error(400, "INVALID_FILTER", "local_date must be YYYY-MM-DD.", "local_date")
        if not isinstance(include_voided, bool):
            return _error(400, "INVALID_FILTER", "include_voided must be a boolean.", "include_voided")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 200:
            return _error(400, "INVALID_PAGINATION", "page_size must be an integer between 1 and 200.", "page_size")

        rows = list(self.config.session_mirrors.values())
        if not include_voided:
            rows = [m for m in rows if not m.is_voided]
        if meeting_kind is not None:
            rows = [m for m in rows if m.meeting_kind == meeting_kind]
        if session_reference is not None:
            rows = [m for m in rows if m.session_reference == session_reference]
        if local_date is not None:
            rows = [m for m in rows if m.local_date == local_date]
        rows.sort(key=lambda m: (m.recorded_at, m.mirror_id))

        page = _paginate(len(rows), page_size, continuation)
        selected = rows[page["start"]: page["end"]]
        output = []
        for mirror in selected:
            payload = self._mirror_payload(mirror)
            output.append(payload)
        return {"pagination": page["pagination"], "session_mirrors": output}

    @tool
    def void_session_mirror(
        self,
        session_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retires a session mirror recorded against the wrong session or published version.

        The voided row and every registration, statement and confirmation stay readable, but
        roster writes and new confirmations for the session are refused until a corrected read
        is recorded with record_session_mirror.

        Args:
            session_reference: Session whose mirror is being retired, from list_session_mirrors.
            reason_code: MIS_KEYED_SESSION, WRONG_SCHEDULE_VERSION or DUPLICATE_MIRROR.
            note: Optional explanation stored on the void and its event.

        Returns:
            dict: `mirror_id`, `session_reference`, `is_voided`, `void_reason_code`,
            `voided_at`, `registrations_retained` and `headcount_confirmations_affected`.
        """
        if not isinstance(session_reference, str) or not session_reference.strip():
            return _error(400, "MISSING_SESSION_REFERENCE", "session_reference is required.", "session_reference")
        if reason_code not in MIRROR_VOID_REASONS:
            return _error(400, "INVALID_REASON_CODE", "reason_code must be MIS_KEYED_SESSION, WRONG_SCHEDULE_VERSION or DUPLICATE_MIRROR.", "reason_code")
        mirror = self._mirror(session_reference)
        if mirror is None:
            return _error(404, "SESSION_NOT_MIRRORED", "No session mirror exists for this session reference.", "session_reference")
        if mirror.is_voided:
            return _error(409, "MIRROR_ALREADY_VOIDED", "This session mirror is already voided.", "session_reference")

        data = self.config.model_dump()
        voided_at = _to_local_str(self._now())
        row = data["session_mirrors"][session_reference]
        row["is_voided"] = True
        row["void_reason_code"] = reason_code
        row["voided_at"] = voided_at
        row["void_note"] = note
        self._add_event(
            data,
            "VOIDED",
            session_reference,
            reason_code=reason_code,
            note=note,
            changed_fields=["is_voided", "void_reason_code", "voided_at"],
        )
        affected = sorted(
            c["headcount_confirmation_reference"]
            for c in data["headcount_confirmations"].values()
            if c["session_reference"] == session_reference
        )
        retained = sum(
            1 for r in data["registrations"].values() if r["session_reference"] == session_reference
        )
        self._commit(data)
        return {
            "mirror_id": mirror.mirror_id,
            "session_reference": session_reference,
            "is_voided": True,
            "void_reason_code": reason_code,
            "voided_at": voided_at,
            "registrations_retained": retained,
            "headcount_confirmations_affected": affected,
            "note": note,
        }

    @tool
    def register_attendee(
        self,
        session_reference: str,
        full_name: str,
        email: str,
        role: str,
        dietary_code: str,
        accessibility_code: str,
        source: str,
        source_reference: Optional[str] = None,
        organisation: Optional[str] = None,
        statement_note: Optional[str] = None,
    ) -> dict:
        """Puts one person on a mirrored session's roster, taking a place or joining the waitlist.

        Statement version 1 is recorded with the given dietary and accessibility codes. The
        person is CONFIRMED while `places - places_held - confirmed_count` is at least 1 and
        otherwise WAITLISTED at one greater than the highest waitlist position ever assigned on
        the session, so positions are never reused. A session that is not mirrored, a voided
        mirror or a CANCELLED session refuses the call.

        Args:
            session_reference: Session reference with a current mirror, from list_session_mirrors.
            full_name: Participant name for the participant list.
            email: Participant email; the duplicate key within a session, compared case-insensitively.
            role: SPEAKER, PANELIST, INVITEE, STAFF or PRESS.
            dietary_code: NONE, VEGETARIAN, VEGAN, GLUTEN_FREE or NUT_FREE.
            accessibility_code: NONE, STEP_FREE, WHEELCHAIR_SPACE or SIGN_INTERPRETER.
            source: PORTAL_SELF_SERVICE or COORDINATOR_ENTRY.
            source_reference: Opaque AttendeePortal request reference; required for PORTAL_SELF_SERVICE.
            organisation: Optional affiliation; omit or null when unknown.
            statement_note: Optional remark stored on statement version 1.

        Returns:
            dict: the new `registration_reference` with its status, waitlist position, current
            statement and `session_counts`, plus `promotable_registration_reference`.
        """
        if not isinstance(session_reference, str) or not session_reference.strip():
            return _error(400, "MISSING_SESSION_REFERENCE", "session_reference is required.", "session_reference")
        mirror = self._require_active_mirror(session_reference)
        if isinstance(mirror, dict):
            return mirror
        if mirror.session_status == "CANCELLED":
            return _error(
                409,
                "SESSION_CANCELLED",
                "The mirrored session is CANCELLED; no new registration can be accepted.",
                "session_reference",
            )
        if not isinstance(full_name, str) or not full_name.strip():
            return _error(400, "MISSING_FULL_NAME", "full_name is required.", "full_name")
        if not isinstance(email, str) or not email.strip():
            return _error(400, "MISSING_EMAIL", "email is required.", "email")
        if role not in PARTICIPANT_ROLES:
            return _error(400, "INVALID_ROLE", "role must be SPEAKER, PANELIST, INVITEE, STAFF or PRESS.", "role")
        if dietary_code not in DIETARY_CODES:
            return _error(400, "INVALID_DIETARY_CODE", "dietary_code must be NONE, VEGETARIAN, VEGAN, GLUTEN_FREE or NUT_FREE.", "dietary_code")
        if accessibility_code not in ACCESSIBILITY_CODES:
            return _error(400, "INVALID_ACCESSIBILITY_CODE", "accessibility_code must be NONE, STEP_FREE, WHEELCHAIR_SPACE or SIGN_INTERPRETER.", "accessibility_code")
        if source not in REGISTRATION_SOURCES:
            return _error(400, "INVALID_SOURCE", "source must be PORTAL_SELF_SERVICE or COORDINATOR_ENTRY.", "source")
        if source == "PORTAL_SELF_SERVICE" and (not isinstance(source_reference, str) or not source_reference.strip()):
            return _error(400, "MISSING_SOURCE_REFERENCE", "A PORTAL_SELF_SERVICE registration requires source_reference.", "source_reference")
        if source_reference is not None and not isinstance(source_reference, str):
            return _error(400, "INVALID_SOURCE_REFERENCE", "source_reference must be a string or null.", "source_reference")
        if organisation is not None and not isinstance(organisation, str):
            return _error(400, "INVALID_ORGANISATION", "organisation must be a string or null.", "organisation")
        if statement_note is not None and not isinstance(statement_note, str):
            return _error(400, "INVALID_STATEMENT_NOTE", "statement_note must be a string or null.", "statement_note")

        data = self.config.model_dump()
        email_key = _email_key(email)
        duplicate = self._active_duplicate(data, session_reference, email_key)
        if duplicate is not None:
            return _error(
                409,
                "DUPLICATE_ACTIVE_REGISTRATION",
                f"An active registration ({duplicate}) already exists for this email on this session.",
                "email",
            )

        counts = self._counts(mirror)
        now_local = _to_local_str(self._now())
        reference = self._alloc_registration_ref(data)
        if counts["available_places"] >= 1:
            status = "CONFIRMED"
            position = None
        else:
            status = "WAITLISTED"
            position = self._alloc_waitlist_position(data, session_reference)
        data["registrations"][reference] = {
            "registration_reference": reference,
            "session_reference": session_reference,
            "schedule_version_number": mirror.schedule_version_number,
            "full_name": full_name,
            "email": email,
            "organisation": organisation,
            "role": role,
            "status": status,
            "waitlist_position": position,
            "registered_at": now_local,
            "source": source,
            "source_reference": source_reference,
            "withdrawn_at": None,
            "withdrawal_reason_code": None,
            "void_reason_code": None,
            "voided_at": None,
            "current_statement_version_number": 1,
        }
        data["participant_statements"][f"{reference}#1"] = {
            "registration_reference": reference,
            "statement_version_number": 1,
            "supersedes_statement_version_number": None,
            "dietary_code": dietary_code,
            "accessibility_code": accessibility_code,
            "note": statement_note,
            "change_reason_code": "INITIAL_STATEMENT",
            "recorded_at": now_local,
        }
        revision = self._bump_revision(data, session_reference)
        self._add_event(
            data,
            "REGISTERED" if status == "CONFIRMED" else "WAITLISTED",
            session_reference,
            registration_reference=reference,
            changed_fields=["status", "waitlist_position"],
        )
        model = self._commit(data)
        registration = model.registrations[reference]
        new_mirror = model.session_mirrors[session_reference]
        payload = self._registration_payload(registration)
        payload["session_counts"] = self._counts(new_mirror)
        payload["roster_revision"] = revision
        payload["promotable_registration_reference"] = self._promotable_reference(session_reference)
        return payload

    @tool
    def get_registration(self, registration_reference: str) -> dict:
        """Reads one registration with its statement chain, waitlist position and event trail.

        Args:
            registration_reference: Local registration reference from register_attendee or
                list_registrations.

        Returns:
            dict: the header, `statements` newest first with the current version flagged, the
            `events` trail, `session_counts`, mirror void and session status flags, and the
            session's current headcount confirmation reference with its stale flag.
        """
        if not isinstance(registration_reference, str) or not registration_reference.strip():
            return _error(400, "MISSING_REGISTRATION_REFERENCE", "registration_reference is required.", "registration_reference")
        registration = self.config.registrations.get(registration_reference)
        if registration is None:
            return _error(404, "REGISTRATION_NOT_FOUND", "No registration exists with this reference.", "registration_reference")
        payload = self._registration_payload(registration)
        statements = []
        for statement in self._statements_for(registration_reference):
            row = statement.model_dump()
            row["is_current"] = (
                statement.statement_version_number
                == registration.current_statement_version_number
            )
            statements.append(row)
        payload["statements"] = statements
        payload["events"] = [e.model_dump() for e in self._events_for(registration_reference)]
        mirror = self._mirror(registration.session_reference)
        if mirror is not None:
            payload["session_counts"] = self._counts(mirror)
            payload["session_mirror_voided"] = mirror.is_voided
            payload["session_status"] = mirror.session_status
            payload["roster_revision"] = mirror.roster_revision
            current = self._current_confirmation(registration.session_reference)
            payload["current_headcount_confirmation_reference"] = (
                current.headcount_confirmation_reference if current is not None else None
            )
            payload["current_confirmation_stale"] = (
                self._confirmation_stale(current) if current is not None else False
            )
        else:
            payload["session_counts"] = None
            payload["session_mirror_voided"] = True
            payload["session_status"] = None
            payload["roster_revision"] = None
            payload["current_headcount_confirmation_reference"] = None
            payload["current_confirmation_stale"] = False
        return payload

    @tool
    def list_registrations(
        self,
        session_reference: str,
        status: Optional[str] = None,
        role: Optional[str] = None,
        search: Optional[str] = None,
        page_size: int = 50,
        continuation: Optional[str] = None,
    ) -> dict:
        """Lists roster rows for one session, ordered by registration time then reference.

        Args:
            session_reference: Session whose roster is listed, from list_session_mirrors.
            status: CONFIRMED, WAITLISTED, WITHDRAWN or VOIDED; omit for all.
            role: SPEAKER, PANELIST, INVITEE, STAFF or PRESS; omit for all.
            search: Case-insensitive fragment matched against full_name, email and organisation.
            page_size: Rows per page, 1-200; defaults to 50.
            continuation: Continuation token from the previous page; omit for the first page.

        Returns:
            dict: `pagination` with `continuation`, and `registrations` rows carrying the
            reference, status, waitlist position and current dietary and accessibility codes.
        """
        if not isinstance(session_reference, str) or not session_reference.strip():
            return _error(400, "MISSING_SESSION_REFERENCE", "session_reference is required.", "session_reference")
        if status is not None and status not in REGISTRATION_STATUSES:
            return _error(400, "INVALID_FILTER", "status must be CONFIRMED, WAITLISTED, WITHDRAWN or VOIDED.", "status")
        if role is not None and role not in PARTICIPANT_ROLES:
            return _error(400, "INVALID_FILTER", "role must be SPEAKER, PANELIST, INVITEE, STAFF or PRESS.", "role")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 200:
            return _error(400, "INVALID_PAGINATION", "page_size must be an integer between 1 and 200.", "page_size")
        if self._mirror(session_reference) is None:
            return _error(404, "SESSION_NOT_MIRRORED", "No session mirror exists for this session reference.", "session_reference")

        rows = self._regs_for(session_reference)
        if status is not None:
            rows = [r for r in rows if r.status == status]
        if role is not None:
            rows = [r for r in rows if r.role == role]
        if search is not None:
            needle = search.strip().lower()
            if needle:
                rows = [
                    r
                    for r in rows
                    if needle in r.full_name.lower()
                    or needle in r.email.lower()
                    or needle in (r.organisation or "").lower()
                ]

        page = _paginate(len(rows), page_size, continuation)
        output = []
        for registration in rows[page["start"]: page["end"]]:
            statement = self._statement_at(
                registration.registration_reference,
                registration.current_statement_version_number,
            )
            output.append(
                {
                    "registration_reference": registration.registration_reference,
                    "session_reference": registration.session_reference,
                    "full_name": registration.full_name,
                    "email": registration.email,
                    "organisation": registration.organisation,
                    "role": registration.role,
                    "status": registration.status,
                    "waitlist_position": registration.waitlist_position,
                    "registered_at": registration.registered_at,
                    "current_statement_version_number": registration.current_statement_version_number,
                    "dietary_code": statement.dietary_code if statement is not None else None,
                    "accessibility_code": statement.accessibility_code if statement is not None else None,
                }
            )
        return {"pagination": page["pagination"], "registrations": output}

    def _status_as_of(self, registration: Registration, as_of: datetime) -> Optional[str]:
        status: Optional[str] = None
        for event in self._events_for(registration_reference=registration.registration_reference):
            if _parse_utc(event.occurred_at) > as_of:
                continue
            if event.event_kind == "REGISTERED":
                status = "CONFIRMED"
            elif event.event_kind == "WAITLISTED":
                status = "WAITLISTED"
            elif event.event_kind == "PROMOTED":
                status = "CONFIRMED"
            elif event.event_kind == "WITHDRAWN":
                status = "WITHDRAWN"
            elif event.event_kind == "VOIDED":
                status = "VOIDED"
        if status is None and _parse_utc(registration.registered_at) <= as_of:
            status = registration.status
        return status

    def _roster_as_of(self, session_reference: str, as_of: datetime):
        confirmed = []
        waitlisted = 0
        for registration in self._regs_for(session_reference):
            status = self._status_as_of(registration, as_of)
            if status == "CONFIRMED":
                statement = self._statement_as_of(registration.registration_reference, as_of)
                if statement is None:
                    continue
                confirmed.append((registration, statement))
            elif status == "WAITLISTED":
                waitlisted += 1
        confirmed.sort(
            key=lambda pair: (_parse_utc(pair[0].registered_at), pair[0].registration_reference)
        )
        return confirmed, waitlisted

    @tool
    def correct_participant_statement(
        self,
        registration_reference: str,
        expected_statement_version_number: int,
        change_reason_code: str,
        dietary_code: Optional[str] = None,
        accessibility_code: Optional[str] = None,
        full_name: Optional[str] = None,
        email: Optional[str] = None,
        role: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Appends a new numbered dietary/accessibility statement version for one registrant.

        Earlier versions are never edited. Unsupplied code fields keep their current values.
        Name, email and role may be repaired in the same call. The roster revision advances, so
        any CURRENT headcount confirmation for the session becomes stale and non-citable until
        a replacement is issued.

        Args:
            registration_reference: Registration being corrected, from list_registrations.
            expected_statement_version_number: The statement version last read; a mismatch is
                refused so a concurrent correction is never overwritten.
            change_reason_code: DIETARY_CHANGED, ACCESSIBILITY_CHANGED, BOTH_CHANGED or
                IDENTITY_CORRECTED; it must describe exactly the fields supplied, so an identity
                correction cannot drop a dietary or accessibility code and a code change cannot
                carry identity fields.
            dietary_code: NONE, VEGETARIAN, VEGAN, GLUTEN_FREE or NUT_FREE; omit to keep.
            accessibility_code: NONE, STEP_FREE, WHEELCHAIR_SPACE or SIGN_INTERPRETER; omit to keep.
            full_name: Corrected name; omit to keep.
            email: Corrected email; omit to keep. It must not be an active registration on the
                same session.
            role: SPEAKER, PANELIST, INVITEE, STAFF or PRESS; omit to keep.
            note: Optional remark stored on the new statement version.

        Returns:
            dict: the new `statement` with its version, the corrected `header`,
            `roster_revision`, `stale_headcount_confirmation_reference` and `session_counts`.
        """
        if not isinstance(registration_reference, str) or not registration_reference.strip():
            return _error(400, "MISSING_REGISTRATION_REFERENCE", "registration_reference is required.", "registration_reference")
        registration = self.config.registrations.get(registration_reference)
        if registration is None:
            return _error(404, "REGISTRATION_NOT_FOUND", "No registration exists with this reference.", "registration_reference")
        mirror = self._require_active_mirror(registration.session_reference)
        if isinstance(mirror, dict):
            return mirror
        if registration.status not in ("CONFIRMED", "WAITLISTED"):
            return _error(
                409,
                "REGISTRATION_TERMINAL",
                "A WITHDRAWN or VOIDED registration cannot be corrected; record a fresh registration instead.",
                "registration_reference",
            )
        if not isinstance(expected_statement_version_number, int) or isinstance(expected_statement_version_number, bool):
            return _error(400, "INVALID_STATEMENT_VERSION", "expected_statement_version_number must be an integer.", "expected_statement_version_number")
        if expected_statement_version_number != registration.current_statement_version_number:
            return _error(
                409,
                "STATEMENT_VERSION_CONFLICT",
                f"expected_statement_version_number does not match the current statement version ({registration.current_statement_version_number}).",
                "expected_statement_version_number",
            )
        if change_reason_code not in STATEMENT_CHANGE_REASONS or change_reason_code == "INITIAL_STATEMENT":
            return _error(400, "INVALID_CHANGE_REASON_CODE", "change_reason_code must be DIETARY_CHANGED, ACCESSIBILITY_CHANGED, BOTH_CHANGED or IDENTITY_CORRECTED.", "change_reason_code")
        if dietary_code is not None and dietary_code not in DIETARY_CODES:
            return _error(400, "INVALID_DIETARY_CODE", "dietary_code must be NONE, VEGETARIAN, VEGAN, GLUTEN_FREE or NUT_FREE.", "dietary_code")
        if accessibility_code is not None and accessibility_code not in ACCESSIBILITY_CODES:
            return _error(400, "INVALID_ACCESSIBILITY_CODE", "accessibility_code must be NONE, STEP_FREE, WHEELCHAIR_SPACE or SIGN_INTERPRETER.", "accessibility_code")
        if role is not None and role not in PARTICIPANT_ROLES:
            return _error(400, "INVALID_ROLE", "role must be SPEAKER, PANELIST, INVITEE, STAFF or PRESS.", "role")
        if full_name is not None and (not isinstance(full_name, str) or not full_name.strip()):
            return _error(400, "INVALID_FULL_NAME", "full_name must be a non-empty string when supplied.", "full_name")
        if email is not None and (not isinstance(email, str) or not email.strip()):
            return _error(400, "INVALID_EMAIL", "email must be a non-empty string when supplied.", "email")
        if dietary_code is None and accessibility_code is None and full_name is None and email is None and role is None:
            return _error(
                400,
                "NOTHING_TO_CORRECT",
                "Supply at least one of dietary_code, accessibility_code, full_name, email or role.",
                None,
            )
        identity_supplied = full_name is not None or email is not None or role is not None
        code_supplied = dietary_code is not None or accessibility_code is not None
        if change_reason_code == "IDENTITY_CORRECTED":
            if not identity_supplied:
                return _error(400, "REASON_MISMATCH", "IDENTITY_CORRECTED requires full_name, email or role.", "change_reason_code")
            if code_supplied:
                return _error(
                    400,
                    "REASON_MISMATCH",
                    "IDENTITY_CORRECTED cannot carry dietary_code or accessibility_code; use DIETARY_CHANGED, ACCESSIBILITY_CHANGED or BOTH_CHANGED for a statement change.",
                    "change_reason_code",
                )
        elif change_reason_code == "DIETARY_CHANGED":
            if dietary_code is None or accessibility_code is not None:
                return _error(400, "REASON_MISMATCH", "DIETARY_CHANGED requires dietary_code and must not carry accessibility_code.", "change_reason_code")
            if identity_supplied:
                return _error(400, "REASON_MISMATCH", "DIETARY_CHANGED cannot correct full_name, email or role; use IDENTITY_CORRECTED in a separate correction.", "change_reason_code")
        elif change_reason_code == "ACCESSIBILITY_CHANGED":
            if accessibility_code is None or dietary_code is not None:
                return _error(400, "REASON_MISMATCH", "ACCESSIBILITY_CHANGED requires accessibility_code and must not carry dietary_code.", "change_reason_code")
            if identity_supplied:
                return _error(400, "REASON_MISMATCH", "ACCESSIBILITY_CHANGED cannot correct full_name, email or role; use IDENTITY_CORRECTED in a separate correction.", "change_reason_code")
        elif change_reason_code == "BOTH_CHANGED":
            if dietary_code is None or accessibility_code is None:
                return _error(400, "REASON_MISMATCH", "BOTH_CHANGED requires dietary_code and accessibility_code.", "change_reason_code")
            if identity_supplied:
                return _error(400, "REASON_MISMATCH", "BOTH_CHANGED cannot correct full_name, email or role; use IDENTITY_CORRECTED in a separate correction.", "change_reason_code")

        current = self._statement_at(
            registration_reference, registration.current_statement_version_number
        )
        if current is None:
            return _error(409, "STATEMENT_MISSING", "The current statement version could not be read.", "registration_reference")

        data = self.config.model_dump()
        if email is not None:
            duplicate = self._active_duplicate(
                data, registration.session_reference, _email_key(email), exclude=registration_reference
            )
            if duplicate is not None:
                return _error(
                    409,
                    "DUPLICATE_ACTIVE_REGISTRATION",
                    f"An active registration ({duplicate}) already uses that email on this session.",
                    "email",
                )
        now_local = _to_local_str(self._now())
        new_version = registration.current_statement_version_number + 1
        row = data["registrations"][registration_reference]
        row["current_statement_version_number"] = new_version
        changed: List[str] = ["current_statement_version_number"]
        if full_name is not None:
            row["full_name"] = full_name
            changed.append("full_name")
        if email is not None:
            row["email"] = email
            changed.append("email")
        if role is not None:
            row["role"] = role
            changed.append("role")
        data["participant_statements"][f"{registration_reference}#{new_version}"] = {
            "registration_reference": registration_reference,
            "statement_version_number": new_version,
            "supersedes_statement_version_number": registration.current_statement_version_number,
            "dietary_code": dietary_code if dietary_code is not None else current.dietary_code,
            "accessibility_code": accessibility_code if accessibility_code is not None else current.accessibility_code,
            "note": note,
            "change_reason_code": change_reason_code,
            "recorded_at": now_local,
        }
        changed.extend(["dietary_code", "accessibility_code", "statement_version"])
        revision = self._bump_revision(data, registration.session_reference)
        self._add_event(
            data,
            "STATEMENT_CORRECTED",
            registration.session_reference,
            registration_reference=registration_reference,
            reason_code=change_reason_code,
            note=note,
            changed_fields=changed,
        )
        stale_reference = self._current_confirmation(registration.session_reference)
        stale_ref = stale_reference.headcount_confirmation_reference if stale_reference else None
        model = self._commit(data)
        updated = model.registrations[registration_reference]
        statement = model.participant_statements[f"{registration_reference}#{new_version}"]
        return {
            "registration_reference": registration_reference,
            "status": updated.status,
            "current_statement_version_number": updated.current_statement_version_number,
            "statement": statement.model_dump(),
            "header": {
                "full_name": updated.full_name,
                "email": updated.email,
                "role": updated.role,
            },
            "session_reference": updated.session_reference,
            "roster_revision": revision,
            "stale_headcount_confirmation_reference": stale_ref,
            "session_counts": self._counts(model.session_mirrors[updated.session_reference]),
        }

    @tool
    def withdraw_registration(
        self,
        registration_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Ends a participant's place or waitlist slot and frees it for a promotion.

        The row, its statements and its events stay readable and the status becomes WITHDRAWN.
        No promotion happens automatically: the response names the lowest-position waitlisted
        reference when a place is now free. A CURRENT headcount confirmation becomes stale.

        Args:
            registration_reference: Registration being ended, from list_registrations.
            reason_code: WITHDRAWN_BY_INVITEE, NO_LONGER_ATTENDING or MEETING_CANCELLED.
            note: Optional free text stored on the withdrawal and its event.

        Returns:
            dict: the new `status`, `withdrawn_at`, `place_freed`,
            `promotable_registration_reference`, `roster_revision`, the stale confirmation
            reference and `session_counts`.
        """
        if not isinstance(registration_reference, str) or not registration_reference.strip():
            return _error(400, "MISSING_REGISTRATION_REFERENCE", "registration_reference is required.", "registration_reference")
        registration = self.config.registrations.get(registration_reference)
        if registration is None:
            return _error(404, "REGISTRATION_NOT_FOUND", "No registration exists with this reference.", "registration_reference")
        if reason_code not in WITHDRAWAL_REASONS:
            return _error(400, "INVALID_REASON_CODE", "reason_code must be WITHDRAWN_BY_INVITEE, NO_LONGER_ATTENDING or MEETING_CANCELLED.", "reason_code")
        mirror = self._require_active_mirror(registration.session_reference)
        if isinstance(mirror, dict):
            return mirror
        if registration.status not in ("CONFIRMED", "WAITLISTED"):
            return _error(
                409,
                "REGISTRATION_TERMINAL",
                "A WITHDRAWN or VOIDED registration cannot be withdrawn again.",
                "registration_reference",
            )

        data = self.config.model_dump()
        now_local = _to_local_str(self._now())
        row = data["registrations"][registration_reference]
        held_place = row["status"] == "CONFIRMED"
        row["status"] = "WITHDRAWN"
        row["waitlist_position"] = None
        row["withdrawn_at"] = now_local
        row["withdrawal_reason_code"] = reason_code
        revision = self._bump_revision(data, registration.session_reference)
        self._add_event(
            data,
            "WITHDRAWN",
            registration.session_reference,
            registration_reference=registration_reference,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "waitlist_position", "withdrawn_at"],
        )
        current = self._current_confirmation(registration.session_reference)
        stale_ref = current.headcount_confirmation_reference if current else None
        model = self._commit(data)
        return {
            "registration_reference": registration_reference,
            "session_reference": registration.session_reference,
            "status": "WITHDRAWN",
            "withdrawn_at": now_local,
            "withdrawal_reason_code": reason_code,
            "place_freed": held_place,
            "promotable_registration_reference": self._promotable_reference(registration.session_reference),
            "roster_revision": revision,
            "stale_headcount_confirmation_reference": stale_ref,
            "session_counts": self._counts(model.session_mirrors[registration.session_reference]),
        }

    @tool
    def promote_waitlisted_registration(
        self, registration_reference: str, note: Optional[str] = None
    ) -> dict:
        """Moves one waitlisted registration into a free place as an explicit coordinator decision.

        The waitlist order is advisory, so any waitlisted row may be promoted while a place is
        free. The mirrored session must be SCHEDULED and `available_places` must be at least 1.
        A CURRENT headcount confirmation becomes stale.

        Args:
            registration_reference: Waitlisted registration to promote, from list_registrations
                with status WAITLISTED.
            note: Optional free text stored on the promotion event.

        Returns:
            dict: the new `status` CONFIRMED, `promoted_at`, `roster_revision`,
            `next_waitlisted_registration_reference`, the stale confirmation reference and
            `session_counts`.
        """
        if not isinstance(registration_reference, str) or not registration_reference.strip():
            return _error(400, "MISSING_REGISTRATION_REFERENCE", "registration_reference is required.", "registration_reference")
        registration = self.config.registrations.get(registration_reference)
        if registration is None:
            return _error(404, "REGISTRATION_NOT_FOUND", "No registration exists with this reference.", "registration_reference")
        mirror = self._require_active_mirror(registration.session_reference)
        if isinstance(mirror, dict):
            return mirror
        if mirror.session_status == "CANCELLED":
            return _error(
                409,
                "SESSION_CANCELLED",
                "The mirrored session is CANCELLED; no promotion can be made.",
                "session_reference",
            )
        if registration.status != "WAITLISTED":
            return _error(
                409,
                "REGISTRATION_NOT_WAITLISTED",
                "Only a WAITLISTED registration can be promoted.",
                "registration_reference",
            )
        counts = self._counts(mirror)
        if counts["available_places"] < 1:
            return _error(
                409,
                "NO_AVAILABLE_PLACE",
                "No registrable place is free on this session; withdraw or void a confirmed registration first.",
                "registration_reference",
            )

        data = self.config.model_dump()
        now_local = _to_local_str(self._now())
        row = data["registrations"][registration_reference]
        row["status"] = "CONFIRMED"
        row["waitlist_position"] = None
        revision = self._bump_revision(data, registration.session_reference)
        self._add_event(
            data,
            "PROMOTED",
            registration.session_reference,
            registration_reference=registration_reference,
            note=note,
            changed_fields=["status", "waitlist_position"],
        )
        current = self._current_confirmation(registration.session_reference)
        stale_ref = current.headcount_confirmation_reference if current else None
        model = self._commit(data)
        remaining = self._waitlisted(registration.session_reference)
        return {
            "registration_reference": registration_reference,
            "session_reference": registration.session_reference,
            "status": "CONFIRMED",
            "waitlist_position": None,
            "promoted_at": now_local,
            "roster_revision": revision,
            "stale_headcount_confirmation_reference": stale_ref,
            "next_waitlisted_registration_reference": (
                remaining[0].registration_reference if remaining else None
            ),
            "session_counts": self._counts(model.session_mirrors[registration.session_reference]),
        }

    @tool
    def void_registration(
        self,
        registration_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retires a mis-keyed roster row as a coordinator correction.

        The row becomes VOIDED, any place it held is freed, and it stops blocking a fresh
        registration for the same email; its statements and events stay readable. A CURRENT
        headcount confirmation becomes stale.

        Args:
            registration_reference: Registration to retire, from list_registrations.
            reason_code: MIS_KEYED_SESSION, MIS_KEYED_IDENTITY or DUPLICATE_REGISTRATION.
            note: Optional free text stored on the void and its event.

        Returns:
            dict: the new `status` VOIDED, `voided_at`, `place_freed`,
            `promotable_registration_reference`, `roster_revision`, the stale confirmation
            reference and `session_counts`.
        """
        if not isinstance(registration_reference, str) or not registration_reference.strip():
            return _error(400, "MISSING_REGISTRATION_REFERENCE", "registration_reference is required.", "registration_reference")
        registration = self.config.registrations.get(registration_reference)
        if registration is None:
            return _error(404, "REGISTRATION_NOT_FOUND", "No registration exists with this reference.", "registration_reference")
        if reason_code not in REGISTRATION_VOID_REASONS:
            return _error(400, "INVALID_REASON_CODE", "reason_code must be MIS_KEYED_SESSION, MIS_KEYED_IDENTITY or DUPLICATE_REGISTRATION.", "reason_code")
        mirror = self._require_active_mirror(registration.session_reference)
        if isinstance(mirror, dict):
            return mirror
        if registration.status not in ("CONFIRMED", "WAITLISTED"):
            return _error(
                409,
                "REGISTRATION_TERMINAL",
                "A WITHDRAWN or VOIDED registration cannot be voided.",
                "registration_reference",
            )

        data = self.config.model_dump()
        now_local = _to_local_str(self._now())
        row = data["registrations"][registration_reference]
        held_place = row["status"] == "CONFIRMED"
        row["status"] = "VOIDED"
        row["waitlist_position"] = None
        row["void_reason_code"] = reason_code
        row["voided_at"] = now_local
        revision = self._bump_revision(data, registration.session_reference)
        self._add_event(
            data,
            "VOIDED",
            registration.session_reference,
            registration_reference=registration_reference,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "waitlist_position", "void_reason_code"],
        )
        current = self._current_confirmation(registration.session_reference)
        stale_ref = current.headcount_confirmation_reference if current else None
        model = self._commit(data)
        return {
            "registration_reference": registration_reference,
            "session_reference": registration.session_reference,
            "status": "VOIDED",
            "void_reason_code": reason_code,
            "voided_at": now_local,
            "place_freed": held_place,
            "promotable_registration_reference": self._promotable_reference(registration.session_reference),
            "roster_revision": revision,
            "stale_headcount_confirmation_reference": stale_ref,
            "session_counts": self._counts(model.session_mirrors[registration.session_reference]),
        }

    @tool
    def get_participant_list(
        self,
        session_reference: str,
        status: str = "CONFIRMED",
        page_size: int = 50,
        continuation: Optional[str] = None,
    ) -> dict:
        """Serves the live participant list for one mirrored session.

        This is the read the venue coordinator retrieves for an affected booking. Nothing is
        frozen: counts and lines come from the current roster.

        Args:
            session_reference: Session whose roster is read, from list_session_mirrors.
            status: CONFIRMED (default) or WAITLISTED; selects which line rows are returned.
            page_size: Line rows per page, 1-200; defaults to 50.
            continuation: Continuation token from the previous page; omit for the first page.

        Returns:
            dict: the session summary with `places`, `places_held`, `confirmed_count`,
            `waitlisted_count`, `available_places`, `roster_revision`, `pagination`, the
            `lines` with dietary and accessibility codes for the requested page, and
            `dietary_summary` counting every row of the requested status, not just the page.
        """
        if not isinstance(session_reference, str) or not session_reference.strip():
            return _error(400, "MISSING_SESSION_REFERENCE", "session_reference is required.", "session_reference")
        mirror = self._mirror(session_reference)
        if mirror is None:
            return _error(404, "SESSION_NOT_MIRRORED", "No session mirror exists for this session reference.", "session_reference")
        if status not in ("CONFIRMED", "WAITLISTED"):
            return _error(400, "INVALID_FILTER", "status must be CONFIRMED or WAITLISTED.", "status")
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 200:
            return _error(400, "INVALID_PAGINATION", "page_size must be an integer between 1 and 200.", "page_size")

        rows = self._confirmed(session_reference) if status == "CONFIRMED" else self._waitlisted(session_reference)
        counts = self._counts(mirror)
        page = _paginate(len(rows), page_size, continuation)
        lines = []
        for registration in rows[page["start"]: page["end"]]:
            statement = self._statement_at(
                registration.registration_reference,
                registration.current_statement_version_number,
            )
            lines.append(
                {
                    "registration_reference": registration.registration_reference,
                    "full_name": registration.full_name,
                    "role": registration.role,
                    "dietary_code": statement.dietary_code if statement is not None else None,
                    "accessibility_code": statement.accessibility_code if statement is not None else None,
                    "statement_version_number": registration.current_statement_version_number,
                    "waitlist_position": registration.waitlist_position,
                    "registered_at": registration.registered_at,
                }
            )
        dietary_summary = {code: 0 for code in DIETARY_CODES}
        for registration in rows:
            statement = self._statement_at(
                registration.registration_reference,
                registration.current_statement_version_number,
            )
            if statement is not None and statement.dietary_code in dietary_summary:
                dietary_summary[statement.dietary_code] += 1
        payload = self._session_summary(mirror)
        payload.pop("is_voided", None)
        payload.update(
            {
                "places": counts["places"],
                "places_held": counts["places_held"],
                "confirmed_count": counts["confirmed_count"],
                "waitlisted_count": counts["waitlisted_count"],
                "available_places": counts["available_places"],
                "roster_revision": mirror.roster_revision,
                "line_status": status,
                "pagination": page["pagination"],
                "lines": lines,
                "dietary_summary": dietary_summary,
            }
        )
        return payload

    @tool
    def issue_headcount_confirmation(
        self,
        session_reference: str,
        as_of_local: str,
        cut_off_note: Optional[str] = None,
    ) -> dict:
        """Issues the citable headcount confirmation reference with a frozen participant list.

        The roster is evaluated at the stated local cut-off, not at issue time: CONFIRMED
        registrations in force at that instant are counted, each line carrying the statement
        version current then. The cut-off may not be later than the current instant nor earlier
        than the mirror's recorded read. Issuing marks the prior CURRENT confirmation
        SUPERSEDED with links in both directions; frozen lines never change.

        Args:
            session_reference: Session with a current mirror, from list_session_mirrors.
            as_of_local: Cut-off instant in the forum time zone as YYYY-MM-DDTHH:MM:SS, at or
                after the first read of the mirrored schedule version and at or before the
                current instant.
            cut_off_note: Optional description of the cut-off, e.g. 'as of 20 July 12:00 local'.

        Returns:
            dict: the new `headcount_confirmation_reference` with counts, `as_of_local` triple,
            `roster_revision_at_issue`, `status`, supersession links and frozen `lines`.
        """
        if not isinstance(session_reference, str) or not session_reference.strip():
            return _error(400, "MISSING_SESSION_REFERENCE", "session_reference is required.", "session_reference")
        mirror = self._require_active_mirror(session_reference)
        if isinstance(mirror, dict):
            return mirror
        if mirror.session_status == "CANCELLED":
            return _error(
                409,
                "SESSION_CANCELLED",
                "The mirrored session is CANCELLED; no new headcount confirmation can be issued.",
                "session_reference",
            )
        if not isinstance(as_of_local, str) or not as_of_local.strip():
            return _error(400, "INVALID_CUTOFF", "as_of_local is required as YYYY-MM-DDTHH:MM:SS in the forum time zone.", "as_of_local")
        text = as_of_local.strip()
        try:
            as_of_dt = _parse_local_naive(text)
            local_naive = text
        except (ValueError, TypeError):
            try:
                as_of_dt = _parse_utc(text)
                local_naive = _local_naive(as_of_dt)
            except (ValueError, TypeError):
                return _error(400, "INVALID_CUTOFF", "as_of_local must be YYYY-MM-DDTHH:MM:SS in the forum time zone.", "as_of_local")
        now = self._now()
        if as_of_dt > now:
            return _error(
                400,
                "CUTOFF_IN_FUTURE",
                "as_of_local is later than the current instant; a future-dated headcount cannot be issued.",
                "as_of_local",
            )
        floor_dt = self._cutoff_floor(mirror)
        if as_of_dt < floor_dt:
            return _error(
                400,
                "CUTOFF_BEFORE_MIRROR_READ",
                f"as_of_local is earlier than the first read of mirrored schedule version {mirror.schedule_version_number} at {_to_local_str(floor_dt)}; name a later cut-off.",
                "as_of_local",
            )

        confirmed, waitlisted = self._roster_as_of(session_reference, as_of_dt)
        if not confirmed:
            return _error(
                409,
                "NO_CONFIRMED_PARTICIPANTS",
                "No CONFIRMED registration was in force at that cut-off; a headcount of zero cannot be issued.",
                "as_of_local",
            )

        data = self.config.model_dump()
        now_local = _to_local_str(now)
        reference = self._alloc_confirmation_ref(data)
        prior_current = self._current_confirmation(session_reference)
        prior_ref = None
        if prior_current is not None:
            prior_ref = prior_current.headcount_confirmation_reference
            data["headcount_confirmations"][prior_ref]["status"] = "SUPERSEDED"
            data["headcount_confirmations"][prior_ref]["superseded_by_headcount_confirmation_reference"] = reference
        lines = [
            {
                "registration_reference": registration.registration_reference,
                "full_name": registration.full_name,
                "role": registration.role,
                "dietary_code": statement.dietary_code,
                "accessibility_code": statement.accessibility_code,
                "statement_version_number": statement.statement_version_number,
            }
            for registration, statement in confirmed
        ]
        data["headcount_confirmations"][reference] = {
            "headcount_confirmation_reference": reference,
            "session_reference": session_reference,
            "meeting_kind": mirror.meeting_kind,
            "schedule_version_number": mirror.schedule_version_number,
            "confirmed_count": len(lines),
            "waitlisted_count": waitlisted,
            "places": mirror.places,
            "places_held": mirror.places_held,
            "as_of_local": {
                "time_zone": FORUM_TZ,
                "local": local_naive,
                "utc": _to_utc_str(as_of_dt),
            },
            "cut_off_note": cut_off_note,
            "roster_revision_at_issue": mirror.roster_revision,
            "status": "CURRENT",
            "supersedes_headcount_confirmation_reference": prior_ref,
            "superseded_by_headcount_confirmation_reference": None,
            "issued_at": now_local,
            "void_reason_code": None,
            "voided_at": None,
            "void_note": None,
            "lines": lines,
        }
        self._add_event(
            data,
            "HEADCOUNT_ISSUED",
            session_reference,
            confirmation_reference=reference,
            note=cut_off_note,
            changed_fields=["status", "confirmed_count", "lines"],
        )
        if prior_ref is not None:
            self._add_event(
                data,
                "HEADCOUNT_SUPERSEDED",
                session_reference,
                confirmation_reference=prior_ref,
                note=f"Superseded by {reference}.",
                changed_fields=["status", "superseded_by_headcount_confirmation_reference"],
            )
        model = self._commit(data)
        confirmation = model.headcount_confirmations[reference]
        payload = self._confirmation_payload(confirmation)
        return payload

    @tool
    def get_headcount_confirmation(self, headcount_confirmation_reference: str) -> dict:
        """Reads one headcount confirmation with its frozen lines, cut-off and usability flags.

        Args:
            headcount_confirmation_reference: Confirmation reference from
                issue_headcount_confirmation or list_headcount_confirmations.

        Returns:
            dict: the confirmation as issued, both supersession links, and the flags `stale`,
            `session_cancelled`, `session_mirror_voided` and `citable` (true only for a CURRENT,
            non-stale confirmation on an active SCHEDULED session).
        """
        if not isinstance(headcount_confirmation_reference, str) or not headcount_confirmation_reference.strip():
            return _error(400, "MISSING_CONFIRMATION_REFERENCE", "headcount_confirmation_reference is required.", "headcount_confirmation_reference")
        confirmation = self.config.headcount_confirmations.get(headcount_confirmation_reference)
        if confirmation is None:
            return _error(404, "CONFIRMATION_NOT_FOUND", "No headcount confirmation exists with this reference.", "headcount_confirmation_reference")
        payload = self._confirmation_payload(confirmation)
        payload["events"] = [
            e.model_dump() for e in self._events_for(confirmation_reference=headcount_confirmation_reference)
        ]
        return payload

    @tool
    def list_headcount_confirmations(
        self,
        session_reference: Optional[str] = None,
        status: Optional[str] = None,
        as_of_from: Optional[str] = None,
        as_of_to: Optional[str] = None,
        page_size: int = 50,
        continuation: Optional[str] = None,
    ) -> dict:
        """Lists headcount confirmations newest first, with supersession links and stale flags.

        Args:
            session_reference: Restrict to one session; omit for all.
            status: CURRENT, SUPERSEDED or VOIDED; omit for all.
            as_of_from: Earliest local cut-off date to include, YYYY-MM-DD.
            as_of_to: Latest local cut-off date to include, YYYY-MM-DD.
            page_size: Rows per page, 1-200; defaults to 50.
            continuation: Continuation token from the previous page; omit for the first page.

        Returns:
            dict: `pagination` with `continuation`, and `headcount_confirmations` rows with
            counts, the cut-off triple, supersession links and the `stale` flag.
        """
        if status is not None and status not in CONFIRMATION_STATUSES:
            return _error(400, "INVALID_FILTER", "status must be CURRENT, SUPERSEDED or VOIDED.", "status")
        for name, value in (("as_of_from", as_of_from), ("as_of_to", as_of_to)):
            if value is not None:
                try:
                    _parse_date(value)
                except (ValueError, TypeError):
                    return _error(400, "INVALID_FILTER", f"{name} must be YYYY-MM-DD.", name)
        if not isinstance(page_size, int) or isinstance(page_size, bool) or not 1 <= page_size <= 200:
            return _error(400, "INVALID_PAGINATION", "page_size must be an integer between 1 and 200.", "page_size")

        rows = list(self.config.headcount_confirmations.values())
        if session_reference is not None:
            rows = [c for c in rows if c.session_reference == session_reference]
        if status is not None:
            rows = [c for c in rows if c.status == status]
        if as_of_from is not None:
            rows = [c for c in rows if c.as_of_local.local[:10] >= as_of_from]
        if as_of_to is not None:
            rows = [c for c in rows if c.as_of_local.local[:10] <= as_of_to]
        rows.sort(key=lambda c: c.headcount_confirmation_reference, reverse=True)

        page = _paginate(len(rows), page_size, continuation)
        output = []
        for confirmation in rows[page["start"]: page["end"]]:
            output.append(
                {
                    "headcount_confirmation_reference": confirmation.headcount_confirmation_reference,
                    "session_reference": confirmation.session_reference,
                    "meeting_kind": confirmation.meeting_kind,
                    "confirmed_count": confirmation.confirmed_count,
                    "waitlisted_count": confirmation.waitlisted_count,
                    "places": confirmation.places,
                    "places_held": confirmation.places_held,
                    "as_of_local": confirmation.as_of_local.model_dump(),
                    "cut_off_note": confirmation.cut_off_note,
                    "roster_revision_at_issue": confirmation.roster_revision_at_issue,
                    "status": confirmation.status,
                    "supersedes_headcount_confirmation_reference": confirmation.supersedes_headcount_confirmation_reference,
                    "superseded_by_headcount_confirmation_reference": confirmation.superseded_by_headcount_confirmation_reference,
                    "issued_at": confirmation.issued_at,
                    "void_reason_code": confirmation.void_reason_code,
                    "stale": self._confirmation_stale(confirmation),
                }
            )
        return {"pagination": page["pagination"], "headcount_confirmations": output}

    @tool
    def void_headcount_confirmation(
        self,
        headcount_confirmation_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retires a headcount confirmation so it is no longer citable.

        Every frozen field and line stays unchanged and the supersession links remain intact;
        only the citable status changes. A replacement must be issued with
        issue_headcount_confirmation.

        Args:
            headcount_confirmation_reference: Confirmation to retire, from
                list_headcount_confirmations or get_headcount_confirmation.
            reason_code: WRONG_SESSION, WRONG_CUTOFF or DUPLICATE_CONFIRMATION.
            note: Optional free text stored on the void and its event.

        Returns:
            dict: the confirmation reference with `status` VOIDED, `void_reason_code`,
            `confirmed_count`, `as_of_local`, `citable` false and
            `session_has_current_confirmation`.
        """
        if not isinstance(headcount_confirmation_reference, str) or not headcount_confirmation_reference.strip():
            return _error(400, "MISSING_CONFIRMATION_REFERENCE", "headcount_confirmation_reference is required.", "headcount_confirmation_reference")
        if reason_code not in CONFIRMATION_VOID_REASONS:
            return _error(400, "INVALID_REASON_CODE", "reason_code must be WRONG_SESSION, WRONG_CUTOFF or DUPLICATE_CONFIRMATION.", "reason_code")
        confirmation = self.config.headcount_confirmations.get(headcount_confirmation_reference)
        if confirmation is None:
            return _error(404, "CONFIRMATION_NOT_FOUND", "No headcount confirmation exists with this reference.", "headcount_confirmation_reference")
        if confirmation.status == "VOIDED":
            return _error(
                409,
                "CONFIRMATION_ALREADY_VOIDED",
                "This headcount confirmation is already voided.",
                "headcount_confirmation_reference",
            )

        data = self.config.model_dump()
        now_local = _to_local_str(self._now())
        row = data["headcount_confirmations"][headcount_confirmation_reference]
        row["status"] = "VOIDED"
        row["void_reason_code"] = reason_code
        row["voided_at"] = now_local
        row["void_note"] = note
        self._add_event(
            data,
            "HEADCOUNT_VOIDED",
            confirmation.session_reference,
            confirmation_reference=headcount_confirmation_reference,
            reason_code=reason_code,
            note=note,
            changed_fields=["status", "void_reason_code"],
        )
        model = self._commit(data)
        voided = model.headcount_confirmations[headcount_confirmation_reference]
        current = self._current_confirmation(voided.session_reference)
        return {
            "headcount_confirmation_reference": voided.headcount_confirmation_reference,
            "session_reference": voided.session_reference,
            "status": voided.status,
            "void_reason_code": voided.void_reason_code,
            "confirmed_count": voided.confirmed_count,
            "as_of_local": voided.as_of_local.model_dump(),
            "superseded_by_headcount_confirmation_reference": voided.superseded_by_headcount_confirmation_reference,
            "citable": False,
            "session_has_current_confirmation": current is not None,
            "note": note,
        }


DATABASE_SCHEMA = [
    Instant,
    PriorRead,
    SessionMirror,
    Registration,
    ParticipantStatement,
    ConfirmationLine,
    HeadcountConfirmation,
    RegistrationEvent,
    GuestListConfig,
]

TOOL_CLASS = GuestList
