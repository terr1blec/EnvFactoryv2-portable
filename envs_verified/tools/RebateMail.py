"""RebateMail: the vendor-communications mailbox of Halbrook Components' Q2 2026 rebate desk."""

import base64
import binascii
import re
from datetime import datetime, timezone
from typing import Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

MAILBOX_ADDRESS = "rebate.desk@halbrook-components.example"
MAILBOX_DISPLAY_NAME = "Halbrook Rebate Desk"
OPENING_TIME = "2026-07-20T14:00:00+00:00"

SystemLabel = Literal["INBOX", "SENT", "DRAFT", "UNREAD", "STARRED", "IMPORTANT", "TRASH", "SPAM"]
SYSTEM_LABELS = ("INBOX", "SENT", "DRAFT", "UNREAD", "STARRED", "IMPORTANT", "TRASH", "SPAM")
SEARCH_LOCATIONS = {"sent": "SENT", "draft": "DRAFT", "inbox": "INBOX", "spam": "SPAM", "trash": "TRASH"}

_HEX16 = re.compile(r"^[0-9a-f]{16}$")
_DRAFT_ID = re.compile(r"^r-[0-9a-f]{16}$")
_HEADER_NAME = re.compile(r"^[A-Za-z0-9!#$%&'*+\-.^_`|~]+$")
_ADDR_SPEC = re.compile(r"[^\s@<>,\"]+@[^\s@<>,\"]+")
_QUERY_TOKEN = re.compile(r'"([^"]*)"|(\S+)')
_ID_MIXER = 0x9E3779B97F4A7C15
_ID_BIAS = 0x5DEECE66D


# --------------------------------------------------------------------------- #
# pure helpers
# --------------------------------------------------------------------------- #
def _b64url_encode(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode("utf-8")).decode("ascii")


def _b64url_decode(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("raw must be a base64url string")
    compact = re.sub(r"[ \t\r\n]+", "", value)
    if not compact:
        raise ValueError("raw is empty")
    compact = compact.replace("+", "-").replace("/", "_")
    padding = (-len(compact)) % 4
    try:
        data = base64.b64decode(compact + "=" * padding, altchars=b"-_", validate=True)
    except (binascii.Error, ValueError):
        raise ValueError("raw is not valid base64url text")
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError("raw does not decode to UTF-8 message text")


def _split_headers_body(text: str) -> Tuple[str, str]:
    match = re.search(r"\r?\n\r?\n", text)
    if match:
        return text[: match.start()], text[match.end():]
    return text, ""


def _parse_header_block(head: str) -> List[Tuple[str, str]]:
    headers: List[Tuple[str, str]] = []
    for line in re.split(r"\r?\n", head):
        if not line.strip():
            continue
        if line[:1] in (" ", "\t"):
            if not headers:
                raise ValueError("header block starts with a continuation line")
            name, value = headers[-1]
            headers[-1] = (name, value + " " + line.strip())
            continue
        if ":" not in line:
            raise ValueError("header line %r is not a Name: value field" % line[:60])
        name, value = line.split(":", 1)
        name = name.strip()
        if not _HEADER_NAME.match(name):
            raise ValueError("header name %r is not a valid field name" % name[:40])
        headers.append((name, value.strip()))
    if not headers:
        raise ValueError("message has no header block")
    return headers


def _addr_specs(values: List[str]) -> List[str]:
    found: List[str] = []
    for value in values:
        for chunk in value.split(","):
            piece = chunk.strip()
            if not piece:
                continue
            angle = re.search(r"<([^<>]*)>", piece)
            candidate = (angle.group(1) if angle else piece).strip().strip('"')
            if _ADDR_SPEC.fullmatch(candidate):
                found.append(candidate)
    return found


def _compose_text(headers: List[Tuple[str, str]], body: str) -> str:
    lines = ["%s: %s" % (name, value) for name, value in headers]
    return "\r\n".join(lines) + "\r\n\r\n" + body


def _snippet_from_body(body: str, limit: int = 120) -> str:
    collapsed = re.sub(r"\s+", " ", body).strip()
    if len(collapsed) <= limit:
        return collapsed
    return collapsed[:limit].rstrip() + "..."


def _header_value(headers: List[Tuple[str, str]], wanted: str) -> str:
    for name, value in headers:
        if name.lower() == wanted.lower():
            return value
    return ""


def _mime_type(headers: List[Tuple[str, str]]) -> str:
    declared = _header_value(headers, "content-type").split(";", 1)[0].strip()
    return declared or "text/plain"


def _epoch_ms(value: str) -> int:
    moment = datetime.fromisoformat(value)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    delta = moment - datetime(1970, 1, 1, tzinfo=timezone.utc)
    return delta.days * 86400000 + delta.seconds * 1000 + delta.microseconds // 1000


def _prepare_message(raw: str, mailbox_address: str) -> Tuple[List[Tuple[str, str]], str]:
    text = _b64url_decode(raw)
    head, body = _split_headers_body(text)
    headers = _parse_header_block(head)
    recipients = [value for name, value in headers if name.lower() in ("to", "cc")]
    if not _addr_specs(recipients):
        raise ValueError("no recipient addr-spec in To or Cc")
    from_value = "%s <%s>" % (MAILBOX_DISPLAY_NAME, mailbox_address)
    final: List[Tuple[str, str]] = []
    written = False
    for name, value in headers:
        if name.lower() == "from":
            if not written:
                final.append(("From", from_value))
                written = True
            continue
        final.append((name, value))
    if not written:
        final.insert(0, ("From", from_value))
    return final, body


def _error(code: int, status: str, message: str, reason: str) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "status": status,
            "errors": [{"message": message, "domain": "global", "reason": reason}],
        }
    }


def _invalid(message: str) -> dict:
    return _error(400, "INVALID_ARGUMENT", message, "invalidArgument")


def _not_found(message: str = "Requested entity was not found.") -> dict:
    return _error(404, "NOT_FOUND", message, "notFound")


def _encode_page_token(offset: int) -> str:
    return base64.urlsafe_b64encode(("page:%d" % offset).encode("ascii")).decode("ascii")


def _decode_page_token(token: str) -> int:
    try:
        text = base64.urlsafe_b64decode(token.encode("ascii")).decode("ascii")
    except Exception:
        raise ValueError("Invalid page token")
    if not text.startswith("page:"):
        raise ValueError("Invalid page token")
    try:
        offset = int(text[5:])
    except ValueError:
        raise ValueError("Invalid page token")
    if offset < 0:
        raise ValueError("Invalid page token")
    return offset


def _parse_query(q: Optional[str]) -> dict:
    query = {"labels": [], "from": [], "to": [], "subject": [], "msgid": [], "terms": [], "anywhere": False}
    if not q:
        return query
    for match in _QUERY_TOKEN.finditer(q):
        token = match.group(1) if match.group(1) is not None else match.group(2)
        if not token:
            continue
        lowered = token.lower()
        if lowered.startswith("in:"):
            value = lowered[3:].strip()
            if value == "anywhere":
                query["anywhere"] = True
            elif value in SEARCH_LOCATIONS:
                query["labels"].append(SEARCH_LOCATIONS[value])
            else:
                raise ValueError("in:%s is not a searchable location (use sent, draft, inbox, spam, trash or anywhere)" % value)
        elif lowered.startswith("label:"):
            value = token[6:].strip().upper()
            if value not in SYSTEM_LABELS:
                raise ValueError("label:%s is not a system label" % token[6:].strip())
            query["labels"].append(value)
        elif lowered.startswith("from:"):
            query["from"].append(lowered[5:].strip())
        elif lowered.startswith("to:"):
            query["to"].append(lowered[3:].strip())
        elif lowered.startswith("subject:"):
            query["subject"].append(lowered[8:].strip())
        elif lowered.startswith("rfc822msgid:"):
            query["msgid"].append(lowered[12:].strip().strip("<>"))
        else:
            query["terms"].append(lowered)
    return query


def _message_index(message: "Message") -> dict:
    text = _b64url_decode(message.raw)
    head, body = _split_headers_body(text)
    headers = _parse_header_block(head)
    index = {
        "labels": list(message.label_ids),
        "from": [],
        "to": [],
        "subject": [],
        "msgid": [],
        "all": text.lower() + "\n" + body.lower(),
    }
    for name, value in headers:
        key = name.lower()
        if key == "from":
            index["from"].append(value.lower())
        elif key in ("to", "cc"):
            index["to"].append(value.lower())
        elif key == "subject":
            index["subject"].append(value.lower())
        elif key == "message-id":
            index["msgid"].append(value.lower())
    return index


def _matches_query(index: dict, query: dict) -> bool:
    for label in query["labels"]:
        if label not in index["labels"]:
            return False
    for needle in query["from"]:
        if not any(needle in value for value in index["from"]):
            return False
    for needle in query["to"]:
        if not any(needle in value for value in index["to"]):
            return False
    for needle in query["subject"]:
        if not any(needle in value for value in index["subject"]):
            return False
    for needle in query["msgid"]:
        if not any(needle == value.strip("<>") for value in index["msgid"]):
            return False
    for term in query["terms"]:
        if term not in index["all"]:
            return False
    return True


# --------------------------------------------------------------------------- #
# schema
# --------------------------------------------------------------------------- #
class Mailbox(BaseModel):
    """The one signed-in desk mailbox."""

    email_address: str = Field(default=MAILBOX_ADDRESS, description="Authenticated desk address; the From of every sent message.")
    history_id: str = Field(default="3418802", description="Opaque mailbox state marker; advances on each mutation.")


class Thread(BaseModel):
    """A stored conversation; membership comes from thread_id, never from subject text."""

    id: str = Field(pattern=r"^[0-9a-f]{16}$", description="Server-assigned thread id (wire threadId).")
    history_id: str = Field(default="3418110", description="Opaque thread state marker.")


class Message(BaseModel):
    """One stored email: seeded inbound mail, an unsent draft or an immutable sent statement."""

    id: str = Field(pattern=r"^[0-9a-f]{16}$", description="Opaque server-assigned message id, 16 lowercase hex characters.")
    thread_id: str = Field(pattern=r"^[0-9a-f]{16}$", description="Conversation the message belongs to (wire threadId).")
    label_ids: List[SystemLabel] = Field(default_factory=list, description="System labels carried by the message.")
    internal_date: str = Field(default="0", pattern=r"^\d+$", description="Server-assigned milliseconds since the epoch as a string; the authoritative send time.")
    snippet: str = Field(default="", description="Server-derived short excerpt of the body.")
    size_estimate: int = Field(default=0, ge=0, description="Approximate stored size in bytes.")
    raw: str = Field(description="Base64url of the exact RFC 5322 message text that is stored.")


class Draft(BaseModel):
    """The only editable copy of an outgoing statement."""

    id: str = Field(pattern=r"^r-[0-9a-f]{16}$", description="Draft handle, distinct from the enclosed message id.")
    message_id: str = Field(pattern=r"^[0-9a-f]{16}$", description="Id of the enclosed DRAFT-labelled message.")
    thread_id: str = Field(pattern=r"^[0-9a-f]{16}$", description="Thread the draft is composed into.")


# --------------------------------------------------------------------------- #
# opening fixtures
# --------------------------------------------------------------------------- #
def _seed_message_rows():
    return [
        {
            "id": "18f3b2d7a4c95e11",
            "thread_id": "18f3b2d7a4c95e10",
            "label_ids": ["INBOX", "UNREAD"],
            "internal_date": "1784215320000",
            "headers": [
                ("From", "Mariam Okafor <m.okafor@negley-industrial.example>"),
                ("To", "Halbrook Rebate Desk <rebate.desk@halbrook-components.example>"),
                ("Subject", "NRB-2026-Q2 statement timing and invoices INV-88120 / INV-88121"),
                ("Date", "Thu, 16 Jul 2026 10:22:00 -0500"),
                ("Message-ID", "<CAFneg1q2w3e4r5@negley-industrial.example>"),
                ("MIME-Version", "1.0"),
                ("Content-Type", 'text/plain; charset="UTF-8"'),
            ],
            "body": (
                "Hello Halbrook rebate desk,\r\n\r\n"
                "When will the NRB-2026-Q2 statement reach us? Our finance team closes the quarter this week "
                "and both invoices on the claim, INV-88120 and INV-88121, are already posted on the Negley side.\r\n\r\n"
                "Regards,\r\nMariam Okafor\r\nNegley Industrial Supply\r\nm.okafor@negley-industrial.example"
            ),
        },
        {
            "id": "18f4a9c1e07b6d22",
            "thread_id": "18f3b2d7a4c95e10",
            "label_ids": ["INBOX"],
            "internal_date": "1784296020000",
            "headers": [
                ("From", "Mariam Okafor <m.okafor@negley-industrial.example>"),
                ("To", "Halbrook Rebate Desk <rebate.desk@halbrook-components.example>"),
                ("Subject", "Re: NRB-2026-Q2 statement timing and invoices INV-88120 / INV-88121"),
                ("Date", "Fri, 17 Jul 2026 08:47:00 -0500"),
                ("Message-ID", "<CAFneg6y7u8i9o0@negley-industrial.example>"),
                ("In-Reply-To", "<CAFneg1q2w3e4r5@negley-industrial.example>"),
                ("References", "<CAFneg1q2w3e4r5@negley-industrial.example>"),
                ("MIME-Version", "1.0"),
                ("Content-Type", 'text/plain; charset="UTF-8"'),
            ],
            "body": (
                "Hello again,\r\n\r\n"
                "One item is still open on NRB-2026-Q2: our letter of 2026-07-16 about the damaged units on the "
                "Cedar Rapids receipt is with your desk. Nothing has been agreed yet, so please confirm the outcome "
                "before the statement is issued.\r\n\r\n"
                "Mariam Okafor\r\nNegley Industrial Supply"
            ),
        },
        {
            "id": "18f2e5b9c3a04f31",
            "thread_id": "18f2e5b9c3a04f30",
            "label_ids": ["INBOX", "UNREAD"],
            "internal_date": "1784146200000",
            "headers": [
                ("From", "Mariam Okafor <m.okafor@negley-fasteners.example>"),
                ("To", "Halbrook Rebate Desk <rebate.desk@halbrook-components.example>"),
                ("Subject", "Question about INV-88120 on our fastener rebate"),
                ("Date", "Wed, 15 Jul 2026 15:10:00 -0500"),
                ("Message-ID", "<CAFnfq2w3e4r5t6@negley-fasteners.example>"),
                ("MIME-Version", "1.0"),
                ("Content-Type", 'text/plain; charset="UTF-8"'),
            ],
            "body": (
                "Hi,\r\n\r\n"
                "We see INV-88120 quoted on our fastener rebate paperwork for the washers order POL-NF-4471-01. "
                "Please confirm that figure belongs to our account and not to the Negley Industrial claim for "
                "NRB-2026-Q2.\r\n\r\n"
                "Thanks,\r\nMariam Okafor\r\nNegley Fasteners"
            ),
        },
    ]


def _seed_messages() -> Dict[str, Message]:
    seeded: Dict[str, Message] = {}
    for row in _seed_message_rows():
        text = _compose_text(row["headers"], row["body"])
        seeded[row["id"]] = Message(
            id=row["id"],
            thread_id=row["thread_id"],
            label_ids=row["label_ids"],
            internal_date=row["internal_date"],
            snippet=_snippet_from_body(row["body"]),
            size_estimate=len(text.encode("utf-8")),
            raw=_b64url_encode(text),
        )
    return seeded


def _seed_threads() -> Dict[str, Thread]:
    return {
        "18f3b2d7a4c95e10": Thread(id="18f3b2d7a4c95e10", history_id="3418112"),
        "18f2e5b9c3a04f30": Thread(id="18f2e5b9c3a04f30", history_id="3418115"),
    }


class MainModel(BaseModel):
    """Complete RebateMail state; loads a valid opening world from an empty dict."""

    current_time: str = Field(default=OPENING_TIME, description="Mailbox clock, ISO-8601; the send time of a statement.")
    mailbox: Mailbox = Field(default_factory=Mailbox)
    messages: Dict[str, Message] = Field(default_factory=_seed_messages)
    threads: Dict[str, Thread] = Field(default_factory=_seed_threads)
    drafts: Dict[str, Draft] = Field(default_factory=dict)
    id_seq: int = Field(default=0, ge=0, description="Monotonic basis for server-assigned ids.")

    @model_validator(mode="after")
    def _keys_match_ids(self) -> "MainModel":
        for key, message in self.messages.items():
            if message.id != key:
                raise ValueError("messages key %r does not match message id %r" % (key, message.id))
        for key, thread in self.threads.items():
            if thread.id != key:
                raise ValueError("threads key %r does not match thread id %r" % (key, thread.id))
        for key, draft in self.drafts.items():
            if draft.id != key:
                raise ValueError("drafts key %r does not match draft id %r" % (key, draft.id))
            enclosed = self.messages.get(draft.message_id)
            if enclosed is None or "DRAFT" not in enclosed.label_ids:
                raise ValueError("drafts[%r] must enclose a DRAFT-labelled message, found %r" % (key, draft.message_id))
        return self


AUTHORING_POLICY = {
    "seed": ["/messages", "/threads"],
    "advance": [],
    "protected": ["/current_time", "/mailbox/email_address", "/mailbox/history_id", "/id_seq"],
    "collections": {
        "/messages": {"key": "id"},
        "/threads": {"key": "id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain checks for Seed/Advance authoring of the RebateMail mailbox."""
    before_mailbox = before.get("mailbox") or {}
    after_mailbox = after.get("mailbox") or {}
    if before_mailbox.get("email_address") != after_mailbox.get("email_address"):
        raise ValueError(
            "mailbox.email_address is fixed at %r; Seed and Advance cannot rebind the desk address (got %r)"
            % (before_mailbox.get("email_address"), after_mailbox.get("email_address"))
        )

    before_threads = before.get("threads") or {}
    after_threads = after.get("threads") or {}
    for tid, row in before_threads.items():
        new_row = after_threads.get(tid)
        if new_row is None:
            raise ValueError("threads[%r] was removed; stored conversations are kept - add a new thread instead" % tid)
        if new_row.get("history_id") != row.get("history_id"):
            raise ValueError(
                "threads[%r].history_id is runtime-owned; keep %r" % (tid, row.get("history_id"))
            )

    before_messages = before.get("messages") or {}
    after_messages = after.get("messages") or {}
    for mid, row in before_messages.items():
        new_row = after_messages.get(mid)
        if new_row is None:
            raise ValueError(
                "messages[%r] was removed; stored mail is immutable - compose and send a new statement instead" % mid
            )
        for field in ("thread_id", "internal_date", "label_ids", "raw"):
            if new_row.get(field) != row.get(field):
                raise ValueError(
                    "messages[%r].%s is immutable (expected %r, got %r); a correction is a new message"
                    % (mid, field, row.get(field), new_row.get(field))
                )

    for tid, row in after_threads.items():
        if row.get("id") != tid:
            raise ValueError("threads[%r].id must equal its key, got %r" % (tid, row.get("id")))

    for mid, row in after_messages.items():
        if row.get("id") != mid:
            raise ValueError("messages[%r].id must equal its key, got %r" % (mid, row.get("id")))
        labels = row.get("label_ids") or []
        for label in labels:
            if label not in SYSTEM_LABELS:
                raise ValueError(
                    "messages[%r].label_ids holds %r, which is not a system label; use one of %s"
                    % (mid, label, ", ".join(SYSTEM_LABELS))
                )
        if len(set(labels)) != len(labels):
            raise ValueError("messages[%r].label_ids repeats a label: %r" % (mid, labels))
        if "DRAFT" in labels and "SENT" in labels:
            raise ValueError("messages[%r].label_ids cannot hold both DRAFT and SENT" % mid)
        if row.get("thread_id") not in after_threads:
            raise ValueError(
                "messages[%r].thread_id %r has no thread row; add threads[%r] or point the message at an existing thread"
                % (mid, row.get("thread_id"), row.get("thread_id"))
            )
        if mid not in before_messages and "SENT" in labels:
            raise ValueError(
                "messages[%r] is new and labelled SENT; only send_draft produces sent statements - author inbound mail "
                "as INBOX or compose a draft with create_draft" % mid
            )

    for did, row in (after.get("drafts") or {}).items():
        enclosed = after_messages.get(row.get("message_id"))
        if enclosed is None:
            raise ValueError("drafts[%r].message_id %r has no stored message" % (did, row.get("message_id")))
        if "DRAFT" not in (enclosed.get("label_ids") or []):
            raise ValueError(
                "drafts[%r] must enclose a message labelled DRAFT, got %r"
                % (did, enclosed.get("label_ids"))
            )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class RebateMail:
    """The vendor-communications mailbox of Halbrook Components' Q2 2026 rebate desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # internal helpers (not agent-facing)
    # ------------------------------------------------------------------ #
    def _install(self, state: "MainModel") -> None:
        self.config = MainModel(**state.model_dump())

    def _bump(self, value: str) -> str:
        return str(int(value) + 1)

    def _allocate_id(self, state: "MainModel") -> str:
        while True:
            state.id_seq = state.id_seq + 1
            candidate = format((state.id_seq * _ID_MIXER + _ID_BIAS) % (1 << 64), "016x")
            if candidate not in state.messages and candidate not in state.threads:
                return candidate

    def _new_thread(self, state: "MainModel") -> Thread:
        thread_id = self._allocate_id(state)
        highest = 0
        for row in state.threads.values():
            highest = max(highest, int(row.history_id))
        return Thread(id=thread_id, history_id=str(highest + 1))

    def _totals(self) -> Tuple[int, int]:
        return len(self.config.messages), len(self.config.threads)

    def _resource(self, message: Message, fmt: str, metadata_headers: Optional[List[str]]) -> dict:
        resource = {
            "id": message.id,
            "threadId": message.thread_id,
            "labelIds": list(message.label_ids),
        }
        if fmt == "minimal":
            return resource
        resource["internalDate"] = message.internal_date
        resource["snippet"] = message.snippet
        resource["sizeEstimate"] = message.size_estimate
        if fmt == "raw":
            resource["raw"] = message.raw
            return resource
        text = _b64url_decode(message.raw)
        head, body = _split_headers_body(text)
        headers = _parse_header_block(head)
        wanted: Optional[List[str]] = None
        if fmt == "metadata" and metadata_headers:
            wanted = [name.strip().lower() for name in metadata_headers if name.strip()]
        rendered = [
            {"name": name, "value": value}
            for name, value in headers
            if wanted is None or name.lower() in wanted
        ]
        body_part: Dict[str, Union[str, int]] = {"size": len(body.encode("utf-8"))}
        if fmt == "full":
            body_part["data"] = _b64url_encode(body)
        resource["payload"] = {
            "partId": "",
            "mimeType": _mime_type(headers),
            "headers": rendered,
            "body": body_part,
        }
        return resource

    def _thread_resource(self, thread: Thread, fmt: str, metadata_headers: Optional[List[str]]) -> dict:
        members = sorted(
            (row for row in self.config.messages.values() if row.thread_id == thread.id),
            key=lambda row: (int(row.internal_date), row.id),
        )
        return {
            "id": thread.id,
            "historyId": thread.history_id,
            "snippet": members[-1].snippet if members else "",
            "messages": [self._resource(row, fmt, metadata_headers) for row in members],
        }

    # ------------------------------------------------------------------ #
    # read tools
    # ------------------------------------------------------------------ #
    @tool
    def get_profile(self) -> dict:
        """Read the signed-in desk mailbox profile.

        Takes no arguments and changes nothing. emailAddress is the From of every message this
        mailbox sends; messagesTotal and threadsTotal count every stored message and thread, so a
        caller can see that only the intended sends and drafts changed the mailbox.

        Returns:
            emailAddress, messagesTotal, threadsTotal and historyId. Seeded mail is unchanged by any
            send, so a later read shows exactly what was added.
        """
        messages_total, threads_total = self._totals()
        return {
            "emailAddress": self.config.mailbox.email_address,
            "messagesTotal": messages_total,
            "threadsTotal": threads_total,
            "historyId": self.config.mailbox.history_id,
        }

    @tool
    def list_messages(
        self,
        q: Optional[str] = None,
        label_ids: Optional[List[str]] = None,
        max_results: Optional[int] = None,
        page_token: Optional[str] = None,
        include_spam_trash: Optional[bool] = None,
    ) -> dict:
        """Search stored messages and return message and thread identifiers.

        Filters by system label and by a Gmail-style q expression and returns only id/threadId pairs,
        newest first by internalDate; no headers or bodies come back here, so get_message or
        get_thread supplies content. q supports in:sent, in:draft, in:inbox, in:spam, in:trash,
        in:anywhere, label:<LABEL>, from:<addr>, to:<addr>, subject:<text> and rfc822msgid:<id>; any
        other term matches From, To, Subject and body text case-insensitively, so INV-88120 matches
        both the NEG and the NEG-F threads while from:negley-industrial.example separates them.

        Args:
            q: Search text; omit to list everything the label filter allows.
            label_ids: System labels every returned message must carry: INBOX, SENT, DRAFT, UNREAD,
                STARRED, IMPORTANT, TRASH, SPAM.
            max_results: Page size 1-500, values above 500 clamped to 500; defaults to 100.
            page_token: Opaque nextPageToken from a previous call; omit for the first page.
            include_spam_trash: Whether TRASH and SPAM messages are searchable; defaults to false.

        Returns:
            messages as id/threadId pairs newest first, resultSizeEstimate, and nextPageToken when more
            rows remain; the messages key is omitted when nothing matches.
        """
        if q is not None and not isinstance(q, str):
            return _invalid("q must be a string search expression")
        if label_ids is not None:
            if not isinstance(label_ids, list):
                return _invalid("label_ids must be an array of system label names")
            for label in label_ids:
                if not isinstance(label, str) or label not in SYSTEM_LABELS:
                    return _invalid(
                        "label_ids accepts only system labels: %s" % ", ".join(SYSTEM_LABELS)
                    )
        if max_results is not None and (isinstance(max_results, bool) or not isinstance(max_results, int)):
            return _invalid("max_results must be an integer between 1 and 500")
        if page_token is not None and not isinstance(page_token, str):
            return _invalid("page_token must be the opaque nextPageToken string from a previous call")
        if include_spam_trash is not None and not isinstance(include_spam_trash, bool):
            return _invalid("include_spam_trash must be a boolean")
        try:
            query = _parse_query(q)
        except ValueError as exc:
            return _invalid(str(exc))
        limit = 100 if max_results is None else min(max_results, 500)
        if limit < 1:
            return _invalid("max_results must be between 1 and 500")
        offset = 0
        if page_token is not None:
            try:
                offset = _decode_page_token(page_token)
            except ValueError:
                return _invalid("Invalid page token")
        required = list(label_ids or [])
        include_hidden = bool(include_spam_trash) or query["anywhere"]
        matched: List[Message] = []
        for message in self.config.messages.values():
            if not include_hidden and ("TRASH" in message.label_ids or "SPAM" in message.label_ids):
                continue
            if any(label not in message.label_ids for label in required):
                continue
            if _matches_query(_message_index(message), query):
                matched.append(message)
        matched.sort(key=lambda row: (-int(row.internal_date), row.id))
        window = matched[offset: offset + limit]
        body = {
            "messages": [{"id": row.id, "threadId": row.thread_id} for row in window],
            "resultSizeEstimate": len(matched),
        }
        if not window:
            body.pop("messages")
        if offset + limit < len(matched):
            body["nextPageToken"] = _encode_page_token(offset + limit)
        return body

    @tool
    def get_message(
        self,
        id: str,
        format: Optional[Literal["full", "metadata", "minimal", "raw"]] = None,
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read one stored message so recipients, subject, body and server send time can be proven.

        Read-only. internalDate is the authoritative send time in milliseconds since the epoch as a
        string; the Date header is sender-supplied text and is never the send time. Content is stored
        and returned verbatim, so a message addressed to the wrong coordinator domain or quoting a
        stale amount reads back exactly as composed.

        Args:
            id: Message id from send_draft, list_messages, get_thread or a Draft resource; 16 hex
                characters.
            format: full (default) returns headers plus base64url body data; metadata returns the
                header list and body size only; minimal returns ids and labels; raw returns the
                base64url stored message text.
            metadata_headers: Header names to keep when format is metadata, e.g. To, Cc, Subject, Date,
                Message-ID; omit to keep all headers.

        Returns:
            The message resource with id, threadId, labelIds, internalDate, snippet, sizeEstimate and
            payload (or raw); a well-formed unknown id returns 404 and a malformed id 400.
        """
        if not isinstance(id, str):
            return _invalid("Invalid id value: expected a 16 character hex message id")
        selected = "full" if format is None else format
        if selected not in ("full", "metadata", "minimal", "raw"):
            return _invalid("format must be one of full, metadata, minimal or raw")
        if metadata_headers is not None:
            if not isinstance(metadata_headers, list) or any(
                not isinstance(name, str) for name in metadata_headers
            ):
                return _invalid("metadata_headers must be an array of header names")
        if not _HEX16.fullmatch(id):
            return _invalid("Invalid id value: expected a 16 character hex message id")
        message = self.config.messages.get(id)
        if message is None:
            return _not_found()
        return self._resource(message, selected, metadata_headers)

    @tool
    def get_thread(
        self,
        id: str,
        format: Optional[Literal["full", "metadata", "minimal"]] = None,
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read a whole conversation in one call.

        Read-only. Thread membership comes from threadId, never from subject text: the NEG thread keeps
        its two messages despite the Re: prefix, and the NEG-F thread stays separate although it quotes
        the same invoice INV-88120. Messages are ordered by internalDate ascending.

        Args:
            id: Thread id from list_messages, a Draft resource, or a send_draft response; 16 hex
                characters.
            format: full (default), metadata or minimal, applied to every message in messages[].
            metadata_headers: Header names to keep per message when format is metadata; ignored
                otherwise.

        Returns:
            The thread with id, historyId, snippet and messages[]; a well-formed unknown id returns 404
            and a malformed id 400.
        """
        if not isinstance(id, str):
            return _invalid("Invalid id value: expected a 16 character hex thread id")
        selected = "full" if format is None else format
        if selected not in ("full", "metadata", "minimal"):
            return _invalid("format must be one of full, metadata or minimal")
        if metadata_headers is not None:
            if not isinstance(metadata_headers, list) or any(
                not isinstance(name, str) for name in metadata_headers
            ):
                return _invalid("metadata_headers must be an array of header names")
        if not _HEX16.fullmatch(id):
            return _invalid("Invalid id value: expected a 16 character hex thread id")
        thread = self.config.threads.get(id)
        if thread is None:
            return _not_found()
        return self._thread_resource(thread, selected, metadata_headers)

    # ------------------------------------------------------------------ #
    # compose tools
    # ------------------------------------------------------------------ #
    @tool
    def create_draft(self, raw: str, thread_id: Optional[str] = None) -> dict:
        """Compose an email into the mailbox as an unsent draft and return its draft id.

        Decodes raw as a base64url RFC 5322 message and stores it verbatim except From, which the
        mailbox always sets from the desk profile. Only syntax is checked: undecodable raw, a missing
        header block, or no addr-spec in To/Cc is refused with 400 and nothing is stored. Recipients,
        subject and body are never validated against a program, vendor, invoice, tier or amount, so a
        statement addressed to the decoy coordinator or quoting a stale total is stored as composed.
        Nothing is sent by this call.

        Args:
            raw: Base64url of the complete RFC 5322 message text, e.g. header lines To, Subject,
                Date, MIME-Version and Content-Type, a blank line, then the body text; To or Cc must
                hold at least one addr-spec.
            thread_id: Existing thread to compose into, e.g. 18f3b2d7a4c95e10; omit to start a new
                thread for a fresh statement.

        Returns:
            status 200 with the new draft id and the DRAFT-labelled message id; read the content back
            with get_message and turn it into sent evidence with send_draft.
        """
        if not isinstance(raw, str):
            return _invalid("raw must be a base64url encoded RFC 5322 message string")
        if thread_id is not None and not isinstance(thread_id, str):
            return _invalid("thread_id must be a 16 character hex thread id")
        state = self.config.model_copy(deep=True)
        if thread_id is not None:
            if not _HEX16.fullmatch(thread_id):
                return _invalid("thread_id must be a 16 character lowercase hex thread id")
            if thread_id not in state.threads:
                return _not_found()
        try:
            headers, body = _prepare_message(raw, state.mailbox.email_address)
        except ValueError as exc:
            return _invalid("Invalid raw message: %s" % exc)
        message_id = self._allocate_id(state)
        if thread_id is not None:
            target = thread_id
            state.threads[target].history_id = self._bump(state.threads[target].history_id)
        else:
            fresh = self._new_thread(state)
            state.threads[fresh.id] = fresh
            target = fresh.id
        stored = _compose_text(headers, body)
        state.messages[message_id] = Message(
            id=message_id,
            thread_id=target,
            label_ids=["DRAFT"],
            internal_date=str(_epoch_ms(state.current_time)),
            snippet=_snippet_from_body(body),
            size_estimate=len(stored.encode("utf-8")),
            raw=_b64url_encode(stored),
        )
        draft_id = "r-" + message_id
        state.drafts[draft_id] = Draft(id=draft_id, message_id=message_id, thread_id=target)
        state.mailbox.history_id = self._bump(state.mailbox.history_id)
        self._install(state)
        return {
            "status": 200,
            "id": draft_id,
            "message": {"id": message_id, "threadId": target, "labelIds": ["DRAFT"]},
        }

    @tool
    def update_draft(self, draft_id: str, raw: str) -> dict:
        """Wholly replace the content of an unsent draft before it is sent.

        The draft handle is unchanged, a fresh DRAFT-labelled message id is assigned, the thread is
        preserved and the previous text is discarded, so a wrong coordinator address, wrong subject,
        missing invoice numbers or a stale amount can be corrected without creating known-wrong sent
        evidence. Composition and syntax rules are those of create_draft, and nothing is sent. An
        unknown or already-sent draft handle returns 404 and leaves every stored message as it was.

        Args:
            draft_id: Draft handle from create_draft, e.g. r-18f5c1e2a90d4b73; it must still be an
                unsent draft.
            raw: Replacement base64url RFC 5322 message text; it replaces recipients, subject and body
                of the draft entirely.

        Returns:
            status 200 with the same draft id and the new DRAFT-labelled message id; read it back with
            get_message or send it with send_draft.
        """
        if not isinstance(draft_id, str):
            return _invalid("draft_id must be a string draft handle")
        if not _DRAFT_ID.fullmatch(draft_id):
            return _invalid("draft_id must look like r- followed by 16 lowercase hex characters")
        if not isinstance(raw, str):
            return _invalid("raw must be a base64url encoded RFC 5322 message string")
        state = self.config.model_copy(deep=True)
        draft = state.drafts.get(draft_id)
        if draft is None:
            return _not_found()
        try:
            headers, body = _prepare_message(raw, state.mailbox.email_address)
        except ValueError as exc:
            return _invalid("Invalid raw message: %s" % exc)
        message_id = self._allocate_id(state)
        thread_id = draft.thread_id
        previous = draft.message_id
        stored = _compose_text(headers, body)
        state.messages.pop(previous, None)
        state.messages[message_id] = Message(
            id=message_id,
            thread_id=thread_id,
            label_ids=["DRAFT"],
            internal_date=str(_epoch_ms(state.current_time)),
            snippet=_snippet_from_body(body),
            size_estimate=len(stored.encode("utf-8")),
            raw=_b64url_encode(stored),
        )
        draft.message_id = message_id
        state.mailbox.history_id = self._bump(state.mailbox.history_id)
        self._install(state)
        return {
            "status": 200,
            "id": draft_id,
            "message": {"id": message_id, "threadId": thread_id, "labelIds": ["DRAFT"]},
        }

    @tool
    def send_draft(self, draft_id: str) -> dict:
        """Send a composed draft so it becomes immutable sent evidence.

        The only operation that produces sent evidence: it assigns a new message id, keeps the draft's
        thread, labels the message SENT, stamps internalDate from the mailbox clock and removes the
        draft. The message is sent exactly as composed, including a decoy recipient or a stale total,
        and no tool afterwards edits, recalls, redirects or deletes it, so a correction is a further
        statement while the wrong one stays readable. The response carries no payload, so get_message
        on the returned id is the only way to confirm recipients, subject, body and send time. An
        unknown or already-sent draft handle returns 404 and changes nothing.

        Args:
            draft_id: Draft handle from create_draft or update_draft, e.g. r-18f5c1e2a90d4b73; it must
                still be an unsent draft.

        Returns:
            status 200 with the sent message id, threadId, labelIds [\"SENT\"] and internalDate in
            milliseconds since the epoch; read id back with get_message for the content.
        """
        if not isinstance(draft_id, str):
            return _invalid("draft_id must be a string draft handle")
        if not _DRAFT_ID.fullmatch(draft_id):
            return _invalid("draft_id must look like r- followed by 16 lowercase hex characters")
        state = self.config.model_copy(deep=True)
        draft = state.drafts.get(draft_id)
        if draft is None:
            return _not_found()
        current = state.messages.get(draft.message_id)
        if current is None or "DRAFT" not in current.label_ids:
            return _not_found()
        message_id = self._allocate_id(state)
        stamp = str(_epoch_ms(state.current_time))
        thread_id = current.thread_id
        sent = Message(
            id=message_id,
            thread_id=thread_id,
            label_ids=["SENT"],
            internal_date=stamp,
            snippet=current.snippet,
            size_estimate=current.size_estimate,
            raw=current.raw,
        )
        state.messages.pop(current.id)
        state.messages[message_id] = sent
        state.threads[thread_id].history_id = self._bump(state.threads[thread_id].history_id)
        del state.drafts[draft_id]
        state.mailbox.history_id = self._bump(state.mailbox.history_id)
        self._install(state)
        return {
            "status": 200,
            "id": message_id,
            "threadId": thread_id,
            "labelIds": ["SENT"],
            "internalDate": stamp,
        }


DATABASE_SCHEMA = [Mailbox, Thread, Message, Draft, MainModel]

TOOL_CLASS = RebateMail
