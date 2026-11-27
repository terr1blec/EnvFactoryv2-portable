"""NoticeDesk — Northbridge Evening School course-office result-notice and delivery-evidence desk."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants / reference catalogs
# ---------------------------------------------------------------------------

SCHOOL_NAME = "Northbridge Evening School"
TIME_ZONE = "America/New_York"
LOCAL_OFFSET = timedelta(hours=-4)  # EDT for the Summer 2026 term

CHANNEL_TYPES = ["EMAIL", "SMS"]
NOTICE_TYPES = ["RESULT", "CORRECTION"]
RESULT_CODES = ["PASS", "FAIL", "INCOMPLETE"]
NOTICE_STATUSES = ["DRAFT", "SUBMITTED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED", "VOID"]
ATTEMPT_STATUSES = ["QUEUED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED"]
FAILURE_CODES = [
    "INVALID_DESTINATION",
    "UNKNOWN_DESTINATION",
    "DESTINATION_UNREACHABLE",
    "MESSAGE_BLOCKED",
    "LANDLINE_DESTINATION",
    "MAILBOX_FULL",
    "RECIPIENT_OPTED_OUT",
    "TRANSIENT_PROVIDER_FAILURE",
    "UNKNOWN_ERROR",
]
CONSENT_SOURCES = ["LEARNER_SIGNED_REQUEST", "ENROLMENT_FORM", "WRITTEN_INSTRUCTION"]
WITHDRAWAL_REASONS = ["LEARNER_REQUEST", "CHANNEL_CLOSED", "PREFERS_OTHER_CHANNEL"]
VOID_REASONS = [
    "WRONG_LEARNER",
    "WRONG_RESULT_VERSION",
    "WRONG_CHANNEL",
    "DUPLICATE",
    "MISDIRECTED_DISCLOSURE",
    "CONTENT_ERROR",
]
BLOCKING_REASONS = [
    "RESULT_ENTRY_NOT_MIRRORED",
    "RESULT_ENTRY_SUPERSEDED",
    "RESULT_ENTRY_VOID",
    "RESULT_NOT_YET_PUBLISHED",
    "ENROLMENT_NOT_ACTIVE",
    "NO_CONSENT",
    "CONSENT_WITHDRAWN",
    "CHANNEL_RETIRED",
    "DESTINATION_MISMATCH",
    "DUPLICATE_NOTICE",
    "THIRD_PARTY_DESTINATION",
    "CORRECTION_WITHOUT_PRIOR_VERSION",
    "NOTICE_VOID",
    "NOTICE_NOT_SUBMITTED",
    "RESEND_NOT_PERMITTED",
]
EVENT_TYPES = [
    "ROSTER_MIRRORED",
    "RESULT_ENTRY_MIRRORED",
    "CHANNEL_REGISTERED",
    "CHANNEL_RETIRED",
    "CONSENT_RECORDED",
    "CONSENT_WITHDRAWN",
    "NOTICE_DRAFTED",
    "NOTICE_UPDATED",
    "NOTICE_DISCARDED",
    "NOTICE_SUBMITTED",
    "RECEIPT_RECORDED",
    "NOTICE_RESENT",
    "NOTICE_VOIDED",
    "SEND_SUPPRESSED",
]
TEMPLATES = ["RESULT_NOTICE_V1", "CORRECTION_NOTICE_V1"]
TEMPLATE_PLACEHOLDERS = {
    "RESULT_NOTICE_V1": [
        "learner_display_name",
        "assignment_title",
        "assignment_version_label",
        "outcome_code",
        "points",
        "term_section_code",
        "published_local_date",
        "school_name",
    ],
    "CORRECTION_NOTICE_V1": [
        "learner_display_name",
        "assignment_title",
        "assignment_version_label",
        "outcome_code",
        "points",
        "term_section_code",
        "published_local_date",
        "school_name",
        "corrected_entry_version_label",
    ],
}

# Provider raw status -> normalized attempt status
PROVIDER_STATUS_MAP = {
    "queued": "QUEUED",
    "QUEUED": "QUEUED",
    "sending": "QUEUED",
    "accepted": "SENT",
    "SENT": "SENT",
    "sent": "SENT",
    "delivered": "DELIVERED",
    "DELIVERED": "DELIVERED",
    "undelivered": "UNDELIVERED",
    "UNDELIVERED": "UNDELIVERED",
    "SoftBounce": "UNDELIVERED",
    "failed": "FAILED",
    "FAILED": "FAILED",
    "HardBounce": "FAILED",
    "bounce": "FAILED",
}

OPENING_TIME = "2026-07-20T22:00:00+00:00"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _parse_instant(value: str, field: str) -> datetime:
    """Parse an ISO 8601 instant that must carry an offset; raise ValueError otherwise."""
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO 8601 instant string")
    text = value.strip()
    if not text:
        raise ValueError(f"{field} must be an ISO 8601 instant string")
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{field} must be an ISO 8601 instant, e.g. 2026-07-20T22:00:00Z")
    if parsed.tzinfo is None:
        raise ValueError(f"{field} must include a UTC offset, e.g. 2026-07-20T22:00:00Z")
    return parsed.astimezone(timezone.utc)


def _utc_str(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _now_str(text: str) -> str:
    return _utc_str(_parse_instant(text, "current_time"))


def _local_date(instant: str) -> str:
    return (_parse_instant(instant, "instant") + LOCAL_OFFSET).strftime("%Y-%m-%d")


def _local_long_date(instant: str) -> str:
    moment = _parse_instant(instant, "instant") + LOCAL_OFFSET
    return f"{moment.day} {moment.strftime('%B %Y')}"


def _mask_destination(destination: str) -> str:
    if destination.startswith("+"):
        digits = destination[2:]
        return "+" + destination[1] + "***" + digits[-4:] if len(digits) >= 4 else "+***"
    if "@" in destination:
        local, _, domain = destination.partition("@")
        return f"{local[:1]}***@{domain}"
    return "***"


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class CourseOfficeOperator(BaseModel):
    staff_reference: str = Field(description="Stable staff identifier.")
    display_name: str = Field(description="Course-office operator's display name.")
    staff_role: Literal["COURSE_OFFICE"] = Field(description="Fixed staff role.")
    time_zone: str = Field(description="Display time zone.")


class LearnerRosterMirror(BaseModel):
    roster_mirror_reference: str = Field(description="Local mirror identity.")
    learner_reference: str = Field(description="RosterDesk learner reference.")
    learner_display_name: str = Field(description="Learner name on the roster.")
    institutional_email: str = Field(description="Institutional email, lowercase.")
    term_code: str = Field(description="Term code.")
    section_reference: str = Field(description="Section identifier.")
    course_code: str = Field(description="Course code.")
    section_code: str = Field(description="Section code.")
    enrollment_status: Literal["ACTIVE", "COMPLETED", "WITHDRAWN"] = Field(
        description="Enrollment standing."
    )
    tutor_reference: str = Field(description="Assigned tutor reference.")
    roster_version_number: int = Field(description="RosterDesk version number.")
    issued_at: str = Field(description="Instant RosterDesk issued the version, UTC.")
    is_governing: bool = Field(description="True for the newest mirrored version.")
    mirrored_at: str = Field(description="Instant NoticeDesk stored the mirror, UTC.")


class ResultEntryMirror(BaseModel):
    result_entry_reference: str = Field(description="ResultBook entry identity.")
    version_number: int = Field(description="ResultBook entry version number.")
    learner_reference: str = Field(description="Learner the entry belongs to.")
    assignment_reference: str = Field(description="Assignment identity.")
    assignment_version_number: int = Field(description="Published assignment version number.")
    assignment_title: str = Field(description="Assignment title copied from ResultBook.")
    outcome_code: Literal["PASS", "FAIL", "INCOMPLETE"] = Field(description="Outcome code.")
    total_points_awarded: Optional[float] = Field(
        default=None, description="Points awarded when supplied."
    )
    max_points: Optional[float] = Field(default=None, description="Maximum points when supplied.")
    entry_standing: Literal["CURRENT", "SUPERSEDED", "VOID"] = Field(
        description="CURRENT, SUPERSEDED or VOID."
    )
    supersedes_version_number: Optional[int] = Field(
        default=None, description="Prior version this entry replaces."
    )
    source_decision_reference: str = Field(description="GradingDesk decision reference.")
    published_at: str = Field(description="ResultBook publication instant, UTC.")
    mirrored_at: str = Field(description="Instant NoticeDesk stored the mirror, UTC.")


class NoticeChannel(BaseModel):
    channel_reference: str = Field(description="Channel identity.")
    learner_reference: str = Field(description="Learner who owns the destination.")
    channel_type: Literal["EMAIL", "SMS"] = Field(description="EMAIL or SMS.")
    destination: str = Field(description="Addr-spec or E.164 number.")
    destination_source: Literal["ROSTER_INSTITUTIONAL_EMAIL", "LEARNER_SUPPLIED"] = Field(
        description="Where the destination came from."
    )
    channel_status: Literal["ACTIVE", "RETIRED"] = Field(description="ACTIVE or RETIRED.")
    evidence_reference: str = Field(description="Evidence holding the destination.")
    recorded_at: str = Field(description="Instant the channel was registered, UTC.")
    retired_at: Optional[str] = Field(default=None, description="Instant retired, or null.")
    retirement_reason_code: Optional[
        Literal["REPLACED_BY_NEW_DESTINATION", "CONSENT_WITHDRAWN"]
    ] = Field(default=None, description="Why the channel was retired.")


class NoticeConsent(BaseModel):
    consent_reference: str = Field(description="Consent identity.")
    learner_reference: str = Field(description="Learner giving consent.")
    channel_type: Literal["EMAIL", "SMS"] = Field(description="EMAIL or SMS.")
    consented_destination: str = Field(description="Exact destination consented to.")
    consent_source: Literal[
        "LEARNER_SIGNED_REQUEST", "ENROLMENT_FORM", "WRITTEN_INSTRUCTION"
    ] = Field(description="Source of the consent.")
    evidence_reference: str = Field(description="Evidence reference.")
    consented_at: str = Field(description="Instant consent was given, UTC.")
    consent_status: Literal["ACTIVE", "WITHDRAWN"] = Field(description="ACTIVE or WITHDRAWN.")
    withdrawn_at: Optional[str] = Field(default=None, description="Instant withdrawn, or null.")
    withdrawn_reason_code: Optional[
        Literal["LEARNER_REQUEST", "CHANNEL_CLOSED", "PREFERS_OTHER_CHANNEL"]
    ] = Field(default=None, description="Withdrawal reason.")
    supersedes_consent_reference: Optional[str] = Field(
        default=None, description="Earlier consent row this one replaces."
    )


class Notice(BaseModel):
    notice_reference: str = Field(description="Notice identity.")
    notice_type: Literal["RESULT", "CORRECTION"] = Field(description="RESULT or CORRECTION.")
    status: Literal[
        "DRAFT", "SUBMITTED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED", "VOID"
    ] = Field(description="Notice status.")
    learner_reference: str = Field(description="Recipient learner.")
    assignment_reference: str = Field(description="Assignment identity.")
    assignment_version_number: int = Field(description="Assignment version number.")
    assignment_title: str = Field(description="Assignment title.")
    result_entry_reference: str = Field(description="Pinned ResultBook entry reference.")
    result_entry_version_number: int = Field(description="Pinned entry version number.")
    outcome_code: Literal["PASS", "FAIL", "INCOMPLETE"] = Field(description="Outcome code.")
    entry_published_at: str = Field(description="Publication instant of the pinned version, UTC.")
    template_code: Literal["RESULT_NOTICE_V1", "CORRECTION_NOTICE_V1"] = Field(
        description="Template used."
    )
    subject: str = Field(description="Rendered subject line.")
    body: str = Field(description="Rendered body.")
    personal_note: Optional[str] = Field(default=None, description="Optional operator note.")
    chosen_channel_reference: str = Field(description="Channel selected.")
    chosen_destination: str = Field(description="Destination frozen at submission.")
    consent_reference_used: Optional[str] = Field(
        default=None, description="Consent row that authorised the submission."
    )
    roster_version_cited: Optional[int] = Field(
        default=None, description="Roster version read when submitted."
    )
    corrected_notice_reference: Optional[str] = Field(
        default=None, description="Earlier notice this CORRECTION corrects."
    )
    superseded_result_entry_reference: Optional[str] = Field(
        default=None, description="Earlier entry reference corrected."
    )
    superseded_result_entry_version_number: Optional[int] = Field(
        default=None, description="Earlier entry version corrected."
    )
    created_at: str = Field(description="Instant the draft was created, UTC.")
    updated_at: Optional[str] = Field(default=None, description="Instant last updated, UTC.")
    submitted_at: Optional[str] = Field(default=None, description="Instant content frozen, UTC.")
    voided_at: Optional[str] = Field(default=None, description="Instant voided, UTC.")
    void_reason_code: Optional[
        Literal[
            "WRONG_LEARNER",
            "WRONG_RESULT_VERSION",
            "WRONG_CHANNEL",
            "DUPLICATE",
            "MISDIRECTED_DISCLOSURE",
            "CONTENT_ERROR",
        ]
    ] = Field(default=None, description="Void reason code.")
    void_note: Optional[str] = Field(default=None, description="Short operator explanation.")


class DeliveryReceipt(BaseModel):
    occurred_at: str = Field(description="Provider occurrence instant, UTC.")
    provider_status_raw: str = Field(description="Raw provider status string.")
    attempt_status: Literal["QUEUED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED"] = Field(
        description="Normalized attempt status."
    )
    failure_code: Optional[
        Literal[
            "INVALID_DESTINATION",
            "UNKNOWN_DESTINATION",
            "DESTINATION_UNREACHABLE",
            "MESSAGE_BLOCKED",
            "LANDLINE_DESTINATION",
            "MAILBOX_FULL",
            "RECIPIENT_OPTED_OUT",
            "TRANSIENT_PROVIDER_FAILURE",
            "UNKNOWN_ERROR",
        ]
    ] = Field(default=None, description="Normalized failure code.")
    failure_detail: Optional[str] = Field(default=None, description="Provider diagnostic text.")
    enhanced_status_code: Optional[str] = Field(
        default=None, description="RFC 5321 enhanced code or provider numeric code."
    )
    segments: Optional[int] = Field(default=None, description="Provider segment count for SMS.")
    receipt_source: Literal["PROVIDER_CALLBACK", "OPERATOR_RECORDED_READ"] = Field(
        description="Source of the receipt."
    )
    corrects_prior_receipt: bool = Field(default=False, description="True for a correction.")
    correction_reason_code: Optional[str] = Field(
        default=None, description="Reason recorded for an explicit correction."
    )
    recorded_at: str = Field(description="Instant NoticeDesk recorded the receipt, UTC.")


class NoticeDeliveryAttempt(BaseModel):
    attempt_reference: str = Field(description="Attempt identity.")
    notice_reference: str = Field(description="Notice this attempt belongs to.")
    attempt_number: int = Field(description="1-based attempt number.")
    channel_type: Literal["EMAIL", "SMS"] = Field(description="Channel used.")
    destination_used: str = Field(description="Destination actually used.")
    provider_message_reference: str = Field(description="Provider message identity.")
    provider_status_raw: str = Field(description="Raw provider status string.")
    attempt_status: Literal["QUEUED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED"] = Field(
        description="Normalized attempt status."
    )
    failure_code: Optional[str] = Field(default=None, description="Normalized failure code.")
    failure_detail: Optional[str] = Field(default=None, description="Provider diagnostic text.")
    enhanced_status_code: Optional[str] = Field(default=None, description="Enhanced status code.")
    segments: Optional[int] = Field(default=None, description="Provider segment count.")
    submitted_at: str = Field(description="Instant the attempt was submitted, UTC.")
    last_receipt_at: Optional[str] = Field(default=None, description="Latest receipt instant, UTC.")
    receipt_source: Optional[Literal["PROVIDER_CALLBACK", "OPERATOR_RECORDED_READ"]] = Field(
        default=None, description="Source of the latest receipt."
    )
    receipts: List[DeliveryReceipt] = Field(
        default_factory=list, description="Append-only receipt history."
    )


class NoticeEvent(BaseModel):
    event_reference: str = Field(description="Event identity.")
    event_type: Literal[
        "ROSTER_MIRRORED",
        "RESULT_ENTRY_MIRRORED",
        "CHANNEL_REGISTERED",
        "CHANNEL_RETIRED",
        "CONSENT_RECORDED",
        "CONSENT_WITHDRAWN",
        "NOTICE_DRAFTED",
        "NOTICE_UPDATED",
        "NOTICE_DISCARDED",
        "NOTICE_SUBMITTED",
        "RECEIPT_RECORDED",
        "NOTICE_RESENT",
        "NOTICE_VOIDED",
        "SEND_SUPPRESSED",
    ] = Field(description="Event type.")
    occurred_at: str = Field(description="Instant of the write, UTC.")
    learner_reference: Optional[str] = Field(default=None, description="Learner concerned.")
    notice_reference: Optional[str] = Field(default=None, description="Notice concerned.")
    subject_reference: Optional[str] = Field(default=None, description="Record created or changed.")
    detail: Optional[str] = Field(default=None, description="Short machine-readable detail.")
    operator_staff_reference: str = Field(description="Signed-in staff reference.")


class SuppressedSend(BaseModel):
    suppression_reference: str = Field(description="Suppression identity.")
    notice_reference: str = Field(description="Draft or notice whose send was refused.")
    learner_reference: str = Field(description="Learner the refused notice concerned.")
    attempted_at: str = Field(description="Instant of the refused send, UTC.")
    blocking_reason_code: Literal[
        "RESULT_ENTRY_NOT_MIRRORED",
        "RESULT_ENTRY_SUPERSEDED",
        "RESULT_ENTRY_VOID",
        "RESULT_NOT_YET_PUBLISHED",
        "ENROLMENT_NOT_ACTIVE",
        "NO_CONSENT",
        "CONSENT_WITHDRAWN",
        "CHANNEL_RETIRED",
        "DESTINATION_MISMATCH",
        "DUPLICATE_NOTICE",
        "THIRD_PARTY_DESTINATION",
        "CORRECTION_WITHOUT_PRIOR_VERSION",
        "NOTICE_VOID",
        "NOTICE_NOT_SUBMITTED",
        "RESEND_NOT_PERMITTED",
    ] = Field(description="Blocking reason code.")
    detail: str = Field(description="Short explanation.")
    operator_staff_reference: str = Field(description="Signed-in staff reference.")


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Environment clock, UTC instant.")
    operator: CourseOfficeOperator = Field(
        default_factory=lambda: CourseOfficeOperator(**_opening_state()["operator"]),
        description="Signed-in course-office operator.",
    )
    roster_mirrors: Dict[str, LearnerRosterMirror] = Field(
        default_factory=lambda: {
            key: LearnerRosterMirror(**row)
            for key, row in _opening_state()["roster_mirrors"].items()
        },
        description="Roster mirrors keyed by mirror reference.",
    )
    result_entries: Dict[str, ResultEntryMirror] = Field(
        default_factory=dict, description="Result entry mirrors keyed by entry:version."
    )
    channels: Dict[str, NoticeChannel] = Field(
        default_factory=lambda: {
            key: NoticeChannel(**row) for key, row in _opening_state()["channels"].items()
        },
        description="Notice channels keyed by channel reference.",
    )
    consents: Dict[str, NoticeConsent] = Field(
        default_factory=lambda: {
            key: NoticeConsent(**row) for key, row in _opening_state()["consents"].items()
        },
        description="Consent rows keyed by consent reference.",
    )
    notices: Dict[str, Notice] = Field(
        default_factory=dict, description="Notices keyed by notice reference."
    )
    attempts: Dict[str, NoticeDeliveryAttempt] = Field(
        default_factory=dict, description="Delivery attempts keyed by attempt reference."
    )
    events: Dict[str, NoticeEvent] = Field(
        default_factory=dict, description="Audit events keyed by event reference."
    )
    suppressed_sends: Dict[str, SuppressedSend] = Field(
        default_factory=dict, description="Refused sends keyed by suppression reference."
    )
    notice_seq: int = Field(default=0, description="Notice ID counter.")
    channel_seq: int = Field(default=0, description="Channel ID counter.")
    consent_seq: int = Field(default=0, description="Consent ID counter.")
    event_seq: int = Field(default=0, description="Event ID counter.")
    suppression_seq: int = Field(default=0, description="Suppression ID counter.")
    roster_mirror_seq: int = Field(default=0, description="Roster mirror ID counter.")
    result_mirror_seq: int = Field(default=0, description="Result mirror ID counter.")


DATABASE_SCHEMA = [
    CourseOfficeOperator,
    LearnerRosterMirror,
    ResultEntryMirror,
    NoticeChannel,
    NoticeConsent,
    Notice,
    DeliveryReceipt,
    NoticeDeliveryAttempt,
    NoticeEvent,
    SuppressedSend,
    MainModel,
]


def _opening_state() -> dict:
    """Private prerequisite data: operator, Maya's roster mirror, EMAIL channel and consent."""
    email = "maya.chen@northbridge.example.edu"
    return {
        "current_time": OPENING_TIME,
        "operator": {
            "staff_reference": "CO-2026-001",
            "display_name": "Priya Raman",
            "staff_role": "COURSE_OFFICE",
            "time_zone": TIME_ZONE,
        },
        "roster_mirrors": {
            "RMR-2026-00417-v4": {
                "roster_mirror_reference": "RMR-2026-00417-v4",
                "learner_reference": "NS-2026-00417",
                "learner_display_name": "Maya Chen",
                "institutional_email": email,
                "term_code": "2026SUMMER",
                "section_reference": "DATA-110-EN-01",
                "course_code": "DATA-110-EN",
                "section_code": "01",
                "enrollment_status": "ACTIVE",
                "tutor_reference": "TUT-2026-001",
                "roster_version_number": 4,
                "issued_at": "2026-07-06T13:00:00Z",
                "is_governing": True,
                "mirrored_at": "2026-07-20T22:00:00Z",
            }
        },
        "channels": {
            "CH-2026-00417-EMAIL-1": {
                "channel_reference": "CH-2026-00417-EMAIL-1",
                "learner_reference": "NS-2026-00417",
                "channel_type": "EMAIL",
                "destination": email,
                "destination_source": "ROSTER_INSTITUTIONAL_EMAIL",
                "channel_status": "ACTIVE",
                "evidence_reference": "ENR-2026-00417",
                "recorded_at": "2026-07-06T13:00:00Z",
                "retired_at": None,
                "retirement_reason_code": None,
            }
        },
        "consents": {
            "CNS-2026-00417-EMAIL-1": {
                "consent_reference": "CNS-2026-00417-EMAIL-1",
                "learner_reference": "NS-2026-00417",
                "channel_type": "EMAIL",
                "consented_destination": email,
                "consent_source": "ENROLMENT_FORM",
                "evidence_reference": "ENR-2026-00417",
                "consented_at": "2026-07-06T13:05:00Z",
                "consent_status": "ACTIVE",
                "withdrawn_at": None,
                "withdrawn_reason_code": None,
                "supersedes_consent_reference": None,
            }
        },
        "roster_mirror_seq": 0,
        "result_mirror_seq": 0,
    }


AUTHORING_POLICY = {
    "seed": [
        "/operator",
        "/roster_mirrors",
        "/channels",
        "/consents",
        "/result_entries",
        "/notices",
        "/attempts",
        "/events",
        "/suppressed_sends",
    ],
    "advance": ["/current_time"],
    "protected": [
        "/notice_seq",
        "/channel_seq",
        "/consent_seq",
        "/event_seq",
        "/suppression_seq",
        "/roster_mirror_seq",
        "/result_mirror_seq",
        "/operator/staff_reference",
        "/operator/staff_role",
        "/operator/time_zone",
    ],
    "collections": {
        "/roster_mirrors": {"key": "roster_mirror_reference"},
        "/channels": {"key": "channel_reference"},
        "/consents": {"key": "consent_reference"},
        "/notices": {"key": "notice_reference"},
        "/attempts": {"key": "attempt_reference"},
        "/events": {"key": "event_reference"},
        "/suppressed_sends": {"key": "suppression_reference"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring; the host owns path permissions."""
    notices = after.get("notices") or {}
    attempts = after.get("attempts") or {}
    for ref, attempt in attempts.items():
        notice_ref = attempt.get("notice_reference")
        if notice_ref not in notices:
            raise ValueError(
                f"attempts[{ref}].notice_reference {notice_ref!r} has no notice; "
                f"add the notice first or use an existing notice_reference"
            )
    for ref, notice in notices.items():
        for channel_ref in [notice.get("chosen_channel_reference")]:
            if channel_ref is not None and channel_ref not in (after.get("channels") or {}):
                raise ValueError(
                    f"notices[{ref}].chosen_channel_reference {channel_ref!r} has no channel; "
                    f"add the channel or use an existing channel_reference"
                )
    for ref, notice in notices.items():
        if notice.get("status") == "VOID" and not notice.get("void_reason_code"):
            raise ValueError(
                f"notices[{ref}].void_reason_code is required when status is VOID; "
                f"use one of {', '.join(VOID_REASONS)}"
            )
    for ref, consent in (after.get("consents") or {}).items():
        learner = consent.get("learner_reference")
        known = any(
            mirror.get("learner_reference") == learner
            for mirror in (after.get("roster_mirrors") or {}).values()
        )
        if not known:
            raise ValueError(
                f"consents[{ref}].learner_reference {learner!r} has no roster mirror; "
                f"add the learner's roster mirror first"
            )


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------


class NoticeDesk:
    """Course-office result-notice and delivery-evidence desk for Northbridge Evening School."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- generic helpers ---------------------------------------------------

    @property
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    @property
    def _now_text(self) -> str:
        return _now_str(self.config.current_time)

    def _staff(self) -> str:
        return self.config.operator.staff_reference

    @staticmethod
    def _trailing_int(value: str, prefix: str) -> Optional[int]:
        if not isinstance(value, str) or not value.startswith(prefix):
            return None
        suffix = value[len(prefix):]
        return int(suffix) if suffix.isdigit() else None

    def _alloc(self, seq_attr: str, rows: Dict[str, object], prefix: str, template: str) -> str:
        """Allocate the next id from the stored counter, skipping ids already present."""
        counter = getattr(self.config, seq_attr)
        last = 0
        for key in rows:
            number = self._trailing_int(key, prefix)
            if number is not None and number > last:
                last = number
        nxt = max(counter, last + 1, 1)
        while template.format(nxt) in rows:
            nxt += 1
        setattr(self.config, seq_attr, nxt + 1)
        return template.format(nxt)

    def _add_event(
        self,
        event_type: str,
        learner_reference: Optional[str],
        notice_reference: Optional[str],
        subject_reference: Optional[str],
        detail: Optional[str],
    ) -> str:
        reference = self._alloc(
            "event_seq", self.config.events, "EVT-2026-", "EVT-2026-{:06d}"
        )
        self.config.events[reference] = NoticeEvent(
            event_reference=reference,
            event_type=event_type,
            occurred_at=self._now_text,
            learner_reference=learner_reference,
            notice_reference=notice_reference,
            subject_reference=subject_reference,
            detail=detail,
            operator_staff_reference=self._staff(),
        )
        return reference

    def _suppress(
        self,
        notice_reference: str,
        learner_reference: str,
        reason_code: str,
        detail: str,
    ) -> SuppressedSend:
        reference = self._alloc(
            "suppression_seq",
            self.config.suppressed_sends,
            "SUP-2026-",
            "SUP-2026-{:06d}",
        )
        row = SuppressedSend(
            suppression_reference=reference,
            notice_reference=notice_reference,
            learner_reference=learner_reference,
            attempted_at=self._now_text,
            blocking_reason_code=reason_code,
            detail=detail,
            operator_staff_reference=self._staff(),
        )
        self.config.suppressed_sends[reference] = row
        self._add_event(
            "SEND_SUPPRESSED",
            learner_reference,
            notice_reference,
            reference,
            f"reason={reason_code}",
        )
        return row

    @staticmethod
    def _suppression_view(row: SuppressedSend) -> dict:
        return {
            "suppression_reference": row.suppression_reference,
            "notice_reference": row.notice_reference,
            "learner_reference": row.learner_reference,
            "attempted_at": row.attempted_at,
            "blocking_reason_code": row.blocking_reason_code,
            "detail": row.detail,
        }

    def _governing_roster(
        self, learner_reference: str, term_code: Optional[str] = None
    ) -> Optional[LearnerRosterMirror]:
        candidates = [
            mirror
            for mirror in self.config.roster_mirrors.values()
            if mirror.learner_reference == learner_reference
            and (term_code is None or mirror.term_code == term_code)
        ]
        if not candidates:
            return None
        candidates.sort(key=lambda m: (m.roster_version_number, m.mirrored_at))
        governing = [m for m in candidates if m.is_governing]
        return governing[-1] if governing else candidates[-1]

    def _learner_known(self, learner_reference: str) -> bool:
        return any(
            mirror.learner_reference == learner_reference
            for mirror in self.config.roster_mirrors.values()
        )

    @staticmethod
    def _entry_key(entry_reference: str, version_number: int) -> str:
        return f"{entry_reference}#v{version_number}"

    def _entry(
        self, entry_reference: str, version_number: int
    ) -> Optional[ResultEntryMirror]:
        return self.config.result_entries.get(self._entry_key(entry_reference, version_number))

    def _channels_for(self, learner_reference: str, channel_type: Optional[str] = None):
        rows = [
            channel
            for channel in self.config.channels.values()
            if channel.learner_reference == learner_reference
            and (channel_type is None or channel.channel_type == channel_type)
        ]
        rows.sort(key=lambda c: c.channel_reference)
        return rows

    def _active_channel(
        self, learner_reference: str, channel_type: str
    ) -> Optional[NoticeChannel]:
        rows = [
            channel
            for channel in self._channels_for(learner_reference, channel_type)
            if channel.channel_status == "ACTIVE"
        ]
        return rows[-1] if rows else None

    def _active_consent(
        self, learner_reference: str, channel_type: str, destination: str
    ) -> Optional[NoticeConsent]:
        rows = [
            consent
            for consent in self.config.consents.values()
            if consent.learner_reference == learner_reference
            and consent.channel_type == channel_type
            and consent.consent_status == "ACTIVE"
            and consent.consented_destination == destination
        ]
        rows.sort(key=lambda c: c.consent_reference)
        return rows[-1] if rows else None

    def _attempts_for(self, notice_reference: str) -> List[NoticeDeliveryAttempt]:
        rows = [
            attempt
            for attempt in self.config.attempts.values()
            if attempt.notice_reference == notice_reference
        ]
        rows.sort(key=lambda a: a.attempt_number)
        return rows

    def _latest_attempt(
        self, notice_reference: str
    ) -> Optional[NoticeDeliveryAttempt]:
        rows = self._attempts_for(notice_reference)
        return rows[-1] if rows else None

    def _derive_status(self, notice: Notice) -> str:
        """Derive a submitted notice's status from its highest-numbered attempt."""
        if notice.status in ("DRAFT", "VOID"):
            return notice.status
        latest = self._latest_attempt(notice.notice_reference)
        if latest is None:
            return "SUBMITTED"
        if latest.attempt_status == "QUEUED":
            return "SUBMITTED"
        return latest.attempt_status

    @staticmethod
    def _notice_status_for(attempt_status: str) -> str:
        """Map an attempt status onto the notice status vocabulary."""
        return "SUBMITTED" if attempt_status == "QUEUED" else attempt_status

    # -- views -------------------------------------------------------------

    def _attempt_view(self, attempt: NoticeDeliveryAttempt) -> dict:
        return {
            "attempt_reference": attempt.attempt_reference,
            "attempt_number": attempt.attempt_number,
            "channel_type": attempt.channel_type,
            "destination_used": attempt.destination_used,
            "provider_message_reference": attempt.provider_message_reference,
            "provider_status_raw": attempt.provider_status_raw,
            "attempt_status": attempt.attempt_status,
            "failure_code": attempt.failure_code,
            "failure_detail": attempt.failure_detail,
            "enhanced_status_code": attempt.enhanced_status_code,
            "segments": attempt.segments,
            "submitted_at": attempt.submitted_at,
            "last_receipt_at": attempt.last_receipt_at,
            "receipt_source": attempt.receipt_source,
        }

    def _attempt_full_view(self, attempt: NoticeDeliveryAttempt) -> dict:
        view = self._attempt_view(attempt)
        view["receipts"] = [
            {
                "occurred_at": receipt.occurred_at,
                "provider_status_raw": receipt.provider_status_raw,
                "attempt_status": receipt.attempt_status,
                "failure_code": receipt.failure_code,
                "failure_detail": receipt.failure_detail,
                "enhanced_status_code": receipt.enhanced_status_code,
                "segments": receipt.segments,
                "receipt_source": receipt.receipt_source,
                "corrects_prior_receipt": receipt.corrects_prior_receipt,
                "correction_reason_code": receipt.correction_reason_code,
                "recorded_at": receipt.recorded_at,
            }
            for receipt in attempt.receipts
        ]
        return view

    def _notice_view(self, notice: Notice) -> dict:
        return {
            "notice_reference": notice.notice_reference,
            "notice_type": notice.notice_type,
            "status": self._derive_status(notice),
            "learner_reference": notice.learner_reference,
            "assignment_reference": notice.assignment_reference,
            "assignment_version_number": notice.assignment_version_number,
            "assignment_title": notice.assignment_title,
            "result_entry_reference": notice.result_entry_reference,
            "result_entry_version_number": notice.result_entry_version_number,
            "outcome_code": notice.outcome_code,
            "entry_published_at": notice.entry_published_at,
            "template_code": notice.template_code,
            "subject": notice.subject,
            "body": notice.body,
            "personal_note": notice.personal_note,
            "chosen_channel_reference": notice.chosen_channel_reference,
            "chosen_destination": notice.chosen_destination,
            "consent_reference_used": notice.consent_reference_used,
            "roster_version_cited": notice.roster_version_cited,
            "corrected_notice_reference": notice.corrected_notice_reference,
            "superseded_result_entry_reference": notice.superseded_result_entry_reference,
            "superseded_result_entry_version_number": notice.superseded_result_entry_version_number,
            "created_at": notice.created_at,
            "updated_at": notice.updated_at,
            "submitted_at": notice.submitted_at,
            "voided_at": notice.voided_at,
            "void_reason_code": notice.void_reason_code,
            "void_note": notice.void_note,
        }

    def _notice_summary(self, notice: Notice) -> dict:
        latest = self._latest_attempt(notice.notice_reference)
        channel = self.config.channels.get(notice.chosen_channel_reference)
        return {
            "notice_reference": notice.notice_reference,
            "notice_type": notice.notice_type,
            "status": self._derive_status(notice),
            "learner_reference": notice.learner_reference,
            "assignment_reference": notice.assignment_reference,
            "assignment_title": notice.assignment_title,
            "result_entry_reference": notice.result_entry_reference,
            "result_entry_version_number": notice.result_entry_version_number,
            "outcome_code": notice.outcome_code,
            "chosen_channel_reference": notice.chosen_channel_reference,
            "channel_type": channel.channel_type if channel else None,
            "latest_attempt_number": latest.attempt_number if latest else None,
            "latest_attempt_status": latest.attempt_status if latest else None,
            "last_receipt_at": latest.last_receipt_at if latest else None,
            "created_at": notice.created_at,
        }

    def _roster_view(self, mirror: LearnerRosterMirror) -> dict:
        return {
            "roster_mirror_reference": mirror.roster_mirror_reference,
            "learner_reference": mirror.learner_reference,
            "learner_display_name": mirror.learner_display_name,
            "institutional_email": mirror.institutional_email,
            "term_code": mirror.term_code,
            "section_reference": mirror.section_reference,
            "course_code": mirror.course_code,
            "section_code": mirror.section_code,
            "enrollment_status": mirror.enrollment_status,
            "tutor_reference": mirror.tutor_reference,
            "roster_version_number": mirror.roster_version_number,
            "issued_at": mirror.issued_at,
            "is_governing": mirror.is_governing,
            "mirrored_at": mirror.mirrored_at,
        }

    def _entry_view(self, entry: ResultEntryMirror) -> dict:
        return {
            "result_entry_reference": entry.result_entry_reference,
            "version_number": entry.version_number,
            "learner_reference": entry.learner_reference,
            "assignment_reference": entry.assignment_reference,
            "assignment_version_number": entry.assignment_version_number,
            "assignment_title": entry.assignment_title,
            "outcome_code": entry.outcome_code,
            "total_points_awarded": entry.total_points_awarded,
            "max_points": entry.max_points,
            "entry_standing": entry.entry_standing,
            "supersedes_version_number": entry.supersedes_version_number,
            "source_decision_reference": entry.source_decision_reference,
            "published_at": entry.published_at,
            "mirrored_at": entry.mirrored_at,
        }

    def _channel_view(self, channel: NoticeChannel) -> dict:
        return {
            "channel_reference": channel.channel_reference,
            "learner_reference": channel.learner_reference,
            "channel_type": channel.channel_type,
            "destination": channel.destination,
            "destination_source": channel.destination_source,
            "channel_status": channel.channel_status,
            "evidence_reference": channel.evidence_reference,
            "recorded_at": channel.recorded_at,
            "retired_at": channel.retired_at,
            "retirement_reason_code": channel.retirement_reason_code,
        }

    def _consent_view(self, consent: NoticeConsent) -> dict:
        return {
            "consent_reference": consent.consent_reference,
            "learner_reference": consent.learner_reference,
            "channel_type": consent.channel_type,
            "consented_destination": consent.consented_destination,
            "consent_source": consent.consent_source,
            "evidence_reference": consent.evidence_reference,
            "consented_at": consent.consented_at,
            "consent_status": consent.consent_status,
            "withdrawn_at": consent.withdrawn_at,
            "withdrawn_reason_code": consent.withdrawn_reason_code,
            "supersedes_consent_reference": consent.supersedes_consent_reference,
        }

    # -- rendering ---------------------------------------------------------

    @staticmethod
    def _points_label(entry: ResultEntryMirror) -> Optional[str]:
        if entry.total_points_awarded is None:
            return None
        awarded = entry.total_points_awarded
        awarded_text = (
            str(int(awarded)) if float(awarded).is_integer() else f"{awarded:g}"
        )
        if entry.max_points is None:
            return f"{awarded_text} points"
        maximum = entry.max_points
        max_text = str(int(maximum)) if float(maximum).is_integer() else f"{maximum:g}"
        return f"{awarded_text} of {max_text} points"

    def _render(self, notice: Notice, roster: LearnerRosterMirror) -> tuple:
        entry = self._entry(notice.result_entry_reference, notice.result_entry_version_number)
        version_label = f"{notice.assignment_reference}-v{notice.assignment_version_number}"
        course_label = f"{roster.course_code} section {roster.section_code}"
        points = self._points_label(entry) if entry else None
        subject = (
            f"Your {roster.course_code} result for {notice.assignment_reference} "
            f"{notice.assignment_title} ({version_label})"
        )
        if notice.notice_type == "CORRECTION":
            subject = "Correction: " + subject
        body_parts = [
            f"Dear {roster.learner_display_name}, your result for {notice.assignment_reference} "
            f"{notice.assignment_title} ({version_label}) in {course_label}, "
            f"Summer 2026, is {notice.outcome_code}"
        ]
        if points:
            body_parts.append(f" — {points}")
        body_parts.append(f". Published {_local_long_date(notice.entry_published_at)}.")
        if notice.notice_type == "CORRECTION":
            body_parts.append(
                " This notice corrects the earlier notice for entry version "
                f"v{notice.superseded_result_entry_version_number}."
            )
        body_parts.append(f" {SCHOOL_NAME}.")
        return subject, "".join(body_parts)

    # ------------------------------------------------------------------
    # Upstream ingest
    # ------------------------------------------------------------------

    @tool
    def mirror_roster_version(
        self,
        learner_reference: str,
        learner_display_name: str,
        institutional_email: str,
        term_code: str,
        course_code: str,
        section_code: str,
        section_reference: str,
        enrollment_status: Literal["ACTIVE", "COMPLETED", "WITHDRAWN"],
        tutor_reference: str,
        roster_version_number: int,
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Mirror one RosterDesk roster version for a learner and term.

        The version must be newer than the governing mirror for that learner and term and
        its issue instant may not be later than the current clock. Replaying identical
        facts for an already-mirrored version is idempotent; contradicting facts are
        refused. On success the new mirror becomes governing and earlier mirrors keep
        their data with is_governing false.

        Args:
            learner_reference: RosterDesk learner reference, e.g. NS-2026-00417.
            learner_display_name: Learner name on the roster version.
            institutional_email: Institutional addr-spec, stored lowercase.
            term_code: Term code, e.g. 2026SUMMER.
            course_code: Course code, e.g. DATA-110-EN.
            section_code: Section code, e.g. 01.
            section_reference: Section identifier, e.g. DATA-110-EN-01.
            enrollment_status: ACTIVE, COMPLETED or WITHDRAWN.
            tutor_reference: Assigned tutor reference, e.g. TUT-2026-001.
            roster_version_number: RosterDesk version number, increasing per learner+term.
            issued_at: ISO 8601 instant RosterDesk issued the version, with UTC offset.

        Returns:
            The stored roster mirror with is_governing and idempotent_replay, or an
            error object whose code is ROSTER_VERSION_STALE, ROSTER_VERSION_CONFLICT,
            ROSTER_ISSUED_IN_FUTURE or INVALID_ARGUMENT.
        """
        text_fields = {
            "learner_reference": learner_reference,
            "learner_display_name": learner_display_name,
            "institutional_email": institutional_email,
            "term_code": term_code,
            "course_code": course_code,
            "section_code": section_code,
            "section_reference": section_reference,
            "tutor_reference": tutor_reference,
        }
        for name, value in text_fields.items():
            if not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
        if isinstance(roster_version_number, bool) or not isinstance(
            roster_version_number, int
        ):
            return _err(
                "INVALID_ARGUMENT", "roster_version_number must be an integer.",
                "roster_version_number",
            )
        if roster_version_number < 1:
            return _err(
                "INVALID_ARGUMENT", "roster_version_number must be at least 1.",
                "roster_version_number",
            )
        if enrollment_status not in ("ACTIVE", "COMPLETED", "WITHDRAWN"):
            return _err(
                "INVALID_ARGUMENT",
                "enrollment_status must be ACTIVE, COMPLETED or WITHDRAWN.",
                "enrollment_status",
            )
        try:
            issued = _parse_instant(issued_at, "issued_at")
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "issued_at")
        if issued > self._now:
            return _err(
                "ROSTER_ISSUED_IN_FUTURE",
                f"issued_at {_utc_str(issued)} is later than the current clock {self._now_text}.",
                "issued_at",
            )
        email = institutional_email.strip().lower()
        if email.count("@") != 1 or any(ch.isspace() for ch in email):
            return _err(
                "INVALID_ARGUMENT",
                "institutional_email must be a single addr-spec, e.g. learner@school.edu.",
                "institutional_email",
            )

        facts = {
            "learner_reference": learner_reference,
            "learner_display_name": learner_display_name,
            "institutional_email": email,
            "term_code": term_code,
            "course_code": course_code,
            "section_code": section_code,
            "section_reference": section_reference,
            "enrollment_status": enrollment_status,
            "tutor_reference": tutor_reference,
            "roster_version_number": roster_version_number,
            "issued_at": _utc_str(issued),
        }

        for mirror in self.config.roster_mirrors.values():
            if (
                mirror.learner_reference == learner_reference
                and mirror.term_code == term_code
                and mirror.roster_version_number == roster_version_number
            ):
                if all(getattr(mirror, key) == value for key, value in facts.items()):
                    view = self._roster_view(mirror)
                    view["idempotent_replay"] = True
                    return view
                return _err(
                    "ROSTER_VERSION_CONFLICT",
                    f"Roster version {roster_version_number} is already mirrored for "
                    f"{learner_reference} {term_code} with different facts; issue a new "
                    f"version instead of rewriting it.",
                    "roster_version_number",
                )

        governing = self._governing_roster(learner_reference, term_code)
        if governing is not None and roster_version_number <= governing.roster_version_number:
            return _err(
                "ROSTER_VERSION_STALE",
                f"Roster version {roster_version_number} is not newer than governing version "
                f"{governing.roster_version_number}.",
                "roster_version_number",
            )

        reference = f"RMR-{learner_reference}-v{roster_version_number}"
        if reference in self.config.roster_mirrors:
            counter = 2
            while f"{reference}-{counter}" in self.config.roster_mirrors:
                counter += 1
            reference = f"{reference}-{counter}"

        for mirror in self.config.roster_mirrors.values():
            if mirror.learner_reference == learner_reference and mirror.term_code == term_code:
                mirror.is_governing = False

        mirror = LearnerRosterMirror(
            roster_mirror_reference=reference,
            is_governing=True,
            mirrored_at=self._now_text,
            **facts,
        )
        self.config.roster_mirrors[reference] = mirror
        self._add_event(
            "ROSTER_MIRRORED",
            learner_reference,
            None,
            reference,
            f"version={roster_version_number} standing={enrollment_status}",
        )
        view = self._roster_view(mirror)
        view["idempotent_replay"] = False
        return view

    @tool
    def mirror_result_entry(
        self,
        result_entry_reference: str,
        version_number: int,
        learner_reference: str,
        assignment_reference: str,
        assignment_version_number: int,
        assignment_title: str,
        outcome_code: Literal["PASS", "FAIL", "INCOMPLETE"],
        source_decision_reference: str,
        published_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        total_points_awarded: Optional[float] = None,
        max_points: Optional[float] = None,
        entry_standing: Literal["CURRENT", "VOID"] = "CURRENT",
        supersedes_version_number: Optional[int] = None,
    ) -> dict:
        """Mirror one ResultBook gradebook-entry version so a notice can cite it.

        outcome_code is copied verbatim and never chosen here. published_at may be in the
        future; such an entry simply cannot be notified until the clock passes it. A
        supersedes_version_number must name a lower version already mirrored as CURRENT,
        which then becomes SUPERSEDED permanently. Replaying identical facts is
        idempotent; contradicting facts are refused.

        Args:
            result_entry_reference: ResultBook entry identity, e.g. GB-2026-00417-A3.
            version_number: Entry version number, starting at 1.
            learner_reference: Learner the entry belongs to.
            assignment_reference: Assignment identity, e.g. A3.
            assignment_version_number: Published assignment version number, e.g. 1.
            assignment_title: Assignment title as recorded by ResultBook.
            outcome_code: PASS, FAIL or INCOMPLETE, copied from ResultBook.
            source_decision_reference: GradingDesk decision reference cited by ResultBook.
            published_at: ISO 8601 publication instant with UTC offset.
            total_points_awarded: Points awarded when supplied, else omit or null.
            max_points: Maximum points when supplied, else omit or null.
            entry_standing: CURRENT or VOID as reported by ResultBook; defaults CURRENT.
            supersedes_version_number: Earlier version this entry replaces, if any.

        Returns:
            The stored mirror with entry_standing, superseded_versions and
            idempotent_replay, or an error object whose code is
            MIRROR_PREDECESSOR_MISSING, RESULT_ENTRY_CONFLICT, RESULT_ENTRY_INVALID or
            INVALID_ARGUMENT.
        """
        for name, value in {
            "result_entry_reference": result_entry_reference,
            "learner_reference": learner_reference,
            "assignment_reference": assignment_reference,
            "assignment_title": assignment_title,
            "source_decision_reference": source_decision_reference,
        }.items():
            if not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
        for name, value, minimum in (
            ("version_number", version_number, 1),
            ("assignment_version_number", assignment_version_number, 1),
        ):
            if isinstance(value, bool) or not isinstance(value, int):
                return _err("INVALID_ARGUMENT", f"{name} must be an integer.", name)
            if value < minimum:
                return _err("INVALID_ARGUMENT", f"{name} must be at least {minimum}.", name)
        if supersedes_version_number is not None:
            if isinstance(supersedes_version_number, bool) or not isinstance(
                supersedes_version_number, int
            ):
                return _err(
                    "INVALID_ARGUMENT",
                    "supersedes_version_number must be an integer or null.",
                    "supersedes_version_number",
                )
        for name, value in (
            ("total_points_awarded", total_points_awarded),
            ("max_points", max_points),
        ):
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                return _err("INVALID_ARGUMENT", f"{name} must be a number or null.", name)
            if value != value or value in (float("inf"), float("-inf")):
                return _err("INVALID_ARGUMENT", f"{name} must be finite.", name)
            if value < 0:
                return _err("INVALID_ARGUMENT", f"{name} must not be negative.", name)
        if outcome_code not in RESULT_CODES:
            return _err(
                "INVALID_ARGUMENT",
                "outcome_code must be PASS, FAIL or INCOMPLETE.",
                "outcome_code",
            )
        if entry_standing not in ("CURRENT", "VOID"):
            return _err(
                "INVALID_ARGUMENT",
                "entry_standing must be CURRENT or VOID; SUPERSEDED is derived locally.",
                "entry_standing",
            )
        try:
            published = _parse_instant(published_at, "published_at")
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "published_at")

        facts = {
            "result_entry_reference": result_entry_reference,
            "version_number": version_number,
            "learner_reference": learner_reference,
            "assignment_reference": assignment_reference,
            "assignment_version_number": assignment_version_number,
            "assignment_title": assignment_title,
            "outcome_code": outcome_code,
            "total_points_awarded": None if total_points_awarded is None else float(total_points_awarded),
            "max_points": None if max_points is None else float(max_points),
            "supersedes_version_number": supersedes_version_number,
            "source_decision_reference": source_decision_reference,
            "published_at": _utc_str(published),
        }

        key = self._entry_key(result_entry_reference, version_number)
        existing = self.config.result_entries.get(key)
        if existing is not None:
            same = all(getattr(existing, name) == value for name, value in facts.items())
            if same:
                view = self._entry_view(existing)
                view["superseded_versions"] = []
                view["idempotent_replay"] = True
                return view
            return _err(
                "RESULT_ENTRY_CONFLICT",
                f"{result_entry_reference} version {version_number} is already mirrored with "
                f"different facts; publish a new version in ResultBook instead of rewriting it.",
                "version_number",
            )

        predecessor = None
        if supersedes_version_number is not None:
            if supersedes_version_number >= version_number:
                return _err(
                    "INVALID_ARGUMENT",
                    f"supersedes_version_number {supersedes_version_number} must be lower than "
                    f"version_number {version_number}.",
                    "supersedes_version_number",
                )
            predecessor = self._entry(result_entry_reference, supersedes_version_number)
            if predecessor is None or predecessor.entry_standing != "CURRENT":
                return _err(
                    "MIRROR_PREDECESSOR_MISSING",
                    f"Version {version_number} supersedes version {supersedes_version_number}, "
                    f"which is not mirrored as CURRENT for this entry.",
                    "supersedes_version_number",
                )

        entry = ResultEntryMirror(
            entry_standing=entry_standing,
            mirrored_at=self._now_text,
            **facts,
        )
        self.config.result_entries[key] = entry
        superseded = []
        if predecessor is not None:
            predecessor.entry_standing = "SUPERSEDED"
            superseded.append(predecessor.version_number)
        self._add_event(
            "RESULT_ENTRY_MIRRORED",
            learner_reference,
            None,
            f"{result_entry_reference}#v{version_number}",
            f"version={version_number} standing={entry_standing}",
        )
        view = self._entry_view(entry)
        view["superseded_versions"] = superseded
        view["idempotent_replay"] = False
        return view

    # ------------------------------------------------------------------
    # Channels and consent
    # ------------------------------------------------------------------

    def _next_local_number(self, rows, prefix: str) -> int:
        best = 0
        for key in rows:
            number = self._trailing_int(key, prefix)
            if number is not None and number > best:
                best = number
        return best + 1

    @staticmethod
    def _normalize_email(value: str) -> str:
        return value.strip().lower()

    @staticmethod
    def _valid_email(value: str) -> bool:
        if value.count("@") != 1:
            return False
        local, _, domain = value.partition("@")
        return bool(local) and bool(domain) and not any(ch.isspace() for ch in value)

    @staticmethod
    def _valid_e164(value: str) -> bool:
        if not value.startswith("+"):
            return False
        digits = value[1:]
        return digits.isdigit() and 8 <= len(digits) <= 15

    @tool
    def register_notice_channel(
        self,
        learner_reference: str,
        channel_type: Literal["EMAIL", "SMS"],
        destination: str,
        destination_source: Literal["ROSTER_INSTITUTIONAL_EMAIL", "LEARNER_SUPPLIED"],
        evidence_reference: str,
    ) -> dict:
        """Record a learner-owned destination that a notice may be sent to.

        A governing roster mirror must exist for the learner. EMAIL destinations must be an
        addr-spec and are stored lowercase; SMS destinations must be E.164. A
        ROSTER_INSTITUTIONAL_EMAIL destination must equal the governing roster's
        institutional email. Registering a new destination for a channel type retires the
        learner's previous ACTIVE channel of that type without carrying its consent, so new
        consent is required before sending.

        Args:
            learner_reference: Learner who owns the destination, e.g. NS-2026-00417.
            channel_type: EMAIL or SMS.
            destination: Addr-spec for EMAIL or E.164 number such as +12035550142 for SMS.
            destination_source: ROSTER_INSTITUTIONAL_EMAIL or LEARNER_SUPPLIED.
            evidence_reference: Evidence holding the destination, e.g. ENR-2026-00417.

        Returns:
            The registered channel plus retired_channels, or an error object whose code is
            LEARNER_NOT_MIRRORED, DESTINATION_CONTRADICTS_ROSTER or INVALID_ARGUMENT.
        """
        if not isinstance(learner_reference, str) or not isinstance(evidence_reference, str):
            return _err(
                "INVALID_ARGUMENT",
                "learner_reference and evidence_reference must be strings.",
                "learner_reference",
            )
        if not isinstance(destination, str) or not destination.strip():
            return _err("INVALID_ARGUMENT", "destination must be a non-empty string.", "destination")
        if channel_type not in CHANNEL_TYPES:
            return _err("INVALID_ARGUMENT", "channel_type must be EMAIL or SMS.", "channel_type")
        if destination_source not in ("ROSTER_INSTITUTIONAL_EMAIL", "LEARNER_SUPPLIED"):
            return _err(
                "INVALID_ARGUMENT",
                "destination_source must be ROSTER_INSTITUTIONAL_EMAIL or LEARNER_SUPPLIED.",
                "destination_source",
            )
        governing = self._governing_roster(learner_reference)
        if governing is None:
            return _err(
                "LEARNER_NOT_MIRRORED",
                f"No roster mirror exists for learner {learner_reference}; mirror the roster "
                f"version before registering a channel.",
                "learner_reference",
            )
        if channel_type == "EMAIL":
            normalized = self._normalize_email(destination)
            if not self._valid_email(normalized):
                return _err(
                    "INVALID_ARGUMENT",
                    "destination must be a single email addr-spec for an EMAIL channel.",
                    "destination",
                )
        else:
            normalized = destination.strip()
            if not self._valid_e164(normalized):
                return _err(
                    "INVALID_ARGUMENT",
                    "destination must be an E.164 number such as +12035550142 for an SMS channel.",
                    "destination",
                )
        if destination_source == "ROSTER_INSTITUTIONAL_EMAIL":
            if normalized != governing.institutional_email:
                return _err(
                    "DESTINATION_CONTRADICTS_ROSTER",
                    f"Destination {normalized} does not match the governing roster institutional "
                    f"email {governing.institutional_email}; use LEARNER_SUPPLIED with written "
                    f"evidence for a different address.",
                    "destination",
                )

        for channel in self._channels_for(learner_reference, channel_type):
            if channel.channel_status == "ACTIVE" and channel.destination == normalized:
                return {
                    "channel": self._channel_view(channel),
                    "retired_channels": [],
                    "already_registered": True,
                }

        now = self._now_text
        retired = []
        for channel in self._channels_for(learner_reference, channel_type):
            if channel.channel_status == "ACTIVE":
                channel.channel_status = "RETIRED"
                channel.retired_at = now
                channel.retirement_reason_code = "REPLACED_BY_NEW_DESTINATION"
                retired.append(self._channel_view(channel))
                self._add_event(
                    "CHANNEL_RETIRED",
                    learner_reference,
                    None,
                    channel.channel_reference,
                    "reason=REPLACED_BY_NEW_DESTINATION",
                )

        prefix = f"CH-{learner_reference}-{channel_type}-"
        reference = f"{prefix}{self._next_local_number(self.config.channels, prefix)}"
        channel = NoticeChannel(
            channel_reference=reference,
            learner_reference=learner_reference,
            channel_type=channel_type,
            destination=normalized,
            destination_source=destination_source,
            channel_status="ACTIVE",
            evidence_reference=evidence_reference,
            recorded_at=now,
            retired_at=None,
            retirement_reason_code=None,
        )
        self.config.channels[reference] = channel
        self._add_event(
            "CHANNEL_REGISTERED",
            learner_reference,
            None,
            reference,
            f"type={channel_type} source={destination_source}",
        )
        return {
            "channel": self._channel_view(channel),
            "retired_channels": retired,
            "already_registered": False,
        }

    @tool
    def record_notice_consent(
        self,
        learner_reference: str,
        channel_type: Literal["EMAIL", "SMS"],
        consented_destination: str,
        consent_source: Literal[
            "LEARNER_SIGNED_REQUEST", "ENROLMENT_FORM", "WRITTEN_INSTRUCTION"
        ],
        evidence_reference: str,
        consented_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record the learner's consent bound to one exact channel destination.

        Consent is the only evidence that authorises a send and never travels with a changed
        destination. An ACTIVE channel of the channel type must exist for the learner and
        hold exactly this destination. Any earlier ACTIVE consent for the same learner and
        channel type becomes WITHDRAWN with reason PREFERS_OTHER_CHANNEL.

        Args:
            learner_reference: Learner giving consent, e.g. NS-2026-00417.
            channel_type: EMAIL or SMS.
            consented_destination: Exact destination consented to; must equal the learner's
                ACTIVE channel destination for this channel type.
            consent_source: LEARNER_SIGNED_REQUEST, ENROLMENT_FORM or WRITTEN_INSTRUCTION.
            evidence_reference: Reference to the signed or written consent evidence.
            consented_at: ISO 8601 instant the learner gave consent, with UTC offset; not
                later than the current clock.

        Returns:
            The new consent plus superseded_consents, or an error object whose code is
            DESTINATION_MISMATCH, CONSENT_ALREADY_ACTIVE or INVALID_ARGUMENT.
        """
        if not isinstance(learner_reference, str) or not isinstance(evidence_reference, str):
            return _err(
                "INVALID_ARGUMENT",
                "learner_reference and evidence_reference must be strings.",
                "learner_reference",
            )
        if channel_type not in CHANNEL_TYPES:
            return _err("INVALID_ARGUMENT", "channel_type must be EMAIL or SMS.", "channel_type")
        if consent_source not in CONSENT_SOURCES:
            return _err(
                "INVALID_ARGUMENT",
                "consent_source must be LEARNER_SIGNED_REQUEST, ENROLMENT_FORM or "
                "WRITTEN_INSTRUCTION.",
                "consent_source",
            )
        if not isinstance(consented_destination, str) or not consented_destination.strip():
            return _err(
                "INVALID_ARGUMENT",
                "consented_destination must be a non-empty string.",
                "consented_destination",
            )
        try:
            consented = _parse_instant(consented_at, "consented_at")
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "consented_at")
        if consented > self._now:
            return _err(
                "INVALID_ARGUMENT",
                f"consented_at {_utc_str(consented)} is later than the current clock "
                f"{self._now_text}.",
                "consented_at",
            )
        normalized = (
            self._normalize_email(consented_destination)
            if channel_type == "EMAIL"
            else consented_destination.strip()
        )
        channel = self._active_channel(learner_reference, channel_type)
        if channel is None or channel.destination != normalized:
            held = channel.destination if channel else "none"
            return _err(
                "DESTINATION_MISMATCH",
                f"No ACTIVE {channel_type} channel holds destination {normalized} "
                f"(current ACTIVE destination: {held}); register the channel first.",
                "consented_destination",
            )
        existing = self._active_consent(learner_reference, channel_type, normalized)
        if existing is not None:
            return _err(
                "CONSENT_ALREADY_ACTIVE",
                f"Consent {existing.consent_reference} is already ACTIVE for "
                f"{normalized}.",
                "consented_destination",
            )

        now = self._now_text
        superseded_rows = []
        previous = None
        for consent in self.config.consents.values():
            if (
                consent.learner_reference == learner_reference
                and consent.channel_type == channel_type
                and consent.consent_status == "ACTIVE"
            ):
                previous = consent
        if previous is not None:
            previous.consent_status = "WITHDRAWN"
            previous.withdrawn_at = now
            previous.withdrawn_reason_code = "PREFERS_OTHER_CHANNEL"
            superseded_rows.append(self._consent_view(previous))
            self._add_event(
                "CONSENT_WITHDRAWN",
                learner_reference,
                None,
                previous.consent_reference,
                "reason=PREFERS_OTHER_CHANNEL",
            )

        prefix = f"CNS-{learner_reference}-{channel_type}-"
        reference = f"{prefix}{self._next_local_number(self.config.consents, prefix)}"
        consent = NoticeConsent(
            consent_reference=reference,
            learner_reference=learner_reference,
            channel_type=channel_type,
            consented_destination=normalized,
            consent_source=consent_source,
            evidence_reference=evidence_reference,
            consented_at=_utc_str(consented),
            consent_status="ACTIVE",
            withdrawn_at=None,
            withdrawn_reason_code=None,
            supersedes_consent_reference=(
                previous.consent_reference if previous is not None else None
            ),
        )
        self.config.consents[reference] = consent
        self._add_event(
            "CONSENT_RECORDED",
            learner_reference,
            None,
            reference,
            f"type={channel_type} destination={normalized}",
        )
        return {
            "consent": self._consent_view(consent),
            "superseded_consents": superseded_rows,
        }

    @tool
    def withdraw_notice_consent(
        self,
        learner_reference: str,
        withdrawn_reason_code: Literal[
            "LEARNER_REQUEST", "CHANNEL_CLOSED", "PREFERS_OTHER_CHANNEL"
        ],
        channel_type: Optional[Literal["EMAIL", "SMS"]] = None,
    ) -> dict:
        """Withdraw the learner's consent for one channel type or for every channel type.

        New submits and resends on a withdrawn channel are blocked, while notices already
        delivered stay readable in the learner's own read. When channel_type is supplied the
        learner's ACTIVE channel of that type is also retired with reason CONSENT_WITHDRAWN.
        Existing notices, attempts and receipts are untouched.

        Args:
            learner_reference: Learner whose consent is withdrawn, e.g. NS-2026-00417.
            withdrawn_reason_code: LEARNER_REQUEST, CHANNEL_CLOSED or PREFERS_OTHER_CHANNEL.
            channel_type: EMAIL or SMS to withdraw only that channel; omit for all channels.

        Returns:
            withdrawn_consents and retired_channels, or an error object whose code is
            NO_ACTIVE_CONSENT or INVALID_ARGUMENT.
        """
        if not isinstance(learner_reference, str):
            return _err("INVALID_ARGUMENT", "learner_reference must be a string.", "learner_reference")
        if withdrawn_reason_code not in WITHDRAWAL_REASONS:
            return _err(
                "INVALID_ARGUMENT",
                "withdrawn_reason_code must be LEARNER_REQUEST, CHANNEL_CLOSED or "
                "PREFERS_OTHER_CHANNEL.",
                "withdrawn_reason_code",
            )
        if channel_type is not None and channel_type not in CHANNEL_TYPES:
            return _err("INVALID_ARGUMENT", "channel_type must be EMAIL or SMS.", "channel_type")

        targets = [
            consent
            for consent in self.config.consents.values()
            if consent.learner_reference == learner_reference
            and consent.consent_status == "ACTIVE"
            and (channel_type is None or consent.channel_type == channel_type)
        ]
        targets.sort(key=lambda c: c.consent_reference)
        if not targets:
            scope = channel_type or "any channel"
            return _err(
                "NO_ACTIVE_CONSENT",
                f"No ACTIVE consent exists for learner {learner_reference} on {scope}.",
                "channel_type",
            )

        now = self._now_text
        withdrawn = []
        for consent in targets:
            consent.consent_status = "WITHDRAWN"
            consent.withdrawn_at = now
            consent.withdrawn_reason_code = withdrawn_reason_code
            withdrawn.append(self._consent_view(consent))
            self._add_event(
                "CONSENT_WITHDRAWN",
                learner_reference,
                None,
                consent.consent_reference,
                f"reason={withdrawn_reason_code}",
            )

        retired = []
        if channel_type is not None:
            for channel in self._channels_for(learner_reference, channel_type):
                if channel.channel_status == "ACTIVE":
                    channel.channel_status = "RETIRED"
                    channel.retired_at = now
                    channel.retirement_reason_code = "CONSENT_WITHDRAWN"
                    retired.append(self._channel_view(channel))
                    self._add_event(
                        "CHANNEL_RETIRED",
                        learner_reference,
                        None,
                        channel.channel_reference,
                        "reason=CONSENT_WITHDRAWN",
                    )
        return {
            "learner_reference": learner_reference,
            "withdrawn_consents": withdrawn,
            "retired_channels": retired,
        }

    @tool
    def get_learner_notice_profile(self, learner_reference: str) -> dict:
        """Read everything NoticeDesk holds about one learner.

        Pure read for the course office: the governing roster mirror with superseded mirrors,
        every mirrored result entry with its standing, all channels and consent rows, and the
        learner's notice summaries. Use it to confirm eligibility before drafting a notice.

        Args:
            learner_reference: Learner to inspect, e.g. NS-2026-00417.

        Returns:
            learner_reference with governing_roster, roster_history, result_entries,
            channels, consents and notices, or an error object whose code is
            LEARNER_NOT_MIRRORED.
        """
        if not isinstance(learner_reference, str):
            return _err("INVALID_ARGUMENT", "learner_reference must be a string.", "learner_reference")
        if not self._learner_known(learner_reference):
            return _err(
                "LEARNER_NOT_MIRRORED",
                f"No roster mirror exists for learner {learner_reference}.",
                "learner_reference",
            )
        governing = self._governing_roster(learner_reference)
        history = [
            mirror
            for mirror in self.config.roster_mirrors.values()
            if mirror.learner_reference == learner_reference and not mirror.is_governing
        ]
        history.sort(key=lambda m: m.roster_version_number, reverse=True)
        entries = [
            entry
            for entry in self.config.result_entries.values()
            if entry.learner_reference == learner_reference
        ]
        entries.sort(key=lambda e: (e.result_entry_reference, e.version_number))
        channels = self._channels_for(learner_reference)
        channels.sort(key=lambda c: (0 if c.channel_status == "ACTIVE" else 1, c.channel_reference))
        consents = [
            consent
            for consent in self.config.consents.values()
            if consent.learner_reference == learner_reference
        ]
        consents.sort(key=lambda c: c.consent_reference)
        notices = [
            notice
            for notice in self.config.notices.values()
            if notice.learner_reference == learner_reference
        ]
        notices.sort(key=lambda n: (n.created_at, n.notice_reference))
        return {
            "learner_reference": learner_reference,
            "governing_roster": self._roster_view(governing) if governing else None,
            "roster_history": [self._roster_view(mirror) for mirror in history],
            "result_entries": [self._entry_view(entry) for entry in entries],
            "channels": [self._channel_view(channel) for channel in channels],
            "consents": [self._consent_view(consent) for consent in consents],
            "notices": [self._notice_summary(notice) for notice in notices],
        }

    @staticmethod
    def _page_bounds(page_size: Optional[int], cursor: Optional[str], default: int, maximum: int):
        if page_size is None:
            size = default
        else:
            if isinstance(page_size, bool) or not isinstance(page_size, int):
                return None, None, _err("INVALID_ARGUMENT", "page_size must be an integer.", "page_size")
            if page_size < 1 or page_size > maximum:
                return None, None, _err(
                    "INVALID_ARGUMENT",
                    f"page_size must be between 1 and {maximum}.",
                    "page_size",
                )
            size = page_size
        start = 0
        if cursor is not None:
            if not isinstance(cursor, str) or not cursor.startswith("offset:"):
                return None, None, _err(
                    "INVALID_ARGUMENT", "cursor must be a next_cursor value from a previous call.", "cursor"
                )
            suffix = cursor[len("offset:"):]
            if not suffix.isdigit():
                return None, None, _err(
                    "INVALID_ARGUMENT", "cursor must be a next_cursor value from a previous call.", "cursor"
                )
            start = int(suffix)
        return start, size, None

    @tool
    def list_mirrored_learners(
        self,
        term_code: Optional[str] = None,
        section_reference: Optional[str] = None,
        enrollment_status: Optional[Literal["ACTIVE", "COMPLETED", "WITHDRAWN"]] = None,
        learner_reference_contains: Optional[str] = None,
        page_size: Optional[int] = 20,
        cursor: Optional[str] = None,
    ) -> dict:
        """List learners whose roster version has been mirrored into NoticeDesk.

        Pure read over governing roster mirrors, newest mirrored first, so the operator can
        open the right profile or learner read without guessing a reference.

        Args:
            term_code: Optional term filter, e.g. 2026SUMMER.
            section_reference: Optional section filter, e.g. DATA-110-EN-01.
            enrollment_status: Optional filter: ACTIVE, COMPLETED or WITHDRAWN.
            learner_reference_contains: Case-insensitive substring on learner reference.
            page_size: Rows per page, 1-100; defaults to 20.
            cursor: Opaque next_cursor from a previous call.

        Returns:
            items, page_size and next_cursor; each item carries the learner reference, name,
            term, section, enrollment status, tutor reference and governing roster version.
        """
        if enrollment_status is not None and enrollment_status not in (
            "ACTIVE",
            "COMPLETED",
            "WITHDRAWN",
        ):
            return _err(
                "INVALID_ARGUMENT",
                "enrollment_status must be ACTIVE, COMPLETED or WITHDRAWN.",
                "enrollment_status",
            )
        for name, value in (
            ("term_code", term_code),
            ("section_reference", section_reference),
            ("learner_reference_contains", learner_reference_contains),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
        start, size, failure = self._page_bounds(page_size, cursor, 20, 100)
        if failure is not None:
            return failure
        rows = [
            mirror
            for mirror in self.config.roster_mirrors.values()
            if mirror.is_governing
            and (term_code is None or mirror.term_code == term_code)
            and (section_reference is None or mirror.section_reference == section_reference)
            and (enrollment_status is None or mirror.enrollment_status == enrollment_status)
            and (
                learner_reference_contains is None
                or learner_reference_contains.lower() in mirror.learner_reference.lower()
            )
        ]
        rows.sort(key=lambda m: (m.mirrored_at, m.roster_mirror_reference), reverse=True)
        window = rows[start : start + size]
        next_cursor = f"offset:{start + size}" if start + size < len(rows) else None
        return {
            "items": [
                {
                    "learner_reference": mirror.learner_reference,
                    "learner_display_name": mirror.learner_display_name,
                    "term_code": mirror.term_code,
                    "section_reference": mirror.section_reference,
                    "enrollment_status": mirror.enrollment_status,
                    "tutor_reference": mirror.tutor_reference,
                    "roster_version_number": mirror.roster_version_number,
                }
                for mirror in window
            ],
            "page_size": size,
            "next_cursor": next_cursor,
        }

    # ------------------------------------------------------------------
    # Notice lifecycle
    # ------------------------------------------------------------------

    def _duplicate_result_notice(
        self, learner_reference: str, assignment_reference: str, entry_reference: str,
        version_number: int, notice_type: str, ignore_reference: Optional[str] = None,
    ) -> Optional[Notice]:
        for notice in self.config.notices.values():
            if notice.notice_reference == ignore_reference:
                continue
            if notice.status == "VOID":
                continue
            if (
                notice.learner_reference == learner_reference
                and notice.assignment_reference == assignment_reference
                and notice.result_entry_reference == entry_reference
                and notice.result_entry_version_number == version_number
                and notice.notice_type == notice_type
            ):
                return notice
        return None

    def _correctable_notice(
        self, learner_reference: str, assignment_reference: str,
        pinned_version: int, reference: str,
    ) -> Optional[Notice]:
        notice = self.config.notices.get(reference)
        if notice is None or notice.status == "VOID":
            return None
        if notice.learner_reference != learner_reference:
            return None
        if notice.assignment_reference != assignment_reference:
            return None
        if notice.result_entry_version_number >= pinned_version:
            return None
        return notice

    @tool
    def create_notice_draft(
        self,
        result_entry_reference: str,
        result_entry_version_number: int,
        notice_type: Literal["RESULT", "CORRECTION"],
        channel_reference: str,
        template_code: Optional[Literal["RESULT_NOTICE_V1", "CORRECTION_NOTICE_V1"]] = None,
        corrected_notice_reference: Optional[str] = None,
        personal_note: Optional[str] = None,
    ) -> dict:
        """Create a DRAFT notice pinned to one exact mirrored result-entry version.

        The pinned version must be mirrored and CURRENT, the learner's governing enrollment
        ACTIVE or COMPLETED, and the channel an ACTIVE channel of that learner. Subject and
        body are rendered from the template using the mirrored result facts; the body never
        carries tutor feedback. A RESULT draft is refused when a non-void RESULT notice already
        exists for the same learner, assignment and entry version. A CORRECTION draft must name
        an earlier non-void notice of the same learner and assignment on a lower entry version.

        Args:
            result_entry_reference: Mirrored ResultBook entry reference to pin.
            result_entry_version_number: Version of that entry; must currently be CURRENT.
            notice_type: RESULT or CORRECTION.
            channel_reference: ACTIVE learner channel to send through.
            template_code: RESULT_NOTICE_V1 or CORRECTION_NOTICE_V1; defaults to the template
                matching notice_type.
            corrected_notice_reference: For CORRECTION, the earlier non-void notice corrected.
            personal_note: Optional short note appended to the body, max 500 characters.

        Returns:
            The DRAFT notice with its rendered subject and body, or an error object whose code
            is RESULT_ENTRY_NOT_MIRRORED, RESULT_ENTRY_SUPERSEDED, RESULT_ENTRY_VOID,
            ENROLMENT_NOT_ACTIVE, CHANNEL_RETIRED, DUPLICATE_NOTICE,
            CORRECTION_WITHOUT_PRIOR_VERSION, TEMPLATE_MISMATCH or INVALID_ARGUMENT.
        """
        for name, value in (
            ("result_entry_reference", result_entry_reference),
            ("channel_reference", channel_reference),
        ):
            if not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
        if isinstance(result_entry_version_number, bool) or not isinstance(
            result_entry_version_number, int
        ):
            return _err(
                "INVALID_ARGUMENT",
                "result_entry_version_number must be an integer.",
                "result_entry_version_number",
            )
        if notice_type not in NOTICE_TYPES:
            return _err("INVALID_ARGUMENT", "notice_type must be RESULT or CORRECTION.", "notice_type")
        expected_template = "RESULT_NOTICE_V1" if notice_type == "RESULT" else "CORRECTION_NOTICE_V1"
        if template_code is None:
            template = expected_template
        elif template_code not in TEMPLATES:
            return _err(
                "INVALID_ARGUMENT",
                "template_code must be RESULT_NOTICE_V1 or CORRECTION_NOTICE_V1.",
                "template_code",
            )
        elif template_code != expected_template:
            return _err(
                "TEMPLATE_MISMATCH",
                f"A {notice_type} notice must use {expected_template}.",
                "template_code",
            )
        else:
            template = template_code
        if personal_note is not None:
            if not isinstance(personal_note, str):
                return _err("INVALID_ARGUMENT", "personal_note must be a string.", "personal_note")
            if len(personal_note) > 500:
                return _err(
                    "INVALID_ARGUMENT", "personal_note must be 500 characters or fewer.", "personal_note"
                )
            personal_note = personal_note.strip() or None

        entry = self._entry(result_entry_reference, result_entry_version_number)
        if entry is None:
            return _err(
                "RESULT_ENTRY_NOT_MIRRORED",
                f"{result_entry_reference} version {result_entry_version_number} is not mirrored; "
                f"mirror the ResultBook entry version first.",
                "result_entry_version_number",
            )
        if entry.entry_standing == "SUPERSEDED":
            return _err(
                "RESULT_ENTRY_SUPERSEDED",
                f"{result_entry_reference} version {result_entry_version_number} is SUPERSEDED; "
                f"pin the CURRENT version instead.",
                "result_entry_version_number",
            )
        if entry.entry_standing == "VOID":
            return _err(
                "RESULT_ENTRY_VOID",
                f"{result_entry_reference} version {result_entry_version_number} is VOID; "
                f"pin a CURRENT version instead.",
                "result_entry_version_number",
            )
        roster = self._governing_roster(entry.learner_reference)
        if roster is None or roster.enrollment_status not in ("ACTIVE", "COMPLETED"):
            return _err(
                "ENROLMENT_NOT_ACTIVE",
                f"The governing roster for {entry.learner_reference} does not show ACTIVE or "
                f"COMPLETED enrollment.",
                "result_entry_reference",
            )
        channel = self.config.channels.get(channel_reference)
        if channel is None or channel.learner_reference != entry.learner_reference:
            return _err(
                "CHANNEL_NOT_FOUND",
                f"No channel {channel_reference} belongs to learner {entry.learner_reference}.",
                "channel_reference",
            )
        if channel.channel_status != "ACTIVE":
            return _err(
                "CHANNEL_RETIRED",
                f"Channel {channel_reference} is RETIRED; register an ACTIVE channel first.",
                "channel_reference",
            )

        duplicate = self._duplicate_result_notice(
            entry.learner_reference,
            entry.assignment_reference,
            entry.result_entry_reference,
            entry.version_number,
            notice_type,
        )
        if duplicate is not None:
            return _err(
                "DUPLICATE_NOTICE",
                f"Notice {duplicate.notice_reference} already covers {notice_type} for "
                f"{entry.result_entry_reference} version {entry.version_number}; void it before "
                f"drafting a replacement.",
                "result_entry_reference",
            )

        corrected = None
        if notice_type == "CORRECTION":
            if not isinstance(corrected_notice_reference, str) or not corrected_notice_reference:
                return _err(
                    "CORRECTION_WITHOUT_PRIOR_VERSION",
                    "A CORRECTION notice requires an earlier non-void notice on a lower entry "
                    "version for this learner and assignment.",
                    "corrected_notice_reference",
                )
            corrected = self._correctable_notice(
                entry.learner_reference,
                entry.assignment_reference,
                entry.version_number,
                corrected_notice_reference,
            )
            if corrected is None:
                return _err(
                    "CORRECTION_WITHOUT_PRIOR_VERSION",
                    f"Notice {corrected_notice_reference} is not an earlier non-void notice on a "
                    f"lower entry version for {entry.learner_reference} "
                    f"{entry.assignment_reference}; use a RESULT notice instead.",
                    "corrected_notice_reference",
                )
        elif corrected_notice_reference is not None:
            return _err(
                "INVALID_ARGUMENT",
                "corrected_notice_reference applies only to a CORRECTION notice.",
                "corrected_notice_reference",
            )

        reference = self._alloc("notice_seq", self.config.notices, "NTC-2026-", "NTC-2026-{:04d}")
        notice = Notice(
            notice_reference=reference,
            notice_type=notice_type,
            status="DRAFT",
            learner_reference=entry.learner_reference,
            assignment_reference=entry.assignment_reference,
            assignment_version_number=entry.assignment_version_number,
            assignment_title=entry.assignment_title,
            result_entry_reference=entry.result_entry_reference,
            result_entry_version_number=entry.version_number,
            outcome_code=entry.outcome_code,
            entry_published_at=entry.published_at,
            template_code=template,
            subject="",
            body="",
            personal_note=personal_note,
            chosen_channel_reference=channel.channel_reference,
            chosen_destination=channel.destination,
            consent_reference_used=None,
            roster_version_cited=None,
            corrected_notice_reference=(corrected.notice_reference if corrected else None),
            superseded_result_entry_reference=(
                corrected.result_entry_reference if corrected else None
            ),
            superseded_result_entry_version_number=(
                corrected.result_entry_version_number if corrected else None
            ),
            created_at=self._now_text,
        )
        subject, body = self._render(notice, roster)
        notice.subject = subject
        notice.body = body
        self.config.notices[reference] = notice
        self._add_event(
            "NOTICE_DRAFTED",
            notice.learner_reference,
            reference,
            reference,
            f"type={notice_type} entry_version={entry.version_number}",
        )
        return self._notice_view(notice)

    @tool
    def update_notice_draft(
        self,
        notice_reference: str,
        result_entry_version_number: Optional[int] = None,
        channel_reference: Optional[str] = None,
        subject: Optional[str] = None,
        body: Optional[str] = None,
        personal_note: Optional[str] = None,
    ) -> dict:
        """Amend an unsent DRAFT notice, including re-pinning it to a CURRENT entry version.

        Only DRAFT notices can be amended; submitted, delivered and void notices are frozen.
        Re-pinning re-copies the outcome, assignment and publication facts from the newly
        pinned CURRENT version and re-renders subject and body unless the caller supplies
        them. A supplied subject and body are stored verbatim after length validation. The
        duplicate rule is re-checked for the resulting basis, ignoring void notices and this
        draft.

        Args:
            notice_reference: Draft notice to amend, e.g. NTC-2026-0001.
            result_entry_version_number: Re-pin to this version of the same entry; must be
                CURRENT.
            channel_reference: Switch to this ACTIVE channel of the notice's learner.
            subject: Replacement subject line, max 200 characters.
            body: Replacement body, max 2000 characters; never tutor feedback.
            personal_note: Replacement note, max 500 characters; an empty string clears it.

        Returns:
            The updated DRAFT with its pinned version and content, or an error object whose
            code is NOTICE_NOT_FOUND, NOTICE_CONTENT_FROZEN, RESULT_ENTRY_SUPERSEDED,
            RESULT_ENTRY_VOID, RESULT_ENTRY_NOT_MIRRORED, CHANNEL_RETIRED, DUPLICATE_NOTICE,
            CORRECTION_WITHOUT_PRIOR_VERSION or INVALID_ARGUMENT.
        """
        if not isinstance(notice_reference, str):
            return _err("INVALID_ARGUMENT", "notice_reference must be a string.", "notice_reference")
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _err(
                "NOTICE_NOT_FOUND", f"No notice {notice_reference} exists.", "notice_reference"
            )
        if notice.status != "DRAFT":
            return _err(
                "NOTICE_CONTENT_FROZEN",
                f"Only DRAFT notices can be amended; {notice_reference} is "
                f"{self._derive_status(notice)}.",
                "notice_reference",
            )
        if result_entry_version_number is not None and (
            isinstance(result_entry_version_number, bool)
            or not isinstance(result_entry_version_number, int)
        ):
            return _err(
                "INVALID_ARGUMENT",
                "result_entry_version_number must be an integer.",
                "result_entry_version_number",
            )
        for name, value, limit in (
            ("subject", subject, 200),
            ("body", body, 2000),
            ("personal_note", personal_note, 500),
        ):
            if value is None:
                continue
            if not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
            if len(value) > limit:
                return _err(
                    "INVALID_ARGUMENT", f"{name} must be {limit} characters or fewer.", name
                )
        if channel_reference is not None and not isinstance(channel_reference, str):
            return _err("INVALID_ARGUMENT", "channel_reference must be a string.", "channel_reference")

        roster = self._governing_roster(notice.learner_reference)
        if roster is None:
            return _err(
                "LEARNER_NOT_MIRRORED",
                f"No roster mirror exists for learner {notice.learner_reference}.",
                "notice_reference",
            )

        repinned = False
        if result_entry_version_number is not None:
            entry = self._entry(notice.result_entry_reference, result_entry_version_number)
            if entry is None:
                return _err(
                    "RESULT_ENTRY_NOT_MIRRORED",
                    f"{notice.result_entry_reference} version {result_entry_version_number} is "
                    f"not mirrored.",
                    "result_entry_version_number",
                )
            if entry.entry_standing != "CURRENT":
                return _err(
                    f"RESULT_ENTRY_{entry.entry_standing}",
                    f"{notice.result_entry_reference} version {result_entry_version_number} is "
                    f"{entry.entry_standing}; a draft may cite only a CURRENT version.",
                    "result_entry_version_number",
                )
            if entry.learner_reference != notice.learner_reference:
                return _err(
                    "INVALID_ARGUMENT",
                    "The pinned entry belongs to a different learner.",
                    "result_entry_version_number",
                )
            notice.result_entry_version_number = entry.version_number
            notice.outcome_code = entry.outcome_code
            notice.assignment_version_number = entry.assignment_version_number
            notice.assignment_title = entry.assignment_title
            notice.entry_published_at = entry.published_at
            repinned = True

        duplicate = self._duplicate_result_notice(
            notice.learner_reference,
            notice.assignment_reference,
            notice.result_entry_reference,
            notice.result_entry_version_number,
            notice.notice_type,
            ignore_reference=notice.notice_reference,
        )
        if duplicate is not None:
            return _err(
                "DUPLICATE_NOTICE",
                f"Notice {duplicate.notice_reference} already covers {notice.notice_type} for "
                f"{notice.result_entry_reference} version "
                f"{notice.result_entry_version_number}.",
                "result_entry_version_number",
            )

        if notice.notice_type == "CORRECTION":
            if notice.corrected_notice_reference is None:
                return _err(
                    "CORRECTION_WITHOUT_PRIOR_VERSION",
                    "A CORRECTION draft must name the earlier notice it corrects.",
                    "notice_reference",
                )
            corrected = self._correctable_notice(
                notice.learner_reference,
                notice.assignment_reference,
                notice.result_entry_version_number,
                notice.corrected_notice_reference,
            )
            if corrected is None:
                return _err(
                    "CORRECTION_WITHOUT_PRIOR_VERSION",
                    f"Notice {notice.corrected_notice_reference} is not an earlier non-void notice "
                    f"on a lower entry version; discard this draft and issue a RESULT notice.",
                    "result_entry_version_number",
                )
            notice.superseded_result_entry_reference = corrected.result_entry_reference
            notice.superseded_result_entry_version_number = corrected.result_entry_version_number

        if channel_reference is not None:
            channel = self.config.channels.get(channel_reference)
            if channel is None or channel.learner_reference != notice.learner_reference:
                return _err(
                    "CHANNEL_NOT_FOUND",
                    f"No channel {channel_reference} belongs to learner "
                    f"{notice.learner_reference}.",
                    "channel_reference",
                )
            if channel.channel_status != "ACTIVE":
                return _err(
                    "CHANNEL_RETIRED",
                    f"Channel {channel_reference} is RETIRED; choose an ACTIVE channel.",
                    "channel_reference",
                )
            notice.chosen_channel_reference = channel.channel_reference
            notice.chosen_destination = channel.destination

        if personal_note is not None:
            notice.personal_note = personal_note.strip() or None
        if subject is not None:
            notice.subject = subject
        if body is not None:
            notice.body = body
        if repinned and subject is None and body is None:
            rendered_subject, rendered_body = self._render(notice, roster)
            notice.subject = rendered_subject
            notice.body = rendered_body
        notice.updated_at = self._now_text
        self._add_event(
            "NOTICE_UPDATED",
            notice.learner_reference,
            notice.notice_reference,
            notice.notice_reference,
            f"entry_version={notice.result_entry_version_number}",
        )
        return self._notice_view(notice)

    @tool
    def discard_notice_draft(self, notice_reference: str) -> dict:
        """Discard an unsent DRAFT notice that will not be sent.

        The draft is removed from active storage so its reference is never visible to the
        learner and a fresh notice for the same result version becomes possible. Any other
        status is refused and nothing changes; no attempt, receipt or consent row is affected.

        Args:
            notice_reference: Draft notice to discard, e.g. NTC-2026-0001.

        Returns:
            notice_reference, status DISCARDED and discarded_at, or an error object whose code
            is NOTICE_NOT_FOUND or NOTICE_NOT_DRAFT.
        """
        if not isinstance(notice_reference, str):
            return _err("INVALID_ARGUMENT", "notice_reference must be a string.", "notice_reference")
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _err(
                "NOTICE_NOT_FOUND", f"No notice {notice_reference} exists.", "notice_reference"
            )
        if notice.status != "DRAFT":
            return _err(
                "NOTICE_NOT_DRAFT",
                f"Notice {notice_reference} is {self._derive_status(notice)} and cannot be "
                f"discarded; void it instead.",
                "notice_reference",
            )
        learner_reference = notice.learner_reference
        del self.config.notices[notice_reference]
        self._add_event(
            "NOTICE_DISCARDED",
            learner_reference,
            notice_reference,
            notice_reference,
            "status=DISCARDED",
        )
        return {
            "notice_reference": notice_reference,
            "status": "DISCARDED",
            "discarded_at": self._now_text,
        }

    # ------------------------------------------------------------------
    # Send eligibility
    # ------------------------------------------------------------------

    def _check_send_eligibility(
        self,
        notice: Notice,
        channel: NoticeChannel,
        check_duplicate: bool,
        check_published: bool,
    ):
        """Return (blocking_reason, detail, consent); reason None means the send may proceed."""
        entry = self._entry(notice.result_entry_reference, notice.result_entry_version_number)
        if entry is None:
            return (
                "RESULT_ENTRY_NOT_MIRRORED",
                f"{notice.result_entry_reference} version "
                f"{notice.result_entry_version_number} is not mirrored.",
                None,
            )
        if entry.entry_standing == "SUPERSEDED":
            return (
                "RESULT_ENTRY_SUPERSEDED",
                f"{notice.result_entry_reference} version {entry.version_number} is SUPERSEDED; "
                f"re-pin the draft to the CURRENT version.",
                None,
            )
        if entry.entry_standing == "VOID":
            return (
                "RESULT_ENTRY_VOID",
                f"{notice.result_entry_reference} version {entry.version_number} is VOID.",
                None,
            )
        if check_published and _parse_instant(entry.published_at, "published_at") > self._now:
            return (
                "RESULT_NOT_YET_PUBLISHED",
                f"The pinned entry is published at {entry.published_at}, after the current clock "
                f"{self._now_text}.",
                None,
            )
        roster = self._governing_roster(notice.learner_reference)
        if roster is None or roster.enrollment_status not in ("ACTIVE", "COMPLETED"):
            standing = roster.enrollment_status if roster else "no mirror"
            return (
                "ENROLMENT_NOT_ACTIVE",
                f"The governing roster for {notice.learner_reference} shows {standing}; only "
                f"ACTIVE or COMPLETED permits a notice.",
                None,
            )
        if channel.channel_status != "ACTIVE":
            return (
                "CHANNEL_RETIRED",
                f"Channel {channel.channel_reference} is RETIRED.",
                None,
            )
        consents = [
            consent
            for consent in self.config.consents.values()
            if consent.learner_reference == notice.learner_reference
            and consent.channel_type == channel.channel_type
        ]
        active = [c for c in consents if c.consent_status == "ACTIVE"]
        if not active:
            if consents:
                return (
                    "CONSENT_WITHDRAWN",
                    f"Consent for the {channel.channel_type} channel of "
                    f"{notice.learner_reference} is WITHDRAWN; record consent again before "
                    f"sending.",
                    None,
                )
            return (
                "NO_CONSENT",
                f"No consent exists for the {channel.channel_type} channel of "
                f"{notice.learner_reference}.",
                None,
            )
        active.sort(key=lambda c: c.consent_reference)
        consent = active[-1]
        if consent.consented_destination != channel.destination:
            return (
                "DESTINATION_MISMATCH",
                f"Consent is bound to {consent.consented_destination} but the ACTIVE "
                f"{channel.channel_type} channel now holds {channel.destination}; record "
                f"consent for the new destination.",
                None,
            )
        if channel.destination_source == "ROSTER_INSTITUTIONAL_EMAIL":
            if channel.destination != roster.institutional_email:
                return (
                    "THIRD_PARTY_DESTINATION",
                    f"Channel {channel.channel_reference} is marked institutional but holds "
                    f"{channel.destination}, not the governing roster email "
                    f"{roster.institutional_email}.",
                    None,
                )
        if check_duplicate:
            duplicate = self._duplicate_result_notice(
                notice.learner_reference,
                notice.assignment_reference,
                notice.result_entry_reference,
                notice.result_entry_version_number,
                notice.notice_type,
                ignore_reference=notice.notice_reference,
            )
            if duplicate is not None:
                return (
                    "DUPLICATE_NOTICE",
                    f"Notice {duplicate.notice_reference} already stands for "
                    f"{notice.notice_type} on {notice.result_entry_reference} version "
                    f"{notice.result_entry_version_number}.",
                    None,
                )
        if notice.notice_type == "CORRECTION":
            corrected = None
            if notice.corrected_notice_reference:
                corrected = self._correctable_notice(
                    notice.learner_reference,
                    notice.assignment_reference,
                    notice.result_entry_version_number,
                    notice.corrected_notice_reference,
                )
            if corrected is None:
                return (
                    "CORRECTION_WITHOUT_PRIOR_VERSION",
                    "A CORRECTION notice must name an earlier non-void notice on a lower entry "
                    "version for this learner and assignment.",
                    None,
                )
        return (None, None, consent)

    def _mint_attempt(
        self, notice: Notice, channel: NoticeChannel, attempt_number: int
    ) -> NoticeDeliveryAttempt:
        attempt_reference = f"ATM-{notice.notice_reference}-{attempt_number}"
        suffix = 2
        base = attempt_reference
        while attempt_reference in self.config.attempts:
            attempt_reference = f"{base}-{suffix}"
            suffix += 1
        attempt = NoticeDeliveryAttempt(
            attempt_reference=attempt_reference,
            notice_reference=notice.notice_reference,
            attempt_number=attempt_number,
            channel_type=channel.channel_type,
            destination_used=channel.destination,
            provider_message_reference=f"PM-{notice.notice_reference}-{attempt_number}",
            provider_status_raw="queued",
            attempt_status="QUEUED",
            failure_code=None,
            failure_detail=None,
            enhanced_status_code=None,
            segments=None,
            submitted_at=self._now_text,
            last_receipt_at=None,
            receipt_source=None,
            receipts=[],
        )
        self.config.attempts[attempt_reference] = attempt
        return attempt

    @tool
    def submit_notice(self, notice_reference: str) -> dict:
        """Freeze a draft's content and hand it to the provider as attempt 1.

        Preconditions are checked in order and the first failure records a SuppressedSend row
        and leaves the draft intact and unsent: the pinned entry is mirrored and CURRENT, it is
        published at or before the current clock, the governing enrollment is ACTIVE or
        COMPLETED, the chosen channel is ACTIVE, an ACTIVE consent is bound to that exact
        destination, an institutional channel still matches the governing roster email, no
        other non-void notice of the same type stands for that entry version, and a CORRECTION
        cites a lower-version notice. On success content is frozen, the consent and roster
        versions are cited, and attempt 1 is created as QUEUED. Submission is not delivery.

        Args:
            notice_reference: Draft notice to submit, e.g. NTC-2026-0001.

        Returns:
            notice and attempts on success; otherwise notice_reference, status and a
            suppression object naming the blocking_reason_code; or an error object whose code
            is NOTICE_NOT_FOUND or NOTICE_NOT_DRAFT.
        """
        if not isinstance(notice_reference, str):
            return _err("INVALID_ARGUMENT", "notice_reference must be a string.", "notice_reference")
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _err(
                "NOTICE_NOT_FOUND", f"No notice {notice_reference} exists.", "notice_reference"
            )
        if notice.status != "DRAFT":
            return _err(
                "NOTICE_NOT_DRAFT",
                f"Notice {notice_reference} is {self._derive_status(notice)}; only a DRAFT can "
                f"be submitted.",
                "notice_reference",
            )
        channel = self.config.channels.get(notice.chosen_channel_reference)
        if channel is None:
            suppression = self._suppress(
                notice.notice_reference,
                notice.learner_reference,
                "CHANNEL_RETIRED",
                f"Channel {notice.chosen_channel_reference} no longer exists.",
            )
            return {
                "notice_reference": notice.notice_reference,
                "status": "DRAFT",
                "suppression": self._suppression_view(suppression),
            }
        reason, detail, consent = self._check_send_eligibility(
            notice, channel, check_duplicate=True, check_published=True
        )
        if reason is not None:
            suppression = self._suppress(
                notice.notice_reference, notice.learner_reference, reason, detail
            )
            return {
                "notice_reference": notice.notice_reference,
                "status": "DRAFT",
                "suppression": self._suppression_view(suppression),
            }

        roster = self._governing_roster(notice.learner_reference)
        notice.status = "SUBMITTED"
        notice.chosen_channel_reference = channel.channel_reference
        notice.chosen_destination = channel.destination
        notice.consent_reference_used = consent.consent_reference
        notice.roster_version_cited = roster.roster_version_number if roster else None
        notice.submitted_at = self._now_text
        attempt = self._mint_attempt(notice, channel, 1)
        self._add_event(
            "NOTICE_SUBMITTED",
            notice.learner_reference,
            notice.notice_reference,
            attempt.attempt_reference,
            f"attempt_number=1 status=QUEUED",
        )
        return {
            "notice": self._notice_view(notice),
            "attempts": [self._attempt_view(row) for row in self._attempts_for(notice.notice_reference)],
        }

    @tool
    def record_delivery_receipt(
        self,
        notice_reference: str,
        attempt_number: int,
        provider_status_raw: str,
        occurred_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        receipt_source: Literal["PROVIDER_CALLBACK", "OPERATOR_RECORDED_READ"],
        failure_code: Optional[
            Literal[
                "INVALID_DESTINATION",
                "UNKNOWN_DESTINATION",
                "DESTINATION_UNREACHABLE",
                "MESSAGE_BLOCKED",
                "LANDLINE_DESTINATION",
                "MAILBOX_FULL",
                "RECIPIENT_OPTED_OUT",
                "TRANSIENT_PROVIDER_FAILURE",
                "UNKNOWN_ERROR",
            ]
        ] = None,
        failure_detail: Optional[str] = None,
        enhanced_status_code: Optional[str] = None,
        segments: Optional[int] = None,
        corrects_prior_receipt: bool = False,
        correction_reason_code: Optional[str] = None,
    ) -> dict:
        """Append the provider's delivery evidence to a submitted attempt.

        This is the only route by which a notice becomes SENT, DELIVERED, UNDELIVERED or FAILED.
        The receipt instant must fall between the attempt's submission and the current clock.
        Status progression is monotonic; DELIVERED is terminal and a later non-delivered
        receipt is refused unless corrects_prior_receipt is true with a reason code. A failure
        status requires a normalized failure code and a success status must not carry one.

        Args:
            notice_reference: Submitted notice, e.g. NTC-2026-0001.
            attempt_number: Attempt to update, starting at 1.
            provider_status_raw: Raw provider status, e.g. delivered, undelivered, failed,
                sent, HardBounce.
            occurred_at: Provider occurrence instant, ISO 8601 with offset; not later than the
                current clock and not earlier than the attempt's submission.
            receipt_source: PROVIDER_CALLBACK or OPERATOR_RECORDED_READ.
            failure_code: Required for UNDELIVERED or FAILED attempts; one of the normalized
                failure codes.
            failure_detail: Provider diagnostic text, e.g. smtp; 550 5.1.1 user unknown.
            enhanced_status_code: RFC 5321 enhanced code such as 5.1.1, or provider numeric
                code such as 21610.
            segments: Provider segment count for SMS; omit for EMAIL.
            corrects_prior_receipt: Set true only to correct a terminal receipt on this attempt.
            correction_reason_code: Reason for the correction; required when correcting.

        Returns:
            notice_reference, notice_status, the updated attempt and recorded_at, or an error
            object whose code is NOTICE_NOT_FOUND, NOTICE_VOID, NOTICE_NOT_SUBMITTED,
            ATTEMPT_NOT_FOUND, RECEIPT_PREDATES_ATTEMPT, RECEIPT_IN_FUTURE,
            RECEIPT_STATUS_REGRESSION, FAILURE_CODE_REQUIRED, FAILURE_CODE_NOT_ALLOWED or
            INVALID_ARGUMENT.
        """
        if not isinstance(notice_reference, str) or not isinstance(provider_status_raw, str):
            return _err(
                "INVALID_ARGUMENT",
                "notice_reference and provider_status_raw must be strings.",
                "notice_reference",
            )
        if receipt_source not in ("PROVIDER_CALLBACK", "OPERATOR_RECORDED_READ"):
            return _err(
                "INVALID_ARGUMENT",
                "receipt_source must be PROVIDER_CALLBACK or OPERATOR_RECORDED_READ.",
                "receipt_source",
            )
        if isinstance(attempt_number, bool) or not isinstance(attempt_number, int):
            return _err("INVALID_ARGUMENT", "attempt_number must be an integer.", "attempt_number")
        if not isinstance(corrects_prior_receipt, bool):
            return _err(
                "INVALID_ARGUMENT",
                "corrects_prior_receipt must be a boolean.",
                "corrects_prior_receipt",
            )
        if segments is not None:
            if isinstance(segments, bool) or not isinstance(segments, int) or segments < 0:
                return _err(
                    "INVALID_ARGUMENT", "segments must be a non-negative integer.", "segments"
                )
        for name, value in (
            ("failure_detail", failure_detail),
            ("enhanced_status_code", enhanced_status_code),
            ("correction_reason_code", correction_reason_code),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _err(
                "NOTICE_NOT_FOUND", f"No notice {notice_reference} exists.", "notice_reference"
            )
        if notice.status == "VOID":
            return _err(
                "NOTICE_VOID",
                f"Notice {notice_reference} is VOID; its receipts stay readable but no new "
                f"receipt can be recorded.",
                "notice_reference",
            )
        if notice.status == "DRAFT" or notice.submitted_at is None:
            return _err(
                "NOTICE_NOT_SUBMITTED",
                f"Notice {notice_reference} has not been submitted; submit it before recording "
                f"delivery evidence.",
                "notice_reference",
            )
        attempt = None
        for row in self._attempts_for(notice_reference):
            if row.attempt_number == attempt_number:
                attempt = row
        if attempt is None:
            return _err(
                "ATTEMPT_NOT_FOUND",
                f"Notice {notice_reference} has no attempt {attempt_number}.",
                "attempt_number",
            )
        if provider_status_raw not in PROVIDER_STATUS_MAP:
            return _err(
                "INVALID_ARGUMENT",
                f"provider_status_raw {provider_status_raw!r} is not a recognized provider "
                f"status; use one of queued, sent, accepted, delivered, undelivered, failed, "
                f"HardBounce or SoftBounce.",
                "provider_status_raw",
            )
        normalized = PROVIDER_STATUS_MAP[provider_status_raw]
        try:
            occurred = _parse_instant(occurred_at, "occurred_at")
        except ValueError as exc:
            return _err("INVALID_ARGUMENT", str(exc), "occurred_at")
        if occurred > self._now:
            return _err(
                "RECEIPT_IN_FUTURE",
                f"Receipt instant {_utc_str(occurred)} is later than the current clock "
                f"{self._now_text}.",
                "occurred_at",
            )
        submitted = _parse_instant(attempt.submitted_at, "submitted_at")
        if occurred < submitted:
            return _err(
                "RECEIPT_PREDATES_ATTEMPT",
                f"Receipt instant {_utc_str(occurred)} is earlier than the attempt submission "
                f"instant {attempt.submitted_at}.",
                "occurred_at",
            )
        if normalized in ("UNDELIVERED", "FAILED"):
            if failure_code is None:
                return _err(
                    "FAILURE_CODE_REQUIRED",
                    f"A {normalized} receipt requires failure_code from the normalized failure "
                    f"catalog.",
                    "failure_code",
                )
            if failure_code not in FAILURE_CODES:
                return _err(
                    "INVALID_ARGUMENT",
                    "failure_code must be one of the normalized failure codes.",
                    "failure_code",
                )
        else:
            if failure_code is not None:
                return _err(
                    "FAILURE_CODE_NOT_ALLOWED",
                    f"A {normalized} receipt must not carry failure_code.",
                    "failure_code",
                )

        order = ["QUEUED", "SENT", "DELIVERED"]
        current = attempt.attempt_status
        terminal_override = corrects_prior_receipt
        if current == "DELIVERED" and normalized != "DELIVERED" and not terminal_override:
            return _err(
                "RECEIPT_STATUS_REGRESSION",
                f"Attempt {attempt_number} is already DELIVERED; record an explicit correction "
                f"with corrects_prior_receipt and a reason code instead.",
                "provider_status_raw",
            )
        if not terminal_override:
            if normalized in order and current in order:
                if order.index(normalized) < order.index(current):
                    return _err(
                        "RECEIPT_STATUS_REGRESSION",
                        f"Attempt {attempt_number} is {current} and cannot regress to {normalized}.",
                        "provider_status_raw",
                    )
            elif normalized in order and current in ("UNDELIVERED", "FAILED"):
                return _err(
                    "RECEIPT_STATUS_REGRESSION",
                    f"Attempt {attempt_number} is {current}; a failed attempt is retried with a "
                    f"new attempt, not a late success receipt.",
                    "provider_status_raw",
                )
        if terminal_override and not correction_reason_code:
            return _err(
                "INVALID_ARGUMENT",
                "correction_reason_code is required when corrects_prior_receipt is true.",
                "correction_reason_code",
            )

        receipt = DeliveryReceipt(
            occurred_at=_utc_str(occurred),
            provider_status_raw=provider_status_raw,
            attempt_status=normalized,
            failure_code=failure_code,
            failure_detail=failure_detail,
            enhanced_status_code=enhanced_status_code,
            segments=segments,
            receipt_source=receipt_source,
            corrects_prior_receipt=corrects_prior_receipt,
            correction_reason_code=correction_reason_code,
            recorded_at=self._now_text,
        )
        attempt.receipts.append(receipt)
        attempt.attempt_status = normalized
        attempt.provider_status_raw = provider_status_raw
        attempt.failure_code = failure_code
        attempt.failure_detail = failure_detail
        attempt.enhanced_status_code = enhanced_status_code
        attempt.segments = segments
        attempt.last_receipt_at = receipt.occurred_at
        attempt.receipt_source = receipt_source
        latest = self._latest_attempt(notice_reference)
        if latest is not None and latest.attempt_reference == attempt.attempt_reference:
            notice.status = self._notice_status_for(normalized)
        self._add_event(
            "RECEIPT_RECORDED",
            notice.learner_reference,
            notice.notice_reference,
            attempt.attempt_reference,
            f"attempt_number={attempt_number} status={normalized}",
        )
        return {
            "notice_reference": notice.notice_reference,
            "notice_status": self._derive_status(notice),
            "attempt": self._attempt_view(attempt),
            "recorded_at": self._now_text,
        }

    @tool
    def resend_notice(
        self, notice_reference: str, channel_reference: Optional[str] = None
    ) -> dict:
        """Re-attempt delivery of a notice as a new numbered attempt on the same notice.

        The highest-numbered attempt must be UNDELIVERED or FAILED. The same consent and
        standing checks as submit_notice apply to the target channel and the first failure is
        recorded as a SuppressedSend with the notice unchanged. Frozen subject and body are
        never re-rendered, and every earlier attempt stays inspectable.

        Args:
            notice_reference: Notice whose latest attempt failed, e.g. NTC-2026-0001.
            channel_reference: ACTIVE learner channel for the retry; omit to reuse the notice's
                current channel.

        Returns:
            notice_reference, status, chosen_channel_reference, chosen_destination,
            consent_reference_used, new_attempt and prior_attempts; otherwise a suppression
            object naming the blocking_reason_code; or an error object whose code is
            NOTICE_NOT_FOUND, NOTICE_VOID, NOTICE_NOT_SUBMITTED or INVALID_ARGUMENT.
        """
        if not isinstance(notice_reference, str):
            return _err("INVALID_ARGUMENT", "notice_reference must be a string.", "notice_reference")
        if channel_reference is not None and not isinstance(channel_reference, str):
            return _err("INVALID_ARGUMENT", "channel_reference must be a string.", "channel_reference")
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _err(
                "NOTICE_NOT_FOUND", f"No notice {notice_reference} exists.", "notice_reference"
            )
        if notice.status == "VOID":
            return _err(
                "NOTICE_VOID",
                f"Notice {notice_reference} is VOID and cannot be resent.",
                "notice_reference",
            )
        if notice.status == "DRAFT" or notice.submitted_at is None:
            return _err(
                "NOTICE_NOT_SUBMITTED",
                f"Notice {notice_reference} has not been submitted; submit it instead.",
                "notice_reference",
            )
        latest = self._latest_attempt(notice_reference)
        if latest is None or latest.attempt_status not in ("UNDELIVERED", "FAILED"):
            standing = latest.attempt_status if latest else "no attempt"
            suppression = self._suppress(
                notice.notice_reference,
                notice.learner_reference,
                "RESEND_NOT_PERMITTED",
                f"The highest-numbered attempt is {standing}; only an UNDELIVERED or FAILED "
                f"attempt may be resent.",
            )
            return {
                "notice_reference": notice.notice_reference,
                "status": self._derive_status(notice),
                "suppression": self._suppression_view(suppression),
            }
        target_reference = channel_reference or notice.chosen_channel_reference
        channel = self.config.channels.get(target_reference)
        if channel is None:
            suppression = self._suppress(
                notice.notice_reference,
                notice.learner_reference,
                "CHANNEL_RETIRED",
                f"Channel {target_reference} no longer exists.",
            )
            return {
                "notice_reference": notice.notice_reference,
                "status": self._derive_status(notice),
                "suppression": self._suppression_view(suppression),
            }
        if channel.learner_reference != notice.learner_reference:
            suppression = self._suppress(
                notice.notice_reference,
                notice.learner_reference,
                "THIRD_PARTY_DESTINATION",
                f"Channel {target_reference} belongs to another learner and cannot carry this "
                f"notice.",
            )
            return {
                "notice_reference": notice.notice_reference,
                "status": self._derive_status(notice),
                "suppression": self._suppression_view(suppression),
            }
        reason, detail, consent = self._check_send_eligibility(
            notice, channel, check_duplicate=False, check_published=False
        )
        if reason is not None:
            suppression = self._suppress(
                notice.notice_reference, notice.learner_reference, reason, detail
            )
            return {
                "notice_reference": notice.notice_reference,
                "status": self._derive_status(notice),
                "suppression": self._suppression_view(suppression),
            }

        prior_attempts = self._attempts_for(notice_reference)
        next_number = max(row.attempt_number for row in prior_attempts) + 1
        notice.status = "SUBMITTED"
        notice.chosen_channel_reference = channel.channel_reference
        notice.chosen_destination = channel.destination
        notice.consent_reference_used = consent.consent_reference
        attempt = self._mint_attempt(notice, channel, next_number)
        self._add_event(
            "NOTICE_RESENT",
            notice.learner_reference,
            notice.notice_reference,
            attempt.attempt_reference,
            f"attempt_number={next_number} status=QUEUED",
        )
        return {
            "notice_reference": notice.notice_reference,
            "status": self._derive_status(notice),
            "chosen_channel_reference": channel.channel_reference,
            "chosen_destination": channel.destination,
            "consent_reference_used": consent.consent_reference,
            "new_attempt": self._attempt_view(attempt),
            "prior_attempts": [
                {
                    "attempt_number": row.attempt_number,
                    "attempt_status": row.attempt_status,
                    "failure_code": row.failure_code,
                    "destination_used": row.destination_used,
                }
                for row in prior_attempts
            ],
        }

    @tool
    def void_notice(
        self,
        notice_reference: str,
        void_reason_code: Literal[
            "WRONG_LEARNER",
            "WRONG_RESULT_VERSION",
            "WRONG_CHANNEL",
            "DUPLICATE",
            "MISDIRECTED_DISCLOSURE",
            "CONTENT_ERROR",
        ],
        void_note: str,
    ) -> dict:
        """Void a notice while keeping its content and every receipt readable as evidence.

        A voided notice stops satisfying the result-notified test and stops blocking a fresh
        notice for the same basis, but no attempt, receipt, consent or channel row is deleted or
        altered: a MISDIRECTED_DISCLOSURE void preserves proof that the disclosure happened.

        Args:
            notice_reference: Notice to void, e.g. NTC-2026-0001.
            void_reason_code: WRONG_LEARNER, WRONG_RESULT_VERSION, WRONG_CHANNEL, DUPLICATE,
                MISDIRECTED_DISCLOSURE or CONTENT_ERROR.
            void_note: Short operator explanation, max 300 characters.

        Returns:
            notice_reference, status VOID, voided_at, the void reason and note, attempts with
            their delivery evidence, and delivery_evidence_preserved; or an error object whose
            code is NOTICE_NOT_FOUND, NOTICE_ALREADY_VOID or INVALID_ARGUMENT.
        """
        if not isinstance(notice_reference, str) or not isinstance(void_note, str):
            return _err(
                "INVALID_ARGUMENT",
                "notice_reference and void_note must be strings.",
                "notice_reference",
            )
        if void_reason_code not in VOID_REASONS:
            return _err(
                "INVALID_ARGUMENT",
                "void_reason_code must be WRONG_LEARNER, WRONG_RESULT_VERSION, WRONG_CHANNEL, "
                "DUPLICATE, MISDIRECTED_DISCLOSURE or CONTENT_ERROR.",
                "void_reason_code",
            )
        if len(void_note) > 300:
            return _err(
                "INVALID_ARGUMENT", "void_note must be 300 characters or fewer.", "void_note"
            )
        if not void_note.strip():
            return _err("INVALID_ARGUMENT", "void_note must not be blank.", "void_note")
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _err(
                "NOTICE_NOT_FOUND", f"No notice {notice_reference} exists.", "notice_reference"
            )
        if notice.status == "VOID":
            return _err(
                "NOTICE_ALREADY_VOID",
                f"Notice {notice_reference} is already VOID.",
                "notice_reference",
            )
        notice.status = "VOID"
        notice.voided_at = self._now_text
        notice.void_reason_code = void_reason_code
        notice.void_note = void_note
        self._add_event(
            "NOTICE_VOIDED",
            notice.learner_reference,
            notice.notice_reference,
            notice.notice_reference,
            f"reason={void_reason_code}",
        )
        return {
            "notice_reference": notice.notice_reference,
            "status": "VOID",
            "voided_at": notice.voided_at,
            "void_reason_code": notice.void_reason_code,
            "void_note": notice.void_note,
            "attempts": [
                {
                    "attempt_number": row.attempt_number,
                    "attempt_status": row.attempt_status,
                    "destination_used": row.destination_used,
                    "last_receipt_at": row.last_receipt_at,
                }
                for row in self._attempts_for(notice_reference)
            ],
            "delivery_evidence_preserved": True,
        }

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    @tool
    def get_notice(self, notice_reference: str) -> dict:
        """Read one notice in full, including every attempt, receipt and refusal record.

        Pure read for the course office and tutor. Superseded, voided and failed notices stay
        fully readable so a disclosure can be cited or defended.

        Args:
            notice_reference: Notice to read, e.g. NTC-2026-0001.

        Returns:
            notice with its frozen content and pinned entry version, attempts in attempt-number
            order with their receipt history, suppressed_sends for that notice, corrects_notice
            and corrected_by_notices; or an error object whose code is NOTICE_NOT_FOUND.
        """
        if not isinstance(notice_reference, str):
            return _err("INVALID_ARGUMENT", "notice_reference must be a string.", "notice_reference")
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _err(
                "NOTICE_NOT_FOUND",
                f"No notice {notice_reference} exists; a discarded draft is no longer stored.",
                "notice_reference",
            )
        suppressed = [
            self._suppression_view(row)
            for row in self.config.suppressed_sends.values()
            if row.notice_reference == notice_reference
        ]
        suppressed.sort(key=lambda row: row["suppression_reference"])
        corrects = None
        if notice.corrected_notice_reference:
            corrected = self.config.notices.get(notice.corrected_notice_reference)
            if corrected is not None:
                corrects = {
                    "notice_reference": corrected.notice_reference,
                    "notice_type": corrected.notice_type,
                    "status": self._derive_status(corrected),
                    "result_entry_reference": corrected.result_entry_reference,
                    "result_entry_version_number": corrected.result_entry_version_number,
                }
        corrected_by = [
            {
                "notice_reference": other.notice_reference,
                "notice_type": other.notice_type,
                "status": self._derive_status(other),
                "result_entry_version_number": other.result_entry_version_number,
            }
            for other in self.config.notices.values()
            if other.corrected_notice_reference == notice_reference and other.status != "VOID"
        ]
        corrected_by.sort(key=lambda row: row["notice_reference"])
        return {
            "notice": self._notice_view(notice),
            "attempts": [
                self._attempt_full_view(row) for row in self._attempts_for(notice_reference)
            ],
            "suppressed_sends": suppressed,
            "corrects_notice": corrects,
            "corrected_by_notices": corrected_by,
        }

    @tool
    def list_notices(
        self,
        learner_reference: Optional[str] = None,
        assignment_reference: Optional[str] = None,
        result_entry_reference: Optional[str] = None,
        result_entry_version_number: Optional[int] = None,
        notice_type: Optional[Literal["RESULT", "CORRECTION"]] = None,
        status: Optional[
            Literal["DRAFT", "SUBMITTED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED", "VOID"]
        ] = None,
        channel_type: Optional[Literal["EMAIL", "SMS"]] = None,
        delivery_state: Optional[Literal["DELIVERED", "NOT_DELIVERED", "AWAITING_RECEIPT"]] = None,
        page_size: Optional[int] = 20,
        cursor: Optional[str] = None,
    ) -> dict:
        """List notices across learners and assignments, newest first.

        Pure read. Every filter is optional and combined with AND, so the course office can
        find a notice to resend, correct or void.

        Args:
            learner_reference: Filter by learner, e.g. NS-2026-00417.
            assignment_reference: Filter by assignment, e.g. A3.
            result_entry_reference: Filter by pinned ResultBook entry reference.
            result_entry_version_number: Filter by pinned entry version; pair with the entry
                reference.
            notice_type: RESULT or CORRECTION.
            status: DRAFT, SUBMITTED, SENT, DELIVERED, UNDELIVERED, FAILED or VOID.
            channel_type: EMAIL or SMS of the notice's chosen channel.
            delivery_state: DELIVERED, NOT_DELIVERED, or AWAITING_RECEIPT (only QUEUED/SENT
                attempts so far).
            page_size: Rows per page, 1-100; defaults to 20.
            cursor: Opaque next_cursor from a previous call.

        Returns:
            items with identifying, pinned-version, status and latest-attempt fields, plus
            page_size, next_cursor and total.
        """
        for name, value in (
            ("learner_reference", learner_reference),
            ("assignment_reference", assignment_reference),
            ("result_entry_reference", result_entry_reference),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
        if result_entry_version_number is not None and (
            isinstance(result_entry_version_number, bool)
            or not isinstance(result_entry_version_number, int)
        ):
            return _err(
                "INVALID_ARGUMENT",
                "result_entry_version_number must be an integer.",
                "result_entry_version_number",
            )
        if notice_type is not None and notice_type not in NOTICE_TYPES:
            return _err("INVALID_ARGUMENT", "notice_type must be RESULT or CORRECTION.", "notice_type")
        if status is not None and status not in NOTICE_STATUSES:
            return _err("INVALID_ARGUMENT", "status is not a known notice status.", "status")
        if channel_type is not None and channel_type not in CHANNEL_TYPES:
            return _err("INVALID_ARGUMENT", "channel_type must be EMAIL or SMS.", "channel_type")
        if delivery_state is not None and delivery_state not in (
            "DELIVERED",
            "NOT_DELIVERED",
            "AWAITING_RECEIPT",
        ):
            return _err(
                "INVALID_ARGUMENT",
                "delivery_state must be DELIVERED, NOT_DELIVERED or AWAITING_RECEIPT.",
                "delivery_state",
            )
        start, size, failure = self._page_bounds(page_size, cursor, 20, 100)
        if failure is not None:
            return failure
        rows = []
        for notice in self.config.notices.values():
            if learner_reference is not None and notice.learner_reference != learner_reference:
                continue
            if assignment_reference is not None and notice.assignment_reference != assignment_reference:
                continue
            if (
                result_entry_reference is not None
                and notice.result_entry_reference != result_entry_reference
            ):
                continue
            if (
                result_entry_version_number is not None
                and notice.result_entry_version_number != result_entry_version_number
            ):
                continue
            if notice_type is not None and notice.notice_type != notice_type:
                continue
            derived = self._derive_status(notice)
            if status is not None and derived != status:
                continue
            channel = self.config.channels.get(notice.chosen_channel_reference)
            if channel_type is not None and (
                channel is None or channel.channel_type != channel_type
            ):
                continue
            if delivery_state is not None:
                latest = self._latest_attempt(notice.notice_reference)
                latest_status = latest.attempt_status if latest else None
                if delivery_state == "DELIVERED" and derived != "DELIVERED":
                    continue
                if delivery_state == "NOT_DELIVERED" and latest_status not in (
                    "UNDELIVERED",
                    "FAILED",
                ):
                    continue
                if delivery_state == "AWAITING_RECEIPT" and latest_status not in (
                    "QUEUED",
                    "SENT",
                ):
                    continue
            rows.append(notice)
        rows.sort(key=lambda n: (n.created_at, n.notice_reference), reverse=True)
        window = rows[start : start + size]
        next_cursor = f"offset:{start + size}" if start + size < len(rows) else None
        return {
            "items": [self._notice_summary(notice) for notice in window],
            "page_size": size,
            "next_cursor": next_cursor,
            "total": len(rows),
        }

    def _notices_for(self, learner_reference: str, assignment_reference: Optional[str] = None):
        rows = [
            notice
            for notice in self.config.notices.values()
            if notice.learner_reference == learner_reference
            and (assignment_reference is None or notice.assignment_reference == assignment_reference)
        ]
        rows.sort(key=lambda n: (n.created_at, n.notice_reference))
        return rows

    @tool
    def get_notice_delivery_standing(
        self,
        learner_reference: str,
        assignment_reference: str,
        result_entry_version_number: Optional[int] = None,
    ) -> dict:
        """Report whether a learner's recorded result has actually been notified.

        Pure read used as the handoff to the course office and tutor. The target entry is the
        version supplied, or the CURRENT mirrored version for the learner and assignment. A
        standing notice is the newest non-VOID notice pinned to that version; notified is true
        only when its derived status is DELIVERED, because a submitted or sent notice is not
        proof of delivery.

        Args:
            learner_reference: Learner, e.g. NS-2026-00417.
            assignment_reference: Assignment, e.g. A3.
            result_entry_version_number: Specific entry version to check; omit for CURRENT.

        Returns:
            learner_reference, assignment_reference, the resolved entry reference and version
            with entry_standing, notified, standing_notice, reason_code,
            correction_required and stale_notice.
        """
        if not isinstance(learner_reference, str) or not isinstance(assignment_reference, str):
            return _err(
                "INVALID_ARGUMENT",
                "learner_reference and assignment_reference must be strings.",
                "learner_reference",
            )
        if result_entry_version_number is not None and (
            isinstance(result_entry_version_number, bool)
            or not isinstance(result_entry_version_number, int)
        ):
            return _err(
                "INVALID_ARGUMENT",
                "result_entry_version_number must be an integer.",
                "result_entry_version_number",
            )
        entries = [
            entry
            for entry in self.config.result_entries.values()
            if entry.learner_reference == learner_reference
            and entry.assignment_reference == assignment_reference
        ]
        entries.sort(key=lambda e: e.version_number)
        target = None
        if result_entry_version_number is not None:
            for entry in entries:
                if entry.version_number == result_entry_version_number:
                    target = entry
        else:
            current = [entry for entry in entries if entry.entry_standing == "CURRENT"]
            target = current[-1] if current else (entries[-1] if entries else None)

        notices = self._notices_for(learner_reference, assignment_reference)
        non_void = [notice for notice in notices if notice.status != "VOID"]

        def stale_summary() -> Optional[dict]:
            delivered = [
                notice
                for notice in non_void
                if self._derive_status(notice) == "DELIVERED"
            ]
            if not delivered:
                return None
            delivered.sort(key=lambda n: (n.created_at, n.notice_reference))
            newest = delivered[-1]
            entry = self._entry(newest.result_entry_reference, newest.result_entry_version_number)
            if entry is None or entry.entry_standing != "SUPERSEDED":
                return None
            return self._notice_summary(newest)

        stale = stale_summary()
        base = {
            "learner_reference": learner_reference,
            "assignment_reference": assignment_reference,
            "result_entry_reference": target.result_entry_reference if target else None,
            "result_entry_version_number": target.version_number if target else None,
            "entry_standing": target.entry_standing if target else None,
            "notified": False,
            "standing_notice": None,
            "reason_code": None,
            "correction_required": stale is not None,
            "stale_notice": stale,
        }
        if target is None:
            base["reason_code"] = "NOTICE_NOT_MIRRORED"
            return base
        pinned = [
            notice
            for notice in non_void
            if notice.result_entry_reference == target.result_entry_reference
            and notice.result_entry_version_number == target.version_number
        ]
        if not pinned:
            if not notices:
                base["reason_code"] = "NO_NOTICE"
            elif not non_void:
                base["reason_code"] = "NOTICE_VOIDED_ONLY"
            else:
                base["reason_code"] = "NO_NOTICE"
            return base
        pinned.sort(key=lambda n: (n.created_at, n.notice_reference))
        standing = pinned[-1]
        derived = self._derive_status(standing)
        latest = self._latest_attempt(standing.notice_reference)
        channel = self.config.channels.get(standing.chosen_channel_reference)
        base["standing_notice"] = {
            "notice_reference": standing.notice_reference,
            "notice_type": standing.notice_type,
            "status": derived,
            "channel_type": channel.channel_type if channel else None,
            "destination_masked": _mask_destination(standing.chosen_destination),
            "delivered_at": latest.last_receipt_at if derived == "DELIVERED" and latest else None,
            "attempt_number": latest.attempt_number if latest else None,
        }
        if derived == "DELIVERED":
            base["notified"] = True
        else:
            base["reason_code"] = "NOT_DELIVERED"
        return base

    @tool
    def get_learner_notices(
        self,
        learner_reference: str,
        page_size: Optional[int] = 20,
        cursor: Optional[str] = None,
    ) -> dict:
        """Give the signed-in learner a private read of her own notices.

        Pure read scoped to one learner, newest first, excluding drafts. The projection carries
        no provider message references, no attempt rows, no consent records and no other
        learner's data; voided notices are included with their void reason so the learner can
        see a notice was withdrawn.

        Args:
            learner_reference: The learner whose own notices are read, e.g. NS-2026-00417.
            page_size: Rows per page, 1-100; defaults to 20.
            cursor: Opaque next_cursor from a previous call.

        Returns:
            learner_reference, items and next_cursor; each item carries notice type, outcome,
            assignment title and version label, points, subject and body, sent local date,
            masked destination, delivery state and correction links; or an error object whose
            code is LEARNER_NOT_MIRRORED.
        """
        if not isinstance(learner_reference, str):
            return _err("INVALID_ARGUMENT", "learner_reference must be a string.", "learner_reference")
        if not self._learner_known(learner_reference):
            return _err(
                "LEARNER_NOT_MIRRORED",
                f"No roster mirror exists for learner {learner_reference}.",
                "learner_reference",
            )
        start, size, failure = self._page_bounds(page_size, cursor, 20, 100)
        if failure is not None:
            return failure
        rows = [
            notice
            for notice in self._notices_for(learner_reference)
            if notice.status != "DRAFT"
        ]
        rows.sort(key=lambda n: (n.created_at, n.notice_reference), reverse=True)
        window = rows[start : start + size]
        items = []
        for notice in window:
            derived = self._derive_status(notice)
            latest = self._latest_attempt(notice.notice_reference)
            entry = self._entry(notice.result_entry_reference, notice.result_entry_version_number)
            corrected_by = [
                other.notice_reference
                for other in self.config.notices.values()
                if other.corrected_notice_reference == notice.notice_reference
                and other.status != "VOID"
            ]
            corrected_by.sort()
            items.append(
                {
                    "notice_type": notice.notice_type,
                    "outcome_code": notice.outcome_code,
                    "assignment_title": notice.assignment_title,
                    "assignment_version_label": (
                        f"{notice.assignment_reference}-v{notice.assignment_version_number}"
                    ),
                    "points": self._points_label(entry) if entry else None,
                    "subject": notice.subject,
                    "body": notice.body,
                    "sent_local_date": (
                        _local_date(notice.submitted_at) if notice.submitted_at else None
                    ),
                    "destination_masked": _mask_destination(notice.chosen_destination),
                    "delivery_state": derived,
                    "status": derived,
                    "void_reason_code": notice.void_reason_code,
                    "corrects_notice_reference": notice.corrected_notice_reference,
                    "corrected_by_notice_reference": corrected_by[0] if corrected_by else None,
                    "latest_receipt_at": latest.last_receipt_at if latest else None,
                }
            )
        next_cursor = f"offset:{start + size}" if start + size < len(rows) else None
        return {
            "learner_reference": learner_reference,
            "items": items,
            "page_size": size,
            "next_cursor": next_cursor,
        }

    @tool
    def list_suppressed_sends(
        self,
        learner_reference: Optional[str] = None,
        notice_reference: Optional[str] = None,
        blocking_reason_code: Optional[str] = None,
        since: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page_size: Optional[int] = 20,
        cursor: Optional[str] = None,
    ) -> dict:
        """List refused sends so the course office can see why notices are not going out.

        Pure read over suppression rows, newest first. Each row names the notice or draft, the
        learner, the attempt instant and the blocking reason with its detail, so the cause can
        be fixed by re-consenting, registering a channel or drafting again.

        Args:
            learner_reference: Filter by learner.
            notice_reference: Filter by notice or draft reference.
            blocking_reason_code: Filter by one blocking reason such as DESTINATION_MISMATCH,
                NO_CONSENT, DUPLICATE_NOTICE or RESULT_ENTRY_SUPERSEDED.
            since: Only refusals attempted at or after this ISO 8601 instant with offset.
            page_size: Rows per page, 1-100; defaults to 20.
            cursor: Opaque next_cursor from a previous call.

        Returns:
            items, page_size and next_cursor; each item is a suppression reference with its
            notice, learner, attempted_at, blocking_reason_code and detail.
        """
        for name, value in (
            ("learner_reference", learner_reference),
            ("notice_reference", notice_reference),
            ("blocking_reason_code", blocking_reason_code),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
        if blocking_reason_code is not None and blocking_reason_code not in BLOCKING_REASONS:
            return _err(
                "INVALID_ARGUMENT",
                "blocking_reason_code is not a known blocking reason.",
                "blocking_reason_code",
            )
        threshold = None
        if since is not None:
            try:
                threshold = _parse_instant(since, "since")
            except ValueError as exc:
                return _err("INVALID_ARGUMENT", str(exc), "since")
        start, size, failure = self._page_bounds(page_size, cursor, 20, 100)
        if failure is not None:
            return failure
        rows = []
        for row in self.config.suppressed_sends.values():
            if learner_reference is not None and row.learner_reference != learner_reference:
                continue
            if notice_reference is not None and row.notice_reference != notice_reference:
                continue
            if (
                blocking_reason_code is not None
                and row.blocking_reason_code != blocking_reason_code
            ):
                continue
            if threshold is not None and _parse_instant(row.attempted_at, "attempted_at") < threshold:
                continue
            rows.append(row)
        rows.sort(key=lambda r: (r.attempted_at, r.suppression_reference), reverse=True)
        window = rows[start : start + size]
        next_cursor = f"offset:{start + size}" if start + size < len(rows) else None
        return {
            "items": [self._suppression_view(row) for row in window],
            "page_size": size,
            "next_cursor": next_cursor,
        }

    @tool
    def list_notice_events(
        self,
        learner_reference: Optional[str] = None,
        notice_reference: Optional[str] = None,
        event_type: Optional[str] = None,
        since: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        page_size: Optional[int] = 50,
        cursor: Optional[str] = None,
    ) -> dict:
        """Audit read of the append-only notice event trail, oldest first.

        Pure read so a misdirected disclosure, a consent change or a correction can be
        reconstructed in order.

        Args:
            learner_reference: Filter by learner.
            notice_reference: Filter by notice or draft reference.
            event_type: Filter by one event type from the documented set.
            since: Only events at or after this ISO 8601 instant with offset.
            page_size: Rows per page, 1-200; defaults to 50.
            cursor: Opaque next_cursor from a previous call.

        Returns:
            items, page_size and next_cursor; each item carries the event reference, type,
            instant, learner, notice, subject reference, detail and staff reference.
        """
        for name, value in (
            ("learner_reference", learner_reference),
            ("notice_reference", notice_reference),
            ("event_type", event_type),
        ):
            if value is not None and not isinstance(value, str):
                return _err("INVALID_ARGUMENT", f"{name} must be a string.", name)
        if event_type is not None and event_type not in EVENT_TYPES:
            return _err(
                "INVALID_ARGUMENT", "event_type is not a known event type.", "event_type"
            )
        threshold = None
        if since is not None:
            try:
                threshold = _parse_instant(since, "since")
            except ValueError as exc:
                return _err("INVALID_ARGUMENT", str(exc), "since")
        start, size, failure = self._page_bounds(page_size, cursor, 50, 200)
        if failure is not None:
            return failure
        rows = []
        for row in self.config.events.values():
            if learner_reference is not None and row.learner_reference != learner_reference:
                continue
            if notice_reference is not None and row.notice_reference != notice_reference:
                continue
            if event_type is not None and row.event_type != event_type:
                continue
            if threshold is not None and _parse_instant(row.occurred_at, "occurred_at") < threshold:
                continue
            rows.append(row)
        rows.sort(key=lambda r: (r.occurred_at, r.event_reference))
        window = rows[start : start + size]
        next_cursor = f"offset:{start + size}" if start + size < len(rows) else None
        return {
            "items": [
                {
                    "event_reference": row.event_reference,
                    "event_type": row.event_type,
                    "occurred_at": row.occurred_at,
                    "learner_reference": row.learner_reference,
                    "notice_reference": row.notice_reference,
                    "subject_reference": row.subject_reference,
                    "detail": row.detail,
                    "operator_staff_reference": row.operator_staff_reference,
                }
                for row in window
            ],
            "page_size": size,
            "next_cursor": next_cursor,
        }

    @tool
    def get_reference_data(self) -> dict:
        """Read the closed catalogs, templates, time-zone rule and current clock.

        Pure read, no arguments. Use it to learn the accepted values before writing.

        Returns:
            channel_types, notice_types, result_codes, notice_statuses, attempt_statuses,
            failure_codes, consent_sources, withdrawal_reasons, void_reasons,
            blocking_reason_codes, templates with their placeholders, time_zone,
            utc_offset and current_time.
        """
        return {
            "channel_types": CHANNEL_TYPES,
            "notice_types": NOTICE_TYPES,
            "result_codes": RESULT_CODES,
            "notice_statuses": NOTICE_STATUSES,
            "attempt_statuses": ATTEMPT_STATUSES,
            "failure_codes": FAILURE_CODES,
            "consent_sources": CONSENT_SOURCES,
            "withdrawal_reasons": WITHDRAWAL_REASONS,
            "void_reasons": VOID_REASONS,
            "blocking_reason_codes": BLOCKING_REASONS,
            "templates": [
                {"template_code": code, "placeholders": TEMPLATE_PLACEHOLDERS[code]}
                for code in TEMPLATES
            ],
            "time_zone": TIME_ZONE,
            "utc_offset": "-04:00",
            "current_time": self._now_text,
        }


TOOL_CLASS = NoticeDesk
