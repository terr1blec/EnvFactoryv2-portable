"""CallSheetOpt — unit production manager console for PROD-2026-NOCTURNE.

Union turnaround, daylight/weather-window and budget solver for Pacific Frame
Studios (Burbank, California). Owns cast/crew wrap logs, the Day 19 stripboard,
the Pier 9 scouted window, versioned Day 19 call-sheet plans and day budgets.
"""

from __future__ import annotations

import ast
import itertools
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

PRODUCTION_ID = "PROD-2026-NOCTURNE"
OPENING_TIME = "2026-08-10T16:00:00+00:00"

Kind = Literal["CAST", "CREW"]
UnionCode = Literal["SAG-AFTRA", "IATSE", "NON_UNION"]
IntExt = Literal["INT", "EXT"]
TodRequirement = Literal["GOLDEN_HOUR", "DAY", "NIGHT", "ANY"]
Sky = Literal["CLEAR", "PARTLY_CLOUDY", "OVERCAST", "RAIN", "WIND"]
PlanStatus = Literal["DRAFT", "ISSUED", "SUPERSEDED"]
WrapSource = Literal["FIRST_AD_REPORT", "DAILY_PRODUCTION_REPORT", "CORRECTION"]
WrapStatus = Literal["ACTIVE", "SUPERSEDED"]

MONEY_RE = r"^-?\d{1,12}\.\d{2}$"
HOURS_RE = r"^\d{1,4}\.\d{2}$"

CallInput = Dict[str, Union[str, List[str]]]

ACCEPTED_SKY = ("CLEAR", "PARTLY_CLOUDY")
MAKEUP_MINUTES = 180
SCHEDULED_DAY_HOURS = Decimal("8.00")
BASELINE_DAY_HOURS = Decimal("12.00")
SOLVER_SCENE_LIMIT = 8
CENT = Decimal("0.01")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
class _Refusal(Exception):
    """Internal control-flow exception carrying a native refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def payload(self) -> dict:
        err = {"code": self.code, "message": self.message}
        if self.field:
            err["field"] = self.field
        err.update(self.extra)
        return {"success": False, "error": err}


def _money(value: Decimal) -> str:
    return str(value.quantize(CENT, rounding=ROUND_HALF_UP))


def _hours_str(value: Decimal) -> str:
    return str(value.quantize(CENT, rounding=ROUND_HALF_UP))


def _delta_hours(delta: timedelta) -> Decimal:
    seconds = Decimal(delta.days) * Decimal(86400) + Decimal(delta.seconds)
    seconds += Decimal(delta.microseconds) / Decimal(1000000)
    return seconds / Decimal(3600)


def _parse_instant(text: str, field: str) -> datetime:
    if not isinstance(text, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a timezone-aware ISO 8601 string", field)
    raw = text.strip()
    if not raw:
        raise _Refusal("VALIDATION_ERROR", f"{field} must not be blank", field)
    probe = raw[:-1] + "+00:00" if raw.endswith("Z") else raw
    try:
        parsed = datetime.fromisoformat(probe)
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a timezone-aware ISO 8601 instant", field)
    if parsed.tzinfo is None:
        raise _Refusal("VALIDATION_ERROR", f"{field} must include a UTC offset", field)
    return parsed


def _parse_date(text: str, field: str) -> date:
    if not isinstance(text, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD string", field)
    raw = text.strip()
    try:
        parsed = datetime.strptime(raw, "%Y-%m-%d").date()
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD form", field)
    if parsed.isoformat() != raw:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD form", field)
    return parsed


def _parse_hhmm(text: str, field: str) -> Tuple[int, int]:
    if not isinstance(text, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a 24-hour HH:MM string", field)
    raw = text.strip()
    parts = raw.split(":")
    if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 2 or not parts[0].isdigit() or not parts[1].isdigit():
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a 24-hour HH:MM string", field)
    hour, minute = int(parts[0]), int(parts[1])
    if hour > 23 or minute > 59:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a valid 24-hour HH:MM time", field)
    return hour, minute


def _need_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a string", field)
    if not value.strip():
        raise _Refusal("VALIDATION_ERROR", f"{field} must not be blank", field)
    return value


def _need_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be at least {minimum}", field)
    if maximum is not None and value > maximum:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be at most {maximum}", field)
    return value


def _need_decimal(text: str, field: str) -> Decimal:
    try:
        return Decimal(text)
    except (InvalidOperation, TypeError):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a decimal string", field)


def _dedupe(items: List[dict]) -> List[dict]:
    seen = []
    out = []
    for item in items:
        key = (item.get("code"), item.get("message"))
        if key in seen:
            continue
        seen.append(key)
        out.append(item)
    return out


# --------------------------------------------------------------------------- #
# models
# --------------------------------------------------------------------------- #
class ScheduleSubject(BaseModel):
    subject_id: str = Field(description="Stable identifier such as CAST-101 or CREW-CAM-01.")
    display_name: str = Field(description="Human-readable name used in plan readbacks.")
    kind: Kind = Field(description="CAST or CREW; only CAST may appear in scene cast requirements.")
    union_code: UnionCode = Field(description="SAG-AFTRA, IATSE or NON_UNION; selects the TurnaroundPolicy.")
    day_rate_amount: str = Field(pattern=MONEY_RE, description="Contractual day rate in USD with 2 decimals.")
    ot_hourly_rate_amount: str = Field(pattern=MONEY_RE, description="Contractual overtime hourly rate in USD, used directly.")
    production_id: str = Field(description="Production identifier.")


class TurnaroundPolicy(BaseModel):
    union_code: UnionCode = Field(description="Union whose rest obligation this record states.")
    min_rest_hours: str = Field(pattern=HOURS_RE, description="Minimum rest in decimal hours to 2 decimals.")
    penalty_basis: str = Field(description="Basis used to price a forced call.")
    applies_to: str = Field(description="Subjects the policy governs.")
    source_citation: str = Field(description="Citation for the rest rule and the penalty approximation.")
    verified: bool = Field(description="Whether the rest obligation itself is verified.")


class WrapEvent(BaseModel):
    wrap_event_id: str = Field(description="Deterministic identifier, e.g. WRAP-0001.")
    subject_id: str = Field(description="The cast or crew subject who wrapped.")
    production_id: str = Field(description="Production identifier.")
    work_day_code: str = Field(description="Production work day being wrapped, e.g. DAY-18.")
    wrap_at: str = Field(description="Timezone-aware ISO 8601 instant of wrap.")
    location_id: str = Field(description="Location where the wrap was recorded.")
    source: WrapSource = Field(description="FIRST_AD_REPORT, DAILY_PRODUCTION_REPORT or CORRECTION.")
    recorded_at: str = Field(description="Timezone-aware instant the event entered this console.")
    status: WrapStatus = Field(description="ACTIVE or SUPERSEDED; one ACTIVE event per subject and work day.")
    supersedes_wrap_event_id: Optional[str] = Field(default=None, description="Retired event this correction replaces, or null.")
    superseded_by_wrap_event_id: Optional[str] = Field(default=None, description="Correction that retired this event, or null.")


class StripboardScene(BaseModel):
    scene_id: str = Field(description="Scene identifier such as SCN-42 or SCN-45.")
    production_id: str = Field(description="Production identifier.")
    work_day_code: str = Field(description="Work day the scene belongs to.")
    location_id: str = Field(description="Location or stage identifier.")
    int_ext: IntExt = Field(description="INT or EXT.")
    tod_requirement: TodRequirement = Field(description="GOLDEN_HOUR, DAY, NIGHT or ANY.")
    setup_minutes: int = Field(ge=0, le=600, description="Setup time in whole minutes.")
    shoot_minutes: int = Field(ge=1, le=720, description="Shoot time in whole minutes.")
    cast_required: List[str] = Field(default_factory=list, description="ScheduleSubject ids required on set.")
    weather_dependent: bool = Field(description="Whether exterior weather and daylight must be evaluated.")
    updated_at: str = Field(description="Timezone-aware instant of the latest upsert.")


class LocationWindow(BaseModel):
    location_id: str = Field(description="Location identifier, e.g. LOC-PIER9.")
    name: str = Field(description="Human-readable location name.")
    production_id: str = Field(description="Production identifier.")
    date_local: str = Field(description="Local calendar date in YYYY-MM-DD form.")
    window_start_local: str = Field(description="Local window start in HH:MM.")
    window_end_local: str = Field(description="Local window end in HH:MM.")
    sky: Sky = Field(description="CLEAR, PARTLY_CLOUDY, OVERCAST, RAIN or WIND.")
    wind_kt: str = Field(description="Stored wind speed in knots with 1 decimal place.")
    wind_limit_kt: str = Field(description="Local rigging operating limit in knots.")
    temp_f: Optional[str] = Field(default=None, description="Optional forecast temperature in Fahrenheit.")
    is_daylight_dependent: bool = Field(description="Whether the scene must fit the daylight window.")
    source_note: str = Field(description="Scout provenance note; no live service is called.")
    recorded_at: str = Field(description="Timezone-aware instant the scout window was recorded.")


class PlanCall(BaseModel):
    subject_id: str = Field(description="Called ScheduleSubject id.")
    call_local: str = Field(description="Subject report time in local HH:MM, including makeup and wardrobe.")
    location_id: str = Field(description="Primary location for the call.")
    scene_ids: List[str] = Field(default_factory=list, description="Scenes the subject is required for.")


class ForcedCallPenalty(BaseModel):
    subject_id: str = Field(description="Subject whose rest window is infringed.")
    shortfall_hours: str = Field(pattern=HOURS_RE, description="Hours short of the union minimum.")
    penalty_amount: str = Field(pattern=MONEY_RE, description="Modelled penalty in USD.")
    basis: str = Field(description="Basis label for the penalty, simulator_policy for this console.")


class WindowFit(BaseModel):
    scene_id: str = Field(description="Scheduled scene the fit was computed for.")
    location_id: str = Field(description="Location the window belongs to.")
    slot_start_local: str = Field(description="Scheduled slot start in local HH:MM.")
    slot_end_local: str = Field(description="Scheduled slot end in local HH:MM.")
    window_start_local: str = Field(description="Scouted window start in local HH:MM.")
    window_end_local: str = Field(description="Scouted window end in local HH:MM.")
    minutes_inside_window: int = Field(ge=0, description="Slot minutes inside the window.")
    fits: bool = Field(description="Whether the whole slot fits with accepted sky and wind.")


class ValidationSnapshot(BaseModel):
    rest_hours_by_subject: Dict[str, str] = Field(default_factory=dict, description="Rest hours measured for each called subject.")
    wrap_event_ids: Dict[str, str] = Field(default_factory=dict, description="Governing wrap event cited for each subject.")
    window_fits: List[WindowFit] = Field(default_factory=list, description="Window fits recorded for exterior scenes.")
    total_amount: str = Field(pattern=MONEY_RE, description="Total day cost preview in USD.")
    crew_call_local: str = Field(default="07:00", description="Crew day start used to derive exterior slots.")
    overtime_hours_by_subject: Dict[str, str] = Field(default_factory=dict, description="Derived overtime hours per called subject.")


class CallSheetPlan(BaseModel):
    plan_id: str = Field(description="Plan family identifier, e.g. CS-2026-0810-A.")
    version: int = Field(ge=1, description="Monotonic version within the plan family, starting at 1.")
    production_id: str = Field(description="Production identifier.")
    work_day_code: str = Field(description="Work day, DAY-19 for the opening plan.")
    date_local: str = Field(description="Local calendar date of the work day.")
    status: PlanStatus = Field(description="DRAFT, ISSUED or SUPERSEDED.")
    scene_order: List[str] = Field(default_factory=list, description="Ordered scene ids; each day scene exactly once.")
    calls: List[PlanCall] = Field(default_factory=list, description="Called subjects with report times.")
    forced_call_penalties: List[ForcedCallPenalty] = Field(default_factory=list, description="Acknowledged forced calls; empty when compliant.")
    supersedes_version: Optional[int] = Field(default=None, description="Version this one replaced, or null.")
    reason: str = Field(description="Business justification retained for the version.")
    issued_at: Optional[str] = Field(default=None, description="Instant the version became ISSUED, or null for DRAFT.")
    evidence_stale: bool = Field(default=False, description="True when cited wrap or scene evidence changed after snapshotting.")
    validation_snapshot: ValidationSnapshot = Field(description="Stored validation evidence for the version.")
    created_at: str = Field(description="Instant the version was created.")


class ProductionBudgetDay(BaseModel):
    production_id: str = Field(description="Production identifier.")
    work_day_code: str = Field(description="Work day, DAY-18 or DAY-19.")
    date_local: str = Field(description="Local calendar date.")
    budget_amount: str = Field(pattern=MONEY_RE, description="Committed day budget in USD.")
    cast_cost_amount: str = Field(pattern=MONEY_RE, description="Baseline cast cost in USD.")
    crew_cost_amount: str = Field(pattern=MONEY_RE, description="Crew baseline in USD.")
    location_cost_amount: str = Field(pattern=MONEY_RE, description="Location and stage cost in USD.")
    other_cost_amount: str = Field(pattern=MONEY_RE, description="Other committed day costs in USD.")
    rate_notes: str = Field(description="Rate provenance note; fringes are not defaulted.")


# --------------------------------------------------------------------------- #
# opening world
# --------------------------------------------------------------------------- #
def _opening_subjects() -> Dict[str, ScheduleSubject]:
    rows = [
        ScheduleSubject(subject_id="CAST-101", display_name="Julian Mercer", kind="CAST",
                        union_code="SAG-AFTRA", day_rate_amount="8400.00",
                        ot_hourly_rate_amount="1050.00", production_id=PRODUCTION_ID),
        ScheduleSubject(subject_id="CREW-CAM-01", display_name="Dana Whitfield (camera)", kind="CREW",
                        union_code="IATSE", day_rate_amount="1000.00",
                        ot_hourly_rate_amount="150.00", production_id=PRODUCTION_ID),
        ScheduleSubject(subject_id="CREW-GAF-01", display_name="Priya Raman (gaffer)", kind="CREW",
                        union_code="IATSE", day_rate_amount="750.00",
                        ot_hourly_rate_amount="112.50", production_id=PRODUCTION_ID),
        ScheduleSubject(subject_id="CREW-SND-01", display_name="Marcus Oyelaran (sound)", kind="CREW",
                        union_code="IATSE", day_rate_amount="950.00",
                        ot_hourly_rate_amount="142.50", production_id=PRODUCTION_ID),
    ]
    return {row.subject_id: row for row in rows}


def _opening_policies() -> Dict[str, TurnaroundPolicy]:
    rows = [
        TurnaroundPolicy(
            union_code="SAG-AFTRA", min_rest_hours="12.00",
            penalty_basis="simulator_policy: one day rate plus shortfall hours at the OT hourly rate",
            applies_to="CAST",
            source_citation=("SAG-AFTRA TV/Theatrical Agreement turnaround; forced-call "
                             "formula is a simulator approximation"),
            verified=True),
        TurnaroundPolicy(
            union_code="IATSE", min_rest_hours="10.00",
            penalty_basis="simulator_policy: one day rate plus shortfall hours at the OT hourly rate",
            applies_to="CREW",
            source_citation="typical West-Coast studio-local practice; varies by local/agreement",
            verified=False),
        TurnaroundPolicy(
            union_code="NON_UNION", min_rest_hours="0.00",
            penalty_basis="none: no contractual rest penalty modelled",
            applies_to="CAST,CREW",
            source_citation="no contractual rest obligation modelled",
            verified=False),
    ]
    return {row.union_code: row for row in rows}


def _opening_wraps() -> Dict[str, WrapEvent]:
    rows = [
        WrapEvent(wrap_event_id="WRAP-0001", subject_id="CAST-101", production_id=PRODUCTION_ID,
                  work_day_code="DAY-18", wrap_at="2026-08-10T02:30:00-07:00",
                  location_id="LOC-PIER9", source="FIRST_AD_REPORT",
                  recorded_at="2026-08-10T03:10:00-07:00", status="ACTIVE"),
        WrapEvent(wrap_event_id="WRAP-0002", subject_id="CREW-CAM-01", production_id=PRODUCTION_ID,
                  work_day_code="DAY-18", wrap_at="2026-08-10T02:00:00-07:00",
                  location_id="LOC-PIER9", source="FIRST_AD_REPORT",
                  recorded_at="2026-08-10T02:40:00-07:00", status="ACTIVE"),
        WrapEvent(wrap_event_id="WRAP-0003", subject_id="CREW-SND-01", production_id=PRODUCTION_ID,
                  work_day_code="DAY-18", wrap_at="2026-08-10T02:00:00-07:00",
                  location_id="LOC-PIER9", source="FIRST_AD_REPORT",
                  recorded_at="2026-08-10T02:40:00-07:00", status="ACTIVE"),
        WrapEvent(wrap_event_id="WRAP-0004", subject_id="CREW-GAF-01", production_id=PRODUCTION_ID,
                  work_day_code="DAY-18", wrap_at="2026-08-10T02:00:00-07:00",
                  location_id="LOC-PIER9", source="FIRST_AD_REPORT",
                  recorded_at="2026-08-10T02:40:00-07:00", status="ACTIVE"),
    ]
    return {row.wrap_event_id: row for row in rows}


def _opening_scenes() -> Dict[str, StripboardScene]:
    rows = [
        StripboardScene(scene_id="SCN-42", production_id=PRODUCTION_ID, work_day_code="DAY-19",
                        location_id="LOC-STAGE-B", int_ext="INT", tod_requirement="ANY",
                        setup_minutes=30, shoot_minutes=90, cast_required=[],
                        weather_dependent=False, updated_at="2026-08-09T17:00:00-07:00"),
        StripboardScene(scene_id="SCN-45", production_id=PRODUCTION_ID, work_day_code="DAY-19",
                        location_id="LOC-PIER9", int_ext="EXT", tod_requirement="GOLDEN_HOUR",
                        setup_minutes=45, shoot_minutes=60, cast_required=["CAST-101"],
                        weather_dependent=True, updated_at="2026-08-09T17:00:00-07:00"),
    ]
    return {row.scene_id: row for row in rows}


def _opening_windows() -> Dict[str, LocationWindow]:
    rows = [
        LocationWindow(
            location_id="LOC-PIER9", name="Pier 9 - San Pedro", production_id=PRODUCTION_ID,
            date_local="2026-08-10", window_start_local="17:30", window_end_local="19:45",
            sky="CLEAR", wind_kt="9.0", wind_limit_kt="15.0", temp_f="68",
            is_daylight_dependent=True,
            source_note=("Scout record: NWS-format forecast fields transcribed once at capture; "
                         "golden-hour window 17:30-19:45 local is the supplied fixture. "
                         "No live forecast service is called."),
            recorded_at="2026-08-09T16:00:00-07:00"),
    ]
    return {row.location_id: row for row in rows}


def _opening_budgets() -> Dict[str, ProductionBudgetDay]:
    rows = [
        ProductionBudgetDay(production_id=PRODUCTION_ID, work_day_code="DAY-18",
                            date_local="2026-08-09", budget_amount="30000.00",
                            cast_cost_amount="13125.00", crew_cost_amount="2700.00",
                            location_cost_amount="6000.00", other_cost_amount="9000.00",
                            rate_notes=("Night shoot: CAST-101 day rate 8400.00 plus 4.50 OT hours "
                                        "at 1050.00/hr; no fringes defaulted")),
        ProductionBudgetDay(production_id=PRODUCTION_ID, work_day_code="DAY-19",
                            date_local="2026-08-10", budget_amount="32000.00",
                            cast_cost_amount="8400.00", crew_cost_amount="2700.00",
                            location_cost_amount="6500.00", other_cost_amount="9800.00",
                            rate_notes="CAST-101 day rate 8400.00; OT 1050.00/hr; no fringes defaulted"),
    ]
    return {row.work_day_code: row for row in rows}


def _plan_key(plan_id: str, version: int) -> str:
    return f"{plan_id}@v{version}"


def _opening_plans() -> Dict[str, CallSheetPlan]:
    plan = CallSheetPlan(
        plan_id="CS-2026-0810-A", version=1, production_id=PRODUCTION_ID,
        work_day_code="DAY-19", date_local="2026-08-10", status="DRAFT",
        scene_order=["SCN-45", "SCN-42"],
        calls=[PlanCall(subject_id="CAST-101", call_local="13:00",
                        location_id="LOC-PIER9", scene_ids=["SCN-45"])],
        forced_call_penalties=[], supersedes_version=None,
        reason="Original draft Day 19 call sheet", issued_at=None, evidence_stale=False,
        validation_snapshot=ValidationSnapshot(
            rest_hours_by_subject={"CAST-101": "10.50"},
            wrap_event_ids={"CAST-101": "WRAP-0001"},
            window_fits=[WindowFit(
                scene_id="SCN-45", location_id="LOC-PIER9",
                slot_start_local="17:30", slot_end_local="19:15",
                window_start_local="17:30", window_end_local="19:45",
                minutes_inside_window=105, fits=True)],
            total_amount="27400.00", crew_call_local="07:00",
            overtime_hours_by_subject={"CAST-101": "0.00"}),
        created_at="2026-08-09T18:00:00-07:00")
    return {_plan_key(plan.plan_id, plan.version): plan}


# --------------------------------------------------------------------------- #
# main model
# --------------------------------------------------------------------------- #
class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Console clock, ISO 8601 UTC instant.")
    timezone_name: str = Field(default="America/Los_Angeles", description="Production time zone name.")
    utc_offset: str = Field(default="-07:00", description="Local UTC offset used to resolve local HH:MM times.")
    wrap_seq: int = Field(default=4, ge=0, description="Last issued wrap event sequence number.")
    subjects: Dict[str, ScheduleSubject] = Field(default_factory=_opening_subjects)
    turnaround_policies: Dict[str, TurnaroundPolicy] = Field(default_factory=_opening_policies)
    wrap_events: Dict[str, WrapEvent] = Field(default_factory=_opening_wraps)
    scenes: Dict[str, StripboardScene] = Field(default_factory=_opening_scenes)
    location_windows: Dict[str, LocationWindow] = Field(default_factory=_opening_windows)
    budget_days: Dict[str, ProductionBudgetDay] = Field(default_factory=_opening_budgets)
    plans: Dict[str, CallSheetPlan] = Field(default_factory=_opening_plans)


DATABASE_SCHEMA = [
    ScheduleSubject,
    TurnaroundPolicy,
    WrapEvent,
    StripboardScene,
    LocationWindow,
    PlanCall,
    ForcedCallPenalty,
    WindowFit,
    ValidationSnapshot,
    CallSheetPlan,
    ProductionBudgetDay,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/subjects",
        "/turnaround_policies",
        "/wrap_events",
        "/scenes",
        "/location_windows",
        "/budget_days",
        "/plans",
    ],
    "advance": ["/location_windows"],
    "protected": [
        "/current_time",
        "/wrap_seq",
        "/subjects/*/subject_id",
        "/subjects/*/kind",
        "/subjects/*/union_code",
        "/subjects/*/day_rate_amount",
        "/subjects/*/ot_hourly_rate_amount",
        "/plans/*/plan_id",
        "/plans/*/version",
        "/plans/*/status",
        "/plans/*/issued_at",
        "/plans/*/created_at",
        "/plans/*/validation_snapshot",
        "/wrap_events/*/wrap_event_id",
        "/wrap_events/*/recorded_at",
    ],
    "collections": {
        "/subjects": {"key": "subject_id"},
        "/turnaround_policies": {"key": "union_code"},
        "/wrap_events": {"key": "wrap_event_id", "counter": "/wrap_seq", "counter_prefix": "WRAP-"},
        "/scenes": {"key": "scene_id"},
        "/location_windows": {"key": "location_id"},
        "/budget_days": {"key": "work_day_code"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot check on Seed/Advance edits."""
    subjects = after.get("subjects", {}) or {}
    scenes = after.get("scenes", {}) or {}
    wraps = after.get("wrap_events", {}) or {}
    budgets = after.get("budget_days", {}) or {}
    plans = after.get("plans", {}) or {}

    active = {}
    for wrap_id, wrap in wraps.items():
        subject = wrap.get("subject_id")
        if subject not in subjects:
            raise ValueError(
                f"wrap event {wrap_id} references unknown subject {subject!r}; "
                f"accepted subjects are {sorted(subjects)}")
        if wrap.get("status") == "ACTIVE":
            key = (subject, wrap.get("work_day_code"))
            if key in active:
                raise ValueError(
                    f"wrap events {active[key]} and {wrap_id} are both ACTIVE for "
                    f"{subject}/{wrap.get('work_day_code')}; a correction must supersede the prior event")
            active[key] = wrap_id
        cited = wrap.get("supersedes_wrap_event_id")
        if cited:
            prior = wraps.get(cited)
            if prior is None:
                raise ValueError(f"wrap event {wrap_id} supersedes unknown event {cited!r}")
            if prior.get("status") != "SUPERSEDED":
                raise ValueError(
                    f"wrap event {wrap_id} supersedes {cited} which must be SUPERSEDED, "
                    f"got {prior.get('status')!r}")
            if prior.get("superseded_by_wrap_event_id") != wrap_id:
                raise ValueError(
                    f"wrap event {cited} must record superseded_by_wrap_event_id {wrap_id!r}, "
                    f"got {prior.get('superseded_by_wrap_event_id')!r}")

    for scene_id, scene in scenes.items():
        for cast_id in scene.get("cast_required", []) or []:
            subject = subjects.get(cast_id)
            if subject is None:
                raise ValueError(
                    f"scene {scene_id} requires unknown subject {cast_id!r}; "
                    f"accepted subjects are {sorted(subjects)}")
            if subject.get("kind") != "CAST":
                raise ValueError(
                    f"scene {scene_id} requires {cast_id} whose kind is {subject.get('kind')!r}; "
                    f"only CAST subjects may be required on set")
        total = int(scene.get("setup_minutes", 0)) + int(scene.get("shoot_minutes", 0))
        if int(scene.get("setup_minutes", 0)) < 0 or int(scene.get("shoot_minutes", 0)) < 1 or total > 720:
            raise ValueError(
                f"scene {scene_id} durations are invalid: setup {scene.get('setup_minutes')} and "
                f"shoot {scene.get('shoot_minutes')} must satisfy setup>=0, shoot>=1, total<=720")

    issued = {}
    for key, plan in plans.items():
        family = plan.get("plan_id")
        if plan.get("status") == "ISSUED":
            if family in issued:
                raise ValueError(
                    f"plan family {family} has more than one ISSUED version: "
                    f"{issued[family]} and {plan.get('version')}")
            issued[family] = plan.get("version")
        work_day = plan.get("work_day_code")
        for scene_id in plan.get("scene_order", []) or []:
            scene = scenes.get(scene_id)
            if scene is None:
                raise ValueError(
                    f"plan {key} orders unknown scene {scene_id!r}; "
                    f"stripboard holds {sorted(scenes)}")
            if scene.get("work_day_code") != work_day:
                raise ValueError(
                    f"plan {key} orders scene {scene_id} from {scene.get('work_day_code')!r}; "
                    f"the plan work day is {work_day!r}")
        for call in plan.get("calls", []) or []:
            if call.get("subject_id") not in subjects:
                raise ValueError(
                    f"plan {key} calls unknown subject {call.get('subject_id')!r}; "
                    f"accepted subjects are {sorted(subjects)}")
        prior = plan.get("supersedes_version")
        if prior is not None and _plan_key(family, int(prior)) not in plans:
            raise ValueError(
                f"plan {key} supersedes version {prior} which is not present for family {family!r}")

    for day_code, budget in budgets.items():
        for field in ("budget_amount", "cast_cost_amount", "crew_cost_amount",
                      "location_cost_amount", "other_cost_amount"):
            try:
                Decimal(str(budget.get(field)))
            except (InvalidOperation, TypeError):
                raise ValueError(
                    f"budget day {day_code} field {field} must be a decimal USD string, "
                    f"got {budget.get(field)!r}")


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class CallSheetOpt:
    """Unit production manager's turnaround, weather-window and budget console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- small internal helpers -------------------------------------------- #
    def _local_tz(self):
        return datetime.fromisoformat("2000-01-01T00:00:00" + self.config.utc_offset).tzinfo

    def _local_instant(self, date_local: str, hhmm: str) -> datetime:
        parsed = _parse_date(date_local, "date_local")
        hour, minute = _parse_hhmm(hhmm, "time")
        return datetime(parsed.year, parsed.month, parsed.day, hour, minute, tzinfo=self._local_tz())

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _production_exists(self, production_id: str) -> bool:
        if any(s.production_id == production_id for s in self.config.subjects.values()):
            return True
        if any(b.production_id == production_id for b in self.config.budget_days.values()):
            return True
        if any(p.production_id == production_id for p in self.config.plans.values()):
            return True
        return any(s.production_id == production_id for s in self.config.scenes.values())

    def _work_day_date(self, production_id: str, work_day_code: str) -> Optional[str]:
        budget = self.config.budget_days.get(work_day_code)
        if budget is not None and budget.production_id == production_id:
            return budget.date_local
        for plan in sorted(self.config.plans.values(), key=lambda p: (p.plan_id, p.version)):
            if plan.production_id == production_id and plan.work_day_code == work_day_code:
                return plan.date_local
        return None

    def _work_day_exists(self, production_id: str, work_day_code: str) -> bool:
        if self._work_day_date(production_id, work_day_code) is not None:
            return True
        return any(s.production_id == production_id and s.work_day_code == work_day_code
                   for s in self.config.scenes.values())

    def _day_scenes(self, production_id: str, work_day_code: str) -> Dict[str, StripboardScene]:
        return {s.scene_id: s for s in self.config.scenes.values()
                if s.production_id == production_id and s.work_day_code == work_day_code}

    def _window_for(self, location_id: str, date_local: str) -> Optional[LocationWindow]:
        for window in self.config.location_windows.values():
            if window.location_id == location_id and window.date_local == date_local:
                return window
        return None

    def _plans_for_family(self, plan_id: str) -> List[CallSheetPlan]:
        return sorted((p for p in self.config.plans.values() if p.plan_id == plan_id),
                      key=lambda p: p.version)

    def _find_plan(self, plan_id: str, version: Optional[int]) -> CallSheetPlan:
        family = self._plans_for_family(plan_id)
        if not family:
            raise _Refusal("NOT_FOUND", f"Plan family {plan_id} not found", "plan_id")
        if version is None:
            return family[-1]
        for plan in family:
            if plan.version == version:
                return plan
        raise _Refusal("NOT_FOUND", f"Plan version {version} not found for {plan_id}", "version")

    def _policy_for(self, union_code: str) -> TurnaroundPolicy:
        policy = self.config.turnaround_policies.get(union_code)
        if policy is None:
            raise _Refusal("NOT_FOUND", f"Unknown union policy {union_code}", "union_code")
        return policy

    # -- scheduling --------------------------------------------------------- #
    def _schedule(self, production_id: str, work_day_code: str, date_local: str,
                  scene_order: List[str], crew_call_local: str):
        scenes = self._day_scenes(production_id, work_day_code)
        tz = self._local_tz()
        cursor = self._local_instant(date_local, crew_call_local)
        slots: List[dict] = []
        blockers: List[dict] = []
        for scene_id in scene_order:
            scene = scenes.get(scene_id)
            if scene is None:
                blockers.append({"code": "UNKNOWN_SCENE",
                                 "message": f"scene {scene_id} is not on the {work_day_code} stripboard"})
                continue
            duration = scene.setup_minutes + scene.shoot_minutes
            start = cursor
            window = None
            needs_window = scene.int_ext == "EXT" and (
                scene.tod_requirement == "GOLDEN_HOUR" or scene.weather_dependent)
            if needs_window:
                window = self._window_for(scene.location_id, date_local)
                if window is None:
                    blockers.append({
                        "code": "WINDOW_MISSING",
                        "message": (f"scene {scene.scene_id} needs a scouted window for "
                                    f"{scene.location_id} on {date_local}")})
                else:
                    window_start = self._local_instant(date_local, window.window_start_local)
                    if start < window_start:
                        start = window_start
            end = start + timedelta(minutes=duration)
            slot = {
                "scene_id": scene.scene_id,
                "location_id": scene.location_id,
                "start": start,
                "end": end,
                "start_local": start.astimezone(tz).strftime("%H:%M"),
                "end_local": end.astimezone(tz).strftime("%H:%M"),
                "duration_minutes": duration,
                "window": window,
                "fit": None,
            }
            if window is not None:
                window_start = self._local_instant(date_local, window.window_start_local)
                window_end = self._local_instant(date_local, window.window_end_local)
                inside = self._overlap_minutes(start, end, window_start, window_end)
                sky_ok = window.sky in ACCEPTED_SKY
                wind_ok = _need_decimal(window.wind_kt, "wind_kt") <= _need_decimal(window.wind_limit_kt, "wind_limit_kt")
                fit = {
                    "scene_id": scene.scene_id,
                    "location_id": window.location_id,
                    "slot_start_local": slot["start_local"],
                    "slot_end_local": slot["end_local"],
                    "window_start_local": window.window_start_local,
                    "window_end_local": window.window_end_local,
                    "minutes_inside_window": inside,
                    "minutes_outside_window": duration - inside,
                    "sky": window.sky,
                    "sky_status": "ACCEPTED" if sky_ok else "BLOCKED",
                    "wind_kt": window.wind_kt,
                    "wind_limit_kt": window.wind_limit_kt,
                    "wind_status": "ACCEPTED" if wind_ok else "BLOCKED",
                    "fits": bool(duration - inside == 0 and sky_ok and wind_ok),
                }
                slot["fit"] = fit
                if not fit["fits"]:
                    blockers.append({
                        "code": "WINDOW_MISSFIT",
                        "message": (f"scene {scene.scene_id} slot {slot['start_local']}-{slot['end_local']} "
                                    f"does not fit {window.location_id} window "
                                    f"{window.window_start_local}-{window.window_end_local} with "
                                    f"sky {window.sky} and wind {window.wind_kt} kt")})
            slots.append(slot)
            cursor = end
        return slots, blockers

    @staticmethod
    def _overlap_minutes(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> int:
        low = max(a_start, b_start)
        high = min(a_end, b_end)
        if high <= low:
            return 0
        return int((high - low).total_seconds() // 60)

    def _cast_timeline(self, slots: List[dict], scenes: Dict[str, StripboardScene]) -> Dict[str, dict]:
        timeline: Dict[str, dict] = {}
        for slot in slots:
            scene = scenes.get(slot["scene_id"])
            if scene is None:
                continue
            for subject_id in scene.cast_required:
                entry = timeline.setdefault(subject_id, {"scenes": []})
                entry["scenes"].append(slot)
        for subject_id, entry in timeline.items():
            ordered = entry["scenes"]
            first = min(s["start"] for s in ordered)
            last = max(s["end"] for s in ordered)
            worked = sum(s["duration_minutes"] for s in ordered)
            call = first - timedelta(minutes=MAKEUP_MINUTES)
            idle = int((last - call).total_seconds() // 60) - worked - MAKEUP_MINUTES
            entry["call"] = call
            entry["wrap"] = last
            entry["idle_minutes"] = max(0, idle)
            entry["last_location_id"] = max(ordered, key=lambda s: s["end"])["location_id"]
            entry["scene_ids"] = [s["scene_id"] for s in ordered]
        return timeline

    # -- turnaround analysis ------------------------------------------------ #
    def _governing_wrap(self, subject_id: str, work_day_code: str, call_at: datetime):
        best = None
        for event in self.config.wrap_events.values():
            if event.subject_id != subject_id or event.status != "ACTIVE":
                continue
            if event.work_day_code == work_day_code:
                continue
            wrap_instant = _parse_instant(event.wrap_at, "wrap_at")
            if wrap_instant > call_at:
                continue
            if best is None or wrap_instant > best[0]:
                best = (wrap_instant, event)
        return best

    def _turnaround_for(self, subject: ScheduleSubject, work_day_code: str,
                        call_local: str, date_local: str) -> dict:
        call_at = self._local_instant(date_local, call_local)
        policy = self._policy_for(subject.union_code)
        required = _need_decimal(policy.min_rest_hours, "min_rest_hours")
        governing = self._governing_wrap(subject.subject_id, work_day_code, call_at)
        if governing is None:
            if required <= 0:
                return {"subject_id": subject.subject_id, "governing": None,
                        "rest_hours": None, "required_hours": _hours_str(required),
                        "shortfall_hours": "0.00", "compliant": True,
                        "penalty_exposure_amount": None, "call_at": call_at}
            return {"subject_id": subject.subject_id, "governing": None,
                    "rest_hours": None, "required_hours": _hours_str(required),
                    "shortfall_hours": None, "compliant": False,
                    "penalty_exposure_amount": None, "call_at": call_at}
        wrap_instant, event = governing
        rest = _delta_hours(call_at - wrap_instant)
        shortfall = required - rest
        compliant = rest >= required
        penalty = None
        if not compliant:
            day_rate = _need_decimal(subject.day_rate_amount, "day_rate_amount")
            ot_rate = _need_decimal(subject.ot_hourly_rate_amount, "ot_hourly_rate_amount")
            penalty = _money(day_rate + shortfall * ot_rate)
        return {"subject_id": subject.subject_id, "governing": event,
                "rest_hours": _hours_str(rest), "required_hours": _hours_str(required),
                "shortfall_hours": _hours_str(max(Decimal("0"), shortfall)),
                "compliant": compliant, "penalty_exposure_amount": penalty,
                "call_at": call_at, "rest_exact": rest}

    # -- validation gate ---------------------------------------------------- #
    def _gate(self, production_id: str, work_day_code: str, date_local: str,
              scene_order: List[str], calls: List[PlanCall], crew_call_local: str) -> dict:
        scenes = self._day_scenes(production_id, work_day_code)
        violations: List[dict] = []
        coverage = {"missing": [], "duplicate": [], "unknown": []}

        seen: List[str] = []
        for scene_id in scene_order:
            if scene_id not in scenes:
                if scene_id not in coverage["unknown"]:
                    coverage["unknown"].append(scene_id)
            if scene_id in seen:
                if scene_id not in coverage["duplicate"]:
                    coverage["duplicate"].append(scene_id)
            seen.append(scene_id)
        coverage["missing"] = [sid for sid in sorted(scenes) if sid not in seen]
        scene_coverage_ok = not (coverage["missing"] or coverage["duplicate"] or coverage["unknown"])
        if coverage["unknown"]:
            violations.append({"type": "SCENE_COVERAGE", "field": "scene_order",
                               "message": f"unknown scenes {coverage['unknown']}"})
        if coverage["missing"]:
            violations.append({"type": "SCENE_COVERAGE", "field": "scene_order",
                               "message": f"scenes missing from plan {coverage['missing']}"})
        if coverage["duplicate"]:
            violations.append({"type": "SCENE_COVERAGE", "field": "scene_order",
                               "message": f"scenes scheduled more than once {coverage['duplicate']}"})

        known_locations = {s.location_id for s in scenes.values()}
        known_locations.update(w.location_id for w in self.config.location_windows.values())

        ordered_slice = [sid for sid in seen if sid in scenes]
        slots, schedule_blockers = self._schedule(production_id, work_day_code, date_local,
                                                  ordered_slice, crew_call_local)
        slot_by_scene = {slot["scene_id"]: slot for slot in slots}
        window_fits = [slot["fit"] for slot in slots if slot["fit"] is not None]

        weather_ok = True
        for blocker in schedule_blockers:
            weather_ok = False
            violations.append({"type": "WEATHER_WINDOW", "field": "scene_order",
                               "code": blocker["code"], "message": blocker["message"]})
        for fit in window_fits:
            if not fit["fits"]:
                weather_ok = False

        covered = {}
        for call in calls:
            subject = self.config.subjects.get(call.subject_id)
            if subject is None:
                violations.append({"type": "UNKNOWN_SUBJECT", "field": "calls",
                                   "subject_id": call.subject_id,
                                   "message": f"call names unknown subject {call.subject_id}"})
                continue
            if subject.production_id != production_id:
                violations.append({"type": "UNKNOWN_SUBJECT", "field": "calls",
                                   "subject_id": call.subject_id,
                                   "message": f"subject {call.subject_id} belongs to {subject.production_id}"})
                continue
            if call.location_id not in known_locations:
                violations.append({"type": "UNKNOWN_LOCATION", "field": "calls",
                                   "subject_id": call.subject_id,
                                   "message": f"call location {call.location_id} is not a known location"})
            try:
                _parse_hhmm(call.call_local, "call_local")
            except _Refusal as exc:
                violations.append({"type": "CALL_TIME", "field": "calls",
                                   "subject_id": call.subject_id, "message": exc.message})
                continue
            if subject.kind == "CREW":
                if call.scene_ids:
                    violations.append({"type": "CREW_CALL_SCENES", "field": "calls",
                                       "subject_id": call.subject_id,
                                       "message": "a crew call covers the day and cannot claim scenes"})
                continue
            if not call.scene_ids:
                violations.append({"type": "UNCOVERED_CAST", "field": "calls",
                                   "subject_id": call.subject_id,
                                   "message": f"cast call for {call.subject_id} lists no scenes"})
            for scene_id in call.scene_ids:
                scene = scenes.get(scene_id)
                if scene is None:
                    violations.append({"type": "UNKNOWN_SCENE", "field": "calls",
                                       "subject_id": call.subject_id,
                                       "message": f"call lists scene {scene_id} that is not on the stripboard"})
                    continue
                if scene_id not in seen:
                    violations.append({"type": "SCENE_COVERAGE", "field": "calls",
                                       "subject_id": call.subject_id,
                                       "message": f"call lists scene {scene_id} that is not in scene_order"})
                if subject.subject_id not in scene.cast_required:
                    violations.append({"type": "CALL_SCENE_MISMATCH", "field": "calls",
                                       "subject_id": call.subject_id,
                                       "message": (f"scene {scene_id} does not require "
                                                   f"{subject.subject_id}")})
                covered.setdefault(scene_id, set()).add(subject.subject_id)
        for scene_id, scene in scenes.items():
            for cast_id in scene.cast_required:
                if cast_id not in covered.get(scene_id, set()):
                    violations.append({"type": "UNCOVERED_CAST", "field": "calls",
                                       "subject_id": cast_id,
                                       "message": f"scene {scene_id} requires {cast_id} but no call covers it"})

        ordering_ok = True
        turnaround_ok = True
        rest_hours: Dict[str, str] = {}
        wrap_ids: Dict[str, str] = {}
        ot_hours: Dict[str, str] = {}
        derived: List[dict] = []
        last_end = max((slot["end"] for slot in slots), default=None)

        for call in calls:
            subject = self.config.subjects.get(call.subject_id)
            if subject is None:
                continue
            call_at = self._local_instant(date_local, call.call_local)
            call_slots = [slot_by_scene[sid] for sid in call.scene_ids if sid in slot_by_scene]
            if call_slots:
                first_start = min(s["start"] for s in call_slots)
                wrap_at = max(s["end"] for s in call_slots)
            else:
                first_start = None
                wrap_at = last_end
            if wrap_at is not None:
                span = _delta_hours(wrap_at - call_at)
                ot = max(Decimal("0"), span - SCHEDULED_DAY_HOURS)
                ot_hours[call.subject_id] = _hours_str(ot)
                if call_at > wrap_at:
                    ordering_ok = False
                    violations.append({"type": "CALL_ORDERING", "field": "calls",
                                       "subject_id": call.subject_id,
                                       "message": (f"call {call.call_local} is after the derived "
                                                   f"wrap {wrap_at.astimezone(self._local_tz()).strftime('%H:%M')}")})
                if first_start is not None and call_at > first_start:
                    ordering_ok = False
                    violations.append({"type": "CALL_ORDERING", "field": "calls",
                                       "subject_id": call.subject_id,
                                       "message": (f"call {call.call_local} is after the first scene start "
                                                   f"{first_start.astimezone(self._local_tz()).strftime('%H:%M')}")})
            analysis = self._turnaround_for(subject, work_day_code, call.call_local, date_local)
            if analysis["rest_hours"] is not None:
                rest_hours[call.subject_id] = analysis["rest_hours"]
            if analysis["governing"] is not None:
                wrap_ids[call.subject_id] = analysis["governing"].wrap_event_id
            if not analysis["compliant"]:
                turnaround_ok = False
                if analysis["governing"] is None:
                    violations.append({"type": "TURNAROUND_UNVERIFIED", "field": "calls",
                                       "subject_id": call.subject_id,
                                       "message": f"no active wrap evidence to verify rest for {call.subject_id}"})
                else:
                    violations.append({
                        "type": "TURNAROUND", "field": "calls",
                        "subject_id": call.subject_id,
                        "message": (f"rest {analysis['rest_hours']}h is below required "
                                    f"{analysis['required_hours']}h"),
                        "shortfall_hours": analysis["shortfall_hours"],
                        "penalty_exposure_amount": analysis["penalty_exposure_amount"]})
            derived.append({
                "subject_id": call.subject_id,
                "call_local": call.call_local,
                "call_at": call_at.isoformat(),
                "estimated_wrap_local": (wrap_at.astimezone(self._local_tz()).strftime("%H:%M")
                                         if wrap_at is not None else None),
                "location_id": call.location_id,
                "scene_ids": list(call.scene_ids),
            })

        budget = self.config.budget_days.get(work_day_code)
        cast_cost = Decimal("0")
        seen_cast = []
        for call in calls:
            subject = self.config.subjects.get(call.subject_id)
            if subject is None or subject.kind != "CAST" or subject.subject_id in seen_cast:
                continue
            seen_cast.append(subject.subject_id)
            entry = next((d for d in derived if d["subject_id"] == subject.subject_id), None)
            wrap_dt = None
            if entry is not None and entry["estimated_wrap_local"] is not None:
                wrap_dt = self._local_instant(date_local, entry["estimated_wrap_local"])
            day_rate = _need_decimal(subject.day_rate_amount, "day_rate_amount")
            ot_rate = _need_decimal(subject.ot_hourly_rate_amount, "ot_hourly_rate_amount")
            ot = Decimal("0")
            if wrap_dt is not None:
                span = _delta_hours(wrap_dt - self._local_instant(date_local, entry["call_local"]))
                ot = max(Decimal("0"), span - SCHEDULED_DAY_HOURS)
            cast_cost += day_rate + ot * ot_rate
        crew_cost = sum((_need_decimal(s.day_rate_amount, "day_rate_amount")
                         for s in self.config.subjects.values()
                         if s.production_id == production_id and s.kind == "CREW"), Decimal("0"))
        location_cost = _need_decimal(budget.location_cost_amount, "location_cost_amount") if budget else Decimal("0")
        other_cost = _need_decimal(budget.other_cost_amount, "other_cost_amount") if budget else Decimal("0")
        total = cast_cost + crew_cost + location_cost + other_cost

        valid = bool(scene_coverage_ok and ordering_ok and turnaround_ok and weather_ok and not violations)
        return {
            "valid": valid,
            "checks": {
                "scene_coverage": scene_coverage_ok,
                "call_ordering": ordering_ok,
                "turnaround": turnaround_ok,
                "weather_windows": weather_ok,
                "cost": True,
            },
            "violations": violations,
            "window_fits": window_fits,
            "coverage": coverage,
            "cost_preview": {"total_amount": _money(total),
                             "ot_hours_by_subject": dict(sorted(ot_hours.items()))},
            "rest_hours_by_subject": dict(sorted(rest_hours.items())),
            "wrap_event_ids": dict(sorted(wrap_ids.items())),
            "overtime_hours_by_subject": dict(sorted(ot_hours.items())),
            "derived_calls": derived,
            "slots": slots,
            "total_amount": _money(total),
        }

    # -- plan presentation -------------------------------------------------- #
    def _plan_payload(self, plan: CallSheetPlan) -> dict:
        crew_call_local = plan.validation_snapshot.crew_call_local or "07:00"
        try:
            slots, _ = self._schedule(plan.production_id, plan.work_day_code, plan.date_local,
                                      plan.scene_order, crew_call_local)
        except _Refusal:
            slots = []
        tz = self._local_tz()
        end_by_scene = {slot["scene_id"]: slot["end"] for slot in slots}
        last_end = max((slot["end"] for slot in slots), default=None)
        calls = []
        for call in plan.calls:
            ends = [end_by_scene[sid] for sid in call.scene_ids if sid in end_by_scene]
            wrap_dt = max(ends) if ends else last_end
            calls.append({
                "subject_id": call.subject_id,
                "call_local": call.call_local,
                "call_at": self._local_instant(plan.date_local, call.call_local).isoformat(),
                "estimated_wrap_local": (wrap_dt.astimezone(tz).strftime("%H:%M")
                                         if wrap_dt is not None else None),
                "location_id": call.location_id,
                "scene_ids": list(call.scene_ids),
            })
        return {
            "success": True,
            "plan_id": plan.plan_id,
            "version": plan.version,
            "production_id": plan.production_id,
            "work_day_code": plan.work_day_code,
            "date_local": plan.date_local,
            "status": plan.status,
            "scene_order": list(plan.scene_order),
            "calls": calls,
            "forced_call_penalties": [dict(p.model_dump()) for p in plan.forced_call_penalties],
            "supersedes_version": plan.supersedes_version,
            "reason": plan.reason,
            "issued_at": plan.issued_at,
            "evidence_stale": plan.evidence_stale,
            "validation_snapshot": plan.validation_snapshot.model_dump(),
            "created_at": plan.created_at,
        }

    @staticmethod
    def _plan_summary(plan: CallSheetPlan) -> dict:
        return {
            "plan_id": plan.plan_id,
            "version": plan.version,
            "status": plan.status,
            "work_day_code": plan.work_day_code,
            "date_local": plan.date_local,
            "evidence_stale": plan.evidence_stale,
            "issued_at": plan.issued_at,
        }

    def _subject_payload(self, subject: ScheduleSubject) -> dict:
        return {
            "subject_id": subject.subject_id,
            "display_name": subject.display_name,
            "kind": subject.kind,
            "union_code": subject.union_code,
            "day_rate_amount": subject.day_rate_amount,
            "ot_hourly_rate_amount": subject.ot_hourly_rate_amount,
        }

    def _window_payload(self, window: LocationWindow) -> dict:
        return {
            "location_id": window.location_id,
            "name": window.name,
            "date_local": window.date_local,
            "window_start_local": window.window_start_local,
            "window_end_local": window.window_end_local,
            "sky": window.sky,
            "wind_kt": window.wind_kt,
            "wind_limit_kt": window.wind_limit_kt,
            "temp_f": window.temp_f,
            "is_daylight_dependent": window.is_daylight_dependent,
            "source_note": window.source_note,
        }

    def _scene_payload(self, scene: StripboardScene) -> dict:
        return {
            "scene_id": scene.scene_id,
            "production_id": scene.production_id,
            "work_day_code": scene.work_day_code,
            "location_id": scene.location_id,
            "int_ext": scene.int_ext,
            "tod_requirement": scene.tod_requirement,
            "setup_minutes": scene.setup_minutes,
            "shoot_minutes": scene.shoot_minutes,
            "cast_required": list(scene.cast_required),
            "weather_dependent": scene.weather_dependent,
            "updated_at": scene.updated_at,
        }

    def _parse_calls(self, raw) -> List[PlanCall]:
        if not isinstance(raw, list):
            raise _Refusal("VALIDATION_ERROR", "calls must be an array of call objects", "calls")
        parsed: List[PlanCall] = []
        allowed = {"subject_id", "call_local", "location_id", "scene_ids"}
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise _Refusal("VALIDATION_ERROR", f"calls[{index}] must be an object", "calls")
            extra = sorted(set(item) - allowed)
            if extra:
                raise _Refusal("VALIDATION_ERROR",
                               f"calls[{index}] has unknown keys {extra}", "calls")
            for key in ("subject_id", "call_local", "location_id"):
                if key not in item:
                    raise _Refusal("VALIDATION_ERROR", f"calls[{index}] is missing {key}", "calls")
                _need_str(item[key], f"calls[{index}].{key}")
            scene_ids = item.get("scene_ids", [])
            if not isinstance(scene_ids, list) or any(not isinstance(s, str) or not s.strip()
                                                      for s in scene_ids):
                raise _Refusal("VALIDATION_ERROR",
                               f"calls[{index}].scene_ids must be an array of scene ids", "calls")
            parsed.append(PlanCall(subject_id=item["subject_id"], call_local=item["call_local"],
                                   location_id=item["location_id"], scene_ids=list(scene_ids)))
        if not parsed:
            raise _Refusal("VALIDATION_ERROR", "calls must contain at least one call", "calls")
        return parsed

    def _parse_scene_order(self, raw) -> List[str]:
        if not isinstance(raw, list) or any(not isinstance(s, str) or not s.strip() for s in raw):
            raise _Refusal("VALIDATION_ERROR", "scene_order must be an array of scene ids", "scene_order")
        if not raw:
            raise _Refusal("VALIDATION_ERROR", "scene_order must contain at least one scene", "scene_order")
        return list(raw)

    def _next_wrap_id(self) -> Tuple[str, int]:
        highest = 0
        for wrap_id in self.config.wrap_events:
            if wrap_id.startswith("WRAP-"):
                suffix = wrap_id[5:]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        number = max(highest, int(self.config.wrap_seq)) + 1
        while f"WRAP-{number:04d}" in self.config.wrap_events:
            number += 1
        return f"WRAP-{number:04d}", number

    def _mark_stale_wrap(self, wrap_event_id: str) -> List[dict]:
        stale = []
        for plan in sorted(self.config.plans.values(), key=lambda p: (p.plan_id, p.version)):
            if wrap_event_id in set(plan.validation_snapshot.wrap_event_ids.values()):
                plan.evidence_stale = True
                stale.append({"plan_id": plan.plan_id, "version": plan.version})
        return stale

    # ------------------------------------------------------------------ #
    # read tools
    # ------------------------------------------------------------------ #
    @tool
    def list_schedule_subjects(self, production_id: str) -> dict:
        """List the fixed cast and crew roster with the rates used by turnaround and budget maths.

        Args:
            production_id: Production identifier, PROD-2026-NOCTURNE.

        Returns:
            Object with production_id and subjects ordered by subject_id, each with display_name,
            kind, union_code, day_rate_amount and ot_hourly_rate_amount in USD.
        """
        try:
            production_id = _need_str(production_id, "production_id")
            if not self._production_exists(production_id):
                raise _Refusal("NOT_FOUND", f"Production {production_id} not found", "production_id")
            rows = [self._subject_payload(s)
                    for s in sorted(self.config.subjects.values(), key=lambda x: x.subject_id)
                    if s.production_id == production_id]
            return {"success": True, "production_id": production_id, "subjects": rows}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_call_sheet_plan(self, plan_id: str, version: Optional[int] = None) -> dict:
        """Read a call-sheet plan version, or the latest version when version is omitted.

        Args:
            plan_id: Plan family identifier, e.g. CS-2026-0810-A.
            version: Plan version; omit to read the latest version of the family.

        Returns:
            The plan with status, scene_order, calls (call_local plus derived estimated_wrap_local),
            forced_call_penalties, supersedes_version, issued_at, evidence_stale and validation_snapshot.
        """
        try:
            plan_id = _need_str(plan_id, "plan_id")
            if version is not None:
                version = _need_int(version, "version", minimum=1)
            plan = self._find_plan(plan_id, version)
            return self._plan_payload(plan)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_call_sheet_plans(self, production_id: str, work_day_code: Optional[str] = None,
                              status: Optional[Literal["DRAFT", "ISSUED", "SUPERSEDED"]] = None) -> dict:
        """List plan families and versions for a production, ordered by plan id then version descending.

        Args:
            production_id: Production identifier, PROD-2026-NOCTURNE.
            work_day_code: Optional work-day filter such as DAY-19.
            status: Optional status filter: DRAFT, ISSUED or SUPERSEDED.

        Returns:
            Object with plans rows (plan_id, version, status, work_day_code, date_local,
            evidence_stale, issued_at) newest version first.
        """
        try:
            production_id = _need_str(production_id, "production_id")
            if not self._production_exists(production_id):
                raise _Refusal("NOT_FOUND", f"Production {production_id} not found", "production_id")
            if work_day_code is not None:
                work_day_code = _need_str(work_day_code, "work_day_code")
            if status is not None:
                if status not in ("DRAFT", "ISSUED", "SUPERSEDED"):
                    raise _Refusal("VALIDATION_ERROR",
                                   "status must be DRAFT, ISSUED or SUPERSEDED", "status")
            rows = []
            for plan in self.config.plans.values():
                if plan.production_id != production_id:
                    continue
                if work_day_code is not None and plan.work_day_code != work_day_code:
                    continue
                if status is not None and plan.status != status:
                    continue
                rows.append(self._plan_summary(plan))
            rows.sort(key=lambda r: (r["plan_id"], -r["version"]))
            return {"success": True, "production_id": production_id, "plans": rows}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_stripboard(self, production_id: str, work_day_code: str) -> dict:
        """Read the day's schedulable scenes plus the scouted windows their locations need.

        Args:
            production_id: Production identifier, PROD-2026-NOCTURNE.
            work_day_code: Work day, e.g. DAY-19.

        Returns:
            Object with scenes ordered by scene_id (durations, cast_required, tod_requirement,
            weather_dependent) and location_windows for the referenced locations on that date.
        """
        try:
            production_id = _need_str(production_id, "production_id")
            work_day_code = _need_str(work_day_code, "work_day_code")
            if not self._production_exists(production_id):
                raise _Refusal("NOT_FOUND", f"Production {production_id} not found", "production_id")
            scenes = self._day_scenes(production_id, work_day_code)
            if not scenes:
                raise _Refusal("NOT_FOUND", "No stripboard for this work day", "work_day_code")
            date_local = self._work_day_date(production_id, work_day_code)
            locations = sorted({s.location_id for s in scenes.values()})
            windows = []
            if date_local is not None:
                for location_id in locations:
                    window = self._window_for(location_id, date_local)
                    if window is not None and window.production_id == production_id:
                        windows.append(self._window_payload(window))
            return {
                "success": True,
                "production_id": production_id,
                "work_day_code": work_day_code,
                "date_local": date_local,
                "scenes": [self._scene_payload(scenes[sid]) for sid in sorted(scenes)],
                "location_windows": windows,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def get_turnaround_policy(self, union_code: Literal["SAG-AFTRA", "IATSE", "NON_UNION"]) -> dict:
        """Read the read-only rest obligation and forced-call basis for one union code.

        Args:
            union_code: SAG-AFTRA, IATSE or NON_UNION.

        Returns:
            Object with union_code, min_rest_hours, penalty_basis, applies_to, source_citation and
            the verified flag for the rest rule.
        """
        try:
            union_code = _need_str(union_code, "union_code")
            policy = self._policy_for(union_code)
            return {
                "success": True,
                "union_code": policy.union_code,
                "min_rest_hours": policy.min_rest_hours,
                "penalty_basis": policy.penalty_basis,
                "applies_to": policy.applies_to,
                "source_citation": policy.source_citation,
                "verified": policy.verified,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def list_wrap_events(self, production_id: str, subject_id: Optional[str] = None,
                         work_day_code: Optional[str] = None) -> dict:
        """List recorded wraps with their ACTIVE/SUPERSEDED status and correction lineage.

        Args:
            production_id: Production identifier, PROD-2026-NOCTURNE.
            subject_id: Optional subject filter such as CAST-101.
            work_day_code: Optional work-day filter such as DAY-18.

        Returns:
            Object with wrap_events ordered by wrap_event_id, including wrap_at, source, status,
            supersedes_wrap_event_id and superseded_by_wrap_event_id.
        """
        try:
            production_id = _need_str(production_id, "production_id")
            if not self._production_exists(production_id):
                raise _Refusal("NOT_FOUND", f"Production {production_id} not found", "production_id")
            if subject_id is not None:
                subject_id = _need_str(subject_id, "subject_id")
                if subject_id not in self.config.subjects:
                    raise _Refusal("NOT_FOUND", f"Unknown subject {subject_id}", "subject_id")
            if work_day_code is not None:
                work_day_code = _need_str(work_day_code, "work_day_code")
            rows = []
            for event in sorted(self.config.wrap_events.values(), key=lambda e: e.wrap_event_id):
                if event.production_id != production_id:
                    continue
                if subject_id is not None and event.subject_id != subject_id:
                    continue
                if work_day_code is not None and event.work_day_code != work_day_code:
                    continue
                rows.append(event.model_dump())
            return {"success": True, "production_id": production_id, "wrap_events": rows}
        except _Refusal as exc:
            return exc.payload()

    @tool
    def check_turnaround_violations(self, plan_id: str, version: Optional[int] = None) -> dict:
        """Measure every called subject's rest between the governing active wrap and the plan call.

        Args:
            plan_id: Plan family identifier, e.g. CS-2026-0810-A.
            version: Plan version; omit to check the latest version.

        Returns:
            Object with compliant, citable, evidence_stale, per-call rest hours and violations naming
            the wrap event, shortfall and simulator-policy penalty exposure.
        """
        try:
            plan_id = _need_str(plan_id, "plan_id")
            if version is not None:
                version = _need_int(version, "version", minimum=1)
            plan = self._find_plan(plan_id, version)
            violations = []
            calls_out = []
            unverified = []
            all_compliant = True
            for call in plan.calls:
                subject = self.config.subjects.get(call.subject_id)
                if subject is None:
                    all_compliant = False
                    unverified.append({"subject_id": call.subject_id,
                                       "reason": "subject is not on the roster"})
                    continue
                analysis = self._turnaround_for(subject, plan.work_day_code,
                                                call.call_local, plan.date_local)
                calls_out.append({"subject_id": call.subject_id,
                                  "call_local": call.call_local,
                                  "rest_hours": analysis["rest_hours"],
                                  "required_hours": analysis["required_hours"],
                                  "compliant": analysis["compliant"]})
                if not analysis["compliant"]:
                    all_compliant = False
                    if analysis["governing"] is None:
                        unverified.append({"subject_id": call.subject_id,
                                           "reason": "no active wrap event precedes the call"})
                        continue
                    event = analysis["governing"]
                    violations.append({
                        "subject_id": call.subject_id,
                        "display_name": subject.display_name,
                        "union_code": subject.union_code,
                        "governing_wrap_event_id": event.wrap_event_id,
                        "work_day_code": event.work_day_code,
                        "wrap_at": event.wrap_at,
                        "call_local": call.call_local,
                        "call_at": analysis["call_at"].isoformat(),
                        "rest_hours": analysis["rest_hours"],
                        "required_hours": analysis["required_hours"],
                        "shortfall_hours": analysis["shortfall_hours"],
                        "compliant": False,
                        "penalty_exposure_amount": analysis["penalty_exposure_amount"],
                        "penalty_basis": "simulator_policy",
                    })
            acknowledged = {p.subject_id for p in plan.forced_call_penalties}
            citable = bool(plan.status == "ISSUED" and not plan.evidence_stale
                           and (all_compliant
                                or all(v["subject_id"] in acknowledged for v in violations)))
            return {
                "success": True,
                "plan_id": plan.plan_id,
                "version": plan.version,
                "status": plan.status,
                "compliant": all_compliant,
                "citable": citable,
                "evidence_stale": plan.evidence_stale,
                "violations": violations,
                "calls": calls_out,
                "unverified_subjects": unverified,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def evaluate_shoot_weather_window(self, location_id: str, date_local: str,
                                      proposed_start_local: str, duration_minutes: int,
                                      tod_requirement: Optional[Literal["GOLDEN_HOUR", "DAY", "NIGHT", "ANY"]] = "ANY") -> dict:
        """Test whether a proposed exterior slot fits the scouted daylight, sky and wind window.

        Args:
            location_id: LocationWindow id, e.g. LOC-PIER9.
            date_local: Local calendar date in YYYY-MM-DD form, e.g. 2026-08-10.
            proposed_start_local: Proposed local start time in HH:MM.
            duration_minutes: Whole minutes of setup plus shoot for the exterior scene.
            tod_requirement: GOLDEN_HOUR, DAY, NIGHT or ANY; defaults to ANY.

        Returns:
            Object with the window bounds, slot bounds, minutes inside and outside, sky and wind
            status, the fits flag and any blockers.
        """
        try:
            location_id = _need_str(location_id, "location_id")
            _parse_date(date_local, "date_local")
            start_hour, start_minute = _parse_hhmm(proposed_start_local, "proposed_start_local")
            duration_minutes = _need_int(duration_minutes, "duration_minutes", minimum=1, maximum=1440)
            if tod_requirement is None:
                tod_requirement = "ANY"
            if tod_requirement not in ("GOLDEN_HOUR", "DAY", "NIGHT", "ANY"):
                raise _Refusal("VALIDATION_ERROR",
                               "tod_requirement must be GOLDEN_HOUR, DAY, NIGHT or ANY",
                               "tod_requirement")
            window = self._window_for(location_id, date_local)
            if window is None:
                raise _Refusal("NOT_FOUND", "No location window for this date", "location_id")
            tz = self._local_tz()
            parsed = _parse_date(date_local, "date_local")
            start = datetime(parsed.year, parsed.month, parsed.day, start_hour, start_minute, tzinfo=tz)
            end = start + timedelta(minutes=duration_minutes)
            window_start = self._local_instant(date_local, window.window_start_local)
            window_end = self._local_instant(date_local, window.window_end_local)
            window_minutes = int((window_end - window_start).total_seconds() // 60)
            inside = self._overlap_minutes(start, end, window_start, window_end)
            outside = duration_minutes - inside
            sky_ok = window.sky in ACCEPTED_SKY
            wind_ok = _need_decimal(window.wind_kt, "wind_kt") <= _need_decimal(window.wind_limit_kt, "wind_limit_kt")
            blockers = []
            if outside > 0:
                blockers.append({"code": "OUTSIDE_WINDOW",
                                 "message": (f"slot {start.strftime('%H:%M')}-{end.strftime('%H:%M')} "
                                             f"runs {outside} minutes outside the "
                                             f"{window.window_start_local}-{window.window_end_local} window")})
            if not sky_ok:
                blockers.append({"code": "SKY_BLOCKED",
                                 "message": f"scouted sky {window.sky} is outside the accepted set"})
            if not wind_ok:
                blockers.append({"code": "WIND_BLOCKED",
                                 "message": (f"wind {window.wind_kt} kt exceeds the "
                                             f"{window.wind_limit_kt} kt operating limit")})
            if tod_requirement == "NIGHT":
                blockers.append({"code": "NO_NIGHT_WINDOW",
                                 "message": "no night window is scouted for this location and date"})
            return {
                "success": True,
                "location_id": window.location_id,
                "date_local": window.date_local,
                "window_start_local": window.window_start_local,
                "window_end_local": window.window_end_local,
                "window_minutes": window_minutes,
                "slot_start_local": start.strftime("%H:%M"),
                "slot_end_local": end.strftime("%H:%M"),
                "duration_minutes": duration_minutes,
                "minutes_inside_window": inside,
                "minutes_outside_window": outside,
                "sky": window.sky,
                "sky_status": "ACCEPTED" if sky_ok else "BLOCKED",
                "wind_kt": window.wind_kt,
                "wind_limit_kt": window.wind_limit_kt,
                "wind_status": "ACCEPTED" if wind_ok else "BLOCKED",
                "fits": not blockers,
                "blockers": blockers,
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def diff_call_sheet_plans(self, plan_id: str, from_version: int, to_version: int) -> dict:
        """Structurally diff two versions of a plan family so a downstream console can cite the change.

        Args:
            plan_id: Plan family identifier, e.g. CS-2026-0810-A.
            from_version: Earlier version number.
            to_version: Later version number.

        Returns:
            Object with status_change, scene_order moves/adds/removes, call_changes with call and
            derived wrap times, penalty_changes and unchanged evidence strings.
        """
        try:
            plan_id = _need_str(plan_id, "plan_id")
            from_version = _need_int(from_version, "from_version", minimum=1)
            to_version = _need_int(to_version, "to_version", minimum=1)
            before = self._find_plan(plan_id, from_version)
            after = self._find_plan(plan_id, to_version)
            before_calls = {c.subject_id: c for c in before.calls}
            after_calls = {c.subject_id: c for c in after.calls}
            before_payload = {c["subject_id"]: c for c in self._plan_payload(before)["calls"]}
            after_payload = {c["subject_id"]: c for c in self._plan_payload(after)["calls"]}

            moved = []
            for scene_id in before.scene_order:
                if scene_id in after.scene_order:
                    old_index = before.scene_order.index(scene_id)
                    new_index = after.scene_order.index(scene_id)
                    if old_index != new_index:
                        moved.append({"scene_id": scene_id, "from_index": old_index, "to_index": new_index})
            added = [sid for sid in after.scene_order if sid not in before.scene_order]
            removed = [sid for sid in before.scene_order if sid not in after.scene_order]

            call_changes = []
            for subject_id in sorted(set(before_calls) & set(after_calls)):
                old_call = before_payload[subject_id]
                new_call = after_payload[subject_id]
                if (old_call["call_local"] != new_call["call_local"]
                        or old_call["estimated_wrap_local"] != new_call["estimated_wrap_local"]
                        or old_call["location_id"] != new_call["location_id"]
                        or old_call["scene_ids"] != new_call["scene_ids"]):
                    call_changes.append({
                        "subject_id": subject_id,
                        "from_call_local": old_call["call_local"],
                        "to_call_local": new_call["call_local"],
                        "from_estimated_wrap_local": old_call["estimated_wrap_local"],
                        "to_estimated_wrap_local": new_call["estimated_wrap_local"],
                        "from_location_id": old_call["location_id"],
                        "to_location_id": new_call["location_id"],
                        "from_scene_ids": old_call["scene_ids"],
                        "to_scene_ids": new_call["scene_ids"],
                    })
            call_changes.extend({"subject_id": sid, "change": "added",
                                 "to_call_local": after_payload[sid]["call_local"]}
                                for sid in sorted(set(after_calls) - set(before_calls)))
            call_changes.extend({"subject_id": sid, "change": "removed",
                                 "from_call_local": before_payload[sid]["call_local"]}
                                for sid in sorted(set(before_calls) - set(after_calls)))

            before_pen = {p.subject_id: p for p in before.forced_call_penalties}
            after_pen = {p.subject_id: p for p in after.forced_call_penalties}
            penalty_changes = {
                "added": [after_pen[sid].model_dump() for sid in sorted(set(after_pen) - set(before_pen))],
                "removed": [before_pen[sid].model_dump() for sid in sorted(set(before_pen) - set(after_pen))],
            }

            unchanged = []
            if not added and not removed:
                unchanged.append("scene set unchanged")
            for fit in before.validation_snapshot.window_fits:
                for other in after.validation_snapshot.window_fits:
                    if (other.location_id == fit.location_id
                            and other.window_start_local == fit.window_start_local
                            and other.window_end_local == fit.window_end_local
                            and other.slot_start_local == fit.slot_start_local
                            and other.slot_end_local == fit.slot_end_local
                            and other.fits == fit.fits):
                        unchanged.append(f"{fit.location_id} window "
                                         f"{fit.window_start_local}-{fit.window_end_local}")
                        break

            return {
                "success": True,
                "plan_id": plan_id,
                "from_version": before.version,
                "to_version": after.version,
                "status_change": {"from": before.status, "to": after.status},
                "scene_order": {
                    "from": list(before.scene_order),
                    "to": list(after.scene_order),
                    "moved": moved,
                    "added": added,
                    "removed": removed,
                },
                "call_changes": call_changes,
                "penalty_changes": penalty_changes,
                "unchanged": unchanged,
            }
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------ #
    # analysis tools
    # ------------------------------------------------------------------ #
    @tool
    def solve_shoot_schedule(self, plan_id: str, base_version: Optional[int] = None,
                             crew_call_local: Optional[str] = "07:00") -> dict:
        """Propose a deterministic scene order and cast call that satisfies turnaround and the window.

        Args:
            plan_id: Base plan family, e.g. CS-2026-0810-A.
            base_version: Base plan version; omitted means the latest version.
            crew_call_local: Crew day start in local HH:MM; defaults to 07:00.

        Returns:
            Proposal with feasible, scene_order, calls, rest_hours_by_subject, window_fits,
            cast_idle_minutes and overtime; an infeasible result is a success with feasible false,
            empty schedule and per-constraint blockers. Never writes a plan.
        """
        try:
            plan_id = _need_str(plan_id, "plan_id")
            if base_version is not None:
                base_version = _need_int(base_version, "base_version", minimum=1)
            if crew_call_local is None:
                crew_call_local = "07:00"
            _parse_hhmm(crew_call_local, "crew_call_local")
            base_plan = self._find_plan(plan_id, base_version)
            production_id = base_plan.production_id
            work_day_code = base_plan.work_day_code
            date_local = base_plan.date_local
            scenes = self._day_scenes(production_id, work_day_code)
            scene_ids = sorted(scenes)
            if not scene_ids:
                raise _Refusal("NOT_FOUND", "No stripboard for this work day", "plan_id")
            if len(scene_ids) > SOLVER_SCENE_LIMIT:
                raise _Refusal("SCENE_LIMIT",
                               f"Solver supports at most {SOLVER_SCENE_LIMIT} scenes",
                               "plan_id", scene_count=len(scene_ids))

            tz = self._local_tz()
            parsed_date = _parse_date(date_local, "date_local")
            day_start = datetime(parsed_date.year, parsed_date.month, parsed_date.day, tzinfo=tz)

            best = None
            first_blockers: Optional[List[dict]] = None
            for permutation in itertools.permutations(scene_ids):
                order = list(permutation)
                slots, blockers = self._schedule(production_id, work_day_code, date_local,
                                                 order, crew_call_local)
                candidate_blockers = list(blockers)
                fits = [slot["fit"] for slot in slots if slot["fit"] is not None]
                timeline = self._cast_timeline(slots, scenes)
                rest_map = {}
                for subject_id in sorted(timeline):
                    subject = self.config.subjects.get(subject_id)
                    if subject is None:
                        candidate_blockers.append({
                            "code": "UNKNOWN_SUBJECT",
                            "message": f"scene requires unknown subject {subject_id}"})
                        continue
                    analysis = self._turnaround_for(
                        subject, work_day_code,
                        timeline[subject_id]["call"].astimezone(tz).strftime("%H:%M"), date_local)
                    if analysis["rest_hours"] is not None:
                        rest_map[subject_id] = analysis["rest_hours"]
                    if analysis["governing"] is None:
                        candidate_blockers.append({
                            "code": "NO_WRAP_EVIDENCE",
                            "message": (f"no active wrap event precedes the derived call for "
                                        f"{subject_id}")})
                    elif not analysis["compliant"]:
                        candidate_blockers.append({
                            "code": "TURNAROUND",
                            "message": (f"subject {subject_id} derived call "
                                        f"{timeline[subject_id]['call'].astimezone(tz).strftime('%H:%M')} "
                                        f"gives rest {analysis['rest_hours']}h below required "
                                        f"{analysis['required_hours']}h"),
                            "subject_id": subject_id,
                            "shortfall_hours": analysis["shortfall_hours"]})
                if candidate_blockers:
                    if first_blockers is None:
                        first_blockers = _dedupe(candidate_blockers)
                    continue
                call_minutes = min(
                    (int((entry["call"] - day_start).total_seconds() // 60)
                     for entry in timeline.values()), default=0)
                total_idle = sum(entry["idle_minutes"] for entry in timeline.values())
                key = (call_minutes, total_idle, tuple(order))
                if best is None or key < best[0]:
                    best = (key, order, slots, timeline, fits, rest_map)

            if best is None:
                return {
                    "success": True,
                    "feasible": False,
                    "base_plan_id": plan_id,
                    "base_version": base_plan.version,
                    "production_id": production_id,
                    "work_day_code": work_day_code,
                    "date_local": date_local,
                    "crew_call_local": crew_call_local,
                    "scene_order": [],
                    "calls": [],
                    "rest_hours_by_subject": {},
                    "window_fits": [],
                    "cast_idle_minutes": {},
                    "overtime_hours_by_subject": {},
                    "blockers": first_blockers or [],
                }

            _, order, slots, timeline, fits, rest_map = best
            calls = []
            idle = {}
            overtime = {}
            for subject_id in sorted(timeline):
                entry = timeline[subject_id]
                subject = self.config.subjects[subject_id]
                call_local = entry["call"].astimezone(tz).strftime("%H:%M")
                wrap_local = entry["wrap"].astimezone(tz).strftime("%H:%M")
                span = _delta_hours(entry["wrap"] - entry["call"])
                ot = max(Decimal("0"), span - SCHEDULED_DAY_HOURS)
                overtime[subject_id] = _hours_str(ot)
                idle[subject_id] = entry["idle_minutes"]
                calls.append({
                    "subject_id": subject_id,
                    "display_name": subject.display_name,
                    "call_local": call_local,
                    "call_at": entry["call"].isoformat(),
                    "estimated_wrap_local": wrap_local,
                    "location_id": entry["last_location_id"],
                    "scene_ids": entry["scene_ids"],
                })
            return {
                "success": True,
                "feasible": True,
                "base_plan_id": plan_id,
                "base_version": base_plan.version,
                "production_id": production_id,
                "work_day_code": work_day_code,
                "date_local": date_local,
                "crew_call_local": crew_call_local,
                "scene_order": order,
                "calls": calls,
                "rest_hours_by_subject": dict(sorted(rest_map.items())),
                "window_fits": fits,
                "cast_idle_minutes": idle,
                "overtime_hours_by_subject": overtime,
                "blockers": [],
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def validate_call_sheet_plan(self, plan_id: Optional[str] = None,
                                 version: Optional[int] = None,
                                 production_id: Optional[str] = None,
                                 work_day_code: Optional[str] = None,
                                 date_local: Optional[str] = None,
                                 scene_order: Optional[List[str]] = None,
                                 calls: Optional[List[CallInput]] = None,
                                 crew_call_local: Optional[str] = "07:00") -> dict:
        """Dry-run the turnaround, window, coverage, ordering and cost gate used before any write.

        Args:
            plan_id: Stored plan family to validate; omit for draft mode.
            version: Stored version; omitted means the latest version.
            production_id: Draft-mode production id.
            work_day_code: Draft-mode work day such as DAY-19.
            date_local: Draft-mode local date in YYYY-MM-DD form.
            scene_order: Draft-mode ordered scene ids; every day scene exactly once.
            calls: Draft-mode array of objects with subject_id, call_local, location_id, scene_ids.
            crew_call_local: Crew day start used to derive exterior slots; defaults to 07:00.

        Returns:
            Object with valid, per-check booleans, violations, window_fits, coverage and a cost
            preview; business-invalid content returns valid false without any state change.
        """
        try:
            if crew_call_local is None:
                crew_call_local = "07:00"
            _parse_hhmm(crew_call_local, "crew_call_local")
            draft_fields = {"production_id": production_id, "work_day_code": work_day_code,
                            "date_local": date_local, "scene_order": scene_order, "calls": calls}
            if plan_id is not None:
                plan_id = _need_str(plan_id, "plan_id")
                supplied = [name for name, value in draft_fields.items() if value is not None]
                if supplied:
                    raise _Refusal("VALIDATION_ERROR",
                                   f"Draft fields {sorted(supplied)} must be omitted in stored mode",
                                   supplied[0])
                if version is not None:
                    version = _need_int(version, "version", minimum=1)
                plan = self._find_plan(plan_id, version)
                gate = self._gate(plan.production_id, plan.work_day_code, plan.date_local,
                                  list(plan.scene_order), list(plan.calls),
                                  plan.validation_snapshot.crew_call_local or "07:00")
                return {
                    "success": True,
                    "valid": gate["valid"],
                    "mode": "stored",
                    "plan_id": plan.plan_id,
                    "version": plan.version,
                    "checks": gate["checks"],
                    "violations": gate["violations"],
                    "window_fits": gate["window_fits"],
                    "coverage": gate["coverage"],
                    "cost_preview": gate["cost_preview"],
                }
            if production_id is None or work_day_code is None or date_local is None:
                raise _Refusal("VALIDATION_ERROR",
                               "Draft mode requires production_id, work_day_code, date_local, "
                               "scene_order and calls", "scene_order")
            if scene_order is None or calls is None:
                raise _Refusal("VALIDATION_ERROR",
                               "Draft mode requires scene_order and calls", "scene_order")
            production_id = _need_str(production_id, "production_id")
            work_day_code = _need_str(work_day_code, "work_day_code")
            _parse_date(date_local, "date_local")
            if not self._work_day_exists(production_id, work_day_code):
                raise _Refusal("NOT_FOUND", "No stripboard for this work day", "work_day_code")
            parsed_order = self._parse_scene_order(scene_order)
            parsed_calls = self._parse_calls(calls)
            gate = self._gate(production_id, work_day_code, date_local,
                              parsed_order, parsed_calls, crew_call_local)
            return {
                "success": True,
                "valid": gate["valid"],
                "mode": "draft",
                "production_id": production_id,
                "work_day_code": work_day_code,
                "date_local": date_local,
                "checks": gate["checks"],
                "violations": gate["violations"],
                "window_fits": gate["window_fits"],
                "coverage": gate["coverage"],
                "cost_preview": gate["cost_preview"],
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def evaluate_production_formula(self, expression: str,
                                    unit: Optional[Literal["USD", "hours", "minutes", "dimensionless"]] = "dimensionless") -> dict:
        """Evaluate budget or hours arithmetic with Decimal and no identifiers, calls or fringes.

        Args:
            expression: Arithmetic over numeric literals with + - * / % **, parentheses, comparisons
                and the ternary a if condition else b; at most 500 characters.
            unit: USD, hours, minutes or dimensionless; defaults to dimensionless.

        Returns:
            Object with the value as a decimal string, result_type, unit, the numeric operands and a
            normalized expression. Refusals cover names, calls, division by zero and huge results.
        """
        try:
            expression = _need_str(expression, "expression")
            if len(expression) > 500:
                raise _Refusal("VALIDATION_ERROR", "expression must be at most 500 characters",
                               "expression")
            if unit is None:
                unit = "dimensionless"
            if unit not in ("USD", "hours", "minutes", "dimensionless"):
                raise _Refusal("VALIDATION_ERROR",
                               "unit must be USD, hours, minutes or dimensionless", "unit")
            try:
                tree = ast.parse(expression, mode="eval")
            except SyntaxError:
                raise _Refusal("VALIDATION_ERROR", "expression is not valid arithmetic", "expression")

            operands: List[str] = []
            segments: Dict[int, str] = {}

            def _segment(node) -> str:
                text = ast.get_source_segment(expression, node)
                if text is None:
                    raise _Refusal("VALIDATION_ERROR", "expression could not be read", "expression")
                segments[id(node)] = text
                return text

            _ALLOWED_NODES = (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Constant,
                              ast.Compare, ast.IfExp, ast.Add, ast.Sub, ast.Mult, ast.Div,
                              ast.Mod, ast.Pow, ast.UAdd, ast.USub, ast.Eq, ast.NotEq,
                              ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.Load)
            for node in ast.walk(tree):
                if not isinstance(node, _ALLOWED_NODES):
                    raise _Refusal("VALIDATION_ERROR",
                                   f"expression may not contain {type(node).__name__}",
                                   "expression")

            def _number(node: ast.Constant) -> Decimal:
                text = _segment(node).strip()
                if isinstance(node.value, bool) or not isinstance(node.value, (int, float)):
                    raise _Refusal("VALIDATION_ERROR", "only numeric literals are allowed",
                                   "expression")
                try:
                    value = Decimal(text)
                except InvalidOperation:
                    raise _Refusal("VALIDATION_ERROR", f"literal {text!r} is not a decimal number",
                                   "expression")
                if not value.is_finite():
                    raise _Refusal("VALIDATION_ERROR", "numeric literal is not finite", "expression")
                operands.append(text)
                return value

            def _evaluate(node) -> object:
                if isinstance(node, ast.Constant):
                    return _number(node)
                if isinstance(node, ast.UnaryOp):
                    operand = _evaluate(node.operand)
                    if isinstance(operand, bool):
                        raise _Refusal("VALIDATION_ERROR", "unary sign needs a number", "expression")
                    return operand if isinstance(node.op, ast.UAdd) else -operand
                if isinstance(node, ast.BinOp):
                    left = _evaluate(node.left)
                    right = _evaluate(node.right)
                    if isinstance(left, bool) or isinstance(right, bool):
                        raise _Refusal("VALIDATION_ERROR", "arithmetic needs numbers", "expression")
                    if isinstance(node.op, ast.Pow):
                        exponent = right
                        if exponent != exponent.to_integral_value():
                            raise _Refusal("VALIDATION_ERROR",
                                           "only integer exponents are supported", "expression")
                        if abs(exponent) > 20:
                            raise _Refusal("VALIDATION_ERROR", "exponent magnitude over 20 is refused",
                                           "expression")
                        if left == 0 and exponent < 0:
                            raise _Refusal("VALIDATION_ERROR", "Division by zero", "expression")
                        return left ** int(exponent)
                    if isinstance(node.op, (ast.Div, ast.Mod)):
                        if right == 0:
                            raise _Refusal("VALIDATION_ERROR", "Division by zero", "expression")
                        return left / right if isinstance(node.op, ast.Div) else left % right
                    if isinstance(node.op, ast.Add):
                        return left + right
                    if isinstance(node.op, ast.Sub):
                        return left - right
                    return left * right
                if isinstance(node, ast.Compare):
                    left = _evaluate(node.left)
                    results = []
                    for op, comparator in zip(node.ops, node.comparators):
                        right = _evaluate(comparator)
                        if isinstance(op, ast.Eq):
                            results.append(left == right)
                        elif isinstance(op, ast.NotEq):
                            results.append(left != right)
                        elif isinstance(op, ast.Lt):
                            results.append(left < right)
                        elif isinstance(op, ast.LtE):
                            results.append(left <= right)
                        elif isinstance(op, ast.Gt):
                            results.append(left > right)
                        else:
                            results.append(left >= right)
                        left = right
                    return all(results)
                if isinstance(node, ast.IfExp):
                    condition = _evaluate(node.test)
                    truth = bool(condition)
                    return _evaluate(node.body) if truth else _evaluate(node.orelse)
                raise _Refusal("VALIDATION_ERROR", "expression node is not allowed", "expression")

            with localcontext() as ctx:
                ctx.prec = 28
                result = _evaluate(tree.body)
                if isinstance(result, bool):
                    value_text = "true" if result else "false"
                    result_type = "boolean"
                else:
                    if not result.is_finite():
                        raise _Refusal("VALIDATION_ERROR", "result is not finite", "expression")
                    if abs(result) > Decimal("1e18"):
                        raise _Refusal("VALIDATION_ERROR", "result exceeds 1e18", "expression")
                    if unit in ("USD", "hours", "minutes"):
                        value_text = _money(result)
                    else:
                        value_text = format(result, "f")
                        if "." in value_text:
                            value_text = value_text.rstrip("0").rstrip(".")
                        if value_text in ("", "-"):
                            value_text = "0"
                    result_type = "number"

            precedence = {ast.Add: 1, ast.Sub: 1, ast.Mult: 2, ast.Div: 2, ast.Mod: 2, ast.Pow: 3}
            symbols = {ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/",
                       ast.Mod: "%", ast.Pow: "**"}
            compare_symbols = {ast.Eq: "==", ast.NotEq: "!=", ast.Lt: "<",
                               ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">="}

            def _render(node, parent=None) -> str:
                if isinstance(node, ast.Constant):
                    return segments.get(id(node), str(node.value))
                if isinstance(node, ast.UnaryOp):
                    sign = "+" if isinstance(node.op, ast.UAdd) else "-"
                    return sign + _render(node.operand, (4, ast.UnaryOp, False))
                if isinstance(node, ast.BinOp):
                    prec = precedence[type(node.op)]
                    left = _render(node.left, (prec, type(node.op), False))
                    right = _render(node.right, (prec, type(node.op), True))
                    text = f"{left} {symbols[type(node.op)]} {right}"
                    if parent is not None:
                        parent_prec, parent_op, is_right = parent
                        if prec != parent_prec or (prec == parent_prec and is_right
                                                   and parent_op in (ast.Sub, ast.Div, ast.Mod)):
                            text = f"({text})"
                    return text
                if isinstance(node, ast.Compare):
                    parts = [_render(node.left, None)]
                    for op, comparator in zip(node.ops, node.comparators):
                        parts.append(compare_symbols[type(op)])
                        parts.append(_render(comparator, None))
                    return " ".join(parts)
                if isinstance(node, ast.IfExp):
                    text = (f"{_render(node.body, None)} if {_render(node.test, None)} "
                            f"else {_render(node.orelse, None)}")
                    if parent is not None:
                        text = f"({text})"
                    return text
                return "?"

            return {
                "success": True,
                "expression": expression,
                "value": value_text,
                "result_type": result_type,
                "unit": unit,
                "operands": operands,
                "normalized_expression": _render(tree.body, None),
            }
        except _Refusal as exc:
            return exc.payload()

    @tool
    def compute_daily_budget_burn(self, production_id: str, work_day_code: str,
                                  plan_id: Optional[str] = None,
                                  version: Optional[int] = None) -> dict:
        """Compute a day's cast, crew, location, other, overtime and forced-call cost against budget.

        Args:
            production_id: Production identifier, PROD-2026-NOCTURNE.
            work_day_code: Work day, DAY-18 or DAY-19.
            plan_id: Optional plan family to cost; omitted uses the budget day baseline.
            version: Optional plan version; omitted means the latest version.

        Returns:
            Object with every cost component, ot_hours_by_subject, forced penalties, total_amount,
            budget_amount, variance_amount, planned_hours, burn_per_hour and prior_version_delta_amount.
        """
        try:
            production_id = _need_str(production_id, "production_id")
            work_day_code = _need_str(work_day_code, "work_day_code")
            if version is not None and plan_id is None:
                raise _Refusal("VALIDATION_ERROR", "version requires plan_id", "plan_id")
            budget = self.config.budget_days.get(work_day_code)
            if budget is None or budget.production_id != production_id:
                raise _Refusal("NOT_FOUND", "Budget day not found", "work_day_code")

            def _cost_of(plan: CallSheetPlan) -> dict:
                gate = self._gate(plan.production_id, plan.work_day_code, plan.date_local,
                                  list(plan.scene_order), list(plan.calls),
                                  plan.validation_snapshot.crew_call_local or "07:00")
                slots = gate["slots"]
                crew_call = plan.validation_snapshot.crew_call_local or "07:00"
                if slots:
                    start = self._local_instant(plan.date_local, crew_call)
                    planned = _delta_hours(max(s["end"] for s in slots) - start)
                else:
                    planned = Decimal("0")
                penalties = [p.model_dump() for p in plan.forced_call_penalties]
                penalty_total = sum((_need_decimal(p["penalty_amount"], "penalty_amount")
                                     for p in penalties), Decimal("0"))
                return {
                    "cast": _need_decimal(gate["cost_preview"]["total_amount"], "total_amount")
                    - _need_decimal(budget.crew_cost_amount, "crew_cost_amount")
                    - _need_decimal(budget.location_cost_amount, "location_cost_amount")
                    - _need_decimal(budget.other_cost_amount, "other_cost_amount"),
                    "total": _need_decimal(gate["cost_preview"]["total_amount"], "total_amount") + penalty_total,
                    "ot": gate["cost_preview"]["ot_hours_by_subject"],
                    "penalties": penalties,
                    "penalty_total": penalty_total,
                    "planned_hours": planned,
                }

            if plan_id is None:
                cast_cost = _need_decimal(budget.cast_cost_amount, "cast_cost_amount")
                crew_cost = _need_decimal(budget.crew_cost_amount, "crew_cost_amount")
                location_cost = _need_decimal(budget.location_cost_amount, "location_cost_amount")
                other_cost = _need_decimal(budget.other_cost_amount, "other_cost_amount")
                total = cast_cost + crew_cost + location_cost + other_cost
                planned = BASELINE_DAY_HOURS
                payload = {
                    "plan_id": None,
                    "version": None,
                    "cast_cost_amount": _money(cast_cost),
                    "crew_cost_amount": _money(crew_cost),
                    "location_cost_amount": _money(location_cost),
                    "other_cost_amount": _money(other_cost),
                    "ot_hours_by_subject": {},
                    "forced_call_penalties": [],
                    "total_amount": _money(total),
                    "prior_version_delta_amount": "0.00",
                }
            else:
                plan_id = _need_str(plan_id, "plan_id")
                if version is not None:
                    version = _need_int(version, "version", minimum=1)
                plan = self._find_plan(plan_id, version)
                if plan.work_day_code != work_day_code or plan.production_id != production_id:
                    raise _Refusal("VALIDATION_ERROR",
                                   f"Plan {plan.plan_id} v{plan.version} is for "
                                   f"{plan.production_id}/{plan.work_day_code}",
                                   "work_day_code")
                current = _cost_of(plan)
                crew_cost = _need_decimal(budget.crew_cost_amount, "crew_cost_amount")
                location_cost = _need_decimal(budget.location_cost_amount, "location_cost_amount")
                other_cost = _need_decimal(budget.other_cost_amount, "other_cost_amount")
                prior_delta = Decimal("0")
                if plan.version > 1:
                    prior = next((p for p in self._plans_for_family(plan.plan_id)
                                  if p.version == plan.version - 1), None)
                    if prior is not None:
                        prior_delta = current["total"] - _cost_of(prior)["total"]
                payload = {
                    "plan_id": plan.plan_id,
                    "version": plan.version,
                    "cast_cost_amount": _money(current["cast"]),
                    "crew_cost_amount": _money(crew_cost),
                    "location_cost_amount": _money(location_cost),
                    "other_cost_amount": _money(other_cost),
                    "ot_hours_by_subject": current["ot"],
                    "forced_call_penalties": current["penalties"],
                    "total_amount": _money(current["total"]),
                    "prior_version_delta_amount": _money(prior_delta),
                }
                total = current["total"]
                planned = current["planned_hours"]

            budget_amount = _need_decimal(budget.budget_amount, "budget_amount")
            variance = total - budget_amount
            burn_per_hour = (total / planned) if planned > 0 else Decimal("0")
            return {
                "success": True,
                "production_id": production_id,
                "work_day_code": work_day_code,
                "date_local": budget.date_local,
                "budget_amount": _money(budget_amount),
                "budget_basis": "plan" if payload["plan_id"] else "baseline",
                "variance_amount": _money(variance),
                "planned_hours": _hours_str(planned),
                "burn_per_hour": _money(burn_per_hour),
                "rate_notes": budget.rate_notes,
                **payload,
            }
        except _Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------ #
    # write tools
    # ------------------------------------------------------------------ #
    @tool
    def record_wrap_event(self, subject_id: str, work_day_code: str, wrap_at: str,
                          location_id: str,
                          source: Literal["FIRST_AD_REPORT", "DAILY_PRODUCTION_REPORT", "CORRECTION"],
                          supersedes_wrap_event_id: Optional[str] = None) -> dict:
        """Record or correct a subject's wrap so rest is measured from an authoritative instant.

        Args:
            subject_id: ScheduleSubject id, e.g. CAST-101.
            work_day_code: Work day being wrapped, e.g. DAY-18.
            wrap_at: Timezone-aware ISO 8601 wrap instant, e.g. 2026-08-10T02:30:00-07:00.
            location_id: Location where the wrap occurred, e.g. LOC-PIER9.
            source: FIRST_AD_REPORT, DAILY_PRODUCTION_REPORT or CORRECTION.
            supersedes_wrap_event_id: Optional ACTIVE event being corrected; omit for an original wrap.

        Returns:
            The new wrap event plus stale_plan_versions listing every plan version whose stored
            snapshot cited the retired event.
        """
        try:
            subject_id = _need_str(subject_id, "subject_id")
            work_day_code = _need_str(work_day_code, "work_day_code")
            location_id = _need_str(location_id, "location_id")
            subject = self.config.subjects.get(subject_id)
            if subject is None:
                raise _Refusal("NOT_FOUND", f"Unknown subject {subject_id}", "subject_id")
            if source not in ("FIRST_AD_REPORT", "DAILY_PRODUCTION_REPORT", "CORRECTION"):
                raise _Refusal("VALIDATION_ERROR",
                               "source must be FIRST_AD_REPORT, DAILY_PRODUCTION_REPORT or CORRECTION",
                               "source")
            if not self._work_day_exists(subject.production_id, work_day_code):
                raise _Refusal("NOT_FOUND", f"Unknown work day {work_day_code}", "work_day_code")
            wrap_instant = _parse_instant(wrap_at, "wrap_at")
            if wrap_instant > self._now():
                raise _Refusal("VALIDATION_ERROR", "wrap_at may not be later than current_time", "wrap_at")

            retired: Optional[WrapEvent] = None
            if supersedes_wrap_event_id is not None:
                supersedes_wrap_event_id = _need_str(supersedes_wrap_event_id,
                                                     "supersedes_wrap_event_id")
                retired = self.config.wrap_events.get(supersedes_wrap_event_id)
                if retired is None:
                    raise _Refusal("NOT_FOUND",
                                   f"Wrap event {supersedes_wrap_event_id} not found",
                                   "supersedes_wrap_event_id")
                if retired.status != "ACTIVE":
                    raise _Refusal("CONFLICT",
                                   f"Wrap event {supersedes_wrap_event_id} is already "
                                   f"{retired.status}",
                                   "supersedes_wrap_event_id")

            for event in self.config.wrap_events.values():
                if event.status != "ACTIVE":
                    continue
                if event.subject_id != subject_id or event.work_day_code != work_day_code:
                    continue
                if retired is not None and event.wrap_event_id == retired.wrap_event_id:
                    continue
                raise _Refusal("CONFLICT",
                               "Active wrap already exists for this subject and work day",
                               "subject_id", active_wrap_event_id=event.wrap_event_id)

            new_id, sequence = self._next_wrap_id()
            event = WrapEvent(
                wrap_event_id=new_id,
                subject_id=subject_id,
                production_id=subject.production_id,
                work_day_code=work_day_code,
                wrap_at=wrap_instant.isoformat(),
                location_id=location_id,
                source=source,
                recorded_at=self._now().isoformat(),
                status="ACTIVE",
                supersedes_wrap_event_id=retired.wrap_event_id if retired is not None else None,
                superseded_by_wrap_event_id=None,
            )
            self.config.wrap_events[new_id] = event
            self.config.wrap_seq = sequence
            stale = []
            if retired is not None:
                retired.status = "SUPERSEDED"
                retired.superseded_by_wrap_event_id = new_id
                stale = self._mark_stale_wrap(retired.wrap_event_id)
            payload = event.model_dump()
            payload.update({"success": True, "stale_plan_versions": stale})
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def upsert_stripboard_scene(self, scene_id: str, production_id: str, work_day_code: str,
                                location_id: str,
                                int_ext: Literal["INT", "EXT"],
                                tod_requirement: Literal["GOLDEN_HOUR", "DAY", "NIGHT", "ANY"],
                                setup_minutes: int, shoot_minutes: int,
                                cast_required: List[str], weather_dependent: bool) -> dict:
        """Create or correct a schedulable scene's durations, location, time of day and cast needs.

        Args:
            scene_id: Scene identifier, e.g. SCN-45.
            production_id: Production identifier, PROD-2026-NOCTURNE.
            work_day_code: Work day the scene belongs to, e.g. DAY-19.
            location_id: Location or stage id.
            int_ext: INT or EXT.
            tod_requirement: GOLDEN_HOUR, DAY, NIGHT or ANY.
            setup_minutes: Setup time in whole minutes, 0 to 600.
            shoot_minutes: Shoot time in whole minutes, 1 to 720; setup plus shoot at most 720.
            cast_required: Array of CAST subject ids required on set.
            weather_dependent: Whether exterior weather and daylight must be evaluated.

        Returns:
            The complete scene with updated_at plus stale_plan_versions for ISSUED plans that cite it.
        """
        try:
            scene_id = _need_str(scene_id, "scene_id")
            production_id = _need_str(production_id, "production_id")
            work_day_code = _need_str(work_day_code, "work_day_code")
            location_id = _need_str(location_id, "location_id")
            if not self._production_exists(production_id):
                raise _Refusal("NOT_FOUND", f"Production {production_id} not found", "production_id")
            if int_ext not in ("INT", "EXT"):
                raise _Refusal("VALIDATION_ERROR", "int_ext must be INT or EXT", "int_ext")
            if tod_requirement not in ("GOLDEN_HOUR", "DAY", "NIGHT", "ANY"):
                raise _Refusal("VALIDATION_ERROR",
                               "tod_requirement must be GOLDEN_HOUR, DAY, NIGHT or ANY",
                               "tod_requirement")
            setup_minutes = _need_int(setup_minutes, "setup_minutes", minimum=0, maximum=600)
            shoot_minutes = _need_int(shoot_minutes, "shoot_minutes", minimum=1, maximum=720)
            if setup_minutes + shoot_minutes > 720:
                raise _Refusal("VALIDATION_ERROR", "Scene total duration exceeds 720 minutes",
                               "shoot_minutes")
            if not isinstance(weather_dependent, bool):
                raise _Refusal("VALIDATION_ERROR", "weather_dependent must be a boolean",
                               "weather_dependent")
            if not isinstance(cast_required, list):
                raise _Refusal("VALIDATION_ERROR", "cast_required must be an array of subject ids",
                               "cast_required")
            for cast_id in cast_required:
                if not isinstance(cast_id, str) or not cast_id.strip():
                    raise _Refusal("VALIDATION_ERROR",
                                   "cast_required must be an array of subject ids", "cast_required")
                subject = self.config.subjects.get(cast_id)
                if subject is None or subject.kind != "CAST":
                    raise _Refusal("VALIDATION_ERROR",
                                   f"{cast_id} is not a CAST subject on the roster", "cast_required")
            if not self._work_day_exists(production_id, work_day_code):
                raise _Refusal("NOT_FOUND", f"Unknown work day {work_day_code}", "work_day_code")
            date_local = self._work_day_date(production_id, work_day_code)
            needs_window = int_ext == "EXT" and (tod_requirement == "GOLDEN_HOUR" or weather_dependent)
            if needs_window:
                if date_local is None or self._window_for(location_id, date_local) is None:
                    raise _Refusal("NOT_FOUND",
                                   f"No scouted window for {location_id} on {date_local}",
                                   "location_id")

            scene = StripboardScene(
                scene_id=scene_id, production_id=production_id, work_day_code=work_day_code,
                location_id=location_id, int_ext=int_ext, tod_requirement=tod_requirement,
                setup_minutes=setup_minutes, shoot_minutes=shoot_minutes,
                cast_required=list(cast_required), weather_dependent=weather_dependent,
                updated_at=self._now().isoformat(),
            )
            existed = scene_id in self.config.scenes
            self.config.scenes[scene_id] = scene
            stale = []
            if existed:
                for plan in sorted(self.config.plans.values(),
                                   key=lambda p: (p.plan_id, p.version)):
                    if plan.status != "ISSUED":
                        continue
                    if scene_id in plan.scene_order:
                        plan.evidence_stale = True
                        stale.append({"plan_id": plan.plan_id, "version": plan.version})
            payload = self._scene_payload(scene)
            payload.update({"success": True, "stale_plan_versions": stale})
            return payload
        except _Refusal as exc:
            return exc.payload()

    @tool
    def save_call_sheet_plan(self, plan_id: str, production_id: str, work_day_code: str,
                             date_local: str, scene_order: List[str], calls: List[CallInput],
                             reason: Optional[str] = "Draft saved by UPM") -> dict:
        """Persist a new DRAFT plan version after the full validation gate; never issues downstream.

        Args:
            plan_id: New or existing plan family id, e.g. CS-2026-0810-B.
            production_id: Production identifier, PROD-2026-NOCTURNE.
            work_day_code: Work day such as DAY-19.
            date_local: Local work date in YYYY-MM-DD form.
            scene_order: Ordered scene ids; every day scene exactly once.
            calls: Array of objects with subject_id, call_local, location_id, scene_ids.
            reason: Business justification retained for the draft.

        Returns:
            The created DRAFT plan with validation_snapshot and derived estimated_wrap_local per call.
            Invalid content is refused and nothing is written.
        """
        try:
            plan_id = _need_str(plan_id, "plan_id")
            production_id = _need_str(production_id, "production_id")
            work_day_code = _need_str(work_day_code, "work_day_code")
            _parse_date(date_local, "date_local")
            if reason is None:
                reason = "Draft saved by UPM"
            reason = _need_str(reason, "reason")
            if not self._production_exists(production_id):
                raise _Refusal("NOT_FOUND", f"Production {production_id} not found", "production_id")
            if not self._work_day_exists(production_id, work_day_code):
                raise _Refusal("NOT_FOUND", "No stripboard for this work day", "work_day_code")
            parsed_order = self._parse_scene_order(scene_order)
            parsed_calls = self._parse_calls(calls)

            family = self._plans_for_family(plan_id)
            if family:
                latest = family[-1]
                if latest.production_id != production_id:
                    raise _Refusal("CONFLICT",
                                   f"Plan family {plan_id} belongs to {latest.production_id}",
                                   "production_id")
                if latest.work_day_code != work_day_code:
                    raise _Refusal("CONFLICT",
                                   f"Plan family {plan_id} is for {latest.work_day_code}",
                                   "work_day_code")
                if latest.status == "ISSUED":
                    raise _Refusal("USE_SUPERSEDE",
                                   "Latest version is ISSUED; use supersede_call_sheet_plan",
                                   "plan_id")
                version = latest.version + 1
            else:
                version = 1

            crew_call_local = "07:00"
            gate = self._gate(production_id, work_day_code, date_local,
                              parsed_order, parsed_calls, crew_call_local)
            if not gate["valid"]:
                first = gate["violations"][0] if gate["violations"] else {}
                message = first.get("message", "plan fails validation")
                raise _Refusal("POLICY_VIOLATION", message, first.get("field", "calls"),
                               checks=gate["checks"], violations=gate["violations"])

            plan = CallSheetPlan(
                plan_id=plan_id, version=version, production_id=production_id,
                work_day_code=work_day_code, date_local=date_local, status="DRAFT",
                scene_order=parsed_order, calls=parsed_calls, forced_call_penalties=[],
                supersedes_version=None, reason=reason, issued_at=None, evidence_stale=False,
                validation_snapshot=ValidationSnapshot(
                    rest_hours_by_subject=gate["rest_hours_by_subject"],
                    wrap_event_ids=gate["wrap_event_ids"],
                    window_fits=[WindowFit(**fit) for fit in gate["window_fits"]],
                    total_amount=gate["total_amount"],
                    crew_call_local=crew_call_local,
                    overtime_hours_by_subject=gate["overtime_hours_by_subject"]),
                created_at=self._now().isoformat(),
            )
            self.config.plans[_plan_key(plan_id, version)] = plan
            return self._plan_payload(plan)
        except _Refusal as exc:
            return exc.payload()

    @tool
    def supersede_call_sheet_plan(self, plan_id: str, supersedes_version: int,
                                  scene_order: List[str], calls: List[CallInput], reason: str,
                                  forced_call_acknowledgement: Optional[Dict[str, str]] = None) -> dict:
        """Issue the next plan version, retiring the predecessor read-only with a validation snapshot.

        Args:
            plan_id: Plan family identifier, e.g. CS-2026-0810-A.
            supersedes_version: Latest non-superseded version being replaced.
            scene_order: Ordered scene ids, preserving the exact scene set.
            calls: Array of objects with subject_id, call_local, location_id, scene_ids.
            reason: Business justification for the issued version.
            forced_call_acknowledgement: Optional object with subject_id and penalty_amount matching
                the computed exposure for a single unresolved turnaround violation.

        Returns:
            The newly ISSUED plan version with supersedes_version, issued_at and validation_snapshot;
            the predecessor stays readable as SUPERSEDED.
        """
        try:
            plan_id = _need_str(plan_id, "plan_id")
            supersedes_version = _need_int(supersedes_version, "supersedes_version", minimum=1)
            reason = _need_str(reason, "reason")
            family = self._plans_for_family(plan_id)
            if not family:
                raise _Refusal("NOT_FOUND", f"Plan family {plan_id} not found", "plan_id")
            target = next((p for p in family if p.version == supersedes_version), None)
            if target is None:
                raise _Refusal("NOT_FOUND",
                               f"Plan version {supersedes_version} not found for {plan_id}",
                               "supersedes_version")
            if target.status == "SUPERSEDED":
                raise _Refusal("CONFLICT",
                               f"Version {supersedes_version} is already SUPERSEDED",
                               "supersedes_version")
            if family[-1].version != supersedes_version:
                raise _Refusal("CONFLICT",
                               f"Version {supersedes_version} is not the latest version "
                               f"({family[-1].version})",
                               "supersedes_version")

            parsed_order = self._parse_scene_order(scene_order)
            parsed_calls = self._parse_calls(calls)
            crew_call_local = target.validation_snapshot.crew_call_local or "07:00"
            gate = self._gate(target.production_id, target.work_day_code, target.date_local,
                              parsed_order, parsed_calls, crew_call_local)

            structural = [v for v in gate["violations"] if v.get("type") != "TURNAROUND"]
            turnaround = [v for v in gate["violations"] if v.get("type") == "TURNAROUND"]
            if structural:
                first = structural[0]
                raise _Refusal("POLICY_VIOLATION", first.get("message", "plan fails validation"),
                               first.get("field", "calls"),
                               checks=gate["checks"], violations=gate["violations"])

            penalties: List[ForcedCallPenalty] = []
            if turnaround:
                if len(turnaround) != 1:
                    raise _Refusal("FORCED_CALL_ACK_REQUIRED",
                                   "Multiple unresolved turnaround violations cannot be acknowledged",
                                   "forced_call_acknowledgement",
                                   violations=turnaround)
                if forced_call_acknowledgement is None:
                    raise _Refusal("FORCED_CALL_ACK_REQUIRED",
                                   "Unresolved turnaround violation requires exact costed acknowledgement",
                                   "forced_call_acknowledgement")
                if not isinstance(forced_call_acknowledgement, dict):
                    raise _Refusal("VALIDATION_ERROR",
                                   "forced_call_acknowledgement must be an object",
                                   "forced_call_acknowledgement")
                extra = sorted(set(forced_call_acknowledgement) - {"subject_id", "penalty_amount"})
                if extra:
                    raise _Refusal("VALIDATION_ERROR",
                                   f"forced_call_acknowledgement has unknown keys {extra}",
                                   "forced_call_acknowledgement")
                violation = turnaround[0]
                ack_subject = forced_call_acknowledgement.get("subject_id")
                ack_amount = forced_call_acknowledgement.get("penalty_amount")
                if ack_subject != violation["subject_id"]:
                    raise _Refusal("FORCED_CALL_ACK_REQUIRED",
                                   f"Acknowledgement must name {violation['subject_id']}",
                                   "forced_call_acknowledgement")
                try:
                    ack_value = Decimal(str(ack_amount))
                except (InvalidOperation, TypeError):
                    raise _Refusal("FORCED_CALL_ACK_REQUIRED",
                                   "Acknowledgement penalty_amount must be a decimal USD string",
                                   "forced_call_acknowledgement")
                if _money(ack_value) != violation["penalty_exposure_amount"]:
                    raise _Refusal("FORCED_CALL_ACK_REQUIRED",
                                   f"Acknowledgement penalty_amount must equal the computed exposure "
                                   f"{violation['penalty_exposure_amount']}",
                                   "forced_call_acknowledgement")
                penalties.append(ForcedCallPenalty(
                    subject_id=violation["subject_id"],
                    shortfall_hours=violation["shortfall_hours"],
                    penalty_amount=violation["penalty_exposure_amount"],
                    basis="simulator_policy"))

            version = target.version + 1
            plan = CallSheetPlan(
                plan_id=plan_id, version=version, production_id=target.production_id,
                work_day_code=target.work_day_code, date_local=target.date_local,
                status="ISSUED", scene_order=parsed_order, calls=parsed_calls,
                forced_call_penalties=penalties, supersedes_version=target.version,
                reason=reason, issued_at=self._now().isoformat(), evidence_stale=False,
                validation_snapshot=ValidationSnapshot(
                    rest_hours_by_subject=gate["rest_hours_by_subject"],
                    wrap_event_ids=gate["wrap_event_ids"],
                    window_fits=[WindowFit(**fit) for fit in gate["window_fits"]],
                    total_amount=gate["total_amount"],
                    crew_call_local=crew_call_local,
                    overtime_hours_by_subject=gate["overtime_hours_by_subject"]),
                created_at=self._now().isoformat(),
            )
            target.status = "SUPERSEDED"
            self.config.plans[_plan_key(plan_id, version)] = plan
            return self._plan_payload(plan)
        except _Refusal as exc:
            return exc.payload()


TOOL_CLASS = CallSheetOpt
