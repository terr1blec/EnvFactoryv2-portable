"""AthensSolarWorks - solar contractor project-manager console, Athens Solarize 2026.

Owns the contractor's project/design basis and its versioned outbound documents
(structural review request, permit application, inspection request, interconnection
application), stores the authority records it imports, and gates local installation and
operation on that imported evidence.
"""

from __future__ import annotations

import math
import re
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field
from zoneinfo import ZoneInfo

from src.utils.decorator import tool

TZ_NAME = "America/New_York"
_TZ = ZoneInfo(TZ_NAME)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

BuildingType = Literal["COMMERCIAL_LOW_RISE", "RESIDENTIAL", "MIXED_USE"]
RoofMaterial = Literal["STANDING_SEAM_METAL", "ASPHALT_SHINGLE", "TPO_MEMBRANE", "OTHER"]
AttachmentMethod = Literal["CLAMP_TO_STANDING_SEAM", "BALLASTED", "PENETRATING", "RACKED"]
ScopeType = Literal["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"]
InspectionType = Literal["ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"]
RequestStatus = Literal["SUBMITTED", "WITHDRAWN"]
StructuralReviewStatus = Literal["ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED", "WITHDRAWN"]
RoofFramingResult = Literal["ADEQUATE", "REINFORCEMENT_REQUIRED", "NOT_ASSESSABLE"]
PermitStatus = Literal["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"]
InspectionReportStatus = Literal["PASS", "FAIL", "VOID"]
InterconnectionDecisionStatus = Literal[
    "APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL", "DENIED", "WITHDRAWN"
]
InstallationStatus = Literal["SCHEDULED", "COMPLETED"]


# --------------------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------------------
class _Refuse(Exception):
    """Internal refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.payload = {
            "success": False,
            "error": code,
            "message": message,
            "field": field,
        }


def _parse_ts(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO 8601 string")
    txt = value.strip()
    if txt.endswith("Z") or txt.endswith("z"):
        txt = txt[:-1] + "+00:00"
    dt = datetime.fromisoformat(txt)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError("timestamp must carry an explicit UTC offset")
    return dt.astimezone(timezone.utc)


def _fmt_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_date(value: str) -> date:
    if not isinstance(value, str) or not _DATE_RE.match(value.strip()):
        raise ValueError("date must use YYYY-MM-DD")
    return date.fromisoformat(value.strip())


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _num_eq(a, b) -> bool:
    if a is None or b is None:
        return a is None and b is None
    return _dec(a) == _dec(b)


def _record_key(doc_id: str, version: int) -> str:
    return f"{doc_id}:v{version}"


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refuse("invalid_argument", f"{field} must be a non-empty string.", field)
    return value.strip()


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() == "null":
        return None
    if not isinstance(value, str):
        raise _Refuse("invalid_argument", f"{field} must be a string or null.", field)
    return value.strip() or None


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refuse("invalid_argument", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refuse("invalid_argument", f"{field} must be at least {minimum}; got {value}.", field)
    return value


def _opt_int(value, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() == "null":
        return None
    return _req_int(value, field, minimum)


def _req_num(value, field: str, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refuse("invalid_argument", f"{field} must be a number.", field)
    val = float(value)
    if not math.isfinite(val):
        raise _Refuse("invalid_argument", f"{field} must be a finite number.", field)
    if positive and val <= 0:
        raise _Refuse("invalid_argument", f"{field} must be greater than zero.", field)
    return val


def _opt_num(value, field: str, positive: bool = False) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() == "null":
        return None
    return _req_num(value, field, positive)


def _req_date(value, field: str) -> date:
    try:
        return _parse_date(value)
    except (ValueError, TypeError):
        raise _Refuse(
            "invalid_argument", f"{field} must be a calendar date formatted YYYY-MM-DD.", field
        )


def _opt_date(value, field: str) -> Optional[date]:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() == "null":
        return None
    return _req_date(value, field)


def _req_ts(value, field: str):
    try:
        dt = _parse_ts(value)
    except (ValueError, TypeError):
        raise _Refuse(
            "invalid_argument",
            f"{field} must be an ISO 8601 UTC timestamp with an explicit offset, "
            f"for example 2026-05-04T13:00:00Z.",
            field,
        )
    return dt, _fmt_ts(dt)


def _req_enum(value, field: str, allowed, nullable: bool = False):
    if value is None and nullable:
        return None
    if not isinstance(value, str) or value not in allowed:
        raise _Refuse(
            "invalid_argument",
            f"{field} must be one of {', '.join(allowed)}; got {value!r}.",
            field,
        )
    return value


# --------------------------------------------------------------------------------------
# entities
# --------------------------------------------------------------------------------------
class Project(BaseModel):
    project_id: str = Field(..., description="Business project key.")
    program_id: str = Field(..., description="Program key ATH-SOLAR-2026.")
    site_id: str = Field(..., description="Site key SITE-ATH-118.")
    site_address: str = Field(..., description="Street address of the site.")
    jurisdiction_id: str = Field(..., description="Permit jurisdiction key GA-CC-ATH.")
    utility_id: str = Field(..., description="Utility key NGE-ATH-01.")
    feeder_id: str = Field(..., description="Utility feeder key ATH-FDR-12.")
    time_zone: str = Field(
        default="America/New_York",
        description="IANA time zone used for every local calendar date of this project.",
    )
    building_type: BuildingType = Field(..., description="COMMERCIAL_LOW_RISE, RESIDENTIAL or MIXED_USE.")
    roof_material: RoofMaterial = Field(..., description="Roof covering of the array area.")
    roof_age_years: int = Field(..., ge=0, description="Roof age in whole years.")
    array_area_sqft: float = Field(..., gt=0, description="Array area in decimal square feet.")
    module_count: int = Field(..., gt=0, description="Whole module count.")
    module_model: str = Field(..., description="Photovoltaic module model.")
    dead_load_psf: float = Field(..., gt=0, description="Decimal array dead load in pounds per square foot.")
    attachment_method: AttachmentMethod = Field(..., description="Roof attachment method.")
    scope: ScopeType = Field(..., description="ROOFTOP_SOLAR_PV or ROOFTOP_SOLAR_PV_WITH_STORAGE.")
    system_size_kw_dc: Optional[float] = Field(default=None, description="Decimal kW DC; null until the design is complete.")
    system_size_kw_ac: Optional[float] = Field(default=None, description="Decimal kW AC; null until the design is complete.")
    inverter_model: Optional[str] = Field(default=None, description="Inverter model; null until the design is complete.")
    electrical_contractor_license: Optional[str] = Field(default=None, description="Georgia electrical contractor license; null until known.")


class StructuralReviewRequest(BaseModel):
    project_id: str = Field(..., description="Business project key.")
    request_id: str = Field(..., description="Document identity.")
    request_version: int = Field(..., ge=1, description="Own integer version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version, null on the first version.")
    status: Optional[RequestStatus] = Field(default=None, description="SUBMITTED or WITHDRAWN after export; null while draft.")
    site_id: str = Field(..., description="Site key copied from the project.")
    site_address: str = Field(..., description="Site address copied from the project.")
    building_type: BuildingType = Field(..., description="Building type of the reviewed design.")
    roof_material: RoofMaterial = Field(..., description="Roof material of the reviewed design.")
    roof_age_years: int = Field(..., ge=0, description="Roof age in whole years.")
    array_area_sqft: float = Field(..., gt=0, description="Array area in decimal square feet.")
    module_count: int = Field(..., gt=0, description="Whole module count.")
    module_model: str = Field(..., description="Photovoltaic module model.")
    dead_load_psf: float = Field(..., gt=0, description="Decimal dead load in pounds per square foot.")
    attachment_method: AttachmentMethod = Field(..., description="Roof attachment method.")
    requested_review_due: Optional[str] = Field(default=None, description="Requested YYYY-MM-DD review due date or null.")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null while draft.")
    notes: Optional[str] = Field(default=None, description="Free-form note or null.")
    draft: bool = Field(default=True, description="True while the version is unsent and editable.")
    intended_status: RequestStatus = Field(default="SUBMITTED", description="Status written when the draft is exported.")


class StructuralReview(BaseModel):
    project_id: str = Field(..., description="Business project key.")
    site_id: str = Field(..., description="Site key.")
    review_id: str = Field(..., description="Review document identity.")
    review_version: int = Field(..., ge=1, description="Own integer version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior review version or null.")
    status: StructuralReviewStatus = Field(..., description="ACCEPTED, REINFORCEMENT_REQUIRED, REJECTED or WITHDRAWN.")
    request_id: str = Field(..., description="Cited structural review request identity.")
    request_version: int = Field(..., ge=1, description="Cited structural review request version.")
    roof_framing_result: RoofFramingResult = Field(..., description="ADEQUATE, REINFORCEMENT_REQUIRED or NOT_ASSESSABLE.")
    max_allowed_dead_load_psf: Optional[float] = Field(default=None, description="Decimal psf or null when not assessed or rejected.")
    required_reinforcement: Optional[str] = Field(default=None, description="Required reinforcement text or null.")
    conditions: Optional[str] = Field(default=None, description="Review conditions or null.")
    reviewed_at: str = Field(..., description="ISO 8601 UTC review timestamp.")
    engineer_license: str = Field(..., description="Engineer license identifier.")
    expires_on: Optional[str] = Field(default=None, description="YYYY-MM-DD expiry or null.")
    imported_at: str = Field(..., description="Local ISO 8601 UTC import timestamp.")


class PermitApplication(BaseModel):
    project_id: str = Field(..., description="Business project key.")
    application_id: str = Field(..., description="Document identity.")
    application_version: int = Field(..., ge=1, description="Own integer version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version, null on the first version.")
    status: Optional[RequestStatus] = Field(default=None, description="SUBMITTED or WITHDRAWN after export; null while draft.")
    site_id: str = Field(..., description="Site key copied from the project.")
    scope: ScopeType = Field(..., description="ROOFTOP_SOLAR_PV or ROOFTOP_SOLAR_PV_WITH_STORAGE.")
    system_size_kw_dc: Optional[float] = Field(default=None, description="Decimal kW DC or null while incomplete.")
    system_size_kw_ac: Optional[float] = Field(default=None, description="Decimal kW AC or null while incomplete.")
    module_count: int = Field(..., gt=0, description="Whole module count.")
    inverter_model: Optional[str] = Field(default=None, description="Inverter model or null while incomplete.")
    structural_review_id: Optional[str] = Field(default=None, description="Cited structural review identity or null while incomplete.")
    structural_review_version: Optional[int] = Field(default=None, description="Cited structural review version or null while incomplete.")
    electrical_contractor_license: Optional[str] = Field(default=None, description="License copied from the project.")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null while draft.")
    contact_email: Optional[str] = Field(default=None, description="Permit contact email.")
    notes: Optional[str] = Field(default=None, description="Free-form note or null.")
    draft: bool = Field(default=True, description="True while the version is unsent and editable.")
    intended_status: RequestStatus = Field(default="SUBMITTED", description="Status written when the draft is exported.")


class PermitDecision(BaseModel):
    project_id: str = Field(..., description="Business project key.")
    application_id: str = Field(..., description="Cited permit application identity.")
    application_version: int = Field(..., ge=1, description="Cited permit application version.")
    permit_id: str = Field(..., description="Permit document identity.")
    permit_version: int = Field(..., ge=1, description="Own integer permit version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior permit version or null.")
    status: PermitStatus = Field(..., description="APPROVED, APPROVED_WITH_CONDITIONS, DENIED, WITHDRAWN or EXPIRED.")
    site_id: str = Field(..., description="Site key.")
    scope: ScopeType = Field(..., description="Approved scope.")
    approved_system_size_kw_dc: Optional[float] = Field(default=None, description="Decimal kW DC or null when denied, withdrawn or expired.")
    approved_system_size_kw_ac: Optional[float] = Field(default=None, description="Decimal kW AC or null when denied, withdrawn or expired.")
    conditions: Optional[str] = Field(default=None, description="Binding conditions or null.")
    issued_at: str = Field(..., description="ISO 8601 UTC issuance timestamp.")
    expires_on: Optional[str] = Field(default=None, description="YYYY-MM-DD authority-set expiry or null.")
    imported_at: str = Field(..., description="Local ISO 8601 UTC import timestamp.")


class InspectionRequest(BaseModel):
    project_id: str = Field(..., description="Business project key.")
    request_id: str = Field(..., description="Document identity.")
    request_version: int = Field(..., ge=1, description="Own integer version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version, null on the first version.")
    status: Optional[RequestStatus] = Field(default=None, description="SUBMITTED or WITHDRAWN after export; null while draft.")
    site_id: str = Field(..., description="Site key copied from the project.")
    permit_id: Optional[str] = Field(default=None, description="Cited current permit identity or null while incomplete.")
    permit_version: Optional[int] = Field(default=None, description="Cited current permit version or null while incomplete.")
    inspection_type: Optional[InspectionType] = Field(default=None, description="ROUGH_IN, FINAL_ELECTRICAL, RECOMBINER or STORAGE.")
    requested_date: Optional[str] = Field(default=None, description="Requested YYYY-MM-DD local inspection date or null.")
    system_size_kw_ac: Optional[float] = Field(default=None, description="Decimal kW AC or null while incomplete.")
    inverter_model: Optional[str] = Field(default=None, description="Inverter model or null while incomplete.")
    installer_license: Optional[str] = Field(default=None, description="Installer license from the project.")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null while draft.")
    notes: Optional[str] = Field(default=None, description="Free-form note or null.")
    draft: bool = Field(default=True, description="True while the version is unsent and editable.")
    intended_status: RequestStatus = Field(default="SUBMITTED", description="Status written when the draft is exported.")


class InspectionReport(BaseModel):
    project_id: str = Field(..., description="Business project key.")
    site_id: str = Field(..., description="Site key.")
    inspection_id: str = Field(..., description="Inspection report identity.")
    report_version: int = Field(..., ge=1, description="Own integer report version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior report version or null.")
    status: InspectionReportStatus = Field(..., description="PASS, FAIL or VOID.")
    request_id: str = Field(..., description="Cited inspection request identity.")
    request_version: int = Field(..., ge=1, description="Cited inspection request version.")
    permit_id: str = Field(..., description="Cited permit identity.")
    permit_version: int = Field(..., ge=1, description="Cited permit version.")
    inspection_type: InspectionType = Field(..., description="Inspection type performed.")
    inspected_at: str = Field(..., description="ISO 8601 UTC inspection timestamp.")
    findings: Optional[str] = Field(default=None, description="Deficiency or inspection findings or null.")
    inspector_license: str = Field(..., description="Inspector license identifier.")
    valid_through: Optional[str] = Field(default=None, description="YYYY-MM-DD authority-set validity or null.")
    imported_at: str = Field(..., description="Local ISO 8601 UTC import timestamp.")


class InterconnectionApplication(BaseModel):
    project_id: str = Field(..., description="Business project key.")
    application_id: str = Field(..., description="Document identity.")
    application_version: int = Field(..., ge=1, description="Own integer version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior version, null on the first version.")
    status: Optional[RequestStatus] = Field(default=None, description="SUBMITTED or WITHDRAWN after export; null while draft.")
    site_id: str = Field(..., description="Site key copied from the project.")
    utility_id: str = Field(..., description="Utility key NGE-ATH-01.")
    feeder_id: str = Field(..., description="Feeder key ATH-FDR-12.")
    permit_id: Optional[str] = Field(default=None, description="Cited current permit identity or null while incomplete.")
    permit_version: Optional[int] = Field(default=None, description="Cited current permit version or null while incomplete.")
    inspection_id: Optional[str] = Field(default=None, description="Cited current PASS inspection identity or null while incomplete.")
    report_version: Optional[int] = Field(default=None, description="Cited current PASS report version or null while incomplete.")
    system_size_kw_dc: Optional[float] = Field(default=None, description="Decimal kW DC or null while incomplete.")
    system_size_kw_ac: Optional[float] = Field(default=None, description="Decimal kW AC or null while incomplete.")
    inverter_model: Optional[str] = Field(default=None, description="Inverter model or null while incomplete.")
    submitted_at: Optional[str] = Field(default=None, description="ISO 8601 UTC export timestamp; null while draft.")
    notes: Optional[str] = Field(default=None, description="Free-form note or null.")
    draft: bool = Field(default=True, description="True while the version is unsent and editable.")
    intended_status: RequestStatus = Field(default="SUBMITTED", description="Status written when the draft is exported.")


class InterconnectionDecision(BaseModel):
    project_id: str = Field(..., description="Business project key.")
    utility_id: str = Field(..., description="Utility key NGE-ATH-01.")
    application_id: str = Field(..., description="Cited interconnection application identity.")
    application_version: int = Field(..., ge=1, description="Cited interconnection application version.")
    decision_id: str = Field(..., description="Decision identity.")
    decision_version: int = Field(..., ge=1, description="Own integer decision version starting at 1.")
    supersedes_version: Optional[int] = Field(default=None, description="Immediately prior decision version or null.")
    status: InterconnectionDecisionStatus = Field(..., description="APPROVED_TO_OPERATE, CONDITIONAL_APPROVAL, DENIED or WITHDRAWN.")
    site_id: str = Field(..., description="Site key.")
    feeder_id: str = Field(..., description="Feeder key ATH-FDR-12.")
    approved_system_size_kw_ac: Optional[float] = Field(default=None, description="Decimal kW AC or null when denied or withdrawn.")
    conditions: Optional[str] = Field(default=None, description="Binding conditions or null.")
    granted_at: str = Field(..., description="ISO 8601 UTC grant timestamp.")
    expires_on: Optional[str] = Field(default=None, description="YYYY-MM-DD expiry or null.")
    imported_at: str = Field(..., description="Local ISO 8601 UTC import timestamp.")


class InstallationRecord(BaseModel):
    installation_id: str = Field(..., description="Local installation identity.")
    project_id: str = Field(..., description="Business project key.")
    status: InstallationStatus = Field(..., description="SCHEDULED or COMPLETED.")
    scheduled_date: str = Field(..., description="Planned YYYY-MM-DD local installation date.")
    scheduled_at: str = Field(..., description="ISO 8601 UTC timestamp when the schedule was last written.")
    installed_system_size_kw_dc: float = Field(..., gt=0, description="Decimal kW DC planned and installed.")
    installed_system_size_kw_ac: float = Field(..., gt=0, description="Decimal kW AC planned and installed.")
    structural_review_id: str = Field(..., description="Structural review identity relied on at scheduling.")
    structural_review_version: int = Field(..., ge=1, description="Structural review version relied on at scheduling.")
    permit_id: str = Field(..., description="Permit identity relied on at scheduling.")
    permit_version: int = Field(..., ge=1, description="Permit version relied on at scheduling.")
    completed_at: Optional[str] = Field(default=None, description="ISO 8601 UTC physical completion timestamp or null.")
    commissioned_at: Optional[str] = Field(default=None, description="ISO 8601 UTC commissioning timestamp or null.")


# record-type registry: type -> (collection field, id field, version field, event timestamp field)
_RECORD_SPECS = {
    "structural_review_request": ("structural_review_requests", "request_id", "request_version", "submitted_at"),
    "structural_review": ("structural_reviews", "review_id", "review_version", "reviewed_at"),
    "permit_application": ("permit_applications", "application_id", "application_version", "submitted_at"),
    "permit_decision": ("permit_decisions", "permit_id", "permit_version", "issued_at"),
    "inspection_request": ("inspection_requests", "request_id", "request_version", "submitted_at"),
    "inspection_report": ("inspection_reports", "inspection_id", "report_version", "inspected_at"),
    "interconnection_application": ("interconnection_applications", "application_id", "application_version", "submitted_at"),
    "interconnection_decision": ("interconnection_decisions", "decision_id", "decision_version", "granted_at"),
    "installation": ("installations", "installation_id", None, "scheduled_at"),
}

_TERMINAL = {
    "structural_review_request": {"WITHDRAWN"},
    "structural_review": {"WITHDRAWN"},
    "permit_application": {"WITHDRAWN"},
    "permit_decision": {"WITHDRAWN", "EXPIRED"},
    "inspection_request": {"WITHDRAWN"},
    "inspection_report": {"VOID"},
    "interconnection_application": {"WITHDRAWN"},
    "interconnection_decision": {"WITHDRAWN"},
}

_DRAFT_TYPES = (
    "structural_review_request",
    "permit_application",
    "inspection_request",
    "interconnection_application",
)


# --------------------------------------------------------------------------------------
# opening fixtures
# --------------------------------------------------------------------------------------
def _opening_projects() -> Dict[str, Project]:
    return {
        "SOL-2026-0042": Project(
            project_id="SOL-2026-0042",
            program_id="ATH-SOLAR-2026",
            site_id="SITE-ATH-118",
            site_address="118 Holly Hill Drive, Athens, GA 30605",
            jurisdiction_id="GA-CC-ATH",
            utility_id="NGE-ATH-01",
            feeder_id="ATH-FDR-12",
            time_zone="America/New_York",
            building_type="COMMERCIAL_LOW_RISE",
            roof_material="STANDING_SEAM_METAL",
            roof_age_years=8,
            array_area_sqft=6120.0,
            module_count=156,
            module_model="REC405AA Pure-R",
            dead_load_psf=3.2,
            attachment_method="CLAMP_TO_STANDING_SEAM",
            scope="ROOFTOP_SOLAR_PV",
            system_size_kw_dc=None,
            system_size_kw_ac=None,
            inverter_model=None,
            electrical_contractor_license=None,
        )
    }


def _opening_structural_requests() -> Dict[str, StructuralReviewRequest]:
    record = StructuralReviewRequest(
        project_id="SOL-2026-0042",
        request_id="SRR-2026-0017",
        request_version=1,
        supersedes_version=None,
        status="SUBMITTED",
        site_id="SITE-ATH-118",
        site_address="118 Holly Hill Drive, Athens, GA 30605",
        building_type="COMMERCIAL_LOW_RISE",
        roof_material="STANDING_SEAM_METAL",
        roof_age_years=8,
        array_area_sqft=6120.0,
        module_count=156,
        module_model="REC405AA Pure-R",
        dead_load_psf=3.2,
        attachment_method="CLAMP_TO_STANDING_SEAM",
        requested_review_due="2026-05-18",
        submitted_at="2026-05-04T13:00:00Z",
        notes="Review 3.2 psf dead load on existing standing-seam roof; framing drawings in local project file.",
        draft=False,
        intended_status="SUBMITTED",
    )
    return {_record_key(record.request_id, record.request_version): record}


def _opening_permit_applications() -> Dict[str, PermitApplication]:
    record = PermitApplication(
        project_id="SOL-2026-0042",
        application_id="PA-2026-0091",
        application_version=1,
        supersedes_version=None,
        status=None,
        site_id="SITE-ATH-118",
        scope="ROOFTOP_SOLAR_PV",
        system_size_kw_dc=None,
        system_size_kw_ac=None,
        module_count=156,
        inverter_model=None,
        structural_review_id=None,
        structural_review_version=None,
        electrical_contractor_license=None,
        submitted_at=None,
        contact_email="permits@athenssolarworks.example",
        notes=None,
        draft=True,
        intended_status="SUBMITTED",
    )
    return {_record_key(record.application_id, record.application_version): record}


# --------------------------------------------------------------------------------------
# main state model
# --------------------------------------------------------------------------------------
class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-05-04T13:00:00+00:00",
        description="Current instant in ISO 8601; the only clock of this world.",
    )
    projects: Dict[str, Project] = Field(default_factory=_opening_projects, description="Projects keyed by project_id.")
    structural_review_requests: Dict[str, StructuralReviewRequest] = Field(default_factory=_opening_structural_requests, description="Outbound structural review request versions keyed by id:version.")
    structural_reviews: Dict[str, StructuralReview] = Field(default_factory=dict, description="Imported structural review versions keyed by review_id:version.")
    permit_applications: Dict[str, PermitApplication] = Field(default_factory=_opening_permit_applications, description="Outbound permit application versions keyed by id:version.")
    permit_decisions: Dict[str, PermitDecision] = Field(default_factory=dict, description="Imported permit decision versions keyed by permit_id:version.")
    inspection_requests: Dict[str, InspectionRequest] = Field(default_factory=dict, description="Outbound inspection request versions keyed by id:version.")
    inspection_reports: Dict[str, InspectionReport] = Field(default_factory=dict, description="Imported inspection report versions keyed by inspection_id:version.")
    interconnection_applications: Dict[str, InterconnectionApplication] = Field(default_factory=dict, description="Outbound interconnection application versions keyed by id:version.")
    interconnection_decisions: Dict[str, InterconnectionDecision] = Field(default_factory=dict, description="Imported interconnection decision versions keyed by decision_id:version.")
    installations: Dict[str, InstallationRecord] = Field(default_factory=dict, description="Local installation records keyed by installation_id.")


AUTHORING_POLICY = {
    "seed": [
        "/projects",
        "/structural_review_requests",
        "/permit_applications",
        "/inspection_requests",
        "/interconnection_applications",
        "/installations",
    ],
    "advance": [
        "/structural_reviews",
        "/permit_decisions",
        "/inspection_reports",
        "/interconnection_decisions",
    ],
    "protected": [
        "/projects/*/project_id",
        "/projects/*/program_id",
        "/projects/*/site_id",
        "/projects/*/site_address",
    ],
    "collections": {
        "/installations": {"key": "installation_id"},
    },
}


# --------------------------------------------------------------------------------------
# authoring validation
# --------------------------------------------------------------------------------------
def _find_version(rows, id_field: str, ver_field: str, doc_id, version) -> bool:
    for row in rows.values():
        if isinstance(row, dict):
            if row.get(id_field) == doc_id and row.get(ver_field) == version:
                return True
        else:
            if getattr(row, id_field, None) == doc_id and getattr(row, ver_field, None) == version:
                return True
    return False


def _get(row, name, default=None):
    if isinstance(row, dict):
        return row.get(name, default)
    return getattr(row, name, default)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate links, version chains and immutable history of an authored state."""
    after = after or {}
    before = before or {}

    # 1. version chains
    for kind, (coll, id_field, ver_field, _ts) in _RECORD_SPECS.items():
        if ver_field is None:
            continue
        rows = after.get(coll) or {}
        for key, row in rows.items():
            ver = _get(row, ver_field)
            sup = _get(row, "supersedes_version")
            doc_id = _get(row, id_field)
            if not isinstance(ver, int) or ver < 1:
                raise ValueError(
                    f"{coll}[{key}].{ver_field} must be an integer >= 1; got {ver!r}"
                )
            if ver == 1:
                if sup is not None:
                    raise ValueError(
                        f"{coll}[{key}].supersedes_version must be null on the first version of "
                        f"{doc_id}; got {sup!r}"
                    )
            else:
                if sup != ver - 1:
                    raise ValueError(
                        f"{coll}[{key}].supersedes_version must be {ver - 1} for version {ver} of "
                        f"{doc_id}; got {sup!r}"
                    )
                if not _find_version(rows, id_field, ver_field, doc_id, ver - 1):
                    raise ValueError(
                        f"{coll}[{key}] version {ver} of {doc_id} supersedes version {sup}, which is "
                        f"not stored; add version {ver - 1} of {doc_id} first"
                    )

    # 2. immutable committed history (sent outbound and imported rows)
    for kind, (coll, id_field, ver_field, _ts) in _RECORD_SPECS.items():
        before_rows = before.get(coll) or {}
        after_rows = after.get(coll) or {}
        for key, old in before_rows.items():
            if key not in after_rows:
                continue
            new = after_rows[key]
            if _get(old, "draft", False):
                continue
            if old != new:
                raise ValueError(
                    f"{coll}[{key}] is a committed record and cannot be rewritten; "
                    f"create the next version instead"
                )

    # 3. references between records
    reviews = after.get("structural_reviews") or {}
    requests = after.get("structural_review_requests") or {}
    decisions = after.get("permit_decisions") or {}
    applications = after.get("permit_applications") or {}
    irequests = after.get("inspection_requests") or {}
    reports = after.get("inspection_reports") or {}
    icas = after.get("interconnection_applications") or {}
    ptos = after.get("interconnection_decisions") or {}
    installs = after.get("installations") or {}

    def need(rows, id_field, ver_field, doc_id, version, owner, field):
        if doc_id is None and version is None:
            return
        if doc_id is None or version is None:
            raise ValueError(
                f"{owner} must set both {field} and its version; got "
                f"{field}={doc_id!r}, version={version!r}"
            )
        if not _find_version(rows, id_field, ver_field, doc_id, version):
            raise ValueError(
                f"{owner}.{field}={doc_id!r} names no stored version {version} in "
                f"{id_field.removesuffix('_id')} records; import or export that record first"
            )

    for key, row in reviews.items():
        need(
            requests, "request_id", "request_version",
            _get(row, "request_id"), _get(row, "request_version"),
            f"structural_reviews[{key}]", "request_id",
        )
    for key, row in applications.items():
        need(
            reviews, "review_id", "review_version",
            _get(row, "structural_review_id"), _get(row, "structural_review_version"),
            f"permit_applications[{key}]", "structural_review_id",
        )
    for key, row in decisions.items():
        need(
            applications, "application_id", "application_version",
            _get(row, "application_id"), _get(row, "application_version"),
            f"permit_decisions[{key}]", "application_id",
        )
    for key, row in irequests.items():
        need(
            decisions, "permit_id", "permit_version",
            _get(row, "permit_id"), _get(row, "permit_version"),
            f"inspection_requests[{key}]", "permit_id",
        )
    for key, row in reports.items():
        need(
            irequests, "request_id", "request_version",
            _get(row, "request_id"), _get(row, "request_version"),
            f"inspection_reports[{key}]", "request_id",
        )
        need(
            decisions, "permit_id", "permit_version",
            _get(row, "permit_id"), _get(row, "permit_version"),
            f"inspection_reports[{key}]", "permit_id",
        )
    for key, row in icas.items():
        need(
            decisions, "permit_id", "permit_version",
            _get(row, "permit_id"), _get(row, "permit_version"),
            f"interconnection_applications[{key}]", "permit_id",
        )
        need(
            reports, "inspection_id", "report_version",
            _get(row, "inspection_id"), _get(row, "report_version"),
            f"interconnection_applications[{key}]", "inspection_id",
        )
    for key, row in ptos.items():
        need(
            icas, "application_id", "application_version",
            _get(row, "application_id"), _get(row, "application_version"),
            f"interconnection_decisions[{key}]", "application_id",
        )
    for key, row in installs.items():
        need(
            reviews, "review_id", "review_version",
            _get(row, "structural_review_id"), _get(row, "structural_review_version"),
            f"installations[{key}]", "structural_review_id",
        )
        need(
            decisions, "permit_id", "permit_version",
            _get(row, "permit_id"), _get(row, "permit_version"),
            f"installations[{key}]", "permit_id",
        )


# --------------------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------------------
class AthensSolarWorks:
    """Athens Solarize 2026 contractor-side coordination console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- internal helpers ----------------
    def _now(self) -> datetime:
        return _parse_ts(self.config.current_time)

    def _stamp(self) -> str:
        return _fmt_ts(self._now())

    def _project(self, project_id) -> Project:
        pid = _req_str(project_id, "project_id")
        project = self.config.projects.get(pid)
        if project is None:
            raise _Refuse("not_found", f"Unknown project_id {pid!r}.", "project_id")
        return project

    def _today(self, project: Project) -> date:
        return self._now().astimezone(ZoneInfo(project.time_zone or TZ_NAME)).date()

    def _local_date(self, dt: datetime, project: Project) -> date:
        return dt.astimezone(ZoneInfo(project.time_zone or TZ_NAME)).date()

    def _expired(self, expires_on: Optional[str], project: Project) -> bool:
        if expires_on is None:
            return False
        return _parse_date(expires_on) < self._today(project)

    def _max_version(self, rows, id_field: str, ver_field: str, doc_id) -> int:
        best = 0
        for row in rows.values():
            if getattr(row, id_field) == doc_id:
                best = max(best, getattr(row, ver_field))
        return best

    def _sent_heads(self, rows, id_field: str, ver_field: str) -> list:
        """Highest sent (non-draft) version of every document identity in a collection."""
        heads = {}
        for rec in rows.values():
            if getattr(rec, "draft", False):
                continue
            doc_id = getattr(rec, id_field)
            cur = heads.get(doc_id)
            if cur is None or getattr(rec, ver_field) > getattr(cur, ver_field):
                heads[doc_id] = rec
        return list(heads.values())

    def _current_doc(self, rows, id_field: str, ver_field: str, terminal=None):
        """Highest nonterminal sent version across the document identities of a collection."""
        terminal = terminal or ()
        cands = [
            r
            for r in self._sent_heads(rows, id_field, ver_field)
            if getattr(r, "status", None) not in terminal
        ]
        if not cands:
            return None
        cands.sort(key=lambda r: (getattr(r, ver_field), getattr(r, id_field)))
        return cands[-1]

    def _display_doc(self, rows, id_field: str, ver_field: str, terminal, project_id: str):
        cur = self._current_doc(rows, id_field, ver_field, terminal)
        if cur is not None and getattr(cur, "project_id", project_id) == project_id:
            return cur
        cands = [r for r in rows.values() if getattr(r, "project_id", project_id) == project_id]
        if not cands:
            return None
        cands.sort(key=lambda r: (getattr(r, ver_field), getattr(r, id_field)))
        return cands[-1]

    def _is_current(self, rec, kind: str) -> bool:
        if rec is None:
            return False
        coll, id_field, ver_field, _ts = _RECORD_SPECS[kind]
        if ver_field is None:
            return True
        if getattr(rec, "draft", False):
            return False
        status = getattr(rec, "status", None)
        if status is None or status in _TERMINAL.get(kind, set()):
            return False
        rows = getattr(self.config, coll)
        for other in rows.values():
            if getattr(other, "draft", False):
                continue
            if getattr(other, id_field) != getattr(rec, id_field):
                continue
            if getattr(other, ver_field) > getattr(rec, ver_field):
                return False
        return True

    def _claim_version_slot(self, rows, id_field: str, ver_field: str, doc_id: str,
                            version: int, supersedes: Optional[int]):
        key = _record_key(doc_id, version)
        existing = rows.get(key)
        max_v = self._max_version(rows, id_field, ver_field, doc_id)
        if existing is not None:
            if not existing.draft:
                raise _Refuse(
                    "immutable_record",
                    f"{doc_id} v{version} is already sent and cannot be edited; prepare version {max_v + 1}.",
                    "version",
                )
            if version != max_v:
                raise _Refuse(
                    "version_out_of_order",
                    f"Only the highest draft version ({max_v}) of {doc_id} can be edited.",
                    "version",
                )
        elif version != max_v + 1:
            raise _Refuse(
                "version_out_of_order",
                f"Expected version {max_v + 1} of {doc_id}; got {version}.",
                "version",
            )
        if version == 1:
            if supersedes is not None:
                raise _Refuse(
                    "invalid_supersedes",
                    f"Version 1 of {doc_id} must have supersedes_version null.",
                    "supersedes_version",
                )
        else:
            if supersedes != version - 1:
                raise _Refuse(
                    "invalid_supersedes",
                    f"Version {version} of {doc_id} must have supersedes_version {version - 1}.",
                    "supersedes_version",
                )
            prior = rows.get(_record_key(doc_id, version - 1))
            if prior is None:
                raise _Refuse(
                    "missing_predecessor",
                    f"Version {version - 1} of {doc_id} does not exist.",
                    "supersedes_version",
                )
            if prior.draft:
                raise _Refuse(
                    "predecessor_unsent",
                    f"Version {version - 1} of {doc_id} is still an unsent draft; export it before creating version {version}.",
                    "supersedes_version",
                )
        return existing

    def _latest_installation(self, project_id: str):
        best = None
        best_key = None
        for rec in self.config.installations.values():
            if rec.project_id != project_id:
                continue
            key = (_parse_ts(rec.scheduled_at), rec.installation_id)
            if best_key is None or key > best_key:
                best, best_key = rec, key
        return best

    def _next_installation_id(self) -> str:
        best = 0
        prefix = "INST-2026-"
        for iid in self.config.installations:
            if iid.startswith(prefix):
                suffix = iid[len(prefix):]
                if suffix.isdigit():
                    best = max(best, int(suffix))
        n = best + 1
        while f"{prefix}{n:04d}" in self.config.installations:
            n += 1
        return f"{prefix}{n:04d}"

    # ---------------- evidence gates ----------------
    def _snapshot_mismatch(self, rec, project: Project) -> Optional[str]:
        for name in (
            "site_id",
            "site_address",
            "building_type",
            "roof_material",
            "roof_age_years",
            "array_area_sqft",
            "module_count",
            "module_model",
            "dead_load_psf",
            "attachment_method",
        ):
            left = getattr(rec, name)
            right = getattr(project, name)
            if name in ("array_area_sqft", "dead_load_psf"):
                if not _num_eq(left, right):
                    return name
            elif left != right:
                return name
        return None

    def _application_snapshot_mismatch(self, app, project: Project) -> Optional[str]:
        for name in (
            "site_id",
            "scope",
            "system_size_kw_dc",
            "system_size_kw_ac",
            "module_count",
            "inverter_model",
            "electrical_contractor_license",
        ):
            left = getattr(app, name)
            right = getattr(project, name)
            if name in ("system_size_kw_dc", "system_size_kw_ac"):
                if not _num_eq(left, right):
                    return name
            elif left != right:
                return name
        return None

    def _request_gate(self, project: Project):
        req = self._current_doc(
            self.config.structural_review_requests,
            "request_id",
            "request_version",
            {"WITHDRAWN"},
        )
        if req is None:
            return False, "no SUBMITTED structural review request", None
        if req.status != "SUBMITTED":
            return False, f"current structural review request status is {req.status}", req
        mismatch = self._snapshot_mismatch(req, project)
        if mismatch is not None:
            return (
                False,
                "current structural review request no longer matches the project design "
                f"({mismatch}); export a new request version",
                req,
            )
        return True, None, req

    def _structural_gate(self, project: Project):
        req_ok, req_reason, req = self._request_gate(project)
        all_heads = self._sent_heads(self.config.structural_reviews, "review_id", "review_version")
        all_heads.sort(key=lambda r: (r.review_version, r.review_id))
        heads = [r for r in all_heads if r.status != "WITHDRAWN"]
        fallback = (heads or all_heads)[-1] if (heads or all_heads) else None
        if req is None:
            return False, req_reason, fallback, None
        matching = [
            r
            for r in heads
            if r.request_id == req.request_id and r.request_version == req.request_version
        ]
        if not matching:
            withdrawn = [
                r
                for r in all_heads
                if r.request_id == req.request_id
                and r.request_version == req.request_version
                and r.status == "WITHDRAWN"
            ]
            if withdrawn:
                return False, "current structural review is WITHDRAWN", withdrawn[-1], req
            reason = (
                "no structural review received"
                if fallback is None
                else "no structural review received for the current structural request version"
            )
            return False, reason, fallback, req
        rev = matching[-1]
        if rev.site_id != project.site_id:
            return False, "structural review site does not match the project site", rev, req
        if rev.status == "WITHDRAWN":
            return False, "current structural review is WITHDRAWN", rev, req
        if rev.status != "ACCEPTED":
            return False, f"current structural review status is {rev.status}", rev, req
        if rev.required_reinforcement:
            return False, "structural review reports unresolved required reinforcement", rev, req
        if rev.max_allowed_dead_load_psf is None:
            return False, "structural review has no assessed maximum allowed dead load", rev, req
        if _dec(rev.max_allowed_dead_load_psf) < _dec(project.dead_load_psf):
            return False, "design dead load exceeds the reviewed maximum allowed dead load", rev, req
        if self._expired(rev.expires_on, project):
            return False, f"structural review expired on {rev.expires_on}", rev, req
        if not req_ok:
            return False, req_reason, rev, req
        return True, None, rev, req

    def _permit_gate(self, project: Project):
        app = self._current_doc(
            self.config.permit_applications, "application_id", "application_version", {"WITHDRAWN"}
        )
        dec = self._current_doc(
            self.config.permit_decisions, "permit_id", "permit_version", {"WITHDRAWN", "EXPIRED"}
        )
        if app is None:
            return False, "no SUBMITTED permit application", dec, None
        if app.status != "SUBMITTED":
            return False, f"current permit application status is {app.status}", dec, app
        mismatch = self._application_snapshot_mismatch(app, project)
        if mismatch is not None:
            return (
                False,
                "current permit application no longer matches the project design "
                f"({mismatch}); export a new application version",
                dec,
                app,
            )
        if dec is None:
            last_dec = self._display_doc(
                self.config.permit_decisions,
                "permit_id",
                "permit_version",
                {"WITHDRAWN", "EXPIRED"},
                project.project_id,
            )
            if last_dec is not None and last_dec.status in ("WITHDRAWN", "EXPIRED"):
                return False, f"current permit decision status is {last_dec.status}", last_dec, app
            return False, "no permit decision received", None, app
        if dec.application_id != app.application_id or dec.application_version != app.application_version:
            return False, "permit decision does not cite the current permit application version", dec, app
        if dec.status not in ("APPROVED", "APPROVED_WITH_CONDITIONS"):
            return False, f"current permit decision status is {dec.status}", dec, app
        if dec.scope != app.scope or dec.scope != project.scope:
            return False, "permit decision scope does not match the project and application scope", dec, app
        if self._expired(dec.expires_on, project):
            return False, f"permit expired on {dec.expires_on}", dec, app
        if dec.approved_system_size_kw_dc is None or dec.approved_system_size_kw_ac is None:
            return False, "permit decision carries no approved system size", dec, app
        s_ok, s_reason, rev, _req = self._structural_gate(project)
        if not s_ok:
            return False, f"structural evidence is not current: {s_reason}", dec, app
        if app.structural_review_id != rev.review_id or app.structural_review_version != rev.review_version:
            return False, "permit application does not cite the current accepted structural review version", dec, app
        return True, None, dec, app

    def _report_gate(self, project: Project):
        ireq = self._current_doc(
            self.config.inspection_requests, "request_id", "request_version", {"WITHDRAWN"}
        )
        all_heads = self._sent_heads(self.config.inspection_reports, "inspection_id", "report_version")
        all_heads.sort(key=lambda r: (r.report_version, r.inspection_id))
        heads = [r for r in all_heads if r.status != "VOID"]
        fallback = (heads or all_heads)[-1] if (heads or all_heads) else None
        if ireq is None:
            reason = "no inspection report received" if fallback is None else "no SUBMITTED inspection request"
            return False, reason, fallback, None
        matching = [
            r
            for r in heads
            if r.request_id == ireq.request_id and r.request_version == ireq.request_version
        ]
        if not matching:
            voided = [
                r
                for r in all_heads
                if r.request_id == ireq.request_id
                and r.request_version == ireq.request_version
                and r.status == "VOID"
            ]
            if voided:
                return False, "current inspection report status is VOID", voided[-1], ireq
            reason = (
                "no inspection report received"
                if fallback is None
                else "no inspection report received for the current inspection request version"
            )
            return False, reason, fallback, ireq
        rep = matching[-1]
        if rep.inspection_type != "FINAL_ELECTRICAL":
            return False, "current inspection report is not a FINAL_ELECTRICAL inspection", rep, ireq
        if rep.status != "PASS":
            return False, f"current inspection report status is {rep.status}", rep, ireq
        if self._expired(rep.valid_through, project):
            return False, f"inspection report validity ended on {rep.valid_through}", rep, ireq
        p_ok, p_reason, pdec, _papp = self._permit_gate(project)
        if not p_ok:
            return False, f"permit evidence is not current: {p_reason}", rep, ireq
        if rep.permit_id != pdec.permit_id or rep.permit_version != pdec.permit_version:
            return False, "inspection report does not cite the current permit version", rep, ireq
        return True, None, rep, ireq

    def _pto_gate(self, project: Project):
        app = self._current_doc(
            self.config.interconnection_applications, "application_id", "application_version", {"WITHDRAWN"}
        )
        dec = self._current_doc(
            self.config.interconnection_decisions,
            "decision_id",
            "decision_version",
            {"WITHDRAWN", "EXPIRED"},
        )
        if app is None:
            return False, "no SUBMITTED interconnection application", dec, None
        if dec is None:
            last_dec = self._display_doc(
                self.config.interconnection_decisions,
                "decision_id",
                "decision_version",
                {"WITHDRAWN", "EXPIRED"},
                project.project_id,
            )
            if last_dec is not None and last_dec.status in ("WITHDRAWN", "EXPIRED"):
                return False, f"current interconnection decision status is {last_dec.status}", last_dec, app
            return False, "no interconnection decision received", None, app
        if dec.application_id != app.application_id or dec.application_version != app.application_version:
            return False, "interconnection decision does not cite the current interconnection application version", dec, app
        if dec.status not in ("APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL"):
            return False, f"current interconnection decision status is {dec.status}", dec, app
        if self._expired(dec.expires_on, project):
            return False, f"interconnection authorization expired on {dec.expires_on}", dec, app
        p_ok, p_reason, pdec, _papp = self._permit_gate(project)
        if not p_ok:
            return False, f"permit evidence is not current: {p_reason}", dec, app
        if app.permit_id != pdec.permit_id or app.permit_version != pdec.permit_version:
            return False, "interconnection application does not cite the current permit version", dec, app
        r_ok, r_reason, rep, _ireq = self._report_gate(project)
        if not r_ok:
            return False, f"inspection evidence is not current: {r_reason}", dec, app
        if app.inspection_id != rep.inspection_id or app.report_version != rep.report_version:
            return False, "interconnection application does not cite the current inspection report version", dec, app
        return True, None, dec, app

    # ---------------- read views ----------------
    def _gates(self, project: Project) -> dict:
        s_ok, _sr, _rev, _req = self._structural_gate(project)
        p_ok, _pr, _dec, _app = self._permit_gate(project)
        r_ok, _rr, _rep, _ireq = self._report_gate(project)
        o_ok, _or, _pto, _ica = self._pto_gate(project)
        design_complete = all(
            v is not None
            for v in (
                project.system_size_kw_dc,
                project.system_size_kw_ac,
                project.inverter_model,
                project.electrical_contractor_license,
            )
        )
        inst = self._latest_installation(project.project_id)
        completed = inst is not None and inst.status == "COMPLETED"
        can_permit = bool(design_complete and s_ok)
        can_schedule = bool(can_permit and p_ok)
        can_final = bool(can_schedule and completed)
        can_ica = bool(can_final and r_ok)
        return {
            "can_submit_permit_application": can_permit,
            "can_schedule_installation": can_schedule,
            "can_submit_final_inspection": can_final,
            "can_submit_interconnection_application": can_ica,
            "can_operate": bool(o_ok and completed),
        }

    def _evidence(self, project: Project) -> dict:
        pid = project.project_id
        s_ok, s_reason, rev, _a = self._structural_gate(project)
        if rev is None:
            rev = self._display_doc(
                self.config.structural_reviews, "review_id", "review_version", {"WITHDRAWN"}, pid
            )
        p_ok, p_reason, dec, _c = self._permit_gate(project)
        if dec is None:
            dec = self._display_doc(
                self.config.permit_decisions,
                "permit_id",
                "permit_version",
                {"WITHDRAWN", "EXPIRED"},
                pid,
            )
        r_ok, r_reason, rep, _e = self._report_gate(project)
        if rep is None:
            rep = self._display_doc(
                self.config.inspection_reports, "inspection_id", "report_version", {"VOID"}, pid
            )
        o_ok, o_reason, pto, _g = self._pto_gate(project)
        if pto is None:
            pto = self._display_doc(
                self.config.interconnection_decisions,
                "decision_id",
                "decision_version",
                {"WITHDRAWN", "EXPIRED"},
                pid,
            )
        req = self._display_doc(
            self.config.structural_review_requests, "request_id", "request_version", {"WITHDRAWN"}, pid
        )
        app = self._display_doc(
            self.config.permit_applications, "application_id", "application_version", {"WITHDRAWN"}, pid
        )
        ireq = self._display_doc(
            self.config.inspection_requests, "request_id", "request_version", {"WITHDRAWN"}, pid
        )
        ica = self._display_doc(
            self.config.interconnection_applications,
            "application_id",
            "application_version",
            {"WITHDRAWN"},
            pid,
        )
        inst = self._latest_installation(project.project_id)
        return {
            "structural_request": {
                "request_id": req.request_id if req else None,
                "request_version": req.request_version if req else None,
                "status": req.status if req else None,
                "current": self._is_current(req, "structural_review_request"),
            },
            "structural_review": {
                "review_id": rev.review_id if rev else None,
                "review_version": rev.review_version if rev else None,
                "status": rev.status if rev else None,
                "current": self._is_current(rev, "structural_review"),
                "supports_permit": bool(s_ok),
                "reason": s_reason,
            },
            "permit_application": {
                "application_id": app.application_id if app else None,
                "application_version": app.application_version if app else None,
                "status": app.status if app else None,
                "current": self._is_current(app, "permit_application"),
            },
            "permit_decision": {
                "permit_id": dec.permit_id if dec else None,
                "permit_version": dec.permit_version if dec else None,
                "status": dec.status if dec else None,
                "current": self._is_current(dec, "permit_decision"),
                "authorizes_construction": bool(p_ok),
                "reason": p_reason,
            },
            "inspection_request": {
                "request_id": ireq.request_id if ireq else None,
                "request_version": ireq.request_version if ireq else None,
                "status": ireq.status if ireq else None,
                "current": self._is_current(ireq, "inspection_request"),
            },
            "inspection_report": {
                "inspection_id": rep.inspection_id if rep else None,
                "report_version": rep.report_version if rep else None,
                "status": rep.status if rep else None,
                "current": self._is_current(rep, "inspection_report"),
                "authorizes_close_out": bool(r_ok),
                "reason": r_reason,
            },
            "interconnection_application": {
                "application_id": ica.application_id if ica else None,
                "application_version": ica.application_version if ica else None,
                "status": ica.status if ica else None,
                "current": self._is_current(ica, "interconnection_application"),
            },
            "interconnection_decision": {
                "decision_id": pto.decision_id if pto else None,
                "decision_version": pto.decision_version if pto else None,
                "status": pto.status if pto else None,
                "current": self._is_current(pto, "interconnection_decision"),
                "authorizes_operation": bool(o_ok),
                "reason": o_reason,
            },
            "installation": {
                "installation_id": inst.installation_id if inst else None,
                "status": inst.status if inst else None,
            },
        }

    # ==================================================================================
    # tools
    # ==================================================================================
    @tool
    def get_project(self, project_id: str) -> dict:
        """Read the project design basis and the computed current-evidence gates.

        Read-only. The current record of a document lineage is its highest sent version, never a
        draft; it carries authority only while its status is not terminal, its cited upstream
        version and design snapshot still match, and its authority dates (expires_on,
        valid_through) have not passed on the current America/New_York date of current_time.

        Args:
            project_id: Business project key, for example SOL-2026-0042.

        Returns:
            project, gates (can_submit_permit_application, can_schedule_installation,
            can_submit_final_inspection, can_submit_interconnection_application, can_operate)
            and evidence describing each current document with the reason a gate is closed.
        """
        try:
            project = self._project(project_id)
            return {
                "project": project.model_dump(),
                "gates": self._gates(project),
                "evidence": self._evidence(project),
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def update_project_design(
        self,
        project_id: str,
        building_type: BuildingType,
        roof_material: RoofMaterial,
        roof_age_years: int,
        array_area_sqft: float,
        module_count: int,
        module_model: str,
        dead_load_psf: float,
        attachment_method: AttachmentMethod,
        scope: ScopeType,
        system_size_kw_dc: float,
        system_size_kw_ac: float,
        inverter_model: str,
        electrical_contractor_license: str,
    ) -> dict:
        """Replace the project structural and electrical design basis.

        Writes the complete design. Already-sent documents are never edited; the response tells
        you whether the current sent request or application must be revised through a new version.

        Args:
            project_id: Business project key.
            building_type: COMMERCIAL_LOW_RISE, RESIDENTIAL or MIXED_USE.
            roof_material: STANDING_SEAM_METAL, ASPHALT_SHINGLE, TPO_MEMBRANE or OTHER.
            roof_age_years: Whole roof age in years, zero or more.
            array_area_sqft: Decimal square feet, greater than zero.
            module_count: Whole module count, greater than zero.
            module_model: Module model text.
            dead_load_psf: Decimal pounds per square foot, greater than zero.
            attachment_method: CLAMP_TO_STANDING_SEAM, BALLASTED, PENETRATING or RACKED.
            scope: ROOFTOP_SOLAR_PV or ROOFTOP_SOLAR_PV_WITH_STORAGE.
            system_size_kw_dc: Decimal kW DC, greater than zero.
            system_size_kw_ac: Decimal kW AC, greater than zero.
            inverter_model: Inverter model text.
            electrical_contractor_license: Georgia electrical contractor license identifier.

        Returns:
            project with the stored design basis, plus stale_structural_request and
            stale_permit_application flags that are true when an already-sent document no
            longer matches this design and a new version is required.
        """
        try:
            project = self._project(project_id)
            updated = project.model_copy(
                update={
                    "building_type": _req_enum(building_type, "building_type", ["COMMERCIAL_LOW_RISE", "RESIDENTIAL", "MIXED_USE"]),
                    "roof_material": _req_enum(roof_material, "roof_material", ["STANDING_SEAM_METAL", "ASPHALT_SHINGLE", "TPO_MEMBRANE", "OTHER"]),
                    "roof_age_years": _req_int(roof_age_years, "roof_age_years", 0),
                    "array_area_sqft": _req_num(array_area_sqft, "array_area_sqft", positive=True),
                    "module_count": _req_int(module_count, "module_count", 1),
                    "module_model": _req_str(module_model, "module_model"),
                    "dead_load_psf": _req_num(dead_load_psf, "dead_load_psf", positive=True),
                    "attachment_method": _req_enum(attachment_method, "attachment_method", ["CLAMP_TO_STANDING_SEAM", "BALLASTED", "PENETRATING", "RACKED"]),
                    "scope": _req_enum(scope, "scope", ["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"]),
                    "system_size_kw_dc": _req_num(system_size_kw_dc, "system_size_kw_dc", positive=True),
                    "system_size_kw_ac": _req_num(system_size_kw_ac, "system_size_kw_ac", positive=True),
                    "inverter_model": _req_str(inverter_model, "inverter_model"),
                    "electrical_contractor_license": _req_str(electrical_contractor_license, "electrical_contractor_license"),
                }
            )
            updated = Project(**updated.model_dump())

            req = self._current_doc(
                self.config.structural_review_requests,
                "request_id",
                "request_version",
                {"WITHDRAWN"},
            )
            stale_request = req is not None and (
                req.site_id != updated.site_id
                or req.site_address != updated.site_address
                or req.building_type != updated.building_type
                or req.roof_material != updated.roof_material
                or req.roof_age_years != updated.roof_age_years
                or not _num_eq(req.array_area_sqft, updated.array_area_sqft)
                or req.module_count != updated.module_count
                or req.module_model != updated.module_model
                or not _num_eq(req.dead_load_psf, updated.dead_load_psf)
                or req.attachment_method != updated.attachment_method
            )
            app = self._current_doc(
                self.config.permit_applications,
                "application_id",
                "application_version",
                {"WITHDRAWN"},
            )
            stale_application = app is not None and (
                app.site_id != updated.site_id
                or app.scope != updated.scope
                or not _num_eq(app.system_size_kw_dc, updated.system_size_kw_dc)
                or not _num_eq(app.system_size_kw_ac, updated.system_size_kw_ac)
                or app.module_count != updated.module_count
                or app.inverter_model != updated.inverter_model
                or app.electrical_contractor_license != updated.electrical_contractor_license
            )

            self.config.projects[project.project_id] = updated
            return {
                "project": updated.model_dump(),
                "stale_structural_request": bool(stale_request),
                "stale_permit_application": bool(stale_application),
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def save_structural_request_draft(
        self,
        project_id: str,
        request_id: str,
        request_version: int,
        supersedes_version: Optional[int],
        intended_status: RequestStatus,
        requested_review_due: Optional[str],
        notes: Optional[str],
    ) -> dict:
        """Create or edit an unsent structural-review-request version.

        For SUBMITTED the design snapshot is copied from the project. For WITHDRAWN the
        immediately prior sent version must exist and its content is copied. Version 1 takes
        supersedes_version null; version N takes N-1 and requires that prior sent version.
        Sent versions are immutable. Nothing is sent to Piedmont Structural here.

        Args:
            project_id: Business project key.
            request_id: Document identity; use SRR-2026-0017 for the existing lineage.
            request_version: Version number to create or edit, starting at 1.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            intended_status: SUBMITTED or WITHDRAWN, written when the draft is exported.
            requested_review_due: YYYY-MM-DD requested due date or null.
            notes: Free-form note or null.

        Returns:
            record (the stored draft with status and submitted_at null), draft true, and the
            intended_status; export_structural_review_request sends this exact version.
        """
        try:
            project = self._project(project_id)
            rid = _req_str(request_id, "request_id")
            version = _req_int(request_version, "request_version", 1)
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            intended = _req_enum(intended_status, "intended_status", ["SUBMITTED", "WITHDRAWN"])
            due = _opt_date(requested_review_due, "requested_review_due")
            due_text = due.isoformat() if due else None
            note = _opt_str(notes, "notes")

            rows = self.config.structural_review_requests
            existing = self._claim_version_slot(rows, "request_id", "request_version", rid, version, supersedes)

            if intended == "WITHDRAWN":
                prior = rows.get(_record_key(rid, version - 1)) if version > 1 else None
                if prior is None:
                    raise _Refuse(
                        "missing_predecessor",
                        f"A WITHDRAWN version of {rid} must follow a sent version; version {version - 1} is not stored.",
                        "supersedes_version",
                    )
                if prior.status != "SUBMITTED":
                    raise _Refuse(
                        "not_withdrawable",
                        f"Version {version - 1} of {rid} has status {prior.status}; only a SUBMITTED version can be withdrawn.",
                        "supersedes_version",
                    )
                if due_text is not None and due_text != prior.requested_review_due:
                    raise _Refuse(
                        "content_mismatch",
                        f"A WITHDRAWN version copies version {version - 1}; requested_review_due must stay {prior.requested_review_due!r}.",
                        "requested_review_due",
                    )
                if note is not None and note != prior.notes:
                    raise _Refuse(
                        "content_mismatch",
                        f"A WITHDRAWN version copies version {version - 1}; notes must stay unchanged.",
                        "notes",
                    )
                record = StructuralReviewRequest(
                    project_id=project.project_id,
                    request_id=rid,
                    request_version=version,
                    supersedes_version=supersedes,
                    status=None,
                    site_id=prior.site_id,
                    site_address=prior.site_address,
                    building_type=prior.building_type,
                    roof_material=prior.roof_material,
                    roof_age_years=prior.roof_age_years,
                    array_area_sqft=prior.array_area_sqft,
                    module_count=prior.module_count,
                    module_model=prior.module_model,
                    dead_load_psf=prior.dead_load_psf,
                    attachment_method=prior.attachment_method,
                    requested_review_due=prior.requested_review_due,
                    submitted_at=None,
                    notes=prior.notes,
                    draft=True,
                    intended_status="WITHDRAWN",
                )
            else:
                record = StructuralReviewRequest(
                    project_id=project.project_id,
                    request_id=rid,
                    request_version=version,
                    supersedes_version=supersedes,
                    status=None,
                    site_id=project.site_id,
                    site_address=project.site_address,
                    building_type=project.building_type,
                    roof_material=project.roof_material,
                    roof_age_years=project.roof_age_years,
                    array_area_sqft=project.array_area_sqft,
                    module_count=project.module_count,
                    module_model=project.module_model,
                    dead_load_psf=project.dead_load_psf,
                    attachment_method=project.attachment_method,
                    requested_review_due=due_text,
                    submitted_at=None,
                    notes=note,
                    draft=True,
                    intended_status="SUBMITTED",
                )

            rows[_record_key(rid, version)] = record
            return {
                "record": self._wire_structural_request(record),
                "draft": True,
                "intended_status": record.intended_status,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def export_structural_review_request(self, project_id: str, request_id: str, request_version: int) -> dict:
        """Send a stored structural-review-request draft to Piedmont Structural.

        The draft's design snapshot must still match the current project for a SUBMITTED export;
        a WITHDRAWN export must follow a live submitted version. Exporting sets submitted_at to
        the current time, makes the version immutable and creates no structural authority.

        Args:
            project_id: Business project key.
            request_id: Draft document identity.
            request_version: Draft version to send.

        Returns:
            The flat wire object (project_id, request_id, request_version, supersedes_version,
            status, site and design fields, requested_review_due, submitted_at, notes) exactly as
            transmitted to the structural engineer.
        """
        try:
            project = self._project(project_id)
            rid = _req_str(request_id, "request_id")
            version = _req_int(request_version, "request_version", 1)
            rows = self.config.structural_review_requests
            key = _record_key(rid, version)
            record = rows.get(key)
            if record is None:
                raise _Refuse("not_found", f"No structural review request {rid} v{version}.", "request_version")
            if not record.draft:
                raise _Refuse(
                    "immutable_record",
                    f"{rid} v{version} is already sent and immutable.",
                    "request_version",
                )
            if record.project_id != project.project_id:
                raise _Refuse("project_mismatch", f"{rid} v{version} belongs to another project.", "request_id")

            if record.intended_status == "SUBMITTED":
                mismatched = None
                if record.site_id != project.site_id:
                    mismatched = "site_id"
                elif record.site_address != project.site_address:
                    mismatched = "site_address"
                elif record.building_type != project.building_type:
                    mismatched = "building_type"
                elif record.roof_material != project.roof_material:
                    mismatched = "roof_material"
                elif record.roof_age_years != project.roof_age_years:
                    mismatched = "roof_age_years"
                elif not _num_eq(record.array_area_sqft, project.array_area_sqft):
                    mismatched = "array_area_sqft"
                elif record.module_count != project.module_count:
                    mismatched = "module_count"
                elif record.module_model != project.module_model:
                    mismatched = "module_model"
                elif not _num_eq(record.dead_load_psf, project.dead_load_psf):
                    mismatched = "dead_load_psf"
                elif record.attachment_method != project.attachment_method:
                    mismatched = "attachment_method"
                if mismatched is not None:
                    raise _Refuse(
                        "design_snapshot_stale",
                        f"The draft no longer matches the current project design ({mismatched}); "
                        f"update {rid} v{version} with save_structural_request_draft before exporting.",
                        mismatched,
                    )
            else:
                prior = rows.get(_record_key(rid, version - 1)) if version > 1 else None
                if prior is None or prior.draft or prior.status != "SUBMITTED":
                    raise _Refuse(
                        "missing_predecessor",
                        f"A WITHDRAWN version of {rid} must follow a live SUBMITTED version; "
                        f"version {version - 1} does not qualify.",
                        "supersedes_version",
                    )

            sent = record.model_copy(
                update={
                    "status": record.intended_status,
                    "submitted_at": self._stamp(),
                    "draft": False,
                }
            )
            rows[key] = sent
            return self._wire_structural_request(sent)
        except _Refuse as exc:
            return exc.payload

    @tool
    def import_structural_review(
        self,
        project_id: str,
        site_id: str,
        review_id: str,
        review_version: int,
        supersedes_version: Optional[int],
        status: StructuralReviewStatus,
        request_id: str,
        request_version: int,
        roof_framing_result: RoofFramingResult,
        max_allowed_dead_load_psf: Optional[float],
        required_reinforcement: Optional[str],
        conditions: Optional[str],
        reviewed_at: str,
        engineer_license: str,
        expires_on: Optional[str],
    ) -> dict:
        """Store one versioned structural review received from Piedmont Structural.

        The cited request version must exist and be SUBMITTED, reviewed_at must fall between
        that request's submitted_at and current_time, and expires_on cannot precede the reviewed
        local date. A repeat of an identical version is refused without writing; a stored version
        is never overwritten.

        Args:
            project_id: Business project key.
            site_id: Site key; must equal the project site.
            review_id: Review document identity.
            review_version: Integer review version starting at 1.
            supersedes_version: Null on version 1, otherwise review_version minus 1.
            status: ACCEPTED, REINFORCEMENT_REQUIRED, REJECTED or WITHDRAWN.
            request_id: Cited structural review request identity.
            request_version: Cited structural review request version.
            roof_framing_result: ADEQUATE, REINFORCEMENT_REQUIRED or NOT_ASSESSABLE.
            max_allowed_dead_load_psf: Decimal psf, null when not assessed or rejected.
            required_reinforcement: Reinforcement text or null.
            conditions: Review conditions text or null.
            reviewed_at: ISO 8601 UTC review timestamp.
            engineer_license: Engineer license identifier.
            expires_on: YYYY-MM-DD expiry or null.

        Returns:
            record (the stored wire version), current, supports_permit and reason; supports_permit
            is true only for an unexpired ACCEPTED review of the current request version whose
            assessed maximum dead load covers the design dead load.
        """
        try:
            project = self._project(project_id)
            site = _req_str(site_id, "site_id")
            if site != project.site_id:
                raise _Refuse("site_mismatch", f"site_id must be {project.site_id} for this project.", "site_id")
            rev_id = _req_str(review_id, "review_id")
            version = _req_int(review_version, "review_version", 1)
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            st = _req_enum(status, "status", ["ACCEPTED", "REINFORCEMENT_REQUIRED", "REJECTED", "WITHDRAWN"])
            req_id = _req_str(request_id, "request_id")
            req_version = _req_int(request_version, "request_version", 1)
            framing = _req_enum(roof_framing_result, "roof_framing_result", ["ADEQUATE", "REINFORCEMENT_REQUIRED", "NOT_ASSESSABLE"])
            max_load = _opt_num(max_allowed_dead_load_psf, "max_allowed_dead_load_psf", positive=True)
            reinforcement = _opt_str(required_reinforcement, "required_reinforcement")
            conds = _opt_str(conditions, "conditions")
            reviewed_dt, reviewed_raw = _req_ts(reviewed_at, "reviewed_at")
            license_text = _req_str(engineer_license, "engineer_license")
            expiry = _opt_date(expires_on, "expires_on")
            expiry_text = expiry.isoformat() if expiry else None

            if st == "REJECTED" or framing == "NOT_ASSESSABLE":
                if max_load is not None:
                    raise _Refuse(
                        "invalid_payload",
                        "max_allowed_dead_load_psf must be null when the review is REJECTED or the framing is NOT_ASSESSABLE.",
                        "max_allowed_dead_load_psf",
                    )

            req = self.config.structural_review_requests.get(_record_key(req_id, req_version))
            if req is None:
                raise _Refuse(
                    "unknown_request",
                    f"Structural review request {req_id} v{req_version} is not stored; the review must cite a request version sent to Piedmont Structural.",
                    "request_id",
                )
            if req.status != "SUBMITTED":
                raise _Refuse(
                    "request_not_submitted",
                    f"Structural review request {req_id} v{req_version} has status {req.status}; only a SUBMITTED request can be reviewed.",
                    "request_id",
                )
            now = self._now()
            if reviewed_dt > now:
                raise _Refuse("invalid_timestamp", "reviewed_at is later than current_time.", "reviewed_at")
            if _parse_ts(req.submitted_at) > reviewed_dt:
                raise _Refuse(
                    "invalid_timestamp",
                    f"reviewed_at must be on or after the cited request submitted_at {req.submitted_at}.",
                    "reviewed_at",
                )
            if expiry is not None and expiry < self._local_date(reviewed_dt, project):
                raise _Refuse(
                    "invalid_date",
                    "expires_on cannot precede the local reviewed date.",
                    "expires_on",
                )

            payload = {
                "project_id": project.project_id,
                "site_id": site,
                "review_id": rev_id,
                "review_version": version,
                "supersedes_version": supersedes,
                "status": st,
                "request_id": req_id,
                "request_version": req_version,
                "roof_framing_result": framing,
                "max_allowed_dead_load_psf": max_load,
                "required_reinforcement": reinforcement,
                "conditions": conds,
                "reviewed_at": reviewed_raw,
                "engineer_license": license_text,
                "expires_on": expiry_text,
            }

            rows = self.config.structural_reviews
            key = _record_key(rev_id, version)
            existing = rows.get(key)
            if existing is not None:
                if self._wire_structural_review(existing) == payload:
                    raise _Refuse(
                        "duplicate_import",
                        f"{rev_id} v{version} has already been imported exactly; no write was made.",
                        "review_version",
                    )
                raise _Refuse(
                    "conflicting_version",
                    f"{rev_id} v{version} already exists with different content; import a higher review_version instead.",
                    "review_version",
                )
            max_v = self._max_version(rows, "review_id", "review_version", rev_id)
            if version != max_v + 1:
                raise _Refuse(
                    "version_out_of_order",
                    f"Expected review_version {max_v + 1} for {rev_id}; got {version}.",
                    "review_version",
                )
            if version == 1 and supersedes is not None:
                raise _Refuse("invalid_supersedes", f"Version 1 of {rev_id} must have supersedes_version null.", "supersedes_version")
            if version > 1 and supersedes != version - 1:
                raise _Refuse("invalid_supersedes", f"Version {version} of {rev_id} must have supersedes_version {version - 1}.", "supersedes_version")

            record = StructuralReview(**payload, imported_at=self._stamp())
            rows[key] = record
            ok, reason, _rev, _req = self._structural_gate(project)
            return {
                "record": self._wire_structural_review(record),
                "current": self._is_current(record, "structural_review"),
                "supports_permit": bool(ok),
                "reason": reason,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def save_permit_application_draft(
        self,
        project_id: str,
        application_id: str,
        application_version: int,
        supersedes_version: Optional[int],
        intended_status: RequestStatus,
        structural_review_id: Optional[str] = None,
        structural_review_version: Optional[int] = None,
        contact_email: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent building-permit-application version.

        For SUBMITTED the site, scope, sizes, module count, inverter and license are copied from
        the project; omitted citation, email and note fields keep their prior value. For WITHDRAWN
        the immediately prior sent version must exist and its content is copied. Sent versions are
        immutable and nothing is submitted to Clarke County Building here.

        Args:
            project_id: Business project key.
            application_id: Document identity; PA-2026-0091 for the opening draft.
            application_version: Version number to create or edit, starting at 1.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            intended_status: SUBMITTED or WITHDRAWN, written when the draft is exported.
            structural_review_id: Cited structural review identity, or omit to keep the prior value.
            structural_review_version: Cited structural review version, or omit to keep the prior value.
            contact_email: Permit contact email, or omit to keep the prior value.
            notes: Free-form note or null.

        Returns:
            record (the stored draft with status and submitted_at null), draft true, and the
            intended_status; export_permit_application validates evidence before sending it.
        """
        try:
            project = self._project(project_id)
            aid = _req_str(application_id, "application_id")
            version = _req_int(application_version, "application_version", 1)
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            intended = _req_enum(intended_status, "intended_status", ["SUBMITTED", "WITHDRAWN"])
            sref_id = _opt_str(structural_review_id, "structural_review_id")
            sref_version = _opt_int(structural_review_version, "structural_review_version", 1)
            email = _opt_str(contact_email, "contact_email")
            note = _opt_str(notes, "notes")

            if (sref_id is None) != (sref_version is None):
                raise _Refuse(
                    "incomplete_citation",
                    "structural_review_id and structural_review_version must be supplied together.",
                    "structural_review_id" if sref_id is None else "structural_review_version",
                )
            if sref_id is not None and self.config.structural_reviews.get(_record_key(sref_id, sref_version)) is None:
                raise _Refuse(
                    "unknown_structural_review",
                    f"Structural review {sref_id} v{sref_version} is not stored; import it with import_structural_review before citing it.",
                    "structural_review_id",
                )

            rows = self.config.permit_applications
            existing = self._claim_version_slot(rows, "application_id", "application_version", aid, version, supersedes)

            if intended == "WITHDRAWN":
                prior = rows.get(_record_key(aid, version - 1)) if version > 1 else None
                if prior is None:
                    raise _Refuse(
                        "missing_predecessor",
                        f"A WITHDRAWN version of {aid} must follow a sent version; version {version - 1} is not stored.",
                        "supersedes_version",
                    )
                if prior.status != "SUBMITTED":
                    raise _Refuse(
                        "not_withdrawable",
                        f"Version {version - 1} of {aid} has status {prior.status}; only a SUBMITTED version can be withdrawn.",
                        "supersedes_version",
                    )
                mismatches = []
                if sref_id is not None and sref_id != prior.structural_review_id:
                    mismatches.append("structural_review_id")
                if sref_version is not None and sref_version != prior.structural_review_version:
                    mismatches.append("structural_review_version")
                if email is not None and email != prior.contact_email:
                    mismatches.append("contact_email")
                if note is not None and note != prior.notes:
                    mismatches.append("notes")
                if mismatches:
                    raise _Refuse(
                        "content_mismatch",
                        f"A WITHDRAWN version copies version {version - 1}; these supplied fields differ: {', '.join(mismatches)}.",
                        mismatches[0],
                    )
                record = PermitApplication(
                    project_id=project.project_id,
                    application_id=aid,
                    application_version=version,
                    supersedes_version=supersedes,
                    status=None,
                    site_id=prior.site_id,
                    scope=prior.scope,
                    system_size_kw_dc=prior.system_size_kw_dc,
                    system_size_kw_ac=prior.system_size_kw_ac,
                    module_count=prior.module_count,
                    inverter_model=prior.inverter_model,
                    structural_review_id=prior.structural_review_id,
                    structural_review_version=prior.structural_review_version,
                    electrical_contractor_license=prior.electrical_contractor_license,
                    submitted_at=None,
                    contact_email=prior.contact_email,
                    notes=prior.notes,
                    draft=True,
                    intended_status="WITHDRAWN",
                )
            else:
                base = existing
                if base is None and version > 1:
                    base = rows.get(_record_key(aid, version - 1))
                record = PermitApplication(
                    project_id=project.project_id,
                    application_id=aid,
                    application_version=version,
                    supersedes_version=supersedes,
                    status=None,
                    site_id=project.site_id,
                    scope=project.scope,
                    system_size_kw_dc=project.system_size_kw_dc,
                    system_size_kw_ac=project.system_size_kw_ac,
                    module_count=project.module_count,
                    inverter_model=project.inverter_model,
                    structural_review_id=sref_id if sref_id is not None else (base.structural_review_id if base else None),
                    structural_review_version=sref_version if sref_version is not None else (base.structural_review_version if base else None),
                    electrical_contractor_license=project.electrical_contractor_license,
                    submitted_at=None,
                    contact_email=email if email is not None else (base.contact_email if base else None),
                    notes=note if note is not None else (base.notes if base else None),
                    draft=True,
                    intended_status="SUBMITTED",
                )

            rows[_record_key(aid, version)] = record
            return {
                "record": self._wire_permit_application(record),
                "draft": True,
                "intended_status": record.intended_status,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def export_permit_application(self, project_id: str, application_id: str, application_version: int) -> dict:
        """Send a stored permit-application draft to Clarke County Building.

        A SUBMITTED export requires a complete project electrical design, a permit contact email,
        a structural citation equal to the current ACCEPTED review of the current request version
        (unexpired, assessed maximum dead load at least the unrounded design dead load), and draft
        site, scope, sizes, module count, inverter and license equal to the project. A WITHDRAWN
        export needs no gate but must follow a live submitted version. No permit is created.

        Args:
            project_id: Business project key.
            application_id: Draft document identity.
            application_version: Draft version to send.

        Returns:
            The flat wire object (identity, version, status, site, scope, sizes, module count,
            inverter, structural citation, license, submitted_at, contact_email, notes) exactly as
            transmitted to the building department.
        """
        try:
            project = self._project(project_id)
            aid = _req_str(application_id, "application_id")
            version = _req_int(application_version, "application_version", 1)
            rows = self.config.permit_applications
            key = _record_key(aid, version)
            record = rows.get(key)
            if record is None:
                raise _Refuse("not_found", f"No permit application {aid} v{version}.", "application_version")
            if not record.draft:
                raise _Refuse("immutable_record", f"{aid} v{version} is already sent and immutable.", "application_version")
            if record.project_id != project.project_id:
                raise _Refuse("project_mismatch", f"{aid} v{version} belongs to another project.", "application_id")

            if record.intended_status == "SUBMITTED":
                missing = [
                    name
                    for name in (
                        "system_size_kw_dc",
                        "system_size_kw_ac",
                        "inverter_model",
                        "electrical_contractor_license",
                    )
                    if getattr(project, name) is None
                ]
                if missing:
                    raise _Refuse(
                        "incomplete_project",
                        f"Complete the project design before submitting a permit application; missing {', '.join(missing)}.",
                        missing[0],
                    )
                if record.contact_email is None:
                    raise _Refuse(
                        "incomplete_application",
                        "contact_email is required to submit a permit application.",
                        "contact_email",
                    )
                if record.structural_review_id is None or record.structural_review_version is None:
                    raise _Refuse(
                        "incomplete_application",
                        "The application must cite the structural review it relies on.",
                        "structural_review_id",
                    )
                ok, reason, rev, _req = self._structural_gate(project)
                if not ok:
                    raise _Refuse(
                        "structural_evidence_missing",
                        f"A permit application cannot be exported now: {reason}.",
                        "structural_review_id",
                    )
                if record.structural_review_id != rev.review_id or record.structural_review_version != rev.review_version:
                    raise _Refuse(
                        "stale_structural_reference",
                        f"The draft cites {record.structural_review_id} v{record.structural_review_version} but the current accepted structural review is {rev.review_id} v{rev.review_version}.",
                        "structural_review_id",
                    )
                stale = None
                if record.site_id != project.site_id:
                    stale = "site_id"
                elif record.scope != project.scope:
                    stale = "scope"
                elif not _num_eq(record.system_size_kw_dc, project.system_size_kw_dc):
                    stale = "system_size_kw_dc"
                elif not _num_eq(record.system_size_kw_ac, project.system_size_kw_ac):
                    stale = "system_size_kw_ac"
                elif record.module_count != project.module_count:
                    stale = "module_count"
                elif record.inverter_model != project.inverter_model:
                    stale = "inverter_model"
                elif record.electrical_contractor_license != project.electrical_contractor_license:
                    stale = "electrical_contractor_license"
                if stale is not None:
                    raise _Refuse(
                        "design_snapshot_stale",
                        f"The draft no longer matches the current project design ({stale}); update {aid} v{version} with save_permit_application_draft before exporting.",
                        stale,
                    )
            else:
                prior = rows.get(_record_key(aid, version - 1)) if version > 1 else None
                if prior is None or prior.draft or prior.status != "SUBMITTED":
                    raise _Refuse(
                        "missing_predecessor",
                        f"A WITHDRAWN version of {aid} must follow a live SUBMITTED version; version {version - 1} does not qualify.",
                        "supersedes_version",
                    )

            sent = record.model_copy(
                update={
                    "status": record.intended_status,
                    "submitted_at": self._stamp(),
                    "draft": False,
                }
            )
            rows[key] = sent
            return self._wire_permit_application(sent)
        except _Refuse as exc:
            return exc.payload

    @tool
    def import_permit_decision(
        self,
        project_id: str,
        application_id: str,
        application_version: int,
        permit_id: str,
        permit_version: int,
        supersedes_version: Optional[int],
        status: PermitStatus,
        site_id: str,
        scope: ScopeType,
        approved_system_size_kw_dc: Optional[float],
        approved_system_size_kw_ac: Optional[float],
        conditions: Optional[str],
        issued_at: str,
        expires_on: Optional[str],
    ) -> dict:
        """Store one versioned permit decision received from Clarke County Building.

        The cited application version must exist and be SUBMITTED, the decision site and scope must
        equal the project and the cited application, issued_at must fall between that application's
        submitted_at and current_time, and expires_on cannot precede the issued local date.
        Approved sizes are null for DENIED, WITHDRAWN and EXPIRED decisions.
        An identical repeat is refused without writing and a stored version is never overwritten.

        Args:
            project_id: Business project key.
            application_id: Cited permit application identity.
            application_version: Cited permit application version.
            permit_id: Permit document identity.
            permit_version: Integer permit version starting at 1.
            supersedes_version: Null on version 1, otherwise permit_version minus 1.
            status: APPROVED, APPROVED_WITH_CONDITIONS, DENIED, WITHDRAWN or EXPIRED.
            site_id: Site key; must equal the project site.
            scope: Approved scope.
            approved_system_size_kw_dc: Decimal kW DC, null when denied, withdrawn or expired.
            approved_system_size_kw_ac: Decimal kW AC, null when denied, withdrawn or expired.
            conditions: Binding conditions text or null.
            issued_at: ISO 8601 UTC issuance timestamp.
            expires_on: YYYY-MM-DD authority-set expiry or null.

        Returns:
            record (the stored wire version), current, authorizes_construction and reason;
            authorizes_construction is true only for an unexpired approval citing the current
            application version.
        """
        try:
            project = self._project(project_id)
            aid = _req_str(application_id, "application_id")
            app_version = _req_int(application_version, "application_version", 1)
            pid = _req_str(permit_id, "permit_id")
            version = _req_int(permit_version, "permit_version", 1)
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            st = _req_enum(status, "status", ["APPROVED", "APPROVED_WITH_CONDITIONS", "DENIED", "WITHDRAWN", "EXPIRED"])
            site = _req_str(site_id, "site_id")
            scope_value = _req_enum(scope, "scope", ["ROOFTOP_SOLAR_PV", "ROOFTOP_SOLAR_PV_WITH_STORAGE"])
            dc = _opt_num(approved_system_size_kw_dc, "approved_system_size_kw_dc", positive=True)
            ac = _opt_num(approved_system_size_kw_ac, "approved_system_size_kw_ac", positive=True)
            conds = _opt_str(conditions, "conditions")
            issued_dt, issued_raw = _req_ts(issued_at, "issued_at")
            expiry = _opt_date(expires_on, "expires_on")
            expiry_text = expiry.isoformat() if expiry else None

            if site != project.site_id:
                raise _Refuse("site_mismatch", f"site_id must be {project.site_id} for this project.", "site_id")
            if scope_value != project.scope:
                raise _Refuse(
                    "scope_mismatch",
                    f"scope must be {project.scope} for this project; got {scope_value}.",
                    "scope",
                )
            if st in ("DENIED", "WITHDRAWN", "EXPIRED"):
                if dc is not None or ac is not None:
                    raise _Refuse(
                        "invalid_payload",
                        f"approved_system_size_kw_dc and approved_system_size_kw_ac must be null when the permit is {st}.",
                        "approved_system_size_kw_dc",
                    )
            else:
                if dc is None or ac is None:
                    raise _Refuse(
                        "invalid_payload",
                        f"approved_system_size_kw_dc and approved_system_size_kw_ac are required when the permit is {st}.",
                        "approved_system_size_kw_dc",
                    )

            app = self.config.permit_applications.get(_record_key(aid, app_version))
            if app is None:
                raise _Refuse(
                    "unknown_application",
                    f"Permit application {aid} v{app_version} is not stored; the decision must cite an application sent to Clarke County Building.",
                    "application_id",
                )
            if app.status != "SUBMITTED":
                raise _Refuse(
                    "application_not_submitted",
                    f"Permit application {aid} v{app_version} has status {app.status}; only a SUBMITTED application can be decided.",
                    "application_id",
                )
            if app.site_id != site:
                raise _Refuse(
                    "site_mismatch",
                    f"The decision site must match the cited application site {app.site_id}.",
                    "site_id",
                )
            if app.scope != scope_value:
                raise _Refuse(
                    "scope_mismatch",
                    f"The decision scope must match the cited application scope {app.scope}.",
                    "scope",
                )
            now = self._now()
            if issued_dt > now:
                raise _Refuse("invalid_timestamp", "issued_at is later than current_time.", "issued_at")
            if _parse_ts(app.submitted_at) > issued_dt:
                raise _Refuse(
                    "invalid_timestamp",
                    f"issued_at must be on or after the cited application submitted_at {app.submitted_at}.",
                    "issued_at",
                )
            if expiry is not None and expiry < self._local_date(issued_dt, project):
                raise _Refuse("invalid_date", "expires_on cannot precede the local issued date.", "expires_on")

            payload = {
                "project_id": project.project_id,
                "application_id": aid,
                "application_version": app_version,
                "permit_id": pid,
                "permit_version": version,
                "supersedes_version": supersedes,
                "status": st,
                "site_id": site,
                "scope": scope_value,
                "approved_system_size_kw_dc": dc,
                "approved_system_size_kw_ac": ac,
                "conditions": conds,
                "issued_at": issued_raw,
                "expires_on": expiry_text,
            }

            rows = self.config.permit_decisions
            key = _record_key(pid, version)
            existing = rows.get(key)
            if existing is not None:
                if self._wire_permit_decision(existing) == payload:
                    raise _Refuse(
                        "duplicate_import",
                        f"{pid} v{version} has already been imported exactly; no write was made.",
                        "permit_version",
                    )
                raise _Refuse(
                    "conflicting_version",
                    f"{pid} v{version} already exists with different content; import a higher permit_version instead.",
                    "permit_version",
                )
            max_v = self._max_version(rows, "permit_id", "permit_version", pid)
            if version != max_v + 1:
                raise _Refuse("version_out_of_order", f"Expected permit_version {max_v + 1} for {pid}; got {version}.", "permit_version")
            if version == 1 and supersedes is not None:
                raise _Refuse("invalid_supersedes", f"Version 1 of {pid} must have supersedes_version null.", "supersedes_version")
            if version > 1 and supersedes != version - 1:
                raise _Refuse("invalid_supersedes", f"Version {version} of {pid} must have supersedes_version {version - 1}.", "supersedes_version")

            record = PermitDecision(**payload, imported_at=self._stamp())
            rows[key] = record
            ok, reason, _pdec, _papp = self._permit_gate(project)
            return {
                "record": self._wire_permit_decision(record),
                "current": self._is_current(record, "permit_decision"),
                "authorizes_construction": bool(ok),
                "reason": reason,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def save_inspection_request_draft(
        self,
        project_id: str,
        request_id: str,
        request_version: int,
        supersedes_version: Optional[int],
        intended_status: RequestStatus,
        permit_id: Optional[str] = None,
        permit_version: Optional[int] = None,
        inspection_type: Optional[InspectionType] = None,
        requested_date: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent electrical-inspection-request version.

        For SUBMITTED the site, inverter and installer license are copied from the project and
        system_size_kw_ac comes from the latest COMPLETED installation (otherwise the project);
        omitted permit, type, date and note fields keep their prior value. For WITHDRAWN the prior
        sent version must exist and its content is copied. No inspection is performed locally.

        Args:
            project_id: Business project key.
            request_id: Document identity.
            request_version: Version number to create or edit, starting at 1.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            intended_status: SUBMITTED or WITHDRAWN, written when the draft is exported.
            permit_id: Cited permit identity, or omit to keep the prior value.
            permit_version: Cited permit version, or omit to keep the prior value.
            inspection_type: ROUGH_IN, FINAL_ELECTRICAL, RECOMBINER or STORAGE.
            requested_date: YYYY-MM-DD requested local inspection date or null.
            notes: Free-form note or null.

        Returns:
            record (the stored draft with status and submitted_at null), draft true, and the
            intended_status; export_inspection_request validates permit evidence before sending it.
        """
        try:
            project = self._project(project_id)
            rid = _req_str(request_id, "request_id")
            version = _req_int(request_version, "request_version", 1)
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            intended = _req_enum(intended_status, "intended_status", ["SUBMITTED", "WITHDRAWN"])
            permit_ref = _opt_str(permit_id, "permit_id")
            permit_ver = _opt_int(permit_version, "permit_version", 1)
            itype = _req_enum(inspection_type, "inspection_type", ["ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"], nullable=True)
            req_date = _opt_date(requested_date, "requested_date")
            req_date_text = req_date.isoformat() if req_date else None
            note = _opt_str(notes, "notes")

            if (permit_ref is None) != (permit_ver is None):
                raise _Refuse(
                    "incomplete_citation",
                    "permit_id and permit_version must be supplied together.",
                    "permit_id" if permit_ref is None else "permit_version",
                )
            if permit_ref is not None and self.config.permit_decisions.get(_record_key(permit_ref, permit_ver)) is None:
                raise _Refuse(
                    "unknown_permit",
                    f"Permit decision {permit_ref} v{permit_ver} is not stored; import it with import_permit_decision before citing it.",
                    "permit_id",
                )

            rows = self.config.inspection_requests
            existing = self._claim_version_slot(rows, "request_id", "request_version", rid, version, supersedes)

            if intended == "WITHDRAWN":
                prior = rows.get(_record_key(rid, version - 1)) if version > 1 else None
                if prior is None:
                    raise _Refuse(
                        "missing_predecessor",
                        f"A WITHDRAWN version of {rid} must follow a sent version; version {version - 1} is not stored.",
                        "supersedes_version",
                    )
                if prior.status != "SUBMITTED":
                    raise _Refuse(
                        "not_withdrawable",
                        f"Version {version - 1} of {rid} has status {prior.status}; only a SUBMITTED version can be withdrawn.",
                        "supersedes_version",
                    )
                mismatches = []
                if permit_ref is not None and permit_ref != prior.permit_id:
                    mismatches.append("permit_id")
                if permit_ver is not None and permit_ver != prior.permit_version:
                    mismatches.append("permit_version")
                if itype is not None and itype != prior.inspection_type:
                    mismatches.append("inspection_type")
                if req_date_text is not None and req_date_text != prior.requested_date:
                    mismatches.append("requested_date")
                if note is not None and note != prior.notes:
                    mismatches.append("notes")
                if mismatches:
                    raise _Refuse(
                        "content_mismatch",
                        f"A WITHDRAWN version copies version {version - 1}; these supplied fields differ: {', '.join(mismatches)}.",
                        mismatches[0],
                    )
                record = InspectionRequest(
                    project_id=project.project_id,
                    request_id=rid,
                    request_version=version,
                    supersedes_version=supersedes,
                    status=None,
                    site_id=prior.site_id,
                    permit_id=prior.permit_id,
                    permit_version=prior.permit_version,
                    inspection_type=prior.inspection_type,
                    requested_date=prior.requested_date,
                    system_size_kw_ac=prior.system_size_kw_ac,
                    inverter_model=prior.inverter_model,
                    installer_license=prior.installer_license,
                    submitted_at=None,
                    notes=prior.notes,
                    draft=True,
                    intended_status="WITHDRAWN",
                )
            else:
                base = existing
                if base is None and version > 1:
                    base = rows.get(_record_key(rid, version - 1))
                inst = self._latest_installation(project.project_id)
                ac_size = project.system_size_kw_ac
                if inst is not None and inst.status == "COMPLETED":
                    ac_size = inst.installed_system_size_kw_ac
                record = InspectionRequest(
                    project_id=project.project_id,
                    request_id=rid,
                    request_version=version,
                    supersedes_version=supersedes,
                    status=None,
                    site_id=project.site_id,
                    permit_id=permit_ref if permit_ref is not None else (base.permit_id if base else None),
                    permit_version=permit_ver if permit_ver is not None else (base.permit_version if base else None),
                    inspection_type=itype if itype is not None else (base.inspection_type if base else None),
                    requested_date=req_date_text if req_date_text is not None else (base.requested_date if base else None),
                    system_size_kw_ac=ac_size,
                    inverter_model=project.inverter_model,
                    installer_license=project.electrical_contractor_license,
                    submitted_at=None,
                    notes=note if note is not None else (base.notes if base else None),
                    draft=True,
                    intended_status="SUBMITTED",
                )

            rows[_record_key(rid, version)] = record
            return {
                "record": self._wire_inspection_request(record),
                "draft": True,
                "intended_status": record.intended_status,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def export_inspection_request(self, project_id: str, request_id: str, request_version: int) -> dict:
        """Send a stored inspection-request draft to Piedmont Electrical Inspection.

        A SUBMITTED export requires a cited permit equal to the current APPROVED or
        APPROVED_WITH_CONDITIONS decision for the current application and still unexpired. A
        FINAL_ELECTRICAL request also requires a COMPLETED installation whose AC size is written
        into the wire. requested_date, when given, must be today or later and no later than the
        permit expiry. A WITHDRAWN export follows a live submitted version. No inspection occurs.

        Args:
            project_id: Business project key.
            request_id: Draft document identity.
            request_version: Draft version to send.

        Returns:
            The flat wire object (identity, version, status, site, permit citation, inspection
            type, requested date, AC size, inverter, installer license, submitted_at, notes) as
            transmitted to the inspection agency.
        """
        try:
            project = self._project(project_id)
            rid = _req_str(request_id, "request_id")
            version = _req_int(request_version, "request_version", 1)
            rows = self.config.inspection_requests
            key = _record_key(rid, version)
            record = rows.get(key)
            if record is None:
                raise _Refuse("not_found", f"No inspection request {rid} v{version}.", "request_version")
            if not record.draft:
                raise _Refuse("immutable_record", f"{rid} v{version} is already sent and immutable.", "request_version")
            if record.project_id != project.project_id:
                raise _Refuse("project_mismatch", f"{rid} v{version} belongs to another project.", "request_id")

            updates = {"status": record.intended_status, "submitted_at": self._stamp(), "draft": False}

            if record.intended_status == "SUBMITTED":
                if record.permit_id is None or record.permit_version is None:
                    raise _Refuse(
                        "incomplete_request",
                        "The inspection request must cite the permit it relies on.",
                        "permit_id",
                    )
                if record.inspection_type is None:
                    raise _Refuse(
                        "incomplete_request",
                        "inspection_type is required to submit an inspection request.",
                        "inspection_type",
                    )
                ok, reason, dec, _app = self._permit_gate(project)
                if not ok:
                    raise _Refuse(
                        "permit_evidence_missing",
                        f"An inspection request cannot be exported now: {reason}.",
                        "permit_id",
                    )
                if record.permit_id != dec.permit_id or record.permit_version != dec.permit_version:
                    raise _Refuse(
                        "stale_permit_reference",
                        f"The draft cites {record.permit_id} v{record.permit_version} but the current permit is {dec.permit_id} v{dec.permit_version}.",
                        "permit_id",
                    )
                if record.inspection_type == "FINAL_ELECTRICAL":
                    inst = self._latest_installation(project.project_id)
                    if inst is None or inst.status != "COMPLETED":
                        raise _Refuse(
                            "installation_incomplete",
                            "A FINAL_ELECTRICAL inspection can only be requested after the installation is recorded as COMPLETED.",
                            "inspection_type",
                        )
                    updates["system_size_kw_ac"] = inst.installed_system_size_kw_ac
                if record.requested_date is not None:
                    req_date = _parse_date(record.requested_date)
                    if req_date < self._today(project):
                        raise _Refuse(
                            "invalid_date",
                            f"requested_date {record.requested_date} is before the current local date.",
                            "requested_date",
                        )
                    if dec.expires_on is not None and req_date > _parse_date(dec.expires_on):
                        raise _Refuse(
                            "invalid_date",
                            f"requested_date must not be later than the permit expiry {dec.expires_on}.",
                            "requested_date",
                        )
            else:
                prior = rows.get(_record_key(rid, version - 1)) if version > 1 else None
                if prior is None or prior.draft or prior.status != "SUBMITTED":
                    raise _Refuse(
                        "missing_predecessor",
                        f"A WITHDRAWN version of {rid} must follow a live SUBMITTED version; version {version - 1} does not qualify.",
                        "supersedes_version",
                    )

            sent = record.model_copy(update=updates)
            rows[key] = sent
            return self._wire_inspection_request(sent)
        except _Refuse as exc:
            return exc.payload

    @tool
    def import_inspection_report(
        self,
        project_id: str,
        site_id: str,
        inspection_id: str,
        report_version: int,
        supersedes_version: Optional[int],
        status: InspectionReportStatus,
        request_id: str,
        request_version: int,
        permit_id: str,
        permit_version: int,
        inspection_type: InspectionType,
        inspected_at: str,
        findings: Optional[str],
        inspector_license: str,
        valid_through: Optional[str],
    ) -> dict:
        """Store one versioned inspection report received from Piedmont Electrical Inspection.

        The cited request version must exist and be SUBMITTED with the same inspection type and the
        cited permit version must be stored; inspected_at must fall between those events and
        current_time, and valid_through cannot precede the inspected local date. An identical
        repeat is refused without writing and a stored version is never overwritten.

        Args:
            project_id: Business project key.
            site_id: Site key; must equal the project site.
            inspection_id: Inspection report identity.
            report_version: Integer report version starting at 1.
            supersedes_version: Null on version 1, otherwise report_version minus 1.
            status: PASS, FAIL or VOID.
            request_id: Cited inspection request identity.
            request_version: Cited inspection request version.
            permit_id: Cited permit identity.
            permit_version: Cited permit version.
            inspection_type: ROUGH_IN, FINAL_ELECTRICAL, RECOMBINER or STORAGE.
            inspected_at: ISO 8601 UTC inspection timestamp.
            findings: Deficiency or inspection findings text, or null.
            inspector_license: Inspector license identifier.
            valid_through: YYYY-MM-DD validity or null.

        Returns:
            record (the stored wire version), current, authorizes_close_out and reason;
            authorizes_close_out is true only for a PASS FINAL_ELECTRICAL report that cites the
            current request and current permit version and is still within valid_through.
        """
        try:
            project = self._project(project_id)
            site = _req_str(site_id, "site_id")
            if site != project.site_id:
                raise _Refuse("site_mismatch", f"site_id must be {project.site_id} for this project.", "site_id")
            iid = _req_str(inspection_id, "inspection_id")
            version = _req_int(report_version, "report_version", 1)
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            st = _req_enum(status, "status", ["PASS", "FAIL", "VOID"])
            req_id = _req_str(request_id, "request_id")
            req_version = _req_int(request_version, "request_version", 1)
            pid = _req_str(permit_id, "permit_id")
            permit_ver = _req_int(permit_version, "permit_version", 1)
            itype = _req_enum(inspection_type, "inspection_type", ["ROUGH_IN", "FINAL_ELECTRICAL", "RECOMBINER", "STORAGE"])
            inspected_dt, inspected_raw = _req_ts(inspected_at, "inspected_at")
            findings_text = _opt_str(findings, "findings")
            license_text = _req_str(inspector_license, "inspector_license")
            valid = _opt_date(valid_through, "valid_through")
            valid_text = valid.isoformat() if valid else None

            ireq = self.config.inspection_requests.get(_record_key(req_id, req_version))
            if ireq is None:
                raise _Refuse(
                    "unknown_request",
                    f"Inspection request {req_id} v{req_version} is not stored; the report must cite a request sent to the inspection agency.",
                    "request_id",
                )
            if ireq.status != "SUBMITTED":
                raise _Refuse(
                    "request_not_submitted",
                    f"Inspection request {req_id} v{req_version} has status {ireq.status}; only a SUBMITTED request can be inspected.",
                    "request_id",
                )
            if ireq.inspection_type != itype:
                raise _Refuse(
                    "inspection_type_mismatch",
                    f"The cited request is {ireq.inspection_type}; the report records {itype}.",
                    "inspection_type",
                )
            pdec = self.config.permit_decisions.get(_record_key(pid, permit_ver))
            if pdec is None:
                raise _Refuse(
                    "unknown_permit",
                    f"Permit {pid} v{permit_ver} is not stored; the report must cite a received permit version.",
                    "permit_id",
                )
            now = self._now()
            if inspected_dt > now:
                raise _Refuse("invalid_timestamp", "inspected_at is later than current_time.", "inspected_at")
            if _parse_ts(ireq.submitted_at) > inspected_dt:
                raise _Refuse(
                    "invalid_timestamp",
                    f"inspected_at must be on or after the cited request submitted_at {ireq.submitted_at}.",
                    "inspected_at",
                )
            if _parse_ts(pdec.issued_at) > inspected_dt:
                raise _Refuse(
                    "invalid_timestamp",
                    f"inspected_at must be on or after the cited permit issued_at {pdec.issued_at}.",
                    "inspected_at",
                )
            if valid is not None and valid < self._local_date(inspected_dt, project):
                raise _Refuse("invalid_date", "valid_through cannot precede the local inspected date.", "valid_through")

            payload = {
                "project_id": project.project_id,
                "site_id": site,
                "inspection_id": iid,
                "report_version": version,
                "supersedes_version": supersedes,
                "status": st,
                "request_id": req_id,
                "request_version": req_version,
                "permit_id": pid,
                "permit_version": permit_ver,
                "inspection_type": itype,
                "inspected_at": inspected_raw,
                "findings": findings_text,
                "inspector_license": license_text,
                "valid_through": valid_text,
            }

            rows = self.config.inspection_reports
            key = _record_key(iid, version)
            existing = rows.get(key)
            if existing is not None:
                if self._wire_inspection_report(existing) == payload:
                    raise _Refuse(
                        "duplicate_import",
                        f"{iid} v{version} has already been imported exactly; no write was made.",
                        "report_version",
                    )
                raise _Refuse(
                    "conflicting_version",
                    f"{iid} v{version} already exists with different content; import a higher report_version instead.",
                    "report_version",
                )
            max_v = self._max_version(rows, "inspection_id", "report_version", iid)
            if version != max_v + 1:
                raise _Refuse("version_out_of_order", f"Expected report_version {max_v + 1} for {iid}; got {version}.", "report_version")
            if version == 1 and supersedes is not None:
                raise _Refuse("invalid_supersedes", f"Version 1 of {iid} must have supersedes_version null.", "supersedes_version")
            if version > 1 and supersedes != version - 1:
                raise _Refuse("invalid_supersedes", f"Version {version} of {iid} must have supersedes_version {version - 1}.", "supersedes_version")

            record = InspectionReport(**payload, imported_at=self._stamp())
            rows[key] = record
            ok, reason, _rep, _ireq = self._report_gate(project)
            return {
                "record": self._wire_inspection_report(record),
                "current": self._is_current(record, "inspection_report"),
                "authorizes_close_out": bool(ok),
                "reason": reason,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def save_interconnection_application_draft(
        self,
        project_id: str,
        application_id: str,
        application_version: int,
        supersedes_version: Optional[int],
        intended_status: RequestStatus,
        permit_id: Optional[str] = None,
        permit_version: Optional[int] = None,
        inspection_id: Optional[str] = None,
        report_version: Optional[int] = None,
        notes: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent interconnection-application version.

        For SUBMITTED the site, utility, feeder, inverter and sizes come from the project or the
        latest COMPLETED installation; omitted permit, inspection and note fields keep their prior
        value. For WITHDRAWN the prior sent version must exist and its content is copied. Nothing is
        sent to North Georgia Electric here and no permission to operate is created.

        Args:
            project_id: Business project key.
            application_id: Document identity.
            application_version: Version number to create or edit, starting at 1.
            supersedes_version: Null for version 1, otherwise the immediately prior version.
            intended_status: SUBMITTED or WITHDRAWN, written when the draft is exported.
            permit_id: Cited permit identity, or omit to keep the prior value.
            permit_version: Cited permit version, or omit to keep the prior value.
            inspection_id: Cited inspection report identity, or omit to keep the prior value.
            report_version: Cited inspection report version, or omit to keep the prior value.
            notes: Free-form note or null.

        Returns:
            record (the stored draft with status and submitted_at null), draft true, and the
            intended_status; export_interconnection_application validates permit and PASS evidence
            before sending it.
        """
        try:
            project = self._project(project_id)
            aid = _req_str(application_id, "application_id")
            version = _req_int(application_version, "application_version", 1)
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            intended = _req_enum(intended_status, "intended_status", ["SUBMITTED", "WITHDRAWN"])
            permit_ref = _opt_str(permit_id, "permit_id")
            permit_ver = _opt_int(permit_version, "permit_version", 1)
            insp_ref = _opt_str(inspection_id, "inspection_id")
            report_ver = _opt_int(report_version, "report_version", 1)
            note = _opt_str(notes, "notes")

            if (permit_ref is None) != (permit_ver is None):
                raise _Refuse(
                    "incomplete_citation",
                    "permit_id and permit_version must be supplied together.",
                    "permit_id" if permit_ref is None else "permit_version",
                )
            if permit_ref is not None and self.config.permit_decisions.get(_record_key(permit_ref, permit_ver)) is None:
                raise _Refuse(
                    "unknown_permit",
                    f"Permit decision {permit_ref} v{permit_ver} is not stored; import it with import_permit_decision before citing it.",
                    "permit_id",
                )
            if (insp_ref is None) != (report_ver is None):
                raise _Refuse(
                    "incomplete_citation",
                    "inspection_id and report_version must be supplied together.",
                    "inspection_id" if insp_ref is None else "report_version",
                )
            if insp_ref is not None and self.config.inspection_reports.get(_record_key(insp_ref, report_ver)) is None:
                raise _Refuse(
                    "unknown_inspection_report",
                    f"Inspection report {insp_ref} v{report_ver} is not stored; import it with import_inspection_report before citing it.",
                    "inspection_id",
                )

            rows = self.config.interconnection_applications
            existing = self._claim_version_slot(rows, "application_id", "application_version", aid, version, supersedes)

            if intended == "WITHDRAWN":
                prior = rows.get(_record_key(aid, version - 1)) if version > 1 else None
                if prior is None:
                    raise _Refuse(
                        "missing_predecessor",
                        f"A WITHDRAWN version of {aid} must follow a sent version; version {version - 1} is not stored.",
                        "supersedes_version",
                    )
                if prior.status != "SUBMITTED":
                    raise _Refuse(
                        "not_withdrawable",
                        f"Version {version - 1} of {aid} has status {prior.status}; only a SUBMITTED version can be withdrawn.",
                        "supersedes_version",
                    )
                mismatches = []
                if permit_ref is not None and permit_ref != prior.permit_id:
                    mismatches.append("permit_id")
                if permit_ver is not None and permit_ver != prior.permit_version:
                    mismatches.append("permit_version")
                if insp_ref is not None and insp_ref != prior.inspection_id:
                    mismatches.append("inspection_id")
                if report_ver is not None and report_ver != prior.report_version:
                    mismatches.append("report_version")
                if note is not None and note != prior.notes:
                    mismatches.append("notes")
                if mismatches:
                    raise _Refuse(
                        "content_mismatch",
                        f"A WITHDRAWN version copies version {version - 1}; these supplied fields differ: {', '.join(mismatches)}.",
                        mismatches[0],
                    )
                record = InterconnectionApplication(
                    project_id=project.project_id,
                    application_id=aid,
                    application_version=version,
                    supersedes_version=supersedes,
                    status=None,
                    site_id=prior.site_id,
                    utility_id=prior.utility_id,
                    feeder_id=prior.feeder_id,
                    permit_id=prior.permit_id,
                    permit_version=prior.permit_version,
                    inspection_id=prior.inspection_id,
                    report_version=prior.report_version,
                    system_size_kw_dc=prior.system_size_kw_dc,
                    system_size_kw_ac=prior.system_size_kw_ac,
                    inverter_model=prior.inverter_model,
                    submitted_at=None,
                    notes=prior.notes,
                    draft=True,
                    intended_status="WITHDRAWN",
                )
            else:
                base = existing
                if base is None and version > 1:
                    base = rows.get(_record_key(aid, version - 1))
                inst = self._latest_installation(project.project_id)
                dc_size = project.system_size_kw_dc
                ac_size = project.system_size_kw_ac
                if inst is not None and inst.status == "COMPLETED":
                    dc_size = inst.installed_system_size_kw_dc
                    ac_size = inst.installed_system_size_kw_ac
                record = InterconnectionApplication(
                    project_id=project.project_id,
                    application_id=aid,
                    application_version=version,
                    supersedes_version=supersedes,
                    status=None,
                    site_id=project.site_id,
                    utility_id=project.utility_id,
                    feeder_id=project.feeder_id,
                    permit_id=permit_ref if permit_ref is not None else (base.permit_id if base else None),
                    permit_version=permit_ver if permit_ver is not None else (base.permit_version if base else None),
                    inspection_id=insp_ref if insp_ref is not None else (base.inspection_id if base else None),
                    report_version=report_ver if report_ver is not None else (base.report_version if base else None),
                    system_size_kw_dc=dc_size,
                    system_size_kw_ac=ac_size,
                    inverter_model=project.inverter_model,
                    submitted_at=None,
                    notes=note if note is not None else (base.notes if base else None),
                    draft=True,
                    intended_status="SUBMITTED",
                )

            rows[_record_key(aid, version)] = record
            return {
                "record": self._wire_interconnection_application(record),
                "draft": True,
                "intended_status": record.intended_status,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def export_interconnection_application(self, project_id: str, application_id: str, application_version: int) -> dict:
        """Send a stored interconnection-application draft to North Georgia Electric.

        A SUBMITTED export requires a COMPLETED installation, a current APPROVED or
        APPROVED_WITH_CONDITIONS permit, and a current PASS FINAL_ELECTRICAL report citing that same
        permit version and still within valid_through; the draft citations must equal those current
        records, utility and feeder must match the project, and installed sizes may not exceed the
        approved permit or project sizes. A WITHDRAWN export follows a live submitted version. No
        permission to operate is created.

        Args:
            project_id: Business project key.
            application_id: Draft document identity.
            application_version: Draft version to send.

        Returns:
            The flat wire object (identity, version, status, site, utility, feeder, permit and
            inspection citations, DC/AC sizes, inverter, submitted_at, notes) as transmitted to the
            utility.
        """
        try:
            project = self._project(project_id)
            aid = _req_str(application_id, "application_id")
            version = _req_int(application_version, "application_version", 1)
            rows = self.config.interconnection_applications
            key = _record_key(aid, version)
            record = rows.get(key)
            if record is None:
                raise _Refuse("not_found", f"No interconnection application {aid} v{version}.", "application_version")
            if not record.draft:
                raise _Refuse("immutable_record", f"{aid} v{version} is already sent and immutable.", "application_version")
            if record.project_id != project.project_id:
                raise _Refuse("project_mismatch", f"{aid} v{version} belongs to another project.", "application_id")

            updates = {"status": record.intended_status, "submitted_at": self._stamp(), "draft": False}

            if record.intended_status == "SUBMITTED":
                inst = self._latest_installation(project.project_id)
                if inst is None or inst.status != "COMPLETED":
                    raise _Refuse(
                        "installation_incomplete",
                        "An interconnection application can only be exported after the installation is recorded as COMPLETED.",
                        "application_version",
                    )
                p_ok, p_reason, dec, _app = self._permit_gate(project)
                if not p_ok:
                    raise _Refuse(
                        "permit_evidence_missing",
                        f"An interconnection application cannot be exported now: {p_reason}.",
                        "permit_id",
                    )
                r_ok, r_reason, rep, _ireq = self._report_gate(project)
                if not r_ok:
                    raise _Refuse(
                        "inspection_evidence_missing",
                        f"An interconnection application cannot be exported now: {r_reason}.",
                        "inspection_id",
                    )
                if record.permit_id != dec.permit_id or record.permit_version != dec.permit_version:
                    raise _Refuse(
                        "stale_permit_reference",
                        f"The draft cites {record.permit_id} v{record.permit_version} but the current permit is {dec.permit_id} v{dec.permit_version}.",
                        "permit_id",
                    )
                if record.inspection_id != rep.inspection_id or record.report_version != rep.report_version:
                    raise _Refuse(
                        "stale_inspection_reference",
                        f"The draft cites {record.inspection_id} v{record.report_version} but the current PASS report is {rep.inspection_id} v{rep.report_version}.",
                        "inspection_id",
                    )
                if record.utility_id != project.utility_id or record.feeder_id != project.feeder_id:
                    raise _Refuse(
                        "utility_mismatch",
                        f"The application must use utility {project.utility_id} on feeder {project.feeder_id}.",
                        "utility_id",
                    )
                if _dec(inst.installed_system_size_kw_dc) > _dec(dec.approved_system_size_kw_dc):
                    raise _Refuse(
                        "size_exceeds_approval",
                        f"Installed DC size {inst.installed_system_size_kw_dc} exceeds the approved {dec.approved_system_size_kw_dc} kW DC.",
                        "system_size_kw_dc",
                    )
                if _dec(inst.installed_system_size_kw_ac) > _dec(dec.approved_system_size_kw_ac):
                    raise _Refuse(
                        "size_exceeds_approval",
                        f"Installed AC size {inst.installed_system_size_kw_ac} exceeds the approved {dec.approved_system_size_kw_ac} kW AC.",
                        "system_size_kw_ac",
                    )
                if project.system_size_kw_dc is not None and _dec(inst.installed_system_size_kw_dc) > _dec(project.system_size_kw_dc):
                    raise _Refuse(
                        "size_exceeds_design",
                        f"Installed DC size {inst.installed_system_size_kw_dc} exceeds the project design {project.system_size_kw_dc} kW DC.",
                        "system_size_kw_dc",
                    )
                if project.system_size_kw_ac is not None and _dec(inst.installed_system_size_kw_ac) > _dec(project.system_size_kw_ac):
                    raise _Refuse(
                        "size_exceeds_design",
                        f"Installed AC size {inst.installed_system_size_kw_ac} exceeds the project design {project.system_size_kw_ac} kW AC.",
                        "system_size_kw_ac",
                    )
                updates["system_size_kw_dc"] = inst.installed_system_size_kw_dc
                updates["system_size_kw_ac"] = inst.installed_system_size_kw_ac
            else:
                prior = rows.get(_record_key(aid, version - 1)) if version > 1 else None
                if prior is None or prior.draft or prior.status != "SUBMITTED":
                    raise _Refuse(
                        "missing_predecessor",
                        f"A WITHDRAWN version of {aid} must follow a live SUBMITTED version; version {version - 1} does not qualify.",
                        "supersedes_version",
                    )

            sent = record.model_copy(update=updates)
            rows[key] = sent
            return self._wire_interconnection_application(sent)
        except _Refuse as exc:
            return exc.payload

    @tool
    def import_interconnection_decision(
        self,
        project_id: str,
        utility_id: str,
        application_id: str,
        application_version: int,
        decision_id: str,
        decision_version: int,
        supersedes_version: Optional[int],
        status: InterconnectionDecisionStatus,
        site_id: str,
        feeder_id: str,
        approved_system_size_kw_ac: Optional[float],
        conditions: Optional[str],
        granted_at: str,
        expires_on: Optional[str],
    ) -> dict:
        """Store one versioned interconnection decision received from North Georgia Electric.

        The cited application version must exist and be SUBMITTED, utility, feeder and site must
        match the project, granted_at must fall between that application's submitted_at and
        current_time, and expires_on cannot precede the granted local date.
        approved_system_size_kw_ac is null for DENIED and WITHDRAWN. An identical repeat is
        refused without writing and a stored version is never overwritten.

        Args:
            project_id: Business project key.
            utility_id: Utility key; must be NGE-ATH-01 for this project.
            application_id: Cited interconnection application identity.
            application_version: Cited interconnection application version.
            decision_id: Decision identity.
            decision_version: Integer decision version starting at 1.
            supersedes_version: Null on version 1, otherwise decision_version minus 1.
            status: APPROVED_TO_OPERATE, CONDITIONAL_APPROVAL, DENIED or WITHDRAWN.
            site_id: Site key; must equal the project site.
            feeder_id: Feeder key; must equal the project feeder.
            approved_system_size_kw_ac: Decimal kW AC, null when denied or withdrawn.
            conditions: Binding conditions text or null.
            granted_at: ISO 8601 UTC grant timestamp.
            expires_on: YYYY-MM-DD expiry or null.

        Returns:
            record (the stored wire version), current, authorizes_operation and reason;
            authorizes_operation is true only for an unexpired approval of the current application
            whose permit and PASS inspection citations are still the current upstream versions.
        """
        try:
            project = self._project(project_id)
            util = _req_str(utility_id, "utility_id")
            if util != project.utility_id:
                raise _Refuse("utility_mismatch", f"utility_id must be {project.utility_id} for this project.", "utility_id")
            aid = _req_str(application_id, "application_id")
            app_version = _req_int(application_version, "application_version", 1)
            did = _req_str(decision_id, "decision_id")
            version = _req_int(decision_version, "decision_version", 1)
            supersedes = _opt_int(supersedes_version, "supersedes_version", 1)
            st = _req_enum(status, "status", ["APPROVED_TO_OPERATE", "CONDITIONAL_APPROVAL", "DENIED", "WITHDRAWN"])
            site = _req_str(site_id, "site_id")
            if site != project.site_id:
                raise _Refuse("site_mismatch", f"site_id must be {project.site_id} for this project.", "site_id")
            feeder = _req_str(feeder_id, "feeder_id")
            if feeder != project.feeder_id:
                raise _Refuse("feeder_mismatch", f"feeder_id must be {project.feeder_id} for this project.", "feeder_id")
            ac = _opt_num(approved_system_size_kw_ac, "approved_system_size_kw_ac", positive=True)
            conds = _opt_str(conditions, "conditions")
            granted_dt, granted_raw = _req_ts(granted_at, "granted_at")
            expiry = _opt_date(expires_on, "expires_on")
            expiry_text = expiry.isoformat() if expiry else None

            if st in ("DENIED", "WITHDRAWN"):
                if ac is not None:
                    raise _Refuse(
                        "invalid_payload",
                        f"approved_system_size_kw_ac must be null when the decision is {st}.",
                        "approved_system_size_kw_ac",
                    )
            elif ac is None:
                raise _Refuse(
                    "invalid_payload",
                    f"approved_system_size_kw_ac is required when the decision is {st}.",
                    "approved_system_size_kw_ac",
                )

            app = self.config.interconnection_applications.get(_record_key(aid, app_version))
            if app is None:
                raise _Refuse(
                    "unknown_application",
                    f"Interconnection application {aid} v{app_version} is not stored; the decision must cite an application sent to the utility.",
                    "application_id",
                )
            if app.status != "SUBMITTED":
                raise _Refuse(
                    "application_not_submitted",
                    f"Interconnection application {aid} v{app_version} has status {app.status}; only a SUBMITTED application can be decided.",
                    "application_id",
                )
            now = self._now()
            if granted_dt > now:
                raise _Refuse("invalid_timestamp", "granted_at is later than current_time.", "granted_at")
            if _parse_ts(app.submitted_at) > granted_dt:
                raise _Refuse(
                    "invalid_timestamp",
                    f"granted_at must be on or after the cited application submitted_at {app.submitted_at}.",
                    "granted_at",
                )
            if expiry is not None and expiry < self._local_date(granted_dt, project):
                raise _Refuse("invalid_date", "expires_on cannot precede the local granted date.", "expires_on")

            payload = {
                "project_id": project.project_id,
                "utility_id": util,
                "application_id": aid,
                "application_version": app_version,
                "decision_id": did,
                "decision_version": version,
                "supersedes_version": supersedes,
                "status": st,
                "site_id": site,
                "feeder_id": feeder,
                "approved_system_size_kw_ac": ac,
                "conditions": conds,
                "granted_at": granted_raw,
                "expires_on": expiry_text,
            }

            rows = self.config.interconnection_decisions
            key = _record_key(did, version)
            existing = rows.get(key)
            if existing is not None:
                if self._wire_interconnection_decision(existing) == payload:
                    raise _Refuse(
                        "duplicate_import",
                        f"{did} v{version} has already been imported exactly; no write was made.",
                        "decision_version",
                    )
                raise _Refuse(
                    "conflicting_version",
                    f"{did} v{version} already exists with different content; import a higher decision_version instead.",
                    "decision_version",
                )
            max_v = self._max_version(rows, "decision_id", "decision_version", did)
            if version != max_v + 1:
                raise _Refuse("version_out_of_order", f"Expected decision_version {max_v + 1} for {did}; got {version}.", "decision_version")
            if version == 1 and supersedes is not None:
                raise _Refuse("invalid_supersedes", f"Version 1 of {did} must have supersedes_version null.", "supersedes_version")
            if version > 1 and supersedes != version - 1:
                raise _Refuse("invalid_supersedes", f"Version {version} of {did} must have supersedes_version {version - 1}.", "supersedes_version")

            record = InterconnectionDecision(**payload, imported_at=self._stamp())
            rows[key] = record
            ok, reason, _pto, _papp = self._pto_gate(project)
            return {
                "record": self._wire_interconnection_decision(record),
                "current": self._is_current(record, "interconnection_decision"),
                "authorizes_operation": bool(ok),
                "reason": reason,
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def discard_draft(
        self,
        project_id: str,
        record_type: Literal[
            "structural_review_request",
            "permit_application",
            "inspection_request",
            "interconnection_application",
        ],
        record_id: str,
        version: int,
    ) -> dict:
        """Delete an unsent outbound draft that is being replaced or abandoned.

        Only rows that are still unsent drafts are removed; sent versions and imported authority
        records are untouched.

        Args:
            project_id: Business project key.
            record_type: structural_review_request, permit_application, inspection_request or
                interconnection_application.
            record_id: Draft document identity.
            version: Draft version number.

        Returns:
            discarded true with record_type, record_id and version of the deleted draft.
        """
        try:
            project = self._project(project_id)
            rtype = _req_enum(
                record_type,
                "record_type",
                ["structural_review_request", "permit_application", "inspection_request", "interconnection_application"],
            )
            rid = _req_str(record_id, "record_id")
            ver = _req_int(version, "version", 1)
            coll, id_field, ver_field, _ts = _RECORD_SPECS[rtype]
            rows = getattr(self.config, coll)
            key = _record_key(rid, ver)
            record = rows.get(key)
            if record is None:
                raise _Refuse("not_found", f"No draft {rid} v{ver} of type {rtype}.", "record_id")
            if record.project_id != project.project_id:
                raise _Refuse("project_mismatch", f"{rid} v{ver} belongs to another project.", "record_id")
            if not record.draft:
                raise _Refuse(
                    "immutable_record",
                    f"{rid} v{ver} is a sent record and cannot be discarded; withdraw it with a new version instead.",
                    "version",
                )
            del rows[key]
            return {"discarded": True, "record_type": rtype, "record_id": rid, "version": ver}
        except _Refuse as exc:
            return exc.payload

    @tool
    def list_records(
        self,
        project_id: str,
        record_type: Optional[
            Literal[
                "structural_review_request",
                "structural_review",
                "permit_application",
                "permit_decision",
                "inspection_request",
                "inspection_report",
                "interconnection_application",
                "interconnection_decision",
                "installation",
            ]
        ] = None,
        current_only: bool = False,
    ) -> dict:
        """List stored document versions and installation records for the project.

        Read-only discovery. Every stored version is listed, including drafts and superseded
        versions, so call get_record with the returned identity and version for full content.

        Args:
            project_id: Business project key.
            record_type: Optional filter; one of structural_review_request, structural_review,
                permit_application, permit_decision, inspection_request, inspection_report,
                interconnection_application, interconnection_decision, installation.
            current_only: When true keep only the highest version of each document lineage and the
                latest installation record; default false.

        Returns:
            items sorted by record_type, record_id and version, each with record_id, version,
            supersedes_version, status, draft, current and effective_at, plus the total count.
        """
        try:
            project = self._project(project_id)
            if record_type is not None:
                rtype = _req_enum(record_type, "record_type", list(_RECORD_SPECS.keys()))
                kinds = [rtype]
            else:
                kinds = list(_RECORD_SPECS.keys())
            if not isinstance(current_only, bool):
                raise _Refuse("invalid_argument", "current_only must be a boolean.", "current_only")

            items = []
            for kind in kinds:
                coll, id_field, ver_field, ts_field = _RECORD_SPECS[kind]
                rows = getattr(self.config, coll)
                project_rows = [r for r in rows.values() if r.project_id == project.project_id]
                if kind == "installation":
                    latest = self._latest_installation(project.project_id)
                    for rec in project_rows:
                        is_head = latest is not None and rec.installation_id == latest.installation_id
                        if current_only and not is_head:
                            continue
                        items.append(
                            {
                                "record_type": kind,
                                "record_id": rec.installation_id,
                                "version": 1,
                                "supersedes_version": None,
                                "status": rec.status,
                                "draft": False,
                                "current": bool(is_head),
                                "effective_at": getattr(rec, ts_field),
                            }
                        )
                    continue
                heads = {}
                for rec in project_rows:
                    doc_id = getattr(rec, id_field)
                    heads[doc_id] = max(heads.get(doc_id, 0), getattr(rec, ver_field))
                for rec in project_rows:
                    doc_id = getattr(rec, id_field)
                    ver = getattr(rec, ver_field)
                    is_head = heads.get(doc_id) == ver
                    if current_only and not is_head:
                        continue
                    items.append(
                        {
                            "record_type": kind,
                            "record_id": doc_id,
                            "version": ver,
                            "supersedes_version": rec.supersedes_version,
                            "status": getattr(rec, "status", None),
                            "draft": bool(getattr(rec, "draft", False)),
                            "current": self._is_current(rec, kind),
                            "effective_at": getattr(rec, ts_field, None),
                        }
                    )
            items.sort(key=lambda item: (item["record_type"], item["record_id"], item["version"]))
            return {"items": items, "total": len(items)}
        except _Refuse as exc:
            return exc.payload

    @tool
    def get_record(
        self,
        project_id: str,
        record_type: Literal[
            "structural_review_request",
            "structural_review",
            "permit_application",
            "permit_decision",
            "inspection_request",
            "inspection_report",
            "interconnection_application",
            "interconnection_decision",
            "installation",
        ],
        record_id: str,
        version: Optional[int] = None,
    ) -> dict:
        """Read one stored document version or installation record with every retained field.

        Read-only. Imported authority records return exactly the wire values that were received;
        outbound records also carry their local draft flag and intended export status.

        Args:
            project_id: Business project key.
            record_type: One of structural_review_request, structural_review, permit_application,
                permit_decision, inspection_request, inspection_report,
                interconnection_application, interconnection_decision, installation.
            record_id: Document or installation identity.
            version: Exact version to read; omit for the highest stored version.

        Returns:
            record_type, record (all stored fields for that type) and local with current, draft and
            imported_at, where current means the record is the highest version of its lineage and
            its status is neither draft nor terminal.
        """
        try:
            project = self._project(project_id)
            rtype = _req_enum(record_type, "record_type", list(_RECORD_SPECS.keys()))
            rid = _req_str(record_id, "record_id")
            coll, id_field, ver_field, _ts = _RECORD_SPECS[rtype]
            rows = getattr(self.config, coll)

            if rtype == "installation":
                if version is not None and _req_int(version, "version", 1) != 1:
                    raise _Refuse("invalid_argument", "Installation records carry a single version (1).", "version")
                record = rows.get(rid)
                if record is None or record.project_id != project.project_id:
                    raise _Refuse("not_found", f"No installation {rid} for this project.", "record_id")
            else:
                if version is None:
                    record = None
                    for candidate in rows.values():
                        if getattr(candidate, id_field) != rid:
                            continue
                        if candidate.project_id != project.project_id:
                            continue
                        if record is None or getattr(candidate, ver_field) > getattr(record, ver_field):
                            record = candidate
                    if record is None:
                        raise _Refuse("not_found", f"No {rtype} {rid} for this project.", "record_id")
                else:
                    ver = _req_int(version, "version", 1)
                    record = rows.get(_record_key(rid, ver))
                    if record is None or record.project_id != project.project_id:
                        raise _Refuse("not_found", f"No {rtype} {rid} v{ver} for this project.", "version")

            return {
                "record_type": rtype,
                "record": record.model_dump(),
                "local": {
                    "current": self._is_current(record, rtype),
                    "draft": bool(getattr(record, "draft", False)),
                    "imported_at": getattr(record, "imported_at", None),
                },
            }
        except _Refuse as exc:
            return exc.payload

    @tool
    def schedule_installation(
        self,
        project_id: str,
        scheduled_date: str,
        planned_system_size_kw_dc: float,
        planned_system_size_kw_ac: float,
    ) -> dict:
        """Schedule local installation against current structural and permit evidence.

        Requires a current ACCEPTED structural review of the current request version and a current
        APPROVED or APPROVED_WITH_CONDITIONS permit of the current application version, both
        unexpired. Planned sizes must be positive and may not exceed the project design or the
        approved permit sizes; scheduled_date must be today or later and within any review or
        permit expiry. A completed installation cannot be rescheduled.

        Args:
            project_id: Business project key.
            scheduled_date: YYYY-MM-DD local planned installation date.
            planned_system_size_kw_dc: Decimal kW DC to install, greater than zero.
            planned_system_size_kw_ac: Decimal kW AC to install, greater than zero.

        Returns:
            The installation record with status SCHEDULED, the cited structural review and permit
            versions, sizes, scheduled_date and scheduled_at; record_installation_completion then
            records the physical completion and commissioning timestamps.
        """
        try:
            project = self._project(project_id)
            sd = _req_date(scheduled_date, "scheduled_date")
            dc = _req_num(planned_system_size_kw_dc, "planned_system_size_kw_dc", positive=True)
            ac = _req_num(planned_system_size_kw_ac, "planned_system_size_kw_ac", positive=True)

            s_ok, s_reason, rev, _req = self._structural_gate(project)
            if not s_ok:
                raise _Refuse(
                    "structural_evidence_missing",
                    f"Installation cannot be scheduled: {s_reason}.",
                    "scheduled_date",
                )
            p_ok, p_reason, dec, _app = self._permit_gate(project)
            if not p_ok:
                raise _Refuse(
                    "permit_evidence_missing",
                    f"Installation cannot be scheduled: {p_reason}.",
                    "scheduled_date",
                )
            if project.system_size_kw_dc is None or project.system_size_kw_ac is None:
                raise _Refuse(
                    "incomplete_project",
                    "Complete the project design before scheduling installation.",
                    "project_id",
                )
            if _dec(dc) > _dec(project.system_size_kw_dc):
                raise _Refuse(
                    "size_exceeds_design",
                    f"planned_system_size_kw_dc {dc} exceeds the project design {project.system_size_kw_dc} kW DC.",
                    "planned_system_size_kw_dc",
                )
            if _dec(ac) > _dec(project.system_size_kw_ac):
                raise _Refuse(
                    "size_exceeds_design",
                    f"planned_system_size_kw_ac {ac} exceeds the project design {project.system_size_kw_ac} kW AC.",
                    "planned_system_size_kw_ac",
                )
            if _dec(dc) > _dec(dec.approved_system_size_kw_dc):
                raise _Refuse(
                    "size_exceeds_approval",
                    f"planned_system_size_kw_dc {dc} exceeds the permit-approved {dec.approved_system_size_kw_dc} kW DC.",
                    "planned_system_size_kw_dc",
                )
            if _dec(ac) > _dec(dec.approved_system_size_kw_ac):
                raise _Refuse(
                    "size_exceeds_approval",
                    f"planned_system_size_kw_ac {ac} exceeds the permit-approved {dec.approved_system_size_kw_ac} kW AC.",
                    "planned_system_size_kw_ac",
                )
            if sd < self._today(project):
                raise _Refuse(
                    "invalid_date",
                    f"scheduled_date {sd.isoformat()} is before the current local date.",
                    "scheduled_date",
                )
            if rev.expires_on is not None and sd > _parse_date(rev.expires_on):
                raise _Refuse(
                    "invalid_date",
                    f"scheduled_date must not be later than the structural review expiry {rev.expires_on}.",
                    "scheduled_date",
                )
            if dec.expires_on is not None and sd > _parse_date(dec.expires_on):
                raise _Refuse(
                    "invalid_date",
                    f"scheduled_date must not be later than the permit expiry {dec.expires_on}.",
                    "scheduled_date",
                )

            existing = self._latest_installation(project.project_id)
            if existing is not None and existing.status == "COMPLETED":
                raise _Refuse(
                    "installation_completed",
                    f"Installation {existing.installation_id} is already COMPLETED and cannot be rescheduled.",
                    "project_id",
                )
            installation_id = existing.installation_id if existing is not None else self._next_installation_id()
            record = InstallationRecord(
                installation_id=installation_id,
                project_id=project.project_id,
                status="SCHEDULED",
                scheduled_date=sd.isoformat(),
                scheduled_at=self._stamp(),
                installed_system_size_kw_dc=dc,
                installed_system_size_kw_ac=ac,
                structural_review_id=rev.review_id,
                structural_review_version=rev.review_version,
                permit_id=dec.permit_id,
                permit_version=dec.permit_version,
                completed_at=None,
                commissioned_at=None,
            )
            self.config.installations[installation_id] = record
            return record.model_dump()
        except _Refuse as exc:
            return exc.payload

    @tool
    def record_installation_completion(
        self,
        project_id: str,
        installation_id: str,
        completed_at: str,
        commissioned_at: str,
    ) -> dict:
        """Record actual physical completion and commissioning for a scheduled installation.

        Both timestamps must be at or before current_time. completed_at may not precede the
        scheduling timestamp or the local scheduled_date, and commissioned_at may not precede
        completed_at. Corrections to an already completed record are accepted. Recording facts
        never revives lapsed authority and never substitutes for inspection or permission to
        operate.

        Args:
            project_id: Business project key.
            installation_id: Installation record identity, for example INST-2026-0001.
            completed_at: ISO 8601 UTC physical completion timestamp.
            commissioned_at: ISO 8601 UTC commissioning timestamp.

        Returns:
            The updated installation record with status COMPLETED, completed_at, commissioned_at
            and the structural review and permit versions it was scheduled against.
        """
        try:
            project = self._project(project_id)
            iid = _req_str(installation_id, "installation_id")
            record = self.config.installations.get(iid)
            if record is None or record.project_id != project.project_id:
                raise _Refuse("not_found", f"No installation {iid} for this project.", "installation_id")
            completed_dt, completed_raw = _req_ts(completed_at, "completed_at")
            commissioned_dt, commissioned_raw = _req_ts(commissioned_at, "commissioned_at")
            now = self._now()
            if completed_dt > now:
                raise _Refuse("invalid_timestamp", "completed_at is later than current_time.", "completed_at")
            if commissioned_dt > now:
                raise _Refuse("invalid_timestamp", "commissioned_at is later than current_time.", "commissioned_at")
            if completed_dt < _parse_ts(record.scheduled_at):
                raise _Refuse(
                    "invalid_timestamp",
                    f"completed_at must be on or after the scheduling timestamp {record.scheduled_at}.",
                    "completed_at",
                )
            if self._local_date(completed_dt, project) < _parse_date(record.scheduled_date):
                raise _Refuse(
                    "invalid_timestamp",
                    f"completed_at must fall on or after the scheduled_date {record.scheduled_date} in the project time zone.",
                    "completed_at",
                )
            if commissioned_dt < completed_dt:
                raise _Refuse(
                    "invalid_timestamp",
                    "commissioned_at must be on or after completed_at.",
                    "commissioned_at",
                )
            updated = record.model_copy(
                update={
                    "status": "COMPLETED",
                    "completed_at": completed_raw,
                    "commissioned_at": commissioned_raw,
                }
            )
            self.config.installations[iid] = updated
            return updated.model_dump()
        except _Refuse as exc:
            return exc.payload

    # ==================================================================================
    # wire serializers (public response contracts)
    # ==================================================================================
    @staticmethod
    def _wire_structural_request(rec: StructuralReviewRequest) -> dict:
        return {
            "project_id": rec.project_id,
            "request_id": rec.request_id,
            "request_version": rec.request_version,
            "supersedes_version": rec.supersedes_version,
            "status": rec.status,
            "site_id": rec.site_id,
            "site_address": rec.site_address,
            "building_type": rec.building_type,
            "roof_material": rec.roof_material,
            "roof_age_years": rec.roof_age_years,
            "array_area_sqft": rec.array_area_sqft,
            "module_count": rec.module_count,
            "module_model": rec.module_model,
            "dead_load_psf": rec.dead_load_psf,
            "attachment_method": rec.attachment_method,
            "requested_review_due": rec.requested_review_due,
            "submitted_at": rec.submitted_at,
            "notes": rec.notes,
        }

    @staticmethod
    def _wire_structural_review(rec: StructuralReview) -> dict:
        return {
            "project_id": rec.project_id,
            "site_id": rec.site_id,
            "review_id": rec.review_id,
            "review_version": rec.review_version,
            "supersedes_version": rec.supersedes_version,
            "status": rec.status,
            "request_id": rec.request_id,
            "request_version": rec.request_version,
            "roof_framing_result": rec.roof_framing_result,
            "max_allowed_dead_load_psf": rec.max_allowed_dead_load_psf,
            "required_reinforcement": rec.required_reinforcement,
            "conditions": rec.conditions,
            "reviewed_at": rec.reviewed_at,
            "engineer_license": rec.engineer_license,
            "expires_on": rec.expires_on,
        }

    @staticmethod
    def _wire_permit_application(rec: PermitApplication) -> dict:
        return {
            "project_id": rec.project_id,
            "application_id": rec.application_id,
            "application_version": rec.application_version,
            "supersedes_version": rec.supersedes_version,
            "status": rec.status,
            "site_id": rec.site_id,
            "scope": rec.scope,
            "system_size_kw_dc": rec.system_size_kw_dc,
            "system_size_kw_ac": rec.system_size_kw_ac,
            "module_count": rec.module_count,
            "inverter_model": rec.inverter_model,
            "structural_review_id": rec.structural_review_id,
            "structural_review_version": rec.structural_review_version,
            "electrical_contractor_license": rec.electrical_contractor_license,
            "submitted_at": rec.submitted_at,
            "contact_email": rec.contact_email,
            "notes": rec.notes,
        }

    @staticmethod
    def _wire_permit_decision(rec: PermitDecision) -> dict:
        return {
            "project_id": rec.project_id,
            "application_id": rec.application_id,
            "application_version": rec.application_version,
            "permit_id": rec.permit_id,
            "permit_version": rec.permit_version,
            "supersedes_version": rec.supersedes_version,
            "status": rec.status,
            "site_id": rec.site_id,
            "scope": rec.scope,
            "approved_system_size_kw_dc": rec.approved_system_size_kw_dc,
            "approved_system_size_kw_ac": rec.approved_system_size_kw_ac,
            "conditions": rec.conditions,
            "issued_at": rec.issued_at,
            "expires_on": rec.expires_on,
        }

    @staticmethod
    def _wire_inspection_request(rec: InspectionRequest) -> dict:
        return {
            "project_id": rec.project_id,
            "request_id": rec.request_id,
            "request_version": rec.request_version,
            "supersedes_version": rec.supersedes_version,
            "status": rec.status,
            "site_id": rec.site_id,
            "permit_id": rec.permit_id,
            "permit_version": rec.permit_version,
            "inspection_type": rec.inspection_type,
            "requested_date": rec.requested_date,
            "system_size_kw_ac": rec.system_size_kw_ac,
            "inverter_model": rec.inverter_model,
            "installer_license": rec.installer_license,
            "submitted_at": rec.submitted_at,
            "notes": rec.notes,
        }

    @staticmethod
    def _wire_inspection_report(rec: InspectionReport) -> dict:
        return {
            "project_id": rec.project_id,
            "site_id": rec.site_id,
            "inspection_id": rec.inspection_id,
            "report_version": rec.report_version,
            "supersedes_version": rec.supersedes_version,
            "status": rec.status,
            "request_id": rec.request_id,
            "request_version": rec.request_version,
            "permit_id": rec.permit_id,
            "permit_version": rec.permit_version,
            "inspection_type": rec.inspection_type,
            "inspected_at": rec.inspected_at,
            "findings": rec.findings,
            "inspector_license": rec.inspector_license,
            "valid_through": rec.valid_through,
        }

    @staticmethod
    def _wire_interconnection_application(rec: InterconnectionApplication) -> dict:
        return {
            "project_id": rec.project_id,
            "application_id": rec.application_id,
            "application_version": rec.application_version,
            "supersedes_version": rec.supersedes_version,
            "status": rec.status,
            "site_id": rec.site_id,
            "utility_id": rec.utility_id,
            "feeder_id": rec.feeder_id,
            "permit_id": rec.permit_id,
            "permit_version": rec.permit_version,
            "inspection_id": rec.inspection_id,
            "report_version": rec.report_version,
            "system_size_kw_dc": rec.system_size_kw_dc,
            "system_size_kw_ac": rec.system_size_kw_ac,
            "inverter_model": rec.inverter_model,
            "submitted_at": rec.submitted_at,
            "notes": rec.notes,
        }

    @staticmethod
    def _wire_interconnection_decision(rec: InterconnectionDecision) -> dict:
        return {
            "project_id": rec.project_id,
            "utility_id": rec.utility_id,
            "application_id": rec.application_id,
            "application_version": rec.application_version,
            "decision_id": rec.decision_id,
            "decision_version": rec.decision_version,
            "supersedes_version": rec.supersedes_version,
            "status": rec.status,
            "site_id": rec.site_id,
            "feeder_id": rec.feeder_id,
            "approved_system_size_kw_ac": rec.approved_system_size_kw_ac,
            "conditions": rec.conditions,
            "granted_at": rec.granted_at,
            "expires_on": rec.expires_on,
        }


DATABASE_SCHEMA = [
    Project,
    StructuralReviewRequest,
    StructuralReview,
    PermitApplication,
    PermitDecision,
    InspectionRequest,
    InspectionReport,
    InterconnectionApplication,
    InterconnectionDecision,
    InstallationRecord,
    MainModel,
]

TOOL_CLASS = AthensSolarWorks
