"""TamarackMountain — the mountain operations director's snow-safety workspace.

Resort-side member of the TamarackPass ecosystem: imports peer forecast, mission
report, road status and incident wires; owns control missions, terrain/lift state,
road notices and field snow observations; exports those wires to its peers.
"""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # IANA zone named by the shared facts.
    from zoneinfo import ZoneInfo

    _LOCAL_TZ = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover - defensive only
    _LOCAL_TZ = timezone.utc

OPENING_TIME = "2026-01-15T13:00:00+00:00"
AREAS = ("NR-01", "SB-02")
METHODS = ("HELI_BOMB", "HAND_CHARGE")
HAZARDS = ("LOW", "MODERATE", "CONSIDERABLE", "HIGH", "EXTREME")
PROBLEMS = ("WIND_SLAB", "STORM_SLAB", "WET_SLAB", "PERSISTENT_SLAB")
TERRAIN_STATES = ("OPEN", "CLOSED", "ON_HOLD")
TRAVEL_CLOSED = ("CLOSED", "ON_HOLD")


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class AvalancheForecast(BaseModel):
    """One imported BridgerAvalanche forecast revision for zone BR-07."""

    forecast_id: str = Field(description="Forecast business ID, for example FC-2026-0115.")
    forecast_version: int = Field(ge=1, description="Revision number; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior forecast_version, or null for version 1."
    )
    issued_at: str = Field(description="ISO 8601 UTC issue time.")
    valid_from: str = Field(description="ISO 8601 UTC inclusive start of validity.")
    valid_to: str = Field(description="ISO 8601 UTC inclusive end of validity.")
    zone_id: Literal["BR-07"] = Field(description="Tamarack Pass forecast zone BR-07.")
    hazard_rating: Literal["LOW", "MODERATE", "CONSIDERABLE", "HIGH", "EXTREME"] = Field(
        description="North American danger scale rating."
    )
    avalanche_problem: Literal["WIND_SLAB", "STORM_SLAB", "WET_SLAB", "PERSISTENT_SLAB"] = Field(
        description="Dominant avalanche problem."
    )
    confidence: int = Field(ge=1, le=5, description="Forecaster confidence, integer 1 to 5.")
    status: Literal["ISSUED", "CANCELLED"] = Field(description="Forecast status.")


class ControlMission(BaseModel):
    """One exported revision of a resort avalanche-control mission."""

    mission_id: str = Field(description="Business ID CM-YYYY-NNNN shared across versions; a reissue gets a new ID.")
    mission_version: int = Field(ge=1, description="Revision number; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior mission_version, or null for version 1."
    )
    replaces_id: Optional[str] = Field(
        default=None, description="Retired predecessor mission_id for a reissue, or null."
    )
    replaces_version: Optional[int] = Field(
        default=None, description="Retired predecessor mission_version for a reissue, or null."
    )
    forecast_id: str = Field(description="Imported BR-07 forecast cited by the mission; frozen after export.")
    forecast_version: int = Field(ge=1, description="Imported forecast version cited by the mission.")
    target_area_id: Literal["NR-01", "SB-02"] = Field(description="Control area struck by the mission.")
    method: Literal["HELI_BOMB", "HAND_CHARGE"] = Field(description="Control method.")
    planned_start: str = Field(description="ISO 8601 UTC planned control start.")
    charge_count: int = Field(ge=0, description="Integer charge or firing count.")
    status: Literal["REQUESTED", "CANCELLED"] = Field(description="Wire status.")
    record_state: Literal["REQUESTED", "REPORTED", "CANCELLED", "RETIRED", "SUPERSEDED"] = Field(
        default="REQUESTED", description="Local reconciliation state of this revision."
    )
    replaced_by_mission_id: Optional[str] = Field(
        default=None, description="Mission ID that retired this revision, or null."
    )


class SnowObservation(BaseModel):
    """One resort field snow, weather and stability observation revision."""

    observation_id: str = Field(description="Business ID OBS-YYYY-MMDD-NN.")
    observation_version: int = Field(ge=1, description="Revision number; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior observation_version, or null for version 1."
    )
    observed_at: str = Field(description="ISO 8601 UTC observation time.")
    zone_id: Literal["BR-07"] = Field(description="Tamarack Pass forecast zone BR-07.")
    location_id: Literal["NR-01", "SB-02"] = Field(description="Control area used as the observation location.")
    elevation_m: Union[int, float] = Field(description="Elevation in metres; non-negative.")
    new_snow_cm: Union[int, float] = Field(description="New snow depth in centimetres; non-negative.")
    snow_depth_cm: Union[int, float] = Field(description="Total snow depth in centimetres; non-negative.")
    wind_speed_kmh: Union[int, float] = Field(description="Wind speed in kilometres per hour; non-negative.")
    test_result: str = Field(description="Free-text snowpack stability test code, for example ECTP12.")
    observer: str = Field(description="Observer name or team.")
    status: Literal["SUBMITTED", "CANCELLED"] = Field(description="Observation status.")


class TerrainStatus(BaseModel):
    """One revision of the state of a control area, exported to TamarackPatrol."""

    terrain_status_id: str = Field(description="Business ID TS-YYYY-MMDD-NN.")
    terrain_status_version: int = Field(ge=1, description="Revision number; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior terrain_status_version, or null for version 1."
    )
    area_id: Literal["NR-01", "SB-02"] = Field(description="Control area described by this record.")
    terrain_state: Literal["OPEN", "CLOSED", "ON_HOLD"] = Field(description="Terrain state.")
    reason: str = Field(description="Local reason text, for example AVALANCHE_CONTROL.")
    effective_at: str = Field(description="ISO 8601 UTC time the state takes effect.")
    expected_open_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC estimate of reopening, or null for no estimate."
    )
    status: Literal["ACTIVE", "CANCELLED"] = Field(description="ACTIVE, or CANCELLED when withdrawn.")
    stale: bool = Field(
        default=False,
        description="Local safety flag: an OPEN state invalidated by later under-detonation evidence.",
    )


class RoadNotice(BaseModel):
    """One revision of the resort's requested WY-22-PASS closure window."""

    notice_id: str = Field(description="Business ID RN-YYYY-NNNN.")
    notice_version: int = Field(ge=1, description="Revision number; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior notice_version, or null for version 1."
    )
    mission_id: str = Field(description="Existing resort mission_id cited by the notice.")
    mission_version: int = Field(ge=1, description="Existing resort mission_version cited by the notice.")
    road_segment_id: Literal["WY-22-PASS"] = Field(description="Tamarack Pass road segment WY-22-PASS.")
    reason: str = Field(description="Local reason text, for example AVALANCHE_CONTROL.")
    closure_start: str = Field(description="ISO 8601 UTC requested closure start.")
    closure_end: str = Field(description="ISO 8601 UTC requested closure end.")
    status: Literal["REQUESTED", "CANCELLED"] = Field(description="Notice status.")


class LiftState(BaseModel):
    """Local operating state of one resort lift; no wire is exported for lifts."""

    lift_id: str = Field(description="Local lift ID, for example LIFT-NR-01.")
    lift_name: str = Field(description="Display name, for example North Ridge Chair.")
    serves_area_id: Literal["NR-01", "SB-02"] = Field(description="Control area served by the lift.")
    state: Literal["OPEN", "CLOSED", "ON_HOLD"] = Field(description="Lift operating state.")
    effective_at: str = Field(description="ISO 8601 UTC time the lift state takes effect.")
    updated_at: str = Field(description="ISO 8601 UTC time of the last set_lift_state call.")


class MissionReport(BaseModel):
    """One imported TetonHeli mission report revision."""

    mission_id: str = Field(description="Mission business ID cited by the report.")
    mission_version: int = Field(ge=1, description="Authorizing mission_version cited by the report.")
    report_version: int = Field(ge=1, description="TetonHeli report counter; the highest is current.")
    supersedes_report_version: Optional[int] = Field(
        default=None, description="Immediately prior report_version, or null for version 1."
    )
    completed_at: str = Field(description="ISO 8601 UTC completion time.")
    target_area_id: Literal["NR-01", "SB-02"] = Field(description="Control area reported as flown.")
    helicopter_id: str = Field(description="TetonHeli helicopter ID, for example TH-02.")
    pilot_id: str = Field(description="TetonHeli pilot ID, for example P-114.")
    charge_count: int = Field(ge=0, description="Integer charges stated by the pilot.")
    detonations: int = Field(ge=0, description="Integer detonations stated by the pilot.")
    result: str = Field(description="Free-text pilot result.")
    status: Literal["COMPLETED", "CANCELLED"] = Field(description="Report status.")
    reconciliation_status: Literal["CURRENT_MISSION_VERSION", "SUPERSEDED_MISSION_VERSION"] = Field(
        description="Local comparison of the cited mission_version with the current mission_version."
    )
    charge_count_matches_mission: bool = Field(
        description="Local comparison of the report charge_count with the cited mission charge_count."
    )
    detonations_match_report_charge_count: bool = Field(
        description="Local comparison of detonations with the report's own charge_count."
    )


class RoadStatus(BaseModel):
    """One imported peer-owned WY-22-PASS road status revision."""

    road_status_id: str = Field(description="Peer road-status business ID, for example RS-2026-0115-02.")
    road_status_version: int = Field(ge=1, description="Revision number; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior road_status_version, or null for version 1."
    )
    road_segment_id: Literal["WY-22-PASS"] = Field(description="Tamarack Pass road segment WY-22-PASS.")
    notice_id: str = Field(description="Resort road notice ID cited by the peer status.")
    notice_version: int = Field(ge=1, description="Resort road notice version cited by the peer status.")
    road_state: Literal["OPEN", "CLOSED", "RESTRICTED"] = Field(description="Peer road state.")
    effective_at: str = Field(description="ISO 8601 UTC time the road state took effect.")
    reopened_at: Optional[str] = Field(default=None, description="ISO 8601 UTC reopening time, or null.")
    status: Literal["ACTIVE", "CANCELLED"] = Field(description="Peer status of the record.")


class IncidentReport(BaseModel):
    """One imported TamarackPatrol incident report revision."""

    incident_id: str = Field(description="Patrol incident business ID, for example INC-2026-0007.")
    incident_version: int = Field(ge=1, description="Revision number; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately prior incident_version, or null for version 1."
    )
    occurred_at: str = Field(description="ISO 8601 UTC incident time.")
    area_id: Literal["NR-01", "SB-02"] = Field(description="Control area of the incident.")
    incident_type: Literal["AVALANCHE_INVOLVEMENT", "INJURY", "EQUIPMENT", "OTHER"] = Field(
        description="Incident type."
    )
    patient_count: int = Field(ge=0, description="Integer patient count.")
    severity: Literal["MINOR", "MODERATE", "SERIOUS"] = Field(description="Incident severity.")
    transport: Literal["SKI_PATROL_SLED", "AMBULANCE", "HELICOPTER", "NONE"] = Field(
        description="Patient transport mode."
    )
    status: Literal["FINAL", "CANCELLED"] = Field(description="Patrol record status.")


class MisfireSearch(BaseModel):
    """Local evidence that a mission area was searched after an under-detonation report."""

    search_id: str = Field(description="Generated local ID MS-YYYY-NNNN.")
    mission_id: str = Field(description="Mission business ID searched.")
    mission_version: int = Field(ge=1, description="Mission version whose report showed the under-detonation.")
    area_id: Literal["NR-01", "SB-02"] = Field(description="Control area searched.")
    searched_at: str = Field(description="ISO 8601 UTC search or disposal time.")
    result: Literal["NO_CHARGE_FOUND", "CHARGE_RECOVERED", "CHARGE_DISPOSED"] = Field(
        description="Outcome of the search."
    )
    recorded_at: str = Field(description="ISO 8601 UTC local record time, taken from current_time.")


# ---------------------------------------------------------------------------
# Opening fixtures
# ---------------------------------------------------------------------------


def _opening_forecasts() -> Dict[str, AvalancheForecast]:
    record = AvalancheForecast(
        forecast_id="FC-2026-0115",
        forecast_version=1,
        supersedes_version=None,
        issued_at="2026-01-15T12:30:00Z",
        valid_from="2026-01-15T13:00:00Z",
        valid_to="2026-01-16T13:00:00Z",
        zone_id="BR-07",
        hazard_rating="HIGH",
        avalanche_problem="WIND_SLAB",
        confidence=4,
        status="ISSUED",
    )
    return {"FC-2026-0115:v1": record}


def _opening_missions() -> Dict[str, ControlMission]:
    record = ControlMission(
        mission_id="CM-2026-0042",
        mission_version=1,
        supersedes_version=None,
        replaces_id=None,
        replaces_version=None,
        forecast_id="FC-2026-0115",
        forecast_version=1,
        target_area_id="NR-01",
        method="HELI_BOMB",
        planned_start="2026-01-15T14:00:00Z",
        charge_count=6,
        status="REQUESTED",
        record_state="REQUESTED",
        replaced_by_mission_id=None,
    )
    return {"CM-2026-0042:v1": record}


def _opening_observations() -> Dict[str, SnowObservation]:
    record = SnowObservation(
        observation_id="OBS-2026-0115-03",
        observation_version=1,
        supersedes_version=None,
        observed_at="2026-01-15T11:45:00Z",
        zone_id="BR-07",
        location_id="NR-01",
        elevation_m=2740,
        new_snow_cm=28,
        snow_depth_cm=165,
        wind_speed_kmh=42,
        test_result="ECTP12",
        observer="Tamarack Snow Safety",
        status="SUBMITTED",
    )
    return {"OBS-2026-0115-03:v1": record}


def _opening_terrain() -> Dict[str, TerrainStatus]:
    record = TerrainStatus(
        terrain_status_id="TS-2026-0115-01",
        terrain_status_version=1,
        supersedes_version=None,
        area_id="NR-01",
        terrain_state="CLOSED",
        reason="AVALANCHE_CONTROL",
        effective_at="2026-01-15T13:45:00Z",
        expected_open_at="2026-01-15T15:00:00Z",
        status="ACTIVE",
        stale=False,
    )
    return {"TS-2026-0115-01:v1": record}


def _opening_notices() -> Dict[str, RoadNotice]:
    record = RoadNotice(
        notice_id="RN-2026-0018",
        notice_version=1,
        supersedes_version=None,
        mission_id="CM-2026-0042",
        mission_version=1,
        road_segment_id="WY-22-PASS",
        reason="AVALANCHE_CONTROL",
        closure_start="2026-01-15T13:45:00Z",
        closure_end="2026-01-15T14:30:00Z",
        status="REQUESTED",
    )
    return {"RN-2026-0018:v1": record}


def _opening_lifts() -> Dict[str, LiftState]:
    north = LiftState(
        lift_id="LIFT-NR-01",
        lift_name="North Ridge Chair",
        serves_area_id="NR-01",
        state="CLOSED",
        effective_at="2026-01-15T13:00:00Z",
        updated_at=OPENING_TIME,
    )
    south = LiftState(
        lift_id="LIFT-SB-02",
        lift_name="South Bowl Chair",
        serves_area_id="SB-02",
        state="OPEN",
        effective_at="2026-01-15T13:00:00Z",
        updated_at=OPENING_TIME,
    )
    return {"LIFT-NR-01": north, "LIFT-SB-02": south}


class MainModel(BaseModel):
    """Complete TamarackMountain state."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="ISO 8601 UTC instant the workspace considers 'now'; runtime-owned.",
    )
    mission_seq: int = Field(default=42, ge=0, description="Last issued CM-YYYY-NNNN sequence number.")
    notice_seq: int = Field(default=18, ge=0, description="Last issued RN-YYYY-NNNN sequence number.")
    search_seq: int = Field(default=0, ge=0, description="Last issued MS-YYYY-NNNN sequence number.")
    observation_seq: Dict[str, int] = Field(
        default_factory=lambda: {"2026-0115": 3},
        description="Last issued OBS daily suffix, keyed by local YYYY-MMDD.",
    )
    terrain_seq: Dict[str, int] = Field(
        default_factory=lambda: {"2026-0115": 1},
        description="Last issued TS daily suffix, keyed by local YYYY-MMDD.",
    )
    avalanche_forecasts: Dict[str, AvalancheForecast] = Field(
        default_factory=_opening_forecasts, description="Imported BridgerAvalanche forecast versions."
    )
    control_missions: Dict[str, ControlMission] = Field(
        default_factory=_opening_missions, description="Resort control-mission versions."
    )
    snow_observations: Dict[str, SnowObservation] = Field(
        default_factory=_opening_observations, description="Resort field snow observation versions."
    )
    terrain_statuses: Dict[str, TerrainStatus] = Field(
        default_factory=_opening_terrain, description="Resort terrain status versions."
    )
    road_notices: Dict[str, RoadNotice] = Field(
        default_factory=_opening_notices, description="Resort road notice versions."
    )
    lifts: Dict[str, LiftState] = Field(default_factory=_opening_lifts, description="Local lift operating states.")
    mission_reports: Dict[str, MissionReport] = Field(
        default_factory=dict, description="Imported TetonHeli mission report versions."
    )
    road_statuses: Dict[str, RoadStatus] = Field(
        default_factory=dict, description="Imported TamarackPassRoads road status versions."
    )
    incident_reports: Dict[str, IncidentReport] = Field(
        default_factory=dict, description="Imported TamarackPatrol incident report versions."
    )
    misfire_searches: Dict[str, MisfireSearch] = Field(
        default_factory=dict, description="Local misfire search records."
    )


# ---------------------------------------------------------------------------
# Public wire field order
# ---------------------------------------------------------------------------

FORECAST_WIRE = (
    "forecast_id",
    "forecast_version",
    "supersedes_version",
    "issued_at",
    "valid_from",
    "valid_to",
    "zone_id",
    "hazard_rating",
    "avalanche_problem",
    "confidence",
    "status",
)
MISSION_WIRE = (
    "mission_id",
    "mission_version",
    "supersedes_version",
    "replaces_id",
    "replaces_version",
    "forecast_id",
    "forecast_version",
    "target_area_id",
    "method",
    "planned_start",
    "charge_count",
    "status",
)
OBSERVATION_WIRE = (
    "observation_id",
    "observation_version",
    "supersedes_version",
    "observed_at",
    "zone_id",
    "location_id",
    "elevation_m",
    "new_snow_cm",
    "snow_depth_cm",
    "wind_speed_kmh",
    "test_result",
    "observer",
    "status",
)
TERRAIN_WIRE = (
    "terrain_status_id",
    "terrain_status_version",
    "supersedes_version",
    "area_id",
    "terrain_state",
    "reason",
    "effective_at",
    "expected_open_at",
    "status",
)
NOTICE_WIRE = (
    "notice_id",
    "notice_version",
    "supersedes_version",
    "mission_id",
    "mission_version",
    "road_segment_id",
    "reason",
    "closure_start",
    "closure_end",
    "status",
)
REPORT_WIRE = (
    "mission_id",
    "mission_version",
    "report_version",
    "supersedes_report_version",
    "completed_at",
    "target_area_id",
    "helicopter_id",
    "pilot_id",
    "charge_count",
    "detonations",
    "result",
    "status",
)
ROAD_STATUS_WIRE = (
    "road_status_id",
    "road_status_version",
    "supersedes_version",
    "road_segment_id",
    "notice_id",
    "notice_version",
    "road_state",
    "effective_at",
    "reopened_at",
    "status",
)
INCIDENT_WIRE = (
    "incident_id",
    "incident_version",
    "supersedes_version",
    "occurred_at",
    "area_id",
    "incident_type",
    "patient_count",
    "severity",
    "transport",
    "status",
)
LIFT_WIRE = ("lift_id", "lift_name", "serves_area_id", "state", "effective_at", "updated_at")
SEARCH_WIRE = ("search_id", "mission_id", "mission_version", "area_id", "searched_at", "result", "recorded_at")


def _wire(row: BaseModel, fields: Tuple[str, ...]) -> dict:
    return {name: getattr(row, name) for name in fields}


def _forecast_view(row: AvalancheForecast) -> dict:
    return _wire(row, FORECAST_WIRE)


def _mission_wire(row: ControlMission) -> dict:
    return _wire(row, MISSION_WIRE)


def _mission_view(row: ControlMission) -> dict:
    body = _wire(row, MISSION_WIRE)
    body["record_state"] = row.record_state
    body["replaced_by_mission_id"] = row.replaced_by_mission_id
    return body


def _observation_view(row: SnowObservation) -> dict:
    return _wire(row, OBSERVATION_WIRE)


def _terrain_view(row: TerrainStatus) -> dict:
    body = _wire(row, TERRAIN_WIRE)
    body["stale"] = row.stale
    return body


def _notice_view(row: RoadNotice) -> dict:
    return _wire(row, NOTICE_WIRE)


def _report_view(row: MissionReport) -> dict:
    body = _wire(row, REPORT_WIRE)
    body["reconciliation_status"] = row.reconciliation_status
    body["charge_count_matches_mission"] = row.charge_count_matches_mission
    body["detonations_match_report_charge_count"] = row.detonations_match_report_charge_count
    return body


def _road_status_view(row: RoadStatus) -> dict:
    return _wire(row, ROAD_STATUS_WIRE)


def _incident_view(row: IncidentReport) -> dict:
    return _wire(row, INCIDENT_WIRE)


def _lift_view(row: LiftState) -> dict:
    return _wire(row, LIFT_WIRE)


def _search_view(row: MisfireSearch) -> dict:
    return _wire(row, SEARCH_WIRE)


def _to_utc(value: str, field: str = "timestamp") -> datetime:
    """Parse an ISO 8601 instant with an explicit offset into UTC."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO 8601 UTC string")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"{field} is not a valid ISO 8601 timestamp: {value!r}") from exc
    if moment.tzinfo is None:
        raise ValueError(f"{field} must include a UTC offset, for example 2026-01-15T14:00:00Z")
    return moment.astimezone(timezone.utc)


_TIMESTAMP_FIELDS = (
    "issued_at",
    "valid_from",
    "valid_to",
    "completed_at",
    "effective_at",
    "reopened_at",
    "occurred_at",
    "planned_start",
    "closure_start",
    "closure_end",
    "expected_open_at",
    "searched_at",
    "observed_at",
    "recorded_at",
    "updated_at",
)


def _canonical_wire(body: dict) -> dict:
    """Reduce ISO 8601 instant values to one canonical UTC text form for equality checks."""
    canonical: Dict[str, Optional[Union[str, int, float, bool]]] = {}
    for key, value in body.items():
        if key in _TIMESTAMP_FIELDS and isinstance(value, str):
            try:
                canonical[key] = _to_utc(value, key).isoformat()
                continue
            except ValueError:
                canonical[key] = value
                continue
        canonical[key] = value
    return canonical


def _same_wire(left: dict, right: dict) -> bool:
    """True when two stored wire bodies carry the same values, ignoring instant formatting only."""
    return _canonical_wire(left) == _canonical_wire(right)


class _Refusal(Exception):
    """Raised inside a tool body to return the native error envelope without writing."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/avalanche_forecasts",
        "/control_missions",
        "/snow_observations",
        "/terrain_statuses",
        "/road_notices",
        "/lifts",
        "/misfire_searches",
        "/mission_reports",
        "/road_statuses",
        "/incident_reports",
        "/mission_seq",
        "/notice_seq",
        "/search_seq",
        "/observation_seq",
        "/terrain_seq",
    ],
    "advance": [
        "/current_time",
        "/mission_reports",
        "/road_statuses",
        "/incident_reports",
    ],
    "protected": [
        "/avalanche_forecasts/*/forecast_id",
        "/control_missions/*/mission_id",
        "/snow_observations/*/observation_id",
        "/terrain_statuses/*/terrain_status_id",
        "/road_notices/*/notice_id",
        "/mission_reports/*/mission_id",
        "/road_statuses/*/road_status_id",
        "/incident_reports/*/incident_id",
        "/misfire_searches/*/search_id",
        "/lifts/*/lift_id",
        "/lifts/*/serves_area_id",
    ],
    "collections": {
        "/lifts": {"key": "lift_id"},
        "/misfire_searches": {"key": "search_id", "counter": "/search_seq", "counter_prefix": "MS-"},
    },
}


def _check_version_chain(label: str, version, supersedes) -> None:
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError(f"{label} has an invalid version {version!r}; versions are integers >= 1")
    if version == 1:
        if supersedes is not None:
            raise ValueError(f"{label} v1 must have supersedes_version null, not {supersedes!r}")
        return
    if supersedes != version - 1:
        raise ValueError(
            f"{label} v{version} must name its immediately prior version {version - 1} in "
            f"supersedes_version, not {supersedes!r}"
        )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check cross-record links and version chains of an authored state without mutating it."""
    if not isinstance(after, dict):
        raise ValueError("authored state must be a JSON object")

    def rows(name: str) -> Dict[str, dict]:
        value = after.get(name) or {}
        if not isinstance(value, dict):
            raise ValueError(f"{name} must be a JSON object keyed by row id")
        return value

    forecasts = {
        (row.get("forecast_id"), row.get("forecast_version")) for row in rows("avalanche_forecasts").values()
    }
    missions = {(row.get("mission_id"), row.get("mission_version")) for row in rows("control_missions").values()}
    notices = {(row.get("notice_id"), row.get("notice_version")) for row in rows("road_notices").values()}

    for row in rows("control_missions").values():
        mid, version = row.get("mission_id"), row.get("mission_version")
        label = f"control mission {mid}"
        _check_version_chain(label, version, row.get("supersedes_version"))
        if (row.get("forecast_id"), row.get("forecast_version")) not in forecasts:
            raise ValueError(
                f"{label} v{version} cites forecast {row.get('forecast_id')} v{row.get('forecast_version')} "
                f"which is not in avalanche_forecasts; import that forecast version first"
            )
        if row.get("replaces_id") is not None or row.get("replaces_version") is not None:
            if (row.get("replaces_id"), row.get("replaces_version")) not in missions:
                raise ValueError(
                    f"{label} v{version} replaces {row.get('replaces_id')} v{row.get('replaces_version')} "
                    f"which is not a stored mission version; keep the retired version and name it"
                )

    for row in rows("snow_observations").values():
        label = f"snow observation {row.get('observation_id')}"
        _check_version_chain(label, row.get("observation_version"), row.get("supersedes_version"))

    for row in rows("terrain_statuses").values():
        label = f"terrain status {row.get('terrain_status_id')}"
        _check_version_chain(label, row.get("terrain_status_version"), row.get("supersedes_version"))

    for row in rows("road_notices").values():
        label = f"road notice {row.get('notice_id')}"
        _check_version_chain(label, row.get("notice_version"), row.get("supersedes_version"))
        if (row.get("mission_id"), row.get("mission_version")) not in missions:
            raise ValueError(
                f"{label} v{row.get('notice_version')} cites mission {row.get('mission_id')} "
                f"v{row.get('mission_version')} which is not a stored mission version"
            )

    for row in rows("mission_reports").values():
        label = f"mission report {row.get('mission_id')} report {row.get('report_version')}"
        _check_version_chain(label, row.get("report_version"), row.get("supersedes_report_version"))
        if (row.get("mission_id"), row.get("mission_version")) not in missions:
            raise ValueError(
                f"{label} cites mission {row.get('mission_id')} v{row.get('mission_version')} "
                f"which is not a stored mission version"
            )

    for row in rows("road_statuses").values():
        label = f"road status {row.get('road_status_id')}"
        _check_version_chain(label, row.get("road_status_version"), row.get("supersedes_version"))
        if (row.get("notice_id"), row.get("notice_version")) not in notices:
            raise ValueError(
                f"{label} v{row.get('road_status_version')} cites road notice {row.get('notice_id')} "
                f"v{row.get('notice_version')} which is not a stored notice version"
            )

    for row in rows("incident_reports").values():
        label = f"incident report {row.get('incident_id')}"
        _check_version_chain(label, row.get("incident_version"), row.get("supersedes_version"))

    for row in rows("misfire_searches").values():
        if (row.get("mission_id"), row.get("mission_version")) not in missions:
            raise ValueError(
                f"misfire search {row.get('search_id')} cites mission {row.get('mission_id')} "
                f"v{row.get('mission_version')} which is not a stored mission version"
            )


def _versioned_sort(id_field: str, version_field: str):
    def key(row: BaseModel):
        return (getattr(row, id_field), getattr(row, version_field))

    return key


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class TamarackMountain:
    """The mountain operations director's workspace at Tamarack Mountain Resort."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- primitives ---------------------------------------------------------

    def _ts(self, value, field: str) -> datetime:
        try:
            return _to_utc(value, field)
        except ValueError as exc:
            raise _Refusal("INVALID_TIMESTAMP", str(exc), field) from exc

    def _now(self, cfg: MainModel) -> datetime:
        return self._ts(cfg.current_time, "current_time")

    def _text(self, value, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
        return value

    def _require(self, value, field: str):
        if value is None:
            raise _Refusal("MISSING_ARGUMENT", f"{field} is required for this operation.", field)
        return value

    def _int(self, value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
        if minimum is not None and value < minimum:
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be >= {minimum}.", field)
        if maximum is not None and value > maximum:
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be <= {maximum}.", field)
        return value

    def _opt_int(self, value, field: str, minimum: Optional[int] = None) -> Optional[int]:
        if value is None:
            return None
        return self._int(value, field, minimum)

    def _num(self, value, field: str, minimum: Optional[float] = None):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number.", field)
        if isinstance(value, float) and not math.isfinite(value):
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be finite.", field)
        if minimum is not None and value < minimum:
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be >= {minimum}.", field)
        return value

    def _enum(self, value, allowed: Tuple[str, ...], field: str) -> str:
        if value not in allowed:
            raise _Refusal("INVALID_ARGUMENT", f"{field} must be one of: {', '.join(allowed)}.", field)
        return value

    def _commit(self, candidate: MainModel) -> MainModel:
        checked = MainModel.model_validate(candidate.model_dump())
        self.config = checked
        return checked

    # -- currentness helpers ------------------------------------------------

    def _current_forecast(self, cfg: MainModel, forecast_id: str) -> Optional[AvalancheForecast]:
        rows = [r for r in cfg.avalanche_forecasts.values() if r.forecast_id == forecast_id]
        return max(rows, key=lambda r: r.forecast_version) if rows else None

    def _current_mission(self, cfg: MainModel, mission_id: str) -> Optional[ControlMission]:
        rows = [r for r in cfg.control_missions.values() if r.mission_id == mission_id]
        return max(rows, key=lambda r: r.mission_version) if rows else None

    def _current_observation(self, cfg: MainModel, observation_id: str) -> Optional[SnowObservation]:
        rows = [r for r in cfg.snow_observations.values() if r.observation_id == observation_id]
        return max(rows, key=lambda r: r.observation_version) if rows else None

    def _current_notice(self, cfg: MainModel, notice_id: str) -> Optional[RoadNotice]:
        rows = [r for r in cfg.road_notices.values() if r.notice_id == notice_id]
        return max(rows, key=lambda r: r.notice_version) if rows else None

    def _current_terrain(self, cfg: MainModel, area_id: str) -> Optional[TerrainStatus]:
        rows = [r for r in cfg.terrain_statuses.values() if r.area_id == area_id]
        if not rows:
            return None
        return max(rows, key=lambda r: (r.terrain_status_version, r.terrain_status_id))

    def _current_terrain_by_id(self, cfg: MainModel, terrain_status_id: str) -> Optional[TerrainStatus]:
        rows = [r for r in cfg.terrain_statuses.values() if r.terrain_status_id == terrain_status_id]
        return max(rows, key=lambda r: r.terrain_status_version) if rows else None

    def _current_report(self, cfg: MainModel, mission_id: str) -> Optional[MissionReport]:
        rows = [r for r in cfg.mission_reports.values() if r.mission_id == mission_id]
        return max(rows, key=lambda r: r.report_version) if rows else None

    def _effective_terrain_state(self, cfg: MainModel, area_id: str) -> str:
        current = self._current_terrain(cfg, area_id)
        if current is None or current.status == "CANCELLED":
            return "OPEN"
        return current.terrain_state

    def _current_missions_for_area(self, cfg: MainModel, area_id: str) -> List[ControlMission]:
        out: List[ControlMission] = []
        for mission_id in sorted({r.mission_id for r in cfg.control_missions.values()}):
            current = self._current_mission(cfg, mission_id)
            if current is not None and current.target_area_id == area_id:
                out.append(current)
        return out

    def _controlling_reports(self, cfg: MainModel, area_id: str) -> List[MissionReport]:
        """Authorising evidence for an area: per mission, the highest report citing the current mission version.

        A report flagged SUPERSEDED_MISSION_VERSION stays readable but is never contributing or
        clearing evidence, so it can neither create nor lift a reopening blocker; only a report on the
        current mission version or a MisfireSearch can clear one.
        """
        out: List[MissionReport] = []
        for mission_id in sorted({r.mission_id for r in cfg.control_missions.values()}):
            current_mission = self._current_mission(cfg, mission_id)
            if current_mission is None or current_mission.target_area_id != area_id:
                continue
            rows = [
                row
                for row in cfg.mission_reports.values()
                if row.mission_id == mission_id and row.mission_version == current_mission.mission_version
            ]
            if rows:
                out.append(max(rows, key=lambda row: row.report_version))
        return out

    def _clearing_search(self, cfg: MainModel, report: MissionReport) -> Optional[MisfireSearch]:
        completed = self._ts(report.completed_at, "completed_at")
        for search in sorted(cfg.misfire_searches.values(), key=lambda s: s.search_id):
            if search.mission_id != report.mission_id:
                continue
            if search.mission_version != report.mission_version:
                continue
            if search.area_id != report.target_area_id:
                continue
            if self._ts(search.searched_at, "searched_at") >= completed:
                return search
        return None

    def _uncleared_reports(self, cfg: MainModel, area_id: str) -> List[MissionReport]:
        """COMPLETED current-mission-version reports whose under-detonation has no clearing search."""
        out: List[MissionReport] = []
        for report in self._controlling_reports(cfg, area_id):
            if report.status != "COMPLETED":
                continue
            if report.detonations >= report.charge_count:
                continue
            if self._clearing_search(cfg, report) is None:
                out.append(report)
        return out

    def _recompute_safety(self, cfg: MainModel) -> None:
        """Recompute the derived stale flags and forced lift holds from imported evidence."""
        for area_id in AREAS:
            blocked = bool(self._uncleared_reports(cfg, area_id))
            current = self._current_terrain(cfg, area_id)
            for row in cfg.terrain_statuses.values():
                if row.area_id != area_id:
                    continue
                is_current = (
                    current is not None
                    and row.terrain_status_id == current.terrain_status_id
                    and row.terrain_status_version == current.terrain_status_version
                )
                if not is_current:
                    row.stale = False
                    continue
                effective = "OPEN" if row.status == "CANCELLED" else row.terrain_state
                row.stale = blocked and effective == "OPEN"
        for lift in cfg.lifts.values():
            if lift.state == "OPEN" and self._uncleared_reports(cfg, lift.serves_area_id):
                lift.state = "ON_HOLD"
                lift.effective_at = cfg.current_time
                lift.updated_at = cfg.current_time

    # -- identifiers --------------------------------------------------------

    def _local_date_parts(self, value: str) -> Tuple[int, str]:
        moment = self._ts(value, "timestamp").astimezone(_LOCAL_TZ)
        return moment.year, f"{moment.month:02d}{moment.day:02d}"

    def _next_mission_id(self, cfg: MainModel) -> str:
        year = self._local_date_parts(cfg.current_time)[0]
        taken = {r.mission_id for r in cfg.control_missions.values()}
        seq = cfg.mission_seq
        while True:
            seq += 1
            candidate = f"CM-{year:04d}-{seq:04d}"
            if candidate not in taken:
                cfg.mission_seq = seq
                return candidate

    def _next_notice_id(self, cfg: MainModel) -> str:
        year = self._local_date_parts(cfg.current_time)[0]
        taken = {r.notice_id for r in cfg.road_notices.values()}
        seq = cfg.notice_seq
        while True:
            seq += 1
            candidate = f"RN-{year:04d}-{seq:04d}"
            if candidate not in taken:
                cfg.notice_seq = seq
                return candidate

    def _next_search_id(self, cfg: MainModel) -> str:
        year = self._local_date_parts(cfg.current_time)[0]
        taken = {r.search_id for r in cfg.misfire_searches.values()}
        seq = cfg.search_seq
        while True:
            seq += 1
            candidate = f"MS-{year:04d}-{seq:04d}"
            if candidate not in taken:
                cfg.search_seq = seq
                return candidate

    def _next_observation_id(self, cfg: MainModel, observed_at: str) -> str:
        year, mmdd = self._local_date_parts(observed_at)
        key = f"{year:04d}-{mmdd}"
        taken = {r.observation_id for r in cfg.snow_observations.values()}
        seq = cfg.observation_seq.get(key, 0)
        while True:
            seq += 1
            candidate = f"OBS-{year:04d}-{mmdd}-{seq:02d}"
            if candidate not in taken:
                cfg.observation_seq[key] = seq
                return candidate

    def _next_terrain_id(self, cfg: MainModel, effective_at: str) -> str:
        year, mmdd = self._local_date_parts(effective_at)
        key = f"{year:04d}-{mmdd}"
        taken = {r.terrain_status_id for r in cfg.terrain_statuses.values()}
        seq = cfg.terrain_seq.get(key, 0)
        while True:
            seq += 1
            candidate = f"TS-{year:04d}-{mmdd}-{seq:02d}"
            if candidate not in taken:
                cfg.terrain_seq[key] = seq
                return candidate

    @staticmethod
    def _mission_key(mission_id: str, version: int) -> str:
        return f"{mission_id}:v{version}"

    # -- plan and safety checks --------------------------------------------

    def _check_plan(
        self,
        cfg: MainModel,
        forecast_id: str,
        forecast_version: int,
        area_id: str,
        start: datetime,
    ) -> None:
        forecast = cfg.avalanche_forecasts.get(f"{forecast_id}:v{forecast_version}")
        if forecast is None:
            raise _Refusal(
                "UNKNOWN_FORECAST",
                f"No imported forecast {forecast_id} v{forecast_version}; import the BridgerAvalanche forecast first.",
                "forecast_id",
            )
        current = self._current_forecast(cfg, forecast_id)
        if current is None or current.forecast_version != forecast_version:
            highest = current.forecast_version if current is not None else 0
            raise _Refusal(
                "FORECAST_NOT_CURRENT",
                f"Forecast {forecast_id} v{forecast_version} is not the current version of that forecast "
                f"(current is v{highest}); cite the current version.",
                "forecast_version",
            )
        if forecast.status != "ISSUED":
            raise _Refusal(
                "FORECAST_NOT_ISSUED",
                f"Forecast {forecast_id} v{forecast_version} is {forecast.status}; only an ISSUED forecast "
                f"can authorise a mission.",
                "forecast_version",
            )
        issued = self._ts(forecast.issued_at, "issued_at")
        for other in cfg.avalanche_forecasts.values():
            if other.forecast_id == forecast.forecast_id:
                continue
            newer = self._current_forecast(cfg, other.forecast_id)
            if newer is None or newer.forecast_version != other.forecast_version:
                continue
            if newer.status != "ISSUED":
                continue
            if self._ts(newer.issued_at, "issued_at") <= issued:
                continue
            if self._ts(newer.valid_from, "valid_from") <= start <= self._ts(newer.valid_to, "valid_to"):
                raise _Refusal(
                    "FORECAST_SUPERSEDED",
                    f"Forecast {newer.forecast_id} v{newer.forecast_version} was issued later and covers the "
                    f"planned start; cite it instead of {forecast.forecast_id} v{forecast.forecast_version}.",
                    "forecast_id",
                )
        if issued > start:
            raise _Refusal(
                "FORECAST_NOT_YET_ISSUED",
                f"Forecast {forecast_id} v{forecast_version} was issued at {forecast.issued_at}, after the "
                f"planned start {start.isoformat()}.",
                "planned_start",
            )
        if not (self._ts(forecast.valid_from, "valid_from") <= start <= self._ts(forecast.valid_to, "valid_to")):
            raise _Refusal(
                "FORECAST_WINDOW",
                f"planned_start must fall inside the forecast validity window {forecast.valid_from} .. "
                f"{forecast.valid_to}.",
                "planned_start",
            )
        if start < self._now(cfg):
            raise _Refusal(
                "PLANNED_START_IN_PAST",
                f"planned_start must be at or after current_time {cfg.current_time}.",
                "planned_start",
            )
        terrain = self._current_terrain(cfg, area_id)
        if terrain is None or terrain.status != "ACTIVE" or terrain.terrain_state not in TRAVEL_CLOSED:
            raise _Refusal(
                "TERRAIN_NOT_CLOSED",
                f"Area {area_id} must be CLOSED or ON_HOLD before a control mission is exported; issue a "
                f"terrain status for it first.",
                "target_area_id",
            )
        if self._ts(terrain.effective_at, "effective_at") > start:
            raise _Refusal(
                "TERRAIN_NOT_EFFECTIVE",
                f"Area {area_id} takes effect at {terrain.effective_at}, after planned_start; close it earlier.",
                "target_area_id",
            )
        for lift in sorted(cfg.lifts.values(), key=lambda row: row.lift_id):
            if lift.serves_area_id != area_id:
                continue
            if lift.state not in TRAVEL_CLOSED:
                raise _Refusal(
                    "LIFT_NOT_CLOSED",
                    f"Lift {lift.lift_id} serving {area_id} is {lift.state}; close or hold it before the mission.",
                    "target_area_id",
                )
            if self._ts(lift.effective_at, "effective_at") > start:
                raise _Refusal(
                    "LIFT_NOT_EFFECTIVE",
                    f"Lift {lift.lift_id} closure takes effect at {lift.effective_at}, after planned_start.",
                    "target_area_id",
                )

    def _check_open_allowed(self, cfg: MainModel, area_id: str, effective_at: datetime) -> None:
        for mission in self._current_missions_for_area(cfg, area_id):
            if mission.record_state == "REQUESTED":
                raise _Refusal(
                    "TERRAIN_BLOCKED_BY_MISSION",
                    f"Mission {mission.mission_id} v{mission.mission_version} for {area_id} is still REQUESTED; "
                    f"reopen only after execution is reconciled, or cancel that mission first.",
                    "area_id",
                )
        for report in self._uncleared_reports(cfg, area_id):
            raise _Refusal(
                "TERRAIN_BLOCKED_BY_MISFIRE",
                f"Report {report.mission_id} v{report.mission_version} for {area_id} detonated "
                f"{report.detonations} of {report.charge_count} charges at {report.completed_at} with no "
                f"search recorded; record_misfire_search before reopening.",
                "area_id",
            )
        for report in self._controlling_reports(cfg, area_id):
            if report.status != "COMPLETED":
                continue
            completed = self._ts(report.completed_at, "completed_at")
            if effective_at < completed:
                raise _Refusal(
                    "TERRAIN_OPEN_BEFORE_REPORT",
                    f"The effective time must be at or after the controlling report completed_at "
                    f"{report.completed_at} for {area_id}.",
                    "effective_at",
                )

    # -- imports ------------------------------------------------------------

    @tool
    def import_avalanche_forecast(
        self,
        forecast_id: str,
        forecast_version: int,
        supersedes_version: Optional[int],
        issued_at: str,
        valid_from: str,
        valid_to: str,
        zone_id: Literal["BR-07"],
        hazard_rating: Literal["LOW", "MODERATE", "CONSIDERABLE", "HIGH", "EXTREME"],
        avalanche_problem: Literal["WIND_SLAB", "STORM_SLAB", "WET_SLAB", "PERSISTENT_SLAB"],
        confidence: int,
        status: Literal["ISSUED", "CANCELLED"],
    ) -> dict:
        """Store one BridgerAvalanche forecast version for zone BR-07; the current ISSUED version is the basis for control missions.

        Every version is kept and the highest forecast_version is current whatever the arrival order.
        Timestamps must be ISO 8601 UTC with issued_at not after current_time or valid_from, valid_from
        not after current_time, and valid_to after valid_from. An exact duplicate is refused with no write.

        Args:
            forecast_id: Forecast business ID, for example FC-2026-0115.
            forecast_version: Revision number, an integer >= 1; version 1 is initial.
            supersedes_version: Immediately prior forecast_version, or null for version 1.
            issued_at: ISO 8601 UTC issue time.
            valid_from: ISO 8601 UTC inclusive start of validity.
            valid_to: ISO 8601 UTC inclusive end of validity.
            zone_id: Only BR-07, the Tamarack Pass forecast zone.
            hazard_rating: LOW, MODERATE, CONSIDERABLE, HIGH or EXTREME.
            avalanche_problem: WIND_SLAB, STORM_SLAB, WET_SLAB or PERSISTENT_SLAB.
            confidence: Forecaster confidence, integer 1 to 5.
            status: ISSUED or CANCELLED.

        Returns:
            The stored forecast wire object, or an error envelope such as code DUPLICATE_IMPORT,
            IMMUTABLE_VERSION_CONFLICT or INVALID_SUPERSEDES; refusals write nothing.
        """
        try:
            return self._import_avalanche_forecast(
                forecast_id,
                forecast_version,
                supersedes_version,
                issued_at,
                valid_from,
                valid_to,
                zone_id,
                hazard_rating,
                avalanche_problem,
                confidence,
                status,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_avalanche_forecast(
        self, forecast_id, forecast_version, supersedes_version, issued_at, valid_from, valid_to, zone_id,
        hazard_rating, avalanche_problem, confidence, status,
    ) -> dict:
        cfg = self.config
        fid = self._text(forecast_id, "forecast_id")
        version = self._int(forecast_version, "forecast_version", minimum=1)
        supersedes = self._opt_int(supersedes_version, "supersedes_version", minimum=1)
        issued = self._ts(issued_at, "issued_at")
        starts = self._ts(valid_from, "valid_from")
        ends = self._ts(valid_to, "valid_to")
        zone = self._enum(zone_id, ("BR-07",), "zone_id")
        hazard = self._enum(hazard_rating, HAZARDS, "hazard_rating")
        problem = self._enum(avalanche_problem, PROBLEMS, "avalanche_problem")
        level = self._int(confidence, "confidence", minimum=1, maximum=5)
        state = self._enum(status, ("ISSUED", "CANCELLED"), "status")
        if version == 1 and supersedes is not None:
            raise _Refusal(
                "INVALID_SUPERSEDES",
                f"Forecast {fid} v1 must have supersedes_version null, not {supersedes}.",
                "supersedes_version",
            )
        if version > 1 and supersedes != version - 1:
            raise _Refusal(
                "INVALID_SUPERSEDES",
                f"Forecast {fid} v{version} must name its immediately prior version {version - 1} in "
                f"supersedes_version.",
                "supersedes_version",
            )
        if issued > starts:
            raise _Refusal(
                "INVALID_VALIDITY_WINDOW",
                f"issued_at {issued_at} must not be after valid_from {valid_from}.",
                "issued_at",
            )
        if ends <= starts:
            raise _Refusal(
                "INVALID_VALIDITY_WINDOW",
                f"valid_to {valid_to} must be after valid_from {valid_from}.",
                "valid_to",
            )
        now = self._now(cfg)
        if issued > now:
            raise _Refusal(
                "FUTURE_ISSUE",
                f"issued_at {issued_at} is after current_time {cfg.current_time}.",
                "issued_at",
            )
        if starts > now:
            raise _Refusal(
                "FUTURE_VALIDITY",
                f"valid_from {valid_from} is after current_time {cfg.current_time}.",
                "valid_from",
            )
        record = AvalancheForecast(
            forecast_id=fid,
            forecast_version=version,
            supersedes_version=supersedes,
            issued_at=issued_at,
            valid_from=valid_from,
            valid_to=valid_to,
            zone_id=zone,
            hazard_rating=hazard,
            avalanche_problem=problem,
            confidence=level,
            status=state,
        )
        key = f"{fid}:v{version}"
        existing = cfg.avalanche_forecasts.get(key)
        if existing is not None:
            if _same_wire(_forecast_view(existing), _forecast_view(record)):
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"Forecast {fid} v{version} is already stored with these exact values.",
                    "forecast_version",
                )
            raise _Refusal(
                "IMMUTABLE_VERSION_CONFLICT",
                f"Forecast {fid} v{version} is already stored with different values; a version is immutable, "
                f"send a later version instead.",
                "forecast_version",
            )
        candidate = cfg.model_copy(deep=True)
        candidate.avalanche_forecasts[key] = record
        self._commit(candidate)
        return _forecast_view(record)

    @tool
    def import_mission_report(
        self,
        mission_id: str,
        mission_version: int,
        report_version: int,
        supersedes_report_version: Optional[int],
        completed_at: str,
        target_area_id: Literal["NR-01", "SB-02"],
        helicopter_id: str,
        pilot_id: str,
        charge_count: int,
        detonations: int,
        result: str,
        status: Literal["COMPLETED", "CANCELLED"],
    ) -> dict:
        """Store one TetonHeli mission report version verbatim and reconcile it against the mission version it authorizes.

        The highest report_version per mission is current whatever the arrival order. A current COMPLETED
        report advances the mission to REPORTED only when its mission_version equals the current
        mission_version; a report citing a superseded version is retained and flagged and never acts as
        under-detonation evidence. completed_at must be at or after the cited mission planned_start and not
        after current_time. If a COMPLETED report on the current mission version detonated fewer charges
        than it carried, any OPEN terrain for the area becomes stale and its OPEN lifts go ON_HOLD until a
        new terrain version or a recorded misfire search clears them.

        Args:
            mission_id: Mission business ID cited by TetonHeli.
            mission_version: Authorizing mission revision cited by TetonHeli.
            report_version: TetonHeli report counter, an integer >= 1; version 1 is initial.
            supersedes_report_version: Immediately prior report_version, or null for version 1.
            completed_at: ISO 8601 UTC completion time.
            target_area_id: NR-01 or SB-02, as reported by the pilot.
            helicopter_id: TetonHeli helicopter ID, for example TH-02.
            pilot_id: TetonHeli pilot ID, for example P-114.
            charge_count: Integer charges stated by the pilot.
            detonations: Integer detonations stated by the pilot.
            result: Free-text pilot result.
            status: COMPLETED or CANCELLED.

        Returns:
            The stored report wire plus reconciliation_status, charge_count_matches_mission and
            detonations_match_report_charge_count, or an error envelope; refusals write nothing.
        """
        try:
            return self._import_mission_report(
                mission_id,
                mission_version,
                report_version,
                supersedes_report_version,
                completed_at,
                target_area_id,
                helicopter_id,
                pilot_id,
                charge_count,
                detonations,
                result,
                status,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_mission_report(
        self, mission_id, mission_version, report_version, supersedes_report_version, completed_at,
        target_area_id, helicopter_id, pilot_id, charge_count, detonations, result, status,
    ) -> dict:
        cfg = self.config
        mid = self._text(mission_id, "mission_id")
        mver = self._int(mission_version, "mission_version", minimum=1)
        rver = self._int(report_version, "report_version", minimum=1)
        supersedes = self._opt_int(supersedes_report_version, "supersedes_report_version", minimum=1)
        completed = self._ts(completed_at, "completed_at")
        area = self._enum(target_area_id, AREAS, "target_area_id")
        helicopter = self._text(helicopter_id, "helicopter_id")
        pilot = self._text(pilot_id, "pilot_id")
        charges = self._int(charge_count, "charge_count", minimum=0)
        popped = self._int(detonations, "detonations", minimum=0)
        outcome = self._text(result, "result")
        state = self._enum(status, ("COMPLETED", "CANCELLED"), "status")
        mission = cfg.control_missions.get(f"{mid}:v{mver}")
        if mission is None:
            raise _Refusal(
                "UNKNOWN_MISSION_VERSION",
                f"No mission {mid} v{mver}; TetonHeli reports must cite a mission version this resort exported.",
                "mission_version",
            )
        if rver == 1 and supersedes is not None:
            raise _Refusal(
                "INVALID_SUPERSEDES",
                f"Report {mid} v{rver} must have supersedes_report_version null, not {supersedes}.",
                "supersedes_report_version",
            )
        if rver > 1 and supersedes != rver - 1:
            raise _Refusal(
                "INVALID_SUPERSEDES",
                f"Report {mid} v{rver} must name its immediately prior report version {rver - 1} in "
                f"supersedes_report_version.",
                "supersedes_report_version",
            )
        if completed < self._ts(mission.planned_start, "planned_start"):
            raise _Refusal(
                "COMPLETION_BEFORE_START",
                f"completed_at {completed_at} precedes the cited mission planned_start {mission.planned_start}.",
                "completed_at",
            )
        if completed > self._now(cfg):
            raise _Refusal(
                "FUTURE_COMPLETION",
                f"completed_at {completed_at} is after current_time {cfg.current_time}; import the report when "
                f"the flight is complete.",
                "completed_at",
            )
        current_mission = self._current_mission(cfg, mid)
        reconciliation = (
            "CURRENT_MISSION_VERSION"
            if current_mission is not None and current_mission.mission_version == mver
            else "SUPERSEDED_MISSION_VERSION"
        )
        record = MissionReport(
            mission_id=mid,
            mission_version=mver,
            report_version=rver,
            supersedes_report_version=supersedes,
            completed_at=completed_at,
            target_area_id=area,
            helicopter_id=helicopter,
            pilot_id=pilot,
            charge_count=charges,
            detonations=popped,
            result=outcome,
            status=state,
            reconciliation_status=reconciliation,
            charge_count_matches_mission=(charges == mission.charge_count),
            detonations_match_report_charge_count=(popped == charges),
        )
        key = f"{mid}:rv{rver}"
        existing = cfg.mission_reports.get(key)
        if existing is not None:
            if _same_wire(_wire(existing, REPORT_WIRE), _wire(record, REPORT_WIRE)):
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"Report {mid} v{rver} is already stored with these exact values.",
                    "report_version",
                )
            raise _Refusal(
                "IMMUTABLE_VERSION_CONFLICT",
                f"Report {mid} v{rver} is already stored with different values; a report version is immutable, "
                f"TetonHeli must send a later report version.",
                "report_version",
            )
        candidate = cfg.model_copy(deep=True)
        candidate.mission_reports[key] = record
        current = self._current_mission(candidate, mid)
        latest = self._current_report(candidate, mid)
        if current is not None and latest is not None:
            if latest.status == "COMPLETED" and latest.mission_version == current.mission_version:
                if current.record_state == "REQUESTED":
                    current.record_state = "REPORTED"
            elif latest.status == "CANCELLED" and current.record_state == "REPORTED":
                current.record_state = "REQUESTED"
        self._recompute_safety(candidate)
        self._commit(candidate)
        return _report_view(record)

    @tool
    def import_road_status(
        self,
        road_status_id: str,
        road_status_version: int,
        supersedes_version: Optional[int],
        road_segment_id: Literal["WY-22-PASS"],
        notice_id: str,
        notice_version: int,
        road_state: Literal["OPEN", "CLOSED", "RESTRICTED"],
        effective_at: str,
        reopened_at: Optional[str],
        status: Literal["ACTIVE", "CANCELLED"],
    ) -> dict:
        """Store one TamarackPassRoads road-status version for WY-22-PASS; it is the only authoritative road-state evidence.

        Every version is kept and the highest road_status_version is current whatever the arrival order.
        The cited notice_id and notice_version must already exist among this resort's road notices, and
        effective_at must not be after current_time. reopened_at is null unless road_state is OPEN, which
        requires a reopening time at or after effective_at and not after current_time. The resort never
        edits the peer wire and never infers road state from it.

        Args:
            road_status_id: Peer road-status business ID, for example RS-2026-0115-02.
            road_status_version: Revision number, an integer >= 1; version 1 is initial.
            supersedes_version: Immediately prior road_status_version, or null for version 1.
            road_segment_id: Only WY-22-PASS, the Tamarack Pass road segment.
            notice_id: Resort road notice ID cited by the peer status.
            notice_version: Resort road notice version cited by the peer status.
            road_state: OPEN, CLOSED or RESTRICTED.
            effective_at: ISO 8601 UTC time the road state took effect.
            reopened_at: ISO 8601 UTC reopening time, or null when not reopened.
            status: ACTIVE or CANCELLED.

        Returns:
            The stored road-status wire object, or an error envelope such as DUPLICATE_IMPORT,
            IMMUTABLE_VERSION_CONFLICT or UNKNOWN_NOTICE_VERSION; refusals write nothing.
        """
        try:
            return self._import_road_status(
                road_status_id,
                road_status_version,
                supersedes_version,
                road_segment_id,
                notice_id,
                notice_version,
                road_state,
                effective_at,
                reopened_at,
                status,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_road_status(
        self, road_status_id, road_status_version, supersedes_version, road_segment_id, notice_id,
        notice_version, road_state, effective_at, reopened_at, status,
    ) -> dict:
        cfg = self.config
        rid = self._text(road_status_id, "road_status_id")
        version = self._int(road_status_version, "road_status_version", minimum=1)
        supersedes = self._opt_int(supersedes_version, "supersedes_version", minimum=1)
        segment = self._enum(road_segment_id, ("WY-22-PASS",), "road_segment_id")
        nid = self._text(notice_id, "notice_id")
        nver = self._int(notice_version, "notice_version", minimum=1)
        state = self._enum(road_state, ("OPEN", "CLOSED", "RESTRICTED"), "road_state")
        effective = self._ts(effective_at, "effective_at")
        reopened = self._ts(reopened_at, "reopened_at") if reopened_at is not None else None
        record_state = self._enum(status, ("ACTIVE", "CANCELLED"), "status")
        if version == 1 and supersedes is not None:
            raise _Refusal(
                "INVALID_SUPERSEDES",
                f"Road status {rid} v1 must have supersedes_version null, not {supersedes}.",
                "supersedes_version",
            )
        if version > 1 and supersedes != version - 1:
            raise _Refusal(
                "INVALID_SUPERSEDES",
                f"Road status {rid} v{version} must name its immediately prior version {version - 1} in "
                f"supersedes_version.",
                "supersedes_version",
            )
        if cfg.road_notices.get(f"{nid}:v{nver}") is None:
            raise _Refusal(
                "UNKNOWN_NOTICE_VERSION",
                f"No road notice {nid} v{nver} exists; the peer status must cite a notice this resort exported.",
                "notice_id",
            )
        now = self._now(cfg)
        if effective > now:
            raise _Refusal(
                "FUTURE_EFFECTIVE_AT",
                f"effective_at {effective_at} is after current_time {cfg.current_time}.",
                "effective_at",
            )
        if state == "OPEN":
            if reopened is None:
                raise _Refusal(
                    "INVALID_REOPENED_AT",
                    f"reopened_at is required when road_state is OPEN (road status {rid}).",
                    "reopened_at",
                )
            if reopened < effective:
                raise _Refusal(
                    "INVALID_REOPENED_AT",
                    f"reopened_at {reopened_at} must be at or after effective_at {effective_at}.",
                    "reopened_at",
                )
            if reopened > now:
                raise _Refusal(
                    "FUTURE_REOPENED_AT",
                    f"reopened_at {reopened_at} is after current_time {cfg.current_time}.",
                    "reopened_at",
                )
        elif reopened is not None:
            raise _Refusal(
                "INVALID_REOPENED_AT",
                f"reopened_at must be null while road_state is {state}; it records the reopening of an OPEN road.",
                "reopened_at",
            )
        record = RoadStatus(
            road_status_id=rid,
            road_status_version=version,
            supersedes_version=supersedes,
            road_segment_id=segment,
            notice_id=nid,
            notice_version=nver,
            road_state=state,
            effective_at=effective_at,
            reopened_at=reopened_at,
            status=record_state,
        )
        key = f"{rid}:v{version}"
        existing = cfg.road_statuses.get(key)
        if existing is not None:
            if _same_wire(_road_status_view(existing), _road_status_view(record)):
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"Road status {rid} v{version} is already stored with these exact values.",
                    "road_status_version",
                )
            raise _Refusal(
                "IMMUTABLE_VERSION_CONFLICT",
                f"Road status {rid} v{version} is already stored with different values; send a later version.",
                "road_status_version",
            )
        candidate = cfg.model_copy(deep=True)
        candidate.road_statuses[key] = record
        self._commit(candidate)
        return _road_status_view(record)

    @tool
    def import_incident_report(
        self,
        incident_id: str,
        incident_version: int,
        supersedes_version: Optional[int],
        occurred_at: str,
        area_id: Literal["NR-01", "SB-02"],
        incident_type: Literal["AVALANCHE_INVOLVEMENT", "INJURY", "EQUIPMENT", "OTHER"],
        patient_count: int,
        severity: Literal["MINOR", "MODERATE", "SERIOUS"],
        transport: Literal["SKI_PATROL_SLED", "AMBULANCE", "HELICOPTER", "NONE"],
        status: Literal["FINAL", "CANCELLED"],
    ) -> dict:
        """Store one TamarackPatrol incident-report version verbatim as terminal patrol evidence.

        Every version is kept and the highest incident_version is current whatever the arrival order, so
        FINAL and later corrected versions all remain readable. occurred_at must not be after
        current_time; patient_count is an integer >= 0. Importing an incident never edits patrol values
        and never closes or opens terrain by itself.

        Args:
            incident_id: Patrol incident business ID, for example INC-2026-0007.
            incident_version: Revision number, an integer >= 1; version 1 is initial.
            supersedes_version: Immediately prior incident_version, or null for version 1.
            occurred_at: ISO 8601 UTC incident time.
            area_id: NR-01 or SB-02.
            incident_type: AVALANCHE_INVOLVEMENT, INJURY, EQUIPMENT or OTHER.
            patient_count: Integer patient count, 0 or more.
            severity: MINOR, MODERATE or SERIOUS.
            transport: SKI_PATROL_SLED, AMBULANCE, HELICOPTER or NONE.
            status: FINAL or CANCELLED.

        Returns:
            The stored incident wire object, or an error envelope such as DUPLICATE_IMPORT,
            IMMUTABLE_VERSION_CONFLICT or FUTURE_OCCURRED_AT; refusals write nothing.
        """
        try:
            return self._import_incident_report(
                incident_id,
                incident_version,
                supersedes_version,
                occurred_at,
                area_id,
                incident_type,
                patient_count,
                severity,
                transport,
                status,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_incident_report(
        self, incident_id, incident_version, supersedes_version, occurred_at, area_id, incident_type,
        patient_count, severity, transport, status,
    ) -> dict:
        cfg = self.config
        iid = self._text(incident_id, "incident_id")
        version = self._int(incident_version, "incident_version", minimum=1)
        supersedes = self._opt_int(supersedes_version, "supersedes_version", minimum=1)
        occurred = self._ts(occurred_at, "occurred_at")
        area = self._enum(area_id, AREAS, "area_id")
        kind = self._enum(
            incident_type, ("AVALANCHE_INVOLVEMENT", "INJURY", "EQUIPMENT", "OTHER"), "incident_type"
        )
        patients = self._int(patient_count, "patient_count", minimum=0)
        grade = self._enum(severity, ("MINOR", "MODERATE", "SERIOUS"), "severity")
        mode = self._enum(
            transport, ("SKI_PATROL_SLED", "AMBULANCE", "HELICOPTER", "NONE"), "transport"
        )
        record_state = self._enum(status, ("FINAL", "CANCELLED"), "status")
        if version == 1 and supersedes is not None:
            raise _Refusal(
                "INVALID_SUPERSEDES",
                f"Incident {iid} v1 must have supersedes_version null, not {supersedes}.",
                "supersedes_version",
            )
        if version > 1 and supersedes != version - 1:
            raise _Refusal(
                "INVALID_SUPERSEDES",
                f"Incident {iid} v{version} must name its immediately prior version {version - 1} in "
                f"supersedes_version.",
                "supersedes_version",
            )
        if occurred > self._now(cfg):
            raise _Refusal(
                "FUTURE_OCCURRED_AT",
                f"occurred_at {occurred_at} is after current_time {cfg.current_time}.",
                "occurred_at",
            )
        record = IncidentReport(
            incident_id=iid,
            incident_version=version,
            supersedes_version=supersedes,
            occurred_at=occurred_at,
            area_id=area,
            incident_type=kind,
            patient_count=patients,
            severity=grade,
            transport=mode,
            status=record_state,
        )
        key = f"{iid}:v{version}"
        existing = cfg.incident_reports.get(key)
        if existing is not None:
            if _same_wire(_incident_view(existing), _incident_view(record)):
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"Incident {iid} v{version} is already stored with these exact values.",
                    "incident_version",
                )
            raise _Refusal(
                "IMMUTABLE_VERSION_CONFLICT",
                f"Incident {iid} v{version} is already stored with different values; send a later version.",
                "incident_version",
            )
        candidate = cfg.model_copy(deep=True)
        candidate.incident_reports[key] = record
        self._commit(candidate)
        return _incident_view(record)

    # -- control mission export --------------------------------------------

    @tool
    def export_control_request(
        self,
        operation: Literal["CREATE", "CORRECT_CHARGES", "CANCEL", "REISSUE"],
        mission_id: Optional[str] = None,
        base_version: Optional[int] = None,
        forecast_id: Optional[str] = None,
        forecast_version: Optional[int] = None,
        target_area_id: Optional[Literal["NR-01", "SB-02"]] = None,
        method: Optional[Literal["HELI_BOMB", "HAND_CHARGE"]] = None,
        planned_start: Optional[str] = None,
        charge_count: Optional[int] = None,
    ) -> dict:
        """Create, correct, cancel or retire-and-reissue a control mission and return the exported mission wire.

        CREATE needs forecast_id, forecast_version, target_area_id, method, planned_start and
        charge_count: the cited forecast must be the current ISSUED BR-07 version covering the planned
        start, the start must not precede current_time, and the target area and every lift serving it
        must already be CLOSED or ON_HOLD by that time. CORRECT_CHARGES versions the same mission_id with
        a new charge_count and holds area, method, start and forecast fixed; CANCEL versions it as
        CANCELLED; REISSUE retires the current version and issues a new mission_id naming it in
        replaces_id/replaces_version. GAZ_EX is out of scope. Refusals write nothing.

        Args:
            operation: CREATE, CORRECT_CHARGES, CANCEL or REISSUE.
            mission_id: Existing mission business ID; required for CORRECT_CHARGES, CANCEL and REISSUE.
            base_version: Current mission_version; required for CORRECT_CHARGES, CANCEL and REISSUE.
            forecast_id: Current imported BR-07 forecast ID; required for CREATE and REISSUE.
            forecast_version: Current imported forecast version; required for CREATE and REISSUE.
            target_area_id: NR-01 or SB-02; required for CREATE and REISSUE.
            method: HELI_BOMB or HAND_CHARGE; required for CREATE and REISSUE.
            planned_start: ISO 8601 UTC planned control start; required for CREATE and REISSUE.
            charge_count: Integer charge count; required for CREATE, CORRECT_CHARGES and REISSUE.

        Returns:
            The mission wire (mission_id, mission_version, supersedes_version, replaces_id,
            replaces_version, forecast_id, forecast_version, target_area_id, method, planned_start,
            charge_count, status) of the new current version, or an error envelope.
        """
        try:
            op = self._enum(operation, ("CREATE", "CORRECT_CHARGES", "CANCEL", "REISSUE"), "operation")
            if target_area_id is not None:
                self._enum(target_area_id, AREAS, "target_area_id")
            if method is not None:
                if method == "GAZ_EX":
                    raise _Refusal(
                        "METHOD_OUT_OF_SCOPE",
                        "GAZ_EX is out of scope for TamarackMountain: no execution or mission-report handoff "
                        "exists for gas exploders, so plan HELI_BOMB or HAND_CHARGE.",
                        "method",
                    )
                self._enum(method, METHODS, "method")
            if op == "CREATE":
                return self._mission_create(
                    self.config, forecast_id, forecast_version, target_area_id, method, planned_start, charge_count
                )
            if op == "CORRECT_CHARGES":
                return self._mission_correct(self.config, mission_id, base_version, charge_count)
            if op == "CANCEL":
                return self._mission_cancel(self.config, mission_id, base_version)
            return self._mission_reissue(
                self.config,
                mission_id,
                base_version,
                forecast_id,
                forecast_version,
                target_area_id,
                method,
                planned_start,
                charge_count,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _mission_args(self, cfg, forecast_id, forecast_version, target_area_id, method, planned_start, charge_count):
        if method == "GAZ_EX":
            raise _Refusal(
                "METHOD_OUT_OF_SCOPE",
                "GAZ_EX is out of scope for TamarackMountain: no execution or mission-report handoff exists for "
                "gas exploders, so plan HELI_BOMB or HAND_CHARGE.",
                "method",
            )
        fid = self._text(self._require(forecast_id, "forecast_id"), "forecast_id")
        fver = self._int(self._require(forecast_version, "forecast_version"), "forecast_version", minimum=1)
        area = self._enum(self._require(target_area_id, "target_area_id"), AREAS, "target_area_id")
        mth = self._enum(self._require(method, "method"), METHODS, "method")
        start_text = self._text(self._require(planned_start, "planned_start"), "planned_start")
        start = self._ts(start_text, "planned_start")
        charges = self._int(self._require(charge_count, "charge_count"), "charge_count", minimum=1)
        self._check_plan(cfg, fid, fver, area, start)
        return fid, fver, area, mth, start_text, charges

    def _mission_create(self, cfg, forecast_id, forecast_version, target_area_id, method, planned_start, charge_count):
        fid, fver, area, mth, start_text, charges = self._mission_args(
            cfg, forecast_id, forecast_version, target_area_id, method, planned_start, charge_count
        )
        candidate = cfg.model_copy(deep=True)
        new_id = self._next_mission_id(candidate)
        record = ControlMission(
            mission_id=new_id,
            mission_version=1,
            supersedes_version=None,
            replaces_id=None,
            replaces_version=None,
            forecast_id=fid,
            forecast_version=fver,
            target_area_id=area,
            method=mth,
            planned_start=start_text,
            charge_count=charges,
            status="REQUESTED",
            record_state="REQUESTED",
            replaced_by_mission_id=None,
        )
        candidate.control_missions[self._mission_key(new_id, 1)] = record
        self._commit(candidate)
        return _mission_wire(record)

    def _require_current_mission(self, cfg, mission_id, base_version):
        mid = self._text(self._require(mission_id, "mission_id"), "mission_id")
        base = self._int(self._require(base_version, "base_version"), "base_version", minimum=1)
        current = self._current_mission(cfg, mid)
        if current is None:
            raise _Refusal(
                "UNKNOWN_MISSION",
                f"No mission {mid} exists; read the mission with list_records(record_type=CONTROL_MISSION).",
                "mission_id",
            )
        if current.mission_version != base:
            raise _Refusal(
                "STALE_BASE_VERSION",
                f"base_version {base} is not the current mission_version {current.mission_version} of {mid}; "
                f"re-read it and retry.",
                "base_version",
            )
        return mid, base, current

    def _mission_correct(self, cfg, mission_id, base_version, charge_count):
        mid, base, current = self._require_current_mission(cfg, mission_id, base_version)
        charges = self._int(self._require(charge_count, "charge_count"), "charge_count", minimum=1)
        if current.record_state != "REQUESTED":
            raise _Refusal(
                "MISSION_NOT_REVISABLE",
                f"Mission {mid} v{base} is {current.record_state}; only a REQUESTED mission can be corrected "
                f"(retire-and-reissue or cancel instead).",
                "mission_id",
            )
        version = base + 1
        record = current.model_copy(
            update={
                "mission_version": version,
                "supersedes_version": base,
                "charge_count": charges,
                "status": "REQUESTED",
                "record_state": "REQUESTED",
                "replaced_by_mission_id": None,
            }
        )
        candidate = cfg.model_copy(deep=True)
        candidate.control_missions[self._mission_key(mid, base)] = current.model_copy(
            update={"record_state": "SUPERSEDED"}
        )
        candidate.control_missions[self._mission_key(mid, version)] = record
        self._commit(candidate)
        return _mission_wire(record)

    def _mission_cancel(self, cfg, mission_id, base_version):
        mid, base, current = self._require_current_mission(cfg, mission_id, base_version)
        if current.record_state == "REPORTED":
            raise _Refusal(
                "MISSION_ALREADY_REPORTED",
                f"Mission {mid} v{base} is REPORTED by an imported TetonHeli report and can no longer be "
                f"cancelled.",
                "mission_id",
            )
        if current.record_state == "CANCELLED":
            raise _Refusal(
                "MISSION_ALREADY_CANCELLED",
                f"Mission {mid} v{base} is already CANCELLED.",
                "mission_id",
            )
        if current.record_state == "RETIRED":
            raise _Refusal(
                "MISSION_RETIRED",
                f"Mission {mid} v{base} is RETIRED by reissue {current.replaced_by_mission_id}; act on the "
                f"replacement mission.",
                "mission_id",
            )
        version = base + 1
        record = current.model_copy(
            update={
                "mission_version": version,
                "supersedes_version": base,
                "status": "CANCELLED",
                "record_state": "CANCELLED",
                "replaced_by_mission_id": None,
            }
        )
        candidate = cfg.model_copy(deep=True)
        candidate.control_missions[self._mission_key(mid, base)] = current.model_copy(
            update={"record_state": "SUPERSEDED"}
        )
        candidate.control_missions[self._mission_key(mid, version)] = record
        self._commit(candidate)
        return _mission_wire(record)

    def _mission_reissue(
        self, cfg, mission_id, base_version, forecast_id, forecast_version, target_area_id, method,
        planned_start, charge_count,
    ):
        mid, base, current = self._require_current_mission(cfg, mission_id, base_version)
        if current.record_state != "REQUESTED":
            raise _Refusal(
                "MISSION_NOT_REISSUABLE",
                f"Mission {mid} v{base} is {current.record_state}; only a REQUESTED mission can be "
                f"retire-and-reissued.",
                "mission_id",
            )
        fid, fver, area, mth, start_text, charges = self._mission_args(
            cfg, forecast_id, forecast_version, target_area_id, method, planned_start, charge_count
        )
        candidate = cfg.model_copy(deep=True)
        new_id = self._next_mission_id(candidate)
        record = ControlMission(
            mission_id=new_id,
            mission_version=1,
            supersedes_version=None,
            replaces_id=mid,
            replaces_version=base,
            forecast_id=fid,
            forecast_version=fver,
            target_area_id=area,
            method=mth,
            planned_start=start_text,
            charge_count=charges,
            status="REQUESTED",
            record_state="REQUESTED",
            replaced_by_mission_id=None,
        )
        candidate.control_missions[self._mission_key(mid, base)] = current.model_copy(
            update={"record_state": "RETIRED", "replaced_by_mission_id": new_id}
        )
        candidate.control_missions[self._mission_key(new_id, 1)] = record
        self._commit(candidate)
        return _mission_wire(record)

    # -- snow observation export -------------------------------------------

    @tool
    def export_snow_observation(
        self,
        operation: Literal["CREATE", "CORRECT", "WITHDRAW"],
        observation_id: Optional[str] = None,
        base_version: Optional[int] = None,
        observed_at: Optional[str] = None,
        zone_id: Optional[Literal["BR-07"]] = None,
        location_id: Optional[Literal["NR-01", "SB-02"]] = None,
        elevation_m: Optional[Union[int, float]] = None,
        new_snow_cm: Optional[Union[int, float]] = None,
        snow_depth_cm: Optional[Union[int, float]] = None,
        wind_speed_kmh: Optional[Union[int, float]] = None,
        test_result: Optional[str] = None,
        observer: Optional[str] = None,
    ) -> dict:
        """Create, correct or withdraw a field snow observation and return the exported observation wire.

        CREATE needs observed_at, zone_id, location_id, elevation_m, new_snow_cm, snow_depth_cm,
        wind_speed_kmh, test_result and observer, and issues a new OBS-YYYY-MMDD-NN at version 1.
        CORRECT versions the same observation_id, keeping any field left out; WITHDRAW versions it with
        status CANCELLED. zone_id is BR-07, location_id is NR-01 or SB-02, measurements are non-negative
        numbers in cm, m and km/h, and observed_at must not be after current_time. Refusals write nothing.

        Args:
            operation: CREATE, CORRECT or WITHDRAW.
            observation_id: Existing observation ID; required for CORRECT and WITHDRAW.
            base_version: Current observation_version; required for CORRECT and WITHDRAW.
            observed_at: ISO 8601 UTC observation time; required for CREATE.
            zone_id: BR-07; required for CREATE.
            location_id: NR-01 or SB-02; required for CREATE.
            elevation_m: Elevation in metres; required for CREATE.
            new_snow_cm: New snow in centimetres; required for CREATE.
            snow_depth_cm: Total snow depth in centimetres; required for CREATE.
            wind_speed_kmh: Wind speed in kilometres per hour; required for CREATE.
            test_result: Free-text stability test code such as ECTP12; required for CREATE.
            observer: Observer name or team; required for CREATE.

        Returns:
            The observation wire (observation_id, observation_version, supersedes_version, observed_at,
            zone_id, location_id, elevation_m, new_snow_cm, snow_depth_cm, wind_speed_kmh, test_result,
            observer, status) of the new current version, or an error envelope.
        """
        try:
            op = self._enum(operation, ("CREATE", "CORRECT", "WITHDRAW"), "operation")
            cfg = self.config
            if zone_id is not None:
                self._enum(zone_id, ("BR-07",), "zone_id")
            if location_id is not None:
                self._enum(location_id, AREAS, "location_id")
            if op == "CREATE":
                payload = {
                    "observed_at": self._require(observed_at, "observed_at"),
                    "zone_id": self._require(zone_id, "zone_id"),
                    "location_id": self._require(location_id, "location_id"),
                    "elevation_m": self._require(elevation_m, "elevation_m"),
                    "new_snow_cm": self._require(new_snow_cm, "new_snow_cm"),
                    "snow_depth_cm": self._require(snow_depth_cm, "snow_depth_cm"),
                    "wind_speed_kmh": self._require(wind_speed_kmh, "wind_speed_kmh"),
                    "test_result": self._require(test_result, "test_result"),
                    "observer": self._require(observer, "observer"),
                }
                cleaned = self._clean_observation(cfg, payload)
                candidate = cfg.model_copy(deep=True)
                new_id = self._next_observation_id(candidate, cleaned["observed_at"])
                record = SnowObservation(
                    observation_id=new_id,
                    observation_version=1,
                    supersedes_version=None,
                    status="SUBMITTED",
                    **cleaned,
                )
                candidate.snow_observations[f"{new_id}:v1"] = record
                self._commit(candidate)
                return _observation_view(record)
            oid = self._text(self._require(observation_id, "observation_id"), "observation_id")
            base = self._int(self._require(base_version, "base_version"), "base_version", minimum=1)
            current = self._current_observation(cfg, oid)
            if current is None:
                raise _Refusal(
                    "UNKNOWN_OBSERVATION",
                    f"No observation {oid} exists; read it with list_records(record_type=SNOW_OBSERVATION).",
                    "observation_id",
                )
            if current.observation_version != base:
                raise _Refusal(
                    "STALE_BASE_VERSION",
                    f"base_version {base} is not the current observation_version "
                    f"{current.observation_version} of {oid}; re-read it and retry.",
                    "base_version",
                )
            if current.status == "CANCELLED":
                raise _Refusal(
                    "OBSERVATION_WITHDRAWN",
                    f"Observation {oid} v{base} is CANCELLED; author a new observation instead of revising it.",
                    "observation_id",
                )
            if op == "WITHDRAW":
                version = base + 1
                record = current.model_copy(
                    update={
                        "observation_version": version,
                        "supersedes_version": base,
                        "status": "CANCELLED",
                    }
                )
            else:
                merged = {
                    "observed_at": current.observed_at if observed_at is None else observed_at,
                    "zone_id": current.zone_id if zone_id is None else zone_id,
                    "location_id": current.location_id if location_id is None else location_id,
                    "elevation_m": current.elevation_m if elevation_m is None else elevation_m,
                    "new_snow_cm": current.new_snow_cm if new_snow_cm is None else new_snow_cm,
                    "snow_depth_cm": current.snow_depth_cm if snow_depth_cm is None else snow_depth_cm,
                    "wind_speed_kmh": current.wind_speed_kmh if wind_speed_kmh is None else wind_speed_kmh,
                    "test_result": current.test_result if test_result is None else test_result,
                    "observer": current.observer if observer is None else observer,
                }
                cleaned = self._clean_observation(cfg, merged)
                version = base + 1
                record = SnowObservation(
                    observation_id=oid,
                    observation_version=version,
                    supersedes_version=base,
                    status="SUBMITTED",
                    **cleaned,
                )
            candidate = cfg.model_copy(deep=True)
            candidate.snow_observations[f"{oid}:v{version}"] = record
            self._commit(candidate)
            return _observation_view(record)
        except _Refusal as exc:
            return exc.envelope()

    def _clean_observation(self, cfg: MainModel, payload: dict) -> dict:
        observed = self._ts(self._require(payload["observed_at"], "observed_at"), "observed_at")
        if observed > self._now(cfg):
            raise _Refusal(
                "FUTURE_OBSERVATION",
                f"observed_at is after current_time {cfg.current_time}; record the observation when it is taken.",
                "observed_at",
            )
        zone = self._enum(self._require(payload["zone_id"], "zone_id"), ("BR-07",), "zone_id")
        location = self._enum(self._require(payload["location_id"], "location_id"), AREAS, "location_id")
        elevation = self._num(self._require(payload["elevation_m"], "elevation_m"), "elevation_m", minimum=0)
        new_snow = self._num(self._require(payload["new_snow_cm"], "new_snow_cm"), "new_snow_cm", minimum=0)
        depth = self._num(self._require(payload["snow_depth_cm"], "snow_depth_cm"), "snow_depth_cm", minimum=0)
        wind = self._num(self._require(payload["wind_speed_kmh"], "wind_speed_kmh"), "wind_speed_kmh", minimum=0)
        test = self._text(self._require(payload["test_result"], "test_result"), "test_result")
        observer = self._text(self._require(payload["observer"], "observer"), "observer")
        return {
            "observed_at": payload["observed_at"],
            "zone_id": zone,
            "location_id": location,
            "elevation_m": elevation,
            "new_snow_cm": new_snow,
            "snow_depth_cm": depth,
            "wind_speed_kmh": wind,
            "test_result": test,
            "observer": observer,
        }

    # -- road notice export -------------------------------------------------

    @tool
    def export_road_notice(
        self,
        operation: Literal["CREATE", "CORRECT", "CANCEL"],
        notice_id: Optional[str] = None,
        base_version: Optional[int] = None,
        mission_id: Optional[str] = None,
        mission_version: Optional[int] = None,
        road_segment_id: Optional[Literal["WY-22-PASS"]] = None,
        reason: Optional[str] = None,
        closure_start: Optional[str] = None,
        closure_end: Optional[str] = None,
    ) -> dict:
        """Create, correct or cancel a requested WY-22-PASS closure window and return the exported notice wire.

        CREATE needs mission_id, mission_version, road_segment_id, reason, closure_start and closure_end:
        the cited mission version must exist and not be CANCELLED or RETIRED, closure_start must precede
        closure_end, and the mission planned_start must lie inclusively inside that window. CORRECT
        versions the same notice_id, keeping any field left out; CANCEL versions it with status
        CANCELLED. A charge-count mission correction needs no new notice, but a retire-and-reissue
        requires a new or revised notice naming the new mission version. Refusals write nothing.

        Args:
            operation: CREATE, CORRECT or CANCEL.
            notice_id: Existing notice ID; required for CORRECT and CANCEL.
            base_version: Current notice_version; required for CORRECT and CANCEL.
            mission_id: Existing resort mission ID; required for CREATE and CORRECT when changing it.
            mission_version: Existing mission version; required for CREATE and CORRECT when changing it.
            road_segment_id: WY-22-PASS; required for CREATE.
            reason: Free-text reason such as AVALANCHE_CONTROL; required for CREATE.
            closure_start: ISO 8601 UTC requested closure start; required for CREATE.
            closure_end: ISO 8601 UTC requested closure end; required for CREATE.

        Returns:
            The notice wire (notice_id, notice_version, supersedes_version, mission_id, mission_version,
            road_segment_id, reason, closure_start, closure_end, status) of the new current version, or an
            error envelope.
        """
        try:
            op = self._enum(operation, ("CREATE", "CORRECT", "CANCEL"), "operation")
            cfg = self.config
            if road_segment_id is not None:
                self._enum(road_segment_id, ("WY-22-PASS",), "road_segment_id")
            if op == "CREATE":
                fields = {
                    "mission_id": self._require(mission_id, "mission_id"),
                    "mission_version": self._require(mission_version, "mission_version"),
                    "road_segment_id": self._require(road_segment_id, "road_segment_id"),
                    "reason": self._require(reason, "reason"),
                    "closure_start": self._require(closure_start, "closure_start"),
                    "closure_end": self._require(closure_end, "closure_end"),
                }
                cleaned = self._clean_notice(cfg, fields)
                candidate = cfg.model_copy(deep=True)
                new_id = self._next_notice_id(candidate)
                record = RoadNotice(
                    notice_id=new_id,
                    notice_version=1,
                    supersedes_version=None,
                    status="REQUESTED",
                    **cleaned,
                )
                candidate.road_notices[f"{new_id}:v1"] = record
                self._commit(candidate)
                return _notice_view(record)
            nid = self._text(self._require(notice_id, "notice_id"), "notice_id")
            base = self._int(self._require(base_version, "base_version"), "base_version", minimum=1)
            current = self._current_notice(cfg, nid)
            if current is None:
                raise _Refusal(
                    "UNKNOWN_NOTICE",
                    f"No road notice {nid} exists; read it with list_records(record_type=ROAD_NOTICE).",
                    "notice_id",
                )
            if current.notice_version != base:
                raise _Refusal(
                    "STALE_BASE_VERSION",
                    f"base_version {base} is not the current notice_version {current.notice_version} of {nid}; "
                    f"re-read it and retry.",
                    "base_version",
                )
            if current.status == "CANCELLED":
                raise _Refusal(
                    "NOTICE_ALREADY_CANCELLED",
                    f"Road notice {nid} v{base} is already CANCELLED; export a new notice instead.",
                    "notice_id",
                )
            if op == "CANCEL":
                version = base + 1
                record = current.model_copy(
                    update={"notice_version": version, "supersedes_version": base, "status": "CANCELLED"}
                )
            else:
                merged = {
                    "mission_id": current.mission_id if mission_id is None else mission_id,
                    "mission_version": current.mission_version if mission_version is None else mission_version,
                    "road_segment_id": current.road_segment_id if road_segment_id is None else road_segment_id,
                    "reason": current.reason if reason is None else reason,
                    "closure_start": current.closure_start if closure_start is None else closure_start,
                    "closure_end": current.closure_end if closure_end is None else closure_end,
                }
                cleaned = self._clean_notice(cfg, merged)
                version = base + 1
                record = RoadNotice(
                    notice_id=nid,
                    notice_version=version,
                    supersedes_version=base,
                    status="REQUESTED",
                    **cleaned,
                )
            candidate = cfg.model_copy(deep=True)
            candidate.road_notices[f"{nid}:v{version}"] = record
            self._commit(candidate)
            return _notice_view(record)
        except _Refusal as exc:
            return exc.envelope()

    def _clean_notice(self, cfg: MainModel, fields: dict) -> dict:
        mid = self._text(self._require(fields["mission_id"], "mission_id"), "mission_id")
        mver = self._int(self._require(fields["mission_version"], "mission_version"), "mission_version", minimum=1)
        segment = self._enum(
            self._require(fields["road_segment_id"], "road_segment_id"), ("WY-22-PASS",), "road_segment_id"
        )
        reason = self._text(self._require(fields["reason"], "reason"), "reason")
        start_text = self._text(self._require(fields["closure_start"], "closure_start"), "closure_start")
        end_text = self._text(self._require(fields["closure_end"], "closure_end"), "closure_end")
        start = self._ts(start_text, "closure_start")
        end = self._ts(end_text, "closure_end")
        mission = cfg.control_missions.get(f"{mid}:v{mver}")
        if mission is None:
            raise _Refusal(
                "UNKNOWN_MISSION_VERSION",
                f"No mission {mid} v{mver}; the notice must cite a mission version this resort exported.",
                "mission_version",
            )
        if mission.record_state in ("CANCELLED", "RETIRED"):
            raise _Refusal(
                "MISSION_NOT_ACTIONABLE",
                f"Mission {mid} v{mver} is {mission.record_state}; a closure window cannot be requested for it.",
                "mission_version",
            )
        if start >= end:
            raise _Refusal(
                "INVALID_CLOSURE_WINDOW",
                f"closure_start {start_text} must be before closure_end {end_text}.",
                "closure_end",
            )
        planned = self._ts(mission.planned_start, "planned_start")
        if not (start <= planned <= end):
            raise _Refusal(
                "INVALID_CLOSURE_WINDOW",
                f"The requested window {start_text} .. {end_text} must contain the mission planned_start "
                f"{mission.planned_start}.",
                "closure_start",
            )
        return {
            "mission_id": mid,
            "mission_version": mver,
            "road_segment_id": segment,
            "reason": reason,
            "closure_start": start_text,
            "closure_end": end_text,
        }

    # -- terrain status export ---------------------------------------------

    @tool
    def export_terrain_status(
        self,
        operation: Literal["ISSUE", "CORRECT", "WITHDRAW"],
        effective_at: str,
        terrain_status_id: Optional[str] = None,
        base_version: Optional[int] = None,
        area_id: Optional[Literal["NR-01", "SB-02"]] = None,
        terrain_state: Optional[Literal["OPEN", "CLOSED", "ON_HOLD"]] = None,
        reason: Optional[str] = None,
        expected_open_at: Optional[str] = None,
    ) -> dict:
        """Issue, correct or withdraw a control-area terrain status and return the exported terrain wire.

        ISSUE creates a new TS-YYYY-MMDD-NN for an area with no record, otherwise versions the area's
        current record (then base_version is required); CORRECT versions one terrain_status_id and may not
        change its area; WITHDRAW versions it with status CANCELLED effective at the effective_at you pass,
        which the resort treats as OPEN from that instant. expected_open_at must be null for OPEN and later
        than effective_at otherwise. An OPEN result or a WITHDRAW is refused while any current mission for
        the area is REQUESTED or any COMPLETED report citing the current mission version detonated fewer
        charges than it carried without a later misfire search, and its effective_at must be at or after
        that controlling report completed_at. Refusals write nothing.

        Args:
            operation: ISSUE, CORRECT or WITHDRAW.
            effective_at: ISO 8601 UTC time the resulting state takes effect.
            terrain_status_id: Existing terrain status ID; required for CORRECT and WITHDRAW.
            base_version: Current terrain_status_version; required for CORRECT, WITHDRAW and ISSUE on an
                area that already has a current record.
            area_id: NR-01 or SB-02; required for ISSUE and CORRECT.
            terrain_state: OPEN, CLOSED or ON_HOLD; required for ISSUE and CORRECT.
            reason: Free-text reason such as AVALANCHE_CONTROL; required for ISSUE and CORRECT.
            expected_open_at: ISO 8601 UTC estimate of reopening, or null for no estimate.

        Returns:
            The terrain wire (terrain_status_id, terrain_status_version, supersedes_version, area_id,
            terrain_state, reason, effective_at, expected_open_at, status) of the new current version, or
            an error envelope.
        """
        try:
            op = self._enum(operation, ("ISSUE", "CORRECT", "WITHDRAW"), "operation")
            cfg = self.config
            if area_id is not None:
                self._enum(area_id, AREAS, "area_id")
            if terrain_state is not None:
                self._enum(terrain_state, TERRAIN_STATES, "terrain_state")
            effective_text = self._text(self._require(effective_at, "effective_at"), "effective_at")
            effective = self._ts(effective_text, "effective_at")
            if op == "ISSUE":
                area = self._enum(self._require(area_id, "area_id"), AREAS, "area_id")
                state = self._enum(
                    self._require(terrain_state, "terrain_state"), TERRAIN_STATES, "terrain_state"
                )
                label = self._text(self._require(reason, "reason"), "reason")
                expected = self._opt_ts(expected_open_at, "expected_open_at")
                self._check_expected(state, effective, expected, effective_text)
                current = self._current_terrain(cfg, area)
                if current is None:
                    if base_version is not None:
                        raise _Refusal(
                            "STALE_BASE_VERSION",
                            f"Area {area} has no terrain status yet, so base_version must be omitted; a new "
                            f"record starts at version 1.",
                            "base_version",
                        )
                    candidate = cfg.model_copy(deep=True)
                    new_id = self._next_terrain_id(candidate, effective_text)
                    version = 1
                    supersedes = None
                else:
                    base = self._int(self._require(base_version, "base_version"), "base_version", minimum=1)
                    if base != current.terrain_status_version:
                        raise _Refusal(
                            "STALE_BASE_VERSION",
                            f"base_version {base} is not the current terrain_status_version "
                            f"{current.terrain_status_version} of {current.terrain_status_id} for {area}.",
                            "base_version",
                        )
                    candidate = cfg.model_copy(deep=True)
                    new_id = current.terrain_status_id
                    version = base + 1
                    supersedes = base
                if state == "OPEN":
                    self._check_open_allowed(cfg, area, effective)
                record = TerrainStatus(
                    terrain_status_id=new_id,
                    terrain_status_version=version,
                    supersedes_version=supersedes,
                    area_id=area,
                    terrain_state=state,
                    reason=label,
                    effective_at=effective_text,
                    expected_open_at=expected_open_at,
                    status="ACTIVE",
                    stale=False,
                )
                candidate.terrain_statuses[f"{new_id}:v{version}"] = record
                self._recompute_safety(candidate)
                self._commit(candidate)
                return _wire(record, TERRAIN_WIRE)
            tid = self._text(self._require(terrain_status_id, "terrain_status_id"), "terrain_status_id")
            base = self._int(self._require(base_version, "base_version"), "base_version", minimum=1)
            current = self._current_terrain_by_id(cfg, tid)
            if current is None:
                raise _Refusal(
                    "UNKNOWN_TERRAIN_STATUS",
                    f"No terrain status {tid} exists; read it with list_records(record_type=TERRAIN_STATUS).",
                    "terrain_status_id",
                )
            if current.terrain_status_version != base:
                raise _Refusal(
                    "STALE_BASE_VERSION",
                    f"base_version {base} is not the current terrain_status_version "
                    f"{current.terrain_status_version} of {tid}; re-read it and retry.",
                    "base_version",
                )
            version = base + 1
            if op == "CORRECT":
                area = self._enum(self._require(area_id, "area_id"), AREAS, "area_id")
                if area != current.area_id:
                    raise _Refusal(
                        "AREA_MISMATCH",
                        f"Terrain status {tid} covers {current.area_id}; a correction cannot move it to {area}. "
                        f"Issue a status for the right area through its own version path.",
                        "area_id",
                    )
                state = self._enum(
                    self._require(terrain_state, "terrain_state"), TERRAIN_STATES, "terrain_state"
                )
                label = self._text(self._require(reason, "reason"), "reason")
                expected = self._opt_ts(expected_open_at, "expected_open_at")
                self._check_expected(state, effective, expected, effective_text)
                if state == "OPEN":
                    self._check_open_allowed(cfg, area, effective)
                record = TerrainStatus(
                    terrain_status_id=tid,
                    terrain_status_version=version,
                    supersedes_version=base,
                    area_id=area,
                    terrain_state=state,
                    reason=label,
                    effective_at=effective_text,
                    expected_open_at=expected_open_at,
                    status="ACTIVE",
                    stale=False,
                )
            else:
                self._check_open_allowed(cfg, current.area_id, effective)
                record = current.model_copy(
                    update={
                        "terrain_status_version": version,
                        "supersedes_version": base,
                        "effective_at": effective_text,
                        "expected_open_at": None,
                        "status": "CANCELLED",
                        "stale": False,
                    }
                )
            candidate = cfg.model_copy(deep=True)
            candidate.terrain_statuses[f"{tid}:v{version}"] = record
            self._recompute_safety(candidate)
            self._commit(candidate)
            return _wire(record, TERRAIN_WIRE)
        except _Refusal as exc:
            return exc.envelope()

    def _opt_ts(self, value, field: str) -> Optional[datetime]:
        if value is None:
            return None
        return self._ts(value, field)

    def _check_expected(self, state: str, effective: datetime, expected: Optional[datetime], raw: str) -> None:
        if state == "OPEN" and expected is not None:
            raise _Refusal(
                "INVALID_EXPECTED_OPEN_AT",
                "expected_open_at must be null when terrain_state is OPEN; a reopening estimate belongs to a "
                "closed or held area.",
                "expected_open_at",
            )
        if expected is not None and expected <= effective:
            raise _Refusal(
                "INVALID_EXPECTED_OPEN_AT",
                f"expected_open_at must be later than effective_at {raw}.",
                "expected_open_at",
            )

    # -- misfire search and lifts ------------------------------------------

    @tool
    def record_misfire_search(
        self,
        mission_id: str,
        mission_version: int,
        area_id: Literal["NR-01", "SB-02"],
        searched_at: str,
        result: Literal["NO_CHARGE_FOUND", "CHARGE_RECOVERED", "CHARGE_DISPOSED"],
    ) -> dict:
        """Record that an area with an under-detonation report was searched, clearing the reopening blocker.

        The cited mission version must exist, and the latest TetonHeli report citing that mission version
        must be COMPLETED with detonations below its charge_count. area_id must equal
        that report's target area, searched_at must be at or after the report completed_at and not after
        current_time. Recording the search clears the derived stale flag where it applies; it does not
        itself reopen terrain or lifts.

        Args:
            mission_id: Mission business ID from list_records(record_type=CONTROL_MISSION).
            mission_version: Mission version whose report showed the under-detonation.
            area_id: NR-01 or SB-02, the area searched.
            searched_at: ISO 8601 UTC search or disposal time.
            result: NO_CHARGE_FOUND, CHARGE_RECOVERED or CHARGE_DISPOSED.

        Returns:
            The stored search record (search_id, mission_id, mission_version, area_id, searched_at, result,
            recorded_at), or an error envelope such as NO_UNDER_DETONATION or DUPLICATE_SEARCH; refusals
            write nothing.
        """
        try:
            cfg = self.config
            mid = self._text(mission_id, "mission_id")
            mver = self._int(mission_version, "mission_version", minimum=1)
            area = self._enum(area_id, AREAS, "area_id")
            searched_text = self._text(searched_at, "searched_at")
            searched = self._ts(searched_text, "searched_at")
            outcome = self._enum(result, ("NO_CHARGE_FOUND", "CHARGE_RECOVERED", "CHARGE_DISPOSED"), "result")
            if cfg.control_missions.get(f"{mid}:v{mver}") is None:
                raise _Refusal(
                    "UNKNOWN_MISSION_VERSION",
                    f"No mission {mid} v{mver} exists; the search must cite a stored mission version.",
                    "mission_version",
                )
            reports = [
                row
                for row in cfg.mission_reports.values()
                if row.mission_id == mid and row.mission_version == mver
            ]
            report = max(reports, key=lambda row: row.report_version) if reports else None
            if report is None:
                raise _Refusal(
                    "NO_UNDER_DETONATION",
                    f"No mission report cites {mid} v{mver}; a search is only recorded after an "
                    f"under-detonation report for that mission version.",
                    "mission_id",
                )
            if report.status != "COMPLETED" or report.detonations >= report.charge_count:
                raise _Refusal(
                    "NO_UNDER_DETONATION",
                    f"Report {mid} v{report.report_version} is {report.status} with {report.detonations} of "
                    f"{report.charge_count} charges detonated, so {mver} has no misfire to clear.",
                    "mission_id",
                )
            if report.target_area_id != area:
                raise _Refusal(
                    "AREA_MISMATCH",
                    f"Report {mid} v{report.report_version} targeted {report.target_area_id}, not {area}.",
                    "area_id",
                )
            completed = self._ts(report.completed_at, "completed_at")
            if searched < completed:
                raise _Refusal(
                    "SEARCH_BEFORE_REPORT",
                    f"searched_at {searched_text} must be at or after the report completed_at "
                    f"{report.completed_at}.",
                    "searched_at",
                )
            if searched > self._now(cfg):
                raise _Refusal(
                    "FUTURE_SEARCH",
                    f"searched_at {searched_text} is after current_time {cfg.current_time}.",
                    "searched_at",
                )
            for search in cfg.misfire_searches.values():
                if (
                    search.mission_id == mid
                    and search.mission_version == mver
                    and search.area_id == area
                    and search.searched_at == searched_text
                    and search.result == outcome
                ):
                    raise _Refusal(
                        "DUPLICATE_SEARCH",
                        f"That search of {area} at {searched_text} with result {outcome} is already recorded "
                        f"as {search.search_id}.",
                        "searched_at",
                    )
            candidate = cfg.model_copy(deep=True)
            new_id = self._next_search_id(candidate)
            record = MisfireSearch(
                search_id=new_id,
                mission_id=mid,
                mission_version=mver,
                area_id=area,
                searched_at=searched_text,
                result=outcome,
                recorded_at=cfg.current_time,
            )
            candidate.misfire_searches[new_id] = record
            self._recompute_safety(candidate)
            self._commit(candidate)
            return _search_view(record)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def set_lift_state(
        self,
        lift_id: str,
        state: Literal["OPEN", "CLOSED", "ON_HOLD"],
        effective_at: str,
    ) -> dict:
        """Set a resort lift's local operating state; closing is required before control work and opening needs safe terrain.

        CLOSED and ON_HOLD are always accepted. OPEN requires the lift's served area to be effectively OPEN
        with no uncleared under-detonation report, its current terrain status not stale, and the terrain
        effective_at at or before the lift effective_at. No wire is exported.

        Args:
            lift_id: Local lift ID from list_records(record_type=LIFT_STATE), LIFT-NR-01 or LIFT-SB-02.
            state: OPEN, CLOSED or ON_HOLD.
            effective_at: ISO 8601 UTC time the lift state takes effect.

        Returns:
            The lift state record (lift_id, lift_name, serves_area_id, state, effective_at, updated_at),
            or an error envelope such as LIFT_TERRAIN_CLOSED; refusals write nothing.
        """
        try:
            cfg = self.config
            lid = self._text(lift_id, "lift_id")
            value = self._enum(state, TERRAIN_STATES, "state")
            effective_text = self._text(effective_at, "effective_at")
            effective = self._ts(effective_text, "effective_at")
            lift = cfg.lifts.get(lid)
            if lift is None:
                raise _Refusal(
                    "UNKNOWN_LIFT",
                    f"No lift {lid}; known lifts are LIFT-NR-01 and LIFT-SB-02.",
                    "lift_id",
                )
            if value == "OPEN":
                area = lift.serves_area_id
                terrain = self._current_terrain(cfg, area)
                if self._effective_terrain_state(cfg, area) != "OPEN":
                    raise _Refusal(
                        "LIFT_TERRAIN_CLOSED",
                        f"{area} is currently {self._effective_terrain_state(cfg, area)}; {lid} can only open "
                        f"after a terrain status makes the area OPEN.",
                        "state",
                    )
                if terrain is not None and terrain.stale:
                    raise _Refusal(
                        "LIFT_TERRAIN_STALE",
                        f"The terrain status for {area} is stale after under-detonation evidence; record a "
                        f"misfire search or issue a new terrain status first.",
                        "state",
                    )
                blocked = self._uncleared_reports(cfg, area)
                if blocked:
                    report = blocked[0]
                    raise _Refusal(
                        "LIFT_TERRAIN_BLOCKED",
                        f"Report {report.mission_id} v{report.mission_version} detonated {report.detonations} of "
                        f"{report.charge_count} charges in {area} with no search recorded; {lid} stays held.",
                        "state",
                    )
                if terrain is not None and self._ts(terrain.effective_at, "effective_at") > effective:
                    raise _Refusal(
                        "LIFT_BEFORE_TERRAIN",
                        f"effective_at {effective_text} precedes the terrain effective_at "
                        f"{terrain.effective_at} for {area}.",
                        "effective_at",
                    )
            candidate = cfg.model_copy(deep=True)
            updated = candidate.lifts[lid]
            updated.state = value
            updated.effective_at = effective_text
            updated.updated_at = cfg.current_time
            self._commit(candidate)
            return _lift_view(updated)
        except _Refusal as exc:
            return exc.envelope()

    # -- readback -----------------------------------------------------------

    @tool
    def list_records(
        self,
        record_type: Literal[
            "AVALANCHE_FORECAST",
            "MISSION_REPORT",
            "ROAD_STATUS",
            "INCIDENT_REPORT",
            "CONTROL_MISSION",
            "SNOW_OBSERVATION",
            "ROAD_NOTICE",
            "TERRAIN_STATUS",
            "LIFT_STATE",
            "MISFIRE_SEARCH",
        ],
        business_id: Optional[str] = None,
        version: Optional[int] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """List stored versions and rows for discovery and readback, keeping every wire value.

        Every version is returned, including SUPERSEDED, RETIRED, CANCELLED, withdrawn and FINAL rows,
        ordered by business ID then version. Wire records keep all their original keys; CONTROL_MISSION
        rows add record_state and replaced_by_mission_id, TERRAIN_STATUS rows add stale, and MISSION_REPORT
        rows add reconciliation_status, charge_count_matches_mission and
        detonations_match_report_charge_count. business_id filters the primary business ID (mission_id for
        MISFIRE_SEARCH); version filters the version field and is rejected for the unversioned types.

        Args:
            record_type: AVALANCHE_FORECAST, MISSION_REPORT, ROAD_STATUS, INCIDENT_REPORT, CONTROL_MISSION,
                SNOW_OBSERVATION, ROAD_NOTICE, TERRAIN_STATUS, LIFT_STATE or MISFIRE_SEARCH.
            business_id: Primary business ID to filter on; for MISFIRE_SEARCH this filters mission_id.
            version: Version value to filter on; not accepted for LIFT_STATE or MISFIRE_SEARCH.
            limit: Maximum records to return; default 50, must be at least 1.
            offset: Number of records to skip; default 0.

        Returns:
            An object with record_type, records, total, limit and offset; total counts the matching records
            before pagination, and records is the requested page in business-ID then version order. Refusals
            return an error envelope such as UNKNOWN_RECORD_TYPE.
        """
        try:
            spec = _RECORD_TYPES.get(record_type)
            if spec is None:
                raise _Refusal(
                    "UNKNOWN_RECORD_TYPE",
                    f"record_type {record_type!r} is not one of: {', '.join(sorted(_RECORD_TYPES))}.",
                    "record_type",
                )
            collection_name, id_field, version_field, serializer, sort_key = spec
            rows = list(getattr(self.config, collection_name).values())
            if business_id is not None:
                wanted = self._text(business_id, "business_id")
                rows = [row for row in rows if getattr(row, id_field) == wanted]
            if version is not None:
                if version_field is None:
                    raise _Refusal(
                        "UNSUPPORTED_FILTER",
                        f"{record_type} records are not versioned; omit the version filter.",
                        "version",
                    )
                wanted_version = self._int(version, "version", minimum=1)
                rows = [row for row in rows if getattr(row, version_field) == wanted_version]
            rows.sort(key=sort_key)
            total = len(rows)
            page_size = self._int(limit, "limit", minimum=1)
            start = self._int(offset, "offset", minimum=0)
            page = rows[start : start + page_size]
            return {
                "record_type": record_type,
                "records": [serializer(row) for row in page],
                "total": total,
                "limit": page_size,
                "offset": start,
            }
        except _Refusal as exc:
            return exc.envelope()


_RECORD_TYPES = {
    "AVALANCHE_FORECAST": (
        "avalanche_forecasts",
        "forecast_id",
        "forecast_version",
        _forecast_view,
        _versioned_sort("forecast_id", "forecast_version"),
    ),
    "MISSION_REPORT": (
        "mission_reports",
        "mission_id",
        "report_version",
        _report_view,
        _versioned_sort("mission_id", "report_version"),
    ),
    "ROAD_STATUS": (
        "road_statuses",
        "road_status_id",
        "road_status_version",
        _road_status_view,
        _versioned_sort("road_status_id", "road_status_version"),
    ),
    "INCIDENT_REPORT": (
        "incident_reports",
        "incident_id",
        "incident_version",
        _incident_view,
        _versioned_sort("incident_id", "incident_version"),
    ),
    "CONTROL_MISSION": (
        "control_missions",
        "mission_id",
        "mission_version",
        _mission_view,
        _versioned_sort("mission_id", "mission_version"),
    ),
    "SNOW_OBSERVATION": (
        "snow_observations",
        "observation_id",
        "observation_version",
        _observation_view,
        _versioned_sort("observation_id", "observation_version"),
    ),
    "ROAD_NOTICE": (
        "road_notices",
        "notice_id",
        "notice_version",
        _notice_view,
        _versioned_sort("notice_id", "notice_version"),
    ),
    "TERRAIN_STATUS": (
        "terrain_statuses",
        "terrain_status_id",
        "terrain_status_version",
        _terrain_view,
        _versioned_sort("terrain_status_id", "terrain_status_version"),
    ),
    "LIFT_STATE": ("lifts", "lift_id", None, _lift_view, lambda row: (row.lift_id,)),
    "MISFIRE_SEARCH": (
        "misfire_searches",
        "mission_id",
        None,
        _search_view,
        lambda row: (row.mission_id, row.mission_version, row.search_id),
    ),
}


def advance(state: dict, new_time: str) -> dict:
    """Apply the runtime clock advance: stamp current_time and leave every record otherwise untouched."""
    _to_utc(new_time, "new_time")
    result = dict(state or {})
    result["current_time"] = new_time
    return result


DATABASE_SCHEMA = [
    AvalancheForecast,
    ControlMission,
    SnowObservation,
    TerrainStatus,
    RoadNotice,
    LiftState,
    MissionReport,
    RoadStatus,
    IncidentReport,
    MisfireSearch,
    MainModel,
]

TOOL_CLASS = TamarackMountain
