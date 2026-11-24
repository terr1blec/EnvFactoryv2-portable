"""TicketWindow - The Wickham Theater box office manager's order desk."""

import math
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


DateTimeStr = Annotated[str, Field(json_schema_extra={"format": "date-time"})]

CURRENCY = "USD"
TIME_ZONE = "America/New_York"
SEASON_START = date(2026, 7, 24)
SEASON_END = date(2026, 11, 15)
SECTIONS = ["ORCH", "MEZZ", "BALC", "STUDIO_GA"]
PRICE_TYPES = ["ADULT", "SENIOR", "STUDENT", "YOUTH", "SUBSCRIBER_EXTRA", "COMP"]
ORDER_STATUSES = ["open", "exchanged", "refund_pending", "refunded", "void"]
REFUND_REQUEST_STATUSES = ["requested", "superseded", "void"]
REFUND_CONFIRMATION_STATUSES = ["pending", "succeeded", "failed"]
SEAT_HOLDING_STATUSES = ("open", "exchanged")
EXCHANGE_FEE_CENTS = 500
REFUND_REASON_CODES = ["PERFORMANCE_MOVED", "PERFORMANCE_CANCELLED", "PATRON_REQUEST", "DESK_ERROR"]
EXCHANGE_REASON_CODES = ["PERFORMANCE_MOVED", "PATRON_REQUEST", "DESK_ERROR"]
CORRECTION_REASON_CODES = [
    "DUPLICATE_ORDER",
    "MIS_KEYED_REFERENCE",
    "MIS_KEYED_SEATS",
    "WRONG_CAMPAIGN_SOURCE",
    "WRONG_HOUSEHOLD",
]
VOID_REASON_CODES = CORRECTION_REASON_CODES + ["PERFORMANCE_MOVED", "PERFORMANCE_CANCELLED"]

PREVIEW_REF = "PRF-2026-MAIN-0807-1930"
OPENING_REF = "PRF-2026-MAIN-0808-1930"
MAIN_TITLE = "The Cartographer's Daughter"
OPENING_AT = "2026-07-20T14:00:00+00:00"


# --------------------------------------------------------------------------
# money / date helpers
# --------------------------------------------------------------------------
def _cents(value) -> int:
    """Convert a USD major-unit number to integer cents (HALF_UP at 2dp)."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal)):
        raise ValueError("amount must be a number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("amount must be finite")
    dec = Decimal(str(value))
    if not dec.is_finite():
        raise ValueError("amount must be finite")
    return int((dec * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _usd(cents: int) -> float:
    return float((Decimal(int(cents)) / Decimal(100)).quantize(Decimal("0.01")))


_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")
_TZ_CACHE: Dict[str, object] = {}


def _parse_date_strict(value) -> date:
    if not isinstance(value, str):
        raise ValueError("date must be a YYYY-MM-DD string")
    try:
        parsed = date.fromisoformat(value)
    except Exception:
        raise ValueError("date must be a YYYY-MM-DD string")
    if parsed.isoformat() != value:
        raise ValueError("date must be a YYYY-MM-DD string")
    return parsed


def _parse_time_strict(value) -> time:
    if not isinstance(value, str) or not _TIME_RE.match(value):
        raise ValueError("time must be HH:MM in 24-hour local time")
    hh, mm = value.split(":")
    return time(int(hh), int(mm))


def _parse_instant(value) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("instant must be an ISO-8601 date-time string")
    raw = value.strip()
    if "T" not in raw and " " not in raw:
        raise ValueError("instant must be an ISO-8601 date-time string")
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except Exception:
        raise ValueError("instant must be an ISO-8601 date-time string with an offset")
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _instant_sort_key(value) -> datetime:
    try:
        return _parse_instant(value)
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def _ny_tz():
    if "tz" in _TZ_CACHE:
        return _TZ_CACHE["tz"]
    try:
        from zoneinfo import ZoneInfo

        tz = ZoneInfo(TIME_ZONE)
    except Exception:
        tz = None
    _TZ_CACHE["tz"] = tz
    return tz


def _local_start_dt(local_date: str, local_time: str) -> datetime:
    day = _parse_date_strict(local_date)
    clock = _parse_time_strict(local_time)
    tz = _ny_tz()
    if tz is None:
        offset = -4 if day < date(2026, 11, 1) else -5
        tz = timezone(timedelta(hours=offset))
    return datetime(day.year, day.month, day.day, clock.hour, clock.minute, tzinfo=tz)


# --------------------------------------------------------------------------
# models
# --------------------------------------------------------------------------
class OrderLine(BaseModel):
    seat_label: str = Field(description="Seat label held by this line, e.g. ORCH-C12.")
    section_code: Literal["ORCH", "MEZZ", "BALC", "STUDIO_GA"]
    price_type_code: Literal["ADULT", "SENIOR", "STUDENT", "YOUTH", "SUBSCRIBER_EXTRA", "COMP"]
    unit_price_usd: float = Field(ge=0.0, description="Unit price in USD major units, 2 decimals.")


class PerformanceVersionRecord(BaseModel):
    performance_reference: str
    stage_version: int = Field(ge=1)
    production_title: str
    performance_type: Literal["preview", "opening", "regular"]
    space_code: str
    local_date: str
    local_time: str
    schedule_status: Literal["scheduled", "cancelled"]
    on_sale_state: Literal["on_sale", "off_sale"]
    change_type: Literal["initial", "move", "cancellation", "correction", "sale_change"]
    reason_code: Optional[str] = None
    change_note: Optional[str] = None
    recorded_at: str


class PerformanceRecord(BaseModel):
    performance_reference: str
    production_title: str
    performance_type: Literal["preview", "opening", "regular"]
    space_code: str
    current_stage_version: int = Field(ge=1)
    local_date: str
    local_time: str
    schedule_status: Literal["scheduled", "cancelled"]
    on_sale_state: Literal["on_sale", "off_sale"]
    last_change_type: Literal["initial", "move", "cancellation", "correction", "sale_change"]
    last_change_reason_code: Optional[str] = None
    last_change_note: Optional[str] = None
    recorded_at: str


class CampaignSource(BaseModel):
    campaign_source_code: str
    performance_reference: str
    send_window_start: str
    send_window_end: str
    campaign_label: Optional[str] = None
    recorded_at: str
    updated_at: str


class ExchangeRecord(BaseModel):
    exchange_reference: str
    from_performance_reference: str
    from_stage_version: int
    from_local_date: str
    from_local_time: str
    to_performance_reference: str
    to_stage_version: int
    to_local_date: str
    to_local_time: str
    new_seats: List[OrderLine]
    entitlement_code: Literal["FREE_EXCHANGE", "FEE_EXCHANGE"]
    entitlement_source_version: int
    fee_policy_code: Literal["SUBSCRIBER_FREE_EXCHANGE", "SINGLE_TICKET_EXCHANGE_FEE"]
    fee_usd: float
    reason_code: Literal["PERFORMANCE_MOVED", "PATRON_REQUEST", "DESK_ERROR"]
    note: Optional[str] = None
    exchanged_at: str


class RefundRequest(BaseModel):
    refund_request_reference: str
    amount_usd: float
    reason_code: Literal["PERFORMANCE_MOVED", "PERFORMANCE_CANCELLED", "PATRON_REQUEST", "DESK_ERROR"]
    note: Optional[str] = None
    requested_at: str
    status: Literal["requested", "superseded", "void"] = "requested"
    supersedes_refund_request_reference: Optional[str] = None


class RefundConfirmationSummary(BaseModel):
    confirmation_reference: str
    status: Literal["pending", "succeeded", "failed"]
    amount_usd: float


class RefundConfirmation(BaseModel):
    confirmation_reference: str
    order_reference: str
    refund_request_reference: str
    status: Literal["pending", "succeeded", "failed"]
    amount_usd: float
    confirmed_at: str
    recorded_at: str
    correction_reason: Optional[str] = None
    supersedes_confirmation_reference: Optional[str] = None
    is_current: bool = True


class PriorValues(BaseModel):
    buyer_name: Optional[str] = None
    buyer_email: Optional[str] = None
    household_reference: Optional[str] = None
    campaign_source_code: Optional[str] = None
    lines: Optional[List[OrderLine]] = None


class OrderCorrection(BaseModel):
    corrected_at: str
    reason_code: str
    fields_changed: List[str]
    prior_values: PriorValues = Field(default_factory=PriorValues)


class OrderEvent(BaseModel):
    event_id: str
    order_reference: str
    performance_reference: str
    action: Literal[
        "order_created",
        "order_corrected",
        "order_voided",
        "order_exchanged",
        "refund_requested",
        "refund_request_superseded",
        "refund_confirmation_recorded",
        "refund_confirmation_superseded",
    ]
    detail: str
    from_status: str
    to_status: str
    at: str


class TicketOrder(BaseModel):
    order_reference: str
    performance_reference: str
    sold_stage_version: int
    sold_local_date: str
    sold_local_time: str
    household_reference: str
    buyer_name: str
    buyer_email: str
    lines: List[OrderLine]
    seat_count: int
    total_usd: float
    amount_paid_usd: float
    campaign_source_code: Optional[str] = None
    placed_at: str
    status: Literal["open", "exchanged", "refund_pending", "refunded", "void"]
    exchange: Optional[ExchangeRecord] = None
    refund_requests: List[RefundRequest] = Field(default_factory=list)
    refund_confirmations: List[RefundConfirmation] = Field(default_factory=list)
    refund_confirmation: Optional[RefundConfirmationSummary] = None
    corrections: List[OrderCorrection] = Field(default_factory=list)
    void_reason: Optional[str] = None
    created_at: str
    updated_at: str


class FeePolicy(BaseModel):
    fee_policy_code: Literal["SUBSCRIBER_FREE_EXCHANGE", "SINGLE_TICKET_EXCHANGE_FEE"]
    fee_usd_per_seat: float


class ReasonCodes(BaseModel):
    refund: List[str] = Field(default_factory=lambda: list(REFUND_REASON_CODES))
    exchange: List[str] = Field(default_factory=lambda: list(EXCHANGE_REASON_CODES))
    void: List[str] = Field(default_factory=lambda: list(VOID_REASON_CODES))


class ReferenceData(BaseModel):
    currency: str = CURRENCY
    time_zone: str = TIME_ZONE
    sections: List[str] = Field(default_factory=lambda: list(SECTIONS))
    price_types: List[str] = Field(default_factory=lambda: list(PRICE_TYPES))
    order_statuses: List[str] = Field(default_factory=lambda: list(ORDER_STATUSES))
    refund_request_statuses: List[str] = Field(default_factory=lambda: list(REFUND_REQUEST_STATUSES))
    refund_confirmation_statuses: List[str] = Field(default_factory=lambda: list(REFUND_CONFIRMATION_STATUSES))
    exchange_fee_policy: List[FeePolicy] = Field(
        default_factory=lambda: [
            FeePolicy(fee_policy_code="SUBSCRIBER_FREE_EXCHANGE", fee_usd_per_seat=0.0),
            FeePolicy(fee_policy_code="SINGLE_TICKET_EXCHANGE_FEE", fee_usd_per_seat=5.0),
        ]
    )
    entitlement_mapping: Dict[str, str] = Field(
        default_factory=lambda: {
            "FREE_EXCHANGE": "SUBSCRIBER_FREE_EXCHANGE",
            "FEE_EXCHANGE": "SINGLE_TICKET_EXCHANGE_FEE",
        }
    )
    reason_codes: ReasonCodes = Field(default_factory=ReasonCodes)
    money_convention: str = "All amounts are USD major-unit numbers with 2 decimals."


# --------------------------------------------------------------------------
# opening fixtures
# --------------------------------------------------------------------------
def _perf_dict(ref: str, ptype: str, day: str, clock: str) -> dict:
    return {
        "performance_reference": ref,
        "production_title": MAIN_TITLE,
        "performance_type": ptype,
        "space_code": "MAINSTAGE",
        "current_stage_version": 1,
        "local_date": day,
        "local_time": clock,
        "schedule_status": "scheduled",
        "on_sale_state": "on_sale",
        "last_change_type": "initial",
        "last_change_reason_code": None,
        "last_change_note": None,
        "recorded_at": OPENING_AT,
    }


def _version_dict(ref: str, ptype: str, day: str, clock: str) -> dict:
    row = _perf_dict(ref, ptype, day, clock)
    row.pop("current_stage_version")
    row.pop("last_change_type")
    row.pop("last_change_reason_code")
    row.pop("last_change_note")
    row["stage_version"] = 1
    row["change_type"] = "initial"
    row["reason_code"] = None
    row["change_note"] = None
    return row


def _fixture_performances() -> Dict[str, PerformanceRecord]:
    return {
        PREVIEW_REF: PerformanceRecord(**_perf_dict(PREVIEW_REF, "preview", "2026-08-07", "19:30")),
        OPENING_REF: PerformanceRecord(**_perf_dict(OPENING_REF, "opening", "2026-08-08", "19:30")),
    }


def _fixture_versions() -> Dict[str, List[PerformanceVersionRecord]]:
    return {
        PREVIEW_REF: [PerformanceVersionRecord(**_version_dict(PREVIEW_REF, "preview", "2026-08-07", "19:30"))],
        OPENING_REF: [PerformanceVersionRecord(**_version_dict(OPENING_REF, "opening", "2026-08-08", "19:30"))],
    }


_FIXTURE_ORDER_ROWS = [
    {
        "order_reference": "TW-2026-0001",
        "performance_reference": OPENING_REF,
        "household_reference": "PB-HH-4471",
        "buyer_name": "Dana Whitfield",
        "buyer_email": "dana.whitfield@example.org",
        "lines": [
            ("ORCH-C12", "ORCH", "ADULT", 45.0),
            ("ORCH-C13", "ORCH", "ADULT", 45.0),
        ],
        "amount_paid_usd": 90.0,
        "placed_at": "2026-07-15T15:00:00+00:00",
    },
    {
        "order_reference": "TW-2026-0002",
        "performance_reference": OPENING_REF,
        "household_reference": "PB-HH-2210",
        "buyer_name": "Marcus Lee",
        "buyer_email": "marcus.lee@example.org",
        "lines": [("MEZZ-A04", "MEZZ", "SENIOR", 35.0)],
        "amount_paid_usd": 35.0,
        "placed_at": "2026-07-16T18:30:00+00:00",
    },
    {
        "order_reference": "TW-2026-0003",
        "performance_reference": OPENING_REF,
        "household_reference": "PB-HH-7788",
        "buyer_name": "Priya Raman",
        "buyer_email": "priya.raman@example.org",
        "lines": [
            ("ORCH-D01", "ORCH", "COMP", 0.0),
            ("ORCH-D02", "ORCH", "COMP", 0.0),
        ],
        "amount_paid_usd": 0.0,
        "placed_at": "2026-07-17T14:05:00+00:00",
    },
    {
        "order_reference": "TW-2026-0004",
        "performance_reference": PREVIEW_REF,
        "household_reference": "PB-HH-3312",
        "buyer_name": "Ellen Marsh",
        "buyer_email": "ellen.marsh@example.org",
        "lines": [
            ("ORCH-B07", "ORCH", "ADULT", 40.0),
            ("ORCH-B08", "ORCH", "ADULT", 40.0),
        ],
        "amount_paid_usd": 80.0,
        "placed_at": "2026-07-18T16:45:00+00:00",
    },
    {
        "order_reference": "TW-2026-0005",
        "performance_reference": PREVIEW_REF,
        "household_reference": "PB-HH-4471",
        "buyer_name": "Dana Whitfield",
        "buyer_email": "dana.whitfield@example.org",
        "lines": [("MEZZ-B12", "MEZZ", "SUBSCRIBER_EXTRA", 30.0)],
        "amount_paid_usd": 30.0,
        "placed_at": "2026-07-19T20:10:00+00:00",
    },
]

_FIXTURE_SOLD = {
    PREVIEW_REF: ("2026-08-07", "19:30"),
    OPENING_REF: ("2026-08-08", "19:30"),
}


def _fixture_orders() -> Dict[str, TicketOrder]:
    orders: Dict[str, TicketOrder] = {}
    for row in _FIXTURE_ORDER_ROWS:
        ref = row["performance_reference"]
        day, clock = _FIXTURE_SOLD[ref]
        lines = [
            OrderLine(seat_label=seat, section_code=section, price_type_code=price_type, unit_price_usd=price)
            for (seat, section, price_type, price) in row["lines"]
        ]
        total_cents = sum(_cents(line.unit_price_usd) for line in lines)
        orders[row["order_reference"]] = TicketOrder(
            order_reference=row["order_reference"],
            performance_reference=ref,
            sold_stage_version=1,
            sold_local_date=day,
            sold_local_time=clock,
            household_reference=row["household_reference"],
            buyer_name=row["buyer_name"],
            buyer_email=row["buyer_email"],
            lines=lines,
            seat_count=len(lines),
            total_usd=_usd(total_cents),
            amount_paid_usd=_usd(_cents(row["amount_paid_usd"])),
            campaign_source_code=None,
            placed_at=row["placed_at"],
            status="open",
            created_at=row["placed_at"],
            updated_at=row["placed_at"],
        )
    return orders


def _fixture_events() -> Dict[str, OrderEvent]:
    events: Dict[str, OrderEvent] = {}
    seq = 0
    for order in _fixture_orders().values():
        seq += 1
        event_id = "EV-2026-%06d" % seq
        events[event_id] = OrderEvent(
            event_id=event_id,
            order_reference=order.order_reference,
            performance_reference=order.performance_reference,
            action="order_created",
            detail="Order %s recorded with %d seat(s) for %s." % (
                order.order_reference,
                order.seat_count,
                order.performance_reference,
            ),
            from_status="",
            to_status="open",
            at=order.created_at,
        )
    return events


# --------------------------------------------------------------------------
# main state model
# --------------------------------------------------------------------------
class TicketWindowState(BaseModel):
    current_time: str = OPENING_AT
    performances: Dict[str, PerformanceRecord] = Field(default_factory=_fixture_performances)
    performance_versions: Dict[str, List[PerformanceVersionRecord]] = Field(default_factory=_fixture_versions)
    campaign_sources: Dict[str, CampaignSource] = Field(default_factory=dict)
    orders: Dict[str, TicketOrder] = Field(default_factory=_fixture_orders)
    order_events: Dict[str, OrderEvent] = Field(default_factory=_fixture_events)
    order_seq: int = 5
    refund_request_seq: int = 0
    exchange_seq: int = 0
    event_seq: int = 5
    reference_data: ReferenceData = Field(default_factory=ReferenceData)


AUTHORING_POLICY = {
    "seed": [
        "/performances",
        "/performance_versions",
        "/orders",
        "/campaign_sources",
    ],
    "advance": ["/performances", "/performance_versions", "/campaign_sources"],
    "protected": [
        "/current_time",
        "/reference_data",
        "/order_seq",
        "/refund_request_seq",
        "/exchange_seq",
        "/event_seq",
        "/order_events",
        "/orders/*/refund_confirmations",
    ],
    "collections": {
        "/performances": {"key": "performance_reference"},
        "/campaign_sources": {"key": "campaign_source_code"},
        "/orders": {
            "key": "order_reference",
            "counter": "/order_seq",
            "counter_prefix": "TW-2026-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring of TicketWindow state."""
    perf_after = after.get("performances") or {}
    versions_after = after.get("performance_versions") or {}
    orders_after = after.get("orders") or {}
    campaigns_after = after.get("campaign_sources") or {}

    for key, perf in perf_after.items():
        if perf.get("performance_reference") != key:
            raise ValueError(
                "performances/%s: performance_reference must equal the map key %r, got %r"
                % (key, key, perf.get("performance_reference"))
            )
        chain = versions_after.get(key) or []
        if not chain:
            raise ValueError(
                "performance_versions/%s: a performance needs at least one version record; add stage_version %s"
                % (key, perf.get("current_stage_version"))
            )
        if chain[-1].get("stage_version") != perf.get("current_stage_version"):
            raise ValueError(
                "performances/%s/current_stage_version: %r must equal the highest recorded version %r"
                % (key, perf.get("current_stage_version"), chain[-1].get("stage_version"))
            )

    for ref, old_chain in (before.get("performance_versions") or {}).items():
        new_chain = versions_after.get(ref) or []
        for index, old in enumerate(old_chain):
            if index >= len(new_chain):
                raise ValueError(
                    "performance_versions/%s: committed version %s was removed; versions are append-only"
                    % (ref, old.get("stage_version"))
                )
            new = new_chain[index]
            for field in ("stage_version", "local_date", "local_time", "change_type"):
                if new.get(field) != old.get(field):
                    raise ValueError(
                        "performance_versions/%s[%d]/%s: committed value %r cannot become %r"
                        % (ref, index, field, old.get(field), new.get(field))
                    )

    for code, source in campaigns_after.items():
        if source.get("campaign_source_code") != code:
            raise ValueError("campaign_sources/%s: campaign_source_code must equal the map key" % code)
        if source.get("performance_reference") not in perf_after:
            raise ValueError(
                "campaign_sources/%s/performance_reference: %r is not a recorded performance; record that "
                "StageCalendar version first" % (code, source.get("performance_reference"))
            )

    for key, order in orders_after.items():
        if order.get("order_reference") != key:
            raise ValueError("orders/%s: order_reference must equal the map key" % key)
        perf_ref = order.get("performance_reference")
        if perf_ref not in perf_after:
            raise ValueError(
                "orders/%s/performance_reference: %r is not a recorded performance; use a recorded reference"
                % (key, perf_ref)
            )
        current_version = perf_after[perf_ref].get("current_stage_version")
        sold = order.get("sold_stage_version")
        if not isinstance(sold, int) or sold < 1 or sold > current_version:
            raise ValueError(
                "orders/%s/sold_stage_version: %r must be an existing version of %s (1..%s)"
                % (key, sold, perf_ref, current_version)
            )
        try:
            line_total = sum(_cents(line["unit_price_usd"]) for line in order.get("lines") or [])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("orders/%s/lines: %s" % (key, exc))
        if line_total != _cents(order.get("total_usd")):
            raise ValueError(
                "orders/%s/total_usd: %r must equal the sum of its line prices %s"
                % (key, order.get("total_usd"), _usd(line_total))
            )
        if len(order.get("lines") or []) != order.get("seat_count"):
            raise ValueError(
                "orders/%s/seat_count: %r must equal the number of lines %d"
                % (key, order.get("seat_count"), len(order.get("lines") or []))
            )
        if _cents(order.get("amount_paid_usd")) > line_total:
            raise ValueError(
                "orders/%s/amount_paid_usd: %r cannot exceed the order total %s"
                % (key, order.get("amount_paid_usd"), _usd(line_total))
            )
        code = order.get("campaign_source_code")
        if code is not None and code not in campaigns_after:
            raise ValueError(
                "orders/%s/campaign_source_code: %r is not a recorded campaign handoff" % (key, code)
            )
        request_refs = {r.get("refund_request_reference") for r in order.get("refund_requests") or []}
        for confirmation in order.get("refund_confirmations") or []:
            if confirmation.get("refund_request_reference") not in request_refs:
                raise ValueError(
                    "orders/%s/refund_confirmations/%s/refund_request_reference: %r is not a request on this "
                    "order" % (key, confirmation.get("confirmation_reference"), confirmation.get("refund_request_reference"))
                )

    events_after = after.get("order_events") or {}
    for event_id in (before.get("order_events") or {}):
        if event_id not in events_after:
            raise ValueError(
                "order_events/%s: committed audit event was removed; the trail is append-only" % event_id
            )


# --------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------
class TicketWindow:
    """The Wickham Theater box office manager's order desk."""

    def __init__(self, config: dict):
        self.config = TicketWindowState(**config)

    # ---- internal helpers -------------------------------------------------
    def _refuse(self, code: str, message: str, field: Optional[str] = None) -> dict:
        error = {"code": code, "message": message}
        if field:
            error["field"] = field
        return {"success": False, "error": error}

    def _now(self) -> str:
        return self.config.current_time

    def _now_dt(self) -> datetime:
        return _parse_instant(self.config.current_time)

    def _performance(self, reference: str) -> Optional[PerformanceRecord]:
        if not isinstance(reference, str):
            return None
        return self.config.performances.get(reference)

    def _held_seats(self, performance_reference: str, exclude_order: Optional[str] = None) -> Dict[str, str]:
        held: Dict[str, str] = {}
        for order in self.config.orders.values():
            if order.order_reference == exclude_order:
                continue
            if order.performance_reference != performance_reference:
                continue
            if order.status not in SEAT_HOLDING_STATUSES:
                continue
            for line in order.lines:
                held.setdefault(line.seat_label, order.order_reference)
        return held

    def _affected_orders(self, performance_reference: str) -> List[TicketOrder]:
        perf = self.config.performances.get(performance_reference)
        if perf is None:
            return []
        current = perf.current_stage_version
        found: List[TicketOrder] = []
        for order in self.config.orders.values():
            if order.performance_reference == performance_reference and order.sold_stage_version < current:
                found.append(order)
                continue
            exchange = order.exchange
            if (
                exchange is not None
                and exchange.from_performance_reference == performance_reference
                and exchange.from_stage_version < current
            ):
                found.append(order)
        found.sort(key=lambda o: (_instant_sort_key(o.placed_at), o.order_reference))
        return found

    def _affected_counts(self, performance_reference: str) -> Dict[str, int]:
        counts = {"total": 0, "open": 0, "refund_pending": 0, "exchanged": 0, "refunded": 0, "void": 0}
        for order in self._affected_orders(performance_reference):
            counts["total"] += 1
            counts[order.status] = counts.get(order.status, 0) + 1
        return counts

    def _refunded_cents(self, order: TicketOrder) -> int:
        current = order.refund_confirmation
        if current is not None and current.status == "succeeded":
            return _cents(current.amount_usd)
        return 0

    def _disposition_ready(self, performance_reference: str) -> bool:
        perf = self.config.performances.get(performance_reference)
        if perf is None or perf.last_change_type not in ("move", "cancellation"):
            return False
        cancelled = perf.last_change_type == "cancellation" or perf.schedule_status == "cancelled"
        for order in self._affected_orders(performance_reference):
            if order.status in ("open", "refund_pending"):
                return False
            if cancelled and order.status == "exchanged":
                return False
            if order.status == "refunded":
                current = order.refund_confirmation
                if current is None or current.status != "succeeded":
                    return False
                if _cents(current.amount_usd) != _cents(order.amount_paid_usd):
                    return False
        return True

    def _order_payload(self, order: TicketOrder) -> dict:
        data = order.model_dump()
        for correction in data.get("corrections", []):
            prior = correction.get("prior_values") or {}
            correction["prior_values"] = {k: v for k, v in prior.items() if v is not None}
        return data

    def _events_for(self, order_reference: str) -> List[dict]:
        rows = [e for e in self.config.order_events.values() if e.order_reference == order_reference]
        rows.sort(key=lambda e: (_instant_sort_key(e.at), e.event_id))
        return [e.model_dump() for e in rows]

    def _next_order_reference(self) -> Tuple[str, int]:
        taken = set(self.config.orders.keys())
        seq = self.config.order_seq
        while True:
            seq += 1
            candidate = "TW-2026-%04d" % seq
            if candidate not in taken:
                return candidate, seq

    def _next_refund_request_reference(self) -> Tuple[str, int]:
        taken = set()
        for order in self.config.orders.values():
            for request in order.refund_requests:
                taken.add(request.refund_request_reference)
        seq = self.config.refund_request_seq
        while True:
            seq += 1
            candidate = "TW-RQ-%04d" % seq
            if candidate not in taken:
                return candidate, seq

    def _next_exchange_reference(self) -> Tuple[str, int]:
        taken = set()
        for order in self.config.orders.values():
            if order.exchange is not None:
                taken.add(order.exchange.exchange_reference)
        seq = self.config.exchange_seq
        while True:
            seq += 1
            candidate = "TW-EX-%04d" % seq
            if candidate not in taken:
                return candidate, seq

    def _next_event(self) -> Tuple[str, int]:
        taken = set(self.config.order_events.keys())
        seq = self.config.event_seq
        while True:
            seq += 1
            candidate = "EV-2026-%06d" % seq
            if candidate not in taken:
                return candidate, seq

    def _append_event(
        self,
        order_reference: str,
        performance_reference: str,
        action: str,
        detail: str,
        from_status: str,
        to_status: str,
        at: str,
    ) -> OrderEvent:
        event_id, seq = self._next_event()
        event = OrderEvent(
            event_id=event_id,
            order_reference=order_reference,
            performance_reference=performance_reference,
            action=action,
            detail=detail,
            from_status=from_status,
            to_status=to_status,
            at=at,
        )
        self.config.event_seq = seq
        self.config.order_events[event_id] = event
        return event

    def _validate_lines(self, lines, performance_reference: str, exclude_order: Optional[str] = None):
        """Return (OrderLine list, error envelope or None)."""
        if not isinstance(lines, list) or not lines:
            return None, self._refuse("INVALID_LINES", "lines must be a non-empty list of seat objects.", "lines")
        held = self._held_seats(performance_reference, exclude_order=exclude_order)
        parsed: List[OrderLine] = []
        seen = set()
        for raw in lines:
            if not isinstance(raw, dict):
                return None, self._refuse("INVALID_LINES", "Each line must be an object with seat_label, section_code, price_type_code and unit_price_usd.", "lines")
            missing = [k for k in ("seat_label", "section_code", "price_type_code", "unit_price_usd") if k not in raw]
            if missing:
                return None, self._refuse(
                    "INVALID_LINES",
                    "Line is missing required key(s): %s." % ", ".join(missing),
                    "lines",
                )
            seat = raw["seat_label"]
            if not isinstance(seat, str) or not seat.strip():
                return None, self._refuse("INVALID_LINES", "seat_label must be a non-empty string.", "lines")
            section = raw["section_code"]
            if section not in SECTIONS:
                return None, self._refuse(
                    "UNKNOWN_SECTION",
                    "section_code %r is not one of the recorded sections: %s." % (section, ", ".join(SECTIONS)),
                    "lines",
                )
            price_type = raw["price_type_code"]
            if price_type not in PRICE_TYPES:
                return None, self._refuse(
                    "UNKNOWN_PRICE_TYPE",
                    "price_type_code %r is not one of the recorded price types: %s." % (price_type, ", ".join(PRICE_TYPES)),
                    "lines",
                )
            try:
                cents = _cents(raw["unit_price_usd"])
            except ValueError as exc:
                return None, self._refuse("INVALID_UNIT_PRICE", "unit_price_usd: %s." % exc, "lines")
            if cents < 0:
                return None, self._refuse("INVALID_UNIT_PRICE", "unit_price_usd must be 0.00 or more.", "lines")
            if seat in seen:
                return None, self._refuse(
                    "DUPLICATE_SEAT",
                    "Seat %s appears more than once in this request." % seat,
                    "lines",
                )
            if seat in held:
                return None, self._refuse(
                    "SEAT_CONFLICT",
                    "Seat %s is already held on performance %s by order %s." % (seat, performance_reference, held[seat]),
                    "lines",
                )
            seen.add(seat)
            parsed.append(
                OrderLine(
                    seat_label=seat,
                    section_code=section,
                    price_type_code=price_type,
                    unit_price_usd=_usd(cents),
                )
            )
        return parsed, None

    # ---- reference data ---------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Read the desk's closed catalogues, currency/time-zone convention and exchange fee policy.

        Call once per session before creating or correcting orders, exchanging or refunding, so
        section codes, price types, reason codes and fee policies match what this desk accepts.

        Returns:
            currency, time_zone, sections, price_types, order_statuses, refund_request_statuses,
            refund_confirmation_statuses, exchange_fee_policy, entitlement_mapping, reason_codes and
            money_convention (every amount is a 2-decimal USD major-unit number).
        """
        return self.config.reference_data.model_dump()

    @tool
    def record_performance_version(
        self,
        performance_reference: str,
        stage_version: int,
        production_title: str,
        performance_type: Literal["preview", "opening", "regular"],
        space_code: str,
        local_date: str,
        local_time: str,
        schedule_status: Literal["scheduled", "cancelled"],
        on_sale_state: Literal["on_sale", "off_sale"],
        change_type: Literal["initial", "move", "cancellation", "correction", "sale_change"],
        reason_code: Optional[str] = None,
        change_note: Optional[str] = None,
    ) -> dict:
        """Transcribe one complete StageCalendar read of a performance onto the desk.

        Records the first version of a reference before selling against it, and each later version
        when the production office moves, cancels or corrects that performance. Recording a move or
        cancellation rewrites no order: it makes every order that held this reference under a lower
        sold_stage_version affected until the box office dispositions it.

        Args:
            performance_reference: Opaque stable reference from StageCalendar, e.g.
                PRF-2026-MAIN-0808-1930. Creates the reference when unknown.
            stage_version: StageCalendar version number; must exceed the recorded version (>= 1 for a
                new reference).
            production_title: Production title copied from StageCalendar.
            performance_type: preview, opening or regular.
            space_code: Opaque StageCalendar space code such as MAINSTAGE or STUDIO; copied, never derived.
            local_date: America/New_York performance date YYYY-MM-DD within 2026-07-24 to 2026-11-15.
            local_time: America/New_York start time HH:MM (24-hour), e.g. 19:30.
            schedule_status: scheduled or cancelled.
            on_sale_state: on_sale or off_sale.
            change_type: initial, move, cancellation, correction or sale_change.
            reason_code: StageCalendar reason code; required for move, cancellation and correction.
            change_note: Optional note stated by the production office.

        Returns:
            The updated performance record, the version just recorded, and affected_orders_count /
            open_affected_orders_count, or an error envelope with success false.
        """
        if not isinstance(performance_reference, str) or not performance_reference.strip():
            return self._refuse(
                "INVALID_PERFORMANCE_REFERENCE",
                "performance_reference must be a non-empty string.",
                "performance_reference",
            )
        if isinstance(stage_version, bool) or not isinstance(stage_version, int):
            return self._refuse("INVALID_STAGE_VERSION", "stage_version must be an integer.", "stage_version")
        if performance_type not in ("preview", "opening", "regular"):
            return self._refuse(
                "INVALID_PERFORMANCE_TYPE",
                "performance_type must be preview, opening or regular.",
                "performance_type",
            )
        if schedule_status not in ("scheduled", "cancelled"):
            return self._refuse(
                "INVALID_SCHEDULE_STATUS",
                "schedule_status must be scheduled or cancelled.",
                "schedule_status",
            )
        if on_sale_state not in ("on_sale", "off_sale"):
            return self._refuse(
                "INVALID_ON_SALE_STATE",
                "on_sale_state must be on_sale or off_sale.",
                "on_sale_state",
            )
        if change_type not in ("initial", "move", "cancellation", "correction", "sale_change"):
            return self._refuse(
                "INVALID_CHANGE_TYPE",
                "change_type must be initial, move, cancellation, correction or sale_change.",
                "change_type",
            )
        try:
            parsed_date = _parse_date_strict(local_date)
        except ValueError as exc:
            return self._refuse("INVALID_LOCAL_DATE", "%s." % exc, "local_date")
        if parsed_date < SEASON_START or parsed_date > SEASON_END:
            return self._refuse(
                "DATE_OUTSIDE_SEASON",
                "local_date %s is outside the 2026 summer-fall season window 2026-07-24 to 2026-11-15."
                % local_date,
                "local_date",
            )
        try:
            _parse_time_strict(local_time)
        except ValueError as exc:
            return self._refuse("INVALID_LOCAL_TIME", "%s." % exc, "local_time")

        existing = self.config.performances.get(performance_reference)
        if existing is None:
            if stage_version < 1:
                return self._refuse(
                    "INVALID_STAGE_VERSION",
                    "A new performance reference needs stage_version 1 or greater.",
                    "stage_version",
                )
            if change_type != "initial":
                return self._refuse(
                    "MISSING_INITIAL_VERSION",
                    "Reference %s has no recorded version yet; record change_type initial first."
                    % performance_reference,
                    "change_type",
                )
        else:
            if stage_version <= existing.current_stage_version:
                return self._refuse(
                    "STALE_STAGE_VERSION",
                    "stage_version %d is not greater than the recorded version %d for this performance."
                    % (stage_version, existing.current_stage_version),
                    "stage_version",
                )
            if change_type == "initial":
                return self._refuse(
                    "VERSION_ALREADY_RECORDED",
                    "Performance %s already has a recorded initial version; send the newer StageCalendar "
                    "change as move, cancellation, correction or sale_change." % performance_reference,
                    "change_type",
                )
        if change_type in ("move", "cancellation", "correction"):
            if not isinstance(reason_code, str) or not reason_code.strip():
                return self._refuse(
                    "REASON_CODE_REQUIRED",
                    "reason_code is required for change_type %s." % change_type,
                    "reason_code",
                )
        if change_type == "cancellation" and schedule_status != "cancelled":
            return self._refuse(
                "CANCELLATION_STATUS_MISMATCH",
                "change_type cancellation requires schedule_status cancelled.",
                "schedule_status",
            )
        if change_type == "move" and existing is not None:
            if existing.local_date == local_date and existing.local_time == local_time:
                return self._refuse(
                    "MOVE_WITHOUT_CHANGE",
                    "A move must state a new local_date or local_time; both still read %s %s."
                    % (local_date, local_time),
                    "local_date",
                )

        now = self._now()
        try:
            version = PerformanceVersionRecord(
                performance_reference=performance_reference,
                stage_version=stage_version,
                production_title=production_title,
                performance_type=performance_type,
                space_code=space_code,
                local_date=local_date,
                local_time=local_time,
                schedule_status=schedule_status,
                on_sale_state=on_sale_state,
                change_type=change_type,
                reason_code=reason_code,
                change_note=change_note,
                recorded_at=now,
            )
            record = PerformanceRecord(
                performance_reference=performance_reference,
                production_title=production_title,
                performance_type=performance_type,
                space_code=space_code,
                current_stage_version=stage_version,
                local_date=local_date,
                local_time=local_time,
                schedule_status=schedule_status,
                on_sale_state=on_sale_state,
                last_change_type=change_type,
                last_change_reason_code=reason_code,
                last_change_note=change_note,
                recorded_at=now,
            )
        except Exception as exc:
            return self._refuse("INVALID_VERSION", "The recorded version is not valid: %s" % exc)

        self.config.performances[performance_reference] = record
        self.config.performance_versions.setdefault(performance_reference, []).append(version)
        counts = self._affected_counts(performance_reference)
        return {
            "performance_reference": record.performance_reference,
            "production_title": record.production_title,
            "performance_type": record.performance_type,
            "space_code": record.space_code,
            "current_stage_version": record.current_stage_version,
            "local_date": record.local_date,
            "local_time": record.local_time,
            "schedule_status": record.schedule_status,
            "on_sale_state": record.on_sale_state,
            "last_change_type": record.last_change_type,
            "last_change_reason_code": record.last_change_reason_code,
            "last_change_note": record.last_change_note,
            "recorded_at": record.recorded_at,
            "version_recorded": {
                "stage_version": version.stage_version,
                "local_date": version.local_date,
                "local_time": version.local_time,
                "change_type": version.change_type,
            },
            "affected_orders_count": counts["total"],
            "open_affected_orders_count": counts["open"],
        }

    @tool
    def get_performance(self, performance_reference: str) -> dict:
        """Read one performance the desk holds: current version, full version chain and order counts.

        Use after a move or cancellation, and before selling, to see the current recorded version,
        every superseded version (they stay readable) and whether dispositions are complete.

        Args:
            performance_reference: Performance reference from list_performances, an order or StageCalendar.

        Returns:
            performance (the current record), versions in ascending stage_version, orders_on_reference
            and the affected counts (affected_orders_count, open_affected_orders_count,
            refund_pending_affected_count, exchanged_affected_count, refunded_affected_count) plus
            disposition_ready, which stays false while any affected order is open or refund_pending and,
            for a cancellation, while any affected order is still exchanged; or an error envelope.
        """
        perf = self._performance(performance_reference)
        if perf is None:
            return self._refuse(
                "NOT_FOUND",
                "No performance is recorded for reference %s." % performance_reference,
                "performance_reference",
            )
        versions = sorted(
            self.config.performance_versions.get(performance_reference, []),
            key=lambda v: v.stage_version,
        )
        orders_on = [o for o in self.config.orders.values() if o.performance_reference == performance_reference]
        counts = self._affected_counts(performance_reference)
        return {
            "performance": perf.model_dump(),
            "versions": [
                {
                    "stage_version": v.stage_version,
                    "production_title": v.production_title,
                    "performance_type": v.performance_type,
                    "space_code": v.space_code,
                    "local_date": v.local_date,
                    "local_time": v.local_time,
                    "schedule_status": v.schedule_status,
                    "on_sale_state": v.on_sale_state,
                    "change_type": v.change_type,
                    "reason_code": v.reason_code,
                    "change_note": v.change_note,
                    "recorded_at": v.recorded_at,
                }
                for v in versions
            ],
            "orders_on_reference": len(orders_on),
            "affected_orders_count": counts["total"],
            "open_affected_orders_count": counts["open"],
            "refund_pending_affected_count": counts["refund_pending"],
            "exchanged_affected_count": counts["exchanged"],
            "refunded_affected_count": counts["refunded"],
            "disposition_ready": self._disposition_ready(performance_reference),
        }

    @tool
    def list_performances(
        self,
        production_title: Optional[str] = None,
        local_date_from: Optional[str] = None,
        local_date_to: Optional[str] = None,
        schedule_status: Optional[Literal["scheduled", "cancelled"]] = None,
        on_sale_state: Optional[Literal["on_sale", "off_sale"]] = None,
        changed_only: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Find the performance reference to sell against, the reference that moved, or an exchange target.

        Args:
            production_title: Case-insensitive substring of the production title.
            local_date_from: Inclusive lower bound on the current local performance date, YYYY-MM-DD.
            local_date_to: Inclusive upper bound on the current local performance date, YYYY-MM-DD.
            schedule_status: scheduled or cancelled.
            on_sale_state: on_sale or off_sale.
            changed_only: True returns only references whose current version is a move or cancellation.
            limit: Page size, default 50, maximum 200.
            offset: Number of records to skip, default 0.

        Returns:
            total, limit, offset and results (current version fields plus orders_on_reference and
            open_orders_on_reference), newest local_date first; or an error envelope on bad input.
        """
        if limit is None:
            limit = 50
        if offset is None:
            offset = 0
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return self._refuse("INVALID_LIMIT", "limit must be an integer of at least 1.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._refuse("INVALID_OFFSET", "offset must be an integer of 0 or more.", "offset")
        limit = min(limit, 200)
        if schedule_status is not None and schedule_status not in ("scheduled", "cancelled"):
            return self._refuse(
                "INVALID_SCHEDULE_STATUS",
                "schedule_status must be scheduled or cancelled.",
                "schedule_status",
            )
        if on_sale_state is not None and on_sale_state not in ("on_sale", "off_sale"):
            return self._refuse(
                "INVALID_ON_SALE_STATE",
                "on_sale_state must be on_sale or off_sale.",
                "on_sale_state",
            )
        low = None
        high = None
        if local_date_from is not None:
            try:
                low = _parse_date_strict(local_date_from)
            except ValueError as exc:
                return self._refuse("INVALID_LOCAL_DATE_FROM", "%s." % exc, "local_date_from")
        if local_date_to is not None:
            try:
                high = _parse_date_strict(local_date_to)
            except ValueError as exc:
                return self._refuse("INVALID_LOCAL_DATE_TO", "%s." % exc, "local_date_to")
        rows = []
        for perf in self.config.performances.values():
            if production_title is not None:
                if not isinstance(production_title, str):
                    return self._refuse("INVALID_TITLE_FILTER", "production_title must be a string.", "production_title")
                if production_title.lower() not in perf.production_title.lower():
                    continue
            if low is not None and perf.local_date < low.isoformat():
                continue
            if high is not None and perf.local_date > high.isoformat():
                continue
            if schedule_status is not None and perf.schedule_status != schedule_status:
                continue
            if on_sale_state is not None and perf.on_sale_state != on_sale_state:
                continue
            if changed_only and perf.last_change_type not in ("move", "cancellation"):
                continue
            rows.append(perf)
        rows.sort(key=lambda p: (p.local_date, p.local_time, p.performance_reference), reverse=True)
        total = len(rows)
        page = rows[offset: offset + limit]
        results = []
        for perf in page:
            on_reference = [o for o in self.config.orders.values() if o.performance_reference == perf.performance_reference]
            results.append(
                {
                    "performance_reference": perf.performance_reference,
                    "production_title": perf.production_title,
                    "performance_type": perf.performance_type,
                    "space_code": perf.space_code,
                    "current_stage_version": perf.current_stage_version,
                    "local_date": perf.local_date,
                    "local_time": perf.local_time,
                    "schedule_status": perf.schedule_status,
                    "on_sale_state": perf.on_sale_state,
                    "last_change_type": perf.last_change_type,
                    "last_change_reason_code": perf.last_change_reason_code,
                    "orders_on_reference": len(on_reference),
                    "open_orders_on_reference": len([o for o in on_reference if o.status == "open"]),
                }
            )
        return {"total": total, "limit": limit, "offset": offset, "results": results}

    @tool
    def record_campaign_source(
        self,
        campaign_source_code: str,
        performance_reference: str,
        send_window_start: DateTimeStr,
        send_window_end: DateTimeStr,
        campaign_label: Optional[str] = None,
    ) -> dict:
        """Record the CampaignDesk handoff (source code, targeted performance, send window) on the desk.

        Creates the source, or refreshes the handoff when the same code is recorded again. A handoff
        that retargets the performance does not rewrite existing orders carrying the code; it reports
        how many now mismatch.

        Args:
            campaign_source_code: CampaignDesk-issued opaque code, e.g. CD-AUG-OPEN-01; unique per campaign.
            performance_reference: The single performance the campaign targets; must already be recorded here.
            send_window_start: ISO-8601 instant the send window opens, e.g. 2026-07-21T13:00:00+00:00.
            send_window_end: ISO-8601 instant the window closes; must be after send_window_start.
            campaign_label: Optional human label, e.g. August Mainstage opening.

        Returns:
            The stored source with recorded_at/updated_at, attributed_orders_count and
            now_targeting_mismatch_count; or an error envelope with success false.
        """
        if not isinstance(campaign_source_code, str) or not campaign_source_code.strip():
            return self._refuse(
                "INVALID_CAMPAIGN_SOURCE_CODE",
                "campaign_source_code must be a non-empty string.",
                "campaign_source_code",
            )
        perf = self._performance(performance_reference)
        if perf is None:
            return self._refuse(
                "UNKNOWN_PERFORMANCE",
                "No performance is recorded for reference %s; record the StageCalendar version first."
                % performance_reference,
                "performance_reference",
            )
        try:
            start = _parse_instant(send_window_start)
        except ValueError as exc:
            return self._refuse("INVALID_SEND_WINDOW_START", "send_window_start: %s." % exc, "send_window_start")
        try:
            end = _parse_instant(send_window_end)
        except ValueError as exc:
            return self._refuse("INVALID_SEND_WINDOW_END", "send_window_end: %s." % exc, "send_window_end")
        if end <= start:
            return self._refuse(
                "INVALID_SEND_WINDOW",
                "send_window_end must be after send_window_start.",
                "send_window_end",
            )
        now = self._now()
        existing = self.config.campaign_sources.get(campaign_source_code)
        recorded_at = existing.recorded_at if existing is not None else now
        source = CampaignSource(
            campaign_source_code=campaign_source_code,
            performance_reference=performance_reference,
            send_window_start=send_window_start,
            send_window_end=send_window_end,
            campaign_label=campaign_label,
            recorded_at=recorded_at,
            updated_at=now,
        )
        self.config.campaign_sources[campaign_source_code] = source
        attributed = [o for o in self.config.orders.values() if o.campaign_source_code == campaign_source_code]
        mismatch = [o for o in attributed if o.performance_reference != performance_reference]
        return {
            "campaign_source_code": source.campaign_source_code,
            "performance_reference": source.performance_reference,
            "send_window_start": source.send_window_start,
            "send_window_end": source.send_window_end,
            "campaign_label": source.campaign_label,
            "recorded_at": source.recorded_at,
            "updated_at": source.updated_at,
            "attributed_orders_count": len(attributed),
            "now_targeting_mismatch_count": len(mismatch),
        }

    @tool
    def list_campaign_sources(
        self,
        campaign_source_code: Optional[str] = None,
        performance_reference: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List the campaign handoffs on record so a valid source code can be attached to an order.

        Args:
            campaign_source_code: Exact campaign source code to filter on.
            performance_reference: Exact performance reference the campaign targets.
            limit: Page size, default 50, maximum 200.
            offset: Number of records to skip, default 0.

        Returns:
            total, limit, offset and results (source fields plus attributed_orders_count), newest
            recorded_at first; or an error envelope on bad input.
        """
        if limit is None:
            limit = 50
        if offset is None:
            offset = 0
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return self._refuse("INVALID_LIMIT", "limit must be an integer of at least 1.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._refuse("INVALID_OFFSET", "offset must be an integer of 0 or more.", "offset")
        limit = min(limit, 200)
        rows = []
        for source in self.config.campaign_sources.values():
            if campaign_source_code is not None and source.campaign_source_code != campaign_source_code:
                continue
            if performance_reference is not None and source.performance_reference != performance_reference:
                continue
            rows.append(source)
        rows.sort(key=lambda s: (_instant_sort_key(s.recorded_at), s.campaign_source_code), reverse=True)
        total = len(rows)
        page = rows[offset: offset + limit]
        results = []
        for source in page:
            attributed = [
                o for o in self.config.orders.values() if o.campaign_source_code == source.campaign_source_code
            ]
            results.append(
                {
                    "campaign_source_code": source.campaign_source_code,
                    "performance_reference": source.performance_reference,
                    "send_window_start": source.send_window_start,
                    "send_window_end": source.send_window_end,
                    "campaign_label": source.campaign_label,
                    "recorded_at": source.recorded_at,
                    "updated_at": source.updated_at,
                    "attributed_orders_count": len(attributed),
                }
            )
        return {"total": total, "limit": limit, "offset": offset, "results": results}

    @tool
    def create_order(
        self,
        performance_reference: str,
        household_reference: str,
        buyer_name: str,
        buyer_email: str,
        lines: List[Dict[str, Union[str, float]]],
        amount_paid_usd: float,
        placed_at: DateTimeStr,
        campaign_source_code: Optional[str] = None,
    ) -> dict:
        """Record a single-ticket sale against a performance the desk currently has on sale.

        Copies the sold stage version and local date/time from the current recorded version, computes
        the USD total from the lines, holds the seats and optionally attributes the sale to a recorded
        campaign source targeting that same performance.

        Args:
            performance_reference: Performance reference from list_performances.
            household_reference: Opaque PatronBook household reference used later for exchange entitlement.
            buyer_name: Name of the buying patron.
            buyer_email: Contact email for the order.
            lines: One object per seat with seat_label, section_code (ORCH, MEZZ, BALC, STUDIO_GA),
                price_type_code (ADULT, SENIOR, STUDENT, YOUTH, SUBSCRIBER_EXTRA, COMP) and
                unit_price_usd (0.00 or more).
            amount_paid_usd: USD actually taken at the window, 0.00 for comps; not above the total.
            placed_at: ISO-8601 instant the sale was placed; not after the local start or the current clock.
            campaign_source_code: Optional CampaignDesk source code; must target this same performance.

        Returns:
            The full order with its issued order_reference (TW-2026-NNNN), sold_stage_version,
            sold_local_date/sold_local_time, seat_count, total_usd and status open; or an error
            envelope with success false and nothing stored.
        """
        for name, value in (
            ("household_reference", household_reference),
            ("buyer_name", buyer_name),
            ("buyer_email", buyer_email),
        ):
            if not isinstance(value, str) or not value.strip():
                return self._refuse("INVALID_FIELD", "%s must be a non-empty string." % name, name)
        perf = self._performance(performance_reference)
        if perf is None:
            return self._refuse(
                "UNKNOWN_PERFORMANCE",
                "No performance is recorded for reference %s; record the StageCalendar version first."
                % performance_reference,
                "performance_reference",
            )
        if perf.schedule_status == "cancelled":
            return self._refuse(
                "PERFORMANCE_CANCELLED",
                "Performance %s is cancelled and cannot be sold." % performance_reference,
                "performance_reference",
            )
        if perf.on_sale_state != "on_sale":
            return self._refuse(
                "PERFORMANCE_OFF_SALE",
                "Performance %s is off sale; only on_sale performances can be sold." % performance_reference,
                "performance_reference",
            )
        try:
            placed = _parse_instant(placed_at)
        except ValueError as exc:
            return self._refuse("INVALID_PLACED_AT", "placed_at: %s." % exc, "placed_at")
        now = self._now_dt()
        if placed > now:
            return self._refuse(
                "PLACED_AT_IN_FUTURE",
                "placed_at %s is after the current clock %s." % (placed_at, self._now()),
                "placed_at",
            )
        try:
            start = _local_start_dt(perf.local_date, perf.local_time)
        except ValueError as exc:
            return self._refuse("INVALID_PERFORMANCE_TIME", "Recorded performance time is invalid: %s." % exc)
        if placed > start:
            return self._refuse(
                "PERFORMANCE_ALREADY_STARTED",
                "placed_at %s is after the performance start %s %s."
                % (placed_at, perf.local_date, perf.local_time),
                "placed_at",
            )
        parsed_lines, error = self._validate_lines(lines, performance_reference)
        if error is not None:
            return error
        total_cents = sum(_cents(line.unit_price_usd) for line in parsed_lines)
        try:
            paid_cents = _cents(amount_paid_usd)
        except ValueError as exc:
            return self._refuse("INVALID_AMOUNT_PAID", "amount_paid_usd: %s." % exc, "amount_paid_usd")
        if paid_cents < 0:
            return self._refuse("INVALID_AMOUNT_PAID", "amount_paid_usd must be 0.00 or more.", "amount_paid_usd")
        if paid_cents > total_cents:
            return self._refuse(
                "AMOUNT_PAID_EXCEEDS_TOTAL",
                "amount_paid_usd %s exceeds the order total %s."
                % (_usd(paid_cents), _usd(total_cents)),
                "amount_paid_usd",
            )
        code = None
        if campaign_source_code is not None and campaign_source_code != "":
            if not isinstance(campaign_source_code, str):
                return self._refuse(
                    "INVALID_CAMPAIGN_SOURCE_CODE",
                    "campaign_source_code must be a string.",
                    "campaign_source_code",
                )
            source = self.config.campaign_sources.get(campaign_source_code)
            if source is None:
                return self._refuse(
                    "UNKNOWN_CAMPAIGN_SOURCE",
                    "No campaign source is recorded for code %s." % campaign_source_code,
                    "campaign_source_code",
                )
            if source.performance_reference != performance_reference:
                return self._refuse(
                    "CAMPAIGN_SOURCE_MISMATCH",
                    "Campaign source %s targets performance %s, not %s."
                    % (campaign_source_code, source.performance_reference, performance_reference),
                    "campaign_source_code",
                )
            code = campaign_source_code

        order_reference, seq = self._next_order_reference()
        order = TicketOrder(
            order_reference=order_reference,
            performance_reference=performance_reference,
            sold_stage_version=perf.current_stage_version,
            sold_local_date=perf.local_date,
            sold_local_time=perf.local_time,
            household_reference=household_reference,
            buyer_name=buyer_name,
            buyer_email=buyer_email,
            lines=parsed_lines,
            seat_count=len(parsed_lines),
            total_usd=_usd(total_cents),
            amount_paid_usd=_usd(paid_cents),
            campaign_source_code=code,
            placed_at=placed_at,
            status="open",
            created_at=self._now(),
            updated_at=self._now(),
        )
        self.config.order_seq = seq
        self.config.orders[order_reference] = order
        self._append_event(
            order_reference,
            performance_reference,
            "order_created",
            "Order %s recorded with %d seat(s) for %s." % (order_reference, order.seat_count, performance_reference),
            "",
            "open",
            self._now(),
        )
        payload = self._order_payload(order)
        payload["events"] = self._events_for(order_reference)
        return payload

    @tool
    def get_order(self, order_reference: str) -> dict:
        """Read one order in full: seats, attribution, status, exchange, refunds, corrections and events.

        Args:
            order_reference: TicketWindow order reference, e.g. TW-2026-0001.

        Returns:
            The complete order with its refund_requests in order, every refund confirmation with
            is_current flags, the current refund_confirmation summary, its corrections and its audit
            events in chronological order; or an error envelope with success false.
        """
        order = self.config.orders.get(order_reference) if isinstance(order_reference, str) else None
        if order is None:
            return self._refuse(
                "NOT_FOUND",
                "No order is recorded for reference %s." % order_reference,
                "order_reference",
            )
        payload = self._order_payload(order)
        payload["events"] = self._events_for(order_reference)
        return payload

    @tool
    def list_orders(
        self,
        performance_reference: Optional[str] = None,
        status: Optional[Literal["open", "exchanged", "refund_pending", "refunded", "void"]] = None,
        campaign_source_code: Optional[str] = None,
        household_reference: Optional[str] = None,
        placed_from: Optional[DateTimeStr] = None,
        placed_to: Optional[DateTimeStr] = None,
        affected_only: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Filtered order search: which orders a moved performance affects, a campaign produced, or a household holds.

        Use performance_reference with status open to see the open orders a move or cancellation left
        on a reference, or affected_only to get that reference's full affected set.

        Args:
            performance_reference: Exact performance reference of the order's current performance.
            status: open, exchanged, refund_pending, refunded or void.
            campaign_source_code: Exact CampaignDesk source code attributed to the order.
            household_reference: Exact PatronBook household reference.
            placed_from: Inclusive lower bound on placed_at, ISO-8601 instant.
            placed_to: Inclusive upper bound on placed_at, ISO-8601 instant.
            affected_only: True restricts to the reference's affected set; requires performance_reference.
            limit: Page size, default 50, maximum 200.
            offset: Number of records to skip, default 0.

        Returns:
            total, limit, offset and results (order_reference, performance_reference, sold_local_date,
            sold_local_time, seat_count, total_usd, amount_paid_usd, campaign_source_code, status,
            exchange summary or null, refunded_usd) ordered by placed_at then order_reference; or an
            error envelope with success false.
        """
        if limit is None:
            limit = 50
        if offset is None:
            offset = 0
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return self._refuse("INVALID_LIMIT", "limit must be an integer of at least 1.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._refuse("INVALID_OFFSET", "offset must be an integer of 0 or more.", "offset")
        limit = min(limit, 200)
        if status is not None and status not in ORDER_STATUSES:
            return self._refuse(
                "INVALID_STATUS",
                "status must be one of %s." % ", ".join(ORDER_STATUSES),
                "status",
            )
        if affected_only and not performance_reference:
            return self._refuse(
                "MISSING_PERFORMANCE_REFERENCE",
                "affected_only requires performance_reference.",
                "performance_reference",
            )
        affected_refs = None
        if affected_only:
            if performance_reference not in self.config.performances:
                return self._refuse(
                    "NOT_FOUND",
                    "No performance is recorded for reference %s." % performance_reference,
                    "performance_reference",
                )
            affected_refs = {o.order_reference for o in self._affected_orders(performance_reference)}
        low = high = None
        if placed_from is not None:
            try:
                low = _parse_instant(placed_from)
            except ValueError as exc:
                return self._refuse("INVALID_PLACED_FROM", "placed_from: %s." % exc, "placed_from")
        if placed_to is not None:
            try:
                high = _parse_instant(placed_to)
            except ValueError as exc:
                return self._refuse("INVALID_PLACED_TO", "placed_to: %s." % exc, "placed_to")
        rows = []
        for order in self.config.orders.values():
            if performance_reference is not None and order.performance_reference != performance_reference:
                continue
            if status is not None and order.status != status:
                continue
            if campaign_source_code is not None and order.campaign_source_code != campaign_source_code:
                continue
            if household_reference is not None and order.household_reference != household_reference:
                continue
            if affected_refs is not None and order.order_reference not in affected_refs:
                continue
            if low is not None or high is not None:
                try:
                    placed = _parse_instant(order.placed_at)
                except ValueError:
                    continue
                if low is not None and placed < low:
                    continue
                if high is not None and placed > high:
                    continue
            rows.append(order)
        rows.sort(key=lambda o: (_instant_sort_key(o.placed_at), o.order_reference))
        total = len(rows)
        page = rows[offset: offset + limit]
        results = []
        for order in page:
            exchange_summary = None
            if order.exchange is not None:
                exchange_summary = {
                    "to_performance_reference": order.exchange.to_performance_reference,
                    "to_local_date": order.exchange.to_local_date,
                    "fee_usd": order.exchange.fee_usd,
                }
            results.append(
                {
                    "order_reference": order.order_reference,
                    "performance_reference": order.performance_reference,
                    "sold_local_date": order.sold_local_date,
                    "sold_local_time": order.sold_local_time,
                    "seat_count": order.seat_count,
                    "total_usd": order.total_usd,
                    "amount_paid_usd": order.amount_paid_usd,
                    "campaign_source_code": order.campaign_source_code,
                    "status": order.status,
                    "exchange": exchange_summary,
                    "refunded_usd": _usd(self._refunded_cents(order)),
                }
            )
        return {"total": total, "limit": limit, "offset": offset, "results": results}

    @tool
    def correct_order(
        self,
        order_reference: str,
        reason_code: str,
        buyer_name: Optional[str] = None,
        buyer_email: Optional[str] = None,
        household_reference: Optional[str] = None,
        campaign_source_code: Optional[str] = None,
        lines: Optional[List[Dict[str, Union[str, float]]]] = None,
    ) -> dict:
        """Repair mis-keyed order facts with a stated reason, keeping the prior values in an audit entry.

        Applies only to an open or refund_pending order. Buyer contact, household, campaign attribution
        (an empty string clears it) and seat labels are correctable; the performance reference is not -
        void or refund the order and re-record it instead.

        Args:
            order_reference: Order to correct, from list_orders or get_order.
            reason_code: DUPLICATE_ORDER, MIS_KEYED_REFERENCE, MIS_KEYED_SEATS, WRONG_CAMPAIGN_SOURCE or
                WRONG_HOUSEHOLD.
            buyer_name: Corrected buyer name; omit to leave unchanged.
            buyer_email: Corrected contact email; omit to leave unchanged.
            household_reference: Corrected PatronBook household reference; omit to leave unchanged.
            campaign_source_code: Source code to set or replace; empty string clears the attribution.
            lines: Replacement seat lines (seat_label, section_code, price_type_code, unit_price_usd);
                replaces every existing line when supplied.

        Returns:
            The corrected order with recomputed seat_count and total_usd, its corrections list and
            updated_at; or an error envelope with success false and nothing stored.
        """
        order = self.config.orders.get(order_reference) if isinstance(order_reference, str) else None
        if order is None:
            return self._refuse(
                "NOT_FOUND",
                "No order is recorded for reference %s." % order_reference,
                "order_reference",
            )
        if reason_code not in CORRECTION_REASON_CODES:
            return self._refuse(
                "UNKNOWN_REASON_CODE",
                "reason_code %r is not a correction reason; accepted values are %s."
                % (reason_code, ", ".join(CORRECTION_REASON_CODES)),
                "reason_code",
            )
        if order.status not in ("open", "refund_pending"):
            return self._refuse(
                "ORDER_NOT_CORRECTABLE",
                "Order %s is %s; only open or refund_pending orders can be corrected."
                % (order.order_reference, order.status),
                "order_reference",
            )
        changed: List[str] = []
        prior = PriorValues()
        new_name = order.buyer_name
        new_email = order.buyer_email
        new_household = order.household_reference
        new_code = order.campaign_source_code
        if buyer_name is not None:
            if not isinstance(buyer_name, str) or not buyer_name.strip():
                return self._refuse("INVALID_FIELD", "buyer_name must be a non-empty string.", "buyer_name")
            if buyer_name != order.buyer_name:
                prior.buyer_name = order.buyer_name
                new_name = buyer_name
                changed.append("buyer_name")
        if buyer_email is not None:
            if not isinstance(buyer_email, str) or not buyer_email.strip():
                return self._refuse("INVALID_FIELD", "buyer_email must be a non-empty string.", "buyer_email")
            if buyer_email != order.buyer_email:
                prior.buyer_email = order.buyer_email
                new_email = buyer_email
                changed.append("buyer_email")
        if household_reference is not None:
            if not isinstance(household_reference, str) or not household_reference.strip():
                return self._refuse(
                    "INVALID_FIELD",
                    "household_reference must be a non-empty string.",
                    "household_reference",
                )
            if household_reference != order.household_reference:
                prior.household_reference = order.household_reference
                new_household = household_reference
                changed.append("household_reference")
        if campaign_source_code is not None:
            if not isinstance(campaign_source_code, str):
                return self._refuse(
                    "INVALID_CAMPAIGN_SOURCE_CODE",
                    "campaign_source_code must be a string; send an empty string to clear it.",
                    "campaign_source_code",
                )
            requested_code = None if campaign_source_code == "" else campaign_source_code
            if requested_code is not None:
                source = self.config.campaign_sources.get(requested_code)
                if source is None:
                    return self._refuse(
                        "UNKNOWN_CAMPAIGN_SOURCE",
                        "No campaign source is recorded for code %s." % requested_code,
                        "campaign_source_code",
                    )
                if source.performance_reference != order.performance_reference:
                    return self._refuse(
                        "CAMPAIGN_SOURCE_MISMATCH",
                        "Campaign source %s targets performance %s, not this order's performance %s."
                        % (requested_code, source.performance_reference, order.performance_reference),
                        "campaign_source_code",
                    )
            if requested_code != order.campaign_source_code:
                prior.campaign_source_code = order.campaign_source_code
                new_code = requested_code
                changed.append("campaign_source_code")
        new_lines = None
        if lines is not None:
            new_lines, error = self._validate_lines(
                lines, order.performance_reference, exclude_order=order.order_reference
            )
            if error is not None:
                return error
            total_cents = sum(_cents(line.unit_price_usd) for line in new_lines)
            if _cents(order.amount_paid_usd) > total_cents:
                return self._refuse(
                    "AMOUNT_PAID_EXCEEDS_TOTAL",
                    "The corrected total %s is below the %s already paid on this order."
                    % (_usd(total_cents), _usd(_cents(order.amount_paid_usd))),
                    "lines",
                )
            prior.lines = list(order.lines)
            changed.append("lines")
        if not changed:
            return self._refuse(
                "NOTHING_TO_CORRECT",
                "No changeable field was supplied with a different value; send at least one corrected field.",
                "order_reference",
            )
        order.buyer_name = new_name
        order.buyer_email = new_email
        order.household_reference = new_household
        order.campaign_source_code = new_code
        if new_lines is not None:
            order.lines = new_lines
            order.seat_count = len(new_lines)
            order.total_usd = _usd(sum(_cents(line.unit_price_usd) for line in new_lines))
        now = self._now()
        order.corrections.append(
            OrderCorrection(corrected_at=now, reason_code=reason_code, fields_changed=changed, prior_values=prior)
        )
        order.updated_at = now
        self._append_event(
            order.order_reference,
            order.performance_reference,
            "order_corrected",
            "Corrected %s with reason %s." % (", ".join(changed), reason_code),
            order.status,
            order.status,
            now,
        )
        payload = self._order_payload(order)
        payload["events"] = self._events_for(order.order_reference)
        return payload

    @tool
    def void_order(self, order_reference: str, reason_code: str, note: Optional[str] = None) -> dict:
        """Retire an order recorded in error, or a no-money order stranded on a moved or cancelled performance.

        Allowed while the order holds no money (amount_paid_usd 0.00, status open, exchanged or
        refund_pending), or when it is already refunded. A paid order that has not been refunded must
        go through request_refund instead. Voiding releases the seats so the labels can be sold again.

        Args:
            order_reference: Order to void, from list_orders or get_order.
            reason_code: DUPLICATE_ORDER, MIS_KEYED_REFERENCE, MIS_KEYED_SEATS, WRONG_CAMPAIGN_SOURCE,
                WRONG_HOUSEHOLD, PERFORMANCE_MOVED or PERFORMANCE_CANCELLED; the two performance reasons
                apply only to a 0.00 order on a reference whose current version is a move or cancellation.
            note: Optional short explanation kept on the void event.

        Returns:
            order_reference, performance_reference, status void, void_reason, amount_paid_usd,
            seat_count, total_usd, released_seats and updated_at; or an error envelope with success
            false and nothing stored.
        """
        order = self.config.orders.get(order_reference) if isinstance(order_reference, str) else None
        if order is None:
            return self._refuse(
                "NOT_FOUND",
                "No order is recorded for reference %s." % order_reference,
                "order_reference",
            )
        if reason_code not in VOID_REASON_CODES:
            return self._refuse(
                "UNKNOWN_REASON_CODE",
                "reason_code %r is not a void reason; accepted values are %s."
                % (reason_code, ", ".join(VOID_REASON_CODES)),
                "reason_code",
            )
        if order.status == "void":
            return self._refuse(
                "ORDER_ALREADY_VOID",
                "Order %s is already void (%s)." % (order.order_reference, order.void_reason),
                "order_reference",
            )
        paid_cents = _cents(order.amount_paid_usd)
        if order.status == "refunded":
            pass
        elif paid_cents > 0:
            return self._refuse(
                "PAID_ORDER_REQUIRES_REFUND",
                "Order %s holds %s USD; use request_refund instead of voiding."
                % (order.order_reference, _usd(paid_cents)),
                "order_reference",
            )
        elif order.status not in ("open", "exchanged", "refund_pending"):
            return self._refuse(
                "ORDER_NOT_VOIDABLE",
                "Order %s is %s and holds no money; it cannot be voided from that state."
                % (order.order_reference, order.status),
                "order_reference",
            )
        if reason_code in ("PERFORMANCE_MOVED", "PERFORMANCE_CANCELLED"):
            source_refs = [order.performance_reference]
            if order.exchange is not None:
                source_refs.append(order.exchange.from_performance_reference)
            in_affected = False
            for ref in source_refs:
                for affected_order in self._affected_orders(ref):
                    if affected_order.order_reference == order.order_reference:
                        in_affected = True
                        break
                if in_affected:
                    break
            if not in_affected:
                return self._refuse(
                    "REASON_NOT_APPLICABLE",
                    "reason_code %s applies only to a 0.00 order in the affected set of a performance whose "
                    "current version is a move or cancellation." % reason_code,
                    "reason_code",
                )
        released = [line.seat_label for line in order.lines]
        from_status = order.status
        now = self._now()
        order.status = "void"
        order.void_reason = reason_code
        order.updated_at = now
        detail = "Order voided with reason %s." % reason_code
        if note:
            detail = "%s Note: %s" % (detail, note)
        self._append_event(
            order.order_reference,
            order.performance_reference,
            "order_voided",
            detail,
            from_status,
            "void",
            now,
        )
        return {
            "order_reference": order.order_reference,
            "performance_reference": order.performance_reference,
            "status": order.status,
            "void_reason": order.void_reason,
            "amount_paid_usd": order.amount_paid_usd,
            "seat_count": order.seat_count,
            "total_usd": order.total_usd,
            "released_seats": released,
            "updated_at": order.updated_at,
        }

    @tool
    def exchange_order(
        self,
        order_reference: str,
        to_performance_reference: str,
        new_seats: List[Dict[str, Union[str, float]]],
        entitlement_code: Literal["FREE_EXCHANGE", "FEE_EXCHANGE"],
        entitlement_source_version: int,
        reason_code: Literal["PERFORMANCE_MOVED", "PATRON_REQUEST", "DESK_ERROR"],
        exchanged_at: DateTimeStr,
        note: Optional[str] = None,
    ) -> dict:
        """Move an affected order to another performance with new seats, recording the entitlement and fee.

        The fee is never caller-set: the recorded PatronBook entitlement decides it (FREE_EXCHANGE is
        0.00, FEE_EXCHANGE is 5.00 USD per exchanged seat). The order keeps its order_reference,
        household and campaign attribution, releases its old seats and becomes exchanged.

        Args:
            order_reference: Affected open order, from list_orders with performance_reference and status open.
            to_performance_reference: Target reference from list_performances; must differ from the order's
                current reference and be scheduled, on sale and in the future.
            new_seats: Replacement seat lines on the target performance, each with seat_label,
                section_code, price_type_code and unit_price_usd.
            entitlement_code: PatronBook entitlement read for the household: FREE_EXCHANGE or FEE_EXCHANGE.
            entitlement_source_version: PatronBook record version the entitlement was read at.
            reason_code: PERFORMANCE_MOVED, PATRON_REQUEST or DESK_ERROR.
            exchanged_at: ISO-8601 instant the exchange was agreed; not before placed_at or after the clock.
            note: Optional note kept on the exchange record.

        Returns:
            The updated order with its performance_reference, sold_* values, status exchanged and full
            exchange record (including fee_policy_code and fee_usd); or an error envelope with success
            false and nothing stored.
        """
        order = self.config.orders.get(order_reference) if isinstance(order_reference, str) else None
        if order is None:
            return self._refuse(
                "NOT_FOUND",
                "No order is recorded for reference %s." % order_reference,
                "order_reference",
            )
        if order.status not in ("open", "refund_pending"):
            return self._refuse(
                "ORDER_NOT_EXCHANGEABLE",
                "Order %s is %s; only an open order (or one awaiting a refund) can be exchanged."
                % (order.order_reference, order.status),
                "order_reference",
            )
        if order.status == "refund_pending":
            current = order.refund_confirmation
            if current is not None and current.status == "succeeded":
                return self._refuse(
                    "ORDER_ALREADY_REFUNDED",
                    "Order %s already carries a succeeded refund confirmation; it cannot be exchanged."
                    % order.order_reference,
                    "order_reference",
                )
        from_perf = self.config.performances.get(order.performance_reference)
        if from_perf is not None and (
            from_perf.last_change_type == "cancellation" or from_perf.schedule_status == "cancelled"
        ):
            return self._refuse(
                "PERFORMANCE_CANCELLED",
                "Performance %s is cancelled; affected orders must be refunded, not exchanged."
                % order.performance_reference,
                "order_reference",
            )
        if reason_code not in EXCHANGE_REASON_CODES:
            return self._refuse(
                "UNKNOWN_REASON_CODE",
                "reason_code %r is not an exchange reason; accepted values are %s."
                % (reason_code, ", ".join(EXCHANGE_REASON_CODES)),
                "reason_code",
            )
        if entitlement_code not in ("FREE_EXCHANGE", "FEE_EXCHANGE"):
            return self._refuse(
                "UNKNOWN_ENTITLEMENT",
                "entitlement_code must be FREE_EXCHANGE or FEE_EXCHANGE.",
                "entitlement_code",
            )
        if isinstance(entitlement_source_version, bool) or not isinstance(entitlement_source_version, int) or entitlement_source_version < 1:
            return self._refuse(
                "INVALID_ENTITLEMENT_VERSION",
                "entitlement_source_version must be an integer of 1 or more.",
                "entitlement_source_version",
            )
        if not isinstance(to_performance_reference, str) or not to_performance_reference:
            return self._refuse(
                "INVALID_TO_PERFORMANCE_REFERENCE",
                "to_performance_reference must be a non-empty string.",
                "to_performance_reference",
            )
        if to_performance_reference == order.performance_reference:
            return self._refuse(
                "SAME_PERFORMANCE",
                "The target performance must differ from the order's current performance %s."
                % order.performance_reference,
                "to_performance_reference",
            )
        target = self.config.performances.get(to_performance_reference)
        if target is None:
            return self._refuse(
                "UNKNOWN_TARGET_PERFORMANCE",
                "No performance is recorded for reference %s." % to_performance_reference,
                "to_performance_reference",
            )
        if target.schedule_status == "cancelled" or target.last_change_type == "cancellation":
            return self._refuse(
                "TARGET_PERFORMANCE_CANCELLED",
                "Target performance %s is cancelled and cannot receive an exchange." % to_performance_reference,
                "to_performance_reference",
            )
        if target.on_sale_state != "on_sale":
            return self._refuse(
                "TARGET_PERFORMANCE_OFF_SALE",
                "Target performance %s is off sale and cannot receive an exchange." % to_performance_reference,
                "to_performance_reference",
            )
        try:
            exchanged = _parse_instant(exchanged_at)
        except ValueError as exc:
            return self._refuse("INVALID_EXCHANGED_AT", "exchanged_at: %s." % exc, "exchanged_at")
        try:
            placed = _parse_instant(order.placed_at)
        except ValueError:
            placed = None
        if placed is not None and exchanged < placed:
            return self._refuse(
                "EXCHANGED_BEFORE_PLACED",
                "exchanged_at %s is before the order was placed at %s." % (exchanged_at, order.placed_at),
                "exchanged_at",
            )
        if exchanged > self._now_dt():
            return self._refuse(
                "EXCHANGED_AT_IN_FUTURE",
                "exchanged_at %s is after the current clock %s." % (exchanged_at, self._now()),
                "exchanged_at",
            )
        try:
            target_start = _local_start_dt(target.local_date, target.local_time)
        except ValueError as exc:
            return self._refuse("INVALID_TARGET_TIME", "Recorded target performance time is invalid: %s." % exc)
        if target_start <= exchanged:
            return self._refuse(
                "TARGET_PERFORMANCE_IN_PAST",
                "Target performance %s starts at %s %s, which is not after the exchange instant."
                % (to_performance_reference, target.local_date, target.local_time),
                "to_performance_reference",
            )
        parsed_lines, error = self._validate_lines(new_seats, to_performance_reference)
        if error is not None:
            return error
        exchange_reference, exchange_seq = self._next_exchange_reference()
        from_status = order.status
        now = self._now()
        superseded_request = None
        if from_status == "refund_pending":
            for request in reversed(order.refund_requests):
                if request.status == "requested":
                    request.status = "superseded"
                    request.note = (
                        "%s | superseded: order exchanged instead of refunded" % request.note
                        if request.note
                        else "superseded: order exchanged instead of refunded"
                    )
                    superseded_request = request.refund_request_reference
                    break
        free = entitlement_code == "FREE_EXCHANGE"
        fee_cents = 0 if free else EXCHANGE_FEE_CENTS * len(parsed_lines)
        record = ExchangeRecord(
            exchange_reference=exchange_reference,
            from_performance_reference=order.performance_reference,
            from_stage_version=order.sold_stage_version,
            from_local_date=order.sold_local_date,
            from_local_time=order.sold_local_time,
            to_performance_reference=target.performance_reference,
            to_stage_version=target.current_stage_version,
            to_local_date=target.local_date,
            to_local_time=target.local_time,
            new_seats=parsed_lines,
            entitlement_code=entitlement_code,
            entitlement_source_version=entitlement_source_version,
            fee_policy_code="SUBSCRIBER_FREE_EXCHANGE" if free else "SINGLE_TICKET_EXCHANGE_FEE",
            fee_usd=_usd(fee_cents),
            reason_code=reason_code,
            note=note,
            exchanged_at=exchanged_at,
        )
        self.config.exchange_seq = exchange_seq
        order.exchange = record
        order.performance_reference = target.performance_reference
        order.sold_stage_version = target.current_stage_version
        order.sold_local_date = target.local_date
        order.sold_local_time = target.local_time
        order.lines = parsed_lines
        order.seat_count = len(parsed_lines)
        order.total_usd = _usd(sum(_cents(line.unit_price_usd) for line in parsed_lines))
        order.status = "exchanged"
        order.updated_at = now
        detail = "Exchanged to %s %s %s; fee %s USD." % (
            target.performance_reference,
            target.local_date,
            target.local_time,
            _usd(fee_cents),
        )
        if superseded_request:
            detail = "%s Superseded refund request %s." % (detail, superseded_request)
        self._append_event(
            order.order_reference,
            order.performance_reference,
            "order_exchanged",
            detail,
            from_status,
            "exchanged",
            now,
        )
        payload = self._order_payload(order)
        payload["events"] = self._events_for(order.order_reference)
        return payload

    @tool
    def request_refund(
        self,
        order_reference: str,
        amount_usd: float,
        reason_code: Literal["PERFORMANCE_MOVED", "PERFORMANCE_CANCELLED", "PATRON_REQUEST", "DESK_ERROR"],
        requested_at: DateTimeStr,
        note: Optional[str] = None,
        supersede_reason: Optional[str] = None,
    ) -> dict:
        """Ask HouseAccounts to return the full money held on an order, parking it in refund_pending.

        Only full-order refunds are supported: amount_usd must equal amount_paid_usd. An existing live
        request on the order is superseded (supersede_reason then required) rather than duplicated.
        TicketWindow cannot mark an order refunded; record HouseAccounts' answer with
        record_refund_confirmation.

        Args:
            order_reference: Affected order, from list_orders with performance_reference and affected_only.
            amount_usd: USD to return, 2dp; must equal the order's amount_paid_usd exactly.
            reason_code: PERFORMANCE_MOVED, PERFORMANCE_CANCELLED, PATRON_REQUEST or DESK_ERROR.
            requested_at: ISO-8601 instant; not before placed_at and not after the current clock.
            note: Optional note passed to the finance clerk.
            supersede_reason: Required only when a live request already exists on the order.

        Returns:
            order_reference, status refund_pending, amount_paid_usd, the full refund_requests list, the
            current refund_confirmation (null until recorded) and updated_at; or an error envelope with
            success false and nothing stored.
        """
        order = self.config.orders.get(order_reference) if isinstance(order_reference, str) else None
        if order is None:
            return self._refuse(
                "NOT_FOUND",
                "No order is recorded for reference %s." % order_reference,
                "order_reference",
            )
        if order.status not in ("open", "exchanged", "refund_pending"):
            return self._refuse(
                "ORDER_NOT_REFUNDABLE",
                "Order %s is %s; only open, exchanged or refund_pending orders can be refunded."
                % (order.order_reference, order.status),
                "order_reference",
            )
        if reason_code not in REFUND_REASON_CODES:
            return self._refuse(
                "UNKNOWN_REASON_CODE",
                "reason_code %r is not a refund reason; accepted values are %s."
                % (reason_code, ", ".join(REFUND_REASON_CODES)),
                "reason_code",
            )
        paid_cents = _cents(order.amount_paid_usd)
        if paid_cents <= 0:
            return self._refuse(
                "NO_MONEY_HELD",
                "Order %s holds 0.00 USD; close a comp order on a moved or cancelled performance with "
                "void_order instead of a refund." % order.order_reference,
                "order_reference",
            )
        try:
            amount_cents = _cents(amount_usd)
        except ValueError as exc:
            return self._refuse("INVALID_AMOUNT", "amount_usd: %s." % exc, "amount_usd")
        if amount_cents != paid_cents:
            return self._refuse(
                "REFUND_AMOUNT_MISMATCH",
                "Only a full refund of the %s USD held on this order is supported." % _usd(paid_cents),
                "amount_usd",
            )
        try:
            requested = _parse_instant(requested_at)
        except ValueError as exc:
            return self._refuse("INVALID_REQUESTED_AT", "requested_at: %s." % exc, "requested_at")
        try:
            placed = _parse_instant(order.placed_at)
        except ValueError:
            placed = None
        if placed is not None and requested < placed:
            return self._refuse(
                "REQUESTED_BEFORE_PLACED",
                "requested_at %s is before the order was placed at %s." % (requested_at, order.placed_at),
                "requested_at",
            )
        if requested > self._now_dt():
            return self._refuse(
                "REQUESTED_AT_IN_FUTURE",
                "requested_at %s is after the current clock %s." % (requested_at, self._now()),
                "requested_at",
            )
        live = [r for r in order.refund_requests if r.status == "requested"]
        if live and not (isinstance(supersede_reason, str) and supersede_reason.strip()):
            return self._refuse(
                "SUPERSEDE_REASON_REQUIRED",
                "Order %s already has live refund request %s; supply supersede_reason to replace it."
                % (order.order_reference, live[-1].refund_request_reference),
                "supersede_reason",
            )
        request_reference, request_seq = self._next_refund_request_reference()
        from_status = order.status
        superseded_reference = None
        if live:
            for request in live:
                request.status = "superseded"
                superseded_reference = request.refund_request_reference
        now = self._now()
        record = RefundRequest(
            refund_request_reference=request_reference,
            amount_usd=_usd(amount_cents),
            reason_code=reason_code,
            note=note,
            requested_at=requested_at,
            status="requested",
            supersedes_refund_request_reference=superseded_reference,
        )
        self.config.refund_request_seq = request_seq
        order.refund_requests.append(record)
        order.status = "refund_pending"
        order.updated_at = now
        detail = "Refund request %s raised for %s USD." % (request_reference, _usd(amount_cents))
        if superseded_reference:
            detail = "%s Supersedes %s: %s" % (detail, superseded_reference, supersede_reason)
        self._append_event(
            order.order_reference,
            order.performance_reference,
            "refund_request_superseded" if superseded_reference else "refund_requested",
            detail,
            from_status,
            "refund_pending",
            now,
        )
        return {
            "order_reference": order.order_reference,
            "status": order.status,
            "amount_paid_usd": order.amount_paid_usd,
            "refund_requests": [r.model_dump() for r in order.refund_requests],
            "refund_confirmation": order.refund_confirmation.model_dump() if order.refund_confirmation else None,
            "updated_at": order.updated_at,
        }

    @tool
    def record_refund_confirmation(
        self,
        order_reference: str,
        confirmation_reference: str,
        refund_request_reference: str,
        status: Literal["pending", "succeeded", "failed"],
        amount_usd: float,
        confirmed_at: DateTimeStr,
        supersedes_confirmation_reference: Optional[str] = None,
        correction_reason: Optional[str] = None,
    ) -> dict:
        """Record HouseAccounts' answer against a refund request, including a superseding correction.

        Only a succeeded confirmation for exactly the requested amount makes the order refunded; a
        pending or failed answer leaves or returns it to refund_pending with its request live. A
        mis-recorded answer is corrected by supersession, never by deletion, and the order's state
        always follows the latest confirmation.

        Args:
            order_reference: Order carrying the refund request.
            confirmation_reference: HouseAccounts' confirmation reference, e.g. HA-RF-2026-0042; recorded,
                never generated here.
            refund_request_reference: The desk's live request this answer settles, e.g. TW-RQ-0001.
            status: HouseAccounts' answer: pending, succeeded or failed.
            amount_usd: USD amount returned, 2dp; must equal the requested amount.
            confirmed_at: ISO-8601 instant HouseAccounts confirmed; not before the request, not after the clock.
            supersedes_confirmation_reference: The mis-recorded confirmation being replaced; omit for a first answer.
            correction_reason: Required when superseding: why the earlier confirmation was wrong.

        Returns:
            order_reference, the resulting status, refund_requests, every refund_confirmations row with
            is_current flags, the current refund_confirmation summary and updated_at; or an error
            envelope with success false and nothing stored.
        """
        order = self.config.orders.get(order_reference) if isinstance(order_reference, str) else None
        if order is None:
            return self._refuse(
                "NOT_FOUND",
                "No order is recorded for reference %s." % order_reference,
                "order_reference",
            )
        if not isinstance(confirmation_reference, str) or not confirmation_reference.strip():
            return self._refuse(
                "INVALID_CONFIRMATION_REFERENCE",
                "confirmation_reference must be a non-empty string.",
                "confirmation_reference",
            )
        if status not in REFUND_CONFIRMATION_STATUSES:
            return self._refuse(
                "INVALID_CONFIRMATION_STATUS",
                "status must be pending, succeeded or failed.",
                "status",
            )
        superseding = supersedes_confirmation_reference is not None
        if superseding:
            if order.status not in ("refund_pending", "refunded"):
                return self._refuse(
                    "ORDER_NOT_AWAITING_CONFIRMATION",
                    "Order %s is %s; there is no refund confirmation to supersede."
                    % (order.order_reference, order.status),
                    "order_reference",
                )
        elif order.status != "refund_pending":
            return self._refuse(
                "ORDER_NOT_AWAITING_CONFIRMATION",
                "Order %s is %s; a refund confirmation can only be recorded while it is refund_pending."
                % (order.order_reference, order.status),
                "order_reference",
            )
        request = None
        for candidate in order.refund_requests:
            if candidate.refund_request_reference == refund_request_reference:
                request = candidate
                break
        if request is None:
            return self._refuse(
                "UNKNOWN_REFUND_REQUEST",
                "Order %s has no refund request %s." % (order.order_reference, refund_request_reference),
                "refund_request_reference",
            )
        if request.status != "requested":
            return self._refuse(
                "REFUND_REQUEST_NOT_LIVE",
                "Refund request %s is %s; only a live requested request can be settled."
                % (request.refund_request_reference, request.status),
                "refund_request_reference",
            )
        try:
            amount_cents = _cents(amount_usd)
        except ValueError as exc:
            return self._refuse("INVALID_AMOUNT", "amount_usd: %s." % exc, "amount_usd")
        if amount_cents <= 0 or amount_cents != _cents(request.amount_usd):
            return self._refuse(
                "CONFIRMATION_AMOUNT_MISMATCH",
                "Confirmation amount %s USD does not equal the requested %s USD; the order stays "
                "refund_pending." % (_usd(amount_cents), _usd(_cents(request.amount_usd))),
                "amount_usd",
            )
        try:
            confirmed = _parse_instant(confirmed_at)
        except ValueError as exc:
            return self._refuse("INVALID_CONFIRMED_AT", "confirmed_at: %s." % exc, "confirmed_at")
        try:
            requested_at = _parse_instant(request.requested_at)
        except ValueError:
            requested_at = None
        if requested_at is not None and confirmed < requested_at:
            return self._refuse(
                "CONFIRMED_BEFORE_REQUEST",
                "confirmed_at %s is before the refund was requested at %s."
                % (confirmed_at, request.requested_at),
                "confirmed_at",
            )
        if confirmed > self._now_dt():
            return self._refuse(
                "CONFIRMED_AT_IN_FUTURE",
                "confirmed_at %s is after the current clock %s." % (confirmed_at, self._now()),
                "confirmed_at",
            )
        current = order.refund_confirmation
        current_ref = current.confirmation_reference if current is not None else None
        if superseding:
            if current_ref is None or supersedes_confirmation_reference != current_ref:
                return self._refuse(
                    "NOT_CURRENT_CONFIRMATION",
                    "Only the current confirmation can be superseded; the current one is %s."
                    % (current_ref if current_ref else "none"),
                    "supersedes_confirmation_reference",
                )
            if not (isinstance(correction_reason, str) and correction_reason.strip()):
                return self._refuse(
                    "CORRECTION_REASON_REQUIRED",
                    "correction_reason is required when superseding a confirmation.",
                    "correction_reason",
                )
            if confirmation_reference == current_ref:
                return self._refuse(
                    "DUPLICATE_CONFIRMATION_REFERENCE",
                    "The superseding confirmation must carry a new reference, not %s." % confirmation_reference,
                    "confirmation_reference",
                )
        else:
            for existing in order.refund_confirmations:
                if existing.confirmation_reference == confirmation_reference:
                    return self._refuse(
                        "DUPLICATE_CONFIRMATION_REFERENCE",
                        "Confirmation %s is already recorded on order %s."
                        % (confirmation_reference, order.order_reference),
                        "confirmation_reference",
                    )
        now = self._now()
        for existing in order.refund_confirmations:
            existing.is_current = False
        row = RefundConfirmation(
            confirmation_reference=confirmation_reference,
            order_reference=order.order_reference,
            refund_request_reference=request.refund_request_reference,
            status=status,
            amount_usd=_usd(amount_cents),
            confirmed_at=confirmed_at,
            recorded_at=now,
            correction_reason=correction_reason if superseding else None,
            supersedes_confirmation_reference=supersedes_confirmation_reference if superseding else None,
            is_current=True,
        )
        order.refund_confirmations.append(row)
        from_status = order.status
        if status == "succeeded" and amount_cents == _cents(request.amount_usd):
            order.status = "refunded"
        else:
            order.status = "refund_pending"
        order.refund_confirmation = RefundConfirmationSummary(
            confirmation_reference=row.confirmation_reference,
            status=row.status,
            amount_usd=row.amount_usd,
        )
        order.updated_at = now
        detail = "HouseAccounts confirmed refund %s %s for %s USD." % (
            row.confirmation_reference,
            row.status,
            _usd(amount_cents),
        )
        if superseding:
            detail = "%s Supersedes %s (%s)." % (
                detail,
                supersedes_confirmation_reference,
                correction_reason,
            )
        self._append_event(
            order.order_reference,
            order.performance_reference,
            "refund_confirmation_superseded" if superseding else "refund_confirmation_recorded",
            detail,
            from_status,
            order.status,
            now,
        )
        return {
            "order_reference": order.order_reference,
            "status": order.status,
            "refund_requests": [r.model_dump() for r in order.refund_requests],
            "refund_confirmations": [c.model_dump() for c in order.refund_confirmations],
            "refund_confirmation": order.refund_confirmation.model_dump(),
            "updated_at": order.updated_at,
        }

    @tool
    def list_refund_confirmations(
        self,
        order_reference: Optional[str] = None,
        status: Optional[Literal["pending", "succeeded", "failed"]] = None,
        confirmation_reference: Optional[str] = None,
        current_only: Optional[bool] = None,
        confirmed_from: Optional[DateTimeStr] = None,
        confirmed_to: Optional[DateTimeStr] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """Query the HouseAccounts refund confirmations recorded on the order desk, newest first.

        Args:
            order_reference: Exact TicketWindow order reference.
            status: pending, succeeded or failed.
            confirmation_reference: Exact HouseAccounts confirmation reference.
            current_only: True returns only each order's latest confirmation.
            confirmed_from: Inclusive lower bound on confirmed_at, ISO-8601 instant.
            confirmed_to: Inclusive upper bound on confirmed_at, ISO-8601 instant.
            limit: Page size, default 50, maximum 200.
            offset: Number of records to skip, default 0.

        Returns:
            total, limit, offset and results (confirmation_reference, order_reference,
            refund_request_reference, status, amount_usd, confirmed_at, recorded_at, correction_reason,
            supersedes_confirmation_reference, is_current); or an error envelope on bad input.
        """
        if limit is None:
            limit = 50
        if offset is None:
            offset = 0
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            return self._refuse("INVALID_LIMIT", "limit must be an integer of at least 1.", "limit")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            return self._refuse("INVALID_OFFSET", "offset must be an integer of 0 or more.", "offset")
        limit = min(limit, 200)
        if status is not None and status not in REFUND_CONFIRMATION_STATUSES:
            return self._refuse(
                "INVALID_CONFIRMATION_STATUS",
                "status must be one of %s." % ", ".join(REFUND_CONFIRMATION_STATUSES),
                "status",
            )
        low = high = None
        if confirmed_from is not None:
            try:
                low = _parse_instant(confirmed_from)
            except ValueError as exc:
                return self._refuse("INVALID_CONFIRMED_FROM", "confirmed_from: %s." % exc, "confirmed_from")
        if confirmed_to is not None:
            try:
                high = _parse_instant(confirmed_to)
            except ValueError as exc:
                return self._refuse("INVALID_CONFIRMED_TO", "confirmed_to: %s." % exc, "confirmed_to")
        rows = []
        for order in self.config.orders.values():
            if order_reference is not None and order.order_reference != order_reference:
                continue
            for confirmation in order.refund_confirmations:
                if status is not None and confirmation.status != status:
                    continue
                if confirmation_reference is not None and confirmation.confirmation_reference != confirmation_reference:
                    continue
                if current_only and not confirmation.is_current:
                    continue
                if low is not None or high is not None:
                    try:
                        at = _parse_instant(confirmation.confirmed_at)
                    except ValueError:
                        continue
                    if low is not None and at < low:
                        continue
                    if high is not None and at > high:
                        continue
                rows.append(confirmation)
        rows.sort(key=lambda c: (_instant_sort_key(c.recorded_at), c.confirmation_reference), reverse=True)
        total = len(rows)
        page = rows[offset: offset + limit]
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
            "results": [c.model_dump() for c in page],
        }

    @tool
    def get_campaign_attribution(self, campaign_source_code: str) -> dict:
        """Read one campaign source's attributed orders and USD aggregates for the coordinator's reconciliation.

        Carries no seats, no patron records and no CampaignDesk send reference. Voided orders are
        excluded from gross sales and succeeded refunds are subtracted in net_usd.

        Args:
            campaign_source_code: CampaignDesk source code to attribute, from list_campaign_sources.

        Returns:
            campaign_source_code, its performance_reference, orders (order_reference, total_usd,
            amount_paid_usd, refunded_usd, status, current performance_reference, local_date, local_time,
            exchange summary or null), totals (orders_attributed, gross_sales_usd, refunded_usd, net_usd,
            exchanged_count, refunded_count, open_count, refund_pending_count, voided_count) and read_at;
            or an error envelope with success false.
        """
        source = None
        if isinstance(campaign_source_code, str):
            source = self.config.campaign_sources.get(campaign_source_code)
        if source is None:
            return self._refuse(
                "UNKNOWN_CAMPAIGN_SOURCE",
                "No campaign source is recorded for code %s." % campaign_source_code,
                "campaign_source_code",
            )
        orders = [o for o in self.config.orders.values() if o.campaign_source_code == campaign_source_code]
        orders.sort(key=lambda o: (_instant_sort_key(o.placed_at), o.order_reference))
        rows = []
        gross_cents = 0
        refunded_cents = 0
        counts = {"exchanged": 0, "refunded": 0, "open": 0, "refund_pending": 0, "void": 0}
        for order in orders:
            counts[order.status] = counts.get(order.status, 0) + 1
            refunded = self._refunded_cents(order)
            refunded_cents += refunded
            if order.status != "void":
                gross_cents += _cents(order.total_usd)
            exchange_summary = None
            if order.exchange is not None:
                exchange_summary = {
                    "to_performance_reference": order.exchange.to_performance_reference,
                    "to_local_date": order.exchange.to_local_date,
                    "fee_usd": order.exchange.fee_usd,
                }
            rows.append(
                {
                    "order_reference": order.order_reference,
                    "total_usd": order.total_usd,
                    "amount_paid_usd": order.amount_paid_usd,
                    "refunded_usd": _usd(refunded),
                    "status": order.status,
                    "performance_reference": order.performance_reference,
                    "local_date": order.sold_local_date,
                    "local_time": order.sold_local_time,
                    "exchange": exchange_summary,
                }
            )
        return {
            "campaign_source_code": source.campaign_source_code,
            "performance_reference": source.performance_reference,
            "orders": rows,
            "totals": {
                "orders_attributed": len(orders),
                "gross_sales_usd": _usd(gross_cents),
                "refunded_usd": _usd(refunded_cents),
                "net_usd": _usd(gross_cents - refunded_cents),
                "exchanged_count": counts.get("exchanged", 0),
                "refunded_count": counts.get("refunded", 0),
                "open_count": counts.get("open", 0),
                "refund_pending_count": counts.get("refund_pending", 0),
                "voided_count": counts.get("void", 0),
            },
            "read_at": self._now(),
        }

    @tool
    def get_disposition_report(self, performance_reference: str) -> dict:
        """Produce the box-office notice Playbill republishes from after a move or cancellation.

        Returns the current recorded StageCalendar version with its revised local date, time and
        on-sale state, the disposition counts over the reference's affected set, a readiness flag and
        a stable notice reference. It stores nothing and reports even when not ready.

        Args:
            performance_reference: Reference being reported, from list_performances with changed_only or
                from list_orders.

        Returns:
            box_office_notice_reference (stable per reference and stage version), performance_reference,
            stage_version, production_title, space_code, local_date, local_time, schedule_status,
            on_sale_state, change_type, reason_code, change_note, counts, disposition_ready and
            reported_at. disposition_ready needs a move or cancellation with no affected order open,
            refund_pending or (after a cancellation) still exchanged; or an error envelope.
        """
        perf = self._performance(performance_reference)
        if perf is None:
            return self._refuse(
                "NOT_FOUND",
                "No performance is recorded for reference %s." % performance_reference,
                "performance_reference",
            )
        affected = self._affected_orders(performance_reference)
        counts = {"open": 0, "refund_pending": 0, "exchanged": 0, "refunded": 0, "void": 0}
        for order in affected:
            counts[order.status] = counts.get(order.status, 0) + 1
        return {
            "box_office_notice_reference": "TW-NOTICE-%s-V%d"
            % (perf.performance_reference, perf.current_stage_version),
            "performance_reference": perf.performance_reference,
            "stage_version": perf.current_stage_version,
            "production_title": perf.production_title,
            "space_code": perf.space_code,
            "local_date": perf.local_date,
            "local_time": perf.local_time,
            "schedule_status": perf.schedule_status,
            "on_sale_state": perf.on_sale_state,
            "change_type": perf.last_change_type,
            "reason_code": perf.last_change_reason_code,
            "change_note": perf.last_change_note,
            "counts": {
                "orders_total": len(affected),
                "orders_open": counts.get("open", 0),
                "orders_refund_pending": counts.get("refund_pending", 0),
                "orders_exchanged": counts.get("exchanged", 0),
                "orders_refunded": counts.get("refunded", 0),
                "orders_void": counts.get("void", 0),
                "orders_exchanged_or_refunded": counts.get("exchanged", 0) + counts.get("refunded", 0),
            },
            "disposition_ready": self._disposition_ready(performance_reference),
            "reported_at": self._now(),
        }

    # --- additional public tools are appended below ---


DATABASE_SCHEMA = [
    OrderLine,
    PerformanceVersionRecord,
    PerformanceRecord,
    CampaignSource,
    ExchangeRecord,
    RefundRequest,
    RefundConfirmationSummary,
    RefundConfirmation,
    PriorValues,
    OrderCorrection,
    OrderEvent,
    FeePolicy,
    ReasonCodes,
    ReferenceData,
    TicketOrder,
    TicketWindowState,
]

TOOL_CLASS = TicketWindow
