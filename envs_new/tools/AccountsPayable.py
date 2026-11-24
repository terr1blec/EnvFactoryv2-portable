"""AccountsPayable - MapleAdvisory's AP specialist console.

Vendor invoices and employee reimbursements for the September 2026 close:
purchase evidence, three-way matching, approval, reimbursement-batch intake,
payment-batch scheduling and export, Treasury confirmation intake and AP aging
export.  AP does not custody bank funds.
"""

import math
import re
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Literal, Optional
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field

from src.utils.decorator import tool

CENT = Decimal("0.01")
QTY_STEP = Decimal("0.0001")
MAX_MONEY = Decimal("1000000000.00")
MAX_QTY = Decimal("1000000")
EASTERN = ZoneInfo("America/New_York")
OPENING_TIME = "2026-10-01T13:00:00+00:00"
CLOSE_PERIOD = "2026-09"
CLOSE_MONTH_START = date(2026, 9, 1)
CLOSE_MONTH_END = date(2026, 9, 30)


# --------------------------------------------------------------------------
# refusals and argument helpers
# --------------------------------------------------------------------------
class _Refusal(Exception):
    """A controlled refusal carrying the native error envelope."""

    def __init__(self, code: str, message: str, field: Optional[str] = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.field = field

    def envelope(self) -> dict:
        body = {"code": self.code, "message": self.message}
        if self.field:
            body["field"] = self.field
        return {"error": body}


def _amount(value) -> Decimal:
    """Read a stored monetary value back as an exact 2dp Decimal."""
    return Decimal(str(value)).quantize(CENT, rounding=ROUND_HALF_UP)


def _qtyv(value) -> Decimal:
    """Read a stored quantity back as an exact Decimal."""
    return Decimal(str(value))


def _money_in(value, field: str, allow_zero: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_AMOUNT",
            f"{field} must be a numeric USD amount with at most two decimals.",
            field,
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal("INVALID_AMOUNT", f"{field} must be a finite USD amount.", field)
    dec = Decimal(str(value)) if isinstance(value, float) else Decimal(int(value))
    if dec != dec.quantize(CENT):
        raise _Refusal(
            "INVALID_AMOUNT",
            f"{field} must have at most two decimal places; received {value!r}.",
            field,
        )
    if abs(dec) > MAX_MONEY:
        raise _Refusal(
            "INVALID_AMOUNT",
            f"{field} must be between -1000000000.00 and 1000000000.00.",
            field,
        )
    if allow_zero:
        if dec < 0:
            raise _Refusal("INVALID_AMOUNT", f"{field} must not be negative.", field)
    elif dec <= 0:
        raise _Refusal("INVALID_AMOUNT", f"{field} must be greater than 0.00.", field)
    return dec


def _qty_in(value, field: str) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise _Refusal(
            "INVALID_QUANTITY", f"{field} must be a numeric quantity.", field
        )
    if isinstance(value, float) and not math.isfinite(value):
        raise _Refusal("INVALID_QUANTITY", f"{field} must be a finite quantity.", field)
    dec = Decimal(str(value)) if isinstance(value, float) else Decimal(int(value))
    if dec != dec.quantize(QTY_STEP):
        raise _Refusal(
            "INVALID_QUANTITY",
            f"{field} must have at most four decimal places; received {value!r}.",
            field,
        )
    if dec <= 0:
        raise _Refusal("INVALID_QUANTITY", f"{field} must be greater than 0.", field)
    if dec > MAX_QTY:
        raise _Refusal("INVALID_QUANTITY", f"{field} must be at most 1000000.", field)
    return dec


def _str_in(value, field: str) -> str:
    if not isinstance(value, str):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be a string.", field)
    if not value.strip():
        raise _Refusal("INVALID_ARGUMENT", f"{field} must not be empty.", field)
    return value


def _date_in(value, field: str) -> date:
    if not isinstance(value, str):
        raise _Refusal(
            "INVALID_DATE", f"{field} must be a calendar date string, YYYY-MM-DD.", field
        )
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise _Refusal(
            "INVALID_DATE", f"{field} must be a calendar date, YYYY-MM-DD; received {value!r}.", field
        )
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise _Refusal(
            "INVALID_DATE", f"{field} is not a real calendar date: {value!r}.", field
        )


def _int_in(value, field: str, minimum: int = 1) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _Refusal("INVALID_ARGUMENT", f"{field} must be an integer.", field)
    if value < minimum:
        raise _Refusal(
            "INVALID_ARGUMENT", f"{field} must be an integer >= {minimum}.", field
        )
    return value


def _parse_instant(value) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        raise _Refusal(
            "INVALID_CLOCK", "current_time must be an ISO 8601 instant.", "current_time"
        )
    if parsed.tzinfo is None:
        raise _Refusal(
            "INVALID_CLOCK", "current_time must be timezone-aware.", "current_time"
        )
    return parsed


# --------------------------------------------------------------------------
# schema
# --------------------------------------------------------------------------
class Vendor(BaseModel):
    vendor_id: str = Field(description="Exact case-sensitive vendor ID, e.g. V-0031 or V-0044.")
    name: str = Field(description="Vendor display name.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(
        default="ACTIVE", description="Vendor reference status; ACTIVE vendors can be invoiced."
    )
    default_currency: str = Field(default="USD", description="Vendor default currency, USD.")


class Employee(BaseModel):
    employee_id: str = Field(description="Exact case-sensitive employee ID, e.g. EMP-0142.")
    name: str = Field(description="Employee display name.")
    status: Literal["ACTIVE", "INACTIVE"] = Field(
        default="ACTIVE", description="Employee reference status; ACTIVE employees can be reimbursed."
    )


class BankAccount(BaseModel):
    account_id: str = Field(description="Exact account ID; BANK-OPER-01 is the only funding account.")
    currency: str = Field(default="USD", description="Account currency, USD.")
    purpose: str = Field(default="MapleAdvisory operating account", description="Account purpose.")


class POLine(BaseModel):
    po_line_id: str = Field(description="AP-generated purchase-order line ID.")
    description: str = Field(description="Ordered item or service description.")
    quantity: float = Field(description="Ordered quantity, decimal, at most four decimals.")
    unit_price: float = Field(description="USD unit price, two decimals.")
    amount: float = Field(description="Quantity x unit price, USD rounded half-up to two decimals.")


class PurchaseOrder(BaseModel):
    po_id: str = Field(description="AP-generated purchase-order ID, e.g. PO-2026-0001.")
    vendor_id: str = Field(description="Vendor receiving the order.")
    po_date: str = Field(description="Calendar order date, YYYY-MM-DD.")
    currency: str = Field(default="USD", description="Order currency, USD.")
    status: Literal["OPEN"] = Field(default="OPEN", description="Purchase-order status; stays OPEN.")
    lines: List[POLine] = Field(default_factory=list, description="Ordered lines with amounts.")


class ReceiptLine(BaseModel):
    po_line_id: str = Field(description="Purchase-order line received against.")
    quantity_received: float = Field(description="Accepted quantity, decimal, greater than zero.")


class PurchaseReceipt(BaseModel):
    receipt_id: str = Field(description="AP-generated receipt ID, e.g. PR-2026-0001.")
    po_id: str = Field(description="Purchase order received against.")
    received_date: str = Field(description="Calendar receipt date, YYYY-MM-DD.")
    status: Literal["POSTED", "VOID"] = Field(
        default="POSTED", description="POSTED receipts support matching; VOID receipts do not."
    )
    lines: List[ReceiptLine] = Field(default_factory=list, description="Received quantities per PO line.")


class InvoiceLine(BaseModel):
    line_id: str = Field(description="Invoice line ID, derived from the invoice version.")
    po_line_id: Optional[str] = Field(
        default=None, description="Matched purchase-order line ID, or null for a non-PO invoice."
    )
    description: str = Field(description="Invoiced item or service description.")
    quantity: float = Field(description="Invoiced quantity, decimal, at most four decimals.")
    unit_price: float = Field(description="Invoiced USD unit price, two decimals.")
    amount: float = Field(description="Quantity x unit price, USD rounded half-up to two decimals.")


class VendorInvoice(BaseModel):
    invoice_id: str = Field(description="Exact local payable ID, e.g. VINV-2026-0442.")
    version: int = Field(description="Positive version; the highest version supplies the open balance.")
    vendor_id: str = Field(description="Supported vendor from reference data.")
    vendor_invoice_number: str = Field(
        description="Vendor invoice number, unique among current non-void invoices for the vendor."
    )
    invoice_date: str = Field(description="Calendar invoice date, YYYY-MM-DD.")
    due_date: str = Field(description="Calendar due date, YYYY-MM-DD.")
    currency: str = Field(default="USD", description="Invoice currency, USD.")
    lines: List[InvoiceLine] = Field(default_factory=list, description="Invoice lines with computed amounts.")
    total_amount: float = Field(description="Sum of line amounts, USD two decimals.")
    match_status: Literal["NO_PO", "MATCHED", "VARIANCE", "MISSING_RECEIPT"] = Field(
        description="Three-way match result; NO_PO means no purchase-order evidence."
    )
    approval_status: Literal["PENDING", "APPROVED", "HELD", "VOID"] = Field(
        description="Approval state; only APPROVED invoices are payable."
    )
    payment_status: Literal["UNPAID", "PARTIALLY_PAID", "PAID"] = Field(
        default="UNPAID", description="Local payment state driven by SETTLED confirmations."
    )
    paid_amount: float = Field(default=0.0, description="USD applied by SETTLED payment-batch lines.")
    open_amount: float = Field(description="USD still payable; zero for VOID or fully paid invoices.")
    received_at: str = Field(description="Timezone-aware ISO instant when AP recorded the version.")
    approved_at: Optional[str] = Field(default=None, description="ISO instant of approval, or null.")
    hold_reason: Optional[str] = Field(default=None, description="Reason the version is HELD, or null.")
    override_reason: Optional[str] = Field(
        default=None, description="Documented reason allowing approval of a variance, or null."
    )


class ReceivedReimbursementBatch(BaseModel):
    batch_id: str = Field(description="Exact reimbursement batch ID from ExpenseReview.")
    version: int = Field(description="Received version; the highest received non-terminal version is current.")
    report_id: str = Field(description="ExpenseReview report ID, preserved as received.")
    employee_id: str = Field(description="Supported employee payee.")
    reimbursement_total: float = Field(description="USD amount to reimburse, preserved verbatim.")
    currency: str = Field(default="USD", description="Wire currency, USD.")
    payment_method: Literal["ACH", "CHECK"] = Field(description="Wire payment method.")
    pay_date: str = Field(description="Calendar scheduled pay date, YYYY-MM-DD; retained when VOID.")
    status: Literal["APPROVED", "VOID"] = Field(description="Wire status; VOID is terminal.")
    received_at: str = Field(description="Timezone-aware ISO instant when AP imported the version.")
    payment_state: Literal["UNPAID", "PAID"] = Field(
        default="UNPAID", description="Local payment state; never rewrites the wire status."
    )


class PaymentLine(BaseModel):
    payment_id: str = Field(description="Payment line ID, unique within the batch.")
    payee_type: Literal["EMPLOYEE", "VENDOR"] = Field(description="Payee type of the line.")
    payee_id: str = Field(description="Employee ID or vendor ID paid by the line.")
    amount: float = Field(description="USD line amount, two decimals.")
    reference_id: str = Field(description="Reimbursement batch ID or vendor invoice ID this line pays.")


class PaymentBatch(BaseModel):
    batch_id: str = Field(description="Exact payment-batch business ID.")
    version: int = Field(description="Positive version; the highest version is locally current.")
    payment_date: str = Field(description="Calendar scheduled payment date, YYYY-MM-DD.")
    currency: str = Field(default="USD", description="Wire currency, USD.")
    total_amount: float = Field(description="Sum of line amounts; 0.00 for CANCELLED.")
    payment_count: int = Field(description="Number of lines; 0 for CANCELLED.")
    funding_account: str = Field(description="Funding bank account; BANK-OPER-01 only.")
    status: Literal["READY", "CANCELLED"] = Field(description="Wire status of this version.")
    lines: List[PaymentLine] = Field(default_factory=list, description="Exact wire payment lines.")
    transmission_state: Literal["UNSENT", "SENT"] = Field(
        description="Local transmission state to TreasuryOperations."
    )
    settlement_state: Literal["OPEN", "SETTLED", "RETURNED", "CANCELLED", "EXCEPTION"] = Field(
        description="Local settlement state driven by Treasury confirmations."
    )
    exported_at: Optional[str] = Field(default=None, description="ISO instant of the latest export, or null.")
    settlement_exception: Optional[str] = Field(
        default=None, description="Reason a SETTLED confirmation could not be allocated line by line."
    )


class PaymentConfirmation(BaseModel):
    batch_id: str = Field(description="Payment batch confirmed by TreasuryOperations.")
    version: int = Field(description="Exact payment-batch version confirmed.")
    confirmation_id: str = Field(description="Exact Treasury confirmation ID.")
    payment_date: str = Field(description="Calendar bank payment date, YYYY-MM-DD.")
    currency: str = Field(default="USD", description="Wire currency, USD.")
    total_paid: float = Field(description="USD actually debited; 0.00 when RETURNED.")
    payment_count: int = Field(description="Payment count reported by Treasury.")
    bank_reference: str = Field(description="Treasury bank reference.")
    status: Literal["SETTLED", "RETURNED"] = Field(description="Wire confirmation status.")
    received_at: str = Field(description="Timezone-aware ISO instant when AP imported the confirmation.")


class APAgingSnapshot(BaseModel):
    aging_id: str = Field(description="AP-YYYY-MM, e.g. AP-2026-09.")
    version: int = Field(description="Snapshot version; the highest version is current.")
    period: str = Field(description="YYYY-MM period in America/New_York.")
    as_of_date: str = Field(description="Calendar aging date, YYYY-MM-DD.")
    currency: str = Field(default="USD", description="Snapshot currency, USD.")
    total_ap: float = Field(description="Sum of the four aging buckets, USD two decimals.")
    current_amount: float = Field(description="USD not yet due at as_of_date.")
    days_30: float = Field(description="USD 1-30 days past due.")
    days_60: float = Field(description="USD 31-60 days past due.")
    days_90_plus: float = Field(description="USD 61+ days past due residual.")
    status: Literal["FINAL", "SUPERSEDED"] = Field(description="Currentness of this snapshot version.")
    created_at: str = Field(description="Timezone-aware ISO instant when the snapshot was exported.")


# --------------------------------------------------------------------------
# opening fixtures
# --------------------------------------------------------------------------
def _seed_vendors() -> Dict[str, Vendor]:
    return {
        "V-0031": Vendor(
            vendor_id="V-0031",
            name="Piedmont Research Partners",
            status="ACTIVE",
            default_currency="USD",
        ),
        "V-0044": Vendor(
            vendor_id="V-0044",
            name="Carolina Cloud Services",
            status="ACTIVE",
            default_currency="USD",
        ),
    }


def _seed_employees() -> Dict[str, Employee]:
    return {
        "EMP-0142": Employee(employee_id="EMP-0142", name="Jordan Ellis", status="ACTIVE"),
        "EMP-0207": Employee(employee_id="EMP-0207", name="Priya Raman", status="ACTIVE"),
    }


def _seed_bank_accounts() -> Dict[str, BankAccount]:
    return {
        "BANK-OPER-01": BankAccount(
            account_id="BANK-OPER-01",
            currency="USD",
            purpose="MapleAdvisory operating account",
        )
    }


def _seed_vendor_invoices() -> Dict[str, List[VendorInvoice]]:
    return {
        "VINV-2026-0442": [
            VendorInvoice(
                invoice_id="VINV-2026-0442",
                version=1,
                vendor_id="V-0031",
                vendor_invoice_number="PRP-2026-4471",
                invoice_date="2026-09-15",
                due_date="2026-10-09",
                currency="USD",
                lines=[
                    InvoiceLine(
                        line_id="VIL-0001-01",
                        po_line_id=None,
                        description="September research advisory services",
                        quantity=1.0,
                        unit_price=18400.0,
                        amount=18400.0,
                    )
                ],
                total_amount=18400.0,
                match_status="NO_PO",
                approval_status="APPROVED",
                payment_status="UNPAID",
                paid_amount=0.0,
                open_amount=18400.0,
                received_at="2026-09-30T14:05:00Z",
                approved_at="2026-09-30T14:20:00Z",
                hold_reason=None,
                override_reason=None,
            )
        ]
    }


def _seed_reimbursement_batches() -> Dict[str, List[ReceivedReimbursementBatch]]:
    return {
        "RB-2026-0907": [
            ReceivedReimbursementBatch(
                batch_id="RB-2026-0907",
                version=1,
                report_id="ER-2026-0907",
                employee_id="EMP-0142",
                reimbursement_total=525.2,
                currency="USD",
                payment_method="ACH",
                pay_date="2026-10-09",
                status="APPROVED",
                received_at="2026-09-30T16:00:00Z",
                payment_state="UNPAID",
            )
        ]
    }


def _seed_payment_batches() -> Dict[str, List[PaymentBatch]]:
    return {
        "PB-2026-1001": [
            PaymentBatch(
                batch_id="PB-2026-1001",
                version=1,
                payment_date="2026-10-09",
                currency="USD",
                total_amount=18925.2,
                payment_count=2,
                funding_account="BANK-OPER-01",
                status="READY",
                lines=[
                    PaymentLine(
                        payment_id="PAY-2026-1001-01",
                        payee_type="EMPLOYEE",
                        payee_id="EMP-0142",
                        amount=525.2,
                        reference_id="RB-2026-0907",
                    ),
                    PaymentLine(
                        payment_id="PAY-2026-1001-02",
                        payee_type="VENDOR",
                        payee_id="V-0031",
                        amount=18400.0,
                        reference_id="VINV-2026-0442",
                    ),
                ],
                transmission_state="UNSENT",
                settlement_state="OPEN",
                exported_at=None,
                settlement_exception=None,
            )
        ]
    }


class MainModel(BaseModel):
    current_time: str = Field(
        default=OPENING_TIME,
        description="Current instant as a timezone-aware ISO 8601 string; tools read now from it.",
    )
    vendors: Dict[str, Vendor] = Field(
        default_factory=_seed_vendors, description="Read-only vendor reference rows keyed by vendor_id."
    )
    employees: Dict[str, Employee] = Field(
        default_factory=_seed_employees, description="Read-only employee reference rows keyed by employee_id."
    )
    bank_accounts: Dict[str, BankAccount] = Field(
        default_factory=_seed_bank_accounts, description="Read-only funding accounts keyed by account_id."
    )
    purchase_orders: Dict[str, PurchaseOrder] = Field(
        default_factory=dict, description="Local purchase orders keyed by po_id."
    )
    purchase_receipts: Dict[str, PurchaseReceipt] = Field(
        default_factory=dict, description="Local purchase receipts keyed by receipt_id."
    )
    vendor_invoices: Dict[str, List[VendorInvoice]] = Field(
        default_factory=_seed_vendor_invoices,
        description="Vendor invoice versions keyed by invoice_id, ascending by version.",
    )
    reimbursement_batches: Dict[str, List[ReceivedReimbursementBatch]] = Field(
        default_factory=_seed_reimbursement_batches,
        description="Received reimbursement-batch versions keyed by batch_id, ascending by version.",
    )
    payment_batches: Dict[str, List[PaymentBatch]] = Field(
        default_factory=_seed_payment_batches,
        description="Payment batch versions keyed by batch_id, ascending by version.",
    )
    payment_confirmations: Dict[str, PaymentConfirmation] = Field(
        default_factory=dict, description="Received Treasury confirmations keyed by confirmation_id."
    )
    ap_aging_snapshots: Dict[str, List[APAgingSnapshot]] = Field(
        default_factory=dict, description="AP aging snapshot versions keyed by aging_id, ascending by version."
    )


DATABASE_SCHEMA = [
    Vendor,
    Employee,
    BankAccount,
    POLine,
    PurchaseOrder,
    ReceiptLine,
    PurchaseReceipt,
    InvoiceLine,
    VendorInvoice,
    ReceivedReimbursementBatch,
    PaymentLine,
    PaymentBatch,
    PaymentConfirmation,
    APAgingSnapshot,
    MainModel,
]


AUTHORING_POLICY = {
    "seed": [
        "/current_time",
        "/vendors",
        "/employees",
        "/bank_accounts",
        "/purchase_orders",
        "/purchase_receipts",
        "/vendor_invoices",
        "/reimbursement_batches",
        "/payment_batches",
        "/payment_confirmations",
        "/ap_aging_snapshots",
    ],
    "advance": [],
    "protected": [
        "/vendors",
        "/employees",
        "/bank_accounts",
        "/purchase_orders/*/po_id",
        "/purchase_receipts/*/receipt_id",
        "/payment_confirmations/*/confirmation_id",
    ],
    "collections": {
        "/purchase_orders": {"key": "po_id"},
        "/purchase_receipts": {"key": "receipt_id"},
        "/payment_confirmations": {"key": "confirmation_id"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants for Seed/Advance writes: reference links and derived totals."""
    _ = (before, mode)
    vendors = after.get("vendors", {}) or {}
    employees = after.get("employees", {}) or {}
    accounts = after.get("bank_accounts", {}) or {}
    purchase_orders = after.get("purchase_orders", {}) or {}
    receipts = after.get("purchase_receipts", {}) or {}

    po_line_owner: Dict[str, tuple] = {}
    for po_id, po in purchase_orders.items():
        if po.get("vendor_id") not in vendors:
            raise ValueError(
                f"purchase order {po_id} field vendor_id {po.get('vendor_id')!r} is not a known vendor; "
                f"use one of {sorted(vendors)}"
            )
        for line in po.get("lines", []) or []:
            po_line_owner[line.get("po_line_id")] = (po_id, po.get("vendor_id"))
            expected = Decimal(str(line.get("quantity", 0))) * Decimal(str(line.get("unit_price", 0)))
            if abs(float(expected.quantize(CENT, rounding=ROUND_HALF_UP)) - float(line.get("amount", 0))) > 0.005:
                raise ValueError(
                    f"purchase order {po_id} line {line.get('po_line_id')} amount {line.get('amount')} "
                    f"must equal quantity x unit_price {expected:.2f}"
                )

    for receipt_id, receipt in receipts.items():
        po = purchase_orders.get(receipt.get("po_id"))
        if po is None:
            raise ValueError(
                f"purchase receipt {receipt_id} field po_id {receipt.get('po_id')!r} is not an existing "
                f"purchase order; use one of {sorted(purchase_orders)}"
            )
        valid_lines = {line.get("po_line_id") for line in po.get("lines", []) or []}
        for line in receipt.get("lines", []) or []:
            if line.get("po_line_id") not in valid_lines:
                raise ValueError(
                    f"purchase receipt {receipt_id} line {line.get('po_line_id')!r} is not a line of "
                    f"purchase order {receipt.get('po_id')}; use one of {sorted(valid_lines)}"
                )

    for invoice_id, versions in (after.get("vendor_invoices", {}) or {}).items():
        for invoice in versions or []:
            if invoice.get("vendor_id") not in vendors:
                raise ValueError(
                    f"vendor invoice {invoice_id} v{invoice.get('version')} field vendor_id "
                    f"{invoice.get('vendor_id')!r} is not a known vendor; use one of {sorted(vendors)}"
                )
            line_total = Decimal("0")
            for line in invoice.get("lines", []) or []:
                line_total += Decimal(str(line.get("amount", 0)))
                owner = po_line_owner.get(line.get("po_line_id"))
                if line.get("po_line_id") is not None:
                    if owner is None:
                        raise ValueError(
                            f"vendor invoice {invoice_id} v{invoice.get('version')} line {line.get('line_id')} "
                            f"po_line_id {line.get('po_line_id')!r} is not on any purchase order"
                        )
                    if owner[1] != invoice.get("vendor_id"):
                        raise ValueError(
                            f"vendor invoice {invoice_id} v{invoice.get('version')} line {line.get('line_id')} "
                            f"names purchase order {owner[0]} of vendor {owner[1]}, not {invoice.get('vendor_id')}"
                        )
            if abs(float(line_total.quantize(CENT, rounding=ROUND_HALF_UP)) - float(invoice.get("total_amount", 0))) > 0.005:
                raise ValueError(
                    f"vendor invoice {invoice_id} v{invoice.get('version')} total_amount "
                    f"{invoice.get('total_amount')} must equal the sum of line amounts {line_total:.2f}"
                )
            if invoice.get("approval_status") != "VOID":
                expected_open = Decimal(str(invoice.get("total_amount", 0))) - Decimal(str(invoice.get("paid_amount", 0)))
                if abs(float(expected_open) - float(invoice.get("open_amount", 0))) > 0.005:
                    raise ValueError(
                        f"vendor invoice {invoice_id} v{invoice.get('version')} open_amount "
                        f"{invoice.get('open_amount')} must equal total_amount - paid_amount {expected_open:.2f}"
                    )

    for batch_id, versions in (after.get("reimbursement_batches", {}) or {}).items():
        for batch in versions or []:
            if batch.get("employee_id") not in employees:
                raise ValueError(
                    f"reimbursement batch {batch_id} v{batch.get('version')} field employee_id "
                    f"{batch.get('employee_id')!r} is not a known employee; use one of {sorted(employees)}"
                )
            if batch.get("currency") != "USD":
                raise ValueError(
                    f"reimbursement batch {batch_id} v{batch.get('version')} field currency "
                    f"{batch.get('currency')!r} must be 'USD'"
                )

    for batch_id, versions in (after.get("payment_batches", {}) or {}).items():
        for batch in versions or []:
            if batch.get("funding_account") not in accounts:
                raise ValueError(
                    f"payment batch {batch_id} v{batch.get('version')} field funding_account "
                    f"{batch.get('funding_account')!r} is not a known bank account; use one of {sorted(accounts)}"
                )
            lines = batch.get("lines", []) or []
            if len(lines) != batch.get("payment_count"):
                raise ValueError(
                    f"payment batch {batch_id} v{batch.get('version')} payment_count "
                    f"{batch.get('payment_count')} must equal the number of lines {len(lines)}"
                )
            line_sum = sum((Decimal(str(line.get("amount", 0))) for line in lines), Decimal("0"))
            if abs(float(line_sum) - float(batch.get("total_amount", 0))) > 0.005:
                raise ValueError(
                    f"payment batch {batch_id} v{batch.get('version')} total_amount "
                    f"{batch.get('total_amount')} must equal the sum of line amounts {line_sum:.2f}"
                )
            if batch.get("status") == "CANCELLED" and (lines or float(batch.get("total_amount", 0)) != 0.0):
                raise ValueError(
                    f"payment batch {batch_id} v{batch.get('version')} is CANCELLED and must have "
                    f"lines [] and total_amount 0.00"
                )
            payment_ids = [line.get("payment_id") for line in lines]
            if len(set(payment_ids)) != len(payment_ids):
                raise ValueError(
                    f"payment batch {batch_id} v{batch.get('version')} field lines has duplicate "
                    f"payment_id values {payment_ids}"
                )

    for aging_id, versions in (after.get("ap_aging_snapshots", {}) or {}).items():
        for snapshot in versions or []:
            bucket_total = (
                Decimal(str(snapshot.get("current_amount", 0)))
                + Decimal(str(snapshot.get("days_30", 0)))
                + Decimal(str(snapshot.get("days_60", 0)))
                + Decimal(str(snapshot.get("days_90_plus", 0)))
            )
            if abs(float(bucket_total) - float(snapshot.get("total_ap", 0))) > 0.005:
                raise ValueError(
                    f"AP aging {aging_id} v{snapshot.get('version')} bucket sum {bucket_total:.2f} "
                    f"must equal total_ap {snapshot.get('total_ap')}"
                )

    for confirmation_id, confirmation in (after.get("payment_confirmations", {}) or {}).items():
        if confirmation.get("batch_id") not in (after.get("payment_batches", {}) or {}):
            raise ValueError(
                f"payment confirmation {confirmation_id} field batch_id "
                f"{confirmation.get('batch_id')!r} is not an existing payment batch"
            )
        if confirmation.get("currency") != "USD":
            raise ValueError(
                f"payment confirmation {confirmation_id} field currency "
                f"{confirmation.get('currency')!r} must be 'USD'"
            )


# --------------------------------------------------------------------------
# environment
# --------------------------------------------------------------------------
class AccountsPayable:
    """AP specialist console for MapleAdvisory vendor invoices and reimbursements."""

    def __init__(self, config: dict):
        self.config = MainModel(**config)

    # -- internal helpers --------------------------------------------------
    def _ny_today(self) -> date:
        return _parse_instant(self.config.current_time).astimezone(EASTERN).date()

    def _alloc_id(self, keys, prefix: str, referenced=()) -> str:
        taken = set(keys) | set(referenced)
        pattern = re.compile(r"^" + re.escape(prefix) + r"-\d{4}-(\d+)$")
        highest = 0
        for key in taken:
            match = pattern.match(str(key))
            if match:
                highest = max(highest, int(match.group(1)))
        number = highest + 1
        while f"{prefix}-2026-{number:04d}" in taken:
            number += 1
        return f"{prefix}-2026-{number:04d}"

    def _referenced_ids(self) -> set:
        refs = set()
        for versions in self.config.payment_batches.values():
            for batch in versions:
                for line in batch.lines:
                    refs.add(line.reference_id)
        return refs

    def _current_invoice(self, invoice_id: str) -> Optional[VendorInvoice]:
        versions = self.config.vendor_invoices.get(invoice_id)
        if not versions:
            return None
        return versions[-1]

    def _current_reimbursement(self, batch_id: str) -> Optional[ReceivedReimbursementBatch]:
        versions = self.config.reimbursement_batches.get(batch_id)
        if not versions:
            return None
        return versions[-1]

    def _reservations(self, exclude_batch_id: Optional[str] = None) -> Dict[tuple, Decimal]:
        reserved: Dict[tuple, Decimal] = {}
        for batch_id, versions in self.config.payment_batches.items():
            if batch_id == exclude_batch_id or not versions:
                continue
            top = versions[-1]
            if top.status != "READY":
                continue
            if top.settlement_state not in ("OPEN", "EXCEPTION"):
                continue
            for line in top.lines:
                key = (line.payee_type, line.reference_id)
                reserved[key] = reserved.get(key, Decimal("0.00")) + _amount(line.amount)
        return reserved

    def _po_for_invoice(self, invoice: VendorInvoice) -> Optional[PurchaseOrder]:
        for line in invoice.lines:
            if not line.po_line_id:
                continue
            for po in self.config.purchase_orders.values():
                if any(pl.po_line_id == line.po_line_id for pl in po.lines):
                    return po
        return None

    def _match_lines(self, po: Optional[PurchaseOrder], lines, exclude_invoice_id: Optional[str]):
        if po is None:
            return "NO_PO", None
        already_invoiced: Dict[str, Decimal] = {}
        for invoice_id, versions in self.config.vendor_invoices.items():
            if invoice_id == exclude_invoice_id or not versions:
                continue
            current = versions[-1]
            if current.approval_status == "VOID":
                continue
            for line in current.lines:
                if line.po_line_id:
                    already_invoiced[line.po_line_id] = already_invoiced.get(
                        line.po_line_id, Decimal("0")
                    ) + _qtyv(line.quantity)
        received: Dict[str, Decimal] = {}
        for receipt in self.config.purchase_receipts.values():
            if receipt.po_id != po.po_id or receipt.status != "POSTED":
                continue
            for line in receipt.lines:
                received[line.po_line_id] = received.get(
                    line.po_line_id, Decimal("0")
                ) + _qtyv(line.quantity_received)
        missing_receipt = False
        quantity_variance = False
        price_variance = False
        for line in lines:
            po_line = next(
                (pl for pl in po.lines if pl.po_line_id == line.po_line_id), None
            )
            if po_line is None:
                missing_receipt = True
                continue
            received_qty = received.get(line.po_line_id, Decimal("0"))
            available = received_qty - already_invoiced.get(line.po_line_id, Decimal("0"))
            if received_qty <= 0:
                missing_receipt = True
            elif _qtyv(line.quantity) > available:
                quantity_variance = True
            if _amount(line.unit_price) != _amount(po_line.unit_price):
                price_variance = True
        if missing_receipt:
            return "MISSING_RECEIPT", "MISSING_RECEIPT"
        if price_variance:
            return "VARIANCE", "PRICE_VARIANCE"
        if quantity_variance:
            return "VARIANCE", "QUANTITY_VARIANCE"
        return "MATCHED", None

    def _build_invoice_lines(self, raw_lines, po: Optional[PurchaseOrder], version: int) -> List[InvoiceLine]:
        if not isinstance(raw_lines, list) or not raw_lines:
            raise _Refusal(
                "INVALID_LINES", "lines must be a non-empty array of invoice line objects.", "lines"
            )
        built: List[InvoiceLine] = []
        seen_po_lines = set()
        for index, raw in enumerate(raw_lines, start=1):
            if not isinstance(raw, dict):
                raise _Refusal("INVALID_LINES", f"lines[{index}] must be an object.", f"lines[{index}]")
            description = _str_in(raw.get("description"), f"lines[{index}].description")
            quantity = _qty_in(raw.get("quantity"), f"lines[{index}].quantity")
            unit_price = _money_in(raw.get("unit_price"), f"lines[{index}].unit_price")
            po_line_id = raw.get("po_line_id")
            if po_line_id is not None:
                po_line_id = _str_in(po_line_id, f"lines[{index}].po_line_id")
                if po is None:
                    raise _Refusal(
                        "UNEXPECTED_PO_LINE",
                        f"lines[{index}].po_line_id requires po_id on a PO-backed invoice.",
                        f"lines[{index}].po_line_id",
                    )
                if not any(pl.po_line_id == po_line_id for pl in po.lines):
                    raise _Refusal(
                        "UNKNOWN_PO_LINE",
                        f"lines[{index}].po_line_id {po_line_id} is not a line of purchase order {po.po_id}.",
                        f"lines[{index}].po_line_id",
                    )
                if po_line_id in seen_po_lines:
                    raise _Refusal(
                        "DUPLICATE_PO_LINE",
                        f"lines[{index}].po_line_id {po_line_id} appears more than once; "
                        "one invoice line per PO line.",
                        f"lines[{index}].po_line_id",
                    )
                seen_po_lines.add(po_line_id)
            amount = (quantity * unit_price).quantize(CENT, rounding=ROUND_HALF_UP)
            built.append(
                InvoiceLine(
                    line_id=f"VIL-{version:04d}-{index:02d}",
                    po_line_id=po_line_id,
                    description=description,
                    quantity=float(quantity),
                    unit_price=float(unit_price),
                    amount=float(amount),
                )
            )
        return built

    def _resolve_po(self, po_id, vendor_id: str) -> Optional[PurchaseOrder]:
        if po_id is None:
            return None
        key = _str_in(po_id, "po_id")
        po = self.config.purchase_orders.get(key)
        if po is None:
            raise _Refusal(
                "UNKNOWN_PURCHASE_ORDER",
                f"po_id {key} is not an existing purchase order; use list_match_evidence to find one.",
                "po_id",
            )
        if po.status != "OPEN":
            raise _Refusal(
                "PURCHASE_ORDER_NOT_OPEN",
                f"purchase order {key} is {po.status}; only OPEN purchase orders can be matched.",
                "po_id",
            )
        if po.vendor_id != vendor_id:
            raise _Refusal(
                "PO_VENDOR_MISMATCH",
                f"purchase order {key} belongs to vendor {po.vendor_id}, not {vendor_id}.",
                "po_id",
            )
        return po

    def _build_payment_lines(self, raw_lines, exclude_batch_id: Optional[str], batch_id: str) -> List[PaymentLine]:
        if not isinstance(raw_lines, list) or not raw_lines:
            raise _Refusal(
                "INVALID_LINES", "lines must be a non-empty array of payment line objects.", "lines"
            )
        reserved = self._reservations(exclude_batch_id)
        digits = re.findall(r"\d+", batch_id)
        suffix = int(digits[-1]) if digits else 0
        built: List[PaymentLine] = []
        for index, raw in enumerate(raw_lines, start=1):
            if not isinstance(raw, dict):
                raise _Refusal("INVALID_LINES", f"lines[{index}] must be an object.", f"lines[{index}]")
            payee_type = raw.get("payee_type")
            if payee_type not in ("EMPLOYEE", "VENDOR"):
                raise _Refusal(
                    "INVALID_PAYEE_TYPE",
                    f"lines[{index}].payee_type must be EMPLOYEE or VENDOR.",
                    f"lines[{index}].payee_type",
                )
            payee_id = _str_in(raw.get("payee_id"), f"lines[{index}].payee_id")
            amount = _money_in(raw.get("amount"), f"lines[{index}].amount")
            reference_id = _str_in(raw.get("reference_id"), f"lines[{index}].reference_id")
            payment_id = raw.get("payment_id")
            if payment_id is None:
                payment_id = f"PAY-2026-{suffix:04d}-{index:02d}"
            else:
                payment_id = _str_in(payment_id, f"lines[{index}].payment_id")

            if payee_type == "EMPLOYEE":
                batch = self._current_reimbursement(reference_id)
                if batch is None:
                    raise _Refusal(
                        "UNKNOWN_REIMBURSEMENT_BATCH",
                        f"lines[{index}].reference_id {reference_id} is not a received reimbursement batch.",
                        f"lines[{index}].reference_id",
                    )
                if batch.status != "APPROVED":
                    raise _Refusal(
                        "REIMBURSEMENT_NOT_PAYABLE",
                        f"reimbursement batch {reference_id} v{batch.version} is {batch.status}; "
                        "only the current APPROVED version is payable.",
                        f"lines[{index}].reference_id",
                    )
                if batch.payment_state != "UNPAID":
                    raise _Refusal(
                        "REIMBURSEMENT_ALREADY_PAID",
                        f"reimbursement batch {reference_id} v{batch.version} is already PAID locally.",
                        f"lines[{index}].reference_id",
                    )
                if batch.employee_id != payee_id:
                    raise _Refusal(
                        "PAYEE_MISMATCH",
                        f"reimbursement batch {reference_id} pays employee {batch.employee_id}, not {payee_id}.",
                        f"lines[{index}].payee_id",
                    )
                if amount != _amount(batch.reimbursement_total):
                    raise _Refusal(
                        "REIMBURSEMENT_PARTIAL_NOT_SUPPORTED",
                        f"lines[{index}].amount must equal the full reimbursement_total "
                        f"{_amount(batch.reimbursement_total)} of {reference_id}.",
                        f"lines[{index}].amount",
                    )
                if reserved.get(("EMPLOYEE", reference_id), Decimal("0.00")) > 0:
                    raise _Refusal(
                        "ALREADY_RESERVED",
                        f"reimbursement batch {reference_id} is already reserved by another READY payment batch.",
                        f"lines[{index}].reference_id",
                    )
            else:
                invoice = self._current_invoice(reference_id)
                if invoice is None:
                    raise _Refusal(
                        "UNKNOWN_VENDOR_INVOICE",
                        f"lines[{index}].reference_id {reference_id} is not a recorded vendor invoice.",
                        f"lines[{index}].reference_id",
                    )
                if invoice.approval_status != "APPROVED":
                    raise _Refusal(
                        "INVOICE_NOT_APPROVED",
                        f"vendor invoice {reference_id} v{invoice.version} is {invoice.approval_status}; "
                        "only APPROVED invoices are payable.",
                        f"lines[{index}].reference_id",
                    )
                if invoice.payment_status == "PAID":
                    raise _Refusal(
                        "INVOICE_ALREADY_PAID",
                        f"vendor invoice {reference_id} v{invoice.version} is fully paid.",
                        f"lines[{index}].reference_id",
                    )
                if invoice.vendor_id != payee_id:
                    raise _Refusal(
                        "PAYEE_MISMATCH",
                        f"vendor invoice {reference_id} belongs to vendor {invoice.vendor_id}, not {payee_id}.",
                        f"lines[{index}].payee_id",
                    )
                available = _amount(invoice.open_amount) - reserved.get(
                    ("VENDOR", reference_id), Decimal("0.00")
                )
                if available <= 0:
                    raise _Refusal(
                        "ALREADY_RESERVED",
                        f"vendor invoice {reference_id} has no unreserved open amount; "
                        f"open {_amount(invoice.open_amount)} is already scheduled.",
                        f"lines[{index}].reference_id",
                    )
                if amount > available:
                    raise _Refusal(
                        "AMOUNT_EXCEEDS_AVAILABLE",
                        f"lines[{index}].amount {amount} exceeds the available open amount {available} "
                        f"of vendor invoice {reference_id}.",
                        f"lines[{index}].amount",
                    )
            built.append(
                PaymentLine(
                    payment_id=payment_id,
                    payee_type=payee_type,
                    payee_id=payee_id,
                    amount=float(amount),
                    reference_id=reference_id,
                )
            )
        payment_ids = [line.payment_id for line in built]
        if len(set(payment_ids)) != len(payment_ids):
            raise _Refusal(
                "DUPLICATE_PAYMENT_ID",
                f"lines contain duplicate payment_id values {payment_ids}.",
                "lines",
            )
        references = [line.reference_id for line in built]
        if len(set(references)) != len(references):
            raise _Refusal(
                "DUPLICATE_REFERENCE",
                f"lines contain duplicate reference_id values {references}; one line per source.",
                "lines",
            )
        return built

    def _cancelled_out(self, batch_id: str, version: int) -> bool:
        """True when an exported CANCELLED version supersedes this batch version."""
        for candidate in self.config.payment_batches.get(batch_id, []) or []:
            if candidate.version <= version:
                continue
            if candidate.status == "CANCELLED" and candidate.transmission_state == "SENT":
                return True
        return False

    def _sent_batch_for_invoice(self, invoice_id: str) -> Optional[PaymentBatch]:
        for versions in self.config.payment_batches.values():
            for batch in versions:
                if batch.transmission_state != "SENT" or batch.status != "READY":
                    continue
                if batch.settlement_state not in ("OPEN", "EXCEPTION"):
                    continue
                if self._cancelled_out(batch.batch_id, batch.version):
                    continue
                for line in batch.lines:
                    if line.payee_type == "VENDOR" and line.reference_id == invoice_id:
                        return batch
        return None

    def _any_batch_for_invoice(self, invoice_id: str) -> Optional[PaymentBatch]:
        for versions in self.config.payment_batches.values():
            for batch in versions:
                for line in batch.lines:
                    if line.payee_type == "VENDOR" and line.reference_id == invoice_id:
                        return batch
        return None

    def _remove_from_drafts(self, payee_type: str, reference_id: str) -> None:
        for batch_id in list(self.config.payment_batches.keys()):
            versions = self.config.payment_batches.get(batch_id)
            if not versions:
                continue
            top = versions[-1]
            if top.transmission_state != "UNSENT" or top.status != "READY":
                continue
            kept = [
                line
                for line in top.lines
                if not (line.payee_type == payee_type and line.reference_id == reference_id)
            ]
            if len(kept) == len(top.lines):
                continue
            if kept:
                top.lines = kept
                total = sum((_amount(line.amount) for line in kept), Decimal("0.00"))
                top.total_amount = float(total.quantize(CENT, rounding=ROUND_HALF_UP))
                top.payment_count = len(kept)
            else:
                versions.pop()
                if not versions:
                    del self.config.payment_batches[batch_id]

    def _invoice_payload(self, invoice: VendorInvoice) -> dict:
        return {
            "invoice_id": invoice.invoice_id,
            "version": invoice.version,
            "vendor_id": invoice.vendor_id,
            "vendor_invoice_number": invoice.vendor_invoice_number,
            "invoice_date": invoice.invoice_date,
            "due_date": invoice.due_date,
            "currency": invoice.currency,
            "total_amount": invoice.total_amount,
            "match_status": invoice.match_status,
            "approval_status": invoice.approval_status,
            "payment_status": invoice.payment_status,
            "paid_amount": invoice.paid_amount,
            "open_amount": invoice.open_amount,
            "lines": [line.model_dump() for line in invoice.lines],
            "received_at": invoice.received_at,
            "approved_at": invoice.approved_at,
            "hold_reason": invoice.hold_reason,
            "override_reason": invoice.override_reason,
        }

    def _confirmation_payload(self, confirmation: PaymentConfirmation) -> dict:
        return {
            "batch_id": confirmation.batch_id,
            "version": confirmation.version,
            "confirmation_id": confirmation.confirmation_id,
            "payment_date": confirmation.payment_date,
            "currency": confirmation.currency,
            "total_paid": confirmation.total_paid,
            "payment_count": confirmation.payment_count,
            "bank_reference": confirmation.bank_reference,
            "status": confirmation.status,
        }

    @staticmethod
    def _batch_wire(batch: PaymentBatch) -> dict:
        return {
            "batch_id": batch.batch_id,
            "version": batch.version,
            "payment_date": batch.payment_date,
            "currency": batch.currency,
            "total_amount": batch.total_amount,
            "payment_count": batch.payment_count,
            "funding_account": batch.funding_account,
            "status": batch.status,
            "lines": [line.model_dump() for line in batch.lines],
        }

    # -- reference and match-evidence reads ---------------------------------
    @tool
    def list_reference_data(self) -> dict:
        """Return the read-only AP reference rows vendors, employees and bank accounts.

        Returns:
            Object with vendors (vendor_id, name, status, default_currency), employees (employee_id,
            name, status) and bank_accounts (account_id, currency, purpose). Never writes state.
        """
        try:
            return {
                "vendors": [vendor.model_dump() for vendor in self.config.vendors.values()],
                "employees": [employee.model_dump() for employee in self.config.employees.values()],
                "bank_accounts": [account.model_dump() for account in self.config.bank_accounts.values()],
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_match_evidence(self, po_id: Optional[str] = None) -> dict:
        """Return local purchase orders and purchase receipts with all lines and statuses.

        Args:
            po_id: Optional purchase-order ID filter; when supplied only that order and its receipts
                are returned. Use the returned po_id and po_line_id values for receipts and matching.

        Returns:
            Object with purchase_orders (po_id, vendor_id, po_date, currency, status, lines) and
            purchase_receipts (receipt_id, po_id, received_date, status, lines). Read-only.
        """
        try:
            orders = []
            for order in self.config.purchase_orders.values():
                if po_id is not None and order.po_id != po_id:
                    continue
                orders.append(order.model_dump())
            kept_ids = {order["po_id"] for order in orders}
            receipts = []
            for receipt in self.config.purchase_receipts.values():
                if po_id is not None and receipt.po_id not in kept_ids:
                    continue
                receipts.append(receipt.model_dump())
            return {"purchase_orders": orders, "purchase_receipts": receipts}
        except _Refusal as exc:
            return exc.envelope()

    # -- match-evidence writes ----------------------------------------------
    @tool
    def record_purchase_order(self, vendor_id: str, po_date: str, currency: str, lines: list) -> dict:
        """Record local purchase-order evidence so later vendor invoices can be three-way matched.

        Args:
            vendor_id: ACTIVE vendor ID from list_reference_data, e.g. "V-0031".
            po_date: Calendar order date, YYYY-MM-DD.
            currency: Must be "USD".
            lines: Non-empty list of objects with description (string), quantity (number > 0, at most
                four decimals) and unit_price (USD number > 0, at most two decimals).

        Returns:
            The created OPEN purchase order with po_id, po_line_id values and quantity x unit_price
            amounts, or an error envelope. Local evidence only, not procurement approval.
        """
        try:
            vendor = self.config.vendors.get(vendor_id) if isinstance(vendor_id, str) else None
            if vendor is None:
                raise _Refusal(
                    "UNKNOWN_VENDOR",
                    f"vendor_id must be a vendor from list_reference_data; {vendor_id!r} is not one.",
                    "vendor_id",
                )
            if vendor.status != "ACTIVE":
                raise _Refusal(
                    "INACTIVE_VENDOR", f"vendor {vendor_id} is {vendor.status}.", "vendor_id"
                )
            if currency != "USD":
                raise _Refusal(
                    "UNSUPPORTED_CURRENCY", 'currency must be "USD"; AP payables are USD only.', "currency"
                )
            order_date = _date_in(po_date, "po_date")
            if not isinstance(lines, list) or not lines:
                raise _Refusal(
                    "INVALID_LINES", "lines must be a non-empty array of line objects.", "lines"
                )
            prepared = []
            for index, raw in enumerate(lines, start=1):
                if not isinstance(raw, dict):
                    raise _Refusal("INVALID_LINES", f"lines[{index}] must be an object.", f"lines[{index}]")
                description = _str_in(raw.get("description"), f"lines[{index}].description")
                quantity = _qty_in(raw.get("quantity"), f"lines[{index}].quantity")
                unit_price = _money_in(raw.get("unit_price"), f"lines[{index}].unit_price")
                amount = (quantity * unit_price).quantize(CENT, rounding=ROUND_HALF_UP)
                prepared.append((description, quantity, unit_price, amount))
            po_id = self._alloc_id(self.config.purchase_orders.keys(), "PO")
            number = int(po_id.rsplit("-", 1)[1])
            order = PurchaseOrder(
                po_id=po_id,
                vendor_id=vendor.vendor_id,
                po_date=order_date.isoformat(),
                currency="USD",
                status="OPEN",
                lines=[
                    POLine(
                        po_line_id=f"POL-2026-{number:04d}-{index:02d}",
                        description=description,
                        quantity=float(quantity),
                        unit_price=float(unit_price),
                        amount=float(amount),
                    )
                    for index, (description, quantity, unit_price, amount) in enumerate(prepared, start=1)
                ],
            )
            self.config.purchase_orders[po_id] = order
            return order.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def record_purchase_receipt(self, po_id: str, received_date: str, lines: list) -> dict:
        """Record posted acceptance of goods or services so received quantities can support matching.

        Args:
            po_id: Existing OPEN purchase-order ID from list_match_evidence.
            received_date: Calendar receipt date, YYYY-MM-DD; must not be later than today in
                America/New_York.
            lines: Non-empty list of objects with po_line_id (string on that order) and
                quantity_received (number > 0, at most four decimals).

        Returns:
            The created POSTED receipt with receipt_id, po_id, received_date and lines, or an error
            envelope. Cumulative posted quantity may not exceed the ordered quantity.
        """
        try:
            key = _str_in(po_id, "po_id")
            order = self.config.purchase_orders.get(key)
            if order is None:
                raise _Refusal(
                    "UNKNOWN_PURCHASE_ORDER",
                    f"po_id {key} is not an existing purchase order; use list_match_evidence.",
                    "po_id",
                )
            if order.status != "OPEN":
                raise _Refusal(
                    "PURCHASE_ORDER_NOT_OPEN",
                    f"purchase order {key} is {order.status}; receipts require an OPEN order.",
                    "po_id",
                )
            receipt_date = _date_in(received_date, "received_date")
            if receipt_date > self._ny_today():
                raise _Refusal(
                    "FUTURE_RECEIPT_DATE",
                    f"received_date {receipt_date.isoformat()} is later than today in "
                    f"America/New_York ({self._ny_today().isoformat()}).",
                    "received_date",
                )
            if not isinstance(lines, list) or not lines:
                raise _Refusal(
                    "INVALID_LINES", "lines must be a non-empty array of receipt line objects.", "lines"
                )
            ordered = {line.po_line_id: _qtyv(line.quantity) for line in order.lines}
            posted: Dict[str, Decimal] = {}
            for receipt in self.config.purchase_receipts.values():
                if receipt.po_id != order.po_id or receipt.status != "POSTED":
                    continue
                for line in receipt.lines:
                    posted[line.po_line_id] = posted.get(
                        line.po_line_id, Decimal("0")
                    ) + _qtyv(line.quantity_received)
            seen = set()
            prepared = []
            running: Dict[str, Decimal] = {}
            for index, raw in enumerate(lines, start=1):
                if not isinstance(raw, dict):
                    raise _Refusal("INVALID_LINES", f"lines[{index}] must be an object.", f"lines[{index}]")
                po_line_id = _str_in(raw.get("po_line_id"), f"lines[{index}].po_line_id")
                quantity = _qty_in(raw.get("quantity_received"), f"lines[{index}].quantity_received")
                if po_line_id not in ordered:
                    raise _Refusal(
                        "UNKNOWN_PO_LINE",
                        f"lines[{index}].po_line_id {po_line_id} is not a line of purchase order {key}; "
                        f"use one of {sorted(ordered)}.",
                        f"lines[{index}].po_line_id",
                    )
                if po_line_id in seen:
                    raise _Refusal(
                        "DUPLICATE_PO_LINE",
                        f"lines[{index}].po_line_id {po_line_id} appears more than once.",
                        f"lines[{index}].po_line_id",
                    )
                seen.add(po_line_id)
                running[po_line_id] = running.get(po_line_id, Decimal("0")) + quantity
                if posted.get(po_line_id, Decimal("0")) + running[po_line_id] > ordered[po_line_id]:
                    raise _Refusal(
                        "OVER_RECEIPT",
                        f"lines[{index}].quantity_received would raise cumulative posted quantity for "
                        f"{po_line_id} to {posted.get(po_line_id, Decimal('0')) + running[po_line_id]}, "
                        f"above the ordered quantity {ordered[po_line_id]}.",
                        f"lines[{index}].quantity_received",
                    )
                prepared.append((po_line_id, quantity))
            receipt_id = self._alloc_id(self.config.purchase_receipts.keys(), "PR")
            receipt = PurchaseReceipt(
                receipt_id=receipt_id,
                po_id=key,
                received_date=receipt_date.isoformat(),
                status="POSTED",
                lines=[
                    ReceiptLine(po_line_id=po_line_id, quantity_received=float(quantity))
                    for po_line_id, quantity in prepared
                ],
            )
            self.config.purchase_receipts[receipt_id] = receipt
            return receipt.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def void_purchase_receipt(self, receipt_id: str) -> dict:
        """Retire a posted receipt and re-evaluate approved invoices that matched against it.

        Args:
            receipt_id: POSTED receipt ID from list_match_evidence or record_purchase_receipt.

        Returns:
            The VOID receipt with receipt_id, po_id, received_date, status and lines, or an error
            envelope. Affected invoices become HELD with hold_reason RECEIPT_VOIDED and lose their
            lines from unsent drafts; a sent READY batch blocks the void.
        """
        try:
            key = _str_in(receipt_id, "receipt_id")
            receipt = self.config.purchase_receipts.get(key)
            if receipt is None:
                raise _Refusal(
                    "UNKNOWN_RECEIPT",
                    f"receipt_id {key} is not an existing purchase receipt; use list_match_evidence.",
                    "receipt_id",
                )
            if receipt.status != "POSTED":
                raise _Refusal(
                    "RECEIPT_NOT_POSTED",
                    f"purchase receipt {key} is already {receipt.status}.",
                    "receipt_id",
                )
            receipt_lines = {line.po_line_id for line in receipt.lines}
            affected = []
            for invoice_id, versions in self.config.vendor_invoices.items():
                if not versions:
                    continue
                invoice = versions[-1]
                if invoice.approval_status != "APPROVED":
                    continue
                if invoice.payment_status == "PAID":
                    continue
                if not any(line.po_line_id in receipt_lines for line in invoice.lines):
                    continue
                affected.append(invoice)
            for invoice in affected:
                sent = self._sent_batch_for_invoice(invoice.invoice_id)
                if sent is not None:
                    raise _Refusal(
                        "SENT_BATCH_COMMITTED",
                        f"vendor invoice {invoice.invoice_id} is in sent payment batch "
                        f"{sent.batch_id} v{sent.version}; cancel or correct that batch before voiding "
                        f"receipt {key}.",
                        "receipt_id",
                    )
            receipt.status = "VOID"
            for invoice in affected:
                order = self._po_for_invoice(invoice)
                match_status, hold_reason = self._match_lines(
                    order, invoice.lines, exclude_invoice_id=invoice.invoice_id
                )
                invoice.match_status = match_status
                if match_status != "MATCHED":
                    invoice.approval_status = "HELD"
                    invoice.hold_reason = "RECEIPT_VOIDED"
                    invoice.approved_at = None
                    self._remove_from_drafts("VENDOR", invoice.invoice_id)
            return receipt.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    # -- vendor invoice lifecycle -------------------------------------------
    @tool
    def record_vendor_invoice(
        self,
        vendor_id: str,
        vendor_invoice_number: str,
        invoice_date: str,
        due_date: str,
        currency: str,
        lines: list,
        po_id: Optional[str] = None,
    ) -> dict:
        """Record a vendor invoice, compute totals and run three-way matching against PO and receipts.

        Args:
            vendor_id: ACTIVE vendor ID from list_reference_data.
            vendor_invoice_number: Vendor invoice number, unique among current non-void invoices of
                that vendor.
            invoice_date: Calendar invoice date, YYYY-MM-DD.
            due_date: Calendar due date, YYYY-MM-DD; must not precede invoice_date.
            currency: Must be "USD".
            lines: Non-empty list of objects with description, quantity (> 0), unit_price (> 0) and
                optional po_line_id.
            po_id: Optional OPEN purchase-order ID for three-way matching; omit for a non-PO invoice.

        Returns:
            Invoice version 1 with invoice_id, match_status, approval_status (PENDING or HELD),
            payment_status UNPAID, open_amount and lines, or an error envelope.
        """
        try:
            vendor = self.config.vendors.get(vendor_id) if isinstance(vendor_id, str) else None
            if vendor is None:
                raise _Refusal(
                    "UNKNOWN_VENDOR",
                    f"vendor_id must be a vendor from list_reference_data; {vendor_id!r} is not one.",
                    "vendor_id",
                )
            if vendor.status != "ACTIVE":
                raise _Refusal("INACTIVE_VENDOR", f"vendor {vendor_id} is {vendor.status}.", "vendor_id")
            number = _str_in(vendor_invoice_number, "vendor_invoice_number")
            invoice_day = _date_in(invoice_date, "invoice_date")
            due_day = _date_in(due_date, "due_date")
            if due_day < invoice_day:
                raise _Refusal(
                    "INVALID_DUE_DATE",
                    f"due_date {due_day.isoformat()} must not precede invoice_date "
                    f"{invoice_day.isoformat()}.",
                    "due_date",
                )
            if currency != "USD":
                raise _Refusal(
                    "UNSUPPORTED_CURRENCY", 'currency must be "USD"; AP payables are USD only.', "currency"
                )
            for existing_id, versions in self.config.vendor_invoices.items():
                if not versions:
                    continue
                current = versions[-1]
                if current.approval_status == "VOID":
                    continue
                if current.vendor_id == vendor_id and current.vendor_invoice_number == number:
                    raise _Refusal(
                        "DUPLICATE_VENDOR_INVOICE_NUMBER",
                        f"vendor invoice number {number} is already held by {existing_id} "
                        f"v{current.version} for vendor {vendor_id}.",
                        "vendor_invoice_number",
                    )
            order = self._resolve_po(po_id, vendor_id)
            invoice_lines = self._build_invoice_lines(lines, order, 1)
            match_status, hold_reason = self._match_lines(order, invoice_lines, exclude_invoice_id=None)
            total = sum((_amount(line.amount) for line in invoice_lines), Decimal("0.00"))
            invoice_id = self._alloc_id(
                self.config.vendor_invoices.keys(), "VINV", self._referenced_ids()
            )
            invoice = VendorInvoice(
                invoice_id=invoice_id,
                version=1,
                vendor_id=vendor_id,
                vendor_invoice_number=number,
                invoice_date=invoice_day.isoformat(),
                due_date=due_day.isoformat(),
                currency="USD",
                lines=invoice_lines,
                total_amount=float(total.quantize(CENT, rounding=ROUND_HALF_UP)),
                match_status=match_status,
                approval_status="HELD" if hold_reason else "PENDING",
                payment_status="UNPAID",
                paid_amount=0.0,
                open_amount=float(total.quantize(CENT, rounding=ROUND_HALF_UP)),
                received_at=self.config.current_time,
                approved_at=None,
                hold_reason=hold_reason,
                override_reason=None,
            )
            self.config.vendor_invoices[invoice_id] = [invoice]
            return self._invoice_payload(invoice)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def review_vendor_invoice(
        self,
        invoice_id: str,
        version: int,
        decision: Literal["APPROVE", "HOLD"],
        reason: Optional[str] = None,
    ) -> dict:
        """Approve or hold the current vendor-invoice version so only authorized amounts are payable.

        Args:
            invoice_id: Vendor invoice ID from list_payables or record_vendor_invoice.
            version: Exact current invoice version to review.
            decision: "APPROVE" or "HOLD".
            reason: Required for HOLD and for APPROVE of a VARIANCE or MISSING_RECEIPT invoice;
                recorded as override_reason or hold_reason for later readback.

        Returns:
            Invoice identity, match_status, approval_status, payment_status, paid_amount,
            open_amount, approved_at, hold_reason and override_reason, or an error envelope.
            Holding removes the invoice line from unsent payment drafts.
        """
        try:
            key = _str_in(invoice_id, "invoice_id")
            wanted = _int_in(version, "version")
            versions = self.config.vendor_invoices.get(key)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_VENDOR_INVOICE",
                    f"invoice_id {key} is not a recorded vendor invoice; use list_payables.",
                    "invoice_id",
                )
            current = versions[-1]
            if wanted != current.version:
                raise _Refusal(
                    "STALE_VERSION",
                    f"vendor invoice {key} v{wanted} is not current; only v{current.version} can be reviewed.",
                    "version",
                )
            invoice = current
            if invoice.approval_status == "VOID":
                raise _Refusal(
                    "INVOICE_VOID", f"vendor invoice {key} v{invoice.version} is VOID.", "invoice_id"
                )
            if invoice.payment_status == "PAID" or _amount(invoice.open_amount) <= 0:
                raise _Refusal(
                    "INVOICE_ALREADY_PAID",
                    f"vendor invoice {key} v{invoice.version} has no open amount to review.",
                    "invoice_id",
                )
            if decision == "APPROVE":
                if invoice.approval_status == "APPROVED":
                    raise _Refusal(
                        "ALREADY_APPROVED",
                        f"vendor invoice {key} v{invoice.version} is already APPROVED.",
                        "invoice_id",
                    )
                order = self._po_for_invoice(invoice)
                match_status, hold_reason = self._match_lines(
                    order, invoice.lines, exclude_invoice_id=invoice.invoice_id
                )
                if hold_reason:
                    note = reason.strip() if isinstance(reason, str) else ""
                    if not note:
                        raise _Refusal(
                            "OVERRIDE_REASON_REQUIRED",
                            f"vendor invoice {key} v{invoice.version} has match_status {match_status} "
                            f"({hold_reason}); a non-empty reason is required to approve it.",
                            "reason",
                        )
                    override = reason
                else:
                    override = None
                invoice.match_status = match_status
                invoice.override_reason = override
                invoice.approval_status = "APPROVED"
                invoice.approved_at = self.config.current_time
                invoice.hold_reason = None
            elif decision == "HOLD":
                sent = self._sent_batch_for_invoice(invoice.invoice_id)
                if sent is not None:
                    raise _Refusal(
                        "SENT_BATCH_COMMITTED",
                        f"vendor invoice {key} is in sent payment batch {sent.batch_id} "
                        f"v{sent.version}; cancel or correct that batch before holding it.",
                        "invoice_id",
                    )
                note = reason.strip() if isinstance(reason, str) else ""
                invoice.approval_status = "HELD"
                invoice.hold_reason = reason if note else "OPERATOR_HOLD"
                invoice.approved_at = None
                invoice.override_reason = None
                self._remove_from_drafts("VENDOR", invoice.invoice_id)
            else:
                raise _Refusal(
                    "INVALID_DECISION", 'decision must be "APPROVE" or "HOLD".', "decision"
                )
            return {
                "invoice_id": invoice.invoice_id,
                "version": invoice.version,
                "approval_status": invoice.approval_status,
                "match_status": invoice.match_status,
                "payment_status": invoice.payment_status,
                "paid_amount": invoice.paid_amount,
                "open_amount": invoice.open_amount,
                "approved_at": invoice.approved_at,
                "hold_reason": invoice.hold_reason,
                "override_reason": invoice.override_reason,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def revise_vendor_invoice(
        self,
        invoice_id: str,
        vendor_id: str,
        vendor_invoice_number: str,
        invoice_date: str,
        due_date: str,
        currency: str,
        lines: list,
        po_id: Optional[str] = None,
    ) -> dict:
        """Correct an unpaid vendor invoice by creating the next version and re-running matching.

        Args:
            invoice_id: Existing vendor invoice ID to revise.
            vendor_id: Corrected ACTIVE vendor ID from list_reference_data.
            vendor_invoice_number: Corrected vendor invoice number, unique for that vendor.
            invoice_date: Corrected calendar invoice date, YYYY-MM-DD.
            due_date: Corrected calendar due date, YYYY-MM-DD; not before invoice_date.
            currency: Must be "USD".
            lines: Non-empty corrected line objects with description, quantity, unit_price and
                optional po_line_id.
            po_id: Optional OPEN purchase-order ID; omit for a non-PO invoice.

        Returns:
            The new invoice version with re-run match_status, approval_status PENDING or HELD,
            payment_status UNPAID and open_amount, or an error envelope. The prior version stays
            audit and any unsent draft line for it is removed.
        """
        try:
            key = _str_in(invoice_id, "invoice_id")
            versions = self.config.vendor_invoices.get(key)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_VENDOR_INVOICE",
                    f"invoice_id {key} is not a recorded vendor invoice; use list_payables.",
                    "invoice_id",
                )
            current = versions[-1]
            if current.approval_status == "VOID":
                raise _Refusal(
                    "INVOICE_VOID", f"vendor invoice {key} v{current.version} is VOID; it is terminal.",
                    "invoice_id",
                )
            if current.payment_status == "PAID" or _amount(current.paid_amount) > 0:
                raise _Refusal(
                    "INVOICE_ALREADY_PAID",
                    f"vendor invoice {key} v{current.version} is paid; a paid invoice is terminal.",
                    "invoice_id",
                )
            for batch_versions in self.config.payment_batches.values():
                for batch in batch_versions:
                    if batch.status != "READY":
                        continue
                    if self._cancelled_out(batch.batch_id, batch.version):
                        continue
                    for line in batch.lines:
                        if line.payee_type != "VENDOR" or line.reference_id != key:
                            continue
                        if batch.transmission_state == "SENT" or batch.settlement_state == "SETTLED":
                            raise _Refusal(
                                "SENT_BATCH_COMMITTED",
                                f"vendor invoice {key} is committed in payment batch "
                                f"{batch.batch_id} v{batch.version}; cancel or correct that batch first.",
                                "invoice_id",
                            )
            vendor = self.config.vendors.get(vendor_id) if isinstance(vendor_id, str) else None
            if vendor is None:
                raise _Refusal(
                    "UNKNOWN_VENDOR",
                    f"vendor_id must be a vendor from list_reference_data; {vendor_id!r} is not one.",
                    "vendor_id",
                )
            if vendor.status != "ACTIVE":
                raise _Refusal("INACTIVE_VENDOR", f"vendor {vendor_id} is {vendor.status}.", "vendor_id")
            number = _str_in(vendor_invoice_number, "vendor_invoice_number")
            invoice_day = _date_in(invoice_date, "invoice_date")
            due_day = _date_in(due_date, "due_date")
            if due_day < invoice_day:
                raise _Refusal(
                    "INVALID_DUE_DATE",
                    f"due_date {due_day.isoformat()} must not precede invoice_date "
                    f"{invoice_day.isoformat()}.",
                    "due_date",
                )
            if currency != "USD":
                raise _Refusal(
                    "UNSUPPORTED_CURRENCY", 'currency must be "USD"; AP payables are USD only.', "currency"
                )
            for other_id, other_versions in self.config.vendor_invoices.items():
                if other_id == key or not other_versions:
                    continue
                other = other_versions[-1]
                if other.approval_status == "VOID":
                    continue
                if other.vendor_id == vendor_id and other.vendor_invoice_number == number:
                    raise _Refusal(
                        "DUPLICATE_VENDOR_INVOICE_NUMBER",
                        f"vendor invoice number {number} is already held by {other_id} "
                        f"v{other.version} for vendor {vendor_id}.",
                        "vendor_invoice_number",
                    )
            order = self._resolve_po(po_id, vendor_id)
            new_version = current.version + 1
            invoice_lines = self._build_invoice_lines(lines, order, new_version)
            match_status, hold_reason = self._match_lines(
                order, invoice_lines, exclude_invoice_id=key
            )
            total = sum((_amount(line.amount) for line in invoice_lines), Decimal("0.00"))
            revised = VendorInvoice(
                invoice_id=key,
                version=new_version,
                vendor_id=vendor_id,
                vendor_invoice_number=number,
                invoice_date=invoice_day.isoformat(),
                due_date=due_day.isoformat(),
                currency="USD",
                lines=invoice_lines,
                total_amount=float(total.quantize(CENT, rounding=ROUND_HALF_UP)),
                match_status=match_status,
                approval_status="HELD" if hold_reason else "PENDING",
                payment_status="UNPAID",
                paid_amount=0.0,
                open_amount=float(total.quantize(CENT, rounding=ROUND_HALF_UP)),
                received_at=self.config.current_time,
                approved_at=None,
                hold_reason=hold_reason,
                override_reason=None,
            )
            self._remove_from_drafts("VENDOR", key)
            versions.append(revised)
            return self._invoice_payload(revised)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def void_vendor_invoice(self, invoice_id: str) -> dict:
        """Terminally void an unpaid vendor invoice that no payment batch references.

        Args:
            invoice_id: Current vendor invoice ID to void. Any unsent draft line must be removed or
                the draft discarded first; paid and batch-referenced invoices are refused.

        Returns:
            Object with invoice_id, version, approval_status VOID, payment_status, paid_amount 0.00
            and open_amount 0.00, or an error envelope. The invoice identity is unchanged.
        """
        try:
            key = _str_in(invoice_id, "invoice_id")
            versions = self.config.vendor_invoices.get(key)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_VENDOR_INVOICE",
                    f"invoice_id {key} is not a recorded vendor invoice; use list_payables.",
                    "invoice_id",
                )
            invoice = versions[-1]
            if invoice.approval_status == "VOID":
                raise _Refusal(
                    "INVOICE_VOID", f"vendor invoice {key} v{invoice.version} is already VOID.",
                    "invoice_id",
                )
            if invoice.payment_status == "PAID" or _amount(invoice.paid_amount) > 0:
                raise _Refusal(
                    "INVOICE_ALREADY_PAID",
                    f"vendor invoice {key} v{invoice.version} is paid; a paid invoice is terminal.",
                    "invoice_id",
                )
            referenced = self._any_batch_for_invoice(key)
            if referenced is not None:
                raise _Refusal(
                    "BATCH_REFERENCED",
                    f"vendor invoice {key} is referenced by payment batch {referenced.batch_id} "
                    f"v{referenced.version}; remove that line or discard the draft first.",
                    "invoice_id",
                )
            invoice.approval_status = "VOID"
            invoice.open_amount = 0.0
            return {
                "invoice_id": invoice.invoice_id,
                "version": invoice.version,
                "approval_status": invoice.approval_status,
                "payment_status": invoice.payment_status,
                "paid_amount": invoice.paid_amount,
                "open_amount": invoice.open_amount,
            }
        except _Refusal as exc:
            return exc.envelope()

    # -- reimbursement intake ----------------------------------------------
    @tool
    def import_reimbursement_batch(
        self,
        batch_id: str,
        version: int,
        report_id: str,
        employee_id: str,
        reimbursement_total: float,
        currency: str,
        payment_method: Literal["ACH", "CHECK"],
        pay_date: str,
        status: Literal["APPROVED", "VOID"],
    ) -> dict:
        """Receive an ExpenseReview reimbursement batch wire and preserve every version verbatim.

        Args:
            batch_id: Exact reimbursement batch ID from ExpenseReview.
            version: Positive version; the highest received non-terminal version becomes current.
            report_id: ExpenseReview report ID, preserved verbatim.
            employee_id: ACTIVE employee ID from list_reference_data.
            reimbursement_total: Positive USD amount to reimburse, at most two decimals.
            currency: Must be "USD".
            payment_method: "ACH" or "CHECK".
            pay_date: Calendar scheduled pay date, YYYY-MM-DD; retained when status is VOID.
            status: "APPROVED" or "VOID"; VOID is terminal.

        Returns:
            The stored wire record with received_at and payment_state UNPAID, or an error envelope.
            An exact duplicate import is refused without writes; VOID removes unsent draft lines.
        """
        try:
            key = _str_in(batch_id, "batch_id")
            wanted = _int_in(version, "version")
            report = _str_in(report_id, "report_id")
            employee_key = _str_in(employee_id, "employee_id")
            employee = self.config.employees.get(employee_key)
            if employee is None:
                raise _Refusal(
                    "UNKNOWN_EMPLOYEE",
                    f"employee_id {employee_key} is not an AP employee reference; use list_reference_data.",
                    "employee_id",
                )
            if employee.status != "ACTIVE":
                raise _Refusal(
                    "INACTIVE_EMPLOYEE", f"employee {employee_key} is {employee.status}.", "employee_id"
                )
            total = _money_in(reimbursement_total, "reimbursement_total")
            if currency != "USD":
                raise _Refusal(
                    "UNSUPPORTED_CURRENCY", 'currency must be "USD"; AP payables are USD only.', "currency"
                )
            if payment_method not in ("ACH", "CHECK"):
                raise _Refusal(
                    "INVALID_PAYMENT_METHOD", 'payment_method must be "ACH" or "CHECK".', "payment_method"
                )
            pay_day = _date_in(pay_date, "pay_date")
            if status not in ("APPROVED", "VOID"):
                raise _Refusal(
                    "INVALID_STATUS", 'status must be "APPROVED" or "VOID".', "status"
                )
            wire = {
                "batch_id": key,
                "version": wanted,
                "report_id": report,
                "employee_id": employee_key,
                "reimbursement_total": float(total),
                "currency": "USD",
                "payment_method": payment_method,
                "pay_date": pay_day.isoformat(),
                "status": status,
            }
            versions = self.config.reimbursement_batches.get(key)
            if versions:
                for existing in versions:
                    if existing.version != wanted:
                        continue
                    if self._wire_matches_batch(existing, wire):
                        raise _Refusal(
                            "DUPLICATE_IMPORT",
                            f"reimbursement batch {key} v{wanted} has already been imported.",
                            "version",
                        )
                    raise _Refusal(
                        "VERSION_CONFLICT",
                        f"reimbursement batch {key} v{wanted} was already imported with different values.",
                        "version",
                    )
                top = versions[-1]
                if wanted < top.version:
                    raise _Refusal(
                        "STALE_VERSION",
                        f"reimbursement batch {key} v{wanted} is older than the current v{top.version}.",
                        "version",
                    )
                if top.status == "VOID":
                    raise _Refusal(
                        "TERMINAL_VERSION",
                        f"reimbursement batch {key} v{top.version} is VOID; the version chain is terminal.",
                        "version",
                    )
                new_version = wanted
            else:
                if wanted != 1:
                    raise _Refusal(
                        "INVALID_VERSION",
                        f"reimbursement batch {key} has no received version; the first version must be 1.",
                        "version",
                    )
                versions = []
                new_version = 1
            record = ReceivedReimbursementBatch(
                batch_id=key,
                version=new_version,
                report_id=report,
                employee_id=employee_key,
                reimbursement_total=float(total),
                currency="USD",
                payment_method=payment_method,
                pay_date=pay_day.isoformat(),
                status=status,
                received_at=self.config.current_time,
                payment_state="UNPAID",
            )
            if not versions:
                self.config.reimbursement_batches[key] = [record]
            else:
                versions.append(record)
            if status == "VOID":
                self._remove_from_drafts("EMPLOYEE", key)
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @staticmethod
    def _wire_matches_batch(record: ReceivedReimbursementBatch, wire: dict) -> bool:
        return (
            record.batch_id == wire["batch_id"]
            and record.version == wire["version"]
            and record.report_id == wire["report_id"]
            and record.employee_id == wire["employee_id"]
            and _amount(record.reimbursement_total) == _amount(wire["reimbursement_total"])
            and record.currency == wire["currency"]
            and record.payment_method == wire["payment_method"]
            and record.pay_date == wire["pay_date"]
            and record.status == wire["status"]
        )

    # -- payment batches ----------------------------------------------------
    @tool
    def save_payment_batch(
        self,
        payment_date: str,
        currency: str,
        funding_account: str,
        lines: list,
        batch_id: Optional[str] = None,
    ) -> dict:
        """Create or edit an unsent READY payment-batch draft after validating every line.

        Args:
            payment_date: Calendar scheduled payment date, YYYY-MM-DD.
            currency: Must be "USD".
            funding_account: Bank account from list_reference_data; only "BANK-OPER-01".
            lines: Non-empty list of objects with payee_type EMPLOYEE or VENDOR, payee_id, amount
                (positive USD, two decimals), reference_id and optional payment_id. Employee lines
                must equal the full reimbursement_total; vendor lines may pay part of open_amount.
            batch_id: Optional existing or new payment-batch ID; AP generates PB-2026-NNNN if omitted.

        Returns:
            The local draft with batch_id, version, totals, lines, transmission_state UNSENT and
            settlement_state OPEN, or an error envelope. Nothing is sent to Treasury here.
        """
        try:
            if currency != "USD":
                raise _Refusal(
                    "UNSUPPORTED_CURRENCY", 'currency must be "USD"; AP payables are USD only.', "currency"
                )
            account_key = _str_in(funding_account, "funding_account")
            account = self.config.bank_accounts.get(account_key)
            if account is None:
                raise _Refusal(
                    "UNKNOWN_FUNDING_ACCOUNT",
                    f"funding_account {account_key} is not an AP bank account; use list_reference_data.",
                    "funding_account",
                )
            if account.currency != "USD":
                raise _Refusal(
                    "UNSUPPORTED_CURRENCY",
                    f"bank account {account_key} is {account.currency}; payment batches must be USD.",
                    "funding_account",
                )
            pay_day = _date_in(payment_date, "payment_date")
            if batch_id is None:
                resolved = self._alloc_id(
                    self.config.payment_batches.keys(), "PB", self._referenced_ids()
                )
                mode = "new"
                versions = None
                target_version = 1
            else:
                resolved = _str_in(batch_id, "batch_id")
                versions = self.config.payment_batches.get(resolved)
                if not versions:
                    mode = "new"
                    target_version = 1
                else:
                    top = versions[-1]
                    if top.status == "READY" and top.transmission_state == "UNSENT":
                        mode = "edit"
                        target_version = top.version
                    elif (
                        top.status == "READY"
                        and top.transmission_state == "SENT"
                        and top.settlement_state == "OPEN"
                    ):
                        mode = "correct"
                        target_version = top.version + 1
                    elif top.status == "CANCELLED":
                        raise _Refusal(
                            "BATCH_TERMINAL",
                            f"payment batch {resolved} v{top.version} is CANCELLED; use a new batch_id.",
                            "batch_id",
                        )
                    else:
                        raise _Refusal(
                            "BATCH_TERMINAL",
                            f"payment batch {resolved} v{top.version} is {top.settlement_state}; "
                            "no further versions are accepted.",
                            "batch_id",
                        )
            built = self._build_payment_lines(lines, resolved, resolved)
            total = sum((_amount(line.amount) for line in built), Decimal("0.00"))
            draft = PaymentBatch(
                batch_id=resolved,
                version=target_version,
                payment_date=pay_day.isoformat(),
                currency="USD",
                total_amount=float(total.quantize(CENT, rounding=ROUND_HALF_UP)),
                payment_count=len(built),
                funding_account=account.account_id,
                status="READY",
                lines=built,
                transmission_state="UNSENT",
                settlement_state="OPEN",
                exported_at=None,
                settlement_exception=None,
            )
            if mode == "edit":
                versions[-1] = draft
            elif mode == "correct":
                versions.append(draft)
            else:
                self.config.payment_batches[resolved] = [draft]
            return draft.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def discard_payment_batch(self, batch_id: str) -> dict:
        """Delete an unsent payment-batch draft and release its local reservations.

        Args:
            batch_id: Payment-batch ID whose highest version is an unsent draft. A sent version
                cannot be discarded; cancel or correct it instead.

        Returns:
            Object with batch_id, discarded_version and active_version (the version that became
            current again, or null when the batch was removed), or an error envelope.
        """
        try:
            key = _str_in(batch_id, "batch_id")
            versions = self.config.payment_batches.get(key)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_BATCH",
                    f"batch_id {key} is not an existing payment batch; use list_payment_batches.",
                    "batch_id",
                )
            top = versions[-1]
            if top.transmission_state != "UNSENT":
                raise _Refusal(
                    "BATCH_ALREADY_SENT",
                    f"payment batch {key} v{top.version} has been sent to TreasuryOperations; "
                    "cancel or correct it instead of discarding.",
                    "batch_id",
                )
            discarded = versions.pop().version
            if versions:
                active = versions[-1].version
            else:
                del self.config.payment_batches[key]
                active = None
            return {
                "batch_id": key,
                "discarded_version": discarded,
                "active_version": active,
            }
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def export_payment_batch(self, batch_id: str) -> dict:
        """Send the current unsent READY or CANCELLED payment-batch version to TreasuryOperations.

        Args:
            batch_id: Payment-batch ID whose highest version is unsent. READY batches are revalidated
                line by line before transmission; a CANCELLED version requires a sent READY
                predecessor still awaiting settlement or holding a settlement exception.

        Returns:
            Exactly the shared wire keys: batch_id, version, payment_date, currency, total_amount,
            payment_count, funding_account, status and lines, or an error envelope. Local
            transmission and settlement state are not part of the wire.
        """
        try:
            key = _str_in(batch_id, "batch_id")
            versions = self.config.payment_batches.get(key)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_BATCH",
                    f"batch_id {key} is not an existing payment batch; use list_payment_batches.",
                    "batch_id",
                )
            top = versions[-1]
            if top.transmission_state == "SENT":
                raise _Refusal(
                    "ALREADY_EXPORTED",
                    f"payment batch {key} v{top.version} has already been sent to TreasuryOperations.",
                    "batch_id",
                )
            if top.status == "READY":
                if not top.lines:
                    raise _Refusal(
                        "EMPTY_BATCH",
                        f"payment batch {key} v{top.version} is READY with no lines; add lines or discard it.",
                        "lines",
                    )
                rebuilt = self._build_payment_lines(
                    [line.model_dump() for line in top.lines], key, key
                )
                total = sum((_amount(line.amount) for line in rebuilt), Decimal("0.00"))
                top.lines = rebuilt
                top.total_amount = float(total.quantize(CENT, rounding=ROUND_HALF_UP))
                top.payment_count = len(rebuilt)
                top.transmission_state = "SENT"
                top.exported_at = self.config.current_time
                top.settlement_state = "OPEN"
                top.settlement_exception = None
            elif top.status == "CANCELLED":
                prior = versions[-2] if len(versions) >= 2 else None
                if (
                    prior is None
                    or prior.status != "READY"
                    or prior.transmission_state != "SENT"
                    or prior.settlement_state not in ("OPEN", "EXCEPTION")
                ):
                    raise _Refusal(
                        "NO_SENT_PREDECESSOR",
                        f"payment batch {key} v{top.version} is CANCELLED without a sent READY "
                        "predecessor awaiting settlement.",
                        "batch_id",
                    )
                if prior.settlement_state == "OPEN":
                    for confirmation in self.config.payment_confirmations.values():
                        if confirmation.batch_id == key and confirmation.version == prior.version:
                            raise _Refusal(
                                "CONFIRMATION_RECEIVED",
                                f"payment batch {key} v{prior.version} already has Treasury confirmation "
                                f"{confirmation.confirmation_id}; cancellation is no longer possible.",
                                "batch_id",
                            )
                top.transmission_state = "SENT"
                top.exported_at = self.config.current_time
                top.settlement_state = "CANCELLED"
                top.settlement_exception = None
            else:
                raise _Refusal(
                    "INVALID_BATCH_STATUS",
                    f"payment batch {key} v{top.version} has status {top.status}.",
                    "batch_id",
                )
            return self._batch_wire(top)
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def cancel_payment_batch(self, batch_id: str) -> dict:
        """Prepare an unsent CANCELLED replacement version for a sent but unsettled payment batch.

        Args:
            batch_id: Payment-batch ID whose highest sent version is READY and still awaiting
                settlement, or holds a settlement exception (amount/count mismatch) that must be
                released so the liability can be re-batched. Any unsent draft above it is discarded.

        Returns:
            The CANCELLED draft with version, empty lines, total_amount 0.00, payment_count 0,
            transmission_state UNSENT and settlement_state OPEN, or an error envelope. Call
            export_payment_batch to send the cancellation to TreasuryOperations; its export
            releases the local commitment so affected receipts and invoices can be voided or held.
        """
        try:
            key = _str_in(batch_id, "batch_id")
            versions = self.config.payment_batches.get(key)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_BATCH",
                    f"batch_id {key} is not an existing payment batch; use list_payment_batches.",
                    "batch_id",
                )
            if versions[-1].status == "CANCELLED":
                raise _Refusal(
                    "ALREADY_CANCELLED",
                    f"payment batch {key} already has a CANCELLED version v{versions[-1].version}.",
                    "batch_id",
                )
            sent_index = None
            for index in range(len(versions) - 1, -1, -1):
                candidate = versions[index]
                if (
                    candidate.status == "READY"
                    and candidate.transmission_state == "SENT"
                    and candidate.settlement_state in ("OPEN", "EXCEPTION")
                ):
                    sent_index = index
                    break
            if sent_index is None:
                raise _Refusal(
                    "NO_SENT_BATCH",
                    f"payment batch {key} has no sent READY version awaiting settlement; edit or "
                    "discard the unsent draft instead.",
                    "batch_id",
                )
            sent = versions[sent_index]
            if sent.settlement_state == "OPEN":
                for confirmation in self.config.payment_confirmations.values():
                    if confirmation.batch_id == key and confirmation.version == sent.version:
                        raise _Refusal(
                            "TERMINAL_CONFIRMATION",
                            f"payment batch {key} v{sent.version} already has Treasury confirmation "
                            f"{confirmation.confirmation_id} ({confirmation.status}); it cannot be cancelled.",
                            "batch_id",
                        )
            cancellation = PaymentBatch(
                batch_id=key,
                version=sent.version + 1,
                payment_date=sent.payment_date,
                currency=sent.currency,
                total_amount=0.0,
                payment_count=0,
                funding_account=sent.funding_account,
                status="CANCELLED",
                lines=[],
                transmission_state="UNSENT",
                settlement_state="OPEN",
                exported_at=None,
                settlement_exception=None,
            )
            del versions[sent_index + 1:]
            versions.append(cancellation)
            return cancellation.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    # -- confirmation intake -------------------------------------------------
    @tool
    def import_payment_confirmation(
        self,
        batch_id: str,
        version: int,
        confirmation_id: str,
        payment_date: str,
        currency: str,
        total_paid: float,
        payment_count: int,
        bank_reference: str,
        status: Literal["SETTLED", "RETURNED"],
    ) -> dict:
        """Receive TreasuryOperations payment evidence and settle, return or flag the named batch version.

        Args:
            batch_id: Payment batch confirmed by Treasury.
            version: Exact sent READY payment-batch version confirmed.
            confirmation_id: Exact Treasury confirmation ID, unique per import.
            payment_date: Calendar bank payment date, YYYY-MM-DD; not later than today in
                America/New_York.
            currency: Must be "USD".
            total_paid: USD actually debited; 0.00 when status is RETURNED.
            payment_count: Integer payment count reported by Treasury.
            bank_reference: Treasury bank reference, preserved verbatim.
            status: "SETTLED" or "RETURNED".

        Returns:
            The stored confirmation with received_at, or an error envelope. SETTLED with matching
            amount and count applies each line to its source; RETURNED releases reservations; a
            mismatch is preserved as a local settlement exception.
        """
        try:
            key = _str_in(batch_id, "batch_id")
            wanted = _int_in(version, "version")
            confirmation_key = _str_in(confirmation_id, "confirmation_id")
            pay_day = _date_in(payment_date, "payment_date")
            today = self._ny_today()
            if pay_day > today:
                raise _Refusal(
                    "FUTURE_PAYMENT_DATE",
                    f"payment_date {pay_day.isoformat()} is later than today in America/New_York "
                    f"({today.isoformat()}).",
                    "payment_date",
                )
            if currency != "USD":
                raise _Refusal(
                    "UNSUPPORTED_CURRENCY", 'currency must be "USD"; AP payables are USD only.', "currency"
                )
            paid = _money_in(total_paid, "total_paid", allow_zero=True)
            count = _int_in(payment_count, "payment_count", minimum=0)
            reference = _str_in(bank_reference, "bank_reference")
            if status not in ("SETTLED", "RETURNED"):
                raise _Refusal(
                    "INVALID_STATUS", 'status must be "SETTLED" or "RETURNED".', "status"
                )
            wire = {
                "batch_id": key,
                "version": wanted,
                "confirmation_id": confirmation_key,
                "payment_date": pay_day.isoformat(),
                "currency": "USD",
                "total_paid": float(paid),
                "payment_count": count,
                "bank_reference": reference,
                "status": status,
            }
            existing = self.config.payment_confirmations.get(confirmation_key)
            if existing is not None:
                if self._confirmation_payload(existing) == wire:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"payment confirmation {confirmation_key} has already been imported.",
                        "confirmation_id",
                    )
                raise _Refusal(
                    "CONFIRMATION_CONFLICT",
                    f"payment confirmation {confirmation_key} already exists with different values.",
                    "confirmation_id",
                )
            for confirmation in self.config.payment_confirmations.values():
                if confirmation.batch_id != key or confirmation.version != wanted:
                    continue
                if self._confirmation_payload(confirmation) == wire:
                    raise _Refusal(
                        "DUPLICATE_IMPORT",
                        f"payment batch {key} v{wanted} already has confirmation "
                        f"{confirmation.confirmation_id}.",
                        "version",
                    )
                raise _Refusal(
                    "CONFIRMATION_CONFLICT",
                    f"payment batch {key} v{wanted} already has confirmation "
                    f"{confirmation.confirmation_id} with different values.",
                    "version",
                )
            versions = self.config.payment_batches.get(key)
            if not versions:
                raise _Refusal(
                    "UNKNOWN_BATCH",
                    f"batch_id {key} is not an existing payment batch; use list_payment_batches.",
                    "batch_id",
                )
            for candidate in versions:
                if candidate.version > wanted and candidate.transmission_state == "SENT":
                    raise _Refusal(
                        "STALE_VERSION",
                        f"payment batch {key} v{wanted} is not current; v{candidate.version} was sent later.",
                        "version",
                    )
            target = next((candidate for candidate in versions if candidate.version == wanted), None)
            if target is None:
                raise _Refusal(
                    "UNKNOWN_VERSION",
                    f"payment batch {key} has no version {wanted}.",
                    "version",
                )
            if target.status != "READY" or target.transmission_state != "SENT":
                raise _Refusal(
                    "BATCH_NOT_SENT",
                    f"payment batch {key} v{wanted} is not a sent READY batch; only sent READY "
                    "batches can be confirmed.",
                    "version",
                )
            if target.settlement_state != "OPEN":
                raise _Refusal(
                    "BATCH_TERMINAL",
                    f"payment batch {key} v{wanted} is already {target.settlement_state}.",
                    "version",
                )
            if status == "RETURNED" and paid != Decimal("0.00"):
                raise _Refusal(
                    "INVALID_RETURN_AMOUNT",
                    f"a RETURNED confirmation must have total_paid 0.00; received {paid}.",
                    "total_paid",
                )
            batch_total = _amount(target.total_amount)
            matched = paid == batch_total and count == target.payment_count
            record = PaymentConfirmation(
                batch_id=key,
                version=wanted,
                confirmation_id=confirmation_key,
                payment_date=pay_day.isoformat(),
                currency="USD",
                total_paid=float(paid),
                payment_count=count,
                bank_reference=reference,
                status=status,
                received_at=self.config.current_time,
            )
            kept = [candidate for candidate in versions if candidate.version <= wanted]
            if len(kept) != len(versions):
                versions[:] = kept
            exceptions: List[str] = []
            if status == "RETURNED":
                target.settlement_state = "RETURNED"
            elif matched:
                target.settlement_state = "SETTLED"
                for line in target.lines:
                    line_amount = _amount(line.amount)
                    if line.payee_type == "VENDOR":
                        invoices = self.config.vendor_invoices.get(line.reference_id)
                        if not invoices:
                            exceptions.append(
                                f"vendor invoice {line.reference_id} not found; {line_amount} not applied"
                            )
                            continue
                        invoice = invoices[-1]
                        if invoice.approval_status == "VOID":
                            exceptions.append(
                                f"vendor invoice {line.reference_id} was VOID; {line_amount} not applied"
                            )
                            continue
                        open_amount = _amount(invoice.open_amount)
                        applied = line_amount if line_amount <= open_amount else open_amount
                        if applied != line_amount:
                            exceptions.append(
                                f"vendor invoice {line.reference_id} was paid {line_amount} against "
                                f"open {open_amount}; overpayment recorded locally"
                            )
                        invoice.paid_amount = float(
                            (_amount(invoice.paid_amount) + applied).quantize(
                                CENT, rounding=ROUND_HALF_UP
                            )
                        )
                        remaining = _amount(invoice.total_amount) - _amount(invoice.paid_amount)
                        if remaining < 0:
                            remaining = Decimal("0.00")
                        invoice.open_amount = float(remaining.quantize(CENT, rounding=ROUND_HALF_UP))
                        invoice.payment_status = (
                            "PAID" if remaining == 0 else "PARTIALLY_PAID"
                        )
                    else:
                        batches = self.config.reimbursement_batches.get(line.reference_id)
                        if not batches:
                            exceptions.append(
                                f"reimbursement batch {line.reference_id} not found; "
                                f"{line_amount} not applied"
                            )
                            continue
                        batch = batches[-1]
                        if batch.status != "APPROVED":
                            exceptions.append(
                                f"reimbursement batch {line.reference_id} is {batch.status}; "
                                f"{line_amount} not applied"
                            )
                            continue
                        batch.payment_state = "PAID"
            else:
                target.settlement_state = "EXCEPTION"
                exceptions.append(
                    f"Treasury reported total_paid {paid} and payment_count {count}; batch expects "
                    f"{batch_total} and {target.payment_count}; no line allocation applied"
                )
            target.settlement_exception = "; ".join(exceptions) if exceptions else None
            self.config.payment_confirmations[confirmation_key] = record
            return record.model_dump()
        except _Refusal as exc:
            return exc.envelope()

    # -- AP aging -----------------------------------------------------------
    def _aging_bucket(self, due: date, as_of: date) -> str:
        overdue = (as_of - due).days
        if overdue <= 0:
            return "current_amount"
        if overdue <= 30:
            return "days_30"
        if overdue <= 60:
            return "days_60"
        return "days_90_plus"

    @tool
    def export_ap_aging(self, period: str, as_of_date: str, currency: str) -> dict:
        """Build and export the versioned September 2026 AP aging snapshot to MonthEndClose.

        Args:
            period: YYYY-MM period; must be "2026-09" for this close.
            as_of_date: Calendar aging date within 2026-09-01 through 2026-09-30, YYYY-MM-DD.
            currency: Must be "USD".

        Returns:
            Exactly the shared wire keys: aging_id, version, period, as_of_date, currency,
            total_ap, current_amount, days_30, days_60, days_90_plus and status, or an error
            envelope. Re-export creates a new FINAL version and marks prior ones SUPERSEDED.
        """
        try:
            close_period = _str_in(period, "period")
            if not re.fullmatch(r"\d{4}-\d{2}", close_period):
                raise _Refusal(
                    "INVALID_PERIOD", f"period must be YYYY-MM; received {close_period!r}.", "period"
                )
            if close_period != CLOSE_PERIOD:
                raise _Refusal(
                    "UNSUPPORTED_PERIOD",
                    f"period must be {CLOSE_PERIOD} for the September 2026 close.",
                    "period",
                )
            as_of = _date_in(as_of_date, "as_of_date")
            if as_of < CLOSE_MONTH_START or as_of > CLOSE_MONTH_END:
                raise _Refusal(
                    "UNSUPPORTED_AS_OF_DATE",
                    "as_of_date must fall within 2026-09-01 through 2026-09-30.",
                    "as_of_date",
                )
            if as_of > self._ny_today():
                raise _Refusal(
                    "FUTURE_AS_OF_DATE",
                    f"as_of_date {as_of.isoformat()} is later than today in America/New_York "
                    f"({self._ny_today().isoformat()}).",
                    "as_of_date",
                )
            if currency != "USD":
                raise _Refusal(
                    "UNSUPPORTED_CURRENCY", 'currency must be "USD"; AP aging is a USD snapshot.',
                    "currency",
                )
            buckets = {
                "current_amount": Decimal("0.00"),
                "days_30": Decimal("0.00"),
                "days_60": Decimal("0.00"),
                "days_90_plus": Decimal("0.00"),
            }
            for versions in self.config.vendor_invoices.values():
                if not versions:
                    continue
                invoice = versions[-1]
                if invoice.approval_status != "APPROVED":
                    continue
                open_amount = _amount(invoice.open_amount)
                if open_amount <= 0:
                    continue
                if date.fromisoformat(invoice.invoice_date) > as_of:
                    continue
                due = date.fromisoformat(invoice.due_date)
                buckets[self._aging_bucket(due, as_of)] += open_amount
            for versions in self.config.reimbursement_batches.values():
                if not versions:
                    continue
                batch = versions[-1]
                if batch.status != "APPROVED":
                    continue
                if batch.payment_state != "UNPAID":
                    continue
                pay_day = date.fromisoformat(batch.pay_date)
                if pay_day > as_of:
                    continue
                buckets[self._aging_bucket(pay_day, as_of)] += _amount(batch.reimbursement_total)
            total = sum(buckets.values(), Decimal("0.00")).quantize(CENT, rounding=ROUND_HALF_UP)
            aging_id = f"AP-{close_period}"
            versions = self.config.ap_aging_snapshots.get(aging_id)
            if versions:
                next_version = versions[-1].version + 1
            else:
                next_version = 1
                versions = []
            snapshot = APAgingSnapshot(
                aging_id=aging_id,
                version=next_version,
                period=close_period,
                as_of_date=as_of.isoformat(),
                currency="USD",
                total_ap=float(total),
                current_amount=float(buckets["current_amount"].quantize(CENT, rounding=ROUND_HALF_UP)),
                days_30=float(buckets["days_30"].quantize(CENT, rounding=ROUND_HALF_UP)),
                days_60=float(buckets["days_60"].quantize(CENT, rounding=ROUND_HALF_UP)),
                days_90_plus=float(buckets["days_90_plus"].quantize(CENT, rounding=ROUND_HALF_UP)),
                status="FINAL",
                created_at=self.config.current_time,
            )
            for old in versions:
                old.status = "SUPERSEDED"
            if not versions:
                self.config.ap_aging_snapshots[aging_id] = [snapshot]
            else:
                versions.append(snapshot)
            return {
                "aging_id": snapshot.aging_id,
                "version": snapshot.version,
                "period": snapshot.period,
                "as_of_date": snapshot.as_of_date,
                "currency": snapshot.currency,
                "total_ap": snapshot.total_ap,
                "current_amount": snapshot.current_amount,
                "days_30": snapshot.days_30,
                "days_60": snapshot.days_60,
                "days_90_plus": snapshot.days_90_plus,
                "status": snapshot.status,
            }
        except _Refusal as exc:
            return exc.envelope()

    # -- reads --------------------------------------------------------------
    @tool
    def list_payables(
        self,
        invoice_id: Optional[str] = None,
        reimbursement_batch_id: Optional[str] = None,
    ) -> dict:
        """Return vendor invoices and received reimbursement batches with every version.

        Args:
            invoice_id: Optional vendor invoice ID filter; all versions of that invoice are returned.
            reimbursement_batch_id: Optional reimbursement batch ID filter; all received versions
                of that batch are returned.

        Returns:
            Object with vendor_invoices and reimbursement_batches; each row carries every retained
            wire or local field plus a derived current flag. Read-only.
        """
        try:
            invoices = []
            for key, versions in self.config.vendor_invoices.items():
                if invoice_id is not None and key != invoice_id:
                    continue
                if not versions:
                    continue
                top_version = versions[-1].version
                for invoice in versions:
                    row = invoice.model_dump()
                    row["current"] = invoice.version == top_version
                    invoices.append(row)
            batches = []
            for key, versions in self.config.reimbursement_batches.items():
                if reimbursement_batch_id is not None and key != reimbursement_batch_id:
                    continue
                if not versions:
                    continue
                top_version = versions[-1].version
                for batch in versions:
                    row = batch.model_dump()
                    row["current"] = batch.version == top_version
                    batches.append(row)
            return {"vendor_invoices": invoices, "reimbursement_batches": batches}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_payment_batches(self, batch_id: Optional[str] = None) -> dict:
        """Return payment batches and every version with exact wire lines plus local state.

        Args:
            batch_id: Optional payment-batch ID filter; all versions of that batch are returned.

        Returns:
            Object with payment_batches rows carrying batch_id, version, payment_date, currency,
            total_amount, payment_count, funding_account, status, lines, transmission_state,
            settlement_state, exported_at, settlement_exception and a current flag. Read-only.
        """
        try:
            rows = []
            for key, versions in self.config.payment_batches.items():
                if batch_id is not None and key != batch_id:
                    continue
                if not versions:
                    continue
                top_version = versions[-1].version
                for batch in versions:
                    row = batch.model_dump()
                    row["current"] = batch.version == top_version
                    rows.append(row)
            return {"payment_batches": rows}
        except _Refusal as exc:
            return exc.envelope()

    @tool
    def list_close_records(
        self,
        confirmation_id: Optional[str] = None,
        batch_id: Optional[str] = None,
        version: Optional[int] = None,
        aging_id: Optional[str] = None,
    ) -> dict:
        """Return imported Treasury payment confirmations and exported AP aging snapshots.

        Args:
            confirmation_id: Optional Treasury confirmation ID filter.
            batch_id: Optional payment-batch ID filter for confirmations.
            version: Optional payment-batch version filter for confirmations.
            aging_id: Optional AP aging ID filter, e.g. "AP-2026-09"; all versions are returned.

        Returns:
            Object with payment_confirmations (every wire field plus received_at) and
            ap_aging_snapshots (every wire field plus created_at), or an error envelope. Read-only.
        """
        try:
            confirmations = []
            for confirmation in self.config.payment_confirmations.values():
                if confirmation_id is not None and confirmation.confirmation_id != confirmation_id:
                    continue
                if batch_id is not None and confirmation.batch_id != batch_id:
                    continue
                if version is not None and confirmation.version != version:
                    continue
                confirmations.append(confirmation.model_dump())
            snapshots = []
            for key, versions in self.config.ap_aging_snapshots.items():
                if aging_id is not None and key != aging_id:
                    continue
                for snapshot in versions:
                    snapshots.append(snapshot.model_dump())
            return {
                "payment_confirmations": confirmations,
                "ap_aging_snapshots": snapshots,
            }
        except _Refusal as exc:
            return exc.envelope()


TOOL_CLASS = AccountsPayable
