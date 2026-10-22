"""Historical Theology Journal Manuscript Desk.

An author-side manuscript submission and double-blind peer-review desk for
historical-theology journals, modelled on ScholarOne Manuscripts and OJS 3.3:
draft dossiers, version chains, contributor / competing-interest / permission
compliance, dated themed-issue and revision windows, anonymised review rounds
and decision letters, and the author's inbox of inbound counterparty letters.

Everything is deterministic: identifiers come from counters held in state, and
time is the ``current_time`` string that tools stamp records with.
"""

from __future__ import annotations

import base64
import binascii
import datetime
import hashlib
import re
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------
# Deterministic helpers
# --------------------------------------------------------------------------

ORCID_PATTERN = r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$"

ALLOWED_MIMETYPES: List[str] = [
    "application/pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "application/rtf",
    "image/tiff",
    "image/jpeg",
    "application/zip",
    "text/x-tex",
]

MAX_FILE_BYTES = 52_428_800

AUTHOR_PERMITTED_STAGES: List[int] = [1, 2, 3, 5]

REVISABLE_DECISIONS: List[str] = [
    "CONDITIONALLY_ACCEPT",
    "MINOR_REVISION",
    "MAJOR_REVISION",
    "REJECT_AND_RESUBMIT",
]

WITHDRAWABLE_STATES: List[str] = [
    "DRAFT",
    "SUBMITTED",
    "UNDER_REVIEW",
    "REVISION_IN_PROGRESS",
]

LOCKED_STATUS_DETAILS: List[str] = [
    "WITHDRAWN",
    "PUBLISHED",
]

ATTESTATION_CODES: List[str] = [
    "CONFIRM_SOLE_SUBMISSION",
    "CONFIRM_ETHICS",
    "STYLE_COMPLIANCE_CHICAGO_18",
]

PERMISSION_STATUSES: List[str] = [
    "NOT_REQUIRED",
    "REQUESTED",
    "GRANTED",
    "DENIED",
    "EXPIRED",
]

CONTRIBUTION_ROLES: List[str] = [
    "AUTHOR",
    "CO_AUTHOR",
    "TRANSLATOR",
    "VOLUME_EDITOR",
]

RESPONSE_ACTIONS: List[str] = [
    "CHANGED",
    "PARTIALLY_CHANGED",
    "DISAGREE_WITH_RATIONALE",
    "NOT_APPLICABLE",
]


def _parse_dt(value: object) -> datetime.datetime:
    """Parse an ISO-8601 timestamp into a naive UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        return datetime.datetime(1970, 1, 1)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.datetime.fromisoformat(text)
    except ValueError:
        return datetime.datetime(1970, 1, 1)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(datetime.timezone.utc).replace(tzinfo=None)
    return parsed


def _parse_date(value: object) -> Optional[datetime.date]:
    """Parse an ISO-8601 date (or timestamp) into a date, or None."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        parsed = _parse_dt(text)
        if parsed.year <= 1970:
            return None
        return parsed.date()


def _fmt_dt(moment: datetime.datetime) -> str:
    """Render a naive datetime as an ISO-8601 UTC string."""
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _stable_uuid(*parts: object) -> str:
    """Derive a deterministic UUID-shaped identifier from state."""
    digest = hashlib.sha256("|".join(str(part) for part in parts).encode("utf-8")).hexdigest()
    return "-".join(
        [
            digest[0:8],
            digest[8:12],
            "4" + digest[13:16],
            digest[16:20],
            digest[20:32],
        ]
    )


def _orcid_valid(orcid: str) -> bool:
    """Validate an ORCID iD's shape and ISO 7064 MOD 11-2 check digit."""
    if not isinstance(orcid, str) or not re.match(ORCID_PATTERN, orcid):
        return False
    digits = orcid.replace("-", "")
    total = 0
    for char in digits[:15]:
        if not char.isdigit():
            return False
        total = (total + int(char)) * 2
    remainder = total % 11
    result = (12 - remainder) % 11
    check = "X" if result == 10 else str(result)
    return digits[15] == check


def _decode_text(raw: bytes) -> Optional[str]:
    """Return decoded text when the payload looks like a text document."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        pass
    candidate = raw.decode("latin-1")
    if not candidate:
        return ""
    printable = sum(1 for char in candidate if char.isprintable() or char in "\r\n\t")
    if printable / len(candidate) >= 0.9:
        return candidate
    return None


def _contains_token(text: str, token: str) -> bool:
    """Word-boundary, case-insensitive containment test."""
    if not token or len(token.strip()) < 3:
        return False
    try:
        return re.search(r"\b" + re.escape(token.strip()) + r"\b", text, re.IGNORECASE) is not None
    except re.error:
        return False


def _normalise(text: str) -> str:
    """Collapse whitespace for comment matching."""
    return " ".join((text or "").split())


def _as_year(value: object) -> Optional[int]:
    """Coerce a supplied year into an int, or None when unusable."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------
# Domain models
# --------------------------------------------------------------------------


class AuthorAccount(BaseModel):
    """The signed-in author's own person record."""

    person_id: int = Field(default=68629402, ge=0, description="Server-assigned internal person identifier (read-only).")
    given_name: str = Field(default="Soyoung", max_length=100, description="ScholarOne firstName.")
    family_name: str = Field(default="Ham", max_length=100, description="ScholarOne lastName.")
    preferred_public_name: Optional[str] = Field(default=None, max_length=200, description="Name used for publication.")
    primary_email: str = Field(default="author@example.edu", description="RFC 5322 email; the account lookup key.")
    institution: str = Field(default="University of Example", max_length=255, description="Primary affiliation.")
    department: str = Field(default="", max_length=255, description="Department.")
    country: str = Field(default="US", description="ISO 3166-1 alpha-2 code from the seeded country list.")
    phone: str = Field(default="", max_length=40, description="Telephone number.")
    orcid: Optional[str] = Field(default="0000-0002-7069-0989", description="ORCID iD, nullable.")
    orcid_validated: bool = Field(default=True, description="True when the supplied ORCID passed its checksum.")
    roles: List[str] = Field(default=["AUTHOR"], description="Subset of AUTHOR, REVIEWER, EDITOR.")
    is_corresponding_default: bool = Field(default=True, description="Pre-fill flag for new submissions.")
    created_date: str = Field(default="2025-09-01T10:00:00Z", description="ISO 8601 creation timestamp.")
    last_modified: str = Field(default="2026-03-01T10:00:00Z", description="ISO 8601 last-update timestamp.")


class Journal(BaseModel):
    """The counterparty venue record."""

    journal_id: int = Field(default=0, ge=0, description="Read-only journal identifier.")
    name: str = Field(default="", description="Journal title.")
    site_short_name: str = Field(default="", description="ScholarOne site_name.")
    digital_issn: str = Field(default="", description="Digital ISSN.")
    publisher: str = Field(default="", description="Publishing house.")
    society: str = Field(default="", description="Copyright assignee per the contributor terms.")
    review_model: str = Field(default="DOUBLE_BLIND", description="DOUBLE_BLIND, SINGLE_BLIND or OPEN.")
    word_limit_hard: int = Field(default=12000, ge=1000, le=40000, description="Total word ceiling incl. endnotes.")
    word_limit_preferred_min: int = Field(default=6000, ge=0, description="Preferred lower word bound.")
    word_limit_preferred_max: int = Field(default=11000, ge=0, description="Preferred upper word bound.")
    abstract_word_limit: int = Field(default=200, ge=1, description="Maximum abstract words.")
    subheading_count_min: int = Field(default=3, ge=0, description="Minimum Roman-numeral subheadings.")
    subheading_count_max: int = Field(default=7, ge=0, description="Maximum Roman-numeral subheadings.")
    style_guide: str = Field(default="Chicago Manual of Style, 18th ed.", description="Required style guide.")
    default_revision_window_days: int = Field(default=90, ge=14, le=365, description="Default revision window length.")
    manuscript_prefix: str = Field(default="CH", description="Manuscript-number prefix used for this journal.")
    administrator_email: str = Field(default="", description="Editorial-office address used for receipt letters.")


class ThemedIssue(BaseModel):
    """A call for papers with a hard submission deadline."""

    issue_id: int = Field(default=0, ge=0, description="Read-only themed-issue identifier.")
    journal_id: int = Field(default=0, ge=0, description="Owning journal.")
    title: str = Field(default="", max_length=300, description="Issue title.")
    theme_description: str = Field(default="", max_length=4000, description="Scope statement.")
    guest_editor_names: List[str] = Field(default=[], description="Guest editors.")
    guest_editor_emails: List[str] = Field(default=[], description="Guest editor emails.")
    submission_deadline: str = Field(default="", description="Hard CFP deadline, ISO 8601 date.")
    expected_publication_date: str = Field(default="", description="Planned publication date.")
    section_id: int = Field(default=0, ge=0, description="Journal section the issue belongs to.")
    accepted_types: List[str] = Field(default=[], description="Subset of the journal's article types.")
    word_limit_max: int = Field(default=12000, ge=0, description="Issue-specific word ceiling.")
    is_open: bool = Field(default=True, description="Computed: today <= submission_deadline.")


class Submission(BaseModel):
    """The manuscript dossier and central workflow state."""

    submission_ref: int = Field(default=0, ge=0, description="Read-only internal identifier.")
    manuscript_number: Optional[str] = Field(default=None, description="Assigned at submission; never changes.")
    journal_id: int = Field(default=0, ge=0, description="Owning journal.")
    themed_issue_id: Optional[int] = Field(default=None, description="Targeted themed issue, nullable.")
    external_submission_id: Optional[str] = Field(default=None, description="Identifier copied from an editor invitation.")
    title: str = Field(default="", max_length=500, description="Manuscript title, 5-500 chars.")
    abstract: str = Field(default="", description="Abstract, at most the journal abstract word limit.")
    submission_type: str = Field(default="RESEARCH_ARTICLE", description="Article type from the journal vocabulary.")
    section_ids: List[int] = Field(default=[], description="Chosen journal sections.")
    keyword_attribute_ids: List[int] = Field(default=[], description="Controlled keyword/classification attribute ids.")
    language: str = Field(default="en_US", description="Locale.")
    stage_id: int = Field(default=1, ge=1, le=4, description="1 Submission, 2 Review, 3 Copyediting, 4 Production.")
    status: int = Field(default=1, description="1 QUEUED, 3 PUBLISHED, 4 DECLINED.")
    status_detail: str = Field(default="DRAFT", description="Fine-grained workflow state.")
    document_status_id: int = Field(default=1, description="ScholarOne documentStatusId; 3 = Submitted.")
    document_status_name: str = Field(default="Draft", description="ScholarOne documentStatusName.")
    in_draft_flag: bool = Field(default=True, description="True until submitted.")
    submission_progress: int = Field(default=1, ge=0, description="0 = ready for editorial consideration.")
    current_round: int = Field(default=0, ge=0, description="Review round counter.")
    date_started: str = Field(default="", description="Read-only creation timestamp.")
    date_submitted: Optional[str] = Field(default=None, description="Read-only submission timestamp.")
    date_last_activity: str = Field(default="", description="Read-only last write timestamp.")
    revision_deadline: Optional[str] = Field(default=None, description="Revision window close date.")
    funding_statement: str = Field(default="", max_length=2000, description="Research Funding answer.")
    competing_interest_statement: str = Field(default="", max_length=2000, description="Conflict-of-interest answer.")
    submission_flags: List[str] = Field(default=[], description="Flags from the seeded flag vocabulary.")
    transfer_sub_id: str = Field(default="", description="Read-only UUID for cross-site tracking.")
    article_word_count: int = Field(default=0, ge=0, description="Word count of the main document.")
    subheading_count: int = Field(default=0, ge=0, description="Number of Roman-numeral subheadings.")


class ManuscriptVersion(BaseModel):
    """One immutable version in the manuscript version chain."""

    version_id: int = Field(default=0, ge=0, description="Read-only version identifier.")
    submission_ref: int = Field(default=0, ge=0, description="Owning submission.")
    document_id: int = Field(default=0, ge=0, description="Read-only, unique per version.")
    revision_number: int = Field(default=0, ge=0, description="Monotonic, immutable; 0 = original.")
    revision_suffix: str = Field(default="", description="Display suffix appended to manuscript_number.")
    submission_number_latest: str = Field(default="", description="Latest display id of the chain.")
    submission_number_original: str = Field(default="", description="Display id of the original version.")
    added_date: str = Field(default="", description="Draft creation date, explicitly not the submission date.")
    date_submitted: Optional[str] = Field(default=None, description="Submission timestamp for this version.")
    in_draft_flag: bool = Field(default=True, description="True while the version is an open draft.")
    is_current: bool = Field(default=True, description="Exactly one true per submission.")
    decision_name: Optional[str] = Field(default=None, description="Decision rendered on this version.")
    document_status_name: str = Field(default="Draft", description="Workflow status name for the version.")


class ManuscriptFile(BaseModel):
    """A file attached to a manuscript version."""

    file_id: int = Field(default=0, ge=0, description="Read-only file identifier.")
    document_id: int = Field(default=0, ge=0, description="Owning manuscript version.")
    file_designation: str = Field(default="MAIN_DOCUMENT", description="Designation from the seeded vocabulary.")
    customer_file_name: str = Field(default="", max_length=255, description="Author-supplied file name.")
    system_file_name: str = Field(default="", description="Read-only system-generated file name.")
    file_stage: int = Field(default=1, ge=1, le=5, description="1 SUBMISSION, 2 REVIEW_REVISION, 3 COPYEDIT, 4 PRODUCTION, 5 PROOF.")
    mimetype: str = Field(default="application/pdf", description="File MIME type.")
    file_size_bytes: int = Field(default=0, ge=0, le=MAX_FILE_BYTES, description="Size in bytes (50 MB ceiling).")
    doc_link: str = Field(default="", description="Read-only time-limited pre-signed URL.")
    viewable: bool = Field(default=True, description="OJS viewable flag.")
    uploader_person_id: int = Field(default=0, ge=0, description="Uploading person.")
    uploaded_date: str = Field(default="", description="Read-only upload timestamp.")


class Contributor(BaseModel):
    """Author metadata carried on a version."""

    contributor_id: int = Field(default=0, ge=0, description="Read-only contributor identifier.")
    document_id: int = Field(default=0, ge=0, description="Owning manuscript version.")
    seq: int = Field(default=1, ge=1, description="Display order, unique per document.")
    given_name: str = Field(default="", max_length=100, description="Given name.")
    family_name: str = Field(default="", max_length=100, description="Family name.")
    email: str = Field(default="", description="Email address.")
    affiliation: str = Field(default="", max_length=500, description="Affiliation.")
    department: str = Field(default="", max_length=255, description="Department.")
    country: str = Field(default="US", description="ISO alpha-2 country code.")
    orcid: Optional[str] = Field(default=None, description="ORCID iD or null.")
    contribution_role: str = Field(default="AUTHOR", description="AUTHOR, CO_AUTHOR, TRANSLATOR or VOLUME_EDITOR.")
    is_corresponding: bool = Field(default=False, description="Exactly one contributor true per submission.")
    include_in_browse: bool = Field(default=True, description="OJS includeInBrowse.")
    has_approved_version: bool = Field(default=False, description="Must be true for all contributors at submission.")
    disclosure_id: Optional[int] = Field(default=None, description="Linked competing-interest disclosure.")


class SupportForWork(BaseModel):
    """ICMJE disclosure domain 1."""

    has_relationship: bool = Field(default=False, description="Whether a relationship supported the work.")
    entity_name: Optional[str] = Field(default=None, description="Entity providing the support.")
    nature: Optional[str] = Field(default=None, description="Nature of the support.")


class AreaInterestRelationship(BaseModel):
    """ICMJE disclosure domain 2 item."""

    entity_name: str = Field(default="", description="Commercial or other entity.")
    relationship_type: str = Field(default="Nothing to disclose", description="Relationship type from the seeded list.")
    nature: str = Field(default="", description="Nature of the relationship.")
    since_year: Optional[int] = Field(default=None, description="Year the relationship started.")


class IntellectualProperty(BaseModel):
    """ICMJE disclosure domain 3."""

    patents: str = Field(default="NONE", description="PLANNED, PENDING, ISSUED or NONE.")
    royalties: bool = Field(default=False, description="Whether royalties are received.")
    note: str = Field(default="", description="Free-text note.")


class EditorBoardRelationship(BaseModel):
    """ICMJE disclosure domain 4 item."""

    journal_name: str = Field(default="", description="Journal name.")
    role: str = Field(default="", description="Role held.")
    person_name: str = Field(default="", description="Person holding the role.")


class CompetingInterestDisclosure(BaseModel):
    """The ICMJE four-domain competing-interest declaration."""

    disclosure_id: int = Field(default=0, ge=0, description="Read-only disclosure identifier.")
    submission_ref: int = Field(default=0, ge=0, description="Owning submission.")
    contributor_id: int = Field(default=0, ge=0, description="The contributor this form belongs to.")
    form_type: str = Field(default="ICMJE_DISCLOSURE_OF_INTEREST", description="Fixed form type.")
    overall_declaration: str = Field(default="", description="NOTHING_TO_DISCLOSE or DISCLOSURES_PROVIDED.")
    support_for_work: SupportForWork = Field(default_factory=SupportForWork, description="ICMJE domain 1.")
    area_interest_relationships: List[AreaInterestRelationship] = Field(default=[], description="ICMJE domain 2.")
    intellectual_property: IntellectualProperty = Field(default_factory=IntellectualProperty, description="ICMJE domain 3.")
    editor_board_relationships: List[EditorBoardRelationship] = Field(default=[], description="ICMJE domain 4.")
    completed_date: str = Field(default="", description="Date the form was completed.")
    is_complete: bool = Field(default=False, description="True once declaration and applicable domains are answered.")
    document_id: int = Field(default=0, ge=0, description="Version the disclosure applies to.")


class PermissionRecord(BaseModel):
    """Third-party copyright clearance tracking."""

    permission_id: int = Field(default=0, ge=0, description="Read-only permission identifier.")
    submission_ref: int = Field(default=0, ge=0, description="Owning submission.")
    material_label: str = Field(default="", max_length=100, description="Label of the material.")
    material_type: str = Field(default="FIGURE", description="Third-party material type.")
    source_publication: str = Field(default="", max_length=500, description="Source journal or book.")
    source_author: Optional[str] = Field(default=None, description="Source author, nullable.")
    source_year: Optional[int] = Field(default=None, description="Source year, nullable.")
    copyright_holder: str = Field(default="", max_length=500, description="Rights holder.")
    clearance_route: str = Field(default="RIGHTSLINK_CCC", description="Clearance route.")
    cc_license: Optional[str] = Field(default=None, description="Licence, required for the Creative Commons route.")
    order_reference: Optional[str] = Field(default=None, description="RightsLink/PLSclear order id.")
    status: str = Field(default="REQUESTED", description="NOT_REQUIRED, REQUESTED, GRANTED, DENIED or EXPIRED.")
    date_requested: str = Field(default="", description="Date the clearance was requested.")
    date_granted: Optional[str] = Field(default=None, description="Date clearance was granted.")
    evidence_file_id: Optional[int] = Field(default=None, description="Scanned permission letter file.")
    required_by: str = Field(default="WITH_REVISION", description="AT_PRODUCTION or WITH_REVISION.")


class ComplianceItem(BaseModel):
    """A pre-submission or at-production checklist question."""

    item_id: int = Field(default=0, ge=0, description="Read-only checklist item identifier.")
    submission_ref: int = Field(default=0, ge=0, description="Owning submission.")
    round: int = Field(default=0, ge=0, description="Checklist round; production items attach to the accepted version.")
    question_code: str = Field(default="", description="Code from the compliance-question vocabulary.")
    question_text: str = Field(default="", max_length=500, description="Verbatim-style prompt.")
    answer_type: str = Field(default="TYPE_CHECKBOX", description="TYPE_CHECKBOX, TYPE_RADIO, TYPE_TEXT or TYPE_FILE.")
    answer_value: Optional[Union[str, bool]] = Field(default=None, description="Answer to the question.")
    status: str = Field(default="OPEN", description="ANYTIME, OPEN, IN_PROGRESS, COMPLETED, OVERDUE or WAIVED.")
    date_due: Optional[str] = Field(default=None, description="Due timestamp, nullable.")
    date_completed: Optional[str] = Field(default=None, description="Completion timestamp, nullable.")
    blocks_submission: bool = Field(default=True, description="True when the item gates submit_for_peer_review.")


class CorrespondenceMessage(BaseModel):
    """A journal-side letter or the author's own outbound reply."""

    message_id: int = Field(default=0, ge=0, description="Read-only message identifier.")
    message_uuid: str = Field(default="", description="Read-only deterministic UUID.")
    thread_ref: Optional[int] = Field(default=None, description="Submission this message concerns, nullable.")
    document_id: Optional[int] = Field(default=None, description="Version this message concerns, nullable.")
    kind: str = Field(default="SUBMISSION_RECEIPT", description="Correspondence kind.")
    direction: str = Field(default="INBOUND", description="INBOUND or OUTBOUND.")
    from_address: str = Field(default="", description="Sender email.")
    to_address: str = Field(default="", description="Recipient email.")
    cc_addresses: List[str] = Field(default=[], description="CC addresses.")
    bcc_addresses: List[str] = Field(default=[], description="BCC addresses.")
    subject: str = Field(default="", max_length=500, description="Subject line.")
    body_text: str = Field(default="", max_length=20000, description="Full letter text.")
    sent_date: str = Field(default="", description="Read-only send timestamp.")
    related_round: Optional[int] = Field(default=None, description="Review round the message belongs to.")
    attachment_file_ids: List[int] = Field(default=[], description="Attached manuscript files.")
    requires_response: bool = Field(default=False, description="Whether a reply is needed.")
    response_due_date: Optional[str] = Field(default=None, description="Deadline for a reply, nullable.")
    is_read: bool = Field(default=False, description="Read flag.")
    read_date: Optional[str] = Field(default=None, description="Read timestamp, nullable.")
    linked_decision_id: Optional[int] = Field(default=None, description="Decision carried by this letter, nullable.")
    linked_invitation_id: Optional[int] = Field(default=None, description="Editor invitation carried by this letter.")


class EditorInvitation(BaseModel):
    """An editor's invitation to contribute to a themed issue."""

    invitation_id: int = Field(default=0, ge=0, description="Read-only invitation identifier.")
    journal_id: int = Field(default=0, ge=0, description="Owning journal.")
    themed_issue_id: Optional[int] = Field(default=None, description="Targeted themed issue, nullable.")
    invited_by_name: str = Field(default="", description="Editor or guest editor name.")
    invited_by_email: str = Field(default="", description="Editor email.")
    invited_title: str = Field(default="", max_length=300, description="Working title suggested by the editor.")
    invited_article_type: str = Field(default="RESEARCH_ARTICLE", description="Article type.")
    invitation_sent_date: str = Field(default="", description="Read-only send date.")
    response_due_date: str = Field(default="", description="Response deadline.")
    status: str = Field(default="PENDING", description="PENDING, ACCEPTED, DECLINED, EXPIRED or CONVERTED_TO_SUBMISSION.")
    decline_reason: Optional[str] = Field(default=None, max_length=1000, description="Reason for declining.")
    stub_manuscript_number: Optional[str] = Field(default=None, description="Invited stub number assigned on acceptance.")


class ReviewAssignment(BaseModel):
    """An anonymised reviewer assignment within a round."""

    assignment_id: int = Field(default=0, ge=0, description="Read-only assignment identifier.")
    reviewer_label: str = Field(default="Reviewer 1", description="Anonymised reviewer label.")
    status: str = Field(default="AWAITING_RESPONSE", description="AWAITING_RESPONSE, ACCEPTED, DECLINED, COMPLETED or OVERDUE.")
    date_response_due: str = Field(default="", description="Response deadline; always before date_due.")
    date_due: str = Field(default="", description="Review deadline.")
    date_completed: Optional[str] = Field(default=None, description="Completion date, nullable.")
    recommendation: Optional[str] = Field(default=None, description="Recommendation, nullable.")


class ReviewRound(BaseModel):
    """The active peer-review round with anonymised reviewer assignments."""

    review_round_id: int = Field(default=0, ge=0, description="Read-only round identifier.")
    submission_ref: int = Field(default=0, ge=0, description="Owning submission.")
    round: int = Field(default=1, ge=1, description="Round number; increments at each resubmission.")
    stage_id: int = Field(default=2, description="Fixed 2 (Review).")
    status: str = Field(default="AWAITING_REVIEWERS", description="AWAITING_REVIEWERS, AWAITING_SCORES, COMPLETE or CANCELLED.")
    date_opened: str = Field(default="", description="Round opening date.")
    date_closed: Optional[str] = Field(default=None, description="Round closing date, nullable.")
    review_assignments: List[ReviewAssignment] = Field(default=[], description="Anonymised assignments.")
    files_count: int = Field(default=0, ge=0, description="Files attached to the round.")


class ScoredAnswer(BaseModel):
    """A scored answer from a reviewer report."""

    question_name: str = Field(default="", description="Scoring question.")
    answer_name: str = Field(default="", description="Selected answer label.")
    numeric_value: float = Field(default=0.0, description="Numeric score.")


class ReviewerReport(BaseModel):
    """The anonymised report attached to a decision."""

    report_id: int = Field(default=0, ge=0, description="Read-only report identifier.")
    submission_ref: int = Field(default=0, ge=0, description="Owning submission.")
    review_round_id: int = Field(default=0, ge=0, description="Round the report belongs to.")
    reviewer_label: str = Field(default="Reviewer 1", description="Anonymised label.")
    recommendation: str = Field(default="MAJOR_REVISION", description="Recommendation from the seeded vocabulary.")
    confidence: str = Field(default="MEDIUM", description="HIGH, MEDIUM or LOW.")
    comments_to_author: str = Field(default="", max_length=20000, description="Comments visible to the author.")
    comments_to_editor: Optional[str] = Field(default=None, description="Confidential comments, never returned to the author.")
    scored_answers: List[ScoredAnswer] = Field(default=[], description="Scored answers.")
    attachment_file_id: Optional[int] = Field(default=None, description="Attached report file, nullable.")
    date_completed: str = Field(default="", description="Date the review was completed.")


class Decision(BaseModel):
    """The editorial decision carried by a decision letter."""

    decision_id: int = Field(default=0, ge=0, description="Read-only decision identifier.")
    submission_ref: int = Field(default=0, ge=0, description="Owning submission.")
    document_id: int = Field(default=0, ge=0, description="Version the decision was rendered on.")
    review_round: int = Field(default=1, ge=1, description="Round that produced the decision.")
    decision_name: str = Field(default="MAJOR_REVISION", description="Decision from the seeded vocabulary.")
    letter_body: str = Field(default="", max_length=20000, description="Verbatim letter text.")
    letter_from_address: str = Field(default="", description="Editor email.")
    letter_to_address: str = Field(default="", description="Author email.")
    letter_cc_addresses: List[str] = Field(default=[], description="CC addresses.")
    subject: str = Field(default="", max_length=500, description="Subject containing journal name and manuscript number.")
    decision_sent_date: str = Field(default="", description="Read-only send timestamp.")
    revision_deadline: Optional[str] = Field(default=None, description="Revision window close date.")
    revision_window_days: Optional[int] = Field(default=None, description="Window length in days.")
    report_ids: List[int] = Field(default=[], description="Reviewer reports supporting the decision.")
    is_rescindable: bool = Field(default=True, description="Read-only; false once a revision has started.")
    rescinded: bool = Field(default=False, description="Journal may rescind for prior-publication breaches.")


class ResponseItem(BaseModel):
    """One per-comment item of a point-by-point response."""

    item_id: int = Field(default=1, ge=1, description="Read-only item identifier.")
    reviewer_label: str = Field(default="Reviewer 1", description="Reviewer the comment came from.")
    comment_text: str = Field(default="", description="The reviewer comment being answered.")
    response_text: str = Field(default="", max_length=5000, description="The author's answer.")
    action: str = Field(default="CHANGED", description="CHANGED, PARTIALLY_CHANGED, DISAGREE_WITH_RATIONALE or NOT_APPLICABLE.")
    location_in_revised_manuscript: str = Field(default="", description="Where the change was made.")


class PointByPointResponse(BaseModel):
    """The author's itemised reply to reviewers."""

    response_id: int = Field(default=0, ge=0, description="Read-only response identifier.")
    submission_ref: int = Field(default=0, ge=0, description="Owning submission.")
    from_document_id: int = Field(default=0, ge=0, description="Version being revised.")
    to_document_id: Optional[int] = Field(default=None, description="Version the response is submitted with.")
    submitted_date: str = Field(default="", description="Read-only submission date.")
    summary_of_changes: str = Field(default="", max_length=8000, description="Revision cover letter.")
    response_file_id: int = Field(default=0, ge=0, description="Response letter file id.")
    items: List[ResponseItem] = Field(default=[], description="Per-comment items.")
    is_complete: bool = Field(default=False, description="True when every released report comment is addressed.")


class Section(BaseModel):
    """A journal section."""

    section_id: int = Field(default=0, ge=0, description="Section identifier.")
    name: str = Field(default="", description="Section name.")


class JournalAttribute(BaseModel):
    """A keyword or classification attribute."""

    attribute_id: int = Field(default=0, ge=0, description="Attribute identifier.")
    attribute_name: str = Field(default="", description="Attribute label.")
    attribute_type_name: str = Field(default="Keywords", description="Keywords or Classification.")


class ChecklistQuestion(BaseModel):
    """A configured compliance question."""

    question_code: str = Field(default="", description="Compliance question code.")
    question_text: str = Field(default="", max_length=500, description="Verbatim-style prompt.")
    answer_type: str = Field(default="TYPE_CHECKBOX", description="ScholarOne answer type.")
    due_days_after_submission: int = Field(default=5, ge=0, description="Days after submission that the item is due.")
    blocks_submission: bool = Field(default=True, description="Whether an outstanding item blocks submission.")


# --------------------------------------------------------------------------
# Default reference data / seeded fixtures
# --------------------------------------------------------------------------


def _default_sections() -> Dict[str, Section]:
    names = [
        "Articles",
        "Review Essays",
        "Book Reviews",
        "Forum",
        "Notes and Documents",
        "Church History in Global Perspective",
        "From the Archives",
        "Digital Humanities",
        "Special Issue: Reformation Memory and the Archive",
        "Special Issue: Christianity and Empire",
        "Special Issue: Liturgy and Material Culture",
        "Special Issue: Global Pentecostalisms",
        "Roundtable",
        "Memorials",
    ]
    return {str(index): Section(section_id=index, name=name) for index, name in enumerate(names, start=1)}


def _default_attributes() -> Dict[str, JournalAttribute]:
    labels = [
        "Patristics (30-600)",
        "Late Antiquity",
        "Byzantine Christianity",
        "Medieval Latin West",
        "Medieval Greek East",
        "Reformation - Lutheran",
        "Reformation - Reformed",
        "Radical Reformation / Anabaptism",
        "Catholic Reform and Counter-Reformation",
        "Early Modern Missions",
        "American Religious History",
        "Modern European Theology",
        "Global Christianity",
        "Pentecostal and Charismatic Studies",
        "Ecumenical Movement",
        "Liturgical Studies",
        "History of Biblical Interpretation",
        "Gender, Race and Christian Practice",
    ]
    out: Dict[str, JournalAttribute] = {}
    for offset, label in enumerate(labels):
        attribute_id = 31 + offset
        out[str(attribute_id)] = JournalAttribute(
            attribute_id=attribute_id,
            attribute_name=label,
            attribute_type_name="Classification" if offset < 8 else "Keywords",
        )
    return out


def _default_checklist_questions() -> Dict[str, ChecklistQuestion]:
    entries = [
        ("CONFIRM_SOLE_SUBMISSION", "Confirm that the manuscript has been submitted solely to this journal and is not published, in press, or submitted elsewhere.", "TYPE_CHECKBOX", True),
        ("CONFIRM_ETHICS", "Confirm that all the research meets the ethical guidelines, including adherence to the legal requirements of the study country.", "TYPE_CHECKBOX", True),
        ("CONFLICT_OF_INTEREST", "Do you have any conflict of interest?", "TYPE_RADIO", True),
        ("FORMS_TRACKING_COI", "Track Conflict Forms", "TYPE_FILE", True),
        ("COAUTHOR_APPROVAL", "Have your co-authors had an opportunity to review the manuscript, and do they approve the version of the manuscript you are submitting?", "TYPE_CHECKBOX", True),
        ("STYLE_COMPLIANCE_CHICAGO_18", "Confirm that the manuscript conforms to the Chicago Manual of Style, 18th ed.", "TYPE_CHECKBOX", True),
        ("RESEARCH_FUNDING", "Is this article based on research that was funded entirely or partially by an outside source?", "TYPE_RADIO", False),
        ("SPECIAL_ISSUE", "Is this manuscript a candidate for a Special Issue?", "TYPE_RADIO", False),
        ("COVER_IMAGES", "Are any of the included images potential journal covers?", "TYPE_RADIO", False),
        ("PRODUCTION_CHARGES", "Do you want to pay for any production charges that you incur?", "TYPE_RADIO", False),
        ("PERMISSION_LETTERS", "Confirm that all required third-party permissions have been obtained.", "TYPE_CHECKBOX", False),
        ("ELIGIBLE_FOR_FEATURE", "Is this manuscript eligible for the journal's featured-article slot?", "TYPE_RADIO", False),
    ]
    return {
        code: ChecklistQuestion(
            question_code=code,
            question_text=text,
            answer_type=answer_type,
            due_days_after_submission=5,
            blocks_submission=blocks,
        )
        for code, text, answer_type, blocks in entries
    }


def _default_journals() -> Dict[str, Journal]:
    journal = Journal(
        journal_id=1,
        name="Church History: Studies in Christianity and Culture",
        site_short_name="churchhistory",
        digital_issn="0009-6407",
        publisher="Cambridge University Press",
        society="American Society of Church History",
        review_model="DOUBLE_BLIND",
        word_limit_hard=12000,
        word_limit_preferred_min=6000,
        word_limit_preferred_max=11000,
        abstract_word_limit=200,
        subheading_count_min=3,
        subheading_count_max=7,
        style_guide="Chicago Manual of Style, 18th ed.",
        default_revision_window_days=90,
        manuscript_prefix="CH",
        administrator_email="chhistadm@unc.edu",
    )
    return {"1": journal}


def _default_themed_issues() -> Dict[str, ThemedIssue]:
    issues = [
        ThemedIssue(
            issue_id=4,
            journal_id=1,
            title="Reformation Memory and the Archive",
            theme_description="Essays on how Reformation communities remembered, archived and re-used their own documentary past.",
            guest_editor_names=["Dr Marta Keller"],
            guest_editor_emails=["guesteditor@uni-heidelberg.de"],
            submission_deadline="2026-06-30",
            expected_publication_date="2027-03-01",
            section_id=9,
            accepted_types=["RESEARCH_ARTICLE", "REVIEW_ESSAY"],
            word_limit_max=12000,
            is_open=True,
        ),
        ThemedIssue(
            issue_id=5,
            journal_id=1,
            title="Christianity and Empire",
            theme_description="Christianity's entanglements with imperial power from Late Antiquity to the present.",
            guest_editor_names=["Prof Daniel Okoye"],
            guest_editor_emails=["d.okoye@example.org"],
            submission_deadline="2027-01-15",
            expected_publication_date="2027-11-01",
            section_id=10,
            accepted_types=["RESEARCH_ARTICLE", "HISTORIOGRAPHICAL_ESSAY"],
            word_limit_max=12000,
            is_open=True,
        ),
        ThemedIssue(
            issue_id=6,
            journal_id=1,
            title="Liturgy and Material Culture",
            theme_description="Objects, spaces and rituals in the history of Christian worship.",
            guest_editor_names=["Dr Ana Ruiz"],
            guest_editor_emails=["a.ruiz@example.org"],
            submission_deadline="2026-05-01",
            expected_publication_date="2027-01-01",
            section_id=11,
            accepted_types=["RESEARCH_ARTICLE", "PRIMARY_SOURCE_TRANSLATION"],
            word_limit_max=12000,
            is_open=False,
        ),
    ]
    return {str(issue.issue_id): issue for issue in issues}


def _default_invitations() -> Dict[str, EditorInvitation]:
    invite = EditorInvitation(
        invitation_id=88,
        journal_id=1,
        themed_issue_id=4,
        invited_by_name="Dr Marta Keller",
        invited_by_email="guesteditor@uni-heidelberg.de",
        invited_title="Reformation Memory and the Archive",
        invited_article_type="RESEARCH_ARTICLE",
        invitation_sent_date="2026-05-02",
        response_due_date="2026-06-30",
        status="PENDING",
    )
    return {"88": invite}


def _default_submissions() -> Dict[str, Submission]:
    submission = Submission(
        submission_ref=139,
        manuscript_number="CH-26-0139",
        journal_id=1,
        themed_issue_id=None,
        external_submission_id=None,
        title="Reformation Memory and the Archive of the Commune",
        abstract=(
            "This essay examines how Lutheran and Reformed communities in the Holy Roman Empire "
            "curated their own documentary past during the long sixteenth century. Drawing on "
            "municipal and consistorial archives in Saxony and the Palatinate, it argues that the "
            "practice of archival memory was itself a confessional act, shaping how later "
            "historians narrated the Reformation. The study traces three archival gestures: the "
            "collection of reforming correspondence, the invention of the document as relic, and "
            "the polemical use of the record in inter-confessional controversy."
        ),
        submission_type="RESEARCH_ARTICLE",
        section_ids=[1],
        keyword_attribute_ids=[31, 44],
        language="en_US",
        stage_id=2,
        status=1,
        status_detail="DECISION_PENDING",
        document_status_id=3,
        document_status_name="Revision Requested",
        in_draft_flag=False,
        submission_progress=0,
        current_round=1,
        date_started="2025-11-02T09:00:00Z",
        date_submitted="2025-11-20T14:30:00Z",
        date_last_activity="2026-04-15T10:00:00Z",
        revision_deadline=None,
        funding_statement="",
        competing_interest_statement="Nothing to disclose",
        submission_flags=[],
        transfer_sub_id=_stable_uuid("submission", 139, "2025-11-02T09:00:00Z"),
        article_word_count=9800,
        subheading_count=5,
    )
    return {"139": submission}


def _default_manuscript_versions() -> Dict[str, ManuscriptVersion]:
    version = ManuscriptVersion(
        version_id=1,
        submission_ref=139,
        document_id=45167001,
        revision_number=0,
        revision_suffix="",
        submission_number_latest="CH-26-0139",
        submission_number_original="CH-26-0139",
        added_date="2025-11-02T09:00:00Z",
        date_submitted="2025-11-20T14:30:00Z",
        in_draft_flag=False,
        is_current=True,
        decision_name="MAJOR_REVISION",
        document_status_name="Revision Requested",
    )
    return {"1": version}


def _default_contributors() -> Dict[str, Contributor]:
    first = Contributor(
        contributor_id=481,
        document_id=45167001,
        seq=1,
        given_name="Soyoung",
        family_name="Ham",
        email="author@example.edu",
        affiliation="University of Example",
        department="Department of History",
        country="US",
        orcid="0000-0002-7069-0989",
        contribution_role="AUTHOR",
        is_corresponding=True,
        include_in_browse=True,
        has_approved_version=True,
        disclosure_id=51,
    )
    second = Contributor(
        contributor_id=482,
        document_id=45167001,
        seq=2,
        given_name="Martin",
        family_name="Lechner",
        email="m.lechner@example.edu",
        affiliation="Universitat Heidelberg",
        department="Institut fur Kirchengeschichte",
        country="DE",
        orcid=None,
        contribution_role="CO_AUTHOR",
        is_corresponding=False,
        include_in_browse=True,
        has_approved_version=True,
        disclosure_id=52,
    )
    return {"481": first, "482": second}


def _default_disclosures() -> Dict[str, CompetingInterestDisclosure]:
    first = CompetingInterestDisclosure(
        disclosure_id=51,
        submission_ref=139,
        contributor_id=481,
        document_id=45167001,
        overall_declaration="NOTHING_TO_DISCLOSE",
        completed_date="2025-11-18",
        is_complete=True,
    )
    second = CompetingInterestDisclosure(
        disclosure_id=52,
        submission_ref=139,
        contributor_id=482,
        document_id=45167001,
        overall_declaration="NOTHING_TO_DISCLOSE",
        completed_date="2025-11-18",
        is_complete=True,
    )
    return {"51": first, "52": second}


def _default_review_rounds() -> Dict[str, ReviewRound]:
    review_round = ReviewRound(
        review_round_id=7,
        submission_ref=139,
        round=1,
        stage_id=2,
        status="COMPLETE",
        date_opened="2025-12-01",
        date_closed="2026-03-20",
        review_assignments=[
            ReviewAssignment(
                assignment_id=1,
                reviewer_label="Reviewer 1",
                status="COMPLETED",
                date_response_due="2025-12-05",
                date_due="2026-01-05",
                date_completed="2026-01-02",
                recommendation="MAJOR_REVISION",
            ),
            ReviewAssignment(
                assignment_id=2,
                reviewer_label="Reviewer 2",
                status="COMPLETED",
                date_response_due="2025-12-06",
                date_due="2026-01-06",
                date_completed="2026-01-04",
                recommendation="MAJOR_REVISION",
            ),
        ],
        files_count=2,
    )
    return {"7": review_round}


REVIEWER_ONE_COMMENT = (
    "The essay's central claim about archival memory as a confessional act is promising, but the "
    "argument rests almost entirely on Saxon evidence. The Palatinate material introduced in section "
    "three is never integrated into the thesis. Please either broaden the evidentiary base or narrow "
    "the claim, and engage the recent literature on early modern archival practice."
)

REVIEWER_TWO_COMMENT = (
    "Section four reads the 1548 correspondence as transparent testimony, yet the manuscript "
    "tradition is far more tangled than the essay allows. I would like to see a fuller discussion of "
    "the copies, their scribes and their provenance before conclusions are drawn about Reformation "
    "memory."
)

DECISION_LETTER_BODY = (
    "Dear Dr Ham,\n\nThank you for submitting 'Reformation Memory and the Archive of the Commune' "
    "(CH-26-0139) to Church History: Studies in Christianity and Culture. Both reviewers regard the "
    "essay as a promising contribution, but they ask for substantial revision before a final decision "
    "can be reached. Please address the evidentiary and philological concerns raised in the enclosed "
    "reports and submit a point-by-point response with your revised manuscript by 14 July 2026.\n\n"
    "With best wishes,\nThe Editorial Office"
)


def _default_reviewer_reports() -> Dict[str, ReviewerReport]:
    first = ReviewerReport(
        report_id=291,
        submission_ref=139,
        review_round_id=7,
        reviewer_label="Reviewer 1",
        recommendation="MAJOR_REVISION",
        confidence="HIGH",
        comments_to_author=REVIEWER_ONE_COMMENT,
        comments_to_editor="Confidential: the archival evidence may not support the thesis as written.",
        scored_answers=[
            ScoredAnswer(question_name="Originality", answer_name="Good", numeric_value=4.0),
            ScoredAnswer(question_name="Rigour", answer_name="Adequate", numeric_value=3.0),
        ],
        date_completed="2026-01-02",
    )
    second = ReviewerReport(
        report_id=292,
        submission_ref=139,
        review_round_id=7,
        reviewer_label="Reviewer 2",
        recommendation="MAJOR_REVISION",
        confidence="MEDIUM",
        comments_to_author=REVIEWER_TWO_COMMENT,
        comments_to_editor="Confidential: ask the author to reconsider the manuscript stemma.",
        scored_answers=[
            ScoredAnswer(question_name="Originality", answer_name="Good", numeric_value=4.0),
            ScoredAnswer(question_name="Rigour", answer_name="Needs work", numeric_value=2.0),
        ],
        date_completed="2026-01-04",
    )
    return {"291": first, "292": second}


def _default_decisions() -> Dict[str, Decision]:
    decision = Decision(
        decision_id=74,
        submission_ref=139,
        document_id=45167001,
        review_round=1,
        decision_name="MAJOR_REVISION",
        letter_body=DECISION_LETTER_BODY,
        letter_from_address="chhistadm@unc.edu",
        letter_to_address="author@example.edu",
        letter_cc_addresses=[],
        subject="Church History: Studies in Christianity and Culture - CH-26-0139",
        decision_sent_date="2026-04-15T10:00:00Z",
        revision_deadline="2026-07-14",
        revision_window_days=90,
        report_ids=[291, 292],
        is_rescindable=True,
        rescinded=False,
    )
    return {"74": decision}


def _default_correspondence() -> Dict[str, CorrespondenceMessage]:
    message = CorrespondenceMessage(
        message_id=4180,
        message_uuid=_stable_uuid("correspondence", 4180),
        thread_ref=None,
        kind="EDITOR_INVITATION",
        direction="INBOUND",
        from_address="guesteditor@uni-heidelberg.de",
        to_address="author@example.edu",
        subject="Invitation: Reformation Memory and the Archive",
        body_text=(
            "Dear Dr Ham,\n\nWe would be glad to consider a contribution from you for the themed issue "
            "'Reformation Memory and the Archive'. The deadline for submissions to the issue is 30 June 2026.\n\n"
            "With best wishes,\nDr Marta Keller"
        ),
        sent_date="2026-05-02T09:00:00Z",
        requires_response=True,
        response_due_date="2026-06-30",
        is_read=False,
        linked_invitation_id=88,
    )
    decision_letter = CorrespondenceMessage(
        message_id=4190,
        message_uuid=_stable_uuid("correspondence", 4190),
        thread_ref=139,
        document_id=45167001,
        kind="DECISION_LETTER",
        direction="INBOUND",
        from_address="chhistadm@unc.edu",
        to_address="author@example.edu",
        subject="Church History: Studies in Christianity and Culture - CH-26-0139",
        body_text=DECISION_LETTER_BODY,
        sent_date="2026-04-15T10:00:00Z",
        related_round=1,
        requires_response=True,
        response_due_date="2026-07-14",
        is_read=False,
        linked_decision_id=74,
    )
    return {"4180": message, "4190": decision_letter}


def _default_counters() -> Dict[str, int]:
    return {
        "submission_ref": 142,
        "manuscript_seq": 142,
        "invitation_stub": 44,
        "version_id": 400,
        "document_id": 45167893,
        "file_id": 881,
        "contributor_id": 501,
        "disclosure_id": 61,
        "permission_id": 71,
        "compliance_item_id": 9931,
        "message_id": 4200,
        "invitation_id": 89,
        "review_round_id": 20,
        "report_id": 400,
        "decision_id": 80,
        "response_id": 55,
    }


class ManuscriptDeskState(BaseModel):
    """Complete state of the author-side manuscript desk."""

    current_time: str = Field(default="2026-06-19T08:00:00Z", description="Current time as an ISO-8601 string.")
    author_account: AuthorAccount = Field(default_factory=AuthorAccount, description="The signed-in author's own record.")
    counters: Dict[str, int] = Field(default_factory=_default_counters, description="Deterministic identifier counters.")

    journals: Dict[str, Journal] = Field(default_factory=_default_journals, description="Journals, keyed by journal id.")
    themed_issues: Dict[str, ThemedIssue] = Field(default_factory=_default_themed_issues, description="Themed issues keyed by issue id.")
    submissions: Dict[str, Submission] = Field(default_factory=_default_submissions, description="Submission dossiers keyed by submission_ref.")
    manuscript_versions: Dict[str, ManuscriptVersion] = Field(default_factory=_default_manuscript_versions, description="Version chain keyed by version id.")
    manuscript_files: Dict[str, ManuscriptFile] = Field(default_factory=dict, description="Attached files keyed by file id.")
    contributors: Dict[str, Contributor] = Field(default_factory=_default_contributors, description="Contributors keyed by contributor id.")
    disclosures: Dict[str, CompetingInterestDisclosure] = Field(default_factory=_default_disclosures, description="Disclosures keyed by disclosure id.")
    permissions: Dict[str, PermissionRecord] = Field(default_factory=dict, description="Permission records keyed by permission id.")
    compliance_items: Dict[str, ComplianceItem] = Field(default_factory=dict, description="Checklist items keyed by item id.")
    correspondence_messages: Dict[str, CorrespondenceMessage] = Field(default_factory=_default_correspondence, description="Inbox keyed by message id.")
    editor_invitations: Dict[str, EditorInvitation] = Field(default_factory=_default_invitations, description="Invitations keyed by invitation id.")
    review_rounds: Dict[str, ReviewRound] = Field(default_factory=_default_review_rounds, description="Review rounds keyed by round id.")
    reviewer_reports: Dict[str, ReviewerReport] = Field(default_factory=_default_reviewer_reports, description="Reviewer reports keyed by report id.")
    decisions: Dict[str, Decision] = Field(default_factory=_default_decisions, description="Decisions keyed by decision id.")
    point_by_point_responses: Dict[str, PointByPointResponse] = Field(default_factory=dict, description="Responses keyed by response id.")

    sections: Dict[str, Section] = Field(default_factory=_default_sections, description="Journal sections keyed by section id.")
    attributes: Dict[str, JournalAttribute] = Field(default_factory=_default_attributes, description="Keyword/classification attributes keyed by id.")
    checklist_questions: Dict[str, ChecklistQuestion] = Field(default_factory=_default_checklist_questions, description="Configured checklist questions keyed by code.")

    submission_types: List[str] = Field(
        default=[
            "RESEARCH_ARTICLE",
            "REVIEW_ESSAY",
            "BOOK_REVIEW",
            "BOOK_REVIEW_ESSAY",
            "FORUM_CONTRIBUTION",
            "SPECIAL_ISSUE_INTRODUCTION",
            "RESEARCH_NOTE",
            "ROUNDTABLE_RESPONSE",
            "HISTORIOGRAPHICAL_ESSAY",
            "METHODOLOGICAL_ESSAY",
            "PRIMARY_SOURCE_TRANSLATION",
            "DIGITAL_HUMANITIES_REPORT",
            "DISSERTATION_ABSTRACT",
            "MEMORIAL_NOTE",
            "EDITORIAL",
            "ERRATUM",
        ],
        description="Article-type vocabulary.",
    )
    file_designations: List[str] = Field(
        default=[
            "MAIN_DOCUMENT",
            "TITLE_PAGE",
            "ABSTRACT",
            "FIGURE",
            "TABLE",
            "ILLUSTRATION",
            "MAP",
            "SUPPLEMENTARY_MATERIAL",
            "RESPONSE_TO_REVIEWERS",
            "PRODUCTION_COPY",
            "LATEX_SOURCE",
            "DATA_APPENDIX",
            "PERMISSION_LETTER",
            "CURRICULUM_VITAE",
            "COPYRIGHT_TRANSFER_FORM",
        ],
        description="File designation vocabulary.",
    )
    countries: List[str] = Field(
        default=[
            "US", "GB", "CA", "DE", "FR", "NL", "BE", "IT", "ES", "IE",
            "CH", "AT", "SE", "NO", "DK", "FI", "PL", "AU", "NZ", "ZA",
            "BR", "KE", "NG", "IN", "KR", "CN",
        ],
        description="ISO 3166-1 alpha-2 country codes.",
    )
    locales: List[str] = Field(
        default=["en_US", "en_GB", "fr_CA", "zh_CN", "de_DE", "nl_NL"],
        description="Supported locales.",
    )
    submission_flags: List[str] = Field(
        default=[
            "Special Attention Please",
            "Second Opinion Required",
            "Ethics Review Needed",
            "Permissions Pending",
            "Word Limit Warning",
            "Style Check Required",
            "Themed Issue Candidate",
            "Invited Submission",
            "Transfer Candidate",
            "Double Submission Query",
        ],
        description="Submission flag vocabulary.",
    )
    decision_names: List[str] = Field(
        default=[
            "ACCEPT",
            "CONDITIONALLY_ACCEPT",
            "MINOR_REVISION",
            "MAJOR_REVISION",
            "REJECT_AND_RESUBMIT",
            "REJECT_WITH_RESUBMISSION_OPTION",
            "IMMEDIATE_REJECT",
            "REJECT",
            "TRANSFER_TO_ANOTHER_JOURNAL",
            "WITHDRAWN_BY_AUTHOR",
        ],
        description="Decision vocabulary.",
    )
    correspondence_kinds: List[str] = Field(
        default=[
            "EDITOR_INVITATION",
            "SUBMISSION_RECEIPT",
            "ACKNOWLEDGEMENT_OF_RECEIPT",
            "REVIEWER_INVITATION_COPY",
            "DECISION_LETTER",
            "REVIEWER_REPORT",
            "REVISION_DEADLINE_NOTICE",
            "REVISION_REMINDER",
            "COMPETING_INTEREST_FORM_REQUEST",
            "COPYRIGHT_FORM_REQUEST",
            "PERMISSION_REQUEST",
            "ETHICS_QUERY",
            "PRODUCTION_QUERY",
            "PROOF_NOTIFICATION",
            "WITHDRAWAL_CONFIRMATION",
            "EXTENSION_DECISION",
        ],
        description="Correspondence kind vocabulary.",
    )
    document_status_names: List[str] = Field(
        default=[
            "Draft",
            "Submitted",
            "Forward to Admin",
            "Admin Checklist",
            "Assign Associate Editor",
            "Select Reviewers",
            "Invite Reviewers",
            "Assign Reviewers",
            "Awaiting Reviewer Scores",
            "Required Reviews Complete",
            "Make Recommendation",
            "Make Decision",
            "Revision Requested",
            "Revision in Progress",
            "Resubmitted",
            "Production",
            "Published",
            "Withdrawn",
        ],
        description="Workflow status-name vocabulary.",
    )
    coi_relationship_types: List[str] = Field(
        default=[
            "Nothing to disclose",
            "Grant / research support",
            "Consulting fee",
            "Employment",
            "Royalties",
            "Stock or stock options",
            "Honoraria for lectures",
            "Travel/accommodation reimbursement",
            "Patents - planned",
            "Patents - pending",
            "Patents - issued",
            "Board membership",
            "Editorial role at another journal",
            "Expert testimony",
        ],
        description="ICMJE relationship-type vocabulary.",
    )
    material_types: List[str] = Field(
        default=[
            "FIGURE",
            "TABLE",
            "MAP",
            "ILLUSTRATION",
            "PHOTOGRAPH",
            "LENGTHY_QUOTATION",
            "ARCHIVAL_MATERIAL",
            "MANUSCRIPT_REPRODUCTION",
            "INTERVIEW_TRANSCRIPT",
            "PRIVATELY_HELD_MATERIAL",
            "LITURGICAL_TEXT",
            "SCREENSHOT",
        ],
        description="Third-party material-type vocabulary.",
    )
    clearance_routes: List[str] = Field(
        default=[
            "RIGHTSLINK_CCC",
            "PLSCLEAR",
            "PUBLISHER_DIRECT",
            "SOCIETY_ARCHIVE",
            "CREATIVE_COMMONS",
            "PUBLIC_DOMAIN",
            "AUTHOR_OWN",
            "INSTITUTIONAL_LICENCE",
            "ORPHAN_WORK_STATEMENT",
        ],
        description="Clearance route vocabulary.",
    )
    cc_licenses: List[str] = Field(
        default=[
            "CC-BY-4.0",
            "CC-BY-NC-4.0",
            "CC-BY-ND-4.0",
            "CC-BY-SA-4.0",
            "CC0-1.0",
            "PUBLIC-DOMAIN-MARK",
            "CUSTOM-WRITTEN-LICENCE",
        ],
        description="Creative Commons licence vocabulary.",
    )
    review_recommendations: List[str] = Field(
        default=[
            "ACCEPT_AS_IS",
            "ACCEPT_WITH_MINOR_REVISIONS",
            "MAJOR_REVISION",
            "REJECT_AND_RESUBMIT",
            "REJECT",
            "UNABLE_TO_REVIEW",
            "REVIEW_WITH_CONFIDENCE_HIGH",
            "REVIEW_WITH_CONFIDENCE_MEDIUM",
            "REVIEW_WITH_CONFIDENCE_LOW",
        ],
        description="Reviewer recommendation vocabulary.",
    )
    revision_windows: Dict[str, int] = Field(
        default={
            "CONDITIONALLY_ACCEPT": 21,
            "MINOR_REVISION": 30,
            "MAJOR_REVISION": 90,
            "REJECT_AND_RESUBMIT": 180,
            "DEFAULT": 90,
        },
        description="Revision window length by decision name.",
    )


DATABASE_SCHEMA = [
    AuthorAccount,
    Journal,
    ThemedIssue,
    Submission,
    ManuscriptVersion,
    ManuscriptFile,
    Contributor,
    CompetingInterestDisclosure,
    SupportForWork,
    AreaInterestRelationship,
    IntellectualProperty,
    EditorBoardRelationship,
    PermissionRecord,
    ComplianceItem,
    CorrespondenceMessage,
    EditorInvitation,
    ReviewRound,
    ReviewAssignment,
    ReviewerReport,
    ScoredAnswer,
    Decision,
    PointByPointResponse,
    ResponseItem,
    Section,
    JournalAttribute,
    ChecklistQuestion,
    ManuscriptDeskState,
]


# --------------------------------------------------------------------------
# Authoring policy
# --------------------------------------------------------------------------

AUTHORING_POLICY: dict = {
    "seed": [
        "/current_time",
        "/author_account",
        "/counters",
        "/journals",
        "/themed_issues",
        "/editor_invitations",
        "/correspondence_messages",
        "/submissions",
        "/manuscript_versions",
        "/manuscript_files",
        "/contributors",
        "/disclosures",
        "/permissions",
        "/compliance_items",
        "/review_rounds",
        "/reviewer_reports",
        "/decisions",
        "/point_by_point_responses",
        "/sections",
        "/attributes",
        "/checklist_questions",
        "/submission_types",
        "/file_designations",
        "/countries",
        "/locales",
        "/submission_flags",
        "/decision_names",
        "/correspondence_kinds",
        "/document_status_names",
        "/coi_relationship_types",
        "/material_types",
        "/clearance_routes",
        "/cc_licenses",
        "/review_recommendations",
        "/revision_windows",
    ],
    "advance": [
        "/current_time",
        "/journals",
        "/themed_issues",
        "/editor_invitations",
        "/correspondence_messages",
        "/review_rounds",
        "/reviewer_reports",
        "/decisions",
    ],
    "protected": [
        "/author_account/person_id",
        "/author_account/given_name",
        "/author_account/family_name",
        "/author_account/primary_email",
        "/author_account/created_date",
        "/counters",
    ],
    "collections": {
        "/journals": {"key": "journal_id"},
        "/themed_issues": {"key": "issue_id"},
        "/editor_invitations": {"key": "invitation_id", "counter": "/counters/invitation_id"},
        "/submissions": {"key": "submission_ref", "counter": "/counters/submission_ref"},
        "/manuscript_versions": {"key": "version_id", "counter": "/counters/version_id"},
        "/manuscript_files": {"key": "file_id", "counter": "/counters/file_id"},
        "/contributors": {"key": "contributor_id", "counter": "/counters/contributor_id"},
        "/disclosures": {"key": "disclosure_id", "counter": "/counters/disclosure_id"},
        "/permissions": {"key": "permission_id", "counter": "/counters/permission_id"},
        "/compliance_items": {"key": "item_id", "counter": "/counters/compliance_item_id"},
        "/correspondence_messages": {"key": "message_id", "counter": "/counters/message_id"},
        "/review_rounds": {"key": "review_round_id", "counter": "/counters/review_round_id"},
        "/reviewer_reports": {"key": "report_id", "counter": "/counters/report_id"},
        "/decisions": {"key": "decision_id", "counter": "/counters/decision_id"},
        "/point_by_point_responses": {"key": "response_id", "counter": "/counters/response_id"},
        "/sections": {"key": "section_id"},
        "/attributes": {"key": "attribute_id"},
    },
}


def _validate_links(state: dict) -> None:
    journals = state.get("journals", {}) or {}
    versions = state.get("manuscript_versions", {}) or {}
    submissions = state.get("submissions", {}) or {}
    contributor_ids = set(state.get("contributors", {}) or {})
    disclosure_ids = set(state.get("disclosures", {}) or {})
    document_ids = {str(v.get("document_id")) for v in versions.values()}

    for key, submission in submissions.items():
        if str(submission.get("journal_id")) not in journals:
            raise ValueError(f"submission {key} references an unknown journal")
        issue_id = submission.get("themed_issue_id")
        if issue_id is not None and str(issue_id) not in (state.get("themed_issues", {}) or {}):
            raise ValueError(f"submission {key} references an unknown themed issue")

    for key, version in versions.items():
        if str(version.get("submission_ref")) not in submissions:
            raise ValueError(f"version {key} references an unknown submission")

    for key, contributor in (state.get("contributors", {}) or {}).items():
        if str(contributor.get("document_id")) not in document_ids:
            raise ValueError(f"contributor {key} references an unknown document")
        disclosure_id = contributor.get("disclosure_id")
        if disclosure_id is not None and str(disclosure_id) not in disclosure_ids:
            raise ValueError(f"contributor {key} references an unknown disclosure")

    for key, disclosure in (state.get("disclosures", {}) or {}).items():
        if str(disclosure.get("submission_ref")) not in submissions:
            raise ValueError(f"disclosure {key} references an unknown submission")
        if str(disclosure.get("contributor_id")) not in contributor_ids:
            raise ValueError(f"disclosure {key} references an unknown contributor")

    for key, permission in (state.get("permissions", {}) or {}).items():
        if str(permission.get("submission_ref")) not in submissions:
            raise ValueError(f"permission {key} references an unknown submission")

    for key, item in (state.get("compliance_items", {}) or {}).items():
        if str(item.get("submission_ref")) not in submissions:
            raise ValueError(f"compliance item {key} references an unknown submission")

    for key, message in (state.get("correspondence_messages", {}) or {}).items():
        thread = message.get("thread_ref")
        if thread is not None and str(thread) not in submissions:
            raise ValueError(f"message {key} references an unknown submission")

    for key, round_row in (state.get("review_rounds", {}) or {}).items():
        if str(round_row.get("submission_ref")) not in submissions:
            raise ValueError(f"review round {key} references an unknown submission")

    for key, report in (state.get("reviewer_reports", {}) or {}).items():
        if str(report.get("submission_ref")) not in submissions:
            raise ValueError(f"report {key} references an unknown submission")

    for key, decision in (state.get("decisions", {}) or {}).items():
        if str(decision.get("submission_ref")) not in submissions:
            raise ValueError(f"decision {key} references an unknown submission")
        if str(decision.get("document_id")) not in document_ids:
            raise ValueError(f"decision {key} references an unknown document")

    for key, response in (state.get("point_by_point_responses", {}) or {}).items():
        if str(response.get("submission_ref")) not in submissions:
            raise ValueError(f"response {key} references an unknown submission")


def _validate_committed_history(before: dict, after: dict) -> None:
    for key, old in (before.get("manuscript_versions", {}) or {}).items():
        new = (after.get("manuscript_versions", {}) or {}).get(key)
        if new is None:
            raise ValueError(f"committed manuscript version {key} cannot be removed")
        for field in ("revision_number", "document_id", "submission_ref"):
            if old.get(field) != new.get(field):
                raise ValueError(f"committed manuscript version {key} cannot change {field}")
    for key, old in (before.get("submissions", {}) or {}).items():
        new = (after.get("submissions", {}) or {}).get(key)
        if new is None:
            raise ValueError(f"committed submission {key} cannot be removed")
        if old.get("manuscript_number") and old.get("manuscript_number") != new.get("manuscript_number"):
            raise ValueError(f"committed submission {key} cannot change manuscript_number")
    for key, old in (before.get("decisions", {}) or {}).items():
        new = (after.get("decisions", {}) or {}).get(key)
        if new is None:
            raise ValueError(f"committed decision {key} cannot be removed")
        if old.get("is_rescindable") is False and new.get("is_rescindable") is True:
            raise ValueError(f"decision {key} rescindability cannot be restored")


def _validate_domain_effects(after: dict) -> None:
    versions = after.get("manuscript_versions", {}) or {}
    currents: Dict[str, int] = {}
    for version in versions.values():
        key = str(version.get("submission_ref"))
        if version.get("is_current"):
            currents[key] = currents.get(key, 0) + 1
    for key, count in currents.items():
        if count > 1:
            raise ValueError(f"submission {key} has more than one current version")

    per_document: Dict[str, List[dict]] = {}
    for contributor in (after.get("contributors", {}) or {}).values():
        per_document.setdefault(str(contributor.get("document_id")), []).append(contributor)
    for document_id, rows in per_document.items():
        corresponding = [row for row in rows if row.get("is_corresponding")]
        if len(corresponding) > 1:
            raise ValueError(f"document {document_id} has multiple corresponding authors")
        seqs = [row.get("seq") for row in rows]
        if len(seqs) != len(set(seqs)):
            raise ValueError(f"document {document_id} has duplicate contributor sequence numbers")

    for key, decision in (after.get("decisions", {}) or {}).items():
        name = decision.get("decision_name")
        if name in REVISABLE_DECISIONS and not decision.get("revision_deadline"):
            raise ValueError(f"decision {key} is a revision decision without a revision deadline")
        if name != "IMMEDIATE_REJECT" and not (decision.get("report_ids") or []):
            raise ValueError(f"decision {key} must cite at least one reviewer report")


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate an authored transition between two serialized states."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"unknown authoring mode: {mode!r}")
    if not isinstance(before, dict) or not isinstance(after, dict):
        raise ValueError("authoring states must be dictionaries")

    _validate_links(after)
    _validate_committed_history(before, after)
    _validate_domain_effects(after)


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------


class HistoricalTheologyManuscriptDesk:
    """Author-side manuscript submission and peer-review desk."""

    def __init__(self, config: dict):
        """Initialise the environment; ALL state lives in ``self.config``."""
        self.config = ManuscriptDeskState(**config)

    # -- private helpers ---------------------------------------------------

    def _err(self, code: str, key: str, message: str, **extra: object) -> dict:
        payload: Dict[str, object] = {"code": code, "error_key": key, "message": message}
        payload.update(extra)
        return {"status": "FAILURE", "call_id": f"call-{key}", "error": payload}

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> datetime.date:
        return _parse_dt(self.config.current_time).date()

    def _nid(self, name: str) -> int:
        counters = self.config.counters
        value = int(counters.get(name, 1))
        counters[name] = value + 1
        return value

    def _journal(self, journal_id: int) -> Optional[Journal]:
        return self.config.journals.get(str(journal_id))

    def _submission(self, submission_ref: int) -> Optional[Submission]:
        return self.config.submissions.get(str(submission_ref))

    def _versions_of(self, submission_ref: int) -> List[ManuscriptVersion]:
        rows = [v for v in self.config.manuscript_versions.values() if v.submission_ref == submission_ref]
        rows.sort(key=lambda v: v.revision_number)
        return rows

    def _current_version(self, submission_ref: int) -> Optional[ManuscriptVersion]:
        rows = self._versions_of(submission_ref)
        for row in rows:
            if row.is_current:
                return row
        return rows[-1] if rows else None

    def _open_version(self, submission_ref: int) -> Optional[ManuscriptVersion]:
        rows = [v for v in self._versions_of(submission_ref) if v.in_draft_flag]
        return rows[-1] if rows else None

    def _target_version(self, submission_ref: int) -> Optional[ManuscriptVersion]:
        return self._open_version(submission_ref) or self._current_version(submission_ref)

    def _document_ids(self, submission_ref: int) -> List[int]:
        return [v.document_id for v in self._versions_of(submission_ref)]

    def _files_of(self, submission_ref: int) -> List[ManuscriptFile]:
        docs = set(self._document_ids(submission_ref))
        return [f for f in self.config.manuscript_files.values() if f.document_id in docs]

    def _contributors_of(self, submission_ref: int) -> List[Contributor]:
        docs = set(self._document_ids(submission_ref))
        rows = [c for c in self.config.contributors.values() if c.document_id in docs]
        rows.sort(key=lambda c: c.seq)
        return rows

    def _rounds_of(self, submission_ref: int) -> List[ReviewRound]:
        rows = [r for r in self.config.review_rounds.values() if r.submission_ref == submission_ref]
        rows.sort(key=lambda r: r.round)
        return rows

    def _active_round(self, submission_ref: int) -> Optional[ReviewRound]:
        rows = [r for r in self._rounds_of(submission_ref) if r.status != "CANCELLED"]
        return rows[-1] if rows else None

    def _reports_of(self, submission_ref: int, round_number: Optional[int] = None) -> List[ReviewerReport]:
        released_ids = set()
        for decision in self.config.decisions.values():
            if decision.submission_ref == submission_ref:
                released_ids.update(decision.report_ids)
        rows = [
            r
            for r in self.config.reviewer_reports.values()
            if r.submission_ref == submission_ref and r.report_id in released_ids
        ]
        if round_number is not None:
            rounds = [r for r in self._rounds_of(submission_ref) if r.round == round_number]
            round_ids = {r.review_round_id for r in rounds}
            rows = [r for r in rows if r.review_round_id in round_ids]
        rows.sort(key=lambda r: r.report_id)
        return rows

    def _permission_blockers(self, submission_ref: int) -> List[dict]:
        out = []
        for record in sorted(self.config.permissions.values(), key=lambda p: p.permission_id):
            if record.submission_ref != submission_ref:
                continue
            if record.required_by != "WITH_REVISION":
                continue
            if record.status in ("GRANTED", "NOT_REQUIRED"):
                continue
            out.append(
                {
                    "permission_id": record.permission_id,
                    "material_label": record.material_label,
                    "status": record.status,
                    "required_by": record.required_by,
                }
            )
        return out

    def _display_status(self, item: ComplianceItem, now: datetime.datetime) -> str:
        status = item.status
        if status in ("COMPLETED", "WAIVED"):
            return status
        due = _parse_dt(item.date_due) if item.date_due else None
        if due is not None and due < now:
            return "OVERDUE"
        return status

    def _outstanding_blockers(self, submission_ref: int) -> List[tuple]:
        now = _parse_dt(self._now())
        rows = []
        for item in self.config.compliance_items.values():
            if item.submission_ref != submission_ref or not item.blocks_submission:
                continue
            status = self._display_status(item, now)
            if status in ("COMPLETED", "WAIVED"):
                continue
            rows.append((item, status))
        rows.sort(key=lambda pair: pair[0].item_id)
        return rows

    def _item_by_code(self, submission_ref: int, code: str) -> Optional[ComplianceItem]:
        for item in self.config.compliance_items.values():
            if item.submission_ref == submission_ref and item.question_code == code:
                return item
        return None

    def _journal_admin(self, journal: Journal) -> str:
        if journal.administrator_email:
            return journal.administrator_email
        return f"admin@{journal.site_short_name or 'journal'}.example.edu"

    def _make_message(
        self,
        kind: str,
        subject: str,
        body: str,
        submission_ref: Optional[int],
        from_address: str,
        document_id: Optional[int] = None,
        related_round: Optional[int] = None,
        requires_response: bool = False,
        response_due_date: Optional[str] = None,
        linked_decision_id: Optional[int] = None,
        linked_invitation_id: Optional[int] = None,
        direction: str = "INBOUND",
    ) -> CorrespondenceMessage:
        message_id = self._nid("message_id")
        to_address = self.config.author_account.primary_email or "author@example.edu"
        if direction == "OUTBOUND":
            from_address, to_address = to_address, from_address
        message = CorrespondenceMessage(
            message_id=message_id,
            message_uuid=_stable_uuid("correspondence", message_id),
            thread_ref=submission_ref,
            document_id=document_id,
            kind=kind,
            direction=direction,
            from_address=from_address,
            to_address=to_address,
            subject=subject[:500],
            body_text=body[:20000],
            sent_date=self._now(),
            related_round=related_round,
            requires_response=requires_response,
            response_due_date=response_due_date,
            is_read=False,
            linked_decision_id=linked_decision_id,
            linked_invitation_id=linked_invitation_id,
        )
        self.config.correspondence_messages[str(message_id)] = message
        return message

    def _complete_item(self, item: ComplianceItem) -> None:
        item.status = "COMPLETED"
        item.date_completed = self._now()

    def _sync_coi_items(self, submission_ref: int) -> List[ComplianceItem]:
        contributors = self._contributors_of(submission_ref)
        all_complete = bool(contributors) and all(
            c.disclosure_id is not None
            and self.config.disclosures.get(str(c.disclosure_id)) is not None
            and self.config.disclosures[str(c.disclosure_id)].is_complete
            for c in contributors
        )
        touched = []
        for item in self.config.compliance_items.values():
            if item.submission_ref != submission_ref:
                continue
            if item.question_code not in ("CONFLICT_OF_INTEREST", "FORMS_TRACKING_COI"):
                continue
            if all_complete:
                if item.status != "COMPLETED":
                    self._complete_item(item)
                touched.append(item)
        touched.sort(key=lambda i: i.item_id)
        return touched

    def _sync_coauthor_item(self, submission_ref: int) -> Optional[ComplianceItem]:
        item = self._item_by_code(submission_ref, "COAUTHOR_APPROVAL")
        if item is None:
            item = ComplianceItem(
                item_id=self._nid("compliance_item_id"),
                submission_ref=submission_ref,
                round=0,
                question_code="COAUTHOR_APPROVAL",
                question_text="Have your co-authors had an opportunity to review the manuscript, and do they approve the version of the manuscript you are submitting?",
                answer_type="TYPE_CHECKBOX",
                status="OPEN",
                date_due=None,
                blocks_submission=True,
            )
            self.config.compliance_items[str(item.item_id)] = item
        contributors = self._contributors_of(submission_ref)
        if contributors and all(c.has_approved_version for c in contributors):
            if item.status != "COMPLETED":
                self._complete_item(item)
        else:
            item.status = "OPEN"
            item.date_completed = None
        return item

    def _create_draft(
        self,
        journal: Journal,
        themed_issue: Optional[ThemedIssue],
        submission_type: str,
        title: str,
        language: str,
    ) -> Submission:
        now = self._now()
        submission_ref = self._nid("submission_ref")
        submission = Submission(
            submission_ref=submission_ref,
            manuscript_number=None,
            journal_id=journal.journal_id,
            themed_issue_id=themed_issue.issue_id if themed_issue else None,
            title=title,
            submission_type=submission_type,
            section_ids=[themed_issue.section_id] if themed_issue and themed_issue.section_id else [],
            language=language,
            date_started=now,
            date_last_activity=now,
            transfer_sub_id=_stable_uuid("submission", submission_ref, now),
        )
        self.config.submissions[str(submission_ref)] = submission

        version_id = self._nid("version_id")
        version = ManuscriptVersion(
            version_id=version_id,
            submission_ref=submission_ref,
            document_id=self._nid("document_id"),
            revision_number=0,
            revision_suffix="",
            submission_number_latest="",
            submission_number_original="",
            added_date=now,
            date_submitted=None,
            in_draft_flag=True,
            is_current=True,
            decision_name=None,
            document_status_name="Draft",
        )
        self.config.manuscript_versions[str(version_id)] = version
        return submission

    def _instantiate_checklist(self, submission_ref: int) -> List[ComplianceItem]:
        now = _parse_dt(self._now())
        created = []
        for question in self.config.checklist_questions.values():
            item_id = self._nid("compliance_item_id")
            due = now + datetime.timedelta(days=question.due_days_after_submission)
            item = ComplianceItem(
                item_id=item_id,
                submission_ref=submission_ref,
                round=0,
                question_code=question.question_code,
                question_text=question.question_text,
                answer_type=question.answer_type,
                status="OPEN",
                date_due=_fmt_dt(due),
                blocks_submission=question.blocks_submission,
            )
            self.config.compliance_items[str(item_id)] = item
            created.append(item)
        return created

    def _submission_dump(self, submission: Submission) -> dict:
        payload = submission.model_dump()
        version = self._current_version(submission.submission_ref)
        if submission.manuscript_number and version is not None:
            payload["display_id"] = f"{submission.manuscript_number}{version.revision_suffix}"
        return payload

    def _invitation_expired(self, invitation: EditorInvitation) -> bool:
        due = _parse_date(invitation.response_due_date)
        return due is not None and self._today() > due

    # -- account & discovery ----------------------------------------------

    @tool
    def get_author_account(self) -> dict:
        """Return the signed-in author's own account record.

        Returns:
            Dictionary containing the author account.
        """
        return {"author_account": self.config.author_account.model_dump()}

    @tool
    def update_author_account(
        self,
        institution: Optional[str] = None,
        department: str = "",
        country: Optional[str] = None,
        orcid: Optional[str] = None,
        preferred_public_name: Optional[str] = None,
        phone: str = "",
    ) -> dict:
        """Patch the author's own profile, validating ORCID and country.

        Args:
            institution: Primary affiliation, <=255 chars; omitted keeps the current value.
            department: Department, <=255 chars; an empty string keeps the current value.
            country: ISO 3166-1 alpha-2 code from the seeded country list.
            orcid: ORCID iD, checksum-validated; an empty string clears it.
            preferred_public_name: Publication name, <=200 chars; an empty string clears it.
            phone: Telephone, <=40 chars; an empty string keeps the current value.

        Returns:
            Dictionary containing the updated author account, or a refusal envelope.
        """
        account = self.config.author_account
        new_institution = institution if institution is not None else account.institution
        new_department = department if department else account.department
        new_country = country if country is not None else account.country
        new_phone = phone if phone else account.phone
        new_public_name = preferred_public_name if preferred_public_name is not None else account.preferred_public_name
        new_orcid = account.orcid
        new_validated = account.orcid_validated

        if orcid is not None:
            if orcid == "":
                new_orcid, new_validated = None, False
            else:
                if not _orcid_valid(orcid):
                    return self._err(
                        "400",
                        "invalid_orcid_format",
                        "The ORCID iD must match the pattern 0000-0000-0000-000X and pass its checksum.",
                    )
                new_orcid, new_validated = orcid, True

        if country is not None and country not in self.config.countries:
            return self._err("400", "unknown_country", "That country code is not in the journal's country list.")
        if len(new_institution) > 255:
            return self._err("400", "invalid_institution", "The institution name is too long.")
        if len(new_department) > 255:
            return self._err("400", "invalid_department", "The department name is too long.")
        if len(new_phone) > 40:
            return self._err("400", "invalid_phone", "The telephone number is too long.")
        if new_public_name is not None and len(new_public_name) > 200:
            return self._err("400", "invalid_public_name", "The preferred public name is too long.")

        account.institution = new_institution
        account.department = new_department
        account.country = new_country
        account.phone = new_phone
        account.preferred_public_name = new_public_name or None
        account.orcid = new_orcid
        account.orcid_validated = new_validated
        account.last_modified = self._now()
        return {"author_account": account.model_dump()}

    @tool
    def get_journal_configuration(
        self,
        journal_id: int,
        include: List[str] = ["sections", "attributes", "file_designations", "checklist_questions"],
    ) -> dict:
        """Return a journal's configuration vocabulary for discovery.

        Args:
            journal_id: Journal to configure against.
            include: Blocks to return from sections, attributes, file_designations, checklist_questions.

        Returns:
            Dictionary with the journal record and the requested configuration blocks.
        """
        journal = self._journal(journal_id)
        if journal is None:
            return self._err("404", "journal_not_found", "No journal exists with that identifier.")

        payload: Dict[str, object] = {"journal": journal.model_dump(), "article_types": list(self.config.submission_types)}

        if "sections" in include:
            rows = sorted(self.config.sections.values(), key=lambda s: s.section_id)
            payload["sections"] = [row.model_dump() for row in rows]
        if "attributes" in include:
            rows = sorted(self.config.attributes.values(), key=lambda a: a.attribute_id)
            payload["attributes"] = [row.model_dump() for row in rows]
        if "file_designations" in include:
            payload["file_designations"] = list(self.config.file_designations)
        if "checklist_questions" in include:
            payload["checklist_questions"] = [
                {
                    "question_code": question.question_code,
                    "question_text": question.question_text,
                    "answer_type": question.answer_type,
                    "due_days_after_submission": question.due_days_after_submission,
                    "blocks_submission": question.blocks_submission,
                }
                for question in self.config.checklist_questions.values()
            ]
        return payload

    @tool
    def list_themed_issues(self, journal_id: int, only_open: bool = True) -> dict:
        """List a journal's themed issues with their hard submission deadlines.

        Args:
            journal_id: Journal whose themed issues are listed.
            only_open: When true, return only issues whose deadline has not passed.

        Returns:
            Dictionary with the matching themed issues and their total count.
        """
        journal = self._journal(journal_id)
        if journal is None:
            return self._err("404", "journal_not_found", "No journal exists with that identifier.")

        today = self._today()
        items = []
        for issue in sorted(self.config.themed_issues.values(), key=lambda i: i.issue_id):
            if issue.journal_id != journal_id:
                continue
            deadline = _parse_date(issue.submission_deadline)
            is_open = deadline is not None and today <= deadline
            if only_open and not is_open:
                continue
            issue.is_open = is_open
            payload = issue.model_dump()
            payload["is_open"] = is_open
            payload["days_remaining"] = (deadline - today).days if deadline else None
            items.append(payload)
        return {"items": items, "items_max": len(items)}

    # -- reference data ----------------------------------------------------

    def _reference_tables(self) -> Dict[str, Union[List[str], Dict[str, int]]]:
        """Collect every controlled-vocabulary table held in state, in seeded order."""
        return {
            "submission_types": list(self.config.submission_types),
            "file_designations": list(self.config.file_designations),
            "countries": list(self.config.countries),
            "locales": list(self.config.locales),
            "submission_flags": list(self.config.submission_flags),
            "decision_names": list(self.config.decision_names),
            "correspondence_kinds": list(self.config.correspondence_kinds),
            "document_status_names": list(self.config.document_status_names),
            "coi_relationship_types": list(self.config.coi_relationship_types),
            "material_types": list(self.config.material_types),
            "clearance_routes": list(self.config.clearance_routes),
            "cc_licenses": list(self.config.cc_licenses),
            "review_recommendations": list(self.config.review_recommendations),
            "revision_windows": {
                key: self.config.revision_windows[key] for key in sorted(self.config.revision_windows)
            },
        }

    @tool
    def get_reference_data(self, table: Optional[str] = None, query: Optional[str] = None, limit: int = 50) -> dict:
        """Read the controlled vocabularies the write tools validate against.

        Args:
            table: Vocabulary name such as material_types, clearance_routes or cc_licenses; when null,
                every vocabulary is returned keyed by table name.
            query: Case-insensitive substring filter applied to each value.
            limit: Maximum number of values returned per table, default 50.

        Returns:
            Dictionary with the requested table and its values, every vocabulary when no table is
            given, or a refusal envelope naming the supported tables.
        """
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return self._err("422", "invalid_limit", "limit must be a positive integer.")

        tables = self._reference_tables()
        needle = (query or "").strip().lower()

        def select(values: Union[List[str], Dict[str, int]]) -> Union[List[str], Dict[str, int]]:
            if isinstance(values, dict):
                keys = [key for key in sorted(values) if not needle or needle in str(key).lower()]
                return {key: values[key] for key in keys[:limit]}
            rows = [value for value in values if not needle or needle in str(value).lower()]
            return rows[:limit]

        if table is None:
            return {"tables": {name: select(values) for name, values in tables.items()}}
        if table not in tables:
            return self._err(
                "422",
                "unknown_table",
                "That vocabulary is not recognised; choose one of: " + ", ".join(sorted(tables)) + ".",
                tables=sorted(tables),
            )
        return {"table": table, "values": select(tables[table])}

    # -- submission lifecycle ---------------------------------------------

    @tool
    def start_submission(
        self,
        journal_id: int,
        themed_issue_id: Optional[int] = None,
        invitation_id: Optional[int] = None,
        submission_type: str = "RESEARCH_ARTICLE",
        title: str = "",
        language: str = "en_US",
    ) -> dict:
        """Create a draft manuscript dossier, optionally converting an editor invitation.

        Args:
            journal_id: Journal the submission is made to.
            themed_issue_id: Targeted themed issue, nullable.
            invitation_id: Editor invitation id from get_correspondence, nullable.
            submission_type: Article type from the journal vocabulary.
            title: Working title, 5-500 chars.
            language: Locale from the seeded locale list.

        Returns:
            Dictionary with the new submission and its instantiated compliance items.
        """
        journal = self._journal(journal_id)
        if journal is None:
            return self._err("404", "journal_not_found", "No journal exists with that identifier.")
        if submission_type not in self.config.submission_types:
            return self._err("422", "invalid_submission_type", "That article type is not offered by this journal.")
        if language not in self.config.locales:
            return self._err("422", "invalid_locale", "That locale is not supported.")
        if title and (len(title) < 5 or len(title) > 500):
            return self._err("422", "invalid_title", "The title must be between 5 and 500 characters.")

        invitation = None
        if invitation_id is not None:
            invitation = self.config.editor_invitations.get(str(invitation_id))
            if invitation is None:
                return self._err("404", "invitation_not_found", "No editor invitation exists with that identifier.")
            if invitation.journal_id != journal_id:
                return self._err("403", "invitation_not_yours", "That editor invitation belongs to another journal.")
            if invitation.status != "PENDING":
                if invitation.status == "EXPIRED" or self._invitation_expired(invitation):
                    return self._err("409", "invitation_expired", "The invitation response window has closed.")
                return self._err("409", "invitation_already_converted", "That editor invitation has already produced a submission.")
            if self._invitation_expired(invitation):
                invitation.status = "EXPIRED"
                return self._err("409", "invitation_expired", "The invitation response window has closed.")

        if themed_issue_id is None and invitation is not None:
            themed_issue_id = invitation.themed_issue_id

        themed_issue = None
        if themed_issue_id is not None:
            themed_issue = self.config.themed_issues.get(str(themed_issue_id))
            if themed_issue is None or themed_issue.journal_id != journal_id:
                return self._err("404", "themed_issue_not_found", "No themed issue exists with that identifier.")
            deadline = _parse_date(themed_issue.submission_deadline)
            if deadline is None or self._today() > deadline:
                themed_issue.is_open = False
                return self._err("422", "themed_issue_closed", "The themed issue submission deadline has passed.")

        submission = self._create_draft(journal, themed_issue, submission_type, title, language)
        if invitation is not None:
            submission.external_submission_id = invitation.stub_manuscript_number
            invitation.status = "CONVERTED_TO_SUBMISSION"
        items = self._instantiate_checklist(submission.submission_ref)
        return {
            "submission": self._submission_dump(submission),
            "compliance_items": [item.model_dump() for item in items],
        }

    @tool
    def update_submission_metadata(
        self,
        submission_ref: int,
        title: Optional[str] = None,
        abstract: Optional[str] = None,
        submission_type: Optional[str] = None,
        section_ids: Optional[List[int]] = None,
        keyword_attribute_ids: Optional[List[int]] = None,
        language: Optional[str] = None,
        funding_statement: Optional[str] = None,
        article_word_count: Optional[int] = None,
        subheading_count: Optional[int] = None,
    ) -> dict:
        """Patch the draft's metadata, validating it against the journal configuration.

        Args:
            submission_ref: Draft submission to patch.
            title: Manuscript title, 5-500 chars.
            abstract: Abstract, at most the journal abstract word limit.
            submission_type: Article type from the journal vocabulary.
            section_ids: Journal section ids from get_journal_configuration.
            keyword_attribute_ids: Attribute ids from get_journal_configuration.
            language: Locale from the seeded locale list.
            funding_statement: Research funding answer, <=2000 chars.
            article_word_count: Word count of the main document.
            subheading_count: Number of Roman-numeral subheadings, within the journal bounds.

        Returns:
            Dictionary with the updated submission and any validation warnings.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        if submission.date_submitted is not None or submission.status_detail in LOCKED_STATUS_DETAILS:
            return self._err("409", "submission_already_submitted", "Submitted dossiers can no longer be edited.")

        journal = self._journal(submission.journal_id)
        if journal is None:
            return self._err("404", "journal_not_found", "No journal exists for this submission.")

        if title is not None and (len(title) < 5 or len(title) > 500):
            return self._err("422", "invalid_title", "The title must be between 5 and 500 characters.")
        if abstract is not None:
            words = len(abstract.split())
            if words > journal.abstract_word_limit:
                return self._err(
                    "422",
                    "abstract_too_long",
                    f"The abstract exceeds the journal's {journal.abstract_word_limit}-word limit.",
                )
        if submission_type is not None and submission_type not in self.config.submission_types:
            return self._err("422", "invalid_submission_type", "That article type is not offered by this journal.")
        if section_ids is not None:
            if len(section_ids) < 1:
                return self._err("422", "invalid_section", "At least one journal section must be selected.")
            for section_id in section_ids:
                if str(section_id) not in self.config.sections:
                    return self._err("422", "invalid_section", f"Unknown section id {section_id}.")
        if keyword_attribute_ids is not None:
            for attribute_id in keyword_attribute_ids:
                if str(attribute_id) not in self.config.attributes:
                    return self._err("422", "invalid_attribute", f"Unknown attribute id {attribute_id}.")
        if language is not None and language not in self.config.locales:
            return self._err("422", "invalid_locale", "That locale is not supported.")
        if funding_statement is not None and len(funding_statement) > 2000:
            return self._err("422", "invalid_funding_statement", "The funding statement is too long.")
        if article_word_count is not None and article_word_count < 0:
            return self._err("422", "invalid_word_count", "The word count cannot be negative.")
        if subheading_count is not None:
            if subheading_count < journal.subheading_count_min or subheading_count > journal.subheading_count_max:
                return self._err(
                    "422",
                    "invalid_subheading_count",
                    f"Subheadings must number between {journal.subheading_count_min} and {journal.subheading_count_max}.",
                )

        if title is not None:
            submission.title = title
        if abstract is not None:
            submission.abstract = abstract
        if submission_type is not None:
            submission.submission_type = submission_type
        if section_ids is not None:
            submission.section_ids = list(section_ids)
        if keyword_attribute_ids is not None:
            submission.keyword_attribute_ids = list(keyword_attribute_ids)
        if language is not None:
            submission.language = language
        if funding_statement is not None:
            submission.funding_statement = funding_statement
        if article_word_count is not None:
            submission.article_word_count = article_word_count
        if subheading_count is not None:
            submission.subheading_count = subheading_count
        submission.date_last_activity = self._now()

        warnings: List[str] = []
        if submission.article_word_count > journal.word_limit_preferred_max:
            warnings.append("word_count_above_preferred")
        if 0 < submission.article_word_count < journal.word_limit_preferred_min:
            warnings.append("word_count_below_preferred")

        if submission.title and submission.abstract and submission.section_ids:
            for code in ATTESTATION_CODES:
                item = self._item_by_code(submission_ref, code)
                if item is not None and item.status != "COMPLETED":
                    self._complete_item(item)
        if submission.funding_statement:
            item = self._item_by_code(submission_ref, "RESEARCH_FUNDING")
            if item is not None and item.status != "COMPLETED":
                self._complete_item(item)

        return {"submission": self._submission_dump(submission), "validation_warnings": warnings}

    @tool
    def upload_manuscript_file(
        self,
        submission_ref: int,
        file_designation: str = "MAIN_DOCUMENT",
        file_name: str = "",
        content_base64: str = "",
        mimetype: str = "application/pdf",
        file_stage: int = 1,
    ) -> dict:
        """Attach a file to the current version, enforcing the double-blind anonymity rule.

        Args:
            submission_ref: Submission the file belongs to.
            file_designation: Designation such as MAIN_DOCUMENT, TITLE_PAGE, FIGURE, PERMISSION_LETTER.
            file_name: Author-supplied file name, <=255 chars.
            content_base64: Base64-encoded file content.
            mimetype: File MIME type.
            file_stage: 1 SUBMISSION, 2 REVIEW_REVISION, 3 COPYEDIT, 4 PRODUCTION, 5 PROOF.

        Returns:
            Dictionary containing the stored file, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        journal = self._journal(submission.journal_id)
        if journal is None:
            return self._err("404", "journal_not_found", "No journal exists for this submission.")
        if submission.status_detail in LOCKED_STATUS_DETAILS:
            return self._err("409", "submission_closed", "This submission is closed and can no longer accept files.")
        if not file_name or len(file_name) > 255:
            return self._err("422", "invalid_file_name", "A file name of at most 255 characters is required.")
        if file_designation not in self.config.file_designations:
            return self._err("422", "invalid_file_designation", "That file designation is not recognised.")
        if mimetype not in ALLOWED_MIMETYPES:
            return self._err("415", "unsupported_mimetype", "That file type is not accepted.")
        if file_stage not in (1, 2, 3, 4, 5):
            return self._err("422", "invalid_file_stage", "That file stage is not recognised.")

        payload = content_base64 or ""
        if payload.startswith("data:") and "," in payload:
            payload = payload.split(",", 1)[1]
        try:
            raw = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError):
            return self._err("422", "invalid_content", "The file content is not valid base64.")
        if len(raw) > MAX_FILE_BYTES:
            return self._err("413", "file_too_large", "The file exceeds the 50 MB upload ceiling.")

        if (
            submission.date_submitted is not None
            and file_stage == 1
            and submission.status_detail != "REVISION_IN_PROGRESS"
        ):
            return self._err("409", "submission_already_submitted", "Files can no longer be added to the submission stage.")

        if journal.review_model == "DOUBLE_BLIND" and file_designation == "MAIN_DOCUMENT":
            text = _decode_text(raw)
            if text is not None:
                tokens = self._identifying_tokens(submission_ref)
                hit = next((token for token in tokens if _contains_token(text, token)), None)
                if hit is not None:
                    return self._err(
                        "422",
                        "identifying_information_present",
                        "The main document contains author names or affiliations; move identifying information to a Title Page file.",
                    )

        version = self._target_version(submission_ref)
        if version is None:
            return self._err("404", "not_found", "No manuscript version exists for that submission.")

        file_id = self._nid("file_id")
        extension = ""
        if "." in file_name:
            extension = "." + file_name.rsplit(".", 1)[1]
        stored = ManuscriptFile(
            file_id=file_id,
            document_id=version.document_id,
            file_designation=file_designation,
            customer_file_name=file_name,
            system_file_name=f"{version.document_id}_File{len(self._files_of(submission_ref)):06d}_{file_id}{extension}",
            file_stage=file_stage,
            mimetype=mimetype,
            file_size_bytes=len(raw),
            doc_link=(
                f"https://s1m-files.example.edu/docfiles/{version.document_id}/{file_id}"
                f"?X-Amz-Signature={hashlib.sha256(f'{version.document_id}:{file_id}'.encode()).hexdigest()[:32]}"
            ),
            viewable=True,
            uploader_person_id=self.config.author_account.person_id,
            uploaded_date=self._now(),
        )
        self.config.manuscript_files[str(file_id)] = stored
        submission.date_last_activity = self._now()
        return {"file": stored.model_dump()}

    def _identifying_tokens(self, submission_ref: int) -> List[str]:
        tokens: List[str] = []
        contributors = self._contributors_of(submission_ref)
        source = contributors if contributors else []
        for contributor in source:
            candidates = [
                contributor.given_name,
                contributor.family_name,
                f"{contributor.given_name} {contributor.family_name}".strip(),
                contributor.affiliation,
                contributor.email,
            ]
            tokens.extend([candidate for candidate in candidates if candidate and len(candidate.strip()) >= 3])
        if not source:
            account = self.config.author_account
            candidates = [
                account.given_name,
                account.family_name,
                f"{account.given_name} {account.family_name}".strip(),
                account.institution,
                account.primary_email,
            ]
            tokens.extend([candidate for candidate in candidates if candidate and len(candidate.strip()) >= 3])
        seen: List[str] = []
        for token in tokens:
            if token not in seen:
                seen.append(token)
        return seen

    @tool
    def list_manuscript_files(
        self,
        submission_ref: int,
        file_stages: Optional[List[int]] = None,
        document_id: Optional[int] = None,
    ) -> dict:
        """List the files attached to a submission that the author may see.

        Args:
            submission_ref: Submission whose files are listed.
            file_stages: Optional stage filter.
            document_id: Optional manuscript version filter.

        Returns:
            Dictionary with the file rows and their total count.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("403", "not_assigned", "This submission is not assigned to the requesting author.")
        rows = self._files_of(submission_ref)
        rows = [row for row in rows if row.file_stage in AUTHOR_PERMITTED_STAGES]
        if file_stages is not None:
            rows = [row for row in rows if row.file_stage in file_stages]
        if document_id is not None:
            rows = [row for row in rows if row.document_id == document_id]
        rows.sort(key=lambda row: row.file_id)
        items = [
            {
                "file_id": row.file_id,
                "document_id": row.document_id,
                "file_designation": row.file_designation,
                "customer_file_name": row.customer_file_name,
                "file_stage": row.file_stage,
                "mimetype": row.mimetype,
                "file_size_bytes": row.file_size_bytes,
                "viewable": row.viewable,
            }
            for row in rows
        ]
        return {"items": items, "items_max": len(items)}

    @tool
    def delete_manuscript_file(self, submission_ref: int, file_id: int, file_stage: int) -> dict:
        """Delete a wrongly uploaded or superseded file.

        Args:
            submission_ref: Submission owning the file.
            file_id: File to delete, from list_manuscript_files.
            file_stage: Stage the file is stored in.

        Returns:
            Dictionary confirming the deletion, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        stored = self.config.manuscript_files.get(str(file_id))
        if stored is None or stored.document_id not in set(self._document_ids(submission_ref)):
            return self._err("404", "file_not_found", "No such file exists on this submission.")
        if stored.file_stage != file_stage:
            return self._err("404", "file_not_found", "No such file exists in that stage.")
        if stored.file_designation == "MAIN_DOCUMENT":
            version = self.config.manuscript_versions.get(str(self._version_id_for_document(stored.document_id)))
            if version is not None and not version.in_draft_flag:
                return self._err(
                    "409",
                    "cannot_delete_submitted_main_document",
                    "The main document of a submitted version cannot be deleted.",
                )
        del self.config.manuscript_files[str(file_id)]
        submission.date_last_activity = self._now()
        return {"deleted": True, "file_id": file_id}

    def _version_id_for_document(self, document_id: int) -> int:
        for version in self.config.manuscript_versions.values():
            if version.document_id == document_id:
                return version.version_id
        return 0

    @tool
    def set_contributors(self, submission_ref: int, contributors: List[dict]) -> dict:
        """Replace the ordered contributor list and register approvals and disclosure slots.

        Args:
            submission_ref: Submission whose contributor list is replaced.
            contributors: Ordered items with seq, given_name, family_name, email, affiliation, department,
                country, orcid, contribution_role, is_corresponding, include_in_browse, has_approved_version.

        Returns:
            Dictionary with the resulting contributors, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        if submission.date_submitted is not None or submission.status_detail in LOCKED_STATUS_DETAILS:
            return self._err("409", "submission_already_submitted", "Submitted dossiers can no longer be edited.")
        if not isinstance(contributors, list):
            return self._err("422", "invalid_contributor", "Contributors must be supplied as a list of objects.")

        version = self._target_version(submission_ref)
        if version is None:
            return self._err("404", "not_found", "No manuscript version exists for that submission.")

        prepared: List[dict] = []
        seq_seen: List[int] = []
        corresponding = 0
        for raw in contributors:
            if not isinstance(raw, dict):
                return self._err("422", "invalid_contributor", "Each contributor must be an object.")
            seq = raw.get("seq", 1)
            if not isinstance(seq, int) or seq < 1:
                return self._err("422", "invalid_contributor", "Contributor seq must be a positive integer.")
            if seq in seq_seen:
                return self._err("422", "duplicate_sequence", "Contributor sequence numbers must be unique.")
            seq_seen.append(seq)
            given = str(raw.get("given_name") or "")
            family = str(raw.get("family_name") or "")
            email = str(raw.get("email") or "")
            if not given or not family or not email:
                return self._err("422", "invalid_contributor", "Each contributor needs given name, family name and email.")
            country = str(raw.get("country") or "")
            if country not in self.config.countries:
                return self._err("422", "invalid_country", "Each contributor needs a known ISO alpha-2 country code.")
            orcid = raw.get("orcid") or None
            if orcid is not None and not _orcid_valid(str(orcid)):
                return self._err("422", "invalid_orcid_format", "A contributor ORCID iD failed validation.")
            role = str(raw.get("contribution_role") or "AUTHOR")
            if role not in CONTRIBUTION_ROLES:
                return self._err("422", "invalid_contribution_role", "That contribution role is not recognised.")
            is_corresponding = bool(raw.get("is_corresponding", False))
            if is_corresponding:
                corresponding += 1
            prepared.append(
                {
                    "seq": seq,
                    "given_name": given,
                    "family_name": family,
                    "email": email,
                    "affiliation": str(raw.get("affiliation") or ""),
                    "department": str(raw.get("department") or ""),
                    "country": country,
                    "orcid": str(orcid) if orcid else None,
                    "contribution_role": role,
                    "is_corresponding": is_corresponding,
                    "include_in_browse": bool(raw.get("include_in_browse", True)),
                    "has_approved_version": bool(raw.get("has_approved_version", False)),
                }
            )

        if corresponding != 1:
            return self._err("422", "multiple_corresponding_authors", "Exactly one contributor must be marked corresponding.")

        previous = {c.email: c for c in self._contributors_of(submission_ref) if c.document_id == version.document_id}
        for existing in [c for c in self._contributors_of(submission_ref) if c.document_id == version.document_id]:
            del self.config.contributors[str(existing.contributor_id)]

        created: List[Contributor] = []
        for entry in prepared:
            reuse = previous.get(entry["email"])
            contributor_id = reuse.contributor_id if reuse is not None else self._nid("contributor_id")
            disclosure_id = reuse.disclosure_id if reuse is not None else None
            if disclosure_id is None:
                disclosure_id = self._nid("disclosure_id")
                self.config.disclosures[str(disclosure_id)] = CompetingInterestDisclosure(
                    disclosure_id=disclosure_id,
                    submission_ref=submission_ref,
                    contributor_id=contributor_id,
                    document_id=version.document_id,
                    is_complete=False,
                )
            contributor = Contributor(
                contributor_id=contributor_id,
                document_id=version.document_id,
                disclosure_id=disclosure_id,
                **entry,
            )
            self.config.contributors[str(contributor_id)] = contributor
            created.append(contributor)

        submission.date_last_activity = self._now()
        self._sync_coauthor_item(submission_ref)
        created.sort(key=lambda c: c.seq)
        return {"contributors": [c.model_dump() for c in created]}

    @tool
    def record_competing_interests(
        self,
        submission_ref: int,
        contributor_id: int,
        overall_declaration: str = "NOTHING_TO_DISCLOSE",
        support_for_work: dict = {"has_relationship": False},
        area_interest_relationships: List[dict] = [],
        intellectual_property: dict = {"patents": "NONE", "royalties": False},
        editor_board_relationships: List[dict] = [],
    ) -> dict:
        """Record one contributor's ICMJE competing-interest declaration.

        Args:
            submission_ref: Submission the disclosure belongs to.
            contributor_id: Contributor the form covers, from set_contributors.
            overall_declaration: NOTHING_TO_DISCLOSE or DISCLOSURES_PROVIDED.
            support_for_work: Domain 1 {has_relationship, entity_name, nature}.
            area_interest_relationships: Domain 2 items {entity_name, relationship_type, nature, since_year}.
            intellectual_property: Domain 3 {patents, royalties, note}.
            editor_board_relationships: Domain 4 items {journal_name, role, person_name}.

        Returns:
            Dictionary with the disclosure and the affected compliance items, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        contributor = self.config.contributors.get(str(contributor_id))
        if contributor is None or contributor.document_id not in set(self._document_ids(submission_ref)):
            return self._err("404", "contributor_not_found", "No such contributor exists on this submission.")
        if overall_declaration not in ("NOTHING_TO_DISCLOSE", "DISCLOSURES_PROVIDED"):
            return self._err("422", "declaration_inconsistent", "The overall declaration must be NOTHING_TO_DISCLOSE or DISCLOSURES_PROVIDED.")

        if not isinstance(support_for_work, dict):
            return self._err("422", "invalid_disclosure", "support_for_work must be an object.")
        if not isinstance(intellectual_property, dict):
            return self._err("422", "invalid_disclosure", "intellectual_property must be an object.")
        if not isinstance(area_interest_relationships, list):
            return self._err("422", "invalid_disclosure", "area_interest_relationships must be a list.")
        if not isinstance(editor_board_relationships, list):
            return self._err("422", "invalid_disclosure", "editor_board_relationships must be a list.")

        patents = str(intellectual_property.get("patents") or "NONE").upper()
        if patents not in ("PLANNED", "PENDING", "ISSUED", "NONE"):
            return self._err("422", "invalid_disclosure", "Patents must be PLANNED, PENDING, ISSUED or NONE.")
        royalties = bool(intellectual_property.get("royalties", False))
        has_support = bool(support_for_work.get("has_relationship", False))
        for row in area_interest_relationships:
            if not isinstance(row, dict):
                return self._err("422", "invalid_disclosure", "Each area-interest relationship must be an object.")
        for row in editor_board_relationships:
            if not isinstance(row, dict):
                return self._err("422", "invalid_disclosure", "Each editor/board relationship must be an object.")

        details_present = (
            has_support
            or bool(area_interest_relationships)
            or bool(editor_board_relationships)
            or patents != "NONE"
            or royalties
        )
        if overall_declaration == "NOTHING_TO_DISCLOSE" and details_present:
            return self._err(
                "422",
                "declaration_inconsistent",
                "Disclosure details were supplied but the overall declaration is NOTHING_TO_DISCLOSE.",
            )
        if overall_declaration == "DISCLOSURES_PROVIDED" and not details_present:
            return self._err(
                "422",
                "declaration_inconsistent",
                "DISCLOSURES_PROVIDED requires at least one declared relationship.",
            )

        version = self._target_version(submission_ref)
        document_id = version.document_id if version is not None else contributor.document_id
        disclosure_id = contributor.disclosure_id
        existing = self.config.disclosures.get(str(disclosure_id)) if disclosure_id is not None else None
        if existing is None:
            disclosure_id = self._nid("disclosure_id")
            existing = CompetingInterestDisclosure(
                disclosure_id=disclosure_id,
                submission_ref=submission_ref,
                contributor_id=contributor_id,
                document_id=document_id,
            )
            self.config.disclosures[str(disclosure_id)] = existing
            contributor.disclosure_id = disclosure_id

        existing.submission_ref = submission_ref
        existing.contributor_id = contributor_id
        existing.document_id = document_id
        existing.form_type = "ICMJE_DISCLOSURE_OF_INTEREST"
        existing.overall_declaration = overall_declaration
        existing.support_for_work = SupportForWork(
            has_relationship=has_support,
            entity_name=(str(support_for_work.get("entity_name")) if support_for_work.get("entity_name") else None),
            nature=(str(support_for_work.get("nature")) if support_for_work.get("nature") else None),
        )
        existing.area_interest_relationships = [
            AreaInterestRelationship(
                entity_name=str(row.get("entity_name") or ""),
                relationship_type=str(row.get("relationship_type") or "Nothing to disclose"),
                nature=str(row.get("nature") or ""),
                since_year=_as_year(row.get("since_year")),
            )
            for row in area_interest_relationships
        ]
        existing.intellectual_property = IntellectualProperty(
            patents=patents,
            royalties=royalties,
            note=str(intellectual_property.get("note") or ""),
        )
        existing.editor_board_relationships = [
            EditorBoardRelationship(
                journal_name=str(row.get("journal_name") or ""),
                role=str(row.get("role") or ""),
                person_name=str(row.get("person_name") or ""),
            )
            for row in editor_board_relationships
        ]
        existing.completed_date = self._today().isoformat()
        existing.is_complete = True

        submission.competing_interest_statement = (
            "Nothing to disclose" if overall_declaration == "NOTHING_TO_DISCLOSE" else "Disclosures provided"
        )
        submission.date_last_activity = self._now()
        touched = self._sync_coi_items(submission_ref)
        return {
            "disclosure": existing.model_dump(),
            "compliance_items": [item.model_dump() for item in touched],
        }

    @tool
    def record_permission(
        self,
        submission_ref: int,
        material_label: str,
        material_type: str,
        source_publication: str,
        copyright_holder: str,
        clearance_route: str = "RIGHTSLINK_CCC",
        cc_license: Optional[str] = None,
        order_reference: Optional[str] = None,
        status: str = "REQUESTED",
        date_requested: str = "today",
        date_granted: Optional[str] = None,
        evidence_file_id: Optional[int] = None,
        required_by: str = "WITH_REVISION",
    ) -> dict:
        """Create or update a third-party copyright clearance record.

        Args:
            submission_ref: Submission the clearance belongs to.
            material_label: Label of the material, <=100 chars.
            material_type: Third-party material type from the seeded list.
            source_publication: Source journal or book, <=500 chars.
            copyright_holder: Rights holder, <=500 chars.
            clearance_route: Clearance route such as RIGHTSLINK_CCC or CREATIVE_COMMONS.
            cc_license: Licence, required when the route is CREATIVE_COMMONS.
            order_reference: RightsLink/PLSclear order id.
            status: NOT_REQUIRED, REQUESTED, GRANTED, DENIED or EXPIRED.
            date_requested: Request date in ISO form, or the literal 'today'.
            date_granted: Grant date, nullable.
            evidence_file_id: Permission-letter file id from list_manuscript_files.
            required_by: AT_PRODUCTION or WITH_REVISION.

        Returns:
            Dictionary with the permission and any blocking reasons, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        if not material_label or len(material_label) > 100:
            return self._err("422", "invalid_material_label", "A material label of at most 100 characters is required.")
        if material_type not in self.config.material_types:
            return self._err("422", "invalid_material_type", "That material type is not recognised.")
        if not source_publication or len(source_publication) > 500:
            return self._err("422", "invalid_source_publication", "A source publication is required.")
        if not copyright_holder or len(copyright_holder) > 500:
            return self._err("422", "invalid_copyright_holder", "A copyright holder is required.")
        if clearance_route not in self.config.clearance_routes:
            return self._err("422", "invalid_clearance_route", "That clearance route is not recognised.")
        if status not in PERMISSION_STATUSES:
            return self._err("422", "invalid_status", "That permission status is not recognised.")
        if required_by not in ("AT_PRODUCTION", "WITH_REVISION"):
            return self._err("422", "invalid_required_by", "required_by must be AT_PRODUCTION or WITH_REVISION.")
        if cc_license is not None and cc_license not in self.config.cc_licenses:
            return self._err("422", "invalid_cc_license", "That Creative Commons licence is not recognised.")
        if clearance_route == "CREATIVE_COMMONS" and not cc_license:
            return self._err("422", "license_required_for_cc_route", "A Creative Commons route requires a licence.")
        if status == "GRANTED" and not (order_reference or evidence_file_id):
            return self._err(
                "422",
                "evidence_required_for_granted",
                "A granted permission needs an order reference or an uploaded permission letter.",
            )
        if evidence_file_id is not None:
            stored = self.config.manuscript_files.get(str(evidence_file_id))
            if stored is None or stored.document_id not in set(self._document_ids(submission_ref)):
                return self._err("422", "invalid_evidence_file", "That permission-letter file is not on this submission.")

        requested = self._today().isoformat() if (not date_requested or date_requested == "today") else date_requested
        requested_date = _parse_date(requested)
        if requested_date is None:
            return self._err("422", "invalid_date", "date_requested must be an ISO 8601 date or 'today'.")
        granted_date = None
        if date_granted:
            granted_date = _parse_date(date_granted)
            if granted_date is None:
                return self._err("422", "invalid_date", "date_granted must be an ISO 8601 date.")
        if status == "GRANTED" and granted_date is None:
            granted_date = self._today()

        existing = None
        for record in sorted(self.config.permissions.values(), key=lambda row: row.permission_id):
            if record.submission_ref == submission_ref and record.material_label == material_label:
                existing = record
                break
        if existing is None:
            permission_id = self._nid("permission_id")
            existing = PermissionRecord(
                permission_id=permission_id,
                submission_ref=submission_ref,
                material_label=material_label,
            )
            self.config.permissions[str(permission_id)] = existing

        existing.material_label = material_label
        existing.material_type = material_type
        existing.source_publication = source_publication
        existing.copyright_holder = copyright_holder
        existing.clearance_route = clearance_route
        existing.cc_license = cc_license
        existing.order_reference = order_reference
        existing.status = status
        existing.date_requested = requested_date.isoformat()
        existing.date_granted = granted_date.isoformat() if granted_date else None
        existing.evidence_file_id = evidence_file_id
        existing.required_by = required_by
        submission.date_last_activity = self._now()
        return {"permission": existing.model_dump(), "blockers": self._permission_blockers(submission_ref)}

    @tool
    def get_compliance_checklist(self, submission_ref: int, round: int = 0) -> dict:
        """Show the checklist for a submission with computed overdue state.

        Args:
            submission_ref: Submission whose checklist is read.
            round: Checklist round; 0 for pre-submission items.

        Returns:
            Dictionary with the checklist items and the blocker summary, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "submission_not_found", "No submission exists with that reference.")
        now = _parse_dt(self._now())
        items = []
        all_resolved = True
        for item in sorted(self.config.compliance_items.values(), key=lambda i: i.item_id):
            if item.submission_ref != submission_ref or item.round != round:
                continue
            status = self._display_status(item, now)
            if status != item.status and status == "OVERDUE":
                item.status = "OVERDUE"
            items.append(
                {
                    "item_id": item.item_id,
                    "question_code": item.question_code,
                    "question_text": item.question_text,
                    "status": item.status,
                    "date_due": item.date_due,
                    "date_completed": item.date_completed,
                    "blocks_submission": item.blocks_submission,
                }
            )
            if item.blocks_submission and item.status not in ("COMPLETED", "WAIVED"):
                all_resolved = False
        return {"items": items, "all_blockers_resolved": all_resolved}

    @tool
    def submit_for_peer_review(self, submission_ref: int) -> dict:
        """Freeze the draft, assign its manuscript number and open round 1.

        Args:
            submission_ref: Draft submission to submit.

        Returns:
            Dictionary with the frozen submission and the receipt message, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        if submission.date_submitted is not None or submission.status_detail != "DRAFT":
            return self._err("409", "already_submitted", "This manuscript has already been submitted.")

        journal = self._journal(submission.journal_id)
        if journal is None:
            return self._err("404", "journal_not_found", "No journal exists for this submission.")

        now = _parse_dt(self._now())
        blockers = [
            {
                "item_id": item.item_id,
                "question_code": item.question_code,
                "status": status,
                "date_due": item.date_due,
            }
            for item, status in self._outstanding_blockers(submission_ref)
        ]
        if blockers:
            return self._err(
                "422",
                "checklist_incomplete",
                "The submission cannot be sent for peer review while required forms are outstanding.",
                blockers=blockers,
            )

        files = self._files_of(submission_ref)
        version = self._current_version(submission_ref)
        if version is None:
            return self._err("404", "not_found", "No manuscript version exists for that submission.")
        designations = {row.file_designation for row in files if row.document_id == version.document_id}
        if "MAIN_DOCUMENT" not in designations:
            return self._err("422", "missing_main_document", "A Main Document file must be attached before submission.")
        if journal.review_model == "DOUBLE_BLIND" and "TITLE_PAGE" not in designations:
            return self._err(
                "422",
                "missing_title_page",
                "A separate Title Page file is required under double-blind review.",
            )
        if not submission.abstract.strip():
            return self._err("422", "abstract_required", "An abstract is required before submission.")
        if len(submission.abstract.split()) > journal.abstract_word_limit:
            return self._err("422", "abstract_too_long", "The abstract exceeds the journal's word limit.")
        if submission.article_word_count > journal.word_limit_hard:
            return self._err("422", "word_limit_exceeded", "The manuscript exceeds the journal's hard word limit.")

        contributors = self._contributors_of(submission_ref)
        if not contributors:
            return self._err("422", "disclosure_incomplete", "At least one contributor is required before submission.")
        for contributor in contributors:
            if not contributor.has_approved_version:
                return self._err(
                    "422",
                    "disclosure_incomplete",
                    "Every contributor must have approved the submitted version.",
                )
            disclosure = self.config.disclosures.get(str(contributor.disclosure_id))
            if disclosure is None or not disclosure.is_complete:
                return self._err(
                    "422",
                    "disclosure_incomplete",
                    "Every contributor must have a complete competing-interest disclosure.",
                )

        if submission.themed_issue_id is not None:
            issue = self.config.themed_issues.get(str(submission.themed_issue_id))
            if issue is None:
                return self._err("404", "themed_issue_not_found", "The targeted themed issue no longer exists.")
            deadline = _parse_date(issue.submission_deadline)
            if deadline is None or self._today() > deadline:
                issue.is_open = False
                return self._err("422", "themed_issue_closed", "The themed issue submission deadline has passed.")
            issue.is_open = True

        year = self._today().year % 100
        sequence = self._nid("manuscript_seq")
        submission.manuscript_number = f"{journal.manuscript_prefix}-{year:02d}-{sequence:04d}"
        submission.status_detail = "SUBMITTED"
        submission.document_status_id = 3
        submission.document_status_name = "Submitted"
        submission.in_draft_flag = False
        submission.submission_progress = 0
        submission.stage_id = 2
        submission.current_round = 1
        submission.date_submitted = self._now()
        submission.date_last_activity = self._now()

        version.in_draft_flag = False
        version.date_submitted = self._now()
        version.document_status_name = "Submitted"
        version.submission_number_original = submission.manuscript_number
        version.submission_number_latest = submission.manuscript_number

        round_id = self._nid("review_round_id")
        review_round = ReviewRound(
            review_round_id=round_id,
            submission_ref=submission_ref,
            round=1,
            stage_id=2,
            status="AWAITING_REVIEWERS",
            date_opened=self._today().isoformat(),
        )
        self.config.review_rounds[str(round_id)] = review_round

        receipt = self._make_message(
            kind="SUBMISSION_RECEIPT",
            subject=f"{journal.manuscript_prefix}: {submission.manuscript_number}",
            body=(
                f"Dear {self.config.author_account.given_name} {self.config.author_account.family_name},\n\n"
                f"Your manuscript '{submission.title}' has been received for consideration as "
                f"{submission.manuscript_number}. You may track its progress in your author centre.\n\n"
                f"{journal.name}"
            ),
            submission_ref=submission_ref,
            from_address=self._journal_admin(journal),
            document_id=version.document_id,
            related_round=1,
        )
        return {"submission": self._submission_dump(submission), "receipt_message": receipt.model_dump()}

    @tool
    def withdraw_submission(self, submission_ref: int, reason: str) -> dict:
        """Withdraw a manuscript before a decision is rendered.

        Args:
            submission_ref: Submission to withdraw.
            reason: Reason for withdrawal, recorded with the confirmation.

        Returns:
            Dictionary with the withdrawn submission, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        if not reason or not reason.strip():
            return self._err("422", "reason_required", "A withdrawal reason is required.")
        if submission.status_detail in ("ACCEPTED", "PRODUCTION", "PUBLISHED"):
            return self._err(
                "409",
                "withdrawal_not_permitted_after_acceptance",
                "Post-acceptance withdrawal is a matter for the journal's ethics policy.",
            )
        if submission.status_detail not in WITHDRAWABLE_STATES:
            return self._err("409", "already_decided", "A decision has already been rendered on this manuscript.")

        journal = self._journal(submission.journal_id)
        submission.status_detail = "WITHDRAWN"
        submission.status = 4
        submission.document_status_name = "Withdrawn"
        submission.in_draft_flag = False
        submission.revision_deadline = None
        submission.date_last_activity = self._now()

        for review_round in self._rounds_of(submission_ref):
            if review_round.status not in ("COMPLETE", "CANCELLED"):
                review_round.status = "CANCELLED"
                review_round.date_closed = self._today().isoformat()

        version = self._open_version(submission_ref)
        if version is not None:
            version.in_draft_flag = False

        self._make_message(
            kind="WITHDRAWAL_CONFIRMATION",
            subject=f"{journal.manuscript_prefix if journal else 'CH'}: {submission.manuscript_number or 'draft'}",
            body=f"Your withdrawal request has been recorded.\n\nReason given: {reason}",
            submission_ref=submission_ref,
            from_address=self._journal_admin(journal) if journal else "admin@example.edu",
        )
        return {"submission": self._submission_dump(submission)}

    # -- tracking & dated inventory ---------------------------------------

    @tool
    def list_my_submissions(
        self,
        status_detail: Optional[List[str]] = None,
        themed_issue_id: Optional[int] = None,
        is_incomplete: Optional[bool] = None,
        is_overdue: Optional[bool] = None,
        search_phrase: Optional[str] = None,
        order_by: str = "date_submitted",
        order_direction: str = "DESC",
        count: int = 20,
        offset: int = 0,
    ) -> dict:
        """List this author's submissions with filtering, sorting and pagination.

        Args:
            status_detail: Workflow states to include.
            themed_issue_id: Restrict to a themed issue.
            is_incomplete: Restrict to incomplete drafts (submission_progress > 0).
            is_overdue: Restrict to submissions with a missed reviewer deadline.
            search_phrase: Free-text search over titles and manuscript numbers.
            order_by: date_submitted, date_last_activity, last_modified or title.
            order_direction: ASC or DESC.
            count: Page size, default 20, maximum 100.
            offset: Page offset.

        Returns:
            Dictionary with the submission rows and the total match count.
        """
        page_size = max(1, min(int(count), 100))
        start = max(0, int(offset))

        rows = list(self.config.submissions.values())
        if status_detail is not None:
            rows = [row for row in rows if row.status_detail in status_detail]
        if themed_issue_id is not None:
            rows = [row for row in rows if row.themed_issue_id == themed_issue_id]
        if is_incomplete is not None:
            rows = [row for row in rows if (row.submission_progress > 0) == bool(is_incomplete)]
        if is_overdue is not None:
            rows = [row for row in rows if self._is_overdue(row.submission_ref) == bool(is_overdue)]
        if search_phrase:
            needle = search_phrase.lower()
            rows = [
                row
                for row in rows
                if needle in (row.title or "").lower() or needle in (row.manuscript_number or "").lower()
            ]

        def sort_key(row: Submission):
            if order_by == "title":
                return (row.title or "").lower()
            if order_by == "date_last_activity" or order_by == "last_modified":
                return row.date_last_activity or ""
            return row.date_submitted or ""

        reverse = order_direction.upper() != "ASC"
        rows.sort(key=sort_key, reverse=reverse)
        total = len(rows)
        page = rows[start : start + page_size]

        items = [self._ojs_row(row) for row in page]
        return {"items": items, "itemsMax": total}

    def _is_overdue(self, submission_ref: int) -> bool:
        for review_round in self._rounds_of(submission_ref):
            for assignment in review_round.review_assignments:
                if assignment.status == "OVERDUE":
                    return True
        return False

    def _ojs_row(self, submission: Submission) -> dict:
        journal = self._journal(submission.journal_id)
        contributors = self._contributors_of(submission.submission_ref)
        keyword_names = []
        for attribute_id in submission.keyword_attribute_ids:
            attribute = self.config.attributes.get(str(attribute_id))
            if attribute is not None:
                keyword_names.append(attribute.attribute_name)
        authors = []
        for contributor in contributors:
            authors.append(
                {
                    "affiliation": {submission.language: contributor.affiliation},
                    "country": contributor.country,
                    "email": contributor.email,
                    "familyName": {submission.language: contributor.family_name},
                    "givenName": {submission.language: contributor.given_name},
                    "id": contributor.contributor_id,
                    "includeInBrowse": contributor.include_in_browse,
                    "orcid": contributor.orcid,
                    "preferredPublicName": {submission.language: None},
                    "publicationId": submission.submission_ref,
                    "seq": contributor.seq,
                    "submissionLocale": submission.language,
                    "url": "",
                    "userGroupId": 14,
                }
            )
        base = "https://journal.example.edu"
        return {
            "id": submission.submission_ref,
            "contextId": submission.journal_id,
            "currentPublicationId": 0,
            "dateLastActivity": submission.date_last_activity,
            "dateSubmitted": submission.date_submitted or "",
            "lastModified": submission.date_last_activity,
            "locale": submission.language,
            "publications": [
                {
                    "abstract": {submission.language: submission.abstract},
                    "authors": authors,
                    "keywords": keyword_names,
                    "sectionId": submission.section_ids[0] if submission.section_ids else 0,
                    "status": submission.status,
                    "submissionId": submission.submission_ref,
                    "title": {submission.language: submission.title},
                    "version": 1,
                }
            ],
            "stageId": submission.stage_id,
            "status": submission.status,
            "statusLabel": submission.document_status_name,
            "submissionProgress": submission.submission_progress,
            "urlAuthorWorkflow": f"{base}/submission/{submission.submission_ref}",
            "urlEditorialWorkflow": f"{base}/workflow/{submission.submission_ref}",
            "urlPublished": f"{base}/article/{submission.submission_ref}",
            "urlWorkflow": f"{base}/workflow/{submission.submission_ref}",
            "title": submission.title,
            "manuscriptNumber": submission.manuscript_number,
            "statusDetail": submission.status_detail,
            "journalShortName": journal.site_short_name if journal else "",
        }

    @tool
    def get_submission(self, submission_ref: int) -> dict:
        """Read the full dossier for one submission.

        Args:
            submission_ref: Submission to read.

        Returns:
            Dictionary with the submission, contributors, current version, round and compliance summaries.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        version = self._current_version(submission_ref)
        review_round = self._active_round(submission_ref)
        outstanding = self._outstanding_blockers(submission_ref)
        round_summary = None
        if review_round is not None:
            round_summary = {
                "review_round_id": review_round.review_round_id,
                "round": review_round.round,
                "status": review_round.status,
                "date_opened": review_round.date_opened,
                "assignments_count": len(review_round.review_assignments),
            }
        payload = self._submission_dump(submission)
        payload["has_review_round"] = review_round is not None
        return {
            "submission": payload,
            "contributors": [c.model_dump() for c in self._contributors_of(submission_ref)],
            "current_version": version.model_dump() if version is not None else None,
            "review_round_summary": round_summary,
            "compliance_summary": {
                "all_blockers_resolved": not outstanding,
                "outstanding_items": len(outstanding),
            },
        }

    @tool
    def list_submission_versions(self, submission_ref: int) -> dict:
        """Return the manuscript version chain ordered by revision number.

        Args:
            submission_ref: Submission whose versions are listed.

        Returns:
            Dictionary with the version rows and their total count, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        items = []
        for version in self._versions_of(submission_ref):
            items.append(
                {
                    "version_id": version.version_id,
                    "document_id": version.document_id,
                    "revision_number": version.revision_number,
                    "revision_suffix": version.revision_suffix,
                    "manuscript_number": submission.manuscript_number,
                    "display_id": f"{submission.manuscript_number or ''}{version.revision_suffix}",
                    "added_date": version.added_date,
                    "date_submitted": version.date_submitted,
                    "in_draft_flag": version.in_draft_flag,
                    "is_current": version.is_current,
                    "decision_name": version.decision_name,
                    "document_status_name": version.document_status_name,
                }
            )
        return {"status": "SUCCESS", "items": items, "items_max": len(items)}

    @tool
    def get_review_status(self, submission_ref: int) -> dict:
        """Return the active review round with anonymised assignments and due dates.

        Args:
            submission_ref: Submission whose active round is read.

        Returns:
            Dictionary with the review round and the days until the round is due, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        review_round = self._active_round(submission_ref)
        if review_round is None:
            return self._err("404", "no_review_round", "This submission has no open review round.")

        today = self._today()
        assignments = []
        days_values: List[int] = []
        for assignment in review_round.review_assignments:
            due = _parse_date(assignment.date_due)
            days = (due - today).days if due else None
            if days is not None:
                days_values.append(days)
            assignments.append(
                {
                    "assignment_id": assignment.assignment_id,
                    "reviewer_label": assignment.reviewer_label,
                    "status": assignment.status,
                    "date_response_due": assignment.date_response_due,
                    "date_due": assignment.date_due,
                    "date_completed": assignment.date_completed,
                    "recommendation": assignment.recommendation,
                    "days_until_due": days,
                }
            )
        payload = review_round.model_dump()
        payload["review_assignments"] = assignments
        payload["files_count"] = len([row for row in self._files_of(submission_ref) if row.file_stage == 2])
        return {
            "review_round": payload,
            "days_until_round_due": max(days_values) if days_values else None,
        }

    @tool
    def get_dated_inventory(self, submission_ref: Optional[int] = None, horizon_days: int = 180) -> dict:
        """Union every dated obligation into one sorted calendar.

        Args:
            submission_ref: Submission to inventory; null returns author-level obligations.
            horizon_days: How far ahead to include entries.

        Returns:
            Dictionary with the sorted dated entries and the next deadline.
        """
        today = self._today()
        entries: List[dict] = []

        def add(kind: str, label: str, date_value: Optional[str], blocks: bool, **extra: object) -> None:
            parsed = _parse_date(date_value)
            if parsed is None:
                return
            remaining = (parsed - today).days
            if remaining > horizon_days:
                return
            entry = {
                "kind": kind,
                "label": label,
                "date": parsed.isoformat(),
                "days_remaining": remaining,
                "is_overdue": remaining < 0,
                "blocks": blocks,
            }
            entry.update(extra)
            entries.append(entry)

        if submission_ref is None:
            for invitation in sorted(self.config.editor_invitations.values(), key=lambda i: i.invitation_id):
                if invitation.status != "PENDING":
                    continue
                add(
                    "INVITATION_RESPONSE_DUE",
                    f"Editor invitation {invitation.invitation_id}: {invitation.invited_title}",
                    invitation.response_due_date,
                    True,
                    invitation_id=invitation.invitation_id,
                )
        else:
            submission = self._submission(submission_ref)
            if submission is not None:
                if submission.themed_issue_id is not None:
                    issue = self.config.themed_issues.get(str(submission.themed_issue_id))
                    if issue is not None:
                        add(
                            "THEMED_ISSUE_SUBMISSION_DEADLINE",
                            issue.title,
                            issue.submission_deadline,
                            True,
                            themed_issue_id=issue.issue_id,
                        )
                for item, status in self._outstanding_blockers(submission_ref):
                    add(
                        "COMPLIANCE_ITEM_DUE",
                        f"{item.question_text[:60]} ({item.question_code})",
                        item.date_due,
                        True,
                        item_id=item.item_id,
                    )
                review_round = self._active_round(submission_ref)
                if review_round is not None:
                    for assignment in review_round.review_assignments:
                        if assignment.status in ("COMPLETED", "DECLINED"):
                            continue
                        add(
                            "REVIEW_ASSIGNMENT_DUE",
                            f"{assignment.reviewer_label} report (round {review_round.round})",
                            assignment.date_due,
                            False,
                            review_round_id=review_round.review_round_id,
                            assignment_id=assignment.assignment_id,
                        )
                if submission.revision_deadline:
                    add(
                        "REVISION_WINDOW_CLOSE",
                        f"{submission.manuscript_number or 'draft'} revision",
                        submission.revision_deadline,
                        True,
                    )

        entries.sort(key=lambda entry: (entry["date"], entry["kind"], entry["label"]))
        next_deadline = None
        if entries:
            head = entries[0]
            next_deadline = {
                "kind": head["kind"],
                "date": head["date"],
                "days_remaining": head["days_remaining"],
            }
        return {"entries": entries, "next_deadline": next_deadline}

    # -- correspondence ----------------------------------------------------

    @tool
    def list_correspondence(
        self,
        kind: Optional[List[str]] = None,
        submission_ref: Optional[int] = None,
        requires_response_only: bool = False,
        unread_only: bool = False,
        sent_after: Optional[str] = None,
        order_direction: str = "DESC",
        count: int = 20,
        offset: int = 0,
    ) -> dict:
        """List the author's inbox of journal-side letters.

        Args:
            kind: Correspondence kinds to include.
            submission_ref: Restrict to one submission.
            requires_response_only: Return only letters needing a reply.
            unread_only: Return only unread letters.
            sent_after: Lower bound on the sent date.
            order_direction: ASC or DESC.
            count: Page size, default 20, maximum 100.
            offset: Page offset.

        Returns:
            Dictionary with the message headers and their total count.
        """
        page_size = max(1, min(int(count), 100))
        start = max(0, int(offset))
        rows = list(self.config.correspondence_messages.values())
        if kind is not None:
            rows = [row for row in rows if row.kind in kind]
        if submission_ref is not None:
            rows = [row for row in rows if row.thread_ref == submission_ref]
        if requires_response_only:
            rows = [row for row in rows if row.requires_response and not row.is_read]
        if unread_only:
            rows = [row for row in rows if not row.is_read]
        if sent_after:
            bound = _parse_dt(sent_after)
            rows = [row for row in rows if _parse_dt(row.sent_date) >= bound]

        rows.sort(key=lambda row: (_parse_dt(row.sent_date), row.message_id), reverse=order_direction.upper() != "ASC")
        total = len(rows)
        page = rows[start : start + page_size]
        items = [
            {
                "message_id": row.message_id,
                "kind": row.kind,
                "subject": row.subject,
                "from_address": row.from_address,
                "sent_date": row.sent_date,
                "requires_response": row.requires_response,
                "is_read": row.is_read,
                "attachment_count": len(row.attachment_file_ids),
            }
            for row in page
        ]
        return {"items": items, "items_max": total}

    @tool
    def get_correspondence(self, message_id: int, mark_read: bool = True) -> dict:
        """Read one letter in full, including its address fields and attachments.

        Args:
            message_id: Message to read, from list_correspondence.
            mark_read: Mark the message read on retrieval.

        Returns:
            Dictionary with the message, attachments and linked decision or invitation ids.
        """
        message = self.config.correspondence_messages.get(str(message_id))
        if message is None:
            return self._err("404", "not_found", "No message exists with that identifier.")

        attachments = []
        for file_id in message.attachment_file_ids:
            stored = self.config.manuscript_files.get(str(file_id))
            if stored is not None:
                attachments.append(
                    {
                        "file_id": stored.file_id,
                        "document_id": stored.document_id,
                        "file_designation": stored.file_designation,
                        "customer_file_name": stored.customer_file_name,
                        "file_stage": stored.file_stage,
                        "mimetype": stored.mimetype,
                        "file_size_bytes": stored.file_size_bytes,
                    }
                )

        if mark_read and not message.is_read:
            message.is_read = True
            message.read_date = self._now()

        return {
            "message": message.model_dump(),
            "attachments": attachments,
            "linked_decision_id": message.linked_decision_id,
            "linked_invitation_id": message.linked_invitation_id,
        }

    @tool
    def get_decision_letter(
        self,
        submission_ref: int,
        document_id: Optional[int] = None,
        include_reports: bool = True,
    ) -> dict:
        """Read the structured decision, its letter and (optionally) reviewer reports.

        Args:
            submission_ref: Submission whose decision is read.
            document_id: Version to read; null uses the latest decided version.
            include_reports: Include the anonymised reviewer reports.

        Returns:
            Dictionary with the decision and reports, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")

        candidates = [d for d in self.config.decisions.values() if d.submission_ref == submission_ref]
        if document_id is not None:
            candidates = [d for d in candidates if d.document_id == document_id]
        if not candidates:
            return self._err("404", "decision_not_yet_rendered", "No decision has been rendered on that version.")
        candidates.sort(key=lambda d: (d.review_round, d.decision_id))
        decision = candidates[-1]

        reports = []
        if include_reports:
            for report in self.config.reviewer_reports.values():
                if report.report_id in decision.report_ids:
                    payload = report.model_dump()
                    payload.pop("comments_to_editor", None)
                    reports.append(payload)
            reports.sort(key=lambda row: row["report_id"])
        return {"decision": decision.model_dump(), "reviewer_reports": reports}

    @tool
    def list_reviewer_reports(self, submission_ref: int, review_round: Optional[int] = None) -> dict:
        """List anonymised reviewer reports for a round.

        Args:
            submission_ref: Submission whose reports are read.
            review_round: Round to read; null uses the current round.

        Returns:
            Dictionary with the released reports, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        round_number = review_round
        if round_number is None:
            active = self._active_round(submission_ref)
            round_number = active.round if active is not None else submission.current_round

        reports = self._reports_of(submission_ref, round_number)
        if not reports:
            return self._err("403", "reports_not_released", "Reviewer reports for this round have not been released to the author.")
        items = []
        for report in reports:
            payload = report.model_dump()
            payload.pop("comments_to_editor", None)
            items.append(payload)
        return {"items": items, "items_max": len(items)}

    @tool
    def respond_to_editor_invitation(
        self,
        invitation_id: int,
        response: str,
        decline_reason: Optional[str] = None,
    ) -> dict:
        """Accept or decline an editor's invitation to contribute to a themed issue.

        Args:
            invitation_id: Invitation to answer, from get_correspondence.
            response: ACCEPT or DECLINE.
            decline_reason: Reason for declining, required when response is DECLINE.

        Returns:
            Dictionary with the invitation and any created submission, or a refusal envelope.
        """
        invitation = self.config.editor_invitations.get(str(invitation_id))
        if invitation is None:
            return self._err("404", "invitation_not_found", "No editor invitation exists with that identifier.")
        if response not in ("ACCEPT", "DECLINE"):
            return self._err("422", "invalid_response", "The response must be ACCEPT or DECLINE.")
        if invitation.status != "PENDING":
            if invitation.status == "EXPIRED" or self._invitation_expired(invitation):
                return self._err("409", "invitation_expired", "The invitation response window has closed.")
            return self._err("409", "invitation_already_converted", "That editor invitation has already been answered.")
        if self._invitation_expired(invitation):
            invitation.status = "EXPIRED"
            return self._err("409", "invitation_expired", "The invitation response window has closed.")

        if response == "DECLINE":
            if not decline_reason or not decline_reason.strip():
                return self._err("422", "decline_reason_required", "A reason is required when declining an invitation.")
            invitation.status = "DECLINED"
            invitation.decline_reason = decline_reason[:1000]
            return {"invitation": invitation.model_dump(), "created_submission_ref": None}

        journal = self._journal(invitation.journal_id)
        if journal is None:
            return self._err("404", "journal_not_found", "No journal exists for this invitation.")
        themed_issue = None
        if invitation.themed_issue_id is not None:
            themed_issue = self.config.themed_issues.get(str(invitation.themed_issue_id))

        year = self._today().year % 100
        stub = f"{journal.manuscript_prefix}-{year:02d}-INV-{self._nid('invitation_stub'):04d}"
        invitation.stub_manuscript_number = stub

        submission = self._create_draft(
            journal,
            themed_issue,
            invitation.invited_article_type,
            invitation.invited_title,
            "en_US",
        )
        submission.external_submission_id = stub
        self._instantiate_checklist(submission.submission_ref)
        invitation.status = "CONVERTED_TO_SUBMISSION"
        return {"invitation": invitation.model_dump(), "created_submission_ref": submission.submission_ref}

    # -- revision ----------------------------------------------------------

    @tool
    def start_revision(
        self,
        submission_ref: int,
        decision_id: int,
        request_extension_days: Optional[int] = None,
    ) -> dict:
        """Open the revision window in response to a revision decision.

        Args:
            submission_ref: Submission being revised.
            decision_id: Revisable decision, from get_decision_letter.
            request_extension_days: Optional extension days applied to the revision deadline.

        Returns:
            Dictionary with the new version and window, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        decision = self.config.decisions.get(str(decision_id))
        if decision is None or decision.submission_ref != submission_ref:
            return self._err("404", "decision_not_found", "No such decision exists on this submission.")
        if decision.decision_name not in REVISABLE_DECISIONS:
            return self._err("409", "decision_not_revisable", "That decision does not open a revision window.")
        if submission.status_detail == "REVISION_IN_PROGRESS":
            return self._err("409", "revision_already_started", "A revision has already been started for this submission.")
        if request_extension_days is not None and request_extension_days < 0:
            return self._err("422", "invalid_extension", "The requested extension cannot be negative.")

        journal = self._journal(submission.journal_id)
        window_days = decision.revision_window_days
        if window_days is None:
            window_days = self.config.revision_windows.get(decision.decision_name)
        if window_days is None:
            window_days = journal.default_revision_window_days if journal else 90

        deadline = _parse_date(decision.revision_deadline) if decision.revision_deadline else None
        if deadline is None:
            sent = _parse_dt(decision.decision_sent_date)
            deadline = (sent + datetime.timedelta(days=window_days)).date()
        if self._today() > deadline:
            return self._err("409", "revision_window_expired", "The revision window for this decision has closed.")

        if request_extension_days:
            deadline = deadline + datetime.timedelta(days=request_extension_days)
        decision.revision_deadline = deadline.isoformat()
        decision.revision_window_days = window_days + (request_extension_days or 0)
        decision.is_rescindable = False

        previous = self._versions_of(submission_ref)
        previous_number = max((v.revision_number for v in previous), default=0)
        revision_number = previous_number + 1
        version_id = self._nid("version_id")
        version = ManuscriptVersion(
            version_id=version_id,
            submission_ref=submission_ref,
            document_id=self._nid("document_id"),
            revision_number=revision_number,
            revision_suffix=f".R{revision_number}",
            submission_number_latest=submission.manuscript_number or "",
            submission_number_original=(
                previous[0].submission_number_original if previous else (submission.manuscript_number or "")
            ),
            added_date=self._now(),
            in_draft_flag=True,
            is_current=False,
            document_status_name="Revision in Progress",
        )
        self.config.manuscript_versions[str(version_id)] = version

        submission.status_detail = "REVISION_IN_PROGRESS"
        submission.stage_id = 2
        submission.revision_deadline = deadline.isoformat()
        submission.date_last_activity = self._now()
        return {
            "version": version.model_dump(),
            "revision_deadline": deadline.isoformat(),
            "days_remaining": (deadline - self._today()).days,
        }

    @tool
    def upload_revised_manuscript(
        self,
        submission_ref: int,
        file_name: str,
        content_base64: str,
        mimetype: str = "application/pdf",
        replaces_file_id: Optional[int] = None,
    ) -> dict:
        """Upload the revised manuscript into the open revision version.

        Args:
            submission_ref: Submission being revised.
            file_name: Author-supplied file name, <=255 chars.
            content_base64: Base64-encoded file content.
            mimetype: File MIME type.
            replaces_file_id: Previous file this revision supersedes, from list_manuscript_files.

        Returns:
            Dictionary with the stored file and validation warnings, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        journal = self._journal(submission.journal_id)
        if journal is None:
            return self._err("404", "journal_not_found", "No journal exists for this submission.")

        version = self._open_version(submission_ref)
        if submission.status_detail != "REVISION_IN_PROGRESS" or version is None:
            return self._err("409", "revision_window_not_open", "No revision has been requested for this submission.")
        deadline = _parse_date(submission.revision_deadline)
        if deadline is not None and self._today() > deadline:
            return self._err("409", "revision_window_expired", "The revision window for this decision has closed.")

        blockers = self._permission_blockers(submission_ref)
        if blockers:
            return self._err(
                "422",
                "permissions_outstanding",
                "Permission letters required with the revision are still outstanding.",
                blockers=blockers,
            )

        if not file_name or len(file_name) > 255:
            return self._err("422", "invalid_file_name", "A file name of at most 255 characters is required.")
        if mimetype not in ALLOWED_MIMETYPES:
            return self._err("415", "unsupported_mimetype", "That file type is not accepted.")
        payload = content_base64 or ""
        if payload.startswith("data:") and "," in payload:
            payload = payload.split(",", 1)[1]
        try:
            raw = base64.b64decode(payload, validate=True)
        except (binascii.Error, ValueError):
            return self._err("422", "invalid_content", "The file content is not valid base64.")
        if len(raw) > MAX_FILE_BYTES:
            return self._err("413", "file_too_large", "The file exceeds the 50 MB upload ceiling.")

        replaced = None
        if replaces_file_id is not None:
            replaced = self.config.manuscript_files.get(str(replaces_file_id))
            if replaced is None or replaced.document_id not in set(self._document_ids(submission_ref)):
                return self._err("404", "file_not_found", "That superseded file is not on this submission.")

        text = _decode_text(raw)
        warnings: List[str] = []
        new_word_count = submission.article_word_count
        if text is not None:
            new_word_count = len(text.split())
            if new_word_count > journal.word_limit_hard:
                return self._err("422", "word_limit_exceeded", "The revised manuscript exceeds the journal's hard word limit.")
            if new_word_count > journal.word_limit_preferred_max:
                warnings.append("word_count_above_preferred")

        file_id = self._nid("file_id")
        extension = ""
        if "." in file_name:
            extension = "." + file_name.rsplit(".", 1)[1]
        stored = ManuscriptFile(
            file_id=file_id,
            document_id=version.document_id,
            file_designation="MAIN_DOCUMENT",
            customer_file_name=file_name,
            system_file_name=f"{version.document_id}_File000000_{file_id}{extension}",
            file_stage=2,
            mimetype=mimetype,
            file_size_bytes=len(raw),
            doc_link=(
                f"https://s1m-files.example.edu/docfiles/{version.document_id}/{file_id}"
                f"?X-Amz-Signature={hashlib.sha256(f'{version.document_id}:{file_id}'.encode()).hexdigest()[:32]}"
            ),
            viewable=True,
            uploader_person_id=self.config.author_account.person_id,
            uploaded_date=self._now(),
        )
        self.config.manuscript_files[str(file_id)] = stored
        if replaced is not None:
            replaced.viewable = False
        submission.article_word_count = new_word_count
        submission.date_last_activity = self._now()
        return {"file": stored.model_dump(), "validation_warnings": warnings}

    @tool
    def submit_point_by_point_response(
        self,
        submission_ref: int,
        summary_of_changes: str,
        response_file_id: int,
        items: List[dict],
    ) -> dict:
        """File the itemised reply to reviewers together with the revision cover letter.

        Args:
            submission_ref: Submission being revised.
            summary_of_changes: Revision cover letter, <=8000 chars.
            response_file_id: Response-letter file, from list_manuscript_files.
            items: Per-comment items with reviewer_label, comment_text, response_text, action
                and location_in_revised_manuscript.

        Returns:
            Dictionary with the stored response and unaddressed comments, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        version = self._open_version(submission_ref)
        if submission.status_detail != "REVISION_IN_PROGRESS" or version is None:
            return self._err("409", "revision_window_not_open", "No revision has been requested for this submission.")
        deadline = _parse_date(submission.revision_deadline)
        if deadline is not None and self._today() > deadline:
            return self._err("409", "revision_window_expired", "The revision window for this decision has closed.")

        if not summary_of_changes or len(summary_of_changes) > 8000:
            return self._err("422", "invalid_summary", "A summary of changes of at most 8000 characters is required.")
        stored_file = self.config.manuscript_files.get(str(response_file_id))
        if stored_file is None or stored_file.document_id not in set(self._document_ids(submission_ref)):
            return self._err("422", "invalid_response_file", "That response letter file is not on this submission.")
        if not isinstance(items, list) or not items:
            return self._err("422", "invalid_items", "At least one response item is required.")

        round_number = submission.current_round or 1
        reports = self._reports_of(submission_ref, round_number)
        if not reports:
            return self._err("404", "report_not_released", "Reviewer reports for this round have not been released.")

        prepared: List[dict] = []
        for raw in items:
            if not isinstance(raw, dict):
                return self._err("422", "invalid_items", "Each response item must be an object.")
            label = str(raw.get("reviewer_label") or "")
            comment = str(raw.get("comment_text") or "")
            response_text = str(raw.get("response_text") or "")
            action = str(raw.get("action") or "CHANGED")
            if action not in RESPONSE_ACTIONS:
                return self._err("422", "invalid_action", f"Unrecognised response action {action}.")
            if len(response_text) > 5000:
                return self._err("422", "invalid_response_text", "A response is longer than 5000 characters.")
            if action == "DISAGREE_WITH_RATIONALE" and not response_text.strip():
                return self._err(
                    "422",
                    "rationale_required",
                    "Items marked DISAGREE_WITH_RATIONALE must include a rationale.",
                )
            prepared.append(
                {
                    "reviewer_label": label,
                    "comment_text": comment,
                    "response_text": response_text,
                    "action": action,
                    "location_in_revised_manuscript": str(raw.get("location_in_revised_manuscript") or ""),
                }
            )

        unaddressed = []
        for report in reports:
            comment = report.comments_to_author or ""
            norm_comment = _normalise(comment)
            if not norm_comment:
                continue
            matched = False
            for entry in prepared:
                if entry["reviewer_label"] != report.reviewer_label:
                    continue
                norm_item = _normalise(entry["comment_text"])
                if not norm_item:
                    continue
                if norm_item == norm_comment or norm_item in norm_comment:
                    matched = True
                    break
            if not matched:
                unaddressed.append(
                    {"reviewer_label": report.reviewer_label, "comment_text": comment}
                )
        if unaddressed:
            return self._err(
                "422",
                "unaddressed_reviewer_comment",
                "Every comment in the released reports must be answered.",
                unaddressed_comments=unaddressed,
            )

        previous_decision = None
        for decision in self.config.decisions.values():
            if decision.submission_ref == submission_ref and decision.review_round == round_number:
                previous_decision = decision
        from_document_id = previous_decision.document_id if previous_decision is not None else version.document_id

        response_id = None
        for row in list(self.config.point_by_point_responses.values()):
            if row.submission_ref == submission_ref and row.from_document_id == from_document_id:
                response_id = row.response_id
                del self.config.point_by_point_responses[str(row.response_id)]
        if response_id is None:
            response_id = self._nid("response_id")
        response = PointByPointResponse(
            response_id=response_id,
            submission_ref=submission_ref,
            from_document_id=from_document_id,
            to_document_id=None,
            submitted_date=self._today().isoformat(),
            summary_of_changes=summary_of_changes,
            response_file_id=response_file_id,
            items=[
                ResponseItem(item_id=index, **entry)
                for index, entry in enumerate(prepared, start=1)
            ],
            is_complete=True,
        )
        self.config.point_by_point_responses[str(response_id)] = response
        stored_file.file_designation = "RESPONSE_TO_REVIEWERS"
        submission.date_last_activity = self._now()
        return {"response": response.model_dump(), "unaddressed_comments": []}

    @tool
    def resubmit_revised_manuscript(self, submission_ref: int) -> dict:
        """Close the revision loop and re-enter peer review on the new version.

        Args:
            submission_ref: Submission with the open revision.

        Returns:
            Dictionary with the submission, the new review round and the revision number, or a refusal envelope.
        """
        submission = self._submission(submission_ref)
        if submission is None:
            return self._err("404", "not_found", "No submission exists with that reference.")
        journal = self._journal(submission.journal_id)
        if journal is None:
            return self._err("404", "journal_not_found", "No journal exists for this submission.")

        version = self._open_version(submission_ref)
        if submission.status_detail != "REVISION_IN_PROGRESS" or version is None:
            return self._err("409", "revision_window_not_open", "No revision has been requested for this submission.")
        deadline = _parse_date(submission.revision_deadline)
        if deadline is not None and self._today() > deadline:
            return self._err("409", "revision_window_expired", "The revision window for this decision has closed.")

        previous_versions = [
            v for v in self._versions_of(submission_ref) if v.revision_number == version.revision_number - 1
        ]
        from_document_id = previous_versions[-1].document_id if previous_versions else version.document_id
        response = None
        for row in sorted(self.config.point_by_point_responses.values(), key=lambda r: r.response_id):
            if row.submission_ref == submission_ref and row.from_document_id == from_document_id:
                response = row
        if response is None or not response.is_complete:
            return self._err(
                "422",
                "response_incomplete",
                "The point-by-point response does not yet address every reviewer comment.",
            )

        revised = [
            row
            for row in self._files_of(submission_ref)
            if row.document_id == version.document_id
            and row.file_designation == "MAIN_DOCUMENT"
            and row.file_stage == 2
        ]
        if not revised:
            return self._err("422", "revised_manuscript_missing", "The revised version has no Main Document.")

        blockers = self._permission_blockers(submission_ref)
        if blockers:
            return self._err(
                "422",
                "permissions_outstanding",
                "Permission letters required with the revision are still outstanding.",
                blockers=blockers,
            )

        for other in self._versions_of(submission_ref):
            if other.version_id != version.version_id:
                other.is_current = False
        version.is_current = True
        version.in_draft_flag = False
        version.date_submitted = self._now()
        version.document_status_name = "Resubmitted"
        version.submission_number_latest = f"{submission.manuscript_number or ''}{version.revision_suffix}"

        submission.status_detail = "RESUBMITTED"
        submission.in_draft_flag = False
        submission.submission_progress = 0
        submission.revision_deadline = None
        submission.stage_id = 2
        submission.current_round = submission.current_round + 1
        submission.document_status_name = "Resubmitted"
        submission.date_last_activity = self._now()

        response.to_document_id = version.document_id

        round_id = self._nid("review_round_id")
        review_round = ReviewRound(
            review_round_id=round_id,
            submission_ref=submission_ref,
            round=submission.current_round,
            stage_id=2,
            status="AWAITING_REVIEWERS",
            date_opened=self._today().isoformat(),
            files_count=len(revised),
        )
        self.config.review_rounds[str(round_id)] = review_round

        self._make_message(
            kind="SUBMISSION_RECEIPT",
            subject=f"{journal.manuscript_prefix}: {submission.manuscript_number}{version.revision_suffix}",
            body=(
                f"Your revised manuscript {submission.manuscript_number}{version.revision_suffix} has been received "
                f"and a new round of review has opened.\n\n{journal.name}"
            ),
            submission_ref=submission_ref,
            from_address=self._journal_admin(journal),
            document_id=version.document_id,
            related_round=submission.current_round,
        )
        return {
            "submission": self._submission_dump(submission),
            "new_review_round": review_round.model_dump(),
            "revision_number": version.revision_number,
        }


TOOL_CLASS = HistoricalTheologyManuscriptDesk
