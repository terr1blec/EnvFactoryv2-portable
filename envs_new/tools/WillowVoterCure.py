"""WillowVoterCure — cure outreach desk for the Millbrook County 2026 vote-by-mail election.

Receives challenged-envelope cure notices from RivertonBallotProcessing, records local
outreach attempts and cure affidavits, and exports versioned cure resolutions back to the
processing center.  The desk never verifies signatures, accepts ballots, transfers custody
or touches voter registration.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo/tzdata availability
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


# ---------------------------------------------------------------------------
# shared vocabularies
# ---------------------------------------------------------------------------

REASONS = ("SIGNATURE_MISMATCH", "MISSING_SIGNATURE", "ENVELOPE_DEFECT", "ID_MISMATCH")
NOTICE_STATUSES = ("OPEN", "CLOSED")
ATTEMPT_METHODS = ("PHONE", "EMAIL", "TEXT", "MAIL", "IN_PERSON")
ATTEMPT_RESULTS = ("REACHED", "LEFT_MESSAGE", "NO_ANSWER", "DELIVERED", "BOUNCED", "OTHER")
AFFIDAVIT_CHANNELS = ("MAIL", "EMAIL", "IN_PERSON")
INSTRUMENT_TYPES = (
    "VOTER_STATEMENT",
    "SIGNED_REGISTRATION_CARD",
    "DEFECT_AFFIDAVIT",
    "ID_AFFIDAVIT",
)
SUFFICIENCIES = ("SUFFICIENT", "INSUFFICIENT")
OUTCOMES = ("CURED", "NOT_CURED", "WITHDRAWN")
RESOLUTION_STATUSES = ("FINAL", "WITHDRAWN")
EVIDENCE_STATUSES = ("ACTIVE", "VOID")

# local policy: which instrument closes which notice reason
INSTRUMENT_FOR_REASON = {
    "MISSING_SIGNATURE": "VOTER_STATEMENT",
    "SIGNATURE_MISMATCH": "SIGNED_REGISTRATION_CARD",
    "ENVELOPE_DEFECT": "DEFECT_AFFIDAVIT",
    "ID_MISMATCH": "ID_AFFIDAVIT",
}

DEFAULT_ELECTION_ID = "ELE-2026-11"


# ---------------------------------------------------------------------------
# date / time helpers (all windows are evaluated in America/Los_Angeles)
# ---------------------------------------------------------------------------

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TS_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2}):(\d{2})(?:\.(\d{1,6}))?([Zz]|[+-]\d{2}:\d{2})$"
)

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_LA_ZONE = None


def _parse_date(value) -> date:
    """Parse a strict YYYY-MM-DD calendar date."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ValueError("must be a calendar date in YYYY-MM-DD format")
    try:
        return date(int(value[0:4]), int(value[5:7]), int(value[8:10]))
    except ValueError:
        raise ValueError(f"{value!r} is not a real calendar date")


def _parse_timestamp(value) -> datetime:
    """Parse an ISO 8601 date-time with an explicit offset and return it in UTC."""
    if not isinstance(value, str):
        raise ValueError("must be an ISO 8601 date-time string")
    match = _TS_RE.match(value)
    if not match:
        raise ValueError(
            "must be an ISO 8601 date-time with a UTC offset, e.g. 2026-10-14T19:05:00Z"
        )
    year, month, day, hour, minute, second, frac, offset = match.groups()
    try:
        micro = int(frac.ljust(6, "0")) if frac else 0
        if offset.upper() == "Z":
            tz = timezone.utc
        else:
            sign = 1 if offset[0] == "+" else -1
            tz = timezone(
                sign * timedelta(hours=int(offset[1:3]), minutes=int(offset[4:6]))
            )
        parsed = datetime(
            int(year), int(month), int(day), int(hour), int(minute), int(second), micro, tzinfo=tz
        )
    except ValueError:
        raise ValueError(f"{value!r} is not a real date-time")
    return parsed.astimezone(timezone.utc)


def _format_timestamp(value: datetime) -> str:
    """Render an instant as normalized UTC ISO 8601 with a Z suffix."""
    value = value.astimezone(timezone.utc)
    base = value.strftime("%Y-%m-%dT%H:%M:%S")
    if value.microsecond:
        return base + "." + f"{value.microsecond:06d}".rstrip("0") + "Z"
    return base + "Z"


def _la_zone():
    global _LA_ZONE
    if _LA_ZONE is None:
        try:
            _LA_ZONE = ZoneInfo("America/Los_Angeles") if ZoneInfo is not None else False
        except Exception:  # pragma: no cover
            _LA_ZONE = False
    return _LA_ZONE or None


def _la_offset_hours(day: date) -> int:
    """US Pacific offset fallback: DST from the 2nd Sunday of March to the 1st Sunday of November."""
    march_first = date(day.year, 3, 1)
    dst_start = march_first + timedelta(days=(6 - march_first.weekday()) % 7 + 7)
    november_first = date(day.year, 11, 1)
    dst_end = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    return -7 if dst_start <= day < dst_end else -8


def _la_datetime(day: date, hour: int, minute: int = 0) -> datetime:
    """Convert a Pacific wall-clock time on a calendar date into an aware UTC instant."""
    zone = _la_zone()
    if zone is not None:
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=zone).astimezone(
            timezone.utc
        )
    offset = timezone(timedelta(hours=_la_offset_hours(day)))
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=offset).astimezone(
        timezone.utc
    )


def _notice_start(notice: dict) -> datetime:
    return _la_datetime(_parse_date(notice["notice_date"]), 0)


def _cure_cutoff(notice: dict) -> datetime:
    """17:00:00 America/Los_Angeles on cure_deadline, the inclusive evidence cutoff."""
    return _la_datetime(_parse_date(notice["cure_deadline"]), 17)


def _ts_sort_key(value) -> datetime:
    try:
        return _parse_timestamp(value)
    except ValueError:
        return _EPOCH


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class ElectionReference(BaseModel):
    election_id: str = Field(
        default=DEFAULT_ELECTION_ID,
        description="Shared election identifier, e.g. ELE-2026-11.",
    )
    name: str = Field(
        default="2026 Millbrook Municipal General Election",
        description="Human-readable election name.",
    )
    election_day: str = Field(
        default="2026-11-03",
        description="Election day as a Pacific calendar date in YYYY-MM-DD.",
    )
    time_zone: str = Field(
        default="America/Los_Angeles",
        description="IANA time zone in which every date window of this election is evaluated.",
    )


class CureNotice(BaseModel):
    cure_id: str = Field(
        default="", description="Opaque cure-case identifier; all versions of one case share it."
    )
    cure_version: int = Field(
        default=1, ge=1, description="Version at least 1; the highest version per cure_id is current."
    )
    election_id: str = Field(
        default=DEFAULT_ELECTION_ID, description="Shared election reference; must be ELE-2026-11."
    )
    voter_id: str = Field(
        default="", description="Opaque voter identifier from the processing center; never resolved here."
    )
    envelope_id: str = Field(
        default="", description="Opaque returned-envelope identifier cited by cure resolutions."
    )
    notice_reason: Literal[
        "SIGNATURE_MISMATCH", "MISSING_SIGNATURE", "ENVELOPE_DEFECT", "ID_MISMATCH"
    ] = Field(
        default="SIGNATURE_MISMATCH",
        description="Closed shared challenge reason: SIGNATURE_MISMATCH, MISSING_SIGNATURE, ENVELOPE_DEFECT or ID_MISMATCH.",
    )
    notice_date: str = Field(
        default="1970-01-01",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Pacific calendar date of the notice; the earliest valid contact or affidavit instant is its 00:00 America/Los_Angeles.",
    )
    cure_deadline: str = Field(
        default="1970-01-01",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Pacific calendar date of the cure deadline; evidence cutoff is 17:00:00 America/Los_Angeles on that date, inclusive.",
    )
    status: Literal["OPEN", "CLOSED"] = Field(
        default="OPEN",
        description="OPEN or CLOSED; CLOSED is peer-owned and terminal for new cure work.",
    )


class ContactAttempt(BaseModel):
    attempt_id: str = Field(default="", description="Local generated contact-attempt identifier.")
    cure_id: str = Field(default="", description="Cure case the attempt concerns.")
    cure_version: int = Field(
        default=1, ge=1, description="Cure-notice version current when the attempt was recorded."
    )
    attempted_at: str = Field(
        default="1970-01-01T00:00:00Z",
        description="Contact instant, ISO 8601 UTC; at or after notice_date start and never after current_time.",
    )
    method: Literal["PHONE", "EMAIL", "TEXT", "MAIL", "IN_PERSON"] = Field(
        default="PHONE", description="Local contact method."
    )
    result: Literal[
        "REACHED", "LEFT_MESSAGE", "NO_ANSWER", "DELIVERED", "BOUNCED", "OTHER"
    ] = Field(default="OTHER", description="Local contact result.")
    status: Literal["ACTIVE", "VOID"] = Field(
        default="ACTIVE", description="ACTIVE, or VOID when the record was mistaken and is retained for audit."
    )


class CureAffidavit(BaseModel):
    affidavit_id: str = Field(default="", description="Local generated affidavit identifier.")
    cure_id: str = Field(default="", description="Cure case the affidavit concerns.")
    cure_version: int = Field(
        default=1, ge=1, description="Cure-notice version current when the affidavit was recorded."
    )
    received_at: str = Field(
        default="1970-01-01T00:00:00Z",
        description="Receipt instant, ISO 8601 UTC; after the 17:00 Pacific cutoff it is late and cannot support CURED.",
    )
    channel: Literal["MAIL", "EMAIL", "IN_PERSON"] = Field(
        default="MAIL", description="Channel through which the cure instrument arrived."
    )
    instrument_type: Literal[
        "VOTER_STATEMENT", "SIGNED_REGISTRATION_CARD", "DEFECT_AFFIDAVIT", "ID_AFFIDAVIT"
    ] = Field(
        default="VOTER_STATEMENT",
        description="Kind of instrument received; must match the notice reason to be SUFFICIENT.",
    )
    sufficiency: Literal["SUFFICIENT", "INSUFFICIENT"] = Field(
        default="INSUFFICIENT",
        description="Completeness determination of the coordinator, not a signature comparison.",
    )
    status: Literal["ACTIVE", "VOID"] = Field(
        default="ACTIVE", description="ACTIVE, or VOID when the record was mistaken and is retained for audit."
    )


class CureResolution(BaseModel):
    resolution_id: str = Field(
        default="", description="Business identifier of a resolution chain; corrections reuse it, withdrawals use a new one."
    )
    resolution_version: int = Field(
        default=1, ge=1, description="Version at least 1; the highest version per resolution_id is current."
    )
    cure_id: str = Field(default="", description="Cure case cited by the resolution.")
    cure_version: int = Field(
        default=1, ge=1, description="Cure-notice version cited; must be the current notice for new or corrected resolutions."
    )
    envelope_id: str = Field(default="", description="Returned-envelope identifier cited by the resolution.")
    outcome: Literal["CURED", "NOT_CURED", "WITHDRAWN"] = Field(
        default="CURED", description="CURED, NOT_CURED or WITHDRAWN."
    )
    affidavit_received_at: Optional[str] = Field(
        default=None,
        description="Wire key always present: the supporting affidavit's ISO 8601 UTC received_at for CURED, null for NOT_CURED and WITHDRAWN.",
    )
    status: Literal["FINAL", "WITHDRAWN"] = Field(
        default="FINAL", description="FINAL for CURED or NOT_CURED, WITHDRAWN for a withdrawal."
    )
    record_seq: int = Field(
        default=0,
        ge=0,
        description="Local monotonic ordering of this resolution event, used to compute currentness and staleness.",
    )


def _default_elections() -> Dict[str, ElectionReference]:
    return {
        DEFAULT_ELECTION_ID: ElectionReference(
            election_id=DEFAULT_ELECTION_ID,
            name="2026 Millbrook Municipal General Election",
            election_day="2026-11-03",
            time_zone="America/Los_Angeles",
        )
    }


# ---------------------------------------------------------------------------
# wire serializers (public response contract only)
# ---------------------------------------------------------------------------


def _notice_wire(notice: dict, is_current: bool) -> dict:
    return {
        "cure_id": notice["cure_id"],
        "cure_version": notice["cure_version"],
        "election_id": notice["election_id"],
        "voter_id": notice["voter_id"],
        "envelope_id": notice["envelope_id"],
        "notice_reason": notice["notice_reason"],
        "notice_date": notice["notice_date"],
        "cure_deadline": notice["cure_deadline"],
        "status": notice["status"],
        "is_current": is_current,
    }


def _attempt_wire(attempt: dict) -> dict:
    return {
        "attempt_id": attempt["attempt_id"],
        "cure_id": attempt["cure_id"],
        "cure_version": attempt["cure_version"],
        "attempted_at": attempt["attempted_at"],
        "method": attempt["method"],
        "result": attempt["result"],
        "status": attempt["status"],
    }


def _affidavit_wire(affidavit: dict) -> dict:
    return {
        "affidavit_id": affidavit["affidavit_id"],
        "cure_id": affidavit["cure_id"],
        "cure_version": affidavit["cure_version"],
        "received_at": affidavit["received_at"],
        "channel": affidavit["channel"],
        "instrument_type": affidavit["instrument_type"],
        "sufficiency": affidavit["sufficiency"],
        "status": affidavit["status"],
    }


def _resolution_wire(resolution: dict) -> dict:
    return {
        "resolution_id": resolution["resolution_id"],
        "resolution_version": resolution["resolution_version"],
        "cure_id": resolution["cure_id"],
        "cure_version": resolution["cure_version"],
        "envelope_id": resolution["envelope_id"],
        "outcome": resolution["outcome"],
        "affidavit_received_at": resolution.get("affidavit_received_at"),
        "status": resolution["status"],
    }


# ---------------------------------------------------------------------------
# main state model
# ---------------------------------------------------------------------------


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T16:00:00+00:00",
        description="Current instant as ISO 8601 UTC; the only clock this desk reads.",
    )
    elections: Dict[str, ElectionReference] = Field(
        default_factory=_default_elections,
        description="Election reference rows known to this desk, keyed by election_id.",
    )
    cure_notices: Dict[str, List[CureNotice]] = Field(
        default_factory=dict,
        description="Imported cure notices keyed by cure_id; each list holds every received cure_version verbatim.",
    )
    contact_attempts: Dict[str, ContactAttempt] = Field(
        default_factory=dict, description="Local outreach audit records keyed by attempt_id."
    )
    cure_affidavits: Dict[str, CureAffidavit] = Field(
        default_factory=dict, description="Local cure-instrument records keyed by affidavit_id."
    )
    cure_resolutions: Dict[str, List[CureResolution]] = Field(
        default_factory=dict,
        description="Exported cure resolutions keyed by resolution_id; each list holds every exported resolution_version.",
    )
    attempt_seq: int = Field(
        default=0, ge=0, description="Last sequence number issued for local contact attempt IDs."
    )
    affidavit_seq: int = Field(
        default=0, ge=0, description="Last sequence number issued for local affidavit IDs."
    )
    resolution_seq: int = Field(
        default=0, ge=0, description="Last sequence number issued for cure resolution IDs."
    )


DATABASE_SCHEMA = [
    ElectionReference,
    CureNotice,
    ContactAttempt,
    CureAffidavit,
    CureResolution,
    MainModel,
]


# ---------------------------------------------------------------------------
# authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/elections",
        "/cure_notices",
        "/contact_attempts",
        "/cure_affidavits",
        "/cure_resolutions",
    ],
    "advance": ["/cure_notices"],
    "protected": [
        "/current_time",
        "/attempt_seq",
        "/affidavit_seq",
        "/resolution_seq",
    ],
    "collections": {
        "/contact_attempts": {
            "key": "attempt_id",
            "counter": "/attempt_seq",
            "counter_prefix": "CA-2026-",
        },
        "/cure_affidavits": {
            "key": "affidavit_id",
            "counter": "/affidavit_seq",
            "counter_prefix": "AFF-2026-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants an author-written state must satisfy (never mutates)."""
    notices = after.get("cure_notices") or {}
    elections = after.get("elections") or {}
    known_elections = sorted(elections.keys()) or [DEFAULT_ELECTION_ID]

    notice_versions: Dict[str, List[int]] = {}
    for cure_id, versions in notices.items():
        rows = versions or []
        notice_versions[cure_id] = sorted(
            {n.get("cure_version") for n in rows if isinstance(n.get("cure_version"), int)}
        )
        seen = set()
        for notice in rows:
            if notice.get("cure_id") != cure_id:
                raise ValueError(
                    f"cure_notices[{cure_id}]: cure_id {notice.get('cure_id')!r} must equal its "
                    f"collection key {cure_id!r}."
                )
            version = notice.get("cure_version")
            if isinstance(version, bool) or not isinstance(version, int) or version < 1:
                raise ValueError(
                    f"cure_notices[{cure_id}]: cure_version must be an integer of at least 1, "
                    f"got {version!r}."
                )
            if version in seen:
                raise ValueError(
                    f"cure_notices[{cure_id}]: cure_version {version} appears more than once."
                )
            seen.add(version)
            if notice.get("election_id") not in known_elections:
                raise ValueError(
                    f"cure_notices[{cure_id}] version {version}: election_id "
                    f"{notice.get('election_id')!r} is not a known election; accepted values are "
                    f"{known_elections}."
                )
            try:
                notice_day = _parse_date(notice.get("notice_date"))
                deadline = _parse_date(notice.get("cure_deadline"))
            except ValueError as exc:
                raise ValueError(
                    f"cure_notices[{cure_id}] version {version}: notice_date "
                    f"{notice.get('notice_date')!r} / cure_deadline "
                    f"{notice.get('cure_deadline')!r} invalid ({exc})."
                )
            if deadline < notice_day:
                raise ValueError(
                    f"cure_notices[{cure_id}] version {version}: cure_deadline "
                    f"{notice.get('cure_deadline')!r} must not precede notice_date "
                    f"{notice.get('notice_date')!r}."
                )
            if notice.get("notice_reason") not in REASONS:
                raise ValueError(
                    f"cure_notices[{cure_id}] version {version}: notice_reason "
                    f"{notice.get('notice_reason')!r} must be one of {list(REASONS)}."
                )
            if notice.get("status") not in NOTICE_STATUSES:
                raise ValueError(
                    f"cure_notices[{cure_id}] version {version}: status "
                    f"{notice.get('status')!r} must be one of {list(NOTICE_STATUSES)}."
                )

    for attempt_id, attempt in (after.get("contact_attempts") or {}).items():
        if attempt.get("attempt_id") != attempt_id:
            raise ValueError(
                f"contact_attempts[{attempt_id}]: attempt_id {attempt.get('attempt_id')!r} must "
                f"equal its collection key {attempt_id!r}."
            )
        cure_id = attempt.get("cure_id")
        if attempt.get("cure_version") not in (notice_versions.get(cure_id) or []):
            raise ValueError(
                f"contact_attempts[{attempt_id}]: cure_version {attempt.get('cure_version')!r} "
                f"has no imported cure notice for cure_id {cure_id!r}; imported versions are "
                f"{notice_versions.get(cure_id) or []}."
            )
        if attempt.get("status") not in EVIDENCE_STATUSES:
            raise ValueError(
                f"contact_attempts[{attempt_id}]: status {attempt.get('status')!r} must be one of "
                f"{list(EVIDENCE_STATUSES)}."
            )

    for affidavit_id, affidavit in (after.get("cure_affidavits") or {}).items():
        if affidavit.get("affidavit_id") != affidavit_id:
            raise ValueError(
                f"cure_affidavits[{affidavit_id}]: affidavit_id "
                f"{affidavit.get('affidavit_id')!r} must equal its collection key "
                f"{affidavit_id!r}."
            )
        cure_id = affidavit.get("cure_id")
        if affidavit.get("cure_version") not in (notice_versions.get(cure_id) or []):
            raise ValueError(
                f"cure_affidavits[{affidavit_id}]: cure_version "
                f"{affidavit.get('cure_version')!r} has no imported cure notice for cure_id "
                f"{cure_id!r}; imported versions are {notice_versions.get(cure_id) or []}."
            )
        if affidavit.get("status") not in EVIDENCE_STATUSES:
            raise ValueError(
                f"cure_affidavits[{affidavit_id}]: status {affidavit.get('status')!r} must be one "
                f"of {list(EVIDENCE_STATUSES)}."
            )

    for resolution_id, versions in (after.get("cure_resolutions") or {}).items():
        for resolution in versions or []:
            version = resolution.get("resolution_version")
            if resolution.get("resolution_id") != resolution_id:
                raise ValueError(
                    f"cure_resolutions[{resolution_id}]: resolution_id "
                    f"{resolution.get('resolution_id')!r} must equal its collection key "
                    f"{resolution_id!r}."
                )
            if isinstance(version, bool) or not isinstance(version, int) or version < 1:
                raise ValueError(
                    f"cure_resolutions[{resolution_id}]: resolution_version must be an integer of "
                    f"at least 1, got {version!r}."
                )
            notice = None
            for candidate in notices.get(resolution.get("cure_id")) or []:
                if candidate.get("cure_version") == resolution.get("cure_version"):
                    notice = candidate
            if notice is None:
                raise ValueError(
                    f"cure_resolutions[{resolution_id}] version {version}: cure_version "
                    f"{resolution.get('cure_version')!r} has no imported cure notice for cure_id "
                    f"{resolution.get('cure_id')!r}; imported versions are "
                    f"{notice_versions.get(resolution.get('cure_id')) or []}."
                )
            if notice.get("envelope_id") != resolution.get("envelope_id"):
                raise ValueError(
                    f"cure_resolutions[{resolution_id}] version {version}: envelope_id "
                    f"{resolution.get('envelope_id')!r} must equal the envelope_id "
                    f"{notice.get('envelope_id')!r} of cure notice "
                    f"{resolution.get('cure_id')!r} version {resolution.get('cure_version')}."
                )
            outcome = resolution.get("outcome")
            status = resolution.get("status")
            received = resolution.get("affidavit_received_at")
            if status == "WITHDRAWN":
                if outcome != "WITHDRAWN" or received is not None:
                    raise ValueError(
                        f"cure_resolutions[{resolution_id}] version {version}: a WITHDRAWN record "
                        f"needs outcome WITHDRAWN and affidavit_received_at null, got outcome "
                        f"{outcome!r} and affidavit_received_at {received!r}."
                    )
            elif status == "FINAL":
                if outcome not in ("CURED", "NOT_CURED"):
                    raise ValueError(
                        f"cure_resolutions[{resolution_id}] version {version}: a FINAL record needs "
                        f"outcome CURED or NOT_CURED, got {outcome!r}."
                    )
                if outcome == "CURED" and not received:
                    raise ValueError(
                        f"cure_resolutions[{resolution_id}] version {version}: a CURED resolution "
                        f"needs the supporting affidavit's affidavit_received_at, got {received!r}."
                    )
                if outcome == "NOT_CURED" and received is not None:
                    raise ValueError(
                        f"cure_resolutions[{resolution_id}] version {version}: a NOT_CURED "
                        f"resolution needs affidavit_received_at null, got {received!r}."
                    )
            else:
                raise ValueError(
                    f"cure_resolutions[{resolution_id}] version {version}: status {status!r} must be "
                    f"one of {list(RESOLUTION_STATUSES)}."
                )

    if mode == "advance":
        for key in ("contact_attempts", "cure_affidavits"):
            before_rows = before.get(key) or {}
            after_rows = after.get(key) or {}
            for row_id, row in before_rows.items():
                if after_rows.get(row_id) != row:
                    raise ValueError(
                        f"{key}[{row_id}]: a committed local record must not change during advance."
                    )
        for key, version_field in (("cure_notices", "cure_version"), ("cure_resolutions", "resolution_version")):
            before_rows = before.get(key) or {}
            after_rows = after.get(key) or {}
            for row_id, versions in before_rows.items():
                current = {
                    row.get(version_field): row for row in (after_rows.get(row_id) or [])
                }
                for row in versions or []:
                    if current.get(row.get(version_field)) != row:
                        raise ValueError(
                            f"{key}[{row_id}] version {row.get(version_field)}: an already received "
                            f"or exported version must not change during advance."
                        )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class WillowVoterCure:
    """Cure outreach coordinator's desk for the Millbrook County 2026 mail-ballot election."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers ---------------------------------------------------------

    @staticmethod
    def _error(code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    @staticmethod
    def _install(env, state: dict):
        try:
            new_config = MainModel(**state)
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ())) or "state"
            return None, env._error(
                "INVALID_STATE", f"Rejected: {location}: {first.get('msg')}", location
            )
        env.config = new_config
        return new_config, None

    @staticmethod
    def _notice_rows(state: dict, cure_id: str) -> List[dict]:
        return list((state.get("cure_notices") or {}).get(cure_id) or [])

    @classmethod
    def _current_notice(cls, state: dict, cure_id: str) -> Optional[dict]:
        rows = cls._notice_rows(state, cure_id)
        if not rows:
            return None
        return max(rows, key=lambda notice: notice["cure_version"])

    @classmethod
    def _notice_version(cls, state: dict, cure_id: str, version: int) -> Optional[dict]:
        for notice in cls._notice_rows(state, cure_id):
            if notice["cure_version"] == version:
                return notice
        return None

    @staticmethod
    def _all_resolutions(state: dict) -> List[dict]:
        rows: List[dict] = []
        for resolution_id in sorted((state.get("cure_resolutions") or {})):
            for resolution in state["cure_resolutions"][resolution_id]:
                record = dict(resolution)
                record["resolution_id"] = resolution_id
                record["resolution_version"] = record.get("resolution_version") or 1
                rows.append(record)
        return rows

    @staticmethod
    def _event_key(resolution: dict):
        return (
            resolution.get("record_seq") or 0,
            resolution.get("resolution_id") or "",
            resolution.get("resolution_version") or 0,
        )

    @classmethod
    def _latest_event(cls, records: List[dict], cure_id: str, cure_version: int, envelope_id: str):
        matching = [
            record
            for record in records
            if record["cure_id"] == cure_id
            and record["cure_version"] == cure_version
            and record["envelope_id"] == envelope_id
        ]
        if not matching:
            return None
        return max(matching, key=cls._event_key)

    @staticmethod
    def _affidavit_supports_cure(affidavit: dict, notice: dict, now: datetime) -> bool:
        if affidavit.get("status") != "ACTIVE":
            return False
        if affidavit.get("sufficiency") != "SUFFICIENT":
            return False
        if affidavit.get("cure_id") != notice.get("cure_id"):
            return False
        if affidavit.get("cure_version") != notice.get("cure_version"):
            return False
        if affidavit.get("instrument_type") != INSTRUMENT_FOR_REASON.get(notice.get("notice_reason")):
            return False
        try:
            received = _parse_timestamp(affidavit.get("received_at"))
            start = _notice_start(notice)
            cutoff = _cure_cutoff(notice)
        except ValueError:
            return False
        return start <= received <= cutoff and received <= now

    @staticmethod
    def _alloc_id(state: dict, seq_field: str, prefix: str, taken) -> str:
        try:
            year = _parse_timestamp(state.get("current_time")).year
        except ValueError:
            year = 2026
        seq = state.get(seq_field) or 0
        if isinstance(seq, bool) or not isinstance(seq, int) or seq < 0:
            seq = 0
        while True:
            seq += 1
            candidate = f"{prefix}-{year}-{seq:04d}"
            if candidate not in taken:
                break
        state[seq_field] = seq
        return candidate

    def _now(self, state: dict) -> datetime:
        return _parse_timestamp(state["current_time"])

    # -- inbound cure notices -------------------------------------------

    @tool
    def import_cure_notice(
        self,
        cure_id: str,
        cure_version: int,
        election_id: str,
        voter_id: str,
        envelope_id: str,
        notice_reason: Literal[
            "SIGNATURE_MISMATCH", "MISSING_SIGNATURE", "ENVELOPE_DEFECT", "ID_MISMATCH"
        ],
        notice_date: str,
        cure_deadline: str,
        status: Literal["OPEN", "CLOSED"],
    ) -> dict:
        """Receive one challenged-envelope cure notice from RivertonBallotProcessing and store it verbatim.

        Args:
            cure_id: Exact wire cure_id; the case identifier shared by all its versions.
            cure_version: Exact wire version, an integer of at least 1; the highest version per cure_id is current.
            election_id: Exact wire election_id; must be a known election reference (ELE-2026-11 here).
            voter_id: Exact opaque wire voter_id; this desk never resolves voter registration from it.
            envelope_id: Exact opaque wire envelope_id cited by resolutions.
            notice_reason: Exact wire reason: SIGNATURE_MISMATCH, MISSING_SIGNATURE, ENVELOPE_DEFECT or ID_MISMATCH.
            notice_date: Pacific calendar date YYYY-MM-DD; its 00:00 America/Los_Angeles is the earliest valid contact or affidavit instant.
            cure_deadline: Pacific calendar date YYYY-MM-DD, not before notice_date; the evidence cutoff is 17:00:00 America/Los_Angeles on it.
            status: Exact wire status, OPEN or CLOSED; CLOSED is peer-owned and blocks new cure work.

        Returns:
            The stored notice: the nine wire keys plus is_current, true only when this version is highest for its cure_id. Duplicate or conflicting versions, an unknown election, an unknown enum value or a deadline before the notice date return {"error": {"code", "message", "field"}} with no write.
        """
        for field_name, value in (
            ("cure_id", cure_id),
            ("election_id", election_id),
            ("voter_id", voter_id),
            ("envelope_id", envelope_id),
        ):
            if not isinstance(value, str) or not value.strip():
                return self._error(
                    "INVALID_ARGUMENT", f"{field_name} must be a non-empty string.", field_name
                )
        if isinstance(cure_version, bool) or not isinstance(cure_version, int) or cure_version < 1:
            return self._error(
                "INVALID_ARGUMENT", "cure_version must be an integer of at least 1.", "cure_version"
            )
        if notice_reason not in REASONS:
            return self._error(
                "INVALID_ARGUMENT",
                f"notice_reason must be one of {list(REASONS)}.",
                "notice_reason",
            )
        if status not in NOTICE_STATUSES:
            return self._error(
                "INVALID_ARGUMENT", f"status must be one of {list(NOTICE_STATUSES)}.", "status"
            )
        if election_id not in self.config.elections:
            known = sorted(self.config.elections.keys()) or [DEFAULT_ELECTION_ID]
            return self._error(
                "ELECTION_OUT_OF_SCOPE",
                f"election_id {election_id!r} is not a known election; accepted values are {known}.",
                "election_id",
            )
        try:
            notice_day = _parse_date(notice_date)
        except ValueError as exc:
            return self._error(
                "INVALID_DATE", f"notice_date {notice_date!r} {exc}.", "notice_date"
            )
        try:
            deadline_day = _parse_date(cure_deadline)
        except ValueError as exc:
            return self._error(
                "INVALID_DATE", f"cure_deadline {cure_deadline!r} {exc}.", "cure_deadline"
            )
        if deadline_day < notice_day:
            return self._error(
                "INVALID_DATE",
                f"cure_deadline {cure_deadline!r} must not precede notice_date {notice_date!r}.",
                "cure_deadline",
            )

        state = self.config.model_dump()
        existing = None
        for notice in self._notice_rows(state, cure_id):
            if notice["cure_version"] == cure_version:
                existing = notice
                break
        if existing is not None:
            candidate = {
                "cure_id": cure_id,
                "cure_version": cure_version,
                "election_id": election_id,
                "voter_id": voter_id,
                "envelope_id": envelope_id,
                "notice_reason": notice_reason,
                "notice_date": notice_date,
                "cure_deadline": cure_deadline,
                "status": status,
            }
            same = all(existing.get(key) == value for key, value in candidate.items())
            if same:
                return self._error(
                    "DUPLICATE_IMPORT",
                    f"Cure notice {cure_id} version {cure_version} already exists with identical content.",
                    "cure_version",
                )
            return self._error(
                "VERSION_CONFLICT",
                f"Cure notice {cure_id} version {cure_version} already exists with different "
                f"content; import a higher cure_version for a correction instead.",
                "cure_version",
            )

        record = {
            "cure_id": cure_id,
            "cure_version": cure_version,
            "election_id": election_id,
            "voter_id": voter_id,
            "envelope_id": envelope_id,
            "notice_reason": notice_reason,
            "notice_date": notice_date,
            "cure_deadline": cure_deadline,
            "status": status,
        }
        state["cure_notices"].setdefault(cure_id, []).append(record)
        new_config, error = self._install(self, state)
        if error:
            return error
        stored_rows = new_config.cure_notices[cure_id]
        is_current = cure_version == max(notice.cure_version for notice in stored_rows)
        stored = next(notice for notice in stored_rows if notice.cure_version == cure_version)
        return _notice_wire(stored.model_dump(), is_current)

    @tool
    def list_cure_notices(
        self,
        cure_id: Optional[str] = None,
        cure_version: Optional[int] = None,
        voter_id: Optional[str] = None,
        envelope_id: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List every imported cure-notice version with its currentness.

        Args:
            cure_id: Optional exact cure_id filter.
            cure_version: Optional exact cure_version filter, an integer of at least 1.
            voter_id: Optional exact voter_id filter.
            envelope_id: Optional exact envelope_id filter.
            status: Optional status filter, OPEN or CLOSED.
            current_only: When true, return only the highest cure_version for each cure_id. Defaults to false.

        Returns:
            {"notices": [...], "count": n} where each notice carries all nine wire keys plus is_current, ordered by cure_id ascending and cure_version descending. Unknown filter values return {"error": {"code", "message", "field"}}.
        """
        for field_name, value in (
            ("cure_id", cure_id),
            ("voter_id", voter_id),
            ("envelope_id", envelope_id),
            ("status", status),
        ):
            if value is not None and not isinstance(value, str):
                return self._error(
                    "INVALID_ARGUMENT", f"{field_name} must be a string.", field_name
                )
        if cure_version is not None and (
            isinstance(cure_version, bool) or not isinstance(cure_version, int) or cure_version < 1
        ):
            return self._error(
                "INVALID_ARGUMENT", "cure_version must be an integer of at least 1.", "cure_version"
            )
        if status is not None and status not in NOTICE_STATUSES:
            return self._error(
                "INVALID_ARGUMENT", f"status must be one of {list(NOTICE_STATUSES)}.", "status"
            )
        if not isinstance(current_only, bool):
            return self._error(
                "INVALID_ARGUMENT", "current_only must be a boolean.", "current_only"
            )

        state = self.config.model_dump()
        rows: List[dict] = []
        for existing_id in sorted(state["cure_notices"] or {}):
            versions = sorted(
                state["cure_notices"][existing_id],
                key=lambda notice: notice["cure_version"],
                reverse=True,
            )
            if not versions:
                continue
            current_version = versions[0]["cure_version"]
            for notice in versions:
                is_current = notice["cure_version"] == current_version
                if current_only and not is_current:
                    continue
                if cure_id is not None and notice["cure_id"] != cure_id:
                    continue
                if cure_version is not None and notice["cure_version"] != cure_version:
                    continue
                if voter_id is not None and notice["voter_id"] != voter_id:
                    continue
                if envelope_id is not None and notice["envelope_id"] != envelope_id:
                    continue
                if status is not None and notice["status"] != status:
                    continue
                rows.append(_notice_wire(notice, is_current))
        return {"notices": rows, "count": len(rows)}

    # -- local contact attempts -----------------------------------------

    @tool
    def record_contact_attempt(
        self,
        cure_id: str,
        attempted_at: str,
        method: Literal["PHONE", "EMAIL", "TEXT", "MAIL", "IN_PERSON"],
        result: Literal["REACHED", "LEFT_MESSAGE", "NO_ANSWER", "DELIVERED", "BOUNCED", "OTHER"],
    ) -> dict:
        """Append an outreach attempt to the current OPEN cure notice; it never authorizes a cure.

        Args:
            cure_id: Cure case from list_cure_notices; the highest cure_version is used.
            attempted_at: Contact instant, ISO 8601 UTC (e.g. 2026-10-11T18:15:00Z); at or after 00:00 America/Los_Angeles on notice_date and not after current_time.
            method: Contact method: PHONE, EMAIL, TEXT, MAIL or IN_PERSON.
            result: Contact result: REACHED, LEFT_MESSAGE, NO_ANSWER, DELIVERED, BOUNCED or OTHER.

        Returns:
            The stored attempt: attempt_id, cure_id, cure_version, attempted_at, method, result and status ACTIVE. A missing notice, a CLOSED notice, an out-of-window or future timestamp returns {"error": {"code", "message", "field"}} with no write.
        """
        if not isinstance(cure_id, str) or not cure_id.strip():
            return self._error("INVALID_ARGUMENT", "cure_id must be a non-empty string.", "cure_id")
        if method not in ATTEMPT_METHODS:
            return self._error(
                "INVALID_ARGUMENT", f"method must be one of {list(ATTEMPT_METHODS)}.", "method"
            )
        if result not in ATTEMPT_RESULTS:
            return self._error(
                "INVALID_ARGUMENT", f"result must be one of {list(ATTEMPT_RESULTS)}.", "result"
            )
        try:
            attempted = _parse_timestamp(attempted_at)
        except ValueError as exc:
            return self._error(
                "INVALID_TIMESTAMP",
                f"attempted_at {attempted_at!r} {exc}.",
                "attempted_at",
            )

        state = self.config.model_dump()
        try:
            now = self._now(state)
        except ValueError as exc:
            return self._error(
                "INVALID_STATE",
                f"current_time is not a valid ISO 8601 UTC instant: {exc}",
                "current_time",
            )
        notice = self._current_notice(state, cure_id)
        if notice is None:
            return self._error(
                "CURE_NOTICE_NOT_FOUND",
                f"No cure notice has been imported for cure_id {cure_id!r}.",
                "cure_id",
            )
        if notice["status"] != "OPEN":
            return self._error(
                "NOTICE_CLOSED",
                f"Cure notice {cure_id} version {notice['cure_version']} is CLOSED; no new contact "
                f"attempt may be recorded.",
                "cure_id",
            )
        start = _notice_start(notice)
        if attempted < start:
            return self._error(
                "TIMESTAMP_BEFORE_NOTICE",
                f"attempted_at must be at or after {_format_timestamp(start)} (00:00 "
                f"America/Los_Angeles on notice_date {notice['notice_date']}).",
                "attempted_at",
            )
        if attempted > now:
            return self._error(
                "TIMESTAMP_IN_FUTURE",
                f"attempted_at must not be after current_time {_format_timestamp(now)}.",
                "attempted_at",
            )

        attempt_id = self._alloc_id(
            state, "attempt_seq", "CA", set((state.get("contact_attempts") or {}).keys())
        )
        record = {
            "attempt_id": attempt_id,
            "cure_id": cure_id,
            "cure_version": notice["cure_version"],
            "attempted_at": _format_timestamp(attempted),
            "method": method,
            "result": result,
            "status": "ACTIVE",
        }
        state["contact_attempts"][attempt_id] = record
        _, error = self._install(self, state)
        if error:
            return error
        return _attempt_wire(record)

    @tool
    def void_contact_attempt(self, attempt_id: str) -> dict:
        """Void a mistaken contact attempt while preserving the audit record.

        Args:
            attempt_id: Local attempt_id from record_contact_attempt or list_contact_attempts.

        Returns:
            The retained attempt with status VOID and every other field unchanged. A missing or already voided attempt returns {"error": {"code", "message", "field"}} with no write; notices, affidavits and resolutions are untouched.
        """
        if not isinstance(attempt_id, str) or not attempt_id.strip():
            return self._error(
                "INVALID_ARGUMENT", "attempt_id must be a non-empty string.", "attempt_id"
            )
        state = self.config.model_dump()
        attempt = (state.get("contact_attempts") or {}).get(attempt_id)
        if attempt is None:
            return self._error(
                "ATTEMPT_NOT_FOUND",
                f"No contact attempt {attempt_id!r}; use list_contact_attempts to select one.",
                "attempt_id",
            )
        if attempt["status"] == "VOID":
            return self._error(
                "ALREADY_VOID", f"Contact attempt {attempt_id} is already VOID.", "attempt_id"
            )
        updated = dict(attempt)
        updated["status"] = "VOID"
        state["contact_attempts"][attempt_id] = updated
        _, error = self._install(self, state)
        if error:
            return error
        return _attempt_wire(updated)

    @tool
    def list_contact_attempts(
        self,
        attempt_id: Optional[str] = None,
        cure_id: Optional[str] = None,
        cure_version: Optional[int] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List local contact attempts for audit and to recover attempt_id for voiding.

        Args:
            attempt_id: Optional exact attempt_id filter.
            cure_id: Optional exact cure_id filter.
            cure_version: Optional exact cure_version filter, an integer of at least 1.
            status: Optional status filter, ACTIVE or VOID.

        Returns:
            {"attempts": [...], "count": n} with every stored field of each attempt, ordered by attempted_at ascending then attempt_id. Unknown filter values return {"error": {"code", "message", "field"}}.
        """
        for field_name, value in (
            ("attempt_id", attempt_id),
            ("cure_id", cure_id),
            ("status", status),
        ):
            if value is not None and not isinstance(value, str):
                return self._error(
                    "INVALID_ARGUMENT", f"{field_name} must be a string.", field_name
                )
        if cure_version is not None and (
            isinstance(cure_version, bool) or not isinstance(cure_version, int) or cure_version < 1
        ):
            return self._error(
                "INVALID_ARGUMENT", "cure_version must be an integer of at least 1.", "cure_version"
            )
        if status is not None and status not in EVIDENCE_STATUSES:
            return self._error(
                "INVALID_ARGUMENT", f"status must be one of {list(EVIDENCE_STATUSES)}.", "status"
            )

        state = self.config.model_dump()
        rows: List[dict] = []
        for existing_id, attempt in (state.get("contact_attempts") or {}).items():
            if attempt_id is not None and existing_id != attempt_id:
                continue
            if cure_id is not None and attempt["cure_id"] != cure_id:
                continue
            if cure_version is not None and attempt["cure_version"] != cure_version:
                continue
            if status is not None and attempt["status"] != status:
                continue
            rows.append(_attempt_wire(attempt))
        rows.sort(key=lambda row: (_ts_sort_key(row["attempted_at"]), row["attempt_id"]))
        return {"attempts": rows, "count": len(rows)}

    # -- local cure affidavits ------------------------------------------

    @tool
    def record_cure_affidavit(
        self,
        cure_id: str,
        received_at: str,
        channel: Literal["MAIL", "EMAIL", "IN_PERSON"],
        instrument_type: Literal[
            "VOTER_STATEMENT", "SIGNED_REGISTRATION_CARD", "DEFECT_AFFIDAVIT", "ID_AFFIDAVIT"
        ],
        sufficiency: Literal["SUFFICIENT", "INSUFFICIENT"],
    ) -> dict:
        """Record receipt and completeness of a voter's cure instrument for the current OPEN notice.

        Args:
            cure_id: Cure case from list_cure_notices; the highest cure_version is used.
            received_at: Receipt instant, ISO 8601 UTC; at or after 00:00 America/Los_Angeles on notice_date and not after current_time. After 17:00 America/Los_Angeles on cure_deadline it is stored as late and cannot support CURED.
            channel: Receipt channel: MAIL, EMAIL or IN_PERSON.
            instrument_type: VOTER_STATEMENT, SIGNED_REGISTRATION_CARD, DEFECT_AFFIDAVIT or ID_AFFIDAVIT; MISSING_SIGNATURE is cured by VOTER_STATEMENT, SIGNATURE_MISMATCH by SIGNED_REGISTRATION_CARD, ENVELOPE_DEFECT by DEFECT_AFFIDAVIT and ID_MISMATCH by ID_AFFIDAVIT.
            sufficiency: SUFFICIENT or INSUFFICIENT completeness determination, not a signature comparison.

        Returns:
            The stored affidavit: affidavit_id, cure_id, cure_version, received_at, channel, instrument_type, sufficiency and status ACTIVE. A missing or CLOSED notice, an out-of-window or future timestamp, or a SUFFICIENT instrument that does not match the notice reason returns {"error": {"code", "message", "field"}} with no write.
        """
        if not isinstance(cure_id, str) or not cure_id.strip():
            return self._error("INVALID_ARGUMENT", "cure_id must be a non-empty string.", "cure_id")
        if channel not in AFFIDAVIT_CHANNELS:
            return self._error(
                "INVALID_ARGUMENT", f"channel must be one of {list(AFFIDAVIT_CHANNELS)}.", "channel"
            )
        if instrument_type not in INSTRUMENT_TYPES:
            return self._error(
                "INVALID_ARGUMENT",
                f"instrument_type must be one of {list(INSTRUMENT_TYPES)}.",
                "instrument_type",
            )
        if sufficiency not in SUFFICIENCIES:
            return self._error(
                "INVALID_ARGUMENT",
                f"sufficiency must be one of {list(SUFFICIENCIES)}.",
                "sufficiency",
            )
        try:
            received = _parse_timestamp(received_at)
        except ValueError as exc:
            return self._error(
                "INVALID_TIMESTAMP", f"received_at {received_at!r} {exc}.", "received_at"
            )

        state = self.config.model_dump()
        try:
            now = self._now(state)
        except ValueError as exc:
            return self._error(
                "INVALID_STATE",
                f"current_time is not a valid ISO 8601 UTC instant: {exc}",
                "current_time",
            )
        notice = self._current_notice(state, cure_id)
        if notice is None:
            return self._error(
                "CURE_NOTICE_NOT_FOUND",
                f"No cure notice has been imported for cure_id {cure_id!r}.",
                "cure_id",
            )
        if notice["status"] != "OPEN":
            return self._error(
                "NOTICE_CLOSED",
                f"Cure notice {cure_id} version {notice['cure_version']} is CLOSED; no new affidavit "
                f"may be recorded.",
                "cure_id",
            )
        start = _notice_start(notice)
        if received < start:
            return self._error(
                "TIMESTAMP_BEFORE_NOTICE",
                f"received_at must be at or after {_format_timestamp(start)} (00:00 "
                f"America/Los_Angeles on notice_date {notice['notice_date']}).",
                "received_at",
            )
        if received > now:
            return self._error(
                "TIMESTAMP_IN_FUTURE",
                f"received_at must not be after current_time {_format_timestamp(now)}.",
                "received_at",
            )
        expected = INSTRUMENT_FOR_REASON[notice["notice_reason"]]
        if sufficiency == "SUFFICIENT" and instrument_type != expected:
            return self._error(
                "INSTRUMENT_MISMATCH",
                f"Notice reason {notice['notice_reason']} is cured by instrument_type {expected}; "
                f"{instrument_type} may only be recorded as INSUFFICIENT.",
                "instrument_type",
            )

        affidavit_id = self._alloc_id(
            state, "affidavit_seq", "AFF", set((state.get("cure_affidavits") or {}).keys())
        )
        record = {
            "affidavit_id": affidavit_id,
            "cure_id": cure_id,
            "cure_version": notice["cure_version"],
            "received_at": _format_timestamp(received),
            "channel": channel,
            "instrument_type": instrument_type,
            "sufficiency": sufficiency,
            "status": "ACTIVE",
        }
        state["cure_affidavits"][affidavit_id] = record
        _, error = self._install(self, state)
        if error:
            return error
        return _affidavit_wire(record)

    @tool
    def void_cure_affidavit(self, affidavit_id: str) -> dict:
        """Void a mistaken cure affidavit, preserving it and thereby invalidating any CURED resolution built on it.

        Args:
            affidavit_id: Local affidavit_id from record_cure_affidavit or list_cure_affidavits.

        Returns:
            The retained affidavit with status VOID and every other field unchanged. A missing or already voided affidavit returns {"error": {"code", "message", "field"}} with no write. A CURED resolution matching this affidavit now reports is_stale with stale_reason AFFIDAVIT_NOT_ACTIVE in list_cure_resolutions.
        """
        if not isinstance(affidavit_id, str) or not affidavit_id.strip():
            return self._error(
                "INVALID_ARGUMENT", "affidavit_id must be a non-empty string.", "affidavit_id"
            )
        state = self.config.model_dump()
        affidavit = (state.get("cure_affidavits") or {}).get(affidavit_id)
        if affidavit is None:
            return self._error(
                "AFFIDAVIT_NOT_FOUND",
                f"No affidavit {affidavit_id!r}; use list_cure_affidavits to select one.",
                "affidavit_id",
            )
        if affidavit["status"] == "VOID":
            return self._error(
                "ALREADY_VOID", f"Affidavit {affidavit_id} is already VOID.", "affidavit_id"
            )
        updated = dict(affidavit)
        updated["status"] = "VOID"
        state["cure_affidavits"][affidavit_id] = updated
        _, error = self._install(self, state)
        if error:
            return error
        return _affidavit_wire(updated)

    @tool
    def list_cure_affidavits(
        self,
        affidavit_id: Optional[str] = None,
        cure_id: Optional[str] = None,
        cure_version: Optional[int] = None,
        status: Optional[str] = None,
        sufficiency: Optional[str] = None,
    ) -> dict:
        """List local cure affidavits for audit and to select affidavit_id for a CURED resolution.

        Args:
            affidavit_id: Optional exact affidavit_id filter.
            cure_id: Optional exact cure_id filter.
            cure_version: Optional exact cure_version filter, an integer of at least 1.
            status: Optional status filter, ACTIVE or VOID.
            sufficiency: Optional sufficiency filter, SUFFICIENT or INSUFFICIENT.

        Returns:
            {"affidavits": [...], "count": n} with every stored field of each affidavit, ordered by received_at ascending then affidavit_id. Unknown filter values return {"error": {"code", "message", "field"}}.
        """
        for field_name, value in (
            ("affidavit_id", affidavit_id),
            ("cure_id", cure_id),
            ("status", status),
            ("sufficiency", sufficiency),
        ):
            if value is not None and not isinstance(value, str):
                return self._error(
                    "INVALID_ARGUMENT", f"{field_name} must be a string.", field_name
                )
        if cure_version is not None and (
            isinstance(cure_version, bool) or not isinstance(cure_version, int) or cure_version < 1
        ):
            return self._error(
                "INVALID_ARGUMENT", "cure_version must be an integer of at least 1.", "cure_version"
            )
        if status is not None and status not in EVIDENCE_STATUSES:
            return self._error(
                "INVALID_ARGUMENT", f"status must be one of {list(EVIDENCE_STATUSES)}.", "status"
            )
        if sufficiency is not None and sufficiency not in SUFFICIENCIES:
            return self._error(
                "INVALID_ARGUMENT",
                f"sufficiency must be one of {list(SUFFICIENCIES)}.",
                "sufficiency",
            )

        state = self.config.model_dump()
        rows: List[dict] = []
        for existing_id, affidavit in (state.get("cure_affidavits") or {}).items():
            if affidavit_id is not None and existing_id != affidavit_id:
                continue
            if cure_id is not None and affidavit["cure_id"] != cure_id:
                continue
            if cure_version is not None and affidavit["cure_version"] != cure_version:
                continue
            if status is not None and affidavit["status"] != status:
                continue
            if sufficiency is not None and affidavit["sufficiency"] != sufficiency:
                continue
            rows.append(_affidavit_wire(affidavit))
        rows.sort(key=lambda row: (_ts_sort_key(row["received_at"]), row["affidavit_id"]))
        return {"affidavits": rows, "count": len(rows)}

    # -- outbound cure resolutions --------------------------------------

    @tool
    def export_cure_resolution(
        self,
        cure_id: str,
        cure_version: int,
        envelope_id: str,
        outcome: Literal["CURED", "NOT_CURED", "WITHDRAWN"],
        affidavit_id: Optional[str] = None,
        resolution_id: Optional[str] = None,
    ) -> dict:
        """Produce the eight-key cure-resolution wire for RivertonBallotProcessing, creating, correcting or withdrawing a resolution.

        Args:
            cure_id: Cure case from list_cure_notices.
            cure_version: Cure-notice version cited; must equal the current version for a new or corrected CURED / NOT_CURED, and the prior FINAL version for a WITHDRAWN.
            envelope_id: Envelope cited; must match that cure-notice version.
            outcome: CURED, NOT_CURED or WITHDRAWN.
            affidavit_id: Local evidence ID required for CURED (ACTIVE, SUFFICIENT, correct instrument type, received between 00:00 Pacific on notice_date and 17:00 Pacific on cure_deadline and not after current_time); omit for NOT_CURED and WITHDRAWN.
            resolution_id: Existing resolution_id to correct (same cure, version and envelope, new resolution_version); omit to create a new resolution or a withdrawal, which gets a new resolution_id.

        Returns:
            Exactly the eight wire keys (affidavit_received_at is the CURED affidavit timestamp and null otherwise); status FINAL for CURED / NOT_CURED and WITHDRAWN for a withdrawal. Refusals return {"error": {"code", "message", "field"}} and write nothing.
        """
        if not isinstance(cure_id, str) or not cure_id.strip():
            return self._error("INVALID_ARGUMENT", "cure_id must be a non-empty string.", "cure_id")
        if isinstance(cure_version, bool) or not isinstance(cure_version, int) or cure_version < 1:
            return self._error(
                "INVALID_ARGUMENT", "cure_version must be an integer of at least 1.", "cure_version"
            )
        if not isinstance(envelope_id, str) or not envelope_id.strip():
            return self._error(
                "INVALID_ARGUMENT", "envelope_id must be a non-empty string.", "envelope_id"
            )
        if outcome not in OUTCOMES:
            return self._error(
                "INVALID_ARGUMENT", f"outcome must be one of {list(OUTCOMES)}.", "outcome"
            )
        if affidavit_id is not None and (
            not isinstance(affidavit_id, str) or not affidavit_id.strip()
        ):
            return self._error(
                "INVALID_ARGUMENT", "affidavit_id must be a non-empty string when supplied.", "affidavit_id"
            )
        if resolution_id is not None and (
            not isinstance(resolution_id, str) or not resolution_id.strip()
        ):
            return self._error(
                "INVALID_ARGUMENT", "resolution_id must be a non-empty string when supplied.", "resolution_id"
            )

        state = self.config.model_dump()
        try:
            now = self._now(state)
        except ValueError as exc:
            return self._error(
                "INVALID_STATE", f"current_time is not a valid ISO 8601 UTC instant: {exc}", "current_time"
            )

        if not (state.get("cure_notices") or {}).get(cure_id):
            return self._error(
                "CURE_NOTICE_NOT_FOUND",
                f"No cure notice has been imported for cure_id {cure_id!r}.",
                "cure_id",
            )
        current = self._current_notice(state, cure_id)
        cited = self._notice_version(state, cure_id, cure_version)
        if cited is None:
            available = sorted(notice["cure_version"] for notice in state["cure_notices"][cure_id])
            return self._error(
                "CURE_VERSION_NOT_FOUND",
                f"Cure notice {cure_id} has no version {cure_version}; imported versions are {available}.",
                "cure_version",
            )
        if cited["envelope_id"] != envelope_id:
            return self._error(
                "ENVELOPE_MISMATCH",
                f"Envelope {envelope_id!r} does not match envelope_id {cited['envelope_id']!r} on "
                f"cure notice {cure_id} version {cure_version}.",
                "envelope_id",
            )

        if outcome == "CURED":
            if not affidavit_id:
                return self._error(
                    "AFFIDAVIT_REQUIRED",
                    "A CURED resolution requires affidavit_id naming an ACTIVE, SUFFICIENT affidavit "
                    "recorded for the cited cure version.",
                    "affidavit_id",
                )
            affidavit = (state.get("cure_affidavits") or {}).get(affidavit_id)
            if affidavit is None:
                return self._error(
                    "AFFIDAVIT_NOT_FOUND",
                    f"No affidavit {affidavit_id!r}; use list_cure_affidavits to select an ACTIVE, "
                    f"SUFFICIENT affidavit for {cure_id} version {cure_version}.",
                    "affidavit_id",
                )
            if affidavit["cure_id"] != cure_id or affidavit["cure_version"] != cure_version:
                return self._error(
                    "AFFIDAVIT_MISMATCH",
                    f"Affidavit {affidavit_id} was recorded for cure_id {affidavit['cure_id']!r} "
                    f"version {affidavit['cure_version']}, not {cure_id!r} version {cure_version}.",
                    "affidavit_id",
                )
            if not self._affidavit_supports_cure(affidavit, cited, now):
                return self._error(
                    "AFFIDAVIT_NOT_VALID",
                    f"Affidavit {affidavit_id} cannot support CURED: it must be ACTIVE, SUFFICIENT, "
                    f"of instrument_type {INSTRUMENT_FOR_REASON[cited['notice_reason']]} for notice "
                    f"reason {cited['notice_reason']}, with received_at between "
                    f"{_format_timestamp(_notice_start(cited))} and "
                    f"{_format_timestamp(_cure_cutoff(cited))} inclusive and not after current_time "
                    f"{_format_timestamp(now)}.",
                    "affidavit_id",
                )
            affidavit_received_at = affidavit["received_at"]
        elif outcome == "NOT_CURED":
            if affidavit_id:
                return self._error(
                    "AFFIDAVIT_NOT_ALLOWED",
                    "A NOT_CURED resolution must omit affidavit_id; affidavit_received_at is null on the wire.",
                    "affidavit_id",
                )
            cutoff = _cure_cutoff(cited)
            if now <= cutoff:
                return self._error(
                    "DEADLINE_NOT_PASSED",
                    f"NOT_CURED may only be exported after the cutoff {_format_timestamp(cutoff)} "
                    f"(17:00 America/Los_Angeles on cure_deadline {cited['cure_deadline']}); "
                    f"current_time is {_format_timestamp(now)}.",
                    "outcome",
                )
            for other in (state.get("cure_affidavits") or {}).values():
                if self._affidavit_supports_cure(other, cited, now):
                    return self._error(
                        "TIMELY_AFFIDAVIT_EXISTS",
                        f"Affidavit {other['affidavit_id']} is ACTIVE, SUFFICIENT and timely for "
                        f"{cure_id} version {cure_version}; export CURED with that affidavit_id instead.",
                        "outcome",
                    )
            affidavit_received_at = None
        else:
            if affidavit_id:
                return self._error(
                    "AFFIDAVIT_NOT_ALLOWED",
                    "A WITHDRAWN resolution must omit affidavit_id; affidavit_received_at is null on the wire.",
                    "affidavit_id",
                )
            if resolution_id:
                return self._error(
                    "RESOLUTION_ID_NOT_ALLOWED",
                    "A withdrawal is always a new resolution_id; omit resolution_id.",
                    "resolution_id",
                )
            affidavit_received_at = None

        records = self._all_resolutions(state)
        latest = self._latest_event(records, cure_id, cure_version, envelope_id)

        if outcome == "WITHDRAWN":
            if latest is None:
                return self._error(
                    "NO_PRIOR_RESOLUTION",
                    f"No resolution has been exported for cure {cure_id} version {cure_version} "
                    f"envelope {envelope_id}; there is nothing to withdraw.",
                    "cure_id",
                )
            if latest["status"] != "FINAL":
                return self._error(
                    "ALREADY_WITHDRAWN",
                    f"The latest resolution event for cure {cure_id} version {cure_version} envelope "
                    f"{envelope_id} is already WITHDRAWN ({latest['resolution_id']} version "
                    f"{latest['resolution_version']}).",
                    "cure_id",
                )
            out_id = self._alloc_id(
                state, "resolution_seq", "CR", set((state.get("cure_resolutions") or {}).keys())
            )
            out_version = 1
        elif resolution_id is None:
            if cure_version != current["cure_version"]:
                return self._error(
                    "CURE_VERSION_NOT_CURRENT",
                    f"Cure notice {cure_id} version {current['cure_version']} is current; a new "
                    f"resolution must cite it. Withdraw any resolution against version "
                    f"{cure_version} with a new WITHDRAWN resolution_id first.",
                    "cure_version",
                )
            if current["status"] != "OPEN":
                return self._error(
                    "NOTICE_CLOSED",
                    f"Cure notice {cure_id} version {current['cure_version']} is CLOSED; no new CURED "
                    f"or NOT_CURED resolution may be exported.",
                    "cure_id",
                )
            if latest is not None and latest["status"] == "FINAL":
                return self._error(
                    "ALREADY_RESOLVED",
                    f"Resolution {latest['resolution_id']} version {latest['resolution_version']} is "
                    f"FINAL for cure {cure_id} version {cure_version} envelope {envelope_id}; correct "
                    f"it by supplying resolution_id, or withdraw it with a new WITHDRAWN resolution.",
                    "resolution_id",
                )
            out_id = self._alloc_id(
                state, "resolution_seq", "CR", set((state.get("cure_resolutions") or {}).keys())
            )
            out_version = 1
        else:
            chain = (state.get("cure_resolutions") or {}).get(resolution_id) or []
            if not chain:
                return self._error(
                    "RESOLUTION_NOT_FOUND",
                    f"No resolution {resolution_id!r}; use list_cure_resolutions to select an "
                    f"existing FINAL resolution to correct.",
                    "resolution_id",
                )
            head = max(chain, key=lambda resolution: resolution["resolution_version"])
            if head["status"] != "FINAL":
                return self._error(
                    "RESOLUTION_NOT_FINAL",
                    f"Resolution {resolution_id} version {head['resolution_version']} is "
                    f"{head['status']}; only a FINAL resolution can be corrected.",
                    "resolution_id",
                )
            if (head["cure_id"], head["cure_version"], head["envelope_id"]) != (
                cure_id,
                cure_version,
                envelope_id,
            ):
                return self._error(
                    "RESOLUTION_MISMATCH",
                    f"Resolution {resolution_id} cites cure {head['cure_id']!r} version "
                    f"{head['cure_version']} envelope {head['envelope_id']!r}; a correction cannot "
                    f"change cure_id, cure_version or envelope_id. Withdraw the wrong resolution with "
                    f"a new WITHDRAWN resolution_id instead.",
                    "resolution_id",
                )
            if cure_version != current["cure_version"]:
                return self._error(
                    "CURE_VERSION_NOT_CURRENT",
                    f"Cure notice {cure_id} version {current['cure_version']} is current but "
                    f"resolution {resolution_id} cites version {cure_version}; withdraw it with a new "
                    f"WITHDRAWN resolution_id and export a new resolution against version "
                    f"{current['cure_version']}.",
                    "cure_version",
                )
            finals = [
                record
                for record in records
                if record["status"] == "FINAL"
                and (record["cure_id"], record["cure_version"], record["envelope_id"])
                == (cure_id, cure_version, envelope_id)
            ]
            if finals and max(finals, key=self._event_key)["resolution_id"] != resolution_id:
                latest_final = max(finals, key=self._event_key)
                return self._error(
                    "RESOLUTION_NOT_LATEST",
                    f"Resolution {latest_final['resolution_id']} version "
                    f"{latest_final['resolution_version']} is the later FINAL resolution for cure "
                    f"{cure_id} version {cure_version} envelope {envelope_id}; correct that one.",
                    "resolution_id",
                )
            if head["outcome"] == outcome and head.get("affidavit_received_at") == affidavit_received_at:
                return self._error(
                    "DUPLICATE_RESOLUTION",
                    f"Resolution {resolution_id} version {head['resolution_version']} already has "
                    f"outcome {outcome} with affidavit_received_at "
                    f"{head.get('affidavit_received_at')!r}; a correction must change the resolution.",
                    "resolution_id",
                )
            out_id = resolution_id
            out_version = head["resolution_version"] + 1

        record = {
            "resolution_id": out_id,
            "resolution_version": out_version,
            "cure_id": cure_id,
            "cure_version": cure_version,
            "envelope_id": envelope_id,
            "outcome": outcome,
            "affidavit_received_at": affidavit_received_at,
            "status": "WITHDRAWN" if outcome == "WITHDRAWN" else "FINAL",
            "record_seq": len(records) + 1,
        }
        state["cure_resolutions"].setdefault(out_id, []).append(record)
        _, error = self._install(self, state)
        if error:
            return error
        return _resolution_wire(record)

    @tool
    def list_cure_resolutions(
        self,
        resolution_id: Optional[str] = None,
        cure_id: Optional[str] = None,
        cure_version: Optional[int] = None,
        envelope_id: Optional[str] = None,
        outcome: Optional[str] = None,
        status: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported cure resolutions with currentness and staleness so a prior record can be corrected or withdrawn.

        Args:
            resolution_id: Optional exact resolution_id filter.
            cure_id: Optional exact cure_id filter.
            cure_version: Optional exact cure_version filter, an integer of at least 1.
            envelope_id: Optional exact envelope_id filter.
            outcome: Optional outcome filter, CURED, NOT_CURED or WITHDRAWN.
            status: Optional status filter, FINAL or WITHDRAWN.
            current_only: When true, return only the highest resolution_version for each resolution_id. Defaults to false.

        Returns:
            {"resolutions": [...], "count": n}, each with the eight wire keys plus is_current and is_stale (and stale_reason WITHDRAWN, CURE_NOTICE_SUPERSEDED or AFFIDAVIT_NOT_ACTIVE when stale), ordered by resolution_id ascending and resolution_version descending.
        """
        for field_name, value in (
            ("resolution_id", resolution_id),
            ("cure_id", cure_id),
            ("envelope_id", envelope_id),
            ("outcome", outcome),
            ("status", status),
        ):
            if value is not None and not isinstance(value, str):
                return self._error(
                    "INVALID_ARGUMENT", f"{field_name} must be a string.", field_name
                )
        if cure_version is not None and (
            isinstance(cure_version, bool) or not isinstance(cure_version, int) or cure_version < 1
        ):
            return self._error(
                "INVALID_ARGUMENT", "cure_version must be an integer of at least 1.", "cure_version"
            )
        if outcome is not None and outcome not in OUTCOMES:
            return self._error(
                "INVALID_ARGUMENT", f"outcome must be one of {list(OUTCOMES)}.", "outcome"
            )
        if status is not None and status not in RESOLUTION_STATUSES:
            return self._error(
                "INVALID_ARGUMENT",
                f"status must be one of {list(RESOLUTION_STATUSES)}.",
                "status",
            )
        if not isinstance(current_only, bool):
            return self._error(
                "INVALID_ARGUMENT", "current_only must be a boolean.", "current_only"
            )

        state = self.config.model_dump()
        records = self._all_resolutions(state)
        highest: Dict[str, int] = {}
        for record in records:
            highest[record["resolution_id"]] = max(
                highest.get(record["resolution_id"], 0), record["resolution_version"]
            )
        current_notice_version: Dict[str, int] = {}
        for cure_key, versions in (state.get("cure_notices") or {}).items():
            if versions:
                current_notice_version[cure_key] = max(
                    notice["cure_version"] for notice in versions
                )

        rows: List[dict] = []
        for record in records:
            is_current = record["resolution_version"] == highest.get(record["resolution_id"])
            if current_only and not is_current:
                continue
            if resolution_id is not None and record["resolution_id"] != resolution_id:
                continue
            if cure_id is not None and record["cure_id"] != cure_id:
                continue
            if cure_version is not None and record["cure_version"] != cure_version:
                continue
            if envelope_id is not None and record["envelope_id"] != envelope_id:
                continue
            if outcome is not None and record["outcome"] != outcome:
                continue
            if status is not None and record["status"] != status:
                continue

            is_stale = False
            stale_reason = None
            if record["status"] == "FINAL":
                key = (record["cure_id"], record["cure_version"], record["envelope_id"])
                later_withdrawal = any(
                    other["outcome"] == "WITHDRAWN"
                    and (other["cure_id"], other["cure_version"], other["envelope_id"]) == key
                    and self._event_key(other) > self._event_key(record)
                    for other in records
                )
                if later_withdrawal:
                    is_stale, stale_reason = True, "WITHDRAWN"
                elif current_notice_version.get(record["cure_id"]) != record["cure_version"]:
                    is_stale, stale_reason = True, "CURE_NOTICE_SUPERSEDED"
                elif record["outcome"] == "CURED" and not any(
                    affidavit["cure_id"] == record["cure_id"]
                    and affidavit["cure_version"] == record["cure_version"]
                    and affidavit["status"] == "ACTIVE"
                    and affidavit["sufficiency"] == "SUFFICIENT"
                    and affidavit["received_at"] == record.get("affidavit_received_at")
                    for affidavit in (state.get("cure_affidavits") or {}).values()
                ):
                    is_stale, stale_reason = True, "AFFIDAVIT_NOT_ACTIVE"

            row = _resolution_wire(record)
            row["is_current"] = is_current
            row["is_stale"] = is_stale
            if is_stale:
                row["stale_reason"] = stale_reason
            rows.append(row)

        rows.sort(key=lambda row: (row["resolution_id"], -row["resolution_version"]))
        return {"resolutions": rows, "count": len(rows)}


TOOL_CLASS = WillowVoterCure
