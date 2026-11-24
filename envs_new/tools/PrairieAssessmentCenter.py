"""PrairieAssessmentCenter — contracted multidisciplinary evaluation center.

Cedar Valley (Waterloo-Cedar Falls), Iowa. The school psychologist imports the
district's versioned evaluation referrals, records local assessment evidence,
prepares unsent report drafts and exports FINAL eligibility evaluation report
versions back to CedarValleySchools.
"""

import re
from datetime import date, datetime
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Closed vocabularies (shared wire enums) and local reference values
# ---------------------------------------------------------------------------

AREA_VALUES = (
    "SPEECH_LANGUAGE",
    "READING",
    "WRITTEN_EXPRESSION",
    "MATH",
    "ATTENTION",
    "MOTOR",
)
AREA_ORDER: List[str] = list(AREA_VALUES)

CATEGORY_VALUES = (
    "SPECIFIC_LEARNING_DISABILITY",
    "SPEECH_LANGUAGE_IMPAIRMENT",
    "OTHER_HEALTH_IMPAIRMENT",
    "AUTISM",
    "INTELLECTUAL_DISABILITY",
)

SERVICE_VALUES = (
    "SPEECH",
    "OCCUPATIONAL_THERAPY",
    "PHYSICAL_THERAPY",
    "COUNSELING",
)

INSTRUMENT_VALUES = (
    "WISC-V",
    "CELF-5",
    "WJ IV ACH",
    "WIAT-4",
    "BRIEF-2",
    "BOT-2",
    "Vineland-3",
)

Area = Literal[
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
Service = Literal["SPEECH", "OCCUPATIONAL_THERAPY", "PHYSICAL_THERAPY", "COUNSELING"]
InstrumentName = Literal[
    "WISC-V", "CELF-5", "WJ IV ACH", "WIAT-4", "BRIEF-2", "BOT-2", "Vineland-3"
]

#: Sentinel default for nullable update_report_draft parameters: an omitted
#: argument keeps the stored value, an explicit null clears it.
_KEEP = "__KEEP__"

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _is_iso_date(value: object) -> bool:
    """True when value is a real calendar date written as YYYY-MM-DD."""
    if not isinstance(value, str) or not _DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _error(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the native refusal envelope."""
    err: Dict[str, object] = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"error": err}


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _referral_key(referral_id: str, version: int) -> str:
    return f"{referral_id}@{version}"


def _report_key(report_id: str, version: int) -> str:
    return f"{report_id}@{version}"


# ---------------------------------------------------------------------------
# Entities
# ---------------------------------------------------------------------------


class EvaluationReferral(BaseModel):
    """One received, preserved version of a district evaluation referral wire."""

    referral_id: str = Field(
        description="District referral business ID, for example EVAL-2026-0041."
    )
    version: int = Field(
        ge=1, description="Version number starting at 1; later received versions become current."
    )
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Immediately preceding version of the same referral_id; null only at version 1.",
    )
    student_ref: str = Field(description="District student reference, preserved from the wire.")
    school_code: str = Field(
        description="District school display reference, such as CV-LINCOLN, CV-HOLMES or CV-WEST."
    )
    grade_level: int = Field(ge=0, description="Student grade level, preserved from the wire.")
    referral_reason: Literal["INITIAL_EVALUATION", "REEVALUATION"] = Field(
        description="INITIAL_EVALUATION or REEVALUATION."
    )
    suspected_areas: List[Area] = Field(
        description="Suspected area codes from SPEECH_LANGUAGE, READING, WRITTEN_EXPRESSION, MATH, ATTENTION and MOTOR."
    )
    consent_received_on: str = Field(
        description="America/Chicago calendar date when parental consent was received (YYYY-MM-DD)."
    )
    due_by: str = Field(
        description="District-supplied America/Chicago due date (YYYY-MM-DD); preserved exactly and never recomputed."
    )
    case_manager: str = Field(description="District-side case manager name, preserved from the wire.")
    status: Literal["ACTIVE", "WITHDRAWN"] = Field(
        description="ACTIVE or WITHDRAWN; the current version status gates new report work."
    )

    @field_validator("consent_received_on", "due_by")
    @classmethod
    def _check_calendar_date(cls, value: str) -> str:
        if not _is_iso_date(value):
            raise ValueError(
                f"must be a real America/Chicago calendar date in YYYY-MM-DD format, got {value!r}"
            )
        return value


class AssessmentResult(BaseModel):
    """Local assessment evidence for one referral version, area and instrument."""

    assessment_result_id: str = Field(
        description="Local result ID assigned by the center, for example ASR-RES-0001."
    )
    referral_id: str = Field(description="Referral business ID the result was gathered under.")
    referral_version: int = Field(
        ge=1, description="Received referral version the result was gathered under."
    )
    area: Area = Field(description="Assessed area code.")
    instrument_name: InstrumentName = Field(
        description="Local instrument reference such as WISC-V, CELF-5, WJ IV ACH, WIAT-4, BRIEF-2, BOT-2 or Vineland-3."
    )
    administered_on: str = Field(
        description="America/Chicago calendar date of administration (YYYY-MM-DD)."
    )
    examiner_assessor_id: str = Field(
        description="Center assessor ID of the examiner, for example ASR-0417."
    )
    result_summary: str = Field(
        description="Local result summary; instrument-specific scores, never exported on the report wire."
    )
    status: Literal["ACTIVE", "VOID"] = Field(
        default="ACTIVE",
        description="ACTIVE or VOID; VOID results are retained for audit and excluded from report coverage.",
    )

    @field_validator("administered_on")
    @classmethod
    def _check_calendar_date(cls, value: str) -> str:
        if not _is_iso_date(value):
            raise ValueError(
                f"must be a real America/Chicago calendar date in YYYY-MM-DD format, got {value!r}"
            )
        return value


class ReportDraft(BaseModel):
    """Mutable unsent working copy of one prospective report version."""

    draft_id: str = Field(
        description="Local draft ID assigned by the center, for example DRF-2026-0001."
    )
    report_id: str = Field(description="Business ID of the report version this draft will create.")
    supersedes_version: Optional[int] = Field(
        default=None,
        description="Current report version to be superseded; null for a new report.",
    )
    referral_id: str = Field(description="Referral business ID the draft relies on.")
    referral_version: int = Field(
        ge=1, description="Received referral version the draft relies on."
    )
    student_ref: str = Field(description="Student reference derived from the selected referral version.")
    evaluation_completed_on: str = Field(
        description="America/Chicago calendar date the evaluation was completed (YYYY-MM-DD)."
    )
    eligibility: Eligibility = Field(description="ELIGIBLE, NOT_ELIGIBLE or DEFERRED.")
    primary_category: Optional[Category] = Field(
        default=None, description="Primary category for ELIGIBLE; null for NOT_ELIGIBLE and DEFERRED."
    )
    secondary_category: Optional[Category] = Field(
        default=None,
        description="Secondary category or null; must differ from primary_category when both are present.",
    )
    recommended_service: Optional[Service] = Field(
        default=None, description="Recommended service for ELIGIBLE; null otherwise."
    )
    recommended_minutes_per_week: Optional[int] = Field(
        default=None, description="Positive integer minutes per week for ELIGIBLE; null otherwise."
    )
    assessor_id: str = Field(description="Lead assessor of record, for example ASR-0417.")

    @field_validator("evaluation_completed_on")
    @classmethod
    def _check_calendar_date(cls, value: str) -> str:
        if not _is_iso_date(value):
            raise ValueError(
                f"must be a real America/Chicago calendar date in YYYY-MM-DD format, got {value!r}"
            )
        return value


class EvaluationReport(BaseModel):
    """One exported, immutable FINAL evaluation report version."""

    report_id: str = Field(description="Report business ID, for example EVR-2026-0041.")
    version: int = Field(ge=1, description="Version number starting at 1; current is highest exported.")
    supersedes_version: Optional[int] = Field(
        default=None, description="Immediately preceding report version; null only at version 1."
    )
    referral_id: str = Field(description="Referral business ID the report relies on.")
    referral_version: int = Field(ge=1, description="Received referral version the report relies on.")
    student_ref: str = Field(description="Student reference derived from the selected referral version.")
    evaluation_completed_on: str = Field(
        description="America/Chicago calendar date the evaluation was completed (YYYY-MM-DD)."
    )
    eligibility: Eligibility = Field(description="ELIGIBLE, NOT_ELIGIBLE or DEFERRED.")
    primary_category: Optional[Category] = Field(
        default=None, description="Primary category or null for NOT_ELIGIBLE and DEFERRED."
    )
    secondary_category: Optional[Category] = Field(
        default=None, description="Secondary category or null; must differ from primary_category."
    )
    assessments_completed: List[Area] = Field(
        default_factory=list,
        description="Distinct area codes covered by ACTIVE assessment results, in the fixed area order.",
    )
    recommended_service: Optional[Service] = Field(
        default=None, description="Recommended service for ELIGIBLE; null otherwise."
    )
    recommended_minutes_per_week: Optional[int] = Field(
        default=None, description="Positive integer minutes per week for ELIGIBLE; null otherwise."
    )
    assessor_id: str = Field(description="Lead assessor of record.")
    status: Literal["FINAL"] = Field(default="FINAL", description="Always FINAL on the wire.")
    contributing_assessment_result_ids: List[str] = Field(
        default_factory=list,
        description="Internal only, never on the wire; snapshot of ACTIVE result IDs used for evidence_stale.",
    )

    @field_validator("evaluation_completed_on")
    @classmethod
    def _check_calendar_date(cls, value: str) -> str:
        if not _is_iso_date(value):
            raise ValueError(
                f"must be a real America/Chicago calendar date in YYYY-MM-DD format, got {value!r}"
            )
        return value


# ---------------------------------------------------------------------------
# Opening fixture (received before the opening instant)
# ---------------------------------------------------------------------------


def _opening_referrals() -> Dict[str, EvaluationReferral]:
    """The single referral version the center already received at opening."""
    record = EvaluationReferral(
        referral_id="EVAL-2026-0041",
        version=1,
        supersedes_version=None,
        student_ref="STU-108821",
        school_code="CV-LINCOLN",
        grade_level=4,
        referral_reason="INITIAL_EVALUATION",
        suspected_areas=["SPEECH_LANGUAGE", "READING"],
        consent_received_on="2026-09-08",
        due_by="2026-11-06",
        case_manager="A. Okafor",
        status="ACTIVE",
    )
    return {_referral_key(record.referral_id, record.version): record}


class PrairieAssessmentCenterModel(BaseModel):
    """Complete state of the evaluation center."""

    current_time: str = Field(
        default="2026-09-14T13:00:00+00:00",
        description="Runtime-owned ISO 8601 UTC instant; all local dates are derived from it.",
    )
    time_zone: str = Field(
        default="America/Chicago",
        description="IANA time zone used for every America/Chicago calendar date in this system.",
    )
    referral_versions: Dict[str, EvaluationReferral] = Field(
        default_factory=_opening_referrals,
        description="Received referral wire versions keyed by '<referral_id>@<version>'; stored verbatim.",
    )
    assessment_results: Dict[str, AssessmentResult] = Field(
        default_factory=dict,
        description="Local assessment results keyed by assessment_result_id; never exported directly.",
    )
    report_drafts: Dict[str, ReportDraft] = Field(
        default_factory=dict, description="Unsent report drafts keyed by draft_id."
    )
    report_versions: Dict[str, EvaluationReport] = Field(
        default_factory=dict,
        description="Exported report versions keyed by '<report_id>@<version>'; immutable committed history.",
    )
    assessment_result_seq: int = Field(
        default=0, ge=0, description="Runtime-owned counter for ASR-RES-nnnn identifiers."
    )
    draft_seq: int = Field(
        default=0, ge=0, description="Runtime-owned counter for DRF-2026-nnnn identifiers."
    )

    @field_validator("current_time")
    @classmethod
    def _check_current_time(cls, value: str) -> str:
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"current_time must be an ISO 8601 timestamp, got {value!r}") from exc
        if parsed.tzinfo is None:
            raise ValueError("current_time must carry a UTC offset.")
        return value


# ---------------------------------------------------------------------------
# Authoring policy and domain invariants
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": ["/referral_versions"],
    "advance": [],
    "protected": ["/current_time", "/time_zone", "/report_versions"],
    "collections": {
        "/assessment_results": {
            "key": "assessment_result_id",
            "counter": "/assessment_result_seq",
        },
        "/report_drafts": {"key": "draft_id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants for authored seeds; never mutates its inputs."""

    refs = after.get("referral_versions") or {}
    chains: Dict[str, List[int]] = {}
    for key, row in refs.items():
        rid = row.get("referral_id")
        ver = row.get("version")
        if key != f"{rid}@{ver}":
            raise ValueError(
                f"referral_versions[{key!r}]: storage key must be '<referral_id>@<version>' "
                f"matching the record, but referral_id={rid!r} and version={ver!r}."
            )
        chains.setdefault(str(rid), []).append(int(ver))
        expected = None if int(ver) == 1 else int(ver) - 1
        if row.get("supersedes_version") != expected:
            raise ValueError(
                f"referral {rid} version {ver}: field supersedes_version must be {expected!r} "
                f"(the immediately preceding version of the same referral_id), "
                f"got {row.get('supersedes_version')!r}."
            )
    for rid, versions in chains.items():
        if sorted(versions) != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"referral {rid}: received versions must be contiguous starting at 1 with no gaps; "
                f"got {sorted(versions)!r}."
            )

    reports = after.get("report_versions") or {}
    rchains: Dict[str, List[int]] = {}
    for key, row in reports.items():
        rid = row.get("report_id")
        ver = row.get("version")
        if key != f"{rid}@{ver}":
            raise ValueError(
                f"report_versions[{key!r}]: storage key must be '<report_id>@<version>' "
                f"matching the record, but report_id={rid!r} and version={ver!r}."
            )
        rchains.setdefault(str(rid), []).append(int(ver))
        expected = None if int(ver) == 1 else int(ver) - 1
        if row.get("supersedes_version") != expected:
            raise ValueError(
                f"report {rid} version {ver}: field supersedes_version must be {expected!r}, "
                f"got {row.get('supersedes_version')!r}."
            )
        ref_key = f"{row.get('referral_id')}@{row.get('referral_version')}"
        if ref_key not in refs:
            raise ValueError(
                f"report {rid} version {ver}: field referral_version names {ref_key!r}, which is not "
                f"a received referral version; accepted values look like "
                f"{sorted(refs)[:2]!r}."
            )
        if row.get("status") != "FINAL":
            raise ValueError(
                f"report {rid} version {ver}: field status must be 'FINAL' on every exported report "
                f"version, got {row.get('status')!r}."
            )
    for rid, versions in rchains.items():
        if sorted(versions) != list(range(1, len(versions) + 1)):
            raise ValueError(
                f"report {rid}: exported versions must be contiguous starting at 1 with no gaps; "
                f"got {sorted(versions)!r}."
            )

    for key, row in (after.get("assessment_results") or {}).items():
        if key != row.get("assessment_result_id"):
            raise ValueError(
                f"assessment_results[{key!r}]: storage key must equal field assessment_result_id, "
                f"got {row.get('assessment_result_id')!r}."
            )
        ref_key = f"{row.get('referral_id')}@{row.get('referral_version')}"
        if ref_key not in refs:
            raise ValueError(
                f"assessment result {key}: field referral_version names {ref_key!r}, which is not a "
                f"received referral version; accepted values look like {sorted(refs)[:2]!r}."
            )

    for key, row in (after.get("report_drafts") or {}).items():
        if key != row.get("draft_id"):
            raise ValueError(
                f"report_drafts[{key!r}]: storage key must equal field draft_id, "
                f"got {row.get('draft_id')!r}."
            )
        ref_key = f"{row.get('referral_id')}@{row.get('referral_version')}"
        if ref_key not in refs:
            raise ValueError(
                f"report draft {key}: field referral_version names {ref_key!r}, which is not a "
                f"received referral version; accepted values look like {sorted(refs)[:2]!r}."
            )

    for key, row in (before.get("report_versions") or {}).items():
        if (after.get("report_versions") or {}).get(key) != row:
            raise ValueError(
                f"report_versions[{key!r}]: exported report versions are immutable committed history "
                f"and cannot be removed or rewritten; export a new version of report_id "
                f"{row.get('report_id')!r} instead."
            )
    for key, row in (before.get("referral_versions") or {}).items():
        if (after.get("referral_versions") or {}).get(key) != row:
            raise ValueError(
                f"referral_versions[{key!r}]: received referral versions are preserved verbatim and "
                f"cannot be removed or rewritten; import a new version of referral_id "
                f"{row.get('referral_id')!r} instead."
            )


class PrairieAssessmentCenter:
    """Contracted multidisciplinary evaluation center for Cedar Valley schools."""

    def __init__(self, config: dict):
        self.config = PrairieAssessmentCenterModel(**config)

    # -- helpers ---------------------------------------------------------

    def _now_local_date(self) -> date:
        instant = datetime.fromisoformat(self.config.current_time)
        return instant.astimezone(ZoneInfo(self.config.time_zone)).date()

    def _referral_versions_for(self, referral_id: str) -> List[EvaluationReferral]:
        rows = [r for r in self.config.referral_versions.values() if r.referral_id == referral_id]
        return sorted(rows, key=lambda r: r.version)

    def _referral_at(self, referral_id: str, version: int) -> Optional[EvaluationReferral]:
        return self.config.referral_versions.get(_referral_key(referral_id, version))

    def _current_referral(self, referral_id: str) -> Optional[EvaluationReferral]:
        rows = self._referral_versions_for(referral_id)
        return rows[-1] if rows else None

    def _report_versions_for(self, report_id: str) -> List[EvaluationReport]:
        rows = [r for r in self.config.report_versions.values() if r.report_id == report_id]
        return sorted(rows, key=lambda r: r.version)

    def _current_report(self, report_id: str) -> Optional[EvaluationReport]:
        rows = self._report_versions_for(report_id)
        return rows[-1] if rows else None

    def _active_results(self, referral_id: str, referral_version: int) -> List[AssessmentResult]:
        rows = [
            r
            for r in self.config.assessment_results.values()
            if r.referral_id == referral_id
            and r.referral_version == referral_version
            and r.status == "ACTIVE"
        ]
        return sorted(rows, key=lambda r: r.assessment_result_id)

    def _allocate_assessment_result_id(self) -> str:
        seq = self.config.assessment_result_seq
        while True:
            seq += 1
            candidate = f"ASR-RES-{seq:04d}"
            if candidate not in self.config.assessment_results:
                return candidate

    def _allocate_draft_id(self) -> str:
        seq = self.config.draft_seq
        while True:
            seq += 1
            candidate = f"DRF-2026-{seq:04d}"
            if candidate not in self.config.report_drafts:
                return candidate

    def _allocate_report_id(self, referral_id: str) -> str:
        base = "EVR-" + (referral_id[5:] if referral_id.startswith("EVAL-") else referral_id)
        taken = set()
        for row in self.config.report_versions.values():
            taken.add(row.report_id)
        for row in self.config.report_drafts.values():
            taken.add(row.report_id)
        if base not in taken:
            return base
        suffix = 2
        while f"{base}-{suffix}" in taken:
            suffix += 1
        return f"{base}-{suffix}"

    def _commit(self, data: dict) -> None:
        self.config = PrairieAssessmentCenterModel(**data)

    # -- serializers -----------------------------------------------------

    @staticmethod
    def _referral_wire(row: EvaluationReferral) -> dict:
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

    @staticmethod
    def _report_wire(row: EvaluationReport) -> dict:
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

    @staticmethod
    def _result_wire(row: AssessmentResult) -> dict:
        return {
            "assessment_result_id": row.assessment_result_id,
            "referral_id": row.referral_id,
            "referral_version": row.referral_version,
            "area": row.area,
            "instrument_name": row.instrument_name,
            "administered_on": row.administered_on,
            "examiner_assessor_id": row.examiner_assessor_id,
            "result_summary": row.result_summary,
            "status": row.status,
        }

    @staticmethod
    def _draft_wire(row: ReportDraft) -> dict:
        return {
            "draft_id": row.draft_id,
            "report_id": row.report_id,
            "supersedes_version": row.supersedes_version,
            "referral_id": row.referral_id,
            "referral_version": row.referral_version,
            "student_ref": row.student_ref,
            "evaluation_completed_on": row.evaluation_completed_on,
            "eligibility": row.eligibility,
            "primary_category": row.primary_category,
            "secondary_category": row.secondary_category,
            "recommended_service": row.recommended_service,
            "recommended_minutes_per_week": row.recommended_minutes_per_week,
            "assessor_id": row.assessor_id,
        }

    # -- shared validators ----------------------------------------------

    def _validate_report_content(
        self,
        eligibility: object,
        primary_category: object,
        secondary_category: object,
        recommended_service: object,
        recommended_minutes_per_week: object,
        evaluation_completed_on: object,
        consent_received_on: str,
    ) -> Optional[dict]:
        if eligibility not in ("ELIGIBLE", "NOT_ELIGIBLE", "DEFERRED"):
            return _error(
                "INVALID_VALUE",
                f"eligibility {eligibility!r} is not allowed; accepted values are ELIGIBLE, "
                f"NOT_ELIGIBLE and DEFERRED.",
                "eligibility",
            )
        if primary_category is not None and primary_category not in CATEGORY_VALUES:
            return _error(
                "INVALID_VALUE",
                f"primary_category {primary_category!r} is not an allowed category; accepted values "
                f"are {list(CATEGORY_VALUES)}.",
                "primary_category",
            )
        if secondary_category is not None and secondary_category not in CATEGORY_VALUES:
            return _error(
                "INVALID_VALUE",
                f"secondary_category {secondary_category!r} is not an allowed category; accepted "
                f"values are {list(CATEGORY_VALUES)}.",
                "secondary_category",
            )
        if recommended_service is not None and recommended_service not in SERVICE_VALUES:
            return _error(
                "INVALID_VALUE",
                f"recommended_service {recommended_service!r} is not allowed; accepted values are "
                f"{list(SERVICE_VALUES)}.",
                "recommended_service",
            )
        if recommended_minutes_per_week is not None and not _is_int(
            recommended_minutes_per_week
        ):
            return _error(
                "INVALID_ARGUMENT",
                "recommended_minutes_per_week must be an integer number of minutes per week or null.",
                "recommended_minutes_per_week",
            )
        if not _is_iso_date(evaluation_completed_on):
            return _error(
                "INVALID_DATE",
                f"evaluation_completed_on must be a real calendar date in YYYY-MM-DD format, "
                f"got {evaluation_completed_on!r}.",
                "evaluation_completed_on",
            )
        completed = date.fromisoformat(str(evaluation_completed_on))
        consent = date.fromisoformat(consent_received_on)
        if completed < consent:
            return _error(
                "INVALID_COMPLETION_DATE",
                f"evaluation_completed_on {completed.isoformat()} precedes the referral "
                f"consent_received_on {consent_received_on}; accepted values are {consent_received_on} "
                f"or later.",
                "evaluation_completed_on",
            )
        today = self._now_local_date()
        if completed > today:
            return _error(
                "INVALID_COMPLETION_DATE",
                f"evaluation_completed_on {completed.isoformat()} is after the current America/Chicago "
                f"date {today.isoformat()}; accepted values are {today.isoformat()} or earlier.",
                "evaluation_completed_on",
            )
        if eligibility == "ELIGIBLE":
            if primary_category is None:
                return _error(
                    "INVALID_REPORT_CONTENT",
                    "eligibility ELIGIBLE requires a non-null primary_category from "
                    f"{list(CATEGORY_VALUES)}.",
                    "primary_category",
                )
            if recommended_service is None:
                return _error(
                    "INVALID_REPORT_CONTENT",
                    f"eligibility ELIGIBLE requires a non-null recommended_service from "
                    f"{list(SERVICE_VALUES)}.",
                    "recommended_service",
                )
            if recommended_minutes_per_week is None or recommended_minutes_per_week <= 0:
                return _error(
                    "INVALID_REPORT_CONTENT",
                    "eligibility ELIGIBLE requires a positive recommended_minutes_per_week, "
                    f"got {recommended_minutes_per_week!r}.",
                    "recommended_minutes_per_week",
                )
            if secondary_category is not None and secondary_category == primary_category:
                return _error(
                    "INVALID_REPORT_CONTENT",
                    f"secondary_category must differ from primary_category "
                    f"({primary_category!r}) or be null.",
                    "secondary_category",
                )
        else:
            leftovers = [
                name
                for name, value in (
                    ("primary_category", primary_category),
                    ("secondary_category", secondary_category),
                    ("recommended_service", recommended_service),
                    ("recommended_minutes_per_week", recommended_minutes_per_week),
                )
                if value is not None
            ]
            if leftovers:
                return _error(
                    "INVALID_REPORT_CONTENT",
                    f"eligibility {eligibility} requires primary_category, secondary_category, "
                    f"recommended_service and recommended_minutes_per_week to be null; "
                    f"{leftovers} would be non-null.",
                    leftovers[0],
                )
        return None

    # -- receiving tool --------------------------------------------------

    @tool
    def import_evaluation_referral(
        self,
        referral_id: str,
        version: int,
        supersedes_version: Optional[int],
        student_ref: str,
        school_code: str,
        grade_level: int,
        referral_reason: Literal["INITIAL_EVALUATION", "REEVALUATION"],
        suspected_areas: List[Area],
        consent_received_on: str,
        due_by: str,
        case_manager: str,
        status: Literal["ACTIVE", "WITHDRAWN"],
    ) -> dict:
        """Import a district evaluation referral wire version and store it verbatim.

        Accepts only version 1 with a null supersedes_version for a new referral_id, and
        only current_version + 1 naming the current version for an existing referral_id.
        An identical re-import is refused without any write; due_by is stored exactly as
        received and never recomputed.

        Args:
            referral_id: District referral business ID, for example EVAL-2026-0041.
            version: Integer version starting at 1.
            supersedes_version: Immediately preceding version of the same referral_id; null only at version 1.
            student_ref: District student reference, preserved from the wire.
            school_code: District school display reference such as CV-LINCOLN, CV-HOLMES or CV-WEST.
            grade_level: Integer student grade level.
            referral_reason: INITIAL_EVALUATION or REEVALUATION.
            suspected_areas: Area codes from SPEECH_LANGUAGE, READING, WRITTEN_EXPRESSION, MATH, ATTENTION, MOTOR.
            consent_received_on: America/Chicago consent date, YYYY-MM-DD.
            due_by: District-supplied America/Chicago due date, YYYY-MM-DD; preserved as received.
            case_manager: District-side case manager name.
            status: ACTIVE or WITHDRAWN.

        Returns:
            The stored referral wire object with every received value preserved, or an error
            envelope with an error.code such as DUPLICATE_IMPORT when nothing was written.
        """
        if not isinstance(referral_id, str):
            return _error(
                "INVALID_ARGUMENT", "referral_id must be a string such as EVAL-2026-0041.", "referral_id"
            )
        if not _is_int(version) or version < 1:
            return _error("INVALID_ARGUMENT", "version must be an integer starting at 1.", "version")
        if supersedes_version is not None and not _is_int(supersedes_version):
            return _error(
                "INVALID_ARGUMENT",
                "supersedes_version must be an integer version number or null.",
                "supersedes_version",
            )
        if not _is_int(grade_level) or grade_level < 0:
            return _error(
                "INVALID_ARGUMENT", "grade_level must be a non-negative integer.", "grade_level"
            )
        if not isinstance(suspected_areas, list):
            return _error(
                "INVALID_ARGUMENT",
                f"suspected_areas must be an array of area codes from {list(AREA_VALUES)}.",
                "suspected_areas",
            )
        bad_areas = [a for a in suspected_areas if a not in AREA_VALUES]
        if bad_areas:
            return _error(
                "INVALID_VALUE",
                f"suspected_areas contains {bad_areas!r}; accepted area codes are {list(AREA_VALUES)}.",
                "suspected_areas",
            )
        for field_name, value in (
            ("consent_received_on", consent_received_on),
            ("due_by", due_by),
        ):
            if not _is_iso_date(value):
                return _error(
                    "INVALID_DATE",
                    f"{field_name} must be a real America/Chicago calendar date in YYYY-MM-DD "
                    f"format, got {value!r}.",
                    field_name,
                )
        if referral_reason not in ("INITIAL_EVALUATION", "REEVALUATION"):
            return _error(
                "INVALID_VALUE",
                f"referral_reason {referral_reason!r} is not allowed; accepted values are "
                f"INITIAL_EVALUATION and REEVALUATION.",
                "referral_reason",
            )
        if status not in ("ACTIVE", "WITHDRAWN"):
            return _error(
                "INVALID_VALUE",
                f"status {status!r} is not allowed; accepted values are ACTIVE and WITHDRAWN.",
                "status",
            )

        expected_supersedes = None if version == 1 else version - 1
        if supersedes_version != expected_supersedes:
            return _error(
                "INVALID_SUPERSEDES",
                f"version {version} must carry supersedes_version {expected_supersedes!r}, "
                f"got {supersedes_version!r}.",
                "supersedes_version",
            )

        try:
            record = EvaluationReferral(
                referral_id=referral_id,
                version=version,
                supersedes_version=supersedes_version,
                student_ref=student_ref,
                school_code=school_code,
                grade_level=grade_level,
                referral_reason=referral_reason,
                suspected_areas=list(suspected_areas),
                consent_received_on=consent_received_on,
                due_by=due_by,
                case_manager=case_manager,
                status=status,
            )
        except ValidationError as exc:
            first = exc.errors()[0]
            field_name = str(first.get("loc", ("referral",))[0])
            return _error(
                "INVALID_ARGUMENT",
                f"referral field {field_name} is invalid: {first.get('msg')}.",
                field_name,
            )

        key = _referral_key(record.referral_id, record.version)
        existing = self.config.referral_versions.get(key)
        if existing is not None:
            if existing.model_dump() == record.model_dump():
                return _error(
                    "DUPLICATE_IMPORT",
                    f"Referral {record.referral_id} version {record.version} has already been "
                    f"imported with identical values.",
                    "version",
                )
            return _error(
                "VERSION_CONFLICT",
                f"Referral {record.referral_id} version {record.version} was already imported with "
                f"different values; a received version is immutable, so import version "
                f"{record.version + 1} instead.",
                "version",
            )

        current = self._current_referral(record.referral_id)
        if current is None:
            if record.version != 1:
                return _error(
                    "VERSION_OUT_OF_ORDER",
                    f"Referral {record.referral_id} has no received version; the next accepted "
                    f"version is 1.",
                    "version",
                )
        else:
            if record.version != current.version + 1:
                return _error(
                    "VERSION_OUT_OF_ORDER",
                    f"Referral {record.referral_id} currently has version {current.version}; the next "
                    f"accepted version is {current.version + 1}, got {record.version}.",
                    "version",
                )

        data = self.config.model_dump()
        data["referral_versions"][key] = record.model_dump()
        self._commit(data)
        return self._referral_wire(record)

    @tool
    def list_evaluation_referrals(
        self, status: Optional[Literal["ACTIVE", "WITHDRAWN"]] = None
    ) -> dict:
        """List the current version of every received referral, ordered by referral_id.

        Args:
            status: Optional filter on the current version status: ACTIVE or WITHDRAWN.

        Returns:
            Object with a referrals array of referral wire objects (current version each, all
            received values preserved); use referral_id with get_evaluation_referral for history.
        """
        if status is not None and status not in ("ACTIVE", "WITHDRAWN"):
            return _error(
                "INVALID_VALUE",
                f"status {status!r} is not allowed; accepted values are ACTIVE and WITHDRAWN.",
                "status",
            )
        current: Dict[str, EvaluationReferral] = {}
        for row in self.config.referral_versions.values():
            held = current.get(row.referral_id)
            if held is None or row.version > held.version:
                current[row.referral_id] = row
        rows = [
            self._referral_wire(current[rid])
            for rid in sorted(current)
            if status is None or current[rid].status == status
        ]
        return {"referrals": rows}

    @tool
    def get_evaluation_referral(self, referral_id: str, version: Optional[int] = None) -> dict:
        """Read every received version of one referral, or one specific received version.

        Args:
            referral_id: Referral business ID from import_evaluation_referral or list_evaluation_referrals.
            version: Optional specific received version to return; omit for all versions.

        Returns:
            Object with referral_id, current_version (always the highest received) and versions,
            an array of referral wire objects ordered by version. Unknown values are refused NOT_FOUND.
        """
        if not isinstance(referral_id, str):
            return _error(
                "INVALID_ARGUMENT", "referral_id must be a string such as EVAL-2026-0041.", "referral_id"
            )
        if version is not None and not _is_int(version):
            return _error(
                "INVALID_ARGUMENT", "version must be an integer or omitted.", "version"
            )
        rows = self._referral_versions_for(referral_id)
        if not rows:
            return _error(
                "NOT_FOUND",
                f"Referral {referral_id!r} has no received version; received referral IDs are "
                f"{sorted({r.referral_id for r in self.config.referral_versions.values()})}.",
                "referral_id",
            )
        current_version = rows[-1].version
        selected = rows if version is None else [r for r in rows if r.version == version]
        if not selected:
            return _error(
                "NOT_FOUND",
                f"Referral {referral_id!r} has received versions "
                f"{[r.version for r in rows]}; {version} was not received.",
                "version",
            )
        return {
            "referral_id": referral_id,
            "current_version": current_version,
            "versions": [self._referral_wire(r) for r in selected],
        }

    # -- local assessment evidence ---------------------------------------

    @tool
    def record_assessment_result(
        self,
        referral_id: str,
        referral_version: int,
        area: Area,
        instrument_name: InstrumentName,
        administered_on: str,
        examiner_assessor_id: str,
        result_summary: str,
    ) -> dict:
        """Record local assessment evidence for one referral version, area and instrument.

        The referral version must already be received and the referral's current version must
        be ACTIVE; administered_on must fall on or after that version's consent_received_on and
        not after the current America/Chicago date. No wire version is created.

        Args:
            referral_id: Referral business ID from the received referral.
            referral_version: Received referral version the result was gathered under.
            area: SPEECH_LANGUAGE, READING, WRITTEN_EXPRESSION, MATH, ATTENTION or MOTOR.
            instrument_name: WISC-V, CELF-5, WJ IV ACH, WIAT-4, BRIEF-2, BOT-2 or Vineland-3.
            administered_on: America/Chicago administration date, YYYY-MM-DD.
            examiner_assessor_id: Center assessor ID of the examiner, such as ASR-0417.
            result_summary: Instrument-specific result summary retained locally for coverage review.

        Returns:
            The created ACTIVE assessment result, including assessment_result_id used by
            void_assessment_result and list_assessment_results.
        """
        if not isinstance(referral_id, str):
            return _error(
                "INVALID_ARGUMENT", "referral_id must be a string such as EVAL-2026-0041.", "referral_id"
            )
        if not _is_int(referral_version) or referral_version < 1:
            return _error(
                "INVALID_ARGUMENT",
                "referral_version must be an integer starting at 1.",
                "referral_version",
            )
        referral = self._referral_at(referral_id, referral_version)
        if referral is None:
            return _error(
                "NOT_FOUND",
                f"Referral {referral_id!r} version {referral_version} has not been received; received "
                f"versions of that referral are "
                f"{[r.version for r in self._referral_versions_for(referral_id)]}.",
                "referral_version",
            )
        current = self._current_referral(referral_id)
        if current is None or current.status != "ACTIVE":
            return _error(
                "REFERRAL_WITHDRAWN",
                f"Referral {referral_id} is not ACTIVE in its current version "
                f"({current.version if current else None}); assessment work requires an ACTIVE current "
                f"referral version.",
                "referral_id",
            )
        if area not in AREA_VALUES:
            return _error(
                "INVALID_VALUE",
                f"area {area!r} is not allowed; accepted values are {list(AREA_VALUES)}.",
                "area",
            )
        if instrument_name not in INSTRUMENT_VALUES:
            return _error(
                "INVALID_VALUE",
                f"instrument_name {instrument_name!r} is not in the center's instrument list; accepted "
                f"values are {list(INSTRUMENT_VALUES)}.",
                "instrument_name",
            )
        if not _is_iso_date(administered_on):
            return _error(
                "INVALID_DATE",
                f"administered_on must be a real calendar date in YYYY-MM-DD format, "
                f"got {administered_on!r}.",
                "administered_on",
            )
        administered = date.fromisoformat(administered_on)
        consent = date.fromisoformat(referral.consent_received_on)
        if administered < consent:
            return _error(
                "INVALID_ADMINISTRATION_DATE",
                f"administered_on {administered_on} precedes the referral consent_received_on "
                f"{referral.consent_received_on}; accepted values are {referral.consent_received_on} "
                f"or later.",
                "administered_on",
            )
        today = self._now_local_date()
        if administered > today:
            return _error(
                "INVALID_ADMINISTRATION_DATE",
                f"administered_on {administered_on} is after the current America/Chicago date "
                f"{today.isoformat()}; accepted values are {today.isoformat()} or earlier.",
                "administered_on",
            )
        if not isinstance(examiner_assessor_id, str):
            return _error(
                "INVALID_ARGUMENT",
                "examiner_assessor_id must be a string center assessor ID such as ASR-0417.",
                "examiner_assessor_id",
            )
        if not isinstance(result_summary, str):
            return _error(
                "INVALID_ARGUMENT", "result_summary must be a string.", "result_summary"
            )

        new_id = self._allocate_assessment_result_id()
        try:
            record = AssessmentResult(
                assessment_result_id=new_id,
                referral_id=referral_id,
                referral_version=referral_version,
                area=area,
                instrument_name=instrument_name,
                administered_on=administered_on,
                examiner_assessor_id=examiner_assessor_id,
                result_summary=result_summary,
                status="ACTIVE",
            )
        except ValidationError as exc:
            first = exc.errors()[0]
            field_name = str(first.get("loc", ("assessment_result",))[0])
            return _error(
                "INVALID_ARGUMENT",
                f"assessment result field {field_name} is invalid: {first.get('msg')}.",
                field_name,
            )

        data = self.config.model_dump()
        data["assessment_results"][new_id] = record.model_dump()
        data["assessment_result_seq"] = int(new_id.rsplit("-", 1)[1])
        self._commit(data)
        return self._result_wire(record)

    @tool
    def list_assessment_results(
        self,
        referral_id: str,
        referral_version: Optional[int] = None,
        include_voided: bool = False,
    ) -> dict:
        """List the local assessment results recorded for one referral, ordered by result ID.

        Args:
            referral_id: Referral business ID whose local assessment results are read.
            referral_version: Optional received referral version filter.
            include_voided: When true, VOID results are listed alongside ACTIVE results; default false.

        Returns:
            Object with a results array of assessment result objects (id, area, instrument,
            administered_on, examiner, summary, status) used to confirm coverage before export.
        """
        if not isinstance(referral_id, str):
            return _error(
                "INVALID_ARGUMENT", "referral_id must be a string such as EVAL-2026-0041.", "referral_id"
            )
        if referral_version is not None and not _is_int(referral_version):
            return _error(
                "INVALID_ARGUMENT",
                "referral_version must be an integer or omitted.",
                "referral_version",
            )
        if not self._referral_versions_for(referral_id):
            return _error(
                "NOT_FOUND",
                f"Referral {referral_id!r} has no received version; received referral IDs are "
                f"{sorted({r.referral_id for r in self.config.referral_versions.values()})}.",
                "referral_id",
            )
        rows = []
        for row in sorted(
            self.config.assessment_results.values(), key=lambda r: r.assessment_result_id
        ):
            if row.referral_id != referral_id:
                continue
            if referral_version is not None and row.referral_version != referral_version:
                continue
            if row.status == "VOID" and not include_voided:
                continue
            rows.append(self._result_wire(row))
        return {"results": rows}

    @tool
    def void_assessment_result(self, assessment_result_id: str) -> dict:
        """Retire a mis-recorded local assessment result without deleting its audit history.

        The result becomes VOID and is excluded from report coverage and assessments_completed;
        already-exported report versions are never rewritten but become evidence_stale on read.
        Voiding an already VOID result returns it unchanged.

        Args:
            assessment_result_id: Local result ID from record_assessment_result or list_assessment_results.

        Returns:
            The assessment result object with status VOID, or an error envelope with error.code
            NOT_FOUND when the ID is unknown.
        """
        if not isinstance(assessment_result_id, str):
            return _error(
                "INVALID_ARGUMENT",
                "assessment_result_id must be a string such as ASR-RES-0001.",
                "assessment_result_id",
            )
        existing = self.config.assessment_results.get(assessment_result_id)
        if existing is None:
            return _error(
                "NOT_FOUND",
                f"Assessment result {assessment_result_id!r} does not exist; recorded result IDs are "
                f"{sorted(self.config.assessment_results)[:5]}.",
                "assessment_result_id",
            )
        if existing.status == "VOID":
            return self._result_wire(existing)
        record = existing.model_copy(update={"status": "VOID"})
        data = self.config.model_dump()
        data["assessment_results"][assessment_result_id] = record.model_dump()
        self._commit(data)
        return self._result_wire(record)

    # -- report drafts ---------------------------------------------------

    @tool
    def create_report_draft(
        self,
        referral_id: str,
        referral_version: int,
        evaluation_completed_on: str,
        eligibility: Eligibility,
        primary_category: Optional[Category],
        secondary_category: Optional[Category],
        recommended_service: Optional[Service],
        recommended_minutes_per_week: Optional[int],
        assessor_id: str,
    ) -> dict:
        """Start an unsent report draft for the current, ACTIVE version of a received referral.

        The draft is not a wire version. evaluation_completed_on must be on or after the
        referral's consent_received_on and not after the current America/Chicago date;
        ELIGIBLE requires a primary_category, a recommended_service and positive minutes, while
        NOT_ELIGIBLE and DEFERRED require all four of those fields to be null.

        Args:
            referral_id: Referral business ID from the received referral.
            referral_version: Current received referral version to rely on.
            evaluation_completed_on: America/Chicago completion date, YYYY-MM-DD.
            eligibility: ELIGIBLE, NOT_ELIGIBLE or DEFERRED.
            primary_category: SPECIFIC_LEARNING_DISABILITY, SPEECH_LANGUAGE_IMPAIRMENT, OTHER_HEALTH_IMPAIRMENT, AUTISM or INTELLECTUAL_DISABILITY; null unless ELIGIBLE.
            secondary_category: Same list or null; must differ from primary_category when both are present.
            recommended_service: SPEECH, OCCUPATIONAL_THERAPY, PHYSICAL_THERAPY or COUNSELING; null unless ELIGIBLE.
            recommended_minutes_per_week: Positive minutes per week for ELIGIBLE; null otherwise.
            assessor_id: Lead assessor of record, such as ASR-0417.

        Returns:
            The draft object including draft_id and the system-assigned report_id, which
            export_evaluation_report consumes to publish version 1.
        """
        if not isinstance(referral_id, str):
            return _error(
                "INVALID_ARGUMENT", "referral_id must be a string such as EVAL-2026-0041.", "referral_id"
            )
        if not _is_int(referral_version) or referral_version < 1:
            return _error(
                "INVALID_ARGUMENT",
                "referral_version must be an integer starting at 1.",
                "referral_version",
            )
        referral = self._referral_at(referral_id, referral_version)
        if referral is None:
            return _error(
                "NOT_FOUND",
                f"Referral {referral_id!r} version {referral_version} has not been received; received "
                f"versions of that referral are "
                f"{[r.version for r in self._referral_versions_for(referral_id)]}.",
                "referral_version",
            )
        current = self._current_referral(referral_id)
        if current is None or current.version != referral_version:
            return _error(
                "REFERRAL_NOT_CURRENT",
                f"Referral {referral_id} current version is "
                f"{current.version if current else None}; a new report draft must rely on that "
                f"current version, not {referral_version}.",
                "referral_version",
            )
        if current.status != "ACTIVE":
            return _error(
                "REFERRAL_WITHDRAWN",
                f"Referral {referral_id} version {current.version} is WITHDRAWN; a new report draft "
                f"requires an ACTIVE current referral version.",
                "referral_id",
            )
        if not isinstance(assessor_id, str):
            return _error(
                "INVALID_ARGUMENT", "assessor_id must be a string such as ASR-0417.", "assessor_id"
            )

        content_error = self._validate_report_content(
            eligibility,
            primary_category,
            secondary_category,
            recommended_service,
            recommended_minutes_per_week,
            evaluation_completed_on,
            referral.consent_received_on,
        )
        if content_error is not None:
            return content_error

        draft_id = self._allocate_draft_id()
        report_id = self._allocate_report_id(referral_id)
        try:
            draft = ReportDraft(
                draft_id=draft_id,
                report_id=report_id,
                supersedes_version=None,
                referral_id=referral_id,
                referral_version=referral_version,
                student_ref=referral.student_ref,
                evaluation_completed_on=evaluation_completed_on,
                eligibility=eligibility,
                primary_category=primary_category,
                secondary_category=secondary_category,
                recommended_service=recommended_service,
                recommended_minutes_per_week=recommended_minutes_per_week,
                assessor_id=assessor_id,
            )
        except ValidationError as exc:
            first = exc.errors()[0]
            field_name = str(first.get("loc", ("draft",))[0])
            return _error(
                "INVALID_ARGUMENT",
                f"draft field {field_name} is invalid: {first.get('msg')}.",
                field_name,
            )

        data = self.config.model_dump()
        data["report_drafts"][draft_id] = draft.model_dump()
        data["draft_seq"] = int(draft_id.rsplit("-", 1)[1])
        self._commit(data)
        return self._draft_wire(draft)

    @tool
    def create_report_revision_draft(self, source_report_id: str) -> dict:
        """Start a correction draft seeded from a report's current highest FINAL version.

        The draft keeps the same report_id and sets supersedes_version to that current version;
        every report business and content field is copied so the operator only has to change
        what is being corrected. No wire version is created until export.

        Args:
            source_report_id: Report business ID whose current version is the correction source.

        Returns:
            The new draft object with draft_id, report_id, supersedes_version (the current
            report version) and the copied field values, ready for update_report_draft.
        """
        if not isinstance(source_report_id, str):
            return _error(
                "INVALID_ARGUMENT",
                "source_report_id must be a string such as EVR-2026-0041.",
                "source_report_id",
            )
        source = self._current_report(source_report_id)
        if source is None:
            return _error(
                "NOT_FOUND",
                f"Report {source_report_id!r} has no exported version; exported report IDs are "
                f"{sorted({r.report_id for r in self.config.report_versions.values()})}.",
                "source_report_id",
            )
        draft_id = self._allocate_draft_id()
        draft = ReportDraft(
            draft_id=draft_id,
            report_id=source.report_id,
            supersedes_version=source.version,
            referral_id=source.referral_id,
            referral_version=source.referral_version,
            student_ref=source.student_ref,
            evaluation_completed_on=source.evaluation_completed_on,
            eligibility=source.eligibility,
            primary_category=source.primary_category,
            secondary_category=source.secondary_category,
            recommended_service=source.recommended_service,
            recommended_minutes_per_week=source.recommended_minutes_per_week,
            assessor_id=source.assessor_id,
        )
        data = self.config.model_dump()
        data["report_drafts"][draft_id] = draft.model_dump()
        data["draft_seq"] = int(draft_id.rsplit("-", 1)[1])
        self._commit(data)
        return self._draft_wire(draft)

    @tool
    def update_report_draft(
        self,
        draft_id: str,
        referral_id: Optional[str] = None,
        referral_version: Optional[int] = None,
        evaluation_completed_on: Optional[str] = None,
        eligibility: Optional[Eligibility] = None,
        primary_category: Optional[Category] = _KEEP,
        secondary_category: Optional[Category] = _KEEP,
        recommended_service: Optional[Service] = _KEEP,
        recommended_minutes_per_week: Optional[int] = _KEEP,
        assessor_id: Optional[str] = None,
    ) -> dict:
        """Correct an unsent draft before it becomes a report version.

        Omitted arguments keep their current draft values; passing null clears a nullable field.
        referral_id and referral_version must be supplied together, the new referral version must
        exist, and student_ref is re-derived from it. report_id and supersedes_version are fixed.
        A refused update leaves the draft unchanged.

        Args:
            draft_id: Open draft ID from create_report_draft, create_report_revision_draft or list_report_drafts.
            referral_id: Corrected referral business ID; supply with referral_version.
            referral_version: Corrected received referral version; supply with referral_id.
            evaluation_completed_on: Corrected America/Chicago completion date, YYYY-MM-DD.
            eligibility: Corrected ELIGIBLE, NOT_ELIGIBLE or DEFERRED.
            primary_category: Corrected category, or null.
            secondary_category: Corrected secondary category, or null.
            recommended_service: Corrected SPEECH, OCCUPATIONAL_THERAPY, PHYSICAL_THERAPY or COUNSELING, or null.
            recommended_minutes_per_week: Corrected integer minutes per week, or null.
            assessor_id: Corrected lead assessor of record.

        Returns:
            The updated draft object with every current field value, or an error envelope with
            error.code such as NOT_FOUND or INVALID_REPORT_CONTENT when nothing was written.
        """
        if not isinstance(draft_id, str):
            return _error(
                "INVALID_ARGUMENT", "draft_id must be a string such as DRF-2026-0001.", "draft_id"
            )
        draft = self.config.report_drafts.get(draft_id)
        if draft is None:
            return _error(
                "NOT_FOUND",
                f"Draft {draft_id!r} is not open; open draft IDs are "
                f"{sorted(self.config.report_drafts)}.",
                "draft_id",
            )
        if (referral_id is None) != (referral_version is None):
            return _error(
                "INVALID_ARGUMENT",
                "referral_id and referral_version must be supplied together to change the draft basis.",
                "referral_id" if referral_id is None else "referral_version",
            )
        if referral_version is not None and (not _is_int(referral_version) or referral_version < 1):
            return _error(
                "INVALID_ARGUMENT",
                "referral_version must be an integer starting at 1.",
                "referral_version",
            )
        new_referral_id = draft.referral_id if referral_id is None else referral_id
        new_referral_version = (
            draft.referral_version if referral_version is None else referral_version
        )
        referral = self._referral_at(new_referral_id, new_referral_version)
        if referral is None:
            return _error(
                "NOT_FOUND",
                f"Referral {new_referral_id!r} version {new_referral_version} has not been received; "
                f"received versions of that referral are "
                f"{[r.version for r in self._referral_versions_for(new_referral_id)]}.",
                "referral_version",
            )

        new_completed = (
            draft.evaluation_completed_on if evaluation_completed_on is None else evaluation_completed_on
        )
        new_eligibility = draft.eligibility if eligibility is None else eligibility
        new_primary = draft.primary_category if primary_category == _KEEP else primary_category
        new_secondary = (
            draft.secondary_category if secondary_category == _KEEP else secondary_category
        )
        new_service = draft.recommended_service if recommended_service == _KEEP else recommended_service
        new_minutes = (
            draft.recommended_minutes_per_week
            if recommended_minutes_per_week == _KEEP
            else recommended_minutes_per_week
        )
        new_assessor = draft.assessor_id if assessor_id is None else assessor_id
        if not isinstance(new_assessor, str):
            return _error(
                "INVALID_ARGUMENT", "assessor_id must be a string such as ASR-0417.", "assessor_id"
            )

        content_error = self._validate_report_content(
            new_eligibility,
            new_primary,
            new_secondary,
            new_service,
            new_minutes,
            new_completed,
            referral.consent_received_on,
        )
        if content_error is not None:
            return content_error

        try:
            updated = ReportDraft(
                draft_id=draft.draft_id,
                report_id=draft.report_id,
                supersedes_version=draft.supersedes_version,
                referral_id=referral.referral_id,
                referral_version=referral.version,
                student_ref=referral.student_ref,
                evaluation_completed_on=new_completed,
                eligibility=new_eligibility,
                primary_category=new_primary,
                secondary_category=new_secondary,
                recommended_service=new_service,
                recommended_minutes_per_week=new_minutes,
                assessor_id=new_assessor,
            )
        except ValidationError as exc:
            first = exc.errors()[0]
            field_name = str(first.get("loc", ("draft",))[0])
            return _error(
                "INVALID_ARGUMENT",
                f"draft field {field_name} is invalid: {first.get('msg')}.",
                field_name,
            )

        data = self.config.model_dump()
        data["report_drafts"][draft_id] = updated.model_dump()
        self._commit(data)
        return self._draft_wire(updated)

    @tool
    def list_report_drafts(
        self, referral_id: Optional[str] = None, report_id: Optional[str] = None
    ) -> dict:
        """List every open unsent report draft, ordered by draft_id.

        Args:
            referral_id: Optional referral business ID filter.
            report_id: Optional report business ID filter, for recovering an interrupted correction.

        Returns:
            Object with a drafts array of full draft objects (draft_id, report_id,
            supersedes_version, referral basis, student_ref and report content fields).
        """
        rows = []
        for draft_id in sorted(self.config.report_drafts):
            draft = self.config.report_drafts[draft_id]
            if referral_id is not None and draft.referral_id != referral_id:
                continue
            if report_id is not None and draft.report_id != report_id:
                continue
            rows.append(self._draft_wire(draft))
        return {"drafts": rows}

    @tool
    def discard_report_draft(self, draft_id: str) -> dict:
        """Withdraw an unsent report draft so it can never become a wire version.

        The draft is deleted; no report version is created and no wire value changes. Exported
        report versions cannot be discarded — the only post-export correction path is exporting
        a new version of the same report_id.

        Args:
            draft_id: Open draft ID from create_report_draft, create_report_revision_draft or list_report_drafts.

        Returns:
            Object with draft_id and discarded true, or an error envelope with error.code
            NOT_FOUND when the draft is not open.
        """
        if not isinstance(draft_id, str):
            return _error(
                "INVALID_ARGUMENT", "draft_id must be a string such as DRF-2026-0001.", "draft_id"
            )
        if draft_id not in self.config.report_drafts:
            return _error(
                "NOT_FOUND",
                f"Draft {draft_id!r} is not open; open draft IDs are "
                f"{sorted(self.config.report_drafts)}. Exported report versions cannot be discarded.",
                "draft_id",
            )
        data = self.config.model_dump()
        data["report_drafts"].pop(draft_id, None)
        self._commit(data)
        return {"draft_id": draft_id, "discarded": True}

    # -- export and reads ------------------------------------------------

    @tool
    def export_evaluation_report(self, draft_id: str) -> dict:
        """Publish the next FINAL evaluation report version from an open draft.

        Version 1 requires a draft with null supersedes_version and a report_id with no versions;
        a correction requires supersedes_version equal to the report's current highest version.
        Export also requires every suspected area of the named referral version to be covered by
        ACTIVE assessment results using at least two distinct instruments. The draft is consumed
        and a successful export is the only operation that advances report state.

        Args:
            draft_id: Open draft ID from create_report_draft, create_report_revision_draft or list_report_drafts.

        Returns:
            The published report wire object (report_id, version, supersedes_version, referral
            basis, eligibility, categories, assessments_completed, recommendation, assessor,
            status FINAL) to relay to CedarValleySchools.
        """
        if not isinstance(draft_id, str):
            return _error(
                "INVALID_ARGUMENT", "draft_id must be a string such as DRF-2026-0001.", "draft_id"
            )
        draft = self.config.report_drafts.get(draft_id)
        if draft is None:
            return _error(
                "NOT_FOUND",
                f"Draft {draft_id!r} is not open; open draft IDs are "
                f"{sorted(self.config.report_drafts)}.",
                "draft_id",
            )
        versions = self._report_versions_for(draft.report_id)
        current_report = versions[-1] if versions else None
        if draft.supersedes_version is None:
            if current_report is not None:
                return _error(
                    "STALE_SUPERSESSION",
                    f"Report {draft.report_id} already has version {current_report.version}; a new "
                    f"version must supersede it. Create a revision draft with "
                    f"create_report_revision_draft.",
                    "supersedes_version",
                )
            new_version = 1
            supersedes_version = None
        else:
            if current_report is None or current_report.version != draft.supersedes_version:
                return _error(
                    "STALE_SUPERSESSION",
                    f"Draft {draft_id} supersedes version {draft.supersedes_version} but report "
                    f"{draft.report_id} current version is "
                    f"{current_report.version if current_report else None}; create a new revision "
                    f"draft from the current version.",
                    "supersedes_version",
                )
            new_version = current_report.version + 1
            supersedes_version = current_report.version

        referral = self._referral_at(draft.referral_id, draft.referral_version)
        if referral is None:
            return _error(
                "NOT_FOUND",
                f"Referral {draft.referral_id!r} version {draft.referral_version} has not been received; "
                f"received versions of that referral are "
                f"{[r.version for r in self._referral_versions_for(draft.referral_id)]}.",
                "referral_version",
            )
        current_referral = self._current_referral(draft.referral_id)
        if draft.supersedes_version is None:
            if (
                current_referral is None
                or current_referral.version != draft.referral_version
                or current_referral.status != "ACTIVE"
            ):
                return _error(
                    "REFERRAL_NOT_CURRENT",
                    f"A new report for {draft.referral_id} must rely on its current ACTIVE referral "
                    f"version "
                    f"({current_referral.version if current_referral else None}, status "
                    f"{current_referral.status if current_referral else None}); the draft names "
                    f"version {draft.referral_version}.",
                    "referral_version",
                )
        else:
            unchanged_basis = (
                current_report is not None
                and draft.referral_id == current_report.referral_id
                and draft.referral_version == current_report.referral_version
                and referral.student_ref == current_report.student_ref
            )
            if not unchanged_basis:
                if (
                    current_referral is None
                    or current_referral.version != draft.referral_version
                    or current_referral.status != "ACTIVE"
                ):
                    return _error(
                        "REFERRAL_NOT_CURRENT",
                        f"Draft {draft_id} changes its referral basis, so it must rely on the current "
                        f"ACTIVE referral version "
                        f"({current_referral.version if current_referral else None}, status "
                        f"{current_referral.status if current_referral else None}); the draft names "
                        f"version {draft.referral_version}.",
                        "referral_version",
                    )

        content_error = self._validate_report_content(
            draft.eligibility,
            draft.primary_category,
            draft.secondary_category,
            draft.recommended_service,
            draft.recommended_minutes_per_week,
            draft.evaluation_completed_on,
            referral.consent_received_on,
        )
        if content_error is not None:
            return content_error

        active_results = self._active_results(draft.referral_id, draft.referral_version)
        areas_present = {row.area for row in active_results}
        assessments_completed = [area for area in AREA_ORDER if area in areas_present]
        missing = [area for area in referral.suspected_areas if area not in areas_present]
        instruments = {row.instrument_name for row in active_results}
        if missing or len(instruments) < 2:
            reasons = []
            if missing:
                reasons.append(
                    f"the referral's suspected areas {missing} have no ACTIVE assessment result"
                )
            if len(instruments) < 2:
                reasons.append(
                    f"at least two distinct instrument_name values are required and only "
                    f"{sorted(instruments)} were recorded"
                )
            return _error(
                "INCOMPLETE_ASSESSMENT",
                f"Referral {draft.referral_id} version {draft.referral_version} evidence is incomplete: "
                + "; ".join(reasons)
                + ". Record the missing evidence with record_assessment_result before exporting.",
                "assessments_completed",
            )

        completed = date.fromisoformat(draft.evaluation_completed_on)
        early = [row for row in active_results if date.fromisoformat(row.administered_on) > completed]
        if early:
            return _error(
                "INVALID_COMPLETION_DATE",
                f"evaluation_completed_on {draft.evaluation_completed_on} precedes the administration "
                f"date of contributing assessment results "
                f"{[(row.assessment_result_id, row.administered_on) for row in early]}.",
                "evaluation_completed_on",
            )

        try:
            record = EvaluationReport(
                report_id=draft.report_id,
                version=new_version,
                supersedes_version=supersedes_version,
                referral_id=draft.referral_id,
                referral_version=draft.referral_version,
                student_ref=referral.student_ref,
                evaluation_completed_on=draft.evaluation_completed_on,
                eligibility=draft.eligibility,
                primary_category=draft.primary_category,
                secondary_category=draft.secondary_category,
                assessments_completed=assessments_completed,
                recommended_service=draft.recommended_service,
                recommended_minutes_per_week=draft.recommended_minutes_per_week,
                assessor_id=draft.assessor_id,
                status="FINAL",
                contributing_assessment_result_ids=[
                    row.assessment_result_id for row in active_results
                ],
            )
        except ValidationError as exc:
            first = exc.errors()[0]
            field_name = str(first.get("loc", ("report",))[0])
            return _error(
                "INVALID_ARGUMENT",
                f"report field {field_name} is invalid: {first.get('msg')}.",
                field_name,
            )

        data = self.config.model_dump()
        data["report_versions"][_report_key(record.report_id, record.version)] = record.model_dump()
        data["report_drafts"].pop(draft_id, None)
        self._commit(data)
        return self._report_wire(record)

    @tool
    def get_evaluation_report(self, report_id: str, version: Optional[int] = None) -> dict:
        """Read every exported version of a report, including superseded versions.

        Each returned version carries the full report wire object plus two computed read-only
        flags: late (evaluation completed after the relied-on referral version's due_by) and
        evidence_stale (a contributing assessment result was voided or new active evidence exists
        for that referral version).

        Args:
            report_id: Report business ID from export_evaluation_report or list_evaluation_reports.
            version: Optional specific exported version to return; omit for all versions.

        Returns:
            Object with report_id, current_version (always the highest exported) and a versions
            array of {report, late, evidence_stale} wrappers ordered by version.
        """
        if not isinstance(report_id, str):
            return _error(
                "INVALID_ARGUMENT", "report_id must be a string such as EVR-2026-0041.", "report_id"
            )
        if version is not None and not _is_int(version):
            return _error("INVALID_ARGUMENT", "version must be an integer or omitted.", "version")
        rows = self._report_versions_for(report_id)
        if not rows:
            return _error(
                "NOT_FOUND",
                f"Report {report_id!r} has no exported version; exported report IDs are "
                f"{sorted({r.report_id for r in self.config.report_versions.values()})}.",
                "report_id",
            )
        current_version = rows[-1].version
        selected = rows if version is None else [r for r in rows if r.version == version]
        if not selected:
            return _error(
                "NOT_FOUND",
                f"Report {report_id!r} has exported versions {[r.version for r in rows]}; "
                f"{version} was not exported.",
                "version",
            )
        wrappers = []
        for row in selected:
            referral = self._referral_at(row.referral_id, row.referral_version)
            late = referral is not None and row.evaluation_completed_on > referral.due_by
            snapshot = set(row.contributing_assessment_result_ids)
            active_ids = {
                result.assessment_result_id
                for result in self._active_results(row.referral_id, row.referral_version)
            }
            stale = False
            for result_id in row.contributing_assessment_result_ids:
                held = self.config.assessment_results.get(result_id)
                if held is None or held.status != "ACTIVE":
                    stale = True
                    break
            if not stale and active_ids - snapshot:
                stale = True
            wrappers.append(
                {
                    "report": self._report_wire(row),
                    "late": late,
                    "evidence_stale": stale,
                }
            )
        return {
            "report_id": report_id,
            "current_version": current_version,
            "versions": wrappers,
        }

    @tool
    def list_evaluation_reports(
        self, student_ref: Optional[str] = None, referral_id: Optional[str] = None
    ) -> dict:
        """List the current version of each exported report, ordered by report_id.

        Args:
            student_ref: Optional district student reference filter.
            referral_id: Optional referral business ID filter.

        Returns:
            Object with a reports array of current report wire objects (highest exported version
            per report_id), used to verify what has already been issued to the district.
        """
        current: Dict[str, EvaluationReport] = {}
        for row in self.config.report_versions.values():
            held = current.get(row.report_id)
            if held is None or row.version > held.version:
                current[row.report_id] = row
        rows = []
        for report_id in sorted(current):
            row = current[report_id]
            if student_ref is not None and row.student_ref != student_ref:
                continue
            if referral_id is not None and row.referral_id != referral_id:
                continue
            rows.append(self._report_wire(row))
        return {"reports": rows}


DATABASE_SCHEMA = [
    EvaluationReferral,
    AssessmentResult,
    ReportDraft,
    EvaluationReport,
    PrairieAssessmentCenterModel,
]

TOOL_CLASS = PrairieAssessmentCenter
