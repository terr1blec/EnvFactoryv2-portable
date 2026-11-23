"""OrderLedger - Fernwood Ceramics' seller order book for the Hollis Street parcel shop."""

from __future__ import annotations

import copy
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:  # pragma: no cover - tzdata is present in the harness image
    from zoneinfo import ZoneInfo

    _LOCAL_TZ = ZoneInfo("America/New_York")
except Exception:  # pragma: no cover - fixed fallback (EDT, UTC-4)
    _LOCAL_TZ = timezone(timedelta(hours=-4), "EDT")

_UTC = timezone.utc
_CONSUMING = ("live", "reversal_required")

SELLER_PROFILE: Dict[str, str] = {
    "name": "Fernwood Ceramics",
    "address": "Hollis Street, Linden Hill, Dayton, Ohio, USA",
    "currency": "USD",
    "order_reference_prefix": "FC-",
    "timezone": "America/New_York",
}

CATALOGS: Dict[str, List[str]] = {
    "sales_channel": ["website", "studio_sale", "market_stall"],
    "order_status": [
        "fulfilled",
        "partially_refunded",
        "refunded",
        "partially_replaced",
        "replaced",
        "voided",
    ],
    "financial_status": ["paid", "partially_refunded", "refunded", "voided"],
    "fulfillment_status": ["unfulfilled", "partially_fulfilled", "fulfilled"],
    "fulfillment_method": ["ship", "local_delivery", "pickup"],
    "resolution_type": ["refund", "replacement"],
    "adjustment_reason_code": [
        "damaged_in_transit",
        "short_shipped",
        "wrong_item",
        "goodwill",
    ],
    "correction_reason_code": [
        "mis_keyed_amount",
        "mis_keyed_quantity",
        "wrong_line",
        "wrong_confirmed_return",
        "wrong_order_reference",
        "wrong_date",
        "wrong_customer",
        "wrong_item",
    ],
    "reversal_reason_code": [
        "confirmed_return_voided",
        "adjustment_recorded_in_error",
        "duplicate_adjustment",
        "customer_reversed",
        "amount_corrected_by_reversal",
    ],
    "void_order_reason_code": [
        "recorded_in_error",
        "duplicate_order",
        "cancelled_before_fulfillment",
    ],
    "confirmed_return_void_reason_code": [
        "return_refused",
        "authorisation_cancelled",
        "recorded_in_error",
    ],
    "eligibility_refusal_code": [
        "unknown_order",
        "order_voided",
        "order_not_fulfilled",
        "unknown_confirmed_return",
        "confirmed_return_void",
        "order_reference_mismatch",
        "item_not_confirmed",
        "quantity_exceeds_returned",
        "quantity_exceeds_refundable",
        "amount_exceeds_line_value",
        "amount_exceeds_authorised",
        "amount_not_positive",
    ],
}

OrderStatus = Literal[
    "fulfilled",
    "partially_refunded",
    "refunded",
    "partially_replaced",
    "replaced",
    "voided",
]
FinancialStatus = Literal["paid", "partially_refunded", "refunded", "voided"]
FulfillmentStatus = Literal["unfulfilled", "partially_fulfilled", "fulfilled"]
LineStatus = Literal[
    "ordered",
    "fulfilled",
    "partially_refunded",
    "refunded",
    "partially_replaced",
    "replaced",
]
SalesChannel = Literal["website", "studio_sale", "market_stall"]
FulfillmentMethod = Literal["ship", "local_delivery", "pickup"]
ResolutionType = Literal["refund", "replacement"]
AdjustmentReasonCode = Literal[
    "damaged_in_transit", "short_shipped", "wrong_item", "goodwill"
]
CorrectionReasonCode = Literal[
    "mis_keyed_amount",
    "mis_keyed_quantity",
    "wrong_line",
    "wrong_confirmed_return",
    "wrong_order_reference",
    "wrong_date",
    "wrong_customer",
    "wrong_item",
]
ReversalReasonCode = Literal[
    "confirmed_return_voided",
    "adjustment_recorded_in_error",
    "duplicate_adjustment",
    "customer_reversed",
    "amount_corrected_by_reversal",
]
VoidOrderReason = Literal[
    "recorded_in_error", "duplicate_order", "cancelled_before_fulfillment"
]
ConfirmedReturnVoidReason = Literal[
    "return_refused", "authorisation_cancelled", "recorded_in_error"
]
AdjustmentStatus = Literal["live", "reversal_required", "reversed"]
PeerStatus = Literal["live", "void"]
EventType = Literal[
    "order_recorded",
    "order_header_corrected",
    "line_fulfillment_recorded",
    "line_corrected",
    "order_voided",
    "confirmed_return_recorded",
    "confirmed_return_corrected",
    "refund_recorded",
    "replacement_recorded",
    "adjustment_corrected",
    "adjustment_reversed",
]


class _ToolError(Exception):
    """Internal refusal carrying the public error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        body: Dict[str, object] = {"code": code, "message": message}
        if field:
            body["field"] = field
        self.payload = {"error": body}


_MONEY_RE = re.compile(r"^(?:0|[1-9][0-9]*)\.[0-9]{2}$")
_OMIT = "__omitted__"


def _parse_instant(value: object, field: str = "timestamp") -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise _ToolError(
            "invalid_timestamp", "Supply an ISO 8601 date-time string.", field
        )
    text = value.strip()
    if "T" not in text and " " not in text:
        raise _ToolError(
            "invalid_timestamp", f"'{value}' is not an ISO 8601 date-time.", field
        )
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _ToolError(
            "invalid_timestamp", f"'{value}' is not an ISO 8601 date-time.", field
        )
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_UTC)
    return parsed.astimezone(_UTC)


def _fmt_utc(moment: datetime) -> str:
    moment = moment.astimezone(_UTC)
    base = moment.strftime("%Y-%m-%dT%H:%M:%S")
    if moment.microsecond:
        base += "." + f"{moment.microsecond:06d}".rstrip("0")
    return base + "Z"


def _local_date(moment: datetime) -> str:
    return moment.astimezone(_LOCAL_TZ).strftime("%Y-%m-%d")


def _parse_date(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise _ToolError("invalid_date", f"{field} must be YYYY-MM-DD.", field)
    text = value.strip()
    try:
        parsed = datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise _ToolError("invalid_date", f"{field} must be YYYY-MM-DD.", field)
    if parsed.isoformat() != text:
        raise _ToolError("invalid_date", f"{field} must be YYYY-MM-DD.", field)
    return text


def _parse_money(value: object, field: str) -> Decimal:
    if not isinstance(value, str):
        raise _ToolError(
            "invalid_amount", f"{field} must be a USD decimal string.", field
        )
    text = value.strip()
    if not _MONEY_RE.match(text):
        raise _ToolError(
            "invalid_amount",
            f"{field} must be a non-negative amount with 2 decimal places.",
            field,
        )
    return Decimal(text)


def _money(amount: Decimal) -> str:
    return f"{amount.quantize(Decimal('0.01')):f}"


def _require_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _ToolError("invalid_argument", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise _ToolError(
            "invalid_argument", f"{field} must be at least {minimum}.", field
        )
    return value


def _require_str(value: object, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise _ToolError("invalid_argument", f"{field} must be a string.", field)
    if not allow_blank and not value.strip():
        raise _ToolError("invalid_argument", f"{field} must not be blank.", field)
    return value


def _require_choice(value: object, field: str, catalog: str) -> str:
    if not isinstance(value, str) or value not in CATALOGS[catalog]:
        raise _ToolError(
            "invalid_argument",
            f"{field} must be one of: {', '.join(CATALOGS[catalog])}.",
            field,
        )
    return value


class RevisionEntry(BaseModel):
    revision: int
    correction_reason_code: str
    changed_fields: Dict[str, Optional[str]] = Field(default_factory=dict)
    corrected_at_utc: str
    corrected_by: str = "order_book_clerk"
    correction_note: Optional[str] = None


class CorrectionEntry(BaseModel):
    correction_reference: str
    correction_reason_code: str
    changed_fields: Dict[str, Optional[str]] = Field(default_factory=dict)
    corrected_at_utc: str
    corrected_by: str = "order_book_clerk"
    correction_note: Optional[str] = None


class ReversalBlock(BaseModel):
    reversal_reference: str
    reversal_reason_code: str
    reversal_note: Optional[str] = None
    reversed_at_utc: str
    quantity_released: int
    amount_released_usd: str


class ConfirmedItem(BaseModel):
    item_description: str
    quantity: int = Field(ge=1, description="Confirmed units of this item.")
    condition_code: str = Field(description="Condition code carried verbatim from the returns counter.")


class OrderLine(BaseModel):
    order_reference: str
    line_number: int
    sku: str
    description: str
    quantity: int
    unit_price_usd: str
    line_total_usd: str
    fulfilled_quantity: int = 0
    refunded_quantity: int = 0
    replaced_quantity: int = 0
    refundable_quantity: int = 0
    line_status: LineStatus = "ordered"
    fulfillment_method: Optional[FulfillmentMethod] = None
    fulfilled_local_date: Optional[str] = None
    revision: int = 1
    corrections: List[CorrectionEntry] = Field(default_factory=list)


class SellerOrder(BaseModel):
    order_reference: str
    placed_at_utc: str
    placed_local_date: str
    sales_channel: SalesChannel
    customer_name: str
    customer_email: Optional[str] = None
    ship_to_line1: str
    ship_to_city: str
    ship_to_state: str
    ship_to_postal_code: str
    ship_to_country: str = "US"
    currency: Literal["USD"] = "USD"
    subtotal_usd: str
    shipping_usd: str
    tax_usd: str
    total_usd: str
    amount_paid_usd: str
    refunded_usd: str = "0.00"
    financial_status: FinancialStatus = "paid"
    fulfillment_status: FulfillmentStatus = "unfulfilled"
    order_status: OrderStatus = "fulfilled"
    has_reversal_required: bool = False
    note: Optional[str] = None
    revision: int = 1
    created_at_utc: str
    updated_at_utc: str
    header_revisions: List[RevisionEntry] = Field(default_factory=list)
    void_reason_code: Optional[VoidOrderReason] = None
    voided_at_utc: Optional[str] = None


class ConfirmedReturnRecord(BaseModel):
    confirmed_return_reference: str
    return_case_reference: str
    return_authorisation_reference: str
    shipment_reference: str
    order_reference: str
    confirmed_local_date: str
    confirmed_at_utc: str
    confirmed_items: List[ConfirmedItem] = Field(default_factory=list)
    authorised_amount_usd: str
    peer_status: PeerStatus = "live"
    void_reason_code: Optional[ConfirmedReturnVoidReason] = None
    voided_at_utc: Optional[str] = None
    revision: int = 1
    recorded_at_utc: str
    revisions: List[RevisionEntry] = Field(default_factory=list)


class ReturnAdjustment(BaseModel):
    adjustment_reference: str
    order_reference: str
    line_number: int
    confirmed_return_reference: str
    confirmed_item_description: str
    resolution_type: ResolutionType
    quantity: int
    amount_usd: str
    reason_code: AdjustmentReasonCode
    adjustment_note: Optional[str] = None
    recorded_local_date: str
    recorded_at_utc: str
    status: AdjustmentStatus = "live"
    revision: int = 1
    corrections: List[CorrectionEntry] = Field(default_factory=list)
    reversal: Optional[ReversalBlock] = None


class OrderEvent(BaseModel):
    event_id: str
    event_type: EventType
    occurred_at_utc: str
    order_reference: str
    subject_reference: Optional[str] = None
    detail: Dict[str, Optional[Union[str, int, bool]]] = Field(default_factory=dict)


def _opening_orders() -> Dict[str, SellerOrder]:
    order = SellerOrder(
        order_reference="FC-2291",
        placed_at_utc="2026-07-17T15:20:00Z",
        placed_local_date="2026-07-17",
        sales_channel="website",
        customer_name="Dana Whitfield",
        customer_email="dana.whitfield@example.com",
        ship_to_line1="2187 Bryden Road",
        ship_to_city="Columbus",
        ship_to_state="OH",
        ship_to_postal_code="43205",
        ship_to_country="US",
        currency="USD",
        subtotal_usd="84.00",
        shipping_usd="12.00",
        tax_usd="0.00",
        total_usd="96.00",
        amount_paid_usd="96.00",
        refunded_usd="0.00",
        financial_status="paid",
        fulfillment_status="fulfilled",
        order_status="fulfilled",
        has_reversal_required=False,
        note=None,
        revision=1,
        created_at_utc="2026-07-17T15:21:00Z",
        updated_at_utc="2026-07-19T13:05:00Z",
    )
    return {"FC-2291": order}


def _opening_lines() -> Dict[str, OrderLine]:
    line = OrderLine(
        order_reference="FC-2291",
        line_number=1,
        sku="FC-MUGSET6",
        description="Six-piece stoneware mug set",
        quantity=1,
        unit_price_usd="84.00",
        line_total_usd="84.00",
        fulfilled_quantity=1,
        refunded_quantity=0,
        replaced_quantity=0,
        refundable_quantity=1,
        line_status="fulfilled",
        fulfillment_method="ship",
        fulfilled_local_date="2026-07-19",
        revision=1,
    )
    return {"FC-2291#1": line}


def _opening_events() -> Dict[str, OrderEvent]:
    first = OrderEvent(
        event_id="EVT-0001",
        event_type="order_recorded",
        occurred_at_utc="2026-07-17T15:21:00Z",
        order_reference="FC-2291",
        subject_reference=None,
        detail={"order_status": "fulfilled", "total_usd": "96.00"},
    )
    second = OrderEvent(
        event_id="EVT-0002",
        event_type="line_fulfillment_recorded",
        occurred_at_utc="2026-07-19T13:05:00Z",
        order_reference="FC-2291",
        subject_reference="line 1",
        detail={
            "fulfilled_quantity": 1,
            "fulfillment_method": "ship",
            "fulfilled_local_date": "2026-07-19",
        },
    )
    return {"EVT-0001": first, "EVT-0002": second}


class OrderLedgerState(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    orders: Dict[str, SellerOrder] = Field(default_factory=_opening_orders)
    lines: Dict[str, OrderLine] = Field(default_factory=_opening_lines)
    confirmed_returns: Dict[str, ConfirmedReturnRecord] = Field(default_factory=dict)
    adjustments: Dict[str, ReturnAdjustment] = Field(default_factory=dict)
    events: Dict[str, OrderEvent] = Field(default_factory=_opening_events)
    order_seq: int = 2291
    adjustment_seq: int = 0
    event_seq: int = 2
    correction_seq: int = 0
    reversal_seq: int = 0


DATABASE_SCHEMA = [
    RevisionEntry,
    CorrectionEntry,
    ReversalBlock,
    ConfirmedItem,
    OrderLine,
    SellerOrder,
    ConfirmedReturnRecord,
    ReturnAdjustment,
    OrderEvent,
    OrderLedgerState,
]

AUTHORING_POLICY = {
    "seed": ["/orders", "/lines", "/confirmed_returns", "/adjustments", "/events"],
    "advance": ["/confirmed_returns", "/events"],
    "protected": [
        "/orders/*/order_reference",
        "/lines/*/order_reference",
        "/confirmed_returns/*/confirmed_return_reference",
        "/adjustments/*/adjustment_reference",
        "/events/*/event_id",
    ],
    "collections": {
        "/orders": {
            "key": "order_reference",
            "counter": "/order_seq",
            "counter_prefix": "FC-",
            "counter_offset": 0,
        },
        "/confirmed_returns": {"key": "confirmed_return_reference"},
        "/adjustments": {
            "key": "adjustment_reference",
            "counter": "/adjustment_seq",
            "counter_prefix": "ADJ-",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_id",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the WorldAuthor must not break with Seed or Advance edits."""
    orders = after.get("orders") or {}
    lines = after.get("lines") or {}
    returns = after.get("confirmed_returns") or {}
    adjustments = after.get("adjustments") or {}

    for ref, order in orders.items():
        if order.get("order_reference") != ref:
            raise ValueError(
                f"Order {ref}: field order_reference must be '{ref}' "
                f"(found '{order.get('order_reference')}')."
            )
        if order.get("ship_to_country") != "US":
            raise ValueError(
                f"Order {ref}: field ship_to_country must be 'US' "
                f"(found '{order.get('ship_to_country')}')."
            )
        rows = [row for row in lines.values() if row.get("order_reference") == ref]
        subtotal = Decimal("0.00")
        for row in rows:
            try:
                unit = Decimal(row.get("unit_price_usd", "0"))
                total = Decimal(row.get("line_total_usd", "0"))
                qty = int(row.get("quantity", 0))
                fulfilled = int(row.get("fulfilled_quantity", 0))
            except Exception:
                raise ValueError(
                    f"Order {ref} line {row.get('line_number')}: "
                    "field line_total_usd/unit_price_usd/quantity must be numeric."
                )
            if qty < 1:
                raise ValueError(
                    f"Order {ref} line {row.get('line_number')}: "
                    f"field quantity must be a positive integer (found {qty})."
                )
            if fulfilled > qty:
                raise ValueError(
                    f"Order {ref} line {row.get('line_number')}: "
                    f"field fulfilled_quantity must not exceed quantity {qty} "
                    f"(found {fulfilled})."
                )
            if total != unit * qty:
                raise ValueError(
                    f"Order {ref} line {row.get('line_number')}: "
                    f"field line_total_usd must equal unit_price_usd x quantity = "
                    f"{unit * qty} (found {total})."
                )
            subtotal += total
        if Decimal(order.get("subtotal_usd", "0")) != subtotal:
            raise ValueError(
                f"Order {ref}: field subtotal_usd must equal the sum of line totals "
                f"{subtotal} (found {order.get('subtotal_usd')})."
            )
        expected_total = (
            subtotal
            + Decimal(order.get("shipping_usd", "0"))
            + Decimal(order.get("tax_usd", "0"))
        )
        if Decimal(order.get("total_usd", "0")) != expected_total:
            raise ValueError(
                f"Order {ref}: field total_usd must equal subtotal + shipping + tax = "
                f"{expected_total} (found {order.get('total_usd')})."
            )

    for ref, record in returns.items():
        if record.get("confirmed_return_reference") != ref:
            raise ValueError(
                f"Confirmed return {ref}: field confirmed_return_reference must be "
                f"'{ref}' (found '{record.get('confirmed_return_reference')}')."
            )
        if record.get("order_reference") not in orders:
            raise ValueError(
                f"Confirmed return {ref}: field order_reference must name an order in "
                f"this book (found '{record.get('order_reference')}')."
            )
        if record.get("peer_status") not in ("live", "void"):
            raise ValueError(
                f"Confirmed return {ref}: field peer_status must be 'live' or 'void' "
                f"(found '{record.get('peer_status')}')."
            )

    consumed_items: Dict[tuple, int] = {}
    consumed_amount: Dict[str, Decimal] = {}
    for ref, adj in adjustments.items():
        if adj.get("adjustment_reference") != ref:
            raise ValueError(
                f"Adjustment {ref}: field adjustment_reference must be '{ref}'."
            )
        if adj.get("order_reference") not in orders:
            raise ValueError(
                f"Adjustment {ref}: field order_reference must name an order in this book "
                f"(found '{adj.get('order_reference')}')."
            )
        record = returns.get(adj.get("confirmed_return_reference"))
        if record is None:
            raise ValueError(
                f"Adjustment {ref}: field confirmed_return_reference must name a "
                f"mirrored confirmed return (found "
                f"'{adj.get('confirmed_return_reference')}')."
            )
        if adj.get("status") not in _CONSUMING:
            continue
        key = (adj.get("confirmed_return_reference"), adj.get("confirmed_item_description"))
        consumed_items[key] = consumed_items.get(key, 0) + int(adj.get("quantity", 0))
        if adj.get("resolution_type") == "refund":
            consumed_amount[adj.get("confirmed_return_reference")] = consumed_amount.get(
                adj.get("confirmed_return_reference"), Decimal("0.00")
            ) + Decimal(adj.get("amount_usd", "0"))
        line_key = f"{adj.get('order_reference')}#{adj.get('line_number')}"
        if line_key not in lines:
            raise ValueError(
                f"Adjustment {ref}: field line_number must name a line of order "
                f"{adj.get('order_reference')} (found {adj.get('line_number')})."
            )
    for ref, record in returns.items():
        confirmed = {
            item.get("item_description"): int(item.get("quantity", 0))
            for item in record.get("confirmed_items") or []
        }
        for (return_ref, description), qty in consumed_items.items():
            if return_ref != ref:
                continue
            allowed = confirmed.get(description, 0)
            if qty > allowed:
                raise ValueError(
                    f"Confirmed return {ref}: field confirmed_items quantity for "
                    f"'{description}' must be at least the {qty} consumed by live "
                    f"adjustments (found {allowed})."
                )
        amount = consumed_amount.get(ref, Decimal("0.00"))
        if amount > Decimal(record.get("authorised_amount_usd", "0")):
            raise ValueError(
                f"Confirmed return {ref}: field authorised_amount_usd must be at least "
                f"the {amount} refunded by live adjustments "
                f"(found {record.get('authorised_amount_usd')})."
            )


class OrderLedger:
    """Fernwood Ceramics' seller order book."""

    def __init__(self, config: dict):
        self.config = OrderLedgerState(**config)

    # ------------------------------------------------------------------ clock
    def _now(self) -> datetime:
        return _parse_instant(self.config.current_time, "current_time")

    def _now_iso(self) -> str:
        return _fmt_utc(self._now())

    def _today(self) -> str:
        return _local_date(self._now())

    # ---------------------------------------------------------------- lookups
    def _require_order(self, order_reference: object) -> SellerOrder:
        if not isinstance(order_reference, str) or order_reference not in self.config.orders:
            raise _ToolError(
                "unknown_order",
                f"No order {order_reference} exists in this order book.",
                "order_reference",
            )
        return self.config.orders[order_reference]

    def _lines_for(self, order_reference: str) -> List[OrderLine]:
        rows = [
            row
            for row in self.config.lines.values()
            if row.order_reference == order_reference
        ]
        return sorted(rows, key=lambda row: row.line_number)

    def _require_line(self, order_reference: str, line_number: object) -> OrderLine:
        number = _require_int(line_number, "line_number", 1)
        row = self.config.lines.get(f"{order_reference}#{number}")
        if row is None:
            raise _ToolError(
                "unknown_line",
                f"Order {order_reference} has no line {number}.",
                "line_number",
            )
        return row

    def _adjustments_for(self, order_reference: str) -> List[ReturnAdjustment]:
        rows = [
            row
            for row in self.config.adjustments.values()
            if row.order_reference == order_reference
        ]
        return sorted(rows, key=lambda row: row.adjustment_reference)

    def _require_confirmed_return(self, reference: object) -> ConfirmedReturnRecord:
        if not isinstance(reference, str) or reference not in self.config.confirmed_returns:
            raise _ToolError(
                "unknown_confirmed_return",
                f"No confirmed return {reference} is mirrored in this order book.",
                "confirmed_return_reference",
            )
        return self.config.confirmed_returns[reference]

    def _require_adjustment(self, reference: object) -> ReturnAdjustment:
        if not isinstance(reference, str) or reference not in self.config.adjustments:
            raise _ToolError(
                "unknown_adjustment",
                f"No adjustment {reference} exists in this order book.",
                "adjustment_reference",
            )
        return self.config.adjustments[reference]

    # --------------------------------------------------------------- counters
    @staticmethod
    def _max_suffix(values: List[str], prefix: str) -> int:
        best = 0
        for value in values:
            if value.startswith(prefix) and value[len(prefix):].isdigit():
                best = max(best, int(value[len(prefix):]))
        return best

    def _next_order_reference(self) -> str:
        taken = list(self.config.orders.keys())
        number = max([self.config.order_seq, self._max_suffix(taken, "FC-")]) + 1
        while f"FC-{number:04d}" in self.config.orders:
            number += 1
        self.config.order_seq = number
        return f"FC-{number:04d}"

    def _next_adjustment_reference(self) -> str:
        taken = list(self.config.adjustments.keys())
        number = max([self.config.adjustment_seq, self._max_suffix(taken, "ADJ-")]) + 1
        while f"ADJ-{number:04d}" in self.config.adjustments:
            number += 1
        self.config.adjustment_seq = number
        return f"ADJ-{number:04d}"

    def _next_event_id(self) -> str:
        taken = list(self.config.events.keys())
        number = max([self.config.event_seq, self._max_suffix(taken, "EVT-")]) + 1
        while f"EVT-{number:04d}" in self.config.events:
            number += 1
        self.config.event_seq = number
        return f"EVT-{number:04d}"

    def _next_correction_reference(self) -> str:
        self.config.correction_seq += 1
        return f"COR-{self.config.correction_seq:04d}"

    def _next_reversal_reference(self) -> str:
        self.config.reversal_seq += 1
        return f"REV-{self.config.reversal_seq:04d}"

    # ------------------------------------------------------------ derivation
    def _consumption(self, confirmed_return_reference: str):
        quantities: Dict[str, int] = {}
        amount = Decimal("0.00")
        for adj in self.config.adjustments.values():
            if adj.confirmed_return_reference != confirmed_return_reference:
                continue
            if adj.status not in _CONSUMING:
                continue
            key = adj.confirmed_item_description
            quantities[key] = quantities.get(key, 0) + adj.quantity
            if adj.resolution_type == "refund":
                amount += Decimal(adj.amount_usd)
        return quantities, amount

    def _derive(
        self,
        order: SellerOrder,
        lines: List[OrderLine],
        adjustments: List[ReturnAdjustment],
    ) -> Dict[str, object]:
        refunded_total = Decimal("0.00")
        active_refund = False
        active_replacement = False
        refunded_units_total = 0
        replaced_units_total = 0
        line_state: Dict[int, Dict[str, object]] = {}
        for line in lines:
            refunded_units = sum(
                adj.quantity
                for adj in adjustments
                if adj.status in _CONSUMING
                and adj.resolution_type == "refund"
                and adj.line_number == line.line_number
            )
            replaced_units = sum(
                adj.quantity
                for adj in adjustments
                if adj.status in _CONSUMING
                and adj.resolution_type == "replacement"
                and adj.line_number == line.line_number
            )
            refundable = line.fulfilled_quantity - refunded_units - replaced_units
            if refundable < 0:
                refundable = 0
            if refunded_units >= line.quantity:
                status = "refunded"
            elif replaced_units >= line.quantity:
                status = "replaced"
            elif refunded_units > 0:
                status = "partially_refunded"
            elif replaced_units > 0:
                status = "partially_replaced"
            elif line.fulfilled_quantity >= line.quantity:
                status = "fulfilled"
            else:
                status = "ordered"
            line_state[line.line_number] = {
                "refunded_quantity": refunded_units,
                "replaced_quantity": replaced_units,
                "refundable_quantity": refundable,
                "line_status": status,
            }
            refunded_units_total += refunded_units
            replaced_units_total += replaced_units
        for adj in adjustments:
            if adj.status not in _CONSUMING:
                continue
            if adj.resolution_type == "refund":
                active_refund = True
                refunded_total += Decimal(adj.amount_usd)
            else:
                active_replacement = True

        voided = order.void_reason_code is not None
        subtotal = Decimal(order.subtotal_usd)
        ordered_units = sum(line.quantity for line in lines)
        if voided:
            order_status = "voided"
        elif not active_refund and not active_replacement:
            order_status = "fulfilled"
        elif refunded_total == subtotal and not active_replacement:
            order_status = "refunded"
        elif replaced_units_total >= ordered_units and not active_refund:
            order_status = "replaced"
        elif active_refund:
            order_status = "partially_refunded"
        else:
            order_status = "partially_replaced"

        if voided:
            financial = "voided"
        elif refunded_total > 0 and refunded_total == subtotal:
            financial = "refunded"
        elif refunded_total > 0:
            financial = "partially_refunded"
        else:
            financial = "paid"

        if not lines:
            fulfillment = "unfulfilled"
        elif all(line.fulfilled_quantity >= line.quantity for line in lines):
            fulfillment = "fulfilled"
        elif any(line.fulfilled_quantity > 0 for line in lines):
            fulfillment = "partially_fulfilled"
        else:
            fulfillment = "unfulfilled"

        return {
            "refunded_usd": _money(refunded_total),
            "financial_status": financial,
            "fulfillment_status": fulfillment,
            "order_status": order_status,
            "has_reversal_required": any(
                adj.status == "reversal_required" for adj in adjustments
            ),
            "line_state": line_state,
        }

    def _sync(self, order_reference: str) -> Dict[str, object]:
        order = self.config.orders[order_reference]
        lines = self._lines_for(order_reference)
        adjustments = self._adjustments_for(order_reference)
        derived = self._derive(order, lines, adjustments)
        order.refunded_usd = derived["refunded_usd"]
        order.financial_status = derived["financial_status"]
        order.fulfillment_status = derived["fulfillment_status"]
        order.order_status = derived["order_status"]
        order.has_reversal_required = derived["has_reversal_required"]
        for line in lines:
            state = derived["line_state"][line.line_number]
            line.refunded_quantity = state["refunded_quantity"]
            line.replaced_quantity = state["replaced_quantity"]
            line.refundable_quantity = state["refundable_quantity"]
            line.line_status = state["line_status"]
        return derived

    def _append_event(
        self,
        event_type: str,
        order_reference: str,
        subject_reference: Optional[str],
        detail: Dict[str, Optional[Union[str, int, bool]]],
    ) -> str:
        event_id = self._next_event_id()
        self.config.events[event_id] = OrderEvent(
            event_id=event_id,
            event_type=event_type,
            occurred_at_utc=self._now_iso(),
            order_reference=order_reference,
            subject_reference=subject_reference,
            detail=detail,
        )
        return event_id

    def _txn(self, action):
        saved = self.config
        self.config = copy.deepcopy(saved)
        try:
            result = action()
            OrderLedgerState(**self.config.model_dump())
        except _ToolError as exc:
            self.config = saved
            return exc.payload
        except Exception as exc:  # pragma: no cover - defensive
            self.config = saved
            return {"error": {"code": "invalid_request", "message": str(exc)}}
        return result

    # ------------------------------------------------------------ serializers
    def _line_public(self, line: OrderLine, state: Dict[str, object]) -> dict:
        return {
            "line_number": line.line_number,
            "sku": line.sku,
            "description": line.description,
            "quantity": line.quantity,
            "unit_price_usd": line.unit_price_usd,
            "line_total_usd": line.line_total_usd,
            "fulfilled_quantity": line.fulfilled_quantity,
            "refunded_quantity": state["refunded_quantity"],
            "replaced_quantity": state["replaced_quantity"],
            "refundable_quantity": state["refundable_quantity"],
            "line_status": state["line_status"],
            "fulfillment_method": line.fulfillment_method,
            "fulfilled_local_date": line.fulfilled_local_date,
            "revision": line.revision,
            "corrections": [entry.model_dump() for entry in line.corrections],
        }

    def _order_header(self, order: SellerOrder, derived: Dict[str, object]) -> dict:
        return {
            "order_reference": order.order_reference,
            "placed_at_utc": order.placed_at_utc,
            "placed_local_date": order.placed_local_date,
            "sales_channel": order.sales_channel,
            "customer_name": order.customer_name,
            "customer_email": order.customer_email,
            "ship_to_line1": order.ship_to_line1,
            "ship_to_city": order.ship_to_city,
            "ship_to_state": order.ship_to_state,
            "ship_to_postal_code": order.ship_to_postal_code,
            "ship_to_country": order.ship_to_country,
            "currency": order.currency,
            "subtotal_usd": order.subtotal_usd,
            "shipping_usd": order.shipping_usd,
            "tax_usd": order.tax_usd,
            "total_usd": order.total_usd,
            "amount_paid_usd": order.amount_paid_usd,
            "refunded_usd": derived["refunded_usd"],
            "financial_status": derived["financial_status"],
            "fulfillment_status": derived["fulfillment_status"],
            "order_status": derived["order_status"],
            "has_reversal_required": derived["has_reversal_required"],
            "note": order.note,
            "revision": order.revision,
            "created_at_utc": order.created_at_utc,
            "updated_at_utc": order.updated_at_utc,
            "header_revisions": [entry.model_dump() for entry in order.header_revisions],
            "void_reason_code": order.void_reason_code,
            "voided_at_utc": order.voided_at_utc,
        }

    def _order_snapshot(self, order: SellerOrder) -> dict:
        derived = self._derive(
            order,
            self._lines_for(order.order_reference),
            self._adjustments_for(order.order_reference),
        )
        state = derived["line_state"]
        return {
            "order_reference": order.order_reference,
            "subtotal_usd": order.subtotal_usd,
            "total_usd": order.total_usd,
            "amount_paid_usd": order.amount_paid_usd,
            "refunded_usd": derived["refunded_usd"],
            "financial_status": derived["financial_status"],
            "fulfillment_status": derived["fulfillment_status"],
            "order_status": derived["order_status"],
            "has_reversal_required": derived["has_reversal_required"],
            "revision": order.revision,
            "updated_at_utc": order.updated_at_utc,
            "void_reason_code": order.void_reason_code,
            "voided_at_utc": order.voided_at_utc,
            "lines": [
                {
                    "line_number": line.line_number,
                    "sku": line.sku,
                    "description": line.description,
                    "quantity": line.quantity,
                    "unit_price_usd": line.unit_price_usd,
                    "line_total_usd": line.line_total_usd,
                    "fulfilled_quantity": line.fulfilled_quantity,
                    "refunded_quantity": state[line.line_number]["refunded_quantity"],
                    "replaced_quantity": state[line.line_number]["replaced_quantity"],
                    "refundable_quantity": state[line.line_number]["refundable_quantity"],
                    "line_status": state[line.line_number]["line_status"],
                }
                for line in self._lines_for(order.order_reference)
            ],
        }

    def _order_full(self, order: SellerOrder) -> dict:
        lines = self._lines_for(order.order_reference)
        adjustments = self._adjustments_for(order.order_reference)
        derived = self._derive(order, lines, adjustments)
        state = derived["line_state"]
        cited = []
        seen: List[str] = []
        for adj in adjustments:
            if adj.confirmed_return_reference in seen:
                continue
            seen.append(adj.confirmed_return_reference)
            record = self.config.confirmed_returns.get(adj.confirmed_return_reference)
            cited.append(
                {
                    "confirmed_return_reference": adj.confirmed_return_reference,
                    "peer_status": record.peer_status if record else None,
                    "confirmed_local_date": record.confirmed_local_date if record else None,
                    "order_reference": record.order_reference if record else None,
                }
            )
        body = self._order_header(order, derived)
        body["lines"] = [self._line_public(line, state[line.line_number]) for line in lines]
        body["adjustments"] = [adj.model_dump() for adj in adjustments]
        body["confirmed_returns_cited"] = cited
        return {"order": body}

    def _confirmed_return_public(self, record: ConfirmedReturnRecord) -> dict:
        quantities, amount = self._consumption(record.confirmed_return_reference)
        items = []
        for item in record.confirmed_items:
            consumed = quantities.get(item.item_description, 0)
            items.append(
                {
                    "item_description": item.item_description,
                    "quantity": item.quantity,
                    "condition_code": item.condition_code,
                    "consumed_quantity": consumed,
                    "remaining_quantity": max(0, item.quantity - consumed),
                }
            )
        authorised = Decimal(record.authorised_amount_usd)
        remaining = authorised - amount
        if remaining < 0:
            remaining = Decimal("0.00")
        citing = [
            {
                "adjustment_reference": adj.adjustment_reference,
                "resolution_type": adj.resolution_type,
                "quantity": adj.quantity,
                "amount_usd": adj.amount_usd,
                "status": adj.status,
            }
            for adj in sorted(
                self.config.adjustments.values(),
                key=lambda row: row.adjustment_reference,
            )
            if adj.confirmed_return_reference == record.confirmed_return_reference
        ]
        return {
            "confirmed_return_reference": record.confirmed_return_reference,
            "return_case_reference": record.return_case_reference,
            "return_authorisation_reference": record.return_authorisation_reference,
            "shipment_reference": record.shipment_reference,
            "order_reference": record.order_reference,
            "confirmed_local_date": record.confirmed_local_date,
            "confirmed_at_utc": record.confirmed_at_utc,
            "confirmed_items": items,
            "authorised_amount_usd": record.authorised_amount_usd,
            "consumed_amount_usd": _money(amount),
            "remaining_authorised_amount_usd": _money(remaining),
            "peer_status": record.peer_status,
            "void_reason_code": record.void_reason_code,
            "voided_at_utc": record.voided_at_utc,
            "revision": record.revision,
            "recorded_at_utc": record.recorded_at_utc,
            "citing_adjustments": citing,
            "revisions": [entry.model_dump() for entry in record.revisions],
        }

    # ------------------------------------------------------------- paginate
    @staticmethod
    def _paginate(rows: List[dict], page: object, page_size: object):
        page_no = _require_int(page, "page", 1)
        size = _require_int(page_size, "page_size", 1)
        if size > 100:
            raise _ToolError(
                "invalid_filter", "page_size must be between 1 and 100.", "page_size"
            )
        total = len(rows)
        total_pages = (total + size - 1) // size if total else 1
        start = (page_no - 1) * size
        return rows[start:start + size], {
            "page": page_no,
            "page_size": size,
            "total": total,
            "total_pages": total_pages,
        }

    # ---------------------------------------------------------------- reads
    @tool
    def get_reference_data(self) -> dict:
        """Return the seller profile, every closed catalog and the current clock.

        Call this before any coded write to pick valid sales channels, statuses,
        fulfillment methods, resolution types, reason codes and void codes, and to
        learn the current America/New_York local date used by the not-in-the-future
        checks.

        Returns:
            An object with seller_profile (Fernwood Ceramics, USD, order-reference
            prefix FC-, timezone), catalogs keyed by catalog name, current_local_date
            (YYYY-MM-DD) and current_time_utc (ISO 8601 instant).
        """
        return {
            "seller_profile": dict(SELLER_PROFILE),
            "catalogs": {name: list(values) for name, values in CATALOGS.items()},
            "current_local_date": self._today(),
            "current_time_utc": self._now_iso(),
        }

    @tool
    def list_orders(
        self,
        order_reference: Optional[str] = None,
        customer_name: Optional[str] = None,
        order_status: Optional[str] = None,
        financial_status: Optional[str] = None,
        fulfillment_status: Optional[str] = None,
        placed_from: Optional[str] = None,
        placed_to: Optional[str] = None,
        has_live_adjustment: Optional[bool] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Search the order book and return a page of order summaries.

        All filters are optional and combine with AND. order_reference matches the
        exact reference or any case-insensitive fragment; customer_name matches a
        case-insensitive substring of the customer name; placed_from and placed_to
        are inclusive America/New_York placed dates in YYYY-MM-DD form.

        Args:
            order_reference: Exact reference such as FC-2291, or a fragment such as 2291.
            customer_name: Case-insensitive customer-name substring.
            order_status: fulfilled, partially_refunded, refunded, partially_replaced, replaced or voided.
            financial_status: paid, partially_refunded, refunded or voided.
            fulfillment_status: unfulfilled, partially_fulfilled or fulfilled.
            placed_from: Inclusive earliest placed local date, YYYY-MM-DD.
            placed_to: Inclusive latest placed local date, YYYY-MM-DD.
            has_live_adjustment: true keeps orders with a live or reversal_required adjustment; false keeps those with none.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-100, default 20.

        Returns:
            data (order summaries with statuses, refunded_usd and live_adjustment_count)
            plus pagination {page, page_size, total, total_pages}; an empty page is normal.
        """
        try:
            if order_status is not None and order_status not in CATALOGS["order_status"]:
                raise _ToolError(
                    "invalid_filter",
                    "order_status must be one of: "
                    + ", ".join(CATALOGS["order_status"])
                    + ".",
                    "order_status",
                )
            if financial_status is not None and financial_status not in CATALOGS["financial_status"]:
                raise _ToolError(
                    "invalid_filter",
                    "financial_status must be one of: "
                    + ", ".join(CATALOGS["financial_status"])
                    + ".",
                    "financial_status",
                )
            if fulfillment_status is not None and fulfillment_status not in CATALOGS["fulfillment_status"]:
                raise _ToolError(
                    "invalid_filter",
                    "fulfillment_status must be one of: "
                    + ", ".join(CATALOGS["fulfillment_status"])
                    + ".",
                    "fulfillment_status",
                )
            from_date = None if placed_from is None else _parse_date(placed_from, "placed_from")
            to_date = None if placed_to is None else _parse_date(placed_to, "placed_to")
            if from_date and to_date and from_date > to_date:
                raise _ToolError(
                    "invalid_filter",
                    "placed_from must be on or before placed_to.",
                    "placed_from",
                )
            if has_live_adjustment is not None and not isinstance(has_live_adjustment, bool):
                raise _ToolError(
                    "invalid_filter",
                    "has_live_adjustment must be a boolean.",
                    "has_live_adjustment",
                )
            if order_reference is not None and not isinstance(order_reference, str):
                raise _ToolError(
                    "invalid_filter", "order_reference must be a string.", "order_reference"
                )
            if customer_name is not None and not isinstance(customer_name, str):
                raise _ToolError(
                    "invalid_filter", "customer_name must be a string.", "customer_name"
                )

            rows: List[dict] = []
            orders = sorted(
                self.config.orders.values(),
                key=lambda row: (row.placed_at_utc, row.order_reference),
                reverse=True,
            )
            for order in orders:
                adjustments = self._adjustments_for(order.order_reference)
                live = [adj for adj in adjustments if adj.status in _CONSUMING]
                derived = self._derive(
                    order, self._lines_for(order.order_reference), adjustments
                )
                if order_reference is not None:
                    needle = order_reference.strip().lower()
                    if needle and needle not in order.order_reference.lower():
                        continue
                if customer_name is not None:
                    if customer_name.strip().lower() not in order.customer_name.lower():
                        continue
                if order_status is not None and derived["order_status"] != order_status:
                    continue
                if financial_status is not None and derived["financial_status"] != financial_status:
                    continue
                if fulfillment_status is not None and derived["fulfillment_status"] != fulfillment_status:
                    continue
                if from_date and order.placed_local_date < from_date:
                    continue
                if to_date and order.placed_local_date > to_date:
                    continue
                if has_live_adjustment is not None and bool(live) != has_live_adjustment:
                    continue
                rows.append(
                    {
                        "order_reference": order.order_reference,
                        "placed_local_date": order.placed_local_date,
                        "customer_name": order.customer_name,
                        "ship_to_city": order.ship_to_city,
                        "ship_to_state": order.ship_to_state,
                        "total_usd": order.total_usd,
                        "refunded_usd": derived["refunded_usd"],
                        "financial_status": derived["financial_status"],
                        "fulfillment_status": derived["fulfillment_status"],
                        "order_status": derived["order_status"],
                        "has_reversal_required": derived["has_reversal_required"],
                        "live_adjustment_count": len(live),
                    }
                )
            page_rows, pagination = self._paginate(rows, page, page_size)
            return {"data": page_rows, "pagination": pagination}
        except _ToolError as exc:
            return exc.payload

    @tool
    def get_order(self, order_reference: str) -> dict:
        """Read one order in full: header, lines, adjustments and derived totals.

        Args:
            order_reference: Exact seller order reference such as FC-2291, as listed by
                list_orders or minted by record_order.

        Returns:
            order with the header fields and derived refunded_usd, financial_status,
            fulfillment_status, order_status and has_reversal_required, every line with
            ordered/fulfilled/refunded/replaced/refundable quantities and line_status,
            every adjustment including reversed ones with its corrections and reversal,
            the header revision history, and confirmed_returns_cited with their standing.
        """
        try:
            order = self._require_order(order_reference)
            return self._order_full(order)
        except _ToolError as exc:
            return exc.payload



    # --------------------------------------------------------------- writes
    @tool
    def record_order(
        self,
        customer_name: str,
        ship_to_line1: str,
        ship_to_city: str,
        ship_to_state: str,
        ship_to_postal_code: str,
        ship_to_country: str,
        placed_at_utc: str,
        sales_channel: str,
        shipping_usd: str,
        lines: List[Dict[str, object]],
        customer_email: Optional[str] = None,
        tax_usd: str = "0.00",
        note: Optional[str] = None,
    ) -> dict:
        """Register a new storefront order and mint its FC-#### order reference.

        The order is stored paid and unfulfilled; line totals, subtotal, total_usd and
        amount_paid_usd are derived from the supplied quantities and unit prices. The
        minted reference is the one ParcelCounter and ReturnsDesk cite and can never be
        renamed.

        Args:
            customer_name: Customer name from the storefront feed.
            ship_to_line1: Street address line of the US ship-to address.
            ship_to_city: Ship-to city.
            ship_to_state: Two-letter US state code.
            ship_to_postal_code: US postal code.
            ship_to_country: Must be US; the seller ships domestically only.
            placed_at_utc: ISO 8601 instant the customer placed the order, not later than
                the current clock; the local placed date is derived in America/New_York.
            sales_channel: One of website, studio_sale, market_stall.
            shipping_usd: Shipping amount in USD as a 2-dp decimal string such as 12.00.
            lines: Non-empty list of line objects with keys sku, description, quantity
                (positive integer) and unit_price_usd (2-dp USD decimal string);
                line_number is assigned 1..n in array order.
            customer_email: Optional customer email.
            tax_usd: Tax amount in USD as a 2-dp decimal string, default 0.00.
            note: Optional seller note.

        Returns:
            order with the minted order_reference, derived amounts and statuses, and its
            lines carrying refundable_quantity and line_status; pass the reference to
            record_line_fulfillment or record_confirmed_return.
        """

        def action():
            name = _require_str(customer_name, "customer_name")
            line1 = _require_str(ship_to_line1, "ship_to_line1")
            city = _require_str(ship_to_city, "ship_to_city")
            state = _require_str(ship_to_state, "ship_to_state")
            if len(state) != 2 or not state.isalpha():
                raise _ToolError(
                    "invalid_argument",
                    "ship_to_state must be a two-letter US state code.",
                    "ship_to_state",
                )
            postal = _require_str(ship_to_postal_code, "ship_to_postal_code")
            country = _require_str(ship_to_country, "ship_to_country")
            if country != "US":
                raise _ToolError(
                    "invalid_argument",
                    "ship_to_country must be US; the seller ships domestically only.",
                    "ship_to_country",
                )
            channel = _require_choice(sales_channel, "sales_channel", "sales_channel")
            placed = _parse_instant(placed_at_utc, "placed_at_utc")
            if placed > self._now():
                raise _ToolError(
                    "future_timestamp",
                    "placed_at_utc may not be later than the current clock.",
                    "placed_at_utc",
                )
            shipping = _parse_money(shipping_usd, "shipping_usd")
            tax = _parse_money(tax_usd, "tax_usd")
            email = (
                None
                if customer_email is None
                else _require_str(customer_email, "customer_email", True)
            )
            note_text = None if note is None else _require_str(note, "note", True)
            if not isinstance(lines, list) or not lines:
                raise _ToolError(
                    "empty_lines",
                    "lines must be a non-empty list of line objects.",
                    "lines",
                )
            parsed_lines = []
            seen_skus: List[str] = []
            subtotal = Decimal("0.00")
            for index, raw in enumerate(lines):
                field = f"lines[{index}]"
                if not isinstance(raw, dict):
                    raise _ToolError(
                        "invalid_argument", f"{field} must be an object.", field
                    )
                sku = _require_str(raw.get("sku"), f"{field}.sku")
                description = _require_str(
                    raw.get("description"), f"{field}.description"
                )
                quantity = _require_int(raw.get("quantity"), f"{field}.quantity", 1)
                unit = _parse_money(
                    raw.get("unit_price_usd"), f"{field}.unit_price_usd"
                )
                if sku in seen_skus:
                    raise _ToolError(
                        "duplicate_sku",
                        f"sku {sku} appears on more than one line.",
                        f"{field}.sku",
                    )
                seen_skus.append(sku)
                total = unit * quantity
                subtotal += total
                parsed_lines.append((sku, description, quantity, unit, total))
            total_usd = subtotal + shipping + tax
            reference = self._next_order_reference()
            now_iso = self._now_iso()
            order = SellerOrder(
                order_reference=reference,
                placed_at_utc=_fmt_utc(placed),
                placed_local_date=_local_date(placed),
                sales_channel=channel,
                customer_name=name,
                customer_email=email,
                ship_to_line1=line1,
                ship_to_city=city,
                ship_to_state=state,
                ship_to_postal_code=postal,
                ship_to_country="US",
                currency="USD",
                subtotal_usd=_money(subtotal),
                shipping_usd=_money(shipping),
                tax_usd=_money(tax),
                total_usd=_money(total_usd),
                amount_paid_usd=_money(total_usd),
                refunded_usd="0.00",
                financial_status="paid",
                fulfillment_status="unfulfilled",
                order_status="fulfilled",
                has_reversal_required=False,
                note=note_text,
                revision=1,
                created_at_utc=now_iso,
                updated_at_utc=now_iso,
            )
            self.config.orders[reference] = order
            for index, row in enumerate(parsed_lines, start=1):
                sku, description, quantity, unit, total = row
                self.config.lines[f"{reference}#{index}"] = OrderLine(
                    order_reference=reference,
                    line_number=index,
                    sku=sku,
                    description=description,
                    quantity=quantity,
                    unit_price_usd=_money(unit),
                    line_total_usd=_money(total),
                    fulfilled_quantity=0,
                    refunded_quantity=0,
                    replaced_quantity=0,
                    refundable_quantity=0,
                    line_status="ordered",
                    revision=1,
                )
            self._sync(reference)
            self._append_event(
                "order_recorded",
                reference,
                None,
                {"order_status": order.order_status, "total_usd": order.total_usd},
            )
            return self._order_snapshot(order)

        result = self._txn(action)
        return result if "error" in result else {"order": result}

    @tool
    def record_line_fulfillment(
        self,
        order_reference: str,
        line_number: int,
        fulfilled_quantity: int,
        fulfilled_local_date: str,
        fulfillment_method: str,
    ) -> dict:
        """Mark units of one order line fulfilled so they become refundable.

        The increment is added to the line's fulfilled quantity and the order's
        fulfillment_status is recomputed; only fulfilled units can later be refunded or
        replaced.

        Args:
            order_reference: Exact order reference from list_orders, get_order or record_order.
            line_number: 1-based line number as shown on get_order.
            fulfilled_quantity: Positive number of units newly fulfilled; the running
                total may not exceed the ordered quantity.
            fulfilled_local_date: America/New_York local date of the handover, YYYY-MM-DD;
                not in the future and not before the order's placed local date.
            fulfillment_method: One of ship, local_delivery, pickup.

        Returns:
            order snapshot with fulfillment_status, order_status, updated_at_utc and each
            line's fulfilled, refunded, replaced and refundable quantities and line_status.
        """

        def action():
            order = self._require_order(order_reference)
            if order.void_reason_code is not None:
                raise _ToolError(
                    "order_voided",
                    f"Order {order.order_reference} is voided and cannot be fulfilled.",
                    "order_reference",
                )
            line = self._require_line(order.order_reference, line_number)
            increment = _require_int(fulfilled_quantity, "fulfilled_quantity", 1)
            method = _require_choice(
                fulfillment_method, "fulfillment_method", "fulfillment_method"
            )
            local_date = _parse_date(fulfilled_local_date, "fulfilled_local_date")
            if local_date > self._today():
                raise _ToolError(
                    "future_date",
                    "fulfilled_local_date may not be later than the current local date.",
                    "fulfilled_local_date",
                )
            if local_date < order.placed_local_date:
                raise _ToolError(
                    "date_before_order",
                    "fulfilled_local_date may not precede the order's placed local date "
                    f"{order.placed_local_date}.",
                    "fulfilled_local_date",
                )
            resulting = line.fulfilled_quantity + increment
            if resulting > line.quantity:
                raise _ToolError(
                    "fulfillment_exceeds_quantity",
                    f"fulfilled_quantity {increment} would exceed the ordered quantity "
                    f"{line.quantity} on line {line.line_number}.",
                    "fulfilled_quantity",
                )
            line.fulfilled_quantity = resulting
            line.fulfillment_method = method
            line.fulfilled_local_date = local_date
            line.revision += 1
            order.revision += 1
            order.updated_at_utc = self._now_iso()
            self._sync(order.order_reference)
            self._append_event(
                "line_fulfillment_recorded",
                order.order_reference,
                f"line {line.line_number}",
                {
                    "fulfilled_quantity": increment,
                    "fulfillment_method": method,
                    "fulfilled_local_date": local_date,
                },
            )
            return self._order_snapshot(order)

        result = self._txn(action)
        return result if "error" in result else {"order": result}

    @tool
    def correct_order_header(
        self,
        order_reference: str,
        correction_reason_code: str,
        customer_name: Optional[str] = None,
        customer_email: Optional[str] = _OMIT,
        ship_to_line1: Optional[str] = None,
        ship_to_city: Optional[str] = None,
        ship_to_state: Optional[str] = None,
        ship_to_postal_code: Optional[str] = None,
        placed_at_utc: Optional[str] = None,
        sales_channel: Optional[str] = None,
        note: Optional[str] = _OMIT,
        correction_note: Optional[str] = None,
    ) -> dict:
        """Correct mis-keyed header fields of an existing order under a reason code.

        Only the supplied fields change; the prior header values are appended to
        header_revisions so the earlier revision stays readable. The order reference and
        the money fields are not editable here, and voided orders cannot be corrected.

        Args:
            order_reference: Order to correct; the reference itself is immutable.
            correction_reason_code: One of mis_keyed_amount, mis_keyed_quantity,
                wrong_line, wrong_confirmed_return, wrong_order_reference, wrong_date,
                wrong_customer, wrong_item; use wrong_customer or wrong_date here.
            customer_name: Replacement customer name.
            customer_email: Replacement email; an explicit null clears it.
            ship_to_line1: Replacement street address line.
            ship_to_city: Replacement city.
            ship_to_state: Replacement two-letter US state code.
            ship_to_postal_code: Replacement postal code.
            placed_at_utc: Replacement ISO 8601 placement instant, not later than the clock.
            sales_channel: Replacement channel: website, studio_sale or market_stall.
            note: Replacement seller note; an explicit null clears it.
            correction_note: Optional explanation stored on the revision snapshot.

        Returns:
            order header with the new revision, updated_at_utc and the appended
            header_revisions entry showing the changed fields and prior values.
        """

        def action():
            order = self._require_order(order_reference)
            if order.void_reason_code is not None:
                raise _ToolError(
                    "order_voided",
                    f"Order {order.order_reference} is voided and cannot be corrected.",
                    "order_reference",
                )
            reason = _require_choice(
                correction_reason_code, "correction_reason_code", "correction_reason_code"
            )
            changes: Dict[str, object] = {}
            if customer_name is not None:
                changes["customer_name"] = _require_str(customer_name, "customer_name")
            if customer_email is not _OMIT:
                changes["customer_email"] = (
                    None
                    if customer_email is None
                    else _require_str(customer_email, "customer_email", True)
                )
            if ship_to_line1 is not None:
                changes["ship_to_line1"] = _require_str(ship_to_line1, "ship_to_line1")
            if ship_to_city is not None:
                changes["ship_to_city"] = _require_str(ship_to_city, "ship_to_city")
            if ship_to_state is not None:
                state = _require_str(ship_to_state, "ship_to_state")
                if len(state) != 2 or not state.isalpha():
                    raise _ToolError(
                        "invalid_argument",
                        "ship_to_state must be a two-letter US state code.",
                        "ship_to_state",
                    )
                changes["ship_to_state"] = state.upper()
            if ship_to_postal_code is not None:
                changes["ship_to_postal_code"] = _require_str(
                    ship_to_postal_code, "ship_to_postal_code"
                )
            if placed_at_utc is not None:
                placed = _parse_instant(placed_at_utc, "placed_at_utc")
                if placed > self._now():
                    raise _ToolError(
                        "future_timestamp",
                        "placed_at_utc may not be later than the current clock.",
                        "placed_at_utc",
                    )
                changes["placed_at_utc"] = _fmt_utc(placed)
                changes["placed_local_date"] = _local_date(placed)
            if sales_channel is not None:
                changes["sales_channel"] = _require_choice(
                    sales_channel, "sales_channel", "sales_channel"
                )
            if note is not _OMIT:
                changes["note"] = (
                    None if note is None else _require_str(note, "note", True)
                )
            if not changes:
                raise _ToolError(
                    "no_fields_supplied",
                    "Supply at least one header field to correct.",
                    "correction_reason_code",
                )
            prior: Dict[str, Optional[str]] = {}
            for field, value in changes.items():
                current = getattr(order, field)
                prior[field] = None if current is None else str(current)
            now_iso = self._now_iso()
            order.header_revisions.append(
                RevisionEntry(
                    revision=order.revision,
                    correction_reason_code=reason,
                    changed_fields=prior,
                    corrected_at_utc=now_iso,
                    correction_note=correction_note,
                )
            )
            for field, value in changes.items():
                setattr(order, field, value)
            order.revision += 1
            order.updated_at_utc = now_iso
            self._sync(order.order_reference)
            self._append_event(
                "order_header_corrected",
                order.order_reference,
                None,
                {
                    "correction_reason_code": reason,
                    "changed_fields": ",".join(sorted(changes.keys())),
                    "revision": order.revision,
                },
            )
            return self._order_full(order)

        result = self._txn(action)
        return result if "error" in result else result

    @tool
    def correct_order_line(
        self,
        order_reference: str,
        line_number: int,
        correction_reason_code: str,
        sku: Optional[str] = None,
        description: Optional[str] = None,
        quantity: Optional[int] = None,
        unit_price_usd: Optional[str] = None,
        correction_note: Optional[str] = None,
    ) -> dict:
        """Correct a mis-keyed SKU, description, quantity or unit price on one line.

        Only the supplied fields change; a correction snapshot is appended to the line
        and the order's subtotal and total are recomputed from the line totals.
        amount_paid_usd is never recomputed. Voided orders cannot be corrected.

        Args:
            order_reference: Order owning the line.
            line_number: 1-based line number as shown on get_order.
            correction_reason_code: One of mis_keyed_amount, mis_keyed_quantity,
                wrong_line, wrong_confirmed_return, wrong_order_reference, wrong_date,
                wrong_customer, wrong_item.
            sku: Replacement seller SKU.
            description: Replacement item description.
            quantity: Replacement ordered quantity, positive and not below the line's
                fulfilled quantity.
            unit_price_usd: Replacement USD unit price as a 2-dp decimal string.
            correction_note: Optional explanation stored on the correction snapshot.

        Returns:
            order with the corrected line (line_total_usd, refundable_quantity and
            line_status) plus the recomputed subtotal_usd, total_usd and new revision.
        """

        def action():
            order = self._require_order(order_reference)
            if order.void_reason_code is not None:
                raise _ToolError(
                    "order_voided",
                    f"Order {order.order_reference} is voided and cannot be corrected.",
                    "order_reference",
                )
            line = self._require_line(order.order_reference, line_number)
            reason = _require_choice(
                correction_reason_code, "correction_reason_code", "correction_reason_code"
            )
            changes: Dict[str, object] = {}
            if sku is not None:
                changes["sku"] = _require_str(sku, "sku")
            if description is not None:
                changes["description"] = _require_str(description, "description")
            if quantity is not None:
                new_quantity = _require_int(quantity, "quantity", 1)
                if new_quantity < line.fulfilled_quantity:
                    raise _ToolError(
                        "quantity_below_fulfilled",
                        f"quantity {new_quantity} cannot be below the fulfilled quantity "
                        f"{line.fulfilled_quantity}.",
                        "quantity",
                    )
                changes["quantity"] = new_quantity
            if unit_price_usd is not None:
                changes["unit_price_usd"] = _money(
                    _parse_money(unit_price_usd, "unit_price_usd")
                )
            if not changes:
                raise _ToolError(
                    "no_fields_supplied",
                    "Supply at least one line field to correct.",
                    "correction_reason_code",
                )
            new_quantity = int(changes.get("quantity", line.quantity))
            new_unit = Decimal(str(changes.get("unit_price_usd", line.unit_price_usd)))
            new_total = new_unit * new_quantity
            refunded_on_line = sum(
                Decimal(adj.amount_usd)
                for adj in self.config.adjustments.values()
                if adj.order_reference == order.order_reference
                and adj.line_number == line.line_number
                and adj.status in _CONSUMING
                and adj.resolution_type == "refund"
            )
            if new_total < refunded_on_line:
                raise _ToolError(
                    "line_total_below_refunded",
                    f"line_total_usd {_money(new_total)} would fall below the "
                    f"{_money(refunded_on_line)} already refunded on line "
                    f"{line.line_number}.",
                    "unit_price_usd",
                )
            prior: Dict[str, Optional[str]] = {}
            for field in changes:
                prior[field] = str(getattr(line, field))
            now_iso = self._now_iso()
            line.corrections.append(
                CorrectionEntry(
                    correction_reference=self._next_correction_reference(),
                    correction_reason_code=reason,
                    changed_fields=prior,
                    corrected_at_utc=now_iso,
                    correction_note=correction_note,
                )
            )
            for field, value in changes.items():
                setattr(line, field, value)
            line.line_total_usd = _money(new_total)
            line.revision += 1
            subtotal = sum(
                (Decimal(row.line_total_usd) for row in self._lines_for(order.order_reference)),
                Decimal("0.00"),
            )
            order.subtotal_usd = _money(subtotal)
            order.total_usd = _money(
                subtotal + Decimal(order.shipping_usd) + Decimal(order.tax_usd)
            )
            order.revision += 1
            order.updated_at_utc = now_iso
            self._sync(order.order_reference)
            self._append_event(
                "line_corrected",
                order.order_reference,
                f"line {line.line_number}",
                {
                    "correction_reason_code": reason,
                    "changed_fields": ",".join(sorted(changes.keys())),
                    "line_total_usd": line.line_total_usd,
                },
            )
            return self._order_full(order)

        result = self._txn(action)
        return result if "error" in result else result

    @tool
    def void_order(
        self,
        order_reference: str,
        void_reason_code: str,
        void_note: Optional[str] = None,
    ) -> dict:
        """Retire an order recorded in error, duplicated or cancelled before fulfillment.

        The order stays readable through get_order and list_orders with financial_status
        and order_status voided, and no new adjustment may cite it. It cannot be voided
        while any adjustment citing it is live or reversal_required.

        Args:
            order_reference: Order to retire; the reference is never reused or renamed.
            void_reason_code: One of recorded_in_error, duplicate_order,
                cancelled_before_fulfillment.
            void_note: Optional explanation stored on the order_voided event.

        Returns:
            order snapshot with financial_status and order_status voided,
            void_reason_code, voided_at_utc, refunded_usd and the new revision.
        """

        def action():
            order = self._require_order(order_reference)
            if order.void_reason_code is not None:
                raise _ToolError(
                    "order_already_voided",
                    f"Order {order.order_reference} is already voided.",
                    "order_reference",
                )
            reason = _require_choice(
                void_reason_code, "void_reason_code", "void_order_reason_code"
            )
            live = [
                adj
                for adj in self._adjustments_for(order.order_reference)
                if adj.status in _CONSUMING
            ]
            if live:
                raise _ToolError(
                    "live_adjustment_exists",
                    f"Order {order.order_reference} has a live adjustment "
                    f"({live[0].adjustment_reference}); reverse it before voiding the order.",
                    "order_reference",
                )
            now_iso = self._now_iso()
            order.void_reason_code = reason
            order.voided_at_utc = now_iso
            order.revision += 1
            order.updated_at_utc = now_iso
            self._sync(order.order_reference)
            self._append_event(
                "order_voided",
                order.order_reference,
                None,
                {
                    "void_reason_code": reason,
                    "void_note": void_note,
                    "order_status": order.order_status,
                },
            )
            return self._order_snapshot(order)

        result = self._txn(action)
        return result if "error" in result else {"order": result}

    # ---------------------------------------------------- confirmed returns
    def _validate_confirmed_items(self, items: object) -> List[ConfirmedItem]:
        if not isinstance(items, list) or not items:
            raise _ToolError(
                "invalid_confirmed_items",
                "confirmed_items must be a non-empty list of item objects.",
                "confirmed_items",
            )
        parsed: List[ConfirmedItem] = []
        seen: List[str] = []
        for index, raw in enumerate(items):
            field = f"confirmed_items[{index}]"
            if not isinstance(raw, dict):
                raise _ToolError(
                    "invalid_argument", f"{field} must be an object.", field
                )
            description = _require_str(raw.get("item_description"), f"{field}.item_description")
            trimmed = description.strip()
            quantity = _require_int(raw.get("quantity"), f"{field}.quantity", 1)
            condition = raw.get("condition_code")
            if not isinstance(condition, str) or not condition.strip():
                raise _ToolError(
                    "invalid_argument",
                    f"{field}.condition_code must be a non-empty string.",
                    f"{field}.condition_code",
                )
            if trimmed in seen:
                raise _ToolError(
                    "duplicate_confirmed_item",
                    f"confirmed item '{trimmed}' appears more than once.",
                    "confirmed_items",
                )
            seen.append(trimmed)
            parsed.append(
                ConfirmedItem(
                    item_description=trimmed,
                    quantity=quantity,
                    condition_code=condition,
                )
            )
        return parsed

    @tool
    def record_confirmed_return(
        self,
        confirmed_return_reference: str,
        order_reference: str,
        return_case_reference: str,
        return_authorisation_reference: str,
        shipment_reference: str,
        confirmed_local_date: str,
        confirmed_at_utc: str,
        confirmed_items: List[Dict[str, object]],
        authorised_amount_usd: str,
    ) -> dict:
        """Mirror the returns counter's confirmed return; the only evidence that authorises an adjustment.

        The mirror is stored live at revision 1 against an existing non-voided order. The
        confirmed return reference alone authorises a refund or replacement; the case,
        authorisation and shipment references are carried for traceability only. No
        adjustment is created here and the order's status does not change.

        Args:
            confirmed_return_reference: Peer-owned confirmed return reference, unique here.
            order_reference: Seller order the return applies to; must exist in this book.
            return_case_reference: ReturnsDesk case reference, traceability only.
            return_authorisation_reference: ClaimsDesk authorisation reference, traceability only.
            shipment_reference: ParcelCounter shop shipment reference, traceability only.
            confirmed_local_date: America/New_York confirmation date, YYYY-MM-DD, not in the future.
            confirmed_at_utc: ISO 8601 instant of the peer confirmation, not later than the
                clock; its America/New_York date must equal confirmed_local_date.
            confirmed_items: Non-empty list of {item_description, quantity (positive
                integer), condition_code} exactly as the returns counter supplied;
                descriptions must be unique after trimming.
            authorised_amount_usd: USD ceiling as a 2-dp decimal string.

        Returns:
            confirmed_return mirror with per-item consumed_quantity and
            remaining_quantity, consumed_amount_usd, remaining_authorised_amount_usd and
            the reference to cite in record_refund or record_replacement.
        """

        def action():
            reference = _require_str(
                confirmed_return_reference, "confirmed_return_reference"
            )
            if reference in self.config.confirmed_returns:
                raise _ToolError(
                    "confirmed_return_already_mirrored",
                    f"Confirmed return {reference} is already mirrored; use "
                    "correct_confirmed_return to amend it.",
                    "confirmed_return_reference",
                )
            order = self._require_order(order_reference)
            if order.void_reason_code is not None:
                raise _ToolError(
                    "order_voided",
                    f"Order {order.order_reference} is voided; a confirmed return cannot "
                    "be mirrored against it.",
                    "order_reference",
                )
            case_reference = _require_str(return_case_reference, "return_case_reference")
            authorisation = _require_str(
                return_authorisation_reference, "return_authorisation_reference"
            )
            shipment = _require_str(shipment_reference, "shipment_reference")
            local_date = _parse_date(confirmed_local_date, "confirmed_local_date")
            confirmed_at = _parse_instant(confirmed_at_utc, "confirmed_at_utc")
            if local_date > self._today():
                raise _ToolError(
                    "future_date",
                    "confirmed_local_date may not be later than the current local date.",
                    "confirmed_local_date",
                )
            if confirmed_at > self._now():
                raise _ToolError(
                    "future_timestamp",
                    "confirmed_at_utc may not be later than the current clock.",
                    "confirmed_at_utc",
                )
            if _local_date(confirmed_at) != local_date:
                raise _ToolError(
                    "date_mismatch",
                    "confirmed_at_utc's America/New_York date "
                    f"{_local_date(confirmed_at)} must equal confirmed_local_date "
                    f"{local_date}.",
                    "confirmed_local_date",
                )
            items = self._validate_confirmed_items(confirmed_items)
            authorised = _parse_money(authorised_amount_usd, "authorised_amount_usd")
            record = ConfirmedReturnRecord(
                confirmed_return_reference=reference,
                return_case_reference=case_reference,
                return_authorisation_reference=authorisation,
                shipment_reference=shipment,
                order_reference=order.order_reference,
                confirmed_local_date=local_date,
                confirmed_at_utc=_fmt_utc(confirmed_at),
                confirmed_items=items,
                authorised_amount_usd=_money(authorised),
                peer_status="live",
                void_reason_code=None,
                voided_at_utc=None,
                revision=1,
                recorded_at_utc=self._now_iso(),
            )
            self.config.confirmed_returns[reference] = record
            self._append_event(
                "confirmed_return_recorded",
                order.order_reference,
                reference,
                {
                    "confirmed_local_date": local_date,
                    "authorised_amount_usd": record.authorised_amount_usd,
                },
            )
            return self._confirmed_return_public(record)

        result = self._txn(action)
        return result if "error" in result else {"confirmed_return": result}

    @tool
    def get_confirmed_return(self, confirmed_return_reference: str) -> dict:
        """Read one mirrored confirmed return: standing, items, amounts and consumption.

        Args:
            confirmed_return_reference: Reference carried from the returns counter, as
                listed by list_confirmed_returns.

        Returns:
            confirmed_return with each item's quantity, condition_code, consumed_quantity
            and remaining_quantity, the consumed and remaining authorised amount, the
            live/void standing with its void reason, citing_adjustments with statuses and
            the revision history.
        """
        try:
            record = self._require_confirmed_return(confirmed_return_reference)
            return {"confirmed_return": self._confirmed_return_public(record)}
        except _ToolError as exc:
            return exc.payload

    @tool
    def list_confirmed_returns(
        self,
        order_reference: Optional[str] = None,
        shipment_reference: Optional[str] = None,
        confirmed_return_reference: Optional[str] = None,
        peer_status: Optional[str] = None,
        confirmed_from: Optional[str] = None,
        confirmed_to: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Find a mirrored confirmed return by order, shipment, reference, standing or date.

        All filters are optional and combine with AND. Results are sorted by confirmed
        local date descending; an empty page is a normal result, not a refusal.

        Args:
            order_reference: Exact seller order reference such as FC-2291.
            shipment_reference: Exact ParcelCounter shop shipment reference.
            confirmed_return_reference: Exact or case-insensitive fragment of the confirmed return reference.
            peer_status: live or void.
            confirmed_from: Inclusive earliest confirmed local date, YYYY-MM-DD.
            confirmed_to: Inclusive latest confirmed local date, YYYY-MM-DD.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-100, default 20.

        Returns:
            data (mirror summaries with standing, authorised and consumed amounts,
            confirmed_item_count and live_adjustment_count) plus pagination
            {page, page_size, total, total_pages}.
        """
        try:
            if peer_status is not None and peer_status not in ("live", "void"):
                raise _ToolError(
                    "invalid_filter", "peer_status must be live or void.", "peer_status"
                )
            from_date = (
                None if confirmed_from is None else _parse_date(confirmed_from, "confirmed_from")
            )
            to_date = (
                None if confirmed_to is None else _parse_date(confirmed_to, "confirmed_to")
            )
            if from_date and to_date and from_date > to_date:
                raise _ToolError(
                    "invalid_filter",
                    "confirmed_from must be on or before confirmed_to.",
                    "confirmed_from",
                )
            rows: List[dict] = []
            records = sorted(
                self.config.confirmed_returns.values(),
                key=lambda row: (row.confirmed_local_date, row.confirmed_return_reference),
                reverse=True,
            )
            for record in records:
                if order_reference is not None and record.order_reference != order_reference:
                    continue
                if shipment_reference is not None and record.shipment_reference != shipment_reference:
                    continue
                if confirmed_return_reference is not None:
                    needle = confirmed_return_reference.strip().lower()
                    if needle and needle not in record.confirmed_return_reference.lower():
                        continue
                if peer_status is not None and record.peer_status != peer_status:
                    continue
                if from_date and record.confirmed_local_date < from_date:
                    continue
                if to_date and record.confirmed_local_date > to_date:
                    continue
                quantities, amount = self._consumption(record.confirmed_return_reference)
                authorised = Decimal(record.authorised_amount_usd)
                remaining = authorised - amount
                if remaining < 0:
                    remaining = Decimal("0.00")
                live = [
                    adj
                    for adj in self.config.adjustments.values()
                    if adj.confirmed_return_reference == record.confirmed_return_reference
                    and adj.status in _CONSUMING
                ]
                rows.append(
                    {
                        "confirmed_return_reference": record.confirmed_return_reference,
                        "order_reference": record.order_reference,
                        "shipment_reference": record.shipment_reference,
                        "return_authorisation_reference": record.return_authorisation_reference,
                        "confirmed_local_date": record.confirmed_local_date,
                        "peer_status": record.peer_status,
                        "authorised_amount_usd": record.authorised_amount_usd,
                        "consumed_amount_usd": _money(amount),
                        "remaining_authorised_amount_usd": _money(remaining),
                        "confirmed_item_count": len(record.confirmed_items),
                        "live_adjustment_count": len(live),
                    }
                )
            page_rows, pagination = self._paginate(rows, page, page_size)
            return {"data": page_rows, "pagination": pagination}
        except _ToolError as exc:
            return exc.payload

    # ------------------------------------------------------ adjustment rules
    def _line_consumption(
        self, order_reference: str, line_number: int, exclude: Optional[ReturnAdjustment] = None
    ):
        refunded = 0
        replaced = 0
        refund_amount = Decimal("0.00")
        for adj in self.config.adjustments.values():
            if adj.order_reference != order_reference or adj.line_number != line_number:
                continue
            if adj.status not in _CONSUMING:
                continue
            if exclude is not None and adj.adjustment_reference == exclude.adjustment_reference:
                continue
            if adj.resolution_type == "refund":
                refunded += adj.quantity
                refund_amount += Decimal(adj.amount_usd)
            else:
                replaced += adj.quantity
        return refunded, replaced, refund_amount

    def _item_consumption(
        self,
        confirmed_return_reference: str,
        item_description: str,
        exclude: Optional[ReturnAdjustment] = None,
    ) -> int:
        total = 0
        for adj in self.config.adjustments.values():
            if adj.confirmed_return_reference != confirmed_return_reference:
                continue
            if adj.status not in _CONSUMING:
                continue
            if adj.confirmed_item_description != item_description:
                continue
            if exclude is not None and adj.adjustment_reference == exclude.adjustment_reference:
                continue
            total += adj.quantity
        return total

    def _return_consumption_excluding(
        self, confirmed_return_reference: str, exclude: Optional[ReturnAdjustment] = None
    ) -> Decimal:
        total = Decimal("0.00")
        for adj in self.config.adjustments.values():
            if adj.confirmed_return_reference != confirmed_return_reference:
                continue
            if adj.status not in _CONSUMING or adj.resolution_type != "refund":
                continue
            if exclude is not None and adj.adjustment_reference == exclude.adjustment_reference:
                continue
            total += Decimal(adj.amount_usd)
        return total

    def _evaluate_adjustment(
        self,
        order_reference: str,
        line_number: int,
        confirmed_return_reference: str,
        confirmed_item_description: str,
        resolution_type: str,
        quantity: int,
        amount: Decimal,
        exclude: Optional[ReturnAdjustment] = None,
    ) -> dict:
        blocking: List[str] = []
        messages: Dict[str, str] = {}
        warnings: List[str] = []
        order = None
        line = None
        record = None
        item = None
        max_qty = 0
        max_amount = Decimal("0.00")
        remaining_authorised = Decimal("0.00")
        remaining_item = 0

        order = self.config.orders.get(order_reference)
        if order is None:
            blocking.append("unknown_order")
            messages["unknown_order"] = (
                f"No order {order_reference} exists in this order book."
            )
        elif order.void_reason_code is not None:
            blocking.append("order_voided")
            messages["order_voided"] = (
                f"Order {order_reference} is voided and cannot be adjusted."
            )

        if order is not None:
            line = self.config.lines.get(f"{order_reference}#{line_number}")
            if line is None:
                blocking.append("unknown_line")
                messages["unknown_line"] = (
                    f"Order {order_reference} has no line {line_number}."
                )

        record = self.config.confirmed_returns.get(confirmed_return_reference)
        if record is None:
            blocking.append("unknown_confirmed_return")
            messages["unknown_confirmed_return"] = (
                f"No confirmed return {confirmed_return_reference} is mirrored in this "
                "order book."
            )
        else:
            if order is not None and record.order_reference != order_reference:
                blocking.append("order_reference_mismatch")
                messages["order_reference_mismatch"] = (
                    f"Confirmed return {confirmed_return_reference} belongs to order "
                    f"{record.order_reference}, not {order_reference}."
                )
            if record.peer_status == "void":
                blocking.append("confirmed_return_void")
                messages["confirmed_return_void"] = (
                    f"Confirmed return {confirmed_return_reference} is void; reverse the "
                    "adjustment and record a new one instead."
                )
            item = next(
                (
                    row
                    for row in record.confirmed_items
                    if row.item_description == confirmed_item_description
                ),
                None,
            )
            if item is None:
                blocking.append("item_not_confirmed")
                messages["item_not_confirmed"] = (
                    f"Confirmed return {confirmed_return_reference} does not contain an "
                    f"item '{confirmed_item_description}'."
                )
            authorised = Decimal(record.authorised_amount_usd)
            consumed_amount = self._return_consumption_excluding(
                confirmed_return_reference, exclude
            )
            remaining_authorised = authorised - consumed_amount
            if remaining_authorised < 0:
                remaining_authorised = Decimal("0.00")

        if line is not None and order is not None:
            refunded, replaced, refund_amount = self._line_consumption(
                order_reference, line.line_number, exclude
            )
            refundable = line.fulfilled_quantity - refunded - replaced
            if refundable <= 0:
                blocking.append("order_not_fulfilled")
                messages["order_not_fulfilled"] = (
                    f"Line {line.line_number} of order {order_reference} has no "
                    "refundable quantity."
                )
            if item is not None:
                consumed_item = self._item_consumption(
                    confirmed_return_reference, confirmed_item_description, exclude
                )
                remaining_item = max(0, item.quantity - consumed_item)
            max_qty = max(0, min(refundable, remaining_item))
            line_headroom = Decimal(line.line_total_usd) - refund_amount
            if line_headroom < 0:
                line_headroom = Decimal("0.00")
            max_amount = min(
                Decimal(line.unit_price_usd) * max_qty,
                line_headroom,
                remaining_authorised,
            )
            if confirmed_item_description.strip().lower() != line.description.strip().lower():
                warnings.append("confirmed_item_description_differs_from_line")

        if quantity < 1:
            blocking.append("quantity_exceeds_refundable")
            messages["quantity_exceeds_refundable"] = (
                f"quantity {quantity} must be a positive integer."
            )
        else:
            if item is not None and quantity > remaining_item:
                blocking.append("quantity_exceeds_returned")
                messages["quantity_exceeds_returned"] = (
                    f"quantity {quantity} exceeds the {remaining_item} unit(s) of "
                    f"'{confirmed_item_description}' still unconsumed on confirmed return "
                    f"{confirmed_return_reference}."
                )
            if line is not None and quantity > max_qty and item is not None:
                blocking.append("quantity_exceeds_refundable")
                messages["quantity_exceeds_refundable"] = (
                    f"quantity {quantity} exceeds the refundable quantity {max_qty} on "
                    f"line {line.line_number}."
                )

        if resolution_type == "refund" and line is not None and item is not None:
            if amount <= 0:
                blocking.append("amount_not_positive")
                messages["amount_not_positive"] = (
                    "amount_usd must be a positive USD amount for a refund."
                )
            elif amount > Decimal(line.unit_price_usd) * quantity:
                blocking.append("amount_exceeds_line_value")
                messages["amount_exceeds_line_value"] = (
                    f"amount_usd {_money(amount)} exceeds the line value "
                    f"{_money(Decimal(line.unit_price_usd) * quantity)} for {quantity} "
                    f"unit(s) at {line.unit_price_usd}."
                )
            if amount > max_amount and amount > 0 and "amount_exceeds_line_value" not in blocking:
                if amount > remaining_authorised:
                    blocking.append("amount_exceeds_authorised")
                    messages["amount_exceeds_authorised"] = (
                        f"amount_usd {_money(amount)} exceeds the remaining authorised "
                        f"amount {_money(remaining_authorised)} for confirmed return "
                        f"{confirmed_return_reference}."
                    )
                else:
                    blocking.append("amount_exceeds_line_value")
                    messages["amount_exceeds_line_value"] = (
                        f"amount_usd {_money(amount)} exceeds the remaining refundable "
                        f"line amount {_money(max_amount)} on line {line.line_number}."
                    )

        return {
            "blocking_codes": blocking,
            "messages": messages,
            "warnings": warnings,
            "maximum_refundable_quantity": max_qty,
            "maximum_refundable_amount_usd": max_amount,
            "remaining_authorised_amount_usd": remaining_authorised,
            "remaining_confirmed_item_quantity": remaining_item,
            "order": order,
            "line": line,
            "record": record,
            "item": item,
        }

    @tool
    def check_adjustment_eligibility(
        self,
        order_reference: str,
        line_number: int,
        confirmed_return_reference: str,
        confirmed_item_description: str,
        resolution_type: str,
        quantity: int,
        amount_usd: Optional[str] = None,
    ) -> dict:
        """Preview whether a refund or replacement would be accepted, and why not.

        Evaluates the same bounds as record_refund and record_replacement against current
        state and stores nothing. A replacement moves no money, so amount_usd is ignored
        for it and the preview reports 0.00.

        Args:
            order_reference: Seller order holding the line.
            line_number: 1-based line number from get_order.
            confirmed_return_reference: Mirrored confirmed return that would authorise the adjustment.
            confirmed_item_description: Confirmed item description exactly as stored on the mirror.
            resolution_type: refund or replacement.
            quantity: Proposed positive units to consume.
            amount_usd: Proposed USD amount as a 2-dp decimal string; ignored for a replacement.

        Returns:
            eligibility with eligible (true only when blocking_codes is empty),
            blocking_codes, maximum_refundable_quantity,
            maximum_refundable_amount_usd, remaining_authorised_amount_usd,
            remaining_confirmed_item_quantity and non-blocking warnings.
        """
        try:
            number = _require_int(line_number, "line_number", 1)
            units = _require_int(quantity, "quantity")
            resolution = _require_choice(
                resolution_type, "resolution_type", "resolution_type"
            )
            description = _require_str(
                confirmed_item_description, "confirmed_item_description"
            )
            if not isinstance(order_reference, str) or not order_reference:
                raise _ToolError(
                    "invalid_argument",
                    "order_reference must be a non-empty string.",
                    "order_reference",
                )
            if not isinstance(confirmed_return_reference, str) or not confirmed_return_reference:
                raise _ToolError(
                    "invalid_argument",
                    "confirmed_return_reference must be a non-empty string.",
                    "confirmed_return_reference",
                )
            if resolution == "replacement":
                amount = Decimal("0.00")
            elif amount_usd is None:
                amount = Decimal("0.00")
            else:
                amount = _parse_money(amount_usd, "amount_usd")
            evaluation = self._evaluate_adjustment(
                order_reference,
                number,
                confirmed_return_reference,
                description,
                resolution,
                units,
                amount,
            )
            return {
                "eligibility": {
                    "order_reference": order_reference,
                    "line_number": number,
                    "confirmed_return_reference": confirmed_return_reference,
                    "confirmed_item_description": description,
                    "resolution_type": resolution,
                    "quantity": units,
                    "amount_usd": _money(amount),
                    "eligible": not evaluation["blocking_codes"],
                    "blocking_codes": evaluation["blocking_codes"],
                    "blocking_messages": evaluation["messages"],
                    "maximum_refundable_quantity": evaluation[
                        "maximum_refundable_quantity"
                    ],
                    "maximum_refundable_amount_usd": _money(
                        evaluation["maximum_refundable_amount_usd"]
                    ),
                    "remaining_authorised_amount_usd": _money(
                        evaluation["remaining_authorised_amount_usd"]
                    ),
                    "remaining_confirmed_item_quantity": evaluation[
                        "remaining_confirmed_item_quantity"
                    ],
                    "warnings": evaluation["warnings"],
                }
            }
        except _ToolError as exc:
            return exc.payload

    def _commit_adjustment(
        self,
        resolution_type: str,
        order_reference: str,
        line_number: object,
        confirmed_return_reference: object,
        confirmed_item_description: object,
        quantity: object,
        amount_usd: object,
        reason_code: object,
        adjustment_note: object,
    ) -> dict:
        def action():
            resolution = _require_choice(
                resolution_type, "resolution_type", "resolution_type"
            )
            description = _require_str(
                confirmed_item_description, "confirmed_item_description"
            )
            units = _require_int(quantity, "quantity")
            reason = _require_choice(reason_code, "reason_code", "adjustment_reason_code")
            note = (
                None
                if adjustment_note is None
                else _require_str(adjustment_note, "adjustment_note", True)
            )
            if resolution == "replacement":
                amount = Decimal("0.00")
            else:
                amount = _parse_money(amount_usd, "amount_usd")
            if not isinstance(order_reference, str) or not order_reference:
                raise _ToolError(
                    "invalid_argument",
                    "order_reference must be a non-empty string.",
                    "order_reference",
                )
            if not isinstance(confirmed_return_reference, str) or not confirmed_return_reference:
                raise _ToolError(
                    "invalid_argument",
                    "confirmed_return_reference must be a non-empty string.",
                    "confirmed_return_reference",
                )
            evaluation = self._evaluate_adjustment(
                order_reference,
                _require_int(line_number, "line_number", 1),
                confirmed_return_reference,
                description,
                resolution,
                units,
                amount,
            )
            if evaluation["blocking_codes"]:
                code = evaluation["blocking_codes"][0]
                field = {
                    "unknown_order": "order_reference",
                    "order_voided": "order_reference",
                    "unknown_line": "line_number",
                    "order_not_fulfilled": "line_number",
                    "unknown_confirmed_return": "confirmed_return_reference",
                    "confirmed_return_void": "confirmed_return_reference",
                    "order_reference_mismatch": "confirmed_return_reference",
                    "item_not_confirmed": "confirmed_item_description",
                    "quantity_exceeds_returned": "quantity",
                    "quantity_exceeds_refundable": "quantity",
                    "amount_not_positive": "amount_usd",
                    "amount_exceeds_line_value": "amount_usd",
                    "amount_exceeds_authorised": "amount_usd",
                }.get(code, "order_reference")
                raise _ToolError(code, evaluation["messages"][code], field)
            order = self.config.orders[order_reference]
            line = self.config.lines[f"{order_reference}#{line_number}"]
            now_iso = self._now_iso()
            reference = self._next_adjustment_reference()
            adjustment = ReturnAdjustment(
                adjustment_reference=reference,
                order_reference=order.order_reference,
                line_number=line.line_number,
                confirmed_return_reference=confirmed_return_reference,
                confirmed_item_description=description,
                resolution_type=resolution,
                quantity=units,
                amount_usd=_money(amount),
                reason_code=reason,
                adjustment_note=note,
                recorded_local_date=self._today(),
                recorded_at_utc=now_iso,
                status="live",
                revision=1,
            )
            self.config.adjustments[reference] = adjustment
            order.revision += 1
            order.updated_at_utc = now_iso
            line.revision += 1
            self._sync(order.order_reference)
            self._append_event(
                "refund_recorded" if resolution == "refund" else "replacement_recorded",
                order.order_reference,
                reference,
                {
                    "confirmed_return_reference": confirmed_return_reference,
                    "line_number": line.line_number,
                    "quantity": units,
                    "amount_usd": adjustment.amount_usd,
                    "order_status": order.order_status,
                },
            )
            return {
                "adjustment": adjustment.model_dump(),
                "order": self._order_snapshot(order),
            }

        return self._txn(action)

    @tool
    def record_refund(
        self,
        order_reference: str,
        line_number: int,
        confirmed_return_reference: str,
        confirmed_item_description: str,
        quantity: int,
        amount_usd: str,
        reason_code: str,
        adjustment_note: Optional[str] = None,
    ) -> dict:
        """Record the return-linked refund that moves the order off fulfilled.

        Every bound is re-validated and nothing is stored on refusal: the confirmed
        return must be mirrored, live and belong to this order; the item must be one it
        confirmed with enough unconsumed quantity; the quantity must be refundable on the
        line; the amount must be positive, within unit price times quantity, within the
        line's remaining merchandise total and within the remaining authorised amount.

        Args:
            order_reference: Seller order to adjust, e.g. FC-2291.
            line_number: 1-based order line being refunded.
            confirmed_return_reference: Live mirrored confirmed return authorising this refund.
            confirmed_item_description: Confirmed item description exactly as stored on the mirror.
            quantity: Positive units of the confirmed item to consume.
            amount_usd: Positive USD merchandise refund as a 2-dp decimal string.
            reason_code: One of damaged_in_transit, short_shipped, wrong_item, goodwill.
            adjustment_note: Optional seller note, read back on get_order.

        Returns:
            adjustment (minted ADJ-####, status live) and order snapshot with refunded_usd,
            financial_status, order_status and the updated line quantities.
        """
        return self._commit_adjustment(
            "refund",
            order_reference,
            line_number,
            confirmed_return_reference,
            confirmed_item_description,
            quantity,
            amount_usd,
            reason_code,
            adjustment_note,
        )

    @tool
    def record_replacement(
        self,
        order_reference: str,
        line_number: int,
        confirmed_return_reference: str,
        confirmed_item_description: str,
        quantity: int,
        reason_code: str,
        adjustment_note: Optional[str] = None,
    ) -> dict:
        """Record a replacement against a confirmed return; no money moves.

        The same identity and quantity bounds as record_refund apply, the amount is fixed
        at 0.00, and the returned unit is consumed so it can never also be refunded.

        Args:
            order_reference: Seller order to adjust, e.g. FC-2291.
            line_number: 1-based order line being replaced.
            confirmed_return_reference: Live mirrored confirmed return authorising this replacement.
            confirmed_item_description: Confirmed item description exactly as stored on the mirror.
            quantity: Positive units of the confirmed item to consume as a replacement.
            reason_code: One of damaged_in_transit, short_shipped, wrong_item, goodwill.
            adjustment_note: Optional seller note, e.g. which replacement parcel goes to the counter.

        Returns:
            adjustment (minted ADJ-####, amount_usd 0.00, status live) and order snapshot
            with replaced_quantity, refundable_quantity and order_status.
        """
        return self._commit_adjustment(
            "replacement",
            order_reference,
            line_number,
            confirmed_return_reference,
            confirmed_item_description,
            quantity,
            "0.00",
            reason_code,
            adjustment_note,
        )

    @tool
    def correct_confirmed_return(
        self,
        confirmed_return_reference: str,
        correction_reason_code: str,
        order_reference: Optional[str] = None,
        confirmed_items: Optional[List[Dict[str, object]]] = None,
        authorised_amount_usd: Optional[str] = None,
        confirmed_local_date: Optional[str] = None,
        confirmed_at_utc: Optional[str] = None,
        peer_status: Optional[str] = None,
        void_reason_code: Optional[str] = None,
        correction_note: Optional[str] = None,
    ) -> dict:
        """Repair a mirrored confirmed return or record later peer evidence such as a void.

        Only supplied fields change and the prior mirror is appended to revisions. Setting
        peer_status to void flags every citing live adjustment reversal_required until it
        is reversed; returning to live is accepted only when the recorded void reason was
        recorded_in_error. A confirmed item may not be dropped and neither its quantity
        nor the authorised ceiling may fall below what citing adjustments consumed.

        Args:
            confirmed_return_reference: Mirrored confirmed return to correct.
            correction_reason_code: One of mis_keyed_amount, mis_keyed_quantity,
                wrong_line, wrong_confirmed_return, wrong_order_reference, wrong_date,
                wrong_customer, wrong_item.
            order_reference: Replacement order reference; refused while any adjustment cites this mirror.
            confirmed_items: Replacement full list of {item_description, quantity, condition_code}.
            authorised_amount_usd: Replacement USD ceiling as a 2-dp decimal string.
            confirmed_local_date: Replacement America/New_York confirmation date, YYYY-MM-DD.
            confirmed_at_utc: Replacement ISO 8601 confirmation instant, not later than the clock.
            peer_status: live or void; void requires void_reason_code.
            void_reason_code: One of return_refused, authorisation_cancelled, recorded_in_error.
            correction_note: Optional explanation stored on the revision snapshot.

        Returns:
            confirmed_return mirror with its new revision, standing, consumption and
            adjustments_flagged_reversal_required listing newly flagged references.
        """

        def action():
            record = self._require_confirmed_return(confirmed_return_reference)
            reason = _require_choice(
                correction_reason_code, "correction_reason_code", "correction_reason_code"
            )
            citing = [
                adj
                for adj in self.config.adjustments.values()
                if adj.confirmed_return_reference == record.confirmed_return_reference
            ]
            changes: Dict[str, object] = {}
            if order_reference is not None:
                new_order = self._require_order(order_reference)
                if new_order.order_reference != record.order_reference:
                    if citing:
                        raise _ToolError(
                            "order_reference_in_use",
                            f"Confirmed return {record.confirmed_return_reference} is cited "
                            f"by adjustment {citing[0].adjustment_reference}; reverse the "
                            "adjustments before moving it to another order.",
                            "order_reference",
                        )
                    if new_order.void_reason_code is not None:
                        raise _ToolError(
                            "order_voided",
                            f"Order {new_order.order_reference} is voided.",
                            "order_reference",
                        )
                    changes["order_reference"] = new_order.order_reference
            if confirmed_items is not None:
                items = self._validate_confirmed_items(confirmed_items)
                new_map = {item.item_description: item.quantity for item in items}
                for previous in record.confirmed_items:
                    consumed = self._item_consumption(
                        record.confirmed_return_reference, previous.item_description
                    )
                    available = new_map.get(previous.item_description, 0)
                    if available < consumed:
                        raise _ToolError(
                            "consumed_quantity_exceeds_correction",
                            f"Confirmed quantity for {previous.item_description} cannot "
                            f"fall below {consumed} already consumed by live adjustments.",
                            "confirmed_items",
                        )
                changes["confirmed_items"] = items
            if authorised_amount_usd is not None:
                authorised = _parse_money(authorised_amount_usd, "authorised_amount_usd")
                consumed_amount = self._return_consumption_excluding(
                    record.confirmed_return_reference
                )
                if authorised < consumed_amount:
                    raise _ToolError(
                        "consumed_amount_exceeds_correction",
                        f"authorised_amount_usd cannot fall below the "
                        f"{_money(consumed_amount)} already refunded against this "
                        "confirmed return.",
                        "authorised_amount_usd",
                    )
                changes["authorised_amount_usd"] = _money(authorised)
            new_local = record.confirmed_local_date
            new_instant = record.confirmed_at_utc
            if confirmed_local_date is not None:
                new_local = _parse_date(confirmed_local_date, "confirmed_local_date")
                if new_local > self._today():
                    raise _ToolError(
                        "future_date",
                        "confirmed_local_date may not be later than the current local date.",
                        "confirmed_local_date",
                    )
                changes["confirmed_local_date"] = new_local
            if confirmed_at_utc is not None:
                moment = _parse_instant(confirmed_at_utc, "confirmed_at_utc")
                if moment > self._now():
                    raise _ToolError(
                        "future_timestamp",
                        "confirmed_at_utc may not be later than the current clock.",
                        "confirmed_at_utc",
                    )
                new_instant = _fmt_utc(moment)
                changes["confirmed_at_utc"] = new_instant
            if ("confirmed_local_date" in changes or "confirmed_at_utc" in changes) and _local_date(
                _parse_instant(new_instant)
            ) != new_local:
                raise _ToolError(
                    "date_mismatch",
                    "confirmed_at_utc's America/New_York date must equal "
                    f"confirmed_local_date {new_local}.",
                    "confirmed_local_date",
                )
            if void_reason_code is not None and peer_status is None:
                raise _ToolError(
                    "invalid_argument",
                    "Supply peer_status void together with void_reason_code.",
                    "peer_status",
                )
            flagged: List[str] = []
            if peer_status is not None:
                if peer_status not in ("live", "void"):
                    raise _ToolError(
                        "invalid_argument",
                        "peer_status must be live or void.",
                        "peer_status",
                    )
                if peer_status == "void":
                    void_reason = _require_choice(
                        void_reason_code,
                        "void_reason_code",
                        "confirmed_return_void_reason_code",
                    )
                    changes["peer_status"] = "void"
                    changes["void_reason_code"] = void_reason
                    changes["voided_at_utc"] = self._now_iso()
                    for adj in citing:
                        if adj.status == "live":
                            flagged.append(adj.adjustment_reference)
                else:
                    if record.peer_status != "live":
                        if record.void_reason_code != "recorded_in_error":
                            raise _ToolError(
                                "confirmed_return_void",
                                f"Confirmed return {record.confirmed_return_reference} was "
                                f"voided for {record.void_reason_code}; only a void "
                                "recorded in error can be returned to live.",
                                "peer_status",
                            )
                    changes["peer_status"] = "live"
                    changes["void_reason_code"] = None
                    changes["voided_at_utc"] = None
            if not changes:
                raise _ToolError(
                    "no_fields_supplied",
                    "Supply at least one field of the confirmed return to correct.",
                    "correction_reason_code",
                )
            prior: Dict[str, Optional[str]] = {}
            for field in changes:
                current = getattr(record, field)
                if field == "confirmed_items":
                    prior[field] = str(len(record.confirmed_items)) + " item(s)"
                else:
                    prior[field] = None if current is None else str(current)
            now_iso = self._now_iso()
            record.revisions.append(
                RevisionEntry(
                    revision=record.revision,
                    correction_reason_code=reason,
                    changed_fields=prior,
                    corrected_at_utc=now_iso,
                    correction_note=correction_note,
                )
            )
            for field, value in changes.items():
                setattr(record, field, value)
            record.revision += 1
            for adj in citing:
                if record.peer_status == "void" and adj.status == "live":
                    adj.status = "reversal_required"
                elif (
                    record.peer_status == "live"
                    and adj.status == "reversal_required"
                    and adj.reversal is None
                ):
                    adj.status = "live"
            for order in self.config.orders.values():
                self._sync(order.order_reference)
            self._append_event(
                "confirmed_return_corrected",
                record.order_reference,
                record.confirmed_return_reference,
                {
                    "correction_reason_code": reason,
                    "changed_fields": ",".join(sorted(changes.keys())),
                    "peer_status": record.peer_status,
                    "revision": record.revision,
                },
            )
            body = self._confirmed_return_public(record)
            body["adjustments_flagged_reversal_required"] = flagged
            return body

        result = self._txn(action)
        return result if "error" in result else {"confirmed_return": result}

    @tool
    def correct_adjustment(
        self,
        adjustment_reference: str,
        correction_reason_code: str,
        quantity: Optional[int] = None,
        amount_usd: Optional[str] = None,
        line_number: Optional[int] = None,
        reason_code: Optional[str] = None,
        adjustment_note: Optional[str] = _OMIT,
        correction_note: Optional[str] = None,
    ) -> dict:
        """Correct a mis-keyed amount, quantity, line, reason or note on a live adjustment.

        Every bound is re-validated counting this adjustment's own previous consumption;
        nothing is stored on refusal. The resolution type, order and confirmed return are
        immutable, and an adjustment whose confirmed return is void must be reversed
        instead. A replacement keeps amount_usd at 0.00.

        Args:
            adjustment_reference: Adjustment to correct, e.g. ADJ-0001.
            correction_reason_code: One of mis_keyed_amount, mis_keyed_quantity,
                wrong_line, wrong_confirmed_return, wrong_order_reference, wrong_date,
                wrong_customer, wrong_item.
            quantity: Replacement positive units consumed by this adjustment.
            amount_usd: Replacement USD amount as a 2-dp decimal string; ignored for a replacement.
            line_number: Replacement 1-based order line, which must have enough refundable quantity.
            reason_code: Replacement reason: damaged_in_transit, short_shipped, wrong_item, goodwill.
            adjustment_note: Replacement seller note; an explicit null clears it.
            correction_note: Optional explanation stored on the correction snapshot.

        Returns:
            adjustment with its new revision and correction snapshot, and the order
            snapshot with recomputed refunded_usd, statuses and line quantities.
        """

        def action():
            adjustment = self._require_adjustment(adjustment_reference)
            if adjustment.status == "reversed":
                raise _ToolError(
                    "adjustment_reversed",
                    f"Adjustment {adjustment.adjustment_reference} is reversed and cannot "
                    "be corrected.",
                    "adjustment_reference",
                )
            record = self._require_confirmed_return(adjustment.confirmed_return_reference)
            if record.peer_status == "void":
                raise _ToolError(
                    "confirmed_return_void",
                    f"Confirmed return {record.confirmed_return_reference} is void; reverse "
                    "the adjustment and record a new one instead.",
                    "confirmed_return_reference",
                )
            reason = _require_choice(
                correction_reason_code, "correction_reason_code", "correction_reason_code"
            )
            changes: Dict[str, object] = {}
            new_quantity = adjustment.quantity
            if quantity is not None:
                new_quantity = _require_int(quantity, "quantity", 1)
                changes["quantity"] = new_quantity
            new_line = adjustment.line_number
            if line_number is not None:
                candidate = _require_int(line_number, "line_number", 1)
                if f"{adjustment.order_reference}#{candidate}" not in self.config.lines:
                    raise _ToolError(
                        "unknown_line",
                        f"Order {adjustment.order_reference} has no line {candidate}.",
                        "line_number",
                    )
                new_line = candidate
                changes["line_number"] = candidate
            new_amount = Decimal(adjustment.amount_usd)
            if amount_usd is not None:
                if adjustment.resolution_type == "replacement":
                    supplied = _parse_money(amount_usd, "amount_usd")
                    if supplied != 0:
                        raise _ToolError(
                            "amount_not_allowed",
                            "A replacement moves no money; amount_usd stays 0.00.",
                            "amount_usd",
                        )
                else:
                    new_amount = _parse_money(amount_usd, "amount_usd")
                    changes["amount_usd"] = _money(new_amount)
            if reason_code is not None:
                changes["reason_code"] = _require_choice(
                    reason_code, "reason_code", "adjustment_reason_code"
                )
            if adjustment_note is not _OMIT:
                changes["adjustment_note"] = (
                    None
                    if adjustment_note is None
                    else _require_str(adjustment_note, "adjustment_note", True)
                )
            if not changes:
                raise _ToolError(
                    "no_fields_supplied",
                    "Supply at least one adjustment field to correct.",
                    "correction_reason_code",
                )
            evaluation = self._evaluate_adjustment(
                adjustment.order_reference,
                new_line,
                adjustment.confirmed_return_reference,
                adjustment.confirmed_item_description,
                adjustment.resolution_type,
                new_quantity,
                new_amount,
                exclude=adjustment,
            )
            if evaluation["blocking_codes"]:
                code = evaluation["blocking_codes"][0]
                raise _ToolError(
                    code,
                    evaluation["messages"][code],
                    "quantity" if "quantity" in code else "amount_usd",
                )
            prior: Dict[str, Optional[str]] = {}
            for field in changes:
                current = getattr(adjustment, field)
                prior[field] = None if current is None else str(current)
            now_iso = self._now_iso()
            adjustment.corrections.append(
                CorrectionEntry(
                    correction_reference=self._next_correction_reference(),
                    correction_reason_code=reason,
                    changed_fields=prior,
                    corrected_at_utc=now_iso,
                    correction_note=correction_note,
                )
            )
            for field, value in changes.items():
                setattr(adjustment, field, value)
            adjustment.revision += 1
            order = self.config.orders[adjustment.order_reference]
            order.revision += 1
            order.updated_at_utc = now_iso
            for line in self._lines_for(order.order_reference):
                if line.line_number in (adjustment.line_number,):
                    line.revision += 1
            self._sync(order.order_reference)
            self._append_event(
                "adjustment_corrected",
                order.order_reference,
                adjustment.adjustment_reference,
                {
                    "correction_reason_code": reason,
                    "changed_fields": ",".join(sorted(changes.keys())),
                    "quantity": adjustment.quantity,
                    "amount_usd": adjustment.amount_usd,
                },
            )
            return {
                "adjustment": adjustment.model_dump(),
                "order": self._order_snapshot(order),
            }

        return self._txn(action)

    @tool
    def reverse_adjustment(
        self,
        adjustment_reference: str,
        reversal_reason_code: str,
        reversal_note: Optional[str] = None,
    ) -> dict:
        """Reverse a live adjustment, releasing its quantity and refunded money.

        The adjustment becomes reversed with a reversal block attached and stays readable
        with its correction history; its quantity returns to the line's refundable
        quantity, refunded_usd drops by its amount and the statuses recompute. A live
        adjustment may not be reversed as confirmed_return_voided while its confirmed
        return is still live.

        Args:
            adjustment_reference: Adjustment to reverse, as shown on get_order, e.g. ADJ-0001.
            reversal_reason_code: One of confirmed_return_voided,
                adjustment_recorded_in_error, duplicate_adjustment, customer_reversed,
                amount_corrected_by_reversal.
            reversal_note: Optional explanation stored on the reversal block.

        Returns:
            adjustment with status reversed and its reversal block
            (reversal_reference, quantity_released, amount_released_usd), plus the order
            snapshot with the restored refunded_usd, statuses and line quantities.
        """

        def action():
            adjustment = self._require_adjustment(adjustment_reference)
            if adjustment.status == "reversed":
                raise _ToolError(
                    "adjustment_already_reversed",
                    f"Adjustment {adjustment.adjustment_reference} is already reversed.",
                    "adjustment_reference",
                )
            reason = _require_choice(
                reversal_reason_code, "reversal_reason_code", "reversal_reason_code"
            )
            note = (
                None
                if reversal_note is None
                else _require_str(reversal_note, "reversal_note", True)
            )
            record = self._require_confirmed_return(adjustment.confirmed_return_reference)
            if reason == "confirmed_return_voided" and record.peer_status == "live":
                raise _ToolError(
                    "confirmed_return_live",
                    f"Confirmed return {record.confirmed_return_reference} is live, so "
                    "confirmed_return_voided does not apply; use adjustment_recorded_in_error, "
                    "duplicate_adjustment, customer_reversed or amount_corrected_by_reversal.",
                    "reversal_reason_code",
                )
            now_iso = self._now_iso()
            adjustment.reversal = ReversalBlock(
                reversal_reference=self._next_reversal_reference(),
                reversal_reason_code=reason,
                reversal_note=note,
                reversed_at_utc=now_iso,
                quantity_released=adjustment.quantity,
                amount_released_usd=adjustment.amount_usd,
            )
            adjustment.status = "reversed"
            adjustment.revision += 1
            order = self.config.orders[adjustment.order_reference]
            order.revision += 1
            order.updated_at_utc = now_iso
            for line in self._lines_for(order.order_reference):
                if line.line_number == adjustment.line_number:
                    line.revision += 1
            self._sync(order.order_reference)
            self._append_event(
                "adjustment_reversed",
                order.order_reference,
                adjustment.adjustment_reference,
                {
                    "reversal_reference": adjustment.reversal.reversal_reference,
                    "reversal_reason_code": reason,
                    "quantity_released": adjustment.quantity,
                    "amount_released_usd": adjustment.amount_usd,
                    "order_status": order.order_status,
                },
            )
            return {
                "adjustment": adjustment.model_dump(),
                "order": self._order_snapshot(order),
            }

        return self._txn(action)

    @tool
    def list_order_events(
        self,
        order_reference: Optional[str] = None,
        confirmed_return_reference: Optional[str] = None,
        adjustment_reference: Optional[str] = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict:
        """Read the append-only audit trail for an order, confirmed return or adjustment.

        At least one filter is required and filters combine with AND; unknown references
        are refused. Events come back in increasing occurred_at_utc and event_id order.

        Args:
            order_reference: Exact seller order reference such as FC-2291.
            confirmed_return_reference: Exact mirrored confirmed return reference.
            adjustment_reference: Exact adjustment reference such as ADJ-0001.
            page: 1-based page number, default 1.
            page_size: Rows per page, 1-100, default 20.

        Returns:
            data of events (event_id, event_type, occurred_at_utc, order_reference,
            subject_reference and detail) plus pagination {page, page_size, total,
            total_pages}.
        """
        try:
            if (
                order_reference is None
                and confirmed_return_reference is None
                and adjustment_reference is None
            ):
                raise _ToolError(
                    "missing_filter",
                    "Supply at least one of order_reference, confirmed_return_reference "
                    "or adjustment_reference.",
                    "order_reference",
                )
            subjects: List[str] = []
            if order_reference is not None:
                subjects.append(self._require_order(order_reference).order_reference)
            if confirmed_return_reference is not None:
                subjects.append(
                    self._require_confirmed_return(
                        confirmed_return_reference
                    ).confirmed_return_reference
                )
            if adjustment_reference is not None:
                subjects.append(
                    self._require_adjustment(adjustment_reference).adjustment_reference
                )
            rows: List[dict] = []
            for event in sorted(
                self.config.events.values(), key=lambda row: (row.occurred_at_utc, row.event_id)
            ):
                if order_reference is not None and event.order_reference != order_reference:
                    continue
                if adjustment_reference is not None and event.subject_reference != adjustment_reference:
                    continue
                if confirmed_return_reference is not None:
                    match = event.subject_reference == confirmed_return_reference
                    if not match:
                        adjustment = self.config.adjustments.get(event.subject_reference or "")
                        match = (
                            adjustment is not None
                            and adjustment.confirmed_return_reference
                            == confirmed_return_reference
                        )
                    if not match:
                        continue
                rows.append(event.model_dump())
            page_rows, pagination = self._paginate(rows, page, page_size)
            return {"data": page_rows, "pagination": pagination}
        except _ToolError as exc:
            return exc.payload


TOOL_CLASS = OrderLedger
