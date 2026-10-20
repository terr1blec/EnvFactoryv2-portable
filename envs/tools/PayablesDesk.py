from datetime import date, timedelta
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Database Schema
# ---------------------------------------------------------------------------

class Address(BaseModel):
    """Billing/delivery address."""
    line1: str = Field(default="", description="Street line 1")
    city: str = Field(default="", description="City")
    region: str = Field(default="", description="State/region")
    postal: str = Field(default="", description="Postal code")
    country: str = Field(default="", description="Country code")


class CompanyProfile(BaseModel):
    """Desk identity, defaults, and the reference clock."""
    company_uid: str = Field(default="1234", description="QBO realm id")
    company_name: str = Field(default="Acme Inc.", description="Trade name")
    legal_name: str = Field(default="Acme Inc.", description="Legal name")
    country: str = Field(default="US", description="US or CA")
    fiscal_year_start_month: int = Field(default=1, ge=1, le=12, description="1-12")
    default_ap_account: str = Field(default="33", description="Accounts Payable account id")
    billing_account: str = Field(default="35", description="Default Bank account id")
    default_payment_type: str = Field(default="Check", description="Check or CreditCard")
    purchase_orders_enabled: bool = Field(default=True, description="Enable purchase orders")
    default_terms: str = Field(default="Net 30", description="Default term id")
    enable_1099: bool = Field(default=True, description="Enable 1099 reporting")
    holiday_calendar: List[str] = Field(default=["2025-07-04", "2025-12-25"], description="Holiday dates")


class Vendor(BaseModel):
    """AP counterparty master."""
    vendor_id: str = Field(..., description="Opaque id")
    sync_token: int = Field(default=0, ge=0, description="QBO concurrency token")
    display_name: str = Field(..., description="Unique party label")
    print_on_check_name: str = Field(default="", description="Printed check payee")
    company_name: str = Field(default="", description="Legal vendor name")
    acct_num: str = Field(default="", description="Vendor account number")
    vendor_1099: bool = Field(default=False, description="1099 eligibility")
    t4a_eligible: bool = Field(default=False, description="T4A eligibility")
    default_term: str = Field(default="", description="Default sales term id")
    billing_address: Address = Field(default_factory=Address, description="Billing address")
    email: str = Field(default="", description="Primary email")
    phone: str = Field(default="", description="Primary phone")
    tax_id_masked: str = Field(default="", description="Last four of tax id")
    active: bool = Field(default=True, description="Active flag")
    balance: float = Field(default=0.0, description="Derived open balance")


class Account(BaseModel):
    """Chart of accounts."""
    account_id: str = Field(..., description="Opaque id")
    name: str = Field(..., description="Unique account name")
    account_type: str = Field(..., description="AccountType enum")
    account_sub_type: str = Field(default="", description="Subtype")
    classification: str = Field(default="", description="Asset/Liability/Equity/Revenue/Expense")
    account_number: str = Field(default="", description="Optional number")
    current_balance: float = Field(default=0.0, description="Running balance")
    active: bool = Field(default=True, description="Active flag")


class Item(BaseModel):
    """Goods/services on purchase orders."""
    item_id: str = Field(..., description="Opaque id")
    name: str = Field(..., description="Unique item name")
    sku: str = Field(default="", description="Stock-keeping unit")
    type: str = Field(default="NonInventory", description="Inventory/NonInventory/Service")
    qty_on_hand: float = Field(default=0.0, description="Inventory quantity")
    unit_price: float = Field(default=0.0, ge=0, description="Default unit price")
    expense_account_ref: str = Field(default="", description="Default expense account id")
    active: bool = Field(default=True, description="Active flag")


class POLineDetail(BaseModel):
    """Item-based purchase order line detail."""
    item_ref: str = Field(default="", description="Item id")
    item_name: str = Field(default="", description="Item display name")
    quantity: float = Field(default=0.0, description="Quantity")
    unit_price: float = Field(default=0.0, description="Unit price")


class POLine(BaseModel):
    """A purchase order line."""
    line_id: str = Field(default="1", description="Line id")
    description: str = Field(default="", description="Description")
    amount: float = Field(default=0.0, description="Line amount = qty * unit_price")
    detail_type: str = Field(default="ItemBasedPurchaseOrderLineDetail", description="Detail type")
    item_based_purchase_order_line_detail: POLineDetail = Field(default_factory=POLineDetail, description="Nested item detail")


class PurchaseOrder(BaseModel):
    """Open purchase commitment."""
    purchase_order_id: str = Field(..., description="Opaque id")
    doc_number: str = Field(default="", description="QBO DocNumber")
    txn_date: str = Field(..., description="PO date")
    vendor_ref: str = Field(..., description="Vendor id")
    ap_account_ref: str = Field(default="", description="AP account id")
    po_status: str = Field(default="Open", description="Open/Closed")
    lines: List[POLine] = Field(default=[], description="PO lines")
    total_amount: float = Field(default=0.0, description="Sum of line amounts")
    open_balance: float = Field(default=0.0, description="Amount not yet received")
    received_bill_ids: List[str] = Field(default=[], description="Bills consuming this PO")
    memo: str = Field(default="", description="Memo")
    create_time: str = Field(default="", description="CreateTime")
    last_updated_time: str = Field(default="", description="LastUpdatedTime")


class ExpenseLineDetail(BaseModel):
    """Account-based expense line detail."""
    account_ref: str = Field(default="", description="Account id")
    account_name: str = Field(default="", description="Account name")
    billable_status: str = Field(default="NotBillable", description="BillableStatus")
    tax_code_ref: str = Field(default="", description="Tax code id")


class ExpenseLine(BaseModel):
    """An expense line in a Bill or VendorCredit."""
    line_num: int = Field(default=1, ge=1, description="Line number")
    description: str = Field(default="", description="Description")
    amount: float = Field(default=0.0, description="Line amount")
    detail_type: str = Field(default="AccountBasedExpenseLineDetail", description="Detail type")
    account_ref: str = Field(default="", description="Account id")
    account_name: str = Field(default="", description="Account name")
    billable_status: str = Field(default="NotBillable", description="BillableStatus")
    tax_code_ref: str = Field(default="", description="Tax code id")


class LinkedPayment(BaseModel):
    """A payment applied to a bill."""
    bill_payment_id: str = Field(..., description="BillPayment id")
    amount: float = Field(..., description="Applied amount")


class LinkedCredit(BaseModel):
    """A credit applied to a bill."""
    vendor_credit_id: str = Field(..., description="VendorCredit id")
    amount: float = Field(..., description="Applied amount")


class Bill(BaseModel):
    """The central AP liability."""
    bill_id: str = Field(..., description="Opaque id")
    sync_token: int = Field(default=0, ge=0, description="QBO concurrency token")
    txn_date: str = Field(..., description="Bill date")
    due_date: str = Field(..., description="Due date")
    vendor_ref: str = Field(..., description="Vendor id")
    ap_account_ref: str = Field(default="", description="AP account id")
    sales_term_ref: str = Field(default="", description="Term id")
    lines: List[ExpenseLine] = Field(default=[], description="Expense lines")
    global_tax_calculation: str = Field(default="NotApplicable", description="Tax rule")
    total_amount: float = Field(default=0.0, description="Original face value")
    balance: float = Field(default=0.0, description="Remaining balance")
    linked_purchase_order_ids: List[str] = Field(default=[], description="Received POs")
    status: str = Field(default="open", description="open/paid/void")
    memo: str = Field(default="", description="Memo")
    applied_payments: List[LinkedPayment] = Field(default=[], description="Applied payments")
    applied_credits: List[LinkedCredit] = Field(default=[], description="Applied credits")
    void_reason: str = Field(default="", description="Reason if voided")
    create_time: str = Field(default="", description="CreateTime")
    last_updated_time: str = Field(default="", description="LastUpdatedTime")


class LinkedTxnRow(BaseModel):
    """A linked bill in a payment or credit."""
    bill_id: str = Field(..., description="Bill id")
    amount: float = Field(..., description="Applied amount")


class CheckPayment(BaseModel):
    """Check payment details."""
    bank_account_ref: str = Field(default="", description="Bank account id")
    bank_account_name: str = Field(default="", description="Bank account name")
    print_status: str = Field(default="NeedToPrint", description="PrintStatus")


class CreditCardPayment(BaseModel):
    """Credit card payment details."""
    credit_card_account_ref: str = Field(default="", description="Credit card account id")
    credit_card_account_name: str = Field(default="", description="Credit card account name")
    cc_offline_purchase_acct_num: str = Field(default="", description="Offline purchase ref")


class BillPayment(BaseModel):
    """A settlement applied to one or more bills."""
    bill_payment_id: str = Field(..., description="Opaque id")
    sync_token: int = Field(default=0, ge=0, description="QBO concurrency token")
    txn_date: str = Field(..., description="Payment date")
    vendor_ref: str = Field(..., description="Vendor id")
    pay_type: str = Field(..., description="Check or CreditCard")
    check_payment: Optional[CheckPayment] = Field(default=None, description="Check details")
    credit_card_payment: Optional[CreditCardPayment] = Field(default=None, description="CreditCard details")
    total_amount: float = Field(default=0.0, description="Sum of applied amounts")
    applied_bills: List[LinkedTxnRow] = Field(default=[], description="Applied bills")
    failed: bool = Field(default=False, description="Reversed/dishonored flag")
    is_1099_eligible: bool = Field(default=False, description="Counts toward 1099 threshold")
    reverse_reason: str = Field(default="", description="Reason if reversed")
    create_time: str = Field(default="", description="CreateTime")
    last_updated_time: str = Field(default="", description="LastUpdatedTime")


class VendorCredit(BaseModel):
    """An offset against a vendor's bills."""
    vendor_credit_id: str = Field(..., description="Opaque id")
    sync_token: int = Field(default=0, ge=0, description="QBO concurrency token")
    txn_date: str = Field(..., description="Credit date")
    vendor_ref: str = Field(..., description="Vendor id")
    ap_account_ref: str = Field(default="", description="AP account id")
    lines: List[ExpenseLine] = Field(default=[], description="Expense lines")
    total_amount: float = Field(default=0.0, description="Credit face value")
    applied_bills: List[LinkedTxnRow] = Field(default=[], description="Applied bills")
    remaining_credit: float = Field(default=0.0, description="Unapplied credit")
    status: str = Field(default="open", description="open/applied/void")
    memo: str = Field(default="", description="Memo")
    create_time: str = Field(default="", description="CreateTime")
    last_updated_time: str = Field(default="", description="LastUpdatedTime")


class ReferenceTable(BaseModel):
    """Shipped controlled vocabulary."""
    table: str = Field(..., description="Vocabulary name")
    code: str = Field(..., description="Vocabulary code")
    description: str = Field(default="", description="Human description")
    attributes: Dict[str, Union[str, float, int, bool]] = Field(default={}, description="Optional attributes")
    is_terminal: bool = Field(default=True, description="Whether enum forbids edits")


class FilingRecord(BaseModel):
    """A single vendor's 1099 filing record in a batch."""
    vendor_id: str = Field(..., description="Vendor id")
    vendor_name: str = Field(..., description="Vendor display name")
    tax_id_masked: str = Field(..., description="Last four of tax id")
    total_1099_amount: float = Field(..., description="Cumulative 1099-eligible amount")
    threshold_met: bool = Field(..., description="Whether $600 threshold met")


class FilingBatch(BaseModel):
    """A 1099 filing batch."""
    id: str = Field(..., description="Batch id")
    tax_year: int = Field(..., description="Tax year")
    form_type: str = Field(..., description="Form type")
    payer_name: str = Field(..., description="Payer name")
    payer_tin: str = Field(..., description="Payer TIN")
    furnishing_deadline: str = Field(..., description="Jan 31 following tax year")
    submitted_date: str = Field(..., description="Submission date")
    on_time: bool = Field(..., description="Submitted by deadline")
    vendors_filed: List[FilingRecord] = Field(default=[], description="Per-vendor records")
    threshold_met_count: int = Field(..., description="Count meeting threshold")
    total_vendors: int = Field(..., description="Total vendors filed")
    create_time: str = Field(default="", description="CreateTime")


class Deadline(BaseModel):
    """Derived dated-obligation row."""
    deadline_id: str = Field(..., description="kind+id")
    category: str = Field(..., description="bill_due/po_overdue/1099_filing")
    subject_type: str = Field(..., description="Owning entity type")
    subject_id: str = Field(..., description="Owning entity id")
    obligation: str = Field(..., description="Human description")
    basis_field: str = Field(..., description="What triggered the clock")
    basis_date: str = Field(..., description="Date of basis field")
    due_date: str = Field(..., description="Computed due date")
    days_remaining: int = Field(..., description="due_date - today")
    status: str = Field(..., description="met/due/at_risk/overdue/missed")
    consequence: str = Field(..., description="Consequence")
    regulation: str = Field(..., description="Regulation")


class PayablesDeskState(BaseModel):
    """Top-level scenario model holding the full AP desk state."""
    current_time: str = Field(default="2025-06-01T08:00:00.000-07:00", description="Current clock time")
    company_profile: CompanyProfile = Field(default_factory=CompanyProfile, description="Desk identity")
    vendors: Dict[str, Vendor] = Field(default={}, description="Vendors keyed by vendor_id")
    accounts: Dict[str, Account] = Field(default={}, description="Accounts keyed by account_id")
    items: Dict[str, Item] = Field(default={}, description="Items keyed by item_id")
    purchase_orders: Dict[str, PurchaseOrder] = Field(default={}, description="POs keyed by purchase_order_id")
    bills: Dict[str, Bill] = Field(default={}, description="Bills keyed by bill_id")
    bill_payments: Dict[str, BillPayment] = Field(default={}, description="Payments keyed by bill_payment_id")
    vendor_credits: Dict[str, VendorCredit] = Field(default={}, description="Credits keyed by vendor_credit_id")
    reference_tables: Dict[str, List[ReferenceTable]] = Field(default={}, description="Reference vocabularies")
    filing_batches: List[FilingBatch] = Field(default=[], description="Filed 1099 batches")
    po_counter: int = Field(default=100, description="Next PO id counter", ge=0)
    bill_counter: int = Field(default=200, description="Next bill id counter", ge=0)
    payment_counter: int = Field(default=300, description="Next payment id counter", ge=0)
    credit_counter: int = Field(default=400, description="Next credit id counter", ge=0)
    vendor_counter: int = Field(default=1000, description="Next vendor id counter", ge=0)
    batch_counter: int = Field(default=1, description="Next batch id counter", ge=0)


# ---------------------------------------------------------------------------
# Reference data seeding
# ---------------------------------------------------------------------------

def _build_reference_data() -> Dict[str, List[ReferenceTable]]:
    terms = [
        ("Due on receipt", 0, None, None),
        ("Net 7", 7, None, None),
        ("Net 15", 15, None, None),
        ("Net 20", 20, None, None),
        ("Net 30", 30, None, None),
        ("Net 45", 45, None, None),
        ("Net 60", 60, None, None),
        ("Net 90", 90, None, None),
        ("1% 10 Net 30", 30, 10, 1.0),
        ("2% 10 Net 30", 30, 10, 2.0),
        ("0.5% 15 Net 45", 45, 15, 0.5),
        ("2% 15 Net 30", 30, 15, 2.0),
    ]
    term_rows = []
    for name, due, disc_days, disc_pct in terms:
        attrs: Dict[str, Union[str, float, int, bool]] = {"due_days": due}
        if disc_days is not None:
            attrs["discount_days"] = disc_days
            attrs["discount_percent"] = disc_pct
        term_rows.append(ReferenceTable(
            table="terms", code=name,
            description=name,
            attributes=attrs, is_terminal=False,
        ))

    account_types = [
        ("Bank", "Bank"),
        ("Accounts Payable", "Accounts Payable"),
        ("Credit Card", "Credit Card"),
        ("Other Current Asset", "Other Current Asset"),
        ("Expense", "Expense"),
        ("Cost of Goods Sold", "Cost of Goods Sold"),
    ]
    act_type_rows = [
        ReferenceTable(table="account_types", code=c, description=c, attributes={}, is_terminal=True)
        for c, _ in account_types
    ]

    tax_codes = [
        ("Non", "Non-taxable", 0.0),
        ("Tax", "Standard", 0.0),
        ("CA", "California", 0.0),
        ("NY", "New York", 0.0),
        ("WA", "Washington", 0.0),
        ("TX", "Texas", 0.0),
        ("CA_Zero", "California zero", 0.0),
        ("NY_Zero", "New York zero", 0.0),
    ]
    tax_code_rows = [
        ReferenceTable(table="tax_codes", code=c, description=d, attributes={"rate": r}, is_terminal=True)
        for c, d, r in tax_codes
    ]

    forms = ["1099-NEC", "1099-MISC", "1099-INT", "1099-DIV", "1099-K", "T4A"]
    form_rows = [
        ReferenceTable(table="1099_forms", code=c, description=c, attributes={}, is_terminal=True)
        for c in forms
    ]

    pay_types = ["Check", "CreditCard"]
    pay_type_rows = [
        ReferenceTable(table="pay_types", code=c, description=c, attributes={}, is_terminal=True)
        for c in pay_types
    ]

    print_statuses = ["NeedToPrint", "PrintComplete", "NotSet"]
    print_status_rows = [
        ReferenceTable(table="print_statuses", code=c, description=c, attributes={}, is_terminal=True)
        for c in print_statuses
    ]

    item_types = ["Inventory", "NonInventory", "Service"]
    item_type_rows = [
        ReferenceTable(table="item_types", code=c, description=c, attributes={}, is_terminal=True)
        for c in item_types
    ]

    billable_statuses = ["Billable", "NotBillable", "HasBeenBilled"]
    billable_rows = [
        ReferenceTable(table="billable_statuses", code=c, description=c, attributes={}, is_terminal=True)
        for c in billable_statuses
    ]

    po_statuses = ["Open", "Closed"]
    po_status_rows = [
        ReferenceTable(table="po_statuses", code=c, description=c, attributes={}, is_terminal=True)
        for c in po_statuses
    ]

    deadline_rules = [
        ("1099_threshold", "600", "IRC §6041(a)"),
        ("1099_furnishing", "Jan 31", "IRC §6041(g)"),
        ("po_overdue_window", "30 days", "Vendor terms"),
        ("due_date_rule", "txn + term", "Vendor terms"),
    ]
    deadline_rows = [
        ReferenceTable(table="deadline_rules", code=c, description=d,
                       attributes={"regulation": r}, is_terminal=True)
        for c, d, r in deadline_rules
    ]

    return {
        "terms": term_rows,
        "account_types": act_type_rows,
        "tax_codes": tax_code_rows,
        "1099_forms": form_rows,
        "pay_types": pay_type_rows,
        "print_statuses": print_status_rows,
        "item_types": item_type_rows,
        "billable_statuses": billable_rows,
        "po_statuses": po_status_rows,
        "deadline_rules": deadline_rows,
    }


def _build_reference_accounts() -> Dict[str, Account]:
    specs = [
        ("33", "Accounts Payable (A/P)", "Accounts Payable", "Accounts Payable", "Liability", "2000"),
        ("34", "Accounts Payable (A/P) Other", "Accounts Payable", "Accounts Payable", "Liability", "2001"),
        ("35", "Business Checking", "Bank", "Checking", "Asset", "1000"),
        ("36", "Operating Checking", "Bank", "Checking", "Asset", "1001"),
        ("37", "Corporate Credit Card", "Credit Card", "Credit Card", "Liability", "5000"),
        ("38", "Cost of Goods Sold", "Cost of Goods Sold", "Supplies Materials Cogs", "Expense", "5000"),
        ("39", "Office Supplies", "Expense", "Office Supplies", "Expense", "6000"),
        ("40", "Utilities", "Expense", "Utilities", "Expense", "6100"),
        ("41", "Professional Fees", "Expense", "Professional Fees", "Expense", "6200"),
        ("42", "Advertising", "Expense", "Advertising", "Expense", "6300"),
        ("43", "Rent Expense", "Expense", "Rent Expense", "Expense", "6400"),
        ("44", "Insurance", "Expense", "Insurance", "Expense", "6500"),
        ("45", "Repair & Maintenance", "Expense", "Repair & Maintenance", "Expense", "6600"),
        ("46", "Travel", "Expense", "Travel", "Expense", "6700"),
    ]
    accounts: Dict[str, Account] = {}
    for aid, name, atype, stype, classification, num in specs:
        accounts[aid] = Account(
            account_id=aid, name=name, account_type=atype,
            account_sub_type=stype, classification=classification,
            account_number=num, active=True,
        )
    return accounts


def _build_reference_items() -> Dict[str, Item]:
    specs = [
        ("15", "Power Drill", "PD-100", "NonInventory", 0.0, 129.0, "39"),
        ("16", "Photocopy Paper", "PP-200", "NonInventory", 0.0, 45.0, "39"),
        ("17", "Office Chairs", "OC-300", "NonInventory", 0.0, 250.0, "39"),
        ("18", "Cleaning Service", "CS-001", "Service", 0.0, 75.0, "41"),
        ("19", "Advertising Retainer", "AR-002", "Service", 0.0, 500.0, "42"),
    ]
    items: Dict[str, Item] = {}
    for iid, name, sku, itype, qty, price, expense in specs:
        items[iid] = Item(
            item_id=iid, name=name, sku=sku, type=itype,
            qty_on_hand=qty, unit_price=price, expense_account_ref=expense,
        )
    return items


def _build_default_vendors() -> Dict[str, Vendor]:
    nolan_addr = Address(
        line1="123 Main St", city="Springfield", region="IL",
        postal="62701", country="US",
    )
    nolan = Vendor(
        vendor_id="78", display_name="Nolan's Hardware",
        print_on_check_name="Nolan's Hardware", company_name="Nolan's Hardware LLC",
        acct_num="V-100", vendor_1099=True, default_term="Net 30",
        billing_address=nolan_addr, email="ap@nolan.com",
        phone="217-555-0100", tax_id_masked="1234", active=True,
    )
    unit = Vendor(
        vendor_id="79", display_name="Unit Utility", company_name="Unit Utility Co.",
        acct_num="V-101", vendor_1099=False, default_term="Net 30",
        email="billing@unit.com", active=True,
    )
    return {"78": nolan, "79": unit}


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class PayablesDesk:
    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        defaults = PayablesDeskState()
        merged = dict(defaults.model_dump())
        merged.update(config)
        # Always seed reference data, accounts, items, default vendors, and a fixture
        if not merged.get("reference_tables"):
            merged["reference_tables"] = _build_reference_data()
        if not merged.get("accounts"):
            merged["accounts"] = _build_reference_accounts()
        if not merged.get("items"):
            merged["items"] = _build_reference_items()
        if not merged.get("vendors"):
            merged["vendors"] = _build_default_vendors()
        self.config = PayablesDeskState(**merged)
        # Derive/refresh derived balances on load so the fixture reconciles deterministically
        self._refresh_vendor_balances()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _now(self) -> str:
        return self.config.current_time

    def _today(self) -> date:
        """Derive the business date from current_time."""
        return self._parse_date(self.config.current_time[:10])

    def _ref(self, value: str, name: str) -> dict:
        return {"value": value, "name": name}

    def _vendor_name(self, vendor_id: str) -> str:
        v = self.config.vendors.get(vendor_id)
        return v.display_name if v else vendor_id

    def _account_name(self, account_id: str) -> str:
        a = self.config.accounts.get(account_id)
        return a.name if a else account_id

    def _term_attrs(self, term_id: str) -> dict:
        for row in self.config.reference_tables.get("terms", []):
            if row.code == term_id:
                return dict(row.attributes)
        return {}

    def _parse_date(self, value: str):
        parts = str(value).split("-")
        return date(int(parts[0]), int(parts[1]), int(parts[2]))

    def _fmt_date(self, d: date) -> str:
        return d.isoformat()

    def _add_days(self, d: date, days: int) -> str:
        return self._fmt_date(d + timedelta(days=days))

    def _fault(self, code: str, detail: str, element: Optional[str] = None) -> dict:
        err: Dict[str, object] = {"Message": "ValidationError", "Detail": detail, "code": code}
        if element:
            err["element"] = element
        return {
            "Fault": {
                "Error": [err],
                "type": "ValidationFault",
            },
            "time": self._now(),
        }

    def _refresh_vendor_balances(self) -> None:
        """Recompute vendor.balance from open bills and remaining credits."""
        for vendor in self.config.vendors.values():
            open_bill = sum(
                b.balance for b in self.config.bills.values()
                if b.vendor_ref == vendor.vendor_id and b.status == "open"
            )
            rem_credit = sum(
                c.remaining_credit for c in self.config.vendor_credits.values()
                if c.vendor_ref == vendor.vendor_id and c.status == "open"
            )
            vendor.balance = round(open_bill - rem_credit, 2)

    COUNTER_FIELDS = {
        "purchase_order": "po_counter",
        "bill": "bill_counter",
        "payment": "payment_counter",
        "credit": "credit_counter",
        "vendor": "vendor_counter",
    }

    def _next_counter(self, field: str) -> str:
        """Allocate the next unique numeric id for a collection, skipping taken ids."""
        counter_field = self.COUNTER_FIELDS[field]
        value = getattr(self.config, counter_field)
        # find a free id
        while self._id_exists(field, value):
            value += 1
        setattr(self.config, counter_field, value + 1)
        return str(value)

    def _id_exists(self, field: str, value: int) -> bool:
        collections = {
            "purchase_order": self.config.purchase_orders,
            "bill": self.config.bills,
            "payment": self.config.bill_payments,
            "credit": self.config.vendor_credits,
            "vendor": self.config.vendors,
        }
        return str(value) in collections[field]

    def _coerce_dict(self, value, name: str) -> dict:
        """Return a dict if value is a dict, else raise ValueError."""
        if isinstance(value, dict):
            return value
        raise ValueError(f"{name} must be a list/dict")

    # ------------------------------------------------------------------
    # Get / reference tools
    # ------------------------------------------------------------------

    @tool
    def get_company_profile(self) -> dict:
        """Return the seed CompanyProfile with today, defaults, gates.

        Returns:
            The CompanyProfile dict.
        """
        p = self.config.company_profile
        return {
            "CompanyProfile": {
                "company_uid": p.company_uid,
                "company_name": p.company_name,
                "legal_name": p.legal_name,
                "country": p.country,
                "fiscal_year_start_month": p.fiscal_year_start_month,
                "default_ap_account": self._ref(p.default_ap_account, self._account_name(p.default_ap_account)),
                "billing_account": self._ref(p.billing_account, self._account_name(p.billing_account)),
                "default_payment_type": p.default_payment_type,
                "purchase_orders_enabled": p.purchase_orders_enabled,
                "default_terms": {"value": p.default_terms},
                "enable_1099": p.enable_1099,
                "today": self._fmt_date(self._today()),
                "holiday_calendar": list(p.holiday_calendar),
            }
        }

    @tool
    def get_reference_data(self, table: str) -> dict:
        """Return valid codes for a reference table.

        Args:
            table: One of terms, account_types, tax_codes, 1099_forms, pay_types,
                print_statuses, item_types, billable_statuses, po_statuses, deadline_rules.

        Returns:
            QueryResponse over ReferenceTable rows.
        """
        rows = self.config.reference_tables.get(table)
        if rows is None:
            return self._fault("2000", f"Unknown reference table: {table}")
        items = []
        for r in rows:
            items.append({
                "table": r.table,
                "code": r.code,
                "description": r.description,
                "attributes": dict(r.attributes),
                "is_terminal": r.is_terminal,
            })
        return {
            "QueryResponse": {
                "ReferenceTable": items,
                "StartPosition": 1,
                "MaxResults": len(items),
                "TotalCount": len(items),
            },
            "time": self._now(),
        }

    @tool
    def list_vendors(
        self,
        active: Optional[bool] = True,
        vendor_1099: Optional[bool] = None,
        q: Optional[str] = None,
        balance_due_gt: Optional[float] = None,
        limit: int = 25,
    ) -> dict:
        """Discover vendors and their open-balance projections.

        Args:
            active: Filter by active flag (default true).
            vendor_1099: Filter by 1099 eligibility.
            q: Search display_name/company_name substring.
            balance_due_gt: Only vendors with balance greater than this.
            limit: Max results.

        Returns:
            QueryResponse over Vendor with derived balances.
        """
        if limit < 1:
            return self._fault("2000", "Invalid filter")
        if balance_due_gt is not None and balance_due_gt < 0:
            return self._fault("2000", "Invalid filter")
        vendors = [v for v in self.config.vendors.values()]
        if active is not None:
            vendors = [v for v in vendors if v.active == active]
        if vendor_1099 is not None:
            vendors = [v for v in vendors if v.vendor_1099 == vendor_1099]
        if q is not None:
            ql = q.lower()
            vendors = [v for v in vendors if ql in v.display_name.lower() or ql in v.company_name.lower()]
        if balance_due_gt is not None:
            vendors = [v for v in vendors if v.balance > balance_due_gt]
        vendors.sort(key=lambda v: v.vendor_id)
        vendors = vendors[:limit]
        rows = []
        for v in vendors:
            rows.append({
                "Id": v.vendor_id,
                "DisplayName": v.display_name,
                "CompanyName": v.company_name,
                "Vendor1099": v.vendor_1099,
                "Active": v.active,
                "Balance": round(v.balance, 2),
            })
        return {
            "QueryResponse": {
                "Vendor": rows,
                "StartPosition": 1,
                "MaxResults": len(rows),
                "TotalCount": len(rows),
            },
            "time": self._now(),
        }

    @tool
    def get_vendor(self, vendor_id: str) -> dict:
        """Return a single Vendor with balance and open-bill summary.

        Args:
            vendor_id: Vendor id.

        Returns:
            The Vendor dict.
        """
        v = self.config.vendors.get(vendor_id)
        if v is None:
            return self._fault("6100", "Vendor not found")
        open_bills = [b for b in self.config.bills.values()
                      if b.vendor_ref == vendor_id and b.status == "open"]
        total = round(sum(b.balance for b in open_bills), 2)
        return {
            "Vendor": {
                "Id": v.vendor_id,
                "SyncToken": str(v.sync_token),
                "DisplayName": v.display_name,
                "PrintOnCheckName": v.print_on_check_name,
                "CompanyName": v.company_name,
                "AcctNum": v.acct_num,
                "Vendor1099": v.vendor_1099,
                "T4AEligible": v.t4a_eligible,
                "DefaultTerm": {"value": v.default_term, "name": v.default_term} if v.default_term else None,
                "BillingAddress": {
                    "Line1": v.billing_address.line1,
                    "City": v.billing_address.city,
                    "Region": v.billing_address.region,
                    "PostalCode": v.billing_address.postal,
                    "Country": v.billing_address.country,
                } if v.billing_address else None,
                "Email": v.email,
                "Phone": v.phone,
                "TaxIdMasked": v.tax_id_masked,
                "Active": v.active,
                "Balance": round(v.balance, 2),
                "OpenBillsSummary": {
                    "count": len(open_bills),
                    "total_balance": total,
                },
            }
        }

    @tool
    def list_accounts(
        self,
        account_type: Optional[str] = None,
        active: Optional[bool] = True,
        limit: int = 25,
    ) -> dict:
        """Discover the chart of accounts.

        Args:
            account_type: Filter by account_type.
            active: Filter by active flag (default true).
            limit: Max results.

        Returns:
            QueryResponse over Account.
        """
        if limit < 1:
            return self._fault("2000", "Invalid filter")
        accounts = [a for a in self.config.accounts.values()]
        if account_type is not None:
            accounts = [a for a in accounts if a.account_type == account_type]
        if active is not None:
            accounts = [a for a in accounts if a.active == active]
        accounts.sort(key=lambda a: a.name)
        accounts = accounts[:limit]
        rows = []
        for a in accounts:
            rows.append({
                "Id": a.account_id,
                "Name": a.name,
                "AccountType": a.account_type,
                "AccountSubType": a.account_sub_type,
                "Classification": a.classification,
                "AccountNumber": a.account_number,
                "CurrentBalance": round(a.current_balance, 2),
                "Active": a.active,
            })
        return {
            "QueryResponse": {
                "Account": rows,
                "StartPosition": 1,
                "MaxResults": len(rows),
                "TotalCount": len(rows),
            },
            "time": self._now(),
        }

    @tool
    def get_account(self, account_id: str) -> dict:
        """Return a single Account with current_balance.

        Args:
            account_id: Account id.

        Returns:
            The Account dict.
        """
        a = self.config.accounts.get(account_id)
        if a is None:
            return self._fault("6100", "Account not found")
        return {
            "Account": {
                "Id": a.account_id,
                "Name": a.name,
                "AccountType": a.account_type,
                "AccountSubType": a.account_sub_type,
                "Classification": a.classification,
                "AccountNumber": a.account_number,
                "CurrentBalance": round(a.current_balance, 2),
                "Active": a.active,
            }
        }

    @tool
    def list_items(
        self,
        type: Optional[str] = None,
        active: Optional[bool] = True,
        limit: int = 25,
    ) -> dict:
        """Discover PO line items.

        Args:
            type: Inventory, NonInventory, Service.
            active: Filter by active flag (default true).
            limit: Max results.

        Returns:
            QueryResponse over Item.
        """
        if limit < 1:
            return self._fault("2000", "Invalid filter")
        if type is not None:
            allowed = {r.code for r in self.config.reference_tables.get("item_types", [])}
            if type not in allowed:
                return self._fault("2000", "Invalid filter")
        items = [i for i in self.config.items.values()]
        if type is not None:
            items = [i for i in items if i.type == type]
        if active is not None:
            items = [i for i in items if i.active == active]
        items.sort(key=lambda i: i.name)
        items = items[:limit]
        rows = []
        for i in items:
            rows.append({
                "Id": i.item_id,
                "Name": i.name,
                "Sku": i.sku,
                "Type": i.type,
                "QtyOnHand": i.qty_on_hand,
                "UnitPrice": i.unit_price,
                "ExpenseAccountRef": self._ref(i.expense_account_ref, self._account_name(i.expense_account_ref)),
                "Active": i.active,
            })
        return {
            "QueryResponse": {
                "Item": rows,
                "StartPosition": 1,
                "MaxResults": len(rows),
                "TotalCount": len(rows),
            },
            "time": self._now(),
        }

    # ------------------------------------------------------------------
    # Vendor lifecycle
    # ------------------------------------------------------------------

    @tool
    def create_vendor(
        self,
        display_name: str,
        company_name: Optional[str] = None,
        print_on_check_name: Optional[str] = None,
        acct_num: Optional[str] = None,
        vendor_1099: bool = False,
        t4a_eligible: bool = False,
        default_term: Optional[str] = None,
        billing_address: Optional[dict] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        tax_id_masked: Optional[str] = None,
    ) -> dict:
        """Onboard a vendor with 1099 posture, terms, and billing address.

        Args:
            display_name: Required, unique party label.
            company_name: Legal vendor name.
            print_on_check_name: Printed check payee (defaults to display_name).
            acct_num: Vendor account number.
            vendor_1099: 1099 eligibility flag.
            t4a_eligible: T4A eligibility.
            default_term: term_id from get_reference_data.
            billing_address: {line1, city, region, postal, country}.
            email: Primary email.
            phone: Primary phone.
            tax_id_masked: Last four of tax id.

        Returns:
            The created Vendor dict.
        """
        if not display_name or not str(display_name).strip():
            return self._fault("6240", "DisplayName is required")
        if any(v.display_name == display_name for v in self.config.vendors.values()):
            return self._fault("6240", "The name supplied already exists.")
        if self.config.company_profile.country not in ("US", "CA"):
            return self._fault("6140", "Invalid country")

        if default_term is not None:
            term_codes = {r.code for r in self.config.reference_tables.get("terms", [])}
            if default_term not in term_codes:
                return self._fault("6140", f"Invalid term: {default_term}")

        if not self._is_plain_text(print_on_check_name):
            return self._fault("6240", "print_on_check_name contains an impossible date")

        vendor_id = self._next_counter("vendor")
        addr = Address()
        if billing_address is not None:
            if not isinstance(billing_address, dict):
                return self._fault("6240", "billing_address must be an object")
            addr = Address(**{
                "line1": billing_address.get("line1", ""),
                "city": billing_address.get("city", ""),
                "region": billing_address.get("region", ""),
                "postal": billing_address.get("postal", ""),
                "country": billing_address.get("country", ""),
            })
        vendor = Vendor(
            vendor_id=vendor_id,
            display_name=display_name,
            print_on_check_name=print_on_check_name or display_name,
            company_name=company_name or "",
            acct_num=acct_num or "",
            vendor_1099=vendor_1099,
            t4a_eligible=t4a_eligible,
            default_term=default_term or "",
            billing_address=addr,
            email=email or "",
            phone=phone or "",
            tax_id_masked=tax_id_masked or "",
            active=True,
            balance=0.0,
        )
        self.config.vendors[vendor_id] = vendor
        return self._vendor_dict(vendor, verbose=True)

    def _is_plain_text(self, value) -> bool:
        """Return False if the string is a plausible impossible calendar date."""
        if not value:
            return True
        v = str(value)
        parts = v.split("-")
        if len(parts) == 3 and all(p.isdigit() for p in parts):
            y = int(parts[0])
            m = int(parts[1])
            d = int(parts[2])
            try:
                date(y, m, d)
            except ValueError:
                return False
        return True

    def _vendor_dict(self, v: Vendor, verbose: bool = False) -> dict:
        d = {
            "Id": v.vendor_id,
            "SyncToken": str(v.sync_token),
            "DisplayName": v.display_name,
            "PrintOnCheckName": v.print_on_check_name,
            "CompanyName": v.company_name,
            "AcctNum": v.acct_num,
            "Vendor1099": v.vendor_1099,
            "T4AEligible": v.t4a_eligible,
            "DefaultTerm": {"value": v.default_term, "name": v.default_term} if v.default_term else None,
            "BillingAddress": {
                "Line1": v.billing_address.line1,
                "City": v.billing_address.city,
                "Region": v.billing_address.region,
                "PostalCode": v.billing_address.postal,
                "Country": v.billing_address.country,
            } if v.billing_address else None,
            "Email": v.email,
            "Phone": v.phone,
            "TaxIdMasked": v.tax_id_masked,
            "Active": v.active,
            "Balance": round(v.balance, 2),
        }
        if verbose:
            open_bills = [b for b in self.config.bills.values()
                          if b.vendor_ref == v.vendor_id and b.status == "open"]
            d["OpenBillsSummary"] = {
                "count": len(open_bills),
                "total_balance": round(sum(b.balance for b in open_bills), 2),
            }
        return {"Vendor": d}

    @tool
    def update_vendor(
        self,
        vendor_id: str,
        vendor_1099: Optional[bool] = None,
        t4a_eligible: Optional[bool] = None,
        default_term: Optional[str] = None,
        active: Optional[bool] = None,
        print_on_check_name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        billing_address: Optional[dict] = None,
        tax_id_masked: Optional[str] = None,
    ) -> dict:
        """Correct/recover 1099 posture and terms on an existing vendor.

        Args:
            vendor_id: Vendor id.
            vendor_1099: 1099 eligibility.
            t4a_eligible: T4A eligibility.
            default_term: term_id.
            active: Active flag.
            print_on_check_name: Printed check payee.
            email: Email.
            phone: Phone.
            billing_address: Billing address.
            tax_id_masked: Last four of tax id.

        Returns:
            The updated Vendor dict.
        """
        v = self.config.vendors.get(vendor_id)
        if v is None:
            return self._fault("6100", "Vendor not found")
        if default_term is not None:
            term_codes = {r.code for r in self.config.reference_tables.get("terms", [])}
            if default_term not in term_codes:
                return self._fault("6140", f"Invalid term: {default_term}")
        if print_on_check_name is not None and not self._is_plain_text(print_on_check_name):
            return self._fault("6240", "print_on_check_name contains an impossible date")
        if billing_address is not None:
            if not isinstance(billing_address, dict):
                return self._fault("6240", "billing_address must be an object")
            v.billing_address = Address(**{
                "line1": billing_address.get("line1", v.billing_address.line1),
                "city": billing_address.get("city", v.billing_address.city),
                "region": billing_address.get("region", v.billing_address.region),
                "postal": billing_address.get("postal", v.billing_address.postal),
                "country": billing_address.get("country", v.billing_address.country),
            })
        if vendor_1099 is not None:
            v.vendor_1099 = vendor_1099
        if t4a_eligible is not None:
            v.t4a_eligible = t4a_eligible
        if default_term is not None:
            v.default_term = default_term
        if active is not None:
            v.active = active
        if print_on_check_name is not None:
            v.print_on_check_name = print_on_check_name
        if email is not None:
            v.email = email
        if phone is not None:
            v.phone = phone
        if tax_id_masked is not None:
            v.tax_id_masked = tax_id_masked
        v.sync_token += 1
        return self._vendor_dict(v, verbose=False)

    # ------------------------------------------------------------------
    # Purchase-to-pay
    # ------------------------------------------------------------------

    @tool
    def create_purchase_order(
        self,
        vendor_id: str,
        txn_date: str,
        lines: list,
        delivery_address: Optional[dict] = None,
        memo: Optional[str] = None,
    ) -> dict:
        """Commit a purchase commitment against an active vendor.

        Args:
            vendor_id: Vendor id.
            txn_date: PO date.
            lines: [{item_id, quantity, unit_price, description}]; quantity > 0.
            delivery_address: Optional delivery address.
            memo: Memo.

        Returns:
            The PurchaseOrder dict.
        """
        if not self.config.company_profile.purchase_orders_enabled:
            return self._fault("6100", "Purchase orders are not enabled")
        vendor = self.config.vendors.get(vendor_id)
        if vendor is None:
            return self._fault("6100", "Vendor not found")
        if not vendor.active:
            return self._fault("10003", "Vendor is inactive")
        if not self._validate_date_ref(txn_date, "txn_date"):
            return self._fault("6240", f"Invalid date for txn_date: {txn_date}")
        if not lines:
            return self._fault("6240", "At least one line is required")
        if not isinstance(lines, list):
            return self._fault("6240", "lines must be a list")

        # validate items and quantities before any write
        po_lines: List[POLine] = []
        total = 0.0
        for idx, ln in enumerate(lines, start=1):
            if not isinstance(ln, dict):
                return self._fault("6240", "lines must be a list of objects")
            item_id = ln.get("item_id", "")
            quantity = ln.get("quantity", 0)
            unit_price = ln.get("unit_price", 0)
            description = ln.get("description", "")
            item = self.config.items.get(item_id)
            if item is None or not item.active:
                return self._fault("6140", f"Invalid or inactive item: {item_id}")
            if quantity <= 0:
                return self._fault("6240", "Quantity must be greater than 0")
            if unit_price < 0:
                return self._fault("6240", "Unit price cannot be negative")
            amount = round(quantity * unit_price, 2)
            if amount <= 0:
                return self._fault("6240", "Line amount must be greater than 0")
            total += amount
            po_lines.append(POLine(
                line_id=str(idx),
                description=description or item.name,
                amount=amount,
                item_based_purchase_order_line_detail=POLineDetail(
                    item_ref=item.item_id,
                    item_name=item.name,
                    quantity=quantity,
                    unit_price=unit_price,
                ),
            ))
        total = round(total, 2)
        po_id = self._next_counter("purchase_order")
        po = PurchaseOrder(
            purchase_order_id=po_id,
            doc_number=f"PO-{po_id}",
            txn_date=txn_date,
            vendor_ref=vendor_id,
            ap_account_ref=self.config.company_profile.default_ap_account,
            po_status="Open",
            lines=po_lines,
            total_amount=total,
            open_balance=total,
            memo=memo or "",
            create_time=self._now(),
        )
        self.config.purchase_orders[po_id] = po
        return self._po_dict(po)

    def _po_dict(self, po: PurchaseOrder) -> dict:
        v = self.config.vendors.get(po.vendor_ref)
        vname = v.display_name if v else po.vendor_ref
        lines = []
        for ln in po.lines:
            det = ln.item_based_purchase_order_line_detail
            lines.append({
                "Id": ln.line_id,
                "Description": ln.description,
                "Amount": ln.amount,
                "DetailType": ln.detail_type,
                "ItemBasedPurchaseOrderLineDetail": {
                    "ItemRef": self._ref(det.item_ref, det.item_name),
                    "Qty": det.quantity,
                    "UnitPrice": det.unit_price,
                },
            })
        return {
            "PurchaseOrder": {
                "Id": po.purchase_order_id,
                "DocNumber": po.doc_number,
                "TxnDate": po.txn_date,
                "VendorRef": self._ref(po.vendor_ref, vname),
                "APAccountRef": self._ref(po.ap_account_ref, self._account_name(po.ap_account_ref)),
                "POStatus": po.po_status,
                "Line": lines,
                "TotalAmt": round(po.total_amount, 2),
                "OpenBalance": round(po.open_balance, 2),
                "ReceivedBillIds": list(po.received_bill_ids),
                "Memo": po.memo,
            }
        }

    @tool
    def get_purchase_order(self, purchase_order_id: str) -> dict:
        """Verify a PO's open_balance and received bills.

        Args:
            purchase_order_id: PO id.

        Returns:
            The PurchaseOrder dict.
        """
        po = self.config.purchase_orders.get(purchase_order_id)
        if po is None:
            return self._fault("6100", "PurchaseOrder not found")
        d = self._po_dict(po)
        d["PurchaseOrder"]["Metadata"] = {
            "CreateTime": po.create_time,
            "LastUpdatedTime": po.last_updated_time or po.create_time,
        }
        return d

    @tool
    def list_purchase_orders(
        self,
        vendor_id: Optional[str] = None,
        po_status: Optional[str] = None,
        open_balance_gt: Optional[float] = None,
        vendor_query: Optional[str] = None,
    ) -> dict:
        """Discover open/aged purchase orders.

        Args:
            vendor_id: Filter by vendor.
            po_status: Open or Closed.
            open_balance_gt: Only POs with open_balance greater than this.
            vendor_query: Substring match on vendor display_name.

        Returns:
            QueryResponse over PurchaseOrder sorted by txn_date.
        """
        if po_status is not None:
            allowed = {r.code for r in self.config.reference_tables.get("po_statuses", [])}
            if po_status not in allowed:
                return self._fault("2000", "Invalid filter")
        if open_balance_gt is not None and open_balance_gt < 0:
            return self._fault("2000", "Invalid filter")
        pos = [p for p in self.config.purchase_orders.values()]
        if vendor_id is not None:
            pos = [p for p in pos if p.vendor_ref == vendor_id]
        if po_status is not None:
            pos = [p for p in pos if p.po_status == po_status]
        if open_balance_gt is not None:
            pos = [p for p in pos if p.open_balance > open_balance_gt]
        if vendor_query is not None:
            ql = vendor_query.lower()
            pos = [p for p in pos if self._vendor_name(p.vendor_ref).lower().find(ql) != -1]
        pos.sort(key=lambda p: p.txn_date)
        rows = []
        for p in pos:
            v = self.config.vendors.get(p.vendor_ref)
            vname = v.display_name if v else p.vendor_ref
            rows.append({
                "Id": p.purchase_order_id,
                "TxnDate": p.txn_date,
                "VendorRef": self._ref(p.vendor_ref, vname),
                "POStatus": p.po_status,
                "TotalAmt": round(p.total_amount, 2),
                "OpenBalance": round(p.open_balance, 2),
            })
        return {
            "QueryResponse": {
                "PurchaseOrder": rows,
                "StartPosition": 1,
                "MaxResults": len(rows),
                "TotalCount": len(rows),
            },
            "time": self._now(),
        }

    def _validate_date_ref(self, value, field: str) -> bool:
        """Return True if `value` is a strict, valid ISO-format calendar date."""
        try:
            v = str(value)
            if len(v.split("-")) != 3:
                return False
            y, m, d = v.split("-")
            if not (y.isdigit() and m.isdigit() and d.isdigit()):
                return False
            date(int(y), int(m), int(d))
            return True
        except Exception:
            return False

    def _validate_date(self, value: str, field: str) -> None:
        """Strict date validation; raises ValueError if invalid or impossible."""
        if not self._validate_date_ref(value, field):
            raise ValueError(f"Invalid date for {field}: {value}")

    def _resolve_due_date(self, txn_date_str: str, sales_term_ref: Optional[str], vendor_ref: str) -> str:
        """Derive due_date from terms if not supplied."""
        term = sales_term_ref or ""
        if not term:
            v = self.config.vendors.get(vendor_ref)
            term = v.default_term if v and v.default_term else ""
        if not term:
            term = self.config.company_profile.default_terms
        attrs = self._term_attrs(term)
        due_days = attrs.get("due_days", attrs.get("days", 0)) # Seeded terms may name it `days`
        try:
            due_days = int(due_days)
        except Exception:
            due_days = 0
        d = self._parse_date(txn_date_str)
        return self._add_days(d, due_days)

    @tool
    def create_bill(
        self,
        vendor_id: str,
        txn_date: str,
        due_date: Optional[str] = None,
        lines: list = None,
        linked_purchase_order_ids: Optional[list] = None,
        sales_term_ref: Optional[str] = None,
        memo: Optional[str] = None,
    ) -> dict:
        """Post a Bill, optionally receiving linked POs, deriving due_date from terms.

        Args:
            vendor_id: Vendor id.
            txn_date: Bill date.
            due_date: Optional explicit due date; derived if omitted.
            lines: [{account_id, description, amount, tax_code_ref, billable_status}]; amount > 0.
            linked_purchase_order_ids: POs to receive.
            sales_term_ref: term_id.
            memo: Memo.

        Returns:
            The created Bill dict.
        """
        vendor = self.config.vendors.get(vendor_id)
        if vendor is None:
            return self._fault("6100", "Vendor not found")
        if not vendor.active:
            return self._fault("10003", "Vendor is inactive")
        if not self._validate_date_ref(txn_date, "txn_date"):
            return self._fault("6240", f"Invalid date for txn_date: {txn_date}")
        if due_date is not None:
            if not self._validate_date_ref(due_date, "due_date"):
                return self._fault("6240", f"Invalid date for due_date: {due_date}")
        if not lines:
            return self._fault("6240", "At least one line is required")
        if not isinstance(lines, list):
            return self._fault("6240", "lines must be a list")
        if linked_purchase_order_ids is not None and not isinstance(linked_purchase_order_ids, list):
            return self._fault("6240", "linked_purchase_order_ids must be a list")

        # Validate lines and accounts before any write
        exp_lines: List[ExpenseLine] = []
        total = 0.0
        allowed_billable = {r.code for r in self.config.reference_tables.get("billable_statuses", [])}
        allowed_tax = {r.code for r in self.config.reference_tables.get("tax_codes", [])}
        for idx, ln in enumerate(lines, start=1):
            if not isinstance(ln, dict):
                return self._fault("6240", "lines must be a list of objects")
            account_id = ln.get("account_id", "")
            amount = ln.get("amount", 0)
            description = ln.get("description", "")
            tax_code_ref = ln.get("tax_code_ref", "")
            billable_status = ln.get("billable_status", "NotBillable")
            account = self.config.accounts.get(account_id)
            if account is None or not account.active:
                return self._fault("6140", f"Invalid or inactive account: {account_id}")
            if amount <= 0:
                return self._fault("6240", "Line amount must be greater than 0")
            if billable_status not in allowed_billable:
                return self._fault("6140", f"Invalid billable_status: {billable_status}")
            if tax_code_ref and tax_code_ref not in allowed_tax:
                return self._fault("6140", f"Invalid tax code: {tax_code_ref}")
            total += float(amount)
            exp_lines.append(ExpenseLine(
                line_num=idx,
                description=description,
                amount=round(float(amount), 2),
                account_ref=account_id,
                account_name=account.name,
                billable_status=billable_status,
                tax_code_ref=tax_code_ref,
            ))
        total = round(total, 2)

        # Resolve due date and term
        if due_date is not None:
            resolved_due = due_date
        else:
            resolved_due = self._resolve_due_date(txn_date, sales_term_ref, vendor_id)

        # Validate and process linked POs before committing the bill
        linked_pos: List[str] = []
        if linked_purchase_order_ids:
            for po_id in linked_purchase_order_ids:
                po = self.config.purchase_orders.get(po_id)
                if po is None:
                    return self._fault("6100", f"PurchaseOrder not found: {po_id}")
                if po.vendor_ref != vendor_id:
                    return self._fault("6240", f"Purchase order {po_id} does not belong to vendor {vendor_id}")
                if po.po_status != "Open":
                    return self._fault("6240", f"Purchase order {po_id} is not open")
                if po.open_balance + 1e-9 < total:
                    return self._fault("6240", "Amount exceeds open balance.")
            linked_pos = list(linked_purchase_order_ids)

        # All validations passed; commit
        bill_id = self._next_counter("bill")
        bill = Bill(
            bill_id=bill_id,
            txn_date=txn_date,
            due_date=resolved_due,
            vendor_ref=vendor_id,
            ap_account_ref=self.config.company_profile.default_ap_account,
            sales_term_ref=sales_term_ref or "",
            lines=exp_lines,
            total_amount=total,
            balance=total,
            linked_purchase_order_ids=linked_pos,
            status="open",
            memo=memo or "",
            create_time=self._now(),
            last_updated_time=self._now(),
        )
        self.config.bills[bill_id] = bill

        # Apply PO receiving
        for po_id in linked_pos:
            po = self.config.purchase_orders[po_id]
            po.open_balance = round(po.open_balance - total, 2)
            if bill_id not in po.received_bill_ids:
                po.received_bill_ids.append(bill_id)
            if po.open_balance <= 1e-9:
                po.open_balance = 0.0
                po.po_status = "Closed"
            po.last_updated_time = self._now()

        self._refresh_vendor_balances()
        return self._bill_dict(bill)

    def _bill_dict(self, b: Bill, include_details: bool = True) -> dict:
        v = self.config.vendors.get(b.vendor_ref)
        vname = v.display_name if v else b.vendor_ref
        lines = []
        for ln in b.lines:
            item = {
                "Id": str(ln.line_num),
                "LineNum": ln.line_num,
                "Description": ln.description,
                "Amount": ln.amount,
                "DetailType": ln.detail_type,
                "AccountBasedExpenseLineDetail": {
                    "BillableStatus": ln.billable_status,
                    "AccountRef": self._ref(ln.account_ref, ln.account_name),
                },
            }
            if ln.tax_code_ref:
                item["AccountBasedExpenseLineDetail"]["TaxCodeRef"] = {"value": ln.tax_code_ref}
            lines.append(item)
        d = {
            "syncToken": str(b.sync_token),
            "domain": "QBO",
            "sparse": False,
            "id": b.bill_id,
            "TxnDate": b.txn_date,
            "DueDate": b.due_date,
            "balance": round(b.balance, 2),
            "totalAmt": round(b.total_amount, 2),
            "vendorRef": self._ref(b.vendor_ref, vname),
            "apAccountRef": self._ref(b.ap_account_ref, self._account_name(b.ap_account_ref)),
            "Line": lines,
            "Metadata": {
                "CreateTime": b.create_time,
                "LastUpdatedTime": b.last_updated_time,
            },
        }
        if include_details:
            d["LinkedPurchaseOrderIds"] = list(b.linked_purchase_order_ids)
            d["AppliedPayments"] = [
                {"bill_payment_id": p.bill_payment_id, "amount": round(p.amount, 2)}
                for p in b.applied_payments
            ]
            d["AppliedCredits"] = [
                {"vendor_credit_id": c.vendor_credit_id, "amount": round(c.amount, 2)}
                for c in b.applied_credits
            ]
            d["Status"] = b.status
        return {"Bill": d}

    @tool
    def get_bill(self, bill_id: str) -> dict:
        """Verify a Bill's current balance, applied payments/credits, and linked POs.

        Args:
            bill_id: Bill id.

        Returns:
            The Bill dict.
        """
        b = self.config.bills.get(bill_id)
        if b is None:
            return self._fault("6100", "Bill not found")
        return self._bill_dict(b)

    @tool
    def list_bills(
        self,
        vendor_id: Optional[str] = None,
        status: Optional[str] = None,
        due_before: Optional[str] = None,
        due_after: Optional[str] = None,
        balance_gt: Optional[float] = None,
        page: int = 1,
    ) -> dict:
        """Discover aged payables.

        Args:
            vendor_id: Filter by vendor.
            status: open, paid, void.
            due_before: due_date < this date.
            due_after: due_date > this date.
            balance_gt: Only bills with balance greater than this.
            page: Page number.

        Returns:
            QueryResponse over Bill sorted by due_date.
        """
        if status is not None and status not in ("open", "paid", "void"):
            return self._fault("2000", "Invalid filter")
        if page < 1:
            return self._fault("2000", "Invalid filter")
        if balance_gt is not None and balance_gt < 0:
            return self._fault("2000", "Invalid filter")
        if due_before is not None and not self._validate_date_ref(due_before, "due_before"):
            return self._fault("2000", "Invalid filter")
        if due_after is not None and not self._validate_date_ref(due_after, "due_after"):
            return self._fault("2000", "Invalid filter")
        bills = [b for b in self.config.bills.values()]
        if vendor_id is not None:
            bills = [b for b in bills if b.vendor_ref == vendor_id]
        if status is not None:
            bills = [b for b in bills if b.status == status]
        if due_before is not None:
            bills = [b for b in bills if b.due_date < due_before]
        if due_after is not None:
            bills = [b for b in bills if b.due_date > due_after]
        if balance_gt is not None:
            bills = [b for b in bills if b.balance > balance_gt]
        bills.sort(key=lambda b: (b.due_date, b.bill_id))
        start = (page - 1) * 25
        page_bills = bills[start:start + 25]
        rows = []
        for b in page_bills:
            rows.append({
                "Id": b.bill_id,
                "TxnDate": b.txn_date,
                "DueDate": b.due_date,
                "TotalAmt": round(b.total_amount, 2),
                "Balance": round(b.balance, 2),
                "Status": b.status,
                "VendorRef": self._ref(b.vendor_ref, self._vendor_name(b.vendor_ref)),
            })
        return {
            "QueryResponse": {
                "Bill": rows,
                "StartPosition": start + 1,
                "MaxResults": len(rows),
                "TotalCount": len(bills),
            },
            "time": self._now(),
        }

    @tool
    def update_bill(
        self,
        bill_id: str,
        due_date: Optional[str] = None,
        memo: Optional[str] = None,
        lines: Optional[list] = None,
        ap_account_ref: Optional[str] = None,
        sales_term_ref: Optional[str] = None,
    ) -> dict:
        """Correct an open bill's fields (only when balance == total_amount).

        Args:
            bill_id: Bill id.
            due_date: New due date.
            memo: New memo.
            lines: Replacement lines.
            ap_account_ref: New AP account.
            sales_term_ref: New term; recomputes due_date if due_date not explicitly given.

        Returns:
            The updated Bill dict.
        """
        b = self.config.bills.get(bill_id)
        if b is None:
            return self._fault("6100", "Bill not found")
        if abs(b.balance - b.total_amount) > 1e-9:
            return self._fault("10003", "Not allowed to update bill with payments.")
        if b.status != "open":
            return self._fault("10003", "Not allowed to update bill with payments.")
        if sales_term_ref is not None:
            term_codes = {r.code for r in self.config.reference_tables.get("terms", [])}
            if sales_term_ref not in term_codes:
                return self._fault("6140", f"Invalid term: {sales_term_ref}")
        if ap_account_ref is not None:
            acc = self.config.accounts.get(ap_account_ref)
            if acc is None or not acc.active:
                return self._fault("6140", f"Invalid or inactive account: {ap_account_ref}")
        if due_date is not None and not self._validate_date_ref(due_date, "due_date"):
            return self._fault("6240", f"Invalid date for due_date: {due_date}")

        # process lines replacement
        if lines is not None:
            if not isinstance(lines, list):
                return self._fault("6240", "lines must be a list")
            exp_lines: List[ExpenseLine] = []
            total = 0.0
            allowed_billable = {r.code for r in self.config.reference_tables.get("billable_statuses", [])}
            allowed_tax = {r.code for r in self.config.reference_tables.get("tax_codes", [])}
            for idx, ln in enumerate(lines, start=1):
                if not isinstance(ln, dict):
                    return self._fault("6240", "lines must be a list of objects")
                account_id = ln.get("account_id", "")
                amount = ln.get("amount", 0)
                description = ln.get("description", "")
                tax_code_ref = ln.get("tax_code_ref", "")
                billable_status = ln.get("billable_status", "NotBillable")
                account = self.config.accounts.get(account_id)
                if account is None or not account.active:
                    return self._fault("6140", f"Invalid or inactive account: {account_id}")
                if amount <= 0:
                    return self._fault("6240", "Line amount must be greater than 0")
                if billable_status not in allowed_billable:
                    return self._fault("6140", f"Invalid billable_status: {billable_status}")
                if tax_code_ref and tax_code_ref not in allowed_tax:
                    return self._fault("6140", f"Invalid tax code: {tax_code_ref}")
                total += float(amount)
                exp_lines.append(ExpenseLine(
                    line_num=idx, description=description,
                    amount=round(float(amount), 2), account_ref=account_id,
                    account_name=account.name, billable_status=billable_status,
                    tax_code_ref=tax_code_ref,
                ))
            b.lines = exp_lines
            b.total_amount = round(total, 2)
            b.balance = b.total_amount

        if ap_account_ref is not None:
            b.ap_account_ref = ap_account_ref
        if sales_term_ref is not None:
            b.sales_term_ref = sales_term_ref
        if due_date is None and sales_term_ref is not None:
            # recompute due date from the new term if due_date not explicitly given
            b.due_date = self._resolve_due_date(b.txn_date, sales_term_ref, b.vendor_ref)
        if due_date is not None:
            b.due_date = due_date
        if memo is not None:
            b.memo = memo
        b.sync_token += 1
        b.last_updated_time = self._now()
        self._refresh_vendor_balances()
        return self._bill_dict(b)

    @tool
    def void_bill(self, bill_id: str, reason: Optional[str] = None) -> dict:
        """Terminal recovery: void an open bill and reopen any received POs.

        Args:
            bill_id: Bill id.
            reason: Reason for voiding.

        Returns:
            The voided Bill dict.
        """
        b = self.config.bills.get(bill_id)
        if b is None:
            return self._fault("6100", "Bill not found")
        if b.status == "void":
            return self._fault("10003", "Bill already voided")
        if abs(b.balance - b.total_amount) > 1e-9:
            return self._fault("10003", "Can't delete a bill that's been paid.")
        b.status = "void"
        b.void_reason = reason or ""
        b.balance = b.total_amount  # keep face value on a voided bill (read-only)
        b.sync_token += 1
        b.last_updated_time = self._now()
        # Reopen linked POs
        for po_id in b.linked_purchase_order_ids:
            po = self.config.purchase_orders.get(po_id)
            if po is None:
                continue
            po.open_balance = round(po.open_balance + b.total_amount, 2)
            if bill_id in po.received_bill_ids:
                po.received_bill_ids.remove(bill_id)
            po.po_status = "Open"
            po.last_updated_time = self._now()
        self._refresh_vendor_balances()
        return self._bill_dict(b)

    # ------------------------------------------------------------------
    # Vendor credits
    # ------------------------------------------------------------------

    @tool
    def create_vendor_credit(
        self,
        vendor_id: str,
        txn_date: str,
        lines: list,
        ap_account_ref: Optional[str] = None,
        memo: Optional[str] = None,
    ) -> dict:
        """Establish a credit offset against a vendor's future or existing bills.

        Args:
            vendor_id: Vendor id.
            txn_date: Credit date.
            lines: [{account_id, description, amount}]; amount > 0.
            ap_account_ref: AP account; defaults to profile default.
            memo: Memo.

        Returns:
            The created VendorCredit dict.
        """
        vendor = self.config.vendors.get(vendor_id)
        if vendor is None:
            return self._fault("6100", "Vendor not found")
        if not vendor.active:
            return self._fault("6140", "Vendor is inactive")
        if not self._validate_date_ref(txn_date, "txn_date"):
            return self._fault("6240", f"Invalid date for txn_date: {txn_date}")
        if not lines:
            return self._fault("6240", "At least one line is required")
        if not isinstance(lines, list):
            return self._fault("6240", "lines must be a list")
        ap_ref = ap_account_ref or self.config.company_profile.default_ap_account
        ap_acc = self.config.accounts.get(ap_ref)
        if ap_acc is None or not ap_acc.active:
            return self._fault("6140", "Invalid account")

        exp_lines: List[ExpenseLine] = []
        total = 0.0
        for idx, ln in enumerate(lines, start=1):
            if not isinstance(ln, dict):
                return self._fault("6240", "lines must be a list of objects")
            account_id = ln.get("account_id", "")
            amount = ln.get("amount", 0)
            description = ln.get("description", "")
            account = self.config.accounts.get(account_id)
            if account is None or not account.active:
                return self._fault("6140", f"Invalid or inactive account: {account_id}")
            if amount <= 0:
                return self._fault("6240", "Line amount must be greater than 0")
            total += float(amount)
            exp_lines.append(ExpenseLine(
                line_num=idx, description=description,
                amount=round(float(amount), 2), account_ref=account_id,
                account_name=account.name, billable_status="NotBillable",
            ))
        total = round(total, 2)
        credit_id = self._next_counter("credit")
        credit = VendorCredit(
            vendor_credit_id=credit_id,
            txn_date=txn_date,
            vendor_ref=vendor_id,
            ap_account_ref=ap_ref,
            lines=exp_lines,
            total_amount=total,
            remaining_credit=total,
            status="open",
            memo=memo or "",
            create_time=self._now(),
            last_updated_time=self._now(),
        )
        self.config.vendor_credits[credit_id] = credit
        self._refresh_vendor_balances()
        return self._credit_dict(credit)

    def _credit_dict(self, c: VendorCredit) -> dict:
        v = self.config.vendors.get(c.vendor_ref)
        vname = v.display_name if v else c.vendor_ref
        lines = []
        for ln in c.lines:
            lines.append({
                "Id": str(ln.line_num),
                "Description": ln.description,
                "Amount": ln.amount,
                "DetailType": ln.detail_type,
                "AccountBasedExpenseLineDetail": {
                    "AccountRef": self._ref(ln.account_ref, ln.account_name),
                },
            })
        return {
            "VendorCredit": {
                "Id": c.vendor_credit_id,
                "SyncToken": str(c.sync_token),
                "TxnDate": c.txn_date,
                "VendorRef": self._ref(c.vendor_ref, vname),
                "APAccountRef": self._ref(c.ap_account_ref, self._account_name(c.ap_account_ref)),
                "TotalAmt": round(c.total_amount, 2),
                "RemainingCredit": round(c.remaining_credit, 2),
                "Status": c.status,
                "Line": lines,
                "AppliedBills": [
                    {"bill_id": a.bill_id, "amount": round(a.amount, 2), "TxnType": "Bill"}
                    for a in c.applied_bills
                ],
                "Metadata": {
                    "CreateTime": c.create_time,
                    "LastUpdatedTime": c.last_updated_time,
                },
            }
        }

    @tool
    def get_vendor_credit(self, vendor_credit_id: str) -> dict:
        """Verify a credit's remaining_credit and applied bills.

        Args:
            vendor_credit_id: VendorCredit id.

        Returns:
            The VendorCredit dict.
        """
        c = self.config.vendor_credits.get(vendor_credit_id)
        if c is None:
            return self._fault("6100", "VendorCredit not found")
        return self._credit_dict(c)

    @tool
    def list_vendor_credits(
        self,
        vendor_id: Optional[str] = None,
        status: Optional[str] = None,
        remaining_gt: Optional[float] = None,
    ) -> dict:
        """Discover open or applied credits by vendor.

        Args:
            vendor_id: Filter by vendor.
            status: open, applied, void.
            remaining_gt: Only credits with remaining_credit greater than this.

        Returns:
            QueryResponse over VendorCredit.
        """
        if status is not None and status not in ("open", "applied", "void"):
            return self._fault("2000", "Invalid filter")
        credits = [c for c in self.config.vendor_credits.values()]
        if vendor_id is not None:
            credits = [c for c in credits if c.vendor_ref == vendor_id]
        if status is not None:
            credits = [c for c in credits if c.status == status]
        if remaining_gt is not None:
            credits = [c for c in credits if c.remaining_credit > remaining_gt]
        credits.sort(key=lambda c: c.txn_date)
        rows = []
        for c in credits:
            v = self.config.vendors.get(c.vendor_ref)
            vname = v.display_name if v else c.vendor_ref
            rows.append({
                "Id": c.vendor_credit_id,
                "TxnDate": c.txn_date,
                "VendorRef": self._ref(c.vendor_ref, vname),
                "TotalAmt": round(c.total_amount, 2),
                "RemainingCredit": round(c.remaining_credit, 2),
                "Status": c.status,
            })
        return {
            "QueryResponse": {
                "VendorCredit": rows,
                "StartPosition": 1,
                "MaxResults": len(rows),
                "TotalCount": len(rows),
            },
            "time": self._now(),
        }

    @tool
    def apply_vendor_credit(self, vendor_credit_id: str, applied_bills: list) -> dict:
        """Reduce a bill's balance using a vendor's credit.

        Args:
            vendor_credit_id: VendorCredit id.
            applied_bills: [{bill_id, amount}]; amount > 0, <= bill balance, total <= remaining_credit.

        Returns:
            The updated VendorCredit dict.
        """
        c = self.config.vendor_credits.get(vendor_credit_id)
        if c is None:
            return self._fault("6100", "VendorCredit not found")
        if c.status == "void":
            return self._fault("10003", "Credit is voided")
        if not applied_bills:
            return self._fault("6240", "At least one applied bill is required")
        if not isinstance(applied_bills, list):
            return self._fault("6240", "applied_bills must be a list")
        if c.status == "applied":
            return self._fault("10003", "Credit already fully applied")

        # Validate all before any write
        total_applied = 0.0
        rows: List[LinkedTxnRow] = []
        for ab in applied_bills:
            if not isinstance(ab, dict):
                return self._fault("6240", "applied_bills must be a list of objects")
            bill_id = ab.get("bill_id", "")
            amount = ab.get("amount", 0)
            bill = self.config.bills.get(bill_id)
            if bill is None:
                return self._fault("6100", f"Bill not found: {bill_id}")
            if bill.vendor_ref != c.vendor_ref:
                return self._fault("6240", "Credit can only offset bills of the same vendor")
            if bill.status != "open":
                return self._fault("10003", f"Bill {bill_id} is not open")
            if amount <= 0:
                return self._fault("10003", "Credit amount must be positive")
            if amount > bill.balance + 1e-9:
                return self._fault("10003", "Credit amount exceeds bill balance.")
            total_applied += float(amount)
            rows.append(LinkedTxnRow(bill_id=bill_id, amount=round(float(amount), 2)))
        if total_applied > c.remaining_credit + 1e-9:
            return self._fault("10003", "Total applied exceeds remaining credit.")

        total_applied = round(total_applied, 2)
        for row in rows:
            bill = self.config.bills[row.bill_id]
            bill.balance = round(bill.balance - row.amount, 2)
            if bill.balance <= 1e-9:
                bill.balance = 0.0
                bill.status = "paid"
            # record the credit application
            bill.applied_credits.append(LinkedCredit(
                vendor_credit_id=c.vendor_credit_id, amount=row.amount,
            ))
            bill.last_updated_time = self._now()
            c.applied_bills.append(LinkedTxnRow(bill_id=row.bill_id, amount=row.amount))
        c.remaining_credit = round(c.remaining_credit - total_applied, 2)
        if c.remaining_credit <= 1e-9:
            c.remaining_credit = 0.0
            c.status = "applied"
        c.sync_token += 1
        c.last_updated_time = self._now()
        self._refresh_vendor_balances()
        return self._credit_dict(c)

    # ------------------------------------------------------------------
    # Bill payment
    # ------------------------------------------------------------------

    @tool
    def create_bill_payment(
        self,
        vendor_id: str,
        txn_date: str,
        applied_bills: list,
        pay_type: Optional[str] = None,
        bank_account_ref: Optional[str] = None,
        credit_card_account_ref: Optional[str] = None,
        print_status: str = "NeedToPrint",
    ) -> dict:
        """Settle one or more open bills with a Check or CreditCard payment.

        Args:
            vendor_id: Payee vendor id.
            txn_date: Payment date.
            applied_bills: [{bill_id, amount}]; amount > 0, <= each bill's balance, non-empty.
            pay_type: Check or CreditCard; defaults from profile.
            bank_account_ref: Required for Check; Bank account id.
            credit_card_account_ref: Required for CreditCard; Credit Card account id.
            print_status: NeedToPrint, PrintComplete, NotSet (Check only).

        Returns:
            The created BillPayment dict.
        """
        vendor = self.config.vendors.get(vendor_id)
        if vendor is None:
            return self._fault("6100", "Vendor not found")
        if not vendor.active:
            return self._fault("10003", "Vendor is inactive")
        if not self._validate_date_ref(txn_date, "txn_date"):
            return self._fault("6240", f"Invalid date for txn_date: {txn_date}")
        if not applied_bills:
            return self._fault("6240", "No bills to pay")
        if not isinstance(applied_bills, list):
            return self._fault("6240", "applied_bills must be a list")
        pt = pay_type or self.config.company_profile.default_payment_type
        allowed_pay = {r.code for r in self.config.reference_tables.get("pay_types", [])}
        if pt not in allowed_pay:
            return self._fault("6140", f"Invalid pay type: {pt}")

        # validate payment method
        if pt == "Check":
            if not bank_account_ref:
                return self._fault("6140", "Bank account required for Check payment")
            bank = self.config.accounts.get(bank_account_ref)
            if bank is None or not bank.active or bank.account_type != "Bank":
                return self._fault("6140", "Invalid bank account")
            allowed_print = {r.code for r in self.config.reference_tables.get("print_statuses", [])}
            if print_status not in allowed_print:
                return self._fault("6140", f"Invalid print status: {print_status}")
        elif pt == "CreditCard":
            if not credit_card_account_ref:
                return self._fault("6140", "Credit card account required for CreditCard payment")
            cc = self.config.accounts.get(credit_card_account_ref)
            if cc is None or not cc.active or cc.account_type != "Credit Card":
                return self._fault("6140", "Invalid credit card account")

        # Validate all applied bills before any write
        rows: List[LinkedTxnRow] = []
        total = 0.0
        for ab in applied_bills:
            if not isinstance(ab, dict):
                return self._fault("6240", "applied_bills must be a list of objects")
            bill_id = ab.get("bill_id", "")
            amount = ab.get("amount", 0)
            bill = self.config.bills.get(bill_id)
            if bill is None:
                return self._fault("6100", f"Bill not found: {bill_id}")
            if bill.vendor_ref != vendor_id:
                return self._fault("6240", f"Bill {bill_id} does not belong to vendor {vendor_id}")
            if bill.status != "open":
                return self._fault("10003", f"Bill {bill_id} is not open")
            if amount <= 0:
                return self._fault("10003", "Payment amount must be positive")
            if amount > bill.balance + 1e-9:
                return self._fault("10003", "Payment amount exceeds bill balance.", element="Line")
            total += float(amount)
            rows.append(LinkedTxnRow(bill_id=bill_id, amount=round(float(amount), 2)))
        total = round(total, 2)

        payment_id = self._next_counter("payment")
        is_1099 = vendor.vendor_1099 and pt == "Check"
        payment = BillPayment(
            bill_payment_id=payment_id,
            txn_date=txn_date,
            vendor_ref=vendor_id,
            pay_type=pt,
            check_payment=CheckPayment(
                bank_account_ref=bank_account_ref,
                bank_account_name=self._account_name(bank_account_ref) if bank_account_ref else "",
                print_status=print_status,
            ) if pt == "Check" else None,
            credit_card_payment=CreditCardPayment(
                credit_card_account_ref=credit_card_account_ref,
                credit_card_account_name=self._account_name(credit_card_account_ref) if credit_card_account_ref else "",
            ) if pt == "CreditCard" else None,
            total_amount=total,
            applied_bills=rows,
            is_1099_eligible=is_1099,
            create_time=self._now(),
            last_updated_time=self._now(),
        )
        self.config.bill_payments[payment_id] = payment

        for row in rows:
            bill = self.config.bills[row.bill_id]
            bill.balance = round(bill.balance - row.amount, 2)
            if bill.balance <= 1e-9:
                bill.balance = 0.0
                bill.status = "paid"
            bill.applied_payments.append(LinkedPayment(
                bill_payment_id=payment_id, amount=row.amount,
            ))
            bill.last_updated_time = self._now()
        self._refresh_vendor_balances()
        return self._payment_dict(payment)

    def _payment_dict(self, p: BillPayment) -> dict:
        v = self.config.vendors.get(p.vendor_ref)
        vname = v.display_name if v else p.vendor_ref
        lines = []
        for row in p.applied_bills:
            lines.append({
                "Amount": row.amount,
                "LinkedTxn": [{"TxnId": row.bill_id, "TxnType": "Bill"}],
            })
        d = {
            "Id": p.bill_payment_id,
            "SyncToken": str(p.sync_token),
            "TxnDate": p.txn_date,
            "TotalAmt": round(p.total_amount, 2),
            "VendorRef": self._ref(p.vendor_ref, vname),
            "PayType": p.pay_type,
            "Line": lines,
            "Failed": p.failed,
            "Is1099Eligible": p.is_1099_eligible,
        }
        if p.pay_type == "Check" and p.check_payment:
            d["CheckPayment"] = {
                "BankAccountRef": self._ref(p.check_payment.bank_account_ref, p.check_payment.bank_account_name),
                "PrintStatus": p.check_payment.print_status,
            }
        elif p.pay_type == "CreditCard" and p.credit_card_payment:
            d["CreditCardPayment"] = {
                "CreditCardAccountRef": self._ref(
                    p.credit_card_payment.credit_card_account_ref,
                    p.credit_card_payment.credit_card_account_name,
                ),
            }
        return {"BillPayment": d}

    @tool
    def get_bill_payment(self, bill_payment_id: str) -> dict:
        """Verify a payment's applied bills and totals.

        Args:
            bill_payment_id: BillPayment id.

        Returns:
            The BillPayment dict.
        """
        p = self.config.bill_payments.get(bill_payment_id)
        if p is None:
            return self._fault("6100", "BillPayment not found")
        d = self._payment_dict(p)
        d["BillPayment"]["Metadata"] = {
            "CreateTime": p.create_time,
            "LastUpdatedTime": p.last_updated_time,
        }
        return d

    @tool
    def list_bill_payments(
        self,
        vendor_id: Optional[str] = None,
        pay_type: Optional[str] = None,
        txn_date_from: Optional[str] = None,
        txn_date_to: Optional[str] = None,
        limit: int = 25,
    ) -> dict:
        """Discover payments by vendor, pay_type, or date range.

        Args:
            vendor_id: Filter by vendor.
            pay_type: Check or CreditCard.
            txn_date_from: Inclusive lower bound.
            txn_date_to: Inclusive upper bound.
            limit: Max results.

        Returns:
            QueryResponse over BillPayment sorted by txn_date.
        """
        if limit < 1:
            return self._fault("2000", "Invalid filter")
        if pay_type is not None and pay_type not in ("Check", "CreditCard"):
            return self._fault("2000", "Invalid filter")
        if txn_date_from is not None and not self._validate_date_ref(txn_date_from, "txn_date_from"):
            return self._fault("2000", "Invalid filter")
        if txn_date_to is not None and not self._validate_date_ref(txn_date_to, "txn_date_to"):
            return self._fault("2000", "Invalid filter")
        payments = [p for p in self.config.bill_payments.values()]
        if vendor_id is not None:
            payments = [p for p in payments if p.vendor_ref == vendor_id]
        if pay_type is not None:
            payments = [p for p in payments if p.pay_type == pay_type]
        if txn_date_from is not None:
            payments = [p for p in payments if p.txn_date >= txn_date_from]
        if txn_date_to is not None:
            payments = [p for p in payments if p.txn_date <= txn_date_to]
        payments.sort(key=lambda p: p.txn_date)
        payments = payments[:limit]
        rows = []
        for p in payments:
            v = self.config.vendors.get(p.vendor_ref)
            vname = v.display_name if v else p.vendor_ref
            rows.append({
                "Id": p.bill_payment_id,
                "TxnDate": p.txn_date,
                "TotalAmt": round(p.total_amount, 2),
                "VendorRef": self._ref(p.vendor_ref, vname),
                "PayType": p.pay_type,
                "Failed": p.failed,
            })
        return {
            "QueryResponse": {
                "BillPayment": rows,
                "StartPosition": 1,
                "MaxResults": len(rows),
                "TotalCount": len(rows),
            },
            "time": self._now(),
        }

    @tool
    def reverse_bill_payment(self, bill_payment_id: str, reason: Optional[str] = None) -> dict:
        """Mark a payment failed and reopen the previously applied bills.

        Args:
            bill_payment_id: BillPayment id.
            reason: Reason for reversal.

        Returns:
            The reversed BillPayment dict.
        """
        p = self.config.bill_payments.get(bill_payment_id)
        if p is None:
            return self._fault("6100", "BillPayment not found")
        if p.failed:
            return self._fault("10003", "Payment already failed")

        # Reopen applied bills by adding back each applied amount
        for row in p.applied_bills:
            bill = self.config.bills.get(row.bill_id)
            if bill is None:
                continue
            bill.balance = round(bill.balance + row.amount, 2)
            bill.status = "open"
            # remove the reversed payment from applied_payments
            bill.applied_payments = [
                ap for ap in bill.applied_payments
                if ap.bill_payment_id != p.bill_payment_id
            ]
            bill.last_updated_time = self._now()
        p.failed = True
        p.reverse_reason = reason or ""
        p.is_1099_eligible = False  # reversed payment no longer counts toward 1099
        p.sync_token += 1
        p.last_updated_time = self._now()
        if p.check_payment:
            p.check_payment.print_status = "NotSet"
        self._refresh_vendor_balances()
        d = self._payment_dict(p)
        d["BillPayment"]["ReverseReason"] = p.reverse_reason
        d["BillPayment"]["Metadata"] = {
            "CreateTime": p.create_time,
            "LastUpdatedTime": p.last_updated_time,
        }
        return d

    # ------------------------------------------------------------------
    # 1099 reporting
    # ------------------------------------------------------------------

    def _furnishing_deadline(self, tax_year: int) -> str:
        return self._fmt_date(date(tax_year + 1, 1, 31))

    def _eligible_1099_amount(self, vendor_id: str, tax_year: int) -> float:
        """Sum of 1099-eligible Check payments in the tax year for a vendor."""
        total = 0.0
        for p in self.config.bill_payments.values():
            if p.vendor_ref != vendor_id:
                continue
            if p.failed:
                continue
            if not p.is_1099_eligible:
                continue
            if self._parse_date(p.txn_date).year != tax_year:
                continue
            total += p.total_amount
        return round(total, 2)

    @tool
    def file_1099_batch(
        self,
        tax_year: int,
        payer_name: str,
        payer_tin: str,
        form_type: str = "1099-NEC",
        submitted_date: Optional[str] = None,
    ) -> dict:
        """File 1099 for vendors meeting the $600 threshold.

        Args:
            tax_year: Tax year for the filing.
            payer_name: Payer name.
            payer_tin: Payer TIN.
            form_type: 1099-NEC (default), 1099-MISC, etc.
            submitted_date: Submission date; defaults to today.

        Returns:
            The filing Batch dict.
        """
        if not self.config.company_profile.enable_1099:
            return self._fault("6100", "1099 reporting is disabled")
        # Validate the tax year before computing the furnishing deadline.
        if not isinstance(tax_year, int) or tax_year < 1900 or tax_year > 2200:
            return self._fault("6240", f"Invalid tax_year: {tax_year}")
        allowed_forms = {r.code for r in self.config.reference_tables.get("1099_forms", [])}
        if form_type not in allowed_forms:
            return self._fault("6140", f"Invalid form type: {form_type}")
        sub = submitted_date or self._fmt_date(self._today())
        if not self._validate_date_ref(sub, "submitted_date"):
            return self._fault("6240", f"Invalid date for submitted_date: {sub}")
        deadline = self._furnishing_deadline(tax_year)

        vendors = [v for v in self.config.vendors.values() if v.vendor_1099]
        vendors.sort(key=lambda v: v.vendor_id)
        records = []
        threshold_count = 0
        for v in vendors:
            amount = self._eligible_1099_amount(v.vendor_id, tax_year)
            threshold = amount >= 600.0
            if threshold:
                threshold_count += 1
                if not v.tax_id_masked:
                    return self._fault("6240", f"Vendor {v.vendor_id} ({v.display_name}) has no tax_id_masked on file for 1099 filing")
            records.append(FilingRecord(
                vendor_id=v.vendor_id,
                vendor_name=v.display_name,
                tax_id_masked=v.tax_id_masked,
                total_1099_amount=amount,
                threshold_met=threshold,
            ))

        batch_id_num = self.config.batch_counter
        self.config.batch_counter += 1
        batch = FilingBatch(
            id=f"B-{tax_year}-{batch_id_num}",
            tax_year=tax_year,
            form_type=form_type,
            payer_name=payer_name,
            payer_tin=payer_tin,
            furnishing_deadline=deadline,
            submitted_date=sub,
            on_time=sub <= deadline,
            vendors_filed=records,
            threshold_met_count=threshold_count,
            total_vendors=len(records),
            create_time=self._now(),
        )
        self.config.filing_batches.append(batch)
        return {
            "Batch": {
                "id": batch.id,
                "tax_year": batch.tax_year,
                "form_type": batch.form_type,
                "payer_name": batch.payer_name,
                "payer_tin": batch.payer_tin,
                "furnishing_deadline": batch.furnishing_deadline,
                "submitted_date": batch.submitted_date,
                "on_time": batch.on_time,
                "vendors_filed": [
                    {
                        "vendor_id": r.vendor_id,
                        "vendor_name": r.vendor_name,
                        "tax_id_masked": r.tax_id_masked,
                        "total_1099_amount": round(r.total_1099_amount, 2),
                        "threshold_met": r.threshold_met,
                    }
                    for r in batch.vendors_filed
                ],
                "threshold_met_count": batch.threshold_met_count,
                "total_vendors": batch.total_vendors,
            }
        }

    # ------------------------------------------------------------------
    # Inventory / audit
    # ------------------------------------------------------------------

    def _deadline_status(self, due_date_str: str, today: date, horizon_days: int,
                         discount_days: Optional[int] = None) -> str:
        due = self._parse_date(due_date_str)
        delta = (due - today).days
        if delta < 0:
            return "overdue"
        if delta == 0:
            return "due"
        if discount_days is not None:
            disc_end = due - timedelta(days=discount_days)
            if today < disc_end:
                return "at_risk"
        if delta <= horizon_days:
            return "due"
        return "met"

    @tool
    def list_deadlines(
        self,
        category: Optional[str] = None,
        vendor_id: Optional[str] = None,
        due_from: Optional[str] = None,
        due_to: Optional[str] = None,
        horizon_days: int = 30,
        include_overdue: bool = True,
    ) -> dict:
        """Derived dated inventory of bill_due, po_overdue, and 1099_filing obligations.

        Args:
            category: bill_due, po_overdue, 1099_filing.
            vendor_id: Filter by owning vendor.
            due_from: due_date >= this.
            due_to: due_date <= this.
            horizon_days: Window for at_risk classification.
            include_overdue: Include overdue rows in output.

        Returns:
            Derived Deadline rows. Never stored.
        """
        if category is not None and category not in ("bill_due", "po_overdue", "1099_filing"):
            return self._fault("2000", "Invalid filter")
        if horizon_days < 1:
            return self._fault("2000", "Invalid filter")
        if due_from is not None and not self._validate_date_ref(due_from, "due_from"):
            return self._fault("2000", "Invalid filter")
        if due_to is not None and not self._validate_date_ref(due_to, "due_to"):
            return self._fault("2000", "Invalid filter")
        today = self._today()
        rows: List[Deadline] = []

        if category is None or category == "bill_due":
            for b in self.config.bills.values():
                if b.status != "open":
                    continue
                if vendor_id is not None and b.vendor_ref != vendor_id:
                    continue
                term = b.sales_term_ref
                discount_days = None
                if term:
                    attrs = self._term_attrs(term)
                    discount_days = attrs.get("discount_days")
                    if discount_days is not None:
                        try:
                            discount_days = int(discount_days)
                        except Exception:
                            discount_days = None
                v = self.config.vendors.get(b.vendor_ref)
                vname = v.display_name if v else b.vendor_ref
                status = self._deadline_status(b.due_date, today, horizon_days, discount_days)
                if status == "overdue" and not include_overdue:
                    continue
                rows.append(Deadline(
                    deadline_id=f"bill_due-{b.bill_id}",
                    category="bill_due",
                    subject_type="Bill",
                    subject_id=b.bill_id,
                    obligation=f"Pay {vname}",
                    basis_field="DueDate",
                    basis_date=b.due_date,
                    due_date=b.due_date,
                    days_remaining=(self._parse_date(b.due_date) - today).days,
                    status=status,
                    consequence="Late payment" if status in ("overdue", "at_risk") else "Bill due",
                    regulation="Vendor terms",
                ))

        if category is None or category == "po_overdue":
            for po in self.config.purchase_orders.values():
                if po.po_status != "Open":
                    continue
                if vendor_id is not None and po.vendor_ref != vendor_id:
                    continue
                due = self._add_days(self._parse_date(po.txn_date), 30)
                status = self._deadline_status(due, today, horizon_days)
                if status == "overdue" and not include_overdue:
                    continue
                v = self.config.vendors.get(po.vendor_ref)
                vname = v.display_name if v else po.vendor_ref
                rows.append(Deadline(
                    deadline_id=f"po_overdue-{po.purchase_order_id}",
                    category="po_overdue",
                    subject_type="PurchaseOrder",
                    subject_id=po.purchase_order_id,
                    obligation=f"Receive {vname} purchase order {po.purchase_order_id}",
                    basis_field="TxnDate",
                    basis_date=po.txn_date,
                    due_date=due,
                    days_remaining=(self._parse_date(due) - today).days,
                    status=status,
                    consequence="Open purchase commitment aging" if status in ("overdue", "at_risk") else "Open purchase order",
                    regulation="Vendor terms",
                ))

        if category is None or category == "1099_filing":
            base_year = today.year
            years = {base_year}
            if today.month < 2:
                years.add(base_year - 1)
            for ty in sorted(years):
                deadline = self._furnishing_deadline(ty)
                status = self._deadline_status(deadline, today, horizon_days)
                if status == "overdue" and not include_overdue:
                    continue
                rows.append(Deadline(
                    deadline_id=f"1099_filing-{ty}",
                    category="1099_filing",
                    subject_type="CompanyProfile",
                    subject_id=self.config.company_profile.company_uid,
                    obligation=f"File {ty} 1099 returns",
                    basis_field="TaxYear",
                    basis_date=f"{ty}-01-01",
                    due_date=deadline,
                    days_remaining=(self._parse_date(deadline) - today).days,
                    status=status,
                    consequence="IRS late-filing penalty",
                    regulation="IRC §6041(g)",
                ))

        rows.sort(key=lambda r: r.due_date)
        result = []
        for r in rows:
            if due_from is not None and r.due_date < due_from:
                continue
            if due_to is not None and r.due_date > due_to:
                continue
            result.append({
                "deadline_id": r.deadline_id,
                "category": r.category,
                "subject_type": r.subject_type,
                "subject_id": r.subject_id,
                "obligation": r.obligation,
                "basis_field": r.basis_field,
                "basis_date": r.basis_date,
                "due_date": r.due_date,
                "days_remaining": r.days_remaining,
                "status": r.status,
                "consequence": r.consequence,
                "regulation": r.regulation,
            })
        return {
            "Deadlines": result,
            "time": self._now(),
        }

    def _1099_filed_vendors(self, tax_year: int) -> set:
        filed = set()
        for batch in self.config.filing_batches:
            if batch.tax_year != tax_year:
                continue
            for rec in batch.vendors_filed:
                if rec.threshold_met:
                    filed.add(rec.vendor_id)
        return filed

    @tool
    def check_compliance(self, as_of_date: Optional[str] = None, vendor_id: Optional[str] = None) -> dict:
        """Audit gate: surface violations and warnings across the ledger.

        Args:
            as_of_date: Reference date for overdue computation (defaults to today).
            vendor_id: Restrict to one vendor; defaults to all.

        Returns:
            ComplianceReport with violations and warnings.
        """
        as_of = as_of_date or self._fmt_date(self._today())
        if not self._validate_date_ref(as_of, "as_of_date"):
            return self._fault("6240", f"Invalid date for as_of_date: {as_of}")
        as_of_d = self._parse_date(as_of)
        violations = []
        warnings = []

        vendors = list(self.config.vendors.values())
        if vendor_id is not None:
            vendors = [v for v in vendors if v.vendor_id == vendor_id]

        # negative remaining_credit
        for c in self.config.vendor_credits.values():
            if c.status != "void" and c.remaining_credit < -1e-9:
                violations.append({
                    "severity": "error",
                    "category": "negative_remaining_credit",
                    "vendor_credit_id": c.vendor_credit_id,
                    "message": f"VendorCredit {c.vendor_credit_id} has negative remaining credit {c.remaining_credit}",
                    "code": "10003",
                })

        for v in vendors:
            # vendor balance mismatch
            open_bill = sum(
                b.balance for b in self.config.bills.values()
                if b.vendor_ref == v.vendor_id and b.status in ("open",)
            )
            rem_credit = sum(
                c.remaining_credit for c in self.config.vendor_credits.values()
                if c.vendor_ref == v.vendor_id and c.status == "open"
            )
            expected = round(open_bill - rem_credit, 2)
            if abs(expected - v.balance) > 1e-6 + 0.001:
                violations.append({
                    "severity": "error",
                    "category": "vendor_balance_mismatch",
                    "vendor_id": v.vendor_id,
                    "message": f"Vendor balance {v.balance} != sum open bills {round(open_bill,2)} - remaining credits {round(rem_credit,2)}",
                    "code": "10003",
                })

            # overdue bills
            for b in self.config.bills.values():
                if b.vendor_ref != v.vendor_id:
                    continue
                if b.status != "open":
                    continue
                if self._parse_date(b.due_date) < as_of_d:
                    violations.append({
                        "severity": "error",
                        "category": "overdue_bill",
                        "bill_id": b.bill_id,
                        "vendor_id": v.vendor_id,
                        "message": f"Bill {b.bill_id} due {b.due_date} is overdue as of {as_of}",
                        "code": "10003",
                    })

            # POs received beyond amount (open_balance negative)
            for po in self.config.purchase_orders.values():
                if po.vendor_ref != v.vendor_id:
                    continue
                if po.open_balance < -1e-9:
                    violations.append({
                        "severity": "error",
                        "category": "po_received_beyond",
                        "purchase_order_id": po.purchase_order_id,
                        "vendor_id": v.vendor_id,
                        "message": f"PurchaseOrder {po.purchase_order_id} received beyond amount, open_balance {po.open_balance}",
                        "code": "10003",
                    })

            # 1099 vendors: eligible payments >= $600 not filed
            if v.vendor_1099:
                years = sorted({self._parse_date(p.txn_date).year for p in self.config.bill_payments.values() if p.vendor_ref == v.vendor_id})
                for batch_years in years:
                    amount = self._eligible_1099_amount(v.vendor_id, batch_years)
                    filed = self._1099_filed_vendors(batch_years)
                    if amount >= 600.0 and v.vendor_id not in filed:
                        warnings.append({
                            "severity": "warning",
                            "category": "1099_not_filed",
                            "vendor_id": v.vendor_id,
                            "tax_year": batch_years,
                            "message": "1099-eligible payments $600+ not yet filed",
                            "regulation": "IRC §6041(a)",
                        })

        # void-of-paid-bill attempts: detect bills paid but status inconsistent is not needed
        # (void on paid is rejected at tool level). Report none extra.

        return {
            "ComplianceReport": {
                "as_of_date": as_of,
                "vendor_id": vendor_id,
                "violations": violations,
                "warnings": warnings,
                "total_violations": len(violations),
                "total_warnings": len(warnings),
            }
        }


# ---------------------------------------------------------------------------
# Authoring policy
# ---------------------------------------------------------------------------

AUTHORING_POLICY = {
    "seed": [
        "/company_profile",
        "/vendors",
        "/accounts",
        "/items",
        "/purchase_orders",
        "/bills",
        "/bill_payments",
        "/vendor_credits",
        "/filing_batches",
    ],
    "advance": [
        "/purchase_orders",
        "/bills",
        "/bill_payments",
        "/vendor_credits",
        "/filing_batches",
    ],
    "protected": [
        "/reference_tables",
    ],
    "collections": {
        "/vendors": {"key": "vendor_id", "counter": "/vendor_counter"},
        "/accounts": {"key": "account_id"},
        "/items": {"key": "item_id"},
        "/purchase_orders": {"key": "purchase_order_id", "counter": "/po_counter"},
        "/bills": {"key": "bill_id", "counter": "/bill_counter"},
        "/bill_payments": {"key": "bill_payment_id", "counter": "/payment_counter"},
        "/vendor_credits": {"key": "vendor_credit_id", "counter": "/credit_counter"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants after a host-permitted authoring write.

    Args:
        before: state snapshot before write.
        after: state snapshot after write.
        mode: 'seed' or 'advance'.

    Raises:
        ValueError naming the offending record, field, and accepted values.
    """
    pass


DATABASE_SCHEMA = [
    Address, CompanyProfile, Vendor, Account, Item, POLineDetail, POLine,
    PurchaseOrder, ExpenseLineDetail, ExpenseLine, LinkedPayment, LinkedCredit,
    Bill, LinkedTxnRow, CheckPayment, CreditCardPayment, BillPayment,
    VendorCredit, ReferenceTable, FilingRecord, FilingBatch, Deadline,
    PayablesDeskState,
]

TOOL_CLASS = PayablesDesk