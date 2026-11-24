"""SignoffDesk - signature-envelope desk of Northlight Studio, Providence."""

from __future__ import annotations

import functools
import math
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # studio local timezone (America/New_York)
    from zoneinfo import ZoneInfo

    STUDIO_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - tzdata fallback (EDT in July)
    STUDIO_TZ = timezone(timedelta(hours=-4))

STUDIO_COORDINATOR = "studio_coordinator"
PROPOSAL_VALIDITY_DAYS = 30
DEFAULT_CURRENT_TIME = "2026-07-20T14:00:00+00:00"

RoleName = Literal["CLIENT_SIGNATORY", "STUDIO_SIGNATORY"]
ExportFormat = Literal["pdf", "png"]
EnvelopeStatus = Literal[
    "created", "sent", "delivered", "completed", "declined", "voided", "expired", "superseded"
]
RecipientStatus = Literal["created", "sent", "delivered", "signed", "declined"]
RevisionState = Literal["awaiting_approval", "superseded"]
AcceptanceState = Literal["valid", "stale", "revoked"]
EventType = Literal[
    "draft_created",
    "draft_updated",
    "recipients_assigned",
    "draft_discarded",
    "sent",
    "resent",
    "delivered",
    "signed",
    "declined",
    "completed",
    "acceptance_issued",
    "voided",
    "superseded",
    "corrected",
    "acceptance_revoked",
]

DECLINE_REASON_CODES = [
    "PRICE_NOT_AGREED",
    "SCOPE_MISMATCH",
    "TIMELINE_NOT_WORKABLE",
    "NEEDS_INTERNAL_APPROVAL",
    "WRONG_RECIPIENT",
    "OTHER",
]
VOID_REASON_CODES = [
    "WRONG_RECIPIENT",
    "WRONG_REVISION",
    "WRONG_TEMPLATE",
    "DUPLICATE_ENVELOPE",
    "CLIENT_WITHDREW",
    "OTHER",
]
SUPERSEDE_REASON_CODES = [
    "NEWER_PROPOSAL_REVISION",
    "WRONG_REVISION_BOUND",
    "WRONG_SIGNATORY",
    "OTHER",
]
SIGNER_ROLES = [
    {
        "role_name": "CLIENT_SIGNATORY",
        "routing_order": 1,
        "description": "signs for the client business, accepts the named proposal revision",
    },
    {
        "role_name": "STUDIO_SIGNATORY",
        "routing_order": 2,
        "description": "countersigns for Northlight Studio",
    },
]

EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class _Refuse(Exception):
    """Internal refusal carrying the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.payload = {"error": {"code": code, "message": message, "field": field}}


def _guarded(method):
    """Translate internal refusals into the documented error envelope."""

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except _Refuse as exc:
            return exc.payload

    return wrapper


def _parse_instant(value: str, field: str = "timestamp") -> datetime:
    """Parse an ISO 8601 instant; naive values are read as UTC."""
    if not isinstance(value, str) or not value.strip():
        raise _Refuse(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 date-time string with an offset, e.g. 2026-07-20T14:05:00+00:00.",
            field,
        )
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _Refuse(
            "invalid_timestamp",
            f"{field} must be an ISO 8601 date-time string, e.g. 2026-07-20T14:05:00+00:00.",
            field,
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _local(value: str) -> str:
    """Render an instant in studio local time (America/New_York) with its offset."""
    return _parse_instant(value).astimezone(STUDIO_TZ).isoformat()


def _utc(value: str) -> str:
    """Render an instant in UTC."""
    return _parse_instant(value).astimezone(timezone.utc).isoformat()


class RoleRequirement(BaseModel):
    role_name: RoleName
    routing_order: int = Field(ge=1)


class EnvelopeTemplate(BaseModel):
    template_code: str
    template_version: int = 1
    name: str
    document_name: str
    required_roles: List[RoleRequirement]
    default_subject: str
    default_message: str
    default_expire_after_days: int = Field(default=30, ge=1, le=120)
    status: Literal["active", "retired"] = "active"


class ProposalRevisionSnapshot(BaseModel):
    proposal_reference: str
    revision_number: int = Field(ge=1)
    state: RevisionState = "awaiting_approval"
    title: str
    scope_summary: str
    fee_total_usd: float
    currency: Literal["USD"] = "USD"
    asset_reference: str
    asset_revision: int = Field(ge=1)
    export_reference: str
    export_format: ExportFormat
    issued_at: str
    valid_until: str
    supersedes_revision: Optional[int] = None
    recorded_at: str
    recorded_by: str = STUDIO_COORDINATOR


class SignatureEnvelope(BaseModel):
    envelope_reference: str
    proposal_reference: str
    revision_number: int = Field(ge=1)
    template_code: str
    template_version: int = 1
    document_name: str
    subject: str
    message: str
    status: EnvelopeStatus = "created"
    created_at: str
    created_by: str = STUDIO_COORDINATOR
    sent_at: Optional[str] = None
    delivered_at: Optional[str] = None
    completed_at: Optional[str] = None
    last_resent_at: Optional[str] = None
    voided_at: Optional[str] = None
    voided_reason_code: Optional[str] = None
    voided_note: Optional[str] = None
    superseded_at: Optional[str] = None
    supersede_reason_code: Optional[str] = None
    superseded_by_revision: Optional[int] = None
    expires_at: Optional[str] = None
    expire_after_days: int = Field(default=30, ge=1, le=120)
    current_routing_order: int = 1
    acceptance_reference: Optional[str] = None
    replaces_envelope_reference: Optional[str] = None


class EnvelopeRecipient(BaseModel):
    recipient_id: str
    envelope_reference: str
    role_name: RoleName
    recipient_name: Optional[str] = None
    recipient_email: Optional[str] = None
    routing_order: int = Field(ge=1)
    status: RecipientStatus = "created"
    sent_at: Optional[str] = None
    delivered_at: Optional[str] = None
    signed_at: Optional[str] = None
    declined_at: Optional[str] = None
    decline_reason_code: Optional[str] = None
    decline_note: Optional[str] = None


class EventDetail(BaseModel):
    summary: Optional[str] = None
    before: Optional[Dict[str, str]] = None
    after: Optional[Dict[str, str]] = None
    role_name: Optional[str] = None
    reason_code: Optional[str] = None
    revision_number: Optional[int] = None
    acceptance_reference: Optional[str] = None
    recipient_name: Optional[str] = None


class SigningEvent(BaseModel):
    event_id: str
    envelope_reference: str
    recipient_id: Optional[str] = None
    event_type: EventType
    occurred_at: str
    actor: str = STUDIO_COORDINATOR
    detail: EventDetail = Field(default_factory=EventDetail)


class AcceptanceRecord(BaseModel):
    acceptance_reference: str
    envelope_reference: str
    proposal_reference: str
    revision_number: int = Field(ge=1)
    asset_reference: str
    asset_revision: int
    export_reference: str
    export_format: ExportFormat
    accepted_fee_total_usd: float
    currency: Literal["USD"] = "USD"
    signer_name: str
    signer_email: str
    signer_role: RoleName = "CLIENT_SIGNATORY"
    signed_at: str
    signed_at_utc: str
    studio_signer_name: str
    studio_signed_at: str
    completed_at: str
    state: AcceptanceState = "valid"
    state_reason: Optional[str] = None
    superseded_by_revision: Optional[int] = None
    acceptance_version: int = 1
    issued_at: str
    issued_by: str = STUDIO_COORDINATOR


def _default_templates() -> Dict[str, EnvelopeTemplate]:
    templates = [
        EnvelopeTemplate(
            template_code="PROPOSAL_ACCEPTANCE",
            template_version=1,
            name="Standard proposal acceptance",
            document_name="Northlight Studio Proposal Acceptance",
            required_roles=[
                RoleRequirement(role_name="CLIENT_SIGNATORY", routing_order=1),
                RoleRequirement(role_name="STUDIO_SIGNATORY", routing_order=2),
            ],
            default_subject="Northlight Studio proposal for your acceptance",
            default_message="Please review and sign to accept the named proposal revision.",
            default_expire_after_days=30,
            status="active",
        ),
        EnvelopeTemplate(
            template_code="SCOPE_CHANGE_ACCEPTANCE",
            template_version=1,
            name="Scope-change acceptance",
            document_name="Northlight Studio Scope Change Acceptance",
            required_roles=[
                RoleRequirement(role_name="CLIENT_SIGNATORY", routing_order=1),
                RoleRequirement(role_name="STUDIO_SIGNATORY", routing_order=2),
            ],
            default_subject="Northlight Studio revised proposal for your acceptance",
            default_message="Please review and sign to accept the revised proposal revision.",
            default_expire_after_days=30,
            status="active",
        ),
    ]
    return {template.template_code: template for template in templates}


class MainModel(BaseModel):
    current_time: str = DEFAULT_CURRENT_TIME
    envelope_templates: Dict[str, EnvelopeTemplate] = Field(default_factory=_default_templates)
    proposal_revisions: Dict[str, ProposalRevisionSnapshot] = Field(default_factory=dict)
    envelopes: Dict[str, SignatureEnvelope] = Field(default_factory=dict)
    recipients: Dict[str, EnvelopeRecipient] = Field(default_factory=dict)
    acceptances: Dict[str, AcceptanceRecord] = Field(default_factory=dict)
    signing_events: Dict[str, SigningEvent] = Field(default_factory=dict)
    envelope_seq: int = 0
    recipient_seq: int = 0
    acceptance_seq: int = 0
    event_seq: int = 0


class SignoffDesk:
    """Signature-envelope desk of Northlight Studio, Providence."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ helpers
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now_text(self) -> str:
        return self.config.current_time

    def _local_year(self) -> int:
        return self._now().astimezone(STUDIO_TZ).year

    @staticmethod
    def _rev_key(proposal_reference: str, revision_number: int) -> str:
        return f"{proposal_reference}::{revision_number}"

    def _revision(self, proposal_reference: str, revision_number: int) -> Optional[ProposalRevisionSnapshot]:
        return self.config.proposal_revisions.get(self._rev_key(proposal_reference, revision_number))

    def _revisions_for(self, proposal_reference: str) -> List[ProposalRevisionSnapshot]:
        rows = [r for r in self.config.proposal_revisions.values() if r.proposal_reference == proposal_reference]
        rows.sort(key=lambda r: r.revision_number)
        return rows

    def _current_revision(self, proposal_reference: str) -> Optional[ProposalRevisionSnapshot]:
        rows = [r for r in self._revisions_for(proposal_reference) if r.state == "awaiting_approval"]
        return rows[-1] if rows else None

    def _effective_status(self, env: SignatureEnvelope) -> tuple:
        if env.status in ("sent", "delivered") and env.expires_at:
            if self._now() >= _parse_instant(env.expires_at):
                return "expired", env.expires_at
        return env.status, None

    def _recipients_for(self, envelope_reference: str) -> List[EnvelopeRecipient]:
        rows = [r for r in self.config.recipients.values() if r.envelope_reference == envelope_reference]
        rows.sort(key=lambda r: (r.routing_order, r.recipient_id))
        return rows

    def _recipient(self, envelope_reference: str, recipient_id: str) -> Optional[EnvelopeRecipient]:
        rcp = self.config.recipients.get(recipient_id)
        if rcp is None or rcp.envelope_reference != envelope_reference:
            return None
        return rcp

    def _recipient_by_role(self, envelope_reference: str, role_name: str) -> Optional[EnvelopeRecipient]:
        for rcp in self._recipients_for(envelope_reference):
            if rcp.role_name == role_name:
                return rcp
        return None

    def _acceptance_effective_state(self, acc: Optional[AcceptanceRecord]) -> Optional[str]:
        if acc is None:
            return None
        if acc.state == "revoked":
            return "revoked"
        env = self.config.envelopes.get(acc.envelope_reference)
        rev = self._revision(acc.proposal_reference, acc.revision_number)
        if acc.state == "stale":
            return "stale"
        if env is not None and env.superseded_at:
            return "stale"
        if rev is None or rev.state != "awaiting_approval":
            return "stale"
        return "valid"

    def _acceptance_state_reason(self, acc: AcceptanceRecord) -> Optional[str]:
        state = self._acceptance_effective_state(acc)
        if state == "valid":
            return None
        if acc.state_reason:
            return acc.state_reason
        if state == "revoked":
            return "acceptance_revoked"
        return "revision_not_current: the bound proposal revision is no longer awaiting approval"

    def _recipient_public(self, rcp: EnvelopeRecipient) -> dict:
        return {
            "recipient_id": rcp.recipient_id,
            "role_name": rcp.role_name,
            "routing_order": rcp.routing_order,
            "recipient_name": rcp.recipient_name,
            "recipient_email": rcp.recipient_email,
            "status": rcp.status,
            "sent_at": rcp.sent_at,
            "delivered_at": rcp.delivered_at,
            "signed_at": rcp.signed_at,
            "declined_at": rcp.declined_at,
            "decline_reason_code": rcp.decline_reason_code,
            "decline_note": rcp.decline_note,
        }

    def _acceptance_summary(self, acc: AcceptanceRecord) -> dict:
        return {
            "acceptance_reference": acc.acceptance_reference,
            "state": self._acceptance_effective_state(acc),
            "acceptance_version": acc.acceptance_version,
            "signer_name": acc.signer_name,
            "signed_at": acc.signed_at,
            "accepted_fee_total_usd": acc.accepted_fee_total_usd,
            "state_reason": self._acceptance_state_reason(acc),
        }

    def _envelope_public(self, env: SignatureEnvelope, with_events: bool = False) -> dict:
        status, expired_at = self._effective_status(env)
        acc = self.config.acceptances.get(env.acceptance_reference) if env.acceptance_reference else None
        payload = {
            "envelope_reference": env.envelope_reference,
            "status": env.status,
            "effective_status": status,
            "proposal_reference": env.proposal_reference,
            "revision_number": env.revision_number,
            "template_code": env.template_code,
            "template_version": env.template_version,
            "document_name": env.document_name,
            "subject": env.subject,
            "message": env.message,
            "created_at": env.created_at,
            "created_by": env.created_by,
            "sent_at": env.sent_at,
            "delivered_at": env.delivered_at,
            "completed_at": env.completed_at,
            "last_resent_at": env.last_resent_at,
            "expires_at": env.expires_at,
            "expired_at": expired_at,
            "expire_after_days": env.expire_after_days,
            "current_routing_order": env.current_routing_order,
            "replaces_envelope_reference": env.replaces_envelope_reference,
            "voided_at": env.voided_at,
            "voided_reason_code": env.voided_reason_code,
            "voided_note": env.voided_note,
            "superseded_at": env.superseded_at,
            "supersede_reason_code": env.supersede_reason_code,
            "superseded_by_revision": env.superseded_by_revision,
            "acceptance_reference": env.acceptance_reference,
            "acceptance_state": self._acceptance_effective_state(acc) if acc else None,
            "recipients": [self._recipient_public(r) for r in self._recipients_for(env.envelope_reference)],
        }
        if with_events:
            events = [e for e in self.config.signing_events.values() if e.envelope_reference == env.envelope_reference]
            events.sort(key=lambda e: (e.occurred_at, e.event_id))
            payload["events"] = [
                {
                    "event_id": e.event_id,
                    "event_type": e.event_type,
                    "occurred_at": e.occurred_at,
                    "recipient_id": e.recipient_id,
                    "actor": e.actor,
                    "detail": e.detail.model_dump(),
                }
                for e in events
            ]
            if acc is not None:
                payload["acceptance"] = self._acceptance_summary(acc)
        return payload

    def _revision_public(self, rev: ProposalRevisionSnapshot) -> dict:
        current = self._current_revision(rev.proposal_reference)
        return {
            "proposal_reference": rev.proposal_reference,
            "revision_number": rev.revision_number,
            "state": rev.state,
            "is_current": current is not None and current.revision_number == rev.revision_number,
            "title": rev.title,
            "scope_summary": rev.scope_summary,
            "fee_total_usd": rev.fee_total_usd,
            "currency": rev.currency,
            "asset_reference": rev.asset_reference,
            "asset_revision": rev.asset_revision,
            "export_reference": rev.export_reference,
            "export_format": rev.export_format,
            "issued_at": rev.issued_at,
            "valid_until": rev.valid_until,
            "supersedes_revision": rev.supersedes_revision,
            "recorded_at": rev.recorded_at,
            "recorded_by": rev.recorded_by,
        }

    # -------------------------------------------------------------- allocation
    def _alloc_envelope_ref(self) -> str:
        year = self._local_year()
        while True:
            self.config.envelope_seq += 1
            reference = f"ENV-{year}-{self.config.envelope_seq:04d}"
            if reference not in self.config.envelopes:
                return reference

    def _alloc_recipient_id(self) -> str:
        while True:
            self.config.recipient_seq += 1
            reference = f"RCP-{self.config.recipient_seq:04d}"
            if reference not in self.config.recipients:
                return reference

    def _alloc_acceptance_ref(self) -> str:
        year = self._local_year()
        while True:
            self.config.acceptance_seq += 1
            reference = f"ACC-{year}-{self.config.acceptance_seq:04d}"
            if reference not in self.config.acceptances:
                return reference

    def _event(
        self,
        envelope_reference: str,
        event_type: str,
        detail: Optional[EventDetail] = None,
        recipient_id: Optional[str] = None,
    ) -> SigningEvent:
        while True:
            self.config.event_seq += 1
            event_id = f"EVT-{self.config.event_seq:04d}"
            if event_id not in self.config.signing_events:
                break
        event = SigningEvent(
            event_id=event_id,
            envelope_reference=envelope_reference,
            recipient_id=recipient_id,
            event_type=event_type,
            occurred_at=self._now_text(),
            actor=STUDIO_COORDINATOR,
            detail=detail or EventDetail(),
        )
        self.config.signing_events[event_id] = event
        return event

    # ------------------------------------------------------------ input guards
    @staticmethod
    def _require_str(value, field: str, blank_ok: bool = False) -> str:
        if not isinstance(value, str):
            raise _Refuse("invalid_argument", f"{field} must be a string.", field)
        if not blank_ok and not value.strip():
            raise _Refuse("invalid_argument", f"{field} must not be blank.", field)
        return value

    @staticmethod
    def _require_int(value, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise _Refuse("invalid_argument", f"{field} must be an integer.", field)
        return value

    @staticmethod
    def _require_number(value, field: str) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise _Refuse("invalid_argument", f"{field} must be a number.", field)
        number = float(value)
        if not math.isfinite(number):
            raise _Refuse("invalid_argument", f"{field} must be a finite number.", field)
        return number

    def _optional_int(self, value, field: str) -> Optional[int]:
        if value is None:
            return None
        return self._require_int(value, field)

    @staticmethod
    def _valid_email(value: str) -> bool:
        return bool(EMAIL_PATTERN.match(value))

    def _page_args(self, start_position, page_size) -> tuple:
        start = self._require_int(start_position, "start_position")
        size = self._require_int(page_size, "page_size")
        if start < 0:
            raise _Refuse("invalid_argument", "start_position must be zero or greater.", "start_position")
        if size < 1 or size > 100:
            raise _Refuse("invalid_argument", "page_size must be between 1 and 100.", "page_size")
        return start, size

    # === TOOLS ===

    @tool
    @_guarded
    def get_reference_data(self) -> dict:
        """Return the fixed vocabularies and studio terms used by every envelope write.

        Returns:
            dict: ``success`` plus the signer roles with routing orders, the envelope and
            recipient status catalogues, decline, void and supersede reason codes,
            acceptance states and the fixed studio terms. Values here are the only ones
            accepted by the write tools.
        """
        return {
            "success": {
                "signer_roles": [dict(role) for role in SIGNER_ROLES],
                "envelope_statuses": [
                    "created",
                    "sent",
                    "delivered",
                    "completed",
                    "declined",
                    "voided",
                    "expired",
                    "superseded",
                ],
                "recipient_statuses": ["created", "sent", "delivered", "signed", "declined"],
                "decline_reason_codes": list(DECLINE_REASON_CODES),
                "void_reason_codes": list(VOID_REASON_CODES),
                "supersede_reason_codes": list(SUPERSEDE_REASON_CODES),
                "acceptance_states": ["valid", "stale", "revoked"],
                "fixed_terms": {
                    "proposal_validity_days": PROPOSAL_VALIDITY_DAYS,
                    "currency": "USD",
                    "export_formats": ["pdf", "png"],
                    "timezone": "America/New_York",
                    "studio_hours": "09:00-17:30",
                    "deposit_percent": 50,
                    "deposit_terms": "Net 15",
                },
            }
        }

    @tool
    @_guarded
    def list_envelope_templates(self, status: Optional[Literal["active", "retired"]] = None) -> dict:
        """List the seeded signature-envelope templates with their ordered signer roles.

        Args:
            status: Optional filter, ``active`` or ``retired``; omit to list every template.

        Returns:
            dict: ``success`` with ``templates`` (template code, version, document name,
            required roles with routing orders, defaults and status), ``result_set_size``
            and ``total_set_size``.
        """
        if status is not None:
            status = self._require_str(status, "status")
            if status not in ("active", "retired"):
                raise _Refuse(
                    "invalid_status", "status must be 'active' or 'retired'.", "status"
                )
        rows = [t for t in self.config.envelope_templates.values() if status is None or t.status == status]
        rows.sort(key=lambda t: t.template_code)
        templates = [
            {
                "template_code": t.template_code,
                "template_version": t.template_version,
                "name": t.name,
                "document_name": t.document_name,
                "required_roles": [
                    {"role_name": r.role_name, "routing_order": r.routing_order} for r in t.required_roles
                ],
                "default_subject": t.default_subject,
                "default_message": t.default_message,
                "default_expire_after_days": t.default_expire_after_days,
                "status": t.status,
            }
            for t in rows
        ]
        return {
            "success": {
                "templates": templates,
                "result_set_size": len(templates),
                "total_set_size": len(templates),
            }
        }

    @tool
    @_guarded
    def record_proposal_revision(
        self,
        proposal_reference: str,
        revision_number: int,
        title: str,
        scope_summary: str,
        fee_total_usd: float,
        currency: str,
        asset_reference: str,
        asset_revision: int,
        export_reference: str,
        export_format: Literal["pdf", "png"],
        issued_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        supersedes_revision: Optional[int] = None,
    ) -> dict:
        """Record the ProposalDesk awaiting-approval revision an envelope must be bound to.

        Args:
            proposal_reference: ProposalDesk proposal reference.
            revision_number: Proposal revision number; 1 for a new proposal, then exactly one higher.
            title: Proposal title copied from ProposalDesk.
            scope_summary: Scope summary copied verbatim.
            fee_total_usd: Accepted fee in USD, positive, at most two decimals.
            currency: Must be ``USD``.
            asset_reference: DesignLibrary asset reference cited by the revision.
            asset_revision: DesignLibrary asset revision number.
            export_reference: Completed DesignLibrary export reference.
            export_format: ``pdf`` or ``png``.
            issued_at: ISO 8601 instant ProposalDesk issued the revision; not later than now.
            supersedes_revision: Optional earlier revision number; must equal the highest recorded
            revision, and is left null for a first issue.

        Returns:
            dict: ``success`` with the stored revision snapshot (state, fee, citation, ``valid_until``
            derived as issued_at plus 30 days) and the ``superseded_envelopes`` and
            ``staled_acceptances`` the recording retired.
        """
        proposal_reference = self._require_str(proposal_reference, "proposal_reference")
        revision_number = self._require_int(revision_number, "revision_number")
        title = self._require_str(title, "title")
        scope_summary = self._require_str(scope_summary, "scope_summary")
        fee = self._require_number(fee_total_usd, "fee_total_usd")
        currency = self._require_str(currency, "currency")
        asset_reference = self._require_str(asset_reference, "asset_reference")
        asset_revision = self._require_int(asset_revision, "asset_revision")
        export_reference = self._require_str(export_reference, "export_reference")
        export_format = self._require_str(export_format, "export_format")
        issued_text = self._require_str(issued_at, "issued_at")
        supersedes = self._optional_int(supersedes_revision, "supersedes_revision")

        if currency != "USD":
            raise _Refuse("unsupported_currency", "Only USD amounts can be recorded.", "currency")
        if export_format not in ("pdf", "png"):
            raise _Refuse("unsupported_export_format", "export_format must be 'pdf' or 'png'.", "export_format")
        if fee <= 0:
            raise _Refuse("invalid_fee", "fee_total_usd must be positive.", "fee_total_usd")
        if Decimal(str(fee)).as_tuple().exponent < -2:
            raise _Refuse(
                "invalid_fee", "fee_total_usd must carry at most two decimal places.", "fee_total_usd"
            )
        if revision_number < 1:
            raise _Refuse("invalid_revision", "revision_number must be 1 or greater.", "revision_number")
        if asset_revision < 1:
            raise _Refuse("invalid_asset_revision", "asset_revision must be 1 or greater.", "asset_revision")
        issued_dt = _parse_instant(issued_text, "issued_at")
        if issued_dt > self._now():
            raise _Refuse("issued_at_in_future", "issued_at must not be later than the current instant.", "issued_at")

        existing = self._revisions_for(proposal_reference)
        highest = existing[-1].revision_number if existing else 0
        expected = highest + 1
        if revision_number != expected:
            raise _Refuse(
                "revision_out_of_sequence",
                f"revision_number must be one higher than the highest recorded revision for this proposal "
                f"(expected {expected}).",
                "revision_number",
            )
        if self._revision(proposal_reference, revision_number) is not None:
            raise _Refuse(
                "revision_already_recorded",
                "That proposal revision has already been recorded.",
                "revision_number",
            )
        if supersedes is not None:
            if highest == 0:
                raise _Refuse(
                    "invalid_supersedes_revision",
                    "supersedes_revision must be omitted because no earlier revision of this proposal "
                    "has been recorded.",
                    "supersedes_revision",
                )
            if supersedes != highest:
                raise _Refuse(
                    "invalid_supersedes_revision",
                    f"supersedes_revision must equal the highest recorded revision number ({highest}).",
                    "supersedes_revision",
                )

        now_text = self._now_text()
        valid_until = (issued_dt.astimezone(timezone.utc) + timedelta(days=PROPOSAL_VALIDITY_DAYS)).isoformat()
        snapshot = ProposalRevisionSnapshot(
            proposal_reference=proposal_reference,
            revision_number=revision_number,
            state="awaiting_approval",
            title=title,
            scope_summary=scope_summary,
            fee_total_usd=fee,
            currency="USD",
            asset_reference=asset_reference,
            asset_revision=asset_revision,
            export_reference=export_reference,
            export_format=export_format,
            issued_at=issued_text,
            valid_until=valid_until,
            supersedes_revision=supersedes if supersedes is not None else (highest if highest > 0 else None),
            recorded_at=now_text,
            recorded_by=STUDIO_COORDINATOR,
        )

        # retire earlier awaiting-approval revisions of the same proposal
        for prior in existing:
            if prior.state == "awaiting_approval":
                prior.state = "superseded"

        superseded_envelopes: List[str] = []
        staled_acceptances: List[str] = []
        for env in self.config.envelopes.values():
            if env.proposal_reference != proposal_reference or env.revision_number >= revision_number:
                continue
            if env.status in ("declined", "voided"):
                # already terminal: supersede_envelope refuses these, so leave their evidence intact
                continue
            env.superseded_at = now_text
            env.supersede_reason_code = "NEWER_PROPOSAL_REVISION"
            env.superseded_by_revision = revision_number
            if env.status in ("created", "sent", "delivered"):
                env.status = "superseded"
            superseded_envelopes.append(env.envelope_reference)
            self._event(
                env.envelope_reference,
                "superseded",
                EventDetail(
                    summary="Proposal revision superseded by a later recorded revision",
                    reason_code="NEWER_PROPOSAL_REVISION",
                    revision_number=revision_number,
                ),
            )
            acc = self.config.acceptances.get(env.acceptance_reference) if env.acceptance_reference else None
            if acc is not None and acc.state != "revoked":
                acc.state = "stale"
                acc.state_reason = (
                    f"NEWER_PROPOSAL_REVISION: proposal revision {revision_number} replaced the accepted revision"
                )
                acc.superseded_by_revision = revision_number
                staled_acceptances.append(acc.acceptance_reference)

        self.config.proposal_revisions[self._rev_key(proposal_reference, revision_number)] = snapshot

        payload = self._revision_public(snapshot)
        payload.pop("is_current", None)
        payload["superseded_envelopes"] = superseded_envelopes
        payload["staled_acceptances"] = staled_acceptances
        return {"success": payload}

    @tool
    @_guarded
    def list_proposal_revisions(
        self,
        proposal_reference: Optional[str] = None,
        state: Optional[Literal["awaiting_approval", "superseded"]] = None,
        start_position: int = 0,
        page_size: int = 20,
    ) -> dict:
        """List recorded proposal revision snapshots, marking the current revision of each proposal.

        Args:
            proposal_reference: Optional exact proposal reference filter.
            state: Optional filter, ``awaiting_approval`` or ``superseded``.
            start_position: Zero-based index of the first row; default 0.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            dict: ``success`` with ``revisions`` rows ordered by proposal then revision, each with
            ``is_current``, fee, citation and validity, plus ``result_set_size``,
            ``start_position`` and ``total_set_size``.
        """
        if proposal_reference is not None:
            proposal_reference = self._require_str(proposal_reference, "proposal_reference")
        if state is not None:
            state = self._require_str(state, "state")
            if state not in ("awaiting_approval", "superseded"):
                raise _Refuse(
                    "invalid_state", "state must be 'awaiting_approval' or 'superseded'.", "state"
                )
        start, size = self._page_args(start_position, page_size)
        rows = [
            r
            for r in self.config.proposal_revisions.values()
            if (proposal_reference is None or r.proposal_reference == proposal_reference)
            and (state is None or r.state == state)
        ]
        rows.sort(key=lambda r: (r.proposal_reference, r.revision_number))
        page = rows[start : start + size]
        return {
            "success": {
                "revisions": [self._revision_public(r) for r in page],
                "result_set_size": len(page),
                "start_position": start,
                "total_set_size": len(rows),
            }
        }

    @tool
    @_guarded
    def create_envelope(
        self,
        proposal_reference: str,
        revision_number: int,
        template_code: str,
        subject: Optional[str] = None,
        message: Optional[str] = None,
        expire_after_days: Optional[int] = None,
        replaces_envelope_reference: Optional[str] = None,
    ) -> dict:
        """Prepare a signature-envelope draft bound to one current awaiting-approval revision.

        Args:
            proposal_reference: Proposal reference of the revision to bind.
            revision_number: Proposal revision number; must be the current awaiting-approval revision.
            template_code: Active template code from ``list_envelope_templates``. Advisory studio
            practice, not enforced: use ``PROPOSAL_ACCEPTANCE`` for a first issue (revision 1) and
            ``SCOPE_CHANGE_ACCEPTANCE`` for a scope-change revision (revision 2 and later).
            subject: Optional subject; defaults to the template default and must not be blank.
            message: Optional message text; defaults to the template default.
            expire_after_days: Optional expiry day count 1-120; defaults to the template default.
            replaces_envelope_reference: Required when a prior envelope for this revision was
            declined, voided, expired, superseded or completed with a stale/revoked acceptance;
            must name the most recent such predecessor.

        Returns:
            dict: ``success`` with the draft envelope reference, status ``created``, template facts,
            ``expire_after_days`` and both template recipients (CLIENT_SIGNATORY order 1,
            STUDIO_SIGNATORY order 2) awaiting assignment.
        """
        proposal_reference = self._require_str(proposal_reference, "proposal_reference")
        revision_number = self._require_int(revision_number, "revision_number")
        template_code = self._require_str(template_code, "template_code")
        if subject is not None:
            subject = self._require_str(subject, "subject")
        if message is not None:
            message = self._require_str(message, "message", blank_ok=True)
        expire_days = self._optional_int(expire_after_days, "expire_after_days")
        replaces = None
        if replaces_envelope_reference is not None:
            replaces = self._require_str(replaces_envelope_reference, "replaces_envelope_reference")

        revision = self._revision(proposal_reference, revision_number)
        if revision is None:
            raise _Refuse(
                "revision_not_recorded",
                "No recorded proposal revision matches that proposal reference and revision number; "
                "record it with record_proposal_revision first.",
                "revision_number",
            )
        current = self._current_revision(proposal_reference)
        if revision.state != "awaiting_approval" or current is None or current.revision_number != revision_number:
            raise _Refuse(
                "revision_not_current",
                "The revision is not the current awaiting_approval revision for this proposal.",
                "revision_number",
            )
        if self._now() >= _parse_instant(revision.valid_until):
            raise _Refuse(
                "revision_expired",
                "The proposal revision validity has passed; a fresh revision is required.",
                "revision_number",
            )
        template = self.config.envelope_templates.get(template_code)
        if template is None:
            raise _Refuse(
                "template_not_found",
                "No seeded envelope template has that code.",
                "template_code",
            )
        if template.status != "active":
            raise _Refuse(
                "template_retired",
                "That envelope template is retired and cannot be used.",
                "template_code",
            )
        if expire_days is not None and (expire_days < 1 or expire_days > 120):
            raise _Refuse(
                "invalid_expire_after_days",
                "expire_after_days must be between 1 and 120.",
                "expire_after_days",
            )

        siblings = [
            e
            for e in self.config.envelopes.values()
            if e.proposal_reference == proposal_reference and e.revision_number == revision_number
        ]
        siblings.sort(key=lambda e: (e.created_at, e.envelope_reference))

        retired: List[SignatureEnvelope] = []
        for env in siblings:
            effective, _ = self._effective_status(env)
            if effective in ("created", "sent", "delivered"):
                raise _Refuse(
                    "live_envelope_exists",
                    f"Envelope {env.envelope_reference} is still {effective} for this revision; void, supersede "
                    "or discard it before preparing another.",
                    "revision_number",
                )
            acc = self.config.acceptances.get(env.acceptance_reference) if env.acceptance_reference else None
            if effective == "completed" and self._acceptance_effective_state(acc) == "valid":
                raise _Refuse(
                    "revision_already_accepted",
                    f"Envelope {env.envelope_reference} already carries a valid acceptance for this revision.",
                    "revision_number",
                )
            retired.append(env)

        if retired:
            predecessor = retired[-1]
            if replaces is None:
                raise _Refuse(
                    "replaces_envelope_reference_required",
                    f"replaces_envelope_reference must name the most recent predecessor {predecessor.envelope_reference} "
                    "for this revision.",
                    "replaces_envelope_reference",
                )
            if replaces != predecessor.envelope_reference:
                raise _Refuse(
                    "invalid_replaces_envelope_reference",
                    f"replaces_envelope_reference must name the most recent predecessor "
                    f"{predecessor.envelope_reference} for this revision.",
                    "replaces_envelope_reference",
                )
        elif replaces is not None:
            raise _Refuse(
                "unexpected_replaces_envelope_reference",
                "replaces_envelope_reference must be omitted because this revision has no predecessor envelope.",
                "replaces_envelope_reference",
            )

        reference = self._alloc_envelope_ref()
        envelope = SignatureEnvelope(
            envelope_reference=reference,
            proposal_reference=proposal_reference,
            revision_number=revision_number,
            template_code=template.template_code,
            template_version=template.template_version,
            document_name=template.document_name,
            subject=template.default_subject if subject is None else subject,
            message=template.default_message if message is None else message,
            status="created",
            created_at=self._now_text(),
            created_by=STUDIO_COORDINATOR,
            expire_after_days=template.default_expire_after_days if expire_days is None else expire_days,
            current_routing_order=1,
            replaces_envelope_reference=replaces,
        )
        recipients: List[EnvelopeRecipient] = []
        for requirement in sorted(template.required_roles, key=lambda r: r.routing_order):
            recipients.append(
                EnvelopeRecipient(
                    recipient_id=self._alloc_recipient_id(),
                    envelope_reference=reference,
                    role_name=requirement.role_name,
                    routing_order=requirement.routing_order,
                    status="created",
                )
            )
        self.config.envelopes[reference] = envelope
        for recipient in recipients:
            self.config.recipients[recipient.recipient_id] = recipient
        self._event(
            reference,
            "draft_created",
            EventDetail(
                summary=f"Draft prepared from {template.template_code} for revision {revision_number}",
                revision_number=revision_number,
            ),
        )
        payload = self._envelope_public(envelope)
        payload.pop("effective_status", None)
        return {"success": payload}

    @tool
    @_guarded
    def update_envelope_draft(
        self,
        envelope_reference: str,
        subject: Optional[str] = None,
        message: Optional[str] = None,
        expire_after_days: Optional[int] = None,
    ) -> dict:
        """Correct the subject, message or expiry window of an unsent draft envelope.

        Args:
            envelope_reference: Draft envelope reference; the envelope must still be ``created``.
            subject: Replacement subject; must not be blank.
            message: Replacement message text.
            expire_after_days: Replacement expiry day count 1-120, applied when the envelope is sent.

        Returns:
            dict: ``success`` with the envelope reference, status ``created``, the stored subject,
            message, ``expire_after_days``, ``expires_at`` (null until sent) and
            ``current_routing_order``.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        if envelope.status != "created":
            raise _Refuse(
                "envelope_not_editable",
                "Only a draft envelope with status created can be updated.",
                "envelope_reference",
            )
        if subject is None and message is None and expire_after_days is None:
            raise _Refuse(
                "nothing_to_update",
                "Supply at least one of subject, message or expire_after_days.",
                None,
            )
        before: Dict[str, str] = {}
        after: Dict[str, str] = {}
        if subject is not None:
            subject = self._require_str(subject, "subject")
            if subject == envelope.subject:
                raise _Refuse("value_unchanged", "subject already has that value.", "subject")
            before["subject"] = envelope.subject
            after["subject"] = subject
        if message is not None:
            message = self._require_str(message, "message", blank_ok=True)
            if message == envelope.message:
                raise _Refuse("value_unchanged", "message already has that value.", "message")
            before["message"] = envelope.message
            after["message"] = message
        expire_days = self._optional_int(expire_after_days, "expire_after_days")
        if expire_days is not None:
            if expire_days < 1 or expire_days > 120:
                raise _Refuse(
                    "invalid_expire_after_days",
                    "expire_after_days must be between 1 and 120.",
                    "expire_after_days",
                )
            if expire_days == envelope.expire_after_days:
                raise _Refuse(
                    "value_unchanged", "expire_after_days already has that value.", "expire_after_days"
                )
            before["expire_after_days"] = str(envelope.expire_after_days)
            after["expire_after_days"] = str(expire_days)

        if "subject" in after:
            envelope.subject = after["subject"]
        if "message" in after:
            envelope.message = after["message"]
        if expire_days is not None:
            envelope.expire_after_days = expire_days
        self._event(
            envelope_reference,
            "draft_updated",
            EventDetail(summary="Draft fields corrected", before=before, after=after),
        )
        return {
            "success": {
                "envelope_reference": envelope.envelope_reference,
                "status": envelope.status,
                "subject": envelope.subject,
                "message": envelope.message,
                "expire_after_days": envelope.expire_after_days,
                "expires_at": envelope.expires_at,
                "current_routing_order": envelope.current_routing_order,
            }
        }

    @tool
    @_guarded
    def assign_envelope_recipients(
        self,
        envelope_reference: str,
        client_signatory_name: str,
        client_signatory_email: str,
        studio_signatory_name: str,
        studio_signatory_email: str,
    ) -> dict:
        """Name the client and studio signatories on a draft envelope by template role.

        Args:
            envelope_reference: Draft envelope reference; the envelope must still be ``created``.
            client_signatory_name: Full name of the client business signer.
            client_signatory_email: Client signer email; copied into the acceptance.
            studio_signatory_name: Full name of the Northlight Studio countersigner.
            studio_signatory_email: Studio countersigner email; must differ from the client email.

        Returns:
            dict: ``success`` with the envelope reference, status ``created`` and both recipients with
            role, routing order, name, email and recipient status.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        if envelope.status != "created":
            raise _Refuse(
                "envelope_not_editable",
                "Recipients can be assigned only while the envelope status is created.",
                "envelope_reference",
            )
        client_name = self._require_str(client_signatory_name, "client_signatory_name")
        client_email = self._require_str(client_signatory_email, "client_signatory_email")
        studio_name = self._require_str(studio_signatory_name, "studio_signatory_name")
        studio_email = self._require_str(studio_signatory_email, "studio_signatory_email")
        if not self._valid_email(client_email):
            raise _Refuse(
                "invalid_email",
                "client_signatory_email must be a valid email address.",
                "client_signatory_email",
            )
        if not self._valid_email(studio_email):
            raise _Refuse(
                "invalid_email",
                "studio_signatory_email must be a valid email address.",
                "studio_signatory_email",
            )
        if client_email.strip().lower() == studio_email.strip().lower():
            raise _Refuse(
                "duplicate_recipient_email",
                "The client and studio signatories must have different email addresses.",
                "studio_signatory_email",
            )
        template = self.config.envelope_templates.get(envelope.template_code)
        if template is None:
            raise _Refuse(
                "template_not_found",
                "The envelope's template is no longer in the catalogue.",
                "envelope_reference",
            )
        required_roles = {r.role_name for r in template.required_roles}
        assignments = {
            "CLIENT_SIGNATORY": (client_name, client_email),
            "STUDIO_SIGNATORY": (studio_name, studio_email),
        }
        missing = [role for role in assignments if role not in required_roles]
        if missing:
            raise _Refuse(
                "role_not_on_template",
                f"The template does not require these roles: {', '.join(sorted(missing))}.",
                "envelope_reference",
            )
        for role, (name, email) in assignments.items():
            recipient = self._recipient_by_role(envelope_reference, role)
            if recipient is None:
                raise _Refuse(
                    "role_not_on_envelope",
                    f"The envelope has no recipient row for role {role}.",
                    "envelope_reference",
                )
            recipient.recipient_name = name
            recipient.recipient_email = email
            recipient.status = "created"
        self._event(
            envelope_reference,
            "recipients_assigned",
            EventDetail(
                summary="Client and studio signatories assigned",
                after={
                    "client_signatory": f"{client_name} <{client_email}>",
                    "studio_signatory": f"{studio_name} <{studio_email}>",
                },
            ),
        )
        return {
            "success": {
                "envelope_reference": envelope.envelope_reference,
                "status": envelope.status,
                "recipients": [self._recipient_public(r) for r in self._recipients_for(envelope_reference)],
            }
        }

    @tool
    @_guarded
    def discard_envelope_draft(self, envelope_reference: str) -> dict:
        """Remove a never-sent draft envelope so a fresh draft can be prepared for the revision.

        Args:
            envelope_reference: Draft envelope reference; the envelope must still be ``created``.

        Returns:
            dict: ``success`` with the discarded envelope reference, status ``discarded`` and
            ``discarded_at``. The envelope and its unnamed recipients are no longer readable.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        if envelope.status != "created":
            raise _Refuse(
                "envelope_not_discardable",
                "Only a draft envelope with status created can be discarded.",
                "envelope_reference",
            )
        discarded_at = self._now_text()
        for recipient in self._recipients_for(envelope_reference):
            self.config.recipients.pop(recipient.recipient_id, None)
        self.config.envelopes.pop(envelope_reference, None)
        self.config.signing_events = {
            key: event
            for key, event in self.config.signing_events.items()
            if event.envelope_reference != envelope_reference
        }
        return {
            "success": {
                "envelope_reference": envelope_reference,
                "status": "discarded",
                "discarded_at": discarded_at,
            }
        }

    # ------------------------------------------------- private send/sign helpers
    def _sendable(self, envelope: SignatureEnvelope) -> ProposalRevisionSnapshot:
        revision = self._revision(envelope.proposal_reference, envelope.revision_number)
        if revision is None:
            raise _Refuse(
                "revision_not_recorded",
                "The envelope's bound proposal revision is no longer recorded.",
                "envelope_reference",
            )
        current = self._current_revision(envelope.proposal_reference)
        if revision.state != "awaiting_approval" or current is None or current.revision_number != envelope.revision_number:
            raise _Refuse(
                "revision_not_current",
                "A later proposal revision is current; this envelope can no longer be sent.",
                "envelope_reference",
            )
        if self._now() >= _parse_instant(revision.valid_until):
            raise _Refuse(
                "revision_expired",
                "The proposal revision validity has passed; a fresh revision is required.",
                "envelope_reference",
            )
        return revision

    def _in_flight(self, envelope: SignatureEnvelope) -> str:
        status, _ = self._effective_status(envelope)
        if status not in ("sent", "delivered"):
            raise _Refuse(
                "envelope_not_in_flight",
                f"The envelope is {status}; only a sent or delivered envelope can record signing events.",
                "envelope_reference",
            )
        return status

    def _issue_acceptance(self, envelope: SignatureEnvelope) -> AcceptanceRecord:
        existing = self.config.acceptances.get(envelope.acceptance_reference or "")
        if existing is not None:
            return existing
        revision = self._revision(envelope.proposal_reference, envelope.revision_number)
        if revision is None:
            raise _Refuse(
                "revision_not_recorded",
                "The bound proposal revision is no longer recorded.",
                "envelope_reference",
            )
        client = self._recipient_by_role(envelope.envelope_reference, "CLIENT_SIGNATORY")
        studio = self._recipient_by_role(envelope.envelope_reference, "STUDIO_SIGNATORY")
        if client is None or studio is None or not client.signed_at or not studio.signed_at:
            raise _Refuse(
                "signatures_incomplete",
                "Both the client and studio signatures are required before an acceptance is issued.",
                "envelope_reference",
            )
        reference = self._alloc_acceptance_ref()
        acceptance = AcceptanceRecord(
            acceptance_reference=reference,
            envelope_reference=envelope.envelope_reference,
            proposal_reference=revision.proposal_reference,
            revision_number=revision.revision_number,
            asset_reference=revision.asset_reference,
            asset_revision=revision.asset_revision,
            export_reference=revision.export_reference,
            export_format=revision.export_format,
            accepted_fee_total_usd=revision.fee_total_usd,
            currency=revision.currency,
            signer_name=client.recipient_name or "",
            signer_email=client.recipient_email or "",
            signer_role="CLIENT_SIGNATORY",
            signed_at=_local(client.signed_at),
            signed_at_utc=_utc(client.signed_at),
            studio_signer_name=studio.recipient_name or "",
            studio_signed_at=_local(studio.signed_at),
            completed_at=envelope.completed_at or _utc(studio.signed_at),
            state="valid",
            state_reason=None,
            superseded_by_revision=None,
            acceptance_version=1,
            issued_at=envelope.completed_at or self._now_text(),
            issued_by=STUDIO_COORDINATOR,
        )
        self.config.acceptances[reference] = acceptance
        envelope.acceptance_reference = reference
        self._event(
            envelope.envelope_reference,
            "acceptance_issued",
            EventDetail(
                summary=f"Acceptance issued for revision {revision.revision_number}",
                acceptance_reference=reference,
                revision_number=revision.revision_number,
            ),
        )
        return acceptance

    @tool
    @_guarded
    def send_envelope(self, envelope_reference: str) -> dict:
        """Send a prepared draft to the client signatory, fixing expiry and starting the trail.

        Args:
            envelope_reference: Draft envelope to send; both template roles must be assigned and
            the bound proposal revision must still be the current awaiting-approval revision
            within its validity.

        Returns:
            dict: ``success`` with the envelope reference, status ``sent``, ``sent_at``, the fixed
            ``expires_at`` and both recipients, the client notified at routing order 1 and the
            studio countersigner still ``created``.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        if envelope.status != "created":
            raise _Refuse(
                "envelope_not_sendable",
                f"The envelope is {envelope.status}; only a draft with status created can be sent.",
                "envelope_reference",
            )
        template = self.config.envelope_templates.get(envelope.template_code)
        if template is None:
            raise _Refuse(
                "template_not_found",
                "The envelope's template is no longer in the catalogue.",
                "envelope_reference",
            )
        recipients = self._recipients_for(envelope_reference)
        for requirement in template.required_roles:
            match = [r for r in recipients if r.role_name == requirement.role_name]
            if not match or not match[0].recipient_name or not match[0].recipient_email:
                raise _Refuse(
                    "recipient_unassigned",
                    f"Role {requirement.role_name} must be assigned a name and email before sending.",
                    "envelope_reference",
                )
        if not envelope.subject.strip():
            raise _Refuse("subject_blank", "The envelope subject must not be blank before sending.", "envelope_reference")
        revision = self._sendable(envelope)

        now = self._now()
        now_text = self._now_text()
        expires = now.astimezone(timezone.utc) + timedelta(days=envelope.expire_after_days)
        valid_until = _parse_instant(revision.valid_until)
        if valid_until < expires:
            expires = valid_until
        envelope.status = "sent"
        envelope.sent_at = now_text
        envelope.expires_at = expires.astimezone(timezone.utc).isoformat()
        envelope.current_routing_order = 1
        for recipient in recipients:
            if recipient.routing_order == 1:
                recipient.status = "sent"
                recipient.sent_at = now_text
        self._event(
            envelope_reference,
            "sent",
            EventDetail(summary="Envelope sent to the client signatory", revision_number=envelope.revision_number),
        )
        return {
            "success": {
                "envelope_reference": envelope.envelope_reference,
                "status": envelope.status,
                "sent_at": envelope.sent_at,
                "expires_at": envelope.expires_at,
                "expire_after_days": envelope.expire_after_days,
                "current_routing_order": envelope.current_routing_order,
                "recipients": [self._recipient_public(r) for r in recipients],
            }
        }

    @tool
    @_guarded
    def resend_envelope(self, envelope_reference: str) -> dict:
        """Re-notify the pending signer at the current routing order without changing status.

        Args:
            envelope_reference: Sent or delivered envelope that is still awaiting a signature.

        Returns:
            dict: ``success`` with the envelope reference, effective ``status``,
            ``current_routing_order``, ``last_resent_at`` and the ``pending_recipient`` re-notified.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        self._in_flight(envelope)
        pending = None
        for recipient in self._recipients_for(envelope_reference):
            if recipient.routing_order == envelope.current_routing_order and recipient.status in ("sent", "delivered"):
                pending = recipient
                break
        if pending is None:
            raise _Refuse(
                "no_pending_recipient",
                "No recipient at the current routing order is awaiting notification.",
                "envelope_reference",
            )
        now_text = self._now_text()
        envelope.last_resent_at = now_text
        pending.sent_at = now_text
        self._event(
            envelope_reference,
            "resent",
            EventDetail(summary="Notification re-sent to the pending signer", role_name=pending.role_name),
            recipient_id=pending.recipient_id,
        )
        status, _ = self._effective_status(envelope)
        return {
            "success": {
                "envelope_reference": envelope.envelope_reference,
                "status": status,
                "current_routing_order": envelope.current_routing_order,
                "last_resent_at": envelope.last_resent_at,
                "pending_recipient": {
                    "recipient_id": pending.recipient_id,
                    "role_name": pending.role_name,
                    "recipient_name": pending.recipient_name,
                    "status": pending.status,
                },
            }
        }

    @tool
    @_guarded
    def record_recipient_access(
        self,
        envelope_reference: str,
        recipient_id: str,
        occurred_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record that the notified signer opened the envelope, moving it to delivered.

        Args:
            envelope_reference: Envelope that was opened; it must be sent or delivered.
            recipient_id: Recipient that accessed the envelope, from ``get_envelope``; it must be the
            recipient at the current routing order with status sent.
            occurred_at: ISO 8601 instant the signer opened it; not before that recipient's
            ``sent_at`` and not after the current instant.

        Returns:
            dict: ``success`` with the envelope reference, envelope ``status``, ``delivered_at`` and
            the updated ``recipient`` row.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        recipient_id = self._require_str(recipient_id, "recipient_id")
        occurred_text = self._require_str(occurred_at, "occurred_at")
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        self._in_flight(envelope)
        recipient = self._recipient(envelope_reference, recipient_id)
        if recipient is None:
            raise _Refuse(
                "recipient_not_found",
                "No recipient with that identifier belongs to the envelope.",
                "recipient_id",
            )
        if recipient.routing_order != envelope.current_routing_order or recipient.status != "sent":
            raise _Refuse(
                "recipient_not_current",
                "Only the notified recipient at the current routing order can record an access.",
                "recipient_id",
            )
        occurred = _parse_instant(occurred_text, "occurred_at")
        if recipient.sent_at and occurred < _parse_instant(recipient.sent_at):
            raise _Refuse(
                "access_before_send",
                "occurred_at must not precede the recipient's sent_at.",
                "occurred_at",
            )
        if occurred > self._now():
            raise _Refuse(
                "access_in_future",
                "occurred_at must not be later than the current instant.",
                "occurred_at",
            )
        recipient.status = "delivered"
        recipient.delivered_at = occurred_text
        if envelope.status == "sent":
            envelope.status = "delivered"
            envelope.delivered_at = occurred_text
        self._event(
            envelope_reference,
            "delivered",
            EventDetail(summary="Signer opened the envelope", role_name=recipient.role_name),
            recipient_id=recipient.recipient_id,
        )
        return {
            "success": {
                "envelope_reference": envelope.envelope_reference,
                "status": envelope.status,
                "delivered_at": envelope.delivered_at,
                "recipient": self._recipient_public(recipient),
            }
        }

    @tool
    @_guarded
    def record_recipient_signature(
        self,
        envelope_reference: str,
        recipient_id: str,
        signed_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
    ) -> dict:
        """Record an observed signature, advancing routing and issuing the acceptance on completion.

        Args:
            envelope_reference: Envelope being signed; it must be sent or delivered.
            recipient_id: Recipient who signed, from ``get_envelope``; must be at the current routing
            order with status sent or delivered.
            signed_at: ISO 8601 instant the signature was observed; not before the recipient's
            ``sent_at``, not before the earlier routing order's signature and not after now.

        Returns:
            dict: ``success`` with the envelope reference, status, ``completed_at``,
            ``current_routing_order``, ``acceptance_reference`` and ``acceptance_state`` (null until
            the final signer completes it) plus every recipient row.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        recipient_id = self._require_str(recipient_id, "recipient_id")
        signed_text = self._require_str(signed_at, "signed_at")
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        self._in_flight(envelope)
        recipient = self._recipient(envelope_reference, recipient_id)
        if recipient is None:
            raise _Refuse(
                "recipient_not_found",
                "No recipient with that identifier belongs to the envelope.",
                "recipient_id",
            )
        if recipient.status == "signed":
            raise _Refuse(
                "signature_already_recorded",
                "That recipient's signature is already recorded; correct it with correct_signing_event.",
                "recipient_id",
            )
        if recipient.routing_order != envelope.current_routing_order or recipient.status not in ("sent", "delivered"):
            raise _Refuse(
                "recipient_not_current",
                "Only the recipient at the current routing order can be recorded as signing.",
                "recipient_id",
            )
        signed = _parse_instant(signed_text, "signed_at")
        if recipient.sent_at and signed < _parse_instant(recipient.sent_at):
            raise _Refuse(
                "signature_before_send",
                "signed_at must not precede the recipient's sent_at.",
                "signed_at",
            )
        for other in self._recipients_for(envelope_reference):
            if other.routing_order < recipient.routing_order and other.signed_at:
                if signed < _parse_instant(other.signed_at):
                    raise _Refuse(
                        "signature_order_conflict",
                        "signed_at must not precede the earlier routing order's signature.",
                        "signed_at",
                    )
        if signed > self._now():
            raise _Refuse(
                "signature_in_future",
                "signed_at must not be later than the current instant.",
                "signed_at",
            )

        recipient.status = "signed"
        recipient.signed_at = signed_text
        self._event(
            envelope_reference,
            "signed",
            EventDetail(
                summary="Signature recorded",
                role_name=recipient.role_name,
                recipient_name=recipient.recipient_name,
            ),
            recipient_id=recipient.recipient_id,
        )

        remaining = [
            r
            for r in self._recipients_for(envelope_reference)
            if r.status != "signed" and r.routing_order > recipient.routing_order
        ]
        if remaining:
            next_order = min(r.routing_order for r in remaining)
            envelope.current_routing_order = next_order
            for other in remaining:
                if other.routing_order == next_order:
                    other.status = "sent"
                    other.sent_at = signed_text
        else:
            signed_times = [
                _parse_instant(r.signed_at) for r in self._recipients_for(envelope_reference) if r.signed_at
            ]
            latest = max(signed_times) if signed_times else signed
            envelope.status = "completed"
            envelope.completed_at = latest.astimezone(timezone.utc).isoformat()
            envelope.current_routing_order = recipient.routing_order
            self._event(
                envelope_reference,
                "completed",
                EventDetail(summary="All required recipients signed", revision_number=envelope.revision_number),
            )
            self._issue_acceptance(envelope)

        acc = self.config.acceptances.get(envelope.acceptance_reference) if envelope.acceptance_reference else None
        return {
            "success": {
                "envelope_reference": envelope.envelope_reference,
                "status": envelope.status,
                "completed_at": envelope.completed_at,
                "current_routing_order": envelope.current_routing_order,
                "acceptance_reference": envelope.acceptance_reference,
                "acceptance_state": self._acceptance_effective_state(acc) if acc else None,
                "recipients": [self._recipient_public(r) for r in self._recipients_for(envelope_reference)],
            }
        }

    @tool
    @_guarded
    def record_recipient_decline(
        self,
        envelope_reference: str,
        recipient_id: str,
        decline_reason_code: Literal[
            "PRICE_NOT_AGREED",
            "SCOPE_MISMATCH",
            "TIMELINE_NOT_WORKABLE",
            "NEEDS_INTERNAL_APPROVAL",
            "WRONG_RECIPIENT",
            "OTHER",
        ],
        declined_at: Annotated[str, Field(json_schema_extra={"format": "date-time"})],
        decline_note: Optional[str] = None,
    ) -> dict:
        """Record a signer's refusal, making the envelope terminal with no acceptance issued.

        Args:
            envelope_reference: Envelope being declined; it must be sent or delivered.
            recipient_id: Recipient who declined; must be at the current routing order.
            decline_reason_code: One of the decline reason codes from ``get_reference_data``.
            declined_at: ISO 8601 instant the decline was observed; not before the recipient's
            ``sent_at`` and not after the current instant.
            decline_note: Optional free-text detail supplied by the signer.

        Returns:
            dict: ``success`` with the envelope reference, status ``declined``, a null
            ``acceptance_reference`` and every recipient row including the decline reason.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        recipient_id = self._require_str(recipient_id, "recipient_id")
        reason = self._require_str(decline_reason_code, "decline_reason_code")
        declined_text = self._require_str(declined_at, "declined_at")
        note = None
        if decline_note is not None:
            note = self._require_str(decline_note, "decline_note", blank_ok=True)
        if reason not in DECLINE_REASON_CODES:
            raise _Refuse(
                "invalid_decline_reason_code",
                "decline_reason_code must be one of the codes returned by get_reference_data.",
                "decline_reason_code",
            )
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        self._in_flight(envelope)
        recipient = self._recipient(envelope_reference, recipient_id)
        if recipient is None:
            raise _Refuse(
                "recipient_not_found",
                "No recipient with that identifier belongs to the envelope.",
                "recipient_id",
            )
        if recipient.routing_order != envelope.current_routing_order or recipient.status not in ("sent", "delivered"):
            raise _Refuse(
                "recipient_not_current",
                "Only the notified recipient at the current routing order can decline.",
                "recipient_id",
            )
        declined = _parse_instant(declined_text, "declined_at")
        if recipient.sent_at and declined < _parse_instant(recipient.sent_at):
            raise _Refuse(
                "decline_before_send",
                "declined_at must not precede the recipient's sent_at.",
                "declined_at",
            )
        if declined > self._now():
            raise _Refuse(
                "decline_in_future",
                "declined_at must not be later than the current instant.",
                "declined_at",
            )
        recipient.status = "declined"
        recipient.declined_at = declined_text
        recipient.decline_reason_code = reason
        recipient.decline_note = note
        envelope.status = "declined"
        self._event(
            envelope_reference,
            "declined",
            EventDetail(summary="Signer declined the envelope", reason_code=reason, role_name=recipient.role_name),
            recipient_id=recipient.recipient_id,
        )
        return {
            "success": {
                "envelope_reference": envelope.envelope_reference,
                "status": envelope.status,
                "acceptance_reference": envelope.acceptance_reference,
                "recipients": [self._recipient_public(r) for r in self._recipients_for(envelope_reference)],
            }
        }

    @tool
    @_guarded
    def void_envelope(
        self,
        envelope_reference: str,
        void_reason_code: Literal[
            "WRONG_RECIPIENT",
            "WRONG_REVISION",
            "WRONG_TEMPLATE",
            "DUPLICATE_ENVELOPE",
            "CLIENT_WITHDREW",
            "OTHER",
        ],
        void_note: Optional[str] = None,
    ) -> dict:
        """Void an unsent, sent or delivered envelope with a reason so it can be re-prepared.

        Args:
            envelope_reference: Envelope to void; it must be created, sent or delivered. A completed
            envelope cannot be voided, use ``supersede_envelope`` instead.
            void_reason_code: One of the void reason codes from ``get_reference_data``.
            void_note: Optional note explaining the void; stored on the envelope.

        Returns:
            dict: ``success`` with the voided envelope reference, status ``voided``, ``voided_at``,
            the reason code and note, and a null ``acceptance_reference``.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        reason = self._require_str(void_reason_code, "void_reason_code")
        note = None
        if void_note is not None:
            note = self._require_str(void_note, "void_note", blank_ok=True)
        if reason not in VOID_REASON_CODES:
            raise _Refuse(
                "invalid_void_reason_code",
                "void_reason_code must be one of the codes returned by get_reference_data.",
                "void_reason_code",
            )
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        status, _ = self._effective_status(envelope)
        if status == "completed":
            raise _Refuse(
                "envelope_completed",
                "A completed envelope cannot be voided; supersede it instead.",
                "envelope_reference",
            )
        if status not in ("created", "sent", "delivered"):
            raise _Refuse(
                "envelope_not_voidable",
                f"The envelope is {status}; only a created, sent or delivered envelope can be voided.",
                "envelope_reference",
            )
        envelope.status = "voided"
        envelope.voided_at = self._now_text()
        envelope.voided_reason_code = reason
        envelope.voided_note = note
        self._event(
            envelope_reference,
            "voided",
            EventDetail(summary="Envelope voided", reason_code=reason),
        )
        return {
            "success": {
                "envelope_reference": envelope.envelope_reference,
                "status": envelope.status,
                "voided_at": envelope.voided_at,
                "voided_reason_code": envelope.voided_reason_code,
                "voided_note": envelope.voided_note,
                "acceptance_reference": envelope.acceptance_reference,
            }
        }

    @tool
    @_guarded
    def supersede_envelope(
        self,
        envelope_reference: str,
        supersede_reason_code: Literal[
            "NEWER_PROPOSAL_REVISION", "WRONG_REVISION_BOUND", "WRONG_SIGNATORY", "OTHER"
        ],
        superseded_by_revision: Optional[int] = None,
    ) -> dict:
        """Retire an in-flight or completed envelope, making any acceptance it issued stale.

        Args:
            envelope_reference: Envelope to retire; it must be created, sent, delivered or completed.
            supersede_reason_code: One of the supersede reason codes from ``get_reference_data``.
            superseded_by_revision: Optional later proposal revision number that replaces this
            envelope's binding; recorded on the envelope and on its staled acceptance.

        Returns:
            dict: ``success`` with the envelope reference, status, ``superseded_at``, the reason code,
            ``superseded_by_revision`` and the ``acceptance`` summary now reported stale.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        reason = self._require_str(supersede_reason_code, "supersede_reason_code")
        by_revision = self._optional_int(superseded_by_revision, "superseded_by_revision")
        if reason not in SUPERSEDE_REASON_CODES:
            raise _Refuse(
                "invalid_supersede_reason_code",
                "supersede_reason_code must be one of the codes returned by get_reference_data.",
                "supersede_reason_code",
            )
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        status, _ = self._effective_status(envelope)
        if status not in ("created", "sent", "delivered", "completed"):
            raise _Refuse(
                "envelope_not_supersedable",
                f"The envelope is {status}; only a created, sent, delivered or completed envelope can be superseded.",
                "envelope_reference",
            )
        if by_revision is not None and by_revision <= envelope.revision_number:
            raise _Refuse(
                "invalid_superseded_by_revision",
                "superseded_by_revision must be a later proposal revision number than the bound revision.",
                "superseded_by_revision",
            )
        envelope.superseded_at = self._now_text()
        envelope.supersede_reason_code = reason
        envelope.superseded_by_revision = by_revision
        if status in ("created", "sent", "delivered"):
            envelope.status = "superseded"
        self._event(
            envelope_reference,
            "superseded",
            EventDetail(summary="Envelope superseded", reason_code=reason, revision_number=by_revision),
        )
        acc = self.config.acceptances.get(envelope.acceptance_reference) if envelope.acceptance_reference else None
        if acc is not None and acc.state != "revoked":
            acc.state = "stale"
            acc.state_reason = f"envelope_superseded: {reason}"
            if by_revision is not None:
                acc.superseded_by_revision = by_revision
        return {
            "success": {
                "envelope_reference": envelope.envelope_reference,
                "status": envelope.status,
                "superseded_at": envelope.superseded_at,
                "supersede_reason_code": envelope.supersede_reason_code,
                "superseded_by_revision": envelope.superseded_by_revision,
                "acceptance": self._acceptance_summary(acc) if acc is not None else None,
            }
        }

    @tool
    @_guarded
    def correct_signing_event(
        self,
        envelope_reference: str,
        recipient_id: str,
        corrected_signed_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        corrected_recipient_name: Optional[str] = None,
        corrected_recipient_email: Optional[str] = None,
    ) -> dict:
        """Repair a recorded signer identity or signing time with a before/after audit trail.

        Args:
            envelope_reference: Envelope holding the recorded signature; it must be sent,
            delivered or completed.
            recipient_id: Recipient whose signature is corrected; it must already be signed.
            corrected_signed_at: Replacement signature instant; must respect the recipient's
            ``sent_at``, the earlier routing order's signature, the current instant and the client
            before studio order.
            corrected_recipient_name: Replacement signer full name; must not be blank.
            corrected_recipient_email: Replacement signer email; must differ from the other signer.

        Returns:
            dict: ``success`` with the envelope readback (status, recipients, signing times) and the
            ``acceptance`` summary, whose version increments on a time fix or whose state becomes
            ``revoked`` when a completed signer identity is corrected.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        recipient_id = self._require_str(recipient_id, "recipient_id")
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        status, _ = self._effective_status(envelope)
        if status not in ("sent", "delivered", "completed"):
            raise _Refuse(
                "envelope_not_correctable",
                f"The envelope is {status}; only a sent, delivered or completed envelope can be corrected.",
                "envelope_reference",
            )
        recipient = self._recipient(envelope_reference, recipient_id)
        if recipient is None:
            raise _Refuse(
                "recipient_not_found",
                "No recipient with that identifier belongs to the envelope.",
                "recipient_id",
            )
        if recipient.status != "signed" or not recipient.signed_at:
            raise _Refuse(
                "no_recorded_signature",
                "Only a recipient with an already recorded signature can be corrected.",
                "recipient_id",
            )
        if corrected_signed_at is None and corrected_recipient_name is None and corrected_recipient_email is None:
            raise _Refuse(
                "nothing_to_correct",
                "Supply at least one of corrected_signed_at, corrected_recipient_name or "
                "corrected_recipient_email.",
                None,
            )

        others = [r for r in self._recipients_for(envelope_reference) if r.recipient_id != recipient_id]
        before: Dict[str, str] = {}
        after: Dict[str, str] = {}

        new_signed_at = recipient.signed_at
        if corrected_signed_at is not None:
            new_text = self._require_str(corrected_signed_at, "corrected_signed_at")
            new_dt = _parse_instant(new_text, "corrected_signed_at")
            if new_dt == _parse_instant(recipient.signed_at):
                raise _Refuse(
                    "value_unchanged",
                    "corrected_signed_at already has that value.",
                    "corrected_signed_at",
                )
            if recipient.sent_at and new_dt < _parse_instant(recipient.sent_at):
                raise _Refuse(
                    "signature_before_send",
                    "The corrected signature time would precede the recipient's sent_at.",
                    "corrected_signed_at",
                )
            for other in others:
                if other.routing_order < recipient.routing_order and other.signed_at:
                    if new_dt < _parse_instant(other.signed_at):
                        raise _Refuse(
                            "signature_order_conflict",
                            "The corrected signature time would precede the prior routing order's signature.",
                            "corrected_signed_at",
                        )
            if new_dt > self._now():
                raise _Refuse(
                    "signature_in_future",
                    "The corrected signature time must not be later than the current instant.",
                    "corrected_signed_at",
                )
            before["signed_at"] = recipient.signed_at
            after["signed_at"] = new_text
            new_signed_at = new_text

        new_name = recipient.recipient_name
        new_email = recipient.recipient_email
        if corrected_recipient_name is not None:
            name = self._require_str(corrected_recipient_name, "corrected_recipient_name")
            if name == recipient.recipient_name:
                raise _Refuse(
                    "value_unchanged", "corrected_recipient_name already has that value.", "corrected_recipient_name"
                )
            before["recipient_name"] = recipient.recipient_name or ""
            after["recipient_name"] = name
            new_name = name
        if corrected_recipient_email is not None:
            email = self._require_str(corrected_recipient_email, "corrected_recipient_email")
            if not self._valid_email(email):
                raise _Refuse(
                    "invalid_email",
                    "corrected_recipient_email must be a valid email address.",
                    "corrected_recipient_email",
                )
            if email == recipient.recipient_email:
                raise _Refuse(
                    "value_unchanged", "corrected_recipient_email already has that value.", "corrected_recipient_email"
                )
            for other in others:
                if other.recipient_email and other.recipient_email.strip().lower() == email.strip().lower():
                    raise _Refuse(
                        "duplicate_recipient_email",
                        "The corrected email must differ from the other signer's email.",
                        "corrected_recipient_email",
                    )
            before["recipient_email"] = recipient.recipient_email or ""
            after["recipient_email"] = email
            new_email = email

        # causal order between the client acceptance and the studio countersignature
        times = {recipient.recipient_id: new_signed_at}
        for other in others:
            times[other.recipient_id] = other.signed_at
        client = self._recipient_by_role(envelope_reference, "CLIENT_SIGNATORY")
        studio = self._recipient_by_role(envelope_reference, "STUDIO_SIGNATORY")
        if client is not None and studio is not None:
            client_time = times.get(client.recipient_id)
            studio_time = times.get(studio.recipient_id)
            if client_time and studio_time and _parse_instant(client_time) > _parse_instant(studio_time):
                raise _Refuse(
                    "signature_order_conflict",
                    "The client signature must not be later than the studio countersignature.",
                    "corrected_signed_at",
                )

        identity_changed = new_name != recipient.recipient_name or new_email != recipient.recipient_email
        recipient.signed_at = new_signed_at
        recipient.recipient_name = new_name
        recipient.recipient_email = new_email
        self._event(
            envelope_reference,
            "corrected",
            EventDetail(summary="Recorded signing facts corrected", before=before, after=after),
            recipient_id=recipient.recipient_id,
        )

        acc = self.config.acceptances.get(envelope.acceptance_reference) if envelope.acceptance_reference else None
        if acc is not None and envelope.status == "completed":
            if "signed_at" in after:
                times_all = [
                    _parse_instant(r.signed_at) for r in self._recipients_for(envelope_reference) if r.signed_at
                ]
                if times_all:
                    envelope.completed_at = max(times_all).astimezone(timezone.utc).isoformat()
                    acc.completed_at = envelope.completed_at
                client_now = self._recipient_by_role(envelope_reference, "CLIENT_SIGNATORY")
                studio_now = self._recipient_by_role(envelope_reference, "STUDIO_SIGNATORY")
                if client_now is not None and client_now.signed_at:
                    acc.signed_at = _local(client_now.signed_at)
                    acc.signed_at_utc = _utc(client_now.signed_at)
                if studio_now is not None and studio_now.signed_at:
                    acc.studio_signed_at = _local(studio_now.signed_at)
                acc.acceptance_version += 1
            if identity_changed and acc.state != "revoked":
                acc.state = "revoked"
                acc.state_reason = "signer_identity_corrected"
                self._event(
                    envelope_reference,
                    "acceptance_revoked",
                    EventDetail(
                        summary="Acceptance revoked because a completed signer identity was corrected",
                        acceptance_reference=acc.acceptance_reference,
                    ),
                    recipient_id=recipient.recipient_id,
                )

        payload = self._envelope_public(envelope)
        payload["acceptance"] = self._acceptance_summary(acc) if acc is not None else None
        return {"success": payload}

    @tool
    @_guarded
    def get_envelope(self, envelope_reference: str) -> dict:
        """Read one envelope in full: binding, template, recipients, expiry, retirement and events.

        Args:
            envelope_reference: Envelope reference such as ENV-2026-0001.

        Returns:
            dict: ``success`` with the envelope reference, stored ``status`` and computed
            ``effective_status`` (``expired`` once ``expires_at`` has passed), the bound proposal
            revision, recipients with per-recipient timestamps, void/supersede facts, the
            ``acceptance`` summary and the ordered ``events`` trail.
        """
        envelope_reference = self._require_str(envelope_reference, "envelope_reference")
        envelope = self.config.envelopes.get(envelope_reference)
        if envelope is None:
            raise _Refuse("envelope_not_found", "No envelope exists with that reference.", "envelope_reference")
        return {"success": self._envelope_public(envelope, with_events=True)}

    @tool
    @_guarded
    def list_envelopes(
        self,
        proposal_reference: Optional[str] = None,
        revision_number: Optional[int] = None,
        status: Optional[
            Literal[
                "created",
                "sent",
                "delivered",
                "completed",
                "declined",
                "voided",
                "expired",
                "superseded",
            ]
        ] = None,
        sent_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        sent_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        start_position: int = 0,
        page_size: int = 20,
    ) -> dict:
        """List envelopes for the case view, newest first, with signing status at a glance.

        Args:
            proposal_reference: Optional exact proposal reference filter.
            revision_number: Optional proposal revision number filter.
            status: Optional filter on the effective status: created, sent, delivered, completed,
            declined, voided, expired or superseded.
            sent_from: Optional inclusive lower bound on ``sent_at``, ISO 8601.
            sent_to: Optional inclusive upper bound on ``sent_at``, ISO 8601.
            start_position: Zero-based index of the first row; default 0.
            page_size: Rows per page, default 20, maximum 100.

        Returns:
            dict: ``success`` with ``envelopes`` rows (reference, status, effective status, revision
            binding, template, sent/expiry, routing order, acceptance state and recipient count) plus
            ``result_set_size``, ``start_position`` and ``total_set_size``.
        """
        if proposal_reference is not None:
            proposal_reference = self._require_str(proposal_reference, "proposal_reference")
        revision_filter = self._optional_int(revision_number, "revision_number")
        if status is not None:
            status = self._require_str(status, "status")
            if status not in (
                "created",
                "sent",
                "delivered",
                "completed",
                "declined",
                "voided",
                "expired",
                "superseded",
            ):
                raise _Refuse(
                    "invalid_status",
                    "status must be one of the envelope statuses returned by get_reference_data.",
                    "status",
                )
        lower = _parse_instant(sent_from, "sent_from") if sent_from is not None else None
        upper = _parse_instant(sent_to, "sent_to") if sent_to is not None else None
        start, size = self._page_args(start_position, page_size)
        rows = []
        for envelope in self.config.envelopes.values():
            if proposal_reference is not None and envelope.proposal_reference != proposal_reference:
                continue
            if revision_filter is not None and envelope.revision_number != revision_filter:
                continue
            effective, _ = self._effective_status(envelope)
            if status is not None and effective != status:
                continue
            if lower is not None or upper is not None:
                if envelope.sent_at is None:
                    continue
                sent = _parse_instant(envelope.sent_at)
                if lower is not None and sent < lower:
                    continue
                if upper is not None and sent > upper:
                    continue
            rows.append(envelope)
        rows.sort(key=lambda e: (e.created_at, e.envelope_reference), reverse=True)
        page = rows[start : start + size]
        envelopes = []
        for envelope in page:
            effective, _ = self._effective_status(envelope)
            acc = self.config.acceptances.get(envelope.acceptance_reference) if envelope.acceptance_reference else None
            envelopes.append(
                {
                    "envelope_reference": envelope.envelope_reference,
                    "status": envelope.status,
                    "effective_status": effective,
                    "proposal_reference": envelope.proposal_reference,
                    "revision_number": envelope.revision_number,
                    "template_code": envelope.template_code,
                    "sent_at": envelope.sent_at,
                    "expires_at": envelope.expires_at,
                    "current_routing_order": envelope.current_routing_order,
                    "acceptance_reference": envelope.acceptance_reference,
                    "acceptance_state": self._acceptance_effective_state(acc) if acc else None,
                    "recipient_count": len(self._recipients_for(envelope.envelope_reference)),
                }
            )
        return {
            "success": {
                "envelopes": envelopes,
                "result_set_size": len(envelopes),
                "start_position": start,
                "total_set_size": len(rows),
            }
        }

    @tool
    @_guarded
    def get_acceptance(self, acceptance_reference: str) -> dict:
        """Read the acceptance a completed envelope issued, including any hold condition.

        Args:
            acceptance_reference: Acceptance reference such as ACC-2026-0001, from ``get_envelope``,
            ``list_envelopes`` or ``record_recipient_signature``.

        Returns:
            dict: ``success`` with the acceptance reference, envelope, proposal and asset revision
            covered, ``is_current_revision``, the accepted fee, signer name and signing time in
            studio local time, ``state`` (valid, stale or revoked) and its ``state_reason``.
        """
        acceptance_reference = self._require_str(acceptance_reference, "acceptance_reference")
        acc = self.config.acceptances.get(acceptance_reference)
        if acc is None:
            raise _Refuse(
                "acceptance_not_found",
                "No acceptance exists with that reference.",
                "acceptance_reference",
            )
        current = self._current_revision(acc.proposal_reference)
        return {
            "success": {
                "acceptance_reference": acc.acceptance_reference,
                "envelope_reference": acc.envelope_reference,
                "proposal_reference": acc.proposal_reference,
                "revision_number": acc.revision_number,
                "is_current_revision": current is not None and current.revision_number == acc.revision_number,
                "asset_reference": acc.asset_reference,
                "asset_revision": acc.asset_revision,
                "export_reference": acc.export_reference,
                "export_format": acc.export_format,
                "accepted_fee_total_usd": acc.accepted_fee_total_usd,
                "currency": acc.currency,
                "signer_name": acc.signer_name,
                "signer_email": acc.signer_email,
                "signer_role": acc.signer_role,
                "signed_at": acc.signed_at,
                "signed_at_utc": acc.signed_at_utc,
                "studio_signer_name": acc.studio_signer_name,
                "studio_signed_at": acc.studio_signed_at,
                "completed_at": acc.completed_at,
                "state": self._acceptance_effective_state(acc),
                "state_reason": self._acceptance_state_reason(acc),
                "superseded_by_revision": acc.superseded_by_revision,
                "acceptance_version": acc.acceptance_version,
                "issued_at": acc.issued_at,
            }
        }


AUTHORING_POLICY = {
    "seed": ["/envelope_templates"],
    "advance": [],
    "protected": [
        "/envelopes",
        "/recipients",
        "/acceptances",
        "/signing_events",
        "/proposal_revisions",
    ],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot see when Seed or Advance rewrites state."""
    if mode not in ("seed", "advance"):
        return
    templates = after.get("envelope_templates") or {}
    revisions = after.get("proposal_revisions") or {}
    envelopes = after.get("envelopes") or {}
    recipients = after.get("recipients") or {}
    acceptances = after.get("acceptances") or {}
    events = after.get("signing_events") or {}

    for code, template in templates.items():
        roles = template.get("required_roles") or []
        orders = sorted(role.get("routing_order") for role in roles)
        names = sorted(role.get("role_name") for role in roles)
        if orders != [1, 2] or names != ["CLIENT_SIGNATORY", "STUDIO_SIGNATORY"]:
            raise ValueError(
                f"envelope_templates[{code}].required_roles must be CLIENT_SIGNATORY at routing order 1 "
                f"and STUDIO_SIGNATORY at routing order 2"
            )

    for key, envelope in envelopes.items():
        if envelope.get("template_code") not in templates:
            raise ValueError(
                f"envelopes[{key}].template_code '{envelope.get('template_code')}' is not a seeded template; "
                f"accepted codes are {sorted(templates)}"
            )
        revision_key = f"{envelope.get('proposal_reference')}::{envelope.get('revision_number')}"
        if revision_key not in revisions:
            raise ValueError(
                f"envelopes[{key}] binds proposal revision {revision_key} that is not recorded; "
                f"record the proposal revision first"
            )
        if envelope.get("status") == "completed" and not envelope.get("acceptance_reference"):
            raise ValueError(f"envelopes[{key}] is completed but has no acceptance_reference")

    for key, recipient in recipients.items():
        envelope = envelopes.get(recipient.get("envelope_reference"))
        if envelope is None:
            raise ValueError(
                f"recipients[{key}].envelope_reference '{recipient.get('envelope_reference')}' has no envelope; "
                f"accepted envelope references are {sorted(envelopes)}"
            )
        if recipient.get("role_name") == "CLIENT_SIGNATORY" and recipient.get("routing_order") != 1:
            raise ValueError(f"recipients[{key}].routing_order must be 1 for CLIENT_SIGNATORY")
        if recipient.get("role_name") == "STUDIO_SIGNATORY" and recipient.get("routing_order") != 2:
            raise ValueError(f"recipients[{key}].routing_order must be 2 for STUDIO_SIGNATORY")

    for key, acceptance in acceptances.items():
        envelope = envelopes.get(acceptance.get("envelope_reference"))
        if envelope is None:
            raise ValueError(f"acceptances[{key}].envelope_reference has no envelope")
        if (
            envelope.get("proposal_reference") != acceptance.get("proposal_reference")
            or envelope.get("revision_number") != acceptance.get("revision_number")
        ):
            raise ValueError(
                f"acceptances[{key}] must name the proposal revision bound to its envelope "
                f"({envelope.get('proposal_reference')} revision {envelope.get('revision_number')})"
            )
        revision = revisions.get(
            f"{acceptance.get('proposal_reference')}::{acceptance.get('revision_number')}"
        )
        if revision is None:
            raise ValueError(f"acceptances[{key}] names a proposal revision that is not recorded")
        if float(revision.get("fee_total_usd")) != float(acceptance.get("accepted_fee_total_usd")):
            raise ValueError(
                f"acceptances[{key}].accepted_fee_total_usd must equal the bound revision fee "
                f"{revision.get('fee_total_usd')}"
            )

    for key, event in events.items():
        if event.get("envelope_reference") not in envelopes:
            raise ValueError(f"signing_events[{key}].envelope_reference has no envelope")


DATABASE_SCHEMA = [
    RoleRequirement,
    EnvelopeTemplate,
    ProposalRevisionSnapshot,
    EnvelopeRecipient,
    SignatureEnvelope,
    EventDetail,
    SigningEvent,
    AcceptanceRecord,
    MainModel,
]

TOOL_CLASS = SignoffDesk
