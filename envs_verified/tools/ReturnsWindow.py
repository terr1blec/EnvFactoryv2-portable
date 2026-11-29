"""ReturnsWindow — the Larkspur College Bookshop returns clerk's counter console."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Tuple, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

LOCAL_TZ = ZoneInfo("America/New_York")
SHOP_TZ_NAME = "America/New_York"
RETURN_WINDOW_DAYS = 30

ConditionCode = Literal["NEW", "USED-GOOD", "USED-FAIR", "DAMAGED"]
VariantCode = Literal["NEW", "USED", "RENTAL"]
DispositionCode = Literal["SELLABLE_RESTOCK", "UNSALEABLE"]
DecisionOutcome = Literal["REFUND_APPROVED", "REFUND_DECLINED"]
RelationshipCode = Literal["CUSTOMER", "PARENT_GUARDIAN", "OTHER"]

RETURN_REASONS: List[str] = [
    "COURSE_DROPPED",
    "WRONG_EDITION",
    "DUPLICATE_PURCHASE",
    "CHANGED_MIND",
    "NOT_AS_DESCRIBED",
    "DEFECTIVE_COPY",
    "DAMAGED_IN_TRANSIT",
]
DECLINE_REASON_CODES: List[str] = [
    "OUTSIDE_RETURN_WINDOW",
    "NOT_PURCHASED_HERE",
    "ALREADY_RETURNED",
    "CONDITION_NOT_RETURNABLE",
    "QUANTITY_EXCEEDS_PURCHASED",
]
WITHDRAWAL_REASON_CODES: List[str] = [
    "WRONG_ORDER",
    "WRONG_LINE",
    "WRONG_QUANTITY",
    "WRONG_AMOUNT",
    "WRONG_CONDITION",
    "DUPLICATE_DECISION",
]
CASE_VOID_REASON_CODES: List[str] = ["OPENED_IN_ERROR", "WRONG_ORDER", "DUPLICATE_CASE"]
LINE_VOID_REASON_CODES: List[str] = ["MIS_KEYED", "DUPLICATE_LINE", "NOT_RECEIVED"]
ORDER_VOID_REASON_CODES: List[str] = ["MIS_KEYED", "DUPLICATE_ORDER"]
WINDOW_EXEMPT_REASONS: List[str] = ["DEFECTIVE_COPY", "DAMAGED_IN_TRANSIT"]
CONDITION_RESTOCKABLE: Dict[str, bool] = {
    "NEW": True,
    "USED-GOOD": True,
    "USED-FAIR": True,
    "DAMAGED": False,
}
PERMITTED_DISPOSITIONS: Dict[str, List[str]] = {
    "NEW": ["SELLABLE_RESTOCK", "UNSALEABLE"],
    "USED-GOOD": ["SELLABLE_RESTOCK", "UNSALEABLE"],
    "USED-FAIR": ["SELLABLE_RESTOCK", "UNSALEABLE"],
    "DAMAGED": ["UNSALEABLE"],
}

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


class Refusal(Exception):
    """Raised for a controlled refusal; the state is never mutated."""

    def __init__(self, code: str, message: str, field: Optional[str] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        err: Dict[str, object] = {"code": self.code, "message": self.message}
        if self.field is not None:
            err["field"] = self.field
        return {"error": err}


def _cents(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _num(value: Decimal) -> float:
    return float(_cents(value))


def _instant(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (ValueError, AttributeError, TypeError):
        raise Refusal("INVALID_ARGUMENT", f"{value!r} is not an ISO-8601 instant.", field)
    if parsed.tzinfo is None:
        raise Refusal("INVALID_ARGUMENT", f"{value!r} must carry a UTC offset.", field)
    return parsed.astimezone(timezone.utc)


def _parse_local_date(value: str, field: str) -> date:
    try:
        parsed = date.fromisoformat(value)
    except (ValueError, TypeError):
        raise Refusal("INVALID_ARGUMENT", f"{value!r} is not a YYYY-MM-DD date.", field)
    if parsed.isoformat() != value:
        raise Refusal("INVALID_ARGUMENT", f"{value!r} must be written as YYYY-MM-DD.", field)
    return parsed


def _parse_local_time(value: str, field: str) -> Tuple[int, int]:
    parts = value.split(":")
    if len(parts) != 2 or len(parts[0]) != 2 or len(parts[1]) != 2:
        raise Refusal("INVALID_ARGUMENT", f"{value!r} is not a 24-hour HH:MM time.", field)
    try:
        hour, minute = int(parts[0]), int(parts[1])
    except ValueError:
        raise Refusal("INVALID_ARGUMENT", f"{value!r} is not a 24-hour HH:MM time.", field)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise Refusal("INVALID_ARGUMENT", f"{value!r} is not a 24-hour HH:MM time.", field)
    return hour, minute


def _local_now(current_time: str) -> datetime:
    return _instant(current_time, "current_time").astimezone(LOCAL_TZ)


def _isbn_ok(value: str) -> bool:
    return len(value) == 13 and value.isdigit()


# ---------------------------------------------------------------------------
# state models
# ---------------------------------------------------------------------------


class OrderLine(BaseModel):
    line_number: int = Field(description="Line number on the mirrored order.")
    isbn13: str = Field(description="Printed ISBN-13 of the edition bought.")
    edition_number: int = Field(description="Edition number of the work bought.")
    work_title: str = Field(description="Work title as captured by the storefront.")
    variant_code: VariantCode = Field(description="Sellable variant bought.")
    quantity: int = Field(description="Copies bought on this line.")
    unit_price_usd: float = Field(description="List unit price captured by the storefront.")
    line_captured_usd: float = Field(description="USD captured for the whole line after coupon.")
    refunded_quantity: int = Field(default=0, description="Copies already refunded on live decisions.")
    refunded_usd: float = Field(default=0.0, description="USD already refunded on live decisions.")
    remaining_refundable_quantity: int = Field(default=0, description="Copies still refundable.")
    remaining_refundable_usd: float = Field(default=0.0, description="USD still refundable.")
    unit_refund_usd: float = Field(default=0.0, description="Per-copy refundable value in USD.")


class OrderReference(BaseModel):
    order_reference: str = Field(description="Storefront order reference.")
    placed_at_utc: str = Field(description="UTC instant payment was captured.")
    captured_local_date: str = Field(description="America/New_York capture date.")
    customer_name: str = Field(description="Shopper name.")
    customer_email: str = Field(description="Shopper email.")
    currency: str = Field(default="USD", description="Always USD.")
    coupon_code: Optional[str] = Field(default=None, description="Coupon already applied by the storefront.")
    captured_total_usd: float = Field(description="USD captured for the order.")
    refunded_to_date_usd: float = Field(default=0.0, description="USD refunded on live decisions.")
    standing: Literal["LIVE", "VOID"] = Field(default="LIVE", description="LIVE or VOID.")
    void_reason_code: Optional[str] = Field(default=None, description="Why the mirror was voided.")
    revision: int = Field(default=1, description="Mirror revision.")
    updated_at_utc: Optional[str] = Field(default=None, description="Last write instant.")
    lines: List[OrderLine] = Field(default_factory=list, description="Purchased lines.")


class ReturnLine(BaseModel):
    return_line_reference: str = Field(description="Received-copy line reference.")
    return_case_reference: str = Field(description="Owning case reference.")
    order_line_number: int = Field(description="Claimed order line number.")
    isbn13: str = Field(description="ISBN-13 of the claimed order line.")
    variant_code: VariantCode = Field(description="Variant of the claimed order line.")
    received_isbn13: str = Field(description="ISBN-13 printed on the physical copy.")
    quantity_received: int = Field(description="Whole copies received on this line.")
    condition_code: ConditionCode = Field(description="Condition of the received copies.")
    condition_note: Optional[str] = Field(default=None, description="Short condition note.")
    matches_ordered_line: bool = Field(description="Whether the printed ISBN matches the claimed line.")
    void: bool = Field(default=False, description="Whether the line is retired.")
    void_reason_code: Optional[str] = Field(default=None, description="Why the line was retired.")
    revision: int = Field(default=1, description="Line revision.")


class ReturnDisposition(BaseModel):
    disposition_reference: str = Field(description="Stable reference StockRoom cites as evidence.")
    decision_reference: str = Field(description="Owning decision reference.")
    return_line_reference: str = Field(description="Received line this disposition covers.")
    order_reference: str = Field(description="Order the copy came from.")
    order_line_number: int = Field(description="Order line number.")
    isbn13: str = Field(description="ISBN-13 of the copy.")
    variant_code: VariantCode = Field(description="Variant of the copy.")
    quantity: int = Field(description="Copies covered.")
    disposition_code: DispositionCode = Field(description="SELLABLE_RESTOCK or UNSALEABLE.")
    status: Literal["LIVE", "WITHDRAWN"] = Field(default="LIVE", description="Standing.")
    withdrawn_at_utc: Optional[str] = Field(default=None, description="When the disposition was withdrawn.")


class ReturnDecision(BaseModel):
    decision_reference: str = Field(description="Numbered decision reference.")
    decision_version: int = Field(description="Version number within the case.")
    return_case_reference: str = Field(description="Owning case.")
    order_reference: str = Field(description="Order the case is against.")
    outcome: DecisionOutcome = Field(description="REFUND_APPROVED or REFUND_DECLINED.")
    refund_amount_usd: float = Field(default=0.0, description="USD refunded by this version.")
    refund_method: Literal["ORIGINAL_PAYMENT_METHOD"] = Field(
        default="ORIGINAL_PAYMENT_METHOD", description="Always the original payment method."
    )
    reason_code: Optional[str] = Field(default=None, description="Return or decline reason.")
    decided_local_date: str = Field(description="America/New_York decision date.")
    decided_at_utc: str = Field(description="UTC decision instant.")
    note: Optional[str] = Field(default=None, description="Clerk note.")
    cited_return_line_refs: List[str] = Field(default_factory=list, description="Received lines cited.")
    status: Literal["LIVE", "SUPERSEDED", "WITHDRAWN"] = Field(default="LIVE", description="Standing.")
    supersedes_decision_reference: Optional[str] = Field(default=None, description="Version replaced.")
    superseded_by_decision_reference: Optional[str] = Field(default=None, description="Version that replaced it.")
    withdrawal_reason_code: Optional[str] = Field(default=None, description="Why withdrawn.")
    withdrawn_at_utc: Optional[str] = Field(default=None, description="When withdrawn.")
    dispositions: List[ReturnDisposition] = Field(default_factory=list, description="Per-line dispositions.")
    line_refund_allocations: Dict[str, float] = Field(
        default_factory=dict, description="USD applied to each order line number by this version."
    )


class ReturnCase(BaseModel):
    return_case_reference: str = Field(description="Case reference.")
    order_reference: str = Field(description="Order the case is against.")
    returned_by_name: str = Field(description="Person who handed the copy over.")
    returned_by_relationship: RelationshipCode = Field(description="Relationship of that person.")
    received_local_date: str = Field(description="America/New_York receipt date.")
    received_local_time: str = Field(description="America/New_York receipt time HH:MM.")
    package_condition_code: ConditionCode = Field(description="Condition of the package as a whole.")
    intake_note: Optional[str] = Field(default=None, description="Counter intake note.")
    status: Literal["OPEN", "DECIDED", "VOID"] = Field(default="OPEN", description="Case status.")
    void_reason_code: Optional[str] = Field(default=None, description="Why the case was voided.")
    revision: int = Field(default=1, description="Case revision.")
    created_at_utc: str = Field(description="When the case was opened.")
    updated_at_utc: str = Field(description="Last write instant.")


class ReturnEvent(BaseModel):
    event_id: str = Field(description="Audit event id.")
    event_type: str = Field(description="Event type.")
    subject_type: str = Field(description="ORDER, CASE, LINE or DECISION.")
    subject_reference: str = Field(description="Reference of the subject.")
    order_reference: str = Field(description="Order the event belongs to.")
    return_case_reference: Optional[str] = Field(default=None, description="Case the event belongs to.")
    occurred_at_utc: str = Field(description="UTC instant of the event.")
    detail: str = Field(description="Human readable detail.")


# ---------------------------------------------------------------------------
# opening fixtures (shared facts, aligned to 2026-07-20T14:00:00+00:00)
# ---------------------------------------------------------------------------

CELL_BIOLOGY_ISBN = "9781260021349"


def _opening_orders() -> Dict[str, OrderReference]:
    return {
        "WEB-10311": OrderReference(
            order_reference="WEB-10311",
            placed_at_utc="2026-06-25T16:05:00+00:00",
            captured_local_date="2026-06-25",
            customer_name="Marisol Quintero",
            customer_email="mquintero@larkspur.edu",
            currency="USD",
            coupon_code=None,
            captured_total_usd=52.00,
            refunded_to_date_usd=52.00,
            standing="LIVE",
            revision=1,
            lines=[
                OrderLine(
                    line_number=1,
                    isbn13="9780134894997",
                    edition_number=2,
                    work_title="Introduction to Statistics: A Campus Guide",
                    variant_code="USED",
                    quantity=1,
                    unit_price_usd=52.00,
                    line_captured_usd=52.00,
                    refunded_quantity=1,
                    refunded_usd=52.00,
                    remaining_refundable_quantity=0,
                    remaining_refundable_usd=0.00,
                    unit_refund_usd=52.00,
                )
            ],
        ),
        "WEB-10233": OrderReference(
            order_reference="WEB-10233",
            placed_at_utc="2026-05-28T19:30:00+00:00",
            captured_local_date="2026-05-28",
            customer_name="Daniel Okafor",
            customer_email="dokafor@larkspur.edu",
            currency="USD",
            coupon_code=None,
            captured_total_usd=40.00,
            refunded_to_date_usd=0.00,
            standing="LIVE",
            revision=1,
            lines=[
                OrderLine(
                    line_number=1,
                    isbn13=CELL_BIOLOGY_ISBN,
                    edition_number=4,
                    work_title="Cell Biology: Form and Function",
                    variant_code="USED",
                    quantity=1,
                    unit_price_usd=40.00,
                    line_captured_usd=40.00,
                    remaining_refundable_quantity=1,
                    remaining_refundable_usd=40.00,
                    unit_refund_usd=40.00,
                )
            ],
        ),
        "WEB-10390": OrderReference(
            order_reference="WEB-10390",
            placed_at_utc="2026-07-06T15:10:00+00:00",
            captured_local_date="2026-07-06",
            customer_name="Priya Raman",
            customer_email="praman@larkspur.edu",
            currency="USD",
            coupon_code=None,
            captured_total_usd=67.50,
            refunded_to_date_usd=0.00,
            standing="LIVE",
            revision=1,
            lines=[
                OrderLine(
                    line_number=1,
                    isbn13=CELL_BIOLOGY_ISBN,
                    edition_number=4,
                    work_title="Cell Biology: Form and Function",
                    variant_code="NEW",
                    quantity=1,
                    unit_price_usd=67.50,
                    line_captured_usd=67.50,
                    remaining_refundable_quantity=1,
                    remaining_refundable_usd=67.50,
                    unit_refund_usd=67.50,
                )
            ],
        ),
        "WEB-10482": OrderReference(
            order_reference="WEB-10482",
            placed_at_utc="2026-07-17T18:42:00+00:00",
            captured_local_date="2026-07-17",
            customer_name="Marisol Quintero",
            customer_email="mquintero@larkspur.edu",
            currency="USD",
            coupon_code="SAVE5",
            captured_total_usd=84.95,
            refunded_to_date_usd=0.00,
            standing="LIVE",
            revision=1,
            lines=[
                OrderLine(
                    line_number=1,
                    isbn13=CELL_BIOLOGY_ISBN,
                    edition_number=4,
                    work_title="Cell Biology: Form and Function",
                    variant_code="NEW",
                    quantity=1,
                    unit_price_usd=89.95,
                    line_captured_usd=84.95,
                    remaining_refundable_quantity=1,
                    remaining_refundable_usd=84.95,
                    unit_refund_usd=84.95,
                )
            ],
        ),
    }


def _opening_cases() -> Dict[str, ReturnCase]:
    return {
        "RC-1001": ReturnCase(
            return_case_reference="RC-1001",
            order_reference="WEB-10311",
            returned_by_name="Marisol Quintero",
            returned_by_relationship="CUSTOMER",
            received_local_date="2026-07-14",
            received_local_time="13:20",
            package_condition_code="USED-GOOD",
            intake_note="statistics text no longer needed",
            status="DECIDED",
            revision=2,
            created_at_utc="2026-07-14T17:20:00+00:00",
            updated_at_utc="2026-07-14T17:26:00+00:00",
        )
    }


def _opening_lines() -> Dict[str, ReturnLine]:
    return {
        "RL-1001-01": ReturnLine(
            return_line_reference="RL-1001-01",
            return_case_reference="RC-1001",
            order_line_number=1,
            isbn13="9780134894997",
            variant_code="USED",
            received_isbn13="9780134894997",
            quantity_received=1,
            condition_code="USED-GOOD",
            condition_note="no markings",
            matches_ordered_line=True,
            void=False,
            revision=1,
        )
    }


def _opening_decisions() -> Dict[str, ReturnDecision]:
    return {
        "RD-1001-1": ReturnDecision(
            decision_reference="RD-1001-1",
            decision_version=1,
            return_case_reference="RC-1001",
            order_reference="WEB-10311",
            outcome="REFUND_APPROVED",
            refund_amount_usd=52.00,
            refund_method="ORIGINAL_PAYMENT_METHOD",
            reason_code="CHANGED_MIND",
            decided_local_date="2026-07-14",
            decided_at_utc="2026-07-14T17:26:00+00:00",
            note=None,
            cited_return_line_refs=["RL-1001-01"],
            status="LIVE",
            dispositions=[
                ReturnDisposition(
                    disposition_reference="DP-1001-1-01",
                    decision_reference="RD-1001-1",
                    return_line_reference="RL-1001-01",
                    order_reference="WEB-10311",
                    order_line_number=1,
                    isbn13="9780134894997",
                    variant_code="USED",
                    quantity=1,
                    disposition_code="SELLABLE_RESTOCK",
                    status="LIVE",
                )
            ],
            line_refund_allocations={"1": 52.00},
        )
    }


def _opening_events() -> Dict[str, ReturnEvent]:
    return {
        "EV-000001": ReturnEvent(
            event_id="EV-000001",
            event_type="ORDER_RECORDED",
            subject_type="ORDER",
            subject_reference="WEB-10311",
            order_reference="WEB-10311",
            return_case_reference=None,
            occurred_at_utc="2026-06-25T16:05:00+00:00",
            detail="mirrored WEB-10311 for Marisol Quintero, 52.00 USD captured",
        ),
        "EV-000002": ReturnEvent(
            event_id="EV-000002",
            event_type="CASE_OPENED",
            subject_type="CASE",
            subject_reference="RC-1001",
            order_reference="WEB-10311",
            return_case_reference="RC-1001",
            occurred_at_utc="2026-07-14T17:20:00+00:00",
            detail="opened against WEB-10311 by Marisol Quintero",
        ),
        "EV-000003": ReturnEvent(
            event_id="EV-000003",
            event_type="DECISION_RECORDED",
            subject_type="DECISION",
            subject_reference="RD-1001-1",
            order_reference="WEB-10311",
            return_case_reference="RC-1001",
            occurred_at_utc="2026-07-14T17:26:00+00:00",
            detail="approved 52.00 USD; reason CHANGED_MIND",
        ),
    }


AUTHORING_POLICY = {
    "seed": [
        "/order_references",
        "/return_cases",
        "/return_lines",
        "/return_decisions",
    ],
    "advance": ["/return_events"],
    "protected": ["/current_time", "/case_seq", "/event_seq", "/return_window_days"],
    "collections": {
        "/order_references": {"key": "order_reference"},
        "/return_cases": {
            "key": "return_case_reference",
            "counter": "/case_seq",
            "counter_prefix": "RC-",
            "counter_base": 10,
            "counter_offset": 0,
        },
        "/return_lines": {"key": "return_line_reference"},
        "/return_decisions": {"key": "decision_reference"},
        "/return_events": {"key": "event_id"},
    },
}


class MainModel(BaseModel):
    current_time: str = Field(default="2026-07-20T14:00:00+00:00", description="Shop clock, UTC ISO-8601.")
    return_window_days: int = Field(default=RETURN_WINDOW_DAYS, description="Return window in local calendar days.")
    case_seq: int = Field(default=1001, description="Last issued case number.")
    event_seq: int = Field(default=3, description="Last issued audit event number.")
    order_references: Dict[str, OrderReference] = Field(
        default_factory=_opening_orders, description="Mirrored storefront orders."
    )
    return_cases: Dict[str, ReturnCase] = Field(default_factory=_opening_cases, description="Return cases.")
    return_lines: Dict[str, ReturnLine] = Field(default_factory=_opening_lines, description="Received lines.")
    return_decisions: Dict[str, ReturnDecision] = Field(
        default_factory=_opening_decisions, description="Numbered decision versions."
    )
    return_events: Dict[str, ReturnEvent] = Field(default_factory=_opening_events, description="Append-only audit.")


DATABASE_SCHEMA = [
    OrderLine,
    OrderReference,
    ReturnLine,
    ReturnDisposition,
    ReturnDecision,
    ReturnCase,
    ReturnEvent,
    MainModel,
]


# ---------------------------------------------------------------------------
# argument validation helpers
# ---------------------------------------------------------------------------


def _req_str(value: object, field: str, allow_blank: bool = False) -> str:
    if not isinstance(value, str):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not allow_blank and not value.strip():
        raise Refusal("INVALID_ARGUMENT", f"{field} must not be blank.", field)
    return value


def _opt_str(value: object, field: str) -> Optional[str]:
    if value is None:
        return None
    return _req_str(value, field, allow_blank=True)


def _req_int(value: object, field: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if minimum is not None and value < minimum:
        raise Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return value


def _opt_int(value: object, field: str, minimum: Optional[int] = None) -> Optional[int]:
    if value is None:
        return None
    return _req_int(value, field, minimum)


def _req_num(value: object, field: str, minimum: Optional[Decimal] = None) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a number.", field)
    amount = Decimal(str(value))
    if not amount.is_finite():
        raise Refusal("INVALID_ARGUMENT", f"{field} must be a finite number.", field)
    if minimum is not None and amount < minimum:
        raise Refusal("INVALID_ARGUMENT", f"{field} must be at least {minimum}.", field)
    return amount


def _opt_num(value: object, field: str, minimum: Optional[Decimal] = None) -> Optional[Decimal]:
    if value is None:
        return None
    return _req_num(value, field, minimum)


def _req_dict(value: object, field: str) -> dict:
    if not isinstance(value, dict):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be an object.", field)
    return value


def _req_list(value: object, field: str) -> list:
    if not isinstance(value, list):
        raise Refusal("INVALID_ARGUMENT", f"{field} must be an array.", field)
    return value


# ---------------------------------------------------------------------------
# environment
# ---------------------------------------------------------------------------


class ReturnsWindow:
    """The Larkspur College Bookshop returns clerk's counter console."""

    def __init__(self, config: dict) -> None:
        self.config = MainModel(**config)

    # -- clock -------------------------------------------------------------
    def _now_utc(self) -> str:
        return _instant(self.config.current_time, "current_time").isoformat()

    def _now_local(self) -> datetime:
        return _local_now(self.config.current_time)

    # -- ids ---------------------------------------------------------------
    def _next_case_ref(self) -> str:
        number = self.config.case_seq
        while True:
            number += 1
            reference = f"RC-{number}"
            if reference not in self.config.return_cases:
                self.config.case_seq = number
                return reference

    def _next_event_id(self) -> str:
        number = self.config.event_seq
        while True:
            number += 1
            event_id = f"EV-{number:06d}"
            if event_id not in self.config.return_events:
                self.config.event_seq = number
                return event_id

    def _next_line_ref(self, case_reference: str) -> str:
        number = case_reference.split("-")[1]
        index = 0
        while True:
            index += 1
            reference = f"RL-{number}-{index:02d}"
            if reference not in self.config.return_lines:
                return reference

    def _record_event(
        self,
        event_type: str,
        subject_type: str,
        subject_reference: str,
        order_reference: str,
        case_reference: Optional[str],
        detail: str,
        occurred_at_utc: Optional[str] = None,
    ) -> None:
        event_id = self._next_event_id()
        self.config.return_events[event_id] = ReturnEvent(
            event_id=event_id,
            event_type=event_type,
            subject_type=subject_type,
            subject_reference=subject_reference,
            order_reference=order_reference,
            return_case_reference=case_reference,
            occurred_at_utc=occurred_at_utc or self._now_utc(),
            detail=detail,
        )

    # -- lookups -----------------------------------------------------------
    def _order(self, reference: object) -> OrderReference:
        key = _req_str(reference, "order_reference")
        order = self.config.order_references.get(key)
        if order is None:
            raise Refusal("NOT_FOUND", f"No mirrored order with reference {key}.", "order_reference")
        return order

    def _case(self, reference: object) -> ReturnCase:
        key = _req_str(reference, "return_case_reference")
        case = self.config.return_cases.get(key)
        if case is None:
            raise Refusal("NOT_FOUND", f"No return case with reference {key}.", "return_case_reference")
        return case

    def _line(self, reference: object) -> ReturnLine:
        key = _req_str(reference, "return_line_reference")
        line = self.config.return_lines.get(key)
        if line is None:
            raise Refusal("NOT_FOUND", f"No return line with reference {key}.", "return_line_reference")
        return line

    def _decision(self, reference: object) -> ReturnDecision:
        key = _req_str(reference, "decision_reference")
        decision = self.config.return_decisions.get(key)
        if decision is None:
            raise Refusal("NOT_FOUND", f"No return decision with reference {key}.", "decision_reference")
        return decision

    @staticmethod
    def _order_line(order: OrderReference, line_number: int) -> OrderLine:
        for line in order.lines:
            if line.line_number == line_number:
                return line
        raise Refusal(
            "NOT_FOUND",
            f"Order {order.order_reference} has no line {line_number}.",
            "order_line_number",
        )

    def _case_lines(self, case_reference: str) -> List[ReturnLine]:
        rows = [l for l in self.config.return_lines.values() if l.return_case_reference == case_reference]
        return sorted(rows, key=lambda l: l.return_line_reference)

    def _case_decisions(self, case_reference: str) -> List[ReturnDecision]:
        rows = [d for d in self.config.return_decisions.values() if d.return_case_reference == case_reference]
        return sorted(rows, key=lambda d: d.decision_version)

    def _live_decision(self, case_reference: str) -> Optional[ReturnDecision]:
        for decision in self._case_decisions(case_reference):
            if decision.status == "LIVE":
                return decision
        return None

    def _case_status(self, case_reference: str) -> str:
        case = self.config.return_cases[case_reference]
        if case.status == "VOID":
            return "VOID"
        return "DECIDED" if self._live_decision(case_reference) is not None else "OPEN"

    # -- policy ------------------------------------------------------------
    def _window_end(self, captured_local_date: str) -> date:
        start = _parse_local_date(captured_local_date, "captured_local_date")
        return start + timedelta(days=self.config.return_window_days)

    # -- pending copies on other undecided cases ---------------------------
    def _pending_on_other_cases(
        self, order_reference: str, line_number: int, exclude_case_reference: Optional[str]
    ) -> int:
        total = 0
        for line in self.config.return_lines.values():
            if line.void or line.order_line_number != line_number:
                continue
            case = self.config.return_cases.get(line.return_case_reference)
            if case is None or case.order_reference != order_reference:
                continue
            if exclude_case_reference is not None and case.return_case_reference == exclude_case_reference:
                continue
            if case.status != "OPEN" or self._live_decision(case.return_case_reference) is not None:
                continue
            total += line.quantity_received
        return total

    # -- serializers -------------------------------------------------------
    @staticmethod
    def _ser_order_line(line: OrderLine) -> dict:
        return {
            "line_number": line.line_number,
            "isbn13": line.isbn13,
            "edition_number": line.edition_number,
            "work_title": line.work_title,
            "variant_code": line.variant_code,
            "quantity": line.quantity,
            "unit_price_usd": _num(_dec(line.unit_price_usd)),
            "line_captured_usd": _num(_dec(line.line_captured_usd)),
            "refunded_quantity": line.refunded_quantity,
            "refunded_usd": _num(_dec(line.refunded_usd)),
            "remaining_refundable_quantity": line.remaining_refundable_quantity,
            "remaining_refundable_usd": _num(_dec(line.remaining_refundable_usd)),
            "unit_refund_usd": _num(_dec(line.unit_refund_usd)),
        }

    def _ser_order(self, order: OrderReference) -> dict:
        return {
            "order_reference": order.order_reference,
            "placed_at_utc": order.placed_at_utc,
            "captured_local_date": order.captured_local_date,
            "customer_name": order.customer_name,
            "customer_email": order.customer_email,
            "currency": order.currency,
            "coupon_code": order.coupon_code,
            "captured_total_usd": _num(_dec(order.captured_total_usd)),
            "refunded_to_date_usd": _num(_dec(order.refunded_to_date_usd)),
            "standing": order.standing,
            "void_reason_code": order.void_reason_code,
            "revision": order.revision,
            "lines": [self._ser_order_line(l) for l in sorted(order.lines, key=lambda l: l.line_number)],
        }

    @staticmethod
    def _ser_return_line(line: ReturnLine) -> dict:
        return {
            "return_line_reference": line.return_line_reference,
            "return_case_reference": line.return_case_reference,
            "order_line_number": line.order_line_number,
            "isbn13": line.isbn13,
            "variant_code": line.variant_code,
            "received_isbn13": line.received_isbn13,
            "quantity_received": line.quantity_received,
            "condition_code": line.condition_code,
            "condition_note": line.condition_note,
            "matches_ordered_line": line.matches_ordered_line,
            "void": line.void,
            "void_reason_code": line.void_reason_code,
            "revision": line.revision,
        }

    @staticmethod
    def _ser_case(case: ReturnCase) -> dict:
        return {
            "return_case_reference": case.return_case_reference,
            "order_reference": case.order_reference,
            "returned_by_name": case.returned_by_name,
            "returned_by_relationship": case.returned_by_relationship,
            "received_local_date": case.received_local_date,
            "received_local_time": case.received_local_time,
            "package_condition_code": case.package_condition_code,
            "intake_note": case.intake_note,
            "status": case.status,
            "void_reason_code": case.void_reason_code,
            "revision": case.revision,
            "created_at_utc": case.created_at_utc,
            "updated_at_utc": case.updated_at_utc,
        }

    @staticmethod
    def _ser_disposition(disposition: ReturnDisposition) -> dict:
        return {
            "disposition_reference": disposition.disposition_reference,
            "decision_reference": disposition.decision_reference,
            "return_line_reference": disposition.return_line_reference,
            "order_reference": disposition.order_reference,
            "order_line_number": disposition.order_line_number,
            "isbn13": disposition.isbn13,
            "variant_code": disposition.variant_code,
            "quantity": disposition.quantity,
            "disposition_code": disposition.disposition_code,
            "status": disposition.status,
            "withdrawn_at_utc": disposition.withdrawn_at_utc,
        }

    def _ser_decision(self, decision: ReturnDecision, full: bool = True) -> dict:
        payload = {
            "decision_reference": decision.decision_reference,
            "decision_version": decision.decision_version,
            "return_case_reference": decision.return_case_reference,
            "order_reference": decision.order_reference,
            "outcome": decision.outcome,
            "refund_amount_usd": _num(_dec(decision.refund_amount_usd)),
            "refund_method": decision.refund_method,
            "reason_code": decision.reason_code,
            "decided_local_date": decision.decided_local_date,
            "decided_at_utc": decision.decided_at_utc,
            "note": decision.note,
            "cited_return_line_refs": list(decision.cited_return_line_refs),
            "status": decision.status,
            "supersedes_decision_reference": decision.supersedes_decision_reference,
            "superseded_by_decision_reference": decision.superseded_by_decision_reference,
            "withdrawal_reason_code": decision.withdrawal_reason_code,
            "dispositions": [self._ser_disposition(d) for d in decision.dispositions],
        }
        if full:
            payload["withdrawn_at_utc"] = decision.withdrawn_at_utc
        return payload

    # -- money on order lines ---------------------------------------------

    # ------------------------------------------------------------------
    # tool: record_order_reference
    # ------------------------------------------------------------------
    @tool
    def record_order_reference(
        self,
        order_reference: str,
        placed_at_utc: str,
        customer_name: str,
        customer_email: str,
        currency: str,
        captured_total_usd: float,
        lines: List[Dict[str, Union[str, int, float]]],
        coupon_code: Optional[str] = None,
    ) -> dict:
        """Mirror a paid WebStore order so a return case can be opened against it.

        Args:
            order_reference: The storefront's own order reference, e.g. WEB-10501. May be
                re-recorded only while an existing mirror stands VOID (revision increases).
            placed_at_utc: UTC instant payment was captured, ISO-8601 with offset; may not be
                later than the shop clock.
            customer_name: Shopper name as captured by the storefront.
            customer_email: Shopper email as captured by the storefront.
            currency: Must be USD.
            captured_total_usd: USD total captured for the order, e.g. 89.95.
            lines: Purchased lines. Each object needs line_number (integer), isbn13 (13 digits),
                edition_number (integer), work_title (string), variant_code (NEW, USED or RENTAL),
                quantity (integer), unit_price_usd (number) and line_captured_usd (number, the
                amount captured for the whole line after any coupon).
            coupon_code: Coupon the storefront already applied, or omit for none; stored as given.

        Returns:
            The mirrored order with every line, its captured USD amounts and live
            remaining-refundable counters, plus the revision and standing. Refuses a duplicate
            LIVE reference, a non-USD currency, a future placed_at_utc or a malformed line.
        """
        try:
            reference = _req_str(order_reference, "order_reference")
            placed = _instant(placed_at_utc, "placed_at_utc")
            if placed > _instant(self.config.current_time, "current_time"):
                raise Refusal(
                    "PLACED_IN_FUTURE",
                    f"placed_at_utc {placed_at_utc} is later than the shop clock "
                    f"{self._now_utc()}.",
                    "placed_at_utc",
                )
            name = _req_str(customer_name, "customer_name")
            email = _req_str(customer_email, "customer_email")
            code = _req_str(currency, "currency")
            if code != "USD":
                raise Refusal("UNSUPPORTED_CURRENCY", f"Currency must be USD; got {code}.", "currency")
            coupon = _opt_str(coupon_code, "coupon_code")
            total = _req_num(captured_total_usd, "captured_total_usd", Decimal("0"))
            rows = _req_list(lines, "lines")
            if not rows:
                raise Refusal("INVALID_ARGUMENT", "lines must contain at least one line.", "lines")
            existing = self.config.order_references.get(reference)
            if existing is not None and existing.standing == "LIVE":
                raise Refusal(
                    "ORDER_ALREADY_RECORDED",
                    f"Order reference {reference} is already recorded with standing LIVE.",
                    "order_reference",
                )
            parsed: List[OrderLine] = []
            seen: List[int] = []
            for index, row in enumerate(rows):
                entry = _req_dict(row, f"lines[{index}]")
                number = _req_int(entry.get("line_number"), f"lines[{index}].line_number", 1)
                if number in seen:
                    raise Refusal(
                        "DUPLICATE_LINE_NUMBER",
                        f"lines[{index}].line_number {number} is repeated; line numbers must be unique.",
                        "lines",
                    )
                seen.append(number)
                isbn = _req_str(entry.get("isbn13"), f"lines[{index}].isbn13")
                if not _isbn_ok(isbn):
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        f"lines[{index}].isbn13 must be 13 digits with hyphens stripped.",
                        "lines",
                    )
                edition = _req_int(entry.get("edition_number"), f"lines[{index}].edition_number", 1)
                title = _req_str(entry.get("work_title"), f"lines[{index}].work_title")
                variant = _req_str(entry.get("variant_code"), f"lines[{index}].variant_code")
                if variant not in ("NEW", "USED", "RENTAL"):
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        f"lines[{index}].variant_code must be NEW, USED or RENTAL.",
                        "lines",
                    )
                quantity = _req_int(entry.get("quantity"), f"lines[{index}].quantity", 1)
                unit_price = _req_num(entry.get("unit_price_usd"), f"lines[{index}].unit_price_usd", Decimal("0"))
                captured = _req_num(entry.get("line_captured_usd"), f"lines[{index}].line_captured_usd", Decimal("0"))
                unit_refund = _num(_cents(captured / Decimal(quantity)))
                parsed.append(
                    OrderLine(
                        line_number=number,
                        isbn13=isbn,
                        edition_number=edition,
                        work_title=title,
                        variant_code=variant,
                        quantity=quantity,
                        unit_price_usd=_num(unit_price),
                        line_captured_usd=_num(captured),
                        refunded_quantity=0,
                        refunded_usd=0.0,
                        remaining_refundable_quantity=quantity,
                        remaining_refundable_usd=_num(captured),
                        unit_refund_usd=unit_refund,
                    )
                )
            revision = 1 if existing is None else existing.revision + 1
            order = OrderReference(
                order_reference=reference,
                placed_at_utc=placed.isoformat(),
                captured_local_date=placed.astimezone(LOCAL_TZ).date().isoformat(),
                customer_name=name,
                customer_email=email,
                currency="USD",
                coupon_code=coupon,
                captured_total_usd=_num(total),
                refunded_to_date_usd=0.0,
                standing="LIVE",
                void_reason_code=None,
                revision=revision,
                updated_at_utc=self._now_utc(),
                lines=sorted(parsed, key=lambda l: l.line_number),
            )
            self.config.order_references[reference] = order
            self._record_event(
                "ORDER_RECORDED",
                "ORDER",
                reference,
                reference,
                None,
                f"mirrored {reference} for {name}, {_num(total):.2f} USD captured, revision {revision}",
            )
            return self._ser_order(order)
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: get_order_reference
    # ------------------------------------------------------------------
    @tool
    def get_order_reference(self, order_reference: str) -> dict:
        """Read one mirrored order with its lines and live remaining-refundable counters.

        Args:
            order_reference: Mirrored order reference, e.g. WEB-10482, from
                list_order_references or the reader's receipt.

        Returns:
            The full order record with every line's purchased quantity, captured USD, refunded
            counters and unit_refund_usd. A VOID order is returned with standing VOID and cannot
            be used to open a case.
        """
        try:
            return self._ser_order(self._order(order_reference))
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: list_order_references
    # ------------------------------------------------------------------
    @tool
    def list_order_references(
        self,
        customer_name: Optional[str] = None,
        isbn13: Optional[str] = None,
        captured_from: Optional[str] = None,
        captured_to: Optional[str] = None,
        min_remaining_refundable_quantity: Optional[int] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Find the mirrored order a reader presents, by name, ISBN-13, capture window or refundable copies.

        Args:
            customer_name: Case-insensitive substring of the captured customer name, e.g. Quintero.
            isbn13: 13-digit ISBN with hyphens stripped, matched against any order line.
            captured_from: Earliest captured_local_date to include, YYYY-MM-DD, inclusive.
            captured_to: Latest captured_local_date to include, YYYY-MM-DD, inclusive.
            min_remaining_refundable_quantity: Keep only orders with a line still refundable for
                at least this many copies.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, 1-100; defaults to 20.

        Returns:
            A page of order summaries ordered by capture date then reference, with page, per_page
            and total_count. Pass an order_reference to get_order_reference or open_return_case.
        """
        try:
            name_filter = _opt_str(customer_name, "customer_name")
            isbn_filter = _opt_str(isbn13, "isbn13")
            from_date = _parse_local_date(captured_from, "captured_from") if captured_from is not None else None
            to_date = _parse_local_date(captured_to, "captured_to") if captured_to is not None else None
            minimum = _opt_int(min_remaining_refundable_quantity, "min_remaining_refundable_quantity", 0)
            page_no = _req_int(page, "page", 1)
            size = _req_int(per_page, "per_page", 1)
            if size > 100:
                raise Refusal("INVALID_ARGUMENT", "per_page must be between 1 and 100.", "per_page")
            if from_date is not None and to_date is not None and from_date > to_date:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"captured_from {captured_from} is later than captured_to {captured_to}.",
                    "captured_from",
                )
            rows: List[OrderReference] = []
            for order in self.config.order_references.values():
                if name_filter is not None and name_filter.lower() not in order.customer_name.lower():
                    continue
                if isbn_filter is not None and not any(l.isbn13 == isbn_filter for l in order.lines):
                    continue
                if from_date is not None and order.captured_local_date < from_date.isoformat():
                    continue
                if to_date is not None and order.captured_local_date > to_date.isoformat():
                    continue
                if minimum is not None and not any(
                    l.remaining_refundable_quantity >= minimum for l in order.lines
                ):
                    continue
                rows.append(order)
            rows.sort(key=lambda o: (o.captured_local_date, o.order_reference))
            total = len(rows)
            start = (page_no - 1) * size
            window = rows[start : start + size]
            return {
                "page": page_no,
                "per_page": size,
                "total_count": total,
                "items": [
                    {
                        "order_reference": o.order_reference,
                        "placed_at_utc": o.placed_at_utc,
                        "captured_local_date": o.captured_local_date,
                        "customer_name": o.customer_name,
                        "captured_total_usd": _num(_dec(o.captured_total_usd)),
                        "refunded_to_date_usd": _num(_dec(o.refunded_to_date_usd)),
                        "standing": o.standing,
                        "line_count": len(o.lines),
                    }
                    for o in window
                ],
            }
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: void_order_reference
    # ------------------------------------------------------------------
    @tool
    def void_order_reference(self, order_reference: str, void_reason_code: str) -> dict:
        """Retire a mirrored order recorded against the wrong reference or recorded twice.

        Args:
            order_reference: The mirrored order to retire, e.g. WEB-10501.
            void_reason_code: MIS_KEYED (wrong reference or amounts) or DUPLICATE_ORDER (the same
                order mirrored twice).

        Returns:
            The order reference with standing VOID, the void reason, the raised revision and the
            stamp instant; the reference may then be recorded again through
            record_order_reference.
        """
        try:
            order = self._order(order_reference)
            reason = _req_str(void_reason_code, "void_reason_code")
            if reason not in ORDER_VOID_REASON_CODES:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"void_reason_code must be one of {', '.join(ORDER_VOID_REASON_CODES)}.",
                    "void_reason_code",
                )
            if order.standing == "VOID":
                raise Refusal(
                    "ORDER_ALREADY_VOID",
                    f"Order {order.order_reference} is already VOID.",
                    "order_reference",
                )
            active = [
                c.return_case_reference
                for c in self.config.return_cases.values()
                if c.order_reference == order.order_reference and c.status != "VOID"
            ]
            if active:
                raise Refusal(
                    "ORDER_HAS_ACTIVE_CASES",
                    f"Order {order.order_reference} has non-VOID return cases "
                    f"({', '.join(sorted(active))}); void those cases first.",
                    "order_reference",
                )
            order.standing = "VOID"
            order.void_reason_code = reason
            order.revision += 1
            order.updated_at_utc = self._now_utc()
            self._record_event(
                "ORDER_VOIDED",
                "ORDER",
                order.order_reference,
                order.order_reference,
                None,
                f"voided with reason {reason}",
            )
            return {
                "order_reference": order.order_reference,
                "standing": order.standing,
                "void_reason_code": order.void_reason_code,
                "revision": order.revision,
                "updated_at_utc": order.updated_at_utc,
            }
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # shared case-intake validation
    # ------------------------------------------------------------------
    def _validate_receipt(self, order: OrderReference, received_date: str, received_time: str) -> None:
        parsed_date = _parse_local_date(received_date, "received_local_date")
        hour, minute = _parse_local_time(received_time, "received_local_time")
        captured = _parse_local_date(order.captured_local_date, "captured_local_date")
        if parsed_date < captured:
            raise Refusal(
                "RECEIPT_BEFORE_CAPTURE",
                f"received_local_date {received_date} is before the order was captured on "
                f"{order.captured_local_date}.",
                "received_local_date",
            )
        now_local = self._now_local()
        today = now_local.date()
        if parsed_date > today:
            raise Refusal(
                "RECEIPT_IN_FUTURE",
                f"received_local_date {received_date} is after the shop's local date {today.isoformat()}.",
                "received_local_date",
            )
        if parsed_date == today:
            if (hour, minute) > (now_local.hour, now_local.minute):
                raise Refusal(
                    "RECEIPT_AFTER_CLOCK",
                    f"received_local_time {received_time} is later than the shop clock "
                    f"{now_local.strftime('%H:%M')} on {today.isoformat()}.",
                    "received_local_time",
                )

    @staticmethod
    def _require_condition(value: object, field: str) -> str:
        code = _req_str(value, field)
        if code not in CONDITION_RESTOCKABLE:
            raise Refusal(
                "INVALID_ARGUMENT",
                f"{field} must be one of {', '.join(CONDITION_RESTOCKABLE)}.",
                field,
            )
        return code

    @staticmethod
    def _require_relationship(value: object) -> str:
        code = _req_str(value, "returned_by_relationship")
        if code not in ("CUSTOMER", "PARENT_GUARDIAN", "OTHER"):
            raise Refusal(
                "INVALID_ARGUMENT",
                "returned_by_relationship must be CUSTOMER, PARENT_GUARDIAN or OTHER.",
                "returned_by_relationship",
            )
        return code

    def _assert_case_open(self, case: ReturnCase, field: str) -> None:
        live = self._live_decision(case.return_case_reference)
        if case.status == "VOID":
            raise Refusal(
                "CASE_VOID",
                f"Case {case.return_case_reference} is VOID and cannot be changed.",
                field,
            )
        if live is not None:
            raise Refusal(
                "CASE_HAS_LIVE_DECISION",
                f"Case {case.return_case_reference} holds live decision "
                f"{live.decision_reference}; withdraw or supersede it first.",
                field,
            )
        if case.status != "OPEN":
            raise Refusal(
                "CASE_NOT_OPEN",
                f"Case {case.return_case_reference} is {case.status}; supersede or withdraw "
                f"its decision first.",
                field,
            )

    # ------------------------------------------------------------------
    # tool: open_return_case
    # ------------------------------------------------------------------
    @tool
    def open_return_case(
        self,
        order_reference: str,
        returned_by_name: str,
        returned_by_relationship: str,
        received_local_date: str,
        received_local_time: str,
        package_condition_code: str,
        intake_note: Optional[str] = None,
    ) -> dict:
        """Open the counter's case for goods physically handed back, against a mirrored order.

        Args:
            order_reference: Mirrored order the reader presents, e.g. WEB-10390, from
                list_order_references or get_order_reference. It must stand LIVE.
            returned_by_name: Name of the person handing the copy over; recorded, never used to
                select a line.
            returned_by_relationship: CUSTOMER, PARENT_GUARDIAN or OTHER.
            received_local_date: America/New_York date the copy was received, YYYY-MM-DD; today is
                2026-07-20. Not before the order's capture date and not in the future.
            received_local_time: America/New_York 24-hour time HH:MM the copy was received, e.g.
                10:35; on today's date it may not be later than the shop clock.
            package_condition_code: Condition of the returned package as a whole: NEW, USED-GOOD,
                USED-FAIR or DAMAGED.
            intake_note: Optional free-text counter note from intake.

        Returns:
            The case record with its return_case_reference, status OPEN and revision; pass that
            reference to add_return_line and record_return_decision.
        """
        try:
            order = self._order(order_reference)
            if order.standing != "LIVE":
                raise Refusal(
                    "ORDER_VOID",
                    f"Order {order.order_reference} is VOID; no case can be opened against it.",
                    "order_reference",
                )
            name = _req_str(returned_by_name, "returned_by_name")
            relationship = self._require_relationship(returned_by_relationship)
            received_date = _req_str(received_local_date, "received_local_date")
            received_time = _req_str(received_local_time, "received_local_time")
            condition = self._require_condition(package_condition_code, "package_condition_code")
            note = _opt_str(intake_note, "intake_note")
            self._validate_receipt(order, received_date, received_time)
            reference = self._next_case_ref()
            stamp = self._now_utc()
            case = ReturnCase(
                return_case_reference=reference,
                order_reference=order.order_reference,
                returned_by_name=name,
                returned_by_relationship=relationship,
                received_local_date=received_date,
                received_local_time=received_time,
                package_condition_code=condition,
                intake_note=note,
                status="OPEN",
                void_reason_code=None,
                revision=1,
                created_at_utc=stamp,
                updated_at_utc=stamp,
            )
            self.config.return_cases[reference] = case
            self._record_event(
                "CASE_OPENED",
                "CASE",
                reference,
                order.order_reference,
                reference,
                f"opened against {order.order_reference} by {name}",
            )
            return self._ser_case(case)
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: correct_return_case
    # ------------------------------------------------------------------
    @tool
    def correct_return_case(
        self,
        return_case_reference: str,
        returned_by_name: Optional[str] = None,
        returned_by_relationship: Optional[str] = None,
        received_local_date: Optional[str] = None,
        received_local_time: Optional[str] = None,
        package_condition_code: Optional[str] = None,
        intake_note: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed case header before any live decision exists.

        Args:
            return_case_reference: Case to amend, e.g. RC-1002. It must stand OPEN.
            returned_by_name: Corrected name of the person who handed the copy over.
            returned_by_relationship: Corrected relationship: CUSTOMER, PARENT_GUARDIAN or OTHER.
            received_local_date: Corrected America/New_York receipt date, YYYY-MM-DD.
            received_local_time: Corrected America/New_York receipt time HH:MM.
            package_condition_code: Corrected package condition: NEW, USED-GOOD, USED-FAIR or
                DAMAGED.
            intake_note: Replacement intake note.

        Returns:
            The corrected case record with its raised revision and stamp instant. Only supplied
            fields change; a case in DECIDED or VOID status is refused.
        """
        try:
            case = self._case(return_case_reference)
            self._assert_case_open(case, "return_case_reference")
            order = self._order(case.order_reference)
            changed: List[str] = []
            new_name = case.returned_by_name
            new_relationship = case.returned_by_relationship
            new_date = case.received_local_date
            new_time = case.received_local_time
            new_condition = case.package_condition_code
            new_note = case.intake_note
            if returned_by_name is not None:
                new_name = _req_str(returned_by_name, "returned_by_name")
                changed.append("returned_by_name")
            if returned_by_relationship is not None:
                new_relationship = self._require_relationship(returned_by_relationship)
                changed.append("returned_by_relationship")
            if received_local_date is not None:
                new_date = _req_str(received_local_date, "received_local_date")
                changed.append("received_local_date")
            if received_local_time is not None:
                new_time = _req_str(received_local_time, "received_local_time")
                changed.append("received_local_time")
            if package_condition_code is not None:
                new_condition = self._require_condition(package_condition_code, "package_condition_code")
                changed.append("package_condition_code")
            if intake_note is not None:
                new_note = _opt_str(intake_note, "intake_note")
                changed.append("intake_note")
            if not changed:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "Supply at least one field to correct.",
                    "return_case_reference",
                )
            self._validate_receipt(order, new_date, new_time)
            case.returned_by_name = new_name
            case.returned_by_relationship = new_relationship  # type: ignore[assignment]
            case.received_local_date = new_date
            case.received_local_time = new_time
            case.package_condition_code = new_condition  # type: ignore[assignment]
            case.intake_note = new_note
            case.revision += 1
            case.updated_at_utc = self._now_utc()
            self._record_event(
                "CASE_CORRECTED",
                "CASE",
                case.return_case_reference,
                case.order_reference,
                case.return_case_reference,
                f"corrected fields: {', '.join(changed)}",
            )
            return self._ser_case(case)
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: void_return_case
    # ------------------------------------------------------------------
    @tool
    def void_return_case(self, return_case_reference: str, void_reason_code: str) -> dict:
        """Retire a case opened against the wrong order or opened twice.

        Args:
            return_case_reference: Case to retire, e.g. RC-1002. It must hold no live decision.
            void_reason_code: OPENED_IN_ERROR, WRONG_ORDER or DUPLICATE_CASE.

        Returns:
            The case reference with status VOID, the void reason, the raised revision and the
            references of every line retired with it. The case and its lines stay readable.
        """
        try:
            case = self._case(return_case_reference)
            reason = _req_str(void_reason_code, "void_reason_code")
            if reason not in CASE_VOID_REASON_CODES:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"void_reason_code must be one of {', '.join(CASE_VOID_REASON_CODES)}.",
                    "void_reason_code",
                )
            self._assert_case_open(case, "return_case_reference")
            stamp = self._now_utc()
            voided: List[str] = []
            for line in self._case_lines(case.return_case_reference):
                if line.void:
                    continue
                line.void = True
                line.void_reason_code = "CASE_VOIDED"
                line.revision += 1
                voided.append(line.return_line_reference)
            case.status = "VOID"
            case.void_reason_code = reason
            case.revision += 1
            case.updated_at_utc = stamp
            self._record_event(
                "CASE_VOIDED",
                "CASE",
                case.return_case_reference,
                case.order_reference,
                case.return_case_reference,
                f"voided with reason {reason}; lines voided: {', '.join(voided) or 'none'}",
            )
            payload = self._ser_case(case)
            payload["voided_lines"] = voided
            return payload
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: add_return_line
    # ------------------------------------------------------------------
    @tool
    def add_return_line(
        self,
        return_case_reference: str,
        order_line_number: int,
        received_isbn13: str,
        quantity_received: int,
        condition_code: str,
        condition_note: Optional[str] = None,
    ) -> dict:
        """Record one copy actually handed over, against a specific order line of the case's order.

        Args:
            return_case_reference: Open case to add the copy to, e.g. RC-1002, from
                open_return_case.
            order_line_number: Line number on the case's mirrored order that the reader claims.
            received_isbn13: ISBN-13 printed on the physical copy, 13 digits with hyphens
                stripped; drives matches_ordered_line against the claimed line.
            quantity_received: Whole copies received on this line, at least 1 and not above the
                claimed line's purchased quantity.
            condition_code: Condition of the received copies: NEW, USED-GOOD, USED-FAIR or DAMAGED.
            condition_note: Optional short condition note, e.g. "spine creased".

        Returns:
            The received line with its return_line_reference, copied isbn13 and variant_code,
            matches_ordered_line and revision; cite that reference in record_return_decision.
        """
        try:
            case = self._case(return_case_reference)
            self._assert_case_open(case, "return_case_reference")
            order = self._order(case.order_reference)
            if order.standing != "LIVE":
                raise Refusal(
                    "ORDER_VOID",
                    f"Order {order.order_reference} is VOID; no line can be added.",
                    "return_case_reference",
                )
            number = _req_int(order_line_number, "order_line_number", 1)
            order_line = self._order_line(order, number)
            isbn = _req_str(received_isbn13, "received_isbn13")
            if not _isbn_ok(isbn):
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "received_isbn13 must be 13 digits with hyphens stripped.",
                    "received_isbn13",
                )
            quantity = _req_int(quantity_received, "quantity_received", 1)
            if quantity > order_line.quantity:
                raise Refusal(
                    "QUANTITY_EXCEEDS_PURCHASED",
                    f"Order line {number} was purchased with quantity {order_line.quantity}; "
                    f"cannot receive {quantity} copies.",
                    "quantity_received",
                )
            condition = self._require_condition(condition_code, "condition_code")
            note = _opt_str(condition_note, "condition_note")
            reference = self._next_line_ref(case.return_case_reference)
            line = ReturnLine(
                return_line_reference=reference,
                return_case_reference=case.return_case_reference,
                order_line_number=number,
                isbn13=order_line.isbn13,
                variant_code=order_line.variant_code,
                received_isbn13=isbn,
                quantity_received=quantity,
                condition_code=condition,
                condition_note=note,
                matches_ordered_line=isbn == order_line.isbn13,
                void=False,
                void_reason_code=None,
                revision=1,
            )
            self.config.return_lines[reference] = line
            case.updated_at_utc = self._now_utc()
            self._record_event(
                "LINE_ADDED",
                "LINE",
                reference,
                case.order_reference,
                case.return_case_reference,
                f"line {number}, {quantity} copies, condition {condition}, "
                f"matches_ordered_line {line.matches_ordered_line}",
            )
            return self._ser_return_line(line)
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: correct_return_line
    # ------------------------------------------------------------------
    @tool
    def correct_return_line(
        self,
        return_line_reference: str,
        order_line_number: Optional[int] = None,
        received_isbn13: Optional[str] = None,
        quantity_received: Optional[int] = None,
        condition_code: Optional[str] = None,
        condition_note: Optional[str] = None,
    ) -> dict:
        """Repair a mis-keyed received line before any decision exists.

        Args:
            return_line_reference: Line to amend, e.g. RL-1002-01. It must not be void and its
                case must stand OPEN.
            order_line_number: Corrected order line number on the case's order.
            received_isbn13: Corrected printed ISBN-13 of the physical copy, 13 digits.
            quantity_received: Corrected whole-copy count, at least 1 and not above the claimed
                line's purchased quantity.
            condition_code: Corrected condition: NEW, USED-GOOD, USED-FAIR or DAMAGED.
            condition_note: Replacement condition note.

        Returns:
            The corrected line with its raised revision and re-derived isbn13, variant_code and
            matches_ordered_line. A void line or a non-OPEN case is refused.
        """
        try:
            line = self._line(return_line_reference)
            if line.void:
                raise Refusal(
                    "LINE_VOID",
                    f"Return line {line.return_line_reference} is void and cannot be corrected.",
                    "return_line_reference",
                )
            case = self._case(line.return_case_reference)
            self._assert_case_open(case, "return_line_reference")
            order = self._order(case.order_reference)
            changed: List[str] = []
            number = line.order_line_number
            isbn = line.received_isbn13
            quantity = line.quantity_received
            condition = line.condition_code
            note = line.condition_note
            if order_line_number is not None:
                number = _req_int(order_line_number, "order_line_number", 1)
                changed.append("order_line_number")
            if received_isbn13 is not None:
                isbn = _req_str(received_isbn13, "received_isbn13")
                if not _isbn_ok(isbn):
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        "received_isbn13 must be 13 digits with hyphens stripped.",
                        "received_isbn13",
                    )
                changed.append("received_isbn13")
            if quantity_received is not None:
                quantity = _req_int(quantity_received, "quantity_received", 1)
                changed.append("quantity_received")
            if condition_code is not None:
                condition = self._require_condition(condition_code, "condition_code")
                changed.append("condition_code")
            if condition_note is not None:
                note = _opt_str(condition_note, "condition_note")
                changed.append("condition_note")
            if not changed:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "Supply at least one field to correct.",
                    "return_line_reference",
                )
            order_line = self._order_line(order, number)
            if quantity > order_line.quantity:
                raise Refusal(
                    "QUANTITY_EXCEEDS_PURCHASED",
                    f"Order line {number} was purchased with quantity {order_line.quantity}; "
                    f"cannot receive {quantity} copies.",
                    "quantity_received",
                )
            line.order_line_number = number
            line.isbn13 = order_line.isbn13
            line.variant_code = order_line.variant_code
            line.received_isbn13 = isbn
            line.quantity_received = quantity
            line.condition_code = condition  # type: ignore[assignment]
            line.condition_note = note
            line.matches_ordered_line = isbn == order_line.isbn13
            line.revision += 1
            case.updated_at_utc = self._now_utc()
            self._record_event(
                "LINE_CORRECTED",
                "LINE",
                line.return_line_reference,
                case.order_reference,
                case.return_case_reference,
                f"corrected fields: {', '.join(changed)}",
            )
            return self._ser_return_line(line)
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: void_return_line
    # ------------------------------------------------------------------
    @tool
    def void_return_line(self, return_line_reference: str, void_reason_code: str) -> dict:
        """Retire a received line recorded in error so it stops feeding the decision.

        Args:
            return_line_reference: Line to retire, e.g. RL-1002-01. It must not already be void.
            void_reason_code: MIS_KEYED (recorded against the wrong order line), DUPLICATE_LINE
                (copy already recorded) or NOT_RECEIVED (copy was never handed over).

        Returns:
            The line reference with void true, the void reason and the raised revision; the line
            stays readable through get_return_case but no longer needs a disposition.
        """
        try:
            line = self._line(return_line_reference)
            reason = _req_str(void_reason_code, "void_reason_code")
            if reason not in LINE_VOID_REASON_CODES:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"void_reason_code must be one of {', '.join(LINE_VOID_REASON_CODES)}.",
                    "void_reason_code",
                )
            if line.void:
                raise Refusal(
                    "LINE_ALREADY_VOID",
                    f"Return line {line.return_line_reference} is already void.",
                    "return_line_reference",
                )
            case = self._case(line.return_case_reference)
            self._assert_case_open(case, "return_line_reference")
            line.void = True
            line.void_reason_code = reason
            line.revision += 1
            case.updated_at_utc = self._now_utc()
            self._record_event(
                "LINE_VOIDED",
                "LINE",
                line.return_line_reference,
                case.order_reference,
                case.return_case_reference,
                f"voided with reason {reason}",
            )
            return {
                "return_line_reference": line.return_line_reference,
                "return_case_reference": line.return_case_reference,
                "void": line.void,
                "void_reason_code": line.void_reason_code,
                "revision": line.revision,
            }
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # candidate-state helpers (atomic writes)
    # ------------------------------------------------------------------
    def _clone(self) -> MainModel:
        return MainModel(**self.config.model_dump())

    @staticmethod
    def _s_order(state: MainModel, reference: str) -> OrderReference:
        order = state.order_references.get(reference)
        if order is None:
            raise Refusal("NOT_FOUND", f"No mirrored order with reference {reference}.", "order_reference")
        return order

    @staticmethod
    def _s_case(state: MainModel, reference: str) -> ReturnCase:
        case = state.return_cases.get(reference)
        if case is None:
            raise Refusal(
                "NOT_FOUND", f"No return case with reference {reference}.", "return_case_reference"
            )
        return case

    @staticmethod
    def _s_case_lines(state: MainModel, case_reference: str) -> List[ReturnLine]:
        rows = [l for l in state.return_lines.values() if l.return_case_reference == case_reference]
        return sorted(rows, key=lambda l: l.return_line_reference)

    @staticmethod
    def _s_case_decisions(state: MainModel, case_reference: str) -> List[ReturnDecision]:
        rows = [d for d in state.return_decisions.values() if d.return_case_reference == case_reference]
        return sorted(rows, key=lambda d: d.decision_version)

    def _s_live(self, state: MainModel, case_reference: str) -> Optional[ReturnDecision]:
        for decision in self._s_case_decisions(state, case_reference):
            if decision.status == "LIVE":
                return decision
        return None

    def _s_case_status(self, state: MainModel, case_reference: str) -> str:
        if state.return_cases[case_reference].status == "VOID":
            return "VOID"
        return "DECIDED" if self._s_live(state, case_reference) is not None else "OPEN"

    @staticmethod
    def _s_pending(
        state: MainModel, order_reference: str, line_number: int, exclude_case: Optional[str]
    ) -> int:
        total = 0
        for line in state.return_lines.values():
            if line.void or line.order_line_number != line_number:
                continue
            case = state.return_cases.get(line.return_case_reference)
            if case is None or case.order_reference != order_reference:
                continue
            if exclude_case is not None and case.return_case_reference == exclude_case:
                continue
            if case.status != "OPEN":
                continue
            if any(
                d.status == "LIVE" and d.return_case_reference == case.return_case_reference
                for d in state.return_decisions.values()
            ):
                continue
            total += line.quantity_received
        return total

    def _window_end_for(self, state: MainModel, captured_local_date: str) -> date:
        start = _parse_local_date(captured_local_date, "captured_local_date")
        return start + timedelta(days=state.return_window_days)

    # ------------------------------------------------------------------
    # tool: check_return_eligibility
    # ------------------------------------------------------------------
    @tool
    def check_return_eligibility(
        self,
        order_reference: str,
        order_line_number: int,
        proposed_condition_code: Optional[str] = None,
        proposed_quantity: Optional[int] = None,
        received_or_today_local_date: Optional[str] = None,
        exclude_case_reference: Optional[str] = None,
    ) -> dict:
        """Report, without writing, whether a copy can be refunded and restocked on an order line.

        Args:
            order_reference: Mirrored order the reader presents, e.g. WEB-10390.
            order_line_number: Order line the copy is claimed against, e.g. 1.
            proposed_condition_code: Condition the clerk assessed: NEW, USED-GOOD, USED-FAIR or
                DAMAGED; omit to skip the condition test.
            proposed_quantity: Copies the clerk intends to return, at least 1; omit to test a
                single copy.
            received_or_today_local_date: America/New_York date to test the return window against,
                YYYY-MM-DD; omit for the current local date.
            exclude_case_reference: A case whose own received copies should not be counted as
                pending on other cases, e.g. RC-1002.

        Returns:
            The window end, remaining refundable copies and USD, copies pending on other undecided
            cases, the permitted disposition codes, the blocker codes and the eligible flag. No
            state is written.
        """
        try:
            order = self._order(order_reference)
            if order.standing != "LIVE":
                raise Refusal(
                    "ORDER_VOID",
                    f"Order {order.order_reference} is VOID and cannot be returned against.",
                    "order_reference",
                )
            number = _req_int(order_line_number, "order_line_number", 1)
            order_line = self._order_line(order, number)
            condition = (
                self._require_condition(proposed_condition_code, "proposed_condition_code")
                if proposed_condition_code is not None
                else None
            )
            quantity = _opt_int(proposed_quantity, "proposed_quantity", 1) or 1
            tested = (
                _parse_local_date(received_or_today_local_date, "received_or_today_local_date")
                if received_or_today_local_date is not None
                else self._now_local().date()
            )
            exclude = _opt_str(exclude_case_reference, "exclude_case_reference")
            if exclude is not None and exclude not in self.config.return_cases:
                raise Refusal(
                    "NOT_FOUND", f"No return case with reference {exclude}.", "exclude_case_reference"
                )
            window_end = self._window_end(order.captured_local_date)
            within = tested <= window_end
            pending = self._pending_on_other_cases(order.order_reference, number, exclude)
            available = max(0, order_line.remaining_refundable_quantity - pending)
            blockers: List[str] = []
            if not within:
                blockers.append("OUTSIDE_RETURN_WINDOW")
            if order_line.remaining_refundable_quantity == 0:
                blockers.append("ALREADY_RETURNED")
            if quantity > available:
                blockers.append("QUANTITY_EXCEEDS_PURCHASED")
            if condition is not None and not CONDITION_RESTOCKABLE[condition] and not within:
                blockers.append("CONDITION_NOT_RETURNABLE")
            return {
                "order_reference": order.order_reference,
                "order_line_number": number,
                "isbn13": order_line.isbn13,
                "variant_code": order_line.variant_code,
                "captured_local_date": order.captured_local_date,
                "window_ends_local_date": window_end.isoformat(),
                "tested_local_date": tested.isoformat(),
                "within_window": within,
                "remaining_refundable_quantity": order_line.remaining_refundable_quantity,
                "remaining_refundable_usd": _num(_dec(order_line.remaining_refundable_usd)),
                "unit_refund_usd": _num(_dec(order_line.unit_refund_usd)),
                "pending_on_other_cases": pending,
                "proposed_condition_code": condition,
                "permitted_disposition_codes": list(PERMITTED_DISPOSITIONS[condition])
                if condition is not None
                else [],
                "blockers": blockers,
                "eligible": not blockers,
            }
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # decision engine (operates on a candidate state)
    # ------------------------------------------------------------------
    def _issue_decision(
        self,
        state: MainModel,
        case: ReturnCase,
        outcome: str,
        amount: Optional[Decimal],
        reason_code: Optional[str],
        note: Optional[str],
        dispositions: Optional[list],
        supersedes: Optional[ReturnDecision] = None,
    ) -> dict:
        reference = case.return_case_reference
        order = self._s_order(state, case.order_reference)
        if order.standing != "LIVE":
            raise Refusal(
                "ORDER_VOID",
                f"Order {order.order_reference} is VOID; no decision can be recorded.",
                "return_case_reference",
            )
        if self._s_case_status(state, reference) != "OPEN":
            raise Refusal(
                "CASE_NOT_OPEN",
                f"Case {reference} is {self._s_case_status(state, reference)}; "
                f"only an OPEN case can be decided.",
                "return_case_reference",
            )
        versions = self._s_case_decisions(state, reference)
        version = (versions[-1].decision_version + 1) if versions else 1
        number = reference.split("-")[1]
        decision_reference = f"RD-{number}-{version}"
        if decision_reference in state.return_decisions:
            raise Refusal(
                "DUPLICATE_DECISION_REFERENCE",
                f"Decision reference {decision_reference} already exists.",
                "return_case_reference",
            )
        stamp = self._now_utc()
        decided_local = self._now_local().date()
        receipt_date = _parse_local_date(case.received_local_date, "received_local_date")
        if decided_local < receipt_date:
            raise Refusal(
                "DECISION_BEFORE_RECEIPT",
                f"The shop clock {decided_local.isoformat()} precedes the receipt date "
                f"{case.received_local_date}.",
                "decided_at_utc",
            )
        if supersedes is not None and stamp < supersedes.decided_at_utc:
            raise Refusal(
                "DECISION_BEFORE_PREDECESSOR",
                f"The shop clock {stamp} precedes decision {supersedes.decision_reference} "
                f"decided at {supersedes.decided_at_utc}.",
                "decided_at_utc",
            )
        reason = _opt_str(reason_code, "reason_code")
        note_value = _opt_str(note, "note")
        amount_value = _cents(amount) if amount is not None else Decimal("0.00")
        new_dispositions: List[ReturnDisposition] = []
        allocations: Dict[str, float] = {}
        cited: List[str] = []
        if outcome == "REFUND_APPROVED":
            if reason is not None and reason not in RETURN_REASONS:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"reason_code must be one of {', '.join(RETURN_REASONS)} for an approval.",
                    "reason_code",
                )
            window_end = self._window_end_for(state, order.captured_local_date)
            if receipt_date > window_end and reason not in WINDOW_EXEMPT_REASONS:
                raise Refusal(
                    "OUTSIDE_RETURN_WINDOW",
                    f"Case {reference} was received on {case.received_local_date}, after the "
                    f"return window ended on {window_end.isoformat()}; approve only with reason "
                    f"DEFECTIVE_COPY or DAMAGED_IN_TRANSIT, otherwise decline with "
                    f"OUTSIDE_RETURN_WINDOW.",
                    "reason_code",
                )
            live_lines = [l for l in self._s_case_lines(state, reference) if not l.void]
            if not live_lines:
                raise Refusal(
                    "NO_RECEIVED_LINES",
                    f"Case {reference} has no live received line to decide.",
                    "return_case_reference",
                )
            for line in live_lines:
                if not line.matches_ordered_line:
                    raise Refusal(
                        "NOT_PURCHASED_HERE",
                        f"Line {line.return_line_reference} carries ISBN {line.received_isbn13}, "
                        f"not the ordered {line.isbn13}; correct or void the line before deciding.",
                        "dispositions",
                    )
            rows = dispositions if dispositions is not None else []
            if not isinstance(rows, list):
                raise Refusal("INVALID_ARGUMENT", "dispositions must be an array.", "dispositions")
            seen_refs: List[str] = []
            cap_total = Decimal("0.00")
            planned: List[Tuple[ReturnLine, OrderLine, int, str, Decimal]] = []
            for index, row in enumerate(rows):
                entry = _req_dict(row, f"dispositions[{index}]")
                line_ref = _req_str(entry.get("return_line_reference"), f"dispositions[{index}].return_line_reference")
                if line_ref in seen_refs:
                    raise Refusal(
                        "DUPLICATE_DISPOSITION",
                        f"dispositions[{index}] cites {line_ref} more than once.",
                        "dispositions",
                    )
                seen_refs.append(line_ref)
                line = state.return_lines.get(line_ref)
                if line is None or line.return_case_reference != reference:
                    raise Refusal(
                        "NOT_FOUND",
                        f"Return line {line_ref} does not belong to case {reference}.",
                        "dispositions",
                    )
                if line.void:
                    raise Refusal(
                        "LINE_VOID",
                        f"Return line {line_ref} is void and needs no disposition.",
                        "dispositions",
                    )
                code = _req_str(entry.get("disposition_code"), f"dispositions[{index}].disposition_code")
                if code not in ("SELLABLE_RESTOCK", "UNSALEABLE"):
                    raise Refusal(
                        "INVALID_ARGUMENT",
                        f"dispositions[{index}].disposition_code must be SELLABLE_RESTOCK or UNSALEABLE.",
                        "dispositions",
                    )
                quantity = _req_int(entry.get("quantity"), f"dispositions[{index}].quantity", 1)
                permitted = PERMITTED_DISPOSITIONS[line.condition_code]
                if code not in permitted:
                    raise Refusal(
                        "DISPOSITION_NOT_PERMITTED",
                        f"Condition {line.condition_code} permits only "
                        f"{', '.join(permitted)}; {code} cannot be recorded.",
                        "dispositions",
                    )
                if quantity > line.quantity_received:
                    raise Refusal(
                        "QUANTITY_EXCEEDS_RECEIVED",
                        f"Line {line_ref} received {line.quantity_received} copies; cannot dispose "
                        f"of {quantity}.",
                        "dispositions",
                    )
                order_line = self._order_line(order, line.order_line_number)
                pending = self._s_pending(state, order.order_reference, order_line.line_number, reference)
                available = order_line.remaining_refundable_quantity - pending
                if quantity > available:
                    raise Refusal(
                        "QUANTITY_EXCEEDS_PURCHASED",
                        f"Order line {order_line.line_number} has {available} copies refundable after "
                        f"copies pending on other undecided cases; cannot refund {quantity}.",
                        "dispositions",
                    )
                if quantity == order_line.remaining_refundable_quantity:
                    line_cap = _dec(order_line.remaining_refundable_usd)
                else:
                    line_cap = min(
                        _dec(order_line.unit_refund_usd) * quantity,
                        _dec(order_line.remaining_refundable_usd),
                    )
                planned.append((line, order_line, quantity, code, _cents(line_cap)))
                cap_total += _cents(line_cap)
            missing = [l.return_line_reference for l in live_lines if l.return_line_reference not in seen_refs]
            if missing:
                raise Refusal(
                    "MISSING_DISPOSITION",
                    f"Every received line needs a disposition; missing "
                    f"{', '.join(sorted(missing))}.",
                    "dispositions",
                )
            if amount_value <= Decimal("0"):
                raise Refusal(
                    "INVALID_REFUND_AMOUNT",
                    "refund_amount_usd must be greater than 0 for an approval.",
                    "refund_amount_usd",
                )
            if amount_value > cap_total:
                raise Refusal(
                    "REFUND_EXCEEDS_CAPTURED",
                    f"refund_amount_usd {amount_value} exceeds the {cap_total} still refundable for "
                    f"the cited copies.",
                    "refund_amount_usd",
                )
            if amount_value < cap_total and not note_value:
                raise Refusal(
                    "PARTIAL_REFUND_NOTE_REQUIRED",
                    f"refund_amount_usd {amount_value} is below the {cap_total} captured value of "
                    f"the returned copies; a note is required.",
                    "note",
                )
            remaining = amount_value
            for index, (line, order_line, quantity, code, line_cap) in enumerate(planned):
                allocation = min(remaining, line_cap)
                if index == len(planned) - 1:
                    allocation = min(remaining, line_cap)
                remaining -= allocation
                order_line.refunded_quantity += quantity
                order_line.refunded_usd = _num(_dec(order_line.refunded_usd) + allocation)
                order_line.remaining_refundable_quantity = max(
                    0, order_line.quantity - order_line.refunded_quantity
                )
                order_line.remaining_refundable_usd = _num(
                    max(Decimal("0"), _dec(order_line.line_captured_usd) - _dec(order_line.refunded_usd))
                )
                allocations[str(order_line.line_number)] = _num(allocation)
                cited.append(line.return_line_reference)
                new_dispositions.append(
                    ReturnDisposition(
                        disposition_reference=f"DP-{number}-{version}-{len(new_dispositions) + 1:02d}",
                        decision_reference=decision_reference,
                        return_line_reference=line.return_line_reference,
                        order_reference=order.order_reference,
                        order_line_number=order_line.line_number,
                        isbn13=line.isbn13,
                        variant_code=line.variant_code,
                        quantity=quantity,
                        disposition_code=code,
                        status="LIVE",
                        withdrawn_at_utc=None,
                    )
                )
            if remaining > Decimal("0"):
                raise Refusal(
                    "REFUND_EXCEEDS_CAPTURED",
                    f"refund_amount_usd {amount_value} cannot be allocated within the cited lines.",
                    "refund_amount_usd",
                )
            order.refunded_to_date_usd = _num(_dec(order.refunded_to_date_usd) + amount_value)
        elif outcome == "REFUND_DECLINED":
            if amount_value != Decimal("0.00"):
                raise Refusal(
                    "INVALID_REFUND_AMOUNT",
                    "refund_amount_usd must be 0 or omitted for a decline.",
                    "refund_amount_usd",
                )
            if dispositions is not None and dispositions != []:
                raise Refusal(
                    "DISPOSITIONS_NOT_ALLOWED",
                    "A decline creates no disposition; omit dispositions.",
                    "dispositions",
                )
            if reason is None:
                raise Refusal(
                    "REASON_REQUIRED",
                    "reason_code is required for a decline, e.g. OUTSIDE_RETURN_WINDOW.",
                    "reason_code",
                )
            if reason not in DECLINE_REASON_CODES:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"reason_code must be one of {', '.join(DECLINE_REASON_CODES)} for a decline.",
                    "reason_code",
                )
            amount_value = Decimal("0.00")
        else:
            raise Refusal(
                "INVALID_ARGUMENT",
                "outcome must be REFUND_APPROVED or REFUND_DECLINED.",
                "outcome",
            )
        decision = ReturnDecision(
            decision_reference=decision_reference,
            decision_version=version,
            return_case_reference=reference,
            order_reference=order.order_reference,
            outcome=outcome,  # type: ignore[arg-type]
            refund_amount_usd=_num(amount_value),
            refund_method="ORIGINAL_PAYMENT_METHOD",
            reason_code=reason,
            decided_local_date=decided_local.isoformat(),
            decided_at_utc=stamp,
            note=note_value,
            cited_return_line_refs=cited,
            status="LIVE",
            supersedes_decision_reference=supersedes.decision_reference if supersedes else None,
            superseded_by_decision_reference=None,
            withdrawal_reason_code=None,
            withdrawn_at_utc=None,
            dispositions=new_dispositions,
            line_refund_allocations=allocations,
        )
        state.return_decisions[decision_reference] = decision
        case.status = "DECIDED"
        case.revision += 1
        case.updated_at_utc = stamp
        payload = self._ser_decision(decision)
        payload["case_status"] = "DECIDED"
        lines_after = []
        for line_number in sorted(int(k) for k in allocations):
            order_line = self._order_line(order, line_number)
            lines_after.append(
                {
                    "line_number": order_line.line_number,
                    "refunded_quantity": order_line.refunded_quantity,
                    "refunded_usd": _num(_dec(order_line.refunded_usd)),
                    "remaining_refundable_quantity": order_line.remaining_refundable_quantity,
                    "remaining_refundable_usd": _num(_dec(order_line.remaining_refundable_usd)),
                }
            )
        if lines_after:
            payload["order_line_after"] = lines_after[0]
            payload["order_lines_after"] = lines_after
        return payload

    def _release_decision(self, state: MainModel, decision: ReturnDecision, stamp: str) -> List[str]:
        """Withdraw every disposition of a decision and release its refunded copies and USD."""
        order = self._s_order(state, decision.order_reference)
        quantities: Dict[int, int] = {}
        withdrawn_refs: List[str] = []
        for disposition in decision.dispositions:
            if disposition.status == "WITHDRAWN":
                continue
            disposition.status = "WITHDRAWN"
            disposition.withdrawn_at_utc = stamp
            withdrawn_refs.append(disposition.disposition_reference)
            quantities[disposition.order_line_number] = (
                quantities.get(disposition.order_line_number, 0) + disposition.quantity
            )
        for line_number in sorted(quantities):
            order_line = self._order_line(order, line_number)
            order_line.refunded_quantity = max(0, order_line.refunded_quantity - quantities[line_number])
            released = _dec(decision.line_refund_allocations.get(str(line_number), 0.0))
            order_line.refunded_usd = _num(max(Decimal("0"), _dec(order_line.refunded_usd) - released))
            order_line.remaining_refundable_quantity = max(
                0, order_line.quantity - order_line.refunded_quantity
            )
            order_line.remaining_refundable_usd = _num(
                max(Decimal("0"), _dec(order_line.line_captured_usd) - _dec(order_line.refunded_usd))
            )
        order.refunded_to_date_usd = _num(
            max(Decimal("0"), _dec(order.refunded_to_date_usd) - _dec(decision.refund_amount_usd))
        )
        return withdrawn_refs

    def _amend_line_on(
        self, state: MainModel, case: ReturnCase, amendment: object, index: int
    ) -> None:
        entry = _req_dict(amendment, f"line_amendments[{index}]")
        line_ref = _req_str(entry.get("return_line_reference"), f"line_amendments[{index}].return_line_reference")
        line = state.return_lines.get(line_ref)
        if line is None or line.return_case_reference != case.return_case_reference:
            raise Refusal(
                "NOT_FOUND",
                f"Return line {line_ref} does not belong to case {case.return_case_reference}.",
                "line_amendments",
            )
        if line.void:
            raise Refusal(
                "LINE_VOID", f"Return line {line_ref} is void and cannot be corrected.", "line_amendments"
            )
        order = self._s_order(state, case.order_reference)
        number = line.order_line_number
        isbn = line.received_isbn13
        quantity = line.quantity_received
        condition = line.condition_code
        note = line.condition_note
        changed = False
        if entry.get("order_line_number") is not None:
            number = _req_int(entry.get("order_line_number"), "line_amendments[].order_line_number", 1)
            changed = True
        if entry.get("received_isbn13") is not None:
            isbn = _req_str(entry.get("received_isbn13"), "line_amendments[].received_isbn13")
            if not _isbn_ok(isbn):
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "line_amendments[].received_isbn13 must be 13 digits with hyphens stripped.",
                    "line_amendments",
                )
            changed = True
        if entry.get("quantity_received") is not None:
            quantity = _req_int(entry.get("quantity_received"), "line_amendments[].quantity_received", 1)
            changed = True
        if entry.get("condition_code") is not None:
            condition = self._require_condition(entry.get("condition_code"), "line_amendments[].condition_code")
            changed = True
        if entry.get("condition_note") is not None:
            note = _opt_str(entry.get("condition_note"), "line_amendments[].condition_note")
            changed = True
        if not changed:
            raise Refusal(
                "INVALID_ARGUMENT",
                f"line_amendments[{index}] supplies no field to correct.",
                "line_amendments",
            )
        order_line = self._order_line(order, number)
        if quantity > order_line.quantity:
            raise Refusal(
                "QUANTITY_EXCEEDS_PURCHASED",
                f"Order line {number} was purchased with quantity {order_line.quantity}; cannot "
                f"receive {quantity} copies.",
                "line_amendments",
            )
        line.order_line_number = number
        line.isbn13 = order_line.isbn13
        line.variant_code = order_line.variant_code
        line.received_isbn13 = isbn
        line.quantity_received = quantity
        line.condition_code = condition  # type: ignore[assignment]
        line.condition_note = note
        line.matches_ordered_line = isbn == order_line.isbn13
        line.revision += 1

    # ------------------------------------------------------------------
    # tool: record_return_decision
    # ------------------------------------------------------------------
    @tool
    def record_return_decision(
        self,
        return_case_reference: str,
        outcome: str,
        refund_amount_usd: Optional[float] = None,
        reason_code: Optional[str] = None,
        note: Optional[str] = None,
        dispositions: Optional[List[Dict[str, Union[str, int, float]]]] = None,
    ) -> dict:
        """Issue the case's numbered decision: refund approved or declined, plus per-line dispositions.

        Args:
            return_case_reference: Open case to decide, e.g. RC-1002, from open_return_case.
            outcome: REFUND_APPROVED or REFUND_DECLINED.
            refund_amount_usd: USD to refund, 2 decimals, e.g. 84.95; required above 0 for an
                approval and must be 0 or omitted for a decline. Never above what the cited copies
                still hold refundable on their order line.
            reason_code: For an approval, a return reason from COURSE_DROPPED, WRONG_EDITION,
                DUPLICATE_PURCHASE, CHANGED_MIND, NOT_AS_DESCRIBED, DEFECTIVE_COPY or
                DAMAGED_IN_TRANSIT; for a decline, one of OUTSIDE_RETURN_WINDOW,
                NOT_PURCHASED_HERE, ALREADY_RETURNED, CONDITION_NOT_RETURNABLE or
                QUANTITY_EXCEEDS_PURCHASED. Required for a decline.
            note: Clerk's note; required for a partial refund below the full captured value of the
                returned copies.
            dispositions: For an approval, one entry per non-void received line: objects with
                return_line_reference (string), disposition_code (SELLABLE_RESTOCK or UNSALEABLE)
                and quantity (integer). Omit for a decline.

        Returns:
            The decision with its numbered version, outcome, USD amount, reason, status and per-line
            dispositions carrying disposition_reference for StockRoom, plus case_status and the
            resulting order-line counters.
        """
        try:
            case = self._case(return_case_reference)
            amount = _opt_num(refund_amount_usd, "refund_amount_usd", Decimal("0"))
            code = _req_str(outcome, "outcome")
            state = self._clone()
            candidate_case = self._s_case(state, case.return_case_reference)
            payload = self._issue_decision(
                state,
                candidate_case,
                code,
                amount,
                reason_code,
                note,
                dispositions,
            )
            decision = state.return_decisions[payload["decision_reference"]]
            self.config = MainModel(**state.model_dump())
            self._record_event(
                "DECISION_RECORDED",
                "DECISION",
                decision.decision_reference,
                decision.order_reference,
                decision.return_case_reference,
                f"{decision.outcome} {decision.refund_amount_usd:.2f} USD; reason "
                f"{decision.reason_code or 'none'}; dispositions "
                f"{len(decision.dispositions)}",
            )
            return payload
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: supersede_return_decision
    # ------------------------------------------------------------------
    @tool
    def supersede_return_decision(
        self,
        return_case_reference: str,
        supersedes_decision_reference: str,
        outcome: str,
        reason_code: str,
        refund_amount_usd: Optional[float] = None,
        note: Optional[str] = None,
        dispositions: Optional[List[Dict[str, Union[str, int, float]]]] = None,
        line_amendments: Optional[List[Dict[str, Union[str, int, float]]]] = None,
    ) -> dict:
        """Replace a live decision with a new numbered version, withdrawing the earlier dispositions.

        Args:
            return_case_reference: Case whose live decision is being replaced, e.g. RC-1002.
            supersedes_decision_reference: The LIVE decision being replaced, e.g. RD-1002-1, from
                get_return_case or get_refund_status.
            outcome: REFUND_APPROVED or REFUND_DECLINED for the replacement version.
            reason_code: Required correction reason from the return reason catalog, e.g.
                DAMAGED_IN_TRANSIT when later evidence shows the copy is damaged.
            refund_amount_usd: USD to refund under the replacement version, e.g. 40.0; 0 or
                omitted for a decline.
            note: Clerk's note explaining the correction; required for a partial refund.
            dispositions: Replacement dispositions, one per non-void received line: objects with
                return_line_reference, disposition_code (SELLABLE_RESTOCK or UNSALEABLE) and
                quantity.
            line_amendments: Optional corrections to received lines applied before the new version
                is validated: objects with return_line_reference plus any of condition_code,
                condition_note, quantity_received, order_line_number, received_isbn13.

        Returns:
            The new live decision with its dispositions and the superseded decision's summary of
            withdrawn disposition references, plus case_status. The call is atomic.
        """
        try:
            case = self._case(return_case_reference)
            old = self._decision(supersedes_decision_reference)
            if old.return_case_reference != case.return_case_reference:
                raise Refusal(
                    "NOT_FOUND",
                    f"Decision {old.decision_reference} does not belong to case "
                    f"{case.return_case_reference}.",
                    "supersedes_decision_reference",
                )
            if old.status != "LIVE":
                raise Refusal(
                    "DECISION_NOT_LIVE",
                    f"Decision {old.decision_reference} is {old.status}; only the case's LIVE "
                    f"decision can be superseded.",
                    "supersedes_decision_reference",
                )
            reason = _req_str(reason_code, "reason_code")
            if reason not in RETURN_REASONS and reason not in DECLINE_REASON_CODES:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"reason_code must be a return reason or a decline reason; got {reason}.",
                    "reason_code",
                )
            code = _req_str(outcome, "outcome")
            amount = _opt_num(refund_amount_usd, "refund_amount_usd", Decimal("0"))
            state = self._clone()
            candidate_case = self._s_case(state, case.return_case_reference)
            candidate_old = state.return_decisions[old.decision_reference]
            stamp = self._now_utc()
            if line_amendments is not None:
                rows = _req_list(line_amendments, "line_amendments")
                for index, amendment in enumerate(rows):
                    self._amend_line_on(state, candidate_case, amendment, index)
            withdrawn = self._release_decision(state, candidate_old, stamp)
            versions = self._s_case_decisions(state, candidate_case.return_case_reference)
            next_version = (versions[-1].decision_version + 1) if versions else 1
            number = candidate_case.return_case_reference.split("-")[1]
            new_reference = f"RD-{number}-{next_version}"
            candidate_old.status = "SUPERSEDED"
            candidate_old.superseded_by_decision_reference = new_reference
            candidate_case.status = "OPEN"
            payload = self._issue_decision(
                state,
                candidate_case,
                code,
                amount,
                reason,
                note,
                dispositions,
                supersedes=candidate_old,
            )
            decision = state.return_decisions[payload["decision_reference"]]
            self.config = MainModel(**state.model_dump())
            self._record_event(
                "DECISION_SUPERSEDED",
                "DECISION",
                decision.decision_reference,
                decision.order_reference,
                decision.return_case_reference,
                f"replaced {candidate_old.decision_reference}; reason {reason}; refund "
                f"{decision.refund_amount_usd:.2f} USD",
            )
            payload["superseded_decision"] = {
                "decision_reference": candidate_old.decision_reference,
                "status": candidate_old.status,
                "superseded_by_decision_reference": candidate_old.superseded_by_decision_reference,
                "withdrawn_disposition_refs": withdrawn,
            }
            return payload
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: withdraw_return_decision
    # ------------------------------------------------------------------
    @tool
    def withdraw_return_decision(
        self,
        decision_reference: str,
        withdrawal_reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a live decision that should never have existed, returning the case to OPEN.

        Args:
            decision_reference: The LIVE decision to retire, e.g. RD-1002-1.
            withdrawal_reason_code: WRONG_ORDER, WRONG_LINE, WRONG_QUANTITY, WRONG_AMOUNT,
                WRONG_CONDITION or DUPLICATE_DECISION.
            note: Optional clerk note explaining the withdrawal.

        Returns:
            The withdrawn decision with its released amount, every disposition now WITHDRAWN, the
            resulting case_status OPEN and the order's remaining refunded_to_date_usd. The decision
            stays readable through get_return_case.
        """
        try:
            decision = self._decision(decision_reference)
            reason = _req_str(withdrawal_reason_code, "withdrawal_reason_code")
            if reason not in WITHDRAWAL_REASON_CODES:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"withdrawal_reason_code must be one of {', '.join(WITHDRAWAL_REASON_CODES)}.",
                    "withdrawal_reason_code",
                )
            if decision.status != "LIVE":
                raise Refusal(
                    "DECISION_NOT_LIVE",
                    f"Decision {decision.decision_reference} is already {decision.status}.",
                    "decision_reference",
                )
            note_value = _opt_str(note, "note")
            state = self._clone()
            candidate = state.return_decisions[decision.decision_reference]
            case = self._s_case(state, candidate.return_case_reference)
            if case.status == "VOID":
                raise Refusal(
                    "CASE_VOID", f"Case {case.return_case_reference} is VOID.", "decision_reference"
                )
            stamp = self._now_utc()
            withdrawn = self._release_decision(state, candidate, stamp)
            candidate.status = "WITHDRAWN"
            candidate.withdrawal_reason_code = reason
            candidate.withdrawn_at_utc = stamp
            case.status = "OPEN"
            case.revision += 1
            case.updated_at_utc = stamp
            order = self._s_order(state, candidate.order_reference)
            self.config = MainModel(**state.model_dump())
            self._record_event(
                "DECISION_WITHDRAWN",
                "DECISION",
                candidate.decision_reference,
                candidate.order_reference,
                candidate.return_case_reference,
                f"withdrawn with reason {reason}; released {candidate.refund_amount_usd:.2f} USD"
                + (f"; note {note_value}" if note_value else ""),
            )
            return {
                "decision_reference": candidate.decision_reference,
                "return_case_reference": candidate.return_case_reference,
                "order_reference": candidate.order_reference,
                "outcome": candidate.outcome,
                "refund_amount_usd": _num(_dec(candidate.refund_amount_usd)),
                "status": candidate.status,
                "withdrawal_reason_code": candidate.withdrawal_reason_code,
                "withdrawn_at_utc": candidate.withdrawn_at_utc,
                "dispositions": [
                    {
                        "disposition_reference": d.disposition_reference,
                        "status": d.status,
                        "withdrawn_at_utc": d.withdrawn_at_utc,
                    }
                    for d in candidate.dispositions
                ],
                "withdrawn_disposition_refs": withdrawn,
                "case_status": case.status,
                "order_refunded_to_date_usd": _num(_dec(order.refunded_to_date_usd)),
            }
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: get_return_case
    # ------------------------------------------------------------------
    @tool
    def get_return_case(self, return_case_reference: str) -> dict:
        """Read one case in full: header, live and voided lines, every decision version and its dispositions.

        Args:
            return_case_reference: Case to read, e.g. RC-1002, from open_return_case or
                list_return_cases.

        Returns:
            The case header, its received lines in reference order including void ones with
            matches_ordered_line, its decisions in version order with supersede and withdrawal
            standing, and each decision's dispositions with status and withdrawn_at_utc.
        """
        try:
            case = self._case(return_case_reference)
            payload = self._ser_case(case)
            payload["lines"] = [self._ser_return_line(l) for l in self._case_lines(case.return_case_reference)]
            payload["decisions"] = [
                self._ser_decision(d) for d in self._case_decisions(case.return_case_reference)
            ]
            live = self._live_decision(case.return_case_reference)
            payload["live_decision_reference"] = live.decision_reference if live else None
            return payload
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: list_return_cases
    # ------------------------------------------------------------------
    @tool
    def list_return_cases(
        self,
        order_reference: Optional[str] = None,
        status: Optional[str] = None,
        customer_name: Optional[str] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        page: int = 1,
        per_page: int = 20,
    ) -> dict:
        """Find a case by order reference, status, customer name or received-date window.

        Args:
            order_reference: Mirrored order reference to list cases for, e.g. WEB-10390.
            status: OPEN, DECIDED or VOID.
            customer_name: Case-insensitive substring of the order's customer name.
            received_from: Earliest received_local_date, YYYY-MM-DD, inclusive.
            received_to: Latest received_local_date, YYYY-MM-DD, inclusive.
            page: 1-based page number; defaults to 1.
            per_page: Rows per page, 1-100; defaults to 20.

        Returns:
            A page of case summaries ordered by receipt date then reference, each naming the live
            decision reference, outcome and USD amount. Pass a reference to get_return_case.
        """
        try:
            order_filter = _opt_str(order_reference, "order_reference")
            status_filter = _opt_str(status, "status")
            if status_filter is not None and status_filter not in ("OPEN", "DECIDED", "VOID"):
                raise Refusal("INVALID_ARGUMENT", "status must be OPEN, DECIDED or VOID.", "status")
            name_filter = _opt_str(customer_name, "customer_name")
            from_date = _parse_local_date(received_from, "received_from") if received_from is not None else None
            to_date = _parse_local_date(received_to, "received_to") if received_to is not None else None
            page_no = _req_int(page, "page", 1)
            size = _req_int(per_page, "per_page", 1)
            if size > 100:
                raise Refusal("INVALID_ARGUMENT", "per_page must be between 1 and 100.", "per_page")
            if from_date is not None and to_date is not None and from_date > to_date:
                raise Refusal(
                    "INVALID_ARGUMENT",
                    f"received_from {received_from} is later than received_to {received_to}.",
                    "received_from",
                )
            rows: List[ReturnCase] = []
            for case in self.config.return_cases.values():
                order = self.config.order_references.get(case.order_reference)
                if order_filter is not None and case.order_reference != order_filter:
                    continue
                if status_filter is not None and case.status != status_filter:
                    continue
                if name_filter is not None:
                    if order is None or name_filter.lower() not in order.customer_name.lower():
                        continue
                if from_date is not None and case.received_local_date < from_date.isoformat():
                    continue
                if to_date is not None and case.received_local_date > to_date.isoformat():
                    continue
                rows.append(case)
            rows.sort(key=lambda c: (c.received_local_date, c.return_case_reference))
            total = len(rows)
            start = (page_no - 1) * size
            items = []
            for case in rows[start : start + size]:
                order = self.config.order_references.get(case.order_reference)
                live = self._live_decision(case.return_case_reference)
                items.append(
                    {
                        "return_case_reference": case.return_case_reference,
                        "order_reference": case.order_reference,
                        "customer_name": order.customer_name if order else None,
                        "received_local_date": case.received_local_date,
                        "package_condition_code": case.package_condition_code,
                        "status": case.status,
                        "live_decision_reference": live.decision_reference if live else None,
                        "live_outcome": live.outcome if live else None,
                        "live_refund_amount_usd": _num(_dec(live.refund_amount_usd)) if live else None,
                        "line_count": len(self._case_lines(case.return_case_reference)),
                    }
                )
            return {"page": page_no, "per_page": size, "total_count": total, "items": items}
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: get_return_disposition
    # ------------------------------------------------------------------
    @tool
    def get_return_disposition(self, disposition_reference: str) -> dict:
        """Read one disposition's standing — the read StockRoom performs before and after posting.

        Args:
            disposition_reference: Disposition reference cited as evidence, e.g. DP-1002-2-01, from
                get_return_case.

        Returns:
            The disposition with its decision reference and standing, case, order and line
            identity, quantity, disposition_code, status (LIVE or WITHDRAWN) and
            withdrawn_at_utc. Only a LIVE SELLABLE_RESTOCK authorises a RESTOCK adjustment.
        """
        try:
            key = _req_str(disposition_reference, "disposition_reference")
            for decision in self.config.return_decisions.values():
                for disposition in decision.dispositions:
                    if disposition.disposition_reference != key:
                        continue
                    payload = self._ser_disposition(disposition)
                    payload["decision_status"] = decision.status
                    payload["return_case_reference"] = decision.return_case_reference
                    return payload
            raise Refusal(
                "NOT_FOUND", f"No disposition with reference {key}.", "disposition_reference"
            )
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: get_refund_status
    # ------------------------------------------------------------------
    @tool
    def get_refund_status(self, order_reference: str, line_number: Optional[int] = None) -> dict:
        """Read the shopper-visible refund status for an order or one of its lines.

        Args:
            order_reference: Mirrored order the shopper asks about, e.g. WEB-10390.
            line_number: Optional order line to narrow the read; omit for the whole order.

        Returns:
            The storefront status_label, refunded_total_usd and one entry per LIVE decision with its
            reference, case, outcome, USD amount, decided date, covered order_line_numbers and
            disposition_label. Derived on every call; superseded and withdrawn versions never show.
        """
        try:
            order = self._order(order_reference)
            target: Optional[OrderLine] = None
            if line_number is not None:
                target = self._order_line(order, _req_int(line_number, "line_number", 1))
            if order.standing == "VOID":
                return {
                    "order_reference": order.order_reference,
                    "line_number": target.line_number if target is not None else None,
                    "order_standing": order.standing,
                    "status_label": "NO_REFUND",
                    "refunded_total_usd": 0.0,
                    "currency": "USD",
                    "decisions": [],
                }
            case_refs = [
                c.return_case_reference
                for c in self.config.return_cases.values()
                if c.order_reference == order.order_reference
            ]
            entries = []
            total = Decimal("0.00")
            for case_ref in sorted(case_refs):
                for decision in self._case_decisions(case_ref):
                    if decision.status != "LIVE":
                        continue
                    covered = sorted({d.order_line_number for d in decision.dispositions})
                    if target is not None:
                        if target.line_number not in covered:
                            continue
                    restocking = any(
                        d.status == "LIVE" and d.disposition_code == "SELLABLE_RESTOCK"
                        for d in decision.dispositions
                    )
                    if decision.outcome == "REFUND_APPROVED":
                        total += _dec(decision.refund_amount_usd)
                    entries.append(
                        {
                            "decision_reference": decision.decision_reference,
                            "return_case_reference": decision.return_case_reference,
                            "outcome": decision.outcome,
                            "refund_amount_usd": _num(_dec(decision.refund_amount_usd)),
                            "refund_method": decision.refund_method,
                            "decided_local_date": decision.decided_local_date,
                            "order_line_numbers": covered,
                            "disposition_label": "RESTOCKING" if restocking else "NOT_RESTOCKED",
                        }
                    )
            if not entries:
                label = "NO_REFUND"
            elif all(e["outcome"] == "REFUND_DECLINED" for e in entries):
                label = "REFUND_DECLINED"
            else:
                ceiling = _dec(target.line_captured_usd) if target is not None else _dec(order.captured_total_usd)
                label = "REFUND_APPROVED" if total >= ceiling and ceiling > Decimal("0") else "PARTIALLY_REFUNDED"
            return {
                "order_reference": order.order_reference,
                "line_number": target.line_number if target is not None else None,
                "order_standing": order.standing,
                "status_label": label,
                "refunded_total_usd": _num(total),
                "currency": "USD",
                "decisions": entries,
            }
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: list_return_events
    # ------------------------------------------------------------------
    @tool
    def list_return_events(
        self,
        return_case_reference: Optional[str] = None,
        order_reference: Optional[str] = None,
        limit: int = 50,
    ) -> dict:
        """List the append-only audit for one case or one order, newest last.

        Args:
            return_case_reference: Case whose events to list, e.g. RC-1002. Supply exactly one of
                this or order_reference.
            order_reference: Order whose events to list across all its cases, e.g. WEB-10390.
            limit: Maximum events to return, 1-200; defaults to 50.

        Returns:
            An events array in occurrence order, each with event_id, event_type, subject_type,
            subject_reference, order_reference, return_case_reference, occurred_at_utc and detail.
        """
        try:
            if (return_case_reference is None) == (order_reference is None):
                raise Refusal(
                    "INVALID_ARGUMENT",
                    "Supply exactly one of return_case_reference or order_reference.",
                    "return_case_reference",
                )
            size = _req_int(limit, "limit", 1)
            if size > 200:
                raise Refusal("INVALID_ARGUMENT", "limit must be between 1 and 200.", "limit")
            rows: List[ReturnEvent] = []
            if return_case_reference is not None:
                case = self._case(return_case_reference)
                rows = [
                    e
                    for e in self.config.return_events.values()
                    if e.return_case_reference == case.return_case_reference
                ]
            else:
                order = self._order(order_reference)
                rows = [
                    e
                    for e in self.config.return_events.values()
                    if e.order_reference == order.order_reference
                ]
            rows.sort(key=lambda e: (e.occurred_at_utc, e.event_id))
            return {
                "events": [
                    {
                        "event_id": e.event_id,
                        "event_type": e.event_type,
                        "subject_type": e.subject_type,
                        "subject_reference": e.subject_reference,
                        "order_reference": e.order_reference,
                        "return_case_reference": e.return_case_reference,
                        "occurred_at_utc": e.occurred_at_utc,
                        "detail": e.detail,
                    }
                    for e in rows[-size:]
                ]
            }
        except Refusal as exc:
            return exc.payload()

    # ------------------------------------------------------------------
    # tool: get_reference_data
    # ------------------------------------------------------------------
    @tool
    def get_reference_data(self) -> dict:
        """Read the closed catalogs this desk validates against, plus the return-window policy and clock.

        Returns:
            The return reasons, condition codes with restockable flags, disposition codes, decline,
            withdrawal, case-void and line-void reason codes, refund outcomes and methods, variant
            codes, and the policy object with return_window_days, timezone, current local date and
            time and the defective-copy exception note.
        """
        now_local = self._now_local()
        return {
            "return_reasons": list(RETURN_REASONS),
            "condition_codes": [
                {"code": code, "restockable": CONDITION_RESTOCKABLE[code]}
                for code in ("NEW", "USED-GOOD", "USED-FAIR", "DAMAGED")
            ],
            "disposition_codes": ["SELLABLE_RESTOCK", "UNSALEABLE"],
            "decline_reason_codes": list(DECLINE_REASON_CODES),
            "refund_outcomes": ["REFUND_APPROVED", "REFUND_DECLINED"],
            "refund_methods": ["ORIGINAL_PAYMENT_METHOD"],
            "withdrawal_reason_codes": list(WITHDRAWAL_REASON_CODES),
            "case_void_reason_codes": list(CASE_VOID_REASON_CODES),
            "line_void_reason_codes": list(LINE_VOID_REASON_CODES),
            "order_void_reason_codes": list(ORDER_VOID_REASON_CODES),
            "variant_codes": ["NEW", "USED", "RENTAL"],
            "policy": {
                "return_window_days": self.config.return_window_days,
                "timezone": SHOP_TZ_NAME,
                "current_local_date": now_local.date().isoformat(),
                "current_local_time": now_local.strftime("%H:%M"),
                "current_time_utc": self.config.current_time,
                "defective_extension_note": (
                    "Approval after the window is allowed only with reason DEFECTIVE_COPY or "
                    "DAMAGED_IN_TRANSIT; otherwise decline with OUTSIDE_RETURN_WINDOW."
                ),
            },
        }


# ---------------------------------------------------------------------------
# authoring invariants
# ---------------------------------------------------------------------------


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Reject authored state that breaks the returns desk's domain invariants."""
    if mode not in ("seed", "advance"):
        raise ValueError(f"mode must be seed or advance, got {mode!r}")
    orders = after.get("order_references") or {}
    cases = after.get("return_cases") or {}
    lines = after.get("return_lines") or {}
    decisions = after.get("return_decisions") or {}
    events = after.get("return_events") or {}
    for key, order in orders.items():
        if order.get("order_reference") != key:
            raise ValueError(
                f"order_references[{key}].order_reference is {order.get('order_reference')!r}; "
                f"it must equal the key {key!r}"
            )
        if order.get("currency") != "USD":
            raise ValueError(f"order {key} currency {order.get('currency')!r} is not USD")
        seen = []
        for line in order.get("lines") or []:
            number = line.get("line_number")
            if not isinstance(number, int) or number < 1 or number in seen:
                raise ValueError(f"order {key} line_number {number!r} must be a unique positive integer")
            seen.append(number)
            quantity = line.get("quantity")
            if not isinstance(quantity, int) or quantity < 1:
                raise ValueError(f"order {key} line {number} quantity {quantity!r} must be at least 1")
            refunded_qty = line.get("refunded_quantity", 0)
            remaining_qty = line.get("remaining_refundable_quantity", 0)
            if refunded_qty + remaining_qty != quantity:
                raise ValueError(
                    f"order {key} line {number}: refunded_quantity {refunded_qty} plus "
                    f"remaining_refundable_quantity {remaining_qty} must equal purchased quantity "
                    f"{quantity}"
                )
            captured = round(float(line.get("line_captured_usd", 0)), 2)
            refunded_usd = round(float(line.get("refunded_usd", 0)), 2)
            remaining_usd = round(float(line.get("remaining_refundable_usd", 0)), 2)
            if refunded_usd < 0 or remaining_usd < 0 or refunded_usd > captured:
                raise ValueError(
                    f"order {key} line {number}: refunded_usd {refunded_usd} must lie between 0 and "
                    f"line_captured_usd {captured}"
                )
            if round(refunded_usd + remaining_usd, 2) != captured:
                raise ValueError(
                    f"order {key} line {number}: refunded_usd {refunded_usd} plus "
                    f"remaining_refundable_usd {remaining_usd} must equal line_captured_usd {captured}"
                )
    for key, case in cases.items():
        if case.get("return_case_reference") != key:
            raise ValueError(
                f"return_cases[{key}].return_case_reference must equal the key {key!r}"
            )
        order = orders.get(case.get("order_reference"))
        if order is None:
            raise ValueError(
                f"case {key} names order {case.get('order_reference')!r}, which is not mirrored"
            )
        if case.get("received_local_date", "") < order.get("captured_local_date", ""):
            raise ValueError(
                f"case {key} received_local_date {case.get('received_local_date')} precedes the "
                f"order's captured_local_date {order.get('captured_local_date')}"
            )
        if case.get("status") == "VOID" and not case.get("void_reason_code"):
            raise ValueError(f"case {key} is VOID but carries no void_reason_code")
    for key, line in lines.items():
        if line.get("return_line_reference") != key:
            raise ValueError(f"return_lines[{key}].return_line_reference must equal the key {key!r}")
        case = cases.get(line.get("return_case_reference"))
        if case is None:
            raise ValueError(
                f"line {key} names case {line.get('return_case_reference')!r}, which does not exist"
            )
        order = orders[case["order_reference"]]
        match = None
        for order_line in order.get("lines") or []:
            if order_line.get("line_number") == line.get("order_line_number"):
                match = order_line
                break
        if match is None:
            raise ValueError(
                f"line {key} claims order line {line.get('order_line_number')!r}, which "
                f"{case['order_reference']} does not have"
            )
        if line.get("isbn13") != match.get("isbn13"):
            raise ValueError(
                f"line {key} isbn13 {line.get('isbn13')!r} must be copied from order line "
                f"{match.get('line_number')} isbn13 {match.get('isbn13')!r}"
            )
        if line.get("variant_code") != match.get("variant_code"):
            raise ValueError(
                f"line {key} variant_code {line.get('variant_code')!r} must be copied from order "
                f"line {match.get('line_number')} variant_code {match.get('variant_code')!r}"
            )
        expected_match = line.get("received_isbn13") == line.get("isbn13")
        if bool(line.get("matches_ordered_line")) != expected_match:
            raise ValueError(
                f"line {key} matches_ordered_line {line.get('matches_ordered_line')!r} must be "
                f"{expected_match} for received_isbn13 {line.get('received_isbn13')!r} against "
                f"ordered {line.get('isbn13')!r}"
            )
        quantity = line.get("quantity_received")
        if not isinstance(quantity, int) or quantity < 1 or quantity > match.get("quantity", 0):
            raise ValueError(
                f"line {key} quantity_received {quantity!r} must be between 1 and the purchased "
                f"quantity {match.get('quantity')}"
            )
    live_per_case: Dict[str, str] = {}
    for key, decision in decisions.items():
        if decision.get("decision_reference") != key:
            raise ValueError(f"return_decisions[{key}].decision_reference must equal the key {key!r}")
        case = cases.get(decision.get("return_case_reference"))
        if case is None:
            raise ValueError(
                f"decision {key} names case {decision.get('return_case_reference')!r}, which does not exist"
            )
        if decision.get("order_reference") != case.get("order_reference"):
            raise ValueError(
                f"decision {key} order_reference {decision.get('order_reference')!r} must match its "
                f"case's order {case.get('order_reference')!r}"
            )
        expected_ref = f"RD-{key.split('-')[1]}-{decision.get('decision_version')}"
        if key != expected_ref:
            raise ValueError(
                f"decision {key} does not match its case and version; expected {expected_ref}"
            )
        if decision.get("status") == "LIVE":
            if case.get("status") != "DECIDED":
                raise ValueError(
                    f"decision {key} is LIVE but case {case.get('return_case_reference')} status is "
                    f"{case.get('status')!r}; a live decision requires DECIDED"
                )
            existing = live_per_case.get(decision["return_case_reference"])
            if existing is not None:
                raise ValueError(
                    f"case {decision.get('return_case_reference')} has two LIVE decisions: "
                    f"{existing} and {key}"
                )
            live_per_case[decision["return_case_reference"]] = key
        for disposition in decision.get("dispositions") or []:
            line = lines.get(disposition.get("return_line_reference"))
            if line is None:
                raise ValueError(
                    f"decision {key} disposition {disposition.get('disposition_reference')} names "
                    f"line {disposition.get('return_line_reference')!r}, which does not exist"
                )
            if line.get("return_case_reference") != case.get("return_case_reference"):
                raise ValueError(
                    f"disposition {disposition.get('disposition_reference')} cites line "
                    f"{line.get('return_line_reference')} of another case"
                )
            if disposition.get("decision_reference") != key:
                raise ValueError(
                    f"disposition {disposition.get('disposition_reference')} decision_reference "
                    f"must be {key}"
                )
            quantity = disposition.get("quantity")
            if not isinstance(quantity, int) or quantity < 1 or quantity > line.get("quantity_received", 0):
                raise ValueError(
                    f"disposition {disposition.get('disposition_reference')} quantity {quantity!r} "
                    f"must be between 1 and the received quantity {line.get('quantity_received')}"
                )
            if disposition.get("status") == "LIVE":
                permitted = PERMITTED_DISPOSITIONS.get(line.get("condition_code", ""), [])
                if disposition.get("disposition_code") not in permitted:
                    raise ValueError(
                        f"disposition {disposition.get('disposition_reference')} code "
                        f"{disposition.get('disposition_code')!r} is not permitted by condition "
                        f"{line.get('condition_code')!r}; allowed: {', '.join(permitted) or 'none'}"
                    )
    for key, event in events.items():
        if event.get("event_id") != key:
            raise ValueError(f"return_events[{key}].event_id must equal the key {key!r}")


TOOL_CLASS = ReturnsWindow
