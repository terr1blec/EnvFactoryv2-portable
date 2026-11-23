"""Cardinal Referee Assignors assigning desk environment.

The assignor of record for central Iowa competitions imports Prairie Cup match slot
request wires, keeps the referee master, badge catalog and availability windows,
validates crews and exports versioned CONFIRMED / CANCELLED referee assignments.
"""

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_BUFFER_MINUTES = 30
_ASSIGNMENT_PREFIX = "RAF-2026-"
_PLAY_DATES = ("2026-07-24", "2026-07-25", "2026-07-26")


class _Refusal(Exception):
    """Raised for a refused request; never leaves a partial write behind."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


# ---------------------------------------------------------------------------
# primitive validation helpers
# ---------------------------------------------------------------------------


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_FIELD", f"{field} must be a non-empty string", field)
    return value


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_FIELD", f"{field} must be an integer", field)
    return value


def _require_date_text(value, field: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form", field)
    try:
        date.fromisoformat(value)
    except ValueError:
        raise _Refusal("INVALID_DATE", f"{field} is not a real calendar date", field) from None
    return value


def _require_time_text(value, field: str) -> str:
    if not isinstance(value, str) or not _TIME_RE.match(value):
        raise _Refusal("INVALID_TIME", f"{field} must be a 24-hour local clock time in HH:MM form", field)
    return value


def _instant(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 UTC timestamp", field)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-22T12:05:00Z",
            field,
        ) from None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _to_minutes(value: str) -> int:
    hours, minutes = value.split(":")
    return int(hours) * 60 + int(minutes)


def _fmt_minutes(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


# ---------------------------------------------------------------------------
# schema
# ---------------------------------------------------------------------------


class Referee(BaseModel):
    referee_id: str = Field(
        default="",
        description="Assignor-owned identifier such as CRA-R-1182; never created from a wire and never reissued.",
    )
    name: str = Field(
        default="",
        description="Display name copied into an exported crew entry only when it exactly matches this master.",
    )
    badge_level: Literal["GRADE_7", "GRADE_8", "GRADE_9"] = Field(
        default="GRADE_8",
        description="Closed badge code used with BadgeLevel for role eligibility and copied into the crew wire.",
    )
    active: bool = Field(
        default=True,
        description="Inactive referees cannot be placed on a new or corrected CONFIRMED crew; exported versions are untouched.",
    )


class BadgeLevel(BaseModel):
    badge_level: Literal["GRADE_7", "GRADE_8", "GRADE_9"] = Field(
        default="GRADE_7", description="Closed badge code: GRADE_7, GRADE_8 or GRADE_9."
    )
    label: str = Field(
        default="", description="Human-readable badge name such as Amateur Adult, Competitive Youth or Recreational Youth."
    )
    center_eligible_age_groups: List[
        Literal["U12B", "U12G", "U14B", "U14G", "U16B", "U16G"]
    ] = Field(
        default_factory=list,
        description="Division codes in which this badge may serve as CENTER; GRADE_9 is eligible in none.",
    )
    assistant_eligible: bool = Field(
        default=False, description="True when this badge may serve as ASSISTANT; GRADE_9 is false."
    )


class AvailabilityWindow(BaseModel):
    window_key: str = Field(
        default="", description="Local row key formed as referee_id|date|start_local."
    )
    referee_id: str = Field(
        default="", description="Referee whose availability is recorded; must exist in the referee master."
    )
    date: str = Field(
        default="1970-01-01", description="Local date YYYY-MM-DD in America/Chicago."
    )
    start_local: str = Field(
        default="07:00",
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Local 24-hour HH:MM start of the availability window.",
    )
    end_local: str = Field(
        default="20:00",
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Local 24-hour HH:MM end of the availability window; later than start_local.",
    )


class ReceivedSlotRequest(BaseModel):
    version_key: str = Field(
        default="", description="Local row key formed as slot_request_id:v{slot_request_version}."
    )
    slot_request_id: str = Field(
        default="", description="Producer business ID such as MSR-2026-0207; identity excludes version."
    )
    slot_request_version: int = Field(
        default=1, ge=1, description="Integer starting at 1; with slot_request_id it identifies one received wire version."
    )
    event_id: str = Field(default="", description="Tournament event ID such as PCC-2026, stored verbatim.")
    match_id: str = Field(default="", description="Tournament match ID such as PCC26-U14G-M007, stored verbatim.")
    field_code: str = Field(
        default="", description="Ames field code such as AME-F3; stored and read as an identifier only."
    )
    play_date: str = Field(
        default="1970-01-01",
        pattern=r"^\d{4}-\d{2}-\d{2}$",
        description="Local YYYY-MM-DD play date in America/Chicago.",
    )
    kickoff_local: str = Field(
        default="00:00",
        pattern=r"^([01]\d|2[0-3]):[0-5]\d$",
        description="Local 24-hour HH:MM kickoff in America/Chicago.",
    )
    duration_minutes: int = Field(
        default=1, ge=1, description="Integer match duration in minutes."
    )
    age_group: Literal["U12B", "U12G", "U14B", "U14G", "U16B", "U16G"] = Field(
        default="U12B", description="Closed division code carried on the slot request wire."
    )
    crew_size: int = Field(
        default=1, ge=1, description="Integer number of officials requested; export supports 1 or 3 and never changes it."
    )
    request_status: Literal["SUBMITTED", "WITHDRAWN"] = Field(
        default="SUBMITTED", description="SUBMITTED or WITHDRAWN; WITHDRAWN is terminal when current."
    )
    submitted_at: str = Field(
        default="1970-01-01T00:00:00Z",
        description="ISO 8601 UTC send instant; never later than the assignor's current_time.",
    )


class CrewEntry(BaseModel):
    role: Literal["CENTER", "ASSISTANT"] = Field(
        default="CENTER", description="Referee role on this crew: CENTER or ASSISTANT."
    )
    referee_id: str = Field(default="", description="Assignor-owned referee ID placed in this role.")
    badge_level: Literal["GRADE_7", "GRADE_8", "GRADE_9"] = Field(
        default="GRADE_7", description="Badge code copied from the referee master at export."
    )
    name: str = Field(default="", description="Display name copied from the referee master at export.")


class RefereeAssignmentVersion(BaseModel):
    version_key: str = Field(
        default="", description="Local row key formed as assignment_id:v{assignment_version}."
    )
    assignment_id: str = Field(
        default="", description="Assignor-owned ID such as RAF-2026-0417; generated on export and never reissued."
    )
    assignment_version: int = Field(
        default=1, ge=1, description="Integer starting at 1; the highest version is current."
    )
    slot_request_id: str = Field(
        default="", description="Received slot request business ID this assignment answers."
    )
    slot_request_version: int = Field(
        default=1, ge=1, description="Exact received slot request version this assignment version answers."
    )
    match_id: str = Field(
        default="", description="Derived from the referenced slot request version; never caller-set."
    )
    status: Literal["CONFIRMED", "CANCELLED"] = Field(
        default="CONFIRMED", description="CONFIRMED or CANCELLED; CANCELLED is terminal."
    )
    crew: List[CrewEntry] = Field(
        default_factory=list,
        description="Crew entries; for a CANCELLED version this is the last CONFIRMED crew, carried unvalidated.",
    )
    confirmed_at: str = Field(
        default="1970-01-01T00:00:00Z",
        description="ISO 8601 UTC export instant taken from current_time at the version's creation.",
    )


def _seed_referees() -> Dict[str, Referee]:
    rows = [
        ("CRA-R-1182", "Marcus Bell", "GRADE_7"),
        ("CRA-R-1290", "Dana Whitcomb", "GRADE_7"),
        ("CRA-R-1508", "Felix Ostrander", "GRADE_7"),
        ("CRA-R-2044", "Priya Raman", "GRADE_8"),
        ("CRA-R-2109", "Harriet Lund", "GRADE_7"),
        ("CRA-R-2317", "Owen Tate", "GRADE_8"),
        ("CRA-R-2455", "Tessa Ward", "GRADE_9"),
        ("CRA-R-2603", "Julian Pike", "GRADE_8"),
        ("CRA-R-2711", "Sofia Delgado", "GRADE_8"),
    ]
    return {
        referee_id: Referee(referee_id=referee_id, name=name, badge_level=badge, active=True)
        for referee_id, name, badge in rows
    }


def _seed_badge_levels() -> Dict[str, BadgeLevel]:
    return {
        "GRADE_7": BadgeLevel(
            badge_level="GRADE_7",
            label="Amateur Adult",
            center_eligible_age_groups=["U12B", "U12G", "U14B", "U14G", "U16B", "U16G"],
            assistant_eligible=True,
        ),
        "GRADE_8": BadgeLevel(
            badge_level="GRADE_8",
            label="Competitive Youth",
            center_eligible_age_groups=["U12B", "U12G"],
            assistant_eligible=True,
        ),
        "GRADE_9": BadgeLevel(
            badge_level="GRADE_9",
            label="Recreational Youth",
            center_eligible_age_groups=[],
            assistant_eligible=False,
        ),
    }


def _seed_availability() -> Dict[str, AvailabilityWindow]:
    rows: Dict[str, AvailabilityWindow] = {}
    for referee_id in _seed_referees():
        for day in _PLAY_DATES:
            window_key = f"{referee_id}|{day}|07:00"
            rows[window_key] = AvailabilityWindow(
                window_key=window_key,
                referee_id=referee_id,
                date=day,
                start_local="07:00",
                end_local="20:00",
            )
    return rows


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Current instant as ISO 8601 UTC; the runtime advances it and tools stamp confirmed_at from it.",
    )
    referees: Dict[str, Referee] = Field(
        default_factory=_seed_referees,
        description="Assignor-owned referee master rows keyed by referee_id.",
    )
    badge_levels: Dict[str, BadgeLevel] = Field(
        default_factory=_seed_badge_levels,
        description="Closed badge catalog with the local center/assistant eligibility mapping, keyed by badge_level.",
    )
    availability: Dict[str, AvailabilityWindow] = Field(
        default_factory=_seed_availability,
        description="Local availability windows keyed by referee_id|date|start_local.",
    )
    slot_request_versions: Dict[str, ReceivedSlotRequest] = Field(
        default_factory=dict,
        description="Received producer slot request wires keyed by slot_request_id:v{slot_request_version}.",
    )
    assignment_versions: Dict[str, RefereeAssignmentVersion] = Field(
        default_factory=dict,
        description="Exported assignment versions keyed by assignment_id:v{assignment_version}.",
    )
    assignment_seq: int = Field(
        default=0,
        ge=0,
        description="Last assignment ID sequence number issued by this desk; assignment IDs use the RAF-2026- prefix.",
    )


DATABASE_SCHEMA = [
    Referee,
    BadgeLevel,
    AvailabilityWindow,
    ReceivedSlotRequest,
    CrewEntry,
    RefereeAssignmentVersion,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/referees",
        "/badge_levels",
        "/availability",
        "/slot_request_versions",
    ],
    "advance": [
        "/slot_request_versions",
    ],
    "protected": [
        "/current_time",
        "/assignment_seq",
        "/assignment_versions/*",
        "/referees/*/referee_id",
        "/badge_levels/*/badge_level",
        "/availability/*/window_key",
        "/slot_request_versions/*/version_key",
        "/slot_request_versions/*/slot_request_id",
        "/slot_request_versions/*/slot_request_version",
        "/slot_request_versions/*/submitted_at",
    ],
    "collections": {
        "/referees": {"key": "referee_id"},
        "/badge_levels": {"key": "badge_level"},
        "/availability": {"key": "window_key"},
        "/slot_request_versions": {"key": "version_key"},
        "/assignment_versions": {"key": "version_key"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants of an authored state; raises ValueError and never mutates."""
    referees = after.get("referees") or {}
    badges = after.get("badge_levels") or {}
    for referee_id, row in referees.items():
        if row.get("referee_id") != referee_id:
            raise ValueError(
                f"referees[{referee_id}]: referee_id must equal the row key {referee_id!r}"
            )
        if row.get("badge_level") not in badges:
            raise ValueError(
                f"referees[{referee_id}]: badge_level {row.get('badge_level')!r} is not in the badge catalog; "
                f"accepted values are {sorted(badges)}"
            )

    try:
        now = _instant(after.get("current_time"), "current_time")
    except _Refusal:
        raise ValueError("current_time must be an ISO 8601 UTC timestamp") from None

    for window_key, row in (after.get("availability") or {}).items():
        if row.get("window_key") != window_key:
            raise ValueError(f"availability[{window_key}]: window_key must equal the row key")
        if row.get("referee_id") not in referees:
            raise ValueError(
                f"availability[{window_key}]: referee_id {row.get('referee_id')!r} is not a referee master row; "
                f"accepted referee IDs are {sorted(referees)}"
            )
        if not str(row.get("start_local", "")) < str(row.get("end_local", "")):
            raise ValueError(
                f"availability[{window_key}]: start_local must be earlier than end_local "
                f"(got {row.get('start_local')} and {row.get('end_local')})"
            )

    for version_key, row in (after.get("slot_request_versions") or {}).items():
        expected = f"{row.get('slot_request_id')}:v{row.get('slot_request_version')}"
        if version_key != expected:
            raise ValueError(
                f"slot_request_versions[{version_key}]: version_key must equal {expected!r}"
            )
        try:
            submitted = _instant(row.get("submitted_at"), "submitted_at")
        except _Refusal:
            raise ValueError(
                f"slot_request_versions[{version_key}]: submitted_at {row.get('submitted_at')!r} "
                "is not an ISO 8601 UTC timestamp"
            ) from None
        if submitted > now:
            raise ValueError(
                f"slot_request_versions[{version_key}]: submitted_at {row.get('submitted_at')} is later than "
                f"current_time {after.get('current_time')}"
            )

    if mode == "advance":
        for version_key, row in (before.get("slot_request_versions") or {}).items():
            new_row = (after.get("slot_request_versions") or {}).get(version_key)
            if new_row is not None and new_row != row:
                raise ValueError(
                    f"slot_request_versions[{version_key}]: received wire versions are immutable; keep the stored "
                    f"values {row} instead of {new_row}"
                )
        if (before.get("assignment_versions") or {}) != (after.get("assignment_versions") or {}):
            raise ValueError(
                "assignment_versions: exported assignment versions are owned by export_referee_assignment and "
                "cannot be rewritten by authoring"
            )


# ---------------------------------------------------------------------------
# serializers and state helpers
# ---------------------------------------------------------------------------


def _slot_wire(row: ReceivedSlotRequest) -> dict:
    return {
        "slot_request_id": row.slot_request_id,
        "slot_request_version": row.slot_request_version,
        "event_id": row.event_id,
        "match_id": row.match_id,
        "field_code": row.field_code,
        "play_date": row.play_date,
        "kickoff_local": row.kickoff_local,
        "duration_minutes": row.duration_minutes,
        "age_group": row.age_group,
        "crew_size": row.crew_size,
        "request_status": row.request_status,
        "submitted_at": row.submitted_at,
    }


def _assignment_wire(row: RefereeAssignmentVersion) -> dict:
    return {
        "assignment_id": row.assignment_id,
        "assignment_version": row.assignment_version,
        "slot_request_id": row.slot_request_id,
        "slot_request_version": row.slot_request_version,
        "match_id": row.match_id,
        "status": row.status,
        "crew": [
            {
                "role": entry.role,
                "referee_id": entry.referee_id,
                "badge_level": entry.badge_level,
                "name": entry.name,
            }
            for entry in row.crew
        ],
        "confirmed_at": row.confirmed_at,
    }


def _referee_wire(row: Referee) -> dict:
    return {
        "referee_id": row.referee_id,
        "name": row.name,
        "badge_level": row.badge_level,
        "active": row.active,
    }


def _badge_wire(row: BadgeLevel) -> dict:
    return {
        "badge_level": row.badge_level,
        "label": row.label,
        "center_eligible_age_groups": list(row.center_eligible_age_groups),
        "assistant_eligible": row.assistant_eligible,
    }


def _availability_wire(row: AvailabilityWindow) -> dict:
    return {
        "referee_id": row.referee_id,
        "date": row.date,
        "start_local": row.start_local,
        "end_local": row.end_local,
    }


def _current_slot_row(state: MainModel, slot_request_id: str) -> Optional[ReceivedSlotRequest]:
    best: Optional[ReceivedSlotRequest] = None
    for row in state.slot_request_versions.values():
        if row.slot_request_id != slot_request_id:
            continue
        if best is None or row.slot_request_version > best.slot_request_version:
            best = row
    return best


def _current_assignments(state: MainModel) -> Dict[str, RefereeAssignmentVersion]:
    best: Dict[str, RefereeAssignmentVersion] = {}
    for row in state.assignment_versions.values():
        current = best.get(row.assignment_id)
        if current is None or row.assignment_version > current.assignment_version:
            best[row.assignment_id] = row
    return best


def _allocate_assignment_id(state: MainModel) -> str:
    taken = {row.assignment_id for row in state.assignment_versions.values()}
    sequence = state.assignment_seq
    while True:
        sequence += 1
        candidate = f"{_ASSIGNMENT_PREFIX}{sequence:04d}"
        if candidate not in taken:
            state.assignment_seq = sequence
            return candidate


class CardinalRefereeAssignors:
    """Cardinal Referee Assignors' assigning desk for central Iowa competitions."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- helpers -----------------------------------------------------------

    def _staleness(self, state: MainModel, row: RefereeAssignmentVersion) -> tuple:
        current_slot = _current_slot_row(state, row.slot_request_id)
        if current_slot is None:
            return None, False
        answers = (
            row.status == "CONFIRMED"
            and row.slot_request_version == current_slot.slot_request_version
            and current_slot.request_status == "SUBMITTED"
        )
        return current_slot.slot_request_version, answers

    def _validate_crew(
        self,
        state: MainModel,
        record: ReceivedSlotRequest,
        crew: Optional[List[Dict[str, str]]],
        excluded_assignment_id: Optional[str],
    ) -> List[CrewEntry]:
        crew_size = record.crew_size
        if crew_size not in (1, 3):
            raise _Refusal(
                "UNSUPPORTED_CREW_SIZE",
                f"slot request crew_size {crew_size} is not supported; this desk assigns 1 or 3 officials "
                "and never changes the requested size",
                "crew_size",
            )
        if crew is None:
            raise _Refusal("CREW_REQUIRED", "crew is required for a CONFIRMED assignment", "crew")
        if not isinstance(crew, list):
            raise _Refusal("INVALID_CREW", "crew must be an array of crew entry objects", "crew")
        if len(crew) != crew_size:
            raise _Refusal(
                "INVALID_CREW_SIZE",
                f"crew must contain exactly {crew_size} entries to match crew_size {crew_size}",
                "crew",
            )

        entries: List[CrewEntry] = []
        seen: List[str] = []
        for item in crew:
            if not isinstance(item, dict):
                raise _Refusal(
                    "INVALID_CREW",
                    "each crew entry must be an object with keys role, referee_id, badge_level and name",
                    "crew",
                )
            if set(item.keys()) != {"role", "referee_id", "badge_level", "name"}:
                raise _Refusal(
                    "INVALID_CREW",
                    "each crew entry must contain exactly the keys role, referee_id, badge_level and name",
                    "crew",
                )
            role = item["role"]
            if not isinstance(role, str) or role not in ("CENTER", "ASSISTANT"):
                raise _Refusal(
                    "INVALID_CREW_ROLE",
                    f"role {role!r} is not accepted; use CENTER or ASSISTANT",
                    "crew",
                )
            referee_id = item["referee_id"]
            if not isinstance(referee_id, str) or not referee_id.strip():
                raise _Refusal("INVALID_CREW", "crew entry referee_id must be a non-empty string", "crew")
            badge_level = item["badge_level"]
            if not isinstance(badge_level, str):
                raise _Refusal("INVALID_CREW", "crew entry badge_level must be a badge code string", "crew")
            name = item["name"]
            if not isinstance(name, str) or not name.strip():
                raise _Refusal("INVALID_CREW", "crew entry name must be a non-empty string", "crew")

            referee = state.referees.get(referee_id)
            if referee is None:
                raise _Refusal(
                    "UNKNOWN_REFEREE",
                    f"{referee_id} is not an assignor referee record; wire IDs never create a referee",
                    "crew",
                )
            if referee_id in seen:
                raise _Refusal(
                    "DUPLICATE_REFEREE",
                    f"{referee_id} appears more than once in the crew; each official may hold only one role",
                    "crew",
                )
            if not referee.active:
                raise _Refusal(
                    "REFEREE_INACTIVE",
                    f"{referee_id} is inactive and cannot be placed on a new or corrected CONFIRMED crew",
                    "crew",
                )
            if name != referee.name or badge_level != referee.badge_level:
                raise _Refusal(
                    "REFEREE_MASTER_MISMATCH",
                    f"crew entry for {referee_id} must carry name {referee.name!r} and badge_level "
                    f"{referee.badge_level!r} exactly as in the referee master",
                    "crew",
                )
            seen.append(referee_id)
            entries.append(
                CrewEntry(
                    role=role,
                    referee_id=referee_id,
                    badge_level=referee.badge_level,
                    name=referee.name,
                )
            )

        centers = [entry for entry in entries if entry.role == "CENTER"]
        assistants = [entry for entry in entries if entry.role == "ASSISTANT"]
        if len(centers) != 1 or len(assistants) != crew_size - 1:
            raise _Refusal(
                "INVALID_CREW_ROLES",
                f"crew_size {crew_size} requires exactly one CENTER and {crew_size - 1} ASSISTANT officials",
                "crew",
            )

        for entry in entries:
            badge = state.badge_levels[entry.badge_level]
            if entry.role == "CENTER":
                if record.age_group not in badge.center_eligible_age_groups:
                    raise _Refusal(
                        "BADGE_NOT_ELIGIBLE",
                        f"{entry.referee_id} holds {entry.badge_level} ({badge.label}) and cannot be CENTER "
                        f"for {record.age_group} matches",
                        "crew",
                    )
            elif not badge.assistant_eligible:
                raise _Refusal(
                    "BADGE_NOT_ELIGIBLE",
                    f"{entry.referee_id} holds {entry.badge_level} ({badge.label}) and cannot be an ASSISTANT",
                    "crew",
                )

        start = _to_minutes(record.kickoff_local)
        end = start + record.duration_minutes

        for entry in entries:
            windows = [
                window
                for window in state.availability.values()
                if window.referee_id == entry.referee_id and window.date == record.play_date
            ]
            if not any(
                _to_minutes(window.start_local) <= start and _to_minutes(window.end_local) >= end
                for window in windows
            ):
                raise _Refusal(
                    "REFEREE_UNAVAILABLE",
                    f"{entry.referee_id} has no availability window on {record.play_date} covering "
                    f"{_fmt_minutes(start)}-{_fmt_minutes(end)} local",
                    "crew",
                )

        for other in _current_assignments(state).values():
            if excluded_assignment_id is not None and other.assignment_id == excluded_assignment_id:
                continue
            if other.status != "CONFIRMED":
                continue
            other_slot = state.slot_request_versions.get(
                f"{other.slot_request_id}:v{other.slot_request_version}"
            )
            if other_slot is None or other_slot.play_date != record.play_date:
                continue
            other_start = _to_minutes(other_slot.kickoff_local)
            other_end = other_start + other_slot.duration_minutes
            if other_end + _BUFFER_MINUTES <= start or other_start >= end + _BUFFER_MINUTES:
                continue
            for entry in entries:
                if any(member.referee_id == entry.referee_id for member in other.crew):
                    raise _Refusal(
                        "REFEREE_DOUBLE_BOOKED",
                        f"{entry.referee_id} is already committed to match {other.match_id} on "
                        f"{record.play_date} ({_fmt_minutes(other_start)}-{_fmt_minutes(other_end)} local); "
                        f"at least {_BUFFER_MINUTES} minutes are required between assignments",
                        "crew",
                    )
        return entries

    # -- tools -------------------------------------------------------------

    @tool
    def import_match_slot_request(
        self,
        slot_request_id: str,
        slot_request_version: int,
        event_id: str,
        match_id: str,
        field_code: str,
        play_date: str,
        kickoff_local: str,
        duration_minutes: int,
        age_group: str,
        crew_size: int,
        request_status: str,
        submitted_at: str,
    ) -> dict:
        """Receive a Prairie Cup match slot request wire and store it verbatim as one received version.

        A repeated slot_request_id plus slot_request_version is refused without writing, a lower version
        is kept as history without becoming current, and no higher version is accepted once the current
        version is WITHDRAWN. Import creates no assignment and no referee.

        Args:
            slot_request_id: Producer business ID such as MSR-2026-0207; identity excludes version.
            slot_request_version: Integer version starting at 1 for that slot_request_id.
            event_id: Tournament event ID such as PCC-2026.
            match_id: Tournament match ID such as PCC26-U14G-M007.
            field_code: Ames field code such as AME-F3, stored as an identifier only.
            play_date: Local play date YYYY-MM-DD in America/Chicago.
            kickoff_local: Local 24-hour HH:MM kickoff.
            duration_minutes: Integer match duration in minutes.
            age_group: Division code U12B, U12G, U14B, U14G, U16B or U16G.
            crew_size: Integer officials requested; only 1 or 3 can be crewed.
            request_status: SUBMITTED or WITHDRAWN; WITHDRAWN is terminal when current.
            submitted_at: ISO 8601 UTC send instant, never later than the current time.

        Returns:
            The stored wire fields plus current_version and is_current for that slot_request_id, or an error
            envelope with a top-level code and no state change.
        """
        try:
            request_key = _require_str(slot_request_id, "slot_request_id")
            version = _require_int(slot_request_version, "slot_request_version")
            if version < 1:
                raise _Refusal(
                    "INVALID_FIELD", "slot_request_version must be 1 or greater", "slot_request_version"
                )
            event = _require_str(event_id, "event_id")
            match = _require_str(match_id, "match_id")
            field = _require_str(field_code, "field_code")
            day = _require_date_text(play_date, "play_date")
            kickoff = _require_time_text(kickoff_local, "kickoff_local")
            duration = _require_int(duration_minutes, "duration_minutes")
            if duration < 1:
                raise _Refusal(
                    "INVALID_FIELD", "duration_minutes must be 1 or greater", "duration_minutes"
                )
            division = _require_str(age_group, "age_group")
            if division not in ("U12B", "U12G", "U14B", "U14G", "U16B", "U16G"):
                raise _Refusal(
                    "INVALID_AGE_GROUP",
                    f"age_group {division!r} is not a Prairie Cup division code",
                    "age_group",
                )
            size = _require_int(crew_size, "crew_size")
            if size < 1:
                raise _Refusal("INVALID_FIELD", "crew_size must be 1 or greater", "crew_size")
            status = _require_str(request_status, "request_status")
            if status not in ("SUBMITTED", "WITHDRAWN"):
                raise _Refusal(
                    "INVALID_REQUEST_STATUS",
                    f"request_status {status!r} is not accepted; use SUBMITTED or WITHDRAWN",
                    "request_status",
                )
            submitted = _instant(submitted_at, "submitted_at")
            if submitted > _instant(self.config.current_time, "current_time"):
                raise _Refusal(
                    "FUTURE_SUBMISSION",
                    "submitted_at is later than the current time",
                    "submitted_at",
                )

            state = self.config
            version_key = f"{request_key}:v{version}"
            if version_key in state.slot_request_versions:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"slot request {request_key} version {version} has already been received; a duplicate import "
                    "writes nothing",
                    "slot_request_version",
                )
            current = _current_slot_row(state, request_key)
            if (
                current is not None
                and current.request_status == "WITHDRAWN"
                and version > current.slot_request_version
            ):
                raise _Refusal(
                    "SLOT_REQUEST_TERMINAL",
                    f"slot request {request_key} version {current.slot_request_version} is WITHDRAWN; "
                    "no higher version can be received",
                    "slot_request_version",
                )

            candidate = state.model_copy(deep=True)
            row = ReceivedSlotRequest(
                version_key=version_key,
                slot_request_id=request_key,
                slot_request_version=version,
                event_id=event,
                match_id=match,
                field_code=field,
                play_date=day,
                kickoff_local=kickoff,
                duration_minutes=duration,
                age_group=division,
                crew_size=size,
                request_status=status,
                submitted_at=submitted_at,
            )
            candidate.slot_request_versions[version_key] = row
            current_row = _current_slot_row(candidate, request_key)
            MainModel.model_validate(candidate.model_dump())
            self.config = candidate

            current_version = current_row.slot_request_version if current_row is not None else version
            response = _slot_wire(row)
            response["current_version"] = current_version
            response["is_current"] = version == current_version
            ordered = {
                "slot_request_id": response["slot_request_id"],
                "slot_request_version": response["slot_request_version"],
                "current_version": response["current_version"],
                "is_current": response["is_current"],
            }
            for key in (
                "event_id",
                "match_id",
                "field_code",
                "play_date",
                "kickoff_local",
                "duration_minutes",
                "age_group",
                "crew_size",
                "request_status",
                "submitted_at",
            ):
                ordered[key] = response[key]
            return ordered
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_match_slot_requests(
        self,
        request_status: Optional[str] = None,
        play_date: Optional[str] = None,
        match_id: Optional[str] = None,
    ) -> dict:
        """List received match slot requests, one row per slot_request_id showing its current received version.

        Read-only. Filters restrict by the current version's request_status, play_date or match_id.

        Args:
            request_status: Optional filter SUBMITTED or WITHDRAWN.
            play_date: Optional local date filter YYYY-MM-DD.
            match_id: Optional tournament match ID filter such as PCC26-U14G-M007.

        Returns:
            An object with a slot_requests array (empty when nothing matches); each row carries current_version
            plus every wire field so a version can be crewed next.
        """
        try:
            if request_status is not None:
                wanted = _require_str(request_status, "request_status")
                if wanted not in ("SUBMITTED", "WITHDRAWN"):
                    raise _Refusal(
                        "INVALID_REQUEST_STATUS",
                        f"request_status {wanted!r} is not accepted; use SUBMITTED or WITHDRAWN",
                        "request_status",
                    )
            else:
                wanted = None
            if play_date is not None:
                day = _require_date_text(play_date, "play_date")
            else:
                day = None
            if match_id is not None:
                match = _require_str(match_id, "match_id")
            else:
                match = None

            state = self.config
            rows = []
            for slot_request_id in sorted({row.slot_request_id for row in state.slot_request_versions.values()}):
                current = _current_slot_row(state, slot_request_id)
                if current is None:
                    continue
                if wanted is not None and current.request_status != wanted:
                    continue
                if day is not None and current.play_date != day:
                    continue
                if match is not None and current.match_id != match:
                    continue
                wire = _slot_wire(current)
                rows.append(
                    {
                        "slot_request_id": wire["slot_request_id"],
                        "current_version": current.slot_request_version,
                        "event_id": wire["event_id"],
                        "match_id": wire["match_id"],
                        "field_code": wire["field_code"],
                        "play_date": wire["play_date"],
                        "kickoff_local": wire["kickoff_local"],
                        "duration_minutes": wire["duration_minutes"],
                        "age_group": wire["age_group"],
                        "crew_size": wire["crew_size"],
                        "request_status": wire["request_status"],
                        "submitted_at": wire["submitted_at"],
                    }
                )
            return {"slot_requests": rows}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_match_slot_request(
        self,
        slot_request_id: str,
        slot_request_version: Optional[int] = None,
    ) -> dict:
        """Read every received version of one slot request, or one exact version, with exact wire values.

        Read-only. Omit slot_request_version for the full history ascending; supply it to read that exact
        version plus is_current.

        Args:
            slot_request_id: Received slot request business ID such as MSR-2026-0207.
            slot_request_version: Optional exact received version to read.

        Returns:
            slot_request_id, current_version, versions array of stored wire objects sorted ascending, and
            is_current when one version was requested.
        """
        try:
            request_key = _require_str(slot_request_id, "slot_request_id")
            if slot_request_version is not None:
                version = _require_int(slot_request_version, "slot_request_version")
            else:
                version = None
            state = self.config
            rows = [row for row in state.slot_request_versions.values() if row.slot_request_id == request_key]
            if not rows:
                raise _Refusal(
                    "UNKNOWN_SLOT_REQUEST",
                    "No received slot request matches the supplied ID and version",
                    "slot_request_id",
                )
            current = _current_slot_row(state, request_key)
            current_version = current.slot_request_version if current is not None else None
            if version is None:
                selected = sorted(rows, key=lambda row: row.slot_request_version)
                return {
                    "slot_request_id": request_key,
                    "current_version": current_version,
                    "versions": [_slot_wire(row) for row in selected],
                }
            match_row = next((row for row in rows if row.slot_request_version == version), None)
            if match_row is None:
                raise _Refusal(
                    "UNKNOWN_SLOT_REQUEST",
                    f"slot request {request_key} has no received version {version}",
                    "slot_request_version",
                )
            return {
                "slot_request_id": request_key,
                "current_version": current_version,
                "is_current": version == current_version,
                "versions": [_slot_wire(match_row)],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_referees(
        self,
        badge_level: Optional[str] = None,
        active: Optional[bool] = None,
    ) -> dict:
        """List assignor-owned referee master rows sorted by referee_id.

        Read-only. Use it to discover valid referee_id values, names, badges and active status for crew
        selection; no wire ever creates a referee.

        Args:
            badge_level: Optional filter GRADE_7, GRADE_8 or GRADE_9.
            active: Optional filter for active (true) or inactive (false) officials.

        Returns:
            A referees array (empty when nothing matches) of objects with referee_id, name, badge_level and
            active.
        """
        try:
            if badge_level is not None:
                code = _require_str(badge_level, "badge_level")
                if code not in self.config.badge_levels:
                    raise _Refusal(
                        "UNKNOWN_BADGE_LEVEL",
                        f"badge_level {code!r} is not in the badge catalog",
                        "badge_level",
                    )
            else:
                code = None
            if active is not None and not isinstance(active, bool):
                raise _Refusal("INVALID_FIELD", "active must be a boolean", "active")
            rows = [
                row
                for row in self.config.referees.values()
                if (code is None or row.badge_level == code)
                and (active is None or row.active == active)
            ]
            rows.sort(key=lambda row: row.referee_id)
            return {"referees": [_referee_wire(row) for row in rows]}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def update_referee(
        self,
        referee_id: str,
        name: Optional[str] = None,
        badge_level: Optional[str] = None,
        active: Optional[bool] = None,
    ) -> dict:
        """Amend an existing referee master row without rewriting already exported assignment versions.

        Only supplied fields change. Marking a referee inactive blocks later CONFIRMED exports containing that
        referee but does not cancel existing assignments; a CANCELLED export stays possible.

        Args:
            referee_id: Existing assignor-owned referee ID such as CRA-R-2455.
            name: Optional replacement display name.
            badge_level: Optional replacement badge GRADE_7, GRADE_8 or GRADE_9 from the badge catalog.
            active: Optional replacement active flag.

        Returns:
            The updated master row with referee_id, name, badge_level and active, or an error envelope with no
            state change.
        """
        try:
            rid = _require_str(referee_id, "referee_id")
            if name is None and badge_level is None and active is None:
                raise _Refusal(
                    "NO_CHANGES",
                    "At least one of name, badge_level or active must be supplied",
                    None,
                )
            state = self.config
            referee = state.referees.get(rid)
            if referee is None:
                raise _Refusal(
                    "UNKNOWN_REFEREE",
                    f"No referee master row {rid}; wire IDs never create a referee",
                    "referee_id",
                )
            updates: dict = {}
            if name is not None:
                updates["name"] = _require_str(name, "name")
            if badge_level is not None:
                code = _require_str(badge_level, "badge_level")
                if code not in state.badge_levels:
                    raise _Refusal(
                        "UNKNOWN_BADGE_LEVEL",
                        f"badge_level {code!r} is not in the badge catalog",
                        "badge_level",
                    )
                updates["badge_level"] = code
            if active is not None:
                if not isinstance(active, bool):
                    raise _Refusal("INVALID_FIELD", "active must be a boolean", "active")
                updates["active"] = active

            candidate = state.model_copy(deep=True)
            updated = referee.model_copy(update=updates)
            candidate.referees[rid] = updated
            MainModel.model_validate(candidate.model_dump())
            self.config = candidate
            return _referee_wire(updated)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_badge_levels(self) -> dict:
        """Read the closed badge catalog with the local competition eligibility mapping.

        Read-only. Shows which divisions each badge may center and whether it may assist, so a crew can be
        chosen for a division.

        Returns:
            A badge_levels array of objects with badge_level, label, center_eligible_age_groups and
            assistant_eligible, sorted by badge code.
        """
        rows = sorted(self.config.badge_levels.values(), key=lambda row: row.badge_level)
        return {"badge_levels": [_badge_wire(row) for row in rows]}

    @tool
    def list_availability(
        self,
        referee_id: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
    ) -> dict:
        """List referees' local availability windows sorted by referee_id, date and start_local.

        Read-only. Use the windows to confirm an official covers a whole match span before exporting a crew.

        Args:
            referee_id: Optional referee ID filter such as CRA-R-1182.
            date_from: Optional first local date YYYY-MM-DD.
            date_to: Optional last local date YYYY-MM-DD.

        Returns:
            An availability array (empty when nothing matches) of objects with referee_id, date, start_local
            and end_local.
        """
        try:
            rid = _require_str(referee_id, "referee_id") if referee_id is not None else None
            first = _require_date_text(date_from, "date_from") if date_from is not None else None
            last = _require_date_text(date_to, "date_to") if date_to is not None else None
            if first is not None and last is not None and first > last:
                raise _Refusal(
                    "INVALID_DATE_RANGE", "date_from is later than date_to", "date_from"
                )
            rows = [
                row
                for row in self.config.availability.values()
                if (rid is None or row.referee_id == rid)
                and (first is None or row.date >= first)
                and (last is None or row.date <= last)
            ]
            rows.sort(key=lambda row: (row.referee_id, row.date, row.start_local))
            return {"availability": [_availability_wire(row) for row in rows]}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def set_availability(self, referee_id: str, date: str, windows: List[Dict[str, str]]) -> dict:
        """Replace one referee's availability windows for one local date.

        All existing windows for that referee and date are replaced; an empty array clears the date. Each
        window must start earlier than it ends and supplied windows must not overlap. Exported assignments are
        never rewritten by an availability edit.

        Args:
            referee_id: Existing referee whose availability is being set.
            date: Local date YYYY-MM-DD in America/Chicago.
            windows: Array of objects with start_local and end_local in 24-hour HH:MM; empty array clears.

        Returns:
            referee_id, date and the windows now stored for that day sorted by start_local, or an error
            envelope with no state change.
        """
        try:
            rid = _require_str(referee_id, "referee_id")
            day = _require_date_text(date, "date")
            state = self.config
            if rid not in state.referees:
                raise _Refusal(
                    "UNKNOWN_REFEREE",
                    f"No referee master row {rid}; wire IDs never create a referee",
                    "referee_id",
                )
            if not isinstance(windows, list):
                raise _Refusal(
                    "INVALID_WINDOW",
                    "windows must be an array of objects with start_local and end_local",
                    "windows",
                )
            parsed: List[tuple] = []
            for item in windows:
                if not isinstance(item, dict) or set(item.keys()) != {"start_local", "end_local"}:
                    raise _Refusal(
                        "INVALID_WINDOW",
                        "each window must be an object with exactly the keys start_local and end_local in HH:MM form",
                        "windows",
                    )
                start_local = _require_time_text(item["start_local"], "windows.start_local")
                end_local = _require_time_text(item["end_local"], "windows.end_local")
                if _to_minutes(start_local) >= _to_minutes(end_local):
                    raise _Refusal(
                        "INVALID_WINDOW",
                        f"window {start_local}-{end_local} must start earlier than it ends",
                        "windows",
                    )
                parsed.append((start_local, end_local))
            ordered = sorted(parsed)
            for previous, current in zip(ordered, ordered[1:]):
                if _to_minutes(current[0]) < _to_minutes(previous[1]):
                    raise _Refusal(
                        "OVERLAPPING_AVAILABILITY",
                        f"windows {previous[0]}-{previous[1]} and {current[0]}-{current[1]} overlap; "
                        "supply non-overlapping windows",
                        "windows",
                    )

            candidate = state.model_copy(deep=True)
            kept = {
                key: row
                for key, row in candidate.availability.items()
                if not (row.referee_id == rid and row.date == day)
            }
            for start_local, end_local in ordered:
                window_key = f"{rid}|{day}|{start_local}"
                kept[window_key] = AvailabilityWindow(
                    window_key=window_key,
                    referee_id=rid,
                    date=day,
                    start_local=start_local,
                    end_local=end_local,
                )
            candidate.availability = kept
            MainModel.model_validate(candidate.model_dump())
            self.config = candidate
            return {
                "referee_id": rid,
                "date": day,
                "windows": [
                    {"start_local": start_local, "end_local": end_local}
                    for start_local, end_local in ordered
                ],
            }
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_referee_assignment(
        self,
        slot_request_id: str,
        slot_request_version: int,
        status: str,
        assignment_id: Optional[str] = None,
        crew: Optional[List[Dict[str, str]]] = None,
    ) -> dict:
        """Create or amend a versioned referee assignment answering a received slot request version.

        Omit assignment_id for a new commitment (version 1) or supply an existing non-cancelled one to send a
        changed CONFIRMED crew or a terminal CANCELLED version. A CONFIRMED export requires the current
        SUBMITTED slot request version, crew_size 1 or 3 (one CENTER, crew_size-1 ASSISTANTs), distinct active
        officials matching their master name and badge, badge eligibility for division and role, availability
        over the whole local span and at least 30 minutes clear of their other CONFIRMED same-day assignments.
        A CANCELLED export carries the last CONFIRMED crew, skips those checks and ends the object. match_id,
        assignment_version and confirmed_at are derived here; refusals write nothing.

        Args:
            slot_request_id: Received slot request business ID this assignment answers.
            slot_request_version: Received slot request version being answered.
            status: CONFIRMED or CANCELLED.
            assignment_id: Existing assignment ID to amend or cancel; omit to generate a new one.
            crew: Required for CONFIRMED, omitted for CANCELLED; array of objects with role, referee_id,
                badge_level and name.

        Returns:
            The exported wire object (assignment_id, assignment_version, slot_request_id,
            slot_request_version, match_id, status, crew, confirmed_at), or an error envelope.
        """
        try:
            request_key = _require_str(slot_request_id, "slot_request_id")
            version = _require_int(slot_request_version, "slot_request_version")
            if version < 1:
                raise _Refusal(
                    "INVALID_FIELD", "slot_request_version must be 1 or greater", "slot_request_version"
                )
            wanted_status = _require_str(status, "status")
            if wanted_status not in ("CONFIRMED", "CANCELLED"):
                raise _Refusal(
                    "INVALID_STATUS",
                    f"status {wanted_status!r} is not accepted; use CONFIRMED or CANCELLED",
                    "status",
                )
            if assignment_id is not None:
                aid = _require_str(assignment_id, "assignment_id")
            else:
                aid = None

            state = self.config
            record = state.slot_request_versions.get(f"{request_key}:v{version}")
            if record is None:
                raise _Refusal(
                    "UNKNOWN_SLOT_REQUEST",
                    f"No received slot request {request_key} version {version}; import that producer wire first",
                    "slot_request_version",
                )

            candidate = state.model_copy(deep=True)
            current_map = _current_assignments(candidate)

            if wanted_status == "CANCELLED":
                if aid is None:
                    raise _Refusal(
                        "ASSIGNMENT_ID_REQUIRED",
                        "assignment_id is required to cancel an existing assignment",
                        "assignment_id",
                    )
                current = current_map.get(aid)
                if current is None:
                    raise _Refusal(
                        "UNKNOWN_ASSIGNMENT",
                        f"No exported assignment {aid} exists; this desk never creates an assignment from a supplied ID",
                        "assignment_id",
                    )
                if current.status == "CANCELLED":
                    raise _Refusal(
                        "ASSIGNMENT_TERMINAL",
                        f"assignment {aid} version {current.assignment_version} is already CANCELLED; a later crew "
                        "for this match needs a new assignment_id",
                        "assignment_id",
                    )
                if current.slot_request_id != request_key:
                    raise _Refusal(
                        "SLOT_REQUEST_MISMATCH",
                        f"assignment {aid} answers slot request {current.slot_request_id}, not {request_key}",
                        "slot_request_id",
                    )
                if record.match_id != current.match_id:
                    raise _Refusal(
                        "MATCH_MISMATCH",
                        f"slot request {request_key} version {version} is match {record.match_id} but assignment "
                        f"{aid} answers match {current.match_id}",
                        "slot_request_version",
                    )
                siblings = [
                    row for row in candidate.assignment_versions.values() if row.assignment_id == aid
                ]
                last_confirmed = max(
                    (row for row in siblings if row.status == "CONFIRMED"),
                    key=lambda row: row.assignment_version,
                )
                new_version = current.assignment_version + 1
                row = RefereeAssignmentVersion(
                    version_key=f"{aid}:v{new_version}",
                    assignment_id=aid,
                    assignment_version=new_version,
                    slot_request_id=request_key,
                    slot_request_version=version,
                    match_id=record.match_id,
                    status="CANCELLED",
                    crew=[entry.model_copy(deep=True) for entry in last_confirmed.crew],
                    confirmed_at=candidate.current_time,
                )
            else:
                current_slot = _current_slot_row(candidate, request_key)
                if version != current_slot.slot_request_version:
                    raise _Refusal(
                        "STALE_SLOT_REQUEST_VERSION",
                        f"slot request {request_key} version {version} is not current; version "
                        f"{current_slot.slot_request_version} is the highest received version",
                        "slot_request_version",
                    )
                if current_slot.request_status != "SUBMITTED":
                    raise _Refusal(
                        "SLOT_REQUEST_WITHDRAWN",
                        f"slot request {request_key} version {current_slot.slot_request_version} is WITHDRAWN; "
                        "no CONFIRMED assignment can answer it",
                        "slot_request_version",
                    )
                if aid is None:
                    for other in current_map.values():
                        if other.status == "CONFIRMED" and other.slot_request_id == request_key:
                            raise _Refusal(
                                "ASSIGNMENT_EXISTS",
                                f"assignment {other.assignment_id} already answers slot request {request_key}; "
                                "amend or cancel that assignment instead of creating another",
                                "slot_request_id",
                            )
                    aid = _allocate_assignment_id(candidate)
                    new_version = 1
                    excluded: Optional[str] = None
                else:
                    current = current_map.get(aid)
                    if current is None:
                        raise _Refusal(
                            "UNKNOWN_ASSIGNMENT",
                            f"No exported assignment {aid} exists; this desk never creates an assignment from a "
                            "supplied ID",
                            "assignment_id",
                        )
                    if current.status == "CANCELLED":
                        raise _Refusal(
                            "ASSIGNMENT_TERMINAL",
                            f"assignment {aid} version {current.assignment_version} is CANCELLED; a later crew for "
                            "this match needs a new assignment_id",
                            "assignment_id",
                        )
                    if current.slot_request_id != request_key:
                        raise _Refusal(
                            "SLOT_REQUEST_MISMATCH",
                            f"assignment {aid} answers slot request {current.slot_request_id}, not {request_key}; "
                            "cancel it and create a new assignment_id instead",
                            "slot_request_id",
                        )
                    if record.match_id != current.match_id:
                        raise _Refusal(
                            "MATCH_MISMATCH",
                            f"slot request {request_key} version {version} is match {record.match_id} but "
                            f"assignment {aid} answers match {current.match_id}; cancel it and create a new "
                            "assignment_id instead",
                            "slot_request_version",
                        )
                    for other in current_map.values():
                        if other.assignment_id == aid:
                            continue
                        if other.status == "CONFIRMED" and other.slot_request_id == request_key:
                            raise _Refusal(
                                "ASSIGNMENT_EXISTS",
                                f"assignment {other.assignment_id} already answers slot request {request_key}",
                                "slot_request_id",
                            )
                    new_version = current.assignment_version + 1
                    excluded = aid

                entries = self._validate_crew(candidate, record, crew, excluded)
                row = RefereeAssignmentVersion(
                    version_key=f"{aid}:v{new_version}",
                    assignment_id=aid,
                    assignment_version=new_version,
                    slot_request_id=request_key,
                    slot_request_version=version,
                    match_id=record.match_id,
                    status="CONFIRMED",
                    crew=entries,
                    confirmed_at=candidate.current_time,
                )

            candidate.assignment_versions[row.version_key] = row
            MainModel.model_validate(candidate.model_dump())
            self.config = candidate
            return _assignment_wire(row)
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_referee_assignments(
        self,
        status: Optional[str] = None,
        slot_request_id: Optional[str] = None,
        match_id: Optional[str] = None,
    ) -> dict:
        """List exported assignments, one row per assignment_id showing its current version and staleness.

        Read-only. answers_current_slot_request is true only when the current version is CONFIRMED, names the
        current received slot request version and that request is SUBMITTED.

        Args:
            status: Optional filter CONFIRMED or CANCELLED.
            slot_request_id: Optional received slot request ID filter.
            match_id: Optional tournament match ID filter.

        Returns:
            An assignments array (empty when nothing matches) with assignment_id, assignment_version,
            slot_request_id, slot_request_version, match_id, status, confirmed_at,
            slot_request_current_version and answers_current_slot_request.
        """
        try:
            if status is not None:
                wanted = _require_str(status, "status")
                if wanted not in ("CONFIRMED", "CANCELLED"):
                    raise _Refusal(
                        "INVALID_STATUS",
                        f"status {wanted!r} is not accepted; use CONFIRMED or CANCELLED",
                        "status",
                    )
            else:
                wanted = None
            rid = _require_str(slot_request_id, "slot_request_id") if slot_request_id is not None else None
            match = _require_str(match_id, "match_id") if match_id is not None else None

            state = self.config
            current_map = _current_assignments(state)
            rows = []
            for aid in sorted(current_map):
                current = current_map[aid]
                if wanted is not None and current.status != wanted:
                    continue
                if rid is not None and current.slot_request_id != rid:
                    continue
                if match is not None and current.match_id != match:
                    continue
                slot_current_version, answers = self._staleness(state, current)
                rows.append(
                    {
                        "assignment_id": current.assignment_id,
                        "assignment_version": current.assignment_version,
                        "slot_request_id": current.slot_request_id,
                        "slot_request_version": current.slot_request_version,
                        "match_id": current.match_id,
                        "status": current.status,
                        "confirmed_at": current.confirmed_at,
                        "slot_request_current_version": slot_current_version,
                        "answers_current_slot_request": answers,
                    }
                )
            return {"assignments": rows}
        except _Refusal as refusal:
            return refusal.envelope()

    @tool
    def get_referee_assignment(
        self,
        assignment_id: str,
        assignment_version: Optional[int] = None,
    ) -> dict:
        """Read every exported version of one assignment, or one exact version, with staleness against the request.

        Read-only. Omit assignment_version for the full history ascending and staleness of the current version;
        supply it to read that exact version plus is_current.

        Args:
            assignment_id: Exported assignment business ID such as RAF-2026-0417.
            assignment_version: Optional exact exported version to read.

        Returns:
            assignment_id, current_version, slot_request_current_version, answers_current_slot_request, the
            versions array of exact wire objects, and is_current when one version was requested.
        """
        try:
            aid = _require_str(assignment_id, "assignment_id")
            if assignment_version is not None:
                version = _require_int(assignment_version, "assignment_version")
            else:
                version = None
            state = self.config
            rows = [row for row in state.assignment_versions.values() if row.assignment_id == aid]
            if not rows:
                raise _Refusal(
                    "UNKNOWN_ASSIGNMENT",
                    "No exported assignment matches the supplied ID and version",
                    "assignment_id",
                )
            current = max(rows, key=lambda row: row.assignment_version)
            if version is None:
                target = current
                selected = sorted(rows, key=lambda row: row.assignment_version)
            else:
                target = next((row for row in rows if row.assignment_version == version), None)
                if target is None:
                    raise _Refusal(
                        "UNKNOWN_ASSIGNMENT",
                        f"assignment {aid} has no exported version {version}",
                        "assignment_version",
                    )
                selected = [target]
            slot_current_version, answers = self._staleness(state, target)
            response = {
                "assignment_id": aid,
                "current_version": current.assignment_version,
            }
            if version is not None:
                response["is_current"] = version == current.assignment_version
            response["slot_request_current_version"] = slot_current_version
            response["answers_current_slot_request"] = answers
            response["versions"] = [_assignment_wire(row) for row in selected]
            return response
        except _Refusal as refusal:
            return refusal.envelope()


TOOL_CLASS = CardinalRefereeAssignors
