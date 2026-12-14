"""LedgerBooks — internal double-entry book of record for the AccountsOffice.

Riverton, Oregon accounts office. The ledger accountant posts supplier bills keyed by
vendor bill number and accounting period, records and applies credit notes, allocates
partial and settled payments, and reads journal lines across June and July 2026.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import Annotated, Dict, List, Literal, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- helpers

LOCAL_TZ = timezone(timedelta(hours=-7))
CURRENCY_NAME = "United States Dollar"
CENT = Decimal("0.01")


def money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def to_cents(value: Decimal) -> int:
    return int(money(value) * 100)


def from_cents(cents: int) -> float:
    return float(Decimal(cents) / 100)


def parse_amount(raw, field_name: str) -> Decimal:
    """Parse a JSON number into an exact cent amount; reject non-finite values."""
    if isinstance(raw, bool) or not isinstance(raw, (int, float, Decimal)):
        raise ValueError(f"{field_name} must be a JSON number.")
    try:
        value = Decimal(str(raw))
    except Exception:
        raise ValueError(f"{field_name} must be a JSON number.")
    if not value.is_finite():
        raise ValueError(f"{field_name} must be a finite number.")
    return money(value)


def parse_qty(raw, field_name: str) -> Decimal:
    if isinstance(raw, bool) or not isinstance(raw, (int, float, Decimal)):
        raise ValueError(f"{field_name} must be a JSON number.")
    value = Decimal(str(raw))
    if not value.is_finite():
        raise ValueError(f"{field_name} must be a finite number.")
    if value <= 0:
        raise ValueError(f"{field_name} must be greater than zero.")
    return value


def parse_date(raw, field_name: str) -> date:
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} must be a YYYY-MM-DD date string.")
    try:
        parsed = date.fromisoformat(raw)
    except ValueError:
        raise ValueError(f"{field_name} must be a YYYY-MM-DD date.")
    if parsed.isoformat() != raw:
        raise ValueError(f"{field_name} must be a zero-padded YYYY-MM-DD date.")
    return parsed


def parse_period(raw, field_name: str) -> str:
    if not isinstance(raw, str):
        raise ValueError(f"{field_name} must be a YYYY-MM period string.")
    try:
        parsed = datetime.strptime(raw, "%Y-%m").date()
    except ValueError:
        raise ValueError(f"{field_name} must be a YYYY-MM period.")
    if parsed.strftime("%Y-%m") != raw:
        raise ValueError(f"{field_name} must be a YYYY-MM period.")
    return raw


def period_of(day: str) -> str:
    return day[:7]


def now_local(iso: str) -> datetime:
    return datetime.fromisoformat(iso).astimezone(LOCAL_TZ)


def stamp(iso: str) -> str:
    return now_local(iso).replace(microsecond=0).isoformat()


def local_day(iso: str) -> str:
    return now_local(iso).date().isoformat()


def fault(code: str, message: str, detail: str, element: str = "") -> dict:
    return {
        "Fault": {
            "Error": [
                {"Message": message, "Detail": detail, "code": code, "element": element}
            ],
            "type": "ValidationFault",
        }
    }


def refuse(code: str, message: str, detail: str, element: str = "") -> dict:
    return fault(code, message, detail, element)


def seq_from(prefix: str, existing: List[str], start: int) -> str:
    n = start
    taken = set(existing)
    while True:
        candidate = f"{prefix}{n:03d}"
        if candidate not in taken:
            return candidate
        n += 1


# --------------------------------------------------------------------------- models

class Ref(BaseModel):
    value: str
    name: str = ""


class Vendor(BaseModel):
    id: str
    display_name: str
    company_name: str = ""
    term_ref: str = "3"
    currency_ref: str = "USD"
    active: bool = True


class Account(BaseModel):
    id: str
    name: str
    fully_qualified_name: str
    account_type: Literal["Accounts Payable", "Bank", "Expense", "Cost of Goods Sold"]
    account_sub_type: str
    classification: Literal["Liability", "Asset", "Expense"]
    active: bool = True


class ItemDetail(BaseModel):
    item_id: str
    item_name: str
    qty: float
    unit_price: float
    billable_status: str = "NotBillable"


class AccountDetail(BaseModel):
    billable_status: str = "NotBillable"


class BillLine(BaseModel):
    id: str
    line_num: int
    description: str = ""
    amount: float
    detail_type: Literal["ItemBasedExpenseLineDetail", "AccountBasedExpenseLineDetail"]
    account_ref: Ref
    item_detail: Optional[ItemDetail] = None
    account_detail: Optional[AccountDetail] = None


class LinkedTxn(BaseModel):
    txn_id: str
    txn_type: Literal["Bill", "VendorCredit", "BillPayment", "JournalEntry"]
    txn_line_id: str = "0"


class MetaData(BaseModel):
    create_time: str
    last_updated_time: str


class Bill(BaseModel):
    id: str
    sync_token: str = "0"
    doc_number: str
    txn_date: str
    period: str
    due_date: str
    vendor_ref: Ref
    ap_account_ref: Ref
    sales_term_ref: Ref
    currency_ref: Ref
    exchange_rate: float = 1.0
    global_tax_calculation: str = "NotApplicable"
    total_amt: float
    applied_credit_amt: float = 0.0
    allocated_payment_amt: float = 0.0
    balance: float = 0.0
    status: Literal["Open", "PartiallyRelieved", "Settled", "Voided"] = "Open"
    line: List[BillLine] = Field(default_factory=list)
    linked_txn: List[LinkedTxn] = Field(default_factory=list)
    private_note: str = ""
    meta_data: MetaData


class VendorCredit(BaseModel):
    id: str
    sync_token: str = "0"
    doc_number: str
    txn_date: str
    period: str
    vendor_ref: Ref
    ap_account_ref: Ref
    currency_ref: Ref
    total_amt: float
    balance: float
    applied_amount: float = 0.0
    status: Literal["Unapplied", "PartiallyApplied", "Applied"] = "Unapplied"
    journal_reference: Optional[str] = None
    application_entry_id: Optional[str] = None
    line: List[BillLine] = Field(default_factory=list)
    linked_txn: List[LinkedTxn] = Field(default_factory=list)
    private_note: str = ""
    meta_data: MetaData


class CheckPayment(BaseModel):
    bank_account_ref: Ref
    print_status: Literal["NotSet", "NeedToPrint", "PrintComplete"] = "NotSet"


class CreditCardPayment(BaseModel):
    cc_account_ref: Ref


class PaymentLine(BaseModel):
    amount: float
    linked_txn: List[LinkedTxn] = Field(default_factory=list)


class BillPayment(BaseModel):
    id: str
    sync_token: str = "0"
    doc_number: str
    txn_date: str
    period: str
    bill_id: str
    vendor_ref: Ref
    ap_account_ref: Ref
    total_amt: float
    pay_type: Literal["Check", "CreditCard"]
    check_payment: Optional[CheckPayment] = None
    credit_card_payment: Optional[CreditCardPayment] = None
    currency_ref: Ref
    line: List[PaymentLine] = Field(default_factory=list)
    approval_id: Optional[str] = None
    private_note: str = ""
    status: Literal["Active", "Voided"] = "Active"
    meta_data: MetaData


class JournalLineDetail(BaseModel):
    posting_type: Literal["Debit", "Credit"]
    account_ref: Ref
    entity_type: Optional[str] = None
    entity_ref: Optional[Ref] = None


class JournalLine(BaseModel):
    id: str
    description: str = ""
    amount: float
    detail_type: str = "JournalEntryLineDetail"
    detail: JournalLineDetail


class JournalEntry(BaseModel):
    id: str
    sync_token: str = "0"
    doc_number: str
    txn_date: str
    period: str
    adjustment: bool = False
    currency_ref: Ref
    exchange_rate: float = 1.0
    source_type: Literal["VendorCredit", "JournalEntry"]
    credit_id: Optional[str] = None
    reversed_entry_id: Optional[str] = None
    line: List[JournalLine] = Field(default_factory=list)
    private_note: str = ""
    status: Literal["Posted", "Reversed"] = "Posted"
    meta_data: MetaData


# --------------------------------------------------------------------------- main model

AP_ID = "33"
BANK_ID = "35"
USD_REF = Ref(value="USD", name=CURRENCY_NAME)


def _seed_vendors() -> Dict[str, Vendor]:
    return {
        "56": Vendor(id="56", display_name="Northwind Supplies", company_name="Northwind Supplies LLC"),
        "57": Vendor(id="57", display_name="Cascade Paper & Packaging", company_name="Cascade Paper & Packaging Inc."),
        "58": Vendor(id="58", display_name="Willamette Tool Repair", company_name="Willamette Tool Repair Co."),
        "59": Vendor(id="59", display_name="Riverton Freight Co.", company_name="Riverton Freight Co."),
    }


def _seed_accounts() -> Dict[str, Account]:
    rows = [
        ("33", "Accounts Payable (A/P)", "Accounts Payable", "AccountsPayable", "Liability"),
        ("35", "Checking \u2013 Riverton", "Bank", "Checking", "Asset"),
        ("64", "Office Supplies", "Expense", "OfficeGeneralAdministrativeExpenses", "Expense"),
        ("65", "Repairs & Maintenance", "Expense", "RepairAndMaintenance", "Expense"),
        ("66", "Freight & Delivery", "Expense", "FreightAndDelivery", "Expense"),
        ("67", "Cost of Goods Sold \u2013 Materials", "Cost of Goods Sold", "SuppliesMaterialsCogs", "Expense"),
        ("69", "Ask My Accountant", "Expense", "AskMyAccountant", "Expense"),
    ]
    return {
        i: Account(id=i, name=n, fully_qualified_name=n, account_type=t, account_sub_type=s, classification=c)
        for i, n, t, s, c in rows
    }


def _line(line_id: str, num: int, description: str, amount: float, account: Account,
          qty: Optional[float] = None, unit_price: Optional[float] = None,
          item_id: Optional[str] = None, item_name: Optional[str] = None) -> BillLine:
    ref = Ref(value=account.id, name=account.name)
    if qty is not None and unit_price is not None:
        return BillLine(
            id=line_id, line_num=num, description=description, amount=amount,
            detail_type="ItemBasedExpenseLineDetail", account_ref=ref,
            item_detail=ItemDetail(item_id=item_id or account.id, item_name=item_name or description,
                                   qty=qty, unit_price=unit_price),
            account_detail=AccountDetail(),
        )
    return BillLine(
        id=line_id, line_num=num, description=description, amount=amount,
        detail_type="AccountBasedExpenseLineDetail", account_ref=ref,
        account_detail=AccountDetail(),
    )


NW4471_LINES = [
    ("Copy paper, case", 420.00, 10, 42.00, "12", "Copy paper", "64"),
    ("Cardstock, ream", 260.00, 20, 13.00, "13", "Cardstock", "64"),
    ("Toner cartridge, black", 540.00, 6, 90.00, "14", "Toner black", "64"),
    ("Toner cartridge, color", 480.00, 4, 120.00, "15", "Toner color", "64"),
    ("Shipping labels, roll", 180.00, 12, 15.00, "16", "Shipping labels", "64"),
    ("Packing tape, case", 210.00, 6, 35.00, "17", "Packing tape", "66"),
    ("Nitrile gloves, box", 420.00, 10, 42.00, "18", "Nitrile gloves", "64"),
    ("Safety glasses, pair", 300.00, 20, 15.00, "19", "Safety glasses", "64"),
    ("Pallet wrap, roll", 240.00, 8, 30.00, "20", "Pallet wrap", "66"),
    ("Work gloves, pair", 330.00, 10, 33.00, "21", "Work gloves", "64"),
    ("Binder clips, box", 220.00, 22, 10.00, "22", "Binder clips", "64"),
    ("Shipping cartons, bundle", 1220.00, 20, 61.00, "23", "Shipping cartons", "66"),
]


class MainModel(BaseModel):
    current_time: str = "2026-07-20T14:00:00+00:00"
    vendors: Dict[str, Vendor] = Field(default_factory=_seed_vendors)
    accounts: Dict[str, Account] = Field(default_factory=_seed_accounts)
    bills: Dict[str, Bill] = Field(default_factory=dict)
    vendor_credits: Dict[str, VendorCredit] = Field(default_factory=dict)
    bill_payments: Dict[str, BillPayment] = Field(default_factory=dict)
    journal_entries: Dict[str, JournalEntry] = Field(default_factory=dict)
    bill_seq: int = 148
    credit_seq: int = 213
    payment_seq: int = 392
    entry_seq: int = 514


def _opening() -> MainModel:
    state = MainModel()
    accounts = state.accounts
    stamp0 = "2026-07-06T08:41:12-07:00"
    lines = [
        _line(str(i + 1), i + 1, desc, amount, accounts[acct],
              qty=float(qty), unit_price=float(price), item_id=item, item_name=item_name)
        for i, (desc, amount, qty, price, item, item_name, acct) in enumerate(NW4471_LINES)
    ]
    state.bills["145"] = Bill(
        id="145", sync_token="0", doc_number="NW-4471", txn_date="2026-07-06",
        period="2026-07", due_date="2026-08-05",
        vendor_ref=Ref(value="56", name="Northwind Supplies"),
        ap_account_ref=Ref(value="33", name="Accounts Payable (A/P)"),
        sales_term_ref=Ref(value="3"), currency_ref=USD_REF,
        total_amt=4820.00, balance=4820.00, status="Open", line=lines,
        private_note="NW-4471, July 2026 close",
        meta_data=MetaData(create_time=stamp0, last_updated_time=stamp0),
    )
    state.vendor_credits["212"] = VendorCredit(
        id="212", sync_token="0", doc_number="CN-118", txn_date="2026-07-14",
        period="2026-07",
        vendor_ref=Ref(value="56", name="Northwind Supplies"),
        ap_account_ref=Ref(value="33", name="Accounts Payable (A/P)"),
        currency_ref=USD_REF, total_amt=84.00, balance=84.00, status="Unapplied",
        line=[_line("1", 1, "Short shipment, 2 of 10 units", 84.00, accounts["64"])],
        private_note="CN-118 against NW-4471, 2 of 10 units short-shipped",
        meta_data=MetaData(create_time="2026-07-14T09:02:51-07:00",
                           last_updated_time="2026-07-14T09:02:51-07:00"),
    )
    # June 2026 context: an open bill with a partial payment.
    june = Bill(
        id="144", sync_token="1", doc_number="CP-2201", txn_date="2026-06-18",
        period="2026-06", due_date="2026-07-18",
        vendor_ref=Ref(value="57", name="Cascade Paper & Packaging"),
        ap_account_ref=Ref(value="33", name="Accounts Payable (A/P)"),
        sales_term_ref=Ref(value="3"), currency_ref=USD_REF,
        total_amt=1200.00, applied_credit_amt=0.0, allocated_payment_amt=500.00,
        balance=700.00, status="PartiallyRelieved",
        line=[_line("1", 1, "Kraft mailers, bundle", 1200.00, accounts["66"],
                    qty=24.0, unit_price=50.0, item_id="31", item_name="Kraft mailers")],
        linked_txn=[LinkedTxn(txn_id="388", txn_type="BillPayment")],
        private_note="CP-2201, June 2026 close",
        meta_data=MetaData(create_time="2026-06-18T10:12:00-07:00",
                           last_updated_time="2026-06-30T15:02:00-07:00"),
    )
    state.bills["144"] = june
    state.bill_payments["388"] = BillPayment(
        id="388", sync_token="0", doc_number="CHK-0918", txn_date="2026-06-30",
        period="2026-06", bill_id="144",
        vendor_ref=Ref(value="57", name="Cascade Paper & Packaging"),
        ap_account_ref=Ref(value="33", name="Accounts Payable (A/P)"),
        total_amt=500.00, pay_type="Check",
        check_payment=CheckPayment(bank_account_ref=Ref(value="35", name="Checking \u2013 Riverton")),
        currency_ref=USD_REF,
        line=[PaymentLine(amount=500.00, linked_txn=[LinkedTxn(txn_id="144", txn_type="Bill")])],
        private_note="Partial payment on CP-2201",
        meta_data=MetaData(create_time="2026-06-30T15:02:00-07:00",
                           last_updated_time="2026-06-30T15:02:00-07:00"),
    )
    return state


# --------------------------------------------------------------------------- view helpers

def _bill_status(bill: Bill) -> str:
    if bill.status == "Voided":
        return "Voided"
    total = to_cents(Decimal(str(bill.total_amt)))
    applied = to_cents(Decimal(str(bill.applied_credit_amt))) + to_cents(Decimal(str(bill.allocated_payment_amt)))
    if applied == 0:
        return "Open"
    if applied >= total:
        return "Settled"
    return "PartiallyRelieved"


def _recompute_bill(bill: Bill) -> None:
    """Recompute balance and derived status from the recorded contributions."""
    if bill.status == "Voided":
        bill.balance = 0.0
        return
    total = to_cents(Decimal(str(bill.total_amt)))
    applied = to_cents(Decimal(str(bill.applied_credit_amt))) + to_cents(Decimal(str(bill.allocated_payment_amt)))
    bill.balance = from_cents(total - applied)
    bill.status = _bill_status(bill)


def _vendor_open(state: MainModel, vendor_id: str) -> float:
    cents = 0
    for bill in state.bills.values():
        if bill.vendor_ref.value == vendor_id and bill.status != "Voided":
            cents += to_cents(Decimal(str(bill.balance)))
    return from_cents(cents)


def _credit_status(credit: VendorCredit) -> str:
    total = to_cents(Decimal(str(credit.total_amt)))
    applied = to_cents(Decimal(str(credit.applied_amount)))
    if applied == 0:
        return "Unapplied"
    if applied >= total:
        return "Applied"
    return "PartiallyApplied"


def _recompute_credit(credit: VendorCredit) -> None:
    total = to_cents(Decimal(str(credit.total_amt)))
    applied = to_cents(Decimal(str(credit.applied_amount)))
    credit.balance = from_cents(total - applied)
    credit.status = _credit_status(credit)


def _journal_lines(state: MainModel) -> List[dict]:
    """Derived general-ledger view: one row per debit/credit posting."""
    rows: List[dict] = []
    for bill in state.bills.values():
        if bill.status == "Voided":
            continue
        for line in bill.line:
            rows.append({
                "journal_reference": bill.doc_number, "source_type": "Bill",
                "source_id": bill.id, "source_reference": bill.doc_number,
                "period": bill.period, "txn_date": bill.txn_date,
                "account": {"value": line.account_ref.value, "name": line.account_ref.name},
                "debit": line.amount, "credit": 0.0,
                "vendor_ref": {"value": bill.vendor_ref.value, "name": bill.vendor_ref.name},
                "description": line.description, "_order": 0,
            })
        rows.append({
            "journal_reference": bill.doc_number, "source_type": "Bill",
            "source_id": bill.id, "source_reference": bill.doc_number,
            "period": bill.period, "txn_date": bill.txn_date,
            "account": {"value": bill.ap_account_ref.value, "name": bill.ap_account_ref.name},
            "debit": 0.0, "credit": bill.total_amt,
            "vendor_ref": {"value": bill.vendor_ref.value, "name": bill.vendor_ref.name},
            "description": f"{bill.doc_number} posted to A/P", "_order": 0,
        })
    for payment in state.bill_payments.values():
        if payment.status == "Voided":
            continue
        rows.append({
            "journal_reference": payment.doc_number, "source_type": "BillPayment",
            "source_id": payment.id, "source_reference": payment.doc_number,
            "period": payment.period, "txn_date": payment.txn_date,
            "account": {"value": payment.ap_account_ref.value, "name": payment.ap_account_ref.name},
            "debit": payment.total_amt, "credit": 0.0,
            "vendor_ref": {"value": payment.vendor_ref.value, "name": payment.vendor_ref.name},
            "description": f"{payment.doc_number} allocated to bill {payment.bill_id}", "_order": 0,
        })
        bank = payment.check_payment.bank_account_ref if payment.check_payment else (
            payment.credit_card_payment.cc_account_ref if payment.credit_card_payment else None)
        if bank is not None:
            rows.append({
                "journal_reference": payment.doc_number, "source_type": "BillPayment",
                "source_id": payment.id, "source_reference": payment.doc_number,
                "period": payment.period, "txn_date": payment.txn_date,
                "account": {"value": bank.value, "name": bank.name},
                "debit": 0.0, "credit": payment.total_amt,
                "vendor_ref": {"value": payment.vendor_ref.value, "name": payment.vendor_ref.name},
                "description": f"{payment.doc_number} bank credit", "_order": 0,
            })
    # A reversed posting and its mirror are both emitted so the pair nets to zero;
    # dropping only the original would leave the mirror distorting every balance.
    for entry in state.journal_entries.values():
        for line in entry.line:
            rows.append({
                "journal_reference": entry.doc_number, "source_type": entry.source_type,
                "source_id": entry.id, "source_reference": entry.doc_number,
                "period": entry.period, "txn_date": entry.txn_date,
                "account": {"value": line.detail.account_ref.value, "name": line.detail.account_ref.name},
                "debit": line.amount if line.detail.posting_type == "Debit" else 0.0,
                "credit": line.amount if line.detail.posting_type == "Credit" else 0.0,
                "vendor_ref": ({"value": line.detail.entity_ref.value, "name": line.detail.entity_ref.name}
                               if line.detail.entity_ref else None),
                "description": line.description, "_order": 0,
            })
    rows.sort(key=lambda r: (r["txn_date"], r["source_type"], r["source_id"], r["journal_reference"]))
    return rows


def _account_balance(state: MainModel, account: Account) -> float:
    cents = 0
    for row in _journal_lines(state):
        if row["account"]["value"] != account.id:
            continue
        d = to_cents(Decimal(str(row["debit"])))
        c = to_cents(Decimal(str(row["credit"])))
        if account.account_type == "Accounts Payable":
            cents += c - d
        else:
            cents += d - c
    return from_cents(cents)


AUTHORING_POLICY = {
    "seed": ["/vendors", "/accounts", "/bills", "/vendor_credits", "/bill_payments", "/journal_entries"],
    "advance": ["/vendors", "/accounts"],
    "protected": [
        "/bill_seq", "/credit_seq", "/payment_seq", "/entry_seq",
        "/journal_entries/*/status", "/journal_entries/*/line",
    ],
    "collections": {
        "/bills": {"key": "id", "counter": "/bill_seq"},
        "/vendor_credits": {"key": "id", "counter": "/credit_seq"},
        "/bill_payments": {"key": "id", "counter": "/payment_seq"},
        "/journal_entries": {"key": "id", "counter": "/entry_seq"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Domain invariants the host cannot see: bill balance arithmetic and links."""
    old_bills = before.get("bills") or {}
    for bill_id, bill in (after.get("bills") or {}).items():
        if bill_id in old_bills:
            old = old_bills[bill_id]
            if old.get("status") == "Voided" and bill.get("status") != "Voided":
                raise ValueError(
                    f"bills/{bill_id}/status: a voided bill is terminal; "
                    f"accepted values here are only 'Voided'.")
        total = round(float(bill.get("total_amt") or 0) * 100)
        applied = round(float(bill.get("applied_credit_amt") or 0) * 100) + round(
            float(bill.get("allocated_payment_amt") or 0) * 100)
        balance = round(float(bill.get("balance") or 0) * 100)
        if bill.get("status") == "Voided":
            if balance != 0:
                raise ValueError(
                    f"bills/{bill_id}/balance: a voided bill must carry 0; "
                    f"received {bill.get('balance')}, accepted value is 0.")
        elif balance != total - applied:
            raise ValueError(
                f"bills/{bill_id}/balance: Balance must equal TotalAmt ({bill.get('total_amt')}) "
                f"minus applied credits and payments ({from_cents(applied)}); "
                f"accepted value is {from_cents(total - applied)}.")
        vendor = (bill.get("vendor_ref") or {}).get("value")
        if vendor not in (after.get("vendors") or {}):
            raise ValueError(
                f"bills/{bill_id}/vendor_ref: unknown vendor {vendor!r}; "
                f"accepted values are {sorted((after.get('vendors') or {}).keys())}.")
    for credit_id, credit in (after.get("vendor_credits") or {}).items():
        total = round(float(credit.get("total_amt") or 0) * 100)
        applied = round(float(credit.get("applied_amount") or 0) * 100)
        balance = round(float(credit.get("balance") or 0) * 100)
        if balance != total - applied:
            raise ValueError(
                f"vendor_credits/{credit_id}/balance: Balance must equal TotalAmt "
                f"({credit.get('total_amt')}) minus applied_amount ({from_cents(applied)}); "
                f"accepted value is {from_cents(total - applied)}.")


# --------------------------------------------------------------------------- environment

class LedgerBooks:
    def __init__(self, config: dict):
        self.config = MainModel(**config)
        if not self.config.bills and not self.config.vendor_credits:
            seeded = _opening()
            self.config = MainModel(**{**seeded.model_dump(), **config})

    # -- internal helpers ---------------------------------------------------

    def _ok(self) -> dict:
        return {"time": stamp(self.config.current_time)}

    def _vendor(self, vendor_id: str) -> Vendor:
        vendor = self.config.vendors.get(vendor_id)
        if vendor is None:
            raise ValueError(
                f"Vendor {vendor_id!r} is unknown. Accepted ids: "
                f"{sorted(self.config.vendors)} (see list_vendors).")
        return vendor

    def _account(self, account_id: str) -> Account:
        account = self.config.accounts.get(account_id)
        if account is None:
            raise ValueError(
                f"Account {account_id!r} is unknown. Accepted ids: "
                f"{sorted(self.config.accounts)} (see list_accounts).")
        return account

    def _bill(self, bill_id: str) -> Bill:
        bill = self.config.bills.get(bill_id)
        if bill is None:
            raise ValueError(
                f"Bill {bill_id!r} is unknown. Find it with query_bills by doc_number and period.")
        return bill

    def _credit(self, credit_id: str) -> VendorCredit:
        credit = self.config.vendor_credits.get(credit_id)
        if credit is None:
            raise ValueError(
                f"Vendor credit {credit_id!r} is unknown. Find it with query_vendor_credits.")
        return credit

    def _payment(self, payment_id: str) -> BillPayment:
        payment = self.config.bill_payments.get(payment_id)
        if payment is None:
            raise ValueError(
                f"Bill payment {payment_id!r} is unknown. Find it with query_bill_payments.")
        return payment

    def _today(self) -> str:
        return local_day(self.config.current_time)

    # -- shared line validation --------------------------------------------

    def _parse_lines(self, raw_lines) -> List[BillLine]:
        if not isinstance(raw_lines, list) or not raw_lines:
            raise ValueError(
                "lines must be a non-empty array of line objects "
                "{account_id, description, amount, qty?, unit_price?}.")
        parsed: List[BillLine] = []
        used: List[str] = []
        for idx, item in enumerate(raw_lines, start=1):
            label = f"lines[{idx - 1}]"
            if not isinstance(item, dict):
                raise ValueError(
                    f"{label} must be an object with account_id, description and amount.")
            account_id = item.get("account_id")
            if not isinstance(account_id, str):
                raise ValueError(
                    f"{label}.account_id must be a string account id from list_accounts.")
            account = self._account(account_id)
            if not account.active:
                raise ValueError(
                    f"{label}.account_id {account_id!r} is inactive; "
                    f"accepted ids are {sorted(k for k, a in self.config.accounts.items() if a.active)}.")
            description = item.get("description", "")
            if not isinstance(description, str):
                raise ValueError(f"{label}.description must be a string.")
            amount = parse_amount(item.get("amount"), f"{label}.amount")
            if to_cents(amount) <= 0:
                raise ValueError(
                    f"{label}.amount must be a positive USD amount; received {amount}.")
            qty_raw = item.get("qty")
            price_raw = item.get("unit_price")
            qty = price = None
            if (qty_raw is None) != (price_raw is None):
                raise ValueError(
                    f"{label}: qty and unit_price must be supplied together for an item line, "
                    f"or both omitted for an account-based line.")
            if qty_raw is not None:
                qty = parse_qty(qty_raw, f"{label}.qty")
                price = parse_amount(price_raw, f"{label}.unit_price")
                if to_cents(price) <= 0:
                    raise ValueError(f"{label}.unit_price must be a positive USD amount.")
                if to_cents(money(qty * price)) != to_cents(amount):
                    raise ValueError(
                        f"{label}.amount {amount} does not equal qty {qty} x unit_price "
                        f"{price} = {money(qty * price)}.")
            line_id = item.get("id")
            if line_id is not None:
                if not isinstance(line_id, str) or not line_id:
                    raise ValueError(f"{label}.id must be a non-empty string when supplied.")
            else:
                line_id = str(idx)
            if line_id in used:
                raise ValueError(f"{label}.id {line_id!r} is used by another line in this request.")
            used.append(line_id)
            ref = Ref(value=account.id, name=account.name)
            if qty is not None:
                item_id = item.get("item_id")
                item_name = item.get("item_name")
                if item_id is not None and not isinstance(item_id, str):
                    raise ValueError(f"{label}.item_id must be a string when supplied.")
                if item_name is not None and not isinstance(item_name, str):
                    raise ValueError(f"{label}.item_name must be a string when supplied.")
                parsed.append(BillLine(
                    id=line_id, line_num=idx, description=description, amount=float(amount),
                    detail_type="ItemBasedExpenseLineDetail", account_ref=ref,
                    item_detail=ItemDetail(
                        item_id=item_id or account.id,
                        item_name=item_name or description or account.name,
                        qty=float(qty), unit_price=float(price)),
                    account_detail=AccountDetail(),
                ))
            else:
                parsed.append(BillLine(
                    id=line_id, line_num=idx, description=description, amount=float(amount),
                    detail_type="AccountBasedExpenseLineDetail", account_ref=ref,
                    account_detail=AccountDetail(),
                ))
        return parsed

    def _check_token(self, record, supplied: str) -> None:
        if not isinstance(supplied, str):
            raise ValueError("sync_token must be the record's current SyncToken string.")
        if supplied != record.sync_token:
            raise ValueError(
                f"Stale Object Error: supplied SyncToken {supplied!r} is not current "
                f"({record.sync_token!r}). Re-read the record and retry.")

    def _next_id(self, collection: Dict[str, object], attr: str) -> str:
        n = getattr(self.config, attr)
        while True:
            candidate = str(n)
            n += 1
            if candidate not in collection:
                setattr(self.config, attr, n)
                return candidate

    def _journal_append(self, entry: JournalEntry) -> None:
        self.config.journal_entries[entry.id] = entry
        self.config.entry_seq = max(self.config.entry_seq, int(entry.id) + 1)

    def _new_entry_id(self) -> str:
        n = self.config.entry_seq
        while str(n) in self.config.journal_entries:
            n += 1
        self.config.entry_seq = n + 1
        return str(n)

    def _entry_doc(self, day: str, suffix: str) -> str:
        base = f"JE-{day.replace('-', '')}-{suffix}"
        doc = base
        n = 2
        taken = {e.doc_number for e in self.config.journal_entries.values()}
        while doc in taken:
            doc = f"{base}-{n}"
            n += 1
        return doc

    # -- serializers --------------------------------------------------------

    def _ref(self, ref: Ref) -> dict:
        return {"value": ref.value, "name": ref.name}

    def _line_view(self, line: BillLine) -> dict:
        out = {
            "Id": line.id, "LineNum": line.line_num, "Description": line.description,
            "Amount": line.amount, "DetailType": line.detail_type,
            "AccountRef": self._ref(line.account_ref),
        }
        if line.detail_type == "ItemBasedExpenseLineDetail" and line.item_detail:
            out["ItemBasedExpenseLineDetail"] = {
                "ItemRef": {"value": line.item_detail.item_id, "name": line.item_detail.item_name},
                "Qty": line.item_detail.qty,
                "UnitPrice": line.item_detail.unit_price,
                "BillableStatus": line.item_detail.billable_status,
                "AccountRef": self._ref(line.account_ref),
            }
        else:
            out["AccountBasedExpenseLineDetail"] = {
                "AccountRef": self._ref(line.account_ref),
                "BillableStatus": (line.account_detail.billable_status
                                   if line.account_detail else "NotBillable"),
            }
        return out

    def _linked(self, items: List[LinkedTxn]) -> List[dict]:
        return [{"TxnId": t.txn_id, "TxnType": t.txn_type, "TxnLineId": t.txn_line_id}
                for t in items]

    def _bill_view(self, bill: Bill, full: bool = True) -> dict:
        out = {
            "Id": bill.id, "SyncToken": bill.sync_token, "DocNumber": bill.doc_number,
            "TxnDate": bill.txn_date, "Period": bill.period, "DueDate": bill.due_date,
            "VendorRef": self._ref(bill.vendor_ref),
            "TotalAmt": bill.total_amt, "Balance": bill.balance, "Status": bill.status,
            "PrivateNote": bill.private_note,
        }
        if full:
            out["APAccountRef"] = self._ref(bill.ap_account_ref)
            out["SalesTermRef"] = self._ref(bill.sales_term_ref)
            out["CurrencyRef"] = self._ref(bill.currency_ref)
            out["ExchangeRate"] = bill.exchange_rate
            out["GlobalTaxCalculation"] = bill.global_tax_calculation
            out["Line"] = [self._line_view(l) for l in bill.line]
            out["LinkedTxn"] = self._linked(bill.linked_txn)
            out["MetaData"] = {"CreateTime": bill.meta_data.create_time,
                               "LastUpdatedTime": bill.meta_data.last_updated_time}
        return out

    def _credit_view(self, credit: VendorCredit, full: bool = True) -> dict:
        out = {
            "Id": credit.id, "SyncToken": credit.sync_token, "DocNumber": credit.doc_number,
            "TxnDate": credit.txn_date, "Period": credit.period,
            "VendorRef": self._ref(credit.vendor_ref),
            "TotalAmt": credit.total_amt, "Balance": credit.balance, "Status": credit.status,
            "JournalReference": credit.journal_reference,
            "LinkedTxn": self._linked(credit.linked_txn),
            "PrivateNote": credit.private_note,
        }
        if full:
            out["APAccountRef"] = self._ref(credit.ap_account_ref)
            out["CurrencyRef"] = self._ref(credit.currency_ref)
            out["Line"] = [self._line_view(l) for l in credit.line]
            out["MetaData"] = {"CreateTime": credit.meta_data.create_time,
                               "LastUpdatedTime": credit.meta_data.last_updated_time}
        return out

    def _payment_view(self, payment: BillPayment, full: bool = True) -> dict:
        out = {
            "Id": payment.id, "SyncToken": payment.sync_token, "DocNumber": payment.doc_number,
            "TxnDate": payment.txn_date, "Period": payment.period,
            "VendorRef": self._ref(payment.vendor_ref),
            "TotalAmt": payment.total_amt, "PayType": payment.pay_type,
            "CurrencyRef": self._ref(payment.currency_ref),
            "ApprovalId": payment.approval_id, "Status": payment.status,
            "Line": [{"Amount": l.amount, "LinkedTxn": self._linked(l.linked_txn)}
                     for l in payment.line],
            "PrivateNote": payment.private_note,
        }
        if full:
            out["APAccountRef"] = self._ref(payment.ap_account_ref)
            if payment.check_payment:
                out["CheckPayment"] = {
                    "BankAccountRef": self._ref(payment.check_payment.bank_account_ref),
                    "PrintStatus": payment.check_payment.print_status,
                }
            if payment.credit_card_payment:
                out["CreditCardPayment"] = {
                    "CCAccountRef": self._ref(payment.credit_card_payment.cc_account_ref)}
            out["MetaData"] = {"CreateTime": payment.meta_data.create_time,
                               "LastUpdatedTime": payment.meta_data.last_updated_time}
        return out

    def _entry_view(self, entry: JournalEntry, full: bool = True) -> dict:
        out = {
            "Id": entry.id, "SyncToken": entry.sync_token, "DocNumber": entry.doc_number,
            "TxnDate": entry.txn_date, "Period": entry.period,
            "Adjustment": entry.adjustment, "SourceType": entry.source_type,
            "Status": entry.status, "PrivateNote": entry.private_note,
        }
        if full:
            out["CurrencyRef"] = self._ref(entry.currency_ref)
            out["ExchangeRate"] = entry.exchange_rate
            out["Line"] = [self._journal_line_view(l) for l in entry.line]
            out["MetaData"] = {"CreateTime": entry.meta_data.create_time,
                               "LastUpdatedTime": entry.meta_data.last_updated_time}
        return out

    def _journal_line_view(self, line: JournalLine) -> dict:
        detail = {
            "PostingType": line.detail.posting_type,
            "AccountRef": self._ref(line.detail.account_ref),
        }
        if line.detail.entity_ref:
            detail["Entity"] = {"Type": line.detail.entity_type or "Vendor",
                                "EntityRef": self._ref(line.detail.entity_ref)}
        return {
            "Id": line.id, "Description": line.description, "Amount": line.amount,
            "DetailType": line.detail_type, "JournalEntryLineDetail": detail,
        }

    def _vendor_view(self, vendor: Vendor) -> dict:
        return {
            "Id": vendor.id, "DisplayName": vendor.display_name,
            "CompanyName": vendor.company_name,
            "TermRef": {"value": vendor.term_ref},
            "CurrencyRef": {"value": vendor.currency_ref, "name": CURRENCY_NAME},
            "Balance": _vendor_open(self.config, vendor.id),
            "Active": vendor.active, "SyncToken": "0",
        }

    def _account_view(self, account: Account) -> dict:
        return {
            "Id": account.id, "Name": account.name,
            "FullyQualifiedName": account.fully_qualified_name,
            "AccountType": account.account_type,
            "AccountSubType": account.account_sub_type,
            "Classification": account.classification,
            "CurrentBalance": _account_balance(self.config, account),
            "Active": account.active,
        }

    def _page(self, rows: List[dict], key: str, start: int, size: int) -> dict:
        window = rows[start - 1:start - 1 + size]
        return {
            "QueryResponse": {
                key: window, "startPosition": start, "maxResults": size,
                "totalCount": len(rows),
            },
            **self._ok(),
        }

    # -- discovery and readback --------------------------------------------

    @tool
    def list_vendors(self, active_only: Optional[bool] = None) -> dict:
        """List the suppliers on file with each vendor's total open AP balance.

        Args:
            active_only: When true, return only vendors whose Active is true; omit to
                return every vendor.

        Returns:
            QueryResponse.Vendor with Id, DisplayName, CompanyName, TermRef,
            CurrencyRef, Balance (total of non-void bill balances) and Active, ordered
            by Id.
        """
        if active_only is not None and not isinstance(active_only, bool):
            return refuse("2020", "Invalid argument", "active_only must be a boolean.", "active_only")
        rows = [self._vendor_view(v) for _, v in sorted(self.config.vendors.items(), key=lambda kv: kv[0])]
        if active_only:
            rows = [r for r in rows if r["Active"]]
        return self._page(rows, "Vendor", 1, 100)

    @tool
    def list_accounts(self, account_type: Optional[Literal["Accounts Payable", "Bank", "Expense", "Cost of Goods Sold"]] = None) -> dict:
        """List the chart of accounts with each account's current ledger balance.

        Args:
            account_type: Optional filter on the closed account-type vocabulary:
                Accounts Payable, Bank, Expense, Cost of Goods Sold.

        Returns:
            QueryResponse.Account with Id, Name, FullyQualifiedName, AccountType,
            AccountSubType, Classification, CurrentBalance and Active, ordered by Id.
        """
        if account_type is not None and account_type not in (
                "Accounts Payable", "Bank", "Expense", "Cost of Goods Sold"):
            return refuse("2020", "Invalid argument",
                          "account_type must be one of Accounts Payable, Bank, Expense, Cost of Goods Sold.",
                          "account_type")
        rows = [self._account_view(a) for _, a in sorted(self.config.accounts.items(), key=lambda kv: kv[0])]
        if account_type is not None:
            rows = [r for r in rows if r["AccountType"] == account_type]
        return self._page(rows, "Account", 1, 100)

    @tool
    def query_bills(self,
                    doc_number: Optional[str] = None,
                    period: Optional[str] = None,
                    vendor_id: Optional[str] = None,
                    status: Optional[Literal["Open", "PartiallyRelieved", "Settled", "Voided"]] = None,
                    start_position: Optional[int] = None,
                    max_results: Optional[int] = None) -> dict:
        """Find posted bills by supplier bill number, period, vendor or status.

        Args:
            doc_number: Exact supplier bill number such as "NW-4471".
            period: Accounting period YYYY-MM, the calendar month of TxnDate.
            vendor_id: Vendor id from list_vendors, e.g. "56".
            status: One of Open, PartiallyRelieved, Settled, Voided.
            start_position: 1-based first result; defaults to 1.
            max_results: Page size, default 100, maximum 1000.

        Returns:
            QueryResponse.Bill with Id, SyncToken, DocNumber, TxnDate, Period, DueDate,
            VendorRef, TotalAmt, Balance and Status, plus startPosition, maxResults and
            totalCount; an unmatched filter returns an empty Bill array.
        """
        if period is not None:
            try:
                parse_period(period, "period")
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "period")
        if status is not None and status not in ("Open", "PartiallyRelieved", "Settled", "Voided"):
            return refuse("2020", "Invalid argument",
                          "status must be one of Open, PartiallyRelieved, Settled, Voided.",
                          "status")
        if start_position is not None and (isinstance(start_position, bool) or not isinstance(start_position, int) or start_position < 1):
            return refuse("2020", "Invalid argument", "start_position must be an integer of at least 1.",
                          "start_position")
        if max_results is not None and (isinstance(max_results, bool) or not isinstance(max_results, int)
                                        or max_results < 1 or max_results > 1000):
            return refuse("2020", "Invalid argument", "max_results must be an integer between 1 and 1000.",
                          "max_results")
        rows = []
        for bill in self.config.bills.values():
            if doc_number is not None and bill.doc_number != doc_number:
                continue
            if period is not None and bill.period != period:
                continue
            if vendor_id is not None and bill.vendor_ref.value != vendor_id:
                continue
            if status is not None and bill.status != status:
                continue
            rows.append(self._bill_view(bill, full=False))
        rows.sort(key=lambda r: (int(r["Id"]) if r["Id"].isdigit() else 0, r["Id"]))
        return self._page(rows, "Bill", start_position or 1, max_results or 100)

    @tool
    def get_bill(self, bill_id: str) -> dict:
        """Read one posted bill in full, including lines, LinkedTxn and open balance.

        Args:
            bill_id: Local bill Id from query_bills or a post/update result, e.g. "145".

        Returns:
            Bill with SyncToken, DocNumber, TxnDate, Period, DueDate, refs, TotalAmt,
            Balance, Status, every Line, LinkedTxn for applied credits and active
            payments, PrivateNote and MetaData; a voided bill reads back Voided at 0.
        """
        if not isinstance(bill_id, str):
            return refuse("2020", "Invalid argument", "bill_id must be a string.", "bill_id")
        try:
            bill = self._bill(bill_id)
        except ValueError as exc:
            return refuse("6100", "Bill not found", str(exc), "bill_id")
        return {"Bill": self._bill_view(bill), **self._ok()}

    # -- bill lifecycle writes ---------------------------------------------

    @tool
    def post_vendor_bill(self,
                         doc_number: str,
                         txn_date: str,
                         vendor_id: str,
                         lines: List[Dict[str, Union[str, float, int, None]]],
                         due_date: Optional[str] = None,
                         ap_account_id: Optional[str] = None,
                         private_note: Optional[str] = None) -> dict:
        """Post a supplier bill once, creating its open balance and expense/A-P lines.

        Args:
            doc_number: The supplier's bill number, e.g. "NW-4471"; the cross-member
                business key.
            txn_date: Bill date YYYY-MM-DD; its calendar month is the accounting period.
                Must not be later than the current date.
            vendor_id: Vendor id from list_vendors, e.g. "56".
            lines: Non-empty array of {account_id, description, amount, qty?, unit_price?};
                amount is the positive line total in USD and must equal qty x unit_price
                when both are given. Order sets LineNum from 1.
            due_date: Due date YYYY-MM-DD; defaults to txn_date plus 30 days (Net 30).
            ap_account_id: AP control account id; defaults to "33".
            private_note: Free text up to 4000 characters.

        Returns:
            Bill with Id, SyncToken "0", Period, DueDate, TotalAmt, Balance equal to
            TotalAmt, Status Open, every Line, PrivateNote and MetaData. A duplicate
            non-void bill number for the vendor and period is refused, naming its Id.
        """
        if not isinstance(doc_number, str) or not doc_number.strip():
            return refuse("2020", "Invalid argument", "doc_number must be a non-empty string.",
                          "DocNumber")
        if not isinstance(vendor_id, str):
            return refuse("2020", "Invalid argument", "vendor_id must be a string.", "VendorRef")
        if private_note is not None and not isinstance(private_note, str):
            return refuse("2020", "Invalid argument", "private_note must be a string.", "PrivateNote")
        if private_note is not None and len(private_note) > 4000:
            return refuse("2020", "Private note too long",
                          f"private_note is {len(private_note)} characters; the maximum is 4000.",
                          "PrivateNote")
        try:
            day = parse_date(txn_date, "txn_date")
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "TxnDate")
        if txn_date > self._today():
            return refuse("2020", "Future bill date",
                          f"txn_date {txn_date} is later than the current date {self._today()}.",
                          "TxnDate")
        try:
            vendor = self._vendor(vendor_id)
            if not vendor.active:
                raise ValueError(
                    f"Vendor {vendor_id!r} is inactive and cannot receive new bills; "
                    f"accepted ids are {sorted(k for k, v in self.config.vendors.items() if v.active)}.")
            ap = self._account(ap_account_id or AP_ID)
            if ap.account_type != "Accounts Payable":
                raise ValueError(
                    f"ap_account_id {ap.id!r} is {ap.account_type!r}; an Accounts Payable account "
                    f"is required, e.g. \"33\".")
            parsed = self._parse_lines(lines)
            if due_date is None:
                due = (day + timedelta(days=30)).isoformat()
            else:
                due = parse_date(due_date, "due_date").isoformat()
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "Line")
        period = txn_date[:7]
        for bill in self.config.bills.values():
            if (bill.status != "Voided" and bill.doc_number == doc_number
                    and bill.vendor_ref.value == vendor_id and bill.period == period):
                return refuse(
                    "6240", "Duplicate bill number",
                    f"A non-void bill {doc_number} already exists for vendor {vendor_id} in period "
                    f"{period} as Id {bill.id}.", "DocNumber")
        total = from_cents(sum(to_cents(Decimal(str(l.amount))) for l in parsed))
        bill_id = self._next_id(self.config.bills, "bill_seq")
        now = stamp(self.config.current_time)
        bill = Bill(
            id=bill_id, sync_token="0", doc_number=doc_number, txn_date=txn_date,
            period=period, due_date=due,
            vendor_ref=Ref(value=vendor.id, name=vendor.display_name),
            ap_account_ref=Ref(value=ap.id, name=ap.name),
            sales_term_ref=Ref(value=vendor.term_ref), currency_ref=USD_REF,
            total_amt=total, balance=total, status="Open", line=parsed,
            private_note=private_note or "",
            meta_data=MetaData(create_time=now, last_updated_time=now),
        )
        candidate = self.config.model_copy(deep=True)
        candidate.bills[bill_id] = bill
        self.config = MainModel(**candidate.model_dump())
        return {"Bill": self._bill_view(self.config.bills[bill_id]), **self._ok()}

    @tool
    def update_vendor_bill(self,
                           bill_id: str,
                           sync_token: str,
                           doc_number: Optional[str] = None,
                           txn_date: Optional[str] = None,
                           due_date: Optional[str] = None,
                           lines: Optional[List[Dict[str, Union[str, float, int, None]]]] = None,
                           private_note: Optional[str] = None) -> dict:
        """Correct a posted bill's number, dates, note or lines, using its current SyncToken.

        Args:
            bill_id: Local bill Id from query_bills or get_bill.
            sync_token: The bill's current SyncToken as last read; a stale value is
                refused with code 5010.
            doc_number: Corrected supplier bill number; the prior value is appended to
                PrivateNote so the divergence stays visible.
            txn_date: Corrected bill date YYYY-MM-DD; changes the accounting period.
            due_date: Corrected due date YYYY-MM-DD; otherwise recomputed from a changed
                txn_date as TxnDate plus 30 days.
            lines: Replacement line array, each {id?, account_id, description, amount,
                qty?, unit_price?}; TotalAmt is recomputed from the line amounts.
            private_note: Replacement free text up to 4000 characters.

        Returns:
            Bill with the incremented SyncToken, new Period and DueDate, recomputed
            TotalAmt and Balance, derived Status and appended correction sentence.
        """
        if not isinstance(bill_id, str):
            return refuse("2020", "Invalid argument", "bill_id must be a string.", "bill_id")
        try:
            bill = self._bill(bill_id)
        except ValueError as exc:
            return refuse("6100", "Bill not found", str(exc), "bill_id")
        if bill.status == "Voided":
            return refuse("6100", "Bill is void",
                          f"Bill {bill_id} ({bill.doc_number}) is voided and cannot be updated; "
                          f"post a new bill instead.", "Id")
        try:
            self._check_token(bill, sync_token)
        except ValueError as exc:
            return refuse("5010", "Stale Object Error", str(exc), "SyncToken")
        if doc_number is not None and (not isinstance(doc_number, str) or not doc_number.strip()):
            return refuse("2020", "Invalid argument", "doc_number must be a non-empty string.",
                          "DocNumber")
        if private_note is not None and not isinstance(private_note, str):
            return refuse("2020", "Invalid argument", "private_note must be a string.", "PrivateNote")
        if private_note is not None and len(private_note) > 4000:
            return refuse("2020", "Private note too long",
                          f"private_note is {len(private_note)} characters; the maximum is 4000.",
                          "PrivateNote")
        new_txn = bill.txn_date
        if txn_date is not None:
            try:
                parse_date(txn_date, "txn_date")
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "TxnDate")
            if txn_date > self._today():
                return refuse("2020", "Future bill date",
                              f"txn_date {txn_date} is later than the current date {self._today()}.",
                              "TxnDate")
            new_txn = txn_date
        new_due = bill.due_date
        if due_date is not None:
            try:
                new_due = parse_date(due_date, "due_date").isoformat()
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "DueDate")
        elif txn_date is not None:
            new_due = (date.fromisoformat(new_txn) + timedelta(days=30)).isoformat()
        new_doc = doc_number if doc_number is not None else bill.doc_number
        new_period = new_txn[:7]
        for other in self.config.bills.values():
            if other.id == bill.id or other.status == "Voided":
                continue
            if (other.doc_number == new_doc and other.vendor_ref.value == bill.vendor_ref.value
                    and other.period == new_period):
                return refuse(
                    "6240", "Duplicate bill number",
                    f"A non-void bill {new_doc} already exists for vendor "
                    f"{bill.vendor_ref.value} in period {new_period} as Id {other.id}.",
                    "DocNumber")
        new_lines = bill.line
        if lines is not None:
            try:
                new_lines = self._parse_lines(lines)
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "Line")
        total_cents = sum(to_cents(Decimal(str(l.amount))) for l in new_lines)
        applied_cents = (to_cents(Decimal(str(bill.applied_credit_amt)))
                         + to_cents(Decimal(str(bill.allocated_payment_amt))))
        if total_cents < applied_cents:
            return refuse(
                "6100", "Total below applied amounts",
                f"New TotalAmt {from_cents(total_cents)} is below the {from_cents(applied_cents)} "
                f"already applied as credits and payments; unapply the credit or void the "
                f"payment first.", "Line")
        candidate = self.config.model_copy(deep=True)
        target = candidate.bills[bill.id]
        note = private_note if private_note is not None else target.private_note
        if doc_number is not None and doc_number != target.doc_number:
            sentence = f"Corrected DocNumber: was {target.doc_number}."
            note = f"{note} {sentence}".strip() if note else sentence
        if txn_date is not None and txn_date != target.txn_date:
            sentence = f"Corrected TxnDate: was {target.txn_date}."
            note = f"{note} {sentence}".strip() if note else sentence
        target.doc_number = new_doc
        target.txn_date = new_txn
        target.period = new_period
        target.due_date = new_due
        target.line = new_lines
        target.total_amt = from_cents(total_cents)
        target.private_note = note
        target.sync_token = str(int(target.sync_token) + 1)
        target.meta_data.last_updated_time = stamp(self.config.current_time)
        _recompute_bill(target)
        self.config = MainModel(**candidate.model_dump())
        return {"Bill": self._bill_view(self.config.bills[bill.id]), **self._ok()}

    @tool
    def void_vendor_bill(self, bill_id: str, sync_token: str) -> dict:
        """Void a misposted bill, keeping the record readable and freeing its bill number.

        Args:
            bill_id: Local bill Id to void.
            sync_token: The bill's current SyncToken; a stale value is refused with 5010.

        Returns:
            Bill with Status Voided, Balance 0, empty LinkedTxn and the incremented
            SyncToken; its journal lines leave the active ledger and the vendor balance
            and A/P control balance drop accordingly.
        """
        if not isinstance(bill_id, str):
            return refuse("2020", "Invalid argument", "bill_id must be a string.", "bill_id")
        try:
            bill = self._bill(bill_id)
        except ValueError as exc:
            return refuse("6100", "Bill not found", str(exc), "bill_id")
        if bill.status == "Voided":
            return refuse("6100", "Bill is void",
                          f"Bill {bill_id} ({bill.doc_number}) is already voided.", "Id")
        try:
            self._check_token(bill, sync_token)
        except ValueError as exc:
            return refuse("5010", "Stale Object Error", str(exc), "SyncToken")
        applied = (to_cents(Decimal(str(bill.applied_credit_amt)))
                   + to_cents(Decimal(str(bill.allocated_payment_amt))))
        if applied > 0:
            return refuse(
                "6100", "Bill has linked applications",
                f"Bill {bill_id} ({bill.doc_number}) carries {from_cents(applied)} in applied "
                f"credits and payments; unapply the credit or void the payment first.", "Id")
        candidate = self.config.model_copy(deep=True)
        target = candidate.bills[bill.id]
        target.status = "Voided"
        target.balance = 0.0
        target.linked_txn = []
        target.sync_token = str(int(target.sync_token) + 1)
        target.meta_data.last_updated_time = stamp(self.config.current_time)
        self.config = MainModel(**candidate.model_dump())
        return {"Bill": self._bill_view(self.config.bills[bill.id]), **self._ok()}

    # -- vendor credits -----------------------------------------------------

    def _split(self, amount_cents: int, weights: List[int]) -> List[int]:
        """Split an integer cent amount across weighted parts, conserving the total."""
        total = sum(weights)
        if total <= 0 or not weights:
            return []
        parts = [(amount_cents * w) // total for w in weights]
        leftover = amount_cents - sum(parts)
        idx = 0
        while leftover > 0 and parts:
            parts[idx % len(parts)] += 1
            leftover -= 1
            idx += 1
        return parts

    @tool
    def record_vendor_credit(self,
                             doc_number: str,
                             txn_date: str,
                             vendor_id: str,
                             lines: List[Dict[str, Union[str, float, int, None]]],
                             ap_account_id: Optional[str] = None,
                             private_note: Optional[str] = None) -> dict:
        """Record a supplier credit note as an unapplied balance ready to apply.

        Args:
            doc_number: Supplier credit number, e.g. "CN-118"; unique per vendor.
            txn_date: Credit date YYYY-MM-DD; not later than the current date and not
                before the vendor's earliest non-void bill date.
            vendor_id: Vendor id from list_vendors, e.g. "56".
            lines: Non-empty array of {account_id, description, amount}; each amount is
                the positive USD expense relieved by the credit.
            ap_account_id: AP control account id; defaults to "33".
            private_note: Free text naming the bill the credit relates to.

        Returns:
            VendorCredit with Id, SyncToken "0", Period, TotalAmt, Balance equal to
            TotalAmt, Status Unapplied, JournalReference null, every Line and MetaData;
            no journal posting occurs until the credit is applied.
        """
        if not isinstance(doc_number, str) or not doc_number.strip():
            return refuse("2020", "Invalid argument", "doc_number must be a non-empty string.",
                          "DocNumber")
        if not isinstance(vendor_id, str):
            return refuse("2020", "Invalid argument", "vendor_id must be a string.", "VendorRef")
        if private_note is not None and not isinstance(private_note, str):
            return refuse("2020", "Invalid argument", "private_note must be a string.", "PrivateNote")
        if private_note is not None and len(private_note) > 4000:
            return refuse("2020", "Private note too long",
                          f"private_note is {len(private_note)} characters; the maximum is 4000.",
                          "PrivateNote")
        try:
            parse_date(txn_date, "txn_date")
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "TxnDate")
        if txn_date > self._today():
            return refuse("2020", "Future credit date",
                          f"txn_date {txn_date} is later than the current date {self._today()}.",
                          "TxnDate")
        try:
            vendor = self._vendor(vendor_id)
            if not vendor.active:
                raise ValueError(
                    f"Vendor {vendor_id!r} is inactive and cannot receive new credits; "
                    f"accepted ids are {sorted(k for k, v in self.config.vendors.items() if v.active)}.")
            ap = self._account(ap_account_id or AP_ID)
            if ap.account_type != "Accounts Payable":
                raise ValueError(
                    f"ap_account_id {ap.id!r} is {ap.account_type!r}; an Accounts Payable account "
                    f"is required, e.g. \"33\".")
            parsed = self._parse_lines(lines)
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "Line")
        vendor_bills = [b for b in self.config.bills.values()
                        if b.vendor_ref.value == vendor_id and b.status != "Voided"]
        if not vendor_bills:
            return refuse("6100", "No bill for vendor",
                          f"Vendor {vendor_id} ({vendor.display_name}) has no non-void bill, so a "
                          f"credit cannot be recorded; post the vendor's bill first.", "VendorRef")
        earliest = min(b.txn_date for b in vendor_bills)
        if txn_date < earliest:
            return refuse("6100", "Credit predates bill",
                          f"txn_date {txn_date} precedes the vendor's earliest bill date {earliest}; "
                          f"accepted dates are {earliest} or later.", "TxnDate")
        for credit in self.config.vendor_credits.values():
            if credit.doc_number == doc_number and credit.vendor_ref.value == vendor_id:
                return refuse("6240", "Duplicate credit number",
                              f"Vendor credit {doc_number} already exists for vendor {vendor_id} "
                              f"as Id {credit.id}.", "DocNumber")
        total = from_cents(sum(to_cents(Decimal(str(l.amount))) for l in parsed))
        credit_id = self._next_id(self.config.vendor_credits, "credit_seq")
        now = stamp(self.config.current_time)
        credit = VendorCredit(
            id=credit_id, sync_token="0", doc_number=doc_number, txn_date=txn_date,
            period=txn_date[:7], vendor_ref=Ref(value=vendor.id, name=vendor.display_name),
            ap_account_ref=Ref(value=ap.id, name=ap.name), currency_ref=USD_REF,
            total_amt=total, balance=total, applied_amount=0.0, status="Unapplied",
            journal_reference=None, line=parsed, private_note=private_note or "",
            meta_data=MetaData(create_time=now, last_updated_time=now),
        )
        candidate = self.config.model_copy(deep=True)
        candidate.vendor_credits[credit_id] = credit
        self.config = MainModel(**candidate.model_dump())
        return {"VendorCredit": self._credit_view(self.config.vendor_credits[credit_id]),
                **self._ok()}

    @tool
    def query_vendor_credits(self,
                             doc_number: Optional[str] = None,
                             vendor_id: Optional[str] = None,
                             period: Optional[str] = None,
                             status: Optional[Literal["Unapplied", "PartiallyApplied", "Applied"]] = None,
                             unapplied_only: Optional[bool] = None) -> dict:
        """Find credit notes with their unapplied Balance and journal reference.

        Args:
            doc_number: Exact supplier credit number such as "CN-118".
            vendor_id: Vendor id from list_vendors.
            period: Accounting period YYYY-MM of the credit date.
            status: One of Unapplied, PartiallyApplied, Applied.
            unapplied_only: When true, return only credits whose Balance is above zero.

        Returns:
            QueryResponse.VendorCredit with Id, SyncToken, DocNumber, TxnDate, Period,
            VendorRef, TotalAmt, Balance, Status, JournalReference and LinkedTxn, ordered
            by Id; an unmatched filter returns an empty array.
        """
        if period is not None:
            try:
                parse_period(period, "period")
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "period")
        if status is not None and status not in ("Unapplied", "PartiallyApplied", "Applied"):
            return refuse("2020", "Invalid argument",
                          "status must be one of Unapplied, PartiallyApplied, Applied.", "status")
        if unapplied_only is not None and not isinstance(unapplied_only, bool):
            return refuse("2020", "Invalid argument", "unapplied_only must be a boolean.",
                          "unapplied_only")
        rows = []
        for credit in self.config.vendor_credits.values():
            if doc_number is not None and credit.doc_number != doc_number:
                continue
            if vendor_id is not None and credit.vendor_ref.value != vendor_id:
                continue
            if period is not None and credit.period != period:
                continue
            if status is not None and credit.status != status:
                continue
            if unapplied_only and to_cents(Decimal(str(credit.balance))) <= 0:
                continue
            rows.append(self._credit_view(credit, full=False))
        rows.sort(key=lambda r: (int(r["Id"]) if r["Id"].isdigit() else 0, r["Id"]))
        return self._page(rows, "VendorCredit", 1, 100)

    @tool
    def apply_vendor_credit(self, bill_id: str, credit_id: str,
                            amount: Optional[float] = None) -> dict:
        """Apply an unapplied credit to its bill, posting the application journal entry.

        Args:
            bill_id: Local bill Id from query_bills, e.g. "145".
            credit_id: Local credit Id from query_vendor_credits, e.g. "212".
            amount: Optional partial application in USD, 2dp; must be positive and no more
                than both the credit Balance and the bill open Balance. Omit to apply as
                much as both allow.

        Returns:
            applied_amount, journal_reference (the application entry's DocNumber), the
            updated Bill with its lower Balance and LinkedTxn, the updated VendorCredit
            with its remaining Balance, and the posted JournalEntry with its debit/credit
            lines.
        """
        if not isinstance(bill_id, str) or not isinstance(credit_id, str):
            return refuse("2020", "Invalid argument", "bill_id and credit_id must be strings.",
                          "Id")
        try:
            bill = self._bill(bill_id)
        except ValueError as exc:
            return refuse("6100", "Bill not found", str(exc), "bill_id")
        try:
            credit = self._credit(credit_id)
        except ValueError as exc:
            return refuse("6100", "Vendor credit not found", str(exc), "credit_id")
        if bill.status == "Voided":
            return refuse("6100", "Bill is void",
                          f"Bill {bill_id} ({bill.doc_number}) is voided; a voided bill cannot "
                          f"take a credit.", "bill_id")
        if credit.vendor_ref.value != bill.vendor_ref.value:
            return refuse("6100", "Vendor mismatch",
                          f"Credit {credit.doc_number} belongs to vendor {credit.vendor_ref.value} "
                          f"but bill {bill.doc_number} belongs to vendor {bill.vendor_ref.value}.",
                          "credit_id")
        if credit.txn_date < bill.txn_date:
            return refuse("6100", "Credit predates bill",
                          f"Credit {credit.doc_number} is dated {credit.txn_date}, before bill "
                          f"{bill.doc_number} dated {bill.txn_date}.", "credit_id")
        credit_cents = to_cents(Decimal(str(credit.balance)))
        bill_cents = to_cents(Decimal(str(bill.balance)))
        if credit_cents <= 0:
            return refuse("6100", "Credit already applied",
                          f"Credit {credit.doc_number} has no unapplied Balance left.", "credit_id")
        if bill_cents <= 0:
            return refuse("6100", "Bill has no open balance",
                          f"Bill {bill.doc_number} has no open Balance to relieve.", "bill_id")
        if amount is None:
            applied = min(credit_cents, bill_cents)
        else:
            if isinstance(amount, bool) or not isinstance(amount, (int, float)):
                return refuse("2020", "Invalid argument", "amount must be a JSON number in USD.",
                              "amount")
            try:
                applied = to_cents(parse_amount(amount, "amount"))
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "amount")
            if applied <= 0:
                return refuse("2020", "Invalid argument",
                              "amount must be greater than zero; omit it to apply as much as "
                              "both balances allow.", "amount")
            if applied > credit_cents:
                return refuse("6100", "Amount exceeds credit balance",
                              f"amount {from_cents(applied)} exceeds the credit's unapplied "
                              f"Balance {from_cents(credit_cents)}.", "amount")
            if applied > bill_cents:
                return refuse("6100", "Amount exceeds bill balance",
                              f"amount {from_cents(applied)} exceeds the bill's open Balance "
                              f"{from_cents(bill_cents)}.", "amount")
        now = stamp(self.config.current_time)
        day = self._today()
        doc = self._entry_doc(day, credit.doc_number.replace(" ", ""))
        candidate = self.config.model_copy(deep=True)
        tbill = candidate.bills[bill.id]
        tcredit = candidate.vendor_credits[credit.id]
        ap_ref = Ref(value=tbill.ap_account_ref.value, name=tbill.ap_account_ref.name)
        vendor_ref = Ref(value=tbill.vendor_ref.value, name=tbill.vendor_ref.name)
        je_lines: List[JournalLine] = []
        weights = [max(1, to_cents(Decimal(str(l.amount)))) for l in tcredit.line] or [1]
        parts = self._split(applied, weights)
        for idx, (line, part) in enumerate(zip(tcredit.line, parts)):
            je_lines.append(JournalLine(
                id=str(idx), description=f"{credit.doc_number} applied to {bill.doc_number}",
                amount=from_cents(part),
                detail=JournalLineDetail(
                    posting_type="Debit", account_ref=ap_ref,
                    entity_type="Vendor", entity_ref=vendor_ref),
            ))
        credit_parts = self._split(applied, weights)
        for idx, (line, part) in enumerate(zip(tcredit.line, credit_parts)):
            je_lines.append(JournalLine(
                id=str(len(parts) + idx),
                description=line.description or f"{credit.doc_number} relief",
                amount=from_cents(part),
                detail=JournalLineDetail(
                    posting_type="Credit", account_ref=line.account_ref),
            ))
        entry_id = self._new_entry_id()
        entry = JournalEntry(
            id=entry_id, sync_token="0", doc_number=doc, txn_date=day, period=day[:7],
            adjustment=False, currency_ref=USD_REF, source_type="VendorCredit",
            credit_id=credit.id, line=je_lines,
            private_note=f"Apply {credit.doc_number} to {bill.doc_number}",
            status="Posted", meta_data=MetaData(create_time=now, last_updated_time=now),
        )
        candidate.journal_entries[entry_id] = entry
        tcredit.applied_amount = from_cents(
            to_cents(Decimal(str(tcredit.applied_amount))) + applied)
        tcredit.journal_reference = doc
        tcredit.application_entry_id = entry_id
        tcredit.linked_txn = [LinkedTxn(txn_id=tbill.id, txn_type="Bill")]
        tcredit.sync_token = str(int(tcredit.sync_token) + 1)
        tcredit.meta_data.last_updated_time = now
        _recompute_credit(tcredit)
        tbill.applied_credit_amt = from_cents(
            to_cents(Decimal(str(tbill.applied_credit_amt))) + applied)
        tbill.linked_txn = [t for t in tbill.linked_txn
                            if not (t.txn_type == "VendorCredit" and t.txn_id == credit.id)]
        tbill.linked_txn.append(LinkedTxn(txn_id=credit.id, txn_type="VendorCredit"))
        tbill.sync_token = str(int(tbill.sync_token) + 1)
        tbill.meta_data.last_updated_time = now
        _recompute_bill(tbill)
        self.config = MainModel(**candidate.model_dump())
        return {
            "applied_amount": from_cents(applied),
            "journal_reference": doc,
            "Bill": self._bill_view(self.config.bills[bill.id], full=False),
            "VendorCredit": self._credit_view(self.config.vendor_credits[credit.id]),
            "JournalEntry": self._entry_view(self.config.journal_entries[entry_id]),
            **self._ok(),
        }

    @tool
    def unapply_vendor_credit(self, credit_id: str) -> dict:
        """Reverse a credit application, restoring both balances and releasing the credit.

        Args:
            credit_id: Local credit Id of the applied credit, from query_vendor_credits.

        Returns:
            restored_amount, journal_reference (the reversal entry's DocNumber), the Bill
            with its restored Balance and without the credit link, and the VendorCredit
            returned to Unapplied or PartiallyApplied with its Balance restored.
        """
        if not isinstance(credit_id, str):
            return refuse("2020", "Invalid argument", "credit_id must be a string.", "credit_id")
        try:
            credit = self._credit(credit_id)
        except ValueError as exc:
            return refuse("6100", "Vendor credit not found", str(exc), "credit_id")
        applied = to_cents(Decimal(str(credit.applied_amount)))
        if applied <= 0:
            return refuse("6100", "Nothing to unapply",
                          f"Credit {credit.doc_number} has no applied amount to reverse.",
                          "credit_id")
        bill = None
        if credit.linked_txn:
            bill = self.config.bills.get(credit.linked_txn[0].txn_id)
        if bill is None:
            return refuse("6100", "Linked bill missing",
                          f"Credit {credit.doc_number} is not linked to a readable bill.",
                          "credit_id")
        if bill.status == "Voided":
            return refuse("6100", "Bill is void",
                          f"Bill {bill.id} ({bill.doc_number}) is voided; its credit cannot be "
                          f"unapplied.", "credit_id")
        original = (self.config.journal_entries.get(credit.application_entry_id)
                    if credit.application_entry_id else None)
        now = stamp(self.config.current_time)
        day = self._today()
        doc = self._entry_doc(day, f"R-{credit.doc_number.replace(' ', '')}")
        candidate = self.config.model_copy(deep=True)
        tbill = candidate.bills[bill.id]
        tcredit = candidate.vendor_credits[credit.id]
        mirror: List[JournalLine] = []
        if original is not None:
            for idx, line in enumerate(original.line):
                mirror.append(JournalLine(
                    id=str(idx), description=f"Reversal of {original.doc_number}",
                    amount=line.amount,
                    detail=JournalLineDetail(
                        posting_type="Credit" if line.detail.posting_type == "Debit" else "Debit",
                        account_ref=line.detail.account_ref,
                        entity_type=line.detail.entity_type,
                        entity_ref=line.detail.entity_ref),
                ))
        else:
            ap_ref = Ref(value=tbill.ap_account_ref.value, name=tbill.ap_account_ref.name)
            mirror = [
                JournalLine(id="0", description=f"Reversal of {credit.doc_number}",
                            amount=from_cents(applied),
                            detail=JournalLineDetail(posting_type="Credit", account_ref=ap_ref)),
                JournalLine(id="1", description=f"Reversal of {credit.doc_number}",
                            amount=from_cents(applied),
                            detail=JournalLineDetail(
                                posting_type="Debit", account_ref=tcredit.line[0].account_ref)),
            ]
        entry_id = self._new_entry_id()
        entry = JournalEntry(
            id=entry_id, sync_token="0", doc_number=doc, txn_date=day, period=day[:7],
            adjustment=True, currency_ref=USD_REF, source_type="VendorCredit",
            credit_id=credit.id,
            reversed_entry_id=credit.application_entry_id, line=mirror,
            private_note=f"Reversal of {original.doc_number if original else credit.journal_reference}",
            status="Posted", meta_data=MetaData(create_time=now, last_updated_time=now),
        )
        candidate.journal_entries[entry_id] = entry
        if original is not None:
            tcredit_orig = candidate.journal_entries.get(original.id)
            if tcredit_orig is not None:
                tcredit_orig.status = "Reversed"
        tcredit.applied_amount = 0.0
        tcredit.journal_reference = doc
        tcredit.application_entry_id = entry_id
        tcredit.linked_txn = []
        tcredit.sync_token = str(int(tcredit.sync_token) + 1)
        tcredit.meta_data.last_updated_time = now
        _recompute_credit(tcredit)
        tbill.applied_credit_amt = from_cents(
            max(0, to_cents(Decimal(str(tbill.applied_credit_amt))) - applied))
        tbill.linked_txn = [t for t in tbill.linked_txn
                            if not (t.txn_type == "VendorCredit" and t.txn_id == credit.id)]
        tbill.sync_token = str(int(tbill.sync_token) + 1)
        tbill.meta_data.last_updated_time = now
        _recompute_bill(tbill)
        self.config = MainModel(**candidate.model_dump())
        return {
            "restored_amount": from_cents(applied),
            "journal_reference": doc,
            "Bill": self._bill_view(self.config.bills[bill.id], full=False),
            "VendorCredit": self._credit_view(self.config.vendor_credits[credit.id]),
            **self._ok(),
        }

    # -- payments -----------------------------------------------------------

    def _payment_duplicate(self, doc_number: str):
        for payment in self.config.bill_payments.values():
            if payment.doc_number == doc_number and payment.status == "Active":
                return payment
        return None

    def _bank_account(self, account_id: str, label: str) -> Account:
        account = self._account(account_id)
        if account.account_type != "Bank":
            raise ValueError(
                f"{label} {account.id!r} is {account.account_type!r}; a Bank account is required, "
                f"e.g. \"35\".")
        if not account.active:
            raise ValueError(f"{label} {account.id!r} is inactive and cannot be used to pay.")
        return account

    def _create_payment(self, bill: Bill, doc_number: str, cents: int, txn_date: str,
                        pay_type: str, bank_account_id: Optional[str],
                        cc_account_id: Optional[str], private_note: str,
                        approval_id: Optional[str]) -> BillPayment:
        bank_ref = None
        card_ref = None
        if pay_type == "Check":
            if bank_account_id is None:
                raise ValueError("bank_account_id is required when pay_type is Check, e.g. \"35\".")
            bank_ref = Ref(value=self._bank_account(bank_account_id, "bank_account_id").id,
                           name=self._account(bank_account_id).name)
        else:
            if cc_account_id is None:
                raise ValueError(
                    "cc_account_id is required when pay_type is CreditCard; use an active "
                    "account id from list_accounts.")
            card = self._account(cc_account_id)
            if not card.active:
                raise ValueError(f"cc_account_id {card.id!r} is inactive.")
            card_ref = Ref(value=card.id, name=card.name)
        payment_id = self._next_id(self.config.bill_payments, "payment_seq")
        now = stamp(self.config.current_time)
        return BillPayment(
            id=payment_id, sync_token="0", doc_number=doc_number, txn_date=txn_date,
            period=txn_date[:7], bill_id=bill.id,
            vendor_ref=Ref(value=bill.vendor_ref.value, name=bill.vendor_ref.name),
            ap_account_ref=Ref(value=bill.ap_account_ref.value, name=bill.ap_account_ref.name),
            total_amt=from_cents(cents), pay_type=pay_type,
            check_payment=CheckPayment(bank_account_ref=bank_ref) if bank_ref else None,
            credit_card_payment=CreditCardPayment(cc_account_ref=card_ref) if card_ref else None,
            currency_ref=USD_REF,
            line=[PaymentLine(amount=from_cents(cents),
                              linked_txn=[LinkedTxn(txn_id=bill.id, txn_type="Bill")])],
            approval_id=approval_id, private_note=private_note, status="Active",
            meta_data=MetaData(create_time=now, last_updated_time=now),
        )

    def _payment_checks(self, bill: Bill, doc_number: str, cents: int,
                        txn_date: str) -> Optional[dict]:
        if not isinstance(doc_number, str) or not doc_number.strip():
            return refuse("2020", "Invalid argument", "doc_number must be a non-empty string.",
                          "DocNumber")
        # A retried reference is reported as a duplicate before any balance test, so a
        # resubmission on an already-settled bill names the existing payment.
        existing = self._payment_duplicate(doc_number)
        if existing is not None:
            return refuse("6240", "Duplicate payment reference",
                          f"Payment reference {doc_number} is already used by Active bill payment "
                          f"Id {existing.id}; void it first or use a new reference.", "DocNumber")
        if bill.status == "Voided":
            return refuse("6100", "Bill is void",
                          f"Bill {bill.id} ({bill.doc_number}) is voided and cannot be paid.",
                          "bill_id")
        if cents <= 0:
            return refuse("2020", "Invalid argument",
                          "The payment amount must be greater than zero.", "amount")
        bill_cents = to_cents(Decimal(str(bill.balance)))
        if cents > bill_cents:
            return refuse("6100", "Amount exceeds open balance",
                          f"The payment {from_cents(cents)} exceeds the bill's open Balance "
                          f"{from_cents(bill_cents)}; the bill must be re-read with get_bill.",
                          "amount")
        if txn_date < bill.txn_date:
            return refuse("6100", "Payment predates bill",
                          f"txn_date {txn_date} is before the bill date {bill.txn_date}; accepted "
                          f"dates are {bill.txn_date} or later.", "TxnDate")
        if txn_date > self._today():
            return refuse("6100", "Future payment date",
                          f"txn_date {txn_date} is later than the current date {self._today()}.",
                          "TxnDate")
        return None

    def _apply_payment(self, candidate: MainModel, bill_id: str, payment: BillPayment) -> None:
        candidate.bill_payments[payment.id] = payment
        tbill = candidate.bills[bill_id]
        cents = to_cents(Decimal(str(payment.total_amt)))
        tbill.allocated_payment_amt = from_cents(
            to_cents(Decimal(str(tbill.allocated_payment_amt))) + cents)
        tbill.linked_txn.append(LinkedTxn(txn_id=payment.id, txn_type="BillPayment"))
        tbill.sync_token = str(int(tbill.sync_token) + 1)
        tbill.meta_data.last_updated_time = payment.meta_data.create_time
        _recompute_bill(tbill)

    @tool
    def record_bill_payment(self,
                            bill_id: str,
                            doc_number: str,
                            amount: float,
                            txn_date: str,
                            pay_type: Literal["Check", "CreditCard"],
                            bank_account_id: Optional[str] = None,
                            cc_account_id: Optional[str] = None,
                            private_note: Optional[str] = None) -> dict:
        """Record a partial or full payment of a bill, leaving any remainder open.

        Args:
            bill_id: Local bill Id from query_bills, e.g. "145".
            doc_number: Payment reference, e.g. "CHK-1042"; unique among Active payments.
            amount: Amount paid in USD, 2dp; positive and no more than the bill's open
                Balance.
            txn_date: Payment date YYYY-MM-DD; not before the bill date and not later than
                the current date.
            pay_type: One of Check, CreditCard.
            bank_account_id: Paying Bank account id, required when pay_type is Check,
                e.g. "35".
            cc_account_id: Card account id from list_accounts, required when pay_type is
                CreditCard.
            private_note: Free text up to 4000 characters describing the payment.

        Returns:
            BillPayment with Id, SyncToken "0", Period, VendorRef, TotalAmt, PayType, the
            payment detail, Line linked to the bill and Status Active, plus the Bill with
            its reduced Balance and derived Status.
        """
        if not isinstance(bill_id, str):
            return refuse("2020", "Invalid argument", "bill_id must be a string.", "bill_id")
        if pay_type not in ("Check", "CreditCard"):
            return refuse("2020", "Invalid argument", "pay_type must be Check or CreditCard.",
                          "PayType")
        if private_note is not None and not isinstance(private_note, str):
            return refuse("2020", "Invalid argument", "private_note must be a string.", "PrivateNote")
        if private_note is not None and len(private_note) > 4000:
            return refuse("2020", "Private note too long",
                          f"private_note is {len(private_note)} characters; the maximum is 4000.",
                          "PrivateNote")
        try:
            bill = self._bill(bill_id)
        except ValueError as exc:
            return refuse("6100", "Bill not found", str(exc), "bill_id")
        try:
            parse_date(txn_date, "txn_date")
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "TxnDate")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)):
            return refuse("2020", "Invalid argument", "amount must be a JSON number in USD.",
                          "amount")
        try:
            cents = to_cents(parse_amount(amount, "amount"))
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "amount")
        blocked = self._payment_checks(bill, doc_number, cents, txn_date)
        if blocked is not None:
            return blocked
        candidate = self.config.model_copy(deep=True)
        try:
            payment = self._create_payment(candidate.bills[bill.id], doc_number, cents, txn_date,
                                           pay_type, bank_account_id, cc_account_id,
                                           private_note or "", None)
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "PayType")
        self._apply_payment(candidate, bill.id, payment)
        self.config = MainModel(**candidate.model_dump())
        return {
            "BillPayment": self._payment_view(self.config.bill_payments[payment.id]),
            "Bill": self._bill_view(self.config.bills[bill.id], full=False),
            **self._ok(),
        }

    @tool
    def allocate_settled_payment(self,
                                 bill_id: str,
                                 payment_reference: str,
                                 settled_amount: float,
                                 settlement_date: str,
                                 approval_id: str,
                                 remittance_note: Optional[str] = None,
                                 currency: Optional[str] = None,
                                 bank_account_id: Optional[str] = None) -> dict:
        """Allocate the payment run's settled amount against a bill, recording its approval.

        Args:
            bill_id: Local bill Id from query_bills, e.g. "145".
            payment_reference: The payment run's reference, e.g. "PR-2026-0723-NW4471";
                unique among Active bill payments.
            settled_amount: Settled amount in USD, 2dp; positive and no more than the bill's
                open Balance.
            settlement_date: Settlement date YYYY-MM-DD; not before the bill date and not
                later than the current date.
            approval_id: ApprovalDesk approval id, stored as a text reference only; this
                member never verifies whether the approval still stands.
            remittance_note: Remittance text naming the settled bill, stored in PrivateNote.
            currency: Settlement currency; only "USD" is accepted, the default.
            bank_account_id: Paying Bank account id; defaults to "35".

        Returns:
            BillPayment with Id, SyncToken "0", DocNumber, Period, TotalAmt, ApprovalId,
            CheckPayment, Line and Status Active, plus the Bill with its reduced Balance and
            derived Status (Settled when fully relieved).
        """
        if not isinstance(bill_id, str):
            return refuse("2020", "Invalid argument", "bill_id must be a string.", "bill_id")
        if not isinstance(approval_id, str) or not approval_id.strip():
            return refuse("2020", "Invalid argument",
                          "approval_id must be the ApprovalDesk approval id as a non-empty string.",
                          "approval_id")
        if currency is not None and currency != "USD":
            return refuse("6100", "Unsupported currency",
                          f"currency {currency!r} is not accepted; this book of record settles in "
                          f"\"USD\" only.", "currency")
        if remittance_note is not None and not isinstance(remittance_note, str):
            return refuse("2020", "Invalid argument", "remittance_note must be a string.",
                          "remittance_note")
        if remittance_note is not None and len(remittance_note) > 3900:
            return refuse("2020", "Remittance note too long",
                          f"remittance_note is {len(remittance_note)} characters; the maximum is "
                          f"3900 so the approval reference still fits.", "remittance_note")
        try:
            bill = self._bill(bill_id)
        except ValueError as exc:
            return refuse("6100", "Bill not found", str(exc), "bill_id")
        try:
            parse_date(settlement_date, "settlement_date")
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "settlement_date")
        if isinstance(settled_amount, bool) or not isinstance(settled_amount, (int, float)):
            return refuse("2020", "Invalid argument",
                          "settled_amount must be a JSON number in USD.", "settled_amount")
        try:
            cents = to_cents(parse_amount(settled_amount, "settled_amount"))
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "settled_amount")
        blocked = self._payment_checks(bill, payment_reference, cents, settlement_date)
        if blocked is not None:
            return blocked
        note = (f"{remittance_note}; approval {approval_id} recorded in ApprovalDesk"
                if remittance_note else
                f"Settlement of {bill.doc_number}; approval {approval_id} recorded in ApprovalDesk")
        candidate = self.config.model_copy(deep=True)
        try:
            payment = self._create_payment(candidate.bills[bill.id], payment_reference, cents,
                                           settlement_date, "Check",
                                           bank_account_id or BANK_ID, None, note, approval_id)
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "bank_account_id")
        self._apply_payment(candidate, bill.id, payment)
        self.config = MainModel(**candidate.model_dump())
        return {
            "BillPayment": self._payment_view(self.config.bill_payments[payment.id]),
            "Bill": self._bill_view(self.config.bills[bill.id], full=False),
            **self._ok(),
        }

    @tool
    def void_bill_payment(self, payment_id: str, sync_token: str) -> dict:
        """Void a misallocated payment, restoring the bill's balance and freeing the reference.

        Args:
            payment_id: Local bill payment Id from query_bill_payments or an allocation
                result.
            sync_token: The payment's current SyncToken; a stale value is refused with 5010.

        Returns:
            BillPayment marked Voided with the incremented SyncToken and its reference still
            readable, plus the Bill with its restored Balance and derived Status.
        """
        if not isinstance(payment_id, str):
            return refuse("2020", "Invalid argument", "payment_id must be a string.", "payment_id")
        try:
            payment = self._payment(payment_id)
        except ValueError as exc:
            return refuse("6100", "Bill payment not found", str(exc), "payment_id")
        if payment.status == "Voided":
            return refuse("6100", "Payment already void",
                          f"Bill payment {payment_id} ({payment.doc_number}) is already voided.",
                          "Id")
        try:
            self._check_token(payment, sync_token)
        except ValueError as exc:
            return refuse("5010", "Stale Object Error", str(exc), "SyncToken")
        bill = self.config.bills.get(payment.bill_id)
        if bill is None:
            return refuse("6100", "Linked bill missing",
                          f"Payment {payment.doc_number} names bill {payment.bill_id}, which is not "
                          f"readable.", "payment_id")
        if bill.status == "Voided":
            return refuse("6100", "Bill is void",
                          f"Bill {bill.id} ({bill.doc_number}) is voided; its payment cannot be "
                          f"voided.", "payment_id")
        now = stamp(self.config.current_time)
        candidate = self.config.model_copy(deep=True)
        tpayment = candidate.bill_payments[payment.id]
        tbill = candidate.bills[bill.id]
        cents = to_cents(Decimal(str(tpayment.total_amt)))
        tpayment.status = "Voided"
        tpayment.sync_token = str(int(tpayment.sync_token) + 1)
        tpayment.meta_data.last_updated_time = now
        tbill.allocated_payment_amt = from_cents(
            max(0, to_cents(Decimal(str(tbill.allocated_payment_amt))) - cents))
        tbill.linked_txn = [t for t in tbill.linked_txn
                            if not (t.txn_type == "BillPayment" and t.txn_id == tpayment.id)]
        tbill.sync_token = str(int(tbill.sync_token) + 1)
        tbill.meta_data.last_updated_time = now
        _recompute_bill(tbill)
        self.config = MainModel(**candidate.model_dump())
        return {
            "BillPayment": self._payment_view(self.config.bill_payments[payment.id]),
            "Bill": self._bill_view(self.config.bills[bill.id], full=False),
            **self._ok(),
        }

    @tool
    def query_bill_payments(self,
                            bill_id: Optional[str] = None,
                            doc_number: Optional[str] = None,
                            vendor_id: Optional[str] = None,
                            status: Optional[Literal["Active", "Voided"]] = None,
                            period: Optional[str] = None) -> dict:
        """List the payments allocated to a bill, including voided ones.

        Args:
            bill_id: Local bill Id; returns the payments allocated to that bill.
            doc_number: Exact payment reference such as "PR-2026-0723-NW4471".
            vendor_id: Vendor id from list_vendors.
            status: One of Active, Voided.
            period: Accounting period YYYY-MM of the payment date.

        Returns:
            QueryResponse.BillPayment with Id, SyncToken, DocNumber, TxnDate, Period,
            VendorRef, TotalAmt, PayType, CurrencyRef, ApprovalId, Status and Line, ordered
            by Id; an unmatched filter returns an empty array.
        """
        if period is not None:
            try:
                parse_period(period, "period")
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "period")
        if status is not None and status not in ("Active", "Voided"):
            return refuse("2020", "Invalid argument", "status must be Active or Voided.", "status")
        rows = []
        for payment in self.config.bill_payments.values():
            if bill_id is not None and payment.bill_id != bill_id:
                continue
            if doc_number is not None and payment.doc_number != doc_number:
                continue
            if vendor_id is not None and payment.vendor_ref.value != vendor_id:
                continue
            if status is not None and payment.status != status:
                continue
            if period is not None and payment.period != period:
                continue
            rows.append(self._payment_view(payment, full=False))
        rows.sort(key=lambda r: (int(r["Id"]) if r["Id"].isdigit() else 0, r["Id"]))
        return self._page(rows, "BillPayment", 1, 100)

    # -- journal entries ----------------------------------------------------

    @tool
    def post_journal_entry(self,
                           txn_date: str,
                           lines: List[Dict[str, Union[str, float, int, None]]],
                           private_note: Optional[str] = None,
                           adjustment: Optional[bool] = None) -> dict:
        """Post a balanced manual adjustment with debit and credit lines.

        Args:
            txn_date: Posting date YYYY-MM-DD; its calendar month is the period. Between
                2026-06-01 and the current date.
            lines: Two or more entries, each {account_id, posting_type ("Debit" or
                "Credit"), amount (positive USD, 2dp), description, vendor_id?}; total
                debits must equal total credits to the cent.
            private_note: Free text up to 4000 characters explaining the adjustment.
            adjustment: Marks the entry as an operator adjustment; defaults to true.

        Returns:
            JournalEntry with Id, SyncToken "0", DocNumber JE-<date>-<sequence>, Period,
            Adjustment, Status Posted and every Line with PostingType, AccountRef and
            Entity; an unbalanced or out-of-period request is refused.
        """
        if private_note is not None and not isinstance(private_note, str):
            return refuse("2020", "Invalid argument", "private_note must be a string.", "PrivateNote")
        if private_note is not None and len(private_note) > 4000:
            return refuse("2020", "Private note too long",
                          f"private_note is {len(private_note)} characters; the maximum is 4000.",
                          "PrivateNote")
        if adjustment is not None and not isinstance(adjustment, bool):
            return refuse("2020", "Invalid argument", "adjustment must be a boolean.", "Adjustment")
        try:
            parse_date(txn_date, "txn_date")
        except ValueError as exc:
            return refuse("2020", "Invalid argument", str(exc), "TxnDate")
        if txn_date > self._today():
            return refuse("2020", "Future posting date",
                          f"txn_date {txn_date} is later than the current date {self._today()}.",
                          "TxnDate")
        if txn_date < "2026-06-01":
            return refuse("2020", "Posting period not held",
                          f"txn_date {txn_date} is earlier than 2026-06-01, the earliest period "
                          f"this book of record holds.", "TxnDate")
        if not isinstance(lines, list) or len(lines) < 2:
            return refuse("6010", "Journal entry is not balanced",
                          "lines must contain at least two entries, each with account_id, "
                          "posting_type, amount and description.", "Line")
        parsed: List[JournalLine] = []
        debit_cents = 0
        credit_cents = 0
        for idx, item in enumerate(lines):
            label = f"lines[{idx}]"
            if not isinstance(item, dict):
                return refuse("2020", "Invalid argument",
                              f"{label} must be an object with account_id, posting_type, amount "
                              f"and description.", "Line")
            posting_type = item.get("posting_type")
            if posting_type not in ("Debit", "Credit"):
                return refuse("2020", "Invalid argument",
                              f"{label}.posting_type must be Debit or Credit.", "Line")
            account_id = item.get("account_id")
            if not isinstance(account_id, str):
                return refuse("2020", "Invalid argument",
                              f"{label}.account_id must be a string account id from "
                              f"list_accounts.", "Line")
            try:
                account = self._account(account_id)
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "Line")
            if not account.active:
                return refuse("2020", "Invalid argument",
                              f"{label}.account_id {account_id!r} is inactive; accepted ids are "
                              f"{sorted(k for k, a in self.config.accounts.items() if a.active)}.",
                              "Line")
            if account.account_type == "Bank":
                return refuse("6100", "Account not allowed on a journal line",
                              f"{label}.account_id {account_id!r} is a Bank account; bank activity "
                              f"is recorded through bill payments, not manual journal lines.",
                              "Line")
            description = item.get("description", "")
            if not isinstance(description, str):
                return refuse("2020", "Invalid argument",
                              f"{label}.description must be a string.", "Line")
            try:
                amount = parse_amount(item.get("amount"), f"{label}.amount")
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "Line")
            cents = to_cents(amount)
            if cents <= 0:
                return refuse("2020", "Invalid argument",
                              f"{label}.amount must be a positive USD amount.", "Line")
            vendor_ref = None
            vendor_id = item.get("vendor_id")
            if vendor_id is not None:
                if not isinstance(vendor_id, str):
                    return refuse("2020", "Invalid argument",
                                  f"{label}.vendor_id must be a string.", "Line")
                try:
                    vendor = self._vendor(vendor_id)
                except ValueError as exc:
                    return refuse("2020", "Invalid argument", str(exc), "Line")
                vendor_ref = Ref(value=vendor.id, name=vendor.display_name)
            if posting_type == "Debit":
                debit_cents += cents
            else:
                credit_cents += cents
            parsed.append(JournalLine(
                id=str(idx), description=description, amount=from_cents(cents),
                detail=JournalLineDetail(
                    posting_type=posting_type,
                    account_ref=Ref(value=account.id, name=account.name),
                    entity_type="Vendor" if vendor_ref else None, entity_ref=vendor_ref),
            ))
        if debit_cents != credit_cents:
            return refuse("6010", "Journal entry is not balanced",
                          f"Total debits {from_cents(debit_cents)} do not equal total credits "
                          f"{from_cents(credit_cents)}.", "Line")
        doc = self._entry_doc(txn_date, f"{self.config.entry_seq:03d}")
        entry_id = self._new_entry_id()
        now = stamp(self.config.current_time)
        entry = JournalEntry(
            id=entry_id, sync_token="0", doc_number=doc, txn_date=txn_date,
            period=txn_date[:7], adjustment=True if adjustment is None else adjustment,
            currency_ref=USD_REF, source_type="JournalEntry", line=parsed,
            private_note=private_note or "", status="Posted",
            meta_data=MetaData(create_time=now, last_updated_time=now),
        )
        candidate = self.config.model_copy(deep=True)
        candidate.journal_entries[entry_id] = entry
        self.config = MainModel(**candidate.model_dump())
        return {"JournalEntry": self._entry_view(self.config.journal_entries[entry_id]),
                **self._ok()}

    @tool
    def reverse_journal_entry(self, entry_id: str, sync_token: str) -> dict:
        """Reverse a posted journal entry by posting its mirror, keeping the original readable.

        Args:
            entry_id: Local journal entry Id from query_journal_entries or a post result.
            sync_token: The entry's current SyncToken; a stale value is refused with 5010.

        Returns:
            reversed_entry_id, the original entry now Status Reversed, and the new mirror
            JournalEntry with PostingType swapped, a new DocNumber and its own lines.
        """
        if not isinstance(entry_id, str):
            return refuse("2020", "Invalid argument", "entry_id must be a string.", "entry_id")
        entry = self.config.journal_entries.get(entry_id)
        if entry is None:
            return refuse("6100", "Journal entry not found",
                          f"Journal entry {entry_id!r} is unknown; find it with "
                          f"query_journal_entries.", "entry_id")
        if entry.status == "Reversed":
            return refuse("6100", "Entry already reversed",
                          f"Journal entry {entry_id} ({entry.doc_number}) is already reversed.",
                          "Id")
        try:
            self._check_token(entry, sync_token)
        except ValueError as exc:
            return refuse("5010", "Stale Object Error", str(exc), "SyncToken")
        if entry.source_type == "VendorCredit" and entry.credit_id:
            credit = self.config.vendor_credits.get(entry.credit_id)
            if (credit is not None and to_cents(Decimal(str(credit.applied_amount))) > 0
                    and credit.application_entry_id == entry.id):
                return refuse("6100", "Entry underpins a credit application",
                              f"Journal entry {entry.doc_number} is the active application of "
                              f"credit {credit.doc_number}; unapply the credit first.", "Id")
        now = stamp(self.config.current_time)
        day = self._today()
        doc = self._entry_doc(day, f"R-{self.config.entry_seq:03d}")
        mirror = [JournalLine(
            id=line.id, description=f"Reversal of {entry.doc_number}", amount=line.amount,
            detail=JournalLineDetail(
                posting_type="Credit" if line.detail.posting_type == "Debit" else "Debit",
                account_ref=line.detail.account_ref,
                entity_type=line.detail.entity_type, entity_ref=line.detail.entity_ref),
        ) for line in entry.line]
        new_id = self._new_entry_id()
        reversal = JournalEntry(
            id=new_id, sync_token="0", doc_number=doc, txn_date=day, period=day[:7],
            adjustment=True, currency_ref=USD_REF, source_type="JournalEntry",
            reversed_entry_id=entry.id, line=mirror,
            private_note=f"Reversal of {entry.doc_number}", status="Posted",
            meta_data=MetaData(create_time=now, last_updated_time=now),
        )
        candidate = self.config.model_copy(deep=True)
        candidate.journal_entries[new_id] = reversal
        target = candidate.journal_entries[entry.id]
        target.status = "Reversed"
        target.sync_token = str(int(target.sync_token) + 1)
        target.meta_data.last_updated_time = now
        self.config = MainModel(**candidate.model_dump())
        return {
            "reversed_entry_id": entry.id,
            "JournalEntry": self._entry_view(self.config.journal_entries[new_id]),
            "ReversedEntry": self._entry_view(self.config.journal_entries[entry.id], full=False),
            **self._ok(),
        }

    @tool
    def query_journal_entries(self,
                              doc_number: Optional[str] = None,
                              period: Optional[str] = None,
                              source_type: Optional[Literal["VendorCredit", "JournalEntry"]] = None,
                              status: Optional[Literal["Posted", "Reversed"]] = None) -> dict:
        """Read journal entries and their lines, including credit-application entries.

        Args:
            doc_number: Exact journal reference such as "JE-20260720-CN118".
            period: Accounting period YYYY-MM, e.g. "2026-06" or "2026-07".
            source_type: One of VendorCredit, JournalEntry.
            status: One of Posted, Reversed.

        Returns:
            QueryResponse.JournalEntry with Id, SyncToken, DocNumber, TxnDate, Period,
            Adjustment, SourceType, Status, PrivateNote and full Line array, ordered by Id;
            an unmatched filter returns an empty array.
        """
        if period is not None:
            try:
                parse_period(period, "period")
            except ValueError as exc:
                return refuse("2020", "Invalid argument", str(exc), "period")
        if source_type is not None and source_type not in ("VendorCredit", "JournalEntry"):
            return refuse("2020", "Invalid argument",
                          "source_type must be VendorCredit or JournalEntry.", "source_type")
        if status is not None and status not in ("Posted", "Reversed"):
            return refuse("2020", "Invalid argument", "status must be Posted or Reversed.", "status")
        rows = []
        for entry in self.config.journal_entries.values():
            if doc_number is not None and entry.doc_number != doc_number:
                continue
            if period is not None and entry.period != period:
                continue
            if source_type is not None and entry.source_type != source_type:
                continue
            if status is not None and entry.status != status:
                continue
            rows.append(self._entry_view(entry))
        rows.sort(key=lambda r: (int(r["Id"]) if r["Id"].isdigit() else 0, r["Id"]))
        return self._page(rows, "JournalEntry", 1, 100)

    @tool
    def list_journal_lines(self,
                           period_from: Optional[str] = None,
                           period_to: Optional[str] = None,
                           account_id: Optional[str] = None,
                           vendor_id: Optional[str] = None,
                           source_reference: Optional[str] = None,
                           source_type: Optional[Literal["Bill", "VendorCredit", "BillPayment", "JournalEntry"]] = None) -> dict:
        """Read the general ledger across periods, one row per debit or credit posting.

        Args:
            period_from: Inclusive lower period bound as YYYY-MM, e.g. "2026-06".
            period_to: Inclusive upper period bound as YYYY-MM, e.g. "2026-07".
            account_id: Account id from list_accounts, e.g. "33".
            vendor_id: Vendor id from list_vendors.
            source_reference: Source DocNumber such as "NW-4471", "CN-118" or a payment
                reference.
            source_type: One of Bill, VendorCredit, BillPayment, JournalEntry.

        Returns:
            JournalLine rows (journal_reference, source_type, source_reference, period,
            txn_date, account, debit, credit, vendor_ref, description), totals {debit,
            credit} for the filtered set, and totalCount; voided bills and voided payments
            are excluded, while a reversed posting and its mirror both appear as their own
            rows so the pair nets to zero.
        """
        for value, label in ((period_from, "period_from"), (period_to, "period_to")):
            if value is not None:
                try:
                    parse_period(value, label)
                except ValueError as exc:
                    return refuse("2020", "Invalid argument", str(exc), label)
        if source_type is not None and source_type not in (
                "Bill", "VendorCredit", "BillPayment", "JournalEntry"):
            return refuse("2020", "Invalid argument",
                          "source_type must be one of Bill, VendorCredit, BillPayment, "
                          "JournalEntry.", "source_type")
        rows = []
        for row in _journal_lines(self.config):
            if period_from is not None and row["period"] < period_from:
                continue
            if period_to is not None and row["period"] > period_to:
                continue
            if account_id is not None and row["account"]["value"] != account_id:
                continue
            if vendor_id is not None and (row["vendor_ref"] or {}).get("value") != vendor_id:
                continue
            if source_reference is not None and row["source_reference"] != source_reference:
                continue
            if source_type is not None and row["source_type"] != source_type:
                continue
            rows.append({k: v for k, v in row.items() if k != "_order"})
        debit_cents = sum(to_cents(Decimal(str(r["debit"]))) for r in rows)
        credit_cents = sum(to_cents(Decimal(str(r["credit"]))) for r in rows)
        return {
            "JournalLine": rows,
            "totals": {"debit": from_cents(debit_cents), "credit": from_cents(credit_cents)},
            "totalCount": len(rows),
            **self._ok(),
        }


def advance(state: dict, new_time: str) -> dict:
    """Advance the member clock. Ledger postings themselves are event-driven, not clock-driven."""
    state = dict(state)
    state["current_time"] = new_time
    return state


DATABASE_SCHEMA = [
    Ref, Vendor, Account, ItemDetail, AccountDetail, BillLine, LinkedTxn, MetaData,
    Bill, VendorCredit, CheckPayment, CreditCardPayment, PaymentLine, BillPayment,
    JournalLineDetail, JournalLine, JournalEntry, MainModel,
]

TOOL_CLASS = LedgerBooks
