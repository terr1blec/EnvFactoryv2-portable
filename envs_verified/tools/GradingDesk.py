"""GradingDesk: the assigned tutor's assessment console at Northbridge Evening School."""

import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from functools import wraps
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - zoneinfo present on the target runtime
    from zoneinfo import ZoneInfo

    NY_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    NY_TZ = timezone(timedelta(hours=-4), "EDT")

OPENING_TIME = "2026-07-20T22:00:00+00:00"
TERM_CODE = "SUM-2026"
SECTION = "DATA-110-EN-01"
TUTOR_REF = "TUT-0042"
LEARNER_REF = "NS-2026-00417"
ASSIGNMENT_REF = "A3"
EXTENSION_REF = "EXT-2026-0311"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ASSIGNMENT_SHA = "9f2c1d7b0a4e5c6d8f9012345678abcd0123456789abcdef0123456789abcdef"
RUBRIC_SHA = "3a7f0c9e1b2d4f6a8c0e2d4b6f8a0c2e4d6b8f0a2c4e6d8b0f2a4c6e8d0b2f4a"
SUBMISSION_V1_SHA = "9d2c4b6a8f0e1d3c5b7a90817263544538291a0b1c2d3e4f5061728394a5b6c7"
SUBMISSION_V2_SHA = "3b1f0a6c9d2e8457ba0c6f1d3e5a79082b4c6d8e0f1a2b3c4d5e6f708192a3b4"

ASSIGNMENT_STATUSES = ["DRAFT", "PUBLISHED", "CLOSED"]
EXTENSION_STATUSES = ["REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"]
SUBMISSION_STATUSES = ["RECEIVED", "LATE", "WITHDRAWN"]
OUTCOME_CODES = ["PASS", "FAIL", "INCOMPLETE"]
DECISION_STATUSES = ["RECORDED", "REOPENED", "SUPERSEDED", "WITHDRAWN"]
REOPEN_REASON_CODES = [
    "REPLACEMENT_SUBMISSION_RECEIVED",
    "RUBRIC_MARK_ERROR",
    "UPSTREAM_BASIS_CORRECTED",
    "APPEAL_REVIEW",
]
WITHDRAW_REASON_CODES = [
    "WRONG_LEARNER",
    "WRONG_SUBMISSION_VERSION",
    "WRONG_ASSIGNMENT_VERSION",
    "DUPLICATE_DECISION",
    "RECORDED_IN_ERROR",
]
STANDING_CODES = [
    "STANDING",
    "SUPERSEDED_BY_NEW_DECISION",
    "REPLACED_BY_NEW_SUBMISSION",
    "ASSIGNMENT_BASIS_WITHDRAWN",
    "ROSTER_CHANGED",
    "REOPENED",
    "WITHDRAWN",
]
CASE_STATUSES = ["AWAITING_ASSESSMENT", "DECISION_RECORDED", "REOPENED"]
EVENT_TYPES = [
    "MIRROR_INGESTED",
    "DECISION_RECORDED",
    "DECISION_REOPENED",
    "DECISION_WITHDRAWN",
    "DRAFT_DISCARDED",
]


class ToolRefusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        self.payload = {"error": {"code": code, "message": message, "field": field}}
        super().__init__(message)


def _refuse(code: str, message: str, field: Optional[str] = None):
    raise ToolRefusal(code, message, field)


def _guarded(func):
    @wraps(func)
    def wrapper(self, *args, **kwargs):
        try:
            return func(self, *args, **kwargs)
        except ToolRefusal as exc:
            return exc.payload
        except ValueError as exc:
            return {"error": {"code": "INVALID_PARAMETER", "message": str(exc), "field": None}}

    return wrapper


def _dec(value) -> Decimal:
    return Decimal(str(value))


def _num(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parse_instant(value, field: str = "instant") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ToolRefusal("INVALID_TIMESTAMP", f"{field} must be an ISO-8601 instant string.", field)
    text = value.strip()
    if text[-1:] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ToolRefusal("INVALID_TIMESTAMP", f"{field} value {value!r} is not a valid ISO-8601 instant.", field)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _local_stamp(value: str) -> str:
    return _parse_instant(value).astimezone(NY_TZ).strftime("%Y-%m-%d %H:%M %Z")


def _local_short(value: str) -> str:
    return _parse_instant(value).astimezone(NY_TZ).strftime("%Y-%m-%d %H:%M")


def _req_str(value, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        _refuse("INVALID_PARAMETER", f"{field} must be a non-empty string.", field)
    return value


def _opt_str(value, field: str) -> Optional[str]:
    if value is None:
        return None
    if not isinstance(value, str):
        _refuse("INVALID_PARAMETER", f"{field} must be a string or null.", field)
    return value


def _req_int(value, field: str, minimum: Optional[int] = None) -> int:
    if not _is_int(value):
        _refuse("INVALID_PARAMETER", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        _refuse("INVALID_PARAMETER", f"{field} must be at least {minimum}.", field)
    return value


def _req_num(value, field: str, minimum: Optional[float] = None) -> float:
    if not _is_num(value) or not math.isfinite(float(value)):
        _refuse("INVALID_PARAMETER", f"{field} must be a finite number.", field)
    if minimum is not None and _dec(value) < _dec(minimum):
        _refuse("INVALID_PARAMETER", f"{field} must be at least {minimum}.", field)
    return float(value)


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------


class TutorProfile(BaseModel):
    tutor_reference: str = Field(description="Signed-in tutor reference, TUT-0042.")
    display_name: str = Field(description="Daniel Ortiz.")
    term_code: str = Field(description="SUM-2026, summer evening term 2026-07-06 to 2026-08-28.")
    section_references: List[str] = Field(default_factory=list, description="Sections this tutor assesses.")
    time_zone: str = Field(description="America/New_York.")


class RosterFactMirror(BaseModel):
    roster_key: str = Field(description="Dictionary key '<learner_reference>:<version_number>'.")
    learner_reference: str
    learner_display_name: str
    version_number: int = Field(ge=1)
    term_code: str
    section_reference: str
    enrollment_status: Literal["ACTIVE", "WITHDRAWN", "COMPLETED"]
    tutor_reference: str
    effective_from: str
    issued_at: str
    identity_status: Literal["ACTIVE", "MERGED"]
    merged_into_learner_reference: Optional[str] = None
    is_governing: bool = False
    recorded_at: str


class RubricCriterion(BaseModel):
    criterion_ref: str
    position: int = Field(ge=1)
    description: str
    points: float = Field(gt=0)


class AssignmentAttachment(BaseModel):
    file_name: str
    content_type: str
    byte_size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class AssignmentBasisMirror(BaseModel):
    assignment_version_key: str = Field(description="Dictionary key '<assignment_ref>:<version_number>'.")
    assignment_ref: str
    version_number: int = Field(ge=1)
    version_label: str
    assignment_status: Literal["DRAFT", "PUBLISHED", "CLOSED"]
    section_reference: str
    title: str
    due_at: str
    due_time_zone: str
    submission_window_open_at: str
    submission_window_close_at: Optional[str] = None
    max_points: float = Field(gt=0)
    grading_scheme: Literal["PASS_FAIL", "PASS_FAIL_INCOMPLETE", "POINTS"]
    rubric_criteria: List[RubricCriterion] = Field(default_factory=list)
    attachments: List[AssignmentAttachment] = Field(default_factory=list)
    published_at: str
    mirror_standing: Literal["CURRENT", "SUPERSEDED_BY_VERSION"] = "CURRENT"
    recorded_at: str


class ExtensionStandingMirror(BaseModel):
    extension_ref: str
    learner_reference: str
    assignment_ref: str
    status: Literal["REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"]
    original_due_at: str
    new_due_at: Optional[str] = None
    decided_at: str
    decided_by_staff_ref: str
    is_governing: bool = False
    recorded_at: str


class SubmissionAttachment(BaseModel):
    file_name: str
    content_type: str
    byte_size: int = Field(ge=0)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class SubmissionReadMirror(BaseModel):
    submission_version_ref: str
    version_number: int = Field(ge=1)
    learner_reference: str
    assignment_ref: str
    assignment_version_number: int = Field(ge=1)
    received_at: str
    received_at_local: str
    late_status_at_receipt: Literal["RECEIVED", "LATE"]
    attachment: SubmissionAttachment
    note_to_tutor: Optional[str] = None
    is_current: bool = False
    withdrawn_at: Optional[str] = None
    recorded_at: str


class GradingCase(BaseModel):
    case_ref: str
    learner_reference: str
    section_reference: str
    assignment_ref: str
    roster_version_cited: int = 0
    latest_decision_version: int = 0
    standing_decision_ref: Optional[str] = None
    case_status: Literal["AWAITING_ASSESSMENT", "DECISION_RECORDED", "REOPENED"] = "AWAITING_ASSESSMENT"


class RubricMark(BaseModel):
    criterion_ref: str
    position: int
    description: str
    points_possible: float
    points_awarded: float
    comment: Optional[str] = None


class AssessmentDecision(BaseModel):
    decision_ref: str
    version_number: int = Field(ge=1)
    case_ref: str
    learner_reference: str
    assignment_ref: str
    assignment_version_number: int
    roster_version_number: int
    extension_ref_used: Optional[str] = None
    due_basis_at: str
    submission_version_ref: str
    submission_received_at: str
    attachment_sha256: str
    within_approved_window: bool
    outcome_code: Literal["PASS", "FAIL", "INCOMPLETE"]
    marks: List[RubricMark] = Field(default_factory=list)
    total_points_awarded: float = 0
    max_points: float = 0
    feedback: str
    status: Literal["RECORDED", "REOPENED", "SUPERSEDED", "WITHDRAWN"] = "RECORDED"
    recorded_at: str
    recorded_by_tutor_ref: str
    supersedes_decision_ref: Optional[str] = None
    superseded_by_decision_ref: Optional[str] = None
    supersede_reason_code: Optional[
        Literal[
            "REPLACEMENT_SUBMISSION_RECEIVED",
            "RUBRIC_MARK_ERROR",
            "UPSTREAM_BASIS_CORRECTED",
            "APPEAL_REVIEW",
        ]
    ] = None
    reopen_reason_code: Optional[
        Literal[
            "REPLACEMENT_SUBMISSION_RECEIVED",
            "RUBRIC_MARK_ERROR",
            "UPSTREAM_BASIS_CORRECTED",
            "APPEAL_REVIEW",
        ]
    ] = None
    withdraw_reason_code: Optional[
        Literal[
            "WRONG_LEARNER",
            "WRONG_SUBMISSION_VERSION",
            "WRONG_ASSIGNMENT_VERSION",
            "DUPLICATE_DECISION",
            "RECORDED_IN_ERROR",
        ]
    ] = None
    replacement_submission_version_ref: Optional[str] = None
    note: Optional[str] = None
    reopened_at: Optional[str] = None
    withdrawn_at: Optional[str] = None


class DraftMark(BaseModel):
    criterion_ref: str
    points_awarded: float
    comment: Optional[str] = None


class DecisionDraft(BaseModel):
    case_ref: str
    submission_version_ref: str
    outcome_code: Literal["PASS", "FAIL", "INCOMPLETE"]
    marks: List[DraftMark] = Field(default_factory=list)
    feedback: Optional[str] = None
    saved_at: str


class DecisionEvent(BaseModel):
    event_ref: str
    event_type: Literal[
        "MIRROR_INGESTED",
        "DECISION_RECORDED",
        "DECISION_REOPENED",
        "DECISION_WITHDRAWN",
        "DRAFT_DISCARDED",
    ]
    occurred_at: str
    actor_tutor_ref: str
    subject_ref: str
    learner_reference: Optional[str] = None
    detail: str


# --------------------------------------------------------------------------------------
# Opening world
# --------------------------------------------------------------------------------------


def _fixture_tutor() -> TutorProfile:
    return TutorProfile(
        tutor_reference=TUTOR_REF,
        display_name="Daniel Ortiz",
        term_code=TERM_CODE,
        section_references=[SECTION],
        time_zone="America/New_York",
    )


def _fixture_rosters() -> Dict[str, RosterFactMirror]:
    row = RosterFactMirror(
        roster_key=f"{LEARNER_REF}:1",
        learner_reference=LEARNER_REF,
        learner_display_name="Maya Chen",
        version_number=1,
        term_code=TERM_CODE,
        section_reference=SECTION,
        enrollment_status="ACTIVE",
        tutor_reference=TUTOR_REF,
        effective_from="2026-07-06T04:00:00Z",
        issued_at="2026-07-06T13:10:00Z",
        identity_status="ACTIVE",
        merged_into_learner_reference=None,
        is_governing=True,
        recorded_at=OPENING_TIME,
    )
    return {row.roster_key: row}


def _fixture_assignments() -> Dict[str, AssignmentBasisMirror]:
    criteria = [
        RubricCriterion(criterion_ref="A3-v1-c1", position=1, description="Data cleaning completeness", points=10),
        RubricCriterion(criterion_ref="A3-v1-c2", position=2, description="Reproducibility of the steps", points=10),
        RubricCriterion(criterion_ref="A3-v1-c3", position=3, description="Interpretation of results", points=10),
        RubricCriterion(criterion_ref="A3-v1-c4", position=4, description="Presentation of the cleaned extract", points=10),
    ]
    row = AssignmentBasisMirror(
        assignment_version_key=f"{ASSIGNMENT_REF}:1",
        assignment_ref=ASSIGNMENT_REF,
        version_number=1,
        version_label="A3-v1",
        assignment_status="PUBLISHED",
        section_reference=SECTION,
        title="Cleaning a Public Dataset",
        due_at="2026-07-25T03:59:00Z",
        due_time_zone="America/New_York",
        submission_window_open_at="2026-07-13T04:00:00Z",
        submission_window_close_at=None,
        max_points=40,
        grading_scheme="PASS_FAIL_INCOMPLETE",
        rubric_criteria=criteria,
        attachments=[
            AssignmentAttachment(
                file_name="a3_brief.pdf",
                content_type="application/pdf",
                byte_size=184320,
                sha256=ASSIGNMENT_SHA,
            ),
            AssignmentAttachment(
                file_name="a3_rubric.pdf",
                content_type="application/pdf",
                byte_size=96256,
                sha256=RUBRIC_SHA,
            ),
        ],
        published_at="2026-07-13T13:05:00Z",
        mirror_standing="CURRENT",
        recorded_at=OPENING_TIME,
    )
    return {row.assignment_version_key: row}


def _fixture_extensions() -> Dict[str, ExtensionStandingMirror]:
    row = ExtensionStandingMirror(
        extension_ref=EXTENSION_REF,
        learner_reference=LEARNER_REF,
        assignment_ref=ASSIGNMENT_REF,
        status="APPROVED",
        original_due_at="2026-07-25T03:59:00Z",
        new_due_at="2026-07-28T03:59:00Z",
        decided_at="2026-07-17T18:20:00Z",
        decided_by_staff_ref="STF-0117",
        is_governing=True,
        recorded_at=OPENING_TIME,
    )
    return {row.extension_ref: row}


def _fixture_submissions() -> Dict[str, SubmissionReadMirror]:
    v1 = SubmissionReadMirror(
        submission_version_ref="S-2026-0719-v1",
        version_number=1,
        learner_reference=LEARNER_REF,
        assignment_ref=ASSIGNMENT_REF,
        assignment_version_number=1,
        received_at="2026-07-14T20:15:00Z",
        received_at_local="2026-07-14T16:15:00-04:00",
        late_status_at_receipt="RECEIVED",
        attachment=SubmissionAttachment(
            file_name="maya_chen_a3_v1.xlsx", content_type=XLSX, byte_size=41022, sha256=SUBMISSION_V1_SHA
        ),
        note_to_tutor=None,
        is_current=False,
        withdrawn_at=None,
        recorded_at=OPENING_TIME,
    )
    v2 = SubmissionReadMirror(
        submission_version_ref="S-2026-0719-v2",
        version_number=2,
        learner_reference=LEARNER_REF,
        assignment_ref=ASSIGNMENT_REF,
        assignment_version_number=1,
        received_at="2026-07-20T21:42:00Z",
        received_at_local="2026-07-20T17:42:00-04:00",
        late_status_at_receipt="RECEIVED",
        attachment=SubmissionAttachment(
            file_name="maya_chen_a3_v2.xlsx", content_type=XLSX, byte_size=48213, sha256=SUBMISSION_V2_SHA
        ),
        note_to_tutor=None,
        is_current=True,
        withdrawn_at=None,
        recorded_at=OPENING_TIME,
    )
    return {v1.submission_version_ref: v1, v2.submission_version_ref: v2}


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Desk clock, ISO-8601 UTC instant.")
    tutor: TutorProfile = Field(default_factory=_fixture_tutor)
    rosters: Dict[str, RosterFactMirror] = Field(default_factory=_fixture_rosters)
    assignments: Dict[str, AssignmentBasisMirror] = Field(default_factory=_fixture_assignments)
    extensions: Dict[str, ExtensionStandingMirror] = Field(default_factory=_fixture_extensions)
    submissions: Dict[str, SubmissionReadMirror] = Field(default_factory=_fixture_submissions)
    cases: Dict[str, GradingCase] = Field(default_factory=dict)
    decisions: Dict[str, AssessmentDecision] = Field(default_factory=dict)
    drafts: Dict[str, DecisionDraft] = Field(default_factory=dict)
    events: Dict[str, DecisionEvent] = Field(default_factory=dict)
    decision_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    TutorProfile,
    RosterFactMirror,
    RubricCriterion,
    AssignmentAttachment,
    AssignmentBasisMirror,
    ExtensionStandingMirror,
    SubmissionAttachment,
    SubmissionReadMirror,
    GradingCase,
    RubricMark,
    AssessmentDecision,
    DraftMark,
    DecisionDraft,
    DecisionEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/rosters",
        "/assignments",
        "/extensions",
        "/submissions",
        "/cases",
        "/decisions",
        "/drafts",
        "/events",
    ],
    "advance": ["/rosters", "/assignments", "/extensions", "/submissions"],
    "protected": [
        "/tutor",
        "/current_time",
        "/decision_seq",
        "/event_seq",
        "/decisions/*/decision_ref",
        "/decisions/*/version_number",
        "/decisions/*/case_ref",
        "/decisions/*/learner_reference",
        "/decisions/*/assignment_ref",
        "/decisions/*/assignment_version_number",
        "/decisions/*/submission_version_ref",
        "/decisions/*/outcome_code",
        "/decisions/*/marks",
        "/decisions/*/total_points_awarded",
        "/decisions/*/max_points",
        "/decisions/*/recorded_at",
        "/decisions/*/recorded_by_tutor_ref",
        "/events/*/event_ref",
        "/events/*/event_type",
        "/events/*/occurred_at",
        "/rosters/*/roster_key",
        "/assignments/*/assignment_version_key",
        "/submissions/*/submission_version_ref",
        "/cases/*/case_ref",
    ],
    "collections": {
        "/rosters": {"key": "roster_key"},
        "/assignments": {"key": "assignment_version_key"},
        "/extensions": {"key": "extension_ref"},
        "/submissions": {"key": "submission_version_ref"},
        "/cases": {"key": "case_ref"},
        "/decisions": {"key": "decision_ref", "counter": "/decision_seq", "counter_prefix": "DEC-2026-", "counter_offset": 1},
        "/drafts": {"key": "case_ref"},
        "/events": {"key": "event_ref", "counter": "/event_seq", "counter_prefix": "EVT-", "counter_offset": 1},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot enforce for Seed/Advance authoring."""
    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'.")
    try:
        old = MainModel(**before)
        new = MainModel(**after)
    except Exception as exc:
        raise ValueError(f"GradingDesk state does not validate: {exc}") from exc

    tables = (
        ("/rosters", "roster_key", new.rosters),
        ("/assignments", "assignment_version_key", new.assignments),
        ("/extensions", "extension_ref", new.extensions),
        ("/submissions", "submission_version_ref", new.submissions),
        ("/cases", "case_ref", new.cases),
        ("/decisions", "decision_ref", new.decisions),
        ("/drafts", "case_ref", new.drafts),
        ("/events", "event_ref", new.events),
    )
    for pointer, key_field, table in tables:
        for key, row in table.items():
            value = getattr(row, key_field)
            if value != key:
                raise ValueError(
                    f"{pointer}['{key}'].{key_field} is {value!r}; it must equal the dictionary key '{key}'."
                )

    learners = {row.learner_reference for row in new.rosters.values()}
    for key, case in new.cases.items():
        if case.learner_reference not in learners:
            raise ValueError(
                f"cases['{key}'].learner_reference is '{case.learner_reference}', which has no mirrored roster row; "
                f"add a rosters row for '{case.learner_reference}'."
            )
        if case.assignment_ref not in {a.assignment_ref for a in new.assignments.values()}:
            raise ValueError(
                f"cases['{key}'].assignment_ref is '{case.assignment_ref}', which has no mirrored assignment row."
            )

    for key, decision in new.decisions.items():
        basis_key = f"{decision.assignment_ref}:{decision.assignment_version_number}"
        basis = new.assignments.get(basis_key)
        if basis is None:
            raise ValueError(
                f"decisions['{key}'] cites assignment version '{basis_key}', which is not mirrored; "
                f"add assignments['{basis_key}']."
            )
        expected = [c.criterion_ref for c in basis.rubric_criteria]
        actual = [m.criterion_ref for m in decision.marks]
        if actual != expected:
            raise ValueError(
                f"decisions['{key}'].marks name {actual}, which do not match the rubric of '{basis_key}' ({expected})."
            )
        total = sum((_dec(m.points_awarded) for m in decision.marks), Decimal("0"))
        if total != _dec(decision.total_points_awarded):
            raise ValueError(
                f"decisions['{key}'].total_points_awarded is {_num(decision.total_points_awarded)}, but its marks sum to "
                f"{_num(float(total))}."
            )
        rubric_total = sum((_dec(c.points) for c in basis.rubric_criteria), Decimal("0"))
        if rubric_total != _dec(decision.max_points):
            raise ValueError(
                f"decisions['{key}'].max_points is {_num(decision.max_points)}, but the rubric of '{basis_key}' sums to "
                f"{_num(float(rubric_total))}."
            )
        submission = new.submissions.get(decision.submission_version_ref)
        if submission is None:
            raise ValueError(
                f"decisions['{key}'].submission_version_ref is '{decision.submission_version_ref}', which is not mirrored."
            )
        if submission.learner_reference != decision.learner_reference or submission.assignment_ref != decision.assignment_ref:
            raise ValueError(
                f"decisions['{key}'] cites submission '{decision.submission_version_ref}' belonging to "
                f"'{submission.learner_reference}' on '{submission.assignment_ref}', not to "
                f"'{decision.learner_reference}' on '{decision.assignment_ref}'."
            )
        if decision.recorded_by_tutor_ref != new.tutor.tutor_reference:
            raise ValueError(
                f"decisions['{key}'].recorded_by_tutor_ref is '{decision.recorded_by_tutor_ref}'; only the signed-in tutor "
                f"'{new.tutor.tutor_reference}' records decisions."
            )
        if decision.case_ref not in new.cases:
            raise ValueError(
                f"decisions['{key}'].case_ref is '{decision.case_ref}', which has no cases row; add cases['{decision.case_ref}']."
            )

    immutable = (
        "version_number",
        "case_ref",
        "learner_reference",
        "assignment_ref",
        "assignment_version_number",
        "roster_version_number",
        "submission_version_ref",
        "submission_received_at",
        "attachment_sha256",
        "outcome_code",
        "marks",
        "total_points_awarded",
        "max_points",
        "feedback",
        "recorded_at",
        "recorded_by_tutor_ref",
    )
    for key, previous in old.decisions.items():
        current = new.decisions.get(key)
        if current is None:
            raise ValueError(f"decisions['{key}'] was deleted; decision versions are append-only.")
        for field in immutable:
            if getattr(previous, field) != getattr(current, field):
                raise ValueError(
                    f"decisions['{key}'].{field} changed from {getattr(previous, field)!r} to "
                    f"{getattr(current, field)!r}; record a new decision version instead of editing history."
                )
    for key in old.events:
        if key not in new.events:
            raise ValueError(f"events['{key}'] was deleted; the audit trail is append-only.")


class GradingDesk:
    """The assigned tutor's assessment console."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- small helpers ---------------------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _tutor_ref(self) -> str:
        return self.config.tutor.tutor_reference

    def _check_not_future(self, value, field: str):
        parsed = _parse_instant(value, field)
        if parsed > _parse_instant(self.config.current_time, "current_time"):
            _refuse("FUTURE_EVIDENCE", f"{field} {value} is after the desk clock {self.config.current_time}.", field)
        return parsed

    def _governing_roster(self, learner_reference: str) -> Optional[RosterFactMirror]:
        rows = [r for r in self.config.rosters.values() if r.learner_reference == learner_reference]
        if not rows:
            return None
        rows.sort(key=lambda r: (r.version_number, _parse_instant(r.issued_at), r.term_code))
        return rows[-1]

    def _governing_extension(self, learner_reference: str, assignment_ref: str) -> Optional[ExtensionStandingMirror]:
        rows = [
            e
            for e in self.config.extensions.values()
            if e.learner_reference == learner_reference and e.assignment_ref == assignment_ref
        ]
        if not rows:
            return None
        rows.sort(key=lambda e: (_parse_instant(e.decided_at), e.extension_ref))
        return rows[-1]

    def _assignment_version(self, assignment_ref: str, version_number: int) -> Optional[AssignmentBasisMirror]:
        return self.config.assignments.get(f"{assignment_ref}:{version_number}")

    def _current_assignment_version(self, assignment_ref: str) -> Optional[AssignmentBasisMirror]:
        rows = [a for a in self.config.assignments.values() if a.assignment_ref == assignment_ref]
        if not rows:
            return None
        rows.sort(key=lambda a: a.version_number)
        return rows[-1]

    def _current_submission(self, learner_reference: str, assignment_ref: str) -> Optional[SubmissionReadMirror]:
        rows = [
            s
            for s in self.config.submissions.values()
            if s.learner_reference == learner_reference and s.assignment_ref == assignment_ref
        ]
        if not rows:
            return None
        rows.sort(key=lambda s: s.version_number)
        top = rows[-1]
        if top.withdrawn_at:
            return None
        return top

    def _recompute_current_flags(self, learner_reference: str, assignment_ref: str) -> None:
        """Set is_current from the same rule _current_submission uses; a withdrawn top promotes nothing."""
        current = self._current_submission(learner_reference, assignment_ref)
        current_ref = current.submission_version_ref if current is not None else None
        for row in self.config.submissions.values():
            if row.learner_reference != learner_reference or row.assignment_ref != assignment_ref:
                continue
            row.is_current = row.submission_version_ref == current_ref

    def _due_basis(self, learner_reference: str, assignment_ref: str):
        extension = self._governing_extension(learner_reference, assignment_ref)
        if extension is not None and extension.status == "APPROVED" and extension.new_due_at:
            return extension.new_due_at, "APPROVED_EXTENSION", extension.extension_ref
        basis = self._current_assignment_version(assignment_ref)
        if basis is None:
            return None, None, None
        return basis.due_at, "ASSIGNMENT_DUE", None

    def _within_window(self, submission: Optional[SubmissionReadMirror], due_basis_at: Optional[str]):
        if submission is None or due_basis_at is None:
            return None
        return _parse_instant(submission.received_at) <= _parse_instant(due_basis_at)

    def _case_ref(self, learner_reference: str, assignment_ref: str) -> str:
        return f"CASE-{assignment_ref}-{learner_reference}"

    def _chain(self, case_ref: str) -> List[AssessmentDecision]:
        rows = [d for d in self.config.decisions.values() if d.case_ref == case_ref]
        rows.sort(key=lambda d: d.version_number)
        return rows

    def _compute_standing(self, learner_reference: str, assignment_ref: str) -> dict:
        case_ref = self._case_ref(learner_reference, assignment_ref)
        chain = self._chain(case_ref)
        head = chain[-1] if chain else None
        if head is None:
            return {
                "stands": False,
                "code": None,
                "explanation": "No assessment decision has been recorded for this case.",
                "head": None,
                "chain": chain,
            }
        if head.status == "WITHDRAWN":
            return {
                "stands": False,
                "code": "WITHDRAWN",
                "explanation": f"{head.decision_ref} was withdrawn and never stands again.",
                "head": head,
                "chain": chain,
            }
        if head.status == "REOPENED":
            return {
                "stands": False,
                "code": "REOPENED",
                "explanation": f"{head.decision_ref} was reopened for re-assessment and no later decision stands.",
                "head": head,
                "chain": chain,
            }
        if head.status == "SUPERSEDED":
            return {
                "stands": False,
                "code": "SUPERSEDED_BY_NEW_DECISION",
                "explanation": f"{head.decision_ref} was superseded by {head.superseded_by_decision_ref}.",
                "head": head,
                "chain": chain,
            }
        current = self._current_submission(learner_reference, assignment_ref)
        if current is None:
            return {
                "stands": False,
                "code": "REPLACED_BY_NEW_SUBMISSION",
                "explanation": (
                    f"{head.decision_ref} cites {head.submission_version_ref}, but no submission version is current "
                    "for this learner and assignment."
                ),
                "head": head,
                "chain": chain,
            }
        if current.submission_version_ref != head.submission_version_ref:
            return {
                "stands": False,
                "code": "REPLACED_BY_NEW_SUBMISSION",
                "explanation": (
                    f"{head.decision_ref} cites {head.submission_version_ref} but "
                    f"{current.submission_version_ref} is now the current submission version."
                ),
                "head": head,
                "chain": chain,
            }
        basis = self._assignment_version(head.assignment_ref, head.assignment_version_number)
        if basis is None or basis.mirror_standing != "CURRENT" or basis.assignment_status != "PUBLISHED":
            return {
                "stands": False,
                "code": "ASSIGNMENT_BASIS_WITHDRAWN",
                "explanation": (
                    f"{head.decision_ref} cites assignment version {head.assignment_ref} v{head.assignment_version_number}, "
                    "which is no longer a current published marking basis."
                ),
                "head": head,
                "chain": chain,
            }
        roster = self._governing_roster(learner_reference)
        if (
            roster is None
            or roster.version_number != head.roster_version_number
            or roster.enrollment_status != "ACTIVE"
            or roster.tutor_reference != self._tutor_ref()
            or roster.identity_status != "ACTIVE"
        ):
            return {
                "stands": False,
                "code": "ROSTER_CHANGED",
                "explanation": (
                    f"{head.decision_ref} cites roster version {head.roster_version_number}, which no longer names "
                    f"{self._tutor_ref()} as tutor of record for an active enrollment."
                ),
                "head": head,
                "chain": chain,
            }
        return {
            "stands": True,
            "code": "STANDING",
            "explanation": f"{head.decision_ref} is the current recorded decision for this case.",
            "head": head,
            "chain": chain,
        }

    def _case_status_from(self, standing: dict) -> str:
        head = standing["head"]
        if head is None:
            return "AWAITING_ASSESSMENT"
        if head.status == "REOPENED":
            return "REOPENED"
        if standing["stands"]:
            return "DECISION_RECORDED"
        return "AWAITING_ASSESSMENT"

    def _case_status(self, learner_reference: str, assignment_ref: str) -> str:
        return self._case_status_from(self._compute_standing(learner_reference, assignment_ref))

    def _refresh_cases(self) -> None:
        for case in self.config.cases.values():
            standing = self._compute_standing(case.learner_reference, case.assignment_ref)
            head = standing["head"]
            case.case_status = self._case_status_from(standing)
            case.standing_decision_ref = head.decision_ref if standing["stands"] else None
            if head is not None and head.version_number > case.latest_decision_version:
                case.latest_decision_version = head.version_number
            roster = self._governing_roster(case.learner_reference)
            if roster is not None:
                case.roster_version_cited = roster.version_number
                case.section_reference = roster.section_reference

    def _append_event(self, event_type: str, subject_ref: str, learner_reference: Optional[str], detail: str) -> DecisionEvent:
        seq = self.config.event_seq
        while True:
            seq += 1
            ref = f"EVT-{seq:06d}"
            if ref not in self.config.events:
                break
        self.config.event_seq = seq
        event = DecisionEvent(
            event_ref=ref,
            event_type=event_type,
            occurred_at=self._now(),
            actor_tutor_ref=self._tutor_ref(),
            subject_ref=subject_ref,
            learner_reference=learner_reference,
            detail=detail,
        )
        self.config.events[ref] = event
        return event

    def _next_decision_ref(self) -> str:
        seq = self.config.decision_seq
        while True:
            seq += 1
            ref = f"DEC-2026-{seq:04d}"
            if ref not in self.config.decisions:
                break
        self.config.decision_seq = seq
        return ref

    def _ingest_event_ref(self, subject_ref: str) -> Optional[str]:
        refs = [
            e.event_ref
            for e in self.config.events.values()
            if e.subject_ref == subject_ref and e.event_type == "MIRROR_INGESTED"
        ]
        if not refs:
            return None
        refs.sort()
        return refs[-1]

    def _now_z(self) -> str:
        parsed = _parse_instant(self.config.current_time).astimezone(timezone.utc)
        if parsed.microsecond:
            return parsed.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return parsed.strftime("%Y-%m-%dT%H:%M:%SZ")

    def _parse_mark_inputs(self, marks, field: str = "marks") -> List[dict]:
        if not isinstance(marks, list):
            _refuse("INVALID_PARAMETER", f"{field} must be a list of mark objects.", field)
        out: List[dict] = []
        for idx, raw in enumerate(marks):
            if not isinstance(raw, dict):
                _refuse(
                    "INVALID_PARAMETER",
                    f"{field}[{idx}] must be an object with criterion_ref and points_awarded.",
                    field,
                )
            crit = raw.get("criterion_ref")
            if not isinstance(crit, str) or not crit.strip():
                _refuse("INVALID_PARAMETER", f"{field}[{idx}].criterion_ref must be a non-empty string.", "criterion_ref")
            pts = raw.get("points_awarded")
            if not _is_num(pts) or not math.isfinite(float(pts)):
                _refuse("INVALID_PARAMETER", f"{field}[{idx}].points_awarded must be a finite number.", "points_awarded")
            comment = raw.get("comment")
            if comment is not None and not isinstance(comment, str):
                _refuse("INVALID_PARAMETER", f"{field}[{idx}].comment must be a string or null.", "comment")
            out.append({"criterion_ref": crit, "points_awarded": float(pts), "comment": comment})
        return out

    def _mark_blockers(self, inputs: List[dict], basis: AssignmentBasisMirror) -> List[str]:
        expected = [c.criterion_ref for c in basis.rubric_criteria]
        refs = [m["criterion_ref"] for m in inputs]
        blockers: List[str] = []
        if len(refs) != len(expected) or len(set(refs)) != len(refs) or set(refs) != set(expected):
            blockers.append("MARK_SET_MISMATCH")
            return blockers
        by_ref = {c.criterion_ref: c for c in basis.rubric_criteria}
        for m in inputs:
            points = _dec(m["points_awarded"])
            if points < 0 or points > _dec(by_ref[m["criterion_ref"]].points):
                blockers.append("MARK_OUT_OF_RANGE")
                break
        return blockers

    def _build_marks(self, inputs: List[dict], basis: AssignmentBasisMirror) -> List[RubricMark]:
        by_ref = {m["criterion_ref"]: m for m in inputs}
        lines: List[RubricMark] = []
        for criterion in basis.rubric_criteria:
            supplied = by_ref[criterion.criterion_ref]
            lines.append(
                RubricMark(
                    criterion_ref=criterion.criterion_ref,
                    position=criterion.position,
                    description=criterion.description,
                    points_possible=float(criterion.points),
                    points_awarded=float(supplied["points_awarded"]),
                    comment=supplied["comment"],
                )
            )
        return lines

    def _rubric_total(self, basis: AssignmentBasisMirror) -> float:
        return float(sum((_dec(c.points) for c in basis.rubric_criteria), Decimal("0")))

    def _serialize_decision(self, decision: AssessmentDecision) -> dict:
        return {
            "decision_ref": decision.decision_ref,
            "version_number": decision.version_number,
            "case_ref": decision.case_ref,
            "learner_reference": decision.learner_reference,
            "assignment_ref": decision.assignment_ref,
            "assignment_version_number": decision.assignment_version_number,
            "roster_version_number": decision.roster_version_number,
            "extension_ref_used": decision.extension_ref_used,
            "due_basis_at": decision.due_basis_at,
            "submission_version_ref": decision.submission_version_ref,
            "submission_received_at": decision.submission_received_at,
            "attachment_sha256": decision.attachment_sha256,
            "within_approved_window": decision.within_approved_window,
            "outcome_code": decision.outcome_code,
            "marks": [
                {
                    "criterion_ref": m.criterion_ref,
                    "position": m.position,
                    "description": m.description,
                    "points_possible": _num(m.points_possible),
                    "points_awarded": _num(m.points_awarded),
                    "comment": m.comment,
                }
                for m in decision.marks
            ],
            "total_points_awarded": _num(decision.total_points_awarded),
            "max_points": _num(decision.max_points),
            "feedback": decision.feedback,
            "status": decision.status,
            "recorded_at": decision.recorded_at,
            "recorded_by_tutor_ref": decision.recorded_by_tutor_ref,
            "supersedes_decision_ref": decision.supersedes_decision_ref,
            "superseded_by_decision_ref": decision.superseded_by_decision_ref,
            "supersede_reason_code": decision.supersede_reason_code,
            "reopen_reason_code": decision.reopen_reason_code,
            "withdraw_reason_code": decision.withdraw_reason_code,
            "note": decision.note,
        }

    def _serialize_roster(self, roster: RosterFactMirror, event_ref: Optional[str]) -> dict:
        return {
            "learner_reference": roster.learner_reference,
            "learner_display_name": roster.learner_display_name,
            "version_number": roster.version_number,
            "term_code": roster.term_code,
            "section_reference": roster.section_reference,
            "enrollment_status": roster.enrollment_status,
            "tutor_reference": roster.tutor_reference,
            "effective_from": roster.effective_from,
            "issued_at": roster.issued_at,
            "identity_status": roster.identity_status,
            "merged_into_learner_reference": roster.merged_into_learner_reference,
            "is_governing": roster.is_governing,
            "recorded_at": roster.recorded_at,
            "event_ref": event_ref,
        }

    def _serialize_criteria(self, basis: AssignmentBasisMirror) -> List[dict]:
        return [
            {
                "criterion_ref": c.criterion_ref,
                "position": c.position,
                "description": c.description,
                "points": _num(c.points),
            }
            for c in basis.rubric_criteria
        ]

    def _serialize_assignment(self, basis: AssignmentBasisMirror, event_ref: Optional[str]) -> dict:
        return {
            "assignment_ref": basis.assignment_ref,
            "version_number": basis.version_number,
            "version_label": basis.version_label,
            "assignment_status": basis.assignment_status,
            "section_reference": basis.section_reference,
            "title": basis.title,
            "due_at": basis.due_at,
            "due_time_zone": basis.due_time_zone,
            "submission_window_open_at": basis.submission_window_open_at,
            "submission_window_close_at": basis.submission_window_close_at,
            "max_points": _num(basis.max_points),
            "grading_scheme": basis.grading_scheme,
            "rubric_criteria": self._serialize_criteria(basis),
            "attachments": [
                {
                    "file_name": a.file_name,
                    "content_type": a.content_type,
                    "byte_size": a.byte_size,
                    "sha256": a.sha256,
                }
                for a in basis.attachments
            ],
            "mirror_standing": basis.mirror_standing,
            "published_at": basis.published_at,
            "recorded_at": basis.recorded_at,
            "event_ref": event_ref,
        }

    def _serialize_extension(self, extension: ExtensionStandingMirror, event_ref: Optional[str]) -> dict:
        return {
            "extension_ref": extension.extension_ref,
            "learner_reference": extension.learner_reference,
            "assignment_ref": extension.assignment_ref,
            "status": extension.status,
            "original_due_at": extension.original_due_at,
            "new_due_at": extension.new_due_at,
            "decided_at": extension.decided_at,
            "decided_by_staff_ref": extension.decided_by_staff_ref,
            "is_governing": extension.is_governing,
            "recorded_at": extension.recorded_at,
            "event_ref": event_ref,
        }

    def _serialize_submission(self, submission: SubmissionReadMirror) -> dict:
        return {
            "submission_version_ref": submission.submission_version_ref,
            "version_number": submission.version_number,
            "learner_reference": submission.learner_reference,
            "assignment_ref": submission.assignment_ref,
            "assignment_version_number": submission.assignment_version_number,
            "received_at": submission.received_at,
            "received_at_local": submission.received_at_local,
            "late_status_at_receipt": submission.late_status_at_receipt,
            "attachment": {
                "file_name": submission.attachment.file_name,
                "content_type": submission.attachment.content_type,
                "byte_size": submission.attachment.byte_size,
                "sha256": submission.attachment.sha256,
            },
            "note_to_tutor": submission.note_to_tutor,
            "is_current": submission.is_current,
            "withdrawn_at": submission.withdrawn_at,
            "recorded_at": submission.recorded_at,
        }

    # -- desk context ---------------------------------------------------------------
    @tool
    @_guarded
    def get_desk_context(self) -> dict:
        """Read the signed-in tutor, term and sections, the desk clock and the closed code sets.

        Returns:
            dict: tutor (tutor_reference, display_name, term_code, section_references, time_zone),
            current_time as an ISO-8601 UTC instant, current_time_local as 'YYYY-MM-DD HH:MM TZ',
            and the closed catalogs outcome_codes, decision_statuses, reopen_reason_codes,
            withdraw_reason_codes, standing_codes, assignment_statuses, extension_statuses and
            submission_statuses. Never changes state.
        """
        tutor = self.config.tutor
        return {
            "tutor": {
                "tutor_reference": tutor.tutor_reference,
                "display_name": tutor.display_name,
                "term_code": tutor.term_code,
                "section_references": list(tutor.section_references),
                "time_zone": tutor.time_zone,
            },
            "current_time": self._now_z(),
            "current_time_local": _local_stamp(self.config.current_time),
            "outcome_codes": list(OUTCOME_CODES),
            "decision_statuses": list(DECISION_STATUSES),
            "reopen_reason_codes": list(REOPEN_REASON_CODES),
            "withdraw_reason_codes": list(WITHDRAW_REASON_CODES),
            "standing_codes": list(STANDING_CODES),
            "assignment_statuses": list(ASSIGNMENT_STATUSES),
            "extension_statuses": list(EXTENSION_STATUSES),
            "submission_statuses": list(SUBMISSION_STATUSES),
        }

    # -- roster mirror --------------------------------------------------------------
    @tool
    @_guarded
    def record_roster_version(
        self,
        learner_reference: str,
        learner_display_name: str,
        version_number: int,
        term_code: str,
        section_reference: str,
        enrollment_status: Literal["ACTIVE", "WITHDRAWN", "COMPLETED"],
        tutor_reference: str,
        effective_from: str,
        issued_at: str,
        identity_status: Literal["ACTIVE", "MERGED"],
        merged_into_learner_reference: Optional[str] = None,
    ) -> dict:
        """Mirror one RosterDesk roster version; the highest version for a learner and term governs.

        Args:
            learner_reference: RosterDesk learner reference, e.g. NS-2026-00417.
            learner_display_name: Learner display name as issued by RosterDesk.
            version_number: Roster version number, 1 or greater.
            term_code: Term code such as SUM-2026.
            section_reference: Section such as DATA-110-EN-01; must be one of this tutor's sections.
            enrollment_status: ACTIVE, WITHDRAWN or COMPLETED; only ACTIVE permits a new decision.
            tutor_reference: Tutor of record at this version; TUT-0042 authorizes this tutor.
            effective_from: UTC instant the version takes effect, e.g. 2026-07-06T04:00:00Z.
            issued_at: UTC instant RosterDesk issued the version; not after the desk clock.
            identity_status: ACTIVE, or MERGED when the reference was superseded.
            merged_into_learner_reference: Surviving reference when MERGED, otherwise null.

        Returns:
            dict: the stored mirror version with is_governing, recorded_at and the ingest event_ref;
            an identical re-send is a no-op returning the stored record.
        """
        learner_reference = _req_str(learner_reference, "learner_reference")
        learner_display_name = _req_str(learner_display_name, "learner_display_name")
        version_number = _req_int(version_number, "version_number", 1)
        term_code = _req_str(term_code, "term_code")
        section_reference = _req_str(section_reference, "section_reference")
        tutor_reference = _req_str(tutor_reference, "tutor_reference")
        merged = _opt_str(merged_into_learner_reference, "merged_into_learner_reference")
        if identity_status not in ("ACTIVE", "MERGED"):
            _refuse("INVALID_PARAMETER", f"identity_status must be ACTIVE or MERGED, not {identity_status!r}.", "identity_status")
        if enrollment_status not in ("ACTIVE", "WITHDRAWN", "COMPLETED"):
            _refuse(
                "INVALID_PARAMETER",
                f"enrollment_status must be ACTIVE, WITHDRAWN or COMPLETED, not {enrollment_status!r}.",
                "enrollment_status",
            )
        if identity_status == "MERGED" and not merged:
            _refuse(
                "INVALID_PARAMETER",
                "merged_into_learner_reference is required when identity_status is MERGED.",
                "merged_into_learner_reference",
            )
        if section_reference not in self.config.tutor.section_references:
            _refuse(
                "OUT_OF_SCOPE_SECTION",
                f"Section {section_reference} is not assigned to this tutor.",
                "section_reference",
            )
        _parse_instant(effective_from, "effective_from")
        self._check_not_future(effective_from, "effective_from")
        self._check_not_future(issued_at, "issued_at")

        key = f"{learner_reference}:{version_number}"
        stored = self.config.rosters.get(key)
        incoming = {
            "learner_display_name": learner_display_name,
            "term_code": term_code,
            "section_reference": section_reference,
            "enrollment_status": enrollment_status,
            "tutor_reference": tutor_reference,
            "effective_from": effective_from,
            "issued_at": issued_at,
            "identity_status": identity_status,
            "merged_into_learner_reference": merged,
        }
        if stored is not None:
            for field, value in incoming.items():
                if getattr(stored, field) != value:
                    _refuse(
                        "MIRROR_CONFLICT",
                        f"Roster version {version_number} for {learner_reference} is already mirrored with a different "
                        f"{field} ({getattr(stored, field)!r}); corrections must arrive as a new version_number.",
                        field,
                    )
            return self._serialize_roster(stored, self._ingest_event_ref(key))

        roster = RosterFactMirror(
            roster_key=key,
            learner_reference=learner_reference,
            learner_display_name=learner_display_name,
            version_number=version_number,
            term_code=term_code,
            section_reference=section_reference,
            enrollment_status=enrollment_status,
            tutor_reference=tutor_reference,
            effective_from=effective_from,
            issued_at=issued_at,
            identity_status=identity_status,
            merged_into_learner_reference=merged,
            is_governing=False,
            recorded_at=self._now_z(),
        )
        self.config.rosters[key] = roster
        peers = [r for r in self.config.rosters.values() if r.learner_reference == learner_reference and r.term_code == term_code]
        top = max(peers, key=lambda r: r.version_number).version_number
        for row in peers:
            row.is_governing = row.version_number == top
        event = self._append_event(
            "MIRROR_INGESTED", key, learner_reference, f"roster version {version_number} {enrollment_status}"
        )
        self._refresh_cases()
        return self._serialize_roster(roster, event.event_ref)

    # -- assignment mirror ----------------------------------------------------------
    @tool
    @_guarded
    def record_assignment_version(
        self,
        assignment_ref: str,
        version_number: int,
        version_label: str,
        assignment_status: Literal["DRAFT", "PUBLISHED", "CLOSED"],
        section_reference: str,
        title: str,
        due_at: str,
        due_time_zone: str,
        submission_window_open_at: str,
        submission_window_close_at: Optional[str],
        max_points: float,
        grading_scheme: Literal["PASS_FAIL", "PASS_FAIL_INCOMPLETE", "POINTS"],
        rubric_criteria: List[dict],
        attachments: List[dict],
        published_at: str,
    ) -> dict:
        """Mirror one AssignmentBoard version with its rubric and due instant; the highest version is CURRENT.

        Args:
            assignment_ref: Assignment identity, e.g. A3.
            version_number: Assignment version number, 1 or greater.
            version_label: Label such as A3-v1.
            assignment_status: DRAFT, PUBLISHED or CLOSED as held by AssignmentBoard.
            section_reference: Section such as DATA-110-EN-01; must be one of this tutor's sections.
            title: Assignment title, e.g. Cleaning a Public Dataset.
            due_at: UTC due instant, e.g. 2026-07-25T03:59:00Z.
            due_time_zone: IANA zone the due date was authored in; must be America/New_York.
            submission_window_open_at: UTC instant the submission window opens.
            submission_window_close_at: UTC instant the submission window closes.
            max_points: Total rubric points; must equal the sum of rubric_criteria points.
            grading_scheme: PASS_FAIL or POINTS as set by AssignmentBoard.
            rubric_criteria: Ordered lines {criterion_ref, position, description, points}; unique
                criterion_ref, integer position, points greater than zero.
            attachments: Published files {file_name, content_type, byte_size, sha256}; may be empty.
            published_at: UTC instant the version was published; not after the desk clock.

        Returns:
            dict: the stored mirror version with rubric_criteria, mirror_standing, recorded_at and the
            ingest event_ref; an identical re-send is a no-op returning the stored record.
        """
        assignment_ref = _req_str(assignment_ref, "assignment_ref")
        version_number = _req_int(version_number, "version_number", 1)
        version_label = _req_str(version_label, "version_label")
        section_reference = _req_str(section_reference, "section_reference")
        title = _req_str(title, "title")
        due_time_zone = _req_str(due_time_zone, "due_time_zone")
        if assignment_status not in ASSIGNMENT_STATUSES:
            _refuse(
                "INVALID_PARAMETER",
                f"assignment_status must be one of {', '.join(ASSIGNMENT_STATUSES)}.",
                "assignment_status",
            )
        if grading_scheme not in ("PASS_FAIL", "PASS_FAIL_INCOMPLETE", "POINTS"):
            _refuse("INVALID_PARAMETER", "grading_scheme must be PASS_FAIL, PASS_FAIL_INCOMPLETE or POINTS.", "grading_scheme")
        if section_reference not in self.config.tutor.section_references:
            _refuse(
                "OUT_OF_SCOPE_SECTION",
                f"Section {section_reference} is not assigned to this tutor.",
                "section_reference",
            )
        if due_time_zone != "America/New_York":
            _refuse("INVALID_PARAMETER", "due_time_zone must be America/New_York.", "due_time_zone")
        _parse_instant(due_at, "due_at")
        _parse_instant(submission_window_open_at, "submission_window_open_at")
        if submission_window_close_at is not None:
            _parse_instant(submission_window_close_at, "submission_window_close_at")
        self._check_not_future(published_at, "published_at")
        max_points = _req_num(max_points, "max_points", 0.000001)

        if not isinstance(rubric_criteria, list) or not rubric_criteria:
            _refuse("RUBRIC_TOTAL_MISMATCH", "rubric_criteria must be a non-empty list of rubric lines.", "rubric_criteria")
        criteria: List[RubricCriterion] = []
        seen: List[str] = []
        for idx, raw in enumerate(rubric_criteria):
            if not isinstance(raw, dict):
                _refuse("INVALID_PARAMETER", f"rubric_criteria[{idx}] must be an object.", "rubric_criteria")
            ref = raw.get("criterion_ref")
            if not isinstance(ref, str) or not ref.strip():
                _refuse("INVALID_PARAMETER", f"rubric_criteria[{idx}].criterion_ref must be a non-empty string.", "criterion_ref")
            if ref in seen:
                _refuse("INVALID_PARAMETER", f"rubric_criteria repeats criterion_ref {ref!r}.", "criterion_ref")
            seen.append(ref)
            position = raw.get("position")
            if not _is_int(position) or position < 1:
                _refuse("INVALID_PARAMETER", f"rubric_criteria[{idx}].position must be an integer of at least 1.", "position")
            description = raw.get("description")
            if not isinstance(description, str) or not description.strip():
                _refuse("INVALID_PARAMETER", f"rubric_criteria[{idx}].description must be a non-empty string.", "description")
            points = raw.get("points")
            if not _is_num(points) or not math.isfinite(float(points)) or _dec(points) <= 0:
                _refuse("INVALID_PARAMETER", f"rubric_criteria[{idx}].points must be a number greater than zero.", "points")
            criteria.append(
                RubricCriterion(
                    criterion_ref=ref, position=position, description=description, points=float(points)
                )
            )
        criteria.sort(key=lambda c: c.position)
        rubric_total = sum((_dec(c.points) for c in criteria), Decimal("0"))
        if rubric_total != _dec(max_points):
            _refuse(
                "RUBRIC_TOTAL_MISMATCH",
                f"Rubric criteria points sum to {_num(float(rubric_total))} but max_points is {_num(max_points)}.",
                "rubric_criteria",
            )

        if not isinstance(attachments, list):
            _refuse("INVALID_PARAMETER", "attachments must be a list of published files.", "attachments")
        files: List[AssignmentAttachment] = []
        for idx, raw in enumerate(attachments):
            if not isinstance(raw, dict):
                _refuse("INVALID_PARAMETER", f"attachments[{idx}] must be an object.", "attachments")
            try:
                files.append(
                    AssignmentAttachment(
                        file_name=raw.get("file_name"),
                        content_type=raw.get("content_type"),
                        byte_size=raw.get("byte_size"),
                        sha256=raw.get("sha256"),
                    )
                )
            except Exception:
                _refuse(
                    "INVALID_PARAMETER",
                    f"attachments[{idx}] needs file_name, content_type, an integer byte_size and a 64-character "
                    "lowercase hex sha256.",
                    "attachments",
                )

        key = f"{assignment_ref}:{version_number}"
        stored = self.config.assignments.get(key)
        incoming = {
            "version_label": version_label,
            "assignment_status": assignment_status,
            "section_reference": section_reference,
            "title": title,
            "due_at": due_at,
            "due_time_zone": due_time_zone,
            "submission_window_open_at": submission_window_open_at,
            "submission_window_close_at": submission_window_close_at,
            "max_points": float(max_points),
            "grading_scheme": grading_scheme,
            "rubric_criteria": criteria,
            "attachments": files,
            "published_at": published_at,
        }
        if stored is not None:
            for field, value in incoming.items():
                if getattr(stored, field) != value:
                    _refuse(
                        "MIRROR_CONFLICT",
                        f"Assignment version {key} is already mirrored with a different {field}; corrections must "
                        "arrive as a new version_number.",
                        field,
                    )
            return self._serialize_assignment(stored, self._ingest_event_ref(key))

        basis = AssignmentBasisMirror(
            assignment_version_key=key,
            assignment_ref=assignment_ref,
            version_number=version_number,
            version_label=version_label,
            assignment_status=assignment_status,
            section_reference=section_reference,
            title=title,
            due_at=due_at,
            due_time_zone=due_time_zone,
            submission_window_open_at=submission_window_open_at,
            submission_window_close_at=submission_window_close_at,
            max_points=float(max_points),
            grading_scheme=grading_scheme,
            rubric_criteria=criteria,
            attachments=files,
            published_at=published_at,
            mirror_standing="CURRENT",
            recorded_at=self._now_z(),
        )
        self.config.assignments[key] = basis
        peers = [a for a in self.config.assignments.values() if a.assignment_ref == assignment_ref]
        top = max(peers, key=lambda a: a.version_number).version_number
        for row in peers:
            row.mirror_standing = "CURRENT" if row.version_number == top else "SUPERSEDED_BY_VERSION"
        event = self._append_event(
            "MIRROR_INGESTED", key, None, f"assignment {assignment_ref} version {version_number} {assignment_status}"
        )
        self._refresh_cases()
        return self._serialize_assignment(basis, event.event_ref)

    # -- extension mirror -----------------------------------------------------------
    @tool
    @_guarded
    def record_extension_decision(
        self,
        extension_ref: str,
        learner_reference: str,
        assignment_ref: str,
        status: Literal["REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"],
        original_due_at: str,
        decided_at: str,
        decided_by_staff_ref: str,
        new_due_at: Optional[str] = None,
    ) -> dict:
        """Mirror one ExtensionDesk decision; the newest decision for a learner and assignment governs.

        Args:
            extension_ref: ExtensionDesk reference, e.g. EXT-2026-0311.
            learner_reference: Roster reference the extension applies to; must already be mirrored.
            assignment_ref: Assignment reference the extension applies to; must already be mirrored.
            status: REQUESTED, APPROVED, DECLINED or WITHDRAWN; only APPROVED moves the due basis.
            original_due_at: UTC due instant before the extension.
            decided_at: UTC instant the course administrator decided; not after the desk clock.
            decided_by_staff_ref: Staff reference of the deciding course administrator.
            new_due_at: UTC extended due instant, required for APPROVED and null otherwise.

        Returns:
            dict: the stored mirror decision with is_governing, recorded_at and the ingest event_ref;
            an identical re-send is a no-op returning the stored record.
        """
        extension_ref = _req_str(extension_ref, "extension_ref")
        learner_reference = _req_str(learner_reference, "learner_reference")
        assignment_ref = _req_str(assignment_ref, "assignment_ref")
        decided_by_staff_ref = _req_str(decided_by_staff_ref, "decided_by_staff_ref")
        new_due_at = _opt_str(new_due_at, "new_due_at")
        if status not in EXTENSION_STATUSES:
            _refuse(
                "INVALID_PARAMETER",
                f"status must be one of {', '.join(EXTENSION_STATUSES)}.",
                "status",
            )
        roster = self._governing_roster(learner_reference)
        if roster is None or roster.section_reference not in self.config.tutor.section_references:
            _refuse(
                "UNKNOWN_SUBJECT",
                f"No governing roster version for {learner_reference} is mirrored in this tutor's sections.",
                "learner_reference",
            )
        if not any(a.assignment_ref == assignment_ref for a in self.config.assignments.values()):
            _refuse(
                "UNKNOWN_SUBJECT",
                f"Assignment {assignment_ref} has no mirrored version; mirror it before its extension decisions.",
                "assignment_ref",
            )
        _parse_instant(original_due_at, "original_due_at")
        self._check_not_future(decided_at, "decided_at")
        if status == "APPROVED":
            if not new_due_at:
                _refuse(
                    "INVALID_EXTENSION_DECISION",
                    "new_due_at must be supplied for an APPROVED extension and must be later than original_due_at.",
                    "new_due_at",
                )
            if _parse_instant(new_due_at, "new_due_at") <= _parse_instant(original_due_at, "original_due_at"):
                _refuse(
                    "INVALID_EXTENSION_DECISION",
                    "new_due_at must be later than original_due_at for an APPROVED extension.",
                    "new_due_at",
                )
        elif new_due_at is not None:
            _refuse(
                "INVALID_EXTENSION_DECISION",
                f"new_due_at must be null when status is {status}.",
                "new_due_at",
            )

        incoming = {
            "learner_reference": learner_reference,
            "assignment_ref": assignment_ref,
            "status": status,
            "original_due_at": original_due_at,
            "new_due_at": new_due_at,
            "decided_at": decided_at,
            "decided_by_staff_ref": decided_by_staff_ref,
        }
        stored = self.config.extensions.get(extension_ref)
        if stored is not None:
            for field, value in incoming.items():
                if getattr(stored, field) != value:
                    _refuse(
                        "MIRROR_CONFLICT",
                        f"Extension {extension_ref} is already mirrored with a different {field}; corrections must "
                        "arrive as a new extension decision.",
                        field,
                    )
            return self._serialize_extension(stored, self._ingest_event_ref(extension_ref))

        extension = ExtensionStandingMirror(
            extension_ref=extension_ref,
            learner_reference=learner_reference,
            assignment_ref=assignment_ref,
            status=status,
            original_due_at=original_due_at,
            new_due_at=new_due_at,
            decided_at=decided_at,
            decided_by_staff_ref=decided_by_staff_ref,
            is_governing=False,
            recorded_at=self._now_z(),
        )
        self.config.extensions[extension_ref] = extension
        peers = [
            e
            for e in self.config.extensions.values()
            if e.learner_reference == learner_reference and e.assignment_ref == assignment_ref
        ]
        top = max(peers, key=lambda e: (_parse_instant(e.decided_at), e.extension_ref))
        for row in peers:
            row.is_governing = row.extension_ref == top.extension_ref
        event = self._append_event(
            "MIRROR_INGESTED", extension_ref, learner_reference, f"extension {extension_ref} {status}"
        )
        self._refresh_cases()
        return self._serialize_extension(extension, event.event_ref)

    # -- submission mirror ----------------------------------------------------------
    @tool
    @_guarded
    def record_submission_version(
        self,
        submission_version_ref: str,
        version_number: int,
        learner_reference: str,
        assignment_ref: str,
        assignment_version_number: int,
        received_at: str,
        received_at_local: str,
        late_status_at_receipt: Literal["RECEIVED", "LATE"],
        attachment: dict,
        note_to_tutor: Optional[str] = None,
        withdrawn_at: Optional[str] = None,
    ) -> dict:
        """Mirror one HandInBox submission version; the highest version becomes current unless it is withdrawn.

        Args:
            submission_version_ref: HandInBox submission version reference, e.g. S-2026-0719-v3.
            version_number: Submission version number, 1 or greater.
            learner_reference: Roster reference of the submitting learner; must already be mirrored.
            assignment_ref: Assignment the work was handed in against; must already be mirrored.
            assignment_version_number: Assignment version the learner handed in against.
            received_at: UTC receipt instant server-stamped by HandInBox; not after the desk clock.
            received_at_local: Receipt instant as HandInBox renders it in America/New_York.
            late_status_at_receipt: RECEIVED or LATE as labelled by HandInBox at receipt.
            attachment: {file_name, content_type, byte_size, sha256}; sha256 is 64 lowercase hex characters.
            note_to_tutor: Learner note handed in with the version, or null.
            withdrawn_at: UTC instant HandInBox withdrew this version, or null when it stands. Withdrawing
                the highest version promotes nothing, leaving the case without a current submission.

        Returns:
            dict: the stored submission version with is_current, recorded_at and the ingest event_ref plus
            the recomputed case_status; a newer current version makes an existing decision stop standing.
        """
        submission_version_ref = _req_str(submission_version_ref, "submission_version_ref")
        learner_reference = _req_str(learner_reference, "learner_reference")
        assignment_ref = _req_str(assignment_ref, "assignment_ref")
        version_number = _req_int(version_number, "version_number", 1)
        assignment_version_number = _req_int(assignment_version_number, "assignment_version_number", 1)
        received_at_local = _req_str(received_at_local, "received_at_local")
        note_to_tutor = _opt_str(note_to_tutor, "note_to_tutor")
        withdrawn_at = _opt_str(withdrawn_at, "withdrawn_at")
        if late_status_at_receipt not in ("RECEIVED", "LATE"):
            _refuse(
                "INVALID_PARAMETER",
                "late_status_at_receipt must be RECEIVED or LATE.",
                "late_status_at_receipt",
            )
        roster = self._governing_roster(learner_reference)
        if roster is None or roster.section_reference not in self.config.tutor.section_references:
            _refuse(
                "UNKNOWN_SUBJECT",
                f"No governing roster version for {learner_reference} is mirrored in this tutor's sections.",
                "learner_reference",
            )
        if self._assignment_version(assignment_ref, assignment_version_number) is None:
            _refuse(
                "UNKNOWN_SUBJECT",
                f"Assignment version {assignment_ref}:{assignment_version_number} is not mirrored.",
                "assignment_version_number",
            )
        self._check_not_future(received_at, "received_at")
        if withdrawn_at is not None:
            self._check_not_future(withdrawn_at, "withdrawn_at")
        if not isinstance(attachment, dict):
            _refuse("INVALID_PARAMETER", "attachment must be an object.", "attachment")
        try:
            file = SubmissionAttachment(
                file_name=attachment.get("file_name"),
                content_type=attachment.get("content_type"),
                byte_size=attachment.get("byte_size"),
                sha256=attachment.get("sha256"),
            )
        except Exception:
            _refuse(
                "INVALID_PARAMETER",
                "attachment needs file_name, content_type, an integer byte_size and a 64-character lowercase hex "
                "sha256.",
                "attachment",
            )

        incoming = {
            "version_number": version_number,
            "learner_reference": learner_reference,
            "assignment_ref": assignment_ref,
            "assignment_version_number": assignment_version_number,
            "received_at": received_at,
            "received_at_local": received_at_local,
            "late_status_at_receipt": late_status_at_receipt,
            "attachment": file,
            "note_to_tutor": note_to_tutor,
            "withdrawn_at": withdrawn_at,
        }
        stored = self.config.submissions.get(submission_version_ref)
        if stored is not None:
            differences = [f for f, v in incoming.items() if getattr(stored, f) != v]
            if differences == ["withdrawn_at"] and stored.withdrawn_at is None and withdrawn_at is not None:
                stored.withdrawn_at = withdrawn_at
                self._recompute_current_flags(learner_reference, assignment_ref)
                event = self._append_event(
                    "MIRROR_INGESTED",
                    submission_version_ref,
                    learner_reference,
                    f"submission {submission_version_ref} withdrawn",
                )
                self._refresh_cases()
                return dict(
                    self._serialize_submission(stored),
                    event_ref=event.event_ref,
                    case_status=self._case_status(learner_reference, assignment_ref),
                )
            if differences:
                field = differences[0]
                _refuse(
                    "MIRROR_CONFLICT",
                    f"{submission_version_ref} is already mirrored with a different {field}; corrections must "
                    "arrive as HandInBox's own new version or withdrawal.",
                    field,
                )
            return dict(
                self._serialize_submission(stored),
                event_ref=self._ingest_event_ref(submission_version_ref),
                case_status=self._case_status(learner_reference, assignment_ref),
            )

        submission = SubmissionReadMirror(
            submission_version_ref=submission_version_ref,
            version_number=version_number,
            learner_reference=learner_reference,
            assignment_ref=assignment_ref,
            assignment_version_number=assignment_version_number,
            received_at=received_at,
            received_at_local=received_at_local,
            late_status_at_receipt=late_status_at_receipt,
            attachment=file,
            note_to_tutor=note_to_tutor,
            is_current=False,
            withdrawn_at=withdrawn_at,
            recorded_at=self._now_z(),
        )
        self.config.submissions[submission_version_ref] = submission
        self._recompute_current_flags(learner_reference, assignment_ref)
        event = self._append_event(
            "MIRROR_INGESTED", submission_version_ref, learner_reference, f"submission {submission_version_ref} v{version_number}"
        )
        self._refresh_cases()
        return dict(
            self._serialize_submission(submission),
            event_ref=event.event_ref,
            case_status=self._case_status(learner_reference, assignment_ref),
        )

    # -- queue ----------------------------------------------------------------------
    @tool
    @_guarded
    def list_grading_queue(
        self,
        section_reference: str,
        assignment_ref: Optional[str] = None,
        status: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """List the learners in one of this tutor's sections with their current work and decision standing.

        Args:
            section_reference: Section to list, e.g. DATA-110-EN-01; must be one of this tutor's sections.
            assignment_ref: Restrict to one assignment; omit for every assignment mirrored to the section.
            status: AWAITING_ASSESSMENT, DECISION_RECORDED, REOPENED, WITHDRAWN or STANDING; omit for all.
            page: 1-based page number, default 1.
            per_page: Rows per page, 1 to 100, default 25.

        Returns:
            dict: section_reference, page, per_page, total and rows; each row carries case_ref, learner,
            assignment_ref, case_status, the current submission with receipt and lateness, the computed
            due_basis_at and within_approved_window, and the standing decision ref, version, outcome and
            standing_code computed from current mirrors.
        """
        section_reference = _req_str(section_reference, "section_reference")
        assignment_ref = _opt_str(assignment_ref, "assignment_ref")
        status = _opt_str(status, "status")
        if section_reference not in self.config.tutor.section_references:
            _refuse(
                "OUT_OF_SCOPE_SECTION",
                f"Section {section_reference} is not assigned to this tutor.",
                "section_reference",
            )
        allowed = ["AWAITING_ASSESSMENT", "DECISION_RECORDED", "REOPENED", "WITHDRAWN", "STANDING"]
        if status is not None and status not in allowed:
            _refuse(
                "INVALID_PARAMETER",
                f"status must be one of {', '.join(allowed)}.",
                "status",
            )
        page, per_page = self._paging(page, per_page)

        rows: List[dict] = []
        rosters = [
            r
            for r in self.config.rosters.values()
            if r.is_governing
            and r.section_reference == section_reference
            and r.tutor_reference == self._tutor_ref()
            and r.enrollment_status == "ACTIVE"
        ]
        rosters.sort(key=lambda r: r.learner_reference)
        for roster in rosters:
            refs = sorted(
                {
                    a.assignment_ref
                    for a in self.config.assignments.values()
                    if a.section_reference == section_reference
                    and (assignment_ref is None or a.assignment_ref == assignment_ref)
                }
            )
            for ref in refs:
                submissions = [
                    s
                    for s in self.config.submissions.values()
                    if s.learner_reference == roster.learner_reference and s.assignment_ref == ref
                ]
                if not submissions:
                    continue
                current = self._current_submission(roster.learner_reference, ref)
                standing = self._compute_standing(roster.learner_reference, ref)
                head = standing["head"]
                due_basis_at, _source, _ext = self._due_basis(roster.learner_reference, ref)
                row = {
                    "case_ref": self._case_ref(roster.learner_reference, ref),
                    "learner_reference": roster.learner_reference,
                    "learner_display_name": roster.learner_display_name,
                    "assignment_ref": ref,
                    "case_status": self._case_status_from(standing),
                    "submission_version_ref": current.submission_version_ref if current else None,
                    "received_at": current.received_at if current else None,
                    "received_at_local": current.received_at_local if current else None,
                    "late_status_at_receipt": current.late_status_at_receipt if current else None,
                    "due_basis_at": due_basis_at,
                    "within_approved_window": self._within_window(current, due_basis_at),
                    "standing_decision_ref": head.decision_ref if standing["stands"] else None,
                    "standing_decision_version": head.version_number if standing["stands"] else None,
                    "outcome_code": head.outcome_code if standing["stands"] else None,
                    "standing_code": standing["code"],
                }
                if status == "STANDING":
                    keep = standing["stands"]
                elif status == "WITHDRAWN":
                    keep = standing["code"] == "WITHDRAWN"
                elif status is not None:
                    keep = row["case_status"] == status
                else:
                    keep = True
                if keep:
                    rows.append(row)

        rows.sort(key=lambda r: (r["learner_reference"], r["assignment_ref"]))
        total = len(rows)
        start = (page - 1) * per_page
        return {
            "section_reference": section_reference,
            "page": page,
            "per_page": per_page,
            "total": total,
            "rows": rows[start : start + per_page],
        }

    def _paging(self, page: Optional[int], per_page: Optional[int]):
        if page is None:
            page = 1
        if per_page is None:
            per_page = 25
        if not _is_int(page) or page < 1:
            _refuse("INVALID_PARAMETER", "page must be an integer of at least 1.", "page")
        if not _is_int(per_page) or per_page < 1 or per_page > 100:
            _refuse("INVALID_PARAMETER", "per_page must be between 1 and 100.", "per_page")
        return page, per_page

    def _subject(self, learner_reference: str, assignment_ref: str):
        roster = self._governing_roster(learner_reference)
        if roster is None or roster.section_reference not in self.config.tutor.section_references:
            _refuse(
                "UNKNOWN_LEARNER",
                f"No governing roster version for {learner_reference} is mirrored in this tutor's sections.",
                "learner_reference",
            )
        basis = self._current_assignment_version(assignment_ref)
        return roster, basis

    def _basis_blockers(self, roster, basis, current) -> List[str]:
        blockers: List[str] = []
        if roster.tutor_reference != self._tutor_ref():
            blockers.append("TUTOR_NOT_OF_RECORD")
        if roster.enrollment_status != "ACTIVE":
            blockers.append("ENROLLMENT_NOT_ACTIVE")
        if roster.identity_status != "ACTIVE":
            blockers.append("LEARNER_REFERENCE_SUPERSEDED")
        if basis is None or basis.mirror_standing != "CURRENT" or basis.assignment_status != "PUBLISHED":
            blockers.append("ASSIGNMENT_NOT_CITABLE")
        if current is None:
            blockers.append("NO_CURRENT_SUBMISSION")
        elif basis is not None and current.assignment_version_number != basis.version_number:
            blockers.append("SUBMISSION_ASSIGNMENT_VERSION_MISMATCH")
        return blockers

    # -- case read ------------------------------------------------------------------
    @tool
    @_guarded
    def get_grading_case(self, learner_reference: str, assignment_ref: str) -> dict:
        """Assemble one learner-by-assignment case: roster authority, marking basis, extension, work and chain.

        Args:
            learner_reference: Roster reference of the learner, e.g. NS-2026-00417.
            assignment_ref: Assignment reference, e.g. A3.

        Returns:
            dict: case (case_ref, case_status, roster_version_cited, latest_decision_version,
            standing_decision_ref), learner, assignment_basis with rubric_criteria, extension_standing,
            due_basis (due_basis_at, due_basis_source, due_basis_local), current_submission with its
            attachment digest, submission_history, decisions chain, blockers and can_record_new_decision.
        """
        learner_reference = _req_str(learner_reference, "learner_reference")
        assignment_ref = _req_str(assignment_ref, "assignment_ref")
        roster, basis = self._subject(learner_reference, assignment_ref)
        case_ref = self._case_ref(learner_reference, assignment_ref)
        standing = self._compute_standing(learner_reference, assignment_ref)
        head = standing["head"]
        chain = standing["chain"]
        current = self._current_submission(learner_reference, assignment_ref)
        due_basis_at, due_source, _ext = self._due_basis(learner_reference, assignment_ref)
        extension = self._governing_extension(learner_reference, assignment_ref)
        blockers = self._basis_blockers(roster, basis, current)

        history = [
            s
            for s in self.config.submissions.values()
            if s.learner_reference == learner_reference and s.assignment_ref == assignment_ref
        ]
        history.sort(key=lambda s: s.version_number)

        return {
            "case": {
                "case_ref": case_ref,
                "case_status": self._case_status_from(standing),
                "roster_version_cited": roster.version_number,
                "latest_decision_version": head.version_number if head else 0,
                "standing_decision_ref": head.decision_ref if standing["stands"] else None,
            },
            "learner": {
                "learner_reference": roster.learner_reference,
                "learner_display_name": roster.learner_display_name,
                "roster_version_number": roster.version_number,
                "enrollment_status": roster.enrollment_status,
                "section_reference": roster.section_reference,
                "tutor_reference": roster.tutor_reference,
                "identity_status": roster.identity_status,
                "merged_into_learner_reference": roster.merged_into_learner_reference,
            },
            "assignment_basis": None
            if basis is None
            else {
                "assignment_ref": basis.assignment_ref,
                "version_number": basis.version_number,
                "version_label": basis.version_label,
                "assignment_status": basis.assignment_status,
                "mirror_standing": basis.mirror_standing,
                "title": basis.title,
                "due_at": basis.due_at,
                "due_at_local": _local_short(basis.due_at),
                "max_points": _num(basis.max_points),
                "grading_scheme": basis.grading_scheme,
                "rubric_criteria": self._serialize_criteria(basis),
            },
            "extension_standing": None
            if extension is None
            else {
                "extension_ref": extension.extension_ref,
                "status": extension.status,
                "original_due_at": extension.original_due_at,
                "new_due_at": extension.new_due_at,
                "decided_at": extension.decided_at,
            },
            "due_basis": {
                "due_basis_at": due_basis_at,
                "due_basis_source": due_source,
                "due_basis_local": _local_short(due_basis_at) if due_basis_at else None,
            },
            "current_submission": None
            if current is None
            else {
                "submission_version_ref": current.submission_version_ref,
                "version_number": current.version_number,
                "received_at": current.received_at,
                "received_at_local": current.received_at_local,
                "late_status_at_receipt": current.late_status_at_receipt,
                "attachment": {
                    "file_name": current.attachment.file_name,
                    "content_type": current.attachment.content_type,
                    "byte_size": current.attachment.byte_size,
                    "sha256": current.attachment.sha256,
                },
                "note_to_tutor": current.note_to_tutor,
                "within_approved_window": self._within_window(current, due_basis_at),
            },
            "submission_history": [
                {
                    "submission_version_ref": s.submission_version_ref,
                    "version_number": s.version_number,
                    "received_at": s.received_at,
                    "withdrawn_at": s.withdrawn_at,
                    "is_current": s.is_current,
                }
                for s in history
            ],
            "decisions": [
                {
                    "decision_ref": d.decision_ref,
                    "version_number": d.version_number,
                    "status": d.status,
                    "outcome_code": d.outcome_code,
                    "submission_version_ref": d.submission_version_ref,
                    "recorded_at": d.recorded_at,
                }
                for d in chain
            ],
            "blockers": blockers,
            "can_record_new_decision": not blockers,
        }

    # -- readiness ------------------------------------------------------------------
    @tool
    @_guarded
    def check_assessment_readiness(
        self,
        learner_reference: str,
        assignment_ref: str,
        submission_version_ref: str,
        outcome_code: Literal["PASS", "FAIL", "INCOMPLETE"],
        marks: List[dict],
        stated_total_points: Optional[float] = None,
    ) -> dict:
        """Validate a proposed submission version, outcome and mark set without writing anything.

        Args:
            learner_reference: Roster reference of the learner.
            assignment_ref: Assignment reference.
            submission_version_ref: Submission version the tutor intends to assess.
            outcome_code: PASS, FAIL or INCOMPLETE.
            marks: Proposed marks {criterion_ref, points_awarded, comment}; the criterion set must equal
                the cited version's rubric and each award must lie within 0..points_possible.
            stated_total_points: Total the tutor believes he awarded; compared with the sum when supplied.

        Returns:
            dict: ready plus blockers, the submission_version_ref checked, current_submission_version_ref,
            the computed due_basis_at and within_approved_window, computed_total_points_awarded, max_points,
            would_supersede_decision_ref and next_decision_version. Advisory only; recording re-checks all.
        """
        learner_reference = _req_str(learner_reference, "learner_reference")
        assignment_ref = _req_str(assignment_ref, "assignment_ref")
        submission_version_ref = _req_str(submission_version_ref, "submission_version_ref")
        if outcome_code not in OUTCOME_CODES:
            _refuse("INVALID_PARAMETER", f"outcome_code must be one of {', '.join(OUTCOME_CODES)}.", "outcome_code")
        if stated_total_points is not None:
            stated_total_points = _req_num(stated_total_points, "stated_total_points")
        inputs = self._parse_mark_inputs(marks)
        roster, basis = self._subject(learner_reference, assignment_ref)
        current = self._current_submission(learner_reference, assignment_ref)
        blockers = self._basis_blockers(roster, basis, current)

        submission = self.config.submissions.get(submission_version_ref)
        if submission is None or submission.learner_reference != learner_reference or submission.assignment_ref != assignment_ref:
            blockers.append("SUBMISSION_NOT_CURRENT")
        elif current is None or current.submission_version_ref != submission_version_ref:
            blockers.append("SUBMISSION_NOT_CURRENT")

        total = 0.0
        if basis is not None:
            blockers.extend(self._mark_blockers(inputs, basis))
            total = float(sum((_dec(m["points_awarded"]) for m in inputs), Decimal("0")))
            if stated_total_points is not None and _dec(stated_total_points) != _dec(total):
                blockers.append("TOTAL_MISMATCH")

        standing = self._compute_standing(learner_reference, assignment_ref)
        head = standing["head"]
        due_basis_at, _source, _ext = self._due_basis(learner_reference, assignment_ref)
        return {
            "ready": not blockers,
            "blockers": blockers,
            "submission_version_ref": submission_version_ref,
            "current_submission_version_ref": current.submission_version_ref if current else None,
            "due_basis_at": due_basis_at,
            "within_approved_window": self._within_window(submission, due_basis_at),
            "computed_total_points_awarded": _num(total),
            "max_points": _num(self._rubric_total(basis)) if basis is not None else None,
            "would_supersede_decision_ref": head.decision_ref if head is not None else None,
            "next_decision_version": (head.version_number + 1) if head is not None else 1,
        }

    # -- drafts ---------------------------------------------------------------------
    @tool
    @_guarded
    def save_decision_draft(
        self,
        learner_reference: str,
        assignment_ref: str,
        submission_version_ref: str,
        outcome_code: Literal["PASS", "FAIL", "INCOMPLETE"],
        marks: List[dict],
        feedback: Optional[str] = None,
    ) -> dict:
        """Save the tutor's unsent working marks, outcome, feedback and pinned submission version for one case.

        Args:
            learner_reference: Roster reference of the learner.
            assignment_ref: Assignment reference.
            submission_version_ref: Mirrored submission version the tutor pinned for this draft.
            outcome_code: PASS, FAIL or INCOMPLETE.
            marks: Working marks {criterion_ref, points_awarded, comment}; not validated against the rubric.
            feedback: Feedback text as drafted, or null.

        Returns:
            dict: draft_status SAVED, case_ref, the pinned submission_version_ref, outcome_code, marks,
            feedback and saved_at. The draft consumes no decision version and is never peer-visible.
        """
        learner_reference = _req_str(learner_reference, "learner_reference")
        assignment_ref = _req_str(assignment_ref, "assignment_ref")
        submission_version_ref = _req_str(submission_version_ref, "submission_version_ref")
        if outcome_code not in OUTCOME_CODES:
            _refuse("INVALID_PARAMETER", f"outcome_code must be one of {', '.join(OUTCOME_CODES)}.", "outcome_code")
        feedback = _opt_str(feedback, "feedback")
        inputs = self._parse_mark_inputs(marks)
        self._subject(learner_reference, assignment_ref)
        submission = self.config.submissions.get(submission_version_ref)
        if submission is None or submission.learner_reference != learner_reference or submission.assignment_ref != assignment_ref:
            _refuse(
                "UNKNOWN_SUBMISSION_VERSION",
                f"{submission_version_ref} is not a mirrored submission version for {learner_reference} on {assignment_ref}.",
                "submission_version_ref",
            )
        case_ref = self._case_ref(learner_reference, assignment_ref)
        draft = DecisionDraft(
            case_ref=case_ref,
            submission_version_ref=submission_version_ref,
            outcome_code=outcome_code,
            marks=[
                DraftMark(
                    criterion_ref=m["criterion_ref"], points_awarded=m["points_awarded"], comment=m["comment"]
                )
                for m in inputs
            ],
            feedback=feedback,
            saved_at=self._now_z(),
        )
        self.config.drafts[case_ref] = draft
        return {
            "draft_status": "SAVED",
            "case_ref": case_ref,
            "submission_version_ref": draft.submission_version_ref,
            "outcome_code": draft.outcome_code,
            "marks": [
                {
                    "criterion_ref": m.criterion_ref,
                    "points_awarded": _num(m.points_awarded),
                    "comment": m.comment,
                }
                for m in draft.marks
            ],
            "feedback": draft.feedback,
            "saved_at": draft.saved_at,
        }

    @tool
    @_guarded
    def discard_decision_draft(self, learner_reference: str, assignment_ref: str) -> dict:
        """Throw away the unsent draft for one case, consuming no decision version.

        Args:
            learner_reference: Roster reference of the learner.
            assignment_ref: Assignment reference.

        Returns:
            dict: draft_status DISCARDED, case_ref, discarded_at and the DRAFT_DISCARDED event_ref. No
            decision, mark or peer-visible state changes.
        """
        learner_reference = _req_str(learner_reference, "learner_reference")
        assignment_ref = _req_str(assignment_ref, "assignment_ref")
        case_ref = self._case_ref(learner_reference, assignment_ref)
        if case_ref not in self.config.drafts:
            _refuse(
                "NO_DRAFT",
                f"No decision draft exists for {learner_reference} on {assignment_ref}.",
                "learner_reference",
            )
        del self.config.drafts[case_ref]
        event = self._append_event("DRAFT_DISCARDED", case_ref, learner_reference, "draft discarded")
        return {
            "draft_status": "DISCARDED",
            "case_ref": case_ref,
            "discarded_at": self._now_z(),
            "event_ref": event.event_ref,
        }

    # -- record decision ------------------------------------------------------------
    @tool
    @_guarded
    def record_assessment_decision(
        self,
        learner_reference: str,
        assignment_ref: str,
        submission_version_ref: str,
        outcome_code: Literal["PASS", "FAIL", "INCOMPLETE"],
        marks: List[dict],
        feedback: str,
        supersedes_decision_ref: Optional[str] = None,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Record the tutor's numbered rubric-marked decision against the current submission version.

        Args:
            learner_reference: Roster reference of the learner, e.g. NS-2026-00417.
            assignment_ref: Assignment reference, e.g. A3; its current published version is the marking basis.
            submission_version_ref: The one current submission version being assessed, e.g. S-2026-0719-v2.
            outcome_code: PASS, FAIL or INCOMPLETE; the tutor's judgement, never derived from the total.
            marks: One entry per rubric criterion: {criterion_ref, points_awarded (0..criterion points),
                comment}. The criterion set must equal the cited version's rubric exactly.
            feedback: Feedback for the learner, surfaced through ResultBook.
            supersedes_decision_ref: The chain-head decision this version replaces; required when the head
                is RECORDED or REOPENED and must be omitted when the head is WITHDRAWN or none exists.
            reason_code: REPLACEMENT_SUBMISSION_RECEIVED, RUBRIC_MARK_ERROR, UPSTREAM_BASIS_CORRECTED or
                APPEAL_REVIEW; required with supersedes_decision_ref.

        Returns:
            dict: the new decision with version_number, decision_ref, marks, total_points_awarded, max_points,
            due_basis_at, within_approved_window, submission receipt and attachment digest, status RECORDED and
            the superseded chain link; late work is recorded with within_approved_window false.
        """
        learner_reference = _req_str(learner_reference, "learner_reference")
        assignment_ref = _req_str(assignment_ref, "assignment_ref")
        submission_version_ref = _req_str(submission_version_ref, "submission_version_ref")
        supersedes_decision_ref = _opt_str(supersedes_decision_ref, "supersedes_decision_ref")
        reason_code = _opt_str(reason_code, "reason_code")
        if not isinstance(feedback, str):
            _refuse("INVALID_PARAMETER", "feedback must be a string.", "feedback")
        if outcome_code not in OUTCOME_CODES:
            _refuse("INVALID_PARAMETER", f"outcome_code must be one of {', '.join(OUTCOME_CODES)}.", "outcome_code")
        if reason_code is not None and reason_code not in REOPEN_REASON_CODES:
            _refuse(
                "INVALID_PARAMETER",
                f"reason_code must be one of {', '.join(REOPEN_REASON_CODES)}.",
                "reason_code",
            )
        inputs = self._parse_mark_inputs(marks)

        roster, basis = self._subject(learner_reference, assignment_ref)
        if roster.tutor_reference != self._tutor_ref():
            _refuse(
                "TUTOR_NOT_OF_RECORD",
                f"Roster version {roster.version_number} names {roster.tutor_reference} as tutor of record, not "
                f"{self._tutor_ref()}.",
                "learner_reference",
            )
        if roster.enrollment_status != "ACTIVE":
            _refuse(
                "ENROLLMENT_NOT_ACTIVE",
                f"{learner_reference} is {roster.enrollment_status} at roster version {roster.version_number}; only an "
                "ACTIVE enrollment can be assessed.",
                "learner_reference",
            )
        if roster.identity_status != "ACTIVE":
            _refuse(
                "LEARNER_REFERENCE_SUPERSEDED",
                f"{learner_reference} was merged into {roster.merged_into_learner_reference}; withdraw and re-record "
                "against the surviving roster reference.",
                "learner_reference",
            )
        if basis is None or basis.mirror_standing != "CURRENT" or basis.assignment_status != "PUBLISHED":
            _refuse(
                "ASSIGNMENT_NOT_CITABLE",
                f"Assignment {assignment_ref} has no current PUBLISHED mirrored version to cite as the marking basis.",
                "assignment_ref",
            )
        submission = self.config.submissions.get(submission_version_ref)
        current = self._current_submission(learner_reference, assignment_ref)
        if (
            submission is None
            or current is None
            or current.submission_version_ref != submission_version_ref
            or submission.learner_reference != learner_reference
            or submission.assignment_ref != assignment_ref
            or submission.withdrawn_at
            or submission.assignment_version_number != basis.version_number
        ):
            _refuse(
                "SUBMISSION_NOT_CURRENT",
                f"{submission_version_ref} is not the current non-withdrawn submission version for {learner_reference} "
                f"on {assignment_ref} against assignment version {basis.version_number}.",
                "submission_version_ref",
            )
        blockers = self._mark_blockers(inputs, basis)
        if "MARK_SET_MISMATCH" in blockers:
            expected = [c.criterion_ref for c in basis.rubric_criteria]
            supplied = [m["criterion_ref"] for m in inputs]
            _refuse(
                "MARK_SET_MISMATCH",
                f"marks name {supplied}, but the rubric of {basis.version_label} requires exactly {expected}.",
                "marks",
            )
        if "MARK_OUT_OF_RANGE" in blockers:
            _refuse(
                "MARK_OUT_OF_RANGE",
                "each points_awarded must lie between 0 and that criterion's points_possible.",
                "marks",
            )

        case_ref = self._case_ref(learner_reference, assignment_ref)
        chain = self._chain(case_ref)
        head = chain[-1] if chain else None
        if head is not None and head.status in ("RECORDED", "REOPENED"):
            if supersedes_decision_ref != head.decision_ref or reason_code is None:
                _refuse(
                    "SUPERSESSION_REQUIRED",
                    f"{head.decision_ref} is the {head.status} chain head; pass supersedes_decision_ref="
                    f"'{head.decision_ref}' with a reason_code to record a replacing version.",
                    "supersedes_decision_ref",
                )
        else:
            if supersedes_decision_ref is not None or reason_code is not None:
                _refuse(
                    "SUPERSESSION_REQUIRED",
                    "supersedes_decision_ref and reason_code must be omitted when the chain head is WITHDRAWN or no "
                    "decision exists.",
                    "supersedes_decision_ref",
                )

        due_basis_at, _source, extension_ref = self._due_basis(learner_reference, assignment_ref)
        if due_basis_at is None:
            _refuse(
                "ASSIGNMENT_NOT_CITABLE",
                f"Assignment {assignment_ref} has no mirrored due instant to measure lateness against.",
                "assignment_ref",
            )
        mark_lines = self._build_marks(inputs, basis)
        total = float(sum((_dec(m.points_awarded) for m in mark_lines), Decimal("0")))
        version_number = (head.version_number + 1) if head is not None else 1
        decision_ref = self._next_decision_ref()
        decision = AssessmentDecision(
            decision_ref=decision_ref,
            version_number=version_number,
            case_ref=case_ref,
            learner_reference=learner_reference,
            assignment_ref=assignment_ref,
            assignment_version_number=basis.version_number,
            roster_version_number=roster.version_number,
            extension_ref_used=extension_ref,
            due_basis_at=due_basis_at,
            submission_version_ref=submission_version_ref,
            submission_received_at=submission.received_at,
            attachment_sha256=submission.attachment.sha256,
            within_approved_window=_parse_instant(submission.received_at) <= _parse_instant(due_basis_at),
            outcome_code=outcome_code,
            marks=mark_lines,
            total_points_awarded=total,
            max_points=self._rubric_total(basis),
            feedback=feedback,
            status="RECORDED",
            recorded_at=self._now_z(),
            recorded_by_tutor_ref=self._tutor_ref(),
            supersedes_decision_ref=supersedes_decision_ref,
            superseded_by_decision_ref=None,
            supersede_reason_code=reason_code,
            reopen_reason_code=None,
            withdraw_reason_code=None,
            note=None,
        )

        self.config.decisions[decision_ref] = decision
        if head is not None and supersedes_decision_ref == head.decision_ref:
            head.status = "SUPERSEDED"
            head.superseded_by_decision_ref = decision_ref
        case = self.config.cases.get(case_ref)
        if case is None:
            case = GradingCase(
                case_ref=case_ref,
                learner_reference=learner_reference,
                section_reference=roster.section_reference,
                assignment_ref=assignment_ref,
            )
            self.config.cases[case_ref] = case
        case.roster_version_cited = roster.version_number
        case.section_reference = roster.section_reference
        case.latest_decision_version = version_number
        case.standing_decision_ref = decision_ref
        case.case_status = "DECISION_RECORDED"
        self.config.drafts.pop(case_ref, None)
        self._append_event(
            "DECISION_RECORDED",
            decision_ref,
            learner_reference,
            f"version {version_number} {outcome_code} {submission_version_ref}"
            + (f" supersedes {supersedes_decision_ref} {reason_code}" if supersedes_decision_ref else ""),
        )
        self._refresh_cases()
        payload = self._serialize_decision(decision)
        payload["superseded_decision_status"] = head.status if head is not None and supersedes_decision_ref else None
        return payload

    # -- reopen ---------------------------------------------------------------------
    @tool
    @_guarded
    def reopen_assessment(
        self,
        decision_ref: str,
        reason_code: str,
        replacement_submission_version_ref: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Stop a recorded decision from standing so the case returns to assessment, keeping the record intact.

        Args:
            decision_ref: The recorded decision to reopen, e.g. DEC-2026-0007.
            reason_code: REPLACEMENT_SUBMISSION_RECEIVED, RUBRIC_MARK_ERROR, UPSTREAM_BASIS_CORRECTED or
                APPEAL_REVIEW.
            replacement_submission_version_ref: The current replacement submission version the tutor will
                re-mark; omit when the basis, not the work, changed.
            note: Tutor's note explaining the reopen, or null.

        Returns:
            dict: decision_ref, version_number, case_ref, status REOPENED, reopen_reason_code, note, the
            replacement version, reopened_at, recomputed case_status and standing_decision_ref, and the event_ref.
        """
        decision_ref = _req_str(decision_ref, "decision_ref")
        reason_code = _req_str(reason_code, "reason_code")
        note = _opt_str(note, "note")
        replacement_submission_version_ref = _opt_str(
            replacement_submission_version_ref, "replacement_submission_version_ref"
        )
        if reason_code not in REOPEN_REASON_CODES:
            _refuse(
                "INVALID_PARAMETER",
                f"reason_code must be one of {', '.join(REOPEN_REASON_CODES)}.",
                "reason_code",
            )
        decision = self.config.decisions.get(decision_ref)
        if decision is None:
            _refuse("UNKNOWN_DECISION", f"No decision with reference {decision_ref}.", "decision_ref")
        roster = self._governing_roster(decision.learner_reference)
        if roster is None or roster.section_reference not in self.config.tutor.section_references:
            _refuse(
                "OUT_OF_SCOPE_CASE",
                f"{decision_ref} belongs to a case outside this tutor's sections.",
                "decision_ref",
            )
        chain = self._chain(decision.case_ref)
        head = chain[-1] if chain else None
        if decision.status not in ("RECORDED",) or head is None or head.decision_ref != decision_ref:
            _refuse(
                "DECISION_NOT_REOPENABLE",
                f"{decision_ref} is {decision.status} and cannot be reopened; only the RECORDED chain head of a case "
                "can be reopened.",
                "decision_ref",
            )
        if replacement_submission_version_ref is not None:
            replacement = self.config.submissions.get(replacement_submission_version_ref)
            current = self._current_submission(decision.learner_reference, decision.assignment_ref)
            if (
                replacement is None
                or current is None
                or current.submission_version_ref != replacement_submission_version_ref
                or replacement.learner_reference != decision.learner_reference
                or replacement.assignment_ref != decision.assignment_ref
                or replacement.withdrawn_at
            ):
                _refuse(
                    "SUBMISSION_NOT_CURRENT",
                    f"{replacement_submission_version_ref} is not the current submission version for "
                    f"{decision.learner_reference} on {decision.assignment_ref}.",
                    "replacement_submission_version_ref",
                )

        decision.status = "REOPENED"
        decision.reopen_reason_code = reason_code
        decision.note = note
        decision.reopened_at = self._now_z()
        decision.replacement_submission_version_ref = replacement_submission_version_ref
        event = self._append_event(
            "DECISION_REOPENED",
            decision_ref,
            decision.learner_reference,
            reason_code + (f" {replacement_submission_version_ref}" if replacement_submission_version_ref else ""),
        )
        self._refresh_cases()
        return {
            "decision_ref": decision.decision_ref,
            "version_number": decision.version_number,
            "case_ref": decision.case_ref,
            "status": decision.status,
            "reopen_reason_code": decision.reopen_reason_code,
            "note": decision.note,
            "replacement_submission_version_ref": decision.replacement_submission_version_ref,
            "reopened_at": decision.reopened_at,
            "case_status": self._case_status(decision.learner_reference, decision.assignment_ref),
            "standing_decision_ref": self.config.cases.get(decision.case_ref).standing_decision_ref
            if decision.case_ref in self.config.cases
            else None,
            "event_ref": event.event_ref,
        }

    # -- withdraw -------------------------------------------------------------------
    @tool
    @_guarded
    def withdraw_assessment_decision(
        self, decision_ref: str, reason_code: str, note: Optional[str] = None
    ) -> dict:
        """Retire a decision recorded in error without erasing it, so a corrected decision can be recorded.

        Args:
            decision_ref: The decision to withdraw, e.g. DEC-2026-0007.
            reason_code: WRONG_LEARNER, WRONG_SUBMISSION_VERSION, WRONG_ASSIGNMENT_VERSION, DUPLICATE_DECISION
                or RECORDED_IN_ERROR.
            note: Tutor's note explaining the withdrawal, or null.

        Returns:
            dict: decision_ref, version_number, case_ref, status WITHDRAWN, withdraw_reason_code, note,
            withdrawn_at, recomputed case_status and standing_decision_ref, and the event_ref. The record and its
            marks stay readable and it never stands again.
        """
        decision_ref = _req_str(decision_ref, "decision_ref")
        reason_code = _req_str(reason_code, "reason_code")
        note = _opt_str(note, "note")
        if reason_code not in WITHDRAW_REASON_CODES:
            _refuse(
                "INVALID_PARAMETER",
                f"reason_code must be one of {', '.join(WITHDRAW_REASON_CODES)}.",
                "reason_code",
            )
        decision = self.config.decisions.get(decision_ref)
        if decision is None:
            _refuse("UNKNOWN_DECISION", f"No decision with reference {decision_ref}.", "decision_ref")
        roster = self._governing_roster(decision.learner_reference)
        if roster is None or roster.section_reference not in self.config.tutor.section_references:
            _refuse(
                "OUT_OF_SCOPE_CASE",
                f"{decision_ref} belongs to a case outside this tutor's sections.",
                "decision_ref",
            )
        if decision.status not in ("RECORDED", "REOPENED"):
            _refuse(
                "DECISION_NOT_WITHDRAWABLE",
                f"{decision_ref} is already {decision.status} and cannot be withdrawn.",
                "decision_ref",
            )

        decision.status = "WITHDRAWN"
        decision.withdraw_reason_code = reason_code
        decision.note = note
        decision.withdrawn_at = self._now_z()
        event = self._append_event("DECISION_WITHDRAWN", decision_ref, decision.learner_reference, reason_code)
        self._refresh_cases()
        case = self.config.cases.get(decision.case_ref)
        return {
            "decision_ref": decision.decision_ref,
            "version_number": decision.version_number,
            "case_ref": decision.case_ref,
            "status": decision.status,
            "withdraw_reason_code": decision.withdraw_reason_code,
            "note": decision.note,
            "withdrawn_at": decision.withdrawn_at,
            "case_status": self._case_status(decision.learner_reference, decision.assignment_ref),
            "standing_decision_ref": case.standing_decision_ref if case is not None else None,
            "event_ref": event.event_ref,
        }

    # -- reads ----------------------------------------------------------------------
    @tool
    @_guarded
    def get_assessment_decision(self, decision_ref: str) -> dict:
        """Read one exact decision version with its rubric marks, chain links and reason codes.

        Args:
            decision_ref: Decision reference to read, e.g. DEC-2026-0007.

        Returns:
            dict: the full decision with marks, total_points_awarded, max_points, status and reason codes, plus
            chain_context with chain_head_decision_ref and the case chain of decision_ref, version_number and
            status. Superseded and withdrawn versions stay readable.
        """
        decision_ref = _req_str(decision_ref, "decision_ref")
        decision = self.config.decisions.get(decision_ref)
        if decision is None:
            _refuse("UNKNOWN_DECISION", f"No decision with reference {decision_ref}.", "decision_ref")
        payload = self._serialize_decision(decision)
        chain = self._chain(decision.case_ref)
        payload["chain_context"] = {
            "chain_head_decision_ref": chain[-1].decision_ref if chain else None,
            "chain": [
                {"decision_ref": d.decision_ref, "version_number": d.version_number, "status": d.status}
                for d in chain
            ],
        }
        return payload

    @tool
    @_guarded
    def get_assessment_standing(self, learner_reference: str, assignment_ref: str) -> dict:
        """Read the decision that currently stands for a learner and assignment, or why none does.

        Args:
            learner_reference: Roster reference of the learner, e.g. NS-2026-00417.
            assignment_ref: Assignment reference, e.g. A3.

        Returns:
            dict: stands, standing_code (STANDING, SUPERSEDED_BY_NEW_DECISION, REPLACED_BY_NEW_SUBMISSION,
            ASSIGNMENT_BASIS_WITHDRAWN, ROSTER_CHANGED, REOPENED or WITHDRAWN) and standing_explanation; when a
            decision stands also its decision_ref, version, outcome, cited submission, window verdict, totals,
            due_basis_at and recorded_at; otherwise chain_head_decision_ref, current_submission_version_ref, as_of.
        """
        learner_reference = _req_str(learner_reference, "learner_reference")
        assignment_ref = _req_str(assignment_ref, "assignment_ref")
        roster = self._governing_roster(learner_reference)
        if roster is None or roster.section_reference not in self.config.tutor.section_references:
            _refuse(
                "UNKNOWN_LEARNER",
                f"No governing roster version for {learner_reference} is mirrored in this tutor's sections.",
                "learner_reference",
            )
        standing = self._compute_standing(learner_reference, assignment_ref)
        head = standing["head"]
        current = self._current_submission(learner_reference, assignment_ref)
        payload = {
            "case_ref": self._case_ref(learner_reference, assignment_ref),
            "stands": standing["stands"],
            "standing_code": standing["code"],
            "standing_explanation": standing["explanation"],
            "chain_head_decision_ref": head.decision_ref if head is not None else None,
            "decision_ref": None,
            "version_number": None,
            "outcome_code": None,
            "submission_version_ref": None,
            "submission_received_at": None,
            "within_approved_window": None,
            "total_points_awarded": None,
            "max_points": None,
            "extension_ref_used": None,
            "due_basis_at": None,
            "recorded_at": None,
            "current_submission_version_ref": current.submission_version_ref if current else None,
            "as_of": self._now_z(),
        }
        if standing["stands"] and head is not None:
            payload.update(
                {
                    "decision_ref": head.decision_ref,
                    "version_number": head.version_number,
                    "outcome_code": head.outcome_code,
                    "submission_version_ref": head.submission_version_ref,
                    "submission_received_at": head.submission_received_at,
                    "within_approved_window": head.within_approved_window,
                    "total_points_awarded": _num(head.total_points_awarded),
                    "max_points": _num(head.max_points),
                    "extension_ref_used": head.extension_ref_used,
                    "due_basis_at": head.due_basis_at,
                    "recorded_at": head.recorded_at,
                }
            )
        return payload

    @tool
    @_guarded
    def list_assessment_decisions(
        self,
        learner_reference: Optional[str] = None,
        assignment_ref: Optional[str] = None,
        status: Optional[str] = None,
        submission_version_ref: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """List decisions across this tutor's cases, including superseded and withdrawn versions.

        Args:
            learner_reference: Restrict to one learner; omit for all learners in this tutor's sections.
            assignment_ref: Restrict to one assignment; omit for all.
            status: RECORDED, REOPENED, SUPERSEDED or WITHDRAWN; omit for all statuses.
            submission_version_ref: Restrict to decisions citing one submission version.
            page: 1-based page number, default 1.
            per_page: Rows per page, 1 to 100, default 25.

        Returns:
            dict: page, per_page, total and rows newest first by recorded_at then decision_ref; each row carries
            decision_ref, version_number, case_ref, learner, assignment version, submission version, outcome,
            totals, within_approved_window, status and chain links. An empty result returns an empty rows list.
        """
        learner_reference = _opt_str(learner_reference, "learner_reference")
        assignment_ref = _opt_str(assignment_ref, "assignment_ref")
        status = _opt_str(status, "status")
        submission_version_ref = _opt_str(submission_version_ref, "submission_version_ref")
        if status is not None and status not in DECISION_STATUSES:
            _refuse(
                "INVALID_PARAMETER",
                f"status must be one of {', '.join(DECISION_STATUSES)}.",
                "status",
            )
        page, per_page = self._paging(page, per_page)
        rows = []
        for decision in self.config.decisions.values():
            roster = self._governing_roster(decision.learner_reference)
            if roster is None or roster.section_reference not in self.config.tutor.section_references:
                continue
            if learner_reference is not None and decision.learner_reference != learner_reference:
                continue
            if assignment_ref is not None and decision.assignment_ref != assignment_ref:
                continue
            if status is not None and decision.status != status:
                continue
            if submission_version_ref is not None and decision.submission_version_ref != submission_version_ref:
                continue
            rows.append(
                {
                    "decision_ref": decision.decision_ref,
                    "version_number": decision.version_number,
                    "case_ref": decision.case_ref,
                    "learner_reference": decision.learner_reference,
                    "assignment_ref": decision.assignment_ref,
                    "assignment_version_number": decision.assignment_version_number,
                    "submission_version_ref": decision.submission_version_ref,
                    "outcome_code": decision.outcome_code,
                    "total_points_awarded": _num(decision.total_points_awarded),
                    "max_points": _num(decision.max_points),
                    "within_approved_window": decision.within_approved_window,
                    "status": decision.status,
                    "recorded_at": decision.recorded_at,
                    "supersedes_decision_ref": decision.supersedes_decision_ref,
                    "superseded_by_decision_ref": decision.superseded_by_decision_ref,
                }
            )
        rows.sort(key=lambda r: (r["recorded_at"], r["decision_ref"]), reverse=True)
        total = len(rows)
        start = (page - 1) * per_page
        return {"page": page, "per_page": per_page, "total": total, "rows": rows[start : start + per_page]}

    @tool
    @_guarded
    def list_decision_events(
        self,
        learner_reference: Optional[str] = None,
        case_ref: Optional[str] = None,
        subject_ref: Optional[str] = None,
        event_type: Optional[str] = None,
        page: Optional[int] = None,
        per_page: Optional[int] = None,
    ) -> dict:
        """Read the append-only audit trail of mirror ingests, decision versions, reopens, withdrawals and discards.

        Args:
            learner_reference: Restrict to events for one learner; omit for all.
            case_ref: Restrict to events for one case, e.g. CASE-A3-NS-2026-00417.
            subject_ref: Restrict to events about one decision, case or mirror record reference.
            event_type: MIRROR_INGESTED, DECISION_RECORDED, DECISION_REOPENED, DECISION_WITHDRAWN or
                DRAFT_DISCARDED; omit for all.
            page: 1-based page number, default 1.
            per_page: Rows per page, 1 to 100, default 25.

        Returns:
            dict: page, per_page, total and rows newest first; each row carries event_ref, event_type,
            occurred_at, actor_tutor_ref, subject_ref, learner_reference and detail.
        """
        learner_reference = _opt_str(learner_reference, "learner_reference")
        case_ref = _opt_str(case_ref, "case_ref")
        subject_ref = _opt_str(subject_ref, "subject_ref")
        event_type = _opt_str(event_type, "event_type")
        if event_type is not None and event_type not in EVENT_TYPES:
            _refuse(
                "INVALID_PARAMETER",
                f"event_type must be one of {', '.join(EVENT_TYPES)}.",
                "event_type",
            )
        page, per_page = self._paging(page, per_page)
        rows = []
        for event in self.config.events.values():
            if learner_reference is not None and event.learner_reference != learner_reference:
                continue
            if case_ref is not None and not (
                event.subject_ref == case_ref or event.subject_ref.startswith(case_ref + ":")
            ):
                in_case = False
                decision = self.config.decisions.get(event.subject_ref)
                if decision is not None and decision.case_ref == case_ref:
                    in_case = True
                else:
                    case = self.config.cases.get(case_ref)
                    if case is not None and event.learner_reference == case.learner_reference:
                        in_case = True
                if not in_case:
                    continue
            if subject_ref is not None and event.subject_ref != subject_ref:
                continue
            if event_type is not None and event.event_type != event_type:
                continue
            rows.append(
                {
                    "event_ref": event.event_ref,
                    "event_type": event.event_type,
                    "occurred_at": event.occurred_at,
                    "actor_tutor_ref": event.actor_tutor_ref,
                    "subject_ref": event.subject_ref,
                    "learner_reference": event.learner_reference,
                    "detail": event.detail,
                }
            )
        rows.sort(key=lambda r: (r["occurred_at"], r["event_ref"]), reverse=True)
        total = len(rows)
        start = (page - 1) * per_page
        return {"page": page, "per_page": per_page, "total": total, "rows": rows[start : start + per_page]}


TOOL_CLASS = GradingDesk
