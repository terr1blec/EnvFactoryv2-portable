"""WalkerRoster — Blue Ridge Walking Club membership-secretary roster and outing sign-up sheet."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool


LOCAL_TZ = timezone(timedelta(hours=-4))

CHANNELS = ["EMAIL", "SMS"]
CONSENT_SOURCES = [
    "SIGNUP_FORM",
    "PAPER_FORM",
    "VERBAL_RECORDED",
    "INBOUND_START_KEYWORD",
    "IMPORTED_LIST",
]
CONSENT_STATUSES = ["GRANTED", "WITHDRAWN", "RETRACTED"]
WITHDRAWAL_SOURCES = [
    "WALKER_REQUEST",
    "STOP_KEYWORD",
    "EMAIL_UNSUBSCRIBE",
    "SECRETARY_OPT_OUT",
]
OPT_OUT_KEYWORDS = [
    "STOP",
    "STOPALL",
    "UNSUBSCRIBE",
    "CANCEL",
    "END",
    "QUIT",
    "OPTOUT",
    "REVOKE",
    "STOP ALL",
]
MEMBERSHIP_STATUSES = ["ACTIVE", "LAPSED", "RESIGNED"]
REGISTRATION_STATUSES = ["REGISTERED", "WAITLISTED", "WITHDRAWN"]
REGISTRATION_SOURCES = ["WALKER_REQUEST", "SECRETARY_ENTRY"]
DELIVERY_STATUSES = [
    "QUEUED",
    "SENT",
    "DELIVERED",
    "DEFERRED",
    "BOUNCED",
    "UNDELIVERED",
    "FAILED",
    "SUPPRESSED",
]
RETRYABLE_STATUSES = ["DEFERRED", "UNDELIVERED", "FAILED"]
RETRYABLE_FAILURE_CODES = [
    "PROVIDER_TIMEOUT",
    "MAILBOX_FULL",
    "HANDSET_UNREACHABLE",
    "CARRIER_FILTERED",
]
TERMINAL_FAILURE_CODES = [
    "ADDRESS_REJECTED",
    "LANDLINE_DESTINATION",
    "OPTED_OUT_AT_PROVIDER",
]
FAILURE_CODES = RETRYABLE_FAILURE_CODES + TERMINAL_FAILURE_CODES
BLOCKING_REASON_CODES = [
    "NO_DESTINATION",
    "NO_CONSENT",
    "CONSENT_WITHDRAWN",
    "CONSENT_RETRACTED",
    "DESTINATION_MISMATCH",
    "MEMBERSHIP_INACTIVE",
    "CHANNEL_RETIRED",
]
PUBLICATION_STATUSES = ["OPEN", "CANCELLED"]
VOID_REASON_CODES = [
    "WRONG_WALKER",
    "WRONG_VERSION",
    "WRONG_DESTINATION",
    "SECRETARY_CORRECTION",
]
WITHDRAWAL_REASON_CODES = [
    "WALKER_REQUEST",
    "INJURY",
    "SCHEDULE_CONFLICT",
    "DUPLICATE_ENTRY",
    "SECRETARY_CORRECTION",
]
CONFIRMATION_STANDINGS = ["CONFIRMED", "DECLINED"]
CONFIRMATION_SOURCES = ["WALKER_REPLY", "SECRETARY_ENTRY"]
CHANNEL_REASON_CODES = ["INITIAL_ENTRY", "DESTINATION_CHANGED", "SECRETARY_CORRECTION"]
RETIRE_REASON_CODES = ["WALKER_REQUEST", "SECRETARY_CORRECTION"]
RETRACTION_REASON_CODES = [
    "WRONG_WALKER",
    "WRONG_CHANNEL",
    "EVIDENCE_NEVER_GIVEN",
    "SECRETARY_CORRECTION",
]
RECEIPT_STATUSES = ["SENT", "DELIVERED", "DEFERRED", "BOUNCED", "UNDELIVERED", "FAILED"]
TERMINAL_NOTICE_STATUSES = ["DELIVERED", "BOUNCED"]

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s.]+$")
E164_RE = re.compile(r"^\+[1-9]\d{6,14}$")


# --------------------------------------------------------------------------
# State models
# --------------------------------------------------------------------------


class Walker(BaseModel):
    walker_reference: str
    first_name: str
    last_name: str
    display_name: str
    joined_on: str
    home_area: Optional[str] = None
    membership_status: Literal["ACTIVE", "LAPSED", "RESIGNED"] = "ACTIVE"
    standing_effective_at: str
    created_at: str


class ContactChannel(BaseModel):
    channel_reference: str
    walker_reference: str
    channel: Literal["EMAIL", "SMS"]
    destination: str
    recorded_at: str
    record_status: Literal["CURRENT", "SUPERSEDED", "RETIRED"] = "CURRENT"
    reason_code: str = "INITIAL_ENTRY"
    supersedes_channel_reference: Optional[str] = None


class ConsentRecord(BaseModel):
    consent_record_reference: str
    walker_reference: str
    channel: Literal["EMAIL", "SMS"]
    consented_destination: str
    consent_source: str
    evidence_reference: str
    consented_at: str
    record_status: Literal["GRANTED", "WITHDRAWN", "RETRACTED"] = "GRANTED"
    withdrawn_at: Optional[str] = None
    withdrawn_reason_code: Optional[str] = None
    withdrawn_source: Optional[str] = None
    retracted_at: Optional[str] = None
    retraction_reason_code: Optional[str] = None
    supersedes_consent_record: Optional[str] = None


class Outing(BaseModel):
    outing_reference: str
    outing_date: str
    title: str
    signup_status: Literal["OPEN", "CLOSED"] = "OPEN"
    capacity: int = 12
    note: Optional[str] = None
    created_at: str


class Registration(BaseModel):
    registration_reference: str
    outing_reference: str
    walker_reference: str
    status: Literal["REGISTERED", "WAITLISTED", "WITHDRAWN"] = "REGISTERED"
    registered_at: str
    waitlist_position: Optional[int] = None
    source: Literal["WALKER_REQUEST", "SECRETARY_ENTRY"] = "SECRETARY_ENTRY"
    promoted_at: Optional[str] = None
    withdrawn_at: Optional[str] = None
    withdrawal_reason_code: Optional[str] = None


class OutingPublication(BaseModel):
    publication_reference: str
    outing_reference: str
    organizer_publication_reference: str
    outing_version_number: int
    published_at: str
    published_status: Literal["OPEN", "CANCELLED"]
    supersedes_publication_reference: Optional[str] = None
    is_superseded: bool = False
    recorded_at: str
    corrected_fields: Dict[str, str] = Field(default_factory=dict)


class NoticeAttempt(BaseModel):
    attempt_number: int
    channel: Optional[str] = None
    destination: Optional[str] = None
    sent_at: str
    provider_message_reference: str
    initial_status: str


class DeliveryReceipt(BaseModel):
    receipt_reference: str
    attempt_number: int
    receipt_status: str
    failure_code: Optional[str] = None
    receipt_at: str
    provider_message_reference: Optional[str] = None
    corrected: bool = False
    corrects_receipt_reference: Optional[str] = None


class SuppressionDetail(BaseModel):
    channel: str
    reason_codes: List[str] = Field(default_factory=list)


class Notice(BaseModel):
    notice_reference: str
    outing_reference: str
    publication_reference: str
    outing_version_number: int
    walker_reference: str
    registration_reference: str
    channel: Optional[str] = None
    destination_used: Optional[str] = None
    template_code: str = "OUTING_PUBLICATION"
    attempt_count: int = 0
    sent_at: Optional[str] = None
    provider_message_reference: Optional[str] = None
    delivery_status: str = "QUEUED"
    failure_code: Optional[str] = None
    blocking_reason_codes: List[str] = Field(default_factory=list)
    suppression_details: List[SuppressionDetail] = Field(default_factory=list)
    attempts: List[NoticeAttempt] = Field(default_factory=list)
    receipts: List[DeliveryReceipt] = Field(default_factory=list)
    last_receipt_at: Optional[str] = None
    notice_status: Literal["ACTIVE", "VOIDED"] = "ACTIVE"
    void_reason_code: Optional[str] = None
    voided_at: Optional[str] = None


class Confirmation(BaseModel):
    confirmation_reference: str
    outing_reference: str
    walker_reference: str
    standing: Literal["CONFIRMED", "DECLINED", "NO_RESPONSE"]
    source: str = "WALKER_REPLY"
    recorded_at: str
    supersedes_confirmation_reference: Optional[str] = None
    is_live: bool = True


class MainModel(BaseModel):
    current_time: str = "2026-07-20T13:00:00+00:00"
    walkers: Dict[str, Walker] = Field(default_factory=dict)
    contact_channels: Dict[str, ContactChannel] = Field(default_factory=dict)
    consent_records: Dict[str, ConsentRecord] = Field(default_factory=dict)
    outings: Dict[str, Outing] = Field(default_factory=dict)
    registrations: Dict[str, Registration] = Field(default_factory=dict)
    publications: Dict[str, OutingPublication] = Field(default_factory=dict)
    notices: Dict[str, Notice] = Field(default_factory=dict)
    confirmations: Dict[str, Confirmation] = Field(default_factory=dict)
    walker_seq: int = 1000
    channel_seq: int = 4000
    consent_seq: int = 4000
    registration_seq: int = 2000
    publication_seq: int = 0
    notice_seq: int = 3000
    receipt_seq: int = 9000
    confirmation_seq: int = 5000


DATABASE_SCHEMA = [
    Walker,
    ContactChannel,
    ConsentRecord,
    Outing,
    Registration,
    OutingPublication,
    NoticeAttempt,
    DeliveryReceipt,
    SuppressionDetail,
    Notice,
    Confirmation,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/walkers",
        "/contact_channels",
        "/consent_records",
        "/outings",
        "/registrations",
        "/publications",
        "/notices",
        "/confirmations",
    ],
    "advance": ["/walkers", "/contact_channels", "/consent_records", "/outings", "/registrations"],
    "protected": [
        "/walkers/*/walker_reference",
        "/contact_channels/*/channel_reference",
        "/consent_records/*/consent_record_reference",
        "/outings/*/outing_reference",
        "/registrations/*/registration_reference",
        "/publications/*/publication_reference",
        "/notices/*/notice_reference",
        "/confirmations/*/confirmation_reference",
    ],
    "collections": {
        "/walkers": {"key": "walker_reference", "counter": "/walker_seq"},
        "/contact_channels": {"key": "channel_reference", "counter": "/channel_seq"},
        "/consent_records": {"key": "consent_record_reference", "counter": "/consent_seq"},
        "/outings": {"key": "outing_reference"},
        "/registrations": {"key": "registration_reference", "counter": "/registration_seq"},
        "/publications": {"key": "publication_reference", "counter": "/publication_seq"},
        "/notices": {"key": "notice_reference", "counter": "/notice_seq"},
        "/confirmations": {"key": "confirmation_reference", "counter": "/confirmation_seq"},
    },
}


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    err = {"code": code, "message": message}
    if field is not None:
        err["field"] = field
    return {"error": err}


def _parse_instant(value: str, field: str):
    if not isinstance(value, str) or not value.strip():
        return None, _err("INVALID_INSTANT", f"{field} must be an ISO 8601 instant.", field)
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None, _err("INVALID_INSTANT", f"{field} must be an ISO 8601 instant.", field)
    if parsed.tzinfo is None:
        return None, _err("INVALID_INSTANT", f"{field} must carry a UTC offset.", field)
    return parsed.astimezone(timezone.utc), None


def _fmt(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_calendar_date(value: str, field: str):
    if not isinstance(value, str):
        return None, _err("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None, _err("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field)
    if parsed.isoformat() != value:
        return None, _err("INVALID_DATE", f"{field} must be a YYYY-MM-DD calendar date.", field)
    return parsed, None


def _valid_email(value: str) -> bool:
    return bool(EMAIL_RE.match(value)) and len(value) <= 254


def _valid_destination(channel: str, value: str) -> bool:
    if not isinstance(value, str) or not value:
        return False
    if channel == "EMAIL":
        return _valid_email(value)
    if channel == "SMS":
        return bool(E164_RE.match(value))
    return False


def _normalize_destination(channel: str, value: str) -> str:
    return value.strip().lower() if channel == "EMAIL" else value.strip()


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _ref_sort_key(ref: str):
    digits = re.sub(r"\D", "", ref)
    return (int(digits) if digits else 0, ref)


def _version_int(value) -> int:
    """Coerce a stored outing version number to int so ordering never breaks."""
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return 0


class WalkerRoster:
    """Membership-secretary roster and outing sign-up sheet for the Blue Ridge Walking Club."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)
        self._apply_opening_fixtures()

    # ------------------------------------------------------------------
    # internal plumbing
    # ------------------------------------------------------------------
    def _now(self) -> datetime:
        moment, _ = _parse_instant(self.config.current_time, "current_time")
        return moment or datetime(2026, 7, 20, 13, 0, tzinfo=timezone.utc)

    def _now_text(self) -> str:
        return _fmt(self._now())

    def _today_local(self) -> date:
        return self._now().astimezone(LOCAL_TZ).date()

    def _next_walker_ref(self) -> str:
        return self._allocate("walker_seq", "WLK", self.config.walkers, 4)

    def _next_channel_ref(self) -> str:
        return self._allocate("channel_seq", "CHN", self.config.contact_channels, 4)

    def _next_consent_ref(self) -> str:
        return self._allocate("consent_seq", "CON", self.config.consent_records, 4)

    def _next_registration_ref(self) -> str:
        return self._allocate("registration_seq", "REG", self.config.registrations, 4)

    def _next_publication_ref(self) -> str:
        return self._allocate("publication_seq", "PUB", self.config.publications, 4)

    def _next_notice_ref(self) -> str:
        return self._allocate("notice_seq", "NOT", self.config.notices, 4)

    def _next_receipt_ref(self) -> str:
        return self._allocate("receipt_seq", "RCP", None, 4)

    def _next_confirmation_ref(self) -> str:
        return self._allocate("confirmation_seq", "CNF", self.config.confirmations, 4)

    def _allocate(self, counter_attr: str, prefix: str, existing, width: int) -> str:
        taken = set()
        if isinstance(existing, dict):
            taken = set(existing.keys())
        used = {int(k) for k in re.findall(r"\d+", " ".join(taken))} if taken else set()
        while True:
            value = getattr(self.config, counter_attr) + 1
            setattr(self.config, counter_attr, value)
            candidate = f"{prefix}-{value:0{width}d}"
            if candidate not in taken and value not in used:
                return candidate

    # ------------------------------------------------------------------
    # reference / lookups
    # ------------------------------------------------------------------
    def _outing_by_reference(self, reference: str) -> Optional[Outing]:
        if not isinstance(reference, str):
            return None
        if reference in self.config.outings:
            return self.config.outings[reference]
        for outing in self.config.outings.values():
            if outing.outing_reference == reference:
                return outing
        return None

    def _outing_for_date(self, day: str) -> Optional[Outing]:
        for outing in self.config.outings.values():
            if outing.outing_date == day:
                return outing
        return None

    def _live_registration(self, outing_reference: str, walker_reference: str):
        for reg in self.config.registrations.values():
            if (
                reg.outing_reference == outing_reference
                and reg.walker_reference == walker_reference
                and reg.status in ("REGISTERED", "WAITLISTED")
            ):
                return reg
        return None

    def _registered(self, outing_reference: str) -> List[Registration]:
        rows = [
            r
            for r in self.config.registrations.values()
            if r.outing_reference == outing_reference and r.status == "REGISTERED"
        ]
        rows.sort(key=lambda r: (r.registered_at, _ref_sort_key(r.registration_reference)))
        return rows

    def _waitlisted(self, outing_reference: str) -> List[Registration]:
        rows = [
            r
            for r in self.config.registrations.values()
            if r.outing_reference == outing_reference and r.status == "WAITLISTED"
        ]
        rows.sort(key=lambda r: (r.registered_at, _ref_sort_key(r.registration_reference)))
        return rows

    def _renumber_waitlist(self, outing_reference: str) -> None:
        for index, row in enumerate(self._waitlisted(outing_reference), start=1):
            row.waitlist_position = index

    def _waitlist_rank(self, reg: Registration) -> Optional[int]:
        for index, row in enumerate(self._waitlisted(reg.outing_reference), start=1):
            if row.registration_reference == reg.registration_reference:
                return index
        return reg.waitlist_position

    def _current_channel(self, walker_reference: str, channel: str):
        for row in self.config.contact_channels.values():
            if (
                row.walker_reference == walker_reference
                and row.channel == channel
                and row.record_status == "CURRENT"
            ):
                return row
        return None

    def _channel_rows(self, walker_reference: str) -> List[ContactChannel]:
        rows = [
            r
            for r in self.config.contact_channels.values()
            if r.walker_reference == walker_reference
        ]
        rows.sort(key=lambda r: (r.recorded_at, _ref_sort_key(r.channel_reference)))
        return rows

    def _consent_rows(self, walker_reference: str) -> List[ConsentRecord]:
        rows = [
            r for r in self.config.consent_records.values() if r.walker_reference == walker_reference
        ]
        rows.sort(key=lambda r: (r.consented_at, _ref_sort_key(r.consent_record_reference)))
        return rows

    def _channel_consents(self, walker_reference: str, channel: str) -> List[ConsentRecord]:
        return [r for r in self._consent_rows(walker_reference) if r.channel == channel]

    def _effective_consent(self, walker_reference: str, channel: str):
        current = self._current_channel(walker_reference, channel)
        if current is None:
            return None
        for row in reversed(self._channel_consents(walker_reference, channel)):
            if row.record_status == "GRANTED" and row.consented_destination == current.destination:
                return row
        return None

    def _channel_blockers(self, walker: Walker, channel: str) -> List[str]:
        codes: List[str] = []
        if walker.membership_status != "ACTIVE":
            codes.append("MEMBERSHIP_INACTIVE")
        rows = [r for r in self._channel_rows(walker.walker_reference) if r.channel == channel]
        current = self._current_channel(walker.walker_reference, channel)
        consents = self._channel_consents(walker.walker_reference, channel)
        if current is None:
            if any(r.record_status == "RETIRED" for r in rows):
                codes.append("CHANNEL_RETIRED")
            else:
                codes.append("NO_DESTINATION")
            if any(c.record_status == "WITHDRAWN" for c in consents):
                codes.append("CONSENT_WITHDRAWN")
            elif any(c.record_status == "RETRACTED" for c in consents):
                codes.append("CONSENT_RETRACTED")
            elif not consents:
                codes.append("NO_CONSENT")
            return codes
        effective = self._effective_consent(walker.walker_reference, channel)
        if effective is not None:
            return codes
        if any(c.record_status == "GRANTED" for c in consents):
            if any(c.record_status == "GRANTED" and c.consented_destination == current.destination for c in consents):
                return codes
            codes.append("DESTINATION_MISMATCH")
        elif any(c.record_status == "WITHDRAWN" for c in consents):
            codes.append("CONSENT_WITHDRAWN")
        elif any(c.record_status == "RETRACTED" for c in consents):
            codes.append("CONSENT_RETRACTED")
        else:
            codes.append("NO_CONSENT")
        return codes

    def _contactability(self, walker: Walker) -> dict:
        reachable: List[str] = []
        blocking: Dict[str, List[str]] = {}
        for channel in CHANNELS:
            codes = self._channel_blockers(walker, channel)
            if codes:
                blocking[channel] = codes
            else:
                reachable.append(channel)
        preferred = None
        for channel in ("SMS", "EMAIL"):
            if channel in reachable:
                preferred = channel
                break
        flat: List[str] = []
        if preferred is None:
            for channel in CHANNELS:
                for code in blocking.get(channel, []):
                    if code not in flat:
                        flat.append(code)
        return {
            "reachable_channels": reachable,
            "preferred_channel": preferred,
            "contactable": bool(reachable),
            "blocking_reason_codes": flat,
            "blocking_by_channel": blocking,
        }

    def _apply_opening_fixtures(self) -> None:
        if self.config.walkers or self.config.outings:
            return
        now = "2026-07-20T13:00:00Z"
        walkers = [
            ("WLK-1001", "Alice", "Monroe", "Alice Monroe", "2022-04-11", "West Asheville", "ACTIVE", "2025-01-06T14:00:00Z", "2022-04-11T15:00:00Z"),
            ("WLK-1002", "Owen", "Prescott", "Owen Prescott", "2023-09-16", "Candler", "ACTIVE", "2025-11-02T17:00:00Z", "2023-09-16T16:30:00Z"),
            ("WLK-1003", "Priya", "Raman", "Priya Raman", "2024-01-20", "West Asheville", "ACTIVE", "2025-02-01T13:00:00Z", "2024-01-20T18:10:00Z"),
            ("WLK-1004", "Dana", "Whitfield", "Dana Whitfield", "2024-03-02", "West Asheville", "ACTIVE", "2026-01-05T14:00:00Z", "2024-03-02T15:22:00Z"),
            ("WLK-1005", "Marco", "Silva", "Marco Silva", "2023-05-08", "Asheville", "ACTIVE", "2025-03-03T12:00:00Z", "2023-05-08T19:45:00Z"),
            ("WLK-1006", "Lena", "Okafor", "Lena Okafor", "2025-02-14", "Weaverville", "ACTIVE", "2025-02-14T20:00:00Z", "2025-02-14T20:00:00Z"),
            ("WLK-1007", "Tom", "Vega", "Tom Vega", "2024-06-30", "West Asheville", "ACTIVE", "2025-06-30T15:00:00Z", "2024-06-30T15:00:00Z"),
            ("WLK-1008", "Ben", "Osei", "Ben Osei", "2022-11-05", "Arden", "LAPSED", "2026-06-01T12:00:00Z", "2022-11-05T12:00:00Z"),
        ]
        for (
            ref,
            first,
            last,
            display,
            joined,
            area,
            status,
            effective,
            created,
        ) in walkers:
            self.config.walkers[ref] = Walker(
                walker_reference=ref,
                first_name=first,
                last_name=last,
                display_name=display,
                joined_on=joined,
                home_area=area,
                membership_status=status,
                standing_effective_at=effective,
                created_at=created,
            )

        channels = [
            ("CHN-4001", "WLK-1001", "EMAIL", "alice.monroe@example.com", "2026-01-06T15:00:00Z", "CURRENT", "INITIAL_ENTRY", None),
            ("CHN-4002", "WLK-1002", "EMAIL", "owen.prescott@example.com", "2026-01-07T16:00:00Z", "CURRENT", "INITIAL_ENTRY", None),
            ("CHN-4003", "WLK-1003", "EMAIL", "priya.raman@example.com", "2026-02-11T19:04:00Z", "CURRENT", "INITIAL_ENTRY", None),
            ("CHN-4004", "WLK-1004", "EMAIL", "dana.whitfield@example.com", "2026-02-11T19:04:00Z", "CURRENT", "INITIAL_ENTRY", None),
            ("CHN-4005", "WLK-1005", "SMS", "+18285550142", "2026-03-02T14:00:00Z", "CURRENT", "INITIAL_ENTRY", None),
            ("CHN-4006", "WLK-1006", "SMS", "+18285550166", "2026-04-10T18:00:00Z", "CURRENT", "INITIAL_ENTRY", None),
            ("CHN-4007", "WLK-1007", "SMS", "+18285550177", "2026-05-01T12:00:00Z", "CURRENT", "INITIAL_ENTRY", None),
        ]
        for ref, walker_ref, channel, dest, recorded, status, reason, sup in channels:
            self.config.contact_channels[ref] = ContactChannel(
                channel_reference=ref,
                walker_reference=walker_ref,
                channel=channel,
                destination=dest,
                recorded_at=recorded,
                record_status=status,
                reason_code=reason,
                supersedes_channel_reference=sup,
            )

        consents = [
            ("CON-4001", "WLK-1001", "EMAIL", "alice.monroe@example.com", "SIGNUP_FORM", "FORM-2026-0106-01", "2026-01-06T15:05:00Z", "GRANTED"),
            ("CON-4002", "WLK-1002", "EMAIL", "owen.prescott@example.com", "PAPER_FORM", "FORM-2026-0107-02", "2026-01-07T16:05:00Z", "GRANTED"),
            ("CON-4004", "WLK-1004", "EMAIL", "dana.whitfield@example.com", "SIGNUP_FORM", "FORM-2026-0211-04", "2026-02-11T19:04:00Z", "WITHDRAWN"),
            ("CON-4005", "WLK-1005", "SMS", "+18285550142", "SIGNUP_FORM", "FORM-2026-0302-05", "2026-03-02T14:05:00Z", "GRANTED"),
            ("CON-4006", "WLK-1006", "SMS", "+18285550166", "VERBAL_RECORDED", "CALL-2026-0410-06", "2026-04-10T18:05:00Z", "GRANTED"),
            ("CON-4007", "WLK-1007", "SMS", "+18285550177", "SIGNUP_FORM", "FORM-2026-0501-07", "2026-05-01T12:05:00Z", "GRANTED"),
        ]
        for (
            ref,
            walker_ref,
            channel,
            dest,
            source,
            evidence,
            consented_at,
            status,
        ) in consents:
            row = ConsentRecord(
                consent_record_reference=ref,
                walker_reference=walker_ref,
                channel=channel,
                consented_destination=dest,
                consent_source=source,
                evidence_reference=evidence,
                consented_at=consented_at,
                record_status=status,
            )
            if status == "WITHDRAWN":
                row.withdrawn_at = "2026-07-06T12:31:00Z"
                row.withdrawn_reason_code = "EMAIL_UNSUBSCRIBE"
                row.withdrawn_source = "EMAIL_UNSUBSCRIBE"
            self.config.consent_records[ref] = row

        self.config.outings["OUT-2026-07-25"] = Outing(
            outing_reference="OUT-2026-07-25",
            outing_date="2026-07-25",
            title="Saturday outing",
            signup_status="OPEN",
            capacity=6,
            note=None,
            created_at="2026-07-06T13:00:00Z",
        )

        regs = [
            ("REG-2001", "WLK-1001", "REGISTERED", "2026-07-13T14:02:00Z", None),
            ("REG-2002", "WLK-1002", "REGISTERED", "2026-07-13T15:20:00Z", None),
            ("REG-2003", "WLK-1003", "REGISTERED", "2026-07-14T16:40:00Z", None),
            ("REG-2004", "WLK-1004", "REGISTERED", "2026-07-14T16:10:00Z", None),
            ("REG-2005", "WLK-1005", "REGISTERED", "2026-07-15T11:00:00Z", None),
            ("REG-2006", "WLK-1006", "REGISTERED", "2026-07-16T13:45:00Z", None),
            ("REG-2007", "WLK-1007", "WAITLISTED", "2026-07-17T18:05:00Z", 1),
        ]
        for ref, walker_ref, status, registered_at, position in regs:
            self.config.registrations[ref] = Registration(
                registration_reference=ref,
                outing_reference="OUT-2026-07-25",
                walker_reference=walker_ref,
                status=status,
                registered_at=registered_at,
                waitlist_position=position,
                source="WALKER_REQUEST" if status == "REGISTERED" else "SECRETARY_ENTRY",
            )

        self.config.walker_seq = 1008
        self.config.channel_seq = 4007
        self.config.consent_seq = 4007
        self.config.registration_seq = 2007
        self.config.publication_seq = 0
        self.config.notice_seq = 3000
        self.config.receipt_seq = 9000
        self.config.confirmation_seq = 5000

    # ------------------------------------------------------------------
    # serializers
    # ------------------------------------------------------------------
    def _walker_out(self, walker: Walker) -> dict:
        return {
            "walker_reference": walker.walker_reference,
            "first_name": walker.first_name,
            "last_name": walker.last_name,
            "display_name": walker.display_name,
            "joined_on": walker.joined_on,
            "home_area": walker.home_area,
            "membership_status": walker.membership_status,
            "standing_effective_at": walker.standing_effective_at,
            "created_at": walker.created_at,
        }

    def _channel_out(self, row: ContactChannel) -> dict:
        return {
            "channel_reference": row.channel_reference,
            "channel": row.channel,
            "destination": row.destination,
            "recorded_at": row.recorded_at,
            "record_status": row.record_status,
            "reason_code": row.reason_code,
            "supersedes_channel_reference": row.supersedes_channel_reference,
        }

    def _consent_out(self, row: ConsentRecord) -> dict:
        effective = False
        current = self._current_channel(row.walker_reference, row.channel)
        if (
            row.record_status == "GRANTED"
            and current is not None
            and current.destination == row.consented_destination
        ):
            effective = True
        return {
            "consent_record_reference": row.consent_record_reference,
            "walker_reference": row.walker_reference,
            "channel": row.channel,
            "consented_destination": row.consented_destination,
            "consent_source": row.consent_source,
            "evidence_reference": row.evidence_reference,
            "consented_at": row.consented_at,
            "record_status": row.record_status,
            "withdrawn_at": row.withdrawn_at,
            "withdrawn_source": row.withdrawn_source,
            "withdrawn_reason_code": row.withdrawn_reason_code,
            "retracted_at": row.retracted_at,
            "retraction_reason_code": row.retraction_reason_code,
            "supersedes_consent_record": row.supersedes_consent_record,
            "effective": effective,
        }

    def _registration_out(self, reg: Registration) -> dict:
        return {
            "registration_reference": reg.registration_reference,
            "outing_reference": reg.outing_reference,
            "walker_reference": reg.walker_reference,
            "status": reg.status,
            "registered_at": reg.registered_at,
            "waitlist_position": reg.waitlist_position,
            "source": reg.source,
            "promoted_at": reg.promoted_at,
            "withdrawn_at": reg.withdrawn_at,
            "withdrawal_reason_code": reg.withdrawal_reason_code,
        }

    def _notice_out(self, notice: Notice) -> dict:
        return {
            "notice_reference": notice.notice_reference,
            "outing_reference": notice.outing_reference,
            "publication_reference": notice.publication_reference,
            "outing_version_number": _version_int(notice.outing_version_number),
            "walker_reference": notice.walker_reference,
            "registration_reference": notice.registration_reference,
            "channel": notice.channel,
            "destination_used": notice.destination_used,
            "template_code": notice.template_code,
            "attempt_count": notice.attempt_count,
            "sent_at": notice.sent_at,
            "provider_message_reference": notice.provider_message_reference,
            "delivery_status": notice.delivery_status,
            "failure_code": notice.failure_code,
            "blocking_reason_codes": list(notice.blocking_reason_codes),
            "suppression_details": [
                {"channel": d.channel, "reason_codes": list(d.reason_codes)}
                for d in notice.suppression_details
            ],
            "attempts": [
                {
                    "attempt_number": a.attempt_number,
                    "channel": a.channel,
                    "destination": a.destination,
                    "sent_at": a.sent_at,
                    "provider_message_reference": a.provider_message_reference,
                    "initial_status": a.initial_status,
                }
                for a in notice.attempts
            ],
            "receipts": [
                {
                    "receipt_reference": r.receipt_reference,
                    "attempt_number": r.attempt_number,
                    "receipt_status": r.receipt_status,
                    "failure_code": r.failure_code,
                    "receipt_at": r.receipt_at,
                    "provider_message_reference": r.provider_message_reference,
                    "corrected": r.corrected,
                    "corrects_receipt_reference": r.corrects_receipt_reference,
                }
                for r in notice.receipts
            ],
            "last_receipt_at": notice.last_receipt_at,
            "notice_status": notice.notice_status,
            "void_reason_code": notice.void_reason_code,
            "voided_at": notice.voided_at,
        }

    def _confirmation_out(self, row: Confirmation) -> dict:
        return {
            "confirmation_reference": row.confirmation_reference,
            "outing_reference": row.outing_reference,
            "walker_reference": row.walker_reference,
            "standing": row.standing,
            "source": row.source,
            "recorded_at": row.recorded_at,
            "supersedes_confirmation_reference": row.supersedes_confirmation_reference,
            "is_live": row.is_live,
        }

    def _notices_for(self, outing_reference: str, walker_reference: str) -> List[Notice]:
        rows = [
            n
            for n in self.config.notices.values()
            if n.outing_reference == outing_reference and n.walker_reference == walker_reference
        ]
        rows.sort(key=lambda n: _ref_sort_key(n.notice_reference))
        return rows

    def _live_confirmation(self, outing_reference: str, walker_reference: str):
        for row in self.config.confirmations.values():
            if (
                row.outing_reference == outing_reference
                and row.walker_reference == walker_reference
                and row.is_live
            ):
                return row
        return None

    def _sorted_publications(self, outing_reference: str) -> List[OutingPublication]:
        rows = [
            p for p in self.config.publications.values() if p.outing_reference == outing_reference
        ]
        rows.sort(key=lambda p: (-_version_int(p.outing_version_number), _ref_sort_key(p.publication_reference)))
        return rows

    # ------------------------------------------------------------------
    # discovery and reads
    # ------------------------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Return every closed catalog and fixed rule needed before writing.

        Returns:
            A dict of catalog lists (channels, consent sources and statuses, withdrawal
            sources, opt-out keywords, membership standings, registration statuses and
            sources, delivery statuses with the retryable subset, failure codes, blocking
            reason codes, publication statuses, confirmation standings) plus a rules block.
        """
        return {
            "channels": list(CHANNELS),
            "consent_sources": list(CONSENT_SOURCES),
            "consent_statuses": list(CONSENT_STATUSES),
            "withdrawal_sources": list(WITHDRAWAL_SOURCES),
            "opt_out_keywords": list(OPT_OUT_KEYWORDS),
            "membership_statuses": list(MEMBERSHIP_STATUSES),
            "registration_statuses": list(REGISTRATION_STATUSES),
            "registration_sources": list(REGISTRATION_SOURCES),
            "delivery_statuses": list(DELIVERY_STATUSES),
            "retryable_delivery_statuses": list(RETRYABLE_STATUSES),
            "retryable_failure_codes": list(RETRYABLE_FAILURE_CODES),
            "terminal_failure_codes": list(TERMINAL_FAILURE_CODES),
            "blocking_reason_codes": list(BLOCKING_REASON_CODES),
            "publication_statuses": list(PUBLICATION_STATUSES),
            "void_reason_codes": list(VOID_REASON_CODES),
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "confirmation_standings": list(CONFIRMATION_STANDINGS),
            "channel_reason_codes": list(CHANNEL_REASON_CODES),
            "retire_reason_codes": list(RETIRE_REASON_CODES),
            "retraction_reason_codes": list(RETRACTION_REASON_CODES),
            "rules": {
                "time_zone": "America/New_York",
                "storage": "UTC instants, displayed America/New_York",
                "channel_preference": "SMS is preferred when contactable, otherwise EMAIL",
                "capacity_policy": (
                    "A registration is WAITLISTED only when the registered count equals "
                    "capacity at registration time; waitlist order is registered_at "
                    "ascending; promotion requires a free place."
                ),
                "consent_binding": (
                    "Consent binds to one exact destination; changing the destination makes "
                    "the prior consent unusable until new consent is recorded for the new "
                    "destination."
                ),
                "notice_uniqueness": (
                    "One ACTIVE notice per walker per publication version; resends increment "
                    "attempt_count on the same notice."
                ),
            },
        }

    @tool
    def search_walkers(
        self,
        name_fragment: Optional[str] = None,
        membership_status: Optional[str] = None,
        outing_reference: Optional[str] = None,
        registration_status: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """Find roster members by name fragment, standing or sign-up sheet place.

        Args:
            name_fragment: Case-insensitive fragment of first, last or display name.
            membership_status: ACTIVE, LAPSED or RESIGNED; omit for every standing.
            outing_reference: Sign-up sheet reference, e.g. OUT-2026-07-25; when given each
                row carries that walker's live registration on the sheet.
            registration_status: REGISTERED, WAITLISTED or WITHDRAWN; requires
                outing_reference and matches the walker's latest registration there.
            limit: Maximum rows returned, 1-100; defaults to 25.

        Returns:
            walkers rows with walker_reference, display_name, standing, current channels,
            contactable_channels and the optional registration object, plus total and limit.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _err("INVALID_LIMIT", "limit must be a whole number from 1 to 100.", "limit")
        if membership_status is not None and membership_status not in MEMBERSHIP_STATUSES:
            return _err(
                "INVALID_FILTER",
                "membership_status must be one of the catalog standings.",
                "membership_status",
            )
        if registration_status is not None and registration_status not in REGISTRATION_STATUSES:
            return _err(
                "INVALID_FILTER",
                "registration_status must be one of the catalog statuses.",
                "registration_status",
            )
        if registration_status is not None and outing_reference is None:
            return _err(
                "REGISTRATION_STATUS_REQUIRES_OUTING",
                "registration_status may only be used together with outing_reference.",
                "outing_reference",
            )
        outing = None
        if outing_reference is not None:
            outing = self._outing_by_reference(outing_reference)
            if outing is None:
                return _err("OUTING_NOT_FOUND", "No sign-up sheet has that reference.", "outing_reference")
        fragment = name_fragment.strip().lower() if isinstance(name_fragment, str) else None

        rows: List[dict] = []
        for walker in sorted(self.config.walkers.values(), key=lambda w: _ref_sort_key(w.walker_reference)):
            if membership_status is not None and walker.membership_status != membership_status:
                continue
            if fragment:
                haystack = " ".join(
                    [walker.first_name, walker.last_name, walker.display_name]
                ).lower()
                if fragment not in haystack:
                    continue
            registration_payload = None
            if outing is not None:
                regs = [
                    r
                    for r in self.config.registrations.values()
                    if r.outing_reference == outing.outing_reference
                    and r.walker_reference == walker.walker_reference
                ]
                regs.sort(key=lambda r: _ref_sort_key(r.registration_reference))
                live = None
                for reg in regs:
                    if reg.status in ("REGISTERED", "WAITLISTED"):
                        live = reg
                chosen = live if live is not None else (regs[-1] if regs else None)
                if registration_status is not None:
                    if chosen is None or chosen.status != registration_status:
                        continue
                if chosen is not None:
                    registration_payload = {
                        "registration_reference": chosen.registration_reference,
                        "outing_reference": chosen.outing_reference,
                        "status": chosen.status,
                        "waitlist_position": (
                            self._waitlist_rank(chosen) if chosen.status == "WAITLISTED" else None
                        ),
                    }
            reach = self._contactability(walker)
            rows.append(
                {
                    "walker_reference": walker.walker_reference,
                    "display_name": walker.display_name,
                    "membership_status": walker.membership_status,
                    "channels": [c.channel for c in self._channel_rows(walker.walker_reference) if c.record_status == "CURRENT"],
                    "contactable_channels": reach["reachable_channels"],
                    "registration": registration_payload,
                }
            )
        total = len(rows)
        return {"walkers": rows[:limit], "total": total, "limit": limit}

    @tool
    def get_walker(self, walker_reference: str) -> dict:
        """Read one walker's identity, destinations, consent rows, places and notices.

        Args:
            walker_reference: Roster identifier such as WLK-1001.

        Returns:
            The full walker record with contact_channels (including SUPERSEDED and RETIRED),
            consent_records marked effective, registrations, notices with attempts and
            receipts, and confirmations; unknown references are refused.
        """
        walker = self.config.walkers.get(walker_reference) if isinstance(walker_reference, str) else None
        if walker is None:
            return _err("WALKER_NOT_FOUND", "No walker exists with that reference.", "walker_reference")
        payload = self._walker_out(walker)
        payload["contact_channels"] = [
            self._channel_out(c) for c in self._channel_rows(walker.walker_reference)
        ]
        payload["consent_records"] = [
            self._consent_out(c) for c in self._consent_rows(walker.walker_reference)
        ]
        regs = [
            r
            for r in self.config.registrations.values()
            if r.walker_reference == walker.walker_reference
        ]
        regs.sort(key=lambda r: (r.registered_at, _ref_sort_key(r.registration_reference)))
        payload["registrations"] = [self._registration_out(r) for r in regs]
        notices = [
            n for n in self.config.notices.values() if n.walker_reference == walker.walker_reference
        ]
        notices.sort(key=lambda n: _ref_sort_key(n.notice_reference))
        payload["notices"] = [self._notice_out(n) for n in notices]
        confs = [
            c
            for c in self.config.confirmations.values()
            if c.walker_reference == walker.walker_reference
        ]
        confs.sort(key=lambda c: _ref_sort_key(c.confirmation_reference))
        payload["confirmations"] = [self._confirmation_out(c) for c in confs]
        reach = self._contactability(walker)
        payload["reachable_channels"] = reach["reachable_channels"]
        payload["preferred_channel"] = reach["preferred_channel"]
        payload["blocking_reason_codes"] = reach["blocking_reason_codes"]
        return payload

    @tool
    def get_outing_sheet(
        self,
        outing_reference: Optional[str] = None,
        outing_date: Optional[str] = None,
    ) -> dict:
        """Read one sign-up sheet with waitlist order, publications and notification coverage.

        Args:
            outing_reference: Sheet reference such as OUT-2026-07-25; supply this or outing_date.
            outing_date: Calendar date YYYY-MM-DD of the sheet, e.g. 2026-07-25.

        Returns:
            The outing, registered list in registered_at order, waitlist in registered_at
            order with waitlist_position rank, contactability counts and per-walker
            reachability (blocking_reason_codes lists blockers only when no channel is
            reachable), recorded publications newest first with is_superseded, live
            confirmations, and coverage lists against the newest publication.
        """
        if (outing_reference is None) == (outing_date is None):
            return _err(
                "SELECTOR_REQUIRED",
                "Supply exactly one of outing_reference or outing_date.",
                "outing_reference",
            )
        outing = None
        if outing_reference is not None:
            outing = self._outing_by_reference(outing_reference)
        else:
            day, error = _parse_calendar_date(outing_date, "outing_date")
            if error is not None:
                return error
            outing = self._outing_for_date(day.isoformat())
        if outing is None:
            return _err("OUTING_NOT_FOUND", "No sign-up sheet matches the supplied selector.", "outing_reference")

        registered = self._registered(outing.outing_reference)
        waitlisted = self._waitlisted(outing.outing_reference)

        def person_row(reg: Registration, with_position: bool) -> dict:
            walker = self.config.walkers.get(reg.walker_reference)
            reach = (
                self._contactability(walker)
                if walker is not None
                else {
                    "reachable_channels": [],
                    "preferred_channel": None,
                    "contactable": False,
                    "blocking_reason_codes": ["NO_DESTINATION"],
                }
            )
            row = {
                "walker_reference": reg.walker_reference,
                "display_name": walker.display_name if walker is not None else reg.walker_reference,
                "registration_reference": reg.registration_reference,
                "registered_at": reg.registered_at,
                "reachable_channels": reach["reachable_channels"],
                "preferred_channel": reach["preferred_channel"],
                "contactable": reach["contactable"],
                "blocking_reason_codes": reach["blocking_reason_codes"],
            }
            if with_position:
                row["waitlist_position"] = self._waitlist_rank(reg)
            return row

        registered_rows = [person_row(r, False) for r in registered]
        waitlist_rows = [person_row(r, True) for r in waitlisted]

        publications = self._sorted_publications(outing.outing_reference)
        newest = publications[0] if publications else None

        notices = [
            n
            for n in self.config.notices.values()
            if n.outing_reference == outing.outing_reference and n.notice_status == "ACTIVE"
        ]
        registered_refs = [r.walker_reference for r in registered]
        current_ref = newest.publication_reference if newest is not None else None
        notified_current: List[str] = []
        suppressed_current: List[str] = []
        notified_older: List[str] = []
        not_yet: List[str] = []
        for walker_ref in registered_refs:
            mine = [n for n in notices if n.walker_reference == walker_ref]
            on_current = [n for n in mine if n.publication_reference == current_ref]
            if any(n.delivery_status != "SUPPRESSED" for n in on_current):
                notified_current.append(walker_ref)
            elif any(n.delivery_status == "SUPPRESSED" for n in on_current):
                suppressed_current.append(walker_ref)
            elif mine:
                notified_older.append(walker_ref)
            else:
                not_yet.append(walker_ref)

        live_confs = [
            c
            for c in self.config.confirmations.values()
            if c.outing_reference == outing.outing_reference and c.is_live
        ]
        live_confs.sort(key=lambda c: _ref_sort_key(c.confirmation_reference))

        return {
            "outing": {
                "outing_reference": outing.outing_reference,
                "outing_date": outing.outing_date,
                "title": outing.title,
                "signup_status": outing.signup_status,
                "capacity": outing.capacity,
                "note": outing.note,
                "created_at": outing.created_at,
            },
            "registered": registered_rows,
            "waitlist": waitlist_rows,
            "contactability": {
                "registered_count": len(registered),
                "waitlist_count": len(waitlisted),
                "capacity": outing.capacity,
                "remaining_places": max(0, outing.capacity - len(registered)),
                "contactable_registered_count": sum(
                    1 for row in registered_rows if row["contactable"]
                ),
            },
            "publications": [
                {
                    "publication_reference": p.publication_reference,
                    "organizer_publication_reference": p.organizer_publication_reference,
                    "outing_version_number": p.outing_version_number,
                    "published_at": p.published_at,
                    "published_status": p.published_status,
                    "supersedes_publication_reference": p.supersedes_publication_reference,
                    "is_superseded": p.is_superseded,
                    "recorded_at": p.recorded_at,
                }
                for p in publications
            ],
            "confirmations": [self._confirmation_out(c) for c in live_confs],
            "coverage": {
                "newest_publication_reference": current_ref,
                "newest_outing_version_number": _version_int(newest.outing_version_number) if newest else None,
                "notified_on_current_version": notified_current,
                "suppressed_on_current_version": suppressed_current,
                "notified_on_older_version": notified_older,
                "not_yet_notified": not_yet,
            },
        }

    # ------------------------------------------------------------------
    # roster and consent writes
    # ------------------------------------------------------------------
    @tool
    def enroll_walker(
        self,
        first_name: str,
        last_name: str,
        joined_on: str,
        display_name: Optional[str] = None,
        home_area: Optional[str] = None,
    ) -> dict:
        """Add a new person to the club roster and issue her walker_reference.

        Args:
            first_name: Given name; required and non-blank.
            last_name: Family name; required and non-blank.
            joined_on: Calendar date the walker joined, YYYY-MM-DD; not later than the current
                America/New_York date.
            display_name: Optional name shown on reads; defaults to '<first_name> <last_name>'.
            home_area: Optional free-text home area, e.g. West Asheville.

        Returns:
            The new walker record with walker_reference, ACTIVE standing and empty
            contact_channels and consent_records, so she stays uncontactable until a
            destination and consent are recorded.
        """
        for value, field in ((first_name, "first_name"), (last_name, "last_name")):
            if not isinstance(value, str) or not value.strip():
                return _err("REQUIRED_FIELD_BLANK", f"{field} is required and must not be blank.", field)
        day, error = _parse_calendar_date(joined_on, "joined_on")
        if error is not None:
            return error
        if day > self._today_local():
            return _err(
                "JOINED_ON_IN_FUTURE",
                "joined_on must not be later than the current America/New_York date.",
                "joined_on",
            )
        if display_name is not None and not isinstance(display_name, str):
            return _err("INVALID_FIELD", "display_name must be text.", "display_name")
        if home_area is not None and not isinstance(home_area, str):
            return _err("INVALID_FIELD", "home_area must be text.", "home_area")
        first = first_name.strip()
        last = last_name.strip()
        for existing in self.config.walkers.values():
            if (
                existing.membership_status == "ACTIVE"
                and existing.first_name.lower() == first.lower()
                and existing.last_name.lower() == last.lower()
            ):
                return _err(
                    "DUPLICATE_WALKER",
                    "An ACTIVE walker with this name already exists; correct that record "
                    "instead of enrolling a duplicate.",
                    "last_name",
                )
        reference = self._next_walker_ref()
        shown = display_name.strip() if isinstance(display_name, str) and display_name.strip() else f"{first} {last}"
        walker = Walker(
            walker_reference=reference,
            first_name=first,
            last_name=last,
            display_name=shown,
            joined_on=day.isoformat(),
            home_area=home_area,
            membership_status="ACTIVE",
            standing_effective_at=self._now_text(),
            created_at=self._now_text(),
        )
        self.config.walkers[reference] = walker
        payload = self._walker_out(walker)
        payload["contact_channels"] = []
        payload["consent_records"] = []
        return payload

    @tool
    def correct_walker_identity(
        self,
        walker_reference: str,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        display_name: Optional[str] = None,
        joined_on: Optional[str] = None,
        home_area: Optional[str] = None,
    ) -> dict:
        """Repair a walker's name, join date or home area without touching consent or notices.

        Args:
            walker_reference: Walker to correct, from search_walkers, enroll_walker or
                get_outing_sheet.
            first_name: Corrected given name; omit to keep the stored value.
            last_name: Corrected family name; omit to keep the stored value.
            display_name: Corrected display name; omit to keep the stored value.
            joined_on: Corrected join date YYYY-MM-DD; not later than the current local date.
            home_area: Corrected home area; omit to keep the stored value.

        Returns:
            The corrected walker identity with corrected_fields listing what changed.
            Membership standing is not correctable here; use set_membership_standing.
        """
        walker = self.config.walkers.get(walker_reference) if isinstance(walker_reference, str) else None
        if walker is None:
            return _err("WALKER_NOT_FOUND", "No walker exists with that reference.", "walker_reference")
        updates: Dict[str, str] = {}
        for field, value in (
            ("first_name", first_name),
            ("last_name", last_name),
            ("display_name", display_name),
            ("home_area", home_area),
        ):
            if value is None:
                continue
            if not isinstance(value, str):
                return _err("INVALID_FIELD", f"{field} must be text.", field)
            if field in ("first_name", "last_name", "display_name") and not value.strip():
                return _err("REQUIRED_FIELD_BLANK", f"{field} must not be blank.", field)
            updates[field] = value.strip() if field != "home_area" else value
        if joined_on is not None:
            day, error = _parse_calendar_date(joined_on, "joined_on")
            if error is not None:
                return error
            if day > self._today_local():
                return _err(
                    "JOINED_ON_IN_FUTURE",
                    "joined_on must not be later than the current America/New_York date.",
                    "joined_on",
                )
            updates["joined_on"] = day.isoformat()
        if not updates:
            return _err(
                "NO_CORRECTABLE_FIELD",
                "Supply at least one of first_name, last_name, display_name, joined_on or home_area.",
                "walker_reference",
            )
        for field, value in updates.items():
            setattr(walker, field, value)
        payload = self._walker_out(walker)
        payload["corrected_fields"] = sorted(updates.keys())
        return payload

    @tool
    def set_membership_standing(
        self,
        walker_reference: str,
        membership_status: str,
        effective_at: Optional[str] = None,
    ) -> dict:
        """Record a walker's standing so the send gate can suppress inactive members.

        Args:
            walker_reference: Walker whose standing changes, from search_walkers or get_walker.
            membership_status: ACTIVE, LAPSED or RESIGNED.
            effective_at: UTC instant the standing takes effect, ISO 8601 with Z; defaults to
                current_time and must not be later than current_time or earlier than the
                walker's enrolment.

        Returns:
            walker_reference, display_name, membership_status, standing_effective_at and
            registrations_unchanged true; places and history are never altered.
        """
        walker = self.config.walkers.get(walker_reference) if isinstance(walker_reference, str) else None
        if walker is None:
            return _err("WALKER_NOT_FOUND", "No walker exists with that reference.", "walker_reference")
        if not isinstance(membership_status, str) or membership_status not in MEMBERSHIP_STATUSES:
            return _err(
                "INVALID_MEMBERSHIP_STATUS",
                "membership_status must be one of the catalog standings.",
                "membership_status",
            )
        now = self._now()
        if effective_at is None:
            moment = now
        else:
            moment, error = _parse_instant(effective_at, "effective_at")
            if error is not None:
                return error
        created, _ = _parse_instant(walker.created_at, "created_at")
        if moment > now or (created is not None and moment < created):
            return _err(
                "INVALID_EFFECTIVE_TIME",
                "effective_at must not be later than the current clock or earlier than the "
                "walker's enrolment.",
                "effective_at",
            )
        walker.membership_status = membership_status
        walker.standing_effective_at = _fmt(moment)
        return {
            "walker_reference": walker.walker_reference,
            "display_name": walker.display_name,
            "membership_status": walker.membership_status,
            "standing_effective_at": walker.standing_effective_at,
            "registrations_unchanged": True,
        }

    @tool
    def record_contact_channel(
        self,
        walker_reference: str,
        channel: str,
        destination: str,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Record or repair one walker's EMAIL or SMS destination.

        Args:
            walker_reference: Walker whose destination is recorded, from search_walkers or
                get_walker.
            channel: EMAIL or SMS.
            destination: EMAIL addr-spec (compared lower-cased) or SMS E.164 number such as
                +18285550142.
            reason_code: INITIAL_ENTRY, DESTINATION_CHANGED or SECRETARY_CORRECTION;
                defaults to INITIAL_ENTRY when no current row exists, else DESTINATION_CHANGED.

        Returns:
            The channel row with channel_reference, record_status and
            consent_requires_rerecording true when a prior destination was superseded, so
            sends stay blocked with DESTINATION_MISMATCH until record_consent names the new value.
        """
        walker = self.config.walkers.get(walker_reference) if isinstance(walker_reference, str) else None
        if walker is None:
            return _err("WALKER_NOT_FOUND", "No walker exists with that reference.", "walker_reference")
        if not isinstance(channel, str) or channel not in CHANNELS:
            return _err("INVALID_CHANNEL", "channel must be EMAIL or SMS.", "channel")
        if not isinstance(destination, str) or not destination.strip():
            return _err("INVALID_DESTINATION", "destination is required.", "destination")
        normalized = _normalize_destination(channel, destination)
        if not _valid_destination(channel, normalized):
            if channel == "SMS":
                message = "SMS destinations must be E.164 numbers such as +18285550142."
            else:
                message = "EMAIL destinations must be an addr-spec with a single @ and a dotted domain."
            return _err("INVALID_DESTINATION", message, "destination")
        if reason_code is not None and reason_code not in CHANNEL_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                "reason_code must be INITIAL_ENTRY, DESTINATION_CHANGED or SECRETARY_CORRECTION.",
                "reason_code",
            )
        current = self._current_channel(walker.walker_reference, channel)
        if current is not None and current.destination == normalized:
            return _err(
                "DESTINATION_UNCHANGED",
                "That destination is already the current one for this channel.",
                "destination",
            )
        prior_effective = self._effective_consent(walker.walker_reference, channel)
        superseded = None
        if current is not None:
            current.record_status = "SUPERSEDED"
            superseded = current.channel_reference
        reference = self._next_channel_ref()
        row = ContactChannel(
            channel_reference=reference,
            walker_reference=walker.walker_reference,
            channel=channel,
            destination=normalized,
            recorded_at=self._now_text(),
            record_status="CURRENT",
            reason_code=reason_code or ("INITIAL_ENTRY" if superseded is None else "DESTINATION_CHANGED"),
            supersedes_channel_reference=superseded,
        )
        self.config.contact_channels[reference] = row
        payload = self._channel_out(row)
        payload["walker_reference"] = walker.walker_reference
        payload["consent_requires_rerecording"] = prior_effective is not None or superseded is not None
        return payload

    @tool
    def retire_contact_channel(
        self,
        walker_reference: str,
        channel: str,
        reason_code: Optional[str] = None,
    ) -> dict:
        """Retire a walker's current destination on one channel while keeping the row readable.

        Args:
            walker_reference: Walker whose channel is retired.
            channel: EMAIL or SMS; the CURRENT row for this channel is retired.
            reason_code: WALKER_REQUEST or SECRETARY_CORRECTION; defaults to WALKER_REQUEST.

        Returns:
            The retired channel row with record_status RETIRED and retired_at; refused while
            an effective GRANTED consent still names that destination.
        """
        walker = self.config.walkers.get(walker_reference) if isinstance(walker_reference, str) else None
        if walker is None:
            return _err("WALKER_NOT_FOUND", "No walker exists with that reference.", "walker_reference")
        if not isinstance(channel, str) or channel not in CHANNELS:
            return _err("INVALID_CHANNEL", "channel must be EMAIL or SMS.", "channel")
        if reason_code is not None and reason_code not in RETIRE_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                "reason_code must be WALKER_REQUEST or SECRETARY_CORRECTION.",
                "reason_code",
            )
        current = self._current_channel(walker.walker_reference, channel)
        if current is None:
            return _err(
                "NO_CURRENT_DESTINATION",
                "This walker has no CURRENT destination on that channel to retire.",
                "channel",
            )
        if self._effective_consent(walker.walker_reference, channel) is not None:
            return _err(
                "LIVE_CONSENT_ON_DESTINATION",
                "Withdraw the effective consent for this destination before retiring the channel.",
                "channel",
            )
        current.record_status = "RETIRED"
        current.reason_code = reason_code or "WALKER_REQUEST"
        payload = self._channel_out(current)
        payload["walker_reference"] = walker.walker_reference
        payload["retired_at"] = self._now_text()
        return payload

    @tool
    def record_consent(
        self,
        walker_reference: str,
        channel: str,
        consent_source: str,
        evidence_reference: str,
        consented_at: Optional[str] = None,
    ) -> dict:
        """Record GRANTED consent bound to the destination currently on file.

        Args:
            walker_reference: Walker granting consent.
            channel: EMAIL or SMS; must have a CURRENT destination on file.
            consent_source: SIGNUP_FORM, PAPER_FORM, VERBAL_RECORDED, INBOUND_START_KEYWORD or
                IMPORTED_LIST.
            evidence_reference: Reference to the form, call note, inbound keyword message or
                imported list that evidences the consent.
            consented_at: UTC instant consent was given, ISO 8601 with Z; defaults to
                current_time and must not be later than it or earlier than enrolment.

        Returns:
            The new consent row with consent_record_reference, the copied
            consented_destination, record_status GRANTED and supersedes_consent_record when a
            prior row for the channel exists.
        """
        walker = self.config.walkers.get(walker_reference) if isinstance(walker_reference, str) else None
        if walker is None:
            return _err("WALKER_NOT_FOUND", "No walker exists with that reference.", "walker_reference")
        if not isinstance(channel, str) or channel not in CHANNELS:
            return _err("INVALID_CHANNEL", "channel must be EMAIL or SMS.", "channel")
        if not isinstance(consent_source, str) or consent_source not in CONSENT_SOURCES:
            return _err(
                "INVALID_CONSENT_SOURCE",
                "consent_source must be one of the catalog sources.",
                "consent_source",
            )
        if not isinstance(evidence_reference, str) or not evidence_reference.strip():
            return _err(
                "REQUIRED_FIELD_BLANK",
                "evidence_reference is required and must not be blank.",
                "evidence_reference",
            )
        current = self._current_channel(walker.walker_reference, channel)
        if current is None:
            return _err(
                "NO_CURRENT_DESTINATION",
                "Record a current destination on this channel before recording consent.",
                "channel",
            )
        if not _valid_destination(channel, current.destination):
            return _err(
                "INVALID_DESTINATION",
                "The current destination does not parse; record a valid destination first.",
                "channel",
            )
        now = self._now()
        if consented_at is None:
            moment = now
        else:
            moment, error = _parse_instant(consented_at, "consented_at")
            if error is not None:
                return error
        created, _ = _parse_instant(walker.created_at, "created_at")
        if moment > now or (created is not None and moment < created):
            return _err(
                "INVALID_CONSENT_TIME",
                "consented_at must not be later than the current clock or earlier than the "
                "walker's enrolment.",
                "consented_at",
            )
        if self._effective_consent(walker.walker_reference, channel) is not None:
            return _err(
                "CONSENT_ALREADY_GRANTED",
                "An effective GRANTED consent already exists for this channel and destination.",
                "channel",
            )
        prior = self._channel_consents(walker.walker_reference, channel)
        reference = self._next_consent_ref()
        row = ConsentRecord(
            consent_record_reference=reference,
            walker_reference=walker.walker_reference,
            channel=channel,
            consented_destination=current.destination,
            consent_source=consent_source,
            evidence_reference=evidence_reference.strip(),
            consented_at=_fmt(moment),
            record_status="GRANTED",
            supersedes_consent_record=prior[-1].consent_record_reference if prior else None,
        )
        self.config.consent_records[reference] = row
        return self._consent_out(row)

    @tool
    def withdraw_consent(
        self,
        walker_reference: str,
        withdrawn_source: str,
        channel: Optional[str] = None,
        withdrawn_reason_code: Optional[str] = None,
        withdrawn_at: Optional[str] = None,
    ) -> dict:
        """Record a walker's opt-out on one channel or on all channels.

        Args:
            walker_reference: Walker withdrawing consent.
            withdrawn_source: WALKER_REQUEST, STOP_KEYWORD, EMAIL_UNSUBSCRIBE or
                SECRETARY_OPT_OUT; a keyword or provider unsubscribe is a withdrawal.
            channel: EMAIL or SMS to withdraw only that channel; omit to withdraw every
                GRANTED channel.
            withdrawn_reason_code: Free reason code; defaults to the withdrawn_source value.
            withdrawn_at: UTC instant the withdrawal took effect, ISO 8601 with Z; defaults to
                current_time and must not be later than it or earlier than consent.

        Returns:
            walker_reference, the withdrawn consent rows and channels_blocked; the rows stay
            readable and only fresh evidence-backed consent can restore sending.
        """
        walker = self.config.walkers.get(walker_reference) if isinstance(walker_reference, str) else None
        if walker is None:
            return _err("WALKER_NOT_FOUND", "No walker exists with that reference.", "walker_reference")
        if not isinstance(withdrawn_source, str) or withdrawn_source not in WITHDRAWAL_SOURCES:
            return _err(
                "INVALID_WITHDRAWAL_SOURCE",
                "withdrawn_source must be one of the catalog withdrawal sources.",
                "withdrawn_source",
            )
        if channel is not None and (not isinstance(channel, str) or channel not in CHANNELS):
            return _err("INVALID_CHANNEL", "channel must be EMAIL or SMS.", "channel")
        if withdrawn_reason_code is not None and (
            not isinstance(withdrawn_reason_code, str) or not withdrawn_reason_code.strip()
        ):
            return _err("INVALID_REASON_CODE", "withdrawn_reason_code must be text.", "withdrawn_reason_code")
        now = self._now()
        if withdrawn_at is None:
            moment = now
        else:
            moment, error = _parse_instant(withdrawn_at, "withdrawn_at")
            if error is not None:
                return error
        if moment > now:
            return _err(
                "INVALID_WITHDRAWAL_TIME",
                "withdrawn_at must not be later than the current clock.",
                "withdrawn_at",
            )
        targets: List[ConsentRecord] = []
        for row in self._consent_rows(walker.walker_reference):
            if row.record_status != "GRANTED":
                continue
            if channel is not None and row.channel != channel:
                continue
            targets.append(row)
        if not targets:
            return _err(
                "NO_GRANTED_CONSENT",
                "No GRANTED consent row exists for this walker on the requested channel.",
                "channel" if channel is not None else "walker_reference",
            )
        for row in targets:
            consented, _ = _parse_instant(row.consented_at, "consented_at")
            if consented is not None and moment < consented:
                return _err(
                    "INVALID_WITHDRAWAL_TIME",
                    "withdrawn_at must not be earlier than the consent's consented_at.",
                    "withdrawn_at",
                )
        blocked: List[str] = []
        out: List[dict] = []
        for row in targets:
            row.record_status = "WITHDRAWN"
            row.withdrawn_at = _fmt(moment)
            row.withdrawn_source = withdrawn_source
            row.withdrawn_reason_code = (
                withdrawn_reason_code.strip() if withdrawn_reason_code else withdrawn_source
            )
            if row.channel not in blocked:
                blocked.append(row.channel)
            out.append(
                {
                    "consent_record_reference": row.consent_record_reference,
                    "channel": row.channel,
                    "consented_destination": row.consented_destination,
                    "record_status": row.record_status,
                    "withdrawn_at": row.withdrawn_at,
                    "withdrawn_source": row.withdrawn_source,
                    "withdrawn_reason_code": row.withdrawn_reason_code,
                }
            )
        return {
            "walker_reference": walker.walker_reference,
            "withdrawn": out,
            "channels_blocked": blocked,
        }

    @tool
    def retract_consent(
        self,
        consent_record_reference: str,
        retraction_reason_code: str,
        retracted_at: Optional[str] = None,
    ) -> dict:
        """Retract a GRANTED consent row recorded in clerical error, keeping it readable.

        Args:
            consent_record_reference: The GRANTED consent row to retract, from get_walker.
            retraction_reason_code: WRONG_WALKER, WRONG_CHANNEL, EVIDENCE_NEVER_GIVEN or
                SECRETARY_CORRECTION.
            retracted_at: UTC instant the retraction takes effect, ISO 8601 with Z; defaults to
                current_time and must not be later than it or earlier than consented_at.

        Returns:
            The retracted row with record_status RETRACTED and retracted_at; a withdrawn
            opt-out cannot be retracted, it needs fresh consent with new evidence.
        """
        row = (
            self.config.consent_records.get(consent_record_reference)
            if isinstance(consent_record_reference, str)
            else None
        )
        if row is None:
            return _err(
                "CONSENT_NOT_FOUND",
                "No consent record exists with that reference.",
                "consent_record_reference",
            )
        if not isinstance(retraction_reason_code, str) or retraction_reason_code not in RETRACTION_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                "retraction_reason_code must be one of the catalog retraction reasons.",
                "retraction_reason_code",
            )
        if row.record_status == "WITHDRAWN":
            return _err(
                "CONSENT_ALREADY_WITHDRAWN",
                "A withdrawn consent is an opt-out and cannot be retracted; record fresh "
                "consent with new evidence instead.",
                "consent_record_reference",
            )
        if row.record_status != "GRANTED":
            return _err(
                "CONSENT_NOT_GRANTED",
                "Only a GRANTED consent row can be retracted.",
                "consent_record_reference",
            )
        now = self._now()
        if retracted_at is None:
            moment = now
        else:
            moment, error = _parse_instant(retracted_at, "retracted_at")
            if error is not None:
                return error
        consented, _ = _parse_instant(row.consented_at, "consented_at")
        if moment > now or (consented is not None and moment < consented):
            return _err(
                "INVALID_RETRACTION_TIME",
                "retracted_at must not be later than the current clock or earlier than "
                "consented_at.",
                "retracted_at",
            )
        row.record_status = "RETRACTED"
        row.retracted_at = _fmt(moment)
        row.retraction_reason_code = retraction_reason_code
        return {
            "consent_record_reference": row.consent_record_reference,
            "walker_reference": row.walker_reference,
            "channel": row.channel,
            "consented_destination": row.consented_destination,
            "record_status": row.record_status,
            "retracted_at": row.retracted_at,
            "retraction_reason_code": row.retraction_reason_code,
        }

    # ------------------------------------------------------------------
    # sign-up sheet writes
    # ------------------------------------------------------------------
    @tool
    def create_outing_sheet(
        self,
        outing_date: str,
        title: str,
        capacity: int = 12,
        note: Optional[str] = None,
    ) -> dict:
        """Create the dated sign-up sheet for one outing with its registered-place capacity.

        Args:
            outing_date: Calendar date of the outing, YYYY-MM-DD; one sheet per date.
            title: Short label shown on reads, e.g. Saturday outing.
            capacity: Whole number of REGISTERED places, 1-99; defaults to 12.
            note: Optional secretary note about the sheet; never route or meeting-point wording.

        Returns:
            The new sheet with outing_reference OUT-<date>, signup_status OPEN, capacity and
            created_at; refused when a sheet already exists for that date.
        """
        day, error = _parse_calendar_date(outing_date, "outing_date")
        if error is not None:
            return error
        if not isinstance(title, str) or not title.strip():
            return _err("REQUIRED_FIELD_BLANK", "title is required and must not be blank.", "title")
        if not _is_int(capacity) or capacity < 1 or capacity > 99:
            return _err("INVALID_CAPACITY", "capacity must be a whole number from 1 to 99.", "capacity")
        if note is not None and not isinstance(note, str):
            return _err("INVALID_FIELD", "note must be text.", "note")
        if self._outing_for_date(day.isoformat()) is not None:
            return _err(
                "OUTING_ALREADY_EXISTS",
                "A sign-up sheet already exists for this date; update that sheet instead.",
                "outing_date",
            )
        reference = f"OUT-{day.isoformat()}"
        if reference in self.config.outings:
            return _err(
                "OUTING_ALREADY_EXISTS",
                "A sign-up sheet already exists for this date; update that sheet instead.",
                "outing_date",
            )
        outing = Outing(
            outing_reference=reference,
            outing_date=day.isoformat(),
            title=title.strip(),
            signup_status="OPEN",
            capacity=capacity,
            note=note,
            created_at=self._now_text(),
        )
        self.config.outings[reference] = outing
        return {
            "outing_reference": outing.outing_reference,
            "outing_date": outing.outing_date,
            "title": outing.title,
            "signup_status": outing.signup_status,
            "capacity": outing.capacity,
            "note": outing.note,
            "created_at": outing.created_at,
        }

    @tool
    def update_outing_sheet(
        self,
        outing_reference: str,
        signup_status: Optional[str] = None,
        capacity: Optional[int] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Close or reopen sign-up and adjust capacity or the note on an existing sheet.

        Args:
            outing_reference: Sheet to amend, from get_outing_sheet or create_outing_sheet.
            signup_status: OPEN or CLOSED; omit to leave unchanged.
            capacity: New whole-number capacity, 1-99, not below the current registered count.
            note: Replacement secretary note for the sheet; omit to leave unchanged.

        Returns:
            The updated sheet with registered_count and waitlist_count; existing registrations,
            publications and notices are untouched.
        """
        outing = self._outing_by_reference(outing_reference)
        if outing is None:
            return _err("OUTING_NOT_FOUND", "No sign-up sheet has that reference.", "outing_reference")
        registered_count = len(self._registered(outing.outing_reference))
        waitlist_count = len(self._waitlisted(outing.outing_reference))
        if signup_status is not None and signup_status not in ("OPEN", "CLOSED"):
            return _err("INVALID_SIGNUP_STATUS", "signup_status must be OPEN or CLOSED.", "signup_status")
        if capacity is not None:
            if not _is_int(capacity) or capacity < 1 or capacity > 99:
                return _err("INVALID_CAPACITY", "capacity must be a whole number from 1 to 99.", "capacity")
            if capacity < registered_count:
                return _err(
                    "CAPACITY_BELOW_REGISTERED",
                    "Capacity cannot be lower than the number of registered places; withdraw "
                    "registrations first.",
                    "capacity",
                )
        if note is not None and not isinstance(note, str):
            return _err("INVALID_FIELD", "note must be text.", "note")
        if signup_status is None and capacity is None and note is None:
            return _err(
                "NO_UPDATABLE_FIELD",
                "Supply at least one of signup_status, capacity or note.",
                "outing_reference",
            )
        if signup_status is not None:
            outing.signup_status = signup_status
        if capacity is not None:
            outing.capacity = capacity
        if note is not None:
            outing.note = note
        return {
            "outing_reference": outing.outing_reference,
            "outing_date": outing.outing_date,
            "title": outing.title,
            "signup_status": outing.signup_status,
            "capacity": outing.capacity,
            "note": outing.note,
            "registered_count": registered_count,
            "waitlist_count": waitlist_count,
        }

    @tool
    def register_walker_for_outing(
        self,
        outing_reference: str,
        walker_reference: str,
        source: str = "SECRETARY_ENTRY",
        registered_at: Optional[str] = None,
    ) -> dict:
        """Record one walker's place on a sign-up sheet, registered or waitlisted by capacity.

        Args:
            outing_reference: Sheet to register on, from get_outing_sheet.
            walker_reference: Walker signing up, from search_walkers; must be ACTIVE.
            source: WALKER_REQUEST or SECRETARY_ENTRY; defaults to SECRETARY_ENTRY.
            registered_at: UTC instant the walker signed up, ISO 8601 with Z; defaults to
                current_time and orders the waitlist.

        Returns:
            The new registration with registration_reference, status REGISTERED or WAITLISTED
            with the next waitlist_position, plus registered_count and capacity.
        """
        outing = self._outing_by_reference(outing_reference)
        if outing is None:
            return _err("OUTING_NOT_FOUND", "No sign-up sheet has that reference.", "outing_reference")
        walker = self.config.walkers.get(walker_reference) if isinstance(walker_reference, str) else None
        if walker is None:
            return _err("WALKER_NOT_FOUND", "No walker exists with that reference.", "walker_reference")
        if source is None:
            source = "SECRETARY_ENTRY"
        if not isinstance(source, str) or source not in REGISTRATION_SOURCES:
            return _err(
                "INVALID_REGISTRATION_SOURCE",
                "source must be WALKER_REQUEST or SECRETARY_ENTRY.",
                "source",
            )
        if outing.signup_status != "OPEN":
            return _err(
                "SIGNUP_CLOSED",
                "Sign-up for this outing is closed; reopen the sheet before registering.",
                "outing_reference",
            )
        if walker.membership_status != "ACTIVE":
            return _err(
                "WALKER_NOT_ACTIVE",
                "Only an ACTIVE member can be registered; set standing to ACTIVE first.",
                "walker_reference",
            )
        now = self._now()
        if registered_at is None:
            moment = now
        else:
            moment, error = _parse_instant(registered_at, "registered_at")
            if error is not None:
                return error
        if moment > now:
            return _err(
                "INVALID_REGISTERED_AT",
                "registered_at must not be later than the current clock.",
                "registered_at",
            )
        if self._live_registration(outing.outing_reference, walker.walker_reference) is not None:
            return _err(
                "DUPLICATE_REGISTRATION",
                "This walker already holds a live registered or waitlisted place on this outing.",
                "walker_reference",
            )
        registered = self._registered(outing.outing_reference)
        status = "REGISTERED" if len(registered) < outing.capacity else "WAITLISTED"
        reference = self._next_registration_ref()
        reg = Registration(
            registration_reference=reference,
            outing_reference=outing.outing_reference,
            walker_reference=walker.walker_reference,
            status=status,
            registered_at=_fmt(moment),
            waitlist_position=None,
            source=source,
        )
        self.config.registrations[reference] = reg
        if status == "WAITLISTED":
            self._renumber_waitlist(outing.outing_reference)
        payload = self._registration_out(reg)
        payload["registered_count"] = len(self._registered(outing.outing_reference))
        payload["capacity"] = outing.capacity
        return payload

    @tool
    def withdraw_registration(
        self,
        registration_reference: str,
        withdrawal_reason_code: str,
        withdrawn_at: Optional[str] = None,
    ) -> dict:
        """Record a walker's withdrawal from an outing, freeing her place for the waitlist.

        Args:
            registration_reference: Live registration to withdraw, from get_outing_sheet,
                search_walkers or register_walker_for_outing.
            withdrawal_reason_code: WALKER_REQUEST, INJURY, SCHEDULE_CONFLICT, DUPLICATE_ENTRY
                or SECRETARY_CORRECTION.
            withdrawn_at: UTC instant the withdrawal took effect, ISO 8601 with Z; defaults to
                current_time and must not be earlier than registered_at.

        Returns:
            The withdrawn row with status WITHDRAWN plus registered_count, capacity,
            waitlist_count and place_freed; no waitlisted walker is auto-promoted.
        """
        reg = (
            self.config.registrations.get(registration_reference)
            if isinstance(registration_reference, str)
            else None
        )
        if reg is None:
            return _err(
                "REGISTRATION_NOT_FOUND",
                "No registration exists with that reference.",
                "registration_reference",
            )
        if not isinstance(withdrawal_reason_code, str) or withdrawal_reason_code not in WITHDRAWAL_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                "withdrawal_reason_code must be one of the catalog withdrawal reasons.",
                "withdrawal_reason_code",
            )
        if reg.status == "WITHDRAWN":
            return _err(
                "REGISTRATION_ALREADY_WITHDRAWN",
                "This registration is already withdrawn.",
                "registration_reference",
            )
        now = self._now()
        if withdrawn_at is None:
            moment = now
        else:
            moment, error = _parse_instant(withdrawn_at, "withdrawn_at")
            if error is not None:
                return error
        registered_moment, _ = _parse_instant(reg.registered_at, "registered_at")
        if moment > now or (registered_moment is not None and moment < registered_moment):
            return _err(
                "INVALID_WITHDRAWAL_TIME",
                "withdrawn_at must not be earlier than registered_at or later than the current "
                "clock.",
                "withdrawn_at",
            )
        was_registered = reg.status == "REGISTERED"
        reg.status = "WITHDRAWN"
        reg.waitlist_position = None
        reg.withdrawn_at = _fmt(moment)
        reg.withdrawal_reason_code = withdrawal_reason_code
        if not was_registered:
            self._renumber_waitlist(reg.outing_reference)
        outing = self._outing_by_reference(reg.outing_reference)
        payload = self._registration_out(reg)
        payload["registered_count"] = len(self._registered(reg.outing_reference))
        payload["capacity"] = outing.capacity if outing is not None else None
        payload["waitlist_count"] = len(self._waitlisted(reg.outing_reference))
        payload["place_freed"] = was_registered
        return payload

    @tool
    def promote_waitlisted_walker(self, registration_reference: str) -> dict:
        """Move a waitlisted walker into a freed registered place.

        Args:
            registration_reference: Live WAITLISTED registration to promote, from
                get_outing_sheet.

        Returns:
            The registration now REGISTERED with waitlist_position cleared, promoted_at and the
            sheet's registered_count, capacity and remaining_places.
        """
        reg = (
            self.config.registrations.get(registration_reference)
            if isinstance(registration_reference, str)
            else None
        )
        if reg is None:
            return _err(
                "REGISTRATION_NOT_FOUND",
                "No registration exists with that reference.",
                "registration_reference",
            )
        if reg.status != "WAITLISTED":
            return _err(
                "NOT_WAITLISTED",
                "Only a WAITLISTED registration can be promoted.",
                "registration_reference",
            )
        outing = self._outing_by_reference(reg.outing_reference)
        if outing is None:
            return _err("OUTING_NOT_FOUND", "The sign-up sheet for this place is missing.", "registration_reference")
        registered = self._registered(outing.outing_reference)
        if len(registered) >= outing.capacity:
            return _err(
                "NO_FREE_PLACE",
                "Every registered place is taken; withdraw a registration before promoting.",
                "registration_reference",
            )
        walker = self.config.walkers.get(reg.walker_reference)
        if walker is None or walker.membership_status != "ACTIVE":
            return _err(
                "WALKER_NOT_ACTIVE",
                "Only an ACTIVE member can be promoted; the place stays free for the next "
                "waitlisted walker.",
                "registration_reference",
            )
        reg.status = "REGISTERED"
        reg.waitlist_position = None
        reg.promoted_at = self._now_text()
        self._renumber_waitlist(outing.outing_reference)
        payload = self._registration_out(reg)
        count = len(self._registered(outing.outing_reference))
        payload["registered_count"] = count
        payload["capacity"] = outing.capacity
        payload["remaining_places"] = max(0, outing.capacity - count)
        return payload

    # ------------------------------------------------------------------
    # publication mirroring
    # ------------------------------------------------------------------
    def _provider_ref(self, notice_reference: str, attempt: int) -> str:
        digits = re.sub(r"\D", "", notice_reference) or "0"
        return f"PMR-{int(digits):04d}{attempt:02d}"

    def _publication_out(self, pub: OutingPublication) -> dict:
        corrected: Dict[str, dict] = {}
        for field, value in pub.corrected_fields.items():
            if " => " in value:
                previous, current = value.split(" => ", 1)
            else:
                previous, current = value, ""
            corrected[field] = {"previous": previous, "current": current}
        return {
            "publication_reference": pub.publication_reference,
            "outing_reference": pub.outing_reference,
            "organizer_publication_reference": pub.organizer_publication_reference,
            "outing_version_number": _version_int(pub.outing_version_number),
            "published_at": pub.published_at,
            "published_status": pub.published_status,
            "supersedes_publication_reference": pub.supersedes_publication_reference,
            "is_superseded": pub.is_superseded,
            "recorded_at": pub.recorded_at,
            "corrected_fields": corrected,
        }

    def _recompute_supersession(self, outing_reference: str) -> None:
        rows = sorted(
            [p for p in self.config.publications.values() if p.outing_reference == outing_reference],
            key=lambda p: (_version_int(p.outing_version_number), _ref_sort_key(p.publication_reference)),
        )
        for index, row in enumerate(rows):
            row.is_superseded = index < len(rows) - 1
            row.supersedes_publication_reference = (
                rows[index - 1].publication_reference if index > 0 else None
            )

    @tool
    def record_outing_publication(
        self,
        outing_reference: str,
        publication_reference: str,
        outing_version_number: int,
        published_at: str,
        published_status: str,
    ) -> dict:
        """Mirror one published organizer outing version by opaque reference and number.

        Args:
            outing_reference: Sheet the published version belongs to, from get_outing_sheet.
            publication_reference: The organizer's opaque published-version reference, stored
                verbatim, e.g. OD-2026-07-25-V1.
            outing_version_number: Positive version number as published; must exceed every
                version already recorded for this outing.
            published_at: UTC instant the organizer published the version, ISO 8601 with Z; not
                later than current_time.
            published_status: OPEN or CANCELLED exactly as published.

        Returns:
            The recorded publication with publication_reference, is_superseded false and
            supersedes_publication_reference naming the version it replaced. No route, meeting
            point or start time is stored.
        """
        outing = self._outing_by_reference(outing_reference)
        if outing is None:
            return _err("OUTING_NOT_FOUND", "No sign-up sheet has that reference.", "outing_reference")
        if not isinstance(publication_reference, str) or not publication_reference.strip():
            return _err(
                "REQUIRED_FIELD_BLANK",
                "publication_reference is required and must not be blank.",
                "publication_reference",
            )
        if not _is_int(outing_version_number) or outing_version_number < 1:
            return _err(
                "INVALID_VERSION",
                "outing_version_number must be a positive whole number.",
                "outing_version_number",
            )
        if not isinstance(published_status, str) or published_status not in PUBLICATION_STATUSES:
            return _err(
                "INVALID_PUBLICATION_STATUS",
                "published_status must be OPEN or CANCELLED.",
                "published_status",
            )
        moment, error = _parse_instant(published_at, "published_at")
        if error is not None:
            return error
        if moment > self._now():
            return _err(
                "INVALID_PUBLISHED_AT",
                "published_at must not be later than the current clock.",
                "published_at",
            )
        existing = self._sorted_publications(outing.outing_reference)
        for row in existing:
            if _version_int(row.outing_version_number) == outing_version_number:
                return _err(
                    "VERSION_ALREADY_RECORDED",
                    "That outing_version_number is already recorded for this outing.",
                    "outing_version_number",
                )
        if existing and outing_version_number <= max(
            _version_int(p.outing_version_number) for p in existing
        ):
            return _err(
                "VERSION_NOT_INCREASING",
                "outing_version_number must be higher than every version already recorded for "
                "this outing.",
                "outing_version_number",
            )
        reference = self._next_publication_ref()
        pub = OutingPublication(
            publication_reference=reference,
            outing_reference=outing.outing_reference,
            organizer_publication_reference=publication_reference.strip(),
            outing_version_number=outing_version_number,
            published_at=_fmt(moment),
            published_status=published_status,
            recorded_at=self._now_text(),
        )
        self.config.publications[reference] = pub
        self._recompute_supersession(outing.outing_reference)
        return self._publication_out(pub)

    @tool
    def correct_outing_publication(
        self,
        publication_reference: str,
        organizer_publication_reference: Optional[str] = None,
        outing_version_number: Optional[int] = None,
        published_at: Optional[str] = None,
        published_status: Optional[str] = None,
    ) -> dict:
        """Repair a mirrored outing version that was recorded with wrong values.

        Args:
            publication_reference: Local publication to correct, from get_outing_sheet or
                record_outing_publication.
            organizer_publication_reference: Corrected opaque reference as published; omit to
                keep the stored value.
            outing_version_number: Corrected positive version number; must remain higher than
                every other version recorded for the outing.
            published_at: Corrected UTC publication instant, ISO 8601 with Z; not later than
                current_time.
            published_status: Corrected status, OPEN or CANCELLED.

        Returns:
            The publication with corrected_fields showing previous and current values and
            supersession recomputed; refused while any ACTIVE notice cites it.
        """
        pub = (
            self.config.publications.get(publication_reference)
            if isinstance(publication_reference, str)
            else None
        )
        if pub is None:
            return _err(
                "PUBLICATION_NOT_FOUND",
                "No recorded publication has that reference.",
                "publication_reference",
            )
        for notice in self.config.notices.values():
            if notice.publication_reference == pub.publication_reference and notice.notice_status == "ACTIVE":
                return _err(
                    "NOTICES_CITE_PUBLICATION",
                    "Void the notices sent on this publication before correcting it.",
                    "publication_reference",
                )
        changes: Dict[str, tuple] = {}
        if organizer_publication_reference is not None:
            if not isinstance(organizer_publication_reference, str) or not organizer_publication_reference.strip():
                return _err(
                    "REQUIRED_FIELD_BLANK",
                    "organizer_publication_reference must not be blank.",
                    "organizer_publication_reference",
                )
            changes["organizer_publication_reference"] = (
                pub.organizer_publication_reference,
                organizer_publication_reference.strip(),
            )
        if outing_version_number is not None:
            if not _is_int(outing_version_number) or outing_version_number < 1:
                return _err(
                    "INVALID_VERSION",
                    "outing_version_number must be a positive whole number.",
                    "outing_version_number",
                )
            others = [
                _version_int(p.outing_version_number)
                for p in self.config.publications.values()
                if p.outing_reference == pub.outing_reference
                and p.publication_reference != pub.publication_reference
            ]
            if others and outing_version_number <= max(others):
                return _err(
                    "VERSION_NOT_INCREASING",
                    "outing_version_number must remain higher than every other version recorded "
                    "for the outing.",
                    "outing_version_number",
                )
            changes["outing_version_number"] = (_version_int(pub.outing_version_number), outing_version_number)
        if published_at is not None:
            moment, error = _parse_instant(published_at, "published_at")
            if error is not None:
                return error
            if moment > self._now():
                return _err(
                    "INVALID_PUBLISHED_AT",
                    "published_at must not be later than the current clock.",
                    "published_at",
                )
            changes["published_at"] = (pub.published_at, _fmt(moment))
        if published_status is not None:
            if not isinstance(published_status, str) or published_status not in PUBLICATION_STATUSES:
                return _err(
                    "INVALID_PUBLICATION_STATUS",
                    "published_status must be OPEN or CANCELLED.",
                    "published_status",
                )
            changes["published_status"] = (pub.published_status, published_status)
        if not changes:
            return _err(
                "NO_CORRECTABLE_FIELD",
                "Supply at least one corrected field.",
                "publication_reference",
            )
        for field, (previous, current) in changes.items():
            setattr(pub, field, current)
            pub.corrected_fields[field] = f"{previous} => {current}"
        self.config.publications[pub.publication_reference] = OutingPublication(**pub.model_dump())
        pub = self.config.publications[pub.publication_reference]
        self._recompute_supersession(pub.outing_reference)
        return self._publication_out(pub)

    # ------------------------------------------------------------------
    # notices
    # ------------------------------------------------------------------
    @tool
    def send_outing_notice(self, outing_reference: str, publication_reference: str) -> dict:
        """Send the newest recorded outing version to every registered walker.

        Args:
            outing_reference: Sheet whose publication is sent, from get_outing_sheet.
            publication_reference: Recorded publication to send; must be the newest recorded
                version for the outing.

        Returns:
            notices_created, sent, suppressed, skipped_existing counts and the notice rows with
            notice_reference, walker_reference, channel, destination_used, delivery_status and
            blocking_reason_codes. Suppressed notices record why no message was sent.
        """
        outing = self._outing_by_reference(outing_reference)
        if outing is None:
            return _err("OUTING_NOT_FOUND", "No sign-up sheet has that reference.", "outing_reference")
        pub = (
            self.config.publications.get(publication_reference)
            if isinstance(publication_reference, str)
            else None
        )
        if pub is None or pub.outing_reference != outing.outing_reference:
            return _err(
                "PUBLICATION_NOT_FOUND",
                "No recorded publication on this outing has that reference.",
                "publication_reference",
            )
        if pub.is_superseded:
            return _err(
                "PUBLICATION_SUPERSEDED",
                "A newer version is recorded for this outing; send the newest version instead.",
                "publication_reference",
            )
        created: List[dict] = []
        sent = 0
        suppressed = 0
        skipped = 0
        for reg in self._registered(outing.outing_reference):
            walker = self.config.walkers.get(reg.walker_reference)
            if walker is None:
                continue
            already = [
                n
                for n in self._notices_for(outing.outing_reference, reg.walker_reference)
                if n.publication_reference == pub.publication_reference and n.notice_status == "ACTIVE"
            ]
            if already:
                skipped += 1
                continue
            reach = self._contactability(walker)
            reference = self._next_notice_ref()
            notice = Notice(
                notice_reference=reference,
                outing_reference=outing.outing_reference,
                publication_reference=pub.publication_reference,
                outing_version_number=_version_int(pub.outing_version_number),
                walker_reference=walker.walker_reference,
                registration_reference=reg.registration_reference,
            )
            if reach["contactable"]:
                channel = reach["preferred_channel"]
                current = self._current_channel(walker.walker_reference, channel)
                notice.channel = channel
                notice.destination_used = current.destination if current is not None else None
                notice.attempt_count = 1
                notice.sent_at = self._now_text()
                notice.delivery_status = "QUEUED"
                notice.provider_message_reference = self._provider_ref(reference, 1)
                notice.attempts.append(
                    NoticeAttempt(
                        attempt_number=1,
                        channel=channel,
                        destination=notice.destination_used,
                        sent_at=notice.sent_at,
                        provider_message_reference=notice.provider_message_reference,
                        initial_status="QUEUED",
                    )
                )
                sent += 1
            else:
                notice.delivery_status = "SUPPRESSED"
                notice.attempt_count = 0
                notice.blocking_reason_codes = list(reach["blocking_reason_codes"])
                notice.suppression_details = [
                    SuppressionDetail(channel=channel, reason_codes=list(codes))
                    for channel, codes in reach["blocking_by_channel"].items()
                ]
                suppressed += 1
            self.config.notices[reference] = notice
            created.append(
                {
                    "notice_reference": notice.notice_reference,
                    "walker_reference": notice.walker_reference,
                    "registration_reference": notice.registration_reference,
                    "channel": notice.channel,
                    "destination_used": notice.destination_used,
                    "delivery_status": notice.delivery_status,
                    "provider_message_reference": notice.provider_message_reference,
                    "attempt_count": notice.attempt_count,
                    "blocking_reason_codes": list(notice.blocking_reason_codes),
                }
            )
        return {
            "outing_reference": outing.outing_reference,
            "publication_reference": pub.publication_reference,
            "outing_version_number": _version_int(pub.outing_version_number),
            "notices_created": len(created),
            "sent": sent,
            "suppressed": suppressed,
            "skipped_existing": skipped,
            "notices": created,
        }

    @tool
    def list_notices(
        self,
        outing_reference: Optional[str] = None,
        walker_reference: Optional[str] = None,
        publication_reference: Optional[str] = None,
        outing_version_number: Optional[int] = None,
        delivery_status: Optional[str] = None,
        notice_status: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """List per-walker notices with full attempt and receipt history.

        Args:
            outing_reference: Limit to one sign-up sheet, e.g. OUT-2026-07-25.
            walker_reference: Limit to one walker's notices.
            publication_reference: Limit to notices citing one recorded publication.
            outing_version_number: Limit to notices carrying this version number.
            delivery_status: QUEUED, SENT, DELIVERED, DEFERRED, BOUNCED, UNDELIVERED, FAILED or
                SUPPRESSED.
            notice_status: ACTIVE or VOIDED; omit to include both.
            limit: Maximum notices returned, 1-100; defaults to 50.

        Returns:
            notices newest first with attempts and receipts arrays, plus total and limit; every
            suppressed notice carries its blocking_reason_codes.
        """
        if not _is_int(limit) or limit < 1 or limit > 100:
            return _err("INVALID_LIMIT", "limit must be a whole number from 1 to 100.", "limit")
        if delivery_status is not None and delivery_status not in DELIVERY_STATUSES:
            return _err(
                "INVALID_FILTER",
                "delivery_status must be one of the catalog values.",
                "delivery_status",
            )
        if notice_status is not None and notice_status not in ("ACTIVE", "VOIDED"):
            return _err("INVALID_FILTER", "notice_status must be ACTIVE or VOIDED.", "notice_status")
        if outing_version_number is not None and not _is_int(outing_version_number):
            return _err(
                "INVALID_FILTER",
                "outing_version_number must be a whole number.",
                "outing_version_number",
            )
        rows = list(self.config.notices.values())
        if outing_reference is not None:
            outing = self._outing_by_reference(outing_reference)
            if outing is None:
                return _err("OUTING_NOT_FOUND", "No sign-up sheet has that reference.", "outing_reference")
            rows = [n for n in rows if n.outing_reference == outing.outing_reference]
        if walker_reference is not None:
            rows = [n for n in rows if n.walker_reference == walker_reference]
        if publication_reference is not None:
            rows = [n for n in rows if n.publication_reference == publication_reference]
        if outing_version_number is not None:
            rows = [n for n in rows if _version_int(n.outing_version_number) == outing_version_number]
        if delivery_status is not None:
            rows = [n for n in rows if n.delivery_status == delivery_status]
        if notice_status is not None:
            rows = [n for n in rows if n.notice_status == notice_status]
        rows.sort(key=lambda n: _ref_sort_key(n.notice_reference), reverse=True)
        return {
            "notices": [self._notice_out(n) for n in rows[:limit]],
            "total": len(rows),
            "limit": limit,
        }

    def _find_notice_for_receipt(self, receipt_reference: str):
        for notice in self.config.notices.values():
            for receipt in notice.receipts:
                if receipt.receipt_reference == receipt_reference:
                    return notice, receipt
        return None, None

    def _check_receipt_fields(self, receipt_status, failure_code):
        if not isinstance(receipt_status, str) or receipt_status not in RECEIPT_STATUSES:
            return _err(
                "INVALID_RECEIPT_STATUS",
                "receipt_status must be SENT, DELIVERED, DEFERRED, BOUNCED, UNDELIVERED or FAILED.",
                "receipt_status",
            )
        needs_code = receipt_status in ("DEFERRED", "BOUNCED", "UNDELIVERED", "FAILED")
        if needs_code:
            if not isinstance(failure_code, str) or failure_code not in FAILURE_CODES:
                return _err(
                    "FAILURE_CODE_REQUIRED",
                    f"failure_code is required for {receipt_status} and must be a catalog code.",
                    "failure_code",
                )
            if receipt_status == "DEFERRED" and failure_code not in RETRYABLE_FAILURE_CODES:
                return _err(
                    "NON_RETRYABLE_DEFERRAL",
                    "A DEFERRED receipt needs a retryable failure code.",
                    "failure_code",
                )
            if receipt_status == "BOUNCED" and failure_code not in (
                "ADDRESS_REJECTED",
                "OPTED_OUT_AT_PROVIDER",
                "LANDLINE_DESTINATION",
            ):
                return _err(
                    "NON_TERMINAL_BOUNCE",
                    "A BOUNCED receipt needs a terminal bounce code such as ADDRESS_REJECTED "
                    "or OPTED_OUT_AT_PROVIDER.",
                    "failure_code",
                )
        elif failure_code is not None:
            return _err(
                "UNEXPECTED_FAILURE_CODE",
                "failure_code must be omitted for SENT and DELIVERED receipts.",
                "failure_code",
            )
        return None

    def _derive_delivery_status(self, notice: Notice) -> None:
        live = [r for r in notice.receipts if not r.corrected]
        if live:
            newest = live[-1]
            notice.delivery_status = newest.receipt_status
            notice.failure_code = newest.failure_code
            notice.last_receipt_at = newest.receipt_at
            return
        notice.delivery_status = "QUEUED"
        notice.failure_code = None
        notice.last_receipt_at = None

    @tool
    def record_delivery_receipt(
        self,
        notice_reference: str,
        receipt_status: str,
        provider_message_reference: str,
        failure_code: Optional[str] = None,
        attempt_number: Optional[int] = None,
        receipt_at: Optional[str] = None,
    ) -> dict:
        """Record a provider receipt against one notice attempt.

        Args:
            notice_reference: Notice the receipt belongs to, from list_notices or
                send_outing_notice.
            receipt_status: SENT, DELIVERED, DEFERRED, BOUNCED, UNDELIVERED or FAILED.
            provider_message_reference: Provider reference reported with the receipt; must match
                the attempt's reference.
            failure_code: Required for DEFERRED, BOUNCED, UNDELIVERED and FAILED and must be
                omitted for SENT and DELIVERED.
            attempt_number: Attempt the receipt refers to; defaults to the latest attempt.
            receipt_at: UTC instant the provider reported the receipt, ISO 8601 with Z; defaults
                to current_time and must not precede the attempt's send.

        Returns:
            notice_reference, receipt_reference, the re-derived delivery_status and
            failure_code, last_receipt_at and resend_eligible for the notice.
        """
        notice = (
            self.config.notices.get(notice_reference) if isinstance(notice_reference, str) else None
        )
        if notice is None:
            return _err("NOTICE_NOT_FOUND", "No notice exists with that reference.", "notice_reference")
        if notice.notice_status == "VOIDED":
            return _err(
                "NOTICE_VOIDED",
                "This notice is voided and accepts no further receipt.",
                "notice_reference",
            )
        if notice.delivery_status == "SUPPRESSED":
            return _err(
                "NOTICE_SUPPRESSED",
                "A suppressed notice has no provider message; repair the cause and void it first.",
                "notice_reference",
            )
        if notice.delivery_status in TERMINAL_NOTICE_STATUSES:
            return _err(
                "TERMINAL_STATUS",
                "A delivered or bounced notice accepts no further receipt; use "
                "correct_delivery_receipt for a mistaken receipt.",
                "receipt_status",
            )
        invalid = self._check_receipt_fields(receipt_status, failure_code)
        if invalid is not None:
            return invalid
        if not notice.attempts:
            return _err("NO_ATTEMPT", "This notice has no send attempt to receipt.", "notice_reference")
        if attempt_number is None:
            attempt = notice.attempts[-1]
        else:
            if not _is_int(attempt_number):
                return _err("INVALID_ATTEMPT", "attempt_number must be a whole number.", "attempt_number")
            attempt = next((a for a in notice.attempts if a.attempt_number == attempt_number), None)
            if attempt is None:
                return _err("ATTEMPT_NOT_FOUND", "No attempt carries that number.", "attempt_number")
        if not isinstance(provider_message_reference, str) or not provider_message_reference.strip():
            return _err(
                "REQUIRED_FIELD_BLANK",
                "provider_message_reference is required.",
                "provider_message_reference",
            )
        if provider_message_reference.strip() != attempt.provider_message_reference:
            return _err(
                "PROVIDER_REFERENCE_MISMATCH",
                "provider_message_reference must equal the reference recorded for that attempt.",
                "provider_message_reference",
            )
        now = self._now()
        if receipt_at is None:
            moment = now
        else:
            moment, error = _parse_instant(receipt_at, "receipt_at")
            if error is not None:
                return error
        sent, _ = _parse_instant(attempt.sent_at, "sent_at")
        if moment > now or (sent is not None and moment < sent):
            return _err(
                "INVALID_RECEIPT_TIME",
                "receipt_at must not precede the attempt's send or follow the current clock.",
                "receipt_at",
            )
        reference = self._next_receipt_ref()
        notice.receipts.append(
            DeliveryReceipt(
                receipt_reference=reference,
                attempt_number=attempt.attempt_number,
                receipt_status=receipt_status,
                failure_code=failure_code,
                receipt_at=_fmt(moment),
                provider_message_reference=attempt.provider_message_reference,
            )
        )
        self._derive_delivery_status(notice)
        return {
            "notice_reference": notice.notice_reference,
            "receipt_reference": reference,
            "attempt_number": attempt.attempt_number,
            "receipt_status": receipt_status,
            "failure_code": failure_code,
            "receipt_at": _fmt(moment),
            "delivery_status": notice.delivery_status,
            "resend_eligible": notice.delivery_status in RETRYABLE_STATUSES
            and notice.failure_code in RETRYABLE_FAILURE_CODES,
            "last_receipt_at": notice.last_receipt_at,
        }

    @tool
    def correct_delivery_receipt(
        self,
        receipt_reference: str,
        receipt_status: str,
        failure_code: Optional[str] = None,
        provider_message_reference: Optional[str] = None,
        corrected_at: Optional[str] = None,
    ) -> dict:
        """Correct a mistaken receipt while keeping the original and the correction readable.

        Args:
            receipt_reference: The mistaken receipt to correct, from list_notices.
            receipt_status: Corrected outcome: SENT, DELIVERED, DEFERRED, BOUNCED, UNDELIVERED or
                FAILED.
            failure_code: Corrected failure code where the corrected status requires one; omit
                for SENT and DELIVERED.
            provider_message_reference: Corrected provider reference; defaults to the reference on
                the original receipt.
            corrected_at: UTC instant the correction is recorded, ISO 8601 with Z; defaults to
                current_time and must not precede the original receipt.

        Returns:
            The new receipt with corrects_receipt_reference, the re-derived delivery_status and
            failure_code, and resend_eligible for the notice.
        """
        notice, receipt = self._find_notice_for_receipt(
            receipt_reference if isinstance(receipt_reference, str) else ""
        )
        if notice is None or receipt is None:
            return _err(
                "RECEIPT_NOT_FOUND",
                "No receipt exists with that reference.",
                "receipt_reference",
            )
        if receipt.corrected:
            return _err(
                "RECEIPT_ALREADY_CORRECTED",
                "This receipt has already been corrected; correct the replacement receipt instead.",
                "receipt_reference",
            )
        if notice.notice_status == "VOIDED":
            return _err(
                "NOTICE_VOIDED",
                "A voided notice's receipts cannot be corrected.",
                "receipt_reference",
            )
        invalid = self._check_receipt_fields(receipt_status, failure_code)
        if invalid is not None:
            return invalid
        now = self._now()
        if corrected_at is None:
            moment = now
        else:
            moment, error = _parse_instant(corrected_at, "corrected_at")
            if error is not None:
                return error
        original, _ = _parse_instant(receipt.receipt_at, "receipt_at")
        if moment > now or (original is not None and moment < original):
            return _err(
                "INVALID_CORRECTION_TIME",
                "corrected_at must not precede the original receipt or follow the current clock.",
                "corrected_at",
            )
        reference = provider_message_reference
        if reference is None:
            reference = receipt.provider_message_reference
        elif not isinstance(reference, str) or not reference.strip():
            return _err(
                "REQUIRED_FIELD_BLANK",
                "provider_message_reference must not be blank.",
                "provider_message_reference",
            )
        receipt.corrected = True
        new_reference = self._next_receipt_ref()
        notice.receipts.append(
            DeliveryReceipt(
                receipt_reference=new_reference,
                attempt_number=receipt.attempt_number,
                receipt_status=receipt_status,
                failure_code=failure_code,
                receipt_at=_fmt(moment),
                provider_message_reference=reference,
                corrects_receipt_reference=receipt.receipt_reference,
            )
        )
        self._derive_delivery_status(notice)
        return {
            "notice_reference": notice.notice_reference,
            "corrects_receipt_reference": receipt.receipt_reference,
            "receipt_reference": new_reference,
            "attempt_number": receipt.attempt_number,
            "receipt_status": receipt_status,
            "failure_code": failure_code,
            "receipt_at": _fmt(moment),
            "delivery_status": notice.delivery_status,
            "resend_eligible": notice.delivery_status in RETRYABLE_STATUSES
            and notice.failure_code in RETRYABLE_FAILURE_CODES,
        }

    @tool
    def resend_notice(self, notice_reference: str) -> dict:
        """Retry one notice whose provider outcome is retryable.

        Args:
            notice_reference: Notice to retry, from list_notices.

        Returns:
            The same notice with attempt_count incremented, a new sent_at and
            provider_message_reference, delivery_status QUEUED and failure_code cleared;
            membership, live registration, newest version and destination-bound consent are
            re-checked first.
        """
        notice = (
            self.config.notices.get(notice_reference) if isinstance(notice_reference, str) else None
        )
        if notice is None:
            return _err("NOTICE_NOT_FOUND", "No notice exists with that reference.", "notice_reference")
        if notice.notice_status == "VOIDED":
            return _err(
                "NOTICE_VOIDED",
                "A voided notice cannot be resent; send the version again instead.",
                "notice_reference",
            )
        if notice.delivery_status == "SUPPRESSED":
            return _err(
                "NOTICE_SUPPRESSED",
                "A suppressed notice was never sent; void it and send the version again.",
                "notice_reference",
            )
        if notice.delivery_status not in RETRYABLE_STATUSES or (
            notice.failure_code not in RETRYABLE_FAILURE_CODES
        ):
            return _err(
                "NOT_RETRYABLE",
                "This notice's outcome is not retryable; void it and send the version again if "
                "needed.",
                "notice_reference",
            )
        pub = self.config.publications.get(notice.publication_reference)
        if pub is None or pub.is_superseded:
            return _err(
                "PUBLICATION_SUPERSEDED",
                "A newer version is recorded for this outing; send the newest version instead.",
                "notice_reference",
            )
        walker = self.config.walkers.get(notice.walker_reference)
        if walker is None or walker.membership_status != "ACTIVE":
            return _err(
                "WALKER_NOT_ACTIVE",
                "The walker is no longer ACTIVE; the notice cannot be resent.",
                "notice_reference",
            )
        reg = self.config.registrations.get(notice.registration_reference)
        if reg is None or reg.status != "REGISTERED":
            return _err(
                "WALKER_NOT_REGISTERED",
                "The walker no longer holds a REGISTERED place on this outing.",
                "notice_reference",
            )
        channel = notice.channel
        if channel not in CHANNELS or self._effective_consent(walker.walker_reference, channel) is None:
            return _err(
                "CONSENT_NOT_EFFECTIVE",
                "No effective GRANTED consent names the current destination on this channel.",
                "notice_reference",
            )
        current = self._current_channel(walker.walker_reference, channel)
        if current is None:
            return _err(
                "NO_CURRENT_DESTINATION",
                "The channel has no CURRENT destination; record one and record consent.",
                "notice_reference",
            )
        attempt_number = (notice.attempts[-1].attempt_number if notice.attempts else 0) + 1
        reference = self._provider_ref(notice.notice_reference, attempt_number)
        sent_at = self._now_text()
        notice.attempts.append(
            NoticeAttempt(
                attempt_number=attempt_number,
                channel=channel,
                destination=current.destination,
                sent_at=sent_at,
                provider_message_reference=reference,
                initial_status="QUEUED",
            )
        )
        notice.attempt_count = attempt_number
        notice.channel = channel
        notice.destination_used = current.destination
        notice.sent_at = sent_at
        notice.provider_message_reference = reference
        notice.delivery_status = "QUEUED"
        notice.failure_code = None
        return {
            "notice_reference": notice.notice_reference,
            "walker_reference": notice.walker_reference,
            "channel": notice.channel,
            "destination_used": notice.destination_used,
            "attempt_count": notice.attempt_count,
            "sent_at": notice.sent_at,
            "provider_message_reference": notice.provider_message_reference,
            "delivery_status": notice.delivery_status,
            "failure_code": notice.failure_code,
        }

    @tool
    def void_notice(self, notice_reference: str, void_reason_code: str) -> dict:
        """Void a mis-sent or blocked notice so it stops counting toward coverage.

        Args:
            notice_reference: ACTIVE notice to void, from list_notices.
            void_reason_code: WRONG_WALKER, WRONG_VERSION, WRONG_DESTINATION or
                SECRETARY_CORRECTION.

        Returns:
            The notice with notice_status VOIDED, void_reason_code, voided_at and
            counts_toward_coverage false; attempts and receipts stay readable and
            send_outing_notice can then create a fresh notice on the same version.
        """
        notice = (
            self.config.notices.get(notice_reference) if isinstance(notice_reference, str) else None
        )
        if notice is None:
            return _err("NOTICE_NOT_FOUND", "No notice exists with that reference.", "notice_reference")
        if notice.notice_status == "VOIDED":
            return _err("NOTICE_ALREADY_VOIDED", "This notice is already voided.", "notice_reference")
        if not isinstance(void_reason_code, str) or void_reason_code not in VOID_REASON_CODES:
            return _err(
                "INVALID_REASON_CODE",
                "void_reason_code must be one of the catalog void reasons.",
                "void_reason_code",
            )
        notice.notice_status = "VOIDED"
        notice.void_reason_code = void_reason_code
        notice.voided_at = self._now_text()
        return {
            "notice_reference": notice.notice_reference,
            "outing_reference": notice.outing_reference,
            "publication_reference": notice.publication_reference,
            "outing_version_number": notice.outing_version_number,
            "walker_reference": notice.walker_reference,
            "notice_status": notice.notice_status,
            "void_reason_code": notice.void_reason_code,
            "voided_at": notice.voided_at,
            "counts_toward_coverage": False,
        }

    @tool
    def record_walker_confirmation(
        self,
        outing_reference: str,
        walker_reference: str,
        standing: str,
        source: str = "WALKER_REPLY",
        recorded_at: Optional[str] = None,
    ) -> dict:
        """Record a walker's CONFIRMED or DECLINED answer for one outing.

        Args:
            outing_reference: Sheet the answer refers to, from get_outing_sheet.
            walker_reference: Walker who answered; must hold a live REGISTERED or WAITLISTED
                place.
            standing: CONFIRMED or DECLINED.
            source: WALKER_REPLY or SECRETARY_ENTRY; defaults to WALKER_REPLY.
            recorded_at: UTC instant the answer was received, ISO 8601 with Z; defaults to
                current_time and must not be later than it.

        Returns:
            The new confirmation with confirmation_reference, the superseded earlier answer if
            any, and registration_status_unchanged; registration, capacity and notices are
            untouched.
        """
        outing = self._outing_by_reference(outing_reference)
        if outing is None:
            return _err("OUTING_NOT_FOUND", "No sign-up sheet has that reference.", "outing_reference")
        walker = self.config.walkers.get(walker_reference) if isinstance(walker_reference, str) else None
        if walker is None:
            return _err("WALKER_NOT_FOUND", "No walker exists with that reference.", "walker_reference")
        if not isinstance(standing, str) or standing not in CONFIRMATION_STANDINGS:
            return _err(
                "INVALID_STANDING",
                "standing must be CONFIRMED or DECLINED.",
                "standing",
            )
        if source is None:
            source = "WALKER_REPLY"
        if not isinstance(source, str) or source not in CONFIRMATION_SOURCES:
            return _err(
                "INVALID_CONFIRMATION_SOURCE",
                "source must be WALKER_REPLY or SECRETARY_ENTRY.",
                "source",
            )
        reg = self._live_registration(outing.outing_reference, walker.walker_reference)
        if reg is None:
            return _err(
                "NO_LIVE_REGISTRATION",
                "This walker has no live registered or waitlisted place on the outing.",
                "walker_reference",
            )
        now = self._now()
        if recorded_at is None:
            moment = now
        else:
            moment, error = _parse_instant(recorded_at, "recorded_at")
            if error is not None:
                return error
        if moment > now:
            return _err(
                "INVALID_RECORDED_AT",
                "recorded_at must not be later than the current clock.",
                "recorded_at",
            )
        previous = self._live_confirmation(outing.outing_reference, walker.walker_reference)
        if previous is not None:
            previous.is_live = False
        reference = self._next_confirmation_ref()
        row = Confirmation(
            confirmation_reference=reference,
            outing_reference=outing.outing_reference,
            walker_reference=walker.walker_reference,
            standing=standing,
            source=source,
            recorded_at=_fmt(moment),
            supersedes_confirmation_reference=(
                previous.confirmation_reference if previous is not None else None
            ),
            is_live=True,
        )
        self.config.confirmations[reference] = row
        payload = self._confirmation_out(row)
        payload["registration_status_unchanged"] = reg.status
        return payload


def advance(state: dict, new_time: str) -> dict:
    """Advance the roster clock; the runtime owns time."""
    updated = dict(state)
    updated["current_time"] = new_time
    return updated


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Check domain invariants Seed and Advance must not break."""
    walkers = after.get("walkers", {}) or {}
    channels = after.get("contact_channels", {}) or {}
    consents = after.get("consent_records", {}) or {}
    outings = after.get("outings", {}) or {}
    registrations = after.get("registrations", {}) or {}
    publications = after.get("publications", {}) or {}
    notices = after.get("notices", {}) or {}
    confirmations = after.get("confirmations", {}) or {}

    for key, row in walkers.items():
        if row.get("walker_reference") != key:
            raise ValueError(
                f"walker {key}: walker_reference field must equal the collection key, "
                f"found {row.get('walker_reference')!r}."
            )
    for key, row in channels.items():
        if row.get("channel_reference") != key:
            raise ValueError(
                f"contact channel {key}: channel_reference field must equal the collection key."
            )
        if row.get("walker_reference") not in walkers:
            raise ValueError(
                f"contact channel {key}: walker_reference {row.get('walker_reference')!r} does "
                f"not exist; use one of {sorted(walkers)[:5]}."
            )
    for key, row in consents.items():
        if row.get("consent_record_reference") != key:
            raise ValueError(
                f"consent {key}: consent_record_reference field must equal the collection key."
            )
        if row.get("walker_reference") not in walkers:
            raise ValueError(
                f"consent {key}: walker_reference {row.get('walker_reference')!r} does not exist."
            )
        if row.get("record_status") not in CONSENT_STATUSES:
            raise ValueError(
                f"consent {key}: record_status must be one of {CONSENT_STATUSES}."
            )
    current_by_channel: Dict[tuple, List[str]] = {}
    for key, row in channels.items():
        if row.get("record_status") == "CURRENT":
            pair = (row.get("walker_reference"), row.get("channel"))
            current_by_channel.setdefault(pair, []).append(key)
    for pair, keys in current_by_channel.items():
        if len(keys) > 1:
            raise ValueError(
                f"walker {pair[0]}: channel {pair[1]} has more than one CURRENT destination "
                f"({sorted(keys)}); mark all but one SUPERSEDED or RETIRED."
            )
    for key, row in outings.items():
        if row.get("outing_reference") != key:
            raise ValueError(f"outing {key}: outing_reference field must equal the collection key.")
        if not isinstance(row.get("capacity"), int) or row.get("capacity") < 1:
            raise ValueError(f"outing {key}: capacity must be a positive whole number.")
    live_pairs = set()
    for key, row in registrations.items():
        if row.get("registration_reference") != key:
            raise ValueError(
                f"registration {key}: registration_reference field must equal the collection key."
            )
        if row.get("outing_reference") not in outings:
            raise ValueError(
                f"registration {key}: outing_reference {row.get('outing_reference')!r} does not "
                f"exist in outings."
            )
        if row.get("walker_reference") not in walkers:
            raise ValueError(
                f"registration {key}: walker_reference {row.get('walker_reference')!r} does not "
                f"exist."
            )
        if row.get("status") not in REGISTRATION_STATUSES:
            raise ValueError(f"registration {key}: status must be one of {REGISTRATION_STATUSES}.")
        if row.get("status") in ("REGISTERED", "WAITLISTED"):
            pair = (row.get("outing_reference"), row.get("walker_reference"))
            if pair in live_pairs:
                raise ValueError(
                    f"registration {key}: walker {pair[1]} already holds a live place on "
                    f"outing {pair[0]}; only one live registration per walker per outing."
                )
            live_pairs.add(pair)
    for outing_key, outing in outings.items():
        registered = [
            r for r in registrations.values()
            if r.get("outing_reference") == outing_key and r.get("status") == "REGISTERED"
        ]
        if len(registered) > outing.get("capacity", 0):
            raise ValueError(
                f"outing {outing_key}: {len(registered)} REGISTERED places exceed capacity "
                f"{outing.get('capacity')}; withdraw registrations or raise capacity."
            )
    versions: Dict[str, List[int]] = {}
    for key, row in publications.items():
        if row.get("publication_reference") != key:
            raise ValueError(
                f"publication {key}: publication_reference field must equal the collection key."
            )
        if row.get("outing_reference") not in outings:
            raise ValueError(
                f"publication {key}: outing_reference {row.get('outing_reference')!r} does not exist."
            )
        if row.get("published_status") not in PUBLICATION_STATUSES:
            raise ValueError(
                f"publication {key}: published_status must be one of {PUBLICATION_STATUSES}."
            )
        number = row.get("outing_version_number")
        if not isinstance(number, int) or isinstance(number, bool) or number < 1:
            raise ValueError(
                f"publication {key}: outing_version_number must be a positive whole number, "
                f"found {number!r}."
            )
        versions.setdefault(row.get("outing_reference"), []).append(number)
    for outing_key, numbers in versions.items():
        if len(set(numbers)) != len(numbers):
            raise ValueError(
                f"outing {outing_key}: outing_version_number values must be unique, found {sorted(numbers)}."
            )
    active_slots = set()
    for key, row in notices.items():
        if row.get("notice_reference") != key:
            raise ValueError(f"notice {key}: notice_reference field must equal the collection key.")
        if row.get("publication_reference") not in publications:
            raise ValueError(
                f"notice {key}: publication_reference {row.get('publication_reference')!r} does "
                f"not exist."
            )
        if row.get("walker_reference") not in walkers:
            raise ValueError(
                f"notice {key}: walker_reference {row.get('walker_reference')!r} does not exist."
            )
        if row.get("notice_status") == "ACTIVE":
            slot = (row.get("walker_reference"), row.get("publication_reference"))
            if slot in active_slots:
                raise ValueError(
                    f"notice {key}: walker {slot[0]} already has an ACTIVE notice on "
                    f"publication {slot[1]}; void the earlier notice first."
                )
            active_slots.add(slot)
        if row.get("delivery_status") not in DELIVERY_STATUSES:
            raise ValueError(
                f"notice {key}: delivery_status must be one of {DELIVERY_STATUSES}."
            )
    live_answers = set()
    for key, row in confirmations.items():
        if row.get("confirmation_reference") != key:
            raise ValueError(
                f"confirmation {key}: confirmation_reference field must equal the collection key."
            )
        if row.get("outing_reference") not in outings:
            raise ValueError(
                f"confirmation {key}: outing_reference {row.get('outing_reference')!r} does not exist."
            )
        if row.get("walker_reference") not in walkers:
            raise ValueError(
                f"confirmation {key}: walker_reference {row.get('walker_reference')!r} does not exist."
            )
        if row.get("is_live"):
            slot = (row.get("outing_reference"), row.get("walker_reference"))
            if slot in live_answers:
                raise ValueError(
                    f"confirmation {key}: walker {slot[1]} already has a live answer on outing "
                    f"{slot[0]}; mark the earlier row not live."
                )
            live_answers.add(slot)


TOOL_CLASS = WalkerRoster
