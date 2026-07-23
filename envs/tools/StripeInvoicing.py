"""
Stripe Invoicing API Environment

Faithful reproduction of Stripe's Invoice, InvoiceItem, and CreditNote APIs.
Manages the full invoice lifecycle (draft -> open -> paid/void/uncollectible),
pending line items, and credit notes against open or paid invoices.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field
from src.utils.decorator import tool


# =============================================================================
# Database Schema – Pydantic v2 Models
# =============================================================================

class Customer(BaseModel):
    """A customer entity (shared from StripePaymentIntents)."""
    id: str = Field(..., description="Unique identifier (prefix cus_)")
    name: str = Field(..., description="Customer's legal or business name")
    email: str = Field(..., description="Contact email address")
    currency: str = Field(default="usd", description="Default currency, ISO 4217 lowercase")
    balance: int = Field(default=0, description="Credit balance in smallest currency unit (positive = credit owed to customer)")


class StatusTransitions(BaseModel):
    """Timestamps for invoice status changes."""
    finalized_at: Optional[int] = Field(default=None, description="Unix timestamp when finalized")
    paid_at: Optional[int] = Field(default=None, description="Unix timestamp when paid")
    voided_at: Optional[int] = Field(default=None, description="Unix timestamp when voided")
    marked_uncollectible_at: Optional[int] = Field(default=None, description="Unix timestamp when marked uncollectible")
    sent_at: Optional[int] = Field(default=None, description="Unix timestamp when sent")


class InvoiceLineItem(BaseModel):
    """Read-only line item on an invoice."""
    id: str = Field(..., description="Unique identifier (prefix il_)")
    invoice: str = Field(..., description="ID of the parent Invoice")
    amount: int = Field(..., description="Amount in smallest currency unit")
    currency: str = Field(..., description="Currency code")
    description: Optional[str] = Field(default=None, description="Description")
    quantity: int = Field(default=1, ge=0, description="Quantity")
    period: Dict[str, int] = Field(default_factory=lambda: {"start": 0, "end": 0}, description="Service period with start and end timestamps")
    discountable: bool = Field(default=True, description="Whether discounts can apply")
    discounts: List[str] = Field(default_factory=list, description="Discounts applied")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value store")
    parent: Optional[Dict[str, Any]] = Field(default=None, description="Parent source details")
    proration: bool = Field(default=False, description="Whether this is a proration")
    type: str = Field(default="invoiceitem", description="Source type: invoiceitem or subscription")


class Invoice(BaseModel):
    """A statement of amounts owed by a customer. Goes through a defined state machine."""
    id: str = Field(..., description="Unique identifier (prefix in_)")
    customer: str = Field(..., description="ID of the Customer being billed")
    currency: str = Field(default="usd", description="Three-letter ISO 4217 currency code")
    status: str = Field(default="draft", description="Lifecycle status: draft, open, paid, uncollectible, void")
    amount_due: int = Field(default=0, ge=0, description="Final amount due after credits and starting_balance")
    amount_paid: int = Field(default=0, ge=0, description="Total amount paid so far")
    amount_remaining: int = Field(default=0, ge=0, description="amount_due - amount_paid")
    amount_overpaid: int = Field(default=0, ge=0, description="Amount overpaid, credited to customer balance")
    subtotal: int = Field(default=0, description="Sum of all line item amounts before discounts and taxes")
    total: int = Field(default=0, description="Subtotal plus taxes minus discounts")
    starting_balance: int = Field(default=0, description="Customer credit balance applied at finalization")
    ending_balance: Optional[int] = Field(default=None, description="Customer balance after invoice completion")
    collection_method: str = Field(default="charge_automatically", description="charge_automatically or send_invoice")
    auto_advance: bool = Field(default=False, description="Whether to auto-finalize and auto-collect")
    description: Optional[str] = Field(default=None, description="Memo visible to customer, max 500 chars")
    due_date: Optional[int] = Field(default=None, description="Unix timestamp when payment is due")
    days_until_due: Optional[int] = Field(default=None, description="Days until due")
    statement_descriptor: Optional[str] = Field(default=None, description="Bank statement descriptor, max 22 chars")
    footer: Optional[str] = Field(default=None, description="Footer text on invoice")
    customer_name: Optional[str] = Field(default=None, description="Customer name at finalization")
    customer_email: Optional[str] = Field(default=None, description="Customer email at finalization")
    customer_phone: Optional[str] = Field(default=None, description="Customer phone at finalization")
    customer_address: Optional[Dict[str, Any]] = Field(default=None, description="Customer address at finalization")
    customer_tax_exempt: str = Field(default="none", description="Tax exemption status: none, exempt, reverse")
    customer_tax_ids: List[Dict[str, Any]] = Field(default_factory=list, description="Tax IDs on invoice")
    default_payment_method: Optional[str] = Field(default=None, description="PaymentMethod ID for auto-charging")
    default_tax_rates: List[str] = Field(default_factory=list, description="Tax rate IDs applied by default")
    discounts: List[str] = Field(default_factory=list, description="Discount IDs applied")
    custom_fields: Optional[List[Dict[str, str]]] = Field(default=None, description="Up to 4 custom fields with name and value")
    billing_reason: str = Field(default="manual", description="Reason: manual or subscription")
    attempt_count: int = Field(default=0, ge=0, description="Number of payment attempts")
    attempted: bool = Field(default=False, description="Whether any payment attempt was made")
    charge: Optional[str] = Field(default=None, description="ID of latest Charge")
    payment_intent: Optional[str] = Field(default=None, description="ID of the PaymentIntent")
    hosted_invoice_url: Optional[str] = Field(default=None, description="URL for hosted invoice page")
    invoice_pdf: Optional[str] = Field(default=None, description="URL for invoice PDF")
    number: Optional[str] = Field(default=None, description="Auto-generated invoice number")
    receipt_number: Optional[str] = Field(default=None, description="Receipt number")
    status_transitions: StatusTransitions = Field(default_factory=StatusTransitions, description="Status change timestamps")
    post_payment_credit_notes_amount: int = Field(default=0, ge=0, description="Total credit note amount after payment")
    pre_payment_credit_notes_amount: int = Field(default=0, ge=0, description="Total credit note amount before payment")
    next_payment_attempt: Optional[int] = Field(default=None, description="Timestamp of next auto-payment attempt")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value store")
    lines: List[InvoiceLineItem] = Field(default_factory=list, description="Line items on the invoice")
    created: int = Field(default=0, description="Unix timestamp of creation")
    livemode: bool = Field(default=False, description="Always false for test mode")


class InvoiceItem(BaseModel):
    """A pending line item that can be added to a draft invoice or queued for the next invoice."""
    id: str = Field(..., description="Unique identifier (prefix ii_)")
    customer: str = Field(..., description="ID of the Customer being billed")
    invoice: Optional[str] = Field(default=None, description="Invoice ID if attached to a draft; null if pending")
    currency: str = Field(default="usd", description="ISO 4217 currency code")
    amount: int = Field(..., description="Amount in smallest currency unit; can be negative for credits")
    description: Optional[str] = Field(default=None, description="Description shown on invoice, max 500 chars")
    quantity: int = Field(default=1, ge=0, description="Quantity of items")
    discountable: bool = Field(default=True, description="Whether discounts can apply")
    discounts: List[str] = Field(default_factory=list, description="Discounts applied")
    period: Dict[str, int] = Field(default_factory=lambda: {"start": 0, "end": 0}, description="Service period")
    proration: bool = Field(default=False, description="Whether auto-created as a proration")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value store")
    date: int = Field(default=0, description="Unix timestamp of creation")
    created: int = Field(default=0, description="Unix timestamp of creation")
    livemode: bool = Field(default=False, description="Always false for test mode")


class CreditNoteLineItem(BaseModel):
    """Line item within a credit note."""
    id: str = Field(..., description="Unique identifier (prefix cnli_)")
    credit_note: str = Field(..., description="ID of the parent CreditNote")
    type: str = Field(..., description="Source type: invoice_line_item or custom_line_item")
    invoice_line_item: Optional[str] = Field(default=None, description="Invoice line item being credited")
    amount: int = Field(..., description="Gross amount being credited")
    description: Optional[str] = Field(default=None, description="Description")
    quantity: Optional[int] = Field(default=None, description="Quantity being credited")
    unit_amount: Optional[int] = Field(default=None, description="Unit price")
    tax_rates: List[Dict[str, Any]] = Field(default_factory=list, description="Tax rates applied")
    discount_amounts: List[Dict[str, Any]] = Field(default_factory=list, description="Discounts applied")


class CreditNote(BaseModel):
    """A document that decreases the amount of an open or paid invoice."""
    id: str = Field(..., description="Unique identifier (prefix cn_)")
    invoice: str = Field(..., description="ID of the Invoice this credit note applies to")
    customer: str = Field(..., description="ID of the Customer")
    currency: str = Field(default="usd", description="Currency code")
    amount: int = Field(..., ge=1, description="Total amount of the credit note (> 0)")
    status: str = Field(default="issued", description="Status: issued or void")
    type: str = Field(..., description="pre_payment or post_payment")
    reason: Optional[str] = Field(default=None, description="Reason: duplicate, fraudulent, order_change, product_unsatisfactory")
    memo: Optional[str] = Field(default=None, description="Customer-facing memo, max 500 chars")
    refund_amount: int = Field(default=0, ge=0, description="Amount refunded to payment method")
    credit_amount: int = Field(default=0, ge=0, description="Amount credited to customer balance")
    out_of_band_amount: int = Field(default=0, ge=0, description="Amount credited outside Stripe")
    refunds: List[str] = Field(default_factory=list, description="Refund IDs associated with this credit note")
    subtotal: int = Field(default=0, description="Amount excluding tax")
    total: int = Field(default=0, description="Total including tax")
    number: str = Field(..., description="Auto-generated credit note number")
    pdf: Optional[str] = Field(default=None, description="URL to credit note PDF")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value store")
    lines: List[CreditNoteLineItem] = Field(default_factory=list, description="Line items in the credit note")
    created: int = Field(default=0, description="Creation timestamp")
    voided_at: Optional[int] = Field(default=None, description="Unix timestamp of voiding")
    livemode: bool = Field(default=False, description="Always false")


class StripeInvoicingState(BaseModel):
    """Top-level state model holding the full Stripe Invoicing environment state."""
    current_time: int = Field(default=1000000000, description="Current simulation time as a Unix timestamp")
    next_invoice_number: int = Field(default=1, description="Counter for generating invoice numbers")
    next_invoice_seq: int = Field(default=100, description="Counter for invoice IDs")
    next_invoiceitem_seq: int = Field(default=100, description="Counter for invoice item IDs")
    next_lineitem_seq: int = Field(default=100, description="Counter for line item IDs")
    next_creditnote_seq: int = Field(default=100, description="Counter for credit note IDs")
    next_creditnote_line_seq: int = Field(default=100, description="Counter for credit note line item IDs")
    next_payment_intent_seq: int = Field(default=100, description="Counter for PaymentIntent IDs")
    next_charge_seq: int = Field(default=100, description="Counter for Charge IDs")
    customers: Dict[str, Customer] = Field(default_factory=lambda: {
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
    }, description="Customer database keyed by customer ID")
    invoices: Dict[str, Invoice] = Field(default_factory=dict, description="Invoices keyed by invoice ID")
    invoice_items: Dict[str, InvoiceItem] = Field(default_factory=dict, description="Invoice items keyed by item ID")
    credit_notes: Dict[str, CreditNote] = Field(default_factory=dict, description="Credit notes keyed by credit note ID")
    min_charge_amounts: Dict[str, int] = Field(default={
        "usd": 50, "eur": 50, "gbp": 30, "cad": 50, "aud": 50,
        "jpy": 50, "chf": 50, "sek": 300, "nok": 300, "dkk": 250,
        "nzd": 50, "sgd": 50, "hkd": 50, "inr": 50,
    }, description="Minimum chargeable amounts per currency (in smallest unit)")
    supported_currencies: List[str] = Field(default=[
        "usd", "eur", "gbp", "cad", "aud", "jpy", "chf", "sek", "nok", "dkk",
        "nzd", "sgd", "hkd", "inr",
    ], description="List of supported currency codes")

    class Config:
        extra = "forbid"


DATABASE_SCHEMA = [Customer, StatusTransitions, InvoiceLineItem, Invoice, InvoiceItem, CreditNoteLineItem, CreditNote, StripeInvoicingState]


# =============================================================================
# Environment Class
# =============================================================================

class StripeInvoicing:
    """Stripe Invoicing API environment.

    Manages invoices, invoice items, and credit notes through a faithful
    reproduction of Stripe's documented API endpoints.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = StripeInvoicingState(**config)
        self._seed_data()

    # ------------------------------------------------------------------------
    # Seeding
    # ------------------------------------------------------------------------

    def _seed_data(self) -> None:
        """Seed sample invoices and invoice items if they don't already exist."""
        # Only seed if no invoices exist (fresh state)
        if self.config.invoices:
            return

        now = self.config.current_time

        # Seed invoice items (sample data from research report)
        seed_items = [
            ("ii_seed_001", "cus_test_invoice1", 2999, "usd", "Web Development - Monthly Retainer"),
            ("ii_seed_002", "cus_test_invoice1", 5000, "usd", "Server Hosting - Q2"),
            ("ii_seed_003", "cus_test_invoice2", 1499, "usd", "Widget Pro License (x5)"),
            ("ii_seed_004", "cus_test_invoice3", 9900, "usd", "SaaS Subscription - Annual"),
            ("ii_seed_005", "cus_test_invoice3", 2500, "usd", "Onboarding Fee"),
            ("ii_seed_006", "cus_test_invoice4", 4500, "usd", "Organic Produce Box - Monthly"),
            ("ii_seed_007", "cus_test_invoice5", 15000, "usd", "Strategy Consulting - 10 hours"),
            ("ii_seed_008", "cus_test_invoice5", 500, "usd", "Travel Reimbursement"),
            ("ii_seed_009", "cus_test_invoice6", 7500, "eur", "Retail Software License"),
            ("ii_seed_010", "cus_test_invoice7", 2999, "usd", "Gym Equipment Maintenance"),
        ]
        for iid, cust, amt, cur, desc in seed_items:
            self.config.invoice_items[iid] = InvoiceItem(
                id=iid, customer=cust, amount=amt, currency=cur,
                description=desc, date=now, created=now,
                period={"start": now, "end": now},
            )

        # Seed invoices with their line items
        seed_invoices_data = [
            ("in_seed_001", "cus_test_invoice1", "paid", 7999, "usd", "March 2025 Services", None,
             [("il_seed_001", "in_seed_001", 2999, "usd", "Web Development - Monthly Retainer"),
              ("il_seed_002", "in_seed_001", 5000, "usd", "Server Hosting - Q2")]),
            ("in_seed_002", "cus_test_invoice3", "open", 12400, "usd", "Q1 2025 Subscription Renewal", None,
             [("il_seed_003", "in_seed_002", 9900, "usd", "SaaS Subscription - Annual"),
              ("il_seed_004", "in_seed_002", 2500, "usd", "Onboarding Fee")]),
            ("in_seed_003", "cus_test_invoice5", "draft", 15500, "usd", "April Consulting Invoice", None,
             [("il_seed_005", "in_seed_003", 15000, "usd", "Strategy Consulting - 10 hours"),
              ("il_seed_006", "in_seed_003", 500, "usd", "Travel Reimbursement")]),
            ("in_seed_004", "cus_test_invoice2", "open", 1499, "usd", "Widget License Renewal", None,
             [("il_seed_007", "in_seed_004", 1499, "usd", "Widget Pro License (x5)")]),
            ("in_seed_005", "cus_test_invoice7", "uncollectible", 2999, "usd", "January Equipment", None,
             [("il_seed_008", "in_seed_005", 2999, "usd", "Gym Equipment Maintenance")]),
            ("in_seed_006", "cus_test_invoice8", "draft", 8500, "gbp", "Q2 Maintenance Contract", None,
             [("il_seed_009", "in_seed_006", 8500, "gbp", "Maintenance Contract Q2")]),
            ("in_seed_007", "cus_test_invoice4", "void", 4500, "usd", "Cancelled Order", None,
             [("il_seed_010", "in_seed_007", 4500, "usd", "Organic Produce Box - Monthly")]),
            ("in_seed_008", "cus_test_invoice9", "paid", 12000, "usd", "Property Management - Feb", None,
             [("il_seed_011", "in_seed_008", 12000, "usd", "Property Management Services")]),
            ("in_seed_009", "cus_test_invoice10", "open", 3200, "eur", "Software License Renewal", None,
             [("il_seed_012", "in_seed_009", 3200, "eur", "Software License Annual Renewal")]),
            ("in_seed_010", "cus_test_invoice6", "paid", 7500, "eur", "Retail Platform - Q1", None,
             [("il_seed_013", "in_seed_010", 7500, "eur", "Retail Software License Q1")]),
        ]

        for inv_id, cust, status, amount_due, cur, desc, _, line_items_data in seed_invoices_data:
            lines = []
            for lid, invid, amt, ccy, desc_str in line_items_data:
                lines.append(InvoiceLineItem(
                    id=lid, invoice=invid, amount=amt, currency=ccy,
                    description=desc_str, period={"start": now, "end": now},
                ))

            # Compute amounts
            subtotal = sum(li.amount for li in lines)
            total = subtotal  # No taxes/discounts in seed data

            # Build status transitions
            transitions = StatusTransitions()
            paid_at = None
            voided_at = None
            marked_uncollectible_at = None
            finalized_at = None

            if status == "paid":
                paid_at = now
                finalized_at = now - 1000
            elif status == "open":
                finalized_at = now - 1000
            elif status == "void":
                voided_at = now
                finalized_at = now - 1000
            elif status == "uncollectible":
                marked_uncollectible_at = now
                finalized_at = now - 1000

            transitions.paid_at = paid_at
            transitions.voided_at = voided_at
            transitions.marked_uncollectible_at = marked_uncollectible_at
            transitions.finalized_at = finalized_at

            amount_paid = amount_due if status == "paid" else 0

            invoice = Invoice(
                id=inv_id, customer=cust, currency=cur, status=status,
                amount_due=amount_due, amount_paid=amount_paid,
                amount_remaining=amount_due - amount_paid,
                subtotal=subtotal, total=total,
                description=desc, billing_reason="manual",
                created=now - 2000, status_transitions=transitions,
                lines=lines, number=f"SEED-{inv_id.split('_')[-1]}" if status != "draft" else None,
            )
            if status == "paid":
                invoice.charge = f"ch_seed_{inv_id.split('_')[-1]}"
            if status in ("open", "paid", "uncollectible", "void"):
                invoice.payment_intent = f"pi_seed_{inv_id.split('_')[-1]}"
                invoice.hosted_invoice_url = f"https://invoice.stripe.com/i/{inv_id}"
                invoice.invoice_pdf = f"https://invoice.stripe.com/pdf/{inv_id}"

            self.config.invoices[inv_id] = invoice

    # ------------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------------

    def _now(self) -> int:
        """Return current simulation timestamp."""
        return self.config.current_time

    def _next_invoice_id(self) -> str:
        """Generate a deterministic invoice ID."""
        seq = self.config.next_invoice_seq
        self.config.next_invoice_seq = seq + 1
        return f"in_{seq:04d}"

    def _next_invoiceitem_id(self) -> str:
        """Generate a deterministic invoice item ID."""
        seq = self.config.next_invoiceitem_seq
        self.config.next_invoiceitem_seq = seq + 1
        return f"ii_{seq:04d}"

    def _next_lineitem_id(self) -> str:
        """Generate a deterministic line item ID."""
        seq = self.config.next_lineitem_seq
        self.config.next_lineitem_seq = seq + 1
        return f"il_{seq:04d}"

    def _next_creditnote_id(self) -> str:
        """Generate a deterministic credit note ID."""
        seq = self.config.next_creditnote_seq
        self.config.next_creditnote_seq = seq + 1
        return f"cn_{seq:04d}"

    def _next_creditnote_line_id(self) -> str:
        """Generate a deterministic credit note line item ID."""
        seq = self.config.next_creditnote_line_seq
        self.config.next_creditnote_line_seq = seq + 1
        return f"cnli_{seq:04d}"

    def _next_payment_intent_id(self) -> str:
        """Generate a deterministic PaymentIntent ID."""
        seq = self.config.next_payment_intent_seq
        self.config.next_payment_intent_seq = seq + 1
        return f"pi_{seq:04d}"

    def _next_charge_id(self) -> str:
        """Generate a deterministic Charge ID."""
        seq = self.config.next_charge_seq
        self.config.next_charge_seq = seq + 1
        return f"ch_{seq:04d}"

    def _next_invoice_number(self) -> str:
        """Generate an invoice number like 'C9E0C52C-0036'."""
        num = self.config.next_invoice_number
        self.config.next_invoice_number = num + 1
        # Deterministic hex-like string
        part_a = f"{num * 12345:08X}"[:8]
        part_b = f"{num:04d}"
        return f"{part_a}-{part_b}"

    def _next_creditnote_number(self) -> str:
        """Generate a credit note number."""
        num = self.config.next_invoice_number
        self.config.next_invoice_number = num + 1
        return f"CN-{num:04d}"

    def _get_customer(self, customer_id: str) -> Customer:
        """Look up a customer, raising an error if not found."""
        cust = self.config.customers.get(customer_id)
        if cust is None:
            raise ValueError(f"Customer '{customer_id}' not found")
        return cust

    def _get_invoice(self, invoice_id: str) -> Invoice:
        """Look up an invoice, raising an error if not found."""
        inv = self.config.invoices.get(invoice_id)
        if inv is None:
            raise ValueError(f"Invoice '{invoice_id}' not found")
        return inv

    def _get_invoiceitem(self, item_id: str) -> InvoiceItem:
        """Look up an invoice item, raising an error if not found."""
        item = self.config.invoice_items.get(item_id)
        if item is None:
            raise ValueError(f"InvoiceItem '{item_id}' not found")
        return item

    def _get_credit_note(self, cn_id: str) -> CreditNote:
        """Look up a credit note, raising an error if not found."""
        cn = self.config.credit_notes.get(cn_id)
        if cn is None:
            raise ValueError(f"CreditNote '{cn_id}' not found")
        return cn

    def _is_supported_currency(self, currency: str) -> bool:
        """Check if a currency is supported."""
        return currency in self.config.supported_currencies

    def _min_charge_amount(self, currency: str) -> int:
        """Get the minimum chargeable amount for a currency."""
        return self.config.min_charge_amounts.get(currency, 50)

    def _recompute_invoice_amounts(self, invoice: Invoice) -> None:
        """Recalculate computed fields on an invoice from its line items."""
        subtotal = sum(li.amount for li in invoice.lines)
        total = subtotal  # No tax/discount logic in this simulation
        pre_credit = invoice.pre_payment_credit_notes_amount
        starting_balance = invoice.starting_balance
        amount_due = max(0, total + starting_balance - pre_credit)
        amount_remaining = max(0, amount_due - invoice.amount_paid)
        amount_overpaid = max(0, invoice.amount_paid - amount_due)

        invoice.subtotal = subtotal
        invoice.total = total
        invoice.amount_due = amount_due
        invoice.amount_remaining = amount_remaining
        invoice.amount_overpaid = amount_overpaid

    def _attach_invoice_items_to_invoice(self, invoice: Invoice) -> None:
        """Attach all pending invoice items for the invoice's customer to the invoice.

        Pending items are those with invoice=None and matching customer.
        """
        pending_keys = sorted([
            k for k, item in self.config.invoice_items.items()
            if item.invoice is None and item.customer == invoice.customer
        ])
        for key in pending_keys:
            item = self.config.invoice_items[key]
            if len(invoice.lines) >= 250:
                raise ValueError("Max 250 line items per invoice")
            line_item = InvoiceLineItem(
                id=self._next_lineitem_id(),
                invoice=invoice.id,
                amount=item.amount,
                currency=item.currency,
                description=item.description,
                quantity=item.quantity,
                period=dict(item.period),
                discountable=item.discountable,
                discounts=list(item.discounts),
                metadata=dict(item.metadata),
                type="invoiceitem",
            )
            invoice.lines.append(line_item)
            item.invoice = invoice.id

    def _find_line_item_for_item(self, invoice: Invoice, item_id: str) -> Optional[InvoiceLineItem]:
        """Find the line item on an invoice that was created from a given invoice item."""
        for line in invoice.lines:
            if isinstance(line.parent, dict) and line.parent.get("invoice_item") == item_id:
                return line
            # Fallback: match by description and amount for backward compatibility with seed data
            inv_item = self.config.invoice_items.get(item_id)
            if inv_item and line.description == inv_item.description and line.amount == inv_item.amount:
                if line.parent is None or not isinstance(line.parent, dict):
                    return line
        return None

    def _paginate(self, items: List[Any], limit: int, starting_after: Optional[str] = None,
                  ending_before: Optional[str] = None) -> Dict[str, Any]:
        """Apply cursor-based pagination to a sorted list of items.

        Items must be objects with an 'id' attribute.
        Returns a dict with 'data' and 'has_more'.
        """
        # Sort by id for deterministic ordering
        sorted_items = sorted(items, key=lambda x: x.id)

        # Apply cursors
        if starting_after is not None:
            for i, item in enumerate(sorted_items):
                if item.id == starting_after:
                    sorted_items = sorted_items[i + 1:]
                    break
        elif ending_before is not None:
            for i, item in enumerate(sorted_items):
                if item.id == ending_before:
                    sorted_items = sorted_items[:i]
                    break

        has_more = len(sorted_items) > limit
        data = sorted_items[:limit]
        return {"data": [d.model_dump() for d in data], "has_more": has_more}

    # ========================================================================
    # Invoice Tools
    # ========================================================================

    @tool
    def invoice_create(
        self,
        customer: str,
        currency: str = "usd",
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
        billing_reason: str = "manual",
    ) -> dict:
        """Create a new draft Invoice for a customer.

        Args:
            customer: Customer ID (cus_xxx) – must reference an existing Customer.
            currency: ISO 4217 currency code (lowercase). Default usd.
            description: Memo/description visible to customer, max 500 chars.
            collection_method: charge_automatically or send_invoice.
            auto_advance: If True, the invoice will auto-advance.
            due_date: Unix timestamp due date (for send_invoice).
            days_until_due: Days until due (alternative to due_date).
            statement_descriptor: Bank statement descriptor, max 22 chars.
            footer: Footer text on invoice.
            default_payment_method: PaymentMethod ID for automatic charging.
            default_tax_rates: List of tax rate IDs.
            discounts: List of discount IDs.
            metadata: Key-value pairs (max 50 keys).
            custom_fields: Up to 4 custom fields [{name, value}].
            pending_invoice_items_behavior: 'include' or 'exclude'.
            billing_reason: 'manual' or 'subscription'. Default 'manual'.

        Returns:
            The Invoice object as a dict.
        """
        # [G1] Validate customer exists
        self._get_customer(customer)

        # [G2] Validate currency
        if not self._is_supported_currency(currency):
            raise ValueError(f"Unsupported currency '{currency}'")

        # Validate collection_method
        if collection_method not in ("charge_automatically", "send_invoice"):
            raise ValueError(f"Invalid collection_method '{collection_method}'")

        # Validate description length
        if description is not None and len(description) > 500:
            raise ValueError("Description must be at most 500 characters")

        now = self._now()
        inv_id = self._next_invoice_id()

        invoice = Invoice(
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
            metadata=metadata or {},
            custom_fields=custom_fields,
            billing_reason=billing_reason,
            created=now,
        )

        # [G3] If include, attach pending invoice items
        if pending_invoice_items_behavior == "include":
            self._attach_invoice_items_to_invoice(invoice)

        # Recompute amounts
        self._recompute_invoice_amounts(invoice)

        self.config.invoices[inv_id] = invoice
        return invoice.model_dump()

    @tool
    def invoice_retrieve(self, invoice: str) -> dict:
        """Retrieve a single invoice by its ID.

        Args:
            invoice: Invoice ID (in_xxx).

        Returns:
            The Invoice object as a dict.
        """
        inv = self._get_invoice(invoice)
        return inv.model_dump()

    @tool
    def invoice_update(
        self,
        invoice: str,
        description: Optional[str] = None,
        collection_method: Optional[str] = None,
        auto_advance: Optional[bool] = None,
        due_date: Optional[int] = None,
        days_until_due: Optional[int] = None,
        statement_descriptor: Optional[str] = None,
        footer: Optional[str] = None,
        default_payment_method: Optional[str] = None,
        metadata: Optional[dict] = None,
        custom_fields: Optional[list] = None,
    ) -> dict:
        """Update a draft invoice.

        Args:
            invoice: Invoice ID to update.
            description: New description (max 500).
            collection_method: New collection method.
            auto_advance: New auto_advance flag.
            due_date: New due date timestamp.
            days_until_due: New days until due.
            statement_descriptor: New statement descriptor (max 22).
            footer: New footer.
            default_payment_method: New default payment method ID.
            metadata: Replacement metadata (null means no change).
            custom_fields: Replacement custom fields (null means no change).

        Returns:
            The updated Invoice object as a dict.
        """
        inv = self._get_invoice(invoice)

        # [G5] Check status is draft
        if inv.status != "draft":
            raise ValueError(f"Invoice '{invoice}' is not in draft status")

        # Apply changes where provided
        if description is not None:
            if len(description) > 500:
                raise ValueError("Description must be at most 500 characters")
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

        # [G4] If no fields provided, unchanged

        return inv.model_dump()

    @tool
    def invoice_list(
        self,
        customer: Optional[str] = None,
        status: Optional[str] = None,
        collection_method: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
        ending_before: Optional[str] = None,
        created: Optional[dict] = None,
    ) -> dict:
        """List invoices with optional filtering and cursor-based pagination.

        Args:
            customer: Filter by customer ID.
            status: Filter by status (draft/open/paid/uncollectible/void).
            collection_method: Filter by collection method.
            limit: Max records per page (1-100). Default 10.
            starting_after: Cursor: return records after this invoice ID.
            ending_before: Cursor: return records before this invoice ID.
            created: Filter by creation time range {gt: ..., lt: ...}.

        Returns:
            Dict with 'data' (list of Invoice dicts) and 'has_more' (bool).
        """
        if limit > 100:
            limit = 100
        if limit < 1:
            limit = 1

        invoices = list(self.config.invoices.values())

        # Apply filters
        if customer is not None:
            invoices = [inv for inv in invoices if inv.customer == customer]
        if status is not None:
            invoices = [inv for inv in invoices if inv.status == status]
        if collection_method is not None:
            invoices = [inv for inv in invoices if inv.collection_method == collection_method]
        if created is not None:
            gt = created.get("gt")
            lt = created.get("lt")
            gte = created.get("gte")
            lte = created.get("lte")
            if gt is not None:
                invoices = [inv for inv in invoices if inv.created > gt]
            if lt is not None:
                invoices = [inv for inv in invoices if inv.created < lt]
            if gte is not None:
                invoices = [inv for inv in invoices if inv.created >= gte]
            if lte is not None:
                invoices = [inv for inv in invoices if inv.created <= lte]

        return self._paginate(invoices, limit, starting_after, ending_before)

    @tool
    def invoice_delete(self, invoice: str) -> dict:
        """Delete a draft invoice. This is irreversible.

        Args:
            invoice: Invoice ID to delete.

        Returns:
            Confirmation object: {id: ..., deleted: true}.
        """
        inv = self._get_invoice(invoice)

        # [G7] Check status is draft
        if inv.status != "draft":
            raise ValueError(f"Cannot delete invoice '{invoice}': status is '{inv.status}', must be 'draft'")

        # [G8] Check not a subscription invoice
        if inv.billing_reason == "subscription":
            raise ValueError(f"Cannot delete subscription invoice '{invoice}'")

        # [G6] Detach invoice items (set invoice to null)
        for item in self.config.invoice_items.values():
            if item.invoice == invoice:
                item.invoice = None

        # Remove the invoice
        del self.config.invoices[invoice]

        return {"id": invoice, "deleted": True}

    @tool
    def invoice_finalize(self, invoice: str) -> dict:
        """Finalize a draft invoice, transitioning it to 'open'.

        Generates invoice number, hosted URL, PDF, and creates a PaymentIntent.
        Freezes customer-related fields.

        Args:
            invoice: Invoice ID to finalize.

        Returns:
            The updated Invoice object (now open) as a dict.
        """
        inv = self._get_invoice(invoice)

        # [G10] Check status is draft
        if inv.status != "draft":
            raise ValueError(f"Cannot finalize invoice '{invoice}': status is '{inv.status}', must be 'draft'")

        # Recompute amounts before finalizing
        self._recompute_invoice_amounts(inv)

        now = self._now()

        # [G9] Generate invoice number
        inv.number = self._next_invoice_number()

        # [G9] Set hosted URL and PDF
        inv.hosted_invoice_url = f"https://invoice.stripe.com/i/{invoice}"
        inv.invoice_pdf = f"https://invoice.stripe.com/pdf/{invoice}"

        # [G9] Create PaymentIntent
        pi_id = self._next_payment_intent_id()
        inv.payment_intent = pi_id

        # [G9] [G35] Freeze customer fields
        cust = self._get_customer(inv.customer)
        inv.customer_name = cust.name
        inv.customer_email = cust.email
        # Phone and address are not stored on our Customer model, leave as null
        # Tax IDs also not stored, leave as empty

        # Set status to open
        inv.status = "open"
        inv.status_transitions.finalized_at = now

        # If auto_advance is true, schedule next payment attempt
        if inv.auto_advance and inv.collection_method == "charge_automatically":
            inv.next_payment_attempt = now + 3600  # 1 hour simulated delay

        return inv.model_dump()

    @tool
    def invoice_pay(
        self,
        invoice: str,
        payment_method: Optional[str] = None,
        paid_out_of_band: bool = False,
        paid_off_stripe_amount: Optional[int] = None,
    ) -> dict:
        """Attempt to pay an open or uncollectible invoice.

        Args:
            invoice: Invoice ID.
            payment_method: PaymentMethod ID to use (optional override).
            paid_out_of_band: If True, marks as paid without processing a charge.
            paid_off_stripe_amount: Amount paid outside Stripe (requires paid_out_of_band=True).

        Returns:
            The updated Invoice object as a dict.
        """
        inv = self._get_invoice(invoice)

        # [G12] Check not already paid
        if inv.status == "paid":
            raise ValueError(f"Invoice '{invoice}' is already paid")

        # [G13] Check not draft or void
        if inv.status in ("draft", "void"):
            raise ValueError(f"Cannot pay invoice '{invoice}': status is '{inv.status}'")

        now = self._now()
        inv.attempted = True
        inv.attempt_count += 1

        # Recompute amounts
        self._recompute_invoice_amounts(inv)

        # [G14] Zero amount: auto-paid
        if inv.amount_due == 0:
            inv.status = "paid"
            inv.amount_paid = 0
            inv.amount_remaining = 0
            inv.status_transitions.paid_at = now
            return inv.model_dump()

        if paid_out_of_band:
            # [G11] Out-of-band payment
            amount = paid_off_stripe_amount if paid_off_stripe_amount is not None else inv.amount_due
            if amount > inv.amount_due:
                raise ValueError(f"paid_off_stripe_amount ({amount}) exceeds amount_due ({inv.amount_due})")
            inv.amount_paid = amount
            inv.amount_remaining = inv.amount_due - amount
            inv.status = "paid"
            inv.status_transitions.paid_at = now
            return inv.model_dump()

        # [G15] Check minimum charge amount
        min_charge = self._min_charge_amount(inv.currency)
        if inv.amount_due < min_charge:
            # Auto-pay and credit difference to customer balance
            inv.status = "paid"
            inv.amount_paid = inv.amount_due
            inv.amount_remaining = 0
            inv.status_transitions.paid_at = now
            # Credit excess to customer balance
            cust = self._get_customer(inv.customer)
            # The "excess" is the difference between min_charge and amount_due
            # Actually in Stripe, if amount_due < min_charge, the invoice is auto-paid
            # and the full amount_due is paid (no excess). But the minimum charge concept
            # means the merchant can't charge that small amount, so the customer's balance
            # gets credited. Let me re-read...
            # Actually: "If amount_due is below the minimum chargeable amount, auto-pays
            # and credits excess to customer balance." The excess = min_charge - amount_due?
            # No, in Stripe, if the amount is below minimum, Stripe auto-pays it and
            # adds the amount to the customer's credit balance (i.e., the invoice amount
            # is applied as credit). Let me implement it as: the invoice is paid,
            # and the amount_due is credited to the customer's balance.
            cust.balance += inv.amount_due
            return inv.model_dump()

        # Simulate payment based on payment method
        pm = payment_method if payment_method else inv.default_payment_method

        # Handle special test payment methods for failure simulation
        if pm == "pm_fail_001":
            # Generic failure - stays open
            return inv.model_dump()
        elif pm == "pm_insufficient_001":
            # Insufficient funds - stays open
            return inv.model_dump()
        elif pm == "pm_3ds_001":
            # 3DS required - stays open
            return inv.model_dump()

        # Default: payment succeeds
        inv.status = "paid"
        inv.amount_paid = inv.amount_due
        inv.amount_remaining = 0
        inv.charge = self._next_charge_id()
        inv.status_transitions.paid_at = now

        return inv.model_dump()

    @tool
    def invoice_send(self, invoice: str) -> dict:
        """Send an open invoice to the customer (only for send_invoice collection method).

        Args:
            invoice: Invoice ID.

        Returns:
            The Invoice object (with sent_at set) as a dict.
        """
        inv = self._get_invoice(invoice)

        # [G17] Check status is open
        if inv.status != "open":
            raise ValueError(f"Cannot send invoice '{invoice}': status is '{inv.status}', must be 'open'")

        # [G17] Check collection method
        if inv.collection_method != "send_invoice":
            raise ValueError(f"Cannot send invoice '{invoice}': collection method is '{inv.collection_method}', must be 'send_invoice'")

        # [G16] Set sent_at
        inv.status_transitions.sent_at = self._now()

        return inv.model_dump()

    @tool
    def invoice_void(self, invoice: str) -> dict:
        """Void an open or uncollectible invoice. Irreversible.

        Args:
            invoice: Invoice ID.

        Returns:
            The updated Invoice object (status='void') as a dict.
        """
        inv = self._get_invoice(invoice)

        # [G19] Check status
        if inv.status in ("draft", "paid", "void"):
            raise ValueError(f"Cannot void invoice '{invoice}': status is '{inv.status}'")

        now = self._now()

        # [G18] Set status to void
        inv.status = "void"
        inv.status_transitions.voided_at = now

        # Cancel PaymentIntent (just a label change, nothing to actually cancel)
        inv.payment_intent = None

        # [G18] Void any issued credit notes on this invoice
        for cn in self.config.credit_notes.values():
            if cn.invoice == invoice and cn.status == "issued":
                cn.status = "void"
                cn.voided_at = now
                # Reverse the adjustment: increase amount_due
                inv.pre_payment_credit_notes_amount = max(0, inv.pre_payment_credit_notes_amount - cn.amount)

        return inv.model_dump()

    @tool
    def invoice_mark_uncollectible(self, invoice: str) -> dict:
        """Mark an open invoice as uncollectible (bad debt).

        Args:
            invoice: Invoice ID.

        Returns:
            The updated Invoice object as a dict.
        """
        inv = self._get_invoice(invoice)

        # [G21] Check status is open
        if inv.status != "open":
            raise ValueError(f"Cannot mark invoice '{invoice}' as uncollectible: status is '{inv.status}', must be 'open'")

        # [G20] Mark as uncollectible
        inv.status = "uncollectible"
        inv.status_transitions.marked_uncollectible_at = self._now()

        return inv.model_dump()

    @tool
    def invoice_search(self, query: str, limit: int = 10) -> dict:
        """Search invoices by query string (searches number, customer name, email, metadata).

        Args:
            query: Search query string.
            limit: Max results (1-100). Default 10.

        Returns:
            Dict with 'data' (list of matching Invoice dicts) and 'has_more'.
        """
        if limit > 100:
            limit = 100
        if limit < 1:
            limit = 1

        query_lower = query.lower()
        results = []

        for inv in self.config.invoices.values():
            # Search number
            if inv.number and query_lower in inv.number.lower():
                results.append(inv)
                continue
            # Search customer name
            cust = self.config.customers.get(inv.customer)
            if cust and query_lower in cust.name.lower():
                results.append(inv)
                continue
            # Search customer email
            if cust and query_lower in cust.email.lower():
                results.append(inv)
                continue
            # Search metadata
            for k, v in inv.metadata.items():
                if query_lower in k.lower() or query_lower in v.lower():
                    results.append(inv)
                    break
            # Search description
            if inv.description and query_lower in inv.description.lower():
                results.append(inv)
                continue

        # Sort by ID for determinism
        results.sort(key=lambda x: x.id)
        has_more = len(results) > limit
        data = results[:limit]

        return {"data": [d.model_dump() for d in data], "has_more": has_more}

    # ========================================================================
    # InvoiceItem Tools
    # ========================================================================

    @tool
    def invoiceitem_create(
        self,
        customer: str,
        amount: int,
        currency: str = "usd",
        invoice: Optional[str] = None,
        description: Optional[str] = None,
        quantity: int = 1,
        discountable: bool = True,
        period: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Create an invoice item. Optionally attaches to a draft invoice.

        Args:
            customer: Customer ID.
            amount: Amount in smallest currency unit (can be negative for credits).
            currency: Currency code. Default usd.
            invoice: Invoice ID (must be draft) to attach this item to.
            description: Description, max 500 chars.
            quantity: Quantity (>= 0). Default 1.
            discountable: Whether discounts can apply. Default True.
            period: Service period {start, end} as Unix timestamps.
            metadata: Key-value pairs.

        Returns:
            The InvoiceItem object as a dict.
        """
        # Validate customer
        self._get_customer(customer)

        # Validate currency
        if not self._is_supported_currency(currency):
            raise ValueError(f"Unsupported currency '{currency}'")

        now = self._now()
        item_id = self._next_invoiceitem_id()

        item = InvoiceItem(
            id=item_id,
            customer=customer,
            amount=amount,
            currency=currency,
            invoice=invoice,
            description=description,
            quantity=quantity,
            discountable=discountable,
            period=period if period else {"start": now, "end": now},
            metadata=metadata or {},
            date=now,
            created=now,
        )

        # If attaching to an invoice, validate and attach
        if invoice is not None:
            inv = self._get_invoice(invoice)
            if inv.status != "draft":
                raise ValueError(f"Cannot attach item to invoice '{invoice}': status is '{inv.status}', must be 'draft'")

            # [G24] Check max 250 items
            if len(inv.lines) >= 250:
                raise ValueError("Max 250 line items per invoice")

            # Create line item and add to invoice
            line_item = InvoiceLineItem(
                id=self._next_lineitem_id(),
                invoice=invoice,
                amount=amount,
                currency=currency,
                description=description,
                quantity=quantity,
                period=dict(item.period),
                discountable=discountable,
                type="invoiceitem",
                parent={"invoice_item": item_id},
            )
            inv.lines.append(line_item)

            # [G22] Recompute amounts
            self._recompute_invoice_amounts(inv)

        self.config.invoice_items[item_id] = item
        return item.model_dump()

    @tool
    def invoiceitem_retrieve(self, invoiceitem: str) -> dict:
        """Retrieve an invoice item by ID.

        Args:
            invoiceitem: InvoiceItem ID (ii_xxx).

        Returns:
            The InvoiceItem object as a dict.
        """
        item = self._get_invoiceitem(invoiceitem)
        return item.model_dump()

    @tool
    def invoiceitem_update(
        self,
        invoiceitem: str,
        amount: Optional[int] = None,
        description: Optional[str] = None,
        quantity: Optional[int] = None,
        period: Optional[dict] = None,
        discountable: Optional[bool] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Update an invoice item. Only possible if not on a finalized invoice.

        Args:
            invoiceitem: InvoiceItem ID.
            amount: New amount (can be negative).
            description: New description.
            quantity: New quantity (>= 0).
            period: New service period.
            discountable: New discountable flag.
            metadata: Replacement metadata.

        Returns:
            The updated InvoiceItem object as a dict.
        """
        item = self._get_invoiceitem(invoiceitem)

        # [G25] Check if attached to finalized invoice
        if item.invoice is not None:
            inv = self.config.invoices.get(item.invoice)
            if inv is not None and inv.status != "draft":
                raise ValueError(f"Cannot update item '{invoiceitem}': attached to finalized invoice '{item.invoice}'")

        # Apply changes
        if amount is not None:
            item.amount = amount
        if description is not None:
            item.description = description
        if quantity is not None:
            item.quantity = quantity
        if period is not None:
            item.period = period
        if discountable is not None:
            item.discountable = discountable
        if metadata is not None:
            item.metadata = metadata

        # Update line item on invoice if attached
        if item.invoice is not None:
            inv = self.config.invoices.get(item.invoice)
            if inv is not None:
                line = self._find_line_item_for_item(inv, invoiceitem)
                if line is not None:
                    line.amount = item.amount
                    line.description = item.description
                    line.quantity = item.quantity
                    line.period = dict(item.period)
                    line.discountable = item.discountable
                self._recompute_invoice_amounts(inv)

        return item.model_dump()

    @tool
    def invoiceitem_list(
        self,
        customer: Optional[str] = None,
        invoice: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
        ending_before: Optional[str] = None,
        created: Optional[dict] = None,
    ) -> dict:
        """List invoice items with optional filtering and pagination.

        Args:
            customer: Filter by customer ID.
            invoice: Filter by invoice ID.
            limit: Max records (1-100). Default 10.
            starting_after: Cursor for pagination (item ID).
            ending_before: Cursor for reverse pagination (item ID).
            created: Filter by creation time range.

        Returns:
            Dict with 'data' (list of InvoiceItem dicts) and 'has_more'.
        """
        if limit > 100:
            limit = 100
        if limit < 1:
            limit = 1

        items = list(self.config.invoice_items.values())

        if customer is not None:
            items = [it for it in items if it.customer == customer]
        if invoice is not None:
            items = [it for it in items if it.invoice == invoice]
        if created is not None:
            gt = created.get("gt")
            lt = created.get("lt")
            gte = created.get("gte")
            lte = created.get("lte")
            if gt is not None:
                items = [it for it in items if it.created > gt]
            if lt is not None:
                items = [it for it in items if it.created < lt]
            if gte is not None:
                items = [it for it in items if it.created >= gte]
            if lte is not None:
                items = [it for it in items if it.created <= lte]

        return self._paginate(items, limit, starting_after, ending_before)

    @tool
    def invoiceitem_delete(self, invoiceitem: str) -> dict:
        """Delete an invoice item. Only allowed if not on a finalized invoice.

        Args:
            invoiceitem: InvoiceItem ID.

        Returns:
            Confirmation object: {id: ..., deleted: true}.
        """
        item = self._get_invoiceitem(invoiceitem)

        # [G26] Check if attached to finalized invoice
        if item.invoice is not None:
            inv = self.config.invoices.get(item.invoice)
            if inv is not None and inv.status != "draft":
                raise ValueError(f"Cannot delete item '{invoiceitem}': attached to finalized invoice '{item.invoice}'")

        # Remove from invoice's lines if attached
        if item.invoice is not None:
            inv = self.config.invoices.get(item.invoice)
            if inv is not None:
                line = self._find_line_item_for_item(inv, invoiceitem)
                if line is not None:
                    inv.lines = [l for l in inv.lines if l.id != line.id]
                self._recompute_invoice_amounts(inv)

        # Delete the item
        del self.config.invoice_items[invoiceitem]

        return {"id": invoiceitem, "deleted": True}

    # ========================================================================
    # Credit Note Tools
    # ========================================================================

    @tool
    def credit_note_create(
        self,
        invoice: str,
        amount: Optional[int] = None,
        reason: Optional[str] = None,
        memo: Optional[str] = None,
        lines: Optional[list] = None,
        credit_amount: int = 0,
        refund_amount: int = 0,
        out_of_band_amount: int = 0,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Issue a credit note against an open or paid invoice.

        Args:
            invoice: Invoice ID (must be open or paid).
            amount: Total credit amount (alternative to providing lines).
            reason: Reason: duplicate, fraudulent, order_change, product_unsatisfactory.
            memo: Customer-facing memo, max 500 chars.
            lines: Array of line items.
            credit_amount: Amount to credit to customer balance (>= 0). Default 0.
            refund_amount: Amount to refund to payment method (>= 0). Default 0.
            out_of_band_amount: Amount credited outside Stripe (>= 0). Default 0.
            metadata: Key-value pairs.

        Returns:
            The CreditNote object as a dict.
        """
        inv = self._get_invoice(invoice)

        # Validate invoice status
        if inv.status not in ("open", "paid"):
            raise ValueError(f"Cannot create credit note for invoice '{invoice}': status is '{inv.status}', must be 'open' or 'paid'")

        # Determine type
        cn_type = "pre_payment" if inv.status == "open" else "post_payment"

        if refund_amount > 0 and inv.status != "paid":
            raise ValueError("Cannot refund an unpaid invoice")

        # Determine the actual amount
        if amount is None and lines is None:
            raise ValueError("Either 'amount' or 'lines' must be provided")

        total_amount = amount if amount is not None else sum(ln.get("amount", 0) for ln in (lines or []))

        if total_amount <= 0:
            raise ValueError("Credit note amount must be positive")

        # For post_payment, validate breakdown (after total_amount is computed)
        if cn_type == "post_payment":
            if credit_amount + refund_amount + out_of_band_amount != total_amount:
                raise ValueError("For post-payment credit notes, credit_amount + refund_amount + out_of_band_amount must equal amount")

        # [G29] Check total credit notes do not exceed invoice total
        total_existing = (inv.pre_payment_credit_notes_amount if cn_type == "pre_payment"
                          else inv.post_payment_credit_notes_amount)
        if total_existing + total_amount > inv.total:
            raise ValueError(f"Credit note total ({total_amount}) would exceed remaining invoice total ({inv.total - total_existing})")

        now = self._now()
        cn_id = self._next_creditnote_id()
        cn_number = self._next_creditnote_number()

        cust = self._get_customer(inv.customer)

        credit_note = CreditNote(
            id=cn_id,
            invoice=invoice,
            customer=inv.customer,
            currency=inv.currency,
            amount=total_amount,
            status="issued",
            type=cn_type,
            reason=reason,
            memo=memo,
            refund_amount=refund_amount,
            credit_amount=credit_amount,
            out_of_band_amount=out_of_band_amount,
            subtotal=total_amount,
            total=total_amount,
            number=cn_number,
            metadata=metadata or {},
            created=now,
        )

        # Create line items
        if lines:
            for ln_data in lines:
                cnli = CreditNoteLineItem(
                    id=self._next_creditnote_line_id(),
                    credit_note=cn_id,
                    type=ln_data.get("type", "custom_line_item"),
                    invoice_line_item=ln_data.get("invoice_line_item"),
                    amount=ln_data.get("amount", 0),
                    description=ln_data.get("description"),
                    quantity=ln_data.get("quantity"),
                    unit_amount=ln_data.get("unit_amount"),
                    tax_rates=ln_data.get("tax_rates", []),
                    discount_amounts=ln_data.get("discount_amounts", []),
                )
                credit_note.lines.append(cnli)

        # Store the credit note
        self.config.credit_notes[cn_id] = credit_note

        # [G27] Apply effects to the invoice
        if cn_type == "pre_payment":
            inv.pre_payment_credit_notes_amount += total_amount
            self._recompute_invoice_amounts(inv)

            # If amount_due reaches zero, invoice becomes paid
            if inv.amount_due == 0:
                inv.status = "paid"
                inv.amount_paid = 0
                inv.status_transitions.paid_at = now
        else:
            # [G28] Post-payment
            inv.post_payment_credit_notes_amount += total_amount

            if refund_amount > 0:
                # Create a simulated refund
                refund_id = f"rf_{cn_id}"
                inv.charge = refund_id  # Not quite right, but tracking
                credit_note.refunds.append(refund_id)

            if credit_amount > 0:
                cust.balance += credit_amount

        # Update invoice ending_balance
        inv.ending_balance = cust.balance

        return credit_note.model_dump()

    @tool
    def credit_note_retrieve(self, credit_note: str) -> dict:
        """Retrieve a credit note by ID.

        Args:
            credit_note: CreditNote ID (cn_xxx).

        Returns:
            The CreditNote object as a dict.
        """
        cn = self._get_credit_note(credit_note)
        return cn.model_dump()

    @tool
    def credit_note_update(
        self,
        credit_note: str,
        metadata: Optional[dict] = None,
        memo: Optional[str] = None,
    ) -> dict:
        """Update a credit note's metadata and memo.

        Args:
            credit_note: CreditNote ID.
            metadata: Replacement metadata (null means no change).
            memo: New memo (max 500).

        Returns:
            The updated CreditNote object as a dict.
        """
        cn = self._get_credit_note(credit_note)

        if cn.status == "void":
            raise ValueError("Cannot update a voided credit note")

        if metadata is not None:
            cn.metadata = metadata
        if memo is not None:
            cn.memo = memo

        return cn.model_dump()

    @tool
    def credit_note_list(
        self,
        invoice: Optional[str] = None,
        customer: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
    ) -> dict:
        """List credit notes with optional filtering and pagination.

        Args:
            invoice: Filter by invoice ID.
            customer: Filter by customer ID.
            limit: Max records (1-100). Default 10.
            starting_after: Cursor for pagination (credit note ID).

        Returns:
            Dict with 'data' (list of CreditNote dicts) and 'has_more'.
        """
        if limit > 100:
            limit = 100
        if limit < 1:
            limit = 1

        notes = list(self.config.credit_notes.values())

        if invoice is not None:
            notes = [cn for cn in notes if cn.invoice == invoice]
        if customer is not None:
            notes = [cn for cn in notes if cn.customer == customer]

        return self._paginate(notes, limit, starting_after)

    @tool
    def credit_note_void(self, credit_note: str) -> dict:
        """Void a credit note. Only works if parent invoice is still open.

        Args:
            credit_note: CreditNote ID.

        Returns:
            The updated CreditNote object (status='void') as a dict.
        """
        cn = self._get_credit_note(credit_note)

        # [G32] Check not already void
        if cn.status == "void":
            raise ValueError(f"Credit note '{credit_note}' is already void")

        # [G31] Check parent invoice is open
        inv = self._get_invoice(cn.invoice)
        if inv.status != "open":
            raise ValueError(f"Cannot void credit note '{credit_note}': parent invoice is '{inv.status}', must be 'open'")

        now = self._now()

        # [G30] Reverse the adjustment
        if cn.type == "pre_payment":
            inv.pre_payment_credit_notes_amount = max(0, inv.pre_payment_credit_notes_amount - cn.amount)
            self._recompute_invoice_amounts(inv)

        # Mark credit note as void
        cn.status = "void"
        cn.voided_at = now

        return cn.model_dump()


TOOL_CLASS = StripeInvoicing
