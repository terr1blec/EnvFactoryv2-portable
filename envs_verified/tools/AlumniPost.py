"""AlumniPost: the outreach mailbox of Calderbrook University's Office of Alumni & Donor Relations.

A Gmail API v1-shaped store of messages, drafts and threads for one signed-in office mailbox.
It performs no donor, eligibility, suppression or duplicate check: whatever the operator types
is stored verbatim, and every accepted send is immutable.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # zoneinfo is in the standard library, but its tz database may be absent.
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None

OFFICE_ADDRESS = "alumni@calderbrook.edu"
OFFICE_DISPLAY = "Calderbrook University Office of Alumni & Donor Relations"
FROM_HEADER = f"{OFFICE_DISPLAY} <{OFFICE_ADDRESS}>"
TIME_ZONE = "America/New_York"
MESSAGE_ID_DOMAIN = "mail.calderbrook.edu"
INITIAL_TIME = "2026-07-20T14:00:00+00:00"
FORMATS = ("full", "metadata", "minimal", "raw")
DEFAULT_METADATA_HEADERS = ("From", "To", "Cc", "Bcc", "Subject", "Date", "Message-ID")
MESSAGE_ID_BASE = 0x18F5000000000000
DRAFT_ID_BASE = 7291846355021187332
STATUS_BY_CODE = {400: "INVALID_ARGUMENT", 404: "NOT_FOUND"}
NEWER_THAN = re.compile(r"^newer_than:(\d+)d$")
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

LabelId = Literal["SENT", "DRAFT", "INBOX", "UNREAD"]


# --------------------------------------------------------------------------- generic helpers
def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _unb64(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _snippet(text: str) -> str:
    return " ".join(text.split())[:120]


def _parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _ms_from_dt(when: datetime) -> str:
    delta = when.astimezone(timezone.utc) - EPOCH
    return str((delta.days * 86400 + delta.seconds) * 1000 + delta.microseconds // 1000)


def _ms(iso: str) -> str:
    return _ms_from_dt(_parse_dt(iso))


def _us_eastern_offset(when: datetime) -> timedelta:
    year = when.year
    march_first = datetime(year, 3, 1, tzinfo=timezone.utc)
    dst_start = march_first + timedelta(days=(6 - march_first.weekday()) % 7 + 7, hours=7)
    november_first = datetime(year, 11, 1, tzinfo=timezone.utc)
    dst_end = november_first + timedelta(days=(6 - november_first.weekday()) % 7, hours=6)
    if dst_start <= when < dst_end:
        return timedelta(hours=-4)
    return timedelta(hours=-5)


def _offset_for(tz_name: str, when: datetime) -> timedelta:
    if ZoneInfo is not None:
        try:
            offset = when.astimezone(ZoneInfo(tz_name)).utcoffset()
            if offset is not None:
                return offset
        except Exception:
            pass
    return _us_eastern_offset(when)


def _rfc2822_date(when: datetime) -> str:
    local = when.astimezone(timezone(_offset_for(TIME_ZONE, when)))
    return local.strftime("%a, %d %b %Y %H:%M:%S %z")


def _valid_address(value: str) -> bool:
    if not isinstance(value, str) or "\n" in value or "\r" in value:
        return False
    text = value.strip()
    if not text:
        return False
    if "<" in text and text.endswith(">"):
        text = text[text.rindex("<") + 1 : -1].strip()
    if text.count("@") != 1:
        return False
    local, _, domain = text.partition("@")
    if not local or not domain or "." not in domain:
        return False
    return not any(char.isspace() for char in text)


def _error(code: int, message: str, reason: Optional[str] = None) -> dict:
    resolved = reason or ("notFound" if code == 404 else "invalidArgument")
    return {
        "error": {
            "code": code,
            "message": message,
            "errors": [{"message": message, "domain": "global", "reason": resolved}],
            "status": STATUS_BY_CODE.get(code, "INVALID_ARGUMENT"),
        }
    }


def _not_found() -> dict:
    return _error(404, "Requested entity was not found.", "notFound")


def _size_estimate(headers: List["Header"], body: str) -> int:
    blob = "".join(f"{header.name}: {header.value}\r\n" for header in headers) + "\r\n" + body
    return len(blob.encode("utf-8"))


def _message_body(text: str) -> "MessageBody":
    encoded = text.encode("utf-8")
    return MessageBody(size=len(encoded), data=_b64(encoded), text=text)


def _raw_source(payload: "Payload") -> str:
    blob = "".join(f"{header.name}: {header.value}\r\n" for header in payload.headers)
    return _b64((blob + "\r\n" + payload.body.text).encode("utf-8"))


def _split_terms(q: Optional[str]) -> List[str]:
    if not q:
        return []
    return [term for term in q.split() if term]


def _term_matches(
    term: str,
    *,
    subject: str,
    text: str,
    snippet: str,
    to_blob: str,
    from_blob: str,
    labels: List[str],
    internal_ms: int,
    now_ms: int,
) -> bool:
    low = term.lower()
    if low.startswith("label:"):
        wanted = low[len("label:") :]
        return any(label.lower() == wanted for label in labels)
    if low.startswith("subject:"):
        return low[len("subject:") :] in (subject or "").lower()
    if low.startswith("to:"):
        return low[len("to:") :] in (to_blob or "").lower()
    if low.startswith("from:"):
        return low[len("from:") :] in (from_blob or "").lower()
    newer = NEWER_THAN.match(low)
    if newer:
        return internal_ms >= now_ms - int(newer.group(1)) * 86400000
    return low in (subject or "").lower() or low in (snippet or "").lower() or low in (text or "").lower()


def _message_matches(row: "Message", terms: List[str], now_ms: int) -> bool:
    headers = {header.name.lower(): header.value for header in row.payload.headers}
    recipients = [
        headers[name] for name in ("to", "cc", "bcc") if headers.get(name)
    ]
    return all(
        _term_matches(
            term,
            subject=headers.get("subject", ""),
            text=row.payload.body.text,
            snippet=row.snippet,
            to_blob=", ".join(recipients),
            from_blob=headers.get("from", ""),
            labels=list(row.labelIds),
            internal_ms=int(row.internalDate),
            now_ms=now_ms,
        )
        for term in terms
    )


def _draft_matches(row: "Draft", terms: List[str], now_ms: int) -> bool:
    headers = {header.name.lower(): header.value for header in row.payload.headers}
    recipients = [
        headers[name] for name in ("to", "cc", "bcc") if headers.get(name)
    ]
    text = row.payload.body.text
    return all(
        _term_matches(
            term,
            subject=headers.get("subject", ""),
            text=text,
            snippet=_snippet(text),
            to_blob=", ".join(recipients),
            from_blob=headers.get("from", ""),
            labels=["DRAFT"],
            internal_ms=int(row.internalDate),
            now_ms=now_ms,
        )
        for term in terms
    )


# --------------------------------------------------------------------------- models
class Header(BaseModel):
    name: str = Field(description="Header name, for example 'To' or 'Subject'.")
    value: str = Field(description="Header value exactly as stored, with no correction.")


class MessageBody(BaseModel):
    size: int = Field(ge=0, description="Byte length of the UTF-8 decoded body text.")
    data: str = Field(description="base64url (unpadded) encoding of the UTF-8 body text.")
    text: str = Field(description="The body text decoded, so a reader can verify content.")


class Payload(BaseModel):
    mimeType: Literal["text/plain"] = Field(default="text/plain", description="MIME type of the stored body.")
    headers: List[Header] = Field(default_factory=list, description="Stored headers in server order.")
    body: MessageBody = Field(description="Stored plain-text body, encoded and decoded.")


class Message(BaseModel):
    id: str = Field(description="Server-assigned 16-character lowercase hex identifier.")
    threadId: str = Field(description="Thread holding the message; equals its id for composed mail.")
    labelIds: List[LabelId] = Field(description="Stored system labels such as SENT, INBOX or UNREAD.")
    snippet: str = Field(description="Server preview: the first 120 characters of the decoded body.")
    historyId: str = Field(description="Mailbox history counter value when the message was stored.")
    internalDate: str = Field(description="UTC epoch milliseconds assigned when the message was stored.")
    sizeEstimate: int = Field(ge=0, description="Approximate size in bytes of the stored message.")
    payload: Payload = Field(description="Stored headers and body.")


class Draft(BaseModel):
    id: str = Field(description="Draft identifier of the form 'r-' plus decimal digits.")
    messageId: str = Field(description="Identifier of the inner message carrying the DRAFT label.")
    threadId: str = Field(description="Thread of the inner draft message; equals its messageId.")
    internalDate: str = Field(description="UTC epoch milliseconds when the draft content was created or replaced.")
    historyId: str = Field(description="Mailbox history counter value for the current draft content.")
    sizeEstimate: int = Field(ge=0, description="Approximate size in bytes of the staged message.")
    payload: Payload = Field(description="Staged headers and body, stored verbatim.")


class Mailbox(BaseModel):
    address: str = Field(default=OFFICE_ADDRESS, description="Office account every message is sent from.")
    display_name: str = Field(default=OFFICE_DISPLAY, description="Display name paired with the address.")
    from_header: str = Field(default=FROM_HEADER, description="Verbatim From header of every sent message.")
    time_zone: Literal["America/New_York"] = Field(
        default=TIME_ZONE, description="Zone used to render the Date header and read internalDate."
    )
    history_counter: int = Field(default=482915, ge=0, description="Monotonic sequence behind historyId.")


# --------------------------------------------------------------------------- opening fixtures
def _seed_message(
    message_id: str,
    thread_id: str,
    labels: List[LabelId],
    history_id: str,
    iso_time: str,
    from_value: str,
    to_value: str,
    subject: str,
    body: str,
    *,
    message_id_domain: str = MESSAGE_ID_DOMAIN,
    cc_value: Optional[str] = None,
    bcc_value: Optional[str] = None,
    extra_headers: Optional[List[Header]] = None,
) -> Message:
    when = _parse_dt(iso_time)
    headers = [Header(name="From", value=from_value), Header(name="To", value=to_value)]
    if cc_value:
        headers.append(Header(name="Cc", value=cc_value))
    if bcc_value:
        headers.append(Header(name="Bcc", value=bcc_value))
    headers.append(Header(name="Subject", value=subject))
    headers.append(Header(name="Date", value=_rfc2822_date(when)))
    headers.append(Header(name="Message-ID", value=f"<{message_id}@{message_id_domain}>"))
    if extra_headers:
        headers.extend(extra_headers)
    return Message(
        id=message_id,
        threadId=thread_id,
        labelIds=list(labels),
        snippet=_snippet(body),
        historyId=history_id,
        internalDate=_ms(iso_time),
        sizeEstimate=_size_estimate(headers, body),
        payload=Payload(headers=headers, body=_message_body(body)),
    )


def _default_messages() -> Dict[str, Message]:
    rows = [
        _seed_message(
            "18f3a01c7d24b910",
            "18f3a01c7d24b910",
            ["SENT"],
            "482911",
            "2026-06-15T13:12:00+00:00",
            FROM_HEADER,
            "Patty Vance <classvolunteer@example.com>",
            "Homecoming brunch — October 2026",
            (
                "Hi Patty,\n\nThank you for agreeing to host the class of 1996 homecoming brunch on "
                "Saturday, October 24, 2026. I will send the room layout and the volunteer roster in "
                "early September so we can settle the headcount.\n\nWarm regards,\n"
                "Calderbrook University Office of Alumni & Donor Relations\nAsheville, North Carolina\n"
                "(828) 555-0142"
            ),
        ),
        _seed_message(
            "18f3c55e2a09d417",
            "18f3a01c7d24b910",
            ["INBOX", "UNREAD"],
            "482913",
            "2026-06-16T12:05:00+00:00",
            "Patty Vance <classvolunteer@example.com>",
            FROM_HEADER,
            "Re: Homecoming brunch — October 2026",
            "Happy to host! I will confirm the headcount by September 1.\n\nPatty",
            message_id_domain="example.com",
            extra_headers=[
                Header(name="In-Reply-To", value="<18f3a01c7d24b910@mail.calderbrook.edu>"),
                Header(name="References", value="<18f3a01c7d24b910@mail.calderbrook.edu>"),
            ],
        ),
        _seed_message(
            "18f2b7c02e5a81f3",
            "18f2b7c02e5a81f3",
            ["SENT"],
            "482912",
            "2026-06-24T20:40:00+00:00",
            FROM_HEADER,
            "Dana Whitfield <d.whitfield@example.com>",
            "Thank you — Library Fund volunteer evening",
            (
                "Dear Dana,\n\nThank you for hosting last week's Library Fund volunteer evening. Your "
                "introduction to the preservation workshop was the highlight of the evening, and the "
                "Friends of the Library are already asking about a repeat in the fall.\n\n"
                "With appreciation,\nCalderbrook University Office of Alumni & Donor Relations\n"
                "Asheville, North Carolina\n(828) 555-0142"
            ),
        ),
        _seed_message(
            "18f40d9b61c3e2a7",
            "18f40d9b61c3e2a7",
            ["INBOX", "UNREAD"],
            "482914",
            "2026-07-14T15:48:00+00:00",
            "Marcus Ellery <m.ellery@example.com>",
            FROM_HEADER,
            "Update my mailing address",
            (
                "Hello,\n\nCould you please update my mailing address on file? I have moved to "
                "42 Ridgeview Lane, Weaverville, NC 28787. My class year is 2004.\n\n"
                "Thank you,\nMarcus Ellery"
            ),
            message_id_domain="example.com",
        ),
    ]
    return {row.id: row for row in rows}


def _default_drafts() -> Dict[str, Draft]:
    message_id = "18f3e77a55c0b1d9"
    iso_time = "2026-07-16T19:30:00+00:00"
    when = _parse_dt(iso_time)
    body = (
        "Hello,\n\nSave the date for Calderbrook's alumni weekend, October 23-25, 2026: campus tours, "
        "the library preservation workshop and the class dinners on the quad. A full schedule follows "
        "in August.\n\nCalderbrook University Office of Alumni & Donor Relations\nAsheville, North Carolina"
    )
    headers = [
        Header(name="From", value=FROM_HEADER),
        Header(name="To", value="events@example.com"),
        Header(name="Subject", value="Save the date — Calderbrook alumni weekend, October 23-25, 2026"),
        Header(name="Date", value=_rfc2822_date(when)),
        Header(name="Message-ID", value=f"<{message_id}@{MESSAGE_ID_DOMAIN}>"),
    ]
    draft = Draft(
        id="r-7291846355021187331",
        messageId=message_id,
        threadId=message_id,
        internalDate=_ms(iso_time),
        historyId="482915",
        sizeEstimate=_size_estimate(headers, body),
        payload=Payload(headers=headers, body=_message_body(body)),
    )
    return {draft.id: draft}


class MainModel(BaseModel):
    current_time: str = Field(default=INITIAL_TIME, description="Mailbox clock; the runtime advances it.")
    mailbox: Mailbox = Field(default_factory=Mailbox, description="The single office account.")
    message_seq: int = Field(default=0, ge=0, description="Sequence behind server-assigned message ids.")
    draft_seq: int = Field(default=0, ge=0, description="Sequence behind server-assigned draft ids.")
    messages: Dict[str, Message] = Field(default_factory=_default_messages, description="Stored messages keyed by id.")
    drafts: Dict[str, Draft] = Field(default_factory=_default_drafts, description="Staged drafts keyed by draft id.")


DATABASE_SCHEMA = [Header, MessageBody, Payload, Message, Draft, Mailbox, MainModel]

AUTHORING_POLICY = {
    "seed": ["/mailbox", "/messages", "/drafts"],
    "advance": ["/messages"],
    "protected": ["/current_time", "/mailbox/history_counter", "/message_seq", "/draft_seq", "/messages/*/id", "/drafts/*/id"],
    "collections": {"/messages": {"key": "id"}, "/drafts": {"key": "id"}},
}


def _check_stored_copy(kind: str, key: str, row: dict, counter: int) -> None:
    payload = row.get("payload") or {}
    body = payload.get("body") or {}
    text = body.get("text")
    data = body.get("data")
    if not isinstance(text, str) or not isinstance(data, str):
        raise ValueError(f"{kind}[{key!r}].payload.body needs both text and base64url data")
    try:
        decoded = _unb64(data).decode("utf-8")
    except Exception as exc:
        raise ValueError(f"{kind}[{key!r}].payload.body.data is not base64url UTF-8 text: {exc}") from exc
    if decoded != text:
        raise ValueError(f"{kind}[{key!r}].payload.body.text does not match its decoded data")
    expected_size = len(text.encode("utf-8"))
    if body.get("size") != expected_size:
        raise ValueError(
            f"{kind}[{key!r}].payload.body.size must be the UTF-8 byte length {expected_size}, got {body.get('size')!r}"
        )
    history = row.get("historyId")
    if not isinstance(history, str) or not history.isdigit() or int(history) > counter:
        raise ValueError(
            f"{kind}[{key!r}].historyId must be a numeric string no greater than mailbox.history_counter {counter}, "
            f"got {history!r}"
        )


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authors: links, copies and committed mail."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"authoring mode {mode!r} is not supported; use 'seed' or 'advance'")
    mailbox = after.get("mailbox") or {}
    expected_from = f"{mailbox.get('display_name')} <{mailbox.get('address')}>"
    if mailbox.get("from_header") != expected_from:
        raise ValueError(
            f"mailbox.from_header must read {expected_from!r} (display name plus address), "
            f"got {mailbox.get('from_header')!r}"
        )
    counter = mailbox.get("history_counter")
    if not isinstance(counter, int) or isinstance(counter, bool) or counter < 0:
        raise ValueError(f"mailbox.history_counter must be a non-negative integer, got {counter!r}")
    messages = after.get("messages") or {}
    drafts = after.get("drafts") or {}
    for key, row in messages.items():
        if row.get("id") != key:
            raise ValueError(f"messages[{key!r}].id is {row.get('id')!r}; the dictionary key must equal the message id")
        labels = row.get("labelIds") or []
        for label in labels:
            if label not in ("SENT", "INBOX", "UNREAD"):
                raise ValueError(
                    f"messages[{key!r}].labelIds holds {label!r}; stored messages accept 'SENT', 'INBOX' or 'UNREAD' "
                    f"only (the 'DRAFT' label belongs to drafts)"
                )
        thread = row.get("threadId")
        if thread != key and thread not in messages:
            raise ValueError(
                f"messages[{key!r}].threadId {thread!r} matches no stored message; use {key!r} or the first message id "
                f"of an existing thread"
            )
        headers = {header.get("name"): header.get("value") for header in (row.get("payload") or {}).get("headers") or []}
        recipients = [headers.get(name) for name in ("To", "Cc", "Bcc")]
        if not any(recipients):
            raise ValueError(f"messages[{key!r}] has no To, Cc or Bcc header; every stored message needs a recipient")
        if any(value and "@" not in value for value in recipients):
            raise ValueError(f"messages[{key!r}] has a recipient header without '@': {recipients!r}")
        if "SENT" in labels and headers.get("From") != mailbox.get("from_header"):
            raise ValueError(
                f"messages[{key!r}] is SENT, so its From header must be {mailbox.get('from_header')!r}, "
                f"got {headers.get('From')!r}"
            )
        _check_stored_copy("messages", key, row, counter)
    seen_inner = set()
    for key, row in drafts.items():
        if row.get("id") != key:
            raise ValueError(f"drafts[{key!r}].id is {row.get('id')!r}; the dictionary key must equal the draft id")
        inner = row.get("messageId")
        if row.get("threadId") != inner:
            raise ValueError(f"drafts[{key!r}].threadId must equal its inner message id {inner!r}")
        if inner in messages:
            raise ValueError(
                f"drafts[{key!r}].messageId {inner!r} collides with a stored message; a draft's inner message is not "
                f"a stored message"
            )
        if inner in seen_inner:
            raise ValueError(f"drafts[{key!r}].messageId {inner!r} is used by another draft")
        seen_inner.add(inner)
        _check_stored_copy("drafts", key, row, counter)
    if mode == "advance":
        for key, row in (before.get("messages") or {}).items():
            if key in messages and messages[key] != row:
                raise ValueError(
                    f"messages[{key!r}] is committed mail and cannot be edited or rewritten in advance mode; "
                    f"a correction is a new message"
                )
        for key, row in (before.get("drafts") or {}).items():
            if key in drafts and drafts[key] != row:
                raise ValueError(f"drafts[{key!r}] cannot be rewritten in advance mode; drafts change only through tools")


# --------------------------------------------------------------------------- environment
class AlumniPost:
    """The office outreach mailbox: composes, stages, sends and reads back stored mail."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ state plumbing
    def _load(self) -> dict:
        return self.config.model_dump()

    def _commit(self, data: dict) -> None:
        self.config = MainModel(**data)

    def _now(self) -> datetime:
        return _parse_dt(self.config.current_time)

    def _now_ms(self) -> int:
        return int(_ms_from_dt(self._now()))

    # ------------------------------------------------------------------ input validation
    @staticmethod
    def _check_recipients(to, cc, bcc) -> Optional[dict]:
        for name, values in (("To", to), ("Cc", cc), ("Bcc", bcc)):
            if not isinstance(values, list):
                return _error(400, f"Invalid {name} header", "invalidArgument")
            for value in values:
                if not _valid_address(value):
                    return _error(400, f"Invalid {name} header", "invalidArgument")
        if not (to or cc or bcc):
            return _error(400, "Recipient address required", "invalidArgument")
        return None

    @staticmethod
    def _check_text(name: str, value) -> Optional[dict]:
        if not isinstance(value, str):
            return _error(400, f"Invalid {name}", "invalidArgument")
        return None

    @staticmethod
    def _check_format(value) -> Optional[dict]:
        if not isinstance(value, str) or value not in FORMATS:
            return _error(400, "Invalid format", "invalidArgument")
        return None

    @staticmethod
    def _check_metadata_headers(value) -> Optional[dict]:
        if value is None:
            return None
        if not isinstance(value, list) or any(not isinstance(name, str) for name in value):
            return _error(400, "Invalid metadataHeaders", "invalidArgument")
        return None

    @staticmethod
    def _check_query(value) -> Optional[dict]:
        if value is None:
            return None
        if not isinstance(value, str):
            return _error(400, "Invalid q", "invalidArgument")
        return None

    @staticmethod
    def _check_max_results(value) -> Optional[dict]:
        if not isinstance(value, int) or isinstance(value, bool) or value < 1:
            return _error(400, "Invalid maxResults", "invalidArgument")
        return None

    @staticmethod
    def _encode_token(kind: str, offset: int, q: Optional[str]) -> str:
        blob = json.dumps({"k": kind, "o": offset, "q": q or ""}, sort_keys=True).encode("utf-8")
        return _b64(blob)

    @staticmethod
    def _resolve_offset(kind: str, token, q) -> tuple:
        if token is None or token == "":
            return 0, None
        if not isinstance(token, str):
            return 0, _error(400, "Invalid page token", "invalidArgument")
        try:
            decoded = json.loads(_unb64(token).decode("utf-8"))
        except Exception:
            return 0, _error(400, "Invalid page token", "invalidArgument")
        if not isinstance(decoded, dict):
            return 0, _error(400, "Invalid page token", "invalidArgument")
        offset = decoded.get("o")
        if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0:
            return 0, _error(400, "Invalid page token", "invalidArgument")
        if decoded.get("k") != kind or decoded.get("q") != (q or ""):
            return 0, _error(400, "Invalid page token", "invalidArgument")
        return offset, None

    # ------------------------------------------------------------------ identifiers
    def _next_message_id(self, data: dict) -> str:
        seq = int(data.get("message_seq", 0))
        taken = set(data.get("messages") or {})
        for row in (data.get("drafts") or {}).values():
            taken.add(row.get("messageId"))
            taken.add(row.get("id"))
        while True:
            seq += 1
            candidate = format(MESSAGE_ID_BASE + seq, "016x")
            if candidate not in taken:
                data["message_seq"] = seq
                return candidate

    def _next_draft_id(self, data: dict) -> str:
        seq = int(data.get("draft_seq", 0))
        taken = set(data.get("drafts") or {})
        while True:
            seq += 1
            candidate = f"r-{DRAFT_ID_BASE + seq - 1}"
            if candidate not in taken:
                data["draft_seq"] = seq
                return candidate

    # ------------------------------------------------------------------ composition
    @staticmethod
    def _build_payload(message_id, to, cc, bcc, subject, body, when) -> Payload:
        headers = [Header(name="From", value=FROM_HEADER)]
        if to:
            headers.append(Header(name="To", value=", ".join(to)))
        if cc:
            headers.append(Header(name="Cc", value=", ".join(cc)))
        if bcc:
            headers.append(Header(name="Bcc", value=", ".join(bcc)))
        headers.append(Header(name="Subject", value=subject))
        headers.append(Header(name="Date", value=_rfc2822_date(when)))
        headers.append(Header(name="Message-ID", value=f"<{message_id}@{MESSAGE_ID_DOMAIN}>"))
        return Payload(headers=headers, body=_message_body(body))

    @staticmethod
    def _rebuild_sent_payload(stored: dict, message_id: str, when: datetime) -> Payload:
        values = {header.get("name"): header.get("value") for header in stored.get("headers") or []}
        headers = [Header(name="From", value=FROM_HEADER)]
        for name in ("To", "Cc", "Bcc"):
            value = values.get(name)
            if value:
                headers.append(Header(name=name, value=value))
        headers.append(Header(name="Subject", value=values.get("Subject", "")))
        headers.append(Header(name="Date", value=_rfc2822_date(when)))
        headers.append(Header(name="Message-ID", value=f"<{message_id}@{MESSAGE_ID_DOMAIN}>"))
        return Payload(headers=headers, body=_message_body(stored.get("body", {}).get("text", "")))

    # ------------------------------------------------------------------ rendering
    def _render_fields(
        self,
        *,
        message_id: str,
        thread_id: str,
        labels: List[str],
        snippet: str,
        history_id: str,
        internal_date: str,
        size_estimate: int,
        payload: Payload,
        fmt: str,
        metadata_headers: Optional[List[str]],
    ) -> dict:
        rendered = {"id": message_id, "threadId": thread_id, "labelIds": list(labels)}
        if fmt == "minimal":
            return rendered
        rendered["snippet"] = snippet
        rendered["historyId"] = history_id
        rendered["internalDate"] = internal_date
        if fmt == "metadata":
            wanted = [
                name.lower()
                for name in (metadata_headers if metadata_headers else DEFAULT_METADATA_HEADERS)
            ]
            rendered["payload"] = {
                "mimeType": payload.mimeType,
                "headers": [
                    {"name": header.name, "value": header.value}
                    for header in payload.headers
                    if header.name.lower() in wanted
                ],
            }
            return rendered
        rendered["sizeEstimate"] = size_estimate
        rendered["payload"] = {
            "mimeType": payload.mimeType,
            "headers": [{"name": header.name, "value": header.value} for header in payload.headers],
            "body": {
                "size": payload.body.size,
                "data": payload.body.data,
                "text": payload.body.text,
            },
        }
        if fmt == "raw":
            rendered["raw"] = _raw_source(payload)
        return rendered

    def _render_message(self, row: Message, fmt: str, metadata_headers: Optional[List[str]]) -> dict:
        return self._render_fields(
            message_id=row.id,
            thread_id=row.threadId,
            labels=list(row.labelIds),
            snippet=row.snippet,
            history_id=row.historyId,
            internal_date=row.internalDate,
            size_estimate=row.sizeEstimate,
            payload=row.payload,
            fmt=fmt,
            metadata_headers=metadata_headers,
        )

    def _render_draft_envelope(self, row: Draft, fmt: str, metadata_headers: Optional[List[str]]) -> dict:
        inner = self._render_fields(
            message_id=row.messageId,
            thread_id=row.threadId,
            labels=["DRAFT"],
            snippet=_snippet(row.payload.body.text),
            history_id=row.historyId,
            internal_date=row.internalDate,
            size_estimate=row.sizeEstimate,
            payload=row.payload,
            fmt=fmt,
            metadata_headers=metadata_headers,
        )
        return {"id": row.id, "message": inner}

    # ------------------------------------------------------------------ tools: send
    @tool
    def send_message(
        self,
        to: List[str],
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: str = "",
        body: str = "",
    ) -> dict:
        """Compose and send one email from the office mailbox to recipients you type.

        Accepts content on syntax alone: a recipient list with at least one valid addr-spec
        address (one '@', non-empty local part, domain with a dot) is required, and display-name
        forms such as "Rosalind T. Achebe <r.achebe@example.com>" are stored exactly as typed.
        Nothing else is checked — no donor identity, ANONYMOUS / DO_NOT_CONTACT suppression, gift
        status, duplicate content or acknowledgement reference — so a 200 proves syntax only. The
        message is filed under SENT with a server timestamp and is never editable afterwards.

        Args:
            to: To addresses as typed, for example ["Rosalind T. Achebe <r.achebe@example.com>"].
                May be empty only when cc or bcc supplies a recipient.
            cc: Cc addresses as typed; omitted means no Cc header.
            bcc: Bcc addresses as typed and kept in the readback Bcc header; omitted means none.
            subject: Subject text stored character for character; blank is legal.
            body: Plain-text body stored character for character; blank is legal.

        Returns:
            The identifier envelope {"id", "threadId", "labelIds": ["SENT"], "internalDate"}
            where internalDate is UTC epoch milliseconds. Read the stored content back with
            get_message using the returned id.
        """
        cc_list = [] if cc is None else cc
        bcc_list = [] if bcc is None else bcc
        error = self._check_recipients(to, cc_list, bcc_list)
        if error is None:
            error = self._check_text("subject", subject) or self._check_text("body", body)
        if error is not None:
            return error
        data = self._load()
        now = self._now()
        internal_date = _ms_from_dt(now)
        history = str(int(data["mailbox"]["history_counter"]) + 1)
        message_id = self._next_message_id(data)
        payload = self._build_payload(message_id, to, cc_list, bcc_list, subject, body, now)
        data["mailbox"]["history_counter"] = int(history)
        data["messages"][message_id] = Message(
            id=message_id,
            threadId=message_id,
            labelIds=["SENT"],
            snippet=_snippet(body),
            historyId=history,
            internalDate=internal_date,
            sizeEstimate=_size_estimate(payload.headers, body),
            payload=payload,
        ).model_dump()
        self._commit(data)
        return {"id": message_id, "threadId": message_id, "labelIds": ["SENT"], "internalDate": internal_date}

    # ------------------------------------------------------------------ tools: read mail
    @tool
    def get_message(
        self,
        id: str,
        format: Literal["full", "metadata", "minimal", "raw"] = "full",
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read one stored message by id without consulting what was submitted; never writes.

        Use this as the independent verification path for an acknowledgement: the returned To,
        Subject and body are what was stored, and internalDate is the server timestamp in UTC
        epoch milliseconds (read it in America/New_York by subtracting four hours in July).

        Args:
            id: Message id from send_message, send_draft, list_messages, get_thread or get_draft.
            format: 'full' (default) returns identifiers, snippet, historyId, internalDate,
                sizeEstimate and payload with headers and body{size, data, text}; 'metadata'
                returns identifiers, snippet, internalDate and only the requested headers;
                'minimal' returns id, threadId and labelIds; 'raw' adds the base64url RFC 2822 source.
            metadata_headers: Header names to keep when format is 'metadata'; defaults to From,
                To, Cc, Bcc, Subject, Date and Message-ID. Ignored for other formats.

        Returns:
            The message resource in the requested format, or a 404 notFound error envelope if the
            id does not name a stored message.
        """
        row = self.config.messages.get(id) if isinstance(id, str) else None
        if row is None:
            return _not_found()
        error = self._check_format(format)
        if error is None:
            error = self._check_metadata_headers(metadata_headers)
        if error is not None:
            return error
        return self._render_message(row, format, metadata_headers)

    @tool
    def list_messages(
        self,
        q: Optional[str] = None,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """List stored message identifiers, newest first, so the sent set can be proven one by one.

        Only stored messages appear; a draft is never returned here. Because results carry only
        identifiers, recipient, subject and body must each be confirmed with get_message.

        Args:
            q: Space-separated AND terms, for example 'label:SENT subject:ACK-2026-07-OB' or
                'to:r.achebe@example.com'. Supported terms: label:SENT|DRAFT|INBOX|UNREAD,
                subject:text, to:text, from:text (case-insensitive substrings), newer_than:Nd
                counted back from the mailbox clock, and bare text matched against subject,
                snippet and body. 'OR' is not an operator; it is treated as a bare term.
                Omitted or empty matches every stored message.
            max_results: Page size 1-500, default 100; larger values are clamped to 500.
            page_token: The nextPageToken of the previous page of the same query; omit for page one.

        Returns:
            {"messages": [{"id", "threadId"}], "resultSizeEstimate": count} plus "nextPageToken"
            when another page exists; an unparsable or mismatched token returns 400 invalidArgument.
        """
        error = self._check_query(q)
        if error is None:
            error = self._check_max_results(max_results)
        if error is not None:
            return error
        offset, error = self._resolve_offset("messages", page_token, q)
        if error is not None:
            return error
        limit = min(max_results, 500)
        terms = _split_terms(q)
        now_ms = self._now_ms()
        ordered = sorted(
            self.config.messages.values(), key=lambda row: (int(row.internalDate), row.id), reverse=True
        )
        matches = [row for row in ordered if _message_matches(row, terms, now_ms)]
        window = matches[offset : offset + limit]
        result = {
            "messages": [{"id": row.id, "threadId": row.threadId} for row in window],
            "resultSizeEstimate": len(matches),
        }
        if offset + limit < len(matches):
            result["nextPageToken"] = self._encode_token("messages", offset + limit, q)
        return result

    # ------------------------------------------------------------------ tools: drafts
    @tool
    def create_draft(
        self,
        to: List[str],
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: str = "",
        body: str = "",
    ) -> dict:
        """Stage a composed email without sending it, so it can be read back before delivery.

        The same syntax-only gate as send_message applies: at least one recipient list entry must be
        a valid addr-spec address and every address must be well formed; blank subject, blank body,
        a wrong-but-valid recipient and content duplicating an existing draft are all accepted. The
        staged content is stored verbatim, nothing is transmitted, and no SENT message exists as a
        result, so a draft can never be mistaken for delivered mail.

        Args:
            to: To addresses as typed; may be empty only when cc or bcc supplies a recipient.
            cc: Cc addresses as typed; omitted means no Cc header.
            bcc: Bcc addresses as typed; omitted means no Bcc header.
            subject: Subject text stored character for character; blank is legal.
            body: Plain-text body stored character for character; blank is legal.

        Returns:
            {"id": draft id, "message": {"id", "threadId", "labelIds": ["DRAFT"]}}. Read the
            staged content with get_draft, or send it later with send_draft using the draft id.
        """
        cc_list = [] if cc is None else cc
        bcc_list = [] if bcc is None else bcc
        error = self._check_recipients(to, cc_list, bcc_list)
        if error is None:
            error = self._check_text("subject", subject) or self._check_text("body", body)
        if error is not None:
            return error
        data = self._load()
        now = self._now()
        history = str(int(data["mailbox"]["history_counter"]) + 1)
        message_id = self._next_message_id(data)
        draft_id = self._next_draft_id(data)
        payload = self._build_payload(message_id, to, cc_list, bcc_list, subject, body, now)
        data["mailbox"]["history_counter"] = int(history)
        data["drafts"][draft_id] = Draft(
            id=draft_id,
            messageId=message_id,
            threadId=message_id,
            internalDate=_ms_from_dt(now),
            historyId=history,
            sizeEstimate=_size_estimate(payload.headers, body),
            payload=payload,
        ).model_dump()
        self._commit(data)
        return {"id": draft_id, "message": {"id": message_id, "threadId": message_id, "labelIds": ["DRAFT"]}}

    @tool
    def list_drafts(
        self,
        q: Optional[str] = None,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """List the drafts still held by the mailbox, newest first, so staged mail can be proven.

        A draft that has been sent is gone from this list, and drafts never appear in
        list_messages, so this listing distinguishes prepared from delivered acknowledgements.

        Args:
            q: Space-separated AND terms applied to staged content: subject:text, to:text,
                from:text, label:DRAFT, newer_than:Nd, and bare text matched against subject and
                body. Omitted or empty returns every draft.
            max_results: Page size 1-500, default 100; larger values are clamped to 500.
            page_token: The nextPageToken of the previous page of the same query; omit for page one.

        Returns:
            {"drafts": [{"id", "message": {"id", "threadId", "labelIds": ["DRAFT"]}}],
            "resultSizeEstimate": count} plus "nextPageToken" when another page exists.
        """
        error = self._check_query(q)
        if error is None:
            error = self._check_max_results(max_results)
        if error is not None:
            return error
        offset, error = self._resolve_offset("drafts", page_token, q)
        if error is not None:
            return error
        limit = min(max_results, 500)
        terms = _split_terms(q)
        now_ms = self._now_ms()
        ordered = sorted(
            self.config.drafts.values(), key=lambda row: (int(row.internalDate), row.id), reverse=True
        )
        matches = [row for row in ordered if _draft_matches(row, terms, now_ms)]
        window = matches[offset : offset + limit]
        result = {
            "drafts": [
                {"id": row.id, "message": {"id": row.messageId, "threadId": row.threadId, "labelIds": ["DRAFT"]}}
                for row in window
            ],
            "resultSizeEstimate": len(matches),
        }
        if offset + limit < len(matches):
            result["nextPageToken"] = self._encode_token("drafts", offset + limit, q)
        return result

    @tool
    def get_draft(
        self,
        id: str,
        format: Literal["full", "metadata", "minimal", "raw"] = "full",
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read one draft's stored recipients, subject, body and timestamp before it is sent.

        Reading never marks, changes or sends anything, so a staged acknowledgement can be checked
        while it is still correctable with update_draft.

        Args:
            id: Draft id from create_draft or list_drafts, of the form 'r-' plus digits.
            format: 'full' (default) returns the inner message with headers and body
                {size, data, text}; 'metadata' keeps only the requested headers; 'minimal' returns
                the inner id, threadId and labelIds; 'raw' adds the base64url RFC 2822 source.
            metadata_headers: Header names to keep when format is 'metadata'; defaults to From,
                To, Cc, Bcc, Subject, Date and Message-ID. Ignored for other formats.

        Returns:
            {"id": draft id, "message": the inner message resource in the requested format}, or a
            404 notFound error envelope when the draft id is unknown.
        """
        row = self.config.drafts.get(id) if isinstance(id, str) else None
        if row is None:
            return _not_found()
        error = self._check_format(format)
        if error is None:
            error = self._check_metadata_headers(metadata_headers)
        if error is not None:
            return error
        return self._render_draft_envelope(row, format, metadata_headers)

    @tool
    def update_draft(
        self,
        id: str,
        to: List[str],
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: str = "",
        body: str = "",
    ) -> dict:
        """Replace an unsent draft's recipients, subject and body wholesale, keeping its draft id.

        Every supplied field replaces the stored one, so omitted cc, bcc, subject or body become
        empty; a new inner message id, threadId and internalDate are assigned and the replaced
        content is discarded. The same syntax-only gate applies: an unknown draft id returns 404,
        and a missing recipient or malformed address returns 400 with nothing changed. No donor,
        suppression or duplicate check is made.

        Args:
            id: Draft id from create_draft or list_drafts, of the form 'r-' plus digits.
            to: Replacement To addresses as typed; may be empty only when cc or bcc supplies one.
            cc: Replacement Cc addresses as typed; omitted means no Cc header.
            bcc: Replacement Bcc addresses as typed; omitted means no Bcc header.
            subject: Replacement subject stored character for character; blank is legal.
            body: Replacement plain-text body stored character for character; blank is legal.

        Returns:
            {"id": the unchanged draft id, "message": {"id", "threadId", "labelIds": ["DRAFT"]}}
            with the new inner message id. Read the revision with get_draft before sending it.
        """
        row = self.config.drafts.get(id) if isinstance(id, str) else None
        if row is None:
            return _not_found()
        cc_list = [] if cc is None else cc
        bcc_list = [] if bcc is None else bcc
        error = self._check_recipients(to, cc_list, bcc_list)
        if error is None:
            error = self._check_text("subject", subject) or self._check_text("body", body)
        if error is not None:
            return error
        data = self._load()
        now = self._now()
        history = str(int(data["mailbox"]["history_counter"]) + 1)
        message_id = self._next_message_id(data)
        payload = self._build_payload(message_id, to, cc_list, bcc_list, subject, body, now)
        data["mailbox"]["history_counter"] = int(history)
        data["drafts"][id] = Draft(
            id=id,
            messageId=message_id,
            threadId=message_id,
            internalDate=_ms_from_dt(now),
            historyId=history,
            sizeEstimate=_size_estimate(payload.headers, body),
            payload=payload,
        ).model_dump()
        self._commit(data)
        return {"id": id, "message": {"id": message_id, "threadId": message_id, "labelIds": ["DRAFT"]}}

    @tool
    def send_draft(self, id: str) -> dict:
        """Deliver a staged draft, storing a new immutable SENT message and removing the draft.

        The stored draft content goes out without further business validation, so a wrong-but-valid
        recipient or a suppressed donor is still delivered; only an unknown draft id is refused.
        The SENT message gets a freshly assigned id that is never the draft's inner message id, a
        new thread of its own, the mailbox clock as internalDate, and the draft's typed To, Cc, Bcc,
        subject and body. The draft then disappears from list_drafts and get_draft.

        Args:
            id: Draft id from create_draft or list_drafts, of the form 'r-' plus digits.

        Returns:
            {"id", "threadId", "labelIds": ["SENT"], "internalDate"} for the sent message; read
            exactly what went out with get_message using the returned id. Unknown ids return 404.
        """
        row = self.config.drafts.get(id) if isinstance(id, str) else None
        if row is None:
            return _not_found()
        data = self._load()
        now = self._now()
        internal_date = _ms_from_dt(now)
        history = str(int(data["mailbox"]["history_counter"]) + 1)
        stored = data["drafts"].pop(id)
        message_id = self._next_message_id(data)
        payload = self._rebuild_sent_payload(stored["payload"], message_id, now)
        text = payload.body.text
        data["mailbox"]["history_counter"] = int(history)
        data["messages"][message_id] = Message(
            id=message_id,
            threadId=message_id,
            labelIds=["SENT"],
            snippet=_snippet(text),
            historyId=history,
            internalDate=internal_date,
            sizeEstimate=_size_estimate(payload.headers, text),
            payload=payload,
        ).model_dump()
        self._commit(data)
        return {"id": message_id, "threadId": message_id, "labelIds": ["SENT"], "internalDate": internal_date}

    # ------------------------------------------------------------------ tools: threads
    @tool
    def get_thread(
        self,
        id: str,
        format: Literal["full", "metadata", "minimal", "raw"] = "full",
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read one thread with all of its stored messages, oldest first.

        Threads are grouped by the server, not by donor or gift, so this shows whether a sent
        acknowledgement stands alone in its own thread or shares one with earlier correspondence.
        A message still sitting in a draft is invisible here, and reading never writes.

        Args:
            id: Thread id, which is the threadId returned by send_message, send_draft, get_message
                or list_messages, and the first message id of a seeded thread.
            format: 'full' (default) renders each message with headers and body {size, data, text};
                'metadata' keeps only the requested headers; 'minimal' returns each id, threadId
                and labelIds; 'raw' adds each message's base64url RFC 2822 source.
            metadata_headers: Header names to keep when format is 'metadata'; defaults to From,
                To, Cc, Bcc, Subject, Date and Message-ID. Ignored for other formats.

        Returns:
            {"id", "snippet" and "historyId" of the newest message, "messages": [message
            resources]}, or a 404 notFound error envelope when no stored message has that thread id.
        """
        error = self._check_format(format)
        if error is None:
            error = self._check_metadata_headers(metadata_headers)
        if error is not None:
            return error
        members = (
            [row for row in self.config.messages.values() if row.threadId == id]
            if isinstance(id, str)
            else []
        )
        if not members:
            return _not_found()
        members.sort(key=lambda row: (int(row.internalDate), row.id))
        latest = members[-1]
        return {
            "id": id,
            "snippet": latest.snippet,
            "historyId": latest.historyId,
            "messages": [self._render_message(row, format, metadata_headers) for row in members],
        }


TOOL_CLASS = AlumniPost
