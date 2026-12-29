"""BriefHearings - the hearing clerk's append-only docket for ARB-2026-014.

Simulator-local docket surface for Penrose Arbitration Services.  The stream
records *what paper was lodged, by whom and when*; it never decides witness
effectiveness and never carries evidence tags, fact-status words or brief
capacity.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator

from src.utils.decorator import tool

CASE_KEY = "ARB-2026-014"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"

WITNESS_KEYS: List[str] = ["W-01", "W-02", "W-03", "W-04", "W-05"]
EXHIBIT_KEYS: List[str] = [f"E-{i:02d}" for i in range(1, 13)]
HEARING_KEYS: List[str] = ["H-1", "H-2"]
SUBJECT_KEYS: Dict[str, List[str]] = {
    "WITNESS": WITNESS_KEYS,
    "EXHIBIT": EXHIBIT_KEYS,
    "HEARING": HEARING_KEYS,
}

EVENT_TYPES: List[str] = [
    "CASE_DOCKETED",
    "HEARING_SCHEDULED",
    "HEARING_RULING",
    "HEARING_CONTINUED",
    "WITNESS_AMENDMENT",
    "WITNESS_WITHDRAWAL",
    "WITNESS_REINSTATEMENT",
    "EXHIBIT_FILED",
    "NOTICE",
    "DOCKET_CORRECTION",
]
LODGE_TYPES: List[str] = [
    "CASE_DOCKETED",
    "HEARING_SCHEDULED",
    "WITNESS_AMENDMENT",
    "WITNESS_WITHDRAWAL",
    "WITNESS_REINSTATEMENT",
    "EXHIBIT_FILED",
    "NOTICE",
]
FILING_PARTIES: List[str] = ["LOCAL_218", "AUTHORITY", "JOINT", "TRIBUNAL"]
HEARING_STATUSES: List[str] = ["SCHEDULED", "HELD", "CONTINUED"]
SUBJECT_REQUIRED: List[str] = [
    "WITNESS_AMENDMENT",
    "WITNESS_WITHDRAWAL",
    "WITNESS_REINSTATEMENT",
    "EXHIBIT_FILED",
    "HEARING_SCHEDULED",
    "HEARING_RULING",
    "HEARING_CONTINUED",
]

CLERK = "hearing clerk, Penrose Arbitration Services"
AUTHORITY_COUNSEL = "D. Whitfield, counsel for Tidewater Transit Authority"
LOCAL_COUNSEL = "P. Okonjo, counsel for Local 218"
ARBITRATOR = "Arbitrator D. Okonkwo"

MAX_TITLE = 300
MAX_NOTE = 500
MAX_RULING = 4000
MAX_WINDOW_DAYS = 366


# --------------------------------------------------------------------------
# time helpers - every instant is UTC, every civil date is America/New_York
# --------------------------------------------------------------------------


def _make_ny_tz():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo("America/New_York")
    except Exception:  # pragma: no cover - tzdata missing
        return timezone(timedelta(hours=-4), "EDT")


NY_TZ = _make_ny_tz()

_INSTANT_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?(Z|[+-]\d{2}:\d{2})$"
)
_CIVIL_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LOCAL_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (\d{2}):(\d{2}) (EDT|EST)$")
_REF_RE = re.compile(r"^DKT-(\d+)$")


def _parse_instant(text: str) -> datetime:
    if not isinstance(text, str):
        raise ValueError("instant must be a string")
    match = _INSTANT_RE.match(text)
    if not match:
        raise ValueError(f"{text!r} is not an RFC 3339 instant")
    year, month, day, hour, minute, second, frac, offset = match.groups()
    micro = int((frac or "0").ljust(6, "0"))
    if offset == "Z":
        tz = timezone.utc
    else:
        sign = 1 if offset[0] == "+" else -1
        tz = timezone(sign * timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6])))
    return datetime(
        int(year), int(month), int(day), int(hour), int(minute), int(second), micro, tzinfo=tz
    )


def _fmt_utc(moment: datetime) -> str:
    moment = moment.astimezone(timezone.utc)
    base = moment.strftime("%Y-%m-%dT%H:%M:%S")
    if moment.microsecond:
        return base + "." + f"{moment.microsecond:06d}".rstrip("0") + "Z"
    return base + "Z"


def _local(moment: datetime) -> datetime:
    return moment.astimezone(NY_TZ)


def _abbrev(local_moment: datetime) -> str:
    name = local_moment.tzname() or ""
    if name in ("EDT", "EST"):
        return name
    return "EDT" if 3 <= local_moment.month <= 10 else "EST"


def _fmt_local(moment: datetime) -> str:
    local_moment = _local(moment)
    return f"{local_moment.strftime('%Y-%m-%d %H:%M')} {_abbrev(local_moment)}"


def _local_date(moment: datetime) -> str:
    return _local(moment).strftime("%Y-%m-%d")


def _parse_civil_date(text: str) -> date:
    if not isinstance(text, str) or not _CIVIL_DATE_RE.match(text):
        raise ValueError(f"{text!r} is not a YYYY-MM-DD civil date")
    parsed = date.fromisoformat(text)
    if parsed.isoformat() != text:
        raise ValueError(f"{text!r} is not a YYYY-MM-DD civil date")
    return parsed


def _parse_local_start(text: str) -> datetime:
    """Parse 'YYYY-MM-DD HH:MM EDT' in America/New_York into a UTC instant."""
    if not isinstance(text, str):
        raise ValueError("local start must be a string")
    match = _LOCAL_RE.match(text)
    if not match:
        raise ValueError(f"{text!r} is not a 'YYYY-MM-DD HH:MM EDT' local start")
    year, month, day, hour, minute = (int(part) for part in match.groups()[:5])
    naive = datetime(year, month, day, hour, minute)
    as_local = naive.replace(tzinfo=NY_TZ)
    instant = as_local.astimezone(timezone.utc)
    if _fmt_local(instant) != text:
        raise ValueError(f"{text!r} is not a real America/New_York wall time the docket can echo")
    return instant


def _late_lodged(recorded_at: str, event_date: str) -> bool:
    return _local_date(_parse_instant(recorded_at)) > event_date


def _sort_key(event: dict):
    return (
        event["event_date"],
        _parse_instant(event["recorded_at"]),
        event["filing_reference"],
    )


def _active_head(events: Dict[str, dict], reference: Optional[str]) -> Optional[str]:
    """Follow a correction chain forward to its ACTIVE head reference."""
    if reference is None:
        return None
    current = reference
    guard = 0
    while guard < 100:
        event = events.get(current)
        if not event:
            return None
        nxt = event.get("superseded_by")
        if not nxt:
            return current
        current = nxt
        guard += 1
    return current


class _Refusal(Exception):
    """Internal control-flow exception carrying a public refusal body."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra


# --------------------------------------------------------------------------
# schema
# --------------------------------------------------------------------------


class SubjectRef(BaseModel):
    ref_type: Literal["WITNESS", "EXHIBIT", "HEARING"]
    key: str

    @model_validator(mode="after")
    def _known_key(self):
        allowed = SUBJECT_KEYS[self.ref_type]
        if self.key not in allowed:
            raise ValueError(
                f"subject_refs key {self.key!r} is not a known {self.ref_type} key; "
                f"accepted: {', '.join(allowed)}"
            )
        return self


class HearingRecord(BaseModel):
    hearing_key: Literal["H-1", "H-2"]
    hearing_type: Literal["PRELIMINARY", "EVIDENTIARY"]
    status: Literal["SCHEDULED", "HELD", "CONTINUED"]
    scheduled_start_utc: str
    scheduled_start_local: str
    original_start_utc: str
    held_on: Optional[str] = None
    location: str
    presiding_arbitrator: str
    disposition_filing_reference: Optional[str] = None

    @field_validator("scheduled_start_utc", "original_start_utc")
    @classmethod
    def _instant(cls, value: str) -> str:
        _parse_instant(value)
        return value

    @field_validator("held_on")
    @classmethod
    def _civil(cls, value: Optional[str]) -> Optional[str]:
        if value is not None:
            _parse_civil_date(value)
        return value


class DocketEvent(BaseModel):
    filing_reference: str
    sequence: int = Field(ge=1)
    event_type: Literal[
        "CASE_DOCKETED",
        "HEARING_SCHEDULED",
        "HEARING_RULING",
        "HEARING_CONTINUED",
        "WITNESS_AMENDMENT",
        "WITNESS_WITHDRAWAL",
        "WITNESS_REINSTATEMENT",
        "EXHIBIT_FILED",
        "NOTICE",
        "DOCKET_CORRECTION",
    ]
    event_date: str
    recorded_at: str
    late_lodged: bool
    filing_party: Literal["LOCAL_218", "AUTHORITY", "JOINT", "TRIBUNAL"]
    filers: List[str]
    document_title: str
    summary_note: Optional[str] = None
    subject_refs: List[SubjectRef] = Field(default_factory=list)
    record_status: Literal["ACTIVE", "SUPERSEDED"]
    supersedes_filing_reference: Optional[str] = None
    superseded_by: Optional[str] = None
    correction_reason: Optional[str] = None
    ruling_text: Optional[str] = None
    continued_to_utc: Optional[str] = None
    continued_to_local: Optional[str] = None

    @field_validator("filing_reference")
    @classmethod
    def _reference(cls, value: str) -> str:
        if not _REF_RE.match(value):
            raise ValueError(f"filing_reference {value!r} must be DKT-nnnn")
        return value

    @field_validator("event_date")
    @classmethod
    def _event_date(cls, value: str) -> str:
        _parse_civil_date(value)
        return value

    @field_validator("recorded_at")
    @classmethod
    def _recorded_at(cls, value: str) -> str:
        _parse_instant(value)
        return value

    @field_validator("filers")
    @classmethod
    def _filers(cls, value: List[str]) -> List[str]:
        if not value:
            raise ValueError("filers must name at least one filer")
        return value

    @model_validator(mode="after")
    def _consistent(self):
        if self.event_type == "DOCKET_CORRECTION":
            if not self.supersedes_filing_reference:
                raise ValueError("a DOCKET_CORRECTION event requires supersedes_filing_reference")
            if not self.correction_reason:
                raise ValueError("a DOCKET_CORRECTION event requires correction_reason")
        else:
            if self.supersedes_filing_reference is not None:
                raise ValueError("only a DOCKET_CORRECTION event carries supersedes_filing_reference")
            if self.correction_reason is not None:
                raise ValueError("only a DOCKET_CORRECTION event carries correction_reason")
        if self.record_status == "SUPERSEDED":
            if not self.superseded_by:
                raise ValueError("a SUPERSEDED entry requires superseded_by")
        elif self.superseded_by is not None:
            raise ValueError("an ACTIVE entry must not carry superseded_by")
        if self.event_type == "HEARING_RULING" and not self.ruling_text:
            raise ValueError("a HEARING_RULING event requires ruling_text")
        if self.event_type == "HEARING_CONTINUED" and not (
            self.continued_to_utc and self.continued_to_local
        ):
            raise ValueError("a HEARING_CONTINUED event requires continued_to_utc and continued_to_local")
        if self.event_type in SUBJECT_REQUIRED and not self.subject_refs:
            raise ValueError(f"a {self.event_type} event requires at least one subject_refs entry")
        return self


class DocketStream(BaseModel):
    case_key: str = CASE_KEY
    event_count: int = Field(default=0, ge=0)
    head_filing_reference: Optional[str] = None
    next_sequence: int = Field(default=0, ge=0)


def _default_hearings() -> Dict[str, HearingRecord]:
    rows = [
        {
            "hearing_key": "H-1",
            "hearing_type": "PRELIMINARY",
            "status": "HELD",
            "scheduled_start_utc": "2026-07-08T14:00:00Z",
            "scheduled_start_local": "2026-07-08 10:00 EDT",
            "original_start_utc": "2026-07-08T14:00:00Z",
            "held_on": "2026-07-08",
            "location": "Hearing Room 1, 400 Byrd Street, Richmond, VA",
            "presiding_arbitrator": ARBITRATOR,
            "disposition_filing_reference": "DKT-0003",
        },
        {
            "hearing_key": "H-2",
            "hearing_type": "EVIDENTIARY",
            "status": "SCHEDULED",
            "scheduled_start_utc": "2026-07-22T13:30:00Z",
            "scheduled_start_local": "2026-07-22 09:30 EDT",
            "original_start_utc": "2026-07-22T13:30:00Z",
            "held_on": None,
            "location": "Hearing Room 2, 400 Byrd Street, Richmond, VA",
            "presiding_arbitrator": ARBITRATOR,
            "disposition_filing_reference": None,
        },
    ]
    return {row["hearing_key"]: HearingRecord(**row) for row in rows}


def _default_events() -> Dict[str, DocketEvent]:
    rows = [
        {
            "filing_reference": "DKT-0001",
            "sequence": 1,
            "event_type": "CASE_DOCKETED",
            "event_date": "2026-06-05",
            "recorded_at": "2026-06-05T14:20:00Z",
            "late_lodged": False,
            "filing_party": "LOCAL_218",
            "filers": [LOCAL_COUNSEL],
            "document_title": "Grievance ARB-2026-014 docketed, Local 218 v. Tidewater Transit Authority",
            "summary_note": "Grievance of the 2026-06-03 discipline of Tessa Marlowe (W-01).",
            "subject_refs": [],
            "record_status": "ACTIVE",
        },
        {
            "filing_reference": "DKT-0002",
            "sequence": 2,
            "event_type": "HEARING_SCHEDULED",
            "event_date": "2026-06-26",
            "recorded_at": "2026-06-26T18:10:00Z",
            "late_lodged": False,
            "filing_party": "TRIBUNAL",
            "filers": [CLERK],
            "document_title": "Notice of preliminary hearing H-1",
            "summary_note": "H-1 set for 2026-07-08 10:00 EDT, Hearing Room 1, 400 Byrd Street.",
            "subject_refs": [{"ref_type": "HEARING", "key": "H-1"}],
            "record_status": "ACTIVE",
        },
        {
            "filing_reference": "DKT-0003",
            "sequence": 3,
            "event_type": "HEARING_RULING",
            "event_date": "2026-07-08",
            "recorded_at": "2026-07-08T19:45:00Z",
            "late_lodged": False,
            "filing_party": "TRIBUNAL",
            "filers": [ARBITRATOR],
            "document_title": "Preliminary order, hearing H-1",
            "summary_note": None,
            "subject_refs": [{"ref_type": "HEARING", "key": "H-1"}],
            "record_status": "ACTIVE",
            "ruling_text": (
                "H-2 calendared for 2026-07-22 09:30 EDT; filing window 2026-07-13 "
                "through 2026-07-20."
            ),
        },
        {
            "filing_reference": "DKT-0004",
            "sequence": 4,
            "event_type": "HEARING_SCHEDULED",
            "event_date": "2026-07-09",
            "recorded_at": "2026-07-09T13:05:00Z",
            "late_lodged": False,
            "filing_party": "TRIBUNAL",
            "filers": [CLERK],
            "document_title": "Notice of evidentiary hearing H-2",
            "summary_note": "H-2 calendared for 2026-07-22 09:30 EDT, Hearing Room 2.",
            "subject_refs": [{"ref_type": "HEARING", "key": "H-2"}],
            "record_status": "ACTIVE",
        },
        {
            "filing_reference": "DKT-0005",
            "sequence": 5,
            "event_type": "NOTICE",
            "event_date": "2026-07-13",
            "recorded_at": "2026-07-13T15:30:00Z",
            "late_lodged": False,
            "filing_party": "AUTHORITY",
            "filers": [AUTHORITY_COUNSEL],
            "document_title": "Notice confirming the exhibition and filing window",
            "summary_note": "Authority confirms the 2026-07-13 through 2026-07-20 filing window.",
            "subject_refs": [],
            "record_status": "ACTIVE",
        },
        {
            "filing_reference": "DKT-0006",
            "sequence": 6,
            "event_type": "WITNESS_AMENDMENT",
            "event_date": "2026-07-17",
            "recorded_at": "2026-07-17T15:42:00Z",
            "late_lodged": False,
            "filing_party": "AUTHORITY",
            "filers": [AUTHORITY_COUNSEL],
            "document_title": "Corrected statement of Renata Silvestri (W-03)",
            "summary_note": "Amendment to the 2026-06-10 statement of W-03 lodged.",
            "subject_refs": [{"ref_type": "WITNESS", "key": "W-03"}],
            "record_status": "ACTIVE",
        },
        {
            "filing_reference": "DKT-0007",
            "sequence": 7,
            "event_type": "WITNESS_WITHDRAWAL",
            "event_date": "2026-07-17",
            "recorded_at": "2026-07-17T19:05:00Z",
            "late_lodged": False,
            "filing_party": "AUTHORITY",
            "filers": [AUTHORITY_COUNSEL],
            "document_title": "Notice of withdrawal of statement of Bev Osei (W-04)",
            "summary_note": "Withdrawal notice lodged on 2026-07-17.",
            "subject_refs": [{"ref_type": "WITNESS", "key": "W-04"}],
            "record_status": "ACTIVE",
        },
        {
            "filing_reference": "DKT-0008",
            "sequence": 8,
            "event_type": "EXHIBIT_FILED",
            "event_date": "2026-07-17",
            "recorded_at": "2026-07-17T20:20:00Z",
            "late_lodged": False,
            "filing_party": "JOINT",
            "filers": [AUTHORITY_COUNSEL, LOCAL_COUNSEL],
            "document_title": "Yard-log extract, 2026-05-28 14:05",
            "summary_note": None,
            "subject_refs": [{"ref_type": "EXHIBIT", "key": "E-12"}],
            "record_status": "ACTIVE",
        },
    ]
    return {row["filing_reference"]: DocketEvent(**row) for row in rows}


def _default_stream() -> DocketStream:
    return DocketStream(
        case_key=CASE_KEY,
        event_count=8,
        head_filing_reference="DKT-0008",
        next_sequence=8,
    )


class BriefHearingsState(BaseModel):
    """Complete opening world of the ARB-2026-014 docket."""

    current_time: str = OPENING_INSTANT
    stream: DocketStream = Field(default_factory=_default_stream)
    hearings: Dict[str, HearingRecord] = Field(default_factory=_default_hearings)
    docket_events: Dict[str, DocketEvent] = Field(default_factory=_default_events)

    @field_validator("current_time")
    @classmethod
    def _clock(cls, value: str) -> str:
        _parse_instant(value)
        return value

    @model_validator(mode="after")
    def _keyed(self):
        for key, hearing in self.hearings.items():
            if key != hearing.hearing_key:
                raise ValueError(
                    f"hearings[{key!r}] must be stored under its hearing_key "
                    f"{hearing.hearing_key!r}"
                )
            _parse_instant(hearing.scheduled_start_utc)
            if hearing.scheduled_start_local != _fmt_local(_parse_instant(hearing.scheduled_start_utc)):
                raise ValueError(
                    f"hearing {key} scheduled_start_local must be the America/New_York "
                    f"rendering {_fmt_local(_parse_instant(hearing.scheduled_start_utc))!r}"
                )
        for key, event in self.docket_events.items():
            if key != event.filing_reference:
                raise ValueError(
                    f"docket_events[{key!r}] must be stored under its filing_reference "
                    f"{event.filing_reference!r}"
                )
        if self.stream.case_key != CASE_KEY:
            raise ValueError(f"stream.case_key must be {CASE_KEY!r}")
        return self


DATABASE_SCHEMA = [SubjectRef, HearingRecord, DocketEvent, DocketStream, BriefHearingsState]

AUTHORING_POLICY = {
    "seed": ["/hearings", "/docket_events"],
    "advance": [],
    "protected": [
        "/stream/case_key",
        "/docket_events/*/filing_reference",
        "/docket_events/*/sequence",
        "/hearings/*/hearing_key",
    ],
    "collections": {
        "/docket_events": {"key": "filing_reference"},
        "/hearings": {"key": "hearing_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed / Advance writes to the docket state."""
    events = after.get("docket_events") or {}
    hearings = after.get("hearings") or {}
    stream = after.get("stream") or {}

    if stream.get("case_key") != CASE_KEY:
        raise ValueError(
            f"stream.case_key must be {CASE_KEY!r}; accepted value: {CASE_KEY}"
        )

    seen_sequences: Dict[int, str] = {}
    for ref, event in events.items():
        if event.get("filing_reference") != ref:
            raise ValueError(
                f"docket_events[{ref!r}].filing_reference is "
                f"{event.get('filing_reference')!r}; accepted value: {ref}"
            )
        if not _REF_RE.match(ref or ""):
            raise ValueError(f"docket_events key {ref!r} must be DKT-nnnn")
        try:
            _parse_civil_date(event.get("event_date"))
            _parse_instant(event.get("recorded_at"))
        except (ValueError, TypeError) as exc:
            raise ValueError(f"docket_events[{ref}].event_date/recorded_at: {exc}") from None
        if event.get("event_type") not in EVENT_TYPES:
            raise ValueError(
                f"docket_events[{ref}].event_type {event.get('event_type')!r} is not one of "
                f"{', '.join(EVENT_TYPES)}"
            )
        if event.get("filing_party") not in FILING_PARTIES:
            raise ValueError(
                f"docket_events[{ref}].filing_party {event.get('filing_party')!r} is not one of "
                f"{', '.join(FILING_PARTIES)}"
            )
        if event.get("record_status") not in ("ACTIVE", "SUPERSEDED"):
            raise ValueError(
                f"docket_events[{ref}].record_status {event.get('record_status')!r} must be "
                "ACTIVE or SUPERSEDED"
            )
        if not event.get("filers"):
            raise ValueError(f"docket_events[{ref}].filers must name at least one filer")
        sequence = event.get("sequence")
        if not isinstance(sequence, int) or isinstance(sequence, bool) or sequence < 1:
            raise ValueError(f"docket_events[{ref}].sequence must be a positive integer")
        if sequence in seen_sequences:
            raise ValueError(
                f"docket_events[{ref}].sequence {sequence} duplicates "
                f"docket_events[{seen_sequences[sequence]}]; sequences must be unique"
            )
        seen_sequences[sequence] = ref
        for subject in event.get("subject_refs") or []:
            ref_type = subject.get("ref_type")
            if ref_type not in SUBJECT_KEYS:
                raise ValueError(
                    f"docket_events[{ref}].subject_refs ref_type {ref_type!r} must be WITNESS, "
                    "EXHIBIT or HEARING"
                )
            if subject.get("key") not in SUBJECT_KEYS[ref_type]:
                raise ValueError(
                    f"docket_events[{ref}].subject_refs key {subject.get('key')!r} is not a "
                    f"known {ref_type} key; accepted: {', '.join(SUBJECT_KEYS[ref_type])}"
                )
            if ref_type == "HEARING" and subject.get("key") not in hearings:
                raise ValueError(
                    f"docket_events[{ref}].subject_refs names hearing {subject.get('key')!r} "
                    f"which is not in hearings; accepted: {', '.join(HEARING_KEYS)}"
                )
        superseded_by = event.get("superseded_by")
        if superseded_by is not None:
            correction = events.get(superseded_by)
            if correction is None:
                raise ValueError(
                    f"docket_events[{ref}].superseded_by {superseded_by!r} is not in the stream"
                )
            if correction.get("supersedes_filing_reference") != ref:
                raise ValueError(
                    f"docket_events[{ref}].superseded_by {superseded_by!r} must name a "
                    f"DOCKET_CORRECTION whose supersedes_filing_reference is {ref!r}"
                )
        target = event.get("supersedes_filing_reference")
        if target is not None:
            original = events.get(target)
            if original is None:
                raise ValueError(
                    f"docket_events[{ref}].supersedes_filing_reference {target!r} is not in the stream"
                )
            if original.get("superseded_by") != ref:
                raise ValueError(
                    f"docket_events[{ref}].supersedes_filing_reference {target!r} must have "
                    f"superseded_by {ref!r}"
                )

    for key, hearing in hearings.items():
        if key != hearing.get("hearing_key"):
            raise ValueError(
                f"hearings[{key!r}].hearing_key is {hearing.get('hearing_key')!r}; "
                f"accepted value: {key}"
            )
        if key not in HEARING_KEYS:
            raise ValueError(f"hearings key {key!r} must be H-1 or H-2")
        if hearing.get("status") not in HEARING_STATUSES:
            raise ValueError(
                f"hearings[{key}].status {hearing.get('status')!r} is not one of "
                f"{', '.join(HEARING_STATUSES)}"
            )
        disposition = hearing.get("disposition_filing_reference")
        if disposition is not None and disposition not in events:
            raise ValueError(
                f"hearings[{key}].disposition_filing_reference {disposition!r} is not in the stream"
            )

    if mode == "seed":
        committed = {
            "document_title",
            "event_date",
            "recorded_at",
            "filing_party",
            "filers",
            "sequence",
            "event_type",
            "subject_refs",
        }
        for ref, old in (before.get("docket_events") or {}).items():
            new = events.get(ref)
            if new is None:
                raise ValueError(
                    f"docket event {ref} may not be removed by Seed; the stream is append-only"
                )
            for field in committed:
                if new.get(field) != old.get(field):
                    raise ValueError(
                        f"docket_events[{ref}].{field} is committed history and may not be "
                        f"rewritten by Seed (was {old.get(field)!r}, would become "
                        f"{new.get(field)!r}); append a DOCKET_CORRECTION through the docket "
                        "instead"
                    )
        for key, old in (before.get("hearings") or {}).items():
            new = hearings.get(key)
            if new is None:
                raise ValueError(
                    f"hearing {key} may not be removed by Seed; accepted hearings: "
                    f"{', '.join(HEARING_KEYS)}"
                )
            if new.get("original_start_utc") != old.get("original_start_utc"):
                raise ValueError(
                    f"hearings[{key}].original_start_utc is immutable "
                    f"(was {old.get('original_start_utc')!r})"
                )


# --------------------------------------------------------------------------
# serializers
# --------------------------------------------------------------------------


def _subject_list(event: dict) -> List[dict]:
    return [
        {"ref_type": subject["ref_type"], "key": subject["key"]}
        for subject in event.get("subject_refs") or []
    ]


def _compact_event(event: dict) -> dict:
    return {
        "filing_reference": event["filing_reference"],
        "event_type": event["event_type"],
        "event_date": event["event_date"],
        "recorded_at": event["recorded_at"],
        "late_lodged": event["late_lodged"],
        "filing_party": event["filing_party"],
        "filers": list(event["filers"]),
        "document_title": event["document_title"],
        "subject_refs": _subject_list(event),
        "record_status": event["record_status"],
        "superseded_by": event["superseded_by"],
    }


def _hearing_event(event: dict) -> dict:
    return {
        "filing_reference": event["filing_reference"],
        "event_type": event["event_type"],
        "event_date": event["event_date"],
        "recorded_at": event["recorded_at"],
        "filing_party": event["filing_party"],
        "filers": list(event["filers"]),
        "document_title": event["document_title"],
        "subject_refs": _subject_list(event),
        "record_status": event["record_status"],
        "superseded_by": event["superseded_by"],
        "ruling_text": event["ruling_text"],
        "continued_to_local": event["continued_to_local"],
    }


def _full_event(event: dict) -> dict:
    return {
        "filing_reference": event["filing_reference"],
        "event_type": event["event_type"],
        "event_date": event["event_date"],
        "recorded_at": event["recorded_at"],
        "late_lodged": event["late_lodged"],
        "filing_party": event["filing_party"],
        "filers": list(event["filers"]),
        "document_title": event["document_title"],
        "summary_note": event["summary_note"],
        "subject_refs": _subject_list(event),
        "record_status": event["record_status"],
        "supersedes_filing_reference": event["supersedes_filing_reference"],
        "superseded_by": event["superseded_by"],
        "correction_reason": event["correction_reason"],
        "ruling_text": event["ruling_text"],
        "continued_to_utc": event["continued_to_utc"],
        "continued_to_local": event["continued_to_local"],
    }


def _hearing_public(hearing: dict, events: Optional[Dict[str, dict]] = None) -> dict:
    disposition = hearing["disposition_filing_reference"]
    if events is not None and disposition is not None:
        head = _active_head(events, disposition)
        if head is not None:
            disposition = head
    return {
        "hearing_key": hearing["hearing_key"],
        "hearing_type": hearing["hearing_type"],
        "status": hearing["status"],
        "scheduled_start_utc": hearing["scheduled_start_utc"],
        "scheduled_start_local": hearing["scheduled_start_local"],
        "held_on": hearing["held_on"],
        "location": hearing["location"],
        "presiding_arbitrator": hearing["presiding_arbitrator"],
        "original_start_utc": hearing["original_start_utc"],
        "disposition_filing_reference": disposition,
    }


# --------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------


class BriefHearings:
    """Append-only hearing and filing docket for ARB-2026-014."""

    def __init__(self, config: dict):
        self.config = BriefHearingsState(**config)

    # -- clock ---------------------------------------------------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_str(self) -> str:
        return _fmt_utc(self._now())

    def _today(self) -> str:
        return _local_date(self._now())

    # -- stream head ---------------------------------------------------
    def _events(self) -> Dict[str, DocketEvent]:
        return self.config.docket_events

    def _dump(self) -> dict:
        return self.config.model_dump()

    def _events_dump(self) -> Dict[str, dict]:
        return {ref: event.model_dump() for ref, event in self.config.docket_events.items()}

    def _head_fields(self) -> dict:
        events = self.config.docket_events
        head = None
        if events:
            head = max(events.values(), key=lambda item: item.sequence).filing_reference
        return {"event_count": len(events), "stream_head_filing_reference": head}

    def _case_key(self) -> str:
        return self.config.stream.case_key

    def _envelope(self) -> dict:
        return {
            "case_key": self._case_key(),
            "as_of": self._now_str(),
            **self._head_fields(),
        }

    # -- refusals ------------------------------------------------------
    def _refuse(self, code, message, field=None, write=False, **extra) -> dict:
        error: Dict[str, Union[str, int]] = {"code": code, "message": message}
        if field:
            error["field"] = field
        if extra:
            error.update(extra)
        if not write:
            return {"error": error}
        return {
            "case_key": self._case_key(),
            "as_of": self._now_str(),
            **self._head_fields(),
            "error": error,
        }

    def _refusal_body(self, exc: _Refusal, write: bool) -> dict:
        return self._refuse(exc.code, exc.message, exc.field, write=write, **exc.extra)

    def _check_case(self, case_key) -> None:
        if not isinstance(case_key, str) or case_key.strip() != self._case_key():
            raise _Refusal(
                "unknown_case",
                f"No case with that key is served by this docket; accepted value: "
                f"{self._case_key()}.",
                "case_key",
            )

    def _check_hearing(self, hearing_key) -> HearingRecord:
        if not isinstance(hearing_key, str) or hearing_key not in self.config.hearings:
            raise _Refusal(
                "unknown_hearing",
                f"No hearing with that key exists for this case; accepted values: "
                f"{', '.join(k for k in HEARING_KEYS if k in self.config.hearings)}.",
                "hearing_key",
            )
        return self.config.hearings[hearing_key]

    # -- field validators ---------------------------------------------
    def _text(self, value, field, max_length=None, allow_empty=False) -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_value", f"{field} must be a string.", field)
        if not allow_empty and not value.strip():
            raise _Refusal("empty_field", f"{field} must not be empty.", field)
        if max_length is not None and len(value) > max_length:
            raise _Refusal(
                "invalid_value",
                f"{field} must be at most {max_length} characters; got {len(value)}.",
                field,
            )
        return value

    def _filers(self, value, field="filers") -> List[str]:
        if not isinstance(value, list) or not value:
            raise _Refusal(
                "empty_field",
                f"{field} must be a non-empty array of name-and-capacity strings.",
                field,
            )
        cleaned: List[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise _Refusal(
                    "invalid_value",
                    f"{field} entries must be non-empty strings; got {item!r}.",
                    field,
                )
            cleaned.append(item)
        return cleaned

    def _subjects(self, value, event_type: str, field="subject_refs") -> List[dict]:
        if not isinstance(value, list):
            raise _Refusal(
                "invalid_value",
                f"{field} must be an array of {{ref_type, key}} objects.",
                field,
            )
        cleaned: List[dict] = []
        for item in value:
            if not isinstance(item, dict):
                raise _Refusal(
                    "invalid_value",
                    f"{field} entries must be objects with ref_type and key; got {item!r}.",
                    field,
                )
            ref_type = item.get("ref_type")
            key = item.get("key")
            if not isinstance(ref_type, str) or ref_type not in SUBJECT_KEYS:
                raise _Refusal(
                    "invalid_value",
                    f"{field} ref_type must be WITNESS, EXHIBIT or HEARING; got {ref_type!r}.",
                    field,
                )
            if not isinstance(key, str):
                raise _Refusal(
                    "invalid_value",
                    f"{field} key must be a string; got {key!r}.",
                    field,
                )
            if key not in SUBJECT_KEYS[ref_type]:
                raise _Refusal(
                    "unknown_subject_key",
                    f"{field} key {key!r} is not a known {ref_type} key; accepted: "
                    f"{', '.join(SUBJECT_KEYS[ref_type])}.",
                    field,
                )
            entry = {"ref_type": ref_type, "key": key}
            if entry not in cleaned:
                cleaned.append(entry)
        if event_type in SUBJECT_REQUIRED and not cleaned:
            raise _Refusal(
                "empty_field",
                f"{field} must name at least one subject for a {event_type} event.",
                field,
            )
        return cleaned

    def _event_date(self, value, field="event_date") -> str:
        if not isinstance(value, str):
            raise _Refusal("invalid_value", f"{field} must be a YYYY-MM-DD string.", field)
        try:
            _parse_civil_date(value)
        except ValueError as exc:
            raise _Refusal("invalid_value", f"{field}: {exc}", field) from None
        return value

    def _recorded_at(self, value, field="recorded_at") -> str:
        if not isinstance(value, str):
            raise _Refusal(
                "invalid_value", f"{field} must be an RFC 3339 UTC instant string.", field
            )
        try:
            instant = _parse_instant(value)
        except ValueError as exc:
            raise _Refusal("invalid_value", f"{field}: {exc}", field) from None
        if instant.utcoffset() != timedelta(0):
            raise _Refusal(
                "invalid_value",
                f"{field} must be a UTC instant (Z or +00:00); got offset "
                f"{instant.utcoffset()}.",
                field,
            )
        if instant > self._now():
            raise _Refusal(
                "invalid_value",
                f"{field} must not be later than the current instant {self._now_str()}.",
                field,
            )
        return _fmt_utc(instant)

    def _future_guard(self, event_date: str) -> None:
        if event_date > self._today():
            raise _Refusal(
                "future_event_date",
                f"event_date must not be later than the current America/New_York date "
                f"{self._today()}.",
                "event_date",
            )

    # -- allocation ----------------------------------------------------
    def _allocate(self, dump: dict):
        events = dump.get("docket_events") or {}
        taken_sequences = {
            event.get("sequence") for event in events.values() if isinstance(event.get("sequence"), int)
        }
        taken_numbers = set()
        for ref in events:
            match = _REF_RE.match(ref or "")
            if match:
                taken_numbers.add(int(match.group(1)))
        stream_next = dump.get("stream", {}).get("next_sequence") or 0
        seed = max([stream_next, *taken_sequences, *taken_numbers, 0])
        sequence = seed + 1
        while sequence in taken_sequences or f"DKT-{sequence:04d}" in events:
            sequence += 1
        return sequence, f"DKT-{sequence:04d}"

    def _install(self, dump: dict) -> BriefHearingsState:
        state = BriefHearingsState(**dump)
        self.config = state
        return state

    # -- shared reads --------------------------------------------------
    def _events_sorted(self) -> List[dict]:
        return sorted(
            (event.model_dump() for event in self.config.docket_events.values()),
            key=_sort_key,
        )

    def _root_type(self, events: Dict[str, DocketEvent], reference: str) -> str:
        current = events.get(reference)
        seen = 0
        while current is not None and current.supersedes_filing_reference and seen < 50:
            nxt = events.get(current.supersedes_filing_reference)
            if nxt is None:
                break
            current = nxt
            seen += 1
        return current.event_type if current is not None else ""

    # -- tool: list_hearings ------------------------------------------
    @tool
    def list_hearings(self, case_key: str) -> dict:
        """List the hearings of record for the docket and echo the stream head.

        Args:
            case_key: Case identifier; this docket serves only 'ARB-2026-014'.

        Returns:
            case_key, as_of, event_count, stream_head_filing_reference and hearings[] ordered
            H-1 then H-2, each with hearing_key, hearing_type, status, scheduled_start_utc,
            scheduled_start_local, held_on, location, presiding_arbitrator,
            original_start_utc and disposition_filing_reference; that reference always names the
            ACTIVE ruling or continuance entry (a DOCKET_CORRECTION when the original was
            repaired), so it opens with record_status ACTIVE.
        """
        try:
            self._check_case(case_key)
        except _Refusal as exc:
            return self._refusal_body(exc, write=False)
        events_dump = self._events_dump()
        hearings = [
            _hearing_public(self.config.hearings[key].model_dump(), events_dump)
            for key in HEARING_KEYS
            if key in self.config.hearings
        ]
        return {**self._envelope(), "hearings": hearings}

    # -- tool: open_hearing -------------------------------------------
    @tool
    def open_hearing(self, case_key: str, hearing_key: str) -> dict:
        """Open one hearing of record together with its linked docket entries.

        Args:
            case_key: Case identifier; this docket serves only 'ARB-2026-014'.
            hearing_key: 'H-1' (preliminary, held 2026-07-08) or 'H-2' (evidentiary,
                calendared for 2026-07-22 09:30 EDT).

        Returns:
            case_key, as_of, event_count, stream_head_filing_reference, the full hearing record
            and docket_events[] ordered by event_date, recorded_at, filing_reference; each event
            carries its filing_reference, status, ruling_text and continued_to_local.
        """
        try:
            self._check_case(case_key)
            hearing = self._check_hearing(hearing_key)
        except _Refusal as exc:
            return self._refusal_body(exc, write=False)
        linked = [
            _hearing_event(event)
            for event in self._events_sorted()
            if any(
                subject["ref_type"] == "HEARING" and subject["key"] == hearing_key
                for subject in event["subject_refs"]
            )
        ]
        return {
            **self._envelope(),
            "hearing": _hearing_public(hearing.model_dump(), self._events_dump()),
            "docket_events": linked,
        }

    # -- tool: read_docket_window -------------------------------------
    @tool
    def read_docket_window(
        self,
        case_key: str,
        from_date: str,
        to_date: str,
        page_size: int = 50,
        cursor: Optional[str] = None,
    ) -> dict:
        """Read the dated docket stream for an inclusive America/New_York civil-date window.

        Active and superseded entries are both returned, ordered by event_date, recorded_at and
        filing_reference, so history stays visible beside the active head. A cursor is bound to
        the stream head captured on page 1.

        Args:
            case_key: Case identifier; this docket serves only 'ARB-2026-014'.
            from_date: Inclusive start date YYYY-MM-DD in America/New_York; 2026-07-13 begins
                the case filing window.
            to_date: Inclusive end date YYYY-MM-DD in America/New_York; 2026-07-20 closes the
                filing window. Windows wider than 366 days are refused.
            page_size: Maximum events per page, 1 to 100; default 50.
            cursor: next_cursor from the previous page of this same window; omit for page 1.

        Returns:
            case_key, from_date, to_date, as_of, returned, next_cursor, snapshot_id, event_count,
            stream_head_filing_reference, events[] (reference, type, date, party, filers, title,
            subject keys, record_status, superseded_by) and coverage including stream_changed;
            stream_changed true means restart the window instead of stitching pages.
        """
        try:
            self._check_case(case_key)
            try:
                start = _parse_civil_date(from_date) if isinstance(from_date, str) else None
            except ValueError as exc:
                raise _Refusal("invalid_value", f"from_date: {exc}", "from_date") from None
            if start is None:
                raise _Refusal(
                    "invalid_value", "from_date must be a YYYY-MM-DD string.", "from_date"
                )
            try:
                end = _parse_civil_date(to_date) if isinstance(to_date, str) else None
            except ValueError as exc:
                raise _Refusal("invalid_value", f"to_date: {exc}", "to_date") from None
            if end is None:
                raise _Refusal("invalid_value", "to_date must be a YYYY-MM-DD string.", "to_date")
            if from_date > to_date:
                raise _Refusal(
                    "invalid_window",
                    "from_date must not be later than to_date.",
                    "from_date",
                )
            if (end - start).days > MAX_WINDOW_DAYS:
                raise _Refusal(
                    "window_too_wide",
                    f"The window may span at most {MAX_WINDOW_DAYS} days; "
                    f"{from_date} to {to_date} spans {(end - start).days}.",
                    "to_date",
                )
            if not isinstance(page_size, int) or isinstance(page_size, bool):
                raise _Refusal(
                    "invalid_value", "page_size must be an integer from 1 to 100.", "page_size"
                )
            if page_size < 1 or page_size > 100:
                raise _Refusal(
                    "invalid_value", "page_size must be an integer from 1 to 100.", "page_size"
                )
            if cursor is not None and not isinstance(cursor, str):
                raise _Refusal("invalid_cursor", "cursor must be a string.", "cursor")
        except _Refusal as exc:
            return self._refusal_body(exc, write=False)

        stream = self._events_sorted()
        count, head = self._head_fields()["event_count"], self._head_fields()[
            "stream_head_filing_reference"
        ]
        in_window = [event for event in stream if from_date <= event["event_date"] <= to_date]

        stream_changed = False
        if cursor is None:
            snapshot_head = head
            selected = in_window
        else:
            parts = cursor.split("|")
            if (
                len(parts) != 8
                or parts[0] != "v1"
                or parts[1] != self._case_key()
                or parts[2] != from_date
                or parts[3] != to_date
            ):
                return self._refuse(
                    "invalid_cursor",
                    "That cursor does not belong to this case and window; re-read page 1 of the "
                    "window without a cursor.",
                    "cursor",
                )
            snapshot_head = parts[4]
            try:
                last_key = (parts[5], _parse_instant(parts[6]), parts[7])
            except ValueError:
                return self._refuse(
                    "invalid_cursor",
                    "That cursor is malformed; re-read page 1 of the window without a cursor.",
                    "cursor",
                )
            if snapshot_head != head:
                stream_changed = True
                selected = in_window
            else:
                selected = [event for event in in_window if _sort_key(event) > last_key]

        page = selected[:page_size]
        more = len(selected) > len(page)
        next_cursor = None
        if more and not stream_changed:
            last = _sort_key(page[-1])
            next_cursor = "|".join(
                [
                    "v1",
                    self._case_key(),
                    from_date,
                    to_date,
                    snapshot_head,
                    last[0],
                    _fmt_utc(last[1]),
                    last[2],
                ]
            )

        late_lodged = [
            event["filing_reference"]
            for event in stream
            if event["late_lodged"] and event["record_status"] == "ACTIVE"
        ]
        coverage = {
            "earliest_event_date": stream[0]["event_date"] if stream else None,
            "latest_event_date": max((event["event_date"] for event in stream), default=None),
            "latest_recorded_at": (
                _fmt_utc(max(_parse_instant(event["recorded_at"]) for event in stream))
                if stream
                else None
            ),
            "late_lodged_filing_references": late_lodged,
            "stream_changed": stream_changed,
        }
        return {
            "case_key": self._case_key(),
            "from_date": from_date,
            "to_date": to_date,
            "as_of": self._now_str(),
            "returned": len(page),
            "next_cursor": next_cursor,
            "snapshot_id": (
                f"SNP-{self._case_key()}-{snapshot_head or 'EMPTY'}-"
                f"{from_date.replace('-', '')}-{to_date.replace('-', '')}"
            ),
            "event_count": count,
            "stream_head_filing_reference": head,
            "events": [_compact_event(event) for event in page],
            "coverage": coverage,
        }

    # -- tool: open_docket_event --------------------------------------
    @tool
    def open_docket_event(self, case_key: str, filing_reference: str) -> dict:
        """Open one docket entry by its stable filing reference, with its correction chain.

        Args:
            case_key: Case identifier; this docket serves only 'ARB-2026-014'.
            filing_reference: DKT-nnnn value as returned by read_docket_window, open_hearing or
                a filing receipt.

        Returns:
            case_key, as_of, event (all public entry fields including late_lodged, filers,
            subject_refs, record_status, superseded_by, correction_reason, ruling_text and
            continued_to_local), correction_chain[] from the original through the active head and
            active_head_filing_reference, which is the reference downstream may cite.
        """
        try:
            self._check_case(case_key)
            if not isinstance(filing_reference, str) or filing_reference not in self._events():
                raise _Refusal(
                    "unknown_filing_reference",
                    "No docket entry with that reference exists for this case; use a "
                    "filing_reference returned by read_docket_window or a filing receipt.",
                    "filing_reference",
                )
        except _Refusal as exc:
            return self._refusal_body(exc, write=False)

        events = self._events()
        anchor = events[filing_reference]
        seen = 0
        while anchor.supersedes_filing_reference and seen < 50:
            previous = events.get(anchor.supersedes_filing_reference)
            if previous is None:
                break
            anchor = previous
            seen += 1

        chain: List[dict] = []
        current: Optional[DocketEvent] = anchor
        guard = 0
        while current is not None and guard < 50:
            chain.append(
                {
                    "filing_reference": current.filing_reference,
                    "event_type": current.event_type,
                    "record_status": current.record_status,
                    "recorded_at": current.recorded_at,
                }
            )
            current = events.get(current.superseded_by) if current.superseded_by else None
            guard += 1

        return {
            **self._envelope(),
            "event": _full_event(self._events()[filing_reference].model_dump()),
            "correction_chain": chain,
            "active_head_filing_reference": chain[-1]["filing_reference"] if chain else None,
        }

    # -- tool: lodge_filing -------------------------------------------
    @tool
    def lodge_filing(
        self,
        case_key: str,
        event_type: Literal[
            "CASE_DOCKETED",
            "HEARING_SCHEDULED",
            "WITNESS_AMENDMENT",
            "WITNESS_WITHDRAWAL",
            "WITNESS_REINSTATEMENT",
            "EXHIBIT_FILED",
            "NOTICE",
        ],
        event_date: str,
        filing_party: Literal["LOCAL_218", "AUTHORITY", "JOINT", "TRIBUNAL"],
        filers: List[str],
        document_title: str,
        subject_refs: List[Dict[str, str]],
        summary_note: Optional[str] = None,
    ) -> dict:
        """Append one docket receipt for a lodged paper and mint its filing reference.

        The entry records only that the document was lodged, by whom and when; it does not
        decide whether a witness statement stands and carries no evidence tags.

        Args:
            case_key: Case identifier; this docket serves only 'ARB-2026-014'.
            event_type: CASE_DOCKETED, HEARING_SCHEDULED, WITNESS_AMENDMENT,
                WITNESS_WITHDRAWAL, WITNESS_REINSTATEMENT, EXHIBIT_FILED or NOTICE. Rulings and
                continuances go through record_hearing_disposition; repairs through
                correct_docket_entry.
            event_date: America/New_York civil date YYYY-MM-DD the filing occurred; may be
                back-dated but not later than the current local date (2026-07-20 at opening).
            filing_party: LOCAL_218, AUTHORITY, JOINT or TRIBUNAL.
            filers: Non-empty array of name-and-capacity strings; joint filings list both counsel.
            document_title: Title of the lodged document, 1 to 300 characters.
            subject_refs: Array of {ref_type, key}; ref_type is WITNESS, EXHIBIT or HEARING and key
                is W-01..W-05, E-01..E-12 or H-1/H-2. Required for witness events, exhibit
                filings and hearing scheduling notices.
            summary_note: Optional descriptive clerk note of at most 500 characters.

        Returns:
            case_key, as_of and the appended entry (filing_reference, event_type, event_date,
            recorded_at, late_lodged, filing_party, filers, document_title, subject_refs,
            record_status), then event_count and stream_head_filing_reference. A duplicate
            lodgement appends nothing and reports duplicate_of on the existing reference.
        """
        try:
            self._check_case(case_key)
            if event_type not in LODGE_TYPES:
                raise _Refusal(
                    "invalid_value",
                    f"event_type {event_type!r} cannot be lodged directly; accepted values: "
                    f"{', '.join(LODGE_TYPES)}.",
                    "event_type",
                )
            if filing_party not in FILING_PARTIES:
                raise _Refusal(
                    "invalid_value",
                    f"filing_party must be one of {', '.join(FILING_PARTIES)}; got "
                    f"{filing_party!r}.",
                    "filing_party",
                )
            checked_date = self._event_date(event_date)
            checked_filers = self._filers(filers)
            checked_title = self._text(document_title, "document_title", MAX_TITLE)
            note = None
            if summary_note is not None:
                note = self._text(summary_note, "summary_note", MAX_NOTE, allow_empty=True)
            checked_subjects = self._subjects(subject_refs, event_type)
            for subject in checked_subjects:
                if subject["ref_type"] == "HEARING" and subject["key"] not in self.config.hearings:
                    raise _Refusal(
                        "unknown_subject_key",
                        f"subject_refs names hearing {subject['key']!r}, which the docket does "
                        f"not hold; accepted: "
                        f"{', '.join(k for k in HEARING_KEYS if k in self.config.hearings)}.",
                        "subject_refs",
                    )
            self._future_guard(checked_date)
        except _Refusal as exc:
            return self._refusal_body(exc, write=True)

        wanted = sorted((subject["ref_type"], subject["key"]) for subject in checked_subjects)
        for event in self._events_sorted():
            if (
                event["record_status"] == "ACTIVE"
                and event["event_type"] == event_type
                and event["filing_party"] == filing_party
                and event["event_date"] == checked_date
                and sorted(
                    (subject["ref_type"], subject["key"])
                    for subject in event["subject_refs"]
                )
                == wanted
            ):
                return self._refuse(
                    "duplicate_lodgement",
                    "An identical filing is already docketed for this case, party, date and "
                    f"subject set; cite {event['filing_reference']} instead of lodging it again.",
                    "subject_refs",
                    write=True,
                    duplicate_of=event["filing_reference"],
                    event_count=self._head_fields()["event_count"],
                    stream_head_filing_reference=self._head_fields()["stream_head_filing_reference"],
                )

        dump = self._dump()
        sequence, reference = self._allocate(dump)
        now = self._now_str()
        dump["docket_events"][reference] = {
            "filing_reference": reference,
            "sequence": sequence,
            "event_type": event_type,
            "event_date": checked_date,
            "recorded_at": now,
            "late_lodged": _late_lodged(now, checked_date),
            "filing_party": filing_party,
            "filers": checked_filers,
            "document_title": checked_title,
            "summary_note": note,
            "subject_refs": checked_subjects,
            "record_status": "ACTIVE",
            "supersedes_filing_reference": None,
            "superseded_by": None,
            "correction_reason": None,
            "ruling_text": None,
            "continued_to_utc": None,
            "continued_to_local": None,
        }
        dump["stream"] = {
            "case_key": self._case_key(),
            "event_count": len(dump["docket_events"]),
            "head_filing_reference": reference,
            "next_sequence": sequence,
        }
        try:
            self._install(dump)
        except Exception as exc:  # pragma: no cover - defensive
            return self._refuse(
                "invalid_value",
                f"The docket entry could not be recorded: {exc}",
                "subject_refs",
                write=True,
            )
        event = self._events()[reference].model_dump()
        return {
            "case_key": self._case_key(),
            "as_of": self._now_str(),
            **_full_event(event),
            **self._head_fields(),
        }

    # -- tool: correct_docket_entry -----------------------------------
    @tool
    def correct_docket_entry(
        self,
        case_key: str,
        target_filing_reference: str,
        reason: str,
        corrected_fields: Dict[str, Union[str, List[str], List[Dict[str, str]]]],
    ) -> dict:
        """Append a docket correction that supersedes one active entry, leaving its history.

        The target keeps every original value and becomes SUPERSEDED; the new DOCKET_CORRECTION
        entry carries the corrected values and becomes the head downstream may cite.

        Args:
            case_key: Case identifier; this docket serves only 'ARB-2026-014'.
            target_filing_reference: ACTIVE DKT-nnnn reference being repaired.
            reason: Why the entry is repaired, 10 to 500 characters, stored as
                correction_reason.
            corrected_fields: Non-empty object holding a subset of event_date (YYYY-MM-DD),
                recorded_at (RFC 3339 UTC, not after the current instant), filing_party, filers,
                document_title, summary_note, subject_refs and ruling_text (HEARING_RULING
                targets only). filing_reference, case_key, record_status and continued_to_* are
                immutable.

        Returns:
            case_key, as_of, the appended correction entry (with supersedes_filing_reference and
            correction_reason), superseded {filing_reference, record_status, superseded_by} for
            the target, then event_count and stream_head_filing_reference.
        """
        allowed = {
            "event_date",
            "recorded_at",
            "filing_party",
            "filers",
            "document_title",
            "summary_note",
            "subject_refs",
            "ruling_text",
        }
        immutable = {
            "filing_reference",
            "case_key",
            "record_status",
            "continued_to_local",
            "continued_to_utc",
            "sequence",
            "supersedes_filing_reference",
            "superseded_by",
        }
        try:
            self._check_case(case_key)
            if (
                not isinstance(target_filing_reference, str)
                or target_filing_reference not in self._events()
            ):
                raise _Refusal(
                    "unknown_filing_reference",
                    "No docket entry with that reference exists for this case; open the entry "
                    "through read_docket_window to obtain an ACTIVE reference.",
                    "target_filing_reference",
                )
            target = self._events()[target_filing_reference]
            if target.record_status != "ACTIVE":
                raise _Refusal(
                    "target_superseded",
                    f"{target_filing_reference} is already superseded by "
                    f"{target.superseded_by}; correct the ACTIVE head of its chain instead.",
                    "target_filing_reference",
                )
            checked_reason = self._text(reason, "reason", MAX_NOTE)
            if len(checked_reason) < 10:
                raise _Refusal(
                    "invalid_value",
                    "reason must be 10 to 500 characters explaining the repair.",
                    "reason",
                )
            if not isinstance(corrected_fields, dict) or not corrected_fields:
                raise _Refusal(
                    "empty_correction",
                    "corrected_fields must supply at least one of "
                    f"{', '.join(sorted(allowed))}.",
                    "corrected_fields",
                )
            for key in corrected_fields:
                if key in immutable:
                    raise _Refusal(
                        "immutable_field",
                        f"{key} cannot be corrected; the docket never renumbers, rewrites status "
                        f"or retimes an adjournment. Correctable fields: {', '.join(sorted(allowed))}.",
                        "corrected_fields",
                    )
                if key not in allowed:
                    raise _Refusal(
                        "invalid_value",
                        f"{key} is not a correctable field; correctable fields: "
                        f"{', '.join(sorted(allowed))}.",
                        "corrected_fields",
                    )

            effective = target.model_dump()
            values = dict(effective)
            root_type = self._root_type(self._events(), target_filing_reference)

            if "event_date" in corrected_fields:
                values["event_date"] = self._event_date(
                    corrected_fields["event_date"], "corrected_fields.event_date"
                )
                self._future_guard(values["event_date"])
            stamp = self._now_str()
            if "recorded_at" in corrected_fields:
                stamp = self._recorded_at(
                    corrected_fields["recorded_at"], "corrected_fields.recorded_at"
                )
            values["recorded_at"] = stamp
            if "filing_party" in corrected_fields:
                party = corrected_fields["filing_party"]
                if party not in FILING_PARTIES:
                    raise _Refusal(
                        "invalid_value",
                        f"filing_party must be one of {', '.join(FILING_PARTIES)}; got "
                        f"{party!r}.",
                        "corrected_fields.filing_party",
                    )
                values["filing_party"] = party
            if "filers" in corrected_fields:
                values["filers"] = self._filers(
                    corrected_fields["filers"], "corrected_fields.filers"
                )
            if "document_title" in corrected_fields:
                values["document_title"] = self._text(
                    corrected_fields["document_title"],
                    "corrected_fields.document_title",
                    MAX_TITLE,
                )
            if "summary_note" in corrected_fields:
                note = corrected_fields["summary_note"]
                values["summary_note"] = (
                    None
                    if note is None
                    else self._text(
                        note, "corrected_fields.summary_note", MAX_NOTE, allow_empty=True
                    )
                )
            if "subject_refs" in corrected_fields:
                subjects = self._subjects(
                    corrected_fields["subject_refs"], root_type, "corrected_fields.subject_refs"
                )
                for subject in subjects:
                    if (
                        subject["ref_type"] == "HEARING"
                        and subject["key"] not in self.config.hearings
                    ):
                        raise _Refusal(
                            "unknown_subject_key",
                            f"subject_refs names hearing {subject['key']!r}, which the docket "
                            "does not hold.",
                            "corrected_fields.subject_refs",
                        )
                values["subject_refs"] = subjects
            if "ruling_text" in corrected_fields:
                if root_type != "HEARING_RULING":
                    raise _Refusal(
                        "invalid_value",
                        f"ruling_text can only be corrected on a HEARING_RULING entry; "
                        f"{target_filing_reference} is {root_type}.",
                        "corrected_fields.ruling_text",
                    )
                values["ruling_text"] = self._text(
                    corrected_fields["ruling_text"],
                    "corrected_fields.ruling_text",
                    MAX_RULING,
                )
        except _Refusal as exc:
            return self._refusal_body(exc, write=True)

        dump = self._dump()
        sequence, reference = self._allocate(dump)
        dump["docket_events"][reference] = {
            "filing_reference": reference,
            "sequence": sequence,
            "event_type": "DOCKET_CORRECTION",
            "event_date": values["event_date"],
            "recorded_at": values["recorded_at"],
            "late_lodged": _late_lodged(values["recorded_at"], values["event_date"]),
            "filing_party": values["filing_party"],
            "filers": list(values["filers"]),
            "document_title": values["document_title"],
            "summary_note": values["summary_note"],
            "subject_refs": [dict(item) for item in values["subject_refs"]],
            "record_status": "ACTIVE",
            "supersedes_filing_reference": target_filing_reference,
            "superseded_by": None,
            "correction_reason": checked_reason,
            "ruling_text": values["ruling_text"],
            "continued_to_utc": values["continued_to_utc"],
            "continued_to_local": values["continued_to_local"],
        }
        dump["docket_events"][target_filing_reference]["record_status"] = "SUPERSEDED"
        dump["docket_events"][target_filing_reference]["superseded_by"] = reference
        for record in dump["hearings"].values():
            if record.get("disposition_filing_reference") == target_filing_reference:
                record["disposition_filing_reference"] = reference
        dump["stream"] = {
            "case_key": self._case_key(),
            "event_count": len(dump["docket_events"]),
            "head_filing_reference": reference,
            "next_sequence": sequence,
        }
        try:
            self._install(dump)
        except Exception as exc:  # pragma: no cover - defensive
            return self._refuse(
                "invalid_value",
                f"The correction could not be recorded: {exc}",
                "corrected_fields",
                write=True,
            )
        correction = self._events()[reference].model_dump()
        return {
            "case_key": self._case_key(),
            "as_of": self._now_str(),
            "correction": _full_event(correction),
            "superseded": {
                "filing_reference": target_filing_reference,
                "record_status": self._events()[target_filing_reference].record_status,
                "superseded_by": self._events()[target_filing_reference].superseded_by,
            },
            **self._head_fields(),
        }

    # -- tool: record_hearing_disposition -----------------------------
    @tool
    def record_hearing_disposition(
        self,
        case_key: str,
        hearing_key: str,
        outcome: Literal["HELD", "CONTINUED"],
        ruling_text: Optional[str] = None,
        continued_to_local: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Enter the tribunal's disposition for one hearing and move its status.

        HELD is recorded only at or after the calendared start and is terminal; CONTINUED
        adjourns to a strictly later fixed date and preserves the original date.

        Args:
            case_key: Case identifier; this docket serves only 'ARB-2026-014'.
            hearing_key: 'H-1' (held 2026-07-08) or 'H-2' (calendared 2026-07-22 09:30 EDT).
            outcome: HELD for a completed hearing with a ruling, or CONTINUED to adjourn it.
            ruling_text: Text of the tribunal's ruling, required for HELD and at most 4000
                characters; ignored for CONTINUED.
            continued_to_local: New America/New_York start 'YYYY-MM-DD HH:MM EDT', required for
                CONTINUED and strictly after both the current start and the current instant.
            note: Optional clerk note of at most 500 characters stored as summary_note.

        Returns:
            case_key, as_of, the updated hearing record, the appended HEARING_RULING or
            HEARING_CONTINUED entry (with ruling_text or continued_to_utc/local), then event_count
            and stream_head_filing_reference. A refused disposition appends nothing.
        """
        try:
            self._check_case(case_key)
            hearing = self._check_hearing(hearing_key).model_dump()
            if outcome not in ("HELD", "CONTINUED"):
                raise _Refusal(
                    "invalid_value",
                    f"outcome must be HELD or CONTINUED; got {outcome!r}.",
                    "outcome",
                )
            checked_note = None
            if note is not None:
                checked_note = self._text(note, "note", MAX_NOTE, allow_empty=True)
            now = self._now()
            start = _parse_instant(hearing["scheduled_start_utc"])
            if hearing["status"] == "HELD":
                raise _Refusal(
                    "hearing_terminal",
                    f"{hearing_key} is already recorded as held on {hearing['held_on']}; "
                    "a held hearing takes no further disposition.",
                    "hearing_key",
                )
            payload: Dict[str, Optional[Union[str, List[str]]]] = {}
            if outcome == "HELD":
                if ruling_text is None or not isinstance(ruling_text, str) or not ruling_text.strip():
                    raise _Refusal(
                        "empty_field",
                        "ruling_text is required when outcome is HELD.",
                        "ruling_text",
                    )
                checked_ruling = self._text(ruling_text, "ruling_text", MAX_RULING)
                if now < start:
                    raise _Refusal(
                        "early_disposition",
                        f"A hearing cannot be recorded as held before its scheduled start "
                        f"{hearing['scheduled_start_local']} "
                        f"({hearing['scheduled_start_utc']}); the current instant is "
                        f"{self._now_str()}.",
                        "outcome",
                    )
                payload = {
                    "event_type": "HEARING_RULING",
                    "document_title": f"Ruling, hearing {hearing_key}",
                    "filers": [hearing["presiding_arbitrator"]],
                    "ruling_text": checked_ruling,
                    "continued_to_utc": None,
                    "continued_to_local": None,
                }
            else:
                if continued_to_local is None:
                    raise _Refusal(
                        "empty_field",
                        "continued_to_local is required when outcome is CONTINUED.",
                        "continued_to_local",
                    )
                try:
                    new_start = _parse_local_start(continued_to_local)
                except ValueError as exc:
                    raise _Refusal(
                        "invalid_value", f"continued_to_local: {exc}", "continued_to_local"
                    ) from None
                if new_start <= now or new_start <= start:
                    raise _Refusal(
                        "invalid_continuation",
                        f"continued_to_local must be strictly after the current start "
                        f"{hearing['scheduled_start_local']} and after the current instant "
                        f"{self._now_str()}.",
                        "continued_to_local",
                    )
                payload = {
                    "event_type": "HEARING_CONTINUED",
                    "document_title": f"Continuance, hearing {hearing_key}, to {continued_to_local}",
                    "filers": [CLERK],
                    "ruling_text": None,
                    "continued_to_utc": _fmt_utc(new_start),
                    "continued_to_local": _fmt_local(new_start),
                }
        except _Refusal as exc:
            return self._refusal_body(exc, write=True)

        dump = self._dump()
        sequence, reference = self._allocate(dump)
        stamp = self._now_str()
        today = self._today()
        dump["docket_events"][reference] = {
            "filing_reference": reference,
            "sequence": sequence,
            "event_type": payload["event_type"],
            "event_date": today,
            "recorded_at": stamp,
            "late_lodged": _late_lodged(stamp, today),
            "filing_party": "TRIBUNAL",
            "filers": list(payload["filers"]),
            "document_title": payload["document_title"],
            "summary_note": checked_note,
            "subject_refs": [{"ref_type": "HEARING", "key": hearing_key}],
            "record_status": "ACTIVE",
            "supersedes_filing_reference": None,
            "superseded_by": None,
            "correction_reason": None,
            "ruling_text": payload["ruling_text"],
            "continued_to_utc": payload["continued_to_utc"],
            "continued_to_local": payload["continued_to_local"],
        }
        record = dump["hearings"][hearing_key]
        record["disposition_filing_reference"] = reference
        if outcome == "HELD":
            record["status"] = "HELD"
            record["held_on"] = today
        else:
            record["status"] = "CONTINUED"
            record["scheduled_start_utc"] = payload["continued_to_utc"]
            record["scheduled_start_local"] = payload["continued_to_local"]
        dump["stream"] = {
            "case_key": self._case_key(),
            "event_count": len(dump["docket_events"]),
            "head_filing_reference": reference,
            "next_sequence": sequence,
        }
        try:
            self._install(dump)
        except Exception as exc:  # pragma: no cover - defensive
            return self._refuse(
                "invalid_value",
                f"The disposition could not be recorded: {exc}",
                "outcome",
                write=True,
            )
        return {
            "case_key": self._case_key(),
            "as_of": self._now_str(),
            "hearing": _hearing_public(
                self.config.hearings[hearing_key].model_dump(), self._events_dump()
            ),
            "event": _full_event(self._events()[reference].model_dump()),
            **self._head_fields(),
        }

    # -- tool: reschedule_hearing -------------------------------------
    @tool
    def reschedule_hearing(
        self,
        case_key: str,
        hearing_key: str,
        new_start_local: str,
        note: Optional[str] = None,
    ) -> dict:
        """Re-calendar a scheduled or continued hearing and append its scheduling notice.

        The hearing returns to SCHEDULED at the new America/New_York start while its original
        start stays on the record, so history remains distinct from the current date.

        Args:
            case_key: Case identifier; this docket serves only 'ARB-2026-014'.
            hearing_key: 'H-1' or 'H-2'; a hearing recorded as held is terminal and cannot move.
            new_start_local: New America/New_York start 'YYYY-MM-DD HH:MM EDT', strictly after
                the current instant and different from the current start.
            note: Optional clerk note of at most 500 characters stored as summary_note.

        Returns:
            case_key, as_of, the updated hearing record (status SCHEDULED at the new start with
            original_start_utc preserved), the appended HEARING_SCHEDULED entry, then event_count
            and stream_head_filing_reference. A refused reschedule appends nothing.
        """
        try:
            self._check_case(case_key)
            hearing = self._check_hearing(hearing_key).model_dump()
            if hearing["status"] == "HELD":
                raise _Refusal(
                    "hearing_terminal",
                    f"{hearing_key} was held on {hearing['held_on']} and cannot be rescheduled.",
                    "hearing_key",
                )
            try:
                new_start = _parse_local_start(new_start_local)
            except ValueError as exc:
                raise _Refusal(
                    "invalid_value", f"new_start_local: {exc}", "new_start_local"
                ) from None
            if new_start <= self._now():
                raise _Refusal(
                    "invalid_value",
                    f"new_start_local must be strictly after the current instant "
                    f"{self._now_str()}.",
                    "new_start_local",
                )
            if new_start == _parse_instant(hearing["scheduled_start_utc"]):
                raise _Refusal(
                    "unchanged_start",
                    f"{hearing_key} is already calendared for "
                    f"{hearing['scheduled_start_local']}; supply a different start.",
                    "new_start_local",
                )
            checked_note = None
            if note is not None:
                checked_note = self._text(note, "note", MAX_NOTE, allow_empty=True)
        except _Refusal as exc:
            return self._refusal_body(exc, write=True)

        dump = self._dump()
        sequence, reference = self._allocate(dump)
        stamp = self._now_str()
        today = self._today()
        new_utc = _fmt_utc(new_start)
        new_local = _fmt_local(new_start)
        dump["docket_events"][reference] = {
            "filing_reference": reference,
            "sequence": sequence,
            "event_type": "HEARING_SCHEDULED",
            "event_date": today,
            "recorded_at": stamp,
            "late_lodged": _late_lodged(stamp, today),
            "filing_party": "TRIBUNAL",
            "filers": [CLERK],
            "document_title": f"Notice of rescheduled hearing {hearing_key}, {new_local}",
            "summary_note": checked_note,
            "subject_refs": [{"ref_type": "HEARING", "key": hearing_key}],
            "record_status": "ACTIVE",
            "supersedes_filing_reference": None,
            "superseded_by": None,
            "correction_reason": None,
            "ruling_text": None,
            "continued_to_utc": None,
            "continued_to_local": None,
        }
        record = dump["hearings"][hearing_key]
        record["status"] = "SCHEDULED"
        record["scheduled_start_utc"] = new_utc
        record["scheduled_start_local"] = new_local
        active_head = _active_head(
            dump["docket_events"], record.get("disposition_filing_reference")
        )
        if active_head is not None:
            record["disposition_filing_reference"] = active_head
        dump["stream"] = {
            "case_key": self._case_key(),
            "event_count": len(dump["docket_events"]),
            "head_filing_reference": reference,
            "next_sequence": sequence,
        }
        try:
            self._install(dump)
        except Exception as exc:  # pragma: no cover - defensive
            return self._refuse(
                "invalid_value",
                f"The reschedule could not be recorded: {exc}",
                "new_start_local",
                write=True,
            )
        return {
            "case_key": self._case_key(),
            "as_of": self._now_str(),
            "hearing": _hearing_public(
                self.config.hearings[hearing_key].model_dump(), self._events_dump()
            ),
            "event": _full_event(self._events()[reference].model_dump()),
            **self._head_fields(),
        }


TOOL_CLASS = BriefHearings

