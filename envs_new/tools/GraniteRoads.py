"""GraniteRoads — Granite County Road Department supervisor workspace (GraniteResponse)."""

import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed vocabularies (from the shared GraniteResponse wire contract)
# ---------------------------------------------------------------------------

MISSION_TYPES = ("ROAD_CLOSURE", "TRAFFIC_CONTROL", "EVACUATION_SUPPORT", "OTHER")
MISSION_STATUSES = ("ASSIGNED", "IN_PROGRESS", "COMPLETE", "CANCELLED")
CLOSURE_STATUSES = ("OPEN", "CLOSED", "RESTRICTED")
ROAD_STATUS_STATUSES = ("ACTIVE", "RETIRED")
TRAFFIC_CONTROL_METHODS = (
    "SIGNING",
    "BARRICADE",
    "SIGNING_AND_BARRICADE",
    "STAFFED_POINT",
    "PILOT_CAR",
)
RESOURCE_CLASSES = (
    "CREW",
    "FLAGGER_TEAM",
    "GRADER",
    "DUMP_TRUCK",
    "WATER_TRUCK",
    "SIGN_TRUCK",
    "BARRICADE_TRAILER",
    "PILOT_CAR",
)
CREW_CLASSES = ("CREW", "FLAGGER_TEAM")
WORK_STATES = ("STAGED", "IN_PLACE", "LIFTED", "CANCELLED")
OPERATIONS = ("INITIAL", "CORRECTION", "REISSUE", "RETIRE")

WIRE_KEYS = [
    "road_status_id",
    "status_version",
    "supersedes_road_status_id",
    "supersedes_version",
    "incident_id",
    "mission_assignment_id",
    "mission_assignment_version",
    "road_segment",
    "closure_status",
    "effective_at",
    "estimated_reopen_at",
    "status",
]

INCIDENT_PATTERN = re.compile(r"^INC-2026-\d{4}$")


# ---------------------------------------------------------------------------
# Refusals
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise _Refusal(code, message, field)


# ---------------------------------------------------------------------------
# Input contract helpers (annotations do not validate at runtime)
# ---------------------------------------------------------------------------


def _req_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _refuse("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
    return value


def _opt_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _req_text(value, field)


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("INVALID_ARGUMENT", f"{field} must be an integer, got {value!r}", field)
    if minimum is not None and value < minimum:
        _refuse("INVALID_ARGUMENT", f"{field} must be at least {minimum}, got {value}", field)
    return value


def _opt_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _req_int(value, field, minimum)


def _req_enum(value, allowed, field: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        _refuse(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}",
            field,
        )
    return value


def _opt_enum(value, allowed, field: str) -> Optional[str]:
    if value is None:
        return None
    return _req_enum(value, allowed, field)


def _req_str_list(value, field: str) -> List[str]:
    if not isinstance(value, list):
        _refuse("INVALID_ARGUMENT", f"{field} must be a list of strings", field)
    seen = []
    for item in value:
        if not isinstance(item, str) or not item.strip():
            _refuse("INVALID_ARGUMENT", f"{field} must contain non-empty strings", field)
        if item in seen:
            _refuse("INVALID_ARGUMENT", f"{field} contains {item!r} more than once", field)
        seen.append(item)
    return list(value)


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        _refuse("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 timestamp string", field)
    text = value.strip()
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        _refuse(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 timestamp such as 2026-07-20T15:00:00Z; got {value!r}",
            field,
        )
    if parsed.tzinfo is None:
        _refuse(
            "INVALID_TIMESTAMP",
            f"{field} must carry a UTC designator or offset (e.g. 2026-07-20T15:00:00Z); got {value!r}",
            field,
        )
    return parsed.astimezone(timezone.utc)


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Agency(BaseModel):
    agency_id: str = Field(description="Shared agency reference ID, e.g. GCRD or GCEOC.")
    name: str = Field(description="Full agency name.")


class RoadSegment(BaseModel):
    road_segment: str = Field(description="Stable road-log code such as CR-12 MP 3.0-6.0.")
    road_name: str = Field(description="County or forest road name.")
    begin_milepost: float = Field(description="Beginning milepost of the segment.")
    end_milepost: float = Field(description="Ending milepost of the segment.")
    surface: str = Field(description="Surface type used for operator orientation.")
    lanes: int = Field(description="Number of lanes on the segment.")
    maintained_by: str = Field(description="Maintaining agency ID, normally GCRD.")
    jurisdiction: str = Field(description="County or forest jurisdiction.")
    latitude: float = Field(description="WGS84 latitude of the segment limits.")
    longitude: float = Field(description="WGS84 longitude of the segment limits.")


class RoadResource(BaseModel):
    resource_id: str = Field(description="Local crew or equipment identifier.")
    resource_class: Literal[
        "CREW",
        "FLAGGER_TEAM",
        "GRADER",
        "DUMP_TRUCK",
        "WATER_TRUCK",
        "SIGN_TRUCK",
        "BARRICADE_TRAILER",
        "PILOT_CAR",
    ] = Field(description="Inventory class of the resource.")
    home_yard: str = Field(description="Home yard or depot for the resource.")
    shift: str = Field(description="Assigned shift label such as DAY or NIGHT.")
    flagger_certified: bool = Field(
        description="True when the crew or flagger team can staff a required traffic-control point."
    )
    availability_status: Literal["AVAILABLE", "ASSIGNED", "OUT_OF_SERVICE"] = Field(
        description="AVAILABLE, ASSIGNED while held by an open closure task, or OUT_OF_SERVICE."
    )


class ReceivedMissionAssignment(BaseModel):
    mission_assignment_id: str = Field(
        description="Business identity of the EOC mission wire; fixes incident_id, assigned_agency_id and mission_type."
    )
    assignment_version: int = Field(
        ge=1, description="Version integer starting at 1; the highest version under the ID is current."
    )
    supersedes_mission_assignment_id: Optional[str] = Field(
        default=None, description="Prior mission ID named only by a version-1 reissue; null otherwise."
    )
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior mission version named by a reissue; null when the ID is null."
    )
    incident_id: str = Field(description="Granite County incident identifier from the wire.")
    assigned_agency_id: str = Field(description="Must be GCRD for this workspace.")
    mission_type: Literal["ROAD_CLOSURE", "TRAFFIC_CONTROL", "EVACUATION_SUPPORT", "OTHER"] = Field(
        description="Mission type from the wire; a fixed identity field."
    )
    location: str = Field(description="Free-text location from the EOC wire.")
    start_time: str = Field(description="Planned start timestamp in ISO 8601 UTC.")
    end_time: Optional[str] = Field(
        default=None, description="Planned end timestamp in ISO 8601 UTC; null means no planned end."
    )
    source_resource_request_id: Optional[str] = Field(
        default=None, description="Peer resource-request ID preserved as received; null when none."
    )
    source_resource_request_version: Optional[int] = Field(
        default=None,
        description="Peer resource-request version preserved as received; null when the ID is null.",
    )
    status: Literal["ASSIGNED", "IN_PROGRESS", "COMPLETE", "CANCELLED"] = Field(
        description="Mission status from the wire."
    )
    received_at: str = Field(description="Local receipt timestamp equal to current_time at import.")
    is_current: bool = Field(
        default=False, description="True only for the highest stored version when its chain is complete and it is not superseded."
    )
    hold_reason: Optional[Literal["PREDECESSOR_VERSION_MISSING", "SUPERSEDES_MISMATCH"]] = Field(
        default=None, description="Why the record is held rather than current; null when not held."
    )
    required_predecessor_version: Optional[int] = Field(
        default=None, description="Version still needed to complete the chain or match the held predecessor."
    )
    superseded_by_mission_assignment_id: Optional[str] = Field(
        default=None, description="New mission ID when a valid reissue replaces this ID; null otherwise."
    )


class ClosureTask(BaseModel):
    task_id: str = Field(description="Generated local work identifier.")
    mission_assignment_id: str = Field(description="Mission authorization used for the task.")
    mission_assignment_version: int = Field(
        ge=1, description="Frozen mission version cited by road-status exports."
    )
    incident_id: str = Field(description="Incident ID copied from the mission version at task creation.")
    road_segment: str = Field(description="Stable road-log segment code from RoadSegment.")
    mission_type: Literal["ROAD_CLOSURE", "TRAFFIC_CONTROL", "EVACUATION_SUPPORT", "OTHER"] = Field(
        description="Mission type copied from the frozen mission version."
    )
    planned_start_time: str = Field(description="Planned start copied from the mission start_time.")
    planned_end_time: Optional[str] = Field(
        default=None, description="Planned end copied from the mission end_time; null means no planned end."
    )
    assigned_crew_id: str = Field(description="RoadResource ID for the assigned crew or flagger team.")
    assigned_equipment_ids: List[str] = Field(
        default_factory=list, description="RoadResource IDs for assigned non-crew equipment."
    )
    traffic_control_method: Literal[
        "SIGNING", "BARRICADE", "SIGNING_AND_BARRICADE", "STAFFED_POINT", "PILOT_CAR"
    ] = Field(description="Traffic-control method used for the work.")
    work_state: Literal["STAGED", "IN_PLACE", "LIFTED", "CANCELLED"] = Field(
        description="STAGED, IN_PLACE, LIFTED or CANCELLED."
    )
    placed_at: Optional[str] = Field(
        default=None, description="Actual placement timestamp, used as effective_at for a road status."
    )
    lifted_at: Optional[str] = Field(
        default=None, description="Actual lift timestamp; required before terminal retirement."
    )
    road_status_id: Optional[str] = Field(
        default=None, description="Live road-status ID reporting this task; null before export."
    )
    created_at: str = Field(description="Local task creation timestamp equal to current_time at creation.")


class RoadStatusReport(BaseModel):
    road_status_id: str = Field(
        description="Business identity of the road-status wire; fixes incident_id, mission_assignment_id and road_segment."
    )
    status_version: int = Field(ge=1, description="Version integer starting at 1; highest under the ID is current.")
    supersedes_road_status_id: Optional[str] = Field(
        default=None, description="Prior road_status_id named by a reissue at version 1; null otherwise."
    )
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior road-status version named by a reissue; null when the ID is null."
    )
    incident_id: str = Field(description="Incident ID cited by the status; a fixed identity field.")
    mission_assignment_id: str = Field(description="Mission authorization cited; a fixed identity field.")
    mission_assignment_version: int = Field(
        ge=1, description="Frozen mission version under which the work was performed."
    )
    road_segment: str = Field(description="Road-log segment code; a fixed identity field.")
    closure_status: Literal["OPEN", "CLOSED", "RESTRICTED"] = Field(
        description="OPEN, CLOSED or RESTRICTED; a terminal lift carries OPEN."
    )
    effective_at: str = Field(description="Actual closure effective timestamp, fixed under the road_status_id.")
    estimated_reopen_at: Optional[str] = Field(
        default=None, description="Planned reopen timestamp; null means unknown."
    )
    status: Literal["ACTIVE", "RETIRED"] = Field(description="ACTIVE or RETIRED; RETIRED is the terminal lift state.")
    exported_at: str = Field(description="Local export timestamp equal to current_time at emission.")
    is_current: bool = Field(
        default=True, description="True for the highest version under an ID with no successor reissue."
    )
    superseded_by_road_status_id: Optional[str] = Field(
        default=None, description="New road-status ID when a reissue replaces this ID; null otherwise."
    )
    task_id: str = Field(description="Local ClosureTask linked to this report.")


class MissionSupersession(BaseModel):
    """Durable retirement evidence for one mission ID superseded by a valid version-1 reissue."""

    predecessor_mission_assignment_id: str = Field(
        description="Mission ID retired by the reissue; a retired mission ID never becomes current again."
    )
    successor_mission_assignment_id: str = Field(
        description="Mission ID of the valid reissue that retired the predecessor."
    )
    predecessor_version: int = Field(
        ge=1,
        description=(
            "Predecessor version the reissue named and matched at retirement; frozen so a later stale "
            "version arriving under the retired ID cannot invalidate the successor."
        ),
    )


def _default_agencies() -> Dict[str, Agency]:
    rows = [
        ("GCC911", "Granite County 911 Communications"),
        ("GCEOC", "Granite County Emergency Operations Center"),
        ("GNFD", "Granite Fire Rescue District"),
        ("GCEMS", "Granite Ambulance Service"),
        ("GCRD", "Granite County Road Department"),
        ("GRMC", "Granite Regional Medical Center"),
        ("GCSHL", "Granite County Shelter Team"),
    ]
    return {key: Agency(agency_id=key, name=name) for key, name in rows}


def _default_road_segments() -> Dict[str, RoadSegment]:
    rows = [
        ("CR-12 MP 0.0-3.0", "County Road 12", 0.0, 3.0, "GRAVEL", 2, "COUNTY", 46.8271, -113.9622),
        ("CR-12 MP 3.0-6.0", "County Road 12", 3.0, 6.0, "GRAVEL", 2, "COUNTY", 46.8123, -113.9475),
        ("CR-7 MP 1.0-4.5", "County Road 7", 1.0, 4.5, "GRAVEL", 2, "COUNTY", 46.7849, -113.8891),
        ("CR-15 MP 2.0-5.0", "County Road 15", 2.0, 5.0, "PAVED", 2, "COUNTY", 46.7502, -113.9204),
        ("CR-31 MP 0.0-2.0", "County Road 31", 0.0, 2.0, "GRAVEL", 2, "COUNTY", 46.8010, -113.8712),
        ("FR-158 MP 0.0-7.2", "Forest Road 158", 0.0, 7.2, "GRAVEL", 1, "FOREST", 46.7455, -113.7013),
    ]
    out: Dict[str, RoadSegment] = {}
    for code, name, begin, end, surface, lanes, juris, lat, lon in rows:
        out[code] = RoadSegment(
            road_segment=code,
            road_name=name,
            begin_milepost=begin,
            end_milepost=end,
            surface=surface,
            lanes=lanes,
            maintained_by="GCRD",
            jurisdiction=juris,
            latitude=lat,
            longitude=lon,
        )
    return out


def _default_resources() -> Dict[str, RoadResource]:
    rows = [
        ("RD-CREW-1", "CREW", "County Yard - Philipsburg", "DAY", True),
        ("RD-CREW-2", "CREW", "County Yard - Philipsburg", "NIGHT", True),
        ("RD-CREW-3", "CREW", "County Yard - Drummond", "DAY", False),
        ("RD-FLAG-1", "FLAGGER_TEAM", "County Yard - Philipsburg", "DAY", True),
        ("RD-BAR-1", "BARRICADE_TRAILER", "County Yard - Philipsburg", "DAY", False),
        ("RD-SIGN-1", "SIGN_TRUCK", "County Yard - Philipsburg", "DAY", False),
        ("RD-GR-1", "GRADER", "County Yard - Drummond", "DAY", False),
        ("RD-DT-2", "DUMP_TRUCK", "County Yard - Drummond", "DAY", False),
        ("RD-WT-1", "WATER_TRUCK", "County Yard - Drummond", "DAY", False),
        ("RD-PC-1", "PILOT_CAR", "County Yard - Philipsburg", "DAY", False),
    ]
    out: Dict[str, RoadResource] = {}
    for rid, rclass, yard, shift, certified in rows:
        out[rid] = RoadResource(
            resource_id=rid,
            resource_class=rclass,
            home_yard=yard,
            shift=shift,
            flagger_certified=certified,
            availability_status="AVAILABLE",
        )
    return out


class GraniteRoadsConfig(BaseModel):
    """Complete GraniteRoads state: received wires, local work and outbound statuses."""

    current_time: str = Field(
        default="2026-07-20T14:06:00+00:00",
        description="Runtime-owned clock; every local timestamp is stamped from it.",
    )
    agencies: Dict[str, Agency] = Field(
        default_factory=_default_agencies, description="Shared static agency lookup keyed by agency_id."
    )
    road_segments: Dict[str, RoadSegment] = Field(
        default_factory=_default_road_segments,
        description="Granite County road-log reference rows keyed by road_segment code.",
    )
    resources: Dict[str, RoadResource] = Field(
        default_factory=_default_resources,
        description="Local crew and equipment inventory keyed by resource_id.",
    )
    mission_assignments: Dict[str, ReceivedMissionAssignment] = Field(
        default_factory=dict,
        description="Imported EOC mission-assignment wire versions keyed by '<mission_assignment_id>::<assignment_version>'.",
    )
    mission_supersessions: Dict[str, MissionSupersession] = Field(
        default_factory=dict,
        description=(
            "Durable retirement evidence keyed by predecessor mission ID, recorded when a valid "
            "version-1 reissue supersedes the predecessor's then-highest version; a retired mission "
            "ID never becomes current again."
        ),
    )
    closure_tasks: Dict[str, ClosureTask] = Field(
        default_factory=dict, description="Local closure and traffic-control work records keyed by task_id."
    )
    road_statuses: Dict[str, RoadStatusReport] = Field(
        default_factory=dict,
        description="Exported road-status wire versions keyed by '<road_status_id>::<status_version>'.",
    )
    task_seq: int = Field(default=0, ge=0, description="Last issued local closure-task sequence number.")
    road_status_seq: int = Field(default=0, ge=0, description="Last issued road-status sequence number.")


DATABASE_SCHEMA = [
    Agency,
    RoadSegment,
    RoadResource,
    ReceivedMissionAssignment,
    MissionSupersession,
    ClosureTask,
    RoadStatusReport,
    GraniteRoadsConfig,
]


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants for Seed / Advance
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/agencies", "/road_segments", "/resources"],
    "advance": [],
    "protected": [
        "/current_time",
        "/task_seq",
        "/road_status_seq",
        "/mission_assignments",
        "/mission_supersessions",
        "/closure_tasks",
        "/road_statuses",
    ],
    "collections": {
        "/agencies": {"key": "agency_id"},
        "/road_segments": {"key": "road_segment"},
        "/resources": {"key": "resource_id"},
        "/closure_tasks": {
            "key": "task_id",
            "counter": "/task_seq",
            "counter_pattern": r"^CT-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the cross-record links and resource custody a Seed/Advance edit could break."""
    segments = after.get("road_segments") or {}
    resources = after.get("resources") or {}
    missions = after.get("mission_assignments") or {}
    tasks = after.get("closure_tasks") or {}
    statuses = after.get("road_statuses") or {}
    before_tasks = before.get("closure_tasks") or {}

    supersessions = after.get("mission_supersessions") or {}
    mission_ids = sorted({rec.get("mission_assignment_id") for rec in missions.values()})
    for predecessor_id in sorted(supersessions):
        evidence = supersessions[predecessor_id] or {}
        successor_id = evidence.get("successor_mission_assignment_id")
        if successor_id not in mission_ids:
            raise ValueError(
                f"mission_supersessions maps {predecessor_id!r} to {successor_id!r}, which is not a stored "
                f"mission ID; accepted successor IDs are {mission_ids}"
            )
        for rec in missions.values():
            if rec.get("mission_assignment_id") == predecessor_id and rec.get("is_current"):
                raise ValueError(
                    f"mission {predecessor_id!r} version {rec.get('assignment_version')!r} is marked current "
                    f"while mission_supersessions retires it in favour of {successor_id!r}; a retired mission ID "
                    f"never becomes current again"
                )

    open_holders: Dict[str, List[str]] = {}
    for tid in sorted(tasks):
        task = tasks[tid]
        segment = task.get("road_segment")
        if segment not in segments:
            raise ValueError(
                f"ClosureTask {tid} field road_segment is {segment!r}, which is not in the road log; "
                f"accepted segments are {sorted(segments)}"
            )
        mission_key = _mission_key(
            task.get("mission_assignment_id", ""), task.get("mission_assignment_version", 0)
        )
        if mission_key not in missions:
            raise ValueError(
                f"ClosureTask {tid} field mission_assignment_id/mission_assignment_version cites "
                f"{task.get('mission_assignment_id')!r} version {task.get('mission_assignment_version')!r}, "
                f"which is not stored; import that exact mission version first"
            )
        if tid not in before_tasks and task.get("work_state") in ("STAGED", "IN_PLACE"):
            authorized = [
                rec
                for rec in missions.values()
                if rec.get("mission_assignment_id") == task.get("mission_assignment_id")
                and rec.get("is_current")
                and rec.get("status") in ("ASSIGNED", "IN_PROGRESS")
            ]
            if not authorized:
                raise ValueError(
                    f"ClosureTask {tid} cites mission {task.get('mission_assignment_id')!r}, which has no "
                    f"current version with status ASSIGNED or IN_PROGRESS; a new task needs current authorization"
                )
        if task.get("work_state") in ("STAGED", "IN_PLACE"):
            held = [task.get("assigned_crew_id")] + list(task.get("assigned_equipment_ids") or [])
            for rid in held:
                open_holders.setdefault(rid, []).append(tid)

    for rid in sorted(open_holders):
        holders = open_holders[rid]
        if len(holders) > 1:
            raise ValueError(
                f"RoadResource {rid} is held by more than one open ClosureTask ({', '.join(holders)}); "
                f"a resource may serve only one STAGED or IN_PLACE task"
            )
        if rid not in resources:
            raise ValueError(
                f"RoadResource {rid} referenced by ClosureTask {holders[0]} is not in the resource inventory; "
                f"accepted resource IDs are {sorted(resources)}"
            )
        if resources[rid].get("availability_status") != "ASSIGNED":
            raise ValueError(
                f"RoadResource {rid} is {resources[rid].get('availability_status')!r} while ClosureTask "
                f"{holders[0]} is open; an open task requires availability_status 'ASSIGNED'"
            )

    for rid in sorted(resources):
        if resources[rid].get("availability_status") == "ASSIGNED" and rid not in open_holders:
            raise ValueError(
                f"RoadResource {rid} is ASSIGNED but no STAGED or IN_PLACE ClosureTask holds it; "
                f"use 'AVAILABLE' when the task is LIFTED or CANCELLED"
            )

    groups: Dict[str, List[dict]] = {}
    for skey in sorted(statuses):
        rec = statuses[skey]
        groups.setdefault(rec.get("road_status_id"), []).append(rec)
        if rec.get("road_segment") not in segments:
            raise ValueError(
                f"RoadStatusReport {rec.get('road_status_id')} field road_segment is {rec.get('road_segment')!r}, "
                f"which is not in the road log; accepted segments are {sorted(segments)}"
            )
        if rec.get("task_id") not in tasks:
            raise ValueError(
                f"RoadStatusReport {rec.get('road_status_id')} version {rec.get('status_version')} cites "
                f"ClosureTask {rec.get('task_id')!r}, which does not exist"
            )
        if rec.get("supersedes_road_status_id") is not None and rec.get("status_version") != 1:
            raise ValueError(
                f"RoadStatusReport {rec.get('road_status_id')} version {rec.get('status_version')} sets "
                f"supersedes fields; only a version-1 reissue may name a predecessor"
            )

    active_slots: Dict[tuple, str] = {}
    for rid in sorted(groups):
        recs = sorted(groups[rid], key=lambda r: r.get("status_version", 0))
        versions = [r.get("status_version") for r in recs]
        if versions != list(range(1, len(recs) + 1)):
            raise ValueError(
                f"RoadStatusReport {rid} versions {versions} are not a contiguous chain starting at 1"
            )
        first = recs[0]
        for rec in recs[1:]:
            for field in (
                "incident_id",
                "mission_assignment_id",
                "mission_assignment_version",
                "road_segment",
                "effective_at",
            ):
                if rec.get(field) != first.get(field):
                    raise ValueError(
                        f"RoadStatusReport {rid} version {rec.get('status_version')} changes fixed field {field} "
                        f"from {first.get(field)!r} to {rec.get(field)!r}; retire-and-reissue under a new "
                        f"road_status_id instead"
                    )
        current_rows = [r for r in recs if r.get("is_current")]
        if len(current_rows) > 1:
            raise ValueError(
                f"RoadStatusReport {rid} marks {len(current_rows)} versions current; only the highest "
                f"status_version may be current"
            )
        if current_rows and current_rows[0].get("status") == "ACTIVE":
            slot = (
                current_rows[0].get("mission_assignment_id"),
                current_rows[0].get("road_segment"),
            )
            if slot in active_slots:
                raise ValueError(
                    f"RoadStatusReports {active_slots[slot]} and {rid} are both current ACTIVE for mission "
                    f"{slot[0]!r} on {slot[1]!r}; only one live ID may report that mission and segment"
                )
            active_slots[slot] = rid


def advance(state: dict, new_time: str) -> dict:
    """Runtime clock advance; no road-status effect is applied ahead of its stated event."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _mission_key(mission_assignment_id: str, assignment_version: int) -> str:
    return f"{mission_assignment_id}::{assignment_version}"


def _status_key(road_status_id: str, status_version: int) -> str:
    return f"{road_status_id}::{status_version}"


def _mission_groups(missions: Dict[str, dict]) -> Dict[str, List[dict]]:
    groups: Dict[str, List[dict]] = {}
    for key in sorted(missions):
        rec = missions[key]
        groups.setdefault(rec["mission_assignment_id"], []).append(rec)
    for recs in groups.values():
        recs.sort(key=lambda r: r["assignment_version"])
    return groups


def _recompute_mission_currentness(state: dict) -> None:
    """Apply the shared highest-version / chain / reissue currentness policy.

    Supersession is durable: every valid reissue records its predecessor -> successor pair in
    state["mission_supersessions"], together with the predecessor version the reissue named at that
    moment, and that frozen evidence is re-applied on every recompute, so a stale version arriving
    later under an already retired mission ID is held instead of reviving the predecessor or
    demoting the valid successor.
    """
    groups = _mission_groups(state["mission_assignments"])
    durable: Dict[str, dict] = {
        key: dict(value) for key, value in (state.get("mission_supersessions") or {}).items()
    }
    valid_candidates: Dict[str, Optional[dict]] = {}

    for mission_id in sorted(groups):
        recs = groups[mission_id]
        versions = {r["assignment_version"] for r in recs}
        highest = max(versions)
        for rec in recs:
            rec["is_current"] = False
            rec["hold_reason"] = None
            rec["required_predecessor_version"] = None
            rec["superseded_by_mission_assignment_id"] = None
        candidate = recs[-1]
        valid_candidates[mission_id] = None

        if mission_id in durable:
            candidate["hold_reason"] = "SUPERSEDES_MISMATCH"
            candidate["superseded_by_mission_assignment_id"] = durable[mission_id]
            continue

        missing = None
        for version in range(1, highest + 1):
            if version not in versions:
                missing = version
                break

        valid = False
        if missing is not None:
            candidate["hold_reason"] = "PREDECESSOR_VERSION_MISSING"
            candidate["required_predecessor_version"] = missing
        else:
            first = next(r for r in recs if r["assignment_version"] == 1)
            target_id = first["supersedes_mission_assignment_id"]
            target_version = first["supersedes_version"]
            if target_id is None:
                valid = True
            else:
                predecessor = groups.get(target_id)
                if predecessor is None:
                    candidate["hold_reason"] = "PREDECESSOR_VERSION_MISSING"
                    candidate["required_predecessor_version"] = target_version
                else:
                    evidence = durable.get(target_id)
                    if evidence is not None:
                        # Supersession is durable: the predecessor version the reissue named is frozen
                        # at retirement, so a stale version arriving later under the retired ID is
                        # held itself and can never invalidate the already-current successor.
                        frozen_version = evidence["predecessor_version"]
                        if (
                            evidence["successor_mission_assignment_id"] != mission_id
                            or frozen_version != target_version
                        ):
                            candidate["hold_reason"] = "SUPERSEDES_MISMATCH"
                            candidate["required_predecessor_version"] = frozen_version
                        else:
                            valid = True
                    else:
                        predecessor_max = max(r["assignment_version"] for r in predecessor)
                        if predecessor_max != target_version:
                            candidate["hold_reason"] = "SUPERSEDES_MISMATCH"
                            candidate["required_predecessor_version"] = predecessor_max
                        else:
                            valid = True
        if valid:
            candidate["is_current"] = True
            valid_candidates[mission_id] = candidate

    for mission_id in sorted(valid_candidates):
        rec = valid_candidates[mission_id]
        if rec is None:
            continue
        predecessor_id = rec["supersedes_mission_assignment_id"]
        if (
            predecessor_id
            and predecessor_id != mission_id
            and predecessor_id in groups
            and predecessor_id not in durable
        ):
            durable[predecessor_id] = MissionSupersession(
                predecessor_mission_assignment_id=predecessor_id,
                successor_mission_assignment_id=mission_id,
                predecessor_version=int(rec["supersedes_version"]),
            ).model_dump()

    for predecessor_id in sorted(durable):
        new_id = durable[predecessor_id]["successor_mission_assignment_id"]
        recs = groups.get(predecessor_id) or []
        for rec in recs:
            rec["is_current"] = False
            rec["superseded_by_mission_assignment_id"] = new_id
            rec["required_predecessor_version"] = None
        if recs and recs[-1]["hold_reason"] is None:
            recs[-1]["hold_reason"] = "SUPERSEDES_MISMATCH"

    state["mission_supersessions"] = durable


def _current_mission(state: dict, mission_assignment_id: str) -> Optional[dict]:
    for key in sorted(state["mission_assignments"]):
        rec = state["mission_assignments"][key]
        if rec["mission_assignment_id"] == mission_assignment_id and rec["is_current"]:
            return rec
    return None


def _authorizing_mission(state: dict, mission_assignment_id: str) -> dict:
    rec = _current_mission(state, mission_assignment_id)
    if rec is None:
        _refuse(
            "MISSION_NOT_CURRENT",
            f"Mission assignment {mission_assignment_id!r} has no current version in this workspace; it may "
            f"still be held for a missing predecessor or retired by a reissue. Import the EOC mission version "
            f"(or the missing predecessor) and cite the current authorizing mission ID",
            "mission_assignment_id",
        )
    if rec["status"] in ("CANCELLED", "COMPLETE"):
        _refuse(
            "MISSION_NOT_AUTHORIZING",
            f"Mission assignment {mission_assignment_id!r} current version {rec['assignment_version']} has "
            f"status {rec['status']}; only ASSIGNED or IN_PROGRESS authorizes new GCRD work",
            "mission_assignment_id",
        )
    return rec


def _current_status(state: dict, road_status_id: str) -> Optional[dict]:
    for key in sorted(state["road_statuses"]):
        rec = state["road_statuses"][key]
        if rec["road_status_id"] == road_status_id and rec["is_current"]:
            return rec
    return None


def _recompute_status_currentness(state: dict) -> None:
    groups: Dict[str, List[dict]] = {}
    for key in sorted(state["road_statuses"]):
        rec = state["road_statuses"][key]
        groups.setdefault(rec["road_status_id"], []).append(rec)

    superseded: Dict[str, str] = {}
    for road_status_id in sorted(groups):
        recs = groups[road_status_id]
        recs.sort(key=lambda r: r["status_version"])
        for rec in recs:
            rec["is_current"] = False
            rec["superseded_by_road_status_id"] = None
        recs[-1]["is_current"] = True
        for rec in recs:
            if rec["status_version"] == 1 and rec["supersedes_road_status_id"]:
                predecessor = rec["supersedes_road_status_id"]
                if predecessor in groups and predecessor not in superseded:
                    superseded[predecessor] = road_status_id

    for predecessor in sorted(superseded):
        successor = superseded[predecessor]
        for rec in groups[predecessor]:
            rec["is_current"] = False
            rec["superseded_by_road_status_id"] = successor


def _next_task_id(state: dict) -> tuple:
    year = state["current_time"][0:4]
    number = int(state["task_seq"])
    taken = {rec["task_id"] for rec in state["closure_tasks"].values()}
    while True:
        number += 1
        candidate = f"CT-{year}-{number:04d}"
        if candidate not in taken:
            return candidate, number


def _next_status_id(state: dict) -> tuple:
    year = state["current_time"][0:4]
    number = int(state["road_status_seq"])
    taken = {rec["road_status_id"] for rec in state["road_statuses"].values()}
    while True:
        number += 1
        candidate = f"RS-{year}-{number:04d}"
        if candidate not in taken:
            return candidate, number


def _validate_assignment(state: dict, mission_type: str, method: str, crew_id: str, equipment_ids: List[str]) -> None:
    crew = state["resources"].get(crew_id)
    if crew is None:
        _refuse(
            "RESOURCE_NOT_FOUND",
            f"crew_id {crew_id!r} is not a Granite County road resource; read list_reference_data for valid IDs",
            "crew_id",
        )
    if crew["resource_class"] not in CREW_CLASSES:
        _refuse(
            "RESOURCE_CLASS_INVALID",
            f"crew_id {crew_id!r} has resource_class {crew['resource_class']}; assign a CREW or FLAGGER_TEAM resource",
            "crew_id",
        )
    if crew_id in equipment_ids:
        _refuse(
            "RESOURCE_CLASS_INVALID",
            f"Resource {crew_id!r} cannot be both the assigned crew and an equipment entry",
            "equipment_ids",
        )

    classes: List[str] = []
    for rid in equipment_ids:
        resource = state["resources"].get(rid)
        if resource is None:
            _refuse(
                "RESOURCE_NOT_FOUND",
                f"equipment_ids entry {rid!r} is not a Granite County road resource; read list_reference_data",
                "equipment_ids",
            )
        if resource["resource_class"] in CREW_CLASSES:
            _refuse(
                "RESOURCE_CLASS_INVALID",
                f"equipment_ids entry {rid!r} is a {resource['resource_class']} resource; equipment must be a "
                f"non-crew class such as SIGN_TRUCK or BARRICADE_TRAILER",
                "equipment_ids",
            )
        classes.append(resource["resource_class"])

    if method == "STAFFED_POINT" and not crew["flagger_certified"]:
        _refuse(
            "FLAGGER_NOT_CERTIFIED",
            f"traffic_control_method STAFFED_POINT requires a flagger-certified crew; {crew_id!r} is not certified",
            "crew_id",
        )
    if method == "SIGNING" and "SIGN_TRUCK" not in classes:
        _refuse(
            "METHOD_ASSET_MISSING",
            f"traffic_control_method SIGNING requires a SIGN_TRUCK in equipment_ids",
            "equipment_ids",
        )
    if method == "BARRICADE" and "BARRICADE_TRAILER" not in classes:
        _refuse(
            "METHOD_ASSET_MISSING",
            f"traffic_control_method BARRICADE requires a BARRICADE_TRAILER in equipment_ids",
            "equipment_ids",
        )
    if method == "SIGNING_AND_BARRICADE" and not (
        "SIGN_TRUCK" in classes and "BARRICADE_TRAILER" in classes
    ):
        _refuse(
            "METHOD_ASSET_MISSING",
            "traffic_control_method SIGNING_AND_BARRICADE requires both a SIGN_TRUCK and a "
            "BARRICADE_TRAILER in equipment_ids",
            "equipment_ids",
        )
    if method == "PILOT_CAR" and "PILOT_CAR" not in classes:
        _refuse(
            "METHOD_ASSET_MISSING",
            "traffic_control_method PILOT_CAR requires a PILOT_CAR in equipment_ids",
            "equipment_ids",
        )
    if mission_type == "TRAFFIC_CONTROL" and method not in ("STAFFED_POINT", "PILOT_CAR"):
        _refuse(
            "METHOD_NOT_ALLOWED",
            f"a TRAFFIC_CONTROL mission requires traffic_control_method STAFFED_POINT or PILOT_CAR; got {method}",
            "traffic_control_method",
        )


def _require_signing_for_closed(state: dict, task: dict, closure_status: str) -> None:
    if closure_status != "CLOSED":
        return
    method = task["traffic_control_method"]
    if method not in ("SIGNING", "BARRICADE", "SIGNING_AND_BARRICADE"):
        _refuse(
            "CLOSURE_METHOD_INSUFFICIENT",
            f"closure_status CLOSED requires signing or barricading in place; closure task {task['task_id']} "
            f"uses {method}",
            "closure_status",
        )
    classes = [
        state["resources"][rid]["resource_class"]
        for rid in task["assigned_equipment_ids"]
        if rid in state["resources"]
    ]
    if method == "SIGNING" and "SIGN_TRUCK" not in classes:
        _refuse(
            "CLOSURE_ASSET_MISSING",
            f"closure task {task['task_id']} uses SIGNING but no SIGN_TRUCK is currently assigned",
            "equipment_ids",
        )
    if method == "BARRICADE" and "BARRICADE_TRAILER" not in classes:
        _refuse(
            "CLOSURE_ASSET_MISSING",
            f"closure task {task['task_id']} uses BARRICADE but no BARRICADE_TRAILER is currently assigned",
            "equipment_ids",
        )
    if method == "SIGNING_AND_BARRICADE" and not (
        "SIGN_TRUCK" in classes and "BARRICADE_TRAILER" in classes
    ):
        _refuse(
            "CLOSURE_ASSET_MISSING",
            f"closure task {task['task_id']} uses SIGNING_AND_BARRICADE but no longer holds both a SIGN_TRUCK "
            f"and a BARRICADE_TRAILER",
            "equipment_ids",
        )


def _check_single_active(state: dict, mission_assignment_id: str, road_segment: str, exclude_id: Optional[str]) -> None:
    for key in sorted(state["road_statuses"]):
        rec = state["road_statuses"][key]
        if not rec["is_current"] or rec["status"] != "ACTIVE":
            continue
        if rec["mission_assignment_id"] != mission_assignment_id or rec["road_segment"] != road_segment:
            continue
        if exclude_id is not None and rec["road_status_id"] == exclude_id:
            continue
        _refuse(
            "ACTIVE_STATUS_EXISTS",
            f"road status {rec['road_status_id']} version {rec['status_version']} is already the current ACTIVE "
            f"status for mission {mission_assignment_id} on {road_segment!r}; correct or reissue that ID instead",
            "road_segment",
        )


def _wire(report: dict) -> dict:
    return {key: report[key] for key in WIRE_KEYS}


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class GraniteRoads:
    """Granite County Road Department supervisor workspace for the 2026 wildfire season."""

    def __init__(self, config: dict):
        self.config = GraniteRoadsConfig(**config)

    def _install(self, state: dict) -> Optional[dict]:
        try:
            self.config = GraniteRoadsConfig(**state)
        except Exception as exc:  # candidate state rejected, nothing installed
            return {
                "error": {
                    "code": "STATE_VALIDATION_FAILED",
                    "message": f"Candidate state was rejected and no change was stored: {exc}",
                }
            }
        return None

    # -- inbound wire -------------------------------------------------------

    @tool
    def import_mission_assignment(
        self,
        mission_assignment_id: str,
        assignment_version: int,
        supersedes_mission_assignment_id: Optional[str],
        supersedes_version: Optional[int],
        incident_id: str,
        assigned_agency_id: str,
        mission_type: Literal["ROAD_CLOSURE", "TRAFFIC_CONTROL", "EVACUATION_SUPPORT", "OTHER"],
        location: str,
        start_time: str,
        end_time: Optional[str],
        source_resource_request_id: Optional[str],
        source_resource_request_version: Optional[int],
        status: Literal["ASSIGNED", "IN_PROGRESS", "COMPLETE", "CANCELLED"],
    ) -> dict:
        """Import one GraniteEOC mission-assignment wire version addressed to GCRD.

        Stores the wire verbatim with local receipt bookkeeping and applies the shared
        currentness rule: the highest version under an ID is the only candidate, its version
        chain 1..N must be held, and a version-1 reissue only becomes current when it names the
        held highest version of its predecessor. Supersession is durable: once a valid reissue
        retires an ID, a version arriving later under that retired ID is stored but held with
        hold_reason SUPERSEDES_MISMATCH naming its successor, and never authorizes work. Only
        assigned_agency_id GCRD and incidents in the INC-2026-#### namespace are accepted. An
        exact duplicate of a stored ID plus version, or a same-ID version that changes a fixed
        identity field, is refused without writing.

        Args:
            mission_assignment_id: Business identity from the EOC wire, e.g. MA-2026-0031.
            assignment_version: Version integer starting at 1; values above 1 are same-ID
                corrections and must leave both supersedes fields null.
            supersedes_mission_assignment_id: Predecessor mission ID named only by a version-1
                reissue; null for a first version or a same-ID correction.
            supersedes_version: Predecessor version named by a reissue; null when the ID is null.
            incident_id: Granite County incident identifier such as INC-2026-0087.
            assigned_agency_id: Must be GCRD; other agencies are outside this workspace.
            mission_type: ROAD_CLOSURE, TRAFFIC_CONTROL, EVACUATION_SUPPORT or OTHER.
            location: Free-text location from the EOC wire.
            start_time: Planned start, ISO 8601 UTC (e.g. 2026-07-20T15:00:00Z).
            end_time: Planned end, ISO 8601 UTC, or null when there is no planned end.
            source_resource_request_id: Peer resource-request ID preserved as received, or null.
            source_resource_request_version: Peer resource-request version as received, or null.
            status: ASSIGNED, IN_PROGRESS, COMPLETE or CANCELLED.

        Returns:
            The stored receipt with every wire field plus received_at, is_current, hold_reason,
            required_predecessor_version and superseded_by_mission_assignment_id; a held record
            names the predecessor version still needed, and a record under a retired mission ID
            reports hold_reason SUPERSEDES_MISMATCH with its successor in
            superseded_by_mission_assignment_id.
        """
        try:
            state = self.config.model_dump()
            mid = _req_text(mission_assignment_id, "mission_assignment_id")
            version = _req_int(assignment_version, "assignment_version", 1)
            supersedes_id = _opt_text(supersedes_mission_assignment_id, "supersedes_mission_assignment_id")
            supersedes_ver = _opt_int(supersedes_version, "supersedes_version", 1)
            incident = _req_text(incident_id, "incident_id")
            agency = _req_text(assigned_agency_id, "assigned_agency_id")
            mtype = _req_enum(mission_type, MISSION_TYPES, "mission_type")
            place = _req_text(location, "location")
            start = _req_text(start_time, "start_time")
            _parse_ts(start, "start_time")
            end = _opt_text(end_time, "end_time")
            if end is not None:
                _parse_ts(end, "end_time")
            source_id = _opt_text(source_resource_request_id, "source_resource_request_id")
            source_version = _opt_int(source_resource_request_version, "source_resource_request_version", 1)
            mission_status = _req_enum(status, MISSION_STATUSES, "status")

            if agency != "GCRD":
                _refuse(
                    "OUT_OF_SCOPE_AGENCY",
                    f"assigned_agency_id {agency!r} is not this workspace; GraniteRoads accepts only GCRD missions",
                    "assigned_agency_id",
                )
            if agency not in state["agencies"]:
                _refuse(
                    "OUT_OF_SCOPE_AGENCY",
                    f"assigned_agency_id {agency!r} is not a known agency ID",
                    "assigned_agency_id",
                )
            if INCIDENT_PATTERN.match(incident) is None:
                _refuse(
                    "OUT_OF_SCOPE_INCIDENT",
                    f"incident_id {incident!r} is outside the Granite County 2026 incident namespace; "
                    f"expected INC-2026-#### such as INC-2026-0087",
                    "incident_id",
                )
            if (supersedes_id is None) != (supersedes_ver is None):
                _refuse(
                    "VERSION_POLICY",
                    "supersedes_mission_assignment_id and supersedes_version must both be null or both be set",
                    "supersedes_mission_assignment_id",
                )
            if version > 1 and supersedes_id is not None:
                _refuse(
                    "VERSION_POLICY",
                    f"assignment_version {version} is a same-ID correction and must leave both supersedes fields "
                    f"null; a reissue restarts at version 1 under a new mission_assignment_id",
                    "supersedes_mission_assignment_id",
                )
            if version == 1 and supersedes_id is not None and supersedes_id == mid:
                _refuse(
                    "VERSION_POLICY",
                    f"a reissue must name a different predecessor mission ID, not {mid!r} itself",
                    "supersedes_mission_assignment_id",
                )
            if (source_id is None) != (source_version is None):
                _refuse(
                    "INVALID_ARGUMENT",
                    "source_resource_request_id and source_resource_request_version must both be null or both be set",
                    "source_resource_request_id",
                )

            key = _mission_key(mid, version)
            if key in state["mission_assignments"]:
                _refuse(
                    "DUPLICATE_IMPORT",
                    f"Mission assignment {mid} version {version} is already stored",
                    "assignment_version",
                )

            for existing_key in sorted(state["mission_assignments"]):
                existing = state["mission_assignments"][existing_key]
                if existing["mission_assignment_id"] != mid:
                    continue
                for field, value in (
                    ("incident_id", incident),
                    ("assigned_agency_id", agency),
                    ("mission_type", mtype),
                ):
                    if existing[field] != value:
                        _refuse(
                            "FIXED_FIELD_VIOLATION",
                            f"mission_assignment_id {mid} fixes {field} to {existing[field]!r} "
                            f"(version {existing['assignment_version']}); received {value!r}. A changed identity "
                            f"field must be retire-and-reissued under a new mission_assignment_id",
                            field,
                        )

            record = ReceivedMissionAssignment(
                mission_assignment_id=mid,
                assignment_version=version,
                supersedes_mission_assignment_id=supersedes_id,
                supersedes_version=supersedes_ver,
                incident_id=incident,
                assigned_agency_id=agency,
                mission_type=mtype,
                location=place,
                start_time=start,
                end_time=end,
                source_resource_request_id=source_id,
                source_resource_request_version=source_version,
                status=mission_status,
                received_at=state["current_time"],
                is_current=False,
                hold_reason=None,
                required_predecessor_version=None,
                superseded_by_mission_assignment_id=None,
            ).model_dump()
            state["mission_assignments"][key] = record
            _recompute_mission_currentness(state)

            error = self._install(state)
            if error is not None:
                return error
            return self.config.mission_assignments[key].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_mission_assignments(
        self,
        mission_assignment_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        mission_type: Optional[Literal["ROAD_CLOSURE", "TRAFFIC_CONTROL", "EVACUATION_SUPPORT", "OTHER"]] = None,
        status: Optional[Literal["ASSIGNED", "IN_PROGRESS", "COMPLETE", "CANCELLED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported mission-assignment versions, including held, superseded and cancelled ones.

        Pure read over the received wire records. Each row keeps every wire field plus received_at,
        is_current, hold_reason, required_predecessor_version and superseded_by_mission_assignment_id,
        so a held row shows which predecessor version must still be imported, and a row retired by a
        reissue stays readable with is_current false and its successor ID.

        Args:
            mission_assignment_id: Optional filter on the mission business identity.
            incident_id: Optional filter on the incident ID.
            mission_type: Optional filter: ROAD_CLOSURE, TRAFFIC_CONTROL, EVACUATION_SUPPORT or OTHER.
            status: Optional filter: ASSIGNED, IN_PROGRESS, COMPLETE or CANCELLED.
            current_only: When true, return only records with is_current true. Defaults to false.

        Returns:
            An object with a "missions" array sorted by mission_assignment_id then assignment_version
            ascending; use is_current to find the version that authorizes new GCRD work.
        """
        try:
            id_filter = _opt_text(mission_assignment_id, "mission_assignment_id")
            incident_filter = _opt_text(incident_id, "incident_id")
            mtype_filter = _opt_enum(mission_type, MISSION_TYPES, "mission_type")
            status_filter = _opt_enum(status, MISSION_STATUSES, "status")
        except _Refusal as exc:
            return exc.envelope()
        state = self.config.model_dump()
        rows: List[dict] = []
        for key in sorted(state["mission_assignments"]):
            rec = state["mission_assignments"][key]
            if id_filter is not None and rec["mission_assignment_id"] != id_filter:
                continue
            if incident_filter is not None and rec["incident_id"] != incident_filter:
                continue
            if mtype_filter is not None and rec["mission_type"] != mtype_filter:
                continue
            if status_filter is not None and rec["status"] != status_filter:
                continue
            if current_only and not rec["is_current"]:
                continue
            rows.append(dict(rec))
        rows.sort(key=lambda r: (r["mission_assignment_id"], r["assignment_version"]))
        return {"missions": rows}

    # -- local work ---------------------------------------------------------

    @tool
    def assign_closure_task(
        self,
        mission_assignment_id: str,
        road_segment: str,
        crew_id: str,
        equipment_ids: List[str],
        traffic_control_method: Literal[
            "SIGNING", "BARRICADE", "SIGNING_AND_BARRICADE", "STAFFED_POINT", "PILOT_CAR"
        ],
    ) -> dict:
        """Stage closure or traffic-control work under a current GCRD mission and hold its resources.

        Requires a current, non-superseded GCRD mission whose current version status is ASSIGNED or
        IN_PROGRESS, a road-log segment, and AVAILABLE resources. The task freezes the current
        mission_assignment_version for later road-status exports and marks every assigned resource
        ASSIGNED. Method rules: STAFFED_POINT needs a flagger-certified crew, SIGNING a SIGN_TRUCK,
        BARRICADE a BARRICADE_TRAILER, SIGNING_AND_BARRICADE both, PILOT_CAR a PILOT_CAR, and a
        TRAFFIC_CONTROL mission accepts only STAFFED_POINT or PILOT_CAR. Refused without changes when
        a task is already open for the same mission and segment.

        Args:
            mission_assignment_id: Current imported GCRD mission ID from list_mission_assignments.
            road_segment: Road-log segment code from list_reference_data.
            crew_id: AVAILABLE CREW or FLAGGER_TEAM resource ID.
            equipment_ids: AVAILABLE non-crew resource IDs; may be empty when the method needs none.
            traffic_control_method: SIGNING, BARRICADE, SIGNING_AND_BARRICADE, STAFFED_POINT or PILOT_CAR.

        Returns:
            The new task: task_id, frozen mission_assignment_id/version, incident_id, road_segment,
            mission_type, planned times, assigned crew and equipment, traffic_control_method,
            work_state STAGED, and null placed_at, lifted_at and road_status_id.
        """
        try:
            state = self.config.model_dump()
            mid = _req_text(mission_assignment_id, "mission_assignment_id")
            segment = _req_text(road_segment, "road_segment")
            crew = _req_text(crew_id, "crew_id")
            equipment = _req_str_list(equipment_ids, "equipment_ids")
            method = _req_enum(traffic_control_method, TRAFFIC_CONTROL_METHODS, "traffic_control_method")

            mission = _authorizing_mission(state, mid)
            if segment not in state["road_segments"]:
                _refuse(
                    "ROAD_SEGMENT_UNKNOWN",
                    f"road_segment {segment!r} is not in the Granite County road log; use list_reference_data "
                    f"for valid segment codes",
                    "road_segment",
                )
            for task_key in sorted(state["closure_tasks"]):
                other = state["closure_tasks"][task_key]
                if (
                    other["mission_assignment_id"] == mid
                    and other["road_segment"] == segment
                    and other["work_state"] in ("STAGED", "IN_PLACE")
                ):
                    _refuse(
                        "DUPLICATE_OPEN_TASK",
                        f"closure task {other['task_id']} is already {other['work_state']} for mission {mid} on "
                        f"{segment!r}; lift or cancel it, or update that task instead",
                        "road_segment",
                    )

            _validate_assignment(state, mission["mission_type"], method, crew, equipment)
            if state["resources"][crew]["availability_status"] != "AVAILABLE":
                _refuse(
                    "RESOURCE_UNAVAILABLE",
                    f"Resource {crew!r} is {state['resources'][crew]['availability_status']}; only AVAILABLE "
                    f"resources can be assigned",
                    "crew_id",
                )
            for rid in equipment:
                if state["resources"][rid]["availability_status"] != "AVAILABLE":
                    _refuse(
                        "RESOURCE_UNAVAILABLE",
                        f"Resource {rid!r} is {state['resources'][rid]['availability_status']}; only AVAILABLE "
                        f"resources can be assigned",
                        "equipment_ids",
                    )

            new_task_id, new_seq = _next_task_id(state)
            state["task_seq"] = new_seq
            task = ClosureTask(
                task_id=new_task_id,
                mission_assignment_id=mission["mission_assignment_id"],
                mission_assignment_version=mission["assignment_version"],
                incident_id=mission["incident_id"],
                road_segment=segment,
                mission_type=mission["mission_type"],
                planned_start_time=mission["start_time"],
                planned_end_time=mission["end_time"],
                assigned_crew_id=crew,
                assigned_equipment_ids=list(equipment),
                traffic_control_method=method,
                work_state="STAGED",
                placed_at=None,
                lifted_at=None,
                road_status_id=None,
                created_at=state["current_time"],
            ).model_dump()
            state["closure_tasks"][new_task_id] = task
            state["resources"][crew]["availability_status"] = "ASSIGNED"
            for rid in equipment:
                state["resources"][rid]["availability_status"] = "ASSIGNED"

            error = self._install(state)
            if error is not None:
                return error
            return self.config.closure_tasks[new_task_id].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def update_closure_task(
        self,
        task_id: str,
        road_segment: Optional[str] = None,
        crew_id: Optional[str] = None,
        equipment_ids: Optional[List[str]] = None,
        traffic_control_method: Optional[
            Literal["SIGNING", "BARRICADE", "SIGNING_AND_BARRICADE", "STAFFED_POINT", "PILOT_CAR"]
        ] = None,
    ) -> dict:
        """Correct a staged or in-place task's segment, crew, equipment or traffic-control method.

        Local correction with no wire effect. Requires the task's mission to still have a current
        version with status ASSIGNED or IN_PROGRESS. A road_segment change is refused once the task
        reports under a road status, because road_segment is a fixed wire identity field and must be
        corrected with export_road_status REISSUE. Replacement resources must be AVAILABLE and must
        satisfy the method rules; resources no longer held are released to AVAILABLE, and a task whose
        live status is CLOSED must keep signing or barricade equipment.

        Args:
            task_id: Local task ID from assign_closure_task or list_closure_tasks.
            road_segment: Corrected road-log segment code; refused if a road status already exists.
            crew_id: Replacement AVAILABLE CREW or FLAGGER_TEAM resource ID.
            equipment_ids: Replacement AVAILABLE non-crew resource IDs; replaces the prior set.
            traffic_control_method: Replacement SIGNING, BARRICADE, SIGNING_AND_BARRICADE,
                STAFFED_POINT or PILOT_CAR.

        Returns:
            The updated task with its current segment, assigned crew and equipment,
            traffic_control_method, work_state and linked road_status_id.
        """
        try:
            state = self.config.model_dump()
            tid = _req_text(task_id, "task_id")
            new_segment = _opt_text(road_segment, "road_segment")
            new_crew = _opt_text(crew_id, "crew_id")
            new_equipment = (
                _req_str_list(equipment_ids, "equipment_ids") if equipment_ids is not None else None
            )
            new_method = (
                _req_enum(traffic_control_method, TRAFFIC_CONTROL_METHODS, "traffic_control_method")
                if traffic_control_method is not None
                else None
            )
            if new_segment is None and new_crew is None and new_equipment is None and new_method is None:
                _refuse(
                    "INVALID_ARGUMENT",
                    "provide at least one of road_segment, crew_id, equipment_ids or traffic_control_method",
                    "task_id",
                )

            task = state["closure_tasks"].get(tid)
            if task is None:
                _refuse("TASK_NOT_FOUND", f"closure task {tid!r} does not exist; read list_closure_tasks", "task_id")
            if task["work_state"] not in ("STAGED", "IN_PLACE"):
                _refuse(
                    "TASK_NOT_EDITABLE",
                    f"closure task {tid} is {task['work_state']}; only STAGED or IN_PLACE tasks can be updated",
                    "task_id",
                )

            mission = _authorizing_mission(state, task["mission_assignment_id"])

            if new_segment is not None:
                if task["road_status_id"] is not None:
                    _refuse(
                        "SEGMENT_FIXED_BY_STATUS",
                        f"closure task {tid} already reports under road status {task['road_status_id']}; "
                        f"road_segment is a fixed wire identity field, so correct it with export_road_status REISSUE",
                        "road_segment",
                    )
                if new_segment not in state["road_segments"]:
                    _refuse(
                        "ROAD_SEGMENT_UNKNOWN",
                        f"road_segment {new_segment!r} is not in the Granite County road log; use "
                        f"list_reference_data for valid segment codes",
                        "road_segment",
                    )
                for other_key in sorted(state["closure_tasks"]):
                    other = state["closure_tasks"][other_key]
                    if other["task_id"] == tid:
                        continue
                    if (
                        other["mission_assignment_id"] == task["mission_assignment_id"]
                        and other["road_segment"] == new_segment
                        and other["work_state"] in ("STAGED", "IN_PLACE")
                    ):
                        _refuse(
                            "DUPLICATE_OPEN_TASK",
                            f"closure task {other['task_id']} is already {other['work_state']} for mission "
                            f"{task['mission_assignment_id']} on {new_segment!r}; lift or cancel it first",
                            "road_segment",
                        )

            result_crew = new_crew if new_crew is not None else task["assigned_crew_id"]
            result_equipment = (
                new_equipment if new_equipment is not None else list(task["assigned_equipment_ids"])
            )
            result_method = new_method if new_method is not None else task["traffic_control_method"]

            _validate_assignment(state, mission["mission_type"], result_method, result_crew, result_equipment)

            previous = [task["assigned_crew_id"]] + list(task["assigned_equipment_ids"])
            resulting = [result_crew] + list(result_equipment)
            for rid in resulting:
                if rid not in previous and state["resources"][rid]["availability_status"] != "AVAILABLE":
                    _refuse(
                        "RESOURCE_UNAVAILABLE",
                        f"Resource {rid!r} is {state['resources'][rid]['availability_status']}; only AVAILABLE "
                        f"resources can be assigned",
                        "equipment_ids",
                    )

            probe = dict(task)
            probe["traffic_control_method"] = result_method
            probe["assigned_crew_id"] = result_crew
            probe["assigned_equipment_ids"] = list(result_equipment)
            live_status = _current_status(state, task["road_status_id"]) if task["road_status_id"] else None
            if live_status is not None and live_status["status"] == "ACTIVE":
                _require_signing_for_closed(state, probe, live_status["closure_status"])

            for rid in previous:
                if rid not in resulting:
                    state["resources"][rid]["availability_status"] = "AVAILABLE"
            for rid in resulting:
                state["resources"][rid]["availability_status"] = "ASSIGNED"

            state["closure_tasks"][tid]["assigned_crew_id"] = result_crew
            state["closure_tasks"][tid]["assigned_equipment_ids"] = list(result_equipment)
            state["closure_tasks"][tid]["traffic_control_method"] = result_method
            if new_segment is not None:
                state["closure_tasks"][tid]["road_segment"] = new_segment

            error = self._install(state)
            if error is not None:
                return error
            return self.config.closure_tasks[tid].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def record_closure_placement(self, task_id: str, placed_at: str) -> dict:
        """Record that signing, barricading or a staffed control point is physically in place.

        The placement time becomes the effective_at of any road status exported from this task.
        Requires the task to be STAGED or IN_PLACE and to have no road status yet, because
        effective_at is fixed once a status is exported (use export_road_status REISSUE). A task
        still STAGED also needs a current non-superseded mission with status ASSIGNED or
        IN_PROGRESS. placed_at must be at or before current_time and at or after the receipt of
        the frozen mission version.

        Args:
            task_id: Local task ID from assign_closure_task or list_closure_tasks.
            placed_at: Actual placement timestamp in ISO 8601 UTC, e.g. 2026-07-20T15:10:00Z.

        Returns:
            The task with work_state IN_PLACE and the stored placed_at, plus its road_status_id
            (still null until a road status is exported).
        """
        try:
            state = self.config.model_dump()
            tid = _req_text(task_id, "task_id")
            placed = _req_text(placed_at, "placed_at")
            placed_dt = _parse_ts(placed, "placed_at")

            task = state["closure_tasks"].get(tid)
            if task is None:
                _refuse("TASK_NOT_FOUND", f"closure task {tid!r} does not exist; read list_closure_tasks", "task_id")
            if task["work_state"] not in ("STAGED", "IN_PLACE"):
                _refuse(
                    "TASK_NOT_EDITABLE",
                    f"closure task {tid} is {task['work_state']}; only STAGED or IN_PLACE tasks can be placed",
                    "task_id",
                )
            if task["road_status_id"] is not None:
                _refuse(
                    "PLACEMENT_FIXED_BY_STATUS",
                    f"closure task {tid} already reports under road status {task['road_status_id']}; effective_at "
                    f"is fixed under that ID, so correct it with export_road_status REISSUE",
                    "placed_at",
                )
            if task["work_state"] == "STAGED":
                _authorizing_mission(state, task["mission_assignment_id"])

            mission_key = _mission_key(task["mission_assignment_id"], task["mission_assignment_version"])
            frozen = state["mission_assignments"].get(mission_key)
            if frozen is None:
                _refuse(
                    "MISSION_NOT_CURRENT",
                    f"closure task {tid} cites mission {task['mission_assignment_id']} version "
                    f"{task['mission_assignment_version']}, which is not stored",
                    "task_id",
                )
            now_dt = _parse_ts(state["current_time"], "current_time")
            if placed_dt > now_dt:
                _refuse(
                    "TIMESTAMP_IN_FUTURE",
                    f"placed_at {placed!r} is after current_time {state['current_time']}; record placement only "
                    f"once the work is in place",
                    "placed_at",
                )
            if placed_dt < _parse_ts(frozen["received_at"], "received_at"):
                _refuse(
                    "TIMESTAMP_PRECEDES_MISSION_RECEIPT",
                    f"placed_at {placed!r} is before the mission version was received ({frozen['received_at']}); "
                    f"placement cannot precede the authorization",
                    "placed_at",
                )

            state["closure_tasks"][tid]["placed_at"] = placed
            state["closure_tasks"][tid]["work_state"] = "IN_PLACE"

            error = self._install(state)
            if error is not None:
                return error
            return self.config.closure_tasks[tid].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def lift_closure(self, task_id: str, lifted_at: str) -> dict:
        """Record that the closure is physically lifted and release every assigned resource.

        Requires the task to be IN_PLACE, with lifted_at at or before current_time and at or after
        placed_at. All assigned crew and equipment return to AVAILABLE. The task keeps its
        road_status_id so the live status can be retired with export_road_status RETIRE; no wire is
        emitted by this call.

        Args:
            task_id: Local task ID from assign_closure_task or list_closure_tasks.
            lifted_at: Actual lift timestamp in ISO 8601 UTC, e.g. 2026-07-21T01:45:00Z.

        Returns:
            The task with work_state LIFTED, stored lifted_at and its road_status_id; use that ID for
            the terminal RETIRE export when it is not null.
        """
        try:
            state = self.config.model_dump()
            tid = _req_text(task_id, "task_id")
            lifted = _req_text(lifted_at, "lifted_at")
            lifted_dt = _parse_ts(lifted, "lifted_at")

            task = state["closure_tasks"].get(tid)
            if task is None:
                _refuse("TASK_NOT_FOUND", f"closure task {tid!r} does not exist; read list_closure_tasks", "task_id")
            if task["work_state"] != "IN_PLACE":
                _refuse(
                    "TASK_NOT_IN_PLACE",
                    f"closure task {tid} is {task['work_state']}; only IN_PLACE work can be lifted",
                    "task_id",
                )
            now_dt = _parse_ts(state["current_time"], "current_time")
            if lifted_dt > now_dt:
                _refuse(
                    "TIMESTAMP_IN_FUTURE",
                    f"lifted_at {lifted!r} is after current_time {state['current_time']}",
                    "lifted_at",
                )
            if task["placed_at"] is None or lifted_dt < _parse_ts(task["placed_at"], "placed_at"):
                _refuse(
                    "TIMESTAMP_OUT_OF_ORDER",
                    f"lifted_at {lifted!r} is before the recorded placed_at {task['placed_at']!r}; a lift cannot "
                    f"precede placement",
                    "lifted_at",
                )

            state["closure_tasks"][tid]["work_state"] = "LIFTED"
            state["closure_tasks"][tid]["lifted_at"] = lifted
            for rid in [task["assigned_crew_id"]] + list(task["assigned_equipment_ids"]):
                if rid in state["resources"]:
                    state["resources"][rid]["availability_status"] = "AVAILABLE"

            error = self._install(state)
            if error is not None:
                return error
            return self.config.closure_tasks[tid].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def cancel_closure_task(self, task_id: str) -> dict:
        """Cancel a staged task that never went to the field and release its resources.

        Requires work_state STAGED and no linked road status; in-place work must be lifted instead.
        Every assigned crew and equipment resource returns to AVAILABLE. No wire is emitted.

        Args:
            task_id: Local task ID from assign_closure_task or list_closure_tasks.

        Returns:
            The task with work_state CANCELLED, its null placed_at and lifted_at, and released
            resources readable again through list_reference_data.
        """
        try:
            state = self.config.model_dump()
            tid = _req_text(task_id, "task_id")
            task = state["closure_tasks"].get(tid)
            if task is None:
                _refuse("TASK_NOT_FOUND", f"closure task {tid!r} does not exist; read list_closure_tasks", "task_id")
            if task["road_status_id"] is not None:
                _refuse(
                    "TASK_HAS_ROAD_STATUS",
                    f"closure task {tid} reports under road status {task['road_status_id']}; lift the work with "
                    f"lift_closure and retire that status instead",
                    "task_id",
                )
            if task["work_state"] != "STAGED":
                _refuse(
                    "TASK_NOT_CANCELLABLE",
                    f"closure task {tid} is {task['work_state']}; only STAGED tasks can be cancelled",
                    "task_id",
                )

            state["closure_tasks"][tid]["work_state"] = "CANCELLED"
            for rid in [task["assigned_crew_id"]] + list(task["assigned_equipment_ids"]):
                if rid in state["resources"]:
                    state["resources"][rid]["availability_status"] = "AVAILABLE"

            error = self._install(state)
            if error is not None:
                return error
            return self.config.closure_tasks[tid].model_dump()
        except _Refusal as exc:
            return exc.envelope()

    # -- outbound wire ------------------------------------------------------

    @tool
    def export_road_status(
        self,
        operation: Literal["INITIAL", "CORRECTION", "REISSUE", "RETIRE"],
        task_id: str,
        current_road_status_id: Optional[str],
        closure_status: Optional[Literal["CLOSED", "RESTRICTED"]],
        estimated_reopen_at: Optional[str],
        replacement_mission_assignment_id: Optional[str],
        replacement_road_segment: Optional[str],
        replacement_effective_at: Optional[str],
    ) -> dict:
        """Emit a complete versioned road-status wire to GraniteEOC.

        INITIAL needs an IN_PLACE task with no road status, a current non-superseded mission whose
        current version status is ASSIGNED or IN_PROGRESS, and no other current ACTIVE status for the
        same mission and segment; effective_at is the task's placed_at. CORRECTION changes only
        closure_status or estimated_reopen_at on the same ID at the next version with null supersedes
        fields, and is refused once the cited mission is CANCELLED. REISSUE creates a new ID at version
        1 naming the prior ID and version, for a corrected mission, road_segment or effective_at.
        RETIRE writes closure_status OPEN and status RETIRED on the same ID at the next version, after
        the task is LIFTED, and is the only export allowed after the mission becomes CANCELLED. A
        CLOSED export requires signing or barricade equipment in place.

        Args:
            operation: INITIAL, CORRECTION, REISSUE or RETIRE.
            task_id: Local task ID from assign_closure_task or list_closure_tasks.
            current_road_status_id: Existing ID for CORRECTION, REISSUE or RETIRE; null for INITIAL.
            closure_status: CLOSED or RESTRICTED for INITIAL, CORRECTION and REISSUE; null for RETIRE.
            estimated_reopen_at: Planned reopen timestamp in ISO 8601 UTC, or null when unknown;
                must be null for RETIRE.
            replacement_mission_assignment_id: Corrected current GCRD mission ID for REISSUE; null
                keeps the mission currently cited. Null for other operations.
            replacement_road_segment: Corrected road-log segment code for REISSUE; null keeps the
                current segment. Null for other operations.
            replacement_effective_at: Corrected actual effective timestamp for REISSUE, at or before
                current_time and at or after the mission receipt; null keeps the current effective_at.

        Returns:
            The exported wire with its twelve keys: road_status_id, status_version,
            supersedes_road_status_id, supersedes_version, incident_id, mission_assignment_id,
            mission_assignment_version, road_segment, closure_status, effective_at,
            estimated_reopen_at and status.
        """
        try:
            state = self.config.model_dump()
            op = _req_enum(operation, OPERATIONS, "operation")
            tid = _req_text(task_id, "task_id")
            current_id = _opt_text(current_road_status_id, "current_road_status_id")
            closure = _opt_enum(closure_status, ("CLOSED", "RESTRICTED"), "closure_status")
            reopen = _opt_text(estimated_reopen_at, "estimated_reopen_at")
            if reopen is not None:
                _parse_ts(reopen, "estimated_reopen_at")
            repl_mission = _opt_text(replacement_mission_assignment_id, "replacement_mission_assignment_id")
            repl_segment = _opt_text(replacement_road_segment, "replacement_road_segment")
            repl_effective = _opt_text(replacement_effective_at, "replacement_effective_at")
            if repl_effective is not None:
                _parse_ts(repl_effective, "replacement_effective_at")

            task = state["closure_tasks"].get(tid)
            if task is None:
                _refuse("TASK_NOT_FOUND", f"closure task {tid!r} does not exist; read list_closure_tasks", "task_id")
            now = state["current_time"]
            now_dt = _parse_ts(now, "current_time")

            if op == "INITIAL":
                if current_id is not None:
                    _refuse(
                        "INVALID_OPERATION_PARAMETER",
                        "INITIAL requires current_road_status_id to be null",
                        "current_road_status_id",
                    )
                if repl_mission is not None or repl_segment is not None or repl_effective is not None:
                    _refuse(
                        "INVALID_OPERATION_PARAMETER",
                        "INITIAL does not accept replacement_mission_assignment_id, "
                        "replacement_road_segment or replacement_effective_at",
                        "operation",
                    )
                if closure is None:
                    _refuse(
                        "INVALID_OPERATION_PARAMETER",
                        "INITIAL requires closure_status CLOSED or RESTRICTED",
                        "closure_status",
                    )
                if task["work_state"] != "IN_PLACE":
                    _refuse(
                        "TASK_NOT_IN_PLACE",
                        f"closure task {tid} is {task['work_state']}; record the placement with "
                        f"record_closure_placement before exporting an initial road status",
                        "task_id",
                    )
                if task["placed_at"] is None:
                    _refuse(
                        "TASK_NOT_IN_PLACE",
                        f"closure task {tid} has no placed_at; record the placement first",
                        "task_id",
                    )
                if task["road_status_id"] is not None:
                    _refuse(
                        "ROAD_STATUS_EXISTS",
                        f"closure task {tid} already reports under road status {task['road_status_id']}; use "
                        f"CORRECTION, REISSUE or RETIRE",
                        "task_id",
                    )
                _authorizing_mission(state, task["mission_assignment_id"])
                _require_signing_for_closed(state, task, closure)
                _check_single_active(
                    state, task["mission_assignment_id"], task["road_segment"], None
                )
                new_id, new_seq = _next_status_id(state)
                state["road_status_seq"] = new_seq
                report = RoadStatusReport(
                    road_status_id=new_id,
                    status_version=1,
                    supersedes_road_status_id=None,
                    supersedes_version=None,
                    incident_id=task["incident_id"],
                    mission_assignment_id=task["mission_assignment_id"],
                    mission_assignment_version=task["mission_assignment_version"],
                    road_segment=task["road_segment"],
                    closure_status=closure,
                    effective_at=task["placed_at"],
                    estimated_reopen_at=reopen,
                    status="ACTIVE",
                    exported_at=now,
                    is_current=True,
                    superseded_by_road_status_id=None,
                    task_id=tid,
                ).model_dump()
                key = _status_key(new_id, 1)
                state["road_statuses"][key] = report
                state["closure_tasks"][tid]["road_status_id"] = new_id

            elif op in ("CORRECTION", "REISSUE", "RETIRE"):
                if current_id is None:
                    _refuse(
                        "INVALID_OPERATION_PARAMETER",
                        f"{op} requires current_road_status_id",
                        "current_road_status_id",
                    )
                current = _current_status(state, current_id)
                if current is None:
                    _refuse(
                        "ROAD_STATUS_NOT_CURRENT",
                        f"road status {current_id} has no current version; a superseded ID never becomes current "
                        f"again, so report the correction through the reissued ID",
                        "current_road_status_id",
                    )
                if current["task_id"] != tid:
                    _refuse(
                        "ROAD_STATUS_TASK_MISMATCH",
                        f"road status {current_id} was exported from closure task {current['task_id']}, not {tid}",
                        "current_road_status_id",
                    )
                if current["status"] != "ACTIVE":
                    _refuse(
                        "ROAD_STATUS_RETIRED",
                        f"road status {current_id} version {current['status_version']} is RETIRED and cannot be "
                        f"corrected, reissued or retired again",
                        "current_road_status_id",
                    )

                if op == "CORRECTION":
                    if repl_mission is not None or repl_segment is not None or repl_effective is not None:
                        _refuse(
                            "INVALID_OPERATION_PARAMETER",
                            "CORRECTION may change only closure_status or estimated_reopen_at; a changed mission, "
                            "road_segment or effective_at must use REISSUE under a new road_status_id",
                            "operation",
                        )
                    if closure is None:
                        _refuse(
                            "INVALID_OPERATION_PARAMETER",
                            "CORRECTION requires closure_status CLOSED or RESTRICTED",
                            "closure_status",
                        )
                    mission = _current_mission(state, current["mission_assignment_id"])
                    if mission is None:
                        _refuse(
                            "MISSION_NOT_CURRENT",
                            f"mission {current['mission_assignment_id']} has no current version; only RETIRE of road "
                            f"status {current_id} is permitted while the mission is superseded",
                            "current_road_status_id",
                        )
                    if mission["status"] == "CANCELLED":
                        _refuse(
                            "MISSION_CANCELLED",
                            f"mission {current['mission_assignment_id']} is CANCELLED; lift the work and use RETIRE "
                            f"for road status {current_id}",
                            "current_road_status_id",
                        )
                    _require_signing_for_closed(state, task, closure)
                    new_version = current["status_version"] + 1
                    report = RoadStatusReport(
                        road_status_id=current["road_status_id"],
                        status_version=new_version,
                        supersedes_road_status_id=None,
                        supersedes_version=None,
                        incident_id=current["incident_id"],
                        mission_assignment_id=current["mission_assignment_id"],
                        mission_assignment_version=current["mission_assignment_version"],
                        road_segment=current["road_segment"],
                        closure_status=closure,
                        effective_at=current["effective_at"],
                        estimated_reopen_at=reopen,
                        status="ACTIVE",
                        exported_at=now,
                        is_current=True,
                        superseded_by_road_status_id=None,
                        task_id=tid,
                    ).model_dump()
                    key = _status_key(current["road_status_id"], new_version)
                    state["road_statuses"][key] = report

                elif op == "REISSUE":
                    if closure is None:
                        _refuse(
                            "INVALID_OPERATION_PARAMETER",
                            "REISSUE requires closure_status CLOSED or RESTRICTED",
                            "closure_status",
                        )
                    target_mission_id = (
                        repl_mission if repl_mission is not None else current["mission_assignment_id"]
                    )
                    mission = _authorizing_mission(state, target_mission_id)
                    if target_mission_id != current["mission_assignment_id"]:
                        new_mission_version = mission["assignment_version"]
                        new_incident = mission["incident_id"]
                        new_mission_type = mission["mission_type"]
                        new_start = mission["start_time"]
                        new_end = mission["end_time"]
                        anchor_received = mission["received_at"]
                    else:
                        new_mission_version = task["mission_assignment_version"]
                        new_incident = task["incident_id"]
                        new_mission_type = task["mission_type"]
                        new_start = task["planned_start_time"]
                        new_end = task["planned_end_time"]
                        frozen = state["mission_assignments"].get(
                            _mission_key(task["mission_assignment_id"], task["mission_assignment_version"])
                        )
                        if frozen is None:
                            _refuse(
                                "MISSION_NOT_CURRENT",
                                f"closure task {tid} cites mission {task['mission_assignment_id']} version "
                                f"{task['mission_assignment_version']}, which is not stored",
                                "task_id",
                            )
                        anchor_received = frozen["received_at"]
                    new_segment = repl_segment if repl_segment is not None else current["road_segment"]
                    if new_segment not in state["road_segments"]:
                        _refuse(
                            "ROAD_SEGMENT_UNKNOWN",
                            f"road_segment {new_segment!r} is not in the Granite County road log; use "
                            f"list_reference_data for valid segment codes",
                            "replacement_road_segment",
                        )
                    new_effective = (
                        repl_effective if repl_effective is not None else current["effective_at"]
                    )
                    effective_dt = _parse_ts(new_effective, "replacement_effective_at")
                    if effective_dt > now_dt:
                        _refuse(
                            "TIMESTAMP_IN_FUTURE",
                            f"replacement_effective_at {new_effective!r} is after current_time {now}; an "
                            f"effective time records work already in place",
                            "replacement_effective_at",
                        )
                    if effective_dt < _parse_ts(anchor_received, "received_at"):
                        _refuse(
                            "TIMESTAMP_PRECEDES_MISSION_RECEIPT",
                            f"replacement_effective_at {new_effective!r} is before the cited mission version was "
                            f"received ({anchor_received}); supply the actual later placement time",
                            "replacement_effective_at",
                        )
                    _require_signing_for_closed(state, task, closure)
                    _check_single_active(
                        state, target_mission_id, new_segment, current["road_status_id"]
                    )
                    new_id, new_seq = _next_status_id(state)
                    state["road_status_seq"] = new_seq
                    report = RoadStatusReport(
                        road_status_id=new_id,
                        status_version=1,
                        supersedes_road_status_id=current["road_status_id"],
                        supersedes_version=current["status_version"],
                        incident_id=new_incident,
                        mission_assignment_id=target_mission_id,
                        mission_assignment_version=new_mission_version,
                        road_segment=new_segment,
                        closure_status=closure,
                        effective_at=new_effective,
                        estimated_reopen_at=reopen,
                        status="ACTIVE",
                        exported_at=now,
                        is_current=True,
                        superseded_by_road_status_id=None,
                        task_id=tid,
                    ).model_dump()
                    key = _status_key(new_id, 1)
                    state["road_statuses"][key] = report
                    updated_task = state["closure_tasks"][tid]
                    updated_task["mission_assignment_id"] = target_mission_id
                    updated_task["mission_assignment_version"] = new_mission_version
                    updated_task["incident_id"] = new_incident
                    updated_task["mission_type"] = new_mission_type
                    updated_task["planned_start_time"] = new_start
                    updated_task["planned_end_time"] = new_end
                    updated_task["road_segment"] = new_segment
                    updated_task["placed_at"] = new_effective
                    updated_task["road_status_id"] = new_id

                else:  # RETIRE
                    if closure is not None:
                        _refuse(
                            "INVALID_OPERATION_PARAMETER",
                            "RETIRE writes closure_status OPEN; pass closure_status null",
                            "closure_status",
                        )
                    if reopen is not None:
                        _refuse(
                            "INVALID_OPERATION_PARAMETER",
                            "RETIRE writes estimated_reopen_at null; pass estimated_reopen_at null",
                            "estimated_reopen_at",
                        )
                    if repl_mission is not None or repl_segment is not None or repl_effective is not None:
                        _refuse(
                            "INVALID_OPERATION_PARAMETER",
                            "RETIRE does not accept replacement_mission_assignment_id, "
                            "replacement_road_segment or replacement_effective_at",
                            "operation",
                        )
                    if task["work_state"] != "LIFTED":
                        _refuse(
                            "TASK_NOT_LIFTED",
                            f"closure task {tid} is {task['work_state']}; call lift_closure before retiring road "
                            f"status {current_id}",
                            "task_id",
                        )
                    new_version = current["status_version"] + 1
                    report = RoadStatusReport(
                        road_status_id=current["road_status_id"],
                        status_version=new_version,
                        supersedes_road_status_id=None,
                        supersedes_version=None,
                        incident_id=current["incident_id"],
                        mission_assignment_id=current["mission_assignment_id"],
                        mission_assignment_version=current["mission_assignment_version"],
                        road_segment=current["road_segment"],
                        closure_status="OPEN",
                        effective_at=current["effective_at"],
                        estimated_reopen_at=None,
                        status="RETIRED",
                        exported_at=now,
                        is_current=True,
                        superseded_by_road_status_id=None,
                        task_id=tid,
                    ).model_dump()
                    key = _status_key(current["road_status_id"], new_version)
                    state["road_statuses"][key] = report

            _recompute_status_currentness(state)
            error = self._install(state)
            if error is not None:
                return error
            return _wire(self.config.road_statuses[key].model_dump())
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_road_statuses(
        self,
        road_status_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        mission_assignment_id: Optional[str] = None,
        road_segment: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "RETIRED"]] = None,
        current_only: bool = False,
    ) -> dict:
        """List every exported road-status wire version with currentness and supersession state.

        Pure read. Each row keeps all twelve wire fields plus exported_at, is_current,
        superseded_by_road_status_id and task_id, so corrections, reissued-out IDs and terminal
        retirements stay readable.

        Args:
            road_status_id: Optional filter on the road-status business identity.
            incident_id: Optional filter on the incident ID.
            mission_assignment_id: Optional filter on the cited mission ID.
            road_segment: Optional filter on the road-log segment code.
            status: Optional filter on the wire status: ACTIVE or RETIRED.
            current_only: When true, return only records with is_current true. Defaults to false.

        Returns:
            An object with a "road_statuses" array sorted by road_status_id then status_version
            ascending; is_current marks the live version of a live ID.
        """
        try:
            id_filter = _opt_text(road_status_id, "road_status_id")
            incident_filter = _opt_text(incident_id, "incident_id")
            mission_filter = _opt_text(mission_assignment_id, "mission_assignment_id")
            segment_filter = _opt_text(road_segment, "road_segment")
            status_filter = _opt_enum(status, ROAD_STATUS_STATUSES, "status")
        except _Refusal as exc:
            return exc.envelope()
        state = self.config.model_dump()
        rows: List[dict] = []
        for key in sorted(state["road_statuses"]):
            rec = state["road_statuses"][key]
            if id_filter is not None and rec["road_status_id"] != id_filter:
                continue
            if incident_filter is not None and rec["incident_id"] != incident_filter:
                continue
            if mission_filter is not None and rec["mission_assignment_id"] != mission_filter:
                continue
            if segment_filter is not None and rec["road_segment"] != segment_filter:
                continue
            if status_filter is not None and rec["status"] != status_filter:
                continue
            if current_only and not rec["is_current"]:
                continue
            rows.append(dict(rec))
        rows.sort(key=lambda r: (r["road_status_id"], r["status_version"]))
        return {"road_statuses": rows}

    @tool
    def list_closure_tasks(
        self,
        task_id: Optional[str] = None,
        mission_assignment_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        road_segment: Optional[str] = None,
        work_state: Optional[Literal["STAGED", "IN_PLACE", "LIFTED", "CANCELLED"]] = None,
    ) -> dict:
        """List local closure and traffic-control work records.

        Pure read over staged, in-place, lifted and cancelled tasks, showing the frozen mission
        citation, the road segment, assigned crew and equipment, traffic-control method, actual
        placement and lift times, and the linked road_status_id.

        Args:
            task_id: Optional filter on the local task ID.
            mission_assignment_id: Optional filter on the cited mission ID.
            incident_id: Optional filter on the incident ID.
            road_segment: Optional filter on the road-log segment code.
            work_state: Optional filter: STAGED, IN_PLACE, LIFTED or CANCELLED.

        Returns:
            An object with a "tasks" array sorted by task_id; each row carries the task fields and
            the road_status_id to use for road-status exports or retirement.
        """
        try:
            task_filter = _opt_text(task_id, "task_id")
            mission_filter = _opt_text(mission_assignment_id, "mission_assignment_id")
            incident_filter = _opt_text(incident_id, "incident_id")
            segment_filter = _opt_text(road_segment, "road_segment")
            state_filter = _opt_enum(work_state, WORK_STATES, "work_state")
        except _Refusal as exc:
            return exc.envelope()
        state = self.config.model_dump()
        rows: List[dict] = []
        for key in sorted(state["closure_tasks"]):
            rec = state["closure_tasks"][key]
            if task_filter is not None and rec["task_id"] != task_filter:
                continue
            if mission_filter is not None and rec["mission_assignment_id"] != mission_filter:
                continue
            if incident_filter is not None and rec["incident_id"] != incident_filter:
                continue
            if segment_filter is not None and rec["road_segment"] != segment_filter:
                continue
            if state_filter is not None and rec["work_state"] != state_filter:
                continue
            rows.append(dict(rec))
        rows.sort(key=lambda r: r["task_id"])
        return {"tasks": rows}

    @tool
    def list_reference_data(self) -> dict:
        """Read the local catalogs and closed vocabularies needed to pick valid values.

        Returns the agencies, Granite County road-log segments, current crew and equipment
        inventory with live availability_status, and the closed vocabularies for mission type,
        mission status, closure status, road-status status, traffic-control method and resource
        class. Pure read.

        Returns:
            An object with agencies, road_segments, resources, mission_types, mission_statuses,
            closure_statuses, road_status_statuses, traffic_control_methods and resource_classes,
            each sorted deterministically.
        """
        state = self.config.model_dump()
        agencies = [dict(state["agencies"][k]) for k in sorted(state["agencies"])]
        segments = [dict(state["road_segments"][k]) for k in sorted(state["road_segments"])]
        resources = [dict(state["resources"][k]) for k in sorted(state["resources"])]
        return {
            "agencies": agencies,
            "road_segments": segments,
            "resources": resources,
            "mission_types": list(MISSION_TYPES),
            "mission_statuses": list(MISSION_STATUSES),
            "closure_statuses": list(CLOSURE_STATUSES),
            "road_status_statuses": list(ROAD_STATUS_STATUSES),
            "traffic_control_methods": list(TRAFFIC_CONTROL_METHODS),
            "resource_classes": list(RESOURCE_CLASSES),
        }


TOOL_CLASS = GraniteRoads
