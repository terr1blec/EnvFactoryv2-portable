from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Union
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Nested / helper models
# ---------------------------------------------------------------------------

class StatusTransitions(BaseModel):
    """Timestamps for invoice status changes."""
    finalized_at: Optional[int] = Field(default=None, description="Unix timestamp when finalized")
    paid_at: Optional[int] = Field(default=None, description="Unix timestamp when paid")
    voided_at: Optional[int] = Field(default=None, description="Unix timestamp when voided")
    marked_uncollectible_at: Optional[int] = Field(default=None, description="Unix timestamp when marked uncollectible")
    sent_at: Optional[int] = Field(default=None, description="Unix timestamp when sent")


class Period(BaseModel):
    """Service period with start and end timestamps."""
    start: int = Field(default=0, description="Start Unix timestamp")
    end: int = Field(default=0, description="End Unix timestamp")


class InvoiceLineItem(BaseModel):
    """A line item on a finalized invoice (read-only)."""
    id: str = Field(..., description="Unique identifier, prefix 'il_'")
    invoice: str = Field(..., description="ID of parent invoice")
    amount: int = Field(..., description="Amount in cents")
    currency: str = Field(default="usd", description="Currency code")
    description: Optional[str] = Field(default=None, description="Item description")
    quantity: int = Field(default=1, ge=0, description="Quantity")
    period: Period = Field(default_factory=lambda: Period(start=0, end=0), description="Service period")
    discountable: bool = Field(default=True, description="Whether discounts can apply")
    type: str = Field(default="invoiceitem", description="'invoiceitem' or 'subscription'")
    proration: bool = Field(default=False, description="Whether this is a proration")


class InvoiceItem(BaseModel):
    """A pending invoice item that can be added to a draft invoice."""
    id: str = Field(..., description="Unique identifier, prefix 'ii_'")
    customer: str = Field(..., description="Customer ID")
    invoice: Optional[str] = Field(default=None, description="Invoice ID if attached; null if pending")
    currency: str = Field(default="usd", description="Currency code")
    amount: int = Field(..., description="Amount in cents (can be negative)")
    description: Optional[str] = Field(default=None, description="Description, max 500 chars")
    quantity: int = Field(default=1, ge=0, description="Quantity")
    discountable: bool = Field(default=True, description="Whether discounts can apply")
    period: Period = Field(default_factory=lambda: Period(start=0, end=0), description="Service period")
    metadata: Dict[str, str] = Field(default={}, description="Key-value store")
    date: int = Field(default=0, description="Unix timestamp of creation")
    finalized: bool = Field(default=False, description="Whether a finalized invoice references this item")
    line_item_id: Optional[str] = Field(default=None, description="ID of the InvoiceLineItem created from this item")


class CreditNoteLineItem(BaseModel):
    """A line item within a credit note."""
    id: str = Field(..., description="Unique identifier, prefix 'cnli_'")
    credit_note: str = Field(..., description="ID of parent credit note")
    type: str = Field(default="custom_line_item", description="'invoice_line_item' or 'custom_line_item'")
    invoice_line_item: Optional[str] = Field(default=None, description="Invoice line item being credited")
    amount: int = Field(..., description="Gross amount being credited in cents")
    description: Optional[str] = Field(default=None, description="Description")
    quantity: Optional[int] = Field(default=None, description="Quantity being credited")
    unit_amount: Optional[int] = Field(default=None, description="Unit price")


class CreditNote(BaseModel):
    """A document that decreases the amount of an open or paid invoice."""
    id: str = Field(..., description="Unique identifier, prefix 'cn_'")
    invoice: str = Field(..., description="Invoice ID")
    customer: str = Field(..., description="Customer ID")
    currency: str = Field(default="usd", description="Currency code")
    amount: int = Field(..., gt=0, description="Total credit amount in cents")
    status: str = Field(default="issued", description="'issued' or 'void'")
    type: str = Field(default="pre_payment", description="'pre_payment' or 'post_payment'")
    reason: Optional[str] = Field(default=None, description="Reason for issuing")
    memo: Optional[str] = Field(default=None, description="Customer-facing memo, max 500 chars")
    refund_amount: int = Field(default=0, ge=0, description="Amount refunded to payment method")
    credit_amount: int = Field(default=0, ge=0, description="Amount credited to customer balance")
    out_of_band_amount: int = Field(default=0, ge=0, description="Amount credited outside Stripe")
    subtotal: int = Field(default=0, description="Amount excluding tax")
    total: int = Field(default=0, description="Total including tax")
    number: str = Field(default="", description="Auto-generated credit note number")
    lines: List[CreditNoteLineItem] = Field(default=[], description="Line items in the credit note")
    voided_at: Optional[int] = Field(default=None, description="Unix timestamp when voided")
    metadata: Dict[str, str] = Field(default={}, description="Key-value store")
    created: int = Field(default=0, description="Unix timestamp of creation")


class Invoice(BaseModel):
    """Core entity — a statement of amounts owed by a customer."""
    id: str = Field(..., description="Unique identifier, prefix 'in_'")
    customer: str = Field(..., description="ID of the Customer being billed")
    currency: str = Field(default="usd", description="Three-letter ISO currency code")
    status: str = Field(default="draft", description="Lifecycle status")
    amount_due: int = Field(default=0, ge=0, description="Final amount due in cents")
    amount_paid: int = Field(default=0, ge=0, description="Amount paid so far in cents")
    amount_remaining: int = Field(default=0, ge=0, description="Difference amount_due - amount_paid")
    amount_overpaid: int = Field(default=0, ge=0, description="Amount overpaid, credited to customer balance")
    subtotal: int = Field(default=0, description="Sum of line item amounts before discounts/taxes")
    total: int = Field(default=0, description="Total after discounts and taxes")
    starting_balance: int = Field(default=0, description="Customer credit balance applied")
    ending_balance: Optional[int] = Field(default=None, description="Customer credit balance after this invoice")
    collection_method: str = Field(default="charge_automatically", description="'charge_automatically' or 'send_invoice'")
    auto_advance: bool = Field(default=False, description="Whether Stripe auto-advances")
    description: Optional[str] = Field(default=None, description="Memo visible to customer, max 500 chars")
    due_date: Optional[int] = Field(default=None, description="Unix timestamp when payment is due")
    days_until_due: Optional[int] = Field(default=None, description="Days until due (for send_invoice)")
    statement_descriptor: Optional[str] = Field(default=None, description="Bank statement descriptor, max 22 chars")
    footer: Optional[str] = Field(default=None, description="Footer text on invoice")
    hosted_invoice_url: Optional[str] = Field(default=None, description="URL for the hosted invoice page")
    invoice_pdf: Optional[str] = Field(default=None, description="URL for invoice PDF")
    number: Optional[str] = Field(default=None, description="Invoice number assigned on finalize")
    payment_intent: Optional[str] = Field(default=None, description="ID of the PaymentIntent created on finalize")
    charge: Optional[str] = Field(default=None, description="ID of the latest Charge")
    status_transitions: StatusTransitions = Field(default_factory=StatusTransitions, description="Status change timestamps")
    post_payment_credit_notes_amount: int = Field(default=0, ge=0, description="Total credit note amount after payment")
    pre_payment_credit_notes_amount: int = Field(default=0, ge=0, description="Total credit note amount before payment")
    billing_reason: str = Field(default="manual", description="Reason for creation")
    attempt_count: int = Field(default=0, ge=0, description="Number of payment attempts")
    attempted: bool = Field(default=False, description="Whether any payment attempt was made")
    default_payment_method: Optional[str] = Field(default=None, description="Default payment method")
    default_tax_rates: List[str] = Field(default=[], description="Tax rate IDs")
    discounts: List[str] = Field(default=[], description="Discount IDs")
    custom_fields: Optional[List[Dict[str, str]]] = Field(default=None, description="Custom fields, up to 4")
    metadata: Dict[str, str] = Field(default={}, description="Key-value store, max 50 keys")
    lines: List[InvoiceLineItem] = Field(default=[], description="Line items on the invoice")
    customer_name: Optional[str] = Field(default=None, description="Customer name at time of finalization")
    customer_email: Optional[str] = Field(default=None, description="Customer email at time of finalization")
    customer_phone: Optional[str] = Field(default=None, description="Customer phone at time of finalization")
    customer_address: Optional[Dict[str, str]] = Field(default=None, description="Customer address at time of finalization")
    payment_intent_status: Optional[str] = Field(default=None, description="Status of the associated PaymentIntent")
    created: int = Field(default=0, description="Unix timestamp of creation")


# ---------------------------------------------------------------------------
# Customer representation (simplified, shared with StripePaymentIntents)
# ---------------------------------------------------------------------------

class Customer(BaseModel):
    """A simplified customer record used for invoicing."""
    id: str = Field(..., description="Customer ID")
    name: str = Field(default="", description="Customer name")
    email: Optional[str] = Field(default=None, description="Customer email")
    phone: Optional[str] = Field(default=None, description="Customer phone")
    address: Optional[Dict[str, str]] = Field(default=None, description="Customer address")
    currency: str = Field(default="usd", description="Customer default currency")
    balance: int = Field(default=0, description="Customer credit balance in cents")


# ---------------------------------------------------------------------------
# Main scenario model
# ---------------------------------------------------------------------------

class StripeInvoicingScenario(BaseModel):
    """Top-level scenario model holding the full Stripe Invoicing state."""
    current_time: int = Field(default=1700000000, description="Current Unix timestamp")
    next_id_counter: int = Field(default=1, description="Counter for generating sequential IDs")

    # Customers (reference data + any created)
    customers: Dict[str, Customer] = Field(default={
        "cus_test_invoice1": Customer(id="cus_test_invoice1", name="Acme Corp", email="billing@acme.com", currency="usd"),
        "cus_test_invoice2": Customer(id="cus_test_invoice2", name="Globe Widgets", email="accounts@globewidgets.io", currency="usd"),
        "cus_test_invoice3": Customer(id="cus_test_invoice3", name="TechStart Inc", email="finance@techstart.co", currency="usd"),
        "cus_test_invoice4": Customer(id="cus_test_invoice4", name="GreenLeaf Organics", email="orders@greenleaf.com", currency="usd"),
        "cus_test_invoice5": Customer(id="cus_test_invoice5", name="NorthStar Consulting", email="invoices@northstar.consulting", currency="usd"),
        "cus_test_invoice6": Customer(id="cus_test_invoice6", name="Blue Ocean Retail", email="ap@blueoceanretail.com", currency="eur"),
        "cus_test_invoice7": Customer(id="cus_test_invoice7", name="Peak Fitness LLC", email="billing@peakfitness.com", currency="usd"),
        "cus_test_invoice8": Customer(id="cus_test_invoice8", name="Quantum Devices Ltd", email="finance@quantumdevices.co.uk", currency="gbp"),
        "cus_test_invoice9": Customer(id="cus_test_invoice9", name="SunBelt Properties", email="accounting@sunbeltprop.com", currency="usd"),
        "cus_test_invoice10": Customer(id="cus_test_invoice10", name="Alpine Software GmbH", email="rechnungen@alpine-software.de", currency="eur"),
    }, description="Customer records")

    # Invoices
    invoices: Dict[str, Invoice] = Field(default={}, description="Invoices keyed by ID")

    # Invoice items (pending or attached to draft invoices)
    invoice_items: Dict[str, InvoiceItem] = Field(default={}, description="Invoice items keyed by ID")

    # Credit notes
    credit_notes: Dict[str, CreditNote] = Field(default={}, description="Credit notes keyed by ID")

    # Supported currencies with min charge amounts (in cents)
    supported_currencies: Dict[str, int] = Field(default={
        "usd": 50, "eur": 50, "gbp": 30, "cad": 50, "aud": 50,
        "jpy": 50, "chf": 50, "sek": 300, "nok": 300, "dkk": 250,
        "nzd": 50, "sgd": 50, "hkd": 50, "inr": 50,
    }, description="Supported currencies with minimum charge amounts (cents)")


DATABASE_SCHEMA = [
    StatusTransitions, Period, InvoiceLineItem, InvoiceItem,
    CreditNoteLineItem, CreditNote, Invoice, Customer,
    StripeInvoicingScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class StripeInvoicing:
    """Stripe Invoicing API environment.

    Faithful reproduction of Stripe's /v1/invoices, /v1/invoiceitems,
    and /v1/credit_notes endpoints with the complete invoice lifecycle.
    """

    def __init__(self, config: dict):
        self.config = StripeInvoicingScenario(**config)
        self._ensure_seeded_data()

    def _ensure_seeded_data(self):
        """Seed the environment with sample invoices and invoice items."""
        if self.config.invoices:
            return  # Already seeded

        now = self.config.current_time
        cust1 = "cus_test_invoice1"
        cust2 = "cus_test_invoice2"
        cust3 = "cus_test_invoice3"
        cust4 = "cus_test_invoice4"
        cust5 = "cus_test_invoice5"
        cust6 = "cus_test_invoice6"
        cust7 = "cus_test_invoice7"
        cust8 = "cus_test_invoice8"
        cust9 = "cus_test_invoice9"
        cust10 = "cus_test_invoice10"

        # Seed invoice items
        seed_items = [
            {"id": "ii_seed_001", "customer": cust1, "amount": 2999, "description": "Web Development - Monthly Retainer", "date": now - 86400 * 30, "invoice": "in_seed_001", "finalized": True, "line_item_id": "il_seed_001"},
            {"id": "ii_seed_002", "customer": cust1, "amount": 5000, "description": "Server Hosting - Q2", "date": now - 86400 * 30, "invoice": "in_seed_001", "finalized": True, "line_item_id": "il_seed_002"},
            {"id": "ii_seed_003", "customer": cust2, "amount": 1499, "description": "Widget Pro License (x5)", "date": now - 86400 * 30, "invoice": "in_seed_004", "finalized": True, "line_item_id": "il_seed_007"},
            {"id": "ii_seed_004", "customer": cust3, "amount": 9900, "description": "SaaS Subscription - Annual", "date": now - 86400 * 30, "invoice": "in_seed_002", "finalized": True, "line_item_id": "il_seed_003"},
            {"id": "ii_seed_005", "customer": cust3, "amount": 2500, "description": "Onboarding Fee", "date": now - 86400 * 30, "invoice": "in_seed_002", "finalized": True, "line_item_id": "il_seed_004"},
            {"id": "ii_seed_006", "customer": cust4, "amount": 4500, "description": "Organic Produce Box - Monthly", "date": now - 86400 * 30, "invoice": "in_seed_007", "finalized": True, "line_item_id": "il_seed_010"},
            {"id": "ii_seed_007", "customer": cust5, "amount": 15000, "description": "Strategy Consulting - 10 hours", "date": now - 86400 * 30, "invoice": "in_seed_003", "finalized": True, "line_item_id": "il_seed_005"},
            {"id": "ii_seed_008", "customer": cust5, "amount": 500, "description": "Travel Reimbursement", "date": now - 86400 * 30, "invoice": "in_seed_003", "finalized": True, "line_item_id": "il_seed_006"},
            {"id": "ii_seed_009", "customer": cust6, "amount": 7500, "currency": "eur", "description": "Retail Software License", "date": now - 86400 * 30, "invoice": "in_seed_010", "finalized": True, "line_item_id": "il_seed_013"},
            {"id": "ii_seed_010", "customer": cust7, "amount": 2999, "description": "Gym Equipment Maintenance", "date": now - 86400 * 30, "invoice": "in_seed_005", "finalized": True, "line_item_id": "il_seed_008"},
        ]
        for item_data in seed_items:
            item_data.setdefault("currency", "usd")
            item_data.setdefault("quantity", 1)
            item_data.setdefault("date", now)
            item_data.setdefault("period", Period(start=now, end=now))
            self.config.invoice_items[item_data["id"]] = InvoiceItem(**item_data)

        # Helper to create a seeded invoice with line items
        def _make_inv(inv_id, customer, status, amount_due, currency, description,
                      payment_intent=None, charge=None, created_offset=0,
                      lines=None, billing_reason="manual", attempt_count=0,
                      attempted=False):
            base_time = now - created_offset
            inv = Invoice(
                id=inv_id,
                customer=customer,
                currency=currency,
                status=status,
                amount_due=amount_due,
                amount_paid=amount_due if status == "paid" else 0,
                amount_remaining=0 if status == "paid" else amount_due,
                subtotal=amount_due,
                total=amount_due,
                description=description,
                payment_intent=payment_intent,
                charge=charge,
                billing_reason=billing_reason,
                attempt_count=attempt_count,
                attempted=attempted,
                created=base_time,
            )
            if status == "paid":
                inv.status_transitions.paid_at = base_time + 60
                inv.amount_paid = amount_due
                inv.amount_remaining = 0
            if lines:
                inv.lines = lines
            return inv

        # Seed invoices
        seed_invoices = [
            _make_inv("in_seed_001", cust1, "paid", 7999, "usd",
                      "March 2025 Services", payment_intent="pi_seed_001",
                      charge="ch_seed_001", created_offset=86400 * 10,
                      lines=[InvoiceLineItem(id="il_seed_001", invoice="in_seed_001",
                                             amount=2999, currency="usd",
                                             description="Web Development - Monthly Retainer",
                                             period=Period(start=now - 86400 * 40, end=now - 86400 * 10)),
                             InvoiceLineItem(id="il_seed_002", invoice="in_seed_001",
                                             amount=5000, currency="usd",
                                             description="Server Hosting - Q2",
                                             period=Period(start=now - 86400 * 40, end=now - 86400 * 10))]),
            _make_inv("in_seed_002", cust3, "open", 12400, "usd",
                      "Q1 2025 Subscription Renewal", payment_intent="pi_seed_002",
                      created_offset=86400 * 5,
                      lines=[InvoiceLineItem(id="il_seed_003", invoice="in_seed_002",
                                             amount=9900, currency="usd",
                                             description="SaaS Subscription - Annual",
                                             period=Period(start=now - 86400 * 35, end=now - 86400 * 5)),
                             InvoiceLineItem(id="il_seed_004", invoice="in_seed_002",
                                             amount=2500, currency="usd",
                                             description="Onboarding Fee",
                                             period=Period(start=now - 86400 * 35, end=now - 86400 * 5))]),
            _make_inv("in_seed_003", cust5, "draft", 15500, "usd",
                      "April Consulting Invoice", created_offset=86400 * 2,
                      lines=[InvoiceLineItem(id="il_seed_005", invoice="in_seed_003",
                                             amount=15000, currency="usd",
                                             description="Strategy Consulting - 10 hours",
                                             period=Period(start=now - 86400 * 30, end=now)),
                             InvoiceLineItem(id="il_seed_006", invoice="in_seed_003",
                                             amount=500, currency="usd",
                                             description="Travel Reimbursement",
                                             period=Period(start=now - 86400 * 30, end=now))]),
            _make_inv("in_seed_004", cust2, "open", 1499, "usd",
                      "Widget License Renewal", payment_intent="pi_seed_004",
                      created_offset=86400 * 3,
                      lines=[InvoiceLineItem(id="il_seed_007", invoice="in_seed_004",
                                             amount=1499, currency="usd",
                                             description="Widget Pro License (x5)",
                                             period=Period(start=now - 86400 * 33, end=now - 86400 * 3))]),
            _make_inv("in_seed_005", cust7, "uncollectible", 2999, "usd",
                      "January Equipment", created_offset=86400 * 60,
                      attempt_count=2, attempted=True,
                      lines=[InvoiceLineItem(id="il_seed_008", invoice="in_seed_005",
                                             amount=2999, currency="usd",
                                             description="Gym Equipment Maintenance",
                                             period=Period(start=now - 86400 * 90, end=now - 86400 * 60))]),
            _make_inv("in_seed_006", cust8, "draft", 8500, "gbp",
                      "Q2 Maintenance Contract", created_offset=86400 * 1,
                      lines=[InvoiceLineItem(id="il_seed_009", invoice="in_seed_006",
                                             amount=8500, currency="gbp",
                                             description="Q2 Maintenance",
                                             period=Period(start=now - 86400 * 30, end=now))]),
            _make_inv("in_seed_007", cust4, "void", 4500, "usd",
                      "Cancelled Order", created_offset=86400 * 15,
                      lines=[InvoiceLineItem(id="il_seed_010", invoice="in_seed_007",
                                             amount=4500, currency="usd",
                                             description="Organic Produce Box - Monthly",
                                             period=Period(start=now - 86400 * 45, end=now - 86400 * 15))]),
            _make_inv("in_seed_008", cust9, "paid", 12000, "usd",
                      "Property Management - Feb", payment_intent="pi_seed_008",
                      charge="ch_seed_008", created_offset=86400 * 20,
                      lines=[InvoiceLineItem(id="il_seed_011", invoice="in_seed_008",
                                             amount=12000, currency="usd",
                                             description="Property Management - Feb",
                                             period=Period(start=now - 86400 * 50, end=now - 86400 * 20))]),
            _make_inv("in_seed_009", cust10, "open", 3200, "eur",
                      "Software License Renewal", payment_intent="pi_seed_009",
                      created_offset=86400 * 4,
                      lines=[InvoiceLineItem(id="il_seed_012", invoice="in_seed_009",
                                             amount=3200, currency="eur",
                                             description="Software License Renewal",
                                             period=Period(start=now - 86400 * 34, end=now - 86400 * 4))]),
            _make_inv("in_seed_010", cust6, "paid", 7500, "eur",
                      "Retail Platform - Q1", payment_intent="pi_seed_010",
                      charge="ch_seed_010", created_offset=86400 * 25,
                      lines=[InvoiceLineItem(id="il_seed_013", invoice="in_seed_010",
                                             amount=7500, currency="eur",
                                             description="Retail Software License",
                                             period=Period(start=now - 86400 * 55, end=now - 86400 * 25))]),
        ]
        for inv in seed_invoices:
            self.config.invoices[inv.id] = inv

    # -----------------------------------------------------------------------
    # Helpers
    # -----------------------------------------------------------------------

    def _next_id(self, prefix: str) -> str:
        """Generate a deterministic unique ID with the given prefix."""
        ctr = self.config.next_id_counter
        self.config.next_id_counter = ctr + 1
        return f"{prefix}{ctr:06d}"

    def _current_time(self) -> int:
        """Return the current simulation time."""
        return self.config.current_time

    def _advance_time(self, delta: int = 1):
        """Advance the simulation time by delta seconds."""
        self.config.current_time += delta

    def _get_customer(self, customer_id: str) -> Optional[Customer]:
        """Look up a customer by ID; return None if not found."""
        return self.config.customers.get(customer_id)

    def _get_invoice(self, invoice_id: str) -> Optional[Invoice]:
        """Look up an invoice by ID."""
        return self.config.invoices.get(invoice_id)

    def _get_invoice_item(self, item_id: str) -> Optional[InvoiceItem]:
        """Look up an invoice item by ID."""
        return self.config.invoice_items.get(item_id)

    def _get_credit_note(self, cn_id: str) -> Optional[CreditNote]:
        """Look up a credit note by ID."""
        return self.config.credit_notes.get(cn_id)

    def _require_invoice_exists(self, invoice_id: str) -> Invoice:
        """Get invoice or raise ValueError."""
        inv = self._get_invoice(invoice_id)
        if inv is None:
            raise ValueError(f"Invoice '{invoice_id}' not found")
        return inv

    def _require_customer_exists(self, customer_id: str) -> Customer:
        """Get customer or raise ValueError."""
        cust = self._get_customer(customer_id)
        if cust is None:
            raise ValueError(f"Customer '{customer_id}' not found")
        return cust

    def _require_invoice_item_exists(self, item_id: str) -> InvoiceItem:
        """Get invoice item or raise ValueError."""
        item = self._get_invoice_item(item_id)
        if item is None:
            raise ValueError(f"InvoiceItem '{item_id}' not found")
        return item

    def _require_credit_note_exists(self, cn_id: str) -> CreditNote:
        """Get credit note or raise ValueError."""
        cn = self._get_credit_note(cn_id)
        if cn is None:
            raise ValueError(f"CreditNote '{cn_id}' not found")
        return cn

    def _validate_currency(self, currency: str):
        """Raise ValueError if currency is not supported."""
        if currency not in self.config.supported_currencies:
            raise ValueError(f"Unsupported currency '{currency}'")

    def _min_charge(self, currency: str) -> int:
        """Return the minimum chargeable amount for a currency in cents."""
        return self.config.supported_currencies.get(currency, 50)

    def _recompute_invoice(self, inv: Invoice):
        """Recompute subtotal, total, amount_due, amount_remaining for an invoice."""
        subtotal = sum(li.amount for li in inv.lines)
        inv.subtotal = subtotal
        inv.total = subtotal  # simplified: no taxes/discounts for now

        # amount_due = max(0, total + starting_balance - pre_payment_credit_notes_amount)
        pre_credits = inv.pre_payment_credit_notes_amount
        amount_due = max(0, inv.total + inv.starting_balance - pre_credits)
        inv.amount_due = amount_due
        inv.amount_remaining = max(0, amount_due - inv.amount_paid)

    def _add_line_item_to_invoice(self, inv: Invoice, item: InvoiceItem):
        """Add an InvoiceItem as an InvoiceLineItem to the invoice."""
        now = self._current_time()
        li_id = self._next_id("il_")
        line = InvoiceLineItem(
            id=li_id,
            invoice=inv.id,
            amount=item.amount,
            currency=item.currency,
            description=item.description,
            quantity=item.quantity,
            period=item.period,
            discountable=item.discountable,
            type="invoiceitem",
            proration=False,
        )
        inv.lines.append(line)
        item.invoice = inv.id
        item.line_item_id = li_id
        # Only mark as finalized when the invoice is NOT a draft — draft items stay editable
        if inv.status != "draft":
            item.finalized = True

    def _include_pending_items(self, inv: Invoice):
        """Include pending invoice items (with no invoice) for this customer."""
        now = self._current_time()
        pending_ids = sorted([
            iid for iid, item in self.config.invoice_items.items()
            if item.invoice is None and item.customer == inv.customer and not item.finalized
        ])
        for iid in pending_ids:
            item = self.config.invoice_items[iid]
            if len(inv.lines) >= 250:
                raise ValueError("Invoice cannot have more than 250 line items")
            self._add_line_item_to_invoice(inv, item)

    # -----------------------------------------------------------------------
    # Invoice Tools
    # -----------------------------------------------------------------------

    @tool
    def invoice_create(self, customer: str, currency: str = "usd",
                       description: Optional[str] = None,
                       collection_method: str = "charge_automatically",
                       auto_advance: bool = False,
                       due_date: Optional[int] = None,
                       days_until_due: Optional[int] = None,
                       statement_descriptor: Optional[str] = None,
                       footer: Optional[str] = None,
                       default_payment_method: Optional[str] = None,
                       default_tax_rates: Optional[list] = None,
                       discounts: Optional[list] = None,
                       metadata: Optional[dict] = None,
                       custom_fields: Optional[list] = None,
                       pending_invoice_items_behavior: str = "include",
                       billing_reason: str = "manual") -> dict:
        """Create a new draft invoice for a customer.

        Args:
            customer: ID of the customer to be billed.
            currency: Three-letter ISO currency code.
            description: Memo visible to customer, max 500 chars.
            collection_method: 'charge_automatically' or 'send_invoice'.
            auto_advance: Whether to automatically finalize and collect.
            due_date: Unix timestamp for payment due (for send_invoice).
            days_until_due: Days until due (for send_invoice).
            statement_descriptor: Bank statement descriptor, max 22 chars.
            footer: Footer text on invoice.
            default_payment_method: ID of a PaymentMethod.
            default_tax_rates: Array of tax rate IDs.
            discounts: Array of discount IDs.
            metadata: Key-value pairs.
            custom_fields: Array of {name, value} objects, up to 4.
            pending_invoice_items_behavior: 'include' or 'exclude'.
            billing_reason: Reason for invoice creation ('manual', 'subscription', etc.).

        Returns:
            The created Invoice object as a dict.
        """
        # Validate customer
        cust = self._require_customer_exists(customer)

        # Validate currency
        self._validate_currency(currency)

        # Validate collection_method
        if collection_method not in ("charge_automatically", "send_invoice"):
            raise ValueError(f"Invalid collection_method '{collection_method}'")

        if pending_invoice_items_behavior not in ("include", "exclude"):
            raise ValueError(f"Invalid pending_invoice_items_behavior '{pending_invoice_items_behavior}'")

        if billing_reason not in ("manual", "subscription", "subscription_create", "subscription_cycle", "subscription_threshold", "subscription_update"):
            raise ValueError(f"Invalid billing_reason '{billing_reason}'")

        now = self._current_time()
        inv_id = self._next_id("in_")

        inv = Invoice(
            id=inv_id,
            customer=customer,
            currency=currency,
            status="draft",
            description=description,
            collection_method=collection_method,
            auto_advance=auto_advance,
            due_date=due_date,
            days_until_due=days_until_due,
            statement_descriptor=statement_descriptor,
            footer=footer,
            default_payment_method=default_payment_method,
            default_tax_rates=default_tax_rates or [],
            discounts=discounts or [],
            custom_fields=custom_fields,
            metadata=metadata or {},
            billing_reason=billing_reason,
            starting_balance=cust.balance,
            created=now,
        )
        # Deduct the starting_balance from the customer's balance so it's applied
        if cust.balance > 0:
            cust.balance = 0

        # Include pending invoice items if requested
        if pending_invoice_items_behavior == "include":
            self._include_pending_items(inv)

        # Recompute amounts
        self._recompute_invoice(inv)

        self.config.invoices[inv_id] = inv
        self._advance_time()
        return inv.model_dump()

    @tool
    def invoice_retrieve(self, invoice: str) -> dict:
        """Retrieve a single invoice by its ID.

        Args:
            invoice: Invoice ID (prefix 'in_').

        Returns:
            The Invoice object as a dict.
        """
        inv = self._require_invoice_exists(invoice)
        return inv.model_dump()

    @tool
    def invoice_update(self, invoice: str,
                       description: Optional[str] = None,
                       collection_method: Optional[str] = None,
                       auto_advance: Optional[bool] = None,
                       due_date: Optional[int] = None,
                       days_until_due: Optional[int] = None,
                       statement_descriptor: Optional[str] = None,
                       footer: Optional[str] = None,
                       default_payment_method: Optional[str] = None,
                       metadata: Optional[dict] = None,
                       custom_fields: Optional[list] = None) -> dict:
        """Update editable fields on a draft invoice.

        Args:
            invoice: Invoice ID to update.
            description: New description.
            collection_method: New collection method.
            auto_advance: New auto_advance flag.
            due_date: New due date timestamp.
            days_until_due: New days until due.
            statement_descriptor: New statement descriptor.
            footer: New footer.
            default_payment_method: New default payment method ID.
            metadata: New metadata (replaces existing).
            custom_fields: New custom fields array.

        Returns:
            The updated Invoice object as a dict.
        """
        inv = self._require_invoice_exists(invoice)

        if inv.status != "draft":
            raise ValueError(f"Cannot update invoice '{invoice}' with status '{inv.status}'; only draft invoices are editable")

        if description is not None:
            inv.description = description
        if collection_method is not None:
            if collection_method not in ("charge_automatically", "send_invoice"):
                raise ValueError(f"Invalid collection_method '{collection_method}'")
            inv.collection_method = collection_method
        if auto_advance is not None:
            inv.auto_advance = auto_advance
        if due_date is not None:
            inv.due_date = due_date
        if days_until_due is not None:
            inv.days_until_due = days_until_due
        if statement_descriptor is not None:
            inv.statement_descriptor = statement_descriptor
        if footer is not None:
            inv.footer = footer
        if default_payment_method is not None:
            inv.default_payment_method = default_payment_method
        if metadata is not None:
            inv.metadata = metadata
        if custom_fields is not None:
            inv.custom_fields = custom_fields

        self._advance_time()
        return inv.model_dump()

    @tool
    def invoice_list(self, customer: Optional[str] = None,
                     status: Optional[str] = None,
                     collection_method: Optional[str] = None,
                     limit: int = 10,
                     starting_after: Optional[str] = None,
                     ending_before: Optional[str] = None,
                     created: Optional[dict] = None) -> dict:
        """List invoices with optional filters and pagination.

        Args:
            customer: Filter by customer ID.
            status: Filter by status.
            collection_method: Filter by collection method.
            limit: Max records (1-100).
            starting_after: Cursor for forward pagination.
            ending_before: Cursor for reverse pagination.
            created: Filter by creation time range {gt, lt, gte, lte}.

        Returns:
            Dict with 'data' (list of invoices) and 'has_more' bool.
        """
        if limit < 1:
            limit = 1
        elif limit > 100:
            limit = 100

        # Gather all invoices sorted by ID for deterministic ordering
        inv_ids = sorted(self.config.invoices.keys())
        invoices_list = [self.config.invoices[iid] for iid in inv_ids]

        # Apply filters
        filtered = []
        for inv in invoices_list:
            if customer is not None and inv.customer != customer:
                continue
            if status is not None and inv.status != status:
                continue
            if collection_method is not None and inv.collection_method != collection_method:
                continue
            if created is not None:
                inv_created = inv.created
                if "gt" in created and inv_created <= created["gt"]:
                    continue
                if "lt" in created and inv_created >= created["lt"]:
                    continue
                if "gte" in created and inv_created < created["gte"]:
                    continue
                if "lte" in created and inv_created > created["lte"]:
                    continue
            filtered.append(inv)

        # Pagination
        if starting_after is not None:
            idx = next((i for i, inv in enumerate(filtered) if inv.id == starting_after), -1)
            if idx >= 0:
                filtered = filtered[idx + 1:]
        elif ending_before is not None:
            idx = next((i for i, inv in enumerate(filtered) if inv.id == ending_before), -1)
            if idx >= 0:
                filtered = filtered[:idx]

        has_more = len(filtered) > limit
        data = [inv.model_dump() for inv in filtered[:limit]]
        return {"data": data, "has_more": has_more}

    @tool
    def invoice_delete(self, invoice: str) -> dict:
        """Permanently delete a draft invoice.

        Args:
            invoice: Invoice ID to delete.

        Returns:
            {id: invoice_id, deleted: true}.
        """
        inv = self._require_invoice_exists(invoice)

        if inv.status != "draft":
            raise ValueError(f"Cannot delete invoice '{invoice}' with status '{inv.status}'; only draft invoices can be deleted")

        if inv.billing_reason == "subscription":
            raise ValueError(f"Cannot delete subscription invoice '{invoice}'")

        # Clear references in invoice items still pointing to this invoice
        for item in self.config.invoice_items.values():
            if item.invoice == invoice:
                item.invoice = None
                item.finalized = False
                item.line_item_id = None

        del self.config.invoices[invoice]
        self._advance_time()
        return {"id": invoice, "deleted": True}

    @tool
    def invoice_finalize(self, invoice: str) -> dict:
        """Finalize a draft invoice, moving it to 'open' status.

        Args:
            invoice: Invoice ID to finalize.

        Returns:
            The updated Invoice object as a dict.
        """
        inv = self._require_invoice_exists(invoice)

        if inv.status != "draft":
            raise ValueError(f"Cannot finalize invoice '{invoice}' with status '{inv.status}'; only draft invoices can be finalized")

        now = self._current_time()

        # Assign invoice number
        inv.number = f"INV-{now}-{inv.id[-4:]}"

        # Create PaymentIntent
        pi_id = self._next_id("pi_")
        inv.payment_intent = pi_id

        # Generate hosted invoice URL and PDF
        inv.hosted_invoice_url = f"https://invoice.stripe.com/i/{inv.id}"
        inv.invoice_pdf = f"https://invoice.stripe.com/pdf/{inv.id}"

        # Copy customer details
        cust = self._get_customer(inv.customer)
        if cust:
            inv.customer_name = cust.name
            inv.customer_email = cust.email
            inv.customer_phone = cust.phone
            inv.customer_address = cust.address

        # Set status to open FIRST so that included items see the non-draft status
        inv.status = "open"
        inv.status_transitions.finalized_at = now

        # Include any pending invoice items for this customer (after status is 'open' so they get finalized)
        self._include_pending_items(inv)

        # Recompute
        self._recompute_invoice(inv)

        self._advance_time()
        return inv.model_dump()

    @tool
    def invoice_pay(self, invoice: str,
                    payment_method: Optional[str] = None,
                    paid_out_of_band: bool = False,
                    paid_off_stripe_amount: Optional[int] = None) -> dict:
        """Pay an open or uncollectible invoice.

        Args:
            invoice: Invoice ID to pay.
            payment_method: PaymentMethod ID to use (overrides default).
            paid_out_of_band: If true, marks paid without processing a real payment.
            paid_off_stripe_amount: Amount paid outside Stripe (requires paid_out_of_band).

        Returns:
            The updated Invoice object as a dict.
        """
        inv = self._require_invoice_exists(invoice)

        if inv.status not in ("open", "uncollectible"):
            raise ValueError(f"Cannot pay invoice '{invoice}' with status '{inv.status}'; "
                             f"only 'open' or 'uncollectible' invoices can be paid")

        if inv.status == "paid":
            raise ValueError(f"Invoice '{invoice}' is already paid")

        now = self._current_time()

        # If amount_due is 0, auto-mark as paid
        if inv.amount_due == 0:
            inv.status = "paid"
            inv.amount_paid = 0
            inv.amount_remaining = 0
            inv.status_transitions.paid_at = now
            inv.attempted = True
            inv.attempt_count += 1
            self._advance_time()
            return inv.model_dump()

        # Check if amount_due is below minimum charge
        min_charge = self._min_charge(inv.currency)
        if inv.amount_due < min_charge:
            # Auto-pay and credit the amount to the customer's balance for next invoice
            inv.status = "paid"
            inv.amount_paid = inv.amount_due
            inv.amount_remaining = 0
            inv.status_transitions.paid_at = now
            inv.attempted = True
            inv.attempt_count += 1

            # Credit the amount to the customer's balance so the next invoice picks it up
            cust = self._get_customer(inv.customer)
            if cust:
                cust.balance += inv.amount_due
            inv.ending_balance = cust.balance if cust else inv.amount_due
            inv.starting_balance = 0  # This invoice used 0 starting balance

            # Create a charge
            ch_id = self._next_id("ch_")
            inv.charge = ch_id

            self._advance_time()
            return inv.model_dump()

        if paid_out_of_band:
            # Mark as paid without real payment
            inv.amount_paid = inv.amount_due
            inv.amount_remaining = 0
            inv.status_transitions.paid_at = now
            inv.attempted = True
            inv.attempt_count += 1

            cust = self._get_customer(inv.customer)

            # If paid_off_stripe_amount is provided, adjust
            if paid_off_stripe_amount is not None:
                if paid_off_stripe_amount < inv.amount_due:
                    # Partial payment outside Stripe - remaining is credited to balance
                    diff = inv.amount_due - paid_off_stripe_amount
                    inv.amount_paid = paid_off_stripe_amount
                    inv.amount_remaining = diff
                    if cust:
                        cust.balance += diff
                    inv.ending_balance = cust.balance if cust else diff
                elif paid_off_stripe_amount > inv.amount_due:
                    # Overpayment outside Stripe - surplus credited to balance
                    surplus = paid_off_stripe_amount - inv.amount_due
                    inv.amount_overpaid = surplus
                    if cust:
                        cust.balance += surplus
                    inv.ending_balance = cust.balance if cust else surplus

            inv.status = "paid"

            self._advance_time()
            return inv.model_dump()

        # Normal payment flow
        pm = payment_method or inv.default_payment_method or "pm_default"

        # Simulate payment outcome based on payment method
        if pm == "pm_fail_001":
            # Generic failure
            inv.attempted = True
            inv.attempt_count += 1
            # Invoice stays open
            self._advance_time()
            return inv.model_dump()

        if pm == "pm_insufficient_001":
            # Insufficient funds failure
            inv.attempted = True
            inv.attempt_count += 1
            self._advance_time()
            return inv.model_dump()

        if pm == "pm_3ds_001":
            # Requires 3DS action
            inv.attempted = True
            inv.attempt_count += 1
            inv.payment_intent_status = "requires_action"
            self._advance_time()
            return inv.model_dump()

        # Default: success
        inv.status = "paid"
        inv.amount_paid = inv.amount_due
        inv.amount_remaining = 0
        inv.status_transitions.paid_at = now
        inv.attempted = True
        inv.attempt_count += 1

        # Create a charge
        ch_id = self._next_id("ch_")
        inv.charge = ch_id

        self._advance_time()
        return inv.model_dump()

    @tool
    def invoice_send(self, invoice: str) -> dict:
        """Send an invoice to the customer for manual payment.

        Args:
            invoice: Invoice ID to send.

        Returns:
            The Invoice object as a dict.
        """
        inv = self._require_invoice_exists(invoice)

        if inv.status != "open":
            raise ValueError(f"Cannot send invoice '{invoice}' with status '{inv.status}'; only 'open' invoices can be sent")

        if inv.collection_method != "send_invoice":
            raise ValueError(f"Cannot send invoice '{invoice}' with collection_method '{inv.collection_method}'; "
                             f"only 'send_invoice' invoices can be sent")

        now = self._current_time()
        inv.status_transitions.sent_at = now

        self._advance_time()
        return inv.model_dump()

    @tool
    def invoice_void(self, invoice: str) -> dict:
        """Void an open or uncollectible invoice.

        Args:
            invoice: Invoice ID to void.

        Returns:
            The Invoice object as a dict.
        """
        inv = self._require_invoice_exists(invoice)

        if inv.status not in ("open", "uncollectible"):
            raise ValueError(f"Cannot void invoice '{invoice}' with status '{inv.status}'; "
                             f"only 'open' or 'uncollectible' invoices can be voided")

        now = self._current_time()
        inv.status = "void"
        inv.status_transitions.voided_at = now

        # Cancel associated PaymentIntent
        inv.payment_intent = None
        inv.charge = None

        # Reverse any credit notes on this invoice
        cn_ids_to_void = []
        for cn_id, cn in self.config.credit_notes.items():
            if cn.invoice == inv.id and cn.status == "issued":
                cn_ids_to_void.append(cn_id)

        for cn_id in sorted(cn_ids_to_void):
            cn = self.config.credit_notes[cn_id]
            cn.status = "void"
            cn.voided_at = now
            # Reverse the adjustment
            if cn.type == "pre_payment":
                inv.pre_payment_credit_notes_amount = max(0, inv.pre_payment_credit_notes_amount - cn.amount)
            else:
                inv.post_payment_credit_notes_amount = max(0, inv.post_payment_credit_notes_amount - cn.amount)

        self._recompute_invoice(inv)
        self._advance_time()
        return inv.model_dump()

    @tool
    def invoice_mark_uncollectible(self, invoice: str) -> dict:
        """Mark an open invoice as uncollectible (bad debt).

        Args:
            invoice: Invoice ID to mark uncollectible.

        Returns:
            The Invoice object as a dict.
        """
        inv = self._require_invoice_exists(invoice)

        if inv.status != "open":
            raise ValueError(f"Cannot mark invoice '{invoice}' with status '{inv.status}' as uncollectible; "
                             f"only 'open' invoices can be marked uncollectible")

        now = self._current_time()
        inv.status = "uncollectible"
        inv.status_transitions.marked_uncollectible_at = now

        self._advance_time()
        return inv.model_dump()

    @tool
    def invoice_search(self, query: str, limit: int = 10) -> dict:
        """Search invoices by query string.

        Args:
            query: Search query (matched against number, customer name, metadata).
            limit: Max results (1-100).

        Returns:
            Dict with 'data' (list of matching invoices).
        """
        if limit < 1:
            limit = 1
        elif limit > 100:
            limit = 100

        query_lower = query.lower()
        results = []

        inv_ids = sorted(self.config.invoices.keys())
        for iid in inv_ids:
            inv = self.config.invoices[iid]
            # Search invoice number
            if inv.number and query_lower in inv.number.lower():
                results.append(inv)
                if len(results) >= limit:
                    break
                continue

            # Search customer name
            cust = self._get_customer(inv.customer)
            if cust and query_lower in cust.name.lower():
                results.append(inv)
                if len(results) >= limit:
                    break
                continue

            # Search customer email
            if cust and cust.email and query_lower in cust.email.lower():
                results.append(inv)
                if len(results) >= limit:
                    break
                continue

            # Search metadata values
            for key, val in inv.metadata.items():
                if query_lower in val.lower():
                    results.append(inv)
                    if len(results) >= limit:
                        break
                    break
            if len(results) >= limit:
                break

        return {"data": [inv.model_dump() for inv in results]}

    # -----------------------------------------------------------------------
    # InvoiceItem Tools
    # -----------------------------------------------------------------------

    @tool
    def invoiceitem_create(self, customer: str, amount: int,
                           currency: str = "usd",
                           invoice: Optional[str] = None,
                           description: Optional[str] = None,
                           quantity: int = 1,
                           discountable: bool = True,
                           period: Optional[dict] = None,
                           metadata: Optional[dict] = None) -> dict:
        """Create an invoice item.

        Args:
            customer: Customer ID.
            amount: Amount in cents (can be negative for credits).
            currency: Currency code.
            invoice: Invoice ID to attach to (must be draft).
            description: Item description, max 500 chars.
            quantity: Quantity, min 0.
            discountable: Whether discounts can apply.
            period: Service period {start, end}.
            metadata: Key-value pairs.

        Returns:
            The created InvoiceItem object as a dict.
        """
        # Validate customer
        self._require_customer_exists(customer)

        # Validate currency
        self._validate_currency(currency)

        # Validate invoice if given
        if invoice is not None:
            inv = self._get_invoice(invoice)
            if inv is None:
                raise ValueError(f"Invoice '{invoice}' not found")
            if inv.status != "draft":
                raise ValueError(f"Cannot add item to invoice '{invoice}' with status '{inv.status}'; "
                                 f"only draft invoices accept new items")

        now = self._current_time()

        # Handle period
        period_obj = None
        if period is not None:
            period_obj = Period(start=period.get("start", now), end=period.get("end", now))
        else:
            period_obj = Period(start=now, end=now)

        item_id = self._next_id("ii_")
        item = InvoiceItem(
            id=item_id,
            customer=customer,
            invoice=invoice,
            currency=currency,
            amount=amount,
            description=description,
            quantity=max(0, quantity),
            discountable=discountable,
            period=period_obj,
            metadata=metadata or {},
            date=now,
        )

        self.config.invoice_items[item_id] = item

        # If invoice is specified and draft, add as line item
        if invoice is not None:
            inv = self._get_invoice(invoice)
            if len(inv.lines) >= 250:
                raise ValueError("Invoice cannot have more than 250 line items")
            self._add_line_item_to_invoice(inv, item)
            self._recompute_invoice(inv)

        self._advance_time()
        return item.model_dump()

    @tool
    def invoiceitem_retrieve(self, invoiceitem: str) -> dict:
        """Retrieve an invoice item by ID.

        Args:
            invoiceitem: InvoiceItem ID (prefix 'ii_').

        Returns:
            The InvoiceItem object as a dict.
        """
        item = self._require_invoice_item_exists(invoiceitem)
        return item.model_dump()

    @tool
    def invoiceitem_update(self, invoiceitem: str,
                           amount: Optional[int] = None,
                           description: Optional[str] = None,
                           quantity: Optional[int] = None,
                           period: Optional[dict] = None,
                           discountable: Optional[bool] = None,
                           metadata: Optional[dict] = None) -> dict:
        """Update an invoice item.

        Args:
            invoiceitem: InvoiceItem ID to update.
            amount: New amount in cents.
            description: New description.
            quantity: New quantity.
            period: New service period.
            discountable: New discountable flag.
            metadata: New metadata.

        Returns:
            The updated InvoiceItem object as a dict.
        """
        item = self._require_invoice_item_exists(invoiceitem)

        if item.finalized:
            raise ValueError(f"Cannot update invoice item '{invoiceitem}'; it is already on a finalized invoice")

        if amount is not None:
            item.amount = amount
        if description is not None:
            item.description = description
        if quantity is not None:
            item.quantity = max(0, quantity)
        if period is not None:
            item.period = Period(start=period.get("start", item.period.start),
                                 end=period.get("end", item.period.end))
        if discountable is not None:
            item.discountable = discountable
        if metadata is not None:
            item.metadata = metadata

        # If attached to a draft invoice, update the line item too
        if item.invoice is not None:
            inv = self._get_invoice(item.invoice)
            if inv and inv.status == "draft" and item.line_item_id is not None:
                for li in inv.lines:
                    if li.id == item.line_item_id:
                        if amount is not None:
                            li.amount = amount
                        if quantity is not None:
                            li.quantity = quantity
                        if description is not None:
                            li.description = description
                        if discountable is not None:
                            li.discountable = discountable
                        break
                self._recompute_invoice(inv)

        self._advance_time()
        return item.model_dump()

    @tool
    def invoiceitem_list(self, customer: Optional[str] = None,
                         invoice: Optional[str] = None,
                         limit: int = 10,
                         starting_after: Optional[str] = None,
                         ending_before: Optional[str] = None,
                         created: Optional[dict] = None) -> dict:
        """List invoice items with filters and pagination.

        Args:
            customer: Filter by customer ID.
            invoice: Filter by invoice ID.
            limit: Max records (1-100).
            starting_after: Cursor for forward pagination.
            ending_before: Cursor for reverse pagination.
            created: Filter by creation time range.

        Returns:
            Dict with 'data' (list of invoice items) and 'has_more' bool.
        """
        if limit < 1:
            limit = 1
        elif limit > 100:
            limit = 100

        item_ids = sorted(self.config.invoice_items.keys())
        all_items = [self.config.invoice_items[iid] for iid in item_ids]

        filtered = []
        for item in all_items:
            if customer is not None and item.customer != customer:
                continue
            if invoice is not None and item.invoice != invoice:
                continue
            if created is not None:
                item_date = item.date
                if "gt" in created and item_date <= created["gt"]:
                    continue
                if "lt" in created and item_date >= created["lt"]:
                    continue
                if "gte" in created and item_date < created["gte"]:
                    continue
                if "lte" in created and item_date > created["lte"]:
                    continue
            filtered.append(item)

        if starting_after is not None:
            idx = next((i for i, it in enumerate(filtered) if it.id == starting_after), -1)
            if idx >= 0:
                filtered = filtered[idx + 1:]
        elif ending_before is not None:
            idx = next((i for i, it in enumerate(filtered) if it.id == ending_before), -1)
            if idx >= 0:
                filtered = filtered[:idx]

        has_more = len(filtered) > limit
        data = [item.model_dump() for item in filtered[:limit]]
        return {"data": data, "has_more": has_more}

    @tool
    def invoiceitem_delete(self, invoiceitem: str) -> dict:
        """Delete an invoice item.

        Args:
            invoiceitem: InvoiceItem ID to delete.

        Returns:
            {id: item_id, deleted: true}.
        """
        item = self._require_invoice_item_exists(invoiceitem)

        if item.finalized:
            raise ValueError(f"Cannot delete invoice item '{invoiceitem}'; it is already on a finalized invoice")

        # Remove from invoice lines if attached to a draft invoice
        if item.invoice is not None:
            inv = self._get_invoice(item.invoice)
            if inv and inv.status == "draft" and item.line_item_id is not None:
                inv.lines = [li for li in inv.lines if li.id != item.line_item_id]
                self._recompute_invoice(inv)

        del self.config.invoice_items[invoiceitem]
        self._advance_time()
        return {"id": invoiceitem, "deleted": True}

    # -----------------------------------------------------------------------
    # Credit Note Tools
    # -----------------------------------------------------------------------

    @tool
    def credit_note_create(self, invoice: str,
                           amount: Optional[int] = None,
                           reason: Optional[str] = None,
                           memo: Optional[str] = None,
                           lines: Optional[list] = None,
                           credit_amount: int = 0,
                           refund_amount: int = 0,
                           out_of_band_amount: int = 0,
                           metadata: Optional[dict] = None) -> dict:
        """Issue a credit note to reduce the amount of an open or paid invoice.

        Args:
            invoice: Invoice ID (must be open or paid).
            amount: Total credit amount (alternative to lines).
            reason: One of 'duplicate', 'fraudulent', 'order_change', 'product_unsatisfactory'.
            memo: Customer-facing memo, max 500 chars.
            lines: Array of line item dicts.
            credit_amount: Amount to credit to customer balance.
            refund_amount: Amount to refund to payment method.
            out_of_band_amount: Amount credited outside Stripe.
            metadata: Key-value store.

        Returns:
            The created CreditNote object as a dict.
        """
        inv = self._require_invoice_exists(invoice)

        if inv.status not in ("open", "paid"):
            raise ValueError(f"Cannot create credit note for invoice '{invoice}' with status '{inv.status}'; "
                             f"only 'open' or 'paid' invoices accept credit notes")

        # Determine the total credit amount
        total_credit_amount = 0
        if amount is not None:
            total_credit_amount = amount
        elif lines is not None:
            total_credit_amount = sum(line.get("amount", 0) for line in lines)
        else:
            raise ValueError("One of 'amount' or 'lines' must be provided")

        if total_credit_amount <= 0:
            raise ValueError("Credit note amount must be positive")

        # Check that total credit notes don't exceed invoice total
        existing_credits = inv.pre_payment_credit_notes_amount + inv.post_payment_credit_notes_amount
        if existing_credits + total_credit_amount > inv.total:
            raise ValueError(
                f"Credit note total ({total_credit_amount}) would exceed invoice total ({inv.total})"
                f" when combined with existing credits ({existing_credits})"
            )

        # Determine type
        cn_type = "pre_payment" if inv.status == "open" else "post_payment"

        # Validate reason
        valid_reasons = ("duplicate", "fraudulent", "order_change", "product_unsatisfactory")
        if reason is not None and reason not in valid_reasons:
            raise ValueError(f"Invalid reason '{reason}'; must be one of {valid_reasons}")

        # Validate refund/credit amounts
        if inv.status == "paid" and (refund_amount + credit_amount + out_of_band_amount) > total_credit_amount:
            raise ValueError("refund_amount + credit_amount + out_of_band_amount cannot exceed total credit amount")

        now = self._current_time()
        cn_id = self._next_id("cn_")
        cn_number = f"CN-{now}-{cn_id[-4:]}"

        # Create line items
        cn_lines_list = []
        if lines is not None:
            for idx, line_data in enumerate(lines):
                cli_id = self._next_id("cnli_")
                cli = CreditNoteLineItem(
                    id=cli_id,
                    credit_note=cn_id,
                    type=line_data.get("type", "custom_line_item"),
                    invoice_line_item=line_data.get("invoice_line_item"),
                    amount=line_data.get("amount", 0),
                    description=line_data.get("description"),
                    quantity=line_data.get("quantity"),
                    unit_amount=line_data.get("unit_amount"),
                )
                cn_lines_list.append(cli)

        cn = CreditNote(
            id=cn_id,
            invoice=invoice,
            customer=inv.customer,
            currency=inv.currency,
            amount=total_credit_amount,
            status="issued",
            type=cn_type,
            reason=reason,
            memo=memo,
            refund_amount=refund_amount,
            credit_amount=credit_amount,
            out_of_band_amount=out_of_band_amount,
            subtotal=total_credit_amount,
            total=total_credit_amount,
            number=cn_number,
            lines=cn_lines_list,
            metadata=metadata or {},
            created=now,
        )

        self.config.credit_notes[cn_id] = cn

        # Update invoice
        if cn_type == "pre_payment":
            inv.pre_payment_credit_notes_amount += total_credit_amount
        else:
            inv.post_payment_credit_notes_amount += total_credit_amount

        # For open invoices, reduce amount_due; if it reaches 0, mark as paid
        if inv.status == "open":
            self._recompute_invoice(inv)
            if inv.amount_due <= 0:
                inv.status = "paid"
                inv.amount_paid = inv.total
                inv.amount_remaining = 0
                inv.amount_due = 0
                inv.status_transitions.paid_at = now
                ch_id = self._next_id("ch_")
                inv.charge = ch_id

        # For paid invoices, handle refund/credit
        if inv.status == "paid" and refund_amount > 0:
            # Create a refund against the charge
            inv.amount_paid = max(0, inv.amount_paid - refund_amount)
            inv.amount_remaining = max(0, inv.amount_due - inv.amount_paid)

        if credit_amount > 0:
            cust = self._get_customer(inv.customer)
            if cust:
                cust.balance += credit_amount
            inv.ending_balance = (cust.balance if cust else 0) if credit_amount > 0 else inv.ending_balance

        self._advance_time()
        return cn.model_dump()

    @tool
    def credit_note_retrieve(self, credit_note: str) -> dict:
        """Retrieve a credit note by ID.

        Args:
            credit_note: CreditNote ID (prefix 'cn_').

        Returns:
            The CreditNote object as a dict.
        """
        cn = self._require_credit_note_exists(credit_note)
        return cn.model_dump()

    @tool
    def credit_note_update(self, credit_note: str,
                           metadata: Optional[dict] = None,
                           memo: Optional[str] = None) -> dict:
        """Update a credit note's metadata and/or memo.

        Args:
            credit_note: CreditNote ID.
            metadata: New metadata.
            memo: New memo.

        Returns:
            The updated CreditNote object as a dict.
        """
        cn = self._require_credit_note_exists(credit_note)

        if cn.status == "void":
            raise ValueError(f"Cannot update credit note '{credit_note}'; it is void")

        if metadata is not None:
            cn.metadata = metadata
        if memo is not None:
            cn.memo = memo

        self._advance_time()
        return cn.model_dump()

    @tool
    def credit_note_list(self, invoice: Optional[str] = None,
                         customer: Optional[str] = None,
                         limit: int = 10,
                         starting_after: Optional[str] = None) -> dict:
        """List credit notes with filters and pagination.

        Args:
            invoice: Filter by invoice ID.
            customer: Filter by customer ID.
            limit: Max records (1-100).
            starting_after: Cursor for pagination.

        Returns:
            Dict with 'data' (list of credit notes) and 'has_more' bool.
        """
        if limit < 1:
            limit = 1
        elif limit > 100:
            limit = 100

        cn_ids = sorted(self.config.credit_notes.keys())
        all_cns = [self.config.credit_notes[cid] for cid in cn_ids]

        filtered = []
        for cn in all_cns:
            if invoice is not None and cn.invoice != invoice:
                continue
            if customer is not None and cn.customer != customer:
                continue
            filtered.append(cn)

        if starting_after is not None:
            idx = next((i for i, c in enumerate(filtered) if c.id == starting_after), -1)
            if idx >= 0:
                filtered = filtered[idx + 1:]

        has_more = len(filtered) > limit
        data = [cn.model_dump() for cn in filtered[:limit]]
        return {"data": data, "has_more": has_more}

    @tool
    def credit_note_void(self, credit_note: str) -> dict:
        """Void a credit note, reversing its adjustment.

        Args:
            credit_note: CreditNote ID.

        Returns:
            The updated CreditNote object as a dict.
        """
        cn = self._require_credit_note_exists(credit_note)

        if cn.status == "void":
            raise ValueError(f"Credit note '{credit_note}' is already void")

        inv = self._get_invoice(cn.invoice)
        if inv is None:
            raise ValueError(f"Parent invoice '{cn.invoice}' not found")

        if inv.status != "open":
            raise ValueError(f"Cannot void credit note '{credit_note}'; parent invoice status is '{inv.status}', must be 'open'")

        now = self._current_time()
        cn.status = "void"
        cn.voided_at = now

        # Reverse the adjustment on the invoice
        if cn.type == "pre_payment":
            inv.pre_payment_credit_notes_amount = max(0, inv.pre_payment_credit_notes_amount - cn.amount)
        else:
            inv.post_payment_credit_notes_amount = max(0, inv.post_payment_credit_notes_amount - cn.amount)

        self._recompute_invoice(inv)

        self._advance_time()
        return cn.model_dump()


TOOL_CLASS = StripeInvoicing
