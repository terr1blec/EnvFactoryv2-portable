"""CedarValleySchools — Cedar Valley Community School District special-education coordination.

The district coordinator drafts and exports evaluation referrals, service authorizations and
transport requests, and imports evaluation reports, therapy session documentation and transport
attendance.  The district owns IEPs, local eligibility decisions, referrals, authorizations and
transportation needs; it never sees Medicaid claims or remittances.
"""

from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata present on most runtimes
    from zoneinfo import ZoneInfo

    _CENTRAL = ZoneInfo("America/Chicago")
except Exception:  # pragma: no cover
    _CENTRAL = None


# ---------------------------------------------------------------------------
# shared vocabularies
# ---------------------------------------------------------------------------

AREA_CODES = (
    "SPEECH_LANGUAGE",
    "READING",
    "WRITTEN_EXPRESSION",
    "MATH",
    "ATTENTION",
    "MOTOR",
)
REFERRAL_REASONS = ("INITIAL_EVALUATION", "REEVALUATION")
ELIGIBILITIES = ("ELIGIBLE", "NOT_ELIGIBLE", "DEFERRED")
CATEGORIES = (
    "SPECIFIC_LEARNING_DISABILITY",
    "SPEECH_LANGUAGE_IMPAIRMENT",
    "OTHER_HEALTH_IMPAIRMENT",
    "AUTISM",
    "INTELLECTUAL_DISABILITY",
)
SERVICE_TYPES = ("SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING")
SCHOOL_CODES = ("CV-LINCOLN", "CV-HOLMES", "CV-WEST")
DAYS_OF_WEEK = ("MON", "TUE", "WED", "THU", "FRI")
ACCOMMODATIONS = ("WHEELCHAIR_LIFT", "ADULT_AIDE", "HARNESS", "DOOR_TO_DOOR")
ATTENDANCE_VALUES = ("PRESENT", "ABSENT", "MAKEUP")
BOARDING_VALUES = ("BOARDED", "NO_SHOW", "ABSENT_EXCUSED")
RECORD_TYPES = (
    "REFERRAL",
    "IEP",
    "EVALUATION_REPORT",
    "ELIGIBILITY_DECISION",
    "SERVICE_AUTHORIZATION",
    "SESSION_DOCUMENTATION",
    "TRANSPORTATION_NEED",
    "TRANSPORT_ATTENDANCE",
    "REFERENCE",
)

ReferralReason = Literal["INITIAL_EVALUATION", "REEVALUATION"]
AreaCode = Literal[
    "SPEECH_LANGUAGE",
    "READING",
    "WRITTEN_EXPRESSION",
    "MATH",
    "ATTENTION",
    "MOTOR",
]
Eligibility = Literal["ELIGIBLE", "NOT_ELIGIBLE", "DEFERRED"]
Category = Literal[
    "SPECIFIC_LEARNING_DISABILITY",
    "SPEECH_LANGUAGE_IMPAIRMENT",
    "OTHER_HEALTH_IMPAIRMENT",
    "AUTISM",
    "INTELLECTUAL_DISABILITY",
]
ServiceType = Literal["SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"]
SchoolCode = Literal["CV-LINCOLN", "CV-HOLMES", "CV-WEST"]
DayOfWeek = Literal["MON", "TUE", "WED", "THU", "FRI"]
Accommodation = Literal["WHEELCHAIR_LIFT", "ADULT_AIDE", "HARNESS", "DOOR_TO_DOOR"]
AttendanceValue = Literal["PRESENT", "ABSENT", "MAKEUP"]
BoardingStatus = Literal["BOARDED", "NO_SHOW", "ABSENT_EXCUSED"]
Discipline = Literal["SPEECH_LANGUAGE_PATHOLOGIST", "OCCUPATIONAL_THERAPIST"]


# ---------------------------------------------------------------------------
# calendar helpers (America/Chicago, no wall clock)
# ---------------------------------------------------------------------------


def _first_sunday(year: int, month: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(6 - first.weekday()) % 7)


def _central_offset(naive_local: datetime) -> timedelta:
    year = naive_local.year
    dst_start = datetime(
        _first_sunday(year, 3).year, 3, _first_sunday(year, 3).day, 2, 0
    )
    dst_start = dst_start + timedelta(days=7)
    nov = _first_sunday(year, 11)
    dst_end = datetime(nov.year, nov.month, nov.day, 2, 0)
    return timedelta(hours=-5) if dst_start <= naive_local < dst_end else timedelta(hours=-6)


def _parse_utc(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("timestamp must carry a UTC offset")
    return parsed.astimezone(timezone.utc)


def _local_dt(value: datetime) -> datetime:
    if _CENTRAL is not None:
        return value.astimezone(_CENTRAL)
    naive_utc = value.astimezone(timezone.utc).replace(tzinfo=None)
    offset = _central_offset(naive_utc)
    return (naive_utc + offset).replace(tzinfo=timezone(offset))


class _Refusal(Exception):
    """Internal control-flow signal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        error = {"code": self.code, "message": self.message}
        if self.field:
            error["field"] = self.field
        return {"error": error}


# ---------------------------------------------------------------------------
# database schema
# ---------------------------------------------------------------------------


class ReferenceRecord(BaseModel):
    reference_code: str = Field(
        default="",
        description="District master key used on wire fields, e.g. STU-108821, CV-LINCOLN or PRV-2241.",
    )
    reference_type: Literal["STUDENT", "SCHOOL", "PROVIDER"] = Field(
        default="STUDENT", description="STUDENT, SCHOOL or PROVIDER."
    )
    display_name: Optional[str] = Field(
        default=None,
        description="School or provider display name such as Lincoln Elementary; null for students.",
    )
    discipline: Optional[Discipline] = Field(
        default=None,
        description="Provider discipline used to match service_type; null for students and schools.",
    )


class IEPRecord(BaseModel):
    iep_id: str = Field(default="", description="IEP business ID, such as IEP-2026-107455.")
    student_ref: str = Field(default="", description="Student who owns the IEP.")
    effective_from: str = Field(
        default="2026-08-24",
        description="America/Chicago date (YYYY-MM-DD) the IEP takes effect.",
    )


class EvaluationReferralRow(BaseModel):
    row_id: str = Field(
        default="",
        description="Storage key: referral_id#version, or referral_id#draft for an unsent draft.",
    )
    referral_id: str = Field(
        default="", description="Business ID stable across versions, such as EVAL-2026-0041."
    )
    version: Optional[int] = Field(
        default=None, ge=1, description="Wire version starting at 1; null while the row is an unsent draft."
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately preceding version of this referral_id; null at version 1 and for drafts.",
    )
    student_ref: str = Field(
        default="", description="Student receiving the evaluation; immutable once exported."
    )
    school_code: SchoolCode = Field(
        default="CV-LINCOLN", description="CV-LINCOLN, CV-HOLMES or CV-WEST."
    )
    grade_level: int = Field(default=0, ge=0, le=12, description="Student grade level on the referral.")
    referral_reason: ReferralReason = Field(
        default="INITIAL_EVALUATION", description="INITIAL_EVALUATION or REEVALUATION."
    )
    suspected_areas: List[AreaCode] = Field(
        default_factory=list, description="Non-empty subset of the six assessment area codes."
    )
    consent_received_on: str = Field(
        default="2026-09-08",
        description="America/Chicago date parental consent was received (YYYY-MM-DD).",
    )
    due_by: str = Field(
        default="2026-11-06",
        description="consent_received_on plus 59 America/Chicago calendar days.",
    )
    case_manager: str = Field(default="", description="District case manager named on the referral.")
    status: Literal["DRAFT", "ACTIVE", "WITHDRAWN"] = Field(
        default="DRAFT",
        description="DRAFT for an unsent row; ACTIVE or WITHDRAWN for an exported wire version.",
    )
    draft_base_version: Optional[int] = Field(
        default=None,
        description="Exported version this draft revision will supersede; null for an initial draft or an exported row.",
    )
    exported_at: Optional[str] = Field(
        default=None, description="Local UTC export timestamp; not part of the wire."
    )


class EvaluationReportRow(BaseModel):
    row_id: str = Field(default="", description="Storage key: report_id#version.")
    report_id: str = Field(default="", description="Business ID stable across versions, such as EVR-2026-0041.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding version of this report_id; null only at version 1."
    )
    referral_id: str = Field(default="", description="Referral the assessment team received.")
    referral_version: int = Field(
        default=1, ge=1, description="Specific referral version named by the assessment team."
    )
    student_ref: str = Field(default="", description="Student evaluated; must match the named referral version.")
    evaluation_completed_on: str = Field(
        default="", description="America/Chicago date (YYYY-MM-DD) the evaluation was completed."
    )
    eligibility: Eligibility = Field(
        default="DEFERRED", description="ELIGIBLE, NOT_ELIGIBLE or DEFERRED recommendation."
    )
    primary_category: Category = Field(
        default="OTHER_HEALTH_IMPAIRMENT", description="Primary category code recommended by the team."
    )
    secondary_category: Optional[Category] = Field(
        default=None, description="Secondary category code, or null when none applies."
    )
    assessments_completed: List[AreaCode] = Field(
        default_factory=list, description="Non-empty subset of the six area codes (instrument names are refused)."
    )
    recommended_service: ServiceType = Field(
        default="SPEECH", description="SPEECH, OCCUPATIONAL_THERAPY, PHYSICAL_THERAPY or COUNSELING."
    )
    recommended_minutes_per_week: int = Field(
        default=0, ge=0, description="Recommended weekly service minutes."
    )
    assessor_id: str = Field(default="", description="Assessment team member identifier.")
    status: Literal["FINAL"] = Field(default="FINAL", description="FINAL; corrections are new versions.")


class EligibilityDecision(BaseModel):
    decision_id: str = Field(default="", description="Local decision ID, such as ELIG-2026-0001.")
    student_ref: str = Field(default="", description="Student whose eligibility was decided.")
    report_id: str = Field(default="", description="Evaluation report relied on.")
    report_version: int = Field(default=1, ge=1, description="Specific report version relied on.")
    eligibility: Eligibility = Field(default="DEFERRED", description="ELIGIBLE, NOT_ELIGIBLE or DEFERRED.")
    primary_category: Optional[Category] = Field(
        default=None, description="Required when eligibility is ELIGIBLE; otherwise may be null."
    )
    secondary_category: Optional[Category] = Field(
        default=None, description="Secondary category code, or null when none applies."
    )
    decision_date: str = Field(default="", description="America/Chicago date (YYYY-MM-DD) the IEP team met.")
    participants: List[str] = Field(default_factory=list, description="Non-empty names or roles of IEP-team participants.")
    status: Literal["ACTIVE", "SUPERSEDED", "STALE"] = Field(
        default="ACTIVE",
        description="ACTIVE is current for the student; SUPERSEDED replaced by a later decision; STALE references an older report version.",
    )


class ServiceAuthorizationRow(BaseModel):
    row_id: str = Field(default="", description="Storage key: authorization_id#version, or authorization_id#draft.")
    authorization_id: str = Field(default="", description="Business ID stable across versions, such as AUTH-2026-0102.")
    version: Optional[int] = Field(default=None, ge=1, description="Wire version starting at 1; null while a draft.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null at version 1 and for drafts."
    )
    student_ref: str = Field(default="", description="Student receiving the service; fixed once exported.")
    iep_id: str = Field(default="", description="Current IEP derived from student_ref.")
    authorizing_report_id: str = Field(default="", description="Report the IEP team relied on.")
    authorizing_report_version: int = Field(default=1, ge=1, description="Version of that report.")
    service_type: ServiceType = Field(default="SPEECH", description="SPEECH, OCCUPATIONAL_THERAPY, PHYSICAL_THERAPY or COUNSELING.")
    minutes_per_week: int = Field(default=1, ge=1, description="Authorized weekly minutes; positive.")
    group_size: int = Field(default=1, ge=1, description="Authorized group size; positive.")
    start_date: str = Field(default="", description="First date the authorization covers, inclusive (YYYY-MM-DD).")
    end_date: str = Field(default="", description="Last date the authorization covers, inclusive (YYYY-MM-DD).")
    school_code: SchoolCode = Field(default="CV-HOLMES", description="CV-LINCOLN, CV-HOLMES or CV-WEST.")
    rendering_provider_id: str = Field(default="", description="Provider who delivers the service.")
    status: Literal["DRAFT", "ACTIVE", "WITHDRAWN"] = Field(
        default="DRAFT", description="DRAFT for an unsent row; ACTIVE or WITHDRAWN for an exported wire version."
    )
    eligibility_decision_id: Optional[str] = Field(
        default=None,
        description="Local link to the decision used to build this authorization; null for historical authorizations.",
    )
    draft_base_version: Optional[int] = Field(
        default=None, description="Exported version a pending draft revision will supersede; null otherwise."
    )
    exported_at: Optional[str] = Field(
        default=None, description="Local UTC export timestamp; not part of the wire."
    )


class SessionDocumentationRow(BaseModel):
    row_id: str = Field(default="", description="Storage key: session_id#version.")
    session_id: str = Field(default="", description="Business ID stable across versions, such as SES-2026-31427.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null only at version 1."
    )
    authorization_id: str = Field(default="", description="Service authorization the session is documented under.")
    authorization_version: int = Field(default=1, ge=1, description="Specific received authorization version.")
    student_ref: str = Field(default="", description="Student served; fixed across corrections.")
    service_type: ServiceType = Field(default="SPEECH", description="Service delivered; must match the authorization.")
    session_date: str = Field(default="", description="America/Chicago date of service (YYYY-MM-DD).")
    minutes_delivered: int = Field(default=0, ge=0, description="Delivered minutes; 0 when status is VOID.")
    attendance: AttendanceValue = Field(default="PRESENT", description="PRESENT, ABSENT or MAKEUP.")
    group_size: int = Field(default=1, ge=1, description="Session group size.")
    provider_id: str = Field(default="", description="Rendering provider; must match the authorization.")
    note_summary: Optional[str] = Field(default=None, description="Narrative summary, or null when none was written.")
    status: Literal["FINAL", "VOID"] = Field(default="FINAL", description="FINAL or VOID.")


class TransportNeedRow(BaseModel):
    row_id: str = Field(default="", description="Storage key: transport_request_id#version, or transport_request_id#draft.")
    transport_request_id: str = Field(default="", description="Business ID stable across versions, such as TRN-2026-0088.")
    version: Optional[int] = Field(default=None, ge=1, description="Wire version starting at 1; null while a draft.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null at version 1 and for drafts."
    )
    student_ref: str = Field(default="", description="Student to be transported; fixed once exported.")
    iep_id: str = Field(default="", description="Current IEP derived from student_ref.")
    school_code: SchoolCode = Field(default="CV-HOLMES", description="CV-LINCOLN, CV-HOLMES or CV-WEST.")
    effective_from: str = Field(default="", description="First date transport is requested, inclusive (YYYY-MM-DD).")
    effective_to: str = Field(default="", description="Last date transport is requested, inclusive (YYYY-MM-DD).")
    days_of_week: List[DayOfWeek] = Field(default_factory=list, description="Non-empty unique subset of MON, TUE, WED, THU, FRI.")
    pickup_window_start: str = Field(default="07:15", description="Local America/Chicago HH:MM pickup window start.")
    pickup_window_end: str = Field(default="07:35", description="Local America/Chicago HH:MM pickup window end.")
    accommodations: List[Accommodation] = Field(
        default_factory=list, description="Unique subset of WHEELCHAIR_LIFT, ADULT_AIDE, HARNESS, DOOR_TO_DOOR; may be empty."
    )
    status: Literal["DRAFT", "ACTIVE", "WITHDRAWN"] = Field(
        default="DRAFT", description="DRAFT for an unsent row; ACTIVE or WITHDRAWN for an exported wire version."
    )
    draft_base_version: Optional[int] = Field(
        default=None, description="Exported version a pending draft revision will supersede; null otherwise."
    )
    exported_at: Optional[str] = Field(
        default=None, description="Local UTC export timestamp; not part of the wire."
    )


class TransportAttendanceRow(BaseModel):
    row_id: str = Field(default="", description="Storage key: attendance_id#version.")
    attendance_id: str = Field(default="", description="Business ID stable across versions, such as ATT-2026-51206.")
    version: int = Field(default=1, ge=1, description="Integer version starting at 1.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding version; null only at version 1."
    )
    transport_request_id: str = Field(default="", description="Transport request the attendance belongs to.")
    transport_request_version: int = Field(default=1, ge=1, description="Specific received transport request version.")
    student_ref: str = Field(default="", description="Student carried or expected; must match the request version.")
    service_date: str = Field(default="", description="America/Chicago date of transport (YYYY-MM-DD).")
    route_code: str = Field(default="", description="Carrier route code, such as RT-14; non-empty.")
    boarding_status: BoardingStatus = Field(default="BOARDED", description="BOARDED, NO_SHOW or ABSENT_EXCUSED.")
    delivered_to_school_at: Optional[str] = Field(
        default=None, description="ISO 8601 UTC delivery timestamp for BOARDED FINAL records; null otherwise."
    )
    minutes_on_bus: int = Field(default=0, ge=0, description="Integer minutes on the bus; 0 for non-boarded or VOID.")
    status: Literal["FINAL", "VOID"] = Field(default="FINAL", description="FINAL or VOID.")


_SEED_REFERENCES = {
    "STU-108821": {
        "reference_code": "STU-108821",
        "reference_type": "STUDENT",
        "display_name": None,
        "discipline": None,
    },
    "STU-107455": {
        "reference_code": "STU-107455",
        "reference_type": "STUDENT",
        "display_name": None,
        "discipline": None,
    },
    "CV-LINCOLN": {
        "reference_code": "CV-LINCOLN",
        "reference_type": "SCHOOL",
        "display_name": "Lincoln Elementary",
        "discipline": None,
    },
    "CV-HOLMES": {
        "reference_code": "CV-HOLMES",
        "reference_type": "SCHOOL",
        "display_name": "Holmes Junior High",
        "discipline": None,
    },
    "CV-WEST": {
        "reference_code": "CV-WEST",
        "reference_type": "SCHOOL",
        "display_name": "West High School",
        "discipline": None,
    },
    "PRV-2241": {
        "reference_code": "PRV-2241",
        "reference_type": "PROVIDER",
        "display_name": "J. Patel",
        "discipline": "SPEECH_LANGUAGE_PATHOLOGIST",
    },
    "PRV-2246": {
        "reference_code": "PRV-2246",
        "reference_type": "PROVIDER",
        "display_name": "L. Nguyen",
        "discipline": "OCCUPATIONAL_THERAPIST",
    },
}

_SEED_IEPS = {
    "IEP-2026-108821": {
        "iep_id": "IEP-2026-108821",
        "student_ref": "STU-108821",
        "effective_from": "2026-08-24",
    },
    "IEP-2026-107455": {
        "iep_id": "IEP-2026-107455",
        "student_ref": "STU-107455",
        "effective_from": "2026-08-24",
    },
}

_SEED_REFERRALS = {
    "EVAL-2026-0041#1": {
        "row_id": "EVAL-2026-0041#1",
        "referral_id": "EVAL-2026-0041",
        "version": 1,
        "supersedes_version": None,
        "student_ref": "STU-108821",
        "school_code": "CV-LINCOLN",
        "grade_level": 4,
        "referral_reason": "INITIAL_EVALUATION",
        "suspected_areas": ["SPEECH_LANGUAGE", "READING"],
        "consent_received_on": "2026-09-08",
        "due_by": "2026-11-06",
        "case_manager": "A. Okafor",
        "status": "ACTIVE",
        "draft_base_version": None,
        "exported_at": "2026-09-09T13:00:00+00:00",
    }
}

_SEED_AUTHORIZATIONS = {
    "AUTH-2026-0102#1": {
        "row_id": "AUTH-2026-0102#1",
        "authorization_id": "AUTH-2026-0102",
        "version": 1,
        "supersedes_version": None,
        "student_ref": "STU-107455",
        "iep_id": "IEP-2026-107455",
        "authorizing_report_id": "EVR-2025-0913",
        "authorizing_report_version": 2,
        "service_type": "SPEECH",
        "minutes_per_week": 60,
        "group_size": 3,
        "start_date": "2026-09-08",
        "end_date": "2027-06-04",
        "school_code": "CV-HOLMES",
        "rendering_provider_id": "PRV-2241",
        "status": "ACTIVE",
        "eligibility_decision_id": None,
        "draft_base_version": None,
        "exported_at": "2026-09-10T13:00:00+00:00",
    }
}


class MainModel(BaseModel):
    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="ISO 8601 UTC instant used as 'now'; the runtime advances it.",
    )
    referral_seq: int = Field(default=41, ge=0, description="Last EVAL-2026-#### sequence number issued.")
    authorization_seq: int = Field(default=102, ge=0, description="Last AUTH-2026-#### sequence number issued.")
    transport_request_seq: int = Field(default=0, ge=0, description="Last TRN-2026-#### sequence number issued.")
    decision_seq: int = Field(default=0, ge=0, description="Last ELIG-2026-#### sequence number issued.")
    references: Dict[str, ReferenceRecord] = Field(
        default_factory=lambda: {k: ReferenceRecord(**v) for k, v in _SEED_REFERENCES.items()},
        description="District master data: students, schools and providers.",
    )
    ieps: Dict[str, IEPRecord] = Field(
        default_factory=lambda: {k: IEPRecord(**v) for k, v in _SEED_IEPS.items()},
        description="District IEP records keyed by iep_id.",
    )
    referrals: Dict[str, EvaluationReferralRow] = Field(
        default_factory=lambda: {k: EvaluationReferralRow(**v) for k, v in _SEED_REFERRALS.items()},
        description="Evaluation referral drafts and exported versions keyed by row_id.",
    )
    evaluation_reports: Dict[str, EvaluationReportRow] = Field(
        default_factory=dict, description="Imported PrairieAssessmentCenter report versions keyed by row_id."
    )
    eligibility_decisions: Dict[str, EligibilityDecision] = Field(
        default_factory=dict, description="District IEP-team eligibility decisions keyed by decision_id."
    )
    service_authorizations: Dict[str, ServiceAuthorizationRow] = Field(
        default_factory=lambda: {k: ServiceAuthorizationRow(**v) for k, v in _SEED_AUTHORIZATIONS.items()},
        description="Service authorization drafts and exported versions keyed by row_id.",
    )
    sessions: Dict[str, SessionDocumentationRow] = Field(
        default_factory=dict, description="Imported therapy session documentation versions keyed by row_id."
    )
    transport_needs: Dict[str, TransportNeedRow] = Field(
        default_factory=dict, description="Transportation-need drafts and exported transport request versions keyed by row_id."
    )
    transport_attendance: Dict[str, TransportAttendanceRow] = Field(
        default_factory=dict, description="Imported transport attendance versions keyed by row_id."
    )


DATABASE_SCHEMA = [
    ReferenceRecord,
    IEPRecord,
    EvaluationReferralRow,
    EvaluationReportRow,
    EligibilityDecision,
    ServiceAuthorizationRow,
    SessionDocumentationRow,
    TransportNeedRow,
    TransportAttendanceRow,
    MainModel,
]


# ---------------------------------------------------------------------------
# authoring policy (Seed / Advance)
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/references",
        "/ieps",
        "/referrals",
        "/evaluation_reports",
        "/eligibility_decisions",
        "/service_authorizations",
        "/sessions",
        "/transport_needs",
        "/transport_attendance",
    ],
    "advance": ["/evaluation_reports", "/sessions", "/transport_attendance"],
    "protected": [
        "/current_time",
        "/references/*/reference_code",
        "/ieps/*/iep_id",
        "/ieps/*/student_ref",
        "/referrals/*/referral_id",
        "/referrals/*/version",
        "/referrals/*/exported_at",
        "/evaluation_reports/*/report_id",
        "/evaluation_reports/*/version",
        "/eligibility_decisions/*/decision_id",
        "/service_authorizations/*/authorization_id",
        "/service_authorizations/*/version",
        "/service_authorizations/*/exported_at",
        "/sessions/*/session_id",
        "/sessions/*/version",
        "/transport_needs/*/transport_request_id",
        "/transport_needs/*/version",
        "/transport_needs/*/exported_at",
        "/transport_attendance/*/attendance_id",
        "/transport_attendance/*/version",
    ],
    "collections": {
        "/references": {"key": "reference_code"},
        "/ieps": {"key": "iep_id"},
        "/referrals": {"key": "row_id"},
        "/evaluation_reports": {"key": "row_id"},
        "/eligibility_decisions": {"key": "decision_id"},
        "/service_authorizations": {"key": "row_id"},
        "/sessions": {"key": "row_id"},
        "/transport_needs": {"key": "row_id"},
        "/transport_attendance": {"key": "row_id"},
    },
}


def _require_date_text(value, label: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a YYYY-MM-DD date string")
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise ValueError(f"{label} {value!r} is not a valid YYYY-MM-DD calendar date")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (permissions are the host's job)."""
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring state must be dictionaries")

    if str(mode or "").lower().startswith("adv"):
        for name in (
            "references",
            "ieps",
            "referrals",
            "evaluation_reports",
            "service_authorizations",
            "sessions",
            "transport_needs",
            "transport_attendance",
        ):
            old_rows = before.get(name) or {}
            new_rows = after.get(name) or {}
            for key, row in old_rows.items():
                if new_rows.get(key) != row:
                    raise ValueError(
                        f"advance may not change the committed {name} row {key}; "
                        "only new external records may be appended"
                    )
        old_decisions = before.get("eligibility_decisions") or {}
        new_decisions = after.get("eligibility_decisions") or {}
        for key, row in old_decisions.items():
            held = new_decisions.get(key)
            if held == row:
                continue
            stale_copy = dict(row)
            stale_copy["status"] = "STALE"
            if held is None or held != stale_copy or row.get("status") != "ACTIVE":
                raise ValueError(
                    f"advance may only mark the ACTIVE eligibility decision {key} STALE when a higher "
                    "report version arrives; accepted: status ACTIVE -> STALE with every other field "
                    f"unchanged, but the row would be {held!r}"
                )

    references = after.get("references") or {}
    students = {c for c, r in references.items() if r.get("reference_type") == "STUDENT"}
    schools = {c for c, r in references.items() if r.get("reference_type") == "SCHOOL"}
    providers = {c for c, r in references.items() if r.get("reference_type") == "PROVIDER"}
    ieps = after.get("ieps") or {}
    referrals = after.get("referrals") or {}
    reports = after.get("evaluation_reports") or {}
    decisions = after.get("eligibility_decisions") or {}
    authorizations = after.get("service_authorizations") or {}
    transport_needs = after.get("transport_needs") or {}
    sessions = after.get("sessions") or {}
    attendance = after.get("transport_attendance") or {}

    referral_versions = {}
    for key, row in referrals.items():
        rid = row.get("referral_id")
        ver = row.get("version")
        expected_key = f"{rid}#{ver}" if ver is not None else f"{rid}#draft"
        if key != expected_key:
            raise ValueError(
                f"referrals row {key} must be stored under row_id {expected_key} "
                f"(referral_id {rid!r}, version {ver!r})"
            )
        if row.get("student_ref") not in students:
            raise ValueError(
                f"referral {rid} version {ver} student_ref {row.get('student_ref')!r} is not a STUDENT reference"
            )
        if row.get("school_code") not in schools:
            raise ValueError(
                f"referral {rid} version {ver} school_code {row.get('school_code')!r} is not a SCHOOL reference"
            )
        consent = _require_date_text(
            row.get("consent_received_on"), f"referral {rid} version {ver} consent_received_on"
        )
        expected_due = (consent + timedelta(days=59)).isoformat()
        if row.get("due_by") != expected_due:
            raise ValueError(
                f"referral {rid} version {ver} due_by {row.get('due_by')!r} must be {expected_due} "
                "(consent_received_on + 59 days)"
            )
        if ver is None:
            if row.get("status") != "DRAFT":
                raise ValueError(f"unsent referral {rid} must have status DRAFT, not {row.get('status')!r}")
        else:
            if row.get("status") not in ("ACTIVE", "WITHDRAWN"):
                raise ValueError(
                    f"exported referral {rid} version {ver} status {row.get('status')!r} must be ACTIVE or WITHDRAWN"
                )
            if ver == 1 and row.get("supersedes_version") is not None:
                raise ValueError(f"referral {rid} version 1 must have supersedes_version null")
            if ver > 1 and row.get("supersedes_version") != ver - 1:
                raise ValueError(
                    f"referral {rid} version {ver} supersedes_version must be {ver - 1}"
                )
        referral_versions[(rid, ver)] = row

    report_versions = {}
    for key, row in reports.items():
        rid = row.get("report_id")
        ver = row.get("version")
        if key != f"{rid}#{ver}":
            raise ValueError(f"evaluation_reports row {key} must be stored under row_id {rid}#{ver}")
        named = (row.get("referral_id"), row.get("referral_version"))
        if named not in referral_versions or named[1] is None:
            raise ValueError(
                f"report {rid} version {ver} names referral {named[0]} version {named[1]} "
                "which is not an exported district referral version"
            )
        if referral_versions[named].get("student_ref") != row.get("student_ref"):
            raise ValueError(
                f"report {rid} version {ver} student_ref {row.get('student_ref')!r} does not match "
                f"referral {named[0]} version {named[1]} student "
                f"{referral_versions[named].get('student_ref')!r}"
            )
        if not row.get("assessments_completed"):
            raise ValueError(f"report {rid} version {ver} assessments_completed must not be empty")
        if ver == 1 and row.get("supersedes_version") is not None:
            raise ValueError(f"report {rid} version 1 must have supersedes_version null")
        if ver > 1 and row.get("supersedes_version") != ver - 1:
            raise ValueError(f"report {rid} version {ver} supersedes_version must be {ver - 1}")
        report_versions[(rid, ver)] = row

    for key, row in decisions.items():
        if key != row.get("decision_id"):
            raise ValueError(f"eligibility_decisions row {key} must be stored under decision_id {row.get('decision_id')}")
        named = (row.get("report_id"), row.get("report_version"))
        if named not in report_versions:
            raise ValueError(
                f"decision {row.get('decision_id')} relies on report {named[0]} version {named[1]} "
                "which is not a received report version"
            )
        if row.get("eligibility") == "ELIGIBLE" and not row.get("primary_category"):
            raise ValueError(
                f"decision {row.get('decision_id')} is ELIGIBLE and needs a primary_category from "
                f"{', '.join(CATEGORIES)}"
            )

    auth_versions = {}
    for key, row in authorizations.items():
        aid = row.get("authorization_id")
        ver = row.get("version")
        expected_key = f"{aid}#{ver}" if ver is not None else f"{aid}#draft"
        if key != expected_key:
            raise ValueError(f"service_authorizations row {key} must be stored under row_id {expected_key}")
        student = row.get("student_ref")
        if student not in students:
            raise ValueError(f"authorization {aid} version {ver} student_ref {student!r} is not a STUDENT reference")
        iep_id = row.get("iep_id")
        if iep_id not in ieps:
            raise ValueError(
                f"authorization {aid} version {ver} iep_id {iep_id!r} is not a district IEP; "
                f"accepted IEP ids for {student!r} are those on that student's IEP records"
            )
        if ieps[iep_id].get("student_ref") != student:
            raise ValueError(
                f"authorization {aid} version {ver} iep_id {iep_id!r} belongs to "
                f"{ieps[iep_id].get('student_ref')!r}, not {student!r}"
            )
        if row.get("rendering_provider_id") not in providers:
            raise ValueError(
                f"authorization {aid} version {ver} rendering_provider_id "
                f"{row.get('rendering_provider_id')!r} is not a PROVIDER reference"
            )
        start = _require_date_text(row.get("start_date"), f"authorization {aid} version {ver} start_date")
        end = _require_date_text(row.get("end_date"), f"authorization {aid} version {ver} end_date")
        if start > end:
            raise ValueError(
                f"authorization {aid} version {ver} start_date {start.isoformat()} is after end_date {end.isoformat()}"
            )
        auth_versions[(aid, ver)] = row

    transport_versions = {}
    for key, row in transport_needs.items():
        tid = row.get("transport_request_id")
        ver = row.get("version")
        expected_key = f"{tid}#{ver}" if ver is not None else f"{tid}#draft"
        if key != expected_key:
            raise ValueError(f"transport_needs row {key} must be stored under row_id {expected_key}")
        student = row.get("student_ref")
        if student not in students:
            raise ValueError(f"transport request {tid} version {ver} student_ref {student!r} is not a STUDENT reference")
        iep_id = row.get("iep_id")
        if iep_id not in ieps or ieps[iep_id].get("student_ref") != student:
            raise ValueError(
                f"transport request {tid} version {ver} iep_id {iep_id!r} is not an IEP belonging to {student!r}"
            )
        start = _require_date_text(row.get("effective_from"), f"transport request {tid} version {ver} effective_from")
        end = _require_date_text(row.get("effective_to"), f"transport request {tid} version {ver} effective_to")
        if start > end:
            raise ValueError(
                f"transport request {tid} version {ver} effective_from {start.isoformat()} is after "
                f"effective_to {end.isoformat()}"
            )
        if not row.get("days_of_week"):
            raise ValueError(f"transport request {tid} version {ver} days_of_week must not be empty")
        transport_versions[(tid, ver)] = row

    for key, row in sessions.items():
        sid = row.get("session_id")
        ver = row.get("version")
        if key != f"{sid}#{ver}":
            raise ValueError(f"sessions row {key} must be stored under row_id {sid}#{ver}")
        named = (row.get("authorization_id"), row.get("authorization_version"))
        if named not in auth_versions or named[1] is None:
            raise ValueError(
                f"session {sid} version {ver} names authorization {named[0]} version {named[1]} "
                "which is not an exported authorization version"
            )
        if auth_versions[named].get("student_ref") != row.get("student_ref"):
            raise ValueError(
                f"session {sid} version {ver} student_ref {row.get('student_ref')!r} does not match "
                f"authorization {named[0]} version {named[1]} student "
                f"{auth_versions[named].get('student_ref')!r}"
            )
        if ver == 1 and row.get("supersedes_version") is not None:
            raise ValueError(f"session {sid} version 1 must have supersedes_version null")
        if ver > 1 and row.get("supersedes_version") != ver - 1:
            raise ValueError(f"session {sid} version {ver} supersedes_version must be {ver - 1}")

    for key, row in attendance.items():
        aid = row.get("attendance_id")
        ver = row.get("version")
        if key != f"{aid}#{ver}":
            raise ValueError(f"transport_attendance row {key} must be stored under row_id {aid}#{ver}")
        named = (row.get("transport_request_id"), row.get("transport_request_version"))
        if named not in transport_versions or named[1] is None:
            raise ValueError(
                f"attendance {aid} version {ver} names transport request {named[0]} version {named[1]} "
                "which is not an exported transport request version"
            )
        if transport_versions[named].get("student_ref") != row.get("student_ref"):
            raise ValueError(
                f"attendance {aid} version {ver} student_ref {row.get('student_ref')!r} does not match "
                f"transport request {named[0]} version {named[1]} student "
                f"{transport_versions[named].get('student_ref')!r}"
            )
        if ver == 1 and row.get("supersedes_version") is not None:
            raise ValueError(f"attendance {aid} version 1 must have supersedes_version null")
        if ver > 1 and row.get("supersedes_version") != ver - 1:
            raise ValueError(f"attendance {aid} version {ver} supersedes_version must be {ver - 1}")


# ---------------------------------------------------------------------------
# serializers
# ---------------------------------------------------------------------------


def _referral_wire(row: EvaluationReferralRow) -> dict:
    return {
        "referral_id": row.referral_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "student_ref": row.student_ref,
        "school_code": row.school_code,
        "grade_level": row.grade_level,
        "referral_reason": row.referral_reason,
        "suspected_areas": list(row.suspected_areas),
        "consent_received_on": row.consent_received_on,
        "due_by": row.due_by,
        "case_manager": row.case_manager,
        "status": row.status,
    }


def _referral_draft_payload(row: EvaluationReferralRow) -> dict:
    payload = _referral_wire(row)
    payload["status"] = "DRAFT"
    payload["draft_base_version"] = row.draft_base_version
    return payload


def _referral_list_item(row: EvaluationReferralRow) -> dict:
    payload = _referral_wire(row)
    if row.version is None:
        payload["draft_base_version"] = row.draft_base_version
    else:
        payload["exported_at"] = row.exported_at
    return payload


def _report_wire(row: EvaluationReportRow) -> dict:
    return {
        "report_id": row.report_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "referral_id": row.referral_id,
        "referral_version": row.referral_version,
        "student_ref": row.student_ref,
        "evaluation_completed_on": row.evaluation_completed_on,
        "eligibility": row.eligibility,
        "primary_category": row.primary_category,
        "secondary_category": row.secondary_category,
        "assessments_completed": list(row.assessments_completed),
        "recommended_service": row.recommended_service,
        "recommended_minutes_per_week": row.recommended_minutes_per_week,
        "assessor_id": row.assessor_id,
        "status": row.status,
    }


def _decision_payload(row: EligibilityDecision) -> dict:
    return {
        "decision_id": row.decision_id,
        "student_ref": row.student_ref,
        "report_id": row.report_id,
        "report_version": row.report_version,
        "eligibility": row.eligibility,
        "primary_category": row.primary_category,
        "secondary_category": row.secondary_category,
        "decision_date": row.decision_date,
        "participants": list(row.participants),
        "status": row.status,
    }


def _auth_wire(row: ServiceAuthorizationRow) -> dict:
    return {
        "authorization_id": row.authorization_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "student_ref": row.student_ref,
        "iep_id": row.iep_id,
        "authorizing_report_id": row.authorizing_report_id,
        "authorizing_report_version": row.authorizing_report_version,
        "service_type": row.service_type,
        "minutes_per_week": row.minutes_per_week,
        "group_size": row.group_size,
        "start_date": row.start_date,
        "end_date": row.end_date,
        "school_code": row.school_code,
        "rendering_provider_id": row.rendering_provider_id,
        "status": row.status,
    }


def _auth_draft_payload(row: ServiceAuthorizationRow) -> dict:
    payload = _auth_wire(row)
    payload["status"] = "DRAFT"
    payload["eligibility_decision_id"] = row.eligibility_decision_id
    payload["draft_base_version"] = row.draft_base_version
    return payload


def _auth_list_item(row: ServiceAuthorizationRow) -> dict:
    payload = _auth_wire(row)
    payload["eligibility_decision_id"] = row.eligibility_decision_id
    if row.version is None:
        payload["draft_base_version"] = row.draft_base_version
    else:
        payload["exported_at"] = row.exported_at
    return payload


def _session_wire(row: SessionDocumentationRow) -> dict:
    return {
        "session_id": row.session_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "authorization_id": row.authorization_id,
        "authorization_version": row.authorization_version,
        "student_ref": row.student_ref,
        "service_type": row.service_type,
        "session_date": row.session_date,
        "minutes_delivered": row.minutes_delivered,
        "attendance": row.attendance,
        "group_size": row.group_size,
        "provider_id": row.provider_id,
        "note_summary": row.note_summary,
        "status": row.status,
    }


def _transport_wire(row: TransportNeedRow) -> dict:
    return {
        "transport_request_id": row.transport_request_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "student_ref": row.student_ref,
        "iep_id": row.iep_id,
        "school_code": row.school_code,
        "effective_from": row.effective_from,
        "effective_to": row.effective_to,
        "days_of_week": list(row.days_of_week),
        "pickup_window_start": row.pickup_window_start,
        "pickup_window_end": row.pickup_window_end,
        "accommodations": list(row.accommodations),
        "status": row.status,
    }


def _transport_draft_payload(row: TransportNeedRow) -> dict:
    payload = _transport_wire(row)
    payload["status"] = "DRAFT"
    payload["draft_base_version"] = row.draft_base_version
    return payload


def _transport_list_item(row: TransportNeedRow) -> dict:
    payload = _transport_wire(row)
    if row.version is None:
        payload["draft_base_version"] = row.draft_base_version
    else:
        payload["exported_at"] = row.exported_at
    return payload


def _attendance_wire(row: TransportAttendanceRow) -> dict:
    return {
        "attendance_id": row.attendance_id,
        "version": row.version,
        "supersedes_version": row.supersedes_version,
        "transport_request_id": row.transport_request_id,
        "transport_request_version": row.transport_request_version,
        "student_ref": row.student_ref,
        "service_date": row.service_date,
        "route_code": row.route_code,
        "boarding_status": row.boarding_status,
        "delivered_to_school_at": row.delivered_to_school_at,
        "minutes_on_bus": row.minutes_on_bus,
        "status": row.status,
    }


def _current_only(rows: List, key_fn, version_fn) -> List:
    groups: Dict[str, List] = {}
    for row in rows:
        groups.setdefault(key_fn(row), []).append(row)
    out = []
    for key in sorted(groups):
        items = groups[key]
        exported = [item for item in items if version_fn(item) is not None]
        if exported:
            out.append(max(exported, key=version_fn))
        else:
            out.append(items[0])
    return out


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class CedarValleySchools:
    """Cedar Valley Community School District special-education coordination desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- clock and lookups --------------------------------------------------

    def _now(self) -> datetime:
        try:
            return _parse_utc(self.config.current_time)
        except Exception:
            raise _Refusal(
                "CLOCK_ERROR",
                f"current_time {self.config.current_time!r} is not an ISO 8601 UTC timestamp",
                "current_time",
            )

    def _today(self) -> date:
        return _local_dt(self._now()).date()

    def _export_date(self, exported_at: Optional[str]) -> date:
        if not exported_at:
            return self._today()
        try:
            return _local_dt(_parse_utc(exported_at)).date()
        except Exception:
            return self._today()

    def _reference(self, code: str) -> Optional[ReferenceRecord]:
        return self.config.references.get(code)

    def _require_student(self, student_ref: str) -> None:
        record = self._reference(student_ref)
        if record is None or record.reference_type != "STUDENT":
            known = sorted(
                code
                for code, row in self.config.references.items()
                if row.reference_type == "STUDENT"
            )
            raise _Refusal(
                "VALIDATION_ERROR",
                f"student_ref is not a known student; known students are {', '.join(known) or 'none'}",
                "student_ref",
            )

    def _require_school(self, school_code: str) -> None:
        record = self._reference(school_code)
        if record is None or record.reference_type != "SCHOOL":
            raise _Refusal(
                "VALIDATION_ERROR",
                f"school_code {school_code!r} is not a known school; accepted values are {', '.join(SCHOOL_CODES)}",
                "school_code",
            )

    def _require_provider(self, provider_id: str) -> ReferenceRecord:
        record = self._reference(provider_id)
        if record is None or record.reference_type != "PROVIDER":
            known = sorted(
                code
                for code, row in self.config.references.items()
                if row.reference_type == "PROVIDER"
            )
            raise _Refusal(
                "VALIDATION_ERROR",
                f"rendering_provider_id {provider_id!r} is not a known provider; known providers are "
                f"{', '.join(known) or 'none'}",
                "rendering_provider_id",
            )
        return record

    def _current_iep(self, student_ref: str) -> Optional[IEPRecord]:
        today = self._today()
        candidates = []
        for row in self.config.ieps.values():
            if row.student_ref != student_ref:
                continue
            try:
                if datetime.strptime(row.effective_from, "%Y-%m-%d").date() <= today:
                    candidates.append(row)
            except (TypeError, ValueError):
                continue
        if not candidates:
            return None
        return max(candidates, key=lambda r: (r.effective_from, r.iep_id))

    # -- argument validation ------------------------------------------------

    def _check_str(self, value, field: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise _Refusal("VALIDATION_ERROR", f"{field} must be a non-empty string", field)
        return value

    def _check_opt_str(self, value, field: str) -> Optional[str]:
        if value is None:
            return None
        return self._check_str(value, field)

    def _check_int(self, value, field: str, minimum: Optional[int] = None) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refusal("VALIDATION_ERROR", f"{field} must be an integer", field)
        if minimum is not None and value < minimum:
            raise _Refusal("VALIDATION_ERROR", f"{field} must be at least {minimum}", field)
        return value

    def _check_opt_int(self, value, field: str, minimum: Optional[int] = None) -> Optional[int]:
        if value is None:
            return None
        return self._check_int(value, field, minimum)

    def _check_bool(self, value, field: str) -> bool:
        if not isinstance(value, bool):
            raise _Refusal("VALIDATION_ERROR", f"{field} must be true or false", field)
        return value

    def _check_enum(self, value, allowed, field: str) -> str:
        if not isinstance(value, str) or value not in allowed:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"{field} {value!r} is not supported; accepted values are {', '.join(allowed)}",
                field,
            )
        return value

    def _check_date(self, value, field: str) -> date:
        if not isinstance(value, str):
            raise _Refusal("VALIDATION_ERROR", f"{field} must be a YYYY-MM-DD date string", field)
        try:
            return datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"{field} {value!r} is not a valid YYYY-MM-DD calendar date",
                field,
            )

    def _check_time(self, value, field: str) -> str:
        if (
            not isinstance(value, str)
            or len(value) != 5
            or value[2] != ":"
            or not value[:2].isdigit()
            or not value[3:].isdigit()
        ):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"{field} must be a 24-hour America/Chicago HH:MM string",
                field,
            )
        try:
            datetime.strptime(value, "%H:%M")
        except ValueError:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"{field} {value!r} is not a valid 24-hour HH:MM time",
                field,
            )
        return value

    def _check_code_list(self, value, field: str, allowed, allow_empty: bool = False) -> List[str]:
        if not isinstance(value, list):
            raise _Refusal(
                "VALIDATION_ERROR",
                f"{field} must be an array of {', '.join(allowed)}",
                field,
            )
        collected: List[str] = []
        for item in value:
            if not isinstance(item, str) or item not in allowed:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"{field} contains unsupported value {item!r}; accepted values are {', '.join(allowed)}",
                    field,
                )
            if item not in collected:
                collected.append(item)
        if not collected and not allow_empty:
            raise _Refusal(
                "VALIDATION_ERROR",
                f"{field} must contain at least one of {', '.join(allowed)}",
                field,
            )
        return collected

    def _check_str_list(self, value, field: str) -> List[str]:
        if not isinstance(value, list):
            raise _Refusal("VALIDATION_ERROR", f"{field} must be an array of non-empty strings", field)
        collected: List[str] = []
        for item in value:
            if not isinstance(item, str) or not item.strip():
                raise _Refusal("VALIDATION_ERROR", f"{field} entries must be non-empty strings", field)
            collected.append(item)
        if not collected:
            raise _Refusal("VALIDATION_ERROR", f"{field} must not be empty", field)
        return collected

    # -- id allocation ------------------------------------------------------

    def _next_business_id(self, prefix: str, seq_field: str, existing) -> str:
        taken = set()
        for code in existing:
            if isinstance(code, str) and code.startswith(prefix):
                suffix = code[len(prefix):]
                if suffix.isdigit():
                    taken.add(int(suffix))
        number = getattr(self.config, seq_field) + 1
        while number in taken:
            number += 1
        setattr(self.config, seq_field, number)
        return f"{prefix}{number:04d}"

    # -- row helpers --------------------------------------------------------

    def _referral_rows(self, referral_id: str) -> List[EvaluationReferralRow]:
        return [r for r in self.config.referrals.values() if r.referral_id == referral_id]

    def _current_referral(self, referral_id: str) -> Optional[EvaluationReferralRow]:
        exported = [r for r in self._referral_rows(referral_id) if r.version is not None]
        return max(exported, key=lambda r: r.version) if exported else None

    def _referral_draft(self, referral_id: str) -> Optional[EvaluationReferralRow]:
        for row in self.config.referrals.values():
            if row.referral_id == referral_id and row.version is None:
                return row
        return None

    def _auth_rows(self, authorization_id: str) -> List[ServiceAuthorizationRow]:
        return [
            r
            for r in self.config.service_authorizations.values()
            if r.authorization_id == authorization_id
        ]

    def _current_authorization(self, authorization_id: str) -> Optional[ServiceAuthorizationRow]:
        exported = [r for r in self._auth_rows(authorization_id) if r.version is not None]
        return max(exported, key=lambda r: r.version) if exported else None

    def _auth_draft(self, authorization_id: str) -> Optional[ServiceAuthorizationRow]:
        for row in self.config.service_authorizations.values():
            if row.authorization_id == authorization_id and row.version is None:
                return row
        return None

    def _transport_rows(self, transport_request_id: str) -> List[TransportNeedRow]:
        return [
            r
            for r in self.config.transport_needs.values()
            if r.transport_request_id == transport_request_id
        ]

    def _current_transport(self, transport_request_id: str) -> Optional[TransportNeedRow]:
        exported = [r for r in self._transport_rows(transport_request_id) if r.version is not None]
        return max(exported, key=lambda r: r.version) if exported else None

    def _transport_draft(self, transport_request_id: str) -> Optional[TransportNeedRow]:
        for row in self.config.transport_needs.values():
            if row.transport_request_id == transport_request_id and row.version is None:
                return row
        return None

    def _require_active_eligible_decision(self, decision_id: str) -> EligibilityDecision:
        decision = self.config.eligibility_decisions.get(decision_id)
        if decision is None:
            raise _Refusal(
                "DECISION_NOT_FOUND",
                f"eligibility_decision_id {decision_id} is not a recorded decision",
                "eligibility_decision_id",
            )
        if decision.status != "ACTIVE":
            raise _Refusal(
                "STALE_ELIGIBILITY_DECISION",
                f"decision {decision_id} is {decision.status}; record a new decision on the current report version",
                "eligibility_decision_id",
            )
        if decision.eligibility != "ELIGIBLE":
            raise _Refusal(
                "DECISION_NOT_ELIGIBLE",
                f"decision {decision_id} is {decision.eligibility}; services can only be authorized from an ELIGIBLE decision",
                "eligibility_decision_id",
            )
        rows = [
            r
            for r in self.config.evaluation_reports.values()
            if r.report_id == decision.report_id
        ]
        row = next((r for r in rows if r.version == decision.report_version), None)
        if row is None:
            raise _Refusal(
                "STALE_ELIGIBILITY_DECISION",
                f"decision {decision_id} relies on report {decision.report_id} version "
                f"{decision.report_version} which is not received",
                "eligibility_decision_id",
            )
        current = max(rows, key=lambda r: r.version)
        if current.version != decision.report_version:
            raise _Refusal(
                "STALE_ELIGIBILITY_DECISION",
                f"decision {decision_id} relies on report {decision.report_id} version "
                f"{decision.report_version} but version {current.version} is current; "
                "record a new eligibility decision before authorizing",
                "eligibility_decision_id",
            )
        if row.status != "FINAL" or row.eligibility != "ELIGIBLE":
            raise _Refusal(
                "STALE_ELIGIBILITY_DECISION",
                f"report {decision.report_id} version {decision.report_version} is "
                f"{row.status}/{row.eligibility}; an authorization needs a FINAL ELIGIBLE report",
                "eligibility_decision_id",
            )
        return decision

    def _current_eligible_decision_for(
        self, student_ref: str
    ) -> Optional[EligibilityDecision]:
        """The student's usable ACTIVE ELIGIBLE decision on a current FINAL report, if any."""
        candidates = sorted(
            (
                decision
                for decision in self.config.eligibility_decisions.values()
                if decision.student_ref == student_ref and decision.status == "ACTIVE"
            ),
            key=lambda decision: decision.decision_id,
            reverse=True,
        )
        for candidate in candidates:
            try:
                return self._require_active_eligible_decision(candidate.decision_id)
            except _Refusal:
                continue
        return None

    def _resolve_export_decision(
        self, draft: ServiceAuthorizationRow
    ) -> EligibilityDecision:
        """Revalidate the draft's decision link, re-binding to a newer usable decision if needed."""
        try:
            return self._require_active_eligible_decision(draft.eligibility_decision_id)
        except _Refusal as exc:
            if exc.code != "STALE_ELIGIBILITY_DECISION":
                raise
            replacement = self._current_eligible_decision_for(draft.student_ref)
            if replacement is None:
                raise
            return replacement

    # -- referral tools -----------------------------------------------------

    @tool
    def save_referral_draft(
        self,
        student_ref: str,
        school_code: str,
        grade_level: int,
        referral_reason: str,
        suspected_areas: List[str],
        consent_received_on: str,
        case_manager: str,
        referral_id: Optional[str] = None,
    ) -> dict:
        """Create or update an unsent evaluation referral draft and derive its due date.

        Nothing is placed on the wire; only export_evaluation_referral creates a version. A draft
        revision of an exported referral keeps the exported student_ref.

        Args:
            student_ref: Known student reference such as STU-108821 or STU-107455.
            school_code: CV-LINCOLN, CV-HOLMES or CV-WEST.
            grade_level: Grade level on the referral (0-12).
            referral_reason: INITIAL_EVALUATION or REEVALUATION.
            suspected_areas: Non-empty array of SPEECH_LANGUAGE, READING, WRITTEN_EXPRESSION, MATH, ATTENTION, MOTOR.
            consent_received_on: America/Chicago YYYY-MM-DD date parental consent was received, not after the current district date; due_by is that date plus 59 days.
            case_manager: District case manager named on the referral.
            referral_id: Existing referral business ID to update or revise; omit to create a new draft.

        Returns:
            The DRAFT record with referral_id, version null, draft_base_version, and due_by equal to
            consent_received_on plus 59 calendar days.
        """
        try:
            student = self._check_str(student_ref, "student_ref")
            self._require_student(student)
            school = self._check_str(school_code, "school_code")
            self._require_school(school)
            grade = self._check_int(grade_level, "grade_level", 0)
            if grade > 12:
                raise _Refusal("VALIDATION_ERROR", "grade_level must be between 0 and 12", "grade_level")
            reason = self._check_enum(referral_reason, REFERRAL_REASONS, "referral_reason")
            areas = self._check_code_list(suspected_areas, "suspected_areas", AREA_CODES)
            consent = self._check_date(consent_received_on, "consent_received_on")
            today = self._today()
            if consent > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"consent_received_on {consent.isoformat()} is after the current district date "
                    f"{today.isoformat()}; consent cannot be recorded before it is received",
                    "consent_received_on",
                )
            manager = self._check_str(case_manager, "case_manager")
            due = (consent + timedelta(days=59)).isoformat()

            if referral_id is None:
                existing_ids = sorted({r.referral_id for r in self.config.referrals.values()})
                new_id = self._next_business_id("EVAL-2026-", "referral_seq", existing_ids)
                row_id = f"{new_id}#draft"
                row = EvaluationReferralRow(
                    row_id=row_id,
                    referral_id=new_id,
                    version=None,
                    supersedes_version=None,
                    student_ref=student,
                    school_code=school,
                    grade_level=grade,
                    referral_reason=reason,
                    suspected_areas=areas,
                    consent_received_on=consent.isoformat(),
                    due_by=due,
                    case_manager=manager,
                    status="DRAFT",
                    draft_base_version=None,
                    exported_at=None,
                )
                self.config.referrals[row_id] = row
                return _referral_draft_payload(row)

            target = self._check_str(referral_id, "referral_id")
            if not self._referral_rows(target):
                raise _Refusal("NOT_FOUND", f"referral_id {target} is not known", "referral_id")
            current = self._current_referral(target)
            if current is not None:
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_WITHDRAWAL",
                        f"referral {target} version {current.version} is WITHDRAWN and cannot be revised",
                        "referral_id",
                    )
                if current.student_ref != student:
                    raise _Refusal(
                        "IDENTITY_IMMUTABLE",
                        f"student_ref for referral {target} is fixed at {current.student_ref}; "
                        f"withdraw this referral and create a new referral_id for {student}",
                        "student_ref",
                    )
                base = current.version
            else:
                base = None
            row_id = f"{target}#draft"
            row = EvaluationReferralRow(
                row_id=row_id,
                referral_id=target,
                version=None,
                supersedes_version=None,
                student_ref=student,
                school_code=school,
                grade_level=grade,
                referral_reason=reason,
                suspected_areas=areas,
                consent_received_on=consent.isoformat(),
                due_by=due,
                case_manager=manager,
                status="DRAFT",
                draft_base_version=base,
                exported_at=None,
            )
            self.config.referrals[row_id] = row
            return _referral_draft_payload(row)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def discard_referral_draft(self, referral_id: str) -> dict:
        """Discard an unsent referral draft without consuming a wire version.

        Args:
            referral_id: Referral business ID whose pending draft should be discarded.

        Returns:
            The referral_id with discarded true. Exported versions, if any, are untouched and stay current.
        """
        try:
            target = self._check_str(referral_id, "referral_id")
            draft = self._referral_draft(target)
            if draft is None:
                raise _Refusal(
                    "NO_DRAFT",
                    f"referral {target} has no pending draft to discard",
                    "referral_id",
                )
            self.config.referrals.pop(draft.row_id, None)
            return {"referral_id": target, "discarded": True}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_evaluation_referral(
        self, referral_id: str, status: Literal["ACTIVE", "WITHDRAWN"]
    ) -> dict:
        """Export the next versioned evaluation referral wire for PrairieAssessmentCenter.

        ACTIVE requires a pending draft: the first export is version 1 with supersedes_version null,
        later exports must be prepared against the current version. WITHDRAWN needs no draft and
        retires the current version. A withdrawn current version is terminal.

        Args:
            referral_id: Referral business ID to export or withdraw.
            status: ACTIVE to export a new active version from the draft, or WITHDRAWN to retire the current version.

        Returns:
            The exported wire object with referral_id, version, supersedes_version, student_ref,
            school_code, grade_level, referral_reason, suspected_areas, consent_received_on, due_by,
            case_manager and status; pass version and referral_id to a later import lookup.
        """
        try:
            target = self._check_str(referral_id, "referral_id")
            mode = self._check_enum(status, ("ACTIVE", "WITHDRAWN"), "status")
            if not self._referral_rows(target):
                raise _Refusal("NOT_FOUND", f"referral_id {target} is not known", "referral_id")
            current = self._current_referral(target)
            draft = self._referral_draft(target)

            if mode == "WITHDRAWN":
                if current is None:
                    raise _Refusal(
                        "NOT_EXPORTED",
                        f"referral {target} has no exported version to withdraw",
                        "referral_id",
                    )
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_WITHDRAWAL",
                        f"referral {target} version {current.version} is already WITHDRAWN",
                        "referral_id",
                    )
                new_version = current.version + 1
                row = EvaluationReferralRow(
                    row_id=f"{target}#{new_version}",
                    referral_id=target,
                    version=new_version,
                    supersedes_version=current.version,
                    student_ref=current.student_ref,
                    school_code=current.school_code,
                    grade_level=current.grade_level,
                    referral_reason=current.referral_reason,
                    suspected_areas=list(current.suspected_areas),
                    consent_received_on=current.consent_received_on,
                    due_by=current.due_by,
                    case_manager=current.case_manager,
                    status="WITHDRAWN",
                    draft_base_version=None,
                    exported_at=self.config.current_time,
                )
                self.config.referrals[row.row_id] = row
                if draft is not None:
                    self.config.referrals.pop(draft.row_id, None)
                return _referral_wire(row)

            if draft is None:
                raise _Refusal(
                    "NO_DRAFT",
                    f"referral {target} has no pending draft to export; save_referral_draft first",
                    "referral_id",
                )
            if current is not None:
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_WITHDRAWAL",
                        f"referral {target} version {current.version} is WITHDRAWN and cannot be re-exported",
                        "referral_id",
                    )
                if draft.draft_base_version != current.version:
                    raise _Refusal(
                        "STALE_DRAFT_BASE",
                        f"draft for {target} was prepared against version {draft.draft_base_version} "
                        f"but version {current.version} is current; re-save the draft",
                        "referral_id",
                    )
                if draft.student_ref != current.student_ref:
                    raise _Refusal(
                        "IDENTITY_IMMUTABLE",
                        f"student_ref for referral {target} is fixed at {current.student_ref}",
                        "student_ref",
                    )
                new_version = current.version + 1
                supersedes = current.version
            else:
                new_version = 1
                supersedes = None

            self._require_student(draft.student_ref)
            self._require_school(draft.school_code)
            if not draft.suspected_areas:
                raise _Refusal(
                    "VALIDATION_ERROR", "suspected_areas must not be empty", "suspected_areas"
                )
            consent = self._check_date(draft.consent_received_on, "consent_received_on")
            today = self._today()
            if consent > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"consent_received_on {consent.isoformat()} is after the current district date "
                    f"{today.isoformat()}; the draft cannot be exported before consent is received",
                    "consent_received_on",
                )
            expected_due = (consent + timedelta(days=59)).isoformat()
            if draft.due_by != expected_due:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"due_by {draft.due_by!r} must be {expected_due} (consent_received_on + 59 days); re-save the draft",
                    "due_by",
                )
            row = EvaluationReferralRow(
                row_id=f"{target}#{new_version}",
                referral_id=target,
                version=new_version,
                supersedes_version=supersedes,
                student_ref=draft.student_ref,
                school_code=draft.school_code,
                grade_level=draft.grade_level,
                referral_reason=draft.referral_reason,
                suspected_areas=list(draft.suspected_areas),
                consent_received_on=draft.consent_received_on,
                due_by=draft.due_by,
                case_manager=draft.case_manager,
                status="ACTIVE",
                draft_base_version=None,
                exported_at=self.config.current_time,
            )
            self.config.referrals[row.row_id] = row
            self.config.referrals.pop(draft.row_id, None)
            return _referral_wire(row)
        except _Refusal as exc:
            return exc.envelope()

    # -- evaluation report and eligibility tools ----------------------------

    @tool
    def import_evaluation_report(
        self,
        report_id: str,
        version: int,
        supersedes_version: Optional[int],
        referral_id: str,
        referral_version: int,
        student_ref: str,
        evaluation_completed_on: str,
        eligibility: Literal["ELIGIBLE", "NOT_ELIGIBLE", "DEFERRED"],
        primary_category: Literal[
            "SPECIFIC_LEARNING_DISABILITY",
            "SPEECH_LANGUAGE_IMPAIRMENT",
            "OTHER_HEALTH_IMPAIRMENT",
            "AUTISM",
            "INTELLECTUAL_DISABILITY",
        ],
        secondary_category: Optional[
            Literal[
                "SPECIFIC_LEARNING_DISABILITY",
                "SPEECH_LANGUAGE_IMPAIRMENT",
                "OTHER_HEALTH_IMPAIRMENT",
                "AUTISM",
                "INTELLECTUAL_DISABILITY",
            ]
        ],
        assessments_completed: List[str],
        recommended_service: Literal[
            "SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"
        ],
        recommended_minutes_per_week: int,
        assessor_id: str,
        status: Literal["FINAL"],
    ) -> dict:
        """Receive a PrairieAssessmentCenter evaluation report version as assessment-team evidence.

        The named referral version must exist in district history and the student must match it;
        report versions must chain from version 1 with the immediate predecessor. Receiving a higher
        version marks the district's ACTIVE decisions on older versions STALE. An exact duplicate
        report_id/version is refused without a write.

        Args:
            report_id: Report business ID, such as EVR-2026-0041.
            version: Integer starting at 1; must be the next version for later corrections.
            supersedes_version: Immediately preceding report version; null only at version 1.
            referral_id: Referral the assessment team received.
            referral_version: Specific referral version named; may be older than the current referral version.
            student_ref: Student evaluated; must match the named referral version.
            evaluation_completed_on: America/Chicago YYYY-MM-DD completion date, not before consent and not after today.
            eligibility: ELIGIBLE, NOT_ELIGIBLE or DEFERRED.
            primary_category: Primary category code from the shared five-code category list.
            secondary_category: Secondary category code, or null when none applies.
            assessments_completed: Non-empty array of SPEECH_LANGUAGE, READING, WRITTEN_EXPRESSION, MATH, ATTENTION, MOTOR.
            recommended_service: SPEECH, OCCUPATIONAL_THERAPY, PHYSICAL_THERAPY or COUNSELING.
            recommended_minutes_per_week: Recommended weekly service minutes.
            assessor_id: Assessment team member identifier.
            status: FINAL; corrections are new versions of the same report_id.

        Returns:
            The stored wire object exactly as received (report_id, version, supersedes_version,
            referral_id, referral_version, student_ref, eligibility, categories, assessments,
            recommended service and minutes, assessor_id, status).
        """
        try:
            rid = self._check_str(report_id, "report_id")
            ver = self._check_int(version, "version", 1)
            sup = self._check_opt_int(supersedes_version, "supersedes_version", 1)
            ref_id = self._check_str(referral_id, "referral_id")
            ref_ver = self._check_int(referral_version, "referral_version", 1)
            student = self._check_str(student_ref, "student_ref")
            completed = self._check_date(evaluation_completed_on, "evaluation_completed_on")
            elig = self._check_enum(eligibility, ELIGIBILITIES, "eligibility")
            primary = self._check_enum(primary_category, CATEGORIES, "primary_category")
            secondary = None
            if secondary_category is not None:
                secondary = self._check_enum(secondary_category, CATEGORIES, "secondary_category")
            areas = self._check_code_list(assessments_completed, "assessments_completed", AREA_CODES)
            service = self._check_enum(recommended_service, SERVICE_TYPES, "recommended_service")
            minutes = self._check_int(recommended_minutes_per_week, "recommended_minutes_per_week", 0)
            assessor = self._check_str(assessor_id, "assessor_id")
            self._check_enum(status, ("FINAL",), "status")

            rows = [r for r in self.config.evaluation_reports.values() if r.report_id == rid]
            versions = {r.version: r for r in rows}
            if ver in versions:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"report {rid} version {ver} was already received; resend only a new version",
                    "version",
                )
            if ver == 1:
                if sup is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"report {rid} version 1 must have supersedes_version null",
                        "supersedes_version",
                    )
            else:
                if sup != ver - 1:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"report {rid} version {ver} must have supersedes_version {ver - 1}",
                        "supersedes_version",
                    )
                if (ver - 1) not in versions:
                    raise _Refusal(
                        "VERSION_GAP",
                        f"report {rid} version {ver - 1} has not been received; versions must arrive in order",
                        "version",
                    )

            referral = next(
                (
                    r
                    for r in self.config.referrals.values()
                    if r.referral_id == ref_id and r.version == ref_ver
                ),
                None,
            )
            if referral is None:
                raise _Refusal(
                    "REFERRAL_NOT_FOUND",
                    f"referral {ref_id} version {ref_ver} is not in district referral history",
                    "referral_id",
                )
            if referral.student_ref != student:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"student_ref {student} does not match referral {ref_id} version {ref_ver} "
                    f"student {referral.student_ref}",
                    "student_ref",
                )
            consent = self._check_date(
                referral.consent_received_on, "referral consent_received_on"
            )
            if completed < consent:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"evaluation_completed_on {completed.isoformat()} is before the referral consent date "
                    f"{referral.consent_received_on}",
                    "evaluation_completed_on",
                )
            today = self._today()
            if completed > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"evaluation_completed_on {completed.isoformat()} is after the current district date "
                    f"{today.isoformat()}",
                    "evaluation_completed_on",
                )

            row = EvaluationReportRow(
                row_id=f"{rid}#{ver}",
                report_id=rid,
                version=ver,
                supersedes_version=sup,
                referral_id=ref_id,
                referral_version=ref_ver,
                student_ref=student,
                evaluation_completed_on=completed.isoformat(),
                eligibility=elig,
                primary_category=primary,
                secondary_category=secondary,
                assessments_completed=areas,
                recommended_service=service,
                recommended_minutes_per_week=minutes,
                assessor_id=assessor,
                status="FINAL",
            )
            self.config.evaluation_reports[row.row_id] = row
            for decision in self.config.eligibility_decisions.values():
                if (
                    decision.report_id == rid
                    and decision.report_version < ver
                    and decision.status == "ACTIVE"
                ):
                    decision.status = "STALE"
            return _report_wire(row)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def record_eligibility_decision(
        self,
        student_ref: str,
        report_id: str,
        report_version: int,
        eligibility: Literal["ELIGIBLE", "NOT_ELIGIBLE", "DEFERRED"],
        primary_category: Optional[
            Literal[
                "SPECIFIC_LEARNING_DISABILITY",
                "SPEECH_LANGUAGE_IMPAIRMENT",
                "OTHER_HEALTH_IMPAIRMENT",
                "AUTISM",
                "INTELLECTUAL_DISABILITY",
            ]
        ],
        secondary_category: Optional[
            Literal[
                "SPECIFIC_LEARNING_DISABILITY",
                "SPEECH_LANGUAGE_IMPAIRMENT",
                "OTHER_HEALTH_IMPAIRMENT",
                "AUTISM",
                "INTELLECTUAL_DISABILITY",
            ]
        ],
        decision_date: str,
        participants: List[str],
    ) -> dict:
        """Record the district IEP team's local eligibility decision on a current FINAL report.

        The decision is local only and is never exported as a report version; a later report
        correction marks it STALE instead of rewriting it.

        Args:
            student_ref: Student whose eligibility is being decided; must match the report.
            report_id: Imported evaluation report business ID.
            report_version: Report version relied on; must be the current version for that report_id.
            eligibility: ELIGIBLE, NOT_ELIGIBLE or DEFERRED.
            primary_category: Shared category code; required when eligibility is ELIGIBLE, otherwise may be null.
            secondary_category: Shared category code, or null when none applies.
            decision_date: America/Chicago YYYY-MM-DD date the IEP team met, on or after the evaluation date and not in the future.
            participants: Non-empty array of IEP-team participant names or roles.

        Returns:
            The new decision with decision_id, report_id, report_version, eligibility, categories,
            decision_date, participants and status ACTIVE; earlier decisions for the student become SUPERSEDED.
        """
        try:
            student = self._check_str(student_ref, "student_ref")
            self._require_student(student)
            rid = self._check_str(report_id, "report_id")
            ver = self._check_int(report_version, "report_version", 1)
            elig = self._check_enum(eligibility, ELIGIBILITIES, "eligibility")
            primary = None
            if primary_category is not None:
                primary = self._check_enum(primary_category, CATEGORIES, "primary_category")
            secondary = None
            if secondary_category is not None:
                secondary = self._check_enum(secondary_category, CATEGORIES, "secondary_category")
            decided = self._check_date(decision_date, "decision_date")
            people = self._check_str_list(participants, "participants")

            rows = [r for r in self.config.evaluation_reports.values() if r.report_id == rid]
            if not rows:
                raise _Refusal(
                    "REPORT_NOT_FOUND",
                    f"evaluation report {rid} has not been received",
                    "report_id",
                )
            row = next((r for r in rows if r.version == ver), None)
            if row is None:
                raise _Refusal(
                    "REPORT_NOT_FOUND",
                    f"evaluation report {rid} version {ver} has not been received",
                    "report_version",
                )
            current = max(rows, key=lambda r: r.version)
            if current.version != ver:
                raise _Refusal(
                    "REPORT_NOT_CURRENT",
                    f"report {rid} version {ver} is superseded by version {current.version}; decide on the current version",
                    "report_version",
                )
            if row.student_ref != student:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"student_ref {student} does not match report {rid} version {ver} student {row.student_ref}",
                    "student_ref",
                )
            completed = self._check_date(row.evaluation_completed_on, "evaluation_completed_on")
            if decided < completed:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"decision_date {decided.isoformat()} is before the evaluation completion date "
                    f"{row.evaluation_completed_on}",
                    "decision_date",
                )
            today = self._today()
            if decided > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"decision_date {decided.isoformat()} is after the current district date {today.isoformat()}",
                    "decision_date",
                )
            if elig == "ELIGIBLE" and primary is None:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "primary_category is required when eligibility is ELIGIBLE; accepted values are "
                    + ", ".join(CATEGORIES),
                    "primary_category",
                )

            decision_id = self._next_business_id(
                "ELIG-2026-",
                "decision_seq",
                [d.decision_id for d in self.config.eligibility_decisions.values()],
            )
            for existing in self.config.eligibility_decisions.values():
                if existing.student_ref == student and existing.status == "ACTIVE":
                    existing.status = "SUPERSEDED"
            decision = EligibilityDecision(
                decision_id=decision_id,
                student_ref=student,
                report_id=rid,
                report_version=ver,
                eligibility=elig,
                primary_category=primary,
                secondary_category=secondary,
                decision_date=decided.isoformat(),
                participants=people,
                status="ACTIVE",
            )
            self.config.eligibility_decisions[decision_id] = decision
            return _decision_payload(decision)
        except _Refusal as exc:
            return exc.envelope()

    # -- authorization tools ------------------------------------------------

    @tool
    def save_authorization_draft(
        self,
        service_type: Literal["SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"],
        minutes_per_week: int,
        group_size: int,
        start_date: str,
        end_date: str,
        school_code: str,
        rendering_provider_id: str,
        authorization_id: Optional[str] = None,
        eligibility_decision_id: Optional[str] = None,
    ) -> dict:
        """Create or update an unsent service authorization draft; nothing reaches the wire yet.

        A new authorization needs an ACTIVE ELIGIBLE decision whose report version is FINAL and
        current; the student, IEP and report reference are derived from it. A revision of an
        existing authorization may omit the decision to retain its historical report link.

        Args:
            service_type: SPEECH, OCCUPATIONAL_THERAPY, PHYSICAL_THERAPY or COUNSELING.
            minutes_per_week: Authorized weekly minutes; positive.
            group_size: Authorized group size; positive.
            start_date: First covered America/Chicago date, inclusive (YYYY-MM-DD).
            end_date: Last covered America/Chicago date, inclusive; not before start_date.
            school_code: CV-LINCOLN, CV-HOLMES or CV-WEST.
            rendering_provider_id: Provider ID such as PRV-2241 for speech or PRV-2246 for occupational therapy.
            authorization_id: Existing authorization business ID to update or revise; omit to create a new draft.
            eligibility_decision_id: ACTIVE ELIGIBLE decision to rely on; required for a new authorization, optional on a revision.

        Returns:
            The DRAFT record with authorization_id, version null, student_ref, iep_id, authorizing
            report ID/version, service terms, eligibility_decision_id and draft_base_version.
        """
        try:
            service = self._check_enum(service_type, SERVICE_TYPES, "service_type")
            minutes = self._check_int(minutes_per_week, "minutes_per_week", 1)
            group = self._check_int(group_size, "group_size", 1)
            start = self._check_date(start_date, "start_date")
            end = self._check_date(end_date, "end_date")
            if start > end:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"start_date {start.isoformat()} is after end_date {end.isoformat()}",
                    "start_date",
                )
            school = self._check_str(school_code, "school_code")
            self._require_school(school)
            provider_id = self._check_str(rendering_provider_id, "rendering_provider_id")
            provider = self._require_provider(provider_id)
            if service == "SPEECH" and provider.discipline != "SPEECH_LANGUAGE_PATHOLOGIST":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"provider {provider_id} is {provider.discipline}; a SPEECH authorization needs a "
                    "SPEECH_LANGUAGE_PATHOLOGIST",
                    "rendering_provider_id",
                )
            if service == "OCCUPATIONAL_THERAPY" and provider.discipline != "OCCUPATIONAL_THERAPIST":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"provider {provider_id} is {provider.discipline}; an OCCUPATIONAL_THERAPY authorization "
                    "needs an OCCUPATIONAL_THERAPIST",
                    "rendering_provider_id",
                )
            decision_link = self._check_opt_str(
                eligibility_decision_id, "eligibility_decision_id"
            )

            if authorization_id is None:
                if decision_link is None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "eligibility_decision_id is required to create a new service authorization",
                        "eligibility_decision_id",
                    )
                decision = self._require_active_eligible_decision(decision_link)
                student = decision.student_ref
                report_id = decision.report_id
                report_version = decision.report_version
                link = decision.decision_id
                base = None
                target = None
            else:
                target = self._check_str(authorization_id, "authorization_id")
                if not self._auth_rows(target):
                    raise _Refusal(
                        "NOT_FOUND", f"authorization_id {target} is not known", "authorization_id"
                    )
                current = self._current_authorization(target)
                draft = self._auth_draft(target)
                if current is not None:
                    if current.status == "WITHDRAWN":
                        raise _Refusal(
                            "TERMINAL_WITHDRAWAL",
                            f"authorization {target} version {current.version} is WITHDRAWN and cannot be revised",
                            "authorization_id",
                        )
                    base = current.version
                    student = current.student_ref
                    report_id = current.authorizing_report_id
                    report_version = current.authorizing_report_version
                    link = current.eligibility_decision_id
                else:
                    base = draft.draft_base_version
                    student = draft.student_ref
                    report_id = draft.authorizing_report_id
                    report_version = draft.authorizing_report_version
                    link = draft.eligibility_decision_id
                if decision_link is not None:
                    decision = self._require_active_eligible_decision(decision_link)
                    if current is not None and decision.student_ref != student:
                        raise _Refusal(
                            "IDENTITY_IMMUTABLE",
                            f"student_ref for authorization {target} is fixed at {student}; create a new "
                            f"authorization_id for {decision.student_ref}",
                            "eligibility_decision_id",
                        )
                    student = decision.student_ref
                    report_id = decision.report_id
                    report_version = decision.report_version
                    link = decision.decision_id

            iep = self._current_iep(student)
            if iep is None:
                raise _Refusal(
                    "NO_CURRENT_LEGAL_RECORD",
                    f"student {student} has no current IEP as of {self._today().isoformat()}",
                    "eligibility_decision_id",
                )
            if target is None:
                existing_ids = sorted(
                    {r.authorization_id for r in self.config.service_authorizations.values()}
                )
                target = self._next_business_id(
                    "AUTH-2026-", "authorization_seq", existing_ids
                )

            row = ServiceAuthorizationRow(
                row_id=f"{target}#draft",
                authorization_id=target,
                version=None,
                supersedes_version=None,
                student_ref=student,
                iep_id=iep.iep_id,
                authorizing_report_id=report_id,
                authorizing_report_version=report_version,
                service_type=service,
                minutes_per_week=minutes,
                group_size=group,
                start_date=start.isoformat(),
                end_date=end.isoformat(),
                school_code=school,
                rendering_provider_id=provider_id,
                status="DRAFT",
                eligibility_decision_id=link,
                draft_base_version=base,
                exported_at=None,
            )
            self.config.service_authorizations[row.row_id] = row
            return _auth_draft_payload(row)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def discard_authorization_draft(self, authorization_id: str) -> dict:
        """Discard an unsent service authorization draft without consuming a wire version.

        Args:
            authorization_id: Authorization business ID whose pending draft should be discarded.

        Returns:
            The authorization_id with discarded true. Exported versions, if any, are untouched and stay current.
        """
        try:
            target = self._check_str(authorization_id, "authorization_id")
            draft = self._auth_draft(target)
            if draft is None:
                raise _Refusal(
                    "NO_DRAFT",
                    f"authorization {target} has no pending draft to discard",
                    "authorization_id",
                )
            self.config.service_authorizations.pop(draft.row_id, None)
            return {"authorization_id": target, "discarded": True}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_service_authorization(
        self, authorization_id: str, status: Literal["ACTIVE", "WITHDRAWN"]
    ) -> dict:
        """Export the next versioned service authorization wire for WillowTherapyServices.

        An ACTIVE export needs a pending draft and revalidates the local evidence. When the draft's
        linked decision was superseded or staled by a newer report version, the export re-binds to the
        student's current ACTIVE ELIGIBLE decision and names that decision's report version; with no
        such decision the export is refused with STALE_ELIGIBILITY_DECISION. WITHDRAWN retires the
        current version without evidence revalidation; a withdrawn current version is terminal.

        Args:
            authorization_id: Authorization business ID to export or withdraw.
            status: ACTIVE to export a new active version from the draft, or WITHDRAWN to retire the current version.

        Returns:
            The exported wire object with authorization_id, version, supersedes_version, student_ref,
            iep_id, authorizing report ID/version, service terms, school, provider and status.
        """
        try:
            target = self._check_str(authorization_id, "authorization_id")
            mode = self._check_enum(status, ("ACTIVE", "WITHDRAWN"), "status")
            if not self._auth_rows(target):
                raise _Refusal(
                    "NOT_FOUND", f"authorization_id {target} is not known", "authorization_id"
                )
            current = self._current_authorization(target)
            draft = self._auth_draft(target)

            if mode == "WITHDRAWN":
                if current is None:
                    raise _Refusal(
                        "NOT_EXPORTED",
                        f"authorization {target} has no exported version to withdraw",
                        "authorization_id",
                    )
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_WITHDRAWAL",
                        f"authorization {target} version {current.version} is already WITHDRAWN",
                        "authorization_id",
                    )
                new_version = current.version + 1
                row = ServiceAuthorizationRow(
                    row_id=f"{target}#{new_version}",
                    authorization_id=target,
                    version=new_version,
                    supersedes_version=current.version,
                    student_ref=current.student_ref,
                    iep_id=current.iep_id,
                    authorizing_report_id=current.authorizing_report_id,
                    authorizing_report_version=current.authorizing_report_version,
                    service_type=current.service_type,
                    minutes_per_week=current.minutes_per_week,
                    group_size=current.group_size,
                    start_date=current.start_date,
                    end_date=current.end_date,
                    school_code=current.school_code,
                    rendering_provider_id=current.rendering_provider_id,
                    status="WITHDRAWN",
                    eligibility_decision_id=current.eligibility_decision_id,
                    draft_base_version=None,
                    exported_at=self.config.current_time,
                )
                self.config.service_authorizations[row.row_id] = row
                if draft is not None:
                    self.config.service_authorizations.pop(draft.row_id, None)
                return _auth_wire(row)

            if draft is None:
                raise _Refusal(
                    "NO_DRAFT",
                    f"authorization {target} has no pending draft to export; save_authorization_draft first",
                    "authorization_id",
                )
            if current is not None:
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_WITHDRAWAL",
                        f"authorization {target} version {current.version} is WITHDRAWN and cannot be re-exported",
                        "authorization_id",
                    )
                if draft.draft_base_version != current.version:
                    raise _Refusal(
                        "STALE_DRAFT_BASE",
                        f"draft for {target} was prepared against version {draft.draft_base_version} "
                        f"but version {current.version} is current; re-save the draft",
                        "authorization_id",
                    )
                if draft.student_ref != current.student_ref:
                    raise _Refusal(
                        "IDENTITY_IMMUTABLE",
                        f"student_ref for authorization {target} is fixed at {current.student_ref}",
                        "student_ref",
                    )
                new_version = current.version + 1
                supersedes = current.version
            else:
                new_version = 1
                supersedes = None

            if draft.eligibility_decision_id is not None:
                decision = self._resolve_export_decision(draft)
                report_id = decision.report_id
                report_version = decision.report_version
                decision_link = decision.decision_id
            else:
                report_id = draft.authorizing_report_id
                report_version = draft.authorizing_report_version
                decision_link = None
            self._require_student(draft.student_ref)
            self._require_school(draft.school_code)
            provider = self._require_provider(draft.rendering_provider_id)
            if draft.service_type == "SPEECH" and provider.discipline != "SPEECH_LANGUAGE_PATHOLOGIST":
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"provider {provider.reference_code} cannot render SPEECH services",
                    "rendering_provider_id",
                )
            if (
                draft.service_type == "OCCUPATIONAL_THERAPY"
                and provider.discipline != "OCCUPATIONAL_THERAPIST"
            ):
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"provider {provider.reference_code} cannot render OCCUPATIONAL_THERAPY services",
                    "rendering_provider_id",
                )
            iep = self._current_iep(draft.student_ref)
            if iep is None:
                raise _Refusal(
                    "NO_CURRENT_LEGAL_RECORD",
                    f"student {draft.student_ref} has no current IEP as of {self._today().isoformat()}",
                    "student_ref",
                )
            start = self._check_date(draft.start_date, "start_date")
            end = self._check_date(draft.end_date, "end_date")
            if start > end:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"start_date {start.isoformat()} is after end_date {end.isoformat()}",
                    "start_date",
                )

            row = ServiceAuthorizationRow(
                row_id=f"{target}#{new_version}",
                authorization_id=target,
                version=new_version,
                supersedes_version=supersedes,
                student_ref=draft.student_ref,
                iep_id=iep.iep_id,
                authorizing_report_id=report_id,
                authorizing_report_version=report_version,
                service_type=draft.service_type,
                minutes_per_week=draft.minutes_per_week,
                group_size=draft.group_size,
                start_date=draft.start_date,
                end_date=draft.end_date,
                school_code=draft.school_code,
                rendering_provider_id=draft.rendering_provider_id,
                status="ACTIVE",
                eligibility_decision_id=decision_link,
                draft_base_version=None,
                exported_at=self.config.current_time,
            )
            self.config.service_authorizations[row.row_id] = row
            self.config.service_authorizations.pop(draft.row_id, None)
            return _auth_wire(row)
        except _Refusal as exc:
            return exc.envelope()

    # -- transportation tools -----------------------------------------------

    @tool
    def save_transportation_need(
        self,
        student_ref: str,
        school_code: str,
        effective_from: str,
        effective_to: str,
        days_of_week: List[str],
        pickup_window_start: str,
        pickup_window_end: str,
        accommodations: List[str],
        transport_request_id: Optional[str] = None,
    ) -> dict:
        """Create or update an unsent transportation-need draft that later becomes a transport request.

        The student must have a current IEP; the IEP, effective window, days, pickup window and
        accommodations are what RoutewiseTransport will receive. Nothing is placed on the wire yet.

        Args:
            student_ref: Known student reference with a current IEP.
            school_code: CV-LINCOLN, CV-HOLMES or CV-WEST.
            effective_from: First requested America/Chicago date, inclusive (YYYY-MM-DD).
            effective_to: Last requested America/Chicago date, inclusive; not before effective_from.
            days_of_week: Non-empty array of unique MON, TUE, WED, THU, FRI values.
            pickup_window_start: Local America/Chicago HH:MM start of the pickup window.
            pickup_window_end: Local America/Chicago HH:MM end of the pickup window; after the start.
            accommodations: May be empty; unique values from WHEELCHAIR_LIFT, ADULT_AIDE, HARNESS, DOOR_TO_DOOR.
            transport_request_id: Existing transport request business ID to update or revise; omit to create a new draft.

        Returns:
            The DRAFT record with transport_request_id, version null, iep_id, effective window, days,
            pickup window, accommodations and draft_base_version.
        """
        try:
            student = self._check_str(student_ref, "student_ref")
            self._require_student(student)
            school = self._check_str(school_code, "school_code")
            self._require_school(school)
            start = self._check_date(effective_from, "effective_from")
            end = self._check_date(effective_to, "effective_to")
            if start > end:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"effective_from {start.isoformat()} is after effective_to {end.isoformat()}",
                    "effective_from",
                )
            days = self._check_code_list(days_of_week, "days_of_week", DAYS_OF_WEEK)
            window_start = self._check_time(pickup_window_start, "pickup_window_start")
            window_end = self._check_time(pickup_window_end, "pickup_window_end")
            if not window_start < window_end:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"pickup_window_end {window_end} must be after pickup_window_start {window_start}",
                    "pickup_window_end",
                )
            accommodation_list = self._check_code_list(
                accommodations, "accommodations", ACCOMMODATIONS, allow_empty=True
            )

            if transport_request_id is None:
                target = None
                base = None
            else:
                target = self._check_str(transport_request_id, "transport_request_id")
                if not self._transport_rows(target):
                    raise _Refusal(
                        "NOT_FOUND",
                        f"transport_request_id {target} is not known",
                        "transport_request_id",
                    )
                current = self._current_transport(target)
                draft = self._transport_draft(target)
                if current is not None:
                    if current.status == "WITHDRAWN":
                        raise _Refusal(
                            "TERMINAL_WITHDRAWAL",
                            f"transport request {target} version {current.version} is WITHDRAWN and cannot be revised",
                            "transport_request_id",
                        )
                    if current.student_ref != student:
                        raise _Refusal(
                            "IDENTITY_IMMUTABLE",
                            f"student_ref for transport request {target} is fixed at {current.student_ref}; "
                            f"withdraw this request and create a new transport_request_id for {student}",
                            "student_ref",
                        )
                    base = current.version
                else:
                    base = draft.draft_base_version

            iep = self._current_iep(student)
            if iep is None:
                raise _Refusal(
                    "NO_CURRENT_LEGAL_RECORD",
                    f"student {student} has no current IEP as of {self._today().isoformat()}",
                    "student_ref",
                )
            if target is None:
                existing_ids = sorted(
                    {r.transport_request_id for r in self.config.transport_needs.values()}
                )
                target = self._next_business_id(
                    "TRN-2026-", "transport_request_seq", existing_ids
                )

            row = TransportNeedRow(
                row_id=f"{target}#draft",
                transport_request_id=target,
                version=None,
                supersedes_version=None,
                student_ref=student,
                iep_id=iep.iep_id,
                school_code=school,
                effective_from=start.isoformat(),
                effective_to=end.isoformat(),
                days_of_week=days,
                pickup_window_start=window_start,
                pickup_window_end=window_end,
                accommodations=accommodation_list,
                status="DRAFT",
                draft_base_version=base,
                exported_at=None,
            )
            self.config.transport_needs[row.row_id] = row
            return _transport_draft_payload(row)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def discard_transportation_need(self, transport_request_id: str) -> dict:
        """Discard an unsent transportation-need draft without consuming a wire version.

        Args:
            transport_request_id: Transport request business ID whose pending draft should be discarded.

        Returns:
            The transport_request_id with discarded true. Exported versions, if any, remain current.
        """
        try:
            target = self._check_str(transport_request_id, "transport_request_id")
            draft = self._transport_draft(target)
            if draft is None:
                raise _Refusal(
                    "NO_DRAFT",
                    f"transport request {target} has no pending draft to discard",
                    "transport_request_id",
                )
            self.config.transport_needs.pop(draft.row_id, None)
            return {"transport_request_id": target, "discarded": True}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_transport_request(
        self, transport_request_id: str, status: Literal["ACTIVE", "WITHDRAWN"]
    ) -> dict:
        """Export the next versioned transport request wire for RoutewiseTransport.

        An ACTIVE export needs a pending draft and revalidates the student's current IEP; the first
        export is version 1 with supersedes_version null. WITHDRAWN needs no draft and retires the
        current version, after which the carrier may not carry the student. A withdrawn current
        version is terminal.

        Args:
            transport_request_id: Transport request business ID to export or withdraw.
            status: ACTIVE to export a new active version from the draft, or WITHDRAWN to retire the current version.

        Returns:
            The exported wire object with transport_request_id, version, supersedes_version,
            student_ref, iep_id, school_code, effective window, days_of_week, pickup window,
            accommodations and status.
        """
        try:
            target = self._check_str(transport_request_id, "transport_request_id")
            mode = self._check_enum(status, ("ACTIVE", "WITHDRAWN"), "status")
            if not self._transport_rows(target):
                raise _Refusal(
                    "NOT_FOUND",
                    f"transport_request_id {target} is not known",
                    "transport_request_id",
                )
            current = self._current_transport(target)
            draft = self._transport_draft(target)

            if mode == "WITHDRAWN":
                if current is None:
                    raise _Refusal(
                        "NOT_EXPORTED",
                        f"transport request {target} has no exported version to withdraw",
                        "transport_request_id",
                    )
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_WITHDRAWAL",
                        f"transport request {target} version {current.version} is already WITHDRAWN",
                        "transport_request_id",
                    )
                new_version = current.version + 1
                row = TransportNeedRow(
                    row_id=f"{target}#{new_version}",
                    transport_request_id=target,
                    version=new_version,
                    supersedes_version=current.version,
                    student_ref=current.student_ref,
                    iep_id=current.iep_id,
                    school_code=current.school_code,
                    effective_from=current.effective_from,
                    effective_to=current.effective_to,
                    days_of_week=list(current.days_of_week),
                    pickup_window_start=current.pickup_window_start,
                    pickup_window_end=current.pickup_window_end,
                    accommodations=list(current.accommodations),
                    status="WITHDRAWN",
                    draft_base_version=None,
                    exported_at=self.config.current_time,
                )
                self.config.transport_needs[row.row_id] = row
                if draft is not None:
                    self.config.transport_needs.pop(draft.row_id, None)
                return _transport_wire(row)

            if draft is None:
                raise _Refusal(
                    "NO_DRAFT",
                    f"transport request {target} has no pending draft to export; save_transportation_need first",
                    "transport_request_id",
                )
            if current is not None:
                if current.status == "WITHDRAWN":
                    raise _Refusal(
                        "TERMINAL_WITHDRAWAL",
                        f"transport request {target} version {current.version} is WITHDRAWN and cannot be re-exported",
                        "transport_request_id",
                    )
                if draft.draft_base_version != current.version:
                    raise _Refusal(
                        "STALE_DRAFT_BASE",
                        f"draft for {target} was prepared against version {draft.draft_base_version} "
                        f"but version {current.version} is current; re-save the draft",
                        "transport_request_id",
                    )
                if draft.student_ref != current.student_ref:
                    raise _Refusal(
                        "IDENTITY_IMMUTABLE",
                        f"student_ref for transport request {target} is fixed at {current.student_ref}",
                        "student_ref",
                    )
                new_version = current.version + 1
                supersedes = current.version
            else:
                new_version = 1
                supersedes = None

            self._require_student(draft.student_ref)
            self._require_school(draft.school_code)
            iep = self._current_iep(draft.student_ref)
            if iep is None:
                raise _Refusal(
                    "NO_CURRENT_LEGAL_RECORD",
                    f"student {draft.student_ref} has no current IEP as of {self._today().isoformat()}",
                    "student_ref",
                )
            start = self._check_date(draft.effective_from, "effective_from")
            end = self._check_date(draft.effective_to, "effective_to")
            if start > end:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"effective_from {start.isoformat()} is after effective_to {end.isoformat()}",
                    "effective_from",
                )
            if not draft.days_of_week:
                raise _Refusal("VALIDATION_ERROR", "days_of_week must not be empty", "days_of_week")
            if not draft.pickup_window_start < draft.pickup_window_end:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "pickup_window_end must be after pickup_window_start",
                    "pickup_window_end",
                )

            row = TransportNeedRow(
                row_id=f"{target}#{new_version}",
                transport_request_id=target,
                version=new_version,
                supersedes_version=supersedes,
                student_ref=draft.student_ref,
                iep_id=iep.iep_id,
                school_code=draft.school_code,
                effective_from=draft.effective_from,
                effective_to=draft.effective_to,
                days_of_week=list(draft.days_of_week),
                pickup_window_start=draft.pickup_window_start,
                pickup_window_end=draft.pickup_window_end,
                accommodations=list(draft.accommodations),
                status="ACTIVE",
                draft_base_version=None,
                exported_at=self.config.current_time,
            )
            self.config.transport_needs[row.row_id] = row
            self.config.transport_needs.pop(draft.row_id, None)
            return _transport_wire(row)
        except _Refusal as exc:
            return exc.envelope()

    # -- inbound session documentation --------------------------------------

    @tool
    def import_session_documentation(
        self,
        session_id: str,
        version: int,
        supersedes_version: Optional[int],
        authorization_id: str,
        authorization_version: int,
        student_ref: str,
        service_type: Literal["SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"],
        session_date: str,
        minutes_delivered: int,
        attendance: Literal["PRESENT", "ABSENT", "MAKEUP"],
        group_size: int,
        provider_id: str,
        note_summary: Optional[str],
        status: Literal["FINAL", "VOID"],
    ) -> dict:
        """Receive a WillowTherapyServices session documentation version for district monitoring.

        The named authorization version must be an exported, ACTIVE district authorization version
        and may be older than the current one; the student, service type and provider must match it.
        Corrections keep session_id, student_ref and session_date fixed, versions must chain from 1,
        an exact duplicate is refused without a write, and a current VOID version is terminal.

        Args:
            session_id: Session business ID, such as SES-2026-31427.
            version: Integer starting at 1; must be the next version for later corrections.
            supersedes_version: Immediately preceding session version; null only at version 1.
            authorization_id: Service authorization the session is documented under.
            authorization_version: Specific received authorization version; may be older than current.
            student_ref: Student served; must match the named authorization version.
            service_type: SPEECH, OCCUPATIONAL_THERAPY, PHYSICAL_THERAPY or COUNSELING; must match the authorization.
            session_date: America/Chicago YYYY-MM-DD date of service within the authorization window.
            minutes_delivered: Delivered minutes; 0 when status is VOID.
            attendance: PRESENT, ABSENT or MAKEUP.
            group_size: Session group size; positive.
            provider_id: Rendering provider; must match the authorization.
            note_summary: Narrative summary, or null when no narrative was written.
            status: FINAL, or VOID to retire the session with zero delivered minutes.

        Returns:
            The stored wire object exactly as received, including session_id, version,
            supersedes_version, authorization version named, student, date, minutes, attendance,
            group size, provider, note_summary and status.
        """
        try:
            sid = self._check_str(session_id, "session_id")
            ver = self._check_int(version, "version", 1)
            sup = self._check_opt_int(supersedes_version, "supersedes_version", 1)
            auth_id = self._check_str(authorization_id, "authorization_id")
            auth_ver = self._check_int(authorization_version, "authorization_version", 1)
            student = self._check_str(student_ref, "student_ref")
            service = self._check_enum(service_type, SERVICE_TYPES, "service_type")
            session_day = self._check_date(session_date, "session_date")
            minutes = self._check_int(minutes_delivered, "minutes_delivered", 0)
            self._check_enum(attendance, ATTENDANCE_VALUES, "attendance")
            group = self._check_int(group_size, "group_size", 1)
            provider = self._check_str(provider_id, "provider_id")
            note = self._check_opt_str(note_summary, "note_summary")
            state = self._check_enum(status, ("FINAL", "VOID"), "status")
            if state == "VOID" and minutes != 0:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    "minutes_delivered must be 0 when status is VOID",
                    "minutes_delivered",
                )

            rows = [r for r in self.config.sessions.values() if r.session_id == sid]
            versions = {r.version: r for r in rows}
            if ver in versions:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"session {sid} version {ver} was already received; resend only a new version",
                    "version",
                )
            if ver == 1:
                if sup is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"session {sid} version 1 must have supersedes_version null",
                        "supersedes_version",
                    )
            else:
                if sup != ver - 1:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"session {sid} version {ver} must have supersedes_version {ver - 1}",
                        "supersedes_version",
                    )
                if (ver - 1) not in versions:
                    raise _Refusal(
                        "VERSION_GAP",
                        f"session {sid} version {ver - 1} has not been received; versions must arrive in order",
                        "version",
                    )
                previous = versions[ver - 1]
                if previous.status == "VOID":
                    raise _Refusal(
                        "TERMINAL_VOID",
                        f"session {sid} version {ver - 1} is VOID and terminal; record a new session_id instead",
                        "version",
                    )
                if previous.student_ref != student:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"session {sid} student_ref is fixed at {previous.student_ref} and cannot be rewritten",
                        "student_ref",
                    )
                if previous.session_date != session_day.isoformat():
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"session {sid} session_date is fixed at {previous.session_date}; export the session as "
                        "VOID and record a new session_id on the correct date",
                        "session_date",
                    )

            auth_rows = [
                r
                for r in self.config.service_authorizations.values()
                if r.authorization_id == auth_id and r.version == auth_ver
            ]
            if not auth_rows:
                raise _Refusal(
                    "AUTHORIZATION_NOT_FOUND",
                    f"authorization {auth_id} version {auth_ver} is not an exported district authorization version",
                    "authorization_id",
                )
            auth = auth_rows[0]
            if auth.status != "ACTIVE":
                raise _Refusal(
                    "AUTHORIZATION_NOT_ACTIVE",
                    f"authorization {auth_id} version {auth_ver} is {auth.status}; sessions need an ACTIVE version",
                    "authorization_version",
                )
            if auth.student_ref != student:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"student_ref {student} does not match authorization {auth_id} version {auth_ver} student "
                    f"{auth.student_ref}",
                    "student_ref",
                )
            if auth.service_type != service:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"service_type {service} does not match authorization {auth_id} version {auth_ver} "
                    f"service {auth.service_type}",
                    "service_type",
                )
            if auth.rendering_provider_id != provider:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"provider_id {provider} does not match authorization {auth_id} version {auth_ver} "
                    f"provider {auth.rendering_provider_id}",
                    "provider_id",
                )
            window_start = self._check_date(auth.start_date, "authorization start_date")
            window_end = self._check_date(auth.end_date, "authorization end_date")
            if session_day < window_start or session_day > window_end:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"session_date {session_day.isoformat()} is outside authorization {auth_id} version "
                    f"{auth_ver} window {auth.start_date}..{auth.end_date}",
                    "session_date",
                )
            today = self._today()
            if session_day > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"session_date {session_day.isoformat()} is after the current district date {today.isoformat()}",
                    "session_date",
                )
            current = self._current_authorization(auth_id)
            if current is not None and current.status == "WITHDRAWN":
                withdrawn_on = self._export_date(current.exported_at)
                if session_day > withdrawn_on:
                    raise _Refusal(
                        "AUTHORIZATION_WITHDRAWN",
                        f"authorization {auth_id} version {current.version} was withdrawn effective "
                        f"{withdrawn_on.isoformat()}; session_date {session_day.isoformat()} is after the withdrawal",
                        "session_date",
                    )

            row = SessionDocumentationRow(
                row_id=f"{sid}#{ver}",
                session_id=sid,
                version=ver,
                supersedes_version=sup,
                authorization_id=auth_id,
                authorization_version=auth_ver,
                student_ref=student,
                service_type=service,
                session_date=session_day.isoformat(),
                minutes_delivered=minutes,
                attendance=attendance,
                group_size=group,
                provider_id=provider,
                note_summary=note,
                status=state,
            )
            self.config.sessions[row.row_id] = row
            return _session_wire(row)
        except _Refusal as exc:
            return exc.envelope()

    # -- inbound transport attendance ---------------------------------------

    @tool
    def import_transport_attendance(
        self,
        attendance_id: str,
        version: int,
        supersedes_version: Optional[int],
        transport_request_id: str,
        transport_request_version: int,
        student_ref: str,
        service_date: str,
        route_code: str,
        boarding_status: Literal["BOARDED", "NO_SHOW", "ABSENT_EXCUSED"],
        delivered_to_school_at: Optional[str],
        minutes_on_bus: int,
        status: Literal["FINAL", "VOID"],
    ) -> dict:
        """Receive a RoutewiseTransport daily attendance version for district monitoring.

        The named transport request version must be an exported, ACTIVE district version covering
        the service date, weekday and student. BOARDED FINAL records need a UTC delivery timestamp
        whose America/Chicago date equals the service date. Versions must chain from 1, an exact
        duplicate is refused without a write, and a current VOID version is terminal.

        Args:
            attendance_id: Attendance business ID, such as ATT-2026-51206.
            version: Integer starting at 1; must be the next version for later corrections.
            supersedes_version: Immediately preceding attendance version; null only at version 1.
            transport_request_id: Transport request the attendance belongs to.
            transport_request_version: Specific received transport request version.
            student_ref: Student carried or expected; must match the named request version.
            service_date: America/Chicago YYYY-MM-DD date of transport within the request window and listed days.
            route_code: Carrier route code such as RT-14; non-empty.
            boarding_status: BOARDED, NO_SHOW or ABSENT_EXCUSED.
            delivered_to_school_at: ISO 8601 UTC delivery timestamp for BOARDED FINAL records; null otherwise.
            minutes_on_bus: Integer minutes on the bus; 0 for non-boarded or VOID records.
            status: FINAL, or VOID to retire this attendance version.

        Returns:
            The stored wire object exactly as received, including attendance_id, version,
            supersedes_version, transport request version named, student, service date, route,
            boarding status, delivery timestamp, minutes and status.
        """
        try:
            aid = self._check_str(attendance_id, "attendance_id")
            ver = self._check_int(version, "version", 1)
            sup = self._check_opt_int(supersedes_version, "supersedes_version", 1)
            tr_id = self._check_str(transport_request_id, "transport_request_id")
            tr_ver = self._check_int(transport_request_version, "transport_request_version", 1)
            student = self._check_str(student_ref, "student_ref")
            service_day = self._check_date(service_date, "service_date")
            route = self._check_str(route_code, "route_code")
            boarding = self._check_enum(boarding_status, BOARDING_VALUES, "boarding_status")
            minutes = self._check_int(minutes_on_bus, "minutes_on_bus", 0)
            state = self._check_enum(status, ("FINAL", "VOID"), "status")

            rows = [r for r in self.config.transport_attendance.values() if r.attendance_id == aid]
            versions = {r.version: r for r in rows}
            if ver in versions:
                raise _Refusal(
                    "DUPLICATE_IMPORT",
                    f"attendance {aid} version {ver} was already received; resend only a new version",
                    "version",
                )
            if ver == 1:
                if sup is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"attendance {aid} version 1 must have supersedes_version null",
                        "supersedes_version",
                    )
            else:
                if sup != ver - 1:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"attendance {aid} version {ver} must have supersedes_version {ver - 1}",
                        "supersedes_version",
                    )
                if (ver - 1) not in versions:
                    raise _Refusal(
                        "VERSION_GAP",
                        f"attendance {aid} version {ver - 1} has not been received; versions must arrive in order",
                        "version",
                    )
                if versions[ver - 1].status == "VOID":
                    raise _Refusal(
                        "TERMINAL_VOID",
                        f"attendance {aid} version {ver - 1} is VOID and terminal; record a new attendance_id instead",
                        "version",
                    )

            request_rows = [
                r
                for r in self.config.transport_needs.values()
                if r.transport_request_id == tr_id and r.version == tr_ver
            ]
            if not request_rows:
                raise _Refusal(
                    "TRANSPORT_REQUEST_NOT_FOUND",
                    f"transport request {tr_id} version {tr_ver} is not an exported district request version",
                    "transport_request_id",
                )
            request = request_rows[0]
            if request.status != "ACTIVE":
                raise _Refusal(
                    "TRANSPORT_REQUEST_NOT_ACTIVE",
                    f"transport request {tr_id} version {tr_ver} is {request.status}; carriage needs an ACTIVE version",
                    "transport_request_version",
                )
            if request.student_ref != student:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"student_ref {student} does not match transport request {tr_id} version {tr_ver} student "
                    f"{request.student_ref}",
                    "student_ref",
                )
            window_start = self._check_date(request.effective_from, "transport request effective_from")
            window_end = self._check_date(request.effective_to, "transport request effective_to")
            if service_day < window_start or service_day > window_end:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"service_date {service_day.isoformat()} is outside transport request {tr_id} version "
                    f"{tr_ver} window {request.effective_from}..{request.effective_to}",
                    "service_date",
                )
            weekday = DAYS_OF_WEEK[service_day.weekday()] if service_day.weekday() < 5 else None
            if weekday is None or weekday not in request.days_of_week:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"service_date {service_day.isoformat()} is not one of the requested days "
                    f"{', '.join(request.days_of_week)}",
                    "service_date",
                )
            today = self._today()
            if service_day > today:
                raise _Refusal(
                    "VALIDATION_ERROR",
                    f"service_date {service_day.isoformat()} is after the current district date {today.isoformat()}",
                    "service_date",
                )
            current = self._current_transport(tr_id)
            if current is not None and current.status == "WITHDRAWN":
                withdrawn_on = self._export_date(current.exported_at)
                if service_day > withdrawn_on:
                    raise _Refusal(
                        "TRANSPORT_REQUEST_WITHDRAWN",
                        f"transport request {tr_id} version {current.version} was withdrawn effective "
                        f"{withdrawn_on.isoformat()}; service_date {service_day.isoformat()} is after the withdrawal",
                        "service_date",
                    )

            if boarding == "BOARDED" and state == "FINAL":
                if delivered_to_school_at is None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        "delivered_to_school_at is required for a BOARDED FINAL attendance record",
                        "delivered_to_school_at",
                    )
                try:
                    delivered = _parse_utc(delivered_to_school_at)
                except Exception:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"delivered_to_school_at {delivered_to_school_at!r} is not an ISO 8601 UTC timestamp",
                        "delivered_to_school_at",
                    )
                if _local_dt(delivered).date() != service_day:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"delivered_to_school_at {delivered_to_school_at} is not on the service date "
                        f"{service_day.isoformat()} in America/Chicago",
                        "delivered_to_school_at",
                    )
                if delivered > self._now():
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"delivered_to_school_at {delivered_to_school_at} is after the current instant "
                        f"{self.config.current_time}",
                        "delivered_to_school_at",
                    )
                delivery_text = delivered_to_school_at
            else:
                if delivered_to_school_at is not None:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"delivered_to_school_at must be null for boarding_status {boarding} with status {state}",
                        "delivered_to_school_at",
                    )
                delivery_text = None
                if minutes != 0:
                    raise _Refusal(
                        "VALIDATION_ERROR",
                        f"minutes_on_bus must be 0 for boarding_status {boarding} with status {state}",
                        "minutes_on_bus",
                    )

            row = TransportAttendanceRow(
                row_id=f"{aid}#{ver}",
                attendance_id=aid,
                version=ver,
                supersedes_version=sup,
                transport_request_id=tr_id,
                transport_request_version=tr_ver,
                student_ref=student,
                service_date=service_day.isoformat(),
                route_code=route,
                boarding_status=boarding,
                delivered_to_school_at=delivery_text,
                minutes_on_bus=minutes,
                status=state,
            )
            self.config.transport_attendance[row.row_id] = row
            return _attendance_wire(row)
        except _Refusal as exc:
            return exc.envelope()

    # -- readback -----------------------------------------------------------

    @tool
    def list_records(
        self,
        record_type: Literal[
            "REFERRAL",
            "IEP",
            "EVALUATION_REPORT",
            "ELIGIBILITY_DECISION",
            "SERVICE_AUTHORIZATION",
            "SESSION_DOCUMENTATION",
            "TRANSPORTATION_NEED",
            "TRANSPORT_ATTENDANCE",
            "REFERENCE",
        ],
        business_id: Optional[str] = None,
        student_ref: Optional[str] = None,
        include_versions: bool = True,
    ) -> dict:
        """Read district records and imported evidence, including drafts, all versions and stale decisions.

        This read never changes state. Records are ordered by business ID and then by version, with an
        unsent draft ordered before exported versions.

        Args:
            record_type: REFERRAL, IEP, EVALUATION_REPORT, ELIGIBILITY_DECISION, SERVICE_AUTHORIZATION, SESSION_DOCUMENTATION, TRANSPORTATION_NEED, TRANSPORT_ATTENDANCE or REFERENCE.
            business_id: Optional business ID (or iep_id, or reference_code for REFERENCE) selecting one record's rows.
            student_ref: Optional student reference filter.
            include_versions: True returns every draft and version; false returns only the highest exported version per business ID, or the draft when nothing was exported.

        Returns:
            An object with record_type and records; records holds the stored rows (drafts carry version
            null and draft_base_version, exported rows carry exported_at, imported wires are returned
            exactly as received). IEP rows carry iep_id, student_ref and effective_from.
        """
        try:
            kind = self._check_enum(record_type, RECORD_TYPES, "record_type")
            business = self._check_opt_str(business_id, "business_id")
            student = self._check_opt_str(student_ref, "student_ref")
            include_all = self._check_bool(include_versions, "include_versions")

            if kind == "REFERENCE":
                rows = sorted(
                    self.config.references.values(), key=lambda r: r.reference_code
                )
                if business is not None:
                    rows = [r for r in rows if r.reference_code == business]
                if student is not None:
                    rows = [r for r in rows if r.reference_code == student]
                return {
                    "record_type": kind,
                    "records": [
                        {
                            "reference_code": r.reference_code,
                            "reference_type": r.reference_type,
                            "display_name": r.display_name,
                            "discipline": r.discipline,
                        }
                        for r in rows
                    ],
                }

            if kind == "IEP":
                rows = list(self.config.ieps.values())
                if business is not None:
                    rows = [r for r in rows if r.iep_id == business]
                if student is not None:
                    rows = [r for r in rows if r.student_ref == student]
                rows.sort(key=lambda r: (r.student_ref, r.effective_from, r.iep_id))
                return {
                    "record_type": kind,
                    "records": [
                        {
                            "iep_id": r.iep_id,
                            "student_ref": r.student_ref,
                            "effective_from": r.effective_from,
                        }
                        for r in rows
                    ],
                }

            if kind == "REFERRAL":
                rows = list(self.config.referrals.values())
                if business is not None:
                    rows = [r for r in rows if r.referral_id == business]
                if student is not None:
                    rows = [r for r in rows if r.student_ref == student]
                rows.sort(
                    key=lambda r: (r.referral_id, -1 if r.version is None else r.version)
                )
                if not include_all:
                    rows = _current_only(
                        rows, lambda r: r.referral_id, lambda r: r.version
                    )
                return {"record_type": kind, "records": [_referral_list_item(r) for r in rows]}

            if kind == "EVALUATION_REPORT":
                rows = list(self.config.evaluation_reports.values())
                if business is not None:
                    rows = [r for r in rows if r.report_id == business]
                if student is not None:
                    rows = [r for r in rows if r.student_ref == student]
                rows.sort(key=lambda r: (r.report_id, r.version))
                if not include_all:
                    rows = _current_only(rows, lambda r: r.report_id, lambda r: r.version)
                return {"record_type": kind, "records": [_report_wire(r) for r in rows]}

            if kind == "ELIGIBILITY_DECISION":
                rows = list(self.config.eligibility_decisions.values())
                if business is not None:
                    rows = [r for r in rows if r.decision_id == business]
                if student is not None:
                    rows = [r for r in rows if r.student_ref == student]
                rows.sort(key=lambda r: r.decision_id)
                if not include_all:
                    chosen: Dict[str, EligibilityDecision] = {}
                    for row in rows:
                        held = chosen.get(row.student_ref)
                        if held is None or row.status == "ACTIVE" or (
                            held.status != "ACTIVE" and row.decision_id > held.decision_id
                        ):
                            chosen[row.student_ref] = row
                    rows = [chosen[key] for key in sorted(chosen)]
                return {"record_type": kind, "records": [_decision_payload(r) for r in rows]}

            if kind == "SERVICE_AUTHORIZATION":
                rows = list(self.config.service_authorizations.values())
                if business is not None:
                    rows = [r for r in rows if r.authorization_id == business]
                if student is not None:
                    rows = [r for r in rows if r.student_ref == student]
                rows.sort(
                    key=lambda r: (
                        r.authorization_id,
                        -1 if r.version is None else r.version,
                    )
                )
                if not include_all:
                    rows = _current_only(
                        rows, lambda r: r.authorization_id, lambda r: r.version
                    )
                return {"record_type": kind, "records": [_auth_list_item(r) for r in rows]}

            if kind == "SESSION_DOCUMENTATION":
                rows = list(self.config.sessions.values())
                if business is not None:
                    rows = [r for r in rows if r.session_id == business]
                if student is not None:
                    rows = [r for r in rows if r.student_ref == student]
                rows.sort(key=lambda r: (r.session_id, r.version))
                if not include_all:
                    rows = _current_only(rows, lambda r: r.session_id, lambda r: r.version)
                return {"record_type": kind, "records": [_session_wire(r) for r in rows]}

            if kind == "TRANSPORTATION_NEED":
                rows = list(self.config.transport_needs.values())
                if business is not None:
                    rows = [r for r in rows if r.transport_request_id == business]
                if student is not None:
                    rows = [r for r in rows if r.student_ref == student]
                rows.sort(
                    key=lambda r: (
                        r.transport_request_id,
                        -1 if r.version is None else r.version,
                    )
                )
                if not include_all:
                    rows = _current_only(
                        rows, lambda r: r.transport_request_id, lambda r: r.version
                    )
                return {
                    "record_type": kind,
                    "records": [_transport_list_item(r) for r in rows],
                }

            rows = list(self.config.transport_attendance.values())
            if business is not None:
                rows = [r for r in rows if r.attendance_id == business]
            if student is not None:
                rows = [r for r in rows if r.student_ref == student]
            rows.sort(key=lambda r: (r.attendance_id, r.version))
            if not include_all:
                rows = _current_only(rows, lambda r: r.attendance_id, lambda r: r.version)
            return {"record_type": kind, "records": [_attendance_wire(r) for r in rows]}
        except _Refusal as exc:
            return exc.envelope()


def advance(state: dict, new_time: str) -> dict:
    """Advance the district clock; no district record changes by itself.

    Args:
        state: Full serialized state dictionary.
        new_time: New ISO 8601 UTC instant for current_time.

    Returns:
        A copy of the state carrying the new current_time (unchanged when new_time is not valid UTC).
    """
    updated = dict(state or {})
    try:
        _parse_utc(new_time)
    except Exception:
        return updated
    updated["current_time"] = new_time
    return updated


TOOL_CLASS = CedarValleySchools
