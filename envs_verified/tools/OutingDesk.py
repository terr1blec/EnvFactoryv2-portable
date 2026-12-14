"""OutingDesk: the Blue Ridge Walking Club organizer's outing case desk.

Owns the club's decision record for the Saturday 25 July 2026 outing: pinned
candidate route versions, travel-time reads, forecast and observed-history
citations, ranger alert standings, the written comparison, the go/no-go
approval and the numbered, immutable published outing versions.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timedelta
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

JsonValue = Union[str, int, float, bool, None]

CASE_ID = "OC-2026-07-25"
SERVICE_DATE = "2026-07-25"
OPENING_INSTANT = "2026-07-20T13:00:00+00:00"
CLOCK_BASIS = "America/New_York"
LOCAL_OFFSET = timedelta(hours=-4)

SITE_CODES: Dict[str, str] = {
    "SLATE_ROCK": "Slate Rock Trailhead",
    "TURKEY_CREEK": "Turkey Creek Campground day-use area",
}
DIFFICULTY_CODES = ["EASY", "MODERATE", "STRENUOUS"]
BLOCKING_CATEGORIES = ["TRAIL_CLOSURE", "ROAD_CLOSURE"]
ADVISORY_CATEGORIES = ["WILDLIFE", "FIRE_RESTRICTION", "CAMPGROUND_STATUS"]
ROUTE_KINDS = ["LOOP", "OUT_AND_BACK", "POINT_TO_POINT"]
PARKING_STATUSES = ["AMPLE", "LIMITED", "FULL", "UNKNOWN"]
PARK_ROAD_ACCESS = ["OPEN", "RESTRICTED", "CLOSED"]
VERSION_STATUSES = ["OPEN", "CANCELLED"]
PUBLICATION_REASONS = ["INITIAL", "UPSTREAM_CHANGE", "CORRECTION", "REOPEN", "CANCELLATION"]
CANCELLATION_REASON_CODES = ["TRAIL_CLOSURE", "ROAD_CLOSURE", "WEATHER_RISK", "NO_USABLE_ROUTE", "OTHER"]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HHMM_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def _is_str(value: object) -> bool:
    return isinstance(value, str)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value: object) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _parse_date(value: object) -> Optional[date]:
    if not isinstance(value, str) or not DATE_RE.match(value):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_instant(value: object) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


def _local_instant(value: object) -> Optional[datetime]:
    parsed = _parse_instant(value)
    if parsed is None or parsed.utcoffset() != LOCAL_OFFSET:
        return None
    return parsed


def _hhmm(value: object) -> Optional[int]:
    if not isinstance(value, str):
        return None
    match = HHMM_RE.match(value)
    if not match:
        return None
    return int(match.group(1)) * 60 + int(match.group(2))


def _fmt_hhmm(total: int) -> str:
    total %= 24 * 60
    return f"{total // 60:02d}:{total % 60:02d}"


def _version_suffix(value: object) -> Optional[int]:
    if not isinstance(value, str):
        return None
    match = re.search(r"(\d+)$", value)
    if not match:
        return None
    return int(match.group(1))


def _at(service_date: str, hhmm: str) -> datetime:
    return datetime.fromisoformat(f"{service_date}T{hhmm}:00-04:00")


class OutingCase(BaseModel):
    case_id: str = Field(description="Stable case identifier.")
    club_name: str = Field(description="Club that runs the outing.")
    service_date: str = Field(description="Outing date, YYYY-MM-DD.")
    planned_start_local: str = Field(description="Planned local window start HH:MM.")
    planned_end_local: str = Field(description="Planned local window end HH:MM.")
    on_trail_by_local: str = Field(description="Latest acceptable trailhead start HH:MM.")
    return_by_local: str = Field(description="Latest acceptable expected return HH:MM.")
    origin_name: str = Field(description="Club meeting point name.")
    case_status: Literal["OPEN", "PUBLISHED", "CANCELLED"] = Field(description="Case lifecycle status.")
    current_version_number: int = Field(default=0, ge=0, description="Highest published version number.")
    created_at: str = Field(description="UTC instant the case was opened.")


class CandidateRoute(BaseModel):
    candidate_id: str = Field(description="Desk key CAND-n.")
    case_id: str = Field(description="Owning outing case.")
    site_code: Literal["SLATE_ROCK", "TURKEY_CREEK"] = Field(description="Shared park site code.")
    route_reference: str = Field(description="TrailGuide route identifier.")
    route_name: str = Field(description="Route name as published by TrailGuide.")
    route_version_number: int = Field(ge=1, description="TrailGuide version number pinned.")
    distance_miles: float = Field(gt=0, description="Copied distance in miles.")
    elevation_gain_feet: int = Field(gt=0, description="Copied elevation gain in feet.")
    difficulty_code: Literal["EASY", "MODERATE", "STRENUOUS"] = Field(description="Copied difficulty code.")
    typical_walking_minutes: int = Field(gt=0, description="Copied typical walking time in minutes.")
    route_kind: Literal["LOOP", "OUT_AND_BACK", "POINT_TO_POINT"] = Field(description="Route shape.")
    status: Literal["PINNED", "WITHDRAWN", "SUPERSEDED"] = Field(description="Pin status.")
    pinned_at: str = Field(description="UTC instant the pin was recorded.")


class TravelTimeRead(BaseModel):
    read_reference: str = Field(description="TrailAccess read number.")
    case_id: str = Field(description="Owning outing case.")
    site_code: Literal["SLATE_ROCK", "TURKEY_CREEK"] = Field(description="Shared park site code.")
    origin_code: str = Field(description="TrailAccess origin key.")
    service_date: str = Field(description="Date the read was issued for.")
    departure_window_start_local: str = Field(description="HH:MM local departure window start.")
    departure_window_end_local: str = Field(description="HH:MM local departure window end.")
    drive_minutes_low: int = Field(gt=0, description="Lower bound of the drive-time band.")
    drive_minutes_high: int = Field(gt=0, description="Upper bound of the drive-time band.")
    gate_open_local: str = Field(description="HH:MM local gate opening.")
    gate_close_local: str = Field(description="HH:MM local gate closing.")
    parking_status: Literal["AMPLE", "LIMITED", "FULL", "UNKNOWN"] = Field(description="Day-use parking status.")
    park_road_access: Literal["OPEN", "RESTRICTED", "CLOSED"] = Field(description="Park-road access.")
    day_use_fee_usd: float = Field(ge=0, description="Day-use fee in USD.")
    read_status: Literal["CURRENT", "SUPERSEDED", "RETRACTED"] = Field(description="Read status.")
    recorded_at: str = Field(description="UTC instant the read was frozen onto the case.")


class ForecastPeriod(BaseModel):
    start_local: str = Field(description="ISO 8601 local hour start with offset.")
    temperature_f: int = Field(description="Temperature in degrees Fahrenheit.")
    precipitation_chance_percent: int = Field(description="Precipitation chance 0-100.")
    wind_mph: float = Field(description="Wind speed in mph.")
    thunder_risk: bool = Field(description="Thunder risk flag.")


class ForecastCitation(BaseModel):
    forecast_version: str = Field(description="SkyWatch numbered forecast version.")
    case_id: str = Field(description="Owning outing case.")
    site_code: Literal["SLATE_ROCK", "TURKEY_CREEK"] = Field(description="Shared park site code.")
    window_start_local: str = Field(description="ISO 8601 local window start with -04:00 offset.")
    window_end_local: str = Field(description="ISO 8601 local window end with -04:00 offset.")
    periods: List[ForecastPeriod] = Field(default_factory=list, description="Hourly forecast rows.")
    citation_status: Literal["CURRENT", "SUPERSEDED"] = Field(description="Citation status.")
    recorded_at: str = Field(description="UTC instant the citation was recorded.")


class ObservedPeriod(BaseModel):
    start_local: str = Field(description="ISO 8601 local hour start with offset.")
    temperature_f: int = Field(description="Observed temperature in degrees Fahrenheit.")
    wind_mph: float = Field(description="Observed wind speed in mph.")
    precipitation_chance_percent: int = Field(description="Observed precipitation chance 0-100.")
    conditions_text: str = Field(description="Observed conditions text.")


class ObservedHistoryCitation(BaseModel):
    history_reference: str = Field(description="Desk key for the observation.")
    case_id: str = Field(description="Owning outing case.")
    site_code: Literal["SLATE_ROCK", "TURKEY_CREEK"] = Field(description="Shared park site code.")
    observed_date: str = Field(description="Historical date YYYY-MM-DD.")
    window_start_local: str = Field(description="ISO 8601 local window start with -04:00 offset.")
    window_end_local: str = Field(description="ISO 8601 local window end with -04:00 offset.")
    periods: List[ObservedPeriod] = Field(default_factory=list, description="Observed hourly rows.")
    recorded_at: str = Field(description="UTC instant the observation was frozen onto the case.")


class BlockingNotice(BaseModel):
    category: Literal["TRAIL_CLOSURE", "ROAD_CLOSURE"] = Field(description="Blocking notice category.")
    notice_id: str = Field(description="ParkNotices notice id.")
    effective_from: str = Field(description="Effective window start date.")
    effective_to: str = Field(description="Effective window end date.")
    headline: str = Field(description="Notice headline.")


class AdvisoryNotice(BaseModel):
    category: Literal["WILDLIFE", "FIRE_RESTRICTION", "CAMPGROUND_STATUS"] = Field(description="Advisory category.")
    notice_id: str = Field(description="ParkNotices notice id.")
    effective_from: str = Field(description="Effective window start date.")
    effective_to: str = Field(description="Effective window end date.")
    advice: str = Field(description="Advice text carried into outing notes.")


class AlertStanding(BaseModel):
    standing_reference: str = Field(description="ParkNotices standing read reference.")
    case_id: str = Field(description="Owning outing case.")
    site_code: Literal["SLATE_ROCK", "TURKEY_CREEK"] = Field(description="Shared park site code.")
    service_date: str = Field(description="Date the standing was read for.")
    read_at: str = Field(description="UTC instant the standing was read.")
    blocking_notice: Optional[BlockingNotice] = Field(default=None, description="Effective closure, or null.")
    advisories: List[AdvisoryNotice] = Field(default_factory=list, description="Advisory notices.")
    standing_status: Literal["CURRENT", "SUPERSEDED"] = Field(description="Standing status.")


class CandidateAssessment(BaseModel):
    candidate_id: str = Field(description="Candidate assessed.")
    travel_read_reference: str = Field(description="Cited TrailAccess read.")
    forecast_version: str = Field(description="Cited SkyWatch forecast version.")
    alert_standing_reference: str = Field(description="Cited ParkNotices standing.")
    observed_history_references: List[str] = Field(default_factory=list, description="Cited observation keys or dates.")
    notes: str = Field(description="Organizer notes for this candidate.")


class RouteComparison(BaseModel):
    comparison_reference: str = Field(description="Desk key CMP-n.")
    case_id: str = Field(description="Owning outing case.")
    ranked_candidate_ids: List[str] = Field(description="Candidate ids, preferred first.")
    candidate_assessments: List[CandidateAssessment] = Field(description="Per-candidate assessments.")
    rationale: str = Field(description="Organizer's written comparison.")
    comparison_status: Literal["CURRENT", "SUPERSEDED"] = Field(description="Comparison status.")
    written_at: str = Field(description="UTC instant the comparison was written.")


class RouteApproval(BaseModel):
    approval_reference: str = Field(description="Desk key APR-n.")
    case_id: str = Field(description="Owning outing case.")
    candidate_id: str = Field(description="Candidate the decision concerns.")
    site_code: Literal["SLATE_ROCK", "TURKEY_CREEK"] = Field(description="Site of that candidate.")
    comparison_reference: str = Field(description="Comparison the decision cites.")
    decision_outcome: Literal["GO", "NO_GO"] = Field(description="Go or no-go decision.")
    approval_status: Literal["CURRENT", "SUPERSEDED"] = Field(description="Approval status.")
    decided_at: str = Field(description="UTC instant of the decision.")


class ApprovedRoute(BaseModel):
    candidate_id: str = Field(description="Candidate published.")
    site_code: Literal["SLATE_ROCK", "TURKEY_CREEK"] = Field(description="Shared park site code.")
    route_name: str = Field(description="Route name.")
    route_reference: str = Field(description="TrailGuide route identifier.")
    route_version_number: int = Field(description="TrailGuide version number.")
    distance_miles: float = Field(description="Distance in miles.")
    elevation_gain_feet: int = Field(description="Elevation gain in feet.")
    difficulty_code: str = Field(description="Difficulty code.")
    typical_walking_minutes: int = Field(description="Typical walking minutes.")


class MeetingPoint(BaseModel):
    name: str = Field(description="Meeting point name.")
    origin_code: str = Field(description="TrailAccess origin code.")


class VersionTiming(BaseModel):
    clock_basis: str = Field(description="Clock basis for plan times.")
    departure_local: str = Field(description="HH:MM local departure.")
    trailhead_start_local: str = Field(description="HH:MM local trailhead start.")
    trailhead_finish_local: str = Field(description="HH:MM local trailhead finish.")
    expected_return_local: str = Field(description="HH:MM local expected return.")
    drive_minutes_low: int = Field(description="Cited drive-time lower bound.")
    drive_minutes_high: int = Field(description="Cited drive-time upper bound.")
    gate_open_local: str = Field(description="HH:MM local gate opening.")
    gate_close_local: str = Field(description="HH:MM local gate closing.")


class VersionCitations(BaseModel):
    travel_read_reference: str = Field(description="Cited TrailAccess read.")
    forecast_version: str = Field(description="Cited SkyWatch forecast version.")
    alert_standing_reference: str = Field(description="Cited ParkNotices standing.")


class OutingVersion(BaseModel):
    version_number: int = Field(ge=1, description="Monotonic version number.")
    case_id: str = Field(description="Owning outing case.")
    service_date: str = Field(description="Outing date.")
    status: Literal["OPEN", "CANCELLED"] = Field(description="Version status.")
    publication_reason: Literal["INITIAL", "UPSTREAM_CHANGE", "CORRECTION", "REOPEN", "CANCELLATION"] = Field(
        description="Why this version was published."
    )
    supersedes_version_number: Optional[int] = Field(default=None, description="Version this one replaces.")
    superseded_by_version_number: Optional[int] = Field(default=None, description="Version that replaced this one.")
    is_current: bool = Field(description="True only for the latest published version.")
    approved_route: Optional[ApprovedRoute] = Field(default=None, description="Approved route, null when CANCELLED.")
    meeting_point: Optional[MeetingPoint] = Field(default=None, description="Meeting point, null when CANCELLED.")
    timing: Optional[VersionTiming] = Field(default=None, description="Plan times, null when CANCELLED.")
    citations: Optional[VersionCitations] = Field(default=None, description="Frozen citations, null when CANCELLED.")
    advisory_notes: List[str] = Field(default_factory=list, description="Advisory notes carried into the plan.")
    cancellation_reason_code: Optional[str] = Field(default=None, description="Cancellation reason code.")
    published_at: str = Field(description="UTC instant of publication.")


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_INSTANT, description="Runtime-owned current instant (UTC).")
    outing_cases: Dict[str, OutingCase] = Field(
        default_factory=lambda: {
            CASE_ID: OutingCase(
                case_id=CASE_ID,
                club_name="Blue Ridge Walking Club",
                service_date=SERVICE_DATE,
                planned_start_local="07:00",
                planned_end_local="14:00",
                on_trail_by_local="08:00",
                return_by_local="14:00",
                origin_name="West Asheville Park-and-Ride",
                case_status="OPEN",
                current_version_number=0,
                created_at=OPENING_INSTANT,
            )
        },
        description="Outing cases keyed by case_id.",
    )
    candidates: Dict[str, CandidateRoute] = Field(default_factory=dict, description="Pinned candidates.")
    travel_reads: Dict[str, TravelTimeRead] = Field(default_factory=dict, description="Travel reads.")
    forecast_citations: Dict[str, ForecastCitation] = Field(default_factory=dict, description="Forecast citations.")
    observed_history: Dict[str, ObservedHistoryCitation] = Field(default_factory=dict, description="Observed history.")
    alert_standings: Dict[str, AlertStanding] = Field(default_factory=dict, description="Alert standings.")
    comparisons: Dict[str, RouteComparison] = Field(default_factory=dict, description="Route comparisons.")
    approvals: Dict[str, RouteApproval] = Field(default_factory=dict, description="Route approvals.")
    outing_versions: Dict[str, OutingVersion] = Field(default_factory=dict, description="Published versions.")
    candidate_seq: int = Field(default=0, ge=0, description="Last issued candidate number.")
    comparison_seq: int = Field(default=0, ge=0, description="Last issued comparison number.")
    approval_seq: int = Field(default=0, ge=0, description="Last issued approval number.")


AUTHORING_POLICY = {
    "seed": [
        "/outing_cases",
        "/candidates",
        "/travel_reads",
        "/forecast_citations",
        "/observed_history",
        "/alert_standings",
        "/comparisons",
        "/approvals",
        "/outing_versions",
    ],
    "advance": [],
    "protected": [
        "/outing_cases/*/case_id",
        "/outing_cases/*/club_name",
        "/outing_cases/*/service_date",
        "/outing_cases/*/created_at",
        "/outing_versions/*/published_at",
    ],
    "collections": {
        "/outing_cases": {"key": "case_id"},
        "/candidates": {
            "key": "candidate_id",
            "counter": "/candidate_seq",
            "counter_prefix": "CAND-",
            "counter_offset": 0,
        },
        "/travel_reads": {"key": "read_reference"},
        "/forecast_citations": {"key": "forecast_version"},
        "/observed_history": {"key": "history_reference"},
        "/alert_standings": {"key": "standing_reference"},
        "/comparisons": {
            "key": "comparison_reference",
            "counter": "/comparison_seq",
            "counter_prefix": "CMP-",
            "counter_offset": 0,
        },
        "/approvals": {
            "key": "approval_reference",
            "counter": "/approval_seq",
            "counter_prefix": "APR-",
            "counter_offset": 0,
        },
        "/outing_versions": {"key": "version_number"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate cross-record invariants the authoring host cannot check itself."""
    cases = after.get("outing_cases") or {}
    for case_id, old in (before.get("outing_cases") or {}).items():
        new = cases.get(case_id)
        if new is None:
            raise ValueError(f"outing case {case_id} cannot be removed")
        for fld in ("case_id", "club_name", "service_date", "created_at"):
            if old.get(fld) != new.get(fld):
                raise ValueError(f"outing case {case_id} field {fld} is immutable")

    for key, row in (after.get("candidates") or {}).items():
        if row.get("case_id") not in cases:
            raise ValueError(f"candidate {key} field case_id must name an existing outing case")
        if row.get("site_code") not in SITE_CODES:
            raise ValueError(f"candidate {key} field site_code must be one of {sorted(SITE_CODES)}")
        if row.get("status") not in ("PINNED", "WITHDRAWN", "SUPERSEDED"):
            raise ValueError(f"candidate {key} field status must be PINNED, WITHDRAWN or SUPERSEDED")

    for key, row in (after.get("travel_reads") or {}).items():
        case = cases.get(row.get("case_id"))
        if case is None:
            raise ValueError(f"travel read {key} field case_id must name an existing outing case")
        if row.get("service_date") != case.get("service_date"):
            raise ValueError(
                f"travel read {key} field service_date must equal the case service date {case.get('service_date')}"
            )
        if row.get("site_code") not in SITE_CODES:
            raise ValueError(f"travel read {key} field site_code must be one of {sorted(SITE_CODES)}")

    for key, row in (after.get("forecast_citations") or {}).items():
        if row.get("case_id") not in cases:
            raise ValueError(f"forecast citation {key} field case_id must name an existing outing case")
        if row.get("site_code") not in SITE_CODES:
            raise ValueError(f"forecast citation {key} field site_code must be one of {sorted(SITE_CODES)}")

    for key, row in (after.get("observed_history") or {}).items():
        case = cases.get(row.get("case_id"))
        if case is None:
            raise ValueError(f"observed history {key} field case_id must name an existing outing case")
        if (row.get("observed_date") or "") >= (case.get("service_date") or ""):
            raise ValueError(
                f"observed history {key} field observed_date must precede the service date {case.get('service_date')}"
            )

    for key, row in (after.get("alert_standings") or {}).items():
        case = cases.get(row.get("case_id"))
        if case is None:
            raise ValueError(f"alert standing {key} field case_id must name an existing outing case")
        if row.get("service_date") != case.get("service_date"):
            raise ValueError(f"alert standing {key} field service_date must equal {case.get('service_date')}")
        for notice in [row.get("blocking_notice")] + list(row.get("advisories") or []):
            if not notice:
                continue
            if (notice.get("effective_from") or "") > row.get("service_date", "") or (
                notice.get("effective_to") or ""
            ) < row.get("service_date", ""):
                raise ValueError(
                    f"alert standing {key} quotes notice {notice.get('notice_id')} whose effective window "
                    f"{notice.get('effective_from')} to {notice.get('effective_to')} does not cover "
                    f"{row.get('service_date')}"
                )

    for key, row in (after.get("comparisons") or {}).items():
        for cand in row.get("ranked_candidate_ids") or []:
            if cand not in (after.get("candidates") or {}):
                raise ValueError(f"comparison {key} field ranked_candidate_ids names unknown candidate {cand}")
        for assess in row.get("candidate_assessments") or []:
            if assess.get("candidate_id") not in (after.get("candidates") or {}):
                raise ValueError(
                    f"comparison {key} field candidate_assessments names unknown candidate {assess.get('candidate_id')}"
                )

    for key, row in (after.get("approvals") or {}).items():
        if row.get("candidate_id") not in (after.get("candidates") or {}):
            raise ValueError(f"approval {key} field candidate_id names an unknown candidate")
        if row.get("comparison_reference") not in (after.get("comparisons") or {}):
            raise ValueError(f"approval {key} field comparison_reference names an unknown comparison")

    versions = after.get("outing_versions") or {}
    current = [v for v in versions.values() if v.get("is_current")]
    if len(current) > 1:
        raise ValueError("outing_versions may hold at most one is_current version")
    for key, row in versions.items():
        if str(row.get("version_number")) != str(key):
            raise ValueError(f"outing version {key} must be stored under its version_number")
        if row.get("case_id") not in cases:
            raise ValueError(f"outing version {key} field case_id must name an existing outing case")
        superseded_by = row.get("superseded_by_version_number")
        if superseded_by is not None and str(superseded_by) not in versions:
            raise ValueError(f"outing version {key} field superseded_by_version_number names an unknown version")
        if row.get("status") == "CANCELLED" and (row.get("approved_route") or row.get("meeting_point")):
            raise ValueError(f"outing version {key} is CANCELLED and must carry no approved_route or meeting_point")
    for case_id, case in cases.items():
        numbers = [v.get("version_number") for v in versions.values() if v.get("case_id") == case_id]
        latest = max(numbers) if numbers else 0
        if case.get("current_version_number") != latest:
            raise ValueError(
                f"outing case {case_id} field current_version_number is {case.get('current_version_number')} "
                f"but the latest published version is {latest}"
            )


class OutingDesk:
    """The Blue Ridge Walking Club organizer's outing case desk."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers

    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    def _now(self) -> str:
        return self.config.current_time

    def _case(self, state: dict, case_id: object) -> Optional[dict]:
        if not _is_str(case_id):
            return None
        return (state.get("outing_cases") or {}).get(case_id)

    def _next_ref(self, state: dict, field: str, prefix: str, taken: Dict[str, JsonValue]) -> str:
        number = int(state.get(field) or 0)
        while True:
            number += 1
            ref = f"{prefix}{number}"
            if ref not in taken:
                break
        state[field] = number
        return ref

    def _current_standing(self, state: dict, site_code: str) -> Optional[dict]:
        for row in (state.get("alert_standings") or {}).values():
            if row.get("site_code") == site_code and row.get("standing_status") == "CURRENT":
                return row
        return None

    def _current_forecast(self, state: dict, site_code: str) -> Optional[dict]:
        for row in (state.get("forecast_citations") or {}).values():
            if row.get("site_code") == site_code and row.get("citation_status") == "CURRENT":
                return row
        return None

    def _current_read(self, state: dict, site_code: str) -> Optional[dict]:
        for row in (state.get("travel_reads") or {}).values():
            if row.get("site_code") == site_code and row.get("read_status") == "CURRENT":
                return row
        return None

    def _current_comparison(self, state: dict) -> Optional[dict]:
        for row in (state.get("comparisons") or {}).values():
            if row.get("comparison_status") == "CURRENT":
                return row
        return None

    def _current_approval_ref(self, state: dict) -> Optional[str]:
        for ref, row in (state.get("approvals") or {}).items():
            if row.get("approval_status") == "CURRENT":
                return ref
        return None

    def _current_version(self, state: dict, case_id: str) -> Optional[dict]:
        found = None
        for row in (state.get("outing_versions") or {}).values():
            if row.get("case_id") == case_id and row.get("is_current"):
                found = row
        return found

    def _drop_approval(self, state: dict, approval_ref: Optional[str]) -> Optional[str]:
        if not approval_ref:
            return None
        row = (state.get("approvals") or {}).get(approval_ref)
        if row is None or row.get("approval_status") != "CURRENT":
            return None
        row["approval_status"] = "SUPERSEDED"
        return approval_ref

    def _approval_rests_on(self, state: dict, kind: str, value: str) -> Optional[str]:
        ref = self._current_approval_ref(state)
        if not ref:
            return None
        approval = state["approvals"][ref]
        comparison = (state.get("comparisons") or {}).get(approval.get("comparison_reference"))
        if comparison is None:
            return ref
        for assess in comparison.get("candidate_assessments") or []:
            if kind == "travel" and assess.get("travel_read_reference") == value:
                return ref
            if kind == "forecast" and assess.get("forecast_version") == value:
                return ref
            if kind == "standing" and assess.get("alert_standing_reference") == value:
                return ref
            if kind == "candidate" and assess.get("candidate_id") == value:
                return ref
        return None

    def _blocking_for(self, standing: Optional[dict], service_date: str) -> Optional[dict]:
        if not standing:
            return None
        notice = standing.get("blocking_notice")
        if not notice:
            return None
        if (notice.get("effective_from") or "") <= service_date <= (notice.get("effective_to") or ""):
            return notice
        return None

    def _advisory_notes(self, standing: Optional[dict]) -> List[str]:
        notes: List[str] = []
        if not standing:
            return notes
        for notice in standing.get("advisories") or []:
            notes.append(
                f"{notice.get('category')} {notice.get('notice_id')} "
                f"(effective {notice.get('effective_from')} to {notice.get('effective_to')}): "
                f"{notice.get('advice')}"
            )
        return notes

    def _forecast_covers(self, forecast: Optional[dict], case: dict) -> bool:
        if not forecast:
            return False
        start = _parse_instant(forecast.get("window_start_local"))
        end = _parse_instant(forecast.get("window_end_local"))
        if start is None or end is None:
            return False
        try:
            need_start = _at(case["service_date"], case["planned_start_local"])
            need_end = _at(case["service_date"], case["planned_end_local"])
        except (KeyError, ValueError):
            return False
        return start <= need_start and end >= need_end

    def _num_suffix(self, ref: str) -> int:
        digits = "".join(ch for ch in ref if ch.isdigit())
        return int(digits) if digits else 0

    def _sorted_rows(self, rows: Dict[str, dict], field: str) -> List[dict]:
        return [rows[key] for key in sorted(rows, key=lambda k: (self._num_suffix(str(k)), str(k)))]

    def _case_children(self, state: dict, case_id: str) -> Dict[str, List[dict]]:
        def pick(table: str) -> List[dict]:
            rows = {k: v for k, v in (state.get(table) or {}).items() if v.get("case_id") == case_id}
            return self._sorted_rows(rows, "case_id")

        return {
            "candidates": pick("candidates"),
            "travel_reads": pick("travel_reads"),
            "forecast_citations": pick("forecast_citations"),
            "observed_history_citations": pick("observed_history"),
            "alert_standings": pick("alert_standings"),
            "comparisons": pick("comparisons"),
            "approvals": pick("approvals"),
        }

    # ------------------------------------------------------------------- tools

    @tool
    def get_desk_reference(self) -> dict:
        """Read the desk's closed catalogs and the outing case ids.

        Returns the shared park site codes with their trailhead and day-use names, the
        difficulty codes, the alert categories split into blocking and advisory, the
        version statuses, publication reasons, cancellation reason codes, the units, the
        clock basis and every outing case with its service date and case status.

        Returns:
            dict: catalog object with site_codes, difficulty_codes, alert_categories,
            version_statuses, publication_reasons, cancellation_reason_codes, units,
            clock_basis and cases (case_id, service_date, case_status,
            current_version_number).
        """
        try:
            cases = [
                {
                    "case_id": row.case_id,
                    "service_date": row.service_date,
                    "case_status": row.case_status,
                    "current_version_number": row.current_version_number,
                }
                for row in sorted(self.config.outing_cases.values(), key=lambda c: c.case_id)
            ]
            return {
                "site_codes": [
                    {"site_code": code, "name": name} for code, name in SITE_CODES.items()
                ],
                "difficulty_codes": list(DIFFICULTY_CODES),
                "alert_categories": {
                    "blocking": list(BLOCKING_CATEGORIES),
                    "advisory": list(ADVISORY_CATEGORIES),
                },
                "version_statuses": list(VERSION_STATUSES),
                "publication_reasons": list(PUBLICATION_REASONS),
                "cancellation_reason_codes": list(CANCELLATION_REASON_CODES),
                "units": {
                    "distance": "miles",
                    "elevation": "feet",
                    "drive_time": "minutes",
                    "temperature": "fahrenheit",
                    "wind": "mph",
                    "fee": "USD",
                },
                "clock_basis": "America/New_York local for plan times; UTC instants for audit timestamps",
                "cases": cases,
            }
        except Exception:
            return self._err("internal_error", "The reference catalog could not be read.")

    @tool
    def get_outing_case(self, case_id: str) -> dict:
        """Read the full case dossier for one outing case.

        Args:
            case_id: Case key from get_desk_reference, for example OC-2026-07-25.

        Returns:
            dict: case record plus candidates, travel_reads, forecast_citations,
            observed_history_citations, alert_standings, comparisons and approvals for
            the case, and current_version (null before the first publication).
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        children = self._case_children(state, case["case_id"])
        current = self._current_version(state, case["case_id"])
        return {
            "case": case,
            "candidates": children["candidates"],
            "travel_reads": children["travel_reads"],
            "forecast_citations": children["forecast_citations"],
            "observed_history_citations": children["observed_history_citations"],
            "alert_standings": children["alert_standings"],
            "comparisons": children["comparisons"],
            "approvals": children["approvals"],
            "current_version": (
                None
                if current is None
                else {
                    "version_number": current["version_number"],
                    "status": current["status"],
                    "publication_reason": current["publication_reason"],
                    "is_current": current["is_current"],
                    "published_at": current["published_at"],
                }
            ),
        }

    @tool
    def add_candidate_route(
        self,
        case_id: str,
        site_code: str,
        route_reference: str,
        route_name: str,
        route_version_number: int,
        distance_miles: float,
        elevation_gain_feet: int,
        difficulty_code: str,
        typical_walking_minutes: int,
        route_kind: str,
    ) -> dict:
        """Pin a TrailGuide route version onto the case as a candidate.

        Copies the route facts read from TrailGuide at pin time so the comparison and
        approval rest on a fixed citation. Re-pinning the same route_reference at the
        same or a higher version with different facts supersedes the older pin and any
        CURRENT approval that cited it; a published version keeps its frozen copy.

        Args:
            case_id: Case key from get_desk_reference.
            site_code: SLATE_ROCK or TURKEY_CREEK.
            route_reference: TrailGuide route identifier, for example TG-ROUTE-1042.
            route_name: Route name exactly as TrailGuide publishes it.
            route_version_number: TrailGuide version number being pinned (>= 1).
            distance_miles: Distance in miles, greater than 0.
            elevation_gain_feet: Elevation gain in feet, greater than 0.
            difficulty_code: EASY, MODERATE or STRENUOUS.
            typical_walking_minutes: Typical walking time in minutes, greater than 0.
            route_kind: LOOP, OUT_AND_BACK or POINT_TO_POINT.

        Returns:
            dict: the new candidate record with candidate_id, status and pinned_at, plus
            superseded_candidates (older candidate ids) and approval_superseded.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_str(site_code) or site_code not in SITE_CODES:
            return self._err("unknown_site_code", "site_code must be SLATE_ROCK or TURKEY_CREEK.", "site_code")
        if not _is_str(difficulty_code) or difficulty_code not in DIFFICULTY_CODES:
            return self._err(
                "unknown_difficulty_code",
                "difficulty_code must be EASY, MODERATE or STRENUOUS.",
                "difficulty_code",
            )
        if not _is_str(route_kind) or route_kind not in ROUTE_KINDS:
            return self._err(
                "unknown_route_kind",
                "route_kind must be LOOP, OUT_AND_BACK or POINT_TO_POINT.",
                "route_kind",
            )
        if not _is_str(route_reference) or not route_reference.strip():
            return self._err("invalid_route_reference", "route_reference must be a non-blank string.", "route_reference")
        if not _is_str(route_name) or not route_name.strip():
            return self._err("invalid_route_name", "route_name must be a non-blank string.", "route_name")
        if not _is_int(route_version_number) or route_version_number < 1:
            return self._err(
                "invalid_route_version_number",
                "route_version_number must be an integer of at least 1.",
                "route_version_number",
            )
        if not _is_num(distance_miles) or distance_miles <= 0:
            return self._err("invalid_distance", "distance_miles must be a number greater than 0.", "distance_miles")
        if not _is_int(elevation_gain_feet) or elevation_gain_feet <= 0:
            return self._err(
                "invalid_elevation_gain",
                "elevation_gain_feet must be an integer greater than 0.",
                "elevation_gain_feet",
            )
        if not _is_int(typical_walking_minutes) or typical_walking_minutes <= 0:
            return self._err(
                "invalid_walking_minutes",
                "typical_walking_minutes must be an integer greater than 0.",
                "typical_walking_minutes",
            )

        facts = (
            float(distance_miles),
            int(elevation_gain_feet),
            difficulty_code,
            int(typical_walking_minutes),
            route_kind,
            route_name,
            site_code,
        )
        same_route = [
            row
            for row in state["candidates"].values()
            if row["case_id"] == case["case_id"] and row["route_reference"] == route_reference
        ]
        for row in same_route:
            if row["status"] != "PINNED":
                continue
            existing = (
                row["distance_miles"],
                row["elevation_gain_feet"],
                row["difficulty_code"],
                row["typical_walking_minutes"],
                row["route_kind"],
                row["route_name"],
                row["site_code"],
            )
            if row["route_version_number"] == route_version_number and existing == facts:
                return self._err(
                    "duplicate_candidate",
                    f"Candidate {row['candidate_id']} already pins route {route_reference} "
                    f"version {route_version_number} with these facts.",
                    "route_reference",
                )
        highest = max([row["route_version_number"] for row in same_route], default=0)
        if route_version_number < highest:
            return self._err(
                "older_route_version",
                f"Route {route_reference} is already pinned at version {highest}; "
                f"version {route_version_number} cannot be pinned over it.",
                "route_version_number",
            )

        superseded_candidates: List[str] = []
        approval_superseded: Optional[str] = None
        for row in same_route:
            if row["status"] == "PINNED":
                row["status"] = "SUPERSEDED"
                superseded_candidates.append(row["candidate_id"])
                hit = self._approval_rests_on(state, "candidate", row["candidate_id"])
                if hit and not approval_superseded:
                    approval_superseded = self._drop_approval(state, hit)

        candidate_id = self._next_ref(state, "candidate_seq", "CAND-", state["candidates"])
        now = self._now()
        state["candidates"][candidate_id] = {
            "candidate_id": candidate_id,
            "case_id": case["case_id"],
            "site_code": site_code,
            "route_reference": route_reference,
            "route_name": route_name,
            "route_version_number": int(route_version_number),
            "distance_miles": float(distance_miles),
            "elevation_gain_feet": int(elevation_gain_feet),
            "difficulty_code": difficulty_code,
            "typical_walking_minutes": int(typical_walking_minutes),
            "route_kind": route_kind,
            "status": "PINNED",
            "pinned_at": now,
        }
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The candidate could not be recorded: {exc}", "case_id")
        row = self.config.candidates[candidate_id].model_dump()
        row["superseded_candidates"] = superseded_candidates
        row["approval_superseded"] = approval_superseded
        return row

    @tool
    def withdraw_candidate_route(self, case_id: str, candidate_id: str) -> dict:
        """Retire a pinned candidate the organizer no longer wants to compare.

        The pin becomes WITHDRAWN and can no longer be compared, approved or published.
        A candidate named by the current published version cannot be withdrawn; publish a
        replacement version or cancel the outing first. Withdrawing a candidate cited by
        the CURRENT approval also supersedes that approval.

        Args:
            case_id: Case key from get_desk_reference.
            candidate_id: Candidate key from add_candidate_route or get_outing_case.

        Returns:
            dict: candidate_id, status WITHDRAWN, withdrawn_at and approval_superseded.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_str(candidate_id) or candidate_id not in state["candidates"]:
            return self._err("unknown_candidate", "No candidate exists for that candidate_id.", "candidate_id")
        row = state["candidates"][candidate_id]
        if row["case_id"] != case["case_id"]:
            return self._err("unknown_candidate", "That candidate belongs to a different case.", "candidate_id")
        if row["status"] != "PINNED":
            return self._err(
                "candidate_not_pinned",
                f"Candidate {candidate_id} is already {row['status']} and cannot be withdrawn.",
                "candidate_id",
            )
        current = self._current_version(state, case["case_id"])
        if current is not None and (current.get("approved_route") or {}).get("candidate_id") == candidate_id:
            return self._err(
                "candidate_in_published_version",
                f"Candidate {candidate_id} is named in current version {current['version_number']}; "
                "publish a replacement version or cancel the outing instead of withdrawing it.",
                "candidate_id",
            )
        approval_superseded = self._drop_approval(
            state, self._approval_rests_on(state, "candidate", candidate_id)
        )
        row["status"] = "WITHDRAWN"
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The candidate could not be withdrawn: {exc}", "candidate_id")
        return {
            "candidate_id": candidate_id,
            "status": "WITHDRAWN",
            "withdrawn_at": self._now(),
            "approval_superseded": approval_superseded,
        }

    @tool
    def record_travel_read(
        self,
        case_id: str,
        read_reference: str,
        site_code: str,
        origin_code: str,
        service_date: str,
        departure_window_start_local: str,
        departure_window_end_local: str,
        drive_minutes_low: int,
        drive_minutes_high: int,
        gate_open_local: str,
        gate_close_local: str,
        parking_status: str,
        park_road_access: str,
        day_use_fee_usd: float,
    ) -> dict:
        """Freeze a TrailAccess drive-time and access read onto the case.

        The frozen band, gate hours, parking and park-road access drive the arrival and
        return arithmetic at publication. A newer read for the same site and origin
        supersedes the older one and supersedes any CURRENT approval whose comparison
        cited it.

        Args:
            case_id: Case key from get_desk_reference.
            read_reference: TrailAccess read number, for example TA-2511; it must be a
                reference not already recorded, because a RETRACTED or SUPERSEDED read
                reference can never be revived.
            site_code: SLATE_ROCK or TURKEY_CREEK.
            origin_code: TrailAccess origin key, for example WAV-PR.
            service_date: Date the read was issued for, YYYY-MM-DD; must equal the case date.
            departure_window_start_local: HH:MM local start of the departure window.
            departure_window_end_local: HH:MM local end of the departure window.
            drive_minutes_low: Lower bound of the drive-time band in minutes.
            drive_minutes_high: Upper bound of the drive-time band in minutes.
            gate_open_local: HH:MM local gate opening.
            gate_close_local: HH:MM local gate closing.
            parking_status: AMPLE, LIMITED, FULL or UNKNOWN.
            park_road_access: OPEN, RESTRICTED or CLOSED.
            day_use_fee_usd: Day-use fee in USD, 0 when none.

        Returns:
            dict: the frozen read with read_status CURRENT and recorded_at, plus
            superseded_read_reference and approval_superseded.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_str(read_reference) or not read_reference.strip():
            return self._err("invalid_read_reference", "read_reference must be a non-blank string.", "read_reference")
        if not _is_str(site_code) or site_code not in SITE_CODES:
            return self._err("unknown_site_code", "site_code must be SLATE_ROCK or TURKEY_CREEK.", "site_code")
        if not _is_str(origin_code) or not origin_code.strip():
            return self._err("invalid_origin_code", "origin_code must be a non-blank string.", "origin_code")
        parsed_date = _parse_date(service_date)
        if parsed_date is None:
            return self._err("invalid_service_date", "service_date must be a YYYY-MM-DD date.", "service_date")
        if service_date != case["service_date"]:
            return self._err(
                "service_date_mismatch",
                f"The access read is for {service_date} but the case service date is {case['service_date']}.",
                "service_date",
            )
        win_start = _hhmm(departure_window_start_local)
        win_end = _hhmm(departure_window_end_local)
        if win_start is None or win_end is None:
            return self._err(
                "invalid_departure_window",
                "departure window bounds must be HH:MM local times.",
                "departure_window_start_local",
            )
        if win_start >= win_end:
            return self._err(
                "invalid_departure_window",
                "departure_window_start_local must be before departure_window_end_local.",
                "departure_window_start_local",
            )
        gate_open = _hhmm(gate_open_local)
        gate_close = _hhmm(gate_close_local)
        if gate_open is None or gate_close is None:
            return self._err(
                "invalid_gate_hours",
                "gate hours must be HH:MM local times.",
                "gate_open_local",
            )
        if gate_open >= gate_close:
            return self._err(
                "invalid_gate_hours",
                "gate_open_local must be before gate_close_local.",
                "gate_open_local",
            )
        if not _is_int(drive_minutes_low) or not _is_int(drive_minutes_high):
            return self._err(
                "invalid_drive_minutes",
                "drive_minutes_low and drive_minutes_high must be integers.",
                "drive_minutes_low",
            )
        if drive_minutes_low <= 0:
            return self._err(
                "invalid_drive_minutes", "drive_minutes_low must be greater than 0.", "drive_minutes_low"
            )
        if drive_minutes_high < drive_minutes_low:
            return self._err(
                "invalid_drive_minutes",
                "drive_minutes_high must be at least drive_minutes_low.",
                "drive_minutes_high",
            )
        if not _is_str(parking_status) or parking_status not in PARKING_STATUSES:
            return self._err(
                "unknown_parking_status",
                "parking_status must be AMPLE, LIMITED, FULL or UNKNOWN.",
                "parking_status",
            )
        if not _is_str(park_road_access) or park_road_access not in PARK_ROAD_ACCESS:
            return self._err(
                "unknown_park_road_access",
                "park_road_access must be OPEN, RESTRICTED or CLOSED.",
                "park_road_access",
            )
        if not _is_num(day_use_fee_usd) or day_use_fee_usd < 0:
            return self._err(
                "invalid_day_use_fee", "day_use_fee_usd must be a number of at least 0.", "day_use_fee_usd"
            )

        record = {
            "read_reference": read_reference,
            "case_id": case["case_id"],
            "site_code": site_code,
            "origin_code": origin_code,
            "service_date": service_date,
            "departure_window_start_local": departure_window_start_local,
            "departure_window_end_local": departure_window_end_local,
            "drive_minutes_low": int(drive_minutes_low),
            "drive_minutes_high": int(drive_minutes_high),
            "gate_open_local": gate_open_local,
            "gate_close_local": gate_close_local,
            "parking_status": parking_status,
            "park_road_access": park_road_access,
            "day_use_fee_usd": float(day_use_fee_usd),
            "read_status": "CURRENT",
            "recorded_at": self._now(),
        }
        existing = state["travel_reads"].get(read_reference)
        superseded_ref: Optional[str] = None
        approval_superseded: Optional[str] = None
        if existing is not None:
            if existing["case_id"] != case["case_id"]:
                return self._err(
                    "read_reference_taken",
                    f"read_reference {read_reference} is already recorded on another case.",
                    "read_reference",
                )
            if existing["read_status"] != "CURRENT":
                return self._err(
                    "read_reference_closed",
                    f"read_reference {read_reference} is {existing['read_status']} and cannot be revived; "
                    "record the coordinator's replacement read under its own new reference.",
                    "read_reference",
                )
            comparable = {k: v for k, v in existing.items() if k not in ("recorded_at", "read_status")}
            fresh = {k: v for k, v in record.items() if k not in ("recorded_at", "read_status")}
            if comparable != fresh:
                return self._err(
                    "read_reference_conflict",
                    f"read_reference {read_reference} is already recorded with different facts; "
                    "record the newer read under its own reference.",
                    "read_reference",
                )
            return {
                **existing,
                "superseded_read_reference": None,
                "approval_superseded": None,
            }

        for ref, row in state["travel_reads"].items():
            if ref == read_reference or row["case_id"] != case["case_id"]:
                continue
            if row["site_code"] == site_code and row["origin_code"] == origin_code and row["read_status"] == "CURRENT":
                row["read_status"] = "SUPERSEDED"
                superseded_ref = ref
                hit = self._approval_rests_on(state, "travel", ref)
                if hit and not approval_superseded:
                    approval_superseded = self._drop_approval(state, hit)
        state["travel_reads"][read_reference] = record
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The travel read could not be recorded: {exc}", "read_reference")
        return {
            **self.config.travel_reads[read_reference].model_dump(),
            "superseded_read_reference": superseded_ref,
            "approval_superseded": approval_superseded,
        }

    @tool
    def retract_travel_read(self, case_id: str, read_reference: str) -> dict:
        """Record that TrailAccess has withdrawn a travel-time read.

        The read becomes RETRACTED and can no longer be cited by a comparison, approval
        or publication. Retraction is allowed even when the current published version
        cites it: the version keeps its frozen citation but the public read reports
        STALE_REFERENCE until a replacement version publishes.

        Args:
            case_id: Case key from get_desk_reference.
            read_reference: Travel read to retire, from record_travel_read.

        Returns:
            dict: read_reference, read_status RETRACTED, retracted_at,
            approval_superseded and cited_by_current_version.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_str(read_reference) or read_reference not in state["travel_reads"]:
            return self._err("unknown_read", "No travel read exists for that read_reference.", "read_reference")
        row = state["travel_reads"][read_reference]
        if row["case_id"] != case["case_id"]:
            return self._err("unknown_read", "That travel read belongs to a different case.", "read_reference")
        if row["read_status"] == "RETRACTED":
            return self._err(
                "read_already_retracted", f"Travel read {read_reference} is already RETRACTED.", "read_reference"
            )
        if row["read_status"] == "SUPERSEDED":
            return self._err(
                "read_already_superseded",
                f"Travel read {read_reference} is already SUPERSEDED by a newer read.",
                "read_reference",
            )
        approval_superseded = self._drop_approval(state, self._approval_rests_on(state, "travel", read_reference))
        current = self._current_version(state, case["case_id"])
        cited = bool(current and (current.get("citations") or {}).get("travel_read_reference") == read_reference)
        row["read_status"] = "RETRACTED"
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The travel read could not be retracted: {exc}", "read_reference")
        return {
            "read_reference": read_reference,
            "read_status": "RETRACTED",
            "retracted_at": self._now(),
            "approval_superseded": approval_superseded,
            "cited_by_current_version": cited,
        }

    def _validate_forecast_periods(self, periods: object) -> Union[str, List[dict]]:
        if not isinstance(periods, list) or not periods:
            return "periods must be a non-empty list of hourly rows."
        cleaned: List[dict] = []
        for entry in periods:
            if not isinstance(entry, dict):
                return "each period must be an object."
            start = _local_instant(entry.get("start_local"))
            if start is None:
                return "each period start_local must be an ISO 8601 local instant with the -04:00 offset."
            temp = entry.get("temperature_f")
            if not _is_int(temp) or temp < -60 or temp > 140:
                return "each period temperature_f must be an integer between -60 and 140."
            precip = entry.get("precipitation_chance_percent")
            if not _is_int(precip) or precip < 0 or precip > 100:
                return "each period precipitation_chance_percent must be an integer between 0 and 100."
            wind = entry.get("wind_mph")
            if not _is_num(wind) or wind < 0 or wind > 100:
                return "each period wind_mph must be a number between 0 and 100."
            thunder = entry.get("thunder_risk")
            if not isinstance(thunder, bool):
                return "each period must carry a thunder_risk boolean."
            cleaned.append(
                {
                    "start_local": entry["start_local"],
                    "temperature_f": int(temp),
                    "precipitation_chance_percent": int(precip),
                    "wind_mph": float(wind),
                    "thunder_risk": thunder,
                }
            )
        return cleaned

    def _validate_observed_periods(self, periods: object) -> Union[str, List[dict]]:
        if not isinstance(periods, list) or not periods:
            return "periods must be a non-empty list of hourly rows."
        cleaned: List[dict] = []
        for entry in periods:
            if not isinstance(entry, dict):
                return "each period must be an object."
            start = _local_instant(entry.get("start_local"))
            if start is None:
                return "each period start_local must be an ISO 8601 local instant with the -04:00 offset."
            temp = entry.get("temperature_f")
            if not _is_int(temp) or temp < -60 or temp > 140:
                return "each period temperature_f must be an integer between -60 and 140."
            wind = entry.get("wind_mph")
            if not _is_num(wind) or wind < 0 or wind > 100:
                return "each period wind_mph must be a number between 0 and 100."
            precip = entry.get("precipitation_chance_percent")
            if not _is_int(precip) or precip < 0 or precip > 100:
                return "each period precipitation_chance_percent must be an integer between 0 and 100."
            text = entry.get("conditions_text")
            if not _is_str(text):
                return "each period conditions_text must be a string."
            cleaned.append(
                {
                    "start_local": entry["start_local"],
                    "temperature_f": int(temp),
                    "wind_mph": float(wind),
                    "precipitation_chance_percent": int(precip),
                    "conditions_text": text,
                }
            )
        return cleaned

    @tool
    def record_forecast_citation(
        self,
        case_id: str,
        forecast_version: str,
        site_code: str,
        window_start_local: str,
        window_end_local: str,
        periods: List[Dict[str, JsonValue]],
    ) -> dict:
        """Pin one numbered SkyWatch hourly forecast version for a site and hour window.

        The forecast stays a probability statement the comparison and publication cite; it
        never becomes an access or closure fact. A newer forecast_version for a site
        supersedes the older citation and any CURRENT approval that cited it; re-recording
        the same version corrects the transcription in place, while a version older than
        one already recorded for that site is refused.

        Args:
            case_id: Case key from get_desk_reference.
            forecast_version: SkyWatch numbered version, for example SW-2026-07-25-SLATE_ROCK-v1.
            site_code: SLATE_ROCK or TURKEY_CREEK.
            window_start_local: ISO 8601 local instant with -04:00 offset.
            window_end_local: ISO 8601 local instant with -04:00 offset; must cover 07:00-14:00
                on the service date for publication.
            periods: hourly rows with start_local, temperature_f, precipitation_chance_percent,
                wind_mph and thunder_risk.

        Returns:
            dict: the stored citation with period_count, periods, citation_status CURRENT and
            recorded_at, plus superseded_forecast_version and approval_superseded.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_str(forecast_version) or not forecast_version.strip():
            return self._err(
                "invalid_forecast_version", "forecast_version must be a non-blank string.", "forecast_version"
            )
        if not _is_str(site_code) or site_code not in SITE_CODES:
            return self._err("unknown_site_code", "site_code must be SLATE_ROCK or TURKEY_CREEK.", "site_code")
        start = _local_instant(window_start_local)
        if start is None:
            return self._err(
                "invalid_window_start",
                "window_start_local must be an ISO 8601 local instant with the -04:00 offset.",
                "window_start_local",
            )
        end = _local_instant(window_end_local)
        if end is None:
            return self._err(
                "invalid_window_end",
                "window_end_local must be an ISO 8601 local instant with the -04:00 offset.",
                "window_end_local",
            )
        if start >= end:
            return self._err(
                "invalid_window", "window_start_local must be before window_end_local.", "window_start_local"
            )
        if start.date().isoformat() != case["service_date"] or end.date().isoformat() != case["service_date"]:
            return self._err(
                "window_outside_service_date",
                f"The forecast window must fall on the case service date {case['service_date']}.",
                "window_start_local",
            )
        cleaned = self._validate_forecast_periods(periods)
        if isinstance(cleaned, str):
            return self._err("invalid_periods", cleaned, "periods")
        for period in cleaned:
            moment = _local_instant(period["start_local"])
            if moment is None or moment < start or moment >= end:
                return self._err(
                    "period_outside_window",
                    f"Period start_local {period['start_local']} lies outside the forecast window.",
                    "periods",
                )
        record = {
            "forecast_version": forecast_version,
            "case_id": case["case_id"],
            "site_code": site_code,
            "window_start_local": window_start_local,
            "window_end_local": window_end_local,
            "periods": cleaned,
            "citation_status": "CURRENT",
            "recorded_at": self._now(),
        }
        existing = state["forecast_citations"].get(forecast_version)
        superseded_version: Optional[str] = None
        approval_superseded: Optional[str] = None
        if existing is not None:
            if existing["case_id"] != case["case_id"]:
                return self._err(
                    "forecast_version_taken",
                    f"forecast_version {forecast_version} is already recorded on another case.",
                    "forecast_version",
                )
            if existing["site_code"] != site_code:
                return self._err(
                    "forecast_version_conflict",
                    f"forecast_version {forecast_version} is already recorded for site {existing['site_code']}.",
                    "forecast_version",
                )
        new_number = _version_suffix(forecast_version)
        if new_number is not None:
            for ref, row in state["forecast_citations"].items():
                if ref == forecast_version or row["case_id"] != case["case_id"]:
                    continue
                if row["site_code"] != site_code:
                    continue
                recorded_number = _version_suffix(ref)
                if recorded_number is not None and new_number < recorded_number:
                    return self._err(
                        "stale_forecast_version",
                        f"forecast_version {forecast_version} is older than forecast version {ref} "
                        f"already recorded for {site_code}; record the newer SkyWatch version.",
                        "forecast_version",
                    )
        for ref, row in state["forecast_citations"].items():
            if ref == forecast_version or row["case_id"] != case["case_id"]:
                continue
            if row["site_code"] == site_code and row["citation_status"] == "CURRENT":
                row["citation_status"] = "SUPERSEDED"
                superseded_version = ref
                hit = self._approval_rests_on(state, "forecast", ref)
                if hit and not approval_superseded:
                    approval_superseded = self._drop_approval(state, hit)
        if existing is not None and existing["citation_status"] != "CURRENT":
            hit = self._approval_rests_on(state, "forecast", forecast_version)
            if hit and not approval_superseded:
                approval_superseded = self._drop_approval(state, hit)
        state["forecast_citations"][forecast_version] = record
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The forecast citation could not be recorded: {exc}", "periods")
        stored = self.config.forecast_citations[forecast_version].model_dump()
        stored["period_count"] = len(stored["periods"])
        stored["superseded_forecast_version"] = superseded_version
        stored["approval_superseded"] = approval_superseded
        return stored

    @tool
    def record_observed_history(
        self,
        case_id: str,
        site_code: str,
        observed_date: str,
        window_start_local: str,
        window_end_local: str,
        periods: List[Dict[str, JsonValue]],
    ) -> dict:
        """Store a separate SkyWatch observed-conditions read for a prior Saturday.

        Kept apart from the forecast so history is never merged into the forecast
        citation: this record never satisfies the forecast requirement and never becomes a
        closure. Re-recording the same site, observed date and window corrects it in place.

        Args:
            case_id: Case key from get_desk_reference.
            site_code: SLATE_ROCK or TURKEY_CREEK.
            observed_date: Historical date YYYY-MM-DD, before the service date.
            window_start_local: ISO 8601 local instant with -04:00 offset.
            window_end_local: ISO 8601 local instant with -04:00 offset.
            periods: observed hourly rows with start_local, temperature_f, wind_mph,
                precipitation_chance_percent and conditions_text.

        Returns:
            dict: the stored observation with history_reference, period_count, periods,
            recorded_at and created (false when an existing row was corrected).
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_str(site_code) or site_code not in SITE_CODES:
            return self._err("unknown_site_code", "site_code must be SLATE_ROCK or TURKEY_CREEK.", "site_code")
        parsed_date = _parse_date(observed_date)
        if parsed_date is None:
            return self._err("invalid_observed_date", "observed_date must be a YYYY-MM-DD date.", "observed_date")
        if observed_date >= case["service_date"]:
            return self._err(
                "observed_date_not_historical",
                f"Observed history must be dated before the service date {case['service_date']}.",
                "observed_date",
            )
        start = _local_instant(window_start_local)
        end = _local_instant(window_end_local)
        if start is None or end is None:
            return self._err(
                "invalid_window",
                "window bounds must be ISO 8601 local instants with the -04:00 offset.",
                "window_start_local",
            )
        if start >= end:
            return self._err(
                "invalid_window", "window_start_local must be before window_end_local.", "window_start_local"
            )
        if start.date().isoformat() != observed_date or end.date().isoformat() != observed_date:
            return self._err(
                "window_outside_observed_date",
                f"The observed window must fall on {observed_date}.",
                "window_start_local",
            )
        cleaned = self._validate_observed_periods(periods)
        if isinstance(cleaned, str):
            return self._err("invalid_periods", cleaned, "periods")
        for period in cleaned:
            moment = _local_instant(period["start_local"])
            if moment is None or moment.date().isoformat() != observed_date:
                return self._err(
                    "period_outside_observed_date",
                    f"Period start_local {period['start_local']} does not fall on {observed_date}.",
                    "periods",
                )
            if moment < start or moment >= end:
                return self._err(
                    "period_outside_window",
                    f"Period start_local {period['start_local']} lies outside the observed window.",
                    "periods",
                )
        created = True
        history_reference = f"OBS-{site_code}-{observed_date}-{window_start_local[11:16].replace(':', '')}"
        for ref, row in state["observed_history"].items():
            if (
                row["case_id"] == case["case_id"]
                and row["site_code"] == site_code
                and row["observed_date"] == observed_date
                and row["window_start_local"] == window_start_local
                and row["window_end_local"] == window_end_local
            ):
                history_reference = ref
                created = False
                break
        state["observed_history"][history_reference] = {
            "history_reference": history_reference,
            "case_id": case["case_id"],
            "site_code": site_code,
            "observed_date": observed_date,
            "window_start_local": window_start_local,
            "window_end_local": window_end_local,
            "periods": cleaned,
            "recorded_at": self._now(),
        }
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The observation could not be recorded: {exc}", "periods")
        stored = self.config.observed_history[history_reference].model_dump()
        stored["period_count"] = len(stored["periods"])
        stored["created"] = created
        return stored

    def _check_notice(self, notice: object, categories: List[str]) -> Union[str, dict]:
        if not isinstance(notice, dict):
            return "each notice must be an object."
        category = notice.get("category")
        if not _is_str(category) or category not in categories:
            return f"notice category must be one of {', '.join(categories)}."
        notice_id = notice.get("notice_id")
        if not _is_str(notice_id) or not notice_id.strip():
            return "each notice needs a non-blank notice_id."
        start = _parse_date(notice.get("effective_from"))
        end = _parse_date(notice.get("effective_to"))
        if start is None or end is None:
            return "each notice needs effective_from and effective_to YYYY-MM-DD dates."
        if end < start:
            return "each notice effective_to must not precede effective_from."
        return {
            "category": category,
            "notice_id": notice_id,
            "effective_from": notice["effective_from"],
            "effective_to": notice["effective_to"],
        }

    @tool
    def record_alert_standing(
        self,
        case_id: str,
        standing_reference: str,
        site_code: str,
        service_date: str,
        read_at: str,
        blocking_notice: Optional[Dict[str, JsonValue]],
        advisories: List[Dict[str, JsonValue]],
    ) -> dict:
        """Freeze the ranger's ParkNotices standing for one site on the service date.

        A CURRENT standing carrying a TRAIL_CLOSURE or ROAD_CLOSURE covering the service
        date blocks approval and publication and makes the current OPEN version read
        BLOCKED_BY_NOTICE; a later standing that no longer quotes the closure is the only
        clearance. Advisory categories never block but their advice is carried into the
        outing notes. A standing with a later read_at for the same site supersedes the
        earlier one and any CURRENT approval that cited it.

        Args:
            case_id: Case key from get_desk_reference.
            standing_reference: ParkNotices standing read reference, for example PN-8801;
                reusing it corrects that standing.
            site_code: SLATE_ROCK or TURKEY_CREEK.
            service_date: Date read for, YYYY-MM-DD; must equal the case service date and lie
                inside every quoted notice window.
            read_at: UTC instant the standing was read; ordering key for supersession.
            blocking_notice: null, or {category (TRAIL_CLOSURE or ROAD_CLOSURE), notice_id,
                effective_from, effective_to, headline}.
            advisories: advisory notices, each {category (WILDLIFE, FIRE_RESTRICTION or
                CAMPGROUND_STATUS), notice_id, effective_from, effective_to, advice}; [] when none.

        Returns:
            dict: the stored standing with standing_status CURRENT, plus
            superseded_standing_reference and approval_superseded.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_str(standing_reference) or not standing_reference.strip():
            return self._err(
                "invalid_standing_reference",
                "standing_reference must be a non-blank string.",
                "standing_reference",
            )
        if not _is_str(site_code) or site_code not in SITE_CODES:
            return self._err("unknown_site_code", "site_code must be SLATE_ROCK or TURKEY_CREEK.", "site_code")
        if _parse_date(service_date) is None:
            return self._err("invalid_service_date", "service_date must be a YYYY-MM-DD date.", "service_date")
        if service_date != case["service_date"]:
            return self._err(
                "service_date_mismatch",
                f"The standing is for {service_date} but the case service date is {case['service_date']}.",
                "service_date",
            )
        moment = _parse_instant(read_at)
        if moment is None:
            return self._err(
                "invalid_read_at", "read_at must be an ISO 8601 instant with an offset.", "read_at"
            )
        blocking: Optional[dict] = None
        if blocking_notice is not None:
            checked = self._check_notice(blocking_notice, BLOCKING_CATEGORIES)
            if isinstance(checked, str):
                return self._err("invalid_blocking_notice", checked, "blocking_notice")
            headline = blocking_notice.get("headline")
            if not _is_str(headline) or not headline.strip():
                return self._err(
                    "invalid_blocking_notice",
                    "a blocking notice needs a non-blank headline.",
                    "blocking_notice",
                )
            checked["headline"] = headline
            blocking = checked
        if not isinstance(advisories, list):
            return self._err("invalid_advisories", "advisories must be a list.", "advisories")
        cleaned_advisories: List[dict] = []
        for notice in advisories:
            checked = self._check_notice(notice, ADVISORY_CATEGORIES)
            if isinstance(checked, str):
                return self._err("invalid_advisories", checked, "advisories")
            advice = notice.get("advice")
            if not _is_str(advice):
                return self._err("invalid_advisories", "each advisory needs an advice string.", "advisories")
            checked["advice"] = advice
            cleaned_advisories.append(checked)
        if blocking is not None:
            for notice in cleaned_advisories:
                if notice["notice_id"] == blocking["notice_id"]:
                    return self._err(
                        "notice_category_conflict",
                        f"Notice {blocking['notice_id']} is quoted both as a blocking notice and as an "
                        "advisory; the ranger's category decides one or the other.",
                        "advisories",
                    )
        for notice in ([blocking] if blocking else []) + cleaned_advisories:
            if not (notice["effective_from"] <= service_date <= notice["effective_to"]):
                return self._err(
                    "service_date_outside_notice_window",
                    f"{service_date} is not inside the effective window {notice['effective_from']} to "
                    f"{notice['effective_to']} quoted for notice {notice['notice_id']}.",
                    "service_date",
                )

        existing = state["alert_standings"].get(standing_reference)
        superseded_ref: Optional[str] = None
        approval_superseded: Optional[str] = None
        if existing is not None and existing["case_id"] != case["case_id"]:
            return self._err(
                "standing_reference_taken",
                f"standing_reference {standing_reference} is already recorded on another case.",
                "standing_reference",
            )
        for ref, row in state["alert_standings"].items():
            if ref == standing_reference or row["case_id"] != case["case_id"]:
                continue
            if row["site_code"] != site_code or row["standing_status"] != "CURRENT":
                continue
            prior = _parse_instant(row["read_at"])
            if prior is not None and prior > moment:
                return self._err(
                    "stale_read_at",
                    f"read_at {read_at} precedes the already recorded standing {ref} read at "
                    f"{row['read_at']} for {site_code}; record the later ranger read.",
                    "read_at",
                )
            row["standing_status"] = "SUPERSEDED"
            superseded_ref = ref
            hit = self._approval_rests_on(state, "standing", ref)
            if hit and not approval_superseded:
                approval_superseded = self._drop_approval(state, hit)
        if existing is not None and existing["standing_status"] != "CURRENT":
            hit = self._approval_rests_on(state, "standing", standing_reference)
            if hit and not approval_superseded:
                approval_superseded = self._drop_approval(state, hit)
        state["alert_standings"][standing_reference] = {
            "standing_reference": standing_reference,
            "case_id": case["case_id"],
            "site_code": site_code,
            "service_date": service_date,
            "read_at": read_at,
            "blocking_notice": blocking,
            "advisories": cleaned_advisories,
            "standing_status": "CURRENT",
        }
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The standing could not be recorded: {exc}", "advisories")
        stored = self.config.alert_standings[standing_reference].model_dump()
        stored["superseded_standing_reference"] = superseded_ref
        stored["approval_superseded"] = approval_superseded
        return stored

    @tool
    def write_route_comparison(
        self,
        case_id: str,
        ranked_candidate_ids: List[str],
        candidate_assessments: List[Dict[str, JsonValue]],
        rationale: str,
    ) -> dict:
        """Record the organizer's written, ranked route comparison for the case.

        Every PINNED candidate must be ranked, and each assessment must cite the CURRENT
        travel read, the CURRENT forecast citation and the CURRENT alert standing for its own
        site; observed-history references are optional. Writing again supersedes the
        previous comparison and any CURRENT approval that cited it.

        Args:
            case_id: Case key from get_desk_reference.
            ranked_candidate_ids: Candidate ids preferred first; must cover every PINNED candidate.
            candidate_assessments: one object per candidate with candidate_id,
                travel_read_reference, forecast_version, alert_standing_reference,
                observed_history_references (list, may be empty) and notes.
            rationale: the organizer's comparison in her own words, naming units
                (miles, feet, minutes, degrees F, mph).

        Returns:
            dict: the stored comparison with comparison_reference CMP-n and
            comparison_status CURRENT, plus superseded_comparison_reference and
            approval_superseded.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not isinstance(ranked_candidate_ids, list) or not ranked_candidate_ids:
            return self._err(
                "invalid_ranked_candidates",
                "ranked_candidate_ids must be a non-empty list of candidate ids.",
                "ranked_candidate_ids",
            )
        if not _is_str(rationale) or not rationale.strip():
            return self._err("empty_rationale", "rationale must be a non-empty written comparison.", "rationale")
        case_candidates = {
            key: row for key, row in state["candidates"].items() if row["case_id"] == case["case_id"]
        }
        pinned = [key for key, row in case_candidates.items() if row["status"] == "PINNED"]
        seen: List[str] = []
        for cand in ranked_candidate_ids:
            if not _is_str(cand) or cand not in case_candidates:
                return self._err(
                    "unknown_candidate",
                    f"Candidate {cand} is not recorded on case {case['case_id']}.",
                    "ranked_candidate_ids",
                )
            if cand in seen:
                return self._err(
                    "duplicate_candidate",
                    f"Candidate {cand} appears more than once in ranked_candidate_ids.",
                    "ranked_candidate_ids",
                )
            if case_candidates[cand]["status"] != "PINNED":
                return self._err(
                    "candidate_not_pinned",
                    f"Candidate {cand} is {case_candidates[cand]['status']} and cannot be compared.",
                    "ranked_candidate_ids",
                )
            seen.append(cand)
        missing = [cand for cand in pinned if cand not in seen]
        if missing:
            return self._err(
                "candidate_not_ranked",
                f"ranked_candidate_ids must cover every PINNED candidate; missing {', '.join(missing)}.",
                "ranked_candidate_ids",
            )
        if not isinstance(candidate_assessments, list) or not candidate_assessments:
            return self._err(
                "invalid_assessments",
                "candidate_assessments must be a non-empty list of assessment objects.",
                "candidate_assessments",
            )
        cleaned: List[dict] = []
        for entry in candidate_assessments:
            if not isinstance(entry, dict):
                return self._err("invalid_assessments", "each assessment must be an object.", "candidate_assessments")
            cand = entry.get("candidate_id")
            if not _is_str(cand) or cand not in case_candidates:
                return self._err(
                    "unknown_candidate",
                    f"Assessment names candidate {cand} which is not on case {case['case_id']}.",
                    "candidate_assessments",
                )
            if cand not in seen:
                return self._err(
                    "assessment_not_ranked",
                    f"Assessment candidate {cand} is not named in ranked_candidate_ids.",
                    "candidate_assessments",
                )
            if any(row["candidate_id"] == cand for row in cleaned):
                return self._err(
                    "duplicate_candidate",
                    f"Candidate {cand} is assessed more than once.",
                    "candidate_assessments",
                )
            site = case_candidates[cand]["site_code"]
            read_ref = entry.get("travel_read_reference")
            read = state["travel_reads"].get(read_ref) if _is_str(read_ref) else None
            if read is None:
                return self._err(
                    "unknown_travel_read",
                    f"Travel read {read_ref} is not recorded on the case.",
                    "candidate_assessments",
                )
            if read["read_status"] != "CURRENT":
                return self._err(
                    "stale_travel_read",
                    f"Travel read {read_ref} is {read['read_status']} and cannot be cited; "
                    "record the current TrailAccess read first.",
                    "candidate_assessments",
                )
            if read["site_code"] != site:
                return self._err(
                    "travel_read_site_mismatch",
                    f"Travel read {read_ref} covers {read['site_code']} but candidate {cand} is at {site}.",
                    "candidate_assessments",
                )
            forecast_ref = entry.get("forecast_version")
            forecast = state["forecast_citations"].get(forecast_ref) if _is_str(forecast_ref) else None
            if forecast is None:
                return self._err(
                    "unknown_forecast_version",
                    f"Forecast version {forecast_ref} is not recorded on the case.",
                    "candidate_assessments",
                )
            if forecast["citation_status"] != "CURRENT":
                return self._err(
                    "stale_forecast_version",
                    f"Forecast version {forecast_ref} is SUPERSEDED and cannot be cited.",
                    "candidate_assessments",
                )
            if forecast["site_code"] != site:
                return self._err(
                    "forecast_site_mismatch",
                    f"Forecast version {forecast_ref} covers {forecast['site_code']} but candidate "
                    f"{cand} is at {site}.",
                    "candidate_assessments",
                )
            standing_ref = entry.get("alert_standing_reference")
            standing = state["alert_standings"].get(standing_ref) if _is_str(standing_ref) else None
            if standing is None or standing["site_code"] != site:
                return self._err(
                    "unknown_alert_standing",
                    f"Alert standing {standing_ref} is not recorded for site {site}.",
                    "candidate_assessments",
                )
            if standing["standing_status"] != "CURRENT":
                return self._err(
                    "stale_alert_standing",
                    f"Alert standing {standing_ref} is {standing['standing_status']} and cannot be cited; "
                    "record the ranger's current standing for that site first.",
                    "candidate_assessments",
                )
            observed_refs = entry.get("observed_history_references", [])
            if observed_refs is None:
                observed_refs = []
            if not isinstance(observed_refs, list):
                return self._err(
                    "invalid_observed_references",
                    "observed_history_references must be a list of strings.",
                    "candidate_assessments",
                )
            cleaned_observed: List[str] = []
            for ref in observed_refs:
                row = state["observed_history"].get(ref) if _is_str(ref) else None
                if row is None or row["site_code"] != site:
                    return self._err(
                        "unknown_observed_history",
                        f"Observed-history reference {ref} is not recorded for site {site}.",
                        "candidate_assessments",
                    )
                cleaned_observed.append(ref)
            notes = entry.get("notes", "")
            if not _is_str(notes):
                return self._err("invalid_notes", "notes must be a string.", "candidate_assessments")
            cleaned.append(
                {
                    "candidate_id": cand,
                    "travel_read_reference": read_ref,
                    "forecast_version": forecast_ref,
                    "alert_standing_reference": standing_ref,
                    "observed_history_references": cleaned_observed,
                    "notes": notes,
                }
            )
        approval_superseded: Optional[str] = None
        superseded_ref: Optional[str] = None
        for ref, row in state["comparisons"].items():
            if row["case_id"] != case["case_id"] or row["comparison_status"] != "CURRENT":
                continue
            row["comparison_status"] = "SUPERSEDED"
            superseded_ref = ref
            if not approval_superseded:
                approval_superseded = self._drop_approval(state, self._current_approval_ref(state))
        comparison_reference = self._next_ref(state, "comparison_seq", "CMP-", state["comparisons"])
        state["comparisons"][comparison_reference] = {
            "comparison_reference": comparison_reference,
            "case_id": case["case_id"],
            "ranked_candidate_ids": list(seen),
            "candidate_assessments": cleaned,
            "rationale": rationale,
            "comparison_status": "CURRENT",
            "written_at": self._now(),
        }
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The comparison could not be written: {exc}", "rationale")
        stored = self.config.comparisons[comparison_reference].model_dump()
        stored["superseded_comparison_reference"] = superseded_ref
        stored["approval_superseded"] = approval_superseded
        return stored

    @tool
    def approve_route(
        self,
        case_id: str,
        candidate_id: str,
        comparison_reference: str,
        decision_outcome: str,
    ) -> dict:
        """Record the club's go/no-go decision for one candidate route.

        A GO decision is refused unless the candidate is PINNED at the highest pinned route
        version, the comparison is CURRENT and cites it with a CURRENT travel read whose
        park-road access is not CLOSED, the site's CURRENT standing carries no closure
        covering the service date, and a CURRENT forecast covers the plan window. A NO_GO
        decision is a completed decision that leads to cancel_outing. The previous CURRENT
        approval is superseded.

        Args:
            case_id: Case key from get_desk_reference.
            candidate_id: Candidate being decided on, from get_outing_case.
            comparison_reference: CURRENT comparison from write_route_comparison.
            decision_outcome: GO to approve the route, or NO_GO to record no approval.

        Returns:
            dict: the stored approval with approval_reference APR-n and approval_status
            CURRENT, plus gate_checks (null for NO_GO) and superseded_approval_reference.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_str(decision_outcome) or decision_outcome not in ("GO", "NO_GO"):
            return self._err(
                "invalid_decision_outcome", "decision_outcome must be GO or NO_GO.", "decision_outcome"
            )
        candidate = state["candidates"].get(candidate_id) if _is_str(candidate_id) else None
        if candidate is None or candidate["case_id"] != case["case_id"]:
            return self._err(
                "unknown_candidate", "No candidate on this case matches that candidate_id.", "candidate_id"
            )
        comparison = (
            state["comparisons"].get(comparison_reference) if _is_str(comparison_reference) else None
        )
        if comparison is None or comparison["case_id"] != case["case_id"]:
            return self._err(
                "unknown_comparison",
                "No comparison on this case matches that comparison_reference.",
                "comparison_reference",
            )
        if comparison["comparison_status"] != "CURRENT":
            return self._err(
                "stale_comparison",
                f"Comparison {comparison_reference} is SUPERSEDED; write the current comparison first.",
                "comparison_reference",
            )
        gate_checks: Optional[dict] = None
        if decision_outcome == "GO":
            if candidate["status"] != "PINNED":
                return self._err(
                    "candidate_not_pinned",
                    f"Candidate {candidate_id} is {candidate['status']} and cannot be approved.",
                    "candidate_id",
                )
            same_route = [
                row
                for row in state["candidates"].values()
                if row["case_id"] == case["case_id"] and row["route_reference"] == candidate["route_reference"]
            ]
            highest = max(row["route_version_number"] for row in same_route)
            if candidate["route_version_number"] < highest:
                return self._err(
                    "stale_route_version",
                    f"Route {candidate['route_reference']} is now pinned at version {highest}; "
                    f"candidate {candidate_id} pins version {candidate['route_version_number']}.",
                    "candidate_id",
                )
            assessment = None
            for row in comparison["candidate_assessments"]:
                if row["candidate_id"] == candidate_id:
                    assessment = row
                    break
            if assessment is None:
                return self._err(
                    "candidate_not_compared",
                    f"Comparison {comparison_reference} does not cite candidate {candidate_id}.",
                    "comparison_reference",
                )
            read = state["travel_reads"].get(assessment["travel_read_reference"])
            if read is None or read["read_status"] != "CURRENT":
                return self._err(
                    "stale_travel_read",
                    f"Travel read {assessment['travel_read_reference']} is no longer CURRENT; "
                    "write a new comparison citing the current read.",
                    "comparison_reference",
                )
            if read["park_road_access"] == "CLOSED":
                return self._err(
                    "park_road_closed",
                    f"Travel read {read['read_reference']} reports park-road access CLOSED for "
                    f"{candidate['site_code']}; the route cannot be approved.",
                    "candidate_id",
                )
            standing = self._current_standing(state, candidate["site_code"])
            if standing is None:
                return self._err(
                    "missing_alert_standing",
                    f"No CURRENT ParkNotices standing is recorded for {candidate['site_code']}; "
                    "record the ranger's read first.",
                    "candidate_id",
                )
            blocking = self._blocking_for(standing, case["service_date"])
            if blocking is not None:
                return self._err(
                    "effective_closure",
                    f"ParkNotices standing {standing['standing_reference']} carries a "
                    f"{blocking['category']} effective {blocking['effective_from']} to "
                    f"{blocking['effective_to']} covering {case['service_date']} for "
                    f"{candidate['site_code']}; the route cannot be approved.",
                    "candidate_id",
                )
            forecast = self._current_forecast(state, candidate["site_code"])
            if not self._forecast_covers(forecast, case):
                return self._err(
                    "forecast_missing_plan_window",
                    f"No CURRENT forecast for {candidate['site_code']} covers "
                    f"{case['planned_start_local']}-{case['planned_end_local']} on {case['service_date']}.",
                    "candidate_id",
                )
            gate_checks = {
                "route_version_current": True,
                "travel_read_current": True,
                "park_road_access": read["park_road_access"],
                "blocking_notice": None,
                "forecast_covers_plan_window": True,
            }
        superseded_ref = self._drop_approval(state, self._current_approval_ref(state))
        approval_reference = self._next_ref(state, "approval_seq", "APR-", state["approvals"])
        state["approvals"][approval_reference] = {
            "approval_reference": approval_reference,
            "case_id": case["case_id"],
            "candidate_id": candidate_id,
            "site_code": candidate["site_code"],
            "comparison_reference": comparison_reference,
            "decision_outcome": decision_outcome,
            "approval_status": "CURRENT",
            "decided_at": self._now(),
        }
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The approval could not be recorded: {exc}", "candidate_id")
        stored = self.config.approvals[approval_reference].model_dump()
        stored["gate_checks"] = gate_checks
        stored["superseded_approval_reference"] = superseded_ref
        return stored

    def _plan_validity(self, state: dict, case: dict, version: dict) -> str:
        if version["status"] == "CANCELLED":
            return "CANCELLED"
        site = (version.get("approved_route") or {}).get("site_code")
        standing = self._current_standing(state, site) if site else None
        if self._blocking_for(standing, case["service_date"]) is not None:
            return "BLOCKED_BY_NOTICE"
        citations = version.get("citations") or {}
        read = state["travel_reads"].get(citations.get("travel_read_reference"))
        if read is None or read["read_status"] != "CURRENT":
            return "STALE_REFERENCE"
        forecast = state["forecast_citations"].get(citations.get("forecast_version"))
        if forecast is None or forecast["citation_status"] != "CURRENT":
            return "STALE_REFERENCE"
        cited_standing = state["alert_standings"].get(citations.get("alert_standing_reference"))
        if cited_standing is None or cited_standing["standing_status"] != "CURRENT":
            return "STALE_REFERENCE"
        return "CURRENT"

    @tool
    def publish_outing_version(
        self,
        case_id: str,
        candidate_id: str,
        expected_version_number: int,
        publication_reason: str,
        meeting_point_name: str,
        origin_code: str,
        departure_local: str,
        trailhead_start_local: str,
        expected_return_local: str,
        forecast_version: str,
    ) -> dict:
        """Issue the next immutable numbered outing version for the service date.

        Requires a CURRENT GO approval for the candidate and derives the timing rather than
        trusting it: earliest and latest arrival (departure plus the cited drive band) must
        be at or after gate open with the latest at or before the trailhead start, which is
        never after 08:00; the expected return must be at or after the trailhead start plus
        the pinned walking time, at or before 14:00 and before gate close. A closure or
        park-road closure effective on the service date refuses publication. The previous
        version stays readable as superseded.

        Args:
            case_id: Case key from get_desk_reference.
            candidate_id: Approved candidate to publish; must match the CURRENT GO approval.
            expected_version_number: the case's current_version_number last read (0 before the
                first publication); a mismatch is a version conflict.
            publication_reason: INITIAL (only before any publication), UPSTREAM_CHANGE,
                CORRECTION, or REOPEN (only when the current version is CANCELLED).
            meeting_point_name: meeting point shown to walkers, for example West Asheville
                Park-and-Ride.
            origin_code: TrailAccess origin code from the cited travel read, for example WAV-PR.
            departure_local: HH:MM America/New_York departure, inside the read's departure window.
            trailhead_start_local: HH:MM local trailhead start, at or before 08:00 and at or
                after the latest computed arrival.
            expected_return_local: HH:MM local expected return.
            forecast_version: the CURRENT SkyWatch forecast version for the approved site
                covering 07:00-14:00.

        Returns:
            dict: the full immutable version record with version_number, status OPEN,
            supersedes_version_number, approved_route, meeting_point, timing, citations and
            advisory_notes; read it back with get_outing_version.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_int(expected_version_number) or expected_version_number < 0:
            return self._err(
                "invalid_expected_version_number",
                "expected_version_number must be an integer of at least 0.",
                "expected_version_number",
            )
        if expected_version_number != case["current_version_number"]:
            return self._err(
                "version_conflict",
                f"expected_version_number {expected_version_number} does not match the case's current "
                f"version {case['current_version_number']}.",
                "expected_version_number",
            )
        if not _is_str(publication_reason) or publication_reason not in (
            "INITIAL",
            "UPSTREAM_CHANGE",
            "CORRECTION",
            "REOPEN",
        ):
            return self._err(
                "invalid_publication_reason",
                "publication_reason must be INITIAL, UPSTREAM_CHANGE, CORRECTION or REOPEN.",
                "publication_reason",
            )
        prior = self._current_version(state, case["case_id"])
        if publication_reason == "INITIAL" and case["current_version_number"] != 0:
            return self._err(
                "invalid_publication_reason",
                f"INITIAL applies only before any publication; the case is at version "
                f"{case['current_version_number']}. Use UPSTREAM_CHANGE or CORRECTION.",
                "publication_reason",
            )
        if publication_reason == "REOPEN" and (prior is None or prior["status"] != "CANCELLED"):
            return self._err(
                "invalid_publication_reason",
                "REOPEN applies only when the current version is CANCELLED.",
                "publication_reason",
            )
        if publication_reason in ("UPSTREAM_CHANGE", "CORRECTION") and (
            prior is None or prior["status"] == "CANCELLED"
        ):
            return self._err(
                "invalid_publication_reason",
                f"{publication_reason} replaces an OPEN version; publish with REOPEN for a cancelled case.",
                "publication_reason",
            )
        if not _is_str(meeting_point_name) or not meeting_point_name.strip():
            return self._err(
                "invalid_meeting_point", "meeting_point_name must be a non-blank string.", "meeting_point_name"
            )
        if not _is_str(origin_code) or not origin_code.strip():
            return self._err("invalid_origin_code", "origin_code must be a non-blank string.", "origin_code")
        candidate = state["candidates"].get(candidate_id) if _is_str(candidate_id) else None
        if candidate is None or candidate["case_id"] != case["case_id"]:
            return self._err(
                "unknown_candidate", "No candidate on this case matches that candidate_id.", "candidate_id"
            )
        if candidate["status"] != "PINNED":
            return self._err(
                "candidate_not_pinned",
                f"Candidate {candidate_id} is {candidate['status']} and cannot be published.",
                "candidate_id",
            )
        approval_ref = self._current_approval_ref(state)
        if approval_ref is None:
            return self._err(
                "missing_approval",
                "No CURRENT approval is recorded; approve a route before publishing.",
                "candidate_id",
            )
        approval = state["approvals"][approval_ref]
        if approval["decision_outcome"] != "GO" or approval["candidate_id"] != candidate_id:
            return self._err(
                "approval_mismatch",
                f"The CURRENT approval {approval_ref} is {approval['decision_outcome']} for candidate "
                f"{approval['candidate_id']}; approve {candidate_id} with GO before publishing.",
                "candidate_id",
            )
        comparison = state["comparisons"].get(approval["comparison_reference"])
        if comparison is None or comparison["comparison_status"] != "CURRENT":
            return self._err(
                "stale_comparison",
                "The comparison behind the CURRENT approval is no longer CURRENT; write the comparison "
                "and approve again.",
                "candidate_id",
            )
        assessment = None
        for row in comparison["candidate_assessments"]:
            if row["candidate_id"] == candidate_id:
                assessment = row
                break
        if assessment is None:
            return self._err(
                "candidate_not_compared",
                f"Comparison {comparison['comparison_reference']} does not cite candidate {candidate_id}.",
                "candidate_id",
            )
        read = state["travel_reads"].get(assessment["travel_read_reference"])
        if read is None or read["read_status"] != "CURRENT":
            return self._err(
                "stale_travel_read",
                "The travel read behind the approval is no longer CURRENT; record the current read and "
                "write a new comparison.",
                "candidate_id",
            )
        if read["park_road_access"] == "CLOSED":
            return self._err(
                "park_road_closed",
                f"Travel read {read['read_reference']} reports park-road access CLOSED for "
                f"{candidate['site_code']}.",
                "candidate_id",
            )
        if origin_code != read["origin_code"]:
            return self._err(
                "origin_code_mismatch",
                f"origin_code {origin_code} does not match the cited travel read's origin "
                f"{read['origin_code']}.",
                "origin_code",
            )
        departure = _hhmm(departure_local)
        start = _hhmm(trailhead_start_local)
        ret = _hhmm(expected_return_local)
        if departure is None:
            return self._err("invalid_departure_local", "departure_local must be an HH:MM local time.", "departure_local")
        if start is None:
            return self._err(
                "invalid_trailhead_start", "trailhead_start_local must be an HH:MM local time.", "trailhead_start_local"
            )
        if ret is None:
            return self._err(
                "invalid_expected_return",
                "expected_return_local must be an HH:MM local time.",
                "expected_return_local",
            )
        win_start = _hhmm(read["departure_window_start_local"])
        win_end = _hhmm(read["departure_window_end_local"])
        if win_start is None or win_end is None or not (win_start <= departure <= win_end):
            return self._err(
                "departure_outside_window",
                f"departure_local {departure_local} is outside the cited departure window "
                f"{read['departure_window_start_local']}-{read['departure_window_end_local']}.",
                "departure_local",
            )
        gate_open = _hhmm(read["gate_open_local"])
        gate_close = _hhmm(read["gate_close_local"])
        if gate_open is None or gate_close is None:
            return self._err("invalid_gate_hours", "The cited read has unusable gate hours.", "candidate_id")
        earliest = departure + read["drive_minutes_low"]
        latest = departure + read["drive_minutes_high"]
        if earliest < gate_open:
            return self._err(
                "arrival_before_gate_open",
                f"Earliest arrival {_fmt_hhmm(earliest)} is before gate open {read['gate_open_local']}; "
                "depart later.",
                "departure_local",
            )
        if latest > start:
            return self._err(
                "arrival_after_trailhead_start",
                f"Latest arrival {_fmt_hhmm(latest)} is after the trailhead start "
                f"{trailhead_start_local}; move the departure earlier.",
                "departure_local",
            )
        on_trail_by = _hhmm(case["on_trail_by_local"])
        return_by = _hhmm(case["return_by_local"])
        if on_trail_by is not None and start > on_trail_by:
            return self._err(
                "trailhead_start_after_limit",
                f"trailhead_start_local {trailhead_start_local} is after the case limit "
                f"{case['on_trail_by_local']}.",
                "trailhead_start_local",
            )
        finish = start + candidate["typical_walking_minutes"]
        if ret < finish:
            return self._err(
                "return_before_walk_finishes",
                f"expected_return_local {expected_return_local} is before the walk finishes at "
                f"{_fmt_hhmm(finish)} ({candidate['typical_walking_minutes']} minutes from the "
                f"trailhead start).",
                "expected_return_local",
            )
        if return_by is not None and ret > return_by:
            return self._err(
                "return_after_limit",
                f"expected_return_local {expected_return_local} is after the case limit "
                f"{case['return_by_local']}.",
                "expected_return_local",
            )
        if ret >= gate_close:
            return self._err(
                "return_after_gate_close",
                f"expected_return_local {expected_return_local} is not before gate close "
                f"{read['gate_close_local']}.",
                "expected_return_local",
            )
        forecast = state["forecast_citations"].get(forecast_version) if _is_str(forecast_version) else None
        if forecast is None or forecast["site_code"] != candidate["site_code"]:
            return self._err(
                "unknown_forecast_version",
                f"Forecast version {forecast_version} is not recorded for site {candidate['site_code']}.",
                "forecast_version",
            )
        if forecast["citation_status"] != "CURRENT":
            return self._err(
                "stale_forecast_version",
                f"Forecast version {forecast_version} is SUPERSEDED; cite the current forecast.",
                "forecast_version",
            )
        if not self._forecast_covers(forecast, case):
            return self._err(
                "forecast_missing_plan_window",
                f"Forecast version {forecast_version} does not cover "
                f"{case['planned_start_local']}-{case['planned_end_local']} on {case['service_date']}.",
                "forecast_version",
            )
        standing = self._current_standing(state, candidate["site_code"])
        if standing is None:
            return self._err(
                "missing_alert_standing",
                f"No CURRENT ParkNotices standing is recorded for {candidate['site_code']}.",
                "candidate_id",
            )
        blocking = self._blocking_for(standing, case["service_date"])
        if blocking is not None:
            return self._err(
                "effective_closure",
                f"ParkNotices standing {standing['standing_reference']} carries a "
                f"{blocking['category']} effective {blocking['effective_from']} to "
                f"{blocking['effective_to']} covering {case['service_date']} for "
                f"{candidate['site_code']}; publish a CANCELLED version instead.",
                "candidate_id",
            )
        version_number = case["current_version_number"] + 1
        while str(version_number) in state["outing_versions"]:
            version_number += 1
        record = {
            "version_number": version_number,
            "case_id": case["case_id"],
            "service_date": case["service_date"],
            "status": "OPEN",
            "publication_reason": publication_reason,
            "supersedes_version_number": prior["version_number"] if prior else None,
            "superseded_by_version_number": None,
            "is_current": True,
            "approved_route": {
                "candidate_id": candidate["candidate_id"],
                "site_code": candidate["site_code"],
                "route_name": candidate["route_name"],
                "route_reference": candidate["route_reference"],
                "route_version_number": candidate["route_version_number"],
                "distance_miles": candidate["distance_miles"],
                "elevation_gain_feet": candidate["elevation_gain_feet"],
                "difficulty_code": candidate["difficulty_code"],
                "typical_walking_minutes": candidate["typical_walking_minutes"],
            },
            "meeting_point": {"name": meeting_point_name, "origin_code": origin_code},
            "timing": {
                "clock_basis": CLOCK_BASIS,
                "departure_local": departure_local,
                "trailhead_start_local": trailhead_start_local,
                "trailhead_finish_local": _fmt_hhmm(finish),
                "expected_return_local": expected_return_local,
                "drive_minutes_low": read["drive_minutes_low"],
                "drive_minutes_high": read["drive_minutes_high"],
                "gate_open_local": read["gate_open_local"],
                "gate_close_local": read["gate_close_local"],
            },
            "citations": {
                "travel_read_reference": read["read_reference"],
                "forecast_version": forecast["forecast_version"],
                "alert_standing_reference": standing["standing_reference"],
            },
            "advisory_notes": self._advisory_notes(standing),
            "cancellation_reason_code": None,
            "published_at": self._now(),
        }
        if prior is not None:
            stored_prior = state["outing_versions"].get(str(prior["version_number"]))
            if stored_prior is not None:
                stored_prior["superseded_by_version_number"] = version_number
                stored_prior["is_current"] = False
        state["outing_versions"][str(version_number)] = record
        state["outing_cases"][case["case_id"]]["case_status"] = "PUBLISHED"
        state["outing_cases"][case["case_id"]]["current_version_number"] = version_number
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The version could not be published: {exc}", "case_id")
        return self.config.outing_versions[str(version_number)].model_dump()

    @tool
    def cancel_outing(
        self,
        case_id: str,
        expected_version_number: int,
        cancellation_reason_code: str,
    ) -> dict:
        """Publish a CANCELLED outing version when no route remains usable.

        The new version carries no approved route, meeting point, timing or citations, so
        the public read shows CANCELLED and no current meeting point. The previous version
        stays readable as superseded. Cancellation is not a substitute for correcting a
        wrong reference, and a cancelled case is re-planned with publication_reason REOPEN.

        Args:
            case_id: Case key from get_desk_reference.
            expected_version_number: the case's current_version_number last read (0 before the
                first publication); a mismatch is a version conflict.
            cancellation_reason_code: TRAIL_CLOSURE, ROAD_CLOSURE, WEATHER_RISK,
                NO_USABLE_ROUTE or OTHER.

        Returns:
            dict: the cancelled version record with version_number, status CANCELLED,
            supersedes_version_number and cancellation_reason_code.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_int(expected_version_number) or expected_version_number < 0:
            return self._err(
                "invalid_expected_version_number",
                "expected_version_number must be an integer of at least 0.",
                "expected_version_number",
            )
        if expected_version_number != case["current_version_number"]:
            return self._err(
                "version_conflict",
                f"expected_version_number {expected_version_number} does not match the case's current "
                f"version {case['current_version_number']}.",
                "expected_version_number",
            )
        if not _is_str(cancellation_reason_code) or cancellation_reason_code not in CANCELLATION_REASON_CODES:
            return self._err(
                "unknown_cancellation_reason",
                "cancellation_reason_code must be TRAIL_CLOSURE, ROAD_CLOSURE, WEATHER_RISK, "
                "NO_USABLE_ROUTE or OTHER.",
                "cancellation_reason_code",
            )
        prior = self._current_version(state, case["case_id"])
        if prior is not None and prior["status"] == "CANCELLED":
            return self._err(
                "already_cancelled",
                f"Version {prior['version_number']} is already CANCELLED; the outing is cancelled.",
                "case_id",
            )
        version_number = case["current_version_number"] + 1
        while str(version_number) in state["outing_versions"]:
            version_number += 1
        record = {
            "version_number": version_number,
            "case_id": case["case_id"],
            "service_date": case["service_date"],
            "status": "CANCELLED",
            "publication_reason": "CANCELLATION",
            "supersedes_version_number": prior["version_number"] if prior else None,
            "superseded_by_version_number": None,
            "is_current": True,
            "approved_route": None,
            "meeting_point": None,
            "timing": None,
            "citations": None,
            "advisory_notes": [],
            "cancellation_reason_code": cancellation_reason_code,
            "published_at": self._now(),
        }
        if prior is not None:
            stored_prior = state["outing_versions"].get(str(prior["version_number"]))
            if stored_prior is not None:
                stored_prior["superseded_by_version_number"] = version_number
                stored_prior["is_current"] = False
        state["outing_versions"][str(version_number)] = record
        state["outing_cases"][case["case_id"]]["case_status"] = "CANCELLED"
        state["outing_cases"][case["case_id"]]["current_version_number"] = version_number
        try:
            self.config = MainModel(**state)
        except Exception as exc:
            return self._err("invalid_state", f"The cancellation could not be published: {exc}", "case_id")
        return self.config.outing_versions[str(version_number)].model_dump()

    @tool
    def read_public_outing(self, case_id: str) -> dict:
        """Read the public-safe projection of the current published outing version.

        Returns has_published_version false with current_version null when the case has
        never published. Otherwise shows the approved route, meeting point, plan times,
        status and advisory notes with no organizer commentary, plus a computed
        plan_validity: CURRENT, BLOCKED_BY_NOTICE when the site's CURRENT ranger standing
        carries a closure covering the service date, STALE_REFERENCE when a citation the
        version rests on was retracted or superseded upstream, or CANCELLED.

        Args:
            case_id: Case key from get_desk_reference.

        Returns:
            dict: case_id, outing_date, has_published_version and current_version (null when
            nothing is published) with version_number, status, approved_route, meeting_point,
            timing, advisory_notes, cancellation_reason_code, published_at and plan_validity.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        version = self._current_version(state, case["case_id"])
        if version is None:
            return {
                "case_id": case["case_id"],
                "outing_date": case["service_date"],
                "has_published_version": False,
                "current_version": None,
            }
        route = version.get("approved_route") or None
        point = version.get("meeting_point") or None
        timing = version.get("timing") or None
        return {
            "case_id": case["case_id"],
            "outing_date": case["service_date"],
            "has_published_version": True,
            "current_version": {
                "version_number": version["version_number"],
                "status": version["status"],
                "approved_route": (
                    None
                    if route is None
                    else {
                        "route_name": route["route_name"],
                        "site_code": route["site_code"],
                        "distance_miles": route["distance_miles"],
                        "elevation_gain_feet": route["elevation_gain_feet"],
                        "difficulty_code": route["difficulty_code"],
                    }
                ),
                "meeting_point": None if point is None else {"name": point["name"]},
                "timing": (
                    None
                    if timing is None
                    else {
                        "departure_local": timing["departure_local"],
                        "trailhead_start_local": timing["trailhead_start_local"],
                        "expected_return_local": timing["expected_return_local"],
                        "clock_basis": timing["clock_basis"],
                    }
                ),
                "advisory_notes": list(version.get("advisory_notes") or []),
                "cancellation_reason_code": version.get("cancellation_reason_code"),
                "published_at": version["published_at"],
                "plan_validity": self._plan_validity(state, case, version),
            },
        }

    @tool
    def list_outing_versions(self, case_id: str) -> dict:
        """List every version the case has published, newest first.

        Superseded and cancelled versions are included, so the organizer and membership
        secretary can see what replaced what.

        Args:
            case_id: Case key from get_desk_reference.

        Returns:
            dict: case_id and versions (newest first) with version_number, status,
            publication_reason, supersedes_version_number, superseded_by_version_number,
            is_current, route_name, site_code, meeting_point_name, departure_local and
            published_at; the list is empty when nothing has been published.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        rows = [
            row
            for row in state["outing_versions"].values()
            if row["case_id"] == case["case_id"]
        ]
        rows.sort(key=lambda r: r["version_number"], reverse=True)
        versions = []
        for row in rows:
            route = row.get("approved_route") or {}
            point = row.get("meeting_point") or {}
            timing = row.get("timing") or {}
            versions.append(
                {
                    "version_number": row["version_number"],
                    "status": row["status"],
                    "publication_reason": row["publication_reason"],
                    "supersedes_version_number": row.get("supersedes_version_number"),
                    "superseded_by_version_number": row.get("superseded_by_version_number"),
                    "is_current": row["is_current"],
                    "route_name": route.get("route_name"),
                    "site_code": route.get("site_code"),
                    "meeting_point_name": point.get("name"),
                    "departure_local": timing.get("departure_local"),
                    "published_at": row["published_at"],
                }
            )
        return {"case_id": case["case_id"], "versions": versions}

    @tool
    def get_outing_version(self, case_id: str, version_number: int) -> dict:
        """Read one published version in full, including a superseded or cancelled one.

        Args:
            case_id: Case key from get_desk_reference.
            version_number: Version number from list_outing_versions.

        Returns:
            dict: the complete immutable version record with status, publication_reason,
            supersession pointers, approved_route, meeting_point, timing (including
            trailhead_finish_local and the cited drive band and gate hours), citations,
            advisory_notes, cancellation_reason_code and published_at.
        """
        state = self.config.model_dump()
        case = self._case(state, case_id)
        if case is None:
            return self._err("unknown_case", "No outing case exists for that case_id.", "case_id")
        if not _is_int(version_number):
            return self._err("invalid_version_number", "version_number must be an integer.", "version_number")
        row = state["outing_versions"].get(str(version_number))
        if row is None or row["case_id"] != case["case_id"]:
            latest = case["current_version_number"]
            return self._err(
                "unknown_version",
                f"Version {version_number} was never published for this case; the latest is {latest}.",
                "version_number",
            )
        return row


def advance(state: dict, new_time: str) -> dict:
    """Advance the runtime clock; no outing record changes with time alone."""
    state = dict(state)
    state["current_time"] = new_time
    return state


DATABASE_SCHEMA = [
    OutingCase,
    CandidateRoute,
    TravelTimeRead,
    ForecastPeriod,
    ForecastCitation,
    ObservedPeriod,
    ObservedHistoryCitation,
    BlockingNotice,
    AdvisoryNotice,
    AlertStanding,
    CandidateAssessment,
    RouteComparison,
    RouteApproval,
    ApprovedRoute,
    MeetingPoint,
    VersionTiming,
    VersionCitations,
    OutingVersion,
    MainModel,
]

TOOL_CLASS = OutingDesk
