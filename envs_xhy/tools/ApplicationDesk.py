"""ApplicationDesk - HiringOffice recruiter screening desk.

One member, one operator: the agency recruiter / screening coordinator works
application cases for the Cedar Bench Kitchen evening line-cook requisition.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError, field_validator

from src.utils.decorator import tool

INITIAL_TIME = "2026-07-20T14:00:00+00:00"

DecisionCode = Literal["meets_requirements", "partially_meets", "does_not_meet"]
RequirementCode = Literal[
    "FOOD_HANDLER_CERT",
    "LINE_COOK_EXPERIENCE_YEARS",
    "SHIFT_AVAILABILITY",
    "PAY_EXPECTATION",
    "COMMUTE_MAX_MINUTES",
    "WORK_LOCATION",
]
AssessmentOutcome = Literal["met", "not_met", "unverified"]
EvidenceSource = Literal["resume_version", "candidate_stated_preference", "conversation_note"]
NoteChannel = Literal["phone_call", "video_call", "email", "text_message", "in_person"]
NoteVisibility = Literal["recruiter_private", "shareable_with_panel"]
NoteState = Literal["filed", "void"]
CaseStatus = Literal["intake", "screening", "shortlisted", "released_to_panel", "declined", "closed"]
StatusLabel = Literal["submitted", "screening", "interview scheduled", "offer extended", "hired", "closed"]
PublicReason = Literal["candidate withdrew", "offer withdrawn", "position filled"]
DeclineReasonCode = Literal[
    "lacks_required_certification",
    "insufficient_experience",
    "pay_expectation_above_range",
    "availability_mismatch",
    "shift_mismatch",
]
ClosureReasonCode = Literal["candidate_withdrew", "offer_withdrawn", "position_filled"]
ReasonCode = Literal[
    "lacks_required_certification",
    "insufficient_experience",
    "pay_expectation_above_range",
    "availability_mismatch",
    "shift_mismatch",
    "candidate_withdrew",
    "offer_withdrawn",
    "position_filled",
]
ContactMethod = Literal["text", "email", "phone"]
ShiftPeriod = Literal["evening", "day", "morning", "night", "flexible"]
SupersedeReasonCode = Literal[
    "preference_changed",
    "requisition_changed",
    "screening_corrected",
    "recorded_version_corrected",
    "outcome_corrected",
]
ShortlistStatus = Literal["issued", "released", "withdrawn"]
WithdrawalReasonCode = Literal[
    "preference_changed",
    "requisition_changed",
    "screening_corrected",
    "candidate_withdrew",
    "closed_by_recruiter",
]
MatchState = Literal["match", "mismatch", "not_stated"]
PayMatchState = Literal["within_range", "below_range_min", "above_range_max", "not_stated"]
ScreeningCurrency = Literal["current", "stale", "none"]


def _canon_money(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("money amounts must be decimal text such as '22.00'")
    text = value.strip()
    if text == "":
        raise ValueError("money amounts must not be empty")
    try:
        amount = Decimal(text)
    except (InvalidOperation, ValueError):
        raise ValueError("'" + value + "' is not a decimal amount")
    if not amount.is_finite():
        raise ValueError("'" + value + "' is not a finite decimal amount")
    try:
        quantized = amount.quantize(Decimal("0.01"))
    except (InvalidOperation, ArithmeticError, ValueError):
        raise ValueError(
            "'" + value + "' is not a supported money amount; give at most two decimal places"
        )
    if quantized != amount:
        raise ValueError("'" + value + "' has more than two decimal places")
    return f"{quantized:.2f}"


def _check_date_text(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("dates must be YYYY-MM-DD text")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError("'" + value + "' is not a calendar date in YYYY-MM-DD form")
    if parsed.isoformat() != value:
        raise ValueError("'" + value + "' is not a calendar date in YYYY-MM-DD form")
    return value


def _parse_instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("instants must be ISO-8601 date-time text")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError("'" + value + "' is not an ISO-8601 date-time")
    if parsed.tzinfo is None:
        raise ValueError("'" + value + "' must include a UTC offset")
    return parsed.astimezone(timezone.utc)


def _ident(value: str, field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(field + " must be a string")
    if value == "":
        raise ValueError(field + " must not be empty")
    return value


def _int_arg(value: int, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(field + " must be an integer")
    if value < minimum:
        raise ValueError(field + " must be at least " + str(minimum))
    return value


class RequirementSpec(BaseModel):
    requirement_code: RequirementCode
    required_value: str
    description: str = ""


class RequisitionSnapshot(BaseModel):
    snapshot_reference: str
    requisition_reference: str
    version: int = Field(ge=1)
    employer_name: str
    job_title: str
    work_location: str
    shift: str
    shift_period: ShiftPeriod
    pay_min_hourly: str
    pay_max_hourly: str
    requirements: List[RequirementSpec] = Field(default_factory=list)
    application_close_date: str
    target_start_date: str
    employment_type: str = "hourly"
    public_terms: str = ""
    received_at: str

    @field_validator("pay_min_hourly", "pay_max_hourly")
    @classmethod
    def _money(cls, value: str) -> str:
        return _canon_money(value)

    @field_validator("application_close_date", "target_start_date")
    @classmethod
    def _dates(cls, value: str) -> str:
        return _check_date_text(value)


class CandidateSnapshot(BaseModel):
    candidate_reference: str
    full_name: str
    email: str
    phone: str
    location: str
    recorded_at: str


class WorkHistoryEntry(BaseModel):
    employer: str
    title: str
    start_date: str
    end_date: Optional[str] = None
    months: int = Field(ge=0)


class CertificateEntry(BaseModel):
    certificate_code: Literal["FOOD_HANDLER_CERT", "OTHER"]
    name: str
    reference_number: Optional[str] = None
    issued_on: Optional[str] = None
    expires_on: Optional[str] = None


class ResumeContent(BaseModel):
    headline: str = ""
    summary: str = ""
    work_history: List[WorkHistoryEntry] = Field(default_factory=list)
    certificates: List[CertificateEntry] = Field(default_factory=list)
    skills: List[str] = Field(default_factory=list)
    education: List[str] = Field(default_factory=list)


class ResumeSnapshot(BaseModel):
    resume_reference: str
    candidate_reference: str
    version: int = Field(ge=1)
    content: ResumeContent
    created_at: str
    change_reason: str = ""


class PreferenceSnapshot(BaseModel):
    preference_reference: str
    candidate_reference: str
    version: int = Field(ge=1)
    desired_shift: Optional[ShiftPeriod] = None
    max_commute_minutes: Optional[int] = Field(default=None, ge=0)
    min_hourly_rate: Optional[str] = None
    contact_method: ContactMethod = "email"
    created_at: str
    change_reason: str = ""

    @field_validator("min_hourly_rate")
    @classmethod
    def _rate(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        return _canon_money(value)


class RequirementAssessment(BaseModel):
    requirement_code: RequirementCode
    required_value: str
    assessed_value: str
    assessment: AssessmentOutcome
    evidence_source: EvidenceSource
    evidence_reference: str
    note: str = ""


class ScreeningDecision(BaseModel):
    screening_reference: str
    application_reference: str
    candidate_reference: str
    requisition_reference: str
    decision_version: int = Field(ge=1)
    decision_code: DecisionCode
    requisition_version_screened: int = Field(ge=1)
    preference_version_screened: int = Field(ge=1)
    resume_version_reviewed: int = Field(ge=1)
    assessments: List[RequirementAssessment] = Field(default_factory=list)
    stated_pay_minimum_hourly: Optional[str] = None
    shift_match: MatchState
    pay_match: PayMatchState
    screening_note: str = ""
    decided_at: str
    decided_by: str = "agency_recruiter"
    supersedes_decision_reference: Optional[str] = None
    superseded_by: Optional[str] = None
    supersede_reason_code: Optional[str] = None
    currency_basis: Literal["USD/hour"] = "USD/hour"


class ConversationNote(BaseModel):
    note_reference: str
    candidate_reference: str
    application_reference: Optional[str] = None
    occurred_on: str
    occurred_at: Optional[str] = None
    channel: NoteChannel
    author: str = "agency_recruiter"
    body: str
    visibility: NoteVisibility = "recruiter_private"
    version: int = Field(default=1, ge=1)
    supersedes_note_reference: Optional[str] = None
    superseded_by: Optional[str] = None
    note_state: NoteState = "filed"
    void_reason: Optional[str] = None
    recorded_at: str


class ShortlistHandoff(BaseModel):
    shortlist_reference: str
    application_reference: str
    requisition_reference: str
    requisition_version: int = Field(ge=1)
    screening_reference: str
    decision_version: int = Field(ge=1)
    candidate_reference: str
    candidate_name: str
    candidate_contact_method: ContactMethod
    candidate_contact_value: str
    included_note_references: List[str] = Field(default_factory=list)
    panel_note: str = ""
    status: ShortlistStatus = "issued"
    issued_at: str
    released_at: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = None
    withdrawal_note: Optional[str] = None
    needs_review: bool = False
    superseded_by: Optional[str] = None


class StatusNoticeOut(BaseModel):
    notice_reference: str
    application_reference: str
    status_label: StatusLabel
    public_reason: Optional[PublicReason] = None
    emitted_at: str
    applied_source: Literal["ApplicationDesk"] = "ApplicationDesk"


class ApplicationCase(BaseModel):
    application_reference: str
    candidate_reference: str
    opening_reference: str
    requisition_reference: str
    requisition_version_cited: int = Field(ge=1)
    submitted_resume_version: int = Field(ge=1)
    submitted_preference_version: int = Field(ge=1)
    submitted_at: str
    case_status: CaseStatus = "intake"
    decision_references: List[str] = Field(default_factory=list)
    current_screening_decision_reference: Optional[str] = None
    live_shortlist_reference: Optional[str] = None
    closed_reason_code: Optional[ReasonCode] = None
    closed_at: Optional[str] = None
    created_at: str
    updated_at: str


def _fixture_requisitions() -> Dict[str, RequisitionSnapshot]:
    snap = RequisitionSnapshot(
        snapshot_reference="REQ-26-0142:v1",
        requisition_reference="REQ-26-0142",
        version=1,
        employer_name="Cedar Bench Kitchen",
        job_title="Evening Line Cook",
        work_location="Boise, Idaho, USA",
        shift="15:00-23:00",
        shift_period="evening",
        pay_min_hourly="21.00",
        pay_max_hourly="24.00",
        requirements=[
            RequirementSpec(
                requirement_code="FOOD_HANDLER_CERT",
                required_value="current food-handler card",
                description="A valid Idaho food-handler certification card",
            ),
            RequirementSpec(
                requirement_code="LINE_COOK_EXPERIENCE_YEARS",
                required_value="2",
                description="At least two years of line-cook experience",
            ),
            RequirementSpec(
                requirement_code="SHIFT_AVAILABILITY",
                required_value="evening 15:00-23:00",
                description="Available to work the evening shift",
            ),
            RequirementSpec(
                requirement_code="WORK_LOCATION",
                required_value="Boise, Idaho",
                description="Able to work on site in Boise, Idaho",
            ),
        ],
        application_close_date="2026-08-03",
        target_start_date="2026-08-17",
        employment_type="hourly",
        public_terms=(
            "Cedar Bench Kitchen in Boise, Idaho is hiring an evening line cook, "
            "15:00-23:00, USD 21.00-24.00 per hour. A current food-handler card and two "
            "years of line-cook experience are required. Applications close 2026-08-03; "
            "target start 2026-08-17."
        ),
        received_at=INITIAL_TIME,
    )
    return {snap.snapshot_reference: snap}


def _fixture_candidates() -> Dict[str, CandidateSnapshot]:
    maya = CandidateSnapshot(
        candidate_reference="CAND-5501",
        full_name="Maya Chen",
        email="maya.chen@example.com",
        phone="+1-208-555-0148",
        location="Boise, Idaho",
        recorded_at=INITIAL_TIME,
    )
    jordan = CandidateSnapshot(
        candidate_reference="CAND-5502",
        full_name="Jordan Alvarez",
        email="jordan.alvarez@example.com",
        phone="+1-208-555-0173",
        location="Meridian, Idaho",
        recorded_at=INITIAL_TIME,
    )
    return {maya.candidate_reference: maya, jordan.candidate_reference: jordan}


def _fixture_resumes() -> Dict[str, ResumeSnapshot]:
    maya_v1 = ResumeSnapshot(
        resume_reference="CAND-5501:v1",
        candidate_reference="CAND-5501",
        version=1,
        content=ResumeContent(
            headline="Line cook",
            summary="Line cook with three years of high-volume restaurant experience in Boise.",
            work_history=[
                WorkHistoryEntry(
                    employer="Boise Grill House",
                    title="Line Cook",
                    start_date="2023-03-01",
                    end_date="2026-06-30",
                    months=40,
                ),
                WorkHistoryEntry(
                    employer="Treasure Valley Catering",
                    title="Prep Cook",
                    start_date="2021-06-01",
                    end_date="2023-02-28",
                    months=21,
                ),
            ],
            certificates=[],
            skills=["grill", "saute", "food safety", "inventory"],
            education=["Boise High School"],
        ),
        created_at="2026-05-02T17:00:00+00:00",
        change_reason="Initial resume published to the board",
    )
    maya_v2 = ResumeSnapshot(
        resume_reference="CAND-5501:v2",
        candidate_reference="CAND-5501",
        version=2,
        content=ResumeContent(
            headline="Evening line cook",
            summary=(
                "Line cook with three years of high-volume restaurant experience in Boise; "
                "available for evening service."
            ),
            work_history=[
                WorkHistoryEntry(
                    employer="Boise Grill House",
                    title="Line Cook",
                    start_date="2023-03-01",
                    end_date="2026-06-30",
                    months=40,
                ),
                WorkHistoryEntry(
                    employer="Treasure Valley Catering",
                    title="Prep Cook",
                    start_date="2021-06-01",
                    end_date="2023-02-28",
                    months=21,
                ),
            ],
            certificates=[
                CertificateEntry(
                    certificate_code="FOOD_HANDLER_CERT",
                    name="Idaho Food Handler Card",
                    reference_number="ID-FH-884217",
                    issued_on="2025-04-01",
                    expires_on="2027-03-31",
                )
            ],
            skills=["grill", "saute", "food safety", "inventory"],
            education=["Boise High School"],
        ),
        created_at="2026-07-20T13:45:00+00:00",
        change_reason="Added the current food-handler card",
    )
    jordan_v1 = ResumeSnapshot(
        resume_reference="CAND-5502:v1",
        candidate_reference="CAND-5502",
        version=1,
        content=ResumeContent(
            headline="Prep cook",
            summary="Prep cook with one year of restaurant experience.",
            work_history=[
                WorkHistoryEntry(
                    employer="Meridian Family Diner",
                    title="Prep Cook",
                    start_date="2025-08-01",
                    end_date="2026-07-01",
                    months=11,
                )
            ],
            certificates=[],
            skills=["prep", "sanitation"],
            education=[],
        ),
        created_at="2026-07-18T19:20:00+00:00",
        change_reason="Initial resume published to the board",
    )
    return {
        maya_v1.resume_reference: maya_v1,
        maya_v2.resume_reference: maya_v2,
        jordan_v1.resume_reference: jordan_v1,
    }


def _fixture_preferences() -> Dict[str, PreferenceSnapshot]:
    maya_v1 = PreferenceSnapshot(
        preference_reference="CAND-5501:v1",
        candidate_reference="CAND-5501",
        version=1,
        desired_shift="evening",
        max_commute_minutes=30,
        min_hourly_rate="22.00",
        contact_method="text",
        created_at="2026-07-20T13:50:00+00:00",
        change_reason="Initial preferences recorded on the board",
    )
    jordan_v1 = PreferenceSnapshot(
        preference_reference="CAND-5502:v1",
        candidate_reference="CAND-5502",
        version=1,
        desired_shift="day",
        max_commute_minutes=45,
        min_hourly_rate="26.00",
        contact_method="email",
        created_at="2026-07-18T19:25:00+00:00",
        change_reason="Initial preferences recorded on the board",
    )
    return {
        maya_v1.preference_reference: maya_v1,
        jordan_v1.preference_reference: jordan_v1,
    }


def _fixture_notes() -> Dict[str, ConversationNote]:
    note = ConversationNote(
        note_reference="NOTE-1",
        candidate_reference="CAND-5501",
        application_reference=None,
        occurred_on="2026-07-15",
        occurred_at="2026-07-15T16:30:00+00:00",
        channel="phone_call",
        author="agency_recruiter",
        body=(
            "Maya confirmed she is available for evening shifts 15:00-23:00, can commute "
            "up to 30 minutes, expects at least USD 22.00 per hour and prefers text contact."
        ),
        visibility="recruiter_private",
        version=1,
        recorded_at="2026-07-15T16:45:00+00:00",
    )
    return {note.note_reference: note}


class ApplicationDeskState(BaseModel):
    current_time: str = INITIAL_TIME
    time_zone: str = "America/Boise"
    local_utc_offset_hours: int = -6
    requisition_snapshots: Dict[str, RequisitionSnapshot] = Field(default_factory=_fixture_requisitions)
    candidates: Dict[str, CandidateSnapshot] = Field(default_factory=_fixture_candidates)
    resumes: Dict[str, ResumeSnapshot] = Field(default_factory=_fixture_resumes)
    preferences: Dict[str, PreferenceSnapshot] = Field(default_factory=_fixture_preferences)
    cases: Dict[str, ApplicationCase] = Field(default_factory=dict)
    screening_decisions: Dict[str, ScreeningDecision] = Field(default_factory=dict)
    conversation_notes: Dict[str, ConversationNote] = Field(default_factory=_fixture_notes)
    shortlists: Dict[str, ShortlistHandoff] = Field(default_factory=dict)
    status_notices: Dict[str, StatusNoticeOut] = Field(default_factory=dict)
    shortlist_seq: int = 117
    screening_seq: int = 0
    note_seq: int = 1
    notice_seq: int = 0


AUTHORING_POLICY = {
    "seed": [
        "/requisition_snapshots",
        "/candidates",
        "/resumes",
        "/preferences",
        "/conversation_notes",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/time_zone",
        "/local_utc_offset_hours",
    ],
    "collections": {
        "/requisition_snapshots": {"key": "snapshot_reference"},
        "/candidates": {"key": "candidate_reference"},
        "/resumes": {"key": "resume_reference"},
        "/preferences": {"key": "preference_reference"},
        "/conversation_notes": {
            "key": "note_reference",
            "counter": "/note_seq",
            "counter_prefix": "NOTE-",
        },
        "/cases": {"key": "application_reference"},
        "/screening_decisions": {
            "key": "screening_reference",
            "counter": "/screening_seq",
            "counter_prefix": "SCREENING-",
        },
        "/shortlists": {
            "key": "shortlist_reference",
            "counter": "/shortlist_seq",
            "counter_prefix": "SHORT-",
        },
        "/status_notices": {
            "key": "notice_reference",
            "counter": "/notice_seq",
            "counter_prefix": "NOTICE-",
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits on the writable reference tables."""
    candidates = after.get("candidates") or {}
    requisitions = after.get("requisition_snapshots") or {}
    resumes = after.get("resumes") or {}
    preferences = after.get("preferences") or {}
    notes = after.get("conversation_notes") or {}
    cases = after.get("cases") or {}

    for key, snap in requisitions.items():
        if snap.get("snapshot_reference") != key:
            raise ValueError(
                f"requisition snapshot {key}: snapshot_reference must equal the map key "
                f"'{key}', got '{snap.get('snapshot_reference')}'"
            )
        expected = f"{snap.get('requisition_reference')}:v{snap.get('version')}"
        if key != expected:
            raise ValueError(
                f"requisition snapshot {key}: key must be '{expected}' "
                f"(requisition_reference + ':' + 'v' + version)"
            )

    for key, resume in resumes.items():
        if resume.get("resume_reference") != key:
            raise ValueError(
                f"resume {key}: resume_reference must equal the map key '{key}'"
            )
        expected = f"{resume.get('candidate_reference')}:v{resume.get('version')}"
        if key != expected:
            raise ValueError(f"resume {key}: key must be '{expected}'")
        if resume.get("candidate_reference") not in candidates:
            raise ValueError(
                f"resume {key}: candidate_reference '{resume.get('candidate_reference')}' "
                "is not a recorded candidate"
            )

    for key, pref in preferences.items():
        if pref.get("preference_reference") != key:
            raise ValueError(
                f"preference {key}: preference_reference must equal the map key '{key}'"
            )
        expected = f"{pref.get('candidate_reference')}:v{pref.get('version')}"
        if key != expected:
            raise ValueError(f"preference {key}: key must be '{expected}'")
        if pref.get("candidate_reference") not in candidates:
            raise ValueError(
                f"preference {key}: candidate_reference '{pref.get('candidate_reference')}' "
                "is not a recorded candidate"
            )

    for key, note in notes.items():
        if note.get("note_reference") != key:
            raise ValueError(f"note {key}: note_reference must equal the map key '{key}'")
        if note.get("candidate_reference") not in candidates:
            raise ValueError(
                f"note {key}: candidate_reference '{note.get('candidate_reference')}' "
                "is not a recorded candidate"
            )
        app_ref = note.get("application_reference")
        if app_ref is not None:
            case = cases.get(app_ref)
            if case is None:
                raise ValueError(
                    f"note {key}: application_reference '{app_ref}' is not a recorded case"
                )
            if case.get("candidate_reference") != note.get("candidate_reference"):
                raise ValueError(
                    f"note {key}: application_reference '{app_ref}' belongs to candidate "
                    f"'{case.get('candidate_reference')}', not "
                    f"'{note.get('candidate_reference')}'"
                )
        try:
            _check_date_text(note.get("occurred_on") or "")
        except ValueError as exc:
            raise ValueError(f"note {key}: occurred_on: {exc}")


class ApplicationDesk:
    """HiringOffice recruiter screening desk for application cases."""

    def __init__(self, config: dict):
        self.config = ApplicationDeskState(**config)

    # ------------------------------------------------------------------
    # internal helpers
    # ------------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _local_date(self, instant: str) -> date:
        moment = _parse_instant(instant)
        return (moment + timedelta(hours=self.config.local_utc_offset_hours)).date()

    def _err(self, code: str, message: str) -> dict:
        return {"success": False, "error": message, "code": code}

    def _refuse(self, exc: Exception, code: str = "invalid_request") -> dict:
        return {"success": False, "error": str(exc), "code": code}

    def _latest_requisition_version(self, reference: str) -> Optional[int]:
        versions = [
            snap.version
            for snap in self.config.requisition_snapshots.values()
            if snap.requisition_reference == reference
        ]
        return max(versions) if versions else None

    def _requisition(self, reference: str, version: Optional[int]) -> Optional[RequisitionSnapshot]:
        if version is None:
            version = self._latest_requisition_version(reference)
        if version is None:
            return None
        return self.config.requisition_snapshots.get(f"{reference}:v{version}")

    def _latest_resume_version(self, candidate_reference: str) -> Optional[int]:
        versions = [
            item.version
            for item in self.config.resumes.values()
            if item.candidate_reference == candidate_reference
        ]
        return max(versions) if versions else None

    def _resume(self, candidate_reference: str, version: int) -> Optional[ResumeSnapshot]:
        return self.config.resumes.get(f"{candidate_reference}:v{version}")

    def _latest_preference_version(self, candidate_reference: str) -> Optional[int]:
        versions = [
            item.version
            for item in self.config.preferences.values()
            if item.candidate_reference == candidate_reference
        ]
        return max(versions) if versions else None

    def _preference(self, candidate_reference: str, version: int) -> Optional[PreferenceSnapshot]:
        return self.config.preferences.get(f"{candidate_reference}:v{version}")

    def _current_decision(self, case: ApplicationCase) -> Optional[ScreeningDecision]:
        if not case.current_screening_decision_reference:
            return None
        return self.config.screening_decisions.get(case.current_screening_decision_reference)

    def _decision_is_current(self, decision: ScreeningDecision) -> bool:
        if decision.superseded_by:
            return False
        req_latest = self._latest_requisition_version(decision.requisition_reference)
        pref_latest = self._latest_preference_version(decision.candidate_reference)
        return (
            req_latest == decision.requisition_version_screened
            and pref_latest == decision.preference_version_screened
        )

    def _live_shortlist(self, case: ApplicationCase) -> Optional[ShortlistHandoff]:
        if not case.live_shortlist_reference:
            return None
        handoff = self.config.shortlists.get(case.live_shortlist_reference)
        if handoff is None or handoff.status not in ("issued", "released"):
            return None
        return handoff

    def _peek_ref(self, prefix: str, seq_field: str, existing: Dict[str, object]):
        number = getattr(self.config, seq_field)
        while True:
            number += 1
            reference = f"{prefix}-{number}"
            if reference not in existing:
                return number, reference

    def _commit_seq(self, seq_field: str, number: int) -> None:
        setattr(self.config, seq_field, number)

    def _emit_notice(
        self, application_reference: str, label: str, public_reason: Optional[str]
    ) -> StatusNoticeOut:
        number, reference = self._peek_ref("NOTICE", "notice_seq", self.config.status_notices)
        notice = StatusNoticeOut(
            notice_reference=reference,
            application_reference=application_reference,
            status_label=label,
            public_reason=public_reason,
            emitted_at=self._now(),
        )
        self._commit_seq("notice_seq", number)
        self.config.status_notices[reference] = notice
        return notice

    def _contact_value(self, candidate: CandidateSnapshot, method: str) -> str:
        if method == "email":
            return candidate.email
        return candidate.phone

    def _note_view(self, note: ConversationNote) -> dict:
        return {
            "note_reference": note.note_reference,
            "candidate_reference": note.candidate_reference,
            "application_reference": note.application_reference,
            "occurred_on": note.occurred_on,
            "occurred_at": note.occurred_at,
            "channel": note.channel,
            "author": note.author,
            "body": note.body,
            "visibility": note.visibility,
            "version": note.version,
            "supersedes_note_reference": note.supersedes_note_reference,
            "superseded_by": note.superseded_by,
            "note_state": note.note_state,
            "void_reason": note.void_reason,
            "recorded_at": note.recorded_at,
        }

    def _decision_view(self, decision: ScreeningDecision) -> dict:
        return {
            "screening_reference": decision.screening_reference,
            "application_reference": decision.application_reference,
            "candidate_reference": decision.candidate_reference,
            "requisition_reference": decision.requisition_reference,
            "decision_version": decision.decision_version,
            "decision_code": decision.decision_code,
            "requisition_version_screened": decision.requisition_version_screened,
            "preference_version_screened": decision.preference_version_screened,
            "resume_version_reviewed": decision.resume_version_reviewed,
            "assessments": [item.model_dump() for item in decision.assessments],
            "stated_pay_minimum_hourly": decision.stated_pay_minimum_hourly,
            "shift_match": decision.shift_match,
            "pay_match": decision.pay_match,
            "screening_note": decision.screening_note,
            "decided_at": decision.decided_at,
            "decided_by": decision.decided_by,
            "supersedes_decision_reference": decision.supersedes_decision_reference,
            "superseded_by": decision.superseded_by,
            "supersede_reason_code": decision.supersede_reason_code,
            "currency_basis": decision.currency_basis,
            "is_current": self._decision_is_current(decision),
        }

    def _shortlist_view(self, handoff: ShortlistHandoff) -> dict:
        included = []
        for reference in handoff.included_note_references:
            note = self.config.conversation_notes.get(reference)
            if note is None:
                continue
            included.append(
                {
                    "note_reference": note.note_reference,
                    "occurred_on": note.occurred_on,
                    "channel": note.channel,
                    "body": note.body,
                }
            )
        return {
            "shortlist_reference": handoff.shortlist_reference,
            "application_reference": handoff.application_reference,
            "requisition_reference": handoff.requisition_reference,
            "requisition_version": handoff.requisition_version,
            "candidate_reference": handoff.candidate_reference,
            "candidate_name": handoff.candidate_name,
            "candidate_contact": {
                "method": handoff.candidate_contact_method,
                "value": handoff.candidate_contact_value,
            },
            "included_notes": included,
            "panel_note": handoff.panel_note,
            "status": handoff.status,
            "issued_at": handoff.issued_at,
            "released_at": handoff.released_at,
            "withdrawn_at": handoff.withdrawn_at,
            "withdrawal_reason_code": handoff.withdrawal_reason_code,
            "withdrawal_note": handoff.withdrawal_note,
            "needs_review": handoff.needs_review,
            "superseded_by": handoff.superseded_by,
        }

    def _case_view(self, case: ApplicationCase) -> dict:
        decision = self._current_decision(case)
        latest_req = self._latest_requisition_version(case.requisition_reference)
        latest_pref = self._latest_preference_version(case.candidate_reference)
        candidate = self.config.candidates.get(case.candidate_reference)
        return {
            "application_reference": case.application_reference,
            "candidate_reference": case.candidate_reference,
            "candidate_name": candidate.full_name if candidate else None,
            "opening_reference": case.opening_reference,
            "requisition_reference": case.requisition_reference,
            "requisition_version_cited": case.requisition_version_cited,
            "submitted_resume_version": case.submitted_resume_version,
            "submitted_preference_version": case.submitted_preference_version,
            "submitted_at": case.submitted_at,
            "case_status": case.case_status,
            "decision_references": list(case.decision_references),
            "current_screening_decision_reference": case.current_screening_decision_reference,
            "current_decision_code": decision.decision_code if decision else None,
            "current_decision_is_current": bool(decision) and self._decision_is_current(decision),
            "live_shortlist_reference": case.live_shortlist_reference,
            "latest_requisition_version": latest_req,
            "latest_preference_version": latest_pref,
            "closed_reason_code": case.closed_reason_code,
            "closed_at": case.closed_at,
            "created_at": case.created_at,
            "updated_at": case.updated_at,
        }

    def _pay_match(self, preference: PreferenceSnapshot, requisition: RequisitionSnapshot) -> str:
        if preference.min_hourly_rate is None:
            return "not_stated"
        floor = Decimal(preference.min_hourly_rate)
        if floor > Decimal(requisition.pay_max_hourly):
            return "above_range_max"
        if floor < Decimal(requisition.pay_min_hourly):
            return "below_range_min"
        return "within_range"

    def _shift_match(self, preference: PreferenceSnapshot, requisition: RequisitionSnapshot) -> str:
        if preference.desired_shift is None:
            return "not_stated"
        return "match" if preference.desired_shift == requisition.shift_period else "mismatch"

    def _flag_stale_shortlists(self, candidate_reference: Optional[str] = None,
                               requisition_reference: Optional[str] = None) -> None:
        for case in self.config.cases.values():
            if candidate_reference is not None and case.candidate_reference != candidate_reference:
                continue
            if (
                requisition_reference is not None
                and case.requisition_reference != requisition_reference
            ):
                continue
            decision = self._current_decision(case)
            if decision is None or self._decision_is_current(decision):
                continue
            handoff = self._live_shortlist(case)
            if handoff is not None:
                handoff.needs_review = True

    # ------------------------------------------------------------------
    # intake and discovery
    # ------------------------------------------------------------------
    @tool
    def create_case(
        self,
        application_reference: str,
        candidate_reference: str,
        opening_reference: str,
        requisition_reference: str,
        requisition_version: int,
        submitted_resume_version: int,
        submitted_preference_version: int,
        submitted_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Open the screening case for one OpeningBoard application submission.

        Records the board's application, candidate, opening and cited version
        numbers and emits the public board label 'submitted'. The requisition
        version and the candidate's resume and preference versions must already
        be recorded on this desk, and one case exists per application reference.

        Args:
            application_reference: OpeningBoard application reference, e.g. APP-3107.
            candidate_reference: Board candidate reference, e.g. CAND-5501.
            opening_reference: Board opening reference, e.g. OPN-2210.
            requisition_reference: RequisitionDesk reference, e.g. REQ-26-0142.
            requisition_version: Recorded requisition version to screen against.
            submitted_resume_version: Resume version the candidate submitted.
            submitted_preference_version: Preference version submitted with it.
            submitted_at: ISO-8601 instant the board accepted the submission; it
                may not be later than the desk's current time.

        Returns:
            dict: the new case header with its status, cited versions and the
            emitted status notice; use the application reference downstream.
        """
        try:
            application_reference = _ident(application_reference, "application_reference")
            candidate_reference = _ident(candidate_reference, "candidate_reference")
            opening_reference = _ident(opening_reference, "opening_reference")
            requisition_reference = _ident(requisition_reference, "requisition_reference")
            requisition_version = _int_arg(requisition_version, "requisition_version")
            submitted_resume_version = _int_arg(
                submitted_resume_version, "submitted_resume_version"
            )
            submitted_preference_version = _int_arg(
                submitted_preference_version, "submitted_preference_version"
            )
            submitted_instant = _parse_instant(submitted_at)
            if submitted_instant > self._now_dt():
                raise ValueError(
                    f"submitted_at '{submitted_at}' is later than the desk current time "
                    f"'{self.config.current_time}'"
                )
            if application_reference in self.config.cases:
                raise ValueError(
                    f"application {application_reference} already has an open case; one "
                    "case exists per application reference"
                )
            if candidate_reference not in self.config.candidates:
                raise ValueError(
                    f"candidate {candidate_reference} is not recorded; record the board "
                    "candidate profile first"
                )
            if self._requisition(requisition_reference, requisition_version) is None:
                raise ValueError(
                    f"requisition {requisition_reference} version {requisition_version} is "
                    "not recorded; record that requisition version first"
                )
            if self._resume(candidate_reference, submitted_resume_version) is None:
                raise ValueError(
                    f"resume version {submitted_resume_version} is not recorded for "
                    f"candidate {candidate_reference}"
                )
            if self._preference(candidate_reference, submitted_preference_version) is None:
                raise ValueError(
                    f"preference version {submitted_preference_version} is not recorded for "
                    f"candidate {candidate_reference}"
                )
            case = ApplicationCase(
                application_reference=application_reference,
                candidate_reference=candidate_reference,
                opening_reference=opening_reference,
                requisition_reference=requisition_reference,
                requisition_version_cited=requisition_version,
                submitted_resume_version=submitted_resume_version,
                submitted_preference_version=submitted_preference_version,
                submitted_at=submitted_at,
                case_status="intake",
                created_at=self._now(),
                updated_at=self._now(),
            )
        except ValidationError as exc:
            return self._refuse(exc, "invalid_case")
        except ValueError as exc:
            return self._refuse(exc, "invalid_case")
        self.config.cases[application_reference] = case
        notice = self._emit_notice(application_reference, "submitted", None)
        return {
            "success": True,
            "case": self._case_view(case),
            "status_notice": notice.model_dump(),
        }

    @tool
    def list_cases(
        self,
        requisition_reference: Optional[str] = None,
        case_status: Optional[
            Literal[
                "intake",
                "screening",
                "shortlisted",
                "released_to_panel",
                "declined",
                "closed",
            ]
        ] = None,
        screening_currency: Optional[Literal["current", "stale", "none"]] = None,
        candidate_name: Optional[str] = None,
        submitted_from: Optional[str] = None,
        submitted_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 50,
    ) -> dict:
        """List screening cases with their status and screening currency.

        Filter by requisition reference, case status, screening currency
        (current, stale or none), a case-insensitive part of the candidate name,
        or a submitted-date window. Results are ordered by submitted instant then
        application reference.

        Args:
            requisition_reference: Optional requisition filter, e.g. REQ-26-0142.
            case_status: Optional case status filter.
            screening_currency: Optional filter: current (a current decision
                exists), stale (decisions exist but none is current) or none (no
                decision recorded yet).
            candidate_name: Optional case-insensitive fragment of the candidate name.
            submitted_from: Optional earliest submitted date, YYYY-MM-DD.
            submitted_to: Optional latest submitted date, YYYY-MM-DD.
            page: One-based page number; defaults to 1.
            per_page: Page size between 1 and 200; defaults to 50.

        Returns:
            dict: a page object with cases (application reference, status,
            candidate, cited versions, current decision code and currency),
            total, page, per_page and has_more.
        """
        try:
            page = _int_arg(page, "page")
            per_page = _int_arg(per_page, "per_page")
            if per_page > 200:
                raise ValueError("per_page must be at most 200")
            start = None
            end = None
            if submitted_from is not None:
                start = date.fromisoformat(_check_date_text(submitted_from))
            if submitted_to is not None:
                end = date.fromisoformat(_check_date_text(submitted_to))
            if start is not None and end is not None and start > end:
                raise ValueError("submitted_from must not be later than submitted_to")
            if case_status is not None and case_status not in (
                "intake",
                "screening",
                "shortlisted",
                "released_to_panel",
                "declined",
                "closed",
            ):
                raise ValueError("unknown case_status '" + str(case_status) + "'")
            if screening_currency is not None and screening_currency not in (
                "current",
                "stale",
                "none",
            ):
                raise ValueError("unknown screening_currency '" + str(screening_currency) + "'")
        except ValueError as exc:
            return self._refuse(exc, "invalid_filter")
        rows = []
        for case in self.config.cases.values():
            if requisition_reference is not None and case.requisition_reference != requisition_reference:
                continue
            if case_status is not None and case.case_status != case_status:
                continue
            if candidate_name is not None:
                candidate = self.config.candidates.get(case.candidate_reference)
                name = candidate.full_name if candidate else ""
                if candidate_name.lower() not in name.lower():
                    continue
            submitted_day = self._local_date(case.submitted_at)
            if start is not None and submitted_day < start:
                continue
            if end is not None and submitted_day > end:
                continue
            decision = self._current_decision(case)
            if decision is None:
                currency = "none"
            elif self._decision_is_current(decision):
                currency = "current"
            else:
                currency = "stale"
            if screening_currency is not None and currency != screening_currency:
                continue
            view = self._case_view(case)
            view["screening_currency"] = currency
            rows.append(view)
        rows.sort(key=lambda item: (item["submitted_at"], item["application_reference"]))
        total = len(rows)
        offset = (page - 1) * per_page
        window = rows[offset:offset + per_page]
        return {
            "success": True,
            "cases": window,
            "total": total,
            "page": page,
            "per_page": per_page,
            "has_more": offset + per_page < total,
        }

    @tool
    def get_case(self, application_reference: str) -> dict:
        """Read one application case in full, including every version and notice.

        Returns the header with cited versions and status, every screening
        decision version (current and superseded) with its assessments and copied
        pay minimum, every conversation note for the case, every shortlist with
        its release and withdrawal record, and every emitted status notice.

        Args:
            application_reference: Application reference, e.g. APP-3107.

        Returns:
            dict: the case with decisions, notes, shortlists and status_notices
            lists; latest versions and screening_currency say whether re-screening
            is needed before shortlisting.
        """
        case = self.config.cases.get(application_reference)
        if case is None:
            return self._err(
                "unknown_application",
                f"no case exists for application '{application_reference}' on this desk",
            )
        view = self._case_view(case)
        decision = self._current_decision(case)
        if decision is None:
            view["screening_currency"] = "none"
        elif self._decision_is_current(decision):
            view["screening_currency"] = "current"
        else:
            view["screening_currency"] = "stale"
        decisions = [
            self._decision_view(item)
            for item in self.config.screening_decisions.values()
            if item.application_reference == application_reference
        ]
        decisions.sort(key=lambda item: item["decision_version"])
        notes = [
            self._note_view(item)
            for item in self.config.conversation_notes.values()
            if item.application_reference == application_reference
            or (
                item.application_reference is None
                and item.candidate_reference == case.candidate_reference
            )
        ]
        notes.sort(key=lambda item: (item["occurred_on"], item["note_reference"]))
        shortlists = [
            self._shortlist_view(item)
            for item in self.config.shortlists.values()
            if item.application_reference == application_reference
        ]
        shortlists.sort(key=lambda item: (item["issued_at"], item["shortlist_reference"]))
        notices = [
            item.model_dump()
            for item in self.config.status_notices.values()
            if item.application_reference == application_reference
        ]
        view["decisions"] = decisions
        view["notes"] = notes
        view["shortlists"] = shortlists
        view["status_notices"] = notices
        requisition = self._requisition(case.requisition_reference, None)
        view["requisition_terms"] = requisition.model_dump() if requisition else None
        candidate = self.config.candidates.get(case.candidate_reference)
        view["candidate_contact"] = (
            {"name": candidate.full_name, "email": candidate.email, "phone": candidate.phone}
            if candidate
            else None
        )
        return {"success": True, "case": view}

    @tool
    def list_conversation_notes(
        self,
        candidate_reference: Optional[str] = None,
        application_reference: Optional[str] = None,
        include_void: bool = True,
    ) -> dict:
        """List dated conversation notes by candidate or by application case.

        Notes filed before any case existed are readable by candidate reference,
        which is how the 2026-07-15 evening-availability call is found.

        Args:
            candidate_reference: Optional candidate reference filter.
            application_reference: Optional application reference filter.
            include_void: Include voided and superseded note versions; defaults
                to True.

        Returns:
            dict: notes ordered by occurred date then reference, each with its
            channel, body, visibility, version and state.
        """
        if candidate_reference is None and application_reference is None:
            return self._err(
                "missing_filter",
                "pass candidate_reference or application_reference to list notes",
            )
        if application_reference is not None and application_reference not in self.config.cases:
            return self._err(
                "unknown_application",
                f"no case exists for application '{application_reference}' on this desk",
            )
        if candidate_reference is not None and candidate_reference not in self.config.candidates:
            return self._err(
                "unknown_candidate",
                f"candidate '{candidate_reference}' is not recorded on this desk",
            )
        rows = []
        for note in self.config.conversation_notes.values():
            if candidate_reference is not None and note.candidate_reference != candidate_reference:
                continue
            if application_reference is not None and note.application_reference != application_reference:
                continue
            if not include_void and note.note_state == "void":
                continue
            rows.append(self._note_view(note))
        rows.sort(key=lambda item: (item["occurred_on"], item["note_reference"]))
        return {
            "success": True,
            "notes": rows,
            "total": len(rows),
            "candidate_reference": candidate_reference,
            "application_reference": application_reference,
        }

    @tool
    def get_candidate_materials(self, candidate_reference: str) -> dict:
        """Read the board's candidate profile with every resume and preference version.

        Use this to choose the versions to screen: the latest resume and
        preference versions are reported alongside the full version history.

        Args:
            candidate_reference: Board candidate reference, e.g. CAND-5501.

        Returns:
            dict: candidate profile, latest_resume_version,
            latest_preference_version, and resumes and preferences lists ordered
            by version.
        """
        candidate = self.config.candidates.get(candidate_reference)
        if candidate is None:
            return self._err(
                "unknown_candidate",
                f"candidate '{candidate_reference}' is not recorded on this desk",
            )
        resumes = [
            {
                "resume_reference": item.resume_reference,
                "version": item.version,
                "content": item.content.model_dump(),
                "created_at": item.created_at,
                "change_reason": item.change_reason,
            }
            for item in self.config.resumes.values()
            if item.candidate_reference == candidate_reference
        ]
        resumes.sort(key=lambda item: item["version"])
        preferences = [
            {
                "preference_reference": item.preference_reference,
                "version": item.version,
                "desired_shift": item.desired_shift,
                "max_commute_minutes": item.max_commute_minutes,
                "min_hourly_rate": item.min_hourly_rate,
                "contact_method": item.contact_method,
                "created_at": item.created_at,
                "change_reason": item.change_reason,
            }
            for item in self.config.preferences.values()
            if item.candidate_reference == candidate_reference
        ]
        preferences.sort(key=lambda item: item["version"])
        return {
            "success": True,
            "candidate": candidate.model_dump(),
            "latest_resume_version": self._latest_resume_version(candidate_reference),
            "latest_preference_version": self._latest_preference_version(candidate_reference),
            "resumes": resumes,
            "preferences": preferences,
        }

    # ------------------------------------------------------------------
    # screening
    # ------------------------------------------------------------------
    def _build_assessments(self, raw: Optional[List[Dict[str, str]]]) -> List[RequirementAssessment]:
        """Validate and build the per-requirement assessment list (helper)."""
        if raw is None:
            return []
        if not isinstance(raw, list):
            raise ValueError("assessments must be a list of assessment objects")
        built: List[RequirementAssessment] = []
        seen: List[str] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                raise ValueError(f"assessments[{index}] must be an object")
            for key in (
                "requirement_code",
                "required_value",
                "assessed_value",
                "assessment",
                "evidence_source",
                "evidence_reference",
            ):
                if key not in item:
                    raise ValueError(f"assessments[{index}].{key} is required")
                if not isinstance(item[key], str):
                    raise ValueError(f"assessments[{index}].{key} must be a string")
            note = item.get("note", "")
            if note is None:
                note = ""
            if not isinstance(note, str):
                raise ValueError(f"assessments[{index}].note must be a string")
            entry = RequirementAssessment(
                requirement_code=item["requirement_code"],
                required_value=item["required_value"],
                assessed_value=item["assessed_value"],
                assessment=item["assessment"],
                evidence_source=item["evidence_source"],
                evidence_reference=item["evidence_reference"],
                note=note,
            )
            if entry.requirement_code in seen:
                raise ValueError(
                    f"assessments[{index}].requirement_code '{entry.requirement_code}' "
                    "is assessed twice"
                )
            seen.append(entry.requirement_code)
            built.append(entry)
        return built

    def _new_decision(
        self,
        case: ApplicationCase,
        decision_code: str,
        requisition_version_screened: int,
        preference_version_screened: int,
        resume_version_reviewed: int,
        assessments: List[RequirementAssessment],
        screening_note: str,
    ) -> ScreeningDecision:
        """Build a screening decision record for the case (helper)."""
        requisition = self._requisition(case.requisition_reference, requisition_version_screened)
        preference = self._preference(case.candidate_reference, preference_version_screened)
        if requisition is None:
            raise ValueError(
                f"requisition {case.requisition_reference} version "
                f"{requisition_version_screened} is not recorded on this desk"
            )
        if preference is None:
            raise ValueError(
                f"preference version {preference_version_screened} is not recorded for "
                f"candidate {case.candidate_reference}"
            )
        if self._resume(case.candidate_reference, resume_version_reviewed) is None:
            raise ValueError(
                f"resume version {resume_version_reviewed} is not recorded for candidate "
                f"{case.candidate_reference}"
            )
        number, reference = self._peek_ref(
            "SCREENING", "screening_seq", self.config.screening_decisions
        )
        versions = [
            item.decision_version
            for item in self.config.screening_decisions.values()
            if item.application_reference == case.application_reference
        ]
        decision = ScreeningDecision(
            screening_reference=reference,
            application_reference=case.application_reference,
            candidate_reference=case.candidate_reference,
            requisition_reference=case.requisition_reference,
            decision_version=(max(versions) if versions else 0) + 1,
            decision_code=decision_code,
            requisition_version_screened=requisition_version_screened,
            preference_version_screened=preference_version_screened,
            resume_version_reviewed=resume_version_reviewed,
            assessments=assessments,
            stated_pay_minimum_hourly=preference.min_hourly_rate,
            shift_match=self._shift_match(preference, requisition),
            pay_match=self._pay_match(preference, requisition),
            screening_note=screening_note,
            decided_at=self._now(),
            supersedes_decision_reference=None,
        )
        return decision

    @tool
    def record_screening_decision(
        self,
        application_reference: str,
        decision_code: Literal["meets_requirements", "partially_meets", "does_not_meet"],
        requisition_version_screened: int,
        preference_version_screened: int,
        resume_version_reviewed: int,
        assessments: Optional[List[Dict[str, str]]] = None,
        screening_note: Optional[str] = None,
    ) -> dict:
        """Record the first screening decision for an application case.

        The cited requisition, resume and preference versions must be recorded on
        this desk. The candidate's stated pay minimum is copied from the cited
        preference version and the shift and pay matches are derived, never
        guessed. A case with a current decision must be re-screened with
        supersede_screening_decision instead; declined and closed cases refuse.

        Args:
            application_reference: Case application reference, e.g. APP-3107.
            decision_code: meets_requirements, partially_meets or does_not_meet.
            requisition_version_screened: Requisition version compared.
            preference_version_screened: Candidate preference version compared.
            resume_version_reviewed: Resume version reviewed.
            assessments: Optional per-requirement objects with requirement_code,
                required_value, assessed_value, assessment (met, not_met or
                unverified), evidence_source and evidence_reference.
            screening_note: Optional recruiter note; private to this desk.

        Returns:
            dict: the decision with its screening reference, version, assessments,
            copied pay minimum and derived matches, plus the case and the first
            'screening' status notice when one was emitted.
        """
        case = self.config.cases.get(application_reference)
        if case is None:
            return self._err(
                "unknown_application",
                f"no case exists for application '{application_reference}' on this desk",
            )
        if case.case_status in ("declined", "closed"):
            return self._err(
                "case_not_open",
                f"case {application_reference} is {case.case_status}; a closed or declined "
                "case accepts no new screening decision",
            )
        if case.current_screening_decision_reference:
            return self._err(
                "decision_exists",
                f"case {application_reference} already has a current decision "
                f"{case.current_screening_decision_reference}; call "
                "supersede_screening_decision to append a re-screening",
            )
        try:
            requisition_version_screened = _int_arg(
                requisition_version_screened, "requisition_version_screened"
            )
            preference_version_screened = _int_arg(
                preference_version_screened, "preference_version_screened"
            )
            resume_version_reviewed = _int_arg(resume_version_reviewed, "resume_version_reviewed")
            entries = self._build_assessments(assessments)
            decision = self._new_decision(
                case,
                decision_code,
                requisition_version_screened,
                preference_version_screened,
                resume_version_reviewed,
                entries,
                screening_note or "",
            )
        except ValidationError as exc:
            return self._refuse(exc, "invalid_screening_decision")
        except ValueError as exc:
            return self._refuse(exc, "invalid_screening_decision")
        first_decision = not case.decision_references
        self._commit_seq("screening_seq", int(decision.screening_reference.split("-")[-1]))
        self.config.screening_decisions[decision.screening_reference] = decision
        case.decision_references.append(decision.screening_reference)
        case.current_screening_decision_reference = decision.screening_reference
        case.case_status = "screening"
        case.updated_at = self._now()
        notice = None
        if first_decision:
            notice = self._emit_notice(case.application_reference, "screening", None)
        return {
            "success": True,
            "decision": self._decision_view(decision),
            "case": self._case_view(case),
            "status_notice": notice.model_dump() if notice else None,
        }

    @tool
    def supersede_screening_decision(
        self,
        application_reference: str,
        supersede_reason_code: Literal[
            "preference_changed",
            "requisition_changed",
            "screening_corrected",
            "recorded_version_corrected",
            "outcome_corrected",
        ],
        decision_code: Literal["meets_requirements", "partially_meets", "does_not_meet"],
        requisition_version_screened: int,
        preference_version_screened: int,
        resume_version_reviewed: int,
        assessments: Optional[List[Dict[str, str]]] = None,
        screening_note: Optional[str] = None,
    ) -> dict:
        """Append a re-screening decision and retire the current one.

        The prior version keeps its assessments, copied pay minimum and decision
        code readable, gains superseded_by and the reason code, and the new
        version becomes current. Use this after a preference or requisition
        version change, or to correct a wrong outcome or wrongly cited version.
        Declined and closed cases refuse.

        Args:
            application_reference: Case application reference.
            supersede_reason_code: preference_changed, requisition_changed,
                screening_corrected, recorded_version_corrected or
                outcome_corrected.
            decision_code: New outcome: meets_requirements, partially_meets or
                does_not_meet.
            requisition_version_screened: Requisition version compared now.
            preference_version_screened: Preference version compared now.
            resume_version_reviewed: Resume version reviewed now.
            assessments: Optional per-requirement objects as in
                record_screening_decision.
            screening_note: Optional recruiter note explaining the change.

        Returns:
            dict: the new current decision, the superseded prior decision and the
            case; a live shortlist is flagged needs_review until re-issued, and an
            unknown reason code is refused unchanged.
        """
        case = self.config.cases.get(application_reference)
        if case is None:
            return self._err(
                "unknown_application",
                f"no case exists for application '{application_reference}' on this desk",
            )
        if case.case_status in ("declined", "closed"):
            return self._err(
                "case_not_open",
                f"case {application_reference} is {case.case_status}; a closed or declined "
                "case accepts no new screening decision",
            )
        prior = self._current_decision(case)
        if prior is None:
            return self._err(
                "no_decision",
                f"case {application_reference} has no current decision; record one with "
                "record_screening_decision first",
            )
        if supersede_reason_code not in (
            "preference_changed",
            "requisition_changed",
            "screening_corrected",
            "recorded_version_corrected",
            "outcome_corrected",
        ):
            return self._err(
                "unknown_supersede_reason_code",
                "supersede_reason_code must be preference_changed, requisition_changed, "
                "screening_corrected, recorded_version_corrected or outcome_corrected",
            )
        try:
            requisition_version_screened = _int_arg(
                requisition_version_screened, "requisition_version_screened"
            )
            preference_version_screened = _int_arg(
                preference_version_screened, "preference_version_screened"
            )
            resume_version_reviewed = _int_arg(resume_version_reviewed, "resume_version_reviewed")
            entries = self._build_assessments(assessments)
            decision = self._new_decision(
                case,
                decision_code,
                requisition_version_screened,
                preference_version_screened,
                resume_version_reviewed,
                entries,
                screening_note or "",
            )
            decision.supersedes_decision_reference = prior.screening_reference
        except ValidationError as exc:
            return self._refuse(exc, "invalid_screening_decision")
        except ValueError as exc:
            return self._refuse(exc, "invalid_screening_decision")
        self._commit_seq("screening_seq", int(decision.screening_reference.split("-")[-1]))
        self.config.screening_decisions[decision.screening_reference] = decision
        prior.superseded_by = decision.screening_reference
        prior.supersede_reason_code = supersede_reason_code
        case.decision_references.append(decision.screening_reference)
        case.current_screening_decision_reference = decision.screening_reference
        handoff = self._live_shortlist(case)
        if handoff is not None:
            handoff.needs_review = handoff.screening_reference != decision.screening_reference
        else:
            case.case_status = "screening"
        case.updated_at = self._now()
        return {
            "success": True,
            "decision": self._decision_view(decision),
            "superseded_decision": self._decision_view(prior),
            "case": self._case_view(case),
        }

    @tool
    def correct_case_header(
        self,
        application_reference: str,
        correction_reason: str,
        candidate_reference: Optional[str] = None,
        corrected_application_reference: Optional[str] = None,
        submitted_resume_version: Optional[int] = None,
        submitted_preference_version: Optional[int] = None,
        submitted_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
    ) -> dict:
        """Repair a mis-keyed case header from the board's values.

        Only the case header is repaired: candidate, application reference and
        the cited submitted versions or instant. A decision that relied on the
        corrected values is retired with superseded_by CASE_HEADER_CORRECTION and
        the case must be screened again before shortlisting. Refused while a
        shortlist is issued or released, and never deletes the case.

        Args:
            application_reference: Current case application reference.
            correction_reason: Required explanation of the mis-keyed value.
            candidate_reference: Optional corrected board candidate reference.
            corrected_application_reference: Optional corrected board
                application reference; must not already be another case.
            submitted_resume_version: Optional corrected resume version.
            submitted_preference_version: Optional corrected preference version.
            submitted_at: Optional corrected ISO-8601 submission instant, not
                later than the desk's current time.

        Returns:
            dict: the corrected case header and the retired decision references;
            record or supersede a screening decision before shortlisting.
        """
        case = self.config.cases.get(application_reference)
        if case is None:
            return self._err(
                "unknown_application",
                f"no case exists for application '{application_reference}' on this desk",
            )
        if not isinstance(correction_reason, str) or correction_reason.strip() == "":
            return self._err("missing_correction_reason", "correction_reason must be given")
        handoff = self._live_shortlist(case)
        if handoff is not None:
            return self._err(
                "shortlist_live",
                f"case {application_reference} has a live shortlist "
                f"{handoff.shortlist_reference}; withdraw it before correcting the header",
            )
        if all(
            value is None
            for value in (
                candidate_reference,
                corrected_application_reference,
                submitted_resume_version,
                submitted_preference_version,
                submitted_at,
            )
        ):
            return self._err(
                "no_correction",
                "pass at least one corrected header value to correct_case_header",
            )
        new_candidate = case.candidate_reference
        new_application = case.application_reference
        new_resume = case.submitted_resume_version
        new_preference = case.submitted_preference_version
        new_submitted_at = case.submitted_at
        try:
            if candidate_reference is not None:
                new_candidate = _ident(candidate_reference, "candidate_reference")
                if new_candidate not in self.config.candidates:
                    raise ValueError(
                        f"candidate {new_candidate} is not recorded on this desk"
                    )
            if corrected_application_reference is not None:
                new_application = _ident(
                    corrected_application_reference, "corrected_application_reference"
                )
                if new_application != case.application_reference:
                    if new_application in self.config.cases:
                        raise ValueError(
                            f"application {new_application} already has a case; the "
                            "application reference must be unique on this desk"
                        )
            if submitted_resume_version is not None:
                new_resume = _int_arg(submitted_resume_version, "submitted_resume_version")
            if submitted_preference_version is not None:
                new_preference = _int_arg(
                    submitted_preference_version, "submitted_preference_version"
                )
            if submitted_at is not None:
                if _parse_instant(submitted_at) > self._now_dt():
                    raise ValueError(
                        f"submitted_at '{submitted_at}' is later than the desk current time "
                        f"'{self.config.current_time}'"
                    )
                new_submitted_at = submitted_at
            if self._resume(new_candidate, new_resume) is None:
                raise ValueError(
                    f"resume version {new_resume} is not recorded for candidate {new_candidate}"
                )
            if self._preference(new_candidate, new_preference) is None:
                raise ValueError(
                    f"preference version {new_preference} is not recorded for candidate "
                    f"{new_candidate}"
                )
        except ValueError as exc:
            return self._refuse(exc, "invalid_case_header")
        relied_values_changed = (
            new_candidate != case.candidate_reference
            or new_resume != case.submitted_resume_version
            or new_preference != case.submitted_preference_version
            or new_submitted_at != case.submitted_at
        )
        retired: List[str] = []
        decision = self._current_decision(case)
        if relied_values_changed and decision is not None:
            decision.superseded_by = "CASE_HEADER_CORRECTION"
            decision.supersede_reason_code = "recorded_version_corrected"
            retired.append(decision.screening_reference)
            case.current_screening_decision_reference = None
            if case.case_status in ("screening", "shortlisted", "released_to_panel"):
                case.case_status = "screening"
        old_application = case.application_reference
        case.candidate_reference = new_candidate
        case.application_reference = new_application
        case.submitted_resume_version = new_resume
        case.submitted_preference_version = new_preference
        case.submitted_at = new_submitted_at
        case.updated_at = self._now()
        if new_application != old_application:
            del self.config.cases[old_application]
            self.config.cases[new_application] = case
            for record in self.config.screening_decisions.values():
                if record.application_reference == old_application:
                    record.application_reference = new_application
            for note in self.config.conversation_notes.values():
                if note.application_reference == old_application:
                    note.application_reference = new_application
            for item in self.config.shortlists.values():
                if item.application_reference == old_application:
                    item.application_reference = new_application
            for notice in self.config.status_notices.values():
                if notice.application_reference == old_application:
                    notice.application_reference = new_application
        return {
            "success": True,
            "case": self._case_view(case),
            "retired_decision_references": retired,
        }
    # ------------------------------------------------------------------
    # notes
    # ------------------------------------------------------------------
    @tool
    def add_conversation_note(
        self,
        candidate_reference: str,
        occurred_on: str,
        channel: Literal["phone_call", "video_call", "email", "text_message", "in_person"],
        body: str,
        application_reference: Optional[str] = None,
        occurred_at: Optional[
            Annotated[str, Field(json_schema_extra={"format": "date-time"})]
        ] = None,
        visibility: Literal["recruiter_private", "shareable_with_panel"] = "recruiter_private",
    ) -> dict:
        """File a dated conversation note for a candidate or an application case.

        Notes may be filed before any case exists (the 2026-07-15 evening
        availability call) by citing only the candidate. Only notes marked
        shareable_with_panel can ever reach the employer panel. A note dated or
        timed after the desk's current instant is refused, and a closed or
        declined case accepts no new note.

        Args:
            candidate_reference: Recorded board candidate reference.
            occurred_on: Conversation date as YYYY-MM-DD, not after today.
            channel: phone_call, video_call, email, text_message or in_person.
            body: What was discussed; must not be empty.
            application_reference: Optional case the note belongs to; it must be
                that candidate's case.
            occurred_at: Optional ISO-8601 instant; it may not be later than the
                desk's current time and must fall on occurred_on locally.
            visibility: recruiter_private (default) or shareable_with_panel.

        Returns:
            dict: the filed note with its note_reference, version and state; cite
            its reference when shortlisting if it is shareable.
        """
        try:
            candidate_reference = _ident(candidate_reference, "candidate_reference")
            occurred_on = _check_date_text(occurred_on)
            if not isinstance(body, str):
                raise ValueError("body must be a string")
            if body == "":
                raise ValueError("body must not be empty")
            if candidate_reference not in self.config.candidates:
                raise ValueError(
                    f"candidate {candidate_reference} is not recorded; a note needs a "
                    "recorded candidate account"
                )
            if application_reference is not None:
                case = self.config.cases.get(application_reference)
                if case is None:
                    raise ValueError(
                        f"no case exists for application '{application_reference}' on this desk"
                    )
                if case.candidate_reference != candidate_reference:
                    raise ValueError(
                        f"application {application_reference} belongs to candidate "
                        f"{case.candidate_reference}, not {candidate_reference}"
                    )
                if case.case_status in ("declined", "closed"):
                    raise ValueError(
                        f"case {application_reference} is {case.case_status}; a closed or "
                        "declined case accepts no new note"
                    )
            note_day = date.fromisoformat(occurred_on)
            if note_day > self._local_date(self._now()):
                raise ValueError(
                    f"occurred_on '{occurred_on}' is after the current local date "
                    f"{self._local_date(self._now()).isoformat()}"
                )
            if occurred_at is not None:
                moment = _parse_instant(occurred_at)
                if moment > self._now_dt():
                    raise ValueError(
                        f"occurred_at '{occurred_at}' is later than the desk current time "
                        f"'{self.config.current_time}'"
                    )
                local_day = (moment + timedelta(hours=self.config.local_utc_offset_hours)).date()
                if local_day != note_day:
                    raise ValueError(
                        f"occurred_at '{occurred_at}' falls on local date "
                        f"{local_day.isoformat()}, not occurred_on '{occurred_on}'"
                    )
            number, reference = self._peek_ref(
                "NOTE", "note_seq", self.config.conversation_notes
            )
            note = ConversationNote(
                note_reference=reference,
                candidate_reference=candidate_reference,
                application_reference=application_reference,
                occurred_on=occurred_on,
                occurred_at=occurred_at,
                channel=channel,
                body=body,
                visibility=visibility,
                version=1,
                recorded_at=self._now(),
            )
        except ValidationError as exc:
            return self._refuse(exc, "invalid_note")
        except ValueError as exc:
            return self._refuse(exc, "invalid_note")
        self._commit_seq("note_seq", number)
        self.config.conversation_notes[note.note_reference] = note
        return {"success": True, "note": self._note_view(note)}

    @tool
    def correct_conversation_note(
        self,
        note_reference: str,
        correction_reason: str,
        body: Optional[str] = None,
        occurred_on: Optional[str] = None,
        channel: Optional[
            Literal["phone_call", "video_call", "email", "text_message", "in_person"]
        ] = None,
        visibility: Optional[Literal["recruiter_private", "shareable_with_panel"]] = None,
        void: bool = False,
        void_reason: Optional[str] = None,
    ) -> dict:
        """Amend or void a conversation note without deleting the original.

        An amendment files a new note version that supersedes the original, which
        stays readable; a void marks the note void with its reason, for a note
        filed against the wrong candidate. This remains available after the case
        is declined or closed. A voided or superseded note cannot be changed again.

        Args:
            note_reference: Note to correct, e.g. NOTE-1.
            correction_reason: Required explanation of the correction.
            body: Optional replacement body.
            occurred_on: Optional corrected date, YYYY-MM-DD, not after today.
            channel: Optional corrected channel.
            visibility: Optional corrected visibility.
            void: True to void the note instead of filing a new version.
            void_reason: Required when void is True.

        Returns:
            dict: the superseding note version, or the voided note, plus the
            retired original so the history stays observable.
        """
        note = self.config.conversation_notes.get(note_reference)
        if note is None:
            return self._err(
                "unknown_note", f"no conversation note '{note_reference}' exists on this desk"
            )
        if not isinstance(correction_reason, str) or correction_reason.strip() == "":
            return self._err("missing_correction_reason", "correction_reason must be given")
        if note.note_state == "void":
            return self._err(
                "note_void", f"note {note_reference} is already void and cannot be corrected"
            )
        if note.superseded_by:
            return self._err(
                "note_superseded",
                f"note {note_reference} was superseded by {note.superseded_by}; correct that "
                "version instead",
            )
        if void:
            if not isinstance(void_reason, str) or void_reason.strip() == "":
                return self._err("missing_void_reason", "void_reason must be given when void is True")
            note.note_state = "void"
            note.void_reason = void_reason
            return {"success": True, "note": self._note_view(note), "retired_note": None}
        if body is None and occurred_on is None and channel is None and visibility is None:
            return self._err(
                "no_correction",
                "pass body, occurred_on, channel or visibility, or set void to True",
            )
        new_body = note.body if body is None else body
        new_occurred_on = note.occurred_on if occurred_on is None else occurred_on
        new_channel = note.channel if channel is None else channel
        new_visibility = note.visibility if visibility is None else visibility
        try:
            new_occurred_on = _check_date_text(new_occurred_on)
            if not isinstance(new_body, str) or new_body == "":
                raise ValueError("body must be a non-empty string")
            note_day = date.fromisoformat(new_occurred_on)
            if note_day > self._local_date(self._now()):
                raise ValueError(
                    f"occurred_on '{new_occurred_on}' is after the current local date "
                    f"{self._local_date(self._now()).isoformat()}"
                )
            occurred_at = note.occurred_at
            if occurred_at is not None:
                moment = _parse_instant(occurred_at)
                local_day = (moment + timedelta(hours=self.config.local_utc_offset_hours)).date()
                if local_day != note_day:
                    occurred_at = None
            number, reference = self._peek_ref(
                "NOTE", "note_seq", self.config.conversation_notes
            )
            replacement = ConversationNote(
                note_reference=reference,
                candidate_reference=note.candidate_reference,
                application_reference=note.application_reference,
                occurred_on=new_occurred_on,
                occurred_at=occurred_at,
                channel=new_channel,
                body=new_body,
                visibility=new_visibility,
                version=note.version + 1,
                supersedes_note_reference=note.note_reference,
                recorded_at=self._now(),
            )
        except ValidationError as exc:
            return self._refuse(exc, "invalid_note")
        except ValueError as exc:
            return self._refuse(exc, "invalid_note")
        self._commit_seq("note_seq", number)
        self.config.conversation_notes[replacement.note_reference] = replacement
        note.superseded_by = replacement.note_reference
        return {
            "success": True,
            "note": self._note_view(replacement),
            "retired_note": self._note_view(note),
        }

    # ------------------------------------------------------------------
    # selection and handoff
    # ------------------------------------------------------------------
    def _shareable_notes(self, case: ApplicationCase, requested: Optional[List[str]]) -> List[str]:
        """Resolve the panel-visible note references for a shortlist (helper)."""
        if requested is None:
            references = [
                note.note_reference
                for note in self.config.conversation_notes.values()
                if note.candidate_reference == case.candidate_reference
                and note.application_reference in (None, case.application_reference)
                and note.note_state == "filed"
                and note.superseded_by is None
                and note.visibility == "shareable_with_panel"
            ]
            references.sort()
            return references
        if not isinstance(requested, list):
            raise ValueError("included_note_references must be a list of note references")
        resolved: List[str] = []
        for index, reference in enumerate(requested):
            if not isinstance(reference, str):
                raise ValueError(f"included_note_references[{index}] must be a string")
            note = self.config.conversation_notes.get(reference)
            if note is None:
                raise ValueError(f"no conversation note '{reference}' exists on this desk")
            if note.candidate_reference != case.candidate_reference:
                raise ValueError(
                    f"note {reference} belongs to candidate {note.candidate_reference}, not "
                    f"{case.candidate_reference}"
                )
            if note.visibility != "shareable_with_panel":
                raise ValueError(
                    f"note {reference} is recruiter_private; only shareable_with_panel notes "
                    "may go to the panel"
                )
            if note.note_state != "filed" or note.superseded_by is not None:
                raise ValueError(f"note {reference} is void or superseded; cite its current version")
            if reference not in resolved:
                resolved.append(reference)
        return resolved

    @tool
    def shortlist_application(
        self,
        application_reference: str,
        panel_note: Optional[str] = None,
        included_note_references: Optional[List[str]] = None,
    ) -> dict:
        """Issue the case's shortlist from a current meets_requirements decision.

        Refused without a current, non-stale meets_requirements decision, while a
        shortlist is already issued or released for the case, and on a declined or
        closed case. Only shareable_with_panel notes and the panel note are
        attached; the candidate contact value follows the cited preference
        version's contact method. The shortlist is issued, not yet released.

        Args:
            application_reference: Case application reference, e.g. APP-3107.
            panel_note: Optional note for the employer panel.
            included_note_references: Optional explicit shareable note
                references; defaults to every filed shareable note for the case.

        Returns:
            dict: the issued shortlist payload with its shortlist reference,
            contact value and attached notes; pass it to release_shortlist.
        """
        case = self.config.cases.get(application_reference)
        if case is None:
            return self._err(
                "unknown_application",
                f"no case exists for application '{application_reference}' on this desk",
            )
        if case.case_status in ("declined", "closed"):
            return self._err(
                "case_not_open",
                f"case {application_reference} is {case.case_status}; no shortlist may be issued",
            )
        existing = self._live_shortlist(case)
        if existing is not None:
            return self._err(
                "shortlist_exists",
                f"case {application_reference} already has a live shortlist "
                f"{existing.shortlist_reference}; withdraw it before issuing another",
            )
        decision = self._current_decision(case)
        if decision is None:
            return self._err(
                "no_decision",
                f"case {application_reference} has no current screening decision; record one "
                "before shortlisting",
            )
        if not self._decision_is_current(decision):
            return self._err(
                "screening_stale",
                f"decision {decision.screening_reference} cites requisition version "
                f"{decision.requisition_version_screened} and preference version "
                f"{decision.preference_version_screened}, which are no longer the latest; "
                "call supersede_screening_decision first",
            )
        if decision.decision_code != "meets_requirements":
            return self._err(
                "decision_not_eligible",
                f"current decision {decision.screening_reference} is "
                f"{decision.decision_code}; only meets_requirements may be shortlisted",
            )
        candidate = self.config.candidates.get(case.candidate_reference)
        if candidate is None:
            return self._err(
                "unknown_candidate",
                f"candidate {case.candidate_reference} is not recorded on this desk",
            )
        preference = self._preference(
            case.candidate_reference, decision.preference_version_screened
        )
        if preference is None:
            return self._err(
                "unknown_preference",
                f"preference version {decision.preference_version_screened} is not recorded for "
                f"candidate {case.candidate_reference}",
            )
        if panel_note is not None and not isinstance(panel_note, str):
            return self._err("invalid_panel_note", "panel_note must be a string when given")
        try:
            note_references = self._shareable_notes(case, included_note_references)
        except ValueError as exc:
            return self._refuse(exc, "invalid_shortlist_notes")
        number, reference = self._peek_ref(
            "SHORT", "shortlist_seq", self.config.shortlists
        )
        handoff = ShortlistHandoff(
            shortlist_reference=reference,
            application_reference=case.application_reference,
            requisition_reference=case.requisition_reference,
            requisition_version=decision.requisition_version_screened,
            screening_reference=decision.screening_reference,
            decision_version=decision.decision_version,
            candidate_reference=case.candidate_reference,
            candidate_name=candidate.full_name,
            candidate_contact_method=preference.contact_method,
            candidate_contact_value=self._contact_value(candidate, preference.contact_method),
            included_note_references=note_references,
            panel_note=panel_note or "",
            status="issued",
            issued_at=self._now(),
        )
        self._commit_seq("shortlist_seq", number)
        self.config.shortlists[reference] = handoff
        for previous in self.config.shortlists.values():
            if (
                previous.application_reference == case.application_reference
                and previous.shortlist_reference != reference
                and previous.status == "withdrawn"
                and previous.superseded_by is None
            ):
                previous.superseded_by = reference
        case.live_shortlist_reference = reference
        case.case_status = "shortlisted"
        case.updated_at = self._now()
        return {"success": True, "shortlist": self._shortlist_view(handoff)}

    @tool
    def release_shortlist(self, shortlist_reference: str) -> dict:
        """Release an issued shortlist to the employer hiring panel.

        This is the actual handoff write: it freezes the payload and stamps
        released_at. Refused when the shortlist is already released or withdrawn,
        when the case is declined or closed, and when the screening behind it is
        stale since issuance; re-screen or withdraw first.

        Args:
            shortlist_reference: Shortlist to release, e.g. SHORT-118.

        Returns:
            dict: the released shortlist payload with released_at and the case;
            the panel now holds this shortlist reference.
        """
        handoff = self.config.shortlists.get(shortlist_reference)
        if handoff is None:
            return self._err(
                "unknown_shortlist",
                f"no shortlist '{shortlist_reference}' exists on this desk",
            )
        case = self.config.cases.get(handoff.application_reference)
        if case is None:
            return self._err(
                "unknown_application",
                f"shortlist {shortlist_reference} cites unknown application "
                f"{handoff.application_reference}",
            )
        if handoff.status == "released":
            return self._err(
                "already_released",
                f"shortlist {shortlist_reference} was already released at {handoff.released_at}",
            )
        if handoff.status == "withdrawn":
            return self._err(
                "shortlist_withdrawn",
                f"shortlist {shortlist_reference} was withdrawn at {handoff.withdrawn_at}",
            )
        if case.case_status in ("declined", "closed"):
            return self._err(
                "case_not_open",
                f"case {case.application_reference} is {case.case_status}; nothing may be "
                "released to the panel",
            )
        decision = self._current_decision(case)
        if decision is None or decision.screening_reference != handoff.screening_reference:
            return self._err(
                "screening_superseded",
                f"shortlist {shortlist_reference} no longer reflects the case's current "
                "decision; re-screen and issue a new shortlist",
            )
        if not self._decision_is_current(decision):
            return self._err(
                "screening_stale",
                f"shortlist {shortlist_reference} cites requisition version "
                f"{handoff.requisition_version} and preference version "
                f"{decision.preference_version_screened}, which are no longer the latest; "
                "re-screen or withdraw the shortlist first",
            )
        handoff.status = "released"
        handoff.released_at = self._now()
        handoff.needs_review = False
        case.case_status = "released_to_panel"
        case.updated_at = self._now()
        return {"success": True, "shortlist": self._shortlist_view(handoff), "case": self._case_view(case)}

    @tool
    def get_shortlist(self, shortlist_reference: str) -> dict:
        """Read one shortlist payload as the employer panel received it.

        Carries only the shortlist, application and requisition references with
        the requisition version, the candidate contact value chosen by the cited
        preference version, the panel note and the explicitly shareable notes.
        Recruiter-private notes, preference history and screening internals are
        never exposed here.

        Args:
            shortlist_reference: Shortlist reference, e.g. SHORT-118.

        Returns:
            dict: the shortlist with status, issued/released/withdrawn timestamps,
            withdrawal reason and needs_review; the panel books from this payload.
        """
        handoff = self.config.shortlists.get(shortlist_reference)
        if handoff is None:
            return self._err(
                "unknown_shortlist",
                f"no shortlist '{shortlist_reference}' exists on this desk",
            )
        return {"success": True, "shortlist": self._shortlist_view(handoff)}

    @tool
    def withdraw_shortlist(
        self,
        shortlist_reference: str,
        withdrawal_reason_code: Literal[
            "preference_changed",
            "requisition_changed",
            "screening_corrected",
            "candidate_withdrew",
            "closed_by_recruiter",
        ],
        withdrawal_note: Optional[str] = None,
    ) -> dict:
        """Withdraw a live shortlist, keeping its issued and released record.

        The handoff keeps its timestamps and reason for audit and the case's live
        shortlist pointer is cleared, so a later selection needs a new shortlist
        reference. A screening-related withdrawal returns the case to screening
        and emits the board label 'screening'; candidate_withdrew closes the case
        and emits 'closed' with reason 'candidate withdrew'; closed_by_recruiter
        closes the case with no public reason.

        Args:
            shortlist_reference: Shortlist to withdraw.
            withdrawal_reason_code: preference_changed, requisition_changed,
                screening_corrected, candidate_withdrew or closed_by_recruiter.
            withdrawal_note: Optional explanation retained on the handoff.

        Returns:
            dict: the withdrawn shortlist, the case and the emitted status notice
            when one was written; an unknown reason code is refused unchanged.
        """
        handoff = self.config.shortlists.get(shortlist_reference)
        if handoff is None:
            return self._err(
                "unknown_shortlist",
                f"no shortlist '{shortlist_reference}' exists on this desk",
            )
        if handoff.status == "withdrawn":
            return self._err(
                "shortlist_withdrawn",
                f"shortlist {shortlist_reference} was already withdrawn at {handoff.withdrawn_at}",
            )
        case = self.config.cases.get(handoff.application_reference)
        if case is None:
            return self._err(
                "unknown_application",
                f"shortlist {shortlist_reference} cites unknown application "
                f"{handoff.application_reference}",
            )
        if withdrawal_reason_code not in (
            "preference_changed",
            "requisition_changed",
            "screening_corrected",
            "candidate_withdrew",
            "closed_by_recruiter",
        ):
            return self._err(
                "unknown_withdrawal_reason_code",
                "withdrawal_reason_code must be preference_changed, requisition_changed, "
                "screening_corrected, candidate_withdrew or closed_by_recruiter",
            )
        if withdrawal_note is not None and not isinstance(withdrawal_note, str):
            return self._err(
                "invalid_withdrawal_note", "withdrawal_note must be a string when given"
            )
        handoff.status = "withdrawn"
        handoff.withdrawn_at = self._now()
        handoff.withdrawal_reason_code = withdrawal_reason_code
        handoff.withdrawal_note = withdrawal_note
        handoff.needs_review = False
        if case.live_shortlist_reference == shortlist_reference:
            case.live_shortlist_reference = None
        notice = None
        if withdrawal_reason_code == "candidate_withdrew":
            case.case_status = "closed"
            case.closed_reason_code = "candidate_withdrew"
            case.closed_at = self._now()
            notice = self._emit_notice(case.application_reference, "closed", "candidate withdrew")
        elif withdrawal_reason_code == "closed_by_recruiter":
            case.case_status = "closed"
            case.closed_reason_code = None
            case.closed_at = self._now()
            notice = self._emit_notice(case.application_reference, "closed", None)
        else:
            case.case_status = "screening"
            notice = self._emit_notice(case.application_reference, "screening", None)
        case.updated_at = self._now()
        return {
            "success": True,
            "shortlist": self._shortlist_view(handoff),
            "case": self._case_view(case),
            "status_notice": notice.model_dump() if notice else None,
        }

    @tool
    def decline_application(
        self,
        application_reference: str,
        reason_code: Literal[
            "lacks_required_certification",
            "insufficient_experience",
            "pay_expectation_above_range",
            "availability_mismatch",
            "shift_mismatch",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Decline an application with a catalog reason and close the case.

        The case moves to declined and the board receives the label 'closed' with
        no public reason, which is all a recruiter decline exposes. Every decision
        version, note and shortlist stays readable. A live shortlist must be
        withdrawn first, and an already declined or closed case is refused.

        Args:
            application_reference: Case application reference, e.g. APP-3107.
            reason_code: lacks_required_certification, insufficient_experience,
                pay_expectation_above_range, availability_mismatch or
                shift_mismatch.
            note: Optional internal note explaining the decline.

        Returns:
            dict: the declined case and the emitted 'closed' status notice; the
            decision history remains readable through get_case.
        """
        case = self.config.cases.get(application_reference)
        if case is None:
            return self._err(
                "unknown_application",
                f"no case exists for application '{application_reference}' on this desk",
            )
        if case.case_status in ("declined", "closed"):
            return self._err(
                "case_not_open",
                f"case {application_reference} is already {case.case_status}",
            )
        handoff = self._live_shortlist(case)
        if handoff is not None:
            return self._err(
                "shortlist_live",
                f"case {application_reference} has a live shortlist "
                f"{handoff.shortlist_reference}; withdraw it before declining",
            )
        if reason_code not in (
            "lacks_required_certification",
            "insufficient_experience",
            "pay_expectation_above_range",
            "availability_mismatch",
            "shift_mismatch",
        ):
            return self._err("unknown_reason_code", "reason_code is not a decline reason code")
        if note is not None and not isinstance(note, str):
            return self._err("invalid_note", "note must be a string when given")
        case.case_status = "declined"
        case.closed_reason_code = reason_code
        case.closed_at = self._now()
        case.updated_at = self._now()
        notice = self._emit_notice(case.application_reference, "closed", None)
        return {
            "success": True,
            "case": self._case_view(case),
            "decline_reason_code": reason_code,
            "decline_note": note,
            "status_notice": notice.model_dump(),
        }

    @tool
    def close_case(
        self,
        application_reference: str,
        reason_code: Literal["candidate_withdrew", "offer_withdrawn", "position_filled"],
        note: Optional[str] = None,
    ) -> dict:
        """Close an application case for a board or downstream withdrawal notice.

        Use this when the candidate withdraws before an offer is accepted, when
        PlacementDesk reports that an accepted offer no longer stands, or when the
        position is filled elsewhere. A live shortlist is withdrawn as part of the
        closure and the board receives 'closed' with the public reason 'candidate
        withdrew', 'offer withdrawn' or 'position filled'. Screening history stays
        readable and no interview or offer may follow.

        Args:
            application_reference: Case application reference, e.g. APP-3107.
            reason_code: candidate_withdrew, offer_withdrawn or position_filled.
            note: Optional internal note retained for audit.

        Returns:
            dict: the closed case, any withdrawn shortlist and the emitted 'closed'
            status notice with its public reason.
        """
        case = self.config.cases.get(application_reference)
        if case is None:
            return self._err(
                "unknown_application",
                f"no case exists for application '{application_reference}' on this desk",
            )
        if case.case_status in ("declined", "closed"):
            return self._err(
                "case_not_open",
                f"case {application_reference} is already {case.case_status}",
            )
        if reason_code not in ("candidate_withdrew", "offer_withdrawn", "position_filled"):
            return self._err(
                "unknown_reason_code",
                "reason_code must be candidate_withdrew, offer_withdrawn or position_filled",
            )
        if note is not None and not isinstance(note, str):
            return self._err("invalid_note", "note must be a string when given")
        handoff = self._live_shortlist(case)
        withdrawn_view = None
        if handoff is not None:
            handoff.status = "withdrawn"
            handoff.withdrawn_at = self._now()
            handoff.withdrawal_reason_code = (
                "candidate_withdrew" if reason_code == "candidate_withdrew" else "closed_by_recruiter"
            )
            handoff.withdrawal_note = note or f"Case closed: {reason_code}"
            handoff.needs_review = False
            case.live_shortlist_reference = None
            withdrawn_view = self._shortlist_view(handoff)
        public_reason = {
            "candidate_withdrew": "candidate withdrew",
            "offer_withdrawn": "offer withdrawn",
            "position_filled": "position filled",
        }[reason_code]
        case.case_status = "closed"
        case.closed_reason_code = reason_code
        case.closed_at = self._now()
        case.updated_at = self._now()
        notice = self._emit_notice(case.application_reference, "closed", public_reason)
        return {
            "success": True,
            "case": self._case_view(case),
            "withdrawn_shortlist": withdrawn_view,
            "closure_note": note,
            "status_notice": notice.model_dump(),
        }

    # ------------------------------------------------------------------
    # reference data
    # ------------------------------------------------------------------
    @tool
    def list_reference_catalogs(self) -> dict:
        """List the closed vocabularies this desk validates against.

        Call this before any write: decision codes, decline and closure reason
        codes, requirement codes, assessment outcomes, note channels and
        visibility values, case statuses and the public board status labels.

        Returns:
            dict: a catalog object with one list per closed set, plus the
            currency and time-zone basis used by this desk.
        """
        return {
            "success": True,
            "catalogs": {
                "decision_codes": ["meets_requirements", "partially_meets", "does_not_meet"],
                "decline_reason_codes": [
                    "lacks_required_certification",
                    "insufficient_experience",
                    "pay_expectation_above_range",
                    "availability_mismatch",
                    "shift_mismatch",
                ],
                "closure_reason_codes": [
                    "candidate_withdrew",
                    "offer_withdrawn",
                    "position_filled",
                ],
                "requirement_codes": [
                    "FOOD_HANDLER_CERT",
                    "LINE_COOK_EXPERIENCE_YEARS",
                    "SHIFT_AVAILABILITY",
                    "PAY_EXPECTATION",
                    "COMMUTE_MAX_MINUTES",
                    "WORK_LOCATION",
                ],
                "assessment_outcomes": ["met", "not_met", "unverified"],
                "evidence_sources": [
                    "resume_version",
                    "candidate_stated_preference",
                    "conversation_note",
                ],
                "note_channels": [
                    "phone_call",
                    "video_call",
                    "email",
                    "text_message",
                    "in_person",
                ],
                "note_visibility": ["recruiter_private", "shareable_with_panel"],
                "note_states": ["filed", "void"],
                "case_statuses": [
                    "intake",
                    "screening",
                    "shortlisted",
                    "released_to_panel",
                    "declined",
                    "closed",
                ],
                "status_labels": [
                    "submitted",
                    "screening",
                    "interview scheduled",
                    "offer extended",
                    "hired",
                    "closed",
                ],
                "public_reasons": [
                    "candidate withdrew",
                    "offer withdrawn",
                    "position filled",
                ],
                "contact_methods": ["text", "email", "phone"],
                "supersede_reason_codes": [
                    "preference_changed",
                    "requisition_changed",
                    "screening_corrected",
                    "recorded_version_corrected",
                    "outcome_corrected",
                ],
                "shortlist_withdrawal_reason_codes": [
                    "preference_changed",
                    "requisition_changed",
                    "screening_corrected",
                    "candidate_withdrew",
                    "closed_by_recruiter",
                ],
                "emitted_status_labels": ["submitted", "screening", "closed"],
            },
            "currency_basis": "USD/hour",
            "time_zone": self.config.time_zone,
            "current_time": self.config.current_time,
        }

    @tool
    def record_requisition_version(
        self,
        requisition_reference: str,
        version: int,
        employer_name: str,
        job_title: str,
        work_location: str,
        shift: str,
        shift_period: Literal["evening", "day", "morning", "night", "flexible"],
        pay_min_hourly: str,
        pay_max_hourly: str,
        requirements: List[Dict[str, str]],
        application_close_date: str,
        target_start_date: str,
        employment_type: Optional[str] = None,
        public_terms: Optional[str] = None,
    ) -> dict:
        """Record a new read-only copy of a RequisitionDesk requisition version.

        The desk never edits requisition terms; a changed term arrives as a new
        version. Recording one changes no stored screening decision value but
        makes every decision citing an older version read stale and flags a live
        shortlist needs_review, so re-screening is required before shortlisting.

        Args:
            requisition_reference: RequisitionDesk reference such as REQ-26-0142.
            version: Integer version number; must be greater than any recorded.
            employer_name: Hiring employer, e.g. Cedar Bench Kitchen.
            job_title: Public job title.
            work_location: Work location text, e.g. Boise, Idaho, USA.
            shift: Shift window text, e.g. 15:00-23:00.
            shift_period: One of evening, day, morning, night, flexible.
            pay_min_hourly: Bottom of the hourly pay range as decimal text.
            pay_max_hourly: Top of the hourly pay range as decimal text.
            requirements: Requirement objects with requirement_code (catalog
                code), required_value and optional description.
            application_close_date: YYYY-MM-DD application close date.
            target_start_date: YYYY-MM-DD target start date.
            employment_type: Optional engagement type; defaults to hourly.
            public_terms: Optional public-safe wording of the terms.

        Returns:
            dict: the recorded requisition version snapshot with its version and
            terms; read it back through get_case or record it before create_case.
        """
        try:
            requisition_reference = _ident(requisition_reference, "requisition_reference")
            version = _int_arg(version, "version")
            if not isinstance(requirements, list) or not requirements:
                raise ValueError("requirements must be a non-empty list of requirement objects")
            specs: List[RequirementSpec] = []
            seen: List[str] = []
            for index, item in enumerate(requirements):
                if not isinstance(item, dict):
                    raise ValueError(f"requirements[{index}] must be an object")
                for key in ("requirement_code", "required_value"):
                    if key not in item or not isinstance(item[key], str):
                        raise ValueError(f"requirements[{index}].{key} must be a string")
                description = item.get("description", "")
                if description is None:
                    description = ""
                if not isinstance(description, str):
                    raise ValueError(f"requirements[{index}].description must be a string")
                spec = RequirementSpec(
                    requirement_code=item["requirement_code"],
                    required_value=item["required_value"],
                    description=description,
                )
                if spec.requirement_code in seen:
                    raise ValueError(
                        f"requirements[{index}].requirement_code '{spec.requirement_code}' "
                        "is listed twice"
                    )
                seen.append(spec.requirement_code)
                specs.append(spec)
            latest = self._latest_requisition_version(requisition_reference)
            if latest is not None and version <= latest:
                raise ValueError(
                    f"requisition {requisition_reference} already has version {latest}; "
                    f"record version {latest + 1} or later"
                )
            if employment_type is None:
                employment_type = "hourly"
            if not isinstance(employment_type, str):
                raise ValueError("employment_type must be a string")
            if public_terms is None:
                public_terms = ""
            if not isinstance(public_terms, str):
                raise ValueError("public_terms must be a string")
            snapshot = RequisitionSnapshot(
                snapshot_reference=f"{requisition_reference}:v{version}",
                requisition_reference=requisition_reference,
                version=version,
                employer_name=employer_name,
                job_title=job_title,
                work_location=work_location,
                shift=shift,
                shift_period=shift_period,
                pay_min_hourly=pay_min_hourly,
                pay_max_hourly=pay_max_hourly,
                requirements=specs,
                application_close_date=application_close_date,
                target_start_date=target_start_date,
                employment_type=employment_type,
                public_terms=public_terms,
                received_at=self._now(),
            )
            if Decimal(snapshot.pay_min_hourly) > Decimal(snapshot.pay_max_hourly):
                raise ValueError("pay_min_hourly must not exceed pay_max_hourly")
        except ValidationError as exc:
            return self._refuse(exc, "invalid_requisition_version")
        except ValueError as exc:
            return self._refuse(exc, "invalid_requisition_version")
        self.config.requisition_snapshots[snapshot.snapshot_reference] = snapshot
        self._flag_stale_shortlists(requisition_reference=requisition_reference)
        return {
            "success": True,
            "requisition_snapshot": snapshot.model_dump(),
            "latest_requisition_version": version,
        }

    @tool
    def record_candidate_profile(
        self,
        candidate_reference: str,
        full_name: str,
        email: str,
        phone: str,
        location: str,
    ) -> dict:
        """Record the board's read-only candidate profile for one reference.

        The candidate-facing board stays authoritative for this data; the desk
        only keeps the copy it needs for handoffs and contact values.

        Args:
            candidate_reference: OpeningBoard candidate reference, e.g. CAND-5501.
            full_name: Candidate full name.
            email: Contact email address.
            phone: Contact phone number.
            location: Candidate location text.

        Returns:
            dict: the recorded candidate profile; its reference is the value
            conversation notes and resume and preference versions are keyed by.
        """
        try:
            candidate_reference = _ident(candidate_reference, "candidate_reference")
            if candidate_reference in self.config.candidates:
                raise ValueError(
                    f"candidate {candidate_reference} is already recorded; record new "
                    "resume or preference versions instead of re-recording the profile"
                )
            profile = CandidateSnapshot(
                candidate_reference=candidate_reference,
                full_name=full_name,
                email=email,
                phone=phone,
                location=location,
                recorded_at=self._now(),
            )
        except ValidationError as exc:
            return self._refuse(exc, "invalid_candidate_profile")
        except ValueError as exc:
            return self._refuse(exc, "invalid_candidate_profile")
        self.config.candidates[candidate_reference] = profile
        return {"success": True, "candidate": profile.model_dump()}

    @tool
    def record_resume_version(
        self,
        candidate_reference: str,
        version: int,
        headline: Optional[str] = None,
        summary: Optional[str] = None,
        work_history: Optional[List[Dict[str, Optional[str]]]] = None,
        certificates: Optional[List[Dict[str, Optional[str]]]] = None,
        skills: Optional[List[str]] = None,
        education: Optional[List[str]] = None,
        change_reason: Optional[str] = None,
    ) -> dict:
        """Record one immutable resume version published on the board.

        Resume versions are cited by number and never edited; a corrected resume
        arrives as a new version. Recording a version does not change any case
        that cited an earlier one.

        Args:
            candidate_reference: Recorded candidate reference.
            version: Integer resume version; must be greater than any recorded
                version for this candidate.
            headline: Optional resume headline.
            summary: Optional resume summary text.
            work_history: Optional entries with employer, title, start_date
                (YYYY-MM-DD), end_date (YYYY-MM-DD or null) and months (integer).
            certificates: Optional entries with certificate_code
                (FOOD_HANDLER_CERT or OTHER), name, and optional reference_number,
                issued_on and expires_on (YYYY-MM-DD or null).
            skills: Optional list of skill strings.
            education: Optional list of education strings.
            change_reason: Optional note describing what changed in this version.

        Returns:
            dict: the recorded resume version with its reference and content;
            cite its version number in a screening decision.
        """
        try:
            candidate_reference = _ident(candidate_reference, "candidate_reference")
            version = _int_arg(version, "version")
            if candidate_reference not in self.config.candidates:
                raise ValueError(
                    f"candidate {candidate_reference} is not recorded; call "
                    "record_candidate_profile first"
                )
            latest = self._latest_resume_version(candidate_reference)
            if latest is not None and version <= latest:
                raise ValueError(
                    f"candidate {candidate_reference} already has resume version {latest}; "
                    f"record version {latest + 1} or later"
                )
            entries: List[WorkHistoryEntry] = []
            for index, item in enumerate(work_history or []):
                if not isinstance(item, dict):
                    raise ValueError(f"work_history[{index}] must be an object")
                months_raw = item.get("months")
                if isinstance(months_raw, bool) or not isinstance(months_raw, int):
                    raise ValueError(f"work_history[{index}].months must be an integer")
                entries.append(
                    WorkHistoryEntry(
                        employer=str(item.get("employer", "")),
                        title=str(item.get("title", "")),
                        start_date=str(item.get("start_date", "")),
                        end_date=item.get("end_date"),
                        months=months_raw,
                    )
                )
            certs: List[CertificateEntry] = []
            for index, item in enumerate(certificates or []):
                if not isinstance(item, dict):
                    raise ValueError(f"certificates[{index}] must be an object")
                certs.append(
                    CertificateEntry(
                        certificate_code=str(item.get("certificate_code", "OTHER")),
                        name=str(item.get("name", "")),
                        reference_number=item.get("reference_number"),
                        issued_on=item.get("issued_on"),
                        expires_on=item.get("expires_on"),
                    )
                )
            content = ResumeContent(
                headline=headline or "",
                summary=summary or "",
                work_history=entries,
                certificates=certs,
                skills=list(skills or []),
                education=list(education or []),
            )
            resume = ResumeSnapshot(
                resume_reference=f"{candidate_reference}:v{version}",
                candidate_reference=candidate_reference,
                version=version,
                content=content,
                created_at=self._now(),
                change_reason=change_reason or "",
            )
        except ValidationError as exc:
            return self._refuse(exc, "invalid_resume_version")
        except ValueError as exc:
            return self._refuse(exc, "invalid_resume_version")
        self.config.resumes[resume.resume_reference] = resume
        return {
            "success": True,
            "resume": {
                "resume_reference": resume.resume_reference,
                "candidate_reference": resume.candidate_reference,
                "version": resume.version,
                "content": resume.content.model_dump(),
                "created_at": resume.created_at,
                "change_reason": resume.change_reason,
            },
        }

    @tool
    def record_preference_version(
        self,
        candidate_reference: str,
        version: int,
        desired_shift: Optional[
            Literal["evening", "day", "morning", "night", "flexible"]
        ] = None,
        max_commute_minutes: Optional[int] = None,
        min_hourly_rate: Optional[str] = None,
        contact_method: Literal["text", "email", "phone"] = "email",
        change_reason: Optional[str] = None,
    ) -> dict:
        """Record one immutable candidate preference version from the board.

        Recording a version changes no stored decision value, but it makes every
        screening decision citing an older preference version read stale and
        flags a live shortlist needs_review; re-screen before shortlisting or
        releasing. The board's record stays authoritative and is never edited here.

        Args:
            candidate_reference: Recorded candidate reference.
            version: Integer preference version; must be greater than any
                recorded version for this candidate.
            desired_shift: Optional one of evening, day, morning, night, flexible.
            max_commute_minutes: Optional candidate-stated maximum commute.
            min_hourly_rate: Optional stated minimum USD/hour as decimal text.
            contact_method: text, email or phone; selects the handoff contact
                value. Defaults to email.
            change_reason: Optional description of what changed.

        Returns:
            dict: the recorded preference version with its reference and stated
            values; cite its version number when screening the case.
        """
        try:
            candidate_reference = _ident(candidate_reference, "candidate_reference")
            version = _int_arg(version, "version")
            if candidate_reference not in self.config.candidates:
                raise ValueError(
                    f"candidate {candidate_reference} is not recorded; call "
                    "record_candidate_profile first"
                )
            latest = self._latest_preference_version(candidate_reference)
            if latest is not None and version <= latest:
                raise ValueError(
                    f"candidate {candidate_reference} already has preference version "
                    f"{latest}; record version {latest + 1} or later"
                )
            if max_commute_minutes is not None:
                max_commute_minutes = _int_arg(max_commute_minutes, "max_commute_minutes", 0)
            preference = PreferenceSnapshot(
                preference_reference=f"{candidate_reference}:v{version}",
                candidate_reference=candidate_reference,
                version=version,
                desired_shift=desired_shift,
                max_commute_minutes=max_commute_minutes,
                min_hourly_rate=min_hourly_rate,
                contact_method=contact_method,
                created_at=self._now(),
                change_reason=change_reason or "",
            )
        except ValidationError as exc:
            return self._refuse(exc, "invalid_preference_version")
        except ValueError as exc:
            return self._refuse(exc, "invalid_preference_version")
        self.config.preferences[preference.preference_reference] = preference
        self._flag_stale_shortlists(candidate_reference=candidate_reference)
        return {
            "success": True,
            "preference": {
                "preference_reference": preference.preference_reference,
                "candidate_reference": preference.candidate_reference,
                "version": preference.version,
                "desired_shift": preference.desired_shift,
                "max_commute_minutes": preference.max_commute_minutes,
                "min_hourly_rate": preference.min_hourly_rate,
                "contact_method": preference.contact_method,
                "created_at": preference.created_at,
                "change_reason": preference.change_reason,
            },
            "latest_preference_version": version,
        }


DATABASE_SCHEMA = [
    RequirementSpec,
    RequisitionSnapshot,
    CandidateSnapshot,
    WorkHistoryEntry,
    CertificateEntry,
    ResumeContent,
    ResumeSnapshot,
    PreferenceSnapshot,
    RequirementAssessment,
    ScreeningDecision,
    ConversationNote,
    ShortlistHandoff,
    StatusNoticeOut,
    ApplicationCase,
    ApplicationDeskState,
]

TOOL_CLASS = ApplicationDesk
