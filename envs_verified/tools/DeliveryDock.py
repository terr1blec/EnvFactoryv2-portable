"""DeliveryDock: the Larkspur College Bookshop receiving clerk's back-door delivery desk."""

import inspect as _inspect
import math
from datetime import date, datetime
from typing import Dict, List, Literal, Optional, Union
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, ValidationError

from src.utils.decorator import tool as _register_tool

OPENING_TIME = "2026-07-20T14:00:00+00:00"
ACTOR = "receiving.clerk"
NY = ZoneInfo("America/New_York")

LINE_STATUSES = ("ACCEPTED", "SHORT", "SUBSTITUTED", "DAMAGED")
CONDITION_CODES = ("NEW", "USED-GOOD", "USED-FAIR", "DAMAGED")
DISCREPANCY_REASONS = (
    "SHORT-SHIPPED",
    "WRONG-EDITION-SUPPLIED",
    "WRONG-ISBN",
    "DAMAGED-IN-TRANSIT",
    "DAMAGED-IN-CARTON",
    "PACKING-SLIP-MISMATCH",
    "NOT-ON-ORDER",
)
DISCARD_REASONS = (
    "MIS-KEYED-QUANTITY",
    "WRONG-PO",
    "WRONG-PO-LINE",
    "DUPLICATE-OUTCOME",
    "WRONG-RECEIVED-DATE",
)
HEADER_CORRECTION_REASONS = ("WRONG-RECEIVED-DATE", "PACKING-SLIP-MISMATCH", "MIS-KEYED-QUANTITY")
LINE_CORRECTION_REASONS = (
    "MIS-KEYED-QUANTITY",
    "MIS-SCANNED-ISBN",
    "WRONG-CONDITION",
    "WRONG-PO-LINE",
    "DUPLICATE-OUTCOME",
)
LINE_VOID_REASONS = ("WRONG-PO-LINE", "DUPLICATE-OUTCOME", "MIS-KEYED-QUANTITY")
RECEIPT_VOID_REASONS = ("DUPLICATE-RECEIPT", "WRONG-PO", "WRONG-SUPPLIER", "MIS-KEYED-QUANTITY")
DOCK_DOORS = ("DOCK-1", "DOCK-2")
STANDINGS = ("DRAFT", "PUBLISHED", "CORRECTED", "VOIDED")
EVENT_TYPES = (
    "DRAFT_STARTED",
    "DRAFT_UPDATED",
    "LINE_ADDED",
    "LINE_UPDATED",
    "LINE_REMOVED",
    "DRAFT_DISCARDED",
    "PUBLISHED",
    "HEADER_CORRECTED",
    "LINE_CORRECTED",
    "LINE_VOIDED",
    "RECEIPT_VOIDED",
)
OPENING_ISBN13 = "9781319123451"

EventType = Literal[
    "DRAFT_STARTED",
    "DRAFT_UPDATED",
    "LINE_ADDED",
    "LINE_UPDATED",
    "LINE_REMOVED",
    "DRAFT_DISCARDED",
    "PUBLISHED",
    "HEADER_CORRECTED",
    "LINE_CORRECTED",
    "LINE_VOIDED",
    "RECEIPT_VOIDED",
]


class Refusal(Exception):
    """A controlled refusal carrying the desk's error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def payload(self) -> dict:
        body: Dict[str, Union[str, int, None]] = {"code": self.code, "message": self.message}
        if self.field is not None:
            body["field"] = self.field
        return {"error": body}


def _guarded(func, *args):
    """Run a tool body, turning a controlled refusal into the desk's error envelope."""
    try:
        return func(*args)
    except Refusal as exc:
        return exc.payload()
    except ValidationError as exc:
        errors = exc.errors()
        first = errors[0] if errors else {}
        loc = ".".join(str(part) for part in first.get("loc", ())) or "argument"
        return {
            "error": {
                "code": "INVALID_ARGUMENT",
                "message": "{} is not acceptable: {}".format(loc, first.get("msg", "invalid value")),
                "field": loc,
            }
        }


def tool(func):
    """Register an agent-facing tool whose refusals return the documented error envelope."""
    parameters = list(_inspect.signature(func).parameters.values())
    namespace: Dict[str, object] = {
        "_guarded": _guarded,
        "_impl": func,
        "Optional": Optional,
        "Literal": Literal,
        "List": List,
        "Dict": Dict,
        "Union": Union,
    }
    source = "def _wrapper({}):\n    return _guarded(_impl, {})\n".format(
        ", ".join(str(parameter) for parameter in parameters),
        ", ".join(parameter.name for parameter in parameters),
    )
    exec(source, namespace)
    wrapper = namespace["_wrapper"]
    wrapper.__name__ = func.__name__
    wrapper.__qualname__ = func.__qualname__
    wrapper.__doc__ = func.__doc__
    wrapper.__module__ = func.__module__
    return _register_tool(wrapper)


def _isbn_parts(raw: object):
    """Return (normalized, prefix, error_code) for a scanned identifier."""
    if not isinstance(raw, str):
        return None, None, "INVALID_FORMAT"
    text = raw.strip().replace("-", "").replace(" ", "")
    if len(text) != 13 or not text.isdigit():
        return None, None, "INVALID_LENGTH"
    if text[:3] not in ("978", "979"):
        return None, None, "INVALID_PREFIX"
    total = sum(int(ch) * (1 if i % 2 == 0 else 3) for i, ch in enumerate(text[:12]))
    check = (10 - total % 10) % 10
    if check != int(text[12]):
        return None, None, "INVALID_CHECK_DIGIT"
    return text, text[:3], None


def _normalize_isbn13(raw: object, field: str) -> str:
    normalized, _prefix, error = _isbn_parts(raw)
    if normalized is None:
        raise Refusal(
            "INVALID_ISBN13",
            "{} {!r} is not a valid ISBN-13 ({}); supply the 13 digits printed on the copy with a valid GS1 check digit.".format(
                field, raw, error
            ),
            field,
        )
    return normalized


def _thirteen_digits(raw: object, field: str) -> str:
    if not isinstance(raw, str):
        raise Refusal("INVALID_ISBN13", "{} must be a 13-digit ISBN string.".format(field), field)
    text = raw.strip().replace("-", "").replace(" ", "")
    if len(text) != 13 or not text.isdigit():
        raise Refusal("INVALID_ISBN13", "{} must be exactly 13 digits.".format(field), field)
    return text


def _require_str(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal("INVALID_ARGUMENT", "{} must be a string.".format(field), field)
    return value


def _require_int(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise Refusal("INVALID_ARGUMENT", "{} must be an integer.".format(field), field)
    return value


def _require_number(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise Refusal("INVALID_ARGUMENT", "{} must be a number.".format(field), field)
    number = float(value)
    if not math.isfinite(number):
        raise Refusal("INVALID_ARGUMENT", "{} must be a finite number.".format(field), field)
    return number


def _pick(value: object, allowed, field: str, code: str = "INVALID_ARGUMENT") -> str:
    if not isinstance(value, str) or value not in allowed:
        raise Refusal(code, "{} must be one of {}.".format(field, ", ".join(allowed)), field)
    return value


def _parse_instant(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise Refusal("INVALID_INSTANT", "{} must be an ISO 8601 instant with a UTC offset.".format(field), field)
    try:
        parsed = datetime.fromisoformat(value.strip())
    except ValueError:
        raise Refusal(
            "INVALID_INSTANT",
            "{} {!r} is not an ISO 8601 instant; use a form such as 2026-07-20T13:45:00+00:00.".format(field, value),
            field,
        )
    if parsed.tzinfo is None:
        raise Refusal("INVALID_INSTANT", "{} must carry a UTC offset, e.g. +00:00.".format(field), field)
    return parsed


def _check_date(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise Refusal("INVALID_DATE", "{} must be a calendar date in YYYY-MM-DD form.".format(field), field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise Refusal("INVALID_DATE", "{} {!r} is not a calendar date; use YYYY-MM-DD.".format(field, value), field)
    if parsed.isoformat() != value:
        raise Refusal("INVALID_DATE", "{} {!r} is not in YYYY-MM-DD form.".format(field, value), field)
    return value


def _local_display(instant: str) -> str:
    parsed = datetime.fromisoformat(instant)
    return parsed.astimezone(NY).strftime("%Y-%m-%d %H:%M %Z")


def _local_date(instant: str) -> str:
    parsed = datetime.fromisoformat(instant)
    return parsed.astimezone(NY).date().isoformat()


def _contribution(line) -> int:
    if line.line_status == "SHORT":
        return line.short_quantity
    return line.quantity


def _line_model(**values) -> "ReceiptLine":
    try:
        return ReceiptLine(**values)
    except ValidationError as exc:
        first = exc.errors()[0]
        field = ".".join(str(part) for part in first.get("loc", ())) or None
        raise Refusal("INVALID_ARGUMENT", "{} is not acceptable: {}".format(field or "line", first.get("msg")), field)


class PurchaseOrderLine(BaseModel):
    po_line_number: int = Field(description="BuyerDesk line number within the purchase order.")
    isbn13: str = Field(description="Printed ISBN-13 of the ordered edition.")
    edition_number: int = Field(description="Edition number of the ordered edition.")
    work_title: str = Field(description="Work title carried on the order.")
    variant_code: Literal["NEW", "USED", "RENTAL"] = Field(description="Sellable variant ordered.")
    quantity_ordered: int = Field(ge=0, description="Whole copies ordered on this line.")
    unit_cost_usd: float = Field(ge=0, description="Wholesaler unit cost carried for reference.")


class PurchaseOrderSnapshot(BaseModel):
    revision: int = Field(ge=1, description="BuyerDesk revision this snapshot holds.")
    status: str = Field(description="BuyerDesk order status text.")
    supplier_code: str = Field(description="Wholesaler code.")
    supplier_name: str = Field(description="Wholesaler name.")
    term_code: str = Field(description="Term code of the order.")
    adoption_line_reference: str = Field(description="CourseShelf adoption line the order was raised against.")
    issue_date: str = Field(description="Date BuyerDesk issued the order.")
    expected_delivery_date: str = Field(description="Date the wholesaler promised delivery.")
    currency: str = Field(default="USD", description="Currency of unit_cost_usd.")
    peer_recorded_at: str = Field(description="Instant BuyerDesk recorded this revision.")
    mirrored_at: str = Field(description="Instant this desk mirrored the revision.")
    lines: List[PurchaseOrderLine] = Field(default_factory=list, description="Ordered lines.")


class PurchaseOrderReference(PurchaseOrderSnapshot):
    po_reference: str = Field(description="BuyerDesk purchase order number.")
    revision_history: List[PurchaseOrderSnapshot] = Field(
        default_factory=list, description="Superseded revisions, oldest first."
    )


class CorrectionEntry(BaseModel):
    revision: int = Field(description="Receipt revision the correction produced.")
    corrected_at: str = Field(description="Instant of the correction.")
    reason_code: str = Field(description="Coded reason for the correction.")
    before: Dict[str, Union[str, int, None]] = Field(default_factory=dict, description="Prior values.")
    after: Dict[str, Union[str, int, None]] = Field(default_factory=dict, description="New values.")


class ReceiptLine(BaseModel):
    receipt_line_number: int = Field(description="Line position within the receipt or draft.")
    po_line_number: int = Field(description="Purchase order line the outcome is measured against.")
    line_status: Literal["ACCEPTED", "SHORT", "SUBSTITUTED", "DAMAGED"] = Field(description="Outcome recorded.")
    ordered_isbn13: str = Field(description="ISBN-13 ordered on the purchase order line.")
    received_isbn13: Optional[str] = Field(default=None, description="ISBN-13 scanned off the copies.")
    received_edition_number: Optional[int] = Field(default=None, description="Edition number observed on the copies.")
    quantity: int = Field(default=0, ge=0, description="Whole copies in this outcome; 0 on a SHORT line.")
    short_quantity: int = Field(default=0, ge=0, description="Copies ordered but not delivered.")
    condition_code: Optional[Literal["NEW", "USED-GOOD", "USED-FAIR", "DAMAGED"]] = Field(
        default=None, description="Observed condition of the copies."
    )
    discrepancy_reason_code: Optional[
        Literal[
            "SHORT-SHIPPED",
            "WRONG-EDITION-SUPPLIED",
            "WRONG-ISBN",
            "DAMAGED-IN-TRANSIT",
            "DAMAGED-IN-CARTON",
            "PACKING-SLIP-MISMATCH",
            "NOT-ON-ORDER",
        ]
    ] = Field(default=None, description="Coded discrepancy reason.")
    line_note: Optional[str] = Field(default=None, description="Remark on this outcome.")
    recorded_at: str = Field(description="Instant this outcome was recorded.")
    voided: bool = Field(default=False, description="True once the published line is retired.")
    voided_at: Optional[str] = Field(default=None, description="Instant the line was voided.")
    void_reason_code: Optional[str] = Field(default=None, description="Coded reason the line was voided.")
    correction_trail: List[CorrectionEntry] = Field(default_factory=list, description="Prior values of corrected lines.")


class DeliveryReceiptDraft(BaseModel):
    receipt_draft_id: str = Field(description="Opaque unsent draft identifier.")
    po_reference: str = Field(description="Purchase order the delivery is received against.")
    po_revision_mirrored: int = Field(description="Mirror revision bound when the draft was opened.")
    received_at: str = Field(description="Instant the truck was unloaded.")
    carrier_name: Optional[str] = Field(default=None, description="Carrier on the dock.")
    carrier_tracking_number: Optional[str] = Field(default=None, description="Tracking number on the paperwork.")
    asn_reference: Optional[str] = Field(default=None, description="Wholesaler advance-shipment identification.")
    packing_slip_number: Optional[str] = Field(default=None, description="Packing slip number in the carton.")
    carton_count: Optional[int] = Field(default=None, ge=1, description="Cartons unloaded.")
    dock_door: Optional[Literal["DOCK-1", "DOCK-2"]] = Field(default=None, description="Door the truck was unloaded at.")
    note: Optional[str] = Field(default=None, description="Remark on the delivery as a whole.")
    created_at: str = Field(description="Instant the draft was opened.")
    updated_at: str = Field(description="Instant the draft last changed.")
    lines: List[ReceiptLine] = Field(default_factory=list, description="Outcomes keyed so far.")


class DeliveryReceipt(BaseModel):
    receipt_reference: str = Field(description="Citable receipt reference, stable for the receipt's life.")
    revision: int = Field(description="Receipt revision, 1 at publish.")
    standing: Literal["PUBLISHED", "CORRECTED", "VOIDED"] = Field(description="Local receipt standing.")
    po_reference: str = Field(description="Purchase order the delivery was received against.")
    po_revision_mirrored: int = Field(description="Mirror revision the receipt is bound to.")
    supplier_code: str = Field(description="Wholesaler code copied from the mirror.")
    term_code: str = Field(description="Term code copied from the mirror.")
    received_at: str = Field(description="Instant the truck was unloaded.")
    dock_door: Optional[Literal["DOCK-1", "DOCK-2"]] = Field(default=None, description="Door the truck was unloaded at.")
    carrier_name: Optional[str] = Field(default=None, description="Carrier on the dock.")
    carrier_tracking_number: Optional[str] = Field(default=None, description="Tracking number on the paperwork.")
    asn_reference: Optional[str] = Field(default=None, description="Wholesaler advance-shipment identification.")
    packing_slip_number: Optional[str] = Field(default=None, description="Packing slip number in the carton.")
    carton_count: Optional[int] = Field(default=None, ge=1, description="Cartons unloaded.")
    received_by: str = Field(description="Operator who published the receipt.")
    published_at: str = Field(description="Instant the receipt was published.")
    voided_at: Optional[str] = Field(default=None, description="Instant the receipt was voided.")
    void_reason_code: Optional[str] = Field(default=None, description="Coded reason the receipt was voided.")
    note: Optional[str] = Field(default=None, description="Remark on the delivery as a whole.")
    lines: List[ReceiptLine] = Field(default_factory=list, description="Recorded outcomes, including voided ones.")


class ReceiptEvent(BaseModel):
    event_id: int = Field(description="Monotonic event identifier.")
    at: str = Field(description="Instant the event happened.")
    actor: str = Field(description="Operator who caused the event.")
    event_type: EventType = Field(description="Kind of change recorded.")
    receipt_reference: Optional[str] = Field(default=None, description="Published receipt the event belongs to.")
    receipt_draft_id: Optional[str] = Field(default=None, description="Draft the event belongs to.")
    revision: Optional[int] = Field(default=None, description="Receipt revision after the event.")
    reason_code: Optional[str] = Field(default=None, description="Coded reason carried by the event.")
    before: Dict[str, Union[str, int, None]] = Field(default_factory=dict, description="Values before the change.")
    after: Dict[str, Union[str, int, None]] = Field(default_factory=dict, description="Values after the change.")
    note: Optional[str] = Field(default=None, description="Free-text remark.")


def _opening_purchase_orders() -> Dict[str, PurchaseOrderReference]:
    line = PurchaseOrderLine(
        po_line_number=1,
        isbn13=OPENING_ISBN13,
        edition_number=4,
        work_title="Cell Biology: Form and Function",
        variant_code="NEW",
        quantity_ordered=40,
        unit_cost_usd=96.4,
    )
    order = PurchaseOrderReference(
        po_reference="PO-FA26-0148",
        revision=1,
        status="ISSUED",
        supplier_code="WHL-NE-04",
        supplier_name="Green Mountain Textbook Wholesale",
        term_code="FA26",
        adoption_line_reference="FA26-BIOL201-4E",
        issue_date="2026-07-13",
        expected_delivery_date="2026-07-20",
        currency="USD",
        peer_recorded_at="2026-07-13T15:20:00+00:00",
        mirrored_at="2026-07-20T13:55:00+00:00",
        lines=[line],
        revision_history=[],
    )
    return {"PO-FA26-0148": order}


class MainModel(BaseModel):
    current_time: str = Field(default=OPENING_TIME, description="Desk clock; the runtime advances it.")
    purchase_orders: Dict[str, PurchaseOrderReference] = Field(
        default_factory=_opening_purchase_orders, description="Mirrored BuyerDesk purchase orders by reference."
    )
    drafts: Dict[str, DeliveryReceiptDraft] = Field(
        default_factory=dict, description="Unsent delivery receipt drafts by draft id."
    )
    receipts: Dict[str, DeliveryReceipt] = Field(
        default_factory=dict, description="Published delivery receipts by receipt reference."
    )
    events: List[ReceiptEvent] = Field(default_factory=list, description="Append-only receipt audit trail.")
    draft_seq: int = Field(default=0, description="Last draft identifier allocated.")
    receipt_seq: int = Field(default=0, description="Last receipt reference allocated.")
    event_seq: int = Field(default=0, description="Last event identifier allocated.")


def _postable_facts(lines: List[ReceiptLine], ordered: Dict[int, PurchaseOrderLine]) -> List[dict]:
    numbers = sorted(set(list(ordered.keys()) + [line.po_line_number for line in lines]))
    facts: List[dict] = []
    for number in numbers:
        live = [line for line in lines if line.po_line_number == number and not line.voided]
        accepted = sum(line.quantity for line in live if line.line_status == "ACCEPTED")
        substituted_lines = [line for line in live if line.line_status == "SUBSTITUTED"]
        damaged = sum(line.quantity for line in live if line.line_status == "DAMAGED")
        short = sum(line.short_quantity for line in live if line.line_status == "SHORT")
        ordered_line = ordered.get(number)
        quantity_ordered = ordered_line.quantity_ordered if ordered_line is not None else 0
        substituted_quantity = sum(line.quantity for line in substituted_lines)
        recorded = accepted + substituted_quantity + damaged + short
        facts.append(
            {
                "po_line_number": number,
                "ordered_isbn13": ordered_line.isbn13 if ordered_line is not None else None,
                "quantity_ordered": quantity_ordered,
                "accepted_quantity": accepted,
                "substituted_quantity": substituted_quantity,
                "substituted": [
                    {
                        "received_isbn13": line.received_isbn13,
                        "received_edition_number": line.received_edition_number,
                        "quantity": line.quantity,
                    }
                    for line in substituted_lines
                ],
                "damaged_quantity": damaged,
                "short_quantity": short,
                "recorded_total": recorded,
                "unaccounted_quantity": max(0, quantity_ordered - recorded),
            }
        )
    return facts


def _has_discrepancy(facts: List[dict]) -> bool:
    for fact in facts:
        if fact["short_quantity"] or fact["substituted_quantity"] or fact["damaged_quantity"]:
            return True
        if fact["recorded_total"] < fact["quantity_ordered"]:
            return True
    return False


def _discrepancy_counts(lines: List[ReceiptLine]) -> Dict[str, int]:
    counts = {"SHORT": 0, "SUBSTITUTED": 0, "DAMAGED": 0}
    for line in lines:
        if line.voided:
            continue
        if line.line_status in counts:
            counts[line.line_status] += 1
    return counts


def _draft_totals(lines: List[ReceiptLine], ordered: Dict[int, PurchaseOrderLine]) -> List[dict]:
    rows: List[dict] = []
    for number in sorted(ordered):
        ordered_line = ordered[number]
        recorded = sum(_contribution(line) for line in lines if line.po_line_number == number and not line.voided)
        rows.append(
            {
                "po_line_number": number,
                "quantity_ordered": ordered_line.quantity_ordered,
                "recorded_total": recorded,
                "unrecorded_quantity": max(0, ordered_line.quantity_ordered - recorded),
            }
        )
    return rows


AUTHORING_POLICY = {
    "seed": ["/purchase_orders"],
    "advance": ["/purchase_orders"],
    "protected": [
        "/current_time",
        "/drafts",
        "/receipts",
        "/events",
        "/draft_seq",
        "/receipt_seq",
        "/event_seq",
        "/purchase_orders/*/po_reference",
    ],
    "collections": {"/purchase_orders": {"key": "po_reference"}},
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants a Seed or Advance edit of the mirrored orders must keep."""
    before_orders = before.get("purchase_orders") or {}
    after_orders = after.get("purchase_orders") or {}
    for key, row in after_orders.items():
        if not isinstance(row, dict):
            raise ValueError("purchase order {}: row must be an object".format(key))
        if row.get("po_reference") != key:
            raise ValueError(
                "purchase order {}: po_reference {!r} must equal the dictionary key {!r}".format(
                    key, row.get("po_reference"), key
                )
            )
        revision = row.get("revision")
        if isinstance(revision, bool) or not isinstance(revision, int) or revision < 1:
            raise ValueError("purchase order {}: revision {!r} must be an integer of at least 1".format(key, revision))
        currency = row.get("currency")
        if currency != "USD":
            raise ValueError("purchase order {}: currency {!r} is not supported; only USD is accepted".format(key, currency))
        for field in ("issue_date", "expected_delivery_date"):
            value = row.get(field)
            try:
                parsed = date.fromisoformat(value) if isinstance(value, str) else None
            except ValueError:
                parsed = None
            if parsed is None or parsed.isoformat() != value:
                raise ValueError(
                    "purchase order {}: {} {!r} must be a calendar date in YYYY-MM-DD form".format(key, field, value)
                )
        lines = row.get("lines") or []
        if not lines:
            raise ValueError("purchase order {}: lines must hold at least one ordered line".format(key))
        seen: List[int] = []
        for line in lines:
            if not isinstance(line, dict):
                raise ValueError("purchase order {}: every ordered line must be an object".format(key))
            number = line.get("po_line_number")
            if number in seen:
                raise ValueError(
                    "purchase order {}: duplicate po_line_number {!r}; each ordered line needs its own number".format(
                        key, number
                    )
                )
            seen.append(number)
            normalized, _prefix, error = _isbn_parts(line.get("isbn13"))
            if normalized is None:
                raise ValueError(
                    "purchase order {} line {}: isbn13 {!r} fails the GS1 ISBN-13 test ({}); supply the printed 13-digit ISBN".format(
                        key, number, line.get("isbn13"), error
                    )
                )
            quantity = line.get("quantity_ordered")
            if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1:
                raise ValueError(
                    "purchase order {} line {}: quantity_ordered {!r} must be a whole number of copies, at least 1".format(
                        key, number, quantity
                    )
                )
        history = row.get("revision_history") or []
        history_revisions = [snapshot.get("revision") for snapshot in history if isinstance(snapshot, dict)]
        if len(history_revisions) != len(set(history_revisions)):
            raise ValueError(
                "purchase order {}: revision_history repeats a revision; keep exactly one snapshot per superseded revision".format(
                    key
                )
            )
        for history_revision in history_revisions:
            if isinstance(history_revision, int) and history_revision >= revision:
                raise ValueError(
                    "purchase order {}: revision_history holds revision {}, which is not below the current revision {}".format(
                        key, history_revision, revision
                    )
                )
        previous = before_orders.get(key)
        if isinstance(previous, dict):
            previous_revision = previous.get("revision")
            if isinstance(previous_revision, int) and revision > previous_revision:
                if previous_revision not in history_revisions:
                    raise ValueError(
                        "purchase order {}: advancing from revision {} to {} must keep revision {} in revision_history".format(
                            key, previous_revision, revision, previous_revision
                        )
                    )
    for reference, receipt in (after.get("receipts") or {}).items():
        po_reference = receipt.get("po_reference") if isinstance(receipt, dict) else None
        if po_reference not in after_orders:
            raise ValueError(
                "delivery receipt {}: po_reference {!r} does not match a mirrored purchase order".format(
                    reference, po_reference
                )
            )


DATABASE_SCHEMA = [
    PurchaseOrderLine,
    PurchaseOrderSnapshot,
    PurchaseOrderReference,
    CorrectionEntry,
    ReceiptLine,
    DeliveryReceiptDraft,
    DeliveryReceipt,
    ReceiptEvent,
    MainModel,
]


class DeliveryDock:
    """The receiving clerk's supplier delivery receipt desk."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # ---------------------------------------------------------------- helpers
    def _now(self) -> datetime:
        return datetime.fromisoformat(self.config.current_time)

    def _now_iso(self) -> str:
        return self.config.current_time

    def _po(self, po_reference: object) -> PurchaseOrderReference:
        reference = _require_str(po_reference, "po_reference")
        order = self.config.purchase_orders.get(reference)
        if order is None:
            raise Refusal(
                "UNKNOWN_PO_REFERENCE",
                "No mirrored purchase order matches {}.".format(reference),
                "po_reference",
            )
        return order

    def _draft(self, receipt_draft_id: object) -> DeliveryReceiptDraft:
        draft_id = _require_str(receipt_draft_id, "receipt_draft_id")
        draft = self.config.drafts.get(draft_id)
        if draft is None:
            raise Refusal(
                "DRAFT_NOT_FOUND",
                "No unsent draft matches {}; it was published or discarded.".format(draft_id),
                "receipt_draft_id",
            )
        return draft

    def _receipt(self, receipt_reference: object) -> DeliveryReceipt:
        reference = _require_str(receipt_reference, "receipt_reference")
        receipt = self.config.receipts.get(reference)
        if receipt is None:
            raise Refusal(
                "RECEIPT_NOT_FOUND",
                "No published receipt matches {}.".format(reference),
                "receipt_reference",
            )
        return receipt

    def _ordered_lines(self, order: PurchaseOrderReference, revision: int) -> Dict[int, PurchaseOrderLine]:
        if order.revision == revision:
            return {line.po_line_number: line for line in order.lines}
        for snapshot in order.revision_history:
            if snapshot.revision == revision:
                return {line.po_line_number: line for line in snapshot.lines}
        return {line.po_line_number: line for line in order.lines}

    def _received_map(self, po_reference: str):
        totals: Dict[int, int] = {}
        references: Dict[int, List[str]] = {}
        for reference in sorted(self.config.receipts):
            receipt = self.config.receipts[reference]
            if receipt.po_reference != po_reference or receipt.standing == "VOIDED":
                continue
            for line in receipt.lines:
                if line.voided:
                    continue
                number = line.po_line_number
                totals[number] = totals.get(number, 0) + _contribution(line)
                bucket = references.setdefault(number, [])
                if reference not in bucket:
                    bucket.append(reference)
        return totals, references

    def _append_event(
        self,
        event_type: str,
        at: Optional[str] = None,
        receipt_reference: Optional[str] = None,
        receipt_draft_id: Optional[str] = None,
        revision: Optional[int] = None,
        reason_code: Optional[str] = None,
        before: Optional[dict] = None,
        after: Optional[dict] = None,
        note: Optional[str] = None,
    ) -> ReceiptEvent:
        self.config.event_seq += 1
        event = ReceiptEvent(
            event_id=self.config.event_seq,
            at=at or self._now_iso(),
            actor=ACTOR,
            event_type=event_type,
            receipt_reference=receipt_reference,
            receipt_draft_id=receipt_draft_id,
            revision=revision,
            reason_code=reason_code,
            before=before or {},
            after=after or {},
            note=note,
        )
        self.config.events.append(event)
        return event

    def _mint_draft_id(self, candidate: "MainModel") -> str:
        sequence = candidate.draft_seq
        while True:
            sequence += 1
            draft_id = "DRF-{:04d}".format(sequence)
            if draft_id not in candidate.drafts:
                candidate.draft_seq = sequence
                return draft_id

    def _mint_receipt_reference(self, candidate: "MainModel", term_code: str) -> str:
        sequence = candidate.receipt_seq
        while True:
            sequence += 1
            reference = "DR-{}-{:04d}".format(term_code, sequence)
            if reference not in candidate.receipts:
                candidate.receipt_seq = sequence
                return reference

    def _validate_line(self, line: ReceiptLine, ordered_line: PurchaseOrderLine) -> ReceiptLine:
        status = line.line_status
        if line.quantity < 0 or line.short_quantity < 0:
            raise Refusal(
                "INCOHERENT_LINE",
                "quantity and short_quantity must be zero or more whole copies.",
                "quantity",
            )
        ordered_isbn = ordered_line.isbn13
        if status == "ACCEPTED":
            if line.quantity < 1:
                raise Refusal("INCOHERENT_LINE", "An ACCEPTED line must carry at least one copy.", "quantity")
            if line.short_quantity != 0:
                raise Refusal("INCOHERENT_LINE", "An ACCEPTED line carries no shortfall; short_quantity must be 0.", "short_quantity")
            received = line.received_isbn13 if line.received_isbn13 is not None else ordered_isbn
            normalized = _normalize_isbn13(received, "received_isbn13")
            if normalized != ordered_isbn:
                raise Refusal(
                    "INCOHERENT_LINE",
                    "An ACCEPTED line must carry the ordered ISBN-13 {}; record a different edition as SUBSTITUTED.".format(
                        ordered_isbn
                    ),
                    "received_isbn13",
                )
            line.received_isbn13 = normalized
            if line.received_edition_number is None:
                line.received_edition_number = ordered_line.edition_number
            elif line.received_edition_number != ordered_line.edition_number:
                raise Refusal(
                    "INCOHERENT_LINE",
                    "An ACCEPTED line must carry edition {}; record a different edition as SUBSTITUTED.".format(
                        ordered_line.edition_number
                    ),
                    "received_edition_number",
                )
            if line.condition_code not in ("NEW", "USED-GOOD", "USED-FAIR"):
                raise Refusal(
                    "INCOHERENT_LINE",
                    "An ACCEPTED line must carry condition NEW, USED-GOOD or USED-FAIR.",
                    "condition_code",
                )
            if line.discrepancy_reason_code is not None:
                raise Refusal(
                    "INCOHERENT_LINE",
                    "An ACCEPTED line carries no discrepancy reason; use SHORT, SUBSTITUTED or DAMAGED for a discrepancy.",
                    "discrepancy_reason_code",
                )
        elif status == "SUBSTITUTED":
            if line.quantity < 1:
                raise Refusal("INCOHERENT_LINE", "A SUBSTITUTED line must carry at least one copy.", "quantity")
            if line.short_quantity != 0:
                raise Refusal("INCOHERENT_LINE", "A SUBSTITUTED line carries no shortfall; short_quantity must be 0.", "short_quantity")
            normalized = _normalize_isbn13(line.received_isbn13, "received_isbn13")
            if normalized == ordered_isbn:
                raise Refusal(
                    "INCOHERENT_LINE",
                    "A SUBSTITUTED line must carry an ISBN-13 different from the ordered {}.".format(ordered_isbn),
                    "received_isbn13",
                )
            line.received_isbn13 = normalized
            if line.received_edition_number is None or line.received_edition_number < 1:
                raise Refusal(
                    "INCOHERENT_LINE",
                    "A SUBSTITUTED line must record the edition number observed on the copies.",
                    "received_edition_number",
                )
            if line.condition_code not in ("NEW", "USED-GOOD", "USED-FAIR"):
                raise Refusal(
                    "INCOHERENT_LINE",
                    "A SUBSTITUTED line must carry condition NEW, USED-GOOD or USED-FAIR.",
                    "condition_code",
                )
            if line.discrepancy_reason_code is None:
                raise Refusal(
                    "INCOHERENT_LINE",
                    "A SUBSTITUTED line needs a discrepancy_reason_code such as WRONG-EDITION-SUPPLIED.",
                    "discrepancy_reason_code",
                )
        elif status == "DAMAGED":
            if line.quantity < 1:
                raise Refusal("INCOHERENT_LINE", "A DAMAGED line must carry at least one copy.", "quantity")
            if line.short_quantity != 0:
                raise Refusal("INCOHERENT_LINE", "A DAMAGED line carries no shortfall; short_quantity must be 0.", "short_quantity")
            received = line.received_isbn13 if line.received_isbn13 is not None else ordered_isbn
            normalized = _normalize_isbn13(received, "received_isbn13")
            if normalized != ordered_isbn:
                raise Refusal(
                    "INCOHERENT_LINE",
                    "A DAMAGED line must carry the ordered ISBN-13 {}.".format(ordered_isbn),
                    "received_isbn13",
                )
            line.received_isbn13 = normalized
            if line.received_edition_number is None:
                line.received_edition_number = ordered_line.edition_number
            if line.condition_code != "DAMAGED":
                raise Refusal("INCOHERENT_LINE", "A DAMAGED line must carry condition DAMAGED.", "condition_code")
            if line.discrepancy_reason_code not in ("DAMAGED-IN-TRANSIT", "DAMAGED-IN-CARTON"):
                raise Refusal(
                    "INCOHERENT_LINE",
                    "A DAMAGED line needs reason DAMAGED-IN-TRANSIT or DAMAGED-IN-CARTON.",
                    "discrepancy_reason_code",
                )
        else:  # SHORT
            if line.quantity != 0:
                raise Refusal("INCOHERENT_LINE", "A SHORT line carries quantity 0 and puts the shortfall in short_quantity.", "quantity")
            if line.short_quantity < 1:
                raise Refusal("INCOHERENT_LINE", "A SHORT line must record a short_quantity above 0.", "short_quantity")
            if line.received_isbn13 is not None:
                raise Refusal("INCOHERENT_LINE", "A SHORT line has no copies, so received_isbn13 must be null.", "received_isbn13")
            if line.received_edition_number is not None:
                raise Refusal(
                    "INCOHERENT_LINE", "A SHORT line has no copies, so received_edition_number must be null.", "received_edition_number"
                )
            if line.condition_code is not None:
                raise Refusal("INCOHERENT_LINE", "A SHORT line has no copies, so condition_code must be null.", "condition_code")
            if line.discrepancy_reason_code is None:
                raise Refusal(
                    "INCOHERENT_LINE",
                    "A SHORT line needs a discrepancy_reason_code such as SHORT-SHIPPED.",
                    "discrepancy_reason_code",
                )
        return line

    def _recorded_for(self, lines: List[ReceiptLine], po_line_number: int, skip: Optional[int] = None) -> int:
        total = 0
        for line in lines:
            if line.po_line_number != po_line_number or line.voided:
                continue
            if skip is not None and line.receipt_line_number == skip:
                continue
            total += _contribution(line)
        return total

    def _draft_out(self, draft: DeliveryReceiptDraft) -> dict:
        return {
            "receipt_draft_id": draft.receipt_draft_id,
            "po_reference": draft.po_reference,
            "po_revision_mirrored": draft.po_revision_mirrored,
            "received_at": draft.received_at,
            "received_at_local": _local_display(draft.received_at),
            "carrier_name": draft.carrier_name,
            "carrier_tracking_number": draft.carrier_tracking_number,
            "asn_reference": draft.asn_reference,
            "packing_slip_number": draft.packing_slip_number,
            "carton_count": draft.carton_count,
            "dock_door": draft.dock_door,
            "note": draft.note,
            "created_at": draft.created_at,
            "updated_at": draft.updated_at,
            "lines": [line.model_dump() for line in draft.lines],
        }

    def _receipt_out(self, receipt: DeliveryReceipt, order: PurchaseOrderReference) -> dict:
        ordered = self._ordered_lines(order, receipt.po_revision_mirrored)
        facts = _postable_facts(receipt.lines, ordered)
        return {
            "receipt_reference": receipt.receipt_reference,
            "revision": receipt.revision,
            "standing": receipt.standing,
            "po_reference": receipt.po_reference,
            "po_revision_mirrored": receipt.po_revision_mirrored,
            "supplier_code": receipt.supplier_code,
            "term_code": receipt.term_code,
            "received_at": receipt.received_at,
            "received_at_local": _local_display(receipt.received_at),
            "dock_door": receipt.dock_door,
            "carrier_name": receipt.carrier_name,
            "carrier_tracking_number": receipt.carrier_tracking_number,
            "asn_reference": receipt.asn_reference,
            "packing_slip_number": receipt.packing_slip_number,
            "carton_count": receipt.carton_count,
            "received_by": receipt.received_by,
            "published_at": receipt.published_at,
            "voided_at": receipt.voided_at,
            "void_reason_code": receipt.void_reason_code,
            "note": receipt.note,
            "has_discrepancy": _has_discrepancy(facts),
            "lines": [line.model_dump() for line in receipt.lines],
            "postable_facts": facts,
        }

    def _po_out(self, order: PurchaseOrderReference) -> dict:
        return {
            "po_reference": order.po_reference,
            "revision": order.revision,
            "status": order.status,
            "supplier_code": order.supplier_code,
            "supplier_name": order.supplier_name,
            "term_code": order.term_code,
            "adoption_line_reference": order.adoption_line_reference,
            "issue_date": order.issue_date,
            "expected_delivery_date": order.expected_delivery_date,
            "currency": order.currency,
            "peer_recorded_at": order.peer_recorded_at,
            "mirrored_at": order.mirrored_at,
            "lines": [line.model_dump() for line in order.lines],
            "revision_history": [snapshot.model_dump() for snapshot in order.revision_history],
        }


    # ------------------------------------------------------------ order mirror
    @tool
    def record_purchase_order_reference(
        self,
        po_reference: str,
        revision: int,
        status: str,
        supplier_code: str,
        supplier_name: str,
        term_code: str,
        adoption_line_reference: str,
        issue_date: str,
        expected_delivery_date: str,
        peer_recorded_at: str,
        lines: List[Dict[str, Union[str, int, float]]],
        currency: str = "USD",
    ) -> dict:
        """Mirror or refresh a BuyerDesk purchase order as the ordered baseline for receiving.

        A reference not yet mirrored is created at the supplied revision; an already mirrored
        reference is accepted only when `revision` exceeds the stored one, and the superseded
        revision is kept in revision_history. Receipts already published stay bound to the
        revision they mirrored.

        Args:
            po_reference: BuyerDesk purchase order number, e.g. "PO-FA26-0148".
            revision: BuyerDesk revision of the order; must exceed any revision already mirrored.
            status: BuyerDesk order status text, mirrored verbatim (for example ISSUED).
            supplier_code: Wholesaler code carried on the order, e.g. "WHL-NE-04".
            supplier_name: Wholesaler name carried on the order.
            term_code: Term code of the order, e.g. FA26.
            adoption_line_reference: CourseShelf adoption line the order was raised against.
            issue_date: Date BuyerDesk issued the order, YYYY-MM-DD.
            expected_delivery_date: Date the wholesaler promised delivery, YYYY-MM-DD.
            peer_recorded_at: Instant BuyerDesk recorded this revision, ISO 8601 with offset.
            lines: Ordered lines, each with po_line_number, isbn13, edition_number, work_title,
                variant_code (NEW/USED/RENTAL), quantity_ordered and unit_cost_usd.
            currency: Currency of unit_cost_usd; only USD is supported.

        Returns:
            The stored purchase order reference with every line, its revision and the superseded
            revisions in revision_history; nothing is written when the order is refused.
        """
        reference = _require_str(po_reference, "po_reference")
        if not reference.strip():
            raise Refusal("INVALID_ARGUMENT", "po_reference must not be blank.", "po_reference")
        new_revision = _require_int(revision, "revision")
        if new_revision < 1:
            raise Refusal("INVALID_ARGUMENT", "revision must be at least 1.", "revision")
        status_text = _require_str(status, "status")
        supplier = _require_str(supplier_code, "supplier_code")
        supplier_label = _require_str(supplier_name, "supplier_name")
        term = _require_str(term_code, "term_code")
        adoption = _require_str(adoption_line_reference, "adoption_line_reference")
        issued = _check_date(issue_date, "issue_date")
        expected = _check_date(expected_delivery_date, "expected_delivery_date")
        peer_at = _parse_instant(peer_recorded_at, "peer_recorded_at").isoformat()
        currency_code = _require_str(currency, "currency")
        if currency_code != "USD":
            raise Refusal("INVALID_CURRENCY", "currency {!r} is not supported; only USD is accepted.".format(currency), "currency")
        if not isinstance(lines, list) or not lines:
            raise Refusal("INVALID_ARGUMENT", "lines must hold at least one ordered line.", "lines")
        parsed_lines: List[PurchaseOrderLine] = []
        seen: List[int] = []
        for index, raw in enumerate(lines):
            if not isinstance(raw, dict):
                raise Refusal("INVALID_ARGUMENT", "lines[{}] must be an object.".format(index), "lines[{}]".format(index))
            number = _require_int(raw.get("po_line_number"), "lines[{}].po_line_number".format(index))
            if number in seen:
                raise Refusal(
                    "DUPLICATE_PO_LINE",
                    "Two ordered lines share po_line_number {}; each ordered line needs its own number.".format(number),
                    "lines[{}].po_line_number".format(index),
                )
            seen.append(number)
            normalized = _normalize_isbn13(raw.get("isbn13"), "lines[{}].isbn13".format(index))
            edition = _require_int(raw.get("edition_number"), "lines[{}].edition_number".format(index))
            title = _require_str(raw.get("work_title"), "lines[{}].work_title".format(index))
            variant = _pick(raw.get("variant_code"), ("NEW", "USED", "RENTAL"), "lines[{}].variant_code".format(index))
            ordered_quantity = _require_int(raw.get("quantity_ordered"), "lines[{}].quantity_ordered".format(index))
            if ordered_quantity < 1:
                raise Refusal(
                    "INVALID_QUANTITY",
                    "Line {} quantity_ordered {} must be at least 1 whole copy.".format(number, ordered_quantity),
                    "lines[{}].quantity_ordered".format(index),
                )
            cost = _require_number(raw.get("unit_cost_usd"), "lines[{}].unit_cost_usd".format(index))
            parsed_lines.append(
                PurchaseOrderLine(
                    po_line_number=number,
                    isbn13=normalized,
                    edition_number=edition,
                    work_title=title,
                    variant_code=variant,
                    quantity_ordered=ordered_quantity,
                    unit_cost_usd=cost,
                )
            )
        candidate = self.config.model_copy(deep=True)
        existing = candidate.purchase_orders.get(reference)
        history: List[PurchaseOrderSnapshot] = []
        if existing is not None:
            if new_revision <= existing.revision:
                raise Refusal(
                    "STALE_REVISION",
                    "{} is already mirrored at revision {}; supply a revision above {} to refresh it.".format(
                        reference, existing.revision, existing.revision
                    ),
                    "revision",
                )
            history = list(existing.revision_history)
            history.append(
                PurchaseOrderSnapshot(
                    revision=existing.revision,
                    status=existing.status,
                    supplier_code=existing.supplier_code,
                    supplier_name=existing.supplier_name,
                    term_code=existing.term_code,
                    adoption_line_reference=existing.adoption_line_reference,
                    issue_date=existing.issue_date,
                    expected_delivery_date=existing.expected_delivery_date,
                    currency=existing.currency,
                    peer_recorded_at=existing.peer_recorded_at,
                    mirrored_at=existing.mirrored_at,
                    lines=[line.model_copy(deep=True) for line in existing.lines],
                )
            )
        order = PurchaseOrderReference(
            po_reference=reference,
            revision=new_revision,
            status=status_text,
            supplier_code=supplier,
            supplier_name=supplier_label,
            term_code=term,
            adoption_line_reference=adoption,
            issue_date=issued,
            expected_delivery_date=expected,
            currency=currency_code,
            peer_recorded_at=peer_at,
            mirrored_at=self._now_iso(),
            lines=parsed_lines,
            revision_history=history,
        )
        candidate.purchase_orders[reference] = order
        self.config = candidate
        return self._po_out(self.config.purchase_orders[reference])

    @tool
    def list_purchase_order_references(
        self,
        po_reference: Optional[str] = None,
        supplier_code: Optional[str] = None,
        term_code: Optional[str] = None,
        isbn13: Optional[str] = None,
        expected_from: Optional[str] = None,
        expected_to: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Find the purchase order to receive against by reference, supplier, term, ISBN or due date.

        Args:
            po_reference: Exact purchase order number to look up.
            supplier_code: Restrict to orders from one wholesaler code.
            term_code: Restrict to one term, e.g. FA26.
            isbn13: Restrict to orders holding a line with this 13-digit ISBN-13.
            expected_from: Inclusive lower bound on expected_delivery_date, YYYY-MM-DD.
            expected_to: Inclusive upper bound on expected_delivery_date, YYYY-MM-DD.
            limit: Page size, 1 to 100.
            offset: Number of matching orders to skip.

        Returns:
            Matching orders sorted by expected_delivery_date then po_reference, each with its lines
            (narrowed when isbn13 is supplied) and lines_total, plus total_count, limit and offset.
        """
        size = _require_int(limit, "limit")
        if size < 1 or size > 100:
            raise Refusal("INVALID_PAGINATION", "limit must be between 1 and 100.", "limit")
        skip = _require_int(offset, "offset")
        if skip < 0:
            raise Refusal("INVALID_PAGINATION", "offset must be 0 or more.", "offset")
        lower = _check_date(expected_from, "expected_from") if expected_from is not None else None
        upper = _check_date(expected_to, "expected_to") if expected_to is not None else None
        if lower is not None and upper is not None and upper < lower:
            raise Refusal("INVALID_DATE_RANGE", "expected_to must not be earlier than expected_from.", "expected_to")
        wanted_isbn = _thirteen_digits(isbn13, "isbn13") if isbn13 is not None else None
        rows: List[PurchaseOrderReference] = []
        for order in self.config.purchase_orders.values():
            if po_reference is not None and order.po_reference != po_reference:
                continue
            if supplier_code is not None and order.supplier_code != supplier_code:
                continue
            if term_code is not None and order.term_code != term_code:
                continue
            if lower is not None and order.expected_delivery_date < lower:
                continue
            if upper is not None and order.expected_delivery_date > upper:
                continue
            if wanted_isbn is not None and not any(line.isbn13 == wanted_isbn for line in order.lines):
                continue
            rows.append(order)
        rows.sort(key=lambda order: (order.expected_delivery_date, order.po_reference))
        total = len(rows)
        items = []
        for order in rows[skip : skip + size]:
            lines = order.lines
            if wanted_isbn is not None:
                lines = [line for line in lines if line.isbn13 == wanted_isbn]
            items.append(
                {
                    "po_reference": order.po_reference,
                    "revision": order.revision,
                    "status": order.status,
                    "supplier_code": order.supplier_code,
                    "term_code": order.term_code,
                    "expected_delivery_date": order.expected_delivery_date,
                    "mirrored_at": order.mirrored_at,
                    "lines_total": len(order.lines),
                    "lines": [
                        {
                            "po_line_number": line.po_line_number,
                            "isbn13": line.isbn13,
                            "edition_number": line.edition_number,
                            "variant_code": line.variant_code,
                            "quantity_ordered": line.quantity_ordered,
                        }
                        for line in lines
                    ],
                }
            )
        return {"items": items, "total_count": total, "limit": size, "offset": skip}

    @tool
    def get_purchase_order_reference(self, po_reference: str) -> dict:
        """Read one mirrored purchase order with what this desk has already recorded as received.

        Args:
            po_reference: Purchase order number as mirrored from BuyerDesk, e.g. "PO-FA26-0148".

        Returns:
            The order at its current revision with every line and revision_history; each line adds
            received_to_date and quantity_remaining computed from this desk's published, non-voided
            receipts, plus receipt_references naming the receipts that contribute.
        """
        order = self._po(po_reference)
        totals, references = self._received_map(order.po_reference)
        payload = self._po_out(order)
        for line in payload["lines"]:
            number = line["po_line_number"]
            received = totals.get(number, 0)
            line["received_to_date"] = received
            line["quantity_remaining"] = max(0, line["quantity_ordered"] - received)
            line["receipt_references"] = references.get(number, [])
        return payload

    @tool
    def check_isbn13(self, isbn13: str, po_reference: Optional[str] = None) -> dict:
        """Validate a scanned ISBN-13 and resolve it to a line of a mirrored purchase order.

        Args:
            isbn13: Scanned identifier as keyed off the carton; hyphens and spaces are permitted.
            po_reference: Mirrored purchase order to resolve the scan against; omit to validate only.

        Returns:
            A successful result with valid, normalized_isbn13, prefix, check_digit and reason; when a
            po_reference is supplied it adds matched, po_line_number, edition_number, variant_code,
            quantity_ordered, quantity_remaining and the ordered_isbn13s the order does carry.
        """
        raw = _require_str(isbn13, "isbn13")
        normalized, prefix, error = _isbn_parts(raw)
        result: Dict[str, Union[str, int, bool, None, List[str]]] = {
            "input": raw,
            "valid": normalized is not None,
            "normalized_isbn13": normalized,
            "prefix": prefix,
            "check_digit": int(normalized[12]) if normalized else None,
            "matched": None,
            "po_reference": None,
            "po_line_number": None,
            "edition_number": None,
            "variant_code": None,
            "quantity_ordered": None,
            "quantity_remaining": None,
            "ordered_isbn13s": [],
            "reason": error if normalized is None else "VALID",
        }
        if po_reference is not None:
            order = self._po(po_reference)
            result["po_reference"] = order.po_reference
            result["ordered_isbn13s"] = [line.isbn13 for line in order.lines]
            if normalized is None:
                result["reason"] = error
                return result
            totals, _references = self._received_map(order.po_reference)
            for line in order.lines:
                if line.isbn13 == normalized:
                    result["matched"] = True
                    result["po_line_number"] = line.po_line_number
                    result["edition_number"] = line.edition_number
                    result["variant_code"] = line.variant_code
                    result["quantity_ordered"] = line.quantity_ordered
                    result["quantity_remaining"] = max(
                        0, line.quantity_ordered - totals.get(line.po_line_number, 0)
                    )
                    result["reason"] = "MATCHED"
                    return result
            result["matched"] = False
            result["reason"] = "NO_MATCHING_LINE"
        return result

    # -------------------------------------------------------------- the draft
    @tool
    def start_delivery_receipt_draft(
        self,
        po_reference: str,
        received_at: Optional[str] = None,
        carrier_name: Optional[str] = None,
        carrier_tracking_number: Optional[str] = None,
        asn_reference: Optional[str] = None,
        packing_slip_number: Optional[str] = None,
        carton_count: Optional[int] = None,
        dock_door: Optional[Literal["DOCK-1", "DOCK-2"]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Open an unsent receiving draft for the truck on the dock against one mirrored order.

        The draft mints no receipt reference and is invisible to BuyerDesk and StockRoom until it
        is published; it binds the mirror revision now in force.

        Args:
            po_reference: Mirrored purchase order this delivery is received against.
            received_at: Instant the truck was unloaded, ISO 8601 with offset; omit for the desk's
                current time. Never later than the desk's current time.
            carrier_name: Carrier on the dock, e.g. "Northeast Freight Lines".
            carrier_tracking_number: Tracking number printed on the carrier paperwork.
            asn_reference: Wholesaler advance-shipment identification from the accompanying manifest.
            packing_slip_number: Packing slip number found in the carton.
            carton_count: Number of cartons unloaded, at least 1.
            dock_door: Door the truck was unloaded at: DOCK-1 or DOCK-2.
            note: Remark on the delivery as a whole, shown on later reads.

        Returns:
            The draft with its receipt_draft_id, the mirrored revision, the header facts and empty
            lines; pass the identifier to add_receipt_line and publish_delivery_receipt.
        """
        order = self._po(po_reference)
        stamp = self._now_iso()
        if received_at is not None:
            parsed = _parse_instant(received_at, "received_at")
            if parsed > self._now():
                raise Refusal(
                    "FUTURE_RECEIVED_AT",
                    "received_at {} is later than the desk's current time {}.".format(
                        received_at, self._now_iso()
                    ),
                    "received_at",
                )
            stamp_value = parsed.isoformat()
        else:
            stamp_value = stamp
        if dock_door is not None:
            _pick(dock_door, DOCK_DOORS, "dock_door", "INVALID_DOCK_DOOR")
        if carton_count is not None:
            count = _require_int(carton_count, "carton_count")
            if count < 1:
                raise Refusal("INVALID_CARTON_COUNT", "carton_count must be at least 1.", "carton_count")
        for field, value in (
            ("carrier_name", carrier_name),
            ("carrier_tracking_number", carrier_tracking_number),
            ("asn_reference", asn_reference),
            ("packing_slip_number", packing_slip_number),
            ("note", note),
        ):
            if value is not None:
                _require_str(value, field)
        candidate = self.config.model_copy(deep=True)
        draft_id = self._mint_draft_id(candidate)
        draft = DeliveryReceiptDraft(
            receipt_draft_id=draft_id,
            po_reference=order.po_reference,
            po_revision_mirrored=order.revision,
            received_at=stamp_value,
            carrier_name=carrier_name,
            carrier_tracking_number=carrier_tracking_number,
            asn_reference=asn_reference,
            packing_slip_number=packing_slip_number,
            carton_count=carton_count,
            dock_door=dock_door,
            note=note,
            created_at=stamp,
            updated_at=stamp,
            lines=[],
        )
        candidate.drafts[draft_id] = draft
        self.config = candidate
        self._append_event(
            "DRAFT_STARTED",
            receipt_draft_id=draft_id,
            after={"po_reference": order.po_reference, "po_revision_mirrored": order.revision},
        )
        return self._draft_out(self.config.drafts[draft_id])

    @tool
    def update_delivery_receipt_draft(
        self,
        receipt_draft_id: str,
        received_at: Optional[str] = None,
        carrier_name: Optional[str] = None,
        carrier_tracking_number: Optional[str] = None,
        asn_reference: Optional[str] = None,
        packing_slip_number: Optional[str] = None,
        carton_count: Optional[int] = None,
        dock_door: Optional[Literal["DOCK-1", "DOCK-2"]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Correct header facts on an unsent draft before it is published.

        Only the supplied fields change; omitted fields keep their values, and no receipt
        reference is consumed.

        Args:
            receipt_draft_id: Draft identifier returned by start_delivery_receipt_draft.
            received_at: Corrected dock instant, ISO 8601 with offset, not later than the desk's now.
            carrier_name: Corrected carrier name.
            carrier_tracking_number: Corrected tracking number.
            asn_reference: Corrected advance-shipment identification.
            packing_slip_number: Corrected packing slip number.
            carton_count: Corrected carton count, at least 1.
            dock_door: Corrected door: DOCK-1 or DOCK-2.
            note: Corrected remark on the delivery.

        Returns:
            The whole draft at its updated_at, including its current lines and received_at_local;
            nothing changes when a value is refused.
        """
        draft = self._draft(receipt_draft_id)
        changes: Dict[str, Union[str, int, None]] = {}
        if received_at is not None:
            parsed = _parse_instant(received_at, "received_at")
            if parsed > self._now():
                raise Refusal(
                    "FUTURE_RECEIVED_AT",
                    "received_at {} is later than the desk's current time {}.".format(
                        received_at, self._now_iso()
                    ),
                    "received_at",
                )
            changes["received_at"] = parsed.isoformat()
        if dock_door is not None:
            changes["dock_door"] = _pick(dock_door, DOCK_DOORS, "dock_door", "INVALID_DOCK_DOOR")
        if carton_count is not None:
            count = _require_int(carton_count, "carton_count")
            if count < 1:
                raise Refusal("INVALID_CARTON_COUNT", "carton_count must be at least 1.", "carton_count")
            changes["carton_count"] = count
        for field, value in (
            ("carrier_name", carrier_name),
            ("carrier_tracking_number", carrier_tracking_number),
            ("asn_reference", asn_reference),
            ("packing_slip_number", packing_slip_number),
            ("note", note),
        ):
            if value is not None:
                changes[field] = _require_str(value, field)
        if not changes:
            raise Refusal(
                "NO_CHANGES",
                "Supply at least one header fact to correct on draft {}.".format(draft.receipt_draft_id),
                "receipt_draft_id",
            )
        candidate = self.config.model_copy(deep=True)
        target = candidate.drafts[draft.receipt_draft_id]
        before: Dict[str, Union[str, int, None]] = {}
        for field, value in changes.items():
            before[field] = getattr(target, field)
            setattr(target, field, value)
        target.updated_at = self._now_iso()
        self.config = candidate
        self._append_event(
            "DRAFT_UPDATED",
            receipt_draft_id=draft.receipt_draft_id,
            before=before,
            after=changes,
        )
        return self._draft_out(self.config.drafts[draft.receipt_draft_id])

    @tool
    def add_receipt_line(
        self,
        receipt_draft_id: str,
        po_line_number: int,
        line_status: Literal["ACCEPTED", "SHORT", "SUBSTITUTED", "DAMAGED"],
        quantity: int,
        short_quantity: int = 0,
        received_isbn13: Optional[str] = None,
        received_edition_number: Optional[int] = None,
        condition_code: Optional[Literal["NEW", "USED-GOOD", "USED-FAIR", "DAMAGED"]] = None,
        discrepancy_reason_code: Optional[
            Literal[
                "SHORT-SHIPPED",
                "WRONG-EDITION-SUPPLIED",
                "WRONG-ISBN",
                "DAMAGED-IN-TRANSIT",
                "DAMAGED-IN-CARTON",
                "PACKING-SLIP-MISMATCH",
                "NOT-ON-ORDER",
            ]
        ] = None,
        line_note: Optional[str] = None,
    ) -> dict:
        """Record one outcome on one purchase order line of an unsent draft.

        ACCEPTED needs the ordered ISBN and a sellable condition; SUBSTITUTED needs a different
        valid ISBN, the observed edition and a reason; DAMAGED needs condition DAMAGED and a damage
        reason; SHORT puts the shortfall in short_quantity with quantity 0 and no ISBN or condition.

        Args:
            receipt_draft_id: Draft the outcome belongs to.
            po_line_number: Purchase order line the outcome is measured against.
            line_status: One outcome: ACCEPTED, SHORT, SUBSTITUTED or DAMAGED.
            quantity: Whole copies in this outcome; 0 on a SHORT line.
            short_quantity: Copies ordered but not delivered; above 0 only on a SHORT line.
            received_isbn13: ISBN-13 scanned off the copies; omit on a SHORT line.
            received_edition_number: Edition number observed; required on a SUBSTITUTED line.
            condition_code: Observed condition; DAMAGED only on a DAMAGED line, omitted on SHORT.
            discrepancy_reason_code: Required on SHORT, SUBSTITUTED and DAMAGED lines.
            line_note: Remark on this outcome, shown on later reads.

        Returns:
            The created line and the draft's per-PO-line running totals (recorded_total and
            unrecorded_quantity); publishing refuses until every line totals its ordered quantity.
        """
        draft = self._draft(receipt_draft_id)
        order = self._po(draft.po_reference)
        number = _require_int(po_line_number, "po_line_number")
        status = _pick(line_status, LINE_STATUSES, "line_status", "INVALID_LINE_STATUS")
        copies = _require_int(quantity, "quantity")
        shortage = _require_int(short_quantity, "short_quantity")
        if received_edition_number is not None:
            _require_int(received_edition_number, "received_edition_number")
        ordered_map = self._ordered_lines(order, draft.po_revision_mirrored)
        ordered_line = ordered_map.get(number)
        if ordered_line is None:
            raise Refusal(
                "UNKNOWN_PO_LINE",
                "PO line {} is not on mirrored purchase order {} at revision {}; ordered lines are {}.".format(
                    number, order.po_reference, draft.po_revision_mirrored, sorted(ordered_map)
                ),
                "po_line_number",
            )
        candidate = self.config.model_copy(deep=True)
        target = candidate.drafts[draft.receipt_draft_id]
        next_number = max([line.receipt_line_number for line in target.lines], default=0) + 1
        line = _line_model(
            receipt_line_number=next_number,
            po_line_number=number,
            line_status=status,
            ordered_isbn13=ordered_line.isbn13,
            received_isbn13=received_isbn13,
            received_edition_number=received_edition_number,
            quantity=copies,
            short_quantity=shortage,
            condition_code=condition_code,
            discrepancy_reason_code=discrepancy_reason_code,
            line_note=line_note,
            recorded_at=self._now_iso(),
        )
        self._validate_line(line, ordered_line)
        recorded = self._recorded_for(target.lines, number) + _contribution(line)
        if recorded > ordered_line.quantity_ordered:
            raise Refusal(
                "LINE_TOTAL_EXCEEDS_ORDERED",
                "PO line {} would total {} against {} ordered; record no more than the order permits.".format(
                    number, recorded, ordered_line.quantity_ordered
                ),
                "quantity",
            )
        target.lines.append(line)
        target.updated_at = self._now_iso()
        self.config = candidate
        self._append_event(
            "LINE_ADDED",
            receipt_draft_id=draft.receipt_draft_id,
            after={"receipt_line_number": next_number, "po_line_number": number, "line_status": status},
        )
        stored = self.config.drafts[draft.receipt_draft_id]
        return {
            "line": stored.lines[-1].model_dump(),
            "po_line_totals": _draft_totals(stored.lines, ordered_map),
        }

    @tool
    def update_receipt_line(
        self,
        receipt_draft_id: str,
        receipt_line_number: int,
        po_line_number: Optional[int] = None,
        line_status: Optional[Literal["ACCEPTED", "SHORT", "SUBSTITUTED", "DAMAGED"]] = None,
        quantity: Optional[int] = None,
        short_quantity: Optional[int] = None,
        received_isbn13: Optional[str] = None,
        received_edition_number: Optional[int] = None,
        condition_code: Optional[Literal["NEW", "USED-GOOD", "USED-FAIR", "DAMAGED"]] = None,
        discrepancy_reason_code: Optional[
            Literal[
                "SHORT-SHIPPED",
                "WRONG-EDITION-SUPPLIED",
                "WRONG-ISBN",
                "DAMAGED-IN-TRANSIT",
                "DAMAGED-IN-CARTON",
                "PACKING-SLIP-MISMATCH",
                "NOT-ON-ORDER",
            ]
        ] = None,
        line_note: Optional[str] = None,
    ) -> dict:
        """Correct one line on an unsent draft, re-applying the same coherence and total rules.

        Changing line_status clears the fields the new outcome forbids; an empty string supplied for
        received_isbn13, condition_code, discrepancy_reason_code or line_note clears that field.

        Args:
            receipt_draft_id: Draft holding the line.
            receipt_line_number: Line position within the draft, from add_receipt_line.
            po_line_number: Replacement purchase order line within the same mirrored order.
            line_status: Replacement outcome: ACCEPTED, SHORT, SUBSTITUTED or DAMAGED.
            quantity: Replacement whole-copy quantity for this outcome.
            short_quantity: Replacement shortfall, above 0 only on a SHORT line.
            received_isbn13: Replacement scanned ISBN-13.
            received_edition_number: Replacement observed edition number.
            condition_code: Replacement condition: NEW, USED-GOOD, USED-FAIR or DAMAGED.
            discrepancy_reason_code: Replacement reason code from the local discrepancy set.
            line_note: Replacement remark on the outcome.

        Returns:
            The corrected line and the draft's per-PO-line running totals; the draft is unchanged
            when the resulting line or PO-line total is refused.
        """
        draft = self._draft(receipt_draft_id)
        order = self._po(draft.po_reference)
        position = _require_int(receipt_line_number, "receipt_line_number")
        candidate = self.config.model_copy(deep=True)
        target = candidate.drafts[draft.receipt_draft_id]
        existing = next((line for line in target.lines if line.receipt_line_number == position), None)
        if existing is None:
            raise Refusal(
                "LINE_NOT_FOUND",
                "Draft {} has no live line {}.".format(draft.receipt_draft_id, position),
                "receipt_line_number",
            )
        ordered_map = self._ordered_lines(order, draft.po_revision_mirrored)
        clears: List[str] = []
        if received_isbn13 == "":
            received_isbn13 = None
            clears.append("received_isbn13")
        if condition_code == "":
            condition_code = None
            clears.append("condition_code")
        if discrepancy_reason_code == "":
            discrepancy_reason_code = None
            clears.append("discrepancy_reason_code")
        if line_note == "":
            line_note = None
            clears.append("line_note")
        values = existing.model_dump()
        before = dict(values)
        supplied = {
            "po_line_number": po_line_number,
            "line_status": line_status,
            "quantity": quantity,
            "short_quantity": short_quantity,
            "received_isbn13": received_isbn13,
            "received_edition_number": received_edition_number,
            "condition_code": condition_code,
            "discrepancy_reason_code": discrepancy_reason_code,
            "line_note": line_note,
        }
        changed = [field for field, value in supplied.items() if value is not None]
        changed.extend(field for field in clears if field not in changed)
        if not changed:
            raise Refusal(
                "NO_CHANGES",
                "Supply at least one replacement value for draft line {}.".format(position),
                "receipt_line_number",
            )
        for field in changed:
            values[field] = supplied[field]
        if "line_status" in changed:
            if values["line_status"] == "SHORT":
                if "quantity" not in changed:
                    values["quantity"] = 0
                for field in ("received_isbn13", "received_edition_number", "condition_code"):
                    if field not in changed:
                        values[field] = None
            else:
                if "short_quantity" not in changed:
                    values["short_quantity"] = 0
                if "discrepancy_reason_code" not in changed:
                    values["discrepancy_reason_code"] = None
        for field in (
            "quantity",
            "short_quantity",
            "received_isbn13",
            "received_edition_number",
            "condition_code",
            "discrepancy_reason_code",
            "line_note",
        ):
            if field not in changed and values.get(field) != before.get(field):
                changed.append(field)
        number = values["po_line_number"]
        if isinstance(number, bool) or not isinstance(number, int):
            raise Refusal("INVALID_ARGUMENT", "po_line_number must be an integer.", "po_line_number")
        ordered_line = ordered_map.get(number)
        if ordered_line is None:
            raise Refusal(
                "UNKNOWN_PO_LINE",
                "PO line {} is not on mirrored purchase order {} at revision {}.".format(
                    number, order.po_reference, draft.po_revision_mirrored
                ),
                "po_line_number",
            )
        if "line_status" in changed:
            _pick(values["line_status"], LINE_STATUSES, "line_status", "INVALID_LINE_STATUS")
        if "condition_code" in changed and values.get("condition_code") is not None:
            _pick(values["condition_code"], CONDITION_CODES, "condition_code", "INVALID_CONDITION_CODE")
        if "discrepancy_reason_code" in changed and values.get("discrepancy_reason_code") is not None:
            _pick(
                values["discrepancy_reason_code"],
                DISCREPANCY_REASONS,
                "discrepancy_reason_code",
                "INVALID_REASON_CODE",
            )
        values["ordered_isbn13"] = ordered_line.isbn13
        for field in ("quantity", "short_quantity", "received_edition_number"):
            if field in changed and values.get(field) is not None:
                _require_int(values[field], field)
        if values.get("received_isbn13") is not None:
            _require_str(values["received_isbn13"], "received_isbn13")
        line = _line_model(**values)
        self._validate_line(line, ordered_line)
        recorded = self._recorded_for(target.lines, number, skip=position) + _contribution(line)
        if recorded > ordered_line.quantity_ordered:
            raise Refusal(
                "LINE_TOTAL_EXCEEDS_ORDERED",
                "PO line {} would total {} against {} ordered.".format(number, recorded, ordered_line.quantity_ordered),
                "quantity",
            )
        target.lines = [line if item.receipt_line_number == position else item for item in target.lines]
        target.updated_at = self._now_iso()
        self.config = candidate
        after = {field: line.model_dump()[field] for field in changed}
        self._append_event(
            "LINE_UPDATED",
            receipt_draft_id=draft.receipt_draft_id,
            before={field: before[field] for field in changed},
            after=after,
        )
        stored = self.config.drafts[draft.receipt_draft_id]
        current = next(item for item in stored.lines if item.receipt_line_number == position)
        return {
            "line": current.model_dump(),
            "po_line_totals": _draft_totals(stored.lines, ordered_map),
        }

    @tool
    def remove_receipt_line(self, receipt_draft_id: str, receipt_line_number: int) -> dict:
        """Drop a line that should never have been keyed on an unsent draft.

        Args:
            receipt_draft_id: Draft holding the line.
            receipt_line_number: Line position within the draft to drop.

        Returns:
            The removed line and the draft's remaining per-PO-line totals; the freed quantity can be
            keyed again and no receipt reference is affected.
        """
        draft = self._draft(receipt_draft_id)
        order = self._po(draft.po_reference)
        position = _require_int(receipt_line_number, "receipt_line_number")
        candidate = self.config.model_copy(deep=True)
        target = candidate.drafts[draft.receipt_draft_id]
        existing = next((line for line in target.lines if line.receipt_line_number == position), None)
        if existing is None:
            raise Refusal(
                "LINE_NOT_FOUND",
                "Draft {} has no live line {}.".format(draft.receipt_draft_id, position),
                "receipt_line_number",
            )
        removed = existing.model_dump()
        target.lines = [line for line in target.lines if line.receipt_line_number != position]
        target.updated_at = self._now_iso()
        self.config = candidate
        self._append_event(
            "LINE_REMOVED",
            receipt_draft_id=draft.receipt_draft_id,
            before={
                "receipt_line_number": position,
                "po_line_number": removed["po_line_number"],
                "line_status": removed["line_status"],
                "quantity": removed["quantity"],
                "short_quantity": removed["short_quantity"],
            },
        )
        stored = self.config.drafts[draft.receipt_draft_id]
        return {
            "removed_line": removed,
            "po_line_totals": _draft_totals(stored.lines, self._ordered_lines(order, draft.po_revision_mirrored)),
        }

    @tool
    def discard_delivery_receipt_draft(
        self,
        receipt_draft_id: str,
        reason_code: Literal[
            "MIS-KEYED-QUANTITY",
            "WRONG-PO",
            "WRONG-PO-LINE",
            "DUPLICATE-OUTCOME",
            "WRONG-RECEIVED-DATE",
        ],
        note: Optional[str] = None,
    ) -> dict:
        """Abandon an unsent draft so no receipt reference is consumed and no peer ever saw it.

        Args:
            receipt_draft_id: Draft to abandon.
            reason_code: Why the draft is abandoned: MIS-KEYED-QUANTITY, WRONG-PO, WRONG-PO-LINE,
                DUPLICATE-OUTCOME or WRONG-RECEIVED-DATE.
            note: Optional explanation recorded on the DRAFT_DISCARDED event.

        Returns:
            A summary with discarded true, the reason, the discard instant, the purchase order, the
            line count and receipt_reference null; the next publish takes the next reference.
        """
        draft = self._draft(receipt_draft_id)
        reason = _pick(reason_code, DISCARD_REASONS, "reason_code", "INVALID_REASON_CODE")
        if note is not None:
            _require_str(note, "note")
        candidate = self.config.model_copy(deep=True)
        target = candidate.drafts.pop(draft.receipt_draft_id)
        self.config = candidate
        self._append_event(
            "DRAFT_DISCARDED",
            receipt_draft_id=draft.receipt_draft_id,
            reason_code=reason,
            before={"po_reference": target.po_reference, "line_count": len(target.lines)},
            note=note,
        )
        return {
            "receipt_draft_id": draft.receipt_draft_id,
            "discarded": True,
            "reason_code": reason,
            "discarded_at": self._now_iso(),
            "po_reference": target.po_reference,
            "line_count": len(target.lines),
            "receipt_reference": None,
        }

    # ---------------------------------------------------------------- publish
    @tool
    def publish_delivery_receipt(self, receipt_draft_id: str) -> dict:
        """Freeze the draft, mint the citable receipt reference and expose the postable line facts.

        Every purchase order line must be fully accounted for: ACCEPTED, SUBSTITUTED and DAMAGED
        quantities plus SHORT short_quantity equal quantity_ordered, and the mirror revision bound
        at draft start must still be current. A line already recorded on a live published receipt is
        refused, so the same truck cannot be posted twice.

        Args:
            receipt_draft_id: Unsent draft to publish.

        Returns:
            The published receipt at revision 1 with standing PUBLISHED, its reference, header,
            lines and postable_facts per purchase order line; BuyerDesk cites the reference and
            StockRoom posts the ACCEPTED quantities.
        """
        draft = self._draft(receipt_draft_id)
        order = self._po(draft.po_reference)
        if order.revision != draft.po_revision_mirrored:
            raise Refusal(
                "PO_MIRROR_ADVANCED",
                "{} was mirrored at revision {} when the draft was opened but is now revision {}; "
                "re-key the draft against the current mirror.".format(
                    order.po_reference, draft.po_revision_mirrored, order.revision
                ),
                "receipt_draft_id",
            )
        if not draft.lines:
            raise Refusal(
                "NO_RECEIPT_LINES",
                "Draft {} holds no lines; record the truck's contents before publishing.".format(draft.receipt_draft_id),
                "receipt_draft_id",
            )
        if datetime.fromisoformat(draft.received_at) > self._now():
            raise Refusal(
                "FUTURE_RECEIVED_AT",
                "received_at {} is later than the desk's current time {}.".format(draft.received_at, self._now_iso()),
                "received_at",
            )
        ordered_map = self._ordered_lines(order, draft.po_revision_mirrored)
        for line in draft.lines:
            ordered_line = ordered_map.get(line.po_line_number)
            if ordered_line is None:
                raise Refusal(
                    "UNKNOWN_PO_LINE",
                    "Receipt line {} refers to PO line {}, which is not on {} at revision {}.".format(
                        line.receipt_line_number, line.po_line_number, order.po_reference, draft.po_revision_mirrored
                    ),
                    "po_line_number",
                )
            self._validate_line(line.model_copy(deep=True), ordered_line)
        for number in sorted(ordered_map):
            ordered_line = ordered_map[number]
            recorded = self._recorded_for(draft.lines, number)
            if recorded != ordered_line.quantity_ordered:
                raise Refusal(
                    "PO_LINE_NOT_BALANCED",
                    "PO line {} totals {} against {} ordered; {} copies are unaccounted for.".format(
                        number, recorded, ordered_line.quantity_ordered, ordered_line.quantity_ordered - recorded
                    ),
                    "receipt_draft_id",
                )
        already_received, _already_references = self._received_map(order.po_reference)
        for number in sorted(ordered_map):
            ordered_line = ordered_map[number]
            prior = already_received.get(number, 0)
            recorded = self._recorded_for(draft.lines, number)
            if prior + recorded > ordered_line.quantity_ordered:
                raise Refusal(
                    "PO_LINE_ALREADY_RECEIVED",
                    "PO line {} already carries {} recorded copies on live published receipts against {} "
                    "ordered, and this delivery would add {} more; correct or void the earlier receipt "
                    "instead of recording the same truck twice.".format(
                        number, prior, ordered_line.quantity_ordered, recorded
                    ),
                    "receipt_draft_id",
                )
        candidate = self.config.model_copy(deep=True)
        target = candidate.drafts.pop(draft.receipt_draft_id)
        reference = self._mint_receipt_reference(candidate, order.term_code)
        receipt = DeliveryReceipt(
            receipt_reference=reference,
            revision=1,
            standing="PUBLISHED",
            po_reference=order.po_reference,
            po_revision_mirrored=draft.po_revision_mirrored,
            supplier_code=order.supplier_code,
            term_code=order.term_code,
            received_at=target.received_at,
            dock_door=target.dock_door,
            carrier_name=target.carrier_name,
            carrier_tracking_number=target.carrier_tracking_number,
            asn_reference=target.asn_reference,
            packing_slip_number=target.packing_slip_number,
            carton_count=target.carton_count,
            received_by=ACTOR,
            published_at=self._now_iso(),
            note=target.note,
            lines=target.lines,
        )
        candidate.receipts[reference] = receipt
        self.config = candidate
        self._append_event(
            "PUBLISHED",
            receipt_reference=reference,
            receipt_draft_id=target.receipt_draft_id,
            revision=1,
            after={"po_reference": order.po_reference, "po_revision_mirrored": draft.po_revision_mirrored},
        )
        return self._receipt_out(self.config.receipts[reference], order)

    # ------------------------------------------------------------ corrections
    @tool
    def correct_delivery_receipt_header(
        self,
        receipt_reference: str,
        reason_code: Literal["WRONG-RECEIVED-DATE", "PACKING-SLIP-MISMATCH", "MIS-KEYED-QUANTITY"],
        received_at: Optional[str] = None,
        carrier_name: Optional[str] = None,
        carrier_tracking_number: Optional[str] = None,
        asn_reference: Optional[str] = None,
        packing_slip_number: Optional[str] = None,
        carton_count: Optional[int] = None,
        dock_door: Optional[Literal["DOCK-1", "DOCK-2"]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Repair header facts on a published receipt without changing its receipt reference.

        Only the supplied fields change; the receipt reference, published_at, po_reference and
        po_revision_mirrored never change.

        Args:
            receipt_reference: Published receipt reference, e.g. DR-FA26-0001.
            reason_code: Why the header is corrected: WRONG-RECEIVED-DATE, PACKING-SLIP-MISMATCH or
                MIS-KEYED-QUANTITY.
            received_at: Corrected dock instant, ISO 8601 with offset, not later than the desk's now.
            carrier_name: Corrected carrier name.
            carrier_tracking_number: Corrected tracking number.
            asn_reference: Corrected advance-shipment identification.
            packing_slip_number: Corrected packing slip number.
            carton_count: Corrected carton count, at least 1.
            dock_door: Corrected door: DOCK-1 or DOCK-2.
            note: Explanation recorded on the HEADER_CORRECTED event.

        Returns:
            The whole receipt at its incremented revision with standing CORRECTED, its lines and
            postable_facts; a voided receipt is refused and stays readable.
        """
        receipt = self._receipt(receipt_reference)
        if receipt.standing == "VOIDED":
            raise Refusal(
                "RECEIPT_VOIDED",
                "{} was voided on {} and cannot be corrected.".format(receipt.receipt_reference, receipt.voided_at),
                "receipt_reference",
            )
        reason = _pick(reason_code, HEADER_CORRECTION_REASONS, "reason_code", "INVALID_REASON_CODE")
        changes: Dict[str, Union[str, int, None]] = {}
        if received_at is not None:
            parsed = _parse_instant(received_at, "received_at")
            if parsed > self._now():
                raise Refusal(
                    "FUTURE_RECEIVED_AT",
                    "received_at {} is later than the desk's current time {}.".format(received_at, self._now_iso()),
                    "received_at",
                )
            changes["received_at"] = parsed.isoformat()
        if dock_door is not None:
            changes["dock_door"] = _pick(dock_door, DOCK_DOORS, "dock_door", "INVALID_DOCK_DOOR")
        if carton_count is not None:
            count = _require_int(carton_count, "carton_count")
            if count < 1:
                raise Refusal("INVALID_CARTON_COUNT", "carton_count must be at least 1.", "carton_count")
            changes["carton_count"] = count
        for field, value in (
            ("carrier_name", carrier_name),
            ("carrier_tracking_number", carrier_tracking_number),
            ("asn_reference", asn_reference),
            ("packing_slip_number", packing_slip_number),
        ):
            if value is not None:
                changes[field] = _require_str(value, field)
        if note is not None:
            _require_str(note, "note")
        if not changes:
            raise Refusal(
                "NO_CHANGES",
                "Supply at least one header fact to correct on {}.".format(receipt.receipt_reference),
                "receipt_reference",
            )
        candidate = self.config.model_copy(deep=True)
        target = candidate.receipts[receipt.receipt_reference]
        before: Dict[str, Union[str, int, None]] = {}
        for field, value in changes.items():
            before[field] = getattr(target, field)
            setattr(target, field, value)
        target.revision += 1
        target.standing = "CORRECTED"
        self.config = candidate
        self._append_event(
            "HEADER_CORRECTED",
            receipt_reference=target.receipt_reference,
            revision=target.revision,
            reason_code=reason,
            before=before,
            after=changes,
            note=note,
        )
        stored = self.config.receipts[receipt.receipt_reference]
        return self._receipt_out(stored, self._po(stored.po_reference))

    @tool
    def correct_receipt_line(
        self,
        receipt_reference: str,
        receipt_line_number: int,
        reason_code: Literal[
            "MIS-KEYED-QUANTITY",
            "MIS-SCANNED-ISBN",
            "WRONG-CONDITION",
            "WRONG-PO-LINE",
            "DUPLICATE-OUTCOME",
        ],
        po_line_number: Optional[int] = None,
        line_status: Optional[Literal["ACCEPTED", "SHORT", "SUBSTITUTED", "DAMAGED"]] = None,
        quantity: Optional[int] = None,
        short_quantity: Optional[int] = None,
        received_isbn13: Optional[str] = None,
        received_edition_number: Optional[int] = None,
        condition_code: Optional[Literal["NEW", "USED-GOOD", "USED-FAIR", "DAMAGED"]] = None,
        discrepancy_reason_code: Optional[
            Literal[
                "SHORT-SHIPPED",
                "WRONG-EDITION-SUPPLIED",
                "WRONG-ISBN",
                "DAMAGED-IN-TRANSIT",
                "DAMAGED-IN-CARTON",
                "PACKING-SLIP-MISMATCH",
                "NOT-ON-ORDER",
            ]
        ] = None,
        line_note: Optional[str] = None,
    ) -> dict:
        """Repair one published line, keeping the receipt reference and preserving the prior values.

        Changing line_status clears the fields the new outcome forbids; an empty string supplied for
        received_isbn13, condition_code, discrepancy_reason_code or line_note clears that field.

        The complete resulting line must satisfy the same coherence rules as add_receipt_line and
        must not push its purchase order line above quantity_ordered; unlike publish, the receipt
        need not end balanced and reports any unaccounted quantity.

        Args:
            receipt_reference: Published receipt reference.
            receipt_line_number: Line position within the receipt.
            reason_code: Why the line is corrected: MIS-KEYED-QUANTITY, MIS-SCANNED-ISBN,
                WRONG-CONDITION, WRONG-PO-LINE or DUPLICATE-OUTCOME.
            po_line_number: Corrected purchase order line number within the same mirrored order.
            line_status: Corrected outcome: ACCEPTED, SHORT, SUBSTITUTED or DAMAGED.
            quantity: Corrected whole-copy quantity for this outcome.
            short_quantity: Corrected shortfall, above 0 only on a SHORT line.
            received_isbn13: Corrected scanned ISBN-13.
            received_edition_number: Corrected observed edition number.
            condition_code: Corrected condition: NEW, USED-GOOD, USED-FAIR or DAMAGED.
            discrepancy_reason_code: Corrected discrepancy reason from the local set.
            line_note: Corrected remark on the outcome.

        Returns:
            The receipt reference and incremented revision with standing CORRECTED, the corrected
            line carrying its correction_trail, and postable_facts with balance per PO line.
        """
        receipt = self._receipt(receipt_reference)
        if receipt.standing == "VOIDED":
            raise Refusal(
                "RECEIPT_VOIDED",
                "{} was voided on {} and cannot be corrected.".format(receipt.receipt_reference, receipt.voided_at),
                "receipt_reference",
            )
        position = _require_int(receipt_line_number, "receipt_line_number")
        reason = _pick(reason_code, LINE_CORRECTION_REASONS, "reason_code", "INVALID_REASON_CODE")
        candidate = self.config.model_copy(deep=True)
        target = candidate.receipts[receipt.receipt_reference]
        existing = next((line for line in target.lines if line.receipt_line_number == position), None)
        if existing is None:
            raise Refusal(
                "LINE_NOT_FOUND",
                "Receipt {} has no line {}.".format(receipt.receipt_reference, position),
                "receipt_line_number",
            )
        if existing.voided:
            raise Refusal(
                "LINE_VOIDED",
                "Receipt line {} was voided on {} and cannot be corrected.".format(position, existing.voided_at),
                "receipt_line_number",
            )
        order = self._po(receipt.po_reference)
        ordered_map = self._ordered_lines(order, receipt.po_revision_mirrored)
        clears: List[str] = []
        if received_isbn13 == "":
            received_isbn13 = None
            clears.append("received_isbn13")
        if condition_code == "":
            condition_code = None
            clears.append("condition_code")
        if discrepancy_reason_code == "":
            discrepancy_reason_code = None
            clears.append("discrepancy_reason_code")
        if line_note == "":
            line_note = None
            clears.append("line_note")
        values = existing.model_dump()
        before = dict(values)
        supplied = {
            "po_line_number": po_line_number,
            "line_status": line_status,
            "quantity": quantity,
            "short_quantity": short_quantity,
            "received_isbn13": received_isbn13,
            "received_edition_number": received_edition_number,
            "condition_code": condition_code,
            "discrepancy_reason_code": discrepancy_reason_code,
            "line_note": line_note,
        }
        changed = [field for field, value in supplied.items() if value is not None]
        changed.extend(field for field in clears if field not in changed)
        if not changed:
            raise Refusal(
                "NO_CHANGES",
                "Supply at least one replacement value for receipt line {}.".format(position),
                "receipt_line_number",
            )
        for field in changed:
            values[field] = supplied[field]
        if "line_status" in changed:
            if values["line_status"] == "SHORT":
                if "quantity" not in changed:
                    values["quantity"] = 0
                for field in ("received_isbn13", "received_edition_number", "condition_code"):
                    if field not in changed:
                        values[field] = None
            else:
                if "short_quantity" not in changed:
                    values["short_quantity"] = 0
                if "discrepancy_reason_code" not in changed:
                    values["discrepancy_reason_code"] = None
        for field in (
            "quantity",
            "short_quantity",
            "received_isbn13",
            "received_edition_number",
            "condition_code",
            "discrepancy_reason_code",
            "line_note",
        ):
            if field not in changed and values.get(field) != before.get(field):
                changed.append(field)
        number = values["po_line_number"]
        if isinstance(number, bool) or not isinstance(number, int):
            raise Refusal("INVALID_ARGUMENT", "po_line_number must be an integer.", "po_line_number")
        ordered_line = ordered_map.get(number)
        if ordered_line is None:
            raise Refusal(
                "UNKNOWN_PO_LINE",
                "PO line {} is not on {} at revision {}.".format(number, order.po_reference, receipt.po_revision_mirrored),
                "po_line_number",
            )
        if "line_status" in changed:
            _pick(values["line_status"], LINE_STATUSES, "line_status", "INVALID_LINE_STATUS")
        if "condition_code" in changed and values.get("condition_code") is not None:
            _pick(values["condition_code"], CONDITION_CODES, "condition_code", "INVALID_CONDITION_CODE")
        if "discrepancy_reason_code" in changed and values.get("discrepancy_reason_code") is not None:
            _pick(
                values["discrepancy_reason_code"],
                DISCREPANCY_REASONS,
                "discrepancy_reason_code",
                "INVALID_REASON_CODE",
            )
        values["ordered_isbn13"] = ordered_line.isbn13
        for field in ("quantity", "short_quantity", "received_edition_number"):
            if field in changed and values.get(field) is not None:
                _require_int(values[field], field)
        if values.get("received_isbn13") is not None:
            _require_str(values["received_isbn13"], "received_isbn13")
        line = _line_model(**values)
        self._validate_line(line, ordered_line)
        recorded = self._recorded_for(target.lines, number, skip=position) + _contribution(line)
        if recorded > ordered_line.quantity_ordered:
            raise Refusal(
                "LINE_TOTAL_EXCEEDS_ORDERED",
                "PO line {} would total {} against {} ordered.".format(number, recorded, ordered_line.quantity_ordered),
                "quantity",
            )
        new_revision = target.revision + 1
        entry = CorrectionEntry(
            revision=new_revision,
            corrected_at=self._now_iso(),
            reason_code=reason,
            before={field: before[field] for field in changed},
            after={field: line.model_dump()[field] for field in changed},
        )
        line.correction_trail = list(line.correction_trail) + [entry]
        target.lines = [line if item.receipt_line_number == position else item for item in target.lines]
        target.revision = new_revision
        target.standing = "CORRECTED"
        self.config = candidate
        self._append_event(
            "LINE_CORRECTED",
            receipt_reference=target.receipt_reference,
            revision=new_revision,
            reason_code=reason,
            before=entry.before,
            after=entry.after,
            note=line_note,
        )
        stored = self.config.receipts[receipt.receipt_reference]
        current = next(item for item in stored.lines if item.receipt_line_number == position)
        facts = _postable_facts(stored.lines, ordered_map)
        return {
            "receipt_reference": stored.receipt_reference,
            "revision": stored.revision,
            "standing": stored.standing,
            "line": current.model_dump(),
            "postable_facts": facts,
        }

    @tool
    def void_receipt_line(
        self,
        receipt_reference: str,
        receipt_line_number: int,
        reason_code: Literal["WRONG-PO-LINE", "DUPLICATE-OUTCOME", "MIS-KEYED-QUANTITY"],
        note: Optional[str] = None,
    ) -> dict:
        """Retire a published line that never belonged on the receipt while keeping it readable.

        The line keeps every value and its correction trail but stops contributing quantity, so the
        receipt may report recorded_total below quantity_ordered rather than hiding the shortfall.

        Args:
            receipt_reference: Published receipt reference.
            receipt_line_number: Live line position to retire.
            reason_code: Why the line is retired: WRONG-PO-LINE, DUPLICATE-OUTCOME or
                MIS-KEYED-QUANTITY.
            note: Explanation recorded on the LINE_VOIDED event.

        Returns:
            The receipt reference and incremented revision with standing CORRECTED, the voided line
            and postable_facts; a voided line cannot be revived.
        """
        receipt = self._receipt(receipt_reference)
        if receipt.standing == "VOIDED":
            raise Refusal(
                "RECEIPT_VOIDED",
                "{} was voided on {} and cannot be corrected.".format(receipt.receipt_reference, receipt.voided_at),
                "receipt_reference",
            )
        position = _require_int(receipt_line_number, "receipt_line_number")
        reason = _pick(reason_code, LINE_VOID_REASONS, "reason_code", "INVALID_REASON_CODE")
        if note is not None:
            _require_str(note, "note")
        candidate = self.config.model_copy(deep=True)
        target = candidate.receipts[receipt.receipt_reference]
        existing = next((line for line in target.lines if line.receipt_line_number == position), None)
        if existing is None:
            raise Refusal(
                "LINE_NOT_FOUND",
                "Receipt {} has no line {}.".format(receipt.receipt_reference, position),
                "receipt_line_number",
            )
        if existing.voided:
            raise Refusal(
                "LINE_ALREADY_VOIDED",
                "Receipt line {} is already voided.".format(position),
                "receipt_line_number",
            )
        existing.voided = True
        existing.voided_at = self._now_iso()
        existing.void_reason_code = reason
        target.revision += 1
        target.standing = "CORRECTED"
        self.config = candidate
        self._append_event(
            "LINE_VOIDED",
            receipt_reference=target.receipt_reference,
            revision=target.revision,
            reason_code=reason,
            before={
                "receipt_line_number": position,
                "po_line_number": existing.po_line_number,
                "line_status": existing.line_status,
                "quantity": existing.quantity,
                "short_quantity": existing.short_quantity,
            },
            note=note,
        )
        stored = self.config.receipts[receipt.receipt_reference]
        voided = next(item for item in stored.lines if item.receipt_line_number == position)
        facts = _postable_facts(stored.lines, self._ordered_lines(self._po(stored.po_reference), stored.po_revision_mirrored))
        return {
            "receipt_reference": stored.receipt_reference,
            "revision": stored.revision,
            "standing": stored.standing,
            "voided_line": voided.model_dump(),
            "postable_facts": facts,
        }

    @tool
    def void_delivery_receipt(
        self,
        receipt_reference: str,
        reason_code: Literal["DUPLICATE-RECEIPT", "WRONG-PO", "WRONG-SUPPLIER", "MIS-KEYED-QUANTITY"],
        note: Optional[str] = None,
    ) -> dict:
        """Retire a whole published receipt that was recorded against the wrong order or twice.

        VOIDED is terminal: the receipt and every line stay readable, it stops contributing to
        received_to_date, and its reference is never reused. A replacement is a fresh draft.

        Args:
            receipt_reference: Published receipt reference to retire.
            reason_code: Why the receipt is voided: DUPLICATE-RECEIPT, WRONG-PO, WRONG-SUPPLIER or
                MIS-KEYED-QUANTITY.
            note: Explanation recorded on the RECEIPT_VOIDED event and shown on later reads.

        Returns:
            The voided receipt with standing VOIDED, its voided_at, void_reason_code and incremented
            revision, its lines and postable_facts; peers must re-read before relying on it.
        """
        receipt = self._receipt(receipt_reference)
        if receipt.standing == "VOIDED":
            raise Refusal(
                "RECEIPT_ALREADY_VOIDED",
                "{} is already voided.".format(receipt.receipt_reference),
                "receipt_reference",
            )
        reason = _pick(reason_code, RECEIPT_VOID_REASONS, "reason_code", "INVALID_REASON_CODE")
        if note is not None:
            _require_str(note, "note")
        candidate = self.config.model_copy(deep=True)
        target = candidate.receipts[receipt.receipt_reference]
        target.standing = "VOIDED"
        target.voided_at = self._now_iso()
        target.void_reason_code = reason
        if note is not None:
            target.note = note
        target.revision += 1
        self.config = candidate
        self._append_event(
            "RECEIPT_VOIDED",
            receipt_reference=target.receipt_reference,
            revision=target.revision,
            reason_code=reason,
            note=note,
        )
        stored = self.config.receipts[receipt.receipt_reference]
        return self._receipt_out(stored, self._po(stored.po_reference))

    # ------------------------------------------------------------- read paths
    @tool
    def get_delivery_receipt(
        self,
        receipt_reference: Optional[str] = None,
        receipt_draft_id: Optional[str] = None,
    ) -> dict:
        """Read one published receipt or one unsent draft in full, including its audit trail.

        Args:
            receipt_reference: Published receipt reference, e.g. DR-FA26-0001.
            receipt_draft_id: Unsent draft identifier, e.g. DRF-0001. Supply exactly one identifier.

        Returns:
            For a receipt: header, standing, revision, every line including voided ones with
            correction trails, postable_facts and its events. For a draft: the header with standing
            DRAFT, receipt_reference null, its lines and per-PO-line running totals.
        """
        if receipt_reference is not None and receipt_draft_id is not None:
            raise Refusal(
                "AMBIGUOUS_IDENTIFIER",
                "Supply either receipt_reference or receipt_draft_id, not both.",
                "receipt_reference",
            )
        if receipt_reference is None and receipt_draft_id is None:
            raise Refusal(
                "MISSING_IDENTIFIER",
                "Supply a receipt_reference or a receipt_draft_id to read.",
                "receipt_reference",
            )
        if receipt_draft_id is not None:
            draft = self._draft(receipt_draft_id)
            order = self._po(draft.po_reference)
            ordered_map = self._ordered_lines(order, draft.po_revision_mirrored)
            payload = self._draft_out(draft)
            payload["standing"] = "DRAFT"
            payload["receipt_reference"] = None
            payload["po_line_totals"] = _draft_totals(draft.lines, ordered_map)
            return payload
        reference = _require_str(receipt_reference, "receipt_reference")
        receipt = self.config.receipts.get(reference)
        if receipt is None:
            if reference in self.config.drafts:
                raise Refusal(
                    "NOT_A_RECEIPT",
                    "{} is an unsent draft; read it with receipt_draft_id.".format(reference),
                    "receipt_reference",
                )
            raise Refusal(
                "RECEIPT_NOT_FOUND",
                "No receipt or draft matches {}.".format(reference),
                "receipt_reference",
            )
        order = self._po(receipt.po_reference)
        payload = self._receipt_out(receipt, order)
        payload["events"] = [
            event.model_dump()
            for event in sorted(self.config.events, key=lambda item: item.event_id)
            if event.receipt_reference == receipt.receipt_reference
        ]
        return payload

    @tool
    def list_delivery_receipts(
        self,
        po_reference: Optional[str] = None,
        supplier_code: Optional[str] = None,
        term_code: Optional[str] = None,
        isbn13: Optional[str] = None,
        standing: Optional[Literal["DRAFT", "PUBLISHED", "CORRECTED", "VOIDED"]] = None,
        has_discrepancy: Optional[bool] = None,
        received_from: Optional[str] = None,
        received_to: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict:
        """Find published receipts and unsent drafts by order, supplier, term, ISBN, standing or date.

        Args:
            po_reference: Restrict to one purchase order.
            supplier_code: Restrict to one wholesaler code.
            term_code: Restrict to one term, e.g. FA26.
            isbn13: Restrict to receipts whose ordered or received ISBN-13 equals this value.
            standing: DRAFT, PUBLISHED, CORRECTED or VOIDED.
            has_discrepancy: true keeps records carrying a short, substitution, damage or unaccounted
                quantity; false keeps the rest.
            received_from: Inclusive lower bound on the America/New_York received date, YYYY-MM-DD.
            received_to: Inclusive upper bound on the America/New_York received date, YYYY-MM-DD.
            limit: Page size, 1 to 100.
            offset: Number of matching records to skip.

        Returns:
            Rows ordered by received_at with drafts after published receipts, each with header
            essentials, line_count, has_discrepancy, discrepancy_counts and postable_facts, plus
            total_count, limit and offset.
        """
        size = _require_int(limit, "limit")
        if size < 1 or size > 100:
            raise Refusal("INVALID_PAGINATION", "limit must be between 1 and 100.", "limit")
        skip = _require_int(offset, "offset")
        if skip < 0:
            raise Refusal("INVALID_PAGINATION", "offset must be 0 or more.", "offset")
        wanted_standing = None
        if standing is not None:
            wanted_standing = _pick(standing, STANDINGS, "standing", "INVALID_STANDING")
        lower = _check_date(received_from, "received_from") if received_from is not None else None
        upper = _check_date(received_to, "received_to") if received_to is not None else None
        if lower is not None and upper is not None and upper < lower:
            raise Refusal("INVALID_DATE_RANGE", "received_to must not be earlier than received_from.", "received_to")
        wanted_isbn = _thirteen_digits(isbn13, "isbn13") if isbn13 is not None else None
        rows: List[dict] = []
        for reference in sorted(self.config.receipts):
            receipt = self.config.receipts[reference]
            order = self._po(receipt.po_reference)
            facts = _postable_facts(receipt.lines, self._ordered_lines(order, receipt.po_revision_mirrored))
            row = {
                "receipt_reference": receipt.receipt_reference,
                "receipt_draft_id": None,
                "revision": receipt.revision,
                "standing": receipt.standing,
                "po_reference": receipt.po_reference,
                "supplier_code": receipt.supplier_code,
                "term_code": receipt.term_code,
                "received_at": receipt.received_at,
                "received_at_local": _local_display(receipt.received_at),
                "line_count": len(receipt.lines),
                "has_discrepancy": _has_discrepancy(facts),
                "discrepancy_counts": _discrepancy_counts(receipt.lines),
                "postable_facts": facts,
            }
            rows.append(row)
        for draft_id in sorted(self.config.drafts):
            draft = self.config.drafts[draft_id]
            order = self._po(draft.po_reference)
            facts = _postable_facts(draft.lines, self._ordered_lines(order, draft.po_revision_mirrored))
            rows.append(
                {
                    "receipt_reference": None,
                    "receipt_draft_id": draft.receipt_draft_id,
                    "revision": None,
                    "standing": "DRAFT",
                    "po_reference": draft.po_reference,
                    "supplier_code": order.supplier_code,
                    "term_code": order.term_code,
                    "received_at": draft.received_at,
                    "received_at_local": _local_display(draft.received_at),
                    "line_count": len(draft.lines),
                    "has_discrepancy": _has_discrepancy(facts),
                    "discrepancy_counts": _discrepancy_counts(draft.lines),
                    "postable_facts": facts,
                }
            )
        selected: List[dict] = []
        for row in rows:
            if po_reference is not None and row["po_reference"] != po_reference:
                continue
            if supplier_code is not None and row["supplier_code"] != supplier_code:
                continue
            if term_code is not None and row["term_code"] != term_code:
                continue
            if wanted_standing is not None and row["standing"] != wanted_standing:
                continue
            if has_discrepancy is not None and bool(row["has_discrepancy"]) != bool(has_discrepancy):
                continue
            local_day = _local_date(row["received_at"])
            if lower is not None and local_day < lower:
                continue
            if upper is not None and local_day > upper:
                continue
            if wanted_isbn is not None:
                record = self.config.receipts.get(row["receipt_reference"]) if row["receipt_reference"] else None
                lines = record.lines if record is not None else self.config.drafts[row["receipt_draft_id"]].lines
                if not any(
                    line.ordered_isbn13 == wanted_isbn or line.received_isbn13 == wanted_isbn for line in lines
                ):
                    continue
            selected.append(row)
        selected.sort(
            key=lambda row: (
                row["received_at"],
                0 if row["receipt_reference"] is not None else 1,
                row["receipt_reference"] or row["receipt_draft_id"] or "",
            )
        )
        return {"items": selected[skip : skip + size], "total_count": len(selected), "limit": size, "offset": skip}

    @tool
    def list_receipt_events(
        self,
        receipt_reference: Optional[str] = None,
        event_type: Optional[
            Literal[
                "DRAFT_STARTED",
                "DRAFT_UPDATED",
                "LINE_ADDED",
                "LINE_UPDATED",
                "LINE_REMOVED",
                "DRAFT_DISCARDED",
                "PUBLISHED",
                "HEADER_CORRECTED",
                "LINE_CORRECTED",
                "LINE_VOIDED",
                "RECEIPT_VOIDED",
            ]
        ] = None,
        from_instant: Optional[str] = None,
        to_instant: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        """Read the append-only audit trail across drafts and receipts.

        Args:
            receipt_reference: Restrict to one published receipt reference.
            event_type: One of the eleven recorded receipt event types.
            from_instant: Inclusive lower bound instant on the event time, ISO 8601 with offset.
            to_instant: Inclusive upper bound instant on the event time, ISO 8601 with offset.
            limit: Page size, 1 to 200.
            offset: Number of matching events to skip.

        Returns:
            Events in ascending event_id order, each with event_id, at, actor, event_type, the
            receipt or draft it belongs to, revision, reason_code, before, after and note, plus
            total_count, limit and offset.
        """
        size = _require_int(limit, "limit")
        if size < 1 or size > 200:
            raise Refusal("INVALID_PAGINATION", "limit must be between 1 and 200.", "limit")
        skip = _require_int(offset, "offset")
        if skip < 0:
            raise Refusal("INVALID_PAGINATION", "offset must be 0 or more.", "offset")
        wanted_type = None
        if event_type is not None:
            wanted_type = _pick(event_type, EVENT_TYPES, "event_type", "INVALID_EVENT_TYPE")
        lower = _parse_instant(from_instant, "from_instant") if from_instant is not None else None
        upper = _parse_instant(to_instant, "to_instant") if to_instant is not None else None
        if lower is not None and upper is not None and upper < lower:
            raise Refusal("INVALID_DATE_RANGE", "to must not be earlier than from.", "to_instant")
        selected = []
        for event in sorted(self.config.events, key=lambda item: item.event_id):
            if receipt_reference is not None and event.receipt_reference != receipt_reference:
                continue
            if wanted_type is not None and event.event_type != wanted_type:
                continue
            moment = datetime.fromisoformat(event.at)
            if lower is not None and moment < lower:
                continue
            if upper is not None and moment > upper:
                continue
            selected.append(event.model_dump())
        return {
            "items": selected[skip : skip + size],
            "total_count": len(selected),
            "limit": size,
            "offset": skip,
        }


TOOL_CLASS = DeliveryDock
