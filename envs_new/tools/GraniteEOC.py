"""Granite County Emergency Operations Center (GraniteEOC) duty-officer workspace.

The EOC imports versioned peer wires (GraniteFire resource requests, GraniteRoads road
statuses, GraniteHospital capacity reports, GraniteShelter shelter statuses) and exports
versioned mission assignments to GraniteRoads and shelter activations to GraniteShelter.
It coordinates county support; it never performs field work or edits a peer's records.
"""

import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------------------
# Closed vocabularies
# --------------------------------------------------------------------------------------

IncidentType = Literal[
    "WILDLAND_FIRE", "STRUCTURE_FIRE", "MEDICAL", "MEDICAL_STANDBY", "HAZMAT", "OTHER"
]
ResourceType = Literal[
    "WILDLAND_ENGINE", "STRUCTURE_ENGINE", "WATER_TENDER", "DOZER", "CREW", "MEDICAL_UNIT", "OTHER"
]
ResourceRequestStatus = Literal["OPEN", "FILLED", "WITHDRAWN", "CANCELLED"]
ClosureStatus = Literal["OPEN", "CLOSED", "RESTRICTED"]
RoadStatusLifecycle = Literal["ACTIVE", "RETIRED"]
CapacityLifecycle = Literal["CURRENT", "RETIRED"]
ShelterStatusLifecycle = Literal["CURRENT", "RETIRED"]
EmergencyDepartmentStatus = Literal["OPEN", "SATURATED", "DIVERSION"]
MissionType = Literal["ROAD_CLOSURE", "TRAFFIC_CONTROL", "EVACUATION_SUPPORT", "OTHER"]
MissionStatus = Literal["ASSIGNED", "IN_PROGRESS", "COMPLETE", "CANCELLED"]
ShelterActivationStatus = Literal["ACTIVATION_REQUESTED", "ACTIVE", "CLOSED", "CANCELLED"]
ReceiptState = Literal["CURRENT", "SUPERSEDED", "HELD_PENDING_PREDECESSOR"]
AgencyId = Literal["GCC911", "GCEOC", "GNFD", "GCEMS", "GCRD", "GRMC", "GCSHL"]

RESOURCE_TYPES = (
    "WILDLAND_ENGINE", "STRUCTURE_ENGINE", "WATER_TENDER", "DOZER", "CREW", "MEDICAL_UNIT", "OTHER"
)
RESOURCE_REQUEST_STATUSES = ("OPEN", "FILLED", "WITHDRAWN", "CANCELLED")
CLOSURE_STATUSES = ("OPEN", "CLOSED", "RESTRICTED")
ROAD_STATUS_LIFECYCLES = ("ACTIVE", "RETIRED")
CAPACITY_LIFECYCLES = ("CURRENT", "RETIRED")
SHELTER_STATUS_LIFECYCLES = ("CURRENT", "RETIRED")
ED_STATUSES = ("OPEN", "SATURATED", "DIVERSION")
MISSION_TYPES = ("ROAD_CLOSURE", "TRAFFIC_CONTROL", "EVACUATION_SUPPORT", "OTHER")
MISSION_STATUSES = ("ASSIGNED", "IN_PROGRESS", "COMPLETE", "CANCELLED")
SHELTER_ACTIVATION_STATUSES = ("ACTIVATION_REQUESTED", "ACTIVE", "CLOSED", "CANCELLED")
AGENCY_IDS = ("GCC911", "GCEOC", "GNFD", "GCEMS", "GCRD", "GRMC", "GCSHL")

INCIDENT_PATTERN = re.compile(r"^INC-\d{4}-\d{4}$")
OPERATIONAL_PERIOD_PATTERN = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (DAY|NIGHT)$")
SEASON_START = date(2026, 5, 1)
SEASON_END = date(2026, 10, 31)

WIRE_ENVELOPE_FIELDS = ("receipt_state", "missing_predecessor")


# --------------------------------------------------------------------------------------
# Schema
# --------------------------------------------------------------------------------------

class MissingPredecessor(BaseModel):
    """Pointer, kept outside the wire, to the predecessor version a held reissue needs."""

    id: str = Field(..., description="Business ID of the predecessor record the reissue names.")
    version: int = Field(
        ..., ge=1,
        description="Predecessor version that must become the receiver's highest version to clear the hold.",
    )


class Agency(BaseModel):
    """County agency reference row."""

    agency_id: str = Field(..., description="Agency reference ID, e.g. GCRD.")
    name: str = Field(..., description="Agency display name.")


class ShelterSite(BaseModel):
    """Shelter site reference row."""

    shelter_site_id: str = Field(..., description="Shelter site reference ID, e.g. SHL-02.")
    name: str = Field(..., description="Shelter site display name.")


class Facility(BaseModel):
    """Facility reference row."""

    facility_id: str = Field(..., description="Facility reference ID, e.g. GRMC.")
    name: str = Field(..., description="Facility display name.")


def _default_agencies() -> List[Agency]:
    return [
        Agency(agency_id="GCC911", name="Granite County 911 Communications"),
        Agency(agency_id="GCEOC", name="Granite County Emergency Operations Center"),
        Agency(agency_id="GNFD", name="Granite Fire Rescue District"),
        Agency(agency_id="GCEMS", name="Granite Ambulance Service"),
        Agency(agency_id="GCRD", name="Granite County Road Department"),
        Agency(agency_id="GRMC", name="Granite Regional Medical Center"),
        Agency(agency_id="GCSHL", name="Granite County Shelter Team"),
    ]


def _default_shelter_sites() -> List[ShelterSite]:
    return [ShelterSite(shelter_site_id="SHL-02", name="Granite Fairgrounds Exhibit Hall")]


def _default_facilities() -> List[Facility]:
    return [Facility(facility_id="GRMC", name="Granite Regional Medical Center")]


class ReferenceCatalog(BaseModel):
    """Static county reference catalog shipped read-only with the environment."""

    agencies: List[Agency] = Field(
        default_factory=_default_agencies,
        description="County agency reference rows; used to validate agency references.",
    )
    shelter_sites: List[ShelterSite] = Field(
        default_factory=_default_shelter_sites,
        description="Shelter site reference rows; SHL-02 is the shared Granite Fairgrounds site.",
    )
    facilities: List[Facility] = Field(
        default_factory=_default_facilities,
        description="Facility reference rows; GRMC is the shared regional hospital.",
    )


class ReceivedResourceRequest(BaseModel):
    """Immutable received copy of one GraniteFire resource-request wire version."""

    resource_request_id: str = Field(..., description="GraniteFire business identity; same ID across corrections.")
    request_version: int = Field(..., ge=1, description="Integer starting at 1; the highest version under the ID is current.")
    supersedes_resource_request_id: Optional[str] = Field(
        None, description="Prior resource_request_id named by a retire-and-reissue; null otherwise."
    )
    supersedes_version: Optional[int] = Field(
        None, ge=1, description="Prior current request_version named by a reissue; null otherwise."
    )
    incident_id: str = Field(..., description="Granite County incident reference; fixed under the ID.")
    requesting_agency_id: AgencyId = Field(..., description="Listed agency ID of the requester; fixed under the ID.")
    resource_type: ResourceType = Field(..., description="Typed resource requested; fixed under the ID.")
    quantity: int = Field(..., ge=0, description="Non-negative integer count of resource units requested.")
    needed_by: str = Field(..., description="Planned ISO 8601 UTC instant by which the resource is needed.")
    operational_period: str = Field(
        ..., description="'YYYY-MM-DD DAY' or 'YYYY-MM-DD NIGHT' evaluated in America/Denver."
    )
    status: ResourceRequestStatus = Field(..., description="Peer-written OPEN, FILLED, WITHDRAWN or CANCELLED.")
    receipt_state: ReceiptState = Field(
        "CURRENT", description="Local outside the wire: CURRENT, SUPERSEDED or HELD_PENDING_PREDECESSOR."
    )
    missing_predecessor: Optional[MissingPredecessor] = Field(
        None, description="Local outside the wire: predecessor still needed to clear a hold."
    )


class ReceivedRoadStatus(BaseModel):
    """Immutable received copy of one GraniteRoads road-status wire version."""

    road_status_id: str = Field(..., description="GraniteRoads business identity; same ID across corrections.")
    status_version: int = Field(..., ge=1, description="Integer starting at 1; the highest version under the ID is current.")
    supersedes_road_status_id: Optional[str] = Field(
        None, description="Prior road_status_id named by a retire-and-reissue; null otherwise."
    )
    supersedes_version: Optional[int] = Field(
        None, ge=1, description="Prior current status_version named by a reissue; null otherwise."
    )
    incident_id: str = Field(..., description="Granite County incident reference; fixed under the ID.")
    mission_assignment_id: str = Field(..., description="EOC mission assignment ID being answered; fixed under the ID.")
    mission_assignment_version: int = Field(
        ..., ge=1, description="EOC mission version the reported work answers."
    )
    road_segment: str = Field(..., description="Producer-supplied road segment label; fixed under the ID.")
    closure_status: ClosureStatus = Field(..., description="OPEN, CLOSED or RESTRICTED.")
    effective_at: str = Field(..., description="Actual ISO 8601 UTC instant; fixed under the ID.")
    estimated_reopen_at: Optional[str] = Field(
        None, description="Planned ISO 8601 UTC estimate; null means unknown."
    )
    status: RoadStatusLifecycle = Field(..., description="ACTIVE or RETIRED; RETIRED is terminal for the chain.")
    receipt_state: ReceiptState = Field(
        "CURRENT", description="Local outside the wire: CURRENT, SUPERSEDED or HELD_PENDING_PREDECESSOR."
    )
    missing_predecessor: Optional[MissingPredecessor] = Field(
        None, description="Local outside the wire: predecessor still needed to clear a hold."
    )


class ReceivedCapacityReport(BaseModel):
    """Immutable received copy of one GraniteHospital capacity-report wire version."""

    capacity_report_id: str = Field(..., description="GraniteHospital business identity; same ID across corrections.")
    report_version: int = Field(..., ge=1, description="Integer starting at 1; the highest version under the ID is current.")
    supersedes_capacity_report_id: Optional[str] = Field(
        None, description="Prior capacity_report_id named by a retire-and-reissue; null otherwise."
    )
    supersedes_version: Optional[int] = Field(
        None, ge=1, description="Prior current report_version named by a reissue; null otherwise."
    )
    incident_id: str = Field(..., description="Granite County incident reference; fixed under the ID.")
    facility_id: Literal["GRMC"] = Field(..., description="Facility reference; GRMC is the shared hospital; fixed under the ID.")
    reporting_period_start: str = Field(..., description="ISO 8601 UTC start of the reporting period; fixed under the ID.")
    reporting_period_end: str = Field(..., description="ISO 8601 UTC end of the reporting period; fixed under the ID.")
    emergency_department_status: EmergencyDepartmentStatus = Field(
        ..., description="OPEN, SATURATED or DIVERSION."
    )
    staffed_beds_available: int = Field(..., ge=0, description="Non-negative count of staffed beds available.")
    icu_beds_available: int = Field(..., ge=0, description="Non-negative count of ICU beds available.")
    diversion: bool = Field(..., description="True when the facility is on diversion; never null.")
    status: CapacityLifecycle = Field(..., description="CURRENT or RETIRED; RETIRED is terminal.")
    receipt_state: ReceiptState = Field(
        "CURRENT", description="Local outside the wire: CURRENT, SUPERSEDED or HELD_PENDING_PREDECESSOR."
    )
    missing_predecessor: Optional[MissingPredecessor] = Field(
        None, description="Local outside the wire: predecessor still needed to clear a hold."
    )


class ReceivedShelterStatus(BaseModel):
    """Immutable received copy of one GraniteShelter status wire version."""

    shelter_status_id: str = Field(..., description="GraniteShelter business identity; same ID across corrections.")
    status_version: int = Field(..., ge=1, description="Integer starting at 1; the highest version under the ID is current.")
    supersedes_shelter_status_id: Optional[str] = Field(
        None, description="Prior shelter_status_id named by a retire-and-reissue; null otherwise."
    )
    supersedes_version: Optional[int] = Field(
        None, ge=1, description="Prior current status_version named by a reissue; null otherwise."
    )
    incident_id: str = Field(..., description="Granite County incident reference; fixed under the ID.")
    shelter_activation_id: str = Field(..., description="EOC shelter activation ID answered; fixed under the ID.")
    shelter_activation_version: int = Field(..., ge=1, description="EOC activation version the report answers.")
    shelter_site_id: Literal["SHL-02"] = Field(
        ..., description="Shelter site reference; SHL-02 is the shared site; fixed under the ID."
    )
    occupancy: int = Field(..., ge=0, description="Non-negative occupancy count; no occupancy<=capacity rule is imposed.")
    capacity: int = Field(..., ge=0, description="Non-negative capacity count; no occupancy<=capacity rule is imposed.")
    status_effective_at: str = Field(..., description="Actual ISO 8601 UTC instant; fixed under the ID.")
    status: ShelterStatusLifecycle = Field(..., description="CURRENT or RETIRED; RETIRED is terminal.")
    receipt_state: ReceiptState = Field(
        "CURRENT", description="Local outside the wire: CURRENT, SUPERSEDED or HELD_PENDING_PREDECESSOR."
    )
    missing_predecessor: Optional[MissingPredecessor] = Field(
        None, description="Local outside the wire: predecessor still needed to clear a hold."
    )


class MissionDraft(BaseModel):
    """Unsent local staging record for a road mission; invisible to GraniteRoads until export."""

    mission_assignment_id: str = Field(..., description="Business ID to use on export; must have no exported version yet.")
    incident_id: str = Field(..., description="Granite County incident reference; must match the current OPEN source request.")
    assigned_agency_id: Literal["GCRD"] = Field(..., description="Must be GCRD, the Granite County Road Department.")
    mission_type: MissionType = Field(..., description="ROAD_CLOSURE, TRAFFIC_CONTROL, EVACUATION_SUPPORT or OTHER.")
    location: str = Field(..., description="Planned work location; correctable by version before export.")
    start_time: str = Field(..., description="Planned ISO 8601 UTC start; correctable by version.")
    end_time: Optional[str] = Field(None, description="Planned ISO 8601 UTC end; null means no planned end.")
    source_resource_request_id: str = Field(..., description="Imported current OPEN resource request relied on.")
    source_resource_request_version: int = Field(
        ..., ge=1, description="Exact current request_version relied on at save time."
    )
    supersedes_mission_assignment_id: Optional[str] = Field(
        None, description="Prior mission ID for a new-ID reissue; null for a normal new mission."
    )
    supersedes_version: Optional[int] = Field(
        None, ge=1, description="Prior current assignment_version named by a reissue; null otherwise."
    )


class MissionAssignment(BaseModel):
    """Immutable exported GraniteRoads mission-assignment wire version."""

    mission_assignment_id: str = Field(..., description="EOC business identity; same ID across same-ID corrections.")
    assignment_version: int = Field(..., ge=1, description="Integer starting at 1; assigned by the server on export.")
    supersedes_mission_assignment_id: Optional[str] = Field(
        None, description="Prior mission ID on a retire-and-reissue; null otherwise."
    )
    supersedes_version: Optional[int] = Field(
        None, ge=1, description="Prior current assignment_version named by a reissue; null otherwise."
    )
    incident_id: str = Field(..., description="Granite County incident reference; fixed under the ID.")
    assigned_agency_id: Literal["GCRD"] = Field(..., description="GCRD; fixed under the ID.")
    mission_type: MissionType = Field(..., description="Mission type; fixed under the ID.")
    location: str = Field(..., description="Planned work location; correctable by same-ID version.")
    start_time: str = Field(..., description="Planned ISO 8601 UTC start; correctable by version.")
    end_time: Optional[str] = Field(None, description="Planned ISO 8601 UTC end; null means no planned end.")
    source_resource_request_id: str = Field(..., description="Imported resource request relied on.")
    source_resource_request_version: int = Field(
        ..., ge=1, description="Exact request version relied on; later current versions make the mission stale."
    )
    status: MissionStatus = Field(..., description="ASSIGNED, IN_PROGRESS, COMPLETE or CANCELLED.")


class ShelterActivationDraft(BaseModel):
    """Unsent local staging record for a shelter activation; invisible to GraniteShelter until export."""

    shelter_activation_id: str = Field(..., description="Business ID to use on export; must have no exported version yet.")
    incident_id: str = Field(..., description="Granite County incident reference known from a received wire.")
    shelter_site_id: Literal["SHL-02"] = Field(..., description="Must be SHL-02, the shared Granite Fairgrounds site.")
    requested_capacity: int = Field(..., ge=0, description="Non-negative integer capacity requested for the site.")
    opens_at: str = Field(..., description="Planned ISO 8601 UTC opening time; correctable by version.")
    supersedes_shelter_activation_id: Optional[str] = Field(
        None, description="Prior activation ID for a new-ID reissue; null for a normal new activation."
    )
    supersedes_version: Optional[int] = Field(
        None, ge=1, description="Prior current activation_version named by a reissue; null otherwise."
    )


class ShelterActivation(BaseModel):
    """Immutable exported GraniteShelter activation wire version."""

    shelter_activation_id: str = Field(..., description="EOC business identity; same ID across same-ID corrections.")
    activation_version: int = Field(..., ge=1, description="Integer starting at 1; assigned by the server on export.")
    supersedes_shelter_activation_id: Optional[str] = Field(
        None, description="Prior activation ID on a retire-and-reissue; null otherwise."
    )
    supersedes_version: Optional[int] = Field(
        None, ge=1, description="Prior current activation_version named by a reissue; null otherwise."
    )
    incident_id: str = Field(..., description="Granite County incident reference; fixed under the ID.")
    shelter_site_id: Literal["SHL-02"] = Field(..., description="SHL-02; fixed under the ID.")
    requested_capacity: int = Field(..., ge=0, description="Non-negative integer capacity requested; correctable by version.")
    opens_at: str = Field(..., description="Planned ISO 8601 UTC opening time; correctable by version.")
    status: ShelterActivationStatus = Field(
        ..., description="ACTIVATION_REQUESTED, ACTIVE, CLOSED or CANCELLED; CLOSED and CANCELLED are terminal."
    )


class GraniteEOCState(BaseModel):
    """Complete state of the Granite County EOC duty-officer workspace."""

    current_time: str = Field(
        default="2026-07-20T14:06:00+00:00",
        description="Runtime-owned current instant, ISO 8601 UTC; tools compare against it and never advance it.",
    )
    reference: ReferenceCatalog = Field(
        default_factory=ReferenceCatalog,
        description="Read-only county agency, shelter site and facility catalog.",
    )
    received_resource_requests: Dict[str, List[ReceivedResourceRequest]] = Field(
        default_factory=dict,
        description="Imported GraniteFire resource-request wire versions keyed by resource_request_id.",
    )
    received_road_statuses: Dict[str, List[ReceivedRoadStatus]] = Field(
        default_factory=dict,
        description="Imported GraniteRoads road-status wire versions keyed by road_status_id.",
    )
    received_capacity_reports: Dict[str, List[ReceivedCapacityReport]] = Field(
        default_factory=dict,
        description="Imported GraniteHospital capacity-report wire versions keyed by capacity_report_id.",
    )
    received_shelter_statuses: Dict[str, List[ReceivedShelterStatus]] = Field(
        default_factory=dict,
        description="Imported GraniteShelter status wire versions keyed by shelter_status_id.",
    )
    mission_drafts: Dict[str, MissionDraft] = Field(
        default_factory=dict,
        description="Unsent mission drafts keyed by mission_assignment_id.",
    )
    mission_assignments: Dict[str, List[MissionAssignment]] = Field(
        default_factory=dict,
        description="Exported GraniteRoads mission wire versions keyed by mission_assignment_id.",
    )
    shelter_activation_drafts: Dict[str, ShelterActivationDraft] = Field(
        default_factory=dict,
        description="Unsent shelter activation drafts keyed by shelter_activation_id.",
    )
    shelter_activations: Dict[str, List[ShelterActivation]] = Field(
        default_factory=dict,
        description="Exported GraniteShelter activation wire versions keyed by shelter_activation_id.",
    )


DATABASE_SCHEMA = [
    MissingPredecessor,
    Agency,
    ShelterSite,
    Facility,
    ReferenceCatalog,
    ReceivedResourceRequest,
    ReceivedRoadStatus,
    ReceivedCapacityReport,
    ReceivedShelterStatus,
    MissionDraft,
    MissionAssignment,
    ShelterActivationDraft,
    ShelterActivation,
    GraniteEOCState,
]


AUTHORING_POLICY = {
    "seed": [
        "/received_resource_requests",
        "/received_road_statuses",
        "/received_capacity_reports",
        "/received_shelter_statuses",
    ],
    "advance": [],
    "protected": ["/current_time"],
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate links and fixed identity copies that Seed/Advance authoring could break."""
    if not isinstance(after, dict):
        raise ValueError("authoring state must be a JSON object")
    chains = (
        ("received_resource_requests", "resource_request_id", "request_version",
         "supersedes_resource_request_id", "supersedes_version",
         ("incident_id", "requesting_agency_id", "resource_type")),
        ("received_road_statuses", "road_status_id", "status_version",
         "supersedes_road_status_id", "supersedes_version",
         ("incident_id", "mission_assignment_id", "road_segment", "effective_at")),
        ("received_capacity_reports", "capacity_report_id", "report_version",
         "supersedes_capacity_report_id", "supersedes_version",
         ("incident_id", "facility_id", "reporting_period_start", "reporting_period_end")),
        ("received_shelter_statuses", "shelter_status_id", "status_version",
         "supersedes_shelter_status_id", "supersedes_version",
         ("incident_id", "shelter_activation_id", "shelter_site_id", "status_effective_at")),
        ("mission_assignments", "mission_assignment_id", "assignment_version",
         "supersedes_mission_assignment_id", "supersedes_version",
         ("incident_id", "assigned_agency_id", "mission_type")),
        ("shelter_activations", "shelter_activation_id", "activation_version",
         "supersedes_shelter_activation_id", "supersedes_version",
         ("incident_id", "shelter_site_id")),
    )
    for attr, id_field, version_field, sup_id_field, sup_ver_field, identity_fields in chains:
        store = after.get(attr) or {}
        if not isinstance(store, dict):
            raise ValueError(f"{attr} must be an object keyed by {id_field}")
        for key, rows in store.items():
            if not isinstance(rows, list) or not rows:
                raise ValueError(f"{attr}[{key}] must hold a non-empty list of wire versions")
            versions: List[int] = []
            for row in rows:
                if not isinstance(row, dict):
                    raise ValueError(f"{attr}[{key}] rows must be objects")
                if row.get(id_field) != key:
                    raise ValueError(
                        f"{attr}[{key}] holds a row whose {id_field} is {row.get(id_field)!r}; "
                        f"store every row under its own {id_field}"
                    )
                version = row.get(version_field)
                if isinstance(version, bool) or not isinstance(version, int) or version < 1:
                    raise ValueError(f"{attr}[{key}] has an invalid {version_field} {version!r}")
                if version in versions:
                    raise ValueError(f"{attr}[{key}] repeats {version_field} {version}")
                versions.append(version)
            ordered = sorted(rows, key=lambda r: r[version_field])
            base = ordered[0]
            for row in ordered:
                supersedes_id = row.get(sup_id_field)
                supersedes_version = row.get(sup_ver_field)
                if (supersedes_id is None) != (supersedes_version is None):
                    raise ValueError(
                        f"{attr}[{key}] {version_field} {row[version_field]}: {sup_id_field} and "
                        f"{sup_ver_field} must both be set or both be null"
                    )
                if supersedes_id is None:
                    for field in identity_fields:
                        if row.get(field) != base.get(field):
                            raise ValueError(
                                f"{attr}[{key}] {version_field} {row[version_field]}: {field} is fixed under "
                                f"{id_field} {key} and must stay {base.get(field)!r}, not {row.get(field)!r}"
                            )
                else:
                    predecessors = store.get(supersedes_id) or []
                    if not any(p.get(version_field) == supersedes_version for p in predecessors):
                        missing = row.get("missing_predecessor") or {}
                        waiting = (
                            row.get("receipt_state") == "HELD_PENDING_PREDECESSOR"
                            and isinstance(missing, dict)
                            and missing.get("id") == supersedes_id
                            and missing.get("version") == supersedes_version
                        )
                        if not waiting:
                            raise ValueError(
                                f"{attr}[{key}] {version_field} {row[version_field]} names {sup_id_field} "
                                f"{supersedes_id} {sup_ver_field} {supersedes_version}, which is not stored; "
                                f"store that row as HELD_PENDING_PREDECESSOR with this "
                                f"missing_predecessor, or import the named predecessor version first"
                            )

    requests = after.get("received_resource_requests") or {}
    assignments = after.get("mission_assignments") or {}
    for mission_id, rows in assignments.items():
        for row in rows:
            source_id = row.get("source_resource_request_id")
            source_version = row.get("source_resource_request_version")
            chain = requests.get(source_id) or []
            if not any(r.get("request_version") == source_version for r in chain):
                raise ValueError(
                    f"mission_assignments[{mission_id}] assignment_version {row.get('assignment_version')} cites "
                    f"source_resource_request_id {source_id} source_resource_request_version {source_version}, "
                    f"which is not stored; import that request version first"
                )

    for draft_attr, export_attr, id_field in (
        ("mission_drafts", "mission_assignments", "mission_assignment_id"),
        ("shelter_activation_drafts", "shelter_activations", "shelter_activation_id"),
    ):
        drafts = after.get(draft_attr) or {}
        exported = after.get(export_attr) or {}
        if not isinstance(drafts, dict):
            raise ValueError(f"{draft_attr} must be an object keyed by {id_field}")
        for key, draft in drafts.items():
            if not isinstance(draft, dict) or draft.get(id_field) != key:
                raise ValueError(f"{draft_attr}[{key}] must be an object whose {id_field} is {key}")
            if exported.get(key):
                raise ValueError(
                    f"{draft_attr}[{key}] duplicates an already exported {id_field} {key}; "
                    f"unsent drafts and exported wire versions cannot share an ID"
                )


# --------------------------------------------------------------------------------------
# Refusal envelope and input checks
# --------------------------------------------------------------------------------------

class _ToolError(Exception):
    """Controlled refusal carrying the tool's native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _check_text(value, field: str) -> str:
    if not isinstance(value, str):
        raise _ToolError(
            "INVALID_FIELD",
            f"{field} must be a string; got {type(value).__name__}.",
            field,
        )
    if value == "":
        raise _ToolError("INVALID_FIELD", f"{field} must not be empty.", field)
    return value


def _optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _check_text(value, field)


def _check_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError(
            "INVALID_FIELD",
            f"{field} must be a JSON integer; got {type(value).__name__}.",
            field,
        )
    if minimum is not None and value < minimum:
        raise _ToolError("INVALID_FIELD", f"{field} must be at least {minimum}; got {value}.", field)
    return value


def _optional_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _check_int(value, field, minimum)


def _check_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError(
            "INVALID_FIELD",
            f"{field} must be a JSON boolean true or false; null and {type(value).__name__} are not accepted.",
            field,
        )
    return value


def _check_choice(value, allowed: tuple, field: str) -> str:
    text = _check_text(value, field)
    if text not in allowed:
        raise _ToolError("INVALID_FIELD", f"{field} value {text!r} is not accepted.", field)
    return text


def _check_incident(value, field: str = "incident_id") -> str:
    text = _check_text(value, field)
    if not INCIDENT_PATTERN.match(text):
        raise _ToolError(
            "INVALID_FIELD",
            f"{field} must be a Granite County incident reference in the form INC-2026-0087; got {text!r}.",
            field,
        )
    return text


def _parse_instant(value, field: str) -> datetime:
    text = _check_text(value, field)
    candidate = text.strip()
    if candidate.endswith(("Z", "z")):
        candidate = candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _ToolError(
            "INVALID_FIELD",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-20T15:00:00Z; got {text!r}.",
            field,
        )
    if parsed.tzinfo is None:
        raise _ToolError(
            "INVALID_FIELD",
            f"{field} must carry a UTC offset (for example ...Z); got {text!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _check_operational_period(value, field: str = "operational_period") -> str:
    text = _check_text(value, field)
    match = OPERATIONAL_PERIOD_PATTERN.match(text)
    if not match:
        raise _ToolError(
            "INVALID_FIELD",
            f"{field} must be 'YYYY-MM-DD DAY' or 'YYYY-MM-DD NIGHT'; got {text!r}.",
            field,
        )
    try:
        day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        raise _ToolError("INVALID_FIELD", f"{field} names an impossible calendar date: {text!r}.", field)
    if day < SEASON_START or day > SEASON_END:
        raise _ToolError(
            "OUT_OF_SCOPE",
            f"{field} date {day.isoformat()} is outside the 2026 wildfire season "
            f"(2026-05-01 through 2026-10-31, America/Denver).",
            field,
        )
    return text


# --------------------------------------------------------------------------------------
# Shared inbound version-chain handling
# --------------------------------------------------------------------------------------

def _wire_values(record: BaseModel) -> dict:
    return {
        key: value
        for key, value in record.model_dump().items()
        if key not in WIRE_ENVELOPE_FIELDS
    }


def _highest_version(chain: List[BaseModel], version_field: str) -> int:
    return max((getattr(row, version_field) for row in chain), default=0)


def _recompute_receipt_states(store, id_field, version_field, sup_id_field, sup_ver_field) -> None:
    held = {}
    for rid, chain in store.items():
        for row in chain:
            supersedes_id = getattr(row, sup_id_field)
            supersedes_version = getattr(row, sup_ver_field)
            if supersedes_id is None:
                continue
            predecessor_highest = _highest_version(store.get(supersedes_id, []), version_field)
            if predecessor_highest != supersedes_version:
                held[(rid, getattr(row, version_field))] = (supersedes_id, supersedes_version)

    superseded = {}
    for rid, chain in store.items():
        for row in chain:
            key = (rid, getattr(row, version_field))
            supersedes_id = getattr(row, sup_id_field)
            if supersedes_id is not None and key not in held:
                superseded[(supersedes_id, getattr(row, sup_ver_field))] = True

    for rid, chain in store.items():
        highest = _highest_version(chain, version_field)
        for row in chain:
            key = (rid, getattr(row, version_field))
            if key in held:
                supersedes_id, supersedes_version = held[key]
                row.receipt_state = "HELD_PENDING_PREDECESSOR"
                row.missing_predecessor = MissingPredecessor(
                    id=supersedes_id, version=supersedes_version
                )
            else:
                row.missing_predecessor = None
                if key[1] == highest and key not in superseded:
                    row.receipt_state = "CURRENT"
                else:
                    row.receipt_state = "SUPERSEDED"


def _ingest(
    store,
    record,
    *,
    id_field,
    version_field,
    sup_id_field,
    sup_ver_field,
    identity_fields,
    terminal_statuses=None,
):
    rid = getattr(record, id_field)
    version = getattr(record, version_field)
    chain = store.get(rid, [])

    for existing in chain:
        if getattr(existing, version_field) == version:
            if _wire_values(existing) == _wire_values(record):
                raise _ToolError(
                    "DUPLICATE_IMPORT",
                    f"{id_field} {rid} {version_field} {version} has already been received with identical "
                    f"values; no write was made.",
                    id_field,
                )
            raise _ToolError(
                "VERSION_CONFLICT",
                f"{id_field} {rid} {version_field} {version} was already received with different values; "
                f"send a same-ID correction as {version_field} {version + 1}.",
                version_field,
            )

    supersedes_id = getattr(record, sup_id_field)
    supersedes_version = getattr(record, sup_ver_field)
    if (supersedes_id is None) != (supersedes_version is None):
        raise _ToolError(
            "INVALID_SUPERSEDES",
            f"{sup_id_field} and {sup_ver_field} must both be null or both be set.",
            sup_id_field if supersedes_id is None else sup_ver_field,
        )

    if terminal_statuses:
        if chain:
            current_row = max(chain, key=lambda row: getattr(row, version_field))
            current_status = getattr(current_row, "status", None)
            if (
                current_status in terminal_statuses
                and current_row.receipt_state != "HELD_PENDING_PREDECESSOR"
            ):
                raise _ToolError(
                    "TERMINAL_CHAIN",
                    f"{id_field} {rid} {version_field} "
                    f"{getattr(current_row, version_field)} is {current_status}, which is terminal for "
                    f"this {id_field} chain; no further version is accepted under it, so the producer "
                    f"must reissue under a new {id_field}.",
                    version_field,
                )
        if supersedes_id is not None:
            for prior in store.get(supersedes_id, []) or []:
                prior_status = getattr(prior, "status", None)
                if (
                    getattr(prior, version_field) == supersedes_version
                    and prior_status in terminal_statuses
                ):
                    raise _ToolError(
                        "TERMINAL_CHAIN",
                        f"{sup_id_field} {supersedes_id} {sup_ver_field} {supersedes_version} is "
                        f"{prior_status}, which is terminal and cannot be superseded by {rid} "
                        f"{version_field} {version}.",
                        sup_id_field,
                    )

    highest = _highest_version(chain, version_field)

    if supersedes_id is not None:
        if version != 1:
            raise _ToolError(
                "VERSION_CONFLICT",
                f"A retire-and-reissue arrives under a new {id_field} at {version_field} 1; "
                f"{rid} has no stored version and must start at 1, not {version}.",
                version_field,
            )
        if supersedes_id == rid:
            raise _ToolError(
                "INVALID_SUPERSEDES",
                f"{sup_id_field} must name a different {id_field} than the reissue {rid}.",
                sup_id_field,
            )
    else:
        if version != highest + 1:
            raise _ToolError(
                "VERSION_CONFLICT",
                f"{id_field} {rid} expects {version_field} {highest + 1}; got {version}.",
                version_field,
            )
        if chain:
            base = min(chain, key=lambda row: getattr(row, version_field))
            for field in identity_fields:
                if getattr(base, field) != getattr(record, field):
                    raise _ToolError(
                        "IDENTITY_FIELD_IMMUTABLE",
                        f"{field} is fixed under {id_field} {rid} and cannot change by version; "
                        f"retire-and-reissue under a new {id_field} naming {rid} "
                        f"{version_field} {highest}.",
                        field,
                    )

    held = (
        supersedes_id is not None
        and _highest_version(store.get(supersedes_id, []), version_field) != supersedes_version
    )
    stored = record.model_copy(
        update={
            "receipt_state": "HELD_PENDING_PREDECESSOR" if held else "CURRENT",
            "missing_predecessor": (
                None if not held else MissingPredecessor(id=supersedes_id, version=supersedes_version)
            ),
        }
    )
    store[rid] = chain + [stored]
    _recompute_receipt_states(
        store,
        id_field=id_field,
        version_field=version_field,
        sup_id_field=sup_id_field,
        sup_ver_field=sup_ver_field,
    )
    for row in store[rid]:
        if getattr(row, version_field) == version:
            return row
    raise _ToolError("INVALID_FIELD", f"{id_field} {rid} could not be stored.", id_field)


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class GraniteEOC:
    """Granite County Emergency Operations Center duty-officer workspace."""

    def __init__(self, config: dict):
        self.config = GraniteEOCState(**config)

    # ---------------------------------------------------------------- internal helpers

    def _agency_ids(self) -> tuple:
        return tuple(agency.agency_id for agency in self.config.reference.agencies)

    def _shelter_site_ids(self) -> tuple:
        return tuple(site.shelter_site_id for site in self.config.reference.shelter_sites)

    def _facility_ids(self) -> tuple:
        return tuple(facility.facility_id for facility in self.config.reference.facilities)

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _install_inbound(
        self,
        store_attr,
        record,
        *,
        id_field,
        version_field,
        sup_id_field,
        sup_ver_field,
        identity_fields,
        terminal_statuses=None,
    ) -> dict:
        store = getattr(self.config, store_attr)
        candidate = {
            key: [row.model_copy(deep=True) for row in rows] for key, rows in store.items()
        }
        stored = _ingest(
            candidate,
            record,
            id_field=id_field,
            version_field=version_field,
            sup_id_field=sup_id_field,
            sup_ver_field=sup_ver_field,
            identity_fields=identity_fields,
            terminal_statuses=terminal_statuses,
        )
        response = stored.model_dump()
        setattr(self.config, store_attr, candidate)
        return response

    def _request_chain(self, request_id: str) -> List[ReceivedResourceRequest]:
        return self.config.received_resource_requests.get(request_id) or []

    def _authorizing_request(self, request_id, request_version, incident_id) -> ReceivedResourceRequest:
        chain = self._request_chain(request_id)
        if not chain:
            raise _ToolError(
                "UNKNOWN_RESOURCE_REQUEST",
                f"resource_request_id {request_id} has not been received; import the GraniteFire "
                f"resource request before issuing a mission.",
                "source_resource_request_id",
            )
        current = max(chain, key=lambda row: row.request_version)
        if current.request_version != request_version:
            raise _ToolError(
                "STALE_RESOURCE_REQUEST",
                f"resource_request_id {request_id} current request_version is "
                f"{current.request_version}; issue from that version.",
                "source_resource_request_version",
            )
        if current.receipt_state != "CURRENT":
            raise _ToolError(
                "STALE_RESOURCE_REQUEST",
                f"resource_request_id {request_id} version {request_version} is "
                f"{current.receipt_state} and does not authorize new work.",
                "source_resource_request_id",
            )
        if current.incident_id != incident_id:
            raise _ToolError(
                "INCIDENT_MISMATCH",
                f"resource_request_id {request_id} is for incident {current.incident_id}, not {incident_id}.",
                "incident_id",
            )
        if current.status != "OPEN":
            raise _ToolError(
                "RESOURCE_REQUEST_NOT_OPEN",
                f"resource_request_id {request_id} version {request_version} has status {current.status}; "
                f"a current OPEN request is required to issue a mission.",
                "source_resource_request_id",
            )
        return current

    def _refreshed_request(self, request_id, request_version, incident_id) -> ReceivedResourceRequest:
        chain = self._request_chain(request_id)
        if not chain:
            raise _ToolError(
                "UNKNOWN_RESOURCE_REQUEST",
                f"resource_request_id {request_id} has not been received.",
                "source_resource_request_id",
            )
        current = max(chain, key=lambda row: row.request_version)
        if current.request_version != request_version:
            raise _ToolError(
                "STALE_RESOURCE_REQUEST",
                f"resource_request_id {request_id} current request_version is "
                f"{current.request_version}; a non-cancelled mission version must cite the current version.",
                "source_resource_request_version",
            )
        if current.receipt_state != "CURRENT":
            raise _ToolError(
                "STALE_RESOURCE_REQUEST",
                f"resource_request_id {request_id} version {request_version} is "
                f"{current.receipt_state}; a non-cancelled mission version must cite a current request.",
                "source_resource_request_id",
            )
        if current.incident_id != incident_id:
            raise _ToolError(
                "INCIDENT_MISMATCH",
                f"resource_request_id {request_id} is for incident {current.incident_id}, not {incident_id}.",
                "incident_id",
            )
        if current.status in ("WITHDRAWN", "CANCELLED"):
            raise _ToolError(
                "RESOURCE_REQUEST_WITHDRAWN",
                f"resource_request_id {request_id} version {request_version} is {current.status}; "
                f"only CANCELLED mission exports are accepted while the request is withdrawn.",
                "source_resource_request_id",
            )
        return current

    def _assert_mission_prior_available(self, mission_id: str, version: int, field: str) -> None:
        for other_id, rows in self.config.mission_assignments.items():
            for row in rows:
                if (
                    row.supersedes_mission_assignment_id == mission_id
                    and row.supersedes_version == version
                ):
                    raise _ToolError(
                        "STALE_SUPERSEDES",
                        f"Mission {mission_id} version {version} has already been superseded by "
                        f"{other_id} version {row.assignment_version}; name the current mission instead.",
                        field,
                    )

    def _assert_activation_prior_available(self, activation_id: str, version: int, field: str) -> None:
        for other_id, rows in self.config.shelter_activations.items():
            for row in rows:
                if (
                    row.supersedes_shelter_activation_id == activation_id
                    and row.supersedes_version == version
                ):
                    raise _ToolError(
                        "STALE_SUPERSEDES",
                        f"Shelter activation {activation_id} version {version} has already been superseded "
                        f"by {other_id} version {row.activation_version}; name the current activation instead.",
                        field,
                    )

    def _require_completion_evidence(self, mission_id: str, mission_version: int) -> None:
        now = self._now()
        for road_id in sorted(self.config.received_road_statuses):
            for row in self.config.received_road_statuses[road_id]:
                if row.mission_assignment_id != mission_id:
                    continue
                if row.receipt_state != "CURRENT":
                    continue
                if row.status != "ACTIVE" or row.closure_status != "CLOSED":
                    continue
                if row.mission_assignment_version != mission_version:
                    continue
                if _parse_instant(row.effective_at, "effective_at") > now:
                    continue
                return
        raise _ToolError(
            "COMPLETION_EVIDENCE_MISSING",
            f"Mission {mission_id} cannot be marked COMPLETE: no current ACTIVE road status reports "
            f"closure_status CLOSED for mission_assignment_id {mission_id} and mission_assignment_version "
            f"{mission_version} with effective_at at or before {self.config.current_time}.",
            "status",
        )

    def _mission_is_current(self, mission_id: str, version: int) -> bool:
        chain = self.config.mission_assignments.get(mission_id) or []
        if not chain:
            return False
        if version != max(row.assignment_version for row in chain):
            return False
        for other_id, rows in self.config.mission_assignments.items():
            for row in rows:
                if (
                    row.supersedes_mission_assignment_id == mission_id
                    and row.supersedes_version == version
                ):
                    return False
        return True

    def _mission_authorization_stale(self, row: MissionAssignment) -> bool:
        chain = self._request_chain(row.source_resource_request_id)
        if not chain:
            return True
        current = max(chain, key=lambda item: item.request_version)
        if current.request_version != row.source_resource_request_version:
            return True
        if current.receipt_state != "CURRENT":
            return True
        return current.status in ("WITHDRAWN", "CANCELLED")

    def _activation_is_current(self, activation_id: str, version: int) -> bool:
        chain = self.config.shelter_activations.get(activation_id) or []
        if not chain:
            return False
        if version != max(row.activation_version for row in chain):
            return False
        for other_id, rows in self.config.shelter_activations.items():
            for row in rows:
                if (
                    row.supersedes_shelter_activation_id == activation_id
                    and row.supersedes_version == version
                ):
                    return False
        return True

    def _incident_known(self, incident_id: str) -> bool:
        stores = (
            self.config.received_resource_requests,
            self.config.received_road_statuses,
            self.config.received_capacity_reports,
            self.config.received_shelter_statuses,
        )
        for store in stores:
            for rows in store.values():
                for row in rows:
                    if row.incident_id == incident_id:
                        return True
        return False

    # ------------------------------------------------------------------ inbound wires

    @tool
    def import_resource_request(
        self,
        resource_request_id: str,
        request_version: int,
        supersedes_resource_request_id: Optional[str],
        supersedes_version: Optional[int],
        incident_id: str,
        requesting_agency_id: str,
        resource_type: Literal[
            "WILDLAND_ENGINE", "STRUCTURE_ENGINE", "WATER_TENDER", "DOZER", "CREW", "MEDICAL_UNIT", "OTHER"
        ],
        quantity: int,
        needed_by: str,
        operational_period: str,
        status: Literal["OPEN", "FILLED", "WITHDRAWN", "CANCELLED"],
    ) -> dict:
        """Import one complete GraniteFire resource-request wire version into the EOC board.

        Values are retained exactly as sent; the EOC never edits the peer status. A same-ID
        correction must send the next request_version with null supersedes fields, and a
        retire-and-reissue must arrive at version 1 naming the prior current ID and version
        (otherwise the row is held as HELD_PENDING_PREDECESSOR). An exact duplicate is
        refused, and any field fixed under the ID cannot change by version.

        Args:
            resource_request_id: GraniteFire business identity; same ID across corrections.
            request_version: Integer starting at 1; the highest version under the ID is current.
            supersedes_resource_request_id: Prior ID named by a retire-and-reissue; null otherwise.
            supersedes_version: Prior current request_version named by a reissue; null otherwise.
            incident_id: Granite County incident reference, INC-2026-0087 form.
            requesting_agency_id: Listed agency ID; GraniteFire normally sends GNFD.
            resource_type: Typed resource requested; fixed under the ID.
            quantity: Non-negative integer count of resource units requested.
            needed_by: Planned ISO 8601 UTC instant by which the resource is needed.
            operational_period: 'YYYY-MM-DD DAY' or 'YYYY-MM-DD NIGHT' inside the 2026 season.
            status: Peer-written OPEN, FILLED, WITHDRAWN or CANCELLED.

        Returns:
            The stored wire version plus receipt_state (CURRENT, SUPERSEDED or
            HELD_PENDING_PREDECESSOR) and missing_predecessor {id, version}; refusals return
            success false with an error object and change nothing.
        """
        try:
            rid = _check_text(resource_request_id, "resource_request_id")
            version = _check_int(request_version, "request_version", minimum=1)
            supersedes_id = _optional_text(
                supersedes_resource_request_id, "supersedes_resource_request_id"
            )
            supersedes_ver = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            incident = _check_incident(incident_id)
            agency = _check_choice(requesting_agency_id, self._agency_ids(), "requesting_agency_id")
            rtype = _check_choice(resource_type, RESOURCE_TYPES, "resource_type")
            qty = _check_int(quantity, "quantity", minimum=0)
            _parse_instant(needed_by, "needed_by")
            _check_operational_period(operational_period)
            st = _check_choice(status, RESOURCE_REQUEST_STATUSES, "status")
            record = ReceivedResourceRequest(
                resource_request_id=rid,
                request_version=version,
                supersedes_resource_request_id=supersedes_id,
                supersedes_version=supersedes_ver,
                incident_id=incident,
                requesting_agency_id=agency,
                resource_type=rtype,
                quantity=qty,
                needed_by=needed_by,
                operational_period=operational_period,
                status=st,
            )
            return self._install_inbound(
                "received_resource_requests",
                record,
                id_field="resource_request_id",
                version_field="request_version",
                sup_id_field="supersedes_resource_request_id",
                sup_ver_field="supersedes_version",
                identity_fields=("incident_id", "requesting_agency_id", "resource_type"),
            )
        except _ToolError as exc:
            return exc.payload()

    @tool
    def import_road_status(
        self,
        road_status_id: str,
        status_version: int,
        supersedes_road_status_id: Optional[str],
        supersedes_version: Optional[int],
        incident_id: str,
        mission_assignment_id: str,
        mission_assignment_version: int,
        road_segment: str,
        closure_status: Literal["OPEN", "CLOSED", "RESTRICTED"],
        effective_at: str,
        estimated_reopen_at: Optional[str],
        status: Literal["ACTIVE", "RETIRED"],
    ) -> dict:
        """Import one complete GraniteRoads road-status wire version into the EOC board.

        A current ACTIVE CLOSED status is the only evidence the EOC uses to complete a
        mission. Same-ID corrections must send the next status_version with null supersedes
        fields; incident_id, mission_assignment_id, road_segment and the actual effective_at
        are fixed under the ID, so a mistyped actual timestamp needs a retire-and-reissue.
        Exact duplicates are refused and held reissues stay HELD_PENDING_PREDECESSOR. RETIRED
        is terminal: once the current version under a road_status_id is RETIRED, further
        versions of that chain and reissues naming it are refused.

        Args:
            road_status_id: GraniteRoads business identity; same ID across corrections.
            status_version: Integer starting at 1; the highest version under the ID is current.
            supersedes_road_status_id: Prior ID named by a retire-and-reissue; null otherwise.
            supersedes_version: Prior current status_version named by a reissue; null otherwise.
            incident_id: Granite County incident reference, INC-2026-0087 form.
            mission_assignment_id: EOC mission assignment ID the work answers; fixed under the ID.
            mission_assignment_version: EOC mission version answered, an integer at least 1.
            road_segment: Producer-supplied road segment label; fixed under the ID.
            closure_status: OPEN, CLOSED or RESTRICTED.
            effective_at: Actual ISO 8601 UTC instant; fixed under the ID.
            estimated_reopen_at: Planned ISO 8601 UTC estimate; null means unknown.
            status: ACTIVE or RETIRED; RETIRED is terminal for the chain.

        Returns:
            The stored wire version plus receipt_state and missing_predecessor {id, version};
            refusals return success false with an error object and change nothing.
        """
        try:
            rid = _check_text(road_status_id, "road_status_id")
            version = _check_int(status_version, "status_version", minimum=1)
            supersedes_id = _optional_text(supersedes_road_status_id, "supersedes_road_status_id")
            supersedes_ver = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            incident = _check_incident(incident_id)
            mission_id = _check_text(mission_assignment_id, "mission_assignment_id")
            mission_version = _check_int(
                mission_assignment_version, "mission_assignment_version", minimum=1
            )
            segment = _check_text(road_segment, "road_segment")
            closure = _check_choice(closure_status, CLOSURE_STATUSES, "closure_status")
            _parse_instant(effective_at, "effective_at")
            if estimated_reopen_at is not None:
                _parse_instant(estimated_reopen_at, "estimated_reopen_at")
            lifecycle = _check_choice(status, ROAD_STATUS_LIFECYCLES, "status")
            record = ReceivedRoadStatus(
                road_status_id=rid,
                status_version=version,
                supersedes_road_status_id=supersedes_id,
                supersedes_version=supersedes_ver,
                incident_id=incident,
                mission_assignment_id=mission_id,
                mission_assignment_version=mission_version,
                road_segment=segment,
                closure_status=closure,
                effective_at=effective_at,
                estimated_reopen_at=estimated_reopen_at,
                status=lifecycle,
            )
            return self._install_inbound(
                "received_road_statuses",
                record,
                id_field="road_status_id",
                version_field="status_version",
                sup_id_field="supersedes_road_status_id",
                sup_ver_field="supersedes_version",
                identity_fields=("incident_id", "mission_assignment_id", "road_segment", "effective_at"),
                terminal_statuses=("RETIRED",),
            )
        except _ToolError as exc:
            return exc.payload()

    @tool
    def import_capacity_report(
        self,
        capacity_report_id: str,
        report_version: int,
        supersedes_capacity_report_id: Optional[str],
        supersedes_version: Optional[int],
        incident_id: str,
        facility_id: str,
        reporting_period_start: str,
        reporting_period_end: str,
        emergency_department_status: Literal["OPEN", "SATURATED", "DIVERSION"],
        staffed_beds_available: int,
        icu_beds_available: int,
        diversion: bool,
        status: Literal["CURRENT", "RETIRED"],
    ) -> dict:
        """Import one complete GraniteHospital capacity-report wire version into the EOC board.

        Bed availability is recorded only from these reports and never inferred or
        recalculated. Same-ID corrections must send the next report_version with null
        supersedes fields and keep incident_id, facility_id and both reporting-period fields
        fixed, so a wrong period needs a retire-and-reissue. Exact duplicates are refused and
        held reissues stay HELD_PENDING_PREDECESSOR. RETIRED is terminal: once the current
        version under a capacity_report_id is RETIRED, further versions of that chain and
        reissues naming it are refused.

        Args:
            capacity_report_id: GraniteHospital business identity; same ID across corrections.
            report_version: Integer starting at 1; the highest version under the ID is current.
            supersedes_capacity_report_id: Prior ID named by a retire-and-reissue; null otherwise.
            supersedes_version: Prior current report_version named by a reissue; null otherwise.
            incident_id: Granite County incident reference, INC-2026-0087 form.
            facility_id: Facility reference from the catalog; GRMC is the shared hospital.
            reporting_period_start: ISO 8601 UTC start of the reporting period; fixed under the ID.
            reporting_period_end: ISO 8601 UTC end of the reporting period, after the start.
            emergency_department_status: OPEN, SATURATED or DIVERSION.
            staffed_beds_available: Non-negative count of staffed beds available.
            icu_beds_available: Non-negative count of ICU beds available.
            diversion: JSON boolean; null is not accepted.
            status: CURRENT or RETIRED; RETIRED is terminal.

        Returns:
            The stored wire version plus receipt_state and missing_predecessor {id, version};
            refusals return success false with an error object and change nothing.
        """
        try:
            rid = _check_text(capacity_report_id, "capacity_report_id")
            version = _check_int(report_version, "report_version", minimum=1)
            supersedes_id = _optional_text(
                supersedes_capacity_report_id, "supersedes_capacity_report_id"
            )
            supersedes_ver = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            incident = _check_incident(incident_id)
            facility = _check_choice(facility_id, self._facility_ids(), "facility_id")
            period_start = _parse_instant(reporting_period_start, "reporting_period_start")
            period_end = _parse_instant(reporting_period_end, "reporting_period_end")
            if period_end <= period_start:
                raise _ToolError(
                    "INVALID_FIELD",
                    f"reporting_period_end {reporting_period_end} must be after reporting_period_start "
                    f"{reporting_period_start}.",
                    "reporting_period_end",
                )
            ed_status = _check_choice(
                emergency_department_status, ED_STATUSES, "emergency_department_status"
            )
            staffed = _check_int(staffed_beds_available, "staffed_beds_available", minimum=0)
            icu = _check_int(icu_beds_available, "icu_beds_available", minimum=0)
            on_diversion = _check_bool(diversion, "diversion")
            lifecycle = _check_choice(status, CAPACITY_LIFECYCLES, "status")
            record = ReceivedCapacityReport(
                capacity_report_id=rid,
                report_version=version,
                supersedes_capacity_report_id=supersedes_id,
                supersedes_version=supersedes_ver,
                incident_id=incident,
                facility_id=facility,
                reporting_period_start=reporting_period_start,
                reporting_period_end=reporting_period_end,
                emergency_department_status=ed_status,
                staffed_beds_available=staffed,
                icu_beds_available=icu,
                diversion=on_diversion,
                status=lifecycle,
            )
            return self._install_inbound(
                "received_capacity_reports",
                record,
                id_field="capacity_report_id",
                version_field="report_version",
                sup_id_field="supersedes_capacity_report_id",
                sup_ver_field="supersedes_version",
                identity_fields=(
                    "incident_id",
                    "facility_id",
                    "reporting_period_start",
                    "reporting_period_end",
                ),
                terminal_statuses=("RETIRED",),
            )
        except _ToolError as exc:
            return exc.payload()

    @tool
    def import_shelter_status(
        self,
        shelter_status_id: str,
        status_version: int,
        supersedes_shelter_status_id: Optional[str],
        supersedes_version: Optional[int],
        incident_id: str,
        shelter_activation_id: str,
        shelter_activation_version: int,
        shelter_site_id: str,
        occupancy: int,
        capacity: int,
        status_effective_at: str,
        status: Literal["CURRENT", "RETIRED"],
    ) -> dict:
        """Import one complete GraniteShelter status wire version into the EOC board.

        Occupancy and capacity are recorded only from these reports and never inferred; no
        occupancy<=capacity rule is imposed. Same-ID corrections must send the next
        status_version with null supersedes fields and keep incident_id,
        shelter_activation_id, shelter_site_id and the actual status_effective_at fixed.
        Exact duplicates are refused and held reissues stay HELD_PENDING_PREDECESSOR. RETIRED
        is terminal: once the current version under a shelter_status_id is RETIRED, further
        versions of that chain and reissues naming it are refused.

        Args:
            shelter_status_id: GraniteShelter business identity; same ID across corrections.
            status_version: Integer starting at 1; the highest version under the ID is current.
            supersedes_shelter_status_id: Prior ID named by a retire-and-reissue; null otherwise.
            supersedes_version: Prior current status_version named by a reissue; null otherwise.
            incident_id: Granite County incident reference, INC-2026-0087 form.
            shelter_activation_id: EOC shelter activation ID answered; fixed under the ID.
            shelter_activation_version: EOC activation version answered, an integer at least 1.
            shelter_site_id: Shelter site reference from the catalog; SHL-02 is the shared site.
            occupancy: Non-negative integer occupancy count.
            capacity: Non-negative integer capacity count.
            status_effective_at: Actual ISO 8601 UTC instant; fixed under the ID.
            status: CURRENT or RETIRED; RETIRED is terminal.

        Returns:
            The stored wire version plus receipt_state and missing_predecessor {id, version};
            refusals return success false with an error object and change nothing.
        """
        try:
            rid = _check_text(shelter_status_id, "shelter_status_id")
            version = _check_int(status_version, "status_version", minimum=1)
            supersedes_id = _optional_text(
                supersedes_shelter_status_id, "supersedes_shelter_status_id"
            )
            supersedes_ver = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            incident = _check_incident(incident_id)
            activation_id = _check_text(shelter_activation_id, "shelter_activation_id")
            activation_version = _check_int(
                shelter_activation_version, "shelter_activation_version", minimum=1
            )
            site = _check_choice(shelter_site_id, self._shelter_site_ids(), "shelter_site_id")
            occupied = _check_int(occupancy, "occupancy", minimum=0)
            total_capacity = _check_int(capacity, "capacity", minimum=0)
            _parse_instant(status_effective_at, "status_effective_at")
            lifecycle = _check_choice(status, SHELTER_STATUS_LIFECYCLES, "status")
            record = ReceivedShelterStatus(
                shelter_status_id=rid,
                status_version=version,
                supersedes_shelter_status_id=supersedes_id,
                supersedes_version=supersedes_ver,
                incident_id=incident,
                shelter_activation_id=activation_id,
                shelter_activation_version=activation_version,
                shelter_site_id=site,
                occupancy=occupied,
                capacity=total_capacity,
                status_effective_at=status_effective_at,
                status=lifecycle,
            )
            return self._install_inbound(
                "received_shelter_statuses",
                record,
                id_field="shelter_status_id",
                version_field="status_version",
                sup_id_field="supersedes_shelter_status_id",
                sup_ver_field="supersedes_version",
                identity_fields=(
                    "incident_id",
                    "shelter_activation_id",
                    "shelter_site_id",
                    "status_effective_at",
                ),
                terminal_statuses=("RETIRED",),
            )
        except _ToolError as exc:
            return exc.payload()

    # -------------------------------------------------------------- mission workflow

    @tool
    def save_mission_draft(
        self,
        mission_assignment_id: str,
        incident_id: str,
        assigned_agency_id: str,
        mission_type: Literal["ROAD_CLOSURE", "TRAFFIC_CONTROL", "EVACUATION_SUPPORT", "OTHER"],
        location: str,
        start_time: str,
        end_time: Optional[str],
        source_resource_request_id: str,
        source_resource_request_version: int,
        supersedes_mission_assignment_id: Optional[str],
        supersedes_version: Optional[int],
    ) -> dict:
        """Create or replace an unsent road-mission draft for later export to GraniteRoads.

        Nothing is transmitted. The cited resource request must be the current imported
        version for the same incident with status OPEN. A mission ID with an exported version
        cannot be drafted again; a reissue names the prior mission's highest version and that
        prior must not already be superseded.

        Args:
            mission_assignment_id: Business ID to use on export; must have no exported version.
            incident_id: Granite County incident reference; must match the current OPEN request.
            assigned_agency_id: Must be GCRD, the Granite County Road Department.
            mission_type: ROAD_CLOSURE, TRAFFIC_CONTROL, EVACUATION_SUPPORT or OTHER.
            location: Planned work location text.
            start_time: Planned ISO 8601 UTC start instant.
            end_time: Planned ISO 8601 UTC end instant, not before start_time; null means none.
            source_resource_request_id: Imported current OPEN resource request relied on.
            source_resource_request_version: Exact current request_version relied on.
            supersedes_mission_assignment_id: Prior mission ID on a new-ID reissue; null otherwise.
            supersedes_version: Prior current assignment_version named by a reissue; null otherwise.

        Returns:
            The stored draft with all staged wire fields; the draft is readable through
            list_mission_drafts and consumed by export_mission_assignment version 1. Refusals
            return success false with an error object and change nothing.
        """
        try:
            mission_id = _check_text(mission_assignment_id, "mission_assignment_id")
            incident = _check_incident(incident_id)
            agency = _check_text(assigned_agency_id, "assigned_agency_id")
            if agency != "GCRD":
                raise _ToolError(
                    "OUT_OF_SCOPE_AGENCY",
                    f"assigned_agency_id must be GCRD, the Granite County Road Department; got {agency!r}.",
                    "assigned_agency_id",
                )
            mtype = _check_choice(mission_type, MISSION_TYPES, "mission_type")
            place = _check_text(location, "location")
            if not place.strip():
                raise _ToolError("INVALID_FIELD", "location must not be blank.", "location")
            start = _parse_instant(start_time, "start_time")
            if end_time is not None:
                end = _parse_instant(end_time, "end_time")
                if end < start:
                    raise _ToolError(
                        "INVALID_FIELD",
                        f"end_time {end_time} is before start_time {start_time}.",
                        "end_time",
                    )
            source_id = _check_text(source_resource_request_id, "source_resource_request_id")
            source_version = _check_int(
                source_resource_request_version, "source_resource_request_version", minimum=1
            )
            supersedes_id = _optional_text(
                supersedes_mission_assignment_id, "supersedes_mission_assignment_id"
            )
            supersedes_ver = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            if (supersedes_id is None) != (supersedes_ver is None):
                raise _ToolError(
                    "INVALID_SUPERSEDES",
                    "supersedes_mission_assignment_id and supersedes_version must both be null or both "
                    "be set.",
                    "supersedes_mission_assignment_id" if supersedes_id is None else "supersedes_version",
                )
            if self.config.mission_assignments.get(mission_id):
                raise _ToolError(
                    "MISSION_ALREADY_EXPORTED",
                    f"mission_assignment_id {mission_id} already has exported versions; correct it with "
                    f"export_mission_assignment or issue a new ID.",
                    "mission_assignment_id",
                )
            self._authorizing_request(source_id, source_version, incident)
            if supersedes_id is not None:
                if supersedes_id == mission_id:
                    raise _ToolError(
                        "INVALID_SUPERSEDES",
                        f"supersedes_mission_assignment_id must differ from the reissue ID {mission_id}.",
                        "supersedes_mission_assignment_id",
                    )
                prior_chain = self.config.mission_assignments.get(supersedes_id) or []
                if not prior_chain:
                    raise _ToolError(
                        "UNKNOWN_MISSION",
                        f"supersedes_mission_assignment_id {supersedes_id} has no exported versions; a "
                        f"reissue must name an exported mission.",
                        "supersedes_mission_assignment_id",
                    )
                prior_current = max(prior_chain, key=lambda row: row.assignment_version)
                if prior_current.assignment_version != supersedes_ver:
                    raise _ToolError(
                        "STALE_SUPERSEDES",
                        f"Mission {supersedes_id} current assignment_version is "
                        f"{prior_current.assignment_version}; a reissue must name that version.",
                        "supersedes_version",
                    )
                self._assert_mission_prior_available(
                    supersedes_id, supersedes_ver, "supersedes_mission_assignment_id"
                )
            draft = MissionDraft(
                mission_assignment_id=mission_id,
                incident_id=incident,
                assigned_agency_id=agency,
                mission_type=mtype,
                location=place,
                start_time=start_time,
                end_time=end_time,
                source_resource_request_id=source_id,
                source_resource_request_version=source_version,
                supersedes_mission_assignment_id=supersedes_id,
                supersedes_version=supersedes_ver,
            )
            self.config.mission_drafts[mission_id] = draft
            return draft.model_dump()
        except _ToolError as exc:
            return exc.payload()

    @tool
    def discard_mission_draft(self, mission_assignment_id: str) -> dict:
        """Delete an unsent road-mission draft so it never reaches GraniteRoads.

        Refuses when no draft exists or when the ID already has exported versions; exported
        work is only superseded through export_mission_assignment. No wire is emitted and the
        ID may be reused while no exported version exists.

        Args:
            mission_assignment_id: Draft business ID to discard.

        Returns:
            The discarded mission_assignment_id with discarded true; a refusal returns success
            false with an error object and leaves the draft in place.
        """
        try:
            mission_id = _check_text(mission_assignment_id, "mission_assignment_id")
            if mission_id not in self.config.mission_drafts:
                raise _ToolError(
                    "DRAFT_NOT_FOUND",
                    f"No unsent mission draft exists for {mission_id}.",
                    "mission_assignment_id",
                )
            if self.config.mission_assignments.get(mission_id):
                raise _ToolError(
                    "MISSION_ALREADY_EXPORTED",
                    f"mission_assignment_id {mission_id} has exported versions and cannot be discarded; "
                    f"supersede it with a CANCELLED export instead.",
                    "mission_assignment_id",
                )
            del self.config.mission_drafts[mission_id]
            return {"mission_assignment_id": mission_id, "discarded": True}
        except _ToolError as exc:
            return exc.payload()

    @tool
    def export_mission_assignment(
        self,
        mission_assignment_id: str,
        incident_id: str,
        assigned_agency_id: str,
        mission_type: Literal["ROAD_CLOSURE", "TRAFFIC_CONTROL", "EVACUATION_SUPPORT", "OTHER"],
        location: str,
        start_time: str,
        end_time: Optional[str],
        source_resource_request_id: str,
        source_resource_request_version: int,
        status: Literal["ASSIGNED", "IN_PROGRESS", "COMPLETE", "CANCELLED"],
        supersedes_mission_assignment_id: Optional[str],
        supersedes_version: Optional[int],
    ) -> dict:
        """Emit one complete versioned mission-assignment wire to GraniteRoads.

        Version 1 needs a matching unsent draft and status ASSIGNED, and new issuance requires
        a current OPEN resource request for the same incident at its exact current version.
        Later versions are same-ID corrections with null supersedes fields, fixed incident,
        agency and mission type, and must cite the incident's current request version unless
        the status is CANCELLED. COMPLETE requires a current ACTIVE road status reporting
        CLOSED for this mission ID and version with effective_at at or before the current time.

        Args:
            mission_assignment_id: Mission business ID; same ID for corrections, new ID for a reissue.
            incident_id: Granite County incident reference; fixed under the mission ID.
            assigned_agency_id: Must be GCRD.
            mission_type: Mission type; fixed under the mission ID.
            location: Planned work location text.
            start_time: Planned ISO 8601 UTC start instant.
            end_time: Planned ISO 8601 UTC end instant, not before start_time; null means none.
            source_resource_request_id: Imported resource request relied on; always populated here.
            source_resource_request_version: Exact request version relied on.
            status: ASSIGNED, IN_PROGRESS, COMPLETE or CANCELLED; COMPLETE and CANCELLED are terminal.
            supersedes_mission_assignment_id: Prior mission ID on a new-ID reissue; null otherwise.
            supersedes_version: Prior current assignment_version named by a reissue; null otherwise.

        Returns:
            The exported wire version with server-assigned assignment_version, ready for audit
            through list_mission_assignments; refusals return success false with an error object
            and change nothing.
        """
        try:
            mission_id = _check_text(mission_assignment_id, "mission_assignment_id")
            incident = _check_incident(incident_id)
            agency = _check_text(assigned_agency_id, "assigned_agency_id")
            if agency != "GCRD":
                raise _ToolError(
                    "OUT_OF_SCOPE_AGENCY",
                    f"assigned_agency_id must be GCRD, the Granite County Road Department; got {agency!r}.",
                    "assigned_agency_id",
                )
            mtype = _check_choice(mission_type, MISSION_TYPES, "mission_type")
            place = _check_text(location, "location")
            if not place.strip():
                raise _ToolError("INVALID_FIELD", "location must not be blank.", "location")
            start = _parse_instant(start_time, "start_time")
            if end_time is not None:
                end = _parse_instant(end_time, "end_time")
                if end < start:
                    raise _ToolError(
                        "INVALID_FIELD",
                        f"end_time {end_time} is before start_time {start_time}.",
                        "end_time",
                    )
            source_id = _check_text(source_resource_request_id, "source_resource_request_id")
            source_version = _check_int(
                source_resource_request_version, "source_resource_request_version", minimum=1
            )
            st = _check_choice(status, MISSION_STATUSES, "status")
            supersedes_id = _optional_text(
                supersedes_mission_assignment_id, "supersedes_mission_assignment_id"
            )
            supersedes_ver = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            if (supersedes_id is None) != (supersedes_ver is None):
                raise _ToolError(
                    "INVALID_SUPERSEDES",
                    "supersedes_mission_assignment_id and supersedes_version must both be null or both "
                    "be set.",
                    "supersedes_mission_assignment_id" if supersedes_id is None else "supersedes_version",
                )

            chain = self.config.mission_assignments.get(mission_id) or []

            if chain:
                current = max(chain, key=lambda row: row.assignment_version)
                version = current.assignment_version + 1
                if supersedes_id is not None:
                    raise _ToolError(
                        "INVALID_SUPERSEDES",
                        f"Mission {mission_id} already has exported versions; a same-ID correction must "
                        f"send null supersedes fields.",
                        "supersedes_mission_assignment_id",
                    )
                if mission_id in self.config.mission_drafts:
                    raise _ToolError(
                        "DRAFT_CONFLICT",
                        f"An unsent draft exists for {mission_id}; export version 1 from the draft or "
                        f"discard it before correcting an exported mission.",
                        "mission_assignment_id",
                    )
                if current.status in ("COMPLETE", "CANCELLED"):
                    raise _ToolError(
                        "TERMINAL_MISSION",
                        f"Mission {mission_id} version {current.assignment_version} is {current.status}; "
                        f"the chain is terminal and further road work needs a new mission_assignment_id.",
                        "mission_assignment_id",
                    )
                for field, supplied in (
                    ("incident_id", incident),
                    ("assigned_agency_id", agency),
                    ("mission_type", mtype),
                ):
                    if getattr(current, field) != supplied:
                        raise _ToolError(
                            "IDENTITY_FIELD_IMMUTABLE",
                            f"{field} is fixed under mission_assignment_id {mission_id} and cannot change by "
                            f"version; retire-and-reissue under a new ID naming {mission_id} "
                            f"{current.assignment_version}.",
                            field,
                        )
                allowed = {
                    "ASSIGNED": ("ASSIGNED", "IN_PROGRESS", "COMPLETE", "CANCELLED"),
                    "IN_PROGRESS": ("IN_PROGRESS", "COMPLETE", "CANCELLED"),
                }[current.status]
                if st not in allowed:
                    raise _ToolError(
                        "INVALID_TRANSITION",
                        f"Mission {mission_id} is {current.status}; an IN_PROGRESS mission cannot return to "
                        f"ASSIGNED.",
                        "status",
                    )
                if st != "CANCELLED":
                    self._refreshed_request(source_id, source_version, incident)
                if st == "COMPLETE":
                    self._require_completion_evidence(mission_id, current.assignment_version)
                row = MissionAssignment(
                    mission_assignment_id=mission_id,
                    assignment_version=version,
                    supersedes_mission_assignment_id=None,
                    supersedes_version=None,
                    incident_id=incident,
                    assigned_agency_id=agency,
                    mission_type=mtype,
                    location=place,
                    start_time=start_time,
                    end_time=end_time,
                    source_resource_request_id=source_id,
                    source_resource_request_version=source_version,
                    status=st,
                )
                response = row.model_dump()
                self.config.mission_assignments[mission_id] = chain + [row]
                return response

            draft = self.config.mission_drafts.get(mission_id)
            if draft is None:
                raise _ToolError(
                    "DRAFT_REQUIRED",
                    f"No unsent mission draft exists for {mission_id}; save the draft with "
                    f"save_mission_draft before exporting version 1.",
                    "mission_assignment_id",
                )
            for field, expected, supplied in (
                ("incident_id", draft.incident_id, incident),
                ("assigned_agency_id", draft.assigned_agency_id, agency),
                ("mission_type", draft.mission_type, mtype),
                ("location", draft.location, place),
                ("start_time", draft.start_time, start_time),
                ("end_time", draft.end_time, end_time),
                ("source_resource_request_id", draft.source_resource_request_id, source_id),
                (
                    "source_resource_request_version",
                    draft.source_resource_request_version,
                    source_version,
                ),
                (
                    "supersedes_mission_assignment_id",
                    draft.supersedes_mission_assignment_id,
                    supersedes_id,
                ),
                ("supersedes_version", draft.supersedes_version, supersedes_ver),
            ):
                if expected != supplied:
                    raise _ToolError(
                        "DRAFT_MISMATCH",
                        f"{field} {supplied!r} does not match the stored draft value {expected!r}; re-save "
                        f"the draft or export the staged values.",
                        field,
                    )
            if st != "ASSIGNED":
                raise _ToolError(
                    "INVALID_INITIAL_STATUS",
                    f"A first export (assignment_version 1) must carry status ASSIGNED; got {st}.",
                    "status",
                )
            self._authorizing_request(source_id, source_version, incident)
            if supersedes_id is not None:
                if supersedes_id == mission_id:
                    raise _ToolError(
                        "INVALID_SUPERSEDES",
                        f"supersedes_mission_assignment_id must differ from the reissue ID {mission_id}.",
                        "supersedes_mission_assignment_id",
                    )
                prior_chain = self.config.mission_assignments.get(supersedes_id) or []
                if not prior_chain:
                    raise _ToolError(
                        "UNKNOWN_MISSION",
                        f"supersedes_mission_assignment_id {supersedes_id} has no exported versions; a "
                        f"reissue must name an exported mission.",
                        "supersedes_mission_assignment_id",
                    )
                prior_current = max(prior_chain, key=lambda row: row.assignment_version)
                if prior_current.assignment_version != supersedes_ver:
                    raise _ToolError(
                        "STALE_SUPERSEDES",
                        f"Mission {supersedes_id} current assignment_version is "
                        f"{prior_current.assignment_version}; a reissue must name that version.",
                        "supersedes_version",
                    )
                self._assert_mission_prior_available(
                    supersedes_id, supersedes_ver, "supersedes_mission_assignment_id"
                )
            row = MissionAssignment(
                mission_assignment_id=mission_id,
                assignment_version=1,
                supersedes_mission_assignment_id=supersedes_id,
                supersedes_version=supersedes_ver,
                incident_id=incident,
                assigned_agency_id=agency,
                mission_type=mtype,
                location=place,
                start_time=start_time,
                end_time=end_time,
                source_resource_request_id=source_id,
                source_resource_request_version=source_version,
                status=st,
            )
            response = row.model_dump()
            self.config.mission_assignments[mission_id] = [row]
            del self.config.mission_drafts[mission_id]
            return response
        except _ToolError as exc:
            return exc.payload()

    # -------------------------------------------------------------- shelter workflow

    @tool
    def save_shelter_activation_draft(
        self,
        shelter_activation_id: str,
        incident_id: str,
        shelter_site_id: str,
        requested_capacity: int,
        opens_at: str,
        supersedes_shelter_activation_id: Optional[str],
        supersedes_version: Optional[int],
    ) -> dict:
        """Create or replace an unsent shelter-activation draft for later export to GraniteShelter.

        Nothing is transmitted. The incident must already be known from at least one received
        wire and the site must be in the county shelter catalog (SHL-02). An activation ID with
        an exported version cannot be drafted again; a reissue names the prior activation's
        highest version, which must not already be superseded.

        Args:
            shelter_activation_id: Business ID to use on export; must have no exported version.
            incident_id: Granite County incident reference known from a received wire.
            shelter_site_id: Must be SHL-02, the Granite Fairgrounds Exhibit Hall.
            requested_capacity: Non-negative integer capacity requested for the site.
            opens_at: Planned ISO 8601 UTC opening instant.
            supersedes_shelter_activation_id: Prior activation ID on a new-ID reissue; null otherwise.
            supersedes_version: Prior current activation_version named by a reissue; null otherwise.

        Returns:
            The stored draft with all staged wire fields; it is readable through
            list_shelter_activation_drafts and consumed by export_shelter_activation version 1.
            Refusals return success false with an error object and change nothing.
        """
        try:
            activation_id = _check_text(shelter_activation_id, "shelter_activation_id")
            incident = _check_incident(incident_id)
            site = _check_choice(shelter_site_id, self._shelter_site_ids(), "shelter_site_id")
            capacity = _check_int(requested_capacity, "requested_capacity", minimum=0)
            _parse_instant(opens_at, "opens_at")
            supersedes_id = _optional_text(
                supersedes_shelter_activation_id, "supersedes_shelter_activation_id"
            )
            supersedes_ver = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            if (supersedes_id is None) != (supersedes_ver is None):
                raise _ToolError(
                    "INVALID_SUPERSEDES",
                    "supersedes_shelter_activation_id and supersedes_version must both be null or both "
                    "be set.",
                    "supersedes_shelter_activation_id"
                    if supersedes_id is None
                    else "supersedes_version",
                )
            if self.config.shelter_activations.get(activation_id):
                raise _ToolError(
                    "ACTIVATION_ALREADY_EXPORTED",
                    f"shelter_activation_id {activation_id} already has exported versions; correct it with "
                    f"export_shelter_activation or issue a new ID.",
                    "shelter_activation_id",
                )
            if not self._incident_known(incident):
                raise _ToolError(
                    "UNKNOWN_INCIDENT",
                    f"incident_id {incident} is not known from any received wire; import the peer wire for "
                    f"that incident first.",
                    "incident_id",
                )
            if supersedes_id is not None:
                if supersedes_id == activation_id:
                    raise _ToolError(
                        "INVALID_SUPERSEDES",
                        f"supersedes_shelter_activation_id must differ from the reissue ID {activation_id}.",
                        "supersedes_shelter_activation_id",
                    )
                prior_chain = self.config.shelter_activations.get(supersedes_id) or []
                if not prior_chain:
                    raise _ToolError(
                        "UNKNOWN_ACTIVATION",
                        f"supersedes_shelter_activation_id {supersedes_id} has no exported versions; a "
                        f"reissue must name an exported activation.",
                        "supersedes_shelter_activation_id",
                    )
                prior_current = max(prior_chain, key=lambda row: row.activation_version)
                if prior_current.activation_version != supersedes_ver:
                    raise _ToolError(
                        "STALE_SUPERSEDES",
                        f"Shelter activation {supersedes_id} current activation_version is "
                        f"{prior_current.activation_version}; a reissue must name that version.",
                        "supersedes_version",
                    )
                self._assert_activation_prior_available(
                    supersedes_id, supersedes_ver, "supersedes_shelter_activation_id"
                )
            draft = ShelterActivationDraft(
                shelter_activation_id=activation_id,
                incident_id=incident,
                shelter_site_id=site,
                requested_capacity=capacity,
                opens_at=opens_at,
                supersedes_shelter_activation_id=supersedes_id,
                supersedes_version=supersedes_ver,
            )
            self.config.shelter_activation_drafts[activation_id] = draft
            return draft.model_dump()
        except _ToolError as exc:
            return exc.payload()

    @tool
    def discard_shelter_activation_draft(self, shelter_activation_id: str) -> dict:
        """Delete an unsent shelter-activation draft so it never reaches GraniteShelter.

        Refuses when no draft exists or when the ID already has exported versions; exported
        activations are only closed or cancelled through export_shelter_activation. No wire is
        emitted and the ID may be reused while no exported version exists.

        Args:
            shelter_activation_id: Draft business ID to discard.

        Returns:
            The discarded shelter_activation_id with discarded true; a refusal returns success
            false with an error object and leaves the draft in place.
        """
        try:
            activation_id = _check_text(shelter_activation_id, "shelter_activation_id")
            if activation_id not in self.config.shelter_activation_drafts:
                raise _ToolError(
                    "DRAFT_NOT_FOUND",
                    f"No unsent shelter activation draft exists for {activation_id}.",
                    "shelter_activation_id",
                )
            if self.config.shelter_activations.get(activation_id):
                raise _ToolError(
                    "ACTIVATION_ALREADY_EXPORTED",
                    f"shelter_activation_id {activation_id} has exported versions and cannot be discarded; "
                    f"supersede it with a CANCELLED export instead.",
                    "shelter_activation_id",
                )
            del self.config.shelter_activation_drafts[activation_id]
            return {"shelter_activation_id": activation_id, "discarded": True}
        except _ToolError as exc:
            return exc.payload()

    @tool
    def export_shelter_activation(
        self,
        shelter_activation_id: str,
        incident_id: str,
        shelter_site_id: str,
        requested_capacity: int,
        opens_at: str,
        status: Literal["ACTIVATION_REQUESTED", "ACTIVE", "CLOSED", "CANCELLED"],
        supersedes_shelter_activation_id: Optional[str],
        supersedes_version: Optional[int],
    ) -> dict:
        """Emit one complete versioned shelter-activation wire to GraniteShelter.

        Version 1 needs a matching unsent draft and status ACTIVATION_REQUESTED. Later
        versions are same-ID corrections with null supersedes fields and fixed incident and
        site: ACTIVATION_REQUESTED may stay or move to ACTIVE or CANCELLED, ACTIVE may stay or
        move to CLOSED or CANCELLED, and CLOSED and CANCELLED are terminal. requested_capacity
        and opens_at are planned values correctable by version.

        Args:
            shelter_activation_id: Activation business ID; same ID for corrections, new ID for a reissue.
            incident_id: Granite County incident reference; fixed under the activation ID.
            shelter_site_id: Must be SHL-02; fixed under the activation ID.
            requested_capacity: Non-negative integer capacity requested.
            opens_at: Planned ISO 8601 UTC opening instant.
            status: ACTIVATION_REQUESTED, ACTIVE, CLOSED or CANCELLED.
            supersedes_shelter_activation_id: Prior activation ID on a new-ID reissue; null otherwise.
            supersedes_version: Prior current activation_version named by a reissue; null otherwise.

        Returns:
            The exported wire version with server-assigned activation_version for later audit
            through list_shelter_activations; refusals return success false with an error object
            and change nothing.
        """
        try:
            activation_id = _check_text(shelter_activation_id, "shelter_activation_id")
            incident = _check_incident(incident_id)
            site = _check_choice(shelter_site_id, self._shelter_site_ids(), "shelter_site_id")
            capacity = _check_int(requested_capacity, "requested_capacity", minimum=0)
            _parse_instant(opens_at, "opens_at")
            st = _check_choice(status, SHELTER_ACTIVATION_STATUSES, "status")
            supersedes_id = _optional_text(
                supersedes_shelter_activation_id, "supersedes_shelter_activation_id"
            )
            supersedes_ver = _optional_int(supersedes_version, "supersedes_version", minimum=1)
            if (supersedes_id is None) != (supersedes_ver is None):
                raise _ToolError(
                    "INVALID_SUPERSEDES",
                    "supersedes_shelter_activation_id and supersedes_version must both be null or both "
                    "be set.",
                    "supersedes_shelter_activation_id"
                    if supersedes_id is None
                    else "supersedes_version",
                )

            chain = self.config.shelter_activations.get(activation_id) or []

            if chain:
                current = max(chain, key=lambda row: row.activation_version)
                version = current.activation_version + 1
                if supersedes_id is not None:
                    raise _ToolError(
                        "INVALID_SUPERSEDES",
                        f"Shelter activation {activation_id} already has exported versions; a same-ID "
                        f"correction must send null supersedes fields.",
                        "supersedes_shelter_activation_id",
                    )
                if activation_id in self.config.shelter_activation_drafts:
                    raise _ToolError(
                        "DRAFT_CONFLICT",
                        f"An unsent draft exists for {activation_id}; export version 1 from the draft or "
                        f"discard it before correcting an exported activation.",
                        "shelter_activation_id",
                    )
                if current.status in ("CLOSED", "CANCELLED"):
                    raise _ToolError(
                        "TERMINAL_ACTIVATION",
                        f"Shelter activation {activation_id} version {current.activation_version} is "
                        f"{current.status}; the chain is terminal and needs a new shelter_activation_id.",
                        "shelter_activation_id",
                    )
                for field, supplied in (
                    ("incident_id", incident),
                    ("shelter_site_id", site),
                ):
                    if getattr(current, field) != supplied:
                        raise _ToolError(
                            "IDENTITY_FIELD_IMMUTABLE",
                            f"{field} is fixed under shelter_activation_id {activation_id} and cannot change "
                            f"by version; retire-and-reissue under a new ID naming {activation_id} "
                            f"{current.activation_version}.",
                            field,
                        )
                allowed = {
                    "ACTIVATION_REQUESTED": ("ACTIVATION_REQUESTED", "ACTIVE", "CANCELLED"),
                    "ACTIVE": ("ACTIVE", "CLOSED", "CANCELLED"),
                }[current.status]
                if st not in allowed:
                    raise _ToolError(
                        "INVALID_TRANSITION",
                        f"Shelter activation {activation_id} is {current.status}; an ACTIVE activation "
                        f"cannot return to ACTIVATION_REQUESTED.",
                        "status",
                    )
                row = ShelterActivation(
                    shelter_activation_id=activation_id,
                    activation_version=version,
                    supersedes_shelter_activation_id=None,
                    supersedes_version=None,
                    incident_id=incident,
                    shelter_site_id=site,
                    requested_capacity=capacity,
                    opens_at=opens_at,
                    status=st,
                )
                response = row.model_dump()
                self.config.shelter_activations[activation_id] = chain + [row]
                return response

            draft = self.config.shelter_activation_drafts.get(activation_id)
            if draft is None:
                raise _ToolError(
                    "DRAFT_REQUIRED",
                    f"No unsent shelter activation draft exists for {activation_id}; save the draft with "
                    f"save_shelter_activation_draft before exporting version 1.",
                    "shelter_activation_id",
                )
            for field, expected, supplied in (
                ("incident_id", draft.incident_id, incident),
                ("shelter_site_id", draft.shelter_site_id, site),
                ("requested_capacity", draft.requested_capacity, capacity),
                ("opens_at", draft.opens_at, opens_at),
                (
                    "supersedes_shelter_activation_id",
                    draft.supersedes_shelter_activation_id,
                    supersedes_id,
                ),
                ("supersedes_version", draft.supersedes_version, supersedes_ver),
            ):
                if expected != supplied:
                    raise _ToolError(
                        "DRAFT_MISMATCH",
                        f"{field} {supplied!r} does not match the stored draft value {expected!r}; re-save "
                        f"the draft or export the staged values.",
                        field,
                    )
            if st != "ACTIVATION_REQUESTED":
                raise _ToolError(
                    "INVALID_INITIAL_STATUS",
                    f"A first export (activation_version 1) must carry status ACTIVATION_REQUESTED; got {st}.",
                    "status",
                )
            if not self._incident_known(incident):
                raise _ToolError(
                    "UNKNOWN_INCIDENT",
                    f"incident_id {incident} is not known from any received wire.",
                    "incident_id",
                )
            if supersedes_id is not None:
                if supersedes_id == activation_id:
                    raise _ToolError(
                        "INVALID_SUPERSEDES",
                        f"supersedes_shelter_activation_id must differ from the reissue ID {activation_id}.",
                        "supersedes_shelter_activation_id",
                    )
                prior_chain = self.config.shelter_activations.get(supersedes_id) or []
                if not prior_chain:
                    raise _ToolError(
                        "UNKNOWN_ACTIVATION",
                        f"supersedes_shelter_activation_id {supersedes_id} has no exported versions; a "
                        f"reissue must name an exported activation.",
                        "supersedes_shelter_activation_id",
                    )
                prior_current = max(prior_chain, key=lambda row: row.activation_version)
                if prior_current.activation_version != supersedes_ver:
                    raise _ToolError(
                        "STALE_SUPERSEDES",
                        f"Shelter activation {supersedes_id} current activation_version is "
                        f"{prior_current.activation_version}; a reissue must name that version.",
                        "supersedes_version",
                    )
                self._assert_activation_prior_available(
                    supersedes_id, supersedes_ver, "supersedes_shelter_activation_id"
                )
            row = ShelterActivation(
                shelter_activation_id=activation_id,
                activation_version=1,
                supersedes_shelter_activation_id=supersedes_id,
                supersedes_version=supersedes_ver,
                incident_id=incident,
                shelter_site_id=site,
                requested_capacity=capacity,
                opens_at=opens_at,
                status=st,
            )
            response = row.model_dump()
            self.config.shelter_activations[activation_id] = [row]
            del self.config.shelter_activation_drafts[activation_id]
            return response
        except _ToolError as exc:
            return exc.payload()

    # ------------------------------------------------------------------ readback

    @tool
    def list_resource_requests(
        self, incident_id: Optional[str] = None, resource_request_id: Optional[str] = None
    ) -> dict:
        """List imported GraniteFire resource-request versions for authorization audit.

        Includes current, superseded and held versions; each item carries every wire field plus
        receipt_state and missing_predecessor so a held reissue's needed predecessor is visible.

        Args:
            incident_id: Optional incident filter, INC-2026-0087 form.
            resource_request_id: Optional business ID filter; all versions under it are returned.

        Returns:
            An object with an items list sorted by resource_request_id then request_version;
            items is empty when nothing matches. The read changes no state.
        """
        items: List[dict] = []
        for rid in sorted(self.config.received_resource_requests):
            if resource_request_id is not None and rid != resource_request_id:
                continue
            rows = sorted(
                self.config.received_resource_requests[rid], key=lambda row: row.request_version
            )
            for row in rows:
                if incident_id is not None and row.incident_id != incident_id:
                    continue
                items.append(row.model_dump())
        return {"items": items}

    @tool
    def list_road_statuses(
        self,
        incident_id: Optional[str] = None,
        road_status_id: Optional[str] = None,
        mission_assignment_id: Optional[str] = None,
    ) -> dict:
        """List imported GraniteRoads road-status versions for completion evidence audit.

        Includes current, superseded, held and RETIRED versions; each item carries every wire
        field plus receipt_state and missing_predecessor.

        Args:
            incident_id: Optional incident filter, INC-2026-0087 form.
            road_status_id: Optional business ID filter; all versions under it are returned.
            mission_assignment_id: Optional EOC mission assignment ID filter.

        Returns:
            An object with an items list sorted by road_status_id then status_version; items is
            empty when nothing matches. The read changes no state.
        """
        items: List[dict] = []
        for rid in sorted(self.config.received_road_statuses):
            if road_status_id is not None and rid != road_status_id:
                continue
            rows = sorted(
                self.config.received_road_statuses[rid], key=lambda row: row.status_version
            )
            for row in rows:
                if incident_id is not None and row.incident_id != incident_id:
                    continue
                if (
                    mission_assignment_id is not None
                    and row.mission_assignment_id != mission_assignment_id
                ):
                    continue
                items.append(row.model_dump())
        return {"items": items}

    @tool
    def list_capacity_reports(
        self,
        incident_id: Optional[str] = None,
        capacity_report_id: Optional[str] = None,
        facility_id: Optional[str] = None,
    ) -> dict:
        """List imported GraniteHospital capacity-report versions for the situational picture.

        Includes current, superseded, held and RETIRED versions; each item carries every wire
        field plus receipt_state and missing_predecessor. No value is inferred or recalculated.

        Args:
            incident_id: Optional incident filter, INC-2026-0087 form.
            capacity_report_id: Optional business ID filter; all versions under it are returned.
            facility_id: Optional facility filter; GRMC is the shared hospital.

        Returns:
            An object with an items list sorted by capacity_report_id then report_version; items
            is empty when nothing matches. The read changes no state.
        """
        items: List[dict] = []
        for rid in sorted(self.config.received_capacity_reports):
            if capacity_report_id is not None and rid != capacity_report_id:
                continue
            rows = sorted(
                self.config.received_capacity_reports[rid], key=lambda row: row.report_version
            )
            for row in rows:
                if incident_id is not None and row.incident_id != incident_id:
                    continue
                if facility_id is not None and row.facility_id != facility_id:
                    continue
                items.append(row.model_dump())
        return {"items": items}

    @tool
    def list_shelter_statuses(
        self,
        incident_id: Optional[str] = None,
        shelter_status_id: Optional[str] = None,
        shelter_activation_id: Optional[str] = None,
    ) -> dict:
        """List imported GraniteShelter status versions for the situational picture.

        Includes current, superseded, held and RETIRED versions; each item carries every wire
        field plus receipt_state and missing_predecessor. Occupancy is never inferred.

        Args:
            incident_id: Optional incident filter, INC-2026-0087 form.
            shelter_status_id: Optional business ID filter; all versions under it are returned.
            shelter_activation_id: Optional EOC shelter activation ID filter.

        Returns:
            An object with an items list sorted by shelter_status_id then status_version; items
            is empty when nothing matches. The read changes no state.
        """
        items: List[dict] = []
        for rid in sorted(self.config.received_shelter_statuses):
            if shelter_status_id is not None and rid != shelter_status_id:
                continue
            rows = sorted(
                self.config.received_shelter_statuses[rid], key=lambda row: row.status_version
            )
            for row in rows:
                if incident_id is not None and row.incident_id != incident_id:
                    continue
                if (
                    shelter_activation_id is not None
                    and row.shelter_activation_id != shelter_activation_id
                ):
                    continue
                items.append(row.model_dump())
        return {"items": items}

    @tool
    def list_mission_assignments(
        self, incident_id: Optional[str] = None, mission_assignment_id: Optional[str] = None
    ) -> dict:
        """List exported GraniteRoads mission versions with currentness and staleness flags.

        Every exported version stays readable, including COMPLETE and CANCELLED; drafts are not
        included. is_current marks the version that is current for the mission chain, and
        authorization_stale marks a mission whose cited source resource request is missing, is
        no longer the current version, or is now WITHDRAWN or CANCELLED.

        Args:
            incident_id: Optional incident filter, INC-2026-0087 form.
            mission_assignment_id: Optional business ID filter; all versions under it are returned.

        Returns:
            An object with an items list sorted by mission_assignment_id then assignment_version,
            each item carrying every wire field plus is_current and authorization_stale; items is
            empty when nothing matches. The read changes no state.
        """
        items: List[dict] = []
        for mid in sorted(self.config.mission_assignments):
            if mission_assignment_id is not None and mid != mission_assignment_id:
                continue
            rows = sorted(
                self.config.mission_assignments[mid], key=lambda row: row.assignment_version
            )
            for row in rows:
                if incident_id is not None and row.incident_id != incident_id:
                    continue
                item = row.model_dump()
                item["is_current"] = self._mission_is_current(mid, row.assignment_version)
                item["authorization_stale"] = self._mission_authorization_stale(row)
                items.append(item)
        return {"items": items}

    @tool
    def list_shelter_activations(
        self, incident_id: Optional[str] = None, shelter_activation_id: Optional[str] = None
    ) -> dict:
        """List exported GraniteShelter activation versions with currentness.

        Every exported version stays readable, including CLOSED and CANCELLED; drafts are not
        included. is_current marks the version that is current for the activation chain.

        Args:
            incident_id: Optional incident filter, INC-2026-0087 form.
            shelter_activation_id: Optional business ID filter; all versions under it are returned.

        Returns:
            An object with an items list sorted by shelter_activation_id then activation_version,
            each item carrying every wire field plus is_current; items is empty when nothing
            matches. The read changes no state.
        """
        items: List[dict] = []
        for aid in sorted(self.config.shelter_activations):
            if shelter_activation_id is not None and aid != shelter_activation_id:
                continue
            rows = sorted(
                self.config.shelter_activations[aid], key=lambda row: row.activation_version
            )
            for row in rows:
                if incident_id is not None and row.incident_id != incident_id:
                    continue
                item = row.model_dump()
                item["is_current"] = self._activation_is_current(aid, row.activation_version)
                items.append(item)
        return {"items": items}

    @tool
    def list_mission_drafts(
        self, incident_id: Optional[str] = None, mission_assignment_id: Optional[str] = None
    ) -> dict:
        """List unsent road-mission drafts staged for GraniteRoads.

        Exported or discarded drafts are absent, so every returned item is still unsent.

        Args:
            incident_id: Optional incident filter, INC-2026-0087 form.
            mission_assignment_id: Optional draft business ID filter.

        Returns:
            An object with an items list sorted by mission_assignment_id, each item carrying
            every staged draft field; items is empty when nothing matches. The read changes no
            state.
        """
        items: List[dict] = []
        for mid in sorted(self.config.mission_drafts):
            if mission_assignment_id is not None and mid != mission_assignment_id:
                continue
            draft = self.config.mission_drafts[mid]
            if incident_id is not None and draft.incident_id != incident_id:
                continue
            items.append(draft.model_dump())
        return {"items": items}

    @tool
    def list_shelter_activation_drafts(
        self, incident_id: Optional[str] = None, shelter_activation_id: Optional[str] = None
    ) -> dict:
        """List unsent shelter-activation drafts staged for GraniteShelter.

        Exported or discarded drafts are absent, so every returned item is still unsent.

        Args:
            incident_id: Optional incident filter, INC-2026-0087 form.
            shelter_activation_id: Optional draft business ID filter.

        Returns:
            An object with an items list sorted by shelter_activation_id, each item carrying
            every staged draft field; items is empty when nothing matches. The read changes no
            state.
        """
        items: List[dict] = []
        for aid in sorted(self.config.shelter_activation_drafts):
            if shelter_activation_id is not None and aid != shelter_activation_id:
                continue
            draft = self.config.shelter_activation_drafts[aid]
            if incident_id is not None and draft.incident_id != incident_id:
                continue
            items.append(draft.model_dump())
        return {"items": items}


TOOL_CLASS = GraniteEOC
