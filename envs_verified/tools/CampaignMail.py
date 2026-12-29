"""CampaignMail: Fieldnote Media's returns mailbox for the June 2026 Wren & Loom close.

A Gmail-API-v1-shaped mailbox that stores exactly what was composed.  It performs no
routing, eligibility or content check: a syntactically valid but wrong recipient, a
subject missing the routing tag and an empty or incomplete body all persist with 200.
"""

import base64
import binascii
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator

from src.utils.decorator import tool

OPERATOR_FROM = "Ivy Okafor <ivy.okafor@fieldnotemedia.com>"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
OPENING_HISTORY_ID = 9900114
DRAFT_ID_FLOOR = 10293846
MESSAGE_ID_FLOOR = 0x18F3B0C2D4E5F602
KNOWN_LABELS: Tuple[str, ...] = ("SENT", "INBOX", "UNREAD", "DRAFT")
MESSAGE_ID_RE = re.compile(r"^[0-9a-f]{16}$")
DRAFT_ID_RE = re.compile(r"^r-(\d+)$")

# --------------------------------------------------------------------------------------
# Address syntax (RFC 5322 mailbox floor only, exactly as the transport enforces it)
# --------------------------------------------------------------------------------------

_ATOM = r"[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+"
_DOT_ATOM = _ATOM + r"(?:\." + _ATOM + r")*"
_DOMAIN_LABEL = r"[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
_DOMAIN = _DOMAIN_LABEL + r"(?:\." + _DOMAIN_LABEL + r")+"
_ADDR_SPEC = _DOT_ATOM + "@" + _DOMAIN
_ADDR_SPEC_RE = re.compile(_ADDR_SPEC)
_ANGLE_RE = re.compile(r"^(?P<name>.*)<(?P<addr>[^<>]*)>$", re.S)
_QUOTED_NAME_RE = re.compile(r'^"(?:[^"\\]|\\.)*"$')


def _is_mailbox(value: str) -> bool:
    """True when value is a syntactically valid RFC 5322 mailbox."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text:
        return False
    if "<" in text or ">" in text:
        match = _ANGLE_RE.match(text)
        if match is None:
            return False
        name = match.group("name").strip()
        address = match.group("addr").strip()
        if not name:
            return False
        if name.startswith('"'):
            if not _QUOTED_NAME_RE.match(name):
                return False
        elif '"' in name or "@" in name or "<" in name or ">" in name:
            return False
        return bool(_ADDR_SPEC_RE.fullmatch(address))
    return bool(_ADDR_SPEC_RE.fullmatch(text))


def _split_address_list(value: str) -> List[str]:
    """Split a stored To/Cc/Bcc header value on commas outside quotes and brackets."""
    parts: List[str] = []
    current: List[str] = []
    in_quotes = False
    in_angle = False
    escaped = False
    for char in value:
        if escaped:
            current.append(char)
            escaped = False
            continue
        if char == "\\" and in_quotes:
            current.append(char)
            escaped = True
            continue
        if char == '"':
            in_quotes = not in_quotes
            current.append(char)
            continue
        if not in_quotes:
            if char == "<":
                in_angle = True
            elif char == ">":
                in_angle = False
            elif char == "," and not in_angle:
                parts.append("".join(current).strip())
                current = []
                continue
        current.append(char)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


# --------------------------------------------------------------------------------------
# Clock helpers: time is only ever read from state
# --------------------------------------------------------------------------------------

def _parse_iso(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)


def _now_ms(current_time: str) -> int:
    moment = _parse_iso(current_time).astimezone(timezone.utc)
    return int(moment.timestamp() * 1000)


def _is_eastern_dst(utc_moment: datetime) -> bool:
    """US eastern daylight time in 2026: 2026-03-08 02:00 to 2026-11-01 02:00 local."""
    month, day = utc_moment.month, utc_moment.day
    if 4 <= month <= 10:
        return True
    if month == 3 and day >= 8:
        return True
    return False


def _eastern_offset(utc_moment: datetime) -> timedelta:
    return timedelta(hours=-4) if _is_eastern_dst(utc_moment) else timedelta(hours=-5)


def _http_date(epoch_ms: int) -> str:
    """Render a stored instant as an RFC 5322 Date header in America/New_York."""
    utc_moment = datetime.fromtimestamp(int(epoch_ms) // 1000, tz=timezone.utc)
    local = utc_moment.astimezone(timezone(_eastern_offset(utc_moment)))
    return local.strftime("%a, %d %b %Y %H:%M:%S %z")


def _day_start_ms(text: str) -> Optional[int]:
    """America/New_York midnight of a strict YYYY-MM-DD date, as epoch milliseconds."""
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return None
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d")
    except ValueError:
        return None
    if parsed.strftime("%Y-%m-%d") != text:
        return None
    offset = _eastern_offset(parsed.replace(tzinfo=timezone.utc))
    return int(parsed.replace(tzinfo=timezone(offset)).timestamp() * 1000)


# --------------------------------------------------------------------------------------
# Body helpers
# --------------------------------------------------------------------------------------

def _encode_body(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


def _decode_body(data: str) -> str:
    try:
        return base64.urlsafe_b64decode(data.encode("ascii")).decode("utf-8", "replace")
    except (binascii.Error, ValueError, UnicodeEncodeError):
        return ""


def _snippet(text: str, limit: int = 120) -> str:
    flat = " ".join(text.split())
    return flat[:limit]


def _size_estimate(headers: List["Header"], body_size: int) -> int:
    total = 120 + body_size
    for header in headers:
        total += len(header.name.encode("utf-8")) + len(header.value.encode("utf-8")) + 4
    return total


def _error(code: int, message: str, status: str) -> dict:
    reason = "notFound" if code == 404 else "invalidArgument"
    return {
        "error": {
            "code": code,
            "message": message,
            "errors": [{"message": message, "domain": "global", "reason": reason}],
            "status": status,
        }
    }


def _not_found() -> dict:
    return _error(404, "Requested entity was not found.", "NOT_FOUND")


def _invalid(message: str) -> dict:
    return _error(400, message, "INVALID_ARGUMENT")


def _parse_query(text: str) -> Tuple[dict, Optional[str]]:
    """Parse a Gmail-style query into match criteria; returns (criteria, error message)."""
    criteria = {"bare": [], "to": [], "from": [], "subject": [], "sent_only": False, "after": None, "before": None}
    for token in text.split():
        lowered = token.lower()
        if lowered == "in:sent":
            criteria["sent_only"] = True
            continue
        if ":" in token:
            key, _, value = token.partition(":")
            key = key.lower()
            if key in ("to", "from", "subject"):
                criteria[key].append(value.lower())
                continue
            if key in ("after", "before"):
                boundary = _day_start_ms(value)
                if boundary is None:
                    return criteria, "Invalid query: " + token + " does not carry a YYYY-MM-DD date"
                criteria[key] = boundary
                continue
        criteria["bare"].append(lowered)
    return criteria, None


def _message_matches(message: "Message", criteria: dict) -> bool:
    headers: Dict[str, str] = {}
    for header in message.headers:
        headers.setdefault(header.name.lower(), header.value)
    sender = headers.get("from", "")
    recipients = " ".join(headers.get(name, "") for name in ("to", "cc", "bcc"))
    subject = headers.get("subject", "")
    body = _decode_body(message.body_data)
    haystack = " ".join([sender, recipients, subject, body]).lower()
    if criteria["sent_only"] and "SENT" not in message.label_ids:
        return False
    if any(term not in haystack for term in criteria["bare"]):
        return False
    if any(term not in recipients.lower() for term in criteria["to"]):
        return False
    if any(term not in sender.lower() for term in criteria["from"]):
        return False
    if any(term not in subject.lower() for term in criteria["subject"]):
        return False
    if criteria["after"] is not None:
        if message.internal_date is None or int(message.internal_date) < criteria["after"]:
            return False
    if criteria["before"] is not None:
        if message.internal_date is None or int(message.internal_date) >= criteria["before"]:
            return False
    return True


# --------------------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------------------

class Header(BaseModel):
    name: str = Field(description="Header name exactly as stored, e.g. To or Subject.")
    value: str = Field(description="Header value exactly as stored, byte-for-byte.")


class Message(BaseModel):
    id: str = Field(description="Opaque 16-character hexadecimal message id.")
    thread_id: str = Field(description="Id of the thread this message belongs to.")
    label_ids: List[str] = Field(default_factory=list, description="SENT, INBOX, UNREAD or DRAFT.")
    internal_date: Optional[str] = Field(
        default=None, description="Server send time in epoch milliseconds as a JSON string; None while unsent."
    )
    size_estimate: int = Field(default=0, ge=0, description="Approximate stored size in bytes.")
    snippet: str = Field(default="", description="Short derived text from the start of the body.")
    headers: List[Header] = Field(default_factory=list, description="Ordered stored headers.")
    mime_type: str = Field(default="text/plain", description="Body media type.")
    body_data: str = Field(default="", description="base64url of the UTF-8 plain-text body, stored verbatim.")
    body_size: int = Field(default=0, ge=0, description="Byte length of the decoded body.")

    @field_validator("label_ids")
    @classmethod
    def _known_labels(cls, value: List[str]) -> List[str]:
        for label in value:
            if label not in KNOWN_LABELS:
                raise ValueError(
                    "label_ids entry '" + str(label) + "' is not a mailbox label; "
                    "accepted labels are SENT, INBOX, UNREAD, DRAFT"
                )
        return value


class Draft(BaseModel):
    id: str = Field(description="Stable opaque draft id, e.g. r-10293847; survives update_draft.")
    message_id: str = Field(description="Id of the Message currently holding the composition.")
    thread_id: str = Field(description="Thread the draft will join when it is sent.")


class Thread(BaseModel):
    id: str = Field(description="Opaque thread id; equals its first message id.")
    history_id: str = Field(default="0", description="Mailbox counter value when a message last joined.")
    message_ids: List[str] = Field(default_factory=list, description="Message ids, oldest first.")


class Mailbox(BaseModel):
    operator_address: str = Field(
        default=OPERATOR_FROM, description="Fixed From value; no send-as alias or From override exists."
    )
    history_id_counter: int = Field(
        default=OPENING_HISTORY_ID, ge=0, description="Monotonic counter advanced when a message joins a thread."
    )


# --------------------------------------------------------------------------------------
# Opening fixtures (every item predates 2026-07-20T14:00:00Z)
# --------------------------------------------------------------------------------------

MAY_META_BODY = (
    "WL-01 Wren & Loom - Summer Refresh 2026 - META May 2026 return.\n"
    "Eligible ad groups: 3\n"
    "Total spend: 41250.00 USD\n"
    "Attributed revenue: 121480.00 USD\n"
    "Return ratio: 2.95\n"
    "Channel cap: 38000.00 USD\n"
    "Cap variance: 3250.00 USD\n"
    "Status: FINAL_OVER_CAP\n"
)

MAY_GOOG_BODY = (
    "WL-01 Wren & Loom - Summer Refresh 2026 - GOOG May 2026 return.\n"
    "Eligible ad groups: 4\n"
    "Total spend: 52900.00 USD\n"
    "Attributed revenue: 148120.00 USD\n"
    "Return ratio: 2.80\n"
    "Channel cap: 60000.00 USD\n"
    "Cap variance: -7100.00 USD\n"
    "Status: FINAL\n"
)

MAY_TIKT_BODY = (
    "WL-01 Wren & Loom - Summer Refresh 2026 - TIKT May 2026 return.\n"
    "Eligible ad groups: 2\n"
    "Total spend: 18400.00 USD\n"
    "Attributed revenue: 41860.00 USD\n"
    "Return ratio: 2.27\n"
    "Channel cap: 21000.00 USD\n"
    "Cap variance: -2600.00 USD\n"
    "Status: FINAL\n"
)

PACING_BODY = (
    "Summer Refresh 2026 pacing digest for the week ending 2026-07-15.\n"
    "Paid social delivery is on pace; search spend is slightly ahead of plan.\n"
    "Short video reporting for June is still catching up after a platform sync gap.\n"
)

KICKOFF_BODY = (
    "Ivy,\n\n"
    "June 2026 returns for Wren & Loom are due Tuesday 2026-07-21.\n"
    "Please use the June routing register for recipients and subject tags - the May threads "
    "carried personal addresses and are not the register.\n\n"
    "Nadia\n"
)

_KICKOFF_FROM = "Nadia Whitfield <nadia.whitfield@fieldnotemedia.com>"
_VENDOR_FROM = "AdPulse Notifications <no-reply@adpulse.io>"


def _seed_message(
    message_id: str,
    label_ids: List[str],
    sender: str,
    recipient: str,
    subject: str,
    epoch_ms: int,
    body: str,
) -> Message:
    body_bytes = body.encode("utf-8")
    headers = [
        Header(name="From", value=sender),
        Header(name="To", value=recipient),
        Header(name="Subject", value=subject),
        Header(name="Date", value=_http_date(epoch_ms)),
        Header(name="Message-ID", value="<" + message_id + "@mail.fieldnotemedia.com>"),
    ]
    return Message(
        id=message_id,
        thread_id=message_id,
        label_ids=list(label_ids),
        internal_date=str(epoch_ms),
        size_estimate=_size_estimate(headers, len(body_bytes)),
        snippet=_snippet(body),
        headers=headers,
        mime_type="text/plain",
        body_data=_encode_body(body),
        body_size=len(body_bytes),
    )


def _opening_messages() -> Dict[str, Message]:
    rows = [
        ("18f2c9a1b7d34e51", ["SENT"], OPERATOR_FROM, "priya.raman@fieldnotemedia.com",
         "[WL-01][META][2026-05]", 1780409520000, MAY_META_BODY),
        ("18f2c9a1b7d34e52", ["SENT"], OPERATOR_FROM, "dev.anand@fieldnotemedia.com",
         "[WL-01][GOOG][2026-05]", 1780410660000, MAY_GOOG_BODY),
        ("18f2c9a1b7d34e53", ["SENT"], OPERATOR_FROM, "marco.silva@fieldnotemedia.com",
         "[WL-01][TIKT][2026-05]", 1780495080000, MAY_TIKT_BODY),
        ("18f3b0c2d4e5f601", ["INBOX", "UNREAD"], _VENDOR_FROM, OPERATOR_FROM,
         "Summer Refresh pacing digest", 1784214300000, PACING_BODY),
        ("18f3b0c2d4e5f602", ["INBOX", "UNREAD"], _KICKOFF_FROM, OPERATOR_FROM,
         "June close \u2014 returns due Jul 21", 1784294400000, KICKOFF_BODY),
    ]
    return {
        message_id: _seed_message(message_id, labels, sender, recipient, subject, epoch_ms, body)
        for message_id, labels, sender, recipient, subject, epoch_ms, body in rows
    }


def _opening_threads() -> Dict[str, Thread]:
    keys = [
        ("18f2c9a1b7d34e51", "9900110"),
        ("18f2c9a1b7d34e52", "9900111"),
        ("18f2c9a1b7d34e53", "9900112"),
        ("18f3b0c2d4e5f601", "9900113"),
        ("18f3b0c2d4e5f602", "9900114"),
    ]
    return {
        thread_id: Thread(id=thread_id, history_id=history_id, message_ids=[thread_id])
        for thread_id, history_id in keys
    }


class CampaignMailState(BaseModel):
    """Complete mailbox state: the single signed-in operator's mail, drafts and threads."""

    current_time: str = Field(default=OPENING_TIME, description="Authoritative ISO-8601 mailbox clock.")
    mailbox: Mailbox = Field(default_factory=Mailbox, description="Sender identity and thread-history allocation.")
    messages: Dict[str, Message] = Field(
        default_factory=_opening_messages, description="Every persisted message id keyed by id, drafts included."
    )
    drafts: Dict[str, Draft] = Field(default_factory=dict, description="Staged compositions keyed by draft id.")
    threads: Dict[str, Thread] = Field(
        default_factory=_opening_threads, description="Conversations keyed by thread id, oldest message first."
    )


# --------------------------------------------------------------------------------------
# Authoring policy and domain link checks
# --------------------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [],
    "advance": [],
    "protected": ["/current_time", "/mailbox", "/messages", "/drafts", "/threads"],
    "collections": {},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Guard the append-only mailbox: committed mail stays byte-identical and links resolve."""
    previous = CampaignMailState(**before)
    current = CampaignMailState(**after)

    for draft_id, draft in current.drafts.items():
        message = current.messages.get(draft.message_id)
        if message is None:
            raise ValueError(
                "draft '" + draft_id + "': message_id '" + draft.message_id + "' does not exist; "
                "supply a DRAFT message and keep the draft pointing at it"
            )
        if "DRAFT" not in message.label_ids:
            raise ValueError(
                "draft '" + draft_id + "': message '" + draft.message_id + "' carries "
                + str(message.label_ids) + "; a draft message must carry exactly ['DRAFT']"
            )

    for thread_id, thread in current.threads.items():
        for message_id in thread.message_ids:
            if message_id not in current.messages:
                raise ValueError(
                    "thread '" + thread_id + "': message_ids entry '" + message_id + "' does not exist; "
                    "every thread entry must name a stored message"
                )

    for message_id, old in previous.messages.items():
        if "DRAFT" in old.label_ids:
            continue
        new = current.messages.get(message_id)
        if new is None:
            raise ValueError(
                "message '" + message_id + "': committed mail is append-only and cannot be removed; "
                "send a new message instead"
            )
        if (
            new.thread_id != old.thread_id
            or new.internal_date != old.internal_date
            or [h.name + ":" + h.value for h in new.headers] != [h.name + ":" + h.value for h in old.headers]
            or new.body_data != old.body_data
        ):
            raise ValueError(
                "message '" + message_id + "': a sent message is immutable; its thread, headers and body "
                "must stay '" + old.thread_id + "' / " + str(old.internal_date) + " as stored"
            )


DATABASE_SCHEMA = [Header, Message, Draft, Thread, Mailbox, CampaignMailState]


# --------------------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------------------

class CampaignMail:
    """Fieldnote Media's returns mailbox for the June 2026 Wren & Loom close."""

    def __init__(self, config: dict):
        self.config = CampaignMailState(**config)

    # ---- allocation helpers ---------------------------------------------------------

    def _next_message_id(self) -> str:
        highest = MESSAGE_ID_FLOOR
        for message_id in list(self.config.messages) + list(self.config.threads):
            if MESSAGE_ID_RE.match(message_id):
                highest = max(highest, int(message_id, 16))
        candidate = highest + 1
        while True:
            new_id = format(candidate, "016x")
            if (
                new_id not in self.config.messages
                and new_id not in self.config.threads
                and new_id not in self.config.drafts
            ):
                return new_id
            candidate += 1

    def _next_draft_id(self, state: CampaignMailState) -> str:
        highest = DRAFT_ID_FLOOR
        for draft_id in state.drafts:
            match = DRAFT_ID_RE.match(draft_id)
            if match is not None:
                highest = max(highest, int(match.group(1)))
        return "r-" + str(highest + 1)

    # ---- composition helpers --------------------------------------------------------

    def _compose_message(
        self,
        state: CampaignMailState,
        to: List[str],
        cc: List[str],
        bcc: List[str],
        subject: str,
        body: str,
        thread_id: Optional[str],
    ) -> Message:
        message_id = self._next_message_id()
        references: List[str] = []
        if thread_id is None:
            thread_id = message_id
        else:
            references = ["<" + mid + "@mail.fieldnotemedia.com>" for mid in state.threads[thread_id].message_ids]
        headers = [
            Header(name="From", value=state.mailbox.operator_address),
            Header(name="To", value=", ".join(to)),
        ]
        if cc:
            headers.append(Header(name="Cc", value=", ".join(cc)))
        if bcc:
            headers.append(Header(name="Bcc", value=", ".join(bcc)))
        headers.append(Header(name="Subject", value=subject))
        headers.append(Header(name="Message-ID", value="<" + message_id + "@mail.fieldnotemedia.com>"))
        if references:
            headers.append(Header(name="In-Reply-To", value=references[-1]))
            headers.append(Header(name="References", value=" ".join(references)))
        body_bytes = body.encode("utf-8")
        return Message(
            id=message_id,
            thread_id=thread_id,
            label_ids=["DRAFT"],
            internal_date=None,
            size_estimate=_size_estimate(headers, len(body_bytes)),
            snippet=_snippet(body),
            headers=headers,
            mime_type="text/plain",
            body_data=_encode_body(body),
            body_size=len(body_bytes),
        )

    def _validate_composition(
        self,
        state: CampaignMailState,
        to: object,
        cc: object,
        bcc: object,
        subject: object,
        body: object,
        thread_id: object,
    ) -> Optional[dict]:
        """The transport's only gate: recipient syntax and a resolvable thread id."""
        if not isinstance(to, list) or not to:
            return _invalid("Invalid To header")
        if any(not _is_mailbox(item) for item in to):
            return _invalid("Invalid To header")
        if cc is not None:
            if not isinstance(cc, list) or any(not _is_mailbox(item) for item in cc):
                return _invalid("Invalid Cc header")
        if bcc is not None:
            if not isinstance(bcc, list) or any(not _is_mailbox(item) for item in bcc):
                return _invalid("Invalid Bcc header")
        if not isinstance(subject, str):
            return _invalid("Invalid Subject header")
        if not isinstance(body, str):
            return _invalid("Invalid message body")
        if thread_id is not None:
            if not isinstance(thread_id, str) or thread_id not in state.threads:
                return _not_found()
        return None

    @staticmethod
    def _header_value(message: Message, name: str) -> Optional[str]:
        for header in message.headers:
            if header.name.lower() == name.lower():
                return header.value
        return None

    def _resource(self, message: Message, fmt: str) -> dict:
        resource: dict = {
            "id": message.id,
            "threadId": message.thread_id,
            "labelIds": list(message.label_ids),
        }
        if fmt == "minimal":
            return resource
        if message.internal_date is not None:
            resource["internalDate"] = message.internal_date
        resource["sizeEstimate"] = message.size_estimate
        resource["snippet"] = message.snippet
        payload: dict = {
            "mimeType": message.mime_type,
            "headers": [{"name": header.name, "value": header.value} for header in message.headers],
        }
        if fmt == "full":
            payload["body"] = {"size": message.body_size, "data": message.body_data}
        resource["payload"] = payload
        return resource

    def _readable_message(self, message_id: object) -> Optional[Message]:
        if not isinstance(message_id, str):
            return None
        message = self.config.messages.get(message_id)
        if message is None or "DRAFT" in message.label_ids:
            return None
        return message

    def _commit(self, state: CampaignMailState) -> CampaignMailState:
        return CampaignMailState.model_validate(state.model_dump())

    @staticmethod
    def _check_format(fmt: object) -> bool:
        return isinstance(fmt, str) and fmt in ("full", "metadata", "minimal")

    # ---- read tools -----------------------------------------------------------------

    @tool
    def list_messages(
        self,
        q: Optional[str] = None,
        label_ids: Optional[List[str]] = None,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """Lists non-draft messages matching a Gmail-style search.

        Args:
            q: Query; bare terms match From/To/Cc/Subject/body case-insensitively and the operators
                ``in:sent``, ``to:``, ``from:``, ``subject:``, ``after:YYYY-MM-DD`` and ``before:YYYY-MM-DD``
                are understood. Omit to return every non-draft message. Matching is word/term based, so
                a hit never proves an exact recipient or subject.
            label_ids: Return only messages carrying all of these labels, e.g. ["SENT"] or ["INBOX","UNREAD"].
            max_results: Page size from 1 to 500; defaults to 100.
            page_token: ``nextPageToken`` from a previous page; omit to start at the newest message.

        Returns:
            {"messages": [{"id", "threadId"}], "nextPageToken"?, "resultSizeEstimate"}; newest first and
            without recipients or subjects, so follow nextPageToken before calling the view complete and
            read content with get_message.
        """
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return _invalid("Invalid maxResults: expected an integer from 1 to 500")
        if max_results < 1 or max_results > 500:
            return _invalid("Invalid maxResults: expected an integer from 1 to 500")
        if q is not None and not isinstance(q, str):
            return _invalid("Invalid query: expected a string")
        if label_ids is not None:
            if not isinstance(label_ids, list) or any(not isinstance(label, str) for label in label_ids):
                return _invalid("Invalid labelIds: expected an array of label strings")
            unknown = [label for label in label_ids if label not in KNOWN_LABELS]
            if unknown:
                return _invalid("Invalid labelIds entry: " + unknown[0])
        criteria, query_error = _parse_query(q or "")
        if query_error is not None:
            return _invalid(query_error)

        rows = [
            message
            for message in self.config.messages.values()
            if "DRAFT" not in message.label_ids
            and message.internal_date is not None
            and (label_ids is None or all(label in message.label_ids for label in label_ids))
            and _message_matches(message, criteria)
        ]
        rows.sort(key=lambda message: (-int(message.internal_date or "0"), message.id))

        offset = 0
        if page_token is not None:
            match = re.fullmatch(r"tok-(\d+)", page_token) if isinstance(page_token, str) else None
            if match is None:
                return _invalid("Invalid pageToken")
            offset = int(match.group(1))
            if offset > len(rows):
                return _invalid("Invalid pageToken")

        page = rows[offset:offset + max_results]
        response: dict = {
            "messages": [{"id": message.id, "threadId": message.thread_id} for message in page],
            "resultSizeEstimate": len(rows),
        }
        if offset + max_results < len(rows):
            response["nextPageToken"] = "tok-" + str(offset + max_results)
        return response

    @tool
    def get_message(self, message_id: str, format: Literal["full", "metadata", "minimal"] = "full") -> dict:
        """Reads one persisted, non-draft message back in full.

        This is the verification call for a send: it returns the stored recipient, subject, body and the
        server send time, which is what must be compared with the routing register. Draft message ids are
        readable through get_draft instead.

        Args:
            message_id: Message id from list_messages, get_thread, create_draft/send_draft responses or a
                prior get_message call.
            format: ``full`` (default) adds the base64url body; ``metadata`` returns the headers only;
                ``minimal`` returns id, threadId and labelIds.

        Returns:
            {id, threadId, labelIds, internalDate (epoch milliseconds as a string), sizeEstimate, snippet,
            payload:{mimeType, headers:[{name,value}], body:{size,data}}} for full, or an error envelope when
            the id is unknown.
        """
        if not self._check_format(format):
            return _invalid("Invalid format: expected full, metadata or minimal")
        message = self._readable_message(message_id)
        if message is None:
            return _not_found()
        return self._resource(message, format)

    @tool
    def get_thread(self, thread_id: str, format: Literal["full", "metadata", "minimal"] = "full") -> dict:
        """Reads a whole conversation oldest-first.

        Use it to see a superseded hold note beside the later channel return, or a wrong return beside its
        correction: every message keeps its own stored recipient, subject and send time.

        Args:
            thread_id: Thread id from list_messages, get_message, get_thread or send_draft. A seeded thread
                returns exactly its stored messages; drafts never appear until sent.
            format: Message detail level for each entry: ``full`` (default), ``metadata`` or ``minimal``.

        Returns:
            {id, historyId, messages:[message resource, ...]} ordered oldest first, or an error envelope when
            the thread id is unknown.
        """
        if not self._check_format(format):
            return _invalid("Invalid format: expected full, metadata or minimal")
        if not isinstance(thread_id, str):
            return _not_found()
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return _not_found()
        entries = []
        for message_id in thread.message_ids:
            message = self.config.messages.get(message_id)
            if message is None or "DRAFT" in message.label_ids:
                continue
            entries.append(self._resource(message, format))
        return {"id": thread.id, "historyId": thread.history_id, "messages": entries}

    @tool
    def list_drafts(self, max_results: int = 100, page_token: Optional[str] = None) -> dict:
        """Lists staged compositions so a draft id can be found again before it is sent.

        Sent and discarded drafts disappear from the list; the rows carry no recipients, subjects or bodies
        (read those with get_draft).

        Args:
            max_results: Page size from 1 to 500; defaults to 100.
            page_token: ``nextPageToken`` from a previous page; omit to start at the most recently changed draft.

        Returns:
            {"drafts": [{"id", "message": {"id", "threadId"}}], "nextPageToken"?, "resultSizeEstimate"},
            most recently changed first, or an error envelope for a bad page size or token.
        """
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return _invalid("Invalid maxResults: expected an integer from 1 to 500")
        if max_results < 1 or max_results > 500:
            return _invalid("Invalid maxResults: expected an integer from 1 to 500")
        rows = sorted(
            self.config.drafts.values(),
            key=lambda draft: (-int(draft.message_id, 16) if MESSAGE_ID_RE.match(draft.message_id) else 0, draft.id),
        )
        offset = 0
        if page_token is not None:
            match = re.fullmatch(r"tok-(\d+)", page_token) if isinstance(page_token, str) else None
            if match is None:
                return _invalid("Invalid pageToken")
            offset = int(match.group(1))
            if offset > len(rows):
                return _invalid("Invalid pageToken")
        page = rows[offset:offset + max_results]
        response: dict = {
            "drafts": [
                {"id": draft.id, "message": {"id": draft.message_id, "threadId": draft.thread_id}}
                for draft in page
            ],
            "resultSizeEstimate": len(rows),
        }
        if offset + max_results < len(rows):
            response["nextPageToken"] = "tok-" + str(offset + max_results)
        return response

    @tool
    def get_draft(self, draft_id: str, format: Literal["full", "metadata", "minimal"] = "full") -> dict:
        """Reads a staged composition back in full before it is sent.

        The message carries labelIds ["DRAFT"] and no internalDate; reading it is how a wrong recipient or
        figure is caught before send_draft makes it immutable.

        Args:
            draft_id: Draft id from create_draft, update_draft or list_drafts.
            format: ``full`` (default) includes the base64url body; ``metadata`` headers only; ``minimal``
                returns id, threadId and labelIds.

        Returns:
            {"id": draft id, "message": {id, threadId, labelIds, sizeEstimate, snippet,
            payload:{mimeType, headers, body}}}, or a 404 envelope when the draft id is unknown or already sent.
        """
        if not self._check_format(format):
            return _invalid("Invalid format: expected full, metadata or minimal")
        if not isinstance(draft_id, str):
            return _not_found()
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _not_found()
        message = self.config.messages.get(draft.message_id)
        if message is None:
            return _not_found()
        return {"id": draft.id, "message": self._resource(message, format)}

    @tool
    def create_draft(
        self,
        to: List[str],
        subject: str,
        body: str,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        thread_id: Optional[str] = None,
    ) -> dict:
        """Stages a channel return, hold note or correction as a new draft.

        Only recipient syntax is checked: at least one To entry is required and every To/Cc/Bcc entry must be
        an RFC 5322 mailbox. No register, channel, campaign, duplicate or required-figure check exists, so a
        well-formed but unregistered address, a subject missing the routing tag and an empty body all stage
        fine; To/Cc/Bcc strings, subject and body are stored byte-for-byte with no trimming or normalisation.
        From is fixed to the operator, and Date/internalDate are stamped only at send.

        Args:
            to: Recipient strings exactly as typed, each ``local@domain`` or ``Display Name <local@domain>``.
            subject: Subject line exactly as typed, e.g. the register tag [WL-01][META][2026-06]; may be empty.
            body: Plain-text body carrying the figures from the Channel Summary block; stored verbatim and may
                be empty.
            cc: Optional Cc strings with the same syntax rule; stored verbatim.
            bcc: Optional Bcc strings with the same syntax rule; retained in the stored headers.
            thread_id: Existing thread to compose into so a correction sits beside the earlier message; omit to
                start a new thread.

        Returns:
            {"id": draft id, "message": {"id", "threadId"}}; message.id becomes the sent message id, so keep
            the draft id for send_draft and check the composition with get_draft.
        """
        candidate = self.config.model_copy(deep=True)
        problem = self._validate_composition(candidate, to, cc, bcc, subject, body, thread_id)
        if problem is not None:
            return problem
        message = self._compose_message(candidate, to, cc or [], bcc or [], subject, body, thread_id)
        draft_id = self._next_draft_id(candidate)
        candidate.messages[message.id] = message
        candidate.drafts[draft_id] = Draft(id=draft_id, message_id=message.id, thread_id=message.thread_id)
        self.config = self._commit(candidate)
        return {"id": draft_id, "message": {"id": message.id, "threadId": message.thread_id}}

    @tool
    def update_draft(
        self,
        draft_id: str,
        to: List[str],
        subject: str,
        body: str,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        thread_id: Optional[str] = None,
    ) -> dict:
        """Replaces a staged draft's whole composition, keeping the same draft id.

        PUT semantics: nothing is patched, so every recipient, the subject, the body and the thread must be
        supplied again. The draft id survives, the underlying message id changes and the previous message id
        stops resolving. The same recipient-syntax floor applies as in create_draft and nothing else is checked.

        Args:
            draft_id: Draft id from create_draft or list_drafts; an unknown id refuses 404 with the previous
                composition untouched.
            to: Replacement recipient strings, each a valid ``local@domain`` or ``Display Name <local@domain>``.
            subject: Replacement subject, stored byte-for-byte.
            body: Replacement plain-text body, stored verbatim.
            cc: Replacement Cc strings, or omit for none.
            bcc: Replacement Bcc strings, or omit for none.
            thread_id: Thread to compose into after replacement; omit to start a new thread.

        Returns:
            {"id": draft id, "message": {"id": new message id, "threadId"}}; send it with send_draft and re-read
            it with get_draft before sending.
        """
        candidate = self.config.model_copy(deep=True)
        if not isinstance(draft_id, str) or draft_id not in candidate.drafts:
            return _not_found()
        problem = self._validate_composition(candidate, to, cc, bcc, subject, body, thread_id)
        if problem is not None:
            return problem
        draft = candidate.drafts[draft_id]
        message = self._compose_message(candidate, to, cc or [], bcc or [], subject, body, thread_id)
        candidate.messages.pop(draft.message_id, None)
        candidate.messages[message.id] = message
        draft.message_id = message.id
        draft.thread_id = message.thread_id
        candidate.drafts[draft_id] = draft
        self.config = self._commit(candidate)
        return {"id": draft_id, "message": {"id": message.id, "threadId": message.thread_id}}

    @tool
    def discard_draft(self, draft_id: str) -> dict:
        """Deletes a staged draft and its unsent message so nothing wrong is ever sent.

        This is the recovery path for a composition caught before send; nothing enters SENT, list_messages or
        any thread, and the discarded message id stops resolving. A sent message cannot be discarded.

        Args:
            draft_id: Draft id from create_draft, update_draft or list_drafts; an unknown id refuses 404.

        Returns:
            An empty object {} on success, or a 404 error envelope when the draft id is unknown.
        """
        candidate = self.config.model_copy(deep=True)
        if not isinstance(draft_id, str) or draft_id not in candidate.drafts:
            return _not_found()
        draft = candidate.drafts.pop(draft_id)
        candidate.messages.pop(draft.message_id, None)
        self.config = self._commit(candidate)
        return {}

    @tool
    def send_draft(self, draft_id: str) -> dict:
        """Sends a staged draft as the final, immutable channel return or hold note.

        The draft's message becomes SENT and immutable with internalDate stamped from the mailbox clock and a
        Date header in America/New_York; the draft is consumed and leaves list_drafts. A draft composed with a
        thread_id is appended to that thread, otherwise a new thread is created whose id equals the message id.
        No prior mail is edited and no recipient, tag or content check is made, so a 200 proves only storage:
        verify the stored recipient, subject, body and send time with get_message.

        Args:
            draft_id: Draft id from create_draft, update_draft or list_drafts; an unknown id refuses 404, and a
                stored address that no longer parses refuses 400 with the draft intact.

        Returns:
            {"id", "threadId", "labelIds": ["SENT"]} with no To, Subject or body echoed, or an error envelope;
            read the message back with get_message before treating the return as correct.
        """
        candidate = self.config.model_copy(deep=True)
        if not isinstance(draft_id, str) or draft_id not in candidate.drafts:
            return _not_found()
        draft = candidate.drafts[draft_id]
        message = candidate.messages.get(draft.message_id)
        if message is None:
            return _not_found()

        to_items = _split_address_list(self._header_value(message, "To") or "")
        if not to_items or any(not _is_mailbox(item) for item in to_items):
            return _invalid("Invalid To header")
        for name, label in (("Cc", "Invalid Cc header"), ("Bcc", "Invalid Bcc header")):
            stored = self._header_value(message, name)
            if stored is not None:
                items = _split_address_list(stored)
                if not items or any(not _is_mailbox(item) for item in items):
                    return _invalid(label)

        send_ms = _now_ms(candidate.current_time)
        stamped: List[Header] = []
        date_added = False
        for header in message.headers:
            stamped.append(header)
            if header.name == "Subject" and not date_added:
                stamped.append(Header(name="Date", value=_http_date(send_ms)))
                date_added = True
        if not date_added:
            stamped.append(Header(name="Date", value=_http_date(send_ms)))
        message.headers = stamped
        message.label_ids = ["SENT"]
        message.internal_date = str(send_ms)
        message.size_estimate = _size_estimate(stamped, message.body_size)

        candidate.mailbox.history_id_counter += 1
        history_id = str(candidate.mailbox.history_id_counter)
        thread = candidate.threads.get(message.thread_id)
        if thread is None:
            candidate.threads[message.thread_id] = Thread(
                id=message.thread_id, history_id=history_id, message_ids=[message.id]
            )
        else:
            if message.id not in thread.message_ids:
                thread.message_ids.append(message.id)
            thread.history_id = history_id

        candidate.drafts.pop(draft_id, None)
        self.config = self._commit(candidate)
        return {"id": message.id, "threadId": message.thread_id, "labelIds": ["SENT"]}


TOOL_CLASS = CampaignMail
