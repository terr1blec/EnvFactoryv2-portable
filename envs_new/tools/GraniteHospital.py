"""Granite Regional Medical Center (GRMC) emergency department charge-nurse workspace.

Granite County, Montana wildfire season 2026. The hospital imports versioned
GraniteEMS pre-arrival notifications, records its own physical arrivals and bed
occupancy, and exports versioned ED/ICU facility capacity reports to GraniteEOC.
"""

from datetime import datetime, timedelta
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

FACILITY_ID = "GRMC"
RECIPIENT_AGENCY_ID = "GCEOC"
PEER_AGENCY_ID = "GCEMS"
INITIAL_TIME = "2026-07-20T14:06:00+00:00"

ACUITY_VALUES = ("RED", "YELLOW", "GREEN")
PREARRIVAL_STATUS_VALUES = ("EN_ROUTE", "ARRIVED", "CANCELLED", "RETIRED")
ED_STATUS_VALUES = ("OPEN", "SATURATED", "DIVERSION")
EXPORT_OPERATIONS = (
    "EXPORT_NEW",
    "EXPORT_CORRECTION",
    "EXPORT_REISSUE",
    "EXPORT_RETIREMENT",
)
CARE_AREA_VALUES = ("ED", "ICU", "INPATIENT")
BED_STATUS_VALUES = ("O", "U", "C", "H", "I", "K")
SETTABLE_BED_STATUS_VALUES = ("U", "C", "H", "I", "K")
ENCOUNTER_STATUS_VALUES = ("IN_ED", "ADMITTED", "DISCHARGED", "TRANSFERRED", "VOID")
DRAFT_STATUS_VALUES = ("DRAFT", "EXPORTED", "DISCARDED")
PREARRIVAL_IDENTITY_FIELDS = (
    "incident_id",
    "patient_reference",
    "transport_unit_id",
    "arrival_time",
)


# ---------------------------------------------------------------------------
# Tool error envelope
# ---------------------------------------------------------------------------


class _ToolError(Exception):
    """Controlled refusal carrying the native error envelope fields."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"success": False, "error": error}


# ---------------------------------------------------------------------------
# Argument validation helpers (annotations do not coerce decoded arguments)
# ---------------------------------------------------------------------------


def _text(value, field: str, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not allow_empty and not value.strip():
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _text(value, field)


def _int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be at least {minimum}; got {value}.", field)
    return value


def _optional_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _int(value, field, minimum)


def _enum(value, field: str, allowed: Tuple[str, ...]) -> str:
    if not isinstance(value, str):
        raise _ToolError("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if value not in allowed:
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}.",
            field,
        )
    return value


def _boolean(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _ToolError(
            "INVALID_ARGUMENT",
            f"{field} must be a boolean true/false; null is not accepted.",
            field,
        )
    return value


def _instant(value, field: str) -> datetime:
    """Parse an ISO 8601 UTC instant; wire timestamps must be UTC, not offset."""
    text = _text(value, field)
    candidate = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-07-20T14:00:00Z; got {text!r}.",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _ToolError(
            "INVALID_TIMESTAMP",
            f"{field} must be expressed in UTC (trailing Z or +00:00); got {text!r}.",
            field,
        )
    return parsed


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class ReceivedPrearrivalNotification(BaseModel):
    """Immutable hospital-held copy of one GraniteEMS pre-arrival wire version."""

    prearrival_id: str = Field(description="GraniteEMS business identity assigned by the producer.")
    notification_version: int = Field(ge=1, description="Version integer starting at 1 under prearrival_id.")
    supersedes_prearrival_id: Optional[str] = Field(
        default=None, description="Prior prearrival_id for a new-ID reissue; null for an initial record or same-ID correction."
    )
    supersedes_version: Optional[int] = Field(
        default=None, ge=1, description="Prior notification_version for a reissue; null otherwise."
    )
    incident_id: str = Field(description="Granite County operational incident identifier copied from the wire.")
    patient_reference: str = Field(description="Hospital-local pseudonymous patient reference, not a shared patient ID.")
    transport_unit_id: str = Field(description="EMS transport unit identifier; no local catalog validation.")
    acuity: Literal["RED", "YELLOW", "GREEN"] = Field(description="Triage acuity from the wire.")
    eta_minutes: Optional[int] = Field(default=None, ge=0, description="Non-negative ETA in minutes; null means unknown.")
    arrival_time: str = Field(description="Declared arrival instant from GraniteEMS as ISO 8601 UTC; fixed under the ID.")
    status: Literal["EN_ROUTE", "ARRIVED", "CANCELLED", "RETIRED"] = Field(description="Pre-arrival status from the wire.")


class PatientEncounter(BaseModel):
    """Local ED custody record created only when the patient physically arrives."""

    encounter_id: str = Field(description="Hospital-generated local encounter identifier.")
    prearrival_id: str = Field(description="Received notification business identity used at arrival.")
    notification_version: int = Field(ge=1, description="Exact received notification version used at arrival.")
    incident_id: str = Field(description="Incident copied from the received notification.")
    patient_reference: str = Field(description="Patient pseudonym copied from the received notification.")
    acuity_at_arrival: Literal["RED", "YELLOW", "GREEN"] = Field(description="Acuity copied from the notification version at arrival.")
    arrived_at: str = Field(description="Hospital-recorded physical arrival instant from the tool clock.")
    bed_id: Optional[str] = Field(default=None, description="Current assigned bed identifier, or null when unbounded or closed.")
    status: Literal["IN_ED", "ADMITTED", "DISCHARGED", "TRANSFERRED", "VOID"] = Field(
        description="IN_ED, ADMITTED, DISCHARGED, TRANSFERRED or VOID."
    )


class Bed(BaseModel):
    """Staffed bed inventory row used to make occupancy exclusive and capacity truthful."""

    bed_id: str = Field(description="Facility bed identifier.")
    care_area: Literal["ED", "ICU", "INPATIENT"] = Field(description="Care area of the bed.")
    staffed: bool = Field(description="Whether the bed is staffed and eligible for capacity counting.")
    bed_status: Literal["O", "U", "C", "H", "I", "K"] = Field(
        description="HL7 v2 0116 subset: O occupied, U unoccupied, C closed, H housekeeping, I isolated, K contaminated."
    )
    patient_reference: Optional[str] = Field(default=None, description="Occupant pseudonym when bed_status is O; null otherwise.")
    status_effective_at: str = Field(description="ISO 8601 UTC instant when the current bed status was set.")


class CapacityReportDraft(BaseModel):
    """Unsent editable capacity declaration; consumes no wire version until export."""

    draft_id: str = Field(description="Hospital-generated draft identifier.")
    incident_id: str = Field(description="Incident to be carried on the capacity wire.")
    reporting_period_start: str = Field(description="ISO 8601 UTC reporting-period start.")
    reporting_period_end: str = Field(description="ISO 8601 UTC reporting-period end, not after the draft creation clock.")
    emergency_department_status: Literal["OPEN", "SATURATED", "DIVERSION"] = Field(
        description="ED status declaration: OPEN, SATURATED or DIVERSION."
    )
    staffed_beds_available: int = Field(ge=0, description="Derived count of staffed U beds across ED, ICU and INPATIENT.")
    icu_beds_available: int = Field(ge=0, description="Derived ICU subset of staffed_beds_available.")
    diversion: bool = Field(description="Diversion declaration; never null.")
    status: Literal["DRAFT", "EXPORTED", "DISCARDED"] = Field(description="DRAFT, EXPORTED or DISCARDED.")
    created_at: str = Field(description="ISO 8601 UTC draft creation instant from the tool clock.")


class CapacityReport(BaseModel):
    """One exported version of the facility capacity wire to GraniteEOC."""

    capacity_report_id: str = Field(description="Business identity of the capacity report thread.")
    report_version: int = Field(ge=1, description="Version integer starting at 1 under capacity_report_id.")
    supersedes_capacity_report_id: Optional[str] = Field(
        default=None, description="Prior capacity_report_id for a new-ID reissue; null otherwise."
    )
    supersedes_version: Optional[int] = Field(default=None, ge=1, description="Prior report_version for a reissue; null otherwise.")
    incident_id: str = Field(description="Fixed incident attribution carried on the wire.")
    facility_id: Literal["GRMC"] = Field(default=FACILITY_ID, description="Fixed reporting facility identifier GRMC.")
    reporting_period_start: str = Field(description="ISO 8601 UTC reporting-period start; fixed under the ID.")
    reporting_period_end: str = Field(description="ISO 8601 UTC reporting-period end; fixed under the ID.")
    emergency_department_status: Literal["OPEN", "SATURATED", "DIVERSION"] = Field(
        description="ED status declaration carried on the wire."
    )
    staffed_beds_available: int = Field(ge=0, description="Non-negative staffed available-bed count; ICU is a subset.")
    icu_beds_available: int = Field(ge=0, description="Non-negative staffed available ICU-bed subset.")
    diversion: bool = Field(description="Diversion declaration; never null.")
    status: Literal["CURRENT", "RETIRED"] = Field(description="CURRENT or RETIRED.")


def _initial_beds() -> Dict[str, Bed]:
    """Representative GRMC staffed bed inventory for the opening instant."""
    effective = "2026-07-20T13:30:00Z"
    specs = (
        ("ED", "ED", 10, {"ED-03": "H", "ED-07": "C"}, ()),
        ("ICU", "ICU", 6, {"ICU-05": "K", "ICU-06": "I"}, ()),
        ("INPATIENT", "MS", 24, {"MS-21": "H", "MS-22": "C"}, ("MS-24",)),
    )
    beds: Dict[str, Bed] = {}
    for care_area, prefix, count, overrides, unstaffed in specs:
        for index in range(1, count + 1):
            bed_id = f"{prefix}-{index:02d}"
            beds[bed_id] = Bed(
                bed_id=bed_id,
                care_area=care_area,
                staffed=bed_id not in unstaffed,
                bed_status=overrides.get(bed_id, "U"),
                patient_reference=None,
                status_effective_at=effective,
            )
    return beds


class GraniteHospitalState(BaseModel):
    """Complete hospital state: received wires, local custody, beds and exported wires."""

    current_time: str = Field(default=INITIAL_TIME, description="Runtime-owned ISO 8601 UTC tool clock.")
    facility_id: Literal["GRMC"] = Field(default=FACILITY_ID, description="This member's reporting facility identifier.")
    prearrival_notifications: Dict[str, ReceivedPrearrivalNotification] = Field(
        default_factory=dict, description="Received pre-arrival wire versions keyed by '<prearrival_id>|<notification_version>'."
    )
    encounters: Dict[str, PatientEncounter] = Field(default_factory=dict, description="Local patient encounters keyed by encounter_id.")
    beds: Dict[str, Bed] = Field(default_factory=_initial_beds, description="Bed inventory keyed by bed_id.")
    capacity_report_drafts: Dict[str, CapacityReportDraft] = Field(
        default_factory=dict, description="Capacity drafts keyed by draft_id."
    )
    capacity_reports: Dict[str, CapacityReport] = Field(
        default_factory=dict,
        description="Exported capacity wire versions keyed by '<capacity_report_id>|<report_version>'.",
    )
    encounter_seq: int = Field(default=0, ge=0, description="Last issued local encounter sequence number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued capacity draft sequence number.")
    capacity_report_seq: int = Field(default=0, ge=0, description="Last issued capacity report sequence number.")


DATABASE_SCHEMA = [
    ReceivedPrearrivalNotification,
    PatientEncounter,
    Bed,
    CapacityReportDraft,
    CapacityReport,
    GraniteHospitalState,
]


AUTHORING_POLICY = {
    "seed": [
        "/beds",
        "/encounters",
        "/prearrival_notifications",
        "/capacity_report_drafts",
        "/capacity_reports",
    ],
    "advance": [
        "/prearrival_notifications",
        "/capacity_reports",
    ],
    "protected": [
        "/current_time",
        "/facility_id",
        "/encounter_seq",
        "/draft_seq",
        "/capacity_report_seq",
    ],
    "collections": {
        "/beds": {"key": "bed_id"},
        "/encounters": {"key": "encounter_id", "counter": "/encounter_seq"},
        "/capacity_report_drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check hospital domain invariants for a Seed or Advance authoring pass."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'")

    beds = after.get("beds") or {}
    encounters = after.get("encounters") or {}
    notifications = after.get("prearrival_notifications") or {}
    reports = after.get("capacity_reports") or {}
    drafts = after.get("capacity_report_drafts") or {}

    # 1. Bed occupancy coherence: O carries exactly one occupant, other statuses none.
    occupied_by: Dict[str, str] = {}
    for bed_id, bed in beds.items():
        status = bed.get("bed_status")
        occupant = bed.get("patient_reference")
        if status == "O":
            if not occupant:
                raise ValueError(
                    f"beds/{bed_id}.patient_reference must name the occupant of an O bed; "
                    "set bed_status U/C/H/I/K for an empty bed"
                )
            if occupant in occupied_by:
                raise ValueError(
                    f"beds/{bed_id}.patient_reference {occupant!r} already occupies beds/{occupied_by[occupant]}"
                )
            occupied_by[occupant] = bed_id
        elif occupant:
            raise ValueError(
                f"beds/{bed_id}.patient_reference must be null when bed_status is {status!r}; "
                "clear the occupant or set bed_status O"
            )

    # 2. Encounter links: terminal encounters hold no bed; a held bed matches the occupant.
    bed_holder: Dict[str, str] = {}
    for encounter_id, encounter in encounters.items():
        status = encounter.get("status")
        bed_id = encounter.get("bed_id")
        if status in ("DISCHARGED", "TRANSFERRED", "VOID"):
            if bed_id:
                raise ValueError(
                    f"encounters/{encounter_id}.bed_id must be null once the encounter is {status}"
                )
            continue
        if not bed_id:
            continue
        bed = beds.get(bed_id)
        if bed is None:
            raise ValueError(
                f"encounters/{encounter_id}.bed_id names unknown bed {bed_id!r}; "
                f"accepted values are {', '.join(sorted(beds)) or 'none held'}"
            )
        if bed.get("bed_status") != "O" or bed.get("patient_reference") != encounter.get("patient_reference"):
            raise ValueError(
                f"beds/{bed_id} must be bed_status O with patient_reference "
                f"{encounter.get('patient_reference')!r} while held by encounters/{encounter_id}"
            )
        if bed_id in bed_holder:
            raise ValueError(
                f"beds/{bed_id} is claimed by encounters/{bed_holder[bed_id]} and encounters/{encounter_id}"
            )
        bed_holder[bed_id] = encounter_id

    # 3. Received pre-arrival wires: supersedes pairs, identity stability per ID.
    superseded_ids: List[str] = []
    identity_base: Dict[str, dict] = {}
    for key, record in notifications.items():
        prior_id = record.get("supersedes_prearrival_id")
        prior_version = record.get("supersedes_version")
        if (prior_id is None) != (prior_version is None):
            raise ValueError(
                f"prearrival_notifications/{key}.supersedes_prearrival_id and supersedes_version "
                "must both be set or both be null"
            )
        if prior_id is not None:
            if notifications.get(f"{prior_id}|{prior_version}") is None:
                raise ValueError(
                    f"prearrival_notifications/{key}.supersedes_prearrival_id names {prior_id} v{prior_version}, "
                    "which is not held; import the prior notification first"
                )
            if prior_id not in superseded_ids:
                superseded_ids.append(prior_id)
        prearrival_id = record.get("prearrival_id")
        base = identity_base.get(prearrival_id)
        if base is None:
            identity_base[prearrival_id] = record
            continue
        for field in PREARRIVAL_IDENTITY_FIELDS:
            if record.get(field) != base.get(field):
                raise ValueError(
                    f"prearrival_notifications/{key}.{field} must stay {base.get(field)!r} under {prearrival_id}; "
                    "an identity change requires a new prearrival_id at version 1 naming the current ID and version"
                )

    # 4. Exported capacity wires: supersedes pairs, facility, counts.
    for key, report in reports.items():
        prior_id = report.get("supersedes_capacity_report_id")
        prior_version = report.get("supersedes_version")
        if (prior_id is None) != (prior_version is None):
            raise ValueError(
                f"capacity_reports/{key}.supersedes_capacity_report_id and supersedes_version "
                "must both be set or both be null"
            )
        if prior_id is not None and reports.get(f"{prior_id}|{prior_version}") is None:
            raise ValueError(
                f"capacity_reports/{key}.supersedes_capacity_report_id names {prior_id} v{prior_version}, "
                "which is not held; export the prior report first"
            )
        if report.get("facility_id") != FACILITY_ID:
            raise ValueError(f"capacity_reports/{key}.facility_id must be {FACILITY_ID!r}")
        if report.get("icu_beds_available", 0) > report.get("staffed_beds_available", 0):
            raise ValueError(
                f"capacity_reports/{key}.icu_beds_available ({report.get('icu_beds_available')}) cannot exceed "
                f"staffed_beds_available ({report.get('staffed_beds_available')})"
            )

    # 5. Drafts: derived counts stay coherent and DIVERSION implies diversion.
    for key, draft in drafts.items():
        if draft.get("icu_beds_available", 0) > draft.get("staffed_beds_available", 0):
            raise ValueError(
                f"capacity_report_drafts/{key}.icu_beds_available cannot exceed staffed_beds_available"
            )
        if draft.get("emergency_department_status") == "DIVERSION" and draft.get("diversion") is not True:
            raise ValueError(
                f"capacity_report_drafts/{key}.diversion must be true when emergency_department_status is DIVERSION"
            )

    # 6. Committed history is immutable: received wires, exported wires, draft identity.
    for key, previous in (before.get("prearrival_notifications") or {}).items():
        if notifications.get(key) != previous:
            raise ValueError(
                f"prearrival_notifications/{key} is a received GraniteEMS wire record and must not be altered or removed"
            )
    for key, previous in (before.get("capacity_reports") or {}).items():
        if reports.get(key) != previous:
            raise ValueError(
                f"capacity_reports/{key} is an exported report version and must not be altered or removed"
            )
    for key, previous in (before.get("capacity_report_drafts") or {}).items():
        current_draft = drafts.get(key)
        if current_draft is None:
            raise ValueError(
                f"capacity_report_drafts/{key} was removed; drafts are retained with status DISCARDED"
            )
        for field in (
            "draft_id",
            "incident_id",
            "reporting_period_start",
            "reporting_period_end",
            "staffed_beds_available",
            "icu_beds_available",
            "created_at",
        ):
            if current_draft.get(field) != previous.get(field):
                raise ValueError(
                    f"capacity_report_drafts/{key}.{field} is frozen at creation; create a new draft instead"
                )
    for encounter_id, previous in (before.get("encounters") or {}).items():
        current_encounter = encounters.get(encounter_id)
        if current_encounter is None:
            raise ValueError(
                f"encounters/{encounter_id} was removed; encounters are retained with a terminal status"
            )
        for field in (
            "prearrival_id",
            "notification_version",
            "incident_id",
            "patient_reference",
            "acuity_at_arrival",
            "arrived_at",
        ):
            if current_encounter.get(field) != previous.get(field):
                raise ValueError(
                    f"encounters/{encounter_id}.{field} is fixed by the arrival record and cannot be rewritten"
                )


# ---------------------------------------------------------------------------
# Serializers (public response contract only)
# ---------------------------------------------------------------------------


def _prearrival_wire(record: ReceivedPrearrivalNotification) -> dict:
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


def _capacity_wire(record: CapacityReport) -> dict:
    return {
        "capacity_report_id": record.capacity_report_id,
        "report_version": record.report_version,
        "supersedes_capacity_report_id": record.supersedes_capacity_report_id,
        "supersedes_version": record.supersedes_version,
        "incident_id": record.incident_id,
        "facility_id": record.facility_id,
        "reporting_period_start": record.reporting_period_start,
        "reporting_period_end": record.reporting_period_end,
        "emergency_department_status": record.emergency_department_status,
        "staffed_beds_available": record.staffed_beds_available,
        "icu_beds_available": record.icu_beds_available,
        "diversion": record.diversion,
        "status": record.status,
    }


def _encounter_row(encounter: PatientEncounter) -> dict:
    return {
        "encounter_id": encounter.encounter_id,
        "prearrival_id": encounter.prearrival_id,
        "notification_version": encounter.notification_version,
        "incident_id": encounter.incident_id,
        "patient_reference": encounter.patient_reference,
        "acuity_at_arrival": encounter.acuity_at_arrival,
        "arrived_at": encounter.arrived_at,
        "bed_id": encounter.bed_id,
        "status": encounter.status,
    }


def _bed_available(bed: Bed) -> bool:
    return bool(bed.staffed) and bed.bed_status == "U"


def _bed_row(bed: Bed) -> dict:
    return {
        "bed_id": bed.bed_id,
        "care_area": bed.care_area,
        "staffed": bed.staffed,
        "bed_status": bed.bed_status,
        "patient_reference": bed.patient_reference,
        "available": _bed_available(bed),
        "status_effective_at": bed.status_effective_at,
    }


def _draft_row(draft: CapacityReportDraft) -> dict:
    return {
        "draft_id": draft.draft_id,
        "incident_id": draft.incident_id,
        "reporting_period_start": draft.reporting_period_start,
        "reporting_period_end": draft.reporting_period_end,
        "emergency_department_status": draft.emergency_department_status,
        "staffed_beds_available": draft.staffed_beds_available,
        "icu_beds_available": draft.icu_beds_available,
        "diversion": draft.diversion,
        "status": draft.status,
        "created_at": draft.created_at,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class GraniteHospital:
    """Granite Regional Medical Center emergency department charge-nurse workspace."""

    def __init__(self, config: dict) -> None:
        self.config = GraniteHospitalState(**config)

    # -- internal helpers ---------------------------------------------------

    def _candidate(self) -> GraniteHospitalState:
        return self.config.model_copy(deep=True)

    def _held_versions(self, prearrival_id: str) -> Dict[int, ReceivedPrearrivalNotification]:
        return {
            record.notification_version: record
            for record in self.config.prearrival_notifications.values()
            if record.prearrival_id == prearrival_id
        }

    def _superseded_prearrival_ids(self) -> List[str]:
        ids: List[str] = []
        for record in self.config.prearrival_notifications.values():
            prior = record.supersedes_prearrival_id
            if prior and prior not in ids:
                ids.append(prior)
        return ids

    def _prearrival_is_current(self, record: ReceivedPrearrivalNotification) -> bool:
        if record.prearrival_id in self._superseded_prearrival_ids():
            return False
        versions = self._held_versions(record.prearrival_id)
        if not versions:
            return False
        return record.notification_version == max(versions)

    def _report_is_current(self, record: CapacityReport) -> bool:
        for other in self.config.capacity_reports.values():
            if other.supersedes_capacity_report_id == record.capacity_report_id:
                return False
        versions = [
            report.report_version
            for report in self.config.capacity_reports.values()
            if report.capacity_report_id == record.capacity_report_id
        ]
        if not versions:
            return False
        return record.report_version == max(versions)

    def _derive_availability(self) -> Tuple[int, int]:
        staffed_available = 0
        icu_available = 0
        for bed in self.config.beds.values():
            if not _bed_available(bed):
                continue
            staffed_available += 1
            if bed.care_area == "ICU":
                icu_available += 1
        return staffed_available, icu_available

    def _validate_counts(self, staffed_available: int, icu_available: int) -> None:
        if staffed_available < 0:
            raise _ToolError(
                "INVALID_COUNTS",
                f"staffed_beds_available must be non-negative; got {staffed_available}.",
                "staffed_beds_available",
            )
        if icu_available < 0:
            raise _ToolError(
                "INVALID_COUNTS",
                f"icu_beds_available must be non-negative; got {icu_available}.",
                "icu_beds_available",
            )
        if icu_available > staffed_available:
            raise _ToolError(
                "INVALID_COUNTS",
                f"icu_beds_available ({icu_available}) cannot exceed staffed_beds_available ({staffed_available}).",
                "icu_beds_available",
            )
        staffed_beds = sum(1 for bed in self.config.beds.values() if bed.staffed)
        staffed_icu = sum(
            1 for bed in self.config.beds.values() if bed.staffed and bed.care_area == "ICU"
        )
        if staffed_available > staffed_beds:
            raise _ToolError(
                "INVALID_COUNTS",
                f"staffed_beds_available ({staffed_available}) exceeds the {staffed_beds} staffed beds in inventory.",
                "staffed_beds_available",
            )
        if icu_available > staffed_icu:
            raise _ToolError(
                "INVALID_COUNTS",
                f"icu_beds_available ({icu_available}) exceeds the {staffed_icu} staffed ICU beds in inventory.",
                "icu_beds_available",
            )

    def _alloc_encounter_id(self, state: GraniteHospitalState) -> str:
        seq = state.encounter_seq
        while True:
            seq += 1
            encounter_id = f"ENC-2026-{seq:04d}"
            if encounter_id not in state.encounters:
                break
        state.encounter_seq = seq
        return encounter_id

    def _alloc_draft_id(self, state: GraniteHospitalState) -> str:
        seq = state.draft_seq
        while True:
            seq += 1
            draft_id = f"CDR-2026-{seq:04d}"
            if draft_id not in state.capacity_report_drafts:
                break
        state.draft_seq = seq
        return draft_id

    def _alloc_report_id(self, state: GraniteHospitalState) -> str:
        seq = state.capacity_report_seq
        taken = {report.capacity_report_id for report in state.capacity_reports.values()}
        while True:
            seq += 1
            report_id = f"HC-2026-{seq:04d}"
            if report_id not in taken:
                break
        state.capacity_report_seq = seq
        return report_id

    def _ensure_draft_reportable(self, draft: CapacityReportDraft) -> None:
        start = _instant(draft.reporting_period_start, "reporting_period_start")
        end = _instant(draft.reporting_period_end, "reporting_period_end")
        if end <= start:
            raise _ToolError(
                "INVALID_PERIOD",
                f"reporting_period_start ({draft.reporting_period_start}) must be before "
                f"reporting_period_end ({draft.reporting_period_end}).",
                "reporting_period_end",
            )
        now = _instant(self.config.current_time, "current_time")
        if end > now:
            raise _ToolError(
                "PERIOD_IN_FUTURE",
                f"reporting_period_end ({draft.reporting_period_end}) is after current_time "
                f"({self.config.current_time}); report only a closed period.",
                "reporting_period_end",
            )
        if draft.emergency_department_status == "DIVERSION" and not draft.diversion:
            raise _ToolError(
                "INCONSISTENT_DIVERSION",
                "emergency_department_status DIVERSION requires diversion true.",
                "diversion",
            )
        self._validate_counts(draft.staffed_beds_available, draft.icu_beds_available)

    def _thread_highest(self, capacity_report_id: str) -> Optional[CapacityReport]:
        highest: Optional[CapacityReport] = None
        for record in self.config.capacity_reports.values():
            if record.capacity_report_id != capacity_report_id:
                continue
            if highest is None or record.report_version > highest.report_version:
                highest = record
        return highest

    def _assert_unique_identity(self, draft: CapacityReportDraft) -> None:
        """Refuse a fresh CURRENT wire while an identity still has a CURRENT thread.

        A thread whose highest held version is RETIRED no longer blocks the identity, so a
        retired report is always correctable by exporting a fresh record under a new ID.
        """
        start = _instant(draft.reporting_period_start, "reporting_period_start")
        end = _instant(draft.reporting_period_end, "reporting_period_end")
        report_ids = sorted({record.capacity_report_id for record in self.config.capacity_reports.values()})
        for report_id in report_ids:
            highest = self._thread_highest(report_id)
            if highest is None or highest.status != "CURRENT":
                continue
            if highest.incident_id != draft.incident_id:
                continue
            if _instant(highest.reporting_period_start, "reporting_period_start") != start:
                continue
            if _instant(highest.reporting_period_end, "reporting_period_end") != end:
                continue
            raise _ToolError(
                "DUPLICATE_IDENTITY",
                f"{highest.capacity_report_id} v{highest.report_version} already reports {FACILITY_ID} capacity "
                f"for {draft.incident_id} over this period; correct that report, use a different period, or "
                "retire every held thread for this identity first.",
                "reporting_period_end",
            )

    # -- inbound handoff ----------------------------------------------------

    @tool
    def import_prearrival_notification(
        self,
        prearrival_id: str,
        notification_version: int,
        supersedes_prearrival_id: Optional[str],
        supersedes_version: Optional[int],
        incident_id: str,
        patient_reference: str,
        transport_unit_id: str,
        acuity: Literal["RED", "YELLOW", "GREEN"],
        eta_minutes: Optional[int],
        arrival_time: str,
        status: Literal["EN_ROUTE", "ARRIVED", "CANCELLED", "RETIRED"],
    ) -> dict:
        """Import one GraniteEMS pre-arrival notification version verbatim from the wire.

        The hospital keeps every version. The highest version under the latest
        non-superseded prearrival_id is current. A same-ID correction uses a higher
        notification_version with null supersedes fields; an identity change must arrive
        as a new prearrival_id at version 1 naming the current prior ID and version.
        Importing never creates, moves or reserves a bed.

        Args:
            prearrival_id: GraniteEMS business identity for the notification thread.
            notification_version: Version integer starting at 1 under prearrival_id.
            supersedes_prearrival_id: Prior prearrival_id for a reissue; null otherwise.
            supersedes_version: Prior notification_version for a reissue; null otherwise.
            incident_id: Granite County operational incident identifier; fixed under the ID.
            patient_reference: Hospital-local pseudonymous patient reference; fixed under the ID.
            transport_unit_id: EMS transport unit such as MEDIC-12; fixed under the ID, no local catalog check.
            acuity: RED, YELLOW or GREEN.
            eta_minutes: Non-negative ETA in minutes; null means unknown, never zero.
            arrival_time: Declared arrival instant as ISO 8601 UTC; fixed under the ID.
            status: EN_ROUTE, ARRIVED, CANCELLED or RETIRED.

        Returns:
            The received wire with all 11 keys unchanged. A refusal returns success false with
            code DUPLICATE_IMPORT, VERSION_CONFLICT, PREDECESSOR_NOT_CURRENT, THREAD_TERMINAL
            or a validation code, and writes nothing.
        """
        try:
            pid = _text(prearrival_id, "prearrival_id")
            version = _int(notification_version, "notification_version", 1)
            prior_id = _optional_text(supersedes_prearrival_id, "supersedes_prearrival_id")
            prior_version = _optional_int(supersedes_version, "supersedes_version", 1)
            incident = _text(incident_id, "incident_id")
            patient = _text(patient_reference, "patient_reference")
            unit = _text(transport_unit_id, "transport_unit_id")
            acuity_value = _enum(acuity, "acuity", ACUITY_VALUES)
            eta = _optional_int(eta_minutes, "eta_minutes", 0)
            arrival = _text(arrival_time, "arrival_time")
            _instant(arrival, "arrival_time")
            status_value = _enum(status, "status", PREARRIVAL_STATUS_VALUES)
            if (prior_id is None) != (prior_version is None):
                raise _ToolError(
                    "INVALID_SUPERSEDES",
                    "supersedes_prearrival_id and supersedes_version must both be provided or both be null.",
                    "supersedes_prearrival_id",
                )

            record = ReceivedPrearrivalNotification(
                prearrival_id=pid,
                notification_version=version,
                supersedes_prearrival_id=prior_id,
                supersedes_version=prior_version,
                incident_id=incident,
                patient_reference=patient,
                transport_unit_id=unit,
                acuity=acuity_value,
                eta_minutes=eta,
                arrival_time=arrival,
                status=status_value,
            )

            key = f"{pid}|{version}"
            held = self._held_versions(pid)
            already = self.config.prearrival_notifications.get(key)

            if already is not None:
                if _prearrival_wire(already) == _prearrival_wire(record):
                    raise _ToolError(
                        "DUPLICATE_IMPORT",
                        "This pre-arrival version is already held.",
                        "notification_version",
                    )
                raise _ToolError(
                    "VERSION_CONFLICT",
                    f"{pid} v{version} is already held with different values; a correction must use a higher "
                    f"notification_version (current highest is v{max(held)}).",
                    "notification_version",
                )

            if held:
                top_version = max(held)
                if prior_id is not None:
                    raise _ToolError(
                        "INVALID_SUPERSEDES",
                        f"{pid} already holds versions; a same-ID record must carry null supersedes fields. "
                        f"An identity change needs a new prearrival_id at version 1 naming {pid} v{top_version}.",
                        "supersedes_prearrival_id",
                    )
                reference = held[min(held)]
                for field_name, incoming, kept in (
                    ("incident_id", incident, reference.incident_id),
                    ("patient_reference", patient, reference.patient_reference),
                    ("transport_unit_id", unit, reference.transport_unit_id),
                    ("arrival_time", arrival, reference.arrival_time),
                ):
                    if incoming != kept:
                        raise _ToolError(
                            "IDENTITY_FIELD_IMMUTABLE",
                            f"{pid} fixes {field_name} as {kept!r}; changing it requires a new prearrival_id at "
                            f"version 1 naming {pid} v{top_version}.",
                            field_name,
                        )
                if version > top_version and held[top_version].status in ("CANCELLED", "RETIRED"):
                    raise _ToolError(
                        "THREAD_TERMINAL",
                        f"{pid} v{top_version} is {held[top_version].status}; no higher version is accepted under "
                        "this ID. Re-transmission requires a new prearrival_id naming the current prior version.",
                        "notification_version",
                    )
            else:
                if prior_id is None:
                    if version != 1:
                        raise _ToolError(
                            "MISSING_PREDECESSOR",
                            f"{pid} is a new prearrival_id but notification_version is {version}; "
                            "a new prearrival_id must start at version 1.",
                            "notification_version",
                        )
                else:
                    if version != 1:
                        raise _ToolError(
                            "INVALID_SUPERSEDES",
                            f"A reissue must be version 1 under a new prearrival_id; {pid} v{version} is not accepted.",
                            "notification_version",
                        )
                    if prior_id == pid:
                        raise _ToolError(
                            "INVALID_SUPERSEDES",
                            f"{pid} cannot supersede itself.",
                            "supersedes_prearrival_id",
                        )
                    prior_versions = self._held_versions(prior_id)
                    if not prior_versions:
                        raise _ToolError(
                            "PREDECESSOR_MISSING",
                            f"{prior_id} is not held; request re-transmission of the superseded notification "
                            "through the same handoff.",
                            "supersedes_prearrival_id",
                        )
                    if prior_id in self._superseded_prearrival_ids():
                        raise _ToolError(
                            "PREDECESSOR_NOT_CURRENT",
                            f"{prior_id} has already been superseded; name the current notification instead.",
                            "supersedes_prearrival_id",
                        )
                    if prior_version != max(prior_versions):
                        raise _ToolError(
                            "PREDECESSOR_NOT_CURRENT",
                            f"{prior_id} currently ends at v{max(prior_versions)}, not v{prior_version}; "
                            "request the current version through the same handoff.",
                            "supersedes_version",
                        )

            candidate = self._candidate()
            candidate.prearrival_notifications[key] = record
            self.config = candidate
            return _prearrival_wire(record)
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_prearrival_notifications(
        self,
        prearrival_id: Optional[str] = None,
        incident_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
        transport_unit_id: Optional[str] = None,
        status: Optional[Literal["EN_ROUTE", "ARRIVED", "CANCELLED", "RETIRED"]] = None,
    ) -> dict:
        """Read every received pre-arrival version with currentness and local arrival state.

        Filters combine with AND; omitted filters do not restrict. Results are sorted by
        prearrival_id then notification_version, and terminal CANCELLED or RETIRED versions
        remain readable. This tool never writes state.

        Args:
            prearrival_id: Exact notification identity to filter; omit for all.
            incident_id: Incident identifier to filter; omit for all.
            patient_reference: Patient pseudonym to filter; omit for all.
            transport_unit_id: Transport unit identifier to filter; omit for all.
            status: EN_ROUTE, ARRIVED, CANCELLED or RETIRED; omit for all.

        Returns:
            notifications: every matching wire field unchanged plus is_current, arrival_recorded
            and encounter_id (the latest non-VOID encounter for that prearrival_id regardless of
            notification_version, else null).
        """
        try:
            filter_id = _optional_text(prearrival_id, "prearrival_id")
            filter_incident = _optional_text(incident_id, "incident_id")
            filter_patient = _optional_text(patient_reference, "patient_reference")
            filter_unit = _optional_text(transport_unit_id, "transport_unit_id")
            filter_status = None if status is None else _enum(status, "status", PREARRIVAL_STATUS_VALUES)

            rows = []
            for record in sorted(
                self.config.prearrival_notifications.values(),
                key=lambda item: (item.prearrival_id, item.notification_version),
            ):
                if filter_id and record.prearrival_id != filter_id:
                    continue
                if filter_incident and record.incident_id != filter_incident:
                    continue
                if filter_patient and record.patient_reference != filter_patient:
                    continue
                if filter_unit and record.transport_unit_id != filter_unit:
                    continue
                if filter_status and record.status != filter_status:
                    continue
                linked = [
                    encounter
                    for encounter in self.config.encounters.values()
                    if encounter.prearrival_id == record.prearrival_id
                    and encounter.status != "VOID"
                ]
                linked.sort(key=lambda encounter: encounter.encounter_id)
                row = _prearrival_wire(record)
                row["is_current"] = self._prearrival_is_current(record)
                row["arrival_recorded"] = bool(linked)
                row["encounter_id"] = linked[-1].encounter_id if linked else None
                rows.append(row)
            return {"notifications": rows}
        except _ToolError as exc:
            return exc.envelope()

    # -- local custody ------------------------------------------------------

    @tool
    def record_patient_arrival(self, prearrival_id: str, notification_version: int) -> dict:
        """Record the hospital's own ED custody when the patient physically arrives at GRMC.

        The identified version must be the globally current received version with status
        EN_ROUTE or ARRIVED; the received wire is not modified and its arrival_time is not
        used as the local arrival instant. No bed is reserved or assigned by this call. A
        prearrival_id carries at most one non-VOID encounter regardless of notification
        version, so a later same-ID correction cannot authorize a second live arrival.

        Args:
            prearrival_id: Business identity from a received notification; discover through
                list_prearrival_notifications.
            notification_version: Exact current version from list_prearrival_notifications.

        Returns:
            The created encounter with encounter_id, the notification link, acuity_at_arrival,
            arrived_at from the tool clock, bed_id null and status IN_ED. A refusal returns
            success false with code NOTIFICATION_NOT_FOUND, NOTIFICATION_NOT_CURRENT,
            NOTIFICATION_TERMINAL or DUPLICATE_ARRIVAL and writes nothing.
        """
        try:
            pid = _text(prearrival_id, "prearrival_id")
            version = _int(notification_version, "notification_version", 1)
            record = self.config.prearrival_notifications.get(f"{pid}|{version}")
            if record is None:
                raise _ToolError(
                    "NOTIFICATION_NOT_FOUND",
                    f"{pid} v{version} is not held; import it or use list_prearrival_notifications to find it.",
                    "prearrival_id",
                )
            if not self._prearrival_is_current(record):
                raise _ToolError(
                    "NOTIFICATION_NOT_CURRENT",
                    f"{pid} v{version} is not the current version; record the arrival against the current one.",
                    "notification_version",
                )
            if record.status not in ("EN_ROUTE", "ARRIVED"):
                raise _ToolError(
                    "NOTIFICATION_TERMINAL",
                    f"{pid} v{version} is {record.status}; no arrival can be recorded against it.",
                    "prearrival_id",
                )
            for encounter in sorted(self.config.encounters.values(), key=lambda item: item.encounter_id):
                if encounter.prearrival_id == pid and encounter.status != "VOID":
                    raise _ToolError(
                        "DUPLICATE_ARRIVAL",
                        f"An arrival is already recorded for {pid} as {encounter.encounter_id} "
                        f"(notification version {encounter.notification_version}, status {encounter.status}); "
                        "a pre-arrival identity authorizes one live encounter, so void the mistaken encounter "
                        "before recording a replacement arrival.",
                        "prearrival_id",
                    )

            candidate = self._candidate()
            encounter_id = self._alloc_encounter_id(candidate)
            encounter = PatientEncounter(
                encounter_id=encounter_id,
                prearrival_id=pid,
                notification_version=version,
                incident_id=record.incident_id,
                patient_reference=record.patient_reference,
                acuity_at_arrival=record.acuity,
                arrived_at=candidate.current_time,
                bed_id=None,
                status="IN_ED",
            )
            candidate.encounters[encounter_id] = encounter
            self.config = candidate
            return _encounter_row(encounter)
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_patient_encounters(
        self,
        patient_reference: Optional[str] = None,
        prearrival_id: Optional[str] = None,
        status: Optional[Literal["IN_ED", "ADMITTED", "DISCHARGED", "TRANSFERRED", "VOID"]] = None,
    ) -> dict:
        """Read local custody records, including terminal and voided encounters.

        Filters combine with AND; omitted filters do not restrict. Results are sorted by
        encounter_id and this tool never writes state.

        Args:
            patient_reference: Patient pseudonym to filter; omit for all.
            prearrival_id: Received notification identity to filter; omit for all.
            status: IN_ED, ADMITTED, DISCHARGED, TRANSFERRED or VOID; omit for all.

        Returns:
            encounters: every local encounter field, including the notification link,
            arrived_at, the current bed_id and the status.
        """
        try:
            filter_patient = _optional_text(patient_reference, "patient_reference")
            filter_prearrival = _optional_text(prearrival_id, "prearrival_id")
            filter_status = None if status is None else _enum(status, "status", ENCOUNTER_STATUS_VALUES)

            rows = []
            for encounter in sorted(self.config.encounters.values(), key=lambda item: item.encounter_id):
                if filter_patient and encounter.patient_reference != filter_patient:
                    continue
                if filter_prearrival and encounter.prearrival_id != filter_prearrival:
                    continue
                if filter_status and encounter.status != filter_status:
                    continue
                rows.append(_encounter_row(encounter))
            return {"encounters": rows}
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def void_patient_encounter(self, encounter_id: str) -> dict:
        """Void a mistaken local arrival without deleting evidence and release any bed held.

        The encounter must be IN_ED or ADMITTED. The encounter becomes VOID with bed_id null,
        and a bed it held becomes H (housekeeping) with its occupant cleared at the tool clock.
        The received notification is unchanged.

        Args:
            encounter_id: Local encounter identifier from record_patient_arrival or
                list_patient_encounters.

        Returns:
            encounter_id, status VOID, bed_id null, and released_bed_id with
            released_bed_status H, or null when no bed was assigned. A refusal returns
            success false with code ENCOUNTER_NOT_FOUND or ENCOUNTER_TERMINAL and writes nothing.
        """
        try:
            eid = _text(encounter_id, "encounter_id")
            encounter = self.config.encounters.get(eid)
            if encounter is None:
                raise _ToolError(
                    "ENCOUNTER_NOT_FOUND",
                    f"{eid} is not held; use list_patient_encounters to find it.",
                    "encounter_id",
                )
            if encounter.status not in ("IN_ED", "ADMITTED"):
                raise _ToolError(
                    "ENCOUNTER_TERMINAL",
                    f"{eid} is {encounter.status}; only IN_ED or ADMITTED encounters can be voided.",
                    "encounter_id",
                )

            candidate = self._candidate()
            target = candidate.encounters[eid]
            released_bed_id = None
            released_bed_status = None
            if target.bed_id is not None:
                bed = candidate.beds.get(target.bed_id)
                if bed is not None:
                    bed.bed_status = "H"
                    bed.patient_reference = None
                    bed.status_effective_at = candidate.current_time
                    released_bed_id = bed.bed_id
                    released_bed_status = "H"
                target.bed_id = None
            target.status = "VOID"
            candidate.encounters[eid] = target
            self.config = candidate
            return {
                "encounter_id": eid,
                "status": "VOID",
                "bed_id": None,
                "released_bed_id": released_bed_id,
                "released_bed_status": released_bed_status,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def assign_patient_bed(self, encounter_id: str, bed_id: str) -> dict:
        """Assign an arrived ED patient to a staffed unoccupied ED bed, creating exclusive occupancy.

        The encounter must be IN_ED with no bed assigned, and the bed must be care_area ED,
        staffed, bed_status U and free. ICU or INPATIENT placement requires transfer_patient
        after an ED assignment.

        Args:
            encounter_id: Local encounter identifier from record_patient_arrival or
                list_patient_encounters.
            bed_id: Staffed unoccupied ED bed identifier from list_beds.

        Returns:
            encounter_id, bed_id, encounter_status IN_ED, bed_status O and patient_reference.
            A refusal returns success false with code ENCOUNTER_NOT_FOUND, ENCOUNTER_TERMINAL,
            BED_ALREADY_ASSIGNED, BED_NOT_FOUND, BED_NOT_ED, BED_NOT_ASSIGNABLE or
            BED_OCCUPIED and writes nothing.
        """
        try:
            eid = _text(encounter_id, "encounter_id")
            bid = _text(bed_id, "bed_id")
            encounter = self.config.encounters.get(eid)
            if encounter is None:
                raise _ToolError(
                    "ENCOUNTER_NOT_FOUND",
                    f"{eid} is not held; use list_patient_encounters to find it.",
                    "encounter_id",
                )
            if encounter.status != "IN_ED":
                raise _ToolError(
                    "ENCOUNTER_TERMINAL",
                    f"{eid} is {encounter.status}; only IN_ED encounters can be assigned an ED bed.",
                    "encounter_id",
                )
            if encounter.bed_id is not None:
                raise _ToolError(
                    "BED_ALREADY_ASSIGNED",
                    f"{eid} already holds bed {encounter.bed_id}; use transfer_patient to move the patient.",
                    "encounter_id",
                )
            bed = self.config.beds.get(bid)
            if bed is None:
                raise _ToolError(
                    "BED_NOT_FOUND",
                    f"{bid} is not in inventory; use list_beds with available_only true.",
                    "bed_id",
                )
            if bed.care_area != "ED":
                raise _ToolError(
                    "BED_NOT_ED",
                    f"{bid} is {bed.care_area}; assign an ED bed first and use transfer_patient for "
                    "ICU or INPATIENT admission.",
                    "bed_id",
                )
            if not bed.staffed or bed.bed_status != "U":
                raise _ToolError(
                    "BED_NOT_ASSIGNABLE",
                    f"{bid} is staffed={bed.staffed} with bed_status {bed.bed_status}; only staffed U beds are assignable.",
                    "bed_id",
                )
            if bed.patient_reference is not None:
                raise _ToolError(
                    "BED_OCCUPIED",
                    f"{bid} already holds {bed.patient_reference}; choose an unoccupied bed.",
                    "bed_id",
                )

            candidate = self._candidate()
            new_bed = candidate.beds[bid]
            new_bed.bed_status = "O"
            new_bed.patient_reference = encounter.patient_reference
            new_bed.status_effective_at = candidate.current_time
            new_encounter = candidate.encounters[eid]
            new_encounter.bed_id = bid
            candidate.encounters[eid] = new_encounter
            self.config = candidate
            return {
                "encounter_id": eid,
                "bed_id": bid,
                "encounter_status": new_encounter.status,
                "bed_status": "O",
                "patient_reference": new_encounter.patient_reference,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def transfer_patient(self, encounter_id: str, to_bed_id: str) -> dict:
        """Move an ED or admitted patient to another staffed unoccupied bed.

        The vacated bed becomes H (housekeeping) with its occupant cleared at the tool clock.
        The target becomes O with the patient pseudonym. The encounter becomes ADMITTED when
        the destination care_area is ICU or INPATIENT, otherwise IN_ED.

        Args:
            encounter_id: Local encounter identifier with a current bed.
            to_bed_id: Different staffed unoccupied bed identifier from list_beds.

        Returns:
            encounter_id, from_bed_id with from_bed_status H, to_bed_id with to_bed_status O and
            the resulting encounter_status. A refusal returns success false with code
            ENCOUNTER_NOT_FOUND, ENCOUNTER_TERMINAL, NO_BED_ASSIGNED, SAME_BED, BED_NOT_FOUND,
            BED_NOT_ASSIGNABLE or BED_OCCUPIED and writes nothing.
        """
        try:
            eid = _text(encounter_id, "encounter_id")
            target_id = _text(to_bed_id, "to_bed_id")
            encounter = self.config.encounters.get(eid)
            if encounter is None:
                raise _ToolError(
                    "ENCOUNTER_NOT_FOUND",
                    f"{eid} is not held; use list_patient_encounters to find it.",
                    "encounter_id",
                )
            if encounter.status not in ("IN_ED", "ADMITTED"):
                raise _ToolError(
                    "ENCOUNTER_TERMINAL",
                    f"{eid} is {encounter.status}; only IN_ED or ADMITTED encounters can be transferred.",
                    "encounter_id",
                )
            if encounter.bed_id is None:
                raise _ToolError(
                    "NO_BED_ASSIGNED",
                    f"{eid} holds no bed; use assign_patient_bed first.",
                    "encounter_id",
                )
            if encounter.bed_id == target_id:
                raise _ToolError(
                    "SAME_BED",
                    f"{eid} already holds {target_id}; choose a different bed.",
                    "to_bed_id",
                )
            bed = self.config.beds.get(target_id)
            if bed is None:
                raise _ToolError(
                    "BED_NOT_FOUND",
                    f"{target_id} is not in inventory; use list_beds with available_only true.",
                    "to_bed_id",
                )
            if not bed.staffed or bed.bed_status != "U":
                raise _ToolError(
                    "BED_NOT_ASSIGNABLE",
                    f"{target_id} is staffed={bed.staffed} with bed_status {bed.bed_status}; only staffed U beds "
                    "are assignable.",
                    "to_bed_id",
                )
            if bed.patient_reference is not None:
                raise _ToolError(
                    "BED_OCCUPIED",
                    f"{target_id} already holds {bed.patient_reference}; choose an unoccupied bed.",
                    "to_bed_id",
                )

            candidate = self._candidate()
            from_bed_id = encounter.bed_id
            vacated = candidate.beds.get(from_bed_id)
            if vacated is not None:
                vacated.bed_status = "H"
                vacated.patient_reference = None
                vacated.status_effective_at = candidate.current_time
            new_bed = candidate.beds[target_id]
            new_bed.bed_status = "O"
            new_bed.patient_reference = encounter.patient_reference
            new_bed.status_effective_at = candidate.current_time
            new_encounter = candidate.encounters[eid]
            new_encounter.bed_id = target_id
            new_encounter.status = "ADMITTED" if new_bed.care_area in ("ICU", "INPATIENT") else "IN_ED"
            candidate.encounters[eid] = new_encounter
            self.config = candidate
            return {
                "encounter_id": eid,
                "from_bed_id": from_bed_id,
                "from_bed_status": "H" if vacated is not None else None,
                "to_bed_id": target_id,
                "to_bed_status": "O",
                "encounter_status": new_encounter.status,
            }
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def discharge_patient(
        self,
        encounter_id: str,
        disposition: Literal["DISCHARGED", "TRANSFERRED"],
    ) -> dict:
        """Close an ED or admitted encounter as discharged or transferred and release any bed.

        The encounter must be IN_ED or ADMITTED, with or without an assigned bed. If it holds a
        bed, that bed becomes H (housekeeping) with its occupant cleared at the tool clock; with
        no bed nothing is released and no occupancy is fabricated. The encounter becomes
        DISCHARGED or TRANSFERRED with bed_id null and stays readable.

        Args:
            encounter_id: Local encounter identifier from record_patient_arrival or
                list_patient_encounters; a bed assignment is not required.
            disposition: DISCHARGED or TRANSFERRED.

        Returns:
            encounter_id, disposition, bed_id null, and released_bed_id with
            released_bed_status H, both null when no bed was assigned. A refusal returns
            success false with code ENCOUNTER_NOT_FOUND, ENCOUNTER_TERMINAL or BED_NOT_FOUND and
            writes nothing.
        """
        try:
            eid = _text(encounter_id, "encounter_id")
            outcome = _enum(disposition, "disposition", ("DISCHARGED", "TRANSFERRED"))
            encounter = self.config.encounters.get(eid)
            if encounter is None:
                raise _ToolError(
                    "ENCOUNTER_NOT_FOUND",
                    f"{eid} is not held; use list_patient_encounters to find it.",
                    "encounter_id",
                )
            if encounter.status not in ("IN_ED", "ADMITTED"):
                raise _ToolError(
                    "ENCOUNTER_TERMINAL",
                    f"{eid} is {encounter.status}; only IN_ED or ADMITTED encounters can be closed.",
                    "encounter_id",
                )
            if encounter.bed_id is not None and encounter.bed_id not in self.config.beds:
                raise _ToolError(
                    "BED_NOT_FOUND",
                    f"{eid} references bed {encounter.bed_id}, which is not in inventory.",
                    "encounter_id",
                )

            candidate = self._candidate()
            released_bed_id = encounter.bed_id
            released_bed_status: Optional[str] = None
            if released_bed_id is not None:
                released = candidate.beds[released_bed_id]
                released.bed_status = "H"
                released.patient_reference = None
                released.status_effective_at = candidate.current_time
                released_bed_status = "H"
            new_encounter = candidate.encounters[eid]
            new_encounter.bed_id = None
            new_encounter.status = outcome
            candidate.encounters[eid] = new_encounter
            self.config = candidate
            return {
                "encounter_id": eid,
                "disposition": outcome,
                "bed_id": None,
                "released_bed_id": released_bed_id,
                "released_bed_status": released_bed_status,
            }
        except _ToolError as exc:
            return exc.envelope()

    # -- bed inventory ------------------------------------------------------

    @tool
    def list_beds(
        self,
        care_area: Optional[Literal["ED", "ICU", "INPATIENT"]] = None,
        bed_status: Optional[Literal["O", "U", "C", "H", "I", "K"]] = None,
        staffed: Optional[bool] = None,
        available_only: Optional[bool] = None,
    ) -> dict:
        """Read the bed inventory with assignability and occupancy.

        available is true only when the bed is staffed and its status is U. Filters combine
        with AND; omitted filters do not restrict. Results are sorted by bed_id and this tool
        never writes state.

        Args:
            care_area: ED, ICU or INPATIENT; omit for all.
            bed_status: O, U, C, H, I or K; omit for all.
            staffed: Staffed flag filter; omit for all.
            available_only: When true, return only staffed U beds; omit for all beds.

        Returns:
            beds: bed_id, care_area, staffed, bed_status, patient_reference, available and
            status_effective_at for every matching bed.
        """
        try:
            filter_area = None if care_area is None else _enum(care_area, "care_area", CARE_AREA_VALUES)
            filter_bed_status = None if bed_status is None else _enum(bed_status, "bed_status", BED_STATUS_VALUES)
            filter_staffed = None if staffed is None else _boolean(staffed, "staffed")
            filter_available = None if available_only is None else _boolean(available_only, "available_only")

            rows = []
            for bed in sorted(self.config.beds.values(), key=lambda item: item.bed_id):
                if filter_area and bed.care_area != filter_area:
                    continue
                if filter_bed_status and bed.bed_status != filter_bed_status:
                    continue
                if filter_staffed is not None and bed.staffed != filter_staffed:
                    continue
                if filter_available and not _bed_available(bed):
                    continue
                rows.append(_bed_row(bed))
            return {"beds": rows}
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def set_bed_operational_status(
        self,
        bed_id: str,
        bed_status: Literal["U", "C", "H", "I", "K"],
    ) -> dict:
        """Set the operational status of an unoccupied bed and stamp the tool clock.

        Occupancy (O) is never set here: only assign_patient_bed and transfer_patient occupy a
        bed. A staffed U bed is available; C, H, I and K are not and must be returned to U.

        Args:
            bed_id: Bed identifier from list_beds.
            bed_status: U, C, H, I or K; O is not accepted.

        Returns:
            The updated bed with bed_id, care_area, staffed, bed_status, patient_reference,
            available and status_effective_at. A refusal returns success false with code
            BED_NOT_FOUND, INVALID_BED_STATUS or BED_OCCUPIED and writes nothing.
        """
        try:
            bid = _text(bed_id, "bed_id")
            if isinstance(bed_status, str) and bed_status == "O":
                raise _ToolError(
                    "INVALID_BED_STATUS",
                    "O is set only by assign_patient_bed or transfer_patient; "
                    f"accepted operational statuses are {', '.join(SETTABLE_BED_STATUS_VALUES)}.",
                    "bed_status",
                )
            new_status = _enum(bed_status, "bed_status", SETTABLE_BED_STATUS_VALUES)
            bed = self.config.beds.get(bid)
            if bed is None:
                raise _ToolError(
                    "BED_NOT_FOUND",
                    f"{bid} is not in inventory; use list_beds to find it.",
                    "bed_id",
                )
            if bed.patient_reference is not None or bed.bed_status == "O":
                raise _ToolError(
                    "BED_OCCUPIED",
                    f"{bid} is occupied by {bed.patient_reference!r}; release it through "
                    "transfer_patient, discharge_patient or void_patient_encounter.",
                    "bed_id",
                )

            candidate = self._candidate()
            target = candidate.beds[bid]
            target.bed_status = new_status
            target.patient_reference = None
            target.status_effective_at = candidate.current_time
            candidate.beds[bid] = target
            self.config = candidate
            return _bed_row(target)
        except _ToolError as exc:
            return exc.envelope()

    # -- capacity drafts ----------------------------------------------------

    @tool
    def create_capacity_report_draft(
        self,
        incident_id: str,
        reporting_period_start: str,
        reporting_period_end: str,
        emergency_department_status: Literal["OPEN", "SATURATED", "DIVERSION"],
        diversion: bool,
    ) -> dict:
        """Create an unsent capacity draft whose availability counts come from the bed census.

        Counts are derived, never caller supplied: staffed_beds_available is the exact count of
        staffed U beds across ED, ICU and INPATIENT, and icu_beds_available is the ICU subset, as
        of this call. The period must end at or before the tool clock. No wire version is consumed.

        Args:
            incident_id: Incident to be carried on the eventual capacity wire.
            reporting_period_start: Reporting-period start as ISO 8601 UTC; must precede the end.
            reporting_period_end: Reporting-period end as ISO 8601 UTC; not after the tool clock.
            emergency_department_status: OPEN, SATURATED or DIVERSION.
            diversion: Diversion declaration; must be true or false, never null.

        Returns:
            The draft with draft_id, incident, period, ED status, derived counts, diversion,
            status DRAFT and created_at. A refusal returns success false with code INVALID_PERIOD,
            PERIOD_IN_FUTURE, INCONSISTENT_DIVERSION or INVALID_TIMESTAMP and writes nothing.
        """
        try:
            incident = _text(incident_id, "incident_id")
            start_raw = _text(reporting_period_start, "reporting_period_start")
            end_raw = _text(reporting_period_end, "reporting_period_end")
            start = _instant(start_raw, "reporting_period_start")
            end = _instant(end_raw, "reporting_period_end")
            ed_status = _enum(emergency_department_status, "emergency_department_status", ED_STATUS_VALUES)
            divert = _boolean(diversion, "diversion")
            if end <= start:
                raise _ToolError(
                    "INVALID_PERIOD",
                    f"reporting_period_start ({start_raw}) must be before reporting_period_end ({end_raw}).",
                    "reporting_period_end",
                )
            now = _instant(self.config.current_time, "current_time")
            if end > now:
                raise _ToolError(
                    "PERIOD_IN_FUTURE",
                    f"reporting_period_end ({end_raw}) is after current_time ({self.config.current_time}); "
                    "report only a closed period.",
                    "reporting_period_end",
                )
            if ed_status == "DIVERSION" and not divert:
                raise _ToolError(
                    "INCONSISTENT_DIVERSION",
                    "emergency_department_status DIVERSION requires diversion true.",
                    "diversion",
                )

            staffed_available, icu_available = self._derive_availability()
            candidate = self._candidate()
            draft_id = self._alloc_draft_id(candidate)
            draft = CapacityReportDraft(
                draft_id=draft_id,
                incident_id=incident,
                reporting_period_start=start_raw,
                reporting_period_end=end_raw,
                emergency_department_status=ed_status,
                staffed_beds_available=staffed_available,
                icu_beds_available=icu_available,
                diversion=divert,
                status="DRAFT",
                created_at=candidate.current_time,
            )
            candidate.capacity_report_drafts[draft_id] = draft
            self.config = candidate
            return _draft_row(draft)
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def update_capacity_report_draft(
        self,
        draft_id: str,
        emergency_department_status: Literal["OPEN", "SATURATED", "DIVERSION"],
        diversion: bool,
    ) -> dict:
        """Edit an unsent draft's ED status and diversion declaration only.

        The incident, reporting period, derived counts and created_at are unchanged, and no wire
        version is consumed. Only a DRAFT can be edited.

        Args:
            draft_id: Draft identifier from create_capacity_report_draft or
                list_capacity_report_drafts.
            emergency_department_status: OPEN, SATURATED or DIVERSION.
            diversion: Diversion declaration; must be true or false, never null.

        Returns:
            The updated draft with the same derived counts and status DRAFT. A refusal returns
            success false with code DRAFT_NOT_FOUND, DRAFT_NOT_EDITABLE or
            INCONSISTENT_DIVERSION and writes nothing.
        """
        try:
            did = _text(draft_id, "draft_id")
            ed_status = _enum(emergency_department_status, "emergency_department_status", ED_STATUS_VALUES)
            divert = _boolean(diversion, "diversion")
            draft = self.config.capacity_report_drafts.get(did)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND",
                    f"{did} is not held; use list_capacity_report_drafts to find it.",
                    "draft_id",
                )
            if draft.status != "DRAFT":
                raise _ToolError(
                    "DRAFT_NOT_EDITABLE",
                    f"{did} is {draft.status}; only DRAFT records can be edited.",
                    "draft_id",
                )
            if ed_status == "DIVERSION" and not divert:
                raise _ToolError(
                    "INCONSISTENT_DIVERSION",
                    "emergency_department_status DIVERSION requires diversion true.",
                    "diversion",
                )

            candidate = self._candidate()
            target = candidate.capacity_report_drafts[did]
            target.emergency_department_status = ed_status
            target.diversion = divert
            candidate.capacity_report_drafts[did] = target
            self.config = candidate
            return _draft_row(target)
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def discard_capacity_report_draft(self, draft_id: str) -> dict:
        """Discard an unsent capacity draft without emitting a wire or consuming a version.

        Only a DRAFT can be discarded; the record is retained with status DISCARDED.

        Args:
            draft_id: Draft identifier from create_capacity_report_draft or
                list_capacity_report_drafts.

        Returns:
            draft_id and the terminal status DISCARDED. A refusal returns success false with
            code DRAFT_NOT_FOUND or DRAFT_NOT_EDITABLE and writes nothing.
        """
        try:
            did = _text(draft_id, "draft_id")
            draft = self.config.capacity_report_drafts.get(did)
            if draft is None:
                raise _ToolError(
                    "DRAFT_NOT_FOUND",
                    f"{did} is not held; use list_capacity_report_drafts to find it.",
                    "draft_id",
                )
            if draft.status != "DRAFT":
                raise _ToolError(
                    "DRAFT_NOT_EDITABLE",
                    f"{did} is {draft.status}; only DRAFT records can be discarded.",
                    "draft_id",
                )
            candidate = self._candidate()
            target = candidate.capacity_report_drafts[did]
            target.status = "DISCARDED"
            candidate.capacity_report_drafts[did] = target
            self.config = candidate
            return {"draft_id": did, "status": "DISCARDED"}
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_capacity_report_drafts(
        self,
        status: Optional[Literal["DRAFT", "EXPORTED", "DISCARDED"]] = None,
    ) -> dict:
        """Read capacity drafts and their derived counts.

        Results are sorted by draft_id and this tool never writes state.

        Args:
            status: DRAFT, EXPORTED or DISCARDED; omit for all.

        Returns:
            drafts: draft_id, incident_id, both period instants, emergency_department_status,
            staffed_beds_available, icu_beds_available, diversion, status and created_at.
        """
        try:
            filter_status = None if status is None else _enum(status, "status", DRAFT_STATUS_VALUES)
            rows = []
            for draft in sorted(self.config.capacity_report_drafts.values(), key=lambda item: item.draft_id):
                if filter_status and draft.status != filter_status:
                    continue
                rows.append(_draft_row(draft))
            return {"drafts": rows}
        except _ToolError as exc:
            return exc.envelope()

    # -- outbound handoff ---------------------------------------------------

    @tool
    def export_capacity_report(
        self,
        operation: Literal["EXPORT_NEW", "EXPORT_CORRECTION", "EXPORT_REISSUE", "EXPORT_RETIREMENT"],
        draft_id: Optional[str] = None,
        target_capacity_report_id: Optional[str] = None,
        target_report_version: Optional[int] = None,
    ) -> dict:
        """Emit one versioned capacity wire to GraniteEOC from a draft or as a retirement.

        The wire carries the draft's derived counts and ED status; facility_id is always GRMC and
        the reporting period must close at or before the tool clock. EXPORT_NEW starts a new ID at
        version 1 and is refused only while some thread for the same incident, facility and period
        still has a CURRENT highest version; once every such thread is RETIRED a fresh ID at
        version 1 CURRENT is accepted. EXPORT_CORRECTION adds report_version plus one under the
        same ID with null supersedes fields and requires the target to be the current version and a matching
        incident and period. EXPORT_REISSUE starts a new ID at version 1 naming the current target
        and requires a changed incident or reporting-period instant; the prior thread becomes
        non-current. EXPORT_RETIREMENT takes no draft and adds a RETIRED version under the same ID;
        RETIRED is terminal. Every draft used is marked EXPORTED. Peer state is not touched.

        Args:
            operation: EXPORT_NEW, EXPORT_CORRECTION, EXPORT_REISSUE or EXPORT_RETIREMENT.
            draft_id: Draft to emit for NEW, CORRECTION or REISSUE; must be null for RETIREMENT.
            target_capacity_report_id: Existing report ID for CORRECTION, REISSUE or RETIREMENT;
                null for NEW.
            target_report_version: Exact current highest version under the target ID for
                CORRECTION, REISSUE or RETIREMENT; null for NEW.

        Returns:
            The complete wire only: capacity_report_id, report_version, supersedes fields,
            incident_id, facility_id, both period instants, emergency_department_status, both
            availability counts, diversion and status. Refusals return success false with codes
            such as TARGET_NOT_CURRENT, TARGET_RETIRED, IDENTITY_MISMATCH, IDENTITY_UNCHANGED,
            DUPLICATE_IDENTITY, INVALID_COUNTS or PERIOD_IN_FUTURE and write nothing.
        """
        try:
            op = _enum(operation, "operation", EXPORT_OPERATIONS)
            did = _optional_text(draft_id, "draft_id")
            target_id = _optional_text(target_capacity_report_id, "target_capacity_report_id")
            target_version = _optional_int(target_report_version, "target_report_version", 1)

            if op == "EXPORT_NEW":
                if did is None:
                    raise _ToolError("INVALID_ARGUMENT", "EXPORT_NEW requires draft_id.", "draft_id")
                if target_id is not None or target_version is not None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "EXPORT_NEW takes no target; target_capacity_report_id and target_report_version must be null.",
                        "target_capacity_report_id",
                    )
            elif op in ("EXPORT_CORRECTION", "EXPORT_REISSUE"):
                if did is None or target_id is None or target_version is None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        f"{op} requires draft_id, target_capacity_report_id and target_report_version.",
                        "target_capacity_report_id",
                    )
            else:
                if did is not None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "EXPORT_RETIREMENT takes no draft; draft_id must be null.",
                        "draft_id",
                    )
                if target_id is None or target_version is None:
                    raise _ToolError(
                        "INVALID_ARGUMENT",
                        "EXPORT_RETIREMENT requires target_capacity_report_id and target_report_version.",
                        "target_capacity_report_id",
                    )

            draft = None
            if did is not None:
                draft = self.config.capacity_report_drafts.get(did)
                if draft is None:
                    raise _ToolError(
                        "DRAFT_NOT_FOUND",
                        f"{did} is not held; use list_capacity_report_drafts to find it.",
                        "draft_id",
                    )
                if draft.status != "DRAFT":
                    raise _ToolError(
                        "DRAFT_NOT_EDITABLE",
                        f"{did} is {draft.status}; only DRAFT records can be exported.",
                        "draft_id",
                    )
                self._ensure_draft_reportable(draft)

            target = None
            if target_id is not None:
                target = self.config.capacity_reports.get(f"{target_id}|{target_version}")
                if target is None:
                    held_versions = sorted(
                        report.report_version
                        for report in self.config.capacity_reports.values()
                        if report.capacity_report_id == target_id
                    )
                    detail = (
                        f"held versions are {', '.join(str(v) for v in held_versions)}"
                        if held_versions
                        else "no version of that ID is held"
                    )
                    raise _ToolError(
                        "TARGET_NOT_FOUND",
                        f"{target_id} v{target_version} is not held ({detail}); use list_capacity_reports.",
                        "target_report_version",
                    )
                if not self._report_is_current(target):
                    raise _ToolError(
                        "TARGET_NOT_CURRENT",
                        f"{target_id} v{target_version} is not the current version of its thread; "
                        "target the current version instead.",
                        "target_report_version",
                    )
                if target.status != "CURRENT":
                    raise _ToolError(
                        "TARGET_RETIRED",
                        f"{target_id} v{target_version} is RETIRED; retirement is terminal and the record "
                        "cannot be corrected, reissued or retired again.",
                        "status",
                    )

            if op == "EXPORT_NEW":
                self._assert_unique_identity(draft)
                candidate = self._candidate()
                report_id = self._alloc_report_id(candidate)
                report = CapacityReport(
                    capacity_report_id=report_id,
                    report_version=1,
                    supersedes_capacity_report_id=None,
                    supersedes_version=None,
                    incident_id=draft.incident_id,
                    facility_id=FACILITY_ID,
                    reporting_period_start=draft.reporting_period_start,
                    reporting_period_end=draft.reporting_period_end,
                    emergency_department_status=draft.emergency_department_status,
                    staffed_beds_available=draft.staffed_beds_available,
                    icu_beds_available=draft.icu_beds_available,
                    diversion=draft.diversion,
                    status="CURRENT",
                )
            elif op == "EXPORT_CORRECTION":
                same_incident = draft.incident_id == target.incident_id
                same_start = _instant(
                    draft.reporting_period_start, "reporting_period_start"
                ) == _instant(target.reporting_period_start, "reporting_period_start")
                same_end = _instant(
                    draft.reporting_period_end, "reporting_period_end"
                ) == _instant(target.reporting_period_end, "reporting_period_end")
                if not (same_incident and same_start and same_end):
                    raise _ToolError(
                        "IDENTITY_MISMATCH",
                        f"A same-ID correction must keep incident_id, reporting_period_start and "
                        f"reporting_period_end of {target_id} v{target_version}; "
                        "changes to those fields require EXPORT_REISSUE.",
                        "draft_id",
                    )
                candidate = self._candidate()
                report_id = target.capacity_report_id
                report = CapacityReport(
                    capacity_report_id=report_id,
                    report_version=target.report_version + 1,
                    supersedes_capacity_report_id=None,
                    supersedes_version=None,
                    incident_id=target.incident_id,
                    facility_id=FACILITY_ID,
                    reporting_period_start=target.reporting_period_start,
                    reporting_period_end=target.reporting_period_end,
                    emergency_department_status=draft.emergency_department_status,
                    staffed_beds_available=draft.staffed_beds_available,
                    icu_beds_available=draft.icu_beds_available,
                    diversion=draft.diversion,
                    status="CURRENT",
                )
            elif op == "EXPORT_REISSUE":
                same_incident = draft.incident_id == target.incident_id
                same_start = _instant(
                    draft.reporting_period_start, "reporting_period_start"
                ) == _instant(target.reporting_period_start, "reporting_period_start")
                same_end = _instant(
                    draft.reporting_period_end, "reporting_period_end"
                ) == _instant(target.reporting_period_end, "reporting_period_end")
                if same_incident and same_start and same_end:
                    raise _ToolError(
                        "IDENTITY_UNCHANGED",
                        f"A reissue must change incident_id or a reporting-period instant; "
                        f"{target_id} v{target_version} already carries this identity. "
                        "Use EXPORT_CORRECTION for a same-ID correction.",
                        "draft_id",
                    )
                self._assert_unique_identity(draft)
                candidate = self._candidate()
                report_id = self._alloc_report_id(candidate)
                report = CapacityReport(
                    capacity_report_id=report_id,
                    report_version=1,
                    supersedes_capacity_report_id=target.capacity_report_id,
                    supersedes_version=target.report_version,
                    incident_id=draft.incident_id,
                    facility_id=FACILITY_ID,
                    reporting_period_start=draft.reporting_period_start,
                    reporting_period_end=draft.reporting_period_end,
                    emergency_department_status=draft.emergency_department_status,
                    staffed_beds_available=draft.staffed_beds_available,
                    icu_beds_available=draft.icu_beds_available,
                    diversion=draft.diversion,
                    status="CURRENT",
                )
            else:
                candidate = self._candidate()
                report_id = target.capacity_report_id
                report = CapacityReport(
                    capacity_report_id=report_id,
                    report_version=target.report_version + 1,
                    supersedes_capacity_report_id=None,
                    supersedes_version=None,
                    incident_id=target.incident_id,
                    facility_id=FACILITY_ID,
                    reporting_period_start=target.reporting_period_start,
                    reporting_period_end=target.reporting_period_end,
                    emergency_department_status=target.emergency_department_status,
                    staffed_beds_available=target.staffed_beds_available,
                    icu_beds_available=target.icu_beds_available,
                    diversion=target.diversion,
                    status="RETIRED",
                )

            key = f"{report.capacity_report_id}|{report.report_version}"
            candidate.capacity_reports[key] = report
            if draft is not None and did is not None:
                used = candidate.capacity_report_drafts[did]
                used.status = "EXPORTED"
                candidate.capacity_report_drafts[did] = used
            self.config = candidate
            return _capacity_wire(report)
        except _ToolError as exc:
            return exc.envelope()

    @tool
    def list_capacity_reports(
        self,
        capacity_report_id: Optional[str] = None,
        incident_id: Optional[str] = None,
    ) -> dict:
        """Read every exported capacity wire version with full wire values and currentness.

        Results are sorted by capacity_report_id then report_version. is_current is true only for
        the highest version under the latest non-superseded thread; a RETIRED version can be
        is_current in version terms but its status stays RETIRED and it is not current capacity.
        Filters combine with AND; this tool never writes state.

        Args:
            capacity_report_id: Exact report identity to filter; omit for all.
            incident_id: Incident identifier to filter; omit for all.

        Returns:
            reports: all 13 wire fields unchanged plus is_current, with superseded CURRENT
            versions readable at is_current false.
        """
        try:
            filter_id = _optional_text(capacity_report_id, "capacity_report_id")
            filter_incident = _optional_text(incident_id, "incident_id")

            rows = []
            for report in sorted(
                self.config.capacity_reports.values(),
                key=lambda item: (item.capacity_report_id, item.report_version),
            ):
                if filter_id and report.capacity_report_id != filter_id:
                    continue
                if filter_incident and report.incident_id != filter_incident:
                    continue
                row = _capacity_wire(report)
                row["is_current"] = self._report_is_current(report)
                rows.append(row)
            return {"reports": rows}
        except _ToolError as exc:
            return exc.envelope()


TOOL_CLASS = GraniteHospital
