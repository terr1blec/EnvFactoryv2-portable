import math
import re
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Dict, Iterable, List, Literal, Optional, Tuple, Union

from pydantic import AfterValidator, BaseModel, Field, ValidationError

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Shared contract constants
# ---------------------------------------------------------------------------

DAM_ID = "NM-DS-0142"
DAM_NAME = "Ocotillo Dam"
METHODS: Tuple[str, ...] = ("SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE")
FINDING_CODES: Tuple[str, ...] = ("UPSTREAM_DEPRESSION", "SPILLWAY_SPALL", "TOE_SEEPAGE", "OTHER")
MEASUREMENT_UNITS: Tuple[str, ...] = ("ft", "in", "gpm")
WIRE_STATUSES: Tuple[str, ...] = ("FINAL", "CORRECTED", "VOID")
EVIDENCE_STATUSES: Tuple[str, ...] = ("ACTIVE", "VOIDED")
DRAFT_STATUSES: Tuple[str, ...] = ("DRAFT", "DISCARDED", "EXPORTED")
ASSIGNMENT_STATUSES: Tuple[str, ...] = ("SCHEDULED", "CANCELLED")
DIVER_ROLES: Tuple[str, ...] = ("Diver", "Standby Diver")

_REPORT_ID_RE = re.compile(r"^UW-2026-\d{4}$")

MethodCode = Literal["SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE"]
FindingCode = Literal["UPSTREAM_DEPRESSION", "SPILLWAY_SPALL", "TOE_SEEPAGE", "OTHER"]
WireStatus = Literal["FINAL", "CORRECTED", "VOID"]
PersonRole = Literal["Diving Supervisor", "Diver", "Tender", "Standby Diver"]
EvidenceStatus = Literal["ACTIVE", "VOIDED"]
DraftStatus = Literal["DRAFT", "DISCARDED", "EXPORTED"]
AssignmentStatus = Literal["SCHEDULED", "CANCELLED"]
MeasurementUnit = Literal["ft", "in", "gpm"]


# ---------------------------------------------------------------------------
# Refusals and argument validation helpers
# ---------------------------------------------------------------------------


class _Refusal(Exception):
    """Internal control-flow exception carrying a native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def to_dict(self) -> dict:
        error: Dict[str, str] = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        return {"success": False, "error": error}


def _as_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("validation_error", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("validation_error", f"{field} must be a non-empty string.", field)
    return value


def _as_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("validation_error", f"{field} must be an integer.", field)
    return value


def _as_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("validation_error", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("validation_error", f"{field} must be a finite number.", field)
    return number


def _as_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("validation_error", f"{field} must be a boolean.", field)
    return value


def _as_list(value: object, field: str) -> list:
    if not isinstance(value, list):
        raise _Refusal("validation_error", f"{field} must be an array.", field)
    return value


def _as_date(value: object, field: str) -> date:
    text = _as_str(value, field)
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "validation_error",
            f"{field} must be a calendar date in YYYY-MM-DD format.",
            field,
        )
    if len(text) != 10 or parsed.isoformat() != text:
        raise _Refusal(
            "validation_error",
            f"{field} must be a calendar date in YYYY-MM-DD format.",
            field,
        )
    return parsed


def _date_of_stored(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except (TypeError, ValueError):
        raise _Refusal("invalid_state", f"Stored date {text!r} is not a valid YYYY-MM-DD calendar date.", "date")


def _valid_date_text(value: str) -> str:
    try:
        parsed = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError("must be a calendar date in YYYY-MM-DD format")
    if len(value) != 10 or parsed.isoformat() != value:
        raise ValueError("must be a calendar date in YYYY-MM-DD format")
    return value


DateStr = Annotated[str, AfterValidator(_valid_date_text)]
DateParam = Annotated[str, Field(json_schema_extra={"format": "date"})]


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _denver_local_date(instant: str) -> date:
    """Resolve the America/Denver calendar date of an ISO 8601 instant in state."""
    text = instant.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal("invalid_state", "current_time is not a valid ISO 8601 instant.", "current_time")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    utc_moment = moment.astimezone(timezone.utc)
    try:
        from zoneinfo import ZoneInfo

        return utc_moment.astimezone(ZoneInfo("America/Denver")).date()
    except Exception:
        dst_start = datetime.combine(_nth_sunday(utc_moment.year, 3, 2), time(9, 0), tzinfo=timezone.utc)
        dst_end = datetime.combine(_nth_sunday(utc_moment.year, 11, 1), time(8, 0), tzinfo=timezone.utc)
        offset = -6 if dst_start <= utc_moment < dst_end else -7
        return (utc_moment + timedelta(hours=offset)).date()


def _work_order_key(work_order_id: str, version: int) -> str:
    return f"{work_order_id}#v{version}"


def _report_key(report_id: str, version: int) -> str:
    return f"{report_id}#v{version}"


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class Finding(BaseModel):
    """One underwater finding object carried on the inspection report wire."""

    finding_code: FindingCode = Field(description="UPSTREAM_DEPRESSION, SPILLWAY_SPALL, TOE_SEEPAGE or OTHER.")
    station: str = Field(min_length=1, description="Station or feature location on the dam axis, for example 3+80.")
    description: str = Field(min_length=1, description="Observed condition text, including dimensions seen.")
    condition_rating: int = Field(ge=1, le=5, description="Integer 1-5; 1 = no deficiency observed, 5 = potentially unsafe.")


class InspectionWorkOrder(BaseModel):
    """Verbatim peer-owned inspection work order version received from CebollaIrrigation."""

    work_order_id: str = Field(min_length=1, description="Business work order ID, for example WO-2026-0011.")
    version: int = Field(ge=1, description="Version number of this work order business ID.")
    prior_version: Optional[int] = Field(default=None, description="Version replaced by this one; null only on version 1.")
    status: WireStatus = Field(description="FINAL for first issue, CORRECTED for a reissue, VOID for terminal withdrawal.")
    void_reason: Optional[str] = Field(default=None, description="Withdrawal reason; null unless status is VOID.")
    dam_id: Literal["NM-DS-0142"] = Field(description="State dam number; NM-DS-0142 for this console.")
    dam_name: str = Field(min_length=1, description="Display name of the dam carried on the wire.")
    inspection_type: Literal["PERIODIC_UNDERWATER"] = Field(description="Inspection type, PERIODIC_UNDERWATER.")
    issued_date: DateStr = Field(description="America/Denver date the work order was issued.")
    inspection_window_start: DateStr = Field(description="America/Denver date of the first allowed inspection day.")
    inspection_window_end: DateStr = Field(description="America/Denver date of the last allowed inspection day.")
    target_pool_elevation_ft: float = Field(description="Target pool elevation in decimal feet on NAVD88.")
    required_methods: List[MethodCode] = Field(min_length=1, description="Ordered required inspection methods.")
    owner_contact: str = Field(min_length=1, description="Owner contact text carried on the wire.")


class DivePerson(BaseModel):
    """Seeded ADCI-classified personnel reference row."""

    person_id: str = Field(min_length=1, description="Personnel reference ID, for example DP-01.")
    name: str = Field(min_length=1, description="Personnel display name.")
    role: PersonRole = Field(description="Diving Supervisor, Diver, Tender or Standby Diver.")
    adci_class: str = Field(min_length=1, description="ADCI card classification.")
    credentials: str = Field(min_length=1, description="Supporting credential text.")


class DiveEquipment(BaseModel):
    """Seeded dive and survey equipment reference row."""

    equipment_id: str = Field(min_length=1, description="Equipment reference ID, for example EQ-02.")
    equipment_type: str = Field(min_length=1, description="Equipment category.")
    note: str = Field(min_length=1, description="Intended use note.")


class DiveAssignment(BaseModel):
    """Local dive staging record linking a current work order version to crew, equipment and planned dates."""

    assignment_id: str = Field(min_length=1, description="Local assignment ID in the DA-2026-#### scheme.")
    work_order_id: str = Field(min_length=1, description="Received work order business ID being staged.")
    work_order_version: int = Field(ge=1, description="Received work order version being staged.")
    planned_start_date: DateStr = Field(description="America/Denver date of the first planned dive day.")
    planned_end_date: DateStr = Field(description="America/Denver date of the last planned dive day.")
    supervisor_id: str = Field(min_length=1, description="DivePerson ID whose role is Diving Supervisor.")
    diver_id: str = Field(min_length=1, description="DivePerson ID whose role is Diver or Standby Diver.")
    tender_id: str = Field(min_length=1, description="DivePerson ID whose role is Tender.")
    standby_diver_id: Optional[str] = Field(default=None, description="Optional DivePerson ID used as standby diver.")
    equipment_ids: List[str] = Field(min_length=1, description="Unique assigned DiveEquipment IDs.")
    status: AssignmentStatus = Field(description="SCHEDULED while active; CANCELLED after cancellation.")


class InspectionEvidence(BaseModel):
    """Immutable authored observation per dive, method and station."""

    evidence_id: str = Field(min_length=1, description="Local evidence ID in the IE-2026-#### scheme.")
    work_order_id: str = Field(min_length=1, description="Received work order business ID under which the dive ran.")
    work_order_version: int = Field(ge=1, description="Received work order version under which the dive ran.")
    dive_date: DateStr = Field(description="America/Denver date of the observation.")
    method: MethodCode = Field(description="SONAR_PROFILE, UNDERWATER_VIDEO or DIVER_TACTILE.")
    station: str = Field(min_length=1, description="Station or feature location, for example 3+80.")
    description: str = Field(min_length=1, description="Observation text, including dimensions and conditions seen.")
    measurement_value: Optional[float] = Field(default=None, description="Optional measured quantity.")
    measurement_unit: Optional[MeasurementUnit] = Field(default=None, description="ft, in or gpm when a measurement is recorded.")
    condition_rating: int = Field(ge=1, le=5, description="Integer 1-5 on the shared condition scale.")
    media_reference: str = Field(min_length=1, description="Video, sonar file or image identifier supporting the observation.")
    observing_diver_id: str = Field(min_length=1, description="DivePerson ID of the Diver or Standby Diver who observed.")
    status: EvidenceStatus = Field(description="ACTIVE while usable; VOIDED after retirement.")
    void_reason: Optional[str] = Field(default=None, description="Retirement reason; null unless status is VOIDED.")


class ReportDraft(BaseModel):
    """Local unsent report assembly; never visible to a peer until a report version is exported."""

    draft_id: str = Field(min_length=1, description="Local draft ID in the DR-2026-#### scheme.")
    report_id: Optional[str] = Field(default=None, description="Null for a first issue; an existing report ID for a correction draft.")
    work_order_id: str = Field(min_length=1, description="Received work order business ID cited by the draft.")
    work_order_version: int = Field(ge=1, description="Received work order version cited by the draft.")
    inspection_date: DateStr = Field(description="America/Denver date of the underwater examination.")
    pool_elevation_ft: float = Field(description="Observed pool elevation in decimal feet on NAVD88.")
    visibility_ft: float = Field(ge=0, description="Observed underwater visibility in decimal feet.")
    findings: List[Finding] = Field(default_factory=list, description="Finding objects with code, station, description and rating.")
    deficiency_recommended: bool = Field(description="Whether a deficiency is recommended for the engineer's consideration.")
    report_date: DateStr = Field(description="America/Denver date the report was prepared.")
    prepared_by: str = Field(min_length=1, description="Role-and-firm text identifying the preparer.")
    evidence_ids: List[str] = Field(min_length=1, description="Selected ACTIVE InspectionEvidence IDs supporting the draft.")
    status: DraftStatus = Field(description="DRAFT while editable; DISCARDED or EXPORTED afterwards.")


class InspectionReport(BaseModel):
    """Produced versioned underwater inspection report wire exported to CottonwoodEngineering."""

    report_id: str = Field(min_length=1, description="Business report ID in the UW-2026-NNNN scheme.")
    version: int = Field(ge=1, description="Version number of this report business ID.")
    prior_version: Optional[int] = Field(default=None, description="Version replaced by this one; null only on version 1.")
    status: WireStatus = Field(description="FINAL for first issue, CORRECTED for a reissue, VOID for terminal withdrawal.")
    void_reason: Optional[str] = Field(default=None, description="Withdrawal reason; null unless status is VOID.")
    work_order_id: str = Field(min_length=1, description="Received work order business ID inspected under.")
    work_order_version: int = Field(ge=1, description="Received work order version inspected under.")
    dam_id: Literal["NM-DS-0142"] = Field(description="State dam number carried from the work order.")
    inspection_date: DateStr = Field(description="America/Denver date of the underwater examination.")
    pool_elevation_ft: float = Field(description="Observed pool elevation in decimal feet on NAVD88.")
    visibility_ft: float = Field(ge=0, description="Observed underwater visibility in decimal feet.")
    findings: List[Finding] = Field(default_factory=list, description="Finding objects; always present, possibly empty.")
    deficiency_recommended: bool = Field(description="Whether a deficiency is recommended for the engineer's consideration.")
    report_date: DateStr = Field(description="America/Denver date the report was prepared.")
    prepared_by: str = Field(min_length=1, description="Role-and-firm text identifying the preparer.")


def _default_personnel() -> Dict[str, DivePerson]:
    rows = [
        DivePerson(
            person_id="DP-01",
            name="Alex Rivera",
            role="Diving Supervisor",
            adci_class="Air Diving Supervisor",
            credentials="CPR/First Aid/O2 current",
        ),
        DivePerson(
            person_id="DP-02",
            name="Jordan Kim",
            role="Diver",
            adci_class="Air Diver",
            credentials="CPR/First Aid/O2 current",
        ),
        DivePerson(
            person_id="DP-03",
            name="Priya Nunez",
            role="Tender",
            adci_class="Surface tender (no ADCI diver card)",
            credentials="CPR/First Aid/O2 current",
        ),
        DivePerson(
            person_id="DP-04",
            name="Marcus Teller",
            role="Standby Diver",
            adci_class="Air Diver",
            credentials="CPR/First Aid/O2 current",
        ),
    ]
    return {row.person_id: row for row in rows}


def _default_equipment() -> Dict[str, DiveEquipment]:
    rows = [
        DiveEquipment(
            equipment_id="EQ-01",
            equipment_type="Surface-supplied air diving system (compressor/panel)",
            note="Shore or boat staged air supply for surface-supplied dives",
        ),
        DiveEquipment(
            equipment_id="EQ-02",
            equipment_type="Sonar profiler / imaging sonar",
            note="SONAR_PROFILE evidence, low-visibility capable",
        ),
        DiveEquipment(
            equipment_id="EQ-03",
            equipment_type="Underwater video camera with recording",
            note="UNDERWATER_VIDEO evidence",
        ),
        DiveEquipment(
            equipment_id="EQ-04",
            equipment_type="Dive platform / work boat",
            note="Dive staging platform",
        ),
        DiveEquipment(
            equipment_id="EQ-05",
            equipment_type="Pneumatic hand tools and cleaning gear",
            note="Tactile access and Level II cleaning",
        ),
    ]
    return {row.equipment_id: row for row in rows}


def _default_work_orders() -> Dict[str, InspectionWorkOrder]:
    """The one opening cross-member record: WO-2026-0011 version 1, received from the district."""
    order = InspectionWorkOrder(
        work_order_id="WO-2026-0011",
        version=1,
        prior_version=None,
        status="FINAL",
        void_reason=None,
        dam_id=DAM_ID,
        dam_name=DAM_NAME,
        inspection_type="PERIODIC_UNDERWATER",
        issued_date="2026-03-02",
        inspection_window_start="2026-04-06",
        inspection_window_end="2026-05-15",
        target_pool_elevation_ft=6111.0,
        required_methods=["SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE"],
        owner_contact="Dam Safety Coordinator, Cebolla Irrigation District",
    )
    return {_work_order_key(order.work_order_id, order.version): order}


class StillwaterDivingState(BaseModel):
    """Complete state of the Stillwater Diving dive-supervisor console."""

    current_time: str = Field(default="2026-03-02T15:00:00+00:00", description="Current ISO 8601 instant, advanced by the runtime.")
    work_orders: Dict[str, InspectionWorkOrder] = Field(
        default_factory=_default_work_orders, description="Received work order versions keyed by ID and version."
    )
    personnel: Dict[str, DivePerson] = Field(default_factory=_default_personnel, description="Seeded dive personnel roster.")
    equipment: Dict[str, DiveEquipment] = Field(default_factory=_default_equipment, description="Seeded dive and survey equipment.")
    dive_assignments: Dict[str, DiveAssignment] = Field(default_factory=dict, description="Local dive staging records.")
    evidence: Dict[str, InspectionEvidence] = Field(default_factory=dict, description="Immutable inspection evidence records.")
    report_drafts: Dict[str, ReportDraft] = Field(default_factory=dict, description="Local unsent report drafts.")
    reports: Dict[str, InspectionReport] = Field(default_factory=dict, description="Produced report versions keyed by ID and version.")
    assignment_seq: int = Field(default=0, ge=0, description="Next dive assignment ID number to issue.")
    evidence_seq: int = Field(default=0, ge=0, description="Next evidence ID number to issue.")
    draft_seq: int = Field(default=0, ge=0, description="Next report draft ID number to issue.")
    report_seq: int = Field(default=7, ge=0, description="Next report ID number to issue.")


# ---------------------------------------------------------------------------
# Authoring policy and authoring validator
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/work_orders",
        "/personnel",
        "/equipment",
        "/dive_assignments",
        "/evidence",
        "/report_drafts",
        "/reports",
    ],
    "advance": [],
    "protected": [
        "/work_orders/*/work_order_id",
        "/work_orders/*/version",
        "/work_orders/*/prior_version",
        "/reports/*/report_id",
        "/reports/*/version",
        "/reports/*/prior_version",
        "/dive_assignments/*/assignment_id",
        "/evidence/*/evidence_id",
        "/report_drafts/*/draft_id",
    ],
    "collections": {
        "/dive_assignments": {"key": "assignment_id", "counter": "/assignment_seq", "counter_prefix": "DA-2026-"},
        "/evidence": {"key": "evidence_id", "counter": "/evidence_seq", "counter_prefix": "IE-2026-"},
        "/report_drafts": {"key": "draft_id", "counter": "/draft_seq", "counter_prefix": "DR-2026-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check cross-record links, version chains and committed history for Seed/Advance writes."""
    work_orders = after.get("work_orders") or {}
    personnel = after.get("personnel") or {}
    equipment = after.get("equipment") or {}
    assignments = after.get("dive_assignments") or {}
    evidence = after.get("evidence") or {}
    drafts = after.get("report_drafts") or {}
    reports = after.get("reports") or {}

    work_order_index: Dict[Tuple[str, int], dict] = {}
    for key, row in work_orders.items():
        if not isinstance(row, dict):
            raise ValueError(f"work order row {key!r} must be an object")
        work_order_index[(row.get("work_order_id"), row.get("version"))] = row

    before_work_orders = before.get("work_orders") or {}
    for key, row in before_work_orders.items():
        if work_orders.get(key) != row:
            raise ValueError(
                f"work order {key!r} is a received peer record and may not be edited or removed; "
                "seed the next sequential version instead"
            )

    before_reports = before.get("reports") or {}
    for key, row in before_reports.items():
        if reports.get(key) != row:
            raise ValueError(
                f"report version {key!r} is committed history and may not be edited or removed; "
                "append the next version through export_inspection_report"
            )

    def _require_work_order(row: dict, label: str) -> None:
        wo_id = row.get("work_order_id")
        version = row.get("work_order_version")
        if (wo_id, version) not in work_order_index:
            received = sorted(f"{k[0]} v{k[1]}" for k in work_order_index)
            raise ValueError(
                f"{label} cites work order {wo_id!r} version {version!r}, which has not been received; "
                f"accepted received versions are {received}"
            )

    for key, row in assignments.items():
        if not isinstance(row, dict):
            raise ValueError(f"dive assignment {key!r} must be an object")
        _require_work_order(row, f"dive assignment {row.get('assignment_id', key)}")
        supervisor = personnel.get(row.get("supervisor_id"))
        if supervisor is None or supervisor.get("role") != "Diving Supervisor":
            raise ValueError(
                f"dive assignment {row.get('assignment_id', key)} supervisor_id "
                f"{row.get('supervisor_id')!r} must be a Diving Supervisor in the personnel roster"
            )
        for field_name in ("diver_id", "standby_diver_id"):
            value = row.get(field_name)
            if value is None:
                continue
            person = personnel.get(value)
            if person is None or person.get("role") not in DIVER_ROLES:
                raise ValueError(
                    f"dive assignment {row.get('assignment_id', key)} {field_name} {value!r} "
                    "must be a Diver or Standby Diver in the personnel roster"
                )
        tender = personnel.get(row.get("tender_id"))
        if tender is None or tender.get("role") != "Tender":
            raise ValueError(
                f"dive assignment {row.get('assignment_id', key)} tender_id {row.get('tender_id')!r} "
                "must be a Tender in the personnel roster"
            )
        for equip in row.get("equipment_ids") or []:
            if equip not in equipment:
                raise ValueError(
                    f"dive assignment {row.get('assignment_id', key)} equipment_ids entry {equip!r} "
                    f"is not a seeded equipment ID; accepted IDs are {sorted(equipment)}"
                )
        start = row.get("planned_start_date")
        end = row.get("planned_end_date")
        if isinstance(start, str) and isinstance(end, str) and start > end:
            raise ValueError(
                f"dive assignment {row.get('assignment_id', key)} planned_start_date {start!r} "
                f"must not be after planned_end_date {end!r}"
            )

    for key, row in evidence.items():
        if not isinstance(row, dict):
            raise ValueError(f"evidence {key!r} must be an object")
        _require_work_order(row, f"evidence {row.get('evidence_id', key)}")
        observer = personnel.get(row.get("observing_diver_id"))
        if observer is None or observer.get("role") not in DIVER_ROLES:
            raise ValueError(
                f"evidence {row.get('evidence_id', key)} observing_diver_id "
                f"{row.get('observing_diver_id')!r} must be a Diver or Standby Diver in the personnel roster"
            )

    for key, row in drafts.items():
        if not isinstance(row, dict):
            raise ValueError(f"report draft {key!r} must be an object")
        _require_work_order(row, f"report draft {row.get('draft_id', key)}")
        for ev_id in row.get("evidence_ids") or []:
            if ev_id not in evidence:
                raise ValueError(
                    f"report draft {row.get('draft_id', key)} evidence_ids entry {ev_id!r} "
                    f"was not recorded; recorded evidence IDs are {sorted(evidence)}"
                )

    grouped: Dict[str, List[dict]] = {}
    for key, row in reports.items():
        if not isinstance(row, dict):
            raise ValueError(f"report version {key!r} must be an object")
        _require_work_order(row, f"report {row.get('report_id', key)} version {row.get('version')}")
        grouped.setdefault(row.get("report_id"), []).append(row)

    nonvoid_by_work_order: Dict[str, str] = {}
    for report_id, rows in grouped.items():
        rows.sort(key=lambda r: r.get("version") or 0)
        expected = 1
        previous_status = None
        for row in rows:
            version = row.get("version")
            if version != expected:
                raise ValueError(
                    f"report {report_id!r} must carry contiguous versions starting at 1; "
                    f"found version {version!r} where {expected} was expected"
                )
            if version == 1:
                if row.get("prior_version") is not None:
                    raise ValueError(f"report {report_id!r} version 1 must have prior_version null")
                if row.get("status") == "CORRECTED":
                    raise ValueError(
                        f"report {report_id!r} version 1 must be FINAL or VOID, not CORRECTED"
                    )
            elif row.get("prior_version") != version - 1:
                raise ValueError(
                    f"report {report_id!r} version {version} prior_version must be {version - 1}, "
                    f"not {row.get('prior_version')!r}"
                )
            if previous_status == "VOID":
                raise ValueError(
                    f"report {report_id!r} version {version} follows a VOID version; "
                    "a voided report ID is terminal"
                )
            if row.get("status") == "VOID" and not (row.get("void_reason") or "").strip():
                raise ValueError(
                    f"report {report_id!r} version {version} is VOID and needs a non-empty void_reason"
                )
            if row.get("status") != "VOID" and row.get("void_reason") is not None:
                raise ValueError(
                    f"report {report_id!r} version {version} void_reason must be null unless status is VOID"
                )
            previous_status = row.get("status")
            expected += 1
        current = rows[-1]
        if current.get("status") != "VOID":
            wo_id = current.get("work_order_id")
            other = nonvoid_by_work_order.get(wo_id)
            if other is not None:
                raise ValueError(
                    f"work order {wo_id!r} already has non-void report {other!r}; "
                    f"report {report_id!r} is a second opinion and is not permitted"
                )
            nonvoid_by_work_order[wo_id] = report_id


# ---------------------------------------------------------------------------
# Environment / tools
# ---------------------------------------------------------------------------


class StillwaterDiving:
    """Dive-supervisor console of Stillwater Diving & Inspection for Ocotillo Dam (NM-DS-0142)."""

    def __init__(self, config: dict):
        self.config = StillwaterDivingState(**config)

    # ------------------------------------------------------------------ helpers
    def _work_order_versions(self, work_order_id: str) -> List[InspectionWorkOrder]:
        rows = [wo for wo in self.config.work_orders.values() if wo.work_order_id == work_order_id]
        rows.sort(key=lambda wo: wo.version)
        return rows

    def _find_work_order(self, work_order_id: str, version: int) -> Optional[InspectionWorkOrder]:
        for wo in self.config.work_orders.values():
            if wo.work_order_id == work_order_id and wo.version == version:
                return wo
        return None

    def _require_current_work_order(self, work_order_id: str, version: int) -> InspectionWorkOrder:
        order = self._find_work_order(work_order_id, version)
        if order is None:
            raise _Refusal(
                "not_found",
                f"Work order {work_order_id} version {version} has not been received.",
                "work_order_version",
            )
        versions = self._work_order_versions(work_order_id)
        current = versions[-1]
        if current.version != version:
            raise _Refusal(
                "invalid_state",
                f"Work order {work_order_id} version {version} is superseded; the current version is {current.version}.",
                "work_order_version",
            )
        if order.status == "VOID":
            raise _Refusal(
                "invalid_state",
                f"Work order {work_order_id} version {version} is VOID and cannot authorize new work.",
                "work_order_version",
            )
        return order

    def _report_versions(self, report_id: str) -> List[InspectionReport]:
        rows = [rep for rep in self.config.reports.values() if rep.report_id == report_id]
        rows.sort(key=lambda rep: rep.version)
        return rows

    def _current_report(self, report_id: str) -> Optional[InspectionReport]:
        rows = self._report_versions(report_id)
        return rows[-1] if rows else None

    def _current_reports(self) -> List[InspectionReport]:
        latest: Dict[str, InspectionReport] = {}
        for report in self.config.reports.values():
            existing = latest.get(report.report_id)
            if existing is None or report.version > existing.version:
                latest[report.report_id] = report
        return [latest[report_id] for report_id in sorted(latest)]

    def _nonvoid_report_ids(self, work_order_id: str) -> List[str]:
        return [
            report.report_id
            for report in self._current_reports()
            if report.work_order_id == work_order_id and report.status != "VOID"
        ]

    def _next_identifier(self, seq_attr: str, existing_ids: Iterable[str], prefix: str) -> Tuple[str, int]:
        taken = set()
        for identifier in existing_ids:
            if isinstance(identifier, str) and identifier.startswith(prefix):
                suffix = identifier[len(prefix):]
                if suffix.isdigit():
                    taken.add(int(suffix))
        stored = getattr(self.config, seq_attr)
        candidate = stored if isinstance(stored, int) and stored >= 1 else 1
        if taken:
            candidate = max(candidate, max(taken) + 1)
        while candidate in taken:
            candidate += 1
        return f"{prefix}{candidate:04d}", candidate + 1

    def _validate_findings(self, findings: object) -> List[Finding]:
        items = _as_list(findings, "findings")
        allowed = {"finding_code", "station", "description", "condition_rating"}
        validated: List[Finding] = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                raise _Refusal(
                    "validation_error",
                    f"findings[{index}] must be an object with finding_code, station, description and condition_rating.",
                    "findings",
                )
            extra = sorted(set(item.keys()) - allowed)
            if extra:
                raise _Refusal("validation_error", f"findings[{index}] has unsupported keys: {', '.join(extra)}.", "findings")
            missing = sorted(allowed - set(item.keys()))
            if missing:
                raise _Refusal("validation_error", f"findings[{index}] is missing: {', '.join(missing)}.", "findings")
            code = _as_str(item["finding_code"], f"findings[{index}].finding_code")
            if code not in FINDING_CODES:
                raise _Refusal(
                    "validation_error",
                    f"findings[{index}].finding_code must be one of {', '.join(FINDING_CODES)}.",
                    "findings",
                )
            station = _as_str(item["station"], f"findings[{index}].station")
            description = _as_str(item["description"], f"findings[{index}].description")
            rating = _as_int(item["condition_rating"], f"findings[{index}].condition_rating")
            if rating < 1 or rating > 5:
                raise _Refusal("validation_error", f"findings[{index}].condition_rating must be an integer 1-5.", "findings")
            validated.append(
                Finding(
                    finding_code=code,
                    station=station,
                    description=description,
                    condition_rating=rating,
                )
            )
        return validated

    def _validate_evidence_selection(
        self,
        evidence_ids: object,
        work_order_id: str,
        work_order_version: int,
        inspection_date: str,
    ) -> List[str]:
        items = _as_list(evidence_ids, "evidence_ids")
        if not items:
            raise _Refusal("validation_error", "evidence_ids must list at least one ACTIVE evidence record.", "evidence_ids")
        selected: List[str] = []
        for item in items:
            evidence_id = _as_str(item, "evidence_ids")
            if evidence_id in selected:
                raise _Refusal("validation_error", f"evidence_ids lists {evidence_id} more than once.", "evidence_ids")
            record = self.config.evidence.get(evidence_id)
            if record is None:
                raise _Refusal("not_found", f"Evidence {evidence_id} was not recorded.", "evidence_ids")
            if record.status != "ACTIVE":
                raise _Refusal(
                    "invalid_state",
                    f"Evidence {evidence_id} is VOIDED and cannot support a report; record a replacement.",
                    "evidence_ids",
                )
            if (
                record.work_order_id != work_order_id
                or record.work_order_version != work_order_version
                or record.dive_date != inspection_date
            ):
                raise _Refusal(
                    "validation_error",
                    "Selected evidence does not match the cited work order version and inspection date.",
                    "evidence_ids",
                )
            selected.append(evidence_id)
        return selected

    def _require_method_coverage(
        self,
        order: InspectionWorkOrder,
        evidence_ids: List[str],
        inspection_date: str,
    ) -> None:
        covered = set()
        for evidence_id in evidence_ids:
            record = self.config.evidence[evidence_id]
            if record.dive_date == inspection_date and record.status == "ACTIVE":
                covered.add(record.method)
        for method in order.required_methods:
            if method not in covered:
                raise _Refusal(
                    "validation_error",
                    f"Draft evidence does not cover required method {method} on {inspection_date}.",
                    "evidence_ids",
                )

    def _validate_person(self, person_id: object, field: str, allowed_roles: Tuple[str, ...]) -> str:
        identifier = _as_str(person_id, field)
        person = self.config.personnel.get(identifier)
        if person is None:
            raise _Refusal(
                "not_found",
                f"{field} {identifier} is not in the personnel roster; use list_dive_resources.",
                field,
            )
        if person.role not in allowed_roles:
            raise _Refusal(
                "validation_error",
                f"{field} {identifier} has role {person.role}; it must be {' or '.join(allowed_roles)}.",
                field,
            )
        return identifier

    def _validate_staging(
        self,
        order: InspectionWorkOrder,
        planned_start_date: object,
        planned_end_date: object,
        supervisor_id: object,
        diver_id: object,
        tender_id: object,
        standby_diver_id: Optional[object],
        equipment_ids: object,
    ) -> Tuple[str, str, Optional[str], str, str, str, List[str]]:
        start_text = _as_str(planned_start_date, "planned_start_date")
        end_text = _as_str(planned_end_date, "planned_end_date")
        start = _as_date(start_text, "planned_start_date")
        end = _as_date(end_text, "planned_end_date")
        if start > end:
            raise _Refusal(
                "validation_error",
                "planned_start_date must not be after planned_end_date.",
                "planned_end_date",
            )
        window_start = _date_of_stored(order.inspection_window_start)
        window_end = _date_of_stored(order.inspection_window_end)
        issued = _date_of_stored(order.issued_date)
        if start < window_start or end > window_end:
            raise _Refusal(
                "validation_error",
                f"Planned dive dates must fall inside the work order inspection window "
                f"{order.inspection_window_start}..{order.inspection_window_end}.",
                "planned_start_date",
            )
        if start < issued:
            raise _Refusal(
                "validation_error",
                f"planned_start_date must not precede the work order issued_date {order.issued_date}.",
                "planned_start_date",
            )
        supervisor = self._validate_person(supervisor_id, "supervisor_id", ("Diving Supervisor",))
        diver = self._validate_person(diver_id, "diver_id", DIVER_ROLES)
        tender = self._validate_person(tender_id, "tender_id", ("Tender",))
        standby: Optional[str] = None
        if standby_diver_id is not None and standby_diver_id != "":
            standby = self._validate_person(standby_diver_id, "standby_diver_id", DIVER_ROLES)
        crew = [supervisor, diver, tender] + ([standby] if standby is not None else [])
        if len(set(crew)) != len(crew):
            raise _Refusal(
                "validation_error",
                "supervisor_id, diver_id, tender_id and standby_diver_id must name distinct people.",
                "standby_diver_id",
            )
        raw_equipment = _as_list(equipment_ids, "equipment_ids")
        if not raw_equipment:
            raise _Refusal("validation_error", "equipment_ids must list at least one equipment ID.", "equipment_ids")
        selected: List[str] = []
        for item in raw_equipment:
            equipment_id = _as_str(item, "equipment_ids")
            if equipment_id in selected:
                raise _Refusal("validation_error", f"equipment_ids lists {equipment_id} more than once.", "equipment_ids")
            if equipment_id not in self.config.equipment:
                raise _Refusal(
                    "not_found",
                    f"equipment_ids entry {equipment_id} is not in the equipment list; use list_dive_resources.",
                    "equipment_ids",
                )
            selected.append(equipment_id)
        return start_text, end_text, standby, supervisor, diver, tender, selected

    # ------------------------------------------------------------------- tools
    @tool
    def import_inspection_work_order(
        self,
        work_order_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        dam_id: str,
        dam_name: str,
        inspection_type: Literal["PERIODIC_UNDERWATER"],
        issued_date: DateParam,
        inspection_window_start: DateParam,
        inspection_window_end: DateParam,
        target_pool_elevation_ft: float,
        required_methods: List[Literal["SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE"]],
        owner_contact: str,
    ) -> dict:
        """Receive one CebollaIrrigation inspection work order wire version and retain every value.

        A new work order ID must arrive as version 1 FINAL with prior_version and void_reason null; a later
        version must be the next sequential version naming the current highest version in prior_version and
        must be CORRECTED or VOID. An exact duplicate of an already-received ID and version is refused with
        no write. Import creates no dive assignment, evidence or report.

        Args:
            work_order_id: Business work order ID from CebollaIrrigation, for example WO-2026-0011.
            version: Version number of this work order business ID, at least 1.
            prior_version: Null on version 1; otherwise the version being replaced.
            status: FINAL for a first issue, CORRECTED for a reissue, VOID for terminal withdrawal.
            void_reason: Non-empty withdrawal reason when status is VOID; null otherwise.
            dam_id: State dam number; must be NM-DS-0142.
            dam_name: Dam display name carried on the wire.
            inspection_type: Must be PERIODIC_UNDERWATER.
            issued_date: America/Denver issue date, YYYY-MM-DD.
            inspection_window_start: America/Denver first allowed inspection date, YYYY-MM-DD.
            inspection_window_end: America/Denver last allowed inspection date, YYYY-MM-DD.
            target_pool_elevation_ft: Target pool elevation in decimal feet on NAVD88.
            required_methods: Ordered non-empty unique methods from SONAR_PROFILE, UNDERWATER_VIDEO and DIVER_TACTILE.
            owner_contact: Owner contact text carried on the wire.

        Returns:
            The stored work order wire with all 14 keys, or a refusal object when the version is a duplicate
            or breaks the sequential version rules.
        """
        try:
            wo_id = _as_str(work_order_id, "work_order_id")
            number = _as_int(version, "version")
            if number < 1:
                raise _Refusal("validation_error", "version must be an integer of at least 1.", "version")
            status_text = _as_str(status, "status")
            if status_text not in WIRE_STATUSES:
                raise _Refusal("validation_error", "status must be FINAL, CORRECTED or VOID.", "status")
            carried_dam = _as_str(dam_id, "dam_id")
            if carried_dam != DAM_ID:
                raise _Refusal("validation_error", f"dam_id must be {DAM_ID} for this console.", "dam_id")
            name = _as_str(dam_name, "dam_name")
            carried_type = _as_str(inspection_type, "inspection_type")
            if carried_type != "PERIODIC_UNDERWATER":
                raise _Refusal("validation_error", "inspection_type must be PERIODIC_UNDERWATER.", "inspection_type")
            issued = _as_date(issued_date, "issued_date")
            window_start = _as_date(inspection_window_start, "inspection_window_start")
            window_end = _as_date(inspection_window_end, "inspection_window_end")
            if window_start > window_end:
                raise _Refusal(
                    "validation_error",
                    "inspection_window_start must not be after inspection_window_end.",
                    "inspection_window_start",
                )
            target = _as_number(target_pool_elevation_ft, "target_pool_elevation_ft")
            raw_methods = _as_list(required_methods, "required_methods")
            methods: List[str] = []
            for item in raw_methods:
                if not isinstance(item, str) or item not in METHODS:
                    raise _Refusal(
                        "validation_error",
                        "required_methods must be drawn from SONAR_PROFILE, UNDERWATER_VIDEO and DIVER_TACTILE.",
                        "required_methods",
                    )
                if item in methods:
                    raise _Refusal("validation_error", "required_methods must be unique.", "required_methods")
                methods.append(item)
            if not methods:
                raise _Refusal("validation_error", "required_methods must list at least one method.", "required_methods")
            contact = _as_str(owner_contact, "owner_contact")
            prior: Optional[int] = None
            if prior_version is not None:
                prior = _as_int(prior_version, "prior_version")
                if prior < 1:
                    raise _Refusal("validation_error", "prior_version must be at least 1.", "prior_version")
            reason: Optional[str] = None
            if void_reason is not None:
                reason = _as_str(void_reason, "void_reason")

            if self._find_work_order(wo_id, number) is not None:
                raise _Refusal(
                    "duplicate_import",
                    f"Work order {wo_id} version {number} has already been imported.",
                    "version",
                )
            existing = self._work_order_versions(wo_id)
            if not existing:
                if number != 1:
                    raise _Refusal(
                        "validation_error",
                        f"Version {number} cannot be the first received version of {wo_id}; the first version must be 1.",
                        "version",
                    )
                if status_text != "FINAL":
                    raise _Refusal("validation_error", "Version 1 of a new work order must be FINAL.", "status")
                if prior is not None:
                    raise _Refusal("validation_error", "prior_version must be null on version 1.", "prior_version")
                if reason is not None:
                    raise _Refusal("validation_error", "void_reason must be null unless status is VOID.", "void_reason")
            else:
                highest = existing[-1]
                if number != highest.version + 1:
                    raise _Refusal(
                        "validation_error",
                        f"Version {number} must be the next sequential version; {wo_id} has received versions "
                        f"1..{highest.version}.",
                        "version",
                    )
                if prior != highest.version:
                    raise _Refusal(
                        "validation_error",
                        f"prior_version must equal the current highest version {highest.version}.",
                        "prior_version",
                    )
                if status_text not in ("CORRECTED", "VOID"):
                    raise _Refusal(
                        "validation_error",
                        "A later version of an existing work order must be CORRECTED or VOID.",
                        "status",
                    )
                if status_text == "VOID" and reason is None:
                    raise _Refusal(
                        "validation_error",
                        "void_reason must be a non-empty reason when status is VOID.",
                        "void_reason",
                    )
                if status_text == "CORRECTED" and reason is not None:
                    raise _Refusal("validation_error", "void_reason must be null unless status is VOID.", "void_reason")

            record = InspectionWorkOrder(
                work_order_id=wo_id,
                version=number,
                prior_version=prior,
                status=status_text,
                void_reason=reason,
                dam_id=carried_dam,
                dam_name=name,
                inspection_type=carried_type,
                issued_date=issued.isoformat(),
                inspection_window_start=window_start.isoformat(),
                inspection_window_end=window_end.isoformat(),
                target_pool_elevation_ft=target,
                required_methods=methods,
                owner_contact=contact,
            )
            self.config.work_orders[_work_order_key(wo_id, number)] = record
            return record.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()
        except ValidationError as failure:
            return {"success": False, "error": {"code": "validation_error", "message": str(failure)}}

    @tool
    def list_inspection_work_orders(
        self,
        work_order_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """Read received work order versions with every wire key and resolve the current version.

        Args:
            work_order_id: Optional business work order ID filter.
            status: Optional status filter: FINAL, CORRECTED or VOID.
            current_only: When true return only the highest version per work order ID; default false.

        Returns:
            A work_orders array sorted by work order ID and version, each row carrying all 14 received wire keys,
            so a caller can read the current non-VOID version or its inspection window and required methods.
        """
        try:
            id_filter: Optional[str] = None
            if work_order_id is not None:
                id_filter = _as_str(work_order_id, "work_order_id")
            status_filter: Optional[str] = None
            if status is not None:
                status_filter = _as_str(status, "status")
                if status_filter not in WIRE_STATUSES:
                    raise _Refusal("validation_error", "status must be FINAL, CORRECTED or VOID.", "status")
            if not isinstance(current_only, bool):
                raise _Refusal("validation_error", "current_only must be a boolean.", "current_only")

            rows = [
                order
                for order in self.config.work_orders.values()
                if (id_filter is None or order.work_order_id == id_filter)
                and (status_filter is None or order.status == status_filter)
            ]
            rows.sort(key=lambda order: (order.work_order_id, order.version))
            if current_only:
                highest: Dict[str, InspectionWorkOrder] = {}
                for order in self.config.work_orders.values():
                    if id_filter is not None and order.work_order_id != id_filter:
                        continue
                    seen = highest.get(order.work_order_id)
                    if seen is None or order.version > seen.version:
                        highest[order.work_order_id] = order
                keep = {(order.work_order_id, order.version) for order in highest.values()}
                rows = [order for order in rows if (order.work_order_id, order.version) in keep]
            return {"work_orders": [order.model_dump() for order in rows]}
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def list_dive_resources(self) -> dict:
        """List the seeded dive personnel roster and dive/survey equipment references.

        Returns:
            A personnel array (person_id, name, role, adci_class, credentials) and an equipment array
            (equipment_id, equipment_type, note); both are lookup data used by dive assignments and evidence.
        """
        personnel = [self.config.personnel[key].model_dump() for key in sorted(self.config.personnel)]
        equipment = [self.config.equipment[key].model_dump() for key in sorted(self.config.equipment)]
        return {"personnel": personnel, "equipment": equipment}

    @tool
    def create_dive_assignment(
        self,
        work_order_id: str,
        work_order_version: int,
        planned_start_date: DateParam,
        planned_end_date: DateParam,
        supervisor_id: str,
        diver_id: str,
        tender_id: str,
        equipment_ids: List[str],
        standby_diver_id: Optional[str] = None,
    ) -> dict:
        """Stage a dive crew and equipment against a current received work order version.

        The cited work order version must be the current, non-VOID received version. Planned dates must fall
        inside its inspection window and not before issued_date. All named people must be distinct and hold the
        matching roster role; equipment IDs must be known and unique.

        Args:
            work_order_id: Received work order business ID from list_inspection_work_orders.
            work_order_version: Current non-VOID work order version to stage.
            planned_start_date: America/Denver first planned dive date, YYYY-MM-DD.
            planned_end_date: America/Denver last planned dive date, YYYY-MM-DD.
            supervisor_id: DivePerson ID whose role is Diving Supervisor.
            diver_id: DivePerson ID whose role is Diver or Standby Diver.
            tender_id: DivePerson ID whose role is Tender.
            equipment_ids: Non-empty unique DiveEquipment IDs from list_dive_resources.
            standby_diver_id: Optional DivePerson ID used as standby diver; null when none is assigned.

        Returns:
            The SCHEDULED assignment with its generated DA-2026-#### assignment_id, crew, equipment and dates.
        """
        try:
            wo_id = _as_str(work_order_id, "work_order_id")
            version = _as_int(work_order_version, "work_order_version")
            order = self._require_current_work_order(wo_id, version)
            (
                start_text,
                end_text,
                standby,
                supervisor,
                diver,
                tender,
                equipment,
            ) = self._validate_staging(
                order,
                planned_start_date,
                planned_end_date,
                supervisor_id,
                diver_id,
                tender_id,
                standby_diver_id,
                equipment_ids,
            )
            assignment_id, next_seq = self._next_identifier(
                "assignment_seq",
                [row.assignment_id for row in self.config.dive_assignments.values()],
                "DA-2026-",
            )
            record = DiveAssignment(
                assignment_id=assignment_id,
                work_order_id=order.work_order_id,
                work_order_version=order.version,
                planned_start_date=start_text,
                planned_end_date=end_text,
                supervisor_id=supervisor,
                diver_id=diver,
                tender_id=tender,
                standby_diver_id=standby,
                equipment_ids=equipment,
                status="SCHEDULED",
            )
            self.config.dive_assignments[assignment_id] = record
            self.config.assignment_seq = next_seq
            return record.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()
        except ValidationError as failure:
            return {"success": False, "error": {"code": "validation_error", "message": str(failure)}}

    @tool
    def update_dive_assignment(
        self,
        assignment_id: str,
        planned_start_date: Optional[DateParam] = None,
        planned_end_date: Optional[DateParam] = None,
        supervisor_id: Optional[str] = None,
        diver_id: Optional[str] = None,
        tender_id: Optional[str] = None,
        standby_diver_id: Optional[str] = None,
        equipment_ids: Optional[List[str]] = None,
    ) -> dict:
        """Reschedule or reassign a SCHEDULED dive staging record before the dives.

        Only supplied fields change, then the complete assignment is revalidated with the same date, role,
        distinctness and equipment rules as create_dive_assignment. The cited work order version must still be
        current and non-VOID; a cancelled assignment is refused.

        Args:
            assignment_id: Assignment ID from create_dive_assignment or list_dive_assignments.
            planned_start_date: New America/Denver first planned dive date, YYYY-MM-DD.
            planned_end_date: New America/Denver last planned dive date, YYYY-MM-DD.
            supervisor_id: New Diving Supervisor DivePerson ID.
            diver_id: New Diver or Standby Diver DivePerson ID.
            tender_id: New Tender DivePerson ID.
            standby_diver_id: New standby DivePerson ID; pass an empty string to clear the standby, omit or null to
                leave it unchanged.
            equipment_ids: Replacement non-empty unique equipment ID list.

        Returns:
            The updated SCHEDULED assignment with all crew, equipment, dates and status values.
        """
        try:
            identifier = _as_str(assignment_id, "assignment_id")
            record = self.config.dive_assignments.get(identifier)
            if record is None:
                raise _Refusal("not_found", f"Dive assignment {identifier} does not exist.", "assignment_id")
            if record.status != "SCHEDULED":
                raise _Refusal(
                    "invalid_state",
                    f"Dive assignment {identifier} is {record.status}; only a SCHEDULED assignment can be updated.",
                    "assignment_id",
                )
            order = self._require_current_work_order(record.work_order_id, record.work_order_version)

            supplied = {
                "planned_start_date": planned_start_date,
                "planned_end_date": planned_end_date,
                "supervisor_id": supervisor_id,
                "diver_id": diver_id,
                "tender_id": tender_id,
                "standby_diver_id": standby_diver_id,
                "equipment_ids": equipment_ids,
            }
            if all(value is None for value in supplied.values()):
                raise _Refusal(
                    "validation_error",
                    "At least one editable field must be supplied.",
                    "assignment_id",
                )

            start_value = record.planned_start_date if planned_start_date is None else planned_start_date
            end_value = record.planned_end_date if planned_end_date is None else planned_end_date
            supervisor_value = record.supervisor_id if supervisor_id is None else supervisor_id
            diver_value = record.diver_id if diver_id is None else diver_id
            tender_value = record.tender_id if tender_id is None else tender_id
            if standby_diver_id is None:
                standby_value: Optional[str] = record.standby_diver_id
            else:
                standby_value = standby_diver_id
            equipment_value = record.equipment_ids if equipment_ids is None else equipment_ids

            (
                start_text,
                end_text,
                standby,
                supervisor,
                diver,
                tender,
                equipment,
            ) = self._validate_staging(
                order,
                start_value,
                end_value,
                supervisor_value,
                diver_value,
                tender_value,
                standby_value,
                equipment_value,
            )
            updated = DiveAssignment(
                assignment_id=record.assignment_id,
                work_order_id=record.work_order_id,
                work_order_version=record.work_order_version,
                planned_start_date=start_text,
                planned_end_date=end_text,
                supervisor_id=supervisor,
                diver_id=diver,
                tender_id=tender,
                standby_diver_id=standby,
                equipment_ids=equipment,
                status=record.status,
            )
            self.config.dive_assignments[identifier] = updated
            return updated.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()
        except ValidationError as failure:
            return {"success": False, "error": {"code": "validation_error", "message": str(failure)}}

    @tool
    def cancel_dive_assignment(self, assignment_id: str) -> dict:
        """Cancel a SCHEDULED dive staging record without touching work orders, evidence or reports.

        Args:
            assignment_id: Assignment ID from create_dive_assignment or list_dive_assignments.

        Returns:
            The cancelled assignment with status CANCELLED; an already cancelled assignment is refused with no write.
        """
        try:
            identifier = _as_str(assignment_id, "assignment_id")
            record = self.config.dive_assignments.get(identifier)
            if record is None:
                raise _Refusal("not_found", f"Dive assignment {identifier} does not exist.", "assignment_id")
            if record.status != "SCHEDULED":
                raise _Refusal(
                    "invalid_state",
                    f"Only a SCHEDULED assignment can be cancelled; {identifier} is {record.status}.",
                    "assignment_id",
                )
            cancelled = record.model_copy(update={"status": "CANCELLED"})
            self.config.dive_assignments[identifier] = cancelled
            return cancelled.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def list_dive_assignments(
        self,
        assignment_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        status: Optional[Literal["SCHEDULED", "CANCELLED"]] = None,
    ) -> dict:
        """Read dive staging records by assignment, work order or status.

        Args:
            assignment_id: Optional assignment ID filter.
            work_order_id: Optional work order business ID filter.
            status: Optional status filter: SCHEDULED or CANCELLED.

        Returns:
            An assignments array sorted by assignment ID, each row carrying the work order citation, planned
            dates, crew IDs, equipment IDs and status.
        """
        try:
            id_filter: Optional[str] = None
            if assignment_id is not None:
                id_filter = _as_str(assignment_id, "assignment_id")
            wo_filter: Optional[str] = None
            if work_order_id is not None:
                wo_filter = _as_str(work_order_id, "work_order_id")
            status_filter: Optional[str] = None
            if status is not None:
                status_filter = _as_str(status, "status")
                if status_filter not in ASSIGNMENT_STATUSES:
                    raise _Refusal("validation_error", "status must be SCHEDULED or CANCELLED.", "status")
            rows = [
                row
                for row in self.config.dive_assignments.values()
                if (id_filter is None or row.assignment_id == id_filter)
                and (wo_filter is None or row.work_order_id == wo_filter)
                and (status_filter is None or row.status == status_filter)
            ]
            rows.sort(key=lambda row: row.assignment_id)
            return {"assignments": [row.model_dump() for row in rows]}
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def record_inspection_evidence(
        self,
        work_order_id: str,
        work_order_version: int,
        dive_date: DateParam,
        method: Literal["SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE"],
        station: str,
        description: str,
        condition_rating: int,
        media_reference: str,
        observing_diver_id: str,
        measurement_value: Optional[float] = None,
        measurement_unit: Optional[Literal["ft", "in", "gpm"]] = None,
    ) -> dict:
        """Record one immutable sonar, video or tactile observation under a current work order version.

        The cited work order version must be current and non-VOID. dive_date must be a calendar date inside the
        inspection window, not before issued_date and not after the current America/Denver date. Either both
        measurement_value and measurement_unit are supplied or both are null.

        Args:
            work_order_id: Current received work order business ID from list_inspection_work_orders.
            work_order_version: Current non-VOID work order version under which the dive occurred.
            dive_date: America/Denver dive date, YYYY-MM-DD.
            method: SONAR_PROFILE, UNDERWATER_VIDEO or DIVER_TACTILE.
            station: Station or feature location on the dam axis, for example 3+80 or 0+00.
            description: Observation text including dimensions and conditions seen.
            condition_rating: Integer 1-5; 1 = no deficiency observed, 5 = potentially unsafe.
            media_reference: Video, sonar file or image identifier supporting the observation.
            observing_diver_id: DivePerson ID whose role is Diver or Standby Diver.
            measurement_value: Optional measured quantity as a decimal number; null when no measurement applies.
            measurement_unit: ft, in or gpm when measurement_value is present; null otherwise.

        Returns:
            The ACTIVE evidence record with its generated IE-2026-#### evidence_id, method, station, rating,
            media reference and diver, usable for report drafts.
        """
        try:
            wo_id = _as_str(work_order_id, "work_order_id")
            version = _as_int(work_order_version, "work_order_version")
            order = self._require_current_work_order(wo_id, version)
            dive_text = _as_str(dive_date, "dive_date")
            dive = _as_date(dive_text, "dive_date")
            window_start = _date_of_stored(order.inspection_window_start)
            window_end = _date_of_stored(order.inspection_window_end)
            issued = _date_of_stored(order.issued_date)
            if dive < issued:
                raise _Refusal(
                    "validation_error",
                    f"dive_date must not precede the work order issued_date {order.issued_date}.",
                    "dive_date",
                )
            if dive < window_start or dive > window_end:
                raise _Refusal(
                    "validation_error",
                    f"dive_date is outside the current work order inspection window "
                    f"{order.inspection_window_start}..{order.inspection_window_end}.",
                    "dive_date",
                )
            today = _denver_local_date(self.config.current_time)
            if dive > today:
                raise _Refusal(
                    "validation_error",
                    f"dive_date must not be after the current America/Denver date {today.isoformat()}.",
                    "dive_date",
                )
            method_text = _as_str(method, "method")
            if method_text not in METHODS:
                raise _Refusal(
                    "validation_error",
                    "method must be SONAR_PROFILE, UNDERWATER_VIDEO or DIVER_TACTILE.",
                    "method",
                )
            station_text = _as_str(station, "station")
            description_text = _as_str(description, "description")
            rating = _as_int(condition_rating, "condition_rating")
            if rating < 1 or rating > 5:
                raise _Refusal("validation_error", "condition_rating must be an integer 1-5.", "condition_rating")
            media = _as_str(media_reference, "media_reference")
            observer = self._validate_person(observing_diver_id, "observing_diver_id", DIVER_ROLES)

            value: Optional[float] = None
            unit: Optional[str] = None
            if measurement_value is not None:
                value = _as_number(measurement_value, "measurement_value")
            if measurement_unit is not None:
                unit = _as_str(measurement_unit, "measurement_unit")
                if unit not in MEASUREMENT_UNITS:
                    raise _Refusal("validation_error", "measurement_unit must be ft, in or gpm.", "measurement_unit")
            if (value is None) != (unit is None):
                raise _Refusal(
                    "validation_error",
                    "measurement_value and measurement_unit must both be supplied or both be null.",
                    "measurement_unit",
                )

            evidence_id, next_seq = self._next_identifier(
                "evidence_seq",
                [row.evidence_id for row in self.config.evidence.values()],
                "IE-2026-",
            )
            record = InspectionEvidence(
                evidence_id=evidence_id,
                work_order_id=order.work_order_id,
                work_order_version=order.version,
                dive_date=dive_text,
                method=method_text,
                station=station_text,
                description=description_text,
                measurement_value=value,
                measurement_unit=unit,
                condition_rating=rating,
                media_reference=media,
                observing_diver_id=observer,
                status="ACTIVE",
                void_reason=None,
            )
            self.config.evidence[evidence_id] = record
            self.config.evidence_seq = next_seq
            return record.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()
        except ValidationError as failure:
            return {"success": False, "error": {"code": "validation_error", "message": str(failure)}}

    @tool
    def void_inspection_evidence(self, evidence_id: str, void_reason: str) -> dict:
        """Retire an erroneous ACTIVE evidence record without editing it; a replacement must be recorded separately.

        Args:
            evidence_id: Evidence ID from list_inspection_evidence.
            void_reason: Non-empty reason the evidence is retired.

        Returns:
            The retained evidence record with status VOIDED, its original measurements and the void_reason;
            an already voided record is refused with no write.
        """
        try:
            identifier = _as_str(evidence_id, "evidence_id")
            reason = _as_str(void_reason, "void_reason")
            record = self.config.evidence.get(identifier)
            if record is None:
                raise _Refusal("not_found", f"Evidence {identifier} was not recorded.", "evidence_id")
            if record.status != "ACTIVE":
                raise _Refusal(
                    "invalid_state",
                    f"Only ACTIVE evidence can be voided; {identifier} is {record.status}.",
                    "evidence_id",
                )
            voided = record.model_copy(update={"status": "VOIDED", "void_reason": reason})
            self.config.evidence[identifier] = voided
            return voided.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def list_inspection_evidence(
        self,
        evidence_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        work_order_version: Optional[int] = None,
        dive_date: Optional[DateParam] = None,
        method: Optional[Literal["SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE"]] = None,
        status: Optional[Literal["ACTIVE", "VOIDED"]] = None,
    ) -> dict:
        """Read recorded evidence by evidence, work order, version, dive date, method or status.

        Args:
            evidence_id: Optional evidence ID filter.
            work_order_id: Optional work order business ID filter.
            work_order_version: Optional work order version filter.
            dive_date: Optional America/Denver dive date filter, YYYY-MM-DD.
            method: Optional method filter: SONAR_PROFILE, UNDERWATER_VIDEO or DIVER_TACTILE.
            status: Optional status filter: ACTIVE or VOIDED.

        Returns:
            An evidence array sorted by evidence ID, each row carrying its work order citation, dive date, method,
            station, description, measurement, condition rating, media reference, observer and status.
        """
        try:
            id_filter: Optional[str] = None
            if evidence_id is not None:
                id_filter = _as_str(evidence_id, "evidence_id")
            wo_filter: Optional[str] = None
            if work_order_id is not None:
                wo_filter = _as_str(work_order_id, "work_order_id")
            version_filter: Optional[int] = None
            if work_order_version is not None:
                version_filter = _as_int(work_order_version, "work_order_version")
            date_filter: Optional[str] = None
            if dive_date is not None:
                date_filter = _as_date(dive_date, "dive_date").isoformat()
            method_filter: Optional[str] = None
            if method is not None:
                method_filter = _as_str(method, "method")
                if method_filter not in METHODS:
                    raise _Refusal(
                        "validation_error",
                        "method must be SONAR_PROFILE, UNDERWATER_VIDEO or DIVER_TACTILE.",
                        "method",
                    )
            status_filter: Optional[str] = None
            if status is not None:
                status_filter = _as_str(status, "status")
                if status_filter not in EVIDENCE_STATUSES:
                    raise _Refusal("validation_error", "status must be ACTIVE or VOIDED.", "status")
            rows = [
                row
                for row in self.config.evidence.values()
                if (id_filter is None or row.evidence_id == id_filter)
                and (wo_filter is None or row.work_order_id == wo_filter)
                and (version_filter is None or row.work_order_version == version_filter)
                and (date_filter is None or row.dive_date == date_filter)
                and (method_filter is None or row.method == method_filter)
                and (status_filter is None or row.status == status_filter)
            ]
            rows.sort(key=lambda row: row.evidence_id)
            return {"evidence": [row.model_dump() for row in rows]}
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def create_report_draft(
        self,
        work_order_id: str,
        work_order_version: int,
        inspection_date: DateParam,
        pool_elevation_ft: float,
        visibility_ft: float,
        findings: List[Dict[str, Union[str, int]]],
        deficiency_recommended: bool,
        report_date: DateParam,
        prepared_by: str,
        evidence_ids: List[str],
        report_id: Optional[str] = None,
    ) -> dict:
        """Create an unsent report draft for a current work order version and a date supported by active evidence.

        The cited work order version must be current and non-VOID, inspection_date must lie inside its window and
        not before issued_date, and every selected evidence ID must be ACTIVE for that work order version and
        inspection date. Omit report_id for a first issue; supply an existing non-VOID report ID to draft a
        correction of the same work order version and inspection date.

        Args:
            work_order_id: Current received work order business ID from list_inspection_work_orders.
            work_order_version: Current non-VOID work order version cited by the draft.
            inspection_date: America/Denver examination date, YYYY-MM-DD.
            pool_elevation_ft: Observed pool elevation in decimal feet on NAVD88; need not equal the work order target.
            visibility_ft: Observed underwater visibility in decimal feet.
            findings: Array of objects with finding_code, station, description and condition_rating; may be empty.
            deficiency_recommended: Whether a deficiency is recommended for the engineer's consideration.
            report_date: America/Denver preparation date, YYYY-MM-DD, not before inspection_date.
            prepared_by: Role-and-firm text identifying the preparer.
            evidence_ids: Non-empty unique ACTIVE evidence IDs for the cited work order version and inspection date.
            report_id: Omit for a first-issue draft; supply an existing report ID for a correction draft.

        Returns:
            The DRAFT record with its generated DR-2026-#### draft_id, header values, findings, evidence IDs and
            status, ready for update_report_draft or export_inspection_report.
        """
        try:
            wo_id = _as_str(work_order_id, "work_order_id")
            version = _as_int(work_order_version, "work_order_version")
            order = self._require_current_work_order(wo_id, version)
            inspection_text = _as_str(inspection_date, "inspection_date")
            inspection = _as_date(inspection_text, "inspection_date")
            issued = _date_of_stored(order.issued_date)
            window_start = _date_of_stored(order.inspection_window_start)
            window_end = _date_of_stored(order.inspection_window_end)
            if inspection < issued:
                raise _Refusal(
                    "validation_error",
                    f"inspection_date must not precede the work order issued_date {order.issued_date}.",
                    "inspection_date",
                )
            if inspection < window_start or inspection > window_end:
                raise _Refusal(
                    "validation_error",
                    f"inspection_date must fall inside the work order inspection window "
                    f"{order.inspection_window_start}..{order.inspection_window_end}.",
                    "inspection_date",
                )
            pool = _as_number(pool_elevation_ft, "pool_elevation_ft")
            visibility = _as_number(visibility_ft, "visibility_ft")
            if visibility < 0:
                raise _Refusal("validation_error", "visibility_ft must not be negative.", "visibility_ft")
            validated_findings = self._validate_findings(findings)
            deficiency = _as_bool(deficiency_recommended, "deficiency_recommended")
            report_text = _as_str(report_date, "report_date")
            prepared = _as_date(report_text, "report_date")
            if prepared < inspection:
                raise _Refusal("validation_error", "report_date must not be before inspection_date.", "report_date")
            preparer = _as_str(prepared_by, "prepared_by")
            selected = self._validate_evidence_selection(
                evidence_ids, order.work_order_id, order.version, inspection_text
            )

            linked_report: Optional[str] = None
            if report_id is None:
                blocking = self._nonvoid_report_ids(order.work_order_id)
                if blocking:
                    raise _Refusal(
                        "invalid_state",
                        f"Work order {order.work_order_id} already carries non-void report {blocking[0]}; "
                        "draft a correction of that report or void it before drafting a new report ID.",
                        "work_order_id",
                    )
            else:
                linked_report = _as_str(report_id, "report_id")
                current = self._current_report(linked_report)
                if current is None:
                    raise _Refusal("not_found", f"Report {linked_report} has not been issued.", "report_id")
                if current.status == "VOID":
                    raise _Refusal(
                        "invalid_state",
                        f"Report {linked_report} version {current.version} is VOID; a voided report ID is terminal, "
                        "so a replacement needs a new report ID.",
                        "report_id",
                    )
                if (
                    current.work_order_id != order.work_order_id
                    or current.work_order_version != order.version
                    or current.inspection_date != inspection_text
                ):
                    raise _Refusal(
                        "validation_error",
                        "A correction draft must cite the same work order version and inspection date as the "
                        f"current report version ({current.work_order_id} version {current.work_order_version}, "
                        f"{current.inspection_date}); a wrong subject needs a VOID version and a new report ID.",
                        "report_id",
                    )

            draft_id, next_seq = self._next_identifier(
                "draft_seq",
                [row.draft_id for row in self.config.report_drafts.values()],
                "DR-2026-",
            )
            record = ReportDraft(
                draft_id=draft_id,
                report_id=linked_report,
                work_order_id=order.work_order_id,
                work_order_version=order.version,
                inspection_date=inspection_text,
                pool_elevation_ft=pool,
                visibility_ft=visibility,
                findings=validated_findings,
                deficiency_recommended=deficiency,
                report_date=report_text,
                prepared_by=preparer,
                evidence_ids=selected,
                status="DRAFT",
            )
            self.config.report_drafts[draft_id] = record
            self.config.draft_seq = next_seq
            return record.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()
        except ValidationError as failure:
            return {"success": False, "error": {"code": "validation_error", "message": str(failure)}}

    @tool
    def update_report_draft(
        self,
        draft_id: str,
        pool_elevation_ft: Optional[float] = None,
        visibility_ft: Optional[float] = None,
        findings: Optional[List[Dict[str, Union[str, int]]]] = None,
        deficiency_recommended: Optional[bool] = None,
        report_date: Optional[DateParam] = None,
        prepared_by: Optional[str] = None,
        evidence_ids: Optional[List[str]] = None,
    ) -> dict:
        """Edit header values, findings or selected evidence on an unsent DRAFT before export.

        Only supplied fields change; the cited work order version and inspection date are not editable. Evidence
        and finding rules are revalidated, and report_date must not be before inspection_date. A DISCARDED or
        EXPORTED draft is refused.

        Args:
            draft_id: Draft ID from create_report_draft or list_report_drafts.
            pool_elevation_ft: New observed pool elevation in decimal feet on NAVD88.
            visibility_ft: New observed underwater visibility in decimal feet.
            findings: Replacement findings array with finding_code, station, description and condition_rating.
            deficiency_recommended: New deficiency recommendation flag.
            report_date: New America/Denver preparation date, YYYY-MM-DD.
            prepared_by: New role-and-firm preparer text.
            evidence_ids: Replacement non-empty unique ACTIVE evidence ID list.

        Returns:
            The updated DRAFT record with its current header values, findings, evidence IDs and status.
        """
        try:
            identifier = _as_str(draft_id, "draft_id")
            record = self.config.report_drafts.get(identifier)
            if record is None:
                raise _Refusal("not_found", f"Report draft {identifier} does not exist.", "draft_id")
            if record.status != "DRAFT":
                raise _Refusal(
                    "invalid_state",
                    f"Only a DRAFT can be updated; {identifier} is {record.status}.",
                    "draft_id",
                )
            supplied = {
                "pool_elevation_ft": pool_elevation_ft,
                "visibility_ft": visibility_ft,
                "findings": findings,
                "deficiency_recommended": deficiency_recommended,
                "report_date": report_date,
                "prepared_by": prepared_by,
                "evidence_ids": evidence_ids,
            }
            if all(value is None for value in supplied.values()):
                raise _Refusal("validation_error", "At least one editable field must be supplied.", "draft_id")

            pool = record.pool_elevation_ft if pool_elevation_ft is None else _as_number(
                pool_elevation_ft, "pool_elevation_ft"
            )
            visibility = record.visibility_ft if visibility_ft is None else _as_number(
                visibility_ft, "visibility_ft"
            )
            if visibility < 0:
                raise _Refusal("validation_error", "visibility_ft must not be negative.", "visibility_ft")
            validated_findings = (
                [Finding(**item.model_dump()) for item in record.findings]
                if findings is None
                else self._validate_findings(findings)
            )
            deficiency = (
                record.deficiency_recommended
                if deficiency_recommended is None
                else _as_bool(deficiency_recommended, "deficiency_recommended")
            )
            if report_date is None:
                report_text = record.report_date
            else:
                report_text = _as_str(report_date, "report_date")
            prepared_date = _as_date(report_text, "report_date")
            inspection_date = _date_of_stored(record.inspection_date)
            if prepared_date < inspection_date:
                raise _Refusal("validation_error", "report_date must not be before inspection_date.", "report_date")
            preparer = record.prepared_by if prepared_by is None else _as_str(prepared_by, "prepared_by")
            selected = (
                list(record.evidence_ids)
                if evidence_ids is None
                else self._validate_evidence_selection(
                    evidence_ids,
                    record.work_order_id,
                    record.work_order_version,
                    record.inspection_date,
                )
            )

            updated = ReportDraft(
                draft_id=record.draft_id,
                report_id=record.report_id,
                work_order_id=record.work_order_id,
                work_order_version=record.work_order_version,
                inspection_date=record.inspection_date,
                pool_elevation_ft=pool,
                visibility_ft=visibility,
                findings=validated_findings,
                deficiency_recommended=deficiency,
                report_date=report_text,
                prepared_by=preparer,
                evidence_ids=selected,
                status=record.status,
            )
            self.config.report_drafts[identifier] = updated
            return updated.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()
        except ValidationError as failure:
            return {"success": False, "error": {"code": "validation_error", "message": str(failure)}}

    @tool
    def discard_report_draft(self, draft_id: str) -> dict:
        """Discard an unsent DRAFT without affecting any report, evidence or assignment.

        Args:
            draft_id: Draft ID from create_report_draft or list_report_drafts.

        Returns:
            The draft record with status DISCARDED and its retained values; a DISCARDED or EXPORTED draft is refused.
        """
        try:
            identifier = _as_str(draft_id, "draft_id")
            record = self.config.report_drafts.get(identifier)
            if record is None:
                raise _Refusal("not_found", f"Report draft {identifier} does not exist.", "draft_id")
            if record.status != "DRAFT":
                raise _Refusal(
                    "invalid_state",
                    f"Only a DRAFT can be discarded; {identifier} is {record.status}.",
                    "draft_id",
                )
            discarded = record.model_copy(update={"status": "DISCARDED"})
            self.config.report_drafts[identifier] = discarded
            return discarded.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def list_report_drafts(
        self,
        draft_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        report_id: Optional[str] = None,
        status: Optional[Literal["DRAFT", "DISCARDED", "EXPORTED"]] = None,
    ) -> dict:
        """Read local report drafts by draft, work order, report or status.

        Args:
            draft_id: Optional draft ID filter.
            work_order_id: Optional work order business ID filter.
            report_id: Optional report ID filter for correction drafts.
            status: Optional status filter: DRAFT, DISCARDED or EXPORTED.

        Returns:
            A drafts array sorted by draft ID, each row carrying the header values, findings, evidence IDs,
            linked report ID and status.
        """
        try:
            id_filter: Optional[str] = None
            if draft_id is not None:
                id_filter = _as_str(draft_id, "draft_id")
            wo_filter: Optional[str] = None
            if work_order_id is not None:
                wo_filter = _as_str(work_order_id, "work_order_id")
            report_filter: Optional[str] = None
            if report_id is not None:
                report_filter = _as_str(report_id, "report_id")
            status_filter: Optional[str] = None
            if status is not None:
                status_filter = _as_str(status, "status")
                if status_filter not in DRAFT_STATUSES:
                    raise _Refusal("validation_error", "status must be DRAFT, DISCARDED or EXPORTED.", "status")
            rows = [
                row
                for row in self.config.report_drafts.values()
                if (id_filter is None or row.draft_id == id_filter)
                and (wo_filter is None or row.work_order_id == wo_filter)
                and (report_filter is None or row.report_id == report_filter)
                and (status_filter is None or row.status == status_filter)
            ]
            rows.sort(key=lambda row: row.draft_id)
            return {"drafts": [row.model_dump() for row in rows]}
        except _Refusal as refusal:
            return refusal.to_dict()

    @tool
    def export_inspection_report(
        self,
        status: Literal["FINAL", "CORRECTED", "VOID"],
        draft_id: Optional[str] = None,
        report_id: Optional[str] = None,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Issue, correct or terminally void the versioned underwater inspection report sent to CottonwoodEngineering.

        FINAL requires a first-issue draft, a current non-VOID work order version and no other non-void report for
        that work order. CORRECTED reissues the cited report ID, keeps the same cited event, report_date,
        deficiency_recommended and other wire values, and may change only pool_elevation_ft, visibility_ft,
        findings[].description and prepared_by. VOID terminally withdraws the
        cited report ID and needs a non-empty void_reason. FINAL and CORRECTED require the draft evidence to cover
        every required method on the inspection date, which must lie inside the work order inspection window, and
        report_date must be between inspection_date and the current America/Denver date.

        Args:
            status: FINAL for a first issue, CORRECTED for a reissue of report_id, VOID for terminal withdrawal.
            draft_id: Draft ID from create_report_draft; required for FINAL and CORRECTED, omitted for VOID.
            report_id: Business report ID in the UW-2026-NNNN scheme; omit on FINAL to generate the next ID,
                required for CORRECTED and VOID.
            void_reason: Non-empty withdrawal reason for VOID only; omit or null otherwise.

        Returns:
            The complete report wire with report_id, version, prior_version, status, void_reason, work order
            citation, dam_id, inspection_date, observed pool and visibility, findings, deficiency flag,
            report_date and prepared_by, ready for the engineer of record to assess.
        """
        try:
            status_text = _as_str(status, "status")
            if status_text not in WIRE_STATUSES:
                raise _Refusal("validation_error", "status must be FINAL, CORRECTED or VOID.", "status")
            if void_reason is not None and status_text != "VOID":
                raise _Refusal("validation_error", "void_reason must be null unless status is VOID.", "void_reason")

            if status_text == "VOID":
                if draft_id is not None:
                    raise _Refusal("validation_error", "draft_id must be omitted for a VOID export.", "draft_id")
                if report_id is None:
                    raise _Refusal("validation_error", "report_id is required for a VOID export.", "report_id")
                rid = _as_str(report_id, "report_id")
                if void_reason is None:
                    raise _Refusal(
                        "validation_error",
                        "void_reason must be a non-empty reason when status is VOID.",
                        "void_reason",
                    )
                reason = _as_str(void_reason, "void_reason")
                current = self._current_report(rid)
                if current is None:
                    raise _Refusal("not_found", f"Report {rid} has not been issued.", "report_id")
                if current.status == "VOID":
                    raise _Refusal(
                        "invalid_state",
                        f"Report {rid} version {current.version} is already VOID; a voided report ID is terminal.",
                        "report_id",
                    )
                voided = InspectionReport(
                    report_id=current.report_id,
                    version=current.version + 1,
                    prior_version=current.version,
                    status="VOID",
                    void_reason=reason,
                    work_order_id=current.work_order_id,
                    work_order_version=current.work_order_version,
                    dam_id=current.dam_id,
                    inspection_date=current.inspection_date,
                    pool_elevation_ft=current.pool_elevation_ft,
                    visibility_ft=current.visibility_ft,
                    findings=[Finding(**item.model_dump()) for item in current.findings],
                    deficiency_recommended=current.deficiency_recommended,
                    report_date=current.report_date,
                    prepared_by=current.prepared_by,
                )
                self.config.reports[_report_key(voided.report_id, voided.version)] = voided
                return voided.model_dump()

            if draft_id is None:
                raise _Refusal(
                    "validation_error",
                    f"draft_id is required for a {status_text} export.",
                    "draft_id",
                )
            did = _as_str(draft_id, "draft_id")
            draft = self.config.report_drafts.get(did)
            if draft is None:
                raise _Refusal("not_found", f"Report draft {did} does not exist.", "draft_id")
            if draft.status != "DRAFT":
                raise _Refusal(
                    "invalid_state",
                    f"Draft {did} is {draft.status}; only a DRAFT can be exported.",
                    "draft_id",
                )
            order = self._require_current_work_order(draft.work_order_id, draft.work_order_version)

            inspection = _date_of_stored(draft.inspection_date)
            issued = _date_of_stored(order.issued_date)
            window_start = _date_of_stored(order.inspection_window_start)
            window_end = _date_of_stored(order.inspection_window_end)
            if inspection < issued or inspection < window_start or inspection > window_end:
                raise _Refusal(
                    "validation_error",
                    f"inspection_date {draft.inspection_date} must fall inside the work order inspection window "
                    f"{order.inspection_window_start}..{order.inspection_window_end}.",
                    "inspection_date",
                )
            prepared = _date_of_stored(draft.report_date)
            if prepared < inspection:
                raise _Refusal("validation_error", "report_date must not be before inspection_date.", "report_date")
            today = _denver_local_date(self.config.current_time)
            if prepared > today:
                raise _Refusal(
                    "validation_error",
                    f"report_date must not be after the current America/Denver date {today.isoformat()}.",
                    "report_date",
                )
            selected = self._validate_evidence_selection(
                list(draft.evidence_ids),
                order.work_order_id,
                order.version,
                draft.inspection_date,
            )
            self._require_method_coverage(order, selected, draft.inspection_date)

            findings = [Finding(**item.model_dump()) for item in draft.findings]

            if status_text == "FINAL":
                if draft.report_id is not None:
                    raise _Refusal(
                        "validation_error",
                        f"Draft {did} is a correction draft for report {draft.report_id}; export it as CORRECTED.",
                        "status",
                    )
                blocking = self._nonvoid_report_ids(order.work_order_id)
                if blocking:
                    raise _Refusal(
                        "invalid_state",
                        f"Work order {order.work_order_id} already carries non-void report {blocking[0]}; "
                        "a new report ID requires the prior report to be terminally VOID.",
                        "status",
                    )
                next_seq: Optional[int] = None
                if report_id is None:
                    rid, next_seq = self._next_identifier(
                        "report_seq",
                        [row.report_id for row in self.config.reports.values()],
                        "UW-2026-",
                    )
                else:
                    rid = _as_str(report_id, "report_id")
                    if not _REPORT_ID_RE.match(rid):
                        raise _Refusal(
                            "validation_error",
                            "report_id must use the UW-2026-NNNN scheme, for example UW-2026-0007.",
                            "report_id",
                        )
                    if self._report_versions(rid):
                        raise _Refusal(
                            "invalid_state",
                            f"Report {rid} already exists; a FINAL export needs a new report ID.",
                            "report_id",
                        )
                issued_report = InspectionReport(
                    report_id=rid,
                    version=1,
                    prior_version=None,
                    status="FINAL",
                    void_reason=None,
                    work_order_id=order.work_order_id,
                    work_order_version=order.version,
                    dam_id=order.dam_id,
                    inspection_date=draft.inspection_date,
                    pool_elevation_ft=draft.pool_elevation_ft,
                    visibility_ft=draft.visibility_ft,
                    findings=findings,
                    deficiency_recommended=draft.deficiency_recommended,
                    report_date=draft.report_date,
                    prepared_by=draft.prepared_by,
                )
                self.config.reports[_report_key(issued_report.report_id, issued_report.version)] = issued_report
                if next_seq is not None:
                    self.config.report_seq = next_seq
                self.config.report_drafts[did] = draft.model_copy(update={"status": "EXPORTED"})
                return issued_report.model_dump()

            if report_id is None:
                raise _Refusal("validation_error", "report_id is required for a CORRECTED export.", "report_id")
            rid = _as_str(report_id, "report_id")
            if draft.report_id != rid:
                raise _Refusal(
                    "validation_error",
                    f"Draft {did} is linked to report {draft.report_id}; it cannot correct {rid}.",
                    "report_id",
                )
            current = self._current_report(rid)
            if current is None:
                raise _Refusal("not_found", f"Report {rid} has not been issued.", "report_id")
            if current.status == "VOID":
                raise _Refusal(
                    "invalid_state",
                    f"Report {rid} version {current.version} is VOID; a voided report ID is terminal.",
                    "report_id",
                )
            if (
                current.work_order_id != order.work_order_id
                or current.work_order_version != order.version
                or current.inspection_date != draft.inspection_date
            ):
                raise _Refusal(
                    "invalid_state",
                    "A CORRECTED version must keep the cited event of the current report version "
                    f"({current.work_order_id} version {current.work_order_version}, {current.inspection_date}); "
                    "export a VOID version and issue a new report ID instead.",
                    "draft_id",
                )
            if current.dam_id != order.dam_id:
                raise _Refusal(
                    "invalid_state",
                    "A CORRECTED version must keep the dam_id of the current report version; "
                    "export a VOID version and issue a new report ID instead.",
                    "draft_id",
                )
            if draft.report_date != current.report_date:
                raise _Refusal(
                    "invalid_state",
                    "CORRECTED may change only pool_elevation_ft, visibility_ft, findings[].description and "
                    f"prepared_by; report_date must stay {current.report_date}. Export a VOID version and issue "
                    "a new report ID for any other change.",
                    "report_date",
                )
            if draft.deficiency_recommended != current.deficiency_recommended:
                raise _Refusal(
                    "invalid_state",
                    "CORRECTED may change only pool_elevation_ft, visibility_ft, findings[].description and "
                    "prepared_by; export a VOID version and issue a new report ID for any other change.",
                    "deficiency_recommended",
                )
            if len(findings) != len(current.findings):
                raise _Refusal(
                    "invalid_state",
                    "CORRECTED may change only findings[].description; the finding count differs. "
                    "Export a VOID version and issue a new report ID for a different finding set.",
                    "findings",
                )
            for index, finding in enumerate(findings):
                prior_finding = current.findings[index]
                if (
                    finding.finding_code != prior_finding.finding_code
                    or finding.station != prior_finding.station
                    or finding.condition_rating != prior_finding.condition_rating
                ):
                    raise _Refusal(
                        "invalid_state",
                        f"CORRECTED may change only findings[{index}].description; code, station and "
                        "condition_rating must match the current report version. Export a VOID version and issue "
                        "a new report ID for any other change.",
                        "findings",
                    )

            corrected = InspectionReport(
                report_id=current.report_id,
                version=current.version + 1,
                prior_version=current.version,
                status="CORRECTED",
                void_reason=None,
                work_order_id=current.work_order_id,
                work_order_version=current.work_order_version,
                dam_id=current.dam_id,
                inspection_date=current.inspection_date,
                pool_elevation_ft=draft.pool_elevation_ft,
                visibility_ft=draft.visibility_ft,
                findings=findings,
                deficiency_recommended=current.deficiency_recommended,
                report_date=draft.report_date,
                prepared_by=draft.prepared_by,
            )
            self.config.reports[_report_key(corrected.report_id, corrected.version)] = corrected
            self.config.report_drafts[did] = draft.model_copy(update={"status": "EXPORTED"})
            return corrected.model_dump()
        except _Refusal as refusal:
            return refusal.to_dict()
        except ValidationError as failure:
            return {"success": False, "error": {"code": "validation_error", "message": str(failure)}}

    @tool
    def list_inspection_reports(
        self,
        report_id: Optional[str] = None,
        work_order_id: Optional[str] = None,
        status: Optional[Literal["FINAL", "CORRECTED", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """Read produced report versions with their complete wire fields, predecessor chain and status history.

        Args:
            report_id: Optional report business ID filter.
            work_order_id: Optional work order business ID filter.
            status: Optional status filter: FINAL, CORRECTED or VOID.
            current_only: When true return only the highest version per report ID; default false.

        Returns:
            A reports array sorted by report ID and version; every row carries all report wire keys, including
            VOID versions, so the predecessor chain and current version are visible.
        """
        try:
            id_filter: Optional[str] = None
            if report_id is not None:
                id_filter = _as_str(report_id, "report_id")
            wo_filter: Optional[str] = None
            if work_order_id is not None:
                wo_filter = _as_str(work_order_id, "work_order_id")
            status_filter: Optional[str] = None
            if status is not None:
                status_filter = _as_str(status, "status")
                if status_filter not in WIRE_STATUSES:
                    raise _Refusal("validation_error", "status must be FINAL, CORRECTED or VOID.", "status")
            if not isinstance(current_only, bool):
                raise _Refusal("validation_error", "current_only must be a boolean.", "current_only")
            rows = [
                row
                for row in self.config.reports.values()
                if (id_filter is None or row.report_id == id_filter)
                and (wo_filter is None or row.work_order_id == wo_filter)
                and (status_filter is None or row.status == status_filter)
            ]
            rows.sort(key=lambda row: (row.report_id, row.version))
            if current_only:
                highest: Dict[str, InspectionReport] = {}
                for row in self.config.reports.values():
                    if id_filter is not None and row.report_id != id_filter:
                        continue
                    seen = highest.get(row.report_id)
                    if seen is None or row.version > seen.version:
                        highest[row.report_id] = row
                keep = {(row.report_id, row.version) for row in highest.values()}
                rows = [row for row in rows if (row.report_id, row.version) in keep]
            return {"reports": [row.model_dump() for row in rows]}
        except _Refusal as refusal:
            return refusal.to_dict()


DATABASE_SCHEMA = [
    Finding,
    InspectionWorkOrder,
    DivePerson,
    DiveEquipment,
    DiveAssignment,
    InspectionEvidence,
    ReportDraft,
    InspectionReport,
    StillwaterDivingState,
]

TOOL_CLASS = StillwaterDiving
