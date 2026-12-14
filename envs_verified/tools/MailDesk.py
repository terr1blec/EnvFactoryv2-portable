"""MailDesk: Ridgeline Project Office labeled client-email console.

State model (Pydantic v2) plus the MailDesk tool environment.
"""

from __future__ import annotations

import base64
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool


DENVER = ZoneInfo("America/Denver")
UTC = timezone.utc

AUTHORING_POLICY = {
    "seed": [
        "/labels",
        "/threads",
        "/messages",
        "/attachments",
        "/drafts",
    ],
    "advance": [
        "/messages",
        "/attachments",
        "/threads",
    ],
    "protected": [
        "/current_time",
        "/history_seq",
        "/draft_seq",
        "/thread_seq",
        "/message_seq",
        "/attachment_seq",
        "/letter_seq",
        "/operator",
        "/userId",
        "/timezone",
        "/utc_offset",
        "/office_hours",
        "/search_operators",
        "/attachment_mime_types",
    ],
    "collections": {
        "/labels": {"key": "id"},
        "/threads": {"key": "id"},
        "/messages": {"key": "id"},
        "/attachments": {"key": "attachmentId"},
        "/drafts": {"key": "id"},
    },
}


# --------------------------------------------------------------------------
# Reference/opening constants
# --------------------------------------------------------------------------

OPENING_TIME = "2026-07-20T15:00:00+00:00"

SEARCH_OPERATORS = [
    {"operator": "from:", "meaning": "match words in the From header"},
    {"operator": "to:", "meaning": "match words in the To or Cc header"},
    {"operator": "subject:", "meaning": "match words in the Subject header"},
    {"operator": "label:", "meaning": "match a label name"},
    {"operator": "has:attachment", "meaning": "messages carrying at least one attachment part"},
    {"operator": "filename:pdf", "meaning": "attachment filename extension"},
    {"operator": "after:", "meaning": "received on or after a YYYY/MM/DD date (Denver)"},
    {"operator": "before:", "meaning": "received before a YYYY/MM/DD date (Denver)"},
    {"operator": "newer_than:", "meaning": "received within the last N days"},
    {"operator": "rfc822msgid:", "meaning": "match the Message-ID header"},
]

ATTACHMENT_MIME_TYPES = ["application/pdf", "text/plain", "image/png"]

SYSTEM_LABELS = [
    ("INBOX", "INBOX", "show", "labelShow"),
    ("SENT", "SENT", "show", "labelShow"),
    ("DRAFT", "DRAFT", "hide", "labelHide"),
    ("UNREAD", "UNREAD", "show", "labelShowIfUnread"),
    ("STARRED", "STARRED", "show", "labelShow"),
    ("IMPORTANT", "IMPORTANT", "show", "labelShow"),
    ("SPAM", "SPAM", "hide", "labelHide"),
    ("TRASH", "TRASH", "hide", "labelHide"),
]

USER_LABELS = [
    ("Label_12", "Clients/Tamarack Utilities"),
    ("Label_13", "Contracts/Scope changes"),
]

# Opening Tamarack thread
TAM_THREAD_ID = "19a1b2c3d4e5f6a7"
TAM_DRAFT_THREAD_MSG = "19a1b2c3d4e5f5c0"  # unsigned 3 July draft letter
TAM_SIGNED_MSG = "19a1b2c3d4e5f600"  # signed letter, 17 July 15:12 MDT
TAM_SIGNED_ATTACHMENT = "ANGjdJ9xTAMSC014signed"
TAM_DRAFT_ATTACHMENT = "ANGjdJ9xTAMSC014draft"
TAM_SIGNED_MSGTIME = "2026-07-17T15:12:00-06:00"
TAM_DRAFT_MSGTIME = "2026-07-03T10:04:00-06:00"
TAM_DRAFT_MSGID = "<CAF0y@tamarack.example>"
TAM_SIGNED_MSGID = "<CAF1x@tamarack.example>"
OPENING_DRAFT_ID = "r-8877665544"
OPENING_DRAFT_MSG_ID = "19a1b2c3d4e5f700"


# --------------------------------------------------------------------------
# Date/clock helpers
# --------------------------------------------------------------------------

def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant with an offset (or a naive local Denver value)."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("a date-time string is required")
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError(f"invalid date-time {value!r}") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=DENVER)
    return parsed.astimezone(UTC)


def _denver(value: datetime) -> str:
    return value.astimezone(DENVER).isoformat()


def _epoch_ms(value: datetime) -> str:
    return str(int(round(value.astimezone(UTC).timestamp() * 1000)))


def _from_epoch_ms(value: str) -> datetime:
    return datetime.fromtimestamp(int(value) / 1000, tz=UTC)


def _denver_date(value: str) -> str:
    """Validate a strict YYYY-MM-DD Denver calendar date and return it unchanged."""
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ValueError(f"date {value!r} must be YYYY-MM-DD")
    parsed = datetime.strptime(value, "%Y-%m-%d").date()
    if parsed.isoformat() != value:
        raise ValueError(f"date {value!r} must be YYYY-MM-DD")
    return value


_MONTH_ABBR = {
    name: number
    for number, name in enumerate(
        [
            "jan",
            "feb",
            "mar",
            "apr",
            "may",
            "jun",
            "jul",
            "aug",
            "sep",
            "oct",
            "nov",
            "dec",
        ],
        start=1,
    )
}


def _validate_date_header(value: str) -> Optional[str]:
    """Refuse a Date header that names an impossible calendar date.

    The header is otherwise retained verbatim; only a date-like token inside it is
    checked for calendar validity.
    """
    text = value.strip()
    try:
        if parsedate_to_datetime(text) is not None:
            return None
    except (TypeError, ValueError, IndexError):
        pass
    for match in re.finditer(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", text):
        try:
            datetime(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        except ValueError:
            return (
                "date_header contains an impossible calendar date: "
                f"{match.group(0)}"
            )
    for match in re.finditer(r"(\d{1,2})[\s-]+([A-Za-z]{3,9})\.?[\s-]+(\d{4})", text):
        month = _MONTH_ABBR.get(match.group(2)[:3].lower())
        if month is None:
            continue
        try:
            datetime(int(match.group(3)), month, int(match.group(1)))
        except ValueError:
            return (
                "date_header contains an impossible calendar date: "
                f"{match.group(0)}"
            )
    for match in re.finditer(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", text):
        month = _MONTH_ABBR.get(match.group(1)[:3].lower())
        if month is None:
            continue
        try:
            datetime(int(match.group(3)), month, int(match.group(2)))
        except ValueError:
            return (
                "date_header contains an impossible calendar date: "
                f"{match.group(0)}"
            )
    return None


def _date_header(value: datetime) -> str:
    local = value.astimezone(DENVER)
    offset = local.utcoffset() or timedelta(0)
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    hh, mm = divmod(total // 60, 60)
    return local.strftime("%a, %d %b %Y %H:%M:%S ") + f"{sign}{hh:02d}{mm:02d}"


# --------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------

class Label(BaseModel):
    id: str
    name: str
    type: Literal["system", "user"]
    messageListVisibility: Literal["show", "hide"]
    labelListVisibility: Literal["labelShow", "labelShowIfUnread", "labelHide"]
    messagesTotal: int = 0
    messagesUnread: int = 0
    threadsTotal: int = 0
    threadsUnread: int = 0


class Header(BaseModel):
    name: str
    value: str


class Body(BaseModel):
    size: int = 0
    attachmentId: Optional[str] = None
    data: Optional[str] = None


class MessagePart(BaseModel):
    partId: str = ""
    mimeType: str
    filename: str = ""
    headers: List[Header] = Field(default_factory=list)
    body: Body = Field(default_factory=Body)
    parts: List["MessagePart"] = Field(default_factory=list)


class Thread(BaseModel):
    id: str
    historyId: str
    snippet: str = ""
    subject: str = ""
    participants: List[str] = Field(default_factory=list)
    message_count: int = 0
    last_message_at: str = ""


class Message(BaseModel):
    id: str
    threadId: str
    labelIds: List[str] = Field(default_factory=list)
    snippet: str = ""
    historyId: str = "0"
    internalDate: str
    sizeEstimate: int = 0
    payload: MessagePart
    raw: Optional[str] = None


class Attachment(BaseModel):
    attachmentId: str
    messageId: str
    partId: str
    filename: str
    mimeType: str
    size: int
    data: str


class DraftMessage(BaseModel):
    id: str
    threadId: str
    labelIds: List[str] = Field(default_factory=lambda: ["DRAFT"])
    to: List[str] = Field(default_factory=list)
    cc: List[str] = Field(default_factory=list)
    subject: str = ""
    body_text: str = ""
    in_reply_to: Optional[str] = None
    references: List[str] = Field(default_factory=list)


class Draft(BaseModel):
    id: str
    message: DraftMessage
    status: Literal["UNSENT", "HELD", "SENT"] = "UNSENT"
    hold_reason: Optional[str] = None
    held_since: Optional[str] = None
    modified_seq: int = 0


class ClientLetterReference(BaseModel):
    reference: str
    client_letter_reference: str
    engagement_code: str
    thread_reference: str
    message_reference: str
    attachment_reference: str
    filename: str
    mime_type: str
    size: int
    signatory: str
    signatory_organization: str
    letter_date: str
    received_at: str
    effective_date: str
    supersedes_message_reference: Optional[str] = None
    status: Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"] = "ACTIVE"
    superseded_by: Optional[str] = None
    withdrawn_by_message_reference: Optional[str] = None
    status_reason: Optional[str] = None
    created_seq: int = 0


class Operator(BaseModel):
    name: str = "Nia Okafor"
    role: str = "correspondence coordinator"
    email: str = "projects@ridgeline.example"
    sole_sender: bool = True


class MainModel(BaseModel):
    model_config = ConfigDict(validate_default=True)

    current_time: str = OPENING_TIME
    userId: str = "me"
    operator: Operator = Field(default_factory=Operator)
    timezone: str = "America/Denver"
    utc_offset: str = "-06:00"
    office_hours: str = "08:30-17:30 America/Denver, Monday-Friday"
    search_operators: List[Dict[str, str]] = Field(
        default_factory=lambda: [dict(item) for item in SEARCH_OPERATORS]
    )
    attachment_mime_types: List[str] = Field(
        default_factory=lambda: list(ATTACHMENT_MIME_TYPES)
    )
    labels: Dict[str, Label] = Field(
        default_factory=lambda: _opening_state()["labels"]
    )
    threads: Dict[str, Thread] = Field(
        default_factory=lambda: _opening_state()["threads"]
    )
    messages: Dict[str, Message] = Field(
        default_factory=lambda: _opening_state()["messages"]
    )
    attachments: Dict[str, Attachment] = Field(
        default_factory=lambda: _opening_state()["attachments"]
    )
    drafts: Dict[str, Draft] = Field(
        default_factory=lambda: _opening_state()["drafts"]
    )
    letter_references: Dict[str, ClientLetterReference] = Field(default_factory=dict)
    history_seq: int = 2
    thread_seq: int = 1
    message_seq: int = 2
    attachment_seq: int = 2
    draft_seq: int = 1
    letter_seq: int = 0


MessagePart.model_rebuild()


# --------------------------------------------------------------------------
# Opening fixtures
# --------------------------------------------------------------------------

def _opening_state() -> dict:
    state: dict = {
        "current_time": OPENING_TIME,
        "userId": "me",
        "operator": Operator().model_dump(),
        "timezone": "America/Denver",
        "utc_offset": "-06:00",
        "office_hours": "08:30-17:30 America/Denver, Monday-Friday",
        "search_operators": [dict(item) for item in SEARCH_OPERATORS],
        "attachment_mime_types": list(ATTACHMENT_MIME_TYPES),
        "labels": {},
        "threads": {},
        "messages": {},
        "attachments": {},
        "drafts": {},
        "letter_references": {},
        "history_seq": 2,
        "thread_seq": 1,
        "message_seq": 2,
        "attachment_seq": 2,
        "draft_seq": 1,
        "letter_seq": 0,
    }

    for lid, name, mlv, llv in SYSTEM_LABELS:
        state["labels"][lid] = Label(
            id=lid,
            name=name,
            type="system",
            messageListVisibility=mlv,
            labelListVisibility=llv,
        ).model_dump()
    for lid, name in USER_LABELS:
        state["labels"][lid] = Label(
            id=lid,
            name=name,
            type="user",
            messageListVisibility="show",
            labelListVisibility="labelShow",
        ).model_dump()

    draft_body = (
        "Attached is our draft scope change for the Meter Portal Rollout covering the "
        "batch reconciliation work. Unsigned — for Tamarack review before signature."
    )
    signed_body = (
        "Please find attached the signed scope change TAM-SC-014 for the Meter Portal "
        "Rollout, effective 20 July 2026. This signed version supersedes the unsigned "
        "3 July draft; it is the only signed version in this thread."
    )

    draft_date = _parse_instant(TAM_DRAFT_MSGTIME)
    signed_date = _parse_instant(TAM_SIGNED_MSGTIME)

    def _part_tree(body_text: str, attach_id: str, filename: str, size: int) -> MessagePart:
        return MessagePart(
            partId="",
            mimeType="multipart/mixed",
            filename="",
            headers=[],
            body=Body(size=0),
            parts=[
                MessagePart(
                    partId="0",
                    mimeType="text/plain",
                    filename="",
                    headers=[],
                    body=Body(
                        size=len(body_text),
                        data=base64.urlsafe_b64encode(body_text.encode("utf-8")).decode("ascii"),
                    ),
                    parts=[],
                ),
                MessagePart(
                    partId="1",
                    mimeType="application/pdf",
                    filename=filename,
                    headers=[
                        Header(
                            name="Content-Disposition",
                            value=f'attachment; filename="{filename}"',
                        )
                    ],
                    body=Body(size=size, attachmentId=attach_id),
                    parts=[],
                ),
            ],
        )

    state["messages"][TAM_DRAFT_THREAD_MSG] = Message(
        id=TAM_DRAFT_THREAD_MSG,
        threadId=TAM_THREAD_ID,
        labelIds=["INBOX", "Label_12", "Label_13"],
        snippet=draft_body[:200],
        historyId="1",
        internalDate=_epoch_ms(draft_date),
        sizeEstimate=96210,
        payload=MessagePart(
            partId="",
            mimeType="multipart/mixed",
            filename="",
            headers=[
                Header(name="From", value="R. Sandoval <r.sandoval@tamarack.example>"),
                Header(name="To", value="projects@ridgeline.example"),
                Header(name="Subject", value="Draft scope change TAM-SC-014 (unsigned)"),
                Header(name="Date", value=_date_header(draft_date)),
                Header(name="Message-ID", value=TAM_DRAFT_MSGID),
            ],
            body=Body(size=0),
            parts=_part_tree(
                draft_body,
                TAM_DRAFT_ATTACHMENT,
                "TAM-SC-014-draft.pdf",
                84211,
            ).parts,
        ),
    ).model_dump()

    state["messages"][TAM_SIGNED_MSG] = Message(
        id=TAM_SIGNED_MSG,
        threadId=TAM_THREAD_ID,
        labelIds=["INBOX", "UNREAD", "Label_12", "Label_13"],
        snippet=signed_body[:200],
        historyId="2",
        internalDate=_epoch_ms(signed_date),
        sizeEstimate=41235,
        payload=MessagePart(
            partId="",
            mimeType="multipart/mixed",
            filename="",
            headers=[
                Header(name="From", value="R. Sandoval <r.sandoval@tamarack.example>"),
                Header(name="To", value="projects@ridgeline.example"),
                Header(name="Cc", value="finance@tamarack.example"),
                Header(name="Subject", value="Signed scope change TAM-SC-014"),
                Header(name="Date", value=_date_header(signed_date - timedelta(seconds=18))),
                Header(name="Message-ID", value=TAM_SIGNED_MSGID),
                Header(name="In-Reply-To", value=TAM_DRAFT_MSGID),
                Header(name="References", value=f"{TAM_DRAFT_MSGID}"),
            ],
            body=Body(size=0),
            parts=_part_tree(
                signed_body,
                TAM_SIGNED_ATTACHMENT,
                "TAM-SC-014-signed.pdf",
                184320,
            ).parts,
        ),
    ).model_dump()

    state["attachments"][TAM_DRAFT_ATTACHMENT] = Attachment(
        attachmentId=TAM_DRAFT_ATTACHMENT,
        messageId=TAM_DRAFT_THREAD_MSG,
        partId="1",
        filename="TAM-SC-014-draft.pdf",
        mimeType="application/pdf",
        size=84211,
        data=base64.urlsafe_b64encode(
            b"%PDF-1.4\n%DRAFT UNSIGNED TAM-SC-014 2026-07-03\n"
        ).decode("ascii"),
    ).model_dump()

    state["attachments"][TAM_SIGNED_ATTACHMENT] = Attachment(
        attachmentId=TAM_SIGNED_ATTACHMENT,
        messageId=TAM_SIGNED_MSG,
        partId="1",
        filename="TAM-SC-014-signed.pdf",
        mimeType="application/pdf",
        size=184320,
        data=base64.urlsafe_b64encode(
            b"%PDF-1.4\n%SIGNED TAM-SC-014 2026-07-17 R. Sandoval Tamarack Utilities\n"
        ).decode("ascii"),
    ).model_dump()

    state["threads"][TAM_THREAD_ID] = Thread(
        id=TAM_THREAD_ID,
        historyId="2",
        snippet=signed_body[:200],
        subject="Signed scope change TAM-SC-014",
        participants=[
            "r.sandoval@tamarack.example",
            "projects@ridgeline.example",
            "finance@tamarack.example",
        ],
        message_count=2,
        last_message_at=_denver(signed_date),
    ).model_dump()

    ack_body = "Thank you — acknowledging receipt of the signed scope change."
    state["drafts"][OPENING_DRAFT_ID] = Draft(
        id=OPENING_DRAFT_ID,
        message=DraftMessage(
            id=OPENING_DRAFT_MSG_ID,
            threadId=TAM_THREAD_ID,
            labelIds=["DRAFT"],
            to=["r.sandoval@tamarack.example"],
            cc=[],
            subject="Re: Signed scope change TAM-SC-014",
            body_text=ack_body,
            in_reply_to=TAM_SIGNED_MSGID,
            references=[TAM_DRAFT_MSGID, TAM_SIGNED_MSGID],
        ),
        status="UNSENT",
        hold_reason=None,
        held_since=None,
        modified_seq=1,
    ).model_dump()

    state["history_seq"] = 2
    state["thread_seq"] = 1
    state["message_seq"] = 2
    state["attachment_seq"] = 2
    state["draft_seq"] = 1
    state["letter_seq"] = 0
    _apply_label_stats(state)
    return state


# --------------------------------------------------------------------------
# Errors
# --------------------------------------------------------------------------

_REASONS = {
    400: ("INVALID_ARGUMENT", "invalidArgument"),
    404: ("NOT_FOUND", "notFound"),
}


def _error(code: int, message: str) -> dict:
    status, reason = _REASONS.get(code, ("INVALID_ARGUMENT", "invalidArgument"))
    return {
        "error": {
            "code": code,
            "message": message,
            "errors": [{"message": message, "domain": "global", "reason": reason}],
            "status": status,
        }
    }


def _invalid(message: str) -> dict:
    return _error(400, message)


def _not_found(message: str = "Requested entity was not found.") -> dict:
    return _error(404, message)


def _failed_precondition(message: str) -> dict:
    return {
        "error": {
            "code": 400,
            "message": message,
            "errors": [
                {"message": message, "domain": "global", "reason": "failedPrecondition"}
            ],
            "status": "FAILED_PRECONDITION",
        }
    }


def _is_error(payload: dict) -> bool:
    return isinstance(payload, dict) and "error" in payload


# --------------------------------------------------------------------------
# Authoring validation
# --------------------------------------------------------------------------

def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring."""
    labels = after.get("labels", {})
    threads = after.get("threads", {})
    messages = after.get("messages", {})
    attachments = after.get("attachments", {})
    letters = after.get("letter_references", {})

    for mid, msg in messages.items():
        if msg.get("threadId") not in threads:
            raise ValueError(
                f"message {mid}: threadId {msg.get('threadId')!r} does not name an existing "
                f"thread; accepted values are existing thread ids such as "
                f"{sorted(threads)[:3]}"
            )
        for lid in msg.get("labelIds", []):
            if lid not in labels:
                raise ValueError(
                    f"message {mid}: labelIds entry {lid!r} is not a declared label; "
                    f"use ids from /labels"
                )

    for aid, att in attachments.items():
        parent = messages.get(att.get("messageId"))
        if parent is None:
            raise ValueError(
                f"attachment {aid}: messageId {att.get('messageId')!r} does not name an "
                f"existing message; an attachment reference is scoped to its message"
            )

    seen_active: Dict[tuple, str] = {}
    for ref, rec in letters.items():
        if rec.get("status") == "ACTIVE":
            key = (rec.get("engagement_code"), rec.get("client_letter_reference"))
            if key in seen_active:
                raise ValueError(
                    f"letter reference {ref}: an ACTIVE record for engagement "
                    f"{key[0]!r} / letter {key[1]!r} already exists ({seen_active[key]}); "
                    f"only one ACTIVE record per engagement and letter reference is allowed"
                )
            seen_active[key] = ref
        msg = messages.get(rec.get("message_reference"))
        if msg is None:
            raise ValueError(
                f"letter reference {ref}: message_reference "
                f"{rec.get('message_reference')!r} does not name an existing message"
            )
        if "SENT" in msg.get("labelIds", []):
            raise ValueError(
                f"letter reference {ref}: message_reference {msg.get('id')!r} is outbound; "
                f"a letter reference must cite an inbound message"
            )
        att = attachments.get(rec.get("attachment_reference"))
        if att is None or att.get("messageId") != msg.get("id"):
            raise ValueError(
                f"letter reference {ref}: attachment_reference "
                f"{rec.get('attachment_reference')!r} does not belong to message "
                f"{msg.get('id')!r}"
            )
        sup = rec.get("supersedes_message_reference")
        if sup is not None:
            prior = messages.get(sup)
            if prior is None or prior.get("threadId") != msg.get("threadId"):
                raise ValueError(
                    f"letter reference {ref}: supersedes_message_reference {sup!r} must be "
                    f"another message in the same thread"
                )
    for did, draft in after.get("drafts", {}).items():
        if draft.get("message", {}).get("threadId") not in threads:
            raise ValueError(
                f"draft {did}: threadId does not name an existing thread"
            )


def _label_stats(state: dict) -> Dict[str, Dict[str, int]]:
    labels = state.get("labels", {}) or {}
    stats = {
        lid: {
            "messagesTotal": 0,
            "messagesUnread": 0,
            "threadsTotal": 0,
            "threadsUnread": 0,
        }
        for lid in labels
    }
    seen_threads: Dict[str, List[str]] = {lid: [] for lid in labels}
    seen_unread: Dict[str, List[str]] = {lid: [] for lid in labels}
    for msg in (state.get("messages", {}) or {}).values():
        label_ids = msg.get("labelIds", []) or []
        unread = "UNREAD" in label_ids
        thread_id = msg.get("threadId", "")
        for lid in label_ids:
            if lid not in stats:
                continue
            stats[lid]["messagesTotal"] += 1
            if unread:
                stats[lid]["messagesUnread"] += 1
            if thread_id not in seen_threads[lid]:
                seen_threads[lid].append(thread_id)
            if unread and thread_id not in seen_unread[lid]:
                seen_unread[lid].append(thread_id)
    for lid in stats:
        stats[lid]["threadsTotal"] = len(seen_threads[lid])
        stats[lid]["threadsUnread"] = len(seen_unread[lid])
    return stats


def _apply_label_stats(state: dict) -> None:
    for lid, row in _label_stats(state).items():
        if lid in (state.get("labels") or {}):
            state["labels"][lid].update(row)


def _iter_parts(part: MessagePart):
    yield part
    for child in part.parts:
        yield from _iter_parts(child)


def _part_text(part: MessagePart) -> str:
    for node in _iter_parts(part):
        if node.mimeType.startswith("text/") and node.body.data:
            try:
                return base64.urlsafe_b64decode(node.body.data.encode("ascii")).decode(
                    "utf-8", "replace"
                )
            except Exception:
                return ""
    return ""


def _build_part_tree(body_text: str, attachments: List[Attachment]) -> MessagePart:
    encoded = base64.urlsafe_b64encode(body_text.encode("utf-8")).decode("ascii")
    if not attachments:
        return MessagePart(
            partId="",
            mimeType="text/plain",
            filename="",
            headers=[],
            body=Body(size=len(body_text.encode("utf-8")), data=encoded),
            parts=[],
        )
    parts = [
        MessagePart(
            partId="0",
            mimeType="text/plain",
            filename="",
            headers=[],
            body=Body(size=len(body_text.encode("utf-8")), data=encoded),
            parts=[],
        )
    ]
    for idx, att in enumerate(attachments, start=1):
        parts.append(
            MessagePart(
                partId=str(idx),
                mimeType=att.mimeType,
                filename=att.filename,
                headers=[
                    Header(
                        name="Content-Disposition",
                        value=f'attachment; filename="{att.filename}"',
                    )
                ],
                body=Body(size=att.size, attachmentId=att.attachmentId),
                parts=[],
            )
        )
    return MessagePart(
        partId="",
        mimeType="multipart/mixed",
        filename="",
        headers=[],
        body=Body(size=0),
        parts=parts,
    )


# --------------------------------------------------------------------------
# Environment
# --------------------------------------------------------------------------

class MailDesk:
    """Labeled client-email console for the Ridgeline correspondence coordinator."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------- clock and identifiers ----------------

    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _now_local(self) -> str:
        return _denver(self._now())

    def _next_history(self) -> str:
        self.config.history_seq += 1
        return str(self.config.history_seq)

    def _taken_ids(self) -> List[str]:
        taken: List[str] = []
        taken.extend(self.config.messages.keys())
        taken.extend(self.config.threads.keys())
        taken.extend(self.config.drafts.keys())
        taken.extend(self.config.attachments.keys())
        taken.extend(self.config.letter_references.keys())
        for draft in self.config.drafts.values():
            taken.append(draft.message.id)
        return taken

    def _alloc_message_id(self) -> str:
        taken = self._taken_ids()
        while True:
            self.config.message_seq += 1
            candidate = f"19a1b2c3d4e5f{self.config.message_seq:03x}"
            if candidate not in taken:
                return candidate

    def _alloc_thread_id(self) -> str:
        taken = self._taken_ids()
        while True:
            self.config.thread_seq += 1
            candidate = f"19a1b2c3d4e6a{self.config.thread_seq:03x}"
            if candidate not in taken:
                return candidate

    def _alloc_draft_id(self) -> str:
        taken = self._taken_ids()
        while True:
            self.config.draft_seq += 1
            candidate = f"r-{8877665544 + self.config.draft_seq}"
            if candidate not in taken:
                return candidate

    def _alloc_attachment_id(self) -> str:
        taken = self._taken_ids()
        while True:
            self.config.attachment_seq += 1
            candidate = f"ANGjdJ9x{self.config.attachment_seq:04d}"
            if candidate not in taken:
                return candidate

    def _alloc_letter_reference(self) -> str:
        taken = self._taken_ids()
        while True:
            self.config.letter_seq += 1
            candidate = f"LR-{0x3f9a12 + self.config.letter_seq:06x}"
            if candidate not in taken:
                return candidate

    # ---------------- derived state helpers ----------------

    def _refresh_counts(self) -> None:
        stats = _label_stats(self.config.model_dump())
        for lid, label in self.config.labels.items():
            row = stats.get(lid)
            if row:
                label.messagesTotal = row["messagesTotal"]
                label.messagesUnread = row["messagesUnread"]
                label.threadsTotal = row["threadsTotal"]
                label.threadsUnread = row["threadsUnread"]

    def _header_value(self, msg: Message, name: str) -> Optional[str]:
        for header in msg.payload.headers:
            if header.name.lower() == name.lower():
                return header.value
        return None

    def _message_text(self, msg: Message) -> str:
        text = _part_text(msg.payload)
        return text if text else msg.snippet

    def _thread_messages(self, thread_id: str) -> List[Message]:
        rows = [m for m in self.config.messages.values() if m.threadId == thread_id]
        rows.sort(key=lambda m: (int(m.internalDate), m.id))
        return rows

    def _latest_message(self, thread_id: str) -> Optional[Message]:
        rows = self._thread_messages(thread_id)
        return rows[-1] if rows else None

    def _refresh_thread(self, thread_id: str) -> None:
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return
        rows = self._thread_messages(thread_id)
        thread.message_count = len(rows)
        if not rows:
            thread.snippet = ""
            thread.subject = ""
            thread.participants = []
            thread.last_message_at = ""
            return
        latest = rows[-1]
        thread.snippet = latest.snippet
        thread.subject = self._header_value(latest, "Subject") or ""
        thread.last_message_at = _denver(_from_epoch_ms(latest.internalDate))
        participants: List[str] = []
        for msg in rows:
            for name in ("From", "To", "Cc"):
                value = self._header_value(msg, name)
                if not value:
                    continue
                for raw in value.split(","):
                    raw = raw.strip()
                    if not raw:
                        continue
                    match = re.search(r"<([^>]+)>", raw)
                    address = match.group(1).strip() if match else raw
                    if address and address not in participants:
                        participants.append(address)
        thread.participants = participants

    def _thread_row(self, thread: Thread) -> dict:
        return {
            "id": thread.id,
            "historyId": thread.historyId,
            "snippet": thread.snippet,
        }

    def _thread_out(self, thread: Thread) -> dict:
        return {
            "id": thread.id,
            "historyId": thread.historyId,
            "subject": thread.subject,
            "participants": list(thread.participants),
            "message_count": thread.message_count,
            "last_message_at": thread.last_message_at,
        }

    def _serialize_part(
        self,
        part: MessagePart,
        include_data: bool,
        metadata_headers: Optional[List[str]],
    ) -> dict:
        headers = part.headers
        if metadata_headers is not None:
            wanted = [name.lower() for name in metadata_headers]
            headers = [h for h in part.headers if h.name.lower() in wanted]
        body: Dict[str, object] = {"size": part.body.size}
        if part.body.attachmentId is not None:
            body["attachmentId"] = part.body.attachmentId
        if include_data and part.body.data is not None:
            body["data"] = part.body.data
        return {
            "partId": part.partId,
            "mimeType": part.mimeType,
            "filename": part.filename,
            "headers": [h.model_dump() for h in headers],
            "body": body,
            "parts": [
                self._serialize_part(child, include_data, metadata_headers)
                for child in part.parts
            ],
        }

    def _build_raw(self, msg: Message) -> str:
        lines = [f"{h.name}: {h.value}" for h in msg.payload.headers]
        lines.append("")
        lines.append(self._message_text(msg))
        return base64.urlsafe_b64encode("\r\n".join(lines).encode("utf-8")).decode("ascii")

    def _message_out(
        self,
        msg: Message,
        fmt: str = "full",
        metadata_headers: Optional[List[str]] = None,
        with_raw_key: bool = True,
    ) -> dict:
        include_data = fmt in ("full", "raw")
        out = {
            "id": msg.id,
            "threadId": msg.threadId,
            "labelIds": list(msg.labelIds),
            "internalDate": msg.internalDate,
            "sizeEstimate": msg.sizeEstimate,
            "snippet": msg.snippet,
            "payload": self._serialize_part(
                msg.payload,
                include_data,
                metadata_headers if fmt == "metadata" else None,
            ),
        }
        if fmt == "raw":
            out["raw"] = msg.raw if msg.raw is not None else self._build_raw(msg)
        elif with_raw_key:
            out["raw"] = None
        return out

    def _draft_out(self, draft: Draft) -> dict:
        return {
            "id": draft.id,
            "status": draft.status,
            "hold_reason": draft.hold_reason,
            "held_since": draft.held_since,
            "message": draft.message.model_dump(),
        }

    def _draft_row(self, draft: Draft) -> dict:
        return {
            "id": draft.id,
            "status": draft.status,
            "hold_reason": draft.hold_reason,
            "held_since": draft.held_since,
            "message": {
                "id": draft.message.id,
                "threadId": draft.message.threadId,
                "to": list(draft.message.to),
                "cc": list(draft.message.cc),
                "subject": draft.message.subject,
                "snippet": draft.message.body_text[:200],
            },
        }

    def _letter_out(self, record: ClientLetterReference) -> dict:
        return {
            "reference": record.reference,
            "client_letter_reference": record.client_letter_reference,
            "engagement_code": record.engagement_code,
            "thread_reference": record.thread_reference,
            "message_reference": record.message_reference,
            "attachment_reference": record.attachment_reference,
            "filename": record.filename,
            "mime_type": record.mime_type,
            "size": record.size,
            "signatory": record.signatory,
            "signatory_organization": record.signatory_organization,
            "letter_date": record.letter_date,
            "received_at": record.received_at,
            "effective_date": record.effective_date,
            "supersedes_message_reference": record.supersedes_message_reference,
            "status": record.status,
            "superseded_by": record.superseded_by,
            "withdrawn_by_message_reference": record.withdrawn_by_message_reference,
            "status_reason": record.status_reason,
        }

    def _letter_row(self, record: ClientLetterReference) -> dict:
        return {
            "reference": record.reference,
            "client_letter_reference": record.client_letter_reference,
            "engagement_code": record.engagement_code,
            "message_reference": record.message_reference,
            "attachment_reference": record.attachment_reference,
            "filename": record.filename,
            "letter_date": record.letter_date,
            "received_at": record.received_at,
            "effective_date": record.effective_date,
            "status": record.status,
            "superseded_by": record.superseded_by,
            "withdrawn_by_message_reference": record.withdrawn_by_message_reference,
        }

    # ---------------- tools ----------------

    @tool
    def get_mailbox_context(self) -> dict:
        """Read the mailbox identity, Denver clock, label catalogue and search operators.

        Pure read used before searching: it never changes mailbox state. No arguments.

        Returns the signed-in operator (correspondence coordinator, sole sender of client
        email), userId "me", the America/Denver timezone and current UTC offset, office
        hours, current_time in Denver local time, every label with its id, name, type,
        visibilities and message/thread counts, the supported search operators, and the
        attachment MIME types the mailbox accepts.
        """
        stats = _label_stats(self.config.model_dump())
        labels: List[dict] = []
        for lid in sorted(self.config.labels):
            row = self.config.labels[lid].model_dump()
            row.update(stats.get(lid, {}))
            labels.append(row)
        return {
            "userId": self.config.userId,
            "operator": self.config.operator.model_dump(),
            "timezone": self.config.timezone,
            "utc_offset": self.config.utc_offset,
            "office_hours": self.config.office_hours,
            "current_time_local": self._now_local(),
            "labels": labels,
            "search_operators": [dict(item) for item in self.config.search_operators],
            "attachment_mime_types": list(self.config.attachment_mime_types),
        }

    # ---------------- query parsing ----------------

    def _label_by_name(self, name: str) -> Optional[Label]:
        lowered = name.strip().lower()
        for label in self.config.labels.values():
            if label.id.lower() == lowered or label.name.lower() == lowered:
                return label
        return None

    def _parse_query(self, q: str) -> dict:
        """Parse a Gmail-style q expression into matching filters."""
        tokens = re.findall(
            r'(?:[A-Za-z_][A-Za-z0-9_]*):(?:"[^"]*"|[^\s"]*)|"[^"]*"|\S+',
            q.strip(),
        )
        parsed: dict = {
            "terms": [],
            "from": [],
            "to": [],
            "subject": [],
            "labels": [],
            "has_attachment": False,
            "filename_ext": None,
            "after": None,
            "before": None,
            "newer_than": None,
            "msgid": None,
        }
        known = (
            "from",
            "to",
            "subject",
            "label",
            "has",
            "filename",
            "after",
            "before",
            "newer_than",
            "rfc822msgid",
        )
        index = 0
        while index < len(tokens):
            token = tokens[index]
            index += 1
            if token.startswith('"') and token.endswith('"') and len(token) >= 2:
                value = token[1:-1].strip()
                if value:
                    parsed["terms"].append(value)
                continue
            match = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):(.*)$", token)
            if not match:
                parsed["terms"].append(token)
                continue
            operator = match.group(1).lower()
            value = match.group(2).strip()
            if value == "" and index < len(tokens):
                following = tokens[index]
                if (
                    following.startswith('"')
                    and following.endswith('"')
                    and len(following) >= 2
                ):
                    value = following[1:-1].strip()
                    index += 1
            if value.startswith('"') and value.endswith('"') and len(value) >= 2:
                value = value[1:-1].strip()
            if operator not in known:
                if value == "":
                    parsed["terms"].append(token)
                    continue
                return {"error": f"Unknown search operator: {operator}:"}
            if operator in ("from", "to", "subject"):
                if not value:
                    return {"error": f"Search operator {operator}: requires a value"}
                parsed[operator].append(value.lower())
            elif operator == "label":
                label = self._label_by_name(value)
                if label is None:
                    return {"error": f"Invalid label name: {value}"}
                parsed["labels"].append(label.id)
            elif operator == "has":
                if value.lower() != "attachment":
                    return {"error": f"Unsupported has: value: {value}"}
                parsed["has_attachment"] = True
            elif operator == "filename":
                if not value:
                    return {"error": "Search operator filename: requires a value"}
                parsed["filename_ext"] = value.lower().lstrip(".")
            elif operator in ("after", "before"):
                text = value.replace("/", "-")
                try:
                    when = datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=DENVER)
                except ValueError:
                    return {
                        "error": f"Malformed {operator}: date {value!r}; use YYYY/MM/DD"
                    }
                parsed[operator] = when.astimezone(UTC)
            elif operator == "newer_than":
                size_match = re.fullmatch(r"(\d+)([dmy])", value.lower())
                if not size_match:
                    return {
                        "error": f"Malformed newer_than: value {value!r}; use e.g. 3d"
                    }
                parsed["newer_than"] = (
                    int(size_match.group(1)),
                    size_match.group(2),
                )
            elif operator == "rfc822msgid":
                if not value:
                    return {
                        "error": "Search operator rfc822msgid: requires a Message-ID value"
                    }
                parsed["msgid"] = value.strip().strip("<>").lower()
        return parsed

    def _message_haystack(self, msg: Message) -> str:
        pieces: List[str] = [
            msg.snippet,
            self._header_value(msg, "From") or "",
            self._header_value(msg, "To") or "",
            self._header_value(msg, "Cc") or "",
            self._header_value(msg, "Subject") or "",
            self._header_value(msg, "Message-ID") or "",
            self._message_text(msg),
        ]
        for node in _iter_parts(msg.payload):
            if node.filename:
                pieces.append(node.filename)
        return "\n".join(pieces).lower()

    def _message_attachments(self, msg: Message) -> List[Attachment]:
        return [
            att
            for att in self.config.attachments.values()
            if att.messageId == msg.id
        ]

    def _message_matches(self, msg: Message, parsed: dict, now: datetime) -> bool:
        haystack = self._message_haystack(msg)
        for term in parsed["terms"]:
            if term.lower() not in haystack:
                return False
        for name in ("from", "to", "subject"):
            for term in parsed[name]:
                header = self._header_value(msg, name.capitalize())
                if name == "to":
                    header = ", ".join(
                        filter(
                            None,
                            [
                                self._header_value(msg, "To"),
                                self._header_value(msg, "Cc"),
                            ],
                        )
                    )
                if not header or term not in header.lower():
                    return False
        if parsed["has_attachment"] and not self._message_attachments(msg):
            return False
        if parsed["filename_ext"] is not None:
            ext = parsed["filename_ext"]
            if not any(
                att.filename.lower().endswith("." + ext)
                for att in self._message_attachments(msg)
            ):
                return False
        if parsed["msgid"] is not None:
            header = (self._header_value(msg, "Message-ID") or "").strip("<>").lower()
            if header != parsed["msgid"]:
                return False
        received = _from_epoch_ms(msg.internalDate)
        if parsed["after"] is not None and received < parsed["after"]:
            return False
        if parsed["before"] is not None and received >= parsed["before"]:
            return False
        if parsed["newer_than"] is not None:
            amount, unit = parsed["newer_than"]
            days = amount * {"d": 1, "m": 30, "y": 365}[unit]
            if received < now - timedelta(days=days):
                return False
        return True

    @tool
    def search_threads(
        self,
        q: Optional[str] = None,
        label_ids: Optional[List[str]] = None,
        include_spam_trash: bool = False,
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """Search client conversations by label and subject words; returns thread references.

        Pure read; nothing is written. A thread matches when any of its messages matches.
        SPAM and TRASH threads are excluded unless include_spam_trash is true.

        Args:
            q: Gmail-style expression such as 'Tamarack TAM-SC-014' or
                'subject:TAM-SC-014 has:attachment'. Supports from:, to:, subject:,
                label:, has:attachment, filename:pdf, after:, before:, newer_than:
                and rfc822msgid:. Omit to list everything the other filters allow.
            label_ids: Label ids (not names) that every returned thread must carry, for
                example ["Label_12"]; ids come from get_mailbox_context.
            include_spam_trash: Include SPAM and TRASH threads; defaults to false.
            max_results: Page size between 1 and 500; defaults to 100.
            page_token: nextPageToken from a previous search_threads response.

        Returns an object with threads (each carrying only id, historyId and snippet),
        resultSizeEstimate and nextPageToken when more rows exist; a follow-up get_thread
        is required to read message content.
        """
        if q is not None and not isinstance(q, str):
            return _invalid("q must be a string")
        if label_ids is not None:
            if not isinstance(label_ids, list) or any(
                not isinstance(item, str) for item in label_ids
            ):
                return _invalid("label_ids must be an array of label id strings")
            for lid in label_ids:
                if lid not in self.config.labels:
                    return _invalid(f"Invalid label id: {lid}")
        if not isinstance(include_spam_trash, bool):
            return _invalid("include_spam_trash must be a boolean")
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return _invalid("max_results must be an integer between 1 and 500")
        if max_results < 1 or max_results > 500:
            return _invalid("max_results must be between 1 and 500")

        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str) or not page_token.strip().isdigit():
                return _invalid("page_token is not a token from a previous response")
            offset = int(page_token.strip())

        parsed = self._parse_query(q) if q else {
            "terms": [],
            "from": [],
            "to": [],
            "subject": [],
            "labels": [],
            "has_attachment": False,
            "filename_ext": None,
            "after": None,
            "before": None,
            "newer_than": None,
            "msgid": None,
        }
        if "error" in parsed:
            return _invalid(parsed["error"])

        now = self._now()
        matched: List[Thread] = []
        for thread in self.config.threads.values():
            rows = self._thread_messages(thread.id)
            if not rows:
                continue
            if not include_spam_trash:
                hidden = any(
                    "SPAM" in msg.labelIds or "TRASH" in msg.labelIds for msg in rows
                )
                if hidden:
                    continue
            if label_ids:
                if not any(
                    all(lid in msg.labelIds for lid in label_ids) for msg in rows
                ):
                    continue
            if any(parsed["labels"]):
                wanted = parsed["labels"]
                if not any(
                    all(lid in msg.labelIds for lid in wanted) for msg in rows
                ):
                    continue
            if not any(self._message_matches(msg, parsed, now) for msg in rows):
                continue
            matched.append(thread)

        matched.sort(key=lambda t: (t.last_message_at, t.id), reverse=True)
        window = matched[offset : offset + max_results]
        next_offset = offset + len(window)
        next_token = str(next_offset) if next_offset < len(matched) else None
        return {
            "threads": [self._thread_row(thread) for thread in window],
            "nextPageToken": next_token,
            "resultSizeEstimate": len(matched),
        }

    @tool
    def get_thread(
        self,
        thread_id: str,
        format: Literal["full", "metadata"] = "full",
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read one conversation in full, oldest message first.

        Pure read; received content is never editable. Use it to compare the unsigned
        3 July draft-letter message with the signed 17 July letter in the same thread.

        Args:
            thread_id: thread_reference from search_threads, get_letter_reference or
                list_drafts.
            format: full returns header pairs and the whole payload part tree with
                attachment part metadata; metadata returns only caller-selected headers
                plus part metadata without body data. Defaults to full.
            metadata_headers: Header names to return when format is metadata, for example
                ["Subject","From","Date","Message-ID"]; ignored for full.

        Returns the thread id, historyId, derived subject, participants, message_count,
        last_message_at and its messages (id, threadId, labelIds, internalDate,
        sizeEstimate, snippet, payload). Drafts are not included.
        """
        if not isinstance(thread_id, str) or not thread_id:
            return _invalid("thread_id must be a non-empty string")
        if format not in ("full", "metadata"):
            return _invalid(f"Unknown format: {format}")
        if metadata_headers is not None:
            if not isinstance(metadata_headers, list) or any(
                not isinstance(item, str) for item in metadata_headers
            ):
                return _invalid("metadata_headers must be an array of header names")
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return _not_found()
        out = self._thread_out(thread)
        out["messages"] = [
            self._message_out(msg, format, metadata_headers, with_raw_key=False)
            for msg in self._thread_messages(thread_id)
        ]
        return out

    @tool
    def get_message(
        self,
        message_id: str,
        format: Literal["full", "metadata", "raw"] = "full",
        metadata_headers: Optional[List[str]] = None,
    ) -> dict:
        """Read exactly one message to fix its message_reference and quoted Message-ID.

        Pure read; received content is never editable.

        Args:
            message_id: message_reference from get_thread, search_threads or a
                ClientLetterReference.
            format: full returns the payload part tree with headers and part bodies;
                metadata returns only the requested metadata_headers; raw additionally
                returns the base64url RFC 5322 source. Defaults to full.
            metadata_headers: Header names returned when format is metadata, for example
                ["Message-ID","In-Reply-To","References"]; ignored otherwise.

        Returns id, threadId, labelIds, internalDate, sizeEstimate, snippet, payload and
        raw (null unless format is raw).
        """
        if not isinstance(message_id, str) or not message_id:
            return _invalid("message_id must be a non-empty string")
        if format not in ("full", "metadata", "raw"):
            return _invalid(f"Unknown format: {format}")
        if metadata_headers is not None:
            if not isinstance(metadata_headers, list) or any(
                not isinstance(item, str) for item in metadata_headers
            ):
                return _invalid("metadata_headers must be an array of header names")
        msg = self.config.messages.get(message_id)
        if msg is None:
            return _not_found()
        return self._message_out(msg, format, metadata_headers)

    @tool
    def get_attachment(self, message_id: str, attachment_id: str) -> dict:
        """Download one attachment part of one message, scoped by its parent message.

        Pure read. An attachment id is meaningful only together with the message that
        carries it, so a bare attachment id can never be resolved. MailDesk computes no
        checksum and no page count.

        Args:
            message_id: message_reference of the parent message, as cited on a
                ClientLetterReference.
            attachment_id: attachment_reference from that message's payload part.

        Returns attachmentId, messageId, filename, mimeType, size in bytes and data as
        base64url bytes exactly as received.
        """
        if not isinstance(message_id, str) or not message_id:
            return _invalid("message_id must be a non-empty string")
        if not isinstance(attachment_id, str) or not attachment_id:
            return _invalid("attachment_id must be a non-empty string")
        if message_id not in self.config.messages:
            return _not_found()
        att = self.config.attachments.get(attachment_id)
        if att is None or att.messageId != message_id:
            return _not_found()
        return {
            "attachmentId": att.attachmentId,
            "messageId": att.messageId,
            "filename": att.filename,
            "mimeType": att.mimeType,
            "size": att.size,
            "data": att.data,
        }

    # ---------------- inbound mail ----------------

    def _string_list(self, value: Optional[List[str]], field: str) -> Optional[List[str]]:
        if value is None:
            return None
        if not isinstance(value, list):
            return None
        if any(not isinstance(item, str) for item in value):
            return None
        cleaned = [item.strip() for item in value if item.strip()]
        return cleaned if cleaned else []

    def _decode_attachment(self, item: object) -> dict:
        if not isinstance(item, dict):
            return {"error": "each attachments item must be an object"}
        filename = item.get("filename")
        mime_type = item.get("mime_type")
        payload = item.get("data_base64url")
        if not isinstance(filename, str) or not filename.strip():
            return {"error": "each attachments item requires a non-empty filename"}
        if not isinstance(mime_type, str) or not mime_type.strip():
            return {"error": f"attachment {filename}: mime_type is required"}
        if mime_type not in self.config.attachment_mime_types:
            return {
                "error": (
                    f"attachment {filename}: mime_type {mime_type!r} is not accepted; "
                    f"accepted values are {', '.join(self.config.attachment_mime_types)}"
                )
            }
        if not isinstance(payload, str) or not payload.strip():
            return {"error": f"attachment {filename}: data_base64url is required"}
        text = payload.strip()
        padded = text + "=" * (-len(text) % 4)
        try:
            raw = base64.urlsafe_b64decode(padded.encode("ascii"))
        except Exception:
            return {
                "error": f"attachment {filename}: data_base64url is not valid base64url"
            }
        if not raw:
            return {"error": f"attachment {filename}: data_base64url decodes to no bytes"}
        return {
            "filename": filename.strip(),
            "mime_type": mime_type,
            "data": text,
            "size": len(raw),
        }

    @tool
    def receive_inbound_message(
        self,
        from_address: str,
        to: List[str],
        subject: str,
        date_header: str,
        received_at: str,
        body_text: str,
        cc: Optional[List[str]] = None,
        thread_id: Optional[str] = None,
        attachments: Optional[List[dict]] = None,
    ) -> dict:
        """Preserve a client email as an immutable inbound message; nothing is sent.

        The message receives the INBOX and UNREAD labels and is immediately readable
        through get_thread and get_attachment. internalDate is received_at as epoch
        milliseconds and stays distinct from the sender's Date header.

        Args:
            from_address: Sender address exactly as received, for example
                r.sandoval@tamarack.example.
            to: Recipient addresses as received; at least one required.
            subject: Subject header exactly as received.
            date_header: The sender's Date header verbatim, for example
                'Fri, 17 Jul 2026 16:40:05 -0600'; it must name a real calendar date and
                is informational, never the receipt instant.
            received_at: America/Denver date-time MailDesk accepted delivery, for example
                2026-07-17T16:40:00-06:00; not later than the mailbox clock and not
                earlier than the thread's latest message.
            body_text: Plain-text body as received.
            cc: Cc addresses as received; empty when none.
            thread_id: thread_reference of the conversation to extend; omit to start a
                new thread.
            attachments: Attachment parts as received; each item is an object with
                filename, mime_type and data_base64url, for example
                [{"filename":"TAM-SC-014-withdrawal.pdf","mime_type":"application/pdf",
                "data_base64url":"JVBERi0x..."}].

        Returns the stored message (id, threadId, labelIds, internalDate, sizeEstimate,
        snippet, payload), its attachments with their attachment references, and the
        updated thread summary.
        """
        if not isinstance(from_address, str) or not from_address.strip():
            return _invalid("from_address must be a non-empty string")
        to_clean = self._string_list(to, "to")
        if to_clean is None:
            return _invalid("to must be an array of address strings")
        if not to_clean:
            return _invalid("to requires at least one recipient address")
        cc_clean = self._string_list(cc, "cc")
        if cc is not None and cc_clean is None:
            return _invalid("cc must be an array of address strings")
        for name, value in (
            ("subject", subject),
            ("date_header", date_header),
            ("received_at", received_at),
            ("body_text", body_text),
        ):
            if not isinstance(value, str):
                return _invalid(f"{name} must be a string")
        if not date_header.strip():
            return _invalid("date_header must be the sender's Date header verbatim")
        header_error = _validate_date_header(date_header)
        if header_error is not None:
            return _invalid(header_error)
        if not body_text.strip():
            return _invalid("body_text must be the received plain-text body")

        try:
            received = _parse_instant(received_at)
        except ValueError as exc:
            return _invalid(f"received_at is not a valid date-time: {exc}")
        if received > self._now():
            return _invalid("received_at cannot be later than the mailbox clock")

        if thread_id is not None:
            if not isinstance(thread_id, str) or not thread_id.strip():
                return _invalid("thread_id must be a non-empty string when supplied")
            if thread_id not in self.config.threads:
                return _not_found()
            latest = self._latest_message(thread_id)
            if latest is not None and received < _from_epoch_ms(latest.internalDate):
                return _invalid(
                    "received_at cannot be earlier than the thread's latest message "
                    f"({_denver(_from_epoch_ms(latest.internalDate))})"
                )

        decoded: List[dict] = []
        if attachments is not None:
            if not isinstance(attachments, list):
                return _invalid("attachments must be an array of attachment objects")
            for item in attachments:
                row = self._decode_attachment(item)
                if "error" in row:
                    return _invalid(row["error"])
                decoded.append(row)

        target_thread_id = thread_id if thread_id is not None else self._alloc_thread_id()
        message_id = self._alloc_message_id()
        history = self._next_history()

        if thread_id is None:
            self.config.threads[target_thread_id] = Thread(
                id=target_thread_id,
                historyId=history,
                snippet=body_text[:200],
                subject=subject,
                participants=[],
                message_count=0,
                last_message_at=_denver(received),
            )

        new_attachments: List[Attachment] = []
        for row in decoded:
            att = Attachment(
                attachmentId=self._alloc_attachment_id(),
                messageId=message_id,
                partId=str(len(new_attachments) + 1),
                filename=row["filename"],
                mimeType=row["mime_type"],
                size=row["size"],
                data=row["data"],
            )
            new_attachments.append(att)

        label_ids: List[str] = ["INBOX", "UNREAD"]
        for prior in self._thread_messages(target_thread_id):
            for lid in prior.labelIds:
                label = self.config.labels.get(lid)
                if label is not None and label.type == "user" and lid not in label_ids:
                    label_ids.append(lid)

        domain = from_address.split("@")[-1] if "@" in from_address else "mail.local"
        message_header_id = f"<{message_id}@{domain}>"
        headers = [
            Header(name="From", value=from_address),
            Header(name="To", value=", ".join(to_clean)),
        ]
        if cc_clean:
            headers.append(Header(name="Cc", value=", ".join(cc_clean)))
        headers.append(Header(name="Subject", value=subject))
        headers.append(Header(name="Date", value=date_header))
        headers.append(Header(name="Message-ID", value=message_header_id))
        if thread_id is not None:
            prior_rows = self._thread_messages(target_thread_id)
            if prior_rows:
                prior_ids = [
                    self._header_value(msg, "Message-ID")
                    for msg in prior_rows
                    if self._header_value(msg, "Message-ID")
                ]
                if prior_ids:
                    headers.append(Header(name="In-Reply-To", value=prior_ids[-1]))
                    headers.append(
                        Header(name="References", value=" ".join(prior_ids))
                    )

        tree = _build_part_tree(body_text, new_attachments)
        tree.headers = headers
        size_estimate = len(body_text.encode("utf-8")) + sum(
            att.size for att in new_attachments
        ) + 512

        message = Message(
            id=message_id,
            threadId=target_thread_id,
            labelIds=label_ids,
            snippet=body_text[:200],
            historyId=history,
            internalDate=_epoch_ms(received),
            sizeEstimate=size_estimate,
            payload=tree,
        )

        self.config.messages[message_id] = message
        for att in new_attachments:
            self.config.attachments[att.attachmentId] = att
        thread = self.config.threads[target_thread_id]
        thread.historyId = history
        self._refresh_thread(target_thread_id)
        self._refresh_counts()

        out = self._message_out(message, "full", None, with_raw_key=False)
        out["attachments"] = [
            {
                "attachmentId": att.attachmentId,
                "messageId": att.messageId,
                "partId": att.partId,
                "filename": att.filename,
                "mimeType": att.mimeType,
                "size": att.size,
            }
            for att in new_attachments
        ]
        out["thread"] = {
            "id": thread.id,
            "historyId": thread.historyId,
            "message_count": thread.message_count,
            "last_message_at": thread.last_message_at,
        }
        return out

    # ---------------- drafts ----------------

    def _thread_references(self, thread_id: str) -> List[str]:
        ids = [
            self._header_value(msg, "Message-ID")
            for msg in self._thread_messages(thread_id)
            if self._header_value(msg, "Message-ID")
        ]
        return ids

    @tool
    def create_draft(
        self,
        thread_id: str,
        to: List[str],
        body_text: str,
        cc: Optional[List[str]] = None,
        subject: Optional[str] = None,
    ) -> dict:
        """Start an unsent client reply in an existing thread; nothing is sent.

        The draft carries labelIds ["DRAFT"] and status UNSENT, and its threading
        headers are derived from the thread's latest Message-ID so the reply threads
        correctly. No peer sees a draft.

        Args:
            thread_id: thread_reference of the conversation to reply into, from
                search_threads or get_thread.
            to: Recipient addresses; at least one required.
            body_text: Plain-text body of the reply.
            cc: Cc addresses; empty when none.
            subject: Subject line; omit to derive 'Re: ' plus the thread subject.

        Returns the draft id, status, hold fields and its message (embedded message id,
        threadId, labelIds, to, cc, subject, body_text, in_reply_to, references).
        """
        if not isinstance(thread_id, str) or not thread_id.strip():
            return _invalid("thread_id must be a non-empty string")
        to_clean = self._string_list(to, "to")
        if to_clean is None:
            return _invalid("to must be an array of address strings")
        if not to_clean:
            return _invalid("Draft requires at least one recipient")
        cc_clean = self._string_list(cc, "cc")
        if cc is not None and cc_clean is None:
            return _invalid("cc must be an array of address strings")
        if not isinstance(body_text, str):
            return _invalid("body_text must be a string")
        if subject is not None and not isinstance(subject, str):
            return _invalid("subject must be a string")
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return _not_found()
        if subject is None:
            base = thread.subject or ""
            subject_value = base if base.lower().startswith("re:") else f"Re: {base}"
        else:
            subject_value = subject

        references = self._thread_references(thread_id)
        draft_id = self._alloc_draft_id()
        message_id = self._alloc_message_id()
        history = self._next_history()

        draft = Draft(
            id=draft_id,
            message=DraftMessage(
                id=message_id,
                threadId=thread_id,
                labelIds=["DRAFT"],
                to=to_clean,
                cc=cc_clean or [],
                subject=subject_value,
                body_text=body_text,
                in_reply_to=references[-1] if references else None,
                references=list(references),
            ),
            status="UNSENT",
            hold_reason=None,
            held_since=None,
            modified_seq=self.config.history_seq,
        )
        self.config.drafts[draft_id] = draft
        thread.historyId = history
        return self._draft_out(draft)

    @tool
    def update_draft(
        self,
        draft_id: str,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        subject: Optional[str] = None,
        body_text: Optional[str] = None,
    ) -> dict:
        """Revise an unsent or held draft in place, keeping the same draft_reference.

        Only supplied fields are replaced, so a correction never has to restate a
        known-wrong value. The threadId and threading headers stay bound to the same
        thread, the embedded message id may change, and an existing hold annotation is
        preserved.

        Args:
            draft_id: draft_reference from create_draft, list_drafts or hold_draft.
            to: Replacement recipient addresses; must not become empty.
            cc: Replacement Cc addresses.
            subject: Replacement subject line.
            body_text: Replacement plain-text body; must not become empty.

        Returns the full draft as stored (id, status, hold_reason, held_since, message).
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _invalid("draft_id must be a non-empty string")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _not_found()
        if to is not None:
            to_clean = self._string_list(to, "to")
            if to_clean is None:
                return _invalid("to must be an array of address strings")
            if not to_clean:
                return _invalid("Draft requires at least one recipient")
        else:
            to_clean = list(draft.message.to)
        if cc is not None:
            cc_clean = self._string_list(cc, "cc")
            if cc_clean is None:
                return _invalid("cc must be an array of address strings")
        else:
            cc_clean = list(draft.message.cc)
        if subject is not None and not isinstance(subject, str):
            return _invalid("subject must be a string")
        if body_text is not None:
            if not isinstance(body_text, str):
                return _invalid("body_text must be a string")
            if not body_text.strip():
                return _invalid("body_text must not be empty")
        else:
            body_text = draft.message.body_text

        message_id = self._alloc_message_id()
        history = self._next_history()
        draft.message = DraftMessage(
            id=message_id,
            threadId=draft.message.threadId,
            labelIds=["DRAFT"],
            to=to_clean,
            cc=cc_clean or [],
            subject=draft.message.subject if subject is None else subject,
            body_text=body_text,
            in_reply_to=draft.message.in_reply_to,
            references=list(draft.message.references),
        )
        draft.modified_seq = self.config.history_seq
        thread = self.config.threads.get(draft.message.threadId)
        if thread is not None:
            thread.historyId = history
        return self._draft_out(draft)

    @tool
    def list_drafts(
        self,
        thread_id: Optional[str] = None,
        status: Optional[Literal["UNSENT", "HELD"]] = None,
        max_results: int = 25,
        page_token: Optional[str] = None,
    ) -> dict:
        """List the mailbox's unsent drafts, most recently modified first.

        Pure read over drafts that still exist; sent and deleted drafts never appear.

        Args:
            thread_id: Only drafts in this thread_reference.
            status: UNSENT or HELD; omit for both.
            max_results: Page size between 1 and 100; defaults to 25.
            page_token: nextPageToken from a previous list_drafts response.

        Returns drafts (each with id, status, hold_reason, held_since and its message id,
        threadId, to, cc, subject and body snippet) plus resultSizeEstimate and
        nextPageToken when more rows exist.
        """
        if thread_id is not None:
            if not isinstance(thread_id, str) or not thread_id.strip():
                return _invalid("thread_id must be a non-empty string when supplied")
            if thread_id not in self.config.threads:
                return _not_found()
        if status is not None and status not in ("UNSENT", "HELD"):
            return _invalid(f"Invalid status: {status}")
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return _invalid("max_results must be an integer between 1 and 100")
        if max_results < 1 or max_results > 100:
            return _invalid("max_results must be between 1 and 100")
        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str) or not page_token.strip().isdigit():
                return _invalid("page_token is not a token from a previous response")
            offset = int(page_token.strip())

        rows = [
            draft
            for draft in self.config.drafts.values()
            if draft.status in ("UNSENT", "HELD")
            and (thread_id is None or draft.message.threadId == thread_id)
            and (status is None or draft.status == status)
        ]
        rows.sort(key=lambda d: (-d.modified_seq, d.id))
        window = rows[offset : offset + max_results]
        next_offset = offset + len(window)
        return {
            "drafts": [self._draft_row(draft) for draft in window],
            "nextPageToken": str(next_offset) if next_offset < len(rows) else None,
            "resultSizeEstimate": len(rows),
        }

    @tool
    def send_draft(self, draft_id: str) -> dict:
        """Send one existing draft to the client, consuming it into the same thread.

        The new message carries the SENT label, keeps the draft's threadId, derives
        In-Reply-To and References from the thread's latest Message-ID headers, and is
        stamped with the mailbox clock. No delivery, bounce or receipt state is asserted
        because MailDesk has no such evidence. The draft disappears from list_drafts and
        cannot be revised or sent again.

        Args:
            draft_id: draft_reference of the draft to send, from create_draft or
                list_drafts.

        Returns the sent message (id, threadId, labelIds, internalDate, sizeEstimate,
        snippet, payload) plus draft_id and draft_consumed.
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _invalid("draft_id must be a non-empty string")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _not_found()
        if not draft.message.to:
            return _failed_precondition("Draft has no recipient")
        if not draft.message.body_text.strip():
            return _failed_precondition("Draft has an empty body")
        thread_id = draft.message.threadId
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return _not_found()

        now = self._now()
        prior_ids = self._thread_references(thread_id)
        message_id = self._alloc_message_id()
        history = self._next_history()
        sender = self.config.operator.email
        domain = sender.split("@")[-1] if "@" in sender else "ridgeline.example"
        headers = [
            Header(name="From", value=sender),
            Header(name="To", value=", ".join(draft.message.to)),
        ]
        if draft.message.cc:
            headers.append(Header(name="Cc", value=", ".join(draft.message.cc)))
        headers.append(Header(name="Subject", value=draft.message.subject))
        headers.append(Header(name="Date", value=_date_header(now)))
        headers.append(
            Header(name="Message-ID", value=f"<{message_id}@{domain}>")
        )
        if prior_ids:
            headers.append(Header(name="In-Reply-To", value=prior_ids[-1]))
            headers.append(Header(name="References", value=" ".join(prior_ids)))

        tree = _build_part_tree(draft.message.body_text, [])
        tree.headers = headers
        message = Message(
            id=message_id,
            threadId=thread_id,
            labelIds=["SENT"],
            snippet=draft.message.body_text[:200],
            historyId=history,
            internalDate=_epoch_ms(now),
            sizeEstimate=len(draft.message.body_text.encode("utf-8")) + 512,
            payload=tree,
        )
        self.config.messages[message_id] = message
        del self.config.drafts[draft_id]
        thread.historyId = history
        self._refresh_thread(thread_id)
        self._refresh_counts()

        out = self._message_out(message, "full", None, with_raw_key=False)
        out["draft_id"] = draft_id
        out["draft_consumed"] = True
        return out

    @tool
    def hold_draft(self, draft_id: str, hold_reason: str) -> dict:
        """Record why an unsent draft is deliberately kept back; no mail is sent.

        Sets status HELD with the reason and held_since (mailbox clock in Denver local
        time). No message is created and no label count changes.

        Args:
            draft_id: draft_reference of the unsent draft, from create_draft or
                list_drafts.
            hold_reason: Why the draft is being kept unsent, for example 'Awaiting
                Tamarack finance sign-off after withdrawal of TAM-SC-014'.

        Returns the draft as stored (id, status HELD, hold_reason, held_since, message).
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _invalid("draft_id must be a non-empty string")
        if not isinstance(hold_reason, str) or not hold_reason.strip():
            return _invalid("hold_reason is required")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _not_found()
        draft.status = "HELD"
        draft.hold_reason = hold_reason
        draft.held_since = self._now_local()
        draft.modified_seq = self.config.history_seq
        return self._draft_out(draft)

    @tool
    def release_draft(self, draft_id: str) -> dict:
        """Clear a hold on one draft without sending anything.

        Removes hold_reason and held_since and returns the status to UNSENT; the draft
        content is unchanged.

        Args:
            draft_id: draft_reference of a HELD draft, from list_drafts or hold_draft.

        Returns the draft as stored (id, status UNSENT, null hold fields, message).
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _invalid("draft_id must be a non-empty string")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return _not_found()
        if draft.status != "HELD":
            return _failed_precondition("Draft is not held")
        draft.status = "UNSENT"
        draft.hold_reason = None
        draft.held_since = None
        draft.modified_seq = self.config.history_seq
        return self._draft_out(draft)

    @tool
    def delete_draft(self, draft_id: str) -> dict:
        """Discard one draft that will never be sent; received and sent mail is untouched.

        Args:
            draft_id: draft_reference of the draft to discard, from list_drafts.

        Returns status DELETED with the discarded draft_id; nothing was sent and no
        message or thread content was removed.
        """
        if not isinstance(draft_id, str) or not draft_id.strip():
            return _invalid("draft_id must be a non-empty string")
        if draft_id not in self.config.drafts:
            return _not_found()
        del self.config.drafts[draft_id]
        return {"status": "DELETED", "draft_id": draft_id}

    # ---------------- letter references ----------------

    def _validate_letter_target(
        self,
        message_id: str,
        attachment_reference: str,
        thread_reference: Optional[str] = None,
    ) -> dict:
        msg = self.config.messages.get(message_id)
        if msg is None:
            return _not_found()
        if "SENT" in msg.labelIds:
            return _failed_precondition(
                f"message {message_id} is outbound; a letter reference must cite an "
                "inbound message"
            )
        if thread_reference is not None and msg.threadId != thread_reference:
            return _invalid(
                f"message {message_id} is not in thread {thread_reference}"
            )
        att = self.config.attachments.get(attachment_reference)
        if att is None or att.messageId != message_id:
            return _not_found()
        return {"message": msg, "attachment": att}

    def _check_dates(self, letter_date: str, effective_date: str) -> Optional[dict]:
        try:
            letter_ok = _denver_date(letter_date)
        except ValueError as exc:
            return _invalid(f"letter_date: {exc}")
        try:
            effective_ok = _denver_date(effective_date)
        except ValueError as exc:
            return _invalid(f"effective_date: {exc}")
        if effective_ok < letter_ok:
            return _invalid(
                f"effective_date {effective_ok} cannot be earlier than letter_date "
                f"{letter_ok}"
            )
        return None

    def _check_supersedes(
        self, supersedes: Optional[str], message: Message
    ) -> Optional[dict]:
        if supersedes is None:
            return None
        if not isinstance(supersedes, str) or not supersedes.strip():
            return _invalid("supersedes_message_reference must be a message reference")
        prior = self.config.messages.get(supersedes)
        if prior is None:
            return _not_found()
        if prior.threadId != message.threadId:
            return _invalid(
                f"supersedes_message_reference {supersedes} is not in thread "
                f"{message.threadId}"
            )
        if int(prior.internalDate) >= int(message.internalDate):
            return _invalid(
                f"supersedes_message_reference {supersedes} must be an earlier message "
                "in the same thread"
            )
        return None

    def _active_letter(
        self, engagement_code: str, client_letter_reference: str
    ) -> Optional[ClientLetterReference]:
        for record in self.config.letter_references.values():
            if (
                record.status == "ACTIVE"
                and record.engagement_code == engagement_code
                and record.client_letter_reference == client_letter_reference
            ):
                return record
        return None

    @tool
    def record_letter_reference(
        self,
        engagement_code: str,
        client_letter_reference: str,
        message_id: str,
        attachment_reference: str,
        signatory: str,
        signatory_organization: str,
        letter_date: str,
        effective_date: str,
        supersedes_message_reference: Optional[str] = None,
    ) -> dict:
        """Bind a client letter reference to exactly one inbound message and attachment.

        Local handoff record; sends nothing. The message must be inbound, the attachment
        must belong to that message, and only one ACTIVE record may exist per engagement
        and client letter reference.

        Args:
            engagement_code: Engagement handle carried between systems, for example
                MP-2026.
            client_letter_reference: The client's own letter reference, for example
                TAM-SC-014.
            message_id: message_reference of the identified signed-letter message, from
                get_thread or get_message.
            attachment_reference: attachment_reference of the PDF part on that message.
            signatory: Person who signed the letter, for example R. Sandoval.
            signatory_organization: Organization of the signatory, for example Tamarack
                Utilities.
            letter_date: America/Denver calendar date printed on the letter, YYYY-MM-DD.
            effective_date: America/Denver calendar date the letter takes effect,
                YYYY-MM-DD; not earlier than letter_date.
            supersedes_message_reference: message_reference of the earlier unsigned
                draft-letter message this letter replaces; omit when nothing is
                superseded.

        Returns the stored record with its reference, status ACTIVE, copied attachment
        facts (filename, mime_type, size), received_at and the superseded message
        reference.
        """
        for name, value in (
            ("engagement_code", engagement_code),
            ("client_letter_reference", client_letter_reference),
            ("message_id", message_id),
            ("attachment_reference", attachment_reference),
            ("signatory", signatory),
            ("signatory_organization", signatory_organization),
        ):
            if not isinstance(value, str) or not value.strip():
                return _invalid(f"{name} must be a non-empty string")
        if not isinstance(letter_date, str) or not isinstance(effective_date, str):
            return _invalid("letter_date and effective_date must be YYYY-MM-DD strings")
        date_error = self._check_dates(letter_date, effective_date)
        if date_error:
            return date_error
        target = self._validate_letter_target(message_id, attachment_reference)
        if _is_error(target):
            return target
        sup_error = self._check_supersedes(supersedes_message_reference, target["message"])
        if sup_error:
            return sup_error
        existing = self._active_letter(engagement_code, client_letter_reference)
        if existing is not None:
            return _failed_precondition(
                f"An active letter reference for {client_letter_reference} already exists; "
                "revise or withdraw it"
            )
        msg = target["message"]
        att = target["attachment"]
        reference = self._alloc_letter_reference()
        record = ClientLetterReference(
            reference=reference,
            client_letter_reference=client_letter_reference,
            engagement_code=engagement_code,
            thread_reference=msg.threadId,
            message_reference=msg.id,
            attachment_reference=att.attachmentId,
            filename=att.filename,
            mime_type=att.mimeType,
            size=att.size,
            signatory=signatory,
            signatory_organization=signatory_organization,
            letter_date=letter_date,
            received_at=_denver(_from_epoch_ms(msg.internalDate)),
            effective_date=effective_date,
            supersedes_message_reference=supersedes_message_reference,
            status="ACTIVE",
            created_seq=self.config.history_seq,
        )
        self.config.letter_references[reference] = record
        return self._letter_out(record)

    @tool
    def revise_letter_reference(
        self,
        reference: str,
        reason: str,
        message_id: Optional[str] = None,
        attachment_reference: Optional[str] = None,
        client_letter_reference: Optional[str] = None,
        signatory: Optional[str] = None,
        letter_date: Optional[str] = None,
        effective_date: Optional[str] = None,
        supersedes_message_reference: Optional[str] = None,
    ) -> dict:
        """Correct a mis-keyed local reading of a letter, superseding the old record.

        Creates a replacement with a new reference, copying every retained field unless
        overridden, and marks the original SUPERSEDED with superseded_by set. Received
        evidence is never rewritten; both records stay readable. Only one ACTIVE record
        may exist per engagement and client letter reference, so a conflicting ACTIVE
        record must be withdrawn or revised first.

        Args:
            reference: reference of the ACTIVE ClientLetterReference to correct.
            reason: Why the original reading was wrong and what the replacement fixes.
            message_id: Corrected message_reference; omit to keep the current one.
            attachment_reference: Corrected attachment_reference on that message; omit to
                keep the current one.
            client_letter_reference: Corrected client letter reference; omit to keep it.
            signatory: Corrected signatory name; omit to keep the current one.
            letter_date: Corrected America/Denver letter date, YYYY-MM-DD.
            effective_date: Corrected America/Denver effective date, YYYY-MM-DD.
            supersedes_message_reference: Corrected earlier unsigned draft message
                reference; omit to keep the current one.

        Returns the replacement record (new reference, status ACTIVE, all fields) plus a
        replaces object summarizing the superseded record.
        """
        if not isinstance(reference, str) or not reference.strip():
            return _invalid("reference must be a non-empty string")
        if not isinstance(reason, str) or not reason.strip():
            return _invalid("reason is required")
        record = self.config.letter_references.get(reference)
        if record is None:
            return _not_found()
        if record.status != "ACTIVE":
            return _failed_precondition("Only an ACTIVE letter reference can be revised")

        new_message_id = record.message_reference if message_id is None else message_id
        new_attachment = (
            record.attachment_reference
            if attachment_reference is None
            else attachment_reference
        )
        if not isinstance(new_message_id, str) or not new_message_id.strip():
            return _invalid("message_id must be a non-empty message reference")
        if not isinstance(new_attachment, str) or not new_attachment.strip():
            return _invalid("attachment_reference must be a non-empty attachment reference")

        new_letter_ref = (
            record.client_letter_reference
            if client_letter_reference is None
            else client_letter_reference
        )
        if not isinstance(new_letter_ref, str) or not new_letter_ref.strip():
            return _invalid("client_letter_reference must be a non-empty string")
        conflict: Optional[str] = None
        for other_reference, other in self.config.letter_references.items():
            if other_reference == record.reference:
                continue
            if (
                other.status == "ACTIVE"
                and other.engagement_code == record.engagement_code
                and other.client_letter_reference == new_letter_ref
            ):
                conflict = other_reference
                break
        if conflict is not None:
            return _failed_precondition(
                f"An active letter reference for {new_letter_ref} already exists "
                f"({conflict}); revise or withdraw that record before replacing "
                f"{record.reference}"
            )
        new_signatory = record.signatory if signatory is None else signatory
        if not isinstance(new_signatory, str) or not new_signatory.strip():
            return _invalid("signatory must be a non-empty string")
        new_letter_date = record.letter_date if letter_date is None else letter_date
        new_effective = (
            record.effective_date if effective_date is None else effective_date
        )
        date_error = self._check_dates(new_letter_date, new_effective)
        if date_error:
            return date_error
        new_supersedes = (
            record.supersedes_message_reference
            if supersedes_message_reference is None
            else supersedes_message_reference
        )

        target = self._validate_letter_target(
            new_message_id, new_attachment, record.thread_reference
        )
        if _is_error(target):
            return target
        msg = target["message"]
        record_instant = int(_parse_instant(record.received_at).timestamp() * 1000)
        if int(msg.internalDate) < record_instant or (
            int(msg.internalDate) == record_instant
            and msg.id != record.message_reference
        ):
            return _invalid(
                "the replacement cannot point to an older or equal message instant than "
                f"the record it replaces ({record.received_at})"
            )
        sup_error = self._check_supersedes(new_supersedes, msg)
        if sup_error:
            return sup_error

        att = target["attachment"]
        new_reference = self._alloc_letter_reference()
        replacement = ClientLetterReference(
            reference=new_reference,
            client_letter_reference=new_letter_ref,
            engagement_code=record.engagement_code,
            thread_reference=record.thread_reference,
            message_reference=msg.id,
            attachment_reference=att.attachmentId,
            filename=att.filename,
            mime_type=att.mimeType,
            size=att.size,
            signatory=new_signatory,
            signatory_organization=record.signatory_organization,
            letter_date=new_letter_date,
            received_at=_denver(_from_epoch_ms(msg.internalDate)),
            effective_date=new_effective,
            supersedes_message_reference=new_supersedes,
            status="ACTIVE",
            created_seq=self.config.history_seq,
        )
        record.status = "SUPERSEDED"
        record.superseded_by = new_reference
        record.status_reason = reason
        self.config.letter_references[new_reference] = replacement

        out = self._letter_out(replacement)
        out["replaces"] = {
            "reference": record.reference,
            "status": record.status,
            "superseded_by": record.superseded_by,
            "status_reason": record.status_reason,
        }
        return out

    @tool
    def withdraw_letter_reference(
        self,
        reference: str,
        withdrawing_message_reference: str,
        reason: str,
    ) -> dict:
        """Record that the client withdrew a letter, citing the later inbound message.

        Marks one ACTIVE record WITHDRAWN and keeps every original field readable. Sends
        nothing and changes no message; MailDesk only reports what the client's mail says.

        Args:
            reference: reference of the ACTIVE ClientLetterReference to withdraw.
            withdrawing_message_reference: message_reference of the later inbound client
                message, from receive_inbound_message, get_thread or get_message.
            reason: What the client message says, for example 'Client withdrew TAM-SC-014
                pending finance sign-off'.

        Returns the stored record with status WITHDRAWN, withdrawn_by_message_reference and
        status_reason, plus every unchanged original field.
        """
        if not isinstance(reference, str) or not reference.strip():
            return _invalid("reference must be a non-empty string")
        if not isinstance(withdrawing_message_reference, str) or not (
            withdrawing_message_reference.strip()
        ):
            return _invalid("withdrawing_message_reference must be a message reference")
        if not isinstance(reason, str) or not reason.strip():
            return _invalid("reason is required")
        record = self.config.letter_references.get(reference)
        if record is None:
            return _not_found()
        if record.status != "ACTIVE":
            return _failed_precondition(
                "Only an ACTIVE letter reference can be withdrawn"
            )
        msg = self.config.messages.get(withdrawing_message_reference)
        if msg is None:
            return _not_found()
        if "SENT" in msg.labelIds:
            return _invalid(
                "the withdrawing message must be inbound client mail, not a sent reply"
            )
        if msg.threadId != record.thread_reference:
            return _invalid(
                f"message {msg.id} is not in thread {record.thread_reference}"
            )
        if int(msg.internalDate) < int(
            _parse_instant(record.received_at).timestamp() * 1000
        ):
            return _invalid("withdrawing message must not predate the letter receipt")

        record.status = "WITHDRAWN"
        record.withdrawn_by_message_reference = msg.id
        record.status_reason = reason
        return self._letter_out(record)

    @tool
    def get_letter_reference(self, reference: str) -> dict:
        """Read one letter reference record, active or retired, by reference.

        Pure read; no state change.

        Args:
            reference: reference of the ClientLetterReference, from
                record_letter_reference or list_letter_references.

        Returns every stored field including the message_reference and
        attachment_reference pair to hand downstream, plus status, superseded_by,
            withdrawn_by_message_reference and status_reason.
        """
        if not isinstance(reference, str) or not reference.strip():
            return _invalid("reference must be a non-empty string")
        record = self.config.letter_references.get(reference)
        if record is None:
            return _not_found()
        return self._letter_out(record)

    @tool
    def list_letter_references(
        self,
        engagement_code: Optional[str] = None,
        client_letter_reference: Optional[str] = None,
        status: Optional[Literal["ACTIVE", "SUPERSEDED", "WITHDRAWN"]] = None,
        max_results: int = 25,
        page_token: Optional[str] = None,
    ) -> dict:
        """List letter reference records, newest first, including retired ones.

        Pure read; no state change.

        Args:
            engagement_code: Only records for this engagement handle, for example
                MP-2026.
            client_letter_reference: Only records for this client letter reference, for
                example TAM-SC-014.
            status: ACTIVE, SUPERSEDED or WITHDRAWN; omit for all.
            max_results: Page size between 1 and 100; defaults to 25.
            page_token: nextPageToken from a previous list_letter_references response.

        Returns letter_references rows (reference, client_letter_reference,
        engagement_code, message_reference, attachment_reference, filename, letter_date,
        received_at, effective_date, status, superseded_by,
        withdrawn_by_message_reference) plus resultSizeEstimate and nextPageToken.
        """
        if engagement_code is not None and not isinstance(engagement_code, str):
            return _invalid("engagement_code must be a string")
        if client_letter_reference is not None and not isinstance(
            client_letter_reference, str
        ):
            return _invalid("client_letter_reference must be a string")
        if status is not None and status not in ("ACTIVE", "SUPERSEDED", "WITHDRAWN"):
            return _invalid(f"Invalid status: {status}")
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return _invalid("max_results must be an integer between 1 and 100")
        if max_results < 1 or max_results > 100:
            return _invalid("max_results must be between 1 and 100")
        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str) or not page_token.strip().isdigit():
                return _invalid("page_token is not a token from a previous response")
            offset = int(page_token.strip())

        rows = [
            record
            for record in self.config.letter_references.values()
            if (engagement_code is None or record.engagement_code == engagement_code)
            and (
                client_letter_reference is None
                or record.client_letter_reference == client_letter_reference
            )
            and (status is None or record.status == status)
        ]
        rows.sort(key=lambda r: (-r.created_seq, r.reference))
        window = rows[offset : offset + max_results]
        next_offset = offset + len(window)
        return {
            "letter_references": [self._letter_row(record) for record in window],
            "nextPageToken": str(next_offset) if next_offset < len(rows) else None,
            "resultSizeEstimate": len(rows),
        }


DATABASE_SCHEMA = [
    Label,
    Header,
    Body,
    MessagePart,
    Thread,
    Message,
    Attachment,
    DraftMessage,
    Draft,
    ClientLetterReference,
    Operator,
    MainModel,
]

TOOL_CLASS = MailDesk
