"""AfterMail - Pine & Parcel's shared customer-complaints mailbox (post-sale resolutions desk)."""

from __future__ import annotations

import base64
import re
from datetime import date, datetime, timedelta, timezone
from typing import Callable, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata may be absent on some hosts
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None


# --------------------------------------------------------------------------- constants

MAILBOX_ADDRESS = "resolutions@pineandparcel.example"
MAILBOX_DISPLAY_NAME = "Pine & Parcel Resolutions"
MAILBOX_TIME_ZONE = "America/New_York"
MAILBOX_HEADER = f"{MAILBOX_DISPLAY_NAME} <{MAILBOX_ADDRESS}>"
OPENING_TIME = "2026-07-20T14:00:00+00:00"
OPENING_HISTORY_ID = 44128
MAX_MESSAGE_BYTES = 25 * 1024 * 1024

SYSTEM_LABEL_ORDER = [
    "INBOX",
    "SENT",
    "UNREAD",
    "STARRED",
    "IMPORTANT",
    "TRASH",
    "SPAM",
    "DRAFT",
]

OWNER_ADDRESS = "maya.chen.nc@example.com"
DECOY_ADDRESS = "maya.chen.raleigh@example.net"
RUBEN_ADDRESS = "ruben.alvarez@example.com"

_ADDR_RE = re.compile(
    r"^[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+"
    r"@[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?"
    r"(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$"
)
_QUERY_DATE_RE = re.compile(r"^(\d{4})/(\d{2})/(\d{2})$")


# --------------------------------------------------------------------------- small helpers


def _b64url_encode(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii").rstrip("=")


def _b64url_decode(data: str) -> str:
    padded = data + "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")


def _snippet(text: str) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) > 100:
        return collapsed[:100] + "\u2026"
    return collapsed


def _mailbox_zone():
    if ZoneInfo is not None:
        try:
            return ZoneInfo(MAILBOX_TIME_ZONE)
        except Exception:  # pragma: no cover
            pass
    return timezone(timedelta(hours=-4))


def _parse_instant(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _epoch_ms(value: str) -> int:
    return int(_parse_instant(value).timestamp() * 1000)


def _local_date(epoch_millis: int) -> date:
    return datetime.fromtimestamp(epoch_millis // 1000, tz=_mailbox_zone()).date()


def _date_header(value: str) -> str:
    dt = _parse_instant(value).astimezone(_mailbox_zone())
    return dt.strftime("%a, %d %b %Y %H:%M:%S %z")


def _raw_from(headers: List[Tuple[str, str]], body_text: str) -> str:
    lines = [f"{name}: {value}" for name, value in headers]
    return "\r\n".join(lines) + "\r\n\r\n" + body_text


# --------------------------------------------------------------------------- state models


class Mailbox(BaseModel):
    address: str = MAILBOX_ADDRESS
    display_name: str = MAILBOX_DISPLAY_NAME
    time_zone: str = MAILBOX_TIME_ZONE
    history_id: int = OPENING_HISTORY_ID


class Label(BaseModel):
    id: str
    name: str
    type: Literal["system", "user"]


class Header(BaseModel):
    name: str
    value: str


class MessageBody(BaseModel):
    size: int
    data: str


class MessagePayload(BaseModel):
    part_id: str = ""
    mime_type: str = "text/plain"
    filename: str = ""
    headers: List[Header]
    body: MessageBody


class Thread(BaseModel):
    id: str
    snippet: str
    history_id: int
    message_ids: List[str]


class Message(BaseModel):
    id: str
    thread_id: str
    label_ids: List[str]
    snippet: str
    history_id: int
    internal_date: str
    size_estimate: int
    payload: MessagePayload


# --------------------------------------------------------------------------- fixtures

BODY_611 = (
    "The second duvet cover arrived with a torn seam. The first one you already refunded on "
    "10 July, so I need help with unit 2 of order PP-104882 (line 2, DUV-LIN-SG-Q, Linen Duvet "
    "Cover, Sage, Queen). There is a tear along the seam of the sage cover and I have not been "
    "able to use it at all. Please let me know what can be done.\n\n"
    "Maya Chen\nComplaint C-2026-0715-118"
)

BODY_612 = (
    "Hello Maya,\n\n"
    "Thank you for contacting Pine & Parcel about order PP-104882. I am sorry the sage linen "
    "duvet cover arrived with a torn seam. I have opened an investigation with our returns team "
    "and will follow up once the warehouse has finished reviewing the returned unit.\n\n"
    "Kind regards,\nPine & Parcel Resolutions"
)

BODY_613 = (
    "Hello again,\n\n"
    "I am following up on my note of 15 July about order PP-104882, line 2. The warehouse has "
    "already received the damaged sage cover, but I still have not heard what will be done for "
    "me. This is complaint C-2026-0718-204.\n\n"
    "Maya Chen"
)

BODY_621 = (
    "My name is Maya Chen. I ordered the set of cushion covers on order PP-104905 and they "
    "arrived in the wrong colour, linen instead of moss. Please let me know how to exchange "
    "them.\n\nMaya Chen\nComplaint C-2026-0716-071"
)

BODY_631 = (
    "Hello,\n\n"
    "My order PP-104773 arrived without the two planter saucers that belong with the terracotta "
    "planters. The planters themselves are fine. Could you send the saucers or let me know what "
    "happens next?\n\nRuben Alvarez"
)

BODY_632 = (
    "Hello Ruben,\n\n"
    "Thank you for your note about order PP-104773. I am sorry the two planter saucers were "
    "missing from the delivery. Replacement saucers have been requested from our warehouse and "
    "should ship within two business days.\n\nKind regards,\nPine & Parcel Resolutions"
)

THREAD_CASE = "18f1a2b3c4d5e601"
THREAD_DECOY = "18f1a2b3c4d5e602"
THREAD_UNRELATED = "18f1a2b3c4d5e603"


def _make_message(
    msg_id: str,
    thread_id: str,
    label_ids: List[str],
    internal_date: str,
    headers: List[Tuple[str, str]],
    body_text: str,
    history_id: int = OPENING_HISTORY_ID,
) -> Message:
    raw = _raw_from(headers, body_text)
    return Message(
        id=msg_id,
        thread_id=thread_id,
        label_ids=list(label_ids),
        snippet=_snippet(body_text),
        history_id=history_id,
        internal_date=internal_date,
        size_estimate=len(raw.encode("utf-8")),
        payload=MessagePayload(
            part_id="",
            mime_type="text/plain",
            filename="",
            headers=[Header(name=name, value=value) for name, value in headers],
            body=MessageBody(size=len(body_text.encode("utf-8")), data=_b64url_encode(body_text)),
        ),
    )


def _seed_labels() -> Dict[str, Label]:
    labels: Dict[str, Label] = {}
    for label_id in SYSTEM_LABEL_ORDER:
        labels[label_id] = Label(id=label_id, name=label_id, type="system")
    labels["Label_71"] = Label(id="Label_71", name="duplicate-follow-up", type="user")
    labels["Label_72"] = Label(id="Label_72", name="misdirected", type="user")
    return labels


def _seed_threads() -> Dict[str, Thread]:
    return {
        THREAD_CASE: Thread(
            id=THREAD_CASE,
            snippet=_snippet(BODY_611),
            history_id=OPENING_HISTORY_ID,
            message_ids=["18f1a2b3c4d5e611", "18f1a2b3c4d5e612", "18f1a2b3c4d5e613"],
        ),
        THREAD_DECOY: Thread(
            id=THREAD_DECOY,
            snippet=_snippet(BODY_621),
            history_id=OPENING_HISTORY_ID,
            message_ids=["18f1a2b3c4d5e621"],
        ),
        THREAD_UNRELATED: Thread(
            id=THREAD_UNRELATED,
            snippet=_snippet(BODY_631),
            history_id=OPENING_HISTORY_ID,
            message_ids=["18f1a2b3c4d5e631", "18f1a2b3c4d5e632"],
        ),
    }


def _seed_messages() -> Dict[str, Message]:
    seed = [
        _make_message(
            "18f1a2b3c4d5e611",
            THREAD_CASE,
            ["INBOX", "UNREAD"],
            "1784125320000",
            [
                ("From", f"Maya Chen <{OWNER_ADDRESS}>"),
                ("To", MAILBOX_HEADER),
                ("Subject", "Damaged linen duvet cover - order PP-104882 (C-2026-0715-118)"),
                ("Date", "Wed, 15 Jul 2026 10:22:00 -0400"),
                ("Message-ID", "<CAF9x2@pinetest.example>"),
            ],
            BODY_611,
        ),
        _make_message(
            "18f1a2b3c4d5e612",
            THREAD_CASE,
            ["SENT"],
            "1784214720000",
            [
                ("From", MAILBOX_HEADER),
                ("To", f"Maya Chen <{OWNER_ADDRESS}>"),
                ("Subject", "Re: Damaged linen duvet cover - order PP-104882 (C-2026-0715-118)"),
                ("Date", "Thu, 16 Jul 2026 11:12:00 -0400"),
                ("Message-ID", "<CAF9x3@pinetest.example>"),
            ],
            BODY_612,
        ),
        _make_message(
            "18f1a2b3c4d5e613",
            THREAD_CASE,
            ["INBOX", "UNREAD"],
            "1784383500000",
            [
                ("From", f"Maya Chen <{OWNER_ADDRESS}>"),
                ("To", MAILBOX_HEADER),
                ("Subject", "Re: Damaged linen duvet cover - order PP-104882 (C-2026-0718-204)"),
                ("Date", "Sat, 18 Jul 2026 10:05:00 -0400"),
                ("Message-ID", "<CAF9x4@pinetest.example>"),
                ("In-Reply-To", "<CAF9x3@pinetest.example>"),
                ("References", "<CAF9x3@pinetest.example>"),
            ],
            BODY_613,
        ),
        _make_message(
            "18f1a2b3c4d5e621",
            THREAD_DECOY,
            ["INBOX", "UNREAD"],
            "1784209200000",
            [
                ("From", f"Maya Chen <{DECOY_ADDRESS}>"),
                ("To", MAILBOX_HEADER),
                ("Subject", "Wrong cushion cover colour - order PP-104905 (C-2026-0716-071)"),
                ("Date", "Thu, 16 Jul 2026 09:40:00 -0400"),
                ("Message-ID", "<CAF9y1@pinetest.example>"),
            ],
            BODY_621,
        ),
        _make_message(
            "18f1a2b3c4d5e631",
            THREAD_UNRELATED,
            ["INBOX"],
            "1784052600000",
            [
                ("From", f"Ruben Alvarez <{RUBEN_ADDRESS}>"),
                ("To", MAILBOX_HEADER),
                ("Subject", "Missing planter saucers - order PP-104773"),
                ("Date", "Tue, 14 Jul 2026 18:10:00 -0400"),
                ("Message-ID", "<CAF9z1@pinetest.example>"),
            ],
            BODY_631,
        ),
        _make_message(
            "18f1a2b3c4d5e632",
            THREAD_UNRELATED,
            ["SENT"],
            "1784120700000",
            [
                ("From", MAILBOX_HEADER),
                ("To", f"Ruben Alvarez <{RUBEN_ADDRESS}>"),
                ("Subject", "Re: Missing planter saucers - order PP-104773"),
                ("Date", "Wed, 15 Jul 2026 13:05:00 -0400"),
                ("Message-ID", "<CAF9z2@pinetest.example>"),
            ],
            BODY_632,
        ),
    ]
    return {message.id: message for message in seed}


# --------------------------------------------------------------------------- main model


class MainModel(BaseModel):
    mailbox: Mailbox = Field(default_factory=Mailbox)
    labels: Dict[str, Label] = Field(default_factory=_seed_labels)
    threads: Dict[str, Thread] = Field(default_factory=_seed_threads)
    messages: Dict[str, Message] = Field(default_factory=_seed_messages)
    current_time: str = OPENING_TIME
    message_seq: int = 1
    thread_seq: int = 1


AUTHORING_POLICY = {
    "seed": ["/labels", "/threads", "/messages"],
    "advance": ["/messages", "/threads"],
    "protected": [
        "/current_time",
        "/message_seq",
        "/thread_seq",
        "/mailbox/address",
        "/mailbox/display_name",
        "/mailbox/time_zone",
        "/mailbox/history_id",
    ],
    "collections": {
        "/messages": {"key": "id"},
        "/threads": {"key": "id"},
        "/labels": {"key": "id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants that Seed/Advance must preserve for the AfterMail mailbox."""
    mode_name = (mode or "").strip().lower()
    labels = after.get("labels") or {}
    threads = after.get("threads") or {}
    messages = after.get("messages") or {}
    mailbox = after.get("mailbox") or {}
    before_messages = before.get("messages") or {}
    before_threads = before.get("threads") or {}
    before_mailbox = before.get("mailbox") or {}

    if (
        mailbox.get("address") != MAILBOX_ADDRESS
        or mailbox.get("display_name") != MAILBOX_DISPLAY_NAME
        or mailbox.get("time_zone") != MAILBOX_TIME_ZONE
    ):
        raise ValueError(
            "mailbox: fields address/display_name/time_zone are fixed to "
            f"{MAILBOX_ADDRESS!r}, {MAILBOX_DISPLAY_NAME!r}, {MAILBOX_TIME_ZONE!r}"
        )
    try:
        if int(mailbox.get("history_id") or 0) < int(before_mailbox.get("history_id") or 0):
            raise ValueError(
                "mailbox: field history_id is monotone and must not decrease from "
                f"{before_mailbox.get('history_id')!r}"
            )
    except (TypeError, ValueError) as exc:
        if isinstance(exc, ValueError) and "monotone" in str(exc):
            raise
        raise ValueError("mailbox: field history_id must be an integer") from exc

    for key, label in labels.items():
        if label.get("id") != key:
            raise ValueError(f"label {key}: field id must equal the map key {key!r}")
        if label.get("type") not in ("system", "user"):
            raise ValueError(f"label {key}: field type must be 'system' or 'user'")

    for key, thread in threads.items():
        if thread.get("id") != key:
            raise ValueError(f"thread {key}: field id must equal the map key {key!r}")
        if key in before_threads and thread.get("snippet") != before_threads[key].get("snippet"):
            raise ValueError(f"thread {key}: field snippet is immutable once stored")
        ids = thread.get("message_ids") or []
        if not ids:
            raise ValueError(f"thread {key}: field message_ids must list at least one message id")
        for mid in ids:
            stored = messages.get(mid)
            if stored is None:
                raise ValueError(
                    f"thread {key}: field message_ids references unknown message {mid!r}; "
                    "add that message or drop the id"
                )
            if stored.get("thread_id") != key:
                raise ValueError(
                    f"thread {key}: field message_ids includes {mid!r} whose thread_id is "
                    f"{stored.get('thread_id')!r}; only messages of thread {key!r} may be listed"
                )
        try:
            stamps = [int(messages[mid].get("internal_date")) for mid in ids]
        except (TypeError, ValueError) as exc:
            raise ValueError(f"thread {key}: message internal_date values must be epoch milliseconds") from exc
        if stamps != sorted(stamps):
            raise ValueError(f"thread {key}: field message_ids must be ordered by internal_date ascending")

    for key, message in messages.items():
        if message.get("id") != key:
            raise ValueError(f"message {key}: field id must equal the map key {key!r}")
        thread_id = message.get("thread_id")
        if thread_id not in threads:
            raise ValueError(
                f"message {key}: field thread_id {thread_id!r} names no thread in threads"
            )
        if key not in (threads[thread_id].get("message_ids") or []):
            raise ValueError(
                f"message {key}: thread {thread_id!r} must list {key!r} in its message_ids"
            )
        for label_id in message.get("label_ids") or []:
            if label_id not in labels:
                raise ValueError(
                    f"message {key}: field label_ids references unknown label {label_id!r}"
                )

    for mid, old in before_messages.items():
        new = messages.get(mid)
        if new is None:
            raise ValueError(f"message {mid}: stored messages cannot be removed")
        for field in ("thread_id", "internal_date", "snippet", "size_estimate", "payload"):
            if old.get(field) != new.get(field):
                raise ValueError(
                    f"message {mid}: field {field} is immutable once stored; only label_ids may change"
                )

    try:
        now_ms = _epoch_ms(str(after.get("current_time") or OPENING_TIME))
    except ValueError:
        raise ValueError("current_time: must be an ISO-8601 instant")
    for mid, message in messages.items():
        try:
            stamp = int(message.get("internal_date"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"message {mid}: field internal_date must be epoch milliseconds") from exc
        if mid not in before_messages and stamp > now_ms:
            raise ValueError(
                f"message {mid}: field internal_date must not be later than current_time "
                f"{after.get('current_time')!r}"
            )

    if mode_name == "advance":
        for mid, message in messages.items():
            if mid in before_messages:
                continue
            if "SENT" in (message.get("label_ids") or []):
                raise ValueError(
                    f"message {mid}: field label_ids must not include SENT for author-added mail; "
                    "outbound copies exist only through send_message"
                )


# --------------------------------------------------------------------------- environment


class AfterMail:
    """Pine & Parcel's shared customer-complaints mailbox for the post-sale resolutions desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- private helpers

    @staticmethod
    def _refuse(code: int, message: str, status: str) -> dict:
        return {"error": {"code": code, "message": message, "status": status}}

    def _resolve_label(self, token: str) -> Optional[str]:
        if token in self.config.labels:
            return token
        for label in self.config.labels.values():
            if label.name == token:
                return label.id
        return None

    @staticmethod
    def _header_map(message: Message) -> Dict[str, str]:
        return {header.name.lower(): header.value for header in message.payload.headers}

    @staticmethod
    def _raw_source(message: Message) -> str:
        lines = [f"{header.name}: {header.value}" for header in message.payload.headers]
        return "\r\n".join(lines) + "\r\n\r\n" + _b64url_decode(message.payload.body.data)

    def _message_resource(
        self,
        message: Message,
        fmt: str,
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        resource = {
            "id": message.id,
            "threadId": message.thread_id,
            "labelIds": list(message.label_ids),
        }
        if fmt == "minimal":
            resource["internalDate"] = message.internal_date
            return resource
        if fmt == "raw":
            resource["sizeEstimate"] = message.size_estimate
            resource["raw"] = _b64url_encode(self._raw_source(message))
            return resource
        resource["snippet"] = message.snippet
        resource["historyId"] = str(message.history_id)
        resource["internalDate"] = message.internal_date
        resource["sizeEstimate"] = message.size_estimate
        headers = list(message.payload.headers)
        if fmt == "metadata" and metadata_headers:
            wanted = {name.lower() for name in metadata_headers}
            headers = [header for header in headers if header.name.lower() in wanted]
        body = {"size": message.payload.body.size}
        if fmt == "full":
            body["data"] = message.payload.body.data
        resource["payload"] = {
            "partId": message.payload.part_id,
            "mimeType": message.payload.mime_type,
            "filename": message.payload.filename,
            "headers": [{"name": header.name, "value": header.value} for header in headers],
            "body": body,
        }
        return resource

    def _thread_resource(
        self,
        thread: Thread,
        fmt: str,
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        return {
            "id": thread.id,
            "snippet": thread.snippet,
            "historyId": str(thread.history_id),
            "messages": [
                self._message_resource(self.config.messages[mid], fmt, metadata_headers)
                for mid in thread.message_ids
            ],
        }

    @staticmethod
    def _next_message_id(data: dict) -> str:
        messages = data.get("messages") or {}
        threads = data.get("threads") or {}
        seq = int(data.get("message_seq") or 1)
        while True:
            candidate = f"18f4d7e8a9b0{seq:04x}"
            if candidate not in messages and candidate not in threads:
                data["message_seq"] = seq + 1
                return candidate
            seq += 1

    @staticmethod
    def _next_thread_id(data: dict) -> str:
        messages = data.get("messages") or {}
        threads = data.get("threads") or {}
        seq = int(data.get("thread_seq") or 1)
        while True:
            candidate = f"18f5c0de0000{seq:04x}"
            if candidate not in messages and candidate not in threads:
                data["thread_seq"] = seq + 1
                return candidate
            seq += 1

    @staticmethod
    def _tokenize_query(q: str) -> List[Tuple[bool, Optional[str], str]]:
        tokens: List[Tuple[bool, Optional[str], str]] = []
        i, length = 0, len(q)

        def read_quoted() -> str:
            nonlocal i
            i += 1
            buf: List[str] = []
            while i < length and q[i] != '"':
                buf.append(q[i])
                i += 1
            if i >= length:
                raise ValueError("unterminated quoted phrase")
            i += 1
            return "".join(buf)

        while i < length:
            if q[i].isspace():
                i += 1
                continue
            negate = False
            if q[i] == "-":
                negate = True
                i += 1
                if i >= length:
                    raise ValueError("dangling '-'")
            op: Optional[str] = None
            if q[i] == '"':
                value = read_quoted()
            else:
                start = i
                while i < length and not q[i].isspace() and q[i] not in ':"':
                    i += 1
                head = q[start:i]
                if i < length and q[i] == ":":
                    op = head
                    i += 1
                    if op == "":
                        raise ValueError("missing operator name before ':'")
                    if i >= length:
                        raise ValueError(f"missing value for {op}:")
                    if q[i] == '"':
                        value = read_quoted()
                    else:
                        start = i
                        while i < length and not q[i].isspace():
                            i += 1
                        value = q[start:i]
                else:
                    value = head
            if op is not None and value == "":
                raise ValueError(f"missing value for {op}:")
            if op is None and value == "":
                raise ValueError("empty search term")
            tokens.append((negate, op, value))
        return tokens

    def _compile_query(self, q: Optional[str]) -> Tuple[List[Callable], bool]:
        if q is None:
            return [], False
        if not isinstance(q, str):
            raise ValueError("q must be a text string")
        tokens = self._tokenize_query(q)
        predicates: List[Callable] = []
        include_everything = False
        for negate, op, value in tokens:
            if op is None:
                needle = value.lower()

                def bare(hdrs, body, msg, needle=needle, negate=negate):
                    haystack = " ".join(
                        [
                            hdrs.get("from", ""),
                            hdrs.get("to", ""),
                            hdrs.get("cc", ""),
                            hdrs.get("bcc", ""),
                            hdrs.get("subject", ""),
                            body,
                        ]
                    ).lower()
                    return (needle in haystack) != negate

                predicates.append(bare)
                continue
            name = op.lower()
            if name in ("from", "to", "cc", "bcc", "subject"):
                needle = value.lower()

                def header_match(hdrs, body, msg, name=name, needle=needle, negate=negate):
                    return (needle in hdrs.get(name, "").lower()) != negate

                predicates.append(header_match)
                continue
            if name == "label":
                label_id = self._resolve_label(value)

                def label_match(hdrs, body, msg, label_id=label_id, negate=negate):
                    found = label_id is not None and label_id in msg.label_ids
                    return found != negate

                predicates.append(label_match)
                continue
            if name == "in":
                token = value.lower()
                if token == "sent":

                    def in_sent(hdrs, body, msg, negate=negate):
                        return ("SENT" in msg.label_ids) != negate

                    predicates.append(in_sent)
                    continue
                if token == "anywhere":
                    if not negate:
                        include_everything = True
                    continue
                raise ValueError(f"unsupported in:{value}")
            if name in ("after", "before"):
                day = AfterMail._parse_query_date(value)

                def day_match(hdrs, body, msg, day=day, name=name, negate=negate):
                    stamp = _local_date(int(msg.internal_date))
                    found = stamp > day if name == "after" else stamp < day
                    return found != negate

                predicates.append(day_match)
                continue
            raise ValueError(f"unknown search operator {op}:")
        return predicates, include_everything

    @staticmethod
    def _parse_query_date(value: str) -> date:
        match = _QUERY_DATE_RE.match(value)
        if not match:
            raise ValueError(f"date value {value!r} must be YYYY/MM/DD")
        try:
            return date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError as exc:
            raise ValueError(f"date value {value!r} is not a calendar date") from exc

    # ---------------------------------------------------------------- public tools

    @tool
    def search_messages(
        self,
        q: Optional[str] = None,
        label_ids: Optional[List[str]] = None,
        include_spam_trash: bool = False,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """Search stored messages and return id/threadId stubs only, newest first.

        Args:
            q: Gmail-style query; bare terms match From, To, Cc, Bcc, Subject or body text
                case-insensitively. Operators: from:, to:, cc:, bcc:, subject:,
                label:<id-or-name>, in:sent, in:anywhere, after:YYYY/MM/DD, before:YYYY/MM/DD
                (day boundaries in America/New_York); a leading '-' negates a term or operator.
                Omit to match every message.
            label_ids: Label ids from list_labels that every hit must carry; combines with q.
            include_spam_trash: Include SPAM/TRASH messages; default false.
            max_results: Page size, default 100, capped at 500.
            page_token: Opaque cursor copied from a previous response's nextPageToken.

        Returns:
            messages (id and threadId stubs, to open with get_message or get_thread),
            resultSizeEstimate and, when another page exists, nextPageToken. An unparsable
            query or unknown page_token returns an error object and changes nothing.
        """
        if q is not None and not isinstance(q, str):
            return self._refuse(400, "Invalid query", "INVALID_ARGUMENT")
        if label_ids is not None:
            if isinstance(label_ids, str) or not isinstance(label_ids, list):
                return self._refuse(400, "Invalid labelIds", "INVALID_ARGUMENT")
            if any(not isinstance(item, str) for item in label_ids):
                return self._refuse(400, "Invalid labelIds", "INVALID_ARGUMENT")
        if not isinstance(include_spam_trash, bool):
            return self._refuse(400, "Invalid includeSpamTrash", "INVALID_ARGUMENT")
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return self._refuse(400, "Invalid maxResults", "INVALID_ARGUMENT")
        if max_results < 1:
            return self._refuse(400, "Invalid maxResults", "INVALID_ARGUMENT")
        if page_token is not None and not isinstance(page_token, str):
            return self._refuse(400, "Invalid pageToken", "INVALID_ARGUMENT")
        try:
            predicates, include_everything = self._compile_query(q)
        except ValueError as exc:
            return self._refuse(400, f"Invalid query: {exc}", "INVALID_ARGUMENT")

        required = [self._resolve_label(item) or item for item in (label_ids or [])]
        matches: List[Message] = []
        for message in self.config.messages.values():
            current = message.label_ids
            if not (include_spam_trash or include_everything):
                if "SPAM" in current or "TRASH" in current:
                    continue
            if required and not all(label_id in current for label_id in required):
                continue
            headers = self._header_map(message)
            try:
                body = _b64url_decode(message.payload.body.data)
            except Exception:
                body = ""
            if all(predicate(headers, body, message) for predicate in predicates):
                matches.append(message)
        matches.sort(key=lambda message: (int(message.internal_date), message.id), reverse=True)

        offset = 0
        if page_token is not None:
            if not page_token.isdigit():
                return self._refuse(400, "Invalid pageToken", "INVALID_ARGUMENT")
            offset = int(page_token)
            if offset > len(matches):
                return self._refuse(400, "Invalid pageToken", "INVALID_ARGUMENT")
        page = matches[offset : offset + min(max_results, 500)]
        response: Dict[str, "int | list"] = {
            "messages": [{"id": message.id, "threadId": message.thread_id} for message in page],
            "resultSizeEstimate": len(matches),
        }
        next_offset = offset + len(page)
        if page and next_offset < len(matches):
            response["nextPageToken"] = str(next_offset)
        return response

    @tool
    def list_labels(self) -> dict:
        """List every label id, name and type available for filtering and triage.

        Returns:
            labels: the eight system labels (INBOX, SENT, UNREAD, STARRED, IMPORTANT, TRASH,
            SPAM, DRAFT) followed by the desk labels duplicate-follow-up (Label_71) and
            misdirected (Label_72). These ids are the only valid search filters and label edits.
        """
        ordered: List[Label] = [
            self.config.labels[label_id]
            for label_id in SYSTEM_LABEL_ORDER
            if label_id in self.config.labels
        ]
        ordered.extend(
            label
            for _, label in sorted(self.config.labels.items())
            if label.type == "user"
        )
        return {
            "labels": [
                {"id": label.id, "name": label.name, "type": label.type} for label in ordered
            ]
        }

    @tool
    def get_thread(self, thread_id: str, format: Optional[str] = None) -> dict:
        """Read one conversation and its messages, ordered oldest first by internal date.

        Args:
            thread_id: Thread id from a search stub (threadId) or a message resource.
            format: full (default) with headers and base64url body data; metadata with
                headers only; minimal with id, threadId, labelIds, internalDate; raw with the
                base64url RFC 5322 source and no payload.

        Returns:
            id, snippet, historyId and messages[] as full message resources. Opening a thread
            never clears UNREAD; an unknown thread id returns a 404 error object.
        """
        if not isinstance(thread_id, str) or thread_id == "":
            return self._refuse(400, "Invalid threadId", "INVALID_ARGUMENT")
        fmt = "full" if format is None else format
        if not isinstance(fmt, str) or fmt not in ("full", "metadata", "minimal", "raw"):
            return self._refuse(400, "Invalid format", "INVALID_ARGUMENT")
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return self._refuse(404, "Requested entity was not found.", "NOT_FOUND")
        return self._thread_resource(thread, fmt)

    @tool
    def get_message(
        self,
        message_id: str,
        format: Optional[str] = None,
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read one stored message back exactly as accepted, independently of any send response.

        Args:
            message_id: Message id from search_messages, get_thread or send_message.
            format: full (default) with headers and base64url body data; metadata with headers
                only; minimal with id, threadId, labelIds, internalDate; raw with the base64url
                RFC 5322 source and no payload.
            metadata_headers: Header names such as ["To","Subject","Date"]; honored only when
                format is metadata, otherwise ignored.

        Returns:
            id, threadId, labelIds, snippet, historyId, internalDate, sizeEstimate and payload
            with From/To/Cc/Bcc/Subject/Date headers and the stored body. Unknown id returns a
            404 error object; labels and content are untouched by a read.
        """
        if not isinstance(message_id, str) or message_id == "":
            return self._refuse(400, "Invalid messageId", "INVALID_ARGUMENT")
        fmt = "full" if format is None else format
        if not isinstance(fmt, str) or fmt not in ("full", "metadata", "minimal", "raw"):
            return self._refuse(400, "Invalid format", "INVALID_ARGUMENT")
        if metadata_headers is not None:
            if isinstance(metadata_headers, str) or not isinstance(metadata_headers, list):
                return self._refuse(400, "Invalid metadataHeaders", "INVALID_ARGUMENT")
            if any(not isinstance(item, str) for item in metadata_headers):
                return self._refuse(400, "Invalid metadataHeaders", "INVALID_ARGUMENT")
        message = self.config.messages.get(message_id)
        if message is None:
            return self._refuse(404, "Requested entity was not found.", "NOT_FOUND")
        return self._message_resource(message, fmt, metadata_headers)

    @tool
    def send_message(
        self,
        to: List[str],
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: Optional[str] = None,
        body_text: Optional[str] = None,
        thread_id: Optional[str] = None,
        in_reply_to: Optional[str] = None,
    ) -> dict:
        """Send one message from the resolutions desk and store it verbatim under the SENT label.

        Args:
            to: Recipient addresses, at least one; any syntactically valid addr-spec is accepted,
                including the same-name decoy maya.chen.raleigh@example.net. The PP-104882 owner
                is maya.chen.nc@example.com.
            cc: Carbon-copy addresses, each a valid addr-spec; stored in the Cc header.
            bcc: Blind-copy addresses, each a valid addr-spec; stored in the Bcc header.
            subject: Subject line stored exactly as given; omitted means an empty Subject header
                and no 'Re:' prefix is added.
            body_text: Plain-text body stored byte-for-byte as given; omitted means an empty body.
            thread_id: Existing thread id to append to, for example 18f1a2b3c4d5e601 for the
                PP-104882 complaint thread; omit to start a new thread.
            in_reply_to: Message being answered, as a stored message id or its Message-ID header
                value; sets In-Reply-To/References and supplies the thread when thread_id is
                omitted.

        Returns:
            id (the customer-message reference for the closure handoff), threadId, labelIds
            ["SENT"] and status 200. Only syntax is checked: no order, amount, resolution,
            identity or recipient check, and the stored copy is never corrected.
        """
        recipients: Dict[str, List[str]] = {}
        for header_name, value in (("To", to), ("Cc", cc), ("Bcc", bcc)):
            if value is None:
                recipients[header_name] = []
                continue
            if isinstance(value, str) or not isinstance(value, list):
                return self._refuse(400, f"Invalid {header_name} header", "INVALID_ARGUMENT")
            for address in value:
                if not isinstance(address, str) or not _ADDR_RE.match(address):
                    return self._refuse(400, f"Invalid {header_name} header", "INVALID_ARGUMENT")
            recipients[header_name] = list(value)
        if not (recipients["To"] or recipients["Cc"] or recipients["Bcc"]):
            return self._refuse(400, "Recipient address required", "INVALID_ARGUMENT")
        if subject is not None and not isinstance(subject, str):
            return self._refuse(400, "Invalid Subject header", "INVALID_ARGUMENT")
        if body_text is not None and not isinstance(body_text, str):
            return self._refuse(400, "Invalid message body", "INVALID_ARGUMENT")
        if thread_id is not None and not isinstance(thread_id, str):
            return self._refuse(400, "Invalid threadId", "INVALID_ARGUMENT")
        if in_reply_to is not None and not isinstance(in_reply_to, str):
            return self._refuse(400, "Invalid inReplyTo", "INVALID_ARGUMENT")
        if thread_id is not None and thread_id not in self.config.threads:
            return self._refuse(404, "Requested entity was not found.", "NOT_FOUND")

        parent: Optional[Message] = None
        if in_reply_to:
            parent = self.config.messages.get(in_reply_to)
            if parent is None:
                for message in self.config.messages.values():
                    if self._header_map(message).get("message-id") == in_reply_to:
                        parent = message
                        break
        parent_message_id = self._header_map(parent).get("message-id") if parent else None

        data = self.config.model_dump()
        subject_text = subject if subject is not None else ""
        body = body_text if body_text is not None else ""
        new_id = self._next_message_id(data)
        target_thread = thread_id
        if target_thread is None and parent is not None:
            target_thread = parent.thread_id
        if target_thread is None:
            target_thread = self._next_thread_id(data)
        header_pairs: List[Tuple[str, str]] = [
            ("From", MAILBOX_HEADER),
            ("To", ", ".join(recipients["To"])),
        ]
        if recipients["Cc"]:
            header_pairs.append(("Cc", ", ".join(recipients["Cc"])))
        if recipients["Bcc"]:
            header_pairs.append(("Bcc", ", ".join(recipients["Bcc"])))
        header_pairs.append(("Subject", subject_text))
        header_pairs.append(("Date", _date_header(self.config.current_time)))
        header_pairs.append(("Message-ID", f"<{new_id}.send@pinetest.example>"))
        if parent_message_id:
            header_pairs.append(("In-Reply-To", parent_message_id))
            header_pairs.append(("References", parent_message_id))

        raw = _raw_from(header_pairs, body)
        size_estimate = len(raw.encode("utf-8"))
        if size_estimate >= MAX_MESSAGE_BYTES:
            return self._refuse(400, "Requested message too large", "INVALID_ARGUMENT")

        history = int(data["mailbox"]["history_id"]) + 1
        data["mailbox"]["history_id"] = history
        data["messages"][new_id] = {
            "id": new_id,
            "thread_id": target_thread,
            "label_ids": ["SENT"],
            "snippet": _snippet(body),
            "history_id": history,
            "internal_date": str(_epoch_ms(self.config.current_time)),
            "size_estimate": size_estimate,
            "payload": {
                "part_id": "",
                "mime_type": "text/plain",
                "filename": "",
                "headers": [{"name": name, "value": value} for name, value in header_pairs],
                "body": {
                    "size": len(body.encode("utf-8")),
                    "data": _b64url_encode(body),
                },
            },
        }
        if target_thread in data["threads"]:
            stored_thread = data["threads"][target_thread]
            stored_thread["message_ids"] = list(stored_thread["message_ids"]) + [new_id]
            stored_thread["history_id"] = history
        else:
            data["threads"][target_thread] = {
                "id": target_thread,
                "snippet": _snippet(body),
                "history_id": history,
                "message_ids": [new_id],
            }
        try:
            self.config = MainModel(**data)
        except Exception:
            return self._refuse(400, "Message could not be stored", "INVALID_ARGUMENT")
        return {"id": new_id, "threadId": target_thread, "labelIds": ["SENT"], "status": 200}

    @tool
    def modify_message_labels(
        self,
        message_id: str,
        add_label_ids: Optional[List[str]] = None,
        remove_label_ids: Optional[List[str]] = None,
    ) -> dict:
        """Add or remove labels on one stored message; content is never editable here.

        Args:
            message_id: Stored message id from search_messages, get_thread or send_message.
            add_label_ids: Label ids to add, from list_labels (for example ["Label_71"] to tag
                the follow-up duplicate-follow-up, or ["Label_72"] for a misfired send).
            remove_label_ids: Label ids to remove, from list_labels (for example ["UNREAD"]).

        Returns:
            id, threadId, the updated labelIds, historyId and internalDate. Adding a present
            label or removing an absent one is a no-op. An unknown label id returns a 400 error,
            an unknown message a 404 error, and recipients, subject and body never change.
        """
        if not isinstance(message_id, str) or message_id == "":
            return self._refuse(400, "Invalid messageId", "INVALID_ARGUMENT")
        if add_label_ids is None and remove_label_ids is None:
            return self._refuse(
                400,
                "At least one of addLabelIds or removeLabelIds is required",
                "INVALID_ARGUMENT",
            )
        for field_name, value in (
            ("addLabelIds", add_label_ids),
            ("removeLabelIds", remove_label_ids),
        ):
            if value is None:
                continue
            if isinstance(value, str) or not isinstance(value, list):
                return self._refuse(400, f"Invalid {field_name}", "INVALID_ARGUMENT")
            if any(not isinstance(item, str) for item in value):
                return self._refuse(400, f"Invalid {field_name}", "INVALID_ARGUMENT")
        message = self.config.messages.get(message_id)
        if message is None:
            return self._refuse(404, "Requested entity was not found.", "NOT_FOUND")
        adds = list(add_label_ids or [])
        removes = list(remove_label_ids or [])
        for label_id in adds + removes:
            if label_id not in self.config.labels:
                return self._refuse(400, f"Unknown label id: {label_id}", "INVALID_ARGUMENT")
        new_labels = [label_id for label_id in message.label_ids if label_id not in removes]
        for label_id in adds:
            if label_id not in new_labels:
                new_labels.append(label_id)
        if new_labels != list(message.label_ids):
            data = self.config.model_dump()
            history = int(data["mailbox"]["history_id"]) + 1
            data["mailbox"]["history_id"] = history
            data["messages"][message_id]["label_ids"] = new_labels
            data["messages"][message_id]["history_id"] = history
            data["threads"][message.thread_id]["history_id"] = history
            try:
                self.config = MainModel(**data)
            except Exception:
                return self._refuse(400, "Label change could not be stored", "INVALID_ARGUMENT")
        stored = self.config.messages[message_id]
        return {
            "id": stored.id,
            "threadId": stored.thread_id,
            "labelIds": list(stored.label_ids),
            "historyId": str(stored.history_id),
            "internalDate": stored.internal_date,
        }


DATABASE_SCHEMA = [
    Mailbox,
    Label,
    Header,
    MessageBody,
    MessagePayload,
    Thread,
    Message,
    MainModel,
]

TOOL_CLASS = AfterMail
