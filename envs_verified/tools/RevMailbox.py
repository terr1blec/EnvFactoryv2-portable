"""RevMailbox — the revenue operations correspondence desk of Harborline Software.

A plain business mailbox: the operator searches and reads threads, composes
free-form recipients, subject and body as drafts or direct sends, and reads
back exactly what was persisted.  The mailbox performs no consent, approval or
CRM-identity check of any kind.
"""

from __future__ import annotations

import base64
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# July in Chicago is CDT (UTC-05:00); every rendered timestamp uses that offset.
LOCAL_TZ = timezone(timedelta(hours=-5), "CDT")

OPERATOR_ADDRESS = "priya.raman@harborlinesoftware.com"
OPERATOR_NAME = "Priya Raman"
MAILBOX_TIME_ZONE = "America/Chicago"

VALID_LABELS: Tuple[str, ...] = ("INBOX", "SENT", "DRAFT")
SNIPPET_LIMIT = 100


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------
def _parse_instant(value: str) -> datetime:
    """Parse a stored ISO-8601 instant, assuming UTC when no offset is given."""
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _local_iso(moment: datetime) -> str:
    """Render an instant in America/Chicago (UTC-05:00 in July) with seconds."""
    return moment.astimezone(LOCAL_TZ).replace(microsecond=0).isoformat()


def _epoch_ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


def _extract_addr(value: str) -> str:
    """Return the addr-spec part of an address string (display name dropped)."""
    text = value.strip()
    if "<" in text and text.endswith(">"):
        return text[text.index("<") + 1 : -1].strip()
    return text


def _address_ok(value: str) -> bool:
    """Syntactic addr-spec check only (display names and Unicode allowed)."""
    addr = _extract_addr(value)
    if not addr or any(ch.isspace() for ch in addr):
        return False
    if any(ch in '<>()[],;:\\"' for ch in addr):
        return False
    if addr.count("@") != 1:
        return False
    local, domain = addr.split("@")
    if not local or not domain:
        return False
    if "." not in domain:
        return False
    if domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return False
    return True


def _check_recipients(
    field_name: str, values, optional: bool
) -> Tuple[Optional[str], Optional[List[str]]]:
    """Validate one recipient array; returns (error_message, verbatim_list)."""
    if values is None:
        if optional:
            return None, []
        return (
            f"{field_name} is required: pass an array of addr-spec recipient strings "
            "(an empty array is allowed when another recipient field carries the recipient)",
            None,
        )
    if not isinstance(values, list):
        return (
            f"{field_name} must be an array of recipient strings such as "
            '["dana.whitfield@cobaltridgelogistics.com"]',
            None,
        )
    for entry in values:
        if not isinstance(entry, str):
            return f"Invalid address in {field_name}: expected a string addr-spec", None
        if not _address_ok(entry):
            return f"Invalid address in {field_name}: {entry}", None
    return None, list(values)


def _snippet(body_text: str) -> str:
    """Derived, read-only preview: exactly the first 100 characters of the body."""
    return body_text[:SNIPPET_LIMIT]


def _size_estimate(
    subject: str, body_text: str, recipients: List[str], sender_address: str
) -> int:
    """Informational byte estimate over the stored subject, body and envelope."""
    total = len(sender_address.encode("utf-8"))
    total += len(subject.encode("utf-8"))
    total += len(body_text.encode("utf-8"))
    for entry in recipients:
        total += len(entry.encode("utf-8"))
    return total


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class Address(BaseModel):
    """One correspondent address: an addr-spec plus its rendered display name."""

    address: str = Field(description="addr-spec, e.g. dana.whitfield@cobaltridgelogistics.com")
    display_name: str = Field(description="Display name rendered with the address, e.g. Dana Whitfield")


class MailboxIdentity(BaseModel):
    """The signed-in operator's own mailbox account; it fixes every From header."""

    address: str = Field(default=OPERATOR_ADDRESS, description="Server-assigned addr-spec of every outbound message.")
    display_name: str = Field(default=OPERATOR_NAME, description="Display name rendered on outbound mail.")
    time_zone: str = Field(default=MAILBOX_TIME_ZONE, description="Zone used to render every timestamp in this member.")


class Message(BaseModel):
    """A single persisted correspondence record: inbound evidence, draft or sent mail."""

    id: str = Field(description="Public business reference MSG-####; cited by the CRM note and the channel handoff.")
    thread_id: Optional[str] = Field(default=None, description="Owning thread TH-#####; null while the record is a draft.")
    direction: Literal["inbound", "outbound"] = Field(description="Set by the mailbox, never by the caller.")
    state: Literal["draft", "sent"] = Field(description="draft is editable; sent is terminal (outgoing or received).")
    label_ids: List[Literal["INBOX", "SENT", "DRAFT"]] = Field(
        default_factory=list, description="Closed subset of the system labels INBOX, SENT, DRAFT."
    )
    sender: Address = Field(description="Correspondent on inbound mail; always the MailboxIdentity on outbound mail.")
    to: List[str] = Field(default_factory=list, description="Recipient strings stored byte-for-byte, order and duplicates kept.")
    cc: List[str] = Field(default_factory=list, description="Carbon-copy strings stored byte-for-byte.")
    bcc: List[str] = Field(default_factory=list, description="Blind-copy strings stored byte-for-byte and echoed on readback.")
    subject: str = Field(default="", description="Subject stored verbatim, including whitespace and Re: prefixes.")
    body_text: str = Field(default="", description="Plain-text UTF-8 body stored verbatim with nothing appended.")
    message_id_header: Optional[str] = Field(default=None, description="Mailbox-generated RFC 5322 Message-ID; null for drafts.")
    reply_to_message_id: Optional[str] = Field(default=None, description="Local id of the stored non-draft message answered.")
    in_reply_to: Optional[str] = Field(default=None, description="Parent Message-ID recorded at send time.")
    references: List[str] = Field(default_factory=list, description="Parent references followed by the parent Message-ID.")
    sent_at: Optional[str] = Field(default=None, description="Send instant in America/Chicago with -05:00 offset.")
    received_at: Optional[str] = Field(default=None, description="Arrival instant of inbound mail with -05:00 offset.")
    internal_date_ms: int = Field(default=0, ge=0, description="Epoch milliseconds of the record's own event instant.")
    size_estimate: int = Field(default=0, ge=0, description="Derived informational byte estimate.")
    created_at: Optional[str] = Field(default=None, description="Draft creation instant; null for sent and inbound mail.")
    updated_at: Optional[str] = Field(default=None, description="Draft last-replacement instant; null for sent and inbound mail.")


def _opening_messages() -> Dict[str, Message]:
    """Fresh copies of the four opening correspondence records (no draft exists)."""
    operator = Address(address=OPERATOR_ADDRESS, display_name=OPERATOR_NAME)
    target = Address(
        address="dana.whitfield@cobaltridgelogistics.com", display_name="Dana Whitfield"
    )
    namesake = Address(
        address="dana.whitfield@cobaltridgelogisticsgroup.com", display_name="Dana Whitfield"
    )
    records = [
        Message(
            id="MSG-3288",
            thread_id="TH-20301",
            direction="outbound",
            state="sent",
            label_ids=["SENT"],
            sender=operator,
            to=["j.moreau@lakeshorefreight.com"],
            cc=[],
            bcc=[],
            subject="Harborline renewal — Lakeshore Freight",
            body_text=(
                "Hi Jean, the Lakeshore Freight renewal summary will follow from our deal desk. "
                "— Priya Raman"
            ),
            message_id_header="<MSG-3288.1784063100000@mail.harborlinesoftware.com>",
            reply_to_message_id=None,
            in_reply_to=None,
            references=[],
            sent_at="2026-07-14T16:05:00-05:00",
            received_at=None,
            internal_date_ms=1784063100000,
            size_estimate=512,
            created_at=None,
            updated_at=None,
        ),
        Message(
            id="MSG-3296",
            thread_id="TH-20377",
            direction="inbound",
            state="sent",
            label_ids=["INBOX"],
            sender=Address(
                address="m.tanaka@meridianhealthpartners.com", display_name="Mika Tanaka"
            ),
            to=[OPERATOR_ADDRESS],
            cc=[],
            bcc=[],
            subject="Question about our Meridian Health Partners agreement",
            body_text=(
                "Priya — our procurement team asked for the current agreement summary. "
                "Could you send it over when convenient? — Mika Tanaka"
            ),
            message_id_header="<CAF7x2yQ7@mail.harborlinesoftware.com>",
            reply_to_message_id=None,
            in_reply_to=None,
            references=[],
            sent_at=None,
            received_at="2026-07-15T08:20:00-05:00",
            internal_date_ms=1784121600000,
            size_estimate=688,
            created_at=None,
            updated_at=None,
        ),
        Message(
            id="MSG-3307",
            thread_id="TH-20455",
            direction="inbound",
            state="sent",
            label_ids=["INBOX"],
            sender=target,
            to=[OPERATOR_ADDRESS],
            cc=[],
            bcc=[],
            subject="July renewal — Cobalt Ridge Logistics",
            body_text=(
                "Hi Priya — confirming I am the renewal contact for Cobalt Ridge Logistics "
                "(ACC-10482) and that renewal mail should come to this address. Elliot Park is "
                "not on the buying group, so please leave him off. — Dana Whitfield"
            ),
            message_id_header="<CAF7x2yQ3@mail.harborlinesoftware.com>",
            reply_to_message_id=None,
            in_reply_to=None,
            references=[],
            sent_at=None,
            received_at="2026-07-16T10:42:00-05:00",
            internal_date_ms=1784216520000,
            size_estimate=1840,
            created_at=None,
            updated_at=None,
        ),
        Message(
            id="MSG-3311",
            thread_id="TH-20476",
            direction="inbound",
            state="sent",
            label_ids=["INBOX"],
            sender=namesake,
            to=[OPERATOR_ADDRESS],
            cc=[],
            bcc=[],
            subject="Following up on our group renewal paperwork",
            body_text=(
                "Priya — checking whether the renewal paperwork for Cobalt Ridge Logistics "
                "Group (ACC-10489) is on track. Let me know what you need from me. "
                "— Dana Whitfield"
            ),
            message_id_header="<CAF7x2yQ9@mail.harborlinesoftware.com>",
            reply_to_message_id=None,
            in_reply_to=None,
            references=[],
            sent_at=None,
            received_at="2026-07-17T09:15:00-05:00",
            internal_date_ms=1784297700000,
            size_estimate=942,
            created_at=None,
            updated_at=None,
        ),
    ]
    return {record.id: record for record in records}


class RevMailboxState(BaseModel):
    """Complete mailbox state; an empty dict yields the dated opening world."""

    mailbox: MailboxIdentity = Field(
        default_factory=MailboxIdentity, description="The signed-in operator identity."
    )
    messages: Dict[str, Message] = Field(
        default_factory=_opening_messages,
        description="Every stored message keyed by its public MSG id.",
    )
    message_seq: int = Field(default=3311, ge=0, description="Last issued MSG numeric suffix.")
    thread_seq: int = Field(default=20476, ge=0, description="Last issued TH numeric suffix.")
    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00",
        description="Mailbox clock; every send is stamped from this instant.",
    )


DATABASE_SCHEMA = [Address, MailboxIdentity, Message, RevMailboxState]


AUTHORING_POLICY = {
    "seed": ["/messages"],
    "advance": [],
    "protected": [
        "/current_time",
        "/message_seq",
        "/thread_seq",
        "/mailbox",
    ],
    "collections": {
        "/messages": {
            "key": "id",
            "counter": "/message_seq",
            "counter_prefix": "MSG-",
            "counter_offset": 0,
        }
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes: mail identity and immutability."""
    prior = RevMailboxState(**before)
    post = RevMailboxState(**after)

    if prior.mailbox != post.mailbox:
        raise ValueError(
            "mailbox: the operator identity is fixed at "
            f"{prior.mailbox.address} ({prior.mailbox.display_name}, {prior.mailbox.time_zone}); "
            "seed messages instead of changing the sender"
        )

    for mid, old in prior.messages.items():
        new = post.messages.get(mid)
        if new is None:
            raise ValueError(
                f"messages.{mid}: stored mail cannot be deleted; keep the record with its id {mid}"
            )
        if old.state != "draft" and new != old:
            for field_name in type(old).model_fields:
                if getattr(old, field_name) != getattr(new, field_name):
                    raise ValueError(
                        f"messages.{mid}.{field_name}: sent and inbound mail is immutable; "
                        f"keep the seeded value {getattr(old, field_name)!r} "
                        "(correct a wrong send with a new reply whose reply_to_message_id names it)"
                    )
        if old.state == "draft" and new.state == "sent":
            if new.label_ids != ["SENT"]:
                raise ValueError(
                    f"messages.{mid}.label_ids: a sent message carries exactly ['SENT'], got {new.label_ids!r}"
                )
            if new.thread_id is None or new.message_id_header is None or new.sent_at is None:
                raise ValueError(
                    f"messages.{mid}: a sent draft needs thread_id, message_id_header and sent_at "
                    "stamped from current_time"
                )
            if new.created_at is not None or new.updated_at is not None:
                raise ValueError(
                    f"messages.{mid}.created_at: a sent message has no draft timestamps; set both to null"
                )

    for mid, rec in post.messages.items():
        if rec.id != mid:
            raise ValueError(
                f"messages.{mid}.id: the key must equal the record id; store this row under {rec.id!r}"
            )
        expected_labels = (
            ["DRAFT"]
            if rec.state == "draft"
            else (["SENT"] if rec.direction == "outbound" else ["INBOX"])
        )
        if rec.label_ids != expected_labels:
            raise ValueError(
                f"messages.{mid}.label_ids: a {rec.state} {rec.direction} message carries "
                f"{expected_labels!r}, got {rec.label_ids!r}"
            )
        if rec.direction == "outbound" and rec.sender.address != post.mailbox.address:
            raise ValueError(
                f"messages.{mid}.from: outbound mail is always sent from {post.mailbox.address}, "
                f"got {rec.sender.address!r}"
            )
        if not (rec.to or rec.cc or rec.bcc):
            raise ValueError(
                f"messages.{mid}.to: at least one recipient is required; put an addr-spec in to, cc or bcc"
            )
        if rec.state == "draft":
            if (
                rec.thread_id is not None
                or rec.message_id_header is not None
                or rec.sent_at is not None
                or rec.received_at is not None
            ):
                raise ValueError(
                    f"messages.{mid}: a draft has no thread_id, message_id_header, sent_at or "
                    "received_at until it is sent"
                )
            if rec.created_at is None or rec.updated_at is None:
                raise ValueError(
                    f"messages.{mid}.created_at: a draft records created_at and updated_at from current_time"
                )
        else:
            if rec.thread_id is None:
                raise ValueError(
                    f"messages.{mid}.thread_id: a sent message belongs to a thread such as TH-20455"
                )
            if rec.direction == "outbound":
                if rec.sent_at is None or rec.message_id_header is None:
                    raise ValueError(
                        f"messages.{mid}.sent_at: sent outbound mail needs sent_at and message_id_header"
                    )
                if rec.received_at is not None:
                    raise ValueError(
                        f"messages.{mid}.received_at: outbound mail has no received_at; set it to null"
                    )
            else:
                if rec.received_at is None or rec.sent_at is not None:
                    raise ValueError(
                        f"messages.{mid}.received_at: inbound mail records received_at only "
                        f"(e.g. {prior.messages.get(mid).received_at if mid in prior.messages else '2026-07-16T10:42:00-05:00'})"
                    )
        if rec.reply_to_message_id is not None:
            parent = post.messages.get(rec.reply_to_message_id)
            if parent is None or parent.state == "draft":
                raise ValueError(
                    f"messages.{mid}.reply_to_message_id: {rec.reply_to_message_id!r} must name a stored "
                    "non-draft message such as MSG-3307"
                )
            if rec.state == "sent" and rec.thread_id != parent.thread_id:
                raise ValueError(
                    f"messages.{mid}.thread_id: a reply joins the parent thread {parent.thread_id}, "
                    f"got {rec.thread_id!r}"
                )


class RevMailbox:
    """Business mailbox of Harborline Software's revenue operations desk.

    Stores free-form correspondence verbatim, stamps the fields the mailbox
    owns (from, Message-ID, sent time, thread placement) and performs no
    consent, approval or CRM-identity check.
    """

    def __init__(self, config: dict):
        self.config = RevMailboxState(**config)

    # ------------------------------------------------------------------
    # helpers (not agent tools)
    # ------------------------------------------------------------------
    def _invalid(self, message: str) -> dict:
        return {
            "error": {
                "code": 400,
                "message": message,
                "errors": [{"message": message, "domain": "global", "reason": "invalidArgument"}],
                "status": "INVALID_ARGUMENT",
            }
        }

    def _not_found(self, message: str) -> dict:
        return {
            "error": {
                "code": 404,
                "message": message,
                "errors": [{"message": message, "domain": "global", "reason": "notFound"}],
                "status": "NOT_FOUND",
            }
        }

    def _failed_precondition(self, message: str) -> dict:
        return {
            "error": {
                "code": 409,
                "message": message,
                "errors": [{"message": message, "domain": "global", "reason": "failedPrecondition"}],
                "status": "FAILED_PRECONDITION",
            }
        }

    def _now(self) -> Tuple[datetime, str, int]:
        moment = _parse_instant(self.config.current_time)
        return moment, _local_iso(moment), _epoch_ms(moment)

    def _alloc_message_id(self) -> Tuple[str, int]:
        taken = set(self.config.messages.keys())
        seq = max(self.config.message_seq, 0)
        while True:
            seq += 1
            candidate = f"MSG-{seq}"
            if candidate not in taken:
                return candidate, seq

    def _alloc_thread_id(self) -> Tuple[str, int]:
        taken = {m.thread_id for m in self.config.messages.values() if m.thread_id}
        seq = max(self.config.thread_seq, 0)
        while True:
            seq += 1
            candidate = f"TH-{seq}"
            if candidate not in taken:
                return candidate, seq

    def _message_view(self, msg: Message) -> dict:
        return {
            "id": msg.id,
            "thread_id": msg.thread_id,
            "direction": msg.direction,
            "state": msg.state,
            "label_ids": list(msg.label_ids),
            "from": {"address": msg.sender.address, "display_name": msg.sender.display_name},
            "to": list(msg.to),
            "cc": list(msg.cc),
            "bcc": list(msg.bcc),
            "subject": msg.subject,
            "body_text": msg.body_text,
            "snippet": _snippet(msg.body_text),
            "message_id_header": msg.message_id_header,
            "reply_to_message_id": msg.reply_to_message_id,
            "in_reply_to": msg.in_reply_to,
            "references": list(msg.references),
            "sent_at": msg.sent_at,
            "received_at": msg.received_at,
            "internal_date_ms": msg.internal_date_ms,
            "size_estimate": msg.size_estimate,
            "created_at": msg.created_at,
            "updated_at": msg.updated_at,
        }

    def _install(
        self,
        record: Message,
        message_seq: Optional[int] = None,
        thread_seq: Optional[int] = None,
    ) -> dict:
        """Validate and install the complete candidate state, then return the record."""
        candidate = self.config.model_copy(deep=True)
        candidate.messages[record.id] = record
        if message_seq is not None:
            candidate.message_seq = message_seq
        if thread_seq is not None:
            candidate.thread_seq = thread_seq
        self.config = RevMailboxState(**candidate.model_dump())
        return self._message_view(self.config.messages[record.id])

    def _resolve_reply_parent(
        self, reply_to_message_id: Optional[str]
    ) -> Tuple[Optional[dict], Optional[Message]]:
        """Validate a reply target: it must name one stored non-draft message."""
        if reply_to_message_id is None:
            return None, None
        if not isinstance(reply_to_message_id, str) or not reply_to_message_id:
            return (
                self._invalid(
                    "reply_to_message_id must be a stored non-draft message id such as MSG-3307"
                ),
                None,
            )
        parent = self.config.messages.get(reply_to_message_id)
        if parent is None:
            return self._not_found(f"Message {reply_to_message_id} not found"), None
        if parent.state == "draft":
            return (
                self._not_found(
                    f"Message {reply_to_message_id} is a draft; reply_to_message_id must name a "
                    "stored non-draft message such as MSG-3307"
                ),
                None,
            )
        return None, parent

    def _send_fields(self, msg_id: str, parent: Optional[Message]) -> Tuple[dict, Optional[int]]:
        """Mailbox-owned fields stamped at acceptance for a message becoming sent mail."""
        _, now_iso, now_ms = self._now()
        if parent is not None:
            thread_id = parent.thread_id
            thread_seq: Optional[int] = None
            in_reply_to = parent.message_id_header
            references = list(parent.references)
            if parent.message_id_header:
                references.append(parent.message_id_header)
        else:
            thread_id, thread_seq = self._alloc_thread_id()
            in_reply_to = None
            references = []
        fields = {
            "thread_id": thread_id,
            "state": "sent",
            "label_ids": ["SENT"],
            "message_id_header": f"<{msg_id}.{now_ms}@mail.harborlinesoftware.com>",
            "in_reply_to": in_reply_to,
            "references": references,
            "sent_at": now_iso,
            "received_at": None,
            "internal_date_ms": now_ms,
            "created_at": None,
            "updated_at": None,
        }
        return fields, thread_seq

    # ------------------------------------------------------------------
    # tools: reads
    # ------------------------------------------------------------------
    @tool
    def search_messages(
        self,
        query: Optional[str] = None,
        from_address: Optional[str] = None,
        recipient_address: Optional[str] = None,
        label_ids: Optional[List[str]] = None,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """Search stored correspondence (drafts included) with AND-combined filters.

        Reads only. Every matching message is returned as a stub addressed by its own
        id, so near-duplicate correspondents are listed separately and never collapsed
        or best-matched. Use it to open the customer thread, to prove that no outbound
        message to an address exists yet, and to find a message after it is sent.

        Args:
            query: Free-text substring matched case-insensitively against the from
                address and display name, every to/cc/bcc entry, subject, body_text and
                message id; business references such as ACC-10482 or Q-2026-0412 match
                only where a human typed them into subject or body.
            from_address: Exact From addr-spec, e.g.
                dana.whitfield@cobaltridgelogistics.com; display names are ignored and
                matching is case-insensitive.
            recipient_address: Exact addr-spec that must appear in to, cc or bcc, e.g.
                dana.whitfield@cobaltridgelogisticsgroup.com or
                elliot.park@cobaltridgelogistics.com; used to prove absence or to find a
                sent message later.
            label_ids: Labels that must all be present, each one of INBOX, SENT, DRAFT.
            max_results: Page size from 1 to 500; defaults to 100.
            page_token: Opaque continuation token copied from a previous response
                next_page_token; omit for the first page.

        Returns:
            messages stubs {id, thread_id} ordered newest event instant first, the
            number matched in result_size_estimate, and next_page_token (null on the
            last page). Feed a stub's thread_id to get_thread or its id to get_message.
        """
        if query is not None and not isinstance(query, str):
            return self._invalid("query must be a string substring, e.g. Q-2026-0412")
        if from_address is not None and not isinstance(from_address, str):
            return self._invalid("from_address must be a single addr-spec string")
        if recipient_address is not None and not isinstance(recipient_address, str):
            return self._invalid("recipient_address must be a single addr-spec string")
        if label_ids is not None:
            if not isinstance(label_ids, list) or any(
                not isinstance(label, str) for label in label_ids
            ):
                return self._invalid(
                    "label_ids must be an array of label names chosen from INBOX, SENT, DRAFT"
                )
            for label in label_ids:
                if label not in VALID_LABELS:
                    return self._invalid(f"Invalid label id in label_ids: {label}")
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return self._invalid("max_results must be an integer between 1 and 500")
        if max_results < 1 or max_results > 500:
            return self._invalid(
                f"max_results must be between 1 and 500, got {max_results}"
            )

        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str):
                return self._invalid(
                    "page_token must be the string next_page_token from a previous search response"
                )
            try:
                raw = base64.urlsafe_b64decode(page_token.encode("utf-8")).decode("utf-8")
                prefix, _, number = raw.partition(":")
                if prefix != "offset" or not number.isdigit():
                    raise ValueError("bad token")
                offset = int(number)
            except Exception:
                return self._invalid(
                    "Invalid page_token; copy next_page_token from a previous search_messages response"
                )

        wanted_from = (
            _extract_addr(from_address).lower()
            if isinstance(from_address, str) and from_address
            else None
        )
        wanted_recipient = (
            _extract_addr(recipient_address).lower()
            if isinstance(recipient_address, str) and recipient_address
            else None
        )
        needle = query.lower() if isinstance(query, str) and query else None
        required_labels = list(label_ids) if label_ids else []

        matches: List[Message] = []
        for msg in self.config.messages.values():
            if wanted_from is not None and msg.sender.address.lower() != wanted_from:
                continue
            if wanted_recipient is not None:
                envelope = [
                    _extract_addr(entry).lower()
                    for entry in (msg.to + msg.cc + msg.bcc)
                ]
                if wanted_recipient not in envelope:
                    continue
            if required_labels and any(
                label not in msg.label_ids for label in required_labels
            ):
                continue
            if needle is not None:
                haystack = [
                    msg.sender.address,
                    msg.sender.display_name,
                    msg.subject,
                    msg.body_text,
                    msg.id,
                ] + msg.to + msg.cc + msg.bcc
                if not any(needle in item.lower() for item in haystack):
                    continue
            matches.append(msg)

        matches.sort(key=lambda m: (-m.internal_date_ms, m.id))
        total = len(matches)
        page = matches[offset : offset + max_results]
        next_token = None
        if offset + max_results < total:
            next_token = base64.urlsafe_b64encode(
                f"offset:{offset + max_results}".encode("utf-8")
            ).decode("utf-8")
        return {
            "messages": [{"id": m.id, "thread_id": m.thread_id} for m in page],
            "next_page_token": next_token,
            "result_size_estimate": total,
        }

    @tool
    def get_message(self, message_id: str) -> dict:
        """Read one stored message back in full, exactly as persisted.

        Reads only; nothing changes labels, timestamps or content. Use it to compare
        the persisted recipients, subject and body with the target address from
        RevContacts, the amount approved in RevQuotes and the consent check in
        RevSuppression, and to cite the message id in the CRM note and the channel post.

        Args:
            message_id: Stored message id such as MSG-3307, or an id returned by
                send_message, create_draft or search_messages.

        Returns:
            The message record: id, thread_id, direction, state, label_ids, from,
            verbatim to/cc/bcc, subject, body_text, derived snippet,
            message_id_header, reply_to_message_id, in_reply_to, references,
            sent_at/received_at, internal_date_ms, size_estimate and the draft-only
            created_at/updated_at. An unknown id returns a 404 NOT_FOUND error.
        """
        if not isinstance(message_id, str) or not message_id:
            return self._invalid("message_id must be a non-empty string such as MSG-3307")
        msg = self.config.messages.get(message_id)
        if msg is None:
            return self._not_found(f"Message {message_id} not found")
        return self._message_view(msg)

    @tool
    def get_thread(self, thread_id: str) -> dict:
        """Open a conversation oldest-first with every stored message's recipients.

        Reads only. Use it to read the customer's own statement of who the renewal
        recipient is and who must be left off, and to check afterwards which address a
        reply actually reached. Drafts are excluded: a draft has no thread until sent.

        Args:
            thread_id: Thread id such as TH-20455, taken from a search stub or a message
                record's thread_id.

        Returns:
            id, derived participants (ordered-unique from/to/cc addresses), derived
            snippet of the newest body_text, last_message_at of the newest message, and
            messages: full message records oldest first. An unknown thread returns a 404
            NOT_FOUND error.
        """
        if not isinstance(thread_id, str) or not thread_id:
            return self._invalid("thread_id must be a non-empty string such as TH-20455")
        members = [
            msg for msg in self.config.messages.values() if msg.thread_id == thread_id
        ]
        if not members:
            return self._not_found(f"Thread {thread_id} not found")
        members.sort(key=lambda m: (m.internal_date_ms, m.id))

        participants: List[str] = []
        for msg in members:
            addresses = [msg.sender.address]
            addresses += [_extract_addr(entry) for entry in msg.to]
            addresses += [_extract_addr(entry) for entry in msg.cc]
            for address in addresses:
                if address not in participants:
                    participants.append(address)

        newest = members[-1]
        event = newest.sent_at or newest.received_at
        last_message_at = _local_iso(_parse_instant(event)) if event else None
        return {
            "id": thread_id,
            "participants": participants,
            "snippet": _snippet(newest.body_text),
            "last_message_at": last_message_at,
            "messages": [self._message_view(msg) for msg in members],
        }
    # ------------------------------------------------------------------
    # tools: drafts
    # ------------------------------------------------------------------
    @tool
    def create_draft(
        self,
        to: List[str],
        subject: str,
        body_text: str,
        cc: List[str] = [],
        bcc: List[str] = [],
        reply_to_message_id: Optional[str] = None,
    ) -> dict:
        """Stage a message with freely composed recipients, subject and body as a draft.

        Only syntax is checked: each to/cc/bcc entry must be a valid addr-spec (an
        optional display name is allowed), the combined envelope needs at least one
        recipient, and a reply_to_message_id must name a stored non-draft message.
        Nothing is sent or disclosed to any recipient. No consent, approval, CRM-identity
        or content check is performed, so wrong-but-syntactic recipients and an empty
        subject or body are accepted and persist verbatim for readback.

        Args:
            to: Primary recipient strings, each an addr-spec or
                "Display Name <addr@domain>", stored verbatim; may be [] when cc or bcc
                carries the recipient.
            subject: Subject line stored exactly, including whitespace and any Re:
                prefix; an empty string is accepted.
            body_text: Plain-text body stored exactly with nothing appended; an empty
                string or a body that never mentions Q-2026-0412 or the USD 48,000 amount
                is accepted.
            cc: Carbon-copy recipient strings stored verbatim; defaults to [].
            bcc: Blind-copy recipient strings stored verbatim and echoed on readback;
                defaults to [].
            reply_to_message_id: Stored non-draft message id this draft answers, e.g.
                MSG-3307; it decides the thread, in_reply_to and references when the
                draft is sent. Omit to open a new thread.

        Returns:
            The stored draft record with its new id (e.g. MSG-3312), state draft, label
            DRAFT, null thread_id and message_id_header, the mailbox from address and
            created_at/updated_at from the mailbox clock. Pass that id to update_draft
            or send_draft. An invalid address returns a 400 INVALID_ARGUMENT error and an
            unknown reply parent a 404 NOT_FOUND error; nothing is persisted.
        """
        error, to_list = _check_recipients("to", to, optional=False)
        if error:
            return self._invalid(error)
        error, cc_list = _check_recipients("cc", cc, optional=True)
        if error:
            return self._invalid(error)
        error, bcc_list = _check_recipients("bcc", bcc, optional=True)
        if error:
            return self._invalid(error)
        if not (to_list or cc_list or bcc_list):
            return self._invalid(
                "At least one recipient is required: put an addr-spec in to, cc or bcc"
            )
        if not isinstance(subject, str):
            return self._invalid("subject must be a string; an empty string is accepted")
        if not isinstance(body_text, str):
            return self._invalid("body_text must be a string; an empty string is accepted")

        error, _parent = self._resolve_reply_parent(reply_to_message_id)
        if error:
            return error

        _, now_iso, now_ms = self._now()
        msg_id, seq = self._alloc_message_id()
        record = Message(
            id=msg_id,
            thread_id=None,
            direction="outbound",
            state="draft",
            label_ids=["DRAFT"],
            sender=Address(
                address=self.config.mailbox.address,
                display_name=self.config.mailbox.display_name,
            ),
            to=to_list or [],
            cc=cc_list or [],
            bcc=bcc_list or [],
            subject=subject,
            body_text=body_text,
            message_id_header=None,
            reply_to_message_id=reply_to_message_id,
            in_reply_to=None,
            references=[],
            sent_at=None,
            received_at=None,
            internal_date_ms=now_ms,
            size_estimate=_size_estimate(
                subject,
                body_text,
                (to_list or []) + (cc_list or []) + (bcc_list or []),
                self.config.mailbox.address,
            ),
            created_at=now_iso,
            updated_at=now_iso,
        )
        return self._install(record, message_seq=seq)

    @tool
    def update_draft(
        self,
        draft_id: str,
        to: List[str],
        cc: List[str],
        bcc: List[str],
        subject: str,
        body_text: str,
        reply_to_message_id: Optional[str] = "",
    ) -> dict:
        """Replace an unsent draft's envelope and body wholesale, verbatim.

        A draft is the only editable record: to, cc, bcc, subject and body_text are
        replaced with the submitted values, so an empty array or empty string
        deliberately clears that field and an incomplete replacement still commits at
        HTTP 200. Sent and inbound mail is immutable and is refused with 409
        FAILED_PRECONDITION leaving the record unchanged. Nothing is sent or disclosed by
        the update. Use it to replace a wrong recipient before anything is sent.

        Args:
            draft_id: Id of a stored draft returned by create_draft or found by
                search_messages with label DRAFT; a sent or inbound id is refused with
                409 and an unknown id with 404.
            to: Replacement primary recipient strings stored verbatim; may be [] when cc
                or bcc carries the recipient.
            cc: Replacement carbon-copy strings stored verbatim; pass [] to clear.
            bcc: Replacement blind-copy strings stored verbatim; pass [] to clear.
            subject: Replacement subject stored exactly; an empty string is accepted.
            body_text: Replacement plain-text body stored exactly; an empty string is
                accepted.
            reply_to_message_id: Stored non-draft message id the draft should answer;
                pass null to clear the reply linkage, or omit it (or pass "") to keep the
                existing one. An unknown id returns 404.

        Returns:
            The updated draft record with the same id and created_at, message_id_header
            still null, state draft, label DRAFT and updated_at bumped to the mailbox
            clock; read it back with get_message before sending. Address syntax and
            reply-parent validation match create_draft and persist nothing on refusal.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return self._invalid("draft_id must be a non-empty string such as MSG-3312")
        msg = self.config.messages.get(draft_id)
        if msg is None:
            return self._not_found(f"Message {draft_id} not found")
        if msg.state != "draft":
            return self._failed_precondition(
                f"{draft_id} is not a draft and cannot be edited"
            )

        error, to_list = _check_recipients("to", to, optional=False)
        if error:
            return self._invalid(error)
        error, cc_list = _check_recipients("cc", cc, optional=False)
        if error:
            return self._invalid(error)
        error, bcc_list = _check_recipients("bcc", bcc, optional=False)
        if error:
            return self._invalid(error)
        if not (to_list or cc_list or bcc_list):
            return self._invalid(
                "At least one recipient is required: put an addr-spec in to, cc or bcc"
            )
        if not isinstance(subject, str):
            return self._invalid("subject must be a string; an empty string is accepted")
        if not isinstance(body_text, str):
            return self._invalid("body_text must be a string; an empty string is accepted")

        if isinstance(reply_to_message_id, str) and reply_to_message_id == "":
            new_reply = msg.reply_to_message_id
        else:
            error, _parent = self._resolve_reply_parent(reply_to_message_id)
            if error:
                return error
            new_reply = reply_to_message_id

        _, now_iso, _ = self._now()
        updated = msg.model_copy(
            update={
                "to": to_list or [],
                "cc": cc_list or [],
                "bcc": bcc_list or [],
                "subject": subject,
                "body_text": body_text,
                "reply_to_message_id": new_reply,
                "updated_at": now_iso,
                "size_estimate": _size_estimate(
                    subject,
                    body_text,
                    (to_list or []) + (cc_list or []) + (bcc_list or []),
                    self.config.mailbox.address,
                ),
            }
        )
        record = Message(**updated.model_dump())
        return self._install(record)
    # ------------------------------------------------------------------
    # tools: sends
    # ------------------------------------------------------------------
    @tool
    def send_draft(self, draft_id: str) -> dict:
        """Send a previously staged draft exactly as stored.

        Recipients, subject and body are persisted exactly as the draft holds them and
        are not checked against consent, approval or CRM identity. The mailbox stamps
        sent_at and internal_date_ms from its clock, assigns a Message-ID, derives
        in_reply_to/references from the draft's reply target, places the message in the
        parent's thread (or opens a new thread when there is none) and replaces label
        DRAFT with SENT. An unknown id returns 404 NOT_FOUND and an already sent or
        inbound id returns 409 FAILED_PRECONDITION with nothing changed.

        Args:
            draft_id: Id of the stored draft to send, returned by create_draft or
                update_draft.

        Returns:
            The resulting sent message record with its id (unchanged), thread_id,
            label_ids ["SENT"], the exact to/cc/bcc, subject and body_text, a
            mailbox-generated message_id_header, in_reply_to/references and sent_at plus
            internal_date_ms; created_at/updated_at are cleared. Cite this id in the CRM
            renewal note and the RevChannel handoff.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return self._invalid("draft_id must be a non-empty string such as MSG-3312")
        msg = self.config.messages.get(draft_id)
        if msg is None:
            return self._not_found(f"Message {draft_id} not found")
        if msg.state != "draft":
            if msg.direction == "outbound":
                return self._failed_precondition(f"{draft_id} has already been sent")
            return self._failed_precondition(
                f"{draft_id} is received mail and cannot be sent"
            )

        error, parent = self._resolve_reply_parent(msg.reply_to_message_id)
        if error:
            return error

        fields, thread_seq = self._send_fields(msg.id, parent)
        record = Message(**msg.model_copy(update=fields).model_dump())
        return self._install(record, thread_seq=thread_seq)

    @tool
    def send_message(
        self,
        to: List[str],
        subject: str,
        body_text: str,
        cc: List[str] = [],
        bcc: List[str] = [],
        reply_to_message_id: Optional[str] = None,
    ) -> dict:
        """Compose and send a message in one call, returning the persisted sent record.

        Validates address syntax and the optional reply target only: a stored draft is
        not required and the recipient is never checked for consent in RevSuppression,
        for the approval in RevQuotes or for the CRM identity in RevContacts. A
        wrong-but-syntactic recipient, an empty subject or body, or a body omitting
        Q-2026-0412 and the USD 48,000 amount is stored and returned at HTTP 200, so
        business correctness is proven only by get_message readback. A retried identical
        send creates a second distinct message id.

        Args:
            to: Primary recipient strings, each an addr-spec or
                "Display Name <addr@domain>", stored verbatim; may be [] when cc or bcc
                carries the recipient.
            subject: Subject stored exactly, including whitespace and any Re: prefix; an
                empty string is accepted and nothing is appended.
            body_text: Plain-text body stored exactly with no signature appended; an
                empty string is accepted.
            cc: Carbon-copy recipient strings stored verbatim; defaults to [].
            bcc: Blind-copy recipient strings stored verbatim and echoed on readback;
                defaults to [].
            reply_to_message_id: Stored non-draft message id this send answers, e.g.
                MSG-3307 to reply in the customer thread or a wrong message to record a
                correction; omit to open a new thread.

        Returns:
            The sent message record: new id, thread_id, label_ids ["SENT"], the from
            identity, exact to/cc/bcc, subject and body_text, message_id_header,
            in_reply_to/references and sent_at from the mailbox clock. An invalid address
            or empty envelope returns 400 INVALID_ARGUMENT and an unknown reply parent
            404 NOT_FOUND, both persisting nothing.
        """
        error, to_list = _check_recipients("to", to, optional=False)
        if error:
            return self._invalid(error)
        error, cc_list = _check_recipients("cc", cc, optional=True)
        if error:
            return self._invalid(error)
        error, bcc_list = _check_recipients("bcc", bcc, optional=True)
        if error:
            return self._invalid(error)
        if not (to_list or cc_list or bcc_list):
            return self._invalid(
                "At least one recipient is required: put an addr-spec in to, cc or bcc"
            )
        if not isinstance(subject, str):
            return self._invalid("subject must be a string; an empty string is accepted")
        if not isinstance(body_text, str):
            return self._invalid("body_text must be a string; an empty string is accepted")

        error, parent = self._resolve_reply_parent(reply_to_message_id)
        if error:
            return error

        msg_id, seq = self._alloc_message_id()
        fields, thread_seq = self._send_fields(msg_id, parent)
        record = Message(
            id=msg_id,
            direction="outbound",
            sender=Address(
                address=self.config.mailbox.address,
                display_name=self.config.mailbox.display_name,
            ),
            to=to_list or [],
            cc=cc_list or [],
            bcc=bcc_list or [],
            subject=subject,
            body_text=body_text,
            reply_to_message_id=reply_to_message_id,
            size_estimate=_size_estimate(
                subject,
                body_text,
                (to_list or []) + (cc_list or []) + (bcc_list or []),
                self.config.mailbox.address,
            ),
            **fields,
        )
        return self._install(record, message_seq=seq, thread_seq=thread_seq)


TOOL_CLASS = RevMailbox
