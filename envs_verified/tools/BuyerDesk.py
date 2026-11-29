"""BuyerDesk: the textbook buyer's purchasing and reconciliation desk.

Larkspur College Bookshop, Wilton, Vermont. Term FA26.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

TERMS = ["FA26"]
SELLABLE_VARIANTS = ["NEW", "USED", "RENTAL"]
CONDITION_CODES = ["NEW", "USED-GOOD", "USED-FAIR", "DAMAGED"]
RECEIPT_LINE_STATUSES = ["ACCEPTED", "SHORT", "SUBSTITUTED", "DAMAGED"]
STOCK_ADJUSTMENT_REASONS = ["DAMAGE", "SHRINK", "RESTOCK", "RECEIPT-CORRECTION"]
ADOPTION_REQUIREMENT_STATUSES = ["REQUIRED", "OPTIONAL", "RECOMMENDED"]
PURCHASE_ORDER_STATUSES = ["DRAFT", "ISSUED", "CANCELLED"]
PURCHASE_ORDER_REASON_CODES = [
    "WRONG-QUANTITY",
    "WRONG-UNIT-COST",
    "WRONG-EXPECTED-DATE",
    "WRONG-ADOPTION-LINE",
    "SUPPLIER-DELAY",
    "DUPLICATE-ORDER",
]
CHASE_ACKNOWLEDGMENT_CODES = ["IA", "IB", "IC", "ID", "IP", "IQ", "IR", "IS", "IH"]
CHASE_ACTIONS = [
    "RETURN-TO-SUPPLIER",
    "ACCEPT-SUBSTITUTION",
    "BACKORDER",
    "REQUEST-CREDIT",
    "NO-ACTION",
]
CHASE_WITHDRAWAL_REASON_CODES = [
    "WRONG-PURCHASE-ORDER",
    "WRONG-RECEIPT",
    "DUPLICATE-CHASE",
]
SUPPLIER_RETURN_REASON_CODES = [
    "SUBSTITUTION-NOT-ADOPTED",
    "DAMAGED",
    "SHORT-SHIPMENT-CREDIT",
    "OTHER",
]
SUPPLIER_RETURN_WITHDRAWAL_REASON_CODES = [
    "ALTERNATE-EDITION-APPROVED",
    "WRONG-QUANTITY",
    "WRONG-EDITION",
]
RECONCILIATION_VARIANCE_CODES = [
    "SHORT-SHIPMENT",
    "SUBSTITUTION-NOT-ADOPTED",
    "SUBSTITUTION-ACCEPTED",
    "DAMAGED-IN-TRANSIT",
    "RECEIPT-CORRECTION",
    "STOCK-VARIANCE",
]
RECONCILIATION_REASON_CODES = [
    "NEW-STOCK-POSITION",
    "ADOPTION-REVISION",
    "WRONG-EDITION",
    "WRONG-STOCK-VERSION",
]
SUPERSEDE_REASON_CODES = ["NEW-STOCK-POSITION", "ADOPTION-REVISION"]
WITHDRAW_REASON_CODES = ["WRONG-EDITION", "WRONG-STOCK-VERSION"]
STANDINGS = ["CURRENT", "SUPERSEDED"]
CHASE_STATUSES = ["OPEN", "RESOLVED", "WITHDRAWN"]
RECONCILIATION_STATUSES = ["ISSUED", "SUPERSEDED", "WITHDRAWN"]
RETURN_STATUSES = ["REQUESTED", "WITHDRAWN"]

LOCAL_TZ = "America/New_York"
EDT = timezone(timedelta(hours=-4))

ADOPTION_LINE_REF = "ADL-FA26-BIOL201"
ADOPTED_ISBN = "9781319123451"
SUBSTITUTE_ISBN = "9781319123444"
SUPPLIER_CODE = "WHL-GMBD"


def _local_now(now_iso: str) -> datetime:
    return datetime.fromisoformat(now_iso).astimezone(EDT)


def _local_date(now_iso: str) -> str:
    return _local_now(now_iso).date().isoformat()


def _isbn13_valid(isbn: str) -> bool:
    if not isinstance(isbn, str) or len(isbn) != 13 or not isbn.isdigit():
        return False
    if not (isbn.startswith("978") or isbn.startswith("979")):
        return False
    total = 0
    for idx, ch in enumerate(isbn[:12]):
        total += int(ch) * (1 if idx % 2 == 0 else 3)
    check = (10 - (total % 10)) % 10
    return check == int(isbn[12])


def _money(value: Decimal) -> float:
    return float(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _dec(value: float) -> Decimal:
    return Decimal(str(value))


def _two_dp_ok(value: float) -> bool:
    try:
        d = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return False
    if not d.is_finite():
        return False
    return d == d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _parse_date(value: str) -> Optional[date]:
    if not isinstance(value, str):
        return None
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        return None
    if parsed.isoformat() != value:
        return None
    return parsed


def _parse_instant(value: str) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return None
    return parsed


# --------------------------------------------------------------------------- #
# State models
# --------------------------------------------------------------------------- #


class Supplier(BaseModel):
    supplier_code: str = Field(description="Wholesaler code, e.g. WHL-GMBD.")
    supplier_name: str = Field(description="Trading name of the wholesaler.")
    account_number: str = Field(description="Bookshop account with the wholesaler.")
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    edi_documents: List[str] = Field(
        default_factory=list, description="EDI document set exchanged."
    )


class VariantPrice(BaseModel):
    variant_code: Literal["NEW", "USED", "RENTAL"] = Field(
        description="Sellable variant code."
    )
    list_price_usd: float = Field(description="Retail list price in USD.")


class ApprovedAlternate(BaseModel):
    edition_number: int = Field(ge=1, description="Alternate edition number.")
    isbn13: str = Field(description="ISBN-13 of the alternate edition.")
    approved_on: str = Field(description="Date the alternate was approved, YYYY-MM-DD.")


class AdoptionLineMirror(BaseModel):
    adoption_line_reference: str = Field(description="CourseShelf adoption-line reference.")
    revision_number: int = Field(ge=1, description="CourseShelf revision number.")
    term_code: str = Field(description="Term code.")
    course_code: str = Field(description="Course code, e.g. BIOL 201.")
    course_title: str = Field(description="Course title.")
    work_title: str = Field(description="Work title.")
    edition_number: int = Field(ge=1, description="Adopted edition number.")
    isbn13: str = Field(description="ISBN-13 of the adopted edition.")
    requirement_status: Literal["REQUIRED", "OPTIONAL", "RECOMMENDED"] = Field(
        description="Adoption requirement status."
    )
    alternate_approved: bool = Field(description="Whether an alternate edition is approved.")
    approved_alternates: List[ApprovedAlternate] = Field(
        default_factory=list, description="Approved alternate editions."
    )
    variants: List[VariantPrice] = Field(
        default_factory=list, description="Sellable variants and retail prices."
    )
    peer_recorded_at: str = Field(description="CourseShelf timestamp for this revision.")
    standing: Literal["CURRENT", "SUPERSEDED"] = Field(
        default="CURRENT", description="Mirror standing."
    )
    mirrored_at: str = Field(description="Instant the buyer mirrored this revision.")


class StockLine(BaseModel):
    isbn13: str = Field(description="ISBN-13.")
    variant_code: Literal["NEW", "USED", "RENTAL"] = Field(description="Variant code.")
    on_hand_count: int = Field(ge=0, description="Copies on hand.")
    reserved_count: int = Field(ge=0, description="Copies reserved.")
    unfilled_line_count: int = Field(ge=0, description="Outstanding demand lines.")


class AdjustmentLine(BaseModel):
    adjustment_reference: str = Field(description="StockRoom adjustment reference.")
    isbn13: str = Field(description="ISBN-13.")
    variant_code: Literal["NEW", "USED", "RENTAL"] = Field(description="Variant code.")
    reason_code: Literal["DAMAGE", "SHRINK", "RESTOCK", "RECEIPT-CORRECTION"] = Field(
        description="Shared adjustment reason code."
    )
    quantity_delta: int = Field(description="Signed whole-copy delta.")
    source_reference: str = Field(description="Receipt or return reference.")
    recorded_at: str = Field(description="Instant StockRoom recorded the adjustment.")


class StockPositionVersionMirror(BaseModel):
    stock_position_version_reference: str = Field(description="StockRoom version reference.")
    version_number: int = Field(ge=1, description="StockRoom sequence number for the term.")
    term_code: str = Field(description="Term code.")
    issued_at: str = Field(description="Instant StockRoom issued the version.")
    mirrored_at: str = Field(description="Instant the buyer mirrored the version.")
    standing: Literal["CURRENT", "SUPERSEDED"] = Field(
        default="CURRENT", description="Mirror standing."
    )
    lines: List[StockLine] = Field(default_factory=list, description="Per edition+variant counts.")
    adjustment_lines: List[AdjustmentLine] = Field(
        default_factory=list, description="StockRoom recorded adjustments."
    )


class PurchaseOrderLine(BaseModel):
    line_number: int = Field(ge=1, description="Line number on the order.")
    isbn13: str = Field(description="ISBN-13 of the ordered edition.")
    edition_number: int = Field(ge=1, description="Edition number derived from the adoption line.")
    variant_code: Literal["NEW", "USED", "RENTAL"] = Field(description="Variant code.")
    ordered_quantity: int = Field(ge=1, description="Whole copies ordered.")
    unit_cost_usd: float = Field(gt=0, description="Wholesale unit cost in USD.")
    line_note: Optional[str] = Field(default=None, description="Line note.")


class PORevisionChange(BaseModel):
    field: str = Field(description="Changed field.")
    from_value: Optional[str] = Field(default=None, description="Prior value as text.")
    to_value: Optional[str] = Field(default=None, description="New value as text.")


class PORevision(BaseModel):
    revision: int = Field(ge=1, description="Revision number.")
    recorded_at: str = Field(description="Instant the correction was recorded.")
    reason_code: str = Field(description="Correction reason code.")
    changes: List[PORevisionChange] = Field(default_factory=list, description="Field changes.")


class PurchaseOrder(BaseModel):
    po_reference: str = Field(description="Local reference, e.g. PO-0001.")
    status: Literal["DRAFT", "ISSUED", "CANCELLED"] = Field(description="Order status.")
    supplier_code: str = Field(description="Wholesaler ordered from.")
    term_code: str = Field(description="Term served.")
    adoption_line_reference: str = Field(description="Authorising adoption line.")
    issue_date: Optional[str] = Field(default=None, description="Local issue date.")
    expected_delivery_date: str = Field(description="Local expected delivery date.")
    currency: Literal["USD"] = Field(default="USD", description="Always USD.")
    replacement_of_po_reference: Optional[str] = Field(
        default=None, description="Order whose shortfall this covers."
    )
    total_ordered_value_usd: float = Field(ge=0, description="Derived total order value.")
    revision: int = Field(default=1, ge=1, description="Order revision number.")
    revisions: List[PORevision] = Field(default_factory=list, description="Correction history.")
    cancel_reason_code: Optional[str] = Field(default=None, description="Cancellation reason.")
    cancelled_at: Optional[str] = Field(default=None, description="Cancellation instant.")
    note: Optional[str] = Field(default=None, description="Operator note.")
    created_at: str = Field(description="Instant the order record was created.")
    lines: List[PurchaseOrderLine] = Field(default_factory=list, description="Order lines.")


class ChaseLine(BaseModel):
    po_line_number: int = Field(ge=1, description="Purchase order line chased.")
    isbn13: str = Field(description="ISBN-13 of the ordered edition.")
    ordered_quantity: int = Field(ge=0, description="Copies ordered on that line.")
    accepted_quantity: int = Field(default=0, ge=0, description="Copies accepted.")
    short_quantity: int = Field(default=0, ge=0, description="Copies short.")
    substituted_quantity: int = Field(default=0, ge=0, description="Copies substituted.")
    damaged_quantity: int = Field(default=0, ge=0, description="Copies damaged.")
    substitute_isbn13: Optional[str] = Field(default=None, description="Substitute ISBN-13.")
    substitute_edition_number: Optional[int] = Field(
        default=None, description="Substitute edition number."
    )
    acknowledgment_code: str = Field(description="X12 855 acknowledgment code.")
    condition_code: str = Field(description="Shared condition code.")
    action: str = Field(description="Chase action for the line.")
    action_note: Optional[str] = Field(default=None, description="Action note.")


class ChaseUpdateChange(BaseModel):
    field: str = Field(description="Changed field.")
    po_line_number: int = Field(description="Chase line affected.")
    from_value: Optional[str] = Field(default=None, description="Prior value as text.")
    to_value: Optional[str] = Field(default=None, description="New value as text.")


class ChaseUpdate(BaseModel):
    updated_at: str = Field(description="Instant of the amendment.")
    changes: List[ChaseUpdateChange] = Field(default_factory=list, description="Field changes.")


class ShipmentChase(BaseModel):
    chase_reference: str = Field(description="Local chase reference, e.g. CHS-0001.")
    po_reference: str = Field(description="Issued order being chased.")
    delivery_receipt_reference: str = Field(description="DeliveryDock receipt reference.")
    supplier_acknowledgment_reference: Optional[str] = Field(
        default=None, description="Wholesaler 855 document number."
    )
    observed_date: str = Field(description="Local date the delivery was observed.")
    status: Literal["OPEN", "RESOLVED", "WITHDRAWN"] = Field(description="Case status.")
    opened_at: str = Field(description="Instant the case was opened.")
    closed_at: Optional[str] = Field(default=None, description="Instant of closure.")
    withdrawal_reason_code: Optional[str] = Field(
        default=None, description="Withdrawal reason code."
    )
    note: Optional[str] = Field(default=None, description="Operator note.")
    lines: List[ChaseLine] = Field(default_factory=list, description="Per order line chase detail.")
    updates: List[ChaseUpdate] = Field(default_factory=list, description="Amendment history.")


class SupplierReturnRequest(BaseModel):
    return_reference: str = Field(description="Local return reference, e.g. SR-0001.")
    po_reference: str = Field(description="Order the copies were supplied against.")
    chase_reference: str = Field(description="Chase whose substitution line this clears.")
    po_line_number: int = Field(ge=1, description="Chased order line.")
    isbn13: str = Field(description="ISBN-13 of the substituted edition.")
    edition_number: int = Field(ge=1, description="Edition number of the substituted copies.")
    quantity: int = Field(ge=1, description="Whole copies requested for return.")
    reason_code: str = Field(description="Supplier-return reason code.")
    credit_expected_usd: Optional[float] = Field(
        default=None, description="Expected credit in USD."
    )
    status: Literal["REQUESTED", "WITHDRAWN"] = Field(description="Request status.")
    requested_at: str = Field(description="Instant of the request.")
    withdrawn_at: Optional[str] = Field(default=None, description="Instant of withdrawal.")
    withdrawal_reason_code: Optional[str] = Field(
        default=None, description="Withdrawal reason code."
    )


class ReconciliationLine(BaseModel):
    variant_code: Literal["NEW", "USED", "RENTAL"] = Field(description="Variant code.")
    ordered_quantity: int = Field(default=0, ge=0, description="Copies ordered.")
    accepted_quantity: int = Field(default=0, ge=0, description="Copies accepted.")
    short_quantity: int = Field(default=0, ge=0, description="Ordered minus accepted.")
    substituted_quantity: int = Field(default=0, ge=0, description="Copies substituted.")
    damaged_quantity: int = Field(default=0, ge=0, description="Copies damaged.")
    returned_quantity: int = Field(default=0, ge=0, description="Copies covered by a live return.")
    on_hand_count: int = Field(default=0, ge=0, description="Copied from the cited stock version.")
    unfilled_line_count: int = Field(default=0, ge=0, description="Copied from the cited version.")


class VarianceLine(BaseModel):
    variance_code: str = Field(description="Reconciliation variance code.")
    quantity: int = Field(description="Copies the variance covers.")
    explanation: str = Field(description="Human-readable explanation.")
    source_references: List[str] = Field(default_factory=list, description="Cited references.")


class ReconciliationVersion(BaseModel):
    reconciliation_reference: str = Field(description="Local reference, e.g. REC-0001.")
    version_number: int = Field(ge=1, description="Sequence for the term and edition.")
    term_code: str = Field(description="Term code.")
    isbn13: str = Field(description="Reconciled adopted edition.")
    edition_number: int = Field(ge=1, description="Edition number from the current mirror.")
    stock_position_version_reference: str = Field(description="Cited stock version.")
    purchase_order_references: List[str] = Field(
        default_factory=list, description="Cited ordinary issued orders."
    )
    replacement_purchase_order_references: List[str] = Field(
        default_factory=list, description="Issued replacement orders for the edition."
    )
    replacement_po_reference: Optional[str] = Field(
        default=None, description="Replacement order attached to cover the shortfall."
    )
    supplier_return_references: List[str] = Field(
        default_factory=list, description="Supplier return requests cited."
    )
    substitution_disposition: Literal["RETURNED", "ACCEPTED", "NONE"] = Field(
        description="Substitution disposition."
    )
    status: Literal["ISSUED", "SUPERSEDED", "WITHDRAWN"] = Field(description="Version status.")
    issued_at: str = Field(description="Instant the version was issued.")
    supersedes_reconciliation_reference: Optional[str] = Field(
        default=None, description="Predecessor replaced by this version."
    )
    superseded_by_reconciliation_reference: Optional[str] = Field(
        default=None, description="Successor that replaced this version."
    )
    reason_code: Optional[str] = Field(default=None, description="Supersession or withdrawal reason.")
    note: Optional[str] = Field(default=None, description="Operator note.")
    lines: List[ReconciliationLine] = Field(default_factory=list, description="Per-variant figures.")
    variance_lines: List[VarianceLine] = Field(default_factory=list, description="Variance lines.")


class MainModel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    current_time: str = Field(
        default="2026-07-20T14:00:00+00:00", description="Current instant in ISO 8601."
    )
    suppliers: Dict[str, Supplier] = Field(default_factory=dict, description="Wholesaler master.")
    adoption_lines: Dict[str, AdoptionLineMirror] = Field(
        default_factory=dict, description="Mirrored adoption line revisions keyed by ref@rev."
    )
    stock_position_versions: Dict[str, StockPositionVersionMirror] = Field(
        default_factory=dict, description="Mirrored stock position versions keyed by reference."
    )
    purchase_orders: Dict[str, PurchaseOrder] = Field(
        default_factory=dict, description="Purchase orders keyed by po_reference."
    )
    shipment_chases: Dict[str, ShipmentChase] = Field(
        default_factory=dict, description="Shipment chases keyed by chase_reference."
    )
    supplier_returns: Dict[str, SupplierReturnRequest] = Field(
        default_factory=dict, description="Supplier return requests keyed by return_reference."
    )
    reconciliation_versions: Dict[str, ReconciliationVersion] = Field(
        default_factory=dict, description="Reconciliation versions keyed by reference."
    )
    po_sequence: int = Field(default=0, ge=0, description="Last issued purchase order number.")
    chase_sequence: int = Field(default=0, ge=0, description="Last chase number.")
    return_sequence: int = Field(default=0, ge=0, description="Last supplier return number.")
    reconciliation_sequence: int = Field(default=0, ge=0, description="Last reconciliation number.")


DATABASE_SCHEMA = [
    Supplier,
    VariantPrice,
    ApprovedAlternate,
    AdoptionLineMirror,
    StockLine,
    AdjustmentLine,
    StockPositionVersionMirror,
    PurchaseOrderLine,
    PORevisionChange,
    PORevision,
    PurchaseOrder,
    ChaseLine,
    ChaseUpdateChange,
    ChaseUpdate,
    ShipmentChase,
    SupplierReturnRequest,
    ReconciliationLine,
    VarianceLine,
    ReconciliationVersion,
    MainModel,
]

AUTHORING_POLICY = {
    "seed": [
        "/suppliers",
        "/adoption_lines",
        "/stock_position_versions",
        "/purchase_orders",
        "/po_sequence",
    ],
    "advance": [
        "/stock_position_versions",
        "/supplier_returns",
        "/return_sequence",
    ],
    "protected": [
        "/shipment_chases",
        "/reconciliation_versions",
        "/current_time",
    ],
    "collections": {
        "/suppliers": {"key": "supplier_code"},
        "/stock_position_versions": {"key": "stock_position_version_reference"},
        "/purchase_orders": {"key": "po_reference", "counter": "/po_sequence"},
        "/shipment_chases": {"key": "chase_reference", "counter": "/chase_sequence"},
        "/supplier_returns": {"key": "return_reference", "counter": "/return_sequence"},
        "/reconciliation_versions": {
            "key": "reconciliation_reference",
            "counter": "/reconciliation_sequence",
        },
    },
}


# --------------------------------------------------------------------------- #
# Opening world
# --------------------------------------------------------------------------- #


def _opening_state() -> dict:
    adoption = AdoptionLineMirror(
        adoption_line_reference=ADOPTION_LINE_REF,
        revision_number=1,
        term_code="FA26",
        course_code="BIOL 201",
        course_title="Cell Biology",
        work_title="Cell Biology: Form and Function",
        edition_number=4,
        isbn13=ADOPTED_ISBN,
        requirement_status="REQUIRED",
        alternate_approved=False,
        approved_alternates=[],
        variants=[
            VariantPrice(variant_code="NEW", list_price_usd=142.50),
            VariantPrice(variant_code="USED", list_price_usd=106.75),
            VariantPrice(variant_code="RENTAL", list_price_usd=58.00),
        ],
        peer_recorded_at="2026-07-13T15:00:00+00:00",
        standing="CURRENT",
        mirrored_at="2026-07-20T14:00:00+00:00",
    )
    stock = StockPositionVersionMirror(
        stock_position_version_reference="SPV-0001",
        version_number=1,
        term_code="FA26",
        issued_at="2026-07-17T12:00:00+00:00",
        mirrored_at="2026-07-20T14:00:00+00:00",
        standing="CURRENT",
        lines=[
            StockLine(
                isbn13=ADOPTED_ISBN,
                variant_code="NEW",
                on_hand_count=0,
                reserved_count=0,
                unfilled_line_count=41,
            ),
            StockLine(
                isbn13=ADOPTED_ISBN,
                variant_code="USED",
                on_hand_count=6,
                reserved_count=0,
                unfilled_line_count=0,
            ),
        ],
        adjustment_lines=[],
    )
    po = PurchaseOrder(
        po_reference="PO-0001",
        status="ISSUED",
        supplier_code=SUPPLIER_CODE,
        term_code="FA26",
        adoption_line_reference=ADOPTION_LINE_REF,
        issue_date="2026-07-13",
        expected_delivery_date="2026-07-20",
        currency="USD",
        replacement_of_po_reference=None,
        total_ordered_value_usd=3840.00,
        revision=1,
        revisions=[],
        cancel_reason_code=None,
        cancelled_at=None,
        note="fall reorder",
        created_at="2026-07-13T13:00:00+00:00",
        lines=[
            PurchaseOrderLine(
                line_number=1,
                isbn13=ADOPTED_ISBN,
                edition_number=4,
                variant_code="NEW",
                ordered_quantity=40,
                unit_cost_usd=96.00,
                line_note=None,
            )
        ],
    )
    return {
        "current_time": "2026-07-20T14:00:00+00:00",
        "suppliers": {
            SUPPLIER_CODE: Supplier(
                supplier_code=SUPPLIER_CODE,
                supplier_name="Green Mountain Book Distribution",
                account_number="LB-4471",
                currency="USD",
                edi_documents=["850", "855", "856", "810"],
            )
        },
        "adoption_lines": {f"{ADOPTION_LINE_REF}@{1}": adoption},
        "stock_position_versions": {"SPV-0001": stock},
        "purchase_orders": {"PO-0001": po},
        "po_sequence": 1,
    }


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance authoring (host owns paths and counters)."""
    suppliers = after.get("suppliers") or {}
    for ref, po in (after.get("purchase_orders") or {}).items():
        if po.get("supplier_code") not in suppliers:
            raise ValueError(
                f"purchase order {ref}: supplier_code {po.get('supplier_code')!r} is not in the "
                f"wholesaler master; accepted values are {sorted(suppliers)}."
            )
        total = Decimal("0")
        for line in po.get("lines") or []:
            total += _dec(line.get("unit_cost_usd", 0)) * int(line.get("ordered_quantity", 0))
        if _money(total) != _money(_dec(po.get("total_ordered_value_usd", 0))):
            raise ValueError(
                f"purchase order {ref}: total_ordered_value_usd "
                f"{po.get('total_ordered_value_usd')} does not equal the sum of "
                f"ordered_quantity x unit_cost_usd ({_money(total)})."
            )
    for ref, version in (after.get("stock_position_versions") or {}).items():
        for line in version.get("lines") or []:
            if int(line.get("reserved_count", 0)) > int(line.get("on_hand_count", 0)):
                raise ValueError(
                    f"stock position version {ref}: line {line.get('isbn13')}/"
                    f"{line.get('variant_code')} has reserved_count "
                    f"{line.get('reserved_count')} greater than on_hand_count "
                    f"{line.get('on_hand_count')}."
                )
    for ref, version in (after.get("reconciliation_versions") or {}).items():
        for line in version.get("lines") or []:
            expected = int(line.get("ordered_quantity", 0)) - int(line.get("accepted_quantity", 0))
            if expected < 0:
                raise ValueError(
                    f"reconciliation {ref}: line {line.get('variant_code')} has "
                    f"accepted_quantity greater than ordered_quantity."
                )


# --------------------------------------------------------------------------- #
# Tool support
# --------------------------------------------------------------------------- #

ParamObject = Dict[str, Union[str, int, float, bool, None]]


class _Refusal(Exception):
    """Internal control-flow exception carrying a public refusal payload."""

    def __init__(self, payload: dict) -> None:
        super().__init__(payload.get("error", {}).get("message", ""))
        self.payload = payload


def _err(code: str, message: str, field: Optional[str] = None) -> dict:
    error: Dict[str, str] = {"code": code, "message": message}
    if field is not None:
        error["field"] = field
    return {"success": False, "error": error}


def _refuse(code: str, message: str, field: Optional[str] = None):
    raise _Refusal(_err(code, message, field))


def _as_int(value, field: str, code: str = "INVALID_TYPE") -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        _refuse(code, f"{field} must be a whole number.", field)
    return value


def _as_text(value, field: str, code: str = "INVALID_TYPE") -> str:
    if not isinstance(value, str):
        _refuse(code, f"{field} must be a string.", field)
    return value


def _as_bool(value, field: str) -> bool:
    if not isinstance(value, bool):
        _refuse("INVALID_TYPE", f"{field} must be true or false.", field)
    return value


class BuyerDesk:
    """The textbook buyer's purchasing and reconciliation desk for term FA26."""

    def __init__(self, config: dict) -> None:
        data = _opening_state()
        if config:
            data.update(config)
        self.config = MainModel(**data)

    # -- clock ---------------------------------------------------------- #
    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> str:
        return _local_date(self.config.current_time)

    # -- adoption mirrors ---------------------------------------------- #
    def _adoption_versions(self, ref: str) -> List[AdoptionLineMirror]:
        rows = [
            m
            for m in self.config.adoption_lines.values()
            if m.adoption_line_reference == ref
        ]
        rows.sort(key=lambda m: m.revision_number)
        return rows

    def _latest_adoption(self, ref: str) -> Optional[AdoptionLineMirror]:
        rows = self._adoption_versions(ref)
        return rows[-1] if rows else None

    def _current_adoption(self, ref: str) -> Optional[AdoptionLineMirror]:
        latest = self._latest_adoption(ref)
        if latest is not None and latest.standing == "CURRENT":
            return latest
        return None

    def _adoption_for_edition(
        self, term: str, isbn: str
    ) -> Optional[AdoptionLineMirror]:
        rows = [
            m
            for m in self.config.adoption_lines.values()
            if m.term_code == term and m.isbn13 == isbn
        ]
        if not rows:
            return None
        rows.sort(key=lambda m: (m.standing == "CURRENT", m.revision_number))
        return rows[-1]

    def _allows_edition(self, mirror: AdoptionLineMirror, isbn: str) -> bool:
        if mirror.isbn13 == isbn:
            return True
        if not mirror.alternate_approved:
            return False
        return any(a.isbn13 == isbn for a in mirror.approved_alternates)

    def _alternate_approved(self, term: str, isbn: str) -> bool:
        for mirror in self.config.adoption_lines.values():
            if mirror.term_code != term or mirror.standing != "CURRENT":
                continue
            if not mirror.alternate_approved:
                continue
            if any(a.isbn13 == isbn for a in mirror.approved_alternates):
                return True
        return False

    def _approving_mirror(
        self, term: str, isbn: str
    ) -> Optional[AdoptionLineMirror]:
        rows = [
            m
            for m in self.config.adoption_lines.values()
            if m.term_code == term
            and m.standing == "CURRENT"
            and m.alternate_approved
            and any(a.isbn13 == isbn for a in m.approved_alternates)
        ]
        rows.sort(key=lambda m: m.revision_number)
        return rows[-1] if rows else None

    # -- stock mirrors ------------------------------------------------- #
    def _stock_versions(self, term: str) -> List[StockPositionVersionMirror]:
        rows = [
            v
            for v in self.config.stock_position_versions.values()
            if v.term_code == term
        ]
        rows.sort(key=lambda v: v.version_number)
        return rows

    def _current_stock(self, term: str) -> Optional[StockPositionVersionMirror]:
        rows = self._stock_versions(term)
        return rows[-1] if rows else None

    # -- orders -------------------------------------------------------- #
    def _edition_orders(self, term: str, isbn: str) -> List[PurchaseOrder]:
        rows = [
            po
            for po in self.config.purchase_orders.values()
            if po.term_code == term
            and po.status == "ISSUED"
            and any(line.isbn13 == isbn for line in po.lines)
        ]
        rows.sort(key=lambda po: po.po_reference)
        return rows

    def _po_chases(self, po_reference: str) -> List[ShipmentChase]:
        rows = [
            c for c in self.config.shipment_chases.values() if c.po_reference == po_reference
        ]
        rows.sort(key=lambda c: c.chase_reference)
        return rows

    def _chase_returns(self, chase_reference: str) -> List[SupplierReturnRequest]:
        rows = [
            r
            for r in self.config.supplier_returns.values()
            if r.chase_reference == chase_reference
        ]
        rows.sort(key=lambda r: r.return_reference)
        return rows

    # -- ids ----------------------------------------------------------- #
    def _next_id(self, seq_attr: str, prefix: str, taken: Dict[str, object]) -> str:
        value = getattr(self.config, seq_attr)
        while True:
            value += 1
            ref = f"{prefix}-{value:04d}"
            if ref not in taken:
                setattr(self.config, seq_attr, value)
                return ref

    # -- paging -------------------------------------------------------- #
    def _page_args(self, limit, offset) -> tuple:
        lim = 50 if limit is None else _as_int(limit, "limit", "INVALID_LIMIT")
        off = 0 if offset is None else _as_int(offset, "offset", "INVALID_OFFSET")
        if lim < 1 or lim > 200:
            _refuse("INVALID_LIMIT", "limit must be between 1 and 200.", "limit")
        if off < 0:
            _refuse("INVALID_OFFSET", "offset may not be negative.", "offset")
        return lim, off

    # -- shared validation --------------------------------------------- #
    def _mirror_for_order(self, ref: str, term: str) -> AdoptionLineMirror:
        mirror = self._current_adoption(ref)
        if mirror is None:
            _refuse(
                "ADOPTION_LINE_NOT_CURRENT",
                f"Adoption line {ref} has no CURRENT mirrored revision; mirror the "
                "CourseShelf revision with record_adoption_line first.",
                "adoption_line_reference",
            )
        if term != mirror.term_code or term not in TERMS:
            _refuse(
                "TERM_MISMATCH",
                f"term_code {term!r} does not match adoption line {ref} term "
                f"{mirror.term_code!r}.",
                "term_code",
            )
        return mirror

    def _build_po_lines(
        self, mirror: AdoptionLineMirror, raw_lines
    ) -> List[PurchaseOrderLine]:
        if not isinstance(raw_lines, list) or not raw_lines:
            _refuse(
                "INVALID_LINES",
                "lines must be a non-empty list of order-line objects.",
                "lines",
            )
        allowed_variants = {v.variant_code for v in mirror.variants}
        seen: Dict[tuple, bool] = {}
        built: List[PurchaseOrderLine] = []
        for idx, raw in enumerate(raw_lines):
            base = f"lines[{idx}]"
            if not isinstance(raw, dict):
                _refuse("INVALID_LINES", f"{base} must be an object.", base)
            isbn = raw.get("isbn13")
            if not isinstance(isbn, str) or not _isbn13_valid(isbn):
                _refuse(
                    "INVALID_ISBN13",
                    f"{base}.isbn13 must be a 13-digit ISBN-13 with a valid check digit.",
                    f"{base}.isbn13",
                )
            if not self._allows_edition(mirror, isbn):
                _refuse(
                    "EDITION_NOT_ADOPTED",
                    f"ISBN-13 {isbn} is neither the adopted edition nor an approved "
                    f"alternate of adoption line {mirror.adoption_line_reference}.",
                    f"{base}.isbn13",
                )
            variant = raw.get("variant_code")
            if variant not in SELLABLE_VARIANTS:
                _refuse(
                    "INVALID_VARIANT_CODE",
                    f"{base}.variant_code must be one of {', '.join(SELLABLE_VARIANTS)}.",
                    f"{base}.variant_code",
                )
            if variant not in allowed_variants:
                _refuse(
                    "VARIANT_NOT_ADOPTED",
                    f"Variant {variant} is not a sellable variant of adoption line "
                    f"{mirror.adoption_line_reference}.",
                    f"{base}.variant_code",
                )
            qty = _as_int(raw.get("ordered_quantity"), f"{base}.ordered_quantity", "INVALID_QUANTITY")
            if qty < 1:
                _refuse(
                    "INVALID_QUANTITY",
                    f"{base}.ordered_quantity must be at least 1 whole copy.",
                    f"{base}.ordered_quantity",
                )
            cost_raw = raw.get("unit_cost_usd")
            if isinstance(cost_raw, bool) or not isinstance(cost_raw, (int, float)):
                _refuse(
                    "INVALID_UNIT_COST",
                    f"{base}.unit_cost_usd must be a positive number with at most 2 decimals.",
                    f"{base}.unit_cost_usd",
                )
            cost = _dec(float(cost_raw))
            if cost <= 0 or not _two_dp_ok(float(cost_raw)):
                _refuse(
                    "INVALID_UNIT_COST",
                    f"{base}.unit_cost_usd must be a positive number with at most 2 decimals.",
                    f"{base}.unit_cost_usd",
                )
            note = raw.get("line_note")
            if note is not None and not isinstance(note, str):
                _refuse("INVALID_LINE_NOTE", f"{base}.line_note must be a string or null.", f"{base}.line_note")
            key = (isbn, variant)
            if key in seen:
                _refuse(
                    "DUPLICATE_LINE",
                    f"{base} repeats ISBN-13 {isbn} variant {variant}; one line per edition and variant.",
                    f"{base}.isbn13",
                )
            seen[key] = True
            edition = mirror.edition_number
            for alt in mirror.approved_alternates:
                if alt.isbn13 == isbn:
                    edition = alt.edition_number
            built.append(
                PurchaseOrderLine(
                    line_number=len(built) + 1,
                    isbn13=isbn,
                    edition_number=edition,
                    variant_code=variant,
                    ordered_quantity=qty,
                    unit_cost_usd=_money(cost),
                    line_note=note,
                )
            )
        return built

    def _po_total(self, lines: List[PurchaseOrderLine]) -> float:
        total = Decimal("0")
        for line in lines:
            total += _dec(line.unit_cost_usd) * line.ordered_quantity
        return _money(total)

    def _check_expected_date(self, value) -> str:
        text = _as_text(value, "expected_delivery_date", "INVALID_DATE")
        parsed = _parse_date(text)
        if parsed is None:
            _refuse(
                "INVALID_DATE",
                "expected_delivery_date must be a calendar date in YYYY-MM-DD form.",
                "expected_delivery_date",
            )
        if parsed < _parse_date(self._today()):
            _refuse(
                "EXPECTED_DATE_IN_PAST",
                f"expected_delivery_date {text} is before the current local date {self._today()}.",
                "expected_delivery_date",
            )
        return text

    def _replacement_order(self, ref, mirror: AdoptionLineMirror) -> PurchaseOrder:
        po = self.config.purchase_orders.get(ref) if isinstance(ref, str) else None
        if po is None or po.status != "ISSUED":
            _refuse(
                "INVALID_REPLACEMENT_REFERENCE",
                f"replacement_of_po_reference {ref!r} is not an ISSUED purchase order.",
                "replacement_of_po_reference",
            )
        if po.adoption_line_reference != mirror.adoption_line_reference:
            _refuse(
                "INVALID_REPLACEMENT_REFERENCE",
                f"Purchase order {po.po_reference} is not on adoption line "
                f"{mirror.adoption_line_reference}.",
                "replacement_of_po_reference",
            )
        return po

    # -- reference data ------------------------------------------------- #
    @tool
    def get_reference_data(self) -> dict:
        """Return the closed code sets, the wholesaler master and the clock context.

        Returns:
            dict: clock context (current_time, local_date, local_time_zone), the
            supported terms, every closed catalog the write tools accept, and the
            supplier master keyed by supplier_code.
        """
        return {
            "current_time": self._now(),
            "local_date": self._today(),
            "local_time_zone": LOCAL_TZ,
            "terms": list(TERMS),
            "sellable_variants": list(SELLABLE_VARIANTS),
            "condition_codes": list(CONDITION_CODES),
            "receipt_line_statuses": list(RECEIPT_LINE_STATUSES),
            "stock_adjustment_reasons": list(STOCK_ADJUSTMENT_REASONS),
            "adoption_requirement_statuses": list(ADOPTION_REQUIREMENT_STATUSES),
            "purchase_order_statuses": list(PURCHASE_ORDER_STATUSES),
            "purchase_order_reason_codes": list(PURCHASE_ORDER_REASON_CODES),
            "chase_acknowledgment_codes": list(CHASE_ACKNOWLEDGMENT_CODES),
            "chase_actions": list(CHASE_ACTIONS),
            "chase_withdrawal_reason_codes": list(CHASE_WITHDRAWAL_REASON_CODES),
            "supplier_return_reason_codes": list(SUPPLIER_RETURN_REASON_CODES),
            "supplier_return_withdrawal_reason_codes": list(
                SUPPLIER_RETURN_WITHDRAWAL_REASON_CODES
            ),
            "reconciliation_variance_codes": list(RECONCILIATION_VARIANCE_CODES),
            "reconciliation_reason_codes": list(RECONCILIATION_REASON_CODES),
            "suppliers": [
                s.model_dump()
                for s in sorted(
                    self.config.suppliers.values(), key=lambda s: s.supplier_code
                )
            ],
        }

    @tool
    def record_adoption_line(
        self,
        adoption_line_reference: str,
        revision_number: int,
        term_code: str,
        course_code: str,
        course_title: str,
        work_title: str,
        edition_number: int,
        isbn13: str,
        requirement_status: str,
        alternate_approved: bool,
        approved_alternates: List[ParamObject],
        variants: List[ParamObject],
        peer_recorded_at: str,
    ) -> dict:
        """Mirror a CourseShelf adoption-line revision, superseding the earlier one.

        Args:
            adoption_line_reference: CourseShelf reference reused across revisions.
            revision_number: Peer revision, strictly higher than the mirrored one.
            term_code: Term of the adoption; only FA26 is supported.
            course_code: Course code such as BIOL 201.
            course_title: Course title.
            work_title: Work title.
            edition_number: Adopted edition number, at least 1.
            isbn13: 13-digit ISBN-13 of the adopted edition with a valid check digit.
            requirement_status: REQUIRED, OPTIONAL or RECOMMENDED.
            alternate_approved: True only when an alternate edition is approved.
            approved_alternates: Objects {edition_number, isbn13, approved_on}.
            variants: Objects {variant_code, list_price_usd}; at least one entry.
            peer_recorded_at: ISO 8601 instant, not later than current_time.

        Returns:
            dict: the stored mirror with standing, mirrored_at and
            superseded_revision_number, or a refusal error envelope.
        """
        try:
            ref = _as_text(adoption_line_reference, "adoption_line_reference")
            if not ref.strip():
                _refuse(
                    "INVALID_REFERENCE",
                    "adoption_line_reference may not be blank.",
                    "adoption_line_reference",
                )
            rev = _as_int(revision_number, "revision_number", "INVALID_REVISION")
            if rev < 1:
                _refuse(
                    "INVALID_REVISION",
                    "revision_number must be at least 1.",
                    "revision_number",
                )
            term = _as_text(term_code, "term_code", "UNSUPPORTED_TERM")
            if term not in TERMS:
                _refuse(
                    "UNSUPPORTED_TERM",
                    f"term_code must be one of {', '.join(TERMS)}.",
                    "term_code",
                )
            code = _as_text(course_code, "course_code")
            title = _as_text(course_title, "course_title")
            work = _as_text(work_title, "work_title")
            edition = _as_int(edition_number, "edition_number", "INVALID_EDITION")
            if edition < 1:
                _refuse(
                    "INVALID_EDITION",
                    "edition_number must be at least 1.",
                    "edition_number",
                )
            isbn = _as_text(isbn13, "isbn13", "INVALID_ISBN13")
            if not _isbn13_valid(isbn):
                _refuse(
                    "INVALID_ISBN13",
                    "isbn13 must be a 13-digit ISBN-13 beginning 978 or 979 with a valid check digit.",
                    "isbn13",
                )
            status = _as_text(requirement_status, "requirement_status")
            if status not in ADOPTION_REQUIREMENT_STATUSES:
                _refuse(
                    "INVALID_REQUIREMENT_STATUS",
                    f"requirement_status must be one of "
                    f"{', '.join(ADOPTION_REQUIREMENT_STATUSES)}.",
                    "requirement_status",
                )
            approved_flag = _as_bool(alternate_approved, "alternate_approved")
            if not isinstance(approved_alternates, list):
                _refuse(
                    "INVALID_ALTERNATES",
                    "approved_alternates must be a list of alternate objects.",
                    "approved_alternates",
                )
            alternates: List[ApprovedAlternate] = []
            for idx, raw in enumerate(approved_alternates):
                base = f"approved_alternates[{idx}]"
                if not isinstance(raw, dict):
                    _refuse("INVALID_ALTERNATES", f"{base} must be an object.", base)
                alt_edition = _as_int(
                    raw.get("edition_number"), f"{base}.edition_number", "INVALID_EDITION"
                )
                alt_isbn = raw.get("isbn13")
                if not isinstance(alt_isbn, str) or not _isbn13_valid(alt_isbn):
                    _refuse(
                        "INVALID_ISBN13",
                        f"{base}.isbn13 must be a valid ISBN-13.",
                        f"{base}.isbn13",
                    )
                alt_on = raw.get("approved_on")
                if not isinstance(alt_on, str) or _parse_date(alt_on) is None:
                    _refuse(
                        "INVALID_DATE",
                        f"{base}.approved_on must be a calendar date in YYYY-MM-DD form.",
                        f"{base}.approved_on",
                    )
                if alt_edition < 1 or alt_edition == edition:
                    _refuse(
                        "INVALID_ALTERNATE_EDITION",
                        f"{base}.edition_number must be at least 1 and differ from the "
                        f"adopted edition {edition}.",
                        f"{base}.edition_number",
                    )
                alternates.append(
                    ApprovedAlternate(
                        edition_number=alt_edition, isbn13=alt_isbn, approved_on=alt_on
                    )
                )
            if not approved_flag and alternates:
                _refuse(
                    "INCONSISTENT_ALTERNATE_FLAG",
                    "alternate_approved is false but approved_alternates is not empty.",
                    "approved_alternates",
                )
            if not isinstance(variants, list) or not variants:
                _refuse(
                    "INVALID_VARIANTS",
                    "variants must be a non-empty list of variant objects.",
                    "variants",
                )
            prices: List[VariantPrice] = []
            seen_variants: List[str] = []
            for idx, raw in enumerate(variants):
                base = f"variants[{idx}]"
                if not isinstance(raw, dict):
                    _refuse("INVALID_VARIANTS", f"{base} must be an object.", base)
                vcode = raw.get("variant_code")
                if vcode not in SELLABLE_VARIANTS:
                    _refuse(
                        "INVALID_VARIANT_CODE",
                        f"{base}.variant_code must be one of {', '.join(SELLABLE_VARIANTS)}.",
                        f"{base}.variant_code",
                    )
                if vcode in seen_variants:
                    _refuse(
                        "DUPLICATE_VARIANT",
                        f"{base}.variant_code {vcode} is repeated.",
                        f"{base}.variant_code",
                    )
                seen_variants.append(vcode)
                price_raw = raw.get("list_price_usd")
                if isinstance(price_raw, bool) or not isinstance(price_raw, (int, float)):
                    _refuse(
                        "INVALID_PRICE",
                        f"{base}.list_price_usd must be a positive number with at most 2 decimals.",
                        f"{base}.list_price_usd",
                    )
                price = _dec(float(price_raw))
                if price <= 0 or not _two_dp_ok(float(price_raw)):
                    _refuse(
                        "INVALID_PRICE",
                        f"{base}.list_price_usd must be a positive number with at most 2 decimals.",
                        f"{base}.list_price_usd",
                    )
                prices.append(
                    VariantPrice(variant_code=vcode, list_price_usd=_money(price))
                )
            recorded = _as_text(peer_recorded_at, "peer_recorded_at", "INVALID_TIMESTAMP")
            peer_at = _parse_instant(recorded)
            if peer_at is None:
                _refuse(
                    "INVALID_TIMESTAMP",
                    "peer_recorded_at must be an ISO 8601 instant with an offset.",
                    "peer_recorded_at",
                )
            if peer_at > _parse_instant(self._now()):
                _refuse(
                    "TIMESTAMP_IN_FUTURE",
                    f"peer_recorded_at {recorded} is later than current_time {self._now()}.",
                    "peer_recorded_at",
                )
            existing = self._latest_adoption(ref)
            standing_rev = existing.revision_number if existing is not None else 0
            if rev <= standing_rev:
                _refuse(
                    "REVISION_NOT_NEWER",
                    f"Revision {rev} is not newer than the standing revision {standing_rev} "
                    f"for adoption line {ref}.",
                    "revision_number",
                )
            for row in self._adoption_versions(ref):
                if row.standing == "CURRENT":
                    row.standing = "SUPERSEDED"
            mirror = AdoptionLineMirror(
                adoption_line_reference=ref,
                revision_number=rev,
                term_code=term,
                course_code=code,
                course_title=title,
                work_title=work,
                edition_number=edition,
                isbn13=isbn,
                requirement_status=status,
                alternate_approved=approved_flag,
                approved_alternates=alternates,
                variants=prices,
                peer_recorded_at=recorded,
                standing="CURRENT",
                mirrored_at=self._now(),
            )
            self.config.adoption_lines[f"{ref}@{rev}"] = mirror
            out = mirror.model_dump()
            out["superseded_revision_number"] = (
                existing.revision_number if existing is not None else None
            )
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_adoption_lines(
        self,
        term_code: Optional[str] = None,
        course_code: Optional[str] = None,
        isbn13: Optional[str] = None,
        standing: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List mirrored adoption lines, newest mirror first.

        Args:
            term_code: Restrict to one term; FA26 in the opening case.
            course_code: Restrict to one course code, e.g. BIOL 201.
            isbn13: Restrict to lines whose adopted edition has this ISBN-13.
            standing: CURRENT or SUPERSEDED; omit for both.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: total, limit, offset and adoption_lines, each with the full
            mirrored record including approved_alternates, variants and standing.
        """
        try:
            lim, off = self._page_args(limit, offset)
            if standing is not None and standing not in STANDINGS:
                _refuse(
                    "INVALID_STANDING",
                    "standing must be CURRENT or SUPERSEDED.",
                    "standing",
                )
            rows = list(self.config.adoption_lines.values())
            if term_code is not None:
                rows = [m for m in rows if m.term_code == term_code]
            if course_code is not None:
                rows = [m for m in rows if m.course_code == course_code]
            if isbn13 is not None:
                rows = [m for m in rows if m.isbn13 == isbn13]
            if standing is not None:
                rows = [m for m in rows if m.standing == standing]
            rows.sort(
                key=lambda m: (
                    m.mirrored_at,
                    m.revision_number,
                    m.adoption_line_reference,
                ),
                reverse=True,
            )
            window = rows[off : off + lim]
            return {
                "total": len(rows),
                "limit": lim,
                "offset": off,
                "adoption_lines": [m.model_dump() for m in window],
            }
        except _Refusal as exc:
            return exc.payload

    # -- stock position mirrors ----------------------------------------- #
    def _stock_public(self, v: StockPositionVersionMirror) -> dict:
        out = v.model_dump()
        lines = []
        for line in v.lines:
            row = line.model_dump()
            row["available_count"] = line.on_hand_count - line.reserved_count
            lines.append(row)
        out["lines"] = lines
        out["cited_by_reconciliations"] = sorted(
            ref
            for ref, rec in self.config.reconciliation_versions.items()
            if rec.stock_position_version_reference
            == v.stock_position_version_reference
        )
        return out

    @tool
    def record_stock_position_version(
        self,
        stock_position_version_reference: str,
        version_number: int,
        term_code: str,
        issued_at: str,
        lines: List[ParamObject],
        adjustment_lines: List[ParamObject],
    ) -> dict:
        """Mirror a numbered StockRoom stock position version and its adjustments.

        Args:
            stock_position_version_reference: StockRoom version reference, e.g. SPV-0002.
            version_number: StockRoom sequence for the term, higher than any mirrored one.
            term_code: Term of the workbook; only FA26 is supported.
            issued_at: ISO 8601 instant StockRoom issued the version, not later than now.
            lines: Objects {isbn13, variant_code, on_hand_count, reserved_count,
                unfilled_line_count}; available_count is derived here.
            adjustment_lines: Objects {adjustment_reference, isbn13, variant_code,
                reason_code, quantity_delta, source_reference, recorded_at}; may be empty.

        Returns:
            dict: the stored mirror with standing, mirrored_at, derived available_count,
            adjustment lines and superseded_version_number, or a refusal envelope.
        """
        try:
            ref = _as_text(
                stock_position_version_reference, "stock_position_version_reference"
            )
            if not ref.strip():
                _refuse(
                    "INVALID_REFERENCE",
                    "stock_position_version_reference may not be blank.",
                    "stock_position_version_reference",
                )
            version = _as_int(version_number, "version_number", "INVALID_VERSION_NUMBER")
            if version < 1:
                _refuse(
                    "INVALID_VERSION_NUMBER",
                    "version_number must be at least 1.",
                    "version_number",
                )
            term = _as_text(term_code, "term_code", "UNSUPPORTED_TERM")
            if term not in TERMS:
                _refuse(
                    "UNSUPPORTED_TERM",
                    f"term_code must be one of {', '.join(TERMS)}.",
                    "term_code",
                )
            issued = _as_text(issued_at, "issued_at", "INVALID_TIMESTAMP")
            issued_parsed = _parse_instant(issued)
            if issued_parsed is None:
                _refuse(
                    "INVALID_TIMESTAMP",
                    "issued_at must be an ISO 8601 instant with an offset.",
                    "issued_at",
                )
            if issued_parsed > _parse_instant(self._now()):
                _refuse(
                    "TIMESTAMP_IN_FUTURE",
                    f"issued_at {issued} is later than current_time {self._now()}.",
                    "issued_at",
                )
            if ref in self.config.stock_position_versions:
                _refuse(
                    "DUPLICATE_VERSION_REFERENCE",
                    f"Stock position version {ref} is already mirrored.",
                    "stock_position_version_reference",
                )
            latest = self._current_stock(term)
            if latest is not None and version <= latest.version_number:
                _refuse(
                    "VERSION_OUT_OF_ORDER",
                    f"version_number {version} is not higher than the latest mirrored "
                    f"version {latest.version_number} for term {term}.",
                    "version_number",
                )
            if not isinstance(lines, list) or not lines:
                _refuse(
                    "INVALID_LINES",
                    "lines must be a non-empty list of stock-line objects.",
                    "lines",
                )
            built_lines: List[StockLine] = []
            seen_keys: List[tuple] = []
            for idx, raw in enumerate(lines):
                base = f"lines[{idx}]"
                if not isinstance(raw, dict):
                    _refuse("INVALID_LINES", f"{base} must be an object.", base)
                isbn = raw.get("isbn13")
                if not isinstance(isbn, str) or not isbn.strip():
                    _refuse(
                        "INVALID_ISBN13",
                        f"{base}.isbn13 must be a non-empty string.",
                        f"{base}.isbn13",
                    )
                variant = raw.get("variant_code")
                if variant not in SELLABLE_VARIANTS:
                    _refuse(
                        "INVALID_VARIANT_CODE",
                        f"{base}.variant_code must be one of "
                        f"{', '.join(SELLABLE_VARIANTS)}.",
                        f"{base}.variant_code",
                    )
                on_hand = _as_int(
                    raw.get("on_hand_count"), f"{base}.on_hand_count", "INVALID_COUNT"
                )
                reserved = _as_int(
                    raw.get("reserved_count"), f"{base}.reserved_count", "INVALID_COUNT"
                )
                unfilled = _as_int(
                    raw.get("unfilled_line_count"),
                    f"{base}.unfilled_line_count",
                    "INVALID_COUNT",
                )
                for label, value in (
                    ("on_hand_count", on_hand),
                    ("reserved_count", reserved),
                    ("unfilled_line_count", unfilled),
                ):
                    if value < 0:
                        _refuse(
                            "INVALID_COUNT",
                            f"{base}.{label} may not be negative.",
                            f"{base}.{label}",
                        )
                if reserved > on_hand:
                    _refuse(
                        "RESERVED_EXCEEDS_ON_HAND",
                        f"{base}.reserved_count {reserved} exceeds on_hand_count "
                        f"{on_hand}.",
                        f"{base}.reserved_count",
                    )
                key = (isbn, variant)
                if key in seen_keys:
                    _refuse(
                        "DUPLICATE_STOCK_LINE",
                        f"{base} repeats ISBN-13 {isbn} variant {variant}.",
                        f"{base}.isbn13",
                    )
                seen_keys.append(key)
                built_lines.append(
                    StockLine(
                        isbn13=isbn,
                        variant_code=variant,
                        on_hand_count=on_hand,
                        reserved_count=reserved,
                        unfilled_line_count=unfilled,
                    )
                )
            if not isinstance(adjustment_lines, list):
                _refuse(
                    "INVALID_ADJUSTMENTS",
                    "adjustment_lines must be a list of adjustment objects.",
                    "adjustment_lines",
                )
            built_adjustments: List[AdjustmentLine] = []
            seen_adjustments: List[str] = []
            for idx, raw in enumerate(adjustment_lines):
                base = f"adjustment_lines[{idx}]"
                if not isinstance(raw, dict):
                    _refuse("INVALID_ADJUSTMENTS", f"{base} must be an object.", base)
                adj_ref = raw.get("adjustment_reference")
                if not isinstance(adj_ref, str) or not adj_ref.strip():
                    _refuse(
                        "INVALID_REFERENCE",
                        f"{base}.adjustment_reference must be a non-empty string.",
                        f"{base}.adjustment_reference",
                    )
                if adj_ref in seen_adjustments:
                    _refuse(
                        "DUPLICATE_ADJUSTMENT_REFERENCE",
                        f"{base}.adjustment_reference {adj_ref} is repeated.",
                        f"{base}.adjustment_reference",
                    )
                seen_adjustments.append(adj_ref)
                isbn = raw.get("isbn13")
                if not isinstance(isbn, str) or not isbn.strip():
                    _refuse(
                        "INVALID_ISBN13",
                        f"{base}.isbn13 must be a non-empty string.",
                        f"{base}.isbn13",
                    )
                variant = raw.get("variant_code")
                if variant not in SELLABLE_VARIANTS:
                    _refuse(
                        "INVALID_VARIANT_CODE",
                        f"{base}.variant_code must be one of "
                        f"{', '.join(SELLABLE_VARIANTS)}.",
                        f"{base}.variant_code",
                    )
                reason = raw.get("reason_code")
                if reason not in STOCK_ADJUSTMENT_REASONS:
                    _refuse(
                        "INVALID_REASON_CODE",
                        f"{base}.reason_code must be one of "
                        f"{', '.join(STOCK_ADJUSTMENT_REASONS)}.",
                        f"{base}.reason_code",
                    )
                delta = _as_int(
                    raw.get("quantity_delta"), f"{base}.quantity_delta", "INVALID_QUANTITY"
                )
                if delta == 0:
                    _refuse(
                        "INVALID_QUANTITY",
                        f"{base}.quantity_delta must be a non-zero signed whole count.",
                        f"{base}.quantity_delta",
                    )
                source = raw.get("source_reference")
                if not isinstance(source, str) or not source.strip():
                    _refuse(
                        "INVALID_REFERENCE",
                        f"{base}.source_reference must be a non-empty string.",
                        f"{base}.source_reference",
                    )
                recorded = raw.get("recorded_at")
                if not isinstance(recorded, str) or _parse_instant(recorded) is None:
                    _refuse(
                        "INVALID_TIMESTAMP",
                        f"{base}.recorded_at must be an ISO 8601 instant with an offset.",
                        f"{base}.recorded_at",
                    )
                built_adjustments.append(
                    AdjustmentLine(
                        adjustment_reference=adj_ref,
                        isbn13=isbn,
                        variant_code=variant,
                        reason_code=reason,
                        quantity_delta=delta,
                        source_reference=source,
                        recorded_at=recorded,
                    )
                )
            superseded = None
            for row in self._stock_versions(term):
                if row.standing == "CURRENT":
                    row.standing = "SUPERSEDED"
                    superseded = row.version_number
            mirror = StockPositionVersionMirror(
                stock_position_version_reference=ref,
                version_number=version,
                term_code=term,
                issued_at=issued,
                mirrored_at=self._now(),
                standing="CURRENT",
                lines=built_lines,
                adjustment_lines=built_adjustments,
            )
            self.config.stock_position_versions[ref] = mirror
            out = self._stock_public(mirror)
            out.pop("cited_by_reconciliations", None)
            out["superseded_version_number"] = superseded
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_stock_position_versions(
        self,
        term_code: Optional[str] = None,
        isbn13: Optional[str] = None,
        standing: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List mirrored stock position versions, newest version first.

        Args:
            term_code: Restrict to one term; FA26 in the opening case.
            isbn13: Restrict to versions containing a line for this ISBN-13.
            standing: CURRENT or SUPERSEDED; omit for both.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: total, limit, offset and stock_position_versions, each with derived
            available_count per line, adjustment lines and citing reconciliation refs.
        """
        try:
            lim, off = self._page_args(limit, offset)
            if standing is not None and standing not in STANDINGS:
                _refuse(
                    "INVALID_STANDING",
                    "standing must be CURRENT or SUPERSEDED.",
                    "standing",
                )
            rows = list(self.config.stock_position_versions.values())
            if term_code is not None:
                rows = [v for v in rows if v.term_code == term_code]
            if isbn13 is not None:
                rows = [v for v in rows if any(l.isbn13 == isbn13 for l in v.lines)]
            if standing is not None:
                rows = [v for v in rows if v.standing == standing]
            rows.sort(
                key=lambda v: (
                    v.term_code,
                    v.version_number,
                    v.stock_position_version_reference,
                ),
                reverse=True,
            )
            window = rows[off : off + lim]
            return {
                "total": len(rows),
                "limit": lim,
                "offset": off,
                "stock_position_versions": [self._stock_public(v) for v in window],
            }
        except _Refusal as exc:
            return exc.payload

    # -- purchase orders ------------------------------------------------ #
    def _po_public(self, po: PurchaseOrder) -> dict:
        out = po.model_dump()
        out["chase_references"] = sorted(
            c.chase_reference
            for c in self.config.shipment_chases.values()
            if c.po_reference == po.po_reference
        )
        out["reconciliation_references"] = sorted(
            r.reconciliation_reference
            for r in self.config.reconciliation_versions.values()
            if po.po_reference in r.purchase_order_references
            or po.po_reference in r.replacement_purchase_order_references
            or po.po_reference == r.replacement_po_reference
        )
        return out

    def _evidenced_quantities(self, po_reference: str) -> Dict[int, int]:
        totals: Dict[int, int] = {}
        for chase in self._po_chases(po_reference):
            if chase.status not in ("OPEN", "RESOLVED"):
                continue
            for line in chase.lines:
                qty = (
                    line.accepted_quantity
                    + line.short_quantity
                    + line.substituted_quantity
                    + line.damaged_quantity
                )
                totals[line.po_line_number] = totals.get(line.po_line_number, 0) + qty
        return totals

    @tool
    def create_purchase_order_draft(
        self,
        supplier_code: str,
        term_code: str,
        adoption_line_reference: str,
        expected_delivery_date: str,
        lines: List[ParamObject],
        replacement_of_po_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Record an unsent draft supplier order for the adopted edition.

        Args:
            supplier_code: Wholesaler code from get_reference_data, e.g. WHL-GMBD.
            term_code: Term the order serves; FA26.
            adoption_line_reference: Current mirrored adoption line, from
                list_adoption_lines.
            expected_delivery_date: Local date YYYY-MM-DD, not before today.
            lines: Objects {isbn13, variant_code, ordered_quantity, unit_cost_usd,
                line_note}; at least one line, no repeated edition+variant.
            replacement_of_po_reference: Issued order whose shortfall this covers.
            note: Optional operator note stored on the order.

        Returns:
            dict: the DRAFT record with po_reference, derived total_ordered_value_usd
            and lines, or a refusal envelope. A draft is unsent and invisible to
            the receiving clerk until issued.
        """
        try:
            supplier = _as_text(supplier_code, "supplier_code", "UNKNOWN_SUPPLIER")
            if supplier not in self.config.suppliers:
                _refuse(
                    "UNKNOWN_SUPPLIER",
                    f"supplier_code {supplier!r} is not in the wholesaler master; known "
                    f"suppliers are {', '.join(sorted(self.config.suppliers))}.",
                    "supplier_code",
                )
            term = _as_text(term_code, "term_code", "UNSUPPORTED_TERM")
            if term not in TERMS:
                _refuse(
                    "UNSUPPORTED_TERM",
                    f"term_code must be one of {', '.join(TERMS)}.",
                    "term_code",
                )
            ref = _as_text(adoption_line_reference, "adoption_line_reference")
            mirror = self._mirror_for_order(ref, term)
            expected = self._check_expected_date(expected_delivery_date)
            built = self._build_po_lines(mirror, lines)
            replacement = None
            if replacement_of_po_reference is not None:
                replacement = self._replacement_order(
                    replacement_of_po_reference, mirror
                ).po_reference
            if note is not None and not isinstance(note, str):
                _refuse("INVALID_NOTE", "note must be a string or null.", "note")
            po_reference = self._next_id(
                "po_sequence", "PO", self.config.purchase_orders
            )
            po = PurchaseOrder(
                po_reference=po_reference,
                status="DRAFT",
                supplier_code=supplier,
                term_code=term,
                adoption_line_reference=ref,
                issue_date=None,
                expected_delivery_date=expected,
                currency="USD",
                replacement_of_po_reference=replacement,
                total_ordered_value_usd=self._po_total(built),
                revision=1,
                revisions=[],
                cancel_reason_code=None,
                cancelled_at=None,
                note=note,
                created_at=self._now(),
                lines=built,
            )
            self.config.purchase_orders[po_reference] = po
            return self._po_public(po)
        except _Refusal as exc:
            return exc.payload

    @tool
    def update_purchase_order_draft(
        self,
        po_reference: str,
        expected_delivery_date: Optional[str] = None,
        lines: Optional[List[ParamObject]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Rewrite an unsent draft order before issue.

        Args:
            po_reference: Draft order to change, from create_purchase_order_draft.
            expected_delivery_date: Replacement local date YYYY-MM-DD, not before today.
            lines: Replacement line set as objects {isbn13, variant_code,
                ordered_quantity, unit_cost_usd, line_note}; replaces every line.
            note: Replacement operator note.

        Returns:
            dict: the complete updated DRAFT record with recomputed total, or a
            refusal envelope. Issued orders are corrected with correct_purchase_order.
        """
        try:
            ref = _as_text(po_reference, "po_reference", "UNKNOWN_PURCHASE_ORDER")
            po = self.config.purchase_orders.get(ref)
            if po is None:
                _refuse(
                    "UNKNOWN_PURCHASE_ORDER",
                    f"Purchase order {ref} does not exist.",
                    "po_reference",
                )
            if po.status != "DRAFT":
                _refuse(
                    "PURCHASE_ORDER_NOT_DRAFT",
                    f"Purchase order {ref} is {po.status}; correct an issued order with "
                    "correct_purchase_order.",
                    "po_reference",
                )
            mirror = self._mirror_for_order(po.adoption_line_reference, po.term_code)
            new_expected = po.expected_delivery_date
            if expected_delivery_date is not None:
                new_expected = self._check_expected_date(expected_delivery_date)
            new_lines = po.lines
            if lines is not None:
                new_lines = self._build_po_lines(mirror, lines)
            new_note = po.note
            if note is not None:
                if not isinstance(note, str):
                    _refuse("INVALID_NOTE", "note must be a string or null.", "note")
                new_note = note
            po.expected_delivery_date = new_expected
            po.lines = new_lines
            po.note = new_note
            po.total_ordered_value_usd = self._po_total(new_lines)
            out = self._po_public(po)
            out["updated_at"] = self._now()
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def issue_purchase_order(self, po_reference: str) -> dict:
        """Issue a checked draft so the receiving clerk can record a delivery against it.

        Args:
            po_reference: Draft order to issue, from create_purchase_order_draft.

        Returns:
            dict: the ISSUED record with its stable po_reference, local issue_date and
            frozen lines, or a refusal envelope.
        """
        try:
            ref = _as_text(po_reference, "po_reference", "UNKNOWN_PURCHASE_ORDER")
            po = self.config.purchase_orders.get(ref)
            if po is None:
                _refuse(
                    "UNKNOWN_PURCHASE_ORDER",
                    f"Purchase order {ref} does not exist.",
                    "po_reference",
                )
            if po.status != "DRAFT":
                _refuse(
                    "PURCHASE_ORDER_NOT_DRAFT",
                    f"Purchase order {ref} is already {po.status}.",
                    "po_reference",
                )
            self._mirror_for_order(po.adoption_line_reference, po.term_code)
            if po.supplier_code not in self.config.suppliers:
                _refuse(
                    "UNKNOWN_SUPPLIER",
                    f"supplier_code {po.supplier_code!r} is no longer in the wholesaler master.",
                    "supplier_code",
                )
            self._check_expected_date(po.expected_delivery_date)
            if not po.lines:
                _refuse(
                    "INVALID_LINES",
                    "Purchase order has no lines to issue.",
                    "lines",
                )
            po.status = "ISSUED"
            po.issue_date = self._today()
            return self._po_public(po)
        except _Refusal as exc:
            return exc.payload

    @tool
    def correct_purchase_order(
        self,
        po_reference: str,
        reason_code: str,
        expected_delivery_date: Optional[str] = None,
        lines: Optional[List[ParamObject]] = None,
        adoption_line_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Correct an issued order under a reason code, keeping the prior revision.

        Args:
            po_reference: Issued order to correct, from list_purchase_orders.
            reason_code: WRONG-QUANTITY, WRONG-UNIT-COST, WRONG-EXPECTED-DATE,
                WRONG-ADOPTION-LINE, SUPPLIER-DELAY or DUPLICATE-ORDER.
            expected_delivery_date: Corrected local date YYYY-MM-DD, not before today.
            lines: Corrected line set as objects {isbn13, variant_code,
                ordered_quantity, unit_cost_usd, line_note}; replaces every line and may
                not drop below quantities a chase already evidences.
            adoption_line_reference: Corrected adoption line; must be CURRENT and
                authorise the same editions.
            note: Replacement operator note.

        Returns:
            dict: the ISSUED record with incremented revision and its revisions history,
            or a refusal envelope. Recorded chases and reconciliations are unchanged.
        """
        try:
            ref = _as_text(po_reference, "po_reference", "UNKNOWN_PURCHASE_ORDER")
            po = self.config.purchase_orders.get(ref)
            if po is None:
                _refuse(
                    "UNKNOWN_PURCHASE_ORDER",
                    f"Purchase order {ref} does not exist.",
                    "po_reference",
                )
            if po.status != "ISSUED":
                _refuse(
                    "PURCHASE_ORDER_NOT_ISSUED",
                    f"Purchase order {ref} is {po.status}; only an ISSUED order can be "
                    "corrected.",
                    "po_reference",
                )
            if reason_code not in PURCHASE_ORDER_REASON_CODES:
                _refuse(
                    "INVALID_REASON_CODE",
                    f"reason_code must be one of "
                    f"{', '.join(PURCHASE_ORDER_REASON_CODES)}.",
                    "reason_code",
                )
            if (
                expected_delivery_date is None
                and lines is None
                and adoption_line_reference is None
                and note is None
            ):
                _refuse(
                    "NOTHING_TO_CORRECT",
                    "Supply at least one of expected_delivery_date, lines, "
                    "adoption_line_reference or note.",
                    "reason_code",
                )
            target_ref = po.adoption_line_reference
            if adoption_line_reference is not None:
                target_ref = _as_text(
                    adoption_line_reference, "adoption_line_reference"
                )
            mirror = self._mirror_for_order(target_ref, po.term_code)
            if adoption_line_reference is not None:
                for line in po.lines:
                    if not self._allows_edition(mirror, line.isbn13):
                        _refuse(
                            "EDITION_NOT_ADOPTED",
                            f"Adoption line {target_ref} does not authorise ISBN-13 "
                            f"{line.isbn13} already on order {ref}.",
                            "adoption_line_reference",
                        )
            new_expected = po.expected_delivery_date
            if expected_delivery_date is not None:
                new_expected = self._check_expected_date(expected_delivery_date)
            new_lines = po.lines
            if lines is not None:
                new_lines = self._build_po_lines(mirror, lines)
            evidenced = self._evidenced_quantities(ref)
            for idx, line in enumerate(new_lines):
                floor = evidenced.get(idx + 1, 0)
                if line.ordered_quantity < floor:
                    _refuse(
                        "QUANTITY_BELOW_EVIDENCED_ACCEPTANCE",
                        f"Ordered quantity {line.ordered_quantity} on line {idx + 1} is "
                        f"below the {floor} copies already evidenced by a chase on "
                        f"{ref}.",
                        f"lines[{idx}].ordered_quantity",
                    )
            if len(new_lines) < len(po.lines):
                for line_number, qty in sorted(evidenced.items()):
                    if qty > 0 and line_number > len(new_lines):
                        _refuse(
                            "QUANTITY_BELOW_EVIDENCED_ACCEPTANCE",
                            f"Line {line_number} carries {qty} copies evidenced by a chase "
                            f"on {ref} and cannot be dropped from the order.",
                            "lines",
                        )
            changes: List[PORevisionChange] = []
            if new_expected != po.expected_delivery_date:
                changes.append(
                    PORevisionChange(
                        field="expected_delivery_date",
                        from_value=po.expected_delivery_date,
                        to_value=new_expected,
                    )
                )
            if adoption_line_reference is not None and target_ref != po.adoption_line_reference:
                changes.append(
                    PORevisionChange(
                        field="adoption_line_reference",
                        from_value=po.adoption_line_reference,
                        to_value=target_ref,
                    )
                )
            if lines is not None:
                before = ";".join(
                    f"{l.isbn13}/{l.variant_code}x{l.ordered_quantity}@{l.unit_cost_usd}"
                    for l in po.lines
                )
                after = ";".join(
                    f"{l.isbn13}/{l.variant_code}x{l.ordered_quantity}@{l.unit_cost_usd}"
                    for l in new_lines
                )
                if before != after:
                    changes.append(
                        PORevisionChange(
                            field="lines", from_value=before, to_value=after
                        )
                    )
            if note is not None:
                if not isinstance(note, str):
                    _refuse("INVALID_NOTE", "note must be a string or null.", "note")
                changes.append(
                    PORevisionChange(
                        field="note", from_value=po.note, to_value=note
                    )
                )
            if not changes:
                _refuse(
                    "NOTHING_TO_CORRECT",
                    "The supplied values match the stored order; nothing would change.",
                    "reason_code",
                )
            po.adoption_line_reference = target_ref
            po.expected_delivery_date = new_expected
            po.lines = new_lines
            if note is not None:
                po.note = note
            po.total_ordered_value_usd = self._po_total(new_lines)
            po.revision += 1
            po.revisions.append(
                PORevision(
                    revision=po.revision,
                    recorded_at=self._now(),
                    reason_code=reason_code,
                    changes=changes,
                )
            )
            return self._po_public(po)
        except _Refusal as exc:
            return exc.payload

    @tool
    def cancel_purchase_order(
        self,
        po_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Cancel an issued order that has no evidenced acceptance and no citing version.

        Args:
            po_reference: Issued order to cancel, from list_purchase_orders.
            reason_code: WRONG-QUANTITY, WRONG-UNIT-COST, WRONG-EXPECTED-DATE,
                WRONG-ADOPTION-LINE, SUPPLIER-DELAY or DUPLICATE-ORDER.
            note: Optional note explaining the cancellation.

        Returns:
            dict: the CANCELLED record with cancel_reason_code and cancelled_at, or a
            refusal envelope when acceptance or a citing reconciliation exists.
        """
        try:
            ref = _as_text(po_reference, "po_reference", "UNKNOWN_PURCHASE_ORDER")
            po = self.config.purchase_orders.get(ref)
            if po is None:
                _refuse(
                    "UNKNOWN_PURCHASE_ORDER",
                    f"Purchase order {ref} does not exist.",
                    "po_reference",
                )
            if po.status != "ISSUED":
                _refuse(
                    "PURCHASE_ORDER_NOT_ISSUED",
                    f"Purchase order {ref} is {po.status}; only an ISSUED order can be "
                    "cancelled.",
                    "po_reference",
                )
            if reason_code not in PURCHASE_ORDER_REASON_CODES:
                _refuse(
                    "INVALID_REASON_CODE",
                    f"reason_code must be one of "
                    f"{', '.join(PURCHASE_ORDER_REASON_CODES)}.",
                    "reason_code",
                )
            for chase in self._po_chases(ref):
                if chase.status not in ("OPEN", "RESOLVED"):
                    continue
                total = sum(
                    l.accepted_quantity
                    + l.short_quantity
                    + l.substituted_quantity
                    + l.damaged_quantity
                    for l in chase.lines
                )
                if total > 0:
                    _refuse(
                        "ORDER_HAS_EVIDENCED_RECEIPT",
                        f"Purchase order {ref} has {total} copies evidenced by chase "
                        f"{chase.chase_reference} and cannot be cancelled; correct it "
                        "instead.",
                        "po_reference",
                    )
            for rec in self.config.reconciliation_versions.values():
                if rec.status != "ISSUED":
                    continue
                if (
                    ref in rec.purchase_order_references
                    or ref in rec.replacement_purchase_order_references
                    or ref == rec.replacement_po_reference
                ):
                    _refuse(
                        "CITED_BY_RECONCILIATION",
                        f"Reconciliation {rec.reconciliation_reference} cites purchase "
                        f"order {ref}; supersede or withdraw it first.",
                        "po_reference",
                    )
            if note is not None and not isinstance(note, str):
                _refuse("INVALID_NOTE", "note must be a string or null.", "note")
            po.status = "CANCELLED"
            po.cancel_reason_code = reason_code
            po.cancelled_at = self._now()
            if note is not None:
                po.note = note
            return self._po_public(po)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_purchase_orders(
        self,
        status: Optional[str] = None,
        term_code: Optional[str] = None,
        isbn13: Optional[str] = None,
        supplier_code: Optional[str] = None,
        expected_from: Optional[str] = None,
        expected_to: Optional[str] = None,
        replacement_of_po_reference: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List purchase orders, newest first, with lines and citing references.

        Args:
            status: DRAFT, ISSUED or CANCELLED; omit for all.
            term_code: Restrict to one term; FA26.
            isbn13: Restrict to orders with a line for this ISBN-13.
            supplier_code: Restrict to one wholesaler, e.g. WHL-GMBD.
            expected_from: Earliest expected delivery date, YYYY-MM-DD, inclusive.
            expected_to: Latest expected delivery date, YYYY-MM-DD, inclusive.
            replacement_of_po_reference: Return only replacement orders for this order.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: total, limit, offset and purchase_orders, each with full lines, revision
            history, derived total and the chase and reconciliation references citing it.
        """
        try:
            lim, off = self._page_args(limit, offset)
            if status is not None and status not in PURCHASE_ORDER_STATUSES:
                _refuse(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(PURCHASE_ORDER_STATUSES)}.",
                    "status",
                )
            bounds: List[Optional[date]] = []
            for label, value in (
                ("expected_from", expected_from),
                ("expected_to", expected_to),
            ):
                if value is None:
                    bounds.append(None)
                    continue
                parsed = _parse_date(value) if isinstance(value, str) else None
                if parsed is None:
                    _refuse(
                        "INVALID_DATE",
                        f"{label} must be a calendar date in YYYY-MM-DD form.",
                        label,
                    )
                bounds.append(parsed)
            rows = list(self.config.purchase_orders.values())
            if status is not None:
                rows = [po for po in rows if po.status == status]
            if term_code is not None:
                rows = [po for po in rows if po.term_code == term_code]
            if isbn13 is not None:
                rows = [po for po in rows if any(l.isbn13 == isbn13 for l in po.lines)]
            if supplier_code is not None:
                rows = [po for po in rows if po.supplier_code == supplier_code]
            if bounds[0] is not None:
                rows = [
                    po
                    for po in rows
                    if po.expected_delivery_date >= bounds[0].isoformat()
                ]
            if bounds[1] is not None:
                rows = [
                    po
                    for po in rows
                    if po.expected_delivery_date <= bounds[1].isoformat()
                ]
            if replacement_of_po_reference is not None:
                rows = [
                    po
                    for po in rows
                    if po.replacement_of_po_reference == replacement_of_po_reference
                ]
            rows.sort(key=lambda po: (po.created_at, po.po_reference), reverse=True)
            window = rows[off : off + lim]
            return {
                "total": len(rows),
                "limit": lim,
                "offset": off,
                "purchase_orders": [self._po_public(po) for po in window],
            }
        except _Refusal as exc:
            return exc.payload

    # -- shipment chases ------------------------------------------------ #
    def _chase_public(self, chase: ShipmentChase) -> dict:
        out = chase.model_dump()
        out["return_requests"] = [
            r.model_dump() for r in self._chase_returns(chase.chase_reference)
        ]
        return out

    def _live_returned(self, chase_reference: str, line_number: int) -> int:
        return sum(
            r.quantity
            for r in self._chase_returns(chase_reference)
            if r.po_line_number == line_number and r.status == "REQUESTED"
        )

    def _validate_chase_lines(
        self, po: PurchaseOrder, term: str, raw_lines
    ) -> List[ChaseLine]:
        if not isinstance(raw_lines, list) or not raw_lines:
            _refuse(
                "INVALID_LINES",
                "lines must be a non-empty list of chase-line objects.",
                "lines",
            )
        by_number = {line.line_number: line for line in po.lines}
        built: List[ChaseLine] = []
        seen: List[int] = []
        for idx, raw in enumerate(raw_lines):
            base = f"lines[{idx}]"
            if not isinstance(raw, dict):
                _refuse("INVALID_LINES", f"{base} must be an object.", base)
            number = _as_int(
                raw.get("po_line_number"), f"{base}.po_line_number", "LINE_NOT_ON_PURCHASE_ORDER"
            )
            order_line = by_number.get(number)
            if order_line is None:
                _refuse(
                    "LINE_NOT_ON_PURCHASE_ORDER",
                    f"{base}.po_line_number {number} does not exist on purchase order "
                    f"{po.po_reference}; valid line numbers are "
                    f"{', '.join(str(n) for n in sorted(by_number))}.",
                    f"{base}.po_line_number",
                )
            if number in seen:
                _refuse(
                    "DUPLICATE_CHASE_LINE",
                    f"{base}.po_line_number {number} is repeated.",
                    f"{base}.po_line_number",
                )
            seen.append(number)
            isbn = raw.get("isbn13")
            if not isinstance(isbn, str) or isbn != order_line.isbn13:
                _refuse(
                    "LINE_NOT_ON_PURCHASE_ORDER",
                    f"{base}.isbn13 {isbn!r} does not match order line {number} ISBN-13 "
                    f"{order_line.isbn13}.",
                    f"{base}.isbn13",
                )
            quantities: Dict[str, int] = {}
            for label in (
                "accepted_quantity",
                "short_quantity",
                "substituted_quantity",
                "damaged_quantity",
            ):
                value = _as_int(raw.get(label), f"{base}.{label}", "INVALID_QUANTITY")
                if value < 0:
                    _refuse(
                        "INVALID_QUANTITY",
                        f"{base}.{label} may not be negative.",
                        f"{base}.{label}",
                    )
                quantities[label] = value
            total = sum(quantities.values())
            if total > order_line.ordered_quantity:
                _refuse(
                    "QUANTITY_EXCEEDS_ORDERED",
                    f"{base} quantities sum to {total}, above the "
                    f"{order_line.ordered_quantity} copies ordered on line {number}.",
                    f"{base}.accepted_quantity",
                )
            substitute_isbn = raw.get("substitute_isbn13")
            substitute_edition = raw.get("substitute_edition_number")
            if quantities["substituted_quantity"] > 0:
                if not isinstance(substitute_isbn, str) or not _isbn13_valid(
                    substitute_isbn
                ):
                    _refuse(
                        "INVALID_SUBSTITUTE_EDITION",
                        f"{base}.substitute_isbn13 must be a valid ISBN-13 when copies "
                        "were substituted.",
                        f"{base}.substitute_isbn13",
                    )
                if isinstance(substitute_edition, bool) or not isinstance(
                    substitute_edition, int
                ):
                    _refuse(
                        "INVALID_SUBSTITUTE_EDITION",
                        f"{base}.substitute_edition_number must be a whole number when "
                        "copies were substituted.",
                        f"{base}.substitute_edition_number",
                    )
                if substitute_edition == order_line.edition_number:
                    _refuse(
                        "INVALID_SUBSTITUTE_EDITION",
                        f"{base}.substitute_edition_number {substitute_edition} equals the "
                        f"ordered edition on line {number}; a substitution must differ.",
                        f"{base}.substitute_edition_number",
                    )
            else:
                if substitute_isbn is not None and not isinstance(substitute_isbn, str):
                    _refuse(
                        "INVALID_SUBSTITUTE_EDITION",
                        f"{base}.substitute_isbn13 must be a string or null.",
                        f"{base}.substitute_isbn13",
                    )
                if substitute_edition is not None and (
                    isinstance(substitute_edition, bool)
                    or not isinstance(substitute_edition, int)
                ):
                    _refuse(
                        "INVALID_SUBSTITUTE_EDITION",
                        f"{base}.substitute_edition_number must be a whole number or null.",
                        f"{base}.substitute_edition_number",
                    )
            ack = raw.get("acknowledgment_code")
            if ack not in CHASE_ACKNOWLEDGMENT_CODES:
                _refuse(
                    "INVALID_ACKNOWLEDGMENT_CODE",
                    f"{base}.acknowledgment_code must be one of "
                    f"{', '.join(CHASE_ACKNOWLEDGMENT_CODES)}.",
                    f"{base}.acknowledgment_code",
                )
            condition = raw.get("condition_code")
            if condition not in CONDITION_CODES:
                _refuse(
                    "INVALID_CONDITION_CODE",
                    f"{base}.condition_code must be one of "
                    f"{', '.join(CONDITION_CODES)}.",
                    f"{base}.condition_code",
                )
            action = raw.get("action")
            if action not in CHASE_ACTIONS:
                _refuse(
                    "INVALID_ACTION",
                    f"{base}.action must be one of {', '.join(CHASE_ACTIONS)}.",
                    f"{base}.action",
                )
            if action == "ACCEPT-SUBSTITUTION":
                if quantities["substituted_quantity"] <= 0:
                    _refuse(
                        "NO_SUBSTITUTION_ON_LINE",
                        f"{base}.action ACCEPT-SUBSTITUTION requires a non-zero "
                        "substituted_quantity.",
                        f"{base}.action",
                    )
                if not self._alternate_approved(term, substitute_isbn):
                    _refuse(
                        "ALTERNATE_NOT_APPROVED",
                        f"No CURRENT mirrored adoption line approves ISBN-13 "
                        f"{substitute_isbn} as an alternate; the substitution cannot be "
                        "accepted.",
                        f"{base}.action",
                    )
            action_note = raw.get("action_note")
            if action_note is not None and not isinstance(action_note, str):
                _refuse(
                    "INVALID_ACTION_NOTE",
                    f"{base}.action_note must be a string or null.",
                    f"{base}.action_note",
                )
            built.append(
                ChaseLine(
                    po_line_number=number,
                    isbn13=isbn,
                    ordered_quantity=order_line.ordered_quantity,
                    accepted_quantity=quantities["accepted_quantity"],
                    short_quantity=quantities["short_quantity"],
                    substituted_quantity=quantities["substituted_quantity"],
                    damaged_quantity=quantities["damaged_quantity"],
                    substitute_isbn13=substitute_isbn,
                    substitute_edition_number=substitute_edition,
                    acknowledgment_code=ack,
                    condition_code=condition,
                    action=action,
                    action_note=action_note,
                )
            )
        return built

    @tool
    def open_shipment_chase(
        self,
        po_reference: str,
        delivery_receipt_reference: str,
        observed_date: str,
        lines: List[ParamObject],
        supplier_acknowledgment_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Open the short-shipment and substitution case against one issued order.

        Args:
            po_reference: Issued order being chased, from list_purchase_orders.
            delivery_receipt_reference: DeliveryDock receipt reference, e.g. DR-0001;
                unique per purchase order among cases that are not WITHDRAWN, so a
                retired case frees its receipt for a corrected re-chase.
            observed_date: Local date the delivery was observed, YYYY-MM-DD, not future.
            lines: Objects {po_line_number, isbn13, accepted_quantity, short_quantity,
                substituted_quantity, damaged_quantity, substitute_isbn13,
                substitute_edition_number, acknowledgment_code, condition_code, action,
                action_note}; at least one line.
            supplier_acknowledgment_reference: Wholesaler 855 document number, if any.
            note: Optional operator note on the case.

        Returns:
            dict: the OPEN chase with minted chase_reference, lines and empty updates, or a
            refusal envelope. It changes no stock and never overwrites a stock mirror.
        """
        try:
            ref = _as_text(po_reference, "po_reference", "UNKNOWN_PURCHASE_ORDER")
            po = self.config.purchase_orders.get(ref)
            if po is None:
                _refuse(
                    "UNKNOWN_PURCHASE_ORDER",
                    f"Purchase order {ref} does not exist.",
                    "po_reference",
                )
            if po.status != "ISSUED":
                _refuse(
                    "PURCHASE_ORDER_NOT_ISSUED",
                    f"Purchase order {ref} is {po.status}; a chase needs an ISSUED order.",
                    "po_reference",
                )
            receipt = _as_text(
                delivery_receipt_reference, "delivery_receipt_reference", "INVALID_REFERENCE"
            )
            if not receipt.strip():
                _refuse(
                    "INVALID_REFERENCE",
                    "delivery_receipt_reference may not be blank.",
                    "delivery_receipt_reference",
                )
            for other in self.config.shipment_chases.values():
                if other.status == "WITHDRAWN":
                    continue
                if (
                    other.po_reference == ref
                    and other.delivery_receipt_reference == receipt
                ):
                    _refuse(
                        "DUPLICATE_RECEIPT_REFERENCE",
                        f"Receipt {receipt} is already cited by chase "
                        f"{other.chase_reference} for purchase order {ref}.",
                        "delivery_receipt_reference",
                    )
            observed = _as_text(observed_date, "observed_date", "INVALID_DATE")
            if _parse_date(observed) is None:
                _refuse(
                    "INVALID_DATE",
                    "observed_date must be a calendar date in YYYY-MM-DD form.",
                    "observed_date",
                )
            if observed > self._today():
                _refuse(
                    "OBSERVED_DATE_IN_FUTURE",
                    f"observed_date {observed} is later than the current local date "
                    f"{self._today()}.",
                    "observed_date",
                )
            built = self._validate_chase_lines(po, po.term_code, lines)
            if supplier_acknowledgment_reference is not None and not isinstance(
                supplier_acknowledgment_reference, str
            ):
                _refuse(
                    "INVALID_REFERENCE",
                    "supplier_acknowledgment_reference must be a string or null.",
                    "supplier_acknowledgment_reference",
                )
            if note is not None and not isinstance(note, str):
                _refuse("INVALID_NOTE", "note must be a string or null.", "note")
            chase_reference = self._next_id(
                "chase_sequence", "CHS", self.config.shipment_chases
            )
            chase = ShipmentChase(
                chase_reference=chase_reference,
                po_reference=ref,
                delivery_receipt_reference=receipt,
                supplier_acknowledgment_reference=supplier_acknowledgment_reference,
                observed_date=observed,
                status="OPEN",
                opened_at=self._now(),
                closed_at=None,
                withdrawal_reason_code=None,
                note=note,
                lines=built,
                updates=[],
            )
            self.config.shipment_chases[chase_reference] = chase
            return self._chase_public(chase)
        except _Refusal as exc:
            return exc.payload

    @tool
    def update_shipment_chase(
        self,
        chase_reference: str,
        supplier_acknowledgment_reference: Optional[str] = None,
        lines: Optional[List[ParamObject]] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Amend an open chase's quantities, codes or wholesaler acknowledgment.

        Args:
            chase_reference: Open chase to amend, from list_shipment_chases.
            supplier_acknowledgment_reference: Replacement 855 document number.
            lines: Replacement per-line set with the same keys as open_shipment_chase;
                replaces every line and may not exceed the order line's quantity.
            note: Replacement operator note.

        Returns:
            dict: the amended chase with its appended updates history, or a refusal
            envelope. A RESOLVED or WITHDRAWN case is immutable here.
        """
        try:
            ref = _as_text(chase_reference, "chase_reference", "UNKNOWN_CHASE")
            chase = self.config.shipment_chases.get(ref)
            if chase is None:
                _refuse(
                    "UNKNOWN_CHASE", f"Chase {ref} does not exist.", "chase_reference"
                )
            if chase.status != "OPEN":
                _refuse(
                    "CHASE_NOT_OPEN",
                    f"Chase {ref} is {chase.status}; its quantities cannot be amended.",
                    "chase_reference",
                )
            po = self.config.purchase_orders.get(chase.po_reference)
            if po is None:
                _refuse(
                    "UNKNOWN_PURCHASE_ORDER",
                    f"Purchase order {chase.po_reference} does not exist.",
                    "chase_reference",
                )
            if (
                supplier_acknowledgment_reference is None
                and lines is None
                and note is None
            ):
                _refuse(
                    "NOTHING_TO_UPDATE",
                    "Supply at least one of supplier_acknowledgment_reference, lines or note.",
                    "chase_reference",
                )
            changes: List[ChaseUpdateChange] = []
            if supplier_acknowledgment_reference is not None:
                if not isinstance(supplier_acknowledgment_reference, str):
                    _refuse(
                        "INVALID_REFERENCE",
                        "supplier_acknowledgment_reference must be a string.",
                        "supplier_acknowledgment_reference",
                    )
                if supplier_acknowledgment_reference != (
                    chase.supplier_acknowledgment_reference
                ):
                    changes.append(
                        ChaseUpdateChange(
                            field="supplier_acknowledgment_reference",
                            po_line_number=0,
                            from_value=chase.supplier_acknowledgment_reference,
                            to_value=supplier_acknowledgment_reference,
                        )
                    )
            new_lines = chase.lines
            if lines is not None:
                new_lines = self._validate_chase_lines(po, po.term_code, lines)
                old_by_number = {l.po_line_number: l for l in chase.lines}
                for line in new_lines:
                    prior = old_by_number.get(line.po_line_number)
                    for label in (
                        "accepted_quantity",
                        "short_quantity",
                        "substituted_quantity",
                        "damaged_quantity",
                        "substitute_isbn13",
                        "substitute_edition_number",
                        "acknowledgment_code",
                        "condition_code",
                        "action",
                        "action_note",
                    ):
                        before = getattr(prior, label) if prior else None
                        after = getattr(line, label)
                        if before != after:
                            changes.append(
                                ChaseUpdateChange(
                                    field=label,
                                    po_line_number=line.po_line_number,
                                    from_value=None if before is None else str(before),
                                    to_value=None if after is None else str(after),
                                )
                            )
                if len(new_lines) < len(chase.lines):
                    kept = {l.po_line_number for l in new_lines}
                    for prior in chase.lines:
                        if prior.po_line_number not in kept:
                            changes.append(
                                ChaseUpdateChange(
                                    field="line_removed",
                                    po_line_number=prior.po_line_number,
                                    from_value=prior.isbn13,
                                    to_value=None,
                                )
                            )
            if note is not None:
                if not isinstance(note, str):
                    _refuse("INVALID_NOTE", "note must be a string or null.", "note")
                if note != chase.note:
                    changes.append(
                        ChaseUpdateChange(
                            field="note", po_line_number=0, from_value=chase.note, to_value=note
                        )
                    )
            if not changes:
                _refuse(
                    "NOTHING_TO_UPDATE",
                    "The supplied values match the stored chase; nothing would change.",
                    "chase_reference",
                )
            chase.supplier_acknowledgment_reference = (
                supplier_acknowledgment_reference
                if supplier_acknowledgment_reference is not None
                else chase.supplier_acknowledgment_reference
            )
            chase.lines = new_lines
            if note is not None:
                chase.note = note
            chase.updates.append(ChaseUpdate(updated_at=self._now(), changes=changes))
            return self._chase_public(chase)
        except _Refusal as exc:
            return exc.payload

    def _set_line_action(
        self, chase: ShipmentChase, line_number: int, action: str, note: Optional[str] = None
    ) -> None:
        for line in chase.lines:
            if line.po_line_number != line_number:
                continue
            prior = line.action
            line.action = action
            if note is not None:
                line.action_note = note
            if prior != action:
                chase.updates.append(
                    ChaseUpdate(
                        updated_at=self._now(),
                        changes=[
                            ChaseUpdateChange(
                                field="action",
                                po_line_number=line_number,
                                from_value=prior,
                                to_value=action,
                            )
                        ],
                    )
                )

    @tool
    def request_substitution_return(
        self,
        chase_reference: str,
        po_line_number: int,
        quantity: int,
        reason_code: str,
        credit_expected_usd: Optional[float] = None,
    ) -> dict:
        """Record a return-to-wholesaler request for substituted copies.

        Args:
            chase_reference: Chase holding the substitution, from list_shipment_chases.
            po_line_number: Chase line carrying the substituted copies.
            quantity: Whole copies to return, not more than the line's unreturned
                substituted quantity.
            reason_code: SUBSTITUTION-NOT-ADOPTED, DAMAGED, SHORT-SHIPMENT-CREDIT or OTHER.
            credit_expected_usd: Credit expected in USD with at most 2 decimals.

        Returns:
            dict: the REQUESTED return with its return_reference and the chase line's new
            action, or a refusal envelope. It changes no stock.
        """
        try:
            ref = _as_text(chase_reference, "chase_reference", "UNKNOWN_CHASE")
            chase = self.config.shipment_chases.get(ref)
            if chase is None:
                _refuse(
                    "UNKNOWN_CHASE", f"Chase {ref} does not exist.", "chase_reference"
                )
            if chase.status == "WITHDRAWN":
                _refuse(
                    "CHASE_WITHDRAWN",
                    f"Chase {ref} is WITHDRAWN; a withdrawn case cannot be returned against.",
                    "chase_reference",
                )
            number = _as_int(po_line_number, "po_line_number", "LINE_NOT_ON_PURCHASE_ORDER")
            target = None
            for line in chase.lines:
                if line.po_line_number == number:
                    target = line
                    break
            if target is None:
                _refuse(
                    "LINE_NOT_ON_PURCHASE_ORDER",
                    f"Chase {ref} has no line {number}; chased lines are "
                    f"{', '.join(str(l.po_line_number) for l in chase.lines)}.",
                    "po_line_number",
                )
            if target.substituted_quantity <= 0:
                _refuse(
                    "NO_SUBSTITUTION_ON_LINE",
                    f"Chase line {number} has no substituted copies to return.",
                    "po_line_number",
                )
            qty = _as_int(quantity, "quantity", "INVALID_QUANTITY")
            if qty < 1:
                _refuse(
                    "INVALID_QUANTITY",
                    "quantity must be at least 1 whole copy.",
                    "quantity",
                )
            available = target.substituted_quantity - self._live_returned(ref, number)
            if qty > available:
                _refuse(
                    "QUANTITY_EXCEEDS_SUBSTITUTED",
                    f"Quantity {qty} exceeds the {available} substituted copies on chase "
                    f"line {number} that are not already covered by a live return request.",
                    "quantity",
                )
            if reason_code not in SUPPLIER_RETURN_REASON_CODES:
                _refuse(
                    "INVALID_REASON_CODE",
                    f"reason_code must be one of "
                    f"{', '.join(SUPPLIER_RETURN_REASON_CODES)}.",
                    "reason_code",
                )
            credit = None
            if credit_expected_usd is not None:
                if isinstance(credit_expected_usd, bool) or not isinstance(
                    credit_expected_usd, (int, float)
                ):
                    _refuse(
                        "INVALID_CREDIT",
                        "credit_expected_usd must be a non-negative number with at most 2 "
                        "decimals.",
                        "credit_expected_usd",
                    )
                if credit_expected_usd < 0 or not _two_dp_ok(float(credit_expected_usd)):
                    _refuse(
                        "INVALID_CREDIT",
                        "credit_expected_usd must be a non-negative number with at most 2 "
                        "decimals.",
                        "credit_expected_usd",
                    )
                credit = _money(_dec(float(credit_expected_usd)))
            if target.substitute_isbn13 is None or target.substitute_edition_number is None:
                _refuse(
                    "NO_SUBSTITUTION_ON_LINE",
                    f"Chase line {number} does not record a substitute edition.",
                    "po_line_number",
                )
            return_reference = self._next_id(
                "return_sequence", "SR", self.config.supplier_returns
            )
            request = SupplierReturnRequest(
                return_reference=return_reference,
                po_reference=chase.po_reference,
                chase_reference=ref,
                po_line_number=number,
                isbn13=target.substitute_isbn13,
                edition_number=target.substitute_edition_number,
                quantity=qty,
                reason_code=reason_code,
                credit_expected_usd=credit,
                status="REQUESTED",
                requested_at=self._now(),
                withdrawn_at=None,
                withdrawal_reason_code=None,
            )
            self.config.supplier_returns[return_reference] = request
            self._set_line_action(chase, number, "RETURN-TO-SUPPLIER")
            out = request.model_dump()
            out["chase_line_action"] = target.action
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def withdraw_substitution_return(self, return_reference: str, reason_code: str) -> dict:
        """Withdraw a return request, e.g. once the alternate edition is approved.

        Args:
            return_reference: Return request to withdraw, from list_shipment_chases.
            reason_code: ALTERNATE-EDITION-APPROVED, WRONG-QUANTITY or WRONG-EDITION.

        Returns:
            dict: the WITHDRAWN request with withdrawal fields and the linked chase's new
            status and line action, or a refusal envelope.
        """
        try:
            ref = _as_text(return_reference, "return_reference", "UNKNOWN_RETURN")
            request = self.config.supplier_returns.get(ref)
            if request is None:
                _refuse(
                    "UNKNOWN_RETURN", f"Return request {ref} does not exist.", "return_reference"
                )
            if request.status != "REQUESTED":
                _refuse(
                    "RETURN_NOT_REQUESTED",
                    f"Return request {ref} is {request.status} and cannot be withdrawn.",
                    "return_reference",
                )
            if reason_code not in SUPPLIER_RETURN_WITHDRAWAL_REASON_CODES:
                _refuse(
                    "INVALID_REASON_CODE",
                    f"reason_code must be one of "
                    f"{', '.join(SUPPLIER_RETURN_WITHDRAWAL_REASON_CODES)}.",
                    "reason_code",
                )
            chase = self.config.shipment_chases.get(request.chase_reference)
            if chase is None:
                _refuse(
                    "UNKNOWN_CHASE",
                    f"Chase {request.chase_reference} does not exist.",
                    "return_reference",
                )
            if chase.status == "WITHDRAWN":
                _refuse(
                    "CHASE_WITHDRAWN",
                    f"Chase {chase.chase_reference} is WITHDRAWN; its return cannot be "
                    "withdrawn for acceptance.",
                    "return_reference",
                )
            new_action = "NO-ACTION"
            if reason_code == "ALTERNATE-EDITION-APPROVED":
                po = self.config.purchase_orders.get(chase.po_reference)
                term = po.term_code if po is not None else "FA26"
                if not self._alternate_approved(term, request.isbn13):
                    _refuse(
                        "ALTERNATE_NOT_APPROVED",
                        f"No CURRENT mirrored adoption line approves ISBN-13 "
                        f"{request.isbn13} (edition {request.edition_number}) as an "
                        "alternate; the substitution cannot be accepted.",
                        "reason_code",
                    )
                new_action = "ACCEPT-SUBSTITUTION"
            request.status = "WITHDRAWN"
            request.withdrawn_at = self._now()
            request.withdrawal_reason_code = reason_code
            self._set_line_action(
                chase,
                request.po_line_number,
                new_action,
                "alternate edition approved" if new_action == "ACCEPT-SUBSTITUTION" else None,
            )
            return {
                "return_reference": request.return_reference,
                "status": request.status,
                "withdrawn_at": request.withdrawn_at,
                "withdrawal_reason_code": request.withdrawal_reason_code,
                "chase_reference": chase.chase_reference,
                "chase_status": chase.status,
                "chase_line_action": new_action,
            }
        except _Refusal as exc:
            return exc.payload

    @tool
    def close_shipment_chase(self, chase_reference: str, note: Optional[str] = None) -> dict:
        """Resolve an open chase so a reconciliation has settled acceptance evidence.

        Args:
            chase_reference: Open chase to resolve, from list_shipment_chases.
            note: Optional closing note stored on the case.

        Returns:
            dict: the RESOLVED chase with closed_at, its lines and its return requests, or a
            refusal envelope when a substitution is still unsettled.
        """
        try:
            ref = _as_text(chase_reference, "chase_reference", "UNKNOWN_CHASE")
            chase = self.config.shipment_chases.get(ref)
            if chase is None:
                _refuse(
                    "UNKNOWN_CHASE", f"Chase {ref} does not exist.", "chase_reference"
                )
            if chase.status != "OPEN":
                _refuse(
                    "CHASE_NOT_OPEN",
                    f"Chase {ref} is {chase.status}; only an OPEN chase can be resolved.",
                    "chase_reference",
                )
            po = self.config.purchase_orders.get(chase.po_reference)
            term = po.term_code if po is not None else "FA26"
            for idx, line in enumerate(chase.lines):
                if line.substituted_quantity <= 0:
                    continue
                covered = self._live_returned(ref, line.po_line_number)
                settled = covered >= line.substituted_quantity
                if not settled:
                    if line.action != "ACCEPT-SUBSTITUTION":
                        _refuse(
                            "SUBSTITUTION_UNSETTLED",
                            f"Chase line {line.po_line_number} has "
                            f"{line.substituted_quantity} substituted copies with no return "
                            "request and no approved alternate; request a return or record "
                            "the acceptance before closing.",
                            f"lines[{idx}].substituted_quantity",
                        )
                    if not self._alternate_approved(term, line.substitute_isbn13 or ""):
                        _refuse(
                            "SUBSTITUTION_UNSETTLED",
                            f"Chase line {line.po_line_number} accepts a substitute that no "
                            "CURRENT mirrored adoption line approves; mirror the adoption "
                            "revision or request a return before closing.",
                            f"lines[{idx}].action",
                        )
            if note is not None and not isinstance(note, str):
                _refuse("INVALID_NOTE", "note must be a string or null.", "note")
            chase.status = "RESOLVED"
            chase.closed_at = self._now()
            if note is not None:
                chase.note = note
            return self._chase_public(chase)
        except _Refusal as exc:
            return exc.payload

    @tool
    def withdraw_shipment_chase(
        self, chase_reference: str, reason_code: str, note: Optional[str] = None
    ) -> dict:
        """Retire an open or resolved chase whose order, receipt or figures are wrong.

        A resolved case whose quantities were mis-keyed is retired the same way: its
        acceptance evidence stops counting and its receipt becomes chaseable again, so a
        corrected case can take over while the retired case stays readable.

        Args:
            chase_reference: OPEN or RESOLVED chase to withdraw, from
                list_shipment_chases.
            reason_code: WRONG-PURCHASE-ORDER, WRONG-RECEIPT or DUPLICATE-CHASE; retire a
                resolved case with mis-keyed quantities as WRONG-RECEIPT.
            note: Optional note explaining the withdrawal.

        Returns:
            dict: the WITHDRAWN chase with closed_at, withdrawal_reason_code and its full
            lines, updates and return requests, or a refusal envelope while a live return
            request or an ISSUED reconciliation still cites it.
        """
        try:
            ref = _as_text(chase_reference, "chase_reference", "UNKNOWN_CHASE")
            chase = self.config.shipment_chases.get(ref)
            if chase is None:
                _refuse(
                    "UNKNOWN_CHASE", f"Chase {ref} does not exist.", "chase_reference"
                )
            if chase.status not in ("OPEN", "RESOLVED"):
                _refuse(
                    "CHASE_NOT_OPEN",
                    f"Chase {ref} is {chase.status}; only an OPEN or RESOLVED chase can "
                    "be withdrawn.",
                    "chase_reference",
                )
            if reason_code not in CHASE_WITHDRAWAL_REASON_CODES:
                _refuse(
                    "INVALID_REASON_CODE",
                    f"reason_code must be one of "
                    f"{', '.join(CHASE_WITHDRAWAL_REASON_CODES)}.",
                    "reason_code",
                )
            for request in self._chase_returns(ref):
                if request.status == "REQUESTED":
                    _refuse(
                        "RETURN_REQUEST_STILL_LIVE",
                        f"Return request {request.return_reference} is still REQUESTED "
                        f"against chase {ref}; withdraw it first.",
                        "chase_reference",
                    )
            for rec in self.config.reconciliation_versions.values():
                if rec.status != "ISSUED":
                    continue
                cited = ref in {
                    source
                    for variance in rec.variance_lines
                    for source in variance.source_references
                } or (
                    chase.po_reference in rec.purchase_order_references
                    and any(line.isbn13 == rec.isbn13 for line in chase.lines)
                )
                if cited:
                    _refuse(
                        "CITED_BY_RECONCILIATION",
                        f"Reconciliation {rec.reconciliation_reference} cites chase {ref}; "
                        "withdraw or supersede that version before retiring the case.",
                        "chase_reference",
                    )
            if note is not None and not isinstance(note, str):
                _refuse("INVALID_NOTE", "note must be a string or null.", "note")
            prior_status = chase.status
            if prior_status == "RESOLVED":
                chase.updates.append(
                    ChaseUpdate(
                        updated_at=self._now(),
                        changes=[
                            ChaseUpdateChange(
                                field="status",
                                po_line_number=0,
                                from_value=f"RESOLVED closed_at {chase.closed_at}",
                                to_value="WITHDRAWN",
                            )
                        ],
                    )
                )
            else:
                chase.closed_at = self._now()
            chase.status = "WITHDRAWN"
            chase.withdrawal_reason_code = reason_code
            if note is not None:
                chase.note = note
            return self._chase_public(chase)
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_shipment_chases(
        self,
        status: Optional[str] = None,
        po_reference: Optional[str] = None,
        isbn13: Optional[str] = None,
        has_substitution: Optional[bool] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List shipment chases with their return requests, newest first.

        Args:
            status: OPEN, RESOLVED or WITHDRAWN; omit for all.
            po_reference: Restrict to chases on one purchase order.
            isbn13: Restrict to chases with a line for this ISBN-13.
            has_substitution: True returns only chases with substituted copies.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: total, limit, offset and shipment_chases, each with its full lines,
            amendment history and the supplier return requests attached to it.
        """
        try:
            lim, off = self._page_args(limit, offset)
            if status is not None and status not in CHASE_STATUSES:
                _refuse(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(CHASE_STATUSES)}.",
                    "status",
                )
            if has_substitution is not None and not isinstance(has_substitution, bool):
                _refuse(
                    "INVALID_TYPE",
                    "has_substitution must be true or false.",
                    "has_substitution",
                )
            rows = list(self.config.shipment_chases.values())
            if status is not None:
                rows = [c for c in rows if c.status == status]
            if po_reference is not None:
                rows = [c for c in rows if c.po_reference == po_reference]
            if isbn13 is not None:
                rows = [c for c in rows if any(l.isbn13 == isbn13 for l in c.lines)]
            if has_substitution is not None:
                rows = [
                    c
                    for c in rows
                    if any(l.substituted_quantity > 0 for l in c.lines)
                    == has_substitution
                ]
            rows.sort(key=lambda c: (c.opened_at, c.chase_reference), reverse=True)
            window = rows[off : off + lim]
            return {
                "total": len(rows),
                "limit": lim,
                "offset": off,
                "shipment_chases": [self._chase_public(c) for c in window],
            }
        except _Refusal as exc:
            return exc.payload

    # -- reconciliation ------------------------------------------------ #
    def _latest_issued_version(
        self, term: str, isbn: str
    ) -> Optional[ReconciliationVersion]:
        rows = [
            r
            for r in self.config.reconciliation_versions.values()
            if r.term_code == term and r.isbn13 == isbn and r.status == "ISSUED"
        ]
        if not rows:
            return None
        rows.sort(key=lambda r: r.version_number)
        return rows[-1]

    def _next_version_number(self, term: str, isbn: str) -> int:
        rows = [
            r.version_number
            for r in self.config.reconciliation_versions.values()
            if r.term_code == term and r.isbn13 == isbn
        ]
        return (max(rows) + 1) if rows else 1

    def _derive_reconciliation(self, term: str, isbn: str) -> dict:
        """Derive the reconciliation figures and diagnostics from live evidence."""
        mirror = self._adoption_for_edition(term, isbn)
        if mirror is None:
            _refuse(
                "EDITION_NOT_MIRRORED",
                f"No mirrored adoption line adopts ISBN-13 {isbn} for term {term}.",
                "isbn13",
            )
        stock = self._current_stock(term)
        orders = self._edition_orders(term, isbn)
        ordinary = [po for po in orders if po.replacement_of_po_reference is None]
        replacements = [po for po in orders if po.replacement_of_po_reference is not None]
        chases: List[ShipmentChase] = []
        for po in ordinary:
            chases.extend(self._po_chases(po.po_reference))
        resolved = [c for c in chases if c.status == "RESOLVED"]
        open_chases = [c for c in chases if c.status == "OPEN"]
        variants: List[str] = []
        if stock is not None:
            for line in stock.lines:
                if line.isbn13 == isbn and line.variant_code not in variants:
                    variants.append(line.variant_code)
        for po in ordinary:
            for line in po.lines:
                if line.isbn13 == isbn and line.variant_code not in variants:
                    variants.append(line.variant_code)
        variants.sort(key=lambda v: SELLABLE_VARIANTS.index(v))
        figures: List[dict] = []
        total_substituted = 0
        total_returned = 0
        total_accepted_substitution = 0
        total_accepted = 0
        total_ordered = 0
        for variant in variants:
            ordered = 0
            for po in ordinary:
                for line in po.lines:
                    if line.isbn13 == isbn and line.variant_code == variant:
                        ordered += line.ordered_quantity
            accepted = short = substituted = damaged = returned = 0
            for chase in resolved:
                po = self.config.purchase_orders.get(chase.po_reference)
                if po is None:
                    continue
                order_lines = {l.line_number: l for l in po.lines}
                for chase_line in chase.lines:
                    order_line = order_lines.get(chase_line.po_line_number)
                    if order_line is None:
                        continue
                    if order_line.isbn13 != isbn or order_line.variant_code != variant:
                        continue
                    accepted += chase_line.accepted_quantity
                    short += chase_line.short_quantity
                    substituted += chase_line.substituted_quantity
                    damaged += chase_line.damaged_quantity
                    if chase_line.substituted_quantity > 0:
                        covered = self._live_returned(
                            chase.chase_reference, chase_line.po_line_number
                        )
                        returned += covered
            on_hand = 0
            unfilled = 0
            if stock is not None:
                for line in stock.lines:
                    if line.isbn13 == isbn and line.variant_code == variant:
                        on_hand = line.on_hand_count
                        unfilled = line.unfilled_line_count
            figures.append(
                {
                    "variant_code": variant,
                    "ordered_quantity": ordered,
                    "accepted_quantity": accepted,
                    "short_quantity": max(0, ordered - accepted),
                    "substituted_quantity": substituted,
                    "damaged_quantity": damaged,
                    "returned_quantity": returned,
                    "on_hand_count": on_hand,
                    "unfilled_line_count": unfilled,
                }
            )
            total_ordered += ordered
            total_accepted += accepted
            total_substituted += substituted
            total_returned += returned
        for chase in resolved:
            po = self.config.purchase_orders.get(chase.po_reference)
            if po is None:
                continue
            order_lines = {l.line_number: l for l in po.lines}
            for chase_line in chase.lines:
                order_line = order_lines.get(chase_line.po_line_number)
                if order_line is None or order_line.isbn13 != isbn:
                    continue
                if chase_line.substituted_quantity <= 0:
                    continue
                if chase_line.action == "ACCEPT-SUBSTITUTION" and self._alternate_approved(
                    term, chase_line.substitute_isbn13 or ""
                ):
                    total_accepted_substitution += chase_line.substituted_quantity
        if total_substituted == 0:
            disposition = "NONE"
        elif total_returned >= total_substituted:
            disposition = "RETURNED"
        elif total_accepted_substitution >= total_substituted:
            disposition = "ACCEPTED"
        elif total_returned > 0:
            disposition = "RETURNED"
        else:
            disposition = "NONE"
        variances: List[VarianceLine] = []
        for row in figures:
            if row["short_quantity"] > 0:
                cited = [po.po_reference for po in ordinary]
                for chase in resolved:
                    if chase.po_reference in cited:
                        cited.append(chase.chase_reference)
                        cited.append(chase.delivery_receipt_reference)
                variances.append(
                    VarianceLine(
                        variance_code="SHORT-SHIPMENT",
                        quantity=row["short_quantity"],
                        explanation=(
                            f"{row['accepted_quantity']} of {row['ordered_quantity']} "
                            f"ordered {row['variant_code']} copies accepted; "
                            f"{row['short_quantity']} short and "
                            f"{row['substituted_quantity']} substituted."
                        ),
                        source_references=list(dict.fromkeys(cited)),
                    )
                )
        if total_returned > 0:
            refs: List[str] = []
            for chase in resolved:
                for request in self._chase_returns(chase.chase_reference):
                    if request.status == "REQUESTED" and request.isbn13 != isbn:
                        refs.append(chase.chase_reference)
                        refs.append(request.return_reference)
            variances.append(
                VarianceLine(
                    variance_code="SUBSTITUTION-NOT-ADOPTED",
                    quantity=total_returned,
                    explanation=(
                        f"{total_returned} substituted copies are outside the adopted "
                        f"edition count and are being returned to the wholesaler."
                    ),
                    source_references=list(dict.fromkeys(refs)),
                )
            )
        if total_accepted_substitution > 0:
            refs = []
            for chase in resolved:
                for chase_line in chase.lines:
                    if (
                        chase_line.action == "ACCEPT-SUBSTITUTION"
                        and chase_line.substitute_isbn13 != isbn
                        and self._alternate_approved(
                            term, chase_line.substitute_isbn13 or ""
                        )
                    ):
                        refs.append(chase.chase_reference)
            variances.append(
                VarianceLine(
                    variance_code="SUBSTITUTION-ACCEPTED",
                    quantity=total_accepted_substitution,
                    explanation=(
                        f"{total_accepted_substitution} substituted copies are accepted "
                        "under the current adoption approval; posting them as sellable "
                        "remains StockRoom's action."
                    ),
                    source_references=list(dict.fromkeys(refs)),
                )
            )
        receipt_correction_total = 0
        if stock is not None:
            for adjustment in stock.adjustment_lines:
                if adjustment.isbn13 != isbn:
                    continue
                if adjustment.reason_code == "DAMAGE":
                    variances.append(
                        VarianceLine(
                            variance_code="DAMAGED-IN-TRANSIT",
                            quantity=abs(adjustment.quantity_delta),
                            explanation=(
                                f"{abs(adjustment.quantity_delta)} copies recorded as "
                                f"damaged on adjustment {adjustment.adjustment_reference} "
                                f"sourced from {adjustment.source_reference}."
                            ),
                            source_references=[
                                stock.stock_position_version_reference,
                                adjustment.adjustment_reference,
                                adjustment.source_reference,
                            ],
                        )
                    )
                elif adjustment.reason_code == "RECEIPT-CORRECTION":
                    receipt_correction_total += adjustment.quantity_delta
                    variances.append(
                        VarianceLine(
                            variance_code="RECEIPT-CORRECTION",
                            quantity=adjustment.quantity_delta,
                            explanation=(
                                f"Receipt correction {adjustment.adjustment_reference} "
                                f"posts {adjustment.quantity_delta} copies from "
                                f"{adjustment.source_reference}."
                            ),
                            source_references=[
                                stock.stock_position_version_reference,
                                adjustment.adjustment_reference,
                                adjustment.source_reference,
                            ],
                        )
                    )
        if receipt_correction_total != total_accepted:
            variances.append(
                VarianceLine(
                    variance_code="STOCK-VARIANCE",
                    quantity=total_accepted - receipt_correction_total,
                    explanation=(
                        f"Receipt corrections on the cited stock version post "
                        f"{receipt_correction_total} copies while resolved chases evidence "
                        f"{total_accepted} accepted copies."
                    ),
                    source_references=[
                        stock.stock_position_version_reference if stock else "",
                    ],
                )
            )
        blocking: List[str] = []
        if open_chases:
            blocking.append("OPEN_CHASE")
        if self._latest_issued_version(term, isbn) is not None:
            blocking.append("EXISTING_ISSUED_VERSION")
        if stock is None:
            blocking.append("MISSING_STOCK_POSITION")
        standing = self._latest_issued_version(term, isbn)
        if standing is not None and stock is not None:
            cited = standing.stock_position_version_reference
            cited_version = self.config.stock_position_versions.get(cited)
            if cited_version is not None and cited_version.standing != "CURRENT":
                blocking.append("STALE_STOCK_POSITION")
        if mirror.standing != "CURRENT":
            blocking.append("ADOPTION_LINE_NOT_CURRENT")
        for chase in resolved:
            for chase_line in chase.lines:
                if chase_line.action != "ACCEPT-SUBSTITUTION":
                    continue
                if not self._alternate_approved(
                    term, chase_line.substitute_isbn13 or ""
                ):
                    blocking.append("ACCEPTED_SUBSTITUTION_NOT_APPROVED")
        shortfall = max(0, total_ordered - total_accepted)
        if shortfall > 0 and not replacements:
            blocking.append("MISSING_REPLACEMENT_PO")
        if total_ordered - total_accepted < 0:
            blocking.append("NEGATIVE_SHORTFALL")
        return {
            "mirror": mirror,
            "stock": stock,
            "ordinary": ordinary,
            "replacements": replacements,
            "resolved": resolved,
            "open_chases": open_chases,
            "figures": figures,
            "variances": variances,
            "disposition": disposition,
            "blocking": list(dict.fromkeys(blocking)),
            "shortfall": shortfall,
            "supplier_returns": sorted(
                {
                    request.return_reference
                    for chase in resolved
                    for request in self._chase_returns(chase.chase_reference)
                    if request.isbn13 != isbn
                }
            ),
        }

    @tool
    def preview_reconciliation(self, term_code: str, isbn13: str) -> dict:
        """Compute what a reconciliation would state and its blocking conditions.

        Args:
            term_code: Term of the workbook; FA26.
            isbn13: ISBN-13 of the adopted edition being reconciled.

        Returns:
            dict: derived per-variant figures, variance lines, the substitution
            disposition, blocking_codes and the replacement order candidates; nothing
            is stored and no state changes.
        """
        try:
            term = _as_text(term_code, "term_code", "UNSUPPORTED_TERM")
            if term not in TERMS:
                _refuse(
                    "UNSUPPORTED_TERM",
                    f"term_code must be one of {', '.join(TERMS)}.",
                    "term_code",
                )
            isbn = _as_text(isbn13, "isbn13")
            derived = self._derive_reconciliation(term, isbn)
            stock = derived["stock"]
            return {
                "term_code": term,
                "isbn13": isbn,
                "edition_number": derived["mirror"].edition_number,
                "stock_position_version_reference": (
                    stock.stock_position_version_reference if stock else None
                ),
                "purchase_order_references": [
                    po.po_reference for po in derived["ordinary"]
                ],
                "replacement_po_candidates": [
                    po.po_reference for po in derived["replacements"]
                ],
                "supplier_return_references": derived["supplier_returns"],
                "substitution_disposition": derived["disposition"],
                "blocking_codes": derived["blocking"],
                "lines": derived["figures"],
                "variance_lines": [v.model_dump() for v in derived["variances"]],
            }
        except _Refusal as exc:
            return exc.payload

    def _issue_version(
        self,
        term: str,
        isbn: str,
        replacement_po_reference: Optional[str],
        note: Optional[str],
        supersedes: Optional[ReconciliationVersion],
        reason_code: Optional[str],
    ) -> ReconciliationVersion:
        derived = self._derive_reconciliation(term, isbn)
        mirror = derived["mirror"]
        stock = derived["stock"]
        if mirror.standing != "CURRENT":
            _refuse(
                "ADOPTION_LINE_NOT_CURRENT",
                f"Adoption line {mirror.adoption_line_reference} has no CURRENT revision "
                f"for ISBN-13 {isbn}; mirror the CourseShelf revision first.",
                "isbn13",
            )
        if stock is None:
            _refuse(
                "STALE_STOCK_POSITION",
                f"No stock position version is mirrored for term {term}; mirror one with "
                "record_stock_position_version.",
                "term_code",
            )
        if stock.standing != "CURRENT":
            _refuse(
                "STALE_STOCK_POSITION",
                f"The latest mirrored stock position version "
                f"{stock.stock_position_version_reference} is {stock.standing}.",
                "term_code",
            )
        if derived["open_chases"]:
            chase = derived["open_chases"][0]
            _refuse(
                "OPEN_CHASE_UNSETTLED",
                f"Chase {chase.chase_reference} on purchase order {chase.po_reference} is "
                "still OPEN; settle or withdraw it before reconciling.",
                "isbn13",
            )
        if "ACCEPTED_SUBSTITUTION_NOT_APPROVED" in derived["blocking"]:
            _refuse(
                "ACCEPTED_SUBSTITUTION_NOT_APPROVED",
                "A resolved chase accepts a substitute edition that no CURRENT mirrored "
                "adoption line approves; mirror the adoption revision or request a return.",
                "isbn13",
            )
        if "NEGATIVE_SHORTFALL" in derived["blocking"]:
            _refuse(
                "NEGATIVE_SHORTFALL",
                "Accepted copies exceed the ordered copies for this edition; correct the "
                "order or the chase before reconciling.",
                "isbn13",
            )
        ordinary_refs = [po.po_reference for po in derived["ordinary"]]
        replacement_refs = [po.po_reference for po in derived["replacements"]]
        chosen: Optional[str] = None
        if replacement_po_reference is not None:
            chosen = _as_text(replacement_po_reference, "replacement_po_reference")
            po = self.config.purchase_orders.get(chosen)
            if po is None or po.status != "ISSUED":
                _refuse(
                    "INVALID_REPLACEMENT_REFERENCE",
                    f"replacement_po_reference {chosen} is not an ISSUED purchase order.",
                    "replacement_po_reference",
                )
            if chosen in ordinary_refs:
                _refuse(
                    "INVALID_REPLACEMENT_REFERENCE",
                    f"Purchase order {chosen} is already cited as an ordinary order and "
                    "cannot also be the replacement order.",
                    "replacement_po_reference",
                )
            if po.adoption_line_reference != mirror.adoption_line_reference:
                _refuse(
                    "INVALID_REPLACEMENT_REFERENCE",
                    f"Purchase order {chosen} is not on adoption line "
                    f"{mirror.adoption_line_reference}.",
                    "replacement_po_reference",
                )
            if not any(l.isbn13 == isbn for l in po.lines):
                _refuse(
                    "INVALID_REPLACEMENT_REFERENCE",
                    f"Purchase order {chosen} has no line for ISBN-13 {isbn}.",
                    "replacement_po_reference",
                )
        elif derived["shortfall"] > 0:
            _refuse(
                "MISSING_REPLACEMENT_PO",
                f"The shortfall is {derived['shortfall']} copies; issue a replacement "
                "purchase order for the same edition and pass its reference as "
                f"replacement_po_reference (candidates: "
                f"{', '.join(replacement_refs) if replacement_refs else 'none'}).",
                "replacement_po_reference",
            )
        if note is not None and not isinstance(note, str):
            _refuse("INVALID_NOTE", "note must be a string or null.", "note")
        reference = self._next_id(
            "reconciliation_sequence", "REC", self.config.reconciliation_versions
        )
        version = ReconciliationVersion(
            reconciliation_reference=reference,
            version_number=self._next_version_number(term, isbn),
            term_code=term,
            isbn13=isbn,
            edition_number=mirror.edition_number,
            stock_position_version_reference=stock.stock_position_version_reference,
            purchase_order_references=ordinary_refs,
            replacement_purchase_order_references=replacement_refs,
            replacement_po_reference=chosen,
            supplier_return_references=derived["supplier_returns"],
            substitution_disposition=derived["disposition"],
            status="ISSUED",
            issued_at=self._now(),
            supersedes_reconciliation_reference=(
                supersedes.reconciliation_reference if supersedes is not None else None
            ),
            superseded_by_reconciliation_reference=None,
            reason_code=reason_code,
            note=note,
            lines=[ReconciliationLine(**row) for row in derived["figures"]],
            variance_lines=derived["variances"],
        )
        if supersedes is not None:
            supersedes.status = "SUPERSEDED"
            supersedes.superseded_by_reconciliation_reference = reference
            supersedes.reason_code = reason_code
        self.config.reconciliation_versions[reference] = version
        return version

    @tool
    def issue_reconciliation_version(
        self,
        term_code: str,
        isbn13: str,
        replacement_po_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Issue the numbered, immutable reconciliation for one term and edition.

        Args:
            term_code: Term of the statement; FA26.
            isbn13: ISBN-13 of the adopted edition being reconciled.
            replacement_po_reference: Issued replacement order covering the shortfall;
                required when the shortfall is positive, from list_purchase_orders.
            note: Optional operator note stored on the version.

        Returns:
            dict: the ISSUED version with frozen figures, cited stock version, order and
            return references, variance lines and disposition, or a refusal envelope.
        """
        try:
            term = _as_text(term_code, "term_code", "UNSUPPORTED_TERM")
            if term not in TERMS:
                _refuse(
                    "UNSUPPORTED_TERM",
                    f"term_code must be one of {', '.join(TERMS)}.",
                    "term_code",
                )
            isbn = _as_text(isbn13, "isbn13")
            standing = self._latest_issued_version(term, isbn)
            if standing is not None:
                _refuse(
                    "EXISTING_ISSUED_VERSION",
                    f"Reconciliation {standing.reconciliation_reference} already stands for "
                    f"term {term} ISBN-13 {isbn}; replace it with "
                    "supersede_reconciliation_version.",
                    "isbn13",
                )
            version = self._issue_version(
                term, isbn, replacement_po_reference, note, None, None
            )
            return version.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def supersede_reconciliation_version(
        self,
        reconciliation_reference: str,
        reason_code: str,
        replacement_po_reference: Optional[str] = None,
        note: Optional[str] = None,
    ) -> dict:
        """Replace a standing reconciliation with the next numbered version.

        Args:
            reconciliation_reference: ISSUED version to replace, from
                list_reconciliation_versions.
            reason_code: NEW-STOCK-POSITION or ADOPTION-REVISION.
            replacement_po_reference: Issued replacement order to attach to the successor.
            note: Optional note on the successor version.

        Returns:
            dict: the new ISSUED version naming its predecessor and reason, plus
            predecessor_status, or a refusal envelope. The predecessor stays readable.
        """
        try:
            ref = _as_text(
                reconciliation_reference, "reconciliation_reference", "UNKNOWN_RECONCILIATION"
            )
            prior = self.config.reconciliation_versions.get(ref)
            if prior is None:
                _refuse(
                    "UNKNOWN_RECONCILIATION",
                    f"Reconciliation {ref} does not exist.",
                    "reconciliation_reference",
                )
            if prior.status != "ISSUED":
                _refuse(
                    "RECONCILIATION_NOT_ISSUED",
                    f"Reconciliation {ref} is {prior.status}; only an ISSUED version can "
                    "be superseded.",
                    "reconciliation_reference",
                )
            if reason_code not in SUPERSEDE_REASON_CODES:
                _refuse(
                    "INVALID_REASON_CODE",
                    f"reason_code must be one of "
                    f"{', '.join(SUPERSEDE_REASON_CODES)}.",
                    "reason_code",
                )
            stock = self._current_stock(prior.term_code)
            if reason_code == "NEW-STOCK-POSITION":
                cited = self.config.stock_position_versions.get(
                    prior.stock_position_version_reference
                )
                cited_number = cited.version_number if cited is not None else 0
                if stock is None or stock.version_number <= cited_number:
                    current = (
                        stock.stock_position_version_reference if stock else "none"
                    )
                    _refuse(
                        "STALE_STOCK_POSITION",
                        f"Reason NEW-STOCK-POSITION requires a mirrored stock position "
                        f"version newer than "
                        f"{prior.stock_position_version_reference}; the current version "
                        f"is {current}.",
                        "reason_code",
                    )
            else:
                mirror = self._adoption_for_edition(prior.term_code, prior.isbn13)
                if (
                    mirror is None
                    or mirror.standing != "CURRENT"
                    or mirror.mirrored_at <= prior.issued_at
                ):
                    _refuse(
                        "ADOPTION_REVISION_REQUIRED",
                        f"Reason ADOPTION-REVISION requires a CURRENT adoption mirror "
                        f"recorded after {prior.issued_at}; mirror the CourseShelf revision "
                        "with record_adoption_line first.",
                        "reason_code",
                    )
            version = self._issue_version(
                prior.term_code,
                prior.isbn13,
                replacement_po_reference,
                note,
                prior,
                reason_code,
            )
            out = version.model_dump()
            out["predecessor_status"] = prior.status
            return out
        except _Refusal as exc:
            return exc.payload

    @tool
    def withdraw_reconciliation_version(
        self,
        reconciliation_reference: str,
        reason_code: str,
        note: Optional[str] = None,
    ) -> dict:
        """Retire a wrongly issued reconciliation without naming a successor.

        Args:
            reconciliation_reference: ISSUED version to retire, from
                list_reconciliation_versions.
            reason_code: WRONG-EDITION or WRONG-STOCK-VERSION.
            note: Optional note explaining the withdrawal.

        Returns:
            dict: the WITHDRAWN version with its frozen figures still readable, or a
            refusal envelope. Stock, orders and chases are unchanged.
        """
        try:
            ref = _as_text(
                reconciliation_reference, "reconciliation_reference", "UNKNOWN_RECONCILIATION"
            )
            record = self.config.reconciliation_versions.get(ref)
            if record is None:
                _refuse(
                    "UNKNOWN_RECONCILIATION",
                    f"Reconciliation {ref} does not exist.",
                    "reconciliation_reference",
                )
            if record.status != "ISSUED":
                _refuse(
                    "RECONCILIATION_NOT_ISSUED",
                    f"Reconciliation {ref} is {record.status} and cannot be withdrawn.",
                    "reconciliation_reference",
                )
            if reason_code not in WITHDRAW_REASON_CODES:
                _refuse(
                    "INVALID_REASON_CODE",
                    f"reason_code must be one of "
                    f"{', '.join(WITHDRAW_REASON_CODES)}.",
                    "reason_code",
                )
            if note is not None and not isinstance(note, str):
                _refuse("INVALID_NOTE", "note must be a string or null.", "note")
            record.status = "WITHDRAWN"
            record.reason_code = reason_code
            if note is not None:
                record.note = note
            return record.model_dump()
        except _Refusal as exc:
            return exc.payload

    @tool
    def list_reconciliation_versions(
        self,
        term_code: Optional[str] = None,
        isbn13: Optional[str] = None,
        status: Optional[str] = None,
        stock_position_version_reference: Optional[str] = None,
        limit: Optional[int] = None,
        offset: Optional[int] = None,
    ) -> dict:
        """List reconciliation versions, newest version first.

        Args:
            term_code: Restrict to one term; FA26.
            isbn13: Restrict to one reconciled edition.
            status: ISSUED, SUPERSEDED or WITHDRAWN; omit for all.
            stock_position_version_reference: Restrict to versions citing this stock version.
            limit: Page size, 1-200; defaults to 50.
            offset: Number of records to skip; defaults to 0.

        Returns:
            dict: total, limit, offset and reconciliation_versions, each with its frozen
            figures, variance lines, cited references and supersession chain.
        """
        try:
            lim, off = self._page_args(limit, offset)
            if status is not None and status not in RECONCILIATION_STATUSES:
                _refuse(
                    "INVALID_STATUS",
                    f"status must be one of {', '.join(RECONCILIATION_STATUSES)}.",
                    "status",
                )
            rows = list(self.config.reconciliation_versions.values())
            if term_code is not None:
                rows = [r for r in rows if r.term_code == term_code]
            if isbn13 is not None:
                rows = [r for r in rows if r.isbn13 == isbn13]
            if status is not None:
                rows = [r for r in rows if r.status == status]
            if stock_position_version_reference is not None:
                rows = [
                    r
                    for r in rows
                    if r.stock_position_version_reference
                    == stock_position_version_reference
                ]
            rows.sort(
                key=lambda r: (
                    r.term_code,
                    r.isbn13,
                    r.version_number,
                    r.reconciliation_reference,
                ),
                reverse=True,
            )
            window = rows[off : off + lim]
            return {
                "total": len(rows),
                "limit": lim,
                "offset": off,
                "reconciliation_versions": [r.model_dump() for r in window],
            }
        except _Refusal as exc:
            return exc.payload


TOOL_CLASS = BuyerDesk
