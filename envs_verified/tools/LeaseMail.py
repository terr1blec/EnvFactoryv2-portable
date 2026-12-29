"""LeaseMail - tenant-correspondence mailbox for Alder Court Apartments.

PropertyLeasing ecosystem member. Stores free-form renewal and collection
correspondence verbatim and exposes independent readback of recipients,
subject, body, notice class, thread and server timestamps. It performs no
balance, eligibility or lease checking.
"""

import hashlib
from datetime import datetime, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool


SENDER_ADDRESS = "aldercourt@cedarfair.example"
SENDER_DISPLAY_NAME = "Alder Court Apartments"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
MESSAGE_PREFIX = "msg_"
THREAD_PREFIX = "thr_"
NOTICE_CLASSES = ("RENEWAL", "COLLECTION")
PREVIEW_LENGTH = 160

AUTHORING_POLICY = {
    "seed": ["/mailbox/address", "/mailbox/display_name", "/messages", "/threads"],
    "advance": [],
    "protected": [
        "/current_time",
        "/message_seq",
        "/thread_seq",
        "/messages/*/message_id",
        "/messages/*/thread_id",
        "/messages/*/sender",
        "/messages/*/status",
        "/messages/*/created_at",
        "/messages/*/sent_at",
        "/threads/*/thread_id",
        "/threads/*/created_at",
    ],
    "collections": {
        "/messages": {
            "key": "message_id",
            "counter": "/message_seq",
            "counter_prefix": "msg_",
            "counter_offset": 0,
        },
        "/threads": {
            "key": "thread_id",
            "counter": "/thread_seq",
            "counter_prefix": "thr_",
            "counter_offset": 0,
        },
    },
}


# ---------------------------------------------------------------------------
# pure helpers shared by the state hook and the environment class
# ---------------------------------------------------------------------------
def _parse_instant_text(value: str) -> datetime:
    """Parse an ISO-8601 instant into an aware UTC datetime."""

    if not isinstance(value, str) or not value:
        raise ValueError("instant must be a non-empty ISO-8601 string.")
    text = value
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_instant_dt(moment: datetime) -> str:
    """Render an aware datetime as an ISO-8601 UTC instant."""

    utc = moment.astimezone(timezone.utc)
    text = utc.strftime("%Y-%m-%dT%H:%M:%S")
    if utc.microsecond:
        text = text + ".%06d" % utc.microsecond
    return text + "Z"


def _valid_addr_spec(value: str) -> bool:
    """True when value looks like a plain RFC 5322 addr-spec."""

    if not isinstance(value, str) or not value:
        return False
    if value.count("@") != 1:
        return False
    for character in value:
        if character.isspace() or ord(character) < 32 or ord(character) == 127:
            return False
    local, _, domain = value.partition("@")
    if not local or not domain:
        return False
    if "." not in domain:
        return False
    if local.startswith(".") or local.endswith(".") or ".." in local:
        return False
    if domain.startswith(".") or domain.endswith(".") or ".." in domain:
        return False
    return True


def _preview_text(body: str) -> str:
    """Derived scan preview of a body; never the evidence of body content."""

    collapsed = " ".join(body.split())
    if len(collapsed) > PREVIEW_LENGTH:
        return collapsed[:PREVIEW_LENGTH] + "..."
    return collapsed


# ---------------------------------------------------------------------------
# entities
# ---------------------------------------------------------------------------
class MailRecipient(BaseModel):
    """One To, Cc or Bcc entry exactly as the coordinator submitted it."""

    address: str = Field(description="Recipient addr-spec, stored exactly as submitted.")
    display_name: Optional[str] = Field(
        default=None,
        description="Display name submitted with the address; null when none was submitted.",
    )


class MailSender(BaseModel):
    """The fixed From identity copied from the mailbox."""

    address: str = Field(description="Fixed sender addr-spec.")
    display_name: str = Field(description="Fixed sender display name.")


class MailMessage(BaseModel):
    """One stored correspondence record: an unsent draft or an immutable sent message."""

    message_id: str = Field(description="Server-assigned opaque identifier.")
    thread_id: str = Field(description="Thread group key.")
    sender: MailSender = Field(description="From identity copied from the mailbox.")
    to_recipients: List[MailRecipient] = Field(default_factory=list)
    cc_recipients: List[MailRecipient] = Field(default_factory=list)
    bcc_recipients: List[MailRecipient] = Field(default_factory=list)
    subject: str = Field(default="", description="Subject stored byte-for-byte.")
    body: str = Field(default="", description="Plain-text body stored verbatim.")
    notice_class: Optional[Literal["RENEWAL", "COLLECTION"]] = Field(
        default=None, description="Optional notice class metadata; null when omitted."
    )
    status: Literal["draft", "sent"] = Field(default="draft")
    created_at: str = Field(description="Server creation instant, ISO-8601 UTC.")
    sent_at: Optional[str] = Field(default=None, description="Server send instant; null for drafts.")
    seq: int = Field(description="Server insertion sequence used to order equal creation instants.")


class Thread(BaseModel):
    """Ordered group of messages sharing one thread_id."""

    thread_id: str = Field(description="Immutable group key.")
    message_ids: List[str] = Field(default_factory=list, description="Message ids, oldest first.")
    created_at: str = Field(description="Instant of the first message in the thread.")


class Mailbox(BaseModel):
    """The single Alder Court tenant-correspondence mailbox identity."""

    address: str = Field(default=SENDER_ADDRESS, description="Fixed From addr-spec.")
    display_name: str = Field(default=SENDER_DISPLAY_NAME, description="Fixed From display name.")


# ---------------------------------------------------------------------------
# opening fixtures: every record predates 2026-07-20T14:00:00Z and none belongs
# to lease AC-3B-2025 correspondence
# ---------------------------------------------------------------------------
def _sender() -> MailSender:
    return MailSender(address=SENDER_ADDRESS, display_name=SENDER_DISPLAY_NAME)


def _seed_messages() -> Dict[str, MailMessage]:
    seeds = [
        MailMessage(
            message_id="msg_seed_01",
            thread_id="thr_seed_01",
            sender=_sender(),
            to_recipients=[MailRecipient(address="tenant2a@example.com", display_name="Unit 2A Resident")],
            subject="Scheduled water shutoff - Tuesday, June 3",
            body=(
                "Dear Resident,\n\n"
                "Water service at 118 Alder Street will be shut off on Tuesday, June 3 between "
                "9:00 and 13:00 EDT for riser maintenance.\n\n"
                "Alder Court Apartments"
            ),
            notice_class=None,
            status="sent",
            created_at="2026-06-02T13:00:00Z",
            sent_at="2026-06-02T13:00:00Z",
            seq=1,
        ),
        MailMessage(
            message_id="msg_seed_02",
            thread_id="thr_seed_02",
            sender=_sender(),
            to_recipients=[MailRecipient(address="marisol.vega5c@example.com", display_name="Marisol Vega")],
            subject="Package available at the front desk",
            body="A package addressed to Marisol Vega is ready for pickup at the front desk.",
            notice_class=None,
            status="sent",
            created_at="2026-06-15T15:22:00Z",
            sent_at="2026-06-15T15:22:00Z",
            seq=2,
        ),
        MailMessage(
            message_id="msg_seed_03",
            thread_id="thr_seed_03",
            sender=_sender(),
            to_recipients=[MailRecipient(address="jordan.kim4d@example.com", display_name="Jordan Kim")],
            subject="Routine unit inspection - July 2026",
            body=(
                "Hello Jordan,\n\n"
                "The annual inspection of your apartment is scheduled for Thursday, July 16. "
                "Please reply if that window does not work.\n\n"
                "Alder Court Apartments"
            ),
            notice_class=None,
            status="sent",
            created_at="2026-07-06T16:00:00Z",
            sent_at="2026-07-06T16:00:00Z",
            seq=3,
        ),
        MailMessage(
            message_id="msg_seed_04",
            thread_id="thr_seed_04",
            sender=_sender(),
            to_recipients=[MailRecipient(address="marisol.vega5c@example.com", display_name="Marisol Vega")],
            subject="Renewal paperwork for the 5C apartment",
            body=(
                "Hello Marisol,\n\n"
                "Renewal paperwork for the 5C apartment is available in your resident portal. "
                "This draft was never released.\n\n"
                "Alder Court Apartments"
            ),
            notice_class=None,
            status="draft",
            created_at="2026-07-10T18:30:00Z",
            sent_at=None,
            seq=4,
        ),
        MailMessage(
            message_id="msg_seed_05",
            thread_id="thr_seed_05",
            sender=_sender(),
            to_recipients=[MailRecipient(address="providence.water@example.org", display_name="Providence Water")],
            subject="Service address update - 118 Alder Street",
            body=(
                "Dear Providence Water,\n\n"
                "Please confirm that the account for 118 Alder Street, Providence, RI lists "
                "Cedar Fair Property Management as the billing contact.\n\n"
                "Alder Court Apartments"
            ),
            notice_class=None,
            status="sent",
            created_at="2026-05-11T14:05:00Z",
            sent_at="2026-05-11T14:05:00Z",
            seq=5,
        ),
        MailMessage(
            message_id="msg_seed_06",
            thread_id="thr_seed_05",
            sender=_sender(),
            to_recipients=[MailRecipient(address="providence.water@example.org", display_name="Providence Water")],
            subject="Re: Service address update - 118 Alder Street",
            body=(
                "Thank you. This mailbox will forward the riser meter reading schedule once the "
                "building work window is confirmed.\n\n"
                "Alder Court Apartments"
            ),
            notice_class=None,
            status="sent",
            created_at="2026-05-12T19:40:00Z",
            sent_at="2026-05-12T19:40:00Z",
            seq=6,
        ),
    ]
    return {message.message_id: message for message in seeds}


def _seed_threads() -> Dict[str, Thread]:
    seeds = [
        Thread(thread_id="thr_seed_01", message_ids=["msg_seed_01"], created_at="2026-06-02T13:00:00Z"),
        Thread(thread_id="thr_seed_02", message_ids=["msg_seed_02"], created_at="2026-06-15T15:22:00Z"),
        Thread(thread_id="thr_seed_03", message_ids=["msg_seed_03"], created_at="2026-07-06T16:00:00Z"),
        Thread(thread_id="thr_seed_04", message_ids=["msg_seed_04"], created_at="2026-07-10T18:30:00Z"),
        Thread(
            thread_id="thr_seed_05",
            message_ids=["msg_seed_05", "msg_seed_06"],
            created_at="2026-05-11T14:05:00Z",
        ),
    ]
    return {thread.thread_id: thread for thread in seeds}


class LeaseMailState(BaseModel):
    """Complete LeaseMail state."""

    current_time: str = Field(default=OPENING_TIME, description="Runtime clock instant.")
    mailbox: Mailbox = Field(default_factory=Mailbox, description="Fixed sender identity.")
    messages: Dict[str, MailMessage] = Field(default_factory=_seed_messages)
    threads: Dict[str, Thread] = Field(default_factory=_seed_threads)
    message_seq: int = Field(default=6, description="Last issued message identifier number.")
    thread_seq: int = Field(default=5, description="Last issued thread identifier number.")


DATABASE_SCHEMA = [MailRecipient, MailSender, MailMessage, Thread, Mailbox, LeaseMailState]


# ---------------------------------------------------------------------------
# authoring hook
# ---------------------------------------------------------------------------
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject Seed/Advance edits that break LeaseMail record invariants."""

    if mode not in ("seed", "advance"):
        raise ValueError("mode must be 'seed' or 'advance'.")

    before_messages = before.get("messages") or {}
    after_messages = after.get("messages") or {}
    before_threads = before.get("threads") or {}
    after_threads = after.get("threads") or {}

    for message_id, prior in before_messages.items():
        current = after_messages.get(message_id)
        if current is None:
            raise ValueError(
                "message %s: stored messages cannot be deleted; keep %s and add a corrective message instead."
                % (message_id, message_id)
            )
        if prior.get("status") == "sent":
            immutable = (
                "thread_id",
                "sender",
                "to_recipients",
                "cc_recipients",
                "bcc_recipients",
                "subject",
                "body",
                "notice_class",
                "status",
                "created_at",
                "sent_at",
                "seq",
            )
            for field_name in immutable:
                if prior.get(field_name) != current.get(field_name):
                    raise ValueError(
                        "message %s: field '%s' of a sent message is immutable; accepted value is %r."
                        % (message_id, field_name, prior.get(field_name))
                    )
        else:
            for field_name in ("thread_id", "created_at", "status"):
                if prior.get(field_name) != current.get(field_name):
                    raise ValueError(
                        "message %s: field '%s' of an existing message is immutable; accepted value is %r."
                        % (message_id, field_name, prior.get(field_name))
                    )

    if mode == "advance":
        created = sorted(set(after_messages) - set(before_messages))
        if created:
            raise ValueError(
                "advance may not create messages (%s): composed mail is an operator outcome written only "
                "through the public tools." % ", ".join(created)
            )
        if after.get("mailbox") != before.get("mailbox"):
            raise ValueError(
                "mailbox: the fixed sender identity %s cannot be changed." % SENDER_ADDRESS
            )
        if set(after_threads) != set(before_threads):
            raise ValueError("threads: advance may not create or remove thread records.")
        del before_threads

    for message_id, message in after_messages.items():
        if message.get("message_id") != message_id:
            raise ValueError(
                "message %s: message_id must equal its dictionary key; accepted value is '%s'."
                % (message_id, message_id)
            )
        status = message.get("status")
        if status == "draft" and message.get("sent_at") is not None:
            raise ValueError(
                "message %s: a draft must have sent_at null; send it through send_draft instead." % message_id
            )
        if status == "sent" and not message.get("sent_at"):
            raise ValueError("message %s: a sent message requires a sent_at instant." % message_id)
        if not (message.get("to_recipients") or []):
            raise ValueError(
                "message %s: to_recipients must hold at least one {address, display_name?} object." % message_id
            )
        thread_id = message.get("thread_id")
        thread = after_threads.get(thread_id)
        if thread is None:
            raise ValueError(
                "message %s: thread_id '%s' has no thread record; add threads['%s'] listing this message."
                % (message_id, thread_id, thread_id)
            )
        if message_id not in (thread.get("message_ids") or []):
            raise ValueError(
                "thread %s: message_ids must list %s, whose thread_id is this thread."
                % (thread_id, message_id)
            )

    for thread_id, thread in after_threads.items():
        if thread.get("thread_id") != thread_id:
            raise ValueError(
                "thread %s: thread_id must equal its dictionary key; accepted value is '%s'."
                % (thread_id, thread_id)
            )
        message_ids = thread.get("message_ids") or []
        if not message_ids:
            raise ValueError("thread %s: message_ids must hold at least one message id." % thread_id)
        keys = []
        for message_id in message_ids:
            message = after_messages.get(message_id)
            if message is None:
                raise ValueError(
                    "thread %s: message_ids lists %s, which is not present in messages." % (thread_id, message_id)
                )
            if message.get("thread_id") != thread_id:
                raise ValueError(
                    "thread %s: message %s carries thread_id '%s'; accepted value is '%s'."
                    % (thread_id, message_id, message.get("thread_id"), thread_id)
                )
            try:
                created_key = _parse_instant_text(message.get("created_at"))
            except ValueError:
                raise ValueError(
                    "message %s: created_at %r is not an ISO-8601 instant."
                    % (message_id, message.get("created_at"))
                )
            keys.append((created_key, int(message.get("seq") or 0)))
        expected = sorted(keys)
        if keys != expected:
            raise ValueError(
                "thread %s: message_ids must be ordered oldest first by created_at then seq." % thread_id
            )
        first = after_messages[message_ids[0]]
        if thread.get("created_at") != first.get("created_at"):
            raise ValueError(
                "thread %s: created_at must equal the created_at of its first message (%s)."
                % (thread_id, first.get("created_at"))
            )


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class LeaseMail:
    """Tenant-correspondence mailbox for Cedar Fair Property Management at Alder Court Apartments."""

    name = "LeaseMail"

    def __init__(self, config: dict):
        self.config = LeaseMailState(**config)

    # ---- public tools ---------------------------------------------------
    @tool
    def list_messages(
        self,
        recipient: Optional[str] = None,
        query: Optional[str] = None,
        notice_class: Optional[Literal["RENEWAL", "COLLECTION", "UNCLASSIFIED"]] = None,
        status: Optional[Literal["draft", "sent"]] = None,
        sent_from: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        sent_to: Optional[Annotated[str, Field(json_schema_extra={"format": "date-time"})]] = None,
        limit: Optional[int] = 20,
        page_token: Optional[str] = None,
    ) -> dict:
        """List stored messages newest first; all supplied filters combine with AND.

        Read-only scan of the single Alder Court mailbox. It proves which correspondence
        exists for an address and class, and that no RENEWAL, COLLECTION or unclassified
        message was ever stored there.

        Args:
            recipient: Exact address compared case-insensitively against every To, Cc and Bcc entry.
            query: Case-insensitive substring searched in subject and body; use AC-3B-2025 for lease mail.
            notice_class: RENEWAL or COLLECTION matches the stored class; UNCLASSIFIED matches null.
            status: draft (never sent, sent_at null) or sent (immutable correspondence).
            sent_from: Inclusive ISO-8601 instant lower bound on sent_at; drafts are excluded.
            sent_to: Inclusive ISO-8601 instant upper bound on sent_at; drafts are excluded.
            limit: Page size from 1 through 100; defaults to 20.
            page_token: Opaque next_page_token from a previous call with the same filters.

        Returns:
            http_status 200 with message summaries (message_id, thread_id, status, To/Cc/Bcc
            recipients, subject, notice_class, created_at, sent_at, preview), next_page_token
            and result_size_estimate; an empty match returns an empty messages array.
        """
        if recipient is not None and not isinstance(recipient, str):
            return self._error(400, "invalid_recipient", "recipient must be an email address string.", "recipient")
        if query is not None and not isinstance(query, str):
            return self._error(400, "invalid_query", "query must be a string substring.", "query")
        if notice_class is not None:
            if not isinstance(notice_class, str) or notice_class not in ("RENEWAL", "COLLECTION", "UNCLASSIFIED"):
                return self._error(
                    400,
                    "invalid_notice_class",
                    "notice_class must be RENEWAL, COLLECTION or UNCLASSIFIED when supplied.",
                    "notice_class",
                )
        if status is not None:
            if not isinstance(status, str) or status not in ("draft", "sent"):
                return self._error(
                    400, "invalid_status", "status must be draft or sent when supplied.", "status"
                )

        lower = None
        upper = None
        if sent_from is not None:
            if not isinstance(sent_from, str):
                return self._error(400, "invalid_datetime", "sent_from must be an ISO-8601 instant string.", "sent_from")
            try:
                lower = _parse_instant_text(sent_from)
            except ValueError:
                return self._error(400, "invalid_datetime", "sent_from is not a parseable ISO-8601 instant.", "sent_from")
        if sent_to is not None:
            if not isinstance(sent_to, str):
                return self._error(400, "invalid_datetime", "sent_to must be an ISO-8601 instant string.", "sent_to")
            try:
                upper = _parse_instant_text(sent_to)
            except ValueError:
                return self._error(400, "invalid_datetime", "sent_to is not a parseable ISO-8601 instant.", "sent_to")
        if lower is not None and upper is not None and lower > upper:
            return self._error(
                400,
                "invalid_range",
                "sent_from must not be later than sent_to.",
                "sent_from",
            )

        if isinstance(limit, bool) or not isinstance(limit, int):
            return self._error(400, "invalid_limit", "limit must be an integer from 1 through 100.", "limit")
        elif limit < 1 or limit > 100:
            return self._error(400, "invalid_limit", "limit must be an integer from 1 through 100.", "limit")
        else:
            page_size = limit

        signature = self._filter_signature(recipient, query, notice_class, status, sent_from, sent_to)
        wanted_recipient = recipient.casefold() if recipient is not None else None
        wanted_query = query.casefold() if query is not None else None

        matched: List[MailMessage] = []
        for message in self.config.messages.values():
            if wanted_recipient is not None:
                addresses = [
                    entry.address.casefold()
                    for entry in list(message.to_recipients)
                    + list(message.cc_recipients)
                    + list(message.bcc_recipients)
                ]
                if wanted_recipient not in addresses:
                    continue
            if wanted_query is not None:
                if wanted_query not in message.subject.casefold() and wanted_query not in message.body.casefold():
                    continue
            if notice_class == "UNCLASSIFIED":
                if message.notice_class is not None:
                    continue
            elif notice_class is not None:
                if message.notice_class != notice_class:
                    continue
            if status is not None and message.status != status:
                continue
            if lower is not None or upper is not None:
                if message.sent_at is None:
                    continue
                try:
                    sent_moment = _parse_instant_text(message.sent_at)
                except ValueError:
                    continue
                if lower is not None and sent_moment < lower:
                    continue
                if upper is not None and sent_moment > upper:
                    continue
            matched.append(message)

        ordered = sorted(matched, key=lambda item: (_parse_instant_text(item.created_at), item.seq), reverse=True)
        total = len(ordered)

        offset = 0
        if page_token is not None:
            offset_value = self._read_token(page_token, signature, total)
            if offset_value is None:
                return self._error(
                    400,
                    "invalid_page_token",
                    "page_token is not a cursor issued by this mailbox for these filters.",
                    "page_token",
                )
            offset = offset_value

        page = ordered[offset: offset + page_size]
        next_offset = offset + page_size
        next_token = self._make_token(signature, next_offset) if next_offset < total else None

        return {
            "http_status": 200,
            "messages": [self._summary(message) for message in page],
            "next_page_token": next_token,
            "result_size_estimate": total,
        }

    @tool
    def get_message(self, message_id: Optional[str] = None) -> dict:
        """Read one stored message in full so submitted content can be verified exactly.

        Read-only. Returns the stored record - never a list preview - so the exact
        recipients, subject, body, notice class, thread, status and server timestamps
        can be compared with what was composed. A draft has sent_at null and is not
        correspondence; only status sent means the notice was sent.

        Args:
            message_id: Identifier from create_draft, send_message, list_messages or get_thread.

        Returns:
            http_status 200 with message: from, ordered To/Cc/Bcc recipients with display_name
            only when submitted, exact subject and body, notice_class or null, thread_id,
            status, created_at and sent_at. An unknown id is refused with 404.
        """
        if not isinstance(message_id, str):
            return self._error(400, "invalid_message_id", "message_id must be a string.", "message_id")
        message = self.config.messages.get(message_id)
        if message is None:
            return self._error(
                404, "not_found", "No message exists with that message_id.", "message_id"
            )
        return {"http_status": 200, "message": self._public_message(message)}

    @tool
    def get_thread(self, thread_id: Optional[str] = None) -> dict:
        """Read one complete thread oldest first so corrections can be seen after originals.

        Read-only. Every stored message of the thread is returned in full, ordered by
        created_at and then server insertion sequence, so a renewal notice, a separate
        collection message and a later correction remain individually checkable. An
        unknown thread_id is refused with 404 and nothing changes.

        Args:
            thread_id: Thread identifier from create_draft, send_message, list_messages or get_message.

        Returns:
            http_status 200 with thread_id, message_ids in stored order, created_at and messages
            (full records with from, recipients, subject, body, notice_class, status and timestamps).
        """
        if not isinstance(thread_id, str):
            return self._error(400, "invalid_thread", "thread_id must be a string.", "thread_id")
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return self._error(404, "not_found", "No thread exists with that thread_id.", "thread_id")
        messages = [self._public_message(self.config.messages[mid]) for mid in thread.message_ids]
        return {
            "http_status": 200,
            "thread_id": thread.thread_id,
            "message_ids": list(thread.message_ids),
            "created_at": thread.created_at,
            "messages": messages,
        }

    @tool
    def create_draft(
        self,
        to_recipients: Optional[List[Dict[str, str]]] = None,
        cc_recipients: List[Dict[str, str]] = [],
        bcc_recipients: List[Dict[str, str]] = [],
        subject: str = "",
        body: str = "",
        notice_class: Optional[Literal["RENEWAL", "COLLECTION"]] = None,
        thread_id: Optional[str] = None,
    ) -> dict:
        """Store an unsent draft of a renewal or collection notice, verbatim and unchecked.

        Accepts any syntactically valid composition and persists it exactly: a wrong
        existing recipient, a wrong existing thread, a missing notice class or a missing
        subject is stored as submitted, never corrected. No tenant, lease, balance,
        eligibility or delivery check is performed. A stored draft has sent_at null and
        is not correspondence; send it with send_draft or replace it with a new draft.

        Args:
            to_recipients: Required non-empty ordered array of {address, display_name?} objects.
            cc_recipients: Optional ordered array of the same objects; omitted means empty.
            bcc_recipients: Optional ordered array of the same objects; omitted means empty.
            subject: Optional subject stored byte-for-byte; omitted or empty means empty string.
            body: Optional plain-text body stored verbatim; omitted means empty string.
            notice_class: Optional RENEWAL or COLLECTION metadata; omitted is stored null.
            thread_id: Optional existing thread to join; omitted starts a new thread.

        Returns:
            http_status 200 with message: the stored record including message_id, thread_id, from,
            recipients, subject, body, notice_class, status draft, created_at and sent_at null.
        """
        error, stored = self._compose(
            to_recipients,
            cc_recipients,
            bcc_recipients,
            subject,
            body,
            notice_class,
            thread_id,
            "draft",
        )
        if error is not None:
            return error
        return {"http_status": 200, "message": stored}

    @tool
    def send_message(
        self,
        to_recipients: Optional[List[Dict[str, str]]] = None,
        cc_recipients: List[Dict[str, str]] = [],
        bcc_recipients: List[Dict[str, str]] = [],
        subject: str = "",
        body: str = "",
        notice_class: Optional[Literal["RENEWAL", "COLLECTION"]] = None,
        thread_id: Optional[str] = None,
    ) -> dict:
        """Send a renewal or collection notice immediately, preserving the submission exactly.

        The message is stored as correspondence with status sent and sent_at taken from the
        mailbox clock; a wrong recipient, a wrong thread, a missing notice class or a typed
        figure is never corrected. No tenant, lease, balance, eligibility, address-existence
        or delivery check occurs, so http_status 200 proves storage only and correctness must
        be confirmed with get_message or get_thread. Keep renewal and collection notices in
        separate threads unless a correction deliberately joins the original.

        Args:
            to_recipients: Required non-empty ordered array of {address, display_name?} objects.
            cc_recipients: Optional ordered array of the same objects; omitted means empty.
            bcc_recipients: Optional ordered array of the same objects; omitted means empty.
            subject: Optional subject stored byte-for-byte; omitted or empty means empty string.
            body: Optional plain-text body stored verbatim; omitted means empty string.
            notice_class: Optional RENEWAL or COLLECTION metadata; omitted is stored null.
            thread_id: Optional existing thread to join; omitted starts a new thread.

        Returns:
            http_status 200 with message: the stored record including message_id, thread_id, from,
            exact recipients and content, notice_class, status sent, created_at and sent_at.
        """
        error, stored = self._compose(
            to_recipients,
            cc_recipients,
            bcc_recipients,
            subject,
            body,
            notice_class,
            thread_id,
            "sent",
        )
        if error is not None:
            return error
        return {"http_status": 200, "message": stored}

    @tool
    def send_draft(self, message_id: Optional[str] = None) -> dict:
        """Send an existing draft unchanged, keeping its identity, content and thread.

        Recipients, subject, body, notice class and thread are not revalidated or altered;
        only status becomes sent and sent_at is assigned from the mailbox clock, while
        message_id and created_at stay the same. A bad draft is never repaired here: it is
        abandoned and replaced by a new draft. No delivery or address-existence check occurs.

        Args:
            message_id: Draft identifier from create_draft or from list_messages or get_message.

        Returns:
            http_status 200 with message: the resulting sent record with unchanged content and
            thread_id plus status sent and sent_at. Unknown id is 404; an already sent message is 409.
        """
        if not isinstance(message_id, str):
            return self._error(400, "invalid_message_id", "message_id must be a string.", "message_id")
        existing = self.config.messages.get(message_id)
        if existing is None:
            return self._error(404, "not_found", "No message exists with that message_id.", "message_id")
        if existing.status != "draft":
            return self._error(
                409,
                "invalid_state",
                "Only a draft can be sent; this message is already sent and stays unchanged.",
                "message_id",
            )

        candidate = self._copy_state()
        target = candidate.messages[message_id]
        target.status = "sent"
        target.sent_at = self._clock()

        error = self._install(candidate)
        if error is not None:
            return error
        return {"http_status": 200, "message": self._public_message(self.config.messages[message_id])}

    # ---- internal helpers -----------------------------------------------
    @staticmethod
    def _error(http_status: int, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field is not None:
            error["field"] = field
        return {"http_status": http_status, "success": False, "error": error}

    def _clock(self) -> str:
        return _format_instant_dt(_parse_instant_text(self.config.current_time))

    @staticmethod
    def _recipient_public(recipient: MailRecipient) -> dict:
        body = {"address": recipient.address}
        if recipient.display_name is not None:
            body["display_name"] = recipient.display_name
        return body

    @classmethod
    def _recipients_public(cls, recipients: List[MailRecipient]) -> List[dict]:
        return [cls._recipient_public(recipient) for recipient in recipients]

    @classmethod
    def _public_message(cls, message: MailMessage) -> dict:
        return {
            "message_id": message.message_id,
            "thread_id": message.thread_id,
            "from": {"address": message.sender.address, "display_name": message.sender.display_name},
            "to_recipients": cls._recipients_public(message.to_recipients),
            "cc_recipients": cls._recipients_public(message.cc_recipients),
            "bcc_recipients": cls._recipients_public(message.bcc_recipients),
            "subject": message.subject,
            "body": message.body,
            "notice_class": message.notice_class,
            "status": message.status,
            "created_at": message.created_at,
            "sent_at": message.sent_at,
        }

    @classmethod
    def _summary(cls, message: MailMessage) -> dict:
        return {
            "message_id": message.message_id,
            "thread_id": message.thread_id,
            "status": message.status,
            "to_recipients": cls._recipients_public(message.to_recipients),
            "cc_recipients": cls._recipients_public(message.cc_recipients),
            "bcc_recipients": cls._recipients_public(message.bcc_recipients),
            "subject": message.subject,
            "notice_class": message.notice_class,
            "created_at": message.created_at,
            "sent_at": message.sent_at,
            "preview": _preview_text(message.body),
        }

    def _copy_state(self) -> LeaseMailState:
        return LeaseMailState.model_validate(self.config.model_dump())

    def _install(self, candidate: LeaseMailState) -> Optional[dict]:
        try:
            validated = LeaseMailState.model_validate(candidate.model_dump())
        except ValidationError as exc:
            first = exc.errors()[0]
            location = ".".join(str(part) for part in first.get("loc", ())) or "state"
            return self._error(
                500,
                "state_validation_failed",
                "The composed record could not be stored at %s: %s" % (location, first.get("msg", "invalid value")),
            )
        self.config = validated
        return None

    @staticmethod
    def _alloc_thread_id(state: LeaseMailState) -> str:
        taken = set(state.threads)
        number = state.thread_seq
        for thread_id in taken:
            if thread_id.startswith(THREAD_PREFIX):
                tail = thread_id[len(THREAD_PREFIX):]
                if tail.isdigit():
                    number = max(number, int(tail))
        while True:
            number += 1
            candidate_id = "%s%06d" % (THREAD_PREFIX, number)
            if candidate_id not in taken:
                state.thread_seq = number
                return candidate_id

    @staticmethod
    def _alloc_message_id(state: LeaseMailState) -> tuple:
        taken = set(state.messages)
        number = state.message_seq
        for message_id in taken:
            if message_id.startswith(MESSAGE_PREFIX):
                tail = message_id[len(MESSAGE_PREFIX):]
                if tail.isdigit():
                    number = max(number, int(tail))
        for message in state.messages.values():
            number = max(number, message.seq)
        while True:
            number += 1
            candidate_id = "%s%06d" % (MESSAGE_PREFIX, number)
            if candidate_id not in taken:
                state.message_seq = number
                return candidate_id, number

    def _validate_recipient_list(self, raw, field_name: str, required: bool) -> tuple:
        if raw is None:
            if required:
                return (
                    self._error(
                        400,
                        "invalid_recipient",
                        "%s must contain at least one recipient object with an address." % field_name,
                        field_name,
                    ),
                    None,
                )
            return None, []
        if not isinstance(raw, list):
            return (
                self._error(
                    400,
                    "invalid_recipient",
                    "%s must be an array of recipient objects shaped {address, display_name?}." % field_name,
                    field_name,
                ),
                None,
            )
        if required and not raw:
            return (
                self._error(
                    400,
                    "invalid_recipient",
                    "%s must contain at least one recipient object with an address." % field_name,
                    field_name,
                ),
                None,
            )
        validated = []
        for index, item in enumerate(raw):
            position = "%s[%d]" % (field_name, index)
            if not isinstance(item, dict):
                return (
                    self._error(
                        400,
                        "invalid_recipient",
                        "%s must be an object shaped {address, display_name?}." % position,
                        position,
                    ),
                    None,
                )
            unexpected = sorted(set(item.keys()) - {"address", "display_name"})
            if unexpected:
                return (
                    self._error(
                        400,
                        "invalid_recipient",
                        "%s has unsupported key(s) %s; accepted keys are address and display_name."
                        % (position, ", ".join(unexpected)),
                        position,
                    ),
                    None,
                )
            if "address" not in item:
                return (
                    self._error(400, "invalid_recipient", "%s is missing the address key." % position, position),
                    None,
                )
            address = item.get("address")
            if not _valid_addr_spec(address):
                return (
                    self._error(
                        400,
                        "invalid_recipient",
                        "%s.address is not a syntactically valid email address." % position,
                        "%s.address" % position,
                    ),
                    None,
                )
            display_name = item.get("display_name")
            if display_name is not None and not isinstance(display_name, str):
                return (
                    self._error(
                        400,
                        "invalid_recipient",
                        "%s.display_name must be a string when submitted." % position,
                        "%s.display_name" % position,
                    ),
                    None,
                )
            validated.append(MailRecipient(address=address, display_name=display_name))
        return None, validated

    def _compose(
        self,
        to_recipients,
        cc_recipients,
        bcc_recipients,
        subject,
        body,
        notice_class,
        thread_id,
        status: str,
    ) -> tuple:
        error, to_list = self._validate_recipient_list(to_recipients, "to_recipients", True)
        if error is not None:
            return error, None
        error, cc_list = self._validate_recipient_list(cc_recipients, "cc_recipients", False)
        if error is not None:
            return error, None
        error, bcc_list = self._validate_recipient_list(bcc_recipients, "bcc_recipients", False)
        if error is not None:
            return error, None

        if subject is None:
            subject_text = ""
        elif isinstance(subject, str):
            subject_text = subject
        else:
            return self._error(400, "invalid_subject", "subject must be a string when supplied.", "subject"), None

        if body is None:
            body_text = ""
        elif isinstance(body, str):
            body_text = body
        else:
            return self._error(400, "invalid_body", "body must be a string when supplied.", "body"), None

        if notice_class is None:
            stored_class = None
        elif isinstance(notice_class, str) and notice_class in NOTICE_CLASSES:
            stored_class = notice_class
        else:
            return (
                self._error(
                    400,
                    "invalid_notice_class",
                    "notice_class must be RENEWAL or COLLECTION when supplied.",
                    "notice_class",
                ),
                None,
            )

        if thread_id is not None:
            if not isinstance(thread_id, str):
                return (
                    self._error(
                        400,
                        "invalid_thread",
                        "thread_id must be a thread identifier string when supplied.",
                        "thread_id",
                    ),
                    None,
                )
            if thread_id not in self.config.threads:
                return (
                    self._error(
                        400,
                        "invalid_thread",
                        "thread_id '%s' is not a thread in this mailbox; omit thread_id to start a new thread."
                        % thread_id,
                        "thread_id",
                    ),
                    None,
                )

        candidate = self._copy_state()
        now = self._clock()
        if thread_id is None:
            active_thread = self._alloc_thread_id(candidate)
            candidate.threads[active_thread] = Thread(thread_id=active_thread, message_ids=[], created_at=now)
        else:
            active_thread = thread_id
        message_id, sequence = self._alloc_message_id(candidate)
        message = MailMessage(
            message_id=message_id,
            thread_id=active_thread,
            sender=MailSender(
                address=candidate.mailbox.address,
                display_name=candidate.mailbox.display_name,
            ),
            to_recipients=to_list,
            cc_recipients=cc_list,
            bcc_recipients=bcc_list,
            subject=subject_text,
            body=body_text,
            notice_class=stored_class,
            status=status,
            created_at=now,
            sent_at=now if status == "sent" else None,
            seq=sequence,
        )
        candidate.messages[message_id] = message
        active = candidate.threads[active_thread]
        active.message_ids = list(active.message_ids) + [message_id]

        error = self._install(candidate)
        if error is not None:
            return error, None
        return None, self._public_message(self.config.messages[message_id])

    @staticmethod
    def _filter_signature(recipient, query, notice_class, status, sent_from, sent_to) -> str:
        parts = []
        for value in (recipient, query, notice_class, status, sent_from, sent_to):
            parts.append("<none>" if value is None else str(value))
        return "|".join(parts)

    @staticmethod
    def _make_token(signature: str, offset: int) -> str:
        digest = hashlib.sha256((signature + "|" + str(offset)).encode("utf-8")).hexdigest()[:16]
        return "cursor_%d_%s" % (offset, digest)

    @staticmethod
    def _read_token(token: str, signature: str, total: int) -> Optional[int]:
        if not isinstance(token, str):
            return None
        parts = token.split("_")
        if len(parts) != 3 or parts[0] != "cursor" or not parts[1].isdigit():
            return None
        offset = int(parts[1])
        if offset <= 0 or offset > total:
            return None
        digest = hashlib.sha256((signature + "|" + str(offset)).encode("utf-8")).hexdigest()[:16]
        if parts[2] != digest:
            return None
        return offset


TOOL_CLASS = LeaseMail
