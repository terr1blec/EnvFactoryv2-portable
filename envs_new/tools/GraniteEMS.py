"""GraniteEMS — Granite Ambulance Service operations workspace for Granite County, Montana.

Receives Granite911 dispatch request wires addressed to GCEMS, records local unit
response milestones, and exports versioned pre-arrival notifications to
Granite Regional Medical Center through the declared GraniteHospital handoff.
"""

import math
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed vocabularies (wire and local)
# ---------------------------------------------------------------------------

DISPATCH_STATUSES = ("DISPATCHED", "CANCELLED", "CLOSED")
INCIDENT_TYPES = (
    "WILDLAND_FIRE",
    "STRUCTURE_FIRE",
    "MEDICAL",
    "MEDICAL_STANDBY",
    "HAZMAT",
    "OTHER",
)
PRIORITIES = ("IMMEDIATE", "PRIORITY", "ROUTINE")
ACUITIES = ("RED", "YELLOW", "GREEN")
PREARRIVAL_STATUSES = ("EN_ROUTE", "ARRIVED", "CANCELLED", "RETIRED")
RESPONSE_STATES = (
    "ASSIGNED",
    "EN_ROUTE",
    "ON_SCENE",
    "TRANSPORTING",
    "AT_DESTINATION",
    "CANCELLED",
    "VOIDED",
)
EVENT_ORDER = ("ASSIGNED", "EN_ROUTE", "ON_SCENE", "LEFT_SCENE", "AT_DESTINATION")
ACTIVE_RESPONSE_STATES = ("ASSIGNED", "EN_ROUTE", "ON_SCENE", "TRANSPORTING")
TERMINAL_RESPONSE_STATES = ("CANCELLED", "VOIDED", "AT_DESTINATION")
STATE_INDEX = {
    "ASSIGNED": 0,
    "EN_ROUTE": 1,
    "ON_SCENE": 2,
    "TRANSPORTING": 3,
    "AT_DESTINATION": 4,
}
MILESTONE_FIELDS = {
    "ASSIGNED": "unit_notified_at",
    "EN_ROUTE": "en_route_at",
    "ON_SCENE": "on_scene_at",
    "LEFT_SCENE": "left_scene_at",
    "AT_DESTINATION": "destination_at",
}

# Sentinel distinguishing an omitted nullable argument from an explicit null.
ETA_OMITTED = "__eta_omitted__"

DispatchStatus = Literal["DISPATCHED", "CANCELLED", "CLOSED"]
IncidentType = Literal[
    "WILDLAND_FIRE", "STRUCTURE_FIRE", "MEDICAL", "MEDICAL_STANDBY", "HAZMAT", "OTHER"
]
Priority = Literal["IMMEDIATE", "PRIORITY", "ROUTINE"]
Acuity = Literal["RED", "YELLOW", "GREEN"]
PrearrivalStatus = Literal["EN_ROUTE", "ARRIVED", "CANCELLED", "RETIRED"]
ResponseState = Literal[
    "ASSIGNED",
    "EN_ROUTE",
    "ON_SCENE",
    "TRANSPORTING",
    "AT_DESTINATION",
    "CANCELLED",
    "VOIDED",
]
ResponseEventType = Literal[
    "ASSIGNED", "EN_ROUTE", "ON_SCENE", "LEFT_SCENE", "AT_DESTINATION"
]


# ---------------------------------------------------------------------------
# Refusal / argument helpers
# ---------------------------------------------------------------------------


class ToolRefusal(Exception):
    """A controlled refusal that is returned as the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"error": error}


def _refuse(code: str, message: str, field: Optional[str] = None) -> None:
    raise ToolRefusal(code, message, field)


def _check_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        _refuse("invalid_argument", f"{field} must be a string; got {value!r}.", field)
    if value.strip() == "":
        _refuse("invalid_argument", f"{field} must be a non-empty string.", field)
    return value


def _check_enum(value: object, field: str, allowed: tuple) -> str:
    text = _check_str(value, field)
    if text not in allowed:
        options = ", ".join(allowed)
        _refuse("invalid_argument", f"{field} must be one of {options}; got {text!r}.", field)
    return text


def _check_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse("invalid_argument", f"{field} must be an integer; got {value!r}.", field)
    if minimum is not None and value < minimum:
        _refuse("invalid_argument", f"{field} must be >= {minimum}; got {value}.", field)
    return value


def _check_float(
    value: object,
    field: str,
    minimum: Optional[float] = None,
    maximum: Optional[float] = None,
) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        _refuse("invalid_argument", f"{field} must be a number; got {value!r}.", field)
    number = float(value)
    if not math.isfinite(number):
        _refuse("invalid_argument", f"{field} must be a finite number; got {value!r}.", field)
    if minimum is not None and number < minimum:
        _refuse("invalid_argument", f"{field} must be >= {minimum}; got {number}.", field)
    if maximum is not None and number > maximum:
        _refuse("invalid_argument", f"{field} must be <= {maximum}; got {number}.", field)
    return number


def _parse_timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or value.strip() == "":
        _refuse(
            "invalid_argument",
            f"{field} must be an ISO 8601 UTC timestamp string; got {value!r}.",
            field,
        )
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        _refuse(
            "invalid_argument",
            f"{field} must be an ISO 8601 timestamp such as 2026-07-20T14:07:00Z; got {value!r}.",
            field,
        )
    if parsed.tzinfo is None:
        _refuse(
            "invalid_argument",
            f"{field} must include a UTC offset such as Z; got {value!r}.",
            field,
        )
    if parsed.microsecond != 0:
        _refuse(
            "invalid_argument",
            f"{field} must use whole-second precision with no fractional seconds; "
            f"got {value!r}.",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _canonical_timestamp(value: object, field: str) -> str:
    """Return canonical whole-second UTC text with a trailing Z for a timestamp."""
    return _parse_timestamp(value, field).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class TransportUnit(BaseModel):
    unit_id: str = Field(
        default="",
        description="Granite Ambulance Service transport unit identifier, for example MEDIC-12.",
    )
    active: bool = Field(
        default=True,
        description="Whether the unit may be assigned to a unit response and named on a pre-arrival wire.",
    )


class Facility(BaseModel):
    facility_id: str = Field(
        default="GRMC",
        description="Destination facility identifier; GRMC is Granite Regional Medical Center.",
    )
    name: str = Field(
        default="Granite Regional Medical Center",
        description="Human-readable facility name.",
    )


class ReceivedDispatchRequest(BaseModel):
    """Immutable receipt of one Granite911 dispatch request wire version."""

    dispatch_id: str = Field(
        default="",
        description="Granite911 dispatch business identity.",
    )
    dispatch_version: int = Field(
        default=1,
        ge=1,
        description="Integer version starting at 1; the highest version under a dispatch_id is current.",
    )
    supersedes_dispatch_id: Optional[str] = Field(
        default=None,
        description="Prior dispatch_id named by a reissue at version 1; null for an initial wire or a same-ID correction.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Prior dispatch_version named by a reissue; null otherwise.",
    )
    incident_id: str = Field(
        default="",
        description="Granite911 incident business identity; fixed under dispatch_id.",
    )
    agency_id: Literal["GCEMS"] = Field(
        default="GCEMS",
        description="Receiving agency; only GCEMS dispatch requests are accepted.",
    )
    incident_type: IncidentType = Field(
        default="OTHER",
        description="WILDLAND_FIRE, STRUCTURE_FIRE, MEDICAL, MEDICAL_STANDBY, HAZMAT or OTHER; fixed under dispatch_id.",
    )
    priority: Priority = Field(
        default="ROUTINE",
        description="IMMEDIATE, PRIORITY or ROUTINE; may change by same-ID correction and is not patient acuity.",
    )
    location: str = Field(
        default="",
        description="Dispatch location text; fixed under dispatch_id.",
    )
    latitude: float = Field(
        default=0.0,
        ge=-90.0,
        le=90.0,
        description="WGS84 latitude in decimal degrees.",
    )
    longitude: float = Field(
        default=0.0,
        ge=-180.0,
        le=180.0,
        description="WGS84 longitude in decimal degrees.",
    )
    reported_at: str = Field(
        default="",
        description="ISO 8601 UTC actual report timestamp; fixed under dispatch_id.",
    )
    units_requested: int = Field(
        default=1,
        ge=0,
        description="Non-negative requested unit count; caps active unit responses.",
    )
    status: DispatchStatus = Field(
        default="DISPATCHED",
        description="DISPATCHED, CANCELLED or CLOSED; only a current DISPATCHED version authorizes response.",
    )
    received_at: str = Field(
        default="",
        description="Local receipt timestamp (current_time when imported); not part of the wire.",
    )


class UnitResponse(BaseModel):
    """Local GraniteEMS response evidence for one dispatch and transport unit."""

    response_id: str = Field(
        default="",
        description="Local identifier allocated by record_unit_response; not a wire value.",
    )
    dispatch_id: str = Field(
        default="",
        description="Authorizing dispatch_id.",
    )
    dispatch_version_at_assignment: int = Field(
        default=1,
        ge=1,
        description="Dispatch version current when the response was opened; local audit.",
    )
    incident_id: str = Field(
        default="",
        description="Incident copied from the authorizing dispatch; used on the pre-arrival wire.",
    )
    transport_unit_id: str = Field(
        default="",
        description="Active transport unit; used on the pre-arrival wire.",
    )
    patient_reference: Optional[str] = Field(
        default=None,
        description="Opaque hospital-local pseudonym; null before patient contact, required before export.",
    )
    acuity: Optional[Acuity] = Field(
        default=None,
        description="Initial patient acuity RED, YELLOW or GREEN; required before export.",
    )
    eta_minutes: Optional[int] = Field(
        default=None,
        ge=0,
        description="Integer minutes or null when unknown; never derived from arrival_time.",
    )
    arrival_time: Optional[str] = Field(
        default=None,
        description="ISO 8601 UTC clock-time value copied to the wire; required before export.",
    )
    destination_facility_id: Literal["GRMC"] = Field(
        default="GRMC",
        description="Local destination facility; not a wire field.",
    )
    unit_notified_at: Optional[str] = Field(
        default=None,
        description="Time the unit was notified or assigned.",
    )
    en_route_at: Optional[str] = Field(
        default=None,
        description="Time the unit started moving.",
    )
    on_scene_at: Optional[str] = Field(
        default=None,
        description="Time the unit stopped at scene.",
    )
    left_scene_at: Optional[str] = Field(
        default=None,
        description="Time the unit left scene.",
    )
    destination_at: Optional[str] = Field(
        default=None,
        description="Physical arrival at the destination facility; local proof of hospital custody.",
    )
    response_state: ResponseState = Field(
        default="ASSIGNED",
        description="ASSIGNED, EN_ROUTE, ON_SCENE, TRANSPORTING, AT_DESTINATION, CANCELLED or VOIDED.",
    )


def _state_from_milestones(record: UnitResponse) -> str:
    """Recompute a response state from its latest recorded milestone."""
    state = "ASSIGNED"
    if record.en_route_at is not None:
        state = "EN_ROUTE"
    if record.on_scene_at is not None:
        state = "ON_SCENE"
    if record.left_scene_at is not None:
        state = "TRANSPORTING"
    if record.destination_at is not None:
        state = "AT_DESTINATION"
    return state


class PrearrivalNotification(BaseModel):
    """One sent version of the GraniteEMS -> GraniteHospital pre-arrival wire."""

    prearrival_id: str = Field(
        default="",
        description="Pre-arrival business identity; the highest notification_version under it is current.",
    )
    notification_version: int = Field(
        default=1,
        ge=1,
        description="Integer version starting at 1; same-ID corrections increment it by one.",
    )
    supersedes_prearrival_id: Optional[str] = Field(
        default=None,
        description="Prior prearrival_id named by a reissue at version 1; null for an initial wire or a same-ID version.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        ge=1,
        description="Prior notification_version named by a reissue; null otherwise.",
    )
    incident_id: str = Field(
        default="",
        description="Incident identity; fixed under prearrival_id.",
    )
    patient_reference: str = Field(
        default="",
        description="Opaque hospital-local pseudonym; fixed under prearrival_id.",
    )
    transport_unit_id: str = Field(
        default="",
        description="Transport unit identifier; fixed under prearrival_id.",
    )
    acuity: Acuity = Field(
        default="GREEN",
        description="RED, YELLOW or GREEN; may change by same-ID correction.",
    )
    eta_minutes: Optional[int] = Field(
        default=None,
        ge=0,
        description="Integer minutes or null when unknown; may change by same-ID correction.",
    )
    arrival_time: str = Field(
        default="",
        description="ISO 8601 UTC clock-time value; fixed under prearrival_id.",
    )
    status: PrearrivalStatus = Field(
        default="EN_ROUTE",
        description="EN_ROUTE initial, ARRIVED after physical arrival, or terminal CANCELLED or RETIRED.",
    )
    source_response_id: str = Field(
        default="",
        description="Local UnitResponse linkage preventing a second initial export; not part of the wire.",
    )
    sent_at: str = Field(
        default="",
        description="Local send timestamp (current_time when exported); not part of the wire.",
    )


def _default_transport_units() -> Dict[str, TransportUnit]:
    return {
        "MEDIC-12": TransportUnit(unit_id="MEDIC-12", active=True),
        "MEDIC-7": TransportUnit(unit_id="MEDIC-7", active=True),
        "MEDIC-3": TransportUnit(unit_id="MEDIC-3", active=True),
    }


def _default_facilities() -> Dict[str, Facility]:
    return {
        "GRMC": Facility(
            facility_id="GRMC", name="Granite Regional Medical Center"
        )
    }


class GraniteEMSState(BaseModel):
    """Complete GraniteEMS workspace state."""

    current_time: str = Field(
        default="2026-07-20T14:06:00+00:00",
        description="Runtime-owned ISO 8601 UTC clock; tools read it and never advance it.",
    )
    transport_units: Dict[str, TransportUnit] = Field(
        default_factory=_default_transport_units,
        description="Active transport-unit reference catalog keyed by unit_id.",
    )
    facilities: Dict[str, Facility] = Field(
        default_factory=_default_facilities,
        description="Destination facility reference catalog keyed by facility_id.",
    )
    dispatch_requests: Dict[str, ReceivedDispatchRequest] = Field(
        default_factory=dict,
        description="Received Granite911 dispatch wire versions keyed by '<dispatch_id>::v<version>'.",
    )
    unit_responses: Dict[str, UnitResponse] = Field(
        default_factory=dict,
        description="Local unit responses keyed by response_id.",
    )
    prearrival_notifications: Dict[str, PrearrivalNotification] = Field(
        default_factory=dict,
        description="Sent pre-arrival wire versions keyed by '<prearrival_id>::v<version>'.",
    )
    response_seq: int = Field(
        default=0,
        ge=0,
        description="Counter of the last allocated UR-2026-#### response identifier.",
    )
    prearrival_seq: int = Field(
        default=220,
        ge=0,
        description="Counter of the last allocated PA-2026-#### pre-arrival identifier.",
    )


DATABASE_SCHEMA = [
    TransportUnit,
    Facility,
    ReceivedDispatchRequest,
    UnitResponse,
    PrearrivalNotification,
    GraniteEMSState,
]


# ---------------------------------------------------------------------------
# Authoring policy and domain validation hook
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/transport_units",
        "/facilities",
        "/dispatch_requests",
        "/unit_responses",
        "/prearrival_notifications",
    ],
    "advance": [
        "/dispatch_requests",
        "/prearrival_notifications",
    ],
    "protected": [
        "/current_time",
        "/response_seq",
        "/prearrival_seq",
        "/transport_units/*/unit_id",
        "/facilities/*/facility_id",
        "/dispatch_requests/*/dispatch_id",
        "/unit_responses/*/response_id",
        "/prearrival_notifications/*/prearrival_id",
    ],
    "collections": {
        "/transport_units": {"key": "unit_id"},
        "/facilities": {"key": "facility_id"},
        "/unit_responses": {
            "key": "response_id",
            "counter": "/response_seq",
            "counter_prefix": "UR-2026-",
            "counter_base": 10,
            "counter_offset": 0,
        },
    },
}

_DISPATCH_FIXED_FIELDS = ("incident_id", "agency_id", "location", "incident_type")
_TIMESTAMP_FIXED_FIELDS = ("reported_at", "arrival_time")


def _authoring_comparable(field: str, value: object) -> object:
    """Compare fixed timestamp fields by instant; other fields verbatim."""
    if field in _TIMESTAMP_FIXED_FIELDS and isinstance(value, str):
        try:
            return _parse_timestamp(value, field)
        except ToolRefusal:
            return value
    return value
_PREARRIVAL_FIXED_FIELDS = (
    "incident_id",
    "patient_reference",
    "transport_unit_id",
    "arrival_time",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state without mutating it."""

    dispatches = after.get("dispatch_requests") or {}
    responses = after.get("unit_responses") or {}
    prearrivals = after.get("prearrival_notifications") or {}
    units = after.get("transport_units") or {}
    facilities = after.get("facilities") or {}

    versions_by_dispatch: Dict[str, List[dict]] = {}
    for row in dispatches.values():
        did = row.get("dispatch_id")
        ver = row.get("dispatch_version")
        if row.get("agency_id") != "GCEMS":
            raise ValueError(
                f"dispatch request {did} version {ver}: agency_id "
                f"{row.get('agency_id')!r} is out of scope; only 'GCEMS' dispatch requests are accepted"
            )
        supersedes_id = row.get("supersedes_dispatch_id")
        supersedes_version = row.get("supersedes_version")
        if (supersedes_id is None) != (supersedes_version is None):
            raise ValueError(
                f"dispatch request {did} version {ver}: supersedes_dispatch_id and "
                f"supersedes_version must both be set or both be null; accepted values are "
                f"(id, version) for a reissue or (null, null) otherwise"
            )
        if supersedes_id is not None and ver != 1:
            raise ValueError(
                f"dispatch request {did} version {ver}: a reissue must be dispatch_version 1; "
                f"got {ver}"
            )
        versions_by_dispatch.setdefault(did, []).append(row)

    for did, rows in versions_by_dispatch.items():
        rows = sorted(rows, key=lambda r: r.get("dispatch_version"))
        base = rows[0]
        for row in rows[1:]:
            for field in _DISPATCH_FIXED_FIELDS + ("reported_at",):
                if _authoring_comparable(field, row.get(field)) != _authoring_comparable(
                    field, base.get(field)
                ):
                    raise ValueError(
                        f"dispatch request {did} version {row.get('dispatch_version')}: fixed "
                        f"field {field} is {row.get(field)!r} but version "
                        f"{base.get('dispatch_version')} has {base.get(field)!r}; reissue under "
                        f"a new dispatch_id instead"
                    )

    for did, rows in versions_by_dispatch.items():
        for row in rows:
            supersedes_id = row.get("supersedes_dispatch_id")
            if supersedes_id is None:
                continue
            predecessors = versions_by_dispatch.get(supersedes_id)
            if not predecessors:
                raise ValueError(
                    f"dispatch request {did}: supersedes_dispatch_id {supersedes_id} is not "
                    f"held; import it through the Granite911 dispatch handoff first"
                )
            highest = max(p.get("dispatch_version") for p in predecessors)
            if row.get("supersedes_version") != highest:
                raise ValueError(
                    f"dispatch request {did}: supersedes_version "
                    f"{row.get('supersedes_version')!r} does not match the highest held version "
                    f"{highest} of {supersedes_id}"
                )
            other_reissues = [
                r.get("dispatch_id")
                for r in dispatches.values()
                if r.get("supersedes_dispatch_id") == supersedes_id
                and r.get("dispatch_id") != did
            ]
            if other_reissues:
                raise ValueError(
                    f"dispatch request {did}: predecessor {supersedes_id} is already replaced by "
                    f"{sorted(other_reissues)[0]}"
                )

    for rid, row in responses.items():
        did = row.get("dispatch_id")
        versions = versions_by_dispatch.get(did)
        if not versions:
            raise ValueError(
                f"unit response {rid}: dispatch_id {did!r} is not held in dispatch_requests; "
                f"import the dispatch through the Granite911 handoff first"
            )
        unit_id = row.get("transport_unit_id")
        if unit_id not in units:
            raise ValueError(
                f"unit response {rid}: transport_unit_id {unit_id!r} is not in the transport-unit "
                f"catalog; accepted units are {sorted(units)}"
            )
        incidents = {v.get("incident_id") for v in versions}
        if row.get("incident_id") not in incidents:
            raise ValueError(
                f"unit response {rid}: incident_id {row.get('incident_id')!r} does not match "
                f"dispatch {did}; accepted values are {sorted(incidents)}"
            )
        held_versions = {v.get("dispatch_version") for v in versions}
        if row.get("dispatch_version_at_assignment") not in held_versions:
            raise ValueError(
                f"unit response {rid}: dispatch_version_at_assignment "
                f"{row.get('dispatch_version_at_assignment')!r} is not a held version of {did}; "
                f"accepted values are {sorted(held_versions)}"
            )
        facility_id = row.get("destination_facility_id")
        if facility_id not in facilities:
            raise ValueError(
                f"unit response {rid}: destination_facility_id {facility_id!r} is not a known "
                f"facility; accepted values are {sorted(facilities)}"
            )

    versions_by_prearrival: Dict[str, List[dict]] = {}
    for row in prearrivals.values():
        pid = row.get("prearrival_id")
        ver = row.get("notification_version")
        source = row.get("source_response_id")
        if not any(
            r.get("response_id") == source for r in responses.values()
        ):
            raise ValueError(
                f"pre-arrival notification {pid} version {ver}: source_response_id {source!r} "
                f"does not match any local unit response"
            )
        supersedes_id = row.get("supersedes_prearrival_id")
        supersedes_version = row.get("supersedes_version")
        if (supersedes_id is None) != (supersedes_version is None):
            raise ValueError(
                f"pre-arrival notification {pid} version {ver}: supersedes_prearrival_id and "
                f"supersedes_version must both be set or both be null"
            )
        if supersedes_id is not None and ver != 1:
            raise ValueError(
                f"pre-arrival notification {pid} version {ver}: a reissue must be "
                f"notification_version 1; got {ver}"
            )
        versions_by_prearrival.setdefault(pid, []).append(row)

    for pid, rows in versions_by_prearrival.items():
        rows = sorted(rows, key=lambda r: r.get("notification_version"))
        base = rows[0]
        for row in rows[1:]:
            for field in _PREARRIVAL_FIXED_FIELDS:
                if _authoring_comparable(field, row.get(field)) != _authoring_comparable(
                    field, base.get(field)
                ):
                    raise ValueError(
                        f"pre-arrival notification {pid} version "
                        f"{row.get('notification_version')}: fixed field {field} is "
                        f"{row.get(field)!r} but version {base.get('notification_version')} has "
                        f"{base.get(field)!r}; retire and reissue under a new prearrival_id"
                    )

    for pid, rows in versions_by_prearrival.items():
        for row in rows:
            supersedes_id = row.get("supersedes_prearrival_id")
            if supersedes_id is None:
                continue
            predecessors = versions_by_prearrival.get(supersedes_id)
            if not predecessors:
                raise ValueError(
                    f"pre-arrival notification {pid}: supersedes_prearrival_id {supersedes_id} "
                    f"is not held"
                )
            highest = max(p.get("notification_version") for p in predecessors)
            if row.get("supersedes_version") != highest:
                raise ValueError(
                    f"pre-arrival notification {pid}: supersedes_version "
                    f"{row.get('supersedes_version')!r} does not match the highest held version "
                    f"{highest} of {supersedes_id}"
                )


# ---------------------------------------------------------------------------
# Small lookup helpers
# ---------------------------------------------------------------------------


def _response_by_id(
    responses: Dict[str, UnitResponse], response_id: str
) -> Optional[UnitResponse]:
    row = responses.get(response_id)
    if row is not None:
        return row
    for candidate in responses.values():
        if candidate.response_id == response_id:
            return candidate
    return None


class GraniteEMS:
    """Granite Ambulance Service operations workspace (Granite County, Montana)."""

    def __init__(self, config: dict) -> None:
        self.config = GraniteEMSState(**config)

    # -- clock -------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_timestamp(self.config.current_time, "current_time")

    # -- dispatch lookups --------------------------------------------------

    @staticmethod
    def _dispatch_key(dispatch_id: str, version: int) -> str:
        return f"{dispatch_id}::v{version}"

    @staticmethod
    def _prearrival_key(prearrival_id: str, version: int) -> str:
        return f"{prearrival_id}::v{version}"

    def _dispatch_versions(self, dispatch_id: str) -> List[ReceivedDispatchRequest]:
        rows = [
            r
            for r in self.config.dispatch_requests.values()
            if r.dispatch_id == dispatch_id
        ]
        return sorted(rows, key=lambda r: r.dispatch_version)

    def _dispatch_max_versions(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for row in self.config.dispatch_requests.values():
            current = out.get(row.dispatch_id)
            if current is None or row.dispatch_version > current:
                out[row.dispatch_id] = row.dispatch_version
        return out

    def _dispatch_replaced_by(self, dispatch_id: str) -> Optional[str]:
        names = sorted(
            r.dispatch_id
            for r in self.config.dispatch_requests.values()
            if r.supersedes_dispatch_id == dispatch_id
        )
        return names[0] if names else None

    def _prearrival_versions(self, prearrival_id: str) -> List[PrearrivalNotification]:
        rows = [
            p
            for p in self.config.prearrival_notifications.values()
            if p.prearrival_id == prearrival_id
        ]
        return sorted(rows, key=lambda p: p.notification_version)

    def _prearrival_max_versions(self) -> Dict[str, int]:
        out: Dict[str, int] = {}
        for row in self.config.prearrival_notifications.values():
            current = out.get(row.prearrival_id)
            if current is None or row.notification_version > current:
                out[row.prearrival_id] = row.notification_version
        return out

    def _prearrival_replaced_by(self, prearrival_id: str) -> Optional[str]:
        names = sorted(
            p.prearrival_id
            for p in self.config.prearrival_notifications.values()
            if p.supersedes_prearrival_id == prearrival_id
        )
        return names[0] if names else None

    def _active_response_count(self, dispatch_id: str) -> int:
        return sum(
            1
            for r in self.config.unit_responses.values()
            if r.dispatch_id == dispatch_id
            and r.response_state in ACTIVE_RESPONSE_STATES
        )

    def _prearrival_for_response(self, response_id: str) -> Optional[PrearrivalNotification]:
        rows = sorted(
            (
                p
                for p in self.config.prearrival_notifications.values()
                if p.source_response_id == response_id
            ),
            key=lambda p: (p.prearrival_id, p.notification_version),
        )
        return rows[0] if rows else None

    # -- identifiers -------------------------------------------------------

    @staticmethod
    def _allocate_response_id(state: GraniteEMSState) -> str:
        taken = {r.response_id for r in state.unit_responses.values()} | set(
            state.unit_responses.keys()
        )
        number = state.response_seq
        while True:
            number += 1
            candidate = f"UR-2026-{number:04d}"
            if candidate not in taken:
                break
        state.response_seq = number
        return candidate

    @staticmethod
    def _allocate_prearrival_id(state: GraniteEMSState) -> str:
        taken = {p.prearrival_id for p in state.prearrival_notifications.values()}
        number = state.prearrival_seq
        while True:
            number += 1
            candidate = f"PA-2026-{number:04d}"
            if candidate not in taken:
                break
        state.prearrival_seq = number
        return candidate

    # -- serializers -------------------------------------------------------

    @staticmethod
    def _dispatch_wire(record: ReceivedDispatchRequest) -> dict:
        return {
            "dispatch_id": record.dispatch_id,
            "dispatch_version": record.dispatch_version,
            "supersedes_dispatch_id": record.supersedes_dispatch_id,
            "supersedes_version": record.supersedes_version,
            "incident_id": record.incident_id,
            "agency_id": record.agency_id,
            "incident_type": record.incident_type,
            "priority": record.priority,
            "location": record.location,
            "latitude": record.latitude,
            "longitude": record.longitude,
            "reported_at": record.reported_at,
            "units_requested": record.units_requested,
            "status": record.status,
        }

    @staticmethod
    def _prearrival_wire(record: PrearrivalNotification) -> dict:
        return {
            "prearrival_id": record.prearrival_id,
            "notification_version": record.notification_version,
            "supersedes_prearrival_id": record.supersedes_prearrival_id,
            "supersedes_version": record.supersedes_version,
            "incident_id": record.incident_id,
            "patient_reference": record.patient_reference,
            "transport_unit_id": record.transport_unit_id,
            "acuity": record.acuity,
            "eta_minutes": record.eta_minutes,
            "arrival_time": record.arrival_time,
            "status": record.status,
        }

    @staticmethod
    def _response_view(record: UnitResponse) -> dict:
        return {
            "response_id": record.response_id,
            "dispatch_id": record.dispatch_id,
            "dispatch_version_at_assignment": record.dispatch_version_at_assignment,
            "incident_id": record.incident_id,
            "transport_unit_id": record.transport_unit_id,
            "patient_reference": record.patient_reference,
            "acuity": record.acuity,
            "eta_minutes": record.eta_minutes,
            "arrival_time": record.arrival_time,
            "destination_facility_id": record.destination_facility_id,
            "unit_notified_at": record.unit_notified_at,
            "en_route_at": record.en_route_at,
            "on_scene_at": record.on_scene_at,
            "left_scene_at": record.left_scene_at,
            "destination_at": record.destination_at,
            "response_state": record.response_state,
        }

    @classmethod
    def _dispatch_wire_equal(cls, left: dict, right: dict) -> bool:
        for key in (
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
        ):
            if key == "reported_at":
                if _parse_timestamp(left[key], key) != _parse_timestamp(right[key], key):
                    return False
            elif left[key] != right[key]:
                return False
        return True

    @staticmethod
    def _latest_milestone(record: UnitResponse) -> Optional[str]:
        stamps = [
            record.unit_notified_at,
            record.en_route_at,
            record.on_scene_at,
            record.left_scene_at,
            record.destination_at,
        ]
        instants = [
            _parse_timestamp(value, "milestone") for value in stamps if value is not None
        ]
        if not instants:
            return None
        return max(instants).isoformat()

    # ==================================================================
    # Inbound handoff: Granite911 -> GraniteEMS
    # ==================================================================

    @tool
    def import_dispatch_request(
        self,
        dispatch_id: str,
        dispatch_version: int,
        supersedes_dispatch_id: Optional[str],
        supersedes_version: Optional[int],
        incident_id: str,
        agency_id: str,
        incident_type: IncidentType,
        priority: Priority,
        location: str,
        latitude: float,
        longitude: float,
        reported_at: str,
        units_requested: int,
        status: DispatchStatus,
    ) -> dict:
        """Import one complete Granite911 dispatch request wire addressed to GCEMS.

        Every accepted version is retained; the highest dispatch_version under a
        dispatch_id is current and a lower version arriving later never becomes
        current. Same-ID versions must keep incident_id, agency_id, reported_at,
        location and incident_type unchanged; a changed fixed field requires a
        reissue at version 1 under a new dispatch_id naming the prior ID and version
        in the supersedes fields. An exact duplicate is refused with no write.
        Importing a version that becomes the current CANCELLED or CLOSED record
        auto-cancels active local unit responses for that dispatch_id and never
        touches pre-arrival notifications.

        Args:
            dispatch_id: Granite911 dispatch business identity.
            dispatch_version: Integer version starting at 1.
            supersedes_dispatch_id: Prior dispatch_id for a reissue at version 1; null otherwise.
            supersedes_version: Prior dispatch_version for a reissue; null otherwise.
            incident_id: Granite911 incident business identity; fixed under dispatch_id.
            agency_id: Must be GCEMS for this receiver.
            incident_type: WILDLAND_FIRE, STRUCTURE_FIRE, MEDICAL, MEDICAL_STANDBY, HAZMAT or OTHER.
            priority: IMMEDIATE, PRIORITY or ROUTINE.
            location: Dispatch location text; fixed under dispatch_id.
            latitude: WGS84 latitude in decimal degrees, -90 to 90.
            longitude: WGS84 longitude in decimal degrees, -180 to 180.
            reported_at: ISO 8601 UTC report time, not after current_time; fixed under dispatch_id.
            units_requested: Non-negative requested unit count.
            status: DISPATCHED, CANCELLED or CLOSED.

        Returns:
            The stored 14-key dispatch wire (dispatch_id, dispatch_version, status and
            the full payload). Use dispatch_id with record_unit_response once the
            current status is DISPATCHED.
        """
        try:
            did = _check_str(dispatch_id, "dispatch_id")
            version = _check_int(dispatch_version, "dispatch_version", minimum=1)
            incident = _check_str(incident_id, "incident_id")
            agency = _check_str(agency_id, "agency_id")
            itype = _check_enum(incident_type, "incident_type", INCIDENT_TYPES)
            prio = _check_enum(priority, "priority", PRIORITIES)
            place = _check_str(location, "location")
            lat = _check_float(latitude, "latitude", -90.0, 90.0)
            lon = _check_float(longitude, "longitude", -180.0, 180.0)
            reported_dt = _parse_timestamp(reported_at, "reported_at")
            reported_text = reported_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            units = _check_int(units_requested, "units_requested", minimum=0)
            stat = _check_enum(status, "status", DISPATCH_STATUSES)

            supersedes_id: Optional[str] = None
            supersedes_ver: Optional[int] = None
            if supersedes_dispatch_id is not None:
                supersedes_id = _check_str(
                    supersedes_dispatch_id, "supersedes_dispatch_id"
                )
            if supersedes_version is not None:
                supersedes_ver = _check_int(
                    supersedes_version, "supersedes_version", minimum=1
                )
            if (supersedes_id is None) != (supersedes_ver is None):
                _refuse(
                    "invalid_argument",
                    "supersedes_dispatch_id and supersedes_version must both be set or both be null.",
                    "supersedes_dispatch_id",
                )

            if agency != "GCEMS":
                _refuse(
                    "out_of_scope",
                    f"Dispatch request {did} is addressed to agency_id {agency!r}; GraniteEMS "
                    f"accepts only GCEMS dispatch requests.",
                    "agency_id",
                )

            if reported_dt > self._now():
                _refuse(
                    "invalid_argument",
                    f"reported_at {reported_at} is after current_time "
                    f"{self.config.current_time}; an actual report time cannot be in the future.",
                    "reported_at",
                )

            incoming = {
                "dispatch_id": did,
                "dispatch_version": version,
                "supersedes_dispatch_id": supersedes_id,
                "supersedes_version": supersedes_ver,
                "incident_id": incident,
                "agency_id": agency,
                "incident_type": itype,
                "priority": prio,
                "location": place,
                "latitude": lat,
                "longitude": lon,
                "reported_at": reported_text,
                "units_requested": units,
                "status": stat,
            }

            if supersedes_id is not None:
                if any(
                    r.dispatch_id == did for r in self.config.dispatch_requests.values()
                ):
                    _refuse(
                        "id_already_exists",
                        f"A reissue must use a new dispatch_id; {did} is already held. Use a new "
                        f"dispatch_id at dispatch_version 1 naming the prior ID and version.",
                        "dispatch_id",
                    )
                if version != 1:
                    _refuse(
                        "predecessor_mismatch",
                        f"Reissue {did} must be at dispatch_version 1; got {version}.",
                        "dispatch_version",
                    )
                predecessors = self._dispatch_versions(supersedes_id)
                if not predecessors:
                    _refuse(
                        "predecessor_mismatch",
                        f"Reissue {did} names supersedes_dispatch_id {supersedes_id}, which "
                        f"GraniteEMS does not hold; obtain {supersedes_id} through the Granite911 "
                        f"dispatch handoff.",
                        "supersedes_dispatch_id",
                    )
                replaced = self._dispatch_replaced_by(supersedes_id)
                if replaced is not None:
                    _refuse(
                        "predecessor_mismatch",
                        f"Reissue {did} names predecessor {supersedes_id}, which is already "
                        f"replaced by {replaced}; no version of {supersedes_id} is current.",
                        "supersedes_dispatch_id",
                    )
                highest = predecessors[-1].dispatch_version
                if supersedes_ver != highest:
                    _refuse(
                        "predecessor_mismatch",
                        f"Reissue {did} names {supersedes_id} version {supersedes_ver}, but the "
                        f"highest version held for {supersedes_id} is {highest}; retransmission of "
                        f"{supersedes_id} version {highest} is required.",
                        "supersedes_version",
                    )
            else:
                same = [
                    r
                    for r in self.config.dispatch_requests.values()
                    if r.dispatch_id == did and r.dispatch_version == version
                ]
                if same:
                    stored = same[0]
                    if self._dispatch_wire_equal(incoming, self._dispatch_wire(stored)):
                        _refuse(
                            "duplicate_import",
                            f"Dispatch request {did} version {version} has already been received "
                            f"unchanged.",
                            "dispatch_id",
                        )
                    _refuse(
                        "version_conflict",
                        f"Dispatch request {did} version {version} is already held with different "
                        f"content; resend that exact version or send a higher dispatch_version.",
                        "dispatch_version",
                    )
                replaced = self._dispatch_replaced_by(did)
                if replaced is not None:
                    _refuse(
                        "dispatch_superseded",
                        f"Dispatch {did} was replaced by {replaced}; no further versions of {did} "
                        f"are accepted.",
                        "dispatch_id",
                    )
                held = self._dispatch_versions(did)
                if held:
                    base = held[0]
                    for field, new_value, old_value in (
                        ("incident_id", incident, base.incident_id),
                        ("agency_id", agency, base.agency_id),
                        ("location", place, base.location),
                        ("incident_type", itype, base.incident_type),
                    ):
                        if new_value != old_value:
                            _refuse(
                                "fixed_field_changed",
                                f"Dispatch {did} field {field} is fixed; version {version} has "
                                f"{new_value!r} but version {base.dispatch_version} has "
                                f"{old_value!r}. Retire {did} and reissue under a new dispatch_id "
                                f"at version 1.",
                                field,
                            )
                    if reported_dt != _parse_timestamp(base.reported_at, "reported_at"):
                        _refuse(
                            "fixed_field_changed",
                            f"Dispatch {did} field reported_at is fixed; version {version} has "
                            f"{reported_at!r} but version {base.dispatch_version} has "
                            f"{base.reported_at!r}. Retire {did} and reissue under a new "
                            f"dispatch_id at version 1.",
                            "reported_at",
                        )

            record = ReceivedDispatchRequest(
                dispatch_id=did,
                dispatch_version=version,
                supersedes_dispatch_id=supersedes_id,
                supersedes_version=supersedes_ver,
                incident_id=incident,
                agency_id=agency,
                incident_type=itype,
                priority=prio,
                location=place,
                latitude=lat,
                longitude=lon,
                reported_at=reported_text,
                units_requested=units,
                status=stat,
                received_at=self.config.current_time,
            )

            candidate = self.config.model_copy(deep=True)
            candidate.dispatch_requests[self._dispatch_key(did, version)] = record

            becomes_current = (
                self._dispatch_replaced_by(did) is None
                and version
                == max(
                    r.dispatch_version
                    for r in candidate.dispatch_requests.values()
                    if r.dispatch_id == did
                )
            )
            affected_dispatch_ids = {did}
            if supersedes_id is not None:
                affected_dispatch_ids.add(supersedes_id)
            if becomes_current and stat in ("CANCELLED", "CLOSED"):
                for response in candidate.unit_responses.values():
                    if (
                        response.dispatch_id in affected_dispatch_ids
                        and response.response_state in ACTIVE_RESPONSE_STATES
                        and response.destination_at is None
                    ):
                        response.response_state = "CANCELLED"

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            return self._dispatch_wire(
                [
                    r
                    for r in self.config.dispatch_requests.values()
                    if r.dispatch_id == did and r.dispatch_version == version
                ][0]
            )
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_dispatch_requests(
        self,
        dispatch_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        agency_id: Optional[str] = None,
        status: Optional[DispatchStatus] = None,
        include_all_versions: bool = False,
    ) -> dict:
        """Read imported Granite911 dispatch wire versions with currentness markers.

        Filters are ANDed. By default only the highest held dispatch_version per
        dispatch_id is returned; include_all_versions returns every retained
        version. Read-only: nothing is written or recomputed in state.

        Args:
            dispatch_id: Exact dispatch business identity; optional filter.
            incident_id: Exact Granite911 incident identity; optional filter.
            agency_id: Exact receiving agency ID, normally GCEMS; optional filter.
            status: DISPATCHED, CANCELLED or CLOSED; optional filter on returned versions.
            include_all_versions: True to include every retained version; false for the highest per ID.

        Returns:
            Envelope with items and total; each item is the 14-key wire plus is_current
            and replaced_by_dispatch_id, sorted by dispatch_id then dispatch_version.
        """
        try:
            if not isinstance(include_all_versions, bool):
                _refuse(
                    "invalid_argument",
                    "include_all_versions must be a boolean.",
                    "include_all_versions",
                )
            filters: Dict[str, str] = {}
            for name, value in (
                ("dispatch_id", dispatch_id),
                ("incident_id", incident_id),
                ("agency_id", agency_id),
                ("status", status),
            ):
                if value is not None:
                    filters[name] = _check_str(value, name)
            if "status" in filters:
                _check_enum(filters["status"], "status", DISPATCH_STATUSES)

            records = list(self.config.dispatch_requests.values())
            max_by_id = self._dispatch_max_versions()
            if include_all_versions:
                selected = list(records)
            else:
                selected = [
                    r
                    for r in records
                    if r.dispatch_version == max_by_id.get(r.dispatch_id)
                ]

            if "dispatch_id" in filters:
                selected = [r for r in selected if r.dispatch_id == filters["dispatch_id"]]
            if "incident_id" in filters:
                selected = [r for r in selected if r.incident_id == filters["incident_id"]]
            if "agency_id" in filters:
                selected = [r for r in selected if r.agency_id == filters["agency_id"]]
            if "status" in filters:
                selected = [r for r in selected if r.status == filters["status"]]

            selected.sort(key=lambda r: (r.dispatch_id, r.dispatch_version))
            items: List[dict] = []
            for row in selected:
                item = self._dispatch_wire(row)
                replaced = self._dispatch_replaced_by(row.dispatch_id)
                item["is_current"] = (
                    replaced is None
                    and row.dispatch_version == max_by_id.get(row.dispatch_id)
                )
                item["replaced_by_dispatch_id"] = replaced
                items.append(item)
            return {"items": items, "total": len(items)}
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_reference_data(self) -> dict:
        """List the transport-unit catalog and closed wire vocabularies.

        Use it to obtain a valid transport_unit_id for record_unit_response and the
        allowed acuity, dispatch status and pre-arrival status values. Read-only.

        Returns:
            Dictionary with transport_units, destination_facilities, acuity_values,
            dispatch_status_values and prearrival_status_values.
        """
        return {
            "transport_units": [
                {"unit_id": unit.unit_id, "active": unit.active}
                for unit in self.config.transport_units.values()
            ],
            "destination_facilities": [
                {"facility_id": facility.facility_id, "name": facility.name}
                for facility in self.config.facilities.values()
            ],
            "acuity_values": list(ACUITIES),
            "dispatch_status_values": list(DISPATCH_STATUSES),
            "prearrival_status_values": list(PREARRIVAL_STATUSES),
        }

    # ==================================================================
    # Local unit responses
    # ==================================================================

    @tool
    def record_unit_response(
        self,
        dispatch_id: str,
        transport_unit_id: str,
        event_type: ResponseEventType,
        event_time: str,
    ) -> dict:
        """Create or advance the local unit response for a current DISPATCHED dispatch.

        The dispatch must be held, must not have been replaced by an accepted
        reissue, and its current version must be DISPATCHED. The unit must be active.
        A new response requires event_type ASSIGNED and an active response count below
        the current units_requested; it is allowed once every earlier response for the
        same dispatch and unit is CANCELLED or VOIDED, while an AT_DESTINATION response
        keeps that dispatch and unit terminal. An active response advances in ASSIGNED,
        EN_ROUTE, ON_SCENE, LEFT_SCENE, AT_DESTINATION order with non-decreasing
        event_time not after current_time. Writes local state only and sends nothing to
        GraniteHospital.

        Args:
            dispatch_id: Authorizing dispatch_id from list_dispatch_requests.
            transport_unit_id: Active unit ID from list_reference_data.
            event_type: ASSIGNED, EN_ROUTE, ON_SCENE, LEFT_SCENE or AT_DESTINATION.
            event_time: ISO 8601 UTC actual milestone time; not after current_time.

        Returns:
            The full local unit response including response_id, response_state and every
            recorded milestone timestamp; use response_id with update_unit_response or
            export_prearrival_notification.
        """
        try:
            did = _check_str(dispatch_id, "dispatch_id")
            unit_id = _check_str(transport_unit_id, "transport_unit_id")
            event = _check_enum(event_type, "event_type", EVENT_ORDER)
            event_dt = _parse_timestamp(event_time, "event_time")
            event_text = event_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

            if event_dt > self._now():
                _refuse(
                    "invalid_argument",
                    f"event_time {event_time} is after current_time {self.config.current_time}.",
                    "event_time",
                )

            versions = self._dispatch_versions(did)
            if not versions:
                _refuse(
                    "dispatch_not_found",
                    f"Dispatch {did} has not been received; import it through the Granite911 "
                    f"dispatch handoff first.",
                    "dispatch_id",
                )
            replaced = self._dispatch_replaced_by(did)
            if replaced is not None:
                _refuse(
                    "dispatch_superseded",
                    f"Dispatch {did} was replaced by {replaced}; new unit responses must "
                    f"reference the current dispatch identity.",
                    "dispatch_id",
                )
            current = versions[-1]
            if current.status != "DISPATCHED":
                _refuse(
                    "dispatch_not_dispatchable",
                    f"Dispatch {did} version {current.dispatch_version} is {current.status}; only "
                    f"a current DISPATCHED dispatch authorizes a unit response.",
                    "dispatch_id",
                )

            unit = self.config.transport_units.get(unit_id)
            if unit is None or not unit.active:
                _refuse(
                    "inactive_unit",
                    f"Transport unit {unit_id} is not an active Granite Ambulance Service unit; "
                    f"see list_reference_data.",
                    "transport_unit_id",
                )

            pair_rows = sorted(
                (
                    r
                    for r in self.config.unit_responses.values()
                    if r.dispatch_id == did and r.transport_unit_id == unit_id
                ),
                key=lambda r: r.response_id,
            )
            candidate = self.config.model_copy(deep=True)
            if any(
                r.response_state == "AT_DESTINATION" or r.destination_at is not None
                for r in pair_rows
            ):
                _refuse(
                    "response_terminal",
                    f"Unit {unit_id} already reached the destination on dispatch {did}; an "
                    f"AT_DESTINATION response stays terminal, so assign another unit or "
                    f"dispatch.",
                    "dispatch_id",
                )
            active_rows = [
                r for r in pair_rows if r.response_state in ACTIVE_RESPONSE_STATES
            ]
            if not active_rows:
                if event != "ASSIGNED":
                    _refuse(
                        "response_not_found",
                        f"No active unit response exists for dispatch {did} and unit "
                        f"{unit_id}; the first milestone must be ASSIGNED.",
                        "event_type",
                    )
                active = self._active_response_count(did)
                if active >= current.units_requested:
                    _refuse(
                        "unit_capacity_exceeded",
                        f"Dispatch {did} version {current.dispatch_version} requests "
                        f"{current.units_requested} unit(s) and {active} response(s) are already "
                        f"active; no further unit can be assigned.",
                        "dispatch_id",
                    )
                response_id = self._allocate_response_id(candidate)
                candidate.unit_responses[response_id] = UnitResponse(
                    response_id=response_id,
                    dispatch_id=did,
                    dispatch_version_at_assignment=current.dispatch_version,
                    incident_id=current.incident_id,
                    transport_unit_id=unit_id,
                    destination_facility_id="GRMC",
                    unit_notified_at=event_text,
                    response_state="ASSIGNED",
                )
            else:
                existing = active_rows[-1]
                response_id = existing.response_id
                response = _response_by_id(candidate.unit_responses, response_id)
                if response is None:  # pragma: no cover - defensive
                    _refuse(
                        "response_not_found",
                        f"Unit response {response_id} is not held.",
                        "response_id",
                    )
                if event == "ASSIGNED":
                    _refuse(
                        "response_already_exists",
                        f"Unit {unit_id} already has active unit response {response_id} on "
                        f"dispatch {did}; advance it with EN_ROUTE, ON_SCENE, LEFT_SCENE or "
                        f"AT_DESTINATION instead of assigning it again.",
                        "event_type",
                    )
                if EVENT_ORDER.index(event) <= STATE_INDEX[response.response_state]:
                    _refuse(
                        "timeline_backward",
                        f"Unit response {response_id} is {response.response_state}; event_type "
                        f"{event} does not follow the ASSIGNED, EN_ROUTE, ON_SCENE, LEFT_SCENE, "
                        f"AT_DESTINATION order.",
                        "event_type",
                    )
                latest = self._latest_milestone(response)
                if latest is not None and event_dt < _parse_timestamp(latest, "milestone"):
                    _refuse(
                        "timeline_backward",
                        f"event_time {event_time} precedes the latest recorded milestone {latest} "
                        f"on unit response {response_id}.",
                        "event_time",
                    )
                if event == "EN_ROUTE":
                    response.en_route_at = event_text
                    response.response_state = "EN_ROUTE"
                elif event == "ON_SCENE":
                    response.on_scene_at = event_text
                    response.response_state = "ON_SCENE"
                elif event == "LEFT_SCENE":
                    response.left_scene_at = event_text
                    response.response_state = "TRANSPORTING"
                elif event == "AT_DESTINATION":
                    response.destination_at = event_text
                    response.response_state = "AT_DESTINATION"

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            stored = _response_by_id(self.config.unit_responses, response_id)
            if stored is None:  # pragma: no cover - defensive
                _refuse("response_not_found", f"Unit response {response_id} is not held.", "response_id")
            return self._response_view(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def update_unit_response(
        self,
        response_id: str,
        patient_reference: Optional[str] = None,
        acuity: Optional[Acuity] = None,
        eta_minutes: Optional[int] = ETA_OMITTED,
        arrival_time: Optional[str] = None,
    ) -> dict:
        """Set patient_reference, acuity, eta_minutes or arrival_time on a local response.

        Allowed only before the response's first pre-arrival export: it is refused
        once a pre-arrival notification links the response, and for CANCELLED, VOIDED
        or AT_DESTINATION responses. Omitted arguments leave fields unchanged; pass
        null eta_minutes to record an unknown estimate. arrival_time must be ISO 8601
        UTC and not before unit_notified_at. Writes local state only; sends no wire.

        Args:
            response_id: Local response identifier from record_unit_response or list_unit_responses.
            patient_reference: Opaque hospital-local pseudonym; optional.
            acuity: RED, YELLOW or GREEN initial patient acuity; optional.
            eta_minutes: Non-negative integer minutes, null for unknown, or omit to leave unchanged.
            arrival_time: ISO 8601 UTC clock-time value copied to the wire; optional.

        Returns:
            The full local unit response with the applied values and current response_state.
        """
        try:
            rid = _check_str(response_id, "response_id")
            response = _response_by_id(self.config.unit_responses, rid)
            if response is None:
                _refuse(
                    "response_not_found",
                    f"Unit response {rid} is not held; see list_unit_responses.",
                    "response_id",
                )
            if self._prearrival_for_response(rid) is not None:
                _refuse(
                    "response_already_exported",
                    f"Unit response {rid} already has a pre-arrival notification; use "
                    f"correct_prearrival_notification or "
                    f"retire_and_reissue_prearrival_notification instead.",
                    "response_id",
                )
            if response.response_state in TERMINAL_RESPONSE_STATES:
                _refuse(
                    "response_terminal",
                    f"Unit response {rid} is {response.response_state} and cannot be updated.",
                    "response_id",
                )

            updates: Dict[str, object] = {}
            if patient_reference is not None:
                updates["patient_reference"] = _check_str(
                    patient_reference, "patient_reference"
                )
            if acuity is not None:
                updates["acuity"] = _check_enum(acuity, "acuity", ACUITIES)
            if eta_minutes is not ETA_OMITTED:
                if eta_minutes is None:
                    updates["eta_minutes"] = None
                else:
                    updates["eta_minutes"] = _check_int(
                        eta_minutes, "eta_minutes", minimum=0
                    )
            if arrival_time is not None:
                arrival_dt = _parse_timestamp(arrival_time, "arrival_time")
                arrival_time = arrival_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
                if response.unit_notified_at is not None and arrival_dt < _parse_timestamp(
                    response.unit_notified_at, "unit_notified_at"
                ):
                    _refuse(
                        "timeline_backward",
                        f"arrival_time {arrival_time} precedes unit_notified_at "
                        f"{response.unit_notified_at} on unit response {rid}.",
                        "arrival_time",
                    )
                updates["arrival_time"] = _canonical_timestamp(
                    arrival_time, "arrival_time"
                )

            if not updates:
                _refuse(
                    "no_updates",
                    f"Supply at least one of patient_reference, acuity, eta_minutes or "
                    f"arrival_time to update unit response {rid}.",
                    "response_id",
                )

            candidate = self.config.model_copy(deep=True)
            target = _response_by_id(candidate.unit_responses, rid)
            if target is None:  # pragma: no cover - defensive
                _refuse("response_not_found", f"Unit response {rid} is not held.", "response_id")
            for field, value in updates.items():
                setattr(target, field, value)

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            stored = _response_by_id(self.config.unit_responses, rid)
            if stored is None:  # pragma: no cover - defensive
                _refuse("response_not_found", f"Unit response {rid} is not held.", "response_id")
            return self._response_view(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def cancel_unit_response(self, response_id: str) -> dict:
        """Cancel a local unit response that will not transport a patient.

        Refused with no write when the response already reached destination
        (destination_at set or AT_DESTINATION) or is already CANCELLED. It does not
        cancel the Granite911 dispatch and does not change any pre-arrival
        notification; an EN_ROUTE wire must be cancelled separately with
        cancel_prearrival_notification.

        Args:
            response_id: Local response identifier from list_unit_responses.

        Returns:
            The full local unit response with response_state CANCELLED.
        """
        try:
            rid = _check_str(response_id, "response_id")
            response = _response_by_id(self.config.unit_responses, rid)
            if response is None:
                _refuse(
                    "response_not_found",
                    f"Unit response {rid} is not held; see list_unit_responses.",
                    "response_id",
                )
            if response.response_state == "AT_DESTINATION" or response.destination_at is not None:
                _refuse(
                    "already_at_destination",
                    f"Unit response {rid} reached the destination at "
                    f"{response.destination_at}; transport cannot be cancelled locally.",
                    "response_id",
                )
            if response.response_state == "CANCELLED":
                _refuse(
                    "already_cancelled",
                    f"Unit response {rid} is already CANCELLED.",
                    "response_id",
                )
            if response.response_state == "VOIDED":
                _refuse(
                    "response_terminal",
                    f"Unit response {rid} is VOIDED and cannot be cancelled.",
                    "response_id",
                )

            candidate = self.config.model_copy(deep=True)
            target = _response_by_id(candidate.unit_responses, rid)
            if target is None:  # pragma: no cover - defensive
                _refuse("response_not_found", f"Unit response {rid} is not held.", "response_id")
            target.response_state = "CANCELLED"

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            stored = _response_by_id(self.config.unit_responses, rid)
            if stored is None:  # pragma: no cover - defensive
                _refuse("response_not_found", f"Unit response {rid} is not held.", "response_id")
            return self._response_view(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def correct_unit_response_milestone(
        self,
        response_id: str,
        event_type: ResponseEventType,
        corrected_time: str,
    ) -> dict:
        """Correct a recorded milestone time on a local response before its first export.

        The milestone must already be recorded, the response must not be CANCELLED or
        VOIDED, and no pre-arrival notification may link the response. After applying
        the corrected time, the remaining non-null milestones must stay in
        unit_notified_at <= en_route_at <= on_scene_at <= left_scene_at <=
        destination_at order, and response_state is recomputed from the latest
        recorded milestone. Patient, acuity, eta and arrival_time values are unchanged.
        Writes local state only and sends no wire.

        Args:
            response_id: Local response identifier from list_unit_responses.
            event_type: ASSIGNED, EN_ROUTE, ON_SCENE, LEFT_SCENE or AT_DESTINATION; that milestone must already be recorded.
            corrected_time: ISO 8601 UTC corrected milestone time; not after current_time.

        Returns:
            The full local unit response with the corrected milestone and the recomputed
            response_state.
        """
        try:
            rid = _check_str(response_id, "response_id")
            event = _check_enum(event_type, "event_type", EVENT_ORDER)
            corrected_dt = _parse_timestamp(corrected_time, "corrected_time")
            corrected_text = corrected_dt.strftime("%Y-%m-%dT%H:%M:%SZ")
            if corrected_dt > self._now():
                _refuse(
                    "invalid_argument",
                    f"corrected_time {corrected_time} is after current_time "
                    f"{self.config.current_time}.",
                    "corrected_time",
                )
            response = _response_by_id(self.config.unit_responses, rid)
            if response is None:
                _refuse(
                    "response_not_found",
                    f"Unit response {rid} is not held; see list_unit_responses.",
                    "response_id",
                )
            if self._prearrival_for_response(rid) is not None:
                _refuse(
                    "response_already_exported",
                    f"Unit response {rid} already has a pre-arrival notification; correct or "
                    f"reissue that wire instead.",
                    "response_id",
                )
            if response.response_state in ("CANCELLED", "VOIDED"):
                _refuse(
                    "response_terminal",
                    f"Unit response {rid} is {response.response_state} and cannot be "
                    f"corrected.",
                    "response_id",
                )
            milestone_field = MILESTONE_FIELDS[event]
            if getattr(response, milestone_field) is None:
                _refuse(
                    "milestone_not_recorded",
                    f"Unit response {rid} has no {event} milestone recorded; record it with "
                    f"record_unit_response first.",
                    "event_type",
                )

            candidate = self.config.model_copy(deep=True)
            target = _response_by_id(candidate.unit_responses, rid)
            if target is None:  # pragma: no cover - defensive
                _refuse("response_not_found", f"Unit response {rid} is not held.", "response_id")
            setattr(target, milestone_field, corrected_text)

            previous: Optional[str] = None
            for name in EVENT_ORDER:
                stamp = getattr(target, MILESTONE_FIELDS[name])
                if stamp is None:
                    continue
                if previous is not None and _parse_timestamp(
                    stamp, MILESTONE_FIELDS[name]
                ) < _parse_timestamp(previous, "milestone"):
                    _refuse(
                        "timeline_backward",
                        f"Correcting {event} to {corrected_text} would leave unit response "
                        f"{rid} out of order; milestones must satisfy unit_notified_at <= "
                        f"en_route_at <= on_scene_at <= left_scene_at <= destination_at.",
                        "corrected_time",
                    )
                previous = stamp
            target.response_state = _state_from_milestones(target)

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            stored = _response_by_id(self.config.unit_responses, rid)
            if stored is None:  # pragma: no cover - defensive
                _refuse("response_not_found", f"Unit response {rid} is not held.", "response_id")
            return self._response_view(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def void_unit_response(self, response_id: str) -> dict:
        """Void a local response recorded for the wrong dispatch, patient or unit before export.

        The voided response is retained for readback and frees the dispatch_id plus
        transport_unit_id pair for a new ASSIGNED response. Refused with no write once a
        pre-arrival notification links the response, once the unit reached destination,
        and for an already CANCELLED or VOIDED response. The dispatch and any
        pre-arrival wire are not changed.

        Args:
            response_id: Local response identifier from list_unit_responses.

        Returns:
            The full local unit response with response_state VOIDED.
        """
        try:
            rid = _check_str(response_id, "response_id")
            response = _response_by_id(self.config.unit_responses, rid)
            if response is None:
                _refuse(
                    "response_not_found",
                    f"Unit response {rid} is not held; see list_unit_responses.",
                    "response_id",
                )
            if self._prearrival_for_response(rid) is not None:
                _refuse(
                    "response_already_exported",
                    f"Unit response {rid} already has a pre-arrival notification; cancel or "
                    f"reissue that wire instead.",
                    "response_id",
                )
            if response.response_state == "AT_DESTINATION" or response.destination_at is not None:
                _refuse(
                    "already_at_destination",
                    f"Unit response {rid} reached the destination at "
                    f"{response.destination_at or 'a recorded time'}; it cannot be voided.",
                    "response_id",
                )
            if response.response_state == "CANCELLED":
                _refuse(
                    "already_cancelled",
                    f"Unit response {rid} is already CANCELLED.",
                    "response_id",
                )
            if response.response_state == "VOIDED":
                _refuse(
                    "already_voided",
                    f"Unit response {rid} is already VOIDED.",
                    "response_id",
                )

            candidate = self.config.model_copy(deep=True)
            target = _response_by_id(candidate.unit_responses, rid)
            if target is None:  # pragma: no cover - defensive
                _refuse("response_not_found", f"Unit response {rid} is not held.", "response_id")
            target.response_state = "VOIDED"

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            stored = _response_by_id(self.config.unit_responses, rid)
            if stored is None:  # pragma: no cover - defensive
                _refuse("response_not_found", f"Unit response {rid} is not held.", "response_id")
            return self._response_view(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_unit_responses(
        self,
        response_id: Optional[str] = None,
        dispatch_id: Optional[str] = None,
        transport_unit_id: Optional[str] = None,
        response_state: Optional[ResponseState] = None,
    ) -> dict:
        """Read local unit responses and their milestone timestamps.

        Filters are ANDed. Read-only: nothing is written or recomputed in state. Use it
        to pick a response_id for update_unit_response,
        correct_unit_response_milestone, void_unit_response, cancel_unit_response or
        export_prearrival_notification.

        Args:
            response_id: Exact local response identifier; optional filter.
            dispatch_id: Exact authorizing dispatch_id; optional filter.
            transport_unit_id: Exact transport unit ID; optional filter.
            response_state: ASSIGNED, EN_ROUTE, ON_SCENE, TRANSPORTING, AT_DESTINATION, CANCELLED or VOIDED.

        Returns:
            Envelope with items and total; each item is the full local unit response,
            sorted by response_id.
        """
        try:
            filters: Dict[str, str] = {}
            for name, value in (
                ("response_id", response_id),
                ("dispatch_id", dispatch_id),
                ("transport_unit_id", transport_unit_id),
                ("response_state", response_state),
            ):
                if value is not None:
                    filters[name] = _check_str(value, name)
            if "response_state" in filters:
                _check_enum(filters["response_state"], "response_state", RESPONSE_STATES)

            selected = list(self.config.unit_responses.values())
            if "response_id" in filters:
                selected = [r for r in selected if r.response_id == filters["response_id"]]
            if "dispatch_id" in filters:
                selected = [r for r in selected if r.dispatch_id == filters["dispatch_id"]]
            if "transport_unit_id" in filters:
                selected = [
                    r
                    for r in selected
                    if r.transport_unit_id == filters["transport_unit_id"]
                ]
            if "response_state" in filters:
                selected = [
                    r for r in selected if r.response_state == filters["response_state"]
                ]

            selected.sort(key=lambda r: r.response_id)
            items = [self._response_view(r) for r in selected]
            return {"items": items, "total": len(items)}
        except ToolRefusal as refusal:
            return refusal.envelope()

    # ==================================================================
    # Outbound handoff: GraniteEMS -> GraniteHospital
    # ==================================================================

    @tool
    def export_prearrival_notification(self, response_id: str) -> dict:
        """Export the initial EN_ROUTE pre-arrival wire for an eligible local response.

        Requires a response that has not reached destination, has not already
        produced a notification, links a non-replaced DISPATCHED dispatch, uses an
        active unit, targets GRMC and has patient_reference, acuity and arrival_time
        populated. eta_minutes may be null and is never derived from arrival_time. The
        wire informs Granite Hospital only: it reserves no bed and creates no
        capacity data.

        Args:
            response_id: Local response identifier from list_unit_responses.

        Returns:
            The flat 11-key pre-arrival wire with notification_version 1, null
            supersedes fields, status EN_ROUTE and the generated prearrival_id.
        """
        try:
            rid = _check_str(response_id, "response_id")
            response = _response_by_id(self.config.unit_responses, rid)
            if response is None:
                _refuse(
                    "response_not_found",
                    f"Unit response {rid} is not held; see list_unit_responses.",
                    "response_id",
                )
            existing = self._prearrival_for_response(rid)
            if existing is not None:
                _refuse(
                    "prearrival_already_exported",
                    f"Unit response {rid} already produced pre-arrival notification "
                    f"{existing.prearrival_id}; correct or cancel that wire instead.",
                    "response_id",
                )
            if response.destination_at is not None or response.response_state == "AT_DESTINATION":
                _refuse(
                    "already_at_destination",
                    f"Unit response {rid} already reached the destination; a pre-arrival alert "
                    f"must be exported before physical arrival.",
                    "response_id",
                )
            if response.response_state in ("CANCELLED", "VOIDED"):
                _refuse(
                    "response_not_exportable",
                    f"Unit response {rid} is {response.response_state}; a terminated response "
                    f"cannot produce a pre-arrival notification.",
                    "response_id",
                )

            versions = self._dispatch_versions(response.dispatch_id)
            if not versions:
                _refuse(
                    "response_not_exportable",
                    f"Dispatch {response.dispatch_id} for unit response {rid} is not held.",
                    "response_id",
                )
            replaced = self._dispatch_replaced_by(response.dispatch_id)
            if replaced is not None:
                _refuse(
                    "response_not_exportable",
                    f"Dispatch {response.dispatch_id} for unit response {rid} was replaced by "
                    f"{replaced}; the dispatch authorization must be current.",
                    "response_id",
                )
            current = versions[-1]
            if current.status != "DISPATCHED":
                _refuse(
                    "response_not_exportable",
                    f"Dispatch {response.dispatch_id} version {current.dispatch_version} is "
                    f"{current.status}; only a current DISPATCHED dispatch authorizes export.",
                    "response_id",
                )
            unit = self.config.transport_units.get(response.transport_unit_id)
            if unit is None or not unit.active:
                _refuse(
                    "response_not_exportable",
                    f"Transport unit {response.transport_unit_id} on unit response {rid} is not "
                    f"active.",
                    "response_id",
                )
            if response.destination_facility_id != "GRMC":
                _refuse(
                    "response_not_exportable",
                    f"Unit response {rid} targets {response.destination_facility_id}; the "
                    f"pre-arrival handoff goes to GRMC only.",
                    "response_id",
                )
            missing = [
                field
                for field in ("patient_reference", "acuity", "arrival_time")
                if getattr(response, field) is None
            ]
            if missing:
                _refuse(
                    "response_not_exportable",
                    f"Unit response {rid} needs {', '.join(missing)} before a pre-arrival export; "
                    f"set it with update_unit_response.",
                    "response_id",
                )

            candidate = self.config.model_copy(deep=True)
            prearrival_id = self._allocate_prearrival_id(candidate)
            record = PrearrivalNotification(
                prearrival_id=prearrival_id,
                notification_version=1,
                supersedes_prearrival_id=None,
                supersedes_version=None,
                incident_id=response.incident_id,
                patient_reference=response.patient_reference,
                transport_unit_id=response.transport_unit_id,
                acuity=response.acuity,
                eta_minutes=response.eta_minutes,
                arrival_time=response.arrival_time,
                status="EN_ROUTE",
                source_response_id=rid,
                sent_at=candidate.current_time,
            )
            candidate.prearrival_notifications[
                self._prearrival_key(prearrival_id, 1)
            ] = record

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            stored = [
                p
                for p in self.config.prearrival_notifications.values()
                if p.prearrival_id == prearrival_id and p.notification_version == 1
            ][0]
            return self._prearrival_wire(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def correct_prearrival_notification(
        self,
        prearrival_id: str,
        acuity: Optional[Acuity] = None,
        eta_minutes: Optional[int] = ETA_OMITTED,
        status: Optional[Literal["EN_ROUTE", "ARRIVED", "RETIRED"]] = None,
    ) -> dict:
        """Export a same-ID pre-arrival correction for non-fixed values.

        Increments notification_version, resends the complete wire and leaves the
        supersedes fields null. Fixed values (incident_id, patient_reference,
        transport_unit_id, arrival_time) are copied unchanged. Refused when the ID was
        replaced by a reissue, when the current status is terminal, when nothing
        changes, or for an invalid transition: ARRIVED requires the linked response's
        destination_at, ARRIVED cannot return to EN_ROUTE or RETIRED, and RETIRED is
        refused after physical arrival.

        Args:
            prearrival_id: Pre-arrival business identity from list_prearrival_notifications.
            acuity: RED, YELLOW or GREEN; optional correction.
            eta_minutes: Non-negative integer minutes, null for unknown, or omit to leave unchanged.
            status: EN_ROUTE, ARRIVED or RETIRED; optional correction.

        Returns:
            The flat 11-key pre-arrival wire at the new notification_version with null
            supersedes fields.
        """
        try:
            pid = _check_str(prearrival_id, "prearrival_id")
            versions = self._prearrival_versions(pid)
            if not versions:
                _refuse(
                    "prearrival_not_found",
                    f"Pre-arrival notification {pid} is not held; see "
                    f"list_prearrival_notifications.",
                    "prearrival_id",
                )
            replaced = self._prearrival_replaced_by(pid)
            if replaced is not None:
                _refuse(
                    "prearrival_superseded",
                    f"Pre-arrival notification {pid} was replaced by {replaced}; correct "
                    f"{replaced} instead.",
                    "prearrival_id",
                )
            current = versions[-1]
            if current.status in ("CANCELLED", "RETIRED"):
                _refuse(
                    "terminal_notification",
                    f"Pre-arrival notification {pid} version {current.notification_version} is "
                    f"{current.status} and cannot be corrected.",
                    "prearrival_id",
                )

            supplied: Dict[str, object] = {}
            if acuity is not None:
                supplied["acuity"] = _check_enum(acuity, "acuity", ACUITIES)
            if eta_minutes is not ETA_OMITTED:
                if eta_minutes is None:
                    supplied["eta_minutes"] = None
                else:
                    supplied["eta_minutes"] = _check_int(
                        eta_minutes, "eta_minutes", minimum=0
                    )
            if status is not None:
                supplied["status"] = _check_enum(
                    status, "status", ("EN_ROUTE", "ARRIVED", "RETIRED")
                )
            if not supplied:
                _refuse(
                    "no_changes",
                    f"Supply at least one of acuity, eta_minutes or status to correct "
                    f"pre-arrival notification {pid}.",
                    "prearrival_id",
                )
            changed = {
                field: value
                for field, value in supplied.items()
                if getattr(current, field) != value
            }
            if not changed:
                _refuse(
                    "no_changes",
                    f"Supplied values match the current version of pre-arrival notification "
                    f"{pid}; nothing to send.",
                    "prearrival_id",
                )

            new_status = supplied.get("status")
            source = _response_by_id(
                self.config.unit_responses, current.source_response_id
            )
            destination_at = source.destination_at if source is not None else None
            if new_status is not None:
                if current.status == "ARRIVED" and new_status in ("EN_ROUTE", "RETIRED"):
                    _refuse(
                        "invalid_status_transition",
                        f"Pre-arrival notification {pid} is ARRIVED; it cannot move to "
                        f"{new_status}.",
                        "status",
                    )
                if new_status == "ARRIVED" and destination_at is None:
                    _refuse(
                        "invalid_status_transition",
                        f"Pre-arrival notification {pid} cannot be ARRIVED before the linked unit "
                        f"response records AT_DESTINATION; record_unit_response must set "
                        f"destination_at first.",
                        "status",
                    )
                if new_status == "RETIRED" and destination_at is not None:
                    _refuse(
                        "invalid_status_transition",
                        f"Pre-arrival notification {pid} cannot be RETIRED after physical arrival "
                        f"at {destination_at}; report ARRIVED instead.",
                        "status",
                    )

            next_version = current.notification_version + 1
            record = PrearrivalNotification(
                prearrival_id=pid,
                notification_version=next_version,
                supersedes_prearrival_id=None,
                supersedes_version=None,
                incident_id=current.incident_id,
                patient_reference=current.patient_reference,
                transport_unit_id=current.transport_unit_id,
                acuity=supplied.get("acuity", current.acuity),
                eta_minutes=(
                    supplied["eta_minutes"]
                    if "eta_minutes" in supplied
                    else current.eta_minutes
                ),
                arrival_time=current.arrival_time,
                status=supplied.get("status", current.status),
                source_response_id=current.source_response_id,
                sent_at=self.config.current_time,
            )

            candidate = self.config.model_copy(deep=True)
            candidate.prearrival_notifications[
                self._prearrival_key(pid, next_version)
            ] = record

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            stored = [
                p
                for p in self.config.prearrival_notifications.values()
                if p.prearrival_id == pid and p.notification_version == next_version
            ][0]
            return self._prearrival_wire(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def cancel_prearrival_notification(self, prearrival_id: str) -> dict:
        """Export a same-ID CANCELLED pre-arrival version.

        Used when the notified transport will not arrive. Increments
        notification_version, copies every other wire value and leaves the supersedes
        fields null. Refused when the ID was replaced by a reissue, when the current
        status is CANCELLED or RETIRED, and when the patient already physically
        arrived (status ARRIVED or linked destination_at set). It cancels no dispatch
        or local response and changes no hospital capacity.

        Args:
            prearrival_id: Pre-arrival business identity from list_prearrival_notifications.

        Returns:
            The flat 11-key pre-arrival wire at the new notification_version with
            status CANCELLED and null supersedes fields.
        """
        try:
            pid = _check_str(prearrival_id, "prearrival_id")
            versions = self._prearrival_versions(pid)
            if not versions:
                _refuse(
                    "prearrival_not_found",
                    f"Pre-arrival notification {pid} is not held; see "
                    f"list_prearrival_notifications.",
                    "prearrival_id",
                )
            replaced = self._prearrival_replaced_by(pid)
            if replaced is not None:
                _refuse(
                    "prearrival_superseded",
                    f"Pre-arrival notification {pid} was replaced by {replaced}; cancel "
                    f"{replaced} instead.",
                    "prearrival_id",
                )
            current = versions[-1]
            if current.status == "CANCELLED":
                _refuse(
                    "already_cancelled",
                    f"Pre-arrival notification {pid} version {current.notification_version} is "
                    f"already CANCELLED.",
                    "prearrival_id",
                )
            if current.status == "RETIRED":
                _refuse(
                    "retired_notification",
                    f"Pre-arrival notification {pid} version {current.notification_version} is "
                    f"RETIRED and cannot be cancelled.",
                    "prearrival_id",
                )
            source = _response_by_id(
                self.config.unit_responses, current.source_response_id
            )
            destination_at = source.destination_at if source is not None else None
            if current.status == "ARRIVED" or destination_at is not None:
                _refuse(
                    "already_arrived",
                    f"Pre-arrival notification {pid} reflects a patient who already arrived"
                    + (f" at {destination_at}" if destination_at is not None else "")
                    + "; report ARRIVED instead of cancelling.",
                    "prearrival_id",
                )

            next_version = current.notification_version + 1
            record = PrearrivalNotification(
                prearrival_id=pid,
                notification_version=next_version,
                supersedes_prearrival_id=None,
                supersedes_version=None,
                incident_id=current.incident_id,
                patient_reference=current.patient_reference,
                transport_unit_id=current.transport_unit_id,
                acuity=current.acuity,
                eta_minutes=current.eta_minutes,
                arrival_time=current.arrival_time,
                status="CANCELLED",
                source_response_id=current.source_response_id,
                sent_at=self.config.current_time,
            )

            candidate = self.config.model_copy(deep=True)
            candidate.prearrival_notifications[
                self._prearrival_key(pid, next_version)
            ] = record

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            stored = [
                p
                for p in self.config.prearrival_notifications.values()
                if p.prearrival_id == pid and p.notification_version == next_version
            ][0]
            return self._prearrival_wire(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def retire_and_reissue_prearrival_notification(
        self,
        prior_prearrival_id: str,
        incident_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
        transport_unit_id: Optional[str] = None,
        arrival_time: Optional[str] = None,
        acuity: Optional[Acuity] = None,
        eta_minutes: Optional[int] = ETA_OMITTED,
        status: Optional[Literal["EN_ROUTE", "ARRIVED"]] = None,
    ) -> dict:
        """Replace a pre-arrival wire whose fixed field or arrival_time was wrong.

        Creates a new prearrival_id at notification_version 1 naming the prior ID and
        its current version in the supersedes fields, copying every other value. The
        prior wire is left untouched and can never be corrected or cancelled again.
        Requires at least one changed fixed value (incident_id, patient_reference,
        transport_unit_id or arrival_time) and a prior notification that is neither
        replaced nor terminal. An ARRIVED reissue needs the linked response's
        destination_at, and a prior ARRIVED wire must stay ARRIVED.

        Args:
            prior_prearrival_id: Current prior pre-arrival business identity.
            incident_id: Corrected incident identity; optional if unchanged.
            patient_reference: Corrected opaque hospital-local pseudonym; optional if unchanged.
            transport_unit_id: Corrected active transport unit ID; optional if unchanged.
            arrival_time: Corrected ISO 8601 UTC clock-time value; optional if unchanged.
            acuity: RED, YELLOW or GREEN; optional override.
            eta_minutes: Non-negative integer minutes, null for unknown, or omit to leave unchanged.
            status: EN_ROUTE or ARRIVED; optional override, must not downgrade ARRIVED.

        Returns:
            The flat 11-key reissue wire at notification_version 1 with
            supersedes_prearrival_id and supersedes_version naming the prior wire.
        """
        try:
            prior_id = _check_str(prior_prearrival_id, "prior_prearrival_id")
            versions = self._prearrival_versions(prior_id)
            if not versions:
                _refuse(
                    "prearrival_not_found",
                    f"Pre-arrival notification {prior_id} is not held; see "
                    f"list_prearrival_notifications.",
                    "prior_prearrival_id",
                )
            replaced = self._prearrival_replaced_by(prior_id)
            if replaced is not None:
                _refuse(
                    "prior_superseded",
                    f"Pre-arrival notification {prior_id} was already replaced by {replaced}; "
                    f"reissue from {replaced} instead.",
                    "prior_prearrival_id",
                )
            prior = versions[-1]
            if prior.status in ("CANCELLED", "RETIRED"):
                _refuse(
                    "prior_terminal",
                    f"Pre-arrival notification {prior_id} version "
                    f"{prior.notification_version} is {prior.status} and cannot be reissued.",
                    "prior_prearrival_id",
                )

            overrides: Dict[str, object] = {}
            if incident_id is not None:
                overrides["incident_id"] = _check_str(incident_id, "incident_id")
            if patient_reference is not None:
                overrides["patient_reference"] = _check_str(
                    patient_reference, "patient_reference"
                )
            if transport_unit_id is not None:
                unit_id = _check_str(transport_unit_id, "transport_unit_id")
                unit = self.config.transport_units.get(unit_id)
                if unit is None or not unit.active:
                    _refuse(
                        "inactive_unit",
                        f"Transport unit {unit_id} is not an active Granite Ambulance Service "
                        f"unit; see list_reference_data.",
                        "transport_unit_id",
                    )
                overrides["transport_unit_id"] = unit_id
            if arrival_time is not None:
                overrides["arrival_time"] = _canonical_timestamp(
                    arrival_time, "arrival_time"
                )
            if acuity is not None:
                overrides["acuity"] = _check_enum(acuity, "acuity", ACUITIES)
            if eta_minutes is not ETA_OMITTED:
                if eta_minutes is None:
                    overrides["eta_minutes"] = None
                else:
                    overrides["eta_minutes"] = _check_int(
                        eta_minutes, "eta_minutes", minimum=0
                    )
            if status is not None:
                overrides["status"] = _check_enum(
                    status, "status", ("EN_ROUTE", "ARRIVED")
                )

            new_incident = overrides.get("incident_id", prior.incident_id)
            new_patient = overrides.get("patient_reference", prior.patient_reference)
            new_unit = overrides.get("transport_unit_id", prior.transport_unit_id)
            new_arrival = overrides.get("arrival_time", prior.arrival_time)
            fixed_changed = (
                new_incident != prior.incident_id
                or new_patient != prior.patient_reference
                or new_unit != prior.transport_unit_id
                or _parse_timestamp(new_arrival, "arrival_time")
                != _parse_timestamp(prior.arrival_time, "arrival_time")
            )
            if not fixed_changed:
                _refuse(
                    "no_fixed_field_change",
                    f"No fixed value of pre-arrival notification {prior_id} changes; correct "
                    f"acuity, eta_minutes or status with correct_prearrival_notification instead.",
                    "prior_prearrival_id",
                )

            new_status = overrides.get("status", prior.status)
            source = _response_by_id(
                self.config.unit_responses, prior.source_response_id
            )
            destination_at = source.destination_at if source is not None else None
            if prior.status == "ARRIVED" and new_status != "ARRIVED":
                _refuse(
                    "invalid_status_transition",
                    f"Pre-arrival notification {prior_id} is ARRIVED; the reissue must remain "
                    f"ARRIVED.",
                    "status",
                )
            if new_status == "ARRIVED" and destination_at is None:
                _refuse(
                    "invalid_status_transition",
                    f"The reissue of {prior_id} cannot be ARRIVED before the linked unit response "
                    f"records AT_DESTINATION.",
                    "status",
                )

            candidate = self.config.model_copy(deep=True)
            new_pid = self._allocate_prearrival_id(candidate)
            record = PrearrivalNotification(
                prearrival_id=new_pid,
                notification_version=1,
                supersedes_prearrival_id=prior_id,
                supersedes_version=prior.notification_version,
                incident_id=new_incident,
                patient_reference=new_patient,
                transport_unit_id=new_unit,
                acuity=overrides.get("acuity", prior.acuity),
                eta_minutes=(
                    overrides["eta_minutes"]
                    if "eta_minutes" in overrides
                    else prior.eta_minutes
                ),
                arrival_time=new_arrival,
                status=new_status,
                source_response_id=prior.source_response_id,
                sent_at=candidate.current_time,
            )
            candidate.prearrival_notifications[
                self._prearrival_key(new_pid, 1)
            ] = record

            self.config = GraniteEMSState.model_validate(candidate.model_dump())
            stored = [
                p
                for p in self.config.prearrival_notifications.values()
                if p.prearrival_id == new_pid and p.notification_version == 1
            ][0]
            return self._prearrival_wire(stored)
        except ToolRefusal as refusal:
            return refusal.envelope()

    @tool
    def list_prearrival_notifications(
        self,
        prearrival_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
        transport_unit_id: Optional[str] = None,
        status: Optional[PrearrivalStatus] = None,
        include_all_versions: bool = False,
    ) -> dict:
        """Read retained pre-arrival wire versions with currentness and lineage markers.

        Filters are ANDed. By default only the highest notification_version per
        prearrival_id is returned; include_all_versions returns every retained
        version. Read-only: nothing is written or recomputed in state.

        Args:
            prearrival_id: Exact pre-arrival business identity; optional filter.
            incident_id: Exact incident identity; optional filter.
            patient_reference: Exact opaque hospital-local pseudonym; optional filter.
            transport_unit_id: Exact transport unit ID; optional filter.
            status: EN_ROUTE, ARRIVED, CANCELLED or RETIRED; optional filter on returned versions.
            include_all_versions: True to include every retained version; false for the highest per ID.

        Returns:
            Envelope with items and total; each item is the 11-key wire plus is_current
            and replaced_by_prearrival_id, sorted by prearrival_id then notification_version.
        """
        try:
            if not isinstance(include_all_versions, bool):
                _refuse(
                    "invalid_argument",
                    "include_all_versions must be a boolean.",
                    "include_all_versions",
                )
            filters: Dict[str, str] = {}
            for name, value in (
                ("prearrival_id", prearrival_id),
                ("incident_id", incident_id),
                ("patient_reference", patient_reference),
                ("transport_unit_id", transport_unit_id),
                ("status", status),
            ):
                if value is not None:
                    filters[name] = _check_str(value, name)
            if "status" in filters:
                _check_enum(filters["status"], "status", PREARRIVAL_STATUSES)

            records = list(self.config.prearrival_notifications.values())
            max_by_id = self._prearrival_max_versions()
            if include_all_versions:
                selected = list(records)
            else:
                selected = [
                    r
                    for r in records
                    if r.notification_version == max_by_id.get(r.prearrival_id)
                ]

            if "prearrival_id" in filters:
                selected = [
                    r for r in selected if r.prearrival_id == filters["prearrival_id"]
                ]
            if "incident_id" in filters:
                selected = [r for r in selected if r.incident_id == filters["incident_id"]]
            if "patient_reference" in filters:
                selected = [
                    r
                    for r in selected
                    if r.patient_reference == filters["patient_reference"]
                ]
            if "transport_unit_id" in filters:
                selected = [
                    r
                    for r in selected
                    if r.transport_unit_id == filters["transport_unit_id"]
                ]
            if "status" in filters:
                selected = [r for r in selected if r.status == filters["status"]]

            selected.sort(key=lambda r: (r.prearrival_id, r.notification_version))
            items: List[dict] = []
            for row in selected:
                item = self._prearrival_wire(row)
                replaced = self._prearrival_replaced_by(row.prearrival_id)
                item["is_current"] = (
                    replaced is None
                    and row.notification_version == max_by_id.get(row.prearrival_id)
                )
                item["replaced_by_prearrival_id"] = replaced
                items.append(item)
            return {"items": items, "total": len(items)}
        except ToolRefusal as refusal:
            return refusal.envelope()


TOOL_CLASS = GraniteEMS
