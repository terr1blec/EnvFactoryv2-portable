"""TrialMail — the fictional LV-018 clinician mailbox for study RIDGE-204.

A single site mailbox (dana.okafor@lakeview-cru.example) with an authorized
clinician roster, verbatim drafts, and an immutable sent corpus.  Sends are
admitted on recipient syntax alone; content is never screened, corrected or
re-targeted.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

MAILBOX_ADDRESS = "dana.okafor@lakeview-cru.example"
MAILBOX_DISPLAY_NAME = "Dana Okafor — Clinical Data Coordinator"
MAILBOX_FROM = f"{MAILBOX_DISPLAY_NAME} <{MAILBOX_ADDRESS}>"
SITE_KEY = "LV-018"
TIME_ZONE = "America/Chicago"
STUDY_KEY = "RIDGE-204"
OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
MESSAGE_ID_DOMAIN = "lakeview-cru.example"

THREAD_A = "1a2b3c4d5e6f7a80"
THREAD_B = "196f3c1a2b9d4e77"
THREAD_C = "1b3c5d7e9f0a2b41"
SEEDED_DRAFT_ID = "r-4821993014"

_DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun",
           "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

_ADDR_RE = re.compile(
    r"^[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[A-Za-z0-9!#$%&'*+/=?^_`{|}~-]+)*"
    r"@(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\.)+[A-Za-z]{2,}$"
)
_PAGE_TOKEN_RE = re.compile(r"^pg-(\d+)$")

_MAX_PAGE_SIZE = 500
_DEFAULT_PAGE_SIZE = 100
_SNIPPET_CHARS = 120


def _parse_iso(value: str) -> datetime:
    """Parse an ISO-8601 instant, tolerating a trailing ``Z``."""
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _epoch_ms(moment: datetime) -> int:
    """Exact epoch milliseconds for a timezone-aware instant."""
    return int((moment - _EPOCH) // timedelta(milliseconds=1))


def _ms_to_dt(milliseconds: int) -> datetime:
    return _EPOCH + timedelta(milliseconds=int(milliseconds))


def _nth_sunday(year: int, month: int, n: int) -> int:
    first = datetime(year, month, 1, tzinfo=timezone.utc)
    first_sunday = 1 + (6 - first.weekday()) % 7
    return first_sunday + 7 * (n - 1)


def _central_offset(moment: datetime) -> timedelta:
    """US Central offset for an instant (fallback when tzdata is unavailable)."""
    year = moment.year
    dst_start = datetime(year, 3, _nth_sunday(year, 3, 2), 8, tzinfo=timezone.utc)
    dst_end = datetime(year, 11, _nth_sunday(year, 11, 1), 7, tzinfo=timezone.utc)
    return timedelta(hours=-5) if dst_start <= moment < dst_end else timedelta(hours=-6)


def _to_local(moment: datetime) -> datetime:
    """Render an instant in the mailbox's stored zone (America/Chicago)."""
    try:
        from zoneinfo import ZoneInfo

        return moment.astimezone(ZoneInfo(TIME_ZONE))
    except Exception:
        return moment.astimezone(timezone(_central_offset(moment)))


def _render_date(milliseconds: int) -> str:
    """RFC 5322 Date header rendered at the mailbox's local offset."""
    local = _to_local(_ms_to_dt(milliseconds))
    offset = local.utcoffset() or timedelta(0)
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    hours, minutes = total // 3600, (total % 3600) // 60
    return (
        f"{_DAYS[local.weekday()]}, {local.day:02d} {_MONTHS[local.month - 1]} "
        f"{local.year:04d} {local.hour:02d}:{local.minute:02d}:{local.second:02d} "
        f"{sign}{hours:02d}{minutes:02d}"
    )


def _snippet(body: str) -> str:
    """Derived short preview: whitespace collapsed, never stored in state."""
    return " ".join(body.split())[:_SNIPPET_CHARS]


class Header(BaseModel):
    """One RFC 5322 header rendered on a stored message."""

    name: str = Field(description="Header name, e.g. From, To, Subject, Date, Message-ID.")
    value: str = Field(description="Header value exactly as rendered for that message.")


class Mailbox(BaseModel):
    """The single fixed LV-018 site mailbox that owns all clinician correspondence."""

    address: str = Field(default=MAILBOX_ADDRESS, description="The only From address of any message.")
    display_name: str = Field(default=MAILBOX_DISPLAY_NAME, description="Display name paired with the From address.")
    site_key: Literal["LV-018"] = Field(default=SITE_KEY, description="The only site whose roster is returned.")
    time_zone: str = Field(default=TIME_ZONE, description="Zone used to render the Date header of sent messages.")


class ClinicianContact(BaseModel):
    """Authorized-clinician roster entry for site LV-018 (read-only)."""

    clinician_id: str = Field(description="Stable roster identifier such as CLN-018-002.")
    full_name: str = Field(description="Clinician display name; informational, never used for matching.")
    credentials: str = Field(description="Credential suffix such as MD or RN, NP.")
    role: Literal[
        "Principal Investigator",
        "Sub-Investigator",
        "Study Clinician",
        "Research Nurse Practitioner",
    ] = Field(description="Study role shown on the roster.")
    email_address: str = Field(description="Stored clinician address, used verbatim as a recipient.")
    site_key: Literal["LV-018"] = Field(description="Site whose roster holds this entry.")
    authorized_study_keys: List[Literal["RIDGE-204"]] = Field(
        description="Closed set of study keys the clinician is authorized for."
    )
    authorized_participant_keys: List[str] = Field(
        description="Participant keys of record assigned to this clinician."
    )
    active: bool = Field(description="Whether the entry is currently in use.")


class Message(BaseModel):
    """A stored message: seeded prior correspondence, a DRAFT, or an immutable SENT record."""

    id: str = Field(description="Opaque 16-character lowercase hex message identifier.")
    thread_id: str = Field(description="Thread this message belongs to.")
    label_ids: List[Literal["SENT", "DRAFT"]] = Field(description="Exactly [\"SENT\"] or [\"DRAFT\"].")
    draft_id: Optional[str] = Field(description="Owning draft id on a DRAFT message; null once sent.")
    from_: str = Field(description="Rendered From identity; never caller-supplied.")
    to: List[str] = Field(description="To recipients exactly as submitted.")
    cc: List[str] = Field(description="Cc recipients exactly as submitted.")
    bcc: List[str] = Field(description="Bcc recipients exactly as submitted.")
    subject: str = Field(description="Subject stored byte-exact, including empty strings.")
    body: str = Field(description="Plain-text body stored byte-exact; never redacted or trimmed.")
    internal_date: Optional[str] = Field(description="Server send time as epoch milliseconds; null for a DRAFT.")
    headers: List[Header] = Field(description="Rendered RFC 5322 headers for this message.")
    size_estimate: int = Field(ge=0, description="Approximate stored size in bytes of the rendered message.")


class Draft(BaseModel):
    """A mutable unsent message the coordinator may replace before releasing it."""

    draft_id: str = Field(description="Opaque draft identifier, r- plus 10 digits.")
    message_id: str = Field(description="Id of the draft's message sub-resource.")
    thread_id: str = Field(description="Thread the draft belongs to; retained across updates and send.")


class Thread(BaseModel):
    """Ordered group of messages sharing a thread id."""

    id: str = Field(description="Opaque 16-character lowercase hex thread identifier.")
    history_id: str = Field(description="Monotonic mailbox revision at the thread's last change.")
    subject: str = Field(description="Subject of the thread's earliest message; never rewritten.")
    message_ids: List[str] = Field(description="Message ids in server-time order, drafts appended last.")


def _build_message(
    msg_id: str,
    thread_id: str,
    label_ids: List[str],
    *,
    from_: str,
    to: List[str],
    cc: List[str],
    bcc: List[str],
    subject: str,
    body: str,
    internal_date: Optional[str],
    draft_id: Optional[str] = None,
) -> Message:
    """Single constructor that renders headers and size for every stored message."""
    headers: List[Header] = [Header(name="From", value=from_)]
    if to:
        headers.append(Header(name="To", value=", ".join(to)))
    if cc:
        headers.append(Header(name="Cc", value=", ".join(cc)))
    headers.append(Header(name="Subject", value=subject))
    if internal_date is not None:
        headers.append(Header(name="Date", value=_render_date(int(internal_date))))
    headers.append(Header(name="Message-ID", value=f"<{msg_id}@{MESSAGE_ID_DOMAIN}>"))
    rendered = "\n".join(f"{h.name}: {h.value}" for h in headers) + "\n\n" + body
    return Message(
        id=msg_id,
        thread_id=thread_id,
        label_ids=label_ids,
        draft_id=draft_id,
        from_=from_,
        to=list(to),
        cc=list(cc),
        bcc=list(bcc),
        subject=subject,
        body=body,
        internal_date=internal_date,
        headers=headers,
        size_estimate=len(rendered.encode("utf-8")),
    )


def _seed_clinicians() -> Dict[str, ClinicianContact]:
    rows = [
        ("CLN-018-002", "Amara Whitfield", "MD", "Principal Investigator",
         "a.whitfield@wexford-cancer.example", ["RIDGE-204"],
         ["R204-018-047", "R204-018-051"], True),
        ("CLN-018-005", "Peter Lindqvist", "MD", "Sub-Investigator",
         "p.lindqvist@wexford-cancer.example", ["RIDGE-204"], ["R204-018-112"], True),
        ("CLN-018-007", "Ngozi Balogun", "MD", "Study Clinician",
         "n.balogun@wexford-cancer.example", ["RIDGE-204"], ["R204-018-063"], True),
        ("CLN-018-009", "Marcus Feld", "RN, NP", "Research Nurse Practitioner",
         "m.feld@wexford-cancer.example", ["RIDGE-204"], [], True),
        ("CLN-018-011", "Amara Whitfeld", "MD", "Sub-Investigator",
         "a.whitfeld@naperville-oncology.example", [], [], True),
        ("CLN-022-004", "Jonas Vale", "MD", "Sub-Investigator",
         "j.vale@wexford-cancer.example", ["RIDGE-204"], [], True),
    ]
    return {
        row[0]: ClinicianContact(
            clinician_id=row[0],
            full_name=row[1],
            credentials=row[2],
            role=row[3],
            email_address=row[4],
            site_key=SITE_KEY,
            authorized_study_keys=list(row[5]),
            authorized_participant_keys=list(row[6]),
            active=row[7],
        )
        for row in rows
    }


def _seed_threads() -> Dict[str, Thread]:
    rows = [
        (THREAD_A, "4411000", "RIDGE-204 FUP window — LTFU scheduling",
         ["196e01ab77c9f001"]),
        (THREAD_B, "4411200", "RIDGE-204 R204-018-047 — FUP-M3 eligibility question",
         ["196e01ab77c9f010", "196f4a02c7b18d31"]),
        (THREAD_C, "4411400", "RIDGE-204 R204-018-112 — pending verification",
         ["196e01ab77c9f020"]),
    ]
    return {
        row[0]: Thread(id=row[0], history_id=row[1], subject=row[2], message_ids=list(row[3]))
        for row in rows
    }


def _seed_messages() -> Dict[str, Message]:
    a1 = _build_message(
        "196e01ab77c9f001", THREAD_A, ["SENT"],
        from_="Amara Whitfield, MD <a.whitfield@wexford-cancer.example>",
        to=[MAILBOX_ADDRESS], cc=[], bcc=[],
        subject="RIDGE-204 FUP window — LTFU scheduling",
        body=("Dana — I am available Thursday and Friday afternoons for LTFU scheduling "
              "questions. Please keep participant-level detail out of general email. — Amara"),
        internal_date=str(_epoch_ms(_parse_iso("2026-06-29T15:30:00+00:00"))),
    )
    b1 = _build_message(
        "196e01ab77c9f010", THREAD_B, ["SENT"], from_=MAILBOX_FROM,
        to=["a.whitfield@wexford-cancer.example"], cc=[], bcc=[],
        subject="RIDGE-204 R204-018-047 — FUP-M3 eligibility question",
        body="Confirming that R204-018-047 remains eligible for the Month-3 follow-up window.",
        internal_date=str(_epoch_ms(_parse_iso("2026-07-02T19:40:00+00:00"))),
    )
    c1 = _build_message(
        "196e01ab77c9f020", THREAD_C, ["SENT"], from_=MAILBOX_FROM,
        to=["p.lindqvist@wexford-cancer.example"], cc=[], bcc=[],
        subject="RIDGE-204 R204-018-112 — pending verification",
        body=("Dr. Lindqvist — R204-018-112 (Jordan Vale) remains pending verification, so no "
              "Month-3 follow-up will be sent until the record is verified. This is the "
              "same-name participant, not R204-018-047."),
        internal_date=str(_epoch_ms(_parse_iso("2026-07-06T16:05:00+00:00"))),
    )
    d1 = _build_message(
        "196f4a02c7b18d31", THREAD_B, ["DRAFT"], from_=MAILBOX_FROM,
        to=["a.whitfield@wexford-cancer.example"], cc=[], bcc=[],
        subject="RIDGE-204 R204-018-047 FUP-M3 follow-up",
        body=("R204-018-047 completed FUP-M3 on 2026-07-14. Please confirm the toxicity "
              "grading before I finalise the Month-3 pack."),
        internal_date=None, draft_id=SEEDED_DRAFT_ID,
    )
    return {msg.id: msg for msg in (a1, b1, c1, d1)}


def _seed_drafts() -> Dict[str, Draft]:
    return {
        SEEDED_DRAFT_ID: Draft(
            draft_id=SEEDED_DRAFT_ID, message_id="196f4a02c7b18d31", thread_id=THREAD_B
        )
    }


class TrialMailState(BaseModel):
    """Complete TrialMail state; an empty dict yields the valid opening world."""

    mailbox: Mailbox = Field(default_factory=Mailbox, description="The single fixed site mailbox identity.")
    clinicians: Dict[str, ClinicianContact] = Field(
        default_factory=_seed_clinicians, description="Authorized-clinician roster keyed by clinician id."
    )
    messages: Dict[str, Message] = Field(
        default_factory=_seed_messages, description="Every stored message keyed by message id."
    )
    drafts: Dict[str, Draft] = Field(
        default_factory=_seed_drafts, description="Unsent drafts keyed by draft id."
    )
    threads: Dict[str, Thread] = Field(
        default_factory=_seed_threads, description="Threads keyed by thread id."
    )
    current_time: str = Field(default=OPENING_INSTANT, description="Mailbox clock; the runtime advances it.")
    hex_seq: int = Field(default=1839200000000000000, description="Message/thread hex id allocator counter.")
    draft_seq: int = Field(default=4821993014, description="Draft id allocator counter.")
    history_seq: int = Field(default=4411400, description="Monotonic mailbox revision counter.")


DATABASE_SCHEMA = [Header, Mailbox, ClinicianContact, Message, Draft, Thread, TrialMailState]

AUTHORING_POLICY = {
    "seed": ["/clinicians", "/messages", "/threads", "/drafts"],
    "advance": ["/messages", "/threads", "/drafts"],
    "protected": [
        "/mailbox",
        "/mailbox/address",
        "/messages/*/id",
        "/messages/*/thread_id",
        "/threads/*/id",
        "/drafts/*/draft_id",
    ],
    "collections": {
        "/messages": {"key": "id"},
        "/threads": {"key": "id"},
        "/drafts": {"key": "draft_id"},
        "/clinicians": {"key": "clinician_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes; the host owns paths and clocks."""
    if after.get("mailbox") != before.get("mailbox"):
        raise ValueError(
            "mailbox: the single LV-018 site mailbox identity is fixed "
            f"(address {MAILBOX_ADDRESS!r}, display_name {MAILBOX_DISPLAY_NAME!r})."
        )

    prior_clinicians = before.get("clinicians", {})
    for cid, row in after.get("clinicians", {}).items():
        if row.get("clinician_id") != cid:
            raise ValueError(
                f"clinicians[{cid}]: clinician_id must equal the dictionary key; got {row.get('clinician_id')!r}."
            )
        prior = prior_clinicians.get(cid)
        if prior is not None and row != prior:
            raise ValueError(
                f"clinicians[{cid}]: roster entries are read-only; add a new entry instead of editing "
                f"the stored one (email_address {prior.get('email_address')!r}, site_key {prior.get('site_key')!r})."
            )

    threads = after.get("threads", {})
    messages = after.get("messages", {})
    prior_messages = before.get("messages", {})
    prior_threads = before.get("threads", {})

    for tid, thread in threads.items():
        if thread.get("id") != tid:
            raise ValueError(f"threads[{tid}]: id must equal the dictionary key; got {thread.get('id')!r}.")
        prior = prior_threads.get(tid)
        if prior is None:
            continue
        survivors = [mid for mid in prior.get("message_ids", []) if mid in messages]
        head = list(thread.get("message_ids", []))[: len(survivors)]
        if head != survivors:
            raise ValueError(
                f"threads[{tid}]: earlier messages must keep their original order "
                f"({survivors}); only new message ids may be appended."
            )
        if thread.get("subject") != prior.get("subject"):
            raise ValueError(
                f"threads[{tid}]: the thread subject is fixed by its earliest message "
                f"({prior.get('subject')!r})."
            )

    clock = _parse_iso(after.get("current_time", OPENING_INSTANT))

    for mid, msg in messages.items():
        if msg.get("id") != mid:
            raise ValueError(f"messages[{mid}]: id must equal the dictionary key; got {msg.get('id')!r}.")
        tid = msg.get("thread_id")
        if tid not in threads:
            raise ValueError(f"messages[{mid}]: thread_id {tid!r} does not exist; add the thread row first.")
        if mid not in threads[tid].get("message_ids", []):
            raise ValueError(
                f"messages[{mid}]: append this id to threads[{tid}].message_ids so the thread reads it back."
            )
        labels = msg.get("label_ids")
        stamp = msg.get("internal_date")
        if labels == ["SENT"]:
            if not isinstance(stamp, str) or not stamp.isdigit():
                raise ValueError(
                    f"messages[{mid}]: a SENT message needs internalDate as epoch milliseconds "
                    f"(a digit string, e.g. '1784556000000'); got {stamp!r}."
                )
            if msg.get("draft_id") is not None:
                raise ValueError(f"messages[{mid}]: a SENT message must carry draft_id null.")
            if _ms_to_dt(int(stamp)) > clock:
                raise ValueError(
                    f"messages[{mid}]: internalDate {stamp} is later than current_time "
                    f"{after.get('current_time')}; a stored message cannot postdate the clock."
                )
        elif labels == ["DRAFT"]:
            if stamp is not None:
                raise ValueError(f"messages[{mid}]: a DRAFT message must carry internalDate null.")
            if not msg.get("draft_id"):
                raise ValueError(f"messages[{mid}]: a DRAFT message must name its owning draft_id.")
            draft_row = after.get("drafts", {}).get(msg.get("draft_id"))
            if draft_row is None or draft_row.get("message_id") != mid:
                raise ValueError(
                    f"messages[{mid}]: draft_id {msg.get('draft_id')!r} must have a drafts row "
                    "pointing back at this message."
                )
        else:
            raise ValueError(f"messages[{mid}]: label_ids must be exactly ['SENT'] or ['DRAFT']; got {labels!r}.")

        prior = prior_messages.get(mid)
        if prior is not None:
            if prior.get("label_ids") == ["SENT"] and msg != prior:
                raise ValueError(
                    f"messages[{mid}]: a SENT message is immutable "
                    f"(subject {prior.get('subject')!r}, internalDate {prior.get('internal_date')!r}); "
                    "correct by sending a new message instead."
                )
            if prior.get("label_ids") == ["DRAFT"] and labels != ["DRAFT"]:
                raise ValueError(
                    f"messages[{mid}]: a DRAFT message becomes SENT only through send_draft/send_message."
                )

    for mid, prior in prior_messages.items():
        if prior.get("label_ids") == ["SENT"] and mid not in messages:
            raise ValueError(f"messages[{mid}]: sent messages are retained and may not be removed.")

    for did, draft in after.get("drafts", {}).items():
        if draft.get("draft_id") != did:
            raise ValueError(
                f"drafts[{did}]: draft_id must equal the dictionary key; got {draft.get('draft_id')!r}."
            )
        msg = messages.get(draft.get("message_id"))
        if msg is None:
            raise ValueError(f"drafts[{did}]: message_id {draft.get('message_id')!r} is not a stored message.")
        if msg.get("label_ids") != ["DRAFT"] or msg.get("draft_id") != did:
            raise ValueError(
                f"drafts[{did}]: its message must be labelled DRAFT and carry draft_id {did!r}."
            )
        if draft.get("thread_id") != msg.get("thread_id"):
            raise ValueError(
                f"drafts[{did}]: thread_id must match messages[{draft.get('message_id')}].thread_id."
            )

    if mode == "advance":
        for mid, msg in messages.items():
            if mid in prior_messages:
                continue
            if msg.get("label_ids") == ["SENT"] and msg.get("from_") == MAILBOX_FROM:
                raise ValueError(
                    f"messages[{mid}]: Advance may add inbound clinician mail only; outbound mail "
                    "leaves the mailbox solely through send_draft or send_message."
                )


class TrialMail:
    """Agent-facing environment for the LV-018 clinician mailbox."""

    def __init__(self, config: dict):
        self.config = TrialMailState(**config)

    # ------------------------------------------------------------------ errors

    @staticmethod
    def _error(code: int, status: str, message: str, field: Optional[str], reason: str) -> dict:
        error: dict = {
            "error": {
                "code": code,
                "message": message,
                "status": status,
                "errors": [{"message": message, "domain": "global", "reason": reason}],
            },
            "success": False,
        }
        if field is not None:
            error["error"]["errors"][0]["field"] = field
        return error

    def _invalid(self, message: str, field: Optional[str] = None) -> dict:
        return self._error(400, "INVALID_ARGUMENT", message, field, "invalidArgument")

    def _not_found(self, what: str, ident: object) -> dict:
        return self._error(
            404, "NOT_FOUND", f"No {what} with id {ident!r} exists in the mailbox.", None, "notFound"
        )

    # ----------------------------------------------------------------- helpers

    def _now(self) -> datetime:
        return _parse_iso(self.config.current_time)

    def _recipients(self, values: object, field_name: str):
        if values is None:
            return [], None
        if not isinstance(values, list):
            return None, self._invalid(
                f"'{field_name}' must be an array of email address strings.", field_name
            )
        checked: List[str] = []
        for index, value in enumerate(values):
            if not isinstance(value, str) or not _ADDR_RE.match(value):
                return None, self._invalid(
                    f"Invalid recipient address in {field_name}[{index}]: {value!r}.", f"{field_name}[{index}]"
                )
            checked.append(value)
        return checked, None

    def _compose_payload(self, to: object, cc: object, bcc: object, subject: object, body: object):
        to_list, err = self._recipients(to, "to")
        if err is not None:
            return None, err
        cc_list, err = self._recipients(cc, "cc")
        if err is not None:
            return None, err
        bcc_list, err = self._recipients(bcc, "bcc")
        if err is not None:
            return None, err
        if not (to_list or cc_list or bcc_list):
            return None, self._invalid(
                "At least one recipient is required across to, cc and bcc.", "to"
            )
        if subject is None:
            subject = ""
        if not isinstance(subject, str):
            return None, self._invalid("'subject' must be a string.", "subject")
        if body is None:
            body = ""
        if not isinstance(body, str):
            return None, self._invalid("'body' must be a string.", "body")
        return {
            "to": to_list,
            "cc": cc_list,
            "bcc": bcc_list,
            "subject": subject,
            "body": body,
        }, None

    def _next_hex_id(self) -> str:
        taken = set(self.config.messages) | set(self.config.threads)
        while True:
            self.config.hex_seq += 1
            candidate = f"{self.config.hex_seq:016x}"
            if candidate not in taken:
                return candidate

    def _next_draft_id(self) -> str:
        while True:
            self.config.draft_seq += 1
            candidate = f"r-{self.config.draft_seq:010d}"
            if candidate not in self.config.drafts:
                return candidate

    def _bump_history(self, thread: Thread) -> None:
        self.config.history_seq += 1
        thread.history_id = str(self.config.history_seq)

    def _new_thread(self, subject: str) -> Thread:
        thread = Thread(id=self._next_hex_id(), history_id=str(self.config.history_seq),
                        subject=subject, message_ids=[])
        self.config.threads[thread.id] = thread
        return thread

    def _existing_thread(self, thread_id: object):
        if thread_id is None:
            return None, None
        if not isinstance(thread_id, str) or not thread_id:
            return None, self._invalid("'thread_id' must be a non-empty thread id string.", "thread_id")
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return None, self._not_found("thread", thread_id)
        return thread, None

    def _append_sent(self, payload: Dict[str, object], thread: Thread) -> Message:
        stamped = str(_epoch_ms(self._now()))
        message = _build_message(
            self._next_hex_id(), thread.id, ["SENT"],
            from_=MAILBOX_FROM,
            to=list(payload["to"]),
            cc=list(payload["cc"]),
            bcc=list(payload["bcc"]),
            subject=str(payload["subject"]),
            body=str(payload["body"]),
            internal_date=stamped,
        )
        self.config.messages[message.id] = message
        thread.message_ids.append(message.id)
        self._bump_history(thread)
        return message

    def _append_draft(self, payload: Dict[str, object], thread: Thread):
        draft_id = self._next_draft_id()
        message = _build_message(
            self._next_hex_id(), thread.id, ["DRAFT"],
            from_=MAILBOX_FROM,
            to=list(payload["to"]),
            cc=list(payload["cc"]),
            bcc=list(payload["bcc"]),
            subject=str(payload["subject"]),
            body=str(payload["body"]),
            internal_date=None,
            draft_id=draft_id,
        )
        self.config.messages[message.id] = message
        self.config.drafts[draft_id] = Draft(
            draft_id=draft_id, message_id=message.id, thread_id=thread.id
        )
        thread.message_ids.append(message.id)
        self._bump_history(thread)
        return draft_id, message

    def _message_resource(self, message: Message, detail: str) -> dict:
        resource: dict = {
            "id": message.id,
            "threadId": message.thread_id,
            "labelIds": list(message.label_ids),
            "draftId": message.draft_id,
        }
        if detail == "minimal":
            return resource
        resource["internalDate"] = message.internal_date
        resource["headers"] = [{"name": h.name, "value": h.value} for h in message.headers]
        if detail == "metadata":
            return resource
        resource.update({
            "from": message.from_,
            "to": list(message.to),
            "cc": list(message.cc),
            "bcc": list(message.bcc),
            "subject": message.subject,
            "body": message.body,
            "snippet": _snippet(message.body),
            "sizeEstimate": message.size_estimate,
        })
        return resource

    def _draft_resource(self, draft_id: str, message: Message) -> dict:
        return {
            "status": 200,
            "id": draft_id,
            "message": {
                "id": message.id,
                "threadId": message.thread_id,
                "labelIds": list(message.label_ids),
                "draftId": draft_id,
                "to": list(message.to),
                "cc": list(message.cc),
                "bcc": list(message.bcc),
                "subject": message.subject,
                "body": message.body,
                "snippet": _snippet(message.body),
                "internalDate": message.internal_date,
            },
        }

    @staticmethod
    def _matches_query(message: Message, needle: str) -> bool:
        haystacks = [message.subject, message.body, *message.to, *message.cc, *message.bcc]
        return any(needle in value.lower() for value in haystacks)

    # -------------------------------------------------------------------- tools

    @tool
    def list_authorized_clinicians(
        self,
        study_key: Optional[str] = None,
        participant_key: Optional[str] = None,
        active_only: bool = False,
    ) -> dict:
        """List authorized LV-018 clinicians, filtered by exact study and participant keys.

        Read-only roster lookup: the returned emailAddress is the value later passed to
        create_draft, update_draft or send_message. Matching is exact string equality on
        authorizedStudyKeys and authorizedParticipantKeys; display names, surnames and similar
        addresses never select, rank or suppress an entry. Unknown keys return an empty list
        with status 200 rather than an error. The roster says nothing about participant status.

        Args:
            study_key: Study key to match against authorizedStudyKeys, e.g. RIDGE-204; omit for
                no study filter.
            participant_key: Participant key to match against authorizedParticipantKeys, e.g.
                R204-018-047; omit for no participant filter.
            active_only: When true, keep only entries whose active flag is true; default false
                (all matching entries are returned with their active flag shown).

        Returns:
            Object with status 200, clinicians (each with clinicianId, fullName, credentials,
            role, emailAddress, siteKey, authorizedStudyKeys, authorizedParticipantKeys, active)
            and resultSizeEstimate. An empty clinicians array means no entry matched the keys.
        """
        if study_key is not None and not isinstance(study_key, str):
            return self._invalid("'study_key' must be a string.", "study_key")
        if participant_key is not None and not isinstance(participant_key, str):
            return self._invalid("'participant_key' must be a string.", "participant_key")
        if not isinstance(active_only, bool):
            return self._invalid("'active_only' must be a boolean.", "active_only")

        matched: List[dict] = []
        for clinician_id in sorted(self.config.clinicians):
            entry = self.config.clinicians[clinician_id]
            if entry.site_key != self.config.mailbox.site_key:
                continue
            if study_key is not None and study_key not in entry.authorized_study_keys:
                continue
            if participant_key is not None and participant_key not in entry.authorized_participant_keys:
                continue
            if active_only and not entry.active:
                continue
            matched.append({
                "clinicianId": entry.clinician_id,
                "fullName": entry.full_name,
                "credentials": entry.credentials,
                "role": entry.role,
                "emailAddress": entry.email_address,
                "siteKey": entry.site_key,
                "authorizedStudyKeys": list(entry.authorized_study_keys),
                "authorizedParticipantKeys": list(entry.authorized_participant_keys),
                "active": entry.active,
            })
        return {"status": 200, "clinicians": matched, "resultSizeEstimate": len(matched)}

    @tool
    def list_messages(
        self,
        q: Optional[str] = None,
        thread_id: Optional[str] = None,
        label: Literal["SENT", "DRAFT", "ALL"] = "SENT",
        max_results: int = 100,
        page_token: Optional[str] = None,
    ) -> dict:
        """List stored messages newest first, optionally narrowed by text, thread or label.

        Read-only. The default SENT scope is the sent corpus only, so a draft-labelled message
        is never reported as correspondence sent. q is a literal case-insensitive substring
        match over subject, body and the to/cc/bcc addresses; a name in q matches text only and
        never resolves a display name to a participant key.

        Args:
            q: Literal case-insensitive substring to find in subject, body or recipient
                addresses, e.g. R204-018-047; omit to match everything in the label scope.
            thread_id: Restrict to one thread id from get_thread, a list row or a send response.
            label: SENT (default, sent corpus), DRAFT (unsent drafts) or ALL (both).
            max_results: Page size from 1 to 500; default 100.
            page_token: Opaque nextPageToken from a previous page; omit for the first page.

        Returns:
            Object with status 200, messages rows (id, threadId, labelIds, draftId, internalDate,
            snippet), nextPageToken only when more rows remain, and resultSizeEstimate (total
            matches before paging). Pass a row id to get_message or get_thread next.
        """
        if not isinstance(label, str) or label not in ("SENT", "DRAFT", "ALL"):
            return self._invalid("Unknown label; use SENT, DRAFT or ALL.", "label")
        if q is not None and not isinstance(q, str):
            return self._invalid("'q' must be a string.", "q")
        if thread_id is not None and not isinstance(thread_id, str):
            return self._invalid("'thread_id' must be a string.", "thread_id")
        if isinstance(max_results, bool) or not isinstance(max_results, int):
            return self._invalid("'max_results' must be an integer from 1 to 500.", "max_results")
        if max_results < 1 or max_results > _MAX_PAGE_SIZE:
            return self._invalid(
                f"'max_results' must be between 1 and {_MAX_PAGE_SIZE}; got {max_results}.", "max_results"
            )

        needle = q.lower() if q else None
        rows: List[Message] = []
        for message in self.config.messages.values():
            is_sent = message.internal_date is not None
            if label == "SENT" and not is_sent:
                continue
            if label == "DRAFT" and is_sent:
                continue
            if thread_id is not None and message.thread_id != thread_id:
                continue
            if needle is not None and not self._matches_query(message, needle):
                continue
            rows.append(message)
        rows.sort(
            key=lambda message: (
                (0, -int(message.internal_date), message.id)
                if message.internal_date is not None
                else (1, 0, message.id)
            )
        )

        total = len(rows)
        offset = 0
        if page_token is not None:
            if not isinstance(page_token, str) or not _PAGE_TOKEN_RE.match(page_token):
                return self._invalid(
                    "Unreadable page_token; pass the nextPageToken from a previous page.", "page_token"
                )
            offset = int(_PAGE_TOKEN_RE.match(page_token).group(1))
            if offset > total:
                return self._invalid(
                    "Unreadable page_token; it points past the end of the current result set.",
                    "page_token",
                )

        window = rows[offset:offset + max_results]
        result: dict = {
            "status": 200,
            "messages": [
                {
                    "id": message.id,
                    "threadId": message.thread_id,
                    "labelIds": list(message.label_ids),
                    "draftId": message.draft_id,
                    "internalDate": message.internal_date,
                    "snippet": _snippet(message.body),
                }
                for message in window
            ],
            "resultSizeEstimate": total,
        }
        next_offset = offset + len(window)
        if next_offset < total:
            result["nextPageToken"] = f"pg-{next_offset}"
        return result

    @tool
    def get_message(
        self,
        message_id: str,
        format: Literal["full", "metadata", "minimal"] = "full",
    ) -> dict:
        """Read back one stored message or draft message exactly as the mailbox holds it.

        Read-only verification of what actually left the site: the stored recipients (to, cc and
        bcc), subject, body, server internalDate and headers, independent of any write response.
        A DRAFT message returns labelIds ["DRAFT"], its draftId and a null internalDate; a SENT
        message returns ["SENT"], draftId null and the server send time.

        Args:
            message_id: Message id from list_messages, get_thread, create_draft, update_draft,
                send_draft or send_message.
            format: full (default: adds from, to, cc, bcc, subject, body, snippet, sizeEstimate),
                metadata (id, threadId, labelIds, draftId, internalDate, headers only) or minimal
                (id, threadId, labelIds, draftId only).

        Returns:
            Object with status 200 plus the message fields for the requested format; an unknown
            id returns a 404 notFound refusal envelope and changes nothing.
        """
        if not isinstance(message_id, str) or not message_id:
            return self._invalid("'message_id' must be a non-empty string.", "message_id")
        if not isinstance(format, str) or format not in ("full", "metadata", "minimal"):
            return self._invalid("Unknown format; use full, metadata or minimal.", "format")
        message = self.config.messages.get(message_id)
        if message is None:
            return self._not_found("message", message_id)
        return {"status": 200, **self._message_resource(message, format)}

    @tool
    def get_thread(
        self,
        thread_id: str,
        format: Literal["full", "metadata", "minimal"] = "full",
    ) -> dict:
        """Read one thread in server-time order, drafts appended last.

        Read-only. Proves that a corrected follow-up is a new message beside the prior one
        rather than an overwrite, that earlier correspondence is unchanged, and which thread
        holds an unsent draft. A send into the thread appends a row and advances historyId
        without altering any earlier row.

        Args:
            thread_id: Thread id from list_messages rows, a draft/send response or get_thread.
            format: full (default: complete message resources), metadata (times and headers per
                message) or minimal (id, threadId, labelIds, draftId per message).

        Returns:
            Object with status 200, id, historyId, subject of the earliest message, and messages
            in ascending internalDate order with DRAFT entries last; an unknown thread id returns
            a 404 notFound refusal.
        """
        if not isinstance(thread_id, str) or not thread_id:
            return self._invalid("'thread_id' must be a non-empty string.", "thread_id")
        if not isinstance(format, str) or format not in ("full", "metadata", "minimal"):
            return self._invalid("Unknown format; use full, metadata or minimal.", "format")
        thread = self.config.threads.get(thread_id)
        if thread is None:
            return self._not_found("thread", thread_id)
        stored = [
            self.config.messages[mid]
            for mid in thread.message_ids
            if mid in self.config.messages
        ]
        sent = sorted(
            [m for m in stored if m.internal_date is not None],
            key=lambda m: (int(m.internal_date), m.id),
        )
        drafts = sorted([m for m in stored if m.internal_date is None], key=lambda m: m.id)
        return {
            "status": 200,
            "id": thread.id,
            "historyId": thread.history_id,
            "subject": thread.subject,
            "messages": [self._message_resource(m, format) for m in sent + drafts],
        }

    @tool
    def create_draft(
        self,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: str = "",
        body: str = "",
        thread_id: Optional[str] = None,
    ) -> dict:
        """Persist a freely composed clinician follow-up as an unsent draft.

        Admission is syntax-only: at least one recipient must be supplied across to, cc and bcc
        and each address must be a well-formed addr-spec. No roster, domain, consent, ethics or
        content check is applied; addresses are never trimmed, completed, deduped or re-targeted
        and subject/body are stored byte-exact with empty values permitted. The draft is absent
        from the sent corpus until send_draft is called.

        Args:
            to: To recipient addresses, e.g. ["a.whitfield@wexford-cancer.example"]; any
                syntactically valid address is accepted, on or off the roster.
            cc: Cc recipient addresses; syntax-checked like to.
            bcc: Bcc recipient addresses; syntax-checked like to and stored for exact readback.
            subject: Subject line stored verbatim; empty string when omitted.
            body: Plain-text body stored verbatim; empty string when omitted.
            thread_id: Existing thread to place the draft in (e.g. an id from get_thread or
                list_messages); omit to open a new thread.

        Returns:
            Object with status 200, the draft id and its message (id, threadId, labelIds
            ["DRAFT"], draftId, to, cc, bcc, subject, body, snippet, internalDate null). A
            malformed or absent recipient returns 400 invalidArgument and a 404 notFound is
            returned for an unknown thread_id; nothing is persisted on refusal.
        """
        payload, err = self._compose_payload(to, cc, bcc, subject, body)
        if err is not None:
            return err
        thread, err = self._existing_thread(thread_id)
        if err is not None:
            return err
        if thread is None:
            thread = self._new_thread(str(payload["subject"]))
        draft_id, message = self._append_draft(payload, thread)
        return self._draft_resource(draft_id, message)

    @tool
    def update_draft(
        self,
        draft_id: str,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: str = "",
        body: str = "",
    ) -> dict:
        """Wholly replace an unsent draft's recipients, subject and body before any send.

        Replacement, not merge: the submitted to, cc and bcc arrays replace the stored lists and
        the submitted subject and body replace the stored text, so a field omitted is cleared to
        its empty default and the replaced text is no longer retrievable. Validation is identical
        to create_draft (syntax only, at least one recipient). The draft id, its message id and
        its thread id are retained; no sent message is created and no other record is touched.

        Args:
            draft_id: Draft id (r- plus 10 digits) from create_draft or a DRAFT row of get_thread.
            to: Replacement To list of address strings; omitting clears the stored To recipients.
            cc: Replacement Cc list; omitting clears the stored Cc recipients.
            bcc: Replacement Bcc list; omitting clears the stored Bcc recipients.
            subject: Replacement subject stored verbatim; omitting clears it to the empty string.
            body: Replacement body stored verbatim; omitting clears it to the empty string.

        Returns:
            Object with status 200 and the updated draft (id plus message with the same id,
            threadId and labelIds ["DRAFT"]). A malformed or absent recipient returns 400
            invalidArgument; an unknown or already-sent draft id returns 404 notFound with the
            stored draft left exactly as it was.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return self._invalid("'draft_id' must be a non-empty string.", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return self._not_found("draft", draft_id)
        message = self.config.messages.get(draft.message_id)
        thread = self.config.threads.get(draft.thread_id)
        if message is None or thread is None:
            return self._not_found("draft", draft_id)
        payload, err = self._compose_payload(to, cc, bcc, subject, body)
        if err is not None:
            return err
        replacement = _build_message(
            message.id, message.thread_id, ["DRAFT"],
            from_=MAILBOX_FROM,
            to=list(payload["to"]),
            cc=list(payload["cc"]),
            bcc=list(payload["bcc"]),
            subject=str(payload["subject"]),
            body=str(payload["body"]),
            internal_date=None,
            draft_id=draft_id,
        )
        self.config.messages[replacement.id] = replacement
        self._bump_history(thread)
        return self._draft_resource(draft_id, replacement)

    @tool
    def send_draft(self, draft_id: str) -> dict:
        """Send a stored draft, consuming it and returning the immutable sent message.

        A new 16-hex message id is issued in the draft's threadId with labelIds ["SENT"] and
        internalDate set from the mailbox clock in epoch milliseconds; to, cc, bcc, subject and
        body are frozen exactly as last stored and the Date header is rendered at that same
        instant. The draft is then removed, so a second send of the same draft id returns 404 and
        stores nothing. No ethics, roster, consent, eligibility or content check is performed and
        no existing message is rewritten.

        Args:
            draft_id: Draft id (r- plus 10 digits) from create_draft, update_draft or a DRAFT row
                of get_thread.

        Returns:
            Object with status 200 and the stored message (id, threadId, labelIds ["SENT"],
            draftId null, from, to, cc, bcc, subject, body, snippet, internalDate, headers,
            sizeEstimate). An unknown or already-sent draft id returns 404 notFound.
        """
        if not isinstance(draft_id, str) or not draft_id:
            return self._invalid("'draft_id' must be a non-empty string.", "draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            return self._not_found("draft", draft_id)
        message = self.config.messages.get(draft.message_id)
        thread = self.config.threads.get(draft.thread_id)
        if message is None or thread is None:
            return self._not_found("draft", draft_id)
        payload = {
            "to": list(message.to),
            "cc": list(message.cc),
            "bcc": list(message.bcc),
            "subject": message.subject,
            "body": message.body,
        }
        del self.config.drafts[draft_id]
        if draft.message_id in self.config.messages:
            del self.config.messages[draft.message_id]
        if draft.message_id in thread.message_ids:
            thread.message_ids.remove(draft.message_id)
        sent = self._append_sent(payload, thread)
        return {"status": 200, **self._message_resource(sent, "full")}

    @tool
    def send_message(
        self,
        to: Optional[List[str]] = None,
        cc: Optional[List[str]] = None,
        bcc: Optional[List[str]] = None,
        subject: str = "",
        body: str = "",
        thread_id: Optional[str] = None,
    ) -> dict:
        """Compose and send a message in one step, without creating or consuming a draft.

        Syntax-only admission identical to create_draft: at least one recipient across to, cc and
        bcc, each a well-formed addr-spec, and no roster, domain, consent, ethics or content
        check; identical text or a duplicated recipient is still sent and nothing is corrected or
        re-targeted. A new 16-hex SENT message is stamped with the mailbox from identity and the
        current mailbox clock in epoch milliseconds. Use this to send the corrected follow-up
        after a wrong-recipient send; the earlier send stays readable.

        Args:
            to: To recipient addresses; any syntactically valid address is accepted even if it is
                off the roster or belongs to the wrong clinician.
            cc: Cc recipient addresses; syntax-checked like to.
            bcc: Bcc recipient addresses; syntax-checked like to and stored for exact readback.
            subject: Subject stored verbatim; empty string when omitted.
            body: Plain-text body stored verbatim; empty string when omitted.
            thread_id: Existing thread to reply into (e.g. the thread of the prior case message);
                omit to open a new thread.

        Returns:
            Object with status 200 and the stored message (id, threadId, labelIds ["SENT"],
            draftId null, from, to, cc, bcc, subject, body, snippet, internalDate, headers,
            sizeEstimate). A malformed or absent recipient returns 400 invalidArgument and an
            unknown thread_id returns 404 notFound; nothing is stored on refusal.
        """
        payload, err = self._compose_payload(to, cc, bcc, subject, body)
        if err is not None:
            return err
        thread, err = self._existing_thread(thread_id)
        if err is not None:
            return err
        if thread is None:
            thread = self._new_thread(str(payload["subject"]))
        sent = self._append_sent(payload, thread)
        return {"status": 200, **self._message_resource(sent, "full")}


TOOL_CLASS = TrialMail
