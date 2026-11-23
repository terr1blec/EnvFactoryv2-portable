"""Granite Fire Rescue District (GNFD) battalion chief workspace.

State model and agent tools for the GraniteResponse member environment
``GraniteFire``: imports Granite911 dispatch wires, manages the district
apparatus roster and fireground assignments, records GNFD-owned fire incident
status, and exports versioned resource requests to the Granite County EOC.
"""

import math
import re
from datetime import date, datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------
# Closed vocabularies (shared wire enums plus local enums)
# --------------------------------------------------------------------------
INCIDENT_TYPES = (
    "WILDLAND_FIRE",
    "STRUCTURE_FIRE",
    "MEDICAL",
    "MEDICAL_STANDBY",
    "HAZMAT",
    "OTHER",
)
PRIORITIES = ("IMMEDIATE", "PRIORITY", "ROUTINE")
DISPATCH_STATUSES = ("DISPATCHED", "CANCELLED", "CLOSED")
RESOURCE_TYPES = (
    "WILDLAND_ENGINE",
    "STRUCTURE_ENGINE",
    "WATER_TENDER",
    "DOZER",
    "CREW",
    "MEDICAL_UNIT",
    "OTHER",
)
REQUEST_STATUSES = ("OPEN", "FILLED", "WITHDRAWN", "CANCELLED")
PRODUCED_REQUEST_STATUSES = ("OPEN", "WITHDRAWN", "CANCELLED")
FIRE_STATUSES = ("ACTIVE", "CONTAINED", "CONTROLLED", "OUT")
AVAILABILITY_STATUSES = ("AVAILABLE", "ASSIGNED")
ASSIGNMENT_STATUSES = ("ASSIGNED", "EN_ROUTE", "ON_SCENE", "RELEASED")
FIRE_DISPATCH_TYPES = ("WILDLAND_FIRE", "STRUCTURE_FIRE")

OWN_AGENCY_ID = "GNFD"

OPERATIONAL_PERIOD_PATTERN = re.compile(r"^(\d{4})-(\d{2})-(\d{2}) (DAY|NIGHT)$")

# Sentinel default for record_fire_status(size_acres=...). A negative acreage can never be a
# valid size, so -1.0 marks "argument omitted" and keeps it distinct from an explicit JSON
# null, which clears a recorded size. It is a plain JSON-safe float so parameter schema
# generation stays valid.
ACRES_OMITTED = -1.0


# --------------------------------------------------------------------------
# Validation helpers
# --------------------------------------------------------------------------
class _InputError(ValueError):
    """Controlled refusal carrying the offending field and an error code."""

    def __init__(self, field: str, message: str, code: str = "INVALID_ARGUMENT"):
        super().__init__(message)
        self.field = field
        self.code = code


def _parse_instant(value: str, field: str) -> datetime:
    """Parse an ISO 8601 UTC instant string, refusing impossible or offset values."""
    if not isinstance(value, str) or not value.strip():
        raise _InputError(field, f"{field} must be an ISO 8601 UTC instant string; received {value!r}.")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _InputError(
            field,
            f"{field} must be an ISO 8601 UTC instant such as '2026-07-20T15:00:00Z'; received {value!r}.",
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(None):
        raise _InputError(
            field,
            f"{field} must be an ISO 8601 UTC instant with a zero UTC offset; received {value!r}.",
        )
    return parsed


def _check_int(value, field: str, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _InputError(field, f"{field} must be an integer; received {value!r}.")
    if minimum is not None and value < minimum:
        raise _InputError(field, f"{field} must be at least {minimum}; received {value}.")
    if maximum is not None and value > maximum:
        raise _InputError(field, f"{field} must be at most {maximum}; received {value}.")
    return value


def _check_number(value, field: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _InputError(field, f"{field} must be a number; received {value!r}.")
    number = float(value)
    if not math.isfinite(number):
        raise _InputError(field, f"{field} must be a finite number; received {value!r}.")
    if number < low or number > high:
        raise _InputError(field, f"{field} must be between {low} and {high}; received {value!r}.")
    return number


def _check_operational_period(value: str) -> str:
    if not isinstance(value, str):
        raise _InputError(
            "operational_period",
            "operational_period must be 'YYYY-MM-DD DAY' or 'YYYY-MM-DD NIGHT' in America/Denver; "
            f"received {value!r}.",
        )
    match = OPERATIONAL_PERIOD_PATTERN.match(value)
    if not match:
        raise _InputError(
            "operational_period",
            "operational_period must be 'YYYY-MM-DD DAY' or 'YYYY-MM-DD NIGHT' in America/Denver; "
            f"received {value!r}.",
        )
    try:
        date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        raise _InputError(
            "operational_period",
            f"operational_period names an impossible America/Denver calendar date: {value!r}.",
        )
    return value


def _instant_ts(value: str) -> float:
    """Sort key for a stored instant string; unparseable values sort last."""
    try:
        return _parse_instant(value, "instant").timestamp()
    except _InputError:
        return float("-inf")


def _dispatch_key(dispatch_id: str, dispatch_version: int) -> str:
    return f"{dispatch_id}::{dispatch_version}"


def _request_key(resource_request_id: str, request_version: int) -> str:
    return f"{resource_request_id}::{request_version}"


# --------------------------------------------------------------------------
# Reference and fixture defaults
# --------------------------------------------------------------------------
def _default_agencies() -> Dict[str, "AgencyReference"]:
    rows = [
        ("GCC911", "Granite County 911 Communications"),
        ("GCEOC", "Granite County Emergency Operations Center"),
        ("GNFD", "Granite Fire Rescue District"),
        ("GCEMS", "Granite Ambulance Service"),
        ("GCRD", "Granite County Road Department"),
        ("GRMC", "Granite Regional Medical Center"),
        ("GCSHL", "Granite County Shelter Team"),
    ]
    return {agency_id: AgencyReference(agency_id=agency_id, name=name) for agency_id, name in rows}


def _default_apparatus() -> Dict[str, "ApparatusUnit"]:
    rows = [
        ApparatusUnit(
            unit_id="E-31",
            resource_type="WILDLAND_ENGINE",
            type_number=3,
            pump_gpm=150,
            tank_gallons=500,
            net_horsepower=None,
            min_crew=3,
            home_station="Station 1",
            availability_status="AVAILABLE",
        ),
        ApparatusUnit(
            unit_id="E-36",
            resource_type="WILDLAND_ENGINE",
            type_number=6,
            pump_gpm=30,
            tank_gallons=300,
            net_horsepower=None,
            min_crew=2,
            home_station="Station 2",
            availability_status="AVAILABLE",
        ),
        ApparatusUnit(
            unit_id="WT-32",
            resource_type="WATER_TENDER",
            type_number=3,
            pump_gpm=200,
            tank_gallons=2000,
            net_horsepower=None,
            min_crew=2,
            home_station="Station 1",
            availability_status="AVAILABLE",
        ),
        ApparatusUnit(
            unit_id="D-3",
            resource_type="DOZER",
            type_number=3,
            pump_gpm=None,
            tank_gallons=None,
            net_horsepower=150,
            min_crew=2,
            home_station="Station 3",
            availability_status="AVAILABLE",
        ),
    ]
    return {unit.unit_id: unit for unit in rows}


# --------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------
class AgencyReference(BaseModel):
    """Static shared agency catalog row."""

    agency_id: str = Field(description="Shared agency reference ID, e.g. GNFD.")
    name: str = Field(description="Shared agency display name.")


class ApparatusUnit(BaseModel):
    """Local GNFD apparatus roster row with mutable availability."""

    unit_id: str = Field(description="Local GNFD unit ID such as E-31, E-36, WT-32 or D-3.")
    resource_type: Literal[
        "WILDLAND_ENGINE",
        "STRUCTURE_ENGINE",
        "WATER_TENDER",
        "DOZER",
        "CREW",
        "MEDICAL_UNIT",
        "OTHER",
    ] = Field(description="Shared resource_type enum describing the apparatus class.")
    type_number: int = Field(ge=1, description="NWCG-style type number for the apparatus class.")
    pump_gpm: Optional[int] = Field(default=None, ge=0, description="Rated pump capacity in GPM, or null.")
    tank_gallons: Optional[int] = Field(default=None, ge=0, description="Water tank capacity in gallons, or null.")
    net_horsepower: Optional[int] = Field(default=None, ge=0, description="Net horsepower for dozers, or null.")
    min_crew: int = Field(default=1, ge=0, description="Minimum crew size associated with the apparatus.")
    home_station: str = Field(description="GNFD home station label.")
    availability_status: Literal["AVAILABLE", "ASSIGNED"] = Field(
        default="AVAILABLE",
        description="Mutable availability: AVAILABLE when the unit may be assigned, ASSIGNED while it holds an active assignment.",
    )


class DispatchRequest(BaseModel):
    """Verbatim inbound Granite911 dispatch wire plus local receipt metadata."""

    dispatch_id: str = Field(description="Granite911 business ID; fixed wire identity for the dispatch.")
    dispatch_version: int = Field(ge=1, description="Integer version starting at 1; highest non-retired version is current.")
    supersedes_dispatch_id: Optional[str] = Field(
        default=None, description="Prior dispatch_id retired by this reissue, or null."
    )
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Prior dispatch_version retired by this reissue, or null."
    )
    incident_id: str = Field(description="Operational incident ID from Granite911; fixed identity field.")
    agency_id: str = Field(description="Recipient agency ID; accepted records are addressed to GNFD.")
    incident_type: Literal[
        "WILDLAND_FIRE",
        "STRUCTURE_FIRE",
        "MEDICAL",
        "MEDICAL_STANDBY",
        "HAZMAT",
        "OTHER",
    ] = Field(description="Fixed identity incident type enum.")
    priority: Literal["IMMEDIATE", "PRIORITY", "ROUTINE"] = Field(description="Dispatch priority enum.")
    location: str = Field(description="Fixed identity text location from the dispatch wire.")
    latitude: float = Field(ge=-90.0, le=90.0, description="WGS84 decimal degrees latitude stored as supplied.")
    longitude: float = Field(ge=-180.0, le=180.0, description="WGS84 decimal degrees longitude stored as supplied.")
    reported_at: str = Field(description="Fixed actual ISO 8601 UTC report instant.")
    units_requested: int = Field(ge=0, description="Non-negative integer units requested by Granite911.")
    status: Literal["DISPATCHED", "CANCELLED", "CLOSED"] = Field(description="Dispatch status enum.")
    received_at: str = Field(description="Local ISO 8601 UTC receipt instant; local metadata, not wire.")
    is_current: bool = Field(
        default=True,
        description="Derived local currentness flag: true only for the highest non-retired version under the dispatch ID.",
    )


class FireIncident(BaseModel):
    """GNFD-owned authoritative fireground status for an incident."""

    incident_id: str = Field(description="Operational incident ID received from Granite911.")
    incident_type: Literal["WILDLAND_FIRE", "STRUCTURE_FIRE"] = Field(
        description="Inherited from the selected current dispatch."
    )
    location: str = Field(description="Inherited current dispatch location text.")
    latitude: float = Field(ge=-90.0, le=90.0, description="Inherited WGS84 latitude stored without rounding.")
    longitude: float = Field(ge=-180.0, le=180.0, description="Inherited WGS84 longitude stored without rounding.")
    reported_at: str = Field(description="Inherited fixed ISO 8601 UTC report instant from the selected dispatch.")
    fire_status: Literal["ACTIVE", "CONTAINED", "CONTROLLED", "OUT"] = Field(
        description="GNFD fire status enum."
    )
    containment_percent: int = Field(
        ge=0, le=100, description="Integer percent of perimeter contained; 100 for CONTAINED, CONTROLLED and OUT."
    )
    size_acres: Optional[float] = Field(default=None, ge=0.0, description="Reported or estimated size in acres, or null.")
    status_effective_at: str = Field(description="Actual ISO 8601 UTC instant the current fire status was declared.")


class IncidentAssignment(BaseModel):
    """Local record that a named GNFD apparatus works an incident under a dispatch authorization."""

    assignment_id: str = Field(description="Local GNFD assignment ID allocated as FA-YYYY-NNNN.")
    incident_id: str = Field(description="Incident being worked.")
    unit_id: str = Field(description="ApparatusUnit ID assigned to the incident.")
    dispatch_id: str = Field(description="Dispatch business ID that authorized the response.")
    dispatch_version: int = Field(ge=1, description="Exact dispatch_version current when the assignment was created.")
    assigned_at: str = Field(description="Actual ISO 8601 UTC assignment instant taken from current_time.")
    status: Literal["ASSIGNED", "EN_ROUTE", "ON_SCENE", "RELEASED"] = Field(description="Local assignment status enum.")
    released_at: Optional[str] = Field(default=None, description="Actual ISO 8601 UTC release instant, or null.")


class ResourceRequest(BaseModel):
    """Outbound versioned GraniteFire resource request wire plus local export metadata."""

    resource_request_id: str = Field(description="Business identity for the resource request wire.")
    request_version: int = Field(ge=1, description="Integer version starting at 1; highest non-retired version is current.")
    supersedes_resource_request_id: Optional[str] = Field(
        default=None, description="Prior resource_request_id retired by this reissue, or null."
    )
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Prior request_version retired by this reissue, or null."
    )
    incident_id: str = Field(description="Incident the request supports; fixed identity field.")
    requesting_agency_id: str = Field(description="Requesting agency ID; always GNFD.")
    resource_type: Literal[
        "WILDLAND_ENGINE",
        "STRUCTURE_ENGINE",
        "WATER_TENDER",
        "DOZER",
        "CREW",
        "MEDICAL_UNIT",
        "OTHER",
    ] = Field(description="Shared resource_type enum; fixed identity field.")
    quantity: int = Field(ge=0, description="Integer count of typed resources; exported requests require at least 1.")
    needed_by: str = Field(description="Planned ISO 8601 UTC instant; stored exactly as supplied.")
    operational_period: str = Field(description="America/Denver period string 'YYYY-MM-DD DAY' or 'YYYY-MM-DD NIGHT'.")
    status: Literal["OPEN", "FILLED", "WITHDRAWN", "CANCELLED"] = Field(description="Wire status enum.")
    exported_at: str = Field(description="Local ISO 8601 UTC export instant; local metadata, not wire.")
    is_current: bool = Field(
        default=True,
        description="Derived local currentness flag: true only for the highest non-retired version under the request ID.",
    )


class RetirementLink(BaseModel):
    """Internal replacement map so a retired business ID never becomes current again."""

    object_type: Literal["DISPATCH", "RESOURCE_REQUEST"] = Field(description="DISPATCH or RESOURCE_REQUEST.")
    retired_id: str = Field(description="Business ID retired by the reissue.")
    retired_version: int = Field(ge=1, description="Highest version of the retired ID at reissue time.")
    replacement_id: str = Field(description="New business ID issued by the reissue.")
    replacement_version: int = Field(ge=1, description="Version of the replacement at creation, normally 1.")
    created_at: str = Field(description="Actual ISO 8601 UTC instant the retirement link was recorded.")


class GraniteFireState(BaseModel):
    """Complete GraniteFire state; a valid state exists from an empty dict."""

    current_time: str = Field(
        default="2026-07-20T14:06:00+00:00",
        description="ISO 8601 UTC instant the tools read as now; the runtime owns and advances this clock.",
    )
    agencies: Dict[str, AgencyReference] = Field(
        default_factory=_default_agencies, description="Shared agency reference catalog keyed by agency_id."
    )
    apparatus_units: Dict[str, ApparatusUnit] = Field(
        default_factory=_default_apparatus, description="GNFD apparatus roster keyed by unit_id."
    )
    dispatch_requests: Dict[str, DispatchRequest] = Field(
        default_factory=dict, description="Received dispatch wire versions keyed by 'dispatch_id::dispatch_version'."
    )
    fire_incidents: Dict[str, FireIncident] = Field(
        default_factory=dict, description="GNFD fire incident statuses keyed by incident_id."
    )
    assignments: Dict[str, IncidentAssignment] = Field(
        default_factory=dict, description="Local apparatus assignments keyed by assignment_id."
    )
    resource_requests: Dict[str, ResourceRequest] = Field(
        default_factory=dict, description="Exported resource request versions keyed by 'resource_request_id::request_version'."
    )
    retirement_links: Dict[str, RetirementLink] = Field(
        default_factory=dict, description="Retirement links keyed by '<object_type>::<retired_id>'."
    )


AUTHORING_POLICY = {
    "seed": [
        "/agencies",
        "/apparatus_units",
        "/dispatch_requests",
        "/fire_incidents",
        "/assignments",
        "/resource_requests",
        "/retirement_links",
    ],
    "advance": ["/dispatch_requests", "/retirement_links"],
    "protected": [
        "/agencies/*/agency_id",
        "/apparatus_units/*/unit_id",
    ],
    "collections": {
        "/apparatus_units": {"key": "unit_id"},
        "/assignments": {"key": "assignment_id"},
        "/fire_incidents": {"key": "incident_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants across an authored state; never mutates its inputs."""
    if not isinstance(after, dict):
        raise ValueError("Authored state must be a JSON object.")

    agencies = after.get("agencies") or {}
    units = after.get("apparatus_units") or {}
    dispatches = after.get("dispatch_requests") or {}
    requests = after.get("resource_requests") or {}
    incidents = after.get("fire_incidents") or {}
    assignments = after.get("assignments") or {}
    links = after.get("retirement_links") or {}

    if not isinstance(agencies, dict) or not isinstance(units, dict):
        raise ValueError("agencies and apparatus_units must be JSON objects keyed by their IDs.")

    active_by_unit: Dict[str, str] = {}
    for key, assignment in assignments.items():
        if not isinstance(assignment, dict):
            raise ValueError(f"Assignment {key} must be a JSON object.")
        label = assignment.get("assignment_id") or key
        unit_id = assignment.get("unit_id")
        unit = units.get(unit_id)
        if unit is None:
            raise ValueError(
                f"Assignment {label} references unit_id {unit_id!r}, which is not in apparatus_units; "
                f"use one of {sorted(units)}."
            )
        dispatch_key = _dispatch_key(assignment.get("dispatch_id"), assignment.get("dispatch_version"))
        dispatch = dispatches.get(dispatch_key)
        if dispatch is None:
            raise ValueError(
                f"Assignment {label} cites dispatch {assignment.get('dispatch_id')!r} version "
                f"{assignment.get('dispatch_version')!r}, which is not stored; import that dispatch version first."
            )
        if dispatch.get("incident_id") != assignment.get("incident_id"):
            raise ValueError(
                f"Assignment {label} incident_id {assignment.get('incident_id')!r} does not match dispatch "
                f"{dispatch_key} incident_id {dispatch.get('incident_id')!r}."
            )
        if assignment.get("status") == "RELEASED":
            if not assignment.get("released_at"):
                raise ValueError(f"Assignment {label} is RELEASED but released_at is null; set the release instant.")
        else:
            if assignment.get("released_at"):
                raise ValueError(
                    f"Assignment {label} is {assignment.get('status')} but released_at is set; "
                    "only RELEASED assignments carry a release instant."
                )
            if unit_id in active_by_unit:
                raise ValueError(
                    f"Unit {unit_id} holds two active assignments ({active_by_unit[unit_id]} and {label}); "
                    "release one before assigning the unit again."
                )
            active_by_unit[unit_id] = label
            if unit.get("availability_status") != "ASSIGNED":
                raise ValueError(
                    f"Unit {unit_id} availability_status is {unit.get('availability_status')!r} but it holds active "
                    f"assignment {label}; set availability_status to 'ASSIGNED'."
                )
    for unit_id, unit in units.items():
        if unit.get("availability_status") == "ASSIGNED" and unit_id not in active_by_unit:
            raise ValueError(
                f"Unit {unit_id} is ASSIGNED but holds no active assignment; set availability_status to "
                "'AVAILABLE' or author the assignment."
            )

    for key, incident in incidents.items():
        if not isinstance(incident, dict):
            raise ValueError(f"Fire incident {key} must be a JSON object.")
        label = incident.get("incident_id") or key
        if incident.get("incident_type") not in FIRE_DISPATCH_TYPES:
            raise ValueError(
                f"Fire incident {label} incident_type must be one of {list(FIRE_DISPATCH_TYPES)}; "
                f"got {incident.get('incident_type')!r}."
            )
        if not any(
            row.get("incident_id") == label and row.get("agency_id") == OWN_AGENCY_ID
            for row in dispatches.values()
        ):
            raise ValueError(
                f"Fire incident {label} has no GNFD dispatch for that incident; import the Granite911 dispatch first."
            )
        percent = incident.get("containment_percent")
        status = incident.get("fire_status")
        if status == "ACTIVE" and isinstance(percent, int) and percent >= 100:
            raise ValueError(
                f"Fire incident {label} is ACTIVE, so containment_percent must be 0-99; got {percent}."
            )
        if status in ("CONTAINED", "CONTROLLED", "OUT") and percent != 100:
            raise ValueError(
                f"Fire incident {label} is {status}, so containment_percent must be 100; got {percent}."
            )

    for key, request in requests.items():
        if not isinstance(request, dict):
            raise ValueError(f"Resource request {key} must be a JSON object.")
        label = f"{request.get('resource_request_id')} version {request.get('request_version')}"
        if request.get("requesting_agency_id") != OWN_AGENCY_ID:
            raise ValueError(
                f"Resource request {label} requesting_agency_id must be {OWN_AGENCY_ID!r}; "
                f"got {request.get('requesting_agency_id')!r}."
            )
        quantity = request.get("quantity")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ValueError(f"Resource request {label} quantity must be an integer >= 1; got {quantity!r}.")
        if not any(
            row.get("incident_id") == request.get("incident_id") and row.get("agency_id") == OWN_AGENCY_ID
            for row in dispatches.values()
        ):
            raise ValueError(
                f"Resource request {label} incident_id {request.get('incident_id')!r} has no GNFD dispatch; "
                "import the Granite911 dispatch for the incident before exporting a request."
            )

    for key, link in links.items():
        if not isinstance(link, dict):
            raise ValueError(f"Retirement link {key} must be a JSON object.")
        object_type = link.get("object_type")
        if object_type == "DISPATCH":
            pool, id_field = dispatches, "dispatch_id"
        elif object_type == "RESOURCE_REQUEST":
            pool, id_field = requests, "resource_request_id"
        else:
            raise ValueError(
                f"Retirement link {key} object_type must be 'DISPATCH' or 'RESOURCE_REQUEST'; got {object_type!r}."
            )
        if not any(row.get(id_field) == link.get("retired_id") for row in pool.values()):
            raise ValueError(
                f"Retirement link {key} retires {link.get('retired_id')!r}, which is not stored; "
                "keep the retired record readable."
            )
        if not any(row.get(id_field) == link.get("replacement_id") for row in pool.values()):
            raise ValueError(
                f"Retirement link {key} names replacement {link.get('replacement_id')!r}, which is not stored; "
                "store the reissue before recording the retirement."
            )

    if (mode or "").lower() == "advance":
        for key, row in (before.get("dispatch_requests") or {}).items():
            current = dispatches.get(key)
            if current is None:
                raise ValueError(
                    f"Dispatch {key} was removed from state; received dispatch versions must be retained."
                )
            for field_name in (
                "dispatch_id",
                "dispatch_version",
                "supersedes_dispatch_id",
                "supersedes_version",
                "incident_id",
                "agency_id",
                "incident_type",
                "priority",
                "location",
                "latitude",
                "longitude",
                "reported_at",
                "units_requested",
                "status",
                "received_at",
            ):
                if row.get(field_name) != current.get(field_name):
                    raise ValueError(
                        f"Dispatch {key} field {field_name} changed from {row.get(field_name)!r} to "
                        f"{current.get(field_name)!r}; a received wire version is immutable - send a correction "
                        "as a new version instead."
                    )
        for key, row in (before.get("resource_requests") or {}).items():
            current = requests.get(key)
            if current is None:
                raise ValueError(
                    f"Resource request {key} was removed from state; exported request versions must be retained."
                )
            for field_name in (
                "resource_request_id",
                "request_version",
                "supersedes_resource_request_id",
                "supersedes_version",
                "incident_id",
                "requesting_agency_id",
                "resource_type",
                "quantity",
                "needed_by",
                "operational_period",
                "status",
                "exported_at",
            ):
                if row.get(field_name) != current.get(field_name):
                    raise ValueError(
                        f"Resource request {key} field {field_name} changed from {row.get(field_name)!r} to "
                        f"{current.get(field_name)!r}; an exported wire version is immutable - export a correction "
                        "as a new version instead."
                    )


class GraniteFire:
    """Granite Fire Rescue District battalion chief workspace."""

    def __init__(self, config: dict):
        self.config = GraniteFireState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------
    def _refusal(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field:
            error["field"] = field
        return {"error": error}

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    @staticmethod
    def _install(candidate: GraniteFireState) -> GraniteFireState:
        return GraniteFireState(**candidate.model_dump())

    @staticmethod
    def _is_retired(state: GraniteFireState, object_type: str, object_id: str) -> bool:
        return any(
            link.object_type == object_type and link.retired_id == object_id
            for link in state.retirement_links.values()
        )

    @staticmethod
    def _dispatch_rows(state: GraniteFireState, dispatch_id: str) -> List[DispatchRequest]:
        rows = [row for row in state.dispatch_requests.values() if row.dispatch_id == dispatch_id]
        rows.sort(key=lambda row: row.dispatch_version)
        return rows

    @staticmethod
    def _request_rows(state: GraniteFireState, resource_request_id: str) -> List[ResourceRequest]:
        rows = [row for row in state.resource_requests.values() if row.resource_request_id == resource_request_id]
        rows.sort(key=lambda row: row.request_version)
        return rows

    def _dispatch_is_current(self, state: GraniteFireState, row: DispatchRequest) -> bool:
        if self._is_retired(state, "DISPATCH", row.dispatch_id):
            return False
        rows = self._dispatch_rows(state, row.dispatch_id)
        if not rows:
            return False
        return row.dispatch_version == rows[-1].dispatch_version

    def _request_is_current(self, state: GraniteFireState, row: ResourceRequest) -> bool:
        if self._is_retired(state, "RESOURCE_REQUEST", row.resource_request_id):
            return False
        rows = self._request_rows(state, row.resource_request_id)
        if not rows:
            return False
        return row.request_version == rows[-1].request_version

    def _current_request(self, state: GraniteFireState, resource_request_id: str) -> Optional[ResourceRequest]:
        if self._is_retired(state, "RESOURCE_REQUEST", resource_request_id):
            return None
        rows = self._request_rows(state, resource_request_id)
        return rows[-1] if rows else None

    def _resolve_current_dispatch(self, state: GraniteFireState, dispatch_id: str) -> Optional[DispatchRequest]:
        """Follow retirement links to the current record of a dispatch ID's live successor."""
        seen: List[str] = []
        current_id = dispatch_id
        for _ in range(64):
            if current_id in seen:
                return None
            seen.append(current_id)
            successors = [
                link
                for link in state.retirement_links.values()
                if link.object_type == "DISPATCH" and link.retired_id == current_id
            ]
            if successors:
                successors.sort(key=lambda link: (link.created_at, link.replacement_id))
                current_id = successors[-1].replacement_id
                continue
            rows = self._dispatch_rows(state, current_id)
            return rows[-1] if rows else None
        return None

    def _recompute_dispatch_flags(self, state: GraniteFireState) -> None:
        best: Dict[str, int] = {}
        for row in state.dispatch_requests.values():
            if self._is_retired(state, "DISPATCH", row.dispatch_id):
                continue
            if row.dispatch_id not in best or row.dispatch_version > best[row.dispatch_id]:
                best[row.dispatch_id] = row.dispatch_version
        for row in state.dispatch_requests.values():
            if self._is_retired(state, "DISPATCH", row.dispatch_id):
                row.is_current = False
            else:
                row.is_current = row.dispatch_version == best.get(row.dispatch_id)

    def _recompute_request_flags(self, state: GraniteFireState) -> None:
        best: Dict[str, int] = {}
        for row in state.resource_requests.values():
            if self._is_retired(state, "RESOURCE_REQUEST", row.resource_request_id):
                continue
            if (
                row.resource_request_id not in best
                or row.request_version > best[row.resource_request_id]
            ):
                best[row.resource_request_id] = row.request_version
        for row in state.resource_requests.values():
            if self._is_retired(state, "RESOURCE_REQUEST", row.resource_request_id):
                row.is_current = False
            else:
                row.is_current = row.request_version == best.get(row.resource_request_id)

    def _authorizing_dispatch(
        self,
        state: GraniteFireState,
        incident_id: str,
        allowed_types: Optional[tuple] = None,
    ) -> Optional[DispatchRequest]:
        rows = []
        for row in state.dispatch_requests.values():
            if row.incident_id != incident_id or row.agency_id != OWN_AGENCY_ID:
                continue
            if row.status not in ("DISPATCHED", "CLOSED"):
                continue
            if allowed_types is not None and row.incident_type not in allowed_types:
                continue
            if not self._dispatch_is_current(state, row):
                continue
            rows.append(row)
        if not rows:
            return None
        rows.sort(key=lambda row: (-_instant_ts(row.received_at), row.dispatch_id, -row.dispatch_version))
        return rows[0]

    def _fire_is_out(self, state: GraniteFireState, incident_id: str) -> bool:
        incident = state.fire_incidents.get(incident_id)
        return incident is not None and incident.fire_status == "OUT"

    def _open_current_requests(self, state: GraniteFireState, incident_id: str) -> List[ResourceRequest]:
        return [
            row
            for row in state.resource_requests.values()
            if row.incident_id == incident_id
            and row.status == "OPEN"
            and self._request_is_current(state, row)
        ]

    @staticmethod
    def _unit_has_active_assignment(state: GraniteFireState, unit_id: str) -> bool:
        return any(
            assignment.unit_id == unit_id and assignment.status != "RELEASED"
            for assignment in state.assignments.values()
        )

    def _auto_release(self, state: GraniteFireState, dispatch_ids: List[str], at: str) -> List[str]:
        released: List[str] = []
        affected_units: List[str] = []
        for assignment in state.assignments.values():
            if assignment.dispatch_id in dispatch_ids and assignment.status != "RELEASED":
                assignment.status = "RELEASED"
                assignment.released_at = at
                released.append(assignment.assignment_id)
                if assignment.unit_id not in affected_units:
                    affected_units.append(assignment.unit_id)
        for unit_id in affected_units:
            if self._unit_has_active_assignment(state, unit_id):
                continue
            unit = state.apparatus_units.get(unit_id)
            if unit is not None:
                unit.availability_status = "AVAILABLE"
        return released

    def _allocate_assignment_id(self, state: GraniteFireState) -> str:
        try:
            year = _parse_instant(state.current_time, "current_time").year
        except _InputError:
            year = 2026
        prefix = f"FA-{year}-"
        highest = 0
        for assignment_id in state.assignments:
            if assignment_id.startswith(prefix):
                suffix = assignment_id[len(prefix):]
                if suffix.isdigit():
                    highest = max(highest, int(suffix))
        candidate = highest + 1
        while f"{prefix}{candidate:04d}" in state.assignments:
            candidate += 1
        return f"{prefix}{candidate:04d}"

    # ------------------------------------------------------------------
    # Serializers
    # ------------------------------------------------------------------
    @staticmethod
    def _dispatch_payload(row: DispatchRequest, is_current: bool) -> dict:
        return {
            "dispatch_id": row.dispatch_id,
            "dispatch_version": row.dispatch_version,
            "supersedes_dispatch_id": row.supersedes_dispatch_id,
            "supersedes_version": row.supersedes_version,
            "incident_id": row.incident_id,
            "agency_id": row.agency_id,
            "incident_type": row.incident_type,
            "priority": row.priority,
            "location": row.location,
            "latitude": row.latitude,
            "longitude": row.longitude,
            "reported_at": row.reported_at,
            "units_requested": row.units_requested,
            "status": row.status,
            "received_at": row.received_at,
            "is_current": is_current,
        }

    @staticmethod
    def _request_payload(row: ResourceRequest, is_current: bool) -> dict:
        return {
            "resource_request_id": row.resource_request_id,
            "request_version": row.request_version,
            "supersedes_resource_request_id": row.supersedes_resource_request_id,
            "supersedes_version": row.supersedes_version,
            "incident_id": row.incident_id,
            "requesting_agency_id": row.requesting_agency_id,
            "resource_type": row.resource_type,
            "quantity": row.quantity,
            "needed_by": row.needed_by,
            "operational_period": row.operational_period,
            "status": row.status,
            "exported_at": row.exported_at,
            "is_current": is_current,
        }

    @staticmethod
    def _incident_payload(row: FireIncident) -> dict:
        return {
            "incident_id": row.incident_id,
            "incident_type": row.incident_type,
            "location": row.location,
            "latitude": row.latitude,
            "longitude": row.longitude,
            "reported_at": row.reported_at,
            "fire_status": row.fire_status,
            "containment_percent": row.containment_percent,
            "size_acres": row.size_acres,
            "status_effective_at": row.status_effective_at,
        }

    @staticmethod
    def _assignment_payload(row: IncidentAssignment) -> dict:
        return {
            "assignment_id": row.assignment_id,
            "incident_id": row.incident_id,
            "unit_id": row.unit_id,
            "dispatch_id": row.dispatch_id,
            "dispatch_version": row.dispatch_version,
            "assigned_at": row.assigned_at,
            "status": row.status,
            "released_at": row.released_at,
        }

    @staticmethod
    def _apparatus_payload(row: ApparatusUnit) -> dict:
        return {
            "unit_id": row.unit_id,
            "resource_type": row.resource_type,
            "type_number": row.type_number,
            "pump_gpm": row.pump_gpm,
            "tank_gallons": row.tank_gallons,
            "net_horsepower": row.net_horsepower,
            "min_crew": row.min_crew,
            "home_station": row.home_station,
            "availability_status": row.availability_status,
        }

    # ------------------------------------------------------------------
    # Handoff: receive Granite911 dispatch wire
    # ------------------------------------------------------------------
    @tool
    def import_dispatch_request(
        self,
        dispatch_id: str,
        dispatch_version: int,
        supersedes_dispatch_id: Optional[str],
        supersedes_version: Optional[int],
        incident_id: str,
        agency_id: str,
        incident_type: Literal[
            "WILDLAND_FIRE",
            "STRUCTURE_FIRE",
            "MEDICAL",
            "MEDICAL_STANDBY",
            "HAZMAT",
            "OTHER",
        ],
        priority: Literal["IMMEDIATE", "PRIORITY", "ROUTINE"],
        location: str,
        latitude: float,
        longitude: float,
        reported_at: str,
        units_requested: int,
        status: Literal["DISPATCHED", "CANCELLED", "CLOSED"],
    ) -> dict:
        """Import a Granite911 dispatch wire addressed to GNFD and retain it verbatim.

        Accepts a new dispatch (version 1, null supersedes fields), a same-ID correction,
        or a retire-and-reissue naming its predecessor. Only an accepted current
        CANCELLED record auto-releases active assignments; CLOSED blocks new assignments
        without releasing. An exact duplicate (dispatch_id, dispatch_version) or a reissue
        whose named predecessor version does not match the highest held version is refused
        with no state change.

        Args:
            dispatch_id: Granite911 business ID for the dispatch.
            dispatch_version: Integer version starting at 1; highest non-retired version is current.
            supersedes_dispatch_id: Prior dispatch_id retired by this reissue, or null.
            supersedes_version: Prior dispatch_version retired by this reissue, or null.
            incident_id: Operational incident ID from Granite911.
            agency_id: Recipient agency ID; must be GNFD.
            incident_type: One of WILDLAND_FIRE, STRUCTURE_FIRE, MEDICAL, MEDICAL_STANDBY, HAZMAT, OTHER.
            priority: One of IMMEDIATE, PRIORITY, ROUTINE.
            location: Fixed identity text location from the dispatch.
            latitude: WGS84 decimal degrees latitude, stored as supplied.
            longitude: WGS84 decimal degrees longitude, stored as supplied.
            reported_at: Fixed ISO 8601 UTC report instant, not later than current_time.
            units_requested: Non-negative integer count of units requested.
            status: One of DISPATCHED, CANCELLED, CLOSED.

        Returns:
            The stored dispatch with every wire key plus received_at and is_current, which
            assign_apparatus cites as authorizing dispatch_id and dispatch_version.
        """
        for field_name, value in (
            ("dispatch_id", dispatch_id),
            ("incident_id", incident_id),
            ("agency_id", agency_id),
            ("location", location),
        ):
            if not isinstance(value, str):
                return self._refusal(
                    "INVALID_ARGUMENT", f"{field_name} must be a string; received {value!r}.", field_name
                )

        try:
            version = _check_int(dispatch_version, "dispatch_version", minimum=1)
            units = _check_int(units_requested, "units_requested", minimum=0)
            lat = _check_number(latitude, "latitude", -90.0, 90.0)
            lon = _check_number(longitude, "longitude", -180.0, 180.0)
            reported = _parse_instant(reported_at, "reported_at")
            if supersedes_dispatch_id is not None and not isinstance(supersedes_dispatch_id, str):
                raise _InputError(
                    "supersedes_dispatch_id",
                    f"supersedes_dispatch_id must be a dispatch ID string or null; received {supersedes_dispatch_id!r}.",
                )
            sup_version = (
                _check_int(supersedes_version, "supersedes_version", minimum=1)
                if supersedes_version is not None
                else None
            )
        except _InputError as exc:
            return self._refusal(exc.code, str(exc), exc.field)

        if incident_type not in INCIDENT_TYPES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"incident_type must be one of {list(INCIDENT_TYPES)}; received {incident_type!r}.",
                "incident_type",
            )
        if priority not in PRIORITIES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"priority must be one of {list(PRIORITIES)}; received {priority!r}.",
                "priority",
            )
        if status not in DISPATCH_STATUSES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"status must be one of {list(DISPATCH_STATUSES)}; received {status!r}.",
                "status",
            )
        if agency_id not in self.config.agencies:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"agency_id {agency_id!r} is not a known agency; use one of {sorted(self.config.agencies)}.",
                "agency_id",
            )
        if agency_id != OWN_AGENCY_ID:
            return self._refusal(
                "OUT_OF_SCOPE",
                f"Dispatch {dispatch_id} is addressed to {agency_id}; GraniteFire only imports dispatches addressed to GNFD.",
                "agency_id",
            )
        if reported > self._now():
            return self._refusal(
                "INVALID_ARGUMENT",
                f"reported_at {reported_at!r} is later than current_time {self.config.current_time!r}; "
                "a dispatch cannot be received before it was reported.",
                "reported_at",
            )
        if (supersedes_dispatch_id is None) != (sup_version is None):
            return self._refusal(
                "INCOMPLETE_SUPERSEDES",
                "Provide both supersedes_dispatch_id and supersedes_version for a reissue, or null for both.",
                "supersedes_dispatch_id",
            )

        key = _dispatch_key(dispatch_id, version)
        if key in self.config.dispatch_requests:
            return self._refusal(
                "DUPLICATE_DISPATCH",
                f"Dispatch {dispatch_id} version {version} already exists.",
                "dispatch_version",
            )

        existing = self._dispatch_rows(self.config, dispatch_id)
        if supersedes_dispatch_id is None:
            if not existing and version != 1:
                return self._refusal(
                    "INVALID_NEW_VERSION",
                    f"Dispatch {dispatch_id} is a new ID, so dispatch_version must be 1; received {version}.",
                    "dispatch_version",
                )
        else:
            if existing:
                return self._refusal(
                    "REISSUE_REQUIRES_NEW_ID",
                    f"Dispatch {dispatch_id} already holds versions; a reissue must use a new dispatch_id at version 1.",
                    "dispatch_id",
                )
            if version != 1:
                return self._refusal(
                    "INVALID_REISSUE_VERSION",
                    f"Reissue {dispatch_id} must arrive at dispatch_version 1; received {version}.",
                    "dispatch_version",
                )
            predecessor_rows = self._dispatch_rows(self.config, supersedes_dispatch_id)
            if not predecessor_rows:
                return self._refusal(
                    "PREDECESSOR_NOT_FOUND",
                    f"Predecessor {supersedes_dispatch_id} is not stored; request that dispatch from Granite911 "
                    "through the same handoff before the reissue can be accepted.",
                    "supersedes_dispatch_id",
                )
            if self._is_retired(self.config, "DISPATCH", supersedes_dispatch_id):
                return self._refusal(
                    "PREDECESSOR_RETIRED",
                    f"Predecessor {supersedes_dispatch_id} is already retired by a later reissue; "
                    "a reissue may only name the current predecessor.",
                    "supersedes_dispatch_id",
                )
            highest = predecessor_rows[-1].dispatch_version
            if highest != sup_version:
                return self._refusal(
                    "PREDECESSOR_VERSION_MISMATCH",
                    f"Predecessor {supersedes_dispatch_id} highest held version is {highest}, not {sup_version}; "
                    f"reissue {dispatch_id} is not promoted - request the matching predecessor from Granite911.",
                    "supersedes_version",
                )

        candidate = self.config.model_copy(deep=True)
        candidate.dispatch_requests[key] = DispatchRequest(
            dispatch_id=dispatch_id,
            dispatch_version=version,
            supersedes_dispatch_id=supersedes_dispatch_id,
            supersedes_version=sup_version,
            incident_id=incident_id,
            agency_id=agency_id,
            incident_type=incident_type,
            priority=priority,
            location=location,
            latitude=lat,
            longitude=lon,
            reported_at=reported_at,
            units_requested=units,
            status=status,
            received_at=candidate.current_time,
            is_current=True,
        )
        if supersedes_dispatch_id is not None and sup_version is not None:
            candidate.retirement_links[f"DISPATCH::{supersedes_dispatch_id}"] = RetirementLink(
                object_type="DISPATCH",
                retired_id=supersedes_dispatch_id,
                retired_version=sup_version,
                replacement_id=dispatch_id,
                replacement_version=1,
                created_at=candidate.current_time,
            )
        self._recompute_dispatch_flags(candidate)
        stored = candidate.dispatch_requests[key]
        if stored.is_current and stored.status == "CANCELLED":
            targets = [dispatch_id]
            if supersedes_dispatch_id is not None:
                targets.append(supersedes_dispatch_id)
            self._auto_release(candidate, targets, candidate.current_time)
        response = self._dispatch_payload(stored, stored.is_current)
        self.config = self._install(candidate)
        return response

    @tool
    def list_dispatch_requests(
        self,
        dispatch_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        dispatch_version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """List stored Granite911 dispatch versions with exact wire values and currentness.

        Filters combine with AND. Ordering is received_at descending, then dispatch_id
        ascending, then dispatch_version descending. Superseded, cancelled and retired
        versions stay readable; make no state change.

        Args:
            dispatch_id: Optional exact dispatch business ID filter.
            incident_id: Optional incident ID filter.
            dispatch_version: Optional exact dispatch_version filter.
            current_only: When true, return only the highest non-retired version per dispatch_id.

        Returns:
            {"dispatches": [...]} where each row carries every wire key plus received_at and
            is_current, so an authorizing dispatch_version can be proven.
        """
        if dispatch_id is not None and not isinstance(dispatch_id, str):
            return self._refusal("INVALID_ARGUMENT", "dispatch_id must be a string.", "dispatch_id")
        if incident_id is not None and not isinstance(incident_id, str):
            return self._refusal("INVALID_ARGUMENT", "incident_id must be a string.", "incident_id")
        if dispatch_version is not None:
            if isinstance(dispatch_version, bool) or not isinstance(dispatch_version, int):
                return self._refusal(
                    "INVALID_ARGUMENT", "dispatch_version must be an integer.", "dispatch_version"
                )
        if not isinstance(current_only, bool):
            return self._refusal("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")

        rows = []
        for row in self.config.dispatch_requests.values():
            if dispatch_id is not None and row.dispatch_id != dispatch_id:
                continue
            if incident_id is not None and row.incident_id != incident_id:
                continue
            if dispatch_version is not None and row.dispatch_version != dispatch_version:
                continue
            is_current = self._dispatch_is_current(self.config, row)
            if current_only and not is_current:
                continue
            rows.append((row, is_current))
        rows.sort(key=lambda item: (-_instant_ts(item[0].received_at), item[0].dispatch_id, -item[0].dispatch_version))
        return {"dispatches": [self._dispatch_payload(row, is_current) for row, is_current in rows]}

    # ------------------------------------------------------------------
    # GNFD-owned fire incident status
    # ------------------------------------------------------------------
    @tool
    def record_fire_status(
        self,
        incident_id: str,
        fire_status: Literal["ACTIVE", "CONTAINED", "CONTROLLED", "OUT"],
        containment_percent: int,
        effective_at: str,
        size_acres: Optional[float] = ACRES_OMITTED,
    ) -> dict:
        """Create or correct GNFD's authoritative fire incident status for an incident.

        Requires a current non-cancelled GNFD dispatch of type WILDLAND_FIRE or
        STRUCTURE_FIRE for the incident; inherited attributes are refreshed from that
        dispatch and are not caller-editable. OUT is refused while a current resource
        request for the incident is still OPEN, and OUT blocks new assignments and new
        OPEN requests until a later call clears it. Refusals write nothing.

        Args:
            incident_id: Incident ID from a current Granite911 dispatch.
            fire_status: One of ACTIVE, CONTAINED, CONTROLLED, OUT.
            containment_percent: Integer percent 0-100; ACTIVE requires 0-99, the other statuses require 100.
            effective_at: ISO 8601 UTC declaration instant, not later than current_time nor earlier than reported_at.
            size_acres: Fire size in acres. Omit it on an update to keep the size already on record
                (a new record starts with null); pass an explicit null to clear a recorded size back
                to unknown.

        Returns:
            The FireIncident record with inherited dispatch attributes, fire_status,
            containment_percent, size_acres and status_effective_at.
        """
        if not isinstance(incident_id, str):
            return self._refusal("INVALID_ARGUMENT", "incident_id must be a string.", "incident_id")
        if fire_status not in FIRE_STATUSES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"fire_status must be one of {list(FIRE_STATUSES)}; received {fire_status!r}.",
                "fire_status",
            )
        try:
            percent = _check_int(containment_percent, "containment_percent", minimum=0, maximum=100)
            effective = _parse_instant(effective_at, "effective_at")
            if size_acres is ACRES_OMITTED:
                acres_supplied = False
                acres: Optional[float] = None
            elif size_acres is None:
                acres_supplied = True
                acres = None
            else:
                acres_supplied = True
                acres = _check_number(size_acres, "size_acres", 0.0, 1.0e12)
        except _InputError as exc:
            return self._refusal(exc.code, str(exc), exc.field)

        if fire_status == "ACTIVE":
            if percent >= 100:
                return self._refusal(
                    "INVALID_CONTAINMENT",
                    f"fire_status ACTIVE requires containment_percent 0-99; received {percent}. "
                    "Use CONTAINED, CONTROLLED or OUT for 100 percent.",
                    "containment_percent",
                )
        elif percent != 100:
            return self._refusal(
                "INVALID_CONTAINMENT",
                f"fire_status {fire_status} requires containment_percent 100; received {percent}.",
                "containment_percent",
            )

        now = self._now()
        selected = self._authorizing_dispatch(self.config, incident_id, FIRE_DISPATCH_TYPES)
        if selected is None:
            return self._refusal(
                "NO_CURRENT_FIRE_DISPATCH",
                f"No current non-cancelled GNFD dispatch of type {list(FIRE_DISPATCH_TYPES)} exists for incident "
                f"{incident_id}; import the Granite911 dispatch for this incident first.",
                "incident_id",
            )
        try:
            reported = _parse_instant(selected.reported_at, "reported_at")
        except _InputError as exc:
            return self._refusal(exc.code, str(exc), "reported_at")
        if effective > now:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"effective_at {effective_at!r} is later than current_time {self.config.current_time!r}; "
                "a declaration cannot be recorded before it happened.",
                "effective_at",
            )
        if effective < reported:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"effective_at {effective_at!r} is earlier than dispatch {selected.dispatch_id} reported_at "
                f"{selected.reported_at!r}.",
                "effective_at",
            )

        if fire_status == "OUT":
            open_requests = self._open_current_requests(self.config, incident_id)
            if open_requests:
                identifiers = sorted(row.resource_request_id for row in open_requests)
                return self._refusal(
                    "OPEN_RESOURCE_REQUEST_EXISTS",
                    f"Incident {incident_id} still has current OPEN resource requests {identifiers}; "
                    "export WITHDRAWN or CANCELLED for each before declaring the fire OUT.",
                    "fire_status",
                )

        prior = self.config.fire_incidents.get(incident_id)
        if acres_supplied:
            resolved_size = acres
        else:
            resolved_size = prior.size_acres if prior is not None else None

        candidate = self.config.model_copy(deep=True)
        candidate.fire_incidents[incident_id] = FireIncident(
            incident_id=incident_id,
            incident_type=selected.incident_type,
            location=selected.location,
            latitude=selected.latitude,
            longitude=selected.longitude,
            reported_at=selected.reported_at,
            fire_status=fire_status,
            containment_percent=percent,
            size_acres=resolved_size,
            status_effective_at=effective_at,
        )
        response = self._incident_payload(candidate.fire_incidents[incident_id])
        self.config = self._install(candidate)
        return response

    @tool
    def list_fire_incidents(
        self,
        incident_id: Optional[str] = None,
        fire_status: Optional[Literal["ACTIVE", "CONTAINED", "CONTROLLED", "OUT"]] = None,
    ) -> dict:
        """List GNFD fire incident statuses with inherited dispatch attributes.

        Filters combine with AND; results are ordered by incident_id ascending. Make no
        state change.

        Args:
            incident_id: Optional exact incident ID filter.
            fire_status: Optional filter: ACTIVE, CONTAINED, CONTROLLED or OUT.

        Returns:
            {"incidents": [...]} with incident_id, inherited location/latitude/longitude/
            incident_type/reported_at, fire_status, containment_percent, size_acres and
            status_effective_at.
        """
        if incident_id is not None and not isinstance(incident_id, str):
            return self._refusal("INVALID_ARGUMENT", "incident_id must be a string.", "incident_id")
        if fire_status is not None and fire_status not in FIRE_STATUSES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"fire_status must be one of {list(FIRE_STATUSES)}; received {fire_status!r}.",
                "fire_status",
            )
        rows = []
        for row in self.config.fire_incidents.values():
            if incident_id is not None and row.incident_id != incident_id:
                continue
            if fire_status is not None and row.fire_status != fire_status:
                continue
            rows.append(row)
        rows.sort(key=lambda row: row.incident_id)
        return {"incidents": [self._incident_payload(row) for row in rows]}

    # ------------------------------------------------------------------
    # Apparatus roster
    # ------------------------------------------------------------------
    @tool
    def list_apparatus(
        self,
        resource_type: Optional[
            Literal[
                "WILDLAND_ENGINE",
                "STRUCTURE_ENGINE",
                "WATER_TENDER",
                "DOZER",
                "CREW",
                "MEDICAL_UNIT",
                "OTHER",
            ]
        ] = None,
        availability_status: Optional[Literal["AVAILABLE", "ASSIGNED"]] = None,
    ) -> dict:
        """List the GNFD apparatus roster with typing attributes and mutable availability.

        Filters combine with AND; results are ordered by unit_id ascending. Make no state
        change.

        Args:
            resource_type: Optional filter on the shared resource_type enum.
            availability_status: Optional filter: AVAILABLE or ASSIGNED.

        Returns:
            {"apparatus": [...]} with unit_id, resource_type, type_number, pump_gpm,
            tank_gallons, net_horsepower, min_crew, home_station and availability_status.
        """
        if resource_type is not None and resource_type not in RESOURCE_TYPES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"resource_type must be one of {list(RESOURCE_TYPES)}; received {resource_type!r}.",
                "resource_type",
            )
        if availability_status is not None and availability_status not in AVAILABILITY_STATUSES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"availability_status must be one of {list(AVAILABILITY_STATUSES)}; "
                f"received {availability_status!r}.",
                "availability_status",
            )
        rows = []
        for row in self.config.apparatus_units.values():
            if resource_type is not None and row.resource_type != resource_type:
                continue
            if availability_status is not None and row.availability_status != availability_status:
                continue
            rows.append(row)
        rows.sort(key=lambda row: row.unit_id)
        return {"apparatus": [self._apparatus_payload(row) for row in rows]}

    @tool
    def assign_apparatus(
        self,
        incident_id: str,
        unit_id: str,
        dispatch_id: str,
        dispatch_version: int,
    ) -> dict:
        """Assign an available GNFD apparatus to an incident under a current DISPATCHED dispatch.

        The cited dispatch_id and dispatch_version must be the stored current version of a
        GNFD dispatch for the same incident with status DISPATCHED; a CANCELLED or CLOSED
        current version does not authorize a new assignment, and an incident declared OUT
        cannot take new units. The unit must be AVAILABLE. The assignment records the
        authorizing dispatch_version and marks the unit ASSIGNED. Refusals write nothing.

        Args:
            incident_id: Incident ID from a current dispatch.
            unit_id: ApparatusUnit ID from list_apparatus.
            dispatch_id: Dispatch business ID from list_dispatch_requests.
            dispatch_version: Exact authorizing dispatch version; must be current and DISPATCHED.

        Returns:
            The assignment with assignment_id, incident_id, unit_id, dispatch_id,
            dispatch_version, assigned_at, status and released_at.
        """
        for field_name, value in (
            ("incident_id", incident_id),
            ("unit_id", unit_id),
            ("dispatch_id", dispatch_id),
        ):
            if not isinstance(value, str):
                return self._refusal(
                    "INVALID_ARGUMENT", f"{field_name} must be a string; received {value!r}.", field_name
                )
        try:
            version = _check_int(dispatch_version, "dispatch_version", minimum=1)
        except _InputError as exc:
            return self._refusal(exc.code, str(exc), exc.field)

        unit = self.config.apparatus_units.get(unit_id)
        if unit is None:
            return self._refusal(
                "UNIT_NOT_FOUND",
                f"Unit {unit_id!r} is not in the GNFD roster; use one of {sorted(self.config.apparatus_units)}.",
                "unit_id",
            )
        if unit.availability_status != "AVAILABLE" or self._unit_has_active_assignment(self.config, unit_id):
            return self._refusal(
                "UNIT_NOT_AVAILABLE",
                f"Unit {unit_id} is not AVAILABLE; release its active assignment before assigning it again.",
                "unit_id",
            )

        key = _dispatch_key(dispatch_id, version)
        record = self.config.dispatch_requests.get(key)
        if record is None:
            return self._refusal(
                "DISPATCH_NOT_FOUND",
                f"Dispatch {dispatch_id} version {version} is not stored; import that version from Granite911 first.",
                "dispatch_version",
            )
        if not self._dispatch_is_current(self.config, record):
            current = self._dispatch_current_version(dispatch_id)
            return self._refusal(
                "DISPATCH_NOT_CURRENT",
                f"Dispatch {dispatch_id} version {version} is not current"
                + (f"; cite version {current}" if current is not None else "; the ID is retired")
                + ".",
                "dispatch_version",
            )
        if record.incident_id != incident_id:
            return self._refusal(
                "INCIDENT_MISMATCH",
                f"Dispatch {dispatch_id} version {version} is for incident {record.incident_id!r}, "
                f"not {incident_id!r}.",
                "incident_id",
            )
        if record.status != "DISPATCHED":
            return self._refusal(
                "DISPATCH_NOT_AUTHORIZING",
                f"Dispatch {dispatch_id} version {version} is {record.status}; only a current DISPATCHED "
                "dispatch authorizes a new assignment.",
                "dispatch_version",
            )
        if self._fire_is_out(self.config, incident_id):
            return self._refusal(
                "INCIDENT_OUT",
                f"Incident {incident_id} is declared OUT; record a new fire status before assigning more units.",
                "incident_id",
            )

        candidate = self.config.model_copy(deep=True)
        assignment_id = self._allocate_assignment_id(candidate)
        candidate.assignments[assignment_id] = IncidentAssignment(
            assignment_id=assignment_id,
            incident_id=incident_id,
            unit_id=unit_id,
            dispatch_id=dispatch_id,
            dispatch_version=version,
            assigned_at=candidate.current_time,
            status="ASSIGNED",
            released_at=None,
        )
        candidate.apparatus_units[unit_id].availability_status = "ASSIGNED"
        response = self._assignment_payload(candidate.assignments[assignment_id])
        self.config = self._install(candidate)
        return response

    def _dispatch_current_version(self, dispatch_id: str) -> Optional[int]:
        if self._is_retired(self.config, "DISPATCH", dispatch_id):
            return None
        rows = self._dispatch_rows(self.config, dispatch_id)
        return rows[-1].dispatch_version if rows else None

    @tool
    def update_apparatus_assignment(
        self,
        assignment_id: str,
        status: Literal["EN_ROUTE", "ON_SCENE", "RELEASED"],
    ) -> dict:
        """Advance or release a GNFD apparatus assignment.

        Allowed transitions are ASSIGNED to EN_ROUTE, EN_ROUTE to ON_SCENE, and any
        non-RELEASED status to RELEASED. EN_ROUTE and ON_SCENE are refused while the
        assignment's dispatch is currently CANCELLED, where only RELEASED is allowed.
        RELEASED stamps released_at with current_time and returns the unit to AVAILABLE.
        A released assignment or an invalid transition is refused with no state change.

        Args:
            assignment_id: Assignment ID from assign_apparatus or list_apparatus_assignments.
            status: One of EN_ROUTE, ON_SCENE, RELEASED.

        Returns:
            The assignment with assignment_id, incident_id, unit_id, dispatch_id,
            dispatch_version, assigned_at, status and released_at.
        """
        if not isinstance(assignment_id, str):
            return self._refusal("INVALID_ARGUMENT", "assignment_id must be a string.", "assignment_id")
        if status not in ("EN_ROUTE", "ON_SCENE", "RELEASED"):
            return self._refusal(
                "INVALID_ARGUMENT",
                f"status must be one of {list(ASSIGNMENT_STATUSES)}; received {status!r}.",
                "status",
            )
        assignment = self.config.assignments.get(assignment_id)
        if assignment is None:
            return self._refusal(
                "ASSIGNMENT_NOT_FOUND",
                f"Assignment {assignment_id!r} is not stored; use an assignment_id from list_apparatus_assignments.",
                "assignment_id",
            )
        if assignment.status == "RELEASED":
            return self._refusal(
                "ALREADY_RELEASED",
                f"Assignment {assignment_id} was already released at {assignment.released_at}; "
                "assign the unit again for further work.",
                "assignment_id",
            )
        if status == "EN_ROUTE" and assignment.status != "ASSIGNED":
            return self._refusal(
                "INVALID_TRANSITION",
                f"Assignment {assignment_id} is {assignment.status}; only an ASSIGNED assignment can go EN_ROUTE.",
                "status",
            )
        if status == "ON_SCENE" and assignment.status != "EN_ROUTE":
            return self._refusal(
                "INVALID_TRANSITION",
                f"Assignment {assignment_id} is {assignment.status}; only an EN_ROUTE assignment can go ON_SCENE.",
                "status",
            )
        if status in ("EN_ROUTE", "ON_SCENE"):
            current = self._resolve_current_dispatch(self.config, assignment.dispatch_id)
            if current is None or current.status == "CANCELLED":
                return self._refusal(
                    "DISPATCH_CANCELLED",
                    f"Dispatch {assignment.dispatch_id} for assignment {assignment_id} is currently "
                    f"{current.status if current is not None else 'retired'}; only RELEASED is allowed.",
                    "status",
                )

        candidate = self.config.model_copy(deep=True)
        updated = candidate.assignments[assignment_id]
        updated.status = status
        if status == "RELEASED":
            updated.released_at = candidate.current_time
            if not self._unit_has_active_assignment(candidate, updated.unit_id):
                unit = candidate.apparatus_units.get(updated.unit_id)
                if unit is not None:
                    unit.availability_status = "AVAILABLE"
        response = self._assignment_payload(updated)
        self.config = self._install(candidate)
        return response

    @tool
    def list_apparatus_assignments(
        self,
        incident_id: Optional[str] = None,
        unit_id: Optional[str] = None,
        status: Optional[Literal["ASSIGNED", "EN_ROUTE", "ON_SCENE", "RELEASED"]] = None,
        dispatch_id: Optional[str] = None,
    ) -> dict:
        """List local apparatus assignments with their authorizing dispatch version.

        Filters combine with AND; results are ordered by assigned_at descending, then
        assignment_id ascending. RELEASED assignments stay readable; make no state change.

        Args:
            incident_id: Optional incident ID filter.
            unit_id: Optional ApparatusUnit ID filter.
            status: Optional filter: ASSIGNED, EN_ROUTE, ON_SCENE or RELEASED.
            dispatch_id: Optional authorizing dispatch ID filter.

        Returns:
            {"assignments": [...]} with assignment_id, incident_id, unit_id, dispatch_id,
            dispatch_version, assigned_at, status and released_at.
        """
        if incident_id is not None and not isinstance(incident_id, str):
            return self._refusal("INVALID_ARGUMENT", "incident_id must be a string.", "incident_id")
        if unit_id is not None and not isinstance(unit_id, str):
            return self._refusal("INVALID_ARGUMENT", "unit_id must be a string.", "unit_id")
        if dispatch_id is not None and not isinstance(dispatch_id, str):
            return self._refusal("INVALID_ARGUMENT", "dispatch_id must be a string.", "dispatch_id")
        if status is not None and status not in ASSIGNMENT_STATUSES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"status must be one of {list(ASSIGNMENT_STATUSES)}; received {status!r}.",
                "status",
            )
        rows = []
        for row in self.config.assignments.values():
            if incident_id is not None and row.incident_id != incident_id:
                continue
            if unit_id is not None and row.unit_id != unit_id:
                continue
            if status is not None and row.status != status:
                continue
            if dispatch_id is not None and row.dispatch_id != dispatch_id:
                continue
            rows.append(row)
        rows.sort(key=lambda row: (-_instant_ts(row.assigned_at), row.assignment_id))
        return {"assignments": [self._assignment_payload(row) for row in rows]}

    # ------------------------------------------------------------------
    # Handoff: emit resource request wire to GraniteEOC
    # ------------------------------------------------------------------
    @tool
    def export_resource_request(
        self,
        resource_request_id: str,
        incident_id: str,
        resource_type: Literal[
            "WILDLAND_ENGINE",
            "STRUCTURE_ENGINE",
            "WATER_TENDER",
            "DOZER",
            "CREW",
            "MEDICAL_UNIT",
            "OTHER",
        ],
        quantity: int,
        needed_by: str,
        operational_period: str,
        status: Literal["OPEN", "WITHDRAWN", "CANCELLED"],
        supersedes_resource_request_id: Optional[str] = None,
        supersedes_version: Optional[int] = None,
    ) -> dict:
        """Export a GraniteEOC resource request wire as a new request, correction, or reissue.

        A new ID (null supersedes fields) starts at request_version 1 with status OPEN.
        An existing ID with null supersedes fields creates the next request_version, keeping
        incident_id and resource_type fixed; WITHDRAWN and CANCELLED are final for that ID.
        A new ID naming a predecessor retires it and starts at request_version 1. Every
        OPEN export requires a current non-cancelled GNFD dispatch for the incident and no
        fire status OUT; FILLED is never emitted. Refusals write nothing.

        Args:
            resource_request_id: Business ID; a new unused ID for a new request or reissue.
            incident_id: Incident the request supports, from a current dispatch.
            resource_type: One of WILDLAND_ENGINE, STRUCTURE_ENGINE, WATER_TENDER, DOZER, CREW, MEDICAL_UNIT, OTHER.
            quantity: Integer count of typed resources, at least 1.
            needed_by: Planned ISO 8601 UTC instant, stored exactly; past or future is not refused by time alone.
            operational_period: America/Denver 'YYYY-MM-DD DAY' or 'YYYY-MM-DD NIGHT'; not derived from needed_by.
            status: One of OPEN, WITHDRAWN, CANCELLED.
            supersedes_resource_request_id: Prior ID retired by this reissue, or null.
            supersedes_version: Prior request_version retired by this reissue, or null.

        Returns:
            Exactly the 11 wire keys of the exported version, including request_version and
            status, which GraniteEOC cites as source_resource_request_version.
        """
        for field_name, value in (
            ("resource_request_id", resource_request_id),
            ("incident_id", incident_id),
        ):
            if not isinstance(value, str):
                return self._refusal(
                    "INVALID_ARGUMENT", f"{field_name} must be a string; received {value!r}.", field_name
                )

        try:
            amount = _check_int(quantity, "quantity", minimum=1)
            needed = _parse_instant(needed_by, "needed_by")
            period = _check_operational_period(operational_period)
            if supersedes_resource_request_id is not None and not isinstance(
                supersedes_resource_request_id, str
            ):
                raise _InputError(
                    "supersedes_resource_request_id",
                    "supersedes_resource_request_id must be a resource request ID string or null; "
                    f"received {supersedes_resource_request_id!r}.",
                )
            sup_version = (
                _check_int(supersedes_version, "supersedes_version", minimum=1)
                if supersedes_version is not None
                else None
            )
        except _InputError as exc:
            return self._refusal(exc.code, str(exc), exc.field)
        del needed

        if resource_type not in RESOURCE_TYPES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"resource_type must be one of {list(RESOURCE_TYPES)}; received {resource_type!r}.",
                "resource_type",
            )
        if status not in PRODUCED_REQUEST_STATUSES:
            return self._refusal(
                "STATUS_NOT_PRODUCED",
                f"status {status!r} is not produced by GraniteFire because no GraniteEOC fill handoff exists; "
                f"export one of {list(PRODUCED_REQUEST_STATUSES)}.",
                "status",
            )
        if (supersedes_resource_request_id is None) != (sup_version is None):
            return self._refusal(
                "INCOMPLETE_SUPERSEDES",
                "Provide both supersedes_resource_request_id and supersedes_version for a reissue, or null for both.",
                "supersedes_resource_request_id",
            )

        existing = self._request_rows(self.config, resource_request_id)
        candidate = self.config.model_copy(deep=True)
        new_version: int
        supersedes_id: Optional[str] = None
        supersedes_ver: Optional[int] = None

        if supersedes_resource_request_id is None:
            if not existing:
                if status != "OPEN":
                    return self._refusal(
                        "STATUS_NOT_PRODUCED",
                        f"A new resource request must be exported as OPEN; received {status!r}. "
                        "WITHDRAWN and CANCELLED only apply to an existing request.",
                        "status",
                    )
                new_version = 1
            else:
                if self._is_retired(self.config, "RESOURCE_REQUEST", resource_request_id):
                    return self._refusal(
                        "REQUEST_RETIRED",
                        f"Resource request {resource_request_id} is retired by a later reissue; "
                        "export against the current replacement ID.",
                        "resource_request_id",
                    )
                highest = existing[-1]
                if highest.status in ("WITHDRAWN", "CANCELLED"):
                    return self._refusal(
                        "REQUEST_TERMINAL",
                        f"Resource request {resource_request_id} version {highest.request_version} is "
                        f"{highest.status}, which is terminal for that ID; a renewed need requires a new "
                        "resource_request_id.",
                        "resource_request_id",
                    )
                if highest.incident_id != incident_id:
                    return self._refusal(
                        "IDENTITY_FIELD_CHANGED",
                        f"Resource request {resource_request_id} is fixed to incident_id {highest.incident_id!r}; "
                        f"a change to {incident_id!r} is a retire-and-reissue under a new ID at version 1.",
                        "incident_id",
                    )
                if highest.resource_type != resource_type:
                    return self._refusal(
                        "IDENTITY_FIELD_CHANGED",
                        f"Resource request {resource_request_id} is fixed to resource_type "
                        f"{highest.resource_type!r}; a change to {resource_type!r} is a retire-and-reissue "
                        "under a new ID at version 1.",
                        "resource_type",
                    )
                new_version = highest.request_version + 1
        else:
            if existing:
                return self._refusal(
                    "REISSUE_REQUIRES_NEW_ID",
                    f"Resource request {resource_request_id} already holds versions; a reissue must use a new "
                    "resource_request_id at request_version 1.",
                    "resource_request_id",
                )
            if status != "OPEN":
                return self._refusal(
                    "STATUS_NOT_PRODUCED",
                    f"A reissue must be exported as OPEN; received {status!r}.",
                    "status",
                )
            predecessor = self._current_request(self.config, supersedes_resource_request_id)
            if predecessor is None:
                rows = self._request_rows(self.config, supersedes_resource_request_id)
                if not rows:
                    return self._refusal(
                        "PREDECESSOR_NOT_FOUND",
                        f"Predecessor {supersedes_resource_request_id} is not stored; export the predecessor "
                        "or cite the current version you hold.",
                        "supersedes_resource_request_id",
                    )
                return self._refusal(
                    "PREDECESSOR_RETIRED",
                    f"Predecessor {supersedes_resource_request_id} is already retired; a reissue may only "
                    "name the current predecessor.",
                    "supersedes_resource_request_id",
                )
            if predecessor.request_version != sup_version:
                return self._refusal(
                    "PREDECESSOR_VERSION_MISMATCH",
                    f"Predecessor {supersedes_resource_request_id} current version is "
                    f"{predecessor.request_version}, not {sup_version}.",
                    "supersedes_version",
                )
            if predecessor.status in ("WITHDRAWN", "CANCELLED"):
                return self._refusal(
                    "REQUEST_TERMINAL",
                    f"Predecessor {supersedes_resource_request_id} version {predecessor.request_version} is "
                    f"{predecessor.status}, which is terminal; a renewed need requires a new ID with null "
                    "supersedes fields.",
                    "supersedes_resource_request_id",
                )
            if predecessor.incident_id == incident_id and predecessor.resource_type == resource_type:
                return self._refusal(
                    "IDENTITY_FIELD_CHANGED",
                    f"Reissue {resource_request_id} must change incident_id or resource_type from predecessor "
                    f"{supersedes_resource_request_id}; use a same-ID correction for quantity, needed_by, "
                    "operational_period or status.",
                    "resource_request_id",
                )
            new_version = 1
            supersedes_id = supersedes_resource_request_id
            supersedes_ver = sup_version

        if status == "OPEN":
            authorizing = self._authorizing_dispatch(self.config, incident_id)
            if authorizing is None:
                return self._refusal(
                    "NO_AUTHORIZING_DISPATCH",
                    f"No current non-cancelled GNFD dispatch exists for incident {incident_id}; import the "
                    "Granite911 dispatch before exporting an OPEN request.",
                    "incident_id",
                )
            if self._fire_is_out(self.config, incident_id):
                return self._refusal(
                    "INCIDENT_OUT",
                    f"Incident {incident_id} is declared OUT; a new OPEN request cannot be exported until a "
                    "later fire status clears it.",
                    "incident_id",
                )

        key = _request_key(resource_request_id, new_version)
        candidate.resource_requests[key] = ResourceRequest(
            resource_request_id=resource_request_id,
            request_version=new_version,
            supersedes_resource_request_id=supersedes_id,
            supersedes_version=supersedes_ver,
            incident_id=incident_id,
            requesting_agency_id=OWN_AGENCY_ID,
            resource_type=resource_type,
            quantity=amount,
            needed_by=needed_by,
            operational_period=period,
            status=status,
            exported_at=candidate.current_time,
            is_current=True,
        )
        if supersedes_id is not None and supersedes_ver is not None:
            candidate.retirement_links[f"RESOURCE_REQUEST::{supersedes_id}"] = RetirementLink(
                object_type="RESOURCE_REQUEST",
                retired_id=supersedes_id,
                retired_version=supersedes_ver,
                replacement_id=resource_request_id,
                replacement_version=1,
                created_at=candidate.current_time,
            )
        self._recompute_request_flags(candidate)
        stored = candidate.resource_requests[key]
        response = {
            "resource_request_id": stored.resource_request_id,
            "request_version": stored.request_version,
            "supersedes_resource_request_id": stored.supersedes_resource_request_id,
            "supersedes_version": stored.supersedes_version,
            "incident_id": stored.incident_id,
            "requesting_agency_id": stored.requesting_agency_id,
            "resource_type": stored.resource_type,
            "quantity": stored.quantity,
            "needed_by": stored.needed_by,
            "operational_period": stored.operational_period,
            "status": stored.status,
        }
        self.config = self._install(candidate)
        return response

    @tool
    def list_resource_requests(
        self,
        resource_request_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        resource_type: Optional[
            Literal[
                "WILDLAND_ENGINE",
                "STRUCTURE_ENGINE",
                "WATER_TENDER",
                "DOZER",
                "CREW",
                "MEDICAL_UNIT",
                "OTHER",
            ]
        ] = None,
        status: Optional[Literal["OPEN", "FILLED", "WITHDRAWN", "CANCELLED"]] = None,
        request_version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """List every exported resource request version with currentness.

        Filters combine with AND; ordering is exported_at descending, then
        resource_request_id ascending, then request_version descending. Superseded,
        withdrawn and cancelled versions stay readable so a peer citing
        source_resource_request_version can be audited; make no state change.

        Args:
            resource_request_id: Optional exact resource request business ID filter.
            incident_id: Optional incident ID filter.
            resource_type: Optional filter on the shared resource_type enum.
            status: Optional filter: OPEN, FILLED, WITHDRAWN or CANCELLED.
            request_version: Optional exact request_version filter.
            current_only: When true, return only the highest non-retired version per request ID.

        Returns:
            {"resource_requests": [...]} with every wire key plus exported_at and is_current.
        """
        if resource_request_id is not None and not isinstance(resource_request_id, str):
            return self._refusal(
                "INVALID_ARGUMENT", "resource_request_id must be a string.", "resource_request_id"
            )
        if incident_id is not None and not isinstance(incident_id, str):
            return self._refusal("INVALID_ARGUMENT", "incident_id must be a string.", "incident_id")
        if resource_type is not None and resource_type not in RESOURCE_TYPES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"resource_type must be one of {list(RESOURCE_TYPES)}; received {resource_type!r}.",
                "resource_type",
            )
        if status is not None and status not in REQUEST_STATUSES:
            return self._refusal(
                "INVALID_ARGUMENT",
                f"status must be one of {list(REQUEST_STATUSES)}; received {status!r}.",
                "status",
            )
        if request_version is not None:
            if isinstance(request_version, bool) or not isinstance(request_version, int):
                return self._refusal(
                    "INVALID_ARGUMENT", "request_version must be an integer.", "request_version"
                )
        if not isinstance(current_only, bool):
            return self._refusal("INVALID_ARGUMENT", "current_only must be a boolean.", "current_only")

        rows = []
        for row in self.config.resource_requests.values():
            if resource_request_id is not None and row.resource_request_id != resource_request_id:
                continue
            if incident_id is not None and row.incident_id != incident_id:
                continue
            if resource_type is not None and row.resource_type != resource_type:
                continue
            if status is not None and row.status != status:
                continue
            if request_version is not None and row.request_version != request_version:
                continue
            is_current = self._request_is_current(self.config, row)
            if current_only and not is_current:
                continue
            rows.append((row, is_current))
        rows.sort(
            key=lambda item: (
                -_instant_ts(item[0].exported_at),
                item[0].resource_request_id,
                -item[0].request_version,
            )
        )
        return {"resource_requests": [self._request_payload(row, is_current) for row, is_current in rows]}


DATABASE_SCHEMA = [
    AgencyReference,
    ApparatusUnit,
    DispatchRequest,
    FireIncident,
    IncidentAssignment,
    ResourceRequest,
    RetirementLink,
    GraniteFireState,
]

TOOL_CLASS = GraniteFire
