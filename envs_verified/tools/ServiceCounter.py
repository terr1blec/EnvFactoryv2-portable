"""ServiceCounter — the front-counter clerk's hold-and-notify desk.

Larkspur College Bookshop, Wilton, Vermont.  FA26 BIOL 201 adopted text.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

TZ = ZoneInfo("America/New_York")
UTC = timezone.utc

VariantCode = Literal["NEW", "USED", "RENTAL"]
LineSource = Literal["WEB_ORDER", "COUNTER_PREPAID"]
LineStatus = Literal["WAITING", "HELD", "FILLED", "EXPIRED", "WITHDRAWN", "VOID"]
HoldStatus = Literal["OPEN", "FILLED", "EXPIRED", "RELEASED", "CANCELLED"]
NoticeStatus = Literal["QUEUED", "SENT", "DELIVERED", "FAILED", "SUPPRESSED"]
ChannelCode = Literal["EMAIL", "SMS"]
Standing = Literal["CURRENT", "SUPERSEDED"]

VARIANTS: List[str] = ["NEW", "USED", "RENTAL"]
LINE_SOURCES: List[str] = ["WEB_ORDER", "COUNTER_PREPAID"]
LINE_STATUSES: List[str] = ["WAITING", "HELD", "FILLED", "EXPIRED", "WITHDRAWN", "VOID"]
HOLD_STATUSES: List[str] = ["OPEN", "FILLED", "EXPIRED", "RELEASED", "CANCELLED"]
CLOSE_REASON_CODES: List[str] = [
    "PICKED_UP", "WINDOW_ELAPSED", "CUSTOMER_CANCELLED", "ORDER_WITHDRAWN",
    "WRONG_LINE", "WRONG_VARIANT", "STOCK_POSTING_WITHDRAWN", "READER_DECLINED",
]
LINE_CORRECTION_REASONS: List[str] = [
    "MIS_KEYED_LINE", "WRONG_CUSTOMER", "WRONG_EDITION", "WRONG_VARIANT",
    "WRONG_QUANTITY", "WRONG_PLACED_TIME", "DUPLICATE_LINE", "WRONG_DESTINATION",
]
HOLD_CORRECTION_REASONS: List[str] = [
    "WRONG_LINE", "WRONG_VARIANT", "WRONG_QUANTITY", "WRONG_VERSION", "READER_REQUEST",
]
CORRECTION_REASON_CODES: List[str] = [
    "MIS_KEYED_LINE", "WRONG_CUSTOMER", "WRONG_EDITION", "WRONG_VARIANT",
    "WRONG_QUANTITY", "WRONG_PLACED_TIME", "DUPLICATE_LINE", "WRONG_DESTINATION",
    "WRONG_VERSION", "READER_REQUEST",
]
NOTICE_STATUSES: List[str] = ["QUEUED", "SENT", "DELIVERED", "FAILED", "SUPPRESSED"]
NOTICE_FAILURE_CODES: List[str] = [
    "NO_DESTINATION", "INVALID_DESTINATION", "PROVIDER_REJECTED", "MAILBOX_FULL",
]
WITHDRAW_REASONS: List[str] = [
    "CUSTOMER_CANCELLED", "ORDER_WITHDRAWN", "DUPLICATE_LINE", "MIS_KEYED",
]

PICKUP_WINDOW_DAYS = 7
COUNTER_OPEN_LOCAL = "09:00"
COUNTER_CLOSE_LOCAL = "17:00"
COUNTER_HOURS_DAYS = "MON-FRI"
TERM_CODE = "FA26"

EDN_BIOL201_4E = "EDN-BIOL201-4E"
ISBN_BIOL201_4E = "9780123456789"
EDN_BIOL201_3E = "EDN-BIOL201-3E"
ISBN_BIOL201_3E = "9780123456782"


# --------------------------------------------------------------------------- models
class LineCorrection(BaseModel):
    reason_code: str
    changed_fields: List[str]
    prior_values: Dict[str, str]
    corrected_at: str


class QueueLine(BaseModel):
    line_reference: str
    source: LineSource
    source_reference: str
    line_number: int
    term_code: str
    course_code: str
    edition_id: str
    isbn13: str
    variant_code: VariantCode
    quantity: int = Field(ge=1)
    captured_amount_usd: float = Field(ge=0)
    customer_name: str
    contact_channel: Optional[ChannelCode] = None
    destination: Optional[str] = None
    placed_at: str
    variant_substitute_allowed: bool = False
    alternate_edition_allowed: bool = False
    status: LineStatus = "WAITING"
    hold_reference: Optional[str] = None
    recorded_at: str
    corrections: List[LineCorrection] = Field(default_factory=list)


class StockLine(BaseModel):
    variant_code: VariantCode
    on_hand: int = Field(ge=0)
    reserved: int = Field(ge=0)
    available: int = Field(ge=0)


class StockPositionVersionMirror(BaseModel):
    version_number: int
    edition_id: str
    isbn13: str
    issued_at: str
    standing: Standing = "CURRENT"
    lines: List[StockLine] = Field(default_factory=list)
    mirrored_at: str


class HoldCorrection(BaseModel):
    reason_code: str
    changed_fields: List[str]
    prior_values: Dict[str, str]
    corrected_at: str


class Hold(BaseModel):
    hold_reference: str
    line_reference: str
    edition_id: str
    isbn13: str
    variant_code: VariantCode
    quantity: int = Field(ge=1)
    stock_position_version_number: int
    alternate_adoption_reference: Optional[str] = None
    issued_at: str
    pickup_window_start_local: str
    pickup_window_end_local: str
    expires_at: str
    status: HoldStatus = "OPEN"
    closed_at: Optional[str] = None
    close_reason_code: Optional[str] = None
    notice_reference: str
    corrections: List[HoldCorrection] = Field(default_factory=list)


class NoticeAttemptCorrection(BaseModel):
    prior_outcome: str
    prior_failure_code: Optional[str] = None
    prior_provider_message_reference: Optional[str] = None
    corrected_at: str


class NoticeAttempt(BaseModel):
    attempt_number: int
    channel: Optional[ChannelCode] = None
    destination: Optional[str] = None
    outcome: NoticeStatus
    provider_message_reference: Optional[str] = None
    failure_code: Optional[str] = None
    recorded_at: str
    corrections: List[NoticeAttemptCorrection] = Field(default_factory=list)


class HoldNotice(BaseModel):
    notice_reference: str
    hold_reference: str
    line_reference: str
    notice_kind: Literal["HOLD_READY"] = "HOLD_READY"
    channel: Optional[ChannelCode] = None
    destination: Optional[str] = None
    status: NoticeStatus = "QUEUED"
    attempts: List[NoticeAttempt] = Field(default_factory=list)


class CounterEvent(BaseModel):
    event_reference: str
    action: str
    line_reference: Optional[str] = None
    hold_reference: Optional[str] = None
    at: str
    detail: str = ""
    changed_fields: List[str] = Field(default_factory=list)
    reason_code: Optional[str] = None


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    lines: Dict[str, QueueLine] = Field(default_factory=dict)
    versions: Dict[str, StockPositionVersionMirror] = Field(default_factory=dict)
    holds: Dict[str, Hold] = Field(default_factory=dict)
    notices: Dict[str, HoldNotice] = Field(default_factory=dict)
    events: Dict[str, CounterEvent] = Field(default_factory=dict)
    line_seq: int = 0
    hold_seq: int = 0
    notice_seq: int = 0
    event_seq: int = 0


DATABASE_SCHEMA = [
    LineCorrection,
    QueueLine,
    StockLine,
    StockPositionVersionMirror,
    HoldCorrection,
    Hold,
    NoticeAttemptCorrection,
    NoticeAttempt,
    HoldNotice,
    CounterEvent,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/lines", "/versions",
    ],
    "advance": ["/lines"],
    "protected": [
        "/line_seq", "/hold_seq", "/notice_seq", "/event_seq",
        "/holds/*/hold_reference", "/notices/*/notice_reference",
        "/events/*/event_reference",
    ],
    "collections": {
        "/lines": {"key": "line_reference", "counter": "/line_seq"},
        "/versions": {"key": "version_number"},
        "/holds": {"key": "hold_reference", "counter": "/hold_seq"},
        "/notices": {"key": "notice_reference", "counter": "/notice_seq"},
        "/events": {"key": "event_reference", "counter": "/event_seq"},
    },
}


# --------------------------------------------------------------------------- helpers
def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant with an offset; refuse naive or malformed text."""
    if not isinstance(value, str):
        raise ValueError("instant must be an ISO 8601 string with an offset")
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except Exception:
        raise ValueError("instant must be an ISO 8601 string with an offset")
    if parsed.tzinfo is None:
        raise ValueError("instant must carry a UTC offset")
    return parsed


def _fmt(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat()


def _local(dt: datetime) -> datetime:
    return dt.astimezone(TZ)


def _local_date(dt: datetime) -> str:
    return _local(dt).date().isoformat()


def _parse_local_date(value: str) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD calendar date")
    text = value.strip()
    try:
        parsed = date.fromisoformat(text)
    except Exception:
        raise ValueError("date must be a YYYY-MM-DD calendar date")
    if parsed.isoformat() != text:
        raise ValueError("date must be a YYYY-MM-DD calendar date")
    return parsed


def _expiry_for(end_local: date) -> str:
    """17:00 America/New_York on the end date, rendered in UTC."""
    local_dt = datetime(
        end_local.year, end_local.month, end_local.day, 17, 0, 0, tzinfo=TZ
    )
    return _fmt(local_dt)


def _require_text(value: Optional[str], field: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string")
    if not value.strip():
        raise ValueError(f"{field} must not be blank")
    return value


def _require_int(value, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field} must be an integer")
    return value


def _require_number(value, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a number")
    if value != value or value in (float("inf"), float("-inf")):
        raise ValueError(f"{field} must be a finite number")
    return float(value)


def _refuse(code: str, message: str, field: Optional[str] = None) -> dict:
    error = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _now(state: MainModel) -> datetime:
    return _parse_instant(state.current_time)


def _open_holds_on_line(state: MainModel, line_reference: str) -> List[Hold]:
    return [
        h for h in state.holds.values()
        if h.line_reference == line_reference and h.status == "OPEN"
    ]


def _current_version(state: MainModel, edition_id: str) -> Optional[StockPositionVersionMirror]:
    current: Optional[StockPositionVersionMirror] = None
    for version in state.versions.values():
        if version.edition_id != edition_id:
            continue
        if current is None or version.version_number > current.version_number:
            current = version
    return current


def _version_line(version: StockPositionVersionMirror, variant: str) -> Optional[StockLine]:
    for row in version.lines:
        if row.variant_code == variant:
            return row
    return None


def _committed(state: MainModel, version_number: int) -> Dict[str, int]:
    totals: Dict[str, int] = {}
    for hold in state.holds.values():
        if hold.status != "OPEN" or hold.stock_position_version_number != version_number:
            continue
        totals[hold.variant_code] = totals.get(hold.variant_code, 0) + hold.quantity
    return totals


def _allocatable(state: MainModel, edition_id: str, variant: str) -> int:
    version = _current_version(state, edition_id)
    if version is None:
        return 0
    row = _version_line(version, variant)
    if row is None:
        return 0
    committed = _committed(state, version.version_number).get(variant, 0)
    return row.available - committed


def _queue_key(line: QueueLine):
    return (_parse_instant(line.placed_at), line.line_reference)


def _queue_position(state: MainModel, line: QueueLine) -> Optional[int]:
    if line.status != "WAITING":
        return None
    peers = [
        other for other in state.lines.values()
        if other.status == "WAITING"
        and other.edition_id == line.edition_id
        and other.variant_code == line.variant_code
    ]
    peers.sort(key=_queue_key)
    for index, other in enumerate(peers, start=1):
        if other.line_reference == line.line_reference:
            return index
    return None


def _next_id(state: MainModel, collection: str, seq_field: str, prefix: str) -> str:
    counter = getattr(state, seq_field)
    taken = set(getattr(state, collection).keys())
    while True:
        counter += 1
        candidate = f"{prefix}{counter:04d}"
        if candidate not in taken:
            break
    setattr(state, seq_field, counter)
    return candidate


def _log_event(
    state: MainModel,
    action: str,
    detail: str = "",
    line_reference: Optional[str] = None,
    hold_reference: Optional[str] = None,
    changed_fields: Optional[List[str]] = None,
    reason_code: Optional[str] = None,
) -> None:
    reference = _next_id(state, "events", "event_seq", "EVT-")
    state.events[reference] = CounterEvent(
        event_reference=reference,
        action=action,
        line_reference=line_reference,
        hold_reference=hold_reference,
        at=state.current_time,
        detail=detail,
        changed_fields=list(changed_fields or []),
        reason_code=reason_code,
    )


def _local_block(dt: datetime) -> dict:
    local = _local(dt)
    return {"utc": _fmt(dt), "local": local.isoformat(), "time_zone": "America/New_York"}


def _notice_summary(notice: Optional[HoldNotice]) -> Optional[dict]:
    if notice is None:
        return None
    return {
        "notice_reference": notice.notice_reference,
        "status": notice.status,
        "channel": notice.channel,
        "destination": notice.destination,
        "attempts": [
            {
                "attempt_number": a.attempt_number,
                "channel": a.channel,
                "destination": a.destination,
                "outcome": a.outcome,
                "provider_message_reference": a.provider_message_reference,
                "failure_code": a.failure_code,
                "recorded_at": a.recorded_at,
                "corrections": [c.model_dump() for c in a.corrections],
            }
            for a in notice.attempts
        ],
    }


def _hold_detail(state: MainModel, hold: Hold) -> dict:
    line = state.lines.get(hold.line_reference)
    now = _now(state)
    overdue = hold.status == "OPEN" and _parse_instant(hold.expires_at) <= now
    return {
        "hold_reference": hold.hold_reference,
        "line_reference": hold.line_reference,
        "customer_name": line.customer_name if line else None,
        "source_reference": line.source_reference if line else None,
        "edition_id": hold.edition_id,
        "isbn13": hold.isbn13,
        "variant_code": hold.variant_code,
        "quantity": hold.quantity,
        "stock_position_version_number": hold.stock_position_version_number,
        "alternate_adoption_reference": hold.alternate_adoption_reference,
        "issued_at": hold.issued_at,
        "pickup_window_start_local": hold.pickup_window_start_local,
        "pickup_window_end_local": hold.pickup_window_end_local,
        "expires_at": hold.expires_at,
        "status": hold.status,
        "overdue": overdue,
        "closed_at": hold.closed_at,
        "close_reason_code": hold.close_reason_code,
        "line_status": line.status if line else None,
        "notice": _notice_summary(state.notices.get(hold.notice_reference)),
        "corrections": [c.model_dump() for c in hold.corrections],
    }


def _line_summary(state: MainModel, line: QueueLine) -> dict:
    return {
        "line_reference": line.line_reference,
        "source": line.source,
        "source_reference": line.source_reference,
        "customer_name": line.customer_name,
        "edition_id": line.edition_id,
        "variant_code": line.variant_code,
        "quantity": line.quantity,
        "placed_at": line.placed_at,
        "status": line.status,
        "hold_reference": line.hold_reference,
        "queue_position": _queue_position(state, line),
    }


def _line_full(state: MainModel, line: QueueLine) -> dict:
    return {
        "line_reference": line.line_reference,
        "source": line.source,
        "source_reference": line.source_reference,
        "line_number": line.line_number,
        "term_code": line.term_code,
        "course_code": line.course_code,
        "edition_id": line.edition_id,
        "isbn13": line.isbn13,
        "variant_code": line.variant_code,
        "quantity": line.quantity,
        "captured_amount_usd": line.captured_amount_usd,
        "customer_name": line.customer_name,
        "contact_channel": line.contact_channel,
        "destination": line.destination,
        "placed_at": line.placed_at,
        "variant_substitute_allowed": line.variant_substitute_allowed,
        "alternate_edition_allowed": line.alternate_edition_allowed,
        "status": line.status,
        "hold_reference": line.hold_reference,
        "queue_position": _queue_position(state, line),
        "recorded_at": line.recorded_at,
        "corrections": [c.model_dump() for c in line.corrections],
    }


def _version_payload(version: StockPositionVersionMirror) -> dict:
    return {
        "version_number": version.version_number,
        "edition_id": version.edition_id,
        "isbn13": version.isbn13,
        "issued_at": version.issued_at,
        "standing": version.standing,
        "lines": [row.model_dump() for row in version.lines],
        "mirrored_at": version.mirrored_at,
    }


def _hold_brief(hold: Hold, line: Optional[QueueLine]) -> dict:
    return {
        "hold_reference": hold.hold_reference,
        "line_reference": hold.line_reference,
        "customer_name": line.customer_name if line else None,
        "edition_id": hold.edition_id,
        "variant_code": hold.variant_code,
        "quantity": hold.quantity,
        "stock_position_version_number": hold.stock_position_version_number,
        "pickup_window_start_local": hold.pickup_window_start_local,
        "pickup_window_end_local": hold.pickup_window_end_local,
        "expires_at": hold.expires_at,
        "status": hold.status,
        "close_reason_code": hold.close_reason_code,
    }


def _allocatable_listing(state: MainModel, edition_id: str) -> List[dict]:
    version = _current_version(state, edition_id)
    if version is None:
        return []
    committed = _committed(state, version.version_number)
    rows = []
    for row in version.lines:
        rows.append({
            "variant_code": row.variant_code,
            "version_number": version.version_number,
            "allocatable": row.available - committed.get(row.variant_code, 0),
        })
    return rows


def _notice_message(hold: Hold, line: QueueLine) -> str:
    if hold.edition_id != line.edition_id:
        where = f"{hold.variant_code} copy of {hold.edition_id}"
    else:
        where = f"{hold.variant_code} copy"
    return (
        f"HOLD_READY {where} of {line.course_code} held; "
        f"pick up through {hold.pickup_window_end_local}"
    )


def _inside_counter_hours(state: MainModel, hold: Hold) -> bool:
    instant = _now(state)
    if instant >= _parse_instant(hold.expires_at):
        return False
    now = _local(instant)
    start = _parse_local_date(hold.pickup_window_start_local)
    end = _parse_local_date(hold.pickup_window_end_local)
    if not (start <= now.date() <= end):
        return False
    if now.weekday() > 4:
        return False
    return (9, 0) <= (now.hour, now.minute) < (17, 0)


# --------------------------------------------------------------------------- fixtures
def _seed_state() -> dict:
    opening = "2026-07-20T14:00:00+00:00"
    lines: Dict[str, QueueLine] = {}

    def add_line(
        reference: str,
        source: str,
        source_reference: str,
        placed_at: str,
        customer_name: str,
        destination: Optional[str],
        channel: Optional[str],
        variant: str = "NEW",
        quantity: int = 1,
        edition_id: str = EDN_BIOL201_4E,
        isbn13: str = ISBN_BIOL201_4E,
        amount: float = 148.5,
        variant_sub: bool = False,
        alternate: bool = False,
    ) -> None:
        lines[reference] = QueueLine(
            line_reference=reference,
            source=source,
            source_reference=source_reference,
            line_number=1,
            term_code=TERM_CODE,
            course_code="BIOL 201",
            edition_id=edition_id,
            isbn13=isbn13,
            variant_code=variant,
            quantity=quantity,
            captured_amount_usd=amount,
            customer_name=customer_name,
            contact_channel=channel,
            destination=destination,
            placed_at=placed_at,
            variant_substitute_allowed=variant_sub,
            alternate_edition_allowed=alternate,
            status="WAITING",
            hold_reference=None,
            recorded_at=opening,
        )

    # 41 opening WAITING new-copy lines for the 4th edition, interleaved sources,
    # oldest first.  Marisol Quintero sits at position 9 (inside the oldest 34).
    web_readers = [
        ("Devon Ashby", "d.ashby@larkspur.edu"),
        ("Priya Raman", "p.raman@larkspur.edu"),
        ("Owen Baptiste", "o.baptiste@larkspur.edu"),
        ("Hana Ferreira", "h.ferreira@larkspur.edu"),
        ("Luis Okonkwo", "l.okonkwo@larkspur.edu"),
        ("Tessa Lindqvist", "t.lindqvist@larkspur.edu"),
        ("Marcus Delaney", "m.delaney@larkspur.edu"),
        ("Ines Barros", "i.barros@larkspur.edu"),
        ("Marisol Quintero", "m.quintero@larkspur.edu"),
        ("Rowan Petrov", "r.petrov@larkspur.edu"),
        ("Amara Osei", "a.osei@larkspur.edu"),
        ("Felix Trần", "f.tran@larkspur.edu"),
        ("Juno Castellanos", "j.castellanos@larkspur.edu"),
        ("Bram Visser", "b.visser@larkspur.edu"),
        ("Nadia Haddad", "n.haddad@larkspur.edu"),
        ("Emil Sorensen", "e.sorensen@larkspur.edu"),
        ("Lucia Ferrari", "l.ferrari@larkspur.edu"),
        ("Kwame Mensah", "k.mensah@larkspur.edu"),
        ("Sofia Marchetti", "s.marchetti@larkspur.edu"),
        ("Dmitri Volkov", "d.volkov@larkspur.edu"),
        ("Yara Nasser", "y.nasser@larkspur.edu"),
        ("Caleb Whitfield", "c.whitfield@larkspur.edu"),
        ("Mei-Lin Chao", "m.chao@larkspur.edu"),
        ("Idris Bakare", "i.bakare@larkspur.edu"),
        ("Anouk Devries", "a.devries@larkspur.edu"),
        ("Rafael Duarte", "r.duarte@larkspur.edu"),
        ("Sinead Byrne", "s.byrne@larkspur.edu"),
        ("Tobias Krause", "t.krause@larkspur.edu"),
        ("Noor Rahimi", None),
    ]
    counter_readers = [
        ("Grace Whitlock", "g.whitlock@larkspur.edu"),
        ("Peter Nkemelu", "p.nkemelu@larkspur.edu"),
        ("Alicia Fontaine", None),
        ("Bruno Salgado", "b.salgado@larkspur.edu"),
        ("Hattie Okafor", "h.okafor@larkspur.edu"),
        ("Sam Ellison", "s.ellison@larkspur.edu"),
        ("Vera Kaminski", "v.kaminski@larkspur.edu"),
        ("Jonah Reyes", "j.reyes@larkspur.edu"),
        ("Fatima Zahra", "f.zahra@larkspur.edu"),
        ("Colin Mercer", "c.mercer@larkspur.edu"),
        ("Ivy Sandoval", "i.sandoval@larkspur.edu"),
        ("Tomas Halvorsen", None),
    ]

    # Deterministic interleave of the two sources over 14-19 July.
    slots: List[tuple] = []
    day_offsets = ["14", "15", "16", "17", "18", "19"]
    for index in range(41):
        day = day_offsets[index % len(day_offsets)]
        hour = 13 + (index // len(day_offsets))
        minute = (index * 7) % 60
        slots.append((day, hour, minute))
    slots.sort()

    web_iter = iter(web_readers)
    counter_iter = iter(counter_readers)
    # Web orders first at each slot where both sources compete; alternate by index.
    order: List[str] = []
    wi = 0
    ci = 0
    for index in range(41):
        if index % 3 == 1:
            if ci < len(counter_readers):
                order.append("COUNTER_PREPAID")
                ci += 1
                continue
        if wi < len(web_readers):
            order.append("WEB_ORDER")
            wi += 1
        else:
            order.append("COUNTER_PREPAID")
            ci += 1

    web_iter = iter(web_readers)
    counter_iter = iter(counter_readers)
    web_n = 0
    counter_n = 0
    for index, (day, hour, minute) in enumerate(slots):
        placed = f"2026-07-{day}T{hour:02d}:{minute:02d}:00+00:00"
        source = order[index]
        if source == "WEB_ORDER":
            name, dest = next(web_iter)
            web_n += 1
            reference = f"WS-2026-07{day}-{web_n:04d}"
            add_line(
                f"QL-{index + 1:04d}", "WEB_ORDER", reference, placed, name, dest,
                "EMAIL" if dest else None,
            )
        else:
            name, dest = next(counter_iter)
            counter_n += 1
            reference = f"CP-2026-07{day}-{counter_n:03d}"
            add_line(
                f"QL-{index + 1:04d}", "COUNTER_PREPAID", reference, placed, name, dest,
                "EMAIL" if dest else None,
            )

    # Marisol's line must be the documented 2026-07-17 online order.
    marisol = lines["QL-0009"]
    marisol.customer_name = "Marisol Quintero"
    marisol.destination = "m.quintero@larkspur.edu"
    marisol.contact_channel = "EMAIL"
    marisol.source = "WEB_ORDER"
    marisol.source_reference = "WS-2026-0717-0142"
    marisol.placed_at = "2026-07-17T19:24:00+00:00"

    versions = {
        "12": StockPositionVersionMirror(
            version_number=12,
            edition_id=EDN_BIOL201_4E,
            isbn13=ISBN_BIOL201_4E,
            issued_at="2026-07-20T13:10:00+00:00",
            standing="CURRENT",
            lines=[
                StockLine(variant_code="NEW", on_hand=0, reserved=0, available=0),
                StockLine(variant_code="USED", on_hand=6, reserved=0, available=6),
            ],
            mirrored_at="2026-07-20T13:30:00+00:00",
        )
    }

    return {
        "current_time": opening,
        "lines": {k: v for k, v in lines.items()},
        "versions": versions,
        "holds": {},
        "notices": {},
        "events": {},
        "line_seq": 41,
        "hold_seq": 0,
        "notice_seq": 0,
        "event_seq": 0,
    }


# --------------------------------------------------------------------------- validation hook
def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance edits: references, totals, committed history."""
    lines = after.get("lines", {})
    versions = after.get("versions", {})
    holds = after.get("holds", {})
    notices = after.get("notices", {})

    for key, line in lines.items():
        if line.get("line_reference") != key:
            raise ValueError(
                f"line {key}: line_reference must equal its key '{key}', "
                f"got '{line.get('line_reference')}'"
            )
        if line.get("variant_code") not in VARIANTS:
            raise ValueError(
                f"line {key}: variant_code '{line.get('variant_code')}' is not one of "
                f"{', '.join(VARIANTS)}"
            )
        if line.get("status") not in LINE_STATUSES:
            raise ValueError(
                f"line {key}: status '{line.get('status')}' is not one of "
                f"{', '.join(LINE_STATUSES)}"
            )
        if int(line.get("quantity", 0)) < 1:
            raise ValueError(f"line {key}: quantity must be at least 1")
        hold_reference = line.get("hold_reference")
        if hold_reference is not None and hold_reference not in holds:
            raise ValueError(
                f"line {key}: hold_reference '{hold_reference}' names no hold; "
                f"use one of {', '.join(sorted(holds)) or '(no holds)'}"
            )

    for key, version in versions.items():
        if str(version.get("version_number")) != str(key):
            raise ValueError(
                f"version {key}: version_number must equal its key '{key}', "
                f"got '{version.get('version_number')}'"
            )
        seen: List[str] = []
        for row in version.get("lines", []):
            code = row.get("variant_code")
            if code not in VARIANTS:
                raise ValueError(
                    f"version {key}: variant_code '{code}' is not one of "
                    f"{', '.join(VARIANTS)}"
                )
            if code in seen:
                raise ValueError(f"version {key}: variant '{code}' appears more than once")
            seen.append(code)
            on_hand = int(row.get("on_hand", 0))
            reserved = int(row.get("reserved", 0))
            available = int(row.get("available", 0))
            if min(on_hand, reserved, available) < 0:
                raise ValueError(f"version {key}: variant '{code}' counts must be >= 0")
            if reserved + available > on_hand:
                raise ValueError(
                    f"version {key}: variant '{code}' has reserved {reserved} + available "
                    f"{available} > on_hand {on_hand}"
                )

    for key, hold in holds.items():
        if hold.get("hold_reference") != key:
            raise ValueError(
                f"hold {key}: hold_reference must equal its key '{key}', "
                f"got '{hold.get('hold_reference')}'"
            )
        line_reference = hold.get("line_reference")
        if line_reference not in lines:
            raise ValueError(
                f"hold {key}: line_reference '{line_reference}' names no queue line"
            )
        notice_reference = hold.get("notice_reference")
        if notice_reference not in notices:
            raise ValueError(
                f"hold {key}: notice_reference '{notice_reference}' names no notice"
            )
        if hold.get("variant_code") not in VARIANTS:
            raise ValueError(
                f"hold {key}: variant_code '{hold.get('variant_code')}' is not sellable"
            )
        if hold.get("status") not in HOLD_STATUSES:
            raise ValueError(
                f"hold {key}: status '{hold.get('status')}' is not one of "
                f"{', '.join(HOLD_STATUSES)}"
            )
        if int(hold.get("quantity", 0)) < 1:
            raise ValueError(f"hold {key}: quantity must be at least 1")

    for key, notice in notices.items():
        if notice.get("notice_reference") != key:
            raise ValueError(
                f"notice {key}: notice_reference must equal its key '{key}', "
                f"got '{notice.get('notice_reference')}'"
            )
        if notice.get("hold_reference") not in holds:
            raise ValueError(
                f"notice {key}: hold_reference '{notice.get('hold_reference')}' "
                f"names no hold"
            )

    # A line is HELD only with an OPEN hold, and each line has at most one OPEN hold.
    open_per_line: Dict[str, int] = {}
    for hold in holds.values():
        if hold.get("status") == "OPEN":
            line_reference = hold.get("line_reference")
            open_per_line[line_reference] = open_per_line.get(line_reference, 0) + 1
    for line_reference, count in open_per_line.items():
        if count > 1:
            raise ValueError(
                f"line {line_reference}: {count} OPEN holds exist; at most one is allowed"
            )
    for key, line in lines.items():
        if line.get("status") == "HELD" and open_per_line.get(key, 0) != 1:
            raise ValueError(
                f"line {key}: status HELD requires exactly one OPEN hold, found "
                f"{open_per_line.get(key, 0)}"
            )


# --------------------------------------------------------------------------- environment
class ServiceCounter:
    """The front-counter clerk's hold-and-notify desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**(config if config else _seed_state()))

    # ------------------------------------------------------------------ reference
    @tool
    def get_counter_reference(self) -> dict:
        """Read the counter's code sets, hours, time zone, pickup-window policy and current instant.

        Returns the shared sellable variants, line sources and statuses, hold statuses, close
        and correction reason codes, notice statuses and failure codes, counter hours, the
        America/New_York time zone, the seven-day pickup-window policy, the current instant in
        UTC and local renderings, and one row per edition in the queue.

        Returns:
            dict: reference payload with `current_time`, `pickup_window_policy` and
            `editions_in_queue` (edition_id, isbn13, course_codes, waiting and held counts,
            current_stock_position_version).
        """
        state = self.config
        now = _now(state)
        editions: Dict[str, dict] = {}
        for line in state.lines.values():
            row = editions.get(line.edition_id)
            if row is None:
                row = {
                    "edition_id": line.edition_id,
                    "isbn13": line.isbn13,
                    "course_codes": [],
                    "waiting_lines": 0,
                    "held_lines": 0,
                    "current_stock_position_version": None,
                }
                editions[line.edition_id] = row
            if line.course_code not in row["course_codes"]:
                row["course_codes"].append(line.course_code)
            if line.status == "WAITING":
                row["waiting_lines"] += 1
            elif line.status == "HELD":
                row["held_lines"] += 1
        for edition_id, row in editions.items():
            version = _current_version(state, edition_id)
            row["current_stock_position_version"] = (
                version.version_number if version else None
            )
            row["course_codes"] = sorted(row["course_codes"])
        return {
            "current_time": _local_block(now),
            "counter_hours": {
                "open_local": COUNTER_OPEN_LOCAL,
                "close_local": COUNTER_CLOSE_LOCAL,
                "days": COUNTER_HOURS_DAYS,
            },
            "pickup_window_policy": {"days": PICKUP_WINDOW_DAYS, "expires_at_local": COUNTER_CLOSE_LOCAL},
            "term_code": TERM_CODE,
            "variants": list(VARIANTS),
            "line_sources": list(LINE_SOURCES),
            "line_statuses": list(LINE_STATUSES),
            "hold_statuses": list(HOLD_STATUSES),
            "close_reason_codes": list(CLOSE_REASON_CODES),
            "correction_reason_codes": list(CORRECTION_REASON_CODES),
            "notice_statuses": list(NOTICE_STATUSES),
            "notice_failure_codes": list(NOTICE_FAILURE_CODES),
            "editions_in_queue": [editions[k] for k in sorted(editions)],
        }

    # ------------------------------------------------------------------ stock mirrors
    @tool
    def record_stock_position_version(
        self,
        version_number: int,
        edition_id: str,
        isbn13: str,
        issued_at: str,
        lines: List[Dict[str, Union[str, int]]],
    ) -> dict:
        """Mirror one numbered StockRoom stock position version so posted copies become reservable.

        The version number must exceed every version already recorded for the edition; issued_at
        is an ISO 8601 instant with an offset and may not be later than the current clock. Each
        line carries variant_code (NEW, USED or RENTAL), on_hand, reserved and available in whole
        copies with available + reserved <= on_hand and no variant repeated. The stored mirror
        becomes CURRENT and the edition's previous mirror is marked SUPERSEDED; no queue line or
        hold changes until issue_holds_from_stock runs.

        Args:
            version_number: StockRoom's sequence number for this edition.
            edition_id: Edition identity as published by StockRoom, e.g. EDN-BIOL201-4E.
            isbn13: Printed 13-digit ISBN of the counted edition.
            issued_at: ISO 8601 instant StockRoom issued the version, not later than now.
            lines: One object per variant with variant_code, on_hand, reserved and available.

        Returns:
            dict: the stored mirror with version_number, standing, lines and mirrored_at, or a
            refusal naming the offending field.
        """
        state = self.config
        try:
            number = _require_int(version_number, "version_number")
            if number <= 0:
                raise ValueError("version_number must be a positive integer")
            edition = _require_text(edition_id, "edition_id")
            isbn = _require_text(isbn13, "isbn13")
            issued = _parse_instant(issued_at)
            if not isinstance(lines, list) or not lines:
                raise ValueError("lines must be a non-empty list of variant rows")
            now = _now(state)
            if issued > now:
                raise ValueError("issued_at may not be later than the current clock")
            rows: List[StockLine] = []
            seen: List[str] = []
            for index, raw in enumerate(lines):
                if not isinstance(raw, dict):
                    raise ValueError(f"lines[{index}] must be an object")
                variant = raw.get("variant_code")
                if variant not in VARIANTS:
                    raise ValueError(
                        f"lines[{index}].variant_code must be one of {', '.join(VARIANTS)}"
                    )
                if variant in seen:
                    raise ValueError(f"lines[{index}].variant_code '{variant}' is repeated")
                seen.append(variant)
                on_hand = _require_int(raw.get("on_hand"), f"lines[{index}].on_hand")
                reserved = _require_int(raw.get("reserved"), f"lines[{index}].reserved")
                available = _require_int(raw.get("available"), f"lines[{index}].available")
                if min(on_hand, reserved, available) < 0:
                    raise ValueError(f"lines[{index}] counts must be at least 0")
                if reserved + available > on_hand:
                    raise ValueError(
                        f"lines[{index}] reserved {reserved} + available {available} "
                        f"exceeds on_hand {on_hand}"
                    )
                rows.append(
                    StockLine(
                        variant_code=variant, on_hand=on_hand,
                        reserved=reserved, available=available,
                    )
                )
        except ValueError as exc:
            return _refuse("INVALID_ARGUMENT", str(exc))

        latest = _current_version(state, edition)
        if latest is not None and number <= latest.version_number:
            return _refuse(
                "VERSION_NOT_ADVANCING",
                f"Version {number} is not newer than the latest recorded version "
                f"{latest.version_number} for this edition.",
                "version_number",
            )
        existing = state.versions.get(str(number))
        if existing is not None and existing.edition_id != edition:
            return _refuse(
                "VERSION_ALREADY_RECORDED",
                f"Version {number} is already recorded for edition "
                f"{existing.edition_id}; use a number not yet taken.",
                "version_number",
            )
        for version in state.versions.values():
            if version.edition_id == edition and version.standing == "CURRENT":
                version.standing = "SUPERSEDED"

        mirror = StockPositionVersionMirror(
            version_number=number,
            edition_id=edition,
            isbn13=isbn,
            issued_at=_fmt(issued),
            standing="CURRENT",
            lines=rows,
            mirrored_at=state.current_time,
        )
        state.versions[str(number)] = mirror
        _log_event(
            state, "RECORD_STOCK_POSITION_VERSION",
            detail=f"Mirrored stock position version {number} for {edition}",
            changed_fields=["versions"],
        )
        return _version_payload(mirror)

    @tool
    def list_stock_position_versions(
        self,
        edition_id: Optional[str] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """List mirrored StockRoom stock position versions, newest first, with their standing.

        Use it to learn which version is CURRENT before issuing or correcting a hold; a
        SUPERSEDED version can never be cited by a new hold.

        Args:
            edition_id: Restrict to one edition; omitted returns versions across all editions.
            limit: Page size, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            dict: `total`, `limit`, `offset` and `versions`, each with version_number, edition_id,
            isbn13, issued_at, standing, mirrored_at and per-variant lines.
        """
        state = self.config
        page_limit = 20 if limit is None else limit
        page_offset = 0 if offset is None else offset
        if isinstance(page_limit, bool) or not isinstance(page_limit, int) or page_limit < 1:
            return _refuse("INVALID_ARGUMENT", "limit must be a positive integer", "limit")
        page_limit = min(page_limit, 100)
        if isinstance(page_offset, bool) or not isinstance(page_offset, int) or page_offset < 0:
            return _refuse("INVALID_ARGUMENT", "offset must be a non-negative integer", "offset")
        rows = list(state.versions.values())
        if edition_id is not None:
            if not isinstance(edition_id, str):
                return _refuse("INVALID_ARGUMENT", "edition_id must be a string", "edition_id")
            rows = [row for row in rows if row.edition_id == edition_id]
        rows.sort(key=lambda row: (row.edition_id, -row.version_number))
        total = len(rows)
        window = rows[page_offset: page_offset + page_limit]
        return {
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "versions": [_version_payload(row) for row in window],
        }

    # ------------------------------------------------------------------ queue lines
    @tool
    def record_order_line(
        self,
        source: str,
        source_reference: str,
        line_number: int,
        term_code: str,
        course_code: str,
        edition_id: str,
        isbn13: str,
        variant_code: str,
        quantity: int,
        captured_amount_usd: float,
        customer_name: str,
        placed_at: str,
        contact_channel: Optional[str] = None,
        destination: Optional[str] = None,
        variant_substitute_allowed: Optional[bool] = False,
        alternate_edition_allowed: Optional[bool] = False,
    ) -> dict:
        """Mirror one outstanding order line into the single first-come queue.

        Use it for a paid online order handed over by WebStore (source WEB_ORDER, carrying the
        storefront's order reference and captured USD amount) or a prepaid request taken at the
        till (COUNTER_PREPAID). placed_at is an ISO 8601 instant with an offset, the queue sort
        key, and may not be later than the current clock. A line that is still live (WAITING,
        HELD, FILLED or EXPIRED) already using the same source, source_reference and line_number
        is refused. A missing contact channel or destination is accepted and does not block a
        later hold.

        Args:
            source: WEB_ORDER or COUNTER_PREPAID.
            source_reference: Storefront order reference, or the till's prepaid-request reference.
            line_number: Line number within the order; use 1 for COUNTER_PREPAID.
            term_code: Term sold against, e.g. FA26.
            course_code: Course the reader is buying for, e.g. BIOL 201.
            edition_id: CourseShelf edition identity carried with the order.
            isbn13: Printed 13-digit ISBN carried with the order.
            variant_code: Ordered variant NEW, USED or RENTAL.
            quantity: Whole copies ordered, at least 1.
            captured_amount_usd: USD amount captured upstream, stored verbatim.
            customer_name: Reader the line belongs to.
            placed_at: ISO 8601 instant the order was placed or the request taken.
            contact_channel: EMAIL or SMS for the hold notice; omit or null when absent.
            destination: Email address or phone number; omit or null when absent.
            variant_substitute_allowed: True when the order accepts another sellable variant.
            alternate_edition_allowed: True when the order accepts an approved alternate edition.

        Returns:
            dict: the stored line with `line_reference`, `status` WAITING, null `hold_reference`
            and `queue_position`, or a refusal naming the offending field.
        """
        state = self.config
        try:
            if source not in LINE_SOURCES:
                raise ValueError(f"source must be one of {', '.join(LINE_SOURCES)}")
            source_ref = _require_text(source_reference, "source_reference")
            number = _require_int(line_number, "line_number")
            if number < 1:
                raise ValueError("line_number must be at least 1")
            term = _require_text(term_code, "term_code")
            course = _require_text(course_code, "course_code")
            edition = _require_text(edition_id, "edition_id")
            isbn = _require_text(isbn13, "isbn13")
            if variant_code not in VARIANTS:
                raise ValueError(f"variant_code must be one of {', '.join(VARIANTS)}")
            qty = _require_int(quantity, "quantity")
            if qty < 1:
                raise ValueError("quantity must be at least 1")
            amount = _require_number(captured_amount_usd, "captured_amount_usd")
            if amount < 0:
                raise ValueError("captured_amount_usd must be at least 0")
            customer = _require_text(customer_name, "customer_name")
            placed = _parse_instant(placed_at)
            now = _now(state)
            if placed > now:
                raise ValueError("placed_at may not be later than the current clock")
            channel = contact_channel
            if channel is not None and channel not in ("EMAIL", "SMS"):
                raise ValueError("contact_channel must be EMAIL or SMS, or null")
            if destination is not None and not isinstance(destination, str):
                raise ValueError("destination must be a string, or null")
            if variant_substitute_allowed is None:
                variant_substitute_allowed = False
            if alternate_edition_allowed is None:
                alternate_edition_allowed = False
            if not isinstance(variant_substitute_allowed, bool):
                raise ValueError("variant_substitute_allowed must be a boolean")
            if not isinstance(alternate_edition_allowed, bool):
                raise ValueError("alternate_edition_allowed must be a boolean")
        except ValueError as exc:
            return _refuse("INVALID_ARGUMENT", str(exc))

        for existing in state.lines.values():
            if existing.status not in ("WAITING", "HELD", "FILLED", "EXPIRED"):
                continue
            if (
                existing.source == source
                and existing.source_reference == source_ref
                and existing.line_number == number
            ):
                return _refuse(
                    "DUPLICATE_LINE",
                    "A live line already exists for this source reference and line number.",
                    "source_reference",
                )

        reference = _next_id(state, "lines", "line_seq", "QL-")
        line = QueueLine(
            line_reference=reference,
            source=source,
            source_reference=source_ref,
            line_number=number,
            term_code=term,
            course_code=course,
            edition_id=edition,
            isbn13=isbn,
            variant_code=variant_code,
            quantity=qty,
            captured_amount_usd=amount,
            customer_name=customer,
            contact_channel=channel,
            destination=destination,
            placed_at=_fmt(placed),
            variant_substitute_allowed=variant_substitute_allowed,
            alternate_edition_allowed=alternate_edition_allowed,
            status="WAITING",
            hold_reference=None,
            recorded_at=state.current_time,
        )
        state.lines[reference] = line
        _log_event(
            state, "RECORD_ORDER_LINE",
            detail=f"Recorded {source} line for {customer}",
            line_reference=reference,
            changed_fields=["lines"],
        )
        return _line_full(state, line)

    @tool
    def correct_order_line(
        self,
        line_reference: str,
        reason_code: str,
        customer_name: Optional[str] = None,
        source_reference: Optional[str] = None,
        line_number: Optional[int] = None,
        edition_id: Optional[str] = None,
        isbn13: Optional[str] = None,
        variant_code: Optional[str] = None,
        quantity: Optional[int] = None,
        contact_channel: Optional[str] = None,
        destination: Optional[str] = None,
        placed_at: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed queue line under a reason code, keeping the prior values readable.

        Supplied fields replace the current values; omitted fields stay unchanged (a null
        contact_channel or destination also leaves the current value unchanged). A corrected
        placed_at re-sorts the line in the oldest-first queue, including into or out of the band
        a run would fill. captured_amount_usd is not correctable here. Terminal lines (FILLED,
        EXPIRED, WITHDRAWN, VOID) are refused. An existing OPEN hold is never rewritten: when
        the corrected edition or variant no longer matches it, `hold_mismatch` is true and the
        hold_reference is named so the clerk can correct or cancel that hold.

        Args:
            line_reference: The line to repair, e.g. QL-0014.
            reason_code: MIS_KEYED_LINE, WRONG_CUSTOMER, WRONG_EDITION, WRONG_VARIANT,
                WRONG_QUANTITY, WRONG_PLACED_TIME or WRONG_DESTINATION.
            customer_name: Replacement reader name.
            source_reference: Replacement storefront or till reference.
            line_number: Replacement storefront line number, at least 1.
            edition_id: Replacement edition identity.
            isbn13: Replacement printed ISBN-13.
            variant_code: Replacement ordered variant NEW, USED or RENTAL.
            quantity: Replacement whole-copy quantity, at least 1.
            contact_channel: Replacement channel EMAIL or SMS.
            destination: Replacement email address or phone number.
            placed_at: Replacement ISO 8601 instant, not later than the current clock.

        Returns:
            dict: the corrected line with `status`, `queue_position`, `hold_mismatch` and the
            append-only `corrections` trail, or a refusal naming the offending field.
        """
        state = self.config
        line = state.lines.get(line_reference) if isinstance(line_reference, str) else None
        if line is None:
            return _refuse("LINE_NOT_FOUND", "No queue line with that reference.", "line_reference")
        if line.status in ("FILLED", "EXPIRED", "WITHDRAWN", "VOID"):
            return _refuse(
                "LINE_NOT_CORRECTABLE",
                f"A line in status {line.status} cannot be corrected.",
                "line_reference",
            )
        if reason_code not in LINE_CORRECTION_REASONS:
            return _refuse(
                "INVALID_REASON_CODE",
                f"reason_code must be one of {', '.join(LINE_CORRECTION_REASONS)}.",
                "reason_code",
            )

        updates: Dict[str, object] = {}
        try:
            if customer_name is not None:
                updates["customer_name"] = _require_text(customer_name, "customer_name")
            if source_reference is not None:
                updates["source_reference"] = _require_text(source_reference, "source_reference")
            if line_number is not None:
                number = _require_int(line_number, "line_number")
                if number < 1:
                    raise ValueError("line_number must be at least 1")
                updates["line_number"] = number
            if edition_id is not None:
                updates["edition_id"] = _require_text(edition_id, "edition_id")
            if isbn13 is not None:
                updates["isbn13"] = _require_text(isbn13, "isbn13")
            if variant_code is not None:
                if variant_code not in VARIANTS:
                    raise ValueError(f"variant_code must be one of {', '.join(VARIANTS)}")
                updates["variant_code"] = variant_code
            if quantity is not None:
                qty = _require_int(quantity, "quantity")
                if qty < 1:
                    raise ValueError("quantity must be at least 1")
                updates["quantity"] = qty
            if contact_channel is not None:
                if contact_channel not in ("EMAIL", "SMS"):
                    raise ValueError("contact_channel must be EMAIL or SMS")
                updates["contact_channel"] = contact_channel
            if destination is not None:
                if not isinstance(destination, str):
                    raise ValueError("destination must be a string")
                updates["destination"] = destination
            if placed_at is not None:
                placed = _parse_instant(placed_at)
                if placed > _now(state):
                    raise ValueError("placed_at may not be later than the current clock")
                updates["placed_at"] = _fmt(placed)
        except ValueError as exc:
            return _refuse("INVALID_ARGUMENT", str(exc))

        if not updates:
            return _refuse(
                "NO_CHANGES",
                "Supply at least one field to correct.",
                "line_reference",
            )

        candidate_source = updates.get("source_reference", line.source_reference)
        candidate_number = updates.get("line_number", line.line_number)
        for other in state.lines.values():
            if other.line_reference == line.line_reference:
                continue
            if other.status not in ("WAITING", "HELD", "FILLED", "EXPIRED"):
                continue
            if (
                other.source == line.source
                and other.source_reference == candidate_source
                and other.line_number == candidate_number
            ):
                return _refuse(
                    "DUPLICATE_LINE",
                    "Another live line already uses that source reference and line number.",
                    "source_reference",
                )

        prior: Dict[str, str] = {}
        for field, value in updates.items():
            current = getattr(line, field)
            prior[field] = "" if current is None else str(current)
        changed = sorted(updates)
        candidate = line.model_copy(update=updates)
        candidate.corrections = list(line.corrections) + [
            LineCorrection(
                reason_code=reason_code,
                changed_fields=changed,
                prior_values=prior,
                corrected_at=state.current_time,
            )
        ]
        state.lines[line.line_reference] = candidate

        open_holds = _open_holds_on_line(state, candidate.line_reference)
        mismatch_hold: Optional[str] = None
        for hold in open_holds:
            if hold.edition_id != candidate.edition_id or hold.variant_code != candidate.variant_code:
                mismatch_hold = hold.hold_reference
                break

        _log_event(
            state, "CORRECT_ORDER_LINE",
            detail=f"Corrected {', '.join(changed)} under {reason_code}",
            line_reference=candidate.line_reference,
            hold_reference=mismatch_hold,
            changed_fields=changed,
            reason_code=reason_code,
        )
        payload = _line_full(state, candidate)
        payload["hold_mismatch"] = mismatch_hold is not None
        payload["hold_reference"] = mismatch_hold or candidate.hold_reference
        return payload

    @tool
    def withdraw_order_line(self, line_reference: str, reason_code: str) -> dict:
        """End a queue line and close any open hold on it as CANCELLED.

        CUSTOMER_CANCELLED or ORDER_WITHDRAWN marks the line WITHDRAWN; DUPLICATE_LINE or
        MIS_KEYED marks it VOID. Any OPEN hold on the line closes CANCELLED at the current
        instant with the same reason code and stays readable, so its copies become allocatable
        for the next waiting line — run issue_holds_from_stock to fill it. A line already
        FILLED, EXPIRED, WITHDRAWN or VOID is refused.

        Args:
            line_reference: The queue line to end, e.g. QL-0007.
            reason_code: CUSTOMER_CANCELLED, ORDER_WITHDRAWN, DUPLICATE_LINE or MIS_KEYED.

        Returns:
            dict: `line_reference`, resulting `status`, the `closed_hold` (or null) and
            `allocatable_after_close` per variant for the edition's current version.
        """
        state = self.config
        line = state.lines.get(line_reference) if isinstance(line_reference, str) else None
        if line is None:
            return _refuse("LINE_NOT_FOUND", "No queue line with that reference.", "line_reference")
        if line.status not in ("WAITING", "HELD"):
            return _refuse(
                "LINE_TERMINAL",
                f"A line in status {line.status} cannot be withdrawn.",
                "line_reference",
            )
        if reason_code not in WITHDRAW_REASONS:
            return _refuse(
                "INVALID_REASON_CODE",
                f"reason_code must be one of {', '.join(WITHDRAW_REASONS)}.",
                "reason_code",
            )

        closed: Optional[Hold] = None
        for hold in _open_holds_on_line(state, line.line_reference):
            hold.status = "CANCELLED"
            hold.closed_at = state.current_time
            hold.close_reason_code = reason_code
            closed = hold

        line.status = "VOID" if reason_code in ("DUPLICATE_LINE", "MIS_KEYED") else "WITHDRAWN"
        _log_event(
            state, "WITHDRAW_ORDER_LINE",
            detail=f"Line closed as {line.status}",
            line_reference=line.line_reference,
            hold_reference=closed.hold_reference if closed else None,
            changed_fields=["status"],
            reason_code=reason_code,
        )
        return {
            "line_reference": line.line_reference,
            "status": line.status,
            "hold_reference": closed.hold_reference if closed else line.hold_reference,
            "closed_hold": None if closed is None else {
                "hold_reference": closed.hold_reference,
                "status": closed.status,
                "close_reason_code": closed.close_reason_code,
                "closed_at": closed.closed_at,
                "stock_position_version_number": closed.stock_position_version_number,
                "variant_code": closed.variant_code,
                "quantity": closed.quantity,
            },
            "allocatable_after_close": _allocatable_listing(state, line.edition_id),
        }

    @tool
    def get_order_line(self, line_reference: str) -> dict:
        """Read one queue line with its position, holds, notice attempts and correction trail.

        Args:
            line_reference: Line to read, e.g. QL-0031.

        Returns:
            dict: the carried commercial facts, `status`, `queue_position` (null unless WAITING),
            `hold_reference`, every hold on the line newest first with its notice and attempts,
            and the append-only `corrections`; a refusal when the reference is unknown.
        """
        state = self.config
        line = state.lines.get(line_reference) if isinstance(line_reference, str) else None
        if line is None:
            return _refuse("LINE_NOT_FOUND", "No queue line with that reference.", "line_reference")
        payload = _line_full(state, line)
        holds = [h for h in state.holds.values() if h.line_reference == line.line_reference]
        holds.sort(key=lambda h: (h.issued_at, h.hold_reference), reverse=True)
        payload["holds"] = [
            {
                "hold_reference": h.hold_reference,
                "status": h.status,
                "variant_code": h.variant_code,
                "quantity": h.quantity,
                "stock_position_version_number": h.stock_position_version_number,
                "pickup_window_start_local": h.pickup_window_start_local,
                "pickup_window_end_local": h.pickup_window_end_local,
                "expires_at": h.expires_at,
                "closed_at": h.closed_at,
                "close_reason_code": h.close_reason_code,
                "notice": _notice_summary(state.notices.get(h.notice_reference)),
            }
            for h in holds
        ]
        return payload

    @tool
    def list_order_lines(
        self,
        edition_id: Optional[str] = None,
        variant_code: Optional[str] = None,
        status: Optional[str] = None,
        customer_name: Optional[str] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """List queue lines oldest-first so the clerk can find the line a reader names.

        Lines are ordered by placed_at then line_reference. Each row carries the identity the
        storefront, the till and StockRoom recognise, plus its status, current hold and queue
        position.

        Args:
            edition_id: Restrict to one edition; omitted returns all editions.
            variant_code: Restrict to one ordered variant NEW, USED or RENTAL.
            status: Restrict to one line status: WAITING, HELD, FILLED, EXPIRED, WITHDRAWN, VOID.
            customer_name: Case-insensitive substring match on the reader's name.
            limit: Page size, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            dict: `total`, `limit`, `offset` and `lines`, each with line_reference, source,
            source_reference, customer_name, edition_id, variant_code, quantity, placed_at,
            status, hold_reference and queue_position.
        """
        state = self.config
        page_limit = 20 if limit is None else limit
        page_offset = 0 if offset is None else offset
        if isinstance(page_limit, bool) or not isinstance(page_limit, int) or page_limit < 1:
            return _refuse("INVALID_ARGUMENT", "limit must be a positive integer", "limit")
        page_limit = min(page_limit, 100)
        if isinstance(page_offset, bool) or not isinstance(page_offset, int) or page_offset < 0:
            return _refuse("INVALID_ARGUMENT", "offset must be a non-negative integer", "offset")
        if variant_code is not None and variant_code not in VARIANTS:
            return _refuse(
                "INVALID_ARGUMENT",
                f"variant_code must be one of {', '.join(VARIANTS)}",
                "variant_code",
            )
        if status is not None and status not in LINE_STATUSES:
            return _refuse(
                "INVALID_ARGUMENT",
                f"status must be one of {', '.join(LINE_STATUSES)}",
                "status",
            )
        rows = list(state.lines.values())
        if edition_id is not None:
            rows = [row for row in rows if row.edition_id == edition_id]
        if variant_code is not None:
            rows = [row for row in rows if row.variant_code == variant_code]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if customer_name is not None:
            needle = str(customer_name).lower()
            rows = [row for row in rows if needle in row.customer_name.lower()]
        rows.sort(key=_queue_key)
        total = len(rows)
        window = rows[page_offset: page_offset + page_limit]
        return {
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "lines": [_line_summary(state, row) for row in window],
        }

    @tool
    def read_counter_board(self, edition_id: str) -> dict:
        """Read the clerk's working board for one edition: queue, open holds and allocation.

        Pure read. Returns the edition's CURRENT stock position version (or null), per-variant
        allocation (version available, committed by OPEN holds citing that same version number,
        allocatable, and the waiting lines of that variant), the WAITING queue oldest-first with
        local placed dates and ages, every OPEN hold with its local pickup window, UTC expiry and
        overdue flag, and the holds closed since local midnight.

        Args:
            edition_id: Edition whose board to read, e.g. EDN-BIOL201-4E.

        Returns:
            dict: `edition_id`, `isbn13`, `current_time`, `current_version`, `allocation`,
            `waiting_queue`, `open_holds` and `closed_holds_today`.
        """
        state = self.config
        if not isinstance(edition_id, str) or not edition_id.strip():
            return _refuse("INVALID_ARGUMENT", "edition_id must be a non-empty string", "edition_id")
        now = _now(state)
        version = _current_version(state, edition_id)
        committed = _committed(state, version.version_number) if version else {}

        waiting = [
            line for line in state.lines.values()
            if line.status == "WAITING" and line.edition_id == edition_id
        ]
        waiting.sort(key=_queue_key)
        queue_rows = []
        for index, line in enumerate(waiting, start=1):
            age = int((now - _parse_instant(line.placed_at)).total_seconds() // 3600)
            queue_rows.append({
                "queue_position": index,
                "line_reference": line.line_reference,
                "customer_name": line.customer_name,
                "source": line.source,
                "variant_code": line.variant_code,
                "quantity": line.quantity,
                "placed_at": line.placed_at,
                "placed_local_date": _local_date(_parse_instant(line.placed_at)),
                "age_hours": age,
            })

        allocation = []
        if version is not None:
            for row in version.lines:
                allocation.append({
                    "variant_code": row.variant_code,
                    "available": row.available,
                    "committed": committed.get(row.variant_code, 0),
                    "allocatable": row.available - committed.get(row.variant_code, 0),
                    "waiting_lines": sum(
                        1 for line in waiting if line.variant_code == row.variant_code
                    ),
                })

        open_rows = []
        closed_rows = []
        today_local = _local(now).date().isoformat()
        holds = [h for h in state.holds.values() if h.edition_id == edition_id]
        holds.sort(key=lambda h: (h.issued_at, h.hold_reference))
        for hold in holds:
            line = state.lines.get(hold.line_reference)
            if hold.status == "OPEN":
                notice = state.notices.get(hold.notice_reference)
                open_rows.append({
                    "hold_reference": hold.hold_reference,
                    "line_reference": hold.line_reference,
                    "customer_name": line.customer_name if line else None,
                    "variant_code": hold.variant_code,
                    "quantity": hold.quantity,
                    "stock_position_version_number": hold.stock_position_version_number,
                    "pickup_window_start_local": hold.pickup_window_start_local,
                    "pickup_window_end_local": hold.pickup_window_end_local,
                    "expires_at": hold.expires_at,
                    "overdue": _parse_instant(hold.expires_at) <= now,
                    "notice_status": notice.status if notice else None,
                })
            elif hold.closed_at is not None and _local_date(_parse_instant(hold.closed_at)) == today_local:
                closed_rows.append({
                    "hold_reference": hold.hold_reference,
                    "line_reference": hold.line_reference,
                    "customer_name": line.customer_name if line else None,
                    "status": hold.status,
                    "close_reason_code": hold.close_reason_code,
                    "closed_at": hold.closed_at,
                })

        return {
            "edition_id": edition_id,
            "isbn13": version.isbn13 if version else None,
            "current_time": {
                "utc": _fmt(now),
                "local": _local(now).isoformat(),
            },
            "current_version": None if version is None else {
                "version_number": version.version_number,
                "issued_at": version.issued_at,
            },
            "allocation": allocation,
            "waiting_queue": queue_rows,
            "open_holds": open_rows,
            "closed_holds_today": closed_rows,
        }

    # ------------------------------------------------------------------ allocation
    @tool
    def issue_holds_from_stock(
        self,
        edition_id: str,
        variant_code: Optional[str] = None,
        max_lines: Optional[int] = None,
        alternate_adoption_reference: Optional[str] = None,
    ) -> dict:
        """Run allocation: reserve posted copies oldest-first and queue each reader's notice.

        Only copies on the edition's CURRENT mirrored stock position version are reservable; no
        receipt or expected delivery date is evidence. Pass 1 gives WAITING lines their ordered
        variant oldest-first (placed_at, then line_reference), and a line is held only when its
        whole quantity fits. Pass 2 then offers any copies still allocatable to older lines that
        record variant_substitute_allowed, recording the variant actually held. There is no
        per-line targeting. A line ordered on another edition is filled only when it records
        alternate_edition_allowed and alternate_adoption_reference (CourseShelf's recorded
        adoption revision) is supplied; the counter never decides sellability. Each hold cites
        the version, runs through the same weekday seven days later, expires 17:00
        America/New_York on that end date, and creates one HOLD_READY notice — SUPPRESSED with
        NO_DESTINATION when the line has no destination.

        Args:
            edition_id: Edition whose posted copies to allocate, e.g. EDN-BIOL201-4E.
            variant_code: Optional restriction to NEW, USED or RENTAL.
            max_lines: Optional cap on how many lines this run fills.
            alternate_adoption_reference: CourseShelf adoption-revision reference, required only
                to hold copies of an edition other than the one a line ordered.

        Returns:
            dict: `stock_position_version_number`, `lines_held`, `copies_held`,
            `lines_still_waiting`, `allocation_after_run`, the `holds` issued and the
            `skipped_lines` with reasons.
        """
        state = self.config
        if not isinstance(edition_id, str) or not edition_id.strip():
            return _refuse("INVALID_ARGUMENT", "edition_id must be a non-empty string", "edition_id")
        if variant_code is not None and variant_code not in VARIANTS:
            return _refuse(
                "INVALID_ARGUMENT",
                f"variant_code must be one of {', '.join(VARIANTS)}",
                "variant_code",
            )
        cap: Optional[int] = None
        if max_lines is not None:
            if isinstance(max_lines, bool) or not isinstance(max_lines, int) or max_lines < 1:
                return _refuse("INVALID_ARGUMENT", "max_lines must be a positive integer", "max_lines")
            cap = max_lines
        alt_ref: Optional[str] = None
        if alternate_adoption_reference is not None:
            if not isinstance(alternate_adoption_reference, str) or not alternate_adoption_reference.strip():
                return _refuse(
                    "INVALID_ARGUMENT",
                    "alternate_adoption_reference must be a non-empty string",
                    "alternate_adoption_reference",
                )
            alt_ref = alternate_adoption_reference

        version = _current_version(state, edition_id)
        if version is None:
            return _refuse(
                "NO_CURRENT_VERSION",
                f"No stock position version has been mirrored for edition {edition_id}.",
                "edition_id",
            )

        waiting = [
            line for line in state.lines.values()
            if line.status == "WAITING"
            and (
                line.edition_id == edition_id
                or (alt_ref is not None and line.alternate_edition_allowed)
            )
        ]
        if not waiting:
            return _refuse(
                "NO_WAITING_LINES",
                f"No WAITING queue line exists for edition {edition_id}.",
                "edition_id",
            )

        committed = _committed(state, version.version_number)
        remaining: Dict[str, int] = {}
        for row in version.lines:
            remaining[row.variant_code] = row.available - committed.get(row.variant_code, 0)
        if cap is not None and not remaining:
            return _refuse("NO_ALLOCATABLE_COPIES", "The current version has no variant lines.", "edition_id")
        if all(value <= 0 for value in remaining.values()):
            return _refuse(
                "NO_ALLOCATABLE_COPIES",
                "The current stock position version has no allocatable copies for this edition.",
                "edition_id",
            )

        if variant_code is not None:
            order = [variant_code] if variant_code in remaining else []
        else:
            order = [row.variant_code for row in version.lines]

        planned: List[tuple] = []
        held_ids: List[str] = []
        skipped: List[dict] = []

        def cap_reached() -> bool:
            return cap is not None and len(planned) >= cap

        # Pass 1: ordered variant, oldest first.
        for variant in order:
            candidates = sorted(
                [line for line in waiting
                 if line.variant_code == variant and line.line_reference not in held_ids],
                key=_queue_key,
            )
            for line in candidates:
                if cap_reached():
                    break
                if remaining.get(variant, 0) >= line.quantity:
                    planned.append((line, variant))
                    held_ids.append(line.line_reference)
                    remaining[variant] = remaining.get(variant, 0) - line.quantity
                else:
                    skipped.append({
                        "line_reference": line.line_reference,
                        "reason": "INSUFFICIENT_ALLOCATABLE",
                    })

        # Pass 2: substitute a different sellable variant only where the order allows it.
        for variant in order:
            if cap_reached():
                break
            if remaining.get(variant, 0) <= 0:
                continue
            candidates = sorted(
                [line for line in waiting
                 if line.line_reference not in held_ids
                 and line.variant_substitute_allowed
                 and line.variant_code != variant],
                key=_queue_key,
            )
            for line in candidates:
                if cap_reached():
                    break
                if remaining.get(variant, 0) >= line.quantity:
                    planned.append((line, variant))
                    held_ids.append(line.line_reference)
                    remaining[variant] = remaining.get(variant, 0) - line.quantity

        skipped = [row for row in skipped if row["line_reference"] not in set(held_ids)]
        skipped_references = {row["line_reference"] for row in skipped}
        for line in sorted(waiting, key=_queue_key):
            if line.line_reference in held_ids or line.line_reference in skipped_references:
                continue
            if cap_reached():
                reason = "MAX_LINES_REACHED"
            elif line.edition_id != edition_id and alt_ref is None:
                reason = "ALTERNATE_EDITION_NOT_PERMITTED"
            elif line.variant_code not in remaining:
                reason = "VARIANT_NOT_POSTED"
            elif remaining.get(line.variant_code, 0) <= 0:
                reason = "VARIANT_EXHAUSTED"
            else:
                reason = "INSUFFICIENT_ALLOCATABLE"
            skipped.append({"line_reference": line.line_reference, "reason": reason})

        if not planned:
            return {
                "edition_id": edition_id,
                "stock_position_version_number": version.version_number,
                "lines_held": 0,
                "copies_held": 0,
                "lines_still_waiting": sum(
                    1 for line in state.lines.values()
                    if line.status == "WAITING" and line.edition_id == edition_id
                ),
                "allocation_after_run": _allocatable_listing(state, edition_id),
                "holds": [],
                "skipped_lines": skipped,
            }

        now = _now(state)
        start_local = _local(now).date()
        end_local = start_local + timedelta(days=PICKUP_WINDOW_DAYS)
        expires_at = _expiry_for(end_local)

        issued: List[dict] = []
        for line, variant in planned:
            hold_reference = _next_id(state, "holds", "hold_seq", "HOLD-")
            notice_reference = _next_id(state, "notices", "notice_seq", "NOTE-")
            alternate = alt_ref if line.edition_id != edition_id else None
            hold = Hold(
                hold_reference=hold_reference,
                line_reference=line.line_reference,
                edition_id=edition_id,
                isbn13=version.isbn13,
                variant_code=variant,
                quantity=line.quantity,
                stock_position_version_number=version.version_number,
                alternate_adoption_reference=alternate,
                issued_at=state.current_time,
                pickup_window_start_local=start_local.isoformat(),
                pickup_window_end_local=end_local.isoformat(),
                expires_at=expires_at,
                status="OPEN",
                notice_reference=notice_reference,
            )
            if line.destination is None:
                notice = HoldNotice(
                    notice_reference=notice_reference,
                    hold_reference=hold_reference,
                    line_reference=line.line_reference,
                    channel=None,
                    destination=None,
                    status="SUPPRESSED",
                    attempts=[
                        NoticeAttempt(
                            attempt_number=1,
                            channel=None,
                            destination=None,
                            outcome="SUPPRESSED",
                            failure_code="NO_DESTINATION",
                            recorded_at=state.current_time,
                        )
                    ],
                )
            else:
                notice = HoldNotice(
                    notice_reference=notice_reference,
                    hold_reference=hold_reference,
                    line_reference=line.line_reference,
                    channel=line.contact_channel,
                    destination=line.destination,
                    status="QUEUED",
                    attempts=[
                        NoticeAttempt(
                            attempt_number=1,
                            channel=line.contact_channel,
                            destination=line.destination,
                            outcome="QUEUED",
                            recorded_at=state.current_time,
                        )
                    ],
                )
            state.holds[hold_reference] = hold
            state.notices[notice_reference] = notice
            line.status = "HELD"
            line.hold_reference = hold_reference
            issued.append({
                "hold_reference": hold_reference,
                "line_reference": line.line_reference,
                "customer_name": line.customer_name,
                "variant_code": variant,
                "edition_id": edition_id,
                "quantity": line.quantity,
                "stock_position_version_number": version.version_number,
                "status": "OPEN",
                "pickup_window_start_local": hold.pickup_window_start_local,
                "pickup_window_end_local": hold.pickup_window_end_local,
                "expires_at": hold.expires_at,
                "notice_reference": notice_reference,
                "notice_status": notice.status,
            })
            _log_event(
                state, "ISSUE_HOLD",
                detail=f"Held {line.quantity} {variant} copy(ies) on version {version.version_number}",
                line_reference=line.line_reference,
                hold_reference=hold_reference,
                changed_fields=["lines", "holds", "notices"],
            )

        return {
            "edition_id": edition_id,
            "stock_position_version_number": version.version_number,
            "lines_held": len(issued),
            "copies_held": sum(row["quantity"] for row in issued),
            "lines_still_waiting": sum(
                1 for line in state.lines.values()
                if line.status == "WAITING" and line.edition_id == edition_id
            ),
            "allocation_after_run": _allocatable_listing(state, edition_id),
            "holds": issued,
            "skipped_lines": skipped,
        }

    def _variant_allocatable_for(
        self, version_number: int, edition_id: str, variant: str, exclude_hold: Optional[str]
    ) -> int:
        state = self.config
        version = state.versions.get(str(version_number))
        if version is None or version.edition_id != edition_id:
            return -1
        row = _version_line(version, variant)
        if row is None:
            return -1
        used = 0
        for hold in state.holds.values():
            if hold.status != "OPEN" or hold.stock_position_version_number != version_number:
                continue
            if exclude_hold is not None and hold.hold_reference == exclude_hold:
                continue
            if hold.variant_code != variant:
                continue
            used += hold.quantity
        return row.available - used

    @tool
    def correct_hold(
        self,
        hold_reference: str,
        reason_code: str,
        line_reference: Optional[str] = None,
        variant_code: Optional[str] = None,
        quantity: Optional[int] = None,
        stock_position_version_number: Optional[int] = None,
        pickup_window_end_local: Optional[str] = None,
    ) -> dict:
        """Repair an OPEN hold under a reason code, keeping the prior values readable.

        A closed hold is refused and never reopened; issue a fresh hold instead. A replacement
        line must exist, must not be terminal, must carry no other open hold, and must order the
        hold's edition unless it records alternate_edition_allowed; the previous line returns to
        WAITING at its original placed_at and the new line becomes HELD. A replacement variant
        must equal the line's ordered variant unless the line records variant_substitute_allowed
        and must still be allocatable on the cited version. A replacement quantity must fit the
        version's remaining allocatable balance. A replacement version must be the held
        edition's CURRENT version. A replacement window end is an America/New_York calendar date
        on or after the window start and no earlier than today; expires_at is re-derived at
        17:00 local, and the original window stays in the correction trail.

        Args:
            hold_reference: The open hold to repair, e.g. HOLD-0011.
            reason_code: WRONG_LINE, WRONG_VARIANT, WRONG_QUANTITY, WRONG_VERSION or READER_REQUEST.
            line_reference: Replacement queue line.
            variant_code: Replacement held variant NEW, USED or RENTAL.
            quantity: Replacement whole-copy quantity, at least 1.
            stock_position_version_number: Replacement cited version, the edition's CURRENT one.
            pickup_window_end_local: Replacement window end as YYYY-MM-DD in America/New_York.

        Returns:
            dict: the corrected hold with `line_status`, `previous_line`, its notice_reference
            and the append-only `corrections`, or a refusal naming the offending field.
        """
        state = self.config
        hold = state.holds.get(hold_reference) if isinstance(hold_reference, str) else None
        if hold is None:
            return _refuse("HOLD_NOT_FOUND", "No hold with that reference.", "hold_reference")
        if hold.status != "OPEN":
            return _refuse(
                "HOLD_NOT_OPEN",
                f"A hold in status {hold.status} cannot be corrected; issue a new hold instead.",
                "hold_reference",
            )
        if reason_code not in HOLD_CORRECTION_REASONS:
            return _refuse(
                "INVALID_REASON_CODE",
                f"reason_code must be one of {', '.join(HOLD_CORRECTION_REASONS)}.",
                "reason_code",
            )

        line = state.lines.get(hold.line_reference)
        new_line = line
        if line_reference is not None:
            if not isinstance(line_reference, str) or line_reference not in state.lines:
                return _refuse("LINE_NOT_FOUND", "No queue line with that reference.", "line_reference")
            new_line = state.lines[line_reference]
            if new_line.status in ("FILLED", "EXPIRED", "WITHDRAWN", "VOID"):
                return _refuse(
                    "LINE_TERMINAL",
                    f"A line in status {new_line.status} cannot receive a hold.",
                    "line_reference",
                )
            if new_line.line_reference != hold.line_reference:
                for other in _open_holds_on_line(state, new_line.line_reference):
                    if other.hold_reference != hold.hold_reference:
                        return _refuse(
                            "LINE_ALREADY_HELD",
                            f"Line {new_line.line_reference} already carries open hold "
                            f"{other.hold_reference}.",
                            "line_reference",
                        )
                if new_line.edition_id != hold.edition_id and not new_line.alternate_edition_allowed:
                    return _refuse(
                        "ALTERNATE_EDITION_NOT_PERMITTED",
                        f"Line {new_line.line_reference} orders edition {new_line.edition_id} and "
                        "does not allow an alternate edition.",
                        "line_reference",
                    )

        new_variant = hold.variant_code if variant_code is None else variant_code
        if new_variant not in VARIANTS:
            return _refuse(
                "INVALID_ARGUMENT",
                f"variant_code must be one of {', '.join(VARIANTS)}",
                "variant_code",
            )
        if new_variant != new_line.variant_code and not new_line.variant_substitute_allowed:
            return _refuse(
                "VARIANT_SUBSTITUTE_NOT_PERMITTED",
                f"Line {new_line.line_reference} ordered {new_line.variant_code} and does not "
                "allow another sellable variant.",
                "variant_code",
            )

        new_version = hold.stock_position_version_number
        if stock_position_version_number is not None:
            if isinstance(stock_position_version_number, bool) or not isinstance(
                stock_position_version_number, int
            ):
                return _refuse(
                    "INVALID_ARGUMENT",
                    "stock_position_version_number must be an integer",
                    "stock_position_version_number",
                )
            new_version = stock_position_version_number
        current = _current_version(state, hold.edition_id)
        if current is None or current.version_number != new_version:
            return _refuse(
                "VERSION_NOT_CURRENT",
                f"Version {new_version} is not the CURRENT recorded version for "
                f"{hold.edition_id}.",
                "stock_position_version_number",
            )

        new_quantity = hold.quantity if quantity is None else quantity
        if isinstance(new_quantity, bool) or not isinstance(new_quantity, int) or new_quantity < 1:
            return _refuse(
                "INVALID_ARGUMENT", "quantity must be an integer of at least 1", "quantity"
            )

        new_end = hold.pickup_window_end_local
        if pickup_window_end_local is not None:
            try:
                parsed_end = _parse_local_date(pickup_window_end_local)
            except ValueError as exc:
                return _refuse("INVALID_ARGUMENT", str(exc), "pickup_window_end_local")
            if parsed_end < _parse_local_date(hold.pickup_window_start_local):
                return _refuse(
                    "INVALID_PICKUP_WINDOW",
                    "The window end must be on or after the window start "
                    f"{hold.pickup_window_start_local}.",
                    "pickup_window_end_local",
                )
            if parsed_end < _local(_now(state)).date():
                return _refuse(
                    "INVALID_PICKUP_WINDOW",
                    "The window end may not be earlier than the current local date.",
                    "pickup_window_end_local",
                )
            new_end = parsed_end.isoformat()

        allocatable = self._variant_allocatable_for(
            new_version, hold.edition_id, new_variant, hold.hold_reference
        )
        if allocatable < 0:
            return _refuse(
                "VARIANT_NOT_POSTED",
                f"Version {new_version} carries no {new_variant} line for {hold.edition_id}.",
                "variant_code",
            )
        if new_quantity > allocatable:
            return _refuse(
                "INSUFFICIENT_ALLOCATABLE",
                f"Version {new_version} has only {allocatable} allocatable {new_variant} "
                f"copy(ies) beyond this hold.",
                "quantity",
            )

        updates: Dict[str, object] = {}
        if new_line.line_reference != hold.line_reference:
            updates["line_reference"] = new_line.line_reference
        if new_variant != hold.variant_code:
            updates["variant_code"] = new_variant
        if new_quantity != hold.quantity:
            updates["quantity"] = new_quantity
        if new_version != hold.stock_position_version_number:
            updates["stock_position_version_number"] = new_version
        if new_end != hold.pickup_window_end_local:
            updates["pickup_window_end_local"] = new_end
        if not updates:
            return _refuse(
                "NO_CHANGES", "Supply at least one field to correct.", "hold_reference"
            )

        prior: Dict[str, str] = {}
        for field in updates:
            value = getattr(hold, field)
            prior[field] = "" if value is None else str(value)
        changed = sorted(updates)

        previous_line: Optional[dict] = None
        if "line_reference" in updates and line is not None:
            line.status = "WAITING"
            line.hold_reference = None
            previous_line = {"line_reference": line.line_reference, "status": line.status}

        hold.line_reference = new_line.line_reference
        hold.variant_code = new_variant
        hold.quantity = new_quantity
        hold.stock_position_version_number = new_version
        hold.pickup_window_end_local = new_end
        hold.expires_at = _expiry_for(_parse_local_date(new_end))
        if "line_reference" in updates and new_line.edition_id != hold.edition_id:
            hold.isbn13 = new_line.isbn13
        hold.corrections = list(hold.corrections) + [
            HoldCorrection(
                reason_code=reason_code,
                changed_fields=changed,
                prior_values=prior,
                corrected_at=state.current_time,
            )
        ]
        new_line.status = "HELD"
        new_line.hold_reference = hold.hold_reference
        notice = state.notices.get(hold.notice_reference)
        if notice is not None:
            notice.line_reference = new_line.line_reference

        _log_event(
            state, "CORRECT_HOLD",
            detail=f"Corrected {', '.join(changed)} under {reason_code}",
            line_reference=new_line.line_reference,
            hold_reference=hold.hold_reference,
            changed_fields=changed,
            reason_code=reason_code,
        )
        return {
            "hold_reference": hold.hold_reference,
            "line_reference": hold.line_reference,
            "customer_name": new_line.customer_name,
            "edition_id": hold.edition_id,
            "isbn13": hold.isbn13,
            "variant_code": hold.variant_code,
            "quantity": hold.quantity,
            "stock_position_version_number": hold.stock_position_version_number,
            "status": hold.status,
            "pickup_window_start_local": hold.pickup_window_start_local,
            "pickup_window_end_local": hold.pickup_window_end_local,
            "expires_at": hold.expires_at,
            "line_status": new_line.status,
            "previous_line": previous_line,
            "notice_reference": hold.notice_reference,
            "corrections": [c.model_dump() for c in hold.corrections],
        }

    @tool
    def close_hold(self, hold_reference: str, close_reason_code: str) -> dict:
        """Record the outcome of one OPEN hold and apply the matching line status.

        PICKED_UP closes the hold FILLED and the line FILLED, and is refused unless the current
        clock is inside 09:00 (inclusive) to 17:00 (exclusive) America/New_York on a weekday
        within the pickup window and strictly before expires_at; once expires_at has arrived only
        expire_due_holds may close the hold.
        READER_DECLINED or STOCK_POSTING_WITHDRAWN closes it RELEASED and returns the line to
        WAITING at its original placed_at. CUSTOMER_CANCELLED or ORDER_WITHDRAWN closes it
        CANCELLED and sets the line WITHDRAWN. WRONG_LINE or WRONG_VARIANT closes it CANCELLED
        and returns the line to WAITING. The notice is untouched and the closed hold stays
        readable; its copies become allocatable again for the cited version. WINDOW_ELAPSED is
        refused here — only expire_due_holds closes an elapsed window.

        Args:
            hold_reference: The open hold being closed, e.g. HOLD-0009.
            close_reason_code: PICKED_UP, READER_DECLINED, STOCK_POSTING_WITHDRAWN,
                CUSTOMER_CANCELLED, ORDER_WITHDRAWN, WRONG_LINE or WRONG_VARIANT.

        Returns:
            dict: the hold's resulting `status`, `close_reason_code`, `closed_at`, its
            `line_status` and `allocatable_after_close` per variant, or a refusal.
        """
        state = self.config
        hold = state.holds.get(hold_reference) if isinstance(hold_reference, str) else None
        if hold is None:
            return _refuse("HOLD_NOT_FOUND", "No hold with that reference.", "hold_reference")
        if hold.status != "OPEN":
            return _refuse(
                "HOLD_NOT_OPEN",
                f"The hold is already closed as {hold.status}.",
                "hold_reference",
            )
        if close_reason_code == "WINDOW_ELAPSED":
            return _refuse(
                "EXPIRY_VIA_SWEEP",
                "WINDOW_ELAPSED is recorded only by expire_due_holds after expires_at.",
                "close_reason_code",
            )
        mapping = {
            "PICKED_UP": ("FILLED", "FILLED"),
            "READER_DECLINED": ("RELEASED", "WAITING"),
            "STOCK_POSTING_WITHDRAWN": ("RELEASED", "WAITING"),
            "CUSTOMER_CANCELLED": ("CANCELLED", "WITHDRAWN"),
            "ORDER_WITHDRAWN": ("CANCELLED", "WITHDRAWN"),
            "WRONG_LINE": ("CANCELLED", "WAITING"),
            "WRONG_VARIANT": ("CANCELLED", "WAITING"),
        }
        if close_reason_code not in mapping:
            return _refuse(
                "INVALID_REASON_CODE",
                f"close_reason_code must be one of {', '.join(sorted(mapping))}.",
                "close_reason_code",
            )
        hold_status, line_status = mapping[close_reason_code]
        if close_reason_code == "PICKED_UP":
            if _now(state) >= _parse_instant(hold.expires_at):
                return _refuse(
                    "PICKUP_WINDOW_ELAPSED",
                    "The pickup window closed at "
                    f"{hold.expires_at} (end {hold.pickup_window_end_local} local); "
                    "only expire_due_holds may close this hold now.",
                    "close_reason_code",
                )
            if not _inside_counter_hours(state, hold):
                return _refuse(
                    "OUTSIDE_COUNTER_HOURS",
                    "A collection is recorded only inside 09:00-17:00 local on a weekday within "
                    f"the pickup window {hold.pickup_window_start_local} to "
                    f"{hold.pickup_window_end_local}.",
                    "close_reason_code",
                )

        line = state.lines.get(hold.line_reference)
        hold.status = hold_status
        hold.closed_at = state.current_time
        hold.close_reason_code = close_reason_code
        if line is not None:
            line.status = line_status
            if line_status != "HELD":
                line.hold_reference = hold.hold_reference

        _log_event(
            state, "CLOSE_HOLD",
            detail=f"Hold closed {hold_status} as {close_reason_code}",
            line_reference=hold.line_reference,
            hold_reference=hold.hold_reference,
            changed_fields=["holds", "lines"],
            reason_code=close_reason_code,
        )
        return {
            "hold_reference": hold.hold_reference,
            "line_reference": hold.line_reference,
            "status": hold.status,
            "close_reason_code": hold.close_reason_code,
            "closed_at": hold.closed_at,
            "variant_code": hold.variant_code,
            "quantity": hold.quantity,
            "stock_position_version_number": hold.stock_position_version_number,
            "line_status": line.status if line else None,
            "allocatable_after_close": _allocatable_listing(state, hold.edition_id),
        }

    @tool
    def expire_due_holds(self, edition_id: Optional[str] = None) -> dict:
        """Sweep OPEN holds whose pickup window has elapsed and close each one EXPIRED.

        A hold is due when its expires_at is at or before the current instant; a hold whose
        window still stands is never touched and there is no tolerance. Each due hold closes
        EXPIRED with WINDOW_ELAPSED and its line becomes terminally EXPIRED, so the reader must
        place a new order; the copies become allocatable again. When nothing is due the call
        succeeds with expired_count 0 and changes nothing. Run issue_holds_from_stock afterwards
        to refill freed copies onto the next waiting lines.

        Args:
            edition_id: Optional restriction to one edition; omitted sweeps every edition.

        Returns:
            dict: `expired_count`, the `expired_holds` closed and `allocatable_after_sweep`.
        """
        state = self.config
        if edition_id is not None and (not isinstance(edition_id, str) or not edition_id.strip()):
            return _refuse("INVALID_ARGUMENT", "edition_id must be a non-empty string", "edition_id")
        now = _now(state)
        due = [
            hold for hold in state.holds.values()
            if hold.status == "OPEN"
            and _parse_instant(hold.expires_at) <= now
            and (edition_id is None or hold.edition_id == edition_id)
        ]
        due.sort(key=lambda h: (h.expires_at, h.hold_reference))
        closed_rows = []
        editions: List[str] = []
        for hold in due:
            hold.status = "EXPIRED"
            hold.closed_at = state.current_time
            hold.close_reason_code = "WINDOW_ELAPSED"
            line = state.lines.get(hold.line_reference)
            if line is not None:
                line.status = "EXPIRED"
                line.hold_reference = hold.hold_reference
            if hold.edition_id not in editions:
                editions.append(hold.edition_id)
            closed_rows.append({
                "hold_reference": hold.hold_reference,
                "line_reference": hold.line_reference,
                "status": hold.status,
                "close_reason_code": hold.close_reason_code,
                "closed_at": hold.closed_at,
                "pickup_window_end_local": hold.pickup_window_end_local,
                "expires_at": hold.expires_at,
                "line_status": line.status if line else None,
            })
            _log_event(
                state, "EXPIRE_HOLD",
                detail="Pickup window elapsed",
                line_reference=hold.line_reference,
                hold_reference=hold.hold_reference,
                changed_fields=["holds", "lines"],
                reason_code="WINDOW_ELAPSED",
            )
        allocatable: List[dict] = []
        for edition in editions:
            for row in _allocatable_listing(state, edition):
                allocatable.append(row)
        return {
            "expired_count": len(closed_rows),
            "expired_holds": closed_rows,
            "allocatable_after_sweep": allocatable,
        }

    # ------------------------------------------------------------------ hold reads
    @tool
    def get_hold(self, hold_reference: str) -> dict:
        """Read one hold with its evidence, pickup window, notice attempts and trails.

        Args:
            hold_reference: Hold to read, e.g. HOLD-0009.

        Returns:
            dict: the hold's line, edition, variant, quantity, cited version, local pickup
            window, UTC `expires_at`, `status`, `overdue` flag, close trail, its single notice
            with every attempt, and the ordered line's current status; a refusal if unknown.
        """
        state = self.config
        hold = state.holds.get(hold_reference) if isinstance(hold_reference, str) else None
        if hold is None:
            return _refuse("HOLD_NOT_FOUND", "No hold with that reference.", "hold_reference")
        return _hold_detail(state, hold)

    @tool
    def list_holds(
        self,
        edition_id: Optional[str] = None,
        variant_code: Optional[str] = None,
        status: Optional[str] = None,
        line_reference: Optional[str] = None,
        pickup_window_end_local: Optional[str] = None,
        limit: Optional[int] = 20,
        offset: Optional[int] = 0,
    ) -> dict:
        """List holds newest first so the clerk can work the shelf and review the day's closes.

        Args:
            edition_id: Restrict to one edition; omitted returns all editions.
            variant_code: Restrict to one held variant NEW, USED or RENTAL.
            status: Restrict to one hold status: OPEN, FILLED, EXPIRED, RELEASED or CANCELLED.
            line_reference: Restrict to holds on one queue line.
            pickup_window_end_local: Restrict to a window ending on this America/New_York
                calendar date (YYYY-MM-DD).
            limit: Page size, default 20, maximum 100.
            offset: Rows to skip, default 0.

        Returns:
            dict: `total`, `limit`, `offset` and `holds`, each with hold_reference,
            line_reference, customer_name, edition_id, variant_code, quantity, cited version,
            pickup window local dates, expires_at, status and close_reason_code.
        """
        state = self.config
        page_limit = 20 if limit is None else limit
        page_offset = 0 if offset is None else offset
        if isinstance(page_limit, bool) or not isinstance(page_limit, int) or page_limit < 1:
            return _refuse("INVALID_ARGUMENT", "limit must be a positive integer", "limit")
        page_limit = min(page_limit, 100)
        if isinstance(page_offset, bool) or not isinstance(page_offset, int) or page_offset < 0:
            return _refuse("INVALID_ARGUMENT", "offset must be a non-negative integer", "offset")
        if variant_code is not None and variant_code not in VARIANTS:
            return _refuse(
                "INVALID_ARGUMENT",
                f"variant_code must be one of {', '.join(VARIANTS)}",
                "variant_code",
            )
        if status is not None and status not in HOLD_STATUSES:
            return _refuse(
                "INVALID_ARGUMENT",
                f"status must be one of {', '.join(HOLD_STATUSES)}",
                "status",
            )
        if pickup_window_end_local is not None:
            try:
                _parse_local_date(pickup_window_end_local)
            except ValueError as exc:
                return _refuse("INVALID_ARGUMENT", str(exc), "pickup_window_end_local")
        rows = list(state.holds.values())
        if edition_id is not None:
            rows = [row for row in rows if row.edition_id == edition_id]
        if variant_code is not None:
            rows = [row for row in rows if row.variant_code == variant_code]
        if status is not None:
            rows = [row for row in rows if row.status == status]
        if line_reference is not None:
            rows = [row for row in rows if row.line_reference == line_reference]
        if pickup_window_end_local is not None:
            rows = [row for row in rows if row.pickup_window_end_local == pickup_window_end_local]
        rows.sort(key=lambda h: (h.issued_at, h.hold_reference), reverse=True)
        total = len(rows)
        window = rows[page_offset: page_offset + page_limit]
        return {
            "total": total,
            "limit": page_limit,
            "offset": page_offset,
            "holds": [
                _hold_brief(row, state.lines.get(row.line_reference)) for row in window
            ],
        }

    # ------------------------------------------------------------------ notification
    def _append_attempt(
        self,
        notice: HoldNotice,
        channel: Optional[str],
        destination: Optional[str],
        outcome: str,
        failure_code: Optional[str],
    ) -> None:
        state = self.config
        number = len(notice.attempts) + 1
        notice.attempts = list(notice.attempts) + [
            NoticeAttempt(
                attempt_number=number,
                channel=channel,
                destination=destination,
                outcome=outcome,
                failure_code=failure_code,
                recorded_at=state.current_time,
            )
        ]
        notice.status = outcome
        notice.channel = channel
        notice.destination = destination

    @tool
    def notify_reader(
        self,
        hold_reference: str,
        contact_channel: Optional[str] = None,
        destination: Optional[str] = None,
    ) -> dict:
        """Issue or resend the HOLD_READY notice for an open hold.

        The notice names the variant actually held, the edition when it differs from the ordered
        edition, and the pickup window end as a local date. Exactly one notice exists per hold:
        when it has none it is created, otherwise the same notice gains another attempt, using
        the line's current contact channel and destination unless this call overrides them for
        the attempt. With no destination the attempt is recorded SUPPRESSED with NO_DESTINATION
        and the hold is unchanged. A closed hold, a terminal line or an unknown channel is
        refused.

        Args:
            hold_reference: The open hold whose reader should be notified, e.g. HOLD-0009.
            contact_channel: Optional EMAIL or SMS overriding the line's channel for this attempt.
            destination: Optional email address or phone number overriding the line's for this
                attempt.

        Returns:
            dict: `notice_reference`, `hold_reference`, `status`, `channel`, `destination`,
            `message_summary` and every `attempts` entry newest last, or a refusal.
        """
        state = self.config
        hold = state.holds.get(hold_reference) if isinstance(hold_reference, str) else None
        if hold is None:
            return _refuse("HOLD_NOT_FOUND", "No hold with that reference.", "hold_reference")
        if hold.status != "OPEN":
            return _refuse(
                "HOLD_NOT_OPEN",
                "The hold is closed, so no notice can be issued.",
                "hold_reference",
            )
        line = state.lines.get(hold.line_reference)
        if line is None:
            return _refuse("LINE_NOT_FOUND", "The hold's queue line no longer exists.", "hold_reference")
        if line.status in ("FILLED", "EXPIRED", "WITHDRAWN", "VOID"):
            return _refuse(
                "LINE_TERMINAL",
                f"A line in status {line.status} cannot be notified.",
                "hold_reference",
            )
        if contact_channel is not None and contact_channel not in ("EMAIL", "SMS"):
            return _refuse(
                "INVALID_ARGUMENT", "contact_channel must be EMAIL or SMS", "contact_channel"
            )
        if destination is not None and not isinstance(destination, str):
            return _refuse("INVALID_ARGUMENT", "destination must be a string", "destination")

        channel = contact_channel if contact_channel is not None else line.contact_channel
        target = destination if destination is not None else line.destination

        notice = state.notices.get(hold.notice_reference)
        if notice is None:
            reference = _next_id(state, "notices", "notice_seq", "NOTE-")
            notice = HoldNotice(
                notice_reference=reference,
                hold_reference=hold.hold_reference,
                line_reference=line.line_reference,
            )
            state.notices[reference] = notice
            hold.notice_reference = reference
        else:
            notice.line_reference = line.line_reference

        if target is None:
            self._append_attempt(notice, None, None, "SUPPRESSED", "NO_DESTINATION")
        else:
            self._append_attempt(notice, channel, target, "QUEUED", None)

        _log_event(
            state, "NOTIFY_READER",
            detail=f"Notice {notice.notice_reference} attempt {len(notice.attempts)} as {notice.status}",
            line_reference=line.line_reference,
            hold_reference=hold.hold_reference,
            changed_fields=["notices"],
        )
        return {
            "notice_reference": notice.notice_reference,
            "hold_reference": hold.hold_reference,
            "notice_kind": notice.notice_kind,
            "status": notice.status,
            "channel": notice.channel,
            "destination": notice.destination,
            "message_summary": _notice_message(hold, line),
            "attempts": [
                {
                    "attempt_number": a.attempt_number,
                    "channel": a.channel,
                    "destination": a.destination,
                    "outcome": a.outcome,
                    "provider_message_reference": a.provider_message_reference,
                    "failure_code": a.failure_code,
                    "recorded_at": a.recorded_at,
                }
                for a in notice.attempts
            ],
        }

    @tool
    def record_notice_receipt(
        self,
        notice_reference: str,
        outcome: str,
        attempt_number: Optional[int] = None,
        failure_code: Optional[str] = None,
        provider_message_reference: Optional[str] = None,
    ) -> dict:
        """Record what the messaging provider reported for one notice attempt.

        outcome is SENT, DELIVERED, FAILED or SUPPRESSED. failure_code is required for FAILED
        and SUPPRESSED and must be omitted for SENT and DELIVERED. attempt_number names an
        existing attempt, or is omitted to target the latest one. The notice status becomes the
        recorded outcome and the hold status never changes, because a failure does not close a
        hold. Re-recording an attempt that already carries an outcome is a correction: the prior
        values are kept on that attempt and the newest value stands.

        Args:
            notice_reference: The notice to record against, e.g. NOTE-0009.
            outcome: Provider result SENT, DELIVERED, FAILED or SUPPRESSED.
            attempt_number: Which attempt to record; omit for the latest attempt.
            failure_code: NO_DESTINATION, INVALID_DESTINATION, PROVIDER_REJECTED or
                MAILBOX_FULL; required for FAILED and SUPPRESSED.
            provider_message_reference: The provider's message identifier, if one was returned.

        Returns:
            dict: `notice_reference`, `hold_reference`, resulting `status`, `channel`,
            `destination` and every `attempts` entry with its corrections, or a refusal.
        """
        state = self.config
        notice = state.notices.get(notice_reference) if isinstance(notice_reference, str) else None
        if notice is None:
            return _refuse("NOTICE_NOT_FOUND", "No notice with that reference.", "notice_reference")
        if outcome not in ("SENT", "DELIVERED", "FAILED", "SUPPRESSED"):
            return _refuse(
                "INVALID_OUTCOME",
                "outcome must be SENT, DELIVERED, FAILED or SUPPRESSED.",
                "outcome",
            )
        if not notice.attempts:
            return _refuse(
                "ATTEMPT_NOT_FOUND",
                "This notice has no attempt to record against.",
                "attempt_number",
            )
        if attempt_number is None:
            target = notice.attempts[-1]
        else:
            if isinstance(attempt_number, bool) or not isinstance(attempt_number, int):
                return _refuse(
                    "INVALID_ARGUMENT", "attempt_number must be an integer", "attempt_number"
                )
            target = None
            for attempt in notice.attempts:
                if attempt.attempt_number == attempt_number:
                    target = attempt
                    break
            if target is None:
                return _refuse(
                    "ATTEMPT_NOT_FOUND",
                    f"Notice {notice.notice_reference} has no attempt {attempt_number}.",
                    "attempt_number",
                )
        if outcome in ("FAILED", "SUPPRESSED"):
            if failure_code is None:
                return _refuse(
                    "FAILURE_CODE_REQUIRED",
                    f"A failure_code is required when outcome is {outcome}.",
                    "failure_code",
                )
            if failure_code not in NOTICE_FAILURE_CODES:
                return _refuse(
                    "INVALID_FAILURE_CODE",
                    f"failure_code must be one of {', '.join(NOTICE_FAILURE_CODES)}.",
                    "failure_code",
                )
        elif failure_code is not None:
            return _refuse(
                "FAILURE_CODE_NOT_ALLOWED",
                f"failure_code must be omitted when outcome is {outcome}.",
                "failure_code",
            )
        if provider_message_reference is not None and not isinstance(provider_message_reference, str):
            return _refuse(
                "INVALID_ARGUMENT",
                "provider_message_reference must be a string",
                "provider_message_reference",
            )

        if target.outcome in ("SENT", "DELIVERED", "FAILED", "SUPPRESSED"):
            target.corrections = list(target.corrections) + [
                NoticeAttemptCorrection(
                    prior_outcome=target.outcome,
                    prior_failure_code=target.failure_code,
                    prior_provider_message_reference=target.provider_message_reference,
                    corrected_at=state.current_time,
                )
            ]
        target.outcome = outcome
        target.failure_code = failure_code
        target.provider_message_reference = provider_message_reference
        notice.status = outcome

        _log_event(
            state, "RECORD_NOTICE_RECEIPT",
            detail=f"Notice {notice.notice_reference} attempt {target.attempt_number} recorded {outcome}",
            line_reference=notice.line_reference,
            hold_reference=notice.hold_reference,
            changed_fields=["notices"],
        )
        return {
            "notice_reference": notice.notice_reference,
            "hold_reference": notice.hold_reference,
            "status": notice.status,
            "channel": notice.channel,
            "destination": notice.destination,
            "attempts": [
                {
                    "attempt_number": a.attempt_number,
                    "channel": a.channel,
                    "destination": a.destination,
                    "outcome": a.outcome,
                    "provider_message_reference": a.provider_message_reference,
                    "failure_code": a.failure_code,
                    "recorded_at": a.recorded_at,
                    "corrections": [c.model_dump() for c in a.corrections],
                }
                for a in notice.attempts
            ],
        }


TOOL_CLASS = ServiceCounter
