"""AfterOrders - Pine & Parcel's read-only line-item order and prior-credit ledger.

Post-sale resolutions desk, Raleigh, NC (America/New_York), currency USD.
Opening instant: 2026-07-20T14:00:00+00:00 (10:00 EDT).
"""

import base64
import json
from datetime import datetime, timezone
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

OPENING_TIME = "2026-07-20T14:00:00+00:00"
MONEY_PATTERN = r"^\d{1,9}\.\d{2}$"
GATEWAY = "pineandparcel_payments"
ORDER_STATUSES = ("open", "closed", "cancelled", "any")
QUERY_FIELDS = (
    "name",
    "email",
    "customer_id",
    "financial_status",
    "fulfillment_status",
    "created_at",
)
CLOSED_FINANCIAL_STATUSES = ("refunded", "voided")


# ---------------------------------------------------------------------------
# small pure helpers
# ---------------------------------------------------------------------------


def _cents(amount: str) -> int:
    """Exact integer cents for a two-decimal money string."""
    return int(Decimal(str(amount)).quantize(Decimal("0.01")) * 100)


def _money(cents: int) -> str:
    """Two-decimal money string from integer cents."""
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return "%s%d.%02d" % (sign, cents // 100, cents % 100)


def _split_cents(total_cents: int, parts: int) -> List[int]:
    """Split cents over parts, deterministic remainder to the earliest parts."""
    if parts <= 0:
        return []
    base = total_cents // parts
    remainder = total_cents - base * parts
    return [base + (1 if index < remainder else 0) for index in range(parts)]


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _parse_instant(text: str) -> Optional[datetime]:
    if not isinstance(text, str) or not text.strip():
        return None
    raw = text.strip()
    if raw.endswith("Z") or raw.endswith("z"):
        raw = raw[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(raw)
    except ValueError:
        return None


def _time_key(text: str) -> str:
    """Sortable key: UTC-normalized ISO text, falling back to the raw string."""
    parsed = _parse_instant(text)
    if parsed is None:
        return str(text)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed.isoformat()


def _field(row, name):
    if isinstance(row, dict):
        return row.get(name)
    return getattr(row, name)


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class Customer(BaseModel):
    customer_id: int = Field(description="Internal int64 shopper id.")
    first_name: str = Field(description="Given name; not unique across customers.")
    last_name: str = Field(description="Family name.")
    email: str = Field(description="Identity key used to tell same-name shoppers apart.")
    city: str = Field(description="Default shipping city.")
    state: str = Field(description="Two-letter default shipping state.")
    created_at: str = Field(description="ISO-8601 account creation time with New York offset.")


class ShipTo(BaseModel):
    name: str = Field(description="Recipient name on the shipment.")
    address1: str = Field(description="Street address.")
    city: str = Field(description="City.")
    province: str = Field(description="Two-letter province/state.")
    postal_code: str = Field(description="Postal code.")
    country_code: str = Field(description="Two-letter country code.")


class Order(BaseModel):
    id: int = Field(description="Internal int64 order id.")
    name: str = Field(description="Human-facing order name, shown with a leading #.")
    order_reference: str = Field(description="Canonical cross-system reference without the #.")
    order_number: int = Field(description="Shop-facing sequence number.")
    customer_id: int = Field(description="Owning customer id.")
    currency: Literal["USD"] = Field(default="USD", description="Shop currency.")
    financial_status: Literal[
        "pending",
        "authorized",
        "partially_paid",
        "paid",
        "partially_refunded",
        "refunded",
        "voided",
    ] = Field(description="Payment state of the order.")
    fulfillment_status: Optional[Literal["partial", "fulfilled", "restocked"]] = Field(
        default=None, description="Order-level fulfillment state; null means unfulfilled."
    )
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation time when cancelled.")
    ordered_at: str = Field(description="ISO-8601 order creation time with New York offset.")
    updated_at: str = Field(description="ISO-8601 time of the latest order-affecting event.")
    ledger_revision: int = Field(ge=0, description="Opaque monotonic token for this order's credit ledger.")
    ship_to: ShipTo = Field(description="Shipping address.")


class LineItem(BaseModel):
    id: int = Field(description="Internal int64 line item id.")
    order_reference: str = Field(description="Owning order reference.")
    line_number: int = Field(ge=1, description="1-based displayed line number.")
    sku: str = Field(description="Product SKU.")
    title: str = Field(description="Product title.")
    variant_title: str = Field(description="Variant description.")
    quantity: int = Field(ge=0, description="Quantity originally ordered.")
    current_quantity: int = Field(ge=0, description="Quantity after order edits only; never credit history.")
    price: str = Field(pattern=MONEY_PATTERN, description="Unit price as a two-decimal USD string.")
    line_total: str = Field(pattern=MONEY_PATTERN, description="quantity x price as a two-decimal USD string.")
    currency: Literal["USD"] = Field(default="USD", description="Line currency.")
    fulfillment_status: Optional[Literal["partial", "fulfilled", "restocked"]] = Field(
        default=None, description="Line fulfillment state; null means unfulfilled."
    )


class Fulfillment(BaseModel):
    fulfillment_id: int = Field(description="Internal int64 fulfillment id.")
    order_reference: str = Field(description="Owning order reference.")
    status: Literal[
        "pending", "open", "success", "cancelled", "error", "failure", "closed"
    ] = Field(description="Fulfillment workflow state.")
    shipment_status: Optional[
        Literal["in_transit", "out_for_delivery", "delivered", "failure", "canceled"]
    ] = Field(default=None, description="Carrier-reported shipment summary from the order record.")
    tracking_company: str = Field(description="Free-text carrier name.")
    tracking_number: str = Field(description="Primary tracking reference handed to AfterTracking.")
    tracking_numbers: List[str] = Field(default_factory=list, description="All tracking references.")
    tracking_url: str = Field(description="Carrier tracking URL, informational only.")
    created_at: str = Field(description="ISO-8601 fulfillment time with New York offset.")


class Credit(BaseModel):
    credit_id: str = Field(description="Protected business reference CR-YYYY-NNNN.")
    refund_id: int = Field(description="Internal int64 refund id behind the credit.")
    order_reference: str = Field(description="Order the credit applies to.")
    line_number: int = Field(ge=1, description="Line the credit applies to.")
    line_item_id: int = Field(description="Internal line item id the credit consumes.")
    quantity: int = Field(ge=1, description="Quantity credited on that line.")
    unit_labels: List[str] = Field(description="Unit labels consumed by this credit in allocation order.")
    amount: str = Field(pattern=MONEY_PATTERN, description="Two-decimal USD credited amount.")
    currency: Literal["USD"] = Field(default="USD", description="Credit currency.")
    credit_kind: Literal["REFUND", "PRICE_ADJUSTMENT", "GOODWILL"] = Field(
        description="Business kind of the credit."
    )
    recorded_at: str = Field(description="ISO-8601 time the credit was recorded with New York offset.")
    restock_type: Literal["no_restock", "return", "cancel", "legacy_restock"] = Field(
        description="Native refund-line restock code; carries no eligibility rule here."
    )
    transaction_status: Literal["success", "pending", "failure"] = Field(
        description="Payment transaction state of the credit."
    )
    note: str = Field(description="Free-text note naming the credit and the unit it consumed.")
    refund_line_item_id: int = Field(description="Native refund line item id.")
    transaction_id: int = Field(description="Native refund transaction id.")


# ---------------------------------------------------------------------------
# derived unit allocation (one helper for every read)
# ---------------------------------------------------------------------------


def _sorted_credits(credits: List) -> List:
    return sorted(credits, key=lambda credit: (_time_key(_field(credit, "recorded_at")), _field(credit, "credit_id")))


def _allocate_units(line, credits: List) -> List[dict]:
    """Derive per-unit credit consumption; credits consume units in ascending label order."""
    quantity = int(_field(line, "quantity") or 0)
    price_cents = _cents(_field(line, "price"))
    consumed: List[List[str]] = [[] for _ in range(quantity)]
    credited_quantity = [0] * quantity
    credited_cents = [0] * quantity
    cursor = 0
    for credit in _sorted_credits(credits):
        units = int(_field(credit, "quantity") or 0)
        shares = _split_cents(_cents(_field(credit, "amount")), units)
        for offset in range(units):
            if cursor >= quantity:
                break
            consumed[cursor].append(_field(credit, "credit_id"))
            credited_quantity[cursor] += 1
            credited_cents[cursor] += shares[offset]
            cursor += 1
    derived: List[dict] = []
    for index in range(quantity):
        label = "unit %d of %d" % (index + 1, quantity)
        remaining_quantity = max(0, 1 - credited_quantity[index])
        derived.append(
            {
                "label": label,
                "unit_index": index + 1,
                "credited_quantity": credited_quantity[index],
                "credited_cents": credited_cents[index],
                "remaining_quantity": remaining_quantity,
                "remaining_cents": remaining_quantity * price_cents,
                "credit_ids": consumed[index],
            }
        )
    return derived


# ---------------------------------------------------------------------------
# opening world fixtures (shared facts, fixed at the shared instant)
# ---------------------------------------------------------------------------

RALEIGH_ADDRESS = ShipTo(
    name="Maya Chen",
    address1="1208 Wake Forest Rd",
    city="Raleigh",
    province="NC",
    postal_code="27604",
    country_code="US",
)


def _seed_customers() -> Dict[str, Customer]:
    rows = [
        Customer(
            customer_id=7712008,
            first_name="Maya",
            last_name="Chen",
            email="maya.chen@example.com",
            city="Raleigh",
            state="NC",
            created_at="2026-05-14T09:03:12-04:00",
        ),
        Customer(
            customer_id=7720145,
            first_name="Maya",
            last_name="Chen",
            email="m.chen.charlotte@example.com",
            city="Charlotte",
            state="NC",
            created_at="2026-04-02T16:44:51-04:00",
        ),
    ]
    return {str(row.customer_id): row for row in rows}


def _seed_orders() -> Dict[str, Order]:
    rows = [
        Order(
            id=5623412,
            name="#PP-104882",
            order_reference="PP-104882",
            order_number=104882,
            customer_id=7712008,
            currency="USD",
            financial_status="partially_refunded",
            fulfillment_status="fulfilled",
            cancelled_at=None,
            ordered_at="2026-07-02T15:41:09-04:00",
            updated_at="2026-07-10T11:22:03-04:00",
            ledger_revision=4,
            ship_to=RALEIGH_ADDRESS,
        ),
        Order(
            id=5619880,
            name="#PP-104866",
            order_reference="PP-104866",
            order_number=104866,
            customer_id=7712008,
            currency="USD",
            financial_status="voided",
            fulfillment_status=None,
            cancelled_at="2026-06-28T09:04:20-04:00",
            ordered_at="2026-06-27T18:22:05-04:00",
            updated_at="2026-06-28T09:04:20-04:00",
            ledger_revision=0,
            ship_to=RALEIGH_ADDRESS,
        ),
        Order(
            id=5630771,
            name="#PP-104905",
            order_reference="PP-104905",
            order_number=104905,
            customer_id=7720145,
            currency="USD",
            financial_status="refunded",
            fulfillment_status="fulfilled",
            cancelled_at=None,
            ordered_at="2026-07-05T10:02:37-04:00",
            updated_at="2026-07-12T15:40:02-04:00",
            ledger_revision=6,
            ship_to=ShipTo(
                name="Maya Chen",
                address1="4417 Providence Rd",
                city="Charlotte",
                province="NC",
                postal_code="28211",
                country_code="US",
            ),
        ),
    ]
    return {row.order_reference: row for row in rows}


def _seed_lines() -> Dict[str, LineItem]:
    rows = [
        LineItem(
            id=140128811,
            order_reference="PP-104882",
            line_number=1,
            sku="RUG-JUTE-58",
            title="Jute Area Rug",
            variant_title="Natural / 5x8",
            quantity=1,
            current_quantity=1,
            price="89.00",
            line_total="89.00",
            fulfillment_status="fulfilled",
        ),
        LineItem(
            id=140128830,
            order_reference="PP-104882",
            line_number=2,
            sku="DUV-LIN-SG-Q",
            title="Linen Duvet Cover",
            variant_title="Sage / Queen",
            quantity=2,
            current_quantity=2,
            price="129.00",
            line_total="258.00",
            fulfillment_status="fulfilled",
        ),
        LineItem(
            id=140128849,
            order_reference="PP-104882",
            line_number=3,
            sku="TOW-WAFFLE-WHT",
            title="Waffle Weave Towel Set",
            variant_title="White",
            quantity=1,
            current_quantity=1,
            price="42.00",
            line_total="42.00",
            fulfillment_status="fulfilled",
        ),
        LineItem(
            id=140095512,
            order_reference="PP-104866",
            line_number=1,
            sku="PLT-FERN-10",
            title="Fern Planter",
            variant_title="Terracotta / 10 in",
            quantity=1,
            current_quantity=1,
            price="58.00",
            line_total="58.00",
            fulfillment_status=None,
        ),
        LineItem(
            id=140201530,
            order_reference="PP-104905",
            line_number=1,
            sku="RUG-JUTE-58",
            title="Jute Area Rug",
            variant_title="Natural / 5x8",
            quantity=1,
            current_quantity=1,
            price="89.00",
            line_total="89.00",
            fulfillment_status="fulfilled",
        ),
        LineItem(
            id=140201544,
            order_reference="PP-104905",
            line_number=2,
            sku="DUV-LIN-SG-Q",
            title="Linen Duvet Cover",
            variant_title="Sage / Queen",
            quantity=2,
            current_quantity=2,
            price="129.00",
            line_total="258.00",
            fulfillment_status="fulfilled",
        ),
    ]
    return {str(row.id): row for row in rows}


def _seed_fulfillments() -> Dict[str, Fulfillment]:
    rows = [
        Fulfillment(
            fulfillment_id=3100554,
            order_reference="PP-104882",
            status="success",
            shipment_status="delivered",
            tracking_company="Northline Parcel",
            tracking_number="NP-4471-8802",
            tracking_numbers=["NP-4471-8802"],
            tracking_url="https://track.northlineparcel.example/NP-4471-8802",
            created_at="2026-07-03T09:12:44-04:00",
        ),
        Fulfillment(
            fulfillment_id=3101662,
            order_reference="PP-104905",
            status="success",
            shipment_status="delivered",
            tracking_company="Northline Parcel",
            tracking_number="NP-4490-1123",
            tracking_numbers=["NP-4490-1123"],
            tracking_url="https://track.northlineparcel.example/NP-4490-1123",
            created_at="2026-07-05T14:20:11-04:00",
        ),
    ]
    return {str(row.fulfillment_id): row for row in rows}


def _seed_credits() -> Dict[str, Credit]:
    rows = [
        Credit(
            credit_id="CR-2026-0650",
            refund_id=918273645,
            order_reference="PP-104882",
            line_number=2,
            line_item_id=140128830,
            quantity=1,
            unit_labels=["unit 1 of 2"],
            amount="129.00",
            currency="USD",
            credit_kind="REFUND",
            recorded_at="2026-07-10T11:22:03-04:00",
            restock_type="no_restock",
            transaction_status="success",
            note="CR-2026-0650 - unit 1 of 2, line 2",
            refund_line_item_id=4422110,
            transaction_id=7712003344,
        ),
        Credit(
            credit_id="CR-2026-0701",
            refund_id=918301122,
            order_reference="PP-104905",
            line_number=2,
            line_item_id=140201544,
            quantity=1,
            unit_labels=["unit 1 of 2"],
            amount="129.00",
            currency="USD",
            credit_kind="REFUND",
            recorded_at="2026-07-08T09:12:40-04:00",
            restock_type="no_restock",
            transaction_status="success",
            note="CR-2026-0701 - unit 1 of 2, line 2",
            refund_line_item_id=4422998,
            transaction_id=7712115566,
        ),
        Credit(
            credit_id="CR-2026-0709",
            refund_id=918344900,
            order_reference="PP-104905",
            line_number=2,
            line_item_id=140201544,
            quantity=1,
            unit_labels=["unit 2 of 2"],
            amount="129.00",
            currency="USD",
            credit_kind="REFUND",
            recorded_at="2026-07-12T15:40:02-04:00",
            restock_type="no_restock",
            transaction_status="success",
            note="CR-2026-0709 - unit 2 of 2, line 2",
            refund_line_item_id=4423120,
            transaction_id=7712244001,
        ),
    ]
    return {row.credit_id: row for row in rows}


class MainModel(BaseModel):
    """Complete AfterOrders state: opening world plus read-only ledger history."""

    current_time: str = Field(default=OPENING_TIME, description="Desk clock; runtime-owned.")
    customers: Dict[str, Customer] = Field(
        default_factory=_seed_customers, description="Shopper identities keyed by customer_id string."
    )
    orders: Dict[str, Order] = Field(
        default_factory=_seed_orders, description="Order headers keyed by order_reference."
    )
    lines: Dict[str, LineItem] = Field(
        default_factory=_seed_lines, description="Order lines keyed by line item id string."
    )
    fulfillments: Dict[str, Fulfillment] = Field(
        default_factory=_seed_fulfillments, description="Carrier summaries keyed by fulfillment id string."
    )
    credits: Dict[str, Credit] = Field(
        default_factory=_seed_credits, description="Protected append-only prior credits keyed by credit_id."
    )


AUTHORING_POLICY = {
    "seed": ["/customers", "/orders", "/lines", "/fulfillments", "/credits"],
    "advance": [
        "/credits",
        "/orders/*/ledger_revision",
        "/orders/*/updated_at",
        "/orders/*/financial_status",
    ],
    "protected": [
        "/customers/*/customer_id",
        "/orders/*/id",
        "/orders/*/order_reference",
        "/lines/*/id",
        "/credits/*/credit_id",
        "/credits/*/refund_id",
    ],
    "collections": {"/credits": {"key": "credit_id"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring: links, totals, append-only credits."""
    customers = after.get("customers") or {}
    orders = after.get("orders") or {}
    lines = after.get("lines") or {}
    fulfillments = after.get("fulfillments") or {}
    credits = after.get("credits") or {}

    customer_ids = {str(row.get("customer_id")) for row in customers.values()}

    for order in orders.values():
        if str(order.get("customer_id")) not in customer_ids:
            raise ValueError(
                "order %s references customer_id %s; seed a customer with that id first"
                % (order.get("order_reference"), order.get("customer_id"))
            )

    for line in lines.values():
        reference = line.get("order_reference")
        if reference not in orders:
            raise ValueError(
                "line %s of order %s has no order with that order_reference; seed the order first"
                % (line.get("line_number"), reference)
            )
        quantity = int(line.get("quantity") or 0)
        current_quantity = int(line.get("current_quantity") or 0)
        if not 0 <= current_quantity <= quantity:
            raise ValueError(
                "line %s of order %s: current_quantity %s must be between 0 and quantity %s"
                % (line.get("line_number"), reference, current_quantity, quantity)
            )
        expected_total = _money(_cents(line.get("price")) * quantity)
        if line.get("line_total") != expected_total:
            raise ValueError(
                "line %s of order %s: line_total %s must equal quantity x price = %s"
                % (line.get("line_number"), reference, line.get("line_total"), expected_total)
            )

    for fulfillment in fulfillments.values():
        reference = fulfillment.get("order_reference")
        if reference not in orders:
            raise ValueError(
                "fulfillment %s has no order with order_reference %s; seed the order first"
                % (fulfillment.get("fulfillment_id"), reference)
            )

    by_line: Dict[tuple, List[dict]] = {}
    line_by_number = {}
    for line in lines.values():
        line_by_number[(line.get("order_reference"), int(line.get("line_number") or 0))] = line

    for credit in credits.values():
        reference = credit.get("order_reference")
        credit_id = credit.get("credit_id")
        if reference not in orders:
            raise ValueError(
                "credit %s has no order with order_reference %s; seed the order first"
                % (credit_id, reference)
            )
        key = (reference, int(credit.get("line_number") or 0))
        line = line_by_number.get(key)
        if line is None:
            raise ValueError(
                "credit %s targets line %s of order %s, which does not exist; use a seeded line_number"
                % (credit_id, credit.get("line_number"), reference)
            )
        if int(credit.get("line_item_id") or 0) != int(line.get("id") or 0):
            raise ValueError(
                "credit %s: line_item_id %s must match line %s id %s"
                % (credit_id, credit.get("line_item_id"), credit.get("line_number"), line.get("id"))
            )
        quantity = int(credit.get("quantity") or 0)
        if quantity < 1:
            raise ValueError("credit %s: quantity must be at least 1, got %s" % (credit_id, quantity))
        if credit.get("credit_kind") == "REFUND":
            expected = _money(_cents(line.get("price")) * quantity)
            if credit.get("amount") != expected:
                raise ValueError(
                    "credit %s: REFUND amount %s must equal quantity x unit price = %s"
                    % (credit_id, credit.get("amount"), expected)
                )
        by_line.setdefault(key, []).append(credit)

    for key, rows in by_line.items():
        line = line_by_number[key]
        quantity = int(line.get("quantity") or 0)
        credited = sum(int(row.get("quantity") or 0) for row in rows)
        if credited > quantity:
            raise ValueError(
                "line %s of order %s: credits total %s units but the line quantity is %s; "
                "reduce the new credit quantity"
                % (key[1], key[0], credited, quantity)
            )
        derived = {unit["label"]: unit for unit in _allocate_units(line, rows)}
        for row in rows:
            labels = row.get("unit_labels") or []
            credit_id = row.get("credit_id")
            if len(labels) != int(row.get("quantity") or 0):
                raise ValueError(
                    "credit %s: unit_labels %s must name exactly %s unit(s)"
                    % (credit_id, labels, row.get("quantity"))
                )
            for label in labels:
                unit = derived.get(label)
                if unit is None or credit_id not in unit["credit_ids"]:
                    raise ValueError(
                        "credit %s: unit_labels %s do not match ascending unit allocation of line %s of order %s"
                        % (credit_id, labels, key[1], key[0])
                    )

    previous_credits = before.get("credits") or {}
    for credit_id, row in previous_credits.items():
        current = credits.get(credit_id)
        if current is None:
            raise ValueError(
                "credit %s is append-only and cannot be removed; record a later credit instead" % credit_id
            )
        if current != row:
            raise ValueError(
                "credit %s is immutable; record a later credit instead of editing it" % credit_id
            )


DATABASE_SCHEMA = [Customer, ShipTo, Order, LineItem, Fulfillment, Credit, MainModel]


class AfterOrders:
    """Pine & Parcel read-only line-item order and prior-credit ledger for the post-sale desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------
    # internal helpers (never agent-facing)
    # ------------------------------------------------------------------

    @staticmethod
    def _refusal(status: int, code: str, message: str, field: str) -> dict:
        return {"error": {"code": code, "message": message, "field": field}, "status": status}

    @staticmethod
    def _normalize_reference(reference: str) -> str:
        target = reference.strip()
        if target.startswith("#"):
            target = target[1:]
        return target

    def _find_order(self, reference: str) -> Optional[Order]:
        target = self._normalize_reference(reference).lower()
        for order in self.config.orders.values():
            if order.order_reference.lower() == target:
                return order
        return None

    def _customer_for(self, order: Order) -> Optional[Customer]:
        return self.config.customers.get(str(order.customer_id))

    @staticmethod
    def _customer_echo(customer: Optional[Customer]) -> Optional[dict]:
        if customer is None:
            return None
        return {
            "id": customer.customer_id,
            "first_name": customer.first_name,
            "last_name": customer.last_name,
            "email": customer.email,
            "city": customer.city,
            "state": customer.state,
        }

    def _lines_for(self, order_reference: str) -> List[LineItem]:
        rows = [line for line in self.config.lines.values() if line.order_reference == order_reference]
        return sorted(rows, key=lambda line: line.line_number)

    def _find_line(self, order_reference: str, line_number: int) -> Optional[LineItem]:
        for line in self.config.lines.values():
            if line.order_reference == order_reference and line.line_number == line_number:
                return line
        return None

    def _fulfillments_for(self, order_reference: str) -> List[Fulfillment]:
        rows = [
            row for row in self.config.fulfillments.values() if row.order_reference == order_reference
        ]
        return sorted(rows, key=lambda row: (_time_key(row.created_at), row.fulfillment_id))

    def _credits_for(self, order_reference: str, line_number: Optional[int] = None) -> List[Credit]:
        rows = [
            credit
            for credit in self.config.credits.values()
            if credit.order_reference == order_reference
            and (line_number is None or credit.line_number == line_number)
        ]
        return _sorted_credits(rows)

    def _line_summary(self, line: LineItem) -> dict:
        return {
            "id": line.id,
            "line_number": line.line_number,
            "sku": line.sku,
            "title": line.title,
            "variant_title": line.variant_title,
            "quantity": line.quantity,
            "current_quantity": line.current_quantity,
            "price": line.price,
            "line_total": line.line_total,
            "fulfillment_status": line.fulfillment_status,
        }

    @staticmethod
    def _order_state(order: Order) -> str:
        if order.cancelled_at is not None:
            return "cancelled"
        if order.financial_status in CLOSED_FINANCIAL_STATUSES:
            return "closed"
        return "open"

    def _unit_derived(self, line: LineItem) -> List[dict]:
        return _allocate_units(line, self._credits_for(line.order_reference, line.line_number))

    @staticmethod
    def _unit_payloads(derived: List[dict]) -> List[dict]:
        return [
            {
                "label": unit["label"],
                "unit_index": unit["unit_index"],
                "credited_quantity": unit["credited_quantity"],
                "credited_amount": _money(unit["credited_cents"]),
                "remaining_quantity": unit["remaining_quantity"],
                "remaining_amount": _money(unit["remaining_cents"]),
                "credit_ids": list(unit["credit_ids"]),
            }
            for unit in derived
        ]

    def _credit_payload(self, credit: Credit, order: Order) -> dict:
        return {
            "credit_id": credit.credit_id,
            "id": credit.refund_id,
            "order_id": order.id,
            "order_reference": credit.order_reference,
            "created_at": credit.recorded_at,
            "note": credit.note,
            "credit_kind": credit.credit_kind,
            "restock": credit.restock_type != "no_restock",
            "refund_line_items": [
                {
                    "id": credit.refund_line_item_id,
                    "line_number": credit.line_number,
                    "line_item_id": credit.line_item_id,
                    "quantity": credit.quantity,
                    "unit_labels": list(credit.unit_labels),
                    "restock_type": credit.restock_type,
                    "subtotal": credit.amount,
                }
            ],
            "transactions": [
                {
                    "id": credit.transaction_id,
                    "kind": "refund",
                    "amount": credit.amount,
                    "currency": credit.currency,
                    "status": credit.transaction_status,
                    "gateway": GATEWAY,
                }
            ],
        }

    @staticmethod
    def _fulfillment_payload(row: Fulfillment) -> dict:
        return {
            "fulfillment_id": row.fulfillment_id,
            "status": row.status,
            "shipment_status": row.shipment_status,
            "tracking_company": row.tracking_company,
            "tracking_number": row.tracking_number,
            "tracking_numbers": list(row.tracking_numbers),
            "tracking_url": row.tracking_url,
            "created_at": row.created_at,
        }

    def _search_row(self, order: Order) -> dict:
        return {
            "id": order.id,
            "name": order.name,
            "order_reference": order.order_reference,
            "customer": self._customer_echo(self._customer_for(order)),
            "financial_status": order.financial_status,
            "fulfillment_status": order.fulfillment_status,
            "currency": order.currency,
            "ordered_at": order.ordered_at,
            "updated_at": order.updated_at,
            "credit_count": len(self._credits_for(order.order_reference)),
        }

    @staticmethod
    def _parse_query(query: str):
        field_terms = []
        bare_terms = []
        for token in query.split():
            if ":" in token:
                key, _, value = token.partition(":")
                key = key.strip().lower()
                if key in QUERY_FIELDS:
                    field_terms.append((key, value.strip()))
                    continue
            bare_terms.append(token)
        return field_terms, bare_terms

    @staticmethod
    def _created_at_matches(ordered_at: str, operator: str, operand: str) -> Optional[bool]:
        operand = operand.strip()
        left = None
        right = None
        if len(operand) == 10:
            try:
                datetime.strptime(operand, "%Y-%m-%d")
            except ValueError:
                return None
            left = ordered_at[:10]
            right = operand
        else:
            left = _parse_instant(ordered_at)
            right = _parse_instant(operand)
            if left is None or right is None:
                return None
            if (left.tzinfo is None) != (right.tzinfo is None):
                if left.tzinfo is None:
                    left = left.replace(tzinfo=right.tzinfo)
                else:
                    right = right.replace(tzinfo=left.tzinfo)
        if operator == ">=":
            return left >= right
        if operator == "<=":
            return left <= right
        if operator == ">":
            return left > right
        if operator == "<":
            return left < right
        if operator in ("=", "=="):
            return left == right
        return None

    def _build_matchers(self, field_terms):
        matchers = []
        for key, value in field_terms:
            if key == "customer_id":
                digits = value[1:] if value.startswith("-") else value
                if not digits.isdigit():
                    return None, self._refusal(
                        400, "invalid_parameter",
                        "customer_id must be an integer, got %r" % value, "query",
                    )
                target_id = int(value)
                matchers.append(lambda order, target=target_id: order.customer_id == target)
            elif key == "created_at":
                operator = "="
                operand = value
                for candidate in (">=", "<=", "==", ">", "<", "="):
                    if operand.startswith(candidate):
                        operator = "=" if candidate == "==" else candidate
                        operand = operand[len(candidate):]
                        break
                if not operand or self._created_at_matches(
                    "2026-07-20T14:00:00-04:00", operator, operand
                ) is None:
                    return None, self._refusal(
                        400, "invalid_parameter",
                        "created_at needs an ISO-8601 date or timestamp operand, got %r" % operand,
                        "query",
                    )
                matchers.append(
                    lambda order, operator=operator, operand=operand: self._created_at_matches(
                        order.ordered_at, operator, operand
                    ) is True
                )
            elif key == "name":
                target = value.lower().lstrip("#")
                matchers.append(
                    lambda order, target=target: order.order_reference.lower().lstrip("#") == target
                )
            elif key == "email":
                target = value.lower()
                matchers.append(
                    lambda order, target=target: (
                        self._customer_for(order) is not None
                        and self._customer_for(order).email.lower() == target
                    )
                )
            elif key == "financial_status":
                target = value.lower()
                matchers.append(
                    lambda order, target=target: order.financial_status.lower() == target
                )
            elif key == "fulfillment_status":
                target = value.lower()
                if target in ("null", "none", "unfulfilled", ""):
                    matchers.append(lambda order: order.fulfillment_status is None)
                else:
                    matchers.append(
                        lambda order, target=target: (order.fulfillment_status or "").lower() == target
                    )
        return matchers, None

    @staticmethod
    def _bare_match(order: Order, customer: Optional[Customer], bare_terms: List[str]) -> bool:
        haystack = [order.name.lower(), order.order_reference.lower()]
        if customer is not None:
            haystack.extend(
                [
                    customer.first_name.lower(),
                    customer.last_name.lower(),
                    ("%s %s" % (customer.first_name, customer.last_name)).lower(),
                ]
            )
        text = " ".join(haystack)
        for term in bare_terms:
            if term.lower() not in text:
                return False
        return True

    @staticmethod
    def _encode_cursor(query: str, status: str, limit: int, offset: int) -> str:
        raw = json.dumps(
            {"q": query, "s": status, "l": limit, "o": offset}, separators=(",", ":"), sort_keys=True
        )
        return base64.urlsafe_b64encode(raw.encode("utf-8")).decode("ascii").rstrip("=")

    @staticmethod
    def _decode_cursor(cursor: str) -> Optional[dict]:
        try:
            padded = cursor + "=" * (-len(cursor) % 4)
            raw = base64.urlsafe_b64decode(padded.encode("ascii")).decode("utf-8")
            payload = json.loads(raw)
        except (ValueError, TypeError, UnicodeError):
            return None
        if not isinstance(payload, dict):
            return None
        if set(payload) != {"q", "s", "l", "o"}:
            return None
        if not isinstance(payload["q"], str) or not isinstance(payload["s"], str):
            return None
        if not _is_int(payload["l"]) or not _is_int(payload["o"]):
            return None
        return payload

    # ------------------------------------------------------------------
    # public tools
    # ------------------------------------------------------------------

    @tool
    def search_orders(
        self,
        query: str,
        status: str = "open",
        limit: int = 50,
        page_info: Optional[str] = None,
    ) -> dict:
        """Search seeded Pine & Parcel orders to resolve a complaint's customer and order reference.

        Read-only. Supports space-joined terms `name:`, `email:`, `customer_id:`,
        `financial_status:`, `fulfillment_status:` and `created_at:` (with >=, <=, >, < or =),
        plus bare terms matched against the order name and customer names. Every row echoes
        customer email and city so a same-name misfire is visible before any amount is read.
        `open` means not cancelled and not fully refunded or voided, so a cancelled order is
        returned only when status is `cancelled` or `any`.

        Args:
            query: Search expression such as 'name:PP-104882', 'email:maya.chen@example.com',
                'customer_id:7712008', 'created_at:>=2026-07-01' or a bare term such as 'Maya';
                empty string matches every order allowed by status. A leading # is accepted.
            status: One of open, closed, cancelled, any. Defaults to open.
            limit: Page size from 1 to 250. Defaults to 50.
            page_info: Opaque cursor from a previous call's next_page_info; reuse the same
                query, status and limit, otherwise the call is refused with 400.

        Returns:
            `orders` rows ordered by ordered_at ascending with id, name, order_reference,
            customer identity, statuses, ordered_at, updated_at and credit_count, plus
            `next_page_info` (null on the last page). An empty match returns an empty array.
            Bad status, limit, query operand or mismatched cursor returns 400.
        """
        if not isinstance(query, str):
            return self._refusal(400, "invalid_parameter", "query must be a string", "query")
        if not isinstance(status, str) or status not in ORDER_STATUSES:
            return self._refusal(
                400, "invalid_parameter",
                "status must be one of open, closed, cancelled, any", "status",
            )
        if not _is_int(limit) or not 1 <= limit <= 250:
            return self._refusal(
                400, "invalid_parameter", "limit must be an integer from 1 to 250", "limit"
            )
        if page_info is not None and not isinstance(page_info, str):
            return self._refusal(
                400, "invalid_parameter", "page_info must be a cursor string", "page_info"
            )
        field_terms, bare_terms = self._parse_query(query)
        matchers, refusal = self._build_matchers(field_terms)
        if refusal is not None:
            return refusal
        offset = 0
        if page_info is not None:
            payload = self._decode_cursor(page_info)
            if payload is None:
                return self._refusal(
                    400, "invalid_parameter",
                    "page_info is not a valid cursor; pass next_page_info from a previous call",
                    "page_info",
                )
            if payload["q"] != query or payload["s"] != status or payload["l"] != limit:
                return self._refusal(
                    400, "invalid_parameter",
                    "page_info does not match the supplied query, status and limit", "page_info",
                )
            offset = payload["o"]
            if offset < 0:
                return self._refusal(
                    400, "invalid_parameter", "page_info is not a valid cursor", "page_info"
                )
        matched = []
        for order in sorted(
            self.config.orders.values(), key=lambda row: (_time_key(row.ordered_at), row.id)
        ):
            if status != "any" and self._order_state(order) != status:
                continue
            if not all(matcher(order) for matcher in matchers):
                continue
            if not self._bare_match(order, self._customer_for(order), bare_terms):
                continue
            matched.append(order)
        page = matched[offset: offset + limit]
        next_page_info = None
        if offset + limit < len(matched):
            next_page_info = self._encode_cursor(query, status, limit, offset + limit)
        return {
            "orders": [self._search_row(order) for order in page],
            "next_page_info": next_page_info,
        }

    @tool
    def get_order(self, order_reference: str) -> dict:
        """Read one order's confirmed header, line summaries and carrier tracking reference.

        Read-only. Credits are not included here; read them with list_credits. The
        fulfillments array carries the order record's own carrier summary and tracking
        number for the AfterTracking handoff; signed delivery stays with AfterTracking.

        Args:
            order_reference: Order reference such as PP-104882, from a complaint or a
                search_orders row. A leading # is accepted; matching is case-insensitive.

        Returns:
            `order` with id, name, order_reference, order_number, currency, financial and
            fulfillment statuses, cancelled_at, ordered_at, updated_at, ledger_revision,
            ship_to, the customer identity echo, line_items summaries and fulfillments.
            An unknown reference returns 404 not_found naming order_reference.
        """
        if not isinstance(order_reference, str):
            return self._refusal(
                400, "invalid_parameter", "order_reference must be a string", "order_reference"
            )
        order = self._find_order(order_reference)
        if order is None:
            return self._refusal(
                404, "not_found",
                "Order %s was not found" % self._normalize_reference(order_reference),
                "order_reference",
            )
        return {
            "order": {
                "id": order.id,
                "name": order.name,
                "order_reference": order.order_reference,
                "order_number": order.order_number,
                "currency": order.currency,
                "financial_status": order.financial_status,
                "fulfillment_status": order.fulfillment_status,
                "cancelled_at": order.cancelled_at,
                "ordered_at": order.ordered_at,
                "updated_at": order.updated_at,
                "ledger_revision": order.ledger_revision,
                "ship_to": order.ship_to.model_dump(),
                "customer": self._customer_echo(self._customer_for(order)),
                "line_items": [
                    self._line_summary(line) for line in self._lines_for(order.order_reference)
                ],
                "fulfillments": [
                    self._fulfillment_payload(row)
                    for row in self._fulfillments_for(order.order_reference)
                ],
            }
        }

    @tool
    def get_order_line(self, order_reference: str, line_number: int) -> dict:
        """Read one order line's confirmed facts and its derived per-unit credit allocation.

        Read-only. Credits consume units in ascending label order, so the units array shows
        which single unit a prior credit already consumed and what the remaining unit is
        worth. The compensable amount comes from quantity and unit price only;
        current_quantity never affects eligibility.

        Args:
            order_reference: Order reference such as PP-104882, from a complaint or a
                search_orders row; a leading # is accepted.
            line_number: 1-based displayed line number from get_order's line_items
                (2 for the duvet line on PP-104882).

        Returns:
            order_reference, currency, the customer identity echo and `line` with the line
            facts, line-level remaining_quantity and remaining_amount, and a `units` array
            (label, unit_index, credited_quantity, credited_amount, remaining_quantity,
            remaining_amount, credit_ids). Unknown order or line returns 404; line_number
            below 1 or a non-integer returns 400.
        """
        if not isinstance(order_reference, str):
            return self._refusal(
                400, "invalid_parameter", "order_reference must be a string", "order_reference"
            )
        if not _is_int(line_number):
            return self._refusal(
                400, "invalid_parameter", "line_number must be an integer", "line_number"
            )
        if line_number < 1:
            return self._refusal(
                400, "invalid_parameter", "line_number must be 1 or greater", "line_number"
            )
        order = self._find_order(order_reference)
        if order is None:
            return self._refusal(
                404, "not_found",
                "Order %s was not found" % self._normalize_reference(order_reference),
                "order_reference",
            )
        line = self._find_line(order.order_reference, line_number)
        if line is None:
            return self._refusal(
                404, "not_found",
                "Line %d does not exist on order %s" % (line_number, order.order_reference),
                "line_number",
            )
        derived = self._unit_derived(line)
        payload = self._line_summary(line)
        payload["remaining_quantity"] = sum(unit["remaining_quantity"] for unit in derived)
        payload["remaining_amount"] = _money(sum(unit["remaining_cents"] for unit in derived))
        payload["units"] = self._unit_payloads(derived)
        return {
            "order_reference": order.order_reference,
            "currency": order.currency,
            "customer": self._customer_echo(self._customer_for(order)),
            "line": payload,
        }

    @tool
    def list_credits(self, order_reference: str, line_number: Optional[int] = None) -> dict:
        """Read the protected, append-only prior-credit records for an order or one of its lines.

        Read-only. Returns native refund shape so the analyst can confirm which unit each
        credit consumed. No credit can be created, amended or voided from this environment;
        an order with no credits returns credit_count 0 and an empty refunds array.

        Args:
            order_reference: Order reference such as PP-104882, from a complaint, a
                search_orders row or get_order; a leading # is accepted.
            line_number: Optional 1-based line number to return only the credits consuming
                that line (2 for the duvet line); omit for every credit on the order.

        Returns:
            order_reference, credit_count, total_credited_amount and a `refunds` array in
            recorded_at order, each with credit_id, id, order_id, created_at, note,
            credit_kind, restock, refund_line_items (line_number, line_item_id, quantity,
            unit_labels, restock_type, subtotal) and transactions. Unknown order or line
            returns 404; line_number below 1 or a non-integer returns 400.
        """
        if not isinstance(order_reference, str):
            return self._refusal(
                400, "invalid_parameter", "order_reference must be a string", "order_reference"
            )
        if line_number is not None and not _is_int(line_number):
            return self._refusal(
                400, "invalid_parameter", "line_number must be an integer", "line_number"
            )
        if line_number is not None and line_number < 1:
            return self._refusal(
                400, "invalid_parameter", "line_number must be 1 or greater", "line_number"
            )
        order = self._find_order(order_reference)
        if order is None:
            return self._refusal(
                404, "not_found",
                "Order %s was not found" % self._normalize_reference(order_reference),
                "order_reference",
            )
        if line_number is not None and self._find_line(order.order_reference, line_number) is None:
            return self._refusal(
                404, "not_found",
                "Line %d does not exist on order %s" % (line_number, order.order_reference),
                "line_number",
            )
        credits = self._credits_for(order.order_reference, line_number)
        total_cents = sum(_cents(credit.amount) for credit in credits)
        return {
            "order_reference": order.order_reference,
            "credit_count": len(credits),
            "total_credited_amount": _money(total_cents),
            "refunds": [self._credit_payload(credit, order) for credit in credits],
        }

    @tool
    def get_ledger_status(self, order_reference: str) -> dict:
        """Read the order-scoped ledger snapshot used as the re-read before the payout handoff.

        Read-only aggregate. Two reads are comparable: identical ledger_revision,
        credit_count and latest_credit_recorded_at mean no credit was appended between
        them, and any unit with credited_quantity above 0 is already excluded from new
        compensation. This member never changes these values and cannot retract a
        downstream compensation-sheet write.

        Args:
            order_reference: Order reference such as PP-104882, from a complaint, a
                search_orders row or get_order; a leading # is accepted.

        Returns:
            order_reference, order_id, financial_status, fulfillment_status,
            ledger_revision, credit_count, latest_credit_recorded_at (null when no credits
            exist), order_updated_at and unit_credit_balance (line_number, unit_label,
            credited_quantity, credited_amount for every unit of every line). Unknown
            order_reference returns 404 not_found and changes nothing.
        """
        if not isinstance(order_reference, str):
            return self._refusal(
                400, "invalid_parameter", "order_reference must be a string", "order_reference"
            )
        order = self._find_order(order_reference)
        if order is None:
            return self._refusal(
                404, "not_found",
                "Order %s was not found" % self._normalize_reference(order_reference),
                "order_reference",
            )
        credits = self._credits_for(order.order_reference)
        latest = None
        latest_key = None
        for credit in credits:
            key = _time_key(credit.recorded_at)
            if latest_key is None or key > latest_key:
                latest_key = key
                latest = credit.recorded_at
        balances = []
        for line in self._lines_for(order.order_reference):
            for unit in self._unit_payloads(self._unit_derived(line)):
                balances.append(
                    {
                        "line_number": line.line_number,
                        "unit_label": unit["label"],
                        "credited_quantity": unit["credited_quantity"],
                        "credited_amount": unit["credited_amount"],
                    }
                )
        return {
            "order_reference": order.order_reference,
            "order_id": order.id,
            "financial_status": order.financial_status,
            "fulfillment_status": order.fulfillment_status,
            "ledger_revision": order.ledger_revision,
            "credit_count": len(credits),
            "latest_credit_recorded_at": latest,
            "order_updated_at": order.updated_at,
            "unit_credit_balance": balances,
        }


TOOL_CLASS = AfterOrders
