"""Frontier Home Respiratory (FHR-07) respiratory-therapy lead console.

Member of the Black Hills DME Network (BHDME-2026). The console imports Prairie DME
Supply's versioned setup requests, keeps local patient contact and visit scheduling
records, records the home setup visit, and exports versioned clinical setup reports
(FINAL / CORRECTED / VOID) to Black Hills Regional Hospital.
"""

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # tzdata may be unavailable in minimal runtimes
    from zoneinfo import ZoneInfo

    _DENVER_TZ: Optional[object] = ZoneInfo("America/Denver")
except Exception:  # pragma: no cover
    _DENVER_TZ = None


# --------------------------------------------------------------------------------------
# Shared constants
# --------------------------------------------------------------------------------------
NETWORK_ID = "BHDME-2026"
AGENCY_ID = "FHR-07"
SUPPLIER_ID = "PRA-DME-01"
INITIAL_TIME = "2026-09-14T14:00:00+00:00"

SEASON_START = date(2026, 9, 1)
SEASON_END = date(2027, 3, 31)

DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"

REQUEST_STATUSES = ("REQUESTED", "SCHEDULED", "COMPLETED", "WITHDRAWN")
VISIT_WINDOWS = ("AM", "PM", "EVENING")
TOLERANCES = ("TOLERATED", "PARTIAL", "NOT_TOLERATED")
REPORT_STATUSES = ("FINAL", "CORRECTED", "VOID")
DRAFT_PURPOSES = ("FIRST", "CORRECTION", "VOID")
VISIT_STATUSES = ("SCHEDULED", "COMPLETED", "CANCELLED")
EQUIPMENT_CODES = ("E0470", "E1390", "E0601", "E0302")
MODALITY_BY_EQUIPMENT = {
    "E0470": "Bi-level PAP",
    "E1390": "Oxygen therapy",
    "E0601": "CPAP",
}

REQUEST_WIRE_FIELDS = [
    "network_id",
    "setup_request_id",
    "setup_request_version",
    "setup_request_status",
    "order_id",
    "order_version",
    "delivery_id",
    "delivery_version",
    "supplier_id",
    "agency_id",
    "patient_reference",
    "equipment_code",
    "serial_number",
    "requested_visit_date",
    "requested_visit_window",
    "setup_instructions",
    "requested_at",
    "supersedes_version",
]

REPORT_WIRE_FIELDS = [
    "network_id",
    "setup_report_id",
    "setup_report_version",
    "setup_report_status",
    "setup_request_id",
    "setup_request_version",
    "order_id",
    "order_version",
    "agency_id",
    "patient_reference",
    "visit_date",
    "therapist_name",
    "therapy_modality",
    "device_serial_number",
    "patient_tolerance",
    "education_completed",
    "follow_up_date",
    "reported_at",
    "supersedes_version",
]


# --------------------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------------------
def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    payload = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _denver_date_of(moment: datetime) -> date:
    """America/Denver calendar date for an aware UTC timestamp."""
    if _DENVER_TZ is not None:
        return moment.astimezone(_DENVER_TZ).date()  # type: ignore[arg-type]
    utc_moment = moment.astimezone(timezone.utc)
    march = _nth_sunday(utc_moment.year, 3, 2)
    november = _nth_sunday(utc_moment.year, 11, 1)
    dst_start = datetime(march.year, march.month, march.day, 9, 0, tzinfo=timezone.utc)
    dst_end = datetime(november.year, november.month, november.day, 8, 0, tzinfo=timezone.utc)
    offset_hours = -6 if dst_start <= utc_moment < dst_end else -7
    return (utc_moment + timedelta(hours=offset_hours)).date()


def _parse_date_text(value, field: str):
    if not isinstance(value, str):
        return None, _error(
            "invalid_type",
            f"{field} must be an ISO 8601 calendar date string (YYYY-MM-DD); received {type(value).__name__}.",
            field,
        )
    if not re.match(DATE_PATTERN, value):
        return None, _error("invalid_date", f"{field} must use YYYY-MM-DD form; received {value!r}.", field)
    try:
        return date.fromisoformat(value), None
    except ValueError:
        return None, _error("invalid_date", f"{field} is not a real calendar date: {value!r}.", field)


def _parse_utc_timestamp(value, field: str):
    if not isinstance(value, str):
        return None, _error(
            "invalid_type",
            f"{field} must be an ISO 8601 UTC timestamp string; received {type(value).__name__}.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None, _error(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-09-19T21:10:00Z; received {value!r}.",
            field,
        )
    if moment.tzinfo is None:
        return None, _error(
            "invalid_timestamp",
            f"{field} must carry a UTC offset (for example trailing Z); received {value!r}.",
            field,
        )
    if moment.utcoffset() != timedelta(0):
        return None, _error("invalid_timestamp", f"{field} must be UTC (offset +00:00); received {value!r}.", field)
    return moment.astimezone(timezone.utc), None


def _parse_int(value, field: str, minimum: Optional[int] = None):
    if isinstance(value, bool) or not isinstance(value, int):
        return None, _error(
            "invalid_type", f"{field} must be an integer; received {type(value).__name__} {value!r}.", field
        )
    if minimum is not None and value < minimum:
        return None, _error("invalid_value", f"{field} must be at least {minimum}; received {value}.", field)
    return value, None


def _require_text(value, field: str, allow_empty: bool = False):
    if not isinstance(value, str):
        return None, _error("invalid_type", f"{field} must be a string; received {type(value).__name__}.", field)
    if not allow_empty and not value.strip():
        return None, _error("invalid_value", f"{field} must not be empty.", field)
    return value, None


def _request_key(setup_request_id: str, version: int) -> str:
    return f"{setup_request_id}@v{version}"


def _report_key(setup_report_id: str, version: int) -> str:
    return f"{setup_report_id}@v{version}"


def _report_wire(report: "SetupReport") -> dict:
    data = report.model_dump()
    return {name: data[name] for name in REPORT_WIRE_FIELDS}


def _identity_tuple(row) -> tuple:
    return (
        row.patient_reference,
        row.serial_number,
        row.order_id,
        row.order_version,
        row.equipment_code,
    )


# --------------------------------------------------------------------------------------
# Database schema
# --------------------------------------------------------------------------------------
class NetworkMember(BaseModel):
    member_id: str = Field(description="Shared BHDME-2026 member identifier.")
    name: str = Field(description="Shared member display name.")
    roles: List[str] = Field(default_factory=list, description="Shared member roles.")


class EquipmentCode(BaseModel):
    equipment_code: str = Field(description="Closed network equipment code: E0470, E1390, E0601 or E0302.")
    equipment_description: str = Field(description="Shared catalog equipment description.")
    local_modality: str = Field(description="Frontier therapy modality derived for this equipment code.")


class Therapist(BaseModel):
    therapist_id: str = Field(description="Local therapist identifier such as FHR-RRT-01.")
    display_name: str = Field(description="Exact name used as therapist_name on reports, such as Jordan Lee, RRT.")
    credential: str = Field(description="Clinical credential such as RRT.")
    status: Literal["active", "inactive"] = Field(description="active therapists can be scheduled; inactive cannot.")


class VisitWindow(BaseModel):
    code: Literal["AM", "PM", "EVENING"] = Field(description="Local visit window code.")
    local_start: str = Field(description="Local America/Denver start time such as 08:00.")
    local_end: str = Field(description="Local America/Denver end time such as 11:59.")


class ReceivedSetupRequest(BaseModel):
    network_id: Literal["BHDME-2026"] = Field(description="Wire network identifier; fixed BHDME-2026.")
    setup_request_id: str = Field(description="Prairie business ID for the setup request; later versions reuse it.")
    setup_request_version: int = Field(ge=1, description="Integer version starting at 1; highest held version is current.")
    setup_request_status: Literal["REQUESTED", "SCHEDULED", "COMPLETED", "WITHDRAWN"] = Field(
        description="Prairie-owned setup request status; never changed locally."
    )
    order_id: str = Field(description="Hospital DME order business ID cited by the request.")
    order_version: int = Field(ge=1, description="Version of the cited DME order.")
    delivery_id: str = Field(description="Supplier delivery business ID cited by the request.")
    delivery_version: int = Field(ge=1, description="Version of the cited supplier delivery record.")
    supplier_id: Literal["PRA-DME-01"] = Field(description="Requesting supplier; fixed PRA-DME-01.")
    agency_id: Literal["FHR-07"] = Field(description="Receiving home health agency; fixed FHR-07.")
    patient_reference: str = Field(description="Hospital patient reference; key to Frontier's local PatientContact.")
    equipment_code: Literal["E0470", "E1390", "E0601", "E0302"] = Field(
        description="Catalog equipment code for the single serial on this request."
    )
    serial_number: str = Field(description="One device serial; one request authorizes one serial and one visit.")
    requested_visit_date: str = Field(
        pattern=DATE_PATTERN, description="Prairie's requested visit date evaluated in America/Denver."
    )
    requested_visit_window: Literal["AM", "PM", "EVENING"] = Field(description="Prairie's requested visit window.")
    setup_instructions: str = Field(description="Prairie's instructions for the home setup visit.")
    requested_at: str = Field(description="ISO 8601 UTC request submission timestamp.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for version 1; equals version minus 1 for later versions."
    )
    received_at: str = Field(description="Local metadata: import time in ISO 8601 UTC.")
    is_current: bool = Field(default=False, description="Local metadata: true only for the highest held version.")


class PatientContact(BaseModel):
    patient_reference: str = Field(description="Patient reference from a held setup request; record key.")
    patient_name: str = Field(description="Patient name used by the visiting therapist.")
    phone: str = Field(description="Patient contact phone number.")
    delivery_street: str = Field(description="Home visit street address.")
    delivery_city: str = Field(description="Home visit city.")
    delivery_state: str = Field(pattern=r"^[A-Z]{2}$", description="Two-letter state code, stored uppercase.")
    delivery_postal_code: str = Field(description="Home visit postal code.")
    caregiver_name: str = Field(default="", description="Caregiver name, or empty string when none is named.")
    caregiver_phone: str = Field(default="", description="Caregiver phone, or empty string when none is named.")
    caregiver_present: bool = Field(default=False, description="Whether a caregiver is expected to be present.")
    access_notes: str = Field(default="", description="Operational access instructions read by the therapist.")
    updated_at: str = Field(description="Last local create or replacement time in ISO 8601 UTC.")


class SetupVisit(BaseModel):
    visit_id: str = Field(description="Generated local visit ID in the form VISIT-YYYY-NNNN.")
    setup_request_id: str = Field(description="Received setup request being fulfilled.")
    setup_request_version: int = Field(ge=1, description="Setup request version the visit follows.")
    therapist_id: str = Field(description="Roster therapist scheduled for or performing the visit.")
    scheduled_date: str = Field(pattern=DATE_PATTERN, description="Local America/Denver scheduled visit date.")
    scheduled_window: Literal["AM", "PM", "EVENING"] = Field(description="Local scheduled visit window.")
    status: Literal["SCHEDULED", "COMPLETED", "CANCELLED"] = Field(description="Local visit status.")
    completed_at: Optional[str] = Field(default=None, description="Actual completion timestamp in ISO 8601 UTC.")
    actual_visit_date: Optional[str] = Field(
        default=None, pattern=DATE_PATTERN, description="America/Denver calendar date of completed_at."
    )
    schedule_agreement_note: Optional[str] = Field(
        default=None, description="Patient or caregiver agreement note when the slot differs from the request."
    )
    cancellation_reason: Optional[str] = Field(default=None, description="Reason the visit was cancelled.")
    created_at: str = Field(description="Local schedule creation time in ISO 8601 UTC.")
    updated_at: str = Field(description="Last local change time in ISO 8601 UTC.")


class SetupReportDraft(BaseModel):
    draft_id: str = Field(description="Generated local draft ID in the form DRAFT-YYYY-NNNN.")
    purpose: Literal["FIRST", "CORRECTION", "VOID"] = Field(description="Draft purpose.")
    setup_report_id: str = Field(description="New business ID for FIRST; existing report ID for CORRECTION or VOID.")
    base_report_version: Optional[int] = Field(
        default=None, description="Current report version captured at draft creation for corrections and voids."
    )
    visit_id: Optional[str] = Field(default=None, description="Completed local visit supplying visit_date and therapist.")
    patient_tolerance: Optional[Literal["TOLERATED", "PARTIAL", "NOT_TOLERATED"]] = Field(
        default=None, description="Candidate patient tolerance; null for VOID drafts."
    )
    education_completed: Optional[bool] = Field(
        default=None, description="Candidate device and interface education flag; null for VOID drafts."
    )
    follow_up_date: Optional[str] = Field(
        default=None, pattern=DATE_PATTERN, description="Candidate next planned contact date; null for VOID drafts."
    )
    created_at: str = Field(description="Local draft creation time in ISO 8601 UTC.")
    updated_at: str = Field(description="Last local draft change time in ISO 8601 UTC.")


class SetupReport(BaseModel):
    network_id: Literal["BHDME-2026"] = Field(description="Wire network identifier; fixed BHDME-2026.")
    setup_report_id: str = Field(description="Report business ID; corrections and voids reuse it.")
    setup_report_version: int = Field(ge=1, description="Integer version starting at 1; highest version is current.")
    setup_report_status: Literal["FINAL", "CORRECTED", "VOID"] = Field(description="Exported report status.")
    setup_request_id: str = Field(description="Setup request ID cited as clinical authority.")
    setup_request_version: int = Field(ge=1, description="Cited setup request version.")
    order_id: str = Field(description="Order ID copied from the cited request.")
    order_version: int = Field(ge=1, description="Order version copied from the cited request.")
    agency_id: Literal["FHR-07"] = Field(description="Authoring agency; fixed FHR-07.")
    patient_reference: str = Field(description="Patient reference copied from the cited request.")
    visit_date: str = Field(pattern=DATE_PATTERN, description="America/Denver date of the completed visit.")
    therapist_name: str = Field(description="Roster display name of the therapist who performed the visit.")
    therapy_modality: str = Field(description="Therapy modality derived from the cited request's equipment code.")
    device_serial_number: str = Field(description="Device serial copied from the cited request.")
    patient_tolerance: Literal["TOLERATED", "PARTIAL", "NOT_TOLERATED"] = Field(description="Documented tolerance.")
    education_completed: bool = Field(description="Whether device and interface education was completed.")
    follow_up_date: str = Field(pattern=DATE_PATTERN, description="Next planned contact date, on or after visit_date.")
    reported_at: str = Field(description="Actual export time in ISO 8601 UTC.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Null for version 1; equals the prior report version for later versions."
    )
    exported_at: str = Field(description="Local metadata: export time in ISO 8601 UTC.")
    is_current: bool = Field(default=False, description="Local metadata: true only for the highest version held.")
    source_visit_id: str = Field(description="Local metadata: completed SetupVisit the report documents.")


def _default_network_members() -> Dict[str, NetworkMember]:
    rows = [
        ("BHDME-2026", "Black Hills DME Network", ["all members"]),
        ("BH-HOSP-01", "Black Hills Regional Hospital", ["hospital", "supplier", "payer"]),
        ("PRA-DME-01", "Prairie DME Supply", ["supplier", "payer", "manufacturer", "home health"]),
        ("GPA-2026", "Great Plains Advantage", ["hospital", "supplier", "payer"]),
        ("SUM-DME-04", "Summit DME Manufacturing", ["supplier", "manufacturer"]),
        ("FHR-07", "Frontier Home Respiratory", ["supplier", "home health"]),
    ]
    return {member_id: NetworkMember(member_id=member_id, name=name, roles=roles) for member_id, name, roles in rows}


def _default_equipment_catalog() -> Dict[str, EquipmentCode]:
    rows = [
        ("E0470", "Bi-level PAP device", "Bi-level PAP"),
        ("E1390", "Oxygen concentrator", "Oxygen therapy"),
        ("E0601", "CPAP device", "CPAP"),
        ("E0302", "Bariatric hospital bed", "not a Frontier respiratory setup"),
    ]
    return {
        code: EquipmentCode(equipment_code=code, equipment_description=description, local_modality=modality)
        for code, description, modality in rows
    }


def _default_visit_windows() -> Dict[str, VisitWindow]:
    rows = [("AM", "08:00", "11:59"), ("PM", "12:00", "16:59"), ("EVENING", "17:00", "20:00")]
    return {code: VisitWindow(code=code, local_start=start, local_end=end) for code, start, end in rows}


def _default_therapists() -> Dict[str, Therapist]:
    rows = [
        ("FHR-RRT-01", "Jordan Lee, RRT", "RRT", "active"),
        ("FHR-RRT-02", "Morgan Alvarez, RRT", "RRT", "active"),
        ("FHR-RRT-03", "Casey Nguyen, RRT", "RRT", "inactive"),
    ]
    return {
        therapist_id: Therapist(
            therapist_id=therapist_id, display_name=display_name, credential=credential, status=status
        )
        for therapist_id, display_name, credential, status in rows
    }


class FrontierHomeRespiratoryState(BaseModel):
    network_members: Dict[str, NetworkMember] = Field(
        default_factory=_default_network_members, description="Shared BHDME-2026 member reference rows."
    )
    equipment_catalog: Dict[str, EquipmentCode] = Field(
        default_factory=_default_equipment_catalog, description="Closed network equipment catalog."
    )
    visit_windows: Dict[str, VisitWindow] = Field(
        default_factory=_default_visit_windows, description="Local America/Denver visit windows."
    )
    therapists: Dict[str, Therapist] = Field(
        default_factory=_default_therapists, description="Frontier therapist roster keyed by therapist_id."
    )
    received_setup_requests: Dict[str, ReceivedSetupRequest] = Field(
        default_factory=dict,
        description="Imported setup request wire versions keyed by '<setup_request_id>@v<version>'.",
    )
    patient_contacts: Dict[str, PatientContact] = Field(
        default_factory=dict, description="Frontier-local patient contact records keyed by patient_reference."
    )
    setup_visits: Dict[str, SetupVisit] = Field(
        default_factory=dict, description="Local visit schedules and completions keyed by visit_id."
    )
    setup_report_drafts: Dict[str, SetupReportDraft] = Field(
        default_factory=dict, description="Unsent local setup report drafts keyed by draft_id."
    )
    setup_reports: Dict[str, SetupReport] = Field(
        default_factory=dict, description="Exported setup report versions keyed by '<setup_report_id>@v<version>'."
    )
    visit_seq: int = Field(default=0, ge=0, description="Last issued local visit sequence number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued local draft sequence number.")
    current_time: str = Field(default=INITIAL_TIME, description="Current runtime instant in ISO 8601 UTC.")


DATABASE_SCHEMA = [
    NetworkMember,
    EquipmentCode,
    Therapist,
    VisitWindow,
    ReceivedSetupRequest,
    PatientContact,
    SetupVisit,
    SetupReportDraft,
    SetupReport,
    FrontierHomeRespiratoryState,
]


AUTHORING_POLICY = {
    "seed": [
        "/received_setup_requests",
        "/patient_contacts",
        "/setup_visits",
        "/setup_report_drafts",
        "/setup_reports",
        "/therapists",
    ],
    "advance": ["/received_setup_requests"],
    "protected": ["/network_members", "/equipment_catalog", "/visit_windows"],
    "collections": {
        "/patient_contacts": {"key": "patient_reference"},
        "/setup_visits": {"key": "visit_id", "counter": "/visit_seq"},
        "/setup_report_drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate Frontier-local domain invariants for an authored state transition."""
    requests = after.get("received_setup_requests") or {}
    visits = after.get("setup_visits") or {}
    reports = after.get("setup_reports") or {}
    contacts = after.get("patient_contacts") or {}
    drafts = after.get("setup_report_drafts") or {}
    therapists = after.get("therapists") or {}

    for name in ("network_members", "equipment_catalog", "visit_windows"):
        if (before.get(name) or {}) != (after.get(name) or {}):
            raise ValueError(f"{name} is fixed shared reference data; keep the seeded rows unchanged.")

    # Received setup request currentness: only the highest held version is current.
    by_request: Dict[str, List[dict]] = {}
    for key, row in requests.items():
        by_request.setdefault(row["setup_request_id"], []).append(row)
    for request_id, rows in by_request.items():
        top = max(row["setup_request_version"] for row in rows)
        for row in rows:
            expected = row["setup_request_version"] == top
            if bool(row.get("is_current")) != expected:
                raise ValueError(
                    f"received_setup_requests[{_request_key(request_id, row['setup_request_version'])}].is_current "
                    f"must be {expected}: only the highest held setup_request_version ({top}) of {request_id} is current."
                )

    for visit_id, visit in visits.items():
        request_row = requests.get(_request_key(visit["setup_request_id"], visit["setup_request_version"]))
        if request_row is None:
            raise ValueError(
                f"setup_visits[{visit_id}].setup_request_version {visit['setup_request_version']} of "
                f"{visit['setup_request_id']} is not held in received_setup_requests; import that version first."
            )
        if visit["therapist_id"] not in therapists:
            raise ValueError(
                f"setup_visits[{visit_id}].therapist_id {visit['therapist_id']!r} is not on the therapist roster."
            )
        if visit["status"] == "COMPLETED":
            if not visit.get("completed_at") or not visit.get("actual_visit_date"):
                raise ValueError(
                    f"setup_visits[{visit_id}] has status COMPLETED and requires completed_at and actual_visit_date."
                )
            try:
                moment = datetime.fromisoformat(str(visit["completed_at"]).replace("Z", "+00:00"))
                expected_date = _denver_date_of(moment).isoformat()
            except ValueError:
                raise ValueError(
                    f"setup_visits[{visit_id}].completed_at must be an ISO 8601 UTC timestamp; "
                    f"received {visit['completed_at']!r}."
                )
            if visit["actual_visit_date"] != expected_date:
                raise ValueError(
                    f"setup_visits[{visit_id}].actual_visit_date must be {expected_date} (America/Denver date of "
                    f"completed_at); received {visit['actual_visit_date']!r}."
                )
        else:
            if visit.get("completed_at") or visit.get("actual_visit_date"):
                raise ValueError(
                    f"setup_visits[{visit_id}] has status {visit['status']} and requires completed_at and "
                    f"actual_visit_date to be null."
                )
        if visit["status"] == "CANCELLED" and not visit.get("cancellation_reason"):
            raise ValueError(f"setup_visits[{visit_id}].cancellation_reason is required for a CANCELLED visit.")

    for patient_reference, contact in contacts.items():
        if contact["patient_reference"] != patient_reference:
            raise ValueError(
                f"patient_contacts[{patient_reference}].patient_reference is {contact['patient_reference']!r}; "
                f"the record key and patient_reference must match."
            )
        if not any(row["patient_reference"] == contact["patient_reference"] for row in requests.values()):
            raise ValueError(
                f"patient_contacts[{patient_reference}].patient_reference {contact['patient_reference']!r} appears on "
                f"no held setup request; import the setup request before creating the contact."
            )

    by_report: Dict[str, List[dict]] = {}
    for key, row in reports.items():
        by_report.setdefault(row["setup_report_id"], []).append(row)
    for report_id, rows in by_report.items():
        top = max(row["setup_report_version"] for row in rows)
        for row in rows:
            version = row["setup_report_version"]
            if bool(row.get("is_current")) != (version == top):
                raise ValueError(
                    f"setup_reports[{_report_key(report_id, version)}].is_current must be {version == top}: only the "
                    f"highest exported version ({top}) of {report_id} is current."
                )
            expected_supersedes = None if version == 1 else version - 1
            if row.get("supersedes_version") != expected_supersedes:
                raise ValueError(
                    f"setup_reports[{_report_key(report_id, version)}].supersedes_version must be "
                    f"{expected_supersedes!r}; received {row.get('supersedes_version')!r}."
                )
            if row["network_id"] != NETWORK_ID or row["agency_id"] != AGENCY_ID:
                raise ValueError(
                    f"setup_reports[{_report_key(report_id, version)}] must cite network_id {NETWORK_ID!r} and "
                    f"agency_id {AGENCY_ID!r}."
                )
            request_row = requests.get(_request_key(row["setup_request_id"], row["setup_request_version"]))
            if request_row is None:
                raise ValueError(
                    f"setup_reports[{_report_key(report_id, version)}].setup_request_version "
                    f"{row['setup_request_version']} of {row['setup_request_id']} is not held; import that version first."
                )
            for report_field, request_field in (
                ("patient_reference", "patient_reference"),
                ("order_id", "order_id"),
                ("order_version", "order_version"),
                ("device_serial_number", "serial_number"),
            ):
                if row[report_field] != request_row[request_field]:
                    raise ValueError(
                        f"setup_reports[{_report_key(report_id, version)}].{report_field} must equal the cited setup "
                        f"request's {request_field} ({request_row[request_field]!r}); received {row[report_field]!r}."
                    )
            visit_row = visits.get(row["source_visit_id"])
            if visit_row is None:
                raise ValueError(
                    f"setup_reports[{_report_key(report_id, version)}].source_visit_id {row['source_visit_id']!r} is not "
                    f"a local setup visit."
                )
            if visit_row["status"] != "COMPLETED":
                raise ValueError(
                    f"setup_reports[{_report_key(report_id, version)}].source_visit_id {row['source_visit_id']!r} must "
                    f"reference a COMPLETED visit; it is {visit_row['status']}."
                )

    for draft_id, draft in drafts.items():
        if draft["purpose"] == "FIRST":
            if draft.get("base_report_version") is not None:
                raise ValueError(f"setup_report_drafts[{draft_id}].base_report_version must be null for a FIRST draft.")
            visit_row = visits.get(draft.get("visit_id") or "")
            if visit_row is None or visit_row["status"] != "COMPLETED":
                raise ValueError(
                    f"setup_report_drafts[{draft_id}].visit_id must reference a COMPLETED local visit; "
                    f"received {draft.get('visit_id')!r}."
                )
        else:
            if draft.get("base_report_version") is None:
                raise ValueError(
                    f"setup_report_drafts[{draft_id}].base_report_version is required for a {draft['purpose']} draft."
                )


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------
class FrontierHomeRespiratory:
    """Respiratory-therapy lead console for Frontier Home Respiratory (FHR-07)."""

    def __init__(self, config: dict):
        self.config = FrontierHomeRespiratoryState(**config)

    # -- internal helpers ---------------------------------------------------------
    def _now_dt(self) -> datetime:
        moment, err = _parse_utc_timestamp(self.config.current_time, "current_time")
        if err is not None:
            raise ValueError(f"state current_time is not a valid UTC timestamp: {self.config.current_time!r}")
        return moment

    def _today_denver(self) -> date:
        return _denver_date_of(self._now_dt())

    def _request_rows(self, setup_request_id: str) -> List[ReceivedSetupRequest]:
        return [r for r in self.config.received_setup_requests.values() if r.setup_request_id == setup_request_id]

    def _current_request(self, setup_request_id: str) -> Optional[ReceivedSetupRequest]:
        rows = self._request_rows(setup_request_id)
        if not rows:
            return None
        return max(rows, key=lambda r: r.setup_request_version)

    def _request_version(self, setup_request_id: str, version: int) -> Optional[ReceivedSetupRequest]:
        return self.config.received_setup_requests.get(_request_key(setup_request_id, version))

    def _report_versions(self, setup_report_id: str) -> List[SetupReport]:
        rows = [r for r in self.config.setup_reports.values() if r.setup_report_id == setup_report_id]
        return sorted(rows, key=lambda r: r.setup_report_version)

    def _current_report(self, setup_report_id: str) -> Optional[SetupReport]:
        rows = self._report_versions(setup_report_id)
        return rows[-1] if rows else None

    def _request_version_is_current(self, setup_request_id: str, version: int) -> bool:
        current = self._current_request(setup_request_id)
        return current is not None and current.setup_request_version == version

    def _allocate_visit_id(self):
        year = self._today_denver().year
        seq = self.config.visit_seq
        while True:
            seq += 1
            candidate = f"VISIT-{year}-{seq:04d}"
            if candidate not in self.config.setup_visits:
                return candidate, seq

    def _allocate_draft_id(self):
        year = self._today_denver().year
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = f"DRAFT-{year}-{seq:04d}"
            if candidate not in self.config.setup_report_drafts:
                return candidate, seq

    def _install_report(self, report: SetupReport, draft_id: str) -> dict:
        reports_after = dict(self.config.setup_reports)
        key = _report_key(report.setup_report_id, report.setup_report_version)
        reports_after[key] = report
        top = max(
            row.setup_report_version
            for row in reports_after.values()
            if row.setup_report_id == report.setup_report_id
        )
        for other_key, row in list(reports_after.items()):
            if row.setup_report_id == report.setup_report_id:
                reports_after[other_key] = row.model_copy(update={"is_current": row.setup_report_version == top})
        drafts_after = dict(self.config.setup_report_drafts)
        drafts_after.pop(draft_id, None)
        self.config.setup_reports = reports_after
        self.config.setup_report_drafts = drafts_after
        return _report_wire(self.config.setup_reports[key])

    def _validate_report_clinical(self, visit: SetupVisit, visit_date_text: str, follow_up_text, now_dt: datetime,
                                  request_row: ReceivedSetupRequest):
        visit_date, err = _parse_date_text(visit_date_text, "actual_visit_date")
        if err is not None:
            return None, None, err
        if not (SEASON_START <= visit_date <= SEASON_END):
            return None, None, _error(
                "visit_date_outside_season",
                f"visit_date {visit_date_text} is outside the 2026-09-01 through 2027-03-31 respiratory season.",
                "visit_date",
            )
        follow_up, err = _parse_date_text(follow_up_text, "follow_up_date")
        if err is not None:
            return None, None, err
        if follow_up < visit_date:
            return None, None, _error(
                "follow_up_before_visit",
                f"follow_up_date {follow_up_text} must be on or after visit_date {visit_date_text}.",
                "follow_up_date",
            )
        completed_dt, err = _parse_utc_timestamp(visit.completed_at, "completed_at")
        if err is not None:
            return None, None, err
        if now_dt < completed_dt:
            return None, None, _error(
                "reported_at_before_completion",
                f"reported_at would be {self.config.current_time}, earlier than the visit completion "
                f"{visit.completed_at}; advance the clock past completion before exporting.",
                "reported_at",
            )
        received_dt, err = _parse_utc_timestamp(request_row.received_at, "received_at")
        if err is not None:
            return None, None, err
        if now_dt < received_dt:
            return None, None, _error(
                "reported_at_before_request_receipt",
                f"reported_at would be {self.config.current_time}, earlier than the setup request receipt "
                f"{request_row.received_at}.",
                "reported_at",
            )
        return visit_date, follow_up, None

    def _export_first(self, draft: SetupReportDraft, now_dt: datetime) -> dict:
        if self._report_versions(draft.setup_report_id):
            return _error(
                "report_id_in_use",
                f"setup_report_id {draft.setup_report_id!r} is already used by an exported report version, including "
                f"voided versions; reissue evidence under a new setup_report_id with a FIRST draft.",
                "setup_report_id",
            )
        if not draft.visit_id:
            return _error("incomplete_draft", "A FIRST draft requires a completed visit_id.", "visit_id")
        visit = self.config.setup_visits.get(draft.visit_id)
        if visit is None:
            return _error("unknown_visit", f"No local setup visit {draft.visit_id!r} exists.", "visit_id")
        if visit.status != "COMPLETED":
            return _error(
                "visit_not_completed",
                f"Visit {visit.visit_id} has status {visit.status}; complete the visit before exporting a report.",
                "visit_id",
            )
        request_row = self._request_version(visit.setup_request_id, visit.setup_request_version)
        if request_row is None:
            return _error(
                "unknown_setup_request_version",
                f"Setup request {visit.setup_request_id} version {visit.setup_request_version} is not held; import the "
                f"cited version before reporting.",
                "setup_request_version",
            )
        if request_row.setup_request_status == "WITHDRAWN":
            return _error(
                "request_withdrawn",
                f"Setup request {request_row.setup_request_id} version {request_row.setup_request_version} is WITHDRAWN "
                f"and cannot support a new report.",
                "setup_request_id",
            )
        completed_dt, _err = _parse_utc_timestamp(visit.completed_at, "completed_at")
        for row in self._request_rows(visit.setup_request_id):
            if row.setup_request_status != "WITHDRAWN":
                continue
            withdrawn_dt, parse_err = _parse_utc_timestamp(row.received_at, "received_at")
            if parse_err is not None or completed_dt is None:
                continue
            if withdrawn_dt <= completed_dt:
                return _error(
                    "request_withdrawn",
                    f"Setup request {row.setup_request_id} version {row.setup_request_version} was withdrawn at "
                    f"{row.received_at}, before the visit completed; no report may be exported against it.",
                    "setup_request_id",
                )
        modality = MODALITY_BY_EQUIPMENT.get(request_row.equipment_code)
        if modality is None:
            return _error(
                "not_a_respiratory_setup",
                f"Equipment code {request_row.equipment_code} is not a Frontier respiratory setup modality; no clinical "
                f"report is exported for it.",
                "equipment_code",
            )
        for report_id in sorted({row.setup_report_id for row in self.config.setup_reports.values()}):
            chain_current = self._current_report(report_id)
            if (
                chain_current is not None
                and chain_current.setup_report_status != "VOID"
                and chain_current.source_visit_id == visit.visit_id
            ):
                return _error(
                    "evidence_already_exported",
                    f"Visit {visit.visit_id} is already documented by live report {chain_current.setup_report_id} "
                    f"version {chain_current.setup_report_version}; void that report chain before reissuing this visit "
                    f"evidence with a new setup_report_id.",
                    "setup_report_id",
                )
        therapist = self.config.therapists.get(visit.therapist_id)
        if therapist is None:
            return _error(
                "unknown_therapist",
                f"Visit {visit.visit_id} names therapist {visit.therapist_id!r}, which is not on the roster.",
                "therapist_id",
            )
        if draft.patient_tolerance is None or draft.education_completed is None or draft.follow_up_date is None:
            return _error(
                "incomplete_draft",
                "A FIRST report requires patient_tolerance, education_completed and follow_up_date on the draft.",
                "draft_id",
            )
        visit_date, _follow_up, err = self._validate_report_clinical(
            visit, visit.actual_visit_date or "", draft.follow_up_date, now_dt, request_row
        )
        if err is not None:
            return err
        report = SetupReport(
            network_id=NETWORK_ID,
            setup_report_id=draft.setup_report_id,
            setup_report_version=1,
            setup_report_status="FINAL",
            setup_request_id=request_row.setup_request_id,
            setup_request_version=request_row.setup_request_version,
            order_id=request_row.order_id,
            order_version=request_row.order_version,
            agency_id=AGENCY_ID,
            patient_reference=request_row.patient_reference,
            visit_date=visit_date.isoformat(),
            therapist_name=therapist.display_name,
            therapy_modality=modality,
            device_serial_number=request_row.serial_number,
            patient_tolerance=draft.patient_tolerance,
            education_completed=bool(draft.education_completed),
            follow_up_date=draft.follow_up_date,
            reported_at=self.config.current_time,
            supersedes_version=None,
            exported_at=self.config.current_time,
            is_current=True,
            source_visit_id=visit.visit_id,
        )
        return self._install_report(report, draft.draft_id)

    def _export_correction(self, draft: SetupReportDraft, current: Optional[SetupReport], now_dt: datetime) -> dict:
        if current is None:
            return _error(
                "unknown_report",
                f"No exported report {draft.setup_report_id!r} exists to correct.",
                "setup_report_id",
            )
        if current.setup_report_status == "VOID":
            return _error(
                "report_void",
                f"setup_report_id {current.setup_report_id} is voided at version {current.setup_report_version} and is "
                f"terminal; reissue evidence for the visit with a new setup_report_id and a FIRST draft.",
                "setup_report_id",
            )
        if draft.base_report_version != current.setup_report_version:
            return _error(
                "stale_correction",
                f"Draft {draft.draft_id} was based on report version {draft.base_report_version} but the current version "
                f"of {current.setup_report_id} is {current.setup_report_version}; discard the draft and create a new "
                f"CORRECTION draft from the current version.",
                "base_report_version",
            )
        visit = self.config.setup_visits.get(draft.visit_id or current.source_visit_id)
        if visit is None:
            return _error(
                "unknown_visit",
                f"No local setup visit {draft.visit_id or current.source_visit_id!r} exists for this correction.",
                "visit_id",
            )
        if visit.status != "COMPLETED":
            return _error(
                "visit_not_completed",
                f"Visit {visit.visit_id} has status {visit.status}; only a completed visit can be documented.",
                "visit_id",
            )
        request_row = self._request_version(current.setup_request_id, current.setup_request_version)
        modality = current.therapy_modality
        if request_row is not None:
            derived = MODALITY_BY_EQUIPMENT.get(request_row.equipment_code)
            if derived is None:
                return _error(
                    "not_a_respiratory_setup",
                    f"Equipment code {request_row.equipment_code} is not a Frontier respiratory setup modality.",
                    "equipment_code",
                )
            modality = derived
        therapist = self.config.therapists.get(visit.therapist_id)
        if therapist is None:
            return _error(
                "unknown_therapist",
                f"Visit {visit.visit_id} names therapist {visit.therapist_id!r}, which is not on the roster.",
                "therapist_id",
            )
        tolerance = draft.patient_tolerance if draft.patient_tolerance is not None else current.patient_tolerance
        education = (
            bool(draft.education_completed) if draft.education_completed is not None else current.education_completed
        )
        follow_up_text = draft.follow_up_date if draft.follow_up_date is not None else current.follow_up_date
        if request_row is None:
            completed_dt, err = _parse_utc_timestamp(visit.completed_at, "completed_at")
            if err is not None:
                return err
            if now_dt < completed_dt:
                return _error(
                    "reported_at_before_completion",
                    f"reported_at would be {self.config.current_time}, earlier than visit completion {visit.completed_at}.",
                    "reported_at",
                )
            visit_date, err = _parse_date_text(visit.actual_visit_date, "actual_visit_date")
            if err is not None:
                return err
            if not (SEASON_START <= visit_date <= SEASON_END):
                return _error(
                    "visit_date_outside_season",
                    f"visit_date {visit.actual_visit_date} is outside the 2026-09-01 through 2027-03-31 respiratory season.",
                    "visit_date",
                )
            follow_up, err = _parse_date_text(follow_up_text, "follow_up_date")
            if err is not None:
                return err
            if follow_up < visit_date:
                return _error(
                    "follow_up_before_visit",
                    f"follow_up_date {follow_up_text} must be on or after visit_date {visit.actual_visit_date}.",
                    "follow_up_date",
                )
        else:
            visit_date, _follow_up, err = self._validate_report_clinical(
                visit, visit.actual_visit_date or "", follow_up_text, now_dt, request_row
            )
            if err is not None:
                return err
        report = SetupReport(
            network_id=NETWORK_ID,
            setup_report_id=current.setup_report_id,
            setup_report_version=current.setup_report_version + 1,
            setup_report_status="CORRECTED",
            setup_request_id=current.setup_request_id,
            setup_request_version=current.setup_request_version,
            order_id=current.order_id,
            order_version=current.order_version,
            agency_id=AGENCY_ID,
            patient_reference=current.patient_reference,
            visit_date=visit_date.isoformat(),
            therapist_name=therapist.display_name,
            therapy_modality=modality,
            device_serial_number=current.device_serial_number,
            patient_tolerance=tolerance,
            education_completed=education,
            follow_up_date=follow_up_text,
            reported_at=self.config.current_time,
            supersedes_version=current.setup_report_version,
            exported_at=self.config.current_time,
            is_current=True,
            source_visit_id=visit.visit_id,
        )
        return self._install_report(report, draft.draft_id)

    def _export_void(self, draft: SetupReportDraft, current: Optional[SetupReport], now_dt: datetime) -> dict:
        if current is None:
            return _error(
                "unknown_report",
                f"No exported report {draft.setup_report_id!r} exists to void.",
                "setup_report_id",
            )
        if current.setup_report_status == "VOID":
            return _error(
                "report_void",
                f"setup_report_id {current.setup_report_id} is already voided at version {current.setup_report_version} "
                f"and is terminal.",
                "setup_report_id",
            )
        if draft.base_report_version != current.setup_report_version:
            return _error(
                "stale_void",
                f"Draft {draft.draft_id} was based on report version {draft.base_report_version} but the current version "
                f"of {current.setup_report_id} is {current.setup_report_version}; discard the draft and create a new VOID "
                f"draft from the current version.",
                "base_report_version",
            )
        previous_dt, err = _parse_utc_timestamp(current.reported_at, "reported_at")
        if err is not None:
            return err
        if now_dt < previous_dt:
            return _error(
                "reported_at_before_previous",
                f"reported_at would be {self.config.current_time}, earlier than the report version's reported_at "
                f"{current.reported_at}.",
                "reported_at",
            )
        report = current.model_copy(
            update={
                "setup_report_version": current.setup_report_version + 1,
                "setup_report_status": "VOID",
                "reported_at": self.config.current_time,
                "supersedes_version": current.setup_report_version,
                "exported_at": self.config.current_time,
                "is_current": True,
            }
        )
        return self._install_report(report, draft.draft_id)

    # -- wire handoffs ------------------------------------------------------------
    @tool
    def import_setup_request(
        self,
        network_id: str,
        setup_request_id: str,
        setup_request_version: int,
        setup_request_status: str,
        order_id: str,
        order_version: int,
        delivery_id: str,
        delivery_version: int,
        supplier_id: str,
        agency_id: str,
        patient_reference: str,
        equipment_code: str,
        serial_number: str,
        requested_visit_date: str,
        requested_visit_window: str,
        setup_instructions: str,
        requested_at: str,
        supersedes_version: Optional[int],
    ) -> dict:
        """Receive one Prairie DME Supply setup-request wire version through the declared flat handoff.

        Validates network, agency, supplier, equipment code, enums, version lineage and that requested_at
        is not later than current_time, then stores the wire verbatim with received_at=current_time and
        recomputed currentness (highest setup_request_version per setup_request_id). A newly current version
        that changes patient, serial, order or equipment cancels any SCHEDULED local visit. An exact duplicate
        is refused and writes nothing.

        Args:
            network_id: Wire network identifier; must be BHDME-2026.
            setup_request_id: Prairie business ID; later versions reuse it.
            setup_request_version: Integer version starting at 1.
            setup_request_status: REQUESTED, SCHEDULED, COMPLETED or WITHDRAWN; a first version cannot be WITHDRAWN.
            order_id: Hospital DME order business ID cited by the request.
            order_version: Version of the cited DME order.
            delivery_id: Supplier delivery business ID cited by the request.
            delivery_version: Version of the cited supplier delivery record.
            supplier_id: Must be PRA-DME-01.
            agency_id: Must be FHR-07.
            patient_reference: Hospital patient reference used to key the local patient contact.
            equipment_code: E0470, E1390, E0601 or E0302 (E0302 is stored but never schedulable).
            serial_number: One device serial per request.
            requested_visit_date: Prairie's requested visit date, YYYY-MM-DD, America/Denver.
            requested_visit_window: AM, PM or EVENING.
            setup_instructions: Prairie's instructions for the home setup visit.
            requested_at: ISO 8601 UTC submission timestamp, not later than current_time.
            supersedes_version: Null for version 1; for version N greater than 1 it must equal N-1.

        Returns:
            The stored request with all 18 wire fields plus received_at and is_current; on refusal an error
            object naming the offending field and acceptable values.
        """
        text_fields = [
            ("network_id", network_id),
            ("setup_request_id", setup_request_id),
            ("setup_request_status", setup_request_status),
            ("order_id", order_id),
            ("delivery_id", delivery_id),
            ("supplier_id", supplier_id),
            ("agency_id", agency_id),
            ("patient_reference", patient_reference),
            ("equipment_code", equipment_code),
            ("serial_number", serial_number),
            ("requested_visit_window", requested_visit_window),
            ("setup_instructions", setup_instructions),
        ]
        for field_name, value in text_fields:
            _checked, err = _require_text(value, field_name)
            if err is not None:
                return err
        version, err = _parse_int(setup_request_version, "setup_request_version", minimum=1)
        if err is not None:
            return err
        order_ver, err = _parse_int(order_version, "order_version", minimum=1)
        if err is not None:
            return err
        delivery_ver, err = _parse_int(delivery_version, "delivery_version", minimum=1)
        if err is not None:
            return err
        if network_id != NETWORK_ID:
            return _error("invalid_network_id", f"network_id must be {NETWORK_ID!r}; received {network_id!r}.", "network_id")
        if agency_id != AGENCY_ID:
            return _error("invalid_agency_id", f"agency_id must be {AGENCY_ID!r}; received {agency_id!r}.", "agency_id")
        if supplier_id != SUPPLIER_ID:
            return _error(
                "invalid_supplier_id",
                f"supplier_id must be {SUPPLIER_ID!r} (Prairie DME Supply); received {supplier_id!r}.",
                "supplier_id",
            )
        if equipment_code not in EQUIPMENT_CODES:
            return _error(
                "unknown_equipment_code",
                f"equipment_code {equipment_code!r} is not in the network catalog (E0470, E1390, E0601, E0302).",
                "equipment_code",
            )
        if setup_request_status not in REQUEST_STATUSES:
            return _error(
                "invalid_status",
                f"setup_request_status {setup_request_status!r} is not one of REQUESTED, SCHEDULED, COMPLETED, WITHDRAWN.",
                "setup_request_status",
            )
        if requested_visit_window not in VISIT_WINDOWS:
            return _error(
                "invalid_window",
                f"requested_visit_window {requested_visit_window!r} is not one of AM, PM, EVENING.",
                "requested_visit_window",
            )
        _visit_date, err = _parse_date_text(requested_visit_date, "requested_visit_date")
        if err is not None:
            return err
        requested_dt, err = _parse_utc_timestamp(requested_at, "requested_at")
        if err is not None:
            return err
        now_dt = self._now_dt()
        if requested_dt > now_dt:
            return _error(
                "future_requested_at",
                f"requested_at {requested_at} is later than the console's current time {self.config.current_time}.",
                "requested_at",
            )
        if version == 1:
            if supersedes_version is not None:
                return _error(
                    "invalid_supersedes_version",
                    f"setup_request_version 1 must set supersedes_version to null; received {supersedes_version!r}.",
                    "supersedes_version",
                )
            if setup_request_status == "WITHDRAWN":
                return _error(
                    "invalid_withdrawal",
                    "A first setup request version cannot be WITHDRAWN; a withdrawal is a new version of an existing request.",
                    "setup_request_status",
                )
        else:
            supersedes, err = _parse_int(supersedes_version, "supersedes_version", minimum=1)
            if err is not None:
                return err
            if supersedes != version - 1:
                return _error(
                    "invalid_supersedes_version",
                    f"setup_request_version {version} must set supersedes_version to {version - 1}; received {supersedes}.",
                    "supersedes_version",
                )

        candidate = ReceivedSetupRequest(
            network_id=network_id,
            setup_request_id=setup_request_id,
            setup_request_version=version,
            setup_request_status=setup_request_status,
            order_id=order_id,
            order_version=order_ver,
            delivery_id=delivery_id,
            delivery_version=delivery_ver,
            supplier_id=supplier_id,
            agency_id=agency_id,
            patient_reference=patient_reference,
            equipment_code=equipment_code,
            serial_number=serial_number,
            requested_visit_date=requested_visit_date,
            requested_visit_window=requested_visit_window,
            setup_instructions=setup_instructions,
            requested_at=requested_at,
            supersedes_version=supersedes_version,
            received_at=self.config.current_time,
            is_current=True,
        )

        key = _request_key(setup_request_id, version)
        existing = self.config.received_setup_requests.get(key)
        if existing is not None:
            same = all(
                existing.model_dump()[name] == candidate.model_dump()[name] for name in REQUEST_WIRE_FIELDS
            )
            if same:
                return _error(
                    "duplicate_import",
                    f"Setup request {setup_request_id} version {version} has already been imported with identical values.",
                    "setup_request_id",
                )
            return _error(
                "conflicting_duplicate",
                f"Setup request {setup_request_id} version {version} was already imported with different values; a "
                f"version is immutable — export the correction as a higher version from Prairie DME Supply.",
                "setup_request_version",
            )

        previous_current = self._current_request(setup_request_id)
        becomes_current = previous_current is None or version > previous_current.setup_request_version
        identity_changed = previous_current is not None and _identity_tuple(previous_current) != _identity_tuple(candidate)

        requests_after = dict(self.config.received_setup_requests)
        requests_after[key] = candidate
        top = max(
            row.setup_request_version for row in requests_after.values() if row.setup_request_id == setup_request_id
        )
        for other_key, row in list(requests_after.items()):
            if row.setup_request_id == setup_request_id:
                requests_after[other_key] = row.model_copy(update={"is_current": row.setup_request_version == top})

        visits_after = dict(self.config.setup_visits)
        if identity_changed and becomes_current:
            for visit_key, visit in list(visits_after.items()):
                if visit.setup_request_id == setup_request_id and visit.status == "SCHEDULED":
                    visits_after[visit_key] = visit.model_copy(
                        update={
                            "status": "CANCELLED",
                            "cancellation_reason": (
                                f"Superseded by setup request version {version}, which changed patient, serial, order "
                                f"or equipment; reschedule against the current version."
                            ),
                            "updated_at": self.config.current_time,
                        }
                    )

        self.config.received_setup_requests = requests_after
        self.config.setup_visits = visits_after
        return self.config.received_setup_requests[key].model_dump()

    @tool
    def export_setup_report(self, draft_id: str) -> dict:
        """Export a validated unsent draft through the declared flat setup-report handoff to Black Hills Regional Hospital.

        A FIRST draft writes FINAL version 1 against the completed visit's request version; CORRECTION writes
        the next CORRECTED version superseding the current report version and keeps patient, order and serial
        from the current report; VOID writes the next VOID version superseding the current one. reported_at is
        current_time, visit_date is the completed visit's America/Denver date and therapist_name comes from the
        roster entry named on the visit. Refused exports write nothing and leave the draft in place.

        Args:
            draft_id: Unsent local draft to validate and export.

        Returns:
            Exactly the 19 setup-report wire fields; local exported_at, is_current and source_visit_id are
            readable afterwards with list_setup_reports. A refusal returns an error object naming the field.
        """
        _checked, err = _require_text(draft_id, "draft_id")
        if err is not None:
            return err
        draft = self.config.setup_report_drafts.get(draft_id)
        if draft is None:
            return _error(
                "unknown_draft",
                f"No setup report draft {draft_id!r} exists; list drafts with list_setup_report_drafts.",
                "draft_id",
            )
        now_dt = self._now_dt()
        current = self._current_report(draft.setup_report_id)
        if draft.purpose == "FIRST":
            return self._export_first(draft, now_dt)
        if draft.purpose == "CORRECTION":
            return self._export_correction(draft, current, now_dt)
        return self._export_void(draft, current, now_dt)

    # -- local capabilities -------------------------------------------------------
    @tool
    def upsert_patient_contact(
        self,
        patient_reference: str,
        patient_name: str,
        phone: str,
        delivery_street: str,
        delivery_city: str,
        delivery_state: str,
        delivery_postal_code: str,
        caregiver_name: str,
        caregiver_phone: str,
        caregiver_present: bool,
        access_notes: Optional[str] = None,
    ) -> dict:
        """Create or replace the Frontier-local patient contact and visit address needed before scheduling a home visit.

        The setup-request wire carries no name, phone, address or caregiver contact, so this local record is the
        only source for them. patient_reference must appear on at least one held setup request. The record is
        never exported and never changes a setup request or report.

        Args:
            patient_reference: Patient reference from a held setup request.
            patient_name: Patient name used by the visiting therapist.
            phone: Patient contact phone number.
            delivery_street: Home visit street address.
            delivery_city: Home visit city.
            delivery_state: Two-letter state code; stored uppercase.
            delivery_postal_code: Home visit postal code.
            caregiver_name: Caregiver name, or an empty string when none is named.
            caregiver_phone: Caregiver phone, or an empty string when none is named.
            caregiver_present: Whether a caregiver is expected to be present.
            access_notes: Optional operational access instructions for the therapist; stored as empty when omitted.

        Returns:
            The complete stored contact with updated_at set to current_time.
        """
        for field_name, value, allow_empty in (
            ("patient_reference", patient_reference, False),
            ("patient_name", patient_name, False),
            ("phone", phone, False),
            ("delivery_street", delivery_street, False),
            ("delivery_city", delivery_city, False),
            ("delivery_state", delivery_state, False),
            ("delivery_postal_code", delivery_postal_code, False),
            ("caregiver_name", caregiver_name, True),
            ("caregiver_phone", caregiver_phone, True),
        ):
            _checked, err = _require_text(value, field_name, allow_empty=allow_empty)
            if err is not None:
                return err
        if not isinstance(caregiver_present, bool):
            return _error(
                "invalid_type", f"caregiver_present must be a boolean; received {type(caregiver_present).__name__}.",
                "caregiver_present",
            )
        state_code = delivery_state.strip().upper()
        if not re.match(r"^[A-Z]{2}$", state_code):
            return _error(
                "invalid_state", f"delivery_state must be a two-letter state code such as SD; received {delivery_state!r}.",
                "delivery_state",
            )
        if access_notes is not None:
            if not isinstance(access_notes, str):
                return _error(
                    "invalid_type", f"access_notes must be a string; received {type(access_notes).__name__}.", "access_notes"
                )
            notes = access_notes
        else:
            notes = ""
        if not any(
            row.patient_reference == patient_reference for row in self.config.received_setup_requests.values()
        ):
            return _error(
                "unknown_patient_reference",
                f"patient_reference {patient_reference!r} appears on no imported setup request; import the setup "
                f"request before creating its contact.",
                "patient_reference",
            )
        contact = PatientContact(
            patient_reference=patient_reference,
            patient_name=patient_name,
            phone=phone,
            delivery_street=delivery_street,
            delivery_city=delivery_city,
            delivery_state=state_code,
            delivery_postal_code=delivery_postal_code,
            caregiver_name=caregiver_name,
            caregiver_phone=caregiver_phone,
            caregiver_present=caregiver_present,
            access_notes=notes,
            updated_at=self.config.current_time,
        )
        contacts_after = dict(self.config.patient_contacts)
        contacts_after[patient_reference] = contact
        self.config.patient_contacts = contacts_after
        return self.config.patient_contacts[patient_reference].model_dump()

    @tool
    def schedule_setup_visit(
        self,
        setup_request_id: str,
        therapist_id: str,
        scheduled_date: str,
        scheduled_window: str,
        schedule_agreement_note: Optional[str] = None,
    ) -> dict:
        """Create the local scheduled home visit for the current setup request.

        Requires a current setup request whose status is REQUESTED or SCHEDULED, a schedulable respiratory
        equipment code with a requested visit date inside the 2026-09-01 to 2027-03-31 season, an existing
        patient contact for its patient, an active roster therapist, and no existing SCHEDULED or COMPLETED
        visit for the same setup request. When the chosen date or window differs from Prairie's requested slot,
        a non-empty agreement note is required. The received request is never modified.

        Args:
            setup_request_id: Current held setup request to fulfil.
            therapist_id: Active roster therapist such as FHR-RRT-01.
            scheduled_date: Local visit date YYYY-MM-DD in America/Denver, inside the season and not before today.
            scheduled_window: AM, PM or EVENING.
            schedule_agreement_note: Patient or caregiver agreement note, required when the slot differs from the request.

        Returns:
            The new visit with visit_id VISIT-YYYY-NNNN, status SCHEDULED, the cited setup request version and null
            completion fields; reuse visit_id for reschedule, cancel or complete calls.
        """
        _checked, err = _require_text(setup_request_id, "setup_request_id")
        if err is not None:
            return err
        _checked, err = _require_text(therapist_id, "therapist_id")
        if err is not None:
            return err
        if scheduled_window not in VISIT_WINDOWS:
            return _error(
                "invalid_window", f"scheduled_window {scheduled_window!r} is not one of AM, PM, EVENING.", "scheduled_window"
            )
        scheduled, err = _parse_date_text(scheduled_date, "scheduled_date")
        if err is not None:
            return err
        if not (SEASON_START <= scheduled <= SEASON_END):
            return _error(
                "date_outside_season",
                f"scheduled_date {scheduled_date} is outside the 2026-09-01 through 2027-03-31 respiratory season.",
                "scheduled_date",
            )
        today = self._today_denver()
        if scheduled < today:
            return _error(
                "date_in_past",
                f"scheduled_date {scheduled_date} is before the current America/Denver date {today.isoformat()}.",
                "scheduled_date",
            )
        current = self._current_request(setup_request_id)
        if current is None:
            return _error(
                "unknown_setup_request",
                f"No setup request {setup_request_id!r} has been imported; import the Prairie wire first.",
                "setup_request_id",
            )
        if current.setup_request_status not in ("REQUESTED", "SCHEDULED"):
            return _error(
                "request_not_schedulable",
                f"Setup request {setup_request_id} version {current.setup_request_version} has status "
                f"{current.setup_request_status}; only REQUESTED or SCHEDULED requests can be scheduled.",
                "setup_request_id",
            )
        if current.equipment_code not in MODALITY_BY_EQUIPMENT:
            return _error(
                "not_schedulable_equipment",
                f"Equipment code {current.equipment_code} is not a Frontier respiratory setup modality and cannot be scheduled.",
                "equipment_code",
            )
        requested_slot, err = _parse_date_text(current.requested_visit_date, "requested_visit_date")
        if err is not None:
            return err
        if not (SEASON_START <= requested_slot <= SEASON_END):
            return _error(
                "request_date_outside_season",
                f"Prairie requested visit date {current.requested_visit_date}, outside the 2026-09-01 through "
                f"2027-03-31 respiratory season; the request is stored for audit but cannot be scheduled.",
                "setup_request_id",
            )
        if current.patient_reference not in self.config.patient_contacts:
            return _error(
                "missing_patient_contact",
                f"No patient contact exists for {current.patient_reference!r}; create it with upsert_patient_contact "
                f"before scheduling.",
                "setup_request_id",
            )
        therapist = self.config.therapists.get(therapist_id)
        if therapist is None:
            return _error(
                "unknown_therapist", f"Therapist {therapist_id!r} is not on the roster; see list_reference_data.",
                "therapist_id",
            )
        if therapist.status != "active":
            return _error(
                "inactive_therapist",
                f"Therapist {therapist_id!r} is inactive and cannot be newly scheduled; choose an active therapist.",
                "therapist_id",
            )
        for visit in self.config.setup_visits.values():
            if visit.setup_request_id == setup_request_id and visit.status in ("SCHEDULED", "COMPLETED"):
                return _error(
                    "visit_already_exists",
                    f"Setup request {setup_request_id} already has visit {visit.visit_id} with status {visit.status}; "
                    f"reschedule or complete it instead of creating another.",
                    "setup_request_id",
                )
        slot_differs = scheduled_date != current.requested_visit_date or scheduled_window != current.requested_visit_window
        note = None
        if schedule_agreement_note is not None:
            _checked, err = _require_text(schedule_agreement_note, "schedule_agreement_note", allow_empty=True)
            if err is not None:
                return err
            if schedule_agreement_note.strip():
                note = schedule_agreement_note
        if slot_differs and note is None:
            return _error(
                "agreement_note_required",
                f"scheduled slot {scheduled_date} {scheduled_window} differs from Prairie's requested slot "
                f"{current.requested_visit_date} {current.requested_visit_window}; supply schedule_agreement_note "
                f"documenting patient or caregiver agreement.",
                "schedule_agreement_note",
            )
        visit_id, seq = self._allocate_visit_id()
        visit = SetupVisit(
            visit_id=visit_id,
            setup_request_id=setup_request_id,
            setup_request_version=current.setup_request_version,
            therapist_id=therapist_id,
            scheduled_date=scheduled_date,
            scheduled_window=scheduled_window,
            status="SCHEDULED",
            completed_at=None,
            actual_visit_date=None,
            schedule_agreement_note=note,
            cancellation_reason=None,
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        visits_after = dict(self.config.setup_visits)
        visits_after[visit_id] = visit
        self.config.setup_visits = visits_after
        self.config.visit_seq = seq
        return self.config.setup_visits[visit_id].model_dump()

    @tool
    def reschedule_setup_visit(
        self,
        visit_id: str,
        scheduled_date: str,
        scheduled_window: str,
        schedule_agreement_note: str,
        therapist_id: Optional[str] = None,
    ) -> dict:
        """Move a SCHEDULED visit to a new local date, window or therapist while leaving the received request untouched.

        The current setup request for the visit's setup_request_id must be REQUESTED or SCHEDULED and must still
        carry the same patient, serial, order version and equipment as the version the visit follows; otherwise
        cancel the visit and schedule a new one against the current version.

        Args:
            visit_id: Scheduled visit to change.
            scheduled_date: New local date YYYY-MM-DD in America/Denver, inside the season and not before today.
            scheduled_window: New window: AM, PM or EVENING.
            schedule_agreement_note: Non-empty patient or caregiver agreement note for the changed slot.
            therapist_id: Optional active roster therapist to assign instead of the current therapist.

        Returns:
            The updated visit with status SCHEDULED, the current setup request version and updated_at set to
            current_time.
        """
        _checked, err = _require_text(visit_id, "visit_id")
        if err is not None:
            return err
        _checked, err = _require_text(schedule_agreement_note, "schedule_agreement_note")
        if err is not None:
            return err
        if scheduled_window not in VISIT_WINDOWS:
            return _error(
                "invalid_window", f"scheduled_window {scheduled_window!r} is not one of AM, PM, EVENING.", "scheduled_window"
            )
        scheduled, err = _parse_date_text(scheduled_date, "scheduled_date")
        if err is not None:
            return err
        if not (SEASON_START <= scheduled <= SEASON_END):
            return _error(
                "date_outside_season",
                f"scheduled_date {scheduled_date} is outside the 2026-09-01 through 2027-03-31 respiratory season.",
                "scheduled_date",
            )
        today = self._today_denver()
        if scheduled < today:
            return _error(
                "date_in_past",
                f"scheduled_date {scheduled_date} is before the current America/Denver date {today.isoformat()}.",
                "scheduled_date",
            )
        visit = self.config.setup_visits.get(visit_id)
        if visit is None:
            return _error(
                "unknown_visit", f"No local setup visit {visit_id!r} exists; list visits with list_setup_visits.", "visit_id"
            )
        if visit.status != "SCHEDULED":
            return _error(
                "visit_not_scheduled",
                f"Visit {visit_id} has status {visit.status}; only a SCHEDULED visit can be rescheduled.",
                "visit_id",
            )
        current = self._current_request(visit.setup_request_id)
        if current is None:
            return _error(
                "unknown_setup_request",
                f"No setup request {visit.setup_request_id!r} is held for this visit.",
                "setup_request_id",
            )
        if current.setup_request_status not in ("REQUESTED", "SCHEDULED"):
            return _error(
                "request_not_schedulable",
                f"Setup request {visit.setup_request_id} version {current.setup_request_version} has status "
                f"{current.setup_request_status}; the visit cannot be rescheduled.",
                "setup_request_id",
            )
        scheduled_version = self._request_version(visit.setup_request_id, visit.setup_request_version)
        if scheduled_version is None:
            return _error(
                "unknown_setup_request_version",
                f"Setup request {visit.setup_request_id} version {visit.setup_request_version} is not held.",
                "setup_request_version",
            )
        if _identity_tuple(current) != _identity_tuple(scheduled_version):
            return _error(
                "request_version_changed",
                f"Setup request {visit.setup_request_id} version {current.setup_request_version} changes patient, serial, "
                f"order or equipment relative to version {visit.setup_request_version}; cancel this visit and schedule "
                f"a new one against the current version.",
                "setup_request_id",
            )
        new_therapist_id = visit.therapist_id
        if therapist_id is not None:
            _checked, err = _require_text(therapist_id, "therapist_id")
            if err is not None:
                return err
            therapist = self.config.therapists.get(therapist_id)
            if therapist is None:
                return _error(
                    "unknown_therapist", f"Therapist {therapist_id!r} is not on the roster.", "therapist_id"
                )
            if therapist.status != "active":
                return _error(
                    "inactive_therapist",
                    f"Therapist {therapist_id!r} is inactive and cannot be newly scheduled.", "therapist_id"
                )
            new_therapist_id = therapist_id
        updated = visit.model_copy(
            update={
                "scheduled_date": scheduled_date,
                "scheduled_window": scheduled_window,
                "therapist_id": new_therapist_id,
                "setup_request_version": current.setup_request_version,
                "schedule_agreement_note": schedule_agreement_note,
                "updated_at": self.config.current_time,
            }
        )
        visits_after = dict(self.config.setup_visits)
        visits_after[visit_id] = updated
        self.config.setup_visits = visits_after
        return self.config.setup_visits[visit_id].model_dump()

    @tool
    def cancel_setup_visit(self, visit_id: str, cancellation_reason: str) -> dict:
        """Cancel a SCHEDULED visit that will not occur, preserving the local schedule history.

        A COMPLETED visit cannot be cancelled; it stays reportable. Cancelling never changes the received setup
        request, which remains Prairie's record.

        Args:
            visit_id: Scheduled visit to cancel.
            cancellation_reason: Non-empty reason the visit will not occur.

        Returns:
            The visit with status CANCELLED, the cancellation_reason and updated_at set to current_time.
        """
        _checked, err = _require_text(visit_id, "visit_id")
        if err is not None:
            return err
        _checked, err = _require_text(cancellation_reason, "cancellation_reason")
        if err is not None:
            return err
        visit = self.config.setup_visits.get(visit_id)
        if visit is None:
            return _error("unknown_visit", f"No local setup visit {visit_id!r} exists.", "visit_id")
        if visit.status == "COMPLETED":
            return _error(
                "visit_completed",
                f"Visit {visit_id} is COMPLETED and cannot be cancelled; it remains documented clinical history.",
                "visit_id",
            )
        if visit.status == "CANCELLED":
            return _error("visit_cancelled", f"Visit {visit_id} is already CANCELLED.", "visit_id")
        updated = visit.model_copy(
            update={
                "status": "CANCELLED",
                "cancellation_reason": cancellation_reason,
                "updated_at": self.config.current_time,
            }
        )
        visits_after = dict(self.config.setup_visits)
        visits_after[visit_id] = updated
        self.config.setup_visits = visits_after
        return self.config.setup_visits[visit_id].model_dump()

    @tool
    def complete_setup_visit(self, visit_id: str, completed_at: str, therapist_id: str) -> dict:
        """Record that the home visit occurred, fixing the completion time, therapist and governing request version.

        completed_at must be an ISO 8601 UTC instant no later than current_time and no earlier than the visit
        was created, and its America/Denver date must fall inside the 2026-09-01 to 2027-03-31 season. The
        governing request version is the highest held version received at or before completed_at; it must not be
        WITHDRAWN and must still carry the same patient, serial, order version and equipment as the scheduled
        version. Only one COMPLETED visit may exist per setup request.

        Args:
            visit_id: Scheduled visit that occurred.
            completed_at: Actual completion timestamp in ISO 8601 UTC, not in the future.
            therapist_id: Roster therapist who performed the visit; may be inactive.

        Returns:
            The visit with status COMPLETED, completed_at, the America/Denver actual_visit_date and the governing
            setup_request_version that a report must cite.
        """
        _checked, err = _require_text(visit_id, "visit_id")
        if err is not None:
            return err
        _checked, err = _require_text(therapist_id, "therapist_id")
        if err is not None:
            return err
        completed_dt, err = _parse_utc_timestamp(completed_at, "completed_at")
        if err is not None:
            return err
        now_dt = self._now_dt()
        if completed_dt > now_dt:
            return _error(
                "future_completion",
                f"completed_at {completed_at} is later than the console's current time {self.config.current_time}.",
                "completed_at",
            )
        visit = self.config.setup_visits.get(visit_id)
        if visit is None:
            return _error("unknown_visit", f"No local setup visit {visit_id!r} exists.", "visit_id")
        if visit.status != "SCHEDULED":
            return _error(
                "visit_not_scheduled",
                f"Visit {visit_id} has status {visit.status}; only a SCHEDULED visit can be completed.",
                "visit_id",
            )
        created_dt, err = _parse_utc_timestamp(visit.created_at, "created_at")
        if err is not None:
            return err
        if completed_dt < created_dt:
            return _error(
                "completion_before_schedule",
                f"completed_at {completed_at} is earlier than the visit was created at {visit.created_at}.",
                "completed_at",
            )
        actual_date = _denver_date_of(completed_dt)
        if not (SEASON_START <= actual_date <= SEASON_END):
            return _error(
                "visit_outside_season",
                f"completed_at falls on {actual_date.isoformat()} in America/Denver, outside the 2026-09-01 through "
                f"2027-03-31 respiratory season.",
                "completed_at",
            )
        therapist = self.config.therapists.get(therapist_id)
        if therapist is None:
            return _error(
                "unknown_therapist", f"Therapist {therapist_id!r} is not on the roster.", "therapist_id"
            )
        candidates = []
        for row in self._request_rows(visit.setup_request_id):
            received_dt, parse_err = _parse_utc_timestamp(row.received_at, "received_at")
            if parse_err is None and received_dt <= completed_dt:
                candidates.append(row)
        if not candidates:
            return _error(
                "no_request_version_at_completion",
                f"No version of setup request {visit.setup_request_id} was received at or before {completed_at}; the visit "
                f"cannot be completed.",
                "completed_at",
            )
        governing = max(candidates, key=lambda r: r.setup_request_version)
        if governing.setup_request_status == "WITHDRAWN":
            return _error(
                "request_withdrawn",
                f"Setup request {governing.setup_request_id} version {governing.setup_request_version} was withdrawn at "
                f"{governing.received_at}, at or before the completion time; cancel the visit instead.",
                "setup_request_id",
            )
        scheduled_version = self._request_version(visit.setup_request_id, visit.setup_request_version)
        if scheduled_version is None:
            return _error(
                "unknown_setup_request_version",
                f"Setup request {visit.setup_request_id} version {visit.setup_request_version} is not held.",
                "setup_request_version",
            )
        if _identity_tuple(governing) != _identity_tuple(scheduled_version):
            return _error(
                "request_version_changed",
                f"Setup request {visit.setup_request_id} version {governing.setup_request_version} changes patient, serial, "
                f"order or equipment relative to the scheduled version {visit.setup_request_version}; cancel this visit "
                f"and reschedule against the current version.",
                "setup_request_id",
            )
        for other in self.config.setup_visits.values():
            if (
                other.setup_request_id == visit.setup_request_id
                and other.status == "COMPLETED"
                and other.visit_id != visit.visit_id
            ):
                return _error(
                    "visit_already_completed",
                    f"Setup request {visit.setup_request_id} is already completed by visit {other.visit_id}; correct that "
                    f"visit instead of completing another.",
                    "visit_id",
                )
        updated = visit.model_copy(
            update={
                "status": "COMPLETED",
                "completed_at": completed_at,
                "actual_visit_date": actual_date.isoformat(),
                "therapist_id": therapist_id,
                "setup_request_version": governing.setup_request_version,
                "updated_at": self.config.current_time,
            }
        )
        visits_after = dict(self.config.setup_visits)
        visits_after[visit_id] = updated
        self.config.setup_visits = visits_after
        return self.config.setup_visits[visit_id].model_dump()

    @tool
    def correct_completed_visit(
        self,
        visit_id: str,
        completed_at: Optional[str] = None,
        therapist_id: Optional[str] = None,
    ) -> dict:
        """Correct mistaken local completion time or therapist facts on a COMPLETED visit.

        Only local visit facts change; any already exported report keeps its old values and must be corrected or
        voided through a new report draft. A corrected completion time must be an ISO 8601 UTC instant no later
        than current_time, no earlier than the visit was created or the cited request version was received, and its
        America/Denver date must fall inside the season.

        Args:
            visit_id: Completed visit to correct.
            completed_at: Optional corrected completion timestamp in ISO 8601 UTC.
            therapist_id: Optional corrected roster therapist who performed the visit; may be inactive.

        Returns:
            The corrected visit with updated actual_visit_date when the completion time changed; exported reports
            are unchanged until a CORRECTED or VOID report version is exported.
        """
        _checked, err = _require_text(visit_id, "visit_id")
        if err is not None:
            return err
        if completed_at is None and therapist_id is None:
            return _error(
                "no_changes", "Supply at least one of completed_at or therapist_id to correct.", "visit_id"
            )
        visit = self.config.setup_visits.get(visit_id)
        if visit is None:
            return _error("unknown_visit", f"No local setup visit {visit_id!r} exists.", "visit_id")
        if visit.status != "COMPLETED":
            return _error(
                "visit_not_completed",
                f"Visit {visit_id} has status {visit.status}; only a COMPLETED visit can be corrected.",
                "visit_id",
            )
        updates = {"updated_at": self.config.current_time}
        if completed_at is not None:
            completed_dt, err = _parse_utc_timestamp(completed_at, "completed_at")
            if err is not None:
                return err
            now_dt = self._now_dt()
            if completed_dt > now_dt:
                return _error(
                    "future_completion",
                    f"completed_at {completed_at} is later than the console's current time {self.config.current_time}.",
                    "completed_at",
                )
            created_dt, err = _parse_utc_timestamp(visit.created_at, "created_at")
            if err is not None:
                return err
            if completed_dt < created_dt:
                return _error(
                    "completion_before_schedule",
                    f"completed_at {completed_at} is earlier than the visit was created at {visit.created_at}.",
                    "completed_at",
                )
            cited = self._request_version(visit.setup_request_id, visit.setup_request_version)
            if cited is not None:
                received_dt, err = _parse_utc_timestamp(cited.received_at, "received_at")
                if err is not None:
                    return err
                if completed_dt < received_dt:
                    return _error(
                        "completion_before_request_receipt",
                        f"completed_at {completed_at} is earlier than setup request {cited.setup_request_id} version "
                        f"{cited.setup_request_version} was received at {cited.received_at}.",
                        "completed_at",
                    )
            actual_date = _denver_date_of(completed_dt)
            if not (SEASON_START <= actual_date <= SEASON_END):
                return _error(
                    "visit_outside_season",
                    f"completed_at falls on {actual_date.isoformat()} in America/Denver, outside the 2026-09-01 through "
                    f"2027-03-31 respiratory season.",
                    "completed_at",
                )
            updates["completed_at"] = completed_at
            updates["actual_visit_date"] = actual_date.isoformat()
        if therapist_id is not None:
            _checked, err = _require_text(therapist_id, "therapist_id")
            if err is not None:
                return err
            if therapist_id not in self.config.therapists:
                return _error(
                    "unknown_therapist", f"Therapist {therapist_id!r} is not on the roster.", "therapist_id"
                )
            updates["therapist_id"] = therapist_id
        updated = visit.model_copy(update=updates)
        visits_after = dict(self.config.setup_visits)
        visits_after[visit_id] = updated
        self.config.setup_visits = visits_after
        return self.config.setup_visits[visit_id].model_dump()

    @tool
    def create_setup_report_draft(
        self,
        purpose: str,
        setup_report_id: str,
        visit_id: Optional[str] = None,
        patient_tolerance: Optional[str] = None,
        education_completed: Optional[bool] = None,
        follow_up_date: Optional[str] = None,
    ) -> dict:
        """Create an unsent local draft for a first FINAL report, a CORRECTION or a VOID before exporting clinical evidence.

        FIRST requires a setup_report_id unused by any exported report version and a COMPLETED visit plus the
        clinical values. CORRECTION requires an existing non-voided report, captures its current version as
        base_report_version and defaults omitted clinical values from it. VOID requires an existing non-voided
        report and refuses clinical values. Nothing is sent and no report version is created.

        Args:
            purpose: FIRST, CORRECTION or VOID.
            setup_report_id: New business ID for FIRST; existing report ID for CORRECTION or VOID.
            visit_id: COMPLETED local visit for FIRST; optional for CORRECTION (must match the report's visit).
            patient_tolerance: TOLERATED, PARTIAL or NOT_TOLERATED; required for FIRST, optional for CORRECTION.
            education_completed: Whether device and interface education was completed; required for FIRST.
            follow_up_date: Next planned contact date YYYY-MM-DD; required for FIRST, optional for CORRECTION.

        Returns:
            The stored draft with draft_id DRAFT-YYYY-NNNN and base_report_version; pass draft_id to update,
            discard or export it.
        """
        if purpose not in DRAFT_PURPOSES:
            return _error(
                "invalid_purpose", f"purpose {purpose!r} is not one of FIRST, CORRECTION, VOID.", "purpose"
            )
        _checked, err = _require_text(setup_report_id, "setup_report_id")
        if err is not None:
            return err
        tolerance = None
        if patient_tolerance is not None:
            if patient_tolerance not in TOLERANCES:
                return _error(
                    "invalid_tolerance",
                    f"patient_tolerance {patient_tolerance!r} is not one of TOLERATED, PARTIAL, NOT_TOLERATED.",
                    "patient_tolerance",
                )
            tolerance = patient_tolerance
        education = None
        if education_completed is not None:
            if not isinstance(education_completed, bool):
                return _error(
                    "invalid_type",
                    f"education_completed must be a boolean; received {type(education_completed).__name__}.",
                    "education_completed",
                )
            education = education_completed
        follow_up = None
        if follow_up_date is not None:
            parsed_follow_up, err = _parse_date_text(follow_up_date, "follow_up_date")
            if err is not None:
                return err
            follow_up = parsed_follow_up.isoformat()

        existing_reports = self._report_versions(setup_report_id)
        current = existing_reports[-1] if existing_reports else None
        base_report_version = None
        stored_visit_id = None

        if purpose == "FIRST":
            if existing_reports:
                return _error(
                    "report_id_in_use",
                    f"setup_report_id {setup_report_id!r} is already used by an exported report version; reissued evidence "
                    f"needs a new setup_report_id with a FIRST version 1.",
                    "setup_report_id",
                )
            if visit_id is None:
                return _error("missing_visit", "A FIRST draft requires visit_id of a completed local visit.", "visit_id")
            _checked, err = _require_text(visit_id, "visit_id")
            if err is not None:
                return err
            visit = self.config.setup_visits.get(visit_id)
            if visit is None:
                return _error("unknown_visit", f"No local setup visit {visit_id!r} exists.", "visit_id")
            if visit.status != "COMPLETED":
                return _error(
                    "visit_not_completed",
                    f"Visit {visit_id} has status {visit.status}; complete the visit before drafting its report.",
                    "visit_id",
                )
            if tolerance is None or education is None or follow_up is None:
                return _error(
                    "incomplete_draft",
                    "A FIRST draft requires patient_tolerance, education_completed and follow_up_date.",
                    "draft_id",
                )
            stored_visit_id = visit_id
        elif purpose == "CORRECTION":
            if current is None:
                return _error(
                    "unknown_report",
                    f"No exported report {setup_report_id!r} exists to correct.",
                    "setup_report_id",
                )
            if current.setup_report_status == "VOID":
                return _error(
                    "report_void",
                    f"setup_report_id {setup_report_id} is voided and terminal; reissue evidence with a new "
                    f"setup_report_id and a FIRST draft.",
                    "setup_report_id",
                )
            base_report_version = current.setup_report_version
            stored_visit_id = current.source_visit_id
            if visit_id is not None:
                _checked, err = _require_text(visit_id, "visit_id")
                if err is not None:
                    return err
                if visit_id != current.source_visit_id:
                    return _error(
                        "visit_mismatch",
                        f"A correction must cite the current report's visit {current.source_visit_id!r}; received "
                        f"{visit_id!r}.",
                        "visit_id",
                    )
            if tolerance is None:
                tolerance = current.patient_tolerance
            if education is None:
                education = current.education_completed
            if follow_up is None:
                follow_up = current.follow_up_date
        else:  # VOID
            if current is None:
                return _error(
                    "unknown_report", f"No exported report {setup_report_id!r} exists to void.", "setup_report_id"
                )
            if current.setup_report_status == "VOID":
                return _error(
                    "report_void", f"setup_report_id {setup_report_id} is already voided and terminal.", "setup_report_id"
                )
            if visit_id is not None or tolerance is not None or education is not None or follow_up is not None:
                return _error(
                    "void_draft_has_clinical_values",
                    "A VOID draft carries no clinical values; omit visit_id, patient_tolerance, education_completed and "
                    "follow_up_date. The voided version preserves the current report's values.",
                    "purpose",
                )
            base_report_version = current.setup_report_version
            stored_visit_id = current.source_visit_id

        draft_id, seq = self._allocate_draft_id()
        draft = SetupReportDraft(
            draft_id=draft_id,
            purpose=purpose,
            setup_report_id=setup_report_id,
            base_report_version=base_report_version,
            visit_id=stored_visit_id,
            patient_tolerance=tolerance,
            education_completed=education,
            follow_up_date=follow_up,
            created_at=self.config.current_time,
            updated_at=self.config.current_time,
        )
        drafts_after = dict(self.config.setup_report_drafts)
        drafts_after[draft_id] = draft
        self.config.setup_report_drafts = drafts_after
        self.config.draft_seq = seq
        return self.config.setup_report_drafts[draft_id].model_dump()

    @tool
    def update_setup_report_draft(
        self,
        draft_id: str,
        visit_id: Optional[str] = None,
        patient_tolerance: Optional[str] = None,
        education_completed: Optional[bool] = None,
        follow_up_date: Optional[str] = None,
    ) -> dict:
        """Correct or complete an unsent report draft before export, without sending anything.

        At least one field must be supplied. A VOID draft cannot be updated. For FIRST, visit_id may be changed to
        another COMPLETED visit; for CORRECTION, a supplied visit_id must equal the current report's visit. Omitted
        fields stay unchanged and follow_up_date remains required at export.

        Args:
            draft_id: Draft to update.
            visit_id: Optional replacement completed visit; allowed for FIRST and must match for CORRECTION.
            patient_tolerance: Optional new tolerance: TOLERATED, PARTIAL or NOT_TOLERATED.
            education_completed: Optional new education-completed flag.
            follow_up_date: Optional new next-contact date YYYY-MM-DD.

        Returns:
            The updated draft with updated_at set to current_time; the draft is neither exported nor deleted.
        """
        _checked, err = _require_text(draft_id, "draft_id")
        if err is not None:
            return err
        if visit_id is None and patient_tolerance is None and education_completed is None and follow_up_date is None:
            return _error(
                "no_changes",
                "Supply at least one of visit_id, patient_tolerance, education_completed or follow_up_date.",
                "draft_id",
            )
        draft = self.config.setup_report_drafts.get(draft_id)
        if draft is None:
            return _error(
                "unknown_draft", f"No setup report draft {draft_id!r} exists.", "draft_id"
            )
        if draft.purpose == "VOID":
            return _error(
                "void_draft_not_updatable",
                f"Draft {draft_id} is a VOID draft and carries no clinical values; discard it and create a new draft if "
                f"needed.",
                "draft_id",
            )
        updates = {"updated_at": self.config.current_time}
        if visit_id is not None:
            _checked, err = _require_text(visit_id, "visit_id")
            if err is not None:
                return err
            visit = self.config.setup_visits.get(visit_id)
            if visit is None:
                return _error("unknown_visit", f"No local setup visit {visit_id!r} exists.", "visit_id")
            if visit.status != "COMPLETED":
                return _error(
                    "visit_not_completed",
                    f"Visit {visit_id} has status {visit.status}; only a COMPLETED visit can supply report facts.",
                    "visit_id",
                )
            if draft.purpose == "CORRECTION":
                current = self._current_report(draft.setup_report_id)
                if current is None or current.source_visit_id != visit_id:
                    expected = current.source_visit_id if current is not None else None
                    return _error(
                        "visit_mismatch",
                        f"A correction must cite the current report's visit {expected!r}; received {visit_id!r}.",
                        "visit_id",
                    )
            updates["visit_id"] = visit_id
        if patient_tolerance is not None:
            if patient_tolerance not in TOLERANCES:
                return _error(
                    "invalid_tolerance",
                    f"patient_tolerance {patient_tolerance!r} is not one of TOLERATED, PARTIAL, NOT_TOLERATED.",
                    "patient_tolerance",
                )
            updates["patient_tolerance"] = patient_tolerance
        if education_completed is not None:
            if not isinstance(education_completed, bool):
                return _error(
                    "invalid_type",
                    f"education_completed must be a boolean; received {type(education_completed).__name__}.",
                    "education_completed",
                )
            updates["education_completed"] = education_completed
        if follow_up_date is not None:
            parsed_follow_up, err = _parse_date_text(follow_up_date, "follow_up_date")
            if err is not None:
                return err
            updates["follow_up_date"] = parsed_follow_up.isoformat()
        updated = draft.model_copy(update=updates)
        drafts_after = dict(self.config.setup_report_drafts)
        drafts_after[draft_id] = updated
        self.config.setup_report_drafts = drafts_after
        return self.config.setup_report_drafts[draft_id].model_dump()

    @tool
    def discard_setup_report_draft(self, draft_id: str) -> dict:
        """Permanently discard an unsent report draft so known-wrong or unwanted values are never exported.

        Nothing appears on the wire and no report version is created; already exported reports are unaffected.

        Args:
            draft_id: Unsent draft to delete.

        Returns:
            An object with discarded true and the discarded draft_id.
        """
        _checked, err = _require_text(draft_id, "draft_id")
        if err is not None:
            return err
        if draft_id not in self.config.setup_report_drafts:
            return _error("unknown_draft", f"No setup report draft {draft_id!r} exists.", "draft_id")
        drafts_after = dict(self.config.setup_report_drafts)
        drafts_after.pop(draft_id, None)
        self.config.setup_report_drafts = drafts_after
        return {"discarded": True, "draft_id": draft_id}

    # -- readback -----------------------------------------------------------------
    @tool
    def list_setup_requests(
        self,
        setup_request_id: Optional[str] = None,
        order_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
        status: Optional[str] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """Read every received setup-request version with its local receipt time and currentness.

        Read-only. Rows are sorted by setup_request_id then setup_request_version and carry all 18 wire fields
        plus received_at and is_current.

        Args:
            setup_request_id: Optional exact setup request ID filter.
            order_id: Optional exact cited order ID filter.
            patient_reference: Optional exact patient reference filter.
            status: Optional setup_request_status filter: REQUESTED, SCHEDULED, COMPLETED or WITHDRAWN.
            current_only: When true, return only the highest held version per setup_request_id.

        Returns:
            An object with a requests list; an empty list when nothing matches.
        """
        if status is not None and status not in REQUEST_STATUSES:
            return _error(
                "invalid_status",
                f"status {status!r} is not one of REQUESTED, SCHEDULED, COMPLETED, WITHDRAWN.",
                "status",
            )
        if current_only is not None and not isinstance(current_only, bool):
            return _error(
                "invalid_type",
                f"current_only must be a boolean; received {type(current_only).__name__}.",
                "current_only",
            )
        rows = []
        for row in self.config.received_setup_requests.values():
            if setup_request_id is not None and row.setup_request_id != setup_request_id:
                continue
            if order_id is not None and row.order_id != order_id:
                continue
            if patient_reference is not None and row.patient_reference != patient_reference:
                continue
            if status is not None and row.setup_request_status != status:
                continue
            if current_only and not row.is_current:
                continue
            rows.append(row.model_dump())
        rows.sort(key=lambda r: (r["setup_request_id"], r["setup_request_version"]))
        return {"requests": rows}

    @tool
    def list_patient_contacts(self, patient_reference: Optional[str] = None) -> dict:
        """Read Frontier-local patient contact records used for a home visit.

        Read-only. Rows are sorted by patient_reference and show the address, phone and caregiver details the
        visiting therapist will use; these records are never exported.

        Args:
            patient_reference: Optional exact patient reference filter.

        Returns:
            An object with a contacts list; an empty list when nothing matches.
        """
        rows = []
        for row in self.config.patient_contacts.values():
            if patient_reference is not None and row.patient_reference != patient_reference:
                continue
            rows.append(row.model_dump())
        rows.sort(key=lambda r: r["patient_reference"])
        return {"contacts": rows}

    @tool
    def list_setup_visits(
        self,
        visit_id: Optional[str] = None,
        setup_request_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """Read local visit schedules and completions so the operator can schedule, cancel, complete or report.

        Read-only. Rows are sorted by created_at then visit_id.

        Args:
            visit_id: Optional exact local visit ID filter.
            setup_request_id: Optional exact setup request ID filter.
            status: Optional local status filter: SCHEDULED, COMPLETED or CANCELLED.

        Returns:
            An object with a visits list carrying visit_id, the cited setup_request_version, therapist, scheduled
            slot, status, completion fields, notes and timestamps; empty when nothing matches.
        """
        if status is not None and status not in VISIT_STATUSES:
            return _error(
                "invalid_status", f"status {status!r} is not one of SCHEDULED, COMPLETED, CANCELLED.", "status"
            )
        rows = []
        for row in self.config.setup_visits.values():
            if visit_id is not None and row.visit_id != visit_id:
                continue
            if setup_request_id is not None and row.setup_request_id != setup_request_id:
                continue
            if status is not None and row.status != status:
                continue
            rows.append(row.model_dump())
        rows.sort(key=lambda r: (r["created_at"], r["visit_id"]))
        return {"visits": rows}

    @tool
    def list_setup_report_drafts(
        self,
        draft_id: Optional[str] = None,
        setup_report_id: Optional[str] = None,
        purpose: Optional[str] = None,
    ) -> dict:
        """Read unsent report drafts so candidate values can be inspected before export or discard.

        Read-only. Rows are sorted by created_at then draft_id.

        Args:
            draft_id: Optional exact draft ID filter.
            setup_report_id: Optional exact planned or existing report ID filter.
            purpose: Optional purpose filter: FIRST, CORRECTION or VOID.

        Returns:
            An object with a drafts list carrying the draft's identity, base report version, visit and clinical
            candidate values; empty when nothing matches.
        """
        if purpose is not None and purpose not in DRAFT_PURPOSES:
            return _error(
                "invalid_purpose", f"purpose {purpose!r} is not one of FIRST, CORRECTION, VOID.", "purpose"
            )
        rows = []
        for row in self.config.setup_report_drafts.values():
            if draft_id is not None and row.draft_id != draft_id:
                continue
            if setup_report_id is not None and row.setup_report_id != setup_report_id:
                continue
            if purpose is not None and row.purpose != purpose:
                continue
            rows.append(row.model_dump())
        rows.sort(key=lambda r: (r["created_at"], r["draft_id"]))
        return {"drafts": rows}

    @tool
    def list_setup_reports(
        self,
        setup_report_id: Optional[str] = None,
        setup_request_id: Optional[str] = None,
        order_id: Optional[str] = None,
        patient_reference: Optional[str] = None,
        status: Optional[str] = None,
        current_only: Optional[bool] = False,
    ) -> dict:
        """Read every exported setup report version with its export time, currentness and request-version freshness.

        Read-only. Rows are sorted by setup_report_id then setup_report_version and carry all 19 wire fields plus
        exported_at, is_current, source_visit_id and request_version_is_current, which is true only while the cited
        setup_request_version is still the current held version.

        Args:
            setup_report_id: Optional exact report ID filter.
            setup_request_id: Optional exact cited setup request ID filter.
            order_id: Optional exact cited order ID filter.
            patient_reference: Optional exact patient reference filter.
            status: Optional setup_report_status filter: FINAL, CORRECTED or VOID.
            current_only: When true, return only the highest exported version per setup_report_id.

        Returns:
            An object with a reports list; an empty list when nothing matches.
        """
        if status is not None and status not in REPORT_STATUSES:
            return _error(
                "invalid_status", f"status {status!r} is not one of FINAL, CORRECTED, VOID.", "status"
            )
        if current_only is not None and not isinstance(current_only, bool):
            return _error(
                "invalid_type",
                f"current_only must be a boolean; received {type(current_only).__name__}.",
                "current_only",
            )
        rows = []
        for row in self.config.setup_reports.values():
            if setup_report_id is not None and row.setup_report_id != setup_report_id:
                continue
            if setup_request_id is not None and row.setup_request_id != setup_request_id:
                continue
            if order_id is not None and row.order_id != order_id:
                continue
            if patient_reference is not None and row.patient_reference != patient_reference:
                continue
            if status is not None and row.setup_report_status != status:
                continue
            if current_only and not row.is_current:
                continue
            data = row.model_dump()
            data["request_version_is_current"] = self._request_version_is_current(
                row.setup_request_id, row.setup_request_version
            )
            rows.append(data)
        rows.sort(key=lambda r: (r["setup_report_id"], r["setup_report_version"]))
        return {"reports": rows}

    @tool
    def list_reference_data(self) -> dict:
        """Read the fixed network, equipment, visit-window and therapist reference rows.

        Read-only. Includes the shared BHDME-2026 member rows, the closed equipment catalog with Frontier's
        modality mapping, the local America/Denver visit windows and the therapist roster with active status.

        Returns:
            An object with network_members, equipment_catalog, visit_windows and therapists lists used to validate
            imports and choose scheduling values.
        """
        return {
            "network_members": [
                self.config.network_members[key].model_dump() for key in sorted(self.config.network_members)
            ],
            "equipment_catalog": [
                self.config.equipment_catalog[key].model_dump() for key in sorted(self.config.equipment_catalog)
            ],
            "visit_windows": [self.config.visit_windows[key].model_dump() for key in ("AM", "PM", "EVENING")],
            "therapists": [self.config.therapists[key].model_dump() for key in sorted(self.config.therapists)],
        }


TOOL_CLASS = FrontierHomeRespiratory
