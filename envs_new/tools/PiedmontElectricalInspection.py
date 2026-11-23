"""Piedmont Electrical Inspection - third-party electrical inspection desk.

Athens Solarize 2026 rooftop-PV program, site SITE-ATH-118, Athens, Clarke County,
Georgia.  The desk imports the building department's versioned permit decisions and
the installer's versioned inspection requests, records on-site examinations and
exports versioned PASS / FAIL / VOID inspection reports to AthensSolarWorks and
NorthGeorgiaElectric.  It never issues permits, never inspects for the utility's
benefit and never grants permission to operate.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Time zone: America/New_York calendar dates (shared ecosystem convention)
# ---------------------------------------------------------------------------

try:  # pragma: no cover - depends on the host's tz database
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None


def _nth_sunday(year: int, month: int, n: int) -> date:
    """Return the n-th Sunday of a month."""
    first = date(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return first + timedelta(days=offset + 7 * (n - 1))


def _fallback_offset(moment: datetime) -> int:
    """US Eastern standard/daylight offset in hours (fallback when tzdata is absent)."""
    year = moment.year
    start = datetime(year, 3, 1, 7, 0, tzinfo=timezone.utc) + timedelta(
        days=(_nth_sunday(year, 3, 2) - date(year, 3, 1)).days
    )
    end = datetime(year, 11, 1, 6, 0, tzinfo=timezone.utc) + timedelta(
        days=(_nth_sunday(year, 11, 1) - date(year, 11, 1)).days
    )
    return -4 if start <= moment < end else -5


def _eastern_date(moment: datetime) -> date:
    """Local America/New_York calendar date of a UTC instant."""
    moment = moment.astimezone(timezone.utc)
    if _EASTERN is not None:  # pragma: no cover - exercised through the host tz data
        return moment.astimezone(_EASTERN).date()
    return (moment + timedelta(hours=_fallback_offset(moment))).date()


# ---------------------------------------------------------------------------
# Refusals and argument checking
# ---------------------------------------------------------------------------

_SENTINEL = "__UNSET__"


class _Refusal(Exception):
    """A controlled refusal: the whole candidate change is abandoned."""

    def __init__(self, code: str, message: str, field: Optional[str] = None, **extra) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field
        self.extra = extra

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field is not None:
            error["field"] = self.field
        for key, value in self.extra.items():
            error[key] = value
        return {"error": error, "success": False}


def _check_str(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a string; received {type(value).__name__}.",
            field=field,
        )
    if not value.strip():
        raise _Refusal(
            "INVALID_ARGUMENT", f"{field} must be a non-empty string.", field=field
        )
    return value


def _check_opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    return _check_str(value, field)


def _opt_text(value, field: str) -> Optional[str]:
    """Nullable free text: null when there is nothing to record."""
    if value is None:
        return None
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a string or null; received {type(value).__name__}.",
            field=field,
        )
    if not value.strip():
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a non-empty string, or null when there is nothing to record.",
            field=field,
        )
    return value


def _check_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be an integer; received {type(value).__name__}.",
            field=field,
        )
    if minimum is not None and value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field=field
        )
    return value


def _check_opt_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _check_int(value, field, minimum)


def _check_number(value, field: str, positive: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be a JSON number; received {type(value).__name__}.",
            field=field,
        )
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal(
            "INVALID_ARGUMENT", f"{field} must be a finite number.", field=field
        )
    if positive and number <= 0:
        raise _Refusal(
            "INVALID_ARGUMENT", f"{field} must be greater than 0.", field=field
        )
    return number


def _check_opt_number(value, field: str, positive: bool = True) -> Optional[float]:
    if value is None:
        return None
    return _check_number(value, field, positive=positive)


def _check_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be true or false; received {type(value).__name__}.",
            field=field,
        )
    return value


_LITERAL_VALUES = {
    "permit_status": ("APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"),
    "scope": ("ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"),
    "request_status": ("SUBMITTED", "WITHDRAWN"),
    "inspection_type": ("ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"),
    "checklist_outcome": ("PASS", "FAIL", "NOT_APPLICABLE"),
    "report_status": ("PASS", "FAIL", "VOID"),
    "examination_status": ("ACTIVE", "VOID"),
}


def _check_literal(value, allowed, field: str) -> str:
    _check_str(value, field)
    if value not in allowed:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be one of {', '.join(allowed)}; received {value!r}.",
            field=field,
        )
    return value


_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}[Tt]\d{2}:\d{2}:\d{2}")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _parse_ts(value, field: str) -> datetime:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-06-10T18:00:00Z; "
            f"received {type(value).__name__}.",
            field=field,
        )
    if not _TS_RE.match(value):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp such as 2026-06-10T18:00:00Z; "
            f"received {value!r}.",
            field=field,
        )
    candidate = value[:-1] + "+00:00" if value.endswith("Z") else value
    try:
        parsed = datetime.fromisoformat(candidate)
    except ValueError:
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} {value!r} is not a valid ISO 8601 timestamp.",
            field=field,
        )
    if parsed.tzinfo is None or parsed.utcoffset() != timedelta(0):
        raise _Refusal(
            "INVALID_TIMESTAMP",
            f"{field} must be an ISO 8601 UTC timestamp with the 'Z' designator; "
            f"received {value!r}.",
            field=field,
        )
    return parsed.astimezone(timezone.utc)


def _parse_date(value, field: str) -> date:
    _check_str(value, field)
    if not _DATE_RE.match(value):
        raise _Refusal(
            "INVALID_DATE",
            f"{field} must be a calendar date in YYYY-MM-DD format in America/New_York; "
            f"received {value!r}.",
            field=field,
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "INVALID_DATE", f"{field} {value!r} is not a real calendar date.", field=field
        )


def _decimal(value: Optional[float]) -> Optional[Decimal]:
    """Exact decimal for kW comparisons; never binary-float arithmetic."""
    if value is None:
        return None
    return Decimal(str(value))


def _build(model_cls, data: dict, field: Optional[str] = None):
    try:
        return model_cls(**data)
    except ValidationError as exc:
        first = exc.errors()[0]
        location = ".".join(str(part) for part in first.get("loc", ())) or "payload"
        raise _Refusal(
            "INVALID_PAYLOAD",
            f"{location}: {first.get('msg', 'invalid value')}",
            field=field or location,
        )


def _permit_key(project_id: str, permit_id: str, version: int) -> str:
    return f"{project_id}|{permit_id}|v{version}"


def _request_key(project_id: str, request_id: str, version: int) -> str:
    return f"{project_id}|{request_id}|v{version}"


def _report_key(project_id: str, inspection_id: str, version: int) -> str:
    return f"{project_id}|{inspection_id}|v{version}"


# ---------------------------------------------------------------------------
# Closed vocabularies
# ---------------------------------------------------------------------------

PermitStatus = Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"]
PermitScope = Literal["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"]
RequestStatus = Literal["SUBMITTED", "WITHDRAWN"]
InspectionType = Literal["ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"]
ChecklistOutcome = Literal["PASS", "FAIL", "NOT_APPLICABLE"]
ReportStatus = Literal["PASS", "FAIL", "VOID"]
ExaminationStatus = Literal["ACTIVE", "VOID"]


# ---------------------------------------------------------------------------
# Database schema
# ---------------------------------------------------------------------------


class PermitDecision(BaseModel):
    """Permit decision received from the Clarke County Building Department (immutable)."""

    project_id: str = Field(description="Business project identifier from the permit office wire.")
    application_id: str = Field(description="Building department application identity, stored as received.")
    application_version: int = Field(ge=1, description="Application version cited by this decision, at least 1.")
    permit_id: str = Field(description="Permit document identifier; all versions of one permit share it.")
    permit_version: int = Field(ge=1, description="Permit decision version, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately prior permit_version of the same permit; null only on version 1.",
    )
    status: PermitStatus = Field(
        description="APPROVED, APPROVED_WITH_CONDITIONS, DENIED, WITHDRAWN or EXPIRED."
    )
    site_id: str = Field(description="Site the permit applies to.")
    scope: PermitScope = Field(description="ROOFTOP_SOLAR_PV or ROOFTOP_SOLAR_PV_WITH_STORAGE.")
    approved_system_size_kw_dc: Optional[float] = Field(
        default=None,
        description="Approved DC size in decimal kW; null when DENIED, WITHDRAWN or EXPIRED.",
    )
    approved_system_size_kw_ac: Optional[float] = Field(
        default=None,
        description="Approved AC size in decimal kW; null when DENIED, WITHDRAWN or EXPIRED.",
    )
    conditions: Optional[str] = Field(
        default=None, description="Permit conditions as received; null when none."
    )
    issued_at: str = Field(description="ISO 8601 UTC issuance timestamp.")
    expires_on: Optional[str] = Field(
        default=None,
        description="America/New_York calendar date through which the permit remains valid, YYYY-MM-DD; null when none.",
    )


class InspectionRequest(BaseModel):
    """Inspection request received from AthensSolarWorks (immutable)."""

    project_id: str = Field(description="Business project identifier from the installer wire.")
    request_id: str = Field(description="Inspection request document identifier; all versions share it.")
    request_version: int = Field(ge=1, description="Request version, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately prior request_version of the same request; null only on version 1.",
    )
    status: RequestStatus = Field(description="SUBMITTED or WITHDRAWN.")
    site_id: str = Field(description="Site the request applies to.")
    permit_id: str = Field(description="Permit identifier cited by the installer.")
    permit_version: int = Field(ge=1, description="Permit decision version cited by the installer.")
    inspection_type: InspectionType = Field(
        description="ROUGH_IN, FINAL_ELECTRICAL, RECOMBINER or STORAGE."
    )
    requested_date: str = Field(
        description="Installer's requested local inspection date in America/New_York, YYYY-MM-DD; advisory."
    )
    system_size_kw_ac: float = Field(description="Requested AC system size in decimal kW.")
    inverter_model: str = Field(description="Inverter model supplied by the installer.")
    installer_license: str = Field(description="Installer license identifier supplied by the installer.")
    submitted_at: str = Field(description="ISO 8601 UTC submission timestamp.")
    notes: Optional[str] = Field(
        default=None, description="Installer notes as received; null when none."
    )


class ChecklistResult(BaseModel):
    """One agency checklist item result recorded during an examination."""

    item_code: str = Field(description="Agency checklist item code, e.g. FE-01.")
    result: ChecklistOutcome = Field(description="PASS, FAIL or NOT_APPLICABLE.")
    note: Optional[str] = Field(
        default=None, description="Short inspector note for the item; null when none."
    )


class Amendment(BaseModel):
    """Audit entry for one successful examination amendment."""

    amended_at: str = Field(description="ISO 8601 UTC time of the amendment.")
    reason: str = Field(description="Operator's stated reason for the amendment.")
    changed_fields: List[str] = Field(
        default_factory=list, description="Examination fields changed by the amendment."
    )


class InspectionExamination(BaseModel):
    """Local on-site evidence record for one physical inspection visit."""

    inspection_id: str = Field(description="Agency examination identity, e.g. EIR-2026-0088.")
    project_id: str = Field(description="Project copied from the cited inspection request.")
    site_id: str = Field(description="Site copied from the cited request and permit decision.")
    request_id: str = Field(description="Inspection request identifier answered by this examination.")
    request_version: int = Field(ge=1, description="Exact request version answered by this examination.")
    permit_id: str = Field(description="Permit identifier cited by the request.")
    permit_version: int = Field(ge=1, description="Exact permit version cited by the request.")
    inspection_type: InspectionType = Field(description="Copied from the inspection request.")
    inspected_at: str = Field(description="ISO 8601 UTC instant of the physical inspection.")
    inspector_license: str = Field(description="Inspector credential used for the visit.")
    checklist_results: List[ChecklistResult] = Field(
        default_factory=list,
        description="One result per agency checklist item for the inspection type, in template order.",
    )
    findings: Optional[str] = Field(
        default=None, description="Inspector narrative findings; null when none."
    )
    status: ExaminationStatus = Field(description="ACTIVE or VOID.")
    revision: int = Field(default=1, ge=1, description="Starts at 1 and increments on each amendment.")
    recorded_at: str = Field(description="ISO 8601 UTC time the examination was first recorded.")
    amendments: List[Amendment] = Field(
        default_factory=list, description="Amendment audit trail; empty until amended."
    )
    void_reason: Optional[str] = Field(
        default=None, description="Reason the examination was voided; null unless status is VOID."
    )
    voided_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC void time; null unless status is VOID."
    )


class InspectionReport(BaseModel):
    """Exported versioned inspection report (wire document, immutable once exported)."""

    project_id: str = Field(description="Project copied from the examination.")
    site_id: str = Field(description="Site copied from the examination.")
    inspection_id: str = Field(description="Examination identity shared by all report versions.")
    report_version: int = Field(ge=1, description="Report version, starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately prior report_version of the same inspection; null only on version 1.",
    )
    status: ReportStatus = Field(description="PASS, FAIL or VOID.")
    request_id: str = Field(description="Inspection request identifier answered by this report.")
    request_version: int = Field(ge=1, description="Exact request version this report answers.")
    permit_id: str = Field(description="Permit identifier cited by this report.")
    permit_version: int = Field(ge=1, description="Exact permit version this report cites.")
    inspection_type: InspectionType = Field(description="Must equal the cited request's inspection_type.")
    inspected_at: str = Field(description="ISO 8601 UTC inspection instant.")
    findings: Optional[str] = Field(
        default=None, description="Inspector findings at export; null when none."
    )
    inspector_license: str = Field(description="Inspector credential of record.")
    valid_through: Optional[str] = Field(
        default=None,
        description="America/New_York calendar date through which a PASS may be relied on, YYYY-MM-DD; null when none.",
    )


class ReportDraft(BaseModel):
    """Unsent report version being prepared; consumed by export_inspection_report."""

    draft_id: str = Field(description="Local identifier for the unsent draft, e.g. DRF-0007.")
    inspection_id: str = Field(description="Examination whose report is being prepared.")
    project_id: str = Field(description="Project copied from the examination.")
    site_id: str = Field(description="Site copied from the examination.")
    request_id: str = Field(description="Inspection request identifier copied from the examination.")
    request_version: int = Field(ge=1, description="Exact request version to be cited by the report.")
    permit_id: str = Field(description="Permit identifier copied from the examination.")
    permit_version: int = Field(ge=1, description="Exact permit version to be cited by the report.")
    inspection_type: InspectionType = Field(description="Copied from the examination and request.")
    report_version: int = Field(ge=1, description="Candidate report version.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Prior exported report_version; null for the first report."
    )
    status: ReportStatus = Field(description="PASS, FAIL or VOID.")
    inspected_at: str = Field(description="ISO 8601 UTC inspection instant to be exported.")
    findings: Optional[str] = Field(
        default=None, description="Findings to be exported; null when none."
    )
    inspector_license: str = Field(description="Inspector credential copied from the examination.")
    valid_through: Optional[str] = Field(
        default=None, description="America/New_York expiry date to be exported; null when none."
    )
    examination_revision: int = Field(
        default=1, ge=1, description="Examination revision snapshot used to detect later amendments."
    )
    created_at: str = Field(description="ISO 8601 UTC time the draft was first created.")
    updated_at: str = Field(description="ISO 8601 UTC time the draft was last saved.")


class InspectorCredential(BaseModel):
    """Local illustrative inspector roster entry (not a state registry)."""

    inspector_license: str = Field(description="Credential identifier such as GA-EL-01127.")
    inspector_name: str = Field(description="Inspector name for operator discovery.")
    active: bool = Field(description="Whether the credential may be used on examinations.")
    expires_on: Optional[str] = Field(
        default=None,
        description="America/New_York date the credential expires, YYYY-MM-DD; null when none.",
    )


class ChecklistItem(BaseModel):
    """Local agency checklist template item for one inspection type."""

    inspection_type: InspectionType = Field(
        description="ROUGH_IN, FINAL_ELECTRICAL, RECOMBINER or STORAGE."
    )
    item_code: str = Field(description="Stable item identifier accepted in checklist_results.")
    description: str = Field(description="Agency checklist wording for the item.")
    sequence: int = Field(ge=1, description="Display and completeness order within the inspection type.")


def _default_credentials() -> Dict[str, InspectorCredential]:
    entries = [
        ("GA-EL-01127", "Morgan Ellis", True, "2027-12-31"),
        ("GA-EL-01103", "Priya Raman", True, "2026-09-30"),
        ("GA-EL-00984", "Dale Whitfield", False, "2025-12-31"),
    ]
    return {
        license_id: InspectorCredential(
            inspector_license=license_id,
            inspector_name=name,
            active=active,
            expires_on=expires,
        )
        for license_id, name, active, expires in entries
    }


def _default_checklist() -> Dict[str, ChecklistItem]:
    rows = [
        ("FINAL_ELECTRICAL", "FE-01", "PV source and output circuit conductors identified and supported", 1),
        ("FINAL_ELECTRICAL", "FE-02", "DC and AC disconnect means accessible and labeled", 2),
        ("FINAL_ELECTRICAL", "FE-03", "Inverter and rapid-shutdown placards present and legible", 3),
        ("FINAL_ELECTRICAL", "FE-04", "Equipment grounding and bonding complete", 4),
        ("FINAL_ELECTRICAL", "FE-05", "Overcurrent protection and conductor ampacity as designed", 5),
        ("FINAL_ELECTRICAL", "FE-06", "Junction and combiner enclosures closed with torque marks verified", 6),
        ("ROUGH_IN", "RI-01", "Raceway and conductor routing complete and supported", 1),
        ("ROUGH_IN", "RI-02", "Junction and combiner enclosures bonded", 2),
        ("ROUGH_IN", "RI-03", "Rooftop DC conductor identification present", 3),
        ("ROUGH_IN", "RI-04", "Penetrations sealed and equipment grounding conductor continuous", 4),
        ("RECOMBINER", "RC-01", "Recombiner enclosure accessible and labeled", 1),
        ("RECOMBINER", "RC-02", "DC overcurrent devices rated per design", 2),
        ("RECOMBINER", "RC-03", "Recombiner busbar and lug torque marks verified", 3),
        ("STORAGE", "ST-01", "Energy-storage disconnects accessible and labeled", 1),
        ("STORAGE", "ST-02", "Battery enclosure ventilation and clearance per listing", 2),
        ("STORAGE", "ST-03", "Storage overcurrent protection and signage verified", 3),
    ]
    return {
        code: ChecklistItem(
            inspection_type=kind, item_code=code, description=text, sequence=seq
        )
        for kind, code, text, seq in rows
    }


class MainModel(BaseModel):
    """Complete state of the Piedmont Electrical Inspection desk."""

    current_time: str = Field(
        default="2026-05-04T13:00:00+00:00",
        description="Current instant, ISO 8601 UTC; advanced only by the runtime.",
    )
    examination_seq: int = Field(
        default=0, ge=0, description="Last issued examination id number (EIR-2026-####)."
    )
    report_draft_seq: int = Field(
        default=0, ge=0, description="Last issued report draft id number (DRF-####)."
    )
    permit_decisions: Dict[str, PermitDecision] = Field(
        default_factory=dict,
        description="Received permit decisions keyed by project_id|permit_id|version.",
    )
    inspection_requests: Dict[str, InspectionRequest] = Field(
        default_factory=dict,
        description="Received inspection requests keyed by project_id|request_id|version.",
    )
    inspection_examinations: Dict[str, InspectionExamination] = Field(
        default_factory=dict, description="Local examinations keyed by inspection_id."
    )
    report_drafts: Dict[str, ReportDraft] = Field(
        default_factory=dict, description="Unsent report drafts keyed by draft_id."
    )
    inspection_reports: Dict[str, InspectionReport] = Field(
        default_factory=dict,
        description="Exported report versions keyed by project_id|inspection_id|version.",
    )
    inspector_credentials: Dict[str, InspectorCredential] = Field(
        default_factory=_default_credentials,
        description="Local inspector roster keyed by inspector_license.",
    )
    checklist_items: Dict[str, ChecklistItem] = Field(
        default_factory=_default_checklist,
        description="Local checklist template keyed by item_code.",
    )


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants for Seed / Advance
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/permit_decisions",
        "/inspection_requests",
        "/inspection_examinations",
        "/report_drafts",
        "/inspection_reports",
        "/inspector_credentials",
        "/checklist_items",
    ],
    "advance": [
        "/permit_decisions",
        "/inspection_requests",
    ],
    "protected": [
        "/current_time",
    ],
    "collections": {
        "/inspection_examinations": {
            "key": "inspection_id",
            "counter": "/examination_seq",
            "counter_prefix": "EIR-2026-",
            "counter_offset": 0,
        },
        "/report_drafts": {
            "key": "draft_id",
            "counter": "/report_draft_seq",
            "counter_prefix": "DRF-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored states that break this desk's links or rewrite committed history."""
    for name in ("permit_decisions", "inspection_requests", "inspection_reports"):
        old = before.get(name) or {}
        new = after.get(name) or {}
        for key, record in old.items():
            if new.get(key) != record:
                raise ValueError(
                    f"{name}[{key}] would be changed or removed; received permit decisions, "
                    "received inspection requests and exported inspection reports are immutable "
                    "and are corrected only by a new version from the owning member."
                )

    examinations = after.get("inspection_examinations") or {}
    requests = after.get("inspection_requests") or {}
    permits = after.get("permit_decisions") or {}
    reports = after.get("inspection_reports") or {}
    drafts = after.get("report_drafts") or {}

    permit_index = {
        _permit_key(row.get("project_id"), row.get("permit_id"), row.get("permit_version")): row
        for row in permits.values()
    }
    request_index = {
        _request_key(row.get("project_id"), row.get("request_id"), row.get("request_version")): row
        for row in requests.values()
    }

    for inspection_id, exam in examinations.items():
        if exam.get("inspection_id") != inspection_id:
            raise ValueError(
                f"inspection_examinations[{inspection_id}].inspection_id is "
                f"{exam.get('inspection_id')!r}; the row must be keyed by its own inspection_id."
            )
        request_key = _request_key(
            exam.get("project_id"), exam.get("request_id"), exam.get("request_version")
        )
        request = request_index.get(request_key)
        if request is None:
            raise ValueError(
                f"inspection_examinations[{inspection_id}] cites inspection request "
                f"{exam.get('request_id')} version {exam.get('request_version')} for project "
                f"{exam.get('project_id')}, which is not held; import that request version first."
            )
        if request.get("site_id") != exam.get("site_id"):
            raise ValueError(
                f"inspection_examinations[{inspection_id}].site_id is {exam.get('site_id')!r} but "
                f"its cited request has site_id {request.get('site_id')!r}; copy the request's site."
            )
        if (
            request.get("permit_id") != exam.get("permit_id")
            or request.get("permit_version") != exam.get("permit_version")
        ):
            raise ValueError(
                f"inspection_examinations[{inspection_id}] cites permit {exam.get('permit_id')} "
                f"version {exam.get('permit_version')} but its request cites permit "
                f"{request.get('permit_id')} version {request.get('permit_version')}; both citations "
                "must be identical."
            )
        permit_key = _permit_key(
            exam.get("project_id"), exam.get("permit_id"), exam.get("permit_version")
        )
        if permit_key not in permit_index:
            raise ValueError(
                f"inspection_examinations[{inspection_id}] cites permit {exam.get('permit_id')} "
                f"version {exam.get('permit_version')}, which is not held; import that permit "
                "decision version first."
            )

    seen_draft_subjects = {}
    for draft_id, draft in drafts.items():
        if draft.get("draft_id") != draft_id:
            raise ValueError(
                f"report_drafts[{draft_id}].draft_id is {draft.get('draft_id')!r}; the row must be "
                "keyed by its own draft_id."
            )
        exam = examinations.get(draft.get("inspection_id"))
        if exam is None:
            raise ValueError(
                f"report_drafts[{draft_id}] cites inspection_id {draft.get('inspection_id')!r}, "
                "which has no examination row."
            )
        if draft.get("project_id") != exam.get("project_id") or draft.get("site_id") != exam.get("site_id"):
            raise ValueError(
                f"report_drafts[{draft_id}] project_id/site_id "
                f"{draft.get('project_id')!r}/{draft.get('site_id')!r} do not match its examination "
                f"{exam.get('project_id')!r}/{exam.get('site_id')!r}."
            )
        prior = seen_draft_subjects.get(draft.get("inspection_id"))
        if prior is not None:
            raise ValueError(
                f"report_drafts holds more than one draft for inspection_id "
                f"{draft.get('inspection_id')!r} ({prior} and {draft_id}); only one unsent draft per "
                "inspection is allowed."
            )
        seen_draft_subjects[draft.get("inspection_id")] = draft_id

    for report_key, report in reports.items():
        exam = examinations.get(report.get("inspection_id"))
        if exam is None:
            raise ValueError(
                f"inspection_reports[{report_key}] cites inspection_id "
                f"{report.get('inspection_id')!r}, which has no examination row; an exported report "
                "answers a recorded examination."
            )
        if report.get("project_id") != exam.get("project_id") or report.get("site_id") != exam.get("site_id"):
            raise ValueError(
                f"inspection_reports[{report_key}] project_id/site_id "
                f"{report.get('project_id')!r}/{report.get('site_id')!r} do not match its examination "
                f"{exam.get('project_id')!r}/{exam.get('site_id')!r}."
            )
        permit_key = _permit_key(
            report.get("project_id"), report.get("permit_id"), report.get("permit_version")
        )
        if permit_key not in permit_index:
            raise ValueError(
                f"inspection_reports[{report_key}] cites permit {report.get('permit_id')} version "
                f"{report.get('permit_version')}, which is not held."
            )
        request_key = _request_key(
            report.get("project_id"), report.get("request_id"), report.get("request_version")
        )
        if request_key not in request_index:
            raise ValueError(
                f"inspection_reports[{report_key}] cites inspection request "
                f"{report.get('request_id')} version {report.get('request_version')}, which is not held."
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class PiedmontElectricalInspection:
    """Third-party electrical inspection desk for the Athens Solarize 2026 program."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------

    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time, "current_time")

    def _today(self) -> date:
        return _eastern_date(self._now())

    def _valid_on(self, calendar_date: Optional[str], today: date) -> bool:
        if calendar_date is None:
            return True
        return _parse_date(calendar_date, "date") >= today

    def _permit_chain(self, project_id: str, permit_id: str) -> List[PermitDecision]:
        return sorted(
            (
                rec
                for rec in self.config.permit_decisions.values()
                if rec.project_id == project_id and rec.permit_id == permit_id
            ),
            key=lambda rec: rec.permit_version,
        )

    def _request_chain(self, project_id: str, request_id: str) -> List[InspectionRequest]:
        return sorted(
            (
                rec
                for rec in self.config.inspection_requests.values()
                if rec.project_id == project_id and rec.request_id == request_id
            ),
            key=lambda rec: rec.request_version,
        )

    def _report_chain(self, inspection_id: str) -> List[InspectionReport]:
        return sorted(
            (
                rec
                for rec in self.config.inspection_reports.values()
                if rec.inspection_id == inspection_id
            ),
            key=lambda rec: rec.report_version,
        )

    def _find_permit(self, project_id: str, permit_id: str, version: int) -> Optional[PermitDecision]:
        for rec in self.config.permit_decisions.values():
            if (
                rec.project_id == project_id
                and rec.permit_id == permit_id
                and rec.permit_version == version
            ):
                return rec
        return None

    def _find_request(self, project_id: str, request_id: str, version: int) -> Optional[InspectionRequest]:
        for rec in self.config.inspection_requests.values():
            if (
                rec.project_id == project_id
                and rec.request_id == request_id
                and rec.request_version == version
            ):
                return rec
        return None

    def _current_permit(self, project_id: str, permit_id: str) -> Optional[PermitDecision]:
        chain = self._permit_chain(project_id, permit_id)
        if not chain:
            return None
        top = chain[-1]
        if top.status in ("WITHDRAWN", "EXPIRED"):
            return None
        return top

    def _current_request(self, project_id: str, request_id: str) -> Optional[InspectionRequest]:
        chain = self._request_chain(project_id, request_id)
        if not chain:
            return None
        top = chain[-1]
        if top.status != "SUBMITTED":
            return None
        return top

    def _permit_current_note(self, project_id: str, permit_id: str) -> str:
        chain = self._permit_chain(project_id, permit_id)
        if not chain:
            return f"no permit decision version for {permit_id} is held"
        top = chain[-1]
        if top.status in ("WITHDRAWN", "EXPIRED"):
            return (
                f"the highest permit version {top.permit_version} is {top.status} and no version is "
                "current"
            )
        return f"the current permit version is {top.permit_version}"

    def _request_current_note(self, project_id: str, request_id: str) -> str:
        chain = self._request_chain(project_id, request_id)
        if not chain:
            return f"no inspection request version for {request_id} is held"
        top = chain[-1]
        if top.status != "SUBMITTED":
            return (
                f"the highest request version {top.request_version} is {top.status} and no version is "
                "current"
            )
        return f"the current request version is {top.request_version}"

    def _template(self, inspection_type: str) -> List[ChecklistItem]:
        return sorted(
            (
                item
                for item in self.config.checklist_items.values()
                if item.inspection_type == inspection_type
            ),
            key=lambda item: (item.sequence, item.item_code),
        )

    def _check_credential(self, license_id: str) -> InspectorCredential:
        credential = self.config.inspector_credentials.get(license_id)
        today = self._today()
        if credential is None:
            active_ids = sorted(
                cred.inspector_license
                for cred in self.config.inspector_credentials.values()
                if cred.active and self._valid_on(cred.expires_on, today)
            )
            raise _Refusal(
                "INSPECTOR_NOT_ACTIVE",
                f"Inspector credential {license_id} is not on the agency roster; active, unexpired "
                f"credentials are {', '.join(active_ids) or 'none'}.",
                field="inspector_license",
            )
        if not credential.active:
            raise _Refusal(
                "INSPECTOR_NOT_ACTIVE",
                f"Inspector credential {license_id} ({credential.inspector_name}) is inactive; use an "
                "active credential from list_inspector_credentials.",
                field="inspector_license",
            )
        if not self._valid_on(credential.expires_on, today):
            raise _Refusal(
                "INSPECTOR_NOT_ACTIVE",
                f"Inspector credential {license_id} expired on {credential.expires_on}; use a "
                "credential that is valid through today in America/New_York.",
                field="inspector_license",
            )
        return credential

    def _check_checklist(self, raw, inspection_type: str) -> List[ChecklistResult]:
        template = self._template(inspection_type)
        codes = [item.item_code for item in template]
        if not codes:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"the agency checklist for {inspection_type} is empty; a checklist template item is "
                "required before an examination can be recorded.",
                field="checklist_results",
            )
        if not isinstance(raw, list):
            raise _Refusal(
                "INVALID_ARGUMENT",
                "checklist_results must be a list of objects with item_code, result and optional note.",
                field="checklist_results",
            )
        seen: Dict[str, ChecklistResult] = {}
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"checklist_results[{index}] must be an object with item_code, result and optional "
                    "note.",
                    field="checklist_results",
                )
            unexpected = sorted(key for key in entry if key not in ("item_code", "result", "note"))
            if unexpected:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"checklist_results[{index}] has unsupported keys {unexpected}; accepted keys are "
                    "item_code, result and note.",
                    field="checklist_results",
                )
            code = entry.get("item_code")
            _check_str(code, f"checklist_results[{index}].item_code")
            if code not in codes:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"checklist_results[{index}].item_code {code!r} is not an agency checklist item for "
                    f"{inspection_type}; accepted item codes are {', '.join(codes)}.",
                    field="checklist_results",
                )
            if code in seen:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"checklist_results lists item_code {code} more than once; provide exactly one "
                    "result per checklist item.",
                    field="checklist_results",
                )
            outcome = entry.get("result")
            _check_literal(
                outcome, _LITERAL_VALUES["checklist_outcome"], f"checklist_results[{index}].result"
            )
            note = _opt_text(entry.get("note"), f"checklist_results[{index}].note")
            seen[code] = ChecklistResult(item_code=code, result=outcome, note=note)
        missing = [code for code in codes if code not in seen]
        if missing:
            raise _Refusal(
                "CHECKLIST_INCOMPLETE",
                f"checklist_results is missing the {inspection_type} item codes {', '.join(missing)}; "
                "one result is required for every agency checklist item.",
                field="checklist_results",
            )
        return [seen[code] for code in codes]

    def _resolve_authoritative_pair(
        self,
        project_id: str,
        request_id: str,
        request_version: int,
        permit_id: str,
        permit_version: int,
    ):
        """Return the current request and current permit version, or refuse."""
        request = self._find_request(project_id, request_id, request_version)
        if request is None:
            raise _Refusal(
                "NOT_FOUND",
                f"Inspection request {request_id} version {request_version} for project {project_id} "
                f"is not held; {self._request_current_note(project_id, request_id)}.",
                field="request_version",
            )
        current_request = self._current_request(project_id, request_id)
        if current_request is None or current_request.request_version != request_version:
            raise _Refusal(
                "REQUEST_NOT_CURRENT",
                f"Inspection request {request_id} version {request_version} is not the current "
                f"version; {self._request_current_note(project_id, request_id)}. Cite the current "
                "version from list_inspection_requests.",
                field="request_version",
            )
        permit = self._find_permit(project_id, permit_id, permit_version)
        if permit is None:
            raise _Refusal(
                "NOT_FOUND",
                f"Permit decision {permit_id} version {permit_version} for project {project_id} is not "
                f"held; {self._permit_current_note(project_id, permit_id)}.",
                field="permit_version",
            )
        current_permit = self._current_permit(project_id, permit_id)
        if current_permit is None or current_permit.permit_version != permit_version:
            raise _Refusal(
                "PERMIT_NOT_CURRENT",
                f"Permit decision {permit_id} version {permit_version} is not the current version; "
                f"{self._permit_current_note(project_id, permit_id)}. Cite the current version from "
                "list_permit_decisions.",
                field="permit_version",
            )
        if permit.status not in ("APPROVED", "APPROVED_WITH_CONDITIONS"):
            raise _Refusal(
                "PERMIT_NOT_APPROVED",
                f"Permit decision {permit_id} version {permit_version} status is {permit.status}; an "
                "inspection requires APPROVED or APPROVED_WITH_CONDITIONS.",
                field="permit_version",
            )
        today = self._today()
        if not self._valid_on(permit.expires_on, today):
            raise _Refusal(
                "PERMIT_EXPIRED",
                f"Permit {permit_id} version {permit_version} expired on {permit.expires_on} in "
                "America/New_York; request the building department's current permit decision.",
                field="permit_version",
            )
        if permit.project_id != request.project_id or permit.site_id != request.site_id:
            raise _Refusal(
                "SUBJECT_MISMATCH",
                f"Permit {permit_id} version {permit_version} covers project {permit.project_id} site "
                f"{permit.site_id} but request {request_id} version {request_version} covers project "
                f"{request.project_id} site {request.site_id}; the citations must agree.",
                field="site_id",
            )
        if request.permit_id != permit_id or request.permit_version != permit_version:
            raise _Refusal(
                "PERMIT_CITATION_MISMATCH",
                f"Inspection request {request_id} version {request_version} cites permit "
                f"{request.permit_id} version {request.permit_version}, not {permit_id} version "
                f"{permit_version}.",
                field="permit_version",
            )
        approved_ac = _decimal(permit.approved_system_size_kw_ac)
        requested_ac = _decimal(request.system_size_kw_ac)
        if approved_ac is None:
            raise _Refusal(
                "SIZE_EXCEEDS_PERMIT",
                f"Permit {permit_id} version {permit_version} records no approved AC size, so the "
                "requested AC size cannot be verified.",
                field="permit_version",
            )
        if requested_ac is not None and requested_ac > approved_ac:
            raise _Refusal(
                "SIZE_EXCEEDS_PERMIT",
                f"Inspection request {request_id} version {request_version} states "
                f"system_size_kw_ac {request.system_size_kw_ac} kW, above the "
                f"{permit.approved_system_size_kw_ac} kW AC approved by permit {permit_id} version "
                f"{permit_version}.",
                field="request_version",
            )
        if request.inspection_type == "STORAGE" and permit.scope != "ROOFTOP_SOLAR_PV_WITH_STORAGE":
            raise _Refusal(
                "STORAGE_SCOPE_REQUIRED",
                f"Inspection request {request_id} version {request_version} asks for a STORAGE "
                f"inspection but permit {permit_id} version {permit_version} scope is {permit.scope}; "
                "a STORAGE inspection requires ROOFTOP_SOLAR_PV_WITH_STORAGE.",
                field="inspection_type",
            )
        return request, permit

    def _next_examination_id(self) -> str:
        highest = 0
        for key in self.config.inspection_examinations:
            match = re.fullmatch(r"EIR-2026-(\d+)", key)
            if match:
                highest = max(highest, int(match.group(1)))
        number = max(highest, self.config.examination_seq) + 1
        while f"EIR-2026-{number:04d}" in self.config.inspection_examinations:
            number += 1
        return f"EIR-2026-{number:04d}", number

    def _next_draft_id(self) -> str:
        highest = 0
        for key in self.config.report_drafts:
            match = re.fullmatch(r"DRF-(\d+)", key)
            if match:
                highest = max(highest, int(match.group(1)))
        number = max(highest, self.config.report_draft_seq) + 1
        while f"DRF-{number:04d}" in self.config.report_drafts:
            number += 1
        return f"DRF-{number:04d}", number

    def _draft_for(self, inspection_id: str) -> Optional[ReportDraft]:
        for draft in self.config.report_drafts.values():
            if draft.inspection_id == inspection_id:
                return draft
        return None

    # -- tools: inbound wires ---------------------------------------------

    @tool
    def import_permit_decision(
        self,
        project_id: str,
        application_id: str,
        application_version: int,
        permit_id: str,
        permit_version: int,
        supersedes_version: Optional[int],
        status: Literal[
            "APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"
        ],
        site_id: str,
        scope: Literal["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"],
        approved_system_size_kw_dc: Optional[float],
        approved_system_size_kw_ac: Optional[float],
        conditions: Optional[str],
        issued_at: str,
        expires_on: Optional[str],
    ) -> dict:
        """Import one Clarke County Building Department permit decision version verbatim.

        Accepts the fixed flat permit-decision wire. The version must be 1 with a null
        supersedes_version, or exactly the highest held version plus one naming that version.
        Approved sizes are positive for APPROVED and APPROVED_WITH_CONDITIONS and null for
        DENIED, WITHDRAWN and EXPIRED; conditions are required for APPROVED_WITH_CONDITIONS.

        Args:
            project_id: Business project identifier, e.g. SOL-2026-0042.
            application_id: Building department application identifier.
            application_version: Application version cited by the decision, at least 1.
            permit_id: Permit document identifier, e.g. BP-2026-0451.
            permit_version: Permit version from the wire; must be the next version of this permit.
            supersedes_version: Immediately prior permit_version; required null only on version 1.
            status: APPROVED, APPROVED_WITH_CONDITIONS, DENIED, WITHDRAWN or EXPIRED.
            site_id: Site the permit applies to, e.g. SITE-ATH-118.
            scope: ROOFTOP_SOLAR_PV or ROOFTOP_SOLAR_PV_WITH_STORAGE.
            approved_system_size_kw_dc: Approved DC size in decimal kW; null when DENIED, WITHDRAWN or EXPIRED.
            approved_system_size_kw_ac: Approved AC size in decimal kW; null when DENIED, WITHDRAWN or EXPIRED.
            conditions: Permit conditions; null when none, required for APPROVED_WITH_CONDITIONS.
            issued_at: ISO 8601 UTC issuance timestamp, not after current_time.
            expires_on: America/New_York expiry date YYYY-MM-DD; null when no date applies.

        Returns:
            The stored permit decision with exactly the 14 received wire fields; its permit_id and permit_version are the citations an examination must use. An exact duplicate, an out-of-order version or a broken null rule returns an error object and writes nothing.
        """
        try:
            project_id = _check_str(project_id, "project_id")
            application_id = _check_str(application_id, "application_id")
            application_version = _check_int(application_version, "application_version", minimum=1)
            permit_id = _check_str(permit_id, "permit_id")
            permit_version = _check_int(permit_version, "permit_version", minimum=1)
            supersedes_version = _check_opt_int(supersedes_version, "supersedes_version", minimum=1)
            status = _check_literal(status, _LITERAL_VALUES["permit_status"], "status")
            site_id = _check_str(site_id, "site_id")
            scope = _check_literal(scope, _LITERAL_VALUES["scope"], "scope")
            size_dc = _check_opt_number(approved_system_size_kw_dc, "approved_system_size_kw_dc")
            size_ac = _check_opt_number(approved_system_size_kw_ac, "approved_system_size_kw_ac")
            conditions = _opt_text(conditions, "conditions")
            issued_dt = _parse_ts(issued_at, "issued_at")
            if issued_dt > self._now():
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"issued_at {issued_at} is after the current time {self.config.current_time}; a "
                    "permit decision can only be imported once it has been issued.",
                    field="issued_at",
                )
            if expires_on is not None:
                expires_date = _parse_date(expires_on, "expires_on")
                if expires_date < _eastern_date(issued_dt):
                    raise _Refusal(
                        "INVALID_DATE",
                        f"expires_on {expires_on} is before the America/New_York date of issued_at "
                        f"{issued_at}.",
                        field="expires_on",
                    )
            if status in ("APPROVED", "APPROVED_WITH_CONDITIONS"):
                if size_dc is None or size_ac is None:
                    raise _Refusal(
                        "INVALID_PAYLOAD",
                        f"approved_system_size_kw_dc and approved_system_size_kw_ac must both be "
                        f"positive decimal kW for status {status}.",
                        field="approved_system_size_kw_ac",
                    )
            else:
                if size_dc is not None or size_ac is not None:
                    raise _Refusal(
                        "INVALID_PAYLOAD",
                        f"approved_system_size_kw_dc and approved_system_size_kw_ac must be null for "
                        f"status {status}.",
                        field="approved_system_size_kw_ac",
                    )
            if status == "APPROVED_WITH_CONDITIONS" and conditions is None:
                raise _Refusal(
                    "INVALID_PAYLOAD",
                    "conditions must state the permit conditions when status is "
                    "APPROVED_WITH_CONDITIONS.",
                    field="conditions",
                )
            chain = self._permit_chain(project_id, permit_id)
            existing = self._find_permit(project_id, permit_id, permit_version)
            payload = {
                "project_id": project_id,
                "application_id": application_id,
                "application_version": application_version,
                "permit_id": permit_id,
                "permit_version": permit_version,
                "supersedes_version": supersedes_version,
                "status": status,
                "site_id": site_id,
                "scope": scope,
                "approved_system_size_kw_dc": size_dc,
                "approved_system_size_kw_ac": size_ac,
                "conditions": conditions,
                "issued_at": issued_at,
                "expires_on": expires_on,
            }
            if existing is not None:
                if existing.model_dump() == payload:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Permit decision {permit_id} version {permit_version} is already held with "
                        "identical values; no write was made.",
                        field="permit_version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Permit decision {permit_id} version {permit_version} is already held with "
                    "different values; a correction must arrive as the next permit_version with "
                    "supersedes_version set to the prior version.",
                    field="permit_version",
                )
            if permit_version == 1:
                if supersedes_version is not None:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"permit_version 1 of {permit_id} must carry supersedes_version null; received "
                        f"{supersedes_version}.",
                        field="supersedes_version",
                    )
            else:
                if not chain:
                    raise _Refusal(
                        "MISSING_PREDECESSOR",
                        f"permit_version {permit_version} of {permit_id} was imported before version 1; "
                        "send the versions in order.",
                        field="permit_version",
                    )
                highest = chain[-1].permit_version
                if permit_version <= highest:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"permit_version {permit_version} of {permit_id} is not newer than the held "
                        f"version {highest}; the next acceptable version is {highest + 1}.",
                        field="permit_version",
                    )
                if permit_version > highest + 1:
                    raise _Refusal(
                        "MISSING_PREDECESSOR",
                        f"permit_version {permit_version} of {permit_id} skips the missing predecessor; "
                        f"the next acceptable version is {highest + 1}.",
                        field="permit_version",
                    )
                if supersedes_version != highest:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"supersedes_version must be the immediately prior permit_version {highest} of "
                        f"{permit_id}; received {supersedes_version}.",
                        field="supersedes_version",
                    )
            record = _build(PermitDecision, payload, field="permit_id")
            stored_key = _permit_key(project_id, permit_id, permit_version)
            if stored_key in self.config.permit_decisions:
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Permit decision {permit_id} version {permit_version} already occupies storage; no "
                    "write was made.",
                    field="permit_version",
                )
            self.config.permit_decisions[stored_key] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def import_inspection_request(
        self,
        project_id: str,
        request_id: str,
        request_version: int,
        supersedes_version: Optional[int],
        status: Literal["SUBMITTED", "WITHDRAWN"],
        site_id: str,
        permit_id: str,
        permit_version: int,
        inspection_type: Literal["ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"],
        requested_date: str,
        system_size_kw_ac: float,
        inverter_model: str,
        installer_license: str,
        submitted_at: str,
        notes: Optional[str],
    ) -> dict:
        """Import one AthensSolarWorks inspection request version verbatim.

        Accepts the fixed flat inspection-request wire. The version must be 1 with a null
        supersedes_version, or exactly the highest held version plus one naming that version.
        A WITHDRAWN version retires the chain. The cited permit need not be held yet; the
        examination gate resolves it later.

        Args:
            project_id: Business project identifier, e.g. SOL-2026-0042.
            request_id: Inspection request identifier, e.g. INS-2026-0063.
            request_version: Request version from the wire; must be the next version of this request.
            supersedes_version: Immediately prior request_version; required null only on version 1.
            status: SUBMITTED or WITHDRAWN.
            site_id: Site the request applies to, e.g. SITE-ATH-118.
            permit_id: Permit identifier cited by the installer.
            permit_version: Permit decision version cited by the installer.
            inspection_type: ROUGH_IN, FINAL_ELECTRICAL, RECOMBINER or STORAGE.
            requested_date: Requested local date YYYY-MM-DD in America/New_York; advisory.
            system_size_kw_ac: Requested AC system size in decimal kW, greater than 0.
            inverter_model: Inverter model supplied by the installer.
            installer_license: Installer license identifier, e.g. GA-EC-11842.
            submitted_at: ISO 8601 UTC submission timestamp, not after current_time.
            notes: Installer notes; null when none.

        Returns:
            The stored inspection request with exactly the 15 received wire fields; its request_id and request_version are the citation an examination must answer. An exact duplicate, an out-of-order version or a malformed value returns an error object and writes nothing.
        """
        try:
            project_id = _check_str(project_id, "project_id")
            request_id = _check_str(request_id, "request_id")
            request_version = _check_int(request_version, "request_version", minimum=1)
            supersedes_version = _check_opt_int(supersedes_version, "supersedes_version", minimum=1)
            status = _check_literal(status, _LITERAL_VALUES["request_status"], "status")
            site_id = _check_str(site_id, "site_id")
            permit_id = _check_str(permit_id, "permit_id")
            permit_version = _check_int(permit_version, "permit_version", minimum=1)
            inspection_type = _check_literal(
                inspection_type, _LITERAL_VALUES["inspection_type"], "inspection_type"
            )
            requested_date = _parse_date(requested_date, "requested_date")
            size_ac = _check_number(system_size_kw_ac, "system_size_kw_ac")
            inverter_model = _check_str(inverter_model, "inverter_model")
            installer_license = _check_str(installer_license, "installer_license")
            submitted_dt = _parse_ts(submitted_at, "submitted_at")
            if submitted_dt > self._now():
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"submitted_at {submitted_at} is after the current time "
                    f"{self.config.current_time}; a request can only be imported once it was sent.",
                    field="submitted_at",
                )
            notes = _opt_text(notes, "notes")
            chain = self._request_chain(project_id, request_id)
            existing = self._find_request(project_id, request_id, request_version)
            payload = {
                "project_id": project_id,
                "request_id": request_id,
                "request_version": request_version,
                "supersedes_version": supersedes_version,
                "status": status,
                "site_id": site_id,
                "permit_id": permit_id,
                "permit_version": permit_version,
                "inspection_type": inspection_type,
                "requested_date": requested_date.isoformat(),
                "system_size_kw_ac": size_ac,
                "inverter_model": inverter_model,
                "installer_license": installer_license,
                "submitted_at": submitted_at,
                "notes": notes,
            }
            if existing is not None:
                if existing.model_dump() == payload:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Inspection request {request_id} version {request_version} is already held "
                        "with identical values; no write was made.",
                        field="request_version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Inspection request {request_id} version {request_version} is already held with "
                    "different values; a correction must arrive as the next request_version naming the "
                    "prior version.",
                    field="request_version",
                )
            if request_version == 1:
                if supersedes_version is not None:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"request_version 1 of {request_id} must carry supersedes_version null; "
                        f"received {supersedes_version}.",
                        field="supersedes_version",
                    )
            else:
                if not chain:
                    raise _Refusal(
                        "MISSING_PREDECESSOR",
                        f"request_version {request_version} of {request_id} was imported before version "
                        "1; send the versions in order.",
                        field="request_version",
                    )
                highest = chain[-1].request_version
                if request_version <= highest:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"request_version {request_version} of {request_id} is not newer than the held "
                        f"version {highest}; the next acceptable version is {highest + 1}.",
                        field="request_version",
                    )
                if request_version > highest + 1:
                    raise _Refusal(
                        "MISSING_PREDECESSOR",
                        f"request_version {request_version} of {request_id} skips the missing "
                        f"predecessor; the next acceptable version is {highest + 1}.",
                        field="request_version",
                    )
                if supersedes_version != highest:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"supersedes_version must be the immediately prior request_version {highest} of "
                        f"{request_id}; received {supersedes_version}.",
                        field="supersedes_version",
                    )
            record = _build(InspectionRequest, payload, field="request_id")
            stored_key = _request_key(project_id, request_id, request_version)
            if stored_key in self.config.inspection_requests:
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Inspection request {request_id} version {request_version} already occupies "
                    "storage; no write was made.",
                    field="request_version",
                )
            self.config.inspection_requests[stored_key] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    # -- tools: readback ---------------------------------------------------

    @tool
    def list_permit_decisions(
        self,
        project_id: Optional[str] = None,
        permit_id: Optional[str] = None,
        permit_version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read received permit decisions with currentness and inspection authority.

        Args:
            project_id: Optional project filter, e.g. SOL-2026-0042.
            permit_id: Optional permit document filter, e.g. BP-2026-0451.
            permit_version: Optional exact permit version filter.
            current_only: When true, return only the current version of each permit document; default false.

        Returns:
            {"records": [...]} sorted by project_id, permit_id and permit_version. Each record carries every received wire field plus is_current and authorizes_inspection, which is true only for a current APPROVED or APPROVED_WITH_CONDITIONS permit that has not passed its expires_on local date.
        """
        try:
            if project_id is not None:
                project_id = _check_str(project_id, "project_id")
            if permit_id is not None:
                permit_id = _check_str(permit_id, "permit_id")
            if permit_version is not None:
                permit_version = _check_int(permit_version, "permit_version", minimum=1)
            current_only = _check_bool(current_only, "current_only")
            today = self._today()
            chains: Dict[tuple, List[PermitDecision]] = {}
            for record in self.config.permit_decisions.values():
                if project_id is not None and record.project_id != project_id:
                    continue
                if permit_id is not None and record.permit_id != permit_id:
                    continue
                chains.setdefault((record.project_id, record.permit_id), []).append(record)
            rows: List[dict] = []
            for chain in chains.values():
                chain.sort(key=lambda rec: rec.permit_version)
                top = chain[-1]
                current_version = (
                    top.permit_version
                    if top.status not in ("WITHDRAWN", "EXPIRED")
                    else None
                )
                for record in chain:
                    is_current = current_version == record.permit_version
                    if current_only and not is_current:
                        continue
                    if permit_version is not None and record.permit_version != permit_version:
                        continue
                    row = record.model_dump()
                    row["is_current"] = is_current
                    row["authorizes_inspection"] = bool(
                        is_current
                        and record.status in ("APPROVED", "APPROVED_WITH_CONDITIONS")
                        and self._valid_on(record.expires_on, today)
                    )
                    rows.append(row)
            rows.sort(key=lambda row: (row["project_id"], row["permit_id"], row["permit_version"]))
            return {"records": rows}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_inspection_requests(
        self,
        project_id: Optional[str] = None,
        request_id: Optional[str] = None,
        request_version: Optional[int] = None,
        current_only: bool = False,
    ) -> dict:
        """Read received inspection requests with currentness flags.

        Args:
            project_id: Optional project filter, e.g. SOL-2026-0042.
            request_id: Optional inspection request filter, e.g. INS-2026-0063.
            request_version: Optional exact request version filter.
            current_only: When true, return only the current version of each request; default false.

        Returns:
            {"records": [...]} sorted by project_id, request_id and request_version. Each record carries every received wire field plus is_current, which is true only for the highest version of the request when its status is SUBMITTED; a WITHDRAWN highest version leaves nothing current.
        """
        try:
            if project_id is not None:
                project_id = _check_str(project_id, "project_id")
            if request_id is not None:
                request_id = _check_str(request_id, "request_id")
            if request_version is not None:
                request_version = _check_int(request_version, "request_version", minimum=1)
            current_only = _check_bool(current_only, "current_only")
            chains: Dict[tuple, List[InspectionRequest]] = {}
            for record in self.config.inspection_requests.values():
                if project_id is not None and record.project_id != project_id:
                    continue
                if request_id is not None and record.request_id != request_id:
                    continue
                chains.setdefault((record.project_id, record.request_id), []).append(record)
            rows: List[dict] = []
            for chain in chains.values():
                chain.sort(key=lambda rec: rec.request_version)
                top = chain[-1]
                current_version = top.request_version if top.status == "SUBMITTED" else None
                for record in chain:
                    is_current = current_version == record.request_version
                    if current_only and not is_current:
                        continue
                    if request_version is not None and record.request_version != request_version:
                        continue
                    row = record.model_dump()
                    row["is_current"] = is_current
                    rows.append(row)
            rows.sort(
                key=lambda row: (row["project_id"], row["request_id"], row["request_version"])
            )
            return {"records": rows}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_inspection_checklists(
        self,
        inspection_type: Optional[
            Literal["ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"]
        ] = None,
    ) -> dict:
        """List the agency checklist item codes required for an inspection type.

        Args:
            inspection_type: Optional ROUGH_IN, FINAL_ELECTRICAL, RECOMBINER or STORAGE filter; all types when omitted.

        Returns:
            {"items": [...]} sorted by inspection_type and sequence; each item has inspection_type, item_code, description and sequence. A recorded examination must supply exactly one result for every item_code of its inspection type.
        """
        try:
            if inspection_type is not None:
                inspection_type = _check_literal(
                    inspection_type, _LITERAL_VALUES["inspection_type"], "inspection_type"
                )
            items = [
                item
                for item in self.config.checklist_items.values()
                if inspection_type is None or item.inspection_type == inspection_type
            ]
            items.sort(key=lambda item: (item.inspection_type, item.sequence, item.item_code))
            return {"items": [item.model_dump() for item in items]}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_inspector_credentials(self, active_only: bool = False) -> dict:
        """List the agency inspector roster with credential status.

        Args:
            active_only: When true, return only credentials that are active and not past their expires_on local date; default false.

        Returns:
            {"credentials": [...]} sorted by inspector_license; each entry has inspector_license, inspector_name, active and expires_on. Only an active, unexpired credential is accepted when an examination is recorded.
        """
        try:
            active_only = _check_bool(active_only, "active_only")
            today = self._today()
            rows = []
            for credential in self.config.inspector_credentials.values():
                if active_only and not (
                    credential.active and self._valid_on(credential.expires_on, today)
                ):
                    continue
                rows.append(credential.model_dump())
            rows.sort(key=lambda row: row["inspector_license"])
            return {"credentials": rows}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_inspection_examinations(
        self,
        project_id: Optional[str] = None,
        inspection_id: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "VOID"]] = None,
    ) -> dict:
        """Read local examination records, including voided history.

        Args:
            project_id: Optional project filter, e.g. SOL-2026-0042.
            inspection_id: Optional examination identifier filter, e.g. EIR-2026-0088.
            status: Optional ACTIVE or VOID examination status filter.

        Returns:
            {"records": [...]} sorted by recorded_at; each record carries every examination field plus has_exported_report, true once any report version exists for that inspection_id and the examination is therefore locked.
        """
        try:
            if project_id is not None:
                project_id = _check_str(project_id, "project_id")
            if inspection_id is not None:
                inspection_id = _check_str(inspection_id, "inspection_id")
            if status is not None:
                status = _check_literal(status, _LITERAL_VALUES["examination_status"], "status")
            rows = []
            for record in self.config.inspection_examinations.values():
                if project_id is not None and record.project_id != project_id:
                    continue
                if inspection_id is not None and record.inspection_id != inspection_id:
                    continue
                if status is not None and record.status != status:
                    continue
                row = record.model_dump()
                row["has_exported_report"] = any(
                    report.inspection_id == record.inspection_id
                    for report in self.config.inspection_reports.values()
                )
                rows.append((_parse_ts(record.recorded_at, "recorded_at"), record.inspection_id, row))
            rows.sort(key=lambda entry: (entry[0], entry[1]))
            return {"records": [entry[2] for entry in rows]}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_inspection_report_drafts(
        self,
        project_id: Optional[str] = None,
        inspection_id: Optional[str] = None,
    ) -> dict:
        """Read unsent report drafts before export.

        Args:
            project_id: Optional project filter, e.g. SOL-2026-0042.
            inspection_id: Optional examination identifier filter, e.g. EIR-2026-0088.

        Returns:
            {"drafts": [...]} sorted by updated_at; each draft carries every report field that would be exported plus draft_id, report_version, examination_revision, created_at and updated_at. Pass draft_id to export_inspection_report or discard_inspection_report_draft.
        """
        try:
            if project_id is not None:
                project_id = _check_str(project_id, "project_id")
            if inspection_id is not None:
                inspection_id = _check_str(inspection_id, "inspection_id")
            rows = []
            for draft in self.config.report_drafts.values():
                if project_id is not None and draft.project_id != project_id:
                    continue
                if inspection_id is not None and draft.inspection_id != inspection_id:
                    continue
                rows.append((_parse_ts(draft.updated_at, "updated_at"), draft.draft_id, draft.model_dump()))
            rows.sort(key=lambda entry: (entry[0], entry[1]))
            return {"drafts": [entry[2] for entry in rows]}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_inspection_reports(
        self,
        project_id: Optional[str] = None,
        inspection_id: Optional[str] = None,
        report_version: Optional[int] = None,
        status: Optional[Literal["PASS", "FAIL", "VOID"]] = None,
        current_only: bool = False,
    ) -> dict:
        """Read exported report history with close-out authority flags.

        Args:
            project_id: Optional project filter, e.g. SOL-2026-0042.
            inspection_id: Optional examination identifier filter, e.g. EIR-2026-0088.
            report_version: Optional exact report version filter.
            status: Optional PASS, FAIL or VOID status filter.
            current_only: When true, return only the current version of each inspection; default false.

        Returns:
            {"records": [...]} sorted by inspection_id and report_version. Each record carries every exported wire field plus is_current, expired and authorizes_close_out; close-out authority is true only for a current unexpired PASS whose cited permit version and request version are still current.
        """
        try:
            if project_id is not None:
                project_id = _check_str(project_id, "project_id")
            if inspection_id is not None:
                inspection_id = _check_str(inspection_id, "inspection_id")
            if report_version is not None:
                report_version = _check_int(report_version, "report_version", minimum=1)
            if status is not None:
                status = _check_literal(status, _LITERAL_VALUES["report_status"], "status")
            current_only = _check_bool(current_only, "current_only")
            today = self._today()
            chains: Dict[str, List[InspectionReport]] = {}
            for record in self.config.inspection_reports.values():
                if project_id is not None and record.project_id != project_id:
                    continue
                if inspection_id is not None and record.inspection_id != inspection_id:
                    continue
                chains.setdefault(record.inspection_id, []).append(record)
            rows: List[dict] = []
            for chain in chains.values():
                chain.sort(key=lambda rec: rec.report_version)
                top = chain[-1]
                current_version = top.report_version if top.status != "VOID" else None
                for record in chain:
                    is_current = current_version == record.report_version
                    if current_only and not is_current:
                        continue
                    if report_version is not None and record.report_version != report_version:
                        continue
                    if status is not None and record.status != status:
                        continue
                    current_permit = self._current_permit(record.project_id, record.permit_id)
                    permit_ok = bool(
                        current_permit is not None
                        and current_permit.permit_version == record.permit_version
                        and current_permit.status in ("APPROVED", "APPROVED_WITH_CONDITIONS")
                        and self._valid_on(current_permit.expires_on, today)
                    )
                    current_request = self._current_request(record.project_id, record.request_id)
                    request_ok = bool(
                        current_request is not None
                        and current_request.request_version == record.request_version
                        and current_request.status == "SUBMITTED"
                    )
                    open_on = self._valid_on(record.valid_through, today)
                    row = record.model_dump()
                    row["is_current"] = is_current
                    row["expired"] = bool(record.status == "PASS" and not open_on)
                    row["authorizes_close_out"] = bool(
                        is_current and record.status == "PASS" and open_on and permit_ok and request_ok
                    )
                    rows.append(row)
            rows.sort(key=lambda row: (row["inspection_id"], row["report_version"]))
            return {"records": rows}
        except _Refusal as exc:
            return exc.envelope()

    # -- tools: examinations ----------------------------------------------

    @tool
    def record_inspection_examination(
        self,
        project_id: str,
        request_id: str,
        request_version: int,
        permit_id: str,
        permit_version: int,
        inspected_at: str,
        inspector_license: str,
        checklist_results: list,
        findings: Optional[str] = None,
    ) -> dict:
        """Record the agency's on-site examination of one physical inspection visit.

        The cited request version must be the current version with status SUBMITTED and the cited
        permit version must be the current APPROVED or APPROVED_WITH_CONDITIONS version it names,
        unexpired, on the same project and site, with the requested AC size within the approved AC
        size. inspected_at must be at or after the request's submitted_at and not after current_time.

        Args:
            project_id: Project the examination belongs to, e.g. SOL-2026-0042.
            request_id: Inspection request to answer, e.g. INS-2026-0063.
            request_version: Exact current request version to answer.
            permit_id: Permit identifier cited by that request, e.g. BP-2026-0451.
            permit_version: Exact current permit version the request cites.
            inspected_at: ISO 8601 UTC instant of the visit, at or after submitted_at and not after current_time.
            inspector_license: Active, unexpired credential from list_inspector_credentials.
            checklist_results: Exactly one {"item_code","result":"PASS|FAIL|NOT_APPLICABLE","note":str|null} per item_code from list_inspection_checklists for the request's inspection_type.
            findings: Inspector narrative findings; null when none.

        Returns:
            The stored examination with its assigned inspection_id (EIR-2026-####), checklist results in template order, revision 1 and recorded_at; use inspection_id in save_inspection_report_draft. A refused gate returns an error object naming the current permit or request version.
        """
        try:
            project_id = _check_str(project_id, "project_id")
            request_id = _check_str(request_id, "request_id")
            request_version = _check_int(request_version, "request_version", minimum=1)
            permit_id = _check_str(permit_id, "permit_id")
            permit_version = _check_int(permit_version, "permit_version", minimum=1)
            inspector_license = _check_str(inspector_license, "inspector_license")
            findings = _opt_text(findings, "findings")
            request, permit = self._resolve_authoritative_pair(
                project_id, request_id, request_version, permit_id, permit_version
            )
            resolved_checklist = self._check_checklist(checklist_results, request.inspection_type)
            inspected_dt = _parse_ts(inspected_at, "inspected_at")
            submitted_dt = _parse_ts(request.submitted_at, "submitted_at")
            if inspected_dt < submitted_dt:
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"inspected_at {inspected_at} precedes the submission time "
                    f"{request.submitted_at} of inspection request {request_id} version "
                    f"{request_version}; the visit cannot predate the request.",
                    field="inspected_at",
                )
            if inspected_dt > self._now():
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"inspected_at {inspected_at} is after the current time "
                    f"{self.config.current_time}; record the examination once the visit has occurred.",
                    field="inspected_at",
                )
            self._check_credential(inspector_license)
            inspection_id, sequence = self._next_examination_id()
            payload = {
                "inspection_id": inspection_id,
                "project_id": request.project_id,
                "site_id": request.site_id,
                "request_id": request.request_id,
                "request_version": request.request_version,
                "permit_id": permit.permit_id,
                "permit_version": permit.permit_version,
                "inspection_type": request.inspection_type,
                "inspected_at": inspected_at,
                "inspector_license": inspector_license,
                "checklist_results": [item.model_dump() for item in resolved_checklist],
                "findings": findings,
                "status": "ACTIVE",
                "revision": 1,
                "recorded_at": self.config.current_time,
                "amendments": [],
                "void_reason": None,
                "voided_at": None,
            }
            record = _build(InspectionExamination, payload, field="inspection_id")
            self.config.inspection_examinations[inspection_id] = record
            self.config.examination_seq = sequence
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def amend_inspection_examination(
        self,
        inspection_id: str,
        reason: str,
        checklist_results: Optional[list] = None,
        findings: Optional[str] = _SENTINEL,
        inspected_at: Optional[str] = None,
        inspector_license: Optional[str] = None,
    ) -> dict:
        """Correct an examination's checklist, findings, inspection time or credential.

        Allowed only while the examination is ACTIVE and before any report version exists for it.
        The citation fields (project, site, request, permit, inspection type) can never be amended;
        void the examination and record a new one instead. At least one field must really change.

        Args:
            inspection_id: Examination to amend, e.g. EIR-2026-0088.
            reason: Required non-empty reason stored in the amendment audit trail.
            checklist_results: Optional full replacement checklist, one result per template item for the stored inspection_type.
            findings: Replacement findings; omit to keep the current text, pass null to clear it.
            inspected_at: Optional corrected ISO 8601 UTC instant, at or after the request's submitted_at and not after current_time.
            inspector_license: Optional replacement active, unexpired credential.

        Returns:
            The amended examination with revision incremented, the new amendment entry and unchanged citation fields. An existing unsent draft becomes stale and must be saved again; refusals return an error object and write nothing.
        """
        try:
            inspection_id = _check_str(inspection_id, "inspection_id")
            reason = _check_str(reason, "reason")
            record = self.config.inspection_examinations.get(inspection_id)
            if record is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Examination {inspection_id} is not held; list_inspection_examinations shows the "
                    "recorded examinations.",
                    field="inspection_id",
                )
            if record.status == "VOID":
                raise _Refusal(
                    "TERMINAL_STATE",
                    f"Examination {inspection_id} is VOID and can no longer be amended; record a new "
                    "examination against the current request and permit versions.",
                    field="inspection_id",
                )
            if any(
                report.inspection_id == inspection_id
                for report in self.config.inspection_reports.values()
            ):
                raise _Refusal(
                    "REPORT_ALREADY_EXPORTED",
                    f"Examination {inspection_id} is locked because a report version has been exported "
                    "for it; correct the report with a new report_version via "
                    "save_inspection_report_draft, or export a VOID version and re-inspect under a new "
                    "inspection_id.",
                    field="inspection_id",
                )
            changes: Dict[str, object] = {}
            changed_fields: List[str] = []

            if checklist_results is not None:
                resolved = self._check_checklist(checklist_results, record.inspection_type)
                if [item.model_dump() for item in resolved] != [
                    item.model_dump() for item in record.checklist_results
                ]:
                    changes["checklist_results"] = [item.model_dump() for item in resolved]
                    changed_fields.append("checklist_results")

            if findings is not _SENTINEL:
                new_findings = _opt_text(findings, "findings")
                if new_findings != record.findings:
                    changes["findings"] = new_findings
                    changed_fields.append("findings")

            if inspected_at is not None:
                new_inspected = _parse_ts(inspected_at, "inspected_at")
                if new_inspected != _parse_ts(record.inspected_at, "inspected_at"):
                    changes["inspected_at"] = inspected_at
                    changed_fields.append("inspected_at")

            if inspector_license is not None:
                new_license = _check_str(inspector_license, "inspector_license")
                if new_license != record.inspector_license:
                    changes["inspector_license"] = new_license
                    changed_fields.append("inspector_license")

            if not changed_fields:
                raise _Refusal(
                    "NO_CHANGE",
                    f"Examination {inspection_id} was not changed: no supplied value differs from the "
                    "stored record.",
                    field="inspection_id",
                )

            request = self._find_request(
                record.project_id, record.request_id, record.request_version
            )
            if request is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Examination {inspection_id} cites inspection request {record.request_id} version "
                    f"{record.request_version}, which is no longer held.",
                    field="request_id",
                )
            resulting = record.model_dump()
            resulting.update(changes)
            checked_inspected = _parse_ts(resulting["inspected_at"], "inspected_at")
            if checked_inspected < _parse_ts(request.submitted_at, "submitted_at"):
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"inspected_at {resulting['inspected_at']} precedes the submission time "
                    f"{request.submitted_at} of the cited request.",
                    field="inspected_at",
                )
            if checked_inspected > self._now():
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"inspected_at {resulting['inspected_at']} is after the current time "
                    f"{self.config.current_time}.",
                    field="inspected_at",
                )
            self._check_credential(resulting["inspector_license"])

            resulting["revision"] = record.revision + 1
            amendments = [entry.model_dump() for entry in record.amendments]
            amendments.append(
                {
                    "amended_at": self.config.current_time,
                    "reason": reason,
                    "changed_fields": changed_fields,
                }
            )
            resulting["amendments"] = amendments
            updated = _build(InspectionExamination, resulting, field="inspection_id")
            self.config.inspection_examinations[inspection_id] = updated
            return updated.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def void_inspection_examination(self, inspection_id: str, void_reason: str) -> dict:
        """Void a never-reported examination that must not be reported.

        Terminal for that examination: no later amendment, draft or report may use it. Requires
        that no report version and no unsent draft exists for the inspection_id.

        Args:
            inspection_id: Examination to void, e.g. EIR-2026-0088.
            void_reason: Required non-empty reason the examination must not be reported.

        Returns:
            The voided examination with status VOID, void_reason and voided_at. If a report version exists, export a VOID report version instead; if a draft exists, discard it with discard_inspection_report_draft first.
        """
        try:
            inspection_id = _check_str(inspection_id, "inspection_id")
            void_reason = _check_str(void_reason, "void_reason")
            record = self.config.inspection_examinations.get(inspection_id)
            if record is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Examination {inspection_id} is not held; list_inspection_examinations shows the "
                    "recorded examinations.",
                    field="inspection_id",
                )
            if record.status == "VOID":
                raise _Refusal(
                    "TERMINAL_STATE",
                    f"Examination {inspection_id} is already VOID.",
                    field="inspection_id",
                )
            if any(
                report.inspection_id == inspection_id
                for report in self.config.inspection_reports.values()
            ):
                raise _Refusal(
                    "REPORT_ALREADY_EXPORTED",
                    f"Examination {inspection_id} already has an exported report version; retract it "
                    "with a VOID report version via save_inspection_report_draft and "
                    "export_inspection_report.",
                    field="inspection_id",
                )
            draft = self._draft_for(inspection_id)
            if draft is not None:
                raise _Refusal(
                    "DRAFT_EXISTS",
                    f"Examination {inspection_id} has unsent draft {draft.draft_id}; discard it with "
                    "discard_inspection_report_draft before voiding the examination.",
                    field="inspection_id",
                )
            payload = record.model_dump()
            payload["status"] = "VOID"
            payload["void_reason"] = void_reason
            payload["voided_at"] = self.config.current_time
            updated = _build(InspectionExamination, payload, field="inspection_id")
            self.config.inspection_examinations[inspection_id] = updated
            return updated.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    # -- tools: report drafts and export ----------------------------------

    @tool
    def save_inspection_report_draft(
        self,
        inspection_id: str,
        status: Literal["PASS", "FAIL", "VOID"],
        supersedes_report_version: Optional[int] = None,
        findings: Optional[str] = _SENTINEL,
        inspected_at: Optional[str] = None,
        valid_through: Optional[str] = _SENTINEL,
    ) -> dict:
        """Create or update the single unsent report draft for an examination.

        With no exported report this is the first report (version 1, supersedes_version null, status
        PASS or FAIL). With exported reports this is a correction: supersedes_report_version must be
        the highest exported version and the draft becomes that version plus one. A PASS draft needs
        no FAIL checklist item in the examination; a FAIL draft needs non-empty findings. Permit and
        request currentness are re-checked at export, not here.

        Args:
            inspection_id: Examination whose report version is being prepared, e.g. EIR-2026-0088.
            status: PASS, FAIL or VOID; VOID only retracts an exported non-VOID report.
            supersedes_report_version: Prior exported report_version; omit or null for the first report, required for a correction.
            findings: Findings to export; omit to inherit the base record's text, pass null for none.
            inspected_at: Optional ISO 8601 UTC instant; must equal the superseded report's instant unless that report is VOID, and must not precede the request or follow current_time.
            valid_through: America/New_York expiry date YYYY-MM-DD; omit to inherit the base record, pass null for no stated expiry.

        Returns:
            The saved draft with draft_id, report_version, supersedes_version, examination_revision and timestamps; pass draft_id to export_inspection_report. Nothing is sent until export, and a refusal returns an error object without writing.
        """
        try:
            inspection_id = _check_str(inspection_id, "inspection_id")
            status = _check_literal(status, _LITERAL_VALUES["report_status"], "status")
            supersedes_report_version = _check_opt_int(
                supersedes_report_version, "supersedes_report_version", minimum=1
            )
            record = self.config.inspection_examinations.get(inspection_id)
            if record is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Examination {inspection_id} is not held; record it with "
                    "record_inspection_examination first.",
                    field="inspection_id",
                )
            if record.status == "VOID":
                raise _Refusal(
                    "TERMINAL_STATE",
                    f"Examination {inspection_id} is VOID and cannot be reported; record a new "
                    "examination.",
                    field="inspection_id",
                )
            chain = self._report_chain(inspection_id)
            highest = chain[-1] if chain else None
            if highest is None:
                if supersedes_report_version is not None:
                    raise _Refusal(
                        "SUPERSEDES_MISMATCH",
                        f"No report version exists for examination {inspection_id}; omit "
                        "supersedes_report_version to prepare report version 1.",
                        field="supersedes_report_version",
                    )
                if status == "VOID":
                    raise _Refusal(
                        "VOID_REQUIRES_EXISTING_REPORT",
                        f"Examination {inspection_id} has no exported report version to void; use "
                        "void_inspection_examination or prepare a PASS or FAIL report.",
                        field="status",
                    )
                report_version = 1
                supersedes_version = None
                base_findings = record.findings
                base_inspected_at = record.inspected_at
                base_valid_through = None
            else:
                if supersedes_report_version is None:
                    raise _Refusal(
                        "SUPERSEDES_MISMATCH",
                        f"Examination {inspection_id} already has exported report version "
                        f"{highest.report_version}; a correction must name it in "
                        "supersedes_report_version.",
                        field="supersedes_report_version",
                    )
                if supersedes_report_version != highest.report_version:
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"supersedes_report_version must be the highest exported report version "
                        f"{highest.report_version} of examination {inspection_id}.",
                        field="supersedes_report_version",
                    )
                if status == "VOID" and highest.status == "VOID":
                    raise _Refusal(
                        "VOID_ALREADY_TERMINAL",
                        f"Report version {highest.report_version} of examination {inspection_id} is "
                        "already VOID; a replacement report must supersede it with PASS or FAIL.",
                        field="status",
                    )
                report_version = highest.report_version + 1
                supersedes_version = highest.report_version
                base_findings = highest.findings
                base_inspected_at = highest.inspected_at
                base_valid_through = highest.valid_through

            request = self._find_request(
                record.project_id, record.request_id, record.request_version
            )
            if request is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Examination {inspection_id} cites inspection request {record.request_id} "
                    f"version {record.request_version}, which is not held.",
                    field="request_id",
                )

            resolved_findings = base_findings if findings is _SENTINEL else _opt_text(findings, "findings")
            if inspected_at is None:
                resolved_inspected_at = base_inspected_at
            else:
                inspected_dt = _parse_ts(inspected_at, "inspected_at")
                if highest is not None and highest.status != "VOID":
                    if inspected_dt != _parse_ts(highest.inspected_at, "inspected_at"):
                        raise _Refusal(
                            "INSPECTED_AT_MISMATCH",
                            f"A findings correction must keep inspected_at "
                            f"{highest.inspected_at}; to correct the inspection time, first export a "
                            "VOID report version and then a replacement report version naming it.",
                            field="inspected_at",
                        )
                resolved_inspected_at = inspected_at
            resolved_valid_through = (
                base_valid_through if valid_through is _SENTINEL else _opt_text(valid_through, "valid_through")
            )
            if resolved_valid_through is not None:
                _parse_date(resolved_valid_through, "valid_through")

            checked_inspected = _parse_ts(resolved_inspected_at, "inspected_at")
            if checked_inspected < _parse_ts(request.submitted_at, "submitted_at"):
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"inspected_at {resolved_inspected_at} precedes the submission time "
                    f"{request.submitted_at} of inspection request {request.request_id} version "
                    f"{request.request_version}.",
                    field="inspected_at",
                )
            if checked_inspected > self._now():
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"inspected_at {resolved_inspected_at} is after the current time "
                    f"{self.config.current_time}.",
                    field="inspected_at",
                )
            if resolved_valid_through is not None:
                if _parse_date(resolved_valid_through, "valid_through") < _eastern_date(
                    checked_inspected
                ):
                    raise _Refusal(
                        "VALID_THROUGH_INVALID",
                        f"valid_through {resolved_valid_through} is before the America/New_York date of "
                        f"inspected_at {resolved_inspected_at}.",
                        field="valid_through",
                    )
            if status == "PASS":
                failed = [
                    item.item_code for item in record.checklist_results if item.result == "FAIL"
                ]
                if failed:
                    raise _Refusal(
                        "PASS_CONFLICTS_WITH_FAILED_ITEM",
                        f"Examination {inspection_id} records FAIL for checklist item "
                        f"{', '.join(failed)}; a PASS report cannot be prepared from it.",
                        field="status",
                    )
            if status == "FAIL" and not (resolved_findings and resolved_findings.strip()):
                raise _Refusal(
                    "FINDINGS_REQUIRED",
                    "A FAIL report requires non-empty findings describing the failed items.",
                    field="findings",
                )
            self._check_credential(record.inspector_license)

            existing_draft = self._draft_for(inspection_id)
            if existing_draft is not None:
                draft_id = existing_draft.draft_id
                created_at = existing_draft.created_at
                sequence = self.config.report_draft_seq
            else:
                draft_id, sequence = self._next_draft_id()
                created_at = self.config.current_time
            payload = {
                "draft_id": draft_id,
                "inspection_id": inspection_id,
                "project_id": record.project_id,
                "site_id": record.site_id,
                "request_id": record.request_id,
                "request_version": record.request_version,
                "permit_id": record.permit_id,
                "permit_version": record.permit_version,
                "inspection_type": record.inspection_type,
                "report_version": report_version,
                "supersedes_version": supersedes_version,
                "status": status,
                "inspected_at": resolved_inspected_at,
                "findings": resolved_findings,
                "inspector_license": record.inspector_license,
                "valid_through": resolved_valid_through,
                "examination_revision": record.revision,
                "created_at": created_at,
                "updated_at": self.config.current_time,
            }
            draft = _build(ReportDraft, payload, field="draft_id")
            for key in [
                key
                for key, row in self.config.report_drafts.items()
                if row.inspection_id == inspection_id and key != draft_id
            ]:
                del self.config.report_drafts[key]
            self.config.report_drafts[draft_id] = draft
            self.config.report_draft_seq = sequence
            return draft.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def discard_inspection_report_draft(self, draft_id: str) -> dict:
        """Discard one unsent report draft without creating any wire trace.

        Never touches an exported report version.

        Args:
            draft_id: Unsent draft to delete, from save_inspection_report_draft or list_inspection_report_drafts.

        Returns:
            {"draft_id": ..., "discarded": true}. An unknown draft_id returns a NOT_FOUND error object and writes nothing.
        """
        try:
            draft_id = _check_str(draft_id, "draft_id")
            if draft_id not in self.config.report_drafts:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Report draft {draft_id} is not held; list_inspection_report_drafts shows the "
                    "unsent drafts.",
                    field="draft_id",
                )
            del self.config.report_drafts[draft_id]
            return {"draft_id": draft_id, "discarded": True}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_inspection_report(self, draft_id: str) -> dict:
        """Export one prepared draft as the agency's versioned inspection report.

        The identical flat payload is delivered to AthensSolarWorks and NorthGeorgiaElectric. All
        gate conditions are re-verified at send time: the examination is ACTIVE, the cited request
        version and permit version are still current (permit APPROVED or APPROVED_WITH_CONDITIONS and
        unexpired), project and site agree, the requested AC size is within the approved AC size, the
        draft inspection type matches the request, the inspector credential is active and the
        inspected_at is consistent with the request and current_time.

        Args:
            draft_id: Unsent draft to send, from save_inspection_report_draft or list_inspection_report_drafts.

        Returns:
            The exported report with its 15 wire fields (project_id, site_id, inspection_id, report_version, supersedes_version, status, request and permit citations, inspection_type, inspected_at, findings, inspector_license, valid_through). A refusal returns an error object and delivers nothing to either recipient.
        """
        try:
            draft_id = _check_str(draft_id, "draft_id")
            draft = self.config.report_drafts.get(draft_id)
            if draft is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Report draft {draft_id} is not held; list_inspection_report_drafts shows the "
                    "unsent drafts.",
                    field="draft_id",
                )
            record = self.config.inspection_examinations.get(draft.inspection_id)
            if record is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"Report draft {draft_id} cites examination {draft.inspection_id}, which is not "
                    "held.",
                    field="inspection_id",
                )
            if record.status == "VOID":
                raise _Refusal(
                    "TERMINAL_STATE",
                    f"Examination {record.inspection_id} is VOID; discard draft {draft_id} and record a "
                    "new examination.",
                    field="inspection_id",
                )
            request, permit = self._resolve_authoritative_pair(
                draft.project_id,
                draft.request_id,
                draft.request_version,
                draft.permit_id,
                draft.permit_version,
            )
            if draft.inspection_type != request.inspection_type:
                raise _Refusal(
                    "INSPECTION_TYPE_MISMATCH",
                    f"Report draft {draft_id} inspection_type {draft.inspection_type} does not match "
                    f"the cited request's {request.inspection_type}.",
                    field="inspection_type",
                )
            if draft.inspection_type != record.inspection_type:
                raise _Refusal(
                    "INSPECTION_TYPE_MISMATCH",
                    f"Report draft {draft_id} inspection_type {draft.inspection_type} does not match "
                    f"examination {record.inspection_id} {record.inspection_type}.",
                    field="inspection_type",
                )
            if draft.site_id != request.site_id or draft.site_id != record.site_id:
                raise _Refusal(
                    "SUBJECT_MISMATCH",
                    f"Report draft {draft_id} site_id {draft.site_id} does not match the cited request "
                    f"site {request.site_id} and examination site {record.site_id}.",
                    field="site_id",
                )
            self._check_credential(draft.inspector_license)
            inspected_dt = _parse_ts(draft.inspected_at, "inspected_at")
            if inspected_dt < _parse_ts(request.submitted_at, "submitted_at"):
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"inspected_at {draft.inspected_at} precedes the request submission time "
                    f"{request.submitted_at}.",
                    field="inspected_at",
                )
            if inspected_dt > self._now():
                raise _Refusal(
                    "INVALID_TIMESTAMP",
                    f"inspected_at {draft.inspected_at} is after the current time "
                    f"{self.config.current_time}.",
                    field="inspected_at",
                )
            chain = self._report_chain(draft.inspection_id)
            highest = chain[-1] if chain else None
            expected_version = highest.report_version + 1 if highest is not None else 1
            expected_supersedes = highest.report_version if highest is not None else None
            if (
                draft.report_version != expected_version
                or draft.supersedes_version != expected_supersedes
            ):
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Report draft {draft_id} would be version {draft.report_version} superseding "
                    f"{draft.supersedes_version}, but examination {draft.inspection_id} now requires "
                    f"version {expected_version} superseding {expected_supersedes}; save the draft "
                    "again.",
                    field="report_version",
                )
            if highest is None:
                if draft.examination_revision != record.revision:
                    raise _Refusal(
                        "STALE_DRAFT",
                        f"Examination {record.inspection_id} was amended to revision {record.revision} "
                        f"after draft {draft_id} was saved at revision {draft.examination_revision}; "
                        "save the draft again before export.",
                        field="examination_revision",
                    )
            elif highest.status != "VOID":
                if inspected_dt != _parse_ts(highest.inspected_at, "inspected_at"):
                    raise _Refusal(
                        "INSPECTED_AT_MISMATCH",
                        f"A correction of report version {highest.report_version} must keep "
                        f"inspected_at {highest.inspected_at}; export a VOID version first to correct "
                        "the inspection time.",
                        field="inspected_at",
                    )
            if draft.status == "VOID" and (highest is None or highest.status == "VOID"):
                raise _Refusal(
                    "VOID_REQUIRES_EXISTING_REPORT",
                    f"A VOID report version must retract an existing non-VOID report; examination "
                    f"{draft.inspection_id} has no such current report version.",
                    field="status",
                )
            if draft.status == "PASS":
                failed = [
                    item.item_code for item in record.checklist_results if item.result == "FAIL"
                ]
                if failed:
                    raise _Refusal(
                        "PASS_CONFLICTS_WITH_FAILED_ITEM",
                        f"Examination {record.inspection_id} records FAIL for checklist item "
                        f"{', '.join(failed)}; a PASS report cannot be exported.",
                        field="status",
                    )
            if draft.status == "FAIL" and not (draft.findings and draft.findings.strip()):
                raise _Refusal(
                    "FINDINGS_REQUIRED",
                    "A FAIL report requires non-empty findings describing the failed items.",
                    field="findings",
                )
            if draft.valid_through is not None:
                if _parse_date(draft.valid_through, "valid_through") < _eastern_date(inspected_dt):
                    raise _Refusal(
                        "VALID_THROUGH_INVALID",
                        f"valid_through {draft.valid_through} is before the America/New_York date of "
                        f"inspected_at {draft.inspected_at}.",
                        field="valid_through",
                    )
            payload = {
                "project_id": record.project_id,
                "site_id": record.site_id,
                "inspection_id": record.inspection_id,
                "report_version": draft.report_version,
                "supersedes_version": draft.supersedes_version,
                "status": draft.status,
                "request_id": draft.request_id,
                "request_version": draft.request_version,
                "permit_id": draft.permit_id,
                "permit_version": draft.permit_version,
                "inspection_type": draft.inspection_type,
                "inspected_at": draft.inspected_at,
                "findings": draft.findings,
                "inspector_license": draft.inspector_license,
                "valid_through": draft.valid_through,
            }
            report = _build(InspectionReport, payload, field="inspection_id")
            stored_key = _report_key(
                report.project_id, report.inspection_id, report.report_version
            )
            if stored_key in self.config.inspection_reports:
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Report version {report.report_version} of examination "
                    f"{report.inspection_id} is already exported; save the draft again.",
                    field="report_version",
                )
            self.config.inspection_reports[stored_key] = report
            del self.config.report_drafts[draft_id]
            return report.model_dump()
        except _Refusal as exc:
            return exc.envelope()


DATABASE_SCHEMA = [
    PermitDecision,
    InspectionRequest,
    ChecklistResult,
    Amendment,
    InspectionExamination,
    InspectionReport,
    ReportDraft,
    InspectorCredential,
    ChecklistItem,
    MainModel,
]

TOOL_CLASS = PiedmontElectricalInspection
