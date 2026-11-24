from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPERATOR_ADDRESS = "agent@palmetto.example"
OPERATOR_NAME = "Palmetto Process Supply Support"
SEEDED_TAGS = ["product-failure", "replacement-part", "warranty", "shipping", "invoice", "escalation"]
DELIVERY_STATUSES = ["accepted", "delivered", "deferred", "bounced", "failed", "complaint"]
DSN_STATUS_CODES = ["2.0.0", "4.2.2", "4.4.7", "5.1.1", "5.2.2", "5.7.1"]
DSN_ACTION_BY_STATUS = {
    "accepted": "relayed",
    "delivered": "delivered",
    "deferred": "delayed",
    "bounced": "failed",
    "failed": "failed",
    "complaint": "delivered",
}
TERMINAL_RECEIPT_STATUSES = {"delivered", "bounced", "failed", "complaint"}
_UNSET = object()


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _normalise_instant(value: str) -> str:
    return _parse_instant(value).isoformat().replace("+00:00", "Z")


def _msg_event_instant(msg) -> str:
    if isinstance(msg, dict):
        return msg.get("received_at") or msg.get("sent_at") or msg.get("recorded_at")
    return msg.received_at or msg.sent_at or msg.recorded_at


def _msg_sort_key(msg):
    instant = _msg_event_instant(msg)
    recorded = msg.get("recorded_at") if isinstance(msg, dict) else msg.recorded_at
    ref = msg.get("message_reference") if isinstance(msg, dict) else msg.message_reference
    return (_parse_instant(instant), _parse_instant(recorded), ref)


def _subject_normalised(subject: str) -> str:
    text = subject or ""
    while True:
        stripped = re.sub(r"^\s*(re|fwd?)\s*:\s*", "", text, flags=re.IGNORECASE)
        if stripped == text:
            break
        text = stripped
    return re.sub(r"\s+", " ", text).strip()


def _normalise_tag(tag: str) -> str:
    text = tag.strip().lower().replace("_", "-").replace(" ", "-")
    text = re.sub(r"-+", "-", text).strip("-")
    return text


class MailAddress(BaseModel):
    name: Optional[str] = None
    address: str
    contact_reference: Optional[str] = None


class Participant(BaseModel):
    name: Optional[str] = None
    address: str
    direction: Literal["inbound", "outbound"]


class AttachmentMetadata(BaseModel):
    filename: str
    content_type: str
    size_bytes: int
    sha256: str


class PriorValue(BaseModel):
    field: str
    previous_value: Optional[str] = None
    reason_code: str
    corrected_at: str


class Conversation(BaseModel):
    conversation_reference: str
    channel: Literal["email"] = "email"
    subject_normalised: str = ""
    status: Literal["open", "awaiting_customer", "closed"] = "open"
    organization_reference: Optional[str] = None
    account_reference: Optional[str] = None
    contact_reference: Optional[str] = None
    case_reference: Optional[str] = None
    tags: List[str] = []
    participants: List[Participant] = []
    original_message_reference: Optional[str] = None
    latest_message_reference: Optional[str] = None
    first_received_at: Optional[str] = None
    last_message_at: Optional[str] = None
    inbound_message_count: int = 0
    outbound_message_count: int = 0
    created_at: str
    updated_at: str


class Message(BaseModel):
    message_reference: str
    conversation_reference: str
    direction: Literal["inbound", "outbound"]
    status: Literal["active", "corrected", "void"] = "active"
    internet_message_id: Optional[str] = None
    in_reply_to_message_id: Optional[str] = None
    references_message_ids: List[str] = []
    sender: MailAddress
    to: List[MailAddress] = []
    cc: List[MailAddress] = []
    bcc: List[MailAddress] = []
    reply_to: Optional[List[MailAddress]] = None
    subject_as_received: str = ""
    body_text: str = ""
    body_html: Optional[str] = None
    attachment_metadata: List[AttachmentMetadata] = []
    received_at: Optional[str] = None
    sent_at: Optional[str] = None
    recorded_at: str
    delivery_state: Optional[Literal["accepted", "delivered", "deferred", "bounced", "failed", "complaint"]] = None
    attempt_number: int = 1
    resend_of_message_reference: Optional[str] = None
    prior_values: List[PriorValue] = []


class ReplyDraft(BaseModel):
    draft_reference: str
    conversation_reference: str
    in_reply_to_message_reference: Optional[str] = None
    recipients: List[MailAddress] = []
    cc: List[MailAddress] = []
    subject: str = ""
    body_text: str = ""
    status: Literal["draft", "discarded", "sent"] = "draft"
    sent_message_reference: Optional[str] = None
    created_at: str
    updated_at: str


class DeliveryReceipt(BaseModel):
    receipt_reference: str
    message_reference: str
    conversation_reference: str
    attempt_number: int
    recipient_address: str
    recipient_display_name: Optional[str] = None
    recipient_contact_reference: Optional[str] = None
    status: Literal["accepted", "delivered", "deferred", "bounced", "failed", "complaint"]
    record_state: Literal["active", "superseded"] = "active"
    dsn_action: Literal["delivered", "failed", "delayed", "relayed"]
    dsn_status_code: Optional[str] = None
    diagnostic_code: Optional[str] = None
    remote_mta: Optional[str] = None
    occurred_at: str
    recorded_at: str
    source: str = "simulated"
    superseded_by_receipt_reference: Optional[str] = None
    correction_reason_code: Optional[str] = None
    correction_note: Optional[str] = None


class ConversationEvent(BaseModel):
    event_reference: str
    conversation_reference: str
    message_reference: Optional[str] = None
    receipt_reference: Optional[str] = None
    draft_reference: Optional[str] = None
    event_type: Literal[
        "message_recorded",
        "conversation_reopened",
        "draft_created",
        "draft_updated",
        "draft_discarded",
        "reply_sent",
        "reply_resent",
        "receipt_recorded",
        "receipt_corrected",
        "tag_added",
        "tag_removed",
        "references_recorded",
        "references_corrected",
        "message_corrected",
        "message_voided",
        "status_changed",
    ]
    occurred_at: str
    actor: str = OPERATOR_ADDRESS
    detail: Dict[str, Optional[Union[str, int, bool]]] = {}


def _opening_conversations() -> Dict[str, Conversation]:
    return {
        "cnv_1": Conversation(
            conversation_reference="cnv_1",
            channel="email",
            subject_normalised="Replacement part 88-4410 failure",
            status="open",
            tags=["product-failure", "replacement-part"],
            participants=[Participant(name="Dana Whitfield", address="dana.whitfield@customer.example", direction="inbound")],
            original_message_reference="msg_1",
            latest_message_reference="msg_1",
            first_received_at="2026-07-20T13:52:00Z",
            last_message_at="2026-07-20T13:52:00Z",
            inbound_message_count=1,
            outbound_message_count=0,
            created_at="2026-07-20T13:52:00Z",
            updated_at="2026-07-20T13:52:00Z",
        ),
        "cnv_2": Conversation(
            conversation_reference="cnv_2",
            channel="email",
            subject_normalised="Replacement part 88-4410 failure",
            status="awaiting_customer",
            organization_reference="org_8841",
            account_reference="acc_2210",
            contact_reference="ctc_5517",
            tags=["replacement-part"],
            participants=[
                Participant(name="Dana Whitfield", address="d.whitfield@customer.example", direction="inbound"),
                Participant(name=OPERATOR_NAME, address=OPERATOR_ADDRESS, direction="outbound"),
            ],
            original_message_reference="msg_2",
            latest_message_reference="msg_3",
            first_received_at="2026-07-16T13:05:00Z",
            last_message_at="2026-07-16T18:18:00Z",
            inbound_message_count=1,
            outbound_message_count=1,
            created_at="2026-07-16T13:05:00Z",
            updated_at="2026-07-16T18:22:41Z",
        ),
        "cnv_3": Conversation(
            conversation_reference="cnv_3",
            channel="email",
            subject_normalised="Shipping delay on order SO-4471",
            status="awaiting_customer",
            organization_reference="org_8841",
            account_reference="acc_2210",
            contact_reference="ctc_5517",
            tags=["shipping"],
            participants=[
                Participant(name="Dana Whitfield", address="dana.whitfield@customer.example", direction="inbound"),
                Participant(name=OPERATOR_NAME, address=OPERATOR_ADDRESS, direction="outbound"),
            ],
            original_message_reference="msg_4",
            latest_message_reference="msg_5",
            first_received_at="2026-07-17T13:20:00Z",
            last_message_at="2026-07-17T15:00:00Z",
            inbound_message_count=1,
            outbound_message_count=1,
            created_at="2026-07-17T13:20:00Z",
            updated_at="2026-07-17T15:02:00Z",
        ),
        "cnv_4": Conversation(
            conversation_reference="cnv_4",
            channel="email",
            subject_normalised="Invoice INV-88213 question",
            status="closed",
            organization_reference="org_8841",
            account_reference="acc_2210",
            contact_reference="ctc_5517",
            tags=["invoice"],
            participants=[
                Participant(name="Dana Whitfield", address="dana.whitfield@customer.example", direction="inbound"),
                Participant(name=OPERATOR_NAME, address=OPERATOR_ADDRESS, direction="outbound"),
            ],
            original_message_reference="msg_6",
            latest_message_reference="msg_7",
            first_received_at="2026-07-14T14:00:00Z",
            last_message_at="2026-07-14T16:00:00Z",
            inbound_message_count=1,
            outbound_message_count=1,
            created_at="2026-07-14T14:00:00Z",
            updated_at="2026-07-14T16:01:00Z",
        ),
    }


def _opening_messages() -> Dict[str, Message]:
    return {
        "msg_1": Message(
            message_reference="msg_1",
            conversation_reference="cnv_1",
            direction="inbound",
            internet_message_id="<CAF1x9@mail.customer.example>",
            sender=MailAddress(name="Dana Whitfield", address="dana.whitfield@customer.example"),
            to=[MailAddress(name="Support", address="support@palmetto.example")],
            subject_as_received="RE: Replacement part 88-4410 failure",
            body_text="The replacement part 88-4410 failed again on start-up...",
            attachment_metadata=[AttachmentMetadata(filename="photo.jpg", content_type="image/jpeg", size_bytes=182341, sha256="9f2c...")],
            received_at="2026-07-20T13:52:00Z",
            recorded_at="2026-07-20T13:52:00Z",
        ),
        "msg_2": Message(
            message_reference="msg_2",
            conversation_reference="cnv_2",
            direction="inbound",
            internet_message_id="<20260716130500.1a@customer.example>",
            sender=MailAddress(name="Dana Whitfield", address="d.whitfield@customer.example"),
            to=[MailAddress(name="Support", address="support@palmetto.example")],
            subject_as_received="Replacement part 88-4410 failure",
            body_text="Our replacement part 88-4410 arrived damaged; please advise.",
            received_at="2026-07-16T13:05:00Z",
            recorded_at="2026-07-16T13:05:00Z",
        ),
        "msg_3": Message(
            message_reference="msg_3",
            conversation_reference="cnv_2",
            direction="outbound",
            internet_message_id="<20260716141800.4be@palmetto.example>",
            in_reply_to_message_id="<20260716130500.1a@customer.example>",
            references_message_ids=["<20260716130500.1a@customer.example>"],
            sender=MailAddress(name=OPERATOR_NAME, address=OPERATOR_ADDRESS),
            to=[MailAddress(name="Dana Whitfield", address="d.whitfield@customer.example", contact_reference="ctc_5517")],
            subject_as_received="Re: Replacement part 88-4410 failure",
            body_text="Dana, your replacement kit shipped on 16 July with tracking 1Z999.",
            sent_at="2026-07-16T18:18:00Z",
            recorded_at="2026-07-16T18:18:00Z",
            delivery_state="bounced",
            attempt_number=1,
        ),
        "msg_4": Message(
            message_reference="msg_4",
            conversation_reference="cnv_3",
            direction="inbound",
            internet_message_id="<20260717132000.2b@customer.example>",
            sender=MailAddress(name="Dana Whitfield", address="dana.whitfield@customer.example"),
            to=[MailAddress(name="Support", address="support@palmetto.example")],
            subject_as_received="Shipping delay on order SO-4471",
            body_text="Order SO-4471 has not arrived; can you check the carrier?",
            received_at="2026-07-17T13:20:00Z",
            recorded_at="2026-07-17T13:20:00Z",
        ),
        "msg_5": Message(
            message_reference="msg_5",
            conversation_reference="cnv_3",
            direction="outbound",
            internet_message_id="<20260717150000.5cf@palmetto.example>",
            in_reply_to_message_id="<20260717132000.2b@customer.example>",
            references_message_ids=["<20260717132000.2b@customer.example>"],
            sender=MailAddress(name=OPERATOR_NAME, address=OPERATOR_ADDRESS),
            to=[MailAddress(name="Dana Whitfield", address="dana.whitfield@customer.example", contact_reference="ctc_5517")],
            subject_as_received="Re: Shipping delay on order SO-4471",
            body_text="Dana, the carrier shows delivery scheduled for 18 July.",
            sent_at="2026-07-17T15:00:00Z",
            recorded_at="2026-07-17T15:00:00Z",
            delivery_state="delivered",
            attempt_number=1,
        ),
        "msg_6": Message(
            message_reference="msg_6",
            conversation_reference="cnv_4",
            direction="inbound",
            internet_message_id="<20260714140000.3c@customer.example>",
            sender=MailAddress(name="Dana Whitfield", address="dana.whitfield@customer.example"),
            to=[MailAddress(name="Support", address="support@palmetto.example")],
            subject_as_received="Invoice INV-88213 question",
            body_text="Could you confirm the PO number on invoice INV-88213?",
            received_at="2026-07-14T14:00:00Z",
            recorded_at="2026-07-14T14:00:00Z",
        ),
        "msg_7": Message(
            message_reference="msg_7",
            conversation_reference="cnv_4",
            direction="outbound",
            internet_message_id="<20260714160000.6d0@palmetto.example>",
            in_reply_to_message_id="<20260714140000.3c@customer.example>",
            references_message_ids=["<20260714140000.3c@customer.example>"],
            sender=MailAddress(name=OPERATOR_NAME, address=OPERATOR_ADDRESS),
            to=[MailAddress(name="Dana Whitfield", address="dana.whitfield@customer.example", contact_reference="ctc_5517")],
            subject_as_received="Re: Invoice INV-88213 question",
            body_text="Dana, invoice INV-88213 references PO 77120.",
            sent_at="2026-07-14T16:00:00Z",
            recorded_at="2026-07-14T16:00:00Z",
            delivery_state="delivered",
            attempt_number=1,
        ),
    }


def _opening_receipts() -> Dict[str, DeliveryReceipt]:
    return {
        "rcp_1": DeliveryReceipt(
            receipt_reference="rcp_1",
            message_reference="msg_3",
            conversation_reference="cnv_2",
            attempt_number=1,
            recipient_address="d.whitfield@customer.example",
            recipient_display_name="Dana Whitfield",
            recipient_contact_reference="ctc_5517",
            status="accepted",
            dsn_action="relayed",
            occurred_at="2026-07-16T18:18:00Z",
            recorded_at="2026-07-16T18:18:00Z",
        ),
        "rcp_2": DeliveryReceipt(
            receipt_reference="rcp_2",
            message_reference="msg_3",
            conversation_reference="cnv_2",
            attempt_number=1,
            recipient_address="d.whitfield@customer.example",
            recipient_display_name="Dana Whitfield",
            recipient_contact_reference="ctc_5517",
            status="bounced",
            dsn_action="failed",
            dsn_status_code="5.1.1",
            diagnostic_code="smtp; 550 5.1.1 <d.whitfield@customer.example> unknown recipient",
            remote_mta="mx.customer.example",
            occurred_at="2026-07-16T18:22:41Z",
            recorded_at="2026-07-16T18:22:41Z",
        ),
        "rcp_3": DeliveryReceipt(
            receipt_reference="rcp_3",
            message_reference="msg_5",
            conversation_reference="cnv_3",
            attempt_number=1,
            recipient_address="dana.whitfield@customer.example",
            recipient_display_name="Dana Whitfield",
            recipient_contact_reference="ctc_5517",
            status="delivered",
            dsn_action="delivered",
            dsn_status_code="2.0.0",
            occurred_at="2026-07-17T15:02:00Z",
            recorded_at="2026-07-17T15:02:00Z",
        ),
        "rcp_4": DeliveryReceipt(
            receipt_reference="rcp_4",
            message_reference="msg_7",
            conversation_reference="cnv_4",
            attempt_number=1,
            recipient_address="dana.whitfield@customer.example",
            recipient_display_name="Dana Whitfield",
            recipient_contact_reference="ctc_5517",
            status="delivered",
            dsn_action="delivered",
            dsn_status_code="2.0.0",
            occurred_at="2026-07-14T16:01:00Z",
            recorded_at="2026-07-14T16:01:00Z",
        ),
    }


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    conversations: Dict[str, Conversation] = Field(default_factory=_opening_conversations)
    messages: Dict[str, Message] = Field(default_factory=_opening_messages)
    drafts: Dict[str, ReplyDraft] = Field(default_factory=dict)
    receipts: Dict[str, DeliveryReceipt] = Field(default_factory=_opening_receipts)
    events: Dict[str, ConversationEvent] = Field(default_factory=dict)
    conversation_seq: int = 4
    message_seq: int = 7
    draft_seq: int = 0
    receipt_seq: int = 4
    event_seq: int = 0


AUTHORING_POLICY = {
    "seed": ["/conversations", "/messages", "/drafts", "/receipts", "/events"],
    "advance": ["/conversations", "/messages", "/drafts", "/receipts", "/events"],
    "protected": [
        "/conversations/*/conversation_reference",
        "/messages/*/message_reference",
        "/drafts/*/draft_reference",
        "/receipts/*/receipt_reference",
        "/events/*/event_reference",
    ],
    "collections": {
        "/conversations": {"key": "conversation_reference", "counter": "/conversation_seq", "counter_prefix": "cnv_"},
        "/messages": {"key": "message_reference", "counter": "/message_seq", "counter_prefix": "msg_"},
        "/drafts": {"key": "draft_reference", "counter": "/draft_seq", "counter_prefix": "drf_"},
        "/receipts": {"key": "receipt_reference", "counter": "/receipt_seq", "counter_prefix": "rcp_"},
        "/events": {"key": "event_reference", "counter": "/event_seq", "counter_prefix": "evt_"},
    },
}


def _compute_delivery_state(messages: dict, receipts: dict, message_reference: str) -> Optional[str]:
    active = [r for r in receipts.values() if r.get("message_reference") == message_reference and r.get("record_state") == "active"]
    if not active:
        return None
    statuses = {r.get("status") for r in active}
    for candidate in ["failed", "bounced", "complaint", "deferred", "delivered"]:
        if candidate in statuses:
            return candidate
    return "accepted"


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    conversations = after.get("conversations", {}) or {}
    messages = after.get("messages", {}) or {}
    drafts = after.get("drafts", {}) or {}
    receipts = after.get("receipts", {}) or {}
    events = after.get("events", {}) or {}

    for ref, msg in messages.items():
        cref = msg.get("conversation_reference")
        if cref not in conversations:
            raise ValueError(f"message {ref} references missing conversation {cref}")
    for ref, draft in drafts.items():
        cref = draft.get("conversation_reference")
        if cref not in conversations:
            raise ValueError(f"draft {ref} references missing conversation {cref}")
    for ref, receipt in receipts.items():
        mref = receipt.get("message_reference")
        msg = messages.get(mref)
        if msg is None:
            raise ValueError(f"receipt {ref} references missing message {mref}")
        if receipt.get("conversation_reference") != msg.get("conversation_reference"):
            raise ValueError(f"receipt {ref} conversation_reference must equal message {mref} conversation_reference")
        allowed = [a.get("address", "").lower() for a in (msg.get("to") or []) + (msg.get("cc") or [])]
        if receipt.get("recipient_address", "").lower() not in allowed:
            raise ValueError(f"receipt {ref} recipient_address {receipt.get('recipient_address')} is not a To or Cc address of message {mref}")
        if receipt.get("attempt_number") != msg.get("attempt_number"):
            raise ValueError(f"receipt {ref} attempt_number must equal message {mref} attempt_number")
    for ref, event in events.items():
        if event.get("conversation_reference") not in conversations:
            raise ValueError(f"event {ref} references missing conversation {event.get('conversation_reference')}")
        if ref in (before.get("events") or {}) and before["events"][ref] != event:
            raise ValueError(f"event {ref} is append-only and cannot be changed")

    seen_ids: Dict[str, str] = {}
    for ref, msg in messages.items():
        if msg.get("status") == "void":
            continue
        imid = msg.get("internet_message_id")
        if imid:
            if imid in seen_ids:
                raise ValueError(f"internet_message_id {imid} is duplicated on {seen_ids[imid]} and {ref}")
            seen_ids[imid] = ref

    for cref, conv in conversations.items():
        active = [m for m in messages.values() if m.get("conversation_reference") == cref and m.get("status") in ("active", "corrected")]
        inbound = [m for m in active if m.get("direction") == "inbound"]
        outbound = [m for m in active if m.get("direction") == "outbound"]
        if conv.get("inbound_message_count") != len(inbound):
            raise ValueError(f"conversation {cref} inbound_message_count must be {len(inbound)}")
        if conv.get("outbound_message_count") != len(outbound):
            raise ValueError(f"conversation {cref} outbound_message_count must be {len(outbound)}")
        original = min(inbound, key=_msg_sort_key) if inbound else None
        expected_original = original.get("message_reference") if original else None
        if conv.get("original_message_reference") != expected_original:
            raise ValueError(f"conversation {cref} original_message_reference must be {expected_original}")
        latest = max(active, key=_msg_sort_key) if active else None
        expected_latest = latest.get("message_reference") if latest else None
        if conv.get("latest_message_reference") != expected_latest:
            raise ValueError(f"conversation {cref} latest_message_reference must be {expected_latest}")
        if conv.get("first_received_at") != (original.get("received_at") if original else None):
            raise ValueError(f"conversation {cref} first_received_at does not match its earliest inbound message")
        expected_last = _msg_event_instant(latest) if latest else None
        if conv.get("last_message_at") != expected_last:
            raise ValueError(f"conversation {cref} last_message_at must be {expected_last}")
    for ref, msg in messages.items():
        if msg.get("direction") == "outbound":
            expected = _compute_delivery_state(messages, receipts, ref)
            if msg.get("delivery_state") != expected:
                raise ValueError(f"message {ref} delivery_state must be {expected} from active receipts")


class MailRoom:
    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------- shared helpers ----------
    def _now(self) -> str:
        return self.config.current_time

    def _err(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"error": error}

    def _valid_email(self, address: str) -> bool:
        if not isinstance(address, str):
            return False
        text = address.strip()
        return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", text))

    def _next_id(self, kind: str) -> str:
        if kind == "conversation":
            self.config.conversation_seq += 1
            n = self.config.conversation_seq
            while f"cnv_{n}" in self.config.conversations:
                n += 1
            self.config.conversation_seq = n
            return f"cnv_{n}"
        if kind == "message":
            self.config.message_seq += 1
            n = self.config.message_seq
            while f"msg_{n}" in self.config.messages:
                n += 1
            self.config.message_seq = n
            return f"msg_{n}"
        if kind == "draft":
            self.config.draft_seq += 1
            n = self.config.draft_seq
            while f"drf_{n}" in self.config.drafts:
                n += 1
            self.config.draft_seq = n
            return f"drf_{n}"
        if kind == "receipt":
            self.config.receipt_seq += 1
            n = self.config.receipt_seq
            while f"rcp_{n}" in self.config.receipts:
                n += 1
            self.config.receipt_seq = n
            return f"rcp_{n}"
        self.config.event_seq += 1
        n = self.config.event_seq
        while f"evt_{n}" in self.config.events:
            n += 1
        self.config.event_seq = n
        return f"evt_{n}"

    def _event(
        self,
        conversation_reference: str,
        event_type: str,
        detail: Dict[str, Optional[Union[str, int, bool]]],
        message_reference: Optional[str] = None,
        receipt_reference: Optional[str] = None,
        draft_reference: Optional[str] = None,
    ) -> ConversationEvent:
        ref = self._next_id("event")
        event = ConversationEvent(
            event_reference=ref,
            conversation_reference=conversation_reference,
            message_reference=message_reference,
            receipt_reference=receipt_reference,
            draft_reference=draft_reference,
            event_type=event_type,
            occurred_at=self._now(),
            actor=OPERATOR_ADDRESS,
            detail=detail,
        )
        self.config.events[ref] = event
        return event

    def _active_messages(self, conversation_reference: str) -> List[Message]:
        return [
            m
            for m in self.config.messages.values()
            if m.conversation_reference == conversation_reference and m.status in ("active", "corrected")
        ]

    def _sorted_active_messages(self, conversation_reference: str) -> List[Message]:
        return sorted(self._active_messages(conversation_reference), key=_msg_sort_key)

    def _latest_active_message(self, conversation_reference: str) -> Optional[Message]:
        msgs = self._sorted_active_messages(conversation_reference)
        return msgs[-1] if msgs else None

    def _latest_active_inbound(self, conversation_reference: str) -> Optional[Message]:
        inbound = [m for m in self._sorted_active_messages(conversation_reference) if m.direction == "inbound"]
        return inbound[-1] if inbound else None

    def _unanswered(self, conv: Conversation) -> bool:
        latest = self._latest_active_message(conv.conversation_reference)
        return bool(latest and latest.direction == "inbound")

    def _latest_outbound_delivery_state(self, conv: Conversation) -> Optional[str]:
        outbound = [m for m in self._sorted_active_messages(conv.conversation_reference) if m.direction == "outbound"]
        return outbound[-1].delivery_state if outbound else None

    def _recompute_conversation(self, conversation_reference: str) -> Conversation:
        conv = self.config.conversations[conversation_reference]
        active = self._sorted_active_messages(conversation_reference)
        inbound = [m for m in active if m.direction == "inbound"]
        outbound = [m for m in active if m.direction == "outbound"]
        original = inbound[0] if inbound else None
        latest = active[-1] if active else None
        conv.original_message_reference = original.message_reference if original else None
        conv.first_received_at = original.received_at if original else None
        conv.latest_message_reference = latest.message_reference if latest else None
        conv.last_message_at = _msg_event_instant(latest) if latest else None
        conv.inbound_message_count = len(inbound)
        conv.outbound_message_count = len(outbound)

        participants: List[Participant] = []
        seen = set()
        for msg in active:
            entries = [(msg.sender, msg.direction)]
            recipient_direction = "outbound" if msg.direction == "inbound" else "inbound"
            for addr in msg.to + msg.cc + msg.bcc:
                entries.append((addr, recipient_direction))
            for addr, direction in entries:
                key = (addr.address.lower(), direction)
                if key in seen:
                    continue
                seen.add(key)
                participants.append(Participant(name=addr.name, address=addr.address, direction=direction))
        conv.participants = participants
        return conv

    def _conversation_summary(self, conv: Conversation) -> dict:
        return {
            "conversation_reference": conv.conversation_reference,
            "subject_normalised": conv.subject_normalised,
            "channel": conv.channel,
            "status": conv.status,
            "tags": list(conv.tags),
            "participants": [p.model_dump() for p in conv.participants],
            "organization_reference": conv.organization_reference,
            "account_reference": conv.account_reference,
            "contact_reference": conv.contact_reference,
            "case_reference": conv.case_reference,
            "original_message_reference": conv.original_message_reference,
            "latest_message_reference": conv.latest_message_reference,
            "first_received_at": conv.first_received_at,
            "last_message_at": conv.last_message_at,
            "inbound_message_count": conv.inbound_message_count,
            "outbound_message_count": conv.outbound_message_count,
            "unanswered_inbound": self._unanswered(conv),
            "latest_outbound_delivery_state": self._latest_outbound_delivery_state(conv),
        }

    def _conversation_full(self, conv: Conversation) -> dict:
        data = self._conversation_summary(conv)
        data["created_at"] = conv.created_at
        data["updated_at"] = conv.updated_at
        return data

    def _address_dict(self, addr: MailAddress) -> dict:
        return {"name": addr.name, "address": addr.address, "contact_reference": addr.contact_reference}

    def _message_dict(self, msg: Message, include_receipts: bool = False) -> dict:
        data = {
            "message_reference": msg.message_reference,
            "conversation_reference": msg.conversation_reference,
            "direction": msg.direction,
            "status": msg.status,
            "internet_message_id": msg.internet_message_id,
            "in_reply_to_message_id": msg.in_reply_to_message_id,
            "references_message_ids": list(msg.references_message_ids),
            "from": {"name": msg.sender.name, "address": msg.sender.address},
            "to": [self._address_dict(a) for a in msg.to],
            "cc": [self._address_dict(a) for a in msg.cc],
            "bcc": [self._address_dict(a) for a in msg.bcc],
            "reply_to": [{"name": a.name, "address": a.address} for a in msg.reply_to] if msg.reply_to is not None else None,
            "subject_as_received": msg.subject_as_received,
            "body_text": msg.body_text,
            "body_html": msg.body_html,
            "attachment_metadata": [a.model_dump() for a in msg.attachment_metadata],
            "received_at": msg.received_at,
            "sent_at": msg.sent_at,
            "recorded_at": msg.recorded_at,
            "delivery_state": msg.delivery_state,
            "attempt_number": msg.attempt_number,
            "resend_of_message_reference": msg.resend_of_message_reference,
            "prior_values": [p.model_dump() for p in msg.prior_values],
        }
        if include_receipts:
            rows = [r for r in self.config.receipts.values() if r.message_reference == msg.message_reference]
            rows.sort(key=lambda r: (_parse_instant(r.recorded_at), r.receipt_reference), reverse=True)
            data["receipts"] = [r.model_dump() for r in rows]
        return data

    def _draft_dict(self, draft: ReplyDraft) -> dict:
        return {
            "draft_reference": draft.draft_reference,
            "conversation_reference": draft.conversation_reference,
            "in_reply_to_message_reference": draft.in_reply_to_message_reference,
            "recipients": [
                {"address": a.address, "display_name": a.name, "contact_reference": a.contact_reference}
                for a in draft.recipients
            ],
            "cc": [
                {"address": a.address, "display_name": a.name, "contact_reference": a.contact_reference}
                for a in draft.cc
            ],
            "subject": draft.subject,
            "body_text": draft.body_text,
            "status": draft.status,
            "sent_message_reference": draft.sent_message_reference,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
        }

    def _parse_addresses(self, raw, field_name: str, name_key: str = "name"):
        if raw is None:
            return [], None
        if not isinstance(raw, list):
            return None, self._err("invalid_argument", f"{field_name} must be an array of recipient objects", field_name)
        result: List[MailAddress] = []
        for index, item in enumerate(raw):
            if not isinstance(item, dict):
                return None, self._err("invalid_argument", f"{field_name}[{index}] must be an object", field_name)
            address = item.get("address")
            if not isinstance(address, str) or not address.strip():
                return None, self._err("invalid_argument", f"{field_name}[{index}].address must be a non-empty string", field_name)
            if not self._valid_email(address):
                return None, self._err("invalid_argument", f"{field_name}[{index}].address is not a well-formed email address", field_name)
            name = item.get(name_key)
            if name is None and name_key != "name":
                name = item.get("name")
            if name is not None and not isinstance(name, str):
                return None, self._err("invalid_argument", f"{field_name}[{index}].{name_key} must be a string or null", field_name)
            contact = item.get("contact_reference")
            if contact is not None and not isinstance(contact, str):
                return None, self._err("invalid_argument", f"{field_name}[{index}].contact_reference must be a string or null", field_name)
            result.append(MailAddress(name=name, address=address.strip(), contact_reference=contact))
        return result, None

    def _find_message_by_imid(self, imid: str, exclude_reference: Optional[str] = None) -> Optional[Message]:
        candidates = [
            m
            for m in self.config.messages.values()
            if m.internet_message_id == imid and m.status in ("active", "corrected") and m.message_reference != exclude_reference
        ]
        candidates.sort(key=_msg_sort_key)
        return candidates[0] if candidates else None

    def _validate_dsn(self, status: str, dsn_action: str, dsn_status_code: Optional[str]):
        if status not in DELIVERY_STATUSES:
            return self._err("invalid_argument", f"status must be one of {', '.join(DELIVERY_STATUSES)}", "status")
        expected = DSN_ACTION_BY_STATUS[status]
        if dsn_action != expected:
            return self._err("invalid_dsn_mapping", f"dsn_action {dsn_action} does not match status {status}; expected {expected}", "dsn_action")
        if dsn_status_code is not None:
            if dsn_status_code not in DSN_STATUS_CODES:
                return self._err("invalid_argument", f"dsn_status_code must be one of {', '.join(DSN_STATUS_CODES)}", "dsn_status_code")
            leading = dsn_status_code[0]
            allowed = {
                "2": {"accepted", "delivered"},
                "4": {"deferred"},
                "5": {"bounced", "failed"},
            }.get(leading, set())
            if status not in allowed:
                return self._err("invalid_dsn_mapping", f"dsn_status_code {dsn_status_code} does not match status {status}", "dsn_status_code")
        return None

    def _delivery_state_for(self, message_reference: str) -> Optional[str]:
        active = [
            r
            for r in self.config.receipts.values()
            if r.message_reference == message_reference and r.record_state == "active"
        ]
        if not active:
            return None
        statuses = {r.status for r in active}
        for candidate in ["failed", "bounced", "complaint", "deferred", "delivered"]:
            if candidate in statuses:
                return candidate
        return "accepted"

    def _recipient_for(self, msg: Message, address: str) -> Optional[MailAddress]:
        target = address.lower()
        for addr in msg.to + msg.cc:
            if addr.address.lower() == target:
                return addr
        return None

    # ---------- reference data ----------
    @tool
    def get_reference_data(self) -> dict:
        """Returns the local catalogues, signed-in operator, clock and support-hours context.

        Returns:
            A reference object with operator, time_zone, utc_offset, support_hours, current_time,
            channels, directions, conversation_statuses, tags, delivery_statuses and dsn_status_codes.
        """
        return {
            "operator": {"address": OPERATOR_ADDRESS, "display_name": OPERATOR_NAME},
            "time_zone": "America/New_York",
            "utc_offset": "-04:00",
            "support_hours": "08:00-18:00 Monday-Friday",
            "current_time": self.config.current_time,
            "channels": ["email"],
            "directions": ["inbound", "outbound"],
            "conversation_statuses": ["open", "awaiting_customer", "closed"],
            "tags": list(SEEDED_TAGS),
            "delivery_statuses": [
                {"status": status, "dsn_action": DSN_ACTION_BY_STATUS[status]}
                for status in DELIVERY_STATUSES
            ],
            "dsn_status_codes": list(DSN_STATUS_CODES),
        }

    # ---------- discovery reads ----------
    @tool
    def search_conversations(
        self,
        address: Optional[str] = None,
        subject_words: Optional[str] = None,
        contact_reference: Optional[str] = None,
        account_reference: Optional[str] = None,
        organization_reference: Optional[str] = None,
        case_reference: Optional[str] = None,
        tag: Optional[str] = None,
        status: Optional[Literal["open", "awaiting_customer", "closed"]] = None,
        has_unanswered_inbound: Optional[bool] = None,
        received_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        received_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        limit: int = 25,
        offset: int = 0,
    ) -> dict:
        """Searches past and current customer conversations by address, subject, references, tag, status or date.

        Args:
            address: Email address fragment matched case-insensitively against from/to/cc/bcc of stored messages.
            subject_words: Space-separated words that must all appear in the normalised subject.
            contact_reference: CustomerDirectory contact reference recorded on the conversation.
            account_reference: CustomerDirectory account reference recorded on the conversation.
            organization_reference: CustomerDirectory organization reference recorded on the conversation.
            case_reference: Opaque cross-reference recorded on the conversation, such as a ticket number.
            tag: One stored tag matched exactly.
            status: open, awaiting_customer or closed.
            has_unanswered_inbound: true returns threads whose latest active message is inbound; false returns the rest.
            received_from: Inclusive lower bound on message event timestamps (UTC ISO-8601).
            received_to: Inclusive upper bound on message event timestamps (UTC ISO-8601).
            limit: Page size 1-100; defaults to 25.
            offset: Conversations to skip; defaults to 0.

        Returns:
            total, limit, offset and the page of conversation summaries with tags, participants, recorded external
            references and latest_outbound_delivery_state; use conversation_reference for get_conversation.
        """
        if isinstance(limit, bool) or not isinstance(limit, int):
            return self._err("invalid_argument", "limit must be an integer between 1 and 100", "limit")
        if limit < 1 or limit > 100:
            return self._err("invalid_argument", "limit must be between 1 and 100", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int):
            return self._err("invalid_argument", "offset must be an integer of 0 or more", "offset")
        if offset < 0:
            return self._err("invalid_argument", "offset must be 0 or more", "offset")
        if has_unanswered_inbound is not None and not isinstance(has_unanswered_inbound, bool):
            return self._err("invalid_argument", "has_unanswered_inbound must be a boolean", "has_unanswered_inbound")
        if status is not None and status not in ("open", "awaiting_customer", "closed"):
            return self._err("invalid_argument", "status must be open, awaiting_customer or closed", "status")
        bounds = {}
        for name, value in (("received_from", received_from), ("received_to", received_to)):
            if value is None:
                continue
            if not isinstance(value, str):
                return self._err("invalid_argument", f"{name} must be an ISO-8601 date-time string", name)
            try:
                bounds[name] = _parse_instant(value)
            except ValueError:
                return self._err("invalid_argument", f"{name} must be a valid ISO-8601 date-time", name)
        if "received_from" in bounds and "received_to" in bounds and bounds["received_from"] > bounds["received_to"]:
            return self._err("invalid_argument", "received_from must not be later than received_to", "received_from")
        for name, value in (
            ("address", address),
            ("subject_words", subject_words),
            ("contact_reference", contact_reference),
            ("account_reference", account_reference),
            ("organization_reference", organization_reference),
            ("case_reference", case_reference),
            ("tag", tag),
        ):
            if value is not None and not isinstance(value, str):
                return self._err("invalid_argument", f"{name} must be a string", name)

        matches = []
        for conv in self.config.conversations.values():
            active = self._active_messages(conv.conversation_reference)
            if address is not None:
                needle = address.strip().lower()
                found = False
                for msg in active:
                    addresses = [msg.sender.address] + [a.address for a in msg.to + msg.cc + msg.bcc]
                    if any(needle in a.lower() for a in addresses):
                        found = True
                        break
                if not found:
                    continue
            if subject_words is not None:
                haystack = conv.subject_normalised.lower()
                words = [w for w in subject_words.split() if w]
                if not all(w.lower() in haystack for w in words):
                    continue
            if contact_reference is not None and conv.contact_reference != contact_reference:
                continue
            if account_reference is not None and conv.account_reference != account_reference:
                continue
            if organization_reference is not None and conv.organization_reference != organization_reference:
                continue
            if case_reference is not None and conv.case_reference != case_reference:
                continue
            if tag is not None and tag not in conv.tags:
                continue
            if status is not None and conv.status != status:
                continue
            if has_unanswered_inbound is not None and self._unanswered(conv) != has_unanswered_inbound:
                continue
            if bounds:
                instants = [_parse_instant(_msg_event_instant(m)) for m in active]
                if not instants:
                    continue
                if "received_from" in bounds and max(instants) < bounds["received_from"]:
                    continue
                if "received_to" in bounds and min(instants) > bounds["received_to"]:
                    continue
                if not any(
                    (("received_from" not in bounds or i >= bounds["received_from"])
                     and ("received_to" not in bounds or i <= bounds["received_to"]))
                    for i in instants
                ):
                    continue
            matches.append(conv)

        matches.sort(key=lambda c: (_parse_instant(c.last_message_at) if c.last_message_at else _parse_instant("1970-01-01T00:00:00Z"), c.conversation_reference), reverse=True)
        page = matches[offset : offset + limit]
        return {
            "total": len(matches),
            "limit": limit,
            "offset": offset,
            "conversations": [self._conversation_summary(c) for c in page],
        }

    @tool
    def get_conversation(
        self,
        conversation_reference: str,
        include_events: bool = True,
    ) -> dict:
        """Returns one full customer thread with its messages, receipts, drafts and audit trail.

        Args:
            conversation_reference: MailRoom conversation identifier (cnv_ prefix) from search_conversations.
            include_events: When false the audit trail is returned as an empty array; defaults to true.

        Returns:
            conversation (all fields plus unanswered_inbound computed now), messages in event order with their
            receipts, the conversation's drafts, and events newest first; reading never changes state.
        """
        if not isinstance(conversation_reference, str) or not conversation_reference.strip():
            return self._err("invalid_argument", "conversation_reference must be a non-empty string", "conversation_reference")
        conv = self.config.conversations.get(conversation_reference)
        if conv is None:
            return self._err("not_found", f"No conversation with conversation_reference {conversation_reference}", "conversation_reference")
        if not isinstance(include_events, bool):
            return self._err("invalid_argument", "include_events must be a boolean", "include_events")
        messages = self._sorted_active_messages(conversation_reference)
        voided = sorted(
            [
                m
                for m in self.config.messages.values()
                if m.conversation_reference == conversation_reference and m.status == "void"
            ],
            key=_msg_sort_key,
        )
        rows = sorted(messages + voided, key=_msg_sort_key)
        drafts = sorted(
            [d for d in self.config.drafts.values() if d.conversation_reference == conversation_reference],
            key=lambda d: (d.created_at, d.draft_reference),
        )
        events = [
            e for e in self.config.events.values() if e.conversation_reference == conversation_reference
        ]
        events.sort(key=lambda e: (_parse_instant(e.occurred_at), e.event_reference), reverse=True)
        return {
            "conversation": self._conversation_full(conv),
            "messages": [self._message_dict(m, include_receipts=True) for m in rows],
            "drafts": [self._draft_dict(d) for d in drafts],
            "events": [e.model_dump() for e in events] if include_events else [],
        }

    @tool
    def get_message(self, message_reference: str) -> dict:
        """Returns one stored message with its RFC 5322 headers, bodies, metadata, conversation and receipts.

        Args:
            message_reference: MailRoom message identifier (msg_ prefix) from a conversation read or write response.

        Returns:
            The message object including conversation_reference, status, addresses, bodies, timestamps,
            delivery_state and its receipts; corrected and void messages stay readable.
        """
        if not isinstance(message_reference, str) or not message_reference.strip():
            return self._err("invalid_argument", "message_reference must be a non-empty string", "message_reference")
        msg = self.config.messages.get(message_reference)
        if msg is None:
            return self._err("not_found", f"No message with message_reference {message_reference}", "message_reference")
        return {"message": self._message_dict(msg, include_receipts=True)}

    @tool
    def get_delivery_receipt(
        self,
        message_reference: Optional[str] = None,
        receipt_reference: Optional[str] = None,
    ) -> dict:
        """Returns delivery evidence for an outbound reply, by message or by single receipt reference.

        Args:
            message_reference: Outbound message identifier (msg_ prefix) whose receipts are wanted.
            receipt_reference: Single receipt identifier (rcp_ prefix) to read on its own.

        Returns:
            Supply exactly one argument. With message_reference: conversation_reference, message_reference,
            attempt_number, delivery_state, delivered_to_contacts and every receipt newest first. With
            receipt_reference: that one receipt including record_state and superseded_by_receipt_reference.
        """
        if (message_reference is None) == (receipt_reference is None):
            return self._err("invalid_argument", "supply exactly one of message_reference or receipt_reference", "receipt_reference")
        if receipt_reference is not None:
            if not isinstance(receipt_reference, str) or not receipt_reference.strip():
                return self._err("invalid_argument", "receipt_reference must be a non-empty string", "receipt_reference")
            receipt = self.config.receipts.get(receipt_reference)
            if receipt is None:
                return self._err("not_found", f"No receipt with receipt_reference {receipt_reference}", "receipt_reference")
            return {"receipt": receipt.model_dump()}
        if not isinstance(message_reference, str) or not message_reference.strip():
            return self._err("invalid_argument", "message_reference must be a non-empty string", "message_reference")
        msg = self.config.messages.get(message_reference)
        if msg is None:
            return self._err("not_found", f"No message with message_reference {message_reference}", "message_reference")
        if msg.direction != "outbound":
            return self._err("no_receipts", f"message {message_reference} is inbound and carries no delivery receipts", "message_reference")
        rows = [r for r in self.config.receipts.values() if r.message_reference == message_reference]
        rows.sort(key=lambda r: (_parse_instant(r.recorded_at), r.receipt_reference), reverse=True)
        delivered_contacts = []
        for receipt in sorted(rows, key=lambda r: (_parse_instant(r.recorded_at), r.receipt_reference)):
            if receipt.record_state == "active" and receipt.status == "delivered":
                entry = {
                    "receipt_reference": receipt.receipt_reference,
                    "recipient_address": receipt.recipient_address,
                    "recipient_contact_reference": receipt.recipient_contact_reference,
                    "recipient_display_name": receipt.recipient_display_name,
                    "occurred_at": receipt.occurred_at,
                }
                if entry not in delivered_contacts:
                    delivered_contacts.append(entry)
        return {
            "conversation_reference": msg.conversation_reference,
            "message_reference": msg.message_reference,
            "attempt_number": msg.attempt_number,
            "delivery_state": msg.delivery_state,
            "delivered_to_contacts": delivered_contacts,
            "receipts": [r.model_dump() for r in rows],
        }

    # ---------- inbound recording ----------
    def _validate_tag(self, tag):
        if not isinstance(tag, str):
            return None, self._err("invalid_argument", "tag must be a string", "tag")
        normalised = _normalise_tag(tag)
        if not normalised or len(normalised) > 40:
            return None, self._err("invalid_argument", "tag must be a non-empty lower-case hyphenated label of at most 40 characters", "tag")
        return normalised, None

    @tool
    def record_inbound_message(
        self,
        from_address: str,
        to: List[Dict[str, Optional[str]]],
        subject: str,
        body_text: str,
        from_name: Optional[str] = None,
        cc: Optional[List[Dict[str, Optional[str]]]] = None,
        bcc: Optional[List[Dict[str, Optional[str]]]] = None,
        reply_to: Optional[List[Dict[str, Optional[str]]]] = None,
        body_html: Optional[str] = None,
        attachment_metadata: Optional[List[Dict[str, Union[str, int]]]] = None,
        internet_message_id: Optional[str] = None,
        in_reply_to_message_id: Optional[str] = None,
        references_message_ids: Optional[List[str]] = None,
        received_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        conversation_reference: Optional[str] = None,
        tags: Optional[List[str]] = None,
        organization_reference: Optional[str] = None,
        account_reference: Optional[str] = None,
        contact_reference: Optional[str] = None,
        case_reference: Optional[str] = None,
    ) -> dict:
        """Records a received customer email, opening a conversation or appending to the thread named by headers.

        Args:
            from_address: Sender address exactly as received; message evidence only, never a customer identifier.
            to: To recipients as objects {address (required), name, contact_reference}; at least one entry.
            subject: Subject exactly as received, prefixes retained; may be empty.
            body_text: Plain-text body preserved exactly as received; must be non-empty.
            from_name: Sender display name as received; omit when the header carried none.
            cc: Cc recipients as objects {address, name, contact_reference}; defaults to an empty array.
            bcc: Bcc recipients as objects {address, name, contact_reference}; defaults to an empty array.
            reply_to: Reply-To addresses as objects {address, name}; defaults to null.
            body_html: HTML body when the message had one; defaults to null.
            attachment_metadata: Metadata only, objects {filename, content_type, size_bytes, sha256}.
            internet_message_id: RFC 5322 Message-ID, angle-bracketed and unique among stored messages.
            in_reply_to_message_id: RFC 5322 In-Reply-To value used for threading.
            references_message_ids: RFC 5322 References values as angle-bracketed ids, also used for threading.
            received_at: Arrival instant (UTC ISO-8601) not later than the current clock; defaults to the clock.
            conversation_reference: Existing conversation to append to when the headers cannot thread the message.
            tags: Catalogue tags to apply on receipt.
            organization_reference: CustomerDirectory organization reference to record on the conversation.
            account_reference: CustomerDirectory account reference to record on the conversation.
            contact_reference: CustomerDirectory contact reference for the customer who wrote in.
            case_reference: Opaque cross-reference such as a ticket number; never interpreted.

        Returns:
            The recorded message, the conversation summary with its original_message_reference, and the threading
            result (appended or new_conversation) with matched_by and previous_status.
        """
        if not isinstance(from_address, str) or not self._valid_email(from_address):
            return self._err("invalid_argument", "from_address must be a well-formed email address", "from_address")
        if from_name is not None and not isinstance(from_name, str):
            return self._err("invalid_argument", "from_name must be a string or null", "from_name")
        if not isinstance(subject, str):
            return self._err("invalid_argument", "subject must be a string", "subject")
        if not isinstance(body_text, str) or not body_text.strip():
            return self._err("invalid_argument", "body_text must not be empty", "body_text")
        if body_html is not None and not isinstance(body_html, str):
            return self._err("invalid_argument", "body_html must be a string or null", "body_html")
        to_list, err = self._parse_addresses(to, "to")
        if err:
            return err
        if not to_list:
            return self._err("invalid_argument", "to must contain at least one recipient", "to")
        cc_list, err = self._parse_addresses(cc, "cc")
        if err:
            return err
        bcc_list, err = self._parse_addresses(bcc, "bcc")
        if err:
            return err
        reply_to_list, err = self._parse_addresses(reply_to, "reply_to")
        if err:
            return err
        attachments: List[AttachmentMetadata] = []
        if attachment_metadata is not None:
            if not isinstance(attachment_metadata, list):
                return self._err("invalid_argument", "attachment_metadata must be an array of objects", "attachment_metadata")
            for index, item in enumerate(attachment_metadata):
                if not isinstance(item, dict):
                    return self._err("invalid_argument", f"attachment_metadata[{index}] must be an object", "attachment_metadata")
                filename = item.get("filename")
                content_type = item.get("content_type")
                size_bytes = item.get("size_bytes")
                sha256 = item.get("sha256")
                if not isinstance(filename, str) or not filename.strip():
                    return self._err("invalid_argument", f"attachment_metadata[{index}].filename must be a non-empty string", "attachment_metadata")
                if not isinstance(content_type, str) or not content_type.strip():
                    return self._err("invalid_argument", f"attachment_metadata[{index}].content_type must be a non-empty string", "attachment_metadata")
                if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or size_bytes < 0:
                    return self._err("invalid_argument", f"attachment_metadata[{index}].size_bytes must be a non-negative integer", "attachment_metadata")
                if not isinstance(sha256, str) or not sha256.strip():
                    return self._err("invalid_argument", f"attachment_metadata[{index}].sha256 must be a non-empty string", "attachment_metadata")
                attachments.append(
                    AttachmentMetadata(filename=filename, content_type=content_type, size_bytes=size_bytes, sha256=sha256)
                )
        if internet_message_id is not None:
            if not isinstance(internet_message_id, str) or not internet_message_id.strip():
                return self._err("invalid_argument", "internet_message_id must be a non-empty string or omitted", "internet_message_id")
            internet_message_id = internet_message_id.strip()
            if not (internet_message_id.startswith("<") and internet_message_id.endswith(">")):
                return self._err("invalid_argument", "internet_message_id must be angle-bracketed, for example <id@host>", "internet_message_id")
            existing = self._find_message_by_imid(internet_message_id)
            if existing is not None:
                return self._err(
                    "duplicate_message_id",
                    f"internet_message_id {internet_message_id} is already stored on {existing.message_reference}",
                    "internet_message_id",
                )
        for name, value in (("in_reply_to_message_id", in_reply_to_message_id), ("conversation_reference", conversation_reference)):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return self._err("invalid_argument", f"{name} must be a non-empty string or omitted", name)
        refs: List[str] = []
        if references_message_ids is not None:
            if not isinstance(references_message_ids, list):
                return self._err("invalid_argument", "references_message_ids must be an array of strings", "references_message_ids")
            for item in references_message_ids:
                if not isinstance(item, str) or not item.strip():
                    return self._err("invalid_argument", "references_message_ids entries must be non-empty strings", "references_message_ids")
                refs.append(item.strip())
        for name, value in (
            ("organization_reference", organization_reference),
            ("account_reference", account_reference),
            ("contact_reference", contact_reference),
            ("case_reference", case_reference),
        ):
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return self._err("invalid_argument", f"{name} must be a non-empty string or omitted", name)
        tag_list: List[str] = []
        if tags is not None:
            if not isinstance(tags, list):
                return self._err("invalid_argument", "tags must be an array of strings", "tags")
            for item in tags:
                normalised, err = self._validate_tag(item)
                if err:
                    return err
                if normalised not in tag_list:
                    tag_list.append(normalised)
        now = self._now()
        if received_at is not None:
            if not isinstance(received_at, str):
                return self._err("invalid_argument", "received_at must be an ISO-8601 date-time string", "received_at")
            try:
                parsed_received = _parse_instant(received_at)
            except ValueError:
                return self._err("invalid_argument", "received_at must be a valid ISO-8601 date-time", "received_at")
            if parsed_received > _parse_instant(now):
                return self._err("invalid_argument", "received_at must not be later than the current clock", "received_at")
            received_at_value = _normalise_instant(received_at)
        else:
            received_at_value = now

        # threading
        anchor: Optional[Message] = None
        matched_by = None
        if conversation_reference is not None:
            if conversation_reference not in self.config.conversations:
                return self._err("not_found", f"No conversation with conversation_reference {conversation_reference}", "conversation_reference")
            matched_by = "operator"
        else:
            for candidate in ([in_reply_to_message_id] if in_reply_to_message_id else []) + refs:
                found = self._find_message_by_imid(candidate)
                if found is not None:
                    anchor = found
                    matched_by = "in_reply_to" if candidate == in_reply_to_message_id else "references"
                    conversation_reference = found.conversation_reference
                    break

        if anchor is not None:
            if _parse_instant(received_at_value) < _parse_instant(_msg_event_instant(anchor)):
                return self._err(
                    "invalid_argument",
                    f"received_at must not be earlier than the message it threads to ({anchor.message_reference})",
                    "received_at",
                )

        if conversation_reference is None:
            new_ref = self._next_id("conversation")
            conv = Conversation(
                conversation_reference=new_ref,
                channel="email",
                subject_normalised=_subject_normalised(subject),
                status="open",
                tags=list(tag_list),
                created_at=now,
                updated_at=now,
            )
            self.config.conversations[new_ref] = conv
            threading_result = "new_conversation"
            previous_status = None
        else:
            conv = self.config.conversations[conversation_reference]
            previous_status = conv.status
            threading_result = "appended"
            conv.status = "open"
            for t in tag_list:
                if t not in conv.tags:
                    conv.tags.append(t)

        changes = []
        for name, value in (
            ("organization_reference", organization_reference),
            ("account_reference", account_reference),
            ("contact_reference", contact_reference),
            ("case_reference", case_reference),
        ):
            if value is None:
                continue
            setattr(conv, name, value)
            changes.append({"field": name, "previous_value": None, "new_value": value, "reason_code": None})

        message_ref = self._next_id("message")
        msg = Message(
            message_reference=message_ref,
            conversation_reference=conv.conversation_reference,
            direction="inbound",
            status="active",
            internet_message_id=internet_message_id,
            in_reply_to_message_id=in_reply_to_message_id,
            references_message_ids=refs,
            sender=MailAddress(name=from_name, address=from_address.strip()),
            to=to_list,
            cc=cc_list,
            bcc=bcc_list,
            reply_to=reply_to_list,
            subject_as_received=subject,
            body_text=body_text,
            body_html=body_html,
            attachment_metadata=attachments,
            received_at=received_at_value,
            sent_at=None,
            recorded_at=now,
            delivery_state=None,
            attempt_number=1,
        )
        self.config.messages[message_ref] = msg
        conv.updated_at = now
        self._recompute_conversation(conv.conversation_reference)

        self._event(
            conv.conversation_reference,
            "message_recorded",
            {"direction": "inbound", "threading": threading_result},
            message_reference=message_ref,
        )
        if changes:
            self._event(
                conv.conversation_reference,
                "references_recorded",
                {"fields": ",".join(c["field"] for c in changes)},
                message_reference=message_ref,
            )
        if previous_status == "closed":
            self._event(
                conv.conversation_reference,
                "conversation_reopened",
                {"previous_status": "closed", "new_status": "open"},
                message_reference=message_ref,
            )

        return {
            "message": self._message_dict(msg),
            "conversation": {
                "conversation_reference": conv.conversation_reference,
                "status": conv.status,
                "original_message_reference": conv.original_message_reference,
                "latest_message_reference": conv.latest_message_reference,
                "inbound_message_count": conv.inbound_message_count,
                "outbound_message_count": conv.outbound_message_count,
                "unanswered_inbound": self._unanswered(conv),
                "last_message_at": conv.last_message_at,
            },
            "threading": {
                "result": threading_result,
                "matched_by": matched_by,
                "anchor_message_reference": anchor.message_reference if anchor else None,
                "previous_status": previous_status,
            },
        }

    # ---------- external references ----------
    @tool
    def set_customer_references(
        self,
        conversation_reference: str,
        organization_reference: Optional[str] = "",
        account_reference: Optional[str] = "",
        contact_reference: Optional[str] = "",
        case_reference: Optional[str] = "",
        reason_code: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Records or corrects the CustomerDirectory organization, account and contact references on a conversation.

        Args:
            conversation_reference: Conversation to update (cnv_ prefix).
            organization_reference: CustomerDirectory organization reference; omit to leave it untouched, null clears it.
            account_reference: CustomerDirectory account reference; omit to leave it untouched, null clears it.
            contact_reference: CustomerDirectory contact reference for the named contact; null clears it.
            case_reference: Opaque cross-reference such as a ticket number; null clears it.
            reason_code: wrong_value, new_contact, account_changed or other; required when replacing or clearing.
            reason_note: Optional free-text explanation stored on the event.

        Returns:
            The conversation's reference block, the list of changes with previous and new values, and the event
            reference; MailRoom validates nothing against the master record.
        """
        if not isinstance(conversation_reference, str) or not conversation_reference.strip():
            return self._err("invalid_argument", "conversation_reference must be a non-empty string", "conversation_reference")
        conv = self.config.conversations.get(conversation_reference)
        if conv is None:
            return self._err("not_found", f"No conversation with conversation_reference {conversation_reference}", "conversation_reference")
        supplied = {}
        for name, value in (
            ("organization_reference", organization_reference),
            ("account_reference", account_reference),
            ("contact_reference", contact_reference),
            ("case_reference", case_reference),
        ):
            if value is _UNSET or value == "":
                continue
            if value is not None and (not isinstance(value, str) or not value.strip()):
                return self._err("invalid_argument", f"{name} must be a non-empty string or null", name)
            supplied[name] = value
        if not supplied:
            return self._err("invalid_argument", "supply at least one of organization_reference, account_reference, contact_reference or case_reference", "organization_reference")
        if reason_code is not None and not isinstance(reason_code, str):
            return self._err("invalid_argument", "reason_code must be a string", "reason_code")
        if reason_note is not None and not isinstance(reason_note, str):
            return self._err("invalid_argument", "reason_note must be a string or null", "reason_note")

        changes = []
        for name, value in supplied.items():
            previous = getattr(conv, name)
            if previous == value:
                continue
            if previous is not None:
                if reason_code not in ("wrong_value", "new_contact", "account_changed", "other"):
                    return self._err(
                        "reason_required",
                        f"reason_code is required when replacing {name}",
                        "reason_code",
                    )
            changes.append({"field": name, "previous_value": previous, "new_value": value, "reason_code": reason_code})
        if not changes:
            return self._err("no_change", "the supplied references already match the stored values", "conversation_reference")

        now = self._now()
        for change in changes:
            setattr(conv, change["field"], change["new_value"])
        conv.updated_at = now
        corrected = any(c["previous_value"] is not None for c in changes)
        event = self._event(
            conv.conversation_reference,
            "references_corrected" if corrected else "references_recorded",
            {
                "fields": ",".join(c["field"] for c in changes),
                "reason_code": reason_code,
                "reason_note": reason_note,
            },
        )
        return {
            "conversation_reference": conv.conversation_reference,
            "organization_reference": conv.organization_reference,
            "account_reference": conv.account_reference,
            "contact_reference": conv.contact_reference,
            "case_reference": conv.case_reference,
            "changes": changes,
            "event_reference": event.event_reference,
            "updated_at": conv.updated_at,
        }

    # ---------- tags ----------
    @tool
    def add_conversation_tag(self, conversation_reference: str, tag: str) -> dict:
        """Applies a catalogue tag to a conversation so related threads can be found and handed to the case system.

        Args:
            conversation_reference: Conversation to tag (cnv_ prefix).
            tag: Tag such as replacement-part; lower-cased and hyphen-normalised before storing.

        Returns:
            The conversation's tag list, the event reference and updated_at; a tag already present is refused.
        """
        if not isinstance(conversation_reference, str) or not conversation_reference.strip():
            return self._err("invalid_argument", "conversation_reference must be a non-empty string", "conversation_reference")
        conv = self.config.conversations.get(conversation_reference)
        if conv is None:
            return self._err("not_found", f"No conversation with conversation_reference {conversation_reference}", "conversation_reference")
        normalised, err = self._validate_tag(tag)
        if err:
            return err
        if normalised in conv.tags:
            return self._err("duplicate_tag", f"conversation {conversation_reference} already carries tag {normalised}", "tag")
        conv.tags.append(normalised)
        conv.updated_at = self._now()
        event = self._event(conv.conversation_reference, "tag_added", {"tag": normalised})
        return {
            "conversation_reference": conv.conversation_reference,
            "tags": list(conv.tags),
            "event_reference": event.event_reference,
            "updated_at": conv.updated_at,
        }

    @tool
    def remove_conversation_tag(self, conversation_reference: str, tag: str) -> dict:
        """Removes a tag applied in error or no longer describing the thread.

        Args:
            conversation_reference: Conversation to untag (cnv_ prefix).
            tag: Tag to remove, matched case-insensitively after normalisation.

        Returns:
            The remaining tag list, the event reference and updated_at; a tag not present is refused.
        """
        if not isinstance(conversation_reference, str) or not conversation_reference.strip():
            return self._err("invalid_argument", "conversation_reference must be a non-empty string", "conversation_reference")
        conv = self.config.conversations.get(conversation_reference)
        if conv is None:
            return self._err("not_found", f"No conversation with conversation_reference {conversation_reference}", "conversation_reference")
        normalised, err = self._validate_tag(tag)
        if err:
            return err
        if normalised not in conv.tags:
            return self._err("tag_not_found", f"conversation {conversation_reference} does not carry tag {normalised}", "tag")
        conv.tags = [t for t in conv.tags if t != normalised]
        conv.updated_at = self._now()
        event = self._event(conv.conversation_reference, "tag_removed", {"tag": normalised})
        return {
            "conversation_reference": conv.conversation_reference,
            "tags": list(conv.tags),
            "event_reference": event.event_reference,
            "updated_at": conv.updated_at,
        }

    # ---------- drafts ----------
    def _resolve_reply_target(self, conv: Conversation, message_reference: Optional[str]):
        if message_reference is None:
            target = self._latest_active_inbound(conv.conversation_reference)
            if target is None:
                return None, self._err(
                    "invalid_argument",
                    "the conversation has no active inbound message to reply to; name in_reply_to_message_reference",
                    "in_reply_to_message_reference",
                )
            return target, None
        if not isinstance(message_reference, str) or not message_reference.strip():
            return None, self._err("invalid_argument", "in_reply_to_message_reference must be a non-empty string", "in_reply_to_message_reference")
        target = self.config.messages.get(message_reference)
        if target is None:
            return None, self._err("not_found", f"No message with message_reference {message_reference}", "in_reply_to_message_reference")
        if target.conversation_reference != conv.conversation_reference:
            return None, self._err("invalid_argument", f"message {message_reference} does not belong to conversation {conv.conversation_reference}", "in_reply_to_message_reference")
        if target.status not in ("active", "corrected"):
            return None, self._err("invalid_argument", f"message {message_reference} is void and cannot be answered", "in_reply_to_message_reference")
        return target, None

    @tool
    def create_reply_draft(
        self,
        conversation_reference: str,
        recipients: List[Dict[str, Optional[str]]],
        body_text: str,
        in_reply_to_message_reference: Optional[str] = None,
        cc: Optional[List[Dict[str, Optional[str]]]] = None,
        subject: Optional[str] = None,
    ) -> dict:
        """Composes an unsent outbound reply named to a customer contact, before anything reaches the customer.

        Args:
            conversation_reference: Conversation the reply belongs to (cnv_ prefix).
            recipients: To recipients as objects {address (required), display_name, contact_reference}; at least one.
            body_text: Plain-text reply body; must be non-empty.
            in_reply_to_message_reference: Message being answered (msg_ prefix); defaults to the latest active inbound message.
            cc: Cc recipients as objects {address, display_name, contact_reference}; defaults to an empty array.
            subject: Reply subject; defaults to 'Re: ' plus the conversation's normalised subject.

        Returns:
            The draft with its draft_reference and status draft, plus the event reference; drafts stay invisible to
            the customer and never change the conversation status.
        """
        if not isinstance(conversation_reference, str) or not conversation_reference.strip():
            return self._err("invalid_argument", "conversation_reference must be a non-empty string", "conversation_reference")
        conv = self.config.conversations.get(conversation_reference)
        if conv is None:
            return self._err("not_found", f"No conversation with conversation_reference {conversation_reference}", "conversation_reference")
        if not isinstance(body_text, str) or not body_text.strip():
            return self._err("invalid_argument", "body_text must not be empty", "body_text")
        recipient_list, err = self._parse_addresses(recipients, "recipients", name_key="display_name")
        if err:
            return err
        if not recipient_list:
            return self._err("invalid_argument", "recipients must contain at least one recipient", "recipients")
        cc_list, err = self._parse_addresses(cc, "cc", name_key="display_name")
        if err:
            return err
        target, err = self._resolve_reply_target(conv, in_reply_to_message_reference)
        if err:
            return err
        if subject is not None and not isinstance(subject, str):
            return self._err("invalid_argument", "subject must be a string or null", "subject")
        final_subject = subject if subject is not None else f"Re: {conv.subject_normalised}"
        now = self._now()
        ref = self._next_id("draft")
        draft = ReplyDraft(
            draft_reference=ref,
            conversation_reference=conv.conversation_reference,
            in_reply_to_message_reference=target.message_reference,
            recipients=recipient_list,
            cc=cc_list,
            subject=final_subject,
            body_text=body_text,
            status="draft",
            sent_message_reference=None,
            created_at=now,
            updated_at=now,
        )
        self.config.drafts[ref] = draft
        conv.updated_at = now
        event = self._event(
            conv.conversation_reference,
            "draft_created",
            {"status": "draft"},
            draft_reference=ref,
        )
        return {"draft": self._draft_dict(draft), "event_reference": event.event_reference}

    @tool
    def update_reply_draft(
        self,
        draft_reference: str,
        in_reply_to_message_reference: Optional[str] = None,
        recipients: Optional[List[Dict[str, Optional[str]]]] = None,
        cc: Optional[List[Dict[str, Optional[str]]]] = None,
        subject: Optional[str] = None,
        body_text: Optional[str] = None,
    ) -> dict:
        """Corrects a still-unsent draft's recipients, contact references, subject or body.

        Args:
            draft_reference: Draft identifier (drf_ prefix) from create_reply_draft.
            in_reply_to_message_reference: Replacement message being answered; must be active in the same conversation.
            recipients: Replacement To recipients as objects {address, display_name, contact_reference}; at least one.
            cc: Replacement Cc recipients as objects {address, display_name, contact_reference}; empty array clears them.
            subject: Replacement subject line.
            body_text: Replacement plain-text body; must be non-empty.

        Returns:
            The updated draft, the list of changed field names and the event reference; sending is never implied.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return self._err("invalid_argument", "draft_reference must be a non-empty string", "draft_reference")
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return self._err("not_found", f"No draft with draft_reference {draft_reference}", "draft_reference")
        if draft.status != "draft":
            return self._err("draft_not_editable", f"draft {draft_reference} has status {draft.status} and cannot be edited", "draft_reference")
        conv = self.config.conversations[draft.conversation_reference]
        changed: List[str] = []
        new_recipients = draft.recipients
        new_cc = draft.cc
        new_subject = draft.subject
        new_body = draft.body_text
        new_target_ref = draft.in_reply_to_message_reference
        if in_reply_to_message_reference is not None:
            target, err = self._resolve_reply_target(conv, in_reply_to_message_reference)
            if err:
                return err
            if target.message_reference != draft.in_reply_to_message_reference:
                new_target_ref = target.message_reference
                changed.append("in_reply_to_message_reference")
        if recipients is not None:
            parsed, err = self._parse_addresses(recipients, "recipients", name_key="display_name")
            if err:
                return err
            if not parsed:
                return self._err("invalid_argument", "recipients must contain at least one recipient", "recipients")
            new_recipients = parsed
            changed.append("recipients")
        if cc is not None:
            parsed, err = self._parse_addresses(cc, "cc", name_key="display_name")
            if err:
                return err
            new_cc = parsed
            changed.append("cc")
        if subject is not None:
            if not isinstance(subject, str):
                return self._err("invalid_argument", "subject must be a string", "subject")
            new_subject = subject
            changed.append("subject")
        if body_text is not None:
            if not isinstance(body_text, str) or not body_text.strip():
                return self._err("invalid_argument", "body_text must not be empty", "body_text")
            new_body = body_text
            changed.append("body_text")
        if not changed:
            return self._err("invalid_argument", "supply at least one field to update", "draft_reference")
        now = self._now()
        draft.in_reply_to_message_reference = new_target_ref
        draft.recipients = new_recipients
        draft.cc = new_cc
        draft.subject = new_subject
        draft.body_text = new_body
        draft.updated_at = now
        conv.updated_at = now
        event = self._event(
            conv.conversation_reference,
            "draft_updated",
            {"changed_fields": ",".join(changed)},
            draft_reference=draft.draft_reference,
        )
        return {"draft": self._draft_dict(draft), "changed_fields": changed, "event_reference": event.event_reference}

    @tool
    def discard_reply_draft(
        self,
        draft_reference: str,
        reason_code: str,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Retires a never-sent draft so a known-wrong reply can never be dispatched, keeping it readable.

        Args:
            draft_reference: Draft identifier (drf_ prefix) to discard.
            reason_code: Why the draft is discarded: wrong_content, wrong_recipient, superseded or other.
            reason_note: Optional free-text explanation stored on the event.

        Returns:
            The discarded draft with status discarded, the event reference and the reason code; no message or
            receipt is created and the conversation status does not change.
        """
        if not isinstance(draft_reference, str) or not draft_reference.strip():
            return self._err("invalid_argument", "draft_reference must be a non-empty string", "draft_reference")
        draft = self.config.drafts.get(draft_reference)
        if draft is None:
            return self._err("not_found", f"No draft with draft_reference {draft_reference}", "draft_reference")
        if draft.status != "draft":
            return self._err("draft_not_discardable", f"draft {draft_reference} has status {draft.status} and cannot be discarded", "draft_reference")
        if reason_code not in ("wrong_content", "wrong_recipient", "superseded", "other"):
            return self._err("invalid_argument", "reason_code must be wrong_content, wrong_recipient, superseded or other", "reason_code")
        if reason_note is not None and not isinstance(reason_note, str):
            return self._err("invalid_argument", "reason_note must be a string or null", "reason_note")
        now = self._now()
        draft.status = "discarded"
        draft.updated_at = now
        conv = self.config.conversations[draft.conversation_reference]
        conv.updated_at = now
        event = self._event(
            conv.conversation_reference,
            "draft_discarded",
            {"reason_code": reason_code, "reason_note": reason_note},
            draft_reference=draft.draft_reference,
        )
        return {
            "draft": {
                "draft_reference": draft.draft_reference,
                "conversation_reference": draft.conversation_reference,
                "status": draft.status,
                "sent_message_reference": draft.sent_message_reference,
                "updated_at": draft.updated_at,
            },
            "event_reference": event.event_reference,
            "reason_code": reason_code,
        }

    # ---------- dispatch ----------
    def _new_internet_message_id(self, now: str) -> str:
        base = _parse_instant(now).strftime("%Y%m%d%H%M%S")
        n = 1
        while True:
            candidate = f"<{base}.{n}@palmetto.example>"
            if self._find_message_by_imid(candidate) is None:
                return candidate
            n += 1

    def _create_outbound(
        self,
        conv: Conversation,
        recipients: List[MailAddress],
        cc: List[MailAddress],
        subject: str,
        body_text: str,
        attempt_number: int,
        resend_of: Optional[str],
        in_reply_to_msg: Optional[Message],
        reference_ids: Optional[List[str]] = None,
    ):
        now = self._now()
        imid = self._new_internet_message_id(now)
        irt = None
        refs: List[str] = []
        if in_reply_to_msg is not None:
            irt = in_reply_to_msg.internet_message_id
            refs = list(in_reply_to_msg.references_message_ids)
            if irt:
                refs.append(irt)
        elif reference_ids:
            refs = list(reference_ids)
        msg_ref = self._next_id("message")
        msg = Message(
            message_reference=msg_ref,
            conversation_reference=conv.conversation_reference,
            direction="outbound",
            status="active",
            internet_message_id=imid,
            in_reply_to_message_id=irt,
            references_message_ids=refs,
            sender=MailAddress(name=OPERATOR_NAME, address=OPERATOR_ADDRESS),
            to=recipients,
            cc=cc,
            bcc=[],
            reply_to=None,
            subject_as_received=subject,
            body_text=body_text,
            body_html=None,
            attachment_metadata=[],
            received_at=None,
            sent_at=now,
            recorded_at=now,
            delivery_state=None,
            attempt_number=attempt_number,
            resend_of_message_reference=resend_of,
        )
        self.config.messages[msg_ref] = msg
        receipts: List[DeliveryReceipt] = []
        for addr in recipients + cc:
            receipt_ref = self._next_id("receipt")
            receipt = DeliveryReceipt(
                receipt_reference=receipt_ref,
                message_reference=msg_ref,
                conversation_reference=conv.conversation_reference,
                attempt_number=attempt_number,
                recipient_address=addr.address.lower(),
                recipient_display_name=addr.name,
                recipient_contact_reference=addr.contact_reference,
                status="accepted",
                record_state="active",
                dsn_action="relayed",
                occurred_at=now,
                recorded_at=now,
            )
            self.config.receipts[receipt_ref] = receipt
            receipts.append(receipt)
        msg.delivery_state = self._delivery_state_for(msg_ref)
        conv.updated_at = now
        self._recompute_conversation(conv.conversation_reference)
        conv.status = "awaiting_customer"
        return msg, receipts

    @tool
    def send_reply(
        self,
        conversation_reference: Optional[str] = None,
        draft_reference: Optional[str] = None,
        in_reply_to_message_reference: Optional[str] = None,
        recipients: Optional[List[Dict[str, Optional[str]]]] = None,
        cc: Optional[List[Dict[str, Optional[str]]]] = None,
        subject: Optional[str] = None,
        body_text: Optional[str] = None,
    ) -> dict:
        """Dispatches the agent's reply into the original conversation, creating one accepted receipt per recipient.

        Args:
            conversation_reference: Conversation to reply in (cnv_ prefix); required for the inline form.
            draft_reference: Draft to dispatch (drf_ prefix); must still have status draft.
            in_reply_to_message_reference: Message being answered (msg_ prefix) for the inline form.
            recipients: To recipients for the inline form as objects {address, display_name, contact_reference}.
            cc: Cc recipients for the inline form as objects {address, display_name, contact_reference}.
            subject: Subject for the inline form; defaults to 'Re: ' plus the conversation's normalised subject.
            body_text: Plain-text reply body for the inline form; must be non-empty.

        Returns:
            The outbound message with its new message_reference and internet_message_id, the accepted receipts, the
            draft status when a draft was used, and the conversation summary now awaiting_customer.
        """
        if (draft_reference is None) == (conversation_reference is None):
            return self._err("invalid_argument", "supply either draft_reference or conversation_reference, not both", "draft_reference")
        if draft_reference is not None:
            if not isinstance(draft_reference, str) or not draft_reference.strip():
                return self._err("invalid_argument", "draft_reference must be a non-empty string", "draft_reference")
            draft = self.config.drafts.get(draft_reference)
            if draft is None:
                return self._err("not_found", f"No draft with draft_reference {draft_reference}", "draft_reference")
            if draft.status != "draft":
                return self._err("draft_not_sendable", f"draft {draft_reference} has status {draft.status} and cannot be sent again", "draft_reference")
            conv = self.config.conversations[draft.conversation_reference]
            to_list = draft.recipients
            cc_list = draft.cc
            final_subject = draft.subject
            final_body = draft.body_text
            target = self.config.messages.get(draft.in_reply_to_message_reference or "")
        else:
            if not isinstance(conversation_reference, str) or not conversation_reference.strip():
                return self._err("invalid_argument", "conversation_reference must be a non-empty string", "conversation_reference")
            conv = self.config.conversations.get(conversation_reference)
            if conv is None:
                return self._err("not_found", f"No conversation with conversation_reference {conversation_reference}", "conversation_reference")
            if body_text is None:
                return self._err("invalid_argument", "body_text is required when composing a reply inline", "body_text")
            to_list, err = self._parse_addresses(recipients, "recipients", name_key="display_name")
            if err:
                return err
            if not to_list:
                return self._err("invalid_argument", "recipients must contain at least one recipient", "recipients")
            cc_list, err = self._parse_addresses(cc, "cc", name_key="display_name")
            if err:
                return err
            target, err = self._resolve_reply_target(conv, in_reply_to_message_reference)
            if err:
                return err
            final_body = body_text
            if subject is not None and not isinstance(subject, str):
                return self._err("invalid_argument", "subject must be a string or null", "subject")
            final_subject = subject if subject is not None else f"Re: {conv.subject_normalised}"
        if not isinstance(final_body, str) or not final_body.strip():
            return self._err("invalid_argument", "body_text must not be empty", "body_text")
        if not to_list:
            return self._err("invalid_argument", "at least one recipient with a non-blank address is required", "recipients")
        for addr in to_list + cc_list:
            if not addr.address.strip() or not self._valid_email(addr.address):
                return self._err("invalid_argument", f"recipient address {addr.address} is not a well-formed email address", "recipients")

        msg, receipts = self._create_outbound(
            conv, to_list, cc_list, final_subject, final_body, 1, None, target
        )
        draft_status = None
        if draft_reference is not None:
            draft = self.config.drafts[draft_reference]
            draft.status = "sent"
            draft.sent_message_reference = msg.message_reference
            draft.updated_at = self._now()
            draft_status = "sent"
        event = self._event(
            conv.conversation_reference,
            "reply_sent",
            {"draft_reference": draft_reference, "recipient_count": len(to_list) + len(cc_list)},
            message_reference=msg.message_reference,
            draft_reference=draft_reference,
        )
        return {
            "message": self._message_dict(msg),
            "receipts": [r.model_dump() for r in receipts],
            "draft_status": draft_status,
            "conversation": {
                "conversation_reference": conv.conversation_reference,
                "status": conv.status,
                "latest_message_reference": conv.latest_message_reference,
                "unanswered_inbound": self._unanswered(conv),
                "inbound_message_count": conv.inbound_message_count,
                "outbound_message_count": conv.outbound_message_count,
                "last_message_at": conv.last_message_at,
            },
            "event_reference": event.event_reference,
        }

    # ---------- delivery receipts ----------
    @tool
    def record_delivery_receipt(
        self,
        message_reference: str,
        recipient_address: str,
        status: Literal["accepted", "delivered", "deferred", "bounced", "failed", "complaint"],
        dsn_action: Literal["delivered", "failed", "delayed", "relayed"],
        dsn_status_code: Optional[str] = None,
        diagnostic_code: Optional[str] = None,
        remote_mta: Optional[str] = None,
        occurred_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        attempt_number: Optional[int] = None,
    ) -> dict:
        """Appends the simulated MTA outcome for one outbound message and recipient, establishing delivery evidence.

        Args:
            message_reference: Outbound message (msg_ prefix) the event belongs to.
            recipient_address: To or Cc address the event applies to; matched case-insensitively.
            status: accepted, delivered, deferred, bounced, failed or complaint.
            dsn_action: RFC 3464 Action implied by the status: delivered, failed, delayed or relayed.
            dsn_status_code: 2.0.0, 4.2.2, 4.4.7, 5.1.1, 5.2.2 or 5.7.1; must agree with the status.
            diagnostic_code: RFC 3464 Diagnostic-Code text such as 'smtp; 550 5.1.1 <address> unknown recipient'.
            remote_mta: Remote MTA host that produced the event, for example mx.customer.example.
            occurred_at: Instant the MTA event happened, between the message sent_at and the clock; defaults to the clock.
            attempt_number: Delivery attempt; defaults to the message attempt_number and must equal it.

        Returns:
            The new receipt, the recomputed message delivery_state and that recipient's active receipts; carry the
            receipt_reference and recipient_contact_reference to the case system as delivery evidence.
        """
        if not isinstance(message_reference, str) or not message_reference.strip():
            return self._err("invalid_argument", "message_reference must be a non-empty string", "message_reference")
        msg = self.config.messages.get(message_reference)
        if msg is None:
            return self._err("not_found", f"No message with message_reference {message_reference}", "message_reference")
        if msg.direction != "outbound":
            return self._err("invalid_argument", f"message {message_reference} is inbound and cannot carry delivery receipts", "message_reference")
        if msg.status != "active":
            return self._err("invalid_argument", f"message {message_reference} has status {msg.status} and cannot receive new delivery events", "message_reference")
        if not isinstance(recipient_address, str) or not recipient_address.strip():
            return self._err("invalid_argument", "recipient_address must be a non-empty string", "recipient_address")
        recipient = self._recipient_for(msg, recipient_address.strip())
        if recipient is None:
            return self._err("invalid_argument", f"recipient_address {recipient_address} is not a To or Cc address of message {message_reference}", "recipient_address")
        err = self._validate_dsn(status, dsn_action, dsn_status_code)
        if err:
            return err
        if diagnostic_code is not None and not isinstance(diagnostic_code, str):
            return self._err("invalid_argument", "diagnostic_code must be a string or null", "diagnostic_code")
        if remote_mta is not None and not isinstance(remote_mta, str):
            return self._err("invalid_argument", "remote_mta must be a string or null", "remote_mta")
        if attempt_number is not None:
            if isinstance(attempt_number, bool) or not isinstance(attempt_number, int):
                return self._err("invalid_argument", "attempt_number must be an integer", "attempt_number")
            if attempt_number != msg.attempt_number:
                return self._err("invalid_argument", f"attempt_number must equal the message attempt_number {msg.attempt_number}", "attempt_number")
        now = self._now()
        if occurred_at is not None:
            if not isinstance(occurred_at, str):
                return self._err("invalid_argument", "occurred_at must be an ISO-8601 date-time string", "occurred_at")
            try:
                parsed_occurred = _parse_instant(occurred_at)
            except ValueError:
                return self._err("invalid_argument", "occurred_at must be a valid ISO-8601 date-time", "occurred_at")
            occurred_value = _normalise_instant(occurred_at)
        else:
            parsed_occurred = _parse_instant(now)
            occurred_value = now
        if _parse_instant(msg.sent_at) > parsed_occurred:
            return self._err("invalid_argument", f"occurred_at must not be earlier than the message sent_at {msg.sent_at}", "occurred_at")
        if parsed_occurred > _parse_instant(now):
            return self._err("invalid_argument", "occurred_at must not be later than the current clock", "occurred_at")
        target = recipient.address.lower()
        same = [
            r
            for r in self.config.receipts.values()
            if r.message_reference == msg.message_reference
            and r.recipient_address.lower() == target
            and r.attempt_number == msg.attempt_number
            and r.record_state == "active"
        ]
        same.sort(key=lambda r: (_parse_instant(r.occurred_at), r.recorded_at, r.receipt_reference))
        if same:
            latest = same[-1]
            if latest.status in TERMINAL_RECEIPT_STATUSES:
                return self._err(
                    "receipt_terminal",
                    f"the latest active receipt {latest.receipt_reference} for {target} is {latest.status}; use resend_message or correct_delivery_receipt",
                    "status",
                )
            if parsed_occurred < _parse_instant(latest.occurred_at):
                return self._err(
                    "invalid_argument",
                    f"occurred_at must not be earlier than the latest receipt for this recipient ({latest.occurred_at})",
                    "occurred_at",
                )
        receipt_ref = self._next_id("receipt")
        receipt = DeliveryReceipt(
            receipt_reference=receipt_ref,
            message_reference=msg.message_reference,
            conversation_reference=msg.conversation_reference,
            attempt_number=msg.attempt_number,
            recipient_address=target,
            recipient_display_name=recipient.name,
            recipient_contact_reference=recipient.contact_reference,
            status=status,
            record_state="active",
            dsn_action=dsn_action,
            dsn_status_code=dsn_status_code,
            diagnostic_code=diagnostic_code,
            remote_mta=remote_mta,
            occurred_at=occurred_value,
            recorded_at=now,
        )
        self.config.receipts[receipt_ref] = receipt
        msg.delivery_state = self._delivery_state_for(msg.message_reference)
        conv = self.config.conversations[msg.conversation_reference]
        conv.updated_at = now
        self._event(
            conv.conversation_reference,
            "receipt_recorded",
            {"status": status, "recipient_address": target},
            message_reference=msg.message_reference,
            receipt_reference=receipt_ref,
        )
        active = [
            r
            for r in self.config.receipts.values()
            if r.message_reference == msg.message_reference
            and r.recipient_address.lower() == target
            and r.attempt_number == msg.attempt_number
            and r.record_state == "active"
        ]
        active.sort(key=lambda r: (_parse_instant(r.occurred_at), r.recorded_at, r.receipt_reference))
        return {
            "receipt": receipt.model_dump(),
            "message_delivery_state": msg.delivery_state,
            "recipient_active_receipts": [
                {"receipt_reference": r.receipt_reference, "status": r.status, "occurred_at": r.occurred_at}
                for r in active
            ],
        }

    @tool
    def correct_delivery_receipt(
        self,
        receipt_reference: str,
        reason_code: str,
        status: Optional[Literal["accepted", "delivered", "deferred", "bounced", "failed", "complaint"]] = None,
        dsn_action: Optional[Literal["delivered", "failed", "delayed", "relayed"]] = None,
        dsn_status_code: Optional[str] = None,
        diagnostic_code: Optional[str] = None,
        remote_mta: Optional[str] = None,
        recipient_address: Optional[str] = None,
        occurred_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        attempt_number: Optional[int] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Supersedes a mis-keyed delivery receipt with a replacement revision, leaving the original readable.

        Args:
            receipt_reference: Active receipt to supersede (rcp_ prefix).
            reason_code: wrong_status, wrong_recipient, wrong_occurred_at, wrong_attempt or other.
            status: Corrected delivery status: accepted, delivered, deferred, bounced, failed or complaint.
            dsn_action: Corrected RFC 3464 Action: delivered, failed, delayed or relayed.
            dsn_status_code: Corrected RFC 3464 Status code from the catalogue; must agree with the status.
            diagnostic_code: Corrected Diagnostic-Code text.
            remote_mta: Corrected remote MTA host.
            recipient_address: Corrected recipient address; must be a To or Cc address of the same message.
            occurred_at: Corrected occurrence instant (UTC ISO-8601) within the sent_at to clock window.
            attempt_number: Corrected attempt number; must equal the message attempt_number.
            reason_note: Optional free-text explanation stored on both rows.

        Returns:
            The superseded receipt, the active replacement receipt and the recomputed message delivery_state; a
            superseded row never counts toward that state.
        """
        if not isinstance(receipt_reference, str) or not receipt_reference.strip():
            return self._err("invalid_argument", "receipt_reference must be a non-empty string", "receipt_reference")
        receipt = self.config.receipts.get(receipt_reference)
        if receipt is None:
            return self._err("not_found", f"No receipt with receipt_reference {receipt_reference}", "receipt_reference")
        if receipt.record_state != "active":
            return self._err(
                "receipt_already_superseded",
                f"receipt {receipt_reference} is already superseded by {receipt.superseded_by_receipt_reference}",
                "receipt_reference",
            )
        if reason_code not in ("wrong_status", "wrong_recipient", "wrong_occurred_at", "wrong_attempt", "other"):
            return self._err("invalid_argument", "reason_code must be wrong_status, wrong_recipient, wrong_occurred_at, wrong_attempt or other", "reason_code")
        if reason_note is not None and not isinstance(reason_note, str):
            return self._err("invalid_argument", "reason_note must be a string or null", "reason_note")
        supplied = [
            status,
            dsn_action,
            dsn_status_code,
            diagnostic_code,
            remote_mta,
            recipient_address,
            occurred_at,
            attempt_number,
        ]
        if all(v is None for v in supplied):
            return self._err("invalid_argument", "supply at least one corrected value", "receipt_reference")
        msg = self.config.messages.get(receipt.message_reference)
        if msg is None:
            return self._err("not_found", f"No message with message_reference {receipt.message_reference}", "message_reference")
        new_status = status if status is not None else receipt.status
        new_action = dsn_action if dsn_action is not None else DSN_ACTION_BY_STATUS[new_status]
        new_code = dsn_status_code if dsn_status_code is not None else receipt.dsn_status_code
        err = self._validate_dsn(new_status, new_action, new_code)
        if err:
            return err
        if diagnostic_code is not None and not isinstance(diagnostic_code, str):
            return self._err("invalid_argument", "diagnostic_code must be a string or null", "diagnostic_code")
        if remote_mta is not None and not isinstance(remote_mta, str):
            return self._err("invalid_argument", "remote_mta must be a string or null", "remote_mta")
        new_attempt = attempt_number if attempt_number is not None else receipt.attempt_number
        if isinstance(new_attempt, bool) or not isinstance(new_attempt, int):
            return self._err("invalid_argument", "attempt_number must be an integer", "attempt_number")
        if new_attempt != msg.attempt_number:
            return self._err("invalid_argument", f"attempt_number must equal the message attempt_number {msg.attempt_number}", "attempt_number")
        new_address = receipt.recipient_address
        if recipient_address is not None:
            if not isinstance(recipient_address, str) or not recipient_address.strip():
                return self._err("invalid_argument", "recipient_address must be a non-empty string", "recipient_address")
            corrected_recipient = self._recipient_for(msg, recipient_address.strip())
            if corrected_recipient is None:
                return self._err(
                    "invalid_argument",
                    f"recipient_address {recipient_address} is not a To or Cc address of message {msg.message_reference}",
                    "recipient_address",
                )
            new_address = corrected_recipient.address.lower()
            new_display = corrected_recipient.name
            new_contact = corrected_recipient.contact_reference
        else:
            new_display = receipt.recipient_display_name
            new_contact = receipt.recipient_contact_reference
        now = self._now()
        if occurred_at is not None:
            if not isinstance(occurred_at, str):
                return self._err("invalid_argument", "occurred_at must be an ISO-8601 date-time string", "occurred_at")
            try:
                parsed_occurred = _parse_instant(occurred_at)
            except ValueError:
                return self._err("invalid_argument", "occurred_at must be a valid ISO-8601 date-time", "occurred_at")
            new_occurred = _normalise_instant(occurred_at)
        else:
            parsed_occurred = _parse_instant(receipt.occurred_at)
            new_occurred = receipt.occurred_at
        if _parse_instant(msg.sent_at) > parsed_occurred:
            return self._err("invalid_argument", f"occurred_at must not be earlier than the message sent_at {msg.sent_at}", "occurred_at")
        if parsed_occurred > _parse_instant(now):
            return self._err("invalid_argument", "occurred_at must not be later than the current clock", "occurred_at")

        replacement_ref = self._next_id("receipt")
        replacement = DeliveryReceipt(
            receipt_reference=replacement_ref,
            message_reference=receipt.message_reference,
            conversation_reference=receipt.conversation_reference,
            attempt_number=new_attempt,
            recipient_address=new_address,
            recipient_display_name=new_display,
            recipient_contact_reference=new_contact,
            status=new_status,
            record_state="active",
            dsn_action=new_action,
            dsn_status_code=new_code,
            diagnostic_code=diagnostic_code if diagnostic_code is not None else receipt.diagnostic_code,
            remote_mta=remote_mta if remote_mta is not None else receipt.remote_mta,
            occurred_at=new_occurred,
            recorded_at=now,
            superseded_by_receipt_reference=None,
            correction_reason_code=None,
            correction_note=None,
        )
        receipt.record_state = "superseded"
        receipt.superseded_by_receipt_reference = replacement_ref
        receipt.correction_reason_code = reason_code
        receipt.correction_note = reason_note
        self.config.receipts[replacement_ref] = replacement
        msg.delivery_state = self._delivery_state_for(msg.message_reference)
        conv = self.config.conversations[msg.conversation_reference]
        conv.updated_at = now
        event = self._event(
            conv.conversation_reference,
            "receipt_corrected",
            {"reason_code": reason_code, "reason_note": reason_note, "superseded_receipt_reference": receipt_reference},
            message_reference=msg.message_reference,
            receipt_reference=replacement_ref,
        )
        return {
            "superseded_receipt": {
                "receipt_reference": receipt.receipt_reference,
                "status": receipt.status,
                "record_state": receipt.record_state,
                "superseded_by_receipt_reference": receipt.superseded_by_receipt_reference,
                "correction_reason_code": receipt.correction_reason_code,
            },
            "replacement_receipt": replacement.model_dump(),
            "message_delivery_state": msg.delivery_state,
            "event_reference": event.event_reference,
        }

    @tool
    def resend_message(
        self,
        message_reference: str,
        reason_code: str,
        recipients: Optional[List[Dict[str, Optional[str]]]] = None,
        cc: Optional[List[Dict[str, Optional[str]]]] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Re-attempts an earlier outbound reply as a new message with the next attempt number and fresh identifiers.

        Args:
            message_reference: The earlier outbound message whose content is re-attempted (msg_ prefix).
            reason_code: bounce_recovery, corrected_address, customer_request, duplicate_delivery_check or other.
            recipients: Replacement To recipients as objects {address, display_name, contact_reference}; defaults to
                the source message's To recipients.
            cc: Replacement Cc recipients; defaults to the source message's Cc recipients.
            reason_note: Free-text explanation, for example the corrected address or the bounce diagnostic.

        Returns:
            The new outbound message with attempt_number one higher, its accepted receipts, the source message
            reference and the conversation summary; the original message and its failed receipts stay intact.
        """
        if not isinstance(message_reference, str) or not message_reference.strip():
            return self._err("invalid_argument", "message_reference must be a non-empty string", "message_reference")
        source = self.config.messages.get(message_reference)
        if source is None:
            return self._err("not_found", f"No message with message_reference {message_reference}", "message_reference")
        if source.direction != "outbound":
            return self._err("invalid_argument", f"message {message_reference} is inbound; only outbound replies can be resent", "message_reference")
        if source.status != "active":
            return self._err("invalid_argument", f"message {message_reference} has status {source.status} and cannot be resent", "message_reference")
        if not isinstance(reason_code, str) or not reason_code.strip():
            return self._err("invalid_argument", "reason_code is required to resend", "reason_code")
        if source.delivery_state in ("delivered", "accepted", "deferred", "complaint") and reason_code not in (
            "duplicate_delivery_check",
            "resend_requested",
        ):
            return self._err(
                "reason_required",
                f"message {message_reference} is already {source.delivery_state}; reason_code is required to resend it",
                "reason_code",
            )
        if reason_note is not None and not isinstance(reason_note, str):
            return self._err("invalid_argument", "reason_note must be a string or null", "reason_note")
        if recipients is not None:
            to_list, err = self._parse_addresses(recipients, "recipients", name_key="display_name")
            if err:
                return err
            if not to_list:
                return self._err("invalid_argument", "recipients must contain at least one recipient", "recipients")
        else:
            to_list = [MailAddress(name=a.name, address=a.address, contact_reference=a.contact_reference) for a in source.to]
        if cc is not None:
            cc_list, err = self._parse_addresses(cc, "cc", name_key="display_name")
            if err:
                return err
        else:
            cc_list = [MailAddress(name=a.name, address=a.address, contact_reference=a.contact_reference) for a in source.cc]
        if not to_list:
            return self._err("invalid_argument", "at least one recipient with a non-blank address is required", "recipients")
        conv = self.config.conversations[source.conversation_reference]
        reference_ids = list(source.references_message_ids)
        if source.internet_message_id:
            reference_ids.append(source.internet_message_id)
        msg, receipts = self._create_outbound(
            conv,
            to_list,
            cc_list,
            source.subject_as_received,
            source.body_text,
            source.attempt_number + 1,
            source.message_reference,
            None,
            reference_ids=reference_ids,
        )
        if source.internet_message_id:
            msg.in_reply_to_message_id = source.internet_message_id
        event = self._event(
            conv.conversation_reference,
            "reply_resent",
            {"resend_of_message_reference": source.message_reference, "reason_code": reason_code, "reason_note": reason_note},
            message_reference=msg.message_reference,
        )
        return {
            "message": self._message_dict(msg),
            "receipts": [r.model_dump() for r in receipts],
            "resend_of_message_reference": source.message_reference,
            "conversation": {
                "conversation_reference": conv.conversation_reference,
                "status": conv.status,
                "latest_message_reference": conv.latest_message_reference,
                "unanswered_inbound": self._unanswered(conv),
                "inbound_message_count": conv.inbound_message_count,
                "outbound_message_count": conv.outbound_message_count,
                "last_message_at": conv.last_message_at,
            },
            "event_reference": event.event_reference,
        }

    # ---------- corrections ----------
    @tool
    def correct_message(
        self,
        message_reference: str,
        reason_code: str,
        received_at: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        from_address: Optional[str] = None,
        from_name: Optional[str] = None,
        to: Optional[List[Dict[str, Optional[str]]]] = None,
        cc: Optional[List[Dict[str, Optional[str]]]] = None,
        subject: Optional[str] = None,
        internet_message_id: Optional[str] = None,
        in_reply_to_message_id: Optional[str] = None,
        references_message_ids: Optional[List[str]] = None,
        conversation_reference: Optional[str] = None,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Fixes mis-keyed metadata on a recorded inbound message with a reason, keeping the prior values readable.

        Args:
            message_reference: Inbound message to correct (msg_ prefix).
            reason_code: wrong_time, wrong_sender, wrong_recipient, wrong_message_id, wrong_thread or other.
            received_at: Corrected arrival instant (UTC ISO-8601), not later than the clock nor earlier than its anchor.
            from_address: Corrected sender address as it appeared on the message.
            from_name: Corrected sender display name.
            to: Corrected To recipients as objects {address, name, contact_reference}; replaces the whole list.
            cc: Corrected Cc recipients as objects {address, name, contact_reference}; replaces the whole list.
            subject: Corrected subject exactly as received, prefixes retained.
            internet_message_id: Corrected RFC 5322 Message-ID, angle-bracketed and unique among stored messages.
            in_reply_to_message_id: Corrected RFC 5322 In-Reply-To value.
            references_message_ids: Corrected RFC 5322 References values as angle-bracketed ids.
            conversation_reference: Conversation the message belongs to, used when it was filed in the wrong thread.
            reason_note: Optional free-text explanation stored on the event and in prior_values.

        Returns:
            The corrected message with its prior_values, the changed field names and the affected conversation
            summaries; the body of a received message is never rewritten.
        """
        if not isinstance(message_reference, str) or not message_reference.strip():
            return self._err("invalid_argument", "message_reference must be a non-empty string", "message_reference")
        msg = self.config.messages.get(message_reference)
        if msg is None:
            return self._err("not_found", f"No message with message_reference {message_reference}", "message_reference")
        if msg.direction != "inbound":
            return self._err("outbound_not_correctable", f"message {message_reference} is outbound; recover it with a further reply or resend_message", "message_reference")
        if msg.status not in ("active", "corrected"):
            return self._err("invalid_argument", f"message {message_reference} has status {msg.status} and cannot be corrected", "message_reference")
        if reason_code not in ("wrong_time", "wrong_sender", "wrong_recipient", "wrong_message_id", "wrong_thread", "other"):
            return self._err("invalid_argument", "reason_code must be wrong_time, wrong_sender, wrong_recipient, wrong_message_id, wrong_thread or other", "reason_code")
        if reason_note is not None and not isinstance(reason_note, str):
            return self._err("invalid_argument", "reason_note must be a string or null", "reason_note")
        now = self._now()
        updates = {}
        if from_address is not None:
            if not isinstance(from_address, str) or not self._valid_email(from_address):
                return self._err("invalid_argument", "from_address must be a well-formed email address", "from_address")
            updates["from_address"] = from_address.strip()
        if from_name is not None:
            if not isinstance(from_name, str):
                return self._err("invalid_argument", "from_name must be a string", "from_name")
            updates["from_name"] = from_name
        if to is not None:
            parsed, err = self._parse_addresses(to, "to")
            if err:
                return err
            if not parsed:
                return self._err("invalid_argument", "to must contain at least one recipient", "to")
            updates["to"] = parsed
        if cc is not None:
            parsed, err = self._parse_addresses(cc, "cc")
            if err:
                return err
            updates["cc"] = parsed
        if subject is not None:
            if not isinstance(subject, str):
                return self._err("invalid_argument", "subject must be a string", "subject")
            updates["subject"] = subject
        if internet_message_id is not None:
            if not isinstance(internet_message_id, str) or not internet_message_id.strip():
                return self._err("invalid_argument", "internet_message_id must be a non-empty string", "internet_message_id")
            value = internet_message_id.strip()
            if not (value.startswith("<") and value.endswith(">")):
                return self._err("invalid_argument", "internet_message_id must be angle-bracketed, for example <id@host>", "internet_message_id")
            other = self._find_message_by_imid(value, exclude_reference=msg.message_reference)
            if other is not None:
                return self._err("duplicate_message_id", f"internet_message_id {value} is already stored on {other.message_reference}", "internet_message_id")
            updates["internet_message_id"] = value
        if in_reply_to_message_id is not None:
            if not isinstance(in_reply_to_message_id, str):
                return self._err("invalid_argument", "in_reply_to_message_id must be a string", "in_reply_to_message_id")
            updates["in_reply_to_message_id"] = in_reply_to_message_id
        if references_message_ids is not None:
            if not isinstance(references_message_ids, list) or any(not isinstance(i, str) for i in references_message_ids):
                return self._err("invalid_argument", "references_message_ids must be an array of strings", "references_message_ids")
            updates["references_message_ids"] = list(references_message_ids)
        if conversation_reference is not None:
            if not isinstance(conversation_reference, str) or conversation_reference not in self.config.conversations:
                return self._err("not_found", f"No conversation with conversation_reference {conversation_reference}", "conversation_reference")
            if conversation_reference != msg.conversation_reference:
                updates["conversation_reference"] = conversation_reference
        new_received = msg.received_at
        if received_at is not None:
            if not isinstance(received_at, str):
                return self._err("invalid_argument", "received_at must be an ISO-8601 date-time string", "received_at")
            try:
                parsed_received = _parse_instant(received_at)
            except ValueError:
                return self._err("invalid_argument", "received_at must be a valid ISO-8601 date-time", "received_at")
            if parsed_received > _parse_instant(now):
                return self._err("invalid_argument", "received_at must not be later than the current clock", "received_at")
            new_received = _normalise_instant(received_at)
            if new_received != msg.received_at:
                updates["received_at"] = new_received
        anchor_id = updates.get("in_reply_to_message_id", msg.in_reply_to_message_id)
        if anchor_id:
            anchor = self._find_message_by_imid(anchor_id, exclude_reference=msg.message_reference)
            if anchor is not None and _parse_instant(new_received) < _parse_instant(_msg_event_instant(anchor)):
                return self._err(
                    "invalid_argument",
                    f"received_at must not be earlier than the message it threads to ({anchor.message_reference})",
                    "received_at",
                )
        if not updates:
            return self._err("invalid_argument", "supply at least one correctable field", "message_reference")
        previous_conversation = msg.conversation_reference
        for field, value in updates.items():
            if field == "from_address":
                previous = msg.sender.address
                msg.sender = MailAddress(name=msg.sender.name, address=value, contact_reference=msg.sender.contact_reference)
            elif field == "from_name":
                previous = msg.sender.name
                msg.sender = MailAddress(name=value, address=msg.sender.address, contact_reference=msg.sender.contact_reference)
            elif field == "subject":
                previous = msg.subject_as_received
                msg.subject_as_received = value
            elif field == "to":
                previous = ", ".join(a.address for a in msg.to)
                msg.to = value
            elif field == "cc":
                previous = ", ".join(a.address for a in msg.cc)
                msg.cc = value
            elif field == "received_at":
                previous = msg.received_at
                msg.received_at = value
            elif field == "internet_message_id":
                previous = msg.internet_message_id
                msg.internet_message_id = value
            elif field == "in_reply_to_message_id":
                previous = msg.in_reply_to_message_id
                msg.in_reply_to_message_id = value
            elif field == "references_message_ids":
                previous = ", ".join(msg.references_message_ids)
                msg.references_message_ids = value
            else:
                previous = msg.conversation_reference
                msg.conversation_reference = value
            msg.prior_values.append(
                PriorValue(field=field, previous_value=previous, reason_code=reason_code, corrected_at=now)
            )
        msg.status = "corrected"
        affected = []
        for cref in dict.fromkeys([previous_conversation, msg.conversation_reference]):
            conv = self.config.conversations[cref]
            conv.updated_at = now
            self._recompute_conversation(cref)
            affected.append(
                {
                    "conversation_reference": conv.conversation_reference,
                    "original_message_reference": conv.original_message_reference,
                    "first_received_at": conv.first_received_at,
                    "last_message_at": conv.last_message_at,
                    "inbound_message_count": conv.inbound_message_count,
                    "outbound_message_count": conv.outbound_message_count,
                }
            )
            self._event(
                cref,
                "message_corrected",
                {"fields": ",".join(updates.keys()), "reason_code": reason_code, "reason_note": reason_note},
                message_reference=msg.message_reference,
            )
        return {
            "message": self._message_dict(msg),
            "changed_fields": list(updates.keys()),
            "conversations": affected,
        }

    @tool
    def void_message(self, message_reference: str, reason_code: str, reason_note: Optional[str] = None) -> dict:
        """Retires an inbound message recorded in error, keeping it readable as void so the citation stays truthful.

        Args:
            message_reference: Inbound message to retire (msg_ prefix).
            reason_code: duplicate_ingestion, wrong_customer, never_received or other.
            reason_note: Optional free-text explanation stored on the event.

        Returns:
            The void message, the conversation summary with its recomputed original_message_reference and counts,
            whether the citable original changed, and the event reference; an outbound message cannot be voided.
        """
        if not isinstance(message_reference, str) or not message_reference.strip():
            return self._err("invalid_argument", "message_reference must be a non-empty string", "message_reference")
        msg = self.config.messages.get(message_reference)
        if msg is None:
            return self._err("not_found", f"No message with message_reference {message_reference}", "message_reference")
        if msg.direction != "inbound":
            return self._err("outbound_not_voidable", f"message {message_reference} is outbound; recover it with a further reply or resend_message", "message_reference")
        if msg.status == "void":
            return self._err("invalid_argument", f"message {message_reference} is already void", "message_reference")
        if reason_code not in ("duplicate_ingestion", "wrong_customer", "never_received", "other"):
            return self._err("invalid_argument", "reason_code must be duplicate_ingestion, wrong_customer, never_received or other", "reason_code")
        if reason_note is not None and not isinstance(reason_note, str):
            return self._err("invalid_argument", "reason_note must be a string or null", "reason_note")
        conv = self.config.conversations[msg.conversation_reference]
        previous_original = conv.original_message_reference
        msg.status = "void"
        conv.updated_at = self._now()
        self._recompute_conversation(conv.conversation_reference)
        citation_changed = previous_original != conv.original_message_reference
        event = self._event(
            conv.conversation_reference,
            "message_voided",
            {"reason_code": reason_code, "reason_note": reason_note, "original_citation_changed": citation_changed},
            message_reference=msg.message_reference,
        )
        return {
            "message": {
                "message_reference": msg.message_reference,
                "conversation_reference": msg.conversation_reference,
                "direction": msg.direction,
                "status": msg.status,
                "internet_message_id": msg.internet_message_id,
                "recorded_at": msg.recorded_at,
            },
            "conversation": {
                "conversation_reference": conv.conversation_reference,
                "status": conv.status,
                "original_message_reference": conv.original_message_reference,
                "latest_message_reference": conv.latest_message_reference,
                "first_received_at": conv.first_received_at,
                "inbound_message_count": conv.inbound_message_count,
                "outbound_message_count": conv.outbound_message_count,
                "unanswered_inbound": self._unanswered(conv),
            },
            "original_citation_changed": citation_changed,
            "event_reference": event.event_reference,
        }

    @tool
    def set_conversation_status(
        self,
        conversation_reference: str,
        status: Literal["open", "closed"],
        reason_code: str,
        reason_note: Optional[str] = None,
    ) -> dict:
        """Closes a tidied thread or reopens a closed one with a stated reason; awaiting_customer is never set here.

        Args:
            conversation_reference: Conversation to close or reopen (cnv_ prefix).
            status: Target status: open or closed only.
            reason_code: resolved_by_reply, customer_withdrew, duplicate_thread, reopened_for_casework or other.
            reason_note: Optional free-text explanation stored on the event.

        Returns:
            The conversation reference, new and previous status, unanswered_inbound now, the reason code, the event
            reference and updated_at; MailRoom never stores ticket status, owner, priority or deadlines.
        """
        if not isinstance(conversation_reference, str) or not conversation_reference.strip():
            return self._err("invalid_argument", "conversation_reference must be a non-empty string", "conversation_reference")
        conv = self.config.conversations.get(conversation_reference)
        if conv is None:
            return self._err("not_found", f"No conversation with conversation_reference {conversation_reference}", "conversation_reference")
        if status not in ("open", "closed"):
            return self._err("invalid_status", f"status {status} is set only by sending a reply; use open or closed", "status")
        if reason_code not in ("resolved_by_reply", "customer_withdrew", "duplicate_thread", "reopened_for_casework", "other"):
            return self._err("invalid_argument", "reason_code must be resolved_by_reply, customer_withdrew, duplicate_thread, reopened_for_casework or other", "reason_code")
        if reason_note is not None and not isinstance(reason_note, str):
            return self._err("invalid_argument", "reason_note must be a string or null", "reason_note")
        if conv.status == status:
            return self._err("no_change", f"conversation {conversation_reference} already has status {status}", "status")
        previous = conv.status
        conv.status = status
        conv.updated_at = self._now()
        event = self._event(
            conv.conversation_reference,
            "status_changed",
            {
                "previous_status": previous,
                "new_status": status,
                "reason_code": reason_code,
                "reason_note": reason_note,
                "unanswered_inbound": self._unanswered(conv),
            },
        )
        return {
            "conversation_reference": conv.conversation_reference,
            "status": conv.status,
            "previous_status": previous,
            "unanswered_inbound": self._unanswered(conv),
            "reason_code": reason_code,
            "event_reference": event.event_reference,
            "updated_at": conv.updated_at,
        }


def advance(state: dict, new_time: str) -> dict:
    """Advances the MailRoom clock to the runtime-supplied instant without applying any deferred effect."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


DATABASE_SCHEMA = [
    MailAddress,
    Participant,
    AttachmentMetadata,
    PriorValue,
    Conversation,
    Message,
    ReplyDraft,
    DeliveryReceipt,
    ConversationEvent,
    MainModel,
]

TOOL_CLASS = MailRoom
