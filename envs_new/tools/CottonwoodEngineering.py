"""Cottonwood Engineering - dam-safety engineer-of-record console for Ocotillo Dam (NM-DS-0142).

The consultancy imports Stillwater Diving's PERIODIC_UNDERWATER inspection reports, records its own
failure-mode and seepage evaluations, exports versioned engineering assessments to the Cebolla
Irrigation District, imports the district's verification requests and exports versioned post-repair
verifications to the state Dam Safety Bureau.  The engineer owns no inspection fieldwork, no repair
execution and no regulatory determination.
"""

import math
import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------------------------
# Wire-agnostic JSON helpers
# --------------------------------------------------------------------------------------------

JsonScalar = Union[str, int, float, bool, None]
JsonDict = Dict[
    str,
    Union[
        JsonScalar,
        List[Dict[str, JsonScalar]],
        Dict[str, JsonScalar],
        Dict[str, int],
        List[str],
    ],
]

DAM_ID = "NM-DS-0142"
OWNER_ID = "OID-014"
DAM_NAME = "Ocotillo Dam"
OWNER_NAME = "Cebolla Irrigation District"
TIME_ZONE = "America/Denver"
_UNSET = "__UNSET__"

_FINDING_CODES = {"UPSTREAM_DEPRESSION", "SPILLWAY_SPALL", "TOE_SEEPAGE", "OTHER"}
_ACTIONS = {"MONITOR", "PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"}
_STATUSES = {"FINAL", "CORRECTED", "VOID"}
_PURPOSES = {"ASSESSMENT", "VERIFICATION"}
_METHODS = {
    "REPORT_REVIEW",
    "SITE_SEEPAGE_OBSERVATION",
    "MEASURED_WEIR_FLOW",
    "VERIFICATION_HOLE_WATER_TEST",
}
_RESULTS = {"DEFICIENCY_REPAIRED", "REPAIR_INCOMPLETE"}
_DEFICIENCY_STATUSES = {
    "OPEN",
    "EVALUATED",
    "REPAIR_RECOMMENDED",
    "VERIFICATION_REQUESTED",
    "VERIFIED",
    "VERIFIED_INCOMPLETE",
    "VOID",
}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

try:  # pragma: no cover - environment dependent
    from zoneinfo import ZoneInfo

    _DENVER = ZoneInfo(TIME_ZONE)
except Exception:  # pragma: no cover - tzdata unavailable
    _DENVER = None


def _nth_sunday(year: int, month: int, n: int) -> date:
    first = date(year, month, 1)
    shift = (6 - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (n - 1))


def _denver_utc_offset(moment: datetime) -> int:
    """Fallback US Mountain offset (-7 standard, -6 daylight) for years with DST rules."""
    year = moment.year
    start = datetime.combine(_nth_sunday(year, 3, 2), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=9)
    end = datetime.combine(_nth_sunday(year, 11, 1), datetime.min.time(), tzinfo=timezone.utc) + timedelta(hours=8)
    return -6 if start <= moment < end else -7


def _as_utc(current_time: str) -> datetime:
    text = current_time.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _denver_today(current_time: str) -> date:
    moment = _as_utc(current_time)
    if _DENVER is not None:
        return moment.astimezone(_DENVER).date()
    return moment.astimezone(timezone(timedelta(hours=_denver_utc_offset(moment)))).date()


# --------------------------------------------------------------------------------------------
# Refusals and primitive validation
# --------------------------------------------------------------------------------------------


def _error(code: str, message: str, field: Optional[str] = None) -> JsonDict:
    error: Dict[str, JsonScalar] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


class _Refusal(Exception):
    """Raised by validation helpers; converted to a native error envelope by each tool."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        self.payload = _error(code, message, field)
        super().__init__(message)


def _require_text(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a non-empty string.", field)
    return value


def _require_int(value, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer >= {minimum}.", field)
    return value


def _require_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a boolean.", field)
    return value


def _require_choice(value, field: str, allowed) -> str:
    text = _require_text(value, field)
    if text not in allowed:
        options = ", ".join(sorted(allowed))
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be one of: {options}.", field)
    return text


def _require_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a number.", field)
    number = float(value)
    if not math.isfinite(number):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    return number


def _optional_number(value, field: str) -> Optional[float]:
    if value is None:
        return None
    return _require_number(value, field)


def _parse_date(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a calendar date string in YYYY-MM-DD form.", field)
    if not _DATE_RE.match(value):
        raise _Refusal("INVALID_DATE", f"{field} must be a calendar date in YYYY-MM-DD form, got {value!r}.", field)
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise _Refusal("INVALID_DATE", f"{field} is not a valid calendar date: {value!r}.", field) from exc


def _optional_bool(value, default: bool) -> bool:
    if value is None:
        return default
    return _require_bool(value, "flag")


def _resolve_pool_input(value, fallback: Optional[float]) -> Optional[float]:
    """Resolve the sentinel-based nullable pool restriction argument."""
    if value is None or value == "null":
        return None
    if isinstance(value, str):
        if value == _UNSET:
            return fallback
        raise _Refusal(
            "INVALID_ARGUMENT",
            "interim_pool_restriction_ft must be a number or null.",
            "interim_pool_restriction_ft",
        )
    return _require_number(value, "interim_pool_restriction_ft")


# --------------------------------------------------------------------------------------------
# Database schema (Pydantic v2)
# --------------------------------------------------------------------------------------------

FindingCode = Literal["UPSTREAM_DEPRESSION", "SPILLWAY_SPALL", "TOE_SEEPAGE", "OTHER"]
RecommendedAction = Literal["MONITOR", "PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"]
WireStatus = Literal["FINAL", "CORRECTED", "VOID"]
EvidencePurpose = Literal["ASSESSMENT", "VERIFICATION"]
EvidenceMethod = Literal[
    "REPORT_REVIEW",
    "SITE_SEEPAGE_OBSERVATION",
    "MEASURED_WEIR_FLOW",
    "VERIFICATION_HOLE_WATER_TEST",
]
VerificationResult = Literal["DEFICIENCY_REPAIRED", "REPAIR_INCOMPLETE"]
DeficiencyStatus = Literal[
    "OPEN",
    "EVALUATED",
    "REPAIR_RECOMMENDED",
    "VERIFICATION_REQUESTED",
    "VERIFIED",
    "VERIFIED_INCOMPLETE",
    "VOID",
]
DraftAction = Literal["ISSUE", "CORRECTION"]
DeterminationType = Literal[
    "ACCEPTED",
    "NOTICE_OF_DEFICIENCY",
    "ORDER_TO_REPAIR",
    "DEFICIENCY_CLOSED",
]
InspectionType = Literal["PERIODIC_UNDERWATER"]
RequiredMethod = Literal["SONAR_PROFILE", "UNDERWATER_VIDEO", "DIVER_TACTILE"]
FilingType = Literal["PERIODIC_INSPECTION"]
ScopeType = Literal["PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"]


class Finding(BaseModel):
    """One inspection finding reported by the dive firm."""

    finding_code: FindingCode = Field(description="Closed finding vocabulary from the shared contract.")
    station: str = Field(description="Station along the dam axis, e.g. 3+80.")
    description: str = Field(description="Producer description of the finding.")
    condition_rating: int = Field(ge=1, le=5, description="1 = no deficiency observed, 5 = potentially unsafe.")


class DamProjectReference(BaseModel):
    """Seeded project reference row: geometry, datum, pool bounds and design-basis statements."""

    dam_id: str = Field(description="State dam number, NM-DS-0142.")
    dam_name: str = Field(description="Display name, Ocotillo Dam.")
    owner_id: str = Field(description="Owner identifier, OID-014.")
    owner_name: str = Field(description="Owner display name.")
    hazard_class: str = Field(description="Hazard classification, HIGH.")
    dam_type: str = Field(description="Structure type, earthfill embankment.")
    year_built: int = Field(description="Construction year, 1913.")
    height_ft: float = Field(description="Dam height in decimal feet.")
    length_ft: float = Field(description="Dam length in decimal feet.")
    spillway_type: str = Field(description="Spillway type, uncontrolled ogee.")
    spillway_crest_elevation_ft: float = Field(description="Spillway crest elevation in decimal feet NAVD88.")
    normal_operating_pool_ft: float = Field(description="Normal operating pool elevation in decimal feet NAVD88.")
    vertical_datum: str = Field(description="Vertical datum, NAVD88.")
    time_zone: str = Field(description="IANA time zone for every calendar date, America/Denver.")
    design_basis_statements: List[str] = Field(description="Project design-basis statements the evaluation is made against.")


class ReceivedInspectionReport(BaseModel):
    """One verbatim imported version of Stillwater Diving's underwater inspection report."""

    report_id: str = Field(description="Stillwater Diving business ID, e.g. UW-2026-0007.")
    version: int = Field(ge=1, description="Integer >=1 counting versions of this report_id.")
    prior_version: Optional[int] = Field(description="Null on version 1; otherwise the replaced version.")
    status: WireStatus = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(description="Null unless status is VOID.")
    work_order_id: str = Field(description="Cited inspection work order ID; not held locally.")
    work_order_version: int = Field(ge=1, description="Cited inspection work order version.")
    dam_id: str = Field(description="Must be NM-DS-0142.")
    inspection_date: str = Field(description="Calendar date of the underwater inspection.")
    pool_elevation_ft: float = Field(description="Reservoir pool elevation at inspection, decimal feet NAVD88.")
    visibility_ft: float = Field(ge=0, description="Underwater visibility in decimal feet.")
    findings: List[Finding] = Field(description="Zero or more reported findings.")
    deficiency_recommended: bool = Field(description="Producer's deficiency recommendation flag.")
    report_date: str = Field(description="Calendar report date.")
    prepared_by: str = Field(description="Producer prepared-by text.")


class DeficiencyRegisterEntry(BaseModel):
    """Engineer-authored deficiency identity tying evidence, assessments and verifications together."""

    deficiency_id: str = Field(description="Engineer-allocated ID in OD-YYYY-NN form.")
    dam_id: str = Field(description="Must be NM-DS-0142.")
    report_id: str = Field(description="Received report ID this deficiency was characterized from.")
    report_version: int = Field(ge=1, description="Received report version used for the finding selection.")
    finding_indices: List[int] = Field(description="Zero-based indices into that report's findings array.")
    finding_codes: List[str] = Field(description="Finding codes copied from the selected findings.")
    potential_failure_mode: str = Field(description="Governing failure-mode text, or the initial evaluation text.")
    deficiency_rating: int = Field(ge=1, le=5, description="Safety significance rating, 1 = none, 5 = potentially unsafe.")
    status: DeficiencyStatus = Field(description="Engineer workflow status of the deficiency.")
    void_reason: Optional[str] = Field(description="Null unless status is VOID.")
    governing_assessment_id: Optional[str] = Field(description="Selected non-stale assessment business ID, or null.")
    governing_assessment_version: Optional[int] = Field(description="Version of the selected assessment, or null.")
    governing_verification_id: Optional[str] = Field(description="Selected non-stale verification business ID, or null.")
    governing_verification_version: Optional[int] = Field(description="Version of the selected verification, or null.")


class EvaluationEvidence(BaseModel):
    """Local dated workpaper observation supporting a finding evaluation or a post-repair verification."""

    evidence_id: str = Field(description="Local workpaper ID in EE-NNNN form.")
    dam_id: str = Field(description="NM-DS-0142.")
    deficiency_id: str = Field(description="Deficiency this evidence supports.")
    purpose: EvidencePurpose = Field(description="ASSESSMENT or VERIFICATION.")
    report_id: Optional[str] = Field(description="Report ID for ASSESSMENT evidence; null for VERIFICATION.")
    report_version: Optional[int] = Field(description="Report version for ASSESSMENT evidence; null otherwise.")
    finding_index: Optional[int] = Field(description="Zero-based finding index for ASSESSMENT evidence; null otherwise.")
    verification_request_id: Optional[str] = Field(description="Request ID for VERIFICATION evidence; null otherwise.")
    verification_request_version: Optional[int] = Field(description="Request version for VERIFICATION evidence; null otherwise.")
    observation_date: str = Field(description="Calendar date of the observation in America/Denver.")
    method: EvidenceMethod = Field(description="Observation method.")
    seepage_gpm: Optional[float] = Field(description="Observed seepage in decimal gallons per minute; null when not measured.")
    sediment_observed: bool = Field(description="True when sediment or a plume was observed in the seepage.")
    pool_elevation_ft: Optional[float] = Field(description="Pool elevation at observation, decimal feet NAVD88.")
    station: str = Field(description="Station derived from the deficiency's first finding.")
    observation: str = Field(description="Required qualitative observation text.")
    voided: bool = Field(description="True once retired; voided rows never count as current evidence.")
    void_reason: Optional[str] = Field(description="Null unless voided.")


class AssessmentDraft(BaseModel):
    """Editable unsent draft for a new or corrected engineering assessment."""

    draft_id: str = Field(description="Local draft ID in AD-NNNN form.")
    action: DraftAction = Field(description="ISSUE for a new assessment, CORRECTION for a reissue.")
    assessment_id: Optional[str] = Field(description="Existing assessment ID for CORRECTION; null for ISSUE.")
    base_version: Optional[int] = Field(description="Current assessment version being corrected; null for ISSUE.")
    report_id: str = Field(description="Cited received report ID.")
    report_version: int = Field(ge=1, description="Cited report version.")
    deficiency_id: str = Field(description="Local deficiency ID.")
    deficiency_rating: int = Field(ge=1, le=5, description="1-5 safety significance rating.")
    potential_failure_mode: str = Field(description="Free-text failure mechanism.")
    recommended_action: RecommendedAction = Field(description="Intervention class.")
    required_action_by: str = Field(description="Engineer-recommended action date, not earlier than assessment_date.")
    interim_pool_restriction_ft: Optional[float] = Field(description="Null when no restriction applies.")
    assessment_date: str = Field(description="Event date of the assessment.")
    discarded: bool = Field(description="True once discarded; no wire record is produced.")
    exported: bool = Field(description="True once consumed by export_engineering_assessment.")


class EngineeringAssessment(BaseModel):
    """One exported version of the engineer's engineering assessment wire."""

    assessment_id: str = Field(description="Business ID in EA-YYYY-NNNN form.")
    version: int = Field(ge=1, description="Integer >=1 counting versions of this assessment_id.")
    prior_version: Optional[int] = Field(description="Null on version 1; otherwise the replaced version.")
    status: WireStatus = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(description="Null unless status is VOID.")
    dam_id: str = Field(description="NM-DS-0142.")
    report_id: str = Field(description="Cited received report ID.")
    report_version: int = Field(ge=1, description="Cited report version; immutable by correction.")
    deficiency_id: str = Field(description="Local deficiency ID; immutable by correction.")
    deficiency_rating: int = Field(ge=1, le=5, description="1-5 safety significance rating.")
    potential_failure_mode: str = Field(description="Free-text failure mechanism.")
    recommended_action: RecommendedAction = Field(description="MONITOR, PRESSURE_GROUT, FILTER_DIAPHRAGM or SLOPE_REPAIR.")
    required_action_by: str = Field(description="Engineer-recommended action date.")
    interim_pool_restriction_ft: Optional[float] = Field(description="Null or an elevation at or below the normal pool.")
    assessment_date: str = Field(description="Event date; immutable by correction.")


class ReceivedVerificationRequest(BaseModel):
    """One verbatim imported version of the district's verification request."""

    verification_request_id: str = Field(description="Business ID in VR-YYYY-NNNN form.")
    version: int = Field(ge=1, description="Integer >=1 counting versions of this request ID.")
    prior_version: Optional[int] = Field(description="Null on version 1; otherwise the replaced version.")
    status: WireStatus = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(description="Null unless status is VOID.")
    dam_id: str = Field(description="NM-DS-0142.")
    deficiency_id: str = Field(description="Cited deficiency ID.")
    completion_id: str = Field(description="Cited repair completion ID; identifier only.")
    completion_version: int = Field(ge=1, description="Cited completion version; identifier only.")
    determination_id: str = Field(description="Cited bureau determination ID; identifier only.")
    determination_version: int = Field(ge=1, description="Cited determination version; identifier only.")
    requested_verification_date: str = Field(description="Calendar date the district requests verification.")
    requested_scope: str = Field(description="Free-text scope from the district.")


class RepairVerification(BaseModel):
    """One exported version of the engineer's post-repair verification wire."""

    verification_id: str = Field(description="Business ID in EV-YYYY-NNNN form.")
    version: int = Field(ge=1, description="Integer >=1 counting versions of this verification_id.")
    prior_version: Optional[int] = Field(description="Null on version 1; otherwise the replaced version.")
    status: WireStatus = Field(description="FINAL, CORRECTED or VOID.")
    void_reason: Optional[str] = Field(description="Null unless status is VOID.")
    verification_request_id: str = Field(description="Cited request ID; immutable by correction.")
    verification_request_version: int = Field(ge=1, description="Cited request version; immutable by correction.")
    dam_id: str = Field(description="NM-DS-0142.")
    deficiency_id: str = Field(description="Cited deficiency ID; immutable by correction.")
    completion_id: str = Field(description="Cited completion ID; immutable by correction.")
    completion_version: int = Field(ge=1, description="Cited completion version; immutable by correction.")
    verification_date: str = Field(description="Verification event date; immutable by correction.")
    verification_result: VerificationResult = Field(description="DEFICIENCY_REPAIRED or REPAIR_INCOMPLETE.")
    post_repair_seepage_gpm: Optional[float] = Field(description="Derived from the latest qualifying verification evidence.")
    recommendation: str = Field(description="Free-text engineer recommendation; this wire does not close the deficiency.")


def _default_dam_references() -> Dict[str, DamProjectReference]:
    return {
        DAM_ID: DamProjectReference(
            dam_id=DAM_ID,
            dam_name=DAM_NAME,
            owner_id=OWNER_ID,
            owner_name=OWNER_NAME,
            hazard_class="HIGH",
            dam_type="earthfill embankment",
            year_built=1913,
            height_ft=42.0,
            length_ft=1150.0,
            spillway_type="uncontrolled ogee",
            spillway_crest_elevation_ft=6116.0,
            normal_operating_pool_ft=6113.5,
            vertical_datum="NAVD88",
            time_zone=TIME_ZONE,
            design_basis_statements=[
                "Seepage shall not exit on the dam face; excessive exit seepage gradients are unacceptable.",
                "Internal-drain discharges must be measurable, with an upstream catchment to detect sediment in seepage.",
            ],
        )
    }


class CottonwoodEngineeringState(BaseModel):
    """Complete state of the Cottonwood Engineering console."""

    current_time: str = Field(
        default="2026-03-02T15:00:00+00:00",
        description="Current instant owned by the runtime; tools read it and never advance it.",
    )
    dam_references: Dict[str, DamProjectReference] = Field(
        default_factory=_default_dam_references,
        description="Seeded project reference rows keyed by dam_id.",
    )
    inspection_reports: Dict[str, ReceivedInspectionReport] = Field(
        default_factory=dict,
        description="Imported inspection report versions keyed by report_id#version.",
    )
    deficiencies: Dict[str, DeficiencyRegisterEntry] = Field(
        default_factory=dict,
        description="Engineer deficiency register keyed by deficiency_id.",
    )
    evaluation_evidence: Dict[str, EvaluationEvidence] = Field(
        default_factory=dict,
        description="Local evaluation workpapers keyed by evidence_id.",
    )
    assessment_drafts: Dict[str, AssessmentDraft] = Field(
        default_factory=dict,
        description="Unsent assessment drafts keyed by draft_id.",
    )
    engineering_assessments: Dict[str, EngineeringAssessment] = Field(
        default_factory=dict,
        description="Exported assessment versions keyed by assessment_id#version.",
    )
    verification_requests: Dict[str, ReceivedVerificationRequest] = Field(
        default_factory=dict,
        description="Imported verification request versions keyed by verification_request_id#version.",
    )
    repair_verifications: Dict[str, RepairVerification] = Field(
        default_factory=dict,
        description="Exported post-repair verification versions keyed by verification_id#version.",
    )
    deficiency_seq: int = Field(default=0, description="Last issued deficiency sequence number.")
    evidence_seq: int = Field(default=0, description="Last issued evidence sequence number.")
    draft_seq: int = Field(default=0, description="Last issued draft sequence number.")
    assessment_seq: int = Field(default=0, description="Last issued assessment sequence number.")
    verification_seq: int = Field(default=0, description="Last issued verification sequence number.")


DATABASE_SCHEMA = [
    Finding,
    DamProjectReference,
    ReceivedInspectionReport,
    DeficiencyRegisterEntry,
    EvaluationEvidence,
    AssessmentDraft,
    EngineeringAssessment,
    ReceivedVerificationRequest,
    RepairVerification,
    CottonwoodEngineeringState,
]


# --------------------------------------------------------------------------------------------
# Serializers - public wire / readback projections
# --------------------------------------------------------------------------------------------


def _finding_wire(finding: Finding) -> Dict[str, JsonScalar]:
    return {
        "finding_code": finding.finding_code,
        "station": finding.station,
        "description": finding.description,
        "condition_rating": finding.condition_rating,
    }


def _report_wire(report: ReceivedInspectionReport) -> JsonDict:
    return {
        "report_id": report.report_id,
        "version": report.version,
        "prior_version": report.prior_version,
        "status": report.status,
        "void_reason": report.void_reason,
        "work_order_id": report.work_order_id,
        "work_order_version": report.work_order_version,
        "dam_id": report.dam_id,
        "inspection_date": report.inspection_date,
        "pool_elevation_ft": report.pool_elevation_ft,
        "visibility_ft": report.visibility_ft,
        "findings": [_finding_wire(f) for f in report.findings],
        "deficiency_recommended": report.deficiency_recommended,
        "report_date": report.report_date,
        "prepared_by": report.prepared_by,
    }


def _deficiency_wire(entry: DeficiencyRegisterEntry) -> JsonDict:
    return {
        "deficiency_id": entry.deficiency_id,
        "dam_id": entry.dam_id,
        "report_id": entry.report_id,
        "report_version": entry.report_version,
        "finding_indices": list(entry.finding_indices),
        "finding_codes": list(entry.finding_codes),
        "potential_failure_mode": entry.potential_failure_mode,
        "deficiency_rating": entry.deficiency_rating,
        "status": entry.status,
        "void_reason": entry.void_reason,
        "governing_assessment_id": entry.governing_assessment_id,
        "governing_assessment_version": entry.governing_assessment_version,
        "governing_verification_id": entry.governing_verification_id,
        "governing_verification_version": entry.governing_verification_version,
    }


def _evidence_wire(evidence: EvaluationEvidence) -> JsonDict:
    return {
        "evidence_id": evidence.evidence_id,
        "dam_id": evidence.dam_id,
        "deficiency_id": evidence.deficiency_id,
        "purpose": evidence.purpose,
        "report_id": evidence.report_id,
        "report_version": evidence.report_version,
        "finding_index": evidence.finding_index,
        "verification_request_id": evidence.verification_request_id,
        "verification_request_version": evidence.verification_request_version,
        "observation_date": evidence.observation_date,
        "method": evidence.method,
        "seepage_gpm": evidence.seepage_gpm,
        "sediment_observed": evidence.sediment_observed,
        "pool_elevation_ft": evidence.pool_elevation_ft,
        "station": evidence.station,
        "observation": evidence.observation,
        "voided": evidence.voided,
        "void_reason": evidence.void_reason,
    }


def _draft_wire(draft: AssessmentDraft) -> JsonDict:
    return {
        "draft_id": draft.draft_id,
        "action": draft.action,
        "assessment_id": draft.assessment_id,
        "base_version": draft.base_version,
        "report_id": draft.report_id,
        "report_version": draft.report_version,
        "deficiency_id": draft.deficiency_id,
        "deficiency_rating": draft.deficiency_rating,
        "potential_failure_mode": draft.potential_failure_mode,
        "recommended_action": draft.recommended_action,
        "required_action_by": draft.required_action_by,
        "interim_pool_restriction_ft": draft.interim_pool_restriction_ft,
        "assessment_date": draft.assessment_date,
        "discarded": draft.discarded,
        "exported": draft.exported,
    }


def _assessment_wire(assessment: EngineeringAssessment) -> JsonDict:
    return {
        "assessment_id": assessment.assessment_id,
        "version": assessment.version,
        "prior_version": assessment.prior_version,
        "status": assessment.status,
        "void_reason": assessment.void_reason,
        "dam_id": assessment.dam_id,
        "report_id": assessment.report_id,
        "report_version": assessment.report_version,
        "deficiency_id": assessment.deficiency_id,
        "deficiency_rating": assessment.deficiency_rating,
        "potential_failure_mode": assessment.potential_failure_mode,
        "recommended_action": assessment.recommended_action,
        "required_action_by": assessment.required_action_by,
        "interim_pool_restriction_ft": assessment.interim_pool_restriction_ft,
        "assessment_date": assessment.assessment_date,
    }


def _request_wire(request: ReceivedVerificationRequest) -> JsonDict:
    return {
        "verification_request_id": request.verification_request_id,
        "version": request.version,
        "prior_version": request.prior_version,
        "status": request.status,
        "void_reason": request.void_reason,
        "dam_id": request.dam_id,
        "deficiency_id": request.deficiency_id,
        "completion_id": request.completion_id,
        "completion_version": request.completion_version,
        "determination_id": request.determination_id,
        "determination_version": request.determination_version,
        "requested_verification_date": request.requested_verification_date,
        "requested_scope": request.requested_scope,
    }


def _verification_wire(verification: RepairVerification) -> JsonDict:
    return {
        "verification_id": verification.verification_id,
        "version": verification.version,
        "prior_version": verification.prior_version,
        "status": verification.status,
        "void_reason": verification.void_reason,
        "verification_request_id": verification.verification_request_id,
        "verification_request_version": verification.verification_request_version,
        "dam_id": verification.dam_id,
        "deficiency_id": verification.deficiency_id,
        "completion_id": verification.completion_id,
        "completion_version": verification.completion_version,
        "verification_date": verification.verification_date,
        "verification_result": verification.verification_result,
        "post_repair_seepage_gpm": verification.post_repair_seepage_gpm,
        "recommendation": verification.recommendation,
    }


# --------------------------------------------------------------------------------------------
# Versioned-collection helpers
# --------------------------------------------------------------------------------------------


def _row_key(business_id: str, version: int) -> str:
    return f"{business_id}#{version}"


def _versions_of(rows, id_field: str, business_id: str) -> List:
    return sorted(
        [row for row in rows.values() if getattr(row, id_field) == business_id],
        key=lambda row: row.version,
    )


def _current_of(rows, id_field: str, business_id: str):
    versions = _versions_of(rows, id_field, business_id)
    return versions[-1] if versions else None


def _version_row(rows, id_field: str, business_id: str, version: int):
    for row in rows.values():
        if getattr(row, id_field) == business_id and row.version == version:
            return row
    return None


def _dam_reference(cfg: CottonwoodEngineeringState) -> DamProjectReference:
    reference = cfg.dam_references.get(DAM_ID)
    if reference is None:
        raise _Refusal(
            "INVALID_STATE",
            f"dam project reference {DAM_ID} is missing from state.",
            "dam_id",
        )
    return reference


def _check_incoming_version(
    rows,
    id_field: str,
    business_id: str,
    version: int,
    prior_version: Optional[int],
    status: str,
    void_reason: Optional[str],
    label: str,
) -> None:
    if version == 1:
        if prior_version is not None:
            raise _Refusal(
                "INVALID_VERSION",
                f"version 1 of {label} {business_id} must have prior_version null, got {prior_version!r}.",
                "prior_version",
            )
        if status != "FINAL":
            raise _Refusal(
                "INVALID_VERSION",
                f"version 1 of {label} {business_id} must be FINAL, got {status!r}.",
                "status",
            )
        if void_reason is not None:
            raise _Refusal(
                "INVALID_VERSION",
                f"version 1 of {label} {business_id} must have void_reason null.",
                "void_reason",
            )
        return

    if prior_version != version - 1:
        raise _Refusal(
            "INVALID_VERSION",
            f"version {version} of {label} {business_id} must name prior_version {version - 1}, got {prior_version!r}.",
            "prior_version",
        )
    if status == "FINAL":
        raise _Refusal(
            "INVALID_VERSION",
            f"version {version} of {label} {business_id} must be CORRECTED or VOID, never FINAL.",
            "status",
        )
    predecessor = _version_row(rows, id_field, business_id, version - 1)
    if predecessor is None:
        raise _Refusal(
            "MISSING_PREDECESSOR",
            f"version {version} of {label} {business_id} names prior_version {version - 1}, which has not been received.",
            "prior_version",
        )
    current = _current_of(rows, id_field, business_id)
    if current is None or current.version != version - 1:
        held = current.version if current is not None else None
        raise _Refusal(
            "STALE_PREDECESSOR",
            f"version {version} of {label} {business_id} must replace the current version {version - 1}; current held version is {held}.",
            "prior_version",
        )
    if status == "VOID":
        if void_reason is None or not str(void_reason).strip():
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"a VOID version of {label} {business_id} requires a non-empty void_reason.",
                "void_reason",
            )
    elif void_reason is not None:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"void_reason must be null for a CORRECTED version of {label} {business_id}.",
            "void_reason",
        )


def _validate_findings(value, field: str = "findings") -> List[Finding]:
    if not isinstance(value, list):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an array of finding objects.", field)
    expected = {"finding_code", "station", "description", "condition_rating"}
    findings: List[Finding] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise _Refusal("INVALID_ARGUMENT", f"{field}[{index}] must be an object.", field)
        keys = set(item.keys())
        missing = sorted(expected - keys)
        extra = sorted(keys - expected)
        if missing:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field}[{index}] is missing required key(s): {', '.join(missing)}.",
                field,
            )
        if extra:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field}[{index}] has unexpected key(s): {', '.join(extra)}.",
                field,
            )
        code = _require_choice(item["finding_code"], f"{field}[{index}].finding_code", _FINDING_CODES)
        station = _require_text(item["station"], f"{field}[{index}].station")
        description = _require_text(item["description"], f"{field}[{index}].description")
        rating = _require_int(item["condition_rating"], f"{field}[{index}].condition_rating", 1)
        if rating > 5:
            raise _Refusal(
                "INVALID_ARGUMENT",
                f"{field}[{index}].condition_rating must be between 1 and 5.",
                field,
            )
        findings.append(
            Finding(
                finding_code=code,
                station=station,
                description=description,
                condition_rating=rating,
            )
        )
    return findings


# --------------------------------------------------------------------------------------------
# Staleness and deficiency-status derivation
# --------------------------------------------------------------------------------------------


def _report_withdrawal_reason(cfg: CottonwoodEngineeringState, report_id: str) -> Optional[str]:
    """Return a reason when the cited report business ID is currently withdrawn (its highest version is VOID)."""
    current = _current_of(cfg.inspection_reports, "report_id", report_id)
    if current is None:
        return f"cited report {report_id} is not held"
    if current.status == "VOID":
        return (
            f"cited report {report_id} is withdrawn: its current version {current.version} is VOID "
            f"({current.void_reason}); dependents stay stale until a later non-VOID version is received"
        )
    return None


def _assessment_stale(cfg: CottonwoodEngineeringState, assessment: EngineeringAssessment) -> Optional[str]:
    report = _version_row(cfg.inspection_reports, "report_id", assessment.report_id, assessment.report_version)
    if report is None:
        return f"cited report {assessment.report_id} version {assessment.report_version} is not held"
    if report.status == "VOID":
        return f"cited report {assessment.report_id} version {assessment.report_version} is VOID"
    withdrawn = _report_withdrawal_reason(cfg, assessment.report_id)
    if withdrawn is not None:
        return withdrawn
    deficiency = cfg.deficiencies.get(assessment.deficiency_id)
    if deficiency is None:
        return f"cited deficiency {assessment.deficiency_id} is not held"
    if deficiency.status == "VOID":
        return f"cited deficiency {assessment.deficiency_id} is VOID"
    for finding_index in deficiency.finding_indices:
        if not _has_assessment_evidence(cfg, deficiency, assessment.report_id, assessment.report_version, finding_index):
            return f"no current ASSESSMENT evidence for finding index {finding_index} of deficiency {deficiency.deficiency_id}"
    return None


def _has_assessment_evidence(
    cfg: CottonwoodEngineeringState,
    deficiency: DeficiencyRegisterEntry,
    report_id: str,
    report_version: int,
    finding_index: int,
) -> bool:
    for evidence in cfg.evaluation_evidence.values():
        if (
            evidence.purpose == "ASSESSMENT"
            and not evidence.voided
            and evidence.deficiency_id == deficiency.deficiency_id
            and evidence.report_id == report_id
            and evidence.report_version == report_version
            and evidence.finding_index == finding_index
        ):
            return True
    return False


def _verification_evidence(
    cfg: CottonwoodEngineeringState,
    request: ReceivedVerificationRequest,
    deficiency_id: str,
    verification_date: date,
) -> List[EvaluationEvidence]:
    start = _parse_date(request.requested_verification_date, "requested_verification_date")
    rows = [
        evidence
        for evidence in cfg.evaluation_evidence.values()
        if evidence.purpose == "VERIFICATION"
        and not evidence.voided
        and evidence.deficiency_id == deficiency_id
        and evidence.verification_request_id == request.verification_request_id
        and evidence.verification_request_version == request.version
        and start <= _parse_date(evidence.observation_date, "observation_date") <= verification_date
    ]
    rows.sort(key=lambda evidence: (evidence.observation_date, evidence.evidence_id))
    return rows


def _verification_stale(cfg: CottonwoodEngineeringState, verification: RepairVerification) -> Optional[str]:
    request = _version_row(
        cfg.verification_requests,
        "verification_request_id",
        verification.verification_request_id,
        verification.verification_request_version,
    )
    if request is None:
        return (
            f"cited verification request {verification.verification_request_id} "
            f"version {verification.verification_request_version} is not held"
        )
    if request.status == "VOID":
        return (
            f"cited verification request {verification.verification_request_id} "
            f"version {verification.verification_request_version} is VOID"
        )
    current = _current_of(cfg.verification_requests, "verification_request_id", request.verification_request_id)
    if current is None or current.version != request.version:
        held = current.version if current is not None else None
        return (
            f"cited verification request {request.verification_request_id} version {request.version} is no longer "
            f"current (current version is {held})"
        )
    deficiency = cfg.deficiencies.get(verification.deficiency_id)
    if deficiency is None:
        return f"cited deficiency {verification.deficiency_id} is not held"
    if deficiency.status == "VOID":
        return f"cited deficiency {verification.deficiency_id} is VOID"
    if verification.verification_result == "DEFICIENCY_REPAIRED":
        rows = _verification_evidence(
            cfg, request, verification.deficiency_id, _parse_date(verification.verification_date, "verification_date")
        )
        if not rows:
            return (
                f"no current VERIFICATION evidence dated between {request.requested_verification_date} and "
                f"{verification.verification_date}"
            )
        for evidence in rows:
            if evidence.sediment_observed:
                return f"verification evidence {evidence.evidence_id} records sediment in the seepage"
            if evidence.seepage_gpm is None:
                return f"verification evidence {evidence.evidence_id} has no measured seepage reading"
    return None


def _has_current_request(cfg: CottonwoodEngineeringState, deficiency_id: str) -> bool:
    for request_id in sorted({row.verification_request_id for row in cfg.verification_requests.values()}):
        current = _current_of(cfg.verification_requests, "verification_request_id", request_id)
        if current is None or current.status == "VOID":
            continue
        if current.deficiency_id == deficiency_id:
            return True
    return False


def _recompute_deficiency(cfg: CottonwoodEngineeringState, deficiency_id: str) -> None:
    deficiency = cfg.deficiencies.get(deficiency_id)
    if deficiency is None or deficiency.status == "VOID":
        return

    best_assessment: Optional[EngineeringAssessment] = None
    for assessment_id in sorted({row.assessment_id for row in cfg.engineering_assessments.values()}):
        current = _current_of(cfg.engineering_assessments, "assessment_id", assessment_id)
        if current is None or current.status == "VOID":
            continue
        if current.deficiency_id != deficiency_id:
            continue
        if _assessment_stale(cfg, current) is not None:
            continue
        if best_assessment is None or (current.assessment_date, current.version) > (
            best_assessment.assessment_date,
            best_assessment.version,
        ):
            best_assessment = current

    best_verification: Optional[RepairVerification] = None
    for verification_id in sorted({row.verification_id for row in cfg.repair_verifications.values()}):
        current = _current_of(cfg.repair_verifications, "verification_id", verification_id)
        if current is None or current.status == "VOID":
            continue
        if current.deficiency_id != deficiency_id:
            continue
        if _verification_stale(cfg, current) is not None:
            continue
        if best_verification is None or (current.verification_date, current.version) > (
            best_verification.verification_date,
            best_verification.version,
        ):
            best_verification = current

    deficiency.governing_assessment_id = best_assessment.assessment_id if best_assessment else None
    deficiency.governing_assessment_version = best_assessment.version if best_assessment else None
    deficiency.governing_verification_id = best_verification.verification_id if best_verification else None
    deficiency.governing_verification_version = best_verification.version if best_verification else None
    if best_assessment is not None:
        deficiency.potential_failure_mode = best_assessment.potential_failure_mode
        deficiency.deficiency_rating = best_assessment.deficiency_rating

    if best_verification is not None:
        deficiency.status = (
            "VERIFIED" if best_verification.verification_result == "DEFICIENCY_REPAIRED" else "VERIFIED_INCOMPLETE"
        )
    elif _has_current_request(cfg, deficiency_id):
        deficiency.status = "VERIFICATION_REQUESTED"
    elif best_assessment is not None:
        deficiency.status = "REPAIR_RECOMMENDED" if best_assessment.recommended_action != "MONITOR" else "EVALUATED"
    elif all(
        _has_assessment_evidence(
            cfg, deficiency, deficiency.report_id, deficiency.report_version, finding_index
        )
        for finding_index in deficiency.finding_indices
    ) and deficiency.finding_indices:
        deficiency.status = "EVALUATED"
    else:
        deficiency.status = "OPEN"


def _recompute_all_deficiencies(cfg: CottonwoodEngineeringState) -> None:
    for deficiency_id in sorted(cfg.deficiencies.keys()):
        _recompute_deficiency(cfg, deficiency_id)


# --------------------------------------------------------------------------------------------
# ID allocation
# --------------------------------------------------------------------------------------------


def _allocate_deficiency_id(cfg: CottonwoodEngineeringState) -> str:
    year = _denver_today(cfg.current_time).year
    taken = set(cfg.deficiencies.keys())
    for evidence in cfg.evaluation_evidence.values():
        taken.add(evidence.deficiency_id)
    for request in cfg.verification_requests.values():
        taken.add(request.deficiency_id)
    for verification in cfg.repair_verifications.values():
        taken.add(verification.deficiency_id)
    sequence = cfg.deficiency_seq
    while True:
        sequence += 1
        candidate = f"OD-{year}-{sequence:02d}"
        if candidate not in taken:
            break
    cfg.deficiency_seq = sequence
    return candidate


def _allocate_evidence_id(cfg: CottonwoodEngineeringState) -> str:
    taken = set(cfg.evaluation_evidence.keys())
    sequence = cfg.evidence_seq
    while True:
        sequence += 1
        candidate = f"EE-{sequence:04d}"
        if candidate not in taken:
            break
    cfg.evidence_seq = sequence
    return candidate


def _allocate_draft_id(cfg: CottonwoodEngineeringState) -> str:
    taken = set(cfg.assessment_drafts.keys())
    sequence = cfg.draft_seq
    while True:
        sequence += 1
        candidate = f"AD-{sequence:04d}"
        if candidate not in taken:
            break
    cfg.draft_seq = sequence
    return candidate


def _allocate_assessment_id(cfg: CottonwoodEngineeringState) -> str:
    year = _denver_today(cfg.current_time).year
    taken = {row.assessment_id for row in cfg.engineering_assessments.values()}
    for deficiency in cfg.deficiencies.values():
        if deficiency.governing_assessment_id:
            taken.add(deficiency.governing_assessment_id)
    sequence = cfg.assessment_seq
    while True:
        sequence += 1
        candidate = f"EA-{year}-{sequence:04d}"
        if candidate not in taken:
            break
    cfg.assessment_seq = sequence
    return candidate


def _allocate_verification_id(cfg: CottonwoodEngineeringState) -> str:
    year = _denver_today(cfg.current_time).year
    taken = {row.verification_id for row in cfg.repair_verifications.values()}
    for deficiency in cfg.deficiencies.values():
        if deficiency.governing_verification_id:
            taken.add(deficiency.governing_verification_id)
    sequence = cfg.verification_seq
    while True:
        sequence += 1
        candidate = f"EV-{year}-{sequence:04d}"
        if candidate not in taken:
            break
    cfg.verification_seq = sequence
    return candidate


# --------------------------------------------------------------------------------------------
# Shared gate helpers
# --------------------------------------------------------------------------------------------


def _check_pool_bounds(cfg: CottonwoodEngineeringState, value: Optional[float], field: str) -> Optional[float]:
    if value is None:
        return None
    reference = _dam_reference(cfg)
    number = _require_number(value, field)
    if number <= 0:
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be greater than zero when a restriction applies.", field)
    if number > reference.normal_operating_pool_ft:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must not exceed the normal operating pool of {reference.normal_operating_pool_ft} ft.",
            field,
        )
    if number >= reference.spillway_crest_elevation_ft:
        raise _Refusal(
            "INVALID_ARGUMENT",
            f"{field} must be below the spillway crest of {reference.spillway_crest_elevation_ft} ft.",
            field,
        )
    return number


def _draft_eligibility(cfg: CottonwoodEngineeringState, draft: AssessmentDraft) -> List[str]:
    reasons: List[str] = []
    if draft.discarded:
        reasons.append("draft is discarded")
    if draft.exported:
        reasons.append("draft is already exported")

    report = _version_row(cfg.inspection_reports, "report_id", draft.report_id, draft.report_version)
    if report is None:
        reasons.append(f"cited report {draft.report_id} version {draft.report_version} is not held")
    else:
        if report.status == "VOID":
            reasons.append(f"cited report {draft.report_id} version {draft.report_version} is VOID")
        else:
            withdrawn = _report_withdrawal_reason(cfg, draft.report_id)
            if withdrawn is not None:
                reasons.append(withdrawn)
        current = _current_of(cfg.inspection_reports, "report_id", draft.report_id)
        if draft.action == "ISSUE" and (current is None or current.version != draft.report_version):
            held = current.version if current is not None else None
            reasons.append(
                f"cited report version {draft.report_version} is not the current received version of "
                f"{draft.report_id} (current version is {held})"
            )

    deficiency = cfg.deficiencies.get(draft.deficiency_id)
    if deficiency is None:
        reasons.append(f"deficiency {draft.deficiency_id} is not held")
    elif deficiency.status == "VOID":
        reasons.append(f"deficiency {draft.deficiency_id} is VOID")
    elif deficiency.report_id != draft.report_id or deficiency.report_version != draft.report_version:
        reasons.append(
            f"deficiency {draft.deficiency_id} cites report {deficiency.report_id} version "
            f"{deficiency.report_version}, not {draft.report_id} version {draft.report_version}"
        )
    else:
        for finding_index in deficiency.finding_indices:
            if not _has_assessment_evidence(
                cfg, deficiency, draft.report_id, draft.report_version, finding_index
            ):
                reasons.append(
                    f"no current ASSESSMENT evidence for finding index {finding_index} of deficiency "
                    f"{draft.deficiency_id}"
                )

    if not 1 <= draft.deficiency_rating <= 5:
        reasons.append("deficiency_rating must be between 1 and 5")
    if draft.recommended_action not in _ACTIONS:
        reasons.append("recommended_action must be MONITOR, PRESSURE_GROUT, FILTER_DIAPHRAGM or SLOPE_REPAIR")
    assessment_day = _parse_date(draft.assessment_date, "assessment_date")
    today = _denver_today(cfg.current_time)
    if assessment_day > today:
        reasons.append(f"assessment_date {draft.assessment_date} is after the current date {today.isoformat()}")
    if report is not None and assessment_day < _parse_date(report.report_date, "report_date"):
        reasons.append(f"assessment_date {draft.assessment_date} is before report_date {report.report_date}")
    if _parse_date(draft.required_action_by, "required_action_by") < assessment_day:
        reasons.append("required_action_by must not be earlier than assessment_date")
    if draft.interim_pool_restriction_ft is not None:
        reference = cfg.dam_references.get(DAM_ID)
        if reference is not None:
            value = draft.interim_pool_restriction_ft
            if value <= 0 or value > reference.normal_operating_pool_ft or value >= reference.spillway_crest_elevation_ft:
                reasons.append(
                    f"interim_pool_restriction_ft {value} must be above zero, at most "
                    f"{reference.normal_operating_pool_ft} ft and below {reference.spillway_crest_elevation_ft} ft"
                )

    if draft.action == "CORRECTION":
        base = _current_of(cfg.engineering_assessments, "assessment_id", draft.assessment_id or "")
        if base is None:
            reasons.append(f"base assessment {draft.assessment_id} is not held")
        elif base.status == "VOID":
            reasons.append(f"base assessment {draft.assessment_id} current version {base.version} is VOID")
        elif base.version != draft.base_version:
            reasons.append(
                f"base assessment {draft.assessment_id} version {base.version} is current, not {draft.base_version}"
            )
        else:
            stale = _assessment_stale(cfg, base)
            if stale is not None:
                reasons.append(f"base assessment {draft.assessment_id} is stale ({stale}) and may only be voided")
    return reasons


def _verification_gate(
    cfg: CottonwoodEngineeringState,
    request: ReceivedVerificationRequest,
    verification_day: date,
    result: str,
):
    reasons: List[str] = []
    deficiency = cfg.deficiencies.get(request.deficiency_id)
    if deficiency is None:
        reasons.append(f"cited deficiency {request.deficiency_id} is not held")
    elif deficiency.status == "VOID":
        reasons.append(f"cited deficiency {request.deficiency_id} is VOID")

    requested_day = _parse_date(request.requested_verification_date, "requested_verification_date")
    if verification_day < requested_day:
        reasons.append(
            f"verification_date must not be before requested_verification_date {request.requested_verification_date}"
        )
    today = _denver_today(cfg.current_time)
    if verification_day > today:
        reasons.append(f"verification_date must not be after the current date {today.isoformat()}")
    current = _current_of(cfg.verification_requests, "verification_request_id", request.verification_request_id)
    if current is None or current.version != request.version:
        held = current.version if current is not None else None
        reasons.append(
            f"verification request {request.verification_request_id} version {request.version} is not the current "
            f"received version (current version is {held})"
        )

    rows = _verification_evidence(cfg, request, request.deficiency_id, verification_day)
    if not rows:
        reasons.append(
            f"no current VERIFICATION evidence dated between {request.requested_verification_date} and "
            f"{verification_day.isoformat()} for deficiency {request.deficiency_id}"
        )
    elif result == "DEFICIENCY_REPAIRED":
        for evidence in rows:
            if evidence.sediment_observed:
                reasons.append(f"verification evidence {evidence.evidence_id} records sediment in the seepage")
            if evidence.seepage_gpm is None:
                reasons.append(f"verification evidence {evidence.evidence_id} has no measured seepage reading")
    derived = rows[-1].seepage_gpm if rows else None
    return reasons, derived


# --------------------------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/dam_references",
        "/inspection_reports",
        "/deficiencies",
        "/evaluation_evidence",
        "/assessment_drafts",
        "/engineering_assessments",
        "/verification_requests",
        "/repair_verifications",
    ],
    "advance": [],
    "protected": [],
    "collections": {
        "/dam_references": {"key": "dam_id"},
        "/deficiencies": {
            "key": "deficiency_id",
            "counter": "/deficiency_seq",
            "counter_pattern": r"^OD-\d{4}-(\d+)$",
            "counter_offset": 0,
        },
        "/evaluation_evidence": {
            "key": "evidence_id",
            "counter": "/evidence_seq",
            "counter_pattern": r"^EE-(\d+)$",
            "counter_offset": 0,
        },
        "/assessment_drafts": {
            "key": "draft_id",
            "counter": "/draft_seq",
            "counter_pattern": r"^AD-(\d+)$",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain links a Seed/Advance author could break. Never mutates its inputs."""

    reports = after.get("inspection_reports") or {}
    deficiencies = after.get("deficiencies") or {}
    evidence_rows = after.get("evaluation_evidence") or {}
    drafts = after.get("assessment_drafts") or {}
    assessments = after.get("engineering_assessments") or {}
    requests = after.get("verification_requests") or {}
    verifications = after.get("repair_verifications") or {}

    def find_version(rows, id_field, business_id, version):
        for key in sorted(rows.keys()):
            row = rows[key]
            if row.get(id_field) == business_id and row.get("version") == version:
                return row
        return None

    for key in sorted(deficiencies.keys()):
        entry = deficiencies[key]
        deficiency_id = entry.get("deficiency_id")
        report = find_version(reports, "report_id", entry.get("report_id"), entry.get("report_version"))
        if report is None:
            raise ValueError(
                f"deficiency {deficiency_id} cites report {entry.get('report_id')} version "
                f"{entry.get('report_version')}, which is not held; create the received report version first"
            )
        findings = report.get("findings") or []
        codes: List[str] = []
        for index in entry.get("finding_indices") or []:
            if not isinstance(index, int) or isinstance(index, bool) or index < 0 or index >= len(findings):
                raise ValueError(
                    f"deficiency {deficiency_id} finding index {index!r} is out of range for report "
                    f"{entry.get('report_id')} version {entry.get('report_version')} with {len(findings)} findings"
                )
            codes.append(findings[index].get("finding_code"))
        if codes != list(entry.get("finding_codes") or []):
            raise ValueError(
                f"deficiency {deficiency_id} finding_codes {entry.get('finding_codes')} do not match the cited "
                f"report findings {codes}"
            )
        if not 1 <= int(entry.get("deficiency_rating", 0)) <= 5:
            raise ValueError(f"deficiency {deficiency_id} deficiency_rating must be between 1 and 5")

    for key in sorted(evidence_rows.keys()):
        row = evidence_rows[key]
        if row.get("deficiency_id") not in deficiencies:
            raise ValueError(
                f"evidence {row.get('evidence_id')} references deficiency {row.get('deficiency_id')}, "
                f"which is not in the deficiency register; add the deficiency first"
            )

    for key in sorted(drafts.keys()):
        row = drafts[key]
        if row.get("deficiency_id") and row.get("deficiency_id") not in deficiencies:
            raise ValueError(
                f"draft {row.get('draft_id')} references deficiency {row.get('deficiency_id')}, "
                f"which is not in the deficiency register; add the deficiency first"
            )

    for key in sorted(assessments.keys()):
        row = assessments[key]
        deficiency = deficiencies.get(row.get("deficiency_id"))
        if deficiency is None:
            raise ValueError(
                f"assessment {row.get('assessment_id')} version {row.get('version')} cites deficiency "
                f"{row.get('deficiency_id')}, which is not in the deficiency register"
            )
        if row.get("report_id") != deficiency.get("report_id") or row.get("report_version") != deficiency.get(
            "report_version"
        ):
            raise ValueError(
                f"assessment {row.get('assessment_id')} version {row.get('version')} cites report "
                f"{row.get('report_id')} version {row.get('report_version')}, but deficiency "
                f"{deficiency.get('deficiency_id')} cites report {deficiency.get('report_id')} version "
                f"{deficiency.get('report_version')}"
            )

    for key in sorted(verifications.keys()):
        row = verifications[key]
        if row.get("deficiency_id") not in deficiencies:
            raise ValueError(
                f"verification {row.get('verification_id')} version {row.get('version')} cites deficiency "
                f"{row.get('deficiency_id')}, which is not in the deficiency register"
            )
        request = find_version(
            requests,
            "verification_request_id",
            row.get("verification_request_id"),
            row.get("verification_request_version"),
        )
        if request is None:
            raise ValueError(
                f"verification {row.get('verification_id')} version {row.get('version')} cites verification request "
                f"{row.get('verification_request_id')} version {row.get('verification_request_version')}, "
                f"which is not held; import the request version first"
            )


# --------------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------------


DateText = Annotated[str, Field(json_schema_extra={"format": "date"})]
FindingsInput = List[Dict[str, Union[str, int, float, bool, None]]]


class CottonwoodEngineering:
    """Dam-safety engineer-of-record console for Ocotillo Dam (NM-DS-0142)."""

    def __init__(self, config: dict):
        self.config = CottonwoodEngineeringState(**config)

    def _install(self, cfg: CottonwoodEngineeringState) -> None:
        self.config = CottonwoodEngineeringState(**cfg.model_dump())

    # ---------------------------------------------------------------- inspection reports ----

    @tool
    def import_inspection_report(
        self,
        report_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        work_order_id: str,
        work_order_version: int,
        dam_id: str,
        inspection_date: DateText,
        pool_elevation_ft: float,
        visibility_ft: float,
        findings: FindingsInput,
        deficiency_recommended: bool,
        report_date: DateText,
        prepared_by: str,
    ) -> JsonDict:
        """Receive one version of Stillwater Diving's underwater inspection report.

        Stores the wire values verbatim; the highest version of a report_id is current, and a VOID
        version remains readable but can no longer support a new deficiency or assessment.

        Args:
            report_id: Stillwater Diving business ID such as UW-2026-0007.
            version: Integer >=1 counting versions of this report_id.
            prior_version: Null on version 1; otherwise the version being replaced (version-1).
            status: FINAL on version 1, CORRECTED or VOID on later versions.
            void_reason: Null unless status is VOID, then a non-empty withdrawal reason.
            work_order_id: Cited inspection work order ID, held by the district and the diver.
            work_order_version: Cited inspection work order version.
            dam_id: Must be NM-DS-0142.
            inspection_date: Inspection calendar date in America/Denver (YYYY-MM-DD).
            pool_elevation_ft: Pool elevation at inspection in decimal feet NAVD88.
            visibility_ft: Underwater visibility in decimal feet, >= 0.
            findings: Array of objects with finding_code, station, description and condition_rating 1-5.
            deficiency_recommended: Producer's recommendation flag.
            report_date: Calendar report date in America/Denver, not before inspection_date.
            prepared_by: Producer prepared-by text.

        Returns:
            The stored wire record with every key, or an error envelope with code DUPLICATE_IMPORT,
            VERSION_CONFLICT, MISSING_PREDECESSOR or INVALID_ARGUMENT when the version is refused.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            report_id = _require_text(report_id, "report_id")
            version = _require_int(version, "version", 1)
            prior_version = None if prior_version is None else _require_int(prior_version, "prior_version", 1)
            status = _require_choice(status, "status", _STATUSES)
            if void_reason is not None:
                void_reason = _require_text(void_reason, "void_reason")
            work_order_id = _require_text(work_order_id, "work_order_id")
            work_order_version = _require_int(work_order_version, "work_order_version", 1)
            dam_id = _require_text(dam_id, "dam_id")
            if dam_id != DAM_ID:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"dam_id must be {DAM_ID}; this console only handles Ocotillo Dam.",
                    "dam_id",
                )
            inspection_day = _parse_date(inspection_date, "inspection_date")
            report_day = _parse_date(report_date, "report_date")
            pool = _require_number(pool_elevation_ft, "pool_elevation_ft")
            visibility = _require_number(visibility_ft, "visibility_ft")
            if visibility < 0:
                raise _Refusal("INVALID_ARGUMENT", "visibility_ft must be >= 0.", "visibility_ft")
            parsed_findings = _validate_findings(findings)
            deficiency_recommended = _require_bool(deficiency_recommended, "deficiency_recommended")
            prepared_by = _require_text(prepared_by, "prepared_by")
            if inspection_day > report_day:
                raise _Refusal(
                    "INVALID_DATE",
                    f"inspection_date {inspection_date} must not be after report_date {report_date}.",
                    "inspection_date",
                )
            today = _denver_today(cfg.current_time)
            if report_day > today:
                raise _Refusal(
                    "INVALID_DATE",
                    f"report_date {report_date} is after the current date {today.isoformat()} in {TIME_ZONE}.",
                    "report_date",
                )

            record = ReceivedInspectionReport(
                report_id=report_id,
                version=version,
                prior_version=prior_version,
                status=status,
                void_reason=void_reason,
                work_order_id=work_order_id,
                work_order_version=work_order_version,
                dam_id=dam_id,
                inspection_date=inspection_date,
                pool_elevation_ft=pool,
                visibility_ft=visibility,
                findings=parsed_findings,
                deficiency_recommended=deficiency_recommended,
                report_date=report_date,
                prepared_by=prepared_by,
            )
            key = _row_key(report_id, version)
            existing = cfg.inspection_reports.get(key)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Inspection report {report_id} version {version} already imported.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Inspection report {report_id} version {version} is already held with different values; "
                    f"a reissue must carry a new version number.",
                    "version",
                )
            _check_incoming_version(
                cfg.inspection_reports, "report_id", report_id, version, prior_version, status, void_reason,
                "inspection report",
            )
            cfg.inspection_reports[key] = record
            _recompute_all_deficiencies(cfg)
            self._install(cfg)
            return _report_wire(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_inspection_reports(
        self,
        report_id: Optional[str] = None,
        current_only: bool = False,
        eligible_only: bool = False,
    ) -> JsonDict:
        """List received inspection report versions, including VOID versions and their void reasons.

        Args:
            report_id: Optional business ID filter.
            current_only: When true, return only the highest version of each report_id.
            eligible_only: When true, return only current versions whose status is not VOID.

        Returns:
            An object with reports (every matching version, self-describing by report_id and version) and
            current_versions mapping each report_id to its highest received version.
        """
        try:
            cfg = self.config
            current_only = _optional_bool(current_only, False)
            eligible_only = _optional_bool(eligible_only, False)
            if report_id is not None:
                report_id = _require_text(report_id, "report_id")
            rows = list(cfg.inspection_reports.values())
            if report_id is not None:
                rows = [row for row in rows if row.report_id == report_id]
            rows.sort(key=lambda row: (row.report_id, row.version))
            current_versions: Dict[str, int] = {}
            for row in rows:
                if row.report_id not in current_versions or row.version > current_versions[row.report_id]:
                    current_versions[row.report_id] = row.version
            if current_only or eligible_only:
                rows = [row for row in rows if row.version == current_versions.get(row.report_id)]
            if eligible_only:
                rows = [row for row in rows if row.status != "VOID"]
            return {
                "reports": [_report_wire(row) for row in rows],
                "current_versions": current_versions,
            }
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------------------------------------------- dam reference ----

    @tool
    def get_dam_reference(self) -> JsonDict:
        """Read the seeded Ocotillo Dam project reference, design-basis statements and pool bounds.

        Returns:
            The single NM-DS-0142 reference row with geometry, datum, time zone, spillway crest and normal
            operating pool elevations used by the assessment and verification gates.
        """
        try:
            cfg = self.config
            reference = _dam_reference(cfg)
            return dict(reference.model_dump())
        except _Refusal as refusal:
            return refusal.payload

    # --------------------------------------------------------------------- deficiencies ----

    @tool
    def create_deficiency(
        self,
        dam_id: str,
        report_id: str,
        report_version: int,
        finding_indices: List[int],
        potential_failure_mode: str,
        deficiency_rating: int,
    ) -> JsonDict:
        """Allocate an engineer-owned deficiency_id from findings of the current inspection report.

        Args:
            dam_id: Must be NM-DS-0142.
            report_id: Current received inspection report ID.
            report_version: Current received report version; must be the highest non-VOID version.
            finding_indices: Non-empty array of zero-based indices into that report's findings.
            potential_failure_mode: Initial free-text failure mechanism, non-empty.
            deficiency_rating: Initial 1-5 safety significance rating (1 = none, 5 = potentially unsafe).

        Returns:
            The deficiency register record with its new OD-YYYY-NN ID, copied finding codes and status OPEN,
            or an error envelope when the report version or the finding selection is refused.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            dam_id = _require_text(dam_id, "dam_id")
            if dam_id != DAM_ID:
                raise _Refusal("INVALID_ARGUMENT", f"dam_id must be {DAM_ID}.", "dam_id")
            report_id = _require_text(report_id, "report_id")
            report_version = _require_int(report_version, "report_version", 1)
            if not isinstance(finding_indices, list) or not finding_indices:
                raise _Refusal("INVALID_ARGUMENT", "finding_indices must be a non-empty array of integers.", "finding_indices")
            indices: List[int] = []
            for position, value in enumerate(finding_indices):
                index = _require_int(value, f"finding_indices[{position}]", 0)
                if index in indices:
                    raise _Refusal(
                        "DUPLICATE_FINDING_INDEX",
                        f"finding index {index} is listed more than once.",
                        "finding_indices",
                    )
                indices.append(index)
            potential_failure_mode = _require_text(potential_failure_mode, "potential_failure_mode")
            deficiency_rating = _require_int(deficiency_rating, "deficiency_rating", 1)
            if deficiency_rating > 5:
                raise _Refusal("INVALID_ARGUMENT", "deficiency_rating must be between 1 and 5.", "deficiency_rating")

            report = _version_row(cfg.inspection_reports, "report_id", report_id, report_version)
            if report is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"inspection report {report_id} version {report_version} has not been received.",
                    "report_version",
                )
            current = _current_of(cfg.inspection_reports, "report_id", report_id)
            if current is None or current.version != report_version:
                held = current.version if current is not None else None
                raise _Refusal(
                    "INVALID_STATE",
                    f"inspection report {report_id} version {report_version} is not current; current version is {held}.",
                    "report_version",
                )
            if report.status == "VOID":
                raise _Refusal(
                    "INVALID_STATE",
                    f"inspection report {report_id} version {report_version} is VOID and cannot support a deficiency.",
                    "report_id",
                )
            for index in indices:
                if index >= len(report.findings):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"finding index {index} is out of range; report {report_id} version {report_version} has "
                        f"{len(report.findings)} findings.",
                        "finding_indices",
                    )
            codes = [report.findings[index].finding_code for index in indices]

            deficiency_id = _allocate_deficiency_id(cfg)
            entry = DeficiencyRegisterEntry(
                deficiency_id=deficiency_id,
                dam_id=dam_id,
                report_id=report_id,
                report_version=report_version,
                finding_indices=indices,
                finding_codes=codes,
                potential_failure_mode=potential_failure_mode,
                deficiency_rating=deficiency_rating,
                status="OPEN",
                void_reason=None,
                governing_assessment_id=None,
                governing_assessment_version=None,
                governing_verification_id=None,
                governing_verification_version=None,
            )
            cfg.deficiencies[deficiency_id] = entry
            _recompute_deficiency(cfg, deficiency_id)
            self._install(cfg)
            return _deficiency_wire(entry)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_deficiency(self, deficiency_id: str, void_reason: str) -> JsonDict:
        """Retire a wrongly identified deficiency while keeping its ID and linked documents readable.

        Args:
            deficiency_id: Deficiency ID to retire.
            void_reason: Non-empty terminal reason; a corrected deficiency needs a new deficiency_id.

        Returns:
            The updated register record with status VOID and the void reason; linked assessments and
            verifications stay readable and are flagged stale by their list tools.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            deficiency_id = _require_text(deficiency_id, "deficiency_id")
            void_reason = _require_text(void_reason, "void_reason")
            entry = cfg.deficiencies.get(deficiency_id)
            if entry is None:
                raise _Refusal("NOT_FOUND", f"deficiency {deficiency_id} is not in the register.", "deficiency_id")
            if entry.status == "VOID":
                raise _Refusal(
                    "INVALID_STATE",
                    f"deficiency {deficiency_id} is already VOID ({entry.void_reason}).",
                    "deficiency_id",
                )
            entry.status = "VOID"
            entry.void_reason = void_reason
            self._install(cfg)
            return _deficiency_wire(entry)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_deficiencies(
        self,
        deficiency_id: Optional[str] = None,
        status: Optional[
            Literal[
                "OPEN",
                "EVALUATED",
                "REPAIR_RECOMMENDED",
                "VERIFICATION_REQUESTED",
                "VERIFIED",
                "VERIFIED_INCOMPLETE",
                "VOID",
            ]
        ] = None,
        include_voided: bool = True,
    ) -> JsonDict:
        """Read the deficiency register with workflow status, governing document IDs and void history.

        Args:
            deficiency_id: Optional business ID filter.
            status: Optional status filter from the register vocabulary.
            include_voided: When false, omit VOID records; defaults to true.

        Returns:
            An object with deficiencies, each carrying its finding selection, current rating and failure mode,
            status, void reason and governing assessment and verification IDs and versions.
        """
        try:
            cfg = self.config
            include_voided = _optional_bool(include_voided, True)
            if deficiency_id is not None:
                deficiency_id = _require_text(deficiency_id, "deficiency_id")
            if status is not None:
                status = _require_choice(status, "status", _DEFICIENCY_STATUSES)
            rows = [cfg.deficiencies[key] for key in sorted(cfg.deficiencies.keys())]
            if deficiency_id is not None:
                rows = [row for row in rows if row.deficiency_id == deficiency_id]
            if status is not None:
                rows = [row for row in rows if row.status == status]
            if not include_voided:
                rows = [row for row in rows if row.status != "VOID"]
            return {"deficiencies": [_deficiency_wire(row) for row in rows]}
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------------------------------------------------- evidence ----

    @tool
    def record_evaluation_evidence(
        self,
        deficiency_id: str,
        purpose: Literal["ASSESSMENT", "VERIFICATION"],
        observation_date: DateText,
        method: Literal[
            "REPORT_REVIEW",
            "SITE_SEEPAGE_OBSERVATION",
            "MEASURED_WEIR_FLOW",
            "VERIFICATION_HOLE_WATER_TEST",
        ],
        sediment_observed: bool,
        observation: str,
        report_id: Optional[str] = None,
        report_version: Optional[int] = None,
        finding_index: Optional[int] = None,
        verification_request_id: Optional[str] = None,
        verification_request_version: Optional[int] = None,
        seepage_gpm: Optional[float] = None,
        pool_elevation_ft: Optional[float] = None,
    ) -> JsonDict:
        """Record a dated workpaper observation supporting a finding evaluation or a repair verification.

        Args:
            deficiency_id: Existing non-VOID deficiency this evidence supports.
            purpose: ASSESSMENT for finding evaluation, VERIFICATION for post-repair evidence.
            observation_date: Calendar date in America/Denver, not after the current date.
            method: REPORT_REVIEW, SITE_SEEPAGE_OBSERVATION, MEASURED_WEIR_FLOW or
                VERIFICATION_HOLE_WATER_TEST.
            sediment_observed: True when sediment or a plume was observed in the seepage.
            observation: Required qualitative observation text.
            report_id: Required for ASSESSMENT; must match the deficiency's cited report ID.
            report_version: Required for ASSESSMENT; must match the deficiency's cited report version.
            finding_index: Required for ASSESSMENT; one of the deficiency's finding indices.
            verification_request_id: Required for VERIFICATION; current request citing this deficiency.
            verification_request_version: Required for VERIFICATION; the current request version.
            seepage_gpm: Observed seepage in decimal gallons per minute; null when not measured.
            pool_elevation_ft: Pool elevation at observation in decimal feet NAVD88; null when unrecorded.

        Returns:
            The stored workpaper row with its EE-NNNN ID and derived station, or an error envelope when the
            purpose, citation, date or deficiency is refused.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            deficiency_id = _require_text(deficiency_id, "deficiency_id")
            purpose = _require_choice(purpose, "purpose", _PURPOSES)
            observation_day = _parse_date(observation_date, "observation_date")
            method = _require_choice(method, "method", _METHODS)
            sediment_observed = _require_bool(sediment_observed, "sediment_observed")
            observation = _require_text(observation, "observation")
            seepage = _optional_number(seepage_gpm, "seepage_gpm")
            if seepage is not None and seepage < 0:
                raise _Refusal("INVALID_ARGUMENT", "seepage_gpm must be >= 0.", "seepage_gpm")
            pool = _optional_number(pool_elevation_ft, "pool_elevation_ft")

            entry = cfg.deficiencies.get(deficiency_id)
            if entry is None:
                raise _Refusal("NOT_FOUND", f"deficiency {deficiency_id} is not in the register.", "deficiency_id")
            if entry.status == "VOID":
                raise _Refusal(
                    "INVALID_STATE", f"deficiency {deficiency_id} is VOID and cannot receive new evidence.", "deficiency_id"
                )
            today = _denver_today(cfg.current_time)
            if observation_day > today:
                raise _Refusal(
                    "INVALID_DATE",
                    f"observation_date {observation_date} is after the current date {today.isoformat()} in {TIME_ZONE}.",
                    "observation_date",
                )

            report_version_value: Optional[int] = None
            finding_index_value: Optional[int] = None
            request_id_value: Optional[str] = None
            request_version_value: Optional[int] = None
            if purpose == "ASSESSMENT":
                if report_id is None:
                    raise _Refusal("INVALID_ARGUMENT", "report_id is required for ASSESSMENT evidence.", "report_id")
                if report_version is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT", "report_version is required for ASSESSMENT evidence.", "report_version"
                    )
                if finding_index is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT", "finding_index is required for ASSESSMENT evidence.", "finding_index"
                    )
                report_id = _require_text(report_id, "report_id")
                report_version_value = _require_int(report_version, "report_version", 1)
                finding_index_value = _require_int(finding_index, "finding_index", 0)
                if report_id != entry.report_id or report_version_value != entry.report_version:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"deficiency {deficiency_id} was characterized from report {entry.report_id} version "
                        f"{entry.report_version}; ASSESSMENT evidence must cite that report version.",
                        "report_id",
                    )
                if finding_index_value not in entry.finding_indices:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"finding_index {finding_index_value} is not one of the finding indices of deficiency "
                        f"{deficiency_id} ({entry.finding_indices}).",
                        "finding_index",
                    )
                report = _version_row(cfg.inspection_reports, "report_id", report_id, report_version_value)
                if report is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"inspection report {report_id} version {report_version_value} has not been received.",
                        "report_version",
                    )
                if report.status == "VOID":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"inspection report {report_id} version {report_version_value} is VOID and cannot support "
                        f"new ASSESSMENT evidence.",
                        "report_version",
                    )
                withdrawn = _report_withdrawal_reason(cfg, report_id)
                if withdrawn is not None:
                    raise _Refusal(
                        "INVALID_STATE",
                        f"ASSESSMENT evidence refused: {withdrawn}.",
                        "report_id",
                    )
            else:
                if verification_request_id is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "verification_request_id is required for VERIFICATION evidence.",
                        "verification_request_id",
                    )
                if verification_request_version is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        "verification_request_version is required for VERIFICATION evidence.",
                        "verification_request_version",
                    )
                request_id_value = _require_text(verification_request_id, "verification_request_id")
                request_version_value = _require_int(verification_request_version, "verification_request_version", 1)
                request = _version_row(cfg.verification_requests, "verification_request_id", request_id_value, request_version_value)
                if request is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"verification request {request_id_value} version {request_version_value} has not been received.",
                        "verification_request_version",
                    )
                current_request = _current_of(cfg.verification_requests, "verification_request_id", request_id_value)
                if current_request is None or current_request.version != request_version_value:
                    held = current_request.version if current_request is not None else None
                    raise _Refusal(
                        "INVALID_STATE",
                        f"verification request {request_id_value} version {request_version_value} is not current; "
                        f"current version is {held}.",
                        "verification_request_version",
                    )
                if request.status == "VOID":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"verification request {request_id_value} version {request_version_value} is VOID.",
                        "verification_request_id",
                    )
                if request.deficiency_id != deficiency_id:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"verification request {request_id_value} version {request_version_value} cites deficiency "
                        f"{request.deficiency_id}, not {deficiency_id}.",
                        "deficiency_id",
                    )
                requested_day = _parse_date(request.requested_verification_date, "requested_verification_date")
                if observation_day < requested_day:
                    raise _Refusal(
                        "INVALID_DATE",
                        f"observation_date must not be before requested_verification_date "
                        f"{request.requested_verification_date}.",
                        "observation_date",
                    )

            station = ""
            report_for_station = _version_row(cfg.inspection_reports, "report_id", entry.report_id, entry.report_version)
            if report_for_station is not None and entry.finding_indices:
                first = entry.finding_indices[0]
                if 0 <= first < len(report_for_station.findings):
                    station = report_for_station.findings[first].station

            evidence_id = _allocate_evidence_id(cfg)
            evidence = EvaluationEvidence(
                evidence_id=evidence_id,
                dam_id=DAM_ID,
                deficiency_id=deficiency_id,
                purpose=purpose,
                report_id=report_id if purpose == "ASSESSMENT" else None,
                report_version=report_version_value,
                finding_index=finding_index_value,
                verification_request_id=request_id_value,
                verification_request_version=request_version_value,
                observation_date=observation_date,
                method=method,
                seepage_gpm=seepage,
                sediment_observed=sediment_observed,
                pool_elevation_ft=pool,
                station=station,
                observation=observation,
                voided=False,
                void_reason=None,
            )
            cfg.evaluation_evidence[evidence_id] = evidence
            _recompute_deficiency(cfg, deficiency_id)
            self._install(cfg)
            return _evidence_wire(evidence)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def void_evaluation_evidence(self, evidence_id: str, void_reason: str) -> JsonDict:
        """Retire a wrong or superseded observation without erasing it, so later work is re-evaluated.

        Args:
            evidence_id: Local workpaper ID to retire.
            void_reason: Non-empty terminal reason for the withdrawal.

        Returns:
            The evidence row with voided true and the stored void reason; assessments or verifications that
            depended on it are re-derived and may become stale.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            evidence_id = _require_text(evidence_id, "evidence_id")
            void_reason = _require_text(void_reason, "void_reason")
            evidence = cfg.evaluation_evidence.get(evidence_id)
            if evidence is None:
                raise _Refusal("NOT_FOUND", f"evidence {evidence_id} is not held.", "evidence_id")
            if evidence.voided:
                raise _Refusal(
                    "INVALID_STATE",
                    f"evidence {evidence_id} is already voided ({evidence.void_reason}).",
                    "evidence_id",
                )
            evidence.voided = True
            evidence.void_reason = void_reason
            _recompute_deficiency(cfg, evidence.deficiency_id)
            self._install(cfg)
            return _evidence_wire(evidence)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_evaluation_evidence(
        self,
        evidence_id: Optional[str] = None,
        deficiency_id: Optional[str] = None,
        purpose: Optional[Literal["ASSESSMENT", "VERIFICATION"]] = None,
        include_voided: bool = True,
    ) -> JsonDict:
        """Read assessment and verification workpaper observations, including voided rows.

        Args:
            evidence_id: Optional workpaper ID filter.
            deficiency_id: Optional deficiency ID filter.
            purpose: Optional ASSESSMENT or VERIFICATION filter.
            include_voided: When false, omit voided rows; defaults to true.

        Returns:
            An object with evidence rows carrying their purpose, citations, method, dates, seepage reading,
            pool elevation, derived station, observation text and void state.
        """
        try:
            cfg = self.config
            include_voided = _optional_bool(include_voided, True)
            if evidence_id is not None:
                evidence_id = _require_text(evidence_id, "evidence_id")
            if deficiency_id is not None:
                deficiency_id = _require_text(deficiency_id, "deficiency_id")
            if purpose is not None:
                purpose = _require_choice(purpose, "purpose", _PURPOSES)
            rows = [cfg.evaluation_evidence[key] for key in sorted(cfg.evaluation_evidence.keys())]
            if evidence_id is not None:
                rows = [row for row in rows if row.evidence_id == evidence_id]
            if deficiency_id is not None:
                rows = [row for row in rows if row.deficiency_id == deficiency_id]
            if purpose is not None:
                rows = [row for row in rows if row.purpose == purpose]
            if not include_voided:
                rows = [row for row in rows if not row.voided]
            return {"evidence": [_evidence_wire(row) for row in rows]}
        except _Refusal as refusal:
            return refusal.payload

    # -------------------------------------------------------------- assessment drafting ----

    @tool
    def create_assessment_draft(
        self,
        corrects_assessment_id: Optional[str] = None,
        report_id: Optional[str] = None,
        report_version: Optional[int] = None,
        deficiency_id: Optional[str] = None,
        deficiency_rating: Optional[int] = None,
        potential_failure_mode: Optional[str] = None,
        recommended_action: Optional[
            Literal["MONITOR", "PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"]
        ] = None,
        required_action_by: Optional[DateText] = None,
        interim_pool_restriction_ft: Optional[Union[float, str]] = _UNSET,
        assessment_date: Optional[DateText] = None,
    ) -> JsonDict:
        """Create an editable unsent draft for a new assessment or a correction of a current one.

        Args:
            corrects_assessment_id: Current assessment ID to correct; omit to start a new assessment.
            report_id: Required for a new draft; the current non-VOID received report ID.
            report_version: Required for a new draft; the current received report version.
            deficiency_id: Required for a new draft; deficiency from create_deficiency citing that report.
            deficiency_rating: Required for a new draft; 1-5 safety significance rating.
            potential_failure_mode: Required for a new draft; free-text failure mechanism.
            recommended_action: Required for a new draft; MONITOR, PRESSURE_GROUT, FILTER_DIAPHRAGM or
                SLOPE_REPAIR.
            required_action_by: Required for a new draft; recommended action date, not before assessment_date.
            interim_pool_restriction_ft: Omit for no restriction (new draft) or to keep the base value
                (correction); otherwise decimal feet NAVD88 above zero, at most the normal operating pool
                (6113.5 ft) and below the spillway crest (6116.0 ft); pass null to clear it.
            assessment_date: Required for a new draft; event date, not before report_date or after today.

        Returns:
            The draft with its AD-NNNN ID, action ISSUE or CORRECTION, and its citation and mutable values;
            no wire record exists until export_engineering_assessment.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            _dam_reference(cfg)
            today = _denver_today(cfg.current_time)

            if corrects_assessment_id is not None:
                corrects_assessment_id = _require_text(corrects_assessment_id, "corrects_assessment_id")
                base = _current_of(cfg.engineering_assessments, "assessment_id", corrects_assessment_id)
                if base is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"assessment {corrects_assessment_id} is not held.",
                        "corrects_assessment_id",
                    )
                if base.status == "VOID":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"assessment {corrects_assessment_id} current version {base.version} is VOID and cannot be "
                        f"corrected; issue a new assessment ID.",
                        "corrects_assessment_id",
                    )
                stale = _assessment_stale(cfg, base)
                if stale is not None:
                    raise _Refusal(
                        "INVALID_STATE",
                        f"assessment {corrects_assessment_id} version {base.version} is stale ({stale}) and may only "
                        f"be voided; issue a new assessment once a valid report version is held.",
                        "corrects_assessment_id",
                    )
                if report_id is not None and _require_text(report_id, "report_id") != base.report_id:
                    raise _Refusal(
                        "IMMUTABLE_FIELD",
                        f"report_id cannot change on a correction of assessment {corrects_assessment_id}; it stays "
                        f"{base.report_id}.",
                        "report_id",
                    )
                if report_version is not None and _require_int(report_version, "report_version", 1) != base.report_version:
                    raise _Refusal(
                        "IMMUTABLE_FIELD",
                        f"report_version cannot change on a correction of assessment {corrects_assessment_id}; it "
                        f"stays {base.report_version}.",
                        "report_version",
                    )
                if deficiency_id is not None and _require_text(deficiency_id, "deficiency_id") != base.deficiency_id:
                    raise _Refusal(
                        "IMMUTABLE_FIELD",
                        f"deficiency_id cannot change on a correction of assessment {corrects_assessment_id}; it "
                        f"stays {base.deficiency_id}.",
                        "deficiency_id",
                    )
                if assessment_date is not None:
                    _parse_date(assessment_date, "assessment_date")
                    if assessment_date != base.assessment_date:
                        raise _Refusal(
                            "IMMUTABLE_FIELD",
                            f"assessment_date cannot change on a correction of assessment "
                            f"{corrects_assessment_id}; it stays {base.assessment_date}. A wrong event date is "
                            f"retired by VOID and a new assessment ID.",
                            "assessment_date",
                        )
                resolved_report_id = base.report_id
                resolved_report_version = base.report_version
                resolved_deficiency_id = base.deficiency_id
                resolved_assessment_date = base.assessment_date
                resolved_rating = base.deficiency_rating if deficiency_rating is None else _require_int(
                    deficiency_rating, "deficiency_rating", 1
                )
                if resolved_rating > 5:
                    raise _Refusal("INVALID_ARGUMENT", "deficiency_rating must be between 1 and 5.", "deficiency_rating")
                resolved_pfm = (
                    base.potential_failure_mode
                    if potential_failure_mode is None
                    else _require_text(potential_failure_mode, "potential_failure_mode")
                )
                resolved_action = (
                    base.recommended_action
                    if recommended_action is None
                    else _require_choice(recommended_action, "recommended_action", _ACTIONS)
                )
                resolved_required_by = (
                    base.required_action_by
                    if required_action_by is None
                    else (_parse_date(required_action_by, "required_action_by") and required_action_by)
                )
                resolved_pool = _resolve_pool_input(interim_pool_restriction_ft, base.interim_pool_restriction_ft)
                action = "CORRECTION"
                assessment_id_value: Optional[str] = base.assessment_id
                base_version_value: Optional[int] = base.version
            else:
                missing = [
                    name
                    for name, value in (
                        ("report_id", report_id),
                        ("report_version", report_version),
                        ("deficiency_id", deficiency_id),
                        ("deficiency_rating", deficiency_rating),
                        ("potential_failure_mode", potential_failure_mode),
                        ("recommended_action", recommended_action),
                        ("required_action_by", required_action_by),
                        ("assessment_date", assessment_date),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"a new assessment draft requires: {', '.join(missing)}.",
                        missing[0],
                    )
                resolved_report_id = _require_text(report_id, "report_id")
                resolved_report_version = _require_int(report_version, "report_version", 1)
                resolved_deficiency_id = _require_text(deficiency_id, "deficiency_id")
                resolved_rating = _require_int(deficiency_rating, "deficiency_rating", 1)
                if resolved_rating > 5:
                    raise _Refusal("INVALID_ARGUMENT", "deficiency_rating must be between 1 and 5.", "deficiency_rating")
                resolved_pfm = _require_text(potential_failure_mode, "potential_failure_mode")
                resolved_action = _require_choice(recommended_action, "recommended_action", _ACTIONS)
                _parse_date(required_action_by, "required_action_by")
                resolved_required_by = required_action_by
                _parse_date(assessment_date, "assessment_date")
                resolved_assessment_date = assessment_date
                resolved_pool = _resolve_pool_input(interim_pool_restriction_ft, None)
                action = "ISSUE"
                assessment_id_value = None
                base_version_value = None

                report = _version_row(
                    cfg.inspection_reports, "report_id", resolved_report_id, resolved_report_version
                )
                if report is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"inspection report {resolved_report_id} version {resolved_report_version} has not been "
                        f"received.",
                        "report_version",
                    )
                current_report = _current_of(cfg.inspection_reports, "report_id", resolved_report_id)
                if current_report is None or current_report.version != resolved_report_version:
                    held = current_report.version if current_report is not None else None
                    raise _Refusal(
                        "INVALID_STATE",
                        f"inspection report {resolved_report_id} version {resolved_report_version} is not current; "
                        f"current version is {held}.",
                        "report_version",
                    )
                if report.status == "VOID":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"inspection report {resolved_report_id} version {resolved_report_version} is VOID.",
                        "report_id",
                    )
                deficiency = cfg.deficiencies.get(resolved_deficiency_id)
                if deficiency is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"deficiency {resolved_deficiency_id} is not in the register.",
                        "deficiency_id",
                    )
                if deficiency.status == "VOID":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"deficiency {resolved_deficiency_id} is VOID.",
                        "deficiency_id",
                    )
                if (
                    deficiency.report_id != resolved_report_id
                    or deficiency.report_version != resolved_report_version
                ):
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"deficiency {resolved_deficiency_id} cites report {deficiency.report_id} version "
                        f"{deficiency.report_version}, not {resolved_report_id} version {resolved_report_version}.",
                        "deficiency_id",
                    )
                if _parse_date(resolved_assessment_date, "assessment_date") < _parse_date(
                    report.report_date, "report_date"
                ):
                    raise _Refusal(
                        "INVALID_DATE",
                        f"assessment_date {resolved_assessment_date} must not be before report_date "
                        f"{report.report_date}.",
                        "assessment_date",
                    )

            if _parse_date(resolved_assessment_date, "assessment_date") > today:
                raise _Refusal(
                    "INVALID_DATE",
                    f"assessment_date {resolved_assessment_date} is after the current date {today.isoformat()} in "
                    f"{TIME_ZONE}.",
                    "assessment_date",
                )
            if _parse_date(resolved_required_by, "required_action_by") < _parse_date(
                resolved_assessment_date, "assessment_date"
            ):
                raise _Refusal(
                    "INVALID_DATE",
                    "required_action_by must not be earlier than assessment_date.",
                    "required_action_by",
                )
            resolved_pool = _check_pool_bounds(cfg, resolved_pool, "interim_pool_restriction_ft")

            draft_id = _allocate_draft_id(cfg)
            draft = AssessmentDraft(
                draft_id=draft_id,
                action=action,
                assessment_id=assessment_id_value,
                base_version=base_version_value,
                report_id=resolved_report_id,
                report_version=resolved_report_version,
                deficiency_id=resolved_deficiency_id,
                deficiency_rating=resolved_rating,
                potential_failure_mode=resolved_pfm,
                recommended_action=resolved_action,
                required_action_by=resolved_required_by,
                interim_pool_restriction_ft=resolved_pool,
                assessment_date=resolved_assessment_date,
                discarded=False,
                exported=False,
            )
            cfg.assessment_drafts[draft_id] = draft
            self._install(cfg)
            return _draft_wire(draft)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def update_assessment_draft(
        self,
        draft_id: str,
        deficiency_rating: Optional[int] = None,
        potential_failure_mode: Optional[str] = None,
        recommended_action: Optional[
            Literal["MONITOR", "PRESSURE_GROUT", "FILTER_DIAPHRAGM", "SLOPE_REPAIR"]
        ] = None,
        required_action_by: Optional[DateText] = None,
        interim_pool_restriction_ft: Optional[Union[float, str]] = _UNSET,
    ) -> JsonDict:
        """Edit the mutable values of an unsent draft before export.

        Args:
            draft_id: Draft ID to edit.
            deficiency_rating: Replacement 1-5 safety significance rating.
            potential_failure_mode: Replacement free-text failure mechanism.
            recommended_action: Replacement MONITOR, PRESSURE_GROUT, FILTER_DIAPHRAGM or SLOPE_REPAIR.
            required_action_by: Replacement recommended action date, not before the draft's assessment_date.
            interim_pool_restriction_ft: Omit to keep the current value; pass a number to set it or null to
                clear the restriction.

        Returns:
            The updated draft with its citation unchanged; the cited report, deficiency and assessment date
            cannot be edited, so a wrong citation requires discard and recreate.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            draft_id = _require_text(draft_id, "draft_id")
            draft = cfg.assessment_drafts.get(draft_id)
            if draft is None:
                raise _Refusal("NOT_FOUND", f"draft {draft_id} is not held.", "draft_id")
            if draft.discarded:
                raise _Refusal("INVALID_STATE", f"draft {draft_id} is discarded and cannot be edited.", "draft_id")
            if draft.exported:
                raise _Refusal("INVALID_STATE", f"draft {draft_id} is already exported and cannot be edited.", "draft_id")

            supplied = False
            if deficiency_rating is not None:
                rating = _require_int(deficiency_rating, "deficiency_rating", 1)
                if rating > 5:
                    raise _Refusal("INVALID_ARGUMENT", "deficiency_rating must be between 1 and 5.", "deficiency_rating")
                draft.deficiency_rating = rating
                supplied = True
            if potential_failure_mode is not None:
                draft.potential_failure_mode = _require_text(potential_failure_mode, "potential_failure_mode")
                supplied = True
            if recommended_action is not None:
                draft.recommended_action = _require_choice(recommended_action, "recommended_action", _ACTIONS)
                supplied = True
            if required_action_by is not None:
                _parse_date(required_action_by, "required_action_by")
                draft.required_action_by = required_action_by
                supplied = True
            if not (isinstance(interim_pool_restriction_ft, str) and interim_pool_restriction_ft == _UNSET):
                draft.interim_pool_restriction_ft = _check_pool_bounds(
                    cfg,
                    _resolve_pool_input(interim_pool_restriction_ft, draft.interim_pool_restriction_ft),
                    "interim_pool_restriction_ft",
                )
                supplied = True
            if not supplied:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    "supply at least one mutable field: deficiency_rating, potential_failure_mode, "
                    "recommended_action, required_action_by or interim_pool_restriction_ft.",
                    "draft_id",
                )
            if _parse_date(draft.required_action_by, "required_action_by") < _parse_date(
                draft.assessment_date, "assessment_date"
            ):
                raise _Refusal(
                    "INVALID_DATE",
                    "required_action_by must not be earlier than assessment_date.",
                    "required_action_by",
                )
            self._install(cfg)
            return _draft_wire(draft)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def discard_assessment_draft(self, draft_id: str) -> JsonDict:
        """Discard an unsent draft without creating or altering any exported assessment wire record.

        Args:
            draft_id: Draft ID to discard.

        Returns:
            An object with draft_id and discarded true; a missing, already discarded or already exported
            draft is refused with no write.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            draft_id = _require_text(draft_id, "draft_id")
            draft = cfg.assessment_drafts.get(draft_id)
            if draft is None:
                raise _Refusal("NOT_FOUND", f"draft {draft_id} is not held.", "draft_id")
            if draft.discarded:
                raise _Refusal("INVALID_STATE", f"draft {draft_id} is already discarded.", "draft_id")
            if draft.exported:
                raise _Refusal("INVALID_STATE", f"draft {draft_id} is already exported.", "draft_id")
            draft.discarded = True
            self._install(cfg)
            return {"draft_id": draft_id, "discarded": True}
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def get_assessment_draft(self, draft_id: str) -> JsonDict:
        """Read an unsent draft and preview whether it can be exported, without writing.

        Args:
            draft_id: Draft ID to read and preview.

        Returns:
            An object with draft, eligible, reasons, would_be_assessment_id, would_be_version and
            would_be_status; reasons name every gate the draft currently fails.
        """
        try:
            cfg = self.config
            draft_id = _require_text(draft_id, "draft_id")
            draft = cfg.assessment_drafts.get(draft_id)
            if draft is None:
                raise _Refusal("NOT_FOUND", f"draft {draft_id} is not held.", "draft_id")
            reasons = _draft_eligibility(cfg, draft)
            if draft.action == "ISSUE":
                would_be_id: Optional[str] = None
                would_be_version = 1
                would_be_status = "FINAL"
            else:
                would_be_id = draft.assessment_id
                would_be_version = (draft.base_version or 0) + 1
                would_be_status = "CORRECTED"
            return {
                "draft": _draft_wire(draft),
                "eligible": not reasons,
                "reasons": reasons,
                "would_be_assessment_id": would_be_id,
                "would_be_version": would_be_version,
                "would_be_status": would_be_status,
            }
        except _Refusal as refusal:
            return refusal.payload

    # -------------------------------------------------------------- assessment export ----

    @tool
    def export_engineering_assessment(
        self,
        action: Literal["ISSUE", "CORRECT", "VOID"],
        draft_id: Optional[str] = None,
        assessment_id: Optional[str] = None,
        void_reason: Optional[str] = None,
    ) -> JsonDict:
        """Issue, correct or void the versioned engineering assessment for the district.

        Args:
            action: ISSUE a new assessment from an ISSUE draft, CORRECT an existing assessment from a
                CORRECTION draft, or VOID the current version.
            draft_id: Draft ID from create_assessment_draft; required for ISSUE and CORRECT.
            assessment_id: Assessment business ID whose current version is voided; required for VOID.
            void_reason: Non-empty terminal reason; required for VOID.

        Returns:
            The exported assessment wire object with exactly the fixed handoff keys, or an error envelope
            with code NOT_ELIGIBLE naming every unmet gate when the export is refused.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            action = _require_choice(action, "action", {"ISSUE", "CORRECT", "VOID"})

            if action == "VOID":
                if assessment_id is None:
                    raise _Refusal("INVALID_ARGUMENT", "assessment_id is required for VOID.", "assessment_id")
                if void_reason is None:
                    raise _Refusal("INVALID_ARGUMENT", "void_reason is required for VOID.", "void_reason")
                assessment_id = _require_text(assessment_id, "assessment_id")
                void_reason = _require_text(void_reason, "void_reason")
                current = _current_of(cfg.engineering_assessments, "assessment_id", assessment_id)
                if current is None:
                    raise _Refusal("NOT_FOUND", f"assessment {assessment_id} is not held.", "assessment_id")
                if current.status == "VOID":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"assessment {assessment_id} current version {current.version} is already VOID.",
                        "assessment_id",
                    )
                record = EngineeringAssessment(
                    assessment_id=current.assessment_id,
                    version=current.version + 1,
                    prior_version=current.version,
                    status="VOID",
                    void_reason=void_reason,
                    dam_id=current.dam_id,
                    report_id=current.report_id,
                    report_version=current.report_version,
                    deficiency_id=current.deficiency_id,
                    deficiency_rating=current.deficiency_rating,
                    potential_failure_mode=current.potential_failure_mode,
                    recommended_action=current.recommended_action,
                    required_action_by=current.required_action_by,
                    interim_pool_restriction_ft=current.interim_pool_restriction_ft,
                    assessment_date=current.assessment_date,
                )
                cfg.engineering_assessments[_row_key(record.assessment_id, record.version)] = record
                _recompute_deficiency(cfg, record.deficiency_id)
                self._install(cfg)
                return _assessment_wire(record)

            if draft_id is None:
                raise _Refusal("INVALID_ARGUMENT", f"draft_id is required for {action}.", "draft_id")
            draft_id = _require_text(draft_id, "draft_id")
            draft = cfg.assessment_drafts.get(draft_id)
            if draft is None:
                raise _Refusal("NOT_FOUND", f"draft {draft_id} is not held.", "draft_id")
            expected_draft_action = "ISSUE" if action == "ISSUE" else "CORRECTION"
            if draft.action != expected_draft_action:
                raise _Refusal(
                    "INVALID_STATE",
                    f"draft {draft_id} has action {draft.action}; it cannot be exported with action {action}.",
                    "draft_id",
                )
            reasons = _draft_eligibility(cfg, draft)
            if reasons:
                raise _Refusal(
                    "NOT_ELIGIBLE",
                    "assessment cannot be exported: " + "; ".join(reasons),
                    "draft_id",
                )

            if action == "ISSUE":
                new_id = _allocate_assessment_id(cfg)
                record = EngineeringAssessment(
                    assessment_id=new_id,
                    version=1,
                    prior_version=None,
                    status="FINAL",
                    void_reason=None,
                    dam_id=DAM_ID,
                    report_id=draft.report_id,
                    report_version=draft.report_version,
                    deficiency_id=draft.deficiency_id,
                    deficiency_rating=draft.deficiency_rating,
                    potential_failure_mode=draft.potential_failure_mode,
                    recommended_action=draft.recommended_action,
                    required_action_by=draft.required_action_by,
                    interim_pool_restriction_ft=draft.interim_pool_restriction_ft,
                    assessment_date=draft.assessment_date,
                )
            else:
                base = _current_of(cfg.engineering_assessments, "assessment_id", draft.assessment_id or "")
                if base is None:
                    raise _Refusal(
                        "NOT_FOUND", f"base assessment {draft.assessment_id} is not held.", "draft_id"
                    )
                if base.version != draft.base_version:
                    raise _Refusal(
                        "INVALID_STATE",
                        f"base assessment {base.assessment_id} version {base.version} is current, not "
                        f"{draft.base_version}; recreate the correction draft.",
                        "draft_id",
                    )
                record = EngineeringAssessment(
                    assessment_id=base.assessment_id,
                    version=base.version + 1,
                    prior_version=base.version,
                    status="CORRECTED",
                    void_reason=None,
                    dam_id=base.dam_id,
                    report_id=base.report_id,
                    report_version=base.report_version,
                    deficiency_id=base.deficiency_id,
                    deficiency_rating=draft.deficiency_rating,
                    potential_failure_mode=draft.potential_failure_mode,
                    recommended_action=draft.recommended_action,
                    required_action_by=draft.required_action_by,
                    interim_pool_restriction_ft=draft.interim_pool_restriction_ft,
                    assessment_date=base.assessment_date,
                )

            cfg.engineering_assessments[_row_key(record.assessment_id, record.version)] = record
            draft.exported = True
            _recompute_deficiency(cfg, record.deficiency_id)
            self._install(cfg)
            return _assessment_wire(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_engineering_assessments(
        self,
        assessment_id: Optional[str] = None,
        current_only: bool = False,
        deficiency_id: Optional[str] = None,
        report_id: Optional[str] = None,
        include_voided: bool = True,
    ) -> JsonDict:
        """List exported engineering assessment versions with stale flags for later correction or recovery.

        Args:
            assessment_id: Optional business ID filter.
            current_only: When true, return only the highest version of each assessment_id.
            deficiency_id: Optional cited deficiency ID filter.
            report_id: Optional cited inspection report ID filter.
            include_voided: When false, omit VOID rows; defaults to true.

        Returns:
            An object with assessments, current_versions mapping each assessment_id to its highest version,
            and stale listing current non-VOID assessment IDs whose report or deficiency is VOID or whose
            evidence is no longer current.
        """
        try:
            cfg = self.config
            current_only = _optional_bool(current_only, False)
            include_voided = _optional_bool(include_voided, True)
            if assessment_id is not None:
                assessment_id = _require_text(assessment_id, "assessment_id")
            if deficiency_id is not None:
                deficiency_id = _require_text(deficiency_id, "deficiency_id")
            if report_id is not None:
                report_id = _require_text(report_id, "report_id")
            rows = list(cfg.engineering_assessments.values())
            if assessment_id is not None:
                rows = [row for row in rows if row.assessment_id == assessment_id]
            if deficiency_id is not None:
                rows = [row for row in rows if row.deficiency_id == deficiency_id]
            if report_id is not None:
                rows = [row for row in rows if row.report_id == report_id]
            rows.sort(key=lambda row: (row.assessment_id, row.version))
            current_versions: Dict[str, int] = {}
            for row in rows:
                if row.assessment_id not in current_versions or row.version > current_versions[row.assessment_id]:
                    current_versions[row.assessment_id] = row.version
            if current_only:
                rows = [row for row in rows if row.version == current_versions.get(row.assessment_id)]
            stale: List[str] = []
            seen = set()
            for row in sorted(rows, key=lambda item: (item.assessment_id, item.version)):
                if row.status == "VOID" or row.version != current_versions.get(row.assessment_id):
                    continue
                if row.assessment_id in seen:
                    continue
                if _assessment_stale(cfg, row) is not None:
                    stale.append(row.assessment_id)
                    seen.add(row.assessment_id)
            if not include_voided:
                rows = [row for row in rows if row.status != "VOID"]
            return {
                "assessments": [_assessment_wire(row) for row in rows],
                "current_versions": current_versions,
                "stale": stale,
            }
        except _Refusal as refusal:
            return refusal.payload

    # ------------------------------------------------------------- verification requests ----

    @tool
    def import_verification_request(
        self,
        verification_request_id: str,
        version: int,
        prior_version: Optional[int],
        status: Literal["FINAL", "CORRECTED", "VOID"],
        void_reason: Optional[str],
        dam_id: str,
        deficiency_id: str,
        completion_id: str,
        completion_version: int,
        determination_id: str,
        determination_version: int,
        requested_verification_date: DateText,
        requested_scope: str,
    ) -> JsonDict:
        """Receive one version of the district's post-repair verification request.

        Stores the wire values verbatim, including the cited completion and determination identifiers, which
        are kept as citations only; no completion measurements are accepted or used.

        Args:
            verification_request_id: Business ID in VR-YYYY-NNNN form.
            version: Integer >=1 counting versions of this request ID.
            prior_version: Null on version 1; otherwise the version being replaced (version-1).
            status: FINAL on version 1, CORRECTED or VOID on later versions.
            void_reason: Null unless status is VOID, then a non-empty withdrawal reason.
            dam_id: Must be NM-DS-0142.
            deficiency_id: Cited engineer deficiency ID.
            completion_id: Cited Mesa Grouting repair completion ID; identifier only.
            completion_version: Cited completion version; identifier only.
            determination_id: Cited bureau determination ID; identifier only.
            determination_version: Cited determination version; identifier only.
            requested_verification_date: Calendar date in America/Denver the district requests verification.
            requested_scope: Non-empty free-text scope from the district.

        Returns:
            The stored wire record with every key, or an error envelope with code DUPLICATE_IMPORT,
            VERSION_CONFLICT, MISSING_PREDECESSOR or INVALID_ARGUMENT when the version is refused.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            verification_request_id = _require_text(verification_request_id, "verification_request_id")
            version = _require_int(version, "version", 1)
            prior_version = None if prior_version is None else _require_int(prior_version, "prior_version", 1)
            status = _require_choice(status, "status", _STATUSES)
            if void_reason is not None:
                void_reason = _require_text(void_reason, "void_reason")
            dam_id = _require_text(dam_id, "dam_id")
            if dam_id != DAM_ID:
                raise _Refusal(
                    "INVALID_ARGUMENT",
                    f"dam_id must be {DAM_ID}; this console only handles Ocotillo Dam.",
                    "dam_id",
                )
            deficiency_id = _require_text(deficiency_id, "deficiency_id")
            completion_id = _require_text(completion_id, "completion_id")
            completion_version = _require_int(completion_version, "completion_version", 1)
            determination_id = _require_text(determination_id, "determination_id")
            determination_version = _require_int(determination_version, "determination_version", 1)
            _parse_date(requested_verification_date, "requested_verification_date")
            requested_scope = _require_text(requested_scope, "requested_scope")

            record = ReceivedVerificationRequest(
                verification_request_id=verification_request_id,
                version=version,
                prior_version=prior_version,
                status=status,
                void_reason=void_reason,
                dam_id=dam_id,
                deficiency_id=deficiency_id,
                completion_id=completion_id,
                completion_version=completion_version,
                determination_id=determination_id,
                determination_version=determination_version,
                requested_verification_date=requested_verification_date,
                requested_scope=requested_scope,
            )
            key = _row_key(verification_request_id, version)
            existing = cfg.verification_requests.get(key)
            if existing is not None:
                if existing.model_dump() == record.model_dump():
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"Verification request {verification_request_id} version {version} already imported.",
                        "version",
                    )
                raise _Refusal(
                    "VERSION_CONFLICT",
                    f"Verification request {verification_request_id} version {version} is already held with "
                    f"different values; a reissue must carry a new version number.",
                    "version",
                )
            _check_incoming_version(
                cfg.verification_requests,
                "verification_request_id",
                verification_request_id,
                version,
                prior_version,
                status,
                void_reason,
                "verification request",
            )
            cfg.verification_requests[key] = record
            if deficiency_id in cfg.deficiencies:
                _recompute_deficiency(cfg, deficiency_id)
            self._install(cfg)
            return _request_wire(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_verification_requests(
        self,
        verification_request_id: Optional[str] = None,
        current_only: bool = False,
        deficiency_id: Optional[str] = None,
        include_voided: bool = True,
    ) -> JsonDict:
        """List received verification request versions with their completion and determination citations.

        Args:
            verification_request_id: Optional business ID filter.
            current_only: When true, return only the highest version of each request ID.
            deficiency_id: Optional cited deficiency ID filter.
            include_voided: When false, omit VOID rows; defaults to true.

        Returns:
            An object with verification_requests (every matching version, including VOID and void reason) and
            current_versions mapping each request ID to its highest received version.
        """
        try:
            cfg = self.config
            current_only = _optional_bool(current_only, False)
            include_voided = _optional_bool(include_voided, True)
            if verification_request_id is not None:
                verification_request_id = _require_text(verification_request_id, "verification_request_id")
            if deficiency_id is not None:
                deficiency_id = _require_text(deficiency_id, "deficiency_id")
            rows = list(cfg.verification_requests.values())
            if verification_request_id is not None:
                rows = [row for row in rows if row.verification_request_id == verification_request_id]
            if deficiency_id is not None:
                rows = [row for row in rows if row.deficiency_id == deficiency_id]
            rows.sort(key=lambda row: (row.verification_request_id, row.version))
            current_versions: Dict[str, int] = {}
            for row in rows:
                if (
                    row.verification_request_id not in current_versions
                    or row.version > current_versions[row.verification_request_id]
                ):
                    current_versions[row.verification_request_id] = row.version
            if current_only:
                rows = [row for row in rows if row.version == current_versions.get(row.verification_request_id)]
            if not include_voided:
                rows = [row for row in rows if row.status != "VOID"]
            return {
                "verification_requests": [_request_wire(row) for row in rows],
                "current_versions": current_versions,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def check_verification_export(
        self,
        verification_request_id: str,
        verification_request_version: int,
        verification_date: DateText,
        verification_result: Literal["DEFICIENCY_REPAIRED", "REPAIR_INCOMPLETE"],
    ) -> JsonDict:
        """Preview whether a post-repair verification can be issued for a request version, without writing.

        Args:
            verification_request_id: Current request business ID.
            verification_request_version: Current request version.
            verification_date: Proposed verification calendar date in America/Denver, on or after the
                requested verification date and not after the current date.
            verification_result: DEFICIENCY_REPAIRED or REPAIR_INCOMPLETE.

        Returns:
            An object with eligible, reasons, the cited deficiency, completion ID and version, and the
            derived_post_repair_seepage_gpm taken from the latest qualifying verification evidence row.
        """
        try:
            cfg = self.config
            verification_request_id = _require_text(verification_request_id, "verification_request_id")
            verification_request_version = _require_int(
                verification_request_version, "verification_request_version", 1
            )
            verification_day = _parse_date(verification_date, "verification_date")
            verification_result = _require_choice(verification_result, "verification_result", _RESULTS)
            request = _version_row(
                cfg.verification_requests,
                "verification_request_id",
                verification_request_id,
                verification_request_version,
            )
            if request is None:
                raise _Refusal(
                    "NOT_FOUND",
                    f"verification request {verification_request_id} version {verification_request_version} has "
                    f"not been received.",
                    "verification_request_version",
                )
            reasons: List[str] = []
            if request.status == "VOID":
                reasons.append(
                    f"verification request {verification_request_id} version {verification_request_version} is VOID"
                )
            gate_reasons, derived = _verification_gate(cfg, request, verification_day, verification_result)
            reasons.extend(gate_reasons)
            return {
                "eligible": not reasons,
                "reasons": reasons,
                "deficiency_id": request.deficiency_id,
                "completion_id": request.completion_id,
                "completion_version": request.completion_version,
                "derived_post_repair_seepage_gpm": derived,
            }
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def export_repair_verification(
        self,
        action: Literal["ISSUE", "CORRECT", "VOID"],
        verification_id: Optional[str] = None,
        verification_request_id: Optional[str] = None,
        verification_request_version: Optional[int] = None,
        verification_date: Optional[DateText] = None,
        verification_result: Optional[Literal["DEFICIENCY_REPAIRED", "REPAIR_INCOMPLETE"]] = None,
        recommendation: Optional[str] = None,
        void_reason: Optional[str] = None,
    ) -> JsonDict:
        """Issue, correct or void the versioned post-repair verification sent to the state bureau.

        Args:
            action: ISSUE a new verification from the current request version, CORRECT an existing
                verification, or VOID its current version.
            verification_id: Existing business ID; omit for ISSUE to auto-allocate, required for CORRECT
                and VOID.
            verification_request_id: Current request ID; required for ISSUE.
            verification_request_version: Current request version; required for ISSUE.
            verification_date: Verification event date; required for ISSUE and immutable on CORRECT.
            verification_result: DEFICIENCY_REPAIRED or REPAIR_INCOMPLETE; required for ISSUE and CORRECT.
            recommendation: Free-text engineer recommendation; required for ISSUE and CORRECT.
            void_reason: Non-empty terminal reason; required for VOID.

        Returns:
            The verification wire object with exactly the fixed handoff keys, including the derived
            post_repair_seepage_gpm, or an error envelope naming the unmet gate when refused.
        """
        try:
            cfg = self.config.model_copy(deep=True)
            action = _require_choice(action, "action", {"ISSUE", "CORRECT", "VOID"})
            if verification_result is not None:
                verification_result = _require_choice(verification_result, "verification_result", _RESULTS)

            if action == "VOID":
                if verification_id is None:
                    raise _Refusal("INVALID_ARGUMENT", "verification_id is required for VOID.", "verification_id")
                if void_reason is None:
                    raise _Refusal("INVALID_ARGUMENT", "void_reason is required for VOID.", "void_reason")
                verification_id = _require_text(verification_id, "verification_id")
                void_reason = _require_text(void_reason, "void_reason")
                current = _current_of(cfg.repair_verifications, "verification_id", verification_id)
                if current is None:
                    raise _Refusal("NOT_FOUND", f"verification {verification_id} is not held.", "verification_id")
                if current.status == "VOID":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"verification {verification_id} current version {current.version} is already VOID.",
                        "verification_id",
                    )
                record = RepairVerification(
                    verification_id=current.verification_id,
                    version=current.version + 1,
                    prior_version=current.version,
                    status="VOID",
                    void_reason=void_reason,
                    verification_request_id=current.verification_request_id,
                    verification_request_version=current.verification_request_version,
                    dam_id=current.dam_id,
                    deficiency_id=current.deficiency_id,
                    completion_id=current.completion_id,
                    completion_version=current.completion_version,
                    verification_date=current.verification_date,
                    verification_result=current.verification_result,
                    post_repair_seepage_gpm=current.post_repair_seepage_gpm,
                    recommendation=current.recommendation,
                )
                cfg.repair_verifications[_row_key(record.verification_id, record.version)] = record
                _recompute_deficiency(cfg, record.deficiency_id)
                self._install(cfg)
                return _verification_wire(record)

            if action == "ISSUE":
                missing = [
                    name
                    for name, value in (
                        ("verification_request_id", verification_request_id),
                        ("verification_request_version", verification_request_version),
                        ("verification_date", verification_date),
                        ("verification_result", verification_result),
                        ("recommendation", recommendation),
                    )
                    if value is None
                ]
                if missing:
                    raise _Refusal(
                        "INVALID_ARGUMENT",
                        f"a new verification requires: {', '.join(missing)}.",
                        missing[0],
                    )
                request_id = _require_text(verification_request_id, "verification_request_id")
                request_version = _require_int(verification_request_version, "verification_request_version", 1)
                verification_day = _parse_date(verification_date, "verification_date")
                result = _require_choice(verification_result, "verification_result", _RESULTS)
                recommendation = _require_text(recommendation, "recommendation")
                request = _version_row(cfg.verification_requests, "verification_request_id", request_id, request_version)
                if request is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"verification request {request_id} version {request_version} has not been received.",
                        "verification_request_version",
                    )
                reasons, derived = _verification_gate(cfg, request, verification_day, result)
                if request.status == "VOID":
                    reasons.insert(
                        0, f"verification request {request_id} version {request_version} is VOID"
                    )
                if reasons:
                    raise _Refusal(
                        "NOT_ELIGIBLE",
                        "verification cannot be issued: " + "; ".join(reasons),
                        "verification_request_id",
                    )
                new_id = _allocate_verification_id(cfg)
                record = RepairVerification(
                    verification_id=new_id,
                    version=1,
                    prior_version=None,
                    status="FINAL",
                    void_reason=None,
                    verification_request_id=request.verification_request_id,
                    verification_request_version=request.version,
                    dam_id=DAM_ID,
                    deficiency_id=request.deficiency_id,
                    completion_id=request.completion_id,
                    completion_version=request.completion_version,
                    verification_date=verification_date,
                    verification_result=result,
                    post_repair_seepage_gpm=derived,
                    recommendation=recommendation,
                )
            else:
                if verification_id is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT", "verification_id is required for CORRECT.", "verification_id"
                    )
                if verification_result is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT", "verification_result is required for CORRECT.", "verification_result"
                    )
                if recommendation is None:
                    raise _Refusal(
                        "INVALID_ARGUMENT", "recommendation is required for CORRECT.", "recommendation"
                    )
                verification_id = _require_text(verification_id, "verification_id")
                current = _current_of(cfg.repair_verifications, "verification_id", verification_id)
                if current is None:
                    raise _Refusal("NOT_FOUND", f"verification {verification_id} is not held.", "verification_id")
                if current.status == "VOID":
                    raise _Refusal(
                        "INVALID_STATE",
                        f"verification {verification_id} current version {current.version} is VOID and cannot be "
                        f"corrected; issue a new verification ID.",
                        "verification_id",
                    )
                if verification_request_id is not None and (
                    _require_text(verification_request_id, "verification_request_id")
                    != current.verification_request_id
                ):
                    raise _Refusal(
                        "IMMUTABLE_FIELD",
                        f"verification_request_id cannot change on a correction of {verification_id}; it stays "
                        f"{current.verification_request_id}.",
                        "verification_request_id",
                    )
                if verification_request_version is not None and (
                    _require_int(verification_request_version, "verification_request_version", 1)
                    != current.verification_request_version
                ):
                    raise _Refusal(
                        "IMMUTABLE_FIELD",
                        f"verification_request_version cannot change on a correction of {verification_id}; it stays "
                        f"{current.verification_request_version}.",
                        "verification_request_version",
                    )
                if verification_date is not None:
                    _parse_date(verification_date, "verification_date")
                    if verification_date != current.verification_date:
                        raise _Refusal(
                            "IMMUTABLE_FIELD",
                            f"verification_date cannot change on a correction of {verification_id}; it stays "
                            f"{current.verification_date}. A wrong event date is retired by VOID and a new "
                            f"verification ID.",
                            "verification_date",
                        )
                result = _require_choice(verification_result, "verification_result", _RESULTS)
                recommendation = _require_text(recommendation, "recommendation")
                request = _version_row(
                    cfg.verification_requests,
                    "verification_request_id",
                    current.verification_request_id,
                    current.verification_request_version,
                )
                if request is None:
                    raise _Refusal(
                        "NOT_FOUND",
                        f"verification request {current.verification_request_id} version "
                        f"{current.verification_request_version} is not held.",
                        "verification_request_id",
                    )
                reasons, derived = _verification_gate(
                    cfg, request, _parse_date(current.verification_date, "verification_date"), result
                )
                if request.status == "VOID":
                    reasons.insert(
                        0,
                        f"verification request {request.verification_request_id} version {request.version} is VOID",
                    )
                if reasons:
                    raise _Refusal(
                        "NOT_ELIGIBLE",
                        "verification cannot be corrected: " + "; ".join(reasons),
                        "verification_id",
                    )
                record = RepairVerification(
                    verification_id=current.verification_id,
                    version=current.version + 1,
                    prior_version=current.version,
                    status="CORRECTED",
                    void_reason=None,
                    verification_request_id=current.verification_request_id,
                    verification_request_version=current.verification_request_version,
                    dam_id=current.dam_id,
                    deficiency_id=current.deficiency_id,
                    completion_id=current.completion_id,
                    completion_version=current.completion_version,
                    verification_date=current.verification_date,
                    verification_result=result,
                    post_repair_seepage_gpm=derived,
                    recommendation=recommendation,
                )

            cfg.repair_verifications[_row_key(record.verification_id, record.version)] = record
            _recompute_deficiency(cfg, record.deficiency_id)
            self._install(cfg)
            return _verification_wire(record)
        except _Refusal as refusal:
            return refusal.payload

    @tool
    def list_repair_verifications(
        self,
        verification_id: Optional[str] = None,
        current_only: bool = False,
        deficiency_id: Optional[str] = None,
        verification_request_id: Optional[str] = None,
        include_voided: bool = True,
    ) -> JsonDict:
        """List exported post-repair verification versions with stale flags for bureau closure and recovery.

        Args:
            verification_id: Optional business ID filter.
            current_only: When true, return only the highest version of each verification_id.
            deficiency_id: Optional cited deficiency ID filter.
            verification_request_id: Optional cited request ID filter.
            include_voided: When false, omit VOID rows; defaults to true.

        Returns:
            An object with verifications, current_versions mapping each verification_id to its highest version,
            and stale listing current non-VOID verification IDs whose request version is no longer current, is
            VOID, or no longer supports a repaired result.
        """
        try:
            cfg = self.config
            current_only = _optional_bool(current_only, False)
            include_voided = _optional_bool(include_voided, True)
            if verification_id is not None:
                verification_id = _require_text(verification_id, "verification_id")
            if deficiency_id is not None:
                deficiency_id = _require_text(deficiency_id, "deficiency_id")
            if verification_request_id is not None:
                verification_request_id = _require_text(verification_request_id, "verification_request_id")
            rows = list(cfg.repair_verifications.values())
            if verification_id is not None:
                rows = [row for row in rows if row.verification_id == verification_id]
            if deficiency_id is not None:
                rows = [row for row in rows if row.deficiency_id == deficiency_id]
            if verification_request_id is not None:
                rows = [row for row in rows if row.verification_request_id == verification_request_id]
            rows.sort(key=lambda row: (row.verification_id, row.version))
            current_versions: Dict[str, int] = {}
            for row in rows:
                if row.verification_id not in current_versions or row.version > current_versions[row.verification_id]:
                    current_versions[row.verification_id] = row.version
            if current_only:
                rows = [row for row in rows if row.version == current_versions.get(row.verification_id)]
            stale: List[str] = []
            seen = set()
            for row in sorted(rows, key=lambda item: (item.verification_id, item.version)):
                if row.status == "VOID" or row.version != current_versions.get(row.verification_id):
                    continue
                if row.verification_id in seen:
                    continue
                if _verification_stale(cfg, row) is not None:
                    stale.append(row.verification_id)
                    seen.add(row.verification_id)
            if not include_voided:
                rows = [row for row in rows if row.status != "VOID"]
            return {
                "verifications": [_verification_wire(row) for row in rows],
                "current_versions": current_versions,
                "stale": stale,
            }
        except _Refusal as refusal:
            return refusal.payload


TOOL_CLASS = CottonwoodEngineering
