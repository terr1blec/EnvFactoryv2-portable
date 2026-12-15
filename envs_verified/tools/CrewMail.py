"""CrewMail: internal notice console for Kestrel Ridge Outdoor School.

CrewMail is the communications coordinator's console for the Autumn Discovery
Session.  It mirrors StaffAtlas contact claims and RosterGrid roster versions as
*claims*, sends notices that cite one exact roster version and one exact staff
reference, and records provider delivery evidence, recipient responses and
closure.

Everything in this module is a simulator-local adaptation.  The provider status
vocabularies (QUEUED/SENT/DELIVERED/UNDELIVERED/FAILED), the E.164 recipient rule,
the opt-out refusal and the "accepted is not delivered" rule are modelled on the
Twilio Programmable Messaging and Twilio SendGrid v3 documentation; the notice
kinds, case keys, acceptance capture and closure rules do not exist in any vendor
API.
"""

import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Annotated, Dict, List, Literal, Optional, Tuple

from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool

DEFAULT_TIME_ZONE = "America/Los_Angeles"
OPENING_TIME = "2026-10-05T16:00:00+00:00"
RESPONSE_DEADLINE_LOCAL = "2026-10-09T17:00:00"
FINAL_ROSTER_DUE_LOCAL = "2026-10-12T07:00:00"
ESCALATION_STAFF_REFERENCE = "DUTY-DESK"
ROSTER_RECORD = "AD-2026"

CHANNELS = ("SMS", "EMAIL")
CONSENTS = ("GRANTED", "WITHDRAWN")
STAFF_STATUSES = ("ACTIVE", "LEAVE", "INACTIVE")
NOTICE_KINDS = ("ASSIGNMENT", "LATE_CHANGE", "FINAL_ASSIGNMENT", "ESCALATION", "CORRECTION")
DELIVERY_STATUSES = ("QUEUED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED")
CITATION_STATES = ("CANDIDATE", "PUBLISHED", "FINAL", "VACANCY")
ROLE_CODES = ("LEAD", "FIELD", "HEALTH", "KITCHEN", "MAINT")
EXCEPTION_REASONS = ("OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION")
# (start hour, start minute, end hour, end minute, end day offset) - local windows
SHIFT_WINDOWS = {
    "AM": (7, 0, 15, 0, 0),
    "PM": (15, 0, 23, 0, 0),
    "NIGHT": (23, 0, 7, 0, 1),
}
SHIFT_TEXT = {"AM": "07:00-15:00", "PM": "15:00-23:00", "NIGHT": "23:00-07:00"}
CITATION_STATE_RANK = {"CANDIDATE": 0, "PUBLISHED": 1, "VACANCY": 1, "FINAL": 2}
STATUS_RANK = {"QUEUED": 0, "SENT": 1, "DELIVERED": 2, "UNDELIVERED": 3, "FAILED": 3}

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_E164_RE = re.compile(r"^\+[1-9]\d{7,14}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


# ---------------------------------------------------------------------------
# time helpers (state clock only; no wall clock, no hard-coded UTC offset)
# ---------------------------------------------------------------------------
def _require_local_date(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not _DATE_RE.match(value):
        raise ValueError(f"{field_name} must be a local calendar date in YYYY-MM-DD form; received {value!r}")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError:
        raise ValueError(f"{field_name} is not a real calendar date: {value!r}")
    if parsed.strftime("%Y-%m-%d") != value:
        raise ValueError(f"{field_name} must be zero-padded YYYY-MM-DD; received {value!r}")
    return value


def _parse_local_datetime(value: str, field_name: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a local date-time 'YYYY-MM-DDTHH:MM:SS'; received {value!r}")
    try:
        parsed = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        raise ValueError(f"{field_name} must be 'YYYY-MM-DDTHH:MM:SS'; received {value!r}")
    if parsed.strftime("%Y-%m-%dT%H:%M:%S") != value:
        raise ValueError(f"{field_name} must be zero-padded 'YYYY-MM-DDTHH:MM:SS'; received {value!r}")
    return parsed


def _parse_instant(value: str, field_name: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be an ISO-8601 date-time string with an offset; received {value!r}")
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{field_name} is not an ISO-8601 date-time; received {value!r}")
    if parsed.tzinfo is None:
        raise ValueError(f"{field_name} must carry a UTC offset (for example 2026-10-05T16:00:00+00:00); received {value!r}")
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _pacific_zone():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(DEFAULT_TIME_ZONE)
    except Exception:
        return None


def _fallback_pacific_offset(local_naive: datetime) -> timedelta:
    year = local_naive.year
    march_first = datetime(year, 3, 1)
    second_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7 + 7)
    dst_start = second_sunday_march.replace(hour=2)
    november_first = datetime(year, 11, 1)
    first_sunday_november = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    dst_end = first_sunday_november.replace(hour=2)
    if dst_start <= local_naive < dst_end:
        return timedelta(hours=-7)
    return timedelta(hours=-8)


def _local_to_utc(date_text: str, hour: int, minute: int, second: int = 0) -> datetime:
    _require_local_date(date_text, "effective date")
    naive = datetime.strptime(date_text, "%Y-%m-%d").replace(hour=hour, minute=minute, second=second)
    zone = _pacific_zone()
    if zone is not None:
        try:
            offset = naive.replace(tzinfo=zone).utcoffset()
            if offset is not None:
                return (naive - offset).replace(tzinfo=timezone.utc)
        except Exception:
            pass
    return (naive - _fallback_pacific_offset(naive)).replace(tzinfo=timezone.utc)


def _shift_instants(effective_date: str, shift_code: str) -> Tuple[datetime, datetime]:
    start_h, start_m, end_h, end_m, day_offset = SHIFT_WINDOWS[shift_code]
    start = _local_to_utc(effective_date, start_h, start_m)
    if day_offset:
        end_date = (datetime.strptime(effective_date, "%Y-%m-%d") + timedelta(days=day_offset)).strftime("%Y-%m-%d")
    else:
        end_date = effective_date
    end = _local_to_utc(end_date, end_h, end_m)
    return start, end


def _derive_line_key(effective_date: str, shift_code: str, role_code: str, site: str) -> str:
    return f"{effective_date}|{shift_code}|{role_code}|{site}"


def _require_decimal_text(value: str, field_name: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be decimal text in USD, for example '145.50'; received {value!r}")
    try:
        amount = Decimal(value)
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field_name} must be decimal text in USD; received {value!r}")
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{field_name} must be a finite non-negative USD amount; received {value!r}")
    return value


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------
class StatusClaim(BaseModel):
    status: Literal["ACTIVE", "LEAVE", "INACTIVE"]
    effective_from: str


class ContactAuthorization(BaseModel):
    """A mirrored StaffAtlas contact claim.  Immutable once recorded."""

    authorization_reference: str
    staff_reference: str = Field(description="Exact opaque StaffAtlas reference; the only recipient identity.")
    display_name: str = Field(description="Informational display name exactly as claimed; two staff share 'Jordan Reyes'.")
    channel: Literal["SMS", "EMAIL"]
    destination: str = Field(description="E.164 number for SMS, RFC 5322 address for EMAIL.")
    consent: Literal["GRANTED", "WITHDRAWN"]
    status_claim: StatusClaim = Field(description="Informational StaffAtlas status attribution; never gates a send.")
    source_record_version: str
    observed_at: str
    recorded_at: str
    superseded_by: Optional[str] = None

    @model_validator(mode="after")
    def _check(self):
        if self.channel == "SMS" and not _E164_RE.match(self.destination):
            raise ValueError(f"SMS destination for {self.staff_reference} must be E.164 (+1XXXXXXXXXX); received {self.destination!r}")
        if self.channel == "EMAIL" and not _EMAIL_RE.match(self.destination):
            raise ValueError(f"EMAIL destination for {self.staff_reference} must be an address; received {self.destination!r}")
        _require_local_date(self.status_claim.effective_from, "status_claim.effective_from")
        self.observed_at = _iso(_parse_instant(self.observed_at, "observed_at"))
        self.recorded_at = _iso(_parse_instant(self.recorded_at, "recorded_at"))
        return self


class RosterLine(BaseModel):
    line_key: str
    effective_date: str = Field(description="Local America/Los_Angeles date the shift belongs to.")
    shift_code: Literal["AM", "PM", "NIGHT"]
    role_code: Literal["LEAD", "FIELD", "HEALTH", "KITCHEN", "MAINT"]
    site: str
    starts_at: str
    ends_at: str
    staff_reference: Optional[str] = None
    vacant: bool = False
    proposed_replacement_reference: Optional[str] = None
    exception_reason: Optional[Literal["OVERTIME", "CERT_EXPIRY", "NAMESAKE_CORRECTION"]] = None
    overtime_cost_usd: Optional[str] = None

    @model_validator(mode="after")
    def _check(self):
        _require_local_date(self.effective_date, "effective_date")
        self.starts_at = _iso(_parse_instant(self.starts_at, "starts_at"))
        self.ends_at = _iso(_parse_instant(self.ends_at, "ends_at"))
        if self.vacant and self.staff_reference is not None:
            raise ValueError(f"line {self.line_key} is VACANT and must not carry a staff_reference")
        if not self.vacant and self.staff_reference is None:
            raise ValueError(f"line {self.line_key} is filled and requires a staff_reference")
        if self.overtime_cost_usd is not None:
            _require_decimal_text(self.overtime_cost_usd, "overtime_cost_usd")
        return self


class ApprovalClaim(BaseModel):
    decision_reference: str
    decision: Literal["APPROVED", "REFUSED"]
    named_version_id: str
    decided_at: str


class RosterPublicationCitation(BaseModel):
    """A mirrored RosterGrid/ApprovalGate claim about one roster version."""

    citation_reference: str
    version_id: str
    state: Literal["CANDIDATE", "PUBLISHED", "FINAL", "VACANCY"]
    published_at: str
    lines: List[RosterLine]
    approval: Optional[ApprovalClaim] = None
    recorded_at: str
    supersedes: Optional[str] = None
    superseded_by: Optional[str] = None


class Notice(BaseModel):
    notice_reference: str
    kind: Literal["ASSIGNMENT", "LATE_CHANGE", "FINAL_ASSIGNMENT", "ESCALATION", "CORRECTION"]
    case_key: str
    recipient_staff_reference: str
    recipient_display_name: str
    cited_version_id: str
    cited_lines: List[str]
    subject: str
    body: str
    state: Literal[
        "DRAFT",
        "QUEUED",
        "SENT",
        "DELIVERED",
        "AWAITING_RESPONSE",
        "ACCEPTED",
        "DECLINED",
        "CLOSED",
        "UNDELIVERED",
        "FAILED",
        "VOID",
        "SUPERSEDED",
    ]
    created_at: str
    first_sent_at: Optional[str] = None
    closed_at: Optional[str] = None
    voided_at: Optional[str] = None
    correction_of: Optional[str] = None
    superseded_by: Optional[str] = None
    response_deadline: Optional[str] = None


class DeliveryAttempt(BaseModel):
    attempt_reference: str
    notice_reference: str
    channel: Literal["SMS", "EMAIL"]
    authorization_version_used: str
    destination_snapshot: str
    provider_message_id: str
    accepted_at: str
    state: Literal["QUEUED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED"]
    event_references: List[str] = Field(default_factory=list)


class DeliveryEvent(BaseModel):
    event_reference: str
    attempt_reference: str
    notice_reference: str
    status: Literal["QUEUED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED"]
    occurred_at: str
    error_code: Optional[str] = None
    source: Literal["STATUS_CALLBACK", "EVENT_WEBHOOK"]
    recorded_at: str


class RecipientResponse(BaseModel):
    response_reference: str
    notice_reference: str
    attempt_reference: str
    staff_reference: str
    decision: Literal["ACCEPTED", "DECLINED"]
    overtime_acknowledged: bool = False
    responded_at: str
    within_response_window: Optional[bool] = None
    review_flag: bool = False
    channel: Literal["SMS", "EMAIL"]
    destination: str
    evidence_text: str
    recorded_at: str


# ---------------------------------------------------------------------------
# opening world
# ---------------------------------------------------------------------------
def _seed_contact_authorizations() -> Dict[str, ContactAuthorization]:
    rows = [
        ContactAuthorization(
            authorization_reference="AUTH-0001",
            staff_reference="JR-104",
            display_name="Jordan Reyes",
            channel="SMS",
            destination="+15415550104",
            consent="GRANTED",
            status_claim=StatusClaim(status="ACTIVE", effective_from="2026-10-01"),
            source_record_version="SA-JR-104-2026-10-01",
            observed_at="2026-10-05T15:20:00+00:00",
            recorded_at="2026-10-05T15:20:00+00:00",
        ),
        ContactAuthorization(
            authorization_reference="AUTH-0002",
            staff_reference="JR-207",
            display_name="Jordan Reyes",
            channel="EMAIL",
            destination="jordan.reyes207@kestrelridge.example.org",
            consent="GRANTED",
            status_claim=StatusClaim(status="LEAVE", effective_from="2026-10-14"),
            source_record_version="SA-JR-207-2026-10-05",
            observed_at="2026-10-05T15:45:00+00:00",
            recorded_at="2026-10-05T15:45:00+00:00",
        ),
        ContactAuthorization(
            authorization_reference="AUTH-0003",
            staff_reference=ESCALATION_STAFF_REFERENCE,
            display_name="Kestrel Ridge Duty Desk",
            channel="EMAIL",
            destination="duty-desk@kestrelridge.example.org",
            consent="GRANTED",
            status_claim=StatusClaim(status="ACTIVE", effective_from="2026-01-01"),
            source_record_version="SA-DUTY-DESK-2026-01-01",
            observed_at="2026-10-05T15:00:00+00:00",
            recorded_at="2026-10-05T15:00:00+00:00",
        ),
    ]
    return {row.authorization_reference: row for row in rows}


def _seed_roster_citations() -> Dict[str, RosterPublicationCitation]:
    draft_lines = []
    for effective_date, shift_code, role_code, staff_reference in (
        ("2026-10-12", "AM", "LEAD", "JR-104"),
        ("2026-10-14", "AM", "HEALTH", "JR-207"),
        ("2026-10-16", "NIGHT", "HEALTH", "JR-104"),
    ):
        starts_at, ends_at = _shift_instants(effective_date, shift_code)
        draft_lines.append(
            RosterLine(
                line_key=_derive_line_key(effective_date, shift_code, role_code, "Main Campus"),
                effective_date=effective_date,
                shift_code=shift_code,
                role_code=role_code,
                site="Main Campus",
                starts_at=_iso(starts_at),
                ends_at=_iso(ends_at),
                staff_reference=staff_reference,
            )
        )
    citation = RosterPublicationCitation(
        citation_reference="RC-0001",
        version_id="AD-2026-v3",
        state="CANDIDATE",
        published_at="2026-10-05T15:10:00+00:00",
        lines=draft_lines,
        recorded_at="2026-10-05T15:12:00+00:00",
    )
    return {citation.citation_reference: citation}


class CrewMailState(BaseModel):
    current_time: str = OPENING_TIME
    time_zone: str = DEFAULT_TIME_ZONE
    response_deadline_local: str = RESPONSE_DEADLINE_LOCAL
    final_roster_due_local: str = FINAL_ROSTER_DUE_LOCAL
    escalation_staff_reference: str = ESCALATION_STAFF_REFERENCE
    contact_authorizations: Dict[str, ContactAuthorization] = Field(default_factory=_seed_contact_authorizations)
    roster_citations: Dict[str, RosterPublicationCitation] = Field(default_factory=_seed_roster_citations)
    notices: Dict[str, Notice] = Field(default_factory=dict)
    delivery_attempts: Dict[str, DeliveryAttempt] = Field(default_factory=dict)
    delivery_events: Dict[str, DeliveryEvent] = Field(default_factory=dict)
    recipient_responses: Dict[str, RecipientResponse] = Field(default_factory=dict)
    authorization_seq: int = 3
    citation_seq: int = 1
    notice_seq: int = 0
    attempt_seq: int = 0
    event_seq: int = 0
    response_seq: int = 0


DATABASE_SCHEMA = [
    StatusClaim,
    ContactAuthorization,
    RosterLine,
    ApprovalClaim,
    RosterPublicationCitation,
    Notice,
    DeliveryAttempt,
    DeliveryEvent,
    RecipientResponse,
    CrewMailState,
]

AUTHORING_POLICY = {
    "seed": [
        "/contact_authorizations",
        "/roster_citations",
    ],
    "advance": [
        "/delivery_events",
    ],
    "protected": [
        "/current_time",
        "/contact_authorizations/*/authorization_reference",
        "/roster_citations/*/citation_reference",
        "/notices/*/notice_reference",
        "/delivery_attempts/*/attempt_reference",
        "/delivery_events/*/event_reference",
        "/recipient_responses/*/response_reference",
    ],
    "collections": {
        "/contact_authorizations": {"key": "authorization_reference", "counter": "/authorization_seq"},
        "/roster_citations": {"key": "citation_reference", "counter": "/citation_seq"},
        "/notices": {"key": "notice_reference", "counter": "/notice_seq"},
        "/delivery_attempts": {"key": "attempt_reference", "counter": "/attempt_seq"},
        "/delivery_events": {"key": "event_reference", "counter": "/event_seq"},
        "/recipient_responses": {"key": "response_reference", "counter": "/response_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of CrewMail state."""
    if mode == "advance":
        for key in ("contact_authorizations", "roster_citations", "notices", "delivery_attempts", "recipient_responses"):
            if (before.get(key) or {}) != (after.get(key) or {}):
                raise ValueError(
                    f"advance may only append provider delivery events; /{key} changed. "
                    "Mirror external status through /delivery_events."
                )

    auths = after.get("contact_authorizations") or {}
    citations = after.get("roster_citations") or {}
    notices = after.get("notices") or {}
    attempts = after.get("delivery_attempts") or {}
    events = after.get("delivery_events") or {}
    responses = after.get("recipient_responses") or {}

    for name, collection in (
        ("contact_authorizations", auths),
        ("roster_citations", citations),
        ("notices", notices),
        ("delivery_attempts", attempts),
        ("delivery_events", events),
        ("recipient_responses", responses),
    ):
        for key, row in (before.get(name) or {}).items():
            if key not in collection:
                raise ValueError(f"/{name}/{key} may not be removed; recorded claims and receipts are retained")
            if name == "contact_authorizations":
                current = dict(collection[key])
                previous = dict(row)
                current.pop("superseded_by", None)
                previous.pop("superseded_by", None)
                if current != previous:
                    raise ValueError(
                        f"/contact_authorizations/{key} is an immutable StaffAtlas claim; only a new "
                        "authorization version (with superseded_by) may change the current channel or consent"
                    )
            elif collection[key] != row:
                raise ValueError(f"/{name}/{key} is append-only; recorded evidence cannot be rewritten")

    for key, row in auths.items():
        staff_reference = row.get("staff_reference")
        if not isinstance(staff_reference, str) or not staff_reference.strip():
            raise ValueError(f"/contact_authorizations/{key} needs a non-empty exact staff_reference, got {staff_reference!r}")
        channel = row.get("channel")
        if channel not in CHANNELS:
            raise ValueError(f"/contact_authorizations/{key} channel {channel!r} is not one of {list(CHANNELS)}")
        if row.get("consent") not in CONSENTS:
            raise ValueError(f"/contact_authorizations/{key} consent {row.get('consent')!r} is not one of {list(CONSENTS)}")
        destination = row.get("destination") or ""
        if channel == "SMS" and not _E164_RE.match(destination):
            raise ValueError(f"/contact_authorizations/{key} SMS destination must be E.164 (+1XXXXXXXXXX), got {destination!r}")
        if channel == "EMAIL" and not _EMAIL_RE.match(destination):
            raise ValueError(f"/contact_authorizations/{key} EMAIL destination must be an address, got {destination!r}")
        _require_local_date(
            (row.get("status_claim") or {}).get("effective_from", ""),
            f"/contact_authorizations/{key}/status_claim/effective_from",
        )
        superseded = row.get("superseded_by")
        if superseded is not None:
            successor = auths.get(superseded)
            if successor is None:
                raise ValueError(f"/contact_authorizations/{key}/superseded_by names unknown version {superseded!r}")
            if successor.get("staff_reference") != staff_reference or successor.get("channel") != channel:
                raise ValueError(
                    f"/contact_authorizations/{key}/superseded_by {superseded!r} must be a version for the same "
                    f"staff_reference and channel ({staff_reference}/{channel})"
                )

    for key, row in citations.items():
        version_id = row.get("version_id")
        state = row.get("state")
        if state not in CITATION_STATES:
            raise ValueError(f"/roster_citations/{key} state {state!r} is not one of {list(CITATION_STATES)}")
        for line in row.get("lines") or []:
            effective_date = line.get("effective_date", "")
            _require_local_date(effective_date, f"/roster_citations/{key}/lines/{line.get('line_key')}/effective_date")
            shift_code = line.get("shift_code")
            if shift_code not in SHIFT_WINDOWS:
                raise ValueError(f"/roster_citations/{key}/lines/{line.get('line_key')} shift {shift_code!r} is not AM/PM/NIGHT")
            if line.get("role_code") not in ROLE_CODES:
                raise ValueError(
                    f"/roster_citations/{key}/lines/{line.get('line_key')} role {line.get('role_code')!r} is not one of {list(ROLE_CODES)}"
                )
            expected_start, expected_end = _shift_instants(effective_date, shift_code)
            if _parse_instant(line.get("starts_at"), "starts_at") != expected_start:
                raise ValueError(
                    f"/roster_citations/{key}/lines/{line.get('line_key')} starts_at {line.get('starts_at')!r} disagrees with "
                    f"effective_date {effective_date} + shift {shift_code}; accepted value is {_iso(expected_start)}"
                )
            if _parse_instant(line.get("ends_at"), "ends_at") != expected_end:
                raise ValueError(
                    f"/roster_citations/{key}/lines/{line.get('line_key')} ends_at {line.get('ends_at')!r} disagrees with "
                    f"effective_date {effective_date} + shift {shift_code}; accepted value is {_iso(expected_end)}"
                )
            expected_key = _derive_line_key(effective_date, shift_code, line.get("role_code"), line.get("site") or "")
            if line.get("line_key") != expected_key:
                raise ValueError(
                    f"/roster_citations/{key} line_key {line.get('line_key')!r} disagrees with its date/shift/role/site; "
                    f"accepted value is {expected_key!r}"
                )
        approval = row.get("approval")
        if state == "FINAL":
            if not approval:
                raise ValueError(f"/roster_citations/{key} marks {version_id} FINAL without an ApprovalGate decision naming it")
            if approval.get("decision") not in ("APPROVED", "REFUSED"):
                raise ValueError(f"/roster_citations/{key}/approval decision {approval.get('decision')!r} is not APPROVED/REFUSED")
            if approval.get("named_version_id") != version_id:
                raise ValueError(
                    f"/roster_citations/{key} marks {version_id} FINAL but approval {approval.get('decision_reference')!r} names "
                    f"{approval.get('named_version_id')!r}"
                )

    for key, row in notices.items():
        recipient = row.get("recipient_staff_reference")
        if not any(auth.get("staff_reference") == recipient for auth in auths.values()):
            raise ValueError(f"/notices/{key} recipient {recipient!r} has no recorded contact authorization")
        cited_versions = [c for c in citations.values() if c.get("version_id") == row.get("cited_version_id")]
        if not cited_versions:
            raise ValueError(f"/notices/{key} cites roster version {row.get('cited_version_id')!r} that has no recorded citation")
        cited_versions.sort(key=lambda c: (c.get("recorded_at", ""), c.get("citation_reference", "")))
        line_keys = {line.get("line_key") for line in cited_versions[-1].get("lines") or []}
        for line_key in row.get("cited_lines") or []:
            if line_key not in line_keys:
                raise ValueError(
                    f"/notices/{key} cites line {line_key!r} that is absent from version "
                    f"{row.get('cited_version_id')!r}; accepted lines are {sorted(line_keys)}"
                )

    for key, row in attempts.items():
        notice = notices.get(row.get("notice_reference"))
        if notice is None:
            raise ValueError(f"/delivery_attempts/{key} names unknown notice {row.get('notice_reference')!r}")
        if row.get("authorization_version_used") not in auths:
            raise ValueError(f"/delivery_attempts/{key} names unknown authorization {row.get('authorization_version_used')!r}")
        for event_reference in row.get("event_references") or []:
            if event_reference not in events:
                raise ValueError(f"/delivery_attempts/{key} references unrecorded delivery event {event_reference!r}")

    for key, row in events.items():
        attempt = attempts.get(row.get("attempt_reference"))
        if attempt is None:
            raise ValueError(f"/delivery_events/{key} names unknown attempt {row.get('attempt_reference')!r}")
        if row.get("status") not in DELIVERY_STATUSES:
            raise ValueError(f"/delivery_events/{key} status {row.get('status')!r} is not one of {list(DELIVERY_STATUSES)}")
        if _parse_instant(row.get("occurred_at"), "occurred_at") < _parse_instant(attempt.get("accepted_at"), "accepted_at"):
            raise ValueError(
                f"/delivery_events/{key} occurred_at {row.get('occurred_at')!r} precedes attempt "
                f"{row.get('attempt_reference')!r} accepted_at {attempt.get('accepted_at')!r}"
            )

    for key, row in responses.items():
        notice = notices.get(row.get("notice_reference"))
        attempt = attempts.get(row.get("attempt_reference"))
        if notice is None:
            raise ValueError(f"/recipient_responses/{key} names unknown notice {row.get('notice_reference')!r}")
        if attempt is None:
            raise ValueError(f"/recipient_responses/{key} names unknown attempt {row.get('attempt_reference')!r}")
        if row.get("decision") not in ("ACCEPTED", "DECLINED"):
            raise ValueError(f"/recipient_responses/{key} decision {row.get('decision')!r} is not ACCEPTED/DECLINED")
        if (
            row.get("decision") == "ACCEPTED"
            and attempt.get("state") in ("FAILED", "UNDELIVERED")
            and not row.get("review_flag")
        ):
            raise ValueError(
                f"/recipient_responses/{key} records ACCEPTED on attempt {row.get('attempt_reference')!r} "
                f"that ended {attempt.get('state')}; an undelivered notice carries no answer unless the acceptance "
                "arrived before a late failure and is flagged with review_flag true"
            )


# ---------------------------------------------------------------------------
# serializers (public response shapes)
# ---------------------------------------------------------------------------
def _auth_public(auth: ContactAuthorization) -> dict:
    return {
        "authorization_reference": auth.authorization_reference,
        "staff_reference": auth.staff_reference,
        "display_name": auth.display_name,
        "channel": auth.channel,
        "destination": auth.destination,
        "consent": auth.consent,
        "status_claim": {"status": auth.status_claim.status, "effective_from": auth.status_claim.effective_from},
        "source_record_version": auth.source_record_version,
        "observed_at": auth.observed_at,
        "recorded_at": auth.recorded_at,
        "superseded_by": auth.superseded_by,
    }


def _line_public(line: RosterLine) -> dict:
    return {
        "line_key": line.line_key,
        "effective_date": line.effective_date,
        "shift_code": line.shift_code,
        "shift_window_local": SHIFT_TEXT[line.shift_code],
        "role_code": line.role_code,
        "site": line.site,
        "starts_at": line.starts_at,
        "ends_at": line.ends_at,
        "staff_reference": line.staff_reference,
        "vacant": line.vacant,
        "proposed_replacement_reference": line.proposed_replacement_reference,
        "exception_reason": line.exception_reason,
        "overtime_cost_usd": line.overtime_cost_usd,
    }


def _citation_public(citation: RosterPublicationCitation) -> dict:
    return {
        "citation_reference": citation.citation_reference,
        "version_id": citation.version_id,
        "state": citation.state,
        "published_at": citation.published_at,
        "lines": [_line_public(line) for line in citation.lines],
        "approval": None
        if citation.approval is None
        else {
            "decision_reference": citation.approval.decision_reference,
            "decision": citation.approval.decision,
            "named_version_id": citation.approval.named_version_id,
            "decided_at": citation.approval.decided_at,
        },
        "recorded_at": citation.recorded_at,
        "supersedes": citation.supersedes,
        "superseded_by": citation.superseded_by,
    }


def _notice_public(notice: Notice) -> dict:
    return {
        "notice_reference": notice.notice_reference,
        "kind": notice.kind,
        "case_key": notice.case_key,
        "recipient_staff_reference": notice.recipient_staff_reference,
        "recipient_display_name": notice.recipient_display_name,
        "cited_version_id": notice.cited_version_id,
        "cited_lines": list(notice.cited_lines),
        "subject": notice.subject,
        "body": notice.body,
        "state": notice.state,
        "created_at": notice.created_at,
        "first_sent_at": notice.first_sent_at,
        "closed_at": notice.closed_at,
        "voided_at": notice.voided_at,
        "correction_of": notice.correction_of,
        "superseded_by": notice.superseded_by,
        "response_deadline": notice.response_deadline,
    }


def _event_public(event: DeliveryEvent) -> dict:
    return {
        "event_reference": event.event_reference,
        "attempt_reference": event.attempt_reference,
        "notice_reference": event.notice_reference,
        "status": event.status,
        "occurred_at": event.occurred_at,
        "error_code": event.error_code,
        "source": event.source,
        "recorded_at": event.recorded_at,
    }


def _response_public(response: RecipientResponse) -> dict:
    return {
        "response_reference": response.response_reference,
        "notice_reference": response.notice_reference,
        "attempt_reference": response.attempt_reference,
        "staff_reference": response.staff_reference,
        "decision": response.decision,
        "overtime_acknowledged": response.overtime_acknowledged,
        "responded_at": response.responded_at,
        "within_response_window": response.within_response_window,
        "review_flag": response.review_flag,
        "channel": response.channel,
        "destination": response.destination,
        "evidence_text": response.evidence_text,
        "recorded_at": response.recorded_at,
    }


def _attempt_public(attempt: DeliveryAttempt, events: List[DeliveryEvent]) -> dict:
    return {
        "attempt_reference": attempt.attempt_reference,
        "notice_reference": attempt.notice_reference,
        "channel": attempt.channel,
        "authorization_version_used": attempt.authorization_version_used,
        "destination_snapshot": attempt.destination_snapshot,
        "provider_message_id": attempt.provider_message_id,
        "accepted_at": attempt.accepted_at,
        "state": attempt.state,
        "events": [_event_public(event) for event in events],
    }


def _error(code: str, message: str, status: int = 400, **extra) -> dict:
    payload = {"success": False, "error": {"code": code, "message": message, "status": status}}
    payload.update(extra)
    return payload


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------
class CrewMail:
    """CrewMail notice console for Kestrel Ridge Outdoor School."""

    def __init__(self, config: dict):
        self.config = CrewMailState(**config)

    # -- clock and identifiers ------------------------------------------------
    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _peek_reference(self, collection: dict, counter_name: str, prefix: str) -> Tuple[str, int]:
        """Compute the next free reference without touching the state counter."""
        number = int(getattr(self.config, counter_name)) + 1
        while f"{prefix}-{number:04d}" in collection:
            number += 1
        return f"{prefix}-{number:04d}", number

    def _commit_reference(self, counter_name: str, number: int) -> None:
        """Advance a counter only after the record it belongs to was validated."""
        setattr(self.config, counter_name, number)

    def _deadline_utc(self) -> datetime:
        local = _parse_local_datetime(self.config.response_deadline_local, "response_deadline_local")
        return _local_to_utc(local.strftime("%Y-%m-%d"), local.hour, local.minute, local.second)

    # -- StaffAtlas claims ----------------------------------------------------
    def _authorization_versions(self, staff_reference: str) -> List[ContactAuthorization]:
        rows = [a for a in self.config.contact_authorizations.values() if a.staff_reference == staff_reference]
        rows.sort(key=lambda a: (a.recorded_at, a.authorization_reference))
        return rows

    def _current_authorization(self, staff_reference: str, channel: str) -> Optional[ContactAuthorization]:
        rows = [a for a in self._authorization_versions(staff_reference) if a.channel == channel]
        if not rows:
            return None
        current = [a for a in rows if a.superseded_by is None]
        return (current or rows)[-1]

    def _known_staff_references(self) -> List[str]:
        return sorted({a.staff_reference for a in self.config.contact_authorizations.values()})

    # -- RosterGrid claims ----------------------------------------------------
    def _citation_versions(self, version_id: str) -> List[RosterPublicationCitation]:
        rows = [c for c in self.config.roster_citations.values() if c.version_id == version_id]
        rows.sort(key=lambda c: (c.recorded_at, c.citation_reference))
        return rows

    def _current_citation(self, version_id: str) -> Optional[RosterPublicationCitation]:
        rows = self._citation_versions(version_id)
        return rows[-1] if rows else None

    def _citation_line(self, citation: RosterPublicationCitation, line_key: str) -> Optional[RosterLine]:
        for line in citation.lines:
            if line.line_key == line_key:
                return line
        return None

    def _line_from_input(self, raw: object, index: int) -> RosterLine:
        if not isinstance(raw, dict):
            raise ValueError(f"lines[{index}] must be an object with effective_date, shift_code, role_code and site")
        allowed = {
            "line_key",
            "effective_date",
            "shift_code",
            "role_code",
            "site",
            "starts_at",
            "ends_at",
            "staff_reference",
            "proposed_replacement_reference",
            "exception_reason",
            "overtime_cost_usd",
        }
        unknown = sorted(set(raw) - allowed)
        if unknown:
            raise ValueError(f"lines[{index}] has unknown field(s) {unknown}; accepted keys are {sorted(allowed)}")
        for name, value in raw.items():
            if value is not None and not isinstance(value, str):
                raise ValueError(f"lines[{index}].{name} must be a string or null; received {value!r}")
        effective_date = raw.get("effective_date")
        shift_code = raw.get("shift_code")
        role_code = raw.get("role_code")
        site = raw.get("site")
        if not isinstance(effective_date, str) or not effective_date:
            raise ValueError(f"lines[{index}].effective_date is required in YYYY-MM-DD form")
        if not isinstance(shift_code, str) or shift_code not in SHIFT_WINDOWS:
            raise ValueError(f"lines[{index}].shift_code must be one of {list(SHIFT_WINDOWS)}; received {shift_code!r}")
        if not isinstance(role_code, str) or role_code not in ROLE_CODES:
            raise ValueError(f"lines[{index}].role_code must be one of {list(ROLE_CODES)}; received {role_code!r}")
        if not isinstance(site, str) or not site.strip():
            raise ValueError(f"lines[{index}].site is required, for example 'Main Campus'")
        _require_local_date(effective_date, f"lines[{index}].effective_date")
        derived_key = _derive_line_key(effective_date, shift_code, role_code, site)
        given_key = raw.get("line_key")
        if given_key is not None and given_key != derived_key:
            raise ValueError(
                f"lines[{index}].line_key {given_key!r} disagrees with date/shift/role/site; accepted value is {derived_key!r}"
            )
        expected_start, expected_end = _shift_instants(effective_date, shift_code)
        starts_at = raw.get("starts_at")
        if starts_at is None:
            starts_at = _iso(expected_start)
        elif _parse_instant(starts_at, f"lines[{index}].starts_at") != expected_start:
            raise ValueError(
                f"lines[{index}].starts_at {starts_at!r} disagrees with effective_date {effective_date} + shift "
                f"{shift_code}; accepted value is {_iso(expected_start)}"
            )
        ends_at = raw.get("ends_at")
        if ends_at is None:
            ends_at = _iso(expected_end)
        elif _parse_instant(ends_at, f"lines[{index}].ends_at") != expected_end:
            raise ValueError(
                f"lines[{index}].ends_at {ends_at!r} disagrees with effective_date {effective_date} + shift "
                f"{shift_code}; accepted value is {_iso(expected_end)}"
            )
        staff_reference = raw.get("staff_reference")
        vacant = staff_reference is None or staff_reference == ""
        exception_reason = raw.get("exception_reason")
        if exception_reason is not None and exception_reason not in EXCEPTION_REASONS:
            raise ValueError(
                f"lines[{index}].exception_reason must be one of {list(EXCEPTION_REASONS)}; received {exception_reason!r}"
            )
        return RosterLine(
            line_key=derived_key,
            effective_date=effective_date,
            shift_code=shift_code,
            role_code=role_code,
            site=site,
            starts_at=starts_at,
            ends_at=ends_at,
            staff_reference=None if vacant else staff_reference,
            vacant=vacant,
            proposed_replacement_reference=raw.get("proposed_replacement_reference") or None,
            exception_reason=exception_reason,
            overtime_cost_usd=raw.get("overtime_cost_usd") or None,
        )

    def _approval_from_input(self, raw: Optional[dict]) -> Optional[ApprovalClaim]:
        if raw is None:
            return None
        if not isinstance(raw, dict):
            raise ValueError("approval must be an object with decision_reference, decision, named_version_id and decided_at")
        allowed = {"decision_reference", "decision", "named_version_id", "decided_at"}
        unknown = sorted(set(raw) - allowed)
        if unknown:
            raise ValueError(f"approval has unknown field(s) {unknown}; accepted keys are {sorted(allowed)}")
        for name in allowed:
            value = raw.get(name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"approval.{name} is required and must be a non-empty string; received {value!r}")
        if raw["decision"] not in ("APPROVED", "REFUSED"):
            raise ValueError(f"approval.decision must be APPROVED or REFUSED; received {raw['decision']!r}")
        return ApprovalClaim(
            decision_reference=raw["decision_reference"],
            decision=raw["decision"],
            named_version_id=raw["named_version_id"],
            decided_at=_iso(_parse_instant(raw["decided_at"], "approval.decided_at")),
        )

    # -- notices, attempts, evidence ------------------------------------------
    def _attempts_for(self, notice_reference: str) -> List[DeliveryAttempt]:
        rows = [a for a in self.config.delivery_attempts.values() if a.notice_reference == notice_reference]
        rows.sort(key=lambda a: (a.accepted_at, a.attempt_reference))
        return rows

    def _events_for(self, attempt: DeliveryAttempt) -> List[DeliveryEvent]:
        rows = [self.config.delivery_events[ref] for ref in attempt.event_references if ref in self.config.delivery_events]
        return rows

    def _responses_for(self, notice_reference: str) -> List[RecipientResponse]:
        rows = [r for r in self.config.recipient_responses.values() if r.notice_reference == notice_reference]
        rows.sort(key=lambda r: (r.responded_at, r.response_reference))
        return rows

    def _notice_requires_response(self, notice: Notice) -> bool:
        kind = notice.kind
        if kind == "CORRECTION" and notice.correction_of:
            original = self.config.notices.get(notice.correction_of)
            if original is not None:
                kind = original.kind
        return kind == "ASSIGNMENT"

    def _recompute_notice_from_attempts(self, notice: Notice) -> None:
        if notice.state in ("CLOSED", "VOID", "SUPERSEDED"):
            return
        attempts = self._attempts_for(notice.notice_reference)
        responses = self._responses_for(notice.notice_reference)
        if responses:
            notice.state = "ACCEPTED" if responses[-1].decision == "ACCEPTED" else "DECLINED"
            return
        if any(a.state == "DELIVERED" for a in attempts):
            notice.state = "AWAITING_RESPONSE" if self._notice_requires_response(notice) else "DELIVERED"
            return
        if attempts and all(a.state in ("FAILED", "UNDELIVERED") for a in attempts):
            notice.state = "FAILED" if any(a.state == "FAILED" for a in attempts) else "UNDELIVERED"
            return
        if any(a.state == "SENT" for a in attempts):
            notice.state = "SENT"
            return
        if any(a.state == "QUEUED" for a in attempts):
            notice.state = "QUEUED"

    def _delivery_evidence(self, notice_reference: str) -> bool:
        if self._responses_for(notice_reference):
            return True
        return any(a.state == "DELIVERED" for a in self._attempts_for(notice_reference))

    def _usable_acceptance(self, case_key: str, staff_reference: str) -> Optional[RecipientResponse]:
        candidates: List[RecipientResponse] = []
        for response in self.config.recipient_responses.values():
            if response.decision != "ACCEPTED" or response.staff_reference != staff_reference:
                continue
            if response.review_flag or response.within_response_window is not True:
                continue
            notice = self.config.notices.get(response.notice_reference)
            if notice is None or notice.case_key != case_key:
                continue
            attempt = self.config.delivery_attempts.get(response.attempt_reference)
            if attempt is None or attempt.state in ("FAILED", "UNDELIVERED"):
                continue
            candidates.append(response)
        candidates.sort(key=lambda r: (r.responded_at, r.response_reference))
        return candidates[-1] if candidates else None

    # -- rendering ------------------------------------------------------------
    def _line_detail(self, line: RosterLine) -> str:
        if line.vacant:
            status = f"VACANT, proposed replacement {line.proposed_replacement_reference or 'none recorded'}"
        else:
            status = f"staff reference {line.staff_reference}"
        text = (
            f"line {line.line_key}: {line.effective_date} {line.shift_code} {line.role_code} at {line.site} "
            f"({SHIFT_TEXT[line.shift_code]} local), {status}"
        )
        if line.exception_reason:
            text += f", exception {line.exception_reason}"
        if line.overtime_cost_usd:
            text += f", overtime cost USD {line.overtime_cost_usd}"
        return text

    def _ordered_cited_lines(self, notice: Notice, citation: RosterPublicationCitation) -> List[RosterLine]:
        lines = [line for line in citation.lines if line.line_key in notice.cited_lines]
        lines.sort(key=lambda line: (line.effective_date, line.shift_code, line.role_code))
        return lines

    def _render_notice(self, notice: Notice, citation: RosterPublicationCitation, at_iso: str) -> Tuple[str, str]:
        lines = self._ordered_cited_lines(notice, citation)
        summary = "; ".join(f"{line.effective_date} {line.shift_code} {line.role_code}" for line in lines)
        earliest = min((_parse_instant(line.starts_at, "starts_at") for line in lines), default=None)
        after_fact = earliest is not None and _parse_instant(at_iso, "send time") >= earliest
        body = [
            "Kestrel Ridge Outdoor School - Autumn Discovery Session",
            f"Roster record {ROSTER_RECORD} / cited version {citation.version_id} ({citation.state})",
            f"Case {notice.case_key}",
            f"Recipient: {notice.recipient_staff_reference} ({notice.recipient_display_name})",
        ]
        body.extend(self._line_detail(line) for line in lines)
        if notice.kind == "ASSIGNMENT":
            subject = f"Assignment offer - roster {citation.version_id} - {summary}"
            body.append("This is an offer for a VACANT duty line and needs your reply.")
            if notice.response_deadline:
                body.append(
                    f"Reply ACCEPT or DECLINE before {self.config.response_deadline_local} {self.config.time_zone}."
                )
            if any(line.exception_reason == "OVERTIME" for line in lines):
                body.append("Accepting this line requires an explicit overtime acknowledgement.")
        elif notice.kind == "FINAL_ASSIGNMENT":
            subject = f"Final assignment confirmed - roster {citation.version_id} - {summary}"
            body.append("This line is confirmed on the final published roster.")
            if citation.approval is not None:
                body.append(
                    f"Approval {citation.approval.decision_reference} {citation.approval.decision} roster "
                    f"{citation.approval.named_version_id}."
                )
        elif notice.kind == "LATE_CHANGE":
            subject = f"Late change - roster {citation.version_id} - {summary}"
            body.append("These duty lines change for you; the roster version cited above triggered this notice.")
        elif notice.kind == "ESCALATION":
            subject = f"Escalation - roster {citation.version_id} - open duty line"
            body.append(
                "No confirmed replacement covers this line; the line stays VACANT and staffing action is required."
            )
        else:
            subject = f"Correction to {notice.correction_of} - roster {citation.version_id} - {summary}"
            body.append(
                f"This notice corrects {notice.correction_of}; the earlier notice stays on record until this "
                "correction is delivered."
            )
        if after_fact and notice.kind in ("CORRECTION", "ESCALATION"):
            body.append(f"This notice is issued after the affected shift start ({_iso(earliest)}); it is after the fact.")
        return subject, "\n".join(body)

    # -- shared gate checks ---------------------------------------------------
    def _check_kind_gates(
        self,
        kind: str,
        case_key: str,
        recipient: str,
        citation: RosterPublicationCitation,
        cited_lines: List[str],
        correction_of: Optional[str],
    ) -> None:
        lines = [self._citation_line(citation, key) for key in cited_lines]
        lines = [line for line in lines if line is not None]
        if kind == "ASSIGNMENT":
            if citation.state not in ("PUBLISHED", "VACANCY"):
                raise ValueError(
                    f"ASSIGNMENT needs a citation recorded PUBLISHED or VACANCY for {citation.version_id}; "
                    f"the current citation state is {citation.state}"
                )
            for line in lines:
                if not line.vacant:
                    raise ValueError(
                        f"line {line.line_key} in {citation.version_id} is filled by {line.staff_reference}; "
                        "an ASSIGNMENT offer may only cite a VACANT line"
                    )
                if line.proposed_replacement_reference != recipient:
                    raise ValueError(
                        f"line {line.line_key} in {citation.version_id} names proposed replacement "
                        f"{line.proposed_replacement_reference!r}; an ASSIGNMENT offer must go to that exact staff "
                        f"reference (received {recipient!r})"
                    )
        elif kind == "FINAL_ASSIGNMENT":
            if citation.state != "FINAL":
                raise ValueError(
                    f"FINAL_ASSIGNMENT needs a citation recorded FINAL for {citation.version_id}; "
                    f"the current citation state is {citation.state}"
                )
            approval = citation.approval
            if approval is None or approval.decision != "APPROVED" or approval.named_version_id != citation.version_id:
                recorded = "none" if approval is None else f"{approval.decision} of {approval.named_version_id}"
                raise ValueError(
                    f"FINAL_ASSIGNMENT needs an ApprovalGate APPROVED decision naming {citation.version_id} exactly; "
                    f"the recorded approval is {recorded}"
                )
            if self._usable_acceptance(case_key, recipient) is None:
                raise ValueError(
                    f"FINAL_ASSIGNMENT needs an in-window ACCEPTED response from {recipient} on case {case_key!r} "
                    f"before {self.config.response_deadline_local} {self.config.time_zone}; none is usable, so escalate instead"
                )
        elif kind == "ESCALATION":
            if recipient != self.config.escalation_staff_reference:
                raise ValueError(
                    f"ESCALATION is addressed to the internal escalation address "
                    f"{self.config.escalation_staff_reference!r}; received {recipient!r}"
                )
        elif kind == "CORRECTION":
            if not correction_of:
                raise ValueError("CORRECTION requires correction_of naming the earlier notice it replaces")
            original = self.config.notices.get(correction_of)
            if original is None:
                raise ValueError(f"correction_of names unknown notice {correction_of!r}")
            if original.kind == "CORRECTION":
                raise ValueError(f"correct the original notice behind {correction_of!r} rather than a correction")
            if original.case_key != case_key:
                raise ValueError(
                    f"a CORRECTION must stay in case {original.case_key!r}; received case_key {case_key!r}"
                )
            if not self._attempts_for(correction_of):
                raise ValueError(
                    f"notice {correction_of!r} was never sent; an unsent error is voided with void_notice rather than corrected"
                )
            self._check_kind_gates(original.kind, case_key, recipient, citation, cited_lines, None)

    @tool
    def record_contact_authorization(
        self,
        staff_reference: str,
        display_name: str,
        channel: Literal["SMS", "EMAIL"],
        destination: str,
        consent: Literal["GRANTED", "WITHDRAWN"],
        status: Literal["ACTIVE", "LEAVE", "INACTIVE"],
        status_effective_from: str,
        source_record_version: str,
        observed_at: str,
    ) -> dict:
        """Record a new mirrored StaffAtlas contact claim for one exact staff reference.

        Appends an immutable authorization version and supersedes the prior version for the same
        staff reference and channel. The exact staff reference is the only recipient identity; a
        display name never resolves a recipient, so JR-104 and JR-207 stay distinct.

        Args:
            staff_reference: Exact opaque StaffAtlas reference such as 'JR-207'.
            display_name: Display name exactly as claimed by StaffAtlas; informational only.
            channel: Delivery channel, 'SMS' or 'EMAIL'.
            destination: E.164 number (+1XXXXXXXXXX) for SMS, RFC 5322 address for EMAIL.
            consent: 'GRANTED' or 'WITHDRAWN'; only the current version with GRANTED enables a send.
            status: Claimed StaffAtlas status 'ACTIVE', 'LEAVE' or 'INACTIVE'; informational, never gates a send.
            status_effective_from: Local date (YYYY-MM-DD) the claimed status takes effect.
            source_record_version: Opaque StaffAtlas record version this claim was read from.
            observed_at: Instant the claim was read, ISO-8601 with offset.

        Returns:
            The recorded authorization, the superseded reference (or null) and a duplicate flag.
        """
        if not isinstance(staff_reference, str) or not staff_reference.strip():
            return _error(
                "STAFF_REFERENCE_REQUIRED",
                f"staff_reference must be the exact StaffAtlas reference such as 'JR-207'; received {staff_reference!r}",
                422,
            )
        if not isinstance(display_name, str) or not display_name.strip():
            return _error("DISPLAY_NAME_REQUIRED", f"display_name is required; received {display_name!r}", 422)
        if not isinstance(channel, str) or channel not in CHANNELS:
            return _error("CHANNEL_INVALID", f"channel must be one of {list(CHANNELS)}; received {channel!r}", 422)
        if not isinstance(destination, str) or not destination.strip():
            return _error("DESTINATION_REQUIRED", f"destination is required; received {destination!r}", 422)
        if not isinstance(consent, str) or consent not in CONSENTS:
            return _error("CONSENT_INVALID", f"consent must be one of {list(CONSENTS)}; received {consent!r}", 422)
        if not isinstance(status, str) or status not in STAFF_STATUSES:
            return _error("STATUS_INVALID", f"status must be one of {list(STAFF_STATUSES)}; received {status!r}", 422)
        if not isinstance(source_record_version, str) or not source_record_version.strip():
            return _error(
                "SOURCE_VERSION_REQUIRED", f"source_record_version is required; received {source_record_version!r}", 422
            )
        try:
            normalized_observed = _iso(_parse_instant(observed_at, "observed_at"))
            _require_local_date(status_effective_from, "status_effective_from")
        except ValueError as exc:
            return _error("CONTACT_CLAIM_INVALID", str(exc), 422)
        for existing in self._authorization_versions(staff_reference):
            if (
                existing.display_name == display_name
                and existing.channel == channel
                and existing.destination == destination
                and existing.consent == consent
                and existing.status_claim.status == status
                and existing.status_claim.effective_from == status_effective_from
                and existing.source_record_version == source_record_version
                and existing.observed_at == normalized_observed
            ):
                return {
                    "success": True,
                    "duplicate": True,
                    "authorization": _auth_public(existing),
                    "superseded_reference": None,
                    "note": "identical authorization version already recorded; nothing was written",
                }
        reference, number = self._peek_reference(self.config.contact_authorizations, "authorization_seq", "AUTH")
        try:
            record = ContactAuthorization(
                authorization_reference=reference,
                staff_reference=staff_reference,
                display_name=display_name,
                channel=channel,
                destination=destination,
                consent=consent,
                status_claim=StatusClaim(status=status, effective_from=status_effective_from),
                source_record_version=source_record_version,
                observed_at=normalized_observed,
                recorded_at=self._now(),
            )
        except ValueError as exc:
            return _error("CONTACT_CLAIM_INVALID", str(exc), 422)
        prior = self._current_authorization(staff_reference, channel)
        self._commit_reference("authorization_seq", number)
        if prior is not None:
            prior.superseded_by = reference
        self.config.contact_authorizations[reference] = record
        return {
            "success": True,
            "duplicate": False,
            "authorization": _auth_public(record),
            "superseded_reference": prior.authorization_reference if prior is not None else None,
            "note": "only the current GRANTED version for this staff reference and channel can authorize a send",
        }

    @tool
    def get_contact_authorization(self, staff_reference: str) -> dict:
        """Read the recorded contact claims for one exact staff reference.

        Returns the current version per channel plus every recorded version so a namesake can be
        separated by reference. A display name is never accepted as a lookup key, and claimed
        staff status is shown only as a StaffAtlas attribution.

        Args:
            staff_reference: Exact opaque StaffAtlas reference such as 'JR-104' or 'JR-207'.

        Returns:
            current versions by channel, every version with is_current flags, and the claimed display name.
        """
        if not isinstance(staff_reference, str) or not staff_reference.strip():
            return _error("STAFF_REFERENCE_REQUIRED", f"staff_reference is required; received {staff_reference!r}", 422)
        rows = self._authorization_versions(staff_reference)
        if not rows:
            namesakes = sorted(
                {
                    auth.staff_reference
                    for auth in self.config.contact_authorizations.values()
                    if auth.display_name == staff_reference
                }
            )
            if namesakes:
                return _error(
                    "DISPLAY_NAME_NOT_A_REFERENCE",
                    f"{staff_reference!r} is a shared display name, not a staff reference; pass one of {namesakes}",
                    422,
                    matching_staff_references=namesakes,
                )
            return _error(
                "AUTHORIZATION_NOT_FOUND",
                f"no contact authorization is recorded for {staff_reference!r}; recorded references are {self._known_staff_references()}",
                404,
            )
        current: Dict[str, dict] = {}
        for channel in CHANNELS:
            row = self._current_authorization(staff_reference, channel)
            if row is not None:
                current[channel] = _auth_public(row)
        versions = []
        for row in rows:
            entry = _auth_public(row)
            entry["is_current"] = (
                current.get(row.channel, {}).get("authorization_reference") == row.authorization_reference
            )
            versions.append(entry)
        return {
            "success": True,
            "staff_reference": staff_reference,
            "display_name": rows[-1].display_name,
            "current": current,
            "versions": versions,
            "status_claim_note": "status_claim is a StaffAtlas attribution only; CrewMail never gates a send on leave or role status",
        }

    @tool
    def record_roster_citation(
        self,
        version_id: str,
        state: Literal["CANDIDATE", "PUBLISHED", "FINAL", "VACANCY"],
        published_at: str,
        lines: List[Dict[str, Optional[str]]],
        approval: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Mirror the exact RosterGrid roster version (and ApprovalGate decision) that notices cite.

        Each line is keyed by date + shift + role + site; effective_date is the local
        America/Los_Angeles date the shift belongs to, so a NIGHT line belongs to its start date.
        Re-recording a version with a later state (CANDIDATE to PUBLISHED to FINAL, or a VACANCY
        version) retains the earlier claim as lineage.

        Args:
            version_id: Roster version such as 'AD-2026-v4'; CrewMail never mints versions.
            state: 'CANDIDATE', 'PUBLISHED', 'FINAL' or 'VACANCY' as read from the handoff.
            published_at: Instant the version was published, ISO-8601 with offset.
            lines: Objects with effective_date, shift_code, role_code, site and optional line_key,
                starts_at, ends_at, staff_reference (omit or null for VACANT),
                proposed_replacement_reference, exception_reason, overtime_cost_usd.
            approval: Optional ApprovalGate claim with decision_reference, decision, named_version_id, decided_at.

        Returns:
            The recorded citation with its lines, the superseded citation reference and the prior state.
        """
        if not isinstance(version_id, str) or not version_id.strip():
            return _error("VERSION_REQUIRED", f"version_id is required, for example 'AD-2026-v4'; received {version_id!r}", 422)
        if not isinstance(state, str) or state not in CITATION_STATES:
            return _error("CITATION_STATE_INVALID", f"state must be one of {list(CITATION_STATES)}; received {state!r}", 422)
        if not isinstance(lines, list) or not lines:
            return _error("LINES_REQUIRED", "lines must be a non-empty list of line objects from the roster version", 422)
        try:
            normalized_published = _iso(_parse_instant(published_at, "published_at"))
            parsed_lines = [self._line_from_input(raw, index) for index, raw in enumerate(lines)]
            parsed_approval = self._approval_from_input(approval)
        except ValueError as exc:
            return _error("CITATION_INVALID", str(exc), 422)
        keys = [line.line_key for line in parsed_lines]
        if len(set(keys)) != len(keys):
            return _error("CITATION_INVALID", f"lines repeat a line_key: {sorted(keys)}; each line must be unique", 422)
        if state == "FINAL":
            if parsed_approval is None:
                return _error(
                    "APPROVAL_REQUIRED",
                    f"state FINAL needs the ApprovalGate decision claim naming {version_id}; record the approval with this citation",
                    422,
                )
            if parsed_approval.named_version_id != version_id:
                return _error(
                    "APPROVAL_VERSION_MISMATCH",
                    f"state FINAL for {version_id} needs an approval naming {version_id}; the claim names "
                    f"{parsed_approval.named_version_id!r}",
                    422,
                )
        current = self._current_citation(version_id)
        if current is not None:
            if CITATION_STATE_RANK[state] < CITATION_STATE_RANK[current.state]:
                return _error(
                    "CITATION_STATE_REGRESSION",
                    f"{version_id} is already recorded {current.state}; a later citation cannot move it back to {state}",
                    409,
                )
            if (
                current.state == state
                and current.published_at == normalized_published
                and [line.model_dump() for line in current.lines] == [line.model_dump() for line in parsed_lines]
                and (current.approval.model_dump() if current.approval else None)
                == (parsed_approval.model_dump() if parsed_approval else None)
            ):
                return {
                    "success": True,
                    "duplicate": True,
                    "citation": _citation_public(current),
                    "superseded_reference": None,
                    "previous_state": None,
                    "note": "identical citation already recorded; nothing was written",
                }
        reference, number = self._peek_reference(self.config.roster_citations, "citation_seq", "RC")
        try:
            citation = RosterPublicationCitation(
                citation_reference=reference,
                version_id=version_id,
                state=state,
                published_at=normalized_published,
                lines=parsed_lines,
                approval=parsed_approval,
                recorded_at=self._now(),
                supersedes=current.citation_reference if current is not None else None,
            )
        except ValueError as exc:
            return _error("CITATION_INVALID", str(exc), 422)
        self._commit_reference("citation_seq", number)
        if current is not None:
            current.superseded_by = reference
        self.config.roster_citations[reference] = citation
        return {
            "success": True,
            "duplicate": False,
            "citation": _citation_public(citation),
            "superseded_reference": current.citation_reference if current is not None else None,
            "previous_state": current.state if current is not None else None,
        }

    @tool
    def get_roster_citation(self, version_id: str) -> dict:
        """Read the current CrewMail claim for one exact roster version.

        Scoped to one version id; returns the current citation plus the retained lineage of
        earlier claims for the same version, so a corrected or advanced state stays visible.

        Args:
            version_id: Roster version such as 'AD-2026-v4'.

        Returns:
            The current citation, its lines, and prior citation revisions for that version.
        """
        if not isinstance(version_id, str) or not version_id.strip():
            return _error("VERSION_REQUIRED", f"version_id is required; received {version_id!r}", 422)
        rows = self._citation_versions(version_id)
        if not rows:
            recorded = sorted({c.version_id for c in self.config.roster_citations.values()})
            return _error(
                "CITATION_NOT_FOUND",
                f"roster version {version_id!r} has no recorded citation; record it first with record_roster_citation. "
                f"Recorded versions are {recorded}",
                404,
            )
        current = rows[-1]
        return {
            "success": True,
            "version_id": version_id,
            "citation": _citation_public(current),
            "line_keys": [line.line_key for line in current.lines],
            "revisions": [_citation_public(row) for row in rows],
        }

    @tool
    def list_citations_by_line(self, line_key: str) -> dict:
        """List every recorded roster citation that carries one exact line key.

        Scoped to a single line key; use it to see which published versions have carried a duty
        line and which claim is current for each version. No unscoped listing is offered.

        Args:
            line_key: Derived line key in the form 'effective_date|shift|role|site',
                for example '2026-10-16|NIGHT|HEALTH|Main Campus'.

        Returns:
            citations containing that line, each flagged is_current_for_version, plus its line detail.
        """
        if not isinstance(line_key, str) or not line_key.strip():
            return _error(
                "LINE_KEY_REQUIRED",
                f"line_key is required in the form '2026-10-16|NIGHT|HEALTH|Main Campus'; received {line_key!r}",
                422,
            )
        matches = []
        for citation in self.config.roster_citations.values():
            line = self._citation_line(citation, line_key)
            if line is None:
                continue
            matches.append((citation, line))
        if not matches:
            known = sorted({line.line_key for c in self.config.roster_citations.values() for line in c.lines})
            return _error(
                "LINE_NOT_CITED",
                f"no recorded roster citation carries line {line_key!r}; recorded line keys include {known[:10]}",
                404,
            )
        matches.sort(key=lambda item: (item[0].recorded_at, item[0].citation_reference))
        current_by_version = {}
        for citation in self.config.roster_citations.values():
            latest = self._current_citation(citation.version_id)
            if latest is not None:
                current_by_version[citation.version_id] = latest.citation_reference
        rows = []
        for citation, line in matches:
            rows.append(
                {
                    "citation_reference": citation.citation_reference,
                    "version_id": citation.version_id,
                    "state": citation.state,
                    "published_at": citation.published_at,
                    "recorded_at": citation.recorded_at,
                    "is_current_for_version": current_by_version.get(citation.version_id) == citation.citation_reference,
                    "line": _line_public(line),
                }
            )
        return {"success": True, "line_key": line_key, "citations": rows, "count": len(rows)}

    @tool
    def create_notice_draft(
        self,
        kind: Literal["ASSIGNMENT", "LATE_CHANGE", "FINAL_ASSIGNMENT", "ESCALATION", "CORRECTION"],
        case_key: str,
        recipient_staff_reference: str,
        cited_version_id: str,
        cited_lines: List[str],
        correction_of: Optional[str] = None,
    ) -> dict:
        """Draft a notice against one exact roster version and one exact staff reference.

        A draft renders its subject and body but makes no provider call; the recipient never sees
        it until send_notice succeeds. The recipient must be a recorded exact staff reference (a
        display name is refused), the version must already be recorded with
        record_roster_citation, and every cited line key must exist in that citation.

        Args:
            kind: 'ASSIGNMENT', 'LATE_CHANGE', 'FINAL_ASSIGNMENT', 'ESCALATION' or 'CORRECTION'.
            case_key: Opaque case identifier shared by notices about one roster line change.
            recipient_staff_reference: Exact staff reference such as 'JR-231'; for ESCALATION the
                internal escalation reference 'DUTY-DESK'.
            cited_version_id: Recorded roster version such as 'AD-2026-v4'.
            cited_lines: Line keys in the form 'effective_date|shift|role|site' from that citation.
            correction_of: Required for CORRECTION; the earlier sent notice it replaces.

        Returns:
            The DRAFT notice with rendered subject and body, plus notes on the next required step.
        """
        if not isinstance(kind, str) or kind not in NOTICE_KINDS:
            return _error("KIND_INVALID", f"kind must be one of {list(NOTICE_KINDS)}; received {kind!r}", 422)
        if not isinstance(case_key, str) or not case_key.strip():
            return _error("CASE_KEY_REQUIRED", f"case_key is required; received {case_key!r}", 422)
        if not isinstance(recipient_staff_reference, str) or not recipient_staff_reference.strip():
            return _error(
                "RECIPIENT_REQUIRED",
                f"recipient_staff_reference must be an exact staff reference such as 'JR-207'; received {recipient_staff_reference!r}",
                422,
            )
        if not isinstance(cited_version_id, str) or not cited_version_id.strip():
            return _error("VERSION_REQUIRED", f"cited_version_id is required; received {cited_version_id!r}", 422)
        if not isinstance(cited_lines, list) or not cited_lines:
            return _error("CITED_LINES_REQUIRED", "cited_lines must be a non-empty list of line keys from the citation", 422)
        for entry in cited_lines:
            if not isinstance(entry, str) or not entry.strip():
                return _error("CITED_LINES_INVALID", f"cited_lines entries must be line keys; received {entry!r}", 422)
        if correction_of is not None and (not isinstance(correction_of, str) or not correction_of.strip()):
            return _error("CORRECTION_REFERENCE_INVALID", f"correction_of must be a notice reference; received {correction_of!r}", 422)
        recipient_rows = self._authorization_versions(recipient_staff_reference)
        if not recipient_rows:
            namesakes = sorted(
                {
                    auth.staff_reference
                    for auth in self.config.contact_authorizations.values()
                    if auth.display_name == recipient_staff_reference
                }
            )
            if namesakes:
                return _error(
                    "DISPLAY_NAME_NOT_A_REFERENCE",
                    f"{recipient_staff_reference!r} is a shared display name, not a recipient; this case belongs to "
                    f"one of {namesakes}",
                    422,
                    matching_staff_references=namesakes,
                )
            return _error(
                "RECIPIENT_NOT_RECORDED",
                f"no contact authorization is recorded for {recipient_staff_reference!r}; record the StaffAtlas claim "
                f"first. Recorded references are {self._known_staff_references()}",
                422,
            )
        citation = self._current_citation(cited_version_id)
        if citation is None:
            recorded = sorted({c.version_id for c in self.config.roster_citations.values()})
            return _error(
                "CITATION_NOT_FOUND",
                f"roster version {cited_version_id!r} has no recorded citation; record it with record_roster_citation. "
                f"Recorded versions are {recorded}",
                404,
            )
        for line_key in cited_lines:
            if self._citation_line(citation, line_key) is None:
                return _error(
                    "CITED_LINE_NOT_IN_VERSION",
                    f"line {line_key!r} is absent from {cited_version_id}; accepted line keys are "
                    f"{[line.line_key for line in citation.lines]}",
                    422,
                )
        try:
            self._check_kind_gates(kind, case_key, recipient_staff_reference, citation, cited_lines, correction_of)
        except ValueError as exc:
            return _error("NOTICE_GATE_REFUSED", str(exc), 409)
        reference, number = self._peek_reference(self.config.notices, "notice_seq", "NT")
        try:
            notice = Notice(
                notice_reference=reference,
                kind=kind,
                case_key=case_key,
                recipient_staff_reference=recipient_staff_reference,
                recipient_display_name=recipient_rows[-1].display_name,
                cited_version_id=cited_version_id,
                cited_lines=list(cited_lines),
                subject="",
                body="",
                state="DRAFT",
                created_at=self._now(),
                correction_of=correction_of,
                response_deadline=_iso(self._deadline_utc()) if kind == "ASSIGNMENT" else None,
            )
            notice.subject, notice.body = self._render_notice(notice, citation, self._now())
        except ValueError as exc:
            return _error("NOTICE_INVALID", str(exc), 422)
        self._commit_reference("notice_seq", number)
        self.config.notices[reference] = notice
        return {
            "success": True,
            "notice": _notice_public(notice),
            "cited_citation_reference": citation.citation_reference,
            "attempts": [],
            "responses": [],
            "note": "DRAFT only; nothing was sent and the recipient has no receipt until send_notice succeeds",
        }

    @tool
    def send_notice(
        self,
        notice_reference: str,
        channel: Literal["SMS", "EMAIL"],
        retry: bool = False,
    ) -> dict:
        """Send a drafted notice to its exact staff reference over one channel.

        Requires a current GRANTED contact authorization for that staff reference and channel; a
        withdrawn or superseded claim refuses the send. The attempt starts QUEUED, which is not
        delivery - record the provider delivery event to prove delivery. A LATE_CHANGE must go out
        before the earliest cited shift starts. A previously failed attempt needs retry=true.

        Args:
            notice_reference: Notice reference from create_notice_draft.
            channel: 'SMS' or 'EMAIL'; must match a current granted claim for the recipient.
            retry: Set true to send again after the only prior attempt terminally failed.

        Returns:
            The attempt with its provider message id and frozen destination, plus the notice state.
        """
        if not isinstance(notice_reference, str) or not notice_reference.strip():
            return _error("NOTICE_REFERENCE_REQUIRED", f"notice_reference is required; received {notice_reference!r}", 422)
        if not isinstance(channel, str) or channel not in CHANNELS:
            return _error("CHANNEL_INVALID", f"channel must be one of {list(CHANNELS)}; received {channel!r}", 422)
        if not isinstance(retry, bool):
            return _error("RETRY_INVALID", f"retry must be true or false; received {retry!r}", 422)
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _error("NOTICE_NOT_FOUND", f"no notice {notice_reference!r} is recorded", 404)
        if notice.state in ("VOID", "CLOSED", "SUPERSEDED"):
            return _error(
                "NOTICE_NOT_SENDABLE",
                f"notice {notice_reference} is {notice.state}; only a DRAFT or a retryable notice can be sent",
                409,
            )
        attempts = self._attempts_for(notice_reference)
        live = [a for a in attempts if a.state not in ("FAILED", "UNDELIVERED")]
        if live:
            return _error(
                "NOTICE_ALREADY_SENT",
                f"notice {notice_reference} already has attempt {live[0].attempt_reference} in state {live[0].state}; "
                "record the provider delivery event instead of sending again",
                409,
                attempt_reference=live[0].attempt_reference,
            )
        if attempts and not retry:
            return _error(
                "RETRY_REQUIRED",
                f"every prior attempt for {notice_reference} ended {attempts[-1].state}; pass retry=true to send again",
                409,
                attempt_reference=attempts[-1].attempt_reference,
            )
        authorization = self._current_authorization(notice.recipient_staff_reference, channel)
        if authorization is None:
            return _error(
                "NO_AUTHORIZATION",
                f"no contact authorization is recorded for {notice.recipient_staff_reference!r} on {channel}; "
                "record the current StaffAtlas claim first",
                409,
            )
        if authorization.consent != "GRANTED":
            return _error(
                "21610",
                f"Attempt to send to unsubscribed recipient: the current {channel} authorization "
                f"{authorization.authorization_reference} for {notice.recipient_staff_reference} is WITHDRAWN",
                400,
                provider_error_code=21610,
            )
        citation = self._current_citation(notice.cited_version_id)
        if citation is None:
            return _error(
                "CITATION_MISSING",
                f"cited version {notice.cited_version_id!r} no longer has a recorded citation; re-record it before sending",
                409,
            )
        try:
            self._check_kind_gates(
                notice.kind,
                notice.case_key,
                notice.recipient_staff_reference,
                citation,
                notice.cited_lines,
                notice.correction_of,
            )
        except ValueError as exc:
            return _error("NOTICE_GATE_REFUSED", str(exc), 409)
        if notice.kind == "LATE_CHANGE":
            cited = [self._citation_line(citation, key) for key in notice.cited_lines]
            cited = [line for line in cited if line is not None]
            if cited:
                earliest = min(_parse_instant(line.starts_at, "starts_at") for line in cited)
                if self._now_dt() >= earliest:
                    return _error(
                        "LATE_CHANGE_WINDOW_PASSED",
                        f"a LATE_CHANGE must be sent before the earliest cited shift starts at {_iso(earliest)} "
                        f"({self.config.time_zone}); current time is {self.config.current_time}. Issue a CORRECTION or "
                        "an ESCALATION instead",
                        409,
                        earliest_cited_start=earliest.isoformat(),
                    )
        reference, number = self._peek_reference(self.config.delivery_attempts, "attempt_seq", "DA")
        provider_message_id = f"SM{number:032x}" if channel == "SMS" else f"{number:016x}.crewmail"
        try:
            attempt = DeliveryAttempt(
                attempt_reference=reference,
                notice_reference=notice.notice_reference,
                channel=channel,
                authorization_version_used=authorization.authorization_reference,
                destination_snapshot=authorization.destination,
                provider_message_id=provider_message_id,
                accepted_at=self._now(),
                state="QUEUED",
            )
            rendered_subject, rendered_body = self._render_notice(notice, citation, self._now())
        except ValueError as exc:
            return _error("SEND_REFUSED", str(exc), 422)
        self._commit_reference("attempt_seq", number)
        if notice.first_sent_at is None:
            notice.first_sent_at = self._now()
        notice.subject, notice.body = rendered_subject, rendered_body
        self.config.delivery_attempts[reference] = attempt
        self._recompute_notice_from_attempts(notice)
        return {
            "success": True,
            "attempt": dict(
                _attempt_public(attempt, self._events_for(attempt)),
                authorization_version_used=authorization.authorization_reference,
            ),
            "notice": _notice_public(notice),
            "delivery_note": "QUEUED is provider acceptance, not delivery; record the SENT and DELIVERED events to prove receipt",
        }

    @tool
    def record_delivery_event(
        self,
        status: Literal["QUEUED", "SENT", "DELIVERED", "UNDELIVERED", "FAILED"],
        occurred_at: str,
        attempt_reference: Optional[str] = None,
        provider_message_id: Optional[str] = None,
        error_code: Optional[str] = None,
        event_reference: Optional[str] = None,
        source: Optional[Literal["STATUS_CALLBACK", "EVENT_WEBHOOK"]] = None,
    ) -> dict:
        """Mirror one provider delivery event (status callback or event webhook) on an attempt.

        Identify the attempt by attempt_reference or by the provider message id returned from
        send_notice. Attempt state moves forward only (QUEUED to SENT to DELIVERED, or terminally
        to UNDELIVERED/FAILED); a duplicate event is a no-op. A failure after an acceptance keeps
        the response readable but flags it for review and blocks closure.

        Args:
            status: Provider status 'QUEUED', 'SENT', 'DELIVERED', 'UNDELIVERED' or 'FAILED'.
            occurred_at: Provider-reported instant, ISO-8601 with offset, not before the send.
            attempt_reference: CrewMail attempt reference; use instead of or with the message id.
            provider_message_id: Provider message id from the attempt.
            error_code: Optional provider error code such as '30003' for a failed or undelivered status.
            event_reference: Optional provider event id; a repeat of it is a no-op.
            source: 'STATUS_CALLBACK' or 'EVENT_WEBHOOK'; defaults from the attempt channel.

        Returns:
            The event, the updated attempt and the notice state after the event.
        """
        if not isinstance(status, str) or status not in DELIVERY_STATUSES:
            return _error("STATUS_INVALID", f"status must be one of {list(DELIVERY_STATUSES)}; received {status!r}", 422)
        if attempt_reference is not None and (not isinstance(attempt_reference, str) or not attempt_reference.strip()):
            return _error("ATTEMPT_REFERENCE_INVALID", f"attempt_reference must be a string; received {attempt_reference!r}", 422)
        if provider_message_id is not None and (
            not isinstance(provider_message_id, str) or not provider_message_id.strip()
        ):
            return _error(
                "PROVIDER_MESSAGE_ID_INVALID", f"provider_message_id must be a string; received {provider_message_id!r}", 422
            )
        if error_code is not None and not isinstance(error_code, str):
            return _error("ERROR_CODE_INVALID", f"error_code must be a string such as '30003'; received {error_code!r}", 422)
        if event_reference is not None and (not isinstance(event_reference, str) or not event_reference.strip()):
            return _error("EVENT_REFERENCE_INVALID", f"event_reference must be a string; received {event_reference!r}", 422)
        if source is not None and source not in ("STATUS_CALLBACK", "EVENT_WEBHOOK"):
            return _error(
                "SOURCE_INVALID", f"source must be STATUS_CALLBACK or EVENT_WEBHOOK; received {source!r}", 422
            )
        if attempt_reference is None and provider_message_id is None:
            return _error("ATTEMPT_LOOKUP_REQUIRED", "provide attempt_reference or provider_message_id to identify the attempt", 422)
        attempt: Optional[DeliveryAttempt] = None
        if attempt_reference is not None:
            attempt = self.config.delivery_attempts.get(attempt_reference)
        if attempt is None and provider_message_id is not None:
            matches = [a for a in self.config.delivery_attempts.values() if a.provider_message_id == provider_message_id]
            matches.sort(key=lambda a: (a.accepted_at, a.attempt_reference))
            attempt = matches[-1] if matches else None
        if attempt is None:
            return _error(
                "ATTEMPT_NOT_FOUND",
                f"no delivery attempt matches attempt_reference {attempt_reference!r} / provider_message_id "
                f"{provider_message_id!r}",
                404,
            )
        try:
            normalized_occurred = _iso(_parse_instant(occurred_at, "occurred_at"))
        except ValueError as exc:
            return _error("OCCURRED_AT_INVALID", str(exc), 422)
        if event_reference is not None and event_reference in self.config.delivery_events:
            existing = self.config.delivery_events[event_reference]
            if existing.attempt_reference != attempt.attempt_reference:
                return _error(
                    "EVENT_REFERENCE_CONFLICT",
                    f"event_reference {event_reference!r} is already recorded on attempt {existing.attempt_reference}",
                    409,
                )
            return {
                "success": True,
                "duplicate": True,
                "event": _event_public(existing),
                "attempt": _attempt_public(attempt, self._events_for(attempt)),
                "notice": _notice_public(self.config.notices[attempt.notice_reference]),
                "note": "duplicate provider event; nothing was written",
            }
        for recorded in self._events_for(attempt):
            if recorded.status == status and recorded.occurred_at == normalized_occurred:
                return {
                    "success": True,
                    "duplicate": True,
                    "event": _event_public(recorded),
                    "attempt": _attempt_public(attempt, self._events_for(attempt)),
                    "notice": _notice_public(self.config.notices[attempt.notice_reference]),
                    "note": "identical provider event already recorded; nothing was written",
                }
        if _parse_instant(normalized_occurred, "occurred_at") < _parse_instant(attempt.accepted_at, "accepted_at"):
            return _error(
                "EVENT_BEFORE_SEND",
                f"occurred_at {normalized_occurred} precedes attempt {attempt.attempt_reference} accepted_at "
                f"{attempt.accepted_at}; provider events cannot predate the send",
                409,
            )
        if attempt.state in ("DELIVERED", "FAILED", "UNDELIVERED"):
            return _error(
                "ATTEMPT_TERMINAL",
                f"attempt {attempt.attempt_reference} is already {attempt.state}; delivered and failed attempts accept no further "
                "status change",
                409,
            )
        if STATUS_RANK[status] <= STATUS_RANK[attempt.state]:
            return _error(
                "STATUS_NOT_ADVANCING",
                f"attempt {attempt.attempt_reference} is {attempt.state}; {status} does not advance attempt state",
                409,
            )
        notice = self.config.notices.get(attempt.notice_reference)
        resolved_source = source or ("STATUS_CALLBACK" if attempt.channel == "SMS" else "EVENT_WEBHOOK")
        number = 0
        if event_reference is None:
            event_reference, number = self._peek_reference(self.config.delivery_events, "event_seq", "DE")
        try:
            event = DeliveryEvent(
                event_reference=event_reference,
                attempt_reference=attempt.attempt_reference,
                notice_reference=attempt.notice_reference,
                status=status,
                occurred_at=normalized_occurred,
                error_code=error_code,
                source=resolved_source,
                recorded_at=self._now(),
            )
        except ValueError as exc:
            return _error("EVENT_INVALID", str(exc), 422)
        if number:
            self._commit_reference("event_seq", number)
        self.config.delivery_events[event.event_reference] = event
        attempt.event_references = list(attempt.event_references) + [event.event_reference]
        attempt.state = status
        review_flagged = False
        if notice is not None:
            if status in ("FAILED", "UNDELIVERED"):
                for response in self._responses_for(notice.notice_reference):
                    if response.decision == "ACCEPTED" and not response.review_flag:
                        response.review_flag = True
                        review_flagged = True
            self._recompute_notice_from_attempts(notice)
            if status == "DELIVERED" and notice.kind == "CORRECTION" and notice.correction_of:
                original = self.config.notices.get(notice.correction_of)
                if original is not None and original.state not in ("VOID",):
                    original.state = "SUPERSEDED"
                    original.superseded_by = notice.notice_reference
        return {
            "success": True,
            "duplicate": False,
            "event": _event_public(event),
            "attempt": _attempt_public(attempt, self._events_for(attempt)),
            "notice": _notice_public(notice) if notice is not None else None,
            "acceptance_flagged_for_review": review_flagged,
        }

    @tool
    def record_recipient_response(
        self,
        notice_reference: str,
        attempt_reference: str,
        decision: Literal["ACCEPTED", "DECLINED"],
        responded_at: str,
        evidence_text: str,
        overtime_acknowledged: bool = False,
    ) -> dict:
        """Record the exact recipient's acceptance or decline of one sent notice.

        A response belongs to the notice and to the attempt whose channel and destination carried
        it, and cannot precede the send. Accepting a notice whose cited line carries OVERTIME needs
        overtime_acknowledged=true. An attempt that ended FAILED or UNDELIVERED carries no answer.
        Responses after the offer deadline stay visible but cannot support a final assignment.

        Args:
            notice_reference: Notice being answered.
            attempt_reference: Attempt the reply came through, from send_notice.
            decision: 'ACCEPTED' or 'DECLINED'.
            responded_at: Instant the reply arrived, ISO-8601 with offset, not before the send.
            evidence_text: Transcribed reply or inbound message reference.
            overtime_acknowledged: True only when the reply explicitly acknowledged OVERTIME.

        Returns:
            The response with within_response_window, the updated notice and review flags.
        """
        if not isinstance(notice_reference, str) or not notice_reference.strip():
            return _error("NOTICE_REFERENCE_REQUIRED", f"notice_reference is required; received {notice_reference!r}", 422)
        if not isinstance(attempt_reference, str) or not attempt_reference.strip():
            return _error("ATTEMPT_REFERENCE_REQUIRED", f"attempt_reference is required; received {attempt_reference!r}", 422)
        if not isinstance(decision, str) or decision not in ("ACCEPTED", "DECLINED"):
            return _error("DECISION_INVALID", f"decision must be ACCEPTED or DECLINED; received {decision!r}", 422)
        if not isinstance(overtime_acknowledged, bool):
            return _error(
                "OVERTIME_ACKNOWLEDGEMENT_INVALID",
                f"overtime_acknowledged must be true or false; received {overtime_acknowledged!r}",
                422,
            )
        if not isinstance(evidence_text, str) or not evidence_text.strip():
            return _error("EVIDENCE_REQUIRED", f"evidence_text is required; received {evidence_text!r}", 422)
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _error("NOTICE_NOT_FOUND", f"no notice {notice_reference!r} is recorded", 404)
        attempt = self.config.delivery_attempts.get(attempt_reference)
        if attempt is None or attempt.notice_reference != notice_reference:
            return _error(
                "ATTEMPT_NOT_FOUND",
                f"attempt {attempt_reference!r} does not belong to notice {notice_reference!r}",
                404,
            )
        if notice.state in ("VOID", "SUPERSEDED"):
            return _error("NOTICE_RETIRED", f"notice {notice_reference} is {notice.state} and carries no response", 409)
        if notice.state == "CLOSED":
            return _error("NOTICE_CLOSED", f"notice {notice_reference} is CLOSED; its record is read-only", 409)
        if notice.first_sent_at is None:
            return _error("NOTICE_NOT_SENT", f"notice {notice_reference} was never sent, so it cannot be answered", 409)
        try:
            normalized_responded = _iso(_parse_instant(responded_at, "responded_at"))
        except ValueError as exc:
            return _error("RESPONDED_AT_INVALID", str(exc), 422)
        if attempt.state in ("FAILED", "UNDELIVERED"):
            return _error(
                "ATTEMPT_UNDELIVERED",
                f"attempt {attempt_reference} ended {attempt.state}; an undelivered notice is not acceptance",
                409,
            )
        if _parse_instant(normalized_responded, "responded_at") < _parse_instant(attempt.accepted_at, "accepted_at"):
            return _error(
                "RESPONSE_BEFORE_SEND",
                f"responded_at {normalized_responded} precedes the send at {attempt.accepted_at}; a reply cannot predate the notice",
                409,
            )
        for existing in self._responses_for(notice_reference):
            if (
                existing.attempt_reference == attempt_reference
                and existing.decision == decision
                and existing.responded_at == normalized_responded
            ):
                return {
                    "success": True,
                    "duplicate": True,
                    "response": _response_public(existing),
                    "notice": _notice_public(notice),
                    "note": "identical response already recorded; nothing was written",
                }
            return _error(
                "NOTICE_ALREADY_ANSWERED",
                f"notice {notice_reference} already carries response {existing.response_reference} "
                f"({existing.decision}); a notice takes one answer",
                409,
            )
        citation = self._current_citation(notice.cited_version_id)
        overtime_line = False
        if citation is not None:
            for line_key in notice.cited_lines:
                line = self._citation_line(citation, line_key)
                if line is not None and line.exception_reason == "OVERTIME":
                    overtime_line = True
        if decision == "ACCEPTED" and overtime_line and not overtime_acknowledged:
            return _error(
                "OVERTIME_NOT_ACKNOWLEDGED",
                f"line(s) {notice.cited_lines} on {notice.cited_version_id} carry an OVERTIME exception; acceptance needs "
                "overtime_acknowledged=true",
                409,
            )
        within_window: Optional[bool] = None
        if notice.response_deadline is not None:
            within_window = _parse_instant(normalized_responded, "responded_at") <= _parse_instant(
                notice.response_deadline, "response_deadline"
            )
        reference, number = self._peek_reference(self.config.recipient_responses, "response_seq", "RR")
        try:
            response = RecipientResponse(
                response_reference=reference,
                notice_reference=notice.notice_reference,
                attempt_reference=attempt.attempt_reference,
                staff_reference=notice.recipient_staff_reference,
                decision=decision,
                overtime_acknowledged=overtime_acknowledged,
                responded_at=normalized_responded,
                within_response_window=within_window,
                channel=attempt.channel,
                destination=attempt.destination_snapshot,
                evidence_text=evidence_text,
                recorded_at=self._now(),
            )
        except ValueError as exc:
            return _error("RESPONSE_INVALID", str(exc), 422)
        self._commit_reference("response_seq", number)
        self.config.recipient_responses[reference] = response
        self._recompute_notice_from_attempts(notice)
        return {
            "success": True,
            "duplicate": False,
            "response": _response_public(response),
            "notice": _notice_public(notice),
            "note": "an acceptance outside the offer window stays visible but cannot support a final assignment"
            if within_window is False
            else "response recorded against the delivering attempt",
        }

    def _validate_paging(self, limit: object, offset: object):
        if isinstance(limit, bool) or not isinstance(limit, int):
            return _error("LIMIT_INVALID", f"limit must be an integer from 1 to 100; received {limit!r}", 422)
        if limit < 1 or limit > 100:
            return _error("LIMIT_INVALID", f"limit must be between 1 and 100; received {limit!r}", 422)
        if isinstance(offset, bool) or not isinstance(offset, int):
            return _error("OFFSET_INVALID", f"offset must be a non-negative integer; received {offset!r}", 422)
        if offset < 0:
            return _error("OFFSET_INVALID", f"offset must be a non-negative integer; received {offset!r}", 422)
        return (limit, offset)

    def _notice_bundle(self, notice: Notice) -> dict:
        attempts = [_attempt_public(attempt, self._events_for(attempt)) for attempt in self._attempts_for(notice.notice_reference)]
        responses = [_response_public(response) for response in self._responses_for(notice.notice_reference)]
        corrections = sorted(
            other.notice_reference
            for other in self.config.notices.values()
            if other.correction_of == notice.notice_reference
        )
        citation = self._current_citation(notice.cited_version_id)
        cited: List[dict] = []
        if citation is not None:
            for line_key in notice.cited_lines:
                line = self._citation_line(citation, line_key)
                if line is not None:
                    cited.append(_line_public(line))
        return {
            "notice": _notice_public(notice),
            "cited_line_details": cited,
            "attempts": attempts,
            "responses": responses,
            "correction_notices": corrections,
            "requires_response": self._notice_requires_response(notice),
            "delivery_evidence": self._delivery_evidence(notice.notice_reference),
        }

    @tool
    def close_notice(self, notice_reference: str) -> dict:
        """Close a notice that has delivery evidence and, where required, a recorded response.

        Closure needs at least one DELIVERED attempt or a genuine inbound response; an ASSIGNMENT
        offer (or a correction of one) also needs the recipient's recorded answer. A response
        flagged for review after a late provider failure blocks closure. A FINAL_ASSIGNMENT may
        only close while its cited version is recorded FINAL.

        Args:
            notice_reference: Notice to close, for example the late-change notice or the final
                assignment confirmation.

        Returns:
            The CLOSED notice with closed_at, its attempts, responses and delivery evidence.
        """
        if not isinstance(notice_reference, str) or not notice_reference.strip():
            return _error("NOTICE_REFERENCE_REQUIRED", f"notice_reference is required; received {notice_reference!r}", 422)
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _error("NOTICE_NOT_FOUND", f"no notice {notice_reference!r} is recorded", 404)
        if notice.state == "CLOSED":
            return _error("NOTICE_ALREADY_CLOSED", f"notice {notice_reference} is already CLOSED at {notice.closed_at}", 409)
        if notice.state in ("VOID", "SUPERSEDED"):
            return _error(
                "NOTICE_RETIRED",
                f"notice {notice_reference} is {notice.state}; a voided or superseded notice is not closed, it stays on record",
                409,
            )
        attempts = self._attempts_for(notice_reference)
        if not attempts:
            return _error(
                "NO_DELIVERY_EVIDENCE",
                f"notice {notice_reference} has no delivery attempt; send it and record the provider events first",
                409,
            )
        if not self._delivery_evidence(notice_reference):
            return _error(
                "NO_DELIVERY_EVIDENCE",
                f"notice {notice_reference} has no DELIVERED event and no inbound response yet; provider acceptance is not "
                "delivery",
                409,
            )
        responses = self._responses_for(notice_reference)
        if self._notice_requires_response(notice) and not responses:
            return _error(
                "RESPONSE_REQUIRED",
                f"notice {notice_reference} is {notice.kind} and needs the recipient's recorded ACCEPTED or DECLINED "
                "response before closure",
                409,
            )
        flagged = [response.response_reference for response in responses if response.review_flag]
        if flagged:
            return _error(
                "ACCEPTANCE_UNDER_REVIEW",
                f"response(s) {flagged} on notice {notice_reference} are flagged for review after a late provider failure; "
                "closure is blocked until that is resolved",
                409,
            )
        effective_kind = notice.kind
        if notice.kind == "CORRECTION" and notice.correction_of:
            original = self.config.notices.get(notice.correction_of)
            if original is not None:
                effective_kind = original.kind
        if effective_kind == "FINAL_ASSIGNMENT":
            citation = self._current_citation(notice.cited_version_id)
            if citation is None or citation.state != "FINAL":
                return _error(
                    "VERSION_NOT_FINAL",
                    f"notice {notice_reference} cites {notice.cited_version_id} which is not recorded FINAL by RosterGrid; "
                    "a final assignment confirmation cannot close yet",
                    409,
                )
        notice.state = "CLOSED"
        notice.closed_at = self._now()
        return {"success": True, "closed": True, **self._notice_bundle(notice)}

    @tool
    def void_notice(self, notice_reference: str) -> dict:
        """Void an unsent draft so it never reaches the recipient.

        Only a DRAFT with no delivery attempt can be voided; it takes no receipt, carries no
        delivery evidence and stays readable as VOID. A notice that already went out is corrected
        with a CORRECTION notice instead, never unsent.

        Args:
            notice_reference: The DRAFT notice to retire.

        Returns:
            The VOID notice with voided_at and a note that it carries no receipt.
        """
        if not isinstance(notice_reference, str) or not notice_reference.strip():
            return _error("NOTICE_REFERENCE_REQUIRED", f"notice_reference is required; received {notice_reference!r}", 422)
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _error("NOTICE_NOT_FOUND", f"no notice {notice_reference!r} is recorded", 404)
        if notice.state != "DRAFT":
            return _error(
                "NOT_VOIDABLE",
                f"notice {notice_reference} is {notice.state}; only a DRAFT can be voided. Send a CORRECTION instead for "
                "a notice that already went out",
                409,
            )
        attempts = self._attempts_for(notice_reference)
        if attempts:
            return _error(
                "NOT_VOIDABLE",
                f"notice {notice_reference} already has attempt {attempts[0].attempt_reference}; sent notices are "
                "immutable evidence and are corrected, not voided",
                409,
            )
        notice.state = "VOID"
        notice.voided_at = self._now()
        return {
            "success": True,
            "voided": True,
            "notice": _notice_public(notice),
            "note": "VOID drafts have no receipt, do not reach the recipient and are excluded from closure counts",
        }

    @tool
    def get_notice(self, notice_reference: str) -> dict:
        """Read one notice with all of its attempts, delivery events and responses.

        Returns the notice exactly as sent (subject, body, cited version and lines) together with
        every delivery attempt and its ordered provider events, every recorded response, and the
        correction notices that point at it.

        Args:
            notice_reference: Notice reference returned by create_notice_draft.

        Returns:
            The notice, cited line detail, attempts with events, responses and delivery evidence state.
        """
        if not isinstance(notice_reference, str) or not notice_reference.strip():
            return _error("NOTICE_REFERENCE_REQUIRED", f"notice_reference is required; received {notice_reference!r}", 422)
        notice = self.config.notices.get(notice_reference)
        if notice is None:
            return _error("NOTICE_NOT_FOUND", f"no notice {notice_reference!r} is recorded", 404)
        return {"success": True, **self._notice_bundle(notice)}

    @tool
    def list_notices_by_case(self, case_key: str, limit: int = 20, offset: int = 0) -> dict:
        """List the notices recorded for one case key, newest first.

        Scoped to a single case key so a line change can be followed through offer, late-change,
        final confirmation, correction and escalation notices. Supports paging with limit and
        offset over a stable order; no unscoped listing is offered.

        Args:
            case_key: Opaque case identifier shared by the notices about one roster line change.
            limit: Page size from 1 to 100; defaults to 20.
            offset: Zero-based index into the ordered list; defaults to 0.

        Returns:
            case notices in created order, the total count and next_offset for the following page.
        """
        if not isinstance(case_key, str) or not case_key.strip():
            return _error("CASE_KEY_REQUIRED", f"case_key is required; received {case_key!r}", 422)
        paging = self._validate_paging(limit, offset)
        if isinstance(paging, dict) and paging.get("success") is False:
            return paging
        limit_value, offset_value = paging
        rows = [notice for notice in self.config.notices.values() if notice.case_key == case_key]
        rows.sort(key=lambda notice: (notice.created_at, notice.notice_reference))
        page = rows[offset_value : offset_value + limit_value]
        next_offset = offset_value + limit_value if offset_value + limit_value < len(rows) else None
        return {
            "success": True,
            "case_key": case_key,
            "notices": [_notice_public(notice) for notice in page],
            "count": len(rows),
            "next_offset": next_offset,
        }

    @tool
    def list_notices_by_staff(self, staff_reference: str, limit: int = 20, offset: int = 0) -> dict:
        """List the notices addressed to one exact staff reference, newest first.

        Scoped to a single exact staff reference, so the two 'Jordan Reyes' records can never be
        combined: JR-104 and JR-207 are listed separately. Supports paging with limit and offset
        over a stable order.

        Args:
            staff_reference: Exact opaque StaffAtlas reference such as 'JR-207'.
            limit: Page size from 1 to 100; defaults to 20.
            offset: Zero-based index into the ordered list; defaults to 0.

        Returns:
            that reference's notices in created order, the total count and next_offset.
        """
        if not isinstance(staff_reference, str) or not staff_reference.strip():
            return _error("STAFF_REFERENCE_REQUIRED", f"staff_reference is required; received {staff_reference!r}", 422)
        paging = self._validate_paging(limit, offset)
        if isinstance(paging, dict) and paging.get("success") is False:
            return paging
        limit_value, offset_value = paging
        rows = [notice for notice in self.config.notices.values() if notice.recipient_staff_reference == staff_reference]
        rows.sort(key=lambda notice: (notice.created_at, notice.notice_reference))
        page = rows[offset_value : offset_value + limit_value]
        next_offset = offset_value + limit_value if offset_value + limit_value < len(rows) else None
        return {
            "success": True,
            "staff_reference": staff_reference,
            "notices": [_notice_public(notice) for notice in page],
            "count": len(rows),
            "next_offset": next_offset,
        }

    # --- end of tools ---


TOOL_CLASS = CrewMail
