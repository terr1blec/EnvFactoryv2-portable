"""RunnerLog: Priya's own training log for the Elmridge Running Club."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/New_York")
SIGNED_IN_MEMBER = "MRC-0117"

WORKOUT_TYPES: Dict[str, bool] = {
    "easy_run": True,
    "long_run": True,
    "interval_session": True,
    "tempo_run": True,
    "recovery_run": True,
    "race": True,
    "cross_training": False,
    "other": False,
}

WORKOUT_TYPE_LABELS: Dict[str, str] = {
    "easy_run": "Easy run",
    "long_run": "Long run",
    "interval_session": "Interval session",
    "tempo_run": "Tempo run",
    "recovery_run": "Recovery run",
    "race": "Race",
    "cross_training": "Cross-training",
    "other": "Other",
}

MEAL_TYPES: Dict[str, int] = {
    "breakfast": 1,
    "morning_snack": 2,
    "lunch": 3,
    "afternoon_snack": 4,
    "dinner": 5,
    "anytime": 6,
}

VOID_REASON_CODES: List[str] = [
    "entered_in_error",
    "duplicate_entry",
    "activity_not_completed",
    "wrong_date",
    "device_error",
    "other",
]

CORRECTION_REASON_CODES: Dict[str, List[str]] = {
    "workout": [
        "wrong_distance",
        "wrong_duration",
        "wrong_effort",
        "wrong_date_or_time",
        "wrong_type",
        "other",
    ],
    "nutrition": [
        "wrong_meal",
        "wrong_description",
        "wrong_calories",
        "wrong_date",
        "other",
    ],
    "measurement": [
        "wrong_weight",
        "wrong_body_fat",
        "wrong_date_or_time",
        "other",
    ],
}

EFFORT_ANCHORS: List[Dict[str, str]] = [
    {"perceived_effort": 1, "anchor": "very light"},
    {"perceived_effort": 3, "anchor": "moderate"},
    {"perceived_effort": 5, "anchor": "strong"},
    {"perceived_effort": 7, "anchor": "very strong"},
    {"perceived_effort": 9, "anchor": "near maximal"},
    {"perceived_effort": 10, "anchor": "maximal"},
]


class EntryRevision(BaseModel):
    revision: int = Field(description="Revision number this row produced (2, 3, ...).")
    changed_at: str = Field(description="UTC instant of the change.")
    changed_by_member_reference: str = Field(description="Member reference of the actor.")
    reason_code: str = Field(description="Coded reason for the change.")
    reason_note: Optional[str] = Field(default=None, description="Free-text reason note.")
    previous_values: Dict[str, Optional[str]] = Field(
        default_factory=dict, description="Only the fields that changed, prior values."
    )
    new_values: Dict[str, Optional[str]] = Field(
        default_factory=dict, description="Only the fields that changed, new values."
    )


class EntryEvent(BaseModel):
    event_id: str = Field(description="Stable local event identifier.")
    entry_kind: Literal["workout", "nutrition", "measurement"] = Field(
        description="Kind of entry the event concerns."
    )
    entry_id: str = Field(description="Identifier of the entry.")
    event_type: Literal["recorded", "corrected", "voided", "restored"] = Field(
        description="What happened to the entry."
    )
    occurred_at: str = Field(description="UTC instant of the event.")
    actor_member_reference: str = Field(description="Member reference of the actor.")
    reason_code: Optional[str] = Field(default=None, description="Coded reason.")
    note: Optional[str] = Field(default=None, description="Free-text note.")
    changed_fields: List[str] = Field(
        default_factory=list, description="Fields changed by the event."
    )
    prior_values: Dict[str, Optional[str]] = Field(
        default_factory=dict, description="Prior values of changed fields."
    )
    new_values: Dict[str, Optional[str]] = Field(
        default_factory=dict, description="New values of changed fields."
    )


class WorkoutEntry(BaseModel):
    workout_entry_id: str = Field(description="Stable local workout entry identifier.")
    member_reference: str = Field(description="Owner member reference.")
    workout_date: str = Field(description="Local workout date, YYYY-MM-DD.")
    start_local_time: Optional[str] = Field(
        default=None, description="Optional local start time, HH:MM."
    )
    workout_type: Literal[
        "easy_run",
        "long_run",
        "interval_session",
        "tempo_run",
        "recovery_run",
        "race",
        "cross_training",
        "other",
    ] = Field(description="Workout type catalog code.")
    distance_km: Optional[float] = Field(
        default=None, ge=0, description="Distance in kilometres, when applicable."
    )
    duration_minutes: float = Field(gt=0, description="Duration in minutes.")
    perceived_effort: int = Field(ge=1, le=10, description="Borg CR-10 perceived effort, 1-10.")
    note: Optional[str] = Field(default=None, description="Free-text note.")
    status: Literal["active", "voided"] = Field(description="Lifecycle status.")
    revision: int = Field(ge=1, description="Current revision number.")
    recorded_at: str = Field(description="UTC instant the entry was recorded.")
    updated_at: str = Field(description="UTC instant of the last change.")
    revisions: List[EntryRevision] = Field(
        default_factory=list, description="Append-only revision chain."
    )


class NutritionEntry(BaseModel):
    nutrition_entry_id: str = Field(description="Stable local nutrition entry identifier.")
    member_reference: str = Field(description="Owner member reference.")
    entry_date: str = Field(description="Local nutrition date, YYYY-MM-DD.")
    meal_type: Literal[
        "breakfast",
        "morning_snack",
        "lunch",
        "afternoon_snack",
        "dinner",
        "anytime",
    ] = Field(description="Meal type catalog code.")
    logged_local_time: Optional[str] = Field(
        default=None, description="Optional local logged time, HH:MM."
    )
    description: str = Field(description="Free-text description of what was eaten.")
    calories_kcal: Optional[int] = Field(
        default=None, ge=0, description="Energy in kilocalories."
    )
    note: Optional[str] = Field(default=None, description="Free-text note.")
    status: Literal["active", "voided"] = Field(description="Lifecycle status.")
    revision: int = Field(ge=1, description="Current revision number.")
    recorded_at: str = Field(description="UTC instant the entry was recorded.")
    updated_at: str = Field(description="UTC instant of the last change.")
    revisions: List[EntryRevision] = Field(
        default_factory=list, description="Append-only revision chain."
    )


class BodyMeasurement(BaseModel):
    measurement_id: str = Field(description="Stable local measurement identifier.")
    member_reference: str = Field(description="Owner member reference.")
    measured_on: str = Field(description="Local measurement date, YYYY-MM-DD.")
    measured_local_time: Optional[str] = Field(
        default=None, description="Optional local measurement time, HH:MM."
    )
    body_mass_kg: float = Field(gt=0, description="Body mass in kilograms.")
    body_fat_percent: Optional[float] = Field(
        default=None, ge=0, le=70, description="Body fat percentage, 0-70."
    )
    note: Optional[str] = Field(default=None, description="Free-text note.")
    status: Literal["active", "voided"] = Field(description="Lifecycle status.")
    revision: int = Field(ge=1, description="Current revision number.")
    recorded_at: str = Field(description="UTC instant the entry was recorded.")
    updated_at: str = Field(description="UTC instant of the last change.")
    revisions: List[EntryRevision] = Field(
        default_factory=list, description="Append-only revision chain."
    )


class RunnerProfile(BaseModel):
    member_reference: str = Field(description="Peer-issued member reference.")
    display_name: str = Field(description="Runner display name.")
    distance_unit: Literal["km"] = Field(default="km", description="Distance unit.")
    duration_unit: Literal["minutes"] = Field(
        default="minutes", description="Duration unit."
    )
    pace_unit: Literal["min_per_km"] = Field(default="min_per_km", description="Pace unit.")
    mass_unit: Literal["kg"] = Field(default="kg", description="Body mass unit.")
    energy_unit: Literal["kcal"] = Field(default="kcal", description="Energy unit.")
    time_zone: Literal["America/New_York"] = Field(
        default="America/New_York", description="Display time zone."
    )


_WORKOUT_FIXTURES: List[dict] = [
    {
        "workout_entry_id": "WRK-0001",
        "workout_date": "2026-06-26",
        "start_local_time": "07:10",
        "workout_type": "easy_run",
        "distance_km": 5.0,
        "duration_minutes": 32.0,
        "perceived_effort": 4,
        "note": "Easy shakeout before work",
        "recorded_at": "2026-06-26T11:30:00+00:00",
    },
    {
        "workout_entry_id": "WRK-0002",
        "workout_date": "2026-06-29",
        "start_local_time": "08:00",
        "workout_type": "long_run",
        "distance_km": 12.0,
        "duration_minutes": 76.0,
        "perceived_effort": 6,
        "note": "River loop, humid morning",
        "recorded_at": "2026-06-29T12:45:00+00:00",
    },
    {
        "workout_entry_id": "WRK-0003",
        "workout_date": "2026-07-01",
        "start_local_time": "07:05",
        "workout_type": "easy_run",
        "distance_km": 6.0,
        "duration_minutes": 38.0,
        "perceived_effort": 4,
        "note": "Elmridge greenway, cool start",
        "recorded_at": "2026-07-01T11:20:00+00:00",
    },
    {
        "workout_entry_id": "WRK-0004",
        "workout_date": "2026-07-05",
        "start_local_time": "08:15",
        "workout_type": "long_run",
        "distance_km": 14.0,
        "duration_minutes": 88.0,
        "perceived_effort": 6,
        "note": "Harvest 10K course preview",
        "recorded_at": "2026-07-05T13:00:00+00:00",
    },
    {
        "workout_entry_id": "WRK-0005",
        "workout_date": "2026-07-08",
        "start_local_time": "06:50",
        "workout_type": "tempo_run",
        "distance_km": 8.0,
        "duration_minutes": 44.0,
        "perceived_effort": 7,
        "note": "Tempo blocks on the rail trail",
        "recorded_at": "2026-07-08T11:00:00+00:00",
    },
    {
        "workout_entry_id": "WRK-0006",
        "workout_date": "2026-07-12",
        "start_local_time": "08:30",
        "workout_type": "long_run",
        "distance_km": 16.0,
        "duration_minutes": 100.0,
        "perceived_effort": 7,
        "note": "Long run, last 3 km uphill",
        "recorded_at": "2026-07-12T13:10:00+00:00",
    },
    {
        "workout_entry_id": "WRK-0007",
        "workout_date": "2026-07-15",
        "start_local_time": "18:40",
        "workout_type": "interval_session",
        "distance_km": 8.0,
        "duration_minutes": 46.0,
        "perceived_effort": 8,
        "note": "6x400 m on the track, windy",
        "recorded_at": "2026-07-15T23:00:00+00:00",
    },
    {
        "workout_entry_id": "WRK-0008",
        "workout_date": "2026-07-19",
        "start_local_time": "07:00",
        "workout_type": "easy_run",
        "distance_km": 7.0,
        "duration_minutes": 42.0,
        "perceived_effort": 5,
        "note": "Easy along the Elmridge greenway",
        "recorded_at": "2026-07-19T11:15:00+00:00",
    },
]

_NUTRITION_FIXTURES: List[dict] = [
    {
        "nutrition_entry_id": "NUT-0001",
        "entry_date": "2026-07-12",
        "meal_type": "breakfast",
        "logged_local_time": "08:00",
        "description": "Porridge with berries and honey",
        "calories_kcal": 340,
        "note": "Before the long run",
        "recorded_at": "2026-07-12T12:10:00+00:00",
    },
    {
        "nutrition_entry_id": "NUT-0002",
        "entry_date": "2026-07-15",
        "meal_type": "lunch",
        "logged_local_time": "13:05",
        "description": "Chicken salad wrap",
        "calories_kcal": 520,
        "note": None,
        "recorded_at": "2026-07-15T17:20:00+00:00",
    },
    {
        "nutrition_entry_id": "NUT-0003",
        "entry_date": "2026-07-19",
        "meal_type": "dinner",
        "logged_local_time": "19:20",
        "description": "Pasta with tomato sauce and parmesan",
        "calories_kcal": 640,
        "note": "Refuelling after the easy run",
        "recorded_at": "2026-07-19T23:40:00+00:00",
    },
]

_MEASUREMENT_FIXTURES: List[dict] = [
    {
        "measurement_id": "MSR-0001",
        "measured_on": "2026-07-06",
        "measured_local_time": "07:15",
        "body_mass_kg": 61.9,
        "body_fat_percent": None,
        "note": "Morning weigh-in",
        "recorded_at": "2026-07-06T11:20:00+00:00",
    },
    {
        "measurement_id": "MSR-0002",
        "measured_on": "2026-07-13",
        "measured_local_time": "07:10",
        "body_mass_kg": 61.4,
        "body_fat_percent": 22.5,
        "note": "Morning weigh-in",
        "recorded_at": "2026-07-13T11:15:00+00:00",
    },
]


def _fixture_workouts() -> Dict[str, WorkoutEntry]:
    rows: Dict[str, WorkoutEntry] = {}
    for row in _WORKOUT_FIXTURES:
        entry = WorkoutEntry(
            member_reference=SIGNED_IN_MEMBER,
            status="active",
            revision=1,
            updated_at=row["recorded_at"],
            revisions=[],
            **row,
        )
        rows[entry.workout_entry_id] = entry
    return rows


def _fixture_nutrition() -> Dict[str, NutritionEntry]:
    rows: Dict[str, NutritionEntry] = {}
    for row in _NUTRITION_FIXTURES:
        entry = NutritionEntry(
            member_reference=SIGNED_IN_MEMBER,
            status="active",
            revision=1,
            updated_at=row["recorded_at"],
            revisions=[],
            **row,
        )
        rows[entry.nutrition_entry_id] = entry
    return rows


def _fixture_measurements() -> Dict[str, BodyMeasurement]:
    rows: Dict[str, BodyMeasurement] = {}
    for row in _MEASUREMENT_FIXTURES:
        entry = BodyMeasurement(
            member_reference=SIGNED_IN_MEMBER,
            status="active",
            revision=1,
            updated_at=row["recorded_at"],
            revisions=[],
            **row,
        )
        rows[entry.measurement_id] = entry
    return rows


def _fixture_events() -> Dict[str, EntryEvent]:
    rows: Dict[str, EntryEvent] = {}
    seq = 0
    for kind, fixtures, id_field in (
        ("workout", _WORKOUT_FIXTURES, "workout_entry_id"),
        ("nutrition", _NUTRITION_FIXTURES, "nutrition_entry_id"),
        ("measurement", _MEASUREMENT_FIXTURES, "measurement_id"),
    ):
        for row in fixtures:
            seq += 1
            event_id = f"EVT-{seq:05d}"
            rows[event_id] = EntryEvent(
                event_id=event_id,
                entry_kind=kind,
                entry_id=row[id_field],
                event_type="recorded",
                occurred_at=row["recorded_at"],
                actor_member_reference=SIGNED_IN_MEMBER,
                reason_code=None,
                note=None,
                changed_fields=[],
                prior_values={},
                new_values={},
            )
    return rows


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00", description="Current UTC instant."
    )
    profile: RunnerProfile = Field(
        default_factory=lambda: RunnerProfile(
            member_reference=SIGNED_IN_MEMBER, display_name="Priya Raman"
        ),
        description="The signed-in runner's identity stub.",
    )
    workout_seq: int = Field(default=len(_WORKOUT_FIXTURES), description="Workout entry ID counter.")
    nutrition_seq: int = Field(default=len(_NUTRITION_FIXTURES), description="Nutrition entry ID counter.")
    measurement_seq: int = Field(default=len(_MEASUREMENT_FIXTURES), description="Measurement ID counter.")
    event_seq: int = Field(
        default=len(_WORKOUT_FIXTURES) + len(_NUTRITION_FIXTURES) + len(_MEASUREMENT_FIXTURES),
        description="Entry event ID counter.",
    )
    workout_entries: Dict[str, WorkoutEntry] = Field(
        default_factory=_fixture_workouts, description="Workout entries keyed by id."
    )
    nutrition_entries: Dict[str, NutritionEntry] = Field(
        default_factory=_fixture_nutrition, description="Nutrition entries keyed by id."
    )
    body_measurements: Dict[str, BodyMeasurement] = Field(
        default_factory=_fixture_measurements, description="Body measurements keyed by id."
    )
    entry_events: Dict[str, EntryEvent] = Field(
        default_factory=_fixture_events, description="Append-only entry audit keyed by event id."
    )


DATABASE_SCHEMA = [
    EntryRevision,
    EntryEvent,
    WorkoutEntry,
    NutritionEntry,
    BodyMeasurement,
    RunnerProfile,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/profile",
        "/workout_entries",
        "/nutrition_entries",
        "/body_measurements",
        "/entry_events",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/workout_seq",
        "/nutrition_seq",
        "/measurement_seq",
        "/event_seq",
    ],
    "collections": {
        "/workout_entries": {"key": "workout_entry_id", "counter": "/workout_seq"},
        "/nutrition_entries": {"key": "nutrition_entry_id", "counter": "/nutrition_seq"},
        "/body_measurements": {"key": "measurement_id", "counter": "/measurement_seq"},
        "/entry_events": {"key": "event_id", "counter": "/event_seq"},
    },
}


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def _fmt(value: Optional[float]) -> Optional[str]:
    if value is None:
        return None
    d = Decimal(str(value)).normalize()
    text = format(d, "f")
    return text


def _fmt_text(value):
    if value is None:
        return None
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return _fmt(float(value))
    return str(value)


def _pace(duration_minutes: float, distance_km: Optional[float]) -> Optional[float]:
    if distance_km is None or distance_km <= 0:
        return None
    pace = Decimal(str(duration_minutes)) / Decimal(str(distance_km))
    return float(pace.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _now(config: MainModel) -> datetime:
    return datetime.fromisoformat(config.current_time)


def _local_date(dt: datetime) -> date:
    return dt.astimezone(LOCAL_TZ).date()


def _parse_day(value: str, field_name: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError(f"{field_name} must be a calendar date in YYYY-MM-DD form")
    if parsed.isoformat() != value:
        raise ValueError(f"{field_name} must be a calendar date in YYYY-MM-DD form")
    return parsed


def _parse_hhmm(value: str, field_name: str) -> tuple:
    parts = value.split(":")
    if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 2:
        raise ValueError(f"{field_name} must be a local time in HH:MM form")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError:
        raise ValueError(f"{field_name} must be a local time in HH:MM form")
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"{field_name} must be a local time in HH:MM form")
    return hour, minute


def _require_not_future(
    day: date, hhmm: Optional[str], now: datetime, field_name: str
) -> None:
    local_now = now.astimezone(LOCAL_TZ)
    if day > local_now.date():
        raise ValueError(
            f"{field_name} {day.isoformat()} is in the future; dated facts must be at or "
            f"before the current instant {local_now.isoformat()}"
        )
    if day == local_now.date() and hhmm is not None:
        hour, minute = _parse_hhmm(hhmm, "start time")
        candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if candidate > local_now:
            raise ValueError(
                f"{field_name} {day.isoformat()} {hhmm} is in the future; dated facts must "
                f"be at or before the current instant {local_now.isoformat()}"
            )


def _error(code: str, message: str, **extra) -> Dict[str, object]:
    body: Dict[str, object] = {
        "success": False,
        "error": {"code": code, "message": message},
    }
    body.update(extra)
    return body


def _number(value, field_name, *, minimum=None, maximum=None, integer=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field_name} must be a JSON number")
    if integer:
        if float(value) != int(value):
            raise ValueError(f"{field_name} must be a whole number")
        value = int(value)
    else:
        value = float(value)
        if value != value or value in (float("inf"), float("-inf")):
            raise ValueError(f"{field_name} must be a finite number")
    if minimum is not None and value < minimum:
        raise ValueError(f"{field_name} must be at least {minimum}")
    if maximum is not None and value > maximum:
        raise ValueError(f"{field_name} must be at most {maximum}")
    return value


def _opt_text(value, field_name):
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be text")
    return value


_ID_FIELD = {
    "workout": "workout_entry_id",
    "nutrition": "nutrition_entry_id",
    "measurement": "measurement_id",
}


class RunnerLog:
    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        return _now(self.config)

    def _stamp(self) -> str:
        return _iso(self._now())

    def _peek_id(self, prefix: str, seq_field: str, taken) -> tuple:
        seq = getattr(self.config, seq_field)
        while True:
            seq += 1
            candidate = f"{prefix}-{seq:04d}"
            if candidate not in taken:
                return candidate, seq

    def _append_event(
        self,
        entry_kind: str,
        entry_id: str,
        event_type: str,
        reason_code: Optional[str],
        note: Optional[str],
        changed_fields: List[str],
        prior_values: Dict[str, Optional[str]],
        new_values: Dict[str, Optional[str]],
    ) -> str:
        seq = self.config.event_seq
        event_id = f"EVT-{seq + 1:05d}"
        while event_id in self.config.entry_events:
            seq += 1
            event_id = f"EVT-{seq + 1:05d}"
        self.config.event_seq = seq + 1
        self.config.entry_events[event_id] = EntryEvent(
            event_id=event_id,
            entry_kind=entry_kind,
            entry_id=entry_id,
            event_type=event_type,
            occurred_at=self._stamp(),
            actor_member_reference=SIGNED_IN_MEMBER,
            reason_code=reason_code,
            note=note,
            changed_fields=changed_fields,
            prior_values=prior_values,
            new_values=new_values,
        )
        return event_id

    def _check_owner(self, member_reference: str) -> Optional[Dict[str, object]]:
        if member_reference != SIGNED_IN_MEMBER:
            return _error(
                "not_owned",
                f"member_reference {member_reference!r} does not own entries in this log; "
                f"the signed-in runner is {SIGNED_IN_MEMBER}",
            )
        return None

    def _check_window(
        self, from_date: str, to_date: str
    ) -> tuple:
        start = _parse_day(from_date, "from_date")
        end = _parse_day(to_date, "to_date")
        if start > end:
            raise ValueError(
                f"from_date {from_date} is after to_date {to_date}; the window is inclusive "
                "on both ends"
            )
        return start, end

    def _page(
        self, rows: List[dict], page: int, page_size: int
    ) -> Dict[str, object]:
        total = len(rows)
        start_index = (page - 1) * page_size
        window = rows[start_index : start_index + page_size]
        has_next = start_index + page_size < total
        return {
            "items": window,
            "page": page,
            "page_size": page_size,
            "total": total,
            "next_page": page + 1 if has_next else None,
        }

    # -------------------------------------------------------------- serializers
    def _workout_row(self, entry: WorkoutEntry) -> Dict[str, object]:
        pace = _pace(entry.duration_minutes, entry.distance_km)
        return {
            "workout_entry_id": entry.workout_entry_id,
            "member_reference": entry.member_reference,
            "workout_date": entry.workout_date,
            "start_local_time": entry.start_local_time,
            "workout_type": entry.workout_type,
            "workout_type_label": WORKOUT_TYPE_LABELS[entry.workout_type],
            "distance_km": entry.distance_km,
            "distance_unit": "km",
            "duration_minutes": entry.duration_minutes,
            "duration_unit": "minutes",
            "pace_min_per_km": pace,
            "pace_unit": "min_per_km" if pace is not None else None,
            "perceived_effort": entry.perceived_effort,
            "note": entry.note,
            "status": entry.status,
            "revision": entry.revision,
            "recorded_at": entry.recorded_at,
            "updated_at": entry.updated_at,
        }

    def _nutrition_row(self, entry: NutritionEntry) -> Dict[str, object]:
        return {
            "nutrition_entry_id": entry.nutrition_entry_id,
            "member_reference": entry.member_reference,
            "entry_date": entry.entry_date,
            "meal_type": entry.meal_type,
            "meal_type_id": MEAL_TYPES[entry.meal_type],
            "logged_local_time": entry.logged_local_time,
            "description": entry.description,
            "calories_kcal": entry.calories_kcal,
            "calories_unit": "kcal",
            "note": entry.note,
            "status": entry.status,
            "revision": entry.revision,
            "recorded_at": entry.recorded_at,
            "updated_at": entry.updated_at,
        }

    def _measurement_row(self, entry: BodyMeasurement) -> Dict[str, object]:
        return {
            "measurement_id": entry.measurement_id,
            "member_reference": entry.member_reference,
            "measured_on": entry.measured_on,
            "measured_local_time": entry.measured_local_time,
            "body_mass_kg": entry.body_mass_kg,
            "mass_unit": "kg",
            "body_fat_percent": entry.body_fat_percent,
            "body_fat_unit": "percent",
            "note": entry.note,
            "status": entry.status,
            "revision": entry.revision,
            "recorded_at": entry.recorded_at,
            "updated_at": entry.updated_at,
        }

    def _revision_row(self, rev: EntryRevision) -> Dict[str, object]:
        return {
            "revision": rev.revision,
            "changed_at": rev.changed_at,
            "changed_by_member_reference": rev.changed_by_member_reference,
            "reason_code": rev.reason_code,
            "reason_note": rev.reason_note,
            "previous_values": rev.previous_values,
            "new_values": rev.new_values,
        }

    def _event_row(self, event: EntryEvent) -> Dict[str, object]:
        return {
            "event_id": event.event_id,
            "entry_kind": event.entry_kind,
            "entry_id": event.entry_id,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at,
            "actor_member_reference": event.actor_member_reference,
            "reason_code": event.reason_code,
            "note": event.note,
            "changed_fields": event.changed_fields,
            "prior_values": event.prior_values,
            "new_values": event.new_values,
        }

    # ------------------------------------------------------------- read tools
    def _table(self, kind: str) -> Dict[str, BaseModel]:
        if kind == "workout":
            return self.config.workout_entries
        if kind == "nutrition":
            return self.config.nutrition_entries
        return self.config.body_measurements

    def _lookup(self, kind: str, entry_id: str) -> tuple:
        table = self._table(kind)
        entry = table.get(entry_id)
        if entry is None:
            return None, _error(
                "not_found", f"{_ID_FIELD[kind]} {entry_id!r} is not in this log"
            )
        if entry.member_reference != SIGNED_IN_MEMBER:
            return None, _error(
                "not_owned",
                f"{_ID_FIELD[kind]} {entry_id!r} belongs to another member and is not "
                "readable or editable from this log",
            )
        return entry, None

    def _kind_of(self, entry: BaseModel) -> str:
        if isinstance(entry, WorkoutEntry):
            return "workout"
        if isinstance(entry, NutritionEntry):
            return "nutrition"
        return "measurement"

    def _latest_event_id(self, entry_id: str) -> Optional[str]:
        found: Optional[str] = None
        for event in self.config.entry_events.values():
            if event.entry_id == entry_id:
                if found is None or event.event_id > found:
                    found = event.event_id
        return found

    def _check_revision(self, entry: BaseModel, expected_revision) -> Optional[dict]:
        kind = self._kind_of(entry)
        entry_id = getattr(entry, _ID_FIELD[kind])
        if not isinstance(expected_revision, int) or isinstance(expected_revision, bool):
            return _error(
                "validation_error", "expected_revision must be a JSON integer"
            )
        if expected_revision != entry.revision:
            return _error(
                "revision_conflict",
                f"expected_revision {expected_revision} does not match the current revision "
                f"{entry.revision} of {_ID_FIELD[kind]} {entry_id!r}; re-read the entry "
                "and retry with its current revision",
            )
        return None

    def _reject_voided(self, entry: BaseModel) -> Optional[dict]:
        kind = self._kind_of(entry)
        if entry.status == "voided":
            return _error(
                "invalid_state",
                f"{_ID_FIELD[kind]} {getattr(entry, _ID_FIELD[kind])!r} is voided and cannot "
                "be corrected; restore it first with restore_entry, or record a new entry",
            )
        return None

    def _diff(self, before: Dict[str, object], after: Dict[str, object]) -> tuple:
        fields: List[str] = []
        prior: Dict[str, Optional[str]] = {}
        new: Dict[str, Optional[str]] = {}
        for key in before:
            if before[key] != after[key]:
                fields.append(key)
                prior[key] = _fmt_text(before[key])
                new[key] = _fmt_text(after[key])
        return fields, prior, new

    def _apply_correction(
        self,
        kind: str,
        entry: BaseModel,
        expected_revision,
        changes: Dict[str, object],
        reason_code: str,
        reason_note: Optional[str],
    ) -> Optional[dict]:
        if reason_code not in CORRECTION_REASON_CODES[kind]:
            return _error(
                "validation_error",
                f"reason_code {reason_code!r} is not a {kind} correction reason code; call "
                "get_reference_data for the closed set",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return _error("validation_error", "reason_note must be text")
        stale = self._check_revision(entry, expected_revision)
        if stale is not None:
            return stale
        voided = self._reject_voided(entry)
        if voided is not None:
            return voided
        before = {k: getattr(entry, k) for k in changes}
        fields, prior, new = self._diff(before, changes)
        if not fields:
            return _error(
                "validation_error",
                "no supplied field differs from the entry's current value; a correction must "
                "change at least one field",
            )
        entry_id = getattr(entry, _ID_FIELD[kind])
        snapshot = entry.model_copy(deep=True)
        for key, value in changes.items():
            setattr(entry, key, value)
        stamp = self._stamp()
        entry.revision = entry.revision + 1
        entry.updated_at = stamp
        entry.revisions.append(
            EntryRevision(
                revision=entry.revision,
                changed_at=stamp,
                changed_by_member_reference=SIGNED_IN_MEMBER,
                reason_code=reason_code,
                reason_note=reason_note,
                previous_values=prior,
                new_values=new,
            )
        )
        try:
            entry.__class__.model_validate(entry.model_dump())
            self._table(kind)[entry_id] = entry
            self._append_event(
                kind, entry_id, "corrected", reason_code, reason_note, fields, prior, new
            )
            MainModel.model_validate(self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self._table(kind)[entry_id] = snapshot
            return _error("validation_error", f"the correction was refused: {exc}")
        return None

    def _change_status(
        self,
        kind: str,
        entry: BaseModel,
        new_status: str,
        reason_code: str,
        reason_note: Optional[str],
    ) -> Optional[dict]:
        entry_id = getattr(entry, _ID_FIELD[kind])
        if reason_note is not None and not isinstance(reason_note, str):
            return _error("validation_error", "reason_note must be text")
        if new_status == "voided":
            if entry.status == "voided":
                return _error(
                    "invalid_state", f"{_ID_FIELD[kind]} {entry_id!r} is already voided"
                )
        else:
            if entry.status != "voided":
                return _error(
                    "invalid_state",
                    f"{_ID_FIELD[kind]} {entry_id!r} is not voided, so there is nothing to "
                    "restore",
                )
        snapshot = entry.model_copy(deep=True)
        stamp = self._stamp()
        entry.status = new_status
        entry.revision = entry.revision + 1
        entry.updated_at = stamp
        prior = {"status": snapshot.status}
        new = {"status": new_status}
        entry.revisions.append(
            EntryRevision(
                revision=entry.revision,
                changed_at=stamp,
                changed_by_member_reference=SIGNED_IN_MEMBER,
                reason_code=reason_code,
                reason_note=reason_note,
                previous_values=prior,
                new_values=new,
            )
        )
        try:
            entry.__class__.model_validate(entry.model_dump())
            self._table(kind)[entry_id] = entry
            self._append_event(
                kind,
                entry_id,
                "voided" if new_status == "voided" else "restored",
                reason_code,
                reason_note,
                ["status"],
                prior,
                new,
            )
            MainModel.model_validate(self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self._table(kind)[entry_id] = snapshot
            return _error("validation_error", f"the change was refused: {exc}")
        return None

    def _workout_changes(
        self,
        entry: Optional[WorkoutEntry],
        workout_date: Optional[str],
        start_local_time: Optional[str],
        workout_type: Optional[str],
        distance_km: Optional[float],
        duration_minutes: Optional[float],
        perceived_effort: Optional[int],
        note: Optional[str],
    ) -> Dict[str, object]:
        changes: Dict[str, object] = {}
        if workout_date is not None:
            day = _parse_day(workout_date, "workout_date")
            changes["workout_date"] = day.isoformat()
        if start_local_time is not None:
            _parse_hhmm(start_local_time, "start_local_time")
            changes["start_local_time"] = start_local_time
        if workout_type is not None:
            if workout_type not in WORKOUT_TYPES:
                raise ValueError(
                    f"workout_type {workout_type!r} is not a catalog code; call "
                    "get_reference_data for the closed set"
                )
            changes["workout_type"] = workout_type
        if distance_km is not None:
            changes["distance_km"] = _number(distance_km, "distance_km", minimum=0.0)
        if duration_minutes is not None:
            changes["duration_minutes"] = _number(
                duration_minutes, "duration_minutes", minimum=0.01
            )
        if perceived_effort is not None:
            changes["perceived_effort"] = _number(
                perceived_effort, "perceived_effort", minimum=1, maximum=10, integer=True
            )
        if note is not None:
            if not isinstance(note, str):
                raise ValueError("note must be text")
            changes["note"] = note

        final_type = changes.get("workout_type", entry.workout_type if entry else None)
        if "distance_km" in changes:
            final_distance = changes["distance_km"]
        else:
            final_distance = entry.distance_km if entry else None
        if final_type is not None and WORKOUT_TYPES[final_type]:
            if final_distance is None or final_distance <= 0:
                raise ValueError(
                    f"workout_type {final_type!r} requires a distance_km greater than 0"
                )
        final_date = changes.get("workout_date", entry.workout_date if entry else None)
        if "start_local_time" in changes:
            final_time = changes["start_local_time"]
        else:
            final_time = entry.start_local_time if entry else None
        if final_date is not None:
            _require_not_future(
                _parse_day(str(final_date), "workout_date"),
                final_time,
                self._now(),
                "workout_date",
            )
        return changes

    # ------------------------------------------------------------- read tools
    @tool
    def get_reference_data(self) -> Dict[str, object]:
        """Return the closed catalogs and fixed settings to consult before any write.

        Returns workout types with their distance_required flag, meal types with their
        meal type ids, the Borg CR-10 effort scale with anchors, void and correction
        reason codes per entry kind, the fixed units, the display time zone and the
        current instant.
        """
        return {
            "success": True,
            "workout_types": [
                {
                    "code": code,
                    "label": WORKOUT_TYPE_LABELS[code],
                    "distance_required": WORKOUT_TYPES[code],
                }
                for code in WORKOUT_TYPES
            ],
            "meal_types": [
                {"code": code, "meal_type_id": MEAL_TYPES[code]} for code in MEAL_TYPES
            ],
            "perceived_effort_scale": {
                "minimum": 1,
                "maximum": 10,
                "scale": "Borg CR-10",
                "anchors": EFFORT_ANCHORS,
            },
            "void_reason_codes": VOID_REASON_CODES,
            "restore_reason_code": "mistaken_void",
            "correction_reason_codes": CORRECTION_REASON_CODES,
            "units": {
                "distance": "km",
                "duration": "minutes",
                "pace": "min_per_km",
                "body_mass": "kg",
                "energy": "kcal",
                "body_fat": "percent",
            },
            "time_zone": "America/New_York",
            "current_time": self.config.current_time,
            "current_local_time": self._now().astimezone(LOCAL_TZ).isoformat(),
        }

    @tool
    def get_runner_profile(self) -> Dict[str, object]:
        """Return the signed-in runner's member reference, name, units and time zone.

        Returns the member_reference that GoalBoard and ReminderDesk use as the shared
        handoff key, the display name, the fixed unit settings and the display time
        zone. It does not read membership status or communication consent.
        """
        profile = self.config.profile
        return {
            "success": True,
            "member_reference": profile.member_reference,
            "display_name": profile.display_name,
            "distance_unit": profile.distance_unit,
            "duration_unit": profile.duration_unit,
            "pace_unit": profile.pace_unit,
            "mass_unit": profile.mass_unit,
            "energy_unit": profile.energy_unit,
            "time_zone": profile.time_zone,
        }

    @tool
    def list_workout_entries(
        self,
        member_reference: str,
        from_date: str,
        to_date: str,
        workout_type: Optional[str] = None,
        include_voided: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, object]:
        """List the runner's current workout entries inside an inclusive local date window.

        Args:
            member_reference: The signed-in runner's reference; another member is refused.
            from_date: Window start, local date YYYY-MM-DD, inclusive.
            to_date: Window end, local date YYYY-MM-DD, inclusive.
            workout_type: Optional catalog code to filter on.
            include_voided: Include voided entries when true; default false.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-200, default 50.

        Returns:
            An object with items (each carrying workout_entry_id, workout_date,
            workout_type, distance_km, duration_minutes, pace_min_per_km, perceived_effort,
            status and revision), plus page, page_size, total and next_page.
        """
        try:
            owned = self._check_owner(member_reference)
            if owned is not None:
                return owned
            if workout_type is not None and workout_type not in WORKOUT_TYPES:
                raise ValueError(
                    f"workout_type {workout_type!r} is not a catalog code; call "
                    "get_reference_data for the closed set"
                )
            start, end = self._check_window(from_date, to_date)
            if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                raise ValueError("page must be an integer of at least 1")
            if (
                not isinstance(page_size, int)
                or isinstance(page_size, bool)
                or not 1 <= page_size <= 200
            ):
                raise ValueError("page_size must be an integer between 1 and 200")
            rows: List[dict] = []
            selected = [
                entry
                for entry in self.config.workout_entries.values()
                if entry.member_reference == SIGNED_IN_MEMBER
                and start <= _parse_day(entry.workout_date, "workout_date") <= end
                and (include_voided or entry.status == "active")
                and (workout_type is None or entry.workout_type == workout_type)
            ]
            selected.sort(key=lambda e: (e.workout_date, e.workout_entry_id), reverse=True)
            for entry in selected:
                rows.append(self._workout_row(entry))
            return {"success": True, "window": {"from_date": from_date, "to_date": to_date}, **self._page(rows, page, page_size)}
        except ValueError as exc:
            return _error("validation_error", str(exc))

    @tool
    def get_workout_entry(self, workout_entry_id: str) -> Dict[str, object]:
        """Return one workout entry with current values, derived pace and full revision chain.

        Args:
            workout_entry_id: Local workout entry identifier, e.g. from
                list_workout_entries.

        Returns:
            The entry header, its current values with pace_min_per_km, status and
            revision, plus revisions (each with revision, changed_at, reason_code,
            previous_values and new_values).
        """
        entry = self.config.workout_entries.get(workout_entry_id)
        if entry is None:
            return _error(
                "not_found", f"workout_entry_id {workout_entry_id!r} is not in this log"
            )
        if entry.member_reference != SIGNED_IN_MEMBER:
            return _error(
                "not_owned",
                f"workout_entry_id {workout_entry_id!r} belongs to another member and is "
                "not readable from this log",
            )
        body = self._workout_row(entry)
        body["revisions"] = [self._revision_row(rev) for rev in entry.revisions]
        return {"success": True, **body}

    # ----------------------------------------------------------- workout writes
    @tool
    def record_workout_entry(
        self,
        workout_date: str,
        workout_type: str,
        duration_minutes: float,
        perceived_effort: int,
        start_local_time: Optional[str] = None,
        distance_km: Optional[float] = None,
        note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Record a new dated workout entry at revision 1 for the signed-in runner.

        Args:
            workout_date: Local workout date, YYYY-MM-DD, not later than today.
            workout_type: Catalog code from get_reference_data; distance-required codes need
                distance_km greater than 0.
            duration_minutes: Duration in minutes, greater than 0.
            perceived_effort: Borg CR-10 effort, integer 1-10.
            start_local_time: Optional local start time HH:MM, not later than now.
            distance_km: Distance in kilometres, 0 or more; required for distance-required
                codes and optional for cross_training and other.
            note: Optional free-text note.

        Returns:
            The created entry with workout_entry_id, current values, derived
            pace_min_per_km, status active, revision 1 and the recorded event_id.
        """
        try:
            if not isinstance(workout_date, str):
                raise ValueError("workout_date must be a calendar date string YYYY-MM-DD")
            if not isinstance(workout_type, str):
                raise ValueError("workout_type must be a catalog code string")
            if start_local_time is not None and not isinstance(start_local_time, str):
                raise ValueError("start_local_time must be a local time string HH:MM")
            changes = self._workout_changes(
                None,
                workout_date,
                start_local_time,
                workout_type,
                distance_km,
                duration_minutes,
                perceived_effort,
                note,
            )
            stamp = self._stamp()
            entry_id, seq = self._peek_id("WRK", "workout_seq", self.config.workout_entries)
            entry = WorkoutEntry(
                workout_entry_id=entry_id,
                member_reference=SIGNED_IN_MEMBER,
                workout_date=changes["workout_date"],
                start_local_time=changes.get("start_local_time"),
                workout_type=changes["workout_type"],
                distance_km=changes.get("distance_km"),
                duration_minutes=changes["duration_minutes"],
                perceived_effort=changes["perceived_effort"],
                note=changes.get("note"),
                status="active",
                revision=1,
                recorded_at=stamp,
                updated_at=stamp,
                revisions=[],
            )
            self.config.workout_entries[entry_id] = entry
            self.config.workout_seq = seq
            event_id = self._append_event(
                "workout", entry_id, "recorded", None, None, [], {}, {}
            )
            MainModel.model_validate(self.config.model_dump())
        except ValueError as exc:
            self._rollback_workout(locals().get("entry_id"))
            return _error("validation_error", str(exc))
        except Exception as exc:  # pragma: no cover - defensive
            self._rollback_workout(locals().get("entry_id"))
            return _error("validation_error", f"the entry was refused: {exc}")
        body = self._workout_row(entry)
        body["revisions"] = []
        body["event_id"] = event_id
        return {"success": True, **body}

    def _rollback_workout(self, entry_id) -> None:
        if isinstance(entry_id, str) and entry_id in self.config.workout_entries:
            del self.config.workout_entries[entry_id]

    @tool
    def correct_workout_entry(
        self,
        workout_entry_id: str,
        expected_revision: int,
        reason_code: str,
        workout_date: Optional[str] = None,
        start_local_time: Optional[str] = None,
        workout_type: Optional[str] = None,
        distance_km: Optional[float] = None,
        duration_minutes: Optional[float] = None,
        perceived_effort: Optional[int] = None,
        note: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Append a revision to a workout entry, keeping every earlier value readable.

        Args:
            workout_entry_id: Entry to correct, owned by the signed-in runner.
            expected_revision: The entry's current revision as just read; a stale value is
                refused as revision_conflict.
            reason_code: Workout correction reason code from get_reference_data.
            workout_date: New local date YYYY-MM-DD, not later than today.
            start_local_time: New local start time HH:MM, not later than now.
            workout_type: New catalog code.
            distance_km: New distance in kilometres, 0 or more.
            duration_minutes: New duration in minutes, greater than 0.
            perceived_effort: New Borg CR-10 effort, integer 1-10.
            note: New free-text note.
            reason_note: Optional free-text explanation of the correction.

        Returns:
            The corrected entry with its new revision, current values and derived
            pace_min_per_km, plus the appended revisions chain and event_id. At least one
            supplied field must differ from the current value.
        """
        entry, failure = self._lookup("workout", workout_entry_id)
        if failure is not None:
            return failure
        try:
            if start_local_time is not None and not isinstance(start_local_time, str):
                raise ValueError("start_local_time must be a local time string HH:MM")
            changes = self._workout_changes(
                entry,
                workout_date,
                start_local_time,
                workout_type,
                distance_km,
                duration_minutes,
                perceived_effort,
                note,
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))
        failure = self._apply_correction(
            "workout", entry, expected_revision, changes, reason_code, reason_note
        )
        if failure is not None:
            return failure
        body = self._workout_row(entry)
        body["revisions"] = [self._revision_row(rev) for rev in entry.revisions]
        body["event_id"] = self._latest_event_id(entry.workout_entry_id)
        return {"success": True, **body}

    # ------------------------------------------------- shared lifecycle writes
    @tool
    def void_entry(
        self,
        entry_kind: Literal["workout", "nutrition", "measurement"],
        entry_id: str,
        reason_code: str,
        reason_note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Void one of the runner's own entries, keeping it readable by id and in the audit.

        Args:
            entry_kind: Which entry kind the id belongs to.
            entry_id: Local entry identifier, from a list tool or a record result.
            reason_code: Void reason code from get_reference_data.
            reason_note: Optional free-text explanation.

        Returns:
            The voided entry with status voided and its incremented revision, plus the
            appended revision row and event_id. The entry leaves default window reads but
            stays readable by id and via list_entry_events.
        """
        if entry_kind not in _ID_FIELD:
            return _error(
                "validation_error",
                "entry_kind must be one of workout, nutrition, measurement",
            )
        if reason_code not in VOID_REASON_CODES:
            return _error(
                "validation_error",
                f"reason_code {reason_code!r} is not a void reason code; call "
                "get_reference_data for the closed set",
            )
        entry, failure = self._lookup(entry_kind, entry_id)
        if failure is not None:
            return failure
        failure = self._change_status(
            entry_kind, entry, "voided", reason_code, reason_note
        )
        if failure is not None:
            return failure
        return self._entry_result(entry_kind, entry)

    @tool
    def restore_entry(
        self,
        entry_kind: Literal["workout", "nutrition", "measurement"],
        entry_id: str,
        reason_note: str,
    ) -> Dict[str, object]:
        """Restore a previously voided entry to active, keeping both events in the chain.

        Args:
            entry_kind: Which entry kind the id belongs to.
            entry_id: Local identifier of a currently voided entry.
            reason_note: Why the void was mistaken; required.

        Returns:
            The restored entry with status active and its incremented revision, plus the
            appended revision row and event_id. The same stable entry id is correctable
            again afterwards.
        """
        if entry_kind not in _ID_FIELD:
            return _error(
                "validation_error",
                "entry_kind must be one of workout, nutrition, measurement",
            )
        if not isinstance(reason_note, str) or not reason_note.strip():
            return _error(
                "validation_error", "reason_note must be non-blank text explaining the restore"
            )
        entry, failure = self._lookup(entry_kind, entry_id)
        if failure is not None:
            return failure
        failure = self._change_status(
            entry_kind, entry, "active", "mistaken_void", reason_note
        )
        if failure is not None:
            return failure
        return self._entry_result(entry_kind, entry)

    def _entry_result(self, kind: str, entry: BaseModel) -> Dict[str, object]:
        if kind == "workout":
            body = self._workout_row(entry)
        elif kind == "nutrition":
            body = self._nutrition_row(entry)
        else:
            body = self._measurement_row(entry)
        body["revisions"] = [self._revision_row(rev) for rev in entry.revisions]
        body["event_id"] = self._latest_event_id(getattr(entry, _ID_FIELD[kind]))
        return {"success": True, **body}

    # ---------------------------------------------------------- nutrition tools
    def _nutrition_changes(
        self,
        entry: Optional[NutritionEntry],
        entry_date: Optional[str],
        meal_type: Optional[str],
        logged_local_time: Optional[str],
        description: Optional[str],
        calories_kcal: Optional[int],
        note: Optional[str],
    ) -> Dict[str, object]:
        changes: Dict[str, object] = {}
        if entry_date is not None:
            changes["entry_date"] = _parse_day(entry_date, "entry_date").isoformat()
        if meal_type is not None:
            if meal_type not in MEAL_TYPES:
                raise ValueError(
                    f"meal_type {meal_type!r} is not a catalog code; call "
                    "get_reference_data for the closed set"
                )
            changes["meal_type"] = meal_type
        if logged_local_time is not None:
            _parse_hhmm(logged_local_time, "logged_local_time")
            changes["logged_local_time"] = logged_local_time
        if description is not None:
            if not isinstance(description, str) or not description.strip():
                raise ValueError("description must be non-blank text")
            changes["description"] = description
        if calories_kcal is not None:
            changes["calories_kcal"] = _number(
                calories_kcal, "calories_kcal", minimum=0, integer=True
            )
        if note is not None:
            if not isinstance(note, str):
                raise ValueError("note must be text")
            changes["note"] = note
        final_date = changes.get("entry_date", entry.entry_date if entry else None)
        if final_date is None:
            raise ValueError("entry_date is required")
        if "logged_local_time" in changes:
            final_time = changes["logged_local_time"]
        else:
            final_time = entry.logged_local_time if entry else None
        _require_not_future(
            _parse_day(str(final_date), "entry_date"), final_time, self._now(), "entry_date"
        )
        return changes

    @tool
    def list_nutrition_entries(
        self,
        member_reference: str,
        from_date: str,
        to_date: str,
        include_voided: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, object]:
        """List the runner's current nutrition entries inside an inclusive local date window.

        Args:
            member_reference: The signed-in runner's reference; another member is refused.
            from_date: Window start, local date YYYY-MM-DD, inclusive.
            to_date: Window end, local date YYYY-MM-DD, inclusive.
            include_voided: Include voided entries when true; default false.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-200, default 50.

        Returns:
            An object with items (each carrying nutrition_entry_id, entry_date, meal_type,
            description, calories_kcal, status and revision), plus page, page_size, total
            and next_page.
        """
        try:
            owned = self._check_owner(member_reference)
            if owned is not None:
                return owned
            start, end = self._check_window(from_date, to_date)
            if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                raise ValueError("page must be an integer of at least 1")
            if (
                not isinstance(page_size, int)
                or isinstance(page_size, bool)
                or not 1 <= page_size <= 200
            ):
                raise ValueError("page_size must be an integer between 1 and 200")
            selected = [
                entry
                for entry in self.config.nutrition_entries.values()
                if entry.member_reference == SIGNED_IN_MEMBER
                and start <= _parse_day(entry.entry_date, "entry_date") <= end
                and (include_voided or entry.status == "active")
            ]
            selected.sort(
                key=lambda e: (e.entry_date, e.nutrition_entry_id), reverse=True
            )
            rows = [self._nutrition_row(entry) for entry in selected]
            return {
                "success": True,
                "window": {"from_date": from_date, "to_date": to_date},
                **self._page(rows, page, page_size),
            }
        except ValueError as exc:
            return _error("validation_error", str(exc))

    @tool
    def record_nutrition_entry(
        self,
        entry_date: str,
        meal_type: str,
        description: str,
        logged_local_time: Optional[str] = None,
        calories_kcal: Optional[int] = None,
        note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Record a new dated nutrition entry at revision 1 for the signed-in runner.

        Args:
            entry_date: Local date, YYYY-MM-DD, not later than today.
            meal_type: Catalog code from get_reference_data.
            description: Non-blank text of what was eaten.
            logged_local_time: Optional local time HH:MM, not later than now.
            calories_kcal: Optional energy in kilocalories, integer 0 or more.
            note: Optional free-text note.

        Returns:
            The created entry with nutrition_entry_id, current values, status active,
            revision 1 and the recorded event_id.
        """
        try:
            if not isinstance(entry_date, str):
                raise ValueError("entry_date must be a calendar date string YYYY-MM-DD")
            if not isinstance(meal_type, str):
                raise ValueError("meal_type must be a catalog code string")
            if logged_local_time is not None and not isinstance(logged_local_time, str):
                raise ValueError("logged_local_time must be a local time string HH:MM")
            changes = self._nutrition_changes(
                None, entry_date, meal_type, logged_local_time, description,
                calories_kcal, note,
            )
            stamp = self._stamp()
            entry_id, seq = self._peek_id(
                "NUT", "nutrition_seq", self.config.nutrition_entries
            )
            entry = NutritionEntry(
                nutrition_entry_id=entry_id,
                member_reference=SIGNED_IN_MEMBER,
                entry_date=changes["entry_date"],
                meal_type=changes["meal_type"],
                logged_local_time=changes.get("logged_local_time"),
                description=changes["description"],
                calories_kcal=changes.get("calories_kcal"),
                note=changes.get("note"),
                status="active",
                revision=1,
                recorded_at=stamp,
                updated_at=stamp,
                revisions=[],
            )
            self.config.nutrition_entries[entry_id] = entry
            self.config.nutrition_seq = seq
            event_id = self._append_event(
                "nutrition", entry_id, "recorded", None, None, [], {}, {}
            )
            MainModel.model_validate(self.config.model_dump())
        except ValueError as exc:
            self._rollback("nutrition", locals().get("entry_id"))
            return _error("validation_error", str(exc))
        except Exception as exc:  # pragma: no cover - defensive
            self._rollback("nutrition", locals().get("entry_id"))
            return _error("validation_error", f"the entry was refused: {exc}")
        body = self._nutrition_row(entry)
        body["revisions"] = []
        body["event_id"] = event_id
        return {"success": True, **body}

    def _rollback(self, kind: str, entry_id) -> None:
        table = self._table(kind)
        if isinstance(entry_id, str) and entry_id in table:
            del table[entry_id]

    @tool
    def correct_nutrition_entry(
        self,
        nutrition_entry_id: str,
        expected_revision: int,
        reason_code: str,
        entry_date: Optional[str] = None,
        meal_type: Optional[str] = None,
        logged_local_time: Optional[str] = None,
        description: Optional[str] = None,
        calories_kcal: Optional[int] = None,
        note: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Append a revision to a nutrition entry, keeping every earlier value readable.

        Args:
            nutrition_entry_id: Entry to correct, owned by the signed-in runner.
            expected_revision: The entry's current revision as just read; stale values are
                refused as revision_conflict.
            reason_code: Nutrition correction reason code from get_reference_data.
            entry_date: New local date YYYY-MM-DD, not later than today.
            meal_type: New catalog code.
            logged_local_time: New local time HH:MM, not later than now.
            description: New non-blank description.
            calories_kcal: New energy in kilocalories, integer 0 or more.
            note: New free-text note.
            reason_note: Optional free-text explanation of the correction.

        Returns:
            The corrected entry with its new revision and current values, plus the appended
            revisions chain and event_id. At least one supplied field must differ.
        """
        entry, failure = self._lookup("nutrition", nutrition_entry_id)
        if failure is not None:
            return failure
        try:
            if logged_local_time is not None and not isinstance(logged_local_time, str):
                raise ValueError("logged_local_time must be a local time string HH:MM")
            changes = self._nutrition_changes(
                entry, entry_date, meal_type, logged_local_time, description,
                calories_kcal, note,
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))
        failure = self._apply_correction(
            "nutrition", entry, expected_revision, changes, reason_code, reason_note
        )
        if failure is not None:
            return failure
        return self._entry_result("nutrition", entry)

    # -------------------------------------------------------- measurement tools
    def _measurement_changes(
        self,
        entry: Optional[BodyMeasurement],
        measured_on: Optional[str],
        measured_local_time: Optional[str],
        body_mass_kg: Optional[float],
        body_fat_percent: Optional[float],
        note: Optional[str],
    ) -> Dict[str, object]:
        changes: Dict[str, object] = {}
        if measured_on is not None:
            changes["measured_on"] = _parse_day(measured_on, "measured_on").isoformat()
        if measured_local_time is not None:
            _parse_hhmm(measured_local_time, "measured_local_time")
            changes["measured_local_time"] = measured_local_time
        if body_mass_kg is not None:
            changes["body_mass_kg"] = _number(
                body_mass_kg, "body_mass_kg", minimum=0.01
            )
        if body_fat_percent is not None:
            changes["body_fat_percent"] = _number(
                body_fat_percent, "body_fat_percent", minimum=0.0, maximum=70.0
            )
        if note is not None:
            if not isinstance(note, str):
                raise ValueError("note must be text")
            changes["note"] = note
        final_date = changes.get("measured_on", entry.measured_on if entry else None)
        if final_date is None:
            raise ValueError("measured_on is required")
        if "measured_local_time" in changes:
            final_time = changes["measured_local_time"]
        else:
            final_time = entry.measured_local_time if entry else None
        _require_not_future(
            _parse_day(str(final_date), "measured_on"),
            final_time,
            self._now(),
            "measured_on",
        )
        return changes

    @tool
    def list_body_measurements(
        self,
        member_reference: str,
        from_date: str,
        to_date: str,
        include_voided: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, object]:
        """List the runner's current body measurements inside an inclusive local date window.

        Args:
            member_reference: The signed-in runner's reference; another member is refused.
            from_date: Window start, local date YYYY-MM-DD, inclusive.
            to_date: Window end, local date YYYY-MM-DD, inclusive.
            include_voided: Include voided measurements when true; default false.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-200, default 50.

        Returns:
            An object with items (each carrying measurement_id, measured_on, body_mass_kg in
            kilograms, body_fat_percent, status and revision), plus page, page_size, total
            and next_page.
        """
        try:
            owned = self._check_owner(member_reference)
            if owned is not None:
                return owned
            start, end = self._check_window(from_date, to_date)
            if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                raise ValueError("page must be an integer of at least 1")
            if (
                not isinstance(page_size, int)
                or isinstance(page_size, bool)
                or not 1 <= page_size <= 200
            ):
                raise ValueError("page_size must be an integer between 1 and 200")
            selected = [
                entry
                for entry in self.config.body_measurements.values()
                if entry.member_reference == SIGNED_IN_MEMBER
                and start <= _parse_day(entry.measured_on, "measured_on") <= end
                and (include_voided or entry.status == "active")
            ]
            selected.sort(key=lambda e: (e.measured_on, e.measurement_id), reverse=True)
            rows = [self._measurement_row(entry) for entry in selected]
            return {
                "success": True,
                "window": {"from_date": from_date, "to_date": to_date},
                **self._page(rows, page, page_size),
            }
        except ValueError as exc:
            return _error("validation_error", str(exc))

    @tool
    def record_body_measurement(
        self,
        measured_on: str,
        body_mass_kg: float,
        measured_local_time: Optional[str] = None,
        body_fat_percent: Optional[float] = None,
        note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Record a new dated body measurement at revision 1 for the signed-in runner.

        Args:
            measured_on: Local date, YYYY-MM-DD, not later than today.
            body_mass_kg: Body mass in kilograms, greater than 0; the only mass unit accepted.
            measured_local_time: Optional local time HH:MM, not later than now.
            body_fat_percent: Optional body fat percentage, 0-70.
            note: Optional free-text note.

        Returns:
            The created measurement with measurement_id, body_mass_kg in kilograms, status
            active, revision 1 and the recorded event_id.
        """
        try:
            if not isinstance(measured_on, str):
                raise ValueError("measured_on must be a calendar date string YYYY-MM-DD")
            if measured_local_time is not None and not isinstance(
                measured_local_time, str
            ):
                raise ValueError("measured_local_time must be a local time string HH:MM")
            changes = self._measurement_changes(
                None, measured_on, measured_local_time, body_mass_kg,
                body_fat_percent, note,
            )
            stamp = self._stamp()
            entry_id, seq = self._peek_id(
                "MSR", "measurement_seq", self.config.body_measurements
            )
            entry = BodyMeasurement(
                measurement_id=entry_id,
                member_reference=SIGNED_IN_MEMBER,
                measured_on=changes["measured_on"],
                measured_local_time=changes.get("measured_local_time"),
                body_mass_kg=changes["body_mass_kg"],
                body_fat_percent=changes.get("body_fat_percent"),
                note=changes.get("note"),
                status="active",
                revision=1,
                recorded_at=stamp,
                updated_at=stamp,
                revisions=[],
            )
            self.config.body_measurements[entry_id] = entry
            self.config.measurement_seq = seq
            event_id = self._append_event(
                "measurement", entry_id, "recorded", None, None, [], {}, {}
            )
            MainModel.model_validate(self.config.model_dump())
        except ValueError as exc:
            self._rollback("measurement", locals().get("entry_id"))
            return _error("validation_error", str(exc))
        except Exception as exc:  # pragma: no cover - defensive
            self._rollback("measurement", locals().get("entry_id"))
            return _error("validation_error", f"the entry was refused: {exc}")
        body = self._measurement_row(entry)
        body["revisions"] = []
        body["event_id"] = event_id
        return {"success": True, **body}

    @tool
    def correct_body_measurement(
        self,
        measurement_id: str,
        expected_revision: int,
        reason_code: str,
        measured_on: Optional[str] = None,
        measured_local_time: Optional[str] = None,
        body_mass_kg: Optional[float] = None,
        body_fat_percent: Optional[float] = None,
        note: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> Dict[str, object]:
        """Append a revision to a body measurement, keeping every earlier value readable.

        Args:
            measurement_id: Measurement to correct, owned by the signed-in runner.
            expected_revision: The measurement's current revision as just read; stale values
                are refused as revision_conflict.
            reason_code: Measurement correction reason code from get_reference_data.
            measured_on: New local date YYYY-MM-DD, not later than today.
            measured_local_time: New local time HH:MM, not later than now.
            body_mass_kg: New body mass in kilograms, greater than 0.
            body_fat_percent: New body fat percentage, 0-70.
            note: New free-text note.
            reason_note: Optional free-text explanation of the correction.

        Returns:
            The corrected measurement with its new revision and current values in kilograms,
            plus the appended revisions chain and event_id. At least one supplied field must
            differ.
        """
        entry, failure = self._lookup("measurement", measurement_id)
        if failure is not None:
            return failure
        try:
            if measured_local_time is not None and not isinstance(
                measured_local_time, str
            ):
                raise ValueError("measured_local_time must be a local time string HH:MM")
            changes = self._measurement_changes(
                entry, measured_on, measured_local_time, body_mass_kg,
                body_fat_percent, note,
            )
        except ValueError as exc:
            return _error("validation_error", str(exc))
        failure = self._apply_correction(
            "measurement", entry, expected_revision, changes, reason_code, reason_note
        )
        if failure is not None:
            return failure
        return self._entry_result("measurement", entry)

    # -------------------------------------------------------------- audit read
    @tool
    def list_entry_events(
        self,
        member_reference: str,
        from_date: str,
        to_date: str,
        entry_kind: Optional[Literal["workout", "nutrition", "measurement"]] = None,
        entry_id: Optional[str] = None,
        page: int = 1,
        page_size: int = 50,
    ) -> Dict[str, object]:
        """List the append-only audit events for entries recorded, corrected or voided.

        Args:
            member_reference: The signed-in runner's reference; another member is refused.
            from_date: Window start on the event's local date, YYYY-MM-DD, inclusive.
            to_date: Window end on the event's local date, YYYY-MM-DD, inclusive.
            entry_kind: Optional filter to one entry kind.
            entry_id: Optional filter to one entry id, e.g. the entry whose log changed.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-200, default 50.

        Returns:
            An object with items (each carrying event_id, entry_kind, entry_id, event_type,
            occurred_at, actor_member_reference, reason_code, changed_fields, prior_values
            and new_values), plus page, page_size, total and next_page.
        """
        try:
            owned = self._check_owner(member_reference)
            if owned is not None:
                return owned
            if entry_kind is not None and entry_kind not in _ID_FIELD:
                raise ValueError(
                    "entry_kind must be one of workout, nutrition, measurement"
                )
            start, end = self._check_window(from_date, to_date)
            if not isinstance(page, int) or isinstance(page, bool) or page < 1:
                raise ValueError("page must be an integer of at least 1")
            if (
                not isinstance(page_size, int)
                or isinstance(page_size, bool)
                or not 1 <= page_size <= 200
            ):
                raise ValueError("page_size must be an integer between 1 and 200")
            if entry_id is not None and not isinstance(entry_id, str):
                raise ValueError("entry_id must be a string identifier")
            selected = []
            for event in self.config.entry_events.values():
                occurred = datetime.fromisoformat(event.occurred_at)
                local_day = occurred.astimezone(LOCAL_TZ).date()
                if not (start <= local_day <= end):
                    continue
                if entry_kind is not None and event.entry_kind != entry_kind:
                    continue
                if entry_id is not None and event.entry_id != entry_id:
                    continue
                if event.actor_member_reference != SIGNED_IN_MEMBER:
                    continue
                selected.append(event)
            selected.sort(key=lambda e: (e.occurred_at, e.event_id))
            rows = [self._event_row(event) for event in selected]
            return {
                "success": True,
                "window": {"from_date": from_date, "to_date": to_date},
                **self._page(rows, page, page_size),
            }
        except ValueError as exc:
            return _error("validation_error", str(exc))


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state change."""
    state = MainModel(**after)
    for entry_id, entry in state.workout_entries.items():
        if entry.workout_entry_id != entry_id:
            raise ValueError(
                f"workout entry keyed {entry_id!r} carries workout_entry_id "
                f"{entry.workout_entry_id!r}; the key must equal the field"
            )
        if entry.member_reference != SIGNED_IN_MEMBER:
            raise ValueError(
                f"workout entry {entry_id!r} has member_reference {entry.member_reference!r}; "
                f"this log only holds {SIGNED_IN_MEMBER}"
            )
        if WORKOUT_TYPES[entry.workout_type] and (
            entry.distance_km is None or entry.distance_km <= 0
        ):
            raise ValueError(
                f"workout entry {entry_id!r} of type {entry.workout_type!r} needs a "
                "distance_km greater than 0"
            )
        if entry.revisions and entry.revisions[-1].revision != entry.revision:
            raise ValueError(
                f"workout entry {entry_id!r} has revision {entry.revision} but its last "
                f"history row is {entry.revisions[-1].revision}"
            )
    for entry_id, entry in state.nutrition_entries.items():
        if entry.nutrition_entry_id != entry_id:
            raise ValueError(
                f"nutrition entry keyed {entry_id!r} carries nutrition_entry_id "
                f"{entry.nutrition_entry_id!r}; the key must equal the field"
            )
        if entry.member_reference != SIGNED_IN_MEMBER:
            raise ValueError(
                f"nutrition entry {entry_id!r} has member_reference {entry.member_reference!r}; "
                f"this log only holds {SIGNED_IN_MEMBER}"
            )
        if entry.revisions and entry.revisions[-1].revision != entry.revision:
            raise ValueError(
                f"nutrition entry {entry_id!r} has revision {entry.revision} but its last "
                f"history row is {entry.revisions[-1].revision}"
            )
    for entry_id, entry in state.body_measurements.items():
        if entry.measurement_id != entry_id:
            raise ValueError(
                f"measurement keyed {entry_id!r} carries measurement_id "
                f"{entry.measurement_id!r}; the key must equal the field"
            )
        if entry.member_reference != SIGNED_IN_MEMBER:
            raise ValueError(
                f"measurement {entry_id!r} has member_reference {entry.member_reference!r}; "
                f"this log only holds {SIGNED_IN_MEMBER}"
            )
        if entry.revisions and entry.revisions[-1].revision != entry.revision:
            raise ValueError(
                f"measurement {entry_id!r} has revision {entry.revision} but its last "
                f"history row is {entry.revisions[-1].revision}"
            )
    known = {
        "workout": set(state.workout_entries),
        "nutrition": set(state.nutrition_entries),
        "measurement": set(state.body_measurements),
    }
    for event_id, event in state.entry_events.items():
        if event.event_id != event_id:
            raise ValueError(
                f"event keyed {event_id!r} carries event_id {event.event_id!r}; the key must "
                "equal the field"
            )
        if event.entry_id not in known[event.entry_kind]:
            raise ValueError(
                f"event {event_id!r} cites {event.entry_kind} entry {event.entry_id!r} which "
                "does not exist; author the entry first or correct the reference"
            )


TOOL_CLASS = RunnerLog
