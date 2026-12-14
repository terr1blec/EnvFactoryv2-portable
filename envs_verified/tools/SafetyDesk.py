"""SafetyDesk — FoundryWorks EHS manager console for Saucon Mill exceptions.

SafetyDesk receives ShopOffice after-hours / shared-resource exception requests,
checks employee LOTO training and resource energy-control inspection evidence, and
exports versioned approved, denied, expired or withdrawn exception decisions.
"""

from __future__ import annotations

import calendar
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

try:  # pragma: no cover - tzdata is present on Linux hosts
    from zoneinfo import ZoneInfo

    _TZ: Optional[ZoneInfo] = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _TZ = None

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

DAY_TOKENS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
EXC_STATUSES = ("SUBMITTED", "CORRECTED", "WITHDRAWN")
EXCEPTION_TYPES = ("AFTER_HOURS_OPERATION", "WEEKEND_OPERATION", "LONE_WORKING")
TRAINING_TYPES = (
    "LOTO_AUTHORIZED_EMPLOYEE",
    "LOTO_AFFECTED_EMPLOYEE",
    "LOTO_PERIODIC_INSPECTOR",
)
DENIAL_REASONS = (
    "TRAINING_RECORD_NOT_FOUND",
    "TRAINING_NOT_CURRENT",
    "TRAINING_SUBJECT_MISMATCH",
    "TRAINING_TYPE_NOT_QUALIFYING",
    "LOTO_INSPECTION_NOT_CURRENT",
    "RETROACTIVE_REQUEST",
    "WINDOW_TOO_LONG",
    "NOT_OUTSIDE_OPERATING_HOURS",
    "SUPERVISOR_INVALID",
)
MAX_WINDOW = timedelta(hours=12)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]


# --------------------------------------------------------------------------- #
# Time helpers (America/New_York, deterministic)
# --------------------------------------------------------------------------- #

def _eastern_offset(instant_utc: datetime) -> timedelta:
    """US Eastern offset for an instant (post-2007 DST rules)."""

    year = instant_utc.year

    def nth_sunday(month: int, n: int) -> date:
        first = date(year, month, 1)
        return first + timedelta(days=(6 - first.weekday()) % 7 + 7 * (n - 1))

    dst_start = datetime.combine(
        nth_sunday(3, 2), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=7)
    dst_end = datetime.combine(
        nth_sunday(11, 1), datetime.min.time(), tzinfo=timezone.utc
    ) + timedelta(hours=6)
    return timedelta(hours=-4) if dst_start <= instant_utc < dst_end else timedelta(hours=-5)


def _to_local(dt: datetime) -> datetime:
    if _TZ is not None:
        return dt.astimezone(_TZ)
    utc = dt.astimezone(timezone.utc)
    return utc.astimezone(timezone(_eastern_offset(utc), "ET"))


def _local_instant(day: date, hour: int, minute: int) -> datetime:
    if _TZ is not None:
        return datetime(day.year, day.month, day.day, hour, minute, tzinfo=_TZ)
    probe = datetime(day.year, day.month, day.day, hour, minute, tzinfo=timezone.utc)
    return datetime(
        day.year, day.month, day.day, hour, minute,
        tzinfo=timezone(_eastern_offset(probe), "ET"),
    )


def _add_months(day: date, months: int) -> date:
    index = day.month - 1 + months
    year = day.year + index // 12
    month = index % 12 + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


# --------------------------------------------------------------------------- #
# Refusals and input contract helpers
# --------------------------------------------------------------------------- #

class _Refusal(Exception):
    """Internal control-flow error carrying a native refusal envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        return {"error": {"code": self.code, "message": self.message, "field": self.field}}


def _req_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_FIELD_TYPE", f"{field} must be a string", field
        )
    if not value.strip():
        raise _Refusal(
            "INVALID_FIELD_VALUE", f"{field} must be a non-empty string", field
        )
    return value


def _req_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_FIELD_TYPE", f"{field} must be an integer", field)
    if minimum is not None and value < minimum:
        raise _Refusal(
            "INVALID_FIELD_VALUE", f"{field} must be an integer >= {minimum}", field
        )
    return value


def _opt_int(value: object, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _req_int(value, field, minimum)


def _req_bool(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_FIELD_TYPE", f"{field} must be a boolean", field)
    return value


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_FIELD_TYPE",
            f"{field} must be a timezone-aware ISO 8601 instant string",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refusal(
            "INVALID_DATETIME",
            f"{field} must be a timezone-aware ISO 8601 instant such as "
            "2026-04-22T01:00:00Z",
            field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise _Refusal(
            "INVALID_DATETIME",
            f"{field} must carry a timezone offset (for example 2026-04-22T01:00:00Z "
            "or 2026-04-21T21:00:00-04:00)",
            field,
        )
    return parsed


def _parse_date(value: object, field: str) -> date:
    if not isinstance(value, str) or not DATE_RE.match(value.strip()):
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be an America/New_York calendar date in YYYY-MM-DD form",
            field,
        )
    try:
        return date.fromisoformat(value.strip())
    except ValueError:
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a real America/New_York calendar date in YYYY-MM-DD form",
            field,
        )


def _alloc(prefix: str, year: int, current_seq: int, taken: set) -> tuple:
    """Return (new_id, new_counter) without touching state."""
    seq = max(int(current_seq or 0), 0)
    while True:
        seq += 1
        candidate = f"{prefix}-{year}-{seq:04d}"
        if candidate not in taken:
            return candidate, seq


# --------------------------------------------------------------------------- #
# Shared reference rows
# --------------------------------------------------------------------------- #

class EmployeeReference(BaseModel):
    employee_id: str = Field(description="Exact shared employee ID such as EMP-3312.")
    name: str = Field(description="Employee display name.")
    title: str = Field(description="FoundryWorks role, such as operations coordinator.")


class SiteReference(BaseModel):
    site_id: str = Field(description="Exact shared site ID SITE-SAU-01.")
    name: str = Field(description="Site name; Saucon Mill.")
    address: str = Field(description="Postal address of the site.")
    timezone: str = Field(
        description="IANA time zone America/New_York used for every local calendar test."
    )


class ProjectReference(BaseModel):
    project_id: str = Field(description="Exact shared project ID such as FWP-2026-03.")
    name: str = Field(description="Project name.")
    site_id: str = Field(description="Site that owns the project.")


class ResourceReference(BaseModel):
    resource_id: str = Field(description="Exact shared resource ID such as RES-BAY3.")
    name: str = Field(description="Resource display name.")
    site_id: str = Field(description="Site that owns the resource.")
    requires_energy_control: bool = Field(
        description="True when the resource has a hazardous-energy procedure requiring an "
        "annual periodic inspection before any approval."
    )
    operating_days: List[Literal["MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN"]] = Field(
        description="Normal operating weekdays as three-letter tokens MON..SUN."
    )
    opens_at_local: str = Field(
        pattern=r"^\d{2}:\d{2}$",
        description="Local opening time HH:MM in America/New_York; start is inclusive.",
    )
    closes_at_local: str = Field(
        pattern=r"^\d{2}:\d{2}$",
        description="Local closing time HH:MM in America/New_York; end is exclusive.",
    )


# --------------------------------------------------------------------------- #
# SafetyDesk-owned evidence
# --------------------------------------------------------------------------- #

class TrainingRecord(BaseModel):
    training_record_id: str = Field(
        description="Generated SafetyDesk training ID in TRN-2026-#### form."
    )
    employee_id: str = Field(description="Employee who completed the training.")
    resource_id: str = Field(description="Resource the training is scoped to.")
    training_type: Literal[
        "LOTO_AUTHORIZED_EMPLOYEE",
        "LOTO_AFFECTED_EMPLOYEE",
        "LOTO_PERIODIC_INSPECTOR",
    ] = Field(description="LOTO training category completed.")
    completed_on: str = Field(
        description="America/New_York completion date YYYY-MM-DD."
    )
    valid_through: str = Field(
        description="America/New_York date YYYY-MM-DD, inclusive through end of that local day."
    )
    voided: bool = Field(default=False, description="True once retired by void_safety_evidence.")
    void_reason: Optional[str] = Field(
        default=None, description="Non-empty reason recorded at voiding; null while active."
    )
    voided_at: Optional[str] = Field(
        default=None, description="Instant the record was voided; null while active."
    )


class EnergyControlInspection(BaseModel):
    inspection_id: str = Field(
        description="Generated SafetyDesk inspection ID in ECP-2026-#### form."
    )
    resource_id: str = Field(
        description="Resource whose energy-control procedure was inspected."
    )
    procedure_reference: str = Field(
        description="Procedure identifier or title that was reviewed."
    )
    inspected_on: str = Field(description="America/New_York inspection date YYYY-MM-DD.")
    inspector_employee_id: str = Field(
        description="Employee who performed the periodic inspection."
    )
    employees_included: List[str] = Field(
        description="Unique employee IDs whose authorized-employee duties were reviewed."
    )
    findings: str = Field(description="Recorded findings, including deviations found.")
    deviations_corrected: bool = Field(
        description="True when deviations were corrected before certification."
    )
    next_due: str = Field(
        description="America/New_York date inspected_on plus 12 calendar months, inclusive."
    )
    voided: bool = Field(default=False, description="True once retired by void_safety_evidence.")
    void_reason: Optional[str] = Field(
        default=None, description="Non-empty reason recorded at voiding; null while active."
    )
    voided_at: Optional[str] = Field(
        default=None, description="Instant the record was voided; null while active."
    )


# --------------------------------------------------------------------------- #
# Wires
# --------------------------------------------------------------------------- #

class ExceptionRequest(BaseModel):
    exception_request_id: str = Field(description="Exact EXC business ID from the wire.")
    version: int = Field(ge=1, description="Positive integer; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Null only on version 1; otherwise the immediately prior integer version.",
    )
    project_id: str = Field(description="Shared project ID; part of the request subject.")
    site_id: str = Field(description="Shared site ID; part of the request subject.")
    resource_id: str = Field(description="Shared resource ID; part of the request subject.")
    employee_id: str = Field(description="Shared employee ID; part of the request subject.")
    supervisor_id: str = Field(description="Shared employee ID of the authorizing supervisor.")
    exception_type: Literal[
        "AFTER_HOURS_OPERATION", "WEEKEND_OPERATION", "LONE_WORKING"
    ] = Field(description="Requested exception category.")
    requested_start: str = Field(description="Requested window start instant, inclusive.")
    requested_end: str = Field(description="Requested window end instant, exclusive.")
    justification: str = Field(description="Non-empty manager-readable reason for the request.")
    training_record_id: str = Field(
        description="Caller-cited training record ID; resolved by review, not validated on import."
    )
    status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"] = Field(
        description="Wire status of this version."
    )
    submitted_at: str = Field(description="Source submission instant.")


class ExceptionDecisionDraft(BaseModel):
    draft_id: str = Field(description="Generated local draft ID in DRF-2026-#### form.")
    exception_request_id: str = Field(description="Request business ID the draft cites.")
    exception_request_version: int = Field(
        ge=1, description="Request version the draft cites; must be current at export."
    )
    resource_id: str = Field(description="Copied from the request version.")
    employee_id: str = Field(description="Copied from the request version.")
    training_record_id: str = Field(
        description="Training record ID cited by the request; the EXD will carry this value."
    )
    intended_status: Literal["APPROVED", "DENIED"] = Field(
        description="Status the decision will carry when exported."
    )
    window_start: str = Field(description="Proposed decision window start instant.")
    window_end: str = Field(description="Proposed decision window end instant.")
    conditions: Optional[str] = Field(
        default=None, description="Execution controls for an APPROVED draft; null when none."
    )
    denial_reasons: List[str] = Field(
        default_factory=list, description="Review reason codes supporting a DENIED draft."
    )
    loto_inspection_id: Optional[str] = Field(
        default=None, description="Resolved current inspection used by the review."
    )
    review_evaluated_at: str = Field(description="Instant of the review snapshot.")


class ExceptionDecision(BaseModel):
    exception_decision_id: str = Field(description="Exact EXD business ID.")
    version: int = Field(ge=1, description="Positive integer; highest version is current.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Null only on version 1; otherwise the immediately prior integer version.",
    )
    exception_request_id: str = Field(description="EXC business ID cited by the decision.")
    exception_request_version: int = Field(
        ge=1, description="Exact EXC version cited by the decision."
    )
    resource_id: str = Field(description="Named resource the decision covers.")
    employee_id: str = Field(description="Named employee the decision covers.")
    training_record_id: str = Field(
        description="Training record cited by the request and relied on for an approval."
    )
    window_start: str = Field(description="Decision authority start instant.")
    window_end: str = Field(description="Decision authority end instant.")
    conditions: Optional[str] = Field(
        default=None, description="Execution controls; null when none."
    )
    decided_at: str = Field(description="Instant the decision was first issued.")
    status: Literal["APPROVED", "DENIED", "EXPIRED", "WITHDRAWN"] = Field(
        description="Wire status of this version."
    )
    denial_reasons: List[str] = Field(
        default_factory=list, description="Local-only reason codes for a DENIED decision."
    )
    loto_inspection_id: Optional[str] = Field(
        default=None, description="Local-only resolved inspection supporting an approval."
    )
    review_evaluated_at: str = Field(
        description="Local-only instant of the review used to issue the decision."
    )


# --------------------------------------------------------------------------- #
# Opening reference data and fixtures
# --------------------------------------------------------------------------- #

def _default_employees() -> Dict[str, EmployeeReference]:
    rows = [
        EmployeeReference(employee_id="EMP-3312", name="Jordan Reyes", title="operations coordinator"),
        EmployeeReference(employee_id="EMP-2201", name="Priya Shah", title="shop supervisor"),
        EmployeeReference(employee_id="EMP-4107", name="Malik Chen", title="purchasing manager"),
        EmployeeReference(employee_id="EMP-5120", name="Dana Whitfield", title="vendor compliance"),
        EmployeeReference(employee_id="EMP-6034", name="Rosa Jimenez", title="EHS manager"),
    ]
    return {row.employee_id: row for row in rows}


def _default_sites() -> Dict[str, SiteReference]:
    rows = [
        SiteReference(
            site_id="SITE-SAU-01",
            name="Saucon Mill",
            address=(
                "1401 Saucon Works Road, Bethlehem, Northampton County, "
                "Pennsylvania, United States"
            ),
            timezone="America/New_York",
        )
    ]
    return {row.site_id: row for row in rows}


def _default_projects() -> Dict[str, ProjectReference]:
    rows = [
        ProjectReference(
            project_id="FWP-2026-03",
            name="Cell 3 press-brake upgrade",
            site_id="SITE-SAU-01",
        ),
        ProjectReference(
            project_id="FWP-2026-04",
            name="Paint booth filtration retrofit",
            site_id="SITE-SAU-01",
        ),
    ]
    return {row.project_id: row for row in rows}


def _shift_profile(resource_id: str, name: str, energy: bool) -> ResourceReference:
    return ResourceReference(
        resource_id=resource_id,
        name=name,
        site_id="SITE-SAU-01",
        requires_energy_control=energy,
        operating_days=["MON", "TUE", "WED", "THU", "FRI"],
        opens_at_local="06:00",
        closes_at_local="18:00",
    )


def _default_resources() -> Dict[str, ResourceReference]:
    rows = [
        _shift_profile("RES-BAY3", "Press-brake bay 3", True),
        _shift_profile("RES-PAINT1", "Paint booth 1", True),
        _shift_profile("RES-METROLOGY", "Metrology lab", True),
        _shift_profile("RES-LOAD2", "Receiving dock 2", False),
    ]
    return {row.resource_id: row for row in rows}


def _default_training() -> Dict[str, TrainingRecord]:
    row = TrainingRecord(
        training_record_id="TRN-2026-0091",
        employee_id="EMP-3312",
        resource_id="RES-BAY3",
        training_type="LOTO_AUTHORIZED_EMPLOYEE",
        completed_on="2026-01-15",
        valid_through="2026-12-31",
    )
    return {row.training_record_id: row}


# --------------------------------------------------------------------------- #
# Main state model
# --------------------------------------------------------------------------- #

class SafetyDeskState(BaseModel):
    """Complete SafetyDesk state: shared reference rows, evidence, wires and counters."""

    current_time: str = Field(
        default="2026-04-13T13:00:00+00:00",
        description="Current instant in state; the runtime advances it.",
    )
    employees: Dict[str, EmployeeReference] = Field(
        default_factory=_default_employees, description="Shared read-only employee rows."
    )
    sites: Dict[str, SiteReference] = Field(
        default_factory=_default_sites, description="Shared read-only site rows."
    )
    projects: Dict[str, ProjectReference] = Field(
        default_factory=_default_projects, description="Shared read-only project rows."
    )
    resources: Dict[str, ResourceReference] = Field(
        default_factory=_default_resources,
        description="Shared resource rows plus the local safety profile.",
    )
    training_records: Dict[str, TrainingRecord] = Field(
        default_factory=_default_training,
        description="SafetyDesk-owned LOTO training evidence keyed by training_record_id.",
    )
    inspections: Dict[str, EnergyControlInspection] = Field(
        default_factory=dict,
        description="SafetyDesk-owned energy-control periodic inspection certifications.",
    )
    exception_requests: Dict[str, ExceptionRequest] = Field(
        default_factory=dict,
        description="Received EXC versions keyed as '<exception_request_id>#<version>'.",
    )
    drafts: Dict[str, ExceptionDecisionDraft] = Field(
        default_factory=dict, description="Unsent decision drafts keyed by draft_id."
    )
    exception_decisions: Dict[str, ExceptionDecision] = Field(
        default_factory=dict,
        description="Exported EXD versions keyed as '<exception_decision_id>#<version>'.",
    )
    training_seq: int = Field(
        default=91, description="Last issued numeric suffix for TRN-2026-#### IDs."
    )
    inspection_seq: int = Field(
        default=6, description="Last issued numeric suffix for ECP-2026-#### IDs."
    )
    draft_seq: int = Field(
        default=3, description="Last issued numeric suffix for DRF-2026-#### IDs."
    )
    decision_seq: int = Field(
        default=30, description="Last issued numeric suffix for EXD-2026-#### IDs."
    )


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY = {
    "seed": [
        "/employees",
        "/sites",
        "/projects",
        "/resources",
        "/training_records",
        "/inspections",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/employees/*/employee_id",
        "/sites/*/site_id",
        "/projects/*/project_id",
        "/resources/*/resource_id",
        "/training_records/*/training_record_id",
        "/inspections/*/inspection_id",
        "/exception_requests/*/exception_request_id",
        "/exception_decisions/*/exception_decision_id",
        "/drafts/*/draft_id",
    ],
    "collections": {
        "/training_records": {
            "key": "training_record_id",
            "counter": "/training_seq",
            "counter_prefix": "TRN-2026-",
        },
        "/inspections": {
            "key": "inspection_id",
            "counter": "/inspection_seq",
            "counter_prefix": "ECP-2026-",
        },
        "/drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_prefix": "DRF-2026-",
        },
    },
}


def _check_void_fields(path: str, row: dict) -> None:
    voided = row.get("voided")
    reason = row.get("void_reason")
    at = row.get("voided_at")
    if voided:
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError(
                f"{path}: a voided record needs a non-empty void_reason; "
                "either supply the reason or set voided=false"
            )
        if not at:
            raise ValueError(
                f"{path}: a voided record needs voided_at (the instant it was retired); "
                "either supply the instant or set voided=false"
            )
    else:
        if reason is not None or at is not None:
            raise ValueError(
                f"{path}: void_reason and voided_at must be null while voided=false; "
                "set voided=true with a reason and voided_at to retire the record"
            )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authorship. Never mutates its inputs."""

    def _vdate(value: object, path: str) -> date:
        try:
            return _parse_date(value, path)
        except _Refusal as exc:
            raise ValueError(f"{path}: {exc.message}")

    employees = after.get("employees") or {}
    resources = after.get("resources") or {}
    training = after.get("training_records") or {}
    inspections = after.get("inspections") or {}

    for key, row in training.items():
        path = f"/training_records/{key}"
        if row.get("training_record_id") != key:
            raise ValueError(
                f"{path}: store the row under its training_record_id; "
                f"the row names {row.get('training_record_id')!r} but the key is {key!r}"
            )
        if row.get("employee_id") not in employees:
            raise ValueError(
                f"{path}/employee_id: {row.get('employee_id')!r} is not a shared employee row; "
                f"use one of {sorted(employees)}"
            )
        if row.get("resource_id") not in resources:
            raise ValueError(
                f"{path}/resource_id: {row.get('resource_id')!r} is not a shared resource row; "
                f"use one of {sorted(resources)}"
            )
        if row.get("training_type") not in TRAINING_TYPES:
            raise ValueError(
                f"{path}/training_type: {row.get('training_type')!r} is not one of "
                f"{list(TRAINING_TYPES)}"
            )
        completed = _vdate(row.get("completed_on"), f"{path}/completed_on")
        valid = _vdate(row.get("valid_through"), f"{path}/valid_through")
        if completed > valid:
            raise ValueError(
                f"{path}/valid_through: {valid.isoformat()} must be on or after "
                f"completed_on {completed.isoformat()}"
            )
        _check_void_fields(path, row)

    for key, row in inspections.items():
        path = f"/inspections/{key}"
        if row.get("inspection_id") != key:
            raise ValueError(
                f"{path}: store the row under its inspection_id; "
                f"the row names {row.get('inspection_id')!r} but the key is {key!r}"
            )
        resource = resources.get(row.get("resource_id"))
        if resource is None:
            raise ValueError(
                f"{path}/resource_id: {row.get('resource_id')!r} is not a shared resource row; "
                f"use one of {sorted(resources)}"
            )
        if not resource.get("requires_energy_control"):
            raise ValueError(
                f"{path}/resource_id: {resource.get('resource_id')!r} has no energy-control "
                "procedure; inspections are only recorded for resources with "
                "requires_energy_control=true"
            )
        inspector = row.get("inspector_employee_id")
        if inspector not in employees:
            raise ValueError(
                f"{path}/inspector_employee_id: {inspector!r} is not a shared employee row; "
                f"use one of {sorted(employees)}"
            )
        included = row.get("employees_included") or []
        if not included:
            raise ValueError(
                f"{path}/employees_included: must list at least one reviewed employee ID"
            )
        if len(set(included)) != len(included):
            raise ValueError(
                f"{path}/employees_included: duplicate IDs are not allowed; got {included}"
            )
        for emp in included:
            if emp not in employees:
                raise ValueError(
                    f"{path}/employees_included: {emp!r} is not a shared employee row; "
                    f"use IDs from {sorted(employees)}"
                )
        if inspector in included:
            raise ValueError(
                f"{path}/employees_included: the inspector {inspector} must not review their "
                "own authorized-employee duties; remove that ID from the included list"
            )
        inspected = _vdate(row.get("inspected_on"), f"{path}/inspected_on")
        expected_due = _add_months(inspected, 12).isoformat()
        if row.get("next_due") != expected_due:
            raise ValueError(
                f"{path}/next_due: {row.get('next_due')!r} does not match inspected_on "
                f"{inspected.isoformat()} plus 12 calendar months ({expected_due})"
            )
        _check_void_fields(path, row)

    for coll, id_field in (
        ("exception_requests", "exception_request_id"),
        ("exception_decisions", "exception_decision_id"),
    ):
        rows = after.get(coll) or {}
        grouped: Dict[str, List[dict]] = {}
        for key, row in rows.items():
            business_id = row.get(id_field)
            expected_key = f"{business_id}#{row.get('version')}"
            if key != expected_key:
                raise ValueError(
                    f"/{coll}/{key}: store the row under '{expected_key}' "
                    "(business ID and version)"
                )
            grouped.setdefault(business_id, []).append(row)
        for business_id, versions in grouped.items():
            versions = sorted(versions, key=lambda r: r.get("version") or 0)
            seen = [r.get("version") for r in versions]
            if seen != list(range(1, len(seen) + 1)):
                raise ValueError(
                    f"/{coll}/{business_id}: versions must run contiguously from 1; "
                    f"found {seen}"
                )
            for row in versions:
                if row.get("version") == 1 and row.get("supersedes_version") is not None:
                    raise ValueError(
                        f"/{coll}/{business_id}#1/supersedes_version: must be null on version 1"
                    )
                if row.get("version") > 1 and row.get(
                    "supersedes_version"
                ) != row.get("version") - 1:
                    raise ValueError(
                        f"/{coll}/{business_id}#{row.get('version')}/supersedes_version: "
                        f"must be {row.get('version') - 1}"
                    )

    request_rows = after.get("exception_requests") or {}
    for business_id in {r.get("exception_request_id") for r in request_rows.values()}:
        versions = sorted(
            (
                r
                for r in request_rows.values()
                if r.get("exception_request_id") == business_id
            ),
            key=lambda r: r.get("version") or 0,
        )
        subject = ("project_id", "site_id", "resource_id", "employee_id")
        base = versions[0]
        for row in versions[1:]:
            for field in subject:
                if row.get(field) != base.get(field):
                    raise ValueError(
                        f"/exception_requests/{business_id}/{field}: cannot change from "
                        f"{base.get(field)!r} to {row.get(field)!r} under the same business ID; "
                        "raise a new request ID and withdraw the old one instead"
                    )

    decision_rows = after.get("exception_decisions") or {}
    for business_id in {r.get("exception_decision_id") for r in decision_rows.values()}:
        versions = sorted(
            (
                r
                for r in decision_rows.values()
                if r.get("exception_decision_id") == business_id
            ),
            key=lambda r: r.get("version") or 0,
        )
        base = versions[0]
        preserved = (
            "exception_request_id",
            "exception_request_version",
            "resource_id",
            "employee_id",
            "training_record_id",
            "window_start",
            "window_end",
            "decided_at",
        )
        for row in versions[1:]:
            for field in preserved:
                if row.get(field) != base.get(field):
                    raise ValueError(
                        f"/exception_decisions/{business_id}/{field}: version "
                        f"{row.get('version')} must preserve {base.get(field)!r} from version 1; "
                        "only conditions and status may change"
                    )


# --------------------------------------------------------------------------- #
# Domain helpers
# --------------------------------------------------------------------------- #

def _now(state: SafetyDeskState) -> datetime:
    return _parse_instant(state.current_time, "current_time")


def _today(state: SafetyDeskState) -> date:
    return _to_local(_now(state)).date()


def _req_key(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


def _current_request(state: SafetyDeskState, business_id: str) -> Optional[ExceptionRequest]:
    rows = [
        r for r in state.exception_requests.values() if r.exception_request_id == business_id
    ]
    if not rows:
        return None
    return max(rows, key=lambda r: r.version)


def _current_decision(
    state: SafetyDeskState, business_id: str
) -> Optional[ExceptionDecision]:
    rows = [
        r for r in state.exception_decisions.values() if r.exception_decision_id == business_id
    ]
    if not rows:
        return None
    return max(rows, key=lambda r: r.version)


def _current_decisions(state: SafetyDeskState) -> Dict[str, ExceptionDecision]:
    out: Dict[str, ExceptionDecision] = {}
    for row in state.exception_decisions.values():
        existing = out.get(row.exception_decision_id)
        if existing is None or row.version > existing.version:
            out[row.exception_decision_id] = row
    return out


def _hhmm(text: str) -> tuple:
    hour, minute = text.split(":")
    return int(hour), int(minute)


def _operating_day(resource: ResourceReference, day: date) -> bool:
    return DAY_TOKENS[day.weekday()] in resource.operating_days


def _overlaps(a_start: datetime, a_end: datetime, b_start: datetime, b_end: datetime) -> bool:
    return a_start < b_end and b_start < a_end


def _has_outside_hours_instant(
    resource: ResourceReference, start: datetime, end: datetime
) -> bool:
    day = _to_local(start).date()
    last = _to_local(end).date()
    while day <= last:
        day_start = _local_instant(day, 0, 0)
        next_start = _local_instant(day + timedelta(days=1), 0, 0)
        if _operating_day(resource, day):
            open_h, open_m = _hhmm(resource.opens_at_local)
            close_h, close_m = _hhmm(resource.closes_at_local)
            intervals = [
                (day_start, _local_instant(day, open_h, open_m)),
                (_local_instant(day, close_h, close_m), next_start),
            ]
        else:
            intervals = [(day_start, next_start)]
        for begin, finish in intervals:
            if _overlaps(begin, finish, start, end):
                return True
        day += timedelta(days=1)
    return False


def _has_weekend_instant(start: datetime, end: datetime) -> bool:
    day = _to_local(start).date()
    last = _to_local(end).date()
    while day <= last:
        if day.weekday() >= 5 and _overlaps(
            _local_instant(day, 0, 0),
            _local_instant(day + timedelta(days=1), 0, 0),
            start,
            end,
        ):
            return True
        day += timedelta(days=1)
    return False


def _run_review(state: SafetyDeskState, request: ExceptionRequest) -> dict:
    """Evaluate every evidence, timing and scope gate for one request version."""

    resource = state.resources.get(request.resource_id)
    if resource is None:
        raise _Refusal(
            "UNKNOWN_RESOURCE",
            f"resource_id {request.resource_id!r} is not a shared resource row",
            "resource_id",
        )

    req_start = _parse_instant(request.requested_start, "requested_start")
    req_end = _parse_instant(request.requested_end, "requested_end")
    start_day = _to_local(req_start).date()
    end_day = _to_local(req_end).date()
    now = _now(state)
    reasons: List[str] = []

    record = state.training_records.get(request.training_record_id)
    found = record is not None
    subject_matches = bool(
        found
        and record.employee_id == request.employee_id
        and record.resource_id == request.resource_id
    )
    if found:
        completed = _parse_date(record.completed_on, "completed_on")
        valid_through = _parse_date(record.valid_through, "valid_through")
        training_current = (
            not record.voided and completed <= start_day and valid_through >= end_day
        )
        if resource.requires_energy_control:
            type_qualifying = record.training_type == "LOTO_AUTHORIZED_EMPLOYEE"
        else:
            type_qualifying = True
    else:
        training_current = False
        type_qualifying = False

    if not found:
        reasons.append("TRAINING_RECORD_NOT_FOUND")
    else:
        if not subject_matches:
            reasons.append("TRAINING_SUBJECT_MISMATCH")
        if not training_current:
            reasons.append("TRAINING_NOT_CURRENT")
        if not type_qualifying:
            reasons.append("TRAINING_TYPE_NOT_QUALIFYING")

    loto_id: Optional[str] = None
    if resource.requires_energy_control:
        candidates = [
            row
            for row in state.inspections.values()
            if row.resource_id == request.resource_id
            and not row.voided
            and _parse_date(row.inspected_on, "inspected_on") <= start_day
            and _parse_date(row.next_due, "next_due") >= end_day
        ]
        candidates.sort(
            key=lambda r: (_parse_date(r.inspected_on, "inspected_on"), r.inspection_id),
            reverse=True,
        )
        if candidates:
            loto_id = candidates[0].inspection_id
            loto_current = True
        else:
            loto_current = False
            reasons.append("LOTO_INSPECTION_NOT_CURRENT")
    else:
        loto_current = True

    outside_ok = True
    if request.exception_type in ("AFTER_HOURS_OPERATION", "WEEKEND_OPERATION"):
        outside_ok = _has_outside_hours_instant(resource, req_start, req_end)
        if request.exception_type == "WEEKEND_OPERATION":
            outside_ok = outside_ok and _has_weekend_instant(req_start, req_end)
        if not outside_ok:
            reasons.append("NOT_OUTSIDE_OPERATING_HOURS")

    submitted = _parse_instant(request.submitted_at, "submitted_at")
    non_retroactive = req_start >= submitted and req_end > now
    if not non_retroactive:
        reasons.append("RETROACTIVE_REQUEST")

    within_limit = (req_end - req_start) <= MAX_WINDOW
    if not within_limit:
        reasons.append("WINDOW_TOO_LONG")

    supervisor_valid = (
        request.supervisor_id in state.employees
        and request.supervisor_id != request.employee_id
    )
    if not supervisor_valid:
        reasons.append("SUPERVISOR_INVALID")

    ordered = [code for code in DENIAL_REASONS if code in reasons]
    return {
        "exception_request_id": request.exception_request_id,
        "version": request.version,
        "evaluated_at": state.current_time,
        "eligible": not ordered,
        "denial_reasons": ordered,
        "checks": {
            "request_current": True,
            "training_record_found": found,
            "training_subject_matches": subject_matches,
            "training_type_qualifying": type_qualifying,
            "training_current": training_current,
            "loto_inspection_current": loto_current,
            "outside_operating_hours": outside_ok,
            "non_retroactive": non_retroactive,
            "window_within_limit": within_limit,
            "supervisor_valid": supervisor_valid,
        },
        "resolved_training_record_id": request.training_record_id if found else None,
        "resolved_loto_inspection_id": loto_id,
    }


def _validate_decision_content(
    state: SafetyDeskState,
    request: ExceptionRequest,
    review: dict,
    intended_status: str,
    window_start: datetime,
    window_end: datetime,
    conditions: Optional[str],
) -> List[str]:
    """Shared content rules for a decision draft and an exported ISSUE."""

    now = _now(state)
    req_start = _parse_instant(request.requested_start, "requested_start")
    req_end = _parse_instant(request.requested_end, "requested_end")

    blocking = [
        row
        for row in _current_decisions(state).values()
        if row.exception_request_id == request.exception_request_id
        and row.exception_request_version == request.version
        and row.status != "WITHDRAWN"
    ]
    if blocking:
        row = blocking[0]
        raise _Refusal(
            "DECISION_ALREADY_EXISTS",
            f"{request.exception_request_id} v{request.version} already has decision "
            f"{row.exception_decision_id} v{row.version} with status {row.status}; only a "
            "WITHDRAWN current decision may be replaced",
            "exception_request_id",
        )

    if intended_status == "APPROVED":
        if not review["eligible"]:
            raise _Refusal(
                "REVIEW_NOT_ELIGIBLE",
                f"{request.exception_request_id} v{request.version} fails review: "
                f"{', '.join(review['denial_reasons'])}; record the missing evidence and "
                "re-review before approving",
                "exception_request_id",
            )
        if window_start < req_start or window_end > req_end:
            raise _Refusal(
                "WINDOW_OUTSIDE_REQUEST",
                f"decision window must sit inside the requested window "
                f"{request.requested_start} to {request.requested_end}",
                "window_start",
            )
        if window_start < now:
            raise _Refusal(
                "WINDOW_START_IN_PAST",
                f"window_start {window_start.isoformat()} must not be earlier than current_time "
                f"{state.current_time}",
                "window_start",
            )
        if window_end - window_start > MAX_WINDOW:
            raise _Refusal(
                "WINDOW_TOO_LONG",
                "a decision window may not exceed 12 hours",
                "window_end",
            )
        for row in _current_decisions(state).values():
            if row.status != "APPROVED":
                continue
            if row.employee_id != request.employee_id or row.resource_id != request.resource_id:
                continue
            row_start = _parse_instant(row.window_start, "window_start")
            row_end = _parse_instant(row.window_end, "window_end")
            if row_end <= now:
                continue
            if _overlaps(row_start, row_end, window_start, window_end):
                raise _Refusal(
                    "OVERLAPPING_APPROVAL",
                    f"decision {row.exception_decision_id} v{row.version} is still live for "
                    f"{row.employee_id} on {row.resource_id} over {row.window_start} to "
                    f"{row.window_end}; withdraw it as a new EXD version first",
                    "exception_decision_id",
                )
        return []

    if review["eligible"]:
        raise _Refusal(
            "REVIEW_ELIGIBLE",
            f"{request.exception_request_id} v{request.version} passes every check; a denial "
            "must cite at least one failing reason",
            "exception_request_id",
        )
    if window_start != req_start or window_end != req_end:
        raise _Refusal(
            "DENIAL_WINDOW_MISMATCH",
            "a denied decision must carry the requested window "
            f"{request.requested_start} to {request.requested_end}",
            "window_start",
        )
    if conditions is not None:
        raise _Refusal(
            "DENIED_CONDITIONS_NOT_ALLOWED",
            "conditions must be null on a denied decision",
            "conditions",
        )
    return list(review["denial_reasons"])


def _exc_wire(row: ExceptionRequest) -> dict:
    return {
        "exception_request_id": row.exception_request_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "project_id": row.project_id,
        "site_id": row.site_id,
        "resource_id": row.resource_id,
        "employee_id": row.employee_id,
        "supervisor_id": row.supervisor_id,
        "exception_type": row.exception_type,
        "requested_start": row.requested_start,
        "requested_end": row.requested_end,
        "justification": row.justification,
        "training_record_id": row.training_record_id,
        "status": row.status,
        "submitted_at": row.submitted_at,
    }


def _exd_wire(row: ExceptionDecision) -> dict:
    return {
        "exception_decision_id": row.exception_decision_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "exception_request_id": row.exception_request_id,
        "exception_request_version": row.exception_request_version,
        "resource_id": row.resource_id,
        "employee_id": row.employee_id,
        "training_record_id": row.training_record_id,
        "window_start": row.window_start,
        "window_end": row.window_end,
        "conditions": row.conditions,
        "decided_at": row.decided_at,
        "status": row.status,
    }


def _training_fields(row: TrainingRecord) -> dict:
    return {
        "training_record_id": row.training_record_id,
        "employee_id": row.employee_id,
        "resource_id": row.resource_id,
        "training_type": row.training_type,
        "completed_on": row.completed_on,
        "valid_through": row.valid_through,
        "voided": row.voided,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
    }


def _inspection_fields(row: EnergyControlInspection) -> dict:
    return {
        "inspection_id": row.inspection_id,
        "resource_id": row.resource_id,
        "procedure_reference": row.procedure_reference,
        "inspected_on": row.inspected_on,
        "inspector_employee_id": row.inspector_employee_id,
        "employees_included": list(row.employees_included),
        "findings": row.findings,
        "deviations_corrected": row.deviations_corrected,
        "next_due": row.next_due,
        "voided": row.voided,
        "void_reason": row.void_reason,
        "voided_at": row.voided_at,
    }


def _training_current(row: TrainingRecord, as_of: date) -> bool:
    return (
        not row.voided
        and _parse_date(row.completed_on, "completed_on") <= as_of
        <= _parse_date(row.valid_through, "valid_through")
    )


def _inspection_current(row: EnergyControlInspection, as_of: date) -> bool:
    return (
        not row.voided
        and _parse_date(row.inspected_on, "inspected_on") <= as_of
        <= _parse_date(row.next_due, "next_due")
    )


def _stale_reasons(state: SafetyDeskState, row: ExceptionDecision) -> List[str]:
    if row.status != "APPROVED":
        return []
    reasons: List[str] = []
    start_day = _to_local(_parse_instant(row.window_start, "window_start")).date()
    end_day = _to_local(_parse_instant(row.window_end, "window_end")).date()

    record = state.training_records.get(row.training_record_id)
    if record is None or record.voided:
        reasons.append("TRAINING_RECORD_MISSING_OR_VOIDED")
    elif record.employee_id != row.employee_id or record.resource_id != row.resource_id:
        reasons.append("TRAINING_SUBJECT_MISMATCH")
    elif (
        _parse_date(record.completed_on, "completed_on") > start_day
        or _parse_date(record.valid_through, "valid_through") < end_day
    ):
        reasons.append("TRAINING_NO_LONGER_COVERS_WINDOW")

    resource = state.resources.get(row.resource_id)
    if resource is not None and resource.requires_energy_control:
        inspection = (
            state.inspections.get(row.loto_inspection_id) if row.loto_inspection_id else None
        )
        if inspection is None or inspection.voided:
            reasons.append("LOTO_INSPECTION_MISSING_OR_VOIDED")
        elif _parse_date(inspection.next_due, "next_due") < end_day:
            reasons.append("LOTO_INSPECTION_NO_LONGER_COVERS_WINDOW")
    return reasons


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #

class SafetyDesk:
    """FoundryWorks EHS manager console for Saucon Mill after-hours/resource exceptions."""

    def __init__(self, config: dict) -> None:
        self.config = SafetyDeskState(**config)

    # ------------------------------------------------------------------ #
    # EXC receive edge
    # ------------------------------------------------------------------ #

    @tool
    def import_exception_request(
        self,
        exception_request_id: str,
        version: int,
        supersedes_version: Optional[int],
        project_id: str,
        site_id: str,
        resource_id: str,
        employee_id: str,
        supervisor_id: str,
        exception_type: Literal[
            "AFTER_HOURS_OPERATION", "WEEKEND_OPERATION", "LONE_WORKING"
        ],
        requested_start: DateTimeStr,
        requested_end: DateTimeStr,
        justification: str,
        training_record_id: str,
        status: Literal["SUBMITTED", "CORRECTED", "WITHDRAWN"],
        submitted_at: DateTimeStr,
    ) -> dict:
        """Receive one ShopOffice exception-request (EXC) wire version and store it verbatim.

        Version 1 must be SUBMITTED with a null supersedes_version; a later version must name
        the immediately prior stored version, carry CORRECTED or WITHDRAWN, and keep project,
        site, resource and employee unchanged. An exact duplicate, a non-conforming version
        chain, or a request already WITHDRAWN is refused with no write. An unknown
        training_record_id is accepted as the caller's assertion and disproved by review.

        Args:
            exception_request_id: EXC business ID such as EXC-2026-0031.
            version: Positive integer version; the highest version becomes current.
            supersedes_version: Null on version 1; otherwise the immediately prior version.
            project_id: Shared project ID such as FWP-2026-03; must belong to site_id.
            site_id: Shared site ID; must match the project and resource site.
            resource_id: Shared resource ID such as RES-BAY3; must belong to site_id.
            employee_id: Shared employee ID whose exception is requested.
            supervisor_id: Shared employee ID of the authorizing supervisor.
            exception_type: AFTER_HOURS_OPERATION, WEEKEND_OPERATION or LONE_WORKING.
            requested_start: Timezone-aware ISO 8601 instant; window start inclusive.
            requested_end: Timezone-aware ISO 8601 instant; must be after requested_start.
            justification: Non-empty reason for the exception; reviewed, never re-exported.
            training_record_id: Caller-cited training record ID; may be unknown at import.
            status: SUBMITTED, CORRECTED or WITHDRAWN.
            submitted_at: Timezone-aware submission instant; cannot be after current_time.

        Returns:
            The stored EXC wire object with exactly its 15 wire keys, or an error envelope
            with code DUPLICATE_IMPORT, SUBJECT_KEY_CHANGED or another refusal code.
        """
        try:
            return self._import_exception_request(
                exception_request_id,
                version,
                supersedes_version,
                project_id,
                site_id,
                resource_id,
                employee_id,
                supervisor_id,
                exception_type,
                requested_start,
                requested_end,
                justification,
                training_record_id,
                status,
                submitted_at,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _import_exception_request(
        self,
        exception_request_id: object,
        version: object,
        supersedes_version: object,
        project_id: object,
        site_id: object,
        resource_id: object,
        employee_id: object,
        supervisor_id: object,
        exception_type: object,
        requested_start: object,
        requested_end: object,
        justification: object,
        training_record_id: object,
        status: object,
        submitted_at: object,
    ) -> dict:
        state = self.config
        exc_id = _req_str(exception_request_id, "exception_request_id")
        ver = _req_int(version, "version", 1)
        sup = _opt_int(supersedes_version, "supersedes_version", 0)
        proj = _req_str(project_id, "project_id")
        site = _req_str(site_id, "site_id")
        res = _req_str(resource_id, "resource_id")
        emp = _req_str(employee_id, "employee_id")
        sup_emp = _req_str(supervisor_id, "supervisor_id")
        exc_type = _req_str(exception_type, "exception_type")
        if exc_type not in EXCEPTION_TYPES:
            raise _Refusal(
                "INVALID_EXCEPTION_TYPE",
                f"exception_type must be one of {', '.join(EXCEPTION_TYPES)}",
                "exception_type",
            )
        start_text = _req_str(requested_start, "requested_start")
        end_text = _req_str(requested_end, "requested_end")
        reason_text = _req_str(justification, "justification")
        training_id = _req_str(training_record_id, "training_record_id")
        wire_status = _req_str(status, "status")
        if wire_status not in EXC_STATUSES:
            raise _Refusal(
                "INVALID_STATUS",
                f"status must be one of {', '.join(EXC_STATUSES)}",
                "status",
            )
        submitted_text = _req_str(submitted_at, "submitted_at")

        if site not in state.sites:
            raise _Refusal(
                "UNKNOWN_SITE",
                f"site_id {site!r} is not a shared site row; use one of "
                f"{sorted(state.sites)}",
                "site_id",
            )
        project = state.projects.get(proj)
        if project is None:
            raise _Refusal(
                "UNKNOWN_PROJECT",
                f"project_id {proj!r} is not a shared project row; use one of "
                f"{sorted(state.projects)}",
                "project_id",
            )
        if project.site_id != site:
            raise _Refusal(
                "PROJECT_SITE_MISMATCH",
                f"project {proj} belongs to {project.site_id}, not {site}",
                "project_id",
            )
        resource = state.resources.get(res)
        if resource is None:
            raise _Refusal(
                "UNKNOWN_RESOURCE",
                f"resource_id {res!r} is not a shared resource row; use one of "
                f"{sorted(state.resources)}",
                "resource_id",
            )
        if resource.site_id != site:
            raise _Refusal(
                "RESOURCE_SITE_MISMATCH",
                f"resource {res} belongs to {resource.site_id}, not {site}",
                "resource_id",
            )
        if emp not in state.employees:
            raise _Refusal(
                "UNKNOWN_EMPLOYEE",
                f"employee_id {emp!r} is not a shared employee row; use one of "
                f"{sorted(state.employees)}",
                "employee_id",
            )
        if sup_emp not in state.employees:
            raise _Refusal(
                "UNKNOWN_SUPERVISOR",
                f"supervisor_id {sup_emp!r} is not a shared employee row; use one of "
                f"{sorted(state.employees)}",
                "supervisor_id",
            )

        req_start = _parse_instant(start_text, "requested_start")
        req_end = _parse_instant(end_text, "requested_end")
        submitted = _parse_instant(submitted_text, "submitted_at")
        if req_start >= req_end:
            raise _Refusal(
                "INVALID_WINDOW",
                f"requested_start {start_text} must be earlier than requested_end "
                f"{end_text}",
                "requested_end",
            )
        if submitted > _now(state):
            raise _Refusal(
                "FUTURE_SUBMISSION",
                f"submitted_at {submitted_text} is later than current_time "
                f"{state.current_time}",
                "submitted_at",
            )

        key = _req_key(exc_id, ver)
        if key in state.exception_requests:
            raise _Refusal(
                "DUPLICATE_IMPORT",
                f"{exc_id} version {ver} is already stored; resent identical records are "
                "refused without a write",
                "exception_request_id",
            )

        current = _current_request(state, exc_id)
        if ver == 1:
            if sup is not None:
                raise _Refusal(
                    "INVALID_SUPERSEDES_VERSION",
                    "supersedes_version must be null on version 1",
                    "supersedes_version",
                )
            if wire_status != "SUBMITTED":
                raise _Refusal(
                    "INVALID_STATUS",
                    "version 1 of a request must carry status SUBMITTED",
                    "status",
                )
        else:
            if sup != ver - 1:
                raise _Refusal(
                    "INVALID_SUPERSEDES_VERSION",
                    f"version {ver} must set supersedes_version to {ver - 1}",
                    "supersedes_version",
                )
            prior = state.exception_requests.get(_req_key(exc_id, ver - 1))
            if prior is None:
                raise _Refusal(
                    "PRIOR_VERSION_MISSING",
                    f"{exc_id} version {ver - 1} is not stored; versions must arrive in order",
                    "version",
                )
            if current is not None and current.status == "WITHDRAWN":
                raise _Refusal(
                    "REQUEST_WITHDRAWN",
                    f"{exc_id} v{current.version} is WITHDRAWN and terminal; a new exception "
                    "needs a new request business ID",
                    "exception_request_id",
                )
            if wire_status not in ("CORRECTED", "WITHDRAWN"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "a later request version must carry status CORRECTED or WITHDRAWN",
                    "status",
                )
            changed = [
                field
                for field, new_value, old_value in (
                    ("project_id", proj, prior.project_id),
                    ("site_id", site, prior.site_id),
                    ("resource_id", res, prior.resource_id),
                    ("employee_id", emp, prior.employee_id),
                )
                if new_value != old_value
            ]
            if changed:
                raise _Refusal(
                    "SUBJECT_KEY_CHANGED",
                    f"{exc_id} cannot change {', '.join(changed)} under the same business ID; "
                    "raise a new exception request and withdraw this one",
                    changed[0],
                )

        record = ExceptionRequest(
            exception_request_id=exc_id,
            version=ver,
            supersedes_version=sup,
            project_id=proj,
            site_id=site,
            resource_id=res,
            employee_id=emp,
            supervisor_id=sup_emp,
            exception_type=exc_type,
            requested_start=start_text,
            requested_end=end_text,
            justification=reason_text,
            training_record_id=training_id,
            status=wire_status,
            submitted_at=submitted_text,
        )
        state.exception_requests[key] = record
        return _exc_wire(record)

    # ------------------------------------------------------------------ #
    # Reads
    # ------------------------------------------------------------------ #

    @tool
    def list_exception_requests(
        self,
        exception_request_id: Optional[str] = None,
        version: Optional[int] = None,
        status: Optional[str] = None,
        employee_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        include_history: Optional[bool] = False,
    ) -> dict:
        """List received exception-request versions with their currentness.

        Read-only: no state is written. Filters combine with AND. By default only the highest
        version of each request is returned; a supplied version returns that version even when
        include_history is false.

        Args:
            exception_request_id: Restrict to one EXC business ID.
            version: Restrict to one positive version.
            status: Restrict by SUBMITTED, CORRECTED or WITHDRAWN.
            employee_id: Restrict by the named shared employee ID.
            resource_id: Restrict by the named shared resource ID.
            include_history: False returns current versions only; true returns all versions.

        Returns:
            Object with requests (each stored EXC wire row plus is_current) and total, the
            count of returned rows; use exception_request_id with the current version for
            review or decision work.
        """
        try:
            return self._list_exception_requests(
                exception_request_id, version, status, employee_id, resource_id, include_history
            )
        except _Refusal as exc:
            return exc.envelope()

    def _list_exception_requests(
        self,
        exception_request_id: object,
        version: object,
        status: object,
        employee_id: object,
        resource_id: object,
        include_history: object,
    ) -> dict:
        state = self.config
        exc_filter = (
            _req_str(exception_request_id, "exception_request_id")
            if exception_request_id is not None
            else None
        )
        ver_filter = _opt_int(version, "version", 1)
        status_filter = None
        if status is not None:
            status_filter = _req_str(status, "status")
            if status_filter not in EXC_STATUSES:
                raise _Refusal(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(EXC_STATUSES)}",
                    "status",
                )
        emp_filter = (
            _req_str(employee_id, "employee_id") if employee_id is not None else None
        )
        res_filter = (
            _req_str(resource_id, "resource_id") if resource_id is not None else None
        )
        history = False if include_history is None else _req_bool(include_history, "include_history")

        current_by_id: Dict[str, int] = {}
        for row in state.exception_requests.values():
            existing = current_by_id.get(row.exception_request_id)
            if existing is None or row.version > existing:
                current_by_id[row.exception_request_id] = row.version

        selected = []
        for row in state.exception_requests.values():
            if exc_filter is not None and row.exception_request_id != exc_filter:
                continue
            if ver_filter is not None:
                if row.version != ver_filter:
                    continue
            elif not history and current_by_id.get(row.exception_request_id) != row.version:
                continue
            if status_filter is not None and row.status != status_filter:
                continue
            if emp_filter is not None and row.employee_id != emp_filter:
                continue
            if res_filter is not None and row.resource_id != res_filter:
                continue
            selected.append(row)
        selected.sort(key=lambda r: (r.exception_request_id, r.version))

        rows = []
        for row in selected:
            payload = _exc_wire(row)
            payload["is_current"] = current_by_id.get(row.exception_request_id) == row.version
            rows.append(payload)
        return {"requests": rows, "total": len(rows)}

    @tool
    def list_reference_data(self) -> dict:
        """List the shared reference rows and local vocabularies SafetyDesk uses.

        Read-only. Nothing here is written by any SafetyDesk tool.

        Args:
            None.

        Returns:
            Object with sites, projects, resources (including requires_energy_control and
            operating hours), employees, training_types, exception_types and denial_reasons;
            IDs returned here are the only accepted employee, resource, project and site IDs.
        """
        state = self.config
        return {
            "sites": [
                {
                    "site_id": row.site_id,
                    "name": row.name,
                    "address": row.address,
                    "timezone": row.timezone,
                }
                for row in sorted(state.sites.values(), key=lambda r: r.site_id)
            ],
            "projects": [
                {"project_id": row.project_id, "name": row.name, "site_id": row.site_id}
                for row in sorted(state.projects.values(), key=lambda r: r.project_id)
            ],
            "resources": [
                {
                    "resource_id": row.resource_id,
                    "name": row.name,
                    "site_id": row.site_id,
                    "requires_energy_control": row.requires_energy_control,
                    "operating_days": list(row.operating_days),
                    "opens_at_local": row.opens_at_local,
                    "closes_at_local": row.closes_at_local,
                }
                for row in sorted(state.resources.values(), key=lambda r: r.resource_id)
            ],
            "employees": [
                {
                    "employee_id": row.employee_id,
                    "name": row.name,
                    "title": row.title,
                }
                for row in sorted(state.employees.values(), key=lambda r: r.employee_id)
            ],
            "training_types": list(TRAINING_TYPES),
            "exception_types": list(EXCEPTION_TYPES),
            "denial_reasons": list(DENIAL_REASONS),
        }

    @tool
    def list_safety_evidence(
        self,
        evidence_kind: Optional[str] = None,
        employee_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        as_of: Optional[str] = None,
    ) -> dict:
        """List training and energy-control inspection evidence with currentness.

        Read-only; currentness is computed for the returned copy and never persisted.
        Training is current when unvoided and completed_on <= as_of <= valid_through;
        an inspection is current when unvoided and inspected_on <= as_of <= next_due, all
        America/New_York dates inclusive through the end of the local day.

        Args:
            evidence_kind: TRAINING_RECORD or ENERGY_CONTROL_INSPECTION; omit for both.
            employee_id: Restrict to training records of one shared employee ID.
            resource_id: Restrict to evidence scoped to one shared resource ID.
            as_of: America/New_York date YYYY-MM-DD for currentness; defaults to today.

        Returns:
            Object with evidence (rows carrying evidence_kind, their stored fields and
            is_current) and total, the count of returned rows.
        """
        try:
            return self._list_safety_evidence(evidence_kind, employee_id, resource_id, as_of)
        except _Refusal as exc:
            return exc.envelope()

    def _list_safety_evidence(
        self,
        evidence_kind: object,
        employee_id: object,
        resource_id: object,
        as_of: object,
    ) -> dict:
        state = self.config
        kind = None
        if evidence_kind is not None:
            kind = _req_str(evidence_kind, "evidence_kind")
            if kind not in ("TRAINING_RECORD", "ENERGY_CONTROL_INSPECTION"):
                raise _Refusal(
                    "INVALID_EVIDENCE_KIND",
                    "evidence_kind must be TRAINING_RECORD or ENERGY_CONTROL_INSPECTION",
                    "evidence_kind",
                )
        emp_filter = (
            _req_str(employee_id, "employee_id") if employee_id is not None else None
        )
        res_filter = (
            _req_str(resource_id, "resource_id") if resource_id is not None else None
        )
        day = _today(state) if as_of is None else _parse_date(as_of, "as_of")

        rows: List[dict] = []
        if kind in (None, "TRAINING_RECORD"):
            for row in sorted(state.training_records.values(), key=lambda r: r.training_record_id):
                if emp_filter is not None and row.employee_id != emp_filter:
                    continue
                if res_filter is not None and row.resource_id != res_filter:
                    continue
                payload = {"evidence_kind": "TRAINING_RECORD"}
                payload.update(_training_fields(row))
                payload["is_current"] = _training_current(row, day)
                rows.append(payload)
        if kind in (None, "ENERGY_CONTROL_INSPECTION") and emp_filter is None:
            for row in sorted(state.inspections.values(), key=lambda r: r.inspection_id):
                if res_filter is not None and row.resource_id != res_filter:
                    continue
                payload = {"evidence_kind": "ENERGY_CONTROL_INSPECTION"}
                payload.update(_inspection_fields(row))
                payload["is_current"] = _inspection_current(row, day)
                rows.append(payload)
        return {"evidence": rows, "total": len(rows)}

    @tool
    def list_exception_decisions(
        self,
        exception_decision_id: Optional[str] = None,
        version: Optional[int] = None,
        exception_request_id: Optional[str] = None,
        employee_id: Optional[str] = None,
        resource_id: Optional[str] = None,
        status: Optional[str] = None,
        include_history: Optional[bool] = False,
    ) -> dict:
        """List exported exception decisions with lapse and stale-evidence flags.

        Read-only; expiry and staleness are computed on the returned copy, never persisted.
        By default only the highest version of each decision is returned.

        Args:
            exception_decision_id: Restrict to one EXD business ID.
            version: Restrict to one positive version.
            exception_request_id: Restrict by the cited EXC business ID.
            employee_id: Restrict by the named shared employee ID.
            resource_id: Restrict by the named shared resource ID.
            status: APPROVED, DENIED, EXPIRED or WITHDRAWN.
            include_history: False returns current versions only; true returns all versions.

        Returns:
            Object with decisions (each EXD wire row plus is_current, window_elapsed,
            requires_expiry, denial_reasons, stale_reasons, loto_inspection_id and
            review_evaluated_at) and total; requires_expiry marks approvals to EXPIRE.
        """
        try:
            return self._list_exception_decisions(
                exception_decision_id,
                version,
                exception_request_id,
                employee_id,
                resource_id,
                status,
                include_history,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _list_exception_decisions(
        self,
        exception_decision_id: object,
        version: object,
        exception_request_id: object,
        employee_id: object,
        resource_id: object,
        status: object,
        include_history: object,
    ) -> dict:
        state = self.config
        id_filter = (
            _req_str(exception_decision_id, "exception_decision_id")
            if exception_decision_id is not None
            else None
        )
        ver_filter = _opt_int(version, "version", 1)
        req_filter = (
            _req_str(exception_request_id, "exception_request_id")
            if exception_request_id is not None
            else None
        )
        emp_filter = (
            _req_str(employee_id, "employee_id") if employee_id is not None else None
        )
        res_filter = (
            _req_str(resource_id, "resource_id") if resource_id is not None else None
        )
        status_filter = None
        if status is not None:
            status_filter = _req_str(status, "status")
            if status_filter not in ("APPROVED", "DENIED", "EXPIRED", "WITHDRAWN"):
                raise _Refusal(
                    "INVALID_STATUS",
                    "status must be APPROVED, DENIED, EXPIRED or WITHDRAWN",
                    "status",
                )
        history = False if include_history is None else _req_bool(include_history, "include_history")

        current = _current_decisions(state)
        now = _now(state)

        selected = []
        for row in state.exception_decisions.values():
            if id_filter is not None and row.exception_decision_id != id_filter:
                continue
            if ver_filter is not None:
                if row.version != ver_filter:
                    continue
            elif not history:
                live = current.get(row.exception_decision_id)
                if live is None or live.version != row.version:
                    continue
            if req_filter is not None and row.exception_request_id != req_filter:
                continue
            if emp_filter is not None and row.employee_id != emp_filter:
                continue
            if res_filter is not None and row.resource_id != res_filter:
                continue
            if status_filter is not None and row.status != status_filter:
                continue
            selected.append(row)
        selected.sort(key=lambda r: (r.exception_decision_id, r.version))

        rows = []
        for row in selected:
            is_current = (
                current.get(row.exception_decision_id) is not None
                and current[row.exception_decision_id].version == row.version
            )
            elapsed = now > _parse_instant(row.window_end, "window_end")
            payload = _exd_wire(row)
            payload["is_current"] = is_current
            payload["window_elapsed"] = elapsed
            payload["requires_expiry"] = bool(
                is_current and row.status == "APPROVED" and elapsed
            )
            payload["denial_reasons"] = list(row.denial_reasons)
            payload["stale_reasons"] = _stale_reasons(state, row) if is_current else []
            payload["loto_inspection_id"] = row.loto_inspection_id
            payload["review_evaluated_at"] = row.review_evaluated_at
            rows.append(payload)
        return {"decisions": rows, "total": len(rows)}

    # ------------------------------------------------------------------ #
    # Evidence maintenance
    # ------------------------------------------------------------------ #

    @tool
    def record_training_completion(
        self,
        employee_id: str,
        resource_id: str,
        training_type: Literal[
            "LOTO_AUTHORIZED_EMPLOYEE",
            "LOTO_AFFECTED_EMPLOYEE",
            "LOTO_PERIODIC_INSPECTOR",
        ],
        completed_on: str,
        valid_through: str,
    ) -> dict:
        """Record SafetyDesk-owned LOTO training evidence for one employee and resource.

        Creates a new unvoided training record with the next TRN-2026-#### identifier; there
        is no edit tool, so a mistaken entry is retired with void_safety_evidence.
        valid_through is FoundryWorks' local annual-refresher policy, not an OSHA expiry, and
        the record is evidence rather than work authorization.

        Args:
            employee_id: Shared employee ID who completed the training.
            resource_id: Shared resource ID the training is scoped to.
            training_type: LOTO_AUTHORIZED_EMPLOYEE, LOTO_AFFECTED_EMPLOYEE or
                LOTO_PERIODIC_INSPECTOR.
            completed_on: America/New_York completion date YYYY-MM-DD; not after today.
            valid_through: America/New_York date YYYY-MM-DD, inclusive to end of local day;
                must be on or after completed_on.

        Returns:
            The new training record with its training_record_id, stored fields and
            is_current; cite training_record_id on an exception request that relies on it.
        """
        try:
            return self._record_training_completion(
                employee_id, resource_id, training_type, completed_on, valid_through
            )
        except _Refusal as exc:
            return exc.envelope()

    def _record_training_completion(
        self,
        employee_id: object,
        resource_id: object,
        training_type: object,
        completed_on: object,
        valid_through: object,
    ) -> dict:
        state = self.config
        emp = _req_str(employee_id, "employee_id")
        res = _req_str(resource_id, "resource_id")
        kind = _req_str(training_type, "training_type")
        if kind not in TRAINING_TYPES:
            raise _Refusal(
                "INVALID_TRAINING_TYPE",
                f"training_type must be one of {', '.join(TRAINING_TYPES)}",
                "training_type",
            )
        completed_text = _req_str(completed_on, "completed_on")
        valid_text = _req_str(valid_through, "valid_through")
        completed = _parse_date(completed_text, "completed_on")
        valid = _parse_date(valid_text, "valid_through")

        if emp not in state.employees:
            raise _Refusal(
                "UNKNOWN_EMPLOYEE",
                f"employee_id {emp!r} is not a shared employee row; use one of "
                f"{sorted(state.employees)}",
                "employee_id",
            )
        if res not in state.resources:
            raise _Refusal(
                "UNKNOWN_RESOURCE",
                f"resource_id {res!r} is not a shared resource row; use one of "
                f"{sorted(state.resources)}",
                "resource_id",
            )
        today = _today(state)
        if completed > today:
            raise _Refusal(
                "FUTURE_COMPLETION",
                f"completed_on {completed_text} is after the current local date "
                f"{today.isoformat()}",
                "completed_on",
            )
        if completed > valid:
            raise _Refusal(
                "INVALID_VALIDITY",
                f"valid_through {valid_text} must be on or after completed_on "
                f"{completed_text}",
                "valid_through",
            )

        year = _to_local(_now(state)).year
        new_id, new_seq = _alloc(
            "TRN", year, state.training_seq, set(state.training_records.keys())
        )
        record = TrainingRecord(
            training_record_id=new_id,
            employee_id=emp,
            resource_id=res,
            training_type=kind,
            completed_on=completed_text,
            valid_through=valid_text,
        )
        state.training_records[new_id] = record
        state.training_seq = new_seq
        payload = _training_fields(record)
        payload["is_current"] = _training_current(record, today)
        return payload

    @tool
    def record_energy_control_inspection(
        self,
        resource_id: str,
        procedure_reference: str,
        inspected_on: str,
        inspector_employee_id: str,
        employees_included: List[str],
        findings: str,
        deviations_corrected: bool,
    ) -> dict:
        """Record the annual periodic inspection certification for a resource's LOTO procedure.

        The certification is evidence about the procedure on the resource, not permission for
        any person to work. The inspector must be a shared employee whose ID is absent from
        employees_included, which must list at least one reviewed authorized employee.
        next_due is computed as inspected_on plus 12 calendar months, America/New_York.

        Args:
            resource_id: Shared resource ID that requires energy control.
            procedure_reference: Procedure identifier or title reviewed.
            inspected_on: America/New_York inspection date YYYY-MM-DD; not after today.
            inspector_employee_id: Shared employee ID of the inspector.
            employees_included: Non-empty unique shared employee IDs whose authorized-employee
                duties were reviewed with the inspector.
            findings: Recorded findings, including any deviations found.
            deviations_corrected: True when deviations were corrected before certification.

        Returns:
            The new inspection record with inspection_id, stored fields, computed next_due and
            is_current; a current inspection clears the LOTO gate for that resource.
        """
        try:
            return self._record_energy_control_inspection(
                resource_id,
                procedure_reference,
                inspected_on,
                inspector_employee_id,
                employees_included,
                findings,
                deviations_corrected,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _record_energy_control_inspection(
        self,
        resource_id: object,
        procedure_reference: object,
        inspected_on: object,
        inspector_employee_id: object,
        employees_included: object,
        findings: object,
        deviations_corrected: object,
    ) -> dict:
        state = self.config
        res = _req_str(resource_id, "resource_id")
        procedure = _req_str(procedure_reference, "procedure_reference")
        inspected_text = _req_str(inspected_on, "inspected_on")
        inspected = _parse_date(inspected_text, "inspected_on")
        inspector = _req_str(inspector_employee_id, "inspector_employee_id")
        finding_text = _req_str(findings, "findings")
        corrected = _req_bool(deviations_corrected, "deviations_corrected")
        if not isinstance(employees_included, list):
            raise _Refusal(
                "INVALID_FIELD_TYPE",
                "employees_included must be an array of shared employee IDs",
                "employees_included",
            )
        included: List[str] = []
        for index, value in enumerate(employees_included):
            included.append(_req_str(value, f"employees_included[{index}]"))

        resource = state.resources.get(res)
        if resource is None:
            raise _Refusal(
                "UNKNOWN_RESOURCE",
                f"resource_id {res!r} is not a shared resource row; use one of "
                f"{sorted(state.resources)}",
                "resource_id",
            )
        if not resource.requires_energy_control:
            raise _Refusal(
                "RESOURCE_NOT_ENERGY_CONTROL",
                f"resource {res} has no hazardous-energy procedure "
                "(requires_energy_control is false); an inspection cannot be recorded for it",
                "resource_id",
            )
        if inspector not in state.employees:
            raise _Refusal(
                "UNKNOWN_EMPLOYEE",
                f"inspector_employee_id {inspector!r} is not a shared employee row; use one of "
                f"{sorted(state.employees)}",
                "inspector_employee_id",
            )
        if not included:
            raise _Refusal(
                "EMPTY_INCLUDED_EMPLOYEES",
                "employees_included must list at least one authorized employee whose duties "
                "were reviewed",
                "employees_included",
            )
        if len(set(included)) != len(included):
            raise _Refusal(
                "DUPLICATE_INCLUDED_EMPLOYEE",
                f"employees_included must be unique; got {included}",
                "employees_included",
            )
        for emp in included:
            if emp not in state.employees:
                raise _Refusal(
                    "UNKNOWN_EMPLOYEE",
                    f"employees_included entry {emp!r} is not a shared employee row; use IDs "
                    f"from {sorted(state.employees)}",
                    "employees_included",
                )
        if inspector in included:
            raise _Refusal(
                "INSPECTOR_INCLUDED",
                f"the inspector {inspector} must not review their own authorized-employee "
                "duties; remove that ID from employees_included",
                "employees_included",
            )
        today = _today(state)
        if inspected > today:
            raise _Refusal(
                "FUTURE_INSPECTION",
                f"inspected_on {inspected_text} is after the current local date "
                f"{today.isoformat()}",
                "inspected_on",
            )

        due_text = _add_months(inspected, 12).isoformat()
        year = _to_local(_now(state)).year
        new_id, new_seq = _alloc(
            "ECP", year, state.inspection_seq, set(state.inspections.keys())
        )
        record = EnergyControlInspection(
            inspection_id=new_id,
            resource_id=res,
            procedure_reference=procedure,
            inspected_on=inspected_text,
            inspector_employee_id=inspector,
            employees_included=included,
            findings=finding_text,
            deviations_corrected=corrected,
            next_due=due_text,
        )
        state.inspections[new_id] = record
        state.inspection_seq = new_seq
        payload = _inspection_fields(record)
        payload["is_current"] = _inspection_current(record, today)
        return payload

    @tool
    def void_safety_evidence(
        self,
        evidence_kind: Literal["TRAINING_RECORD", "ENERGY_CONTROL_INSPECTION"],
        evidence_id: str,
        reason: str,
    ) -> dict:
        """Retire mistaken training or inspection evidence without deleting its history.

        The record stays readable with voided=true, so it can no longer support a new
        approval. Decisions already exported keep their stored training_record_id and show up
        as stale through list_exception_decisions; no EXD wire is rewritten.

        Args:
            evidence_kind: TRAINING_RECORD or ENERGY_CONTROL_INSPECTION.
            evidence_id: The TRN-2026-#### or ECP-2026-#### identifier to retire.
            reason: Non-empty explanation for retiring the evidence.

        Returns:
            The updated evidence row with evidence_kind, its stored identifier and fields,
            voided=true, the recorded void_reason and voided_at, and is_current=false.
        """
        try:
            return self._void_safety_evidence(evidence_kind, evidence_id, reason)
        except _Refusal as exc:
            return exc.envelope()

    def _void_safety_evidence(
        self, evidence_kind: object, evidence_id: object, reason: object
    ) -> dict:
        state = self.config
        kind = _req_str(evidence_kind, "evidence_kind")
        if kind not in ("TRAINING_RECORD", "ENERGY_CONTROL_INSPECTION"):
            raise _Refusal(
                "INVALID_EVIDENCE_KIND",
                "evidence_kind must be TRAINING_RECORD or ENERGY_CONTROL_INSPECTION",
                "evidence_kind",
            )
        identifier = _req_str(evidence_id, "evidence_id")
        void_reason = _req_str(reason, "reason")

        if kind == "TRAINING_RECORD":
            record = state.training_records.get(identifier)
            if record is None:
                raise _Refusal(
                    "EVIDENCE_NOT_FOUND",
                    f"no training record {identifier} exists; list_safety_evidence shows the "
                    "stored TRN IDs",
                    "evidence_id",
                )
            if record.voided:
                raise _Refusal(
                    "ALREADY_VOIDED",
                    f"training record {identifier} was already voided "
                    f"({record.void_reason!r} at {record.voided_at})",
                    "evidence_id",
                )
            update = record.model_copy(
                update={
                    "voided": True,
                    "void_reason": void_reason,
                    "voided_at": state.current_time,
                }
            )
            update = TrainingRecord(**update.model_dump())
            state.training_records[identifier] = update
            payload = {"evidence_kind": "TRAINING_RECORD"}
            payload.update(_training_fields(update))
            payload["is_current"] = False
            return payload

        record = state.inspections.get(identifier)
        if record is None:
            raise _Refusal(
                "EVIDENCE_NOT_FOUND",
                f"no energy-control inspection {identifier} exists; list_safety_evidence "
                "shows the stored ECP IDs",
                "evidence_id",
            )
        if record.voided:
            raise _Refusal(
                "ALREADY_VOIDED",
                f"inspection {identifier} was already voided "
                f"({record.void_reason!r} at {record.voided_at})",
                "evidence_id",
            )
        update = record.model_copy(
            update={
                "voided": True,
                "void_reason": void_reason,
                "voided_at": state.current_time,
            }
        )
        update = EnergyControlInspection(**update.model_dump())
        state.inspections[identifier] = update
        payload = {"evidence_kind": "ENERGY_CONTROL_INSPECTION"}
        payload.update(_inspection_fields(update))
        payload["is_current"] = False
        return payload

    # ------------------------------------------------------------------ #
    # Review and decision drafting
    # ------------------------------------------------------------------ #

    @tool
    def review_exception_request(self, exception_request_id: str, version: int) -> dict:
        """Preflight a current exception request against every evidence and timing gate.

        Read-only: nothing is written and no decision exists afterwards. Refuses when the
        version is missing, is not the current highest version, or the current version is
        WITHDRAWN. All instants are compared exactly; currentness dates are America/New_York
        calendar dates inclusive through end of day.

        Args:
            exception_request_id: EXC business ID to review.
            version: Exact positive request version; must be current and not WITHDRAWN.

        Returns:
            Review object with eligible, denial_reasons (documented codes), the checks map,
            resolved_training_record_id, resolved_loto_inspection_id and evaluated_at; feed an
            eligible request into prepare_exception_decision for approval.
        """
        try:
            return self._review_exception_request(exception_request_id, version)
        except _Refusal as exc:
            return exc.envelope()

    def _review_exception_request(self, exception_request_id: object, version: object) -> dict:
        state = self.config
        exc_id = _req_str(exception_request_id, "exception_request_id")
        ver = _req_int(version, "version", 1)
        request = state.exception_requests.get(_req_key(exc_id, ver))
        if request is None:
            current = _current_request(state, exc_id)
            hint = (
                f"the current version is {current.version} ({current.status})"
                if current is not None
                else f"no versions of {exc_id} are stored"
            )
            raise _Refusal(
                "REQUEST_NOT_FOUND",
                f"no stored version {ver} of {exc_id}; {hint}",
                "exception_request_id",
            )
        current = _current_request(state, exc_id)
        if current is None or current.version != ver:
            raise _Refusal(
                "REQUEST_VERSION_NOT_CURRENT",
                f"{exc_id} v{ver} is not current"
                + (f"; version {current.version} is" if current is not None else ""),
                "version",
            )
        if request.status == "WITHDRAWN":
            raise _Refusal(
                "REQUEST_WITHDRAWN",
                f"{exc_id} v{ver} is WITHDRAWN; no review or decision may cite it",
                "version",
            )
        return _run_review(state, request)

    @tool
    def prepare_exception_decision(
        self,
        exception_request_id: str,
        exception_request_version: int,
        intended_status: Literal["APPROVED", "DENIED"],
        window_start: DateTimeStr,
        window_end: DateTimeStr,
        conditions: Optional[str],
        draft_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent decision draft after re-running the request review.

        No EXD is exported. APPROVED requires an eligible review, a window inside the requested
        window, window_start not before current_time, at most 12 hours, and no live overlapping
        approval for the same employee and resource. DENIED requires an ineligible review, the
        exact requested window and null conditions. A request version may carry only one
        current decision, and only a WITHDRAWN one may be replaced.

        Args:
            exception_request_id: Current EXC business ID the draft will cite.
            exception_request_version: Current EXC version the draft will cite.
            intended_status: APPROVED or DENIED.
            window_start: Timezone-aware ISO 8601 instant for the proposed window start.
            window_end: Timezone-aware ISO 8601 instant for the proposed window end.
            conditions: Execution controls for an APPROVED draft, or null when none; must be
                null for DENIED and may not be blank.
            draft_id: Existing DRF-2026-#### draft to edit; omit to create a new draft.

        Returns:
            The stored draft with draft_id, cited request version, employee, resource, training
            record, window, conditions, denial_reasons, loto_inspection_id and
            review_evaluated_at; pass draft_id to export_exception_decision ISSUE.
        """
        try:
            return self._prepare_exception_decision(
                draft_id,
                exception_request_id,
                exception_request_version,
                intended_status,
                window_start,
                window_end,
                conditions,
            )
        except _Refusal as exc:
            return exc.envelope()

    def _prepare_exception_decision(
        self,
        draft_id: object,
        exception_request_id: object,
        exception_request_version: object,
        intended_status: object,
        window_start: object,
        window_end: object,
        conditions: object,
    ) -> dict:
        state = self.config
        exc_id = _req_str(exception_request_id, "exception_request_id")
        ver = _req_int(exception_request_version, "exception_request_version", 1)
        status_value = _req_str(intended_status, "intended_status")
        if status_value not in ("APPROVED", "DENIED"):
            raise _Refusal(
                "INVALID_INTENDED_STATUS",
                "intended_status must be APPROVED or DENIED",
                "intended_status",
            )
        start_text = _req_str(window_start, "window_start")
        end_text = _req_str(window_end, "window_end")
        ws = _parse_instant(start_text, "window_start")
        we = _parse_instant(end_text, "window_end")
        if ws >= we:
            raise _Refusal(
                "INVALID_WINDOW",
                f"window_start {start_text} must be earlier than window_end {end_text}",
                "window_end",
            )
        conditions_value: Optional[str] = None
        if conditions is not None:
            conditions_value = _req_str(conditions, "conditions")
        if status_value == "DENIED" and conditions_value is not None:
            raise _Refusal(
                "DENIED_CONDITIONS_NOT_ALLOWED",
                "conditions must be null on a denied decision",
                "conditions",
            )

        draft_key: Optional[str] = None
        if draft_id is not None:
            existing_draft_id = _req_str(draft_id, "draft_id")
            draft = state.drafts.get(existing_draft_id)
            if draft is None:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"no decision draft {existing_draft_id} exists; omit draft_id to create one",
                    "draft_id",
                )
            if draft.exception_request_id != exc_id:
                raise _Refusal(
                    "DRAFT_REQUEST_MISMATCH",
                    f"draft {existing_draft_id} cites {draft.exception_request_id}; edit it "
                    f"only for that request or discard it and start a new draft for {exc_id}",
                    "draft_id",
                )
            draft_key = existing_draft_id
        else:
            for other in state.drafts.values():
                if other.exception_request_id == exc_id:
                    raise _Refusal(
                        "DRAFT_ALREADY_EXISTS",
                        f"draft {other.draft_id} already exists for {exc_id}; pass that "
                        "draft_id to edit it or discard it first",
                        "exception_request_id",
                    )

        request = state.exception_requests.get(_req_key(exc_id, ver))
        if request is None:
            raise _Refusal(
                "REQUEST_NOT_FOUND",
                f"no stored version {ver} of {exc_id}",
                "exception_request_id",
            )
        current = _current_request(state, exc_id)
        if current is None or current.version != ver:
            raise _Refusal(
                "REQUEST_VERSION_NOT_CURRENT",
                f"{exc_id} v{ver} is not current"
                + (f"; rebuild the draft against version {current.version}" if current else ""),
                "exception_request_version",
            )
        if request.status == "WITHDRAWN":
            raise _Refusal(
                "REQUEST_WITHDRAWN",
                f"{exc_id} v{ver} is WITHDRAWN; no decision may cite it",
                "exception_request_version",
            )

        review = _run_review(state, request)
        denial_reasons = _validate_decision_content(
            state,
            request,
            review,
            status_value,
            ws,
            we,
            conditions_value if status_value == "APPROVED" else None,
        )

        if draft_key is None:
            year = _to_local(_now(state)).year
            new_id, new_seq = _alloc("DRF", year, state.draft_seq, set(state.drafts.keys()))
        else:
            new_id, new_seq = draft_key, state.draft_seq

        draft = ExceptionDecisionDraft(
            draft_id=new_id,
            exception_request_id=exc_id,
            exception_request_version=ver,
            resource_id=request.resource_id,
            employee_id=request.employee_id,
            training_record_id=request.training_record_id,
            intended_status=status_value,
            window_start=start_text,
            window_end=end_text,
            conditions=conditions_value if status_value == "APPROVED" else None,
            denial_reasons=denial_reasons,
            loto_inspection_id=review["resolved_loto_inspection_id"],
            review_evaluated_at=state.current_time,
        )
        state.drafts[new_id] = draft
        state.draft_seq = new_seq
        return draft.model_dump()

    @tool
    def discard_decision_draft(self, draft_id: str) -> dict:
        """Delete an unsent decision draft so mistaken data can never be exported.

        Exported decisions are unaffected; only the local draft is removed.

        Args:
            draft_id: The DRF-2026-#### draft to delete.

        Returns:
            Object with draft_id and discarded=true.
        """
        try:
            identifier = _req_str(draft_id, "draft_id")
            if identifier not in self.config.drafts:
                raise _Refusal(
                    "DRAFT_NOT_FOUND",
                    f"no decision draft {identifier} exists",
                    "draft_id",
                )
            del self.config.drafts[identifier]
            return {"draft_id": identifier, "discarded": True}
        except _Refusal as exc:
            return exc.envelope()

    # ------------------------------------------------------------------ #
    # EXD produce edge
    # ------------------------------------------------------------------ #

    @tool
    def export_exception_decision(
        self,
        action: Literal["ISSUE", "WITHDRAW", "EXPIRE", "CORRECT_CONDITIONS"],
        draft_id: Optional[str] = None,
        exception_decision_id: Optional[str] = None,
        conditions: Optional[str] = None,
    ) -> dict:
        """Produce one SafetyDesk-to-ShopOffice exception-decision (EXD) wire version.

        ISSUE exports APPROVED or DENIED from an unsent draft, re-running every review gate and
        creating version 1 with decided_at set to current_time. WITHDRAW, EXPIRE and
        CORRECT_CONDITIONS create a higher version of a current APPROVED decision, preserving
        decided_at, window, conditions and all wire values except the one being changed.
        EXPIRE is accepted only once current_time is strictly after window_end;
        CORRECT_CONDITIONS only while current_time is not after window_end. DENIED, EXPIRED and
        WITHDRAWN versions are terminal and cannot be withdrawn, expired or corrected.

        Args:
            action: ISSUE, WITHDRAW, EXPIRE or CORRECT_CONDITIONS.
            draft_id: Required for ISSUE; the unsent DRF-2026-#### draft to export.
            exception_decision_id: Required for WITHDRAW, EXPIRE and CORRECT_CONDITIONS.
            conditions: Required for CORRECT_CONDITIONS; new execution controls, or null to
                clear them.

        Returns:
            Exactly the 13-key EXD wire: exception_decision_id, version,
            supersedes_version, exception_request_id, exception_request_version, resource_id,
            employee_id, training_record_id, window_start, window_end, conditions,
            decided_at, status.
        """
        try:
            return self._export_exception_decision(
                action, draft_id, exception_decision_id, conditions
            )
        except _Refusal as exc:
            return exc.envelope()

    def _export_exception_decision(
        self,
        action: object,
        draft_id: object,
        exception_decision_id: object,
        conditions: object,
    ) -> dict:
        state = self.config
        action_value = _req_str(action, "action")
        if action_value not in ("ISSUE", "WITHDRAW", "EXPIRE", "CORRECT_CONDITIONS"):
            raise _Refusal(
                "INVALID_ACTION",
                "action must be ISSUE, WITHDRAW, EXPIRE or CORRECT_CONDITIONS",
                "action",
            )
        conditions_value: Optional[str] = None
        if conditions is not None:
            conditions_value = _req_str(conditions, "conditions")

        if action_value == "ISSUE":
            return self._issue_decision(draft_id, exception_decision_id, conditions_value)
        return self._revise_decision(
            action_value, draft_id, exception_decision_id, conditions_value
        )

    def _issue_decision(
        self, draft_id: object, exception_decision_id: object, conditions: Optional[str]
    ) -> dict:
        state = self.config
        if draft_id is None:
            raise _Refusal(
                "MISSING_DRAFT_ID",
                "ISSUE requires the draft_id of an unsent decision draft",
                "draft_id",
            )
        identifier = _req_str(draft_id, "draft_id")
        if exception_decision_id is not None:
            raise _Refusal(
                "UNEXPECTED_DECISION_ID",
                "ISSUE creates a new decision and must not name an exception_decision_id",
                "exception_decision_id",
            )
        if conditions is not None:
            raise _Refusal(
                "UNEXPECTED_CONDITIONS",
                "ISSUE takes conditions from the draft; omit the conditions parameter",
                "conditions",
            )
        draft = state.drafts.get(identifier)
        if draft is None:
            raise _Refusal(
                "DRAFT_NOT_FOUND",
                f"no decision draft {identifier} exists",
                "draft_id",
            )
        request = _current_request(state, draft.exception_request_id)
        if request is None or request.version != draft.exception_request_version:
            raise _Refusal(
                "STALE_DRAFT",
                f"draft {identifier} cites {draft.exception_request_id} "
                f"v{draft.exception_request_version}, which is no longer current"
                + (
                    f" (current version is {request.version}); rebuild the draft"
                    if request is not None
                    else ""
                ),
                "draft_id",
            )
        if request.status == "WITHDRAWN":
            raise _Refusal(
                "REQUEST_WITHDRAWN",
                f"{request.exception_request_id} v{request.version} is WITHDRAWN; no decision "
                "may cite it",
                "draft_id",
            )

        review = _run_review(state, request)
        ws = _parse_instant(draft.window_start, "window_start")
        we = _parse_instant(draft.window_end, "window_end")
        denial_reasons = _validate_decision_content(
            state,
            request,
            review,
            draft.intended_status,
            ws,
            we,
            draft.conditions,
        )

        year = _to_local(_now(state)).year
        new_id, new_seq = _alloc(
            "EXD",
            year,
            state.decision_seq,
            {row.exception_decision_id for row in state.exception_decisions.values()},
        )
        decision = ExceptionDecision(
            exception_decision_id=new_id,
            version=1,
            supersedes_version=None,
            exception_request_id=request.exception_request_id,
            exception_request_version=request.version,
            resource_id=request.resource_id,
            employee_id=request.employee_id,
            training_record_id=request.training_record_id,
            window_start=draft.window_start,
            window_end=draft.window_end,
            conditions=draft.conditions,
            decided_at=state.current_time,
            status=draft.intended_status,
            denial_reasons=denial_reasons,
            loto_inspection_id=review["resolved_loto_inspection_id"],
            review_evaluated_at=state.current_time,
        )
        state.exception_decisions[_req_key(new_id, 1)] = decision
        state.decision_seq = new_seq
        del state.drafts[identifier]
        return _exd_wire(decision)

    def _revise_decision(
        self,
        action: str,
        draft_id: object,
        exception_decision_id: object,
        conditions: Optional[str],
    ) -> dict:
        state = self.config
        if exception_decision_id is None:
            raise _Refusal(
                "MISSING_DECISION_ID",
                f"{action} requires the exception_decision_id of a current APPROVED decision",
                "exception_decision_id",
            )
        identifier = _req_str(exception_decision_id, "exception_decision_id")
        if draft_id is not None:
            raise _Refusal(
                "UNEXPECTED_DRAFT_ID",
                f"{action} revises an exported decision and must not name a draft_id",
                "draft_id",
            )
        if action in ("WITHDRAW", "EXPIRE") and conditions is not None:
            raise _Refusal(
                "UNEXPECTED_CONDITIONS",
                f"{action} preserves the existing conditions; conditions may be changed only "
                "with CORRECT_CONDITIONS",
                "conditions",
            )

        current = _current_decision(state, identifier)
        if current is None:
            raise _Refusal(
                "DECISION_NOT_FOUND",
                f"no exception decision {identifier} has been exported",
                "exception_decision_id",
            )
        if current.status != "APPROVED":
            raise _Refusal(
                "DECISION_TERMINAL",
                f"decision {identifier} v{current.version} has status {current.status}, which is "
                "terminal for that version; a new exception needs a new request and decision",
                "exception_decision_id",
            )

        now = _now(state)
        window_end = _parse_instant(current.window_end, "window_end")
        if action == "WITHDRAW":
            new_status = "WITHDRAWN"
            new_conditions = current.conditions
        elif action == "EXPIRE":
            if not now > window_end:
                raise _Refusal(
                    "NOT_YET_EXPIRED",
                    f"current_time {state.current_time} must be strictly after window_end "
                    f"{current.window_end} before the decision may be recorded EXPIRED",
                    "exception_decision_id",
                )
            new_status = "EXPIRED"
            new_conditions = current.conditions
        else:
            if now > window_end:
                raise _Refusal(
                    "WINDOW_ELAPSED",
                    f"current_time {state.current_time} is after window_end {current.window_end}; "
                    "conditions can no longer be corrected, record EXPIRE instead",
                    "exception_decision_id",
                )
            new_status = "APPROVED"
            new_conditions = conditions

        new_version = current.version + 1
        revision = ExceptionDecision(
            exception_decision_id=current.exception_decision_id,
            version=new_version,
            supersedes_version=current.version,
            exception_request_id=current.exception_request_id,
            exception_request_version=current.exception_request_version,
            resource_id=current.resource_id,
            employee_id=current.employee_id,
            training_record_id=current.training_record_id,
            window_start=current.window_start,
            window_end=current.window_end,
            conditions=new_conditions,
            decided_at=current.decided_at,
            status=new_status,
            denial_reasons=[] if new_status != "DENIED" else list(current.denial_reasons),
            loto_inspection_id=current.loto_inspection_id,
            review_evaluated_at=current.review_evaluated_at,
        )
        state.exception_decisions[_req_key(identifier, new_version)] = revision
        return _exd_wire(revision)


# --------------------------------------------------------------------------- #
# Runtime hook
# --------------------------------------------------------------------------- #

def advance(state: dict, new_time: str) -> dict:
    """Runtime hook: adopt the new current_time.

    No time-driven domain transition is persisted here: an approval lapses at window_end and is
    recorded as EXPIRED only through export_exception_decision, which is checked against the
    advanced clock.
    """

    updated = dict(state)
    updated["current_time"] = new_time
    return updated


DATABASE_SCHEMA = [
    EmployeeReference,
    SiteReference,
    ProjectReference,
    ResourceReference,
    TrainingRecord,
    EnergyControlInspection,
    ExceptionRequest,
    ExceptionDecisionDraft,
    ExceptionDecision,
    SafetyDeskState,
]

TOOL_CLASS = SafetyDesk
