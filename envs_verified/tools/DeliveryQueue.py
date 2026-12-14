"""DeliveryQueue — offline engagement-scoped client-notice delivery queue.

Simulator-local transcription of Ridgeline Project Office correspondence
semantics. No network, subprocess, host filesystem or real mail transport is
used: every persistent fact lives in ``self.config`` and the runtime clock
``current_time`` owns time. Outcomes are derived from locally seeded route
state and effective consent only; no caller may assert a delivery.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


OPENING_TIME = "2026-07-20T15:00:00+00:00"
ENGAGEMENT_CODES = ("MP-2026", "FC-2026")
AUDIENCE_CODES = ("CLIENT_APPROVER", "CLIENT_FINANCE")
CONSENT_SCOPES = ("transactional_notice", "all_contact")
CONSENT_STATES = ("granted", "opted_out")
NOTICE_STATUSES = ("scheduled", "deferred", "delivered", "bounced", "blocked_opt_out", "cancelled")
OUTCOME_CODES = ("delivered", "deferred", "bounced", "blocked_opt_out")
ROUTE_STATES = ("reachable", "temporarily_unavailable", "permanently_bounced", "suppressed")
CANCEL_REASON_CODES = (
    "obsolete_due_date",
    "superseded",
    "wrong_recipient",
    "wrong_engagement",
    "operator_request",
)
ROUTE_PROFILES = ("transient_then_reachable", "reachable", "permanently_bounced")
ATTEMPT_CAP = 3

EngagementCode = Literal["MP-2026", "FC-2026"]
AudienceCode = Literal["CLIENT_APPROVER", "CLIENT_FINANCE"]
ContactState = Literal["active", "inactive"]
RouteProfile = Literal["transient_then_reachable", "reachable", "permanently_bounced"]
ConsentScope = Literal["transactional_notice", "all_contact"]
ConsentState = Literal["granted", "opted_out"]
NoticeStatus = Literal["scheduled", "deferred", "delivered", "bounced", "blocked_opt_out", "cancelled"]
OutcomeCode = Literal["delivered", "deferred", "bounced", "blocked_opt_out"]
RouteState = Literal["reachable", "temporarily_unavailable", "permanently_bounced", "suppressed"]
CancelReasonCode = Literal[
    "obsolete_due_date",
    "superseded",
    "wrong_recipient",
    "wrong_engagement",
    "operator_request",
]

DateTimeText = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

_OUTCOME_BY_ROUTE: Dict[str, str] = {
    "reachable": "delivered",
    "temporarily_unavailable": "deferred",
    "permanently_bounced": "bounced",
    "suppressed": "blocked_opt_out",
}


# --------------------------------------------------------------------------
# local helpers
# --------------------------------------------------------------------------
def _fail(code: str, message: str, field: Optional[str] = None) -> dict:
    """Build the native refusal envelope (top-level ``error`` key)."""
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"error": error}


def _parse_instant(value: str) -> datetime:
    """Parse an RFC3339 instant that must carry an explicit UTC offset."""
    if not isinstance(value, str):
        raise ValueError("instant must be a string")
    text = value.strip()
    if not text:
        raise ValueError("instant must not be empty")
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a UTC offset")
    return parsed


def _parse_business_date(value: str) -> date:
    """Parse a strict YYYY-MM-DD business date (round-trip enforced)."""
    if not isinstance(value, str):
        raise ValueError("business date must be a string")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError("business date must be written as YYYY-MM-DD")
    return parsed


def _instant_key(value: str) -> datetime:
    try:
        return _parse_instant(value)
    except (ValueError, TypeError):
        return datetime.min.replace(tzinfo=timezone.utc)


def _norm(value: Optional[str]) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())


def _alloc_notice_id(state: "DeliveryQueueState") -> str:
    number = state.notice_seq
    while True:
        number += 1
        candidate = "NTC-%04d" % number
        if candidate not in state.notices:
            break
    state.notice_seq = number
    return candidate


def _alloc_attempt_id(state: "DeliveryQueueState") -> str:
    number = state.attempt_seq
    while True:
        number += 1
        candidate = "ATT-%04d" % number
        if candidate not in state.attempts:
            break
    state.attempt_seq = number
    return candidate


def _alloc_receipt_id(state: "DeliveryQueueState") -> str:
    number = state.receipt_seq
    while True:
        number += 1
        candidate = "RCT-%04d" % number
        if candidate not in state.receipts:
            break
    state.receipt_seq = number
    return candidate


def _alloc_consent_id(state: "DeliveryQueueState") -> str:
    number = state.consent_seq
    while True:
        number += 1
        candidate = "CNS-%04d" % number
        if candidate not in state.consents:
            break
    state.consent_seq = number
    return candidate


def _consent_records(state: "DeliveryQueueState", recipient_id: str) -> List["RouteConsent"]:
    records = [row for row in state.consents.values() if row.recipient_id == recipient_id]
    records.sort(key=lambda row: (_instant_key(row.effective_at), _instant_key(row.recorded_at), row.consent_id))
    return records


def _effective_consent(state: "DeliveryQueueState", recipient_id: str, scope: str) -> Optional[str]:
    now = _instant_key(state.current_time)
    effective = [
        row
        for row in _consent_records(state, recipient_id)
        if row.scope == scope
        and _instant_key(row.effective_at) <= now
        and _instant_key(row.recorded_at) <= now
    ]
    if not effective:
        return None
    return effective[-1].state


def _eligibility(state: "DeliveryQueueState", recipient_id: str) -> tuple:
    all_contact = _effective_consent(state, recipient_id, "all_contact")
    transactional = _effective_consent(state, recipient_id, "transactional_notice")
    if all_contact == "opted_out" or transactional == "opted_out":
        eligible = False
    elif transactional == "granted" or all_contact == "granted":
        eligible = True
    else:
        eligible = False
    return eligible, {"all_contact": all_contact, "transactional_notice": transactional}


def _route_state_for(route_profile: str, attempt_number: int) -> str:
    if route_profile == "reachable":
        return "reachable"
    if route_profile == "permanently_bounced":
        return "permanently_bounced"
    return "temporarily_unavailable" if attempt_number <= 1 else "reachable"


def _evidence_note(route_state: str, attempt_number: int) -> str:
    if route_state == "reachable":
        if attempt_number <= 1:
            return "seeded route reachable for first attempt"
        return "seeded route reachable from attempt %d" % attempt_number
    if route_state == "temporarily_unavailable":
        if attempt_number <= 1:
            return "seeded route temporarily unavailable for first attempt"
        return "seeded route temporarily unavailable on attempt %d" % attempt_number
    return "seeded route permanently rejected the address (permanent bounce)"


def _notice_dict(notice: "NoticeIntent") -> dict:
    return {
        "notice_id": notice.notice_id,
        "business_key": notice.business_key,
        "engagement_code": notice.engagement_code,
        "recipient_id": notice.recipient_id,
        "recipient_address": notice.recipient_address,
        "audience_code": notice.audience_code,
        "subject": notice.subject,
        "body_text": notice.body_text,
        "body_revision": notice.body_revision,
        "due_at": notice.due_at,
        "source_task_key": notice.source_task_key,
        "source_due_date": notice.source_due_date,
        "source_decision_reference": notice.source_decision_reference,
        "source_document_reference": notice.source_document_reference,
        "status": notice.status,
        "attempt_count": notice.attempt_count,
        "last_attempt_number": notice.last_attempt_number,
        "delivered_receipt_id": notice.delivered_receipt_id,
        "created_at": notice.created_at,
        "updated_at": notice.updated_at,
        "cancelled_at": notice.cancelled_at,
        "cancel_reason_code": notice.cancel_reason_code,
    }


def _attempt_dict(attempt: "DeliveryAttempt") -> dict:
    return {
        "attempt_id": attempt.attempt_id,
        "notice_id": attempt.notice_id,
        "attempt_number": attempt.attempt_number,
        "attempted_at": attempt.attempted_at,
        "route_state_observed": attempt.route_state_observed,
        "outcome_code": attempt.outcome_code,
        "retryable": attempt.retryable,
        "receipt_id": attempt.receipt_id,
        "evidence_note": attempt.evidence_note,
    }


def _receipt_dict(receipt: "DeliveryReceipt") -> dict:
    return {
        "receipt_id": receipt.receipt_id,
        "notice_id": receipt.notice_id,
        "attempt_number": receipt.attempt_number,
        "outcome_code": receipt.outcome_code,
        "delivered_at": receipt.delivered_at,
        "recipient_address": receipt.recipient_address,
        "engagement_code": receipt.engagement_code,
        "source_task_key": receipt.source_task_key,
        "route_state_observed": receipt.route_state_observed,
        "created_at": receipt.created_at,
    }


def _revision_for(state: "DeliveryQueueState", engagement_code: str, source_task_key: str, recipient_id: str) -> int:
    highest = 0
    for notice in state.notices.values():
        if (
            notice.engagement_code == engagement_code
            and notice.source_task_key == source_task_key
            and notice.recipient_id == recipient_id
        ):
            highest = max(highest, notice.body_revision)
    return highest + 1


def _business_key(engagement_code: str, source_task_key: str, recipient_id: str, body_revision: int) -> str:
    return "%s:%s:%s:r%d" % (engagement_code, source_task_key, recipient_id, body_revision)


def _content_signature(notice: "NoticeIntent") -> tuple:
    return (
        notice.engagement_code,
        notice.source_task_key,
        notice.recipient_id,
        _norm(notice.subject),
        _norm(notice.body_text),
        _norm(notice.source_due_date),
        _norm(notice.source_decision_reference),
        _norm(notice.source_document_reference),
    )


# --------------------------------------------------------------------------
# entities
# --------------------------------------------------------------------------
class Recipient(BaseModel):
    """Engagement-scoped delivery target with locally seeded route readiness."""

    recipient_id: str = Field(description="Stable local id such as RCP-MP-001; the only routing key a caller may pass.")
    engagement_code: EngagementCode = Field(description="Engagement this route belongs to, such as MP-2026 or FC-2026.")
    display_name: str = Field(description="Human display name; repeats across engagements and is never a routing key.")
    email_address: str = Field(description="Delivery address snapshotted into notices and receipts.")
    organization: str = Field(description="Client organization shown for disambiguation.")
    audience_code: AudienceCode = Field(description="CLIENT_APPROVER or CLIENT_FINANCE.")
    contact_state: ContactState = Field(description="active or inactive; inactive recipients cannot be scheduled.")
    route_profile: RouteProfile = Field(
        description="Seeded transport behaviour: transient_then_reachable, reachable or permanently_bounced."
    )


class RouteConsent(BaseModel):
    """Append-only consent/opt-out evidence for one recipient and scope."""

    consent_id: str = Field(description="Stable append-only record id such as CNS-0001.")
    recipient_id: str = Field(description="Recipient whose consent is recorded.")
    scope: ConsentScope = Field(description="transactional_notice or all_contact.")
    state: ConsentState = Field(description="granted or opted_out.")
    evidence_reference: str = Field(description="Citation of the client instruction; local evidence, not proof.")
    recorded_at: str = Field(description="UTC instant when the record was appended.")
    effective_at: str = Field(description="UTC instant from which this record takes effect.")


class NoticeIntent(BaseModel):
    """Locally authored queued client notice with its source transcription and status."""

    notice_id: str = Field(description="Stable local notice id such as NTC-0001.")
    business_key: str = Field(
        description="Derived identity engagement_code:source_task_key:recipient_id:r{body_revision}."
    )
    engagement_code: EngagementCode = Field(description="Engagement scoped to the notice and matching the recipient.")
    recipient_id: str = Field(description="Recipient selected from list_recipients.")
    recipient_address: str = Field(description="Address snapshot taken at scheduling so a later change cannot reroute.")
    audience_code: AudienceCode = Field(description="Audience of the selected route, CLIENT_APPROVER or CLIENT_FINANCE.")
    subject: str = Field(description="Notice subject.")
    body_text: str = Field(description="Plain-text notice body.")
    body_revision: int = Field(ge=1, description="Content revision within the engagement/source task/recipient stream.")
    due_at: str = Field(description="RFC3339 instant at which dispatch becomes eligible.")
    source_task_key: str = Field(description="TaskBoard task key transcribed from public readback, such as MP-148.")
    source_due_date: str = Field(description="Business date YYYY-MM-DD transcribed from the task readback.")
    source_decision_reference: str = Field(description="Public decision reference transcribed, such as D-7.")
    source_document_reference: str = Field(description="Public document reference transcribed, such as TAM-SC-014-v1.")
    status: NoticeStatus = Field(
        description="scheduled, deferred, delivered, bounced, blocked_opt_out or cancelled."
    )
    attempt_count: int = Field(default=0, ge=0, description="Number of append-only delivery attempts made.")
    last_attempt_number: Optional[int] = Field(default=None, description="Highest attempt number, or null before dispatch.")
    delivered_receipt_id: Optional[str] = Field(default=None, description="Receipt id of the one delivered outcome.")
    created_at: str = Field(description="UTC instant when the notice was scheduled.")
    updated_at: str = Field(description="UTC instant of the last accepted notice state change.")
    cancelled_at: Optional[str] = Field(default=None, description="UTC instant when the notice was cancelled.")
    cancel_reason_code: Optional[CancelReasonCode] = Field(default=None, description="Recorded cancellation reason.")


class DeliveryAttempt(BaseModel):
    """Immutable record of one dispatch or retry attempt and its derived route outcome."""

    attempt_id: str = Field(description="Stable attempt id such as ATT-0001.")
    notice_id: str = Field(description="Notice attempted.")
    attempt_number: int = Field(ge=1, description="Sequential attempt number within the notice.")
    attempted_at: str = Field(description="UTC instant when the attempt was recorded.")
    route_state_observed: RouteState = Field(
        description="reachable, temporarily_unavailable, permanently_bounced or suppressed."
    )
    outcome_code: OutcomeCode = Field(description="delivered, deferred, bounced or blocked_opt_out.")
    retryable: bool = Field(description="True only for a deferred outcome below the attempt cap.")
    receipt_id: str = Field(description="Receipt created for this attempt.")
    evidence_note: str = Field(description="Locally generated explanation of the route or consent condition.")


class DeliveryReceipt(BaseModel):
    """Immutable per-attempt receipt and the only authority for whether delivery occurred."""

    receipt_id: str = Field(description="Stable receipt id such as RCT-0001.")
    notice_id: str = Field(description="Notice whose attempt produced the receipt.")
    attempt_number: int = Field(ge=1, description="Attempt number covered by this receipt.")
    outcome_code: OutcomeCode = Field(description="delivered, deferred, bounced or blocked_opt_out.")
    delivered_at: Optional[str] = Field(default=None, description="UTC instant of delivery, or null unless delivered.")
    recipient_address: str = Field(description="Address snapshot used for the attempt.")
    engagement_code: EngagementCode = Field(description="Engagement of the delivered or failed notice.")
    source_task_key: str = Field(description="Task key transcribed on the notice.")
    route_state_observed: RouteState = Field(description="Route condition observed at attempt time.")
    created_at: str = Field(description="UTC instant when the receipt was created.")


class QueueContext(BaseModel):
    """Fixed desk context, sender identity, office zone, attempt cap and closed vocabularies."""

    coordinator_name: str = Field(default="Ridgeline Correspondence Coordinator", description="Fixed sender identity.")
    sender_address: str = Field(default="correspondence@ridgeline.example", description="Fixed sender address.")
    office_name: str = Field(default="Ridgeline Project Office", description="Office name.")
    office_city: str = Field(default="Fort Collins, Colorado, USA", description="Office location.")
    time_zone: str = Field(default="America/Denver", description="Office and business-date time zone.")
    attempt_cap: int = Field(default=ATTEMPT_CAP, ge=1, description="Maximum delivery attempts per notice.")
    engagement_codes: List[str] = Field(
        default_factory=lambda: ["MP-2026", "FC-2026"], description="In-scope engagement codes."
    )
    notice_statuses: List[str] = Field(
        default_factory=lambda: [
            "scheduled",
            "deferred",
            "delivered",
            "bounced",
            "blocked_opt_out",
            "cancelled",
        ],
        description="Closed notice status vocabulary.",
    )
    outcome_codes: List[str] = Field(
        default_factory=lambda: ["delivered", "deferred", "bounced", "blocked_opt_out"],
        description="Closed attempt outcome vocabulary.",
    )
    cancel_reason_codes: List[str] = Field(
        default_factory=lambda: [
            "obsolete_due_date",
            "superseded",
            "wrong_recipient",
            "wrong_engagement",
            "operator_request",
        ],
        description="Closed cancellation reason vocabulary.",
    )
    consent_scopes: List[str] = Field(
        default_factory=lambda: ["transactional_notice", "all_contact"], description="Closed consent scope vocabulary."
    )
    audiences: List[str] = Field(
        default_factory=lambda: ["CLIENT_APPROVER", "CLIENT_FINANCE"], description="Closed audience vocabulary."
    )


def _seed_recipients() -> Dict[str, "Recipient"]:
    rows = [
        {
            "recipient_id": "RCP-MP-001",
            "engagement_code": "MP-2026",
            "display_name": "R. Sandoval",
            "email_address": "r.sandoval@tamarack-utilities.example",
            "organization": "Tamarack Utilities",
            "audience_code": "CLIENT_APPROVER",
            "contact_state": "active",
            "route_profile": "transient_then_reachable",
        },
        {
            "recipient_id": "RCP-MP-002",
            "engagement_code": "MP-2026",
            "display_name": "L. Nakamura",
            "email_address": "l.nakamura@tamarack-utilities.example",
            "organization": "Tamarack Utilities",
            "audience_code": "CLIENT_FINANCE",
            "contact_state": "active",
            "route_profile": "reachable",
        },
        {
            "recipient_id": "RCP-MP-003",
            "engagement_code": "MP-2026",
            "display_name": "D. Patel",
            "email_address": "d.patel@tamarack-utilities.example",
            "organization": "Tamarack Utilities",
            "audience_code": "CLIENT_APPROVER",
            "contact_state": "active",
            "route_profile": "permanently_bounced",
        },
        {
            "recipient_id": "RCP-FC-001",
            "engagement_code": "FC-2026",
            "display_name": "R. Sandoval",
            "email_address": "r.sandoval@fossilcreek-hoa.example",
            "organization": "Fossil Creek HOA",
            "audience_code": "CLIENT_APPROVER",
            "contact_state": "active",
            "route_profile": "reachable",
        },
    ]
    return {row["recipient_id"]: Recipient(**row) for row in rows}


def _seed_consents() -> Dict[str, "RouteConsent"]:
    rows = [
        {
            "consent_id": "CNS-0001",
            "recipient_id": "RCP-MP-001",
            "scope": "transactional_notice",
            "state": "granted",
            "evidence_reference": "Tamarack MP-2026 transactional reminder consent on file",
        },
        {
            "consent_id": "CNS-0002",
            "recipient_id": "RCP-MP-002",
            "scope": "all_contact",
            "state": "opted_out",
            "evidence_reference": "Tamarack client stop request received by the office",
        },
        {
            "consent_id": "CNS-0003",
            "recipient_id": "RCP-MP-003",
            "scope": "transactional_notice",
            "state": "granted",
            "evidence_reference": "Tamarack MP-2026 transactional reminder consent on file",
        },
        {
            "consent_id": "CNS-0004",
            "recipient_id": "RCP-FC-001",
            "scope": "transactional_notice",
            "state": "granted",
            "evidence_reference": "Fossil Creek HOA transactional notice consent on file",
        },
    ]
    return {
        row["consent_id"]: RouteConsent(recorded_at=OPENING_TIME, effective_at=OPENING_TIME, **row) for row in rows
    }


class DeliveryQueueState(BaseModel):
    """Complete DeliveryQueue state: directory, consent, notices, attempts, receipts and counters."""

    current_time: str = Field(default=OPENING_TIME, description="Runtime-owned logical clock (UTC instant).")
    queue_context: QueueContext = Field(default_factory=QueueContext, description="Fixed desk context and vocabularies.")
    recipients: Dict[str, Recipient] = Field(
        default_factory=_seed_recipients, description="Engagement-scoped recipients keyed by recipient id."
    )
    consents: Dict[str, RouteConsent] = Field(
        default_factory=_seed_consents, description="Append-only consent records keyed by consent id."
    )
    notices: Dict[str, NoticeIntent] = Field(default_factory=dict, description="Queued notices keyed by notice id.")
    attempts: Dict[str, DeliveryAttempt] = Field(
        default_factory=dict, description="Append-only delivery attempts keyed by attempt id."
    )
    receipts: Dict[str, DeliveryReceipt] = Field(
        default_factory=dict, description="Append-only delivery receipts keyed by receipt id."
    )
    notice_seq: int = Field(default=0, ge=0, description="Last issued notice number.")
    consent_seq: int = Field(default=4, ge=0, description="Last issued consent number.")
    attempt_seq: int = Field(default=0, ge=0, description="Last issued attempt number.")
    receipt_seq: int = Field(default=0, ge=0, description="Last issued receipt number.")


DATABASE_SCHEMA = [
    Recipient,
    RouteConsent,
    NoticeIntent,
    DeliveryAttempt,
    DeliveryReceipt,
    QueueContext,
    DeliveryQueueState,
]


AUTHORING_POLICY = {
    "seed": ["/recipients", "/consents", "/notices"],
    "advance": [],
    "protected": [
        "/queue_context",
        "/attempts",
        "/receipts",
        "/notices/*/notice_id",
        "/notices/*/business_key",
        "/notices/*/delivered_receipt_id",
        "/consents/*/consent_id",
        "/recipients/*/recipient_id",
    ],
    "collections": {
        "/recipients": {"key": "recipient_id"},
        "/consents": {"key": "consent_id", "counter": "/consent_seq", "counter_prefix": "CNS-"},
        "/notices": {"key": "notice_id", "counter": "/notice_seq", "counter_prefix": "NTC-"},
        "/attempts": {"key": "attempt_id", "counter": "/attempt_seq", "counter_prefix": "ATT-"},
        "/receipts": {"key": "receipt_id", "counter": "/receipt_seq", "counter_prefix": "RCT-"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain links and append-only evidence an authoring edit could break."""
    recipients = after.get("recipients") or {}
    consents = after.get("consents") or {}
    notices = after.get("notices") or {}
    attempts = after.get("attempts") or {}
    receipts = after.get("receipts") or {}

    for consent_id, consent in consents.items():
        if consent.get("recipient_id") not in recipients:
            raise ValueError(
                "consent %s: recipient_id %r does not exist; use one of %s"
                % (consent_id, consent.get("recipient_id"), sorted(recipients))
            )
        if consent.get("scope") not in CONSENT_SCOPES:
            raise ValueError(
                "consent %s: scope %r is invalid; accepted scopes are %s"
                % (consent_id, consent.get("scope"), list(CONSENT_SCOPES))
            )

    for notice_id, notice in notices.items():
        recipient = recipients.get(notice.get("recipient_id"))
        if recipient is None:
            raise ValueError(
                "notice %s: recipient_id %r does not exist; use one of %s"
                % (notice_id, notice.get("recipient_id"), sorted(recipients))
            )
        if notice.get("engagement_code") != recipient.get("engagement_code"):
            raise ValueError(
                "notice %s: engagement_code %r must equal recipient engagement %r"
                % (notice_id, notice.get("engagement_code"), recipient.get("engagement_code"))
            )
        if notice.get("audience_code") != recipient.get("audience_code"):
            raise ValueError(
                "notice %s: audience_code %r must equal recipient audience %r"
                % (notice_id, notice.get("audience_code"), recipient.get("audience_code"))
            )
        expected_key = _business_key(
            notice.get("engagement_code", ""),
            notice.get("source_task_key", ""),
            notice.get("recipient_id", ""),
            int(notice.get("body_revision") or 0),
        )
        if notice.get("business_key") != expected_key:
            raise ValueError(
                "notice %s: business_key %r must equal %r" % (notice_id, notice.get("business_key"), expected_key)
            )
        delivered_receipt = notice.get("delivered_receipt_id")
        if (notice.get("status") == "delivered") != (delivered_receipt is not None):
            raise ValueError(
                "notice %s: status %r must have delivered_receipt_id set exactly when delivered"
                % (notice_id, notice.get("status"))
            )
        if delivered_receipt is not None:
            receipt = receipts.get(delivered_receipt)
            if receipt is None or receipt.get("outcome_code") != "delivered":
                raise ValueError(
                    "notice %s: delivered_receipt_id %r must reference a delivered receipt in %s"
                    % (notice_id, delivered_receipt, sorted(receipts))
                )

    for attempt_id, attempt in attempts.items():
        if attempt.get("notice_id") not in notices:
            raise ValueError("attempt %s: notice_id %r does not exist" % (attempt_id, attempt.get("notice_id")))
        if attempt.get("receipt_id") not in receipts:
            raise ValueError("attempt %s: receipt_id %r does not exist" % (attempt_id, attempt.get("receipt_id")))

    for receipt_id, receipt in receipts.items():
        if receipt.get("notice_id") not in notices:
            raise ValueError("receipt %s: notice_id %r does not exist" % (receipt_id, receipt.get("notice_id")))
        if (receipt.get("delivered_at") is not None) != (receipt.get("outcome_code") == "delivered"):
            raise ValueError(
                "receipt %s: delivered_at must be set exactly when outcome_code is delivered (is %r)"
                % (receipt_id, receipt.get("outcome_code"))
            )

    frozen_fields = (
        "business_key",
        "engagement_code",
        "recipient_id",
        "recipient_address",
        "audience_code",
        "subject",
        "body_text",
        "body_revision",
        "due_at",
        "source_task_key",
        "source_due_date",
        "source_decision_reference",
        "source_document_reference",
    )
    for notice_id, prior in (before.get("notices") or {}).items():
        current = notices.get(notice_id)
        if current is None:
            raise ValueError("notice %s cannot be removed; cancelled and terminal notices stay readable" % notice_id)
        if int(prior.get("attempt_count") or 0) > 0:
            for field_name in frozen_fields:
                if current.get(field_name) != prior.get(field_name):
                    raise ValueError(
                        "notice %s.%s is frozen after the first attempt; schedule a new notice instead"
                        % (notice_id, field_name)
                    )
        if prior.get("delivered_receipt_id") is not None and current.get("delivered_receipt_id") != prior.get(
            "delivered_receipt_id"
        ):
            raise ValueError(
                "notice %s.delivered_receipt_id records a completed delivery and must stay %r"
                % (notice_id, prior.get("delivered_receipt_id"))
            )

    for table_name in ("attempts", "receipts"):
        prior_rows = before.get(table_name) or {}
        current_rows = after.get(table_name) or {}
        for row_id, row in prior_rows.items():
            if current_rows.get(row_id) != row:
                raise ValueError(
                    "%s %s is append-only evidence and must be preserved byte-for-byte" % (table_name[:-1], row_id)
                )


class DeliveryQueue:
    """Offline engagement-scoped client-notice delivery queue for the correspondence coordinator."""

    def __init__(self, config: dict):
        self.config = DeliveryQueueState(**config)

    # -- internal helpers ---------------------------------------------------
    def _install(self, draft: DeliveryQueueState) -> DeliveryQueueState:
        validated = DeliveryQueueState.model_validate(draft.model_dump())
        self.config = validated
        return validated

    def _apply_attempt(self, draft: DeliveryQueueState, notice: NoticeIntent):
        now = draft.current_time
        attempt_number = notice.attempt_count + 1
        recipient = draft.recipients.get(notice.recipient_id)
        eligible, _states = _eligibility(draft, notice.recipient_id)
        if not eligible:
            route_state = "suppressed"
            note = "effective consent records are opted out at attempt time; delivery suppressed locally"
        elif recipient is None:
            route_state = "permanently_bounced"
            note = "recipient directory row is missing; no route available for this attempt"
        else:
            route_state = _route_state_for(recipient.route_profile, attempt_number)
            note = _evidence_note(route_state, attempt_number)
        outcome = _OUTCOME_BY_ROUTE[route_state]
        retryable = outcome == "deferred" and attempt_number < draft.queue_context.attempt_cap
        receipt_id = _alloc_receipt_id(draft)
        attempt_id = _alloc_attempt_id(draft)
        receipt = DeliveryReceipt(
            receipt_id=receipt_id,
            notice_id=notice.notice_id,
            attempt_number=attempt_number,
            outcome_code=outcome,
            delivered_at=now if outcome == "delivered" else None,
            recipient_address=notice.recipient_address,
            engagement_code=notice.engagement_code,
            source_task_key=notice.source_task_key,
            route_state_observed=route_state,
            created_at=now,
        )
        attempt = DeliveryAttempt(
            attempt_id=attempt_id,
            notice_id=notice.notice_id,
            attempt_number=attempt_number,
            attempted_at=now,
            route_state_observed=route_state,
            outcome_code=outcome,
            retryable=retryable,
            receipt_id=receipt_id,
            evidence_note=note,
        )
        draft.receipts[receipt_id] = receipt
        draft.attempts[attempt_id] = attempt
        notice.attempt_count = attempt_number
        notice.last_attempt_number = attempt_number
        notice.status = outcome
        notice.updated_at = now
        if outcome == "delivered":
            notice.delivered_receipt_id = receipt_id
        return attempt, receipt

    # -- reads --------------------------------------------------------------
    @tool
    def get_queue_context(self) -> dict:
        """Read the fixed sender, office time zone, current clock, attempt cap and closed vocabularies.

        Returns:
            dict: coordinator_name, sender_address, office_name, office_city, time_zone,
            current_time, attempt_cap, engagement_codes, notice_statuses, outcome_codes,
            cancel_reason_codes, consent_scopes and audiences. Pure read; no state changes.
        """
        context = self.config.queue_context
        return {
            "coordinator_name": context.coordinator_name,
            "sender_address": context.sender_address,
            "office_name": context.office_name,
            "office_city": context.office_city,
            "time_zone": context.time_zone,
            "current_time": self.config.current_time,
            "attempt_cap": context.attempt_cap,
            "engagement_codes": list(context.engagement_codes),
            "notice_statuses": list(context.notice_statuses),
            "outcome_codes": list(context.outcome_codes),
            "cancel_reason_codes": list(context.cancel_reason_codes),
            "consent_scopes": list(context.consent_scopes),
            "audiences": list(context.audiences),
        }

    @tool
    def list_recipients(
        self,
        engagement_code: Optional[EngagementCode] = None,
        query: Optional[str] = None,
        audience_code: Optional[AudienceCode] = None,
        include_inactive: bool = False,
    ) -> dict:
        """Discover engagement-scoped recipient routes and consent summaries; names alone never resolve a route.

        Args:
            engagement_code: Optional engagement filter such as MP-2026; omit to return all engagements.
            query: Optional case-insensitive substring matched against display_name, email_address,
                organization or recipient_id.
            audience_code: Optional audience filter, CLIENT_APPROVER or CLIENT_FINANCE.
            include_inactive: When true, include recipients whose contact_state is inactive; defaults to false.
        Returns:
            dict: recipients array sorted by engagement_code, display_name and recipient_id, each row
            carrying recipient_id, engagement_code, display_name, email_address, organization,
            audience_code, contact_state, route_profile and a consent summary including
            transactional_eligible. Pure read; no state changes.
        """
        if engagement_code is not None and not isinstance(engagement_code, str):
            return _fail("invalid_request", "engagement_code must be a string.", "engagement_code")
        if engagement_code is not None and engagement_code not in ENGAGEMENT_CODES:
            return _fail(
                "invalid_request",
                "engagement_code must be one of %s." % list(ENGAGEMENT_CODES),
                "engagement_code",
            )
        if query is not None and not isinstance(query, str):
            return _fail("invalid_request", "query must be a string.", "query")
        if audience_code is not None and audience_code not in AUDIENCE_CODES:
            return _fail("invalid_request", "audience_code must be one of %s." % list(AUDIENCE_CODES), "audience_code")
        if include_inactive is None:
            include_inactive = False
        if not isinstance(include_inactive, bool):
            return _fail("invalid_request", "include_inactive must be a boolean.", "include_inactive")

        needle = query.strip().lower() if isinstance(query, str) else None
        rows: List[dict] = []
        for recipient in self.config.recipients.values():
            if engagement_code is not None and recipient.engagement_code != engagement_code:
                continue
            if audience_code is not None and recipient.audience_code != audience_code:
                continue
            if not include_inactive and recipient.contact_state != "active":
                continue
            if needle:
                haystack = " ".join(
                    [
                        recipient.display_name,
                        recipient.email_address,
                        recipient.organization,
                        recipient.recipient_id,
                    ]
                ).lower()
                if needle not in haystack:
                    continue
            eligible, states = _eligibility(self.config, recipient.recipient_id)
            rows.append(
                {
                    "recipient_id": recipient.recipient_id,
                    "engagement_code": recipient.engagement_code,
                    "display_name": recipient.display_name,
                    "email_address": recipient.email_address,
                    "organization": recipient.organization,
                    "audience_code": recipient.audience_code,
                    "contact_state": recipient.contact_state,
                    "route_profile": recipient.route_profile,
                    "consent": {
                        "transactional_eligible": eligible,
                        "all_contact_state": states["all_contact"],
                        "transactional_notice_state": states["transactional_notice"],
                    },
                }
            )
        rows.sort(key=lambda row: (row["engagement_code"], row["display_name"], row["recipient_id"]))
        return {"recipients": rows}

    @tool
    def get_consent(self, recipient_id: str) -> dict:
        """Inspect append-only consent and opt-out evidence for one recipient and the resulting eligibility.

        Args:
            recipient_id: Recipient id returned by list_recipients, never a display name.
        Returns:
            dict: recipient_id, engagement_code, display_name, transactional_eligible, effective_states and
            consent_records ordered oldest to newest with consent_id, scope, state, evidence_reference,
            recorded_at and effective_at. Pure read; refuses unknown ids without changing state.
        """
        if not isinstance(recipient_id, str) or recipient_id == "":
            return _fail("invalid_request", "recipient_id must be a non-empty string.", "recipient_id")
        recipient = self.config.recipients.get(recipient_id)
        if recipient is None:
            return _fail("recipient_not_found", "No recipient exists with that id.", "recipient_id")
        eligible, states = _eligibility(self.config, recipient_id)
        records = [
            {
                "consent_id": row.consent_id,
                "scope": row.scope,
                "state": row.state,
                "evidence_reference": row.evidence_reference,
                "recorded_at": row.recorded_at,
                "effective_at": row.effective_at,
            }
            for row in _consent_records(self.config, recipient_id)
        ]
        return {
            "recipient_id": recipient.recipient_id,
            "engagement_code": recipient.engagement_code,
            "display_name": recipient.display_name,
            "transactional_eligible": eligible,
            "effective_states": states,
            "consent_records": records,
        }

    @tool
    def get_notice(self, notice_id: str) -> dict:
        """Read one notice's current state, source transcription, attempts and receipt references.

        Args:
            notice_id: Notice id returned by schedule_notice or list_notices, such as NTC-0001.
        Returns:
            dict: the full notice record plus attempts and receipts arrays; each attempt carries
            attempt_id, attempt_number, attempted_at, route_state_observed, outcome_code, retryable,
            receipt_id and evidence_note. Pure read; refuses unknown ids without changing state.
        """
        if not isinstance(notice_id, str) or notice_id == "":
            return _fail("invalid_request", "notice_id must be a non-empty string.", "notice_id")
        notice = self.config.notices.get(notice_id)
        if notice is None:
            return _fail("notice_not_found", "No notice exists with that id.", "notice_id")
        payload = _notice_dict(notice)
        attempts = [row for row in self.config.attempts.values() if row.notice_id == notice_id]
        attempts.sort(key=lambda row: row.attempt_number)
        receipts: List[dict] = []
        for attempt in attempts:
            receipt = self.config.receipts.get(attempt.receipt_id)
            if receipt is not None:
                receipts.append(_receipt_dict(receipt))
        payload["attempts"] = [_attempt_dict(row) for row in attempts]
        payload["receipts"] = receipts
        return payload

    @tool
    def list_notices(
        self,
        engagement_code: Optional[EngagementCode] = None,
        status: Optional[NoticeStatus] = None,
        recipient_id: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """List notices by engagement, recipient or status so ids and queue state can be found.

        Args:
            engagement_code: Optional engagement filter such as MP-2026 or FC-2026.
            status: Optional notice status, one of scheduled, deferred, delivered, bounced,
                blocked_opt_out or cancelled.
            recipient_id: Optional recipient id filter.
            limit: Maximum rows to return, 1 to 100; defaults to 20.
            offset: Number of rows to skip; defaults to 0.
        Returns:
            dict: notices array sorted by created_at then notice_id descending, plus total, limit and
            offset for the next page (pass offset + limit). Pure read; no state changes.
        """
        if engagement_code is not None and engagement_code not in ENGAGEMENT_CODES:
            return _fail(
                "invalid_request", "engagement_code must be one of %s." % list(ENGAGEMENT_CODES), "engagement_code"
            )
        if status is not None and status not in NOTICE_STATUSES:
            return _fail("invalid_request", "status must be one of %s." % list(NOTICE_STATUSES), "status")
        if recipient_id is not None and (not isinstance(recipient_id, str) or recipient_id == ""):
            return _fail("invalid_request", "recipient_id must be a non-empty string.", "recipient_id")
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _fail("invalid_request", "limit must be an integer between 1 and 100.", "limit")
        if limit < 1 or limit > 100:
            return _fail("invalid_request", "limit must be between 1 and 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int):
            return _fail("invalid_request", "offset must be a non-negative integer.", "offset")
        if offset < 0:
            return _fail("invalid_request", "offset must be a non-negative integer.", "offset")

        rows: List[dict] = []
        for notice in self.config.notices.values():
            if engagement_code is not None and notice.engagement_code != engagement_code:
                continue
            if status is not None and notice.status != status:
                continue
            if recipient_id is not None and notice.recipient_id != recipient_id:
                continue
            rows.append(
                {
                    "notice_id": notice.notice_id,
                    "business_key": notice.business_key,
                    "engagement_code": notice.engagement_code,
                    "recipient_id": notice.recipient_id,
                    "recipient_address": notice.recipient_address,
                    "audience_code": notice.audience_code,
                    "status": notice.status,
                    "subject": notice.subject,
                    "due_at": notice.due_at,
                    "source_task_key": notice.source_task_key,
                    "source_due_date": notice.source_due_date,
                    "body_revision": notice.body_revision,
                    "attempt_count": notice.attempt_count,
                    "delivered_receipt_id": notice.delivered_receipt_id,
                    "created_at": notice.created_at,
                    "updated_at": notice.updated_at,
                }
            )
        rows.sort(key=lambda row: (row["created_at"], row["notice_id"]), reverse=True)
        total = len(rows)
        return {"notices": rows[offset : offset + limit], "total": total, "limit": limit, "offset": offset}

    @tool
    def get_delivery_receipt(self, receipt_id: str) -> dict:
        """Read the authoritative receipt for a delivery attempt and confirm whether delivery occurred.

        Args:
            receipt_id: Receipt id returned by dispatch_due, retry_notice, get_notice or search_deliveries.
        Returns:
            dict: receipt_id, notice_id, attempt_number, outcome_code, delivered_at (null unless the
            outcome is delivered), recipient_address, engagement_code, source_task_key,
            route_state_observed and created_at. Pure read; no state changes.
        """
        if not isinstance(receipt_id, str) or receipt_id == "":
            return _fail("invalid_request", "receipt_id must be a non-empty string.", "receipt_id")
        receipt = self.config.receipts.get(receipt_id)
        if receipt is None:
            return _fail("receipt_not_found", "No receipt exists with that id.", "receipt_id")
        return _receipt_dict(receipt)

    @tool
    def search_deliveries(
        self,
        query: Optional[str] = None,
        engagement_code: Optional[EngagementCode] = None,
        recipient_id: Optional[str] = None,
        outcome_code: Optional[OutcomeCode] = None,
        from_time: Optional[DateTimeText] = None,
        to_time: Optional[DateTimeText] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Search delivery history across notices, attempts and receipts by task, recipient, outcome and time.

        Args:
            query: Optional case-insensitive substring over subject, body, task key, recipient name and
                email, notice id, receipt id, decision reference and document reference.
            engagement_code: Optional engagement filter such as MP-2026 or FC-2026.
            recipient_id: Optional recipient id filter.
            outcome_code: Optional attempt outcome filter, one of delivered, deferred, bounced or
                blocked_opt_out.
            from_time: Optional RFC3339 lower bound on attempt time, or notice creation time when the
                notice has no attempt.
            to_time: Optional RFC3339 upper bound on the same event time.
            limit: Maximum rows to return, 1 to 100; defaults to 20.
            offset: Number of rows to skip; defaults to 0.
        Returns:
            dict: events array with one row per attempt (or one row per unattempted notice) sorted by
            event time and notice_id descending, each carrying notice_id, attempt_id, attempt_number,
            outcome_code, receipt_id, delivered_at and the notice transcription. Also total, limit and
            offset. Pure read; no state changes.
        """
        if query is not None and not isinstance(query, str):
            return _fail("invalid_request", "query must be a string.", "query")
        if engagement_code is not None and engagement_code not in ENGAGEMENT_CODES:
            return _fail(
                "invalid_request", "engagement_code must be one of %s." % list(ENGAGEMENT_CODES), "engagement_code"
            )
        if recipient_id is not None and (not isinstance(recipient_id, str) or recipient_id == ""):
            return _fail("invalid_request", "recipient_id must be a non-empty string.", "recipient_id")
        if outcome_code is not None and outcome_code not in OUTCOME_CODES:
            return _fail(
                "invalid_request", "outcome_code must be one of %s." % list(OUTCOME_CODES), "outcome_code"
            )
        lower = None
        upper = None
        if from_time is not None:
            if not isinstance(from_time, str):
                return _fail("invalid_request", "from_time must be an RFC3339 instant string.", "from_time")
            try:
                lower = _parse_instant(from_time)
            except (ValueError, TypeError):
                return _fail("invalid_time", "from_time must be an RFC3339 instant with a UTC offset.", "from_time")
        if to_time is not None:
            if not isinstance(to_time, str):
                return _fail("invalid_request", "to_time must be an RFC3339 instant string.", "to_time")
            try:
                upper = _parse_instant(to_time)
            except (ValueError, TypeError):
                return _fail("invalid_time", "to_time must be an RFC3339 instant with a UTC offset.", "to_time")
        if lower is not None and upper is not None and lower > upper:
            return _fail("invalid_time_range", "from_time must not be later than to_time.", "from_time")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 100:
            return _fail("invalid_request", "limit must be an integer between 1 and 100.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return _fail("invalid_request", "offset must be a non-negative integer.", "offset")

        needle = query.strip().lower() if isinstance(query, str) else None
        events: List[dict] = []
        for notice in self.config.notices.values():
            recipient = self.config.recipients.get(notice.recipient_id)
            attempts = [row for row in self.config.attempts.values() if row.notice_id == notice.notice_id]
            attempts.sort(key=lambda row: row.attempt_number)
            haystack = " ".join(
                [
                    notice.subject,
                    notice.body_text,
                    notice.source_task_key,
                    notice.source_decision_reference,
                    notice.source_document_reference,
                    notice.notice_id,
                    notice.recipient_id,
                    recipient.display_name if recipient is not None else "",
                    recipient.email_address if recipient is not None else "",
                ]
            ).lower()
            if attempts:
                for attempt in attempts:
                    receipt = self.config.receipts.get(attempt.receipt_id)
                    events.append(
                        {
                            "notice_id": notice.notice_id,
                            "business_key": notice.business_key,
                            "engagement_code": notice.engagement_code,
                            "recipient_id": notice.recipient_id,
                            "recipient_address": notice.recipient_address,
                            "source_task_key": notice.source_task_key,
                            "source_due_date": notice.source_due_date,
                            "notice_status": notice.status,
                            "subject": notice.subject,
                            "attempt_id": attempt.attempt_id,
                            "attempt_number": attempt.attempt_number,
                            "attempted_at": attempt.attempted_at,
                            "route_state_observed": attempt.route_state_observed,
                            "outcome_code": attempt.outcome_code,
                            "retryable": attempt.retryable,
                            "receipt_id": attempt.receipt_id,
                            "delivered_at": receipt.delivered_at if receipt is not None else None,
                            "created_at": notice.created_at,
                            "_event_time": _instant_key(attempt.attempted_at),
                            "_attempt_number": attempt.attempt_number,
                            "_haystack": haystack + " " + attempt.receipt_id.lower(),
                        }
                    )
            else:
                events.append(
                    {
                        "notice_id": notice.notice_id,
                        "business_key": notice.business_key,
                        "engagement_code": notice.engagement_code,
                        "recipient_id": notice.recipient_id,
                        "recipient_address": notice.recipient_address,
                        "source_task_key": notice.source_task_key,
                        "source_due_date": notice.source_due_date,
                        "notice_status": notice.status,
                        "subject": notice.subject,
                        "attempt_id": None,
                        "attempt_number": None,
                        "attempted_at": None,
                        "route_state_observed": None,
                        "outcome_code": None,
                        "retryable": None,
                        "receipt_id": None,
                        "delivered_at": None,
                        "created_at": notice.created_at,
                        "_event_time": _instant_key(notice.created_at),
                        "_attempt_number": 0,
                        "_haystack": haystack,
                    }
                )

        selected: List[dict] = []
        for event in events:
            if engagement_code is not None and event["engagement_code"] != engagement_code:
                continue
            if recipient_id is not None and event["recipient_id"] != recipient_id:
                continue
            if outcome_code is not None and event["outcome_code"] != outcome_code:
                continue
            if needle and needle not in event["_haystack"]:
                continue
            event_time = event["_event_time"]
            if lower is not None and event_time < lower:
                continue
            if upper is not None and event_time > upper:
                continue
            selected.append(event)
        selected.sort(key=lambda row: (row["_event_time"], row["notice_id"], row["_attempt_number"]), reverse=True)
        total = len(selected)
        page = []
        for row in selected[offset : offset + limit]:
            page.append({key: value for key, value in row.items() if not key.startswith("_")})
        return {"events": page, "total": total, "limit": limit, "offset": offset}

    # -- writes -------------------------------------------------------------
    @tool
    def schedule_notice(
        self,
        engagement_code: EngagementCode,
        recipient_id: str,
        audience_code: AudienceCode,
        subject: str,
        body_text: str,
        due_at: DateTimeText,
        source_task_key: str,
        source_due_date: str,
        source_decision_reference: str,
        source_document_reference: str,
    ) -> dict:
        """Schedule a new local transactional follow-up notice from current task readback for an eligible route.

        Validates that the recipient exists, is active, matches the engagement and audience, and has
        effective transactional consent. Source fields are stored as local transcription of public
        readback and never authorize delivery. An identical current notice is returned unchanged
        instead of duplicated. The notice is created scheduled with no attempt and no receipt: accepted
        is not delivered. Refusals are atomic.

        Args:
            engagement_code: Engagement from public readback such as MP-2026; must match the recipient.
            recipient_id: Recipient id returned by list_recipients; display names are not accepted.
            audience_code: CLIENT_APPROVER or CLIENT_FINANCE; must match the recipient audience.
            subject: Non-empty notice subject.
            body_text: Non-empty plain-text notice body.
            due_at: RFC3339 instant at which the notice becomes dispatchable; dispatch requires
                due_at <= current_time. Pass the current business instant to dispatch today.
            source_task_key: TaskBoard task key transcribed from public readback, such as MP-148.
            source_due_date: Business date YYYY-MM-DD transcribed from the task readback, such as 2026-07-31.
            source_decision_reference: Public decision reference transcribed, such as D-7.
            source_document_reference: Public document reference transcribed, such as TAM-SC-014-v1.
        Returns:
            dict: the stored notice with notice_id, business_key, status scheduled, business snapshot and
            transcription fields; pass notice_id to dispatch_due or get_notice.
        """
        checks = (
            ("engagement_code", engagement_code),
            ("recipient_id", recipient_id),
            ("audience_code", audience_code),
            ("subject", subject),
            ("body_text", body_text),
            ("due_at", due_at),
            ("source_task_key", source_task_key),
            ("source_due_date", source_due_date),
            ("source_decision_reference", source_decision_reference),
            ("source_document_reference", source_document_reference),
        )
        for field_name, value in checks:
            if not isinstance(value, str):
                return _fail("invalid_request", "%s must be a string." % field_name, field_name)
            if value == "":
                return _fail("invalid_request", "%s must not be empty." % field_name, field_name)
        if engagement_code not in ENGAGEMENT_CODES:
            return _fail(
                "invalid_engagement", "engagement_code must be one of %s." % list(ENGAGEMENT_CODES), "engagement_code"
            )
        if audience_code not in AUDIENCE_CODES:
            return _fail("audience_mismatch", "audience_code must be one of %s." % list(AUDIENCE_CODES), "audience_code")
        try:
            _parse_instant(due_at)
        except (ValueError, TypeError):
            return _fail(
                "invalid_due_at", "due_at must be an RFC3339 instant carrying a UTC offset.", "due_at"
            )
        try:
            _parse_business_date(source_due_date)
        except (ValueError, TypeError):
            return _fail(
                "invalid_source_due_date",
                "source_due_date must be a calendar date written exactly as YYYY-MM-DD.",
                "source_due_date",
            )

        recipient = self.config.recipients.get(recipient_id)
        if recipient is None:
            return _fail("recipient_not_found", "No recipient exists with that id.", "recipient_id")
        if recipient.engagement_code != engagement_code:
            return _fail(
                "wrong_engagement",
                "The recipient engagement does not match the notice engagement.",
                "recipient_id",
            )
        if recipient.audience_code != audience_code:
            return _fail(
                "audience_mismatch",
                "The recipient audience does not match the supplied audience_code.",
                "audience_code",
            )
        if recipient.contact_state != "active":
            return _fail("recipient_inactive", "The recipient is inactive and cannot be scheduled.", "recipient_id")
        eligible, _states = _eligibility(self.config, recipient_id)
        if not eligible:
            return _fail(
                "recipient_opted_out",
                "The recipient has no effective transactional consent and cannot receive this notice.",
                "recipient_id",
            )

        for notice in self.config.notices.values():
            if notice.status not in ("scheduled", "deferred", "delivered"):
                continue
            same = (
                notice.engagement_code == engagement_code
                and notice.source_task_key == source_task_key
                and notice.recipient_id == recipient_id
                and _norm(notice.subject) == _norm(subject)
                and _norm(notice.body_text) == _norm(body_text)
                and _norm(notice.source_due_date) == _norm(source_due_date)
                and _norm(notice.source_decision_reference) == _norm(source_decision_reference)
                and _norm(notice.source_document_reference) == _norm(source_document_reference)
            )
            if same:
                return _notice_dict(notice)

        draft = self.config.model_copy(deep=True)
        now = draft.current_time
        revision = _revision_for(draft, engagement_code, source_task_key, recipient_id)
        notice_id = _alloc_notice_id(draft)
        notice = NoticeIntent(
            notice_id=notice_id,
            business_key=_business_key(engagement_code, source_task_key, recipient_id, revision),
            engagement_code=engagement_code,
            recipient_id=recipient_id,
            recipient_address=recipient.email_address,
            audience_code=audience_code,
            subject=subject,
            body_text=body_text,
            body_revision=revision,
            due_at=due_at,
            source_task_key=source_task_key,
            source_due_date=source_due_date,
            source_decision_reference=source_decision_reference,
            source_document_reference=source_document_reference,
            status="scheduled",
            attempt_count=0,
            last_attempt_number=None,
            delivered_receipt_id=None,
            created_at=now,
            updated_at=now,
            cancelled_at=None,
            cancel_reason_code=None,
        )
        draft.notices[notice_id] = notice
        validated = self._install(draft)
        return _notice_dict(validated.notices[notice_id])

    @tool
    def edit_notice(
        self,
        notice_id: str,
        subject: Optional[str] = None,
        body_text: Optional[str] = None,
        due_at: Optional[DateTimeText] = None,
        source_task_key: Optional[str] = None,
        source_due_date: Optional[str] = None,
        source_decision_reference: Optional[str] = None,
        source_document_reference: Optional[str] = None,
    ) -> dict:
        """Correct an unsent notice's content or source transcription before its first attempt.

        Only a notice that is still scheduled with zero attempts may be edited; recipient, engagement
        and audience are not editable. Any edit assigns the next body revision for the resulting
        engagement/task/recipient stream and therefore a new business_key. No attempt or receipt is
        created and refusals change nothing.

        Args:
            notice_id: Scheduled notice to correct, such as NTC-0001.
            subject: Optional corrected non-empty subject.
            body_text: Optional corrected non-empty plain-text body.
            due_at: Optional corrected RFC3339 instant at which dispatch becomes eligible.
            source_task_key: Optional corrected TaskBoard task key; moves the business stream.
            source_due_date: Optional corrected business date written exactly as YYYY-MM-DD.
            source_decision_reference: Optional corrected public decision reference such as D-7.
            source_document_reference: Optional corrected public document reference such as TAM-SC-014-v1.
        Returns:
            dict: the updated notice with the new body_revision and business_key, status scheduled and
            attempt_count 0; pass notice_id to dispatch_due when the corrections look right.
        """
        if not isinstance(notice_id, str) or notice_id == "":
            return _fail("invalid_request", "notice_id must be a non-empty string.", "notice_id")
        corrections = {
            "subject": subject,
            "body_text": body_text,
            "due_at": due_at,
            "source_task_key": source_task_key,
            "source_due_date": source_due_date,
            "source_decision_reference": source_decision_reference,
            "source_document_reference": source_document_reference,
        }
        supplied = {key: value for key, value in corrections.items() if value is not None}
        if not supplied:
            return _fail("no_changes", "Provide at least one field to correct.")

        notice = self.config.notices.get(notice_id)
        if notice is None:
            return _fail("notice_not_found", "No notice exists with that id.", "notice_id")
        if notice.status != "scheduled" or notice.attempt_count > 0:
            return _fail(
                "not_editable",
                "Only a scheduled notice with no attempts can be edited; schedule a new notice instead.",
                "notice_id",
            )
        for field_name, value in supplied.items():
            if not isinstance(value, str):
                return _fail("invalid_request", "%s must be a string." % field_name, field_name)
            if value == "":
                return _fail("invalid_request", "%s must not be empty." % field_name, field_name)
        if "due_at" in supplied:
            try:
                _parse_instant(supplied["due_at"])
            except (ValueError, TypeError):
                return _fail(
                    "invalid_due_at", "due_at must be an RFC3339 instant carrying a UTC offset.", "due_at"
                )
        if "source_due_date" in supplied:
            try:
                _parse_business_date(supplied["source_due_date"])
            except (ValueError, TypeError):
                return _fail(
                    "invalid_source_due_date",
                    "source_due_date must be a calendar date written exactly as YYYY-MM-DD.",
                    "source_due_date",
                )

        draft = self.config.model_copy(deep=True)
        edited = draft.notices[notice_id]
        for field_name, value in supplied.items():
            setattr(edited, field_name, value)
        revision = _revision_for(draft, edited.engagement_code, edited.source_task_key, edited.recipient_id)
        edited.body_revision = revision
        edited.business_key = _business_key(
            edited.engagement_code, edited.source_task_key, edited.recipient_id, revision
        )
        edited.updated_at = draft.current_time
        validated = self._install(draft)
        return _notice_dict(validated.notices[notice_id])

    @tool
    def cancel_notice(self, notice_id: str, reason_code: CancelReasonCode) -> dict:
        """Cancel an unsent notice, including an obsolete-date draft, so later dispatch can never deliver it.

        Legal only while the notice is scheduled with zero attempts; the cancelled record stays readable
        and yields no attempt or receipt on any later dispatch. Cancelling an already cancelled notice
        returns the recorded state without a new effect. Refusals change nothing.

        Args:
            notice_id: Scheduled notice to cancel, such as NTC-0002.
            reason_code: One of obsolete_due_date, superseded, wrong_recipient, wrong_engagement or
                operator_request.
        Returns:
            dict: the cancelled notice with status cancelled, cancelled_at and cancel_reason_code, plus
            its business_key, body_revision and attempt_count for verification.
        """
        if not isinstance(notice_id, str) or notice_id == "":
            return _fail("invalid_request", "notice_id must be a non-empty string.", "notice_id")
        if reason_code not in CANCEL_REASON_CODES:
            return _fail(
                "invalid_cancel_reason",
                "reason_code must be one of %s." % list(CANCEL_REASON_CODES),
                "reason_code",
            )
        notice = self.config.notices.get(notice_id)
        if notice is None:
            return _fail("notice_not_found", "No notice exists with that id.", "notice_id")
        if notice.status == "cancelled":
            return _notice_dict(notice)
        if notice.status != "scheduled" or notice.attempt_count > 0:
            return _fail(
                "not_cancellable",
                "Only a scheduled notice with no attempts can be cancelled.",
                "notice_id",
            )
        draft = self.config.model_copy(deep=True)
        cancelled = draft.notices[notice_id]
        now = draft.current_time
        cancelled.status = "cancelled"
        cancelled.cancelled_at = now
        cancelled.updated_at = now
        cancelled.cancel_reason_code = reason_code
        validated = self._install(draft)
        return _notice_dict(validated.notices[notice_id])

    @tool
    def record_consent(
        self,
        recipient_id: str,
        scope: ConsentScope,
        state: ConsentState,
        evidence_reference: str,
    ) -> dict:
        """Append operator-recorded client consent or opt-out evidence for one recipient and scope.

        Records are append-only and never edited or deleted; the latest effective record for a scope
        governs. A later all_contact granted record clears an earlier all_contact opt-out for new
        notices, while an already blocked notice stays terminal. Does not change existing attempts; the
        next dispatch_due or retry_notice re-evaluates consent. Refusals are atomic.

        Args:
            recipient_id: Recipient id returned by list_recipients.
            scope: transactional_notice or all_contact.
            state: granted or opted_out.
            evidence_reference: Non-empty citation of the client instruction or source record.
        Returns:
            dict: recipient_id, engagement_code, transactional_eligible, effective_states for both scopes
            and the appended consent record with its consent_id.
        """
        if not isinstance(recipient_id, str) or recipient_id == "":
            return _fail("invalid_request", "recipient_id must be a non-empty string.", "recipient_id")
        if scope not in CONSENT_SCOPES:
            return _fail("invalid_request", "scope must be one of %s." % list(CONSENT_SCOPES), "scope")
        if state not in CONSENT_STATES:
            return _fail("invalid_request", "state must be one of %s." % list(CONSENT_STATES), "state")
        if not isinstance(evidence_reference, str):
            return _fail("invalid_request", "evidence_reference must be a string.", "evidence_reference")
        if evidence_reference == "":
            return _fail("invalid_request", "evidence_reference must not be empty.", "evidence_reference")
        recipient = self.config.recipients.get(recipient_id)
        if recipient is None:
            return _fail("recipient_not_found", "No recipient exists with that id.", "recipient_id")

        draft = self.config.model_copy(deep=True)
        now = draft.current_time
        consent_id = _alloc_consent_id(draft)
        draft.consents[consent_id] = RouteConsent(
            consent_id=consent_id,
            recipient_id=recipient_id,
            scope=scope,
            state=state,
            evidence_reference=evidence_reference,
            recorded_at=now,
            effective_at=now,
        )
        eligible, states = _eligibility(draft, recipient_id)
        validated = self._install(draft)
        appended = validated.consents[consent_id]
        return {
            "recipient_id": recipient_id,
            "engagement_code": recipient.engagement_code,
            "transactional_eligible": eligible,
            "effective_states": states,
            "appended": {
                "consent_id": appended.consent_id,
                "scope": appended.scope,
                "state": appended.state,
                "evidence_reference": appended.evidence_reference,
                "recorded_at": appended.recorded_at,
                "effective_at": appended.effective_at,
            },
        }

    @tool
    def dispatch_due(self, notice_id: Optional[str] = None, engagement_code: Optional[EngagementCode] = None) -> dict:
        """Perform one delivery attempt for each due scheduled notice, or for one requested notice.

        Outcomes are derived locally from the recipient's seeded route profile and the consent records
        effective at the attempt instant; no caller may supply an outcome, route state or delivered
        flag. Each processed notice gets exactly one attempt and one receipt; a deferred attempt yields
        a receipt whose delivered_at is null and must be retried with retry_notice. A notice that is not
        scheduled, not yet due, cancelled or already terminal is skipped without appending anything.
        Refusals are atomic.

        Args:
            notice_id: Optional specific notice to dispatch; when omitted every scheduled notice whose
                due_at is at or before current_time is selected.
            engagement_code: Optional engagement filter; must match the notice when notice_id is given.
        Returns:
            dict: processed_at, results with notice_id, resulting status, attempt and receipt, skipped
            entries with notice_id, status and reason (for example not_due, cancelled_notice,
            already_delivered, use_retry_notice, terminal_outcome) and reason no_due_notices when nothing
            matched.
        """
        if notice_id is not None and (not isinstance(notice_id, str) or notice_id == ""):
            return _fail("invalid_request", "notice_id must be a non-empty string.", "notice_id")
        if engagement_code is not None and engagement_code not in ENGAGEMENT_CODES:
            return _fail(
                "invalid_request", "engagement_code must be one of %s." % list(ENGAGEMENT_CODES), "engagement_code"
            )

        draft = self.config.model_copy(deep=True)
        now_text = draft.current_time
        now = _instant_key(now_text)

        targets: List[NoticeIntent] = []
        if notice_id is not None:
            notice = draft.notices.get(notice_id)
            if notice is None:
                return _fail("notice_not_found", "No notice exists with that id.", "notice_id")
            if engagement_code is not None and notice.engagement_code != engagement_code:
                return _fail(
                    "wrong_engagement",
                    "The notice engagement does not match the supplied engagement_code.",
                    "engagement_code",
                )
            targets = [notice]
        else:
            due: List[NoticeIntent] = []
            for notice in draft.notices.values():
                if notice.status != "scheduled":
                    continue
                if engagement_code is not None and notice.engagement_code != engagement_code:
                    continue
                try:
                    if _parse_instant(notice.due_at) > now:
                        continue
                except (ValueError, TypeError):
                    continue
                due.append(notice)
            due.sort(key=lambda row: (_instant_key(row.due_at), row.notice_id))
            targets = due

        results: List[dict] = []
        skipped: List[dict] = []
        for notice in targets:
            if notice.status == "scheduled":
                try:
                    due_now = _parse_instant(notice.due_at) <= now
                except (ValueError, TypeError):
                    due_now = False
                if not due_now:
                    skipped.append({"notice_id": notice.notice_id, "status": notice.status, "reason": "not_due"})
                    continue
                attempt, receipt = self._apply_attempt(draft, notice)
                results.append(
                    {
                        "notice_id": notice.notice_id,
                        "status": notice.status,
                        "attempt": _attempt_dict(attempt),
                        "receipt": _receipt_dict(receipt),
                    }
                )
            elif notice.status == "cancelled":
                skipped.append({"notice_id": notice.notice_id, "status": notice.status, "reason": "cancelled_notice"})
            elif notice.status == "delivered":
                skipped.append(
                    {
                        "notice_id": notice.notice_id,
                        "status": notice.status,
                        "reason": "already_delivered",
                        "receipt_id": notice.delivered_receipt_id,
                    }
                )
            elif notice.status == "deferred":
                skipped.append({"notice_id": notice.notice_id, "status": notice.status, "reason": "use_retry_notice"})
            else:
                skipped.append({"notice_id": notice.notice_id, "status": notice.status, "reason": "terminal_outcome"})

        validated = self._install(draft)
        response = {
            "processed_at": validated.current_time,
            "results": results,
            "skipped": skipped,
            "reason": None if (results or skipped) else "no_due_notices",
        }
        return response

    @tool
    def retry_notice(self, notice_id: str) -> dict:
        """Perform exactly one legitimate retry for a deferred notice, producing the next attempt and receipt.

        Accepted only when the notice is deferred and below the attempt cap; the outcome is derived from
        the recipient's seeded route profile at the next attempt number plus the consent records
        effective now. If consent was withdrawn after scheduling, the retry records one blocked_opt_out
        attempt and receipt instead of delivering. Refusals change nothing.

        Args:
            notice_id: Deferred notice to retry, such as NTC-0001.
        Returns:
            dict: notice with its updated status, attempt_count, last_attempt_number and
            delivered_receipt_id, plus the new attempt and its receipt (delivered_at null unless the
            retry delivered). Read the receipt again with get_delivery_receipt for evidence.
        """
        if not isinstance(notice_id, str) or notice_id == "":
            return _fail("invalid_request", "notice_id must be a non-empty string.", "notice_id")
        notice = self.config.notices.get(notice_id)
        if notice is None:
            return _fail("notice_not_found", "No notice exists with that id.", "notice_id")
        if notice.status != "deferred":
            return _fail(
                "not_retryable",
                "Only a deferred notice can be retried; schedule a new notice for other states.",
                "notice_id",
            )
        if notice.attempt_count >= self.config.queue_context.attempt_cap:
            return _fail(
                "retry_limit_reached",
                "The attempt cap of %d has been reached; schedule a new notice."
                % self.config.queue_context.attempt_cap,
                "notice_id",
            )

        draft = self.config.model_copy(deep=True)
        target = draft.notices[notice_id]
        attempt, receipt = self._apply_attempt(draft, target)
        validated = self._install(draft)
        return {
            "notice": _notice_dict(validated.notices[notice_id]),
            "attempt": _attempt_dict(validated.attempts[attempt.attempt_id]),
            "receipt": _receipt_dict(validated.receipts[receipt.receipt_id]),
        }


TOOL_CLASS = DeliveryQueue
