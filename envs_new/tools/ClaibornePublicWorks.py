"""Claiborne Public Works county project-engineer console (CumberlandCultureReview).

Local project-owner seat of the 2026 Section 106 cultural-resources review for the
Cumberland Plateau 138-kV Transmission Project (Scott County, Tennessee).
"""

import functools
import re
from datetime import date
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

SURVEY_TYPES = ("PHASE_I", "PHASE_II", "MONITORING")
RECOMMENDATIONS = (
    "NO_HISTORIC_PROPERTIES",
    "ELIGIBLE",
    "NOT_ELIGIBLE",
    "AVOIDANCE",
    "DATA_RECOVERY",
)
DETERMINATIONS = ("NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK")
TRIBAL_RESPONSES = ("CONCUR", "OBJECT", "NO_COMMENT")
CLEARANCE_STATUSES = ("CLEARED", "CLEARED_WITH_CONDITIONS", "NOT_CLEARED")
RECORD_STATUSES = ("FINAL", "CORRECTED", "WITHDRAWN")
WORK_ORDER_STATUSES = ("ISSUED", "WITHDRAWN")
REFERENCE_TYPES = ("PROJECT", "SEG", "FACILITY")
REPORT_TYPES = (
    "SURVEY_REPORT",
    "ELIGIBILITY_DETERMINATION",
    "TRIBAL_CONCURRENCE",
    "CLEARANCE_REPORT",
)

SEASON_START = date(2026, 4, 15)
SEASON_END = date(2026, 10, 31)
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        self.payload = {"error": error, "success": False}


def _safe(fn):
    """Return refusal envelopes instead of raising, leaving state untouched."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except _Refusal as exc:
            return exc.payload
        except Exception as exc:  # noqa: BLE001 - tool boundary must not raise
            return {"error": {"code": "INTERNAL_ERROR", "message": str(exc)}, "success": False}

    return wrapper


# --------------------------------------------------------------------------- #
# Entity models
# --------------------------------------------------------------------------- #
class Project(BaseModel):
    project_id: str = Field(description="Operational project business ID used on every wire; TNP-138KV-2026-03.")
    project_reference_id: str = Field(description="Stable reference-catalog key PROJECT-TNP-138KV-2026-03; never substituted for project_id on a wire.")
    display_name: str = Field(description="Cumberland Plateau 138-kV Transmission Project.")
    county: str = Field(description="County of record; Scott County.")
    state: str = Field(description="State of record; Tennessee.")
    institution_id: str = Field(description="Common institution identifier; CUMBERLAND-138KV-2026.")
    time_zone: str = Field(default="America/New_York", description="IANA time zone for calendar dates, field dates and season windows.")
    owner_facility_reference: str = Field(description="Owner facility reference row; FAC-CPW-01.")


class RouteSegment(BaseModel):
    route_segment_id: str = Field(description="Operational route-segment ID; SEG-SC-07.")
    project_id: str = Field(description="Owning project; TNP-138KV-2026-03.")
    display_name: str = Field(description="Scott County route segment.")
    reference_id: str = Field(description="Stable reference row; SEG-SC-07.")


class ReferenceEntry(BaseModel):
    reference_id: str = Field(description="Stable reference identifier, e.g. PROJECT-TNP-138KV-2026-03, SEG-SC-07 or FAC-CPW-01.")
    reference_type: Literal["PROJECT", "SEG", "FACILITY"] = Field(description="Reference family: PROJECT, SEG or FACILITY.")
    display_name: str = Field(description="Human-readable reference name.")
    related_business_id: Optional[str] = Field(default=None, description="Operational business ID related to the row; null when none is stated.")


class WorkOrderDraft(BaseModel):
    work_order_id: str = Field(description="Operator-assigned business ID, unique among drafts and sent work orders.")
    project_id: str = Field(description="Owning project; must exist and own the route segment.")
    route_segment_id: str = Field(description="Route segment under the project.")
    survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"] = Field(description="PHASE_I, PHASE_II or MONITORING.")
    requested_start_date: str = Field(description="America/New_York calendar date within the 2026 season 2026-04-15..2026-10-31.")


class WorkOrderVersion(BaseModel):
    work_order_id: str = Field(description="Business ID; WITHDRAWN is terminal for the ID.")
    project_id: str = Field(description="Owning project; immutable once sent.")
    route_segment_id: str = Field(description="Route segment under the project; immutable once sent.")
    survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"] = Field(description="PHASE_I, PHASE_II or MONITORING.")
    requested_start_date: str = Field(description="America/New_York calendar date within the 2026 season.")
    issued_at: str = Field(description="Timezone-aware instant stamped from current_time on export, correction or withdrawal.")
    version: int = Field(ge=1, description="Integer >= 1; the highest version for the ID is current.")
    status: Literal["ISSUED", "WITHDRAWN"] = Field(description="ISSUED or WITHDRAWN.")


class ReceivedSurveyReport(BaseModel):
    survey_report_id: str = Field(description="CRM SurveyReport business ID.")
    work_order_id: str = Field(description="Cited work order; must exist locally.")
    work_order_version: int = Field(ge=1, description="Cited work-order version; must be the current ISSUED version at import.")
    project_id: str = Field(description="Project ID; must match the cited work order.")
    route_segment_id: str = Field(description="Route segment; must match the cited work order.")
    survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"] = Field(description="Must match the cited work order.")
    field_start_date: str = Field(description="America/New_York calendar date; stored verbatim.")
    field_end_date: str = Field(description="America/New_York calendar date; stored verbatim.")
    findings_summary: str = Field(description="Free-text findings; not parsed into structured records.")
    recommendation: Literal["NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "AVOIDANCE", "DATA_RECOVERY"] = Field(description="Survey recommendation enum.")
    version: int = Field(ge=1, description="Integer >= 1; the highest version for the ID is current.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(description="FINAL, CORRECTED or WITHDRAWN; WITHDRAWN is terminal.")


class ReceivedEligibilityDetermination(BaseModel):
    determination_id: str = Field(description="SHPO EligibilityDetermination business ID.")
    survey_report_id: str = Field(description="Cited survey report; must exist locally.")
    survey_report_version: int = Field(ge=1, description="Cited survey-report version; must be current and not WITHDRAWN at import.")
    project_id: str = Field(description="Project ID; must match the cited survey report.")
    route_segment_id: str = Field(description="Route segment; must match the cited survey report.")
    determination: Literal["NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK"] = Field(description="SHPO determination enum.")
    conditions: Optional[str] = Field(default=None, description="Null means no conditions; otherwise a non-empty string.")
    version: int = Field(ge=1, description="Integer >= 1; the highest version for the ID is current.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(description="FINAL, CORRECTED or WITHDRAWN; WITHDRAWN is terminal.")


class ReceivedTribalConcurrence(BaseModel):
    concurrence_id: str = Field(description="THPO TribalConcurrence business ID.")
    consultation_id: str = Field(description="Cited consultation package ID; preserved as the peer asserted it.")
    consultation_version: int = Field(ge=1, description="Cited consultation package version; preserved without local verification.")
    project_id: str = Field(description="Project ID; must be a local project.")
    response: Literal["CONCUR", "OBJECT", "NO_COMMENT"] = Field(description="Tribal response enum.")
    conditions: Optional[str] = Field(default=None, description="Null means no conditions; otherwise a non-empty string.")
    version: int = Field(ge=1, description="Integer >= 1; the highest version for the ID is current.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(description="FINAL, CORRECTED or WITHDRAWN; WITHDRAWN is terminal.")


class ReceivedClearanceReport(BaseModel):
    clearance_report_id: str = Field(description="CRM ClearanceReport business ID.")
    work_order_id: str = Field(description="Cited work order; must exist locally.")
    work_order_version: int = Field(ge=1, description="Cited work-order version; must be current and ISSUED at import.")
    project_id: str = Field(description="Project ID; must match all cited records.")
    route_segment_id: str = Field(description="Route segment; must match all cited records.")
    survey_report_id: str = Field(description="Cited survey report; must exist locally.")
    survey_report_version: int = Field(ge=1, description="Cited survey-report version; must be current and not WITHDRAWN at import.")
    determination_id: str = Field(description="Cited SHPO determination; must exist locally.")
    determination_version: int = Field(ge=1, description="Cited determination version; must be current and not WITHDRAWN at import.")
    concurrence_id: str = Field(description="Cited THPO concurrence; must exist locally.")
    concurrence_version: int = Field(ge=1, description="Cited concurrence version; must be current and not WITHDRAWN at import.")
    clearance_status: Literal["CLEARED", "CLEARED_WITH_CONDITIONS", "NOT_CLEARED"] = Field(description="CLEARED, CLEARED_WITH_CONDITIONS or NOT_CLEARED.")
    version: int = Field(ge=1, description="Integer >= 1; the highest version for the ID is current.")
    status: Literal["FINAL", "CORRECTED", "WITHDRAWN"] = Field(description="FINAL, CORRECTED or WITHDRAWN; WITHDRAWN is terminal.")


class LocalProjectClearance(BaseModel):
    local_clearance_id: str = Field(description="Generated local ID, format LPC-2026-NNNN in creation order.")
    project_id: str = Field(description="Project being released; must exist.")
    route_segment_id: str = Field(description="Segment being released; must belong to the project.")
    clearance_report_id: str = Field(description="Cited CRM clearance report.")
    clearance_report_version: int = Field(ge=1, description="Exact cited clearance-report version; must be current when recorded.")
    clearance_status: Literal["CLEARED", "CLEARED_WITH_CONDITIONS"] = Field(description="Copied from the report; CLEARED or CLEARED_WITH_CONDITIONS only.")
    conditions_acknowledged: bool = Field(description="True when the operator has acknowledged conditions; required true for CLEARED_WITH_CONDITIONS.")
    conditions_note: Optional[str] = Field(default=None, description="Null or a non-empty note/reference to the current determination or concurrence conditions.")
    recorded_at: str = Field(description="Timezone-aware instant stamped from current_time when recorded.")
    status: Literal["ACTIVE", "VOIDED"] = Field(default="ACTIVE", description="ACTIVE or VOIDED; voided records remain readable.")
    void_reason: Optional[str] = Field(default=None, description="Null unless voided; the recorded reason.")
    voided_at: Optional[str] = Field(default=None, description="Null unless voided; timezone-aware instant from current_time.")


# --------------------------------------------------------------------------- #
# Opening fixtures
# --------------------------------------------------------------------------- #
def _default_projects() -> Dict[str, Project]:
    return {
        "TNP-138KV-2026-03": Project(
            project_id="TNP-138KV-2026-03",
            project_reference_id="PROJECT-TNP-138KV-2026-03",
            display_name="Cumberland Plateau 138-kV Transmission Project",
            county="Scott County",
            state="Tennessee",
            institution_id="CUMBERLAND-138KV-2026",
            time_zone="America/New_York",
            owner_facility_reference="FAC-CPW-01",
        )
    }


def _default_route_segments() -> Dict[str, RouteSegment]:
    return {
        "SEG-SC-07": RouteSegment(
            route_segment_id="SEG-SC-07",
            project_id="TNP-138KV-2026-03",
            display_name="Scott County route segment",
            reference_id="SEG-SC-07",
        )
    }


def _default_reference_entries() -> Dict[str, ReferenceEntry]:
    return {
        "PROJECT-TNP-138KV-2026-03": ReferenceEntry(
            reference_id="PROJECT-TNP-138KV-2026-03",
            reference_type="PROJECT",
            display_name="Cumberland Plateau 138-kV Transmission Project",
            related_business_id="TNP-138KV-2026-03",
        ),
        "SEG-SC-07": ReferenceEntry(
            reference_id="SEG-SC-07",
            reference_type="SEG",
            display_name="Scott County route segment",
            related_business_id="TNP-138KV-2026-03",
        ),
        "FAC-CPW-01": ReferenceEntry(
            reference_id="FAC-CPW-01",
            reference_type="FACILITY",
            display_name="Claiborne Public Works",
            related_business_id=None,
        ),
    }


def _default_work_order_versions() -> Dict[str, WorkOrderVersion]:
    opening = WorkOrderVersion(
        work_order_id="CRW-2026-0014",
        project_id="TNP-138KV-2026-03",
        route_segment_id="SEG-SC-07",
        survey_type="PHASE_I",
        requested_start_date="2026-04-20",
        issued_at="2026-04-06T12:30:00Z",
        version=1,
        status="ISSUED",
    )
    return {"CRW-2026-0014#v1": opening}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-04-06T13:00:00+00:00", description="Current instant (timezone-aware ISO 8601) owned by the runtime; tools stamp new records from it.")
    projects: Dict[str, Project] = Field(default_factory=_default_projects, description="Local project-owner records keyed by project_id.")
    route_segments: Dict[str, RouteSegment] = Field(default_factory=_default_route_segments, description="Local route segments keyed by route_segment_id.")
    reference_entries: Dict[str, ReferenceEntry] = Field(default_factory=_default_reference_entries, description="Stable reference rows keyed by reference_id.")
    work_order_drafts: Dict[str, WorkOrderDraft] = Field(default_factory=dict, description="Unsent work-order drafts keyed by work_order_id.")
    work_order_versions: Dict[str, WorkOrderVersion] = Field(default_factory=_default_work_order_versions, description="Sent work-order versions keyed by '<work_order_id>#v<version>'.")
    received_survey_reports: Dict[str, ReceivedSurveyReport] = Field(default_factory=dict, description="Project-owner copies of CRM survey reports keyed by '<survey_report_id>#v<version>'.")
    received_eligibility_determinations: Dict[str, ReceivedEligibilityDetermination] = Field(default_factory=dict, description="Project-owner copies of SHPO determinations keyed by '<determination_id>#v<version>'.")
    received_tribal_concurrences: Dict[str, ReceivedTribalConcurrence] = Field(default_factory=dict, description="Project-owner copies of THPO concurrences keyed by '<concurrence_id>#v<version>'.")
    received_clearance_reports: Dict[str, ReceivedClearanceReport] = Field(default_factory=dict, description="Project-owner copies of CRM clearance reports keyed by '<clearance_report_id>#v<version>'.")
    local_clearances: Dict[str, LocalProjectClearance] = Field(default_factory=dict, description="County construction-release records keyed by local_clearance_id.")
    local_clearance_seq: int = Field(default=0, ge=0, description="Runtime-owned counter for generated local clearance IDs.")


# --------------------------------------------------------------------------- #
# Pure helpers
# --------------------------------------------------------------------------- #
def _vkey(business_id: str, version: int) -> str:
    return f"{business_id}#v{version}"


def _versions(store, business_id: str, id_field: str) -> List[BaseModel]:
    rows = [row for row in store.values() if getattr(row, id_field) == business_id]
    rows.sort(key=lambda row: row.version)
    return rows


def _current_row(store, business_id: str, id_field: str):
    rows = _versions(store, business_id, id_field)
    return rows[-1] if rows else None


def _row_at(store, business_id: str, version: int, id_field: str):
    for row in store.values():
        if getattr(row, id_field) == business_id and row.version == version:
            return row
    return None


def _grouped(store, id_field: str) -> Dict[str, List[BaseModel]]:
    groups: Dict[str, List[BaseModel]] = {}
    for row in store.values():
        groups.setdefault(getattr(row, id_field), []).append(row)
    for rows in groups.values():
        rows.sort(key=lambda row: row.version)
    return groups


def _work_order_citation_problem(state: MainModel, work_order_id: str, version: int) -> Optional[str]:
    row = _row_at(state.work_order_versions, work_order_id, version, "work_order_id")
    if row is None:
        known = [r.version for r in _versions(state.work_order_versions, work_order_id, "work_order_id")]
        return f"work order {work_order_id!r} version {version} is not present locally (stored versions: {known or 'none'})"
    current = _current_row(state.work_order_versions, work_order_id, "work_order_id")
    if current.version != row.version:
        return f"work order {work_order_id!r} is cited at version {row.version} but the current version is {current.version}"
    if row.status != "ISSUED":
        return f"work order {work_order_id!r} version {row.version} has status {row.status}, not ISSUED"
    return None


def _record_citation_problem(store, id_field: str, business_id: str, version: int, label: str) -> Optional[str]:
    row = _row_at(store, business_id, version, id_field)
    if row is None:
        known = [r.version for r in _versions(store, business_id, id_field)]
        return f"{label} {business_id!r} version {version} is not present locally (stored versions: {known or 'none'})"
    current = _current_row(store, business_id, id_field)
    if current.version != row.version:
        return f"{label} {business_id!r} is cited at version {row.version} but the current version is {current.version}"
    if row.status == "WITHDRAWN":
        return f"{label} {business_id!r} version {row.version} is WITHDRAWN"
    return None


def _citation_problems(state: MainModel, report: ReceivedClearanceReport) -> List[str]:
    problems: List[str] = []
    for problem in (
        _work_order_citation_problem(state, report.work_order_id, report.work_order_version),
        _record_citation_problem(state.received_survey_reports, "survey_report_id", report.survey_report_id, report.survey_report_version, "survey report"),
        _record_citation_problem(state.received_eligibility_determinations, "determination_id", report.determination_id, report.determination_version, "eligibility determination"),
        _record_citation_problem(state.received_tribal_concurrences, "concurrence_id", report.concurrence_id, report.concurrence_version, "tribal concurrence"),
    ):
        if problem:
            problems.append(problem)
    return problems


def _citation_link_problems(state: MainModel, report: ReceivedClearanceReport) -> List[str]:
    """Structural link check: cited records exist and cross-references agree.

    Currentness is deliberately not checked: a later upstream version legitimately makes a
    retained clearance report stale on readback (is_stale), which is still a valid state.
    """
    problems: List[str] = []
    work_order = _row_at(state.work_order_versions, report.work_order_id, report.work_order_version, "work_order_id")
    survey_report = _row_at(state.received_survey_reports, report.survey_report_id, report.survey_report_version, "survey_report_id")
    determination = _row_at(
        state.received_eligibility_determinations, report.determination_id, report.determination_version, "determination_id"
    )
    concurrence = _row_at(state.received_tribal_concurrences, report.concurrence_id, report.concurrence_version, "concurrence_id")

    if work_order is None:
        problems.append(f"work order {report.work_order_id!r} version {report.work_order_version} is not present locally")
    if survey_report is None:
        problems.append(f"survey report {report.survey_report_id!r} version {report.survey_report_version} is not present locally")
    if determination is None:
        problems.append(
            f"eligibility determination {report.determination_id!r} version {report.determination_version} is not present locally"
        )
    if concurrence is None:
        problems.append(f"tribal concurrence {report.concurrence_id!r} version {report.concurrence_version} is not present locally")

    if work_order is not None and survey_report is not None:
        if (survey_report.work_order_id, survey_report.work_order_version) != (report.work_order_id, report.work_order_version):
            problems.append(
                f"survey report {report.survey_report_id!r} names work order {survey_report.work_order_id!r} version "
                f"{survey_report.work_order_version}, not {report.work_order_id!r} version {report.work_order_version}"
            )
    if survey_report is not None and determination is not None:
        if (determination.survey_report_id, determination.survey_report_version) != (
            report.survey_report_id,
            report.survey_report_version,
        ):
            problems.append(
                f"eligibility determination {report.determination_id!r} names survey report {determination.survey_report_id!r} "
                f"version {determination.survey_report_version}, not {report.survey_report_id!r} version {report.survey_report_version}"
            )
    for label, cited in (
        ("work order", work_order),
        ("survey report", survey_report),
        ("eligibility determination", determination),
        ("tribal concurrence", concurrence),
    ):
        if cited is None:
            continue
        cited_segment = getattr(cited, "route_segment_id", None)
        if cited.project_id != report.project_id or (cited_segment is not None and cited_segment != report.route_segment_id):
            problems.append(
                f"cited {label} covers project/segment {cited.project_id!r}/{cited_segment!r}, not "
                f"{report.project_id!r}/{report.route_segment_id!r}"
            )
    return problems


def _local_clearance_effective_status(state: MainModel, lpc: LocalProjectClearance) -> str:
    if lpc.status == "VOIDED":
        return "VOIDED"
    report = _row_at(state.received_clearance_reports, lpc.clearance_report_id, lpc.clearance_report_version, "clearance_report_id")
    if report is None:
        return "STALE"
    current = _current_row(state.received_clearance_reports, lpc.clearance_report_id, "clearance_report_id")
    if current.version != report.version:
        return "STALE"
    if report.status == "WITHDRAWN":
        return "STALE"
    if _citation_problems(state, report):
        return "STALE"
    return "ACTIVE"


def _wire_work_order(row: WorkOrderVersion) -> dict:
    return {
        "work_order_id": row.work_order_id,
        "project_id": row.project_id,
        "route_segment_id": row.route_segment_id,
        "survey_type": row.survey_type,
        "requested_start_date": row.requested_start_date,
        "issued_at": row.issued_at,
        "version": row.version,
        "status": row.status,
    }


def _wire_survey_report(row: ReceivedSurveyReport) -> dict:
    return {
        "survey_report_id": row.survey_report_id,
        "work_order_id": row.work_order_id,
        "work_order_version": row.work_order_version,
        "project_id": row.project_id,
        "route_segment_id": row.route_segment_id,
        "survey_type": row.survey_type,
        "field_start_date": row.field_start_date,
        "field_end_date": row.field_end_date,
        "findings_summary": row.findings_summary,
        "recommendation": row.recommendation,
        "version": row.version,
        "status": row.status,
    }


def _wire_determination(row: ReceivedEligibilityDetermination) -> dict:
    return {
        "determination_id": row.determination_id,
        "survey_report_id": row.survey_report_id,
        "survey_report_version": row.survey_report_version,
        "project_id": row.project_id,
        "route_segment_id": row.route_segment_id,
        "determination": row.determination,
        "conditions": row.conditions,
        "version": row.version,
        "status": row.status,
    }


def _wire_concurrence(row: ReceivedTribalConcurrence) -> dict:
    return {
        "concurrence_id": row.concurrence_id,
        "consultation_id": row.consultation_id,
        "consultation_version": row.consultation_version,
        "project_id": row.project_id,
        "response": row.response,
        "conditions": row.conditions,
        "version": row.version,
        "status": row.status,
    }


def _wire_clearance_report(row: ReceivedClearanceReport) -> dict:
    return {
        "clearance_report_id": row.clearance_report_id,
        "work_order_id": row.work_order_id,
        "work_order_version": row.work_order_version,
        "project_id": row.project_id,
        "route_segment_id": row.route_segment_id,
        "survey_report_id": row.survey_report_id,
        "survey_report_version": row.survey_report_version,
        "determination_id": row.determination_id,
        "determination_version": row.determination_version,
        "concurrence_id": row.concurrence_id,
        "concurrence_version": row.concurrence_version,
        "clearance_status": row.clearance_status,
        "version": row.version,
        "status": row.status,
    }


def _require_str(value, field: str) -> str:
    if not isinstance(value, str) or isinstance(value, bool) or value == "":
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a non-empty string, got {value!r}", field)
    return value


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or isinstance(value, bool):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a string, got {value!r}", field)
    return value


def _optional_text(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str) or isinstance(value, bool):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be null or a non-empty string, got {value!r}", field)
    if value == "":
        raise _Refusal("VALIDATION_ERROR", f"{field} must be null or a non-empty string; null means no conditions", field)
    return value


def _require_int(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer >= {minimum}, got {value!r}", field)
    if value < minimum:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer >= {minimum}, got {value!r}", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be true or false, got {value!r}", field)
    return value


def _require_enum(value, field: str, allowed) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise _Refusal("VALIDATION_ERROR", f"{field} must be one of {', '.join(allowed)}, got {value!r}", field)
    return value


def _parse_calendar_date(value, field: str) -> date:
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise _Refusal("VALIDATION_ERROR", f"{field} must be a calendar date in YYYY-MM-DD form, got {value!r}", field)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal("VALIDATION_ERROR", f"{field} {value!r} is not a real calendar date", field)


def _season_date(value, field: str) -> date:
    parsed = _parse_calendar_date(value, field)
    if parsed < SEASON_START or parsed > SEASON_END:
        raise _Refusal(
            "VALIDATION_ERROR",
            f"{field} {value!r} is outside the 2026 field survey season 2026-04-15 through 2026-10-31 inclusive (America/New_York)",
            field,
        )
    return parsed


def _in_season(field_start_date: str, field_end_date: str) -> bool:
    try:
        start = date.fromisoformat(field_start_date)
        end = date.fromisoformat(field_end_date)
    except ValueError:
        return False
    return SEASON_START <= start <= SEASON_END and SEASON_START <= end <= SEASON_END


def _import_guard(store, id_field: str, business_id: str, version: int, status: str, payload: dict, label: str):
    """Common duplicate / integrity / terminal / version-sequence gate."""
    rows = _versions(store, business_id, id_field)
    for row in rows:
        if row.version == version:
            if row.model_dump() == payload:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"{label} {business_id!r} version {version} is already stored with identical values; the duplicate import was refused without a write",
                    id_field,
                )
            raise _Refusal(
                "INTEGRITY_CONFLICT",
                f"{label} {business_id!r} version {version} is already stored with different values; corrections must use the next higher version",
                id_field,
            )
    for row in rows:
        if row.status == "WITHDRAWN":
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"{label} {business_id!r} version {row.version} is WITHDRAWN, which is terminal for that business ID; a new business ID is required",
                id_field,
            )
    if version == 1 and status != "FINAL":
        raise _Refusal(
            "VALIDATION_ERROR",
            f"the first stored version of {label} {business_id!r} must have status FINAL, got {status!r}",
            "status",
        )
    if not rows:
        if version != 1:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"{label} {business_id!r} has no stored version; the first import must be version 1, got {version}",
                "version",
            )
        return None
    current = rows[-1]
    if version == current.version + 1:
        return current
    if version < current.version:
        return current
    raise _Refusal(
        "VALIDATION_ERROR",
        f"{label} {business_id!r} version {version} would skip a version; the next acceptable version is {current.version + 1}",
        "version",
    )


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/projects",
        "/route_segments",
        "/reference_entries",
        "/work_order_drafts",
        "/work_order_versions",
        "/received_survey_reports",
        "/received_eligibility_determinations",
        "/received_tribal_concurrences",
        "/received_clearance_reports",
        "/local_clearances",
    ],
    "advance": [],
    "protected": [
        "/projects/*/project_id",
        "/projects/*/project_reference_id",
        "/route_segments/*/route_segment_id",
        "/reference_entries/*/reference_id",
        "/work_order_versions/*/work_order_id",
        "/received_survey_reports/*/survey_report_id",
        "/received_eligibility_determinations/*/determination_id",
        "/received_tribal_concurrences/*/concurrence_id",
        "/received_clearance_reports/*/clearance_report_id",
        "/local_clearances/*/local_clearance_id",
    ],
    "collections": {
        "/local_clearances": {
            "key": "local_clearance_id",
            "counter": "/local_clearance_seq",
            "counter_prefix": "LPC-2026-",
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check local reference and status invariants without mutating either input."""
    state = MainModel.model_validate(after)

    for segment_id, segment in state.route_segments.items():
        if segment.project_id not in state.projects:
            raise ValueError(
                f"route segment {segment_id!r} names project_id {segment.project_id!r}, which is not a local project; "
                f"accepted values: {sorted(state.projects)}"
            )

    for project_id, project in state.projects.items():
        if project.project_reference_id not in state.reference_entries:
            raise ValueError(
                f"project {project_id!r} names project_reference_id {project.project_reference_id!r}, which is not a reference entry; "
                f"accepted values: {sorted(state.reference_entries)}"
            )
        if project.owner_facility_reference not in state.reference_entries:
            raise ValueError(
                f"project {project_id!r} names owner_facility_reference {project.owner_facility_reference!r}, which is not a reference entry; "
                f"accepted values: {sorted(state.reference_entries)}"
            )

    work_orders = _grouped(state.work_order_versions, "work_order_id")
    for work_order_id, rows in work_orders.items():
        versions = [row.version for row in rows]
        if versions != list(range(1, len(versions) + 1)):
            raise ValueError(f"work order {work_order_id!r} versions {versions} must be contiguous starting at 1")
        for row in rows:
            segment = state.route_segments.get(row.route_segment_id)
            if segment is None or segment.project_id != row.project_id:
                raise ValueError(
                    f"work order {work_order_id!r} version {row.version} cites route_segment_id {row.route_segment_id!r} "
                    f"which does not belong to project_id {row.project_id!r}"
                )
            if not (SEASON_START <= date.fromisoformat(row.requested_start_date) <= SEASON_END):
                raise ValueError(
                    f"work order {work_order_id!r} version {row.version} requested_start_date {row.requested_start_date!r} "
                    f"is outside 2026-04-15 through 2026-10-31"
                )
    for work_order_id, draft in state.work_order_drafts.items():
        if work_order_id in work_orders:
            raise ValueError(f"draft {work_order_id!r} duplicates an already sent work-order ID")
        segment = state.route_segments.get(draft.route_segment_id)
        if segment is None or segment.project_id != draft.project_id:
            raise ValueError(
                f"work order draft {work_order_id!r} cites route_segment_id {draft.route_segment_id!r} "
                f"which does not belong to project_id {draft.project_id!r}"
            )

    for key, report in state.received_survey_reports.items():
        work_order = _row_at(state.work_order_versions, report.work_order_id, report.work_order_version, "work_order_id")
        if work_order is None:
            raise ValueError(
                f"survey report {report.survey_report_id!r} version {report.version} cites work order "
                f"{report.work_order_id!r} version {report.work_order_version}, which is not present locally"
            )
        if (report.project_id, report.route_segment_id, report.survey_type) != (
            work_order.project_id,
            work_order.route_segment_id,
            work_order.survey_type,
        ):
            raise ValueError(
                f"survey report {report.survey_report_id!r} version {report.version} project/segment/survey_type "
                f"{report.project_id!r}/{report.route_segment_id!r}/{report.survey_type!r} must match work order "
                f"{report.work_order_id!r} version {report.work_order_version}"
            )

    for key, determination in state.received_eligibility_determinations.items():
        report = _row_at(state.received_survey_reports, determination.survey_report_id, determination.survey_report_version, "survey_report_id")
        if report is None:
            raise ValueError(
                f"eligibility determination {determination.determination_id!r} version {determination.version} cites survey report "
                f"{determination.survey_report_id!r} version {determination.survey_report_version}, which is not present locally"
            )
        if (determination.project_id, determination.route_segment_id) != (report.project_id, report.route_segment_id):
            raise ValueError(
                f"eligibility determination {determination.determination_id!r} version {determination.version} project/segment "
                f"{determination.project_id!r}/{determination.route_segment_id!r} must match survey report "
                f"{determination.survey_report_id!r} version {determination.survey_report_version}"
            )

    for key, concurrence in state.received_tribal_concurrences.items():
        if concurrence.project_id not in state.projects:
            raise ValueError(
                f"tribal concurrence {concurrence.concurrence_id!r} version {concurrence.version} names project_id "
                f"{concurrence.project_id!r}, which is not a local project; accepted values: {sorted(state.projects)}"
            )

    for key, report in state.received_clearance_reports.items():
        problems = _citation_link_problems(state, report)
        if problems:
            raise ValueError(
                f"clearance report {report.clearance_report_id!r} version {report.version} has invalid citations: {'; '.join(problems)}"
            )

    active_by_segment: Dict[tuple, str] = {}
    for local_id, lpc in state.local_clearances.items():
        report = _row_at(state.received_clearance_reports, lpc.clearance_report_id, lpc.clearance_report_version, "clearance_report_id")
        if report is None:
            raise ValueError(
                f"local clearance {local_id!r} cites clearance report {lpc.clearance_report_id!r} version "
                f"{lpc.clearance_report_version}, which is not present locally"
            )
        if lpc.clearance_status == "CLEARED_WITH_CONDITIONS" and not (lpc.conditions_acknowledged and lpc.conditions_note):
            raise ValueError(
                f"local clearance {local_id!r} is CLEARED_WITH_CONDITIONS and requires conditions_acknowledged true plus "
                f"a non-empty conditions_note"
            )
        if _local_clearance_effective_status(state, lpc) == "ACTIVE":
            segment_key = (lpc.project_id, lpc.route_segment_id)
            if segment_key in active_by_segment:
                raise ValueError(
                    f"local clearances {active_by_segment[segment_key]!r} and {local_id!r} are both effectively ACTIVE for "
                    f"project {lpc.project_id!r} segment {lpc.route_segment_id!r}; void one before recording another"
                )
            active_by_segment[segment_key] = local_id

    if mode == "advance":
        for pointer in (
            "projects",
            "route_segments",
            "reference_entries",
            "work_order_versions",
            "received_survey_reports",
            "received_eligibility_determinations",
            "received_tribal_concurrences",
            "received_clearance_reports",
        ):
            before_rows = before.get(pointer) or {}
            after_rows = after.get(pointer) or {}
            for key, value in before_rows.items():
                if key not in after_rows:
                    raise ValueError(f"advance may not remove committed {pointer} record {key!r}")
                if after_rows[key] != value:
                    raise ValueError(f"advance may not rewrite committed {pointer} record {key!r}")


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #
class ClaibornePublicWorks:
    """County project-engineer console for the Cumberland Plateau 138-kV transmission project."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------ internals
    def _install(self, candidate: MainModel) -> None:
        self.config = MainModel.model_validate(candidate.model_dump())

    def _require_project(self, project_id: str) -> Project:
        project = self.config.projects.get(project_id)
        if project is None:
            raise _Refusal(
                "NOT_FOUND",
                f"project_id {project_id!r} is not a local project; known projects: {sorted(self.config.projects)}",
                "project_id",
            )
        return project

    def _require_segment(self, project_id: str, route_segment_id: str) -> RouteSegment:
        segment = self.config.route_segments.get(route_segment_id)
        if segment is None:
            raise _Refusal(
                "NOT_FOUND",
                f"route_segment_id {route_segment_id!r} is not a local route segment; known segments: {sorted(self.config.route_segments)}",
                "route_segment_id",
            )
        if segment.project_id != project_id:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"route segment {route_segment_id!r} belongs to project {segment.project_id!r}, not {project_id!r}",
                "route_segment_id",
            )
        return segment

    def _next_local_clearance_id(self) -> str:
        seq = self.config.local_clearance_seq
        while True:
            seq += 1
            candidate = f"LPC-2026-{seq:04d}"
            if candidate not in self.config.local_clearances:
                return candidate

    def _survey_report_view(self, row: ReceivedSurveyReport) -> dict:
        groups = _grouped(self.config.received_survey_reports, "survey_report_id")
        current_version = groups[row.survey_report_id][-1].version
        view = _wire_survey_report(row)
        view["is_current"] = row.version == current_version
        view["field_dates_in_season"] = _in_season(row.field_start_date, row.field_end_date)
        return view

    def _determination_view(self, row: ReceivedEligibilityDetermination) -> dict:
        groups = _grouped(self.config.received_eligibility_determinations, "determination_id")
        current_version = groups[row.determination_id][-1].version
        view = _wire_determination(row)
        view["is_current"] = row.version == current_version
        return view

    def _concurrence_view(self, row: ReceivedTribalConcurrence) -> dict:
        groups = _grouped(self.config.received_tribal_concurrences, "concurrence_id")
        current_version = groups[row.concurrence_id][-1].version
        view = _wire_concurrence(row)
        view["is_current"] = row.version == current_version
        return view

    def _clearance_report_view(self, row: ReceivedClearanceReport) -> dict:
        groups = _grouped(self.config.received_clearance_reports, "clearance_report_id")
        current_version = groups[row.clearance_report_id][-1].version
        view = _wire_clearance_report(row)
        view["is_current"] = row.version == current_version
        view["is_stale"] = bool(_citation_problems(self.config, row))
        return view

    def _local_clearance_view(self, row: LocalProjectClearance) -> dict:
        return {
            "local_clearance_id": row.local_clearance_id,
            "project_id": row.project_id,
            "route_segment_id": row.route_segment_id,
            "clearance_report_id": row.clearance_report_id,
            "clearance_report_version": row.clearance_report_version,
            "clearance_status": row.clearance_status,
            "conditions_acknowledged": row.conditions_acknowledged,
            "conditions_note": row.conditions_note,
            "recorded_at": row.recorded_at,
            "status": row.status,
            "void_reason": row.void_reason,
            "voided_at": row.voided_at,
            "effective_status": _local_clearance_effective_status(self.config, row),
        }

    # ---------------------------------------------------------------- reads
    @tool
    @_safe
    def list_projects(self) -> dict:
        """List the local project-owner records of this county console.

        Returns:
            dict: {"projects": [...]} with project_id, project_reference_id, display_name, county,
            state, institution_id, time_zone and owner_facility_reference for each project.
        """
        return {
            "projects": [
                {
                    "project_id": project.project_id,
                    "project_reference_id": project.project_reference_id,
                    "display_name": project.display_name,
                    "county": project.county,
                    "state": project.state,
                    "institution_id": project.institution_id,
                    "time_zone": project.time_zone,
                    "owner_facility_reference": project.owner_facility_reference,
                }
                for project in sorted(self.config.projects.values(), key=lambda project: project.project_id)
            ]
        }

    @tool
    @_safe
    def list_route_segments(self, project_id: Optional[str] = None) -> dict:
        """List local route segments, optionally restricted to one project.

        Args:
            project_id: Operational project ID from list_projects; when omitted all segments are
                returned. An unknown value yields an empty list.

        Returns:
            dict: {"route_segments": [...]} with route_segment_id, project_id, display_name and
            reference_id for each segment.
        """
        if project_id is not None:
            _require_str(project_id, "project_id")
        segments = sorted(self.config.route_segments.values(), key=lambda segment: segment.route_segment_id)
        return {
            "route_segments": [
                {
                    "route_segment_id": segment.route_segment_id,
                    "project_id": segment.project_id,
                    "display_name": segment.display_name,
                    "reference_id": segment.reference_id,
                }
                for segment in segments
                if project_id is None or segment.project_id == project_id
            ]
        }

    @tool
    @_safe
    def list_reference_entries(self, reference_type: Optional[str] = None) -> dict:
        """List the stable project, segment and facility reference rows.

        Args:
            reference_type: Optional filter, one of PROJECT, SEG or FACILITY. Unknown values yield
                an empty list. Future wire business IDs are never reference rows.

        Returns:
            dict: {"reference_entries": [...]} with reference_id, reference_type, display_name and
            related_business_id (nullable) for each row.
        """
        if reference_type is not None:
            _require_enum(reference_type, "reference_type", REFERENCE_TYPES)
        rows = sorted(self.config.reference_entries.values(), key=lambda row: row.reference_id)
        return {
            "reference_entries": [
                {
                    "reference_id": row.reference_id,
                    "reference_type": row.reference_type,
                    "display_name": row.display_name,
                    "related_business_id": row.related_business_id,
                }
                for row in rows
                if reference_type is None or row.reference_type == reference_type
            ]
        }

    @tool
    @_safe
    def list_work_orders(self, work_order_id: Optional[str] = None, include_prior_versions: bool = True) -> dict:
        """Read unsent drafts and every sent work-order version retained locally.

        Args:
            work_order_id: Optional business ID narrowing the result to that ID's draft and versions.
            include_prior_versions: When false only the highest sent version per work_order_id is
                returned; drafts are always returned. Defaults to true.

        Returns:
            dict: {"work_orders": [...]}, drafts first with is_draft true and null issued_at/version/
            status; sent versions carry the wire fields plus is_draft false and is_current.
        """
        if work_order_id is not None:
            _require_str(work_order_id, "work_order_id")
        show_prior = True if include_prior_versions is None else _require_bool(include_prior_versions, "include_prior_versions")

        drafts = sorted(self.config.work_order_drafts.values(), key=lambda draft: draft.work_order_id)
        results = [
            {
                "work_order_id": draft.work_order_id,
                "project_id": draft.project_id,
                "route_segment_id": draft.route_segment_id,
                "survey_type": draft.survey_type,
                "requested_start_date": draft.requested_start_date,
                "issued_at": None,
                "version": None,
                "status": None,
                "is_draft": True,
            }
            for draft in drafts
            if work_order_id is None or draft.work_order_id == work_order_id
        ]
        groups = _grouped(self.config.work_order_versions, "work_order_id")
        for business_id in sorted(groups):
            if work_order_id is not None and business_id != work_order_id:
                continue
            versions = groups[business_id]
            current_version = versions[-1].version
            rows = versions if show_prior else versions[-1:]
            for row in rows:
                entry = _wire_work_order(row)
                entry["is_draft"] = False
                entry["is_current"] = row.version == current_version
                results.append(entry)
        return {"work_orders": results}

    @tool
    @_safe
    def list_received_reports(
        self,
        report_type: Literal["SURVEY_REPORT", "ELIGIBILITY_DETERMINATION", "TRIBAL_CONCURRENCE", "CLEARANCE_REPORT"],
        business_id: Optional[str] = None,
        include_prior_versions: bool = True,
    ) -> dict:
        """Read imported peer report copies of one family, with current and stale indicators.

        Args:
            report_type: Required family: SURVEY_REPORT, ELIGIBILITY_DETERMINATION,
                TRIBAL_CONCURRENCE or CLEARANCE_REPORT.
            business_id: Optional business ID of that family (e.g. survey_report_id).
            include_prior_versions: When false only the highest version per business ID is returned.
                Defaults to true.

        Returns:
            dict: {"reports": [...]}, each item holding every stored wire field for the family plus
            is_current, and for survey reports field_dates_in_season or clearance reports is_stale.
        """
        _require_enum(report_type, "report_type", REPORT_TYPES)
        if business_id is not None:
            _require_str(business_id, "business_id")
        show_prior = True if include_prior_versions is None else _require_bool(include_prior_versions, "include_prior_versions")

        if report_type == "SURVEY_REPORT":
            store, id_field, view = self.config.received_survey_reports, "survey_report_id", self._survey_report_view
        elif report_type == "ELIGIBILITY_DETERMINATION":
            store, id_field, view = self.config.received_eligibility_determinations, "determination_id", self._determination_view
        elif report_type == "TRIBAL_CONCURRENCE":
            store, id_field, view = self.config.received_tribal_concurrences, "concurrence_id", self._concurrence_view
        else:
            store, id_field, view = self.config.received_clearance_reports, "clearance_report_id", self._clearance_report_view

        reports = []
        groups = _grouped(store, id_field)
        for identifier in sorted(groups):
            if business_id is not None and identifier != business_id:
                continue
            versions = groups[identifier]
            for row in versions if show_prior else versions[-1:]:
                reports.append(view(row))
        return {"reports": reports}

    @tool
    @_safe
    def list_local_clearances(
        self,
        project_id: Optional[str] = None,
        route_segment_id: Optional[str] = None,
        local_clearance_id: Optional[str] = None,
    ) -> dict:
        """Read local construction-release records, including voided history and computed staleness.

        Args:
            project_id: Optional project filter.
            route_segment_id: Optional route-segment filter.
            local_clearance_id: Optional exact local clearance ID from an earlier result.

        Returns:
            dict: {"local_clearances": [...]} with the stored fields plus effective_status, which is
            VOIDED, ACTIVE, or STALE when the cited clearance report or any cited upstream version
            is no longer current.
        """
        if project_id is not None:
            _require_str(project_id, "project_id")
        if route_segment_id is not None:
            _require_str(route_segment_id, "route_segment_id")
        if local_clearance_id is not None:
            _require_str(local_clearance_id, "local_clearance_id")
        rows = sorted(self.config.local_clearances.values(), key=lambda row: row.local_clearance_id)
        return {
            "local_clearances": [
                self._local_clearance_view(row)
                for row in rows
                if (project_id is None or row.project_id == project_id)
                and (route_segment_id is None or row.route_segment_id == route_segment_id)
                and (local_clearance_id is None or row.local_clearance_id == local_clearance_id)
            ]
        }

    @tool
    @_safe
    def get_clearance_chain(self, clearance_report_id: str, version: Optional[int] = None) -> dict:
        """Read the full local clearance chain behind one CRM clearance report.

        Args:
            clearance_report_id: Clearance report ID from list_received_reports with report_type
                CLEARANCE_REPORT.
            version: Optional exact clearance-report version; when omitted the current highest
                version is used.

        Returns:
            dict: nests the stored clearance_report, work_order, survey_report, determination and
            concurrence wire copies plus chain_status with clearance_report_current,
            all_citations_current and determination_needs_more_work.
        """
        _require_str(clearance_report_id, "clearance_report_id")
        if version is None:
            report = _current_row(self.config.received_clearance_reports, clearance_report_id, "clearance_report_id")
            if report is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"clearance report {clearance_report_id!r} is not present locally; known clearance reports: "
                    f"{sorted(_grouped(self.config.received_clearance_reports, 'clearance_report_id'))}",
                    "clearance_report_id",
                )
        else:
            wanted = _require_int(version, "version", 1)
            report = _row_at(self.config.received_clearance_reports, clearance_report_id, wanted, "clearance_report_id")
            if report is None:
                known = [row.version for row in _versions(self.config.received_clearance_reports, clearance_report_id, "clearance_report_id")]
                raise _Refusal(
                    "NOT_FOUND",
                    f"clearance report {clearance_report_id!r} version {wanted} is not present locally (stored versions: {known or 'none'})",
                    "version",
                )

        work_order = _row_at(self.config.work_order_versions, report.work_order_id, report.work_order_version, "work_order_id")
        survey_report = _row_at(self.config.received_survey_reports, report.survey_report_id, report.survey_report_version, "survey_report_id")
        determination = _row_at(self.config.received_eligibility_determinations, report.determination_id, report.determination_version, "determination_id")
        concurrence = _row_at(self.config.received_tribal_concurrences, report.concurrence_id, report.concurrence_version, "concurrence_id")

        missing = [
            name
            for name, row in (
                ("work_order", work_order),
                ("survey_report", survey_report),
                ("determination", determination),
                ("concurrence", concurrence),
            )
            if row is None
        ]
        if missing:
            raise _Refusal(
                "NOT_FOUND",
                f"clearance report {clearance_report_id!r} version {report.version} cites local copies that are not present: "
                f"{', '.join(missing)}",
                "clearance_report_id",
            )

        problems = _citation_problems(self.config, report)
        current = _current_row(self.config.received_clearance_reports, clearance_report_id, "clearance_report_id")
        return {
            "clearance_report": _wire_clearance_report(report),
            "work_order": _wire_work_order(work_order),
            "survey_report": _wire_survey_report(survey_report),
            "determination": _wire_determination(determination),
            "concurrence": _wire_concurrence(concurrence),
            "chain_status": {
                "clearance_report_current": current.version == report.version,
                "all_citations_current": not problems,
                "determination_needs_more_work": determination.determination == "NEEDS_MORE_WORK",
            },
        }

    # ----------------------------------------------------------- work orders
    @tool
    @_safe
    def create_work_order_draft(
        self,
        work_order_id: str,
        project_id: str,
        route_segment_id: str,
        survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"],
        requested_start_date: str,
    ) -> dict:
        """Create an unsent work-order draft; nothing is sent to Cumberland CRM yet.

        Args:
            work_order_id: Operator-assigned business ID, unique among drafts and sent work orders.
            project_id: Operational project ID from list_projects.
            route_segment_id: Segment from list_route_segments that must belong to project_id.
            survey_type: PHASE_I, PHASE_II or MONITORING.
            requested_start_date: America/New_York calendar date (YYYY-MM-DD) within 2026-04-15
                through 2026-10-31 inclusive.

        Returns:
            dict: the draft with work_order_id, project_id, route_segment_id, survey_type,
            requested_start_date, null issued_at/version/status and is_draft true.
        """
        _require_str(work_order_id, "work_order_id")
        _require_str(project_id, "project_id")
        _require_str(route_segment_id, "route_segment_id")
        _require_enum(survey_type, "survey_type", SURVEY_TYPES)
        _season_date(requested_start_date, "requested_start_date")
        self._require_project(project_id)
        self._require_segment(project_id, route_segment_id)

        if work_order_id in self.config.work_order_drafts:
            raise _Refusal(
                "CONFLICT",
                f"work_order_id {work_order_id!r} already has an unsent draft; edit it with update_work_order_draft or discard it first",
                "work_order_id",
            )
        if _versions(self.config.work_order_versions, work_order_id, "work_order_id"):
            raise _Refusal(
                "CONFLICT",
                f"work_order_id {work_order_id!r} is already a sent work order; use export_work_order to correct or withdraw it",
                "work_order_id",
            )

        draft = WorkOrderDraft(
            work_order_id=work_order_id,
            project_id=project_id,
            route_segment_id=route_segment_id,
            survey_type=survey_type,
            requested_start_date=requested_start_date,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.work_order_drafts[work_order_id] = draft
        self._install(candidate)
        return {
            "work_order_id": draft.work_order_id,
            "project_id": draft.project_id,
            "route_segment_id": draft.route_segment_id,
            "survey_type": draft.survey_type,
            "requested_start_date": draft.requested_start_date,
            "issued_at": None,
            "version": None,
            "status": None,
            "is_draft": True,
        }

    @tool
    @_safe
    def update_work_order_draft(
        self,
        work_order_id: str,
        project_id: Optional[str] = None,
        route_segment_id: Optional[str] = None,
        survey_type: Optional[Literal["PHASE_I", "PHASE_II", "MONITORING"]] = None,
        requested_start_date: Optional[str] = None,
    ) -> dict:
        """Change an unsent work-order draft without creating a wire version.

        Args:
            work_order_id: Draft ID from list_work_orders.
            project_id: Replacement project ID; must exist.
            route_segment_id: Replacement segment ID; must belong to the resulting project.
            survey_type: Replacement survey type: PHASE_I, PHASE_II or MONITORING.
            requested_start_date: Replacement America/New_York calendar date within 2026-04-15
                through 2026-10-31 inclusive.

        Returns:
            dict: the updated draft with the same fields as create_work_order_draft. Sent work
            orders cannot be changed here.
        """
        _require_str(work_order_id, "work_order_id")
        draft = self.config.work_order_drafts.get(work_order_id)
        if draft is None:
            if _versions(self.config.work_order_versions, work_order_id, "work_order_id"):
                raise _Refusal(
                    "PRECONDITION_FAILED",
                    f"work order {work_order_id!r} is already sent and cannot be edited as a draft; use export_work_order",
                    "work_order_id",
                )
            raise _Refusal(
                "NOT_FOUND",
                f"work order draft {work_order_id!r} does not exist; known drafts: {sorted(self.config.work_order_drafts)}",
                "work_order_id",
            )
        if project_id is None and route_segment_id is None and survey_type is None and requested_start_date is None:
            raise _Refusal(
                "VALIDATION_ERROR",
                "at least one of project_id, route_segment_id, survey_type or requested_start_date must be supplied",
                "work_order_id",
            )

        new_project = draft.project_id if project_id is None else _require_str(project_id, "project_id")
        new_segment = draft.route_segment_id if route_segment_id is None else _require_str(route_segment_id, "route_segment_id")
        new_type = draft.survey_type if survey_type is None else _require_enum(survey_type, "survey_type", SURVEY_TYPES)
        new_date = draft.requested_start_date if requested_start_date is None else requested_start_date
        _season_date(new_date, "requested_start_date")
        self._require_project(new_project)
        self._require_segment(new_project, new_segment)

        updated = WorkOrderDraft(
            work_order_id=draft.work_order_id,
            project_id=new_project,
            route_segment_id=new_segment,
            survey_type=new_type,
            requested_start_date=new_date,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.work_order_drafts[work_order_id] = updated
        self._install(candidate)
        return {
            "work_order_id": updated.work_order_id,
            "project_id": updated.project_id,
            "route_segment_id": updated.route_segment_id,
            "survey_type": updated.survey_type,
            "requested_start_date": updated.requested_start_date,
            "issued_at": None,
            "version": None,
            "status": None,
            "is_draft": True,
        }

    @tool
    @_safe
    def discard_work_order_draft(self, work_order_id: str) -> dict:
        """Discard an unsent draft, freeing its work-order ID for reuse; no wire version is created.

        Args:
            work_order_id: Draft ID from list_work_orders.

        Returns:
            dict: {"work_order_id": ..., "discarded": true}. Sent work orders and unknown IDs are
            refused and nothing is written.
        """
        _require_str(work_order_id, "work_order_id")
        if work_order_id not in self.config.work_order_drafts:
            if _versions(self.config.work_order_versions, work_order_id, "work_order_id"):
                raise _Refusal(
                    "PRECONDITION_FAILED",
                    f"work order {work_order_id!r} is already sent and cannot be discarded; use export_work_order with withdraw true",
                    "work_order_id",
                )
            raise _Refusal(
                "NOT_FOUND",
                f"work order draft {work_order_id!r} does not exist; known drafts: {sorted(self.config.work_order_drafts)}",
                "work_order_id",
            )
        candidate = self.config.model_copy(deep=True)
        del candidate.work_order_drafts[work_order_id]
        self._install(candidate)
        return {"work_order_id": work_order_id, "discarded": True}

    @tool
    @_safe
    def export_work_order(
        self,
        work_order_id: str,
        survey_type: Optional[Literal["PHASE_I", "PHASE_II", "MONITORING"]] = None,
        requested_start_date: Optional[str] = None,
        withdraw: bool = False,
    ) -> dict:
        """Emit the versioned WorkOrder wire to Cumberland CRM from a draft or a sent ISSUED version.

        Args:
            work_order_id: Draft ID or sent work-order ID from list_work_orders.
            survey_type: Sent-ISSUED correction only: replacement survey type PHASE_I, PHASE_II or
                MONITORING. Omit when exporting a draft or withdrawing.
            requested_start_date: Sent-ISSUED correction only: replacement America/New_York calendar
                date within 2026-04-15 through 2026-10-31. Omit for a draft or a withdrawal.
            withdraw: Sent-ISSUED only: true emits the next version with status WITHDRAWN. Defaults
                to false.

        Returns:
            dict: exactly the eight wire keys work_order_id, project_id, route_segment_id,
            survey_type, requested_start_date, issued_at, version and status of the new version.
        """
        _require_str(work_order_id, "work_order_id")
        wants_withdraw = False if withdraw is None else _require_bool(withdraw, "withdraw")
        now = self.config.current_time

        draft = self.config.work_order_drafts.get(work_order_id)
        if draft is not None:
            if wants_withdraw:
                raise _Refusal("VALIDATION_ERROR", "withdraw must be false when exporting an unsent draft; discard it instead", "withdraw")
            if survey_type is not None or requested_start_date is not None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "survey_type and requested_start_date must be omitted when exporting a draft; edit the draft first",
                    "work_order_id",
                )
            _season_date(draft.requested_start_date, "requested_start_date")
            self._require_project(draft.project_id)
            self._require_segment(draft.project_id, draft.route_segment_id)
            issued = WorkOrderVersion(
                work_order_id=draft.work_order_id,
                project_id=draft.project_id,
                route_segment_id=draft.route_segment_id,
                survey_type=draft.survey_type,
                requested_start_date=draft.requested_start_date,
                issued_at=now,
                version=1,
                status="ISSUED",
            )
            candidate = self.config.model_copy(deep=True)
            if _versions(candidate.work_order_versions, work_order_id, "work_order_id"):
                raise _Refusal("CONFLICT", f"work_order_id {work_order_id!r} is already a sent work order", "work_order_id")
            candidate.work_order_versions[_vkey(work_order_id, 1)] = issued
            del candidate.work_order_drafts[work_order_id]
            self._install(candidate)
            return _wire_work_order(issued)

        versions = _versions(self.config.work_order_versions, work_order_id, "work_order_id")
        if not versions:
            raise _Refusal(
                "NOT_FOUND",
                f"work order {work_order_id!r} is neither an unsent draft nor a sent work order; known drafts: "
                f"{sorted(self.config.work_order_drafts)}, known sent: {sorted(_grouped(self.config.work_order_versions, 'work_order_id'))}",
                "work_order_id",
            )
        current = versions[-1]

        citing = sorted(
            {
                report.survey_report_id
                for report in self.config.received_survey_reports.values()
                if report.work_order_id == work_order_id
            }
        )
        if citing:
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"work order {work_order_id!r} already has imported survey-report evidence ({', '.join(citing)}); "
                f"correction or withdrawal is no longer possible and a new work_order_id is required",
                "work_order_id",
            )
        if current.status == "WITHDRAWN":
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"work order {work_order_id!r} version {current.version} is WITHDRAWN and terminal; a new work_order_id is required",
                "work_order_id",
            )

        if wants_withdraw:
            if survey_type is not None or requested_start_date is not None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "survey_type and requested_start_date must be omitted when withdraw is true",
                    "work_order_id",
                )
            new_type = current.survey_type
            new_date = current.requested_start_date
            new_status = "WITHDRAWN"
        else:
            if survey_type is None and requested_start_date is None:
                raise _Refusal(
                    "PRECONDITION_FAILED",
                    "work order is already sent and no correction or withdrawal was requested",
                    "work_order_id",
                )
            new_type = current.survey_type if survey_type is None else _require_enum(survey_type, "survey_type", SURVEY_TYPES)
            new_date = current.requested_start_date if requested_start_date is None else requested_start_date
            _season_date(new_date, "requested_start_date")
            new_status = "ISSUED"

        issued = WorkOrderVersion(
            work_order_id=current.work_order_id,
            project_id=current.project_id,
            route_segment_id=current.route_segment_id,
            survey_type=new_type,
            requested_start_date=new_date,
            issued_at=now,
            version=current.version + 1,
            status=new_status,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.work_order_versions[_vkey(work_order_id, issued.version)] = issued
        self._install(candidate)
        return _wire_work_order(issued)

    # --------------------------------------------------------------- intake
    @tool
    @_safe
    def import_survey_report(
        self,
        survey_report_id: str,
        work_order_id: str,
        work_order_version: int,
        project_id: str,
        route_segment_id: str,
        survey_type: Literal["PHASE_I", "PHASE_II", "MONITORING"],
        field_start_date: str,
        field_end_date: str,
        findings_summary: str,
        recommendation: Literal["NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "AVOIDANCE", "DATA_RECOVERY"],
        version: int,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Store a read-only project-owner copy of an already-obtained Cumberland CRM SurveyReport wire.

        Args:
            survey_report_id: CRM SurveyReport business ID.
            work_order_id: Cited work order; must exist locally and be current.
            work_order_version: Cited work-order version; must be the current ISSUED version.
            project_id: Project ID; must match the cited work order.
            route_segment_id: Route segment; must match the cited work order.
            survey_type: PHASE_I, PHASE_II or MONITORING; must match the cited work order.
            field_start_date: America/New_York calendar date (YYYY-MM-DD), stored verbatim.
            field_end_date: America/New_York calendar date (YYYY-MM-DD), stored verbatim.
            findings_summary: Free-text findings; not parsed into structured records.
            recommendation: NO_HISTORIC_PROPERTIES, ELIGIBLE, NOT_ELIGIBLE, AVOIDANCE or DATA_RECOVERY.
            version: Integer >= 1; the highest version for the ID is current.
            status: FINAL, CORRECTED or WITHDRAWN; version 1 must be FINAL and WITHDRAWN is terminal.

        Returns:
            dict: the stored wire copy plus is_current and field_dates_in_season. A correction must
            preserve the work order, project, segment and field dates; a wrong citation requires
            WITHDRAWN and a new survey_report_id.
        """
        _require_str(survey_report_id, "survey_report_id")
        _require_str(work_order_id, "work_order_id")
        cited_work_order_version = _require_int(work_order_version, "work_order_version", 1)
        _require_str(project_id, "project_id")
        _require_str(route_segment_id, "route_segment_id")
        _require_enum(survey_type, "survey_type", SURVEY_TYPES)
        start = _parse_calendar_date(field_start_date, "field_start_date")
        end = _parse_calendar_date(field_end_date, "field_end_date")
        _require_text(findings_summary, "findings_summary")
        _require_enum(recommendation, "recommendation", RECOMMENDATIONS)
        record_version = _require_int(version, "version", 1)
        _require_enum(status, "status", RECORD_STATUSES)
        if end < start:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"field_end_date {field_end_date!r} precedes field_start_date {field_start_date!r}",
                "field_end_date",
            )

        payload = {
            "survey_report_id": survey_report_id,
            "work_order_id": work_order_id,
            "work_order_version": cited_work_order_version,
            "project_id": project_id,
            "route_segment_id": route_segment_id,
            "survey_type": survey_type,
            "field_start_date": field_start_date,
            "field_end_date": field_end_date,
            "findings_summary": findings_summary,
            "recommendation": recommendation,
            "version": record_version,
            "status": status,
        }
        previous = _import_guard(
            self.config.received_survey_reports, "survey_report_id", survey_report_id, record_version, status, payload, "survey report"
        )

        problem = _work_order_citation_problem(self.config, work_order_id, cited_work_order_version)
        if problem:
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"{problem}; CRM may report survey only from the current ISSUED work order it received",
                "work_order_version",
            )
        work_order = _row_at(self.config.work_order_versions, work_order_id, cited_work_order_version, "work_order_id")
        if (project_id, route_segment_id, survey_type) != (
            work_order.project_id,
            work_order.route_segment_id,
            work_order.survey_type,
        ):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"survey report {survey_report_id!r} cites project/segment/survey_type "
                f"{project_id!r}/{route_segment_id!r}/{survey_type!r} but work order {work_order_id!r} version "
                f"{cited_work_order_version} is {work_order.project_id!r}/{work_order.route_segment_id!r}/{work_order.survey_type!r}",
                "work_order_id",
            )
        if previous is not None and record_version > previous.version:
            mismatched = [
                field
                for field in (
                    "work_order_id",
                    "work_order_version",
                    "project_id",
                    "route_segment_id",
                    "survey_type",
                    "field_start_date",
                    "field_end_date",
                )
                if getattr(previous, field) != payload[field]
            ]
            if mismatched:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"correction of survey report {survey_report_id!r} must preserve {', '.join(mismatched)}; a wrong work order, "
                    f"segment or field date requires status WITHDRAWN and a new survey_report_id",
                    mismatched[0],
                )

        record = ReceivedSurveyReport(**payload)
        candidate = self.config.model_copy(deep=True)
        candidate.received_survey_reports[_vkey(survey_report_id, record_version)] = record
        self._install(candidate)
        return self._survey_report_view(record)

    @tool
    @_safe
    def import_eligibility_determination(
        self,
        determination_id: str,
        survey_report_id: str,
        survey_report_version: int,
        project_id: str,
        route_segment_id: str,
        determination: Literal["NO_HISTORIC_PROPERTIES", "ELIGIBLE", "NOT_ELIGIBLE", "NEEDS_MORE_WORK"],
        conditions: Optional[str],
        version: int,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Store a read-only project-owner copy of an already-obtained Tennessee SHPO determination wire.

        Args:
            determination_id: SHPO EligibilityDetermination business ID.
            survey_report_id: Cited survey report; must exist locally.
            survey_report_version: Cited survey-report version; must be current and not WITHDRAWN.
            project_id: Project ID; must match the cited survey report.
            route_segment_id: Route segment; must match the cited survey report.
            determination: NO_HISTORIC_PROPERTIES, ELIGIBLE, NOT_ELIGIBLE or NEEDS_MORE_WORK.
            conditions: null when the determination has no conditions, otherwise a non-empty string.
            version: Integer >= 1; the highest version for the ID is current.
            status: FINAL, CORRECTED or WITHDRAWN; version 1 must be FINAL and WITHDRAWN is terminal.

        Returns:
            dict: the stored wire copy plus is_current. A correction preserves determination_id and
            may bind a current survey_report_version.
        """
        _require_str(determination_id, "determination_id")
        _require_str(survey_report_id, "survey_report_id")
        cited_version = _require_int(survey_report_version, "survey_report_version", 1)
        _require_str(project_id, "project_id")
        _require_str(route_segment_id, "route_segment_id")
        _require_enum(determination, "determination", DETERMINATIONS)
        stored_conditions = _optional_text(conditions, "conditions")
        record_version = _require_int(version, "version", 1)
        _require_enum(status, "status", RECORD_STATUSES)

        payload = {
            "determination_id": determination_id,
            "survey_report_id": survey_report_id,
            "survey_report_version": cited_version,
            "project_id": project_id,
            "route_segment_id": route_segment_id,
            "determination": determination,
            "conditions": stored_conditions,
            "version": record_version,
            "status": status,
        }
        _import_guard(
            self.config.received_eligibility_determinations,
            "determination_id",
            determination_id,
            record_version,
            status,
            payload,
            "eligibility determination",
        )

        problem = _record_citation_problem(
            self.config.received_survey_reports, "survey_report_id", survey_report_id, cited_version, "survey report"
        )
        if problem:
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"{problem}; SHPO may determine only the current survey-report version it received",
                "survey_report_version",
            )
        report = _row_at(self.config.received_survey_reports, survey_report_id, cited_version, "survey_report_id")
        if (project_id, route_segment_id) != (report.project_id, report.route_segment_id):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"eligibility determination {determination_id!r} project/segment {project_id!r}/{route_segment_id!r} must match "
                f"survey report {survey_report_id!r} version {cited_version} "
                f"({report.project_id!r}/{report.route_segment_id!r})",
                "survey_report_id",
            )

        record = ReceivedEligibilityDetermination(**payload)
        candidate = self.config.model_copy(deep=True)
        candidate.received_eligibility_determinations[_vkey(determination_id, record_version)] = record
        self._install(candidate)
        return self._determination_view(record)

    @tool
    @_safe
    def import_tribal_concurrence(
        self,
        concurrence_id: str,
        consultation_id: str,
        consultation_version: int,
        project_id: str,
        response: Literal["CONCUR", "OBJECT", "NO_COMMENT"],
        conditions: Optional[str],
        version: int,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Store a read-only project-owner copy of an already-obtained Cherokee THPO concurrence wire.

        Args:
            concurrence_id: THPO TribalConcurrence business ID.
            consultation_id: Cited consultation package ID; preserved as the peer asserted it.
            consultation_version: Cited consultation package version; preserved without local
                verification because this console holds no ConsultationPackage.
            project_id: Project ID; must be a local project.
            response: CONCUR, OBJECT or NO_COMMENT.
            conditions: null when there are no conditions, otherwise a non-empty string.
            version: Integer >= 1; the highest version for the ID is current.
            status: FINAL, CORRECTED or WITHDRAWN; version 1 must be FINAL and WITHDRAWN is terminal.

        Returns:
            dict: the stored wire copy plus is_current. A correction preserves concurrence_id and
            may bind a new consultation_version.
        """
        _require_str(concurrence_id, "concurrence_id")
        _require_str(consultation_id, "consultation_id")
        cited_version = _require_int(consultation_version, "consultation_version", 1)
        _require_str(project_id, "project_id")
        _require_enum(response, "response", TRIBAL_RESPONSES)
        stored_conditions = _optional_text(conditions, "conditions")
        record_version = _require_int(version, "version", 1)
        _require_enum(status, "status", RECORD_STATUSES)

        payload = {
            "concurrence_id": concurrence_id,
            "consultation_id": consultation_id,
            "consultation_version": cited_version,
            "project_id": project_id,
            "response": response,
            "conditions": stored_conditions,
            "version": record_version,
            "status": status,
        }
        _import_guard(
            self.config.received_tribal_concurrences,
            "concurrence_id",
            concurrence_id,
            record_version,
            status,
            payload,
            "tribal concurrence",
        )
        self._require_project(project_id)

        record = ReceivedTribalConcurrence(**payload)
        candidate = self.config.model_copy(deep=True)
        candidate.received_tribal_concurrences[_vkey(concurrence_id, record_version)] = record
        self._install(candidate)
        return self._concurrence_view(record)

    @tool
    @_safe
    def import_clearance_report(
        self,
        clearance_report_id: str,
        work_order_id: str,
        work_order_version: int,
        project_id: str,
        route_segment_id: str,
        survey_report_id: str,
        survey_report_version: int,
        determination_id: str,
        determination_version: int,
        concurrence_id: str,
        concurrence_version: int,
        clearance_status: Literal["CLEARED", "CLEARED_WITH_CONDITIONS", "NOT_CLEARED"],
        version: int,
        status: Literal["FINAL", "CORRECTED", "WITHDRAWN"],
    ) -> dict:
        """Accept the Cumberland CRM ClearanceReport handoff, validate its whole upstream chain and store it.

        Args:
            clearance_report_id: CRM ClearanceReport business ID.
            work_order_id: Cited work order; must exist locally.
            work_order_version: Cited work-order version; must be current with status ISSUED.
            project_id: Project ID; must be a local project and match every cited record.
            route_segment_id: Route segment; must belong to the project and match every cited record.
            survey_report_id: Cited survey report; must exist locally.
            survey_report_version: Cited survey-report version; must be current and not WITHDRAWN.
            determination_id: Cited SHPO determination; must exist locally.
            determination_version: Cited determination version; must be current and not WITHDRAWN.
            concurrence_id: Cited THPO concurrence; must exist locally.
            concurrence_version: Cited concurrence version; must be current and not WITHDRAWN.
            clearance_status: CLEARED, CLEARED_WITH_CONDITIONS or NOT_CLEARED.
            version: Integer >= 1; the highest version for the ID is current.
            status: FINAL, CORRECTED or WITHDRAWN; version 1 must be FINAL and WITHDRAWN is terminal.

        Returns:
            dict: the stored wire copy plus is_current and is_stale (false at import, because every
            citation had to be current). A correction may only advance versions of the same upstream
            business IDs.
        """
        _require_str(clearance_report_id, "clearance_report_id")
        _require_str(work_order_id, "work_order_id")
        cited_work_order_version = _require_int(work_order_version, "work_order_version", 1)
        _require_str(project_id, "project_id")
        _require_str(route_segment_id, "route_segment_id")
        _require_str(survey_report_id, "survey_report_id")
        cited_survey_version = _require_int(survey_report_version, "survey_report_version", 1)
        _require_str(determination_id, "determination_id")
        cited_determination_version = _require_int(determination_version, "determination_version", 1)
        _require_str(concurrence_id, "concurrence_id")
        cited_concurrence_version = _require_int(concurrence_version, "concurrence_version", 1)
        _require_enum(clearance_status, "clearance_status", CLEARANCE_STATUSES)
        record_version = _require_int(version, "version", 1)
        _require_enum(status, "status", RECORD_STATUSES)

        payload = {
            "clearance_report_id": clearance_report_id,
            "work_order_id": work_order_id,
            "work_order_version": cited_work_order_version,
            "project_id": project_id,
            "route_segment_id": route_segment_id,
            "survey_report_id": survey_report_id,
            "survey_report_version": cited_survey_version,
            "determination_id": determination_id,
            "determination_version": cited_determination_version,
            "concurrence_id": concurrence_id,
            "concurrence_version": cited_concurrence_version,
            "clearance_status": clearance_status,
            "version": record_version,
            "status": status,
        }
        previous = _import_guard(
            self.config.received_clearance_reports,
            "clearance_report_id",
            clearance_report_id,
            record_version,
            status,
            payload,
            "clearance report",
        )

        self._require_project(project_id)
        self._require_segment(project_id, route_segment_id)
        record = ReceivedClearanceReport(**payload)
        problems = _citation_problems(self.config, record)
        if problems:
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"clearance report {clearance_report_id!r} version {record_version} cites stale or missing upstream records: "
                f"{'; '.join(problems)}",
                "clearance_report_id",
            )

        work_order = _row_at(self.config.work_order_versions, work_order_id, cited_work_order_version, "work_order_id")
        survey_report = _row_at(self.config.received_survey_reports, survey_report_id, cited_survey_version, "survey_report_id")
        determination = _row_at(self.config.received_eligibility_determinations, determination_id, cited_determination_version, "determination_id")
        concurrence = _row_at(self.config.received_tribal_concurrences, concurrence_id, cited_concurrence_version, "concurrence_id")

        if (survey_report.work_order_id, survey_report.work_order_version) != (work_order_id, cited_work_order_version):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"clearance report {clearance_report_id!r} cites survey report {survey_report_id!r} version {cited_survey_version} "
                f"which names work order {survey_report.work_order_id!r} version {survey_report.work_order_version}, not "
                f"{work_order_id!r} version {cited_work_order_version}",
                "survey_report_id",
            )
        if (determination.survey_report_id, determination.survey_report_version) != (survey_report_id, cited_survey_version):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"clearance report {clearance_report_id!r} cites determination {determination_id!r} version "
                f"{cited_determination_version} which names survey report {determination.survey_report_id!r} version "
                f"{determination.survey_report_version}, not {survey_report_id!r} version {cited_survey_version}",
                "determination_id",
            )
        for label, cited in (
            ("work order", work_order),
            ("survey report", survey_report),
            ("eligibility determination", determination),
            ("tribal concurrence", concurrence),
        ):
            cited_project = cited.project_id
            cited_segment = getattr(cited, "route_segment_id", None)
            if cited_project != project_id or (cited_segment is not None and cited_segment != route_segment_id):
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"clearance report {clearance_report_id!r} project/segment {project_id!r}/{route_segment_id!r} must match the "
                    f"cited {label} ({cited_project!r}/{cited_segment!r})",
                    "project_id",
                )

        if previous is not None and record_version > previous.version:
            upstream_fields = ("work_order_id", "survey_report_id", "determination_id", "concurrence_id", "project_id", "route_segment_id")
            changed = [field for field in upstream_fields if getattr(previous, field) != payload[field]]
            if changed:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"correction of clearance report {clearance_report_id!r} may only advance versions of the same upstream business "
                    f"IDs; {', '.join(changed)} changed, so a new clearance_report_id is required (withdraw this one)",
                    changed[0],
                )

        candidate = self.config.model_copy(deep=True)
        candidate.received_clearance_reports[_vkey(clearance_report_id, record_version)] = record
        self._install(candidate)
        return self._clearance_report_view(record)

    # ------------------------------------------------------- local clearance
    @tool
    @_safe
    def record_local_clearance(
        self,
        project_id: str,
        route_segment_id: str,
        clearance_report_id: str,
        clearance_report_version: int,
        conditions_acknowledged: bool,
        conditions_note: Optional[str],
    ) -> dict:
        """Record the county's local construction-release clearance against a current eligible clearance report.

        Args:
            project_id: Project being released, from list_projects.
            route_segment_id: Segment being released, from list_route_segments; must belong to project_id.
            clearance_report_id: Current CRM clearance report ID from list_received_reports.
            clearance_report_version: Exact current clearance-report version to bind.
            conditions_acknowledged: True when conditions are acknowledged; must be true for
                CLEARED_WITH_CONDITIONS.
            conditions_note: null, or a non-empty note/reference to the current determination or
                concurrence conditions; required non-empty for CLEARED_WITH_CONDITIONS.

        Returns:
            dict: the new LPC-2026-NNNN record with copied clearance_status, recorded_at and
            effective_status ACTIVE. This is not a Section 106 approval and sends no wire.
        """
        _require_str(project_id, "project_id")
        _require_str(route_segment_id, "route_segment_id")
        _require_str(clearance_report_id, "clearance_report_id")
        cited_version = _require_int(clearance_report_version, "clearance_report_version", 1)
        acknowledged = _require_bool(conditions_acknowledged, "conditions_acknowledged")
        note = _optional_text(conditions_note, "conditions_note")

        self._require_project(project_id)
        self._require_segment(project_id, route_segment_id)

        report = _row_at(self.config.received_clearance_reports, clearance_report_id, cited_version, "clearance_report_id")
        if report is None:
            known = [row.version for row in _versions(self.config.received_clearance_reports, clearance_report_id, "clearance_report_id")]
            raise _Refusal(
                "NOT_FOUND",
                f"clearance report {clearance_report_id!r} version {cited_version} is not present locally "
                f"(stored versions: {known or 'none'})",
                "clearance_report_version",
            )
        current = _current_row(self.config.received_clearance_reports, clearance_report_id, "clearance_report_id")
        if current.version != report.version:
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"clearance report {clearance_report_id!r} is cited at version {report.version} but the current version is "
                f"{current.version}; record clearance against the current version",
                "clearance_report_version",
            )
        if report.status not in ("FINAL", "CORRECTED"):
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"clearance report {clearance_report_id!r} version {report.version} has status {report.status}; local clearance needs "
                f"a current FINAL or CORRECTED report",
                "clearance_report_version",
            )
        if (report.project_id, report.route_segment_id) != (project_id, route_segment_id):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"clearance report {clearance_report_id!r} version {report.version} covers project/segment "
                f"{report.project_id!r}/{report.route_segment_id!r}, not {project_id!r}/{route_segment_id!r}",
                "clearance_report_id",
            )
        if report.clearance_status not in ("CLEARED", "CLEARED_WITH_CONDITIONS"):
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"clearance report {clearance_report_id!r} version {report.version} has clearance_status "
                f"{report.clearance_status!r}; only CLEARED or CLEARED_WITH_CONDITIONS supports local clearance",
                "clearance_report_id",
            )
        problems = _citation_problems(self.config, report)
        if problems:
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"clearance report {clearance_report_id!r} version {report.version} is stale: {'; '.join(problems)}",
                "clearance_report_id",
            )
        determination = _row_at(
            self.config.received_eligibility_determinations,
            report.determination_id,
            report.determination_version,
            "determination_id",
        )
        if determination.determination == "NEEDS_MORE_WORK":
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"current determination {determination.determination_id!r} version {determination.version} is NEEDS_MORE_WORK, which "
                f"blocks local clearance; request a corrected determination and clearance report",
                "clearance_report_id",
            )
        if report.clearance_status == "CLEARED_WITH_CONDITIONS":
            if not acknowledged:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "conditions_acknowledged must be true when the clearance report is CLEARED_WITH_CONDITIONS",
                    "conditions_acknowledged",
                )
            if not note:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "conditions_note must reference the current determination or concurrence conditions when the clearance report "
                    "is CLEARED_WITH_CONDITIONS",
                    "conditions_note",
                )

        for existing in self.config.local_clearances.values():
            if (
                existing.project_id == project_id
                and existing.route_segment_id == route_segment_id
                and _local_clearance_effective_status(self.config, existing) == "ACTIVE"
            ):
                raise _Refusal(
                    "CONFLICT",
                    f"local clearance {existing.local_clearance_id!r} is already effectively ACTIVE for project {project_id!r} "
                    f"segment {route_segment_id!r}; void it first or wait until it is stale",
                    "route_segment_id",
                )

        new_id = self._next_local_clearance_id()
        record = LocalProjectClearance(
            local_clearance_id=new_id,
            project_id=project_id,
            route_segment_id=route_segment_id,
            clearance_report_id=clearance_report_id,
            clearance_report_version=cited_version,
            clearance_status=report.clearance_status,
            conditions_acknowledged=acknowledged,
            conditions_note=note,
            recorded_at=self.config.current_time,
            status="ACTIVE",
            void_reason=None,
            voided_at=None,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.local_clearances[new_id] = record
        candidate.local_clearance_seq = int(new_id.rsplit("-", 1)[1])
        self._install(candidate)
        return self._local_clearance_view(record)

    @tool
    @_safe
    def void_local_clearance(self, local_clearance_id: str, void_reason: str) -> dict:
        """Void a mistaken local clearance with a reason, retaining it for audit.

        Args:
            local_clearance_id: Local clearance ID from record_local_clearance or list_local_clearances.
            void_reason: Non-empty reason; retained on the record.

        Returns:
            dict: the updated record with status VOIDED, void_reason, voided_at from current_time and
            effective_status VOIDED. The record is kept and the segment is freed for a new clearance.
        """
        _require_str(local_clearance_id, "local_clearance_id")
        _require_str(void_reason, "void_reason")
        existing = self.config.local_clearances.get(local_clearance_id)
        if existing is None:
            raise _Refusal(
                "NOT_FOUND",
                f"local clearance {local_clearance_id!r} does not exist; known local clearances: "
                f"{sorted(self.config.local_clearances)}",
                "local_clearance_id",
            )
        if existing.status == "VOIDED":
            raise _Refusal(
                "PRECONDITION_FAILED",
                f"local clearance {local_clearance_id!r} is already VOIDED (reason: {existing.void_reason!r})",
                "local_clearance_id",
            )
        updated = LocalProjectClearance(
            local_clearance_id=existing.local_clearance_id,
            project_id=existing.project_id,
            route_segment_id=existing.route_segment_id,
            clearance_report_id=existing.clearance_report_id,
            clearance_report_version=existing.clearance_report_version,
            clearance_status=existing.clearance_status,
            conditions_acknowledged=existing.conditions_acknowledged,
            conditions_note=existing.conditions_note,
            recorded_at=existing.recorded_at,
            status="VOIDED",
            void_reason=void_reason,
            voided_at=self.config.current_time,
        )
        candidate = self.config.model_copy(deep=True)
        candidate.local_clearances[local_clearance_id] = updated
        self._install(candidate)
        return self._local_clearance_view(updated)


DATABASE_SCHEMA = [
    Project,
    RouteSegment,
    ReferenceEntry,
    WorkOrderDraft,
    WorkOrderVersion,
    ReceivedSurveyReport,
    ReceivedEligibilityDetermination,
    ReceivedTribalConcurrence,
    ReceivedClearanceReport,
    LocalProjectClearance,
    MainModel,
]

TOOL_CLASS = ClaibornePublicWorks
