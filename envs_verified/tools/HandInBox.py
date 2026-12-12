"""HandInBox: the signed-in adult learner's hand-in desk for Northbridge Evening School."""

import hashlib
import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is normally available
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - Summer 2026 term is entirely EDT
    LOCAL_TZ = timezone(timedelta(hours=-4))

LEARNER_REF = "NS-2026-00417"
LOCAL_TZ_NAME = "America/New_York"
TERM_START_DATE = "2026-07-06"
TERM_END_DATE = "2026-08-28"
MAX_ATTACHMENT_BYTES = 26214400
COMPLETE_TEXT_CONTENT_TYPES = ["text/csv", "application/x-ipynb+json"]

ContentType = Literal[
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/pdf",
    "text/csv",
    "application/zip",
    "application/x-ipynb+json",
]
SubmissionStatus = Literal["RECEIVED", "LATE", "WITHDRAWN"]
ReceiptStatus = Literal["RECEIVED", "LATE"]
WithdrawalReasonCode = Literal[
    "WRONG_FILE",
    "WRONG_ASSIGNMENT_VERSION",
    "DUPLICATE_SUBMISSION",
    "REPLACED_BY_NEW_VERSION",
    "SUBMITTED_IN_ERROR",
]
EventType = Literal[
    "SUBMITTED",
    "WITHDRAWN",
    "LATE_STATUS_CHANGED",
    "CHECKSUM_VERIFIED",
    "CHECKSUM_COMPARED",
    "DRAFT_DISCARDED",
]

ACCEPTED_CONTENT_TYPES: List[str] = [
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "application/pdf",
    "text/csv",
    "application/zip",
    "application/x-ipynb+json",
]
WITHDRAWAL_REASON_CODES: List[str] = [
    "WRONG_FILE",
    "WRONG_ASSIGNMENT_VERSION",
    "DUPLICATE_SUBMISSION",
    "REPLACED_BY_NEW_VERSION",
    "SUBMITTED_IN_ERROR",
]

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


# --------------------------------------------------------------------------- #
# instant helpers
# --------------------------------------------------------------------------- #
def _parse_instant(value: str) -> datetime:
    """Parse a timezone-aware ISO-8601 instant, refusing naive values."""
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    text = value.strip()
    if not text:
        raise ValueError("instant must not be empty")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("instant must be timezone-aware")
    return parsed


def _utc_iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _local_iso(moment: datetime) -> str:
    return moment.astimezone(LOCAL_TZ).isoformat()


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_sha256(value) -> bool:
    return isinstance(value, str) and bool(_HEX64.fullmatch(value))


def _text_checksum(content_text: str) -> tuple[int, str]:
    """Fingerprint exact UTF-8 bytes, without changing newlines, whitespace or Unicode."""
    data = content_text.encode("utf-8")
    return len(data), hashlib.sha256(data).hexdigest()


def _attachment_problem(content_type, byte_size, sha256, content_text, content_mode):
    """One integrity contract for tool writes, state loading and Seed/Advance validation."""
    if not _is_int(byte_size) or not 0 < byte_size <= MAX_ATTACHMENT_BYTES:
        return "FILE_SIZE_INVALID", "byte_size must be an integer from 1 to 26214400", "byte_size"
    if not _is_sha256(sha256):
        return "CHECKSUM_FORMAT_INVALID", "sha256 must be a lowercase 64-hex digest", "sha256"
    if content_mode not in ("preview", "complete"):
        return "INVALID_ARGUMENT", "content_mode must be preview or complete", "content_mode"
    if content_text is not None and not isinstance(content_text, str):
        return "INVALID_ARGUMENT", "content_text must be a string when supplied", "content_text"
    if content_mode == "complete":
        if content_type not in COMPLETE_TEXT_CONTENT_TYPES:
            return "COMPLETE_CONTENT_UNSUPPORTED", "complete UTF-8 content requires text/csv or application/x-ipynb+json", "content_type"
        if content_text is None:
            return "COMPLETE_CONTENT_REQUIRED", "complete content requires the exact full text", "content_text"
    if content_text is not None:
        try:
            encoded = content_text.encode("utf-8")
        except UnicodeEncodeError:
            return "CONTENT_ENCODING_INVALID", "content_text must encode as UTF-8", "content_text"
        if content_mode == "preview":
            if len(encoded) >= byte_size:
                return "PREVIEW_NOT_SHORT", "a preview must be shorter than byte_size; use complete for the full UTF-8 artifact", "content_text"
        else:
            if len(encoded) != byte_size:
                return "CONTENT_SIZE_MISMATCH", "byte_size does not match the exact UTF-8 content", "byte_size"
            if hashlib.sha256(encoded).hexdigest() != sha256:
                return "CONTENT_CHECKSUM_MISMATCH", "sha256 does not match the exact UTF-8 content; use compute_text_checksum", "sha256"
    return None


# --------------------------------------------------------------------------- #
# state models
# --------------------------------------------------------------------------- #
class LearnerAccount(BaseModel):
    learner_ref: str = Field(description="Learner reference; the scope key of every read and write.")
    display_name: str = Field(description="Display name of the signed-in learner.")
    sign_in_email: str = Field(description="Signed-in address of the learner.")


class RosterEnrollmentMirror(BaseModel):
    mirror_id: str = Field(description="Mirror row id: <roster_ref>-v<roster_version>.")
    roster_ref: str = Field(description="RosterDesk roster reference.")
    roster_version: int = Field(ge=1, description="Monotone roster version; the highest governs.")
    learner_ref: str = Field(description="Learner the roster version is for.")
    course_code: str = Field(description="Course code, e.g. DATA-110-EN.")
    section_code: str = Field(description="Section code, e.g. 01.")
    term_code: str = Field(description="Term code, e.g. 2026-SU.")
    tutor_staff_ref: str = Field(description="Assigned tutor reported to the assessing desk.")
    enrollment_status: Literal["ACTIVE", "SUSPENDED", "WITHDRAWN", "COMPLETED"] = Field(
        description="Only ACTIVE admits a new submission."
    )
    effective_from: str = Field(description="Instant the enrollment takes effect.")
    recorded_at: str = Field(description="Instant the mirror was recorded in HandInBox.")
    is_governing: bool = Field(default=False, description="True only for the governing roster version.")


class RubricCriterion(BaseModel):
    criterion_ref: str = Field(description="Criterion reference.")
    position: int = Field(ge=1, description="Ordered position on the rubric.")
    description: str = Field(description="What the criterion rewards.")
    points: float = Field(ge=0, description="Points available for the criterion.")


class AssignmentFile(BaseModel):
    file_name: str = Field(description="Published assignment file name.")
    role_code: str = Field(description="Role of the file, e.g. BRIEF.")
    sha256: str = Field(description="Lowercase 64-hex digest of the published file.")


class AssignmentBasisMirror(BaseModel):
    basis_id: str = Field(description="Mirror row id: <assignment_ref>-v<version_number>.")
    assignment_ref: str = Field(description="Assignment identity, e.g. A3.")
    version_number: int = Field(ge=1, description="Assignment version number.")
    version_label: str = Field(description="Display label, e.g. A3-v1.")
    assignment_status: Literal["DRAFT", "PUBLISHED", "CLOSED"] = Field(
        description="Only PUBLISHED admits a submission."
    )
    course_code: str = Field(description="Course code.")
    section_code: str = Field(description="Section code.")
    term_code: str = Field(description="Term code.")
    title: str = Field(description="Assignment title.")
    due_at: str = Field(description="Base due instant of this version.")
    due_time_zone: str = Field(description="Zone every deadline comparison is rendered in.")
    submission_window_open_at: str = Field(description="Earliest admissible receipt instant.")
    submission_window_close_at: str = Field(description="Latest admissible receipt instant.")
    max_points: float = Field(gt=0, description="Total rubric points.")
    rubric_criteria: List[RubricCriterion] = Field(description="Ordered rubric criteria.")
    attachments: List[AssignmentFile] = Field(description="Assignment files published with this version.")
    published_at: str = Field(description="Instant AssignmentBoard published the version.")
    mirror_standing: Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"] = Field(
        description="Only CURRENT is pinnable as a marking basis."
    )
    recorded_at: str = Field(description="Instant the mirror was recorded in HandInBox.")


class ExtensionDecisionMirror(BaseModel):
    extension_ref: str = Field(description="ExtensionDesk reference; its standing is replaced on restatement.")
    learner_ref: str = Field(description="Learner the decision applies to.")
    assignment_ref: str = Field(description="Assignment the decision applies to.")
    status: Literal["REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"] = Field(
        description="Only APPROVED moves the effective due instant."
    )
    original_due_at: str = Field(description="Due instant the request was made against.")
    new_due_at: Optional[str] = Field(default=None, description="Decided due instant; required for APPROVED.")
    requested_at: str = Field(description="Instant the learner requested the extension.")
    decided_at: str = Field(description="Instant the administrator decided.")
    decided_by_staff_ref: str = Field(description="Administrator staff reference.")
    reason_note: Optional[str] = Field(default=None, description="Administrator note.")
    is_governing: bool = Field(default=False, description="True for the governing decision.")
    recorded_at: str = Field(description="Instant the mirror was recorded in HandInBox.")


class SubmissionCase(BaseModel):
    submission_ref: str = Field(description="Case reference, e.g. S-2026-0719.")
    learner_ref: str = Field(description="Owner of the case.")
    assignment_ref: str = Field(description="Assignment identity the case belongs to.")
    latest_version_number: int = Field(default=0, ge=0, description="Highest dense version number minted.")
    current_version_number: Optional[int] = Field(
        default=None, description="Version the tutor should assess, or null when it is withdrawn."
    )
    created_at: str = Field(description="Instant the case was created.")
    updated_at: str = Field(description="Instant of the last case change.")


class DraftAttachment(BaseModel):
    file_name: str = Field(description="File name as it will be handed in.")
    content_type: ContentType = Field(description="Accepted file content type.")
    byte_size: int = Field(ge=1, le=MAX_ATTACHMENT_BYTES, strict=True, description="File size in bytes; exact UTF-8 size for complete content.")
    sha256: str = Field(description="Lowercase 64-hex digest; checked against complete UTF-8 content, otherwise an unverified external declaration.")
    content_text: Optional[str] = Field(default=None, description="Exact full UTF-8 artifact in complete mode; optional short excerpt in preview mode.")
    content_mode: Literal["preview", "complete"] = Field(default="preview", description="complete binds text, byte size and digest; preview cannot verify external bytes.")

    @model_validator(mode="after")
    def _validate_content(self):
        problem = _attachment_problem(self.content_type, self.byte_size, self.sha256, self.content_text, self.content_mode)
        if problem:
            code, message, field = problem
            raise ValueError(f"{code}: {field}: {message}")
        return self

    def content_evidence(self) -> dict:
        if self.content_mode == "preview":
            return {"content_mode": "preview", "content_verified": False, "verification_status": "EXTERNAL_UNVERIFIED"}
        valid = _attachment_problem(self.content_type, self.byte_size, self.sha256, self.content_text, self.content_mode) is None
        return {"content_mode": self.content_mode, "content_verified": valid,
                "verification_status": "VERIFIED" if valid else "MISMATCH"}


class SubmissionDraft(BaseModel):
    draft_id: str = Field(description="Draft identifier.")
    learner_ref: str = Field(description="Owner; always the signed-in learner.")
    assignment_ref: str = Field(description="Assignment the draft pins.")
    assignment_version_number: int = Field(ge=1, description="Pinned assignment version.")
    assignment_version_label: str = Field(description="Label of the pinned version.")
    note_to_tutor: Optional[str] = Field(default=None, description="Optional message carried onto the version.")
    attachment: DraftAttachment = Field(description="The single attached file the draft would hand in.")
    created_at: str = Field(description="Instant the draft was first saved.")
    updated_at: str = Field(description="Instant of the last in-place edit.")


class SubmissionVersion(BaseModel):
    submission_version_ref: str = Field(description="Exact version identifier, e.g. S-2026-0719-v2.")
    submission_ref: str = Field(description="Owning case reference.")
    version_number: int = Field(ge=1, description="Dense 1-based version number.")
    learner_ref: str = Field(description="Owner; always the signed-in learner.")
    assignment_ref: str = Field(description="Assignment identity.")
    assignment_version_number: int = Field(ge=1, description="Pinned assignment version.")
    assignment_version_label: str = Field(description="Label of the pinned assignment version.")
    extension_ref_used: Optional[str] = Field(default=None, description="Governing APPROVED extension, if any.")
    due_basis_at: str = Field(description="Effective due instant actually compared.")
    late_status: SubmissionStatus = Field(description="Current verdict; WITHDRAWN is terminal.")
    late_status_at_receipt: ReceiptStatus = Field(description="Verdict computed at submission.")
    seconds_late: int = Field(default=0, ge=0, description="Whole seconds after the effective due instant.")
    received_at: str = Field(description="Server-stamped receipt instant.")
    received_at_local: str = Field(description="America/New_York rendering of received_at.")
    attachment_ref: str = Field(description="Attachment that is the handed-in evidence.")
    note_to_tutor: Optional[str] = Field(default=None, description="Message carried over from the draft.")
    supersedes_version_number: Optional[int] = Field(default=None, description="Previous latest version replaced.")
    is_replacement: bool = Field(default=False, description="True for every version minted after v1.")
    is_current: bool = Field(default=False, description="True only for the version the tutor should assess.")
    withdrawn_at: Optional[str] = Field(default=None, description="Instant the version was withdrawn.")
    withdrawal_reason_code: Optional[WithdrawalReasonCode] = Field(
        default=None, description="Coded reason for the withdrawal."
    )
    withdrawal_note: Optional[str] = Field(default=None, description="Learner's explanation.")
    created_at: str = Field(description="Instant the record was minted.")


class SubmissionAttachment(DraftAttachment):
    attachment_ref: str = Field(description="Attachment identifier, e.g. ATT-2026-0719-v2.")
    submission_version_ref: str = Field(description="The version this file belongs to.")
    recorded_at: str = Field(description="Instant the attachment was recorded with its version.")


class EventDetail(BaseModel):
    version_number: Optional[int] = None
    previous_late_status: Optional[str] = None
    late_status: Optional[str] = None
    due_basis_at: Optional[str] = None
    seconds_late: Optional[int] = None
    extension_ref: Optional[str] = None
    match: Optional[bool] = None
    expected_sha256: Optional[str] = None
    provided_sha256: Optional[str] = None
    declaration_matches: Optional[bool] = None
    content_verified: Optional[bool] = None
    verification_status: Optional[Literal["VERIFIED", "MISMATCH", "EXTERNAL_UNVERIFIED"]] = None
    computed_sha256: Optional[str] = None
    computed_byte_size: Optional[int] = None
    reason_code: Optional[str] = None
    file_name: Optional[str] = None
    sha256: Optional[str] = None
    assignment_version_number: Optional[int] = None


class SubmissionEvent(BaseModel):
    event_ref: str = Field(description="Event identifier.")
    submission_ref: str = Field(description="Case the event belongs to.")
    event_type: EventType = Field(description="Kind of event.")
    submission_version_ref: Optional[str] = Field(default=None, description="Version the event concerns.")
    occurred_at: str = Field(description="Instant the event was recorded.")
    summary: str = Field(description="One-line human summary.")
    detail: EventDetail = Field(default_factory=EventDetail, description="Structured detail of the event.")


class PendingDraftDiscard(BaseModel):
    pending_ref: str = Field(description="Pending discard identifier, e.g. PND-0001.")
    assignment_ref: str = Field(description="Assignment whose discarded draft is held until a case exists.")
    draft_id: str = Field(description="Discarded draft identifier.")
    file_name: str = Field(description="Discarded file name.")
    sha256: str = Field(description="Discarded file digest.")
    assignment_version_number: int = Field(ge=1, description="Assignment version the discarded draft pinned.")
    assignment_version_label: str = Field(description="Label of the pinned assignment version.")
    discarded_at: str = Field(description="Instant the draft was discarded.")


# --------------------------------------------------------------------------- #
# opening fixtures (fixed by the shared opening facts)
# --------------------------------------------------------------------------- #
def _fixture_learner() -> LearnerAccount:
    return LearnerAccount(
        learner_ref=LEARNER_REF,
        display_name="Maya Chen",
        sign_in_email="maya.chen@example.edu",
    )


def _fixture_rosters() -> Dict[str, RosterEnrollmentMirror]:
    row = RosterEnrollmentMirror(
        mirror_id="RST-2026-0142-v3",
        roster_ref="RST-2026-0142",
        roster_version=3,
        learner_ref=LEARNER_REF,
        course_code="DATA-110-EN",
        section_code="01",
        term_code="2026-SU",
        tutor_staff_ref="Daniel Ortiz",
        enrollment_status="ACTIVE",
        effective_from="2026-07-06T00:00:00-04:00",
        recorded_at="2026-07-06T04:00:00+00:00",
        is_governing=True,
    )
    return {row.mirror_id: row}


def _fixture_bases() -> Dict[str, AssignmentBasisMirror]:
    row = AssignmentBasisMirror(
        basis_id="A3-v1",
        assignment_ref="A3",
        version_number=1,
        version_label="A3-v1",
        assignment_status="PUBLISHED",
        course_code="DATA-110-EN",
        section_code="01",
        term_code="2026-SU",
        title="Cleaning a Public Dataset",
        due_at="2026-07-24T23:59:00-04:00",
        due_time_zone=LOCAL_TZ_NAME,
        submission_window_open_at="2026-07-13T00:00:00-04:00",
        submission_window_close_at="2026-07-31T23:59:00-04:00",
        max_points=100.0,
        rubric_criteria=[
            RubricCriterion(criterion_ref="CR1", position=1, description="Data provenance and source citation", points=25.0),
            RubricCriterion(criterion_ref="CR2", position=2, description="Cleaning steps and documented transformations", points=25.0),
            RubricCriterion(criterion_ref="CR3", position=3, description="Analysis and insight from the cleaned data", points=30.0),
            RubricCriterion(criterion_ref="CR4", position=4, description="Reproducibility and written summary", points=20.0),
        ],
        attachments=[
            AssignmentFile(
                file_name="a3_public_dataset_brief.pdf",
                role_code="BRIEF",
                sha256="6f1c2e0d9b7a4c58ae13f0d2b96c7a458d1e0f3b2c6a7980d4e5f60718293a4b",
            )
        ],
        published_at="2026-07-10T09:00:00-04:00",
        mirror_standing="CURRENT",
        recorded_at="2026-07-10T13:00:00+00:00",
    )
    return {row.basis_id: row}


def _fixture_extensions() -> Dict[str, ExtensionDecisionMirror]:
    row = ExtensionDecisionMirror(
        extension_ref="EXT-2026-0311",
        learner_ref=LEARNER_REF,
        assignment_ref="A3",
        status="APPROVED",
        original_due_at="2026-07-24T23:59:00-04:00",
        new_due_at="2026-07-27T23:59:00-04:00",
        requested_at="2026-07-16T10:12:00-04:00",
        decided_at="2026-07-17T15:30:00-04:00",
        decided_by_staff_ref="STAFF-0114",
        reason_note="Documented workplace conflict",
        is_governing=True,
        recorded_at="2026-07-17T19:30:00+00:00",
    )
    return {row.extension_ref: row}


def _fixture_cases() -> Dict[str, SubmissionCase]:
    row = SubmissionCase(
        submission_ref="S-2026-0719",
        learner_ref=LEARNER_REF,
        assignment_ref="A3",
        latest_version_number=2,
        current_version_number=2,
        created_at="2026-07-14T20:15:00+00:00",
        updated_at="2026-07-20T21:42:00+00:00",
    )
    return {row.submission_ref: row}


def _fixture_versions() -> Dict[str, SubmissionVersion]:
    v1 = SubmissionVersion(
        submission_version_ref="S-2026-0719-v1",
        submission_ref="S-2026-0719",
        version_number=1,
        learner_ref=LEARNER_REF,
        assignment_ref="A3",
        assignment_version_number=1,
        assignment_version_label="A3-v1",
        extension_ref_used="EXT-2026-0311",
        due_basis_at="2026-07-27T23:59:00-04:00",
        late_status="RECEIVED",
        late_status_at_receipt="RECEIVED",
        seconds_late=0,
        received_at="2026-07-14T20:15:00+00:00",
        received_at_local="2026-07-14T16:15:00-04:00",
        attachment_ref="ATT-2026-0719-v1",
        note_to_tutor=None,
        supersedes_version_number=None,
        is_replacement=False,
        is_current=False,
        created_at="2026-07-14T20:15:00+00:00",
    )
    v2 = SubmissionVersion(
        submission_version_ref="S-2026-0719-v2",
        submission_ref="S-2026-0719",
        version_number=2,
        learner_ref=LEARNER_REF,
        assignment_ref="A3",
        assignment_version_number=1,
        assignment_version_label="A3-v1",
        extension_ref_used="EXT-2026-0311",
        due_basis_at="2026-07-27T23:59:00-04:00",
        late_status="RECEIVED",
        late_status_at_receipt="RECEIVED",
        seconds_late=0,
        received_at="2026-07-20T21:42:00+00:00",
        received_at_local="2026-07-20T17:42:00-04:00",
        attachment_ref="ATT-2026-0719-v2",
        note_to_tutor=None,
        supersedes_version_number=1,
        is_replacement=True,
        is_current=True,
        created_at="2026-07-20T21:42:00+00:00",
    )
    return {v1.submission_version_ref: v1, v2.submission_version_ref: v2}


def _fixture_attachments() -> Dict[str, SubmissionAttachment]:
    a1 = SubmissionAttachment(
        attachment_ref="ATT-2026-0719-v1",
        submission_version_ref="S-2026-0719-v1",
        file_name="maya_chen_a3_v1.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        byte_size=41022,
        sha256="9d2c4b6a8f0e1d3c5b7a90817263544538291a0b1c2d3e4f5061728394a5b6c7",
        content_text=None,
        recorded_at="2026-07-14T20:15:00+00:00",
    )
    a2 = SubmissionAttachment(
        attachment_ref="ATT-2026-0719-v2",
        submission_version_ref="S-2026-0719-v2",
        file_name="maya_chen_a3_v2.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        byte_size=48213,
        sha256="3b1f0a6c9d2e8457ba0c6f1d3e5a79082b4c6d8e0f1a2b3c4d5e6f708192a3b4",
        content_text=None,
        recorded_at="2026-07-20T21:42:00+00:00",
    )
    return {a1.attachment_ref: a1, a2.attachment_ref: a2}


def _fixture_events() -> Dict[str, SubmissionEvent]:
    e1 = SubmissionEvent(
        event_ref="EVT-0001",
        submission_ref="S-2026-0719",
        event_type="SUBMITTED",
        submission_version_ref="S-2026-0719-v1",
        occurred_at="2026-07-14T20:15:00+00:00",
        summary="Submitted version 1 of A3-v1",
        detail=EventDetail(version_number=1, late_status="RECEIVED", due_basis_at="2026-07-27T23:59:00-04:00"),
    )
    e2 = SubmissionEvent(
        event_ref="EVT-0002",
        submission_ref="S-2026-0719",
        event_type="SUBMITTED",
        submission_version_ref="S-2026-0719-v2",
        occurred_at="2026-07-20T21:42:00+00:00",
        summary="Submitted version 2 replacing version 1",
        detail=EventDetail(version_number=2, late_status="RECEIVED", due_basis_at="2026-07-27T23:59:00-04:00"),
    )
    return {e1.event_ref: e1, e2.event_ref: e2}


# --------------------------------------------------------------------------- #
# authoring policy
# --------------------------------------------------------------------------- #
AUTHORING_POLICY = {
    "seed": [
        "/learner",
        "/roster_mirrors",
        "/assignment_bases",
        "/extension_decisions",
    ],
    "advance": [
        "/roster_mirrors",
        "/assignment_bases",
        "/extension_decisions",
    ],
    "protected": [
        "/learner/learner_ref",
        "/pending_draft_discards",
        "/submission_cases",
        "/submission_drafts",
        "/submission_versions",
        "/submission_attachments",
        "/submission_events",
    ],
    "collections": {
        "/roster_mirrors": {"key": "mirror_id"},
        "/assignment_bases": {"key": "basis_id"},
        "/extension_decisions": {"key": "extension_ref"},
        "/submission_cases": {"key": "submission_ref"},
        "/submission_drafts": {"key": "draft_id"},
        "/submission_versions": {"key": "submission_version_ref"},
        "/submission_attachments": {"key": "attachment_ref"},
        "/submission_events": {"key": "event_ref"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants a Seed/Advance edit must not break."""
    old = MainModel(**(before or {}))
    new = MainModel(**after)
    for ref, prior in old.submission_versions.items():
        current = new.submission_versions.get(ref)
        if current is None:
            raise ValueError(f"submission version {ref}: recorded versions cannot be removed")
        if current.received_at != prior.received_at:
            raise ValueError(f"submission version {ref}: received_at {current.received_at} must stay {prior.received_at}")
        if current.attachment_ref != prior.attachment_ref:
            raise ValueError(f"submission version {ref}: attachment_ref {current.attachment_ref} must stay {prior.attachment_ref}")
        if current.late_status_at_receipt != prior.late_status_at_receipt:
            raise ValueError(
                f"submission version {ref}: late_status_at_receipt {current.late_status_at_receipt} must stay {prior.late_status_at_receipt}"
            )
    for ref, prior in old.submission_attachments.items():
        current = new.submission_attachments.get(ref)
        if current is None:
            raise ValueError(f"attachment {ref}: recorded attachments cannot be removed")
        if current != prior:
            raise ValueError(f"attachment {ref}: recorded content, metadata and digest are immutable")
    for ref, version in new.submission_versions.items():
        if version.submission_ref not in new.submission_cases:
            raise ValueError(f"submission version {ref}: submission_ref {version.submission_ref} is not a recorded case")
        if version.attachment_ref not in new.submission_attachments:
            raise ValueError(f"submission version {ref}: attachment_ref {version.attachment_ref} is not a recorded attachment")
    for ref, attachment in new.submission_attachments.items():
        if attachment.submission_version_ref not in new.submission_versions:
            raise ValueError(
                f"attachment {ref}: submission_version_ref {attachment.submission_version_ref} is not a recorded version"
            )
    for ref, event in new.submission_events.items():
        if event.submission_ref not in new.submission_cases:
            raise ValueError(f"event {ref}: submission_ref {event.submission_ref} is not a recorded case")
    for ref, draft in new.submission_drafts.items():
        basis_id = f"{draft.assignment_ref}-v{draft.assignment_version_number}"
        if basis_id not in new.assignment_bases:
            raise ValueError(
                f"draft {ref}: assignment_version_number {draft.assignment_version_number} has no recorded basis for {draft.assignment_ref}"
            )
    for ref, roster in new.roster_mirrors.items():
        if roster.learner_ref != new.learner.learner_ref:
            raise ValueError(f"roster mirror {ref}: learner_ref {roster.learner_ref} must be {new.learner.learner_ref}")
    for ref, decision in new.extension_decisions.items():
        if decision.learner_ref != new.learner.learner_ref:
            raise ValueError(f"extension {ref}: learner_ref {decision.learner_ref} must be {new.learner.learner_ref}")
        if decision.status == "APPROVED" and not decision.new_due_at:
            raise ValueError(f"extension {ref}: an APPROVED decision requires new_due_at")
    for ref, case in new.submission_cases.items():
        numbers = sorted(v.version_number for v in new.submission_versions.values() if v.submission_ref == ref)
        if numbers and numbers != list(range(1, len(numbers) + 1)):
            raise ValueError(f"case {ref}: version numbers must be dense from 1, got {numbers}")
        if numbers and case.latest_version_number != numbers[-1]:
            raise ValueError(f"case {ref}: latest_version_number {case.latest_version_number} must be {numbers[-1]}")
        latest = next((v for v in new.submission_versions.values() if v.submission_ref == ref and v.version_number == case.latest_version_number), None)
        expected = case.latest_version_number if latest is not None and latest.late_status != "WITHDRAWN" else None
        if case.current_version_number != expected:
            raise ValueError(f"case {ref}: current_version_number {case.current_version_number} must be {expected}")


def advance(state: dict, new_time: str) -> dict:
    """Advance the environment clock; no verdict is time-driven, so nothing else changes."""
    updated = dict(state)
    updated["current_time"] = _utc_iso(_parse_instant(new_time))
    return updated


# --------------------------------------------------------------------------- #
# main model
# --------------------------------------------------------------------------- #
class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T22:00:00+00:00", description="Environment clock instant.")
    learner: LearnerAccount = Field(default_factory=_fixture_learner, description="The signed-in learner.")
    roster_mirrors: Dict[str, RosterEnrollmentMirror] = Field(default_factory=_fixture_rosters)
    assignment_bases: Dict[str, AssignmentBasisMirror] = Field(default_factory=_fixture_bases)
    extension_decisions: Dict[str, ExtensionDecisionMirror] = Field(default_factory=_fixture_extensions)
    submission_cases: Dict[str, SubmissionCase] = Field(default_factory=_fixture_cases)
    submission_versions: Dict[str, SubmissionVersion] = Field(default_factory=_fixture_versions)
    submission_attachments: Dict[str, SubmissionAttachment] = Field(default_factory=_fixture_attachments)
    submission_drafts: Dict[str, SubmissionDraft] = Field(default_factory=dict)
    pending_draft_discards: Dict[str, PendingDraftDiscard] = Field(
        default_factory=dict,
        description="Discarded drafts held until the assignment has a submission case to carry their event.",
    )
    submission_events: Dict[str, SubmissionEvent] = Field(default_factory=_fixture_events)


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class HandInBox:
    """The signed-in adult learner's hand-in desk for the Summer 2026 evening term."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- clock & refusals ----------------
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_iso(self) -> str:
        return _utc_iso(self._now())

    @staticmethod
    def _error(code: str, message: str, field: Optional[str] = None) -> dict:
        return {"error": {"code": code, "message": message, "field": field}}

    # ---------------- lookups ----------------
    def _governing_roster(self) -> Optional[RosterEnrollmentMirror]:
        rows = [r for r in self.config.roster_mirrors.values() if r.learner_ref == self.config.learner.learner_ref]
        if not rows:
            return None
        rows.sort(key=lambda r: (r.roster_version, r.recorded_at, r.mirror_id))
        return rows[-1]

    def _current_basis(self, assignment_ref: str) -> Optional[AssignmentBasisMirror]:
        rows = [
            b
            for b in self.config.assignment_bases.values()
            if b.assignment_ref == assignment_ref and b.mirror_standing == "CURRENT"
        ]
        if not rows:
            return None
        rows.sort(key=lambda b: (b.version_number, b.basis_id))
        return rows[-1]

    def _latest_basis(self, assignment_ref: str) -> Optional[AssignmentBasisMirror]:
        rows = [b for b in self.config.assignment_bases.values() if b.assignment_ref == assignment_ref]
        if not rows:
            return None
        rows.sort(key=lambda b: (b.version_number, b.basis_id))
        return rows[-1]

    def _basis_by_version(self, assignment_ref: str, version_number: int) -> Optional[AssignmentBasisMirror]:
        return self.config.assignment_bases.get(f"{assignment_ref}-v{version_number}")

    def _decisions_for(self, assignment_ref: str) -> List[ExtensionDecisionMirror]:
        rows = [
            d
            for d in self.config.extension_decisions.values()
            if d.learner_ref == self.config.learner.learner_ref and d.assignment_ref == assignment_ref
        ]
        rows.sort(key=lambda d: (_parse_instant(d.decided_at), d.extension_ref))
        return rows

    def _governing_extension(self, assignment_ref: str) -> Optional[ExtensionDecisionMirror]:
        rows = self._decisions_for(assignment_ref)
        return rows[-1] if rows else None

    def _effective_due(self, assignment_ref: str, base_due_at: str):
        decision = self._governing_extension(assignment_ref)
        if decision is not None and decision.status == "APPROVED" and decision.new_due_at:
            return decision.new_due_at, decision.extension_ref
        return base_due_at, None

    def _case(self, assignment_ref: str) -> Optional[SubmissionCase]:
        for case in self.config.submission_cases.values():
            if case.learner_ref == self.config.learner.learner_ref and case.assignment_ref == assignment_ref:
                return case
        return None

    def _draft(self, assignment_ref: str) -> Optional[SubmissionDraft]:
        for draft in self.config.submission_drafts.values():
            if draft.learner_ref == self.config.learner.learner_ref and draft.assignment_ref == assignment_ref:
                return draft
        return None

    def _versions_of(self, submission_ref: str) -> List[SubmissionVersion]:
        rows = [v for v in self.config.submission_versions.values() if v.submission_ref == submission_ref]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _attachment_of(self, version: SubmissionVersion) -> Optional[SubmissionAttachment]:
        return self.config.submission_attachments.get(version.attachment_ref)

    # ---------------- derived rules ----------------
    @staticmethod
    def _late_verdict(received_at: str, due_at: str):
        received = _parse_instant(received_at)
        due = _parse_instant(due_at)
        if received > due:
            return "LATE", int((received - due).total_seconds())
        return "RECEIVED", 0

    def _append_event(
        self,
        submission_ref: str,
        event_type: str,
        version_ref: Optional[str],
        summary: str,
        detail: EventDetail,
        occurred_at: Optional[str] = None,
    ) -> str:
        seq = 0
        for ref in self.config.submission_events:
            match = re.fullmatch(r"EVT-(\d+)", ref)
            if match:
                seq = max(seq, int(match.group(1)))
        while True:
            seq += 1
            ref = f"EVT-{seq:04d}"
            if ref not in self.config.submission_events:
                break
        self.config.submission_events[ref] = SubmissionEvent(
            event_ref=ref,
            submission_ref=submission_ref,
            event_type=event_type,
            submission_version_ref=version_ref,
            occurred_at=occurred_at if occurred_at is not None else self._now_iso(),
            summary=summary,
            detail=detail,
        )
        return ref

    def _recompute_late(self, assignment_ref: str) -> List[dict]:
        case = self._case(assignment_ref)
        if case is None:
            return []
        reported: List[dict] = []
        for version in self._versions_of(case.submission_ref):
            if version.late_status == "WITHDRAWN":
                continue
            basis = self._basis_by_version(version.assignment_ref, version.assignment_version_number)
            base_due = basis.due_at if basis is not None else version.due_basis_at
            due, extension_ref = self._effective_due(assignment_ref, base_due)
            status, seconds = self._late_verdict(version.received_at, due)
            previous = version.late_status
            changed = (
                status != version.late_status
                or due != version.due_basis_at
                or seconds != version.seconds_late
                or extension_ref != version.extension_ref_used
            )
            if changed:
                version.late_status = status
                version.due_basis_at = due
                version.seconds_late = seconds
                version.extension_ref_used = extension_ref
                self._append_event(
                    case.submission_ref,
                    "LATE_STATUS_CHANGED",
                    version.submission_version_ref,
                    f"late status changed {previous} to {status}; due basis {due} ({extension_ref or 'no extension'})",
                    EventDetail(
                        previous_late_status=previous,
                        late_status=status,
                        due_basis_at=due,
                        seconds_late=seconds,
                        extension_ref=extension_ref,
                    ),
                )
            reported.append(
                {
                    "submission_version_ref": version.submission_version_ref,
                    "previous_late_status": previous,
                    "late_status": version.late_status,
                    "due_basis_at": version.due_basis_at,
                    "seconds_late": version.seconds_late,
                }
            )
        return reported

    def _admissibility(self, assignment_ref: str) -> dict:
        now = self._now()
        roster = self._governing_roster()
        current = self._current_basis(assignment_ref)
        latest = self._latest_basis(assignment_ref)
        draft = self._draft(assignment_ref)
        basis = current if current is not None else latest
        codes: List[str] = []

        def add(code: str) -> None:
            if code not in codes:
                codes.append(code)

        if latest is None:
            add("BASIS_NOT_RECORDED")
        elif current is None:
            add("BASIS_WITHDRAWN")
        if roster is None:
            add("ROSTER_NOT_RECORDED")
        elif basis is not None:
            if (
                roster.course_code != basis.course_code
                or roster.section_code != basis.section_code
                or roster.term_code != basis.term_code
                or roster.enrollment_status != "ACTIVE"
            ):
                add("ENROLLMENT_NOT_ACTIVE")
        if basis is not None:
            if basis.assignment_status == "CLOSED":
                add("ASSIGNMENT_CLOSED")
            elif basis.assignment_status != "PUBLISHED":
                add("ASSIGNMENT_NOT_PUBLISHED")
            window_open = _parse_instant(basis.submission_window_open_at)
            window_close = _parse_instant(basis.submission_window_close_at)
            if now < window_open:
                add("WINDOW_NOT_OPEN")
            if now > window_close:
                add("WINDOW_CLOSED")
        if draft is None:
            add("NO_DRAFT")
        else:
            if not draft.attachment.file_name or not draft.attachment.sha256 or draft.attachment.byte_size <= 0:
                add("DRAFT_ATTACHMENT_MISSING")
            problem = _attachment_problem(
                draft.attachment.content_type, draft.attachment.byte_size, draft.attachment.sha256,
                draft.attachment.content_text, draft.attachment.content_mode,
            )
            if problem:
                add(problem[0])
            if current is not None and draft.assignment_version_number != current.version_number:
                add("STALE_ASSIGNMENT_VERSION")

        effective_due = None
        extension_ref = None
        would_be_status = None
        seconds_late = 0
        window_open_flag = False
        if basis is not None:
            effective_due, extension_ref = self._effective_due(assignment_ref, basis.due_at)
            would_be_status, seconds_late = self._late_verdict(self._now_iso(), effective_due)
            window_open_flag = (
                _parse_instant(basis.submission_window_open_at) <= now <= _parse_instant(basis.submission_window_close_at)
            )
        return {
            "codes": codes,
            "roster": roster,
            "basis": basis,
            "current": current,
            "latest": latest,
            "draft": draft,
            "effective_due_at": effective_due,
            "governing_extension_ref": extension_ref,
            "would_be_late_status": would_be_status,
            "seconds_late": seconds_late,
            "window_open": window_open_flag,
        }

    # ---------------- serializers ----------------
    @staticmethod
    def _attachment_view(attachment: SubmissionAttachment) -> dict:
        return {
            "attachment_ref": attachment.attachment_ref,
            "file_name": attachment.file_name,
            "content_type": attachment.content_type,
            "byte_size": attachment.byte_size,
            "sha256": attachment.sha256,
            **attachment.content_evidence(),
        }

    @staticmethod
    def _draft_view(draft: SubmissionDraft) -> dict:
        return {
            "draft_id": draft.draft_id,
            "assignment_ref": draft.assignment_ref,
            "assignment_version_number": draft.assignment_version_number,
            "assignment_version_label": draft.assignment_version_label,
            "note_to_tutor": draft.note_to_tutor,
            "attachment": {**draft.attachment.model_dump(), **draft.attachment.content_evidence()},
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _version_view(self, version: SubmissionVersion) -> dict:
        attachment = self._attachment_of(version)
        payload = {
            "submission_version_ref": version.submission_version_ref,
            "submission_ref": version.submission_ref,
            "version_number": version.version_number,
            "learner_ref": version.learner_ref,
            "assignment_ref": version.assignment_ref,
            "assignment_version_number": version.assignment_version_number,
            "assignment_version_label": version.assignment_version_label,
            "extension_ref_used": version.extension_ref_used,
            "due_basis_at": version.due_basis_at,
            "late_status": version.late_status,
            "late_status_at_receipt": version.late_status_at_receipt,
            "seconds_late": version.seconds_late,
            "received_at": version.received_at,
            "received_at_local": version.received_at_local,
            "is_current": version.is_current,
            "is_replacement": version.is_replacement,
            "supersedes_version_number": version.supersedes_version_number,
            "note_to_tutor": version.note_to_tutor,
            "withdrawn_at": version.withdrawn_at,
            "withdrawal_reason_code": version.withdrawal_reason_code,
            "withdrawal_note": version.withdrawal_note,
            "attachment": (
                {
                    **self._attachment_view(attachment),
                    "recorded_at": attachment.recorded_at,
                }
                if attachment is not None
                else None
            ),
        }
        return payload

    def _version_brief(self, version: SubmissionVersion) -> dict:
        attachment = self._attachment_of(version)
        return {
            "submission_version_ref": version.submission_version_ref,
            "version_number": version.version_number,
            "is_current": version.is_current,
            "is_replacement": version.is_replacement,
            "supersedes_version_number": version.supersedes_version_number,
            "received_at": version.received_at,
            "late_status": version.late_status,
            "late_status_at_receipt": version.late_status_at_receipt,
            "due_basis_at": version.due_basis_at,
            "seconds_late": version.seconds_late,
            "withdrawn_at": version.withdrawn_at,
            "attachment": (
                {
                    "file_name": attachment.file_name,
                    "byte_size": attachment.byte_size,
                    "sha256": attachment.sha256,
                    **attachment.content_evidence(),
                }
                if attachment is not None
                else None
            ),
        }

    @staticmethod
    def _num(value: float):
        return int(value) if float(value).is_integer() else float(value)

    # ---------------- mirror ingestion ----------------
    @tool
    def record_roster_enrollment(
        self,
        roster_ref: str,
        roster_version: int,
        course_code: str,
        section_code: str,
        term_code: str,
        tutor_staff_ref: str,
        enrollment_status: Literal["ACTIVE", "SUSPENDED", "WITHDRAWN", "COMPLETED"],
        effective_from: str,
    ) -> dict:
        """Ingest a RosterDesk roster version so the learner's enrollment, section and tutor are known.

        Args:
            roster_ref: RosterDesk roster reference, e.g. RST-2026-0142.
            roster_version: Monotone roster version; must exceed the highest held for this roster_ref.
            course_code: Course code, e.g. DATA-110-EN.
            section_code: Section code, e.g. 01.
            term_code: Term code, e.g. 2026-SU.
            tutor_staff_ref: Assigned tutor staff reference, e.g. Daniel Ortiz.
            enrollment_status: ACTIVE, SUSPENDED, WITHDRAWN or COMPLETED; only ACTIVE admits a new submission.
            effective_from: Timezone-aware ISO-8601 instant the enrollment takes effect; not later than now.

        Returns:
            The stored roster mirror with is_governing true, or an error object with a coded refusal.
        """
        for name, value in (
            ("roster_ref", roster_ref),
            ("course_code", course_code),
            ("section_code", section_code),
            ("term_code", term_code),
            ("tutor_staff_ref", tutor_staff_ref),
        ):
            if not isinstance(value, str) or not value.strip():
                return self._error("INVALID_ARGUMENT", f"{name} must be a non-empty string", name)
        if not _is_int(roster_version) or roster_version < 1:
            return self._error("INVALID_ARGUMENT", "roster_version must be a positive integer", "roster_version")
        if enrollment_status not in ("ACTIVE", "SUSPENDED", "WITHDRAWN", "COMPLETED"):
            return self._error(
                "INVALID_ENROLLMENT_STATUS",
                f"enrollment_status {enrollment_status!r} is not ACTIVE, SUSPENDED, WITHDRAWN or COMPLETED",
                "enrollment_status",
            )
        try:
            effective = _parse_instant(effective_from)
        except Exception:
            return self._error("INVALID_INSTANT", "effective_from must be a timezone-aware ISO-8601 instant", "effective_from")
        if effective > self._now():
            return self._error(
                "ROSTER_NOT_YET_EFFECTIVE",
                f"effective_from {effective_from} is later than the current instant {self.config.current_time}",
                "effective_from",
            )
        held = [r.roster_version for r in self.config.roster_mirrors.values() if r.roster_ref == roster_ref]
        if held and roster_version <= max(held):
            return self._error(
                "STALE_ROSTER_VERSION",
                f"roster_version {roster_version} is not newer than the stored version {max(held)}",
                "roster_version",
            )
        mirror = RosterEnrollmentMirror(
            mirror_id=f"{roster_ref}-v{roster_version}",
            roster_ref=roster_ref,
            roster_version=roster_version,
            learner_ref=self.config.learner.learner_ref,
            course_code=course_code,
            section_code=section_code,
            term_code=term_code,
            tutor_staff_ref=tutor_staff_ref,
            enrollment_status=enrollment_status,
            effective_from=_utc_iso(effective),
            recorded_at=self._now_iso(),
            is_governing=True,
        )
        for row in self.config.roster_mirrors.values():
            if row.learner_ref == self.config.learner.learner_ref:
                row.is_governing = False
        self.config.roster_mirrors[mirror.mirror_id] = mirror
        return {
            "roster_ref": mirror.roster_ref,
            "roster_version": mirror.roster_version,
            "learner_ref": mirror.learner_ref,
            "course_code": mirror.course_code,
            "section_code": mirror.section_code,
            "term_code": mirror.term_code,
            "tutor_staff_ref": mirror.tutor_staff_ref,
            "enrollment_status": mirror.enrollment_status,
            "effective_from": mirror.effective_from,
            "is_governing": mirror.is_governing,
            "recorded_at": mirror.recorded_at,
        }

    @tool
    def record_assignment_version(
        self,
        assignment_ref: str,
        version_number: int,
        version_label: str,
        assignment_status: Literal["DRAFT", "PUBLISHED", "CLOSED"],
        course_code: str,
        section_code: str,
        term_code: str,
        title: str,
        due_at: str,
        due_time_zone: str,
        submission_window_open_at: str,
        submission_window_close_at: str,
        max_points: float,
        rubric_criteria: List[Dict[str, Union[str, int, float]]],
        attachments: List[Dict[str, str]],
        published_at: str,
        mirror_standing: Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"],
    ) -> dict:
        """Ingest an AssignmentBoard version so the learner has a marking basis to pin a draft to.

        Args:
            assignment_ref: Assignment identity, e.g. A3.
            version_number: Assignment version number; must exceed the highest held for this assignment_ref.
            version_label: Display label, e.g. A3-v1.
            assignment_status: DRAFT, PUBLISHED or CLOSED; only PUBLISHED admits a submission.
            course_code: Course code, e.g. DATA-110-EN.
            section_code: Section code, e.g. 01.
            term_code: Term code, e.g. 2026-SU.
            title: Assignment title.
            due_at: Base due instant, timezone-aware, e.g. 2026-07-24T23:59:00-04:00.
            due_time_zone: Deadline time zone, normally America/New_York.
            submission_window_open_at: Earliest admissible receipt instant.
            submission_window_close_at: Latest admissible receipt instant; must be after the open instant.
            max_points: Total rubric points, greater than zero.
            rubric_criteria: Ordered objects {criterion_ref, position, description, points} summing to max_points.
            attachments: Objects {file_name, role_code, sha256}; may be empty.
            published_at: Instant AssignmentBoard published the version; not later than now.
            mirror_standing: CURRENT, SUPERSEDED or WITHDRAWN; only CURRENT becomes the pinnable basis.

        Returns:
            The stored basis mirror, or an error object with a coded refusal.
        """
        for name, value in (
            ("assignment_ref", assignment_ref),
            ("version_label", version_label),
            ("course_code", course_code),
            ("section_code", section_code),
            ("term_code", term_code),
            ("title", title),
            ("due_time_zone", due_time_zone),
        ):
            if not isinstance(value, str) or not value.strip():
                return self._error("INVALID_ARGUMENT", f"{name} must be a non-empty string", name)
        if not _is_int(version_number) or version_number < 1:
            return self._error("INVALID_ARGUMENT", "version_number must be a positive integer", "version_number")
        if assignment_status not in ("DRAFT", "PUBLISHED", "CLOSED"):
            return self._error(
                "INVALID_ASSIGNMENT_STATUS",
                f"assignment_status {assignment_status!r} is not DRAFT, PUBLISHED or CLOSED",
                "assignment_status",
            )
        if mirror_standing not in ("CURRENT", "SUPERSEDED", "WITHDRAWN"):
            return self._error(
                "INVALID_MIRROR_STANDING",
                f"mirror_standing {mirror_standing!r} is not CURRENT, SUPERSEDED or WITHDRAWN",
                "mirror_standing",
            )
        try:
            due = _parse_instant(due_at)
            window_open = _parse_instant(submission_window_open_at)
            window_close = _parse_instant(submission_window_close_at)
            published = _parse_instant(published_at)
        except Exception:
            return self._error("INVALID_INSTANT", "due_at, window and published_at must be timezone-aware ISO-8601 instants", "due_at")
        if published > self._now():
            return self._error(
                "PUBLISHED_AT_IN_FUTURE",
                f"published_at {published_at} is later than the current instant {self.config.current_time}",
                "published_at",
            )
        if window_close <= window_open:
            return self._error(
                "WINDOW_INVALID",
                f"submission_window_close_at {submission_window_close_at} must be after submission_window_open_at {submission_window_open_at}",
                "submission_window_close_at",
            )
        if not _is_number(max_points) or max_points <= 0:
            return self._error("MAX_POINTS_INVALID", "max_points must be a positive number", "max_points")
        if not isinstance(rubric_criteria, list) or not isinstance(attachments, list):
            return self._error("INVALID_ARGUMENT", "rubric_criteria and attachments must be lists", "rubric_criteria")
        criteria: List[RubricCriterion] = []
        for index, raw in enumerate(rubric_criteria):
            if not isinstance(raw, dict):
                return self._error("INVALID_ARGUMENT", f"rubric_criteria[{index}] must be an object", "rubric_criteria")
            ref = raw.get("criterion_ref")
            position = raw.get("position")
            description = raw.get("description")
            points = raw.get("points")
            if not isinstance(ref, str) or not ref.strip():
                return self._error("INVALID_ARGUMENT", f"rubric_criteria[{index}].criterion_ref must be a non-empty string", "rubric_criteria")
            if not _is_int(position) or position < 1:
                return self._error("INVALID_ARGUMENT", f"rubric_criteria[{index}].position must be a positive integer", "rubric_criteria")
            if not isinstance(description, str) or not description.strip():
                return self._error("INVALID_ARGUMENT", f"rubric_criteria[{index}].description must be a non-empty string", "rubric_criteria")
            if not _is_number(points) or points < 0:
                return self._error("INVALID_ARGUMENT", f"rubric_criteria[{index}].points must be a non-negative number", "rubric_criteria")
            criteria.append(
                RubricCriterion(criterion_ref=ref, position=position, description=description, points=float(points))
            )
        if len({c.criterion_ref for c in criteria}) != len(criteria):
            return self._error("INVALID_ARGUMENT", "rubric criterion_ref values must be unique", "rubric_criteria")
        total = sum(c.points for c in criteria)
        if abs(total - float(max_points)) > 1e-9:
            return self._error(
                "RUBRIC_POINTS_MISMATCH",
                f"rubric criteria total {self._num(total)} but max_points is {self._num(float(max_points))}",
                "rubric_criteria",
            )
        files: List[AssignmentFile] = []
        for index, raw in enumerate(attachments):
            if not isinstance(raw, dict):
                return self._error("INVALID_ARGUMENT", f"attachments[{index}] must be an object", "attachments")
            file_name = raw.get("file_name")
            role_code = raw.get("role_code")
            digest = raw.get("sha256")
            if not isinstance(file_name, str) or not file_name.strip():
                return self._error("INVALID_ARGUMENT", f"attachments[{index}].file_name must be a non-empty string", "attachments")
            if not isinstance(role_code, str) or not role_code.strip():
                return self._error("INVALID_ARGUMENT", f"attachments[{index}].role_code must be a non-empty string", "attachments")
            if not _is_sha256(digest):
                return self._error("CHECKSUM_FORMAT_INVALID", f"attachments[{index}].sha256 must be lowercase 64-hex", "attachments")
            files.append(AssignmentFile(file_name=file_name, role_code=role_code, sha256=digest))
        held = [b.version_number for b in self.config.assignment_bases.values() if b.assignment_ref == assignment_ref]
        if held and version_number <= max(held):
            return self._error(
                "VERSION_NOT_NEWER",
                f"version_number {version_number} is not newer than the stored version {max(held)}",
                "version_number",
            )
        basis = AssignmentBasisMirror(
            basis_id=f"{assignment_ref}-v{version_number}",
            assignment_ref=assignment_ref,
            version_number=version_number,
            version_label=version_label,
            assignment_status=assignment_status,
            course_code=course_code,
            section_code=section_code,
            term_code=term_code,
            title=title,
            due_at=_utc_iso(due),
            due_time_zone=due_time_zone,
            submission_window_open_at=_utc_iso(window_open),
            submission_window_close_at=_utc_iso(window_close),
            max_points=float(max_points),
            rubric_criteria=criteria,
            attachments=files,
            published_at=_utc_iso(published),
            mirror_standing=mirror_standing,
            recorded_at=self._now_iso(),
        )
        if mirror_standing == "CURRENT":
            for row in self.config.assignment_bases.values():
                if row.assignment_ref == assignment_ref and row.mirror_standing == "CURRENT":
                    row.mirror_standing = "SUPERSEDED"
        self.config.assignment_bases[basis.basis_id] = basis
        return {
            "assignment_ref": basis.assignment_ref,
            "version_number": basis.version_number,
            "version_label": basis.version_label,
            "assignment_status": basis.assignment_status,
            "course_code": basis.course_code,
            "section_code": basis.section_code,
            "term_code": basis.term_code,
            "title": basis.title,
            "due_at": basis.due_at,
            "due_time_zone": basis.due_time_zone,
            "submission_window_open_at": basis.submission_window_open_at,
            "submission_window_close_at": basis.submission_window_close_at,
            "max_points": self._num(basis.max_points),
            "rubric_criteria": [
                {
                    "criterion_ref": c.criterion_ref,
                    "position": c.position,
                    "description": c.description,
                    "points": self._num(c.points),
                }
                for c in basis.rubric_criteria
            ],
            "attachments": [
                {"file_name": f.file_name, "role_code": f.role_code, "sha256": f.sha256}
                for f in basis.attachments
            ],
            "mirror_standing": basis.mirror_standing,
            "published_at": basis.published_at,
            "recorded_at": basis.recorded_at,
        }

    @tool
    def record_extension_decision(
        self,
        extension_ref: str,
        assignment_ref: str,
        status: Literal["REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"],
        original_due_at: str,
        requested_at: str,
        decided_at: str,
        decided_by_staff_ref: str,
        new_due_at: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Ingest an ExtensionDesk decision so the effective due instant matches the extension standing.

        Args:
            extension_ref: ExtensionDesk reference, e.g. EXT-2026-0311; a later decision replaces its standing.
            assignment_ref: Assignment the decision applies to; must already have a recorded basis.
            status: REQUESTED, APPROVED, DECLINED or WITHDRAWN; only APPROVED moves the effective due instant.
            original_due_at: Timezone-aware due instant the request was made against.
            requested_at: Timezone-aware instant the learner requested the extension; not later than decided_at.
            decided_at: Timezone-aware instant the administrator decided; not later than now.
            decided_by_staff_ref: Administrator staff reference that made the decision.
            new_due_at: Decided due instant; required for APPROVED and never earlier than original_due_at.
            reason_note: Optional administrator note.

        Returns:
            The stored decision with the versions whose late verdict was recomputed, or a coded error object.
        """
        for name, value in (
            ("extension_ref", extension_ref),
            ("assignment_ref", assignment_ref),
            ("decided_by_staff_ref", decided_by_staff_ref),
        ):
            if not isinstance(value, str) or not value.strip():
                return self._error("INVALID_ARGUMENT", f"{name} must be a non-empty string", name)
        if status not in ("REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"):
            return self._error(
                "INVALID_EXTENSION_STATUS",
                f"status {status!r} is not REQUESTED, APPROVED, DECLINED or WITHDRAWN",
                "status",
            )
        if self._latest_basis(assignment_ref) is None:
            return self._error(
                "BASIS_NOT_RECORDED",
                f"no assignment basis is recorded for {assignment_ref}",
                "assignment_ref",
            )
        try:
            original_due = _parse_instant(original_due_at)
            requested = _parse_instant(requested_at)
            decided = _parse_instant(decided_at)
            new_due = _parse_instant(new_due_at) if isinstance(new_due_at, str) and new_due_at.strip() else None
        except Exception:
            return self._error("INVALID_INSTANT", "original_due_at, requested_at, decided_at and new_due_at must be timezone-aware ISO-8601 instants", "decided_at")
        if decided > self._now():
            return self._error(
                "DECIDED_AT_IN_FUTURE",
                f"decided_at {decided_at} is later than the current instant {self.config.current_time}",
                "decided_at",
            )
        if requested > decided:
            return self._error(
                "REQUESTED_AFTER_DECIDED",
                f"requested_at {requested_at} is later than decided_at {decided_at}",
                "requested_at",
            )
        if status == "APPROVED" and new_due is None:
            return self._error("EXTENSION_DUE_MISSING", "an APPROVED extension requires new_due_at", "new_due_at")
        if new_due is not None and new_due < original_due:
            return self._error(
                "EXTENSION_SHORTENS_DUE",
                f"new_due_at {new_due_at} is earlier than original_due_at {original_due_at}",
                "new_due_at",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return self._error("INVALID_ARGUMENT", "reason_note must be a string when supplied", "reason_note")
        decision = ExtensionDecisionMirror(
            extension_ref=extension_ref,
            learner_ref=self.config.learner.learner_ref,
            assignment_ref=assignment_ref,
            status=status,
            original_due_at=_utc_iso(original_due),
            new_due_at=_utc_iso(new_due) if new_due is not None else None,
            requested_at=_utc_iso(requested),
            decided_at=_utc_iso(decided),
            decided_by_staff_ref=decided_by_staff_ref,
            reason_note=reason_note,
            is_governing=False,
            recorded_at=self._now_iso(),
        )
        self.config.extension_decisions[decision.extension_ref] = decision
        governing = self._governing_extension(assignment_ref)
        for row in self._decisions_for(assignment_ref):
            row.is_governing = governing is not None and row.extension_ref == governing.extension_ref
        recomputed = self._recompute_late(assignment_ref)
        return {
            "extension_ref": decision.extension_ref,
            "assignment_ref": decision.assignment_ref,
            "status": decision.status,
            "original_due_at": decision.original_due_at,
            "new_due_at": decision.new_due_at,
            "requested_at": decision.requested_at,
            "decided_at": decision.decided_at,
            "decided_by_staff_ref": decision.decided_by_staff_ref,
            "reason_note": decision.reason_note,
            "is_governing": decision.is_governing,
            "recorded_at": decision.recorded_at,
            "recomputed_versions": recomputed,
        }

    # ---------------- context reads ----------------
    def _basis_view(self, basis: AssignmentBasisMirror) -> dict:
        return {
            "assignment_ref": basis.assignment_ref,
            "version_number": basis.version_number,
            "version_label": basis.version_label,
            "assignment_status": basis.assignment_status,
            "course_code": basis.course_code,
            "section_code": basis.section_code,
            "term_code": basis.term_code,
            "title": basis.title,
            "due_at": basis.due_at,
            "due_time_zone": basis.due_time_zone,
            "submission_window_open_at": basis.submission_window_open_at,
            "submission_window_close_at": basis.submission_window_close_at,
            "max_points": self._num(basis.max_points),
            "rubric_criteria": [
                {
                    "criterion_ref": c.criterion_ref,
                    "position": c.position,
                    "description": c.description,
                    "points": self._num(c.points),
                }
                for c in basis.rubric_criteria
            ],
            "attachments": [
                {"file_name": f.file_name, "role_code": f.role_code, "sha256": f.sha256}
                for f in basis.attachments
            ],
            "published_at": basis.published_at,
            "mirror_standing": basis.mirror_standing,
            "recorded_at": basis.recorded_at,
        }

    @tool
    def get_learner_profile(self) -> dict:
        """Show whose desk this is: the signed-in learner, governing roster, cases and unsent drafts.

        Returns:
            The learner account, the governing roster mirror (or null), the submission cases with their current
            version pointers, the unsent drafts with their pinned assignment version, and any pending_draft_discards
            (assignment_ref, draft_id, file_name, sha256, pinned version label, discarded_at) not yet filed on a case.
        """
        roster = self._governing_roster()
        cases = [
            {
                "submission_ref": c.submission_ref,
                "assignment_ref": c.assignment_ref,
                "latest_version_number": c.latest_version_number,
                "current_version_number": c.current_version_number,
            }
            for c in sorted(self.config.submission_cases.values(), key=lambda c: c.submission_ref)
            if c.learner_ref == self.config.learner.learner_ref
        ]
        drafts = [
            {
                "draft_id": d.draft_id,
                "assignment_ref": d.assignment_ref,
                "assignment_version_number": d.assignment_version_number,
                "updated_at": d.updated_at,
            }
            for d in sorted(self.config.submission_drafts.values(), key=lambda d: d.draft_id)
            if d.learner_ref == self.config.learner.learner_ref
        ]
        pending_discards = [
            {
                "pending_ref": p.pending_ref,
                "assignment_ref": p.assignment_ref,
                "draft_id": p.draft_id,
                "file_name": p.file_name,
                "sha256": p.sha256,
                "assignment_version_number": p.assignment_version_number,
                "assignment_version_label": p.assignment_version_label,
                "discarded_at": p.discarded_at,
            }
            for p in sorted(
                self.config.pending_draft_discards.values(), key=lambda p: (p.discarded_at, p.pending_ref)
            )
        ]
        return {
            "learner": {
                "learner_ref": self.config.learner.learner_ref,
                "display_name": self.config.learner.display_name,
                "sign_in_email": self.config.learner.sign_in_email,
            },
            "governing_roster": (
                {
                    "roster_ref": roster.roster_ref,
                    "roster_version": roster.roster_version,
                    "learner_ref": roster.learner_ref,
                    "course_code": roster.course_code,
                    "section_code": roster.section_code,
                    "term_code": roster.term_code,
                    "tutor_staff_ref": roster.tutor_staff_ref,
                    "enrollment_status": roster.enrollment_status,
                    "effective_from": roster.effective_from,
                }
                if roster is not None
                else None
            ),
            "submission_cases": cases,
            "drafts": drafts,
            "pending_draft_discards": pending_discards,
        }

    @tool
    def get_submission_basis(self, assignment_ref: str) -> dict:
        """Read the marking basis in force: current published version, extensions and effective due instant.

        Args:
            assignment_ref: Assignment identity, e.g. A3, from get_learner_profile or a case read.

        Returns:
            The current basis with due instant, window, rubric and file digests, every extension standing,
            effective_due_at, whether a hand-in is permitted now and the blocking codes when it is not.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._error("INVALID_ARGUMENT", "assignment_ref must be a non-empty string", "assignment_ref")
        latest = self._latest_basis(assignment_ref)
        if latest is None:
            return self._error(
                "BASIS_NOT_RECORDED",
                f"no assignment basis is recorded for {assignment_ref}",
                "assignment_ref",
            )
        current = self._current_basis(assignment_ref)
        basis = current if current is not None else latest
        admissibility = self._admissibility(assignment_ref)
        decisions = [
            {
                "extension_ref": d.extension_ref,
                "status": d.status,
                "new_due_at": d.new_due_at,
                "decided_at": d.decided_at,
                "is_governing": d.is_governing,
            }
            for d in self._decisions_for(assignment_ref)
        ]
        return {
            "assignment_ref": assignment_ref,
            "basis": self._basis_view(basis),
            "basis_is_current": current is not None,
            "extension_decisions": decisions,
            "effective_due_at": admissibility["effective_due_at"],
            "governing_extension_ref": admissibility["governing_extension_ref"],
            "window_open": admissibility["window_open"],
            "would_be_late_status": admissibility["would_be_late_status"],
            "seconds_late_now": admissibility["seconds_late"],
            "submission_permitted": not admissibility["codes"],
            "blocking_codes": admissibility["codes"],
        }

    @tool
    def get_current_submission(self, assignment_ref: str) -> dict:
        """Read the exact submission version the tutor assesses, with attachment digest and late basis.

        Args:
            assignment_ref: Assignment identity, e.g. A3.

        Returns:
            current_version with every handoff field and its attachment, or null with the latest withdrawn
            version, so the reader sees that replacement work is required; latest_version_number is always reported.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._error("INVALID_ARGUMENT", "assignment_ref must be a non-empty string", "assignment_ref")
        case = self._case(assignment_ref)
        if case is None:
            return {
                "submission_ref": None,
                "assignment_ref": assignment_ref,
                "latest_version_number": 0,
                "current_version_number": None,
                "current_version": None,
                "latest_version": None,
            }
        versions = self._versions_of(case.submission_ref)
        latest = versions[-1] if versions else None
        current = None
        if case.current_version_number is not None:
            current = next(
                (v for v in versions if v.version_number == case.current_version_number), None
            )
        return {
            "submission_ref": case.submission_ref,
            "assignment_ref": case.assignment_ref,
            "latest_version_number": case.latest_version_number,
            "current_version_number": case.current_version_number,
            "current_version": self._version_view(current) if current is not None else None,
            "latest_version": self._version_view(latest) if latest is not None else None,
        }

    @tool
    def list_submission_versions(self, assignment_ref: str, include_withdrawn: bool = True) -> dict:
        """List the ordered version history of the learner's case for an assignment.

        Args:
            assignment_ref: Assignment identity, e.g. A3.
            include_withdrawn: Whether to include WITHDRAWN versions; defaults to true so history stays inspectable.

        Returns:
            submission_ref, latest_version_number, current_version_number and versions ordered ascending, each with
            status, receipt instant and attachment digest; an empty list when no case exists.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._error("INVALID_ARGUMENT", "assignment_ref must be a non-empty string", "assignment_ref")
        if not isinstance(include_withdrawn, bool):
            return self._error("INVALID_ARGUMENT", "include_withdrawn must be a boolean", "include_withdrawn")
        case = self._case(assignment_ref)
        if case is None:
            return {
                "submission_ref": None,
                "assignment_ref": assignment_ref,
                "latest_version_number": 0,
                "current_version_number": None,
                "versions": [],
            }
        versions = [
            self._version_brief(v)
            for v in self._versions_of(case.submission_ref)
            if include_withdrawn or v.late_status != "WITHDRAWN"
        ]
        return {
            "submission_ref": case.submission_ref,
            "assignment_ref": case.assignment_ref,
            "latest_version_number": case.latest_version_number,
            "current_version_number": case.current_version_number,
            "versions": versions,
        }

    def _version_by_ref(self, submission_version_ref: str):
        version = self.config.submission_versions.get(submission_version_ref)
        if version is None:
            return None, self._error(
                "VERSION_NOT_FOUND",
                f"no submission version {submission_version_ref} for this learner",
                "submission_version_ref",
            )
        if version.learner_ref != self.config.learner.learner_ref:
            return None, self._error(
                "NOT_YOUR_SUBMISSION",
                f"submission version {submission_version_ref} does not belong to the signed-in learner",
                "submission_version_ref",
            )
        return version, None

    @tool
    def get_submission_version(self, submission_version_ref: str) -> dict:
        """Read one exact submission version, including its withdrawal record and late-basis evidence.

        Args:
            submission_version_ref: Exact version identifier such as S-2026-0719-v2, from
                get_current_submission or list_submission_versions.

        Returns:
            Every version field with the pinned basis label and the attachment (reference, name, content type,
            byte size, digest, recorded_at); withdrawn versions stay fully readable.
        """
        if not isinstance(submission_version_ref, str) or not submission_version_ref.strip():
            return self._error("INVALID_ARGUMENT", "submission_version_ref must be a non-empty string", "submission_version_ref")
        version, error = self._version_by_ref(submission_version_ref)
        if error is not None:
            return error
        return self._version_view(version)

    @tool
    def get_submission_attachment(self, submission_version_ref: str) -> dict:
        """Read exact complete UTF-8 evidence or explicitly unverified external metadata and preview.

        Args:
            submission_version_ref: Version whose attachment is wanted, e.g. S-2026-0719-v2.

        Returns:
            The attachment metadata, digest, content_text and content_mode, content_verified and verification_status,
            recorded_at, plus the owning version's late_status and is_current. Preview bytes cannot verify the file.
        """
        if not isinstance(submission_version_ref, str) or not submission_version_ref.strip():
            return self._error("INVALID_ARGUMENT", "submission_version_ref must be a non-empty string", "submission_version_ref")
        version, error = self._version_by_ref(submission_version_ref)
        if error is not None:
            return error
        attachment = self._attachment_of(version)
        if attachment is None:
            return self._error(
                "ATTACHMENT_NOT_FOUND",
                f"submission version {submission_version_ref} has no recorded attachment {version.attachment_ref}",
                "submission_version_ref",
            )
        return {
            **self._attachment_view(attachment),
            "submission_version_ref": attachment.submission_version_ref,
            "content_text": attachment.content_text,
            "recorded_at": attachment.recorded_at,
            "version_late_status": version.late_status,
            "version_is_current": version.is_current,
        }

    @tool
    def get_submission_draft(self, assignment_ref: str) -> dict:
        """Read the unsent working copy the learner last left for an assignment.

        Args:
            assignment_ref: Assignment identity, e.g. A3.

        Returns:
            has_draft plus the draft (id, pinned version and label, note, attachment with digest, text and content mode,
            created_at and updated_at), or draft null when none exists.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._error("INVALID_ARGUMENT", "assignment_ref must be a non-empty string", "assignment_ref")
        draft = self._draft(assignment_ref)
        if draft is None:
            return {"has_draft": False, "assignment_ref": assignment_ref, "draft": None}
        return {"has_draft": True, "assignment_ref": assignment_ref, "draft": self._draft_view(draft)}

    def _pending_discard_views(self, assignment_ref: str) -> List[dict]:
        """Deferred DRAFT_DISCARDED rows for one assignment, readable before any case exists."""
        rows = sorted(
            (
                p
                for p in self.config.pending_draft_discards.values()
                if p.assignment_ref == assignment_ref
            ),
            key=lambda p: (p.discarded_at, p.pending_ref),
        )
        views: List[dict] = []
        for pending in rows:
            detail = EventDetail(
                file_name=pending.file_name,
                sha256=pending.sha256,
                assignment_version_number=pending.assignment_version_number,
            )
            views.append(
                {
                    "event_ref": pending.pending_ref,
                    "pending_ref": pending.pending_ref,
                    "pending": True,
                    "event_type": "DRAFT_DISCARDED",
                    "submission_version_ref": None,
                    "assignment_ref": pending.assignment_ref,
                    "draft_id": pending.draft_id,
                    "occurred_at": pending.discarded_at,
                    "discarded_at": pending.discarded_at,
                    "file_name": pending.file_name,
                    "sha256": pending.sha256,
                    "assignment_version_number": pending.assignment_version_number,
                    "assignment_version_label": pending.assignment_version_label,
                    "summary": (
                        f"Discarded draft {pending.draft_id} pinning {pending.assignment_version_label}"
                    ),
                    "detail": detail.model_dump(),
                }
            )
        return views

    @tool
    def list_submission_events(self, assignment_ref: str) -> dict:
        """List the append-only event trail of the learner's case for an assignment.

        Args:
            assignment_ref: Assignment whose case trail is wanted, e.g. A3.

        Returns:
            submission_ref (null when no case exists) and events ordered by occurred_at ascending, each with
            event_ref, event_type, submission_version_ref, occurred_at, summary and detail; a draft discarded
            before the assignment had any case is listed here immediately as a DRAFT_DISCARDED entry marked
            pending true, carrying its assignment_ref, draft_id, file_name, sha256 and pinned version label.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._error("INVALID_ARGUMENT", "assignment_ref must be a non-empty string", "assignment_ref")
        case = self._case(assignment_ref)
        payloads: List[dict] = []
        if case is not None:
            rows = [
                e
                for e in self.config.submission_events.values()
                if e.submission_ref == case.submission_ref
            ]
            rows.sort(key=lambda e: (e.occurred_at, e.event_ref))
            payloads.extend(
                {
                    "event_ref": e.event_ref,
                    "event_type": e.event_type,
                    "submission_version_ref": e.submission_version_ref,
                    "occurred_at": e.occurred_at,
                    "summary": e.summary,
                    "detail": e.detail.model_dump(),
                }
                for e in rows
            )
        payloads.extend(self._pending_discard_views(assignment_ref))
        payloads.sort(key=lambda p: (p["occurred_at"], p["event_ref"] or ""))
        return {
            "submission_ref": case.submission_ref if case is not None else None,
            "assignment_ref": assignment_ref,
            "events": payloads,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Read the closed code sets, file limits and time-zone convention every write validates against.

        Returns:
            The submission, extension and assignment statuses, mirror standings, withdrawal reason codes,
            accepted content types, max_attachment_bytes, the time zone with term dates, and the current clock
            rendered in UTC and America/New_York local time.
        """
        now = self._now()
        return {
            "submission_statuses": ["RECEIVED", "LATE", "WITHDRAWN"],
            "extension_statuses": ["REQUESTED", "APPROVED", "DECLINED", "WITHDRAWN"],
            "assignment_statuses": ["DRAFT", "PUBLISHED", "CLOSED"],
            "mirror_standings": ["CURRENT", "SUPERSEDED", "WITHDRAWN"],
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "accepted_content_types": list(ACCEPTED_CONTENT_TYPES),
            "max_attachment_bytes": MAX_ATTACHMENT_BYTES,
            "content_modes": ["preview", "complete"],
            "complete_text_content_types": list(COMPLETE_TEXT_CONTENT_TYPES),
            "content_integrity_note": "Use compute_text_checksum on exact text, then save in complete mode. Preview/external bytes are never verified.",
            "time_zone": LOCAL_TZ_NAME,
            "term_start_date": TERM_START_DATE,
            "term_end_date": TERM_END_DATE,
            "current_time": self.config.current_time,
            "current_time_local": _local_iso(now),
        }

    def _restore(self, snapshot: dict) -> None:
        self.config = MainModel(**snapshot)

    def _revalidate(self, snapshot: dict, field: str):
        try:
            self.config = MainModel(**self.config.model_dump())
        except Exception as exc:  # pragma: no cover - defensive
            self._restore(snapshot)
            return self._error("INVALID_STATE", f"the resulting record would be invalid: {exc}", field)
        return None

    def _next_draft_id(self) -> str:
        day = _local_iso(self._now())[:10].replace("-", "")
        seq = 0
        for ref in self.config.submission_drafts:
            match = re.fullmatch(rf"DRF-{day}-(\d+)", ref)
            if match:
                seq = max(seq, int(match.group(1)))
        while True:
            seq += 1
            candidate = f"DRF-{day}-{seq:02d}"
            if candidate not in self.config.submission_drafts:
                return candidate

    def _next_pending_ref(self) -> str:
        seq = 0
        for ref in self.config.pending_draft_discards:
            match = re.fullmatch(r"PND-(\d+)", ref)
            if match:
                seq = max(seq, int(match.group(1)))
        while True:
            seq += 1
            candidate = f"PND-{seq:04d}"
            if candidate not in self.config.pending_draft_discards:
                return candidate

    def _new_case_ref(self, assignment_ref: str) -> str:
        day = _local_iso(self._now())[:10].replace("-", "")
        base = f"S-{day}"
        if base not in self.config.submission_cases:
            return base
        candidate = f"{base}-{assignment_ref}"
        suffix = 2
        while candidate in self.config.submission_cases:
            candidate = f"{base}-{assignment_ref}-{suffix}"
            suffix += 1
        return candidate

    @tool
    def compute_text_checksum(self, content_text: str) -> dict:
        """Compute the exact UTF-8 byte size and SHA-256 for a complete text artifact without saving or changing it.

        Args:
            content_text: Full text to encode as UTF-8, including exact whitespace and line endings. Nothing is normalized.

        Returns:
            encoding, byte_size and sha256 for use with save_submission_draft in complete mode. No state changes.
        """
        if not isinstance(content_text, str):
            return self._error("INVALID_ARGUMENT", "content_text must be a string", "content_text")
        try:
            byte_size, digest = _text_checksum(content_text)
        except UnicodeEncodeError:
            return self._error("CONTENT_ENCODING_INVALID", "content_text must encode as UTF-8", "content_text")
        return {"encoding": "utf-8", "byte_size": byte_size, "sha256": digest}

    @tool
    def save_submission_draft(
        self,
        assignment_ref: str,
        assignment_version_number: int,
        file_name: str,
        content_type: Literal[
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "application/pdf",
            "text/csv",
            "application/zip",
            "application/x-ipynb+json",
        ],
        byte_size: int,
        sha256: str,
        note_to_tutor: Optional[str] = None,
        content_text: Optional[str] = None,
        content_mode: Literal["preview", "complete"] = "preview",
    ) -> dict:
        """Stage or correct the unsent draft for an assignment; nothing reaches the tutor and no version is consumed.

        Args:
            assignment_ref: Assignment identity, e.g. A3, from get_learner_profile or get_submission_basis.
            assignment_version_number: Version being pinned, e.g. 1 for A3-v1; must equal the current published basis.
            file_name: File name as it will be handed in, e.g. maya_chen_a3_v3.xlsx.
            content_type: One of the accepted content types listed in the schema.
            byte_size: File size in bytes; greater than 0 and at most 26214400.
            sha256: Required lowercase 64-hex digest. For complete content use compute_text_checksum, never invent a digest.
            note_to_tutor: Optional message carried onto the version at submission.
            content_text: Exact full text for complete mode; otherwise an optional excerpt shorter than byte_size.
            content_mode: complete binds the exact UTF-8 text, size and digest (CSV or notebook JSON only).
                preview preserves external declarations but cannot verify unseen bytes or satisfy complete-artifact proof.

        Returns:
            has_draft plus the stored draft with its id, pinned version label, attachment and timestamps, or a
            coded error object; a refusal leaves any existing draft unchanged.
        """
        for name, value in (("assignment_ref", assignment_ref), ("file_name", file_name)):
            if not isinstance(value, str) or not value.strip():
                return self._error("ATTACHMENT_INCOMPLETE", f"{name} must be a non-empty string", name)
        if not isinstance(content_type, str) or not content_type.strip():
            return self._error("ATTACHMENT_INCOMPLETE", "content_type must be a non-empty string", "content_type")
        if content_type not in ACCEPTED_CONTENT_TYPES:
            return self._error(
                "CONTENT_TYPE_NOT_ACCEPTED",
                f"content_type {content_type!r} is not an accepted content type",
                "content_type",
            )
        if not _is_int(assignment_version_number) or assignment_version_number < 1:
            return self._error("INVALID_ARGUMENT", "assignment_version_number must be a positive integer", "assignment_version_number")
        if not _is_int(byte_size):
            return self._error("FILE_SIZE_INVALID", "byte_size must be an integer number of bytes", "byte_size")
        if byte_size <= 0:
            return self._error("FILE_SIZE_INVALID", f"byte_size {byte_size} must be greater than 0", "byte_size")
        if byte_size > MAX_ATTACHMENT_BYTES:
            return self._error(
                "FILE_TOO_LARGE",
                f"byte_size {byte_size} exceeds the limit of {MAX_ATTACHMENT_BYTES} bytes",
                "byte_size",
            )
        if not _is_sha256(sha256):
            return self._error("CHECKSUM_FORMAT_INVALID", "sha256 must be a lowercase 64-hex digest", "sha256")
        if note_to_tutor is not None and not isinstance(note_to_tutor, str):
            return self._error("INVALID_ARGUMENT", "note_to_tutor must be a string when supplied", "note_to_tutor")
        if content_text is not None and not isinstance(content_text, str):
            return self._error("INVALID_ARGUMENT", "content_text must be a string when supplied", "content_text")
        problem = _attachment_problem(content_type, byte_size, sha256, content_text, content_mode)
        if problem:
            return self._error(*problem)
        latest = self._latest_basis(assignment_ref)
        if latest is None:
            return self._error(
                "BASIS_NOT_RECORDED",
                f"no assignment basis is recorded for {assignment_ref}",
                "assignment_ref",
            )
        current = self._current_basis(assignment_ref)
        if current is None:
            return self._error(
                "BASIS_WITHDRAWN",
                f"no current marking basis stands for {assignment_ref}; the newest version is {latest.version_label}",
                "assignment_ref",
            )
        if assignment_version_number != current.version_number:
            return self._error(
                "STALE_ASSIGNMENT_VERSION",
                f"assignment version {assignment_version_number} is not the current basis; current version is {current.version_number}",
                "assignment_version_number",
            )
        if current.assignment_status != "PUBLISHED":
            return self._error(
                "BASIS_NOT_PUBLISHED",
                (
                    f"assignment version {current.version_label} is {current.assignment_status}; "
                    "only a PUBLISHED basis can be pinned by a draft"
                ),
                "assignment_version_number",
            )
        snapshot = self.config.model_dump()
        now = self._now_iso()
        existing = self._draft(assignment_ref)
        attachment = DraftAttachment(
            file_name=file_name,
            content_type=content_type,
            byte_size=byte_size,
            sha256=sha256,
            content_text=content_text,
            content_mode=content_mode,
        )
        if existing is None:
            draft = SubmissionDraft(
                draft_id=self._next_draft_id(),
                learner_ref=self.config.learner.learner_ref,
                assignment_ref=assignment_ref,
                assignment_version_number=current.version_number,
                assignment_version_label=current.version_label,
                note_to_tutor=note_to_tutor,
                attachment=attachment,
                created_at=now,
                updated_at=now,
            )
            self.config.submission_drafts[draft.draft_id] = draft
        else:
            existing.assignment_version_number = current.version_number
            existing.assignment_version_label = current.version_label
            existing.note_to_tutor = note_to_tutor
            existing.attachment = attachment
            existing.updated_at = now
            draft = existing
        failure = self._revalidate(snapshot, "assignment_ref")
        if failure is not None:
            return failure
        return {"has_draft": True, "draft": self._draft_view(self._draft(assignment_ref))}

    @tool
    def discard_submission_draft(self, assignment_ref: str) -> dict:
        """Throw away the unsent draft so a mistaken file, digest or basis never becomes a submission version.

        Args:
            assignment_ref: Assignment whose draft is to be discarded, e.g. A3.

        Returns:
            discarded true with the draft id, the discarded file name and digest, the unchanged
            latest_version_number, and event_ref: when the assignment already has a case the DRAFT_DISCARDED event
            is recorded immediately; otherwise event_ref is null with event_deferred true and the discard is
            immediately readable as a pending DRAFT_DISCARDED entry through list_submission_events for that
            assignment, then filed on that assignment's case as soon as the first hand-in creates it. NO_DRAFT when
            nothing is saved.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._error("INVALID_ARGUMENT", "assignment_ref must be a non-empty string", "assignment_ref")
        draft = self._draft(assignment_ref)
        if draft is None:
            return self._error("NO_DRAFT", f"no draft is saved for {assignment_ref}", "assignment_ref")
        case = self._case(assignment_ref)
        snapshot = self.config.model_dump()
        now = self._now_iso()
        if case is not None:
            event_ref = self._append_event(
                case.submission_ref,
                "DRAFT_DISCARDED",
                None,
                f"Discarded draft {draft.draft_id} pinning {draft.assignment_version_label}",
                EventDetail(
                    file_name=draft.attachment.file_name,
                    sha256=draft.attachment.sha256,
                    assignment_version_number=draft.assignment_version_number,
                ),
                occurred_at=now,
            )
            latest_version_number = case.latest_version_number
        else:
            event_ref = None
            latest_version_number = 0
            pending_ref = self._next_pending_ref()
            self.config.pending_draft_discards[pending_ref] = PendingDraftDiscard(
                pending_ref=pending_ref,
                assignment_ref=assignment_ref,
                draft_id=draft.draft_id,
                file_name=draft.attachment.file_name,
                sha256=draft.attachment.sha256,
                assignment_version_number=draft.assignment_version_number,
                assignment_version_label=draft.assignment_version_label,
                discarded_at=now,
            )
        discarded_draft_id = draft.draft_id
        discarded_file_name = draft.attachment.file_name
        discarded_sha256 = draft.attachment.sha256
        del self.config.submission_drafts[draft.draft_id]
        failure = self._revalidate(snapshot, "assignment_ref")
        if failure is not None:
            return failure
        return {
            "discarded": True,
            "draft_id": discarded_draft_id,
            "assignment_ref": assignment_ref,
            "discarded_attachment": {
                "file_name": discarded_file_name,
                "sha256": discarded_sha256,
            },
            "event_ref": event_ref,
            "event_deferred": event_ref is None,
            "latest_version_number": latest_version_number,
        }

    @tool
    def check_submission_readiness(self, assignment_ref: str) -> dict:
        """Validate the current draft without submitting it, showing the due basis, verdict and every blocker.

        Args:
            assignment_ref: Assignment whose draft is being checked, e.g. A3.

        Returns:
            has_draft, the pinned version, effective_due_at, would_be_late_status and seconds_late for a receipt
            now, the next_version_number and the version it would supersede, submission_permitted and blocking_codes.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._error("INVALID_ARGUMENT", "assignment_ref must be a non-empty string", "assignment_ref")
        info = self._admissibility(assignment_ref)
        case = self._case(assignment_ref)
        latest_number = case.latest_version_number if case is not None else 0
        draft = info["draft"]
        return {
            "assignment_ref": assignment_ref,
            "has_draft": draft is not None,
            "assignment_version_number": draft.assignment_version_number if draft is not None else None,
            "assignment_version_label": draft.assignment_version_label if draft is not None else None,
            "current_basis_version_number": info["current"].version_number if info["current"] is not None else None,
            "effective_due_at": info["effective_due_at"],
            "governing_extension_ref": info["governing_extension_ref"],
            "window_open": info["window_open"],
            "would_be_late_status": info["would_be_late_status"],
            "seconds_late": info["seconds_late"],
            "next_version_number": latest_number + 1,
            "supersedes_version_number": latest_number if latest_number else None,
            "is_replacement": latest_number > 0,
            "submission_permitted": not info["codes"],
            "blocking_codes": list(info["codes"]),
        }

    @tool
    def submit_assignment(self, assignment_ref: str) -> dict:
        """Freeze the staged draft into the next numbered submission version with a server-stamped receipt instant.

        Args:
            assignment_ref: Assignment the draft belongs to, e.g. A3; the draft supplies the file, digest, note
                and pinned version. The receipt instant always comes from the environment clock.

        Returns:
            The new submission_version_ref with its version number, pinned basis, due_basis_at, late_status,
            seconds_late, received instants, attachment and event_ref, or a coded error object; the draft survives
            every refusal and a LATE hand-in is a successful submission.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._error("INVALID_ARGUMENT", "assignment_ref must be a non-empty string", "assignment_ref")
        info = self._admissibility(assignment_ref)
        if info["codes"]:
            code = info["codes"][0]
            return self._error(
                code,
                f"a submission for {assignment_ref} is not admissible: {', '.join(info['codes'])}",
                "assignment_ref",
            )
        draft = info["draft"]
        basis = info["current"]
        if draft is None or basis is None:  # pragma: no cover - guarded by admissibility codes
            return self._error("NO_DRAFT", f"no draft is saved for {assignment_ref}", "assignment_ref")
        snapshot = self.config.model_dump()
        now = self._now()
        received_at = _utc_iso(now)
        case = self._case(assignment_ref)
        if case is None:
            case = SubmissionCase(
                submission_ref=self._new_case_ref(assignment_ref),
                learner_ref=self.config.learner.learner_ref,
                assignment_ref=assignment_ref,
                latest_version_number=0,
                current_version_number=None,
                created_at=received_at,
                updated_at=received_at,
            )
            self.config.submission_cases[case.submission_ref] = case
        pending_discards = sorted(
            (p for p in self.config.pending_draft_discards.values() if p.assignment_ref == assignment_ref),
            key=lambda p: (p.discarded_at, p.pending_ref),
        )
        for pending in pending_discards:
            self._append_event(
                case.submission_ref,
                "DRAFT_DISCARDED",
                None,
                f"Discarded draft {pending.draft_id} pinning {pending.assignment_version_label}",
                EventDetail(
                    file_name=pending.file_name,
                    sha256=pending.sha256,
                    assignment_version_number=pending.assignment_version_number,
                ),
                occurred_at=pending.discarded_at,
            )
            del self.config.pending_draft_discards[pending.pending_ref]
        previous_latest = case.latest_version_number
        version_number = previous_latest + 1
        due_basis_at, extension_ref = self._effective_due(assignment_ref, basis.due_at)
        status, seconds_late = self._late_verdict(received_at, due_basis_at)
        version_ref = f"{case.submission_ref}-v{version_number}"
        attachment_ref = f"ATT-{case.submission_ref[2:]}-v{version_number}"
        while attachment_ref in self.config.submission_attachments:
            attachment_ref = f"{attachment_ref}x"
        attachment = SubmissionAttachment(
            attachment_ref=attachment_ref,
            submission_version_ref=version_ref,
            file_name=draft.attachment.file_name,
            content_type=draft.attachment.content_type,
            byte_size=draft.attachment.byte_size,
            sha256=draft.attachment.sha256,
            content_text=draft.attachment.content_text,
            content_mode=draft.attachment.content_mode,
            recorded_at=received_at,
        )
        version = SubmissionVersion(
            submission_version_ref=version_ref,
            submission_ref=case.submission_ref,
            version_number=version_number,
            learner_ref=self.config.learner.learner_ref,
            assignment_ref=assignment_ref,
            assignment_version_number=draft.assignment_version_number,
            assignment_version_label=draft.assignment_version_label,
            extension_ref_used=extension_ref,
            due_basis_at=due_basis_at,
            late_status=status,
            late_status_at_receipt=status,
            seconds_late=seconds_late,
            received_at=received_at,
            received_at_local=_local_iso(now),
            attachment_ref=attachment_ref,
            note_to_tutor=draft.note_to_tutor,
            supersedes_version_number=previous_latest if previous_latest else None,
            is_replacement=previous_latest > 0,
            is_current=True,
            created_at=received_at,
        )
        for row in self.config.submission_versions.values():
            if row.submission_ref == case.submission_ref:
                row.is_current = False
        self.config.submission_attachments[attachment.attachment_ref] = attachment
        self.config.submission_versions[version.submission_version_ref] = version
        case.latest_version_number = version_number
        case.current_version_number = version_number
        case.updated_at = received_at
        event_ref = self._append_event(
            case.submission_ref,
            "SUBMITTED",
            version.submission_version_ref,
            (
                f"Submitted version {version_number} replacing version {previous_latest}"
                if previous_latest
                else f"Submitted version {version_number} of {draft.assignment_version_label}"
            ),
            EventDetail(
                version_number=version_number,
                late_status=status,
                due_basis_at=due_basis_at,
                seconds_late=seconds_late,
                extension_ref=extension_ref,
                file_name=attachment.file_name,
                sha256=attachment.sha256,
            ),
        )
        del self.config.submission_drafts[draft.draft_id]
        failure = self._revalidate(snapshot, "assignment_ref")
        if failure is not None:
            return failure
        stored = self.config.submission_versions[version_ref]
        return {
            "submission_ref": stored.submission_ref,
            "submission_version_ref": stored.submission_version_ref,
            "version_number": stored.version_number,
            "learner_ref": stored.learner_ref,
            "assignment_ref": stored.assignment_ref,
            "assignment_version_number": stored.assignment_version_number,
            "assignment_version_label": stored.assignment_version_label,
            "extension_ref_used": stored.extension_ref_used,
            "due_basis_at": stored.due_basis_at,
            "late_status": stored.late_status,
            "late_status_at_receipt": stored.late_status_at_receipt,
            "seconds_late": stored.seconds_late,
            "received_at": stored.received_at,
            "received_at_local": stored.received_at_local,
            "supersedes_version_number": stored.supersedes_version_number,
            "is_replacement": stored.is_replacement,
            "is_current": stored.is_current,
            "note_to_tutor": stored.note_to_tutor,
            "attachment": self._attachment_view(self.config.submission_attachments[stored.attachment_ref]),
            "draft_cleared": True,
            "event_ref": event_ref,
        }

    @tool
    def withdraw_submission(
        self,
        assignment_ref: str,
        version_number: int,
        reason_code: Literal[
            "WRONG_FILE",
            "WRONG_ASSIGNMENT_VERSION",
            "DUPLICATE_SUBMISSION",
            "REPLACED_BY_NEW_VERSION",
            "SUBMITTED_IN_ERROR",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Retire one of the learner's own recorded versions while keeping it and its attachment readable.

        Args:
            assignment_ref: Assignment of the case, e.g. A3.
            version_number: Version number to withdraw, from list_submission_versions or get_current_submission.
            reason_code: WRONG_FILE, WRONG_ASSIGNMENT_VERSION, DUPLICATE_SUBMISSION, REPLACED_BY_NEW_VERSION or
                SUBMITTED_IN_ERROR.
            note: Optional short explanation stored on the version and readable later.

        Returns:
            The version reference now WITHDRAWN with its preserved late_status_at_receipt, withdrawal record,
            latest_version_number, current_version_number (null when the latest was withdrawn) and event_ref.
        """
        if not isinstance(assignment_ref, str) or not assignment_ref.strip():
            return self._error("INVALID_ARGUMENT", "assignment_ref must be a non-empty string", "assignment_ref")
        if not _is_int(version_number) or version_number < 1:
            return self._error("INVALID_ARGUMENT", "version_number must be a positive integer", "version_number")
        if reason_code not in WITHDRAWAL_REASON_CODES:
            return self._error(
                "INVALID_WITHDRAWAL_REASON",
                f"reason_code {reason_code!r} is not one of {', '.join(WITHDRAWAL_REASON_CODES)}",
                "reason_code",
            )
        if note is not None and not isinstance(note, str):
            return self._error("INVALID_ARGUMENT", "note must be a string when supplied", "note")
        case = self._case(assignment_ref)
        if case is None:
            return self._error(
                "VERSION_NOT_FOUND",
                f"no submission version {version_number} exists for {assignment_ref}",
                "version_number",
            )
        version = next(
            (v for v in self._versions_of(case.submission_ref) if v.version_number == version_number),
            None,
        )
        if version is None:
            return self._error(
                "VERSION_NOT_FOUND",
                f"no submission version {version_number} exists for {assignment_ref}",
                "version_number",
            )
        if version.learner_ref != self.config.learner.learner_ref:
            return self._error(
                "NOT_YOUR_SUBMISSION",
                f"submission version {version.submission_version_ref} does not belong to the signed-in learner",
                "version_number",
            )
        if version.late_status == "WITHDRAWN":
            return self._error(
                "VERSION_ALREADY_WITHDRAWN",
                f"version {version_number} of {case.submission_ref} is already withdrawn",
                "version_number",
            )
        snapshot = self.config.model_dump()
        now = self._now_iso()
        version.late_status = "WITHDRAWN"
        version.withdrawn_at = now
        version.withdrawal_reason_code = reason_code
        version.withdrawal_note = note
        version.is_current = False
        if case.latest_version_number == version_number:
            case.current_version_number = None
        case.updated_at = now
        event_ref = self._append_event(
            case.submission_ref,
            "WITHDRAWN",
            version.submission_version_ref,
            f"Withdrew version {version_number} of {assignment_ref} as {reason_code}",
            EventDetail(
                version_number=version_number,
                previous_late_status=version.late_status_at_receipt,
                late_status="WITHDRAWN",
                reason_code=reason_code,
                due_basis_at=version.due_basis_at,
            ),
        )
        failure = self._revalidate(snapshot, "version_number")
        if failure is not None:
            return failure
        return {
            "submission_ref": case.submission_ref,
            "submission_version_ref": version.submission_version_ref,
            "version_number": version.version_number,
            "late_status": version.late_status,
            "late_status_at_receipt": version.late_status_at_receipt,
            "withdrawn_at": version.withdrawn_at,
            "withdrawal_reason_code": version.withdrawal_reason_code,
            "withdrawal_note": version.withdrawal_note,
            "latest_version_number": case.latest_version_number,
            "current_version_number": case.current_version_number,
            "event_ref": event_ref,
        }

    @tool
    def verify_submission_checksum(self, submission_version_ref: str, sha256: str) -> dict:
        """Hash complete stored UTF-8 bytes, or compare external declarations without claiming unseen bytes verified.

        Args:
            submission_version_ref: Version whose attachment digest is being checked, e.g. S-2026-0719-v2.
            sha256: Required lowercase 64-hex digest to compare with both stored metadata and, when available, actual bytes.

        Returns:
            matches (null for external bytes), declaration_matches, content_verified, verification_status, stored/provided/
            computed digests and computed_byte_size. verified_at is set only on a genuine match; checked_at and an event
            record every comparison. Neither the stored text nor its size/digest is rewritten.
        """
        if not isinstance(submission_version_ref, str) or not submission_version_ref.strip():
            return self._error("INVALID_ARGUMENT", "submission_version_ref must be a non-empty string", "submission_version_ref")
        version, error = self._version_by_ref(submission_version_ref)
        if error is not None:
            return error
        attachment = self._attachment_of(version)
        if attachment is None:
            return self._error(
                "ATTACHMENT_NOT_FOUND",
                f"submission version {submission_version_ref} has no recorded attachment {version.attachment_ref}",
                "submission_version_ref",
            )
        if not _is_sha256(sha256):
            return self._error("CHECKSUM_FORMAT_INVALID", "sha256 must be a lowercase 64-hex digest", "sha256")
        declaration_matches = sha256 == attachment.sha256
        computed_byte_size = None
        computed_sha256 = None
        matches = None
        verification_status = "EXTERNAL_UNVERIFIED"
        if attachment.content_mode == "complete":
            try:
                computed_byte_size, computed_sha256 = _text_checksum(attachment.content_text)
            except (AttributeError, UnicodeEncodeError):
                pass  # Invalid in-memory content is a failed comparison, never verified.
            matches = (computed_sha256 is not None and declaration_matches
                       and computed_sha256 == attachment.sha256 and computed_byte_size == attachment.byte_size
                       and attachment.content_type in COMPLETE_TEXT_CONTENT_TYPES)
            verification_status = "VERIFIED" if matches else "MISMATCH"
        event_ref = self._append_event(
            version.submission_ref,
            "CHECKSUM_VERIFIED" if matches else "CHECKSUM_COMPARED",
            version.submission_version_ref,
            f"Checksum comparison for {version.submission_version_ref}: {verification_status}",
            EventDetail(
                match=matches,
                expected_sha256=attachment.sha256,
                provided_sha256=sha256,
                file_name=attachment.file_name,
                declaration_matches=declaration_matches,
                content_verified=matches is True,
                verification_status=verification_status,
                computed_sha256=computed_sha256,
                computed_byte_size=computed_byte_size,
            ),
        )
        return {
            "submission_version_ref": version.submission_version_ref,
            "attachment_ref": attachment.attachment_ref,
            "file_name": attachment.file_name,
            "matches": matches,
            "declaration_matches": declaration_matches,
            "content_verified": matches is True,
            "verification_status": verification_status,
            "computed_sha256": computed_sha256,
            "computed_byte_size": computed_byte_size,
            "expected_sha256": attachment.sha256,
            "provided_sha256": sha256,
            "verified_at": self._now_iso() if matches else None,
            "checked_at": self._now_iso(),
            "event_ref": event_ref,
        }

    # ---- TOOL_INSERT_POINT ----


DATABASE_SCHEMA = [
    LearnerAccount,
    RosterEnrollmentMirror,
    RubricCriterion,
    AssignmentFile,
    AssignmentBasisMirror,
    ExtensionDecisionMirror,
    SubmissionCase,
    DraftAttachment,
    SubmissionDraft,
    SubmissionVersion,
    SubmissionAttachment,
    EventDetail,
    SubmissionEvent,
    PendingDraftDiscard,
    MainModel,
]

TOOL_CLASS = HandInBox
