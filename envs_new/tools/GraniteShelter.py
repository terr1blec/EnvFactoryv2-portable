"""GraniteShelter — Granite County Shelter Team coordinator workspace (2026 wildfire season).

The shelter coordinator imports versioned EOC shelter-activation wires, opens and operates
SHL-02 Granite Fairgrounds Exhibit Hall, keeps a party-level occupancy ledger, and exports
versioned shelter-status wires back to GraniteEOC. All counts are integer persons and all
wire timestamps are ISO 8601 UTC.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


ActivationStatus = Literal["ACTIVATION_REQUESTED", "ACTIVE", "CLOSED", "CANCELLED"]
ShelterStatus = Literal["CURRENT", "RETIRED"]
OperationStatus = Literal["OPEN", "CLOSED"]
EntryStatus = Literal["ACTIVE", "CHECKED_OUT", "VOIDED"]
SiteStatus = Literal["ACTIVE", "INACTIVE"]
WorkflowRole = Literal[
    "ACTIVATION_PRODUCER",
    "STATUS_RECIPIENT",
    "ACTIVATION_PRODUCER_STATUS_RECIPIENT",
    "OPERATOR",
    "CONTEXT",
]

ACTIVATION_STATUSES = ("ACTIVATION_REQUESTED", "ACTIVE", "CLOSED", "CANCELLED")
SHELTER_STATUSES = ("CURRENT", "RETIRED")
OPERATION_STATUSES = ("OPEN", "CLOSED")
ENTRY_STATUSES = ("ACTIVE", "CHECKED_OUT", "VOIDED")


class ToolError(Exception):
    """Refusal raised by a tool before any state write."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        """Return the native refusal envelope."""
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


# ---------------------------------------------------------------------------
# input validation helpers (the runtime does not coerce or validate for us)
# ---------------------------------------------------------------------------


def _parse_ts(value: str, field: str) -> datetime:
    """Parse an ISO 8601 timestamp with an explicit offset into UTC."""
    if not isinstance(value, str) or value.strip() == "":
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp string, for example 2026-07-20T22:00:00Z",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 timestamp, received {value!r}",
            field,
        )
    if parsed.tzinfo is None:
        raise ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must carry a UTC offset (for example 2026-07-20T22:00:00Z), received {value!r}",
            field,
        )
    return parsed.astimezone(timezone.utc)


def _require_text(value: str, field: str) -> str:
    """Require a non-empty string."""
    if not isinstance(value, str) or len(value) == 0:
        raise ToolError("INVALID_TYPE", f"{field} must be a non-empty string, received {value!r}", field)
    return value


def _require_int(value: int, field: str, minimum: int) -> int:
    """Require an integer (booleans excluded) at or above a minimum."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ToolError(
            "INVALID_TYPE",
            f"{field} must be an integer, received {type(value).__name__} {value!r}",
            field,
        )
    if value < minimum:
        raise ToolError("INVALID_VALUE", f"{field} must be at least {minimum}, received {value}", field)
    return value


def _require_bool(value: bool, field: str) -> bool:
    """Require a boolean."""
    if not isinstance(value, bool):
        raise ToolError(
            "INVALID_TYPE",
            f"{field} must be a boolean, received {type(value).__name__} {value!r}",
            field,
        )
    return value


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------


class ReceivedShelterActivation(BaseModel):
    """Immutable local copy of one EOC shelter-activation wire version."""

    shelter_activation_id: str = Field(
        default="",
        description="EOC business identity for the activation.",
    )
    activation_version: int = Field(
        default=1,
        ge=1,
        description="Integer version starting at 1; the highest version under an ID is current.",
    )
    supersedes_shelter_activation_id: Optional[str] = Field(
        default=None,
        description="Prior activation ID for a reissue, or null when this version is not a reissue.",
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Prior highest activation version replaced by a reissue, or null when not a reissue.",
    )
    incident_id: str = Field(
        default="",
        description="Granite County operational incident identifier; no incident master record is required.",
    )
    shelter_site_id: str = Field(
        default="",
        description="Known county shelter site; SHL-02 is Granite Fairgrounds Exhibit Hall.",
    )
    requested_capacity: int = Field(
        default=0,
        ge=0,
        description="EOC-requested capacity in persons; not the shelter's declared operational capacity.",
    )
    opens_at: str = Field(
        default="",
        description="Planned opening time in ISO 8601 UTC; may be corrected by a later activation version.",
    )
    status: ActivationStatus = Field(
        default="ACTIVATION_REQUESTED",
        description="EOC activation status: ACTIVATION_REQUESTED, ACTIVE, CLOSED or CANCELLED.",
    )
    received_at: str = Field(
        default="",
        description="Local receipt time copied from current_time; local metadata, never on the wire.",
    )
    is_current: bool = Field(
        default=False,
        description="True when this is the highest version under its ID and, for a reissue, its named predecessor matches the highest received predecessor version.",
    )
    missing_predecessor: bool = Field(
        default=False,
        description="True when a reissue names an absent or non-highest predecessor version and therefore cannot be current yet.",
    )


class ShelterOperation(BaseModel):
    """Local record that the named shelter is open and operating under a specific activation version."""

    operation_id: str = Field(default="", description="Local operation identifier, not a wire ID.")
    shelter_activation_id: str = Field(
        default="", description="Activation ID under which the operation opened."
    )
    activation_version: int = Field(
        default=1, ge=1, description="Activation version used to open the operation."
    )
    incident_id: str = Field(default="", description="Incident copied from the opening activation.")
    shelter_site_id: str = Field(
        default="", description="Shelter site copied from the opening activation; must match."
    )
    opened_at: str = Field(default="", description="Actual opening time in ISO 8601 UTC.")
    capacity: int = Field(
        default=1,
        ge=1,
        description="Current declared operational capacity in persons; positive and never above the site planning capacity.",
    )
    shelter_manager: str = Field(
        default="", description="Local name or reference of the designated shelter manager."
    )
    status: OperationStatus = Field(default="OPEN", description="Local operation status: OPEN or CLOSED.")
    closed_at: Optional[str] = Field(
        default=None, description="Actual closure time in ISO 8601 UTC, or null while open."
    )


class ShelterOccupancyEntry(BaseModel):
    """Party-level check-in and check-out ledger row; ACTIVE party sizes sum to occupancy."""

    entry_id: str = Field(default="", description="Local entry identifier.")
    operation_id: str = Field(default="", description="Owning shelter operation.")
    party_reference: str = Field(
        default="", description="Local pseudonymous party label; not a shared person or patient ID."
    )
    party_size: int = Field(
        default=1, ge=1, description="Number of sheltered persons in the party; integer at least 1."
    )
    checked_in_at: str = Field(default="", description="Actual check-in time in ISO 8601 UTC.")
    checked_out_at: Optional[str] = Field(
        default=None, description="Actual check-out time in ISO 8601 UTC, or null while active."
    )
    destination: Optional[str] = Field(
        default=None, description="Optional departure destination, or null."
    )
    access_needs: bool = Field(
        default=False,
        description="Local accommodation flag; it does not create a wire medical-needs population field.",
    )
    pet_count: int = Field(
        default=0, ge=0, description="Local pet count; pets are excluded from wire occupancy."
    )
    status: EntryStatus = Field(
        default="ACTIVE", description="Local entry status: ACTIVE, CHECKED_OUT or VOIDED."
    )
    voided_at: Optional[str] = Field(
        default=None, description="Actual void time in ISO 8601 UTC, or null."
    )
    supersedes_entry_id: Optional[str] = Field(
        default=None, description="Original entry replaced by this correction, or null."
    )
    superseded_by_entry_id: Optional[str] = Field(
        default=None, description="Replacement entry created by a correction, or null."
    )


class ShelterStatusDraft(BaseModel):
    """Unsent staging record for a shelter-status wire; never visible to GraniteEOC until export."""

    draft_id: str = Field(default="", description="Local draft identifier.")
    operation_id: str = Field(
        default="", description="Local shelter operation supplying incident, site and capacity."
    )
    shelter_status_id: str = Field(default="", description="Intended status-wire business identity.")
    status_version: int = Field(
        default=1,
        ge=1,
        description="Intended status version: next version for an existing ID, or 1 for a new or reissued ID.",
    )
    supersedes_shelter_status_id: Optional[str] = Field(
        default=None, description="Prior status ID for a reissue, or null."
    )
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior highest status version for a reissue, or null."
    )
    incident_id: str = Field(default="", description="Incident copied from the operation.")
    shelter_activation_id: str = Field(
        default="", description="Received activation ID relied on for the observation."
    )
    shelter_activation_version: int = Field(
        default=1, ge=1, description="Received activation version relied on for the observation."
    )
    shelter_site_id: str = Field(default="", description="Shelter site copied from the operation.")
    occupancy: int = Field(
        default=0, ge=0, description="Derived sheltered-person count at status_effective_at."
    )
    capacity: int = Field(
        default=0, ge=0, description="Operation capacity copied at draft creation or update."
    )
    status_effective_at: str = Field(
        default="", description="Actual observation time in ISO 8601 UTC; fixed under a status ID."
    )
    status: ShelterStatus = Field(default="CURRENT", description="Intended wire status: CURRENT or RETIRED.")
    planned_successor_status_id: Optional[str] = Field(
        default=None,
        description="Local-only planned reissued status ID when a RETIRED draft has positive occupancy; null otherwise.",
    )
    created_at: str = Field(default="", description="Local draft creation time in ISO 8601 UTC.")
    updated_at: str = Field(default="", description="Local draft update time in ISO 8601 UTC.")


class ShelterStatusReport(BaseModel):
    """Immutable exported shelter-status wire version held for audit and correction."""

    shelter_status_id: str = Field(default="", description="Status-wire business identity.")
    status_version: int = Field(
        default=1, ge=1, description="Integer version starting at 1; highest under an ID is current."
    )
    supersedes_shelter_status_id: Optional[str] = Field(
        default=None, description="Prior status ID replaced by a reissue, or null."
    )
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior highest status version replaced by a reissue, or null."
    )
    incident_id: str = Field(default="", description="Incident fixed under the status ID.")
    shelter_activation_id: str = Field(
        default="", description="Activation ID fixed under the status ID."
    )
    shelter_activation_version: int = Field(
        default=1, ge=1, description="Activation version relied on for this observation."
    )
    shelter_site_id: str = Field(default="", description="Shelter site fixed under the status ID.")
    occupancy: int = Field(
        default=0, ge=0, description="Sheltered-person count at status_effective_at."
    )
    capacity: int = Field(default=0, ge=0, description="Declared operational capacity in persons.")
    status_effective_at: str = Field(
        default="", description="Actual observation time in ISO 8601 UTC; immutable under the status ID."
    )
    status: ShelterStatus = Field(
        default="CURRENT", description="Wire status: CURRENT or RETIRED; RETIRED is terminal under that ID."
    )
    operation_id: str = Field(
        default="", description="Local operation that produced this report; local metadata, not on the wire."
    )
    exported_at: str = Field(
        default="", description="Local export time in ISO 8601 UTC; local metadata, not on the wire."
    )
    is_current: bool = Field(
        default=False, description="True when this is the highest version under its status ID."
    )


class ShelterSite(BaseModel):
    """County-designated shelter facility reference record."""

    shelter_site_id: str = Field(
        default="", description="County shelter site identifier; SHL-02 is Granite Fairgrounds Exhibit Hall."
    )
    name: str = Field(default="", description="Display name of the shelter site.")
    planning_capacity: int = Field(
        default=0,
        ge=0,
        description="Local planning maximum in persons; declared operational capacity may be lower but may not exceed it.",
    )
    status: SiteStatus = Field(
        default="ACTIVE", description="Local site status: ACTIVE or INACTIVE; only ACTIVE sites may be opened."
    )


class AgencyRef(BaseModel):
    """Static display and validation catalog entry for a county agency ID."""

    agency_id: str = Field(default="", description="County agency identifier.")
    name: str = Field(default="", description="Agency display name.")
    workflow_role: WorkflowRole = Field(
        default="CONTEXT",
        description="Role in this member: activation producer, status recipient, operator, or context only.",
    )


def _default_shelter_sites() -> Dict[str, ShelterSite]:
    """Seed the local shelter-site catalog; SHL-02 is the fixed shared site."""
    return {
        "SHL-02": ShelterSite(
            shelter_site_id="SHL-02",
            name="Granite Fairgrounds Exhibit Hall",
            planning_capacity=120,
            status="ACTIVE",
        )
    }


def _default_agencies() -> Dict[str, AgencyRef]:
    """Seed the county agency catalog."""
    return {
        "GCEOC": AgencyRef(
            agency_id="GCEOC",
            name="Granite County Emergency Operations Center",
            workflow_role="ACTIVATION_PRODUCER_STATUS_RECIPIENT",
        ),
        "GCSHL": AgencyRef(
            agency_id="GCSHL",
            name="Granite County Shelter Team",
            workflow_role="OPERATOR",
        ),
        "GCC911": AgencyRef(
            agency_id="GCC911",
            name="Granite County 911 Communications",
            workflow_role="CONTEXT",
        ),
        "GNFD": AgencyRef(
            agency_id="GNFD",
            name="Granite Fire Rescue District",
            workflow_role="CONTEXT",
        ),
        "GCEMS": AgencyRef(
            agency_id="GCEMS",
            name="Granite Ambulance Service",
            workflow_role="CONTEXT",
        ),
        "GCRD": AgencyRef(
            agency_id="GCRD",
            name="Granite County Road Department",
            workflow_role="CONTEXT",
        ),
        "GRMC": AgencyRef(
            agency_id="GRMC",
            name="Granite Regional Medical Center",
            workflow_role="CONTEXT",
        ),
    }


class GraniteShelterState(BaseModel):
    """Complete GraniteShelter state."""

    current_time: str = Field(
        default="2026-07-20T14:06:00+00:00",
        description="Current instant in ISO 8601 UTC, owned by the runtime; tools read it and never advance it.",
    )
    received_activations: Dict[str, ReceivedShelterActivation] = Field(
        default_factory=dict,
        description="Received EOC shelter-activation wire versions keyed by '<shelter_activation_id>:v<activation_version>'.",
    )
    shelter_operations: Dict[str, ShelterOperation] = Field(
        default_factory=dict, description="Local shelter operations keyed by operation_id."
    )
    occupancy_entries: Dict[str, ShelterOccupancyEntry] = Field(
        default_factory=dict, description="Party-level occupancy ledger keyed by entry_id."
    )
    status_drafts: Dict[str, ShelterStatusDraft] = Field(
        default_factory=dict, description="Unsent shelter-status drafts keyed by draft_id."
    )
    status_reports: Dict[str, ShelterStatusReport] = Field(
        default_factory=dict,
        description="Exported shelter-status wire versions keyed by '<shelter_status_id>:v<status_version>'.",
    )
    shelter_sites: Dict[str, ShelterSite] = Field(
        default_factory=_default_shelter_sites, description="Local shelter-site catalog keyed by shelter_site_id."
    )
    agency_refs: Dict[str, AgencyRef] = Field(
        default_factory=_default_agencies, description="County agency catalog keyed by agency_id."
    )
    operation_seq: int = Field(default=0, ge=0, description="Last issued local operation number.")
    entry_seq: int = Field(default=0, ge=0, description="Last issued local occupancy entry number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued local status draft number.")


DATABASE_SCHEMA = [
    ReceivedShelterActivation,
    ShelterOperation,
    ShelterOccupancyEntry,
    ShelterStatusDraft,
    ShelterStatusReport,
    ShelterSite,
    AgencyRef,
    GraniteShelterState,
]


AUTHORING_POLICY = {
    "seed": [
        "/received_activations",
        "/shelter_operations",
        "/occupancy_entries",
        "/status_reports",
        "/status_drafts",
        "/shelter_sites",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/operation_seq",
        "/entry_seq",
        "/draft_seq",
    ],
    "collections": {
        "/shelter_operations": {"key": "operation_id", "counter": "/operation_seq", "counter_offset": 0},
        "/occupancy_entries": {"key": "entry_id", "counter": "/entry_seq", "counter_offset": 0},
        "/status_drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_offset": 0},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links and committed history for Seed/Advance authoring."""
    operations = after.get("shelter_operations") or {}
    activations = after.get("received_activations") or {}
    entries = after.get("occupancy_entries") or {}
    drafts = after.get("status_drafts") or {}
    reports = after.get("status_reports") or {}

    def activation_of(activation_id, activation_version):
        return activations.get(f"{activation_id}:v{activation_version}")

    active_by_operation: Dict[str, int] = {}
    for entry_id, entry in entries.items():
        operation = operations.get(entry.get("operation_id"))
        if operation is None:
            raise ValueError(
                f"occupancy entry {entry_id} names unknown operation_id "
                f"{entry.get('operation_id')!r}; accepted values are existing operation_id values"
            )
        if entry.get("status") == "ACTIVE":
            active_by_operation[entry["operation_id"]] = (
                active_by_operation.get(entry["operation_id"], 0) + int(entry.get("party_size", 0))
            )

    for operation_id, operation in operations.items():
        activation = activation_of(
            operation.get("shelter_activation_id"), operation.get("activation_version")
        )
        if activation is None:
            raise ValueError(
                f"operation {operation_id} cites missing activation "
                f"{operation.get('shelter_activation_id')!r} v{operation.get('activation_version')!r}; "
                f"author that received activation first"
            )
        if activation.get("incident_id") != operation.get("incident_id"):
            raise ValueError(
                f"operation {operation_id} incident_id {operation.get('incident_id')!r} must equal the "
                f"opening activation incident_id {activation.get('incident_id')!r}"
            )
        if activation.get("shelter_site_id") != operation.get("shelter_site_id"):
            raise ValueError(
                f"operation {operation_id} shelter_site_id {operation.get('shelter_site_id')!r} must equal "
                f"the opening activation shelter_site_id {activation.get('shelter_site_id')!r}"
            )
        if operation.get("status") == "CLOSED" and active_by_operation.get(operation_id, 0) > 0:
            raise ValueError(
                f"operation {operation_id} is CLOSED while {active_by_operation[operation_id]} person(s) "
                f"remain ACTIVE; close only at zero active occupancy"
            )

    for record_id, report in reports.items():
        activation = activation_of(
            report.get("shelter_activation_id"), report.get("shelter_activation_version")
        )
        if activation is None:
            raise ValueError(
                f"status report {record_id} cites missing activation "
                f"{report.get('shelter_activation_id')!r} v{report.get('shelter_activation_version')!r}"
            )
        if (
            activation.get("incident_id") != report.get("incident_id")
            or activation.get("shelter_site_id") != report.get("shelter_site_id")
        ):
            raise ValueError(
                f"status report {record_id} incident_id/shelter_site_id must equal activation "
                f"{activation.get('shelter_activation_id')!r} v{activation.get('shelter_activation_version')!r}"
            )
        operation = operations.get(report.get("operation_id"))
        if operation is None or operation.get("incident_id") != report.get("incident_id"):
            raise ValueError(
                f"status report {record_id} operation_id {report.get('operation_id')!r} must reference an "
                f"operation on incident {report.get('incident_id')!r}"
            )

    for draft_id, draft in drafts.items():
        activation = activation_of(
            draft.get("shelter_activation_id"), draft.get("shelter_activation_version")
        )
        if activation is None:
            raise ValueError(
                f"status draft {draft_id} cites missing activation "
                f"{draft.get('shelter_activation_id')!r} v{draft.get('shelter_activation_version')!r}"
            )
        if (
            activation.get("incident_id") != draft.get("incident_id")
            or activation.get("shelter_site_id") != draft.get("shelter_site_id")
        ):
            raise ValueError(
                f"status draft {draft_id} incident_id/shelter_site_id must equal activation "
                f"{activation.get('shelter_activation_id')!r} v{draft.get('shelter_activation_version')!r}"
            )
        operation = operations.get(draft.get("operation_id"))
        if operation is None or operation.get("incident_id") != draft.get("incident_id"):
            raise ValueError(
                f"status draft {draft_id} operation_id {draft.get('operation_id')!r} must reference an "
                f"operation on incident {draft.get('incident_id')!r}"
            )

    for key, record in (before.get("received_activations") or {}).items():
        current = activations.get(key)
        if current is None:
            raise ValueError(f"received activation {key} is committed history and cannot be removed")
        for field, value in record.items():
            if field in ("is_current", "missing_predecessor"):
                continue
            if current.get(field) != value:
                raise ValueError(
                    f"received activation {key} field {field} is immutable wire history; "
                    f"received {value!r}, replacement keeps {current.get(field)!r}"
                )

    for key, record in (before.get("status_reports") or {}).items():
        current = reports.get(key)
        if current is None:
            raise ValueError(f"status report {key} is committed history and cannot be removed")
        for field, value in record.items():
            if field == "is_current":
                continue
            if current.get(field) != value:
                raise ValueError(
                    f"status report {key} field {field} is immutable exported wire history; "
                    f"exported {value!r}, replacement keeps {current.get(field)!r}"
                )


class GraniteShelter:
    """Granite County Shelter Team coordinator environment."""

    def __init__(self, config: dict):
        self.config = GraniteShelterState(**config)

    # ------------------------------------------------------------------
    # internal helpers (never agent facing)
    # ------------------------------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _alloc_id(self, kind: str, collection: Dict[str, BaseModel]) -> str:
        seq_attr = {"OP": "operation_seq", "OE": "entry_seq", "SD": "draft_seq"}[kind]
        year = self._now().year
        seq = int(getattr(self.config, seq_attr))
        while True:
            seq += 1
            candidate = f"{kind}-{year}-{seq:04d}"
            if candidate not in collection:
                break
        setattr(self.config, seq_attr, seq)
        return candidate

    def _activation_rows(self) -> List[ReceivedShelterActivation]:
        return [self.config.received_activations[key] for key in sorted(self.config.received_activations)]

    def _activation(self, activation_id: str, version: int) -> Optional[ReceivedShelterActivation]:
        for record in self._activation_rows():
            if record.shelter_activation_id == activation_id and record.activation_version == version:
                return record
        return None

    def _max_activation_version(self, activation_id: str) -> Optional[int]:
        versions = [
            record.activation_version
            for record in self._activation_rows()
            if record.shelter_activation_id == activation_id
        ]
        return max(versions) if versions else None

    def _current_activation(self, activation_id: str) -> Optional[ReceivedShelterActivation]:
        for record in self._activation_rows():
            if record.shelter_activation_id == activation_id and record.is_current:
                return record
        return None

    def _refresh_activation_currentness(self) -> None:
        for record in self._activation_rows():
            highest = self._max_activation_version(record.shelter_activation_id)
            is_highest = highest is not None and record.activation_version == highest
            predecessor_ok = True
            if record.supersedes_shelter_activation_id is not None:
                predecessor_highest = self._max_activation_version(record.supersedes_shelter_activation_id)
                predecessor_ok = (
                    predecessor_highest is not None and predecessor_highest == record.supersedes_version
                )
            record.is_current = bool(is_highest and predecessor_ok)
            record.missing_predecessor = bool(
                record.supersedes_shelter_activation_id is not None and not predecessor_ok
            )

    def _activation_wire(self, record: ReceivedShelterActivation) -> dict:
        return {
            "shelter_activation_id": record.shelter_activation_id,
            "activation_version": record.activation_version,
            "supersedes_shelter_activation_id": record.supersedes_shelter_activation_id,
            "supersedes_version": record.supersedes_version,
            "incident_id": record.incident_id,
            "shelter_site_id": record.shelter_site_id,
            "requested_capacity": record.requested_capacity,
            "opens_at": record.opens_at,
            "status": record.status,
        }

    def _activation_out(self, record: ReceivedShelterActivation) -> dict:
        data = self._activation_wire(record)
        data["received_at"] = record.received_at
        data["is_current"] = record.is_current
        data["missing_predecessor"] = record.missing_predecessor
        return data

    def _status_rows(self) -> List[ShelterStatusReport]:
        return [self.config.status_reports[key] for key in sorted(self.config.status_reports)]

    def _status_report(self, status_id: str, version: int) -> Optional[ShelterStatusReport]:
        for record in self._status_rows():
            if record.shelter_status_id == status_id and record.status_version == version:
                return record
        return None

    def _max_status_version(self, status_id: str) -> Optional[int]:
        versions = [
            record.status_version
            for record in self._status_rows()
            if record.shelter_status_id == status_id
        ]
        return max(versions) if versions else None

    def _current_status_report(self, status_id: str) -> Optional[ShelterStatusReport]:
        highest = self._max_status_version(status_id)
        if highest is None:
            return None
        return self._status_report(status_id, highest)

    def _operation(self, operation_id: str) -> ShelterOperation:
        operation = self.config.shelter_operations.get(operation_id)
        if operation is None:
            raise ToolError(
                "UNKNOWN_OPERATION",
                f"no local operation {operation_id!r}; list_shelter_operations returns the operation_id values "
                "available in this workspace",
                "operation_id",
            )
        return operation

    def _active_occupancy(self, operation_id: str) -> int:
        total = 0
        for entry in self.config.occupancy_entries.values():
            if entry.operation_id == operation_id and entry.status == "ACTIVE":
                total += entry.party_size
        return total

    def _site_open_operations(self, site_id: str) -> List[ShelterOperation]:
        """Every OPEN operation drawing on one shelter site's planning capacity, in stable order."""
        return [
            self.config.shelter_operations[key]
            for key in sorted(self.config.shelter_operations)
            if self.config.shelter_operations[key].status == "OPEN"
            and self.config.shelter_operations[key].shelter_site_id == site_id
        ]

    def _site_open_occupancy(self, site_id: str) -> int:
        """Active occupants summed over every OPEN operation at one shelter site."""
        return sum(
            self._active_occupancy(operation.operation_id)
            for operation in self._site_open_operations(site_id)
        )

    def _site_declared_capacity(
        self, site_id: str, exclude_operation_id: Optional[str] = None
    ) -> int:
        """Declared capacities summed over OPEN operations at a site, optionally excluding one."""
        return sum(
            operation.capacity
            for operation in self._site_open_operations(site_id)
            if operation.operation_id != exclude_operation_id
        )

    def _current_reissue_of(self, activation_id: str) -> Optional[ReceivedShelterActivation]:
        """Return the current reissue that replaces activation_id, when one has been received."""
        highest = self._max_activation_version(activation_id)
        if highest is None:
            return None
        for record in self._activation_rows():
            if not record.is_current:
                continue
            if record.supersedes_shelter_activation_id != activation_id:
                continue
            if record.supersedes_version == highest:
                return record
        return None

    def _occupancy_at(self, operation_id: str, moment: datetime) -> int:
        total = 0
        for entry in self.config.occupancy_entries.values():
            if entry.operation_id != operation_id or entry.status == "VOIDED":
                continue
            checked_in = _parse_ts(entry.checked_in_at, "checked_in_at")
            if checked_in > moment:
                continue
            if entry.checked_out_at is not None:
                checked_out = _parse_ts(entry.checked_out_at, "checked_out_at")
                if checked_out <= moment:
                    continue
            total += entry.party_size
        return total

    def _operation_out(self, operation: ShelterOperation) -> dict:
        return {
            "operation_id": operation.operation_id,
            "shelter_activation_id": operation.shelter_activation_id,
            "activation_version": operation.activation_version,
            "incident_id": operation.incident_id,
            "shelter_site_id": operation.shelter_site_id,
            "opened_at": operation.opened_at,
            "capacity": operation.capacity,
            "shelter_manager": operation.shelter_manager,
            "status": operation.status,
            "closed_at": operation.closed_at,
        }

    def _entry_out(self, entry: ShelterOccupancyEntry) -> dict:
        return {
            "entry_id": entry.entry_id,
            "operation_id": entry.operation_id,
            "party_reference": entry.party_reference,
            "party_size": entry.party_size,
            "checked_in_at": entry.checked_in_at,
            "checked_out_at": entry.checked_out_at,
            "destination": entry.destination,
            "access_needs": entry.access_needs,
            "pet_count": entry.pet_count,
            "status": entry.status,
            "voided_at": entry.voided_at,
            "supersedes_entry_id": entry.supersedes_entry_id,
            "superseded_by_entry_id": entry.superseded_by_entry_id,
        }

    def _draft_out(self, draft: ShelterStatusDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "operation_id": draft.operation_id,
            "shelter_status_id": draft.shelter_status_id,
            "status_version": draft.status_version,
            "supersedes_shelter_status_id": draft.supersedes_shelter_status_id,
            "supersedes_version": draft.supersedes_version,
            "incident_id": draft.incident_id,
            "shelter_activation_id": draft.shelter_activation_id,
            "shelter_activation_version": draft.shelter_activation_version,
            "shelter_site_id": draft.shelter_site_id,
            "occupancy": draft.occupancy,
            "capacity": draft.capacity,
            "status_effective_at": draft.status_effective_at,
            "status": draft.status,
            "planned_successor_status_id": draft.planned_successor_status_id,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _status_wire(self, report: ShelterStatusReport) -> dict:
        return {
            "shelter_status_id": report.shelter_status_id,
            "status_version": report.status_version,
            "supersedes_shelter_status_id": report.supersedes_shelter_status_id,
            "supersedes_version": report.supersedes_version,
            "incident_id": report.incident_id,
            "shelter_activation_id": report.shelter_activation_id,
            "shelter_activation_version": report.shelter_activation_version,
            "shelter_site_id": report.shelter_site_id,
            "occupancy": report.occupancy,
            "capacity": report.capacity,
            "status_effective_at": report.status_effective_at,
            "status": report.status,
        }

    def _status_report_out(self, report: ShelterStatusReport) -> dict:
        data = self._status_wire(report)
        data["operation_id"] = report.operation_id
        data["is_current"] = report.is_current
        data["exported_at"] = report.exported_at
        stale = False
        operation = self.config.shelter_operations.get(report.operation_id)
        if operation is not None:
            derived = self._occupancy_at(
                report.operation_id, _parse_ts(report.status_effective_at, "status_effective_at")
            )
            stale = derived != report.occupancy
        data["stale_occupancy"] = stale
        return data

    def _validate_status_identity(
        self,
        operation: ShelterOperation,
        status_id: str,
        supersedes_id: Optional[str],
        supersedes_version: Optional[int],
        activation: ReceivedShelterActivation,
        effective_at: datetime,
        status: str,
        planned_successor: Optional[str],
        occupancy: int,
    ) -> int:
        """Re-check status ID identity rules and return the version this write must use."""
        highest = self._max_status_version(status_id)
        if highest is not None:
            current = self._current_status_report(status_id)
            if current.status == "RETIRED":
                raise ToolError(
                    "STATUS_ID_RETIRED",
                    f"shelter_status_id {status_id} is RETIRED at version {current.status_version} and RETIRED "
                    f"is terminal under an ID; reissue a new status ID at version 1 naming "
                    f"{status_id} and version {current.status_version}",
                    "shelter_status_id",
                )
            if supersedes_id is not None or supersedes_version is not None:
                raise ToolError(
                    "INVALID_SUPERSEDES",
                    f"same-ID versions of {status_id} keep the ID and increment status_version to "
                    f"{current.status_version + 1}; supersedes fields must be null",
                    "supersedes_shelter_status_id",
                )
            if current.incident_id != operation.incident_id or current.shelter_site_id != operation.shelter_site_id:
                raise ToolError(
                    "STATUS_IDENTITY_FIXED",
                    f"shelter_status_id {status_id} fixes incident_id {current.incident_id!r} and "
                    f"shelter_site_id {current.shelter_site_id!r}, which do not match operation "
                    f"{operation.operation_id}",
                    "shelter_status_id",
                )
            if current.shelter_activation_id != activation.shelter_activation_id:
                raise ToolError(
                    "STATUS_IDENTITY_FIXED",
                    f"shelter_status_id {status_id} fixes shelter_activation_id "
                    f"{current.shelter_activation_id!r}; a changed activation ID requires retiring "
                    f"{status_id} v{current.status_version} and reissuing a new status ID at version 1",
                    "shelter_activation_id",
                )
            if _parse_ts(current.status_effective_at, "status_effective_at") != effective_at:
                raise ToolError(
                    "STATUS_IDENTITY_FIXED",
                    f"shelter_status_id {status_id} fixes status_effective_at {current.status_effective_at!r}; "
                    f"a corrected effective time requires retiring {status_id} v{current.status_version} and "
                    f"reissuing a new status ID at version 1 naming that ID and version",
                    "status_effective_at",
                )
            version = current.status_version + 1
        else:
            if supersedes_id is None and supersedes_version is None:
                if not activation.is_current or activation.missing_predecessor:
                    raise ToolError(
                        "ACTIVATION_NOT_CURRENT",
                        f"a new status series must cite the current activation version; "
                        f"{activation.shelter_activation_id} v{activation.activation_version} is not current",
                        "shelter_activation_version",
                    )
                version = 1
            else:
                if supersedes_id is None or supersedes_version is None:
                    raise ToolError(
                        "INVALID_SUPERSEDES",
                        "supersedes_shelter_status_id and supersedes_version must both be set or both be null",
                        "supersedes_version",
                    )
                if supersedes_id == status_id:
                    raise ToolError(
                        "INVALID_SUPERSEDES",
                        f"a reissue must use a new shelter_status_id; {status_id} already carries the retired "
                        "series and cannot be revived",
                        "supersedes_shelter_status_id",
                    )
                predecessor_highest = self._max_status_version(supersedes_id)
                if predecessor_highest is None:
                    raise ToolError(
                        "UNKNOWN_PREDECESSOR",
                        f"supersedes_shelter_status_id {supersedes_id!r} has no exported version in this "
                        "workspace; a reissue names an existing retired status ID",
                        "supersedes_shelter_status_id",
                    )
                if supersedes_version != predecessor_highest:
                    raise ToolError(
                        "INVALID_SUPERSEDES",
                        f"supersedes_version must equal the highest version {predecessor_highest} of "
                        f"{supersedes_id}",
                        "supersedes_version",
                    )
                predecessor = self._status_report(supersedes_id, predecessor_highest)
                if predecessor.status != "RETIRED":
                    raise ToolError(
                        "PREDECESSOR_NOT_RETIRED",
                        f"{supersedes_id} v{predecessor_highest} is {predecessor.status}; retire it with a "
                        "RETIRED version before reissuing under a new status ID",
                        "supersedes_shelter_status_id",
                    )
                changed = (
                    predecessor.incident_id != operation.incident_id
                    or predecessor.shelter_activation_id != activation.shelter_activation_id
                    or predecessor.shelter_site_id != operation.shelter_site_id
                    or _parse_ts(predecessor.status_effective_at, "status_effective_at") != effective_at
                )
                if not changed:
                    raise ToolError(
                        "REISSUE_UNCHANGED",
                        f"a reissue of {supersedes_id} v{predecessor_highest} must change at least one of "
                        "incident_id, shelter_activation_id, shelter_site_id or status_effective_at",
                        "supersedes_shelter_status_id",
                    )
                version = 1

        if status == "RETIRED":
            if occupancy > 0 and planned_successor is None:
                raise ToolError(
                    "SUCCESSOR_REQUIRED",
                    f"a RETIRED version carrying occupancy {occupancy} must name planned_successor_status_id "
                    "for the reissued status ID that will publish the corrected current value",
                    "planned_successor_status_id",
                )
        elif planned_successor is not None:
            raise ToolError(
                "INVALID_SUCCESSOR",
                "planned_successor_status_id is only used when status is RETIRED with positive occupancy",
                "planned_successor_status_id",
            )
        if planned_successor is not None and planned_successor == status_id:
            raise ToolError(
                "INVALID_SUCCESSOR",
                f"planned_successor_status_id must be a new status ID, not {status_id}; RETIRED is terminal "
                "under an ID",
                "planned_successor_status_id",
            )
        return version

    # ------------------------------------------------------------------
    # tools: receive and read activations
    # ------------------------------------------------------------------

    @tool
    def import_shelter_activation(
        self,
        shelter_activation_id: str,
        activation_version: int,
        supersedes_shelter_activation_id: Optional[str],
        supersedes_version: Optional[int],
        incident_id: str,
        shelter_site_id: str,
        requested_capacity: int,
        opens_at: str,
        status: ActivationStatus,
    ) -> dict:
        """Import one EOC shelter-activation wire version into the local store.

        Validates before any write: the site must be a known ACTIVE county shelter site, the two
        supersedes fields are set as a pair or both null, and a reissue uses a new activation ID at
        version 1. Versions of one activation ID keep incident_id and shelter_site_id fixed.
        Currentness is recomputed for every stored version: the highest version under an ID is
        current, and a reissue is current only when its named predecessor matches the highest
        received version of that predecessor ID. This tool never opens or closes a shelter.

        Args:
            shelter_activation_id: EOC activation business identity, for example SA-2026-0014.
            activation_version: Integer version starting at 1.
            supersedes_shelter_activation_id: Prior activation ID for a reissue, or null.
            supersedes_version: Prior activation version replaced by the reissue, or null.
            incident_id: Granite County operational incident identifier.
            shelter_site_id: Known ACTIVE county shelter site; SHL-02 is Granite Fairgrounds Exhibit Hall.
            requested_capacity: EOC-requested capacity in persons, a non-negative integer.
            opens_at: Planned opening time as an ISO 8601 UTC timestamp.
            status: EOC activation status: ACTIVATION_REQUESTED, ACTIVE, CLOSED or CANCELLED.

        Returns:
            The stored record with all wire keys plus received_at, is_current and
            missing_predecessor. An exact duplicate or an illegal same-version rewrite returns
            {"success": false, "error": {...}} and writes nothing.
        """
        try:
            activation_id = _require_text(shelter_activation_id, "shelter_activation_id")
            version = _require_int(activation_version, "activation_version", 1)
            incident = _require_text(incident_id, "incident_id")
            site_id = _require_text(shelter_site_id, "shelter_site_id")
            capacity = _require_int(requested_capacity, "requested_capacity", 0)
            _parse_ts(opens_at, "opens_at")
            if status not in ACTIVATION_STATUSES:
                raise ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(ACTIVATION_STATUSES)}; received {status!r}",
                    "status",
                )
            supersedes_id = supersedes_shelter_activation_id
            supersedes_ver = supersedes_version
            if (supersedes_id is None) != (supersedes_ver is None):
                raise ToolError(
                    "INVALID_SUPERSEDES",
                    "supersedes_shelter_activation_id and supersedes_version must both be set or both be null",
                    "supersedes_version",
                )
            if supersedes_id is not None:
                supersedes_id = _require_text(supersedes_id, "supersedes_shelter_activation_id")
                supersedes_ver = _require_int(supersedes_ver, "supersedes_version", 1)
                if supersedes_id == activation_id:
                    raise ToolError(
                        "INVALID_SUPERSEDES",
                        f"a reissue must use a new shelter_activation_id; same-ID corrections keep "
                        f"{activation_id} and increment activation_version",
                        "supersedes_shelter_activation_id",
                    )
                if version != 1:
                    raise ToolError(
                        "INVALID_SUPERSEDES",
                        "a reissue is issued at activation_version 1 naming the prior ID and version; a "
                        "later same-ID correction of the reissue keeps the new ID with supersedes fields null",
                        "activation_version",
                    )
            site = self.config.shelter_sites.get(site_id)
            if site is None or site.status != "ACTIVE":
                raise ToolError(
                    "UNKNOWN_SHELTER_SITE",
                    f"shelter_site_id must be a known ACTIVE county shelter site; received {site_id!r}",
                    "shelter_site_id",
                )

            wire = {
                "shelter_activation_id": activation_id,
                "activation_version": version,
                "supersedes_shelter_activation_id": supersedes_id,
                "supersedes_version": supersedes_ver,
                "incident_id": incident,
                "shelter_site_id": site_id,
                "requested_capacity": capacity,
                "opens_at": opens_at,
                "status": status,
            }

            existing = self._activation(activation_id, version)
            if existing is not None:
                if self._activation_wire(existing) == wire:
                    raise ToolError(
                        "DUPLICATE_ACTIVATION",
                        f"activation {activation_id} v{version} is already stored with identical values; "
                        "the next legal wire is a higher version or a new reissued ID",
                        "activation_version",
                    )
                raise ToolError(
                    "ILLEGAL_REVISION",
                    f"activation {activation_id} v{version} is already stored with different values; a "
                    "correction increments activation_version",
                    "activation_version",
                )

            for record in self._activation_rows():
                if record.shelter_activation_id != activation_id:
                    continue
                if record.incident_id != incident:
                    raise ToolError(
                        "IMMUTABLE_IDENTITY",
                        f"shelter_activation_id {activation_id} fixes incident_id {record.incident_id!r}; a "
                        "corrected incident requires a new activation ID at version 1 naming this ID and version "
                        "in the supersedes fields",
                        "incident_id",
                    )
                if record.shelter_site_id != site_id:
                    raise ToolError(
                        "IMMUTABLE_IDENTITY",
                        f"shelter_activation_id {activation_id} fixes shelter_site_id "
                        f"{record.shelter_site_id!r}; a corrected site requires a new activation ID at version 1 "
                        "naming this ID and version in the supersedes fields",
                        "shelter_site_id",
                    )

            record = ReceivedShelterActivation(
                **wire,
                received_at=self.config.current_time,
                is_current=False,
                missing_predecessor=False,
            )
            self.config.received_activations[f"{activation_id}:v{version}"] = record
            self._refresh_activation_currentness()
            return self._activation_out(record)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_shelter_activations(
        self,
        shelter_activation_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        shelter_site_id: Optional[str] = None,
        status: Optional[ActivationStatus] = None,
    ) -> dict:
        """List every received activation version with currentness and predecessor state.

        Filters are optional and combine with AND. Rows are ordered by shelter_activation_id and
        then newest version first. Read only: no receipt, currentness flag or other state changes.

        Args:
            shelter_activation_id: Exact activation ID filter.
            incident_id: Exact incident ID filter.
            shelter_site_id: Exact shelter site ID filter.
            status: Wire activation status filter.

        Returns:
            {"activations": [...], "count": n} where each row carries every wire key plus
            received_at, is_current and missing_predecessor; feed a current row's
            shelter_activation_id and activation_version to open_shelter.
        """
        try:
            if shelter_activation_id is not None:
                shelter_activation_id = _require_text(shelter_activation_id, "shelter_activation_id")
            if incident_id is not None:
                incident_id = _require_text(incident_id, "incident_id")
            if shelter_site_id is not None:
                shelter_site_id = _require_text(shelter_site_id, "shelter_site_id")
            if status is not None and status not in ACTIVATION_STATUSES:
                raise ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(ACTIVATION_STATUSES)}; received {status!r}",
                    "status",
                )
            rows = []
            for record in sorted(
                self.config.received_activations.values(),
                key=lambda r: (r.shelter_activation_id, -r.activation_version),
            ):
                if shelter_activation_id is not None and record.shelter_activation_id != shelter_activation_id:
                    continue
                if incident_id is not None and record.incident_id != incident_id:
                    continue
                if shelter_site_id is not None and record.shelter_site_id != shelter_site_id:
                    continue
                if status is not None and record.status != status:
                    continue
                rows.append(self._activation_out(record))
            return {"activations": rows, "count": len(rows)}
        except ToolError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # tools: open and operate
    # ------------------------------------------------------------------

    @tool
    def open_shelter(
        self,
        shelter_activation_id: str,
        activation_version: int,
        opened_at: str,
        capacity: int,
        shelter_manager: str,
    ) -> dict:
        """Open the local shelter operation from a current, complete EOC activation version.

        The cited activation version must be current under its ID with no missing predecessor, must
        not itself have been replaced by a current reissue, and its status must be
        ACTIVATION_REQUESTED or ACTIVE. The site must be a known ACTIVE county shelter site and no
        other operation may already be OPEN at that site, because only one operation at a time may
        draw on the site planning capacity. capacity must be a positive integer no greater than the
        site planning capacity, and opened_at must be an actual time at or after the activation
        receipt and not after current_time. Opening before the activation's planned opens_at is
        allowed locally and reported by list_shelter_operations. No wire is emitted and the EOC
        activation status is untouched.

        Args:
            shelter_activation_id: Current activation ID to open under.
            activation_version: Current activation version to open under.
            opened_at: Actual opening time in ISO 8601 UTC.
            capacity: Declared operational capacity in persons; positive, at most the site planning capacity.
            shelter_manager: Local name or reference of the designated shelter manager.

        Returns:
            The created operation record including operation_id, incident_id, shelter_site_id,
            capacity, status OPEN and closed_at null; operation_id feeds every occupancy and
            status-draft call.
        """
        try:
            activation_id = _require_text(shelter_activation_id, "shelter_activation_id")
            version = _require_int(activation_version, "activation_version", 1)
            cap = _require_int(capacity, "capacity", 1)
            manager = _require_text(shelter_manager, "shelter_manager")
            opened = _parse_ts(opened_at, "opened_at")

            activation = self._activation(activation_id, version)
            if activation is None:
                raise ToolError(
                    "UNKNOWN_ACTIVATION_VERSION",
                    f"activation {activation_id} v{version} has not been received; "
                    "list_shelter_activations shows every received version",
                    "activation_version",
                )
            if not activation.is_current or activation.missing_predecessor:
                raise ToolError(
                    "ACTIVATION_NOT_CURRENT",
                    f"activation {activation_id} v{version} is not the current version under its ID; "
                    "open under the version list_shelter_activations reports as is_current",
                    "activation_version",
                )
            reissue = self._current_reissue_of(activation_id)
            if reissue is not None:
                raise ToolError(
                    "ACTIVATION_SUPERSEDED",
                    f"activation {activation_id} v{version} has been replaced by current reissue "
                    f"{reissue.shelter_activation_id} v{reissue.activation_version}, which supersedes "
                    f"{activation_id} v{reissue.supersedes_version}; open under the current reissue",
                    "shelter_activation_id",
                )
            if activation.status not in ("ACTIVATION_REQUESTED", "ACTIVE"):
                raise ToolError(
                    "ACTIVATION_NOT_OPENABLE",
                    f"activation {activation_id} v{version} is {activation.status}; only "
                    "ACTIVATION_REQUESTED or ACTIVE authorizes opening",
                    "status",
                )
            site = self.config.shelter_sites.get(activation.shelter_site_id)
            if site is None or site.status != "ACTIVE":
                raise ToolError(
                    "SHELTER_SITE_INACTIVE",
                    f"shelter site {activation.shelter_site_id!r} is unknown or INACTIVE and cannot be opened",
                    "shelter_site_id",
                )
            if cap > site.planning_capacity:
                raise ToolError(
                    "CAPACITY_EXCEEDS_PLANNING_LIMIT",
                    f"capacity {cap} exceeds the planning capacity {site.planning_capacity} of "
                    f"{site.shelter_site_id}",
                    "capacity",
                )
            for operation in self._site_open_operations(activation.shelter_site_id):
                if operation.shelter_activation_id == activation_id:
                    raise ToolError(
                        "OPERATION_ALREADY_OPEN",
                        f"operation {operation.operation_id} is already open for activation "
                        f"{activation_id} at {activation.shelter_site_id}; use that operation or close it first",
                        "shelter_activation_id",
                    )
                raise ToolError(
                    "SITE_OPERATION_ALREADY_OPEN",
                    f"shelter site {activation.shelter_site_id} already carries OPEN operation "
                    f"{operation.operation_id} under activation {operation.shelter_activation_id} "
                    f"v{operation.activation_version}; only one operation may draw on the site planning "
                    "capacity, so close that operation at zero occupancy and export its final RETIRED "
                    "status before opening another",
                    "shelter_activation_id",
                )
            if opened < _parse_ts(activation.received_at, "received_at"):
                raise ToolError(
                    "INVALID_OPENED_AT",
                    f"opened_at must be at or after the activation receipt {activation.received_at!r}",
                    "opened_at",
                )
            if opened > self._now():
                raise ToolError(
                    "FUTURE_OPENED_AT",
                    f"opened_at must not be after current_time {self.config.current_time!r}",
                    "opened_at",
                )

            operation_id = self._alloc_id("OP", self.config.shelter_operations)
            operation = ShelterOperation(
                operation_id=operation_id,
                shelter_activation_id=activation.shelter_activation_id,
                activation_version=activation.activation_version,
                incident_id=activation.incident_id,
                shelter_site_id=activation.shelter_site_id,
                opened_at=opened_at,
                capacity=cap,
                shelter_manager=manager,
                status="OPEN",
                closed_at=None,
            )
            self.config.shelter_operations[operation_id] = operation
            return self._operation_out(operation)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def change_shelter_capacity(self, operation_id: str, capacity: int) -> dict:
        """Set a new declared operational capacity on an open shelter operation.

        Requires an OPEN operation. capacity must be a positive integer no greater than the site
        planning capacity, and capacity plus the capacities already declared by any other OPEN
        operation at the same site may not exceed that planning capacity. Lowering it below current
        occupancy is allowed and leaves check-ins refused until capacity is sufficient. Any unsent
        status draft for the operation becomes stale: export_shelter_status refuses until the draft
        is updated or discarded.

        Args:
            operation_id: Local operation ID to update.
            capacity: New declared operational capacity in persons; at most the site planning capacity.

        Returns:
            The updated operation record with the new capacity and its current occupancy state
            available from list_shelter_operations.
        """
        try:
            operation_key = _require_text(operation_id, "operation_id")
            cap = _require_int(capacity, "capacity", 1)
            operation = self._operation(operation_key)
            if operation.status != "OPEN":
                raise ToolError(
                    "OPERATION_CLOSED",
                    f"operation {operation.operation_id} is CLOSED; capacity can only change on an OPEN operation",
                    "operation_id",
                )
            site = self.config.shelter_sites.get(operation.shelter_site_id)
            limit = site.planning_capacity if site is not None else 0
            if cap > limit:
                raise ToolError(
                    "CAPACITY_EXCEEDS_PLANNING_LIMIT",
                    f"capacity {cap} exceeds the planning capacity {limit} of {operation.shelter_site_id}",
                    "capacity",
                )
            other_declared = self._site_declared_capacity(
                operation.shelter_site_id, exclude_operation_id=operation.operation_id
            )
            if other_declared + cap > limit:
                raise ToolError(
                    "SITE_CAPACITY_EXCEEDED",
                    f"declared capacity {cap} plus the {other_declared} already declared by other OPEN "
                    f"operation(s) at {operation.shelter_site_id} would exceed the site planning "
                    f"capacity {limit}; lower the other declared capacity or close that operation first",
                    "capacity",
                )
            operation.capacity = cap
            return self._operation_out(operation)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_shelter_operations(
        self,
        operation_id: Optional[str] = None,
        shelter_activation_id: Optional[str] = None,
        shelter_site_id: Optional[str] = None,
        status: Optional[OperationStatus] = None,
    ) -> dict:
        """List local operations with derived occupancy, early-opening, conflict and site-load flags.

        Filters are optional and combine with AND. Read only. occupancy is the sum of ACTIVE
        entry party_size. opened_before_planned_opens_at compares the actual opening time with the
        planned opens_at of the activation version used to open. reconciliation_conflict is true
        when an OPEN operation still holds occupants under a current CLOSED or CANCELLED
        activation, or when a current reissue for the same incident moves the activation to a
        different site while the operation stays open; conflict_reason names the case. The
        site-prefixed fields report every OPEN operation drawing on the same shelter site, and
        site_capacity_over_allocated is true when their declared capacities or their active
        occupants together exceed the site planning capacity.

        Args:
            operation_id: Exact local operation ID filter.
            shelter_activation_id: Exact opening activation ID filter.
            shelter_site_id: Exact shelter site ID filter.
            status: Local operation status filter: OPEN or CLOSED.

        Returns:
            {"operations": [...], "count": n}; each row adds occupancy, opened_before_planned_opens_at,
            reconciliation_conflict, conflict_reason, site_planning_capacity,
            site_open_operation_count, site_open_declared_capacity, site_open_occupancy and
            site_capacity_over_allocated to the operation fields.
        """
        try:
            if operation_id is not None:
                operation_id = _require_text(operation_id, "operation_id")
            if shelter_activation_id is not None:
                shelter_activation_id = _require_text(shelter_activation_id, "shelter_activation_id")
            if shelter_site_id is not None:
                shelter_site_id = _require_text(shelter_site_id, "shelter_site_id")
            if status is not None and status not in OPERATION_STATUSES:
                raise ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(OPERATION_STATUSES)}; received {status!r}",
                    "status",
                )
            rows = []
            for key in sorted(self.config.shelter_operations):
                operation = self.config.shelter_operations[key]
                if operation_id is not None and operation.operation_id != operation_id:
                    continue
                if shelter_activation_id is not None and operation.shelter_activation_id != shelter_activation_id:
                    continue
                if shelter_site_id is not None and operation.shelter_site_id != shelter_site_id:
                    continue
                if status is not None and operation.status != status:
                    continue
                row = self._operation_out(operation)
                occupancy = self._active_occupancy(operation.operation_id)
                row["occupancy"] = occupancy
                opening_activation = self._activation(
                    operation.shelter_activation_id, operation.activation_version
                )
                early = False
                if opening_activation is not None:
                    early = _parse_ts(operation.opened_at, "opened_at") < _parse_ts(
                        opening_activation.opens_at, "opens_at"
                    )
                row["opened_before_planned_opens_at"] = early
                reason = None
                if operation.status == "OPEN":
                    current = self._current_activation(operation.shelter_activation_id)
                    if (
                        occupancy > 0
                        and current is not None
                        and current.status in ("CLOSED", "CANCELLED")
                    ):
                        reason = (
                            f"activation {current.shelter_activation_id} v{current.activation_version} is "
                            f"{current.status} while {occupancy} occupant(s) remain in "
                            f"{operation.operation_id}; preserve the wire and reconcile with EOC before "
                            "retiring the status series"
                        )
                    if reason is None:
                        for candidate in self._activation_rows():
                            if not candidate.is_current:
                                continue
                            if candidate.incident_id != operation.incident_id:
                                continue
                            if candidate.supersedes_shelter_activation_id is None:
                                continue
                            if candidate.shelter_site_id != operation.shelter_site_id:
                                reason = (
                                    f"activation {candidate.shelter_activation_id} "
                                    f"v{candidate.activation_version} reissues incident "
                                    f"{operation.incident_id} to site {candidate.shelter_site_id} while "
                                    f"{operation.operation_id} remains open at {operation.shelter_site_id}"
                                )
                                break
                row["reconciliation_conflict"] = reason is not None
                row["conflict_reason"] = reason
                site = self.config.shelter_sites.get(operation.shelter_site_id)
                planning = site.planning_capacity if site is not None else 0
                site_open = self._site_open_operations(operation.shelter_site_id)
                site_declared = sum(other.capacity for other in site_open)
                site_occupancy = sum(
                    self._active_occupancy(other.operation_id) for other in site_open
                )
                row["site_planning_capacity"] = planning
                row["site_open_operation_count"] = len(site_open)
                row["site_open_declared_capacity"] = site_declared
                row["site_open_occupancy"] = site_occupancy
                row["site_capacity_over_allocated"] = bool(
                    site_declared > planning or site_occupancy > planning
                )
                rows.append(row)
            return {"operations": rows, "count": len(rows)}
        except ToolError as exc:
            return exc.envelope()

    @tool
    def record_shelter_check_in(
        self,
        operation_id: str,
        party_reference: str,
        party_size: int,
        checked_in_at: str,
        access_needs: bool,
        pet_count: int,
    ) -> dict:
        """Check a party into an open shelter operation.

        Requires an OPEN operation. party_size must be an integer of at least 1 and checked_in_at
        must be an actual time at or after the operation opened_at and not after current_time. The
        resulting ACTIVE occupancy may not exceed the operation's current capacity, and the active
        occupants of every OPEN operation at the same shelter site together may not exceed the site
        planning capacity. Either refusal leaves the state unchanged; recovery is to raise capacity
        with change_shelter_capacity within the site planning limit or redirect the party. Pets and
        responders are excluded from occupancy. No wire is emitted; any unsent status draft becomes
        stale.

        Args:
            operation_id: Open operation receiving the party.
            party_reference: Local pseudonymous party label, not a shared person or patient ID.
            party_size: Number of sheltered persons in the party; integer of at least 1.
            checked_in_at: Actual check-in time in ISO 8601 UTC.
            access_needs: Local accommodation flag; never a wire field.
            pet_count: Local pet count, a non-negative integer excluded from occupancy.

        Returns:
            The created ACTIVE entry with entry_id, party_size, checked_in_at and null
            checked_out_at; entry_id feeds record_shelter_check_out and correct_occupancy_entry.
        """
        try:
            operation_key = _require_text(operation_id, "operation_id")
            reference = _require_text(party_reference, "party_reference")
            size = _require_int(party_size, "party_size", 1)
            checked_in = _parse_ts(checked_in_at, "checked_in_at")
            needs = _require_bool(access_needs, "access_needs")
            pets = _require_int(pet_count, "pet_count", 0)

            operation = self._operation(operation_key)
            if operation.status != "OPEN":
                raise ToolError(
                    "OPERATION_CLOSED",
                    f"operation {operation.operation_id} is CLOSED; check-ins require an OPEN operation",
                    "operation_id",
                )
            if checked_in < _parse_ts(operation.opened_at, "opened_at"):
                raise ToolError(
                    "INVALID_CHECK_IN_TIME",
                    f"checked_in_at must be at or after the operation opened_at {operation.opened_at!r}",
                    "checked_in_at",
                )
            if checked_in > self._now():
                raise ToolError(
                    "FUTURE_CHECK_IN_TIME",
                    f"checked_in_at must not be after current_time {self.config.current_time!r}",
                    "checked_in_at",
                )
            current = self._active_occupancy(operation.operation_id)
            if current + size > operation.capacity:
                site = self.config.shelter_sites.get(operation.shelter_site_id)
                limit = site.planning_capacity if site is not None else operation.capacity
                raise ToolError(
                    "SHELTER_FULL",
                    f"check-in of {size} would raise occupancy to {current + size}, above the declared "
                    f"capacity {operation.capacity}; raise capacity with change_shelter_capacity up to the "
                    f"site planning limit {limit} or redirect the party",
                    "party_size",
                )
            site = self.config.shelter_sites.get(operation.shelter_site_id)
            planning = site.planning_capacity if site is not None else operation.capacity
            site_occupancy = self._site_open_occupancy(operation.shelter_site_id)
            if site_occupancy + size > planning:
                raise ToolError(
                    "SITE_CAPACITY_EXCEEDED",
                    f"check-in of {size} would raise occupancy at {operation.shelter_site_id} to "
                    f"{site_occupancy + size}, above the site planning capacity {planning}; redirect the "
                    "party to another shelter or close an extra OPEN operation at this site",
                    "party_size",
                )

            entry_id = self._alloc_id("OE", self.config.occupancy_entries)
            entry = ShelterOccupancyEntry(
                entry_id=entry_id,
                operation_id=operation.operation_id,
                party_reference=reference,
                party_size=size,
                checked_in_at=checked_in_at,
                checked_out_at=None,
                destination=None,
                access_needs=needs,
                pet_count=pets,
                status="ACTIVE",
                voided_at=None,
                supersedes_entry_id=None,
                superseded_by_entry_id=None,
            )
            self.config.occupancy_entries[entry_id] = entry
            return self._entry_out(entry)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def record_shelter_check_out(
        self,
        entry_id: str,
        checked_out_at: str,
        destination: Optional[str],
    ) -> dict:
        """Check an ACTIVE party out of an open shelter operation.

        Requires an ACTIVE entry whose owning operation is OPEN. checked_out_at must be an actual
        time at or after the entry checked_in_at and not after current_time. Sets the entry to
        CHECKED_OUT, which lowers derived occupancy. No wire is emitted; an unsent status draft
        becomes stale and an already exported CURRENT snapshot shows stale_occupancy in
        list_shelter_statuses until a same-ID correction is exported.

        Args:
            entry_id: ACTIVE occupancy entry to check out.
            checked_out_at: Actual check-out time in ISO 8601 UTC.
            destination: Departure destination text, or null when unknown.

        Returns:
            The updated entry with status CHECKED_OUT, checked_out_at and destination; derived
            occupancy for the operation is available from list_shelter_operations.
        """
        try:
            entry_key = _require_text(entry_id, "entry_id")
            checked_out = _parse_ts(checked_out_at, "checked_out_at")
            if destination is not None:
                destination = _require_text(destination, "destination")

            entry = self.config.occupancy_entries.get(entry_key)
            if entry is None:
                raise ToolError(
                    "UNKNOWN_ENTRY",
                    f"no occupancy entry {entry_key!r}; list_occupancy_entries returns known entry_id values",
                    "entry_id",
                )
            if entry.status != "ACTIVE":
                raise ToolError(
                    "ENTRY_NOT_ACTIVE",
                    f"entry {entry.entry_id} is {entry.status}; only an ACTIVE entry can be checked out",
                    "entry_id",
                )
            operation = self._operation(entry.operation_id)
            if operation.status != "OPEN":
                raise ToolError(
                    "OPERATION_CLOSED",
                    f"operation {operation.operation_id} is CLOSED; check-outs require an OPEN operation",
                    "entry_id",
                )
            if checked_out < _parse_ts(entry.checked_in_at, "checked_in_at"):
                raise ToolError(
                    "INVALID_CHECK_OUT_TIME",
                    f"checked_out_at must be at or after the entry checked_in_at {entry.checked_in_at!r}",
                    "checked_out_at",
                )
            if checked_out > self._now():
                raise ToolError(
                    "FUTURE_CHECK_OUT_TIME",
                    f"checked_out_at must not be after current_time {self.config.current_time!r}",
                    "checked_out_at",
                )
            entry.status = "CHECKED_OUT"
            entry.checked_out_at = checked_out_at
            entry.destination = destination
            return self._entry_out(entry)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def correct_occupancy_entry(
        self,
        entry_id: str,
        party_size: int,
        checked_in_at: str,
        checked_out_at: Optional[str],
        destination: Optional[str],
        access_needs: bool,
        pet_count: int,
    ) -> dict:
        """Correct a mistaken party entry by voiding it and creating a linked replacement.

        Requires the original entry to exist and not be VOIDED. The replacement party_size must be
        an integer of at least 1, checked_in_at at or after the operation opened_at and not after
        current_time, and checked_out_at null or between checked_in_at and current_time. A
        replacement for a CLOSED operation must carry checked_out_at, and an ACTIVE replacement
        requires an OPEN operation whose occupancy, net of the original, stays within the operation
        capacity and within the site planning capacity across every OPEN operation at the site. The
        original is kept VOIDED with superseded_by_entry_id pointing at the replacement. Exported
        wire history is untouched; follow with a same-ID status correction or retirement.

        Args:
            entry_id: Original entry to correct.
            party_size: Replacement party size in persons; integer of at least 1.
            checked_in_at: Replacement actual check-in time in ISO 8601 UTC.
            checked_out_at: Replacement actual check-out time in ISO 8601 UTC, or null when still staying.
            destination: Replacement departure destination, or null.
            access_needs: Replacement local accommodation flag.
            pet_count: Replacement local pet count, a non-negative integer.

        Returns:
            The replacement entry with supersedes_entry_id set and status ACTIVE or CHECKED_OUT;
            the voided original stays readable through list_occupancy_entries.
        """
        try:
            entry_key = _require_text(entry_id, "entry_id")
            size = _require_int(party_size, "party_size", 1)
            checked_in = _parse_ts(checked_in_at, "checked_in_at")
            checked_out = None
            if checked_out_at is not None:
                checked_out = _parse_ts(checked_out_at, "checked_out_at")
            if destination is not None:
                destination = _require_text(destination, "destination")
            needs = _require_bool(access_needs, "access_needs")
            pets = _require_int(pet_count, "pet_count", 0)

            original = self.config.occupancy_entries.get(entry_key)
            if original is None:
                raise ToolError(
                    "UNKNOWN_ENTRY",
                    f"no occupancy entry {entry_key!r}; list_occupancy_entries returns known entry_id values",
                    "entry_id",
                )
            if original.status == "VOIDED":
                raise ToolError(
                    "ENTRY_VOIDED",
                    f"entry {original.entry_id} is already VOIDED; correct the replacement entry instead",
                    "entry_id",
                )
            operation = self._operation(original.operation_id)
            if checked_in < _parse_ts(operation.opened_at, "opened_at"):
                raise ToolError(
                    "INVALID_CHECK_IN_TIME",
                    f"checked_in_at must be at or after the operation opened_at {operation.opened_at!r}",
                    "checked_in_at",
                )
            if checked_in > self._now():
                raise ToolError(
                    "FUTURE_CHECK_IN_TIME",
                    f"checked_in_at must not be after current_time {self.config.current_time!r}",
                    "checked_in_at",
                )
            if checked_out is not None:
                if checked_out < checked_in:
                    raise ToolError(
                        "INVALID_CHECK_OUT_TIME",
                        "checked_out_at must be at or after checked_in_at",
                        "checked_out_at",
                    )
                if checked_out > self._now():
                    raise ToolError(
                        "FUTURE_CHECK_OUT_TIME",
                        f"checked_out_at must not be after current_time {self.config.current_time!r}",
                        "checked_out_at",
                    )
            if operation.status == "CLOSED" and checked_out is None:
                raise ToolError(
                    "OPERATION_CLOSED",
                    f"operation {operation.operation_id} is CLOSED; the replacement entry must carry "
                    "checked_out_at",
                    "checked_out_at",
                )
            if checked_out is None:
                total = (
                    self._active_occupancy(operation.operation_id)
                    - (original.party_size if original.status == "ACTIVE" else 0)
                    + size
                )
                if total > operation.capacity:
                    raise ToolError(
                        "SHELTER_FULL",
                        f"the corrected active occupancy {total} would exceed the declared capacity "
                        f"{operation.capacity}; raise capacity with change_shelter_capacity or record the "
                        "party as checked out",
                        "party_size",
                    )
                site = self.config.shelter_sites.get(operation.shelter_site_id)
                planning = site.planning_capacity if site is not None else operation.capacity
                site_total = self._site_open_occupancy(operation.shelter_site_id)
                if original.status == "ACTIVE":
                    site_total -= original.party_size
                if site_total + size > planning:
                    raise ToolError(
                        "SITE_CAPACITY_EXCEEDED",
                        f"the corrected active occupancy {site_total + size} at "
                        f"{operation.shelter_site_id} would exceed the site planning capacity "
                        f"{planning}; record the party as checked out or redirect the party",
                        "party_size",
                    )

            new_id = self._alloc_id("OE", self.config.occupancy_entries)
            replacement = ShelterOccupancyEntry(
                entry_id=new_id,
                operation_id=operation.operation_id,
                party_reference=original.party_reference,
                party_size=size,
                checked_in_at=checked_in_at,
                checked_out_at=checked_out_at,
                destination=destination,
                access_needs=needs,
                pet_count=pets,
                status="ACTIVE" if checked_out is None else "CHECKED_OUT",
                voided_at=None,
                supersedes_entry_id=original.entry_id,
                superseded_by_entry_id=None,
            )
            original.status = "VOIDED"
            original.voided_at = self.config.current_time
            original.superseded_by_entry_id = new_id
            self.config.occupancy_entries[new_id] = replacement
            return self._entry_out(replacement)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def void_occupancy_entry(self, entry_id: str) -> dict:
        """Void a mistaken occupancy entry while preserving it for audit.

        Requires an entry with status ACTIVE or CHECKED_OUT; an already VOIDED entry is refused.
        Marks it VOIDED with voided_at equal to current_time and leaves the supersession links
        unchanged, so if it was ACTIVE the derived occupancy falls. The row is never deleted. A
        current status snapshot that included the party becomes stale; export a same-ID status
        correction or retirement afterwards.

        Args:
            entry_id: Occupancy entry to void.

        Returns:
            The updated entry with status VOIDED and voided_at set; active occupancy for its
            operation is available from list_shelter_operations.
        """
        try:
            entry_key = _require_text(entry_id, "entry_id")
            entry = self.config.occupancy_entries.get(entry_key)
            if entry is None:
                raise ToolError(
                    "UNKNOWN_ENTRY",
                    f"no occupancy entry {entry_key!r}; list_occupancy_entries returns known entry_id values",
                    "entry_id",
                )
            if entry.status == "VOIDED":
                raise ToolError(
                    "ENTRY_VOIDED",
                    f"entry {entry.entry_id} is already VOIDED with voided_at {entry.voided_at!r}",
                    "entry_id",
                )
            entry.status = "VOIDED"
            entry.voided_at = self.config.current_time
            return self._entry_out(entry)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_occupancy_entries(
        self,
        operation_id: Optional[str] = None,
        entry_id: Optional[str] = None,
        status: Optional[EntryStatus] = None,
    ) -> dict:
        """List the party-level occupancy ledger including voided and replacement rows.

        Filters are optional and combine with AND. Every ACTIVE, CHECKED_OUT and VOIDED row is
        returned with its supersession links so correction history stays auditable. Read only; the
        derived occupancy of an operation is on list_shelter_operations.

        Args:
            operation_id: Exact owning operation ID filter.
            entry_id: Exact entry ID filter.
            status: Local entry status filter: ACTIVE, CHECKED_OUT or VOIDED.

        Returns:
            {"entries": [...], "count": n} with entry_id, party_size, both actual times,
            destination, access_needs, pet_count, status and the supersedes links.
        """
        try:
            if operation_id is not None:
                operation_id = _require_text(operation_id, "operation_id")
            if entry_id is not None:
                entry_id = _require_text(entry_id, "entry_id")
            if status is not None and status not in ENTRY_STATUSES:
                raise ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(ENTRY_STATUSES)}; received {status!r}",
                    "status",
                )
            rows = []
            for key in sorted(self.config.occupancy_entries):
                entry = self.config.occupancy_entries[key]
                if operation_id is not None and entry.operation_id != operation_id:
                    continue
                if entry_id is not None and entry.entry_id != entry_id:
                    continue
                if status is not None and entry.status != status:
                    continue
                rows.append(self._entry_out(entry))
            return {"entries": rows, "count": len(rows)}
        except ToolError as exc:
            return exc.envelope()

    @tool
    def close_shelter(self, operation_id: str, closed_at: str) -> dict:
        """Close a shelter operation once every occupant has left.

        Requires an OPEN operation with zero ACTIVE occupancy; check parties out or void entries
        first. closed_at must be an actual time at or after opened_at and not after current_time.
        The operation becomes CLOSED, and the coordinator can then stage and export the final
        RETIRED status version carrying occupancy 0. No wire is emitted here and the EOC
        activation status is untouched.

        Args:
            operation_id: Open operation to close.
            closed_at: Actual closure time in ISO 8601 UTC.

        Returns:
            The updated operation with status CLOSED and closed_at set; its operation_id and
            capacity feed create_shelter_status_draft for the final RETIRED version.
        """
        try:
            operation_key = _require_text(operation_id, "operation_id")
            closed = _parse_ts(closed_at, "closed_at")
            operation = self._operation(operation_key)
            if operation.status != "OPEN":
                raise ToolError(
                    "OPERATION_CLOSED",
                    f"operation {operation.operation_id} is already CLOSED at {operation.closed_at!r}",
                    "operation_id",
                )
            remaining = self._active_occupancy(operation.operation_id)
            if remaining > 0:
                raise ToolError(
                    "OCCUPANCY_REMAINING",
                    f"operation {operation.operation_id} still holds {remaining} active occupant(s); "
                    "record check-outs or void entries before closing",
                    "operation_id",
                )
            if closed < _parse_ts(operation.opened_at, "opened_at"):
                raise ToolError(
                    "INVALID_CLOSED_AT",
                    f"closed_at must be at or after the operation opened_at {operation.opened_at!r}",
                    "closed_at",
                )
            if closed > self._now():
                raise ToolError(
                    "FUTURE_CLOSED_AT",
                    f"closed_at must not be after current_time {self.config.current_time!r}",
                    "closed_at",
                )
            operation.status = "CLOSED"
            operation.closed_at = closed_at
            return self._operation_out(operation)
        except ToolError as exc:
            return exc.envelope()

    # ------------------------------------------------------------------
    # tools: status drafts and exports
    # ------------------------------------------------------------------

    @tool
    def create_shelter_status_draft(
        self,
        operation_id: str,
        shelter_status_id: str,
        supersedes_shelter_status_id: Optional[str],
        supersedes_version: Optional[int],
        shelter_activation_id: str,
        shelter_activation_version: int,
        status_effective_at: str,
        status: ShelterStatus,
        planned_successor_status_id: Optional[str] = None,
    ) -> dict:
        """Stage an unsent shelter-status wire from derived current evidence.

        Emits nothing. The operation must be OPEN, or CLOSED when status is RETIRED. The cited
        activation version must have been received and its incident_id and shelter_site_id must
        match the operation; a brand-new series with null supersedes fields must cite the current
        activation version. status_effective_at must be an actual time at or after the operation
        opened_at and not after current_time. Occupancy is derived from non-VOIDED entries active
        at that instant and capacity is the operation capacity. An existing status ID takes the
        next version with null supersedes fields while its incident, activation ID, site and
        effective time stay fixed; a new ID with supersedes fields must name a retired predecessor
        version and change at least one identity or the effective time. A RETIRED draft with
        positive occupancy must name planned_successor_status_id.

        Args:
            operation_id: Local operation supplying incident, site and capacity.
            shelter_status_id: Existing or new status-wire business identity.
            supersedes_shelter_status_id: Prior status ID for a reissue, or null.
            supersedes_version: Prior highest status version for a reissue, or null.
            shelter_activation_id: Received activation ID relied on for the observation.
            shelter_activation_version: Received activation version relied on for the observation.
            status_effective_at: Actual observation time in ISO 8601 UTC.
            status: Intended wire status: CURRENT or RETIRED.
            planned_successor_status_id: Local-only planned reissued status ID when a RETIRED draft has positive occupancy; otherwise null.

        Returns:
            The draft with draft_id, the version it will export as, derived occupancy, capacity,
            identity fields and created_at/updated_at; draft_id feeds export_shelter_status.
        """
        try:
            operation_key = _require_text(operation_id, "operation_id")
            status_id = _require_text(shelter_status_id, "shelter_status_id")
            activation_id = _require_text(shelter_activation_id, "shelter_activation_id")
            activation_version = _require_int(
                shelter_activation_version, "shelter_activation_version", 1
            )
            effective_at = _parse_ts(status_effective_at, "status_effective_at")
            if status not in SHELTER_STATUSES:
                raise ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(SHELTER_STATUSES)}; received {status!r}",
                    "status",
                )
            supersedes_id = supersedes_shelter_status_id
            supersedes_ver = supersedes_version
            if (supersedes_id is None) != (supersedes_ver is None):
                raise ToolError(
                    "INVALID_SUPERSEDES",
                    "supersedes_shelter_status_id and supersedes_version must both be set or both be null",
                    "supersedes_version",
                )
            if supersedes_id is not None:
                supersedes_id = _require_text(supersedes_id, "supersedes_shelter_status_id")
                supersedes_ver = _require_int(supersedes_ver, "supersedes_version", 1)
            successor = planned_successor_status_id
            if successor is not None:
                successor = _require_text(successor, "planned_successor_status_id")

            operation = self._operation(operation_key)
            if operation.status == "CLOSED" and status != "RETIRED":
                raise ToolError(
                    "OPERATION_CLOSED",
                    f"operation {operation.operation_id} is CLOSED; only a RETIRED status version can "
                    "follow",
                    "status",
                )
            activation = self._activation(activation_id, activation_version)
            if activation is None:
                raise ToolError(
                    "UNKNOWN_ACTIVATION_VERSION",
                    f"activation {activation_id} v{activation_version} has not been received; "
                    "list_shelter_activations shows every received version",
                    "shelter_activation_version",
                )
            if (
                activation.incident_id != operation.incident_id
                or activation.shelter_site_id != operation.shelter_site_id
            ):
                raise ToolError(
                    "ACTIVATION_MISMATCH",
                    f"activation {activation_id} v{activation_version} covers incident "
                    f"{activation.incident_id!r} at {activation.shelter_site_id!r}, which does not match "
                    f"operation {operation.operation_id}",
                    "shelter_activation_version",
                )
            if effective_at < _parse_ts(operation.opened_at, "opened_at"):
                raise ToolError(
                    "INVALID_EFFECTIVE_TIME",
                    f"status_effective_at must be at or after the operation opened_at "
                    f"{operation.opened_at!r}",
                    "status_effective_at",
                )
            if effective_at > self._now():
                raise ToolError(
                    "FUTURE_EFFECTIVE_TIME",
                    f"status_effective_at must not be after current_time {self.config.current_time!r}",
                    "status_effective_at",
                )

            occupancy = self._occupancy_at(operation.operation_id, effective_at)
            capacity = operation.capacity
            version = self._validate_status_identity(
                operation,
                status_id,
                supersedes_id,
                supersedes_ver,
                activation,
                effective_at,
                status,
                successor,
                occupancy,
            )

            draft_id = self._alloc_id("SD", self.config.status_drafts)
            draft = ShelterStatusDraft(
                draft_id=draft_id,
                operation_id=operation.operation_id,
                shelter_status_id=status_id,
                status_version=version,
                supersedes_shelter_status_id=supersedes_id,
                supersedes_version=supersedes_ver,
                incident_id=operation.incident_id,
                shelter_activation_id=activation.shelter_activation_id,
                shelter_activation_version=activation.activation_version,
                shelter_site_id=operation.shelter_site_id,
                occupancy=occupancy,
                capacity=capacity,
                status_effective_at=status_effective_at,
                status=status,
                planned_successor_status_id=successor,
                created_at=self.config.current_time,
                updated_at=self.config.current_time,
            )
            self.config.status_drafts[draft_id] = draft
            return self._draft_out(draft)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def update_shelter_status_draft(
        self,
        draft_id: str,
        shelter_activation_id: str,
        shelter_activation_version: int,
        status_effective_at: str,
        status: ShelterStatus,
        planned_successor_status_id: Optional[str] = None,
    ) -> dict:
        """Refresh an unsent status draft and recompute its derived occupancy.

        Changes the cited activation version, the effective time, the status and the planned
        successor only; draft_id, operation, shelter_status_id, status_version and supersedes
        fields stay as staged, so a wrong status identity requires discard and recreate. Every
        create-time rule is re-checked, including activation incident and site match, currentness
        for a brand-new series, fixed identity and effective time for an existing status ID, the
        RETIRED terminal rule and the successor requirement. Occupancy at status_effective_at and
        the operation capacity are recomputed.

        Args:
            draft_id: Unsent draft to update.
            shelter_activation_id: Received activation ID relied on for the observation.
            shelter_activation_version: Received activation version relied on for the observation.
            status_effective_at: Actual observation time in ISO 8601 UTC.
            status: Intended wire status: CURRENT or RETIRED.
            planned_successor_status_id: Local-only planned reissued status ID when a RETIRED draft has positive occupancy; otherwise null.

        Returns:
            The updated draft with recomputed occupancy and capacity and updated_at set to
            current_time; draft_id still feeds export_shelter_status.
        """
        try:
            draft_key = _require_text(draft_id, "draft_id")
            activation_id = _require_text(shelter_activation_id, "shelter_activation_id")
            activation_version = _require_int(
                shelter_activation_version, "shelter_activation_version", 1
            )
            effective_at = _parse_ts(status_effective_at, "status_effective_at")
            if status not in SHELTER_STATUSES:
                raise ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(SHELTER_STATUSES)}; received {status!r}",
                    "status",
                )
            successor = planned_successor_status_id
            if successor is not None:
                successor = _require_text(successor, "planned_successor_status_id")

            draft = self.config.status_drafts.get(draft_key)
            if draft is None:
                raise ToolError(
                    "UNKNOWN_DRAFT",
                    f"no unsent status draft {draft_key!r}; list_shelter_status_drafts returns live drafts",
                    "draft_id",
                )
            operation = self._operation(draft.operation_id)
            if operation.status == "CLOSED" and status != "RETIRED":
                raise ToolError(
                    "OPERATION_CLOSED",
                    f"operation {operation.operation_id} is CLOSED; only a RETIRED status version can "
                    "follow",
                    "status",
                )
            activation = self._activation(activation_id, activation_version)
            if activation is None:
                raise ToolError(
                    "UNKNOWN_ACTIVATION_VERSION",
                    f"activation {activation_id} v{activation_version} has not been received; "
                    "list_shelter_activations shows every received version",
                    "shelter_activation_version",
                )
            if (
                activation.incident_id != operation.incident_id
                or activation.shelter_site_id != operation.shelter_site_id
            ):
                raise ToolError(
                    "ACTIVATION_MISMATCH",
                    f"activation {activation_id} v{activation_version} covers incident "
                    f"{activation.incident_id!r} at {activation.shelter_site_id!r}, which does not match "
                    f"operation {operation.operation_id}",
                    "shelter_activation_version",
                )
            if effective_at < _parse_ts(operation.opened_at, "opened_at"):
                raise ToolError(
                    "INVALID_EFFECTIVE_TIME",
                    f"status_effective_at must be at or after the operation opened_at "
                    f"{operation.opened_at!r}",
                    "status_effective_at",
                )
            if effective_at > self._now():
                raise ToolError(
                    "FUTURE_EFFECTIVE_TIME",
                    f"status_effective_at must not be after current_time {self.config.current_time!r}",
                    "status_effective_at",
                )

            occupancy = self._occupancy_at(operation.operation_id, effective_at)
            version = self._validate_status_identity(
                operation,
                draft.shelter_status_id,
                draft.supersedes_shelter_status_id,
                draft.supersedes_version,
                activation,
                effective_at,
                status,
                successor,
                occupancy,
            )
            if version != draft.status_version:
                raise ToolError(
                    "DRAFT_STALE",
                    f"the next version for {draft.shelter_status_id} is now {version}, not "
                    f"{draft.status_version}; discard this draft and create a new one",
                    "status_version",
                )

            draft.shelter_activation_id = activation.shelter_activation_id
            draft.shelter_activation_version = activation.activation_version
            draft.status_effective_at = status_effective_at
            draft.status = status
            draft.planned_successor_status_id = successor
            draft.occupancy = occupancy
            draft.capacity = operation.capacity
            draft.updated_at = self.config.current_time
            return self._draft_out(draft)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def discard_shelter_status_draft(self, draft_id: str) -> dict:
        """Discard an unsent status draft so it emits nothing and consumes no version.

        The draft is deleted outright. No wire leaves, no status ID or version is consumed, and the
        discarded draft can never be exported.

        Args:
            draft_id: Unsent draft to discard.

        Returns:
            {"draft_id": ..., "discarded": true}; an unknown draft returns {"success": false,
            "error": {...}} and writes nothing.
        """
        try:
            draft_key = _require_text(draft_id, "draft_id")
            draft = self.config.status_drafts.get(draft_key)
            if draft is None:
                raise ToolError(
                    "UNKNOWN_DRAFT",
                    f"no unsent status draft {draft_key!r}; it may already be exported or discarded",
                    "draft_id",
                )
            del self.config.status_drafts[draft_key]
            return {"draft_id": draft_key, "discarded": True}
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_shelter_status_drafts(
        self,
        draft_id: Optional[str] = None,
        operation_id: Optional[str] = None,
    ) -> dict:
        """List unsent status drafts with derived occupancy, capacity and planned successor.

        Filters are optional and combine with AND. Drafts are local only and never visible to
        GraniteEOC. Read only: no occupancy, capacity or version is recalculated into state.

        Args:
            draft_id: Exact draft ID filter.
            operation_id: Exact owning operation ID filter.

        Returns:
            {"drafts": [...], "count": n} with every draft field including the intended
            status_version, occupancy, capacity and planned_successor_status_id.
        """
        try:
            if draft_id is not None:
                draft_id = _require_text(draft_id, "draft_id")
            if operation_id is not None:
                operation_id = _require_text(operation_id, "operation_id")
            rows = []
            for key in sorted(self.config.status_drafts):
                draft = self.config.status_drafts[key]
                if draft_id is not None and draft.draft_id != draft_id:
                    continue
                if operation_id is not None and draft.operation_id != operation_id:
                    continue
                rows.append(self._draft_out(draft))
            return {"drafts": rows, "count": len(rows)}
        except ToolError as exc:
            return exc.envelope()

    @tool
    def export_shelter_status(self, draft_id: str) -> dict:
        """Export one validated draft as the next complete versioned shelter-status wire.

        Occupancy at the draft's status_effective_at and the operation capacity are recomputed and
        must equal the draft, otherwise the draft is stale and must be updated or discarded. The
        operation must be OPEN, or CLOSED when the draft is RETIRED. The cited activation version
        must exist and match the operation incident and site. An existing status ID takes the next
        version with null supersedes fields while its incident, activation ID, site and effective
        time stay fixed; a new ID starts at version 1, and a reissue names the retired predecessor
        version and changes at least one identity or the effective time. A RETIRED ID stays
        terminal. The draft is consumed and the report becomes current for its ID.

        Args:
            draft_id: Validated unsent draft to export.

        Returns:
            The exact wire object GraniteEOC receives: shelter_status_id, status_version, both
            supersedes fields, incident_id, activation ID and version, site, occupancy, capacity,
            status_effective_at and status.
        """
        try:
            draft_key = _require_text(draft_id, "draft_id")
            draft = self.config.status_drafts.get(draft_key)
            if draft is None:
                raise ToolError(
                    "UNKNOWN_DRAFT",
                    f"no unsent status draft {draft_key!r}; it may already be exported or discarded",
                    "draft_id",
                )
            operation = self._operation(draft.operation_id)
            effective_at = _parse_ts(draft.status_effective_at, "status_effective_at")
            occupancy = self._occupancy_at(operation.operation_id, effective_at)
            if occupancy != draft.occupancy or operation.capacity != draft.capacity:
                raise ToolError(
                    "DRAFT_STALE",
                    f"derived occupancy is now {occupancy} and capacity {operation.capacity}, but draft "
                    f"{draft.draft_id} holds occupancy {draft.occupancy} and capacity {draft.capacity}; "
                    "update or discard the draft before exporting",
                    "occupancy",
                )
            if operation.status == "CLOSED" and draft.status != "RETIRED":
                raise ToolError(
                    "OPERATION_CLOSED",
                    f"operation {operation.operation_id} is CLOSED; only a RETIRED status version can be "
                    "exported",
                    "status",
                )
            activation = self._activation(
                draft.shelter_activation_id, draft.shelter_activation_version
            )
            if activation is None:
                raise ToolError(
                    "UNKNOWN_ACTIVATION_VERSION",
                    f"activation {draft.shelter_activation_id} v{draft.shelter_activation_version} has not "
                    "been received",
                    "shelter_activation_version",
                )
            if (
                activation.incident_id != operation.incident_id
                or activation.shelter_site_id != operation.shelter_site_id
            ):
                raise ToolError(
                    "ACTIVATION_MISMATCH",
                    f"activation {draft.shelter_activation_id} v{draft.shelter_activation_version} does not "
                    f"match operation {operation.operation_id} incident and site",
                    "shelter_activation_version",
                )
            version = self._validate_status_identity(
                operation,
                draft.shelter_status_id,
                draft.supersedes_shelter_status_id,
                draft.supersedes_version,
                activation,
                effective_at,
                draft.status,
                draft.planned_successor_status_id,
                draft.occupancy,
            )
            if version != draft.status_version:
                raise ToolError(
                    "DRAFT_STALE",
                    f"the next version for {draft.shelter_status_id} is now {version}, not "
                    f"{draft.status_version}; update or discard the draft before exporting",
                    "status_version",
                )

            wire = {
                "shelter_status_id": draft.shelter_status_id,
                "status_version": version,
                "supersedes_shelter_status_id": draft.supersedes_shelter_status_id,
                "supersedes_version": draft.supersedes_version,
                "incident_id": draft.incident_id,
                "shelter_activation_id": draft.shelter_activation_id,
                "shelter_activation_version": draft.shelter_activation_version,
                "shelter_site_id": draft.shelter_site_id,
                "occupancy": draft.occupancy,
                "capacity": draft.capacity,
                "status_effective_at": draft.status_effective_at,
                "status": draft.status,
            }
            existing = self._status_report(draft.shelter_status_id, version)
            if existing is not None:
                if self._status_wire(existing) == wire:
                    raise ToolError(
                        "DUPLICATE_STATUS",
                        f"status {draft.shelter_status_id} v{version} is already exported with identical "
                        "values; nothing was written",
                        "status_version",
                    )
                raise ToolError(
                    "ILLEGAL_REVISION",
                    f"status {draft.shelter_status_id} v{version} is already exported with different values",
                    "status_version",
                )

            report = ShelterStatusReport(
                **wire,
                operation_id=operation.operation_id,
                exported_at=self.config.current_time,
                is_current=True,
            )
            for other in self.config.status_reports.values():
                if other.shelter_status_id == draft.shelter_status_id:
                    other.is_current = False
            self.config.status_reports[
                f"{draft.shelter_status_id}:v{version}"
            ] = report
            del self.config.status_drafts[draft_key]
            return self._status_wire(report)
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_shelter_statuses(
        self,
        shelter_status_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        shelter_activation_id: Optional[str] = None,
        shelter_site_id: Optional[str] = None,
        status: Optional[ShelterStatus] = None,
    ) -> dict:
        """List every exported status version with currentness and a stale-occupancy flag.

        Filters are optional and combine with AND. Rows are ordered by shelter_status_id and then
        newest version first. is_current marks the highest version under an ID, including a
        current RETIRED version. stale_occupancy is true when the exported occupancy differs from
        the occupancy derived at that report's status_effective_at from the current non-VOIDED
        ledger; check-ins after that instant never make a report stale. Read only.

        Args:
            shelter_status_id: Exact status ID filter.
            incident_id: Exact incident ID filter.
            shelter_activation_id: Exact activation ID filter.
            shelter_site_id: Exact shelter site ID filter.
            status: Wire status filter: CURRENT or RETIRED.

        Returns:
            {"statuses": [...], "count": n}; each row carries every wire key plus operation_id,
            is_current, exported_at and stale_occupancy.
        """
        try:
            if shelter_status_id is not None:
                shelter_status_id = _require_text(shelter_status_id, "shelter_status_id")
            if incident_id is not None:
                incident_id = _require_text(incident_id, "incident_id")
            if shelter_activation_id is not None:
                shelter_activation_id = _require_text(shelter_activation_id, "shelter_activation_id")
            if shelter_site_id is not None:
                shelter_site_id = _require_text(shelter_site_id, "shelter_site_id")
            if status is not None and status not in SHELTER_STATUSES:
                raise ToolError(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(SHELTER_STATUSES)}; received {status!r}",
                    "status",
                )
            rows = []
            for report in sorted(
                self.config.status_reports.values(),
                key=lambda r: (r.shelter_status_id, -r.status_version),
            ):
                if shelter_status_id is not None and report.shelter_status_id != shelter_status_id:
                    continue
                if incident_id is not None and report.incident_id != incident_id:
                    continue
                if shelter_activation_id is not None and report.shelter_activation_id != shelter_activation_id:
                    continue
                if shelter_site_id is not None and report.shelter_site_id != shelter_site_id:
                    continue
                if status is not None and report.status != status:
                    continue
                rows.append(self._status_report_out(report))
            return {"statuses": rows, "count": len(rows)}
        except ToolError as exc:
            return exc.envelope()

    @tool
    def list_reference_data(self) -> dict:
        """Return the static agency, shelter-site and enum catalogs used for validation.

        No state change. SHL-02 is the only shared shelter site and its planning_capacity is a
        local planning value, not the declared operational capacity.

        Returns:
            {"agencies": [...], "shelter_sites": [...], "enums": {...}} covering the activation,
            shelter-status, operation and occupancy-entry vocabularies accepted by these tools.
        """
        return {
            "agencies": [
                {
                    "agency_id": self.config.agency_refs[key].agency_id,
                    "name": self.config.agency_refs[key].name,
                    "workflow_role": self.config.agency_refs[key].workflow_role,
                }
                for key in sorted(self.config.agency_refs)
            ],
            "shelter_sites": [
                {
                    "shelter_site_id": self.config.shelter_sites[key].shelter_site_id,
                    "name": self.config.shelter_sites[key].name,
                    "planning_capacity": self.config.shelter_sites[key].planning_capacity,
                    "status": self.config.shelter_sites[key].status,
                }
                for key in sorted(self.config.shelter_sites)
            ],
            "enums": {
                "activation_status": list(ACTIVATION_STATUSES),
                "shelter_status": list(SHELTER_STATUSES),
                "operation_status": list(OPERATION_STATUSES),
                "occupancy_entry_status": list(ENTRY_STATUSES),
            },
        }


TOOL_CLASS = GraniteShelter
