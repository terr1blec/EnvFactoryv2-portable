"""StageCalendar - the Wickham Theater production coordinator's versioned schedule of record.

Holds the 2026 summer-fall season for the Mainstage and Studio in Fairhaven, Connecticut:
performances with local America/New_York date and time, space, on-sale state and status, and an
append-only version chain so a superseded date is never erased.
"""

import functools
import re
from datetime import date, datetime, time as dt_time, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------------
# Closed catalogues (reference data)
# --------------------------------------------------------------------------------------------

PerformanceType = Literal["PREVIEW", "PRESS", "OPENING", "REGULAR"]
ScheduleStatus = Literal["scheduled", "moved", "cancelled"]
OnSaleState = Literal["not_on_sale", "on_sale", "sale_closed"]
SpaceCode = Literal["MAINSTAGE", "STUDIO"]
ChangeType = Literal[
    "scheduled",
    "put_on_sale",
    "taken_off_sale",
    "moved",
    "cancelled",
    "reinstated",
    "corrected",
]

PERFORMANCE_TYPES = ["PREVIEW", "PRESS", "OPENING", "REGULAR"]
SCHEDULE_STATUSES = ["scheduled", "moved", "cancelled"]
ON_SALE_STATES = ["not_on_sale", "on_sale", "sale_closed"]
CHANGE_TYPES = [
    "scheduled",
    "put_on_sale",
    "taken_off_sale",
    "moved",
    "cancelled",
    "reinstated",
    "corrected",
]
MOVE_REASON_CODES = [
    "artist_illness",
    "company_conflict",
    "venue_conflict",
    "technical_delay",
    "weather_emergency",
    "ticketing_demand",
    "other",
]
CANCELLATION_REASON_CODES = [
    "production_cancelled",
    "artist_withdrawal",
    "venue_unavailable",
    "force_majeure",
    "scheduled_in_error",
    "other",
]
CORRECTION_REASON_CODES = [
    "wrong_date_keyed",
    "wrong_time_keyed",
    "wrong_space_keyed",
    "wrong_production_keyed",
    "wrong_type_keyed",
    "other",
]
REINSTATEMENT_REASON_CODES = ["cancellation_in_error", "dispute_resolved"]
OFF_SALE_REASON_CODES = ["sale_window_closed", "capacity_hold", "pricing_review", "other"]

REASON_CODES_BY_CHANGE = {
    "scheduled": [],
    "put_on_sale": [],
    "taken_off_sale": OFF_SALE_REASON_CODES,
    "moved": MOVE_REASON_CODES,
    "cancelled": CANCELLATION_REASON_CODES,
    "reinstated": REINSTATEMENT_REASON_CODES,
    "corrected": CORRECTION_REASON_CODES,
}

TIME_ZONE = "America/New_York"
SEASON_CODE = "SEASON-2026"
SEASON_FIRST_DATE = "2026-07-24"
SEASON_LAST_DATE = "2026-11-15"
DST_ENDS = "2026-11-01T02:00"
REFERENCE_NOW = "2026-07-20T14:00:00+00:00"

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_REF_RE = re.compile(r"^PRF-2026-(\d+)$")


# --------------------------------------------------------------------------------------------
# Calendar helpers (America/New_York wall clock, DST resolved from the local date)
# --------------------------------------------------------------------------------------------

def _parse_date_exact(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a string")
    parsed = datetime.strptime(value, "%Y-%m-%d").date()
    if parsed.isoformat() != value:
        raise ValueError("date must be zero-padded YYYY-MM-DD")
    return parsed


def _parse_time_exact(value: str) -> dt_time:
    if not isinstance(value, str):
        raise ValueError("time must be a string")
    match = _TIME_RE.match(value)
    if not match:
        raise ValueError("time must be HH:MM")
    return dt_time(int(match.group(1)), int(match.group(2)))


def _parse_local_dt(value: str) -> datetime:
    if not isinstance(value, str) or len(value) != 16 or value[10] != "T":
        raise ValueError("local date-time must be YYYY-MM-DDTHH:MM")
    return datetime.combine(_parse_date_exact(value[:10]), _parse_time_exact(value[11:]))


def _first_sunday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7)


def _nth_sunday(year: int, month: int, n: int) -> date:
    return _first_sunday(year, month) + timedelta(days=7 * (n - 1))


def _is_dst(local_dt: datetime) -> bool:
    """True while the America/New_York wall clock is on EDT, resolved from the local date-time."""
    start = datetime.combine(_nth_sunday(local_dt.year, 3, 2), dt_time(2, 0))
    end = datetime.combine(_first_sunday(local_dt.year, 11), dt_time(2, 0))
    return start <= local_dt < end


def _utc_offset_str(local_dt: datetime) -> str:
    return "-04:00" if _is_dst(local_dt) else "-05:00"


def _utc_offset_hours(local_dt: datetime) -> int:
    return -4 if _is_dst(local_dt) else -5


def _end_time(local_time: str, duration_minutes: int) -> str:
    clock = _parse_time_exact(local_time)
    total = clock.hour * 60 + clock.minute + int(duration_minutes)
    return "%02d:%02d" % ((total // 60) % 24, total % 60)


def _starts_at_utc(local_date: str, local_time: str) -> str:
    day = _parse_date_exact(local_date)
    clock = _parse_time_exact(local_time)
    local_dt = datetime.combine(day, clock)
    utc = local_dt - timedelta(hours=_utc_offset_hours(local_dt))
    return utc.strftime("%Y-%m-%dT%H:%M:%SZ")


def _now_iso(current_time: str) -> str:
    parsed = datetime.fromisoformat(str(current_time).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_now(current_time: str) -> datetime:
    parsed = datetime.fromisoformat(str(current_time).replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    naive_utc = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    offset = _utc_offset_hours(naive_utc)
    local = naive_utc + timedelta(hours=offset)
    corrected = _utc_offset_hours(local)
    if corrected != offset:
        local = naive_utc + timedelta(hours=corrected)
    return local


# --------------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------------

class Season(BaseModel):
    season_code: str = SEASON_CODE
    first_date: str = SEASON_FIRST_DATE
    last_date: str = SEASON_LAST_DATE
    time_zone: str = TIME_ZONE
    dst_ends: str = DST_ENDS


class VenueSpace(BaseModel):
    space_code: SpaceCode
    name: str
    seat_capacity: int
    kind: Literal["proscenium", "black_box"]
    active: bool = True
    changeover_buffer_minutes: int
    default_duration_minutes: int


class Production(BaseModel):
    production_code: str
    title: str
    season_code: str = SEASON_CODE
    primary_space_code: SpaceCode
    run_first_date: Optional[str] = None
    run_last_date: Optional[str] = None
    status: Literal["active", "inactive"] = "active"


class MovedFrom(BaseModel):
    local_date: str
    local_time: str
    space_code: SpaceCode


class Performance(BaseModel):
    performance_reference: str
    production_code: str
    current_version: int = 1
    schedule_status: ScheduleStatus
    on_sale_state: OnSaleState
    performance_type: PerformanceType
    space_code: SpaceCode
    local_date: str
    local_time: str
    duration_minutes: int
    end_time: str
    on_sale_at: Optional[str] = None
    is_moved: bool = False
    last_change_type: ChangeType
    last_change_reason_code: Optional[str] = None
    created_at: str
    updated_at: str


class PerformanceVersion(BaseModel):
    performance_reference: str
    version: int
    production_code: str
    performance_type: PerformanceType
    space_code: SpaceCode
    local_date: str
    local_time: str
    duration_minutes: int
    end_time: str
    time_zone: str = TIME_ZONE
    schedule_status: ScheduleStatus
    on_sale_state: OnSaleState
    on_sale_at: Optional[str] = None
    change_type: ChangeType
    reason_code: Optional[str] = None
    change_note: Optional[str] = None
    moved_from: Optional[MovedFrom] = None
    created_at: str
    superseded_by: Optional[int] = None


# --------------------------------------------------------------------------------------------
# Opening fixtures (fixed by the shared facts; nothing has moved or been cancelled)
# --------------------------------------------------------------------------------------------

_SEED_ROWS = [
    ("PRF-2026-0001", "PROD-MAIN-2026", "PREVIEW", "MAINSTAGE", "2026-08-07", "19:30", 150, "on_sale"),
    ("PRF-2026-0002", "PROD-MAIN-2026", "OPENING", "MAINSTAGE", "2026-08-08", "19:30", 150, "on_sale"),
    ("PRF-2026-0003", "PROD-MAIN-2026", "REGULAR", "MAINSTAGE", "2026-08-12", "19:30", 150, "on_sale"),
    ("PRF-2026-0004", "PROD-MAIN-2026", "REGULAR", "MAINSTAGE", "2026-08-13", "19:30", 150, "on_sale"),
    ("PRF-2026-0005", "PROD-MAIN-2026", "REGULAR", "MAINSTAGE", "2026-08-14", "19:30", 150, "on_sale"),
    ("PRF-2026-0006", "PROD-MAIN-2026", "REGULAR", "MAINSTAGE", "2026-08-15", "19:30", 150, "on_sale"),
    ("PRF-2026-0007", "PROD-STUDIO-2026", "REGULAR", "STUDIO", "2026-09-18", "19:30", 120, "not_on_sale"),
]

_SEED_CREATED_AT = "2026-07-01T14:00:00Z"
_SEED_ON_SALE_AT = "2026-07-01T10:00"


def _default_spaces() -> Dict[str, VenueSpace]:
    return {
        "MAINSTAGE": VenueSpace(
            space_code="MAINSTAGE",
            name="Mainstage",
            seat_capacity=640,
            kind="proscenium",
            active=True,
            changeover_buffer_minutes=60,
            default_duration_minutes=150,
        ),
        "STUDIO": VenueSpace(
            space_code="STUDIO",
            name="Studio",
            seat_capacity=120,
            kind="black_box",
            active=True,
            changeover_buffer_minutes=30,
            default_duration_minutes=120,
        ),
    }


def _default_productions() -> Dict[str, Production]:
    return {
        "PROD-MAIN-2026": Production(
            production_code="PROD-MAIN-2026",
            title="The Salt Harvest",
            season_code=SEASON_CODE,
            primary_space_code="MAINSTAGE",
            run_first_date="2026-08-07",
            run_last_date="2026-08-15",
            status="active",
        ),
        "PROD-STUDIO-2026": Production(
            production_code="PROD-STUDIO-2026",
            title="Nightjar",
            season_code=SEASON_CODE,
            primary_space_code="STUDIO",
            run_first_date="2026-09-18",
            run_last_date="2026-09-18",
            status="active",
        ),
    }


def _default_performances() -> Dict[str, Performance]:
    rows: Dict[str, Performance] = {}
    for ref, prod, ptype, space, ldate, ltime, duration, sale in _SEED_ROWS:
        rows[ref] = Performance(
            performance_reference=ref,
            production_code=prod,
            current_version=1,
            schedule_status="scheduled",
            on_sale_state=sale,
            performance_type=ptype,
            space_code=space,
            local_date=ldate,
            local_time=ltime,
            duration_minutes=duration,
            end_time=_end_time(ltime, duration),
            on_sale_at=_SEED_ON_SALE_AT if sale == "on_sale" else None,
            is_moved=False,
            last_change_type="scheduled",
            last_change_reason_code=None,
            created_at=_SEED_CREATED_AT,
            updated_at=_SEED_CREATED_AT,
        )
    return rows


def _default_versions() -> Dict[str, PerformanceVersion]:
    rows: Dict[str, PerformanceVersion] = {}
    for perf in _default_performances().values():
        rows["%s:1" % perf.performance_reference] = PerformanceVersion(
            performance_reference=perf.performance_reference,
            version=1,
            production_code=perf.production_code,
            performance_type=perf.performance_type,
            space_code=perf.space_code,
            local_date=perf.local_date,
            local_time=perf.local_time,
            duration_minutes=perf.duration_minutes,
            end_time=perf.end_time,
            time_zone=TIME_ZONE,
            schedule_status=perf.schedule_status,
            on_sale_state=perf.on_sale_state,
            on_sale_at=perf.on_sale_at,
            change_type="scheduled",
            reason_code=None,
            change_note=None,
            moved_from=None,
            created_at=perf.created_at,
            superseded_by=None,
        )
    return rows


class MainModel(BaseModel):
    current_time: str = REFERENCE_NOW
    season: Season = Field(default_factory=Season)
    spaces: Dict[str, VenueSpace] = Field(default_factory=_default_spaces)
    productions: Dict[str, Production] = Field(default_factory=_default_productions)
    performances: Dict[str, Performance] = Field(default_factory=_default_performances)
    versions: Dict[str, PerformanceVersion] = Field(default_factory=_default_versions)
    performance_seq: int = 7


DATABASE_SCHEMA = [Season, VenueSpace, Production, MovedFrom, Performance, PerformanceVersion, MainModel]


# --------------------------------------------------------------------------------------------
# Authoring policy + domain invariants for Seed / Advance
# --------------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/season", "/spaces", "/productions", "/performances", "/versions"],
    "advance": [],
    "protected": [
        "/performances/*/performance_reference",
        "/performances/*/created_at",
    ],
    "collections": {
        "/performances": {
            "key": "performance_reference",
            "counter": "/performance_seq",
            "counter_prefix": "PRF-2026-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the schedule of record."""
    productions = after.get("productions", {}) or {}
    spaces = after.get("spaces", {}) or {}
    performances = after.get("performances", {}) or {}
    versions = after.get("versions", {}) or {}
    season = after.get("season", {}) or {}
    first_date = season.get("first_date", SEASON_FIRST_DATE)
    last_date = season.get("last_date", SEASON_LAST_DATE)
    space_list = sorted(spaces)

    for ref, row in performances.items():
        if row.get("performance_reference") != ref:
            raise ValueError(
                "performance %s: performance_reference %r must equal the row key %r."
                % (ref, row.get("performance_reference"), ref)
            )
        prod = row.get("production_code")
        if prod not in productions:
            raise ValueError(
                "performance %s: production_code %r does not exist; use a production_code from "
                "list_productions (%s)." % (ref, prod, sorted(productions))
            )
        space = row.get("space_code")
        if space not in spaces:
            raise ValueError(
                "performance %s: space_code %r does not exist; accepted values are %s."
                % (ref, space, space_list)
            )
        ldate = row.get("local_date")
        if not isinstance(ldate, str) or not (first_date <= ldate <= last_date):
            raise ValueError(
                "performance %s: local_date %r must fall inside the season window %s..%s."
                % (ref, ldate, first_date, last_date)
            )
        current = row.get("current_version")
        if not isinstance(current, int) or current < 1:
            raise ValueError(
                "performance %s: current_version %r must be an integer of at least 1."
                % (ref, current)
            )
        if ref not in (before.get("performances", {}) or {}):
            continue
        for number in range(1, current + 1):
            if ("%s:%d" % (ref, number)) not in versions:
                raise ValueError(
                    "performance %s: version %d is missing; versions 1..%d must all exist."
                    % (ref, number, current)
                )
        top = versions["%s:%d" % (ref, current)]
        for field in (
            "production_code",
            "space_code",
            "local_date",
            "local_time",
            "duration_minutes",
            "end_time",
            "schedule_status",
            "on_sale_state",
            "performance_type",
            "on_sale_at",
        ):
            if top.get(field) != row.get(field):
                raise ValueError(
                    "performance %s: current version %d has %s=%r but the performance record has "
                    "%r; the current version must describe the current schedule."
                    % (ref, current, field, top.get(field), row.get(field))
                )
        if top.get("superseded_by") is not None:
            raise ValueError(
                "performance %s: the current version %d must have superseded_by null."
                % (ref, current)
            )
        for number in range(1, current):
            if versions["%s:%d" % (ref, number)].get("superseded_by") != number + 1:
                raise ValueError(
                    "performance %s: version %d must have superseded_by %d."
                    % (ref, number, number + 1)
                )

    for key, version in versions.items():
        ref = version.get("performance_reference")
        if ref not in performances:
            raise ValueError(
                "version %s: performance_reference %r does not exist; versions belong to a "
                "scheduled performance." % (key, ref)
            )
        change_type = version.get("change_type")
        allowed = REASON_CODES_BY_CHANGE.get(change_type)
        reason = version.get("reason_code")
        if allowed is not None and reason is not None and reason not in allowed:
            raise ValueError(
                "version %s: reason_code %r is not valid for change_type %r; accepted values are %s."
                % (key, reason, change_type, allowed)
            )

    for ref, old in (before.get("performances", {}) or {}).items():
        new = performances.get(ref)
        if new is None:
            raise ValueError(
                "performance %s: performances are never deleted; cancel it with a stated reason."
                % ref
            )
        if new.get("created_at") != old.get("created_at"):
            raise ValueError("performance %s: created_at is immutable." % ref)
        if new.get("current_version", 0) < old.get("current_version", 0):
            raise ValueError(
                "performance %s: current_version may not decrease from %r to %r."
                % (ref, old.get("current_version"), new.get("current_version"))
            )

    for key, old in (before.get("versions", {}) or {}).items():
        new = versions.get(key)
        if new is None:
            raise ValueError(
                "version %s: superseded versions are never erased; append a new version instead."
                % key
            )
        for field in (
            "performance_reference",
            "version",
            "production_code",
            "performance_type",
            "space_code",
            "local_date",
            "local_time",
            "duration_minutes",
            "end_time",
            "schedule_status",
            "on_sale_state",
            "on_sale_at",
            "change_type",
            "reason_code",
            "change_note",
            "created_at",
        ):
            if new.get(field) != old.get(field):
                raise ValueError(
                    "version %s: field %s is immutable (%r -> %r); append a new version instead."
                    % (key, field, old.get(field), new.get(field))
                )


# --------------------------------------------------------------------------------------------
# Conflict helpers (shared by schedule / move / correct / reinstate)
# --------------------------------------------------------------------------------------------

def _row_start(row: dict) -> datetime:
    return datetime.combine(
        _parse_date_exact(row["local_date"]), _parse_time_exact(row["local_time"])
    )


def _space_conflict(data: dict, space_code: str, start: datetime, duration: int, ignore_ref: Optional[str]) -> Optional[dict]:
    buffer_minutes = data["spaces"][space_code]["changeover_buffer_minutes"]
    end = start + timedelta(minutes=duration)
    for ref, row in data["performances"].items():
        if ref == ignore_ref or row["schedule_status"] == "cancelled":
            continue
        if row["space_code"] != space_code:
            continue
        other_start = _row_start(row)
        other_end = other_start + timedelta(minutes=row["duration_minutes"])
        if start < other_end + timedelta(minutes=buffer_minutes) and other_start < end + timedelta(minutes=buffer_minutes):
            return row
    return None


def _production_conflict(data: dict, production_code: str, start: datetime, duration: int, ignore_ref: Optional[str]) -> Optional[dict]:
    end = start + timedelta(minutes=duration)
    for ref, row in data["performances"].items():
        if ref == ignore_ref or row["schedule_status"] == "cancelled":
            continue
        if row["production_code"] != production_code:
            continue
        other_start = _row_start(row)
        other_end = other_start + timedelta(minutes=row["duration_minutes"])
        if start < other_end and other_start < end:
            return row
    return None


class _Refusal(ValueError):
    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> Dict[str, Dict[str, str]]:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------------

class StageCalendar:
    """The Wickham Theater's versioned schedule of record for the 2026 summer-fall season."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- internal helpers ----------------

    def _refuse(self, code: str, message: str, field: Optional[str] = None):
        raise _Refusal(code, message, field)

    def _need_date(self, value, field: str) -> date:
        try:
            return _parse_date_exact(value)
        except Exception:
            self._refuse(
                "invalid_date",
                "%s must be a calendar date in YYYY-MM-DD form, inside the season window %s..%s."
                % (field, self.config.season.first_date, self.config.season.last_date),
                field,
            )

    def _need_time(self, value, field: str) -> dt_time:
        try:
            return _parse_time_exact(value)
        except Exception:
            self._refuse("invalid_time", "%s must be a 24-hour wall-clock time in HH:MM form." % field, field)

    def _need_local_dt(self, value, field: str) -> datetime:
        try:
            return _parse_local_dt(value)
        except Exception:
            self._refuse(
                "invalid_date_time",
                "%s must be a local America/New_York date-time in YYYY-MM-DDTHH:MM form." % field,
                field,
            )

    def _need_note(self, value, field: str = "change_note") -> str:
        if not isinstance(value, str) or not value.strip():
            self._refuse("invalid_change_note", "%s is required and must not be blank." % field, field)
        return value

    def _need_version(self, value, current: int, field: str = "expected_version") -> int:
        if type(value) is not int:
            self._refuse("invalid_version", "%s must be an integer version number." % field, field)
        if value != current:
            self._refuse(
                "stale_version",
                "%s %d does not match the current version %d; re-read get_performance and retry."
                % (field, value, current),
                field,
            )
        return value

    def _perf(self, data: dict, reference) -> dict:
        if not isinstance(reference, str):
            self._refuse(
                "not_found",
                "performance_reference must be a string such as PRF-2026-0002.",
                "performance_reference",
            )
        row = data["performances"].get(reference)
        if row is None:
            self._refuse(
                "not_found",
                "No performance exists with reference %s." % reference,
                "performance_reference",
            )
        return row

    def _now_iso(self) -> str:
        return _now_iso(self.config.current_time)

    def _local_now(self) -> datetime:
        return _local_now(self.config.current_time)

    def _in_season(self, day: date) -> bool:
        season = self.config.season
        return season.first_date <= day.isoformat() <= season.last_date

    def _require_season(self, day: date, field: str):
        if not self._in_season(day):
            self._refuse(
                "outside_season",
                "%s %s falls outside the season window %s..%s."
                % (field, day.isoformat(), self.config.season.first_date, self.config.season.last_date),
                field,
            )

    def _require_future(self, start: datetime, field: str):
        if start < self._local_now():
            self._refuse(
                "in_past",
                "%s %s has already elapsed against the current local time %s."
                % (field, start.strftime("%Y-%m-%dT%H:%M"), self._local_now().strftime("%Y-%m-%dT%H:%M")),
                field,
            )

    def _require_space(self, data: dict, space_code) -> dict:
        if not isinstance(space_code, str) or space_code not in data["spaces"]:
            self._refuse(
                "unknown_space",
                "space_code %r is not a space; accepted values are %s."
                % (space_code, sorted(data["spaces"])),
                "space_code",
            )
        space = data["spaces"][space_code]
        if not space["active"]:
            self._refuse("unknown_space", "Space %s is not active for scheduling." % space_code, "space_code")
        return space

    def _require_production(self, data: dict, production_code) -> dict:
        if not isinstance(production_code, str) or production_code not in data["productions"]:
            self._refuse(
                "unknown_production",
                "production_code %r does not exist; accepted values are %s."
                % (production_code, sorted(data["productions"])),
                "production_code",
            )
        production = data["productions"][production_code]
        if production["status"] != "active":
            self._refuse(
                "unknown_production",
                "Production %s is not active; a performance may only be scheduled under an active production."
                % production_code,
                "production_code",
            )
        return production

    def _require_type(self, performance_type) -> str:
        if performance_type not in PERFORMANCE_TYPES:
            self._refuse(
                "invalid_performance_type",
                "performance_type %r is not valid; accepted values are %s."
                % (performance_type, PERFORMANCE_TYPES),
                "performance_type",
            )
        return performance_type

    def _check_conflicts(self, data: dict, production_code: str, space_code: str, start: datetime, duration: int, ignore_ref: Optional[str]):
        blocker = _space_conflict(data, space_code, start, duration, ignore_ref)
        if blocker is not None:
            self._refuse(
                "space_conflict",
                "%s is already booked by %s (%s) on %s %s including the %d-minute changeover buffer."
                % (
                    space_code,
                    blocker["performance_reference"],
                    blocker["production_code"],
                    blocker["local_date"],
                    blocker["local_time"],
                    data["spaces"][space_code]["changeover_buffer_minutes"],
                ),
                "local_time",
            )
        clash = _production_conflict(data, production_code, start, duration, ignore_ref)
        if clash is not None:
            self._refuse(
                "production_conflict",
                "%s already performs %s on %s %s; one production may not perform twice at once."
                % (
                    production_code,
                    clash["performance_reference"],
                    clash["local_date"],
                    clash["local_time"],
                ),
                "local_date",
            )

    def _sync_runs(self, data: dict):
        for code, production in data["productions"].items():
            dates = [
                row["local_date"]
                for row in data["performances"].values()
                if row["production_code"] == code and row["schedule_status"] != "cancelled"
            ]
            production["run_first_date"] = min(dates) if dates else None
            production["run_last_date"] = max(dates) if dates else None

    def _alloc_reference(self, data: dict) -> str:
        highest = int(data.get("performance_seq") or 0)
        for ref in data["performances"]:
            match = _REF_RE.match(ref)
            if match:
                highest = max(highest, int(match.group(1)))
        number = highest + 1
        while True:
            candidate = "PRF-2026-%04d" % number
            taken = candidate in data["performances"] or any(
                key.startswith(candidate + ":") for key in data["versions"]
            )
            if not taken:
                break
            number += 1
        data["performance_seq"] = number
        return candidate

    def _version_row(self, perf: dict, version: int, change_type: str, reason_code, change_note, moved_from, created_at: str) -> dict:
        return {
            "performance_reference": perf["performance_reference"],
            "version": version,
            "production_code": perf["production_code"],
            "performance_type": perf["performance_type"],
            "space_code": perf["space_code"],
            "local_date": perf["local_date"],
            "local_time": perf["local_time"],
            "duration_minutes": perf["duration_minutes"],
            "end_time": perf["end_time"],
            "time_zone": TIME_ZONE,
            "schedule_status": perf["schedule_status"],
            "on_sale_state": perf["on_sale_state"],
            "on_sale_at": perf["on_sale_at"],
            "change_type": change_type,
            "reason_code": reason_code,
            "change_note": change_note,
            "moved_from": moved_from,
            "created_at": created_at,
            "superseded_by": None,
        }

    def _append_version(self, data: dict, perf: dict, change_type: str, reason_code, change_note, moved_from, created_at: str) -> dict:
        previous = perf["current_version"]
        previous_row = data["versions"].get("%s:%d" % (perf["performance_reference"], previous))
        if previous_row is not None:
            previous_row["superseded_by"] = previous + 1
        number = previous + 1
        row = self._version_row(perf, number, change_type, reason_code, change_note, moved_from, created_at)
        data["versions"]["%s:%d" % (perf["performance_reference"], number)] = row
        perf["current_version"] = number
        perf["last_change_type"] = change_type
        perf["last_change_reason_code"] = reason_code
        perf["updated_at"] = created_at
        return row

    def _version_numbers(self, reference: str) -> List[int]:
        numbers = []
        prefix = reference + ":"
        for key in self.config.versions:
            if key.startswith(prefix):
                numbers.append(int(key[len(prefix):]))
        return sorted(numbers)

    def _title(self, production_code: str) -> str:
        production = self.config.productions.get(production_code)
        return production.title if production is not None else ""

    def _space_name(self, space_code: str) -> str:
        space = self.config.spaces.get(space_code)
        return space.name if space is not None else ""

    def _perf_view(self, row: dict) -> dict:
        day = _parse_date_exact(row["local_date"])
        local_dt = datetime.combine(day, _parse_time_exact(row["local_time"]))
        numbers = self._version_numbers(row["performance_reference"])
        return {
            "performance_reference": row["performance_reference"],
            "production_code": row["production_code"],
            "title": self._title(row["production_code"]),
            "current_version": row["current_version"],
            "schedule_status": row["schedule_status"],
            "on_sale_state": row["on_sale_state"],
            "performance_type": row["performance_type"],
            "space_code": row["space_code"],
            "space_name": self._space_name(row["space_code"]),
            "local_date": row["local_date"],
            "local_time": row["local_time"],
            "duration_minutes": row["duration_minutes"],
            "end_time": row["end_time"],
            "time_zone": TIME_ZONE,
            "utc_offset": _utc_offset_str(local_dt),
            "starts_at_utc": _starts_at_utc(row["local_date"], row["local_time"]),
            "on_sale_at": row["on_sale_at"],
            "is_moved": row["is_moved"],
            "last_change_type": row["last_change_type"],
            "last_change_reason_code": row["last_change_reason_code"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "superseded_versions": [n for n in numbers if n < row["current_version"]],
        }

    def _write_view(self, row: dict, version: dict) -> dict:
        view = self._perf_view(row)
        view["change_type"] = version["change_type"]
        view["reason_code"] = version["reason_code"]
        view["change_note"] = version["change_note"]
        view["moved_from"] = version["moved_from"]
        return view

    def _finish(self, data: dict, reference: str) -> dict:
        self._sync_runs(data)
        self.config = MainModel(**data)
        row = self.config.performances[reference].model_dump()
        version = self.config.versions["%s:%d" % (reference, row["current_version"])].model_dump()
        return self._write_view(row, version)

    def _run_dates(self, production_code: str):
        dates = [
            p.local_date
            for p in self.config.performances.values()
            if p.production_code == production_code and p.schedule_status != "cancelled"
        ]
        if not dates:
            return None, None
        return min(dates), max(dates)

    # ---------------- reads ----------------

    @tool
    def get_reference_data(self):
        """Return the closed catalogues and season constants the schedule of record accepts.

        Returns:
            dict: season (season_code, first_date, last_date, time_zone, dst_ends), the spaces array, and the
            arrays performance_types, schedule_statuses, on_sale_states, change_types, move_reason_codes,
            cancellation_reason_codes, correction_reason_codes, reinstatement_reason_codes and
            off_sale_reason_codes.
        """
        season = self.config.season
        return {
            "season": {
                "season_code": season.season_code,
                "first_date": season.first_date,
                "last_date": season.last_date,
                "time_zone": season.time_zone,
                "dst_ends": season.dst_ends,
            },
            "spaces": [self._space_row(self.config.spaces[code].model_dump()) for code in sorted(self.config.spaces)],
            "performance_types": list(PERFORMANCE_TYPES),
            "schedule_statuses": list(SCHEDULE_STATUSES),
            "on_sale_states": list(ON_SALE_STATES),
            "change_types": list(CHANGE_TYPES),
            "move_reason_codes": list(MOVE_REASON_CODES),
            "cancellation_reason_codes": list(CANCELLATION_REASON_CODES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "reinstatement_reason_codes": list(REINSTATEMENT_REASON_CODES),
            "off_sale_reason_codes": list(OFF_SALE_REASON_CODES),
        }

    def _space_row(self, row: dict) -> dict:
        return {
            "space_code": row["space_code"],
            "name": row["name"],
            "seat_capacity": row["seat_capacity"],
            "kind": row["kind"],
            "active": row["active"],
            "changeover_buffer_minutes": row["changeover_buffer_minutes"],
            "default_duration_minutes": row["default_duration_minutes"],
        }

    @tool
    def list_productions(self, season_code: Optional[str] = "SEASON-2026", status: Optional[str] = None):
        """List the season's productions with codes, titles and the run dates derived from their performances.

        Args:
            season_code: Season to list; defaults to SEASON-2026, the only season in the environment.
            status: Optional filter on production status; the valid value is active.

        Returns:
            dict: productions ordered by production_code, each with production_code, title, season_code,
            primary_space_code, run_first_date, run_last_date and status, plus total.
        """
        wanted = season_code if season_code is not None else SEASON_CODE
        if status is not None and status not in ("active", "inactive"):
            self._refuse("invalid_status", "status %r is not valid; accepted values are active, inactive." % status, "status")
        rows = []
        for code in sorted(self.config.productions):
            production = self.config.productions[code]
            if production.season_code != wanted:
                continue
            if status is not None and production.status != status:
                continue
            first_date, last_date = self._run_dates(code)
            rows.append(
                {
                    "production_code": production.production_code,
                    "title": production.title,
                    "season_code": production.season_code,
                    "primary_space_code": production.primary_space_code,
                    "run_first_date": first_date,
                    "run_last_date": last_date,
                    "status": production.status,
                }
            )
        return {"productions": rows, "total": len(rows)}

    @tool
    def list_spaces(self, active_only: bool = True):
        """List the reservable spaces with capacities, changeover buffers and default durations.

        Args:
            active_only: When true (the default) return only spaces that may still be scheduled.

        Returns:
            dict: spaces ordered by space_code, each with space_code, name, seat_capacity, kind, active,
            changeover_buffer_minutes and default_duration_minutes, plus total.
        """
        rows = []
        for code in sorted(self.config.spaces):
            space = self.config.spaces[code]
            if self._need_bool(active_only, "active_only") and not space.active:
                continue
            rows.append(self._space_row(space.model_dump()))
        return {"spaces": rows, "total": len(rows)}

    @tool
    def list_performances(
        self,
        production_code: Optional[str] = None,
        space_code: Optional[str] = None,
        from_date: Optional[str] = None,
        to_date: Optional[str] = None,
        schedule_status: Optional[str] = None,
        on_sale_state: Optional[str] = None,
        performance_type: Optional[str] = None,
        page: int = 1,
        page_size: int = 25,
    ):
        """Search performances, returning only each performance's current version fields.

        Args:
            production_code: Restrict to one production from list_productions.
            space_code: Restrict to one space, MAINSTAGE or STUDIO.
            from_date: Inclusive lower bound on the current local_date, YYYY-MM-DD.
            to_date: Inclusive upper bound on the current local_date, YYYY-MM-DD.
            schedule_status: Filter on current status: scheduled, moved or cancelled.
            on_sale_state: Filter on current on-sale state: not_on_sale, on_sale or sale_closed.
            performance_type: Filter on type: PREVIEW, PRESS, OPENING or REGULAR.
            page: 1-based page number; defaults to 1.
            page_size: Rows per page, 1-100; defaults to 25.

        Returns:
            dict: items ordered by local_date, local_time then performance_reference, each with the current
            date, time, space, status, on-sale state and current_version, plus page, page_size and total.
        """
        if from_date is not None:
            self._need_date(from_date, "from_date")
        if to_date is not None:
            self._need_date(to_date, "to_date")
        if schedule_status is not None and schedule_status not in SCHEDULE_STATUSES:
            self._refuse("invalid_schedule_status", "schedule_status %r is not valid; accepted values are %s." % (schedule_status, SCHEDULE_STATUSES), "schedule_status")
        if on_sale_state is not None and on_sale_state not in ON_SALE_STATES:
            self._refuse("invalid_on_sale_state", "on_sale_state %r is not valid; accepted values are %s." % (on_sale_state, ON_SALE_STATES), "on_sale_state")
        if performance_type is not None and performance_type not in PERFORMANCE_TYPES:
            self._refuse("invalid_performance_type", "performance_type %r is not valid; accepted values are %s." % (performance_type, PERFORMANCE_TYPES), "performance_type")
        if type(page) is not int or page < 1:
            self._refuse("invalid_page", "page must be an integer of at least 1.", "page")
        if type(page_size) is not int or not (1 <= page_size <= 100):
            self._refuse("invalid_page", "page_size must be an integer between 1 and 100.", "page_size")

        rows = []
        for row in self.config.performances.values():
            data = row.model_dump()
            if production_code is not None and data["production_code"] != production_code:
                continue
            if space_code is not None and data["space_code"] != space_code:
                continue
            if from_date is not None and data["local_date"] < from_date:
                continue
            if to_date is not None and data["local_date"] > to_date:
                continue
            if schedule_status is not None and data["schedule_status"] != schedule_status:
                continue
            if on_sale_state is not None and data["on_sale_state"] != on_sale_state:
                continue
            if performance_type is not None and data["performance_type"] != performance_type:
                continue
            rows.append(data)
        rows.sort(key=lambda r: (r["local_date"], r["local_time"], r["performance_reference"]))
        total = len(rows)
        start_index = (page - 1) * page_size
        items = []
        for row in rows[start_index:start_index + page_size]:
            items.append(
                {
                    "performance_reference": row["performance_reference"],
                    "production_code": row["production_code"],
                    "title": self._title(row["production_code"]),
                    "performance_type": row["performance_type"],
                    "space_code": row["space_code"],
                    "local_date": row["local_date"],
                    "local_time": row["local_time"],
                    "duration_minutes": row["duration_minutes"],
                    "end_time": row["end_time"],
                    "schedule_status": row["schedule_status"],
                    "on_sale_state": row["on_sale_state"],
                    "current_version": row["current_version"],
                    "is_moved": row["is_moved"],
                }
            )
        return {"items": items, "page": page, "page_size": page_size, "total": total}

    @tool
    def get_performance(self, performance_reference: str):
        """Read one performance's current schedule of record by its stable reference.

        Returns the current version's date, time, space and status only - never a superseded date as
        if current - so a listings editor or box office can re-read after a move.

        Args:
            performance_reference: Stable reference such as PRF-2026-0002, from list_performances or a write response.

        Returns:
            dict: performance_reference, production_code, title, current_version, schedule_status, on_sale_state,
            performance_type, space_code, space_name, local_date, local_time, duration_minutes, end_time, time_zone,
            utc_offset, starts_at_utc, on_sale_at, is_moved, last_change_type, last_change_reason_code, created_at,
            updated_at and superseded_versions.
        """
        row = self._perf(self.config.model_dump(), performance_reference)
        return self._perf_view(row)

    @tool
    def get_performance_version(self, performance_reference: str, version: int):
        """Read one frozen version of a performance in full, including the date that was sold.

        Args:
            performance_reference: Stable reference, from list_performances or a write response.
            version: Version number to read, 1-based; version 1 is the original scheduling snapshot.

        Returns:
            dict: the full snapshot for that version with date, time, space, statuses, change_type, reason_code,
            change_note, moved_from, created_at and superseded_by. Versions are never edited, so repeated reads match.
        """
        row = self._perf(self.config.model_dump(), performance_reference)
        if type(version) is not int:
            self._refuse("not_found", "version must be an integer between 1 and %d." % row["current_version"], "version")
        key = "%s:%d" % (performance_reference, version)
        snapshot = self.config.versions.get(key)
        if snapshot is None:
            self._refuse(
                "not_found",
                "Performance %s has no version %d; readable versions are 1..%d."
                % (performance_reference, version, row["current_version"]),
                "version",
            )
        data = snapshot.model_dump()
        day = _parse_date_exact(data["local_date"])
        local_dt = datetime.combine(day, _parse_time_exact(data["local_time"]))
        return {
            "performance_reference": data["performance_reference"],
            "version": data["version"],
            "production_code": data["production_code"],
            "title": self._title(data["production_code"]),
            "performance_type": data["performance_type"],
            "space_code": data["space_code"],
            "space_name": self._space_name(data["space_code"]),
            "local_date": data["local_date"],
            "local_time": data["local_time"],
            "duration_minutes": data["duration_minutes"],
            "end_time": data["end_time"],
            "time_zone": TIME_ZONE,
            "utc_offset": _utc_offset_str(local_dt),
            "starts_at_utc": _starts_at_utc(data["local_date"], data["local_time"]),
            "schedule_status": data["schedule_status"],
            "on_sale_state": data["on_sale_state"],
            "on_sale_at": data["on_sale_at"],
            "change_type": data["change_type"],
            "reason_code": data["reason_code"],
            "change_note": data["change_note"],
            "moved_from": data["moved_from"],
            "created_at": data["created_at"],
            "superseded_by": data["superseded_by"],
        }

    @tool
    def get_version_history(self, performance_reference: str, include_superseded: bool = True):
        """Return a performance's whole version chain newest-first, so no superseded date is ever lost.

        Args:
            performance_reference: Stable reference, from list_performances or a write response.
            include_superseded: true (the default) returns the full chain; false returns only the current version.

        Returns:
            dict: performance_reference, current_version and versions newest-first, each with version, change_type,
            reason_code, change_note, statuses, space, date, time, end_time, type, moved_from, created_at and
            superseded_by, plus total.
        """
        row = self._perf(self.config.model_dump(), performance_reference)
        numbers = self._version_numbers(performance_reference)
        if not self._need_bool(include_superseded, "include_superseded"):
            numbers = [row["current_version"]]
        entries = []
        for number in sorted(numbers, reverse=True):
            data = self.config.versions["%s:%d" % (performance_reference, number)].model_dump()
            entries.append(
                {
                    "version": data["version"],
                    "change_type": data["change_type"],
                    "reason_code": data["reason_code"],
                    "change_note": data["change_note"],
                    "schedule_status": data["schedule_status"],
                    "on_sale_state": data["on_sale_state"],
                    "performance_type": data["performance_type"],
                    "space_code": data["space_code"],
                    "local_date": data["local_date"],
                    "local_time": data["local_time"],
                    "duration_minutes": data["duration_minutes"],
                    "end_time": data["end_time"],
                    "moved_from": data["moved_from"],
                    "created_at": data["created_at"],
                    "superseded_by": data["superseded_by"],
                }
            )
        return {
            "performance_reference": performance_reference,
            "current_version": row["current_version"],
            "versions": entries,
            "total": len(entries),
        }

    @tool
    def check_space_availability(self, space_codes: List[str], window_start: str, window_end: str):
        """Report free/busy intervals for spaces over a half-open local window, without reserving anything.

        Each non-cancelled performance contributes a busy interval from its start minus the space's changeover
        buffer to its end plus that buffer, clipped to the window.

        Args:
            space_codes: Space codes to check, each MAINSTAGE or STUDIO; at least one.
            window_start: Inclusive window start as local date-time YYYY-MM-DDTHH:MM in America/New_York.
            window_end: Exclusive window end in the same form; must be after window_start.

        Returns:
            dict: window (window_start, window_end, time_zone, utc_offset), spaces each with space_code and busy
            intervals carrying performance_reference, production_code, local_date, local_time, end_time, busy_start,
            busy_end and schedule_status, plus a conflicts flag.
        """
        if not isinstance(space_codes, list) or not space_codes:
            self._refuse("unknown_space", "space_codes must list at least one of MAINSTAGE, STUDIO.", "space_codes")
        codes: List[str] = []
        for code in space_codes:
            if not isinstance(code, str) or code not in self.config.spaces:
                self._refuse(
                    "unknown_space",
                    "space_code %r is not a space; accepted values are %s."
                    % (code, sorted(self.config.spaces)),
                    "space_codes",
                )
            if code not in codes:
                codes.append(code)
        start = self._need_local_dt(window_start, "window_start")
        end = self._need_local_dt(window_end, "window_end")
        if end <= start:
            self._refuse("invalid_window", "window_end must be later than window_start.", "window_end")

        per_space = []
        any_busy = False
        for code in sorted(codes):
            buffer_minutes = self.config.spaces[code].changeover_buffer_minutes
            busy = []
            rows = sorted(
                self.config.performances.values(),
                key=lambda r: (r.local_date, r.local_time, r.performance_reference),
            )
            for row in rows:
                if row.space_code != code or row.schedule_status == "cancelled":
                    continue
                row_start = _row_start(row.model_dump())
                row_end = row_start + timedelta(minutes=row.duration_minutes)
                busy_start = row_start - timedelta(minutes=buffer_minutes)
                busy_end = row_end + timedelta(minutes=buffer_minutes)
                if busy_end <= start or busy_start >= end:
                    continue
                clipped_start = max(busy_start, start)
                clipped_end = min(busy_end, end)
                busy.append(
                    {
                        "performance_reference": row.performance_reference,
                        "production_code": row.production_code,
                        "local_date": row.local_date,
                        "local_time": row.local_time,
                        "end_time": row.end_time,
                        "busy_start": clipped_start.strftime("%Y-%m-%dT%H:%M"),
                        "busy_end": clipped_end.strftime("%Y-%m-%dT%H:%M"),
                        "schedule_status": row.schedule_status,
                    }
                )
            if busy:
                any_busy = True
            per_space.append({"space_code": code, "busy": busy})
        return {
            "window": {
                "window_start": start.strftime("%Y-%m-%dT%H:%M"),
                "window_end": end.strftime("%Y-%m-%dT%H:%M"),
                "time_zone": TIME_ZONE,
                "utc_offset": _utc_offset_str(start),
            },
            "spaces": per_space,
            "conflicts": any_busy,
        }

    # ---------------- lifecycle writes ----------------

    def _reason(self, code, catalogue: List[str], field: str = "reason_code") -> str:
        if code not in catalogue:
            self._refuse(
                "invalid_reason_code",
                "%s %r is not valid here; accepted values are %s." % (field, code, catalogue),
                field,
            )
        return code

    def _optional_note(self, note, field: str = "change_note"):
        if note is None:
            return None
        if not isinstance(note, str):
            self._refuse("invalid_change_note", "%s must be a string when supplied." % field, field)
        return note

    @tool
    def schedule_performance(
        self,
        production_code: str,
        space_code: str,
        local_date: str,
        local_time: str,
        performance_type: str,
        duration_minutes: Optional[int] = None,
        on_sale_at: Optional[str] = None,
    ):
        """Schedule a dated performance in a space under a season production and allocate its reference.

        The local date must fall inside the season window and not already have elapsed. The interval
        [start, start + duration) must clear other non-cancelled performances in the space (including the
        space's changeover buffer) and every other non-cancelled performance of the same production.

        Args:
            production_code: Owning production from list_productions, e.g. PROD-MAIN-2026.
            space_code: Space from list_spaces: MAINSTAGE or STUDIO.
            local_date: Performance date YYYY-MM-DD, America/New_York, inside the season window.
            local_time: Curtain time HH:MM, 24-hour local wall clock.
            performance_type: PREVIEW, PRESS, OPENING or REGULAR.
            duration_minutes: Running time 1-600; defaults to the space's default_duration_minutes.
            on_sale_at: Optional local date-time YYYY-MM-DDTHH:MM when the sale opens or is planned to open;
                a future value is stored without opening the sale.

        Returns:
            dict: the new performance_reference at current_version 1 with schedule_status scheduled, the
            resulting on_sale_state, local date and time, end_time, utc_offset and change_type scheduled.
        """
        data = self.config.model_dump()
        self._require_production(data, production_code)
        space = self._require_space(data, space_code)
        self._require_type(performance_type)
        day = self._need_date(local_date, "local_date")
        clock = self._need_time(local_time, "local_time")
        if duration_minutes is None:
            duration = space["default_duration_minutes"]
        elif type(duration_minutes) is not int or not (1 <= duration_minutes <= 600):
            self._refuse("invalid_duration", "duration_minutes must be an integer between 1 and 600.", "duration_minutes")
        else:
            duration = duration_minutes
        self._require_season(day, "local_date")
        start = datetime.combine(day, clock)
        self._require_future(start, "local_date")
        sale_at = None
        if on_sale_at is not None:
            sale_dt = self._need_local_dt(on_sale_at, "on_sale_at")
            self._require_season(sale_dt.date(), "on_sale_at")
            sale_at = sale_dt.strftime("%Y-%m-%dT%H:%M")
        self._check_conflicts(data, production_code, space_code, start, duration, None)
        reference = self._alloc_reference(data)
        now = self._now_iso()
        on_sale_state = "not_on_sale"
        if sale_at is not None and _parse_local_dt(sale_at) <= self._local_now():
            on_sale_state = "on_sale"
        row = {
            "performance_reference": reference,
            "production_code": production_code,
            "current_version": 1,
            "schedule_status": "scheduled",
            "on_sale_state": on_sale_state,
            "performance_type": performance_type,
            "space_code": space_code,
            "local_date": local_date,
            "local_time": local_time,
            "duration_minutes": duration,
            "end_time": _end_time(local_time, duration),
            "on_sale_at": sale_at,
            "is_moved": False,
            "last_change_type": "scheduled",
            "last_change_reason_code": None,
            "created_at": now,
            "updated_at": now,
        }
        data["performances"][reference] = row
        data["versions"]["%s:1" % reference] = self._version_row(
            row, 1, "scheduled", None, None, None, now
        )
        return self._finish(data, reference)

    @tool
    def put_performance_on_sale(
        self,
        performance_reference: str,
        expected_version: int,
        on_sale_at: Optional[str] = None,
    ):
        """Open a scheduled performance for sale, keeping its date, time, space and schedule status.

        Refused on a cancelled performance or one already on sale. The sale opening must not be later
        than the performance's own start.

        Args:
            performance_reference: Performance to open for sale, from list_performances or a write response.
            expected_version: current_version the caller last read; a stale value is refused.
            on_sale_at: Local date-time YYYY-MM-DDTHH:MM the sale opens; defaults to the current local time.

        Returns:
            dict: the resulting current record with on_sale_state on_sale, on_sale_at, the new current_version,
            change_type put_on_sale and updated_at.
        """
        data = self.config.model_dump()
        row = self._perf(data, performance_reference)
        self._need_version(expected_version, row["current_version"])
        if row["schedule_status"] == "cancelled":
            self._refuse(
                "performance_cancelled",
                "Performance %s is cancelled; reinstate it before opening a sale." % performance_reference,
                "performance_reference",
            )
        if row["on_sale_state"] == "on_sale":
            self._refuse(
                "already_on_sale",
                "Performance %s is already on sale at version %d."
                % (performance_reference, row["current_version"]),
                "performance_reference",
            )
        if on_sale_at is None:
            sale = self._local_now().strftime("%Y-%m-%dT%H:%M")
        else:
            sale = self._need_local_dt(on_sale_at, "on_sale_at").strftime("%Y-%m-%dT%H:%M")
        if _parse_local_dt(sale) > _row_start(row):
            self._refuse(
                "on_sale_after_performance",
                "on_sale_at %s is later than the performance start %s %s."
                % (sale, row["local_date"], row["local_time"]),
                "on_sale_at",
            )
        row["on_sale_state"] = "on_sale"
        row["on_sale_at"] = sale
        data["performances"][performance_reference] = row
        self._append_version(
            data, data["performances"][performance_reference], "put_on_sale", None, None, None, self._now_iso()
        )
        return self._finish(data, performance_reference)

    @tool
    def take_performance_off_sale(
        self,
        performance_reference: str,
        expected_version: int,
        reason_code: str,
        change_note: Optional[str] = None,
    ):
        """Close a performance's public sale without changing its date, time, space or schedule status.

        Args:
            performance_reference: Performance to close the sale for.
            expected_version: current_version the caller last read; a stale value is refused.
            reason_code: Off-sale reason: sale_window_closed, capacity_hold, pricing_review or other.
            change_note: Optional free-text explanation stored on the appended version.

        Returns:
            dict: the resulting current record with on_sale_state sale_closed, the new current_version,
            change_type taken_off_sale, the stored reason_code and updated_at.
        """
        data = self.config.model_dump()
        row = self._perf(data, performance_reference)
        self._need_version(expected_version, row["current_version"])
        if row["schedule_status"] == "cancelled":
            self._refuse(
                "performance_cancelled",
                "Performance %s is cancelled; its sale is already closed." % performance_reference,
                "performance_reference",
            )
        if row["on_sale_state"] == "sale_closed":
            self._refuse(
                "already_off_sale",
                "Performance %s is already off sale at version %d."
                % (performance_reference, row["current_version"]),
                "performance_reference",
            )
        self._reason(reason_code, OFF_SALE_REASON_CODES)
        note = self._optional_note(change_note)
        row["on_sale_state"] = "sale_closed"
        data["performances"][performance_reference] = row
        self._append_version(
            data,
            data["performances"][performance_reference],
            "taken_off_sale",
            reason_code,
            note,
            None,
            self._now_iso(),
        )
        return self._finish(data, performance_reference)

    @tool
    def move_performance(
        self,
        performance_reference: str,
        expected_version: int,
        reason_code: str,
        change_note: str,
        new_local_date: Optional[str] = None,
        new_local_time: Optional[str] = None,
        new_space_code: Optional[str] = None,
        close_sale: bool = False,
    ):
        """Issue a new version of a performance with a revised date, time or space and a stated reason.

        The superseded version keeps the date that was sold, so the box office can still find the orders on
        this reference and the listings editor can publish a superseding entry. A cancelled performance must
        be reinstated first.

        Args:
            performance_reference: Performance to move, from list_performances or a write response.
            expected_version: current_version the caller last read; a stale value is refused.
            reason_code: Move reason: artist_illness, company_conflict, venue_conflict, technical_delay,
                weather_emergency, ticketing_demand or other.
            change_note: Required explanation of the rescheduling decision.
            new_local_date: Revised local date YYYY-MM-DD inside the season window; omit to keep the current date.
            new_local_time: Revised local time HH:MM; omit to keep the current time.
            new_space_code: Revised space MAINSTAGE or STUDIO; omit to keep the current space.
            close_sale: When true the move also closes the sale; default false keeps the existing on-sale state
                so existing orders can be exchanged.

        Returns:
            dict: the resulting current record with schedule_status moved, is_moved true, moved_from holding the
            preceding date, time and space, the new current_version, change_type moved, reason_code and change_note.
        """
        data = self.config.model_dump()
        row = self._perf(data, performance_reference)
        self._need_version(expected_version, row["current_version"])
        if row["schedule_status"] == "cancelled":
            self._refuse(
                "performance_cancelled",
                "Performance %s is cancelled; reinstate it before moving it." % performance_reference,
                "performance_reference",
            )
        self._reason(reason_code, MOVE_REASON_CODES)
        note = self._need_note(change_note)
        self._need_bool(close_sale, "close_sale")
        new_date = row["local_date"]
        if new_local_date is not None:
            new_date = self._need_date(new_local_date, "new_local_date").isoformat()
        new_time = row["local_time"]
        if new_local_time is not None:
            new_time = self._need_time(new_local_time, "new_local_time").strftime("%H:%M")
        new_space = row["space_code"]
        if new_space_code is not None:
            self._require_space(data, new_space_code)
            new_space = new_space_code
        if (new_date, new_time, new_space) == (row["local_date"], row["local_time"], row["space_code"]):
            self._refuse(
                "nothing_to_move",
                "The supplied date, time and space match the current version; a move must change at least one of them.",
                "new_local_date",
            )
        day = _parse_date_exact(new_date)
        self._require_season(day, "new_local_date")
        start = datetime.combine(day, _parse_time_exact(new_time))
        self._require_future(start, "new_local_date")
        self._check_conflicts(data, row["production_code"], new_space, start, row["duration_minutes"], performance_reference)
        moved_from = {
            "local_date": row["local_date"],
            "local_time": row["local_time"],
            "space_code": row["space_code"],
        }
        row["local_date"] = new_date
        row["local_time"] = new_time
        row["space_code"] = new_space
        row["end_time"] = _end_time(new_time, row["duration_minutes"])
        row["schedule_status"] = "moved"
        row["is_moved"] = True
        if close_sale:
            row["on_sale_state"] = "sale_closed"
        data["performances"][performance_reference] = row
        self._append_version(
            data, data["performances"][performance_reference], "moved", reason_code, note, moved_from, self._now_iso()
        )
        return self._finish(data, performance_reference)

    @tool
    def cancel_performance(
        self,
        performance_reference: str,
        expected_version: int,
        reason_code: str,
        change_note: str,
    ):
        """Cancel a performance with a catalogue reason and note, keeping its date visible on the reference.

        The cancellation closes the sale and is terminal for selling until reinstate_performance appends a
        reinstatement version; the reference is never deleted or reused. Downstream this is what leaves
        ticket holders nothing to exchange against.

        Args:
            performance_reference: Performance to cancel, from list_performances or a write response.
            expected_version: current_version the caller last read; a stale value is refused.
            reason_code: Cancellation reason: production_cancelled, artist_withdrawal, venue_unavailable,
                force_majeure, scheduled_in_error or other.
            change_note: Required explanation stored on the appended version.

        Returns:
            dict: the resulting current record with schedule_status cancelled, on_sale_state sale_closed, the
            unchanged local date, time and space, the new current_version, change_type cancelled and reason_code.
        """
        data = self.config.model_dump()
        row = self._perf(data, performance_reference)
        self._need_version(expected_version, row["current_version"])
        if row["schedule_status"] == "cancelled":
            self._refuse(
                "already_cancelled",
                "Performance %s is already cancelled at version %d."
                % (performance_reference, row["current_version"]),
                "performance_reference",
            )
        self._reason(reason_code, CANCELLATION_REASON_CODES)
        note = self._need_note(change_note)
        row["schedule_status"] = "cancelled"
        row["on_sale_state"] = "sale_closed"
        data["performances"][performance_reference] = row
        self._append_version(
            data, data["performances"][performance_reference], "cancelled", reason_code, note, None, self._now_iso()
        )
        return self._finish(data, performance_reference)

    @tool
    def reinstate_performance(
        self,
        performance_reference: str,
        expected_version: int,
        reason_code: str,
        change_note: str,
    ):
        """Recover a cancelled performance by appending a reinstatement version.

        The schedule status and on-sale state held immediately before the cancellation are restored, and the
        restored interval is re-checked against the space and the production so a slot taken meanwhile is not
        double-booked. The cancellation version stays readable.

        Args:
            performance_reference: Cancelled performance to reinstate.
            expected_version: current_version the caller last read, i.e. the cancellation version.
            reason_code: Reinstatement reason: cancellation_in_error or dispute_resolved.
            change_note: Required explanation stored on the appended version.

        Returns:
            dict: the resulting current record with the restored schedule_status and on_sale_state, the new
            current_version, change_type reinstated, reason_code and updated_at.
        """
        data = self.config.model_dump()
        row = self._perf(data, performance_reference)
        self._need_version(expected_version, row["current_version"])
        if row["schedule_status"] != "cancelled":
            self._refuse(
                "not_cancelled",
                "Performance %s is not cancelled (current status %s); only a cancelled performance can be reinstated."
                % (performance_reference, row["schedule_status"]),
                "performance_reference",
            )
        self._reason(reason_code, REINSTATEMENT_REASON_CODES)
        note = self._need_note(change_note)
        previous_number = row["current_version"] - 1
        previous = data["versions"].get("%s:%d" % (performance_reference, previous_number))
        if previous is None:
            self._refuse(
                "not_cancelled",
                "Performance %s has no pre-cancellation version to restore." % performance_reference,
                "performance_reference",
            )
        day = _parse_date_exact(row["local_date"])
        self._require_season(day, "local_date")
        start = _row_start(row)
        self._check_conflicts(
            data, row["production_code"], row["space_code"], start, row["duration_minutes"], performance_reference
        )
        row["schedule_status"] = previous["schedule_status"]
        row["on_sale_state"] = previous["on_sale_state"]
        row["is_moved"] = row["schedule_status"] == "moved"
        data["performances"][performance_reference] = row
        self._append_version(
            data, data["performances"][performance_reference], "reinstated", reason_code, note, None, self._now_iso()
        )
        return self._finish(data, performance_reference)

    @tool
    def correct_performance(
        self,
        performance_reference: str,
        expected_version: int,
        correction_reason_code: str,
        change_note: str,
        production_code: Optional[str] = None,
        space_code: Optional[str] = None,
        performance_type: Optional[str] = None,
        local_date: Optional[str] = None,
        local_time: Optional[str] = None,
        duration_minutes: Optional[int] = None,
        on_sale_at: Optional[str] = None,
    ):
        """Repair a transcription mistake by appending a corrected version without making it a reschedule.

        The current schedule status and on-sale state are preserved, so a corrected date does not become a
        move. A correction is refused when the current version came from a move or a cancellation - state
        those as a move, or reinstate a cancelled performance instead. Peers holding the reference must
        re-read the current version afterwards.

        Args:
            performance_reference: Performance to correct.
            expected_version: current_version the caller last read; a stale value is refused.
            correction_reason_code: Correction reason: wrong_date_keyed, wrong_time_keyed, wrong_space_keyed,
                wrong_production_keyed, wrong_type_keyed or other.
            change_note: Required explanation of the transcription error and its repair.
            production_code: Corrected owning production code; omit to keep the current production.
            space_code: Corrected space MAINSTAGE or STUDIO; omit to keep the current space.
            performance_type: Corrected type PREVIEW, PRESS, OPENING or REGULAR; omit to keep the current type.
            local_date: Corrected local date YYYY-MM-DD; omit to keep the current date.
            local_time: Corrected local curtain time HH:MM; omit to keep the current time.
            duration_minutes: Corrected running time 1-600; omit to keep the current duration.
            on_sale_at: Corrected local sale-opening date-time YYYY-MM-DDTHH:MM; omit to keep the current value.

        Returns:
            dict: the resulting current record with the new current_version, change_type corrected, reason_code,
            change_note and peers_must_reread_current_version true.
        """
        data = self.config.model_dump()
        row = self._perf(data, performance_reference)
        self._need_version(expected_version, row["current_version"])
        if row["last_change_type"] in ("moved", "cancelled"):
            self._refuse(
                "use_move_or_reinstate",
                "The current version came from a %s; state the change as a move, or reinstate a cancelled performance instead."
                % row["last_change_type"],
                "performance_reference",
            )
        self._reason(correction_reason_code, CORRECTION_REASON_CODES, "correction_reason_code")
        note = self._need_note(change_note)
        new_prod = row["production_code"]
        if production_code is not None:
            self._require_production(data, production_code)
            new_prod = production_code
        new_space = row["space_code"]
        if space_code is not None:
            self._require_space(data, space_code)
            new_space = space_code
        new_type = row["performance_type"]
        if performance_type is not None:
            self._require_type(performance_type)
            new_type = performance_type
        new_date = row["local_date"]
        if local_date is not None:
            new_date = self._need_date(local_date, "local_date").isoformat()
        new_time = row["local_time"]
        if local_time is not None:
            new_time = self._need_time(local_time, "local_time").strftime("%H:%M")
        new_duration = row["duration_minutes"]
        if duration_minutes is not None:
            if type(duration_minutes) is not int or not (1 <= duration_minutes <= 600):
                self._refuse("invalid_duration", "duration_minutes must be an integer between 1 and 600.", "duration_minutes")
            new_duration = duration_minutes
        new_sale_at = row["on_sale_at"]
        if on_sale_at is not None:
            new_sale_at = self._need_local_dt(on_sale_at, "on_sale_at").strftime("%Y-%m-%dT%H:%M")
        if (new_prod, new_space, new_type, new_date, new_time, new_duration, new_sale_at) == (
            row["production_code"],
            row["space_code"],
            row["performance_type"],
            row["local_date"],
            row["local_time"],
            row["duration_minutes"],
            row["on_sale_at"],
        ):
            self._refuse(
                "nothing_to_correct",
                "No supplied field differs from the current version; a correction must change at least one value.",
                "change_note",
            )
        day = _parse_date_exact(new_date)
        self._require_season(day, "local_date")
        start = datetime.combine(day, _parse_time_exact(new_time))
        if (new_date, new_time) != (row["local_date"], row["local_time"]):
            self._require_future(start, "local_date")
        self._check_conflicts(data, new_prod, new_space, start, new_duration, performance_reference)
        row["production_code"] = new_prod
        row["space_code"] = new_space
        row["performance_type"] = new_type
        row["local_date"] = new_date
        row["local_time"] = new_time
        row["duration_minutes"] = new_duration
        row["end_time"] = _end_time(new_time, new_duration)
        row["on_sale_at"] = new_sale_at
        data["performances"][performance_reference] = row
        self._append_version(
            data, data["performances"][performance_reference], "corrected", correction_reason_code, note, None, self._now_iso()
        )
        result = self._finish(data, performance_reference)
        result["peers_must_reread_current_version"] = True
        return result

    def _need_bool(self, value, field: str) -> bool:
        if not isinstance(value, bool):
            self._refuse("invalid_flag", "%s must be a JSON boolean." % field, field)
        return value


def _envelope(func):
    """Turn a domain refusal into the native error envelope instead of an exception."""

    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except _Refusal as refusal:
            return refusal.payload()

    return functools.wraps(func)(wrapper)


for _tool_name, _tool_value in list(vars(StageCalendar).items()):
    if _tool_name.startswith("_") or not callable(_tool_value):
        continue
    setattr(StageCalendar, _tool_name, _envelope(_tool_value))


del _tool_name, _tool_value


TOOL_CLASS = StageCalendar
