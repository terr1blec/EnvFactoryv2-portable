"""GrantFinanceMail: Northbridge Research Institute OSP finance correspondence store.

A Gmail-style mailbox simulator. It stores inbound claim correspondence and the exact
records of what was sent; it performs no business validation of references, recipients
or content.
"""

import base64
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # zoneinfo needs a tz database; fall back to a fixed US Eastern offset.
    from zoneinfo import ZoneInfo

    _EASTERN = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover
    _EASTERN = None

OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
OPENING_INTERNAL_DATE = "1784556000000"
FROM_ADDRESS = "grantfinance@northbridge.example"
FROM_NAME = "Rina Patel"
FROM_VALUE = FROM_NAME + " <" + FROM_ADDRESS + ">"
MESSAGE_ID_DOMAIN = "northbridge.example"
OSP_ADDRESS = "OSP Finance <" + FROM_ADDRESS + ">"

SYSTEM_LABEL_IDS = [
    "INBOX",
    "SENT",
    "DRAFT",
    "UNREAD",
    "STARRED",
    "IMPORTANT",
    "SPAM",
    "TRASH",
]
FORMATS = ("full", "metadata", "minimal", "raw")

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_MONTH_NAMES = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]

_ADDR_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+@"
    r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$"
)
_DISPLAY_RE = re.compile(r"^\s*([^<>]*?)\s*<([^<>]+)>\s*$")

_QUERY_TOKEN_RE = re.compile(
    r'(?:(?P<field>subject|from|to):(?:"(?P<qtext>[^"]*)"|(?P<ftext>[^\s"]+))'
    r'|"(?P<phrase>[^"]*)"'
    r"|(?P<bare>[^\s\"]+))",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------- helpers
def _error(code: int, message: str, reason: str = "invalid", status: str = "INVALID_ARGUMENT") -> Dict[str, Any]:
    """Build the Google-style error envelope used for every refusal."""
    return {
        "error": {
            "code": code,
            "message": message,
            "errors": [{"message": message, "domain": "global", "reason": reason}],
            "status": status,
        }
    }


def _not_found() -> Dict[str, Any]:
    return _error(404, "Requested entity was not found.", "notFound", "NOT_FOUND")


def _b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


def _make_snippet(body: str, limit: int = 120) -> str:
    flattened = " ".join((body or "").split())
    if len(flattened) <= limit:
        return flattened
    return flattened[:limit].rstrip() + "..."


def _raw_text(headers: List["MailHeader"], body: str) -> str:
    lines = [h.name + ": " + h.value for h in headers]
    lines.append('MIME-Version: 1.0')
    lines.append('Content-Type: text/plain; charset="UTF-8"')
    return "\n".join(lines) + "\n\n" + (body or "")


def _localize(moment: datetime) -> datetime:
    if _EASTERN is not None:
        try:
            return moment.astimezone(_EASTERN)
        except Exception:  # pragma: no cover
            pass
    offset = -4 if 3 <= moment.month <= 10 else -5
    return moment.astimezone(timezone(timedelta(hours=offset)))


def _rfc2822(local: datetime) -> str:
    offset = local.utcoffset() or timedelta(0)
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return "%s, %02d %s %04d %02d:%02d:%02d %s%02d%02d" % (
        _DAY_NAMES[local.weekday()],
        local.day,
        _MONTH_NAMES[local.month - 1],
        local.year,
        local.hour,
        local.minute,
        local.second,
        sign,
        total // 3600,
        (total % 3600) // 60,
    )


def _clock(value: str) -> Tuple[str, str]:
    """Return (RFC 2822 Date header text, epoch-milliseconds string) for an ISO instant."""
    text = (value or "").strip()
    try:
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        moment = datetime.fromisoformat(OPENING_INSTANT)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    utc = moment.astimezone(timezone.utc)
    delta = utc - _EPOCH
    millis = (delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000
    return _rfc2822(_localize(utc)), str(millis)


def _is_valid_address(value: str) -> bool:
    text = (value or "").strip()
    if not text:
        return False
    display = _DISPLAY_RE.match(text)
    if display:
        return bool(_ADDR_RE.match(display.group(2).strip()))
    return bool(_ADDR_RE.match(text))


def _parse_query(q: str) -> List[Tuple[Optional[str], str]]:
    terms: List[Tuple[Optional[str], str]] = []
    for match in _QUERY_TOKEN_RE.finditer(q or ""):
        if match.group("field"):
            field = match.group("field").lower()
            text = match.group("qtext")
            if text is None:
                text = match.group("ftext") or ""
        elif match.group("phrase") is not None:
            field = None
            text = match.group("phrase")
        else:
            field = None
            text = match.group("bare") or ""
        if text:
            terms.append((field, text))
    return terms


def _header_value(message: "Message", name: str) -> str:
    wanted = name.lower()
    for header in message.headers:
        if header.name.lower() == wanted:
            return header.value
    return ""


def _message_matches(message: "Message", terms: List[Tuple[Optional[str], str]]) -> bool:
    from_value = _header_value(message, "From")
    to_value = " ".join(
        [
            _header_value(message, "To"),
            _header_value(message, "Cc"),
            _header_value(message, "Bcc"),
        ]
    )
    subject_value = _header_value(message, "Subject")
    all_value = " ".join([from_value, to_value, subject_value, message.body_text])
    for field, text in terms:
        needle = text.lower()
        if field == "from":
            haystack = from_value
        elif field == "to":
            haystack = to_value
        elif field == "subject":
            haystack = subject_value
        else:
            haystack = all_value
        if needle not in haystack.lower():
            return False
    return True


def _internal_ms(message: "Message") -> int:
    try:
        return int(message.internal_date)
    except (TypeError, ValueError):
        return 0


# ---------------------------------------------------------------------------- models
class Mailbox(BaseModel):
    """The single fixed OSP finance account that owns every message and draft."""

    user_id: str = Field(default="me", description="Always 'me'; the fixed addressing key.")
    email_address: str = Field(default=FROM_ADDRESS, description="From address for created messages.")
    display_name: str = Field(default=FROM_NAME, description="From display name for created messages.")
    time_zone: str = Field(default="America/New_York", description="Zone used to render server timestamps as business dates.")


class MailHeader(BaseModel):
    """One ordered header name/value pair inside a message payload."""

    name: str = Field(description="Header name, e.g. From, To, Cc, Bcc, Subject, Date, Message-ID.")
    value: str = Field(description="Header value exactly as stored.")


LabelId = Literal["INBOX", "SENT", "DRAFT", "UNREAD", "STARRED", "IMPORTANT", "SPAM", "TRASH"]


class Message(BaseModel):
    """Immutable mailed record: the evidence of what was received or sent."""

    id: str = Field(description="Opaque immutable message identifier.")
    thread_id: str = Field(description="Identifier of the conversation this message belongs to.")
    label_ids: List[LabelId] = Field(default_factory=list, description="System label ids carried by the message.")
    snippet: str = Field(default="", description="Server-truncated preview; not proof of body text.")
    history_id: str = Field(description="Opaque monotonically increasing mailbox counter.")
    internal_date: str = Field(description="Server-assigned epoch milliseconds as a string.")
    size_estimate: int = Field(default=0, ge=0, description="Approximate message size in bytes.")
    headers: List[MailHeader] = Field(default_factory=list, description="Ordered message headers.")
    body_text: str = Field(default="", description="Decoded plain-text body; the only proof of body content.")


class Thread(BaseModel):
    """Gmail-style conversation grouping of messages."""

    id: str = Field(description="Opaque thread identifier.")
    history_id: str = Field(description="Opaque mailbox counter for the thread.")


class Draft(BaseModel):
    """A stored, undelivered staged message."""

    id: str = Field(description="Opaque draft identifier.")
    message_id: str = Field(description="Identifier of the staged DRAFT message.")
    thread_id: str = Field(description="Thread the staged message belongs to.")


def _make_message(
    message_id: str,
    thread_id: str,
    label_ids: List[str],
    from_value: str,
    to_value: str,
    subject: str,
    body: str,
    date_header: str,
    internal_date: str,
    history_id: str,
    cc_value: str = "",
    bcc_value: str = "",
    message_id_header: Optional[str] = None,
) -> Message:
    headers = [
        MailHeader(name="From", value=from_value),
        MailHeader(name="To", value=to_value),
    ]
    if cc_value:
        headers.append(MailHeader(name="Cc", value=cc_value))
    if bcc_value:
        headers.append(MailHeader(name="Bcc", value=bcc_value))
    headers.append(MailHeader(name="Subject", value=subject))
    headers.append(MailHeader(name="Date", value=date_header))
    headers.append(
        MailHeader(
            name="Message-ID",
            value=message_id_header or "<" + message_id + "@" + MESSAGE_ID_DOMAIN + ">",
        )
    )
    raw = _raw_text(headers, body)
    return Message(
        id=message_id,
        thread_id=thread_id,
        label_ids=list(label_ids),
        snippet=_make_snippet(body),
        history_id=history_id,
        internal_date=internal_date,
        size_estimate=len(raw.encode("utf-8")),
        headers=headers,
        body_text=body,
    )


_PACKET_BODY = (
    "Hi Rina,\n\n"
    "The June 2026 expense packet for Dr. Maya Chen (Materials Science) is ready for "
    "reconciliation under award AF-2026-0417 from the Alder Science Foundation. "
    "Claim reference: EXP-2026-06-014.\n\n"
    "The expenses are dated June 1 through June 30, 2026, and the claim total is "
    "USD 2,773.00. I have uploaded the receipts to the verification queue; please pull "
    "the invoice records against the claim reference above.\n\n"
    "Let me know if you need anything else before the July 24 reconciliation.\n\n"
    "Thanks,\nJordan Ellis\nLab Manager, Materials Science\nNorthbridge Research Institute"
)

_LOOKALIKE_BODY = (
    "Hello,\n\n"
    "I've uploaded the supporting documents for the June packet. Please confirm receipt.\n\n"
    "\u2014 J. Ellis"
)

_CONTRACTOR_BODY = (
    "Hi,\n\n"
    "Attaching the May expense packet for claim EXP-2026-05-021 covering May 1 through "
    "May 31, 2026; the claim total is USD 1,908.44. Please let me know once it is "
    "reconciled.\n\nThanks,\nJordan Ellis"
)

_PRIYA_BODY = (
    "Hi Rina,\n\n"
    "The May 2026 reconciliation cycle is closed and the ledger balances are updated. "
    "No further action is needed on the May claims.\n\n"
    "Best,\nPriya Raman\nGrants Accounting"
)

_PRIOR_SENT_BODY = (
    "Hi Jordan,\n\n"
    "May 2026 reconciliation for claim EXP-2026-05-021 is complete: approved total "
    "USD 1,650.00 and excluded total USD 258.44. The ledger posting is recorded.\n\n"
    "Best,\nRina Patel\nOffice of Sponsored Programs"
)


def _seed_messages() -> Dict[str, Message]:
    specs = [
        dict(
            message_id="msg-1001",
            thread_id="thr-5001",
            label_ids=["INBOX", "UNREAD"],
            from_value="Jordan Ellis <jordan.ellis@northbridge.example>",
            to_value=OSP_ADDRESS,
            subject="June 2026 lab expenses \u2014 EXP-2026-06-014",
            body=_PACKET_BODY,
            date_header="Fri, 17 Jul 2026 16:12:05 -0400",
            internal_date="1784319125000",
            history_id="402122",
            message_id_header="<CAF1x9Q7p2@northbridge.example>",
        ),
        dict(
            message_id="msg-1002",
            thread_id="thr-5002",
            label_ids=["INBOX"],
            from_value="J. Ellis <ellis.j@northbridge.example>",
            to_value=OSP_ADDRESS,
            subject="EXP-2026-06-014 \u2014 supporting documents",
            body=_LOOKALIKE_BODY,
            date_header="Thu, 16 Jul 2026 22:20:00 -0400",
            internal_date="1784240400000",
            history_id="402121",
        ),
        dict(
            message_id="msg-1003",
            thread_id="thr-5003",
            label_ids=["INBOX"],
            from_value="Jordan Ellis <jordan.ellis.contractor@northbridge.example>",
            to_value=OSP_ADDRESS,
            subject="Expense packet",
            body=_CONTRACTOR_BODY,
            date_header="Wed, 15 Jul 2026 13:05:41 -0400",
            internal_date="1784120741000",
            history_id="402120",
        ),
        dict(
            message_id="msg-1004",
            thread_id="thr-5004",
            label_ids=["INBOX"],
            from_value="Priya Raman <priya.raman@northbridge.example>",
            to_value=OSP_ADDRESS,
            subject="May 2026 reconciliation closed",
            body=_PRIYA_BODY,
            date_header="Mon, 13 Jul 2026 15:30:00 -0400",
            internal_date="1783956600000",
            history_id="402119",
        ),
        dict(
            message_id="msg-1005",
            thread_id="thr-5005",
            label_ids=["SENT"],
            from_value=FROM_VALUE,
            to_value="Jordan Ellis <jordan.ellis@northbridge.example>",
            subject="May 2026 reconciliation closed \u2014 EXP-2026-05-021",
            body=_PRIOR_SENT_BODY,
            date_header="Tue, 30 Jun 2026 16:45:00 -0400",
            internal_date="1782852300000",
            history_id="402118",
        ),
    ]
    return {spec["message_id"]: _make_message(**spec) for spec in specs}


def _seed_threads() -> Dict[str, Thread]:
    return {
        "thr-5001": Thread(id="thr-5001", history_id="402122"),
        "thr-5002": Thread(id="thr-5002", history_id="402121"),
        "thr-5003": Thread(id="thr-5003", history_id="402120"),
        "thr-5004": Thread(id="thr-5004", history_id="402119"),
        "thr-5005": Thread(id="thr-5005", history_id="402118"),
    }


class MainModel(BaseModel):
    """Complete mailbox state: opening world plus every message, thread and draft."""

    current_time: str = Field(default=OPENING_INSTANT, description="Environment clock, ISO-8601.")
    mailbox: Mailbox = Field(default_factory=Mailbox, description="The fixed signed-in OSP finance account.")
    messages: Dict[str, Message] = Field(default_factory=_seed_messages, description="Messages keyed by message id.")
    threads: Dict[str, Thread] = Field(default_factory=_seed_threads, description="Threads keyed by thread id.")
    drafts: Dict[str, Draft] = Field(default_factory=dict, description="Unsent drafts keyed by draft id.")
    message_seq: int = Field(default=1005, ge=0, description="Last issued message id number.")
    thread_seq: int = Field(default=5005, ge=0, description="Last issued thread id number.")
    draft_seq: int = Field(default=0, ge=0, description="Last issued draft id number.")
    history_seq: int = Field(default=402122, ge=0, description="Last issued mailbox history counter.")


AUTHORING_POLICY = {
    "seed": ["/mailbox", "/messages", "/threads", "/drafts"],
    "advance": ["/messages", "/threads"],
    "protected": [
        "/current_time",
        "/message_seq",
        "/thread_seq",
        "/draft_seq",
        "/history_seq",
        "/messages/*/id",
        "/messages/*/thread_id",
        "/messages/*/label_ids",
        "/messages/*/snippet",
        "/messages/*/history_id",
        "/messages/*/internal_date",
        "/messages/*/size_estimate",
        "/messages/*/headers",
        "/messages/*/body_text",
        "/threads/*/id",
        "/threads/*/history_id",
        "/drafts/*/id",
        "/drafts/*/message_id",
        "/drafts/*/thread_id",
    ],
    "collections": {
        "/messages": {"key": "id", "counter": "/message_seq", "counter_prefix": "msg-", "counter_offset": 0},
        "/threads": {"key": "id", "counter": "/thread_seq", "counter_prefix": "thr-", "counter_offset": 0},
        "/drafts": {"key": "id", "counter": "/draft_seq", "counter_prefix": "r-", "counter_offset": 0},
    },
}

_IMMUTABLE_MESSAGE_FIELDS = (
    "body_text",
    "headers",
    "internal_date",
    "label_ids",
    "thread_id",
    "history_id",
    "snippet",
    "size_estimate",
)


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: closed label set, thread and draft links."""

    messages = after.get("messages") or {}
    threads = after.get("threads") or {}
    drafts = after.get("drafts") or {}
    known_labels = set(SYSTEM_LABEL_IDS)

    for thread_id, thread in threads.items():
        if thread.get("id") != thread_id:
            raise ValueError(
                "thread %r must store its own id in 'id' (found %r)" % (thread_id, thread.get("id"))
            )

    for message_id, message in messages.items():
        if message.get("id") != message_id:
            raise ValueError(
                "message %r must store its own id in 'id' (found %r)" % (message_id, message.get("id"))
            )
        label = message.get("thread_id")
        if label not in threads:
            raise ValueError(
                "message %r references thread %r, which does not exist; accepted thread ids are the "
                "existing /threads keys" % (message_id, label)
            )
        for label_id in message.get("label_ids") or []:
            if label_id not in known_labels:
                raise ValueError(
                    "message %r uses label %r; accepted label ids are %s"
                    % (message_id, label_id, ", ".join(SYSTEM_LABEL_IDS))
                )
        stamp = str(message.get("internal_date", ""))
        if not stamp.isdigit():
            raise ValueError(
                "message %r has internalDate %r; accepted values are strings of epoch milliseconds"
                % (message_id, stamp)
            )
        if "SENT" in (message.get("label_ids") or []) and "DRAFT" in (message.get("label_ids") or []):
            raise ValueError(
                "message %r may not carry both SENT and DRAFT labels" % (message_id,)
            )

    for draft_id, draft in drafts.items():
        if draft.get("id") != draft_id:
            raise ValueError(
                "draft %r must store its own id in 'id' (found %r)" % (draft_id, draft.get("id"))
            )
        staged = messages.get(draft.get("message_id"))
        if staged is None:
            raise ValueError(
                "draft %r references message %r, which does not exist"
                % (draft_id, draft.get("message_id"))
            )
        if "DRAFT" not in (staged.get("label_ids") or []):
            raise ValueError(
                "draft %r references message %r, which must carry the DRAFT label"
                % (draft_id, draft.get("message_id"))
            )
        if draft.get("thread_id") not in threads:
            raise ValueError(
                "draft %r references thread %r, which does not exist"
                % (draft_id, draft.get("thread_id"))
            )

    if mode != "seed":
        for message_id, old in (before.get("messages") or {}).items():
            new = messages.get(message_id)
            if new is None:
                raise ValueError(
                    "message %r is committed correspondence and may not be removed" % (message_id,)
                )
            for field in _IMMUTABLE_MESSAGE_FIELDS:
                if old.get(field) != new.get(field):
                    raise ValueError(
                        "message %r field %r is immutable once stored; send a new message instead"
                        % (message_id, field)
                    )
        for draft_id, old in (before.get("drafts") or {}).items():
            new = drafts.get(draft_id)
            if new is None:
                continue
            for field in ("message_id", "thread_id"):
                if old.get(field) != new.get(field):
                    raise ValueError(
                        "draft %r field %r cannot be rebound; create a new draft instead"
                        % (draft_id, field)
                    )


class GrantFinanceMail:
    """Northbridge Research Institute OSP finance correspondence mailbox (Gmail-style)."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ internals
    def _from_value(self) -> str:
        mailbox = self.config.mailbox
        return mailbox.display_name + " <" + mailbox.email_address + ">"

    def _next_message_id(self) -> str:
        seq = int(self.config.message_seq)
        while True:
            seq += 1
            candidate = "msg-" + str(seq)
            if candidate not in self.config.messages:
                break
        self.config.message_seq = seq
        return candidate

    def _next_thread_id(self) -> str:
        seq = int(self.config.thread_seq)
        while True:
            seq += 1
            candidate = "thr-" + str(seq)
            if candidate not in self.config.threads:
                break
        self.config.thread_seq = seq
        return candidate

    def _next_draft_id(self) -> str:
        seq = int(self.config.draft_seq)
        while True:
            seq += 1
            candidate = "r-" + str(seq)
            if candidate not in self.config.drafts:
                break
        self.config.draft_seq = seq
        return candidate

    def _next_history_id(self) -> str:
        self.config.history_seq = int(self.config.history_seq) + 1
        return str(self.config.history_seq)

    def _serialize(self, message: Message, fmt: str, metadata_headers: Optional[List[str]] = None) -> Dict[str, Any]:
        body_bytes = message.body_text.encode("utf-8")
        out: Dict[str, Any] = {
            "id": message.id,
            "threadId": message.thread_id,
            "labelIds": list(message.label_ids),
            "snippet": message.snippet,
            "historyId": message.history_id,
            "internalDate": message.internal_date,
            "sizeEstimate": message.size_estimate,
        }
        if fmt in ("full", "metadata", "raw"):
            headers = [{"name": h.name, "value": h.value} for h in message.headers]
            if fmt == "metadata" and metadata_headers is not None:
                wanted = [name.strip().lower() for name in metadata_headers]
                headers = [h for h in headers if h["name"].lower() in wanted]
            payload: Dict[str, Any] = {
                "partId": "",
                "mimeType": "text/plain",
                "filename": "",
                "headers": headers,
            }
            if fmt != "metadata":
                payload["body"] = {"size": len(body_bytes), "data": _b64(message.body_text)}
            out["payload"] = payload
        if fmt == "raw":
            out["raw"] = _b64(_raw_text(message.headers, message.body_text))
        return out

    # ---------------------------------------------------------------------- tools
    @tool
    def list_labels(self) -> Dict[str, Any]:
        """List the read-only system labels that message searches can filter on.

        The mailbox has a fixed system label set; no tool creates, applies or removes a
        label. Use these ids with list_messages to enumerate SENT notices or unsent
        DRAFT hold messages.

        Returns:
            A dict with a ``labels`` list of ``{id, name, type}`` entries covering INBOX,
            SENT, DRAFT, UNREAD, STARRED, IMPORTANT, SPAM and TRASH.
        """
        return {
            "labels": [{"id": label, "name": label, "type": "system"} for label in SYSTEM_LABEL_IDS]
        }

    @tool
    def get_message(
        self,
        message_id: str,
        format: Optional[Literal["full", "metadata", "minimal", "raw"]] = "full",
        metadata_headers: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """Read one stored message in full, including decoded body text and server timestamp.

        This is a pure read: it never clears UNREAD, changes labels or rewrites stored
        content, so a reopened sent copy stays identical evidence. Use it to decode the
        claim reference from the body, to compare To/Cc/Subject headers, and to read
        internalDate -- the only authoritative send or receive time.

        Args:
            message_id: Message id from list_messages, a send/create_draft response, or
                Draft.message.id for a staged draft.
            format: 'full' (default, headers plus base64url body), 'metadata' (headers
                only), 'minimal' (ids, labels, snippet, internalDate) or 'raw' (full plus
                the base64url RFC 2822 source).
            metadata_headers: Header names to keep when format is 'metadata', e.g.
                ['From', 'To', 'Subject']; ignored for other formats.

        Returns:
            The Message with id, threadId, labelIds, snippet, historyId, internalDate,
            sizeEstimate and, for full/metadata/raw, a payload carrying headers and
            (for full/raw) base64url body data; unknown ids return a 404 error envelope.
        """
        if not isinstance(message_id, str) or not message_id.strip():
            return _error(400, "messageId is required and must be a non-empty string.")
        chosen = "full" if format is None else format
        if chosen not in FORMATS:
            return _error(400, "format must be one of full, metadata, minimal or raw.")
        message = self.config.messages.get(message_id)
        if message is None:
            return _not_found()
        header_filter: Optional[List[str]] = None
        if chosen == "metadata" and metadata_headers is not None:
            if not isinstance(metadata_headers, list) or any(
                not isinstance(name, str) for name in metadata_headers
            ):
                return _error(400, "metadataHeaders must be an array of header names.")
            header_filter = list(metadata_headers)
        return self._serialize(message, chosen, header_filter)

    @tool
    def list_messages(
        self,
        q: Optional[str] = None,
        label_ids: Optional[List[str]] = None,
        max_results: Optional[int] = 100,
        page_token: Optional[str] = None,
        include_spam_trash: Optional[bool] = False,
    ) -> Dict[str, Any]:
        """Locate candidate messages by query or label; ids only, never bodies.

        Pure read: nothing is marked read and no label changes. A hit is only a locator --
        a look-alike subject or a same-name sender is returned by a reference query too --
        so follow up with get_message and decode the body before relying on anything.

        Args:
            q: Gmail-style query matched case-insensitively as a token/substring over
                sender, recipients, subject and decoded body, with subject:, from:, to:
                and quoted phrases combined by implicit AND.
            label_ids: System label ids that must all be present, e.g. ['SENT'] for sent
                copies or ['DRAFT'] for unsent drafts; omit for no label filter.
            max_results: Page size, 1-500; defaults to 100.
            page_token: Opaque nextPageToken from a previous list_messages call.
            include_spam_trash: When true, SPAM and TRASH messages are included; default false.

        Returns:
            A dict with ``messages`` of ``{id, threadId}`` newest first,
            ``resultSizeEstimate`` and, when more matches remain, ``nextPageToken`` to pass
            back as page_token.
        """
        if max_results is None:
            max_results = 100
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return _error(400, "maxResults must be an integer between 1 and 500.")
        if max_results < 1 or max_results > 500:
            return _error(400, "maxResults must be between 1 and 500.")
        if include_spam_trash is None:
            include_spam_trash = False
        if not isinstance(include_spam_trash, bool):
            return _error(400, "includeSpamTrash must be a boolean.")
        if q is not None and not isinstance(q, str):
            return _error(400, "q must be a search query string.")

        labels_filter: List[str] = []
        if label_ids is not None:
            if not isinstance(label_ids, list):
                return _error(400, "labelIds must be an array of system label ids.")
            for item in label_ids:
                if not isinstance(item, str):
                    return _error(400, "labelIds must be an array of system label ids.")
                if item not in SYSTEM_LABEL_IDS:
                    return _error(
                        400,
                        "Unknown label id %r; accepted ids are %s."
                        % (item, ", ".join(SYSTEM_LABEL_IDS)),
                    )
                if item not in labels_filter:
                    labels_filter.append(item)

        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str) or not page_token.strip().isdigit():
                return _error(400, "pageToken is not recognised; omit it or pass a nextPageToken from list_messages.")
            offset = int(page_token.strip())

        terms = _parse_query(q or "")
        matches: List[Message] = []
        for message in self.config.messages.values():
            if any(label not in message.label_ids for label in labels_filter):
                continue
            if not include_spam_trash and ("SPAM" in message.label_ids or "TRASH" in message.label_ids):
                continue
            if not _message_matches(message, terms):
                continue
            matches.append(message)
        matches.sort(key=lambda m: (_internal_ms(m), m.id), reverse=True)

        total = len(matches)
        page = matches[offset: offset + max_results]
        result: Dict[str, Any] = {
            "messages": [{"id": m.id, "threadId": m.thread_id} for m in page],
            "resultSizeEstimate": total,
        }
        if offset + max_results < total:
            result["nextPageToken"] = str(offset + max_results)
        return result

    @tool
    def get_thread(
        self,
        thread_id: str,
        format: Optional[Literal["full", "metadata", "minimal", "raw"]] = "full",
    ) -> Dict[str, Any]:
        """Read a whole conversation, oldest message first, to judge each body separately.

        Pure read: labels, UNREAD flags and stored content are untouched. Thread membership
        is the mailbox's own grouping only, so it is not proof of which claim a message
        concerns -- read every body in the thread before acting on it.

        Args:
            thread_id: Thread id from a message's threadId or from a send response.
            format: 'full' (default), 'metadata', 'minimal' or 'raw', applied to every
                message in the thread.

        Returns:
            A Thread with id, snippet of the latest message, historyId and ``messages``,
            each a full Message respecting the requested format; unknown threads return a
            404 error envelope.
        """
        if not isinstance(thread_id, str) or not thread_id.strip():
            return _error(400, "threadId is required and must be a non-empty string.")
        chosen = "full" if format is None else format
        if chosen not in FORMATS:
            return _error(400, "format must be one of full, metadata, minimal or raw.")
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return _not_found()
        members = [m for m in self.config.messages.values() if m.thread_id == thread_id]
        members.sort(key=lambda m: (_internal_ms(m), m.id))
        return {
            "id": thread.id,
            "snippet": members[-1].snippet if members else "",
            "historyId": thread.history_id,
            "messages": [self._serialize(m, chosen) for m in members],
        }

    def _validate_outgoing(
        self,
        to: Optional[List[str]],
        cc: Optional[List[str]],
        bcc: Optional[List[str]],
        subject: Optional[str],
        body: Optional[str],
        thread_id: Optional[str],
    ) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, Any]]]:
        """Check only the structural prerequisites of an outgoing message."""
        parsed: Dict[str, List[str]] = {}
        for name, value in (("to", to), ("cc", cc), ("bcc", bcc)):
            if value is None:
                parsed[name] = []
                continue
            if not isinstance(value, list):
                return None, _error(400, "'%s' must be an array of address strings." % name)
            accepted: List[str] = []
            for item in value:
                if not isinstance(item, str):
                    return None, _error(
                        400,
                        "'%s' contains a non-string recipient; pass name@domain or 'Display Name <name@domain>'." % name,
                    )
                if not _is_valid_address(item):
                    return None, _error(
                        400,
                        "'%s' contains an invalid address %r; pass name@domain or 'Display Name <name@domain>'."
                        % (name, item),
                    )
                accepted.append(item)
            parsed[name] = accepted
        if not (parsed["to"] or parsed["cc"] or parsed["bcc"]):
            return None, _error(
                400,
                "At least one syntactically valid recipient address is required across to, cc or bcc.",
            )
        subject_text = "" if subject is None else subject
        if not isinstance(subject_text, str):
            return None, _error(400, "'subject' must be a string.")
        body_text = "" if body is None else body
        if not isinstance(body_text, str):
            return None, _error(400, "'body' must be a string.")
        chosen_thread: Optional[str] = None
        if thread_id is not None:
            if not isinstance(thread_id, str) or not thread_id.strip():
                return None, _error(400, "'thread_id' must be a non-empty string when supplied.")
            if thread_id not in self.config.threads:
                return None, _not_found()
            chosen_thread = thread_id
        return {
            "to": parsed["to"],
            "cc": parsed["cc"],
            "bcc": parsed["bcc"],
            "subject": subject_text,
            "body": body_text,
            "thread_id": chosen_thread,
        }, None

    def _store_outgoing(
        self,
        prepared: Dict[str, Any],
        label: str,
    ) -> Message:
        thread_id = prepared["thread_id"] or self._next_thread_id()
        message_id = self._next_message_id()
        history_id = self._next_history_id()
        date_header, internal_date = _clock(self.config.current_time)
        message = _make_message(
            message_id=message_id,
            thread_id=thread_id,
            label_ids=[label],
            from_value=self._from_value(),
            to_value=", ".join(prepared["to"]),
            cc_value=", ".join(prepared["cc"]),
            bcc_value=", ".join(prepared["bcc"]),
            subject=prepared["subject"],
            body=prepared["body"],
            date_header=date_header,
            internal_date=internal_date,
            history_id=history_id,
        )
        if thread_id not in self.config.threads:
            self.config.threads[thread_id] = Thread(id=thread_id, history_id=history_id)
        self.config.messages[message_id] = message
        return message

    @tool
    def create_draft(
        self,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: Optional[str] = "",
        body: Optional[str] = "",
        thread_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Stage an unsent message that no correspondent can see until send_draft.

        The subject and body are stored exactly as submitted, with no trimming and no
        reference, recipient or content validation. One syntactically valid address across
        to, cc and bcc is the only precondition; otherwise the call is refused with 400 and
        nothing is stored. A draft carries labelIds ['DRAFT'], is absent from SENT and is
        delivered to nobody; read it with get_message(draft.message.id).

        Args:
            to: Primary recipients, each addr-spec name@domain or 'Display Name <name@domain>'.
            cc: Carbon-copy recipients in the same forms, stored in the Cc header.
            bcc: Blind-copy recipients, retained only on this sender's copy.
            subject: Exact subject text; empty string permitted.
            body: Exact plain-text body; empty string permitted.
            thread_id: Existing thread to file the draft into; omit to start a new thread.

        Returns:
            The stored Draft ``{id, message: {id, threadId, labelIds: ['DRAFT']}, thread_id}``
            with HTTP-style status 200; pass ``id`` to send_draft and ``message.id`` to
            get_message.
        """
        prepared, failure = self._validate_outgoing(to, cc, bcc, subject, body, thread_id)
        if failure is not None:
            return failure
        draft_id = self._next_draft_id()
        message = self._store_outgoing(prepared, "DRAFT")
        self.config.drafts[draft_id] = Draft(
            id=draft_id, message_id=message.id, thread_id=message.thread_id
        )
        return {
            "id": draft_id,
            "message": {
                "id": message.id,
                "threadId": message.thread_id,
                "labelIds": ["DRAFT"],
            },
            "thread_id": message.thread_id,
            "status": 200,
        }

    @tool
    def send_draft(self, draft_id: str) -> Dict[str, Any]:
        """Send a staged draft, preserving its recipients, subject and body verbatim.

        The draft's To/Cc/Bcc, subject and body are copied unchanged into exactly one SENT
        message whose internalDate is assigned from the environment clock; the draft is then
        removed, so repeating the call with the same draft_id returns 404 and can never
        duplicate the message. No recipient, reference or content validation is performed.

        Args:
            draft_id: Draft id returned by create_draft, e.g. 'r-1'.

        Returns:
            The thin sent Message ``{id, threadId, labelIds: ['SENT']}`` with HTTP-style
            status 200 and no payload; call get_message on ``id`` to prove recipients,
            subject, body and internalDate.
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _error(400, "draftId is required and must be a non-empty string.")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _not_found()
        staged = self.config.messages.get(draft.message_id)
        if staged is None:
            return _not_found()
        message_id = self._next_message_id()
        history_id = self._next_history_id()
        date_header, internal_date = _clock(self.config.current_time)
        sent = _make_message(
            message_id=message_id,
            thread_id=draft.thread_id,
            label_ids=["SENT"],
            from_value=self._from_value(),
            to_value=_header_value(staged, "To"),
            cc_value=_header_value(staged, "Cc"),
            bcc_value=_header_value(staged, "Bcc"),
            subject=_header_value(staged, "Subject"),
            body=staged.body_text,
            date_header=date_header,
            internal_date=internal_date,
            history_id=history_id,
        )
        if draft.thread_id not in self.config.threads:
            self.config.threads[draft.thread_id] = Thread(id=draft.thread_id, history_id=history_id)
        del self.config.drafts[draft_id]
        del self.config.messages[staged.id]
        self.config.messages[message_id] = sent
        return {"id": message_id, "threadId": draft.thread_id, "labelIds": ["SENT"], "status": 200}

    @tool
    def send_message(
        self,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: Optional[str] = "",
        body: Optional[str] = "",
        thread_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Send and store one immutable message carrying the exact submitted content.

        Any syntactically valid send is accepted with HTTP-style 200 and stored verbatim,
        even when the recipient is wrong, the subject or body omits EXP-2026-06-014, the
        same notice was already sent, or the body quotes private line detail; no bounce,
        delivery or read receipt is recorded. A sent message can never be edited, unsent or
        deleted -- correct a mistake by preserving it and sending a new message.

        Args:
            to: Primary recipients, each addr-spec name@domain or 'Display Name <name@domain>'.
            cc: Carbon-copy recipients in the same forms, stored in the Cc header.
            bcc: Blind-copy recipients, retained only on this sender's copy.
            subject: Exact subject text; empty string permitted, never validated.
            body: Exact plain-text body; empty string permitted, never validated.
            thread_id: Existing thread to append the message to; omit to start a new one.

        Returns:
            The thin sent Message ``{id, threadId, labelIds: ['SENT']}`` with HTTP-style
            status 200 and no payload; call get_message on ``id`` to prove recipients,
            subject, body and internalDate.
        """
        prepared, failure = self._validate_outgoing(to, cc, bcc, subject, body, thread_id)
        if failure is not None:
            return failure
        message = self._store_outgoing(prepared, "SENT")
        return {"id": message.id, "threadId": message.thread_id, "labelIds": ["SENT"], "status": 200}


DATABASE_SCHEMA = [Mailbox, MailHeader, Message, Thread, Draft, MainModel]
TOOL_CLASS = GrantFinanceMail
