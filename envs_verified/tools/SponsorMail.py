"""SponsorMail: the sponsor communications coordinator's business mailbox.

Twin Forks Summit 2026 (event TFS26) sponsor outreach mailbox. Sent mail is stored
verbatim with a server-assigned millisecond timestamp and is never edited; drafts are
the only mutable composition surface. No contact, entitlement or contract-revision
validation is performed by this member.
"""

import base64
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - depends on the host tz database
    from zoneinfo import ZoneInfo

    LOCAL_TZ = ZoneInfo("America/Boise")
except Exception:  # pragma: no cover - fixed MDT fallback
    LOCAL_TZ = timezone(timedelta(hours=-6))

MAILBOX_ADDRESS = "sponsor-ops@twinforkssummit2026.example"
MAILBOX_DISPLAY_NAME = "Sponsor Ops"
MAILBOX_FROM = "%s <%s>" % (MAILBOX_DISPLAY_NAME, MAILBOX_ADDRESS)
MIME_TYPE = 'text/plain; charset="UTF-8"'
MESSAGE_ID_BASE = 0x18F4A2C900000000
DRAFT_ID_BASE = 0x5A000000
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

LabelId = Literal["INBOX", "SENT", "DRAFT", "TRASH", "SPAM", "UNREAD", "STARRED", "IMPORTANT"]
SYSTEM_LABELS: List[str] = ["INBOX", "SENT", "DRAFT", "TRASH", "SPAM", "UNREAD", "STARRED", "IMPORTANT"]
COMMITTED_LABELS: List[str] = ["SENT", "INBOX"]


# --------------------------------------------------------------------------- models
class Recipients(BaseModel):
    """Exact caller-supplied recipient strings, display names preserved, Bcc included."""

    to: List[str] = Field(default_factory=list, description="Exact To entries as supplied.")
    cc: List[str] = Field(default_factory=list, description="Exact Cc entries as supplied.")
    bcc: List[str] = Field(default_factory=list, description="Exact Bcc entries retained, not rendered as a header.")


class Header(BaseModel):
    """One ordered payload header."""

    name: str
    value: str


class Message(BaseModel):
    """A stored email: SENT, INBOX or the DRAFT-labelled message behind a draft."""

    id: str = Field(description="Opaque mailbox-unique 16 hex character message id.")
    thread_id: str = Field(description="Conversation id.")
    label_ids: List[LabelId] = Field(description="Labels carried by the message.")
    snippet: str = Field(default="", description="First 120 characters of the body with whitespace collapsed.")
    history_id: str = Field(description="Mailbox history value assigned when stored or last replaced.")
    internal_date: str = Field(description="Server timestamp in milliseconds since the Unix epoch.")
    size_estimate: int = Field(default=0, ge=0, description="Byte length of the assembled RFC 5322 message.")
    from_address: str = Field(description="Rendered From header value.")
    recipients: Recipients = Field(default_factory=Recipients)
    subject: str = Field(default="", description="Exact subject line as supplied.")
    body_text: str = Field(default="", description="Exact plain-text body as supplied.")
    headers: List[Header] = Field(default_factory=list, description="Ordered payload headers.")
    raw: str = Field(default="", description="base64url RFC 5322 message.")


class Draft(BaseModel):
    """An unsent, mutable composition identified by a draft id."""

    id: str = Field(description="Draft id of the form r- plus hex characters.")
    message_id: str = Field(description="Id of the DRAFT-labelled message holding the content.")
    thread_id: str = Field(description="Conversation the draft belongs to.")
    recipients: Recipients = Field(default_factory=Recipients)
    subject: str = Field(default="")
    body_text: str = Field(default="")
    label_ids: List[LabelId] = Field(default_factory=lambda: ["DRAFT"])
    history_id: str = Field(description="Mailbox history value assigned at the draft's creation or replacement.")


class MailboxProfile(BaseModel):
    """Authenticated sender identity and mailbox counters."""

    email_address: str = Field(default=MAILBOX_ADDRESS, description="Authenticated mailbox address.")
    display_name: str = Field(default=MAILBOX_DISPLAY_NAME, description="Sender display name.")
    messages_total: int = Field(default=4, ge=0, description="Messages stored, including the message behind a draft.")
    threads_total: int = Field(default=4, ge=0, description="Distinct conversation threads in the mailbox.")
    history_id: str = Field(default="41280", description="Monotonic mailbox history counter as a decimal string.")


# --------------------------------------------------------------------------- helpers
_ADDRESS_RE = re.compile(
    r"^\s*(?:[^<>@]*<\s*)?([A-Za-z0-9._%+\-']+)@"
    r"([A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9\-]*[A-Za-z0-9])?)+)\s*>?\s*$"
)
_SEARCH_RE = re.compile(r'(\w+:)?("[^"]*"|[^\s"]+)')


def _is_address(value: str) -> bool:
    if not isinstance(value, str):
        return False
    return _ADDRESS_RE.match(value) is not None


def _snippet(body_text: str) -> str:
    collapsed = " ".join(str(body_text).split())
    return collapsed[:120]


def _iso_to_ms(value: str) -> str:
    text = str(value).strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    delta = moment.astimezone(timezone.utc) - EPOCH
    millis = delta.days * 86400000 + delta.seconds * 1000 + delta.microseconds // 1000
    return str(millis)


def _ms_to_datetime(internal_date_ms: str) -> datetime:
    return EPOCH + timedelta(milliseconds=int(internal_date_ms))


def _date_header(internal_date_ms: str) -> str:
    return _ms_to_datetime(internal_date_ms).astimezone(LOCAL_TZ).strftime("%a, %d %b %Y %H:%M:%S %z")


def _message_id_header(message_id: str) -> str:
    return "<%s@twinforkssummit2026.example>" % message_id


def _build_headers(from_value, recipients, subject, internal_date_ms, message_id):
    headers = [Header(name="From", value=from_value)]
    if recipients.to:
        headers.append(Header(name="To", value=", ".join(recipients.to)))
    if recipients.cc:
        headers.append(Header(name="Cc", value=", ".join(recipients.cc)))
    headers.append(Header(name="Subject", value=subject))
    headers.append(Header(name="Date", value=_date_header(internal_date_ms)))
    headers.append(Header(name="Message-ID", value=_message_id_header(message_id)))
    headers.append(Header(name="MIME-Version", value="1.0"))
    headers.append(Header(name="Content-Type", value=MIME_TYPE))
    return headers


def _raw_text(headers, body_text: str) -> str:
    lines = ["%s: %s" % (header.name, header.value) for header in headers]
    return "\r\n".join(lines) + "\r\n\r\n" + body_text


def _raw_b64(headers, body_text: str) -> str:
    return base64.urlsafe_b64encode(_raw_text(headers, body_text).encode("utf-8")).decode("ascii")


def _body_b64(body_text: str) -> str:
    return base64.urlsafe_b64encode(body_text.encode("utf-8")).decode("ascii")


def _build_message(*, message_id, thread_id, label_ids, internal_date_ms, history_id,
                   from_value, recipients, subject, body_text) -> Message:
    headers = _build_headers(from_value, recipients, subject, internal_date_ms, message_id)
    return Message(
        id=message_id,
        thread_id=thread_id,
        label_ids=list(label_ids),
        snippet=_snippet(body_text),
        history_id=history_id,
        internal_date=internal_date_ms,
        size_estimate=len(_raw_text(headers, body_text).encode("utf-8")),
        from_address=from_value,
        recipients=recipients.model_copy(deep=True),
        subject=subject,
        body_text=body_text,
        headers=headers,
        raw=_raw_b64(headers, body_text),
    )


def _int_or_zero(value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def _encode_page_token(offset: int) -> str:
    return base64.urlsafe_b64encode(("offset=%d" % offset).encode("utf-8")).decode("ascii")


def _decode_page_token(token: str) -> Optional[int]:
    if not isinstance(token, str):
        return None
    try:
        padded = token.encode("ascii") + b"=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(padded).decode("utf-8")
    except Exception:
        return None
    if not raw.startswith("offset="):
        return None
    try:
        offset = int(raw.split("=", 1)[1])
    except (IndexError, ValueError):
        return None
    return offset if offset >= 0 else None


def _parse_query(query: str):
    tokens = []
    for match in _SEARCH_RE.finditer(query or ""):
        prefix = (match.group(1) or "").lower().rstrip(":")
        text = match.group(2) or ""
        if len(text) >= 2 and text.startswith('"') and text.endswith('"'):
            text = text[1:-1]
        if not text:
            continue
        tokens.append((prefix if prefix in ("subject", "to", "from") else "", text.lower()))
    return tokens


def _recipient_text(recipients: Recipients) -> str:
    return " ".join(recipients.to + recipients.cc + recipients.bcc)


def _message_matches(message: Message, tokens) -> bool:
    for field_name, needle in tokens:
        if field_name == "subject":
            haystack = message.subject
        elif field_name == "from":
            haystack = message.from_address
        elif field_name == "to":
            haystack = _recipient_text(message.recipients)
        else:
            haystack = " ".join([message.subject, message.body_text, message.from_address,
                                 _recipient_text(message.recipients)])
        if needle not in haystack.lower():
            return False
    return True


def _draft_matches(draft: Draft, tokens) -> bool:
    for field_name, needle in tokens:
        if field_name == "subject":
            haystack = draft.subject
        elif field_name == "to":
            haystack = _recipient_text(draft.recipients)
        else:
            haystack = " ".join([draft.subject, draft.body_text, _recipient_text(draft.recipients)])
        if needle not in haystack.lower():
            return False
    return True


# --------------------------------------------------------------------------- fixtures
_R3_BODY = (
    "Dear Jordan,\n\n"
    "This confirms Northwind Payments' benefits for Twin Forks Summit 2026 under contract "
    "TFS26-041-R3: one signage placement, two session slots and the sponsor ticket quota.\n\n"
    "Kind regards,\n"
    "Sponsor Ops\n"
    "Twin Forks Summit 2026"
)


def _opening_messages() -> Dict[str, Message]:
    r3_recipients = Recipients(to=["Jordan Reyes <jordan.reyes@northwindpayments.example>"])
    logistics_recipients = Recipients(to=["Bellwether Hall Ops <ops@bellwetherhall.example>"])
    decoy_inbound = Recipients(to=[MAILBOX_FROM])
    decoy_draft = Recipients(to=["Jordan Reyes <jordan.reyes@northstar-payments.example>"])

    messages = [
        _build_message(
            message_id="18e0c74b9a12ff03",
            thread_id="18e0c74b9a12ff03",
            label_ids=["SENT"],
            internal_date_ms="1784296800000",
            history_id="41271",
            from_value=MAILBOX_FROM,
            recipients=r3_recipients,
            subject="Twin Forks Summit 2026 \u2014 benefit confirmation, contract TFS26-041-R3",
            body_text=_R3_BODY,
        ),
        _build_message(
            message_id="18e0d1f4c8b30a11",
            thread_id="18e0d1f4c8b30a11",
            label_ids=["SENT"],
            internal_date_ms="1784383200000",
            history_id="41275",
            from_value=MAILBOX_FROM,
            recipients=logistics_recipients,
            subject="Twin Forks Summit 2026 load-in access \u2014 14 September",
            body_text=(
                "Hello Bellwether Hall Ops,\n\n"
                "This confirms dock and load-in access at Bellwether Hall for Twin Forks Summit 2026 "
                "load-in on 2026-09-14 at 07:00 MDT.\n\n"
                "Thank you,\nSponsor Ops\nTwin Forks Summit 2026"
            ),
        ),
        _build_message(
            message_id="18f39a77b2c014de",
            thread_id="18f39a77b2c014de",
            label_ids=["INBOX"],
            internal_date_ms="1784469600000",
            history_id="41277",
            from_value="Jordan Reyes <jordan.reyes@northstar-payments.example>",
            recipients=decoy_inbound,
            subject="Question about hospitality benefits \u2014 Twin Forks Summit 2026",
            body_text=(
                "Hi Sponsor Ops,\n\n"
                "This is Jordan Reyes at Northstar Payments (SP-3184). We are reviewing our Twin Forks "
                "Summit 2026 benefits and would like to know whether the hospitality VIP lounge naming "
                "is still available to us.\n\n"
                "Thanks,\nJordan Reyes\nNorthstar Payments"
            ),
        ),
        _build_message(
            message_id="18f4b01c77aa9e42",
            thread_id="18f4b01c77aa9e42",
            label_ids=["DRAFT"],
            internal_date_ms="1784476800000",
            history_id="41279",
            from_value=MAILBOX_FROM,
            recipients=decoy_draft,
            subject="Twin Forks Summit 2026 \u2014 benefit confirmation, contract TFS26-041-R3",
            body_text=_R3_BODY,
        ),
    ]
    return {message.id: message for message in messages}


def _opening_drafts() -> Dict[str, Draft]:
    stale = Draft(
        id="r-4f81c0",
        message_id="18f4b01c77aa9e42",
        thread_id="18f4b01c77aa9e42",
        recipients=Recipients(to=["Jordan Reyes <jordan.reyes@northstar-payments.example>"]),
        subject="Twin Forks Summit 2026 \u2014 benefit confirmation, contract TFS26-041-R3",
        body_text=_R3_BODY,
        label_ids=["DRAFT"],
        history_id="41279",
    )
    return {stale.id: stale}


# --------------------------------------------------------------------------- state
class SponsorMailState(BaseModel):
    """Complete SponsorMail mailbox state; an empty dict yields the opening world."""

    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Authoritative mailbox clock.")
    profile: MailboxProfile = Field(default_factory=MailboxProfile)
    messages: Dict[str, Message] = Field(default_factory=_opening_messages)
    drafts: Dict[str, Draft] = Field(default_factory=_opening_drafts)
    message_seq: int = Field(default=0, ge=0)
    draft_seq: int = Field(default=0, ge=0)


DATABASE_SCHEMA = [Recipients, Header, Message, Draft, MailboxProfile, SponsorMailState]


AUTHORING_POLICY = {
    "seed": ["/profile/email_address", "/profile/display_name", "/messages", "/drafts"],
    "advance": ["/messages"],
    "protected": ["/current_time", "/profile/messages_total", "/profile/threads_total", "/profile/history_id"],
    "collections": {
        "/messages": {"key": "id", "counter": "/message_seq"},
        "/drafts": {"key": "id", "counter": "/draft_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of the mailbox."""
    messages = after.get("messages") or {}
    drafts = after.get("drafts") or {}
    previous = (before or {}).get("messages") or {}

    for key, row in messages.items():
        if row.get("id") != key:
            raise ValueError(
                "messages[%r].id is %r; a message row must be keyed by its own id (accepted: %r)"
                % (key, row.get("id"), key)
            )
    for key, row in drafts.items():
        if row.get("id") != key:
            raise ValueError(
                "drafts[%r].id is %r; a draft row must be keyed by its own id (accepted: %r)"
                % (key, row.get("id"), key)
            )
        target = messages.get(row.get("message_id"))
        if target is None:
            raise ValueError(
                "drafts[%r].message_id %r does not resolve to a stored message; accepted values are ids in /messages"
                % (key, row.get("message_id"))
            )
        if "DRAFT" not in (target.get("label_ids") or []):
            raise ValueError(
                "drafts[%r].message_id %r must carry the DRAFT label; accepted label_ids for that message: ['DRAFT']"
                % (key, row.get("message_id"))
            )
        if target.get("subject") != row.get("subject") or target.get("body_text") != row.get("body_text"):
            raise ValueError(
                "drafts[%r].subject/body_text must equal the DRAFT message %r content"
                % (key, row.get("message_id"))
            )

    for message_id, old in previous.items():
        labels = old.get("label_ids") or []
        if not any(label in COMMITTED_LABELS for label in labels):
            continue
        new = messages.get(message_id)
        if new is None:
            raise ValueError(
                "messages[%r] is committed history (%s) and cannot be removed" % (message_id, labels[0])
            )
        for field_name in ("subject", "body_text", "internal_date", "recipients", "headers", "raw", "label_ids"):
            if old.get(field_name) != new.get(field_name):
                raise ValueError(
                    "messages[%r].%s is immutable committed history; accepted value: %r"
                    % (message_id, field_name, old.get(field_name))
                )


# --------------------------------------------------------------------------- environment
class SponsorMail:
    """Sponsor communications mailbox for Twin Forks Summit 2026 sponsor outreach."""

    def __init__(self, config: dict) -> None:
        self.config = SponsorMailState(**config)

    # ------------------------------------------------------------------ internals
    @staticmethod
    def _error(code: int, message: str, field: Optional[str] = None, reason: str = "invalidArgument") -> dict:
        status = {400: "INVALID_ARGUMENT", 404: "NOT_FOUND"}.get(code, "INTERNAL")
        body = {"code": code, "message": message, "status": status}
        if field:
            body["errors"] = [{"field": field, "reason": reason, "message": message}]
        return {"error": body}

    @staticmethod
    def _string_list(value, field_name):
        if value is None:
            return [], None
        if not isinstance(value, list):
            return None, SponsorMail._error(400, "%s must be an array of strings." % field_name, field_name)
        out = []
        for item in value:
            if not isinstance(item, str):
                return None, SponsorMail._error(400, "%s must contain only strings." % field_name, field_name)
            out.append(item)
        return out, None

    @staticmethod
    def _string(value, field_name, default=""):
        if value is None:
            return default, None
        if not isinstance(value, str):
            return None, SponsorMail._error(400, "%s must be a string." % field_name, field_name)
        return value, None

    def _now_ms(self) -> str:
        return _iso_to_ms(self.config.current_time)

    @staticmethod
    def _next_history(state: SponsorMailState) -> str:
        try:
            current = int(state.profile.history_id)
        except (TypeError, ValueError):
            current = 0
        state.profile.history_id = str(current + 1)
        return state.profile.history_id

    @staticmethod
    def _sync_counts(state: SponsorMailState) -> None:
        state.profile.messages_total = len(state.messages)
        state.profile.threads_total = len([1 for thread in {m.thread_id for m in state.messages.values()}])

    @staticmethod
    def _thread_ids(state: SponsorMailState):
        return {message.thread_id for message in state.messages.values()}

    @staticmethod
    def _alloc_message_id(state: SponsorMailState) -> str:
        taken = set(state.messages.keys()) | {draft.message_id for draft in state.drafts.values()}
        seq = state.message_seq
        while True:
            seq += 1
            candidate = "%016x" % (MESSAGE_ID_BASE + seq)
            if candidate not in taken:
                break
        state.message_seq = seq
        return candidate

    @staticmethod
    def _alloc_draft_id(state: SponsorMailState) -> str:
        taken = set(state.drafts.keys())
        seq = state.draft_seq
        while True:
            seq += 1
            candidate = "r-%08x" % (DRAFT_ID_BASE + seq)
            if candidate not in taken:
                break
        state.draft_seq = seq
        return candidate

    def _commit(self, candidate: SponsorMailState) -> SponsorMailState:
        validated = SponsorMailState.model_validate(candidate.model_dump())
        self.config = validated
        return validated

    @staticmethod
    def _payload(message: Message, headers, include_body: bool) -> dict:
        payload = {
            "partId": "",
            "mimeType": MIME_TYPE,
            "headers": [{"name": header.name, "value": header.value} for header in headers],
        }
        if include_body:
            payload["body"] = {"size": len(message.body_text.encode("utf-8")), "data": _body_b64(message.body_text)}
        return payload

    @classmethod
    def _serialize_message(cls, message: Message, fmt: str = "full", metadata_headers=None) -> dict:
        out = {"id": message.id, "threadId": message.thread_id, "labelIds": list(message.label_ids)}
        if fmt == "minimal":
            return out
        out["snippet"] = message.snippet
        out["historyId"] = message.history_id
        out["internalDate"] = message.internal_date
        out["sizeEstimate"] = message.size_estimate
        if fmt == "metadata":
            wanted = [str(name).lower() for name in (metadata_headers or [])]
            selected = [header for header in message.headers if header.name.lower() in wanted] if wanted else []
            out["payload"] = cls._payload(message, selected, False)
            return out
        if fmt == "raw":
            out["raw"] = message.raw
            return out
        out["from"] = message.from_address
        out["recipients"] = {
            "to": list(message.recipients.to),
            "cc": list(message.recipients.cc),
            "bcc": list(message.recipients.bcc),
        }
        out["subject"] = message.subject
        out["bodyText"] = message.body_text
        out["payload"] = cls._payload(message, message.headers, True)
        return out

    @staticmethod
    def _serialize_draft_ref(draft: Draft) -> dict:
        return {
            "id": draft.id,
            "message": {"id": draft.message_id, "threadId": draft.thread_id, "labelIds": list(draft.label_ids)},
        }

    # ------------------------------------------------------------------ tools
    @tool
    def get_profile(self) -> dict:
        """Return the authenticated mailbox profile and counters.

        Establishes the From identity quoted in sponsor outreach and the mailbox counters used to
        verify that a send stored a new message. Counters are recomputed from the stored messages,
        so the message behind an unsent draft is counted exactly once.

        Returns:
            dict: status 200 with profile holding emailAddress, messagesTotal, threadsTotal and
            historyId; this call never changes state.
        """
        profile = self.config.profile
        return {
            "status": 200,
            "profile": {
                "emailAddress": profile.email_address,
                "messagesTotal": len(self.config.messages),
                "threadsTotal": len([1 for thread in {m.thread_id for m in self.config.messages.values()}]),
                "historyId": profile.history_id,
            },
        }

    @tool
    def send_message(
        self,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: Optional[str] = None,
        body: Optional[str] = None,
        thread_id: Optional[str] = None,
    ) -> dict:
        """Send a freely composed email and store it verbatim as a SENT message.

        Only message syntax is checked: at least one recipient across to/cc/bcc must be
        address-shaped. Decoy, unknown or duplicate addresses and subjects or bodies that omit
        Twin Forks Summit 2026 or contract TFS26-041-R4 are accepted unchanged; nothing is
        corrected, deduplicated or validated against contacts or contract rights.

        Args:
            to: Exact To recipients as strings, local@domain or Display Name <local@domain>;
                stored verbatim.
            cc: Exact Cc recipients, same forms as to; rendered into the Cc header.
            bcc: Exact Bcc recipients, same forms as to; retained in the stored recipients
                but not rendered as a header.
            subject: Exact subject line, stored without validation; may be empty.
            body: Exact plain-text body, stored without validation; may be empty.
            thread_id: Existing threadId from a prior get_message, to append to that
                conversation instead of a new thread.

        Returns:
            dict: status 200 with message (id, threadId, labelIds, internalDate, recipients,
            subject, bodyText, payload). Cite message.id downstream.
        """
        to_list, err = self._string_list(to, "to")
        if err:
            return err
        cc_list, err = self._string_list(cc, "cc")
        if err:
            return err
        bcc_list, err = self._string_list(bcc, "bcc")
        if err:
            return err
        subject_text, err = self._string(subject, "subject")
        if err:
            return err
        body_text, err = self._string(body, "body")
        if err:
            return err
        thread_value, err = self._string(thread_id, "thread_id", "")
        if err:
            return err

        if not any(_is_address(entry) for entry in (to_list + cc_list + bcc_list)):
            return self._error(
                400,
                "At least one recipient must be a syntactically valid address.",
                "to",
            )

        candidate = self.config.model_copy(deep=True)
        if thread_value:
            if thread_value not in self._thread_ids(candidate):
                return self._error(
                    404,
                    "Requested entity was not found: no thread with id %r." % thread_value,
                    "thread_id",
                    "notFound",
                )

        message_id = self._alloc_message_id(candidate)
        thread = thread_value or message_id
        history_id = self._next_history(candidate)
        message = _build_message(
            message_id=message_id,
            thread_id=thread,
            label_ids=["SENT"],
            internal_date_ms=self._now_ms(),
            history_id=history_id,
            from_value=MAILBOX_FROM,
            recipients=Recipients(to=list(to_list), cc=list(cc_list), bcc=list(bcc_list)),
            subject=subject_text,
            body_text=body_text,
        )
        candidate.messages[message_id] = message
        self._sync_counts(candidate)
        payload = self._serialize_message(message, "full")
        self._commit(candidate)
        return {"status": 200, "message": payload}

    @tool
    def get_message(
        self,
        message_id: str,
        format: Literal["full", "metadata", "minimal", "raw"] = "full",
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read one stored message back by message id.

        Reads a SENT message, the seeded INBOX enquiry or the DRAFT-labelled message of a draft
        (never a draft id). Only format=full proves exact recipients and exact body text;
        minimal proves neither and metadata proves only the requested headers.

        Args:
            message_id: Message id from send_message, send_draft, list_messages, list_drafts or
                a draft's nested message.
            format: Read depth: full (default: recipients, bodyText, payload), metadata
                (requested headers only), minimal (ids and labels only), raw (base64url RFC 5322).
            metadata_headers: Header names returned when format=metadata, e.g. ["To", "Cc",
                "Subject", "Date"]; matched case-insensitively, empty when omitted.

        Returns:
            dict: status 200 with message in the requested depth; no state changes.
        """
        if not isinstance(message_id, str):
            return self._error(400, "message_id must be a string.", "message_id")
        if not isinstance(format, str) or format not in ("full", "metadata", "minimal", "raw"):
            return self._error(400, "format must be one of full, metadata, minimal, raw.", "format")
        header_list = []
        if metadata_headers is not None:
            header_list, err = self._string_list(metadata_headers, "metadata_headers")
            if err:
                return err
        message = self.config.messages.get(message_id)
        if message is None:
            return self._error(
                404,
                "Requested entity was not found: no message with id %r." % message_id,
                "message_id",
                "notFound",
            )
        return {"status": 200, "message": self._serialize_message(message, format, header_list)}

    @tool
    def list_messages(
        self,
        label_ids: Optional[List[LabelId]] = None,
        q: Optional[str] = None,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """List stored message ids, newest server timestamp first.

        Returns ids only, so a discovered id must be re-read with get_message before it is
        trusted as evidence of recipients or content.

        Args:
            label_ids: Labels that must all be present, from INBOX, SENT, DRAFT, TRASH, SPAM,
                UNREAD, STARRED, IMPORTANT; e.g. ["SENT"] for outbound history.
            q: Search text matched against subject, body, From and recipient strings;
                case-insensitive AND with quoted phrases and subject:, to:, from: prefixes.
            max_results: Page size, 1 to 500; defaults to 100.
            page_token: nextPageToken from the previous list_messages response.

        Returns:
            dict: status 200 with messages [{id, threadId}], nextPageToken for the next page or
            null, and resultSizeEstimate for all matches in the mailbox.
        """
        labels, err = self._string_list(label_ids, "label_ids")
        if err:
            return err
        for label in labels:
            if label not in SYSTEM_LABELS:
                return self._error(
                    400,
                    "Unknown label id %r; accepted labels: %s." % (label, ", ".join(SYSTEM_LABELS)),
                    "label_ids",
                )
        query, err = self._string(q, "q")
        if err:
            return err
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return self._error(400, "max_results must be an integer between 1 and 500.", "max_results")
        if max_results < 1:
            return self._error(400, "max_results must be an integer between 1 and 500.", "max_results")
        limit = min(max_results, 500)
        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str):
                return self._error(400, "page_token must be a string.", "page_token")
            decoded = _decode_page_token(page_token)
            if decoded is None:
                return self._error(400, "Invalid page token.", "page_token")
            offset = decoded

        tokens = _parse_query(query)
        matches = []
        for message in self.config.messages.values():
            if labels and not all(label in message.label_ids for label in labels):
                continue
            if tokens and not _message_matches(message, tokens):
                continue
            matches.append(message)
        matches.sort(key=lambda item: (_int_or_zero(item.internal_date), item.id), reverse=True)
        page = matches[offset:offset + limit]
        next_token = _encode_page_token(offset + limit) if offset + limit < len(matches) else None
        return {
            "status": 200,
            "messages": [{"id": message.id, "threadId": message.thread_id} for message in page],
            "nextPageToken": next_token,
            "resultSizeEstimate": len(matches),
        }

    @tool
    def list_drafts(
        self,
        q: Optional[str] = None,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """List unsent drafts, newest first, without returning their content.

        Surfaces the draft ids that update_draft and send_draft require and the nested message
        ids that get_message reads; draft ids and message ids are not interchangeable.

        Args:
            q: Search text matched case-insensitively against the draft's subject, body and
                recipient strings, e.g. TFS26-041-R3; omit for all drafts.
            max_results: Page size, 1 to 500; defaults to 100.
            page_token: nextPageToken from the previous list_drafts response.

        Returns:
            dict: status 200 with drafts [{id, message:{id, threadId}}], nextPageToken or null,
            and resultSizeEstimate for all matching drafts.
        """
        query, err = self._string(q, "q")
        if err:
            return err
        if isinstance(max_results, bool) or not isinstance(max_results, int) or max_results < 1:
            return self._error(400, "max_results must be an integer between 1 and 500.", "max_results")
        limit = min(max_results, 500)
        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str):
                return self._error(400, "page_token must be a string.", "page_token")
            decoded = _decode_page_token(page_token)
            if decoded is None:
                return self._error(400, "Invalid page token.", "page_token")
            offset = decoded

        tokens = _parse_query(query)
        matches = [draft for draft in self.config.drafts.values() if not tokens or _draft_matches(draft, tokens)]
        matches.sort(
            key=lambda item: (
                _int_or_zero(getattr(self.config.messages.get(item.message_id), "internal_date", "0")),
                item.message_id,
            ),
            reverse=True,
        )
        page = matches[offset:offset + limit]
        next_token = _encode_page_token(offset + limit) if offset + limit < len(matches) else None
        return {
            "status": 200,
            "drafts": [self._serialize_draft_ref(draft) for draft in page],
            "nextPageToken": next_token,
            "resultSizeEstimate": len(matches),
        }

    @tool
    def create_draft(
        self,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: Optional[str] = None,
        body: Optional[str] = None,
        thread_id: Optional[str] = None,
    ) -> dict:
        """Save an unsent, mutable email without sending it.

        No recipient is required and address syntax is not checked, so a typo or decoy address
        can be saved and corrected later; subject and body may be empty and no event name,
        sponsor key or contract revision is required.

        Args:
            to: Exact To recipients stored verbatim, including malformed or decoy strings.
            cc: Exact Cc recipients stored verbatim.
            bcc: Exact Bcc recipients stored verbatim.
            subject: Exact subject stored without validation; may be empty.
            body: Exact plain-text body stored without validation; may be empty.
            thread_id: Existing threadId from get_message, to attach the draft to that
                conversation.

        Returns:
            dict: status 200 with draft {id, message:{id, threadId, labelIds}}; the draft id is
            the mutation key and the nested message id reads the content.
        """
        return self._compose_draft(None, to, cc, bcc, subject, body, thread_id)

    def _compose_draft(self, draft_id, to, cc, bcc, subject, body, thread_id):
        to_list, err = self._string_list(to, "to")
        if err:
            return err
        cc_list, err = self._string_list(cc, "cc")
        if err:
            return err
        bcc_list, err = self._string_list(bcc, "bcc")
        if err:
            return err
        subject_text, err = self._string(subject, "subject")
        if err:
            return err
        body_text, err = self._string(body, "body")
        if err:
            return err
        thread_value, err = self._string(thread_id, "thread_id", "")
        if err:
            return err

        candidate = self.config.model_copy(deep=True)
        existing = None
        if draft_id is None:
            new_draft_id = self._alloc_draft_id(candidate)
        else:
            existing = candidate.drafts.get(draft_id)
            if existing is None:
                return self._error(
                    404,
                    "Requested entity was not found: no draft with id %r." % draft_id,
                    "draft_id",
                    "notFound",
                )
            new_draft_id = existing.id

        if existing is not None:
            thread = existing.thread_id
        elif thread_value:
            if thread_value not in self._thread_ids(candidate):
                return self._error(
                    404,
                    "Requested entity was not found: no thread with id %r." % thread_value,
                    "thread_id",
                    "notFound",
                )
            thread = thread_value
        else:
            thread = ""

        message_id = self._alloc_message_id(candidate)
        if not thread:
            thread = message_id
        history_id = self._next_history(candidate)
        recipients = Recipients(to=list(to_list), cc=list(cc_list), bcc=list(bcc_list))
        message = _build_message(
            message_id=message_id,
            thread_id=thread,
            label_ids=["DRAFT"],
            internal_date_ms=self._now_ms(),
            history_id=history_id,
            from_value=MAILBOX_FROM,
            recipients=recipients,
            subject=subject_text,
            body_text=body_text,
        )
        if existing is not None:
            candidate.messages.pop(existing.message_id, None)
        candidate.messages[message_id] = message
        candidate.drafts[new_draft_id] = Draft(
            id=new_draft_id,
            message_id=message_id,
            thread_id=thread,
            recipients=recipients.model_copy(deep=True),
            subject=subject_text,
            body_text=body_text,
            label_ids=["DRAFT"],
            history_id=history_id,
        )
        self._sync_counts(candidate)
        payload = self._serialize_draft_ref(candidate.drafts[new_draft_id])
        self._commit(candidate)
        return {"status": 200, "draft": payload}

    @tool
    def update_draft(
        self,
        draft_id: str,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: Optional[str] = None,
        body: Optional[str] = None,
    ) -> dict:
        """Replace an unsent draft wholesale without sending it.

        Full replacement, not a merge: omitted recipients become empty and an omitted subject or
        body becomes an empty string, so read the draft first via get_message because the prior
        content is not returned. The draft keeps its draft id and thread but may receive a new
        message id; the previous message id stops resolving.

        Args:
            draft_id: Draft id r-... from create_draft or list_drafts.
            to: Replacement To recipients, stored verbatim; omit to clear all To recipients.
            cc: Replacement Cc recipients, stored verbatim; omit to clear Cc.
            bcc: Replacement Bcc recipients, stored verbatim; omit to clear Bcc.
            subject: Replacement subject line, stored unvalidated; omit to make it empty.
            body: Replacement plain-text body, stored unvalidated; omit to make it empty.

        Returns:
            dict: status 200 with draft {id, message:{id, threadId, labelIds}}; nothing is sent
            and the mailbox message count is unchanged.
        """
        if not isinstance(draft_id, str):
            return self._error(400, "draft_id must be a string.", "draft_id")
        return self._compose_draft(draft_id, to, cc, bcc, subject, body, None)

    @tool
    def send_draft(self, draft_id: str) -> dict:
        """Send an existing draft and return the durable SENT message id.

        The draft's current content must contain at least one address-shaped recipient; nothing
        else about the content is checked. On success the draft and its DRAFT-labelled message
        are removed and a fresh message id is returned; only that id may be cited downstream.

        Args:
            draft_id: Draft id r-... from list_drafts, create_draft or update_draft.

        Returns:
            dict: status 200 with message (id, threadId, labelIds, internalDate, recipients,
            subject, bodyText, payload); cite message.id in the timetable and channel post.
        """
        if not isinstance(draft_id, str):
            return self._error(400, "draft_id must be a string.", "draft_id")
        candidate = self.config.model_copy(deep=True)
        draft = candidate.drafts.get(draft_id)
        if draft is None:
            return self._error(
                404,
                "Requested entity was not found: no draft with id %r." % draft_id,
                "draft_id",
                "notFound",
            )
        entries = draft.recipients.to + draft.recipients.cc + draft.recipients.bcc
        if not any(_is_address(entry) for entry in entries):
            return self._error(
                400,
                "Draft has no syntactically valid recipient; the draft was not sent.",
                "draft_id",
            )

        message_id = self._alloc_message_id(candidate)
        history_id = self._next_history(candidate)
        message = _build_message(
            message_id=message_id,
            thread_id=draft.thread_id,
            label_ids=["SENT"],
            internal_date_ms=self._now_ms(),
            history_id=history_id,
            from_value=MAILBOX_FROM,
            recipients=draft.recipients.model_copy(deep=True),
            subject=draft.subject,
            body_text=draft.body_text,
        )
        candidate.messages.pop(draft.message_id, None)
        candidate.messages[message_id] = message
        candidate.drafts.pop(draft_id, None)
        self._sync_counts(candidate)
        payload = self._serialize_message(message, "full")
        self._commit(candidate)
        return {"status": 200, "message": payload}


TOOL_CLASS = SponsorMail
