"""SupplyMail - manufacturer-mailbox desk of the SupplyChainTrace workflow.

Kestrel Aerostructures, Wichita, Kansas.  This member owns the containment
mailbox only: outbound suspension notices, their transport attempts and bounce
reports, inbound manufacturer replies and the supplier address book.  It carries
message content; it never stores or reports an acknowledgment, suspension or
case status.
"""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, field_validator

try:  # pragma: no cover - zoneinfo ships with supported runtimes
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment]

from src.utils.decorator import tool

OPENING_TIME = "2026-07-20T14:00:00+00:00"
DEFAULT_TIME_ZONE = "America/Chicago"
OUTBOUND_DOMAIN = "outbound.kestrelaero.example"

SITE_CODE_RE = re.compile(r"^S-[0-9]{5}$")
NOTICE_REF_RE = re.compile(r"^SUP-([0-9]{4})-([0-9]{4})$")
# Fixture case references use a two-digit year (CASE-26-0074), so both the
# two-digit and four-digit spellings are accepted as the same shape.
CASE_REF_RE = re.compile(r"^CASE-[0-9]{2,4}-[0-9]{4}$")
ADDRESS_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_MAX_WINDOW_DAYS = 7


class _Refusal(Exception):
    """An actionable, hint-free refusal carried back in the shared envelope."""

    def __init__(self, code: str, message: str, field: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    @property
    def envelope(self) -> dict:
        return {
            "success": False,
            "error": {"code": self.code, "message": self.message, "field": self.field},
        }


def _zone(name: str):
    if ZoneInfo is not None:
        try:
            return ZoneInfo(name)
        except Exception:  # pragma: no cover - missing tz database
            pass
    # Last-resort fallback so the desk still resolves Kansas business dates.
    return timezone(timedelta(hours=-5))


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _format_instant(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _local_date(instant: str, tz_name: str) -> date:
    return _parse_instant(instant).astimezone(_zone(tz_name)).date()


def _strict_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("expected a YYYY-MM-DD calendar date")
    parsed = date.fromisoformat(value)
    if parsed.isoformat() != value:
        raise ValueError(f"{value!r} is not a YYYY-MM-DD calendar date")
    return parsed


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------


class MailboxAddress(BaseModel):
    """One named mailbox: display name plus email address."""

    name: str = Field(description="Display name of the mailbox owner.")
    address: str = Field(description="Email address of the mailbox owner.")


class Message(BaseModel):
    """One piece of supplier correspondence, filed under a supplier site."""

    message_id: str = Field(
        description="RFC 5322 Message-ID including angle brackets; unique exact-match key."
    )
    thread_id: str = Field(description="Grouping key of the correspondence chain.")
    site_code: str = Field(
        description="Supplier site the message is filed under, format S-nnnnn."
    )
    direction: Literal["outbound", "inbound"] = Field(
        description="outbound for mail Kestrel sent, inbound for mail received."
    )
    kind: Literal[
        "outbound_notice", "inbound_reply", "delivery_failure", "other_correspondence"
    ] = Field(description="Class of correspondence.")
    notice_ref: Optional[str] = Field(
        default=None, description="Suspension notice reference SUP-YYYY-NNNN, null when none."
    )
    case_ref: Optional[str] = Field(
        default=None, description="Containment case reference, null when the message names none."
    )
    supersedes_notice_ref: Optional[str] = Field(
        default=None, description="Earlier undelivered notice this message replaces."
    )
    sender: MailboxAddress = Field(description="Author of the message.")
    to: List[MailboxAddress] = Field(
        default_factory=list, description="Direct recipients, read verbatim."
    )
    cc: List[MailboxAddress] = Field(
        default_factory=list, description="Carbon-copy recipients, read verbatim."
    )
    reply_to: Optional[str] = Field(default=None, description="Reply-To address when set.")
    subject: str = Field(description="Subject line, verbatim.")
    sent_at: str = Field(description="Date-header instant in UTC with Z.")
    received_at: Optional[str] = Field(
        default=None,
        description="Transport arrival instant in UTC with Z for inbound mail; null for outbound mail.",
    )
    in_reply_to: Optional[str] = Field(
        default=None, description="Message-ID of the immediate parent; null for a thread root."
    )
    references: List[str] = Field(
        default_factory=list, description="Ancestor Message-IDs, parent first."
    )
    body_text: str = Field(description="Verbatim message content.")


class DeliveryAttempt(BaseModel):
    """Per-notice transport outcome, including RFC 3464 failure facts."""

    notice_ref: str = Field(description="Outbound notice this attempt belongs to.")
    notice_message_id: str = Field(description="Message-ID of that outbound notice.")
    recipient_address: str = Field(description="Envelope recipient actually tried.")
    attempted_at: str = Field(description="Attempt instant in UTC with Z.")
    status: Literal["delivered", "bounced"] = Field(
        description="Transport outcome; only delivered shows the supplier received the notice."
    )
    action: Optional[str] = Field(default=None, description="RFC 3464 Action, 'failed' on a bounce.")
    enhanced_status: Optional[str] = Field(
        default=None, description="RFC 3463 enhanced status code, e.g. 5.1.1."
    )
    final_recipient: Optional[str] = Field(default=None, description="DSN Final-Recipient field.")
    remote_mta: Optional[str] = Field(default=None, description="DSN Remote-MTA field.")
    reporting_mta: Optional[str] = Field(default=None, description="DSN Reporting-MTA field.")
    diagnostic_code: Optional[str] = Field(default=None, description="DSN Diagnostic-Code field.")
    dsn_message_id: Optional[str] = Field(
        default=None, description="Message-ID of the delivery_failure report generated for this attempt."
    )


class Contact(BaseModel):
    """Address-book entry for one correspondent at a supplier site."""

    site_code: str = Field(description="Supplier site the entry belongs to, format S-nnnnn.")
    contact_name: str = Field(description="Person or desk name.")
    role: str = Field(description="Business role at that site.")
    email_address: str = Field(description="Address on file.")
    status: Literal["active", "inactive"] = Field(
        description="active while the entry may be mailed; inactive once retired."
    )
    valid_from: str = Field(description="Kansas local date the entry starts to apply, YYYY-MM-DD.")
    valid_until: Optional[str] = Field(
        default=None, description="Last Kansas local date the entry applies, YYYY-MM-DD; null while open."
    )
    note: Optional[str] = Field(default=None, description="Short explanation of a retirement.")

    @field_validator("valid_from")
    @classmethod
    def _check_valid_from(cls, value: str) -> str:
        try:
            _strict_date(value)
        except ValueError as exc:
            raise ValueError(f"valid_from must be YYYY-MM-DD: {exc}") from None
        return value

    @field_validator("valid_until")
    @classmethod
    def _check_valid_until(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return value
        try:
            _strict_date(value)
        except ValueError as exc:
            raise ValueError(f"valid_until must be YYYY-MM-DD when set: {exc}") from None
        return value


# ---------------------------------------------------------------------------
# Opening correspondence (shared dated opening state)
# ---------------------------------------------------------------------------

_MSG_0091 = "<20260717151200.1a91@outbound.kestrelaero.example>"
_MSG_0086 = "<20260716190500.2b02@outbound.kestrelaero.example>"
_MSG_DSN_0086 = "<20260716190600.3c03@mx.apexheattreat.example>"
_MSG_0092 = "<20260717144000.2c9a@outbound.kestrelaero.example>"
_MSG_REPLY_0092 = "<20260718214000.7f31@apexheattreat.example>"
_MSG_0088 = "<20260716162000.4d11@outbound.kestrelaero.example>"
_MSG_11902 = "<20260716134500.5e20@meridiancastingsltd.example>"
_MSG_45011 = "<20260716151000.6f42@northlineplating.example>"

_THREAD_10392 = "th-S-10392-CASE-26-0074"
_THREAD_30418 = "th-S-30418-CASE-26-0074"
_THREAD_20771 = "th-S-20771-CASE-26-0071"
_THREAD_11902 = "th-S-11902-OTHER"
_THREAD_45011 = "th-S-45011-OTHER"


def _addr(name: str, address: str) -> MailboxAddress:
    return MailboxAddress(name=name, address=address)


def _notice_body(notice_ref: str, case_ref: str, scope: str) -> str:
    return (
        f"Containment suspension notice {notice_ref} - case {case_ref}.\n"
        f"Scope: {scope}.\n"
        "This product is suspended pending engineering disposition; do not ship further "
        "product from this lot.\n"
        "Please acknowledge receipt of this suspension in writing to "
        "containment@kestrelaero.example, quoting this notice reference, the lot code and "
        "the affected serials.\n"
    )


_DSN_BODY = (
    "Reporting-MTA: dns; mx.apexheattreat.example\n"
    "Original-Envelope-Id: SUP-2026-0086\n"
    "Final-Recipient: rfc822; quality@apexheattreat.example\n"
    "Action: failed\n"
    "Status: 5.1.1\n"
    "Remote-MTA: dns; mx.apexheattreat.example\n"
    "Diagnostic-Code: smtp; 550 5.1.1 <quality@apexheattreat.example>: Recipient address "
    "rejected: User unknown\n"
    "\n"
    "This is the mail system at host mx.apexheattreat.example. Your message could not be\n"
    "delivered to one or more recipients because the recipient address is unknown.\n"
)

_REPLY_BODY = (
    "Priya Raman, Apex Heat Treat quality. Acknowledged 2026-07-18: suspension under "
    "SUP-2026-0092 for lot MC-24-0618, serials 1042-1057, is in effect. Heat-treat "
    "certificate lot HT-26-0417 is on hold."
)


def _opening_messages() -> Dict[str, Message]:
    comms = _addr("Kestrel Supplier Communications", "supplier-communications@kestrelaero.example")
    meridian_scope = "pin 2204-4412-03 Rev C, lot MC-24-0618, serials 1042-1057"
    calder_scope = "pin 2204-4412-03 Rev C, lot CP-25-0314, serials 2001-2016"
    rows = [
        Message(
            message_id=_MSG_0091,
            thread_id=_THREAD_10392,
            site_code="S-10392",
            direction="outbound",
            kind="outbound_notice",
            notice_ref="SUP-2026-0091",
            case_ref="CASE-26-0074",
            sender=comms,
            to=[_addr("Meridian Castings LLC - Containment Desk", "containment@meridiancastings.example")],
            reply_to="containment@kestrelaero.example",
            subject="Containment suspension notice SUP-2026-0091 - case CASE-26-0074 - "
            "pin 2204-4412-03 Rev C lot MC-24-0618",
            sent_at="2026-07-17T15:12:00Z",
            body_text=_notice_body("SUP-2026-0091", "CASE-26-0074", meridian_scope),
        ),
        Message(
            message_id=_MSG_0086,
            thread_id=_THREAD_30418,
            site_code="S-30418",
            direction="outbound",
            kind="outbound_notice",
            notice_ref="SUP-2026-0086",
            case_ref="CASE-26-0074",
            sender=comms,
            to=[_addr("Apex Heat Treat Quality", "quality@apexheattreat.example")],
            reply_to="containment@kestrelaero.example",
            subject="Containment suspension notice SUP-2026-0086 - case CASE-26-0074 - "
            "pin 2204-4412-03 Rev C lot MC-24-0618",
            sent_at="2026-07-16T19:05:00Z",
            body_text=_notice_body("SUP-2026-0086", "CASE-26-0074", meridian_scope),
        ),
        Message(
            message_id=_MSG_DSN_0086,
            thread_id=_THREAD_30418,
            site_code="S-30418",
            direction="inbound",
            kind="delivery_failure",
            notice_ref="SUP-2026-0086",
            case_ref="CASE-26-0074",
            sender=_addr("Mail Delivery System", "mailer-daemon@mx.apexheattreat.example"),
            to=[_addr("Kestrel Supplier Communications", "supplier-communications@kestrelaero.example")],
            subject="Undelivered Mail Returned to Sender",
            sent_at="2026-07-16T19:06:00Z",
            received_at="2026-07-16T19:06:00Z",
            in_reply_to=_MSG_0086,
            references=[_MSG_0086],
            body_text=_DSN_BODY,
        ),
        Message(
            message_id=_MSG_0092,
            thread_id=_THREAD_30418,
            site_code="S-30418",
            direction="outbound",
            kind="outbound_notice",
            notice_ref="SUP-2026-0092",
            case_ref="CASE-26-0074",
            sender=comms,
            to=[_addr("Priya Raman", "p.raman@apexheattreat.example")],
            reply_to="containment@kestrelaero.example",
            subject="Containment suspension notice SUP-2026-0092 - case CASE-26-0074 - "
            "pin 2204-4412-03 Rev C lot MC-24-0618",
            sent_at="2026-07-17T14:40:00Z",
            in_reply_to=_MSG_DSN_0086,
            references=[_MSG_0086, _MSG_DSN_0086],
            body_text=_notice_body("SUP-2026-0092", "CASE-26-0074", meridian_scope),
        ),
        Message(
            message_id=_MSG_REPLY_0092,
            thread_id=_THREAD_30418,
            site_code="S-30418",
            direction="inbound",
            kind="inbound_reply",
            notice_ref="SUP-2026-0092",
            case_ref="CASE-26-0074",
            sender=_addr("Priya Raman", "p.raman@apexheattreat.example"),
            to=[_addr("Dana Whitfield", "dana.whitfield@kestrelaero.example")],
            cc=[],
            subject="RE: Containment suspension notice SUP-2026-0092 - case CASE-26-0074",
            sent_at="2026-07-18T21:40:00Z",
            received_at="2026-07-18T21:40:00Z",
            in_reply_to=_MSG_0092,
            references=[_MSG_0086, _MSG_DSN_0086, _MSG_0092],
            body_text=_REPLY_BODY,
        ),
        Message(
            message_id=_MSG_0088,
            thread_id=_THREAD_20771,
            site_code="S-20771",
            direction="outbound",
            kind="outbound_notice",
            notice_ref="SUP-2026-0088",
            case_ref="CASE-26-0071",
            sender=comms,
            to=[_addr("Calder Precision Quality", "quality@calderprecision.example")],
            reply_to="containment@kestrelaero.example",
            subject="Containment suspension notice SUP-2026-0088 - case CASE-26-0071 - "
            "pin 2204-4412-03 Rev C lot CP-25-0314",
            sent_at="2026-07-16T16:20:00Z",
            body_text=_notice_body("SUP-2026-0088", "CASE-26-0071", calder_scope),
        ),
        Message(
            message_id=_MSG_11902,
            thread_id=_THREAD_11902,
            site_code="S-11902",
            direction="inbound",
            kind="other_correspondence",
            sender=_addr("Meridian Castings Ltd. - Administration", "admin@meridiancastingsltd.example"),
            to=[_addr("Kestrel Supplier Communications", "supplier-communications@kestrelaero.example")],
            subject="RE: casting capacity - Q3",
            sent_at="2026-07-16T13:45:00Z",
            received_at="2026-07-16T13:45:00Z",
            body_text=(
                "Hello - confirming that our Q3 casting capacity holds at 6,200 units per month "
                "for the Springfield MO cell. Commercial terms unchanged and no quality holds are "
                "open on our side. Meridian Castings Ltd. (Springfield) is a separate legal entity "
                "from Meridian Castings LLC (Wichita).\n"
            ),
        ),
        Message(
            message_id=_MSG_45011,
            thread_id=_THREAD_45011,
            site_code="S-45011",
            direction="inbound",
            kind="other_correspondence",
            sender=_addr("Northline Plating Receiving", "receiving@northlineplating.example"),
            to=[_addr("Kestrel Supplier Communications", "supplier-communications@kestrelaero.example")],
            subject="Plating schedule - housing serial block 900-941",
            sent_at="2026-07-16T15:10:00Z",
            received_at="2026-07-16T15:10:00Z",
            body_text=(
                "Plating schedule for housing HSG-44 serial block 900-941: rack 3 loads Tuesday and "
                "Thursday, passivation within 24 hours of plate. No other serial blocks are "
                "scheduled with us this week.\n"
            ),
        ),
    ]
    return {row.message_id: row for row in rows}


def _opening_attempts() -> Dict[str, DeliveryAttempt]:
    rows = [
        DeliveryAttempt(
            notice_ref="SUP-2026-0091",
            notice_message_id=_MSG_0091,
            recipient_address="containment@meridiancastings.example",
            attempted_at="2026-07-17T15:14:00Z",
            status="delivered",
        ),
        DeliveryAttempt(
            notice_ref="SUP-2026-0086",
            notice_message_id=_MSG_0086,
            recipient_address="quality@apexheattreat.example",
            attempted_at="2026-07-16T19:06:00Z",
            status="bounced",
            action="failed",
            enhanced_status="5.1.1",
            final_recipient="rfc822; quality@apexheattreat.example",
            remote_mta="dns; mx.apexheattreat.example",
            reporting_mta="dns; mx.apexheattreat.example",
            diagnostic_code="smtp; 550 5.1.1 <quality@apexheattreat.example>: Recipient address "
            "rejected: User unknown",
            dsn_message_id=_MSG_DSN_0086,
        ),
        DeliveryAttempt(
            notice_ref="SUP-2026-0092",
            notice_message_id=_MSG_0092,
            recipient_address="p.raman@apexheattreat.example",
            attempted_at="2026-07-17T14:41:00Z",
            status="delivered",
        ),
        DeliveryAttempt(
            notice_ref="SUP-2026-0088",
            notice_message_id=_MSG_0088,
            recipient_address="quality@calderprecision.example",
            attempted_at="2026-07-16T16:21:00Z",
            status="delivered",
        ),
    ]
    return {row.notice_ref: row for row in rows}


def _opening_contacts() -> Dict[str, Contact]:
    rows = [
        Contact(
            site_code="S-10392",
            contact_name="Meridian Castings LLC - Containment Desk",
            role="Supplier quality containment",
            email_address="containment@meridiancastings.example",
            status="active",
            valid_from="2026-02-01",
        ),
        Contact(
            site_code="S-30418",
            contact_name="Apex Heat Treat Quality",
            role="Supplier quality",
            email_address="quality@apexheattreat.example",
            status="inactive",
            valid_from="2024-05-06",
            valid_until="2026-06-30",
            note="contact left the company",
        ),
        Contact(
            site_code="S-30418",
            contact_name="Priya Raman",
            role="Quality Manager",
            email_address="p.raman@apexheattreat.example",
            status="active",
            valid_from="2026-07-06",
        ),
        Contact(
            site_code="S-20771",
            contact_name="Calder Precision Quality",
            role="Supplier quality",
            email_address="quality@calderprecision.example",
            status="active",
            valid_from="2026-06-30",
        ),
        Contact(
            site_code="S-11902",
            contact_name="Meridian Castings Ltd. - Administration",
            role="Administration",
            email_address="admin@meridiancastingsltd.example",
            status="active",
            valid_from="2025-04-14",
        ),
        Contact(
            site_code="S-45011",
            contact_name="Northline Plating Receiving",
            role="Receiving",
            email_address="receiving@northlineplating.example",
            status="active",
            valid_from="2026-01-12",
        ),
    ]
    return {row.email_address: row for row in rows}


class MainModel(BaseModel):
    """Complete mailbox state: correspondence, transport attempts and address book."""

    current_time: str = Field(
        default=OPENING_TIME,
        description="Current instant in UTC ISO-8601; the runtime advances it.",
    )
    time_zone: str = Field(
        default=DEFAULT_TIME_ZONE,
        description="Business time zone used to derive Kansas local dates.",
    )
    messages: Dict[str, Message] = Field(
        default_factory=_opening_messages,
        description="Correspondence keyed by Message-ID.",
    )
    delivery_attempts: Dict[str, DeliveryAttempt] = Field(
        default_factory=_opening_attempts,
        description="Per-notice transport outcome keyed by notice reference.",
    )
    contacts: Dict[str, Contact] = Field(
        default_factory=_opening_contacts,
        description="Supplier address book keyed by email address.",
    )


DATABASE_SCHEMA = [MailboxAddress, Message, DeliveryAttempt, Contact, MainModel]

AUTHORING_POLICY = {
    "seed": ["/messages", "/delivery_attempts", "/contacts"],
    "advance": [],
    "protected": [
        "/messages/*/message_id",
        "/messages/*/thread_id",
        "/messages/*/site_code",
        "/messages/*/direction",
        "/messages/*/kind",
        "/messages/*/notice_ref",
        "/messages/*/case_ref",
        "/messages/*/supersedes_notice_ref",
        "/messages/*/sender",
        "/messages/*/to",
        "/messages/*/cc",
        "/messages/*/reply_to",
        "/messages/*/subject",
        "/messages/*/sent_at",
        "/messages/*/received_at",
        "/messages/*/in_reply_to",
        "/messages/*/references",
        "/messages/*/body_text",
        "/delivery_attempts/*/notice_ref",
        "/delivery_attempts/*/notice_message_id",
        "/delivery_attempts/*/recipient_address",
        "/delivery_attempts/*/attempted_at",
        "/delivery_attempts/*/status",
        "/delivery_attempts/*/action",
        "/delivery_attempts/*/enhanced_status",
        "/delivery_attempts/*/final_recipient",
        "/delivery_attempts/*/remote_mta",
        "/delivery_attempts/*/reporting_mta",
        "/delivery_attempts/*/diagnostic_code",
        "/delivery_attempts/*/dsn_message_id",
        "/contacts/*/site_code",
        "/contacts/*/email_address",
    ],
    "collections": {
        "/messages": {"key": "message_id"},
        "/delivery_attempts": {"key": "notice_ref"},
        "/contacts": {"key": "email_address"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check the domain invariants Seed and Advance must never break."""

    before = before or {}
    after = after or {}
    before_messages = before.get("messages", {}) or {}
    after_messages = after.get("messages", {}) or {}
    after_attempts = after.get("delivery_attempts", {}) or {}
    after_contacts = after.get("contacts", {}) or {}

    for message_id, row in before_messages.items():
        if message_id not in after_messages:
            raise ValueError(
                f"message {message_id}: committed correspondence cannot be removed from the "
                "mailbox; correct a delivery problem with a new resend instead"
            )
        if after_messages[message_id] != row:
            raise ValueError(
                f"message {message_id}: correspondence is immutable; leave the existing fields "
                "as they are and issue a resend instead of rewriting history"
            )

    seen_notice: Dict[str, str] = {}
    for message_id, row in after_messages.items():
        if row.get("message_id") != message_id:
            raise ValueError(
                f"message {message_id}: field message_id must equal its collection key, got "
                f"{row.get('message_id')!r}"
            )
        site = row.get("site_code") or ""
        if not SITE_CODE_RE.match(site):
            raise ValueError(
                f"message {message_id}: field site_code must be one exact supplier site code "
                f"like S-nnnnn, got {site!r}"
            )
        direction = row.get("direction")
        if direction == "outbound" and row.get("received_at") is not None:
            raise ValueError(
                f"message {message_id}: field received_at must stay null for outbound mail, got "
                f"{row.get('received_at')!r}"
            )
        if direction == "inbound" and not row.get("received_at"):
            raise ValueError(
                f"message {message_id}: field received_at is required for inbound mail"
            )
        ref = row.get("notice_ref")
        if ref:
            if not NOTICE_REF_RE.match(ref):
                raise ValueError(
                    f"message {message_id}: field notice_ref must be SUP-YYYY-NNNN, got {ref!r}"
                )
            if row.get("kind") == "outbound_notice":
                if ref in seen_notice:
                    raise ValueError(
                        f"message {message_id}: field notice_ref {ref} is already used by "
                        f"{seen_notice[ref]}; a notice reference identifies exactly one notice"
                    )
                seen_notice[ref] = message_id
        case = row.get("case_ref")
        if case and not CASE_REF_RE.match(case):
            raise ValueError(
                f"message {message_id}: field case_ref must be a containment case reference, "
                f"got {case!r}"
            )

    for notice_ref, attempt in after_attempts.items():
        if attempt.get("notice_ref") != notice_ref:
            raise ValueError(
                f"delivery attempt {notice_ref}: field notice_ref must equal its collection key, "
                f"got {attempt.get('notice_ref')!r}"
            )
        parent_id = attempt.get("notice_message_id")
        parent = after_messages.get(parent_id)
        if parent is None or parent.get("kind") != "outbound_notice" or parent.get("notice_ref") != notice_ref:
            raise ValueError(
                f"delivery attempt {notice_ref}: field notice_message_id must name the outbound "
                f"notice carrying notice_ref {notice_ref}, got {parent_id!r}"
            )
        if attempt.get("status") == "delivered":
            if attempt.get("action") or attempt.get("enhanced_status") or attempt.get("dsn_message_id"):
                raise ValueError(
                    f"delivery attempt {notice_ref}: a delivered attempt must not carry bounce "
                    "fields (action, enhanced_status, dsn_message_id)"
                )
        else:
            if attempt.get("action") != "failed" or not attempt.get("enhanced_status"):
                raise ValueError(
                    f"delivery attempt {notice_ref}: a bounced attempt needs action 'failed' and "
                    "its enhanced_status code"
                )

    for email_address, contact in after_contacts.items():
        if contact.get("email_address") != email_address:
            raise ValueError(
                f"contact {email_address}: field email_address must equal its collection key, got "
                f"{contact.get('email_address')!r}"
            )
        site = contact.get("site_code") or ""
        if not SITE_CODE_RE.match(site):
            raise ValueError(
                f"contact {email_address}: field site_code must be one exact supplier site code "
                f"like S-nnnnn, got {site!r}"
            )
        try:
            start = _strict_date(contact.get("valid_from"))
            end = contact.get("valid_until")
            end_date = _strict_date(end) if end else None
        except ValueError as exc:
            raise ValueError(f"contact {email_address}: {exc}") from None
        if end_date is not None and end_date < start:
            raise ValueError(
                f"contact {email_address}: field valid_until {end} precedes valid_from "
                f"{contact.get('valid_from')}"
            )


class SupplyMail:
    """Manufacturer-mailbox desk: notices, bounce reports, replies, address book."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers ---------------------------------------------------

    @staticmethod
    def _require_site_code(value) -> str:
        if not isinstance(value, str):
            raise _Refusal(
                "invalid_site_code",
                "site_code must be one exact supplier site code taken from another desk record.",
                "site_code",
            )
        text = value.strip()
        if not SITE_CODE_RE.match(text):
            raise _Refusal(
                "invalid_site_code",
                "site_code must be one exact supplier site code taken from another desk record.",
                "site_code",
            )
        return text

    @staticmethod
    def _require_message_id(value) -> str:
        if not isinstance(value, str):
            raise _Refusal(
                "invalid_message_id",
                "message_id must be one exact Message-ID including angle brackets.",
                "message_id",
            )
        text = value
        if not text.startswith("<") or not text.endswith(">") or len(text) < 5:
            raise _Refusal(
                "invalid_message_id",
                "message_id must be one exact Message-ID including angle brackets.",
                "message_id",
            )
        inner = text[1:-1]
        if inner.count("@") != 1:
            raise _Refusal(
                "invalid_message_id",
                "message_id must be one exact Message-ID including angle brackets.",
                "message_id",
            )
        local, _, domain = inner.partition("@")
        if not local or not domain:
            raise _Refusal(
                "invalid_message_id",
                "message_id must be one exact Message-ID including angle brackets.",
                "message_id",
            )
        return text

    @staticmethod
    def _require_notice_ref(value) -> str:
        if not isinstance(value, str) or not NOTICE_REF_RE.match(value):
            raise _Refusal(
                "invalid_notice_ref",
                "notice_ref must be one exact suspension notice reference as it appears in a "
                "message or delivery summary.",
                "notice_ref",
            )
        return value

    @staticmethod
    def _require_window_date(value, field: str) -> date:
        if not isinstance(value, str):
            raise _Refusal(
                "invalid_date",
                f"{field} must be a Kansas local calendar date in YYYY-MM-DD form.",
                field,
            )
        try:
            return _strict_date(value)
        except ValueError:
            raise _Refusal(
                "invalid_date",
                f"{field} must be a Kansas local calendar date in YYYY-MM-DD form.",
                field,
            ) from None

    def _local_date_of(self, message: Message) -> Optional[date]:
        instant = message.received_at if message.direction == "inbound" else message.sent_at
        if not instant:
            return None
        try:
            return _local_date(instant, self.config.time_zone)
        except ValueError:
            return None

    def _transport_instant(self, message: Message) -> str:
        if message.direction == "inbound":
            return message.received_at or message.sent_at
        return message.sent_at

    def _attempts_for(self, notice_ref: str) -> List[DeliveryAttempt]:
        rows = [
            attempt
            for attempt in self.config.delivery_attempts.values()
            if attempt.notice_ref == notice_ref
        ]
        rows.sort(key=lambda attempt: (attempt.attempted_at, attempt.recipient_address))
        return rows

    def _delivery_status(self, message: Message) -> Optional[str]:
        if message.kind != "outbound_notice" or not message.notice_ref:
            return None
        attempts = self._attempts_for(message.notice_ref)
        if any(attempt.status == "delivered" for attempt in attempts):
            return "delivered"
        if attempts:
            return "bounced"
        return None

    @staticmethod
    def _address_json(address: MailboxAddress) -> dict:
        return {"name": address.name, "address": address.address}

    def _summary_row(self, message: Message) -> dict:
        return {
            "message_id": message.message_id,
            "direction": message.direction,
            "kind": message.kind,
            "notice_ref": message.notice_ref,
            "case_ref": message.case_ref,
            "subject": message.subject,
            "from": self._address_json(message.sender),
            "to": [self._address_json(address) for address in message.to],
            "sent_at": message.sent_at,
            "received_at": message.received_at,
            "delivery_status": self._delivery_status(message),
        }

    def _thread_row(self, message: Message) -> dict:
        return {
            "message_id": message.message_id,
            "direction": message.direction,
            "kind": message.kind,
            "notice_ref": message.notice_ref,
            "case_ref": message.case_ref,
            "subject": message.subject,
            "from": self._address_json(message.sender),
            "to": [self._address_json(address) for address in message.to],
            "sent_at": message.sent_at,
            "received_at": message.received_at,
            "in_reply_to": message.in_reply_to,
            "delivery_status": self._delivery_status(message),
        }

    def _attempt_json(self, attempt: DeliveryAttempt) -> dict:
        return {
            "recipient_address": attempt.recipient_address,
            "attempted_at": attempt.attempted_at,
            "status": attempt.status,
            "action": attempt.action,
            "enhanced_status": attempt.enhanced_status,
            "final_recipient": attempt.final_recipient,
            "remote_mta": attempt.remote_mta,
            "reporting_mta": attempt.reporting_mta,
            "diagnostic_code": attempt.diagnostic_code,
            "dsn_message_id": attempt.dsn_message_id,
        }

    def _message_payload(self, message: Message) -> dict:
        delivery = None
        if message.kind == "outbound_notice" and message.notice_ref:
            attempts = self._attempts_for(message.notice_ref)
            if attempts:
                status = "delivered" if any(a.status == "delivered" for a in attempts) else "bounced"
                latest = attempts[-1]
                delivery = {
                    "notice_ref": message.notice_ref,
                    "delivery_status": status,
                    "attempted_at": latest.attempted_at,
                    "recipient_address": latest.recipient_address,
                }
        return {
            "message_id": message.message_id,
            "thread_id": message.thread_id,
            "site_code": message.site_code,
            "direction": message.direction,
            "kind": message.kind,
            "notice_ref": message.notice_ref,
            "case_ref": message.case_ref,
            "supersedes_notice_ref": message.supersedes_notice_ref,
            "from": self._address_json(message.sender),
            "to": [self._address_json(address) for address in message.to],
            "cc": [self._address_json(address) for address in message.cc],
            "reply_to": message.reply_to,
            "subject": message.subject,
            "sent_at": message.sent_at,
            "received_at": message.received_at,
            "in_reply_to": message.in_reply_to,
            "references": list(message.references),
            "body_text": message.body_text,
            "delivery": delivery,
        }

    def _find_message(self, message_id) -> Message:
        text = self._require_message_id(message_id)
        message = self.config.messages.get(text)
        if message is None:
            raise _Refusal(
                "message_not_found",
                "No message exists with that Message-ID.",
                "message_id",
            )
        return message

    def _find_notice(self, notice_ref: str) -> Optional[Message]:
        for message in self.config.messages.values():
            if message.kind == "outbound_notice" and message.notice_ref == notice_ref:
                return message
        return None

    def _allocate_notice(self, moment: datetime) -> Tuple[str, str]:
        digits = moment.strftime("%Y%m%d%H%M%S")
        best: Optional[Tuple[int, int]] = None
        taken_refs = set()
        for message in self.config.messages.values():
            if not message.notice_ref:
                continue
            taken_refs.add(message.notice_ref)
            match = NOTICE_REF_RE.match(message.notice_ref)
            if match:
                key = (int(match.group(1)), int(match.group(2)))
                if best is None or key > best:
                    best = key
        if best is None:
            best = (int(moment.astimezone(_zone(self.config.time_zone)).strftime("%Y")), 0)
        year, number = best
        while True:
            number += 1
            if number > 9999:
                year += 1
                number = 1
            candidate_ref = f"SUP-{year:04d}-{number:04d}"
            candidate_id = f"<{digits}.{number:04d}@{OUTBOUND_DOMAIN}>"
            if candidate_ref not in taken_refs and candidate_id not in self.config.messages:
                return candidate_ref, candidate_id

    # ---- public tools -----------------------------------------------------

    @tool
    def search_site_correspondence(
        self, site_code: str, start_date: str, end_date: str
    ) -> dict:
        """List the correspondence filed under one exact supplier site over a short window.

        Use this after another desk names a supplier site to find that site's
        suspension notices, bounce reports and replies. A site the address book
        does not know and a site with no mail both return an empty list, and a
        refusal never says whether a similar site exists.

        Args:
            site_code: Exact supplier site code taken from another desk record
                (where-used set, process certificate or notice header). No blanks,
                wildcards, partials or bulk forms.
            start_date: First Kansas local calendar date of the window, YYYY-MM-DD.
            end_date: Last Kansas local calendar date of the window, YYYY-MM-DD;
                inclusive, not before start_date, at most seven calendar dates.

        Returns:
            {site_code, start_date, end_date, count, messages}; each row carries
            message_id, direction, kind, notice_ref, case_ref, subject, from, to,
            sent_at, received_at and delivery_status, ordered by transport instant.
            Feed message_id to read_message, read_thread or read_delivery_record.
        """
        try:
            return self._run_search(site_code, start_date, end_date)
        except _Refusal as refusal:
            return refusal.envelope

    def _run_search(self, site_code, start_date, end_date) -> dict:
        site = self._require_site_code(site_code)
        start = self._require_window_date(start_date, "start_date")
        end = self._require_window_date(end_date, "end_date")
        if end < start:
            raise _Refusal(
                "invalid_date_window",
                "end_date must not precede start_date.",
                "end_date",
            )
        if (end - start).days + 1 > _MAX_WINDOW_DAYS:
            raise _Refusal(
                "invalid_date_window",
                "The window may span at most seven calendar dates and must not run backwards.",
                "end_date",
            )
        rows = []
        for message in self.config.messages.values():
            if message.site_code != site:
                continue
            business_date = self._local_date_of(message)
            if business_date is None or business_date < start or business_date > end:
                continue
            rows.append(
                (_parse_instant(self._transport_instant(message)), message.message_id, message)
            )
        rows.sort(key=lambda row: (row[0], row[1]))
        return {
            "site_code": site,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "count": len(rows),
            "messages": [self._summary_row(row[2]) for row in rows],
        }

    @tool
    def read_message(self, message_id: str) -> dict:
        """Open one message in full by its exact Message-ID.

        Returns the headers, the verbatim body and, for an outbound notice, its
        delivery state, so the coordinator can see what a manufacturer was told,
        where it was addressed and what they wrote back. Reading never changes
        state.

        Args:
            message_id: Exact Message-ID including angle brackets, as returned by
                search_site_correspondence or read_thread.

        Returns:
            {message_id, thread_id, site_code, direction, kind, notice_ref,
            case_ref, supersedes_notice_ref, from, to, cc, reply_to, subject,
            sent_at, received_at, in_reply_to, references, body_text, delivery};
            delivery is null unless the row is an outbound notice.
        """
        try:
            message = self._find_message(message_id)
            return self._message_payload(message)
        except _Refusal as refusal:
            return refusal.envelope

    @tool
    def read_delivery_record(self, notice_ref: str) -> dict:
        """Read every transport attempt recorded against one suspension notice reference.

        This is how the coordinator proves a notice actually reached the supplier
        instead of bouncing off a stale contact address: only an attempt with
        status delivered shows receipt, and a bounced attempt with its diagnostic
        code is evidence of non-delivery. Reading never changes state.

        Args:
            notice_ref: Exact suspension notice reference, SUP-YYYY-NNNN, as it
                appears in a message header, subject or delivery summary.

        Returns:
            {notice_ref, notice_message_id, site_code, case_ref, delivery_status,
            attempts}; each attempt carries recipient_address, attempted_at,
            status, action, enhanced_status, final_recipient, remote_mta,
            reporting_mta, diagnostic_code and dsn_message_id.
        """
        try:
            ref = self._require_notice_ref(notice_ref)
            notice = self._find_notice(ref)
            if notice is None:
                raise _Refusal(
                    "notice_not_found",
                    "No delivery record exists for that notice reference.",
                    "notice_ref",
                )
            attempts = self._attempts_for(ref)
            if any(attempt.status == "delivered" for attempt in attempts):
                delivery_status = "delivered"
            elif attempts:
                delivery_status = "bounced"
            else:
                delivery_status = None
            return {
                "notice_ref": ref,
                "notice_message_id": notice.message_id,
                "site_code": notice.site_code,
                "case_ref": notice.case_ref,
                "delivery_status": delivery_status,
                "attempts": [self._attempt_json(attempt) for attempt in attempts],
            }
        except _Refusal as refusal:
            return refusal.envelope

    @tool
    def read_thread(self, message_id: str) -> dict:
        """Read one correspondence chain in order, from the first notice on.

        Use this to check that a manufacturer's reply hangs off the delivered
        notice rather than the attempt that bounced. Ordering comes from stored
        transport instants and references are reported verbatim. Reading never
        changes state.

        Args:
            message_id: Exact Message-ID including angle brackets of any message
                in the chain, as returned by a search, a message read or a prior
                thread read.

        Returns:
            {thread_id, anchor_message_id, count, messages}; each row carries
            message_id, direction, kind, notice_ref, case_ref, subject, from, to,
            sent_at, received_at, in_reply_to and delivery_status.
        """
        try:
            anchor = self._find_message(message_id)
            members = [
                message
                for message in self.config.messages.values()
                if message.thread_id == anchor.thread_id
            ]
            members.sort(
                key=lambda message: (
                    _parse_instant(self._transport_instant(message)),
                    message.message_id,
                )
            )
            return {
                "thread_id": anchor.thread_id,
                "anchor_message_id": anchor.message_id,
                "count": len(members),
                "messages": [self._thread_row(message) for message in members],
            }
        except _Refusal as refusal:
            return refusal.envelope

    @tool
    def list_site_contacts(self, site_code: str) -> dict:
        """Read the address book for one exact supplier site.

        Explains a bounce (the rejected address is retired with a validity date)
        and shows the address that is currently valid there, which is what a
        resend may target. An unknown site returns an empty directory. Reading
        never changes state.

        Args:
            site_code: Exact supplier site code, format S-nnnnn, as obtained from
                another desk's where-used set, certificate or a message's filing.

        Returns:
            {site_code, count, contacts}; each contact carries contact_name, role,
            email_address, status, valid_from, valid_until and note, ordered by
            valid_from, with retired entries retained.
        """
        try:
            site = self._require_site_code(site_code)
            rows = [
                contact
                for contact in self.config.contacts.values()
                if contact.site_code == site
            ]
            rows.sort(key=lambda contact: (contact.valid_from, contact.email_address))
            return {
                "site_code": site,
                "count": len(rows),
                "contacts": [
                    {
                        "contact_name": contact.contact_name,
                        "role": contact.role,
                        "email_address": contact.email_address,
                        "status": contact.status,
                        "valid_from": contact.valid_from,
                        "valid_until": contact.valid_until,
                        "note": contact.note,
                    }
                    for contact in rows
                ],
            }
        except _Refusal as refusal:
            return refusal.envelope

    @tool
    def resend_suspension_notice(
        self,
        case_ref: str,
        site_code: str,
        superseded_notice_ref: str,
        recipient_address: str,
    ) -> dict:
        """Issue a replacement suspension notice for one that never reached the supplier.

        Only a notice with no delivered attempt may be superseded; the call mints
        a new notice reference inside the same thread, records its own delivered
        transport attempt at the current instant and leaves the bounced notice and
        its delivery-failure report readable. It never creates, stores or implies
        a manufacturer acknowledgment, and nothing is written if any check fails.

        Args:
            case_ref: Exact containment case reference carried by the notice being
                replaced, as it appears in that message.
            site_code: Exact supplier site code on the notice being replaced.
            superseded_notice_ref: Reference of the earlier undelivered notice,
                SUP-YYYY-NNNN, whose delivery record shows no delivered attempt.
            recipient_address: One address from that site's address-book entries
                that is active and valid on the current Kansas date.

        Returns:
            The created notice with message_id, notice_ref, thread_id, subject,
            from, to, sent_at, in_reply_to, references and delivery; the new
            notice_ref is the reference to cite from now on.
        """
        try:
            return self._run_resend(case_ref, site_code, superseded_notice_ref, recipient_address)
        except _Refusal as refusal:
            return refusal.envelope

    def _run_resend(self, case_ref, site_code, superseded_notice_ref, recipient_address) -> dict:
        if not isinstance(case_ref, str) or not CASE_REF_RE.match(case_ref):
            raise _Refusal(
                "invalid_case_ref",
                "case_ref must be one exact containment case reference as carried by the "
                "notice being replaced.",
                "case_ref",
            )
        site = self._require_site_code(site_code)
        if not isinstance(recipient_address, str) or not ADDRESS_RE.match(recipient_address):
            raise _Refusal(
                "invalid_address",
                "recipient_address must be one complete email address.",
                "recipient_address",
            )
        parent = None
        if isinstance(superseded_notice_ref, str) and NOTICE_REF_RE.match(superseded_notice_ref):
            for message in self.config.messages.values():
                if (
                    message.kind == "outbound_notice"
                    and message.notice_ref == superseded_notice_ref
                    and message.site_code == site
                    and message.case_ref == case_ref
                ):
                    parent = message
                    break
        if parent is None:
            raise _Refusal(
                "notice_not_found",
                "No suspension notice on file matches that case and site.",
                "superseded_notice_ref",
            )
        if any(attempt.status == "delivered" for attempt in self._attempts_for(parent.notice_ref or "")):
            raise _Refusal(
                "notice_already_delivered",
                "That notice already has a delivered attempt, so it cannot be superseded by a "
                "resend.",
                "superseded_notice_ref",
            )

        contact = None
        for entry in self.config.contacts.values():
            if entry.site_code == site and entry.email_address.lower() == recipient_address.lower():
                contact = entry
                break
        today = _local_date(self.config.current_time, self.config.time_zone)
        if contact is None:
            raise _Refusal(
                "recipient_not_active",
                "That address is not an entry in this site's address book, so a notice cannot be "
                "sent to it.",
                "recipient_address",
            )
        start = _strict_date(contact.valid_from)
        end = _strict_date(contact.valid_until) if contact.valid_until else None
        if contact.status != "active" or start > today or (end is not None and end < today):
            raise _Refusal(
                "recipient_not_active",
                "That address is not active for this site on the current date; choose the "
                "currently valid entry from the address book.",
                "recipient_address",
            )

        moment = _parse_instant(self.config.current_time)
        now = _format_instant(moment)
        new_ref, new_message_id = self._allocate_notice(moment)
        old_ref = parent.notice_ref or ""
        subject = parent.subject.replace(old_ref, new_ref) if old_ref else parent.subject
        body = (
            f"Containment suspension notice {new_ref} - case {case_ref}.\n"
            f"This resend replaces notice {old_ref}, which could not be delivered to the "
            "contact then on file.\n"
            f"{parent.body_text}"
        )
        created = Message(
            message_id=new_message_id,
            thread_id=parent.thread_id,
            site_code=site,
            direction="outbound",
            kind="outbound_notice",
            notice_ref=new_ref,
            case_ref=case_ref,
            supersedes_notice_ref=old_ref,
            sender=_addr("Kestrel Supplier Communications", "supplier-communications@kestrelaero.example"),
            to=[_addr(contact.contact_name, recipient_address)],
            cc=[],
            reply_to="containment@kestrelaero.example",
            subject=subject,
            sent_at=now,
            in_reply_to=parent.message_id,
            references=list(parent.references) + [parent.message_id],
            body_text=body,
        )
        attempt = DeliveryAttempt(
            notice_ref=new_ref,
            notice_message_id=new_message_id,
            recipient_address=recipient_address,
            attempted_at=now,
            status="delivered",
        )
        candidate = self.config.model_copy(deep=True)
        candidate.messages[new_message_id] = created
        candidate.delivery_attempts[new_ref] = attempt
        updated = MainModel(**candidate.model_dump())
        self.config = updated
        return {
            "message_id": created.message_id,
            "thread_id": created.thread_id,
            "site_code": created.site_code,
            "direction": created.direction,
            "kind": created.kind,
            "notice_ref": created.notice_ref,
            "case_ref": created.case_ref,
            "supersedes_notice_ref": created.supersedes_notice_ref,
            "subject": created.subject,
            "from": self._address_json(created.sender),
            "to": [self._address_json(address) for address in created.to],
            "sent_at": created.sent_at,
            "in_reply_to": created.in_reply_to,
            "references": list(created.references),
            "delivery": {
                "notice_ref": new_ref,
                "delivery_status": "delivered",
                "attempted_at": now,
                "recipient_address": recipient_address,
            },
        }


TOOL_CLASS = SupplyMail
