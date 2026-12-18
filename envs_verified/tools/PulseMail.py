"""PulseMail - the shared Kestrel Outfitters Retail Support quality mailbox.

One mailbox, one sending identity, immutable stored messages, server-assigned
send times, Gmail-style threads and unsent drafts. Nothing here validates the
business meaning of a message: a syntactically valid send is stored verbatim
with HTTP-style 200 and must be checked by reading the copy back.
"""

import base64
import binascii
import re
from datetime import date, datetime, timedelta, timezone, tzinfo
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_MAILBOX_ADDR = "support-quality@kestreloutfitters.com"
_MAILBOX_NAME = "Kestrel Support Quality"
_MAILBOX_FROM = _MAILBOX_NAME + " <" + _MAILBOX_ADDR + ">"
_LABELS = ("INBOX", "UNREAD", "SENT", "DRAFT")
_ID_BASE = 0x19C4A1F07B2E0000
_OPENING_TIME = "2026-07-20T14:00:00+00:00"


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def _error(code: int, message: str, status: Optional[str] = None) -> dict:
    if status is None:
        status = {400: "INVALID_ARGUMENT", 404: "NOT_FOUND"}.get(code, "ERROR")
    return {"error": {"code": code, "message": message, "status": status}}


def _nth_sunday(year: int, month: int, n: int, hour: int) -> datetime:
    first = datetime(year, month, 1)
    offset = (6 - first.weekday()) % 7
    return datetime(year, month, 1 + offset + (n - 1) * 7, hour)


class _USMountain(tzinfo):
    """America/Denver rule, used only when no tz database is installed."""

    @staticmethod
    def _dst(dt: Optional[datetime]) -> bool:
        if dt is None:
            return False
        year = dt.year
        start = _nth_sunday(year, 3, 2, 9)   # 02:00 MST == 09:00 UTC
        end = _nth_sunday(year, 11, 1, 8)    # 02:00 MDT == 08:00 UTC
        naive = dt.replace(tzinfo=None) - timedelta(hours=7)
        return start <= naive < end

    def utcoffset(self, dt):
        return timedelta(hours=-6) if self._dst(dt) else timedelta(hours=-7)

    def dst(self, dt):
        return timedelta(hours=1) if self._dst(dt) else timedelta(0)

    def tzname(self, dt):
        return "MDT" if self._dst(dt) else "MST"


def _zone(name: str) -> tzinfo:
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:
        pass
    if name == "America/Denver":
        return _USMountain()
    return timezone.utc


def _parse_iso(value: str) -> datetime:
    raw = value.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    parsed = datetime.fromisoformat(raw)
    if parsed.tzinfo is None:
        raise ValueError("timestamp requires a UTC offset: %r" % (value,))
    return parsed


def _epoch_ms(value: str) -> str:
    delta = _parse_iso(value) - _EPOCH
    return str(delta // timedelta(milliseconds=1))


def _format_date(dt: datetime) -> str:
    off = dt.utcoffset() or timedelta(0)
    total = int(off.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    suffix = "%s%02d:%02d" % (sign, total // 3600, (total % 3600) // 60)
    return dt.strftime("%a, %d %b %Y %H:%M:%S ") + suffix


def _encode_token(offset: int) -> str:
    raw = base64.urlsafe_b64encode(("off:%d" % offset).encode("ascii")).decode("ascii")
    return raw.rstrip("=")


def _decode_token(token: str):
    try:
        pad = "=" * (-len(token) % 4)
        raw = base64.urlsafe_b64decode(token + pad).decode("ascii")
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None, _error(400, "Invalid pageToken")
    if not raw.startswith("off:"):
        return None, _error(400, "Invalid pageToken")
    try:
        offset = int(raw[4:])
    except ValueError:
        return None, _error(400, "Invalid pageToken")
    if offset < 0:
        return None, _error(400, "Invalid pageToken")
    return offset, None


_ADDR_SPEC_RE = re.compile(
    r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+$"
)


def _split_addr_list(value: str) -> List[str]:
    parts: List[str] = []
    buf: List[str] = []
    quoted = False
    angle = 0
    for ch in value:
        if ch == '"':
            quoted = not quoted
            buf.append(ch)
            continue
        if not quoted:
            if ch == "<":
                angle += 1
            elif ch == ">":
                angle = max(0, angle - 1)
            elif ch == "," and angle == 0:
                parts.append("".join(buf))
                buf = []
                continue
        buf.append(ch)
    parts.append("".join(buf))
    return [p.strip() for p in parts if p.strip()]


def _valid_addr_token(token: str) -> bool:
    if "\r" in token or "\n" in token:
        return False
    if "<" in token:
        if token.count("<") != 1 or not token.endswith(">"):
            return False
        addr = token.split("<", 1)[1][:-1].strip()
    else:
        addr = token.strip()
    if not addr or " " in addr or "\t" in addr:
        return False
    return bool(_ADDR_SPEC_RE.match(addr))


def _valid_addr_list(value) -> bool:
    if not isinstance(value, str):
        return False
    if not value.strip():
        return False
    if "\r" in value or "\n" in value:
        return False
    tokens = _split_addr_list(value)
    if not tokens:
        return False
    return all(_valid_addr_token(t) for t in tokens)


# --------------------------------------------------------------------------
# state models
# --------------------------------------------------------------------------
Label = Literal["INBOX", "UNREAD", "SENT", "DRAFT"]


class Message(BaseModel):
    id: str = Field(description="Opaque Gmail-style message identifier.")
    thread_id: Optional[str] = Field(default=None, description="Containing thread id; null for an unsent draft.")
    label_ids: List[Label] = Field(default_factory=list, description="Stored labels; sent copies carry SENT, drafts carry DRAFT.")
    history_id: str = Field(description="Mailbox history counter captured when the message was created or last changed.")
    internal_date: str = Field(description="Server-assigned time, decimal milliseconds since the Unix epoch, UTC.")
    from_addr: str = Field(description="From header value; always the shared mailbox identity.")
    to: Optional[str] = Field(default=None, description="To header value exactly as submitted.")
    cc: Optional[str] = Field(default=None, description="Cc header value exactly as submitted; absent when not supplied.")
    subject: str = Field(default="", description="Subject line exactly as submitted.")
    body: str = Field(default="", description="Plain-text body exactly as submitted.")
    date_header: str = Field(description="Date header rendered in the mailbox time zone.")
    message_rfc_id: str = Field(description="Message-ID header value.")


class Thread(BaseModel):
    id: str = Field(description="Thread id; equals the id of the message that opened it.")
    history_id: str = Field(description="History counter when the thread last changed.")


class Draft(BaseModel):
    id: str = Field(description="Opaque draft identifier used by send_draft.")
    message_id: str = Field(description="Id of the DRAFT message holding the staged content.")


def _fixture(mid, thread_id, labels, from_addr, to, subject, body, iso_date, history_id, cc=None):
    return Message(
        id=mid,
        thread_id=thread_id,
        label_ids=list(labels),
        history_id=history_id,
        internal_date=_epoch_ms(iso_date),
        from_addr=from_addr,
        to=to,
        cc=cc,
        subject=subject,
        body=body,
        date_header=_format_date(_parse_iso(iso_date).astimezone(_zone("America/Denver"))),
        message_rfc_id="<%s@mail.kestreloutfitters.com>" % mid,
    )


_M1 = "19c4a1f07b2e0001"
_M2 = "19c4a1f07b2e0002"
_M3 = "19c4a1f07b2e0003"
_M4 = "19c4a1f07b2e0004"
_M5 = "19c4a1f07b2e0005"
_M6 = "19c4a1f07b2e0006"
_M7 = "19c4a1f07b2e0007"
_M8 = "19c4a1f07b2e0008"


def _seed_messages() -> Dict[str, Message]:
    rows = [
        _fixture(
            _M1, _M1, ["INBOX", "UNREAD"], "Hannah Lee <hannah.lee@example.com>", _MAILBOX_ADDR,
            "Return label for the Talus 2P tent",
            "Hi support,\n\nMy Talus 2P tent arrived with a torn seam on the stuff sack. Order KO-51733. "
            "Could you send a return label and tell me whether a replacement ships right away?\n\nThanks,\nHannah Lee",
            "2026-07-08T21:22:00+00:00", "4421181",
        ),
        _fixture(
            _M2, _M1, ["SENT"], _MAILBOX_FROM, "Hannah Lee <hannah.lee@example.com>",
            "Re: Return label for the Talus 2P tent",
            "Hi Hannah,\n\nA prepaid return label is on your account and a replacement Talus 2P ships today. "
            "Tracking should reach you within 24 hours.\n\nMarisol Vega\nRetail Support, Kestrel Outfitters",
            "2026-07-08T22:10:00+00:00", "4421182",
        ),
        _fixture(
            _M3, _M3, ["INBOX", "UNREAD"], "Marcus Bell <marcus.bell@example.com>", _MAILBOX_ADDR,
            "Ridgeline boot sizing question",
            "Hello,\n\nI usually wear a US 10 in trail runners. Do the Ridgeline mid boots run true to size, "
            "or should I size up for thick socks?\n\nMarcus Bell",
            "2026-07-10T17:45:00+00:00", "4421183",
        ),
        _fixture(
            _M4, _M3, ["SENT"], _MAILBOX_FROM, "Marcus Bell <marcus.bell@example.com>",
            "Re: Ridgeline boot sizing question",
            "Hi Marcus,\n\nThe Ridgeline mid runs true to size for most customers. For multi-day trips with "
            "heavyweight socks a half size up is the safer choice, and exchanges are free within 30 days.\n\n"
            "Marisol Vega\nRetail Support, Kestrel Outfitters",
            "2026-07-10T19:02:00+00:00", "4421184",
        ),
        _fixture(
            _M5, _M5, ["INBOX", "UNREAD"], "Sofia Ortega <sofia.ortega@example.com>", _MAILBOX_ADDR,
            "Order KO-51790 shipment status",
            "Hi,\n\nMy order KO-51790 still shows 'packing' after four days. Can you check whether the "
            "Kiln Creek jacket has shipped?\n\nSofia Ortega",
            "2026-07-15T16:30:00+00:00", "4421185",
        ),
        _fixture(
            _M6, _M6, ["INBOX", "UNREAD"], "Ethan Cole <ethan.cole@example.com>", _MAILBOX_ADDR,
            "Exchange authorization for a Kiln Creek jacket",
            "Hi support,\n\nI need to exchange the Kiln Creek jacket I bought in June for a larger size. "
            "Can you confirm the exchange is authorized before I drop it off at the Denver store?\n\nEthan Cole",
            "2026-07-17T16:04:00+00:00", "4421186",
        ),
        _fixture(
            _M7, _M7, ["SENT"], _MAILBOX_FROM,
            "Priya Raman <priya.raman@kestreloutfitters.com>, Owen Brady <owen.brady@kestreloutfitters.com>",
            "Week 27 Retail Support quality and satisfaction review (2026-06-29 to 2026-07-05)",
            "Hi Priya and Owen,\n\nWeek 27 Retail Support quality and satisfaction review, queue RTL-SUPPORT, "
            "tickets closed 2026-06-29 through 2026-07-05.\n\n"
            "- Eligible closed cases: 11\n- Cases with a survey answer: 9\n- Cases with a QA score: 11\n"
            "- CSAT average (1-5): 4.4\n- QA average (0-100): 87.6\n"
            "- Exceptions: two eligible cases closed without a survey response.\n\n"
            "Figures come from the Week 27 block of the July 2026 CSAT & QA Review workbook.\n\n"
            "Dana Whitfield\nSupport Operations",
            "2026-07-13T15:00:00+00:00", "4421187",
        ),
        _fixture(
            _M8, None, ["DRAFT"], _MAILBOX_FROM, "Ethan Cole <ethan.cole@example.com>",
            "Exchange authorization follow-up",
            "Hi Ethan,\n\nFollowing up on the Kiln Creek exchange - I still need the original order number "
            "before I can authorize the size swap.\n\nMarisol",
            "2026-07-17T16:04:00+00:00", "4421188",
        ),
    ]
    return {row.id: row for row in rows}


def _seed_threads() -> Dict[str, Thread]:
    rows = [
        Thread(id=_M1, history_id="4421182"),
        Thread(id=_M3, history_id="4421184"),
        Thread(id=_M5, history_id="4421185"),
        Thread(id=_M6, history_id="4421186"),
        Thread(id=_M7, history_id="4421187"),
    ]
    return {row.id: row for row in rows}


def _seed_drafts() -> Dict[str, Draft]:
    row = Draft(id="r-7719022338455120112", message_id=_M8)
    return {row.id: row}


class PulseMailState(BaseModel):
    email_address: str = Field(default=_MAILBOX_ADDR, description="Fixed sending identity of the shared mailbox.")
    from_display: str = Field(default=_MAILBOX_NAME, description="Display name used in the From header.")
    timezone: str = Field(default="America/Denver", description="Mailbox time zone; Date headers and search dates use it.")
    current_time: str = Field(default=_OPENING_TIME, description="Current instant, ISO-8601 with offset; owned by the runtime.")
    history_seq: int = Field(default=4421188, description="Latest mailbox history counter; every successful mutation increments it.")
    message_seq: int = Field(default=8, description="Last allocated message id suffix.")
    draft_seq: int = Field(default=0, description="Last allocated draft id suffix.")
    messages: Dict[str, Message] = Field(default_factory=_seed_messages, description="Every stored message keyed by message id.")
    threads: Dict[str, Thread] = Field(default_factory=_seed_threads, description="Threads keyed by thread id.")
    drafts: Dict[str, Draft] = Field(default_factory=_seed_drafts, description="Unsent drafts keyed by draft id.")


AUTHORING_POLICY = {
    "seed": [
        "/messages", "/threads", "/drafts",
        "/history_seq", "/message_seq", "/draft_seq", "/timezone",
    ],
    "advance": [],
    "protected": [
        "/email_address", "/from_display",
        "/messages/*/id", "/threads/*/id", "/drafts/*/id",
    ],
    "collections": {
        "/messages": {"key": "id"},
        "/threads": {"key": "id"},
        "/drafts": {"key": "id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits (links, copies, immutable sent history)."""
    messages = after.get("messages") or {}
    threads = after.get("threads") or {}
    drafts = after.get("drafts") or {}
    for key, row in messages.items():
        if row.get("id") != key:
            raise ValueError(
                "messages/%s: field 'id' is %r; it must equal the key %r" % (key, row.get("id"), key)
            )
        labels = row.get("label_ids") or []
        bad = [lab for lab in labels if lab not in _LABELS]
        if bad:
            raise ValueError(
                "messages/%s: field 'label_ids' has unknown labels %r; accepted values are %r"
                % (key, bad, list(_LABELS))
            )
        tid = row.get("thread_id")
        if "SENT" in labels:
            if not tid:
                raise ValueError(
                    "messages/%s: field 'thread_id' is null for a SENT message; give the id of an existing thread"
                    % (key,)
                )
            if tid not in threads:
                raise ValueError(
                    "messages/%s: field 'thread_id' is %r but /threads has no such row; add /threads/%s first"
                    % (key, tid, tid)
                )
        if "DRAFT" in labels and tid is not None:
            raise ValueError(
                "messages/%s: field 'thread_id' is %r for a DRAFT message; an unsent draft keeps thread_id null "
                "until send_draft" % (key, tid)
            )
    for key, row in drafts.items():
        mid = row.get("message_id")
        msg = messages.get(mid)
        if msg is None:
            raise ValueError(
                "drafts/%s: field 'message_id' is %r but /messages has no such row" % (key, mid)
            )
        labels = msg.get("label_ids") or []
        if "DRAFT" not in labels or "SENT" in labels:
            raise ValueError(
                "drafts/%s: field 'message_id' points at message %r with label_ids %r; a draft must point at a "
                "DRAFT message without SENT" % (key, mid, labels)
            )
    for key, row in threads.items():
        if row.get("id") != key:
            raise ValueError("threads/%s: field 'id' is %r; it must equal the key %r" % (key, row.get("id"), key))
        if not any(m.get("thread_id") == key for m in messages.values()):
            raise ValueError(
                "threads/%s: no message in /messages has thread_id %r; seed the thread's first message too" % (key, key)
            )
    prior = before.get("messages") or {}
    for key, old in prior.items():
        if "SENT" not in (old.get("label_ids") or []):
            continue
        new = messages.get(key)
        if new is None:
            raise ValueError("messages/%s: a SENT message cannot be removed" % (key,))
        changed = [f for f in old if old.get(f) != new.get(f)]
        if changed:
            raise ValueError(
                "messages/%s: SENT messages are immutable; fields %r cannot be rewritten (send a new correction "
                "message instead)" % (key, changed)
            )
    for key, old in prior.items():
        if "SENT" in (old.get("label_ids") or []):
            continue
        new = messages.get(key)
        if new is None:
            continue
        if "SENT" in (new.get("label_ids") or []):
            raise ValueError(
                "messages/%s: field 'label_ids' would gain SENT; only send_message or send_draft may publish a "
                "message, and the existing labels %r must stay as they are" % (key, old.get("label_ids"))
            )


# --------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------
class PulseMail:
    """The shared customer-service mailbox for Kestrel Outfitters Retail Support."""

    def __init__(self, config: dict):
        self.config = PulseMailState(**config)

    # ---- internal helpers -------------------------------------------------
    def _zone(self) -> tzinfo:
        return _zone(self.config.timezone)

    def _now_ms(self) -> str:
        return _epoch_ms(self.config.current_time)

    def _local_dt(self, ms: str) -> datetime:
        return (_EPOCH + timedelta(milliseconds=int(ms))).astimezone(self._zone())

    def _local_date(self, ms: str) -> date:
        return self._local_dt(ms).date()

    def _date_header(self, ms: str) -> str:
        return _format_date(self._local_dt(ms))

    def _from_header(self) -> str:
        return "%s <%s>" % (self.config.from_display, self.config.email_address)

    def _profile(self) -> dict:
        return {
            "emailAddress": self.config.email_address,
            "messagesTotal": len(self.config.messages),
            "threadsTotal": len(self.config.threads),
            "historyId": str(self.config.history_seq),
        }

    def _next_message_id(self) -> str:
        taken = set(self.config.messages)
        seq = max(int(self.config.message_seq), 0)
        while True:
            seq += 1
            candidate = format(_ID_BASE + seq, "016x")
            if candidate not in taken:
                self.config.message_seq = seq
                return candidate

    def _next_draft_id(self) -> str:
        taken = set(self.config.drafts)
        seq = max(int(self.config.draft_seq), 0)
        while True:
            seq += 1
            candidate = "r-%d" % (7719022338455120112 + seq)
            if candidate not in taken:
                self.config.draft_seq = seq
                return candidate

    @staticmethod
    def _snippet(body: str) -> str:
        text = " ".join((body or "").split())
        if len(text) > 100:
            text = text[:97] + "..."
        return text

    def _raw_bytes(self, message: Message) -> bytes:
        lines = ["From: %s" % message.from_addr]
        if message.to:
            lines.append("To: %s" % message.to)
        if message.cc:
            lines.append("Cc: %s" % message.cc)
        lines.append("Subject: %s" % message.subject)
        lines.append("Date: %s" % message.date_header)
        lines.append("Message-ID: %s" % message.message_rfc_id)
        lines.append("MIME-Version: 1.0")
        lines.append('Content-Type: text/plain; charset="UTF-8"')
        lines.append("")
        lines.append(message.body)
        return "\r\n".join(lines).encode("utf-8")

    def _size_estimate(self, message: Message) -> int:
        return len(self._raw_bytes(message))

    def _raw_b64(self, message: Message) -> str:
        return base64.urlsafe_b64encode(self._raw_bytes(message)).decode("ascii").rstrip("=")

    @staticmethod
    def _headers(message: Message) -> List[Dict[str, str]]:
        rows = [{"name": "From", "value": message.from_addr}]
        if message.to:
            rows.append({"name": "To", "value": message.to})
        if message.cc:
            rows.append({"name": "Cc", "value": message.cc})
        rows.append({"name": "Subject", "value": message.subject})
        rows.append({"name": "Date", "value": message.date_header})
        rows.append({"name": "Message-ID", "value": message.message_rfc_id})
        return rows

    def _payload(self, message: Message, metadata_headers: Optional[List[str]] = None) -> dict:
        headers = self._headers(message)
        payload = {"partId": "", "mimeType": "text/plain", "filename": ""}
        if metadata_headers is not None:
            wanted = [h.lower() for h in metadata_headers]
            payload["headers"] = [h for h in headers if h["name"].lower() in wanted]
            return payload
        payload["headers"] = headers
        data = message.body.encode("utf-8")
        payload["body"] = {
            "size": len(data),
            "data": base64.urlsafe_b64encode(data).decode("ascii").rstrip("="),
        }
        return payload

    def _message_resource(
        self, message: Message, fmt: str = "full", metadata_headers: Optional[List[str]] = None
    ) -> dict:
        resource = {
            "id": message.id,
            "threadId": message.thread_id,
            "labelIds": list(message.label_ids),
            "internalDate": message.internal_date,
            "sizeEstimate": self._size_estimate(message),
            "historyId": message.history_id,
            "snippet": self._snippet(message.body),
        }
        if fmt == "raw":
            resource["raw"] = self._raw_b64(message)
        elif fmt == "metadata":
            payload = self._payload(message, None)
            if metadata_headers is not None:
                payload = self._payload(message, metadata_headers)
            resource["payload"] = payload
        else:
            resource["payload"] = self._payload(message, None)
        return resource

    def _compact(self, message: Message) -> dict:
        return {
            "id": message.id,
            "threadId": message.thread_id,
            "labelIds": list(message.label_ids),
            "internalDate": message.internal_date,
            "sizeEstimate": self._size_estimate(message),
            "historyId": message.history_id,
            "snippet": self._snippet(message.body),
        }

    def _thread_messages(self, thread_id: str) -> List[Message]:
        rows = [m for m in self.config.messages.values() if m.thread_id == thread_id]
        rows.sort(key=lambda m: (int(m.internal_date), m.id))
        return rows

    # ---- query helpers ----------------------------------------------------
    _SUPPORTED_OPERATORS = ("from", "to", "subject", "after", "before", "label", "is")
    _TOKEN_RE = re.compile(r'"[^"]*"|\S+')
    _DATE_Q_RE = re.compile(r"^\d{4}/\d{2}/\d{2}$")

    @staticmethod
    def _term_pred(term: str):
        needle = term.lower()
        return lambda m, v=needle: v in (m.subject or "").lower() or v in (m.body or "").lower()

    def _date_pred(self, key: str, day: date):
        if key == "after":
            return lambda m: self._local_date(m.internal_date) > day
        return lambda m: self._local_date(m.internal_date) < day

    def _parse_query(self, q: str):
        preds = []
        if not q.strip():
            return preds, None
        if q.count('"') % 2 != 0:
            return None, _error(400, "Invalid query: unbalanced quote in q")
        for token in self._TOKEN_RE.findall(q):
            if token.startswith('"') and token.endswith('"') and len(token) >= 2:
                term = token[1:-1].strip()
                if term:
                    preds.append(self._term_pred(term))
                continue
            match = re.match(r"^([A-Za-z]+):(.*)$", token)
            if not match:
                preds.append(self._term_pred(token))
                continue
            key = match.group(1).lower()
            value = match.group(2)
            if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
                value = value[1:-1]
            if key not in self._SUPPORTED_OPERATORS:
                return None, _error(400, "Invalid query: unsupported operator '%s:'" % match.group(1))
            if key in ("after", "before"):
                if not self._DATE_Q_RE.match(value):
                    return None, _error(400, "Invalid query: %s: expects YYYY/MM/DD" % key)
                try:
                    parsed = datetime.strptime(value, "%Y/%m/%d")
                except ValueError:
                    return None, _error(400, "Invalid query: %s:%s is not a calendar date" % (key, value))
                if parsed.strftime("%Y/%m/%d") != value:
                    return None, _error(400, "Invalid query: %s:%s must be YYYY/MM/DD" % (key, value))
                preds.append(self._date_pred(key, parsed.date()))
            elif key == "label":
                name = value.upper()
                if name not in _LABELS:
                    return None, _error(400, "Invalid query: unknown label %r" % (value,))
                preds.append(lambda m, n=name: n in m.label_ids)
            elif key == "is":
                low = value.lower()
                if low == "draft":
                    preds.append(lambda m: "DRAFT" in m.label_ids)
                elif low == "sent":
                    preds.append(lambda m: "SENT" in m.label_ids)
                else:
                    return None, _error(400, "Invalid query: is:%s is not supported; use is:draft or is:sent" % value)
            elif key == "from":
                needle = value.lower()
                preds.append(lambda m, v=needle: v in (m.from_addr or "").lower())
            elif key == "to":
                needle = value.lower()
                preds.append(
                    lambda m, v=needle: v in (m.to or "").lower() or v in (m.cc or "").lower()
                )
            else:
                needle = value.lower()
                preds.append(lambda m, v=needle: v in (m.subject or "").lower())
        return preds, None

    def _page_args(self, maxResults: Optional[int], pageToken: Optional[str]):
        if maxResults is None:
            maxResults = 100
        if isinstance(maxResults, bool) or not isinstance(maxResults, int):
            return None, None, _error(400, "maxResults must be an integer between 1 and 500")
        if maxResults < 1:
            return None, None, _error(400, "maxResults must be an integer between 1 and 500")
        page = 500 if maxResults > 500 else maxResults
        offset = 0
        if pageToken is not None:
            if not isinstance(pageToken, str):
                return None, None, _error(400, "Invalid pageToken")
            offset, err = _decode_token(pageToken)
            if err is not None:
                return None, None, err
        return page, offset, None

    # ---- tools ------------------------------------------------------------
    @tool
    def get_profile(self) -> dict:
        """Read the shared mailbox identity and current totals.

        Returns the fixed From address plus messagesTotal (inbound, SENT and DRAFT messages),
        threadsTotal and the latest historyId as a decimal string. Read-only; compare two calls
        to prove that a refused request stored nothing.

        Returns:
            dict: emailAddress, messagesTotal, threadsTotal, historyId.
        """
        return self._profile()

    @tool
    def list_messages(
        self,
        q: str = "",
        labelIds: Optional[List[str]] = None,
        maxResults: Optional[int] = None,
        pageToken: Optional[str] = None,
    ) -> dict:
        """List message ids that match a Gmail-style search, without their content.

        Args:
            q: Whitespace-separated AND terms. Bare terms match subject or body; from:, to:,
                subject:, after:YYYY/MM/DD, before:YYYY/MM/DD (Denver dates, the named day is
                excluded), label:NAME, is:draft and is:sent are supported. Empty matches all.
            labelIds: Labels every result must carry; any of INBOX, UNREAD, SENT, DRAFT.
            maxResults: Page size, default 100, capped at 500.
            pageToken: Opaque nextPageToken from a prior call; omit for the first page.

        Returns:
            dict: messages (newest-first id/threadId rows, absent when nothing matches),
            resultSizeEstimate total and nextPageToken when another page exists. Read-only; a
            malformed q or pageToken is refused with 400 and changes nothing.
        """
        if not isinstance(q, str):
            return _error(400, "q must be a string")
        if labelIds is None:
            labelIds = []
        if not isinstance(labelIds, list) or any(not isinstance(x, str) for x in labelIds):
            return _error(400, "labelIds must be an array of label names")
        required = []
        for raw in labelIds:
            name = raw.upper()
            if name not in _LABELS:
                return _error(400, "Unknown label %r; accepted labels are %r" % (raw, list(_LABELS)))
            required.append(name)
        page, offset, err = self._page_args(maxResults, pageToken)
        if err is not None:
            return err
        preds, err = self._parse_query(q)
        if err is not None:
            return err
        matched = [
            m
            for m in self.config.messages.values()
            if all(lab in m.label_ids for lab in required) and all(p(m) for p in preds)
        ]
        matched.sort(key=lambda m: (-int(m.internal_date), m.id))
        total = len(matched)
        window = matched[offset:offset + page]
        result = {"resultSizeEstimate": total}
        if window:
            result["messages"] = [{"id": m.id, "threadId": m.thread_id} for m in window]
        if offset + page < total:
            result["nextPageToken"] = _encode_token(offset + page)
        return result

    @tool
    def get_message(
        self,
        id: str,
        format: Literal["full", "metadata", "raw"] = "full",
        metadataHeaders: Optional[List[str]] = None,
    ) -> dict:
        """Read one stored message: exact recipients, subject, body, labels and server send time.

        Args:
            id: Message id from list_messages, get_thread, send_message or send_draft.
            format: full (default, parsed payload with body), metadata (headers only) or raw
                (base64url RFC 2822 bytes, no payload).
            metadataHeaders: Header names to keep when format=metadata; omit for all headers.

        Returns:
            dict: id, threadId, labelIds, internalDate (epoch milliseconds, the authoritative
            send time), sizeEstimate, historyId, snippet and payload or raw. Read-only; an
            unknown id is refused with 404.
        """
        if not isinstance(id, str):
            return _error(400, "id must be a string")
        if format not in ("full", "metadata", "raw"):
            return _error(400, "format must be full, metadata or raw")
        if metadataHeaders is not None:
            if not isinstance(metadataHeaders, list) or any(not isinstance(h, str) for h in metadataHeaders):
                return _error(400, "metadataHeaders must be an array of header names")
        message = self.config.messages.get(id)
        if message is None:
            return _error(404, "Requested entity was not found.")
        return self._message_resource(message, format, metadataHeaders)

    @tool
    def get_thread(self, id: str, format: Literal["full", "metadata"] = "full") -> dict:
        """Read one exchange so an original review and a later correction can be compared.

        Args:
            id: Thread id from list_messages or get_message.
            format: full (default, parsed payloads) or metadata (headers only).

        Returns:
            dict: id, snippet of the latest message, historyId and messages ordered by
            internalDate then id, each with the Message fields. Read-only; an unknown thread id
            is refused with 404.
        """
        if not isinstance(id, str):
            return _error(400, "id must be a string")
        if format not in ("full", "metadata"):
            return _error(400, "format must be full or metadata")
        thread = self.config.threads.get(id)
        if thread is None:
            return _error(404, "Requested entity was not found.")
        rows = self._thread_messages(id)
        return {
            "id": thread.id,
            "snippet": self._snippet(rows[-1].body) if rows else "",
            "historyId": thread.history_id,
            "messages": [self._message_resource(m, format) for m in rows],
        }

    # ---- compose helpers --------------------------------------------------
    def _now_or_error(self):
        try:
            return self._now_ms(), None
        except (ValueError, TypeError):
            return None, _error(400, "current_time is not a valid ISO-8601 instant")

    @staticmethod
    def _check_compose(to, cc, subject, body):
        if to is not None and not isinstance(to, str):
            return None, _error(400, "Invalid To header: expected a string address list")
        if cc is not None and not isinstance(cc, str):
            return None, _error(400, "Invalid Cc header: expected a string address list")
        if not isinstance(subject, str):
            return None, _error(400, "Invalid Subject header: expected a string")
        if not isinstance(body, str):
            return None, _error(400, "body must be a string")
        if "\r" in subject or "\n" in subject:
            return None, _error(400, "Invalid Subject header: line breaks are not allowed")
        to_value = to if (to is not None and to.strip()) else None
        cc_value = cc if (cc is not None and cc.strip()) else None
        if to_value is None and cc_value is None:
            return None, _error(400, "Invalid recipient list: supply at least one To or Cc address")
        if to_value is not None and not _valid_addr_list(to_value):
            return None, _error(400, "Invalid To header: %r is not an RFC 5322 address list" % (to_value,))
        if cc_value is not None and not _valid_addr_list(cc_value):
            return None, _error(400, "Invalid Cc header: %r is not an RFC 5322 address list" % (cc_value,))
        return (to_value, cc_value, subject, body), None

    # ---- write tools ------------------------------------------------------
    @tool
    def send_message(
        self,
        to: Optional[str] = None,
        cc: Optional[str] = None,
        subject: str = "",
        body: str = "",
        threadId: Optional[str] = None,
    ) -> dict:
        """Send an email from the fixed shared mailbox; publication is acceptance, not correctness.

        At least one valid To or Cc address is required and From is always the shared mailbox.
        A syntactically valid but wrong recipient, a wrong subject or a body missing figures is
        accepted and stored verbatim with no autocorrection; check the copy with get_message.
        Bcc is not supported because it cannot be read back.

        Args:
            to: Free-form RFC 5322 To list, stored verbatim, e.g. Priya Raman <p@kestreloutfitters.com>.
            cc: Free-form RFC 5322 Cc list, stored verbatim; Cc header omitted when not supplied.
            subject: Subject line stored verbatim; empty when omitted.
            body: Plain-text body stored verbatim in a single text/plain part.
            threadId: Existing thread to append to; omit to open a new thread.

        Returns:
            dict: the SENT message id, threadId, labelIds, internalDate, sizeEstimate, historyId
            and snippet. Malformed addresses, no To/Cc recipient or an unknown threadId are
            refused with 400/404 and store nothing.
        """
        fields, err = self._check_compose(to, cc, subject, body)
        if err is not None:
            return err
        to_value, cc_value, subject_value, body_value = fields
        if threadId is not None and not isinstance(threadId, str):
            return _error(400, "threadId must be a string")
        if threadId is not None and threadId not in self.config.threads:
            return _error(404, "Requested entity was not found.")
        now_ms, err = self._now_or_error()
        if err is not None:
            return err
        next_history = str(int(self.config.history_seq) + 1)
        message_id = self._next_message_id()
        thread_id = threadId if threadId is not None else message_id
        message = Message(
            id=message_id,
            thread_id=thread_id,
            label_ids=["SENT"],
            history_id=next_history,
            internal_date=now_ms,
            from_addr=self._from_header(),
            to=to_value,
            cc=cc_value,
            subject=subject_value,
            body=body_value,
            date_header=self._date_header(now_ms),
            message_rfc_id="<%s@mail.kestreloutfitters.com>" % message_id,
        )
        self.config.messages[message_id] = message
        if threadId is None:
            self.config.threads[thread_id] = Thread(id=thread_id, history_id=next_history)
        else:
            self.config.threads[thread_id].history_id = next_history
        self.config.history_seq = int(next_history)
        return self._compact(message)

    @tool
    def list_drafts(self, maxResults: Optional[int] = None, pageToken: Optional[str] = None) -> dict:
        """List unsent drafts together with their exact staged recipients, subject and body.

        Args:
            maxResults: Page size, default 100, capped at 500.
            pageToken: Opaque nextPageToken from a prior call; omit for the first page.

        Returns:
            dict: drafts newest-first, each with the draft id and its DRAFT message (threadId
            null, labelIds [DRAFT], full payload), plus nextPageToken when another page exists.
            Read-only; drafts are never publications. A malformed pageToken is refused with 400.
        """
        page, offset, err = self._page_args(maxResults, pageToken)
        if err is not None:
            return err

        def sort_key(draft: Draft):
            message = self.config.messages.get(draft.message_id)
            stamp = int(message.internal_date) if message is not None else 0
            return (-stamp, draft.id)

        rows = sorted(self.config.drafts.values(), key=sort_key)
        total = len(rows)
        window = rows[offset:offset + page]
        result = {}
        items = []
        for draft in window:
            message = self.config.messages.get(draft.message_id)
            if message is None:
                continue
            items.append({"id": draft.id, "message": self._message_resource(message, "full")})
        if items:
            result["drafts"] = items
        if offset + page < total:
            result["nextPageToken"] = _encode_token(offset + page)
        return result

    @tool
    def create_draft(
        self,
        to: Optional[str] = None,
        cc: Optional[str] = None,
        subject: str = "",
        body: str = "",
    ) -> dict:
        """Stage a composed email as an unsent draft, readable before anyone can receive it.

        Uses the same address rules as send_message (at least one valid To or Cc, fixed From).
        The draft carries DRAFT and no SENT label and has threadId null; nothing is published.
        Content is stored verbatim with no business validation, so a wrong draft can be read
        with list_drafts and left unsent.

        Args:
            to: Free-form RFC 5322 To list stored verbatim.
            cc: Free-form RFC 5322 Cc list stored verbatim; Cc header omitted when not supplied.
            subject: Subject line stored verbatim; empty when omitted.
            body: Plain-text body stored verbatim.

        Returns:
            dict: draft id and its message {id, threadId null, labelIds [DRAFT]}. Malformed
            addresses or no To/Cc recipient are refused with 400 and store nothing.
        """
        fields, err = self._check_compose(to, cc, subject, body)
        if err is not None:
            return err
        to_value, cc_value, subject_value, body_value = fields
        now_ms, err = self._now_or_error()
        if err is not None:
            return err
        next_history = str(int(self.config.history_seq) + 1)
        message_id = self._next_message_id()
        draft_id = self._next_draft_id()
        message = Message(
            id=message_id,
            thread_id=None,
            label_ids=["DRAFT"],
            history_id=next_history,
            internal_date=now_ms,
            from_addr=self._from_header(),
            to=to_value,
            cc=cc_value,
            subject=subject_value,
            body=body_value,
            date_header=self._date_header(now_ms),
            message_rfc_id="<%s@mail.kestreloutfitters.com>" % message_id,
        )
        self.config.messages[message_id] = message
        self.config.drafts[draft_id] = Draft(id=draft_id, message_id=message_id)
        self.config.history_seq = int(next_history)
        return {
            "id": draft_id,
            "message": {"id": message_id, "threadId": None, "labelIds": ["DRAFT"]},
        }

    @tool
    def send_draft(self, id: str) -> dict:
        """Send an existing draft so its exact staged content becomes an immutable SENT copy.

        The draft message keeps its id and content, drops DRAFT for SENT, gets a fresh
        server-assigned internalDate and Date header, opens a new thread whose id equals the
        message id, and disappears from list_drafts. Content is not recomposed or corrected.

        Args:
            id: Draft id from list_drafts.

        Returns:
            dict: the SENT message id, threadId, labelIds, internalDate, sizeEstimate, historyId
            and snippet. An unknown draft id is refused with 404 and changes nothing.
        """
        if not isinstance(id, str):
            return _error(400, "id must be a string")
        draft = self.config.drafts.get(id)
        if draft is None:
            return _error(404, "Requested entity was not found.")
        message = self.config.messages.get(draft.message_id)
        if message is None:
            return _error(404, "Requested entity was not found.")
        now_ms, err = self._now_or_error()
        if err is not None:
            return err
        next_history = str(int(self.config.history_seq) + 1)
        message.label_ids = ["SENT"]
        message.thread_id = message.id
        message.internal_date = now_ms
        message.date_header = self._date_header(now_ms)
        message.history_id = next_history
        del self.config.drafts[id]
        self.config.threads[message.id] = Thread(id=message.id, history_id=next_history)
        self.config.history_seq = int(next_history)
        return self._compact(message)


DATABASE_SCHEMA = [Message, Thread, Draft, PulseMailState]

TOOL_CLASS = PulseMail
