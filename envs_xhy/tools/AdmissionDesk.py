"""AdmissionDesk: timed-entry box office for the Lakeshore Discovery Centre.

Part of the TravelClub ecosystem.  Owns attraction inventory (timed-entry windows),
the published CAD price catalog, admission orders, admission confirmations and the
box office's own payment/refund requests to MemberWallet.
"""

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

try:
    VENUE_TZ = ZoneInfo("America/Toronto")
except Exception:  # pragma: no cover - tzdata unavailable
    VENUE_TZ = timezone(timedelta(hours=-4))

ATTRACTION_ID = "lakeshore-discovery-centre"
VENUE_NAME = "Lakeshore Discovery Centre"
VENUE_ADDRESS = "235 Queens Quay West, Toronto, ON M5J 2G8, Canada"
VENUE_TZ_NAME = "America/Toronto"
SELLING_CURRENCY = "CAD"
RATE = Decimal("0.73")
RATE_EFFECTIVE_DATE = "2026-07-20"
CONVERSION_BASIS = "documented CAD->USD rate as of 2026-07-20"
PRICE_VERSION = "2026-07-01"
HOLD_TTL_MINUTES = 30
MAX_PARTY_SIZE = 20
CENT = Decimal("0.01")

ORDER_STATUSES = [
    "held",
    "payment_requested",
    "payment_failed",
    "change_pending",
    "confirmed",
    "cancelled",
    "expired",
    "replaced",
]
PAYMENT_STATUSES = ["authorized", "captured", "declined", "failed"]
REFUND_STATUSES = ["requested", "pending", "succeeded", "failed", "not_due"]
ACTIVE_ORDER_STATUSES = (
    "held",
    "payment_requested",
    "payment_failed",
    "change_pending",
    "confirmed",
)

PRICE_ORDER = ["ADULT", "SENIOR", "YOUTH", "CHILD", "INFANT"]
PRICE_ROWS = [
    ("ADULT", "Adult", 18, 64, 3800),
    ("SENIOR", "Senior", 65, 120, 3000),
    ("YOUTH", "Youth", 13, 17, 2800),
    ("CHILD", "Child", 3, 12, 1900),
    ("INFANT", "Infant", 0, 2, 0),
]
SLOT_ROWS = [
    ("S-20260919-1100", "2026-09-19", "11:00", "11:30", 40),
    ("S-20260919-1130", "2026-09-19", "11:30", "12:00", 40),
    ("S-20260919-1400", "2026-09-19", "14:00", "14:30", 40),
    ("S-20260920-1030", "2026-09-20", "10:30", "11:00", 40),
]

_HHMM_RE = re.compile(r"^([01][0-9]|2[0-3]):[0-5][0-9]$")


# --------------------------------------------------------------------------- #
# helpers
# --------------------------------------------------------------------------- #
def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    payload: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        payload["field"] = field
    return {"error": payload}


def _parse_date_exact(value: object) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _compose_local(service_date: str, hhmm: str) -> str:
    day = date.fromisoformat(service_date)
    hour = int(hhmm[:2])
    minute = int(hhmm[3:5])
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=VENUE_TZ).isoformat()


def _usd_from_cad(total_cad: int) -> Decimal:
    return (Decimal(total_cad) / Decimal(100) * RATE).quantize(CENT, rounding=ROUND_HALF_UP)


def _as_money(value: object) -> Decimal:
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _finite_money(value: object) -> Optional[Decimal]:
    """Return the value as a finite USD amount rounded to the cent, or None when unusable."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None
    if not amount.is_finite():
        return None
    return amount.quantize(CENT, rounding=ROUND_HALF_UP)


def _is_text(value: object) -> bool:
    return isinstance(value, str)


# --------------------------------------------------------------------------- #
# state models
# --------------------------------------------------------------------------- #
class Attraction(BaseModel):
    """The single Toronto venue the box office sells timed-entry admission for."""

    attraction_id: str = Field(description="Stable venue identifier.")
    name: str = Field(description="Venue display name.")
    address: str = Field(description="Postal address printed on confirmations.")
    timezone: str = Field(description="IANA venue zone, America/Toronto.")
    selling_currency: str = Field(description="ISO 4217 selling currency, CAD.")
    admission_mode: Literal["timed_entry"] = "timed_entry"
    documented_rate_cad_usd: float = Field(default=0.73, description="Peer-published CAD to USD rate.")
    rate_effective_date: str = Field(default=RATE_EFFECTIVE_DATE, description="Date the documented rate took effect.")


class VisitSlot(BaseModel):
    """One sellable timed-entry arrival window."""

    slot_id: str = Field(description="Window id S-YYYYMMDD-HHMM.")
    attraction_id: str
    service_date: str = Field(description="Venue-local visit date YYYY-MM-DD.")
    arrival_start_local: str = Field(description="Arrival window start with the venue offset.")
    arrival_end_local: str = Field(description="Arrival window end with the venue offset.")
    capacity: int = Field(ge=0, description="Total places sellable in the window.")
    places_held: int = Field(default=0, ge=0)
    places_confirmed: int = Field(default=0, ge=0)
    status: Literal["open", "closed"] = "open"
    closed_reason: Optional[str] = None


class AdmissionPrice(BaseModel):
    """Published CAD price catalog row."""

    price_code: Literal["ADULT", "SENIOR", "YOUTH", "CHILD", "INFANT"]
    label: str
    age_min: int
    age_max: int
    unit_price_cad: int = Field(ge=0, description="Price per place in CAD minor units.")
    price_version: str
    effective_from: str
    status: Literal["active", "retired"] = "active"


class OrderLine(BaseModel):
    """One priced admission line on an order."""

    price_code: str
    quantity: int = Field(ge=0)
    unit_price_cad: int = Field(ge=0)
    line_total_cad: int = Field(ge=0)
    price_version: str


class Credential(BaseModel):
    """Admission credential issued at confirmation."""

    barcode: str
    qr_payload: str
    issued_at: str


class CorrectionChange(BaseModel):
    field: str
    from_value: Optional[str] = None
    to_value: Optional[str] = None


class Correction(BaseModel):
    corrected_at: str
    reason: str
    changes: List[CorrectionChange] = Field(default_factory=list)


class RefundInfo(BaseModel):
    amount_usd: float
    status: Literal["requested", "pending", "succeeded", "failed", "not_due"]
    refund_reference: Optional[str] = None
    reason: str


class PendingChange(BaseModel):
    """Snapshot of an order taken before a pending paid amendment."""

    lines: List[OrderLine] = Field(default_factory=list)
    party_size: int = 0
    total_cad: int = 0
    amount_usd: float = 0.0
    status: str = "confirmed"


class AdmissionOrder(BaseModel):
    """The box office's record for one party's timed-entry visit."""

    order_reference: str
    trip_case_reference: str
    member_reference: str
    holder_name: str
    attraction_id: str
    slot_id: str
    service_date: str
    arrival_start_local: str
    arrival_end_local: str
    lines: List[OrderLine] = Field(default_factory=list)
    party_size: int = Field(default=0, ge=0)
    currency: Literal["CAD"] = "CAD"
    total_cad: int = Field(default=0, ge=0)
    amount_usd: float = 0.0
    conversion_rate: float = 0.73
    conversion_basis: str = CONVERSION_BASIS
    status: Literal[
        "held",
        "payment_requested",
        "payment_failed",
        "change_pending",
        "confirmed",
        "cancelled",
        "expired",
        "replaced",
    ] = "held"
    hold_expires_at: Optional[str] = None
    confirmation_number: Optional[str] = None
    credential: Optional[Credential] = None
    payment_method_reference: str
    payment_request_references: List[str] = Field(default_factory=list)
    payment_reference: Optional[str] = None
    payment_status: Optional[Literal["authorized", "captured", "declined", "failed"]] = None
    amount_paid_usd: float = 0.0
    amount_refunded_usd: float = 0.0
    refund: Optional[RefundInfo] = None
    supersedes_order_reference: Optional[str] = None
    replacement_order_reference: Optional[str] = None
    corrections: List[Correction] = Field(default_factory=list)
    pending_change: Optional[PendingChange] = None
    created_at: str
    updated_at: str


class PaymentRequest(BaseModel):
    """AdmissionDesk's ask to MemberWallet and the wallet's answer."""

    request_reference: str
    order_reference: str
    kind: Literal["charge", "additional_charge", "refund"]
    member_reference: str
    payment_method_reference: str
    amount_usd: float
    currency: Literal["USD"] = "USD"
    source_amount_cad: int
    source_currency: Literal["CAD"] = "CAD"
    requesting_party: Literal["AdmissionDesk"] = "AdmissionDesk"
    external_reference: str
    trip_case_reference: str
    capture_method: Literal["manual"] = "manual"
    requested_at: str
    status: Literal[
        "requested",
        "authorized",
        "captured",
        "declined",
        "failed",
        "voided",
        "succeeded",
        "pending",
    ] = "requested"
    payment_reference: Optional[str] = None
    amount_authorized_usd: Optional[float] = None
    decline_reason: Optional[str] = None
    refund_reference: Optional[str] = None
    failure_reason: Optional[str] = None


class OrderEvent(BaseModel):
    """Append-only audit row for one order transition."""

    event_reference: str
    order_reference: str
    type: Literal[
        "order_created",
        "payment_requested",
        "payment_authorized",
        "payment_captured",
        "payment_declined",
        "payment_failed",
        "payment_voided",
        "confirmed",
        "amended",
        "reissued",
        "replaced",
        "corrected",
        "cancelled",
        "expired",
        "refund_requested",
        "refund_succeeded",
        "refund_pending",
        "refund_failed",
    ]
    at: str
    actor: str = "box_office_clerk"
    detail: str = ""
    from_status: Optional[str] = None
    to_status: Optional[str] = None


# --------------------------------------------------------------------------- #
# opening fixtures
# --------------------------------------------------------------------------- #
def _seed_attractions() -> Dict[str, Attraction]:
    return {
        ATTRACTION_ID: Attraction(
            attraction_id=ATTRACTION_ID,
            name=VENUE_NAME,
            address=VENUE_ADDRESS,
            timezone=VENUE_TZ_NAME,
            selling_currency=SELLING_CURRENCY,
            documented_rate_cad_usd=0.73,
            rate_effective_date=RATE_EFFECTIVE_DATE,
        )
    }


def _seed_prices() -> Dict[str, AdmissionPrice]:
    catalog: Dict[str, AdmissionPrice] = {}
    for code, label, age_min, age_max, unit in PRICE_ROWS:
        catalog[code] = AdmissionPrice(
            price_code=code,
            label=label,
            age_min=age_min,
            age_max=age_max,
            unit_price_cad=unit,
            price_version=PRICE_VERSION,
            effective_from=PRICE_VERSION,
            status="active",
        )
    return catalog


def _seed_slots() -> Dict[str, VisitSlot]:
    slots: Dict[str, VisitSlot] = {}
    for slot_id, service_date, start, end, capacity in SLOT_ROWS:
        slots[slot_id] = VisitSlot(
            slot_id=slot_id,
            attraction_id=ATTRACTION_ID,
            service_date=service_date,
            arrival_start_local=_compose_local(service_date, start),
            arrival_end_local=_compose_local(service_date, end),
            capacity=capacity,
            places_held=0,
            places_confirmed=0,
            status="open",
            closed_reason=None,
        )
    return slots


class MainModel(BaseModel):
    """Complete AdmissionDesk state."""

    current_time: str = "2026-07-20T14:00:00+00:00"
    attractions: Dict[str, Attraction] = Field(default_factory=_seed_attractions)
    prices: Dict[str, AdmissionPrice] = Field(default_factory=_seed_prices)
    visit_slots: Dict[str, VisitSlot] = Field(default_factory=_seed_slots)
    orders: Dict[str, AdmissionOrder] = Field(default_factory=dict)
    payment_requests: Dict[str, PaymentRequest] = Field(default_factory=dict)
    events: Dict[str, OrderEvent] = Field(default_factory=dict)
    order_seq: int = 0
    request_seq: int = 0
    event_seq: int = 0
    confirmation_seq: int = 0


AUTHORING_POLICY = {
    "seed": ["/attractions", "/prices", "/visit_slots"],
    "advance": [],
    "protected": [
        "/orders",
        "/payment_requests",
        "/events",
        "/order_seq",
        "/request_seq",
        "/event_seq",
        "/confirmation_seq",
    ],
    "collections": {
        "/attractions": {"key": "attraction_id"},
        "/prices": {"key": "price_code"},
        "/visit_slots": {"key": "slot_id"},
        "/orders": {
            "key": "order_reference",
            "counter": "/order_seq",
            "counter_prefix": "ADO-",
            "counter_offset": 0,
        },
        "/payment_requests": {
            "key": "request_reference",
            "counter": "/request_seq",
            "counter_prefix": "APR-",
            "counter_offset": 0,
        },
        "/events": {
            "key": "event_reference",
            "counter": "/event_seq",
            "counter_prefix": "EVT-",
            "counter_offset": 0,
        },
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authored state."""
    slots = after.get("visit_slots") or {}
    prices = after.get("prices") or {}
    orders = after.get("orders") or {}
    requests = after.get("payment_requests") or {}
    events = after.get("events") or {}

    for slot_id, slot in slots.items():
        held = slot.get("places_held", 0)
        confirmed = slot.get("places_confirmed", 0)
        capacity = slot.get("capacity", 0)
        if held < 0 or confirmed < 0:
            raise ValueError(
                f"visit slot {slot_id}: places_held ({held}) and places_confirmed ({confirmed}) "
                "must not be negative."
            )
        if held + confirmed > capacity:
            raise ValueError(
                f"visit slot {slot_id}: places_held ({held}) + places_confirmed ({confirmed}) "
                f"exceed capacity {capacity}; accepted values keep the sum at or below capacity."
            )

    for order_reference, order in orders.items():
        slot_id = order.get("slot_id")
        if slot_id not in slots:
            raise ValueError(
                f"order {order_reference}: slot_id {slot_id!r} does not exist; accepted values are "
                "window ids from visit_slots."
            )
        lines = order.get("lines") or []
        party = sum(int(line.get("quantity", 0)) for line in lines)
        if party != order.get("party_size"):
            raise ValueError(
                f"order {order_reference}: party_size {order.get('party_size')} must equal the sum of "
                f"line quantities ({party})."
            )
        total = sum(int(line.get("line_total_cad", 0)) for line in lines)
        if total != order.get("total_cad"):
            raise ValueError(
                f"order {order_reference}: total_cad {order.get('total_cad')} must equal the sum of "
                f"line totals ({total})."
            )
        for line in lines:
            code = line.get("price_code")
            if code not in prices:
                raise ValueError(
                    f"order {order_reference}: line price_code {code!r} is not in the price catalog; "
                    f"accepted codes are {sorted(prices)}."
                )
        replacement = order.get("replacement_order_reference")
        if replacement is not None and replacement not in orders:
            raise ValueError(
                f"order {order_reference}: replacement_order_reference {replacement!r} does not exist; "
                "accepted values are existing order references."
            )

    for request_reference, request in requests.items():
        if request.get("order_reference") not in orders:
            raise ValueError(
                f"payment request {request_reference}: order_reference "
                f"{request.get('order_reference')!r} does not exist; accepted values are existing "
                "order references."
            )

    for event_reference, event in events.items():
        if event.get("order_reference") not in orders:
            raise ValueError(
                f"event {event_reference}: order_reference {event.get('order_reference')!r} does not "
                "exist; accepted values are existing order references."
            )


# --------------------------------------------------------------------------- #
# environment
# --------------------------------------------------------------------------- #
class AdmissionDesk:
    """Timed-entry box office for the Lakeshore Discovery Centre."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ------------------------------------------------------------------ #
    # internal helpers
    # ------------------------------------------------------------------ #
    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time)

    def _now_local(self) -> datetime:
        return self._now().astimezone(VENUE_TZ)

    def _stamp(self, moment: datetime) -> str:
        return moment.isoformat()

    def _alloc(self, kind: str) -> str:
        if kind == "order":
            attr, prefix, width, taken = "order_seq", "ADO-", 4, self.config.orders
        elif kind == "request":
            attr, prefix, width, taken = "request_seq", "APR-", 4, self.config.payment_requests
        else:
            attr, prefix, width, taken = "event_seq", "EVT-", 6, self.config.events
        sequence = getattr(self.config, attr)
        while True:
            sequence += 1
            reference = f"{prefix}{sequence:0{width}d}"
            if reference not in taken:
                break
        setattr(self.config, attr, sequence)
        return reference

    def _event(
        self,
        order_reference: str,
        type_: str,
        detail: str,
        from_status: Optional[str],
        to_status: Optional[str],
        at: Optional[datetime] = None,
        actor: str = "box_office_clerk",
    ) -> None:
        moment = at or self._now()
        reference = self._alloc("event")
        self.config.events[reference] = OrderEvent(
            event_reference=reference,
            order_reference=order_reference,
            type=type_,
            at=self._stamp(moment),
            actor=actor,
            detail=detail,
            from_status=from_status,
            to_status=to_status,
        )

    def _issue_credential(self, order: AdmissionOrder, at: datetime) -> None:
        sequence = self.config.confirmation_seq
        while True:
            sequence += 1
            number = f"LDC-2026-{sequence:06d}"
            if all(other.confirmation_number != number for other in self.config.orders.values()):
                break
        self.config.confirmation_seq = sequence
        order.confirmation_number = number
        order.credential = Credential(
            barcode=f"LDC2026{sequence:06d}",
            qr_payload=f"LDC|{order.order_reference}|{order.slot_id}|{order.party_size}",
            issued_at=self._stamp(at),
        )

    def _available(self, slot: VisitSlot) -> int:
        return slot.capacity - slot.places_held - slot.places_confirmed

    def _slot_public(self, slot: VisitSlot) -> dict:
        return {
            "slot_id": slot.slot_id,
            "attraction_id": slot.attraction_id,
            "service_date": slot.service_date,
            "arrival_start_local": slot.arrival_start_local,
            "arrival_end_local": slot.arrival_end_local,
            "capacity": slot.capacity,
            "places_held": slot.places_held,
            "places_confirmed": slot.places_confirmed,
            "places_available": self._available(slot),
            "status": slot.status,
            "closed_reason": slot.closed_reason,
        }

    def _line_public(self, line: OrderLine) -> dict:
        return {
            "price_code": line.price_code,
            "quantity": line.quantity,
            "unit_price_cad": line.unit_price_cad,
            "line_total_cad": line.line_total_cad,
            "price_version": line.price_version,
        }

    def _request_public(self, request: PaymentRequest) -> dict:
        return {
            "request_reference": request.request_reference,
            "order_reference": request.order_reference,
            "kind": request.kind,
            "member_reference": request.member_reference,
            "payment_method_reference": request.payment_method_reference,
            "amount_usd": request.amount_usd,
            "currency": request.currency,
            "source_amount_cad": request.source_amount_cad,
            "source_currency": request.source_currency,
            "requesting_party": request.requesting_party,
            "external_reference": request.external_reference,
            "trip_case_reference": request.trip_case_reference,
            "capture_method": request.capture_method,
            "requested_at": request.requested_at,
            "status": request.status,
            "payment_reference": request.payment_reference,
            "amount_authorized_usd": request.amount_authorized_usd,
            "decline_reason": request.decline_reason,
            "refund_reference": request.refund_reference,
            "failure_reason": request.failure_reason,
        }

    def _event_public(self, event: OrderEvent) -> dict:
        return {
            "event_reference": event.event_reference,
            "order_reference": event.order_reference,
            "type": event.type,
            "at": event.at,
            "actor": event.actor,
            "detail": event.detail,
            "from_status": event.from_status,
            "to_status": event.to_status,
        }

    def _order_events(self, order_reference: str) -> List[OrderEvent]:
        rows = [event for event in self.config.events.values() if event.order_reference == order_reference]
        return sorted(rows, key=lambda event: event.event_reference)

    def _order_requests(self, order_reference: str) -> List[PaymentRequest]:
        rows = [
            request
            for request in self.config.payment_requests.values()
            if request.order_reference == order_reference
        ]
        return sorted(rows, key=lambda request: request.request_reference)

    def _outstanding_charge(self, order_reference: str) -> Optional[PaymentRequest]:
        for request in self._order_requests(order_reference):
            if request.kind in ("charge", "additional_charge") and request.status == "requested":
                return request
        return None

    def _order_public(self, order: AdmissionOrder) -> dict:
        return {
            "order_reference": order.order_reference,
            "trip_case_reference": order.trip_case_reference,
            "member_reference": order.member_reference,
            "holder_name": order.holder_name,
            "attraction_id": order.attraction_id,
            "slot_id": order.slot_id,
            "service_date": order.service_date,
            "arrival_start_local": order.arrival_start_local,
            "arrival_end_local": order.arrival_end_local,
            "lines": [self._line_public(line) for line in order.lines],
            "party_size": order.party_size,
            "currency": order.currency,
            "total_cad": order.total_cad,
            "amount_usd": order.amount_usd,
            "conversion_rate": order.conversion_rate,
            "conversion_basis": order.conversion_basis,
            "status": order.status,
            "hold_expires_at": order.hold_expires_at,
            "confirmation_number": order.confirmation_number,
            "credential": None if order.credential is None else order.credential.model_dump(),
            "payment_method_reference": order.payment_method_reference,
            "payment_reference": order.payment_reference,
            "payment_status": order.payment_status,
            "amount_paid_usd": order.amount_paid_usd,
            "amount_refunded_usd": order.amount_refunded_usd,
            "refund": None if order.refund is None else order.refund.model_dump(),
            "supersedes_order_reference": order.supersedes_order_reference,
            "replacement_order_reference": order.replacement_order_reference,
            "corrections": [
                {
                    "corrected_at": correction.corrected_at,
                    "reason": correction.reason,
                    "changes": [
                        {"field": change.field, "from": change.from_value, "to": change.to_value}
                        for change in correction.changes
                    ],
                }
                for correction in order.corrections
            ],
            "created_at": order.created_at,
            "updated_at": order.updated_at,
        }

    def _parse_lines(
        self,
        raw_lines: object,
        price_version: str,
        recorded_codes: Optional[List[str]] = None,
    ) -> Tuple[Optional[List[OrderLine]], int, int, Optional[dict]]:
        if not isinstance(raw_lines, list) or not raw_lines:
            return None, 0, 0, _err(
                "invalid_request",
                "lines must be a non-empty array of {price_code, quantity} objects.",
                "lines",
            )
        recorded = set(recorded_codes or [])
        seen: List[str] = []
        parsed: List[OrderLine] = []
        total_party = 0
        total_cad = 0
        for index, entry in enumerate(raw_lines):
            if not isinstance(entry, dict):
                return None, 0, 0, _err(
                    "invalid_request",
                    f"lines[{index}] must be an object with price_code and quantity.",
                    "lines",
                )
            code = entry.get("price_code")
            quantity = entry.get("quantity")
            if not _is_text(code) or not code:
                return None, 0, 0, _err(
                    "invalid_request",
                    f"lines[{index}].price_code must be a price code from the published catalog.",
                    "lines",
                )
            if not _is_int(quantity) or quantity <= 0:
                return None, 0, 0, _err(
                    "invalid_request",
                    f"lines[{index}].quantity must be a positive whole number of places.",
                    "lines",
                )
            if code in seen:
                return None, 0, 0, _err(
                    "duplicate_price_code",
                    f"price_code {code} appears more than once in lines; combine it into a single line.",
                    "lines",
                )
            seen.append(code)
            price = self.config.prices.get(code)
            if price is None or price.price_version != price_version:
                return None, 0, 0, _err(
                    "unknown_price_code",
                    f"price_code {code} is not published at price version {price_version}; accepted codes are "
                    f"{sorted(self.config.prices)}.",
                    "lines",
                )
            if price.status != "active" and code not in recorded:
                return None, 0, 0, _err(
                    "unknown_price_code",
                    f"price_code {code} is retired and cannot be used on this order.",
                    "lines",
                )
            line_total = price.unit_price_cad * quantity
            parsed.append(
                OrderLine(
                    price_code=code,
                    quantity=quantity,
                    unit_price_cad=price.unit_price_cad,
                    line_total_cad=line_total,
                    price_version=price.price_version,
                )
            )
            total_party += quantity
            total_cad += line_total
        if total_party > MAX_PARTY_SIZE:
            return None, 0, 0, _err(
                "party_too_large",
                f"A party of {total_party} exceeds the maximum of {MAX_PARTY_SIZE} places per order.",
                "lines",
            )
        return parsed, total_party, total_cad, None

    def _new_request(
        self,
        order: AdmissionOrder,
        kind: str,
        amount_usd: Decimal,
        source_amount_cad: int,
        at: datetime,
    ) -> PaymentRequest:
        reference = self._alloc("request")
        request = PaymentRequest(
            request_reference=reference,
            order_reference=order.order_reference,
            kind=kind,
            member_reference=order.member_reference,
            payment_method_reference=order.payment_method_reference,
            amount_usd=float(amount_usd),
            source_amount_cad=source_amount_cad,
            external_reference=order.order_reference,
            trip_case_reference=order.trip_case_reference,
            requested_at=self._stamp(at),
            status="requested",
        )
        self.config.payment_requests[reference] = request
        order.payment_request_references.append(reference)
        return request

    def _void_outstanding_charges(self, order: AdmissionOrder, at: datetime) -> None:
        for request in self._order_requests(order.order_reference):
            if request.kind in ("charge", "additional_charge") and request.status == "requested":
                request.status = "voided"
                self._event(
                    order.order_reference,
                    "payment_voided",
                    f"voided {request.kind} request {request.request_reference}",
                    order.status,
                    order.status,
                    at,
                )

    # ------------------------------------------------------------------ #
    # tools
    # ------------------------------------------------------------------ #
    @tool
    def get_reference_data(self) -> dict:
        """Read the venue facts, documented CAD->USD conversion, price catalog and closed vocabularies.

        Args:
            None.

        Returns:
            dict: venue details, conversion rate with basis/effective date/rounding, the active price
            catalog at its price_version, the order/payment/refund status vocabularies, the
            standard_24h cancellation policy and the hold TTL in minutes.
        """
        attraction = next(iter(self.config.attractions.values()))
        prices = [self.config.prices[code] for code in PRICE_ORDER if code in self.config.prices]
        return {
            "venue": {
                "attraction_id": attraction.attraction_id,
                "name": attraction.name,
                "address": attraction.address,
                "timezone": attraction.timezone,
                "selling_currency": attraction.selling_currency,
                "admission_mode": attraction.admission_mode,
            },
            "conversion": {
                "rate_cad_usd": attraction.documented_rate_cad_usd,
                "basis": CONVERSION_BASIS,
                "effective_date": attraction.rate_effective_date,
                "source": "MemberWallet",
                "rounding": "half_up_to_cent",
            },
            "price_catalog": {
                "price_version": PRICE_VERSION,
                "effective_from": PRICE_VERSION,
                "prices": [
                    {
                        "price_code": price.price_code,
                        "label": price.label,
                        "age_min": price.age_min,
                        "age_max": price.age_max,
                        "unit_price_cad": price.unit_price_cad,
                        "unit_price_display": f"{Decimal(price.unit_price_cad) / 100:.2f} CAD",
                        "status": price.status,
                    }
                    for price in prices
                ],
            },
            "order_statuses": list(ORDER_STATUSES),
            "payment_statuses": list(PAYMENT_STATUSES),
            "refund_statuses": list(REFUND_STATUSES),
            "payment_request_kinds": ["charge", "additional_charge", "refund"],
            "cancellation_policy": {
                "code": "standard_24h",
                "refund_boundary_hours": 24,
                "description": (
                    "Full refund of the outstanding paid amount when the order is cancelled at least 24 "
                    "hours before the arrival window start in America/Toronto; no refund inside 24 hours."
                ),
            },
            "hold_ttl_minutes": HOLD_TTL_MINUTES,
        }

    @tool
    def list_visit_slots(
        self,
        service_date: Optional[str] = None,
        slot_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict:
        """List timed-entry windows with capacity, held and confirmed counters and remaining places.

        Args:
            service_date: Optional venue-local visit date YYYY-MM-DD to filter on.
            slot_id: Optional exact window id such as S-20260919-1100.
            status: Optional window status filter, 'open' or 'closed'.

        Returns:
            dict: slots ordered by arrival start, each with capacity, places_held, places_confirmed,
            computed places_available, status and closed_reason, plus count. No match returns an
            empty list and count 0.
        """
        if service_date is not None:
            if _parse_date_exact(service_date) is None:
                return _err(
                    "invalid_request",
                    "service_date must be a calendar date formatted YYYY-MM-DD.",
                    "service_date",
                )
        if slot_id is not None and not _is_text(slot_id):
            return _err("invalid_request", "slot_id must be a string.", "slot_id")
        if status is not None:
            if not _is_text(status) or status not in ("open", "closed"):
                return _err("invalid_request", "status must be 'open' or 'closed'.", "status")

        rows = list(self.config.visit_slots.values())
        if service_date is not None:
            rows = [slot for slot in rows if slot.service_date == service_date]
        if slot_id is not None:
            rows = [slot for slot in rows if slot.slot_id == slot_id]
        if status is not None:
            rows = [slot for slot in rows if slot.status == status]
        rows.sort(key=lambda slot: (slot.arrival_start_local, slot.slot_id))
        return {"slots": [self._slot_public(slot) for slot in rows], "count": len(rows)}

    @tool
    def publish_visit_slots(
        self,
        service_date: str,
        slots: List[Dict[str, Union[str, int]]],
    ) -> dict:
        """Publish one or more sellable timed-entry windows for a venue-local service date.

        Args:
            service_date: Venue-local visit date YYYY-MM-DD, not before the current venue-local date.
            slots: Non-empty array of objects {arrival_start, arrival_end, capacity} where the times are
                HH:MM venue-local and capacity is a whole number of places greater than zero.

        Returns:
            dict: service_date and the created windows with their derived slot_id, arrival instants,
            capacity, counters, places_available and status. The whole batch is refused atomically on
            an invalid window, a duplicate id or an overlapping window.
        """
        parsed_date = _parse_date_exact(service_date)
        if parsed_date is None:
            return _err(
                "invalid_request",
                "service_date must be a calendar date formatted YYYY-MM-DD.",
                "service_date",
            )
        now = self._now()
        now_local = now.astimezone(VENUE_TZ)
        if parsed_date < now_local.date():
            return _err(
                "invalid_request",
                f"service_date {service_date} is before the current venue-local date "
                f"{now_local.date().isoformat()}.",
                "service_date",
            )
        if not isinstance(slots, list) or not slots:
            return _err(
                "invalid_request",
                "slots must be a non-empty array of windows.",
                "slots",
            )

        existing = [
            (slot.slot_id, datetime.fromisoformat(slot.arrival_start_local), datetime.fromisoformat(slot.arrival_end_local))
            for slot in self.config.visit_slots.values()
            if slot.service_date == service_date
        ]
        planned: List[Tuple[str, datetime, datetime, int]] = []
        for index, entry in enumerate(slots):
            if not isinstance(entry, dict):
                return _err(
                    "invalid_request",
                    f"slots[{index}] must be an object with arrival_start, arrival_end and capacity.",
                    "slots",
                )
            start_raw = entry.get("arrival_start")
            end_raw = entry.get("arrival_end")
            capacity = entry.get("capacity")
            if not _is_text(start_raw) or not _HHMM_RE.match(start_raw):
                return _err(
                    "invalid_request",
                    f"slots[{index}].arrival_start must be a venue-local time formatted HH:MM.",
                    "slots",
                )
            if not _is_text(end_raw) or not _HHMM_RE.match(end_raw):
                return _err(
                    "invalid_request",
                    f"slots[{index}].arrival_end must be a venue-local time formatted HH:MM.",
                    "slots",
                )
            if not _is_int(capacity) or capacity <= 0:
                return _err(
                    "invalid_request",
                    f"slots[{index}].capacity must be a whole number of places greater than zero.",
                    "slots",
                )
            start_dt = datetime(
                parsed_date.year,
                parsed_date.month,
                parsed_date.day,
                int(start_raw[:2]),
                int(start_raw[3:5]),
                tzinfo=VENUE_TZ,
            )
            end_dt = datetime(
                parsed_date.year,
                parsed_date.month,
                parsed_date.day,
                int(end_raw[:2]),
                int(end_raw[3:5]),
                tzinfo=VENUE_TZ,
            )
            if end_dt <= start_dt:
                return _err(
                    "invalid_request",
                    f"slots[{index}].arrival_end {end_raw} must be later than arrival_start {start_raw}.",
                    "slots",
                )
            if start_dt <= now:
                return _err(
                    "window_passed",
                    f"slots[{index}] starts at {start_dt.isoformat()}, which is not after the current time.",
                    "slots",
                )
            new_slot_id = f"S-{parsed_date.strftime('%Y%m%d')}-{start_raw[:2]}{start_raw[3:5]}"
            if any(item[0] == new_slot_id for item in existing) or any(
                item[0] == new_slot_id for item in planned
            ):
                return _err(
                    "duplicate_slot",
                    f"Window id {new_slot_id} already exists for {service_date}.",
                    "slots",
                )
            for other_id, other_start, other_end in existing + [(p[0], p[1], p[2]) for p in planned]:
                if start_dt < other_end and other_start < end_dt:
                    return _err(
                        "slot_overlap",
                        f"Window {start_raw}-{end_raw} overlaps existing window {other_id}.",
                        "slots",
                    )
            planned.append((new_slot_id, start_dt, end_dt, capacity))

        created: List[dict] = []
        for new_slot_id, start_dt, end_dt, capacity in planned:
            slot = VisitSlot(
                slot_id=new_slot_id,
                attraction_id=ATTRACTION_ID,
                service_date=service_date,
                arrival_start_local=start_dt.isoformat(),
                arrival_end_local=end_dt.isoformat(),
                capacity=capacity,
                places_held=0,
                places_confirmed=0,
                status="open",
                closed_reason=None,
            )
            self.config.visit_slots[new_slot_id] = slot
            created.append(self._slot_public(slot))
        return {"service_date": service_date, "created": created}

    @tool
    def set_visit_slot_status(
        self,
        slot_id: str,
        status: str,
        closed_reason: Optional[str] = None,
    ) -> dict:
        """Close a timed-entry window for a private event or closure, or reopen it.

        Args:
            slot_id: Window to change, from list_visit_slots or publish_visit_slots.
            status: Target status, 'open' or 'closed'.
            closed_reason: Reason shown to the clerk; required when closing and ignored when reopening.

        Returns:
            dict: the window with its status, closed_reason, capacity, held and confirmed counters and
            remaining places. Existing orders are untouched either way.
        """
        if not _is_text(slot_id) or not slot_id:
            return _err("invalid_request", "slot_id must be a window id.", "slot_id")
        if not _is_text(status) or status not in ("open", "closed"):
            return _err("invalid_request", "status must be 'open' or 'closed'.", "status")
        slot = self.config.visit_slots.get(slot_id)
        if slot is None:
            return _err(
                "slot_not_found",
                f"No visit slot {slot_id}; use list_visit_slots to find an existing window.",
                "slot_id",
            )
        if status == "closed":
            if not _is_text(closed_reason) or not closed_reason.strip():
                return _err(
                    "closed_reason_required",
                    "A closed_reason is required when closing a visit slot.",
                    "closed_reason",
                )
            slot.status = "closed"
            slot.closed_reason = closed_reason
        else:
            slot.status = "open"
            slot.closed_reason = None
        return {
            "slot_id": slot.slot_id,
            "status": slot.status,
            "closed_reason": slot.closed_reason,
            "capacity": slot.capacity,
            "places_held": slot.places_held,
            "places_confirmed": slot.places_confirmed,
            "places_available": self._available(slot),
        }

    @tool
    def create_admission_order(
        self,
        trip_case_reference: str,
        member_reference: str,
        holder_name: str,
        slot_id: str,
        lines: List[Dict[str, Union[str, int]]],
        payment_method_reference: str,
    ) -> dict:
        """Hold places in a timed-entry window for a trip party, priced in CAD and converted to USD.

        Args:
            trip_case_reference: Opaque TripDesk case id the coordinator's admission request carried.
            member_reference: Member identity supplied by TripDesk from MemberWallet.
            holder_name: Name the admission credential will be issued to.
            slot_id: Target timed-entry window from list_visit_slots, e.g. S-20260919-1100.
            lines: Admission mix, one or more objects {price_code, quantity}; price_code is one of
                ADULT, SENIOR, YOUTH, CHILD, INFANT and quantity is a positive whole number.
            payment_method_reference: Saved method the coordinator selected; every charge for this
                order must name this same reference.

        Returns:
            dict: the held order with priced lines, party_size, total_cad, amount_usd, conversion basis,
            hold_expires_at and status 'held'. No state changes when the request is refused.
        """
        for name, value in (
            ("trip_case_reference", trip_case_reference),
            ("member_reference", member_reference),
            ("holder_name", holder_name),
            ("slot_id", slot_id),
            ("payment_method_reference", payment_method_reference),
        ):
            if not _is_text(value) or not value.strip():
                return _err("invalid_request", f"{name} is required.", name)

        slot = self.config.visit_slots.get(slot_id)
        if slot is None:
            return _err(
                "slot_not_found",
                f"No visit slot {slot_id}; use list_visit_slots to find an existing window.",
                "slot_id",
            )
        if slot.status != "open":
            return _err(
                "slot_closed",
                f"Window {slot_id} is closed ({slot.closed_reason}); choose an open window.",
                "slot_id",
            )
        now = self._now()
        if datetime.fromisoformat(slot.arrival_start_local) <= now:
            return _err(
                "window_passed",
                f"Window {slot_id} starts at {slot.arrival_start_local}, which is not after the current time.",
                "slot_id",
            )

        parsed_lines, party_size, total_cad, problem = self._parse_lines(lines, PRICE_VERSION)
        if problem is not None:
            return problem

        available = self._available(slot)
        if party_size > available:
            return _err(
                "insufficient_capacity",
                f"Only {available} places remain in window {slot_id} for a party of {party_size}.",
                "lines",
            )

        for existing in self.config.orders.values():
            if (
                existing.trip_case_reference == trip_case_reference
                and existing.slot_id == slot_id
                and existing.status in ACTIVE_ORDER_STATUSES
            ):
                return _err(
                    "duplicate_active_order",
                    f"Order {existing.order_reference} is already {existing.status} for case "
                    f"{trip_case_reference} in window {slot_id}.",
                    "slot_id",
                )

        attraction = next(iter(self.config.attractions.values()))
        created_at = now
        order_reference = self._alloc("order")
        order = AdmissionOrder(
            order_reference=order_reference,
            trip_case_reference=trip_case_reference,
            member_reference=member_reference,
            holder_name=holder_name,
            attraction_id=attraction.attraction_id,
            slot_id=slot.slot_id,
            service_date=slot.service_date,
            arrival_start_local=slot.arrival_start_local,
            arrival_end_local=slot.arrival_end_local,
            lines=parsed_lines,
            party_size=party_size,
            currency="CAD",
            total_cad=total_cad,
            amount_usd=float(_usd_from_cad(total_cad)),
            conversion_rate=attraction.documented_rate_cad_usd,
            conversion_basis=CONVERSION_BASIS,
            status="held",
            hold_expires_at=self._stamp(created_at + timedelta(minutes=HOLD_TTL_MINUTES)),
            payment_method_reference=payment_method_reference,
            created_at=self._stamp(created_at),
            updated_at=self._stamp(created_at),
        )
        self.config.orders[order_reference] = order
        slot.places_held += party_size
        self._event(
            order_reference,
            "order_created",
            f"held {party_size} places in {slot.slot_id} for {order.amount_usd:.2f} USD",
            None,
            "held",
            created_at,
        )
        return self._order_public(order)

    @tool
    def request_admission_payment(
        self,
        order_reference: str,
        payment_method_reference: str,
    ) -> dict:
        """Ask MemberWallet to authorize an order's USD total against the saved method on the order.

        Args:
            order_reference: Order to charge, from create_admission_order or a later order read.
            payment_method_reference: Saved method being charged; it must equal the method recorded on
                the order, because a different method needs a fresh selection from TripDesk.

        Returns:
            dict: order_reference, order status 'payment_requested', hold_expires_at and the new
            payment_request with its request_reference, kind, amount_usd and source CAD amount.
        """
        if not _is_text(order_reference) or not order_reference:
            return _err("invalid_request", "order_reference is required.", "order_reference")
        if not _is_text(payment_method_reference) or not payment_method_reference:
            return _err(
                "invalid_request",
                "payment_method_reference is required.",
                "payment_method_reference",
            )
        order = self.config.orders.get(order_reference)
        if order is None:
            return _err(
                "order_not_found",
                f"No admission order {order_reference}.",
                "order_reference",
            )
        if order.status not in ("held", "payment_failed"):
            return _err(
                "invalid_status",
                f"Order {order_reference} is {order.status}; only held or payment_failed orders can be charged.",
                "order_reference",
            )
        now = self._now()
        if order.hold_expires_at is not None and datetime.fromisoformat(order.hold_expires_at) <= now:
            return _err(
                "hold_expired",
                f"The hold on order {order_reference} lapsed at {order.hold_expires_at}; re-hold the places.",
                "order_reference",
            )
        if payment_method_reference != order.payment_method_reference:
            return _err(
                "payment_method_mismatch",
                f"The method on the order is {order.payment_method_reference}; a different saved method "
                "requires a new selection from TripDesk.",
                "payment_method_reference",
            )
        outstanding = self._outstanding_charge(order_reference)
        if outstanding is not None:
            return _err(
                "outstanding_payment_request",
                f"Payment request {outstanding.request_reference} is still outstanding on order "
                f"{order_reference}; record its result first.",
                "order_reference",
            )
        request = self._new_request(order, "charge", _as_money(order.amount_usd), order.total_cad, now)
        previous = order.status
        order.status = "payment_requested"
        order.updated_at = self._stamp(now)
        self._event(
            order_reference,
            "payment_requested",
            f"asked MemberWallet for {request.amount_usd:.2f} USD as {request.request_reference}",
            previous,
            order.status,
            now,
        )
        return {
            "order_reference": order.order_reference,
            "status": order.status,
            "hold_expires_at": order.hold_expires_at,
            "payment_request": self._request_public(request),
        }

    @tool
    def record_payment_result(
        self,
        request_reference: str,
        status: str,
        payment_reference: Optional[str] = None,
        amount_authorized_usd: Optional[float] = None,
        decline_reason: Optional[str] = None,
    ) -> dict:
        """Record MemberWallet's answer to an outstanding charge or additional-charge request.

        Args:
            request_reference: Payment request being settled, from request_admission_payment, change,
                or reissue.
            status: Wallet answer: 'authorized', 'captured', 'declined' or 'failed'.
            payment_reference: MemberWallet payment reference; required for authorized or captured.
            amount_authorized_usd: USD amount the wallet reported; required for authorized or captured
                and must equal the requested amount.
            decline_reason: Wallet decline or failure reason, readable on the order afterwards.

        Returns:
            dict: request_reference, order_reference, kind, request_status, payment_reference,
            amount_authorized_usd and an order summary with its status, payment_status, amount_paid_usd
            and hold_expires_at.
        """
        if not _is_text(request_reference) or not request_reference:
            return _err("invalid_request", "request_reference is required.", "request_reference")
        if not _is_text(status) or status not in ("authorized", "captured", "declined", "failed"):
            return _err(
                "invalid_request",
                "status must be 'authorized', 'captured', 'declined' or 'failed'.",
                "status",
            )
        request = self.config.payment_requests.get(request_reference)
        if request is None:
            return _err(
                "request_not_found",
                f"No payment request {request_reference}.",
                "request_reference",
            )
        if request.kind == "refund":
            return _err(
                "wrong_request_kind",
                f"Payment request {request_reference} is a refund request; use record_refund_result.",
                "request_reference",
            )
        if request.status != "requested":
            return _err(
                "request_already_settled",
                f"Payment request {request_reference} is already {request.status}.",
                "request_reference",
            )
        order = self.config.orders.get(request.order_reference)
        if order is None:
            return _err(
                "order_not_found",
                f"Payment request {request_reference} refers to missing order {request.order_reference}.",
                "request_reference",
            )

        success = status in ("authorized", "captured")
        reported: Optional[Decimal] = None
        if amount_authorized_usd is not None:
            reported = _finite_money(amount_authorized_usd)
            if reported is None:
                return _err(
                    "invalid_request",
                    "amount_authorized_usd must be a finite number of US dollars.",
                    "amount_authorized_usd",
                )
        if success:
            if not _is_text(payment_reference) or not payment_reference.strip():
                return _err(
                    "invalid_request",
                    f"payment_reference is required when status is {status}.",
                    "payment_reference",
                )
            if reported is None:
                return _err(
                    "invalid_request",
                    f"amount_authorized_usd is required when status is {status}.",
                    "amount_authorized_usd",
                )
            if reported != _as_money(request.amount_usd):
                return _err(
                    "amount_mismatch",
                    f"The request is for {request.amount_usd:.2f} USD; a different authorized amount cannot "
                    "be recorded.",
                    "amount_authorized_usd",
                )
        else:
            if decline_reason is not None and not _is_text(decline_reason):
                return _err("invalid_request", "decline_reason must be a string.", "decline_reason")

        now = self._now()
        previous_status = order.status
        request.status = status
        if success:
            request.payment_reference = payment_reference
            request.amount_authorized_usd = float(reported)
            order.payment_reference = payment_reference
            order.payment_status = status
            order.amount_paid_usd = float(_as_money(order.amount_paid_usd) + reported)
            if request.kind == "additional_charge" and order.status == "change_pending":
                if order.pending_change is not None:
                    order.status = order.pending_change.status
                else:
                    order.status = "confirmed"
                order.pending_change = None
            order.updated_at = self._stamp(now)
            self._event(
                order.order_reference,
                "payment_authorized" if status == "authorized" else "payment_captured",
                f"{request.kind} {request.request_reference} {status} for {request.amount_usd:.2f} USD",
                previous_status,
                order.status,
                now,
                actor="member_wallet",
            )
        else:
            request.decline_reason = decline_reason
            if request.kind == "additional_charge" and order.pending_change is not None:
                snapshot = order.pending_change
                delta = order.party_size - snapshot.party_size
                slot = self.config.visit_slots.get(order.slot_id)
                if slot is not None and delta:
                    if snapshot.status == "confirmed":
                        slot.places_confirmed = max(0, slot.places_confirmed - delta)
                    else:
                        slot.places_held = max(0, slot.places_held - delta)
                order.lines = snapshot.lines
                order.party_size = snapshot.party_size
                order.total_cad = snapshot.total_cad
                order.amount_usd = snapshot.amount_usd
                order.status = snapshot.status
                order.pending_change = None
            elif order.status == "payment_requested":
                order.status = "payment_failed"
                order.payment_status = status
            order.updated_at = self._stamp(now)
            self._event(
                order.order_reference,
                "payment_declined" if status == "declined" else "payment_failed",
                f"{request.kind} {request.request_reference} {status}: {decline_reason or 'no reason given'}",
                previous_status,
                order.status,
                now,
                actor="member_wallet",
            )

        return {
            "request_reference": request.request_reference,
            "order_reference": order.order_reference,
            "kind": request.kind,
            "request_status": request.status,
            "payment_reference": request.payment_reference,
            "amount_authorized_usd": request.amount_authorized_usd,
            "decline_reason": request.decline_reason,
            "order": {
                "order_reference": order.order_reference,
                "status": order.status,
                "payment_status": order.payment_status,
                "payment_reference": order.payment_reference,
                "decline_reason": request.decline_reason,
                "amount_paid_usd": order.amount_paid_usd,
                "party_size": order.party_size,
                "total_cad": order.total_cad,
                "amount_usd": order.amount_usd,
                "hold_expires_at": order.hold_expires_at,
            },
        }

    @tool
    def confirm_admission_order(self, order_reference: str) -> dict:
        """Confirm an authorized, fully paid order, issuing a confirmation number and credential.

        Args:
            order_reference: Order to confirm; it must already carry an authorized or captured payment
                covering its full USD total, with no outstanding charge request.

        Returns:
            dict: the confirmed order with status, visit window, party_size, total_cad, amount_usd,
            payment_status, payment_reference, confirmation_number, credential and cleared
            hold_expires_at.
        """
        if not _is_text(order_reference) or not order_reference:
            return _err("invalid_request", "order_reference is required.", "order_reference")
        order = self.config.orders.get(order_reference)
        if order is None:
            return _err(
                "order_not_found",
                f"No admission order {order_reference}.",
                "order_reference",
            )
        if order.status == "confirmed":
            return _err(
                "invalid_status",
                f"Order {order_reference} is already confirmed.",
                "order_reference",
            )
        if order.status not in ("payment_requested", "payment_failed"):
            return _err(
                "invalid_status",
                f"Order {order_reference} is {order.status}; only a held order with a payment can be confirmed.",
                "order_reference",
            )
        if order.payment_status not in ("authorized", "captured"):
            return _err(
                "payment_not_authorized",
                f"Order {order_reference} has no authorized or captured payment.",
                "order_reference",
            )
        if _as_money(order.amount_paid_usd) < _as_money(order.amount_usd):
            return _err(
                "payment_incomplete",
                f"Order {order_reference} has {order.amount_paid_usd:.2f} USD paid of "
                f"{order.amount_usd:.2f} USD; settle the outstanding amount before confirming.",
                "order_reference",
            )
        now = self._now()
        if order.hold_expires_at is not None and datetime.fromisoformat(order.hold_expires_at) <= now:
            return _err(
                "hold_expired",
                f"The hold on order {order_reference} lapsed at {order.hold_expires_at}.",
                "order_reference",
            )
        outstanding = self._outstanding_charge(order_reference)
        if outstanding is not None:
            return _err(
                "outstanding_payment_request",
                f"Payment request {outstanding.request_reference} is still outstanding on order "
                f"{order_reference}; record its result first.",
                "order_reference",
            )
        slot = self.config.visit_slots.get(order.slot_id)
        if slot is None:
            return _err(
                "slot_not_found",
                f"Order {order_reference} refers to missing window {order.slot_id}.",
                "order_reference",
            )
        if slot.status != "open":
            return _err(
                "slot_closed",
                f"Window {slot.slot_id} was closed ({slot.closed_reason}); the order cannot be confirmed.",
                "order_reference",
            )

        previous = order.status
        order.status = "confirmed"
        self._issue_credential(order, now)
        order.hold_expires_at = None
        order.updated_at = self._stamp(now)
        slot.places_held = max(0, slot.places_held - order.party_size)
        slot.places_confirmed += order.party_size
        self._event(
            order_reference,
            "confirmed",
            f"confirmed {order.party_size} places in {order.slot_id} as {order.confirmation_number}",
            previous,
            order.status,
            now,
        )
        return {
            "order_reference": order.order_reference,
            "status": order.status,
            "slot_id": order.slot_id,
            "service_date": order.service_date,
            "arrival_start_local": order.arrival_start_local,
            "arrival_end_local": order.arrival_end_local,
            "party_size": order.party_size,
            "total_cad": order.total_cad,
            "amount_usd": order.amount_usd,
            "payment_status": order.payment_status,
            "payment_reference": order.payment_reference,
            "confirmation_number": order.confirmation_number,
            "credential": None if order.credential is None else order.credential.model_dump(),
            "hold_expires_at": order.hold_expires_at,
        }

    @tool
    def change_admission_order(
        self,
        order_reference: str,
        reason: str,
        lines: Optional[List[Dict[str, Union[str, int]]]] = None,
        holder_name: Optional[str] = None,
    ) -> dict:
        """Change the admission mix, party size or holder name of an order without moving its window.

        Args:
            order_reference: Order to amend, from create_admission_order or a read.
            reason: Why the change was requested, stored on the order's revision history.
            lines: Complete replacement admission mix of {price_code, quantity}; omit to keep the mix.
                Lines are re-priced from the price version already recorded on the order.
            holder_name: Replacement holder name for the credential; omit to keep the current name.

        Returns:
            dict: the amended order with its lines, party_size, total_cad, amount_usd, amount_paid_usd,
            status and confirmation_number, plus any payment_request raised for the money difference.
            When any payment is already recorded a higher total moves the order to change_pending with an
            additional_charge request, so it cannot be confirmed until that charge is settled.
        """
        if not _is_text(order_reference) or not order_reference:
            return _err("invalid_request", "order_reference is required.", "order_reference")
        if not _is_text(reason) or not reason.strip():
            return _err("invalid_request", "reason is required.", "reason")
        if lines is None and holder_name is None:
            return _err(
                "no_changes",
                "Supply lines, holder_name or both; nothing would change.",
                "lines",
            )
        if holder_name is not None and (not _is_text(holder_name) or not holder_name.strip()):
            return _err("invalid_request", "holder_name must be a non-blank name.", "holder_name")
        order = self.config.orders.get(order_reference)
        if order is None:
            return _err("order_not_found", f"No admission order {order_reference}.", "order_reference")
        if order.status in ("cancelled", "expired", "replaced", "change_pending"):
            return _err(
                "invalid_status",
                f"Order {order_reference} is {order.status} and cannot be changed.",
                "order_reference",
            )
        outstanding = self._outstanding_charge(order_reference)
        if outstanding is not None:
            return _err(
                "outstanding_payment_request",
                f"Payment request {outstanding.request_reference} is still outstanding on order "
                f"{order_reference}; record its result before changing the order.",
                "order_reference",
            )

        recorded_codes = [line.price_code for line in order.lines]
        price_version = order.lines[0].price_version if order.lines else PRICE_VERSION
        if lines is not None:
            parsed_lines, new_party, new_total, problem = self._parse_lines(
                lines, price_version, recorded_codes
            )
            if problem is not None:
                return problem
        else:
            parsed_lines = list(order.lines)
            new_party = order.party_size
            new_total = order.total_cad
        new_amount = float(_usd_from_cad(new_total))

        if lines is None and holder_name == order.holder_name:
            return _err(
                "no_changes",
                "Supply at least one value that differs from the stored order.",
                "holder_name",
            )

        old_party = order.party_size
        old_total = order.total_cad
        old_amount = _as_money(order.amount_usd)
        delta_party = new_party - old_party
        slot = self.config.visit_slots.get(order.slot_id)
        if slot is None:
            return _err(
                "slot_not_found",
                f"Order {order_reference} refers to missing window {order.slot_id}.",
                "order_reference",
            )
        if delta_party > 0:
            if slot.status != "open":
                return _err(
                    "slot_closed",
                    f"Window {slot.slot_id} is closed ({slot.closed_reason}); a party increase is not possible.",
                    "lines",
                )
            available = self._available(slot)
            if delta_party > available:
                return _err(
                    "insufficient_capacity",
                    f"Window {slot.slot_id} has {available} place(s) available for an increase of "
                    f"{delta_party}.",
                    "lines",
                )

        now = self._now()
        previous_status = order.status
        changes: List[CorrectionChange] = []
        if holder_name is not None and holder_name != order.holder_name:
            changes.append(
                CorrectionChange(field="holder_name", from_value=order.holder_name, to_value=holder_name)
            )
            order.holder_name = holder_name
        if lines is not None:
            changes.append(
                CorrectionChange(field="party_size", from_value=str(old_party), to_value=str(new_party))
            )
            changes.append(
                CorrectionChange(field="total_cad", from_value=str(old_total), to_value=str(new_total))
            )
        order.corrections.append(
            Correction(corrected_at=self._stamp(now), reason=reason, changes=changes)
        )

        request: Optional[PaymentRequest] = None
        money_committed = order.status == "confirmed" or _as_money(order.amount_paid_usd) > 0
        if money_committed:
            snapshot = PendingChange(
                lines=[line.model_copy() for line in order.lines],
                party_size=order.party_size,
                total_cad=order.total_cad,
                amount_usd=order.amount_usd,
                status=order.status,
            )
            order.lines = parsed_lines
            order.party_size = new_party
            order.total_cad = new_total
            order.amount_usd = new_amount
            if delta_party:
                if order.status == "confirmed":
                    slot.places_confirmed = max(0, slot.places_confirmed + delta_party)
                else:
                    slot.places_held = max(0, slot.places_held + delta_party)
            difference = _as_money(new_amount) - old_amount
            if difference > 0:
                request = self._new_request(
                    order, "additional_charge", difference, new_total - old_total, now
                )
                order.status = "change_pending"
                order.pending_change = snapshot
                self._event(
                    order_reference,
                    "payment_requested",
                    f"additional charge {request.request_reference} for {difference:.2f} USD",
                    previous_status,
                    order.status,
                    now,
                )
            elif difference < 0:
                request = self._new_request(
                    order, "refund", -difference, old_total - new_total, now
                )
                order.refund = RefundInfo(
                    amount_usd=float(-difference),
                    status="requested",
                    refund_reference=None,
                    reason=f"downward change: {reason}",
                )
                self._event(
                    order_reference,
                    "refund_requested",
                    f"refund {request.request_reference} for {-difference:.2f} USD",
                    previous_status,
                    order.status,
                    now,
                )
        else:
            order.lines = parsed_lines
            order.party_size = new_party
            order.total_cad = new_total
            order.amount_usd = new_amount
            if delta_party:
                slot.places_held = max(0, slot.places_held + delta_party)

        order.updated_at = self._stamp(now)
        self._event(
            order_reference,
            "amended",
            f"{reason} (party {old_party}->{new_party}, {old_amount:.2f}->{new_amount:.2f} USD)",
            previous_status,
            order.status,
            now,
        )
        return {
            "order_reference": order.order_reference,
            "status": order.status,
            "holder_name": order.holder_name,
            "party_size": order.party_size,
            "lines": [self._line_public(line) for line in order.lines],
            "total_cad": order.total_cad,
            "amount_usd": order.amount_usd,
            "amount_paid_usd": order.amount_paid_usd,
            "confirmation_number": order.confirmation_number,
            "refund": None if order.refund is None else order.refund.model_dump(),
            "payment_request": None if request is None else self._request_public(request),
        }

    @tool
    def reissue_admission_order(self, order_reference: str, slot_id: str, reason: str) -> dict:
        """Move a party to a different visit window, retiring the original and issuing a replacement order.

        Args:
            order_reference: Order being replaced, from a read.
            slot_id: Target timed-entry window from list_visit_slots; must differ from the current one.
            reason: Why the party is moving, stored on the new order's revision history.

        Returns:
            dict: the new order with its reference, status, window, totals, carried payment reference,
            confirmation and credential when issued, the retired order's reference and status, and any
            payment_request raised for the difference.
        """
        if not _is_text(order_reference) or not order_reference:
            return _err("invalid_request", "order_reference is required.", "order_reference")
        if not _is_text(slot_id) or not slot_id:
            return _err("invalid_request", "slot_id is required.", "slot_id")
        if not _is_text(reason) or not reason.strip():
            return _err("invalid_request", "reason is required.", "reason")
        original = self.config.orders.get(order_reference)
        if original is None:
            return _err("order_not_found", f"No admission order {order_reference}.", "order_reference")
        if original.status in ("cancelled", "expired", "replaced"):
            return _err(
                "invalid_status",
                f"Order {order_reference} is {original.status} and cannot be reissued.",
                "order_reference",
            )
        if slot_id == original.slot_id:
            return _err(
                "same_slot",
                f"Order {order_reference} is already in window {slot_id}; reissue needs a different window.",
                "slot_id",
            )
        target = self.config.visit_slots.get(slot_id)
        if target is None:
            return _err("slot_not_found", f"No visit slot {slot_id}.", "slot_id")
        if target.status != "open":
            return _err(
                "slot_closed",
                f"Window {slot_id} is closed ({target.closed_reason}); choose an open window.",
                "slot_id",
            )
        now = self._now()
        if datetime.fromisoformat(target.arrival_start_local) <= now:
            return _err(
                "window_passed",
                f"Window {slot_id} starts at {target.arrival_start_local}, which is not in the future.",
                "slot_id",
            )
        available = self._available(target)
        if original.party_size > available:
            return _err(
                "insufficient_capacity",
                f"Window {slot_id} has {available} place(s) available for a party of {original.party_size}.",
                "slot_id",
            )
        for existing in self.config.orders.values():
            if (
                existing.order_reference != original.order_reference
                and existing.trip_case_reference == original.trip_case_reference
                and existing.slot_id == slot_id
                and existing.status in ACTIVE_ORDER_STATUSES
            ):
                return _err(
                    "duplicate_active_order",
                    f"Order {existing.order_reference} is already active for case "
                    f"{original.trip_case_reference} in window {slot_id}.",
                    "slot_id",
                )

        raw_lines = [
            {"price_code": line.price_code, "quantity": line.quantity} for line in original.lines
        ]
        parsed_lines, party_size, total_cad, problem = self._parse_lines(raw_lines, PRICE_VERSION)
        if problem is not None:
            return problem
        new_amount = _as_money(_usd_from_cad(total_cad))
        carried_paid = _as_money(original.amount_paid_usd)
        pending_confirmed = (
            original.pending_change is not None and original.pending_change.status == "confirmed"
        )
        was_confirmed = original.status == "confirmed" or (
            original.status == "change_pending" and pending_confirmed
        )

        old_slot = self.config.visit_slots.get(original.slot_id)
        if old_slot is not None:
            if was_confirmed:
                old_slot.places_confirmed = max(0, old_slot.places_confirmed - original.party_size)
            else:
                old_slot.places_held = max(0, old_slot.places_held - original.party_size)

        new_reference = self._alloc("order")
        previous_status = original.status
        original.status = "replaced"
        original.replacement_order_reference = new_reference
        original.updated_at = self._stamp(now)
        original.pending_change = None
        self._void_outstanding_charges(original, now)

        replacement = AdmissionOrder(
            order_reference=new_reference,
            trip_case_reference=original.trip_case_reference,
            member_reference=original.member_reference,
            holder_name=original.holder_name,
            attraction_id=original.attraction_id,
            slot_id=target.slot_id,
            service_date=target.service_date,
            arrival_start_local=target.arrival_start_local,
            arrival_end_local=target.arrival_end_local,
            lines=parsed_lines,
            party_size=party_size,
            currency="CAD",
            total_cad=total_cad,
            amount_usd=float(new_amount),
            conversion_rate=original.conversion_rate,
            conversion_basis=original.conversion_basis,
            status="held",
            payment_method_reference=original.payment_method_reference,
            payment_reference=original.payment_reference,
            payment_status=original.payment_status,
            amount_paid_usd=original.amount_paid_usd,
            supersedes_order_reference=original.order_reference,
            corrections=[
                Correction(
                    corrected_at=self._stamp(now),
                    reason=reason,
                    changes=[
                        CorrectionChange(
                            field="slot_id", from_value=original.slot_id, to_value=target.slot_id
                        )
                    ],
                )
            ],
            created_at=self._stamp(now),
            updated_at=self._stamp(now),
        )
        self.config.orders[new_reference] = replacement

        request: Optional[PaymentRequest] = None
        difference = new_amount - carried_paid
        if carried_paid == 0:
            replacement.status = "held"
            replacement.hold_expires_at = self._stamp(now + timedelta(minutes=HOLD_TTL_MINUTES))
            target.places_held += party_size
        elif difference > 0:
            replacement.status = "payment_requested"
            replacement.hold_expires_at = self._stamp(now + timedelta(minutes=HOLD_TTL_MINUTES))
            target.places_held += party_size
            request = self._new_request(
                replacement, "additional_charge", difference, total_cad - original.total_cad, now
            )
        elif difference < 0:
            target.places_confirmed += party_size
            replacement.status = "confirmed"
            self._issue_credential(replacement, now)
            request = self._new_request(
                replacement, "refund", -difference, original.total_cad - total_cad, now
            )
            replacement.refund = RefundInfo(
                amount_usd=float(-difference),
                status="requested",
                refund_reference=None,
                reason=f"reissue to a lower-priced window: {reason}",
            )
        else:
            if was_confirmed:
                target.places_confirmed += party_size
                replacement.status = "confirmed"
                self._issue_credential(replacement, now)
            else:
                target.places_held += party_size
                replacement.status = "payment_requested"
                replacement.hold_expires_at = self._stamp(now + timedelta(minutes=HOLD_TTL_MINUTES))

        self._event(
            original.order_reference,
            "replaced",
            f"replaced by {new_reference} for window {target.slot_id}: {reason}",
            previous_status,
            original.status,
            now,
        )
        self._event(
            new_reference,
            "reissued",
            f"reissued from {original.order_reference} into {target.slot_id}: {reason}",
            None,
            replacement.status,
            now,
        )
        if request is not None:
            self._event(
                new_reference,
                "payment_requested" if request.kind == "additional_charge" else "refund_requested",
                f"{request.kind} {request.request_reference} for {request.amount_usd:.2f} USD",
                replacement.status,
                replacement.status,
                now,
            )

        return {
            "order": self._order_public(replacement),
            "replaced_order": {
                "order_reference": original.order_reference,
                "status": original.status,
                "replacement_order_reference": original.replacement_order_reference,
            },
            "payment_request": None if request is None else self._request_public(request),
        }

    @tool
    def correct_admission_order(
        self,
        order_reference: str,
        reason: str,
        trip_case_reference: Optional[str] = None,
        member_reference: Optional[str] = None,
        holder_name: Optional[str] = None,
    ) -> dict:
        """Repair mis-keyed case/member references or a misspelt holder name on an order, append-only.

        Args:
            order_reference: Order to repair, from a read.
            reason: Why the transcription is being repaired, stored on the revision history.
            trip_case_reference: Corrected TripDesk case reference; omit to leave unchanged.
            member_reference: Corrected member reference; omit to leave unchanged.
            holder_name: Corrected holder name; omit to leave unchanged.

        Returns:
            dict: the order's reference, status, corrected references and holder name, the appended
            corrections, and its unchanged total_cad, amount_usd and confirmation_number.
        """
        if not _is_text(order_reference) or not order_reference:
            return _err("invalid_request", "order_reference is required.", "order_reference")
        if not _is_text(reason) or not reason.strip():
            return _err("invalid_request", "reason is required.", "reason")
        order = self.config.orders.get(order_reference)
        if order is None:
            return _err("order_not_found", f"No admission order {order_reference}.", "order_reference")
        if order.status == "replaced":
            return _err(
                "invalid_status",
                f"Order {order_reference} was replaced by {order.replacement_order_reference}; correct "
                "the replacement order instead.",
                "order_reference",
            )
        changes: List[CorrectionChange] = []
        for field, value, stored in (
            ("trip_case_reference", trip_case_reference, order.trip_case_reference),
            ("member_reference", member_reference, order.member_reference),
            ("holder_name", holder_name, order.holder_name),
        ):
            if value is None:
                continue
            if not _is_text(value) or not value.strip():
                return _err("invalid_request", f"{field} must be a non-blank string.", field)
            if value != stored:
                changes.append(CorrectionChange(field=field, from_value=stored, to_value=value))
        if not changes:
            return _err(
                "no_changes",
                "Supply at least one corrected value that differs from the stored order.",
                "trip_case_reference",
            )

        now = self._now()
        for change in changes:
            if change.field == "trip_case_reference":
                order.trip_case_reference = change.to_value or ""
            elif change.field == "member_reference":
                order.member_reference = change.to_value or ""
            else:
                order.holder_name = change.to_value or ""
        order.corrections.append(
            Correction(corrected_at=self._stamp(now), reason=reason, changes=changes)
        )
        order.updated_at = self._stamp(now)
        self._event(
            order_reference,
            "corrected",
            f"{reason}: " + ", ".join(
                f"{change.field} {change.from_value} -> {change.to_value}" for change in changes
            ),
            order.status,
            order.status,
            now,
        )
        return {
            "order_reference": order.order_reference,
            "status": order.status,
            "trip_case_reference": order.trip_case_reference,
            "member_reference": order.member_reference,
            "holder_name": order.holder_name,
            "corrections": [
                {
                    "corrected_at": correction.corrected_at,
                    "reason": correction.reason,
                    "changes": [
                        {"field": change.field, "from": change.from_value, "to": change.to_value}
                        for change in correction.changes
                    ],
                }
                for correction in order.corrections
            ],
            "total_cad": order.total_cad,
            "amount_usd": order.amount_usd,
            "confirmation_number": order.confirmation_number,
            "updated_at": order.updated_at,
        }

    @tool
    def cancel_admission_order(self, order_reference: str, reason: str) -> dict:
        """Cancel an admission order, release its places and raise the refund the 24-hour policy allows.

        Args:
            order_reference: Order to cancel, from a read.
            reason: Why the visit is cancelled, stored on the order and its event.

        Returns:
            dict: the cancelled order with its refund object, party_size, paid and refunded amounts,
            retained confirmation_number, places released and any refund payment_request raised.
        """
        if not _is_text(order_reference) or not order_reference:
            return _err("invalid_request", "order_reference is required.", "order_reference")
        if not _is_text(reason) or not reason.strip():
            return _err("invalid_request", "reason is required.", "reason")
        order = self.config.orders.get(order_reference)
        if order is None:
            return _err("order_not_found", f"No admission order {order_reference}.", "order_reference")
        if order.status in ("cancelled", "expired", "replaced"):
            return _err(
                "invalid_status",
                f"Order {order_reference} is already {order.status}.",
                "order_reference",
            )

        now = self._now()
        previous_status = order.status
        slot = self.config.visit_slots.get(order.slot_id)
        pending_confirmed = order.pending_change is not None and order.pending_change.status == "confirmed"
        if slot is not None:
            if order.status == "confirmed" or (order.status == "change_pending" and pending_confirmed):
                slot.places_confirmed = max(0, slot.places_confirmed - order.party_size)
            else:
                slot.places_held = max(0, slot.places_held - order.party_size)
        released = order.party_size

        self._void_outstanding_charges(order, now)
        order.status = "cancelled"
        order.pending_change = None

        outstanding_paid = _as_money(order.amount_paid_usd) - _as_money(order.amount_refunded_usd)
        arrival = datetime.fromisoformat(order.arrival_start_local)
        request: Optional[PaymentRequest] = None
        if outstanding_paid > 0 and now <= arrival - timedelta(hours=24):
            request = self._new_request(order, "refund", outstanding_paid, order.total_cad, now)
            order.refund = RefundInfo(
                amount_usd=float(outstanding_paid),
                status="requested",
                refund_reference=None,
                reason="cancelled at least 24 hours before arrival",
            )
            self._event(
                order_reference,
                "refund_requested",
                f"refund {request.request_reference} for {outstanding_paid:.2f} USD",
                previous_status,
                order.status,
                now,
            )
        else:
            order.refund = RefundInfo(
                amount_usd=0.0,
                status="not_due",
                refund_reference=None,
                reason=(
                    "cancelled inside 24 hours of arrival"
                    if outstanding_paid > 0
                    else "no payment recorded"
                ),
            )
        order.updated_at = self._stamp(now)
        self._event(
            order_reference,
            "cancelled",
            f"cancelled {released} places in {order.slot_id}: {reason}",
            previous_status,
            order.status,
            now,
        )
        return {
            "order_reference": order.order_reference,
            "status": order.status,
            "party_size": order.party_size,
            "amount_usd": order.amount_usd,
            "amount_paid_usd": order.amount_paid_usd,
            "amount_refunded_usd": order.amount_refunded_usd,
            "confirmation_number": order.confirmation_number,
            "cancelled_reason": reason,
            "refund": order.refund.model_dump(),
            "payment_request": None if request is None else self._request_public(request),
            "slot_id": order.slot_id,
            "places_released": released,
        }

    @tool
    def record_refund_result(
        self,
        request_reference: str,
        status: str,
        refund_reference: Optional[str] = None,
        failure_reason: Optional[str] = None,
    ) -> dict:
        """Record MemberWallet's answer to a refund request raised on an order.

        Args:
            request_reference: Refund request being settled, from cancel_admission_order, change,
                reissue or expiry.
            status: Wallet answer for the refund: 'succeeded', 'pending' or 'failed'.
            refund_reference: MemberWallet refund reference; required when status is succeeded.
            failure_reason: Why the refund failed, shown in the order's refund record.

        Returns:
            dict: request_reference, order_reference, kind 'refund', request_status, refund_reference,
            amount_usd and an order summary with its status, refunded and paid amounts and refund object.
        """
        if not _is_text(request_reference) or not request_reference:
            return _err("invalid_request", "request_reference is required.", "request_reference")
        if not _is_text(status) or status not in ("succeeded", "pending", "failed"):
            return _err(
                "invalid_request",
                "status must be 'succeeded', 'pending' or 'failed'.",
                "status",
            )
        request = self.config.payment_requests.get(request_reference)
        if request is None:
            return _err(
                "request_not_found", f"No payment request {request_reference}.", "request_reference"
            )
        if request.kind != "refund":
            return _err(
                "wrong_request_kind",
                f"Payment request {request_reference} is a {request.kind} request; use "
                "record_payment_result.",
                "request_reference",
            )
        if request.status in ("succeeded", "failed", "voided"):
            return _err(
                "request_already_settled",
                f"Refund request {request_reference} is already {request.status}.",
                "request_reference",
            )
        if status == "succeeded" and (not _is_text(refund_reference) or not refund_reference.strip()):
            return _err(
                "invalid_request",
                "refund_reference is required when status is succeeded.",
                "refund_reference",
            )
        if status == "failed" and (not _is_text(failure_reason) or not failure_reason.strip()):
            return _err(
                "invalid_request",
                "failure_reason is required when status is failed.",
                "failure_reason",
            )
        order = self.config.orders.get(request.order_reference)
        if order is None:
            return _err(
                "order_not_found",
                f"Refund request {request_reference} refers to missing order "
                f"{request.order_reference}.",
                "request_reference",
            )

        now = self._now()
        request.status = status
        if refund_reference is not None:
            request.refund_reference = refund_reference
        if failure_reason is not None:
            request.failure_reason = failure_reason
        reason = order.refund.reason if order.refund is not None else "refund request"
        order.refund = RefundInfo(
            amount_usd=request.amount_usd,
            status=status,
            refund_reference=request.refund_reference,
            reason=reason,
        )
        counted = sum(
            _as_money(other.amount_usd)
            for other in self._order_requests(order.order_reference)
            if other.kind == "refund" and other.status in ("succeeded", "pending")
        )
        order.amount_refunded_usd = float(counted)
        order.updated_at = self._stamp(now)
        self._event(
            order.order_reference,
            "refund_succeeded" if status == "succeeded" else (
                "refund_pending" if status == "pending" else "refund_failed"
            ),
            f"refund {request.request_reference} {status} for {request.amount_usd:.2f} USD",
            order.status,
            order.status,
            now,
            actor="member_wallet",
        )
        return {
            "request_reference": request.request_reference,
            "order_reference": order.order_reference,
            "kind": request.kind,
            "request_status": request.status,
            "refund_reference": request.refund_reference,
            "failure_reason": request.failure_reason,
            "amount_usd": request.amount_usd,
            "order": {
                "order_reference": order.order_reference,
                "status": order.status,
                "amount_paid_usd": order.amount_paid_usd,
                "amount_refunded_usd": order.amount_refunded_usd,
                "refund": None if order.refund is None else order.refund.model_dump(),
            },
        }

    @tool
    def expire_admission_hold(self, order_reference: str) -> dict:
        """Release a lapsed hold so its places become sellable again and the order stops occupying stock.

        Args:
            order_reference: Lapsed order to release, from list_admission_orders filtered on held,
                payment_requested or payment_failed.

        Returns:
            dict: the expired order with its status, party_size, paid amount, places released, the
            slot's counters and a not_due refund record.
        """
        if not _is_text(order_reference) or not order_reference:
            return _err("invalid_request", "order_reference is required.", "order_reference")
        order = self.config.orders.get(order_reference)
        if order is None:
            return _err("order_not_found", f"No admission order {order_reference}.", "order_reference")
        if order.status not in ("held", "payment_requested", "payment_failed"):
            return _err(
                "invalid_status",
                f"Order {order_reference} is {order.status}; only an unpaid hold can expire.",
                "order_reference",
            )
        if order.payment_status in ("authorized", "captured"):
            return _err(
                "payment_recorded",
                f"Order {order_reference} carries a {order.payment_status} payment; confirm it or cancel "
                "it through cancel_admission_order.",
                "order_reference",
            )
        now = self._now()
        if order.hold_expires_at is None or datetime.fromisoformat(order.hold_expires_at) > now:
            return _err(
                "hold_not_lapsed",
                f"Hold on order {order_reference} expires at {order.hold_expires_at}.",
                "order_reference",
            )

        previous_status = order.status
        slot = self.config.visit_slots.get(order.slot_id)
        released = order.party_size
        if slot is not None:
            slot.places_held = max(0, slot.places_held - order.party_size)
        self._void_outstanding_charges(order, now)
        order.status = "expired"
        order.refund = RefundInfo(
            amount_usd=0.0,
            status="not_due",
            refund_reference=None,
            reason="hold expired before payment",
        )
        order.updated_at = self._stamp(now)
        self._event(
            order_reference,
            "expired",
            f"hold expired; released {released} places in {order.slot_id}",
            previous_status,
            order.status,
            now,
        )
        return {
            "order_reference": order.order_reference,
            "status": order.status,
            "slot_id": order.slot_id,
            "party_size": order.party_size,
            "amount_paid_usd": order.amount_paid_usd,
            "places_released": released,
            "slot": None if slot is None else self._slot_public(slot),
            "refund": order.refund.model_dump(),
        }

    @tool
    def get_admission_order(self, order_reference: str) -> dict:
        """Read the complete admission order, including requests, corrections, chain and events.

        Args:
            order_reference: Order to read, e.g. ADO-0001.

        Returns:
            dict: every stored field of the order with its priced lines, CAD and USD totals and
            conversion basis, status, confirmation and credential, computed amount_outstanding_usd,
            payment_requests, corrections, replacement chain and events in occurrence order.
        """
        if not _is_text(order_reference) or not order_reference:
            return _err("invalid_request", "order_reference is required.", "order_reference")
        order = self.config.orders.get(order_reference)
        if order is None:
            return _err("order_not_found", f"No admission order {order_reference}.", "order_reference")
        attraction = self.config.attractions.get(order.attraction_id)
        payload = self._order_public(order)
        payload["venue_name"] = attraction.name if attraction is not None else VENUE_NAME
        payload["timezone"] = attraction.timezone if attraction is not None else VENUE_TZ_NAME
        outstanding = _as_money(order.amount_usd) - _as_money(order.amount_paid_usd)
        payload["amount_outstanding_usd"] = float(outstanding) if outstanding > 0 else 0.0
        payload["payment_requests"] = [
            self._request_public(request) for request in self._order_requests(order_reference)
        ]
        payload["events"] = [self._event_public(event) for event in self._order_events(order_reference)]
        return payload

    @tool
    def list_admission_orders(
        self,
        trip_case_reference: Optional[str] = None,
        status: Optional[str] = None,
        service_date: Optional[str] = None,
        slot_id: Optional[str] = None,
    ) -> dict:
        """List admission orders by trip case, status, visit date or window, oldest first.

        Args:
            trip_case_reference: Optional TripDesk case id to filter on.
            status: Optional order status filter: held, payment_requested, payment_failed,
                change_pending, confirmed, cancelled, expired or replaced.
            service_date: Optional venue-local visit date YYYY-MM-DD.
            slot_id: Optional visit window id such as S-20260919-1100.

        Returns:
            dict: compact order summaries ordered by created_at, each with reference, case, party,
            window, totals, status, hold expiry, confirmation, payment, refund status and replacement
            reference, plus count. No match returns an empty list and count 0.
        """
        if status is not None:
            if not _is_text(status) or status not in ORDER_STATUSES:
                return _err("invalid_request", "status is not a known order status.", "status")
        if service_date is not None and _parse_date_exact(service_date) is None:
            return _err(
                "invalid_request",
                "service_date must be a calendar date formatted YYYY-MM-DD.",
                "service_date",
            )
        rows = list(self.config.orders.values())
        if trip_case_reference is not None:
            rows = [order for order in rows if order.trip_case_reference == trip_case_reference]
        if status is not None:
            rows = [order for order in rows if order.status == status]
        if service_date is not None:
            rows = [order for order in rows if order.service_date == service_date]
        if slot_id is not None:
            rows = [order for order in rows if order.slot_id == slot_id]
        rows.sort(key=lambda order: (order.created_at, order.order_reference))
        return {
            "orders": [
                {
                    "order_reference": order.order_reference,
                    "trip_case_reference": order.trip_case_reference,
                    "member_reference": order.member_reference,
                    "holder_name": order.holder_name,
                    "slot_id": order.slot_id,
                    "service_date": order.service_date,
                    "arrival_start_local": order.arrival_start_local,
                    "party_size": order.party_size,
                    "total_cad": order.total_cad,
                    "amount_usd": order.amount_usd,
                    "status": order.status,
                    "hold_expires_at": order.hold_expires_at,
                    "confirmation_number": order.confirmation_number,
                    "payment_reference": order.payment_reference,
                    "payment_status": order.payment_status,
                    "refund_status": None if order.refund is None else order.refund.status,
                    "replacement_order_reference": order.replacement_order_reference,
                }
                for order in rows
            ],
            "count": len(rows),
        }

    @tool
    def get_admission_status_for_trip_case(self, trip_case_reference: str) -> dict:
        """Read the admission values TripDesk records for a coordinator's trip case.

        Args:
            trip_case_reference: TripDesk case id the coordinator's admission request carried.

        Returns:
            dict: the case's root order_reference, its effective order_status, any
            replacement_order_reference now in force, venue, visit_date, arrival window, party_size,
            amount_usd, payment references and status, refund and confirmation_number, plus every
            order for the case oldest first. With no order it reports order_status 'none'.
        """
        if not _is_text(trip_case_reference) or not trip_case_reference.strip():
            return _err(
                "invalid_request", "trip_case_reference is required.", "trip_case_reference"
            )
        rows = [
            order
            for order in self.config.orders.values()
            if order.trip_case_reference == trip_case_reference
        ]
        rows.sort(key=lambda order: (order.created_at, order.order_reference))
        if not rows:
            return {
                "trip_case_reference": trip_case_reference,
                "order_reference": None,
                "order_status": "none",
                "replacement_order_reference": None,
                "venue": VENUE_NAME,
                "visit_date": None,
                "arrival_start_local": None,
                "party_size": None,
                "amount_usd": None,
                "payment_reference": None,
                "payment_status": None,
                "refund": None,
                "confirmation_number": None,
                "payment_method_reference": None,
                "orders": [],
            }
        root = rows[0]
        current = root
        guard = 0
        while current.replacement_order_reference and guard < 50:
            nxt = self.config.orders.get(current.replacement_order_reference)
            if nxt is None:
                break
            current = nxt
            guard += 1
        replaced = current.order_reference != root.order_reference
        return {
            "trip_case_reference": trip_case_reference,
            "order_reference": root.order_reference,
            "order_status": current.status if replaced else root.status,
            "replacement_order_reference": current.order_reference if replaced else None,
            "venue": VENUE_NAME,
            "visit_date": current.service_date,
            "arrival_start_local": current.arrival_start_local,
            "party_size": current.party_size,
            "amount_usd": current.amount_usd,
            "payment_reference": current.payment_reference,
            "payment_status": current.payment_status,
            "refund": None if current.refund is None else current.refund.model_dump(),
            "confirmation_number": current.confirmation_number,
            "payment_method_reference": current.payment_method_reference,
            "orders": [
                {
                    "order_reference": order.order_reference,
                    "order_status": order.status,
                    "replacement_order_reference": order.replacement_order_reference,
                }
                for order in rows
            ],
        }


DATABASE_SCHEMA = [
    Attraction,
    VisitSlot,
    AdmissionPrice,
    OrderLine,
    Credential,
    CorrectionChange,
    Correction,
    RefundInfo,
    PendingChange,
    AdmissionOrder,
    PaymentRequest,
    OrderEvent,
    MainModel,
]

TOOL_CLASS = AdmissionDesk
