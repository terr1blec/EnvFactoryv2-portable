"""WebStore — the Larkspur College Bookshop's customer-facing online shop.

The e-commerce coordinator's console: public-safe browsing of mirrored FA26
edition/variant offers with USD prices, shopper carts with coupon arithmetic,
simulated payment capture into paid pickup orders, and the signed-in shopper's
order, pickup and refund-status read.
"""

import copy
import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional

try:
    from zoneinfo import ZoneInfo
except Exception:  # noqa: BLE001 - zoneinfo is unavailable before Python 3.9
    ZoneInfo = None

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Reference constants
# ---------------------------------------------------------------------------

try:
    SHOP_TZ = ZoneInfo("America/New_York") if ZoneInfo is not None else None
except Exception:  # noqa: BLE001 - tzdata may be absent in the sandbox
    SHOP_TZ = None

if SHOP_TZ is None:
    SHOP_TZ = timezone(timedelta(hours=-4), "America/New_York")

CURRENCY = "USD"
TIME_ZONE_NAME = "America/New_York"
COUNTER_HOURS = "09:00-17:00 local, Monday-Friday"

VARIANT_LABELS: Dict[str, str] = {
    "NEW": "New",
    "USED": "Used",
    "RENTAL": "Rent-a-copy",
}

PICKUP_LABELS: Dict[str, str] = {
    "AWAITING_STOCK": "Awaiting stock",
    "READY_FOR_PICKUP": "Ready for pickup",
    "PICKED_UP": "Picked up",
    "EXPIRED": "Pickup window expired",
    "RELEASED": "Hold released",
    "WITHDRAWN": "Hold withdrawn",
}

REFUND_LABELS: Dict[str, str] = {
    "REFUND_ISSUED": "Refund issued",
    "REFUND_DECLINED": "Refund not approved",
    "REFUND_PENDING": "Refund being reviewed",
    "WITHDRAWN": "Refund decision withdrawn",
}

DEFAULT_PAYMENT_METHOD = "Counter pay on pickup prepayment"

CENT = Decimal("0.01")
_MONEY_LIMIT = Decimal("1000000000000")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _parse_instant(value: str) -> datetime:
    """Parse an ISO-8601 instant; naive values are taken as UTC."""
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _parse_local_date(value: str) -> str:
    """Require an exact YYYY-MM-DD calendar date and return it unchanged."""
    if not isinstance(value, str):
        raise ValueError("not a calendar date")
    parsed = datetime.strptime(value, "%Y-%m-%d").date()
    if parsed.isoformat() != value:
        raise ValueError(f"not a calendar date: {value!r}")
    return value


def _cents_to_money(cents: int) -> str:
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def _parse_money_text(value: str) -> int:
    """Decimal USD text to integer cents; raises ValueError when unusable."""
    if not isinstance(value, str):
        raise ValueError("money must be a decimal USD string")
    try:
        amount = Decimal(value.strip())
    except Exception as exc:  # noqa: BLE001 - any Decimal failure is a refusal
        raise ValueError("money must be a decimal USD string") from exc
    if not amount.is_finite():
        raise ValueError("money must be finite")
    if abs(amount) >= _MONEY_LIMIT:
        raise ValueError("money is outside the supported range")
    try:
        rounded = amount.quantize(CENT, rounding=ROUND_HALF_UP)
        return int((rounded * 100).to_integral_value())
    except Exception as exc:  # noqa: BLE001 - any Decimal failure is a refusal
        raise ValueError("money must be a decimal USD string") from exc


def _to_cents(value: str) -> int:
    return _parse_money_text(value)


def _safe_cents(value) -> int:
    """Read-path money parsing that never raises: unusable text counts as zero."""
    try:
        return _parse_money_text(value)
    except Exception:  # noqa: BLE001 - a stored value is rendered, not validated, on read
        return 0


def _allocate_cents(total_cents: int, weights: List[int]) -> List[int]:
    """Split total_cents across weights proportionally; remainder by largest remainder."""
    weight_sum = sum(weights)
    if weight_sum <= 0 or total_cents <= 0:
        return [0 for _ in weights]
    shares: List[int] = []
    remainders: List[int] = []
    assigned = 0
    for weight in weights:
        raw = total_cents * weight
        share = raw // weight_sum
        shares.append(share)
        remainders.append(raw - share * weight_sum)
        assigned += share
    leftover = total_cents - assigned
    order = sorted(range(len(weights)), key=lambda i: (-remainders[i], i))
    for index in order[:leftover]:
        shares[index] += 1
    return shares


def _whole_int(value) -> Optional[int]:
    """Normalize one decoded JSON number to an int, or None when it is not whole."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isfinite(value) and value.is_integer():
            return int(value)
        return None
    return None


def _local_date_of(instant: str) -> str:
    return _parse_instant(instant).astimezone(SHOP_TZ).date().isoformat()


def _slug_name(name: str) -> str:
    return name.strip().lower().replace(" ", ".")


def _err(code: str, message: str, field=None, detail=None) -> dict:
    error = {"code": code, "message": message, "field": field}
    if detail is not None:
        error["detail"] = detail
    return {"error": error}


def _refund_public_label(code: str, withdrawn: bool = False) -> str:
    """Shopper-facing refund label; a withdrawn decision always reads as withdrawn."""
    if withdrawn:
        return REFUND_LABELS["WITHDRAWN"]
    return REFUND_LABELS.get(code, f"Refund status: {code}")


# ---------------------------------------------------------------------------
# Pydantic models
# ---------------------------------------------------------------------------

class ContactCorrection(BaseModel):
    corrected_at: str
    reason_code: str
    prior_contact_channel: str
    prior_destination: Optional[str] = None
    new_contact_channel: str
    new_destination: str


class ShopperAccount(BaseModel):
    shopper_reference: str
    display_name: str
    email: str
    contact_channel: Literal["EMAIL", "SMS"]
    destination: str
    phone: Optional[str] = None
    created_at: str
    status: Literal["ACTIVE", "CLOSED"] = "ACTIVE"
    contact_corrections: List[ContactCorrection] = Field(default_factory=list)


class CourseOffer(BaseModel):
    offer_reference: str
    term_code: str
    course_code: str
    course_title: str
    adoption_line_reference: str
    adoption_version_number: int
    alternate_edition_approved: bool = False
    edition_id: str
    isbn13: str
    edition_number: int
    work_title: str
    variant_code: Literal["NEW", "USED", "RENTAL"]
    price_usd: str
    price_effective_from: str
    standing: Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"] = "CURRENT"
    superseded_by_offer_reference: Optional[str] = None
    peer_recorded_at: str
    recorded_at: str


class DiscountScope(BaseModel):
    term_codes: List[str] = Field(default_factory=list)
    course_codes: List[str] = Field(default_factory=list)
    variant_codes: List[str] = Field(default_factory=list)
    isbn13s: List[str] = Field(default_factory=list)


class DiscountCode(BaseModel):
    model_config = ConfigDict(validate_default=True)

    code: str
    kind: Literal["PERCENT", "AMOUNT"]
    percent_off: Optional[float] = None
    amount_off_usd: Optional[str] = None
    currency: str = "USD"
    scope: DiscountScope = Field(default_factory=DiscountScope)
    minimum_subtotal_usd: Optional[str] = None
    redeem_by: Optional[str] = None
    max_redemptions: Optional[int] = None
    times_redeemed: int = 0
    status: Literal["ACTIVE", "RETIRED"] = "ACTIVE"
    created_at: str


class CartLine(BaseModel):
    line_number: int
    offer_reference: str
    edition_id: str
    isbn13: str
    edition_number: int
    work_title: str
    term_code: str = ""
    course_code: str = ""
    variant_code: Literal["NEW", "USED", "RENTAL"]
    quantity: int


class AppliedCode(BaseModel):
    code: str
    applicable: bool = False
    reason: Optional[str] = None
    discount_usd: str = "0.00"


class Cart(BaseModel):
    cart_reference: str
    shopper_reference: str
    status: Literal["OPEN", "CHECKED_OUT", "DISCARDED"] = "OPEN"
    lines: List[CartLine] = Field(default_factory=list)
    applied_codes: List[AppliedCode] = Field(default_factory=list)
    opened_at: str
    updated_at: str
    order_reference: Optional[str] = None


class OrderLine(BaseModel):
    line_number: int
    offer_reference: str
    edition_id: str
    isbn13: str
    edition_number: int
    work_title: str
    term_code: str = ""
    course_code: str = ""
    variant_code: Literal["NEW", "USED", "RENTAL"]
    quantity: int
    unit_price_usd: str
    line_total_usd: str


class OrderAppliedCode(BaseModel):
    code: str
    discount_usd: str


class OrderContact(BaseModel):
    customer_name: str
    contact_channel: Literal["EMAIL", "SMS"]
    destination: str


class OrderPayment(BaseModel):
    payment_reference: str
    amount_usd: str
    status: Literal["PAID"] = "PAID"
    captured_at: str
    method_label: str


class PaidOrder(BaseModel):
    order_reference: str
    display_name: str
    shopper_reference: str
    placed_at: str
    lines: List[OrderLine] = Field(default_factory=list)
    subtotal_usd: str
    discount_usd: str
    total_usd: str
    applied_code: Optional[OrderAppliedCode] = None
    contact: OrderContact
    fulfilment_method: Literal["PICKUP"] = "PICKUP"
    payment: OrderPayment
    financial_status: Literal["PAID"] = "PAID"
    contact_corrections: List[ContactCorrection] = Field(default_factory=list)
    created_at: str


class OrderLineHandover(BaseModel):
    order_reference: str
    line_number: int
    term_code: str = ""
    course_code: str = ""
    edition_id: str
    isbn13: str
    variant_code: Literal["NEW", "USED", "RENTAL"]
    quantity: int
    captured_amount_usd: str
    customer_name: str
    contact_channel: Literal["EMAIL", "SMS"]
    destination: str
    placed_at: str
    available_since: str
    correction_marker: int = 0


class HoldMirror(BaseModel):
    hold_reference: str
    order_reference: str
    line_number: int
    edition_id: str
    isbn13: str
    variant_code: Literal["NEW", "USED", "RENTAL"]
    quantity: int
    stock_position_version_number: int
    pickup_window_start_local: str
    pickup_window_end_local: str
    status: Literal["ISSUED", "COLLECTED", "EXPIRED", "RELEASED", "CANCELLED"]
    reason_code: str
    recorded_at: str
    recorded_instant: str
    superseded_at: Optional[str] = None
    corrections: List[ContactCorrection] = Field(default_factory=list)


class RefundMirror(BaseModel):
    refund_reference: str
    order_reference: str
    line_number: int
    amount_usd: str
    upstream_status_code: str
    public_label: str
    decided_at: str
    recorded_at: str
    recorded_instant: str
    withdrawn: bool = False
    reason_code: str
    superseded_at: Optional[str] = None


class TermReference(BaseModel):
    term_code: str
    classes_begin: str
    course_codes: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Opening world
# ---------------------------------------------------------------------------

_OPENING_INSTANT = "2026-07-20T14:00:00+00:00"
_OPENING_ISBN = "9781319492716"
_OPENING_EDITION_ID = "ED-BIOL201-4"
_OPENING_EDITION_NUMBER = 4
_OPENING_WORK_TITLE = "Cell Biology: Form and Function"
_OPENING_COURSE_TITLE = "Cell Biology"
_OPENING_TERM = "FA26"
_OPENING_COURSE = "BIOL 201"
_OPENING_ADOPTION_LINE = "ADP-FA26-BIOL201"

_OPENING_NAMES = [
    "Marisol Quintero",
    "Devon Achebe",
    "Priya Raman",
    "Owen Kessler",
    "Lucia Ferrante",
    "Marcus Bell",
    "Hannah Okafor",
    "Tomas Reyes",
    "Aisha Karim",
    "Ben Lindqvist",
    "Grace Whitfield",
    "Noah Petrakis",
    "Sofia Marchetti",
    "Elijah Brooks",
    "Nadia Haddad",
    "Colin Doyle",
    "Yuki Tanaka",
    "Rebecca Osei",
    "Julian Vance",
    "Amara Nwosu",
    "Peter Halvorsen",
    "Ines Cardoso",
    "Samuel Achterberg",
    "Leila Farouk",
    "Theo Lindgren",
    "Camila Duarte",
    "Jonah Weiss",
    "Rachel Kim",
    "Simone Baptiste",
]


def _build_opening() -> dict:
    """Deterministic opening world: the mirrored FA26 catalogue, the 29 paid
    online lines for the 4th edition NEW variant (Marisol's plus 28), her
    earlier returned USED line with its mirrored refund, and FALL10."""
    offers: Dict[str, dict] = {}
    for offset, (variant_code, price_usd) in enumerate(
        (("NEW", "89.95"), ("USED", "67.50"), ("RENTAL", "32.99")), start=1
    ):
        reference = f"OFR-{1000 + offset}"
        offers[reference] = {
            "offer_reference": reference,
            "term_code": _OPENING_TERM,
            "course_code": _OPENING_COURSE,
            "course_title": _OPENING_COURSE_TITLE,
            "adoption_line_reference": _OPENING_ADOPTION_LINE,
            "adoption_version_number": 1,
            "alternate_edition_approved": False,
            "edition_id": _OPENING_EDITION_ID,
            "isbn13": _OPENING_ISBN,
            "edition_number": _OPENING_EDITION_NUMBER,
            "work_title": _OPENING_WORK_TITLE,
            "variant_code": variant_code,
            "price_usd": price_usd,
            "price_effective_from": "2026-07-01T13:00:00+00:00",
            "standing": "CURRENT",
            "superseded_by_offer_reference": None,
            "peer_recorded_at": "2026-07-01T13:00:00+00:00",
            "recorded_at": "2026-07-01T13:10:00+00:00",
        }

    shoppers: Dict[str, dict] = {}
    for index, name in enumerate(_OPENING_NAMES, start=1):
        reference = f"SHP-{1000 + index}"
        email = f"{_slug_name(name)}@larkspur.edu"
        channel = "EMAIL"
        destination = email
        phone = None
        if index == 5:
            channel = "SMS"
            phone = "+18025550147"
            destination = phone
        shoppers[reference] = {
            "shopper_reference": reference,
            "display_name": name,
            "email": email,
            "contact_channel": channel,
            "destination": destination,
            "phone": phone,
            "created_at": "2026-07-01T12:00:00+00:00",
            "status": "ACTIVE",
            "contact_corrections": [],
        }

    orders: Dict[str, dict] = {}
    handovers: Dict[str, dict] = {}

    def add_order(order_reference, shopper_reference, placed_at, offer_reference,
                  variant_code, unit_price_usd, code, payment_number):
        shopper = shoppers[shopper_reference]
        offer = offers[offer_reference]
        unit_cents = _to_cents(unit_price_usd)
        discount_cents = _to_cents("10.00") if code else 0
        total_cents = unit_cents - discount_cents
        orders[order_reference] = {
            "order_reference": order_reference,
            "display_name": "#" + order_reference.split("-")[1],
            "shopper_reference": shopper_reference,
            "placed_at": placed_at,
            "lines": [
                {
                    "line_number": 1,
                    "offer_reference": offer_reference,
                    "edition_id": offer["edition_id"],
                    "isbn13": offer["isbn13"],
                    "edition_number": offer["edition_number"],
                    "work_title": offer["work_title"],
                    "term_code": offer["term_code"],
                    "course_code": offer["course_code"],
                    "variant_code": variant_code,
                    "quantity": 1,
                    "unit_price_usd": _cents_to_money(unit_cents),
                    "line_total_usd": _cents_to_money(unit_cents),
                }
            ],
            "subtotal_usd": _cents_to_money(unit_cents),
            "discount_usd": _cents_to_money(discount_cents),
            "total_usd": _cents_to_money(total_cents),
            "applied_code": (
                {"code": code, "discount_usd": _cents_to_money(discount_cents)}
                if code else None
            ),
            "contact": {
                "customer_name": shopper["display_name"],
                "contact_channel": shopper["contact_channel"],
                "destination": shopper["destination"],
            },
            "fulfilment_method": "PICKUP",
            "payment": {
                "payment_reference": f"PAY-{7000 + payment_number}",
                "amount_usd": _cents_to_money(total_cents),
                "status": "PAID",
                "captured_at": placed_at,
                "method_label": DEFAULT_PAYMENT_METHOD,
            },
            "financial_status": "PAID",
            "contact_corrections": [],
            "created_at": placed_at,
        }
        handovers[f"{order_reference}:1"] = {
            "order_reference": order_reference,
            "line_number": 1,
            "term_code": offer["term_code"],
            "course_code": offer["course_code"],
            "edition_id": offer["edition_id"],
            "isbn13": offer["isbn13"],
            "variant_code": variant_code,
            "quantity": 1,
            "captured_amount_usd": _cents_to_money(total_cents),
            "customer_name": shopper["display_name"],
            "contact_channel": shopper["contact_channel"],
            "destination": shopper["destination"],
            "placed_at": placed_at,
            "available_since": placed_at,
            "correction_marker": 0,
        }

    add_order("ORD-1001", "SHP-1001", "2026-07-02T15:30:00+00:00",
              "OFR-1002", "USED", "67.50", None, 1)
    for index in range(28):
        placed_at = (
            _parse_instant("2026-07-06T13:00:00+00:00") + timedelta(hours=11 * index)
        ).isoformat()
        add_order(f"ORD-{1002 + index}", f"SHP-{1002 + index}", placed_at,
                  "OFR-1001", "NEW", "89.95", "FALL10", 2 + index)
    add_order("ORD-1030", "SHP-1001", "2026-07-17T18:22:11+00:00",
              "OFR-1001", "NEW", "89.95", "FALL10", 30)

    refund_mirrors = {
        "REF-3001:1": {
            "refund_reference": "REF-3001",
            "order_reference": "ORD-1001",
            "line_number": 1,
            "amount_usd": "67.50",
            "upstream_status_code": "REFUND_ISSUED",
            "public_label": REFUND_LABELS["REFUND_ISSUED"],
            "decided_at": "2026-07-16T15:04:00+00:00",
            "recorded_at": "2026-07-16T16:00:00+00:00",
            "recorded_instant": "2026-07-16T16:00:00+00:00",
            "withdrawn": False,
            "reason_code": "DECISION_MIRRORED",
            "superseded_at": None,
        }
    }

    discount_codes = {
        "FALL10": {
            "code": "FALL10",
            "kind": "AMOUNT",
            "percent_off": None,
            "amount_off_usd": "10.00",
            "currency": "USD",
            "scope": {
                "term_codes": ["FA26"],
                "course_codes": [],
                "variant_codes": [],
                "isbn13s": [],
            },
            "minimum_subtotal_usd": "50.00",
            "redeem_by": "2026-08-31T04:00:00+00:00",
            "max_redemptions": 500,
            "times_redeemed": 29,
            "status": "ACTIVE",
            "created_at": "2026-07-01T13:00:00+00:00",
        }
    }

    return {
        "shopper_accounts": shoppers,
        "course_offers": offers,
        "discount_codes": discount_codes,
        "paid_orders": orders,
        "order_line_handovers": handovers,
        "refund_mirrors": refund_mirrors,
        "terms": [
            {
                "term_code": _OPENING_TERM,
                "classes_begin": "2026-08-31",
                "course_codes": [_OPENING_COURSE],
            }
        ],
    }


_OPENING: Dict[str, dict] = {
    "shopper_accounts": {},
    "course_offers": {},
    "discount_codes": {},
    "paid_orders": {},
    "order_line_handovers": {},
    "refund_mirrors": {},
    "terms": [],
}

try:
    _OPENING = _build_opening()
except Exception:  # noqa: BLE001 - the opening world must never block loading
    _OPENING = {
        "shopper_accounts": {},
        "course_offers": {},
        "discount_codes": {},
        "paid_orders": {},
        "order_line_handovers": {},
        "refund_mirrors": {},
        "terms": [],
    }


class MainModel(BaseModel):
    model_config = ConfigDict(validate_default=True)

    current_time: str = _OPENING_INSTANT
    shopper_seq: int = 1029
    offer_seq: int = 1003
    cart_seq: int = 5000
    order_seq: int = 1030
    payment_seq: int = 7030
    shopper_accounts: Dict[str, ShopperAccount] = Field(
        default_factory=lambda: copy.deepcopy(_OPENING["shopper_accounts"]))
    course_offers: Dict[str, CourseOffer] = Field(
        default_factory=lambda: copy.deepcopy(_OPENING["course_offers"]))
    discount_codes: Dict[str, DiscountCode] = Field(
        default_factory=lambda: copy.deepcopy(_OPENING["discount_codes"]))
    carts: Dict[str, Cart] = Field(default_factory=dict)
    paid_orders: Dict[str, PaidOrder] = Field(
        default_factory=lambda: copy.deepcopy(_OPENING["paid_orders"]))
    order_line_handovers: Dict[str, OrderLineHandover] = Field(
        default_factory=lambda: copy.deepcopy(_OPENING["order_line_handovers"]))
    hold_mirrors: Dict[str, HoldMirror] = Field(default_factory=dict)
    refund_mirrors: Dict[str, RefundMirror] = Field(
        default_factory=lambda: copy.deepcopy(_OPENING["refund_mirrors"]))
    terms: List[TermReference] = Field(
        default_factory=lambda: copy.deepcopy(_OPENING["terms"]))


AUTHORING_POLICY = {
    "seed": [
        "/shopper_accounts",
        "/course_offers",
        "/discount_codes",
        "/carts",
        "/paid_orders",
        "/order_line_handovers",
        "/hold_mirrors",
        "/refund_mirrors",
        "/terms",
    ],
    "advance": [],
    "protected": [
        "/current_time",
        "/shopper_seq",
        "/offer_seq",
        "/cart_seq",
        "/order_seq",
        "/payment_seq",
    ],
    "collections": {
        "/shopper_accounts": {
            "key": "shopper_reference",
            "counter": "/shopper_seq",
            "counter_prefix": "SHP-",
            "counter_offset": 0,
        },
        "/course_offers": {
            "key": "offer_reference",
            "counter": "/offer_seq",
            "counter_prefix": "OFR-",
            "counter_offset": 0,
        },
        "/discount_codes": {"key": "code"},
        "/carts": {
            "key": "cart_reference",
            "counter": "/cart_seq",
            "counter_prefix": "CRT-",
            "counter_offset": 0,
        },
        "/paid_orders": {
            "key": "order_reference",
            "counter": "/order_seq",
            "counter_prefix": "ORD-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host's path policy cannot express."""
    after_orders = after.get("paid_orders", {}) or {}
    after_shoppers = after.get("shopper_accounts", {}) or {}

    for order_ref, order in after_orders.items():
        shopper_ref = order.get("shopper_reference")
        if shopper_ref not in after_shoppers:
            raise ValueError(
                f"paid_orders/{order_ref}/shopper_reference: {shopper_ref!r} is not a "
                f"shopper account; add the account first or use an existing reference"
            )
        line_numbers = [line.get("line_number") for line in order.get("lines", [])]
        if len(line_numbers) != len(set(line_numbers)):
            raise ValueError(
                f"paid_orders/{order_ref}/lines: line_number values must be unique, "
                f"got {line_numbers}"
            )

    for handover_key, handover in (after.get("order_line_handovers", {}) or {}).items():
        order_ref = handover.get("order_reference")
        order = after_orders.get(order_ref)
        if order is None:
            raise ValueError(
                f"order_line_handovers/{handover_key}/order_reference: {order_ref!r} is not "
                f"a paid order; handover rows exist only for PAID orders"
            )
        if handover.get("line_number") not in [
            line.get("line_number") for line in order.get("lines", [])
        ]:
            raise ValueError(
                f"order_line_handovers/{handover_key}/line_number: "
                f"{handover.get('line_number')!r} is not a line of paid order {order_ref}"
            )

    for kind, key in (("hold_mirrors", "hold_reference"),
                      ("refund_mirrors", "refund_reference")):
        for mirror_key, mirror in (after.get(kind, {}) or {}).items():
            order = after_orders.get(mirror.get("order_reference"))
            if order is None:
                raise ValueError(
                    f"{kind}/{mirror_key}/order_reference: "
                    f"{mirror.get('order_reference')!r} is not a paid order"
                )
            if mirror.get("line_number") not in [
                line.get("line_number") for line in order.get("lines", [])
            ]:
                raise ValueError(
                    f"{kind}/{mirror_key}/line_number: {mirror.get('line_number')!r} is not "
                    f"a line of paid order {mirror.get('order_reference')}"
                )
            reference = mirror.get(key)
            if reference is None or not (
                mirror_key == reference or mirror_key.startswith(f"{reference}:")
            ):
                raise ValueError(
                    f"{kind}/{mirror_key}: row must be stored under its {key} value "
                    f"{reference!r}"
                )


# ---------------------------------------------------------------------------
# View helpers
# ---------------------------------------------------------------------------

def _offer_public_row(offer: CourseOffer) -> dict:
    return {
        "offer_reference": offer.offer_reference,
        "term_code": offer.term_code,
        "course_code": offer.course_code,
        "course_title": offer.course_title,
        "work_title": offer.work_title,
        "edition_id": offer.edition_id,
        "edition_number": offer.edition_number,
        "isbn13": offer.isbn13,
        "variant_code": offer.variant_code,
        "variant_label": VARIANT_LABELS[offer.variant_code],
        "price_usd": offer.price_usd,
        "price_effective_from": offer.price_effective_from,
    }


def _offer_staff_row(offer: CourseOffer) -> dict:
    row = _offer_public_row(offer)
    row.update(
        {
            "adoption_line_reference": offer.adoption_line_reference,
            "adoption_version_number": offer.adoption_version_number,
            "alternate_edition_approved": offer.alternate_edition_approved,
            "standing": offer.standing,
            "superseded_by_offer_reference": offer.superseded_by_offer_reference,
            "peer_recorded_at": offer.peer_recorded_at,
            "recorded_at": offer.recorded_at,
        }
    )
    return row


def _evaluate_code(config: MainModel, raw_code: str, offers: List[CourseOffer],
                   subtotal_cents: int):
    """Return (applicable, reason, discount_cents) for one code string."""
    code = (raw_code or "").strip().upper()
    record = config.discount_codes.get(code)
    if record is None:
        return False, "UNKNOWN_CODE", 0
    if record.status != "ACTIVE":
        return False, "RETIRED", 0
    now = _parse_instant(config.current_time)
    if record.redeem_by is not None and now > _parse_instant(record.redeem_by):
        return False, "EXPIRED", 0
    if record.max_redemptions is not None and record.times_redeemed >= record.max_redemptions:
        return False, "EXHAUSTED", 0
    if record.minimum_subtotal_usd is not None:
        if subtotal_cents < _safe_cents(record.minimum_subtotal_usd):
            return False, "MINIMUM_NOT_MET", 0
    scope = record.scope
    for offer in offers:
        if scope.term_codes and offer.term_code not in scope.term_codes:
            return False, "OUT_OF_SCOPE", 0
        if scope.course_codes and offer.course_code not in scope.course_codes:
            return False, "OUT_OF_SCOPE", 0
        if scope.variant_codes and offer.variant_code not in scope.variant_codes:
            return False, "OUT_OF_SCOPE", 0
        if scope.isbn13s and offer.isbn13 not in scope.isbn13s:
            return False, "OUT_OF_SCOPE", 0
    if record.kind == "PERCENT":
        percent = (Decimal(str(record.percent_off))
                   if record.percent_off is not None else Decimal(0))
        try:
            raw = (Decimal(subtotal_cents) * percent) / Decimal(100)
            discount_cents = int(raw.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        except Exception:  # noqa: BLE001 - a wild stored percentage caps at the subtotal
            discount_cents = subtotal_cents
    else:
        discount_cents = _safe_cents(record.amount_off_usd or "0")
    discount_cents = max(0, min(discount_cents, subtotal_cents))
    return True, None, discount_cents


def _cart_view(config: MainModel, cart: Cart) -> dict:
    """Live cart pricing: every line at its offer's current published price."""
    lines = []
    offers: List[CourseOffer] = []
    subtotal_cents = 0
    for line in sorted(cart.lines, key=lambda item: item.line_number):
        offer = config.course_offers.get(line.offer_reference)
        unit_cents = _safe_cents(offer.price_usd) if offer is not None else 0
        line_cents = unit_cents * line.quantity
        subtotal_cents += line_cents
        if offer is not None:
            offers.append(offer)
        lines.append(
            {
                "line_number": line.line_number,
                "offer_reference": line.offer_reference,
                "edition_id": line.edition_id,
                "isbn13": line.isbn13,
                "edition_number": line.edition_number,
                "work_title": line.work_title,
                "term_code": line.term_code,
                "course_code": line.course_code,
                "variant_code": line.variant_code,
                "variant_label": VARIANT_LABELS[line.variant_code],
                "quantity": line.quantity,
                "unit_price_usd": _cents_to_money(unit_cents),
                "line_total_usd": _cents_to_money(line_cents),
            }
        )
    applied = []
    winner = None
    discount_cents = 0
    for entry in cart.applied_codes:
        if winner is not None:
            applied.append({"code": entry.code, "applicable": False,
                            "reason": "STACKING_NOT_SUPPORTED", "discount_usd": "0.00"})
            continue
        applicable, reason, code_discount = _evaluate_code(
            config, entry.code, offers, subtotal_cents
        )
        if applicable:
            winner = entry.code
            discount_cents = code_discount
        applied.append(
            {
                "code": entry.code,
                "applicable": applicable,
                "reason": reason,
                "discount_usd": _cents_to_money(code_discount if applicable else 0),
            }
        )
    discount_cents = min(discount_cents, subtotal_cents)
    total_cents = subtotal_cents - discount_cents
    return {
        "cart_reference": cart.cart_reference,
        "shopper_reference": cart.shopper_reference,
        "status": cart.status,
        "lines": lines,
        "applied_codes": applied,
        "subtotal_usd": _cents_to_money(subtotal_cents),
        "discount_usd": _cents_to_money(discount_cents),
        "total_usd": _cents_to_money(total_cents),
        "opened_at": cart.opened_at,
        "updated_at": cart.updated_at,
        "order_reference": cart.order_reference,
    }


def _current_holds(config: MainModel, order_reference: str) -> List[HoldMirror]:
    holds = [
        hold for hold in config.hold_mirrors.values()
        if hold.order_reference == order_reference and hold.superseded_at is None
    ]
    holds.sort(key=lambda hold: (_parse_instant(hold.recorded_instant), hold.hold_reference))
    return holds


def _pickup_projection(config: MainModel, order: PaidOrder) -> dict:
    """Derived at read time only from the current HoldMirror."""
    holds = _current_holds(config, order.order_reference)
    if not holds:
        return {
            "status": "AWAITING_STOCK",
            "hold_reference": None,
            "pickup_window_start_local": None,
            "pickup_window_end_local": None,
            "held_edition_id": None,
            "held_variant_code": None,
            "held_quantity": None,
        }
    hold = holds[-1]
    today = _local_date_of(config.current_time)
    if hold.status == "ISSUED":
        status = "READY_FOR_PICKUP" if hold.pickup_window_end_local >= today else "EXPIRED"
    elif hold.status == "COLLECTED":
        status = "PICKED_UP"
    elif hold.status == "EXPIRED":
        status = "EXPIRED"
    elif hold.status == "RELEASED":
        status = "RELEASED"
    else:
        status = "WITHDRAWN"
    return {
        "status": status,
        "hold_reference": hold.hold_reference,
        "pickup_window_start_local": hold.pickup_window_start_local,
        "pickup_window_end_local": hold.pickup_window_end_local,
        "held_edition_id": hold.edition_id,
        "held_variant_code": hold.variant_code,
        "held_quantity": hold.quantity,
    }


def _refund_standing(config: MainModel, order_reference: str) -> List[dict]:
    rows = [
        refund for refund in config.refund_mirrors.values()
        if refund.order_reference == order_reference and refund.superseded_at is None
    ]
    rows.sort(key=lambda refund: (refund.line_number, refund.refund_reference))
    return [
        {
            "refund_reference": row.refund_reference,
            "line_number": row.line_number,
            "amount_usd": row.amount_usd,
            "upstream_status_code": row.upstream_status_code,
            "public_label": _refund_public_label(row.upstream_status_code, row.withdrawn),
            "decided_at": row.decided_at,
            "recorded_at": row.recorded_at,
            "withdrawn": row.withdrawn,
        }
        for row in rows
    ]


def _order_view(config: MainModel, order: PaidOrder) -> dict:
    return {
        "order_reference": order.order_reference,
        "display_name": order.display_name,
        "shopper_reference": order.shopper_reference,
        "placed_at": order.placed_at,
        "lines": [
            {
                "line_number": line.line_number,
                "offer_reference": line.offer_reference,
                "edition_id": line.edition_id,
                "isbn13": line.isbn13,
                "edition_number": line.edition_number,
                "work_title": line.work_title,
                "term_code": line.term_code,
                "course_code": line.course_code,
                "variant_code": line.variant_code,
                "quantity": line.quantity,
                "unit_price_usd": line.unit_price_usd,
                "line_total_usd": line.line_total_usd,
            }
            for line in sorted(order.lines, key=lambda item: item.line_number)
        ],
        "subtotal_usd": order.subtotal_usd,
        "discount_usd": order.discount_usd,
        "total_usd": order.total_usd,
        "applied_code": (
            {"code": order.applied_code.code, "discount_usd": order.applied_code.discount_usd}
            if order.applied_code is not None else None
        ),
        "contact": {
            "customer_name": order.contact.customer_name,
            "contact_channel": order.contact.contact_channel,
            "destination": order.contact.destination,
        },
        "fulfilment_method": order.fulfilment_method,
        "payment": {
            "payment_reference": order.payment.payment_reference,
            "amount_usd": order.payment.amount_usd,
            "status": order.payment.status,
            "captured_at": order.payment.captured_at,
            "method_label": order.payment.method_label,
        },
        "financial_status": order.financial_status,
        "pickup_projection": _pickup_projection(config, order),
        "refund_standing": _refund_standing(config, order.order_reference),
        "contact_corrections": [item.model_dump() for item in order.contact_corrections],
        "created_at": order.created_at,
    }


def _shopper_label_order(config: MainModel, order: PaidOrder) -> dict:
    projection = _pickup_projection(config, order)
    refunds = _refund_standing(config, order.order_reference)
    return {
        "order_reference": order.order_reference,
        "display_name": order.display_name,
        "placed_on": _local_date_of(order.placed_at),
        "lines": [
            {
                "edition_number": line.edition_number,
                "work_title": line.work_title,
                "variant_label": VARIANT_LABELS[line.variant_code],
                "quantity": line.quantity,
                "unit_price_usd": line.unit_price_usd,
            }
            for line in sorted(order.lines, key=lambda item: item.line_number)
        ],
        "subtotal_usd": order.subtotal_usd,
        "discount_usd": order.discount_usd,
        "total_usd": order.total_usd,
        "applied_coupon": order.applied_code.code if order.applied_code else None,
        "fulfilment_method": order.fulfilment_method,
        "payment_status": order.payment.status,
        "pickup_status": projection["status"],
        "pickup_label": PICKUP_LABELS[projection["status"]],
        "hold_reference": projection["hold_reference"],
        "pickup_window_start": projection["pickup_window_start_local"],
        "pickup_window_end": projection["pickup_window_end_local"],
        "refund_standing": [
            {
                "line_number": row["line_number"],
                "amount_usd": row["amount_usd"],
                "public_label": row["public_label"],
                "decided_on": _local_date_of(row["decided_at"]),
            }
            for row in refunds
        ],
    }


def _handover_view(row: OrderLineHandover) -> dict:
    return {
        "order_reference": row.order_reference,
        "line_number": row.line_number,
        "term_code": row.term_code,
        "course_code": row.course_code,
        "edition_id": row.edition_id,
        "isbn13": row.isbn13,
        "variant_code": row.variant_code,
        "quantity": row.quantity,
        "captured_amount_usd": row.captured_amount_usd,
        "customer_name": row.customer_name,
        "contact_channel": row.contact_channel,
        "destination": row.destination,
        "placed_at": row.placed_at,
        "available_since": row.available_since,
        "correction_marker": row.correction_marker,
    }


def _hold_mirror_view(config: MainModel, row: HoldMirror) -> dict:
    order = config.paid_orders.get(row.order_reference)
    return {
        "kind": "HOLD",
        "hold_reference": row.hold_reference,
        "order_reference": row.order_reference,
        "line_number": row.line_number,
        "edition_id": row.edition_id,
        "isbn13": row.isbn13,
        "variant_code": row.variant_code,
        "quantity": row.quantity,
        "stock_position_version_number": row.stock_position_version_number,
        "pickup_window_start_local": row.pickup_window_start_local,
        "pickup_window_end_local": row.pickup_window_end_local,
        "status": row.status,
        "reason_code": row.reason_code,
        "counter_event_at": row.recorded_instant,
        "recorded_at": row.recorded_at,
        "superseded_at": row.superseded_at,
        "pickup_projection": (
            _pickup_projection(config, order) if order is not None else None
        ),
    }


def _refund_mirror_view(row: RefundMirror) -> dict:
    return {
        "kind": "REFUND",
        "refund_reference": row.refund_reference,
        "order_reference": row.order_reference,
        "line_number": row.line_number,
        "amount_usd": row.amount_usd,
        "upstream_status_code": row.upstream_status_code,
        "public_label": _refund_public_label(row.upstream_status_code, row.withdrawn),
        "decided_at": row.decided_at,
        "recorded_at": row.recorded_at,
        "withdrawn": row.withdrawn,
        "reason_code": row.reason_code,
        "superseded_at": row.superseded_at,
    }


# ---------------------------------------------------------------------------
# Environment
# ---------------------------------------------------------------------------

class WebStore:
    """The Larkspur College Bookshop's customer-facing online shop."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers -------------------------------------------------

    def _candidate(self) -> MainModel:
        return MainModel(**self.config.model_dump())

    def _alloc(self, candidate, prefix: str, counter_name: str, collection) -> str:
        value = getattr(candidate, counter_name)
        while True:
            value += 1
            reference = f"{prefix}{value}"
            if reference not in collection:
                break
        setattr(candidate, counter_name, value)
        return reference

    def _alloc_payment(self, candidate: MainModel) -> str:
        taken = {order.payment.payment_reference
                 for order in candidate.paid_orders.values()}
        value = candidate.payment_seq
        while True:
            value += 1
            reference = f"PAY-{value}"
            if reference not in taken:
                break
        candidate.payment_seq = value
        return reference

    def _account_view(self, account: ShopperAccount) -> dict:
        return {
            "shopper_reference": account.shopper_reference,
            "display_name": account.display_name,
            "email": account.email,
            "contact_channel": account.contact_channel,
            "destination": account.destination,
            "phone": account.phone,
            "status": account.status,
            "contact_corrections": [item.model_dump() for item in account.contact_corrections],
            "created_at": account.created_at,
        }

    def _code_view(self, record: DiscountCode) -> dict:
        remaining = None
        if record.max_redemptions is not None:
            remaining = max(0, record.max_redemptions - record.times_redeemed)
        return {
            "code": record.code,
            "kind": record.kind,
            "percent_off": record.percent_off,
            "amount_off_usd": record.amount_off_usd,
            "currency": record.currency,
            "scope": record.scope.model_dump(),
            "minimum_subtotal_usd": record.minimum_subtotal_usd,
            "redeem_by": record.redeem_by,
            "max_redemptions": record.max_redemptions,
            "times_redeemed": record.times_redeemed,
            "redemptions_remaining": remaining,
            "status": record.status,
            "created_at": record.created_at,
        }

    def _require_shopper(self, shopper_reference: str):
        account = self.config.shopper_accounts.get(shopper_reference) \
            if isinstance(shopper_reference, str) else None
        if account is None:
            return None, _err("SHOPPER_NOT_FOUND",
                              "No shopper account with that reference.",
                              "shopper_reference")
        return account, None

    def _require_cart(self, cart_reference: str):
        cart = self.config.carts.get(cart_reference) \
            if isinstance(cart_reference, str) else None
        if cart is None:
            return None, _err("CART_NOT_FOUND", "No cart with that reference.",
                              "cart_reference")
        if cart.status != "OPEN":
            return None, _err("CART_NOT_OPEN", "Only an open cart can be changed.",
                              "cart_reference")
        return cart, None

    def _require_order_line(self, order_reference, line_number):
        order = self.config.paid_orders.get(order_reference) \
            if isinstance(order_reference, str) else None
        if order is None:
            return None, None, _err("LINE_NOT_A_PAID_ORDER_LINE",
                                    "No paid order line matches this order reference and "
                                    "line number.", "order_reference")
        number_value = _whole_int(line_number)
        if number_value is None:
            return None, None, _err("LINE_NOT_A_PAID_ORDER_LINE",
                                    "No paid order line matches this order reference and "
                                    "line number.", "line_number")
        for line in order.lines:
            if line.line_number == number_value:
                return order, line, None
        return None, None, _err("LINE_NOT_A_PAID_ORDER_LINE",
                                "No paid order line matches this order reference and "
                                "line number.", "order_reference")

    def _page_args(self, limit, offset):
        limit_value = _whole_int(limit)
        offset_value = _whole_int(offset)
        if limit_value is None or not 1 <= limit_value <= 100:
            return None, _err("INVALID_PAGE", "limit must be between 1 and 100.", "limit")
        if offset_value is None or offset_value < 0:
            return None, _err("INVALID_PAGE", "offset must be zero or greater.", "offset")
        return (limit_value, offset_value), None

    # -- shopper accounts -------------------------------------------------

    @tool
    def create_shopper_account(
        self,
        display_name: str,
        email: str,
        contact_channel: Literal["EMAIL", "SMS"],
        destination: str,
        phone: Optional[str] = None,
    ) -> dict:
        """Register the signed-in customer identity that will own a cart and paid orders.

        Creates an ACTIVE ShopperAccount at the current clock. Refuses, writing nothing,
        when an ACTIVE account already uses the email, when contact_channel is not EMAIL
        or SMS, or when destination is blank.

        Args:
            display_name: Customer name, shown as customer_name on the counter handover.
            email: Email address, unique among ACTIVE accounts.
            contact_channel: EMAIL or SMS.
            destination: Address for the channel (an email address or a phone number).
            phone: Optional phone number; omitted or null stores null.

        Returns:
            The stored account with shopper_reference, status, contact_corrections and
            created_at; open_cart uses shopper_reference.
        """
        if not isinstance(display_name, str) or not display_name.strip():
            return _err("INVALID_DISPLAY_NAME", "display_name must not be blank.",
                        "display_name")
        if not isinstance(email, str) or not email.strip():
            return _err("INVALID_EMAIL", "email must not be blank.", "email")
        if contact_channel not in ("EMAIL", "SMS"):
            return _err("INVALID_CONTACT_CHANNEL",
                        "contact_channel must be EMAIL or SMS.", "contact_channel")
        if not isinstance(destination, str) or not destination.strip():
            return _err("MISSING_DESTINATION",
                        "A destination is required for the selected contact channel.",
                        "destination")
        if phone is not None and not isinstance(phone, str):
            return _err("INVALID_PHONE", "phone must be a string when supplied.", "phone")

        wanted = email.strip().lower()
        for account in self.config.shopper_accounts.values():
            if account.status == "ACTIVE" and account.email.strip().lower() == wanted:
                return _err("EMAIL_IN_USE",
                            "An active account already uses this email address.", "email")

        candidate = self._candidate()
        reference = self._alloc(candidate, "SHP-", "shopper_seq",
                                candidate.shopper_accounts)
        candidate.shopper_accounts[reference] = ShopperAccount(
            shopper_reference=reference,
            display_name=display_name.strip(),
            email=email.strip(),
            contact_channel=contact_channel,
            destination=destination,
            phone=phone,
            created_at=candidate.current_time,
            status="ACTIVE",
            contact_corrections=[],
        )
        self.config = candidate
        return self._account_view(self.config.shopper_accounts[reference])

    @tool
    def correct_shopper_contact(
        self,
        shopper_reference: str,
        reason_code: str,
        contact_channel: Optional[Literal["EMAIL", "SMS"]] = None,
        destination: Optional[str] = None,
    ) -> dict:
        """Fix a mis-keyed contact channel or destination on an ACTIVE shopper account.

        Appends a correction holding the prior channel and destination, then stores the
        supplied values. Paid orders are untouched; use correct_order_contact for those.
        Refuses when the account is unknown or CLOSED, the channel is not EMAIL or SMS,
        destination is blank, or neither channel nor destination is supplied.

        Args:
            shopper_reference: Account key, e.g. SHP-1001.
            reason_code: Why the fix was made, e.g. MISKEYED_EMAIL or NEW_PHONE.
            contact_channel: New channel EMAIL or SMS; omit to keep the current one.
            destination: New address for the resolved channel; omit to keep the current one.

        Returns:
            The updated account with the full contact_corrections history.
        """
        account, error = self._require_shopper(shopper_reference)
        if error is not None:
            return error
        if account.status == "CLOSED":
            return _err("ACCOUNT_CLOSED",
                        "A closed account's contact cannot be corrected.",
                        "shopper_reference")
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _err("INVALID_REASON_CODE", "reason_code must not be blank.",
                        "reason_code")
        if contact_channel is None and destination is None:
            return _err("NOTHING_TO_CORRECT",
                        "Supply contact_channel, destination, or both.", "contact_channel")
        if contact_channel is not None and contact_channel not in ("EMAIL", "SMS"):
            return _err("INVALID_CONTACT_CHANNEL",
                        "contact_channel must be EMAIL or SMS.", "contact_channel")
        if destination is not None and (not isinstance(destination, str)
                                        or not destination.strip()):
            return _err("MISSING_DESTINATION",
                        "A destination is required for the selected contact channel.",
                        "destination")

        candidate = self._candidate()
        target = candidate.shopper_accounts[shopper_reference]
        new_channel = contact_channel if contact_channel is not None else target.contact_channel
        new_destination = destination if destination is not None else target.destination
        target.contact_corrections.append(
            ContactCorrection(
                corrected_at=candidate.current_time,
                reason_code=reason_code.strip(),
                prior_contact_channel=target.contact_channel,
                prior_destination=target.destination,
                new_contact_channel=new_channel,
                new_destination=new_destination,
            )
        )
        target.contact_channel = new_channel
        target.destination = new_destination
        self.config = candidate
        return self._account_view(self.config.shopper_accounts[shopper_reference])

    # -- catalogue mirror -------------------------------------------------

    @tool
    def mirror_course_offer(
        self,
        adoption_line_reference: str,
        adoption_version_number: int,
        term_code: str,
        course_code: str,
        course_title: str,
        edition_id: str,
        edition_number: int,
        isbn13: str,
        work_title: str,
        alternate_edition_approved: bool,
        variants: List[Dict[str, str]],
        peer_recorded_at: str,
    ) -> dict:
        """Mirror one CourseShelf FA26 adoption version into the storefront catalogue.

        Creates a CURRENT CourseOffer per supplied variant. CURRENT offers on the same
        adoption line whose variant is not supplied become WITHDRAWN; those replaced by a
        new offer for the same variant become SUPERSEDED and point at it. Refuses, writing
        nothing, when adoption_version_number is not greater than the highest already
        mirrored for that line, a price is not a positive USD amount, or a variant_code is
        outside NEW/USED/RENTAL.

        Args:
            adoption_line_reference: CourseShelf adoption line, e.g. ADP-FA26-BIOL201.
            adoption_version_number: Version of that line; must exceed every mirrored one.
            term_code: Term code, e.g. FA26.
            course_code: Course code, e.g. BIOL 201.
            course_title: Course title, e.g. Cell Biology.
            edition_id: Adopted edition identifier, e.g. ED-BIOL201-4.
            edition_number: Printed edition number of the adopted edition.
            isbn13: Printed ISBN-13 of the adopted edition, 13 digits.
            work_title: Work title, e.g. Cell Biology: Form and Function.
            alternate_edition_approved: Whether this version approves an alternate edition.
            variants: Sellable combinations, each {variant_code: NEW|USED|RENTAL,
                price_usd: decimal USD string such as "89.95"}.
            peer_recorded_at: ISO 8601 instant CourseShelf recorded the version; stored as
                the price effective instant and peer_recorded_at.

        Returns:
            offers: every offer touched by the mirror with offer_reference, variant_code,
            price_usd, standing and superseded_by_offer_reference.
        """
        version_number = _whole_int(adoption_version_number)
        if version_number is None or version_number < 1:
            return _err("INVALID_VERSION",
                        "adoption_version_number must be a whole number of 1 or more.",
                        "adoption_version_number")
        for field_name, value in (
            ("adoption_line_reference", adoption_line_reference),
            ("term_code", term_code),
            ("course_code", course_code),
            ("course_title", course_title),
            ("edition_id", edition_id),
            ("isbn13", isbn13),
            ("work_title", work_title),
        ):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_FIELD", f"{field_name} must not be blank.", field_name)
        edition_value = _whole_int(edition_number)
        if edition_value is None or edition_value < 1:
            return _err("INVALID_EDITION_NUMBER",
                        "edition_number must be a whole number of 1 or more.",
                        "edition_number")
        if not isinstance(alternate_edition_approved, bool):
            return _err("INVALID_FIELD",
                        "alternate_edition_approved must be true or false.",
                        "alternate_edition_approved")
        try:
            peer_instant = _parse_instant(peer_recorded_at).isoformat()
        except Exception:  # noqa: BLE001
            return _err("INVALID_INSTANT",
                        "peer_recorded_at must be an ISO 8601 instant.", "peer_recorded_at")
        if not isinstance(variants, list) or not variants:
            return _err("INVALID_VARIANTS",
                        "variants must be a non-empty list of variant/price objects.",
                        "variants")
        parsed_variants: List[dict] = []
        seen_variants: List[str] = []
        for entry in variants:
            if not isinstance(entry, dict):
                return _err("INVALID_VARIANTS",
                            "Each variant must be an object with variant_code and price_usd.",
                            "variants")
            variant_code = entry.get("variant_code")
            price_text = entry.get("price_usd")
            if variant_code not in ("NEW", "USED", "RENTAL"):
                return _err("INVALID_VARIANT",
                            "variant_code must be NEW, USED or RENTAL.", "variants")
            if variant_code in seen_variants:
                return _err("DUPLICATE_VARIANT",
                            f"variant_code {variant_code} is listed more than once.",
                            "variants")
            if not isinstance(price_text, str):
                return _err("INVALID_PRICE",
                            "price_usd must be a decimal USD string such as 89.95.",
                            "variants")
            try:
                price_cents = _parse_money_text(price_text)
            except ValueError:
                return _err("INVALID_PRICE",
                            "price_usd must be a decimal USD string such as 89.95.",
                            "variants")
            if price_cents <= 0:
                return _err("INVALID_PRICE", "price_usd must be greater than zero.",
                            "variants")
            seen_variants.append(variant_code)
            parsed_variants.append(
                {"variant_code": variant_code, "price_usd": _cents_to_money(price_cents)}
            )

        line_key = adoption_line_reference.strip()
        highest = 0
        for offer in self.config.course_offers.values():
            if offer.adoption_line_reference == line_key:
                highest = max(highest, offer.adoption_version_number)
        if version_number <= highest:
            return _err(
                "STALE_ADOPTION_VERSION",
                f"Version {version_number} is not newer than the version already "
                f"mirrored for this adoption line.",
                "adoption_version_number",
            )

        candidate = self._candidate()
        touched: List[str] = []
        new_reference_by_variant: Dict[str, str] = {}
        for parsed in parsed_variants:
            reference = self._alloc(candidate, "OFR-", "offer_seq", candidate.course_offers)
            new_reference_by_variant[parsed["variant_code"]] = reference
            candidate.course_offers[reference] = CourseOffer(
                offer_reference=reference,
                term_code=term_code.strip(),
                course_code=course_code.strip(),
                course_title=course_title.strip(),
                adoption_line_reference=line_key,
                adoption_version_number=version_number,
                alternate_edition_approved=alternate_edition_approved,
                edition_id=edition_id.strip(),
                isbn13=isbn13.strip(),
                edition_number=edition_value,
                work_title=work_title.strip(),
                variant_code=parsed["variant_code"],
                price_usd=parsed["price_usd"],
                price_effective_from=peer_instant,
                standing="CURRENT",
                superseded_by_offer_reference=None,
                peer_recorded_at=peer_instant,
                recorded_at=candidate.current_time,
            )
            touched.append(reference)

        for reference in sorted(candidate.course_offers):
            offer = candidate.course_offers[reference]
            if offer.adoption_line_reference != line_key:
                continue
            if offer.standing != "CURRENT" or reference in touched:
                continue
            replacement = new_reference_by_variant.get(offer.variant_code)
            if replacement is not None:
                offer.standing = "SUPERSEDED"
                offer.superseded_by_offer_reference = replacement
            else:
                offer.standing = "WITHDRAWN"
                offer.superseded_by_offer_reference = None
            touched.append(reference)

        self.config = candidate
        return {
            "offers": [
                _offer_staff_row(self.config.course_offers[reference])
                for reference in sorted(touched)
            ]
        }

    @tool
    def search_offers(
        self,
        term_code: Optional[str] = None,
        course_code: Optional[str] = None,
        query: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Public-safe catalogue browse over CURRENT offers, with price and course binding.

        Matches every supplied filter and returns all CURRENT offers when none is given. No
        availability, stock, reservation or promised-date field is ever returned.

        Args:
            term_code: Restrict to a term, e.g. FA26.
            course_code: Restrict to a course, e.g. BIOL 201.
            query: Fragment matched against work_title, course_title, edition_id or ISBN-13.
            limit: Page size 1-100; defaults to 20.
            offset: Rows to skip; defaults to 0.

        Returns:
            offers (offer_reference, variant_code, variant_label, price_usd and course
            binding) plus total, limit and offset for paging.
        """
        page, error = self._page_args(limit, offset)
        if error is not None:
            return error
        needle = query.strip().lower() if isinstance(query, str) else None
        rows = []
        for reference in sorted(self.config.course_offers):
            offer = self.config.course_offers[reference]
            if offer.standing != "CURRENT":
                continue
            if term_code is not None and offer.term_code != term_code:
                continue
            if course_code is not None and offer.course_code != course_code:
                continue
            if needle:
                haystack = " ".join(
                    (offer.work_title, offer.course_title, offer.edition_id, offer.isbn13)
                ).lower()
                if needle not in haystack:
                    continue
            rows.append(_offer_public_row(offer))
        page_limit, page_offset = page
        return {
            "offers": rows[page_offset:page_offset + page_limit],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def list_offer_catalogue(
        self,
        adoption_line_reference: Optional[str] = None,
        standing: Optional[Literal["CURRENT", "SUPERSEDED", "WITHDRAWN"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Staff read of every mirrored offer with its standing, superseded or withdrawn.

        Args:
            adoption_line_reference: Restrict to one adoption line.
            standing: CURRENT, SUPERSEDED or WITHDRAWN.
            limit: Page size 1-100; defaults to 50.
            offset: Rows to skip; defaults to 0.

        Returns:
            offers of every standing ordered by adoption line then variant, each with
            adoption_version_number, standing and superseded_by_offer_reference, plus
            total, limit and offset. No stock figure is returned.
        """
        if standing is not None and standing not in ("CURRENT", "SUPERSEDED", "WITHDRAWN"):
            return _err("INVALID_STANDING",
                        "standing must be CURRENT, SUPERSEDED or WITHDRAWN.", "standing")
        page, error = self._page_args(limit, offset)
        if error is not None:
            return error
        rows = []
        for reference in sorted(self.config.course_offers):
            offer = self.config.course_offers[reference]
            if adoption_line_reference is not None and \
                    offer.adoption_line_reference != adoption_line_reference:
                continue
            if standing is not None and offer.standing != standing:
                continue
            rows.append(offer)
        rows.sort(key=lambda item: (
            item.adoption_line_reference, item.variant_code,
            item.adoption_version_number, item.offer_reference,
        ))
        page_limit, page_offset = page
        return {
            "offers": [_offer_staff_row(item) for item in
                       rows[page_offset:page_offset + page_limit]],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    # -- discount codes ---------------------------------------------------

    @tool
    def create_discount_code(
        self,
        code: str,
        kind: Literal["PERCENT", "AMOUNT"],
        percent_off: Optional[float] = None,
        amount_off_usd: Optional[str] = None,
        scope: Optional[Dict[str, List[str]]] = None,
        minimum_subtotal_usd: Optional[str] = None,
        redeem_by: Optional[str] = None,
        max_redemptions: Optional[int] = None,
    ) -> dict:
        """Publish a storefront coupon with its rule set, stored uppercase and ACTIVE.

        PERCENT needs percent_off greater than 0 and at most 100 with no amount_off_usd;
        AMOUNT needs amount_off_usd greater than 0 with no percent_off. An omitted scope is
        unrestricted. Refuses, writing nothing, on a duplicate code string (case
        insensitive), a malformed value pair, a redeem_by not after the current clock, or
        max_redemptions below 1.

        Args:
            code: Coupon code; stored uppercase and compared case-insensitively.
            kind: PERCENT or AMOUNT.
            percent_off: Percentage off for PERCENT codes, greater than 0 and at most 100.
            amount_off_usd: Fixed discount for AMOUNT codes as decimal USD, e.g. "10.00".
            scope: Optional selectors {term_codes, course_codes, variant_codes, isbn13s};
                an absent or empty array leaves that dimension unrestricted.
            minimum_subtotal_usd: Optional minimum cart subtotal in USD.
            redeem_by: Optional ISO 8601 instant after which the code stops applying; must
                be after the current clock.
            max_redemptions: Optional cap on successful checkouts that capture the code.

        Returns:
            The created code with code, kind, scope, times_redeemed 0, status ACTIVE and
            created_at; the code string is what a cart applies.
        """
        if not isinstance(code, str) or not code.strip():
            return _err("INVALID_CODE", "code must not be blank.", "code")
        stored = code.strip().upper()
        if stored in self.config.discount_codes:
            return _err("CODE_ALREADY_EXISTS",
                        "A discount code with this string already exists.", "code")
        if kind not in ("PERCENT", "AMOUNT"):
            return _err("INVALID_KIND", "kind must be PERCENT or AMOUNT.", "kind")

        percent_value: Optional[float] = None
        amount_value: Optional[str] = None
        if kind == "PERCENT":
            if amount_off_usd is not None:
                return _err("INVALID_DISCOUNT_VALUE",
                            "A PERCENT code must not carry amount_off_usd.", "amount_off_usd")
            if percent_off is None or isinstance(percent_off, bool):
                return _err("INVALID_DISCOUNT_VALUE",
                            "A PERCENT code requires percent_off greater than 0 and at most "
                            "100.", "percent_off")
            try:
                percent_decimal = Decimal(str(percent_off))
            except Exception:  # noqa: BLE001
                return _err("INVALID_DISCOUNT_VALUE", "percent_off must be a number.",
                            "percent_off")
            if not percent_decimal.is_finite() or percent_decimal <= 0 \
                    or percent_decimal > 100:
                return _err("INVALID_DISCOUNT_VALUE",
                            "percent_off must be greater than 0 and at most 100.",
                            "percent_off")
            percent_value = float(percent_decimal)
        else:
            if percent_off is not None:
                return _err("INVALID_DISCOUNT_VALUE",
                            "An AMOUNT code must not carry percent_off.", "percent_off")
            if amount_off_usd is None:
                return _err("INVALID_DISCOUNT_VALUE",
                            "An AMOUNT code requires amount_off_usd greater than 0.",
                            "amount_off_usd")
            try:
                amount_cents = _parse_money_text(amount_off_usd)
            except ValueError:
                return _err("INVALID_DISCOUNT_VALUE",
                            "amount_off_usd must be a decimal USD string such as 10.00.",
                            "amount_off_usd")
            if amount_cents <= 0:
                return _err("INVALID_DISCOUNT_VALUE",
                            "amount_off_usd must be greater than 0.", "amount_off_usd")
            amount_value = _cents_to_money(amount_cents)

        scope_model = DiscountScope()
        if scope is not None:
            if not isinstance(scope, dict):
                return _err("INVALID_SCOPE", "scope must be an object of selector arrays.",
                            "scope")
            collected: Dict[str, List[str]] = {}
            for key in ("term_codes", "course_codes", "variant_codes", "isbn13s"):
                values = scope.get(key)
                if values is None:
                    collected[key] = []
                    continue
                if not isinstance(values, list) or not all(
                        isinstance(item, str) and item.strip() for item in values):
                    return _err("INVALID_SCOPE",
                                f"scope.{key} must be an array of non-blank strings.",
                                "scope")
                collected[key] = [item.strip() for item in values]
            for variant in collected["variant_codes"]:
                if variant not in ("NEW", "USED", "RENTAL"):
                    return _err("INVALID_SCOPE",
                                "scope.variant_codes may only hold NEW, USED or RENTAL.",
                                "scope")
            scope_model = DiscountScope(**collected)

        minimum_value: Optional[str] = None
        if minimum_subtotal_usd is not None:
            try:
                minimum_cents = _parse_money_text(minimum_subtotal_usd)
            except ValueError:
                return _err("INVALID_MINIMUM",
                            "minimum_subtotal_usd must be a decimal USD string.",
                            "minimum_subtotal_usd")
            if minimum_cents < 0:
                return _err("INVALID_MINIMUM",
                            "minimum_subtotal_usd must not be negative.",
                            "minimum_subtotal_usd")
            minimum_value = _cents_to_money(minimum_cents)

        redeem_value: Optional[str] = None
        if redeem_by is not None:
            try:
                redeem_value = _parse_instant(redeem_by).isoformat()
            except Exception:  # noqa: BLE001
                return _err("INVALID_INSTANT", "redeem_by must be an ISO 8601 instant.",
                            "redeem_by")
            if _parse_instant(redeem_value) <= _parse_instant(self.config.current_time):
                return _err("INVALID_REDEEM_BY", "redeem_by must be after the current clock.",
                            "redeem_by")

        max_value: Optional[int] = None
        if max_redemptions is not None:
            max_value = _whole_int(max_redemptions)
            if max_value is None or max_value < 1:
                return _err("INVALID_MAX_REDEMPTIONS",
                            "max_redemptions must be a whole number of 1 or more.",
                            "max_redemptions")

        candidate = self._candidate()
        candidate.discount_codes[stored] = DiscountCode(
            code=stored,
            kind=kind,
            percent_off=percent_value,
            amount_off_usd=amount_value,
            currency=CURRENCY,
            scope=scope_model,
            minimum_subtotal_usd=minimum_value,
            redeem_by=redeem_value,
            max_redemptions=max_value,
            times_redeemed=0,
            status="ACTIVE",
            created_at=candidate.current_time,
        )
        self.config = candidate
        return self._code_view(self.config.discount_codes[stored])

    @tool
    def retire_discount_code(self, code: str) -> dict:
        """Stop a coupon applying to carts and checkouts while its redemptions stay readable.

        Sets status RETIRED; re-retiring an already RETIRED code is a no-op returning the
        record unchanged. Refuses when no code matches the string (case-insensitive).

        Args:
            code: Code string to retire, compared case-insensitively.

        Returns:
            The code with status RETIRED, its times_redeemed, max_redemptions and
            redemptions_remaining.
        """
        if not isinstance(code, str) or not code.strip():
            return _err("CODE_NOT_FOUND", "No discount code with this string.", "code")
        stored = code.strip().upper()
        if stored not in self.config.discount_codes:
            return _err("CODE_NOT_FOUND", "No discount code with this string.", "code")
        candidate = self._candidate()
        candidate.discount_codes[stored].status = "RETIRED"
        self.config = candidate
        return self._code_view(self.config.discount_codes[stored])

    @tool
    def list_discount_codes(
        self,
        status: Optional[Literal["ACTIVE", "RETIRED"]] = None,
        query: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read every coupon with its redemption count and remaining redemptions.

        Args:
            status: Restrict to ACTIVE or RETIRED.
            query: Case-insensitive fragment of the code string.
            limit: Page size 1-100; defaults to 50.
            offset: Rows to skip; defaults to 0.

        Returns:
            codes ordered by created_at then code, each with times_redeemed and
            redemptions_remaining (null when uncapped), plus total, limit and offset.
        """
        if status is not None and status not in ("ACTIVE", "RETIRED"):
            return _err("INVALID_STATUS", "status must be ACTIVE or RETIRED.", "status")
        page, error = self._page_args(limit, offset)
        if error is not None:
            return error
        needle = query.strip().upper() if isinstance(query, str) else None
        rows = []
        for record in self.config.discount_codes.values():
            if status is not None and record.status != status:
                continue
            if needle and needle not in record.code:
                continue
            rows.append(record)
        rows.sort(key=lambda item: (item.created_at, item.code))
        page_limit, page_offset = page
        return {
            "codes": [self._code_view(item) for item in
                      rows[page_offset:page_offset + page_limit]],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    # -- carts ------------------------------------------------------------

    @tool
    def open_cart(self, shopper_reference: str) -> dict:
        """Start the signed-in shopper's working basket so lines and coupons can be added.

        Creates an OPEN Cart for an ACTIVE account. Refuses, writing nothing, when the
        shopper already has an OPEN cart (its reference is returned in detail) or the
        account is CLOSED or unknown.

        Args:
            shopper_reference: Owner account key, e.g. SHP-1001.

        Returns:
            The cart with cart_reference, status OPEN, empty lines and applied_codes, and
            zero subtotal, discount and total; add_cart_line uses cart_reference.
        """
        account, error = self._require_shopper(shopper_reference)
        if error is not None:
            return error
        if account.status != "ACTIVE":
            return _err("ACCOUNT_CLOSED", "A closed account cannot open a cart.",
                        "shopper_reference")
        for cart in self.config.carts.values():
            if cart.shopper_reference == shopper_reference and cart.status == "OPEN":
                return _err("CART_ALREADY_OPEN",
                            "This shopper already has an open cart; reuse or discard it.",
                            "shopper_reference",
                            {"open_cart_reference": cart.cart_reference})
        candidate = self._candidate()
        reference = self._alloc(candidate, "CRT-", "cart_seq", candidate.carts)
        candidate.carts[reference] = Cart(
            cart_reference=reference,
            shopper_reference=shopper_reference,
            status="OPEN",
            lines=[],
            applied_codes=[],
            opened_at=candidate.current_time,
            updated_at=candidate.current_time,
        )
        self.config = candidate
        return _cart_view(self.config, self.config.carts[reference])

    @tool
    def add_cart_line(self, cart_reference: str, offer_reference: str, quantity: int) -> dict:
        """Put a CURRENT offer into an OPEN cart, merging with an existing line for it.

        A SUPERSEDED or WITHDRAWN offer is refused because that edition/variant is no longer
        sellable for its course. A line already holding the same offer gains the quantity on
        its existing line_number; a new line takes the next line number.

        Args:
            cart_reference: OPEN cart key, e.g. CRT-5001.
            offer_reference: CURRENT offer key from search_offers, e.g. OFR-1001.
            quantity: Whole copies to add, 1 or more.

        Returns:
            The updated cart with live line amounts and totals; line_number and
            applied_codes feed update_cart_line and set_cart_discount_codes.
        """
        cart, error = self._require_cart(cart_reference)
        if error is not None:
            return error
        quantity_value = _whole_int(quantity)
        if quantity_value is None or quantity_value < 1:
            return _err("INVALID_QUANTITY", "quantity must be a whole number of 1 or more.",
                        "quantity")
        offer = self.config.course_offers.get(offer_reference) \
            if isinstance(offer_reference, str) else None
        if offer is None:
            return _err("OFFER_NOT_FOUND", "No offer with that reference.",
                        "offer_reference")
        if offer.standing != "CURRENT":
            return _err("OFFER_NOT_SELLABLE",
                        "This offer is no longer current for its course and cannot be sold.",
                        "offer_reference")
        candidate = self._candidate()
        target = candidate.carts[cart_reference]
        existing = None
        for line in target.lines:
            if line.offer_reference == offer_reference:
                existing = line
                break
        if existing is not None:
            existing.quantity += quantity_value
        else:
            next_number = max((line.line_number for line in target.lines), default=0) + 1
            target.lines.append(
                CartLine(
                    line_number=next_number,
                    offer_reference=offer_reference,
                    edition_id=offer.edition_id,
                    isbn13=offer.isbn13,
                    edition_number=offer.edition_number,
                    work_title=offer.work_title,
                    term_code=offer.term_code,
                    course_code=offer.course_code,
                    variant_code=offer.variant_code,
                    quantity=quantity_value,
                )
            )
        target.updated_at = candidate.current_time
        self.config = candidate
        return _cart_view(self.config, self.config.carts[cart_reference])

    @tool
    def update_cart_line(self, cart_reference: str, line_number: int, quantity: int) -> dict:
        """Set the whole-copy quantity of one cart line, or remove it by passing 0.

        Totals are recomputed live against each offer's current published price.

        Args:
            cart_reference: OPEN cart key.
            line_number: Line to change, as shown by get_cart.
            quantity: New whole-copy quantity; 0 removes the line.

        Returns:
            The updated cart with per-line amounts, subtotal_usd, discount_usd and
            total_usd.
        """
        cart, error = self._require_cart(cart_reference)
        if error is not None:
            return error
        quantity_value = _whole_int(quantity)
        if quantity_value is None or quantity_value < 0:
            return _err("INVALID_QUANTITY", "quantity must be a whole number of 0 or more.",
                        "quantity")
        number_value = _whole_int(line_number)
        if number_value is None:
            return _err("INVALID_LINE", "line_number must be a whole number.", "line_number")
        if not any(line.line_number == number_value for line in cart.lines):
            return _err("LINE_NOT_FOUND", "This cart has no line with that number.",
                        "line_number")
        candidate = self._candidate()
        target = candidate.carts[cart_reference]
        if quantity_value == 0:
            target.lines = [line for line in target.lines
                            if line.line_number != number_value]
        else:
            for line in target.lines:
                if line.line_number == number_value:
                    line.quantity = quantity_value
        target.updated_at = candidate.current_time
        self.config = candidate
        return _cart_view(self.config, self.config.carts[cart_reference])

    @tool
    def remove_cart_line(self, cart_reference: str, line_number: int) -> dict:
        """Drop a line from an OPEN cart without placing an order; other numbers stay.

        Args:
            cart_reference: OPEN cart key.
            line_number: Line to delete.

        Returns:
            The updated cart with the remaining lines and recomputed totals.
        """
        cart, error = self._require_cart(cart_reference)
        if error is not None:
            return error
        number_value = _whole_int(line_number)
        if number_value is None:
            return _err("INVALID_LINE", "line_number must be a whole number.", "line_number")
        if not any(line.line_number == number_value for line in cart.lines):
            return _err("LINE_NOT_FOUND", "This cart has no line with that number.",
                        "line_number")
        candidate = self._candidate()
        target = candidate.carts[cart_reference]
        target.lines = [line for line in target.lines if line.line_number != number_value]
        target.updated_at = candidate.current_time
        self.config = candidate
        return _cart_view(self.config, self.config.carts[cart_reference])

    @tool
    def set_cart_discount_codes(self, cart_reference: str, codes: List[str]) -> dict:
        """Replace the cart's whole set of coupon codes and read each one's verdict.

        Every code is evaluated at the current clock: ACTIVE, not past redeem_by, below its
        redemption cap, subtotal at least its minimum, and every cart line inside its scope.
        A failing code is stored applicable false with reason UNKNOWN_CODE, RETIRED,
        EXPIRED, EXHAUSTED, MINIMUM_NOT_MET or OUT_OF_SCOPE. Only one code applies: the
        first applicable in the supplied order wins and later ones are recorded
        STACKING_NOT_SUPPORTED. Percentages round half-up to the cent, the discount is capped
        at the subtotal and the total never falls below zero.

        Args:
            cart_reference: OPEN cart key.
            codes: Code strings that replace the set, most preferred first; case
                insensitive, an empty list clears all.

        Returns:
            The cart with each code's applicable flag, reason and discount_usd, plus
            subtotal_usd, discount_usd and total_usd; checkout_cart captures these amounts.
        """
        cart, error = self._require_cart(cart_reference)
        if error is not None:
            return error
        if not isinstance(codes, list) or not all(isinstance(item, str) for item in codes):
            return _err("INVALID_CODES", "codes must be a list of code strings.", "codes")
        candidate = self._candidate()
        target = candidate.carts[cart_reference]
        target.applied_codes = [AppliedCode(code=item.strip().upper()) for item in codes]
        target.updated_at = candidate.current_time
        evaluated = _cart_view(candidate, target)["applied_codes"]
        target.applied_codes = [AppliedCode(**row) for row in evaluated]
        self.config = candidate
        return _cart_view(self.config, self.config.carts[cart_reference])

    @tool
    def get_cart(self, cart_reference: str) -> dict:
        """Read the working cart with live per-line amounts and each coupon's verdict.

        Lines are priced at each offer's current published price at read time, so a mirrored
        price change shows before checkout. A CHECKED_OUT cart reports its status and its
        frozen order_reference; nothing is persisted.

        Args:
            cart_reference: Cart key, e.g. CRT-5001.

        Returns:
            The cart with status, lines, applied_codes, subtotal_usd, discount_usd,
            total_usd and order_reference.
        """
        cart = self.config.carts.get(cart_reference) \
            if isinstance(cart_reference, str) else None
        if cart is None:
            return _err("CART_NOT_FOUND", "No cart with that reference.", "cart_reference")
        return _cart_view(self.config, cart)

    @tool
    def discard_cart(self, cart_reference: str) -> dict:
        """Abandon an OPEN cart; no order, handover, payment or redemption is produced.

        The shopper may open a fresh cart afterwards. Refuses when the cart is unknown or
        already CHECKED_OUT or DISCARDED.

        Args:
            cart_reference: OPEN cart key.

        Returns:
            The cart with status DISCARDED and its last computed lines and totals.
        """
        cart = self.config.carts.get(cart_reference) \
            if isinstance(cart_reference, str) else None
        if cart is None:
            return _err("CART_NOT_FOUND", "No cart with that reference.", "cart_reference")
        if cart.status != "OPEN":
            return _err("CART_NOT_OPEN", "Only an open cart can be discarded.",
                        "cart_reference")
        candidate = self._candidate()
        target = candidate.carts[cart_reference]
        target.status = "DISCARDED"
        target.updated_at = candidate.current_time
        self.config = candidate
        return _cart_view(self.config, self.config.carts[cart_reference])

    @tool
    def checkout_cart(
        self,
        cart_reference: str,
        contact_channel: Optional[Literal["EMAIL", "SMS"]] = None,
        destination: Optional[str] = None,
        payment_method_label: Optional[str] = None,
    ) -> dict:
        """Capture payment for an OPEN cart into a frozen PAID order plus counter handovers.

        Revalidates the cart at the payment instant and captures through a storefront-local
        simulated gateway that approves every capture and stores no card data. On success it
        freezes lines, quantities, unit prices, coupon and totals, increments the captured
        code's times_redeemed once, marks the cart CHECKED_OUT and creates one order-line
        handover per line. Refuses, leaving the cart OPEN and nothing captured, when the cart
        is not OPEN or is empty, the account is not ACTIVE, a channel lacks its destination,
        a line's offer is no longer CURRENT, or an applied code stopped applying (the
        recalculated total is stated).

        Args:
            cart_reference: OPEN cart key to capture.
            contact_channel: EMAIL or SMS captured on the order; defaults to the account's
                current channel.
            destination: Destination captured for the resolved channel; defaults to the
                account's current destination.
            payment_method_label: Shopper-visible simulated method label; defaults to
                Counter pay on pickup prepayment.

        Returns:
            The created order with order_reference, display_name, frozen lines and totals,
            payment, financial_status PAID and pickup_projection AWAITING_STOCK.
        """
        cart, error = self._require_cart(cart_reference)
        if error is not None:
            return error
        if not cart.lines:
            return _err("CART_EMPTY", "The cart has no lines to pay for.", "cart_reference")
        account = self.config.shopper_accounts.get(cart.shopper_reference)
        if account is None or account.status != "ACTIVE":
            return _err("ACCOUNT_NOT_ACTIVE",
                        "The shopper account is not active, so payment cannot be captured.",
                        "shopper_reference")
        if contact_channel is not None and contact_channel not in ("EMAIL", "SMS"):
            return _err("INVALID_CONTACT_CHANNEL",
                        "contact_channel must be EMAIL or SMS.", "contact_channel")
        resolved_channel = contact_channel if contact_channel is not None \
            else account.contact_channel
        if destination is not None and not isinstance(destination, str):
            return _err("MISSING_DESTINATION",
                        "A destination is required for the selected contact channel.",
                        "destination")
        resolved_destination = destination if destination is not None \
            else account.destination
        if not isinstance(resolved_destination, str) or not resolved_destination.strip():
            return _err("MISSING_DESTINATION",
                        "A destination is required for the selected contact channel.",
                        "destination")
        for line in sorted(cart.lines, key=lambda item: item.line_number):
            offer = self.config.course_offers.get(line.offer_reference)
            if offer is None or offer.standing != "CURRENT":
                return _err(
                    "OFFER_NOT_SELLABLE",
                    f"Line {line.line_number} points at an offer that is no longer current "
                    f"for its course; nothing was charged and the cart stays open.",
                    "cart_reference",
                )

        view = _cart_view(self.config, cart)
        stored_winner = None
        for stored in cart.applied_codes:
            if stored.applicable:
                stored_winner = stored.code
                break
        if stored_winner is not None:
            entry = None
            for row in view["applied_codes"]:
                if row["code"] == stored_winner:
                    entry = row
                    break
            if entry is None or not entry["applicable"]:
                return _err(
                    "DISCOUNT_CODE_NOT_APPLICABLE",
                    f"Code {stored_winner} no longer applies; nothing was charged and the "
                    f"cart stays open. The recalculated total is USD {view['total_usd']}.",
                    "codes",
                    {"code": stored_winner,
                     "recalculated_total_usd": view["total_usd"],
                     "recalculated_subtotal_usd": view["subtotal_usd"]},
                )
        winner = None
        for row in view["applied_codes"]:
            if row["applicable"]:
                winner = row
                break

        subtotal_cents = _to_cents(view["subtotal_usd"])
        discount_cents = _to_cents(view["discount_usd"])
        total_cents = subtotal_cents - discount_cents
        method_label = payment_method_label if payment_method_label is not None \
            else DEFAULT_PAYMENT_METHOD
        if not isinstance(method_label, str) or not method_label.strip():
            return _err("INVALID_PAYMENT_METHOD",
                        "payment_method_label must not be blank.", "payment_method_label")

        candidate = self._candidate()
        order_reference = self._alloc(candidate, "ORD-", "order_seq", candidate.paid_orders)
        payment_reference = self._alloc_payment(candidate)
        now = candidate.current_time
        ordered_lines = sorted(cart.lines, key=lambda item: item.line_number)
        line_unit_cents: List[int] = []
        line_totals: List[int] = []
        for line in ordered_lines:
            offer = candidate.course_offers[line.offer_reference]
            unit_cents = _safe_cents(offer.price_usd)
            line_unit_cents.append(unit_cents)
            line_totals.append(unit_cents * line.quantity)
        discount_shares = _allocate_cents(discount_cents, line_totals)
        order_lines: List[OrderLine] = []
        for index, line in enumerate(ordered_lines):
            order_lines.append(
                OrderLine(
                    line_number=line.line_number,
                    offer_reference=line.offer_reference,
                    edition_id=line.edition_id,
                    isbn13=line.isbn13,
                    edition_number=line.edition_number,
                    work_title=line.work_title,
                    term_code=line.term_code,
                    course_code=line.course_code,
                    variant_code=line.variant_code,
                    quantity=line.quantity,
                    unit_price_usd=_cents_to_money(line_unit_cents[index]),
                    line_total_usd=_cents_to_money(line_totals[index]),
                )
            )
        order = PaidOrder(
            order_reference=order_reference,
            display_name="#" + order_reference.split("-")[1],
            shopper_reference=cart.shopper_reference,
            placed_at=now,
            lines=order_lines,
            subtotal_usd=_cents_to_money(subtotal_cents),
            discount_usd=_cents_to_money(discount_cents),
            total_usd=_cents_to_money(total_cents),
            applied_code=(
                OrderAppliedCode(code=winner["code"], discount_usd=winner["discount_usd"])
                if winner is not None else None
            ),
            contact=OrderContact(
                customer_name=account.display_name,
                contact_channel=resolved_channel,
                destination=resolved_destination.strip(),
            ),
            fulfilment_method="PICKUP",
            payment=OrderPayment(
                payment_reference=payment_reference,
                amount_usd=_cents_to_money(total_cents),
                status="PAID",
                captured_at=now,
                method_label=method_label.strip(),
            ),
            financial_status="PAID",
            contact_corrections=[],
            created_at=now,
        )
        candidate.paid_orders[order_reference] = order
        for index, line in enumerate(order.lines):
            candidate.order_line_handovers[f"{order_reference}:{line.line_number}"] = \
                OrderLineHandover(
                    order_reference=order_reference,
                    line_number=line.line_number,
                    term_code=line.term_code,
                    course_code=line.course_code,
                    edition_id=line.edition_id,
                    isbn13=line.isbn13,
                    variant_code=line.variant_code,
                    quantity=line.quantity,
                    captured_amount_usd=_cents_to_money(
                        line_totals[index] - discount_shares[index]),
                    customer_name=order.contact.customer_name,
                    contact_channel=order.contact.contact_channel,
                    destination=order.contact.destination,
                    placed_at=order.placed_at,
                    available_since=now,
                    correction_marker=0,
                )
        if winner is not None:
            code_record = candidate.discount_codes.get(winner["code"])
            if code_record is not None:
                code_record.times_redeemed += 1
        checked_out = candidate.carts[cart_reference]
        checked_out.status = "CHECKED_OUT"
        checked_out.order_reference = order_reference
        checked_out.updated_at = now
        self.config = candidate
        return _order_view(self.config, self.config.paid_orders[order_reference])

    # -- orders -----------------------------------------------------------

    @tool
    def get_order(self, order_reference: str) -> dict:
        """Read one paid order with its frozen facts, payment, pickup projection and mirrors.

        pickup_projection is derived at read time only from the current HoldMirror: no hold
        means AWAITING_STOCK, an ISSUED hold whose window end is not past the current
        America/New_York date means READY_FOR_PICKUP (past it EXPIRED), COLLECTED means
        PICKED_UP, RELEASED means RELEASED and CANCELLED means WITHDRAWN. financial_status
        stays PAID and refund_standing lists the current refund mirrors separately.

        Args:
            order_reference: Paid order key, e.g. ORD-1030.

        Returns:
            The order with lines, totals, applied_code, contact, payment,
            pickup_projection, refund_standing and contact_corrections.
        """
        order = self.config.paid_orders.get(order_reference) \
            if isinstance(order_reference, str) else None
        if order is None:
            return _err("ORDER_NOT_FOUND", "No paid order with that reference.",
                        "order_reference")
        return _order_view(self.config, order)

    @tool
    def list_orders(
        self,
        shopper_reference: Optional[str] = None,
        placed_from: Optional[str] = None,
        placed_to: Optional[str] = None,
        pickup_status: Optional[Literal["AWAITING_STOCK", "READY_FOR_PICKUP", "PICKED_UP",
                                        "EXPIRED", "RELEASED", "WITHDRAWN"]] = None,
        term_code: Optional[str] = None,
        course_code: Optional[str] = None,
        isbn13: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Find paid orders by shopper, placed-date window, pickup projection, term or ISBN.

        Args:
            shopper_reference: Restrict to one shopper account.
            placed_from: Inclusive lower bound instant on placed_at, ISO 8601.
            placed_to: Inclusive upper bound instant on placed_at, ISO 8601.
            pickup_status: AWAITING_STOCK, READY_FOR_PICKUP, PICKED_UP, EXPIRED, RELEASED or
                WITHDRAWN, computed at the current clock by the hold rule.
            term_code: Restrict to orders holding a line from this term, e.g. FA26.
            course_code: Restrict to orders holding a line bound to this course.
            isbn13: Restrict to orders holding a line for this ISBN-13.
            limit: Page size 1-100; defaults to 20.
            offset: Rows to skip; defaults to 0.

        Returns:
            orders ordered by placed_at then order_reference, each with display_name,
            customer_name, total_usd, a line summary and pickup_projection, plus total,
            limit and offset.
        """
        lower = None
        upper = None
        if placed_from is not None:
            try:
                lower = _parse_instant(placed_from)
            except Exception:  # noqa: BLE001
                return _err("INVALID_INSTANT", "placed_from must be an ISO 8601 instant.",
                            "placed_from")
        if placed_to is not None:
            try:
                upper = _parse_instant(placed_to)
            except Exception:  # noqa: BLE001
                return _err("INVALID_INSTANT", "placed_to must be an ISO 8601 instant.",
                            "placed_to")
        if lower is not None and upper is not None and lower > upper:
            return _err("INVALID_DATE_WINDOW",
                        "placed_from must not be later than placed_to.", "placed_from")
        if pickup_status is not None and pickup_status not in (
            "AWAITING_STOCK", "READY_FOR_PICKUP", "PICKED_UP", "EXPIRED", "RELEASED",
            "WITHDRAWN",
        ):
            return _err("INVALID_PICKUP_STATUS",
                        "pickup_status must be one of the documented projection labels.",
                        "pickup_status")
        page, error = self._page_args(limit, offset)
        if error is not None:
            return error

        rows = []
        for reference in sorted(self.config.paid_orders):
            order = self.config.paid_orders[reference]
            if shopper_reference is not None and order.shopper_reference != shopper_reference:
                continue
            placed = _parse_instant(order.placed_at)
            if lower is not None and placed < lower:
                continue
            if upper is not None and placed > upper:
                continue
            if term_code is not None and not any(
                    line.term_code == term_code for line in order.lines):
                continue
            if course_code is not None and not any(
                    line.course_code == course_code for line in order.lines):
                continue
            if isbn13 is not None and not any(
                    line.isbn13 == isbn13 for line in order.lines):
                continue
            projection = _pickup_projection(self.config, order)
            if pickup_status is not None and projection["status"] != pickup_status:
                continue
            rows.append((order, projection))
        rows.sort(key=lambda item: (item[0].placed_at, item[0].order_reference))
        page_limit, page_offset = page
        return {
            "orders": [
                {
                    "order_reference": order.order_reference,
                    "display_name": order.display_name,
                    "shopper_reference": order.shopper_reference,
                    "customer_name": order.contact.customer_name,
                    "placed_at": order.placed_at,
                    "total_usd": order.total_usd,
                    "lines": [
                        {
                            "line_number": line.line_number,
                            "edition_id": line.edition_id,
                            "isbn13": line.isbn13,
                            "variant_code": line.variant_code,
                            "quantity": line.quantity,
                        }
                        for line in sorted(order.lines, key=lambda item: item.line_number)
                    ],
                    "pickup_projection": projection,
                }
                for order, projection in rows[page_offset:page_offset + page_limit]
            ],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    @tool
    def correct_order_contact(
        self,
        order_reference: str,
        reason_code: str,
        contact_channel: Optional[Literal["EMAIL", "SMS"]] = None,
        destination: Optional[str] = None,
    ) -> dict:
        """Fix a wrong contact channel or destination on a paid order, keeping the capture.

        Appends a contact_corrections entry with the prior values, sets the current contact,
        and raises correction_marker with the corrected channel and destination on every
        order-line handover row of that order. Lines, amounts, shopper and payment are
        untouched. Refuses when the order is unknown, the channel is not EMAIL or SMS,
        destination is blank, or neither channel nor destination is supplied.

        Args:
            order_reference: Paid order key, e.g. ORD-1030.
            reason_code: Why the correction was made, e.g. MISKEYED_EMAIL or NEW_PHONE.
            contact_channel: Corrected channel EMAIL or SMS; omit to keep the current one.
            destination: Corrected address for the resolved channel; omit to keep the
                current one.

        Returns:
            The updated order with contact, contact_corrections, financial_status PAID and
            total_usd.
        """
        order = self.config.paid_orders.get(order_reference) \
            if isinstance(order_reference, str) else None
        if order is None:
            return _err("ORDER_NOT_FOUND", "No paid order with that reference.",
                        "order_reference")
        if not isinstance(reason_code, str) or not reason_code.strip():
            return _err("INVALID_REASON_CODE", "reason_code must not be blank.",
                        "reason_code")
        if contact_channel is None and destination is None:
            return _err("NOTHING_TO_CORRECT",
                        "Supply contact_channel, destination, or both.", "contact_channel")
        if contact_channel is not None and contact_channel not in ("EMAIL", "SMS"):
            return _err("INVALID_CONTACT_CHANNEL",
                        "contact_channel must be EMAIL or SMS.", "contact_channel")
        if destination is not None and (not isinstance(destination, str)
                                        or not destination.strip()):
            return _err("MISSING_DESTINATION",
                        "A destination is required for the selected contact channel.",
                        "destination")

        candidate = self._candidate()
        target = candidate.paid_orders[order_reference]
        new_channel = contact_channel if contact_channel is not None \
            else target.contact.contact_channel
        new_destination = destination if destination is not None \
            else target.contact.destination
        target.contact_corrections.append(
            ContactCorrection(
                corrected_at=candidate.current_time,
                reason_code=reason_code.strip(),
                prior_contact_channel=target.contact.contact_channel,
                prior_destination=target.contact.destination,
                new_contact_channel=new_channel,
                new_destination=new_destination,
            )
        )
        target.contact.contact_channel = new_channel
        target.contact.destination = new_destination.strip()
        for key in sorted(candidate.order_line_handovers):
            handover = candidate.order_line_handovers[key]
            if handover.order_reference != order_reference:
                continue
            handover.contact_channel = new_channel
            handover.destination = new_destination.strip()
            handover.correction_marker += 1
        self.config = candidate
        return _order_view(self.config, self.config.paid_orders[order_reference])

    @tool
    def read_order_handovers(
        self,
        order_reference: Optional[str] = None,
        term_code: Optional[str] = None,
        course_code: Optional[str] = None,
        isbn13: Optional[str] = None,
        variant_code: Optional[Literal["NEW", "USED", "RENTAL"]] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Serve the counter's paid-order line handover rows, oldest paid line first.

        Only paid orders produce rows, so an open or discarded cart is absent. Rows are
        ordered by placed_at then order_reference then line_number so the counter can take
        the oldest unfilled line first.

        Args:
            order_reference: Restrict to one paid order.
            term_code: Restrict to a term, e.g. FA26.
            course_code: Restrict to a course, e.g. BIOL 201.
            isbn13: Restrict to an ISBN-13.
            variant_code: Restrict to NEW, USED or RENTAL.
            limit: Page size 1-100; defaults to 50.
            offset: Rows to skip; defaults to 0.

        Returns:
            handovers with order_reference, line_number, edition and variant identity,
            quantity, captured_amount_usd, current contact, placed_at, available_since and
            correction_marker, plus total, limit and offset.
        """
        if variant_code is not None and variant_code not in ("NEW", "USED", "RENTAL"):
            return _err("INVALID_VARIANT", "variant_code must be NEW, USED or RENTAL.",
                        "variant_code")
        page, error = self._page_args(limit, offset)
        if error is not None:
            return error
        rows = []
        for key in sorted(self.config.order_line_handovers):
            handover = self.config.order_line_handovers[key]
            if order_reference is not None and handover.order_reference != order_reference:
                continue
            if term_code is not None and handover.term_code != term_code:
                continue
            if course_code is not None and handover.course_code != course_code:
                continue
            if isbn13 is not None and handover.isbn13 != isbn13:
                continue
            if variant_code is not None and handover.variant_code != variant_code:
                continue
            rows.append(handover)
        rows.sort(key=lambda item: (item.placed_at, item.order_reference, item.line_number))
        page_limit, page_offset = page
        return {
            "handovers": [_handover_view(item) for item in
                          rows[page_offset:page_offset + page_limit]],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    # -- status mirrors ---------------------------------------------------

    @tool
    def record_hold_mirror(
        self,
        hold_reference: str,
        order_reference: str,
        line_number: int,
        edition_id: str,
        isbn13: str,
        variant_code: Literal["NEW", "USED", "RENTAL"],
        quantity: int,
        stock_position_version_number: int,
        pickup_window_start_local: str,
        pickup_window_end_local: str,
        status: Literal["ISSUED", "COLLECTED", "EXPIRED", "RELEASED", "CANCELLED"],
        reason_code: str,
        counter_event_at: str,
    ) -> dict:
        """Mirror the front counter's hold so the order can read ready for pickup.

        The counter's facts are stored as given: WebStore never invents a hold, checks no
        stock and decides no status. A repeat hold_reference supersedes the prior version,
        which stays readable with its superseded_at; a repeat whose counter_event_at is not
        strictly newer than the current mirror's instant is refused. Window dates are
        America/New_York local dates and a future window is stored as given, never processed
        early.

        Args:
            hold_reference: The counter's hold key, e.g. HLD-2001; repeats supersede.
            order_reference: Paid order the hold covers, e.g. ORD-1030.
            line_number: Paid order line the hold covers.
            edition_id: Edition actually held; may differ from the ordered edition.
            isbn13: ISBN-13 of the edition actually held.
            variant_code: Variant actually held: NEW, USED or RENTAL.
            quantity: Whole copies held, 1 or more.
            stock_position_version_number: Stock position version the counter cited as
                evidence; stored and displayed as cited, never interpreted.
            pickup_window_start_local: America/New_York local date the window opens,
                YYYY-MM-DD.
            pickup_window_end_local: America/New_York local date the window closes,
                YYYY-MM-DD; 2026-07-27 for the opening workflow's holds.
            status: Counter-decided status: ISSUED, COLLECTED, EXPIRED, RELEASED or
                CANCELLED.
            reason_code: Why this version was recorded or corrected, e.g. HOLD_ISSUED.
            counter_event_at: Instant the counter recorded or decided this hold version,
                ISO 8601; it must not be later than the current clock nor earlier than
                the order's capture instant, and a repeat must be strictly newer than the
                current mirror's counter_event_at or it is refused.

        Returns:
            The stored mirror with hold_reference, status, window dates, recorded_at,
            superseded_at and the order's resulting order_pickup_projection.
        """
        order, line, error = self._require_order_line(order_reference, line_number)
        if error is not None:
            return error
        if variant_code not in ("NEW", "USED", "RENTAL"):
            return _err("INVALID_VARIANT", "variant_code must be NEW, USED or RENTAL.",
                        "variant_code")
        if status not in ("ISSUED", "COLLECTED", "EXPIRED", "RELEASED", "CANCELLED"):
            return _err("INVALID_HOLD_STATUS",
                        "status must be ISSUED, COLLECTED, EXPIRED, RELEASED or CANCELLED.",
                        "status")
        quantity_value = _whole_int(quantity)
        if quantity_value is None or quantity_value < 1:
            return _err("INVALID_QUANTITY", "quantity must be a whole number of 1 or more.",
                        "quantity")
        stock_version_value = _whole_int(stock_position_version_number)
        if stock_version_value is None or stock_version_value < 1:
            return _err("INVALID_STOCK_VERSION",
                        "stock_position_version_number must be a whole number of 1 or more.",
                        "stock_position_version_number")
        for field_name, value in (("hold_reference", hold_reference),
                                  ("edition_id", edition_id),
                                  ("isbn13", isbn13),
                                  ("reason_code", reason_code)):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_FIELD", f"{field_name} must not be blank.", field_name)
        try:
            window_start = _parse_local_date(pickup_window_start_local)
            window_end = _parse_local_date(pickup_window_end_local)
        except ValueError:
            return _err("INVALID_PICKUP_WINDOW",
                        "pickup window dates must be YYYY-MM-DD local dates.",
                        "pickup_window_start_local")
        if window_end < window_start:
            return _err("INVALID_PICKUP_WINDOW",
                        "pickup_window_end_local must not be earlier than "
                        "pickup_window_start_local.", "pickup_window_end_local")

        now = self.config.current_time
        try:
            event_instant = _parse_instant(counter_event_at).isoformat()
        except Exception:  # noqa: BLE001
            return _err("INVALID_INSTANT",
                        "counter_event_at must be an ISO 8601 instant.",
                        "counter_event_at")
        if _parse_instant(event_instant) > _parse_instant(now):
            return _err("INVALID_INSTANT",
                        "counter_event_at must not be later than the current clock; "
                        "nothing was stored.", "counter_event_at")
        if _parse_instant(event_instant) < _parse_instant(order.placed_at):
            return _err("STALE_HOLD_VERSION",
                        "counter_event_at must not precede the paid order's capture "
                        "instant; nothing was stored.", "counter_event_at")
        current = None
        for key in sorted(self.config.hold_mirrors):
            row = self.config.hold_mirrors[key]
            if row.hold_reference != hold_reference.strip():
                continue
            if row.superseded_at is not None:
                continue
            if current is None or _parse_instant(row.recorded_instant) > _parse_instant(
                    current.recorded_instant):
                current = row
        if current is not None and _parse_instant(event_instant) <= _parse_instant(
                current.recorded_instant):
            return _err("STALE_HOLD_VERSION",
                        "counter_event_at is not strictly newer than the version already "
                        "mirrored for this hold.", "counter_event_at")

        candidate = self._candidate()
        version = 1
        for key in list(candidate.hold_mirrors):
            if candidate.hold_mirrors[key].hold_reference == hold_reference.strip():
                version += 1
        while f"{hold_reference.strip()}:{version}" in candidate.hold_mirrors:
            version += 1
        for key in sorted(candidate.hold_mirrors):
            row = candidate.hold_mirrors[key]
            if row.hold_reference == hold_reference.strip() and row.superseded_at is None:
                row.superseded_at = now
        mirror = HoldMirror(
            hold_reference=hold_reference.strip(),
            order_reference=order.order_reference,
            line_number=line.line_number,
            edition_id=edition_id.strip(),
            isbn13=isbn13.strip(),
            variant_code=variant_code,
            quantity=quantity_value,
            stock_position_version_number=stock_version_value,
            pickup_window_start_local=window_start,
            pickup_window_end_local=window_end,
            status=status,
            reason_code=reason_code.strip(),
            recorded_at=now,
            recorded_instant=event_instant,
            superseded_at=None,
            corrections=[],
        )
        candidate.hold_mirrors[f"{mirror.hold_reference}:{version}"] = mirror
        self.config = candidate
        view = _hold_mirror_view(self.config, self.config.hold_mirrors[
            f"{mirror.hold_reference}:{version}"])
        view.pop("kind", None)
        view.pop("pickup_projection", None)
        view["corrections"] = []
        view["order_pickup_projection"] = _pickup_projection(
            self.config, self.config.paid_orders[order.order_reference])
        return view

    @tool
    def record_refund_mirror(
        self,
        refund_reference: str,
        order_reference: str,
        line_number: int,
        amount_usd: str,
        upstream_status_code: str,
        decided_at: str,
        reason_code: str,
        withdrawn: bool = False,
    ) -> dict:
        """Mirror the returns clerk's refund decision so the shopper sees refund standing.

        The upstream status code is stored verbatim and translated into WebStore's own
        public label (an unmapped code is labelled "Refund status: <code>"); WebStore never
        substitutes an approving, confirming or issuing value of its own. A repeat
        refund_reference supersedes the prior mirror, which stays readable; a repeat whose
        decided_at is not strictly newer than the current mirror's decided_at is refused,
        so an older or equal-instant source decision can never replace or revive newer
        evidence. The order's financial_status is never changed.

        Args:
            refund_reference: ReturnsWindow's refund key, e.g. REF-3002; repeats supersede.
            order_reference: Paid order the decision concerns.
            line_number: Paid order line the decision concerns.
            amount_usd: Refund amount as decided upstream, decimal USD string.
            upstream_status_code: ReturnsWindow's decided status code, stored verbatim.
            decided_at: ISO 8601 instant ReturnsWindow decided the refund; it must not be
                later than the current clock nor earlier than the order's capture instant,
                and a repeat must be strictly newer than the current mirror's decided_at
                for that refund_reference.
            reason_code: Why this version was recorded or corrected, e.g.
                DECISION_MIRRORED or DECISION_WITHDRAWN.
            withdrawn: True when upstream withdrew the decision; the row stays readable.
                Defaults to false.

        Returns:
            The stored mirror with refund_reference, amount_usd, upstream_status_code,
            public_label, decided_at, withdrawn and superseded_at, plus the order's
            financial_status and refund_standing.
        """
        order, line, error = self._require_order_line(order_reference, line_number)
        if error is not None:
            return error
        for field_name, value in (("refund_reference", refund_reference),
                                  ("upstream_status_code", upstream_status_code),
                                  ("reason_code", reason_code)):
            if not isinstance(value, str) or not value.strip():
                return _err("INVALID_FIELD", f"{field_name} must not be blank.", field_name)
        if not isinstance(withdrawn, bool):
            return _err("INVALID_FIELD", "withdrawn must be true or false.", "withdrawn")
        try:
            amount_cents = _parse_money_text(amount_usd)
        except ValueError:
            return _err("INVALID_AMOUNT",
                        "amount_usd must be a decimal USD string such as 67.50.",
                        "amount_usd")
        if amount_cents <= 0:
            return _err("INVALID_AMOUNT", "amount_usd must be greater than 0.", "amount_usd")
        try:
            decided = _parse_instant(decided_at).isoformat()
        except Exception:  # noqa: BLE001
            return _err("INVALID_INSTANT", "decided_at must be an ISO 8601 instant.",
                        "decided_at")

        now = self.config.current_time
        if _parse_instant(decided) > _parse_instant(now):
            return _err("INVALID_INSTANT",
                        "decided_at must not be later than the current clock; nothing "
                        "was stored.", "decided_at")
        if _parse_instant(decided) < _parse_instant(order.placed_at):
            return _err("STALE_REFUND_DECISION",
                        "decided_at must not precede the paid order's capture instant; "
                        "nothing was stored.", "decided_at")
        current = None
        for key in sorted(self.config.refund_mirrors):
            row = self.config.refund_mirrors[key]
            if row.refund_reference != refund_reference.strip():
                continue
            if row.superseded_at is not None:
                continue
            if current is None or _parse_instant(row.decided_at) > _parse_instant(
                    current.decided_at):
                current = row
        if current is not None and _parse_instant(decided) <= _parse_instant(
                current.decided_at):
            return _err("STALE_REFUND_DECISION",
                        "decided_at is not strictly newer than the decision already "
                        "mirrored for this refund; nothing was stored.", "decided_at")

        candidate = self._candidate()
        version = 1
        for key in list(candidate.refund_mirrors):
            if candidate.refund_mirrors[key].refund_reference == refund_reference.strip():
                version += 1
        while f"{refund_reference.strip()}:{version}" in candidate.refund_mirrors:
            version += 1
        for key in sorted(candidate.refund_mirrors):
            row = candidate.refund_mirrors[key]
            if row.refund_reference == refund_reference.strip() and row.superseded_at is None:
                row.superseded_at = now
        mirror = RefundMirror(
            refund_reference=refund_reference.strip(),
            order_reference=order.order_reference,
            line_number=line.line_number,
            amount_usd=_cents_to_money(amount_cents),
            upstream_status_code=upstream_status_code.strip(),
            public_label=_refund_public_label(upstream_status_code.strip(), withdrawn),
            decided_at=decided,
            recorded_at=now,
            recorded_instant=now,
            withdrawn=withdrawn,
            reason_code=reason_code.strip(),
            superseded_at=None,
        )
        key = f"{mirror.refund_reference}:{version}"
        candidate.refund_mirrors[key] = mirror
        self.config = candidate
        stored = self.config.refund_mirrors[key]
        view = _refund_mirror_view(stored)
        view.pop("kind", None)
        view["order_financial_status"] = self.config.paid_orders[order.order_reference] \
            .financial_status
        view["refund_standing"] = _refund_standing(self.config, order.order_reference)
        return view

    @tool
    def list_status_mirrors(
        self,
        kind: Optional[Literal["HOLD", "REFUND"]] = None,
        order_reference: Optional[str] = None,
        hold_reference: Optional[str] = None,
        refund_reference: Optional[str] = None,
        include_superseded: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Find hold and refund mirrors on file, current and optionally superseded.

        Args:
            kind: HOLD or REFUND; omit to return both kinds.
            order_reference: Restrict to one paid order.
            hold_reference: Restrict to one counter hold key.
            refund_reference: Restrict to one returns refund key.
            include_superseded: Include superseded versions with their superseded_at values.
                Defaults to false, which returns only current mirrors.
            limit: Page size 1-100; defaults to 50.
            offset: Rows to skip; defaults to 0.

        Returns:
            mirrors ordered by recorded_at then reference, each with kind, its shared
            reference, order_reference, line_number, status facts and superseded_at; hold
            rows also carry pickup_projection. Plus total, limit and offset.
        """
        if kind is not None and kind not in ("HOLD", "REFUND"):
            return _err("INVALID_KIND", "kind must be HOLD or REFUND.", "kind")
        if not isinstance(include_superseded, bool):
            return _err("INVALID_FIELD",
                        "include_superseded must be true or false.", "include_superseded")
        page, error = self._page_args(limit, offset)
        if error is not None:
            return error
        rows = []
        if kind in (None, "HOLD"):
            for key in sorted(self.config.hold_mirrors):
                row = self.config.hold_mirrors[key]
                if not include_superseded and row.superseded_at is not None:
                    continue
                if order_reference is not None and row.order_reference != order_reference:
                    continue
                if hold_reference is not None and row.hold_reference != hold_reference:
                    continue
                if refund_reference is not None:
                    continue
                rows.append((row.recorded_at, row.hold_reference,
                             _hold_mirror_view(self.config, row)))
        if kind in (None, "REFUND"):
            for key in sorted(self.config.refund_mirrors):
                row = self.config.refund_mirrors[key]
                if not include_superseded and row.superseded_at is not None:
                    continue
                if order_reference is not None and row.order_reference != order_reference:
                    continue
                if refund_reference is not None and row.refund_reference != refund_reference:
                    continue
                if hold_reference is not None:
                    continue
                rows.append((row.recorded_at, row.refund_reference,
                             _refund_mirror_view(row)))
        rows.sort(key=lambda item: (item[0], item[1]))
        page_limit, page_offset = page
        return {
            "mirrors": [item[2] for item in rows[page_offset:page_offset + page_limit]],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    # -- shopper-safe projection -----------------------------------------

    @tool
    def read_shopper_orders(
        self,
        shopper_reference: str,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Serve one signed-in shopper's own orders in storefront labels, newest first.

        Each order shows what was bought at what USD price, the coupon applied, the pickup
        status with its hold reference and local pickup dates, and the refund standing of
        any returned line. No stock count, queue position, stock position version, cost or
        supplier fact, upstream status code or other shopper's record is ever returned.

        Args:
            shopper_reference: Signed-in shopper's account key, e.g. SHP-1001.
            limit: Page size 1-100; defaults to 20.
            offset: Orders to skip; defaults to 0.

        Returns:
            shopper_reference, orders with display_name, placed_on, lines, totals,
            applied_coupon, payment_status, pickup_status, pickup_label, hold_reference,
            pickup_window_start, pickup_window_end and refund_standing, plus total, limit
            and offset.
        """
        account, error = self._require_shopper(shopper_reference)
        if error is not None:
            return error
        page, error = self._page_args(limit, offset)
        if error is not None:
            return error
        rows = [
            order for order in self.config.paid_orders.values()
            if order.shopper_reference == shopper_reference
        ]
        rows.sort(key=lambda order: (order.placed_at, order.order_reference), reverse=True)
        page_limit, page_offset = page
        return {
            "shopper_reference": shopper_reference,
            "orders": [_shopper_label_order(self.config, order) for order in
                       rows[page_offset:page_offset + page_limit]],
            "total": len(rows),
            "limit": page_limit,
            "offset": page_offset,
        }

    # -- reference data ---------------------------------------------------

    @tool
    def get_storefront_reference_data(self) -> dict:
        """Read the closed sets, time zone and current instant the storefront evaluates on.

        Returns:
            currency, time_zone, current_time, counter_hours, variant codes with public
            labels, contact channels, discount kinds, pickup statuses with public labels,
            the refund label table, terms with their course codes, and the payment status.
        """
        return {
            "currency": CURRENCY,
            "time_zone": TIME_ZONE_NAME,
            "current_time": self.config.current_time,
            "counter_hours": COUNTER_HOURS,
            "variant_codes": [
                {"code": code, "public_label": label}
                for code, label in VARIANT_LABELS.items()
            ],
            "contact_channels": ["EMAIL", "SMS"],
            "discount_kinds": ["PERCENT", "AMOUNT"],
            "pickup_statuses": [
                {"status": status, "public_label": label}
                for status, label in PICKUP_LABELS.items()
            ],
            "refund_labels": dict(REFUND_LABELS),
            "payment_statuses": ["PAID"],
            "fulfilment_methods": ["PICKUP"],
            "terms": [
                {
                    "term_code": term.term_code,
                    "classes_begin": term.classes_begin,
                    "course_codes": list(term.course_codes),
                }
                for term in self.config.terms
            ],
            "adoption_lines": sorted({
                offer.adoption_line_reference
                for offer in self.config.course_offers.values()
            }),
            "editions": sorted({
                offer.edition_id for offer in self.config.course_offers.values()
            }),
            "isbn13s": sorted({
                offer.isbn13 for offer in self.config.course_offers.values()
            }),
        }


DATABASE_SCHEMA = [
    ContactCorrection,
    ShopperAccount,
    CourseOffer,
    DiscountScope,
    DiscountCode,
    CartLine,
    AppliedCode,
    Cart,
    OrderLine,
    OrderAppliedCode,
    OrderContact,
    OrderPayment,
    PaidOrder,
    OrderLineHandover,
    HoldMirror,
    RefundMirror,
    TermReference,
    MainModel,
]

TOOL_CLASS = WebStore
