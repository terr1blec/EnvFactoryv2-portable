"""TamarackPatrol — the ski patrol director's workspace for Tamarack Mountain Resort.

The patrol imports peer-owned terrain-status versions from Tamarack Mountain,
records and signs on-mountain incident drafts, and exports immutable versioned
incident reports for corrections and cancellations.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

DENVER = ZoneInfo("America/Denver")

OPENING_TIME = "2026-01-15T13:00:00+00:00"

INCIDENT_TYPES: List[str] = ["AVALANCHE_INVOLVEMENT", "INJURY", "EQUIPMENT", "OTHER"]
SEVERITIES: List[str] = ["MINOR", "MODERATE", "SERIOUS"]
TRANSPORTS: List[str] = ["SKI_PATROL_SLED", "AMBULANCE", "HELICOPTER", "NONE"]
TERRAIN_STATES: List[str] = ["OPEN", "CLOSED", "ON_HOLD"]
INCIDENT_STATUSES: List[str] = ["FINAL", "CANCELLED"]
TERRAIN_WIRE_STATUSES: List[str] = ["ACTIVE", "CANCELLED"]

AreaId = Literal["NR-01", "SB-02"]
TerrainState = Literal["OPEN", "CLOSED", "ON_HOLD"]
TerrainWireStatus = Literal["ACTIVE", "CANCELLED"]
IncidentType = Literal["AVALANCHE_INVOLVEMENT", "INJURY", "EQUIPMENT", "OTHER"]
Severity = Literal["MINOR", "MODERATE", "SERIOUS"]
Transport = Literal["SKI_PATROL_SLED", "AMBULANCE", "HELICOPTER", "NONE"]
IncidentWireStatus = Literal["FINAL", "CANCELLED"]
DraftKind = Literal["NEW", "CORRECTION", "CANCELLATION"]
DraftStatus = Literal["DRAFT", "SIGNED", "EXPORTED", "DISCARDED"]

AUTHORING_POLICY = {
    "seed": [
        "/patrol_areas",
        "/patrollers",
        "/shared_context",
        "/terrain_statuses",
        "/incident_drafts",
        "/incident_reports",
    ],
    "advance": [],
    "protected": [
        "/patrol_areas/*/area_id",
        "/patrollers/*/patroller_id",
        "/shared_context/*/context_id",
        "/terrain_statuses/*/terrain_status_id",
        "/terrain_statuses/*/terrain_status_version",
        "/incident_reports/*/incident_id",
        "/incident_reports/*/incident_version",
    ],
    "collections": {
        "/incident_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
        },
    },
}


# --------------------------------------------------------------------------- #
# Refusals
# --------------------------------------------------------------------------- #
class Refusal(Exception):
    """A rejected request; it never leaves any state change behind."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


# --------------------------------------------------------------------------- #
# Argument validation helpers
# --------------------------------------------------------------------------- #
def _require_str(value: object, field: str, *, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a string, got {type(value).__name__}", field)
    if not allow_blank and not value.strip():
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string", field)
    return value


def _require_int(value: object, field: str, *, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be an integer, got {type(value).__name__}", field)
    if minimum is not None and value < minimum:
        raise Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}, got {value}", field)
    return value


def _require_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a boolean, got {type(value).__name__}", field)
    return value


def _parse_ts(value: object, field: str) -> datetime:
    text = _require_str(value, field)
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except ValueError:
        raise Refusal("INVALID_TIMESTAMP", f"{field} must be an ISO 8601 date-time, got {text!r}", field)
    if parsed.tzinfo is None:
        raise Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must carry a UTC offset such as 'Z', got {text!r}",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _denver_year(instant: str) -> str:
    return str(_parse_ts(instant, "current_time").astimezone(DENVER).year)


def _terrain_key(terrain_status_id: str, version: int) -> str:
    return f"{terrain_status_id}::v{version}"


def _report_key(incident_id: str, version: int) -> str:
    return f"{incident_id}::v{version}"


def _current_terrain_versions(state: "PatrolState") -> Dict[str, int]:
    best: Dict[str, int] = {}
    for row in state.terrain_statuses.values():
        if row.terrain_status_version > best.get(row.terrain_status_id, 0):
            best[row.terrain_status_id] = row.terrain_status_version
    return best


def _current_incident_version(state: "PatrolState", incident_id: str) -> Optional[int]:
    best: Optional[int] = None
    for row in state.incident_reports.values():
        if row.incident_id == incident_id:
            if best is None or row.incident_version > best:
                best = row.incident_version
    return best


def _report_by_version(state: "PatrolState", incident_id: str, version: int) -> Optional["IncidentReport"]:
    for row in state.incident_reports.values():
        if row.incident_id == incident_id and row.incident_version == version:
            return row
    return None


def _validate_area(state: "PatrolState", area_id: object) -> str:
    text = _require_str(area_id, "area_id")
    allowed = sorted(state.patrol_areas)
    if text not in allowed:
        raise Refusal(
            "UNKNOWN_AREA",
            f"area_id {text!r} is not an on-mountain incident area; accepted {allowed}",
            "area_id",
        )
    return text


def _validate_incident_values(
    state: "PatrolState",
    occurred_at: object,
    area_id: object,
    incident_type: object,
    patient_count: object,
    severity: object,
    transport: object,
    refusal_of_care_note: object,
    *,
    require_refusal_note: bool = True,
) -> None:
    _validate_area(state, area_id)
    if incident_type not in INCIDENT_TYPES:
        raise Refusal(
            "INVALID_INCIDENT_TYPE",
            f"incident_type {incident_type!r} is not one of {INCIDENT_TYPES}",
            "incident_type",
        )
    if severity not in SEVERITIES:
        raise Refusal("INVALID_SEVERITY", f"severity {severity!r} is not one of {SEVERITIES}", "severity")
    if transport not in TRANSPORTS:
        raise Refusal("INVALID_TRANSPORT", f"transport {transport!r} is not one of {TRANSPORTS}", "transport")
    count = _require_int(patient_count, "patient_count", minimum=0)
    occurred = _parse_ts(occurred_at, "occurred_at")
    now = _parse_ts(state.current_time, "current_time")
    if occurred > now:
        raise Refusal(
            "OCCURRED_AT_IN_FUTURE",
            f"occurred_at {occurred_at!r} is later than the workspace clock {state.current_time!r}",
            "occurred_at",
        )
    if count == 0 and transport != "NONE":
        raise Refusal(
            "TRANSPORT_WITHOUT_PATIENT",
            f"patient_count 0 requires transport NONE, got {transport!r}",
            "transport",
        )
    if require_refusal_note and count >= 1 and transport == "NONE":
        if not isinstance(refusal_of_care_note, str) or not refusal_of_care_note.strip():
            raise Refusal(
                "REFUSAL_NOTE_REQUIRED",
                "patient_count at least 1 with transport NONE requires a non-empty refusal_of_care_note",
                "refusal_of_care_note",
            )


# --------------------------------------------------------------------------- #
# Serializers
# --------------------------------------------------------------------------- #
def _terrain_payload(row: "ImportedTerrainStatus", is_current: bool) -> dict:
    return {
        "terrain_status_id": row.terrain_status_id,
        "terrain_status_version": row.terrain_status_version,
        "supersedes_version": row.supersedes_version,
        "area_id": row.area_id,
        "terrain_state": row.terrain_state,
        "reason": row.reason,
        "effective_at": row.effective_at,
        "expected_open_at": row.expected_open_at,
        "status": row.status,
        "received_at": row.received_at,
        "is_current": is_current,
    }


def _draft_payload(row: "IncidentDraft") -> dict:
    return {
        "draft_id": row.draft_id,
        "draft_kind": row.draft_kind,
        "draft_status": row.draft_status,
        "incident_id": row.incident_id,
        "target_incident_version": row.target_incident_version,
        "occurred_at": row.occurred_at,
        "area_id": row.area_id,
        "incident_type": row.incident_type,
        "patient_count": row.patient_count,
        "severity": row.severity,
        "transport": row.transport,
        "narrative": row.narrative,
        "refusal_of_care_note": row.refusal_of_care_note,
        "signing_patroller_id": row.signing_patroller_id,
        "signed_at": row.signed_at,
        "exported_at": row.exported_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def _report_wire(row: "IncidentReport") -> dict:
    return {
        "incident_id": row.incident_id,
        "incident_version": row.incident_version,
        "supersedes_version": row.supersedes_version,
        "occurred_at": row.occurred_at,
        "area_id": row.area_id,
        "incident_type": row.incident_type,
        "patient_count": row.patient_count,
        "severity": row.severity,
        "transport": row.transport,
        "status": row.status,
    }


def _report_payload(row: "IncidentReport", is_current: bool) -> dict:
    payload = _report_wire(row)
    payload.update(
        {
            "signed_by_patroller_id": row.signed_by_patroller_id,
            "signed_at": row.signed_at,
            "exported_at": row.exported_at,
            "source_draft_id": row.source_draft_id,
            "is_current": is_current,
        }
    )
    return payload


# --------------------------------------------------------------------------- #
# Schema
# --------------------------------------------------------------------------- #
class PatrolArea(BaseModel):
    area_id: str = Field(default="NR-01", description="Shared on-mountain area ID: NR-01 or SB-02.")
    display_name: str = Field(default="North Ridge", description="Display name of the shared area.")


class Patroller(BaseModel):
    patroller_id: str = Field(default="P-001", description="Local signer identifier; never on the wire.")
    display_name: str = Field(default="Patrol Director", description="Local signer display name.")


class SharedContext(BaseModel):
    context_id: str = Field(default="TAM-01", description="Shared context record ID: TAM-01 or BR-07.")
    display_name: str = Field(
        default="Tamarack Mountain Resort",
        description="Display name of the shared context record.",
    )
    kind: Literal["RESORT", "FORECAST_ZONE"] = Field(
        default="RESORT",
        description="Context record kind: RESORT or FORECAST_ZONE.",
    )


class ImportedTerrainStatus(BaseModel):
    terrain_status_id: str = Field(
        default="TS-2026-0115-01",
        description="Peer business identifier for the terrain-status series.",
    )
    terrain_status_version: int = Field(
        default=1,
        ge=1,
        description="Version at least 1; the highest version per ID is current regardless of arrival order.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Null for version 1; otherwise the immediately prior version, which may not have arrived yet.",
    )
    area_id: str = Field(default="NR-01", description="Shared on-mountain area ID: NR-01 or SB-02.")
    terrain_state: Literal["OPEN", "CLOSED", "ON_HOLD"] = Field(
        default="CLOSED",
        description="Imported peer terrain state: OPEN, CLOSED or ON_HOLD.",
    )
    reason: str = Field(default="AVALANCHE_CONTROL", description="Peer-supplied reason text.")
    effective_at: str = Field(
        default=OPENING_TIME,
        description="ISO 8601 UTC instant the peer state takes effect; may be in the future.",
    )
    expected_open_at: Optional[str] = Field(
        default=None,
        description="ISO 8601 UTC reopening estimate, or null when the peer gives no estimate (null does not mean open).",
    )
    status: Literal["ACTIVE", "CANCELLED"] = Field(
        default="ACTIVE",
        description="Imported peer wire status: ACTIVE or CANCELLED.",
    )
    received_at: str = Field(
        default=OPENING_TIME,
        description="Local receipt instant in ISO 8601 UTC; never on the wire.",
    )


class IncidentDraft(BaseModel):
    draft_id: str = Field(default="DRF-2026-0001", description="Local draft identifier allocated by a create or prepare tool.")
    draft_kind: Literal["NEW", "CORRECTION", "CANCELLATION"] = Field(
        default="NEW",
        description="NEW, CORRECTION or CANCELLATION.",
    )
    draft_status: Literal["DRAFT", "SIGNED", "EXPORTED", "DISCARDED"] = Field(
        default="DRAFT",
        description="DRAFT, SIGNED, EXPORTED or DISCARDED.",
    )
    incident_id: Optional[str] = Field(
        default=None,
        description="Null for NEW until export; target incident business ID for CORRECTION or CANCELLATION.",
    )
    target_incident_version: Optional[int] = Field(
        default=None,
        description="Null for NEW; the exported version being superseded for a correction or cancellation.",
    )
    occurred_at: str = Field(default=OPENING_TIME, description="Incident occurrence instant in ISO 8601 UTC.")
    area_id: str = Field(default="NR-01", description="On-mountain area ID: NR-01 or SB-02.")
    incident_type: Literal["AVALANCHE_INVOLVEMENT", "INJURY", "EQUIPMENT", "OTHER"] = Field(
        default="OTHER",
        description="AVALANCHE_INVOLVEMENT, INJURY, EQUIPMENT or OTHER.",
    )
    patient_count: int = Field(default=0, ge=0, description="Non-negative integer count of patients on the report.")
    severity: Literal["MINOR", "MODERATE", "SERIOUS"] = Field(
        default="MINOR",
        description="MINOR, MODERATE or SERIOUS; the most serious patient on the report.",
    )
    transport: Literal["SKI_PATROL_SLED", "AMBULANCE", "HELICOPTER", "NONE"] = Field(
        default="NONE",
        description="SKI_PATROL_SLED, AMBULANCE, HELICOPTER or NONE.",
    )
    narrative: Optional[str] = Field(
        default=None,
        description="Local-only incident description; must be non-empty before signature.",
    )
    refusal_of_care_note: Optional[str] = Field(
        default=None,
        description="Local-only refusal or self-evacuation note; required when patient_count is at least 1 and transport is NONE.",
    )
    signing_patroller_id: Optional[str] = Field(default=None, description="Local signer attribution; never on the wire.")
    signed_at: Optional[str] = Field(default=None, description="Local signature instant in ISO 8601 UTC.")
    exported_at: Optional[str] = Field(default=None, description="Local export instant in ISO 8601 UTC.")
    created_at: str = Field(default=OPENING_TIME, description="Local draft creation instant in ISO 8601 UTC.")
    updated_at: str = Field(default=OPENING_TIME, description="Local last-change instant in ISO 8601 UTC.")


class IncidentReport(BaseModel):
    incident_id: str = Field(default="INC-2026-0001", description="Business incident ID in INC-YYYY-NNNN form.")
    incident_version: int = Field(default=1, ge=1, description="Version at least 1; the highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Null for version 1; otherwise the immediately prior incident_version.",
    )
    occurred_at: str = Field(default=OPENING_TIME, description="Incident occurrence instant in ISO 8601 UTC.")
    area_id: str = Field(default="NR-01", description="On-mountain area ID: NR-01 or SB-02.")
    incident_type: Literal["AVALANCHE_INVOLVEMENT", "INJURY", "EQUIPMENT", "OTHER"] = Field(
        default="OTHER",
        description="AVALANCHE_INVOLVEMENT, INJURY, EQUIPMENT or OTHER.",
    )
    patient_count: int = Field(default=0, ge=0, description="Non-negative integer count of patients.")
    severity: Literal["MINOR", "MODERATE", "SERIOUS"] = Field(default="MINOR", description="MINOR, MODERATE or SERIOUS.")
    transport: Literal["SKI_PATROL_SLED", "AMBULANCE", "HELICOPTER", "NONE"] = Field(
        default="NONE",
        description="SKI_PATROL_SLED, AMBULANCE, HELICOPTER or NONE.",
    )
    status: Literal["FINAL", "CANCELLED"] = Field(
        default="FINAL",
        description="FINAL for a normal or corrected report; CANCELLED for a cancellation version.",
    )
    signed_by_patroller_id: str = Field(default="P-001", description="Local signature attribution; never on the wire.")
    signed_at: str = Field(default=OPENING_TIME, description="Local signature instant; never on the wire.")
    exported_at: str = Field(default=OPENING_TIME, description="Local export instant; never on the wire.")
    source_draft_id: str = Field(default="DRF-2026-0001", description="Local draft that produced this report; never on the wire.")


def _default_areas() -> Dict[str, PatrolArea]:
    return {
        "NR-01": PatrolArea(area_id="NR-01", display_name="North Ridge"),
        "SB-02": PatrolArea(area_id="SB-02", display_name="South Bowl"),
    }


def _default_patrollers() -> Dict[str, Patroller]:
    return {
        "P-001": Patroller(patroller_id="P-001", display_name="Patrol Director"),
        "P-002": Patroller(patroller_id="P-002", display_name="Duty Patroller"),
    }


def _default_shared_context() -> Dict[str, SharedContext]:
    return {
        "TAM-01": SharedContext(
            context_id="TAM-01",
            display_name="Tamarack Mountain Resort",
            kind="RESORT",
        ),
        "BR-07": SharedContext(
            context_id="BR-07",
            display_name="Tamarack Pass forecast zone",
            kind="FORECAST_ZONE",
        ),
    }


def _default_terrain_statuses() -> Dict[str, ImportedTerrainStatus]:
    opening = ImportedTerrainStatus(
        terrain_status_id="TS-2026-0115-01",
        terrain_status_version=1,
        supersedes_version=None,
        area_id="NR-01",
        terrain_state="CLOSED",
        reason="AVALANCHE_CONTROL",
        effective_at="2026-01-15T13:45:00Z",
        expected_open_at="2026-01-15T15:00:00Z",
        status="ACTIVE",
        received_at=OPENING_TIME,
    )
    return {_terrain_key(opening.terrain_status_id, opening.terrain_status_version): opening}


class PatrolState(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME,
        description="Workspace clock in ISO 8601 UTC; advanced only by the runtime.",
    )
    patrol_areas: Dict[str, PatrolArea] = Field(
        default_factory=_default_areas,
        description="Shared on-mountain areas usable as incident area_id, keyed by area_id.",
    )
    patrollers: Dict[str, Patroller] = Field(
        default_factory=_default_patrollers,
        description="Local signer roster keyed by patroller_id; never on the wire.",
    )
    shared_context: Dict[str, SharedContext] = Field(
        default_factory=_default_shared_context,
        description="Display-only shared context records keyed by context_id.",
    )
    terrain_statuses: Dict[str, ImportedTerrainStatus] = Field(
        default_factory=_default_terrain_statuses,
        description="Imported peer terrain-status versions keyed by '<terrain_status_id>::v<version>'.",
    )
    incident_drafts: Dict[str, IncidentDraft] = Field(
        default_factory=dict,
        description="Local incident drafts keyed by draft_id.",
    )
    incident_reports: Dict[str, IncidentReport] = Field(
        default_factory=dict,
        description="Exported incident versions keyed by '<incident_id>::v<version>'.",
    )
    draft_seq: int = Field(default=0, ge=0, description="Last allocated local draft sequence number.")
    incident_seq: Dict[str, int] = Field(
        default_factory=dict,
        description="Last allocated incident sequence number per America/Denver calendar year.",
    )

    @model_validator(mode="after")
    def _check_links(self) -> "PatrolState":
        area_ids = sorted(self.patrol_areas)
        for key, row in self.terrain_statuses.items():
            if row.area_id not in self.patrol_areas:
                raise ValueError(f"terrain_statuses/{key}: area_id {row.area_id!r} is not a patrol area; accepted {area_ids}")
        for key, row in self.incident_drafts.items():
            if row.area_id not in self.patrol_areas:
                raise ValueError(f"incident_drafts/{key}: area_id {row.area_id!r} is not a patrol area; accepted {area_ids}")
        for key, row in self.incident_reports.items():
            if row.area_id not in self.patrol_areas:
                raise ValueError(f"incident_reports/{key}: area_id {row.area_id!r} is not a patrol area; accepted {area_ids}")
            if row.incident_version == 1 and row.supersedes_version is not None:
                raise ValueError(f"incident_reports/{key}: version 1 must have supersedes_version null")
            if row.incident_version > 1 and row.supersedes_version != row.incident_version - 1:
                raise ValueError(
                    f"incident_reports/{key}: supersedes_version must be {row.incident_version - 1} for version {row.incident_version}"
                )
        return self


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the patrol's domain invariants for a Seed or Advance edit.

    Args:
        before: State snapshot before the edit, as plain JSON data.
        after: State snapshot the edit would produce, as plain JSON data.
        mode: 'seed' for fixture authoring or 'advance' for runtime effects.

    Returns:
        None; raises ValueError naming the offending record and field when the edit
        breaks reference links, version chains or already-committed history.

    Raises:
        ValueError: when the edit breaks reference links, version chains or committed history.
    """
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be 'seed' or 'advance', got {mode!r}")
    before = before or {}
    after = after or {}

    areas_before = before.get("patrol_areas") or {}
    areas_after = after.get("patrol_areas") or {}
    area_ids = sorted(areas_after)
    for area_id, row in areas_before.items():
        if areas_after.get(area_id) != row:
            raise ValueError(
                f"patrol_areas/{area_id}: shared reference rows are immutable "
                f"(expected {row!r}, got {areas_after.get(area_id)!r})"
            )

    for table in ("patrollers", "shared_context"):
        old_rows = before.get(table) or {}
        new_rows = after.get(table) or {}
        for row_id, row in old_rows.items():
            if new_rows.get(row_id) != row:
                raise ValueError(
                    f"{table}/{row_id}: reference rows are immutable "
                    f"(expected {row!r}, got {new_rows.get(row_id)!r})"
                )

    old_terrain = before.get("terrain_statuses") or {}
    new_terrain = after.get("terrain_statuses") or {}
    for key, row in old_terrain.items():
        if new_terrain.get(key) != row:
            raise ValueError(
                f"terrain_statuses/{key}: imported peer versions are immutable "
                f"(expected {row!r}, got {new_terrain.get(key)!r})"
            )
    for key, row in new_terrain.items():
        version = row.get("terrain_status_version")
        supersedes = row.get("supersedes_version")
        if not isinstance(version, int) or version < 1:
            raise ValueError(f"terrain_statuses/{key}: terrain_status_version must be an integer >= 1, got {version!r}")
        if version == 1 and supersedes is not None:
            raise ValueError(f"terrain_statuses/{key}: version 1 must have supersedes_version null, got {supersedes!r}")
        if version > 1 and supersedes != version - 1:
            raise ValueError(
                f"terrain_statuses/{key}: supersedes_version must be {version - 1} for version {version}, got {supersedes!r}"
            )
        if row.get("area_id") not in areas_after:
            raise ValueError(
                f"terrain_statuses/{key}: area_id {row.get('area_id')!r} is not a patrol area; accepted {area_ids}"
            )

    old_reports = before.get("incident_reports") or {}
    new_reports = after.get("incident_reports") or {}
    for key, row in old_reports.items():
        if new_reports.get(key) != row:
            raise ValueError(
                f"incident_reports/{key}: exported incident versions are immutable "
                f"(expected {row!r}, got {new_reports.get(key)!r})"
            )
    patrollers = after.get("patrollers") or {}
    for key, row in new_reports.items():
        version = row.get("incident_version")
        supersedes = row.get("supersedes_version")
        incident_id = row.get("incident_id")
        if not isinstance(version, int) or version < 1:
            raise ValueError(f"incident_reports/{key}: incident_version must be an integer >= 1, got {version!r}")
        if version == 1 and supersedes is not None:
            raise ValueError(f"incident_reports/{key}: version 1 must have supersedes_version null, got {supersedes!r}")
        if version > 1:
            if supersedes != version - 1:
                raise ValueError(
                    f"incident_reports/{key}: supersedes_version must be {version - 1} for version {version}, got {supersedes!r}"
                )
            predecessor = _report_key(str(incident_id), version - 1)
            if predecessor not in new_reports:
                raise ValueError(f"incident_reports/{key}: predecessor {predecessor} is missing from the state")
        if row.get("area_id") not in areas_after:
            raise ValueError(
                f"incident_reports/{key}: area_id {row.get('area_id')!r} is not a patrol area; accepted {area_ids}"
            )
        if row.get("signed_by_patroller_id") not in patrollers:
            raise ValueError(
                f"incident_reports/{key}: signed_by_patroller_id {row.get('signed_by_patroller_id')!r} is not on the roster; "
                f"accepted {sorted(patrollers)}"
            )

    known_incidents = {row.get("incident_id") for row in new_reports.values()}
    for key, row in (after.get("incident_drafts") or {}).items():
        if row.get("area_id") not in areas_after:
            raise ValueError(
                f"incident_drafts/{key}: area_id {row.get('area_id')!r} is not a patrol area; accepted {area_ids}"
            )
        if row.get("draft_kind") in ("CORRECTION", "CANCELLATION"):
            target = row.get("incident_id")
            if target not in known_incidents:
                raise ValueError(f"incident_drafts/{key}: incident_id {target!r} has no exported incident report")
            target_version = row.get("target_incident_version")
            if _report_key(str(target), target_version) not in new_reports:
                raise ValueError(
                    f"incident_drafts/{key}: target_incident_version {target_version!r} does not exist for {target}"
                )
        signer = row.get("signing_patroller_id")
        if signer is not None and signer not in patrollers:
            raise ValueError(
                f"incident_drafts/{key}: signing_patroller_id {signer!r} is not on the roster; accepted {sorted(patrollers)}"
            )


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class TamarackPatrol:
    """The ski patrol director's workspace at Tamarack Mountain Resort."""

    def __init__(self, config: dict):
        self.config = PatrolState(**config)

    # -- internal helpers --------------------------------------------------- #
    def _install(self, state: PatrolState) -> None:
        self.config = PatrolState.model_validate(state.model_dump())

    def _next_draft_id(self, state: PatrolState) -> str:
        year = _denver_year(state.current_time)
        seq = state.draft_seq
        while True:
            seq += 1
            candidate = f"DRF-{year}-{seq:04d}"
            if candidate not in state.incident_drafts:
                state.draft_seq = seq
                return candidate

    def _next_incident_id(self, state: PatrolState) -> str:
        year = _denver_year(state.current_time)
        taken = {row.incident_id for row in state.incident_reports.values()}
        seq = state.incident_seq.get(year, 0)
        while True:
            seq += 1
            candidate = f"INC-{year}-{seq:04d}"
            if candidate not in taken:
                state.incident_seq[year] = seq
                return candidate

    def _require_draft(self, state: PatrolState, draft_id: object) -> IncidentDraft:
        text = _require_str(draft_id, "draft_id")
        draft = state.incident_drafts.get(text)
        if draft is None:
            raise Refusal("DRAFT_NOT_FOUND", f"no incident draft {text!r} exists", "draft_id")
        return draft

    def _require_current_target(self, state: PatrolState, draft: IncidentDraft) -> int:
        current = _current_incident_version(state, str(draft.incident_id))
        if current is None:
            raise Refusal(
                "INCIDENT_NOT_FOUND",
                f"no exported incident report exists for incident_id {draft.incident_id!r}",
                "incident_id",
            )
        if draft.target_incident_version != current:
            raise Refusal(
                "STALE_TARGET_VERSION",
                f"draft {draft.draft_id} targets {draft.incident_id} v{draft.target_incident_version} "
                f"but the current version is v{current}; discard it and prepare against v{current}",
                "target_incident_version",
            )
        target_row = _report_by_version(state, str(draft.incident_id), current)
        if target_row is not None and target_row.status == "CANCELLED":
            raise Refusal(
                "TERMINAL_INCIDENT",
                f"incident {draft.incident_id} is CANCELLED at v{current}; the series is terminal",
                "incident_id",
            )
        return current

    # -- terrain status intake --------------------------------------------- #
    @tool
    def import_terrain_status(
        self,
        terrain_status_id: str,
        terrain_status_version: int,
        supersedes_version: Optional[int],
        area_id: AreaId,
        terrain_state: TerrainState,
        reason: str,
        effective_at: str,
        expected_open_at: Optional[str],
        status: TerrainWireStatus,
    ) -> dict:
        """Store one peer terrain-status wire version as imported evidence.

        Args:
            terrain_status_id: Peer terrain-status series ID, e.g. 'TS-2026-0115-01'.
            terrain_status_version: Version number, at least 1.
            supersedes_version: Null for version 1, otherwise exactly terrain_status_version - 1; the predecessor may not have arrived yet.
            area_id: Shared on-mountain area ID: 'NR-01' or 'SB-02'.
            terrain_state: Imported peer state: 'OPEN', 'CLOSED' or 'ON_HOLD'.
            reason: Peer-supplied reason text such as 'AVALANCHE_CONTROL'.
            effective_at: ISO 8601 UTC instant the peer state takes effect; may lie in the future.
            expected_open_at: ISO 8601 UTC reopening estimate, or null when the peer gives none.
            status: Peer wire status: 'ACTIVE' or 'CANCELLED'.

        Returns:
            The stored version with every wire key plus received_at and is_current;
            a duplicate ID and version returns an error envelope with no write.
        """
        try:
            _require_str(terrain_status_id, "terrain_status_id")
            version = _require_int(terrain_status_version, "terrain_status_version", minimum=1)
            if supersedes_version is None:
                if version != 1:
                    raise Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"supersedes_version must be {version - 1} for terrain_status_version {version}",
                        "supersedes_version",
                    )
            else:
                _require_int(supersedes_version, "supersedes_version", minimum=1)
                if version == 1:
                    raise Refusal(
                        "INVALID_VERSION_CHAIN",
                        "terrain_status_version 1 must have supersedes_version null",
                        "supersedes_version",
                    )
                if supersedes_version != version - 1:
                    raise Refusal(
                        "INVALID_VERSION_CHAIN",
                        f"supersedes_version must be {version - 1} for terrain_status_version {version}",
                        "supersedes_version",
                    )
            if terrain_state not in TERRAIN_STATES:
                raise Refusal(
                    "INVALID_TERRAIN_STATE",
                    f"terrain_state {terrain_state!r} is not one of {TERRAIN_STATES}",
                    "terrain_state",
                )
            if status not in TERRAIN_WIRE_STATUSES:
                raise Refusal(
                    "INVALID_TERRAIN_STATUS",
                    f"status {status!r} is not one of {TERRAIN_WIRE_STATUSES}",
                    "status",
                )
            _validate_area(self.config, area_id)
            _require_str(reason, "reason")
            _parse_ts(effective_at, "effective_at")
            if expected_open_at is not None:
                _parse_ts(expected_open_at, "expected_open_at")

            key = _terrain_key(terrain_status_id, version)
            if key in self.config.terrain_statuses:
                raise Refusal(
                    "DUPLICATE_TERRAIN_STATUS_VERSION",
                    f"terrain_status_id {terrain_status_id!r} and terrain_status_version {version} already exist",
                    "terrain_status_version",
                )

            state = self.config.model_copy(deep=True)
            state.terrain_statuses[key] = ImportedTerrainStatus(
                terrain_status_id=terrain_status_id,
                terrain_status_version=version,
                supersedes_version=supersedes_version,
                area_id=area_id,
                terrain_state=terrain_state,
                reason=reason,
                effective_at=effective_at,
                expected_open_at=expected_open_at,
                status=status,
                received_at=self.config.current_time,
            )
            self._install(state)
            current = _current_terrain_versions(self.config).get(terrain_status_id) == version
            return _terrain_payload(self.config.terrain_statuses[key], current)
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_terrain_statuses(
        self,
        area_id: Optional[AreaId] = None,
        terrain_state: Optional[TerrainState] = None,
        terrain_status_id: Optional[str] = None,
        current_only: bool = False,
    ) -> dict:
        """List imported terrain-status versions without any state change.

        Args:
            area_id: Keep only versions for this shared area ID: 'NR-01' or 'SB-02'.
            terrain_state: Keep only versions in this imported state: 'OPEN', 'CLOSED' or 'ON_HOLD'.
            terrain_status_id: Keep only versions of this peer terrain-status series.
            current_only: When true, keep only the highest version per terrain_status_id regardless of arrival order.

        Returns:
            An items array of every retained wire key plus received_at and is_current for each
            version, sorted by terrain_status_id then version. effective_at is not applied.
        """
        try:
            only_current = _require_bool(current_only, "current_only")
            if area_id is not None and area_id not in self.config.patrol_areas:
                raise Refusal(
                    "UNKNOWN_AREA",
                    f"area_id {area_id!r} is not a patrol area; accepted {sorted(self.config.patrol_areas)}",
                    "area_id",
                )
            if terrain_state is not None and terrain_state not in TERRAIN_STATES:
                raise Refusal(
                    "INVALID_TERRAIN_STATE",
                    f"terrain_state {terrain_state!r} is not one of {TERRAIN_STATES}",
                    "terrain_state",
                )
            if terrain_status_id is not None:
                _require_str(terrain_status_id, "terrain_status_id")
            current_versions = _current_terrain_versions(self.config)
            rows = sorted(
                self.config.terrain_statuses.values(),
                key=lambda row: (row.terrain_status_id, row.terrain_status_version),
            )
            items: List[dict] = []
            for row in rows:
                is_current = current_versions.get(row.terrain_status_id) == row.terrain_status_version
                if only_current and not is_current:
                    continue
                if area_id is not None and row.area_id != area_id:
                    continue
                if terrain_state is not None and row.terrain_state != terrain_state:
                    continue
                if terrain_status_id is not None and row.terrain_status_id != terrain_status_id:
                    continue
                items.append(_terrain_payload(row, is_current))
            return {"items": items}
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_reference_data(self) -> dict:
        """List the areas, signers, shared context and closed vocabularies used by incident work.

        Returns:
            An object with areas (area_id, display_name), patrollers (patroller_id, display_name),
            context (context_id, display_name, kind) and the enum lists for incident_type,
            severity, transport, terrain_state, incident_status and terrain_status_status.
        """
        areas = [
            {"area_id": row.area_id, "display_name": row.display_name}
            for row in sorted(self.config.patrol_areas.values(), key=lambda row: row.area_id)
        ]
        patrollers = [
            {"patroller_id": row.patroller_id, "display_name": row.display_name}
            for row in sorted(self.config.patrollers.values(), key=lambda row: row.patroller_id)
        ]
        context = [
            {"context_id": row.context_id, "display_name": row.display_name, "kind": row.kind}
            for row in sorted(self.config.shared_context.values(), key=lambda row: row.context_id)
        ]
        return {
            "areas": areas,
            "patrollers": patrollers,
            "context": context,
            "enums": {
                "incident_type": list(INCIDENT_TYPES),
                "severity": list(SEVERITIES),
                "transport": list(TRANSPORTS),
                "terrain_state": list(TERRAIN_STATES),
                "incident_status": list(INCIDENT_STATUSES),
                "terrain_status_status": list(TERRAIN_WIRE_STATUSES),
            },
        }

    # -- incident drafts ---------------------------------------------------- #
    @tool
    def create_incident_draft(
        self,
        occurred_at: str,
        area_id: AreaId,
        incident_type: IncidentType,
        patient_count: int,
        severity: Severity,
        transport: Transport,
        narrative: Optional[str] = None,
        refusal_of_care_note: Optional[str] = None,
    ) -> dict:
        """Create an unsent NEW incident draft; no peer record is produced.

        Args:
            occurred_at: Incident occurrence instant in ISO 8601 UTC; may equal but not exceed the workspace clock.
            area_id: On-mountain area ID: 'NR-01' or 'SB-02'.
            incident_type: 'AVALANCHE_INVOLVEMENT', 'INJURY', 'EQUIPMENT' or 'OTHER'.
            patient_count: Non-negative integer count of patients.
            severity: 'MINOR', 'MODERATE' or 'SERIOUS' for the most serious patient.
            transport: 'SKI_PATROL_SLED', 'AMBULANCE', 'HELICOPTER' or 'NONE'.
            narrative: Local-only incident description; required before signature.
            refusal_of_care_note: Local-only refusal or self-evacuation note; required when patient_count is at least 1 and transport is 'NONE'.

        Returns:
            The stored draft with its new draft_id and every draft field. Imported terrain
            status, missions and road records are never consulted; a closed area does not block it.
        """
        try:
            _validate_incident_values(
                self.config,
                occurred_at,
                area_id,
                incident_type,
                patient_count,
                severity,
                transport,
                refusal_of_care_note,
            )
            if narrative is not None:
                _require_str(narrative, "narrative", allow_blank=True)
            if refusal_of_care_note is not None:
                _require_str(refusal_of_care_note, "refusal_of_care_note", allow_blank=True)

            state = self.config.model_copy(deep=True)
            draft_id = self._next_draft_id(state)
            state.incident_drafts[draft_id] = IncidentDraft(
                draft_id=draft_id,
                draft_kind="NEW",
                draft_status="DRAFT",
                incident_id=None,
                target_incident_version=None,
                occurred_at=occurred_at,
                area_id=area_id,
                incident_type=incident_type,
                patient_count=patient_count,
                severity=severity,
                transport=transport,
                narrative=narrative,
                refusal_of_care_note=refusal_of_care_note,
                signing_patroller_id=None,
                signed_at=None,
                exported_at=None,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            self._install(state)
            return _draft_payload(self.config.incident_drafts[draft_id])
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def edit_incident_draft(
        self,
        draft_id: str,
        occurred_at: Optional[str] = None,
        area_id: Optional[AreaId] = None,
        incident_type: Optional[IncidentType] = None,
        patient_count: Optional[int] = None,
        severity: Optional[Severity] = None,
        transport: Optional[Transport] = None,
        narrative: Optional[str] = None,
        refusal_of_care_note: Optional[str] = None,
    ) -> dict:
        """Correct fields on an unsent NEW or CORRECTION draft before signature.

        Args:
            draft_id: Local draft identifier returned by create_incident_draft or prepare_incident_correction.
            occurred_at: Corrected occurrence instant in ISO 8601 UTC; may equal but not exceed the workspace clock.
            area_id: Corrected on-mountain area ID: 'NR-01' or 'SB-02'.
            incident_type: Corrected 'AVALANCHE_INVOLVEMENT', 'INJURY', 'EQUIPMENT' or 'OTHER'.
            patient_count: Corrected non-negative patient count.
            severity: Corrected 'MINOR', 'MODERATE' or 'SERIOUS'.
            transport: Corrected 'SKI_PATROL_SLED', 'AMBULANCE', 'HELICOPTER' or 'NONE'.
            narrative: Corrected local-only incident description.
            refusal_of_care_note: Corrected local-only refusal or self-evacuation note.

        Returns:
            The updated draft; no wire version is created. Only supplied fields change, and
            CANCELLATION drafts, SIGNED, EXPORTED and DISCARDED drafts are refused with no write.
        """
        try:
            text_id = _require_str(draft_id, "draft_id")
            if all(
                value is None
                for value in (
                    occurred_at,
                    area_id,
                    incident_type,
                    patient_count,
                    severity,
                    transport,
                    narrative,
                    refusal_of_care_note,
                )
            ):
                raise Refusal("NO_EDITABLE_FIELD", "supply at least one editable draft field", "draft_id")
            draft = self._require_draft(self.config, text_id)
            if draft.draft_status != "DRAFT":
                raise Refusal(
                    "DRAFT_NOT_EDITABLE",
                    f"draft {text_id} is {draft.draft_status}; only DRAFT drafts can be edited",
                    "draft_id",
                )
            if draft.draft_kind not in ("NEW", "CORRECTION"):
                raise Refusal(
                    "DRAFT_NOT_EDITABLE",
                    f"draft {text_id} is a {draft.draft_kind} draft and is not editable",
                    "draft_id",
                )

            new_occurred_at = draft.occurred_at if occurred_at is None else occurred_at
            new_area_id = draft.area_id if area_id is None else area_id
            new_incident_type = draft.incident_type if incident_type is None else incident_type
            new_patient_count = draft.patient_count if patient_count is None else patient_count
            new_severity = draft.severity if severity is None else severity
            new_transport = draft.transport if transport is None else transport
            new_narrative = draft.narrative if narrative is None else narrative
            new_refusal = draft.refusal_of_care_note if refusal_of_care_note is None else refusal_of_care_note

            _validate_incident_values(
                self.config,
                new_occurred_at,
                new_area_id,
                new_incident_type,
                new_patient_count,
                new_severity,
                new_transport,
                new_refusal,
            )

            state = self.config.model_copy(deep=True)
            row = state.incident_drafts[text_id]
            row.occurred_at = new_occurred_at
            row.area_id = new_area_id
            row.incident_type = new_incident_type
            row.patient_count = new_patient_count
            row.severity = new_severity
            row.transport = new_transport
            row.narrative = new_narrative
            row.refusal_of_care_note = new_refusal
            row.updated_at = self.config.current_time
            self._install(state)
            return _draft_payload(self.config.incident_drafts[text_id])
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def discard_incident_draft(self, draft_id: str) -> dict:
        """Abandon an unexported draft, including a signed but stale one, with no peer effect.

        Args:
            draft_id: Local draft identifier to abandon.

        Returns:
            The discarded draft, still readable in list_incident_drafts; drafts already
            DISCARDED or EXPORTED are refused with no write.
        """
        try:
            text_id = _require_str(draft_id, "draft_id")
            draft = self._require_draft(self.config, text_id)
            if draft.draft_status in ("DISCARDED", "EXPORTED"):
                raise Refusal(
                    "DRAFT_NOT_DISCARDABLE",
                    f"draft {text_id} is {draft.draft_status} and cannot be discarded",
                    "draft_id",
                )
            state = self.config.model_copy(deep=True)
            row = state.incident_drafts[text_id]
            row.draft_status = "DISCARDED"
            row.updated_at = self.config.current_time
            self._install(state)
            return _draft_payload(self.config.incident_drafts[text_id])
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def sign_incident_draft(self, draft_id: str, patroller_id: str) -> dict:
        """Authorize a complete draft with a patroller signature, locking it for export.

        Args:
            draft_id: Local DRAFT draft identifier to authorize.
            patroller_id: Local signer ID from list_reference_data.

        Returns:
            The signed draft with signing_patroller_id and signed_at; no wire record is created.
            Incomplete drafts, a target version that is no longer current, or an unknown
            signer are refused with no write.
        """
        try:
            text_id = _require_str(draft_id, "draft_id")
            signer = _require_str(patroller_id, "patroller_id")
            draft = self._require_draft(self.config, text_id)
            if signer not in self.config.patrollers:
                raise Refusal(
                    "UNKNOWN_PATROLLER",
                    f"patroller_id {signer!r} is not on the roster; accepted {sorted(self.config.patrollers)}",
                    "patroller_id",
                )
            if draft.draft_status != "DRAFT":
                raise Refusal(
                    "DRAFT_NOT_SIGNABLE",
                    f"draft {text_id} is {draft.draft_status}; only DRAFT drafts can be signed",
                    "draft_id",
                )
            require_note = draft.draft_kind != "CANCELLATION"
            _validate_incident_values(
                self.config,
                draft.occurred_at,
                draft.area_id,
                draft.incident_type,
                draft.patient_count,
                draft.severity,
                draft.transport,
                draft.refusal_of_care_note,
                require_refusal_note=require_note,
            )
            if not isinstance(draft.narrative, str) or not draft.narrative.strip():
                raise Refusal(
                    "NARRATIVE_REQUIRED",
                    f"draft {text_id} has no narrative; record the incident description before signing",
                    "narrative",
                )
            if draft.draft_kind in ("CORRECTION", "CANCELLATION"):
                self._require_current_target(self.config, draft)

            state = self.config.model_copy(deep=True)
            row = state.incident_drafts[text_id]
            row.signing_patroller_id = signer
            row.signed_at = self.config.current_time
            row.updated_at = self.config.current_time
            row.draft_status = "SIGNED"
            self._install(state)
            return _draft_payload(self.config.incident_drafts[text_id])
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def prepare_incident_correction(self, incident_id: str) -> dict:
        """Open a correction draft bound to the current exported version of an incident.

        Args:
            incident_id: Exported incident business ID in INC-YYYY-NNNN form.

        Returns:
            A new DRAFT CORRECTION draft with target_incident_version set to the current
            version and the six wire business values copied from it; narrative and
            refusal_of_care_note start null and a fresh signature is required before export.
        """
        try:
            target = _require_str(incident_id, "incident_id")
            current = _current_incident_version(self.config, target)
            if current is None:
                raise Refusal(
                    "INCIDENT_NOT_FOUND",
                    f"no exported incident report exists for incident_id {target!r}",
                    "incident_id",
                )
            current_row = _report_by_version(self.config, target, current)
            if current_row is None:
                raise Refusal(
                    "INCIDENT_NOT_FOUND",
                    f"no exported incident report exists for incident_id {target!r} v{current}",
                    "incident_id",
                )
            if current_row.status == "CANCELLED":
                raise Refusal(
                    "TERMINAL_INCIDENT",
                    f"incident {target} is CANCELLED at v{current}; the series is terminal",
                    "incident_id",
                )
            state = self.config.model_copy(deep=True)
            draft_id = self._next_draft_id(state)
            state.incident_drafts[draft_id] = IncidentDraft(
                draft_id=draft_id,
                draft_kind="CORRECTION",
                draft_status="DRAFT",
                incident_id=target,
                target_incident_version=current,
                occurred_at=current_row.occurred_at,
                area_id=current_row.area_id,
                incident_type=current_row.incident_type,
                patient_count=current_row.patient_count,
                severity=current_row.severity,
                transport=current_row.transport,
                narrative=None,
                refusal_of_care_note=None,
                signing_patroller_id=None,
                signed_at=None,
                exported_at=None,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            self._install(state)
            return _draft_payload(self.config.incident_drafts[draft_id])
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def prepare_incident_cancellation(self, incident_id: str, narrative: str) -> dict:
        """Open a CANCELLED-version draft for the current version of an exported incident.

        Args:
            incident_id: Exported incident business ID in INC-YYYY-NNNN form.
            narrative: Required local-only reason the report should not stand, e.g. duplicate entry or wrong mountain.

        Returns:
            A new DRAFT CANCELLATION draft with target_incident_version set to the current
            version, the six wire business values copied from it and narrative set from the
            reason. It is not editable and must be signed and exported to add the CANCELLED version.
        """
        try:
            target = _require_str(incident_id, "incident_id")
            reason = _require_str(narrative, "narrative")
            current = _current_incident_version(self.config, target)
            if current is None:
                raise Refusal(
                    "INCIDENT_NOT_FOUND",
                    f"no exported incident report exists for incident_id {target!r}",
                    "incident_id",
                )
            current_row = _report_by_version(self.config, target, current)
            if current_row is None:
                raise Refusal(
                    "INCIDENT_NOT_FOUND",
                    f"no exported incident report exists for incident_id {target!r} v{current}",
                    "incident_id",
                )
            if current_row.status == "CANCELLED":
                raise Refusal(
                    "TERMINAL_INCIDENT",
                    f"incident {target} is CANCELLED at v{current}; the series is terminal",
                    "incident_id",
                )
            state = self.config.model_copy(deep=True)
            draft_id = self._next_draft_id(state)
            state.incident_drafts[draft_id] = IncidentDraft(
                draft_id=draft_id,
                draft_kind="CANCELLATION",
                draft_status="DRAFT",
                incident_id=target,
                target_incident_version=current,
                occurred_at=current_row.occurred_at,
                area_id=current_row.area_id,
                incident_type=current_row.incident_type,
                patient_count=current_row.patient_count,
                severity=current_row.severity,
                transport=current_row.transport,
                narrative=reason,
                refusal_of_care_note=None,
                signing_patroller_id=None,
                signed_at=None,
                exported_at=None,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            self._install(state)
            return _draft_payload(self.config.incident_drafts[draft_id])
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_incident_drafts(
        self,
        draft_id: Optional[str] = None,
        draft_status: Optional[DraftStatus] = None,
        draft_kind: Optional[DraftKind] = None,
        target_incident_id: Optional[str] = None,
    ) -> dict:
        """List local incident drafts by status, kind or target incident with no state change.

        Args:
            draft_id: Keep only this local draft identifier.
            draft_status: Keep only drafts in 'DRAFT', 'SIGNED', 'EXPORTED' or 'DISCARDED'.
            draft_kind: Keep only 'NEW', 'CORRECTION' or 'CANCELLATION' drafts.
            target_incident_id: Keep only drafts whose incident_id equals this exported incident business ID.

        Returns:
            An items array holding every draft field, including local narrative, refusal note and
            signature audit values, sorted by draft_id. DISCARDED and EXPORTED drafts remain readable.
        """
        try:
            if draft_id is not None:
                _require_str(draft_id, "draft_id")
            if draft_status is not None and draft_status not in ("DRAFT", "SIGNED", "EXPORTED", "DISCARDED"):
                raise Refusal(
                    "INVALID_DRAFT_STATUS",
                    f"draft_status {draft_status!r} is not one of ['DRAFT', 'SIGNED', 'EXPORTED', 'DISCARDED']",
                    "draft_status",
                )
            if draft_kind is not None and draft_kind not in ("NEW", "CORRECTION", "CANCELLATION"):
                raise Refusal(
                    "INVALID_DRAFT_KIND",
                    f"draft_kind {draft_kind!r} is not one of ['NEW', 'CORRECTION', 'CANCELLATION']",
                    "draft_kind",
                )
            if target_incident_id is not None:
                _require_str(target_incident_id, "target_incident_id")
            rows = sorted(self.config.incident_drafts.values(), key=lambda row: row.draft_id)
            items: List[dict] = []
            for row in rows:
                if draft_id is not None and row.draft_id != draft_id:
                    continue
                if draft_status is not None and row.draft_status != draft_status:
                    continue
                if draft_kind is not None and row.draft_kind != draft_kind:
                    continue
                if target_incident_id is not None and row.incident_id != target_incident_id:
                    continue
                items.append(_draft_payload(row))
            return {"items": items}
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def export_incident_report(self, draft_id: str) -> dict:
        """Emit one signed draft as the next immutable incident wire version.

        Args:
            draft_id: Local SIGNED draft identifier to export.

        Returns:
            The flat incident wire object with exactly incident_id, incident_version,
            supersedes_version, occurred_at, area_id, incident_type, patient_count,
            severity, transport and status. A draft that is not signed, or a correction or
            cancellation whose target is no longer current, is refused with no write.
        """
        try:
            text_id = _require_str(draft_id, "draft_id")
            draft = self._require_draft(self.config, text_id)
            if draft.draft_status == "EXPORTED":
                raise Refusal(
                    "DRAFT_ALREADY_EXPORTED",
                    f"draft {text_id} was already exported as {draft.incident_id}",
                    "draft_id",
                )
            if draft.draft_status == "DISCARDED":
                raise Refusal(
                    "DRAFT_DISCARDED",
                    f"draft {text_id} was discarded and cannot be exported",
                    "draft_id",
                )
            if draft.draft_status != "SIGNED":
                raise Refusal(
                    "DRAFT_NOT_SIGNED",
                    f"draft {text_id} is {draft.draft_status}; sign_incident_draft before export",
                    "draft_id",
                )

            state = self.config.model_copy(deep=True)
            row = state.incident_drafts[text_id]
            if row.draft_kind == "NEW":
                incident_id = self._next_incident_id(state)
                incident_version = 1
                supersedes_version: Optional[int] = None
                wire_status = "FINAL"
            else:
                target_version = self._require_current_target(state, row)
                incident_id = str(row.incident_id)
                incident_version = target_version + 1
                supersedes_version = target_version
                wire_status = "CANCELLED" if row.draft_kind == "CANCELLATION" else "FINAL"

            report = IncidentReport(
                incident_id=incident_id,
                incident_version=incident_version,
                supersedes_version=supersedes_version,
                occurred_at=row.occurred_at,
                area_id=row.area_id,
                incident_type=row.incident_type,
                patient_count=row.patient_count,
                severity=row.severity,
                transport=row.transport,
                status=wire_status,
                signed_by_patroller_id=str(row.signing_patroller_id),
                signed_at=str(row.signed_at),
                exported_at=state.current_time,
                source_draft_id=row.draft_id,
            )
            state.incident_reports[_report_key(incident_id, incident_version)] = report
            row.draft_status = "EXPORTED"
            row.incident_id = incident_id
            row.exported_at = state.current_time
            row.updated_at = state.current_time
            self._install(state)
            return _report_wire(self.config.incident_reports[_report_key(incident_id, incident_version)])
        except Refusal as refusal:
            return refusal.envelope()

    @tool
    def list_incident_reports(
        self,
        incident_id: Optional[str] = None,
        status: Optional[IncidentWireStatus] = None,
        current_only: bool = False,
    ) -> dict:
        """List exported incident versions, optionally only the current version, with no state change.

        Args:
            incident_id: Keep only versions of this incident business ID in INC-YYYY-NNNN form.
            status: Keep only 'FINAL' or 'CANCELLED' wire versions.
            current_only: When true, keep only the highest incident_version per incident_id.

        Returns:
            An items array holding every wire key plus signed_by_patroller_id, signed_at,
            exported_at, source_draft_id and is_current, sorted by incident_id then version.
        """
        try:
            if incident_id is not None:
                _require_str(incident_id, "incident_id")
            if status is not None and status not in INCIDENT_STATUSES:
                raise Refusal(
                    "INVALID_INCIDENT_STATUS",
                    f"status {status!r} is not one of {INCIDENT_STATUSES}",
                    "status",
                )
            only_current = _require_bool(current_only, "current_only")
            rows = sorted(
                self.config.incident_reports.values(),
                key=lambda row: (row.incident_id, row.incident_version),
            )
            items: List[dict] = []
            for row in rows:
                is_current = _current_incident_version(self.config, row.incident_id) == row.incident_version
                if only_current and not is_current:
                    continue
                if incident_id is not None and row.incident_id != incident_id:
                    continue
                if status is not None and row.status != status:
                    continue
                items.append(_report_payload(row, is_current))
            return {"items": items}
        except Refusal as refusal:
            return refusal.envelope()


DATABASE_SCHEMA = [
    PatrolArea,
    Patroller,
    SharedContext,
    ImportedTerrainStatus,
    IncidentDraft,
    IncidentReport,
    PatrolState,
]

TOOL_CLASS = TamarackPatrol
