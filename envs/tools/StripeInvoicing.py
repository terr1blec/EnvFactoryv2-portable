from pydantic import BaseModel, Field
from typing import Dict, List, Optional, Any

from src.utils.decorator import tool

# Database Schema

class Customer(BaseModel):
    """A customer entity."""
    id: str = Field(default="", description="Unique identifier (prefix cus_)")
    name: str = Field(default="", description="Customer's name")
    email: str = Field(default="", description="Customer's email address")
    currency: str = Field(default="usd", description="Default currency (ISO 4217 lowercase)")


class Invoice(BaseModel):
    """An invoice entity representing the full lifecycle of a Stripe invoice."""
    id: str = Field(default="", description="Unique identifier (prefix in_)")
    customer: str = Field(default="", description="ID of the Customer being billed")
    currency: str = Field(default="usd", description="Three-letter ISO currency code")
    status: str = Field(default="draft", description="Lifecycle status: draft, open, paid, uncollectible, void")
    amount_due: int = Field(default=0, ge=0, description="Final amount due after credits and starting balance")
    amount_paid: int = Field(default=0, ge=0, description="Amount paid so far")
    amount_remaining: int = Field(default=0, ge=0, description="Difference between amount_due and amount_paid")
    amount_overpaid: int = Field(default=0, ge=0, description="Amount overpaid, credited to customer balance")
    subtotal: int = Field(default=0, description="Total before discounts and taxes")
    total: int = Field(default=0, description="Total after discounts and taxes")
    starting_balance: int = Field(default=0, description="Customer credit balance applied to this invoice")
    ending_balance: int = Field(default=0, description="Customer credit balance after this invoice")
    collection_method: str = Field(default="charge_automatically", description="charge_automatically or send_invoice")
    auto_advance: bool = Field(default=False, description="Whether Stripe auto-advances the invoice")
    description: str = Field(default="", description="Memo/description visible to customer")
    due_date: Optional[int] = Field(default=None, description="Unix timestamp for due date (for send_invoice)")
    days_until_due: Optional[int] = Field(default=None, description="Days until due (for send_invoice)")
    statement_descriptor: str = Field(default="", description="Bank statement descriptor (max 22 chars)")
    footer: str = Field(default="", description="Footer text on invoice")
    customer_name: str = Field(default="", description="Customer name at finalization")
    customer_email: str = Field(default="", description="Customer email at finalization")
    customer_phone: str = Field(default="", description="Customer phone at finalization")
    customer_address: dict = Field(default={}, description="Customer address at finalization")
    customer_tax_exempt: str = Field(default="none", description="none, exempt, or reverse")
    customer_tax_ids: list = Field(default=[], description="Array of tax ID objects")
    default_payment_method: str = Field(default="", description="Payment method for auto-charge")
    default_tax_rates: list = Field(default=[], description="Default tax rate IDs applied")
    discounts: list = Field(default=[], description="Discount IDs applied")
    custom_fields: list = Field(default=[], description="Up to 4 custom fields {name, value}")
    billing_reason: str = Field(default="manual", description="Reason: manual, subscription, etc.")
    attempt_count: int = Field(default=0, ge=0, description="Number of payment attempts")
    attempted: bool = Field(default=False, description="Whether payment was attempted")
    charge: str = Field(default="", description="ID of the latest Charge")
    payment_intent: str = Field(default="", description="ID of the PaymentIntent")
    hosted_invoice_url: str = Field(default="", description="URL for hosted invoice page")
    invoice_pdf: str = Field(default="", description="URL for invoice PDF")
    number: str = Field(default="", description="Auto-generated invoice number")
    receipt_number: str = Field(default="", description="Receipt number")
    status_transitions: dict = Field(default={}, description="Timestamps for status changes")
    post_payment_credit_notes_amount: int = Field(default=0, ge=0, description="Total credit note amount after payment")
    pre_payment_credit_notes_amount: int = Field(default=0, ge=0, description="Total credit note amount before payment")
    next_payment_attempt: Optional[int] = Field(default=None, description="Timestamp of next auto-payment attempt")
    metadata: dict = Field(default={}, description="Key-value store (max 50 keys)")
    created: int = Field(default=0, ge=0, description="Creation Unix timestamp")
    livemode: bool = Field(default=False, description="Test mode flag")


class InvoiceItem(BaseModel):
    """An invoice item entity — a line that can be attached to a draft invoice or left pending."""
    id: str = Field(default="", description="Unique identifier (prefix ii_)")
    customer: str = Field(default="", description="Customer to bill")
    invoice: Optional[str] = Field(default=None, description="Invoice ID if attached to a specific invoice, null if pending")
    currency: str = Field(default="usd", description="Currency (ISO 4217)")
    amount: int = Field(default=0, description="Amount in smallest currency unit (can be negative)")
    description: str = Field(default="", description="Description shown on invoice")
    quantity: int = Field(default=1, ge=0, description="Quantity of items")
    discountable: bool = Field(default=True, description="Whether discounts can apply")
    discounts: list = Field(default=[], description="Discounts applied")
    period: Optional[dict] = Field(default=None, description="Service period {start, end} as Unix timestamps")
    proration: bool = Field(default=False, description="Whether auto-created as a proration")
    metadata: dict = Field(default={}, description="Key-value store")
    date: int = Field(default=0, ge=0, description="Creation Unix timestamp")
    created: int = Field(default=0, ge=0, description="Creation Unix timestamp")
    livemode: bool = Field(default=False, description="Test mode flag")


class InvoiceLineItem(BaseModel):
    """An invoice line item — appears on a finalized invoice."""
    id: str = Field(default="", description="Unique identifier (prefix il_)")
    invoice: str = Field(default="", description="ID of parent invoice")
    amount: int = Field(default=0, description="Amount in smallest currency unit")
    currency: str = Field(default="usd", description="Currency")
    description: str = Field(default="", description="Description")
    quantity: int = Field(default=1, ge=0, description="Quantity")
    period: Optional[dict] = Field(default=None, description="Service period {start, end} Unix timestamps")
    discountable: bool = Field(default=True, description="Whether discounts can apply")
    discounts: list = Field(default=[], description="Discounts applied")
    metadata: dict = Field(default={}, description="Key-value store")
    parent: dict = Field(default={}, description="Parent source details")
    proration: bool = Field(default=False, description="Whether this is a proration")
    type: str = Field(default="invoiceitem", description="Source type: invoiceitem or subscription")


class CreditNote(BaseModel):
    """A credit note — adjusts the amount of an open or paid invoice."""
    id: str = Field(default="", description="Unique identifier (prefix cn_)")
    invoice: str = Field(default="", description="Invoice this credit note applies to")
    customer: str = Field(default="", description="Customer")
    currency: str = Field(default="usd", description="Currency")
    amount: int = Field(default=0, ge=0, description="Total amount of the credit note")
    status: str = Field(default="issued", description="issued or void")
    type: str = Field(default="pre_payment", description="pre_payment or post_payment")
    reason: str = Field(default="", description="Reason: duplicate, fraudulent, order_change, product_unsatisfactory")
    memo: str = Field(default="", description="Customer-facing memo")
    refund_amount: int = Field(default=0, ge=0, description="Amount refunded to payment method")
    credit_amount: int = Field(default=0, ge=0, description="Amount credited to customer balance")
    out_of_band_amount: int = Field(default=0, ge=0, description="Amount credited outside Stripe")
    refunds: list = Field(default=[], description="Refunds associated")
    subtotal: int = Field(default=0, description="Amount excluding tax")
    total: int = Field(default=0, description="Total including tax")
    number: str = Field(default="", description="Auto-generated credit note number")
    pdf: str = Field(default="", description="URL to PDF")
    metadata: dict = Field(default={}, description="Key-value store")
    created: int = Field(default=0, ge=0, description="Creation Unix timestamp")
    voided_at: Optional[int] = Field(default=None, description="When voided (Unix timestamp)")
    livemode: bool = Field(default=False, description="Test mode flag")


class CreditNoteLineItem(BaseModel):
    """A credit note line item — details what is being credited."""
    id: str = Field(default="", description="Unique identifier (prefix cnli_)")
    credit_note: str = Field(default="", description="Parent credit note ID")
    type: str = Field(default="custom_line_item", description="invoice_line_item or custom_line_item")
    invoice_line_item: str = Field(default="", description="Invoice line item being credited (if type=invoice_line_item)")
    amount: int = Field(default=0, description="Gross amount being credited")
    description: str = Field(default="", description="Description")
    quantity: int = Field(default=1, ge=0, description="Quantity being credited")
    unit_amount: int = Field(default=0, description="Unit price")
    tax_rates: list = Field(default=[], description="Tax rates applied")
    discount_amounts: list = Field(default=[], description="Discounts applied")


class StripeInvoicingScenario(BaseModel):
    """Top-level scenario model holding the full Stripe Invoicing state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    customers: Dict[str, Customer] = Field(default={}, description="Customers indexed by ID")
    invoices: Dict[str, Invoice] = Field(default={}, description="Invoices indexed by ID")
    invoice_items: Dict[str, InvoiceItem] = Field(default={}, description="Invoice items indexed by ID")
    invoice_line_items: Dict[str, InvoiceLineItem] = Field(default={}, description="Invoice line items indexed by ID")
    credit_notes: Dict[str, CreditNote] = Field(default={}, description="Credit notes indexed by ID")
    credit_note_line_items: Dict[str, CreditNoteLineItem] = Field(default={}, description="Credit note line items indexed by ID")
    cus_counter: int = Field(default=0, ge=0, description="Counter for customer IDs")
    in_counter: int = Field(default=0, ge=0, description="Counter for invoice IDs")
    ii_counter: int = Field(default=0, ge=0, description="Counter for invoice item IDs")
    il_counter: int = Field(default=0, ge=0, description="Counter for invoice line item IDs")
    cn_counter: int = Field(default=0, ge=0, description="Counter for credit note IDs")
    cnli_counter: int = Field(default=0, ge=0, description="Counter for credit note line item IDs")
    ts_base: int = Field(default=1700000000, ge=0, description="Base timestamp counter, monotonically incremented for each new timestamp")


DATABASE_SCHEMA = [
    Customer,
    Invoice,
    InvoiceItem,
    InvoiceLineItem,
    CreditNote,
    CreditNoteLineItem,
    StripeInvoicingScenario,
]


# Environment Class

class StripeInvoicing:
    """Stripe Invoicing API – billing system for creating, finalizing, sending, and collecting payment on invoices."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = StripeInvoicingScenario(**config)

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _next_timestamp(self) -> int:
        """Return a monotonically increasing Unix timestamp."""
        self.config.ts_base += 1
        return self.config.ts_base

    def _ensure_customer(self, customer_id: str) -> Customer:
        """Return existing customer or create a skeleton one."""
        if customer_id not in self.config.customers:
            self.config.cus_counter += 1
            cust = Customer(
                id=customer_id,
                name=f"Customer {customer_id}",
                email=f"{customer_id}@example.com",
                currency="usd",
            )
            self.config.customers[customer_id] = cust
        return self.config.customers[customer_id]

    def _recalculate_invoice(self, inv: Invoice) -> None:
        """Recalculate subtotal, total and amount_due from line items."""
        subtotal = 0
        for li in self.config.invoice_line_items.values():
            if li.invoice == inv.id:
                subtotal += li.amount * li.quantity
        inv.subtotal = subtotal
        inv.total = subtotal
        inv.amount_due = max(0, inv.total - inv.starting_balance)
        inv.amount_remaining = max(0, inv.amount_due - inv.amount_paid)

    def _include_pending_items(self, inv: Invoice) -> None:
        """Include pending invoice items (customer match, invoice=None) as line items."""
        pending: List[str] = []
        for ii_id, ii in self.config.invoice_items.items():
            if ii.invoice is None and ii.customer == inv.customer:
                self.config.il_counter += 1
                li_id = f"il_{self.config.il_counter:04d}"
                li = InvoiceLineItem(
                    id=li_id,
                    invoice=inv.id,
                    amount=ii.amount,
                    currency=ii.currency,
                    description=ii.description,
                    quantity=ii.quantity,
                    period=ii.period,
                    discountable=ii.discountable,
                    discounts=list(ii.discounts),
                    metadata=dict(ii.metadata),
                    parent={"id": ii_id, "type": "invoiceitem"},
                    proration=ii.proration,
                    type="invoiceitem",
                )
                self.config.invoice_line_items[li_id] = li
                ii.invoice = inv.id
                pending.append(ii_id)

    # ------------------------------------------------------------------
    # Invoice tools
    # ------------------------------------------------------------------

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
    ) -> dict:
        """Create a draft invoice for a customer.

        Args:
            customer: Customer ID (cus_xxx).
            currency: ISO 4217 currency code.
            description: Memo/description, max 500 chars.
            collection_method: 'charge_automatically' or 'send_invoice'.
            auto_advance: Whether to auto-advance the invoice.
            due_date: Unix timestamp for due date (only for send_invoice).
            days_until_due: Days until due (for send_invoice).
            statement_descriptor: Bank statement descriptor, max 22 chars.
            footer: Footer text on invoice.
            default_payment_method: PaymentMethod ID.
            default_tax_rates: Array of tax rate IDs.
            discounts: Array of discount IDs.
            metadata: Key-value pairs.
            custom_fields: Up to 4 custom fields, each {name, value}.
            pending_invoice_items_behavior: 'include' or 'exclude' pending items.

        Returns:
            The created Invoice object as a dict.
        """
        self._ensure_customer(customer)

        self.config.in_counter += 1
        inv_id = f"in_{self.config.in_counter:04d}"
        now = self._next_timestamp()

        inv = Invoice(
            id=inv_id,
            customer=customer,
            currency=currency,
            status="draft",
            collection_method=collection_method,
            auto_advance=auto_advance,
            description=description or "",
            due_date=due_date,
            days_until_due=days_until_due,
            statement_descriptor=statement_descriptor or "",
            footer=footer or "",
            default_payment_method=default_payment_method or "",
            default_tax_rates=default_tax_rates or [],
            discounts=discounts or [],
            metadata=metadata or {},
            custom_fields=custom_fields or [],
            billing_reason="manual",
            created=now,
            status_transitions={},
        )

        self.config.invoices[inv_id] = inv

        # Include pending invoice items if requested
        if pending_invoice_items_behavior == "include":
            self._include_pending_items(inv)

        self._recalculate_invoice(inv)

        return inv.model_dump()

    @tool
    def invoice_retrieve(self, invoice: str) -> dict:
        """Retrieve a single invoice by ID.

        Args:
            invoice: Invoice ID (in_xxx).

        Returns:
            The Invoice object as a dict.
        """
        if invoice not in self.config.invoices:
            return {"error": f"Invoice {invoice} not found"}
        return self.config.invoices[invoice].model_dump()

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
            invoice: Invoice ID.
            description: New description.
            collection_method: 'charge_automatically' or 'send_invoice'.
            auto_advance: Whether to auto-advance.
            due_date: New due date.
            days_until_due: New days until due.
            statement_descriptor: New descriptor.
            footer: New footer.
            default_payment_method: New default payment method.
            metadata: New metadata.
            custom_fields: New custom fields.

        Returns:
            The updated Invoice object as a dict.
        """
        if invoice not in self.config.invoices:
            return {"error": f"Invoice {invoice} not found"}
        inv = self.config.invoices[invoice]
        if inv.status != "draft":
            return {"error": "Can only update draft invoices"}

        if description is not None:
            inv.description = description
        if collection_method is not None:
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
        """List invoices with optional filtering and pagination.

        Args:
            customer: Filter by customer ID.
            status: Filter by status (draft, open, paid, uncollectible, void).
            collection_method: Filter by collection method.
            limit: Max records (1-100).
            starting_after: Cursor for pagination (invoice ID).
            ending_before: Cursor for reverse pagination (invoice ID).
            created: Filter by creation time range, e.g. {gt: 1234567890, lt: 1234567899}.

        Returns:
            Dict with 'data' (list of invoices) and 'has_more'.
        """
        invoices = list(self.config.invoices.values())

        if customer is not None:
            invoices = [i for i in invoices if i.customer == customer]
        if status is not None:
            invoices = [i for i in invoices if i.status == status]
        if collection_method is not None:
            invoices = [i for i in invoices if i.collection_method == collection_method]
        if created is not None:
            for op, val in created.items():
                if op == "gt":
                    invoices = [i for i in invoices if i.created > val]
                elif op == "gte":
                    invoices = [i for i in invoices if i.created >= val]
                elif op == "lt":
                    invoices = [i for i in invoices if i.created < val]
                elif op == "lte":
                    invoices = [i for i in invoices if i.created <= val]

        # Sort by created descending
        invoices.sort(key=lambda i: i.created, reverse=True)

        # Pagination
        if ending_before is not None:
            idx = next((j for j, i in enumerate(invoices) if i.id == ending_before), -1)
            if idx >= 0:
                invoices = invoices[idx + 1:]
        if starting_after is not None:
            idx = next((j for j, i in enumerate(invoices) if i.id == starting_after), -1)
            if idx >= 0:
                invoices = invoices[:idx]

        limit = max(1, min(100, limit))
        has_more = len(invoices) > limit
        data = [i.model_dump() for i in invoices[:limit]]

        return {"data": data, "has_more": has_more}

    @tool
    def invoice_delete(self, invoice: str) -> dict:
        """Delete a draft invoice.

        Args:
            invoice: Invoice ID.

        Returns:
            Dict with deleted invoice id or error.
        """
        if invoice not in self.config.invoices:
            return {"error": f"Invoice {invoice} not found"}
        inv = self.config.invoices[invoice]
        if inv.status != "draft":
            return {"error": "Can only delete draft invoices"}
        # Remove associated line items
        to_remove = [li_id for li_id, li in self.config.invoice_line_items.items() if li.invoice == invoice]
        for li_id in to_remove:
            del self.config.invoice_line_items[li_id]
        # Detach invoice items that were linked
        for ii in self.config.invoice_items.values():
            if ii.invoice == invoice:
                ii.invoice = None
        del self.config.invoices[invoice]
        return {"id": invoice, "deleted": True}

    @tool
    def invoice_finalize(self, invoice: str) -> dict:
        """Finalize a draft invoice, moving it to 'open' status.

        Args:
            invoice: Invoice ID.

        Returns:
            The finalized Invoice object as a dict.
        """
        if invoice not in self.config.invoices:
            return {"error": f"Invoice {invoice} not found"}
        inv = self.config.invoices[invoice]
        if inv.status != "draft":
            return {"error": f"Cannot finalize invoice in status '{inv.status}'"}

        # Include any remaining pending items for this customer
        self._include_pending_items(inv)
        self._recalculate_invoice(inv)

        # Generate invoice number
        inv.number = f"INV-{self.config.in_counter:04d}"
        inv.status = "open"
        now = self._next_timestamp()
        inv.status_transitions = {
            "finalized_at": now,
            "marked_uncollectible_at": None,
            "paid_at": None,
            "voided_at": None,
        }
        inv.hosted_invoice_url = f"https://example.com/invoice/{inv.id}"
        inv.invoice_pdf = f"https://example.com/invoice/{inv.id}/pdf"
        inv.payment_intent = f"pi_{inv.id}"
        inv.attempted = False
        inv.attempt_count = 0

        # Snapshot customer info at finalization
        cust = self.config.customers.get(inv.customer)
        if cust:
            inv.customer_name = cust.name
            inv.customer_email = cust.email

        return inv.model_dump()

    @tool
    def invoice_pay(
        self,
        invoice: str,
        payment_method: Optional[str] = None,
        paid_out_of_band: bool = False,
        paid_off_stripe_amount: Optional[int] = None,
    ) -> dict:
        """Pay an open (or uncollectible) invoice.

        Args:
            invoice: Invoice ID.
            payment_method: PaymentMethod ID to use (optional).
            paid_out_of_band: Whether payment was made outside Stripe.
            paid_off_stripe_amount: Amount paid outside Stripe (requires paid_out_of_band=true).

        Returns:
            The paid Invoice object as a dict.
        """
        if invoice not in self.config.invoices:
            return {"error": f"Invoice {invoice} not found"}
        inv = self.config.invoices[invoice]
        if inv.status not in ("open", "uncollectible"):
            return {"error": f"Cannot pay invoice in status '{inv.status}'"}

        now = self._next_timestamp()
        inv.attempted = True
        inv.attempt_count += 1
        inv.charge = f"ch_{invoice}"

        if paid_out_of_band:
            amount = paid_off_stripe_amount if paid_off_stripe_amount is not None else inv.amount_due
            inv.amount_paid = amount
            inv.amount_remaining = max(0, inv.amount_due - amount)
            inv.amount_overpaid = max(0, amount - inv.amount_due)
            if inv.amount_overpaid > 0:
                inv.ending_balance = inv.amount_overpaid
        else:
            inv.amount_paid = inv.amount_due
            inv.amount_remaining = 0

        inv.status = "paid"
        if isinstance(inv.status_transitions, dict):
            inv.status_transitions["paid_at"] = now

        if payment_method:
            inv.default_payment_method = payment_method

        return inv.model_dump()

    @tool
    def invoice_send(self, invoice: str) -> dict:
        """Send an invoice to the customer for manual payment.

        Args:
            invoice: Invoice ID.

        Returns:
            The sent Invoice object as a dict.
        """
        if invoice not in self.config.invoices:
            return {"error": f"Invoice {invoice} not found"}
        inv = self.config.invoices[invoice]
        if inv.status != "open":
            return {"error": f"Cannot send invoice in status '{inv.status}'"}
        if inv.collection_method != "send_invoice":
            return {"error": "Invoice collection_method must be 'send_invoice'"}

        inv.status_transitions["sent_at"] = self._next_timestamp()
        return inv.model_dump()

    @tool
    def invoice_void(self, invoice: str) -> dict:
        """Void an invoice (only for open or uncollectible invoices).

        Args:
            invoice: Invoice ID.

        Returns:
            The voided Invoice object as a dict.
        """
        if invoice not in self.config.invoices:
            return {"error": f"Invoice {invoice} not found"}
        inv = self.config.invoices[invoice]
        if inv.status not in ("open", "uncollectible"):
            return {"error": f"Cannot void invoice in status '{inv.status}'"}

        now = self._next_timestamp()
        inv.status = "void"
        if isinstance(inv.status_transitions, dict):
            inv.status_transitions["voided_at"] = now

        # Void any associated credit notes
        for cn in self.config.credit_notes.values():
            if cn.invoice == invoice and cn.status == "issued":
                cn.status = "void"
                cn.voided_at = now

        return inv.model_dump()

    @tool
    def invoice_mark_uncollectible(self, invoice: str) -> dict:
        """Mark an open invoice as uncollectible (bad debt).

        Args:
            invoice: Invoice ID.

        Returns:
            The updated Invoice object as a dict.
        """
        if invoice not in self.config.invoices:
            return {"error": f"Invoice {invoice} not found"}
        inv = self.config.invoices[invoice]
        if inv.status != "open":
            return {"error": f"Cannot mark invoice in status '{inv.status}' as uncollectible"}

        now = self._next_timestamp()
        inv.status = "uncollectible"
        if isinstance(inv.status_transitions, dict):
            inv.status_transitions["marked_uncollectible_at"] = now

        return inv.model_dump()

    @tool
    def invoice_search(self, query: str, limit: int = 10) -> dict:
        """Search invoices by query string.

        Args:
            query: Search query (searches number, customer name, email, metadata).
            limit: Max records (1-100).

        Returns:
            Dict with 'data' list of matching invoices.
        """
        q = query.lower()
        results = []
        for inv in self.config.invoices.values():
            if q in inv.number.lower():
                results.append(inv)
                continue
            if q in inv.customer_name.lower():
                results.append(inv)
                continue
            if q in inv.customer_email.lower():
                results.append(inv)
                continue
            if q in inv.id.lower():
                results.append(inv)
                continue
            # Search metadata values
            for v in inv.metadata.values():
                if isinstance(v, str) and q in v.lower():
                    results.append(inv)
                    break

        limit = max(1, min(100, limit))
        return {"data": [i.model_dump() for i in results[:limit]]}

    # ------------------------------------------------------------------
    # Invoice Item tools
    # ------------------------------------------------------------------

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
        """Create an invoice item.

        Args:
            customer: Customer ID.
            amount: Amount in cents (can be negative for credits).
            currency: Currency (ISO 4217).
            invoice: Invoice ID to add item to (must be draft).
            description: Description, max 500 chars.
            quantity: Quantity.
            discountable: Whether discounts can apply.
            period: Service period {start, end} as Unix timestamps.
            metadata: Key-value pairs.

        Returns:
            The created InvoiceItem object as a dict.
        """
        self._ensure_customer(customer)

        self.config.ii_counter += 1
        ii_id = f"ii_{self.config.ii_counter:04d}"
        now = self._next_timestamp()

        # Validate invoice if provided
        if invoice is not None:
            if invoice not in self.config.invoices:
                return {"error": f"Invoice {invoice} not found"}
            inv = self.config.invoices[invoice]
            if inv.status != "draft":
                return {"error": "Invoice items can only be added to draft invoices"}

        ii = InvoiceItem(
            id=ii_id,
            customer=customer,
            invoice=invoice,
            currency=currency,
            amount=amount,
            description=description or "",
            quantity=quantity,
            discountable=discountable,
            period=period,
            metadata=metadata or {},
            date=now,
            created=now,
        )
        self.config.invoice_items[ii_id] = ii

        # If attached to a draft invoice, also create a line item
        if invoice is not None and invoice in self.config.invoices:
            inv = self.config.invoices[invoice]
            self.config.il_counter += 1
            li_id = f"il_{self.config.il_counter:04d}"
            li = InvoiceLineItem(
                id=li_id,
                invoice=invoice,
                amount=amount,
                currency=currency,
                description=description or "",
                quantity=quantity,
                period=period,
                discountable=discountable,
                metadata=dict(metadata or {}),
                parent={"id": ii_id, "type": "invoiceitem"},
                type="invoiceitem",
            )
            self.config.invoice_line_items[li_id] = li
            self._recalculate_invoice(inv)

        return ii.model_dump()

    @tool
    def invoiceitem_retrieve(self, invoiceitem: str) -> dict:
        """Retrieve an invoice item by ID.

        Args:
            invoiceitem: InvoiceItem ID (ii_xxx).

        Returns:
            The InvoiceItem object as a dict.
        """
        if invoiceitem not in self.config.invoice_items:
            return {"error": f"InvoiceItem {invoiceitem} not found"}
        return self.config.invoice_items[invoiceitem].model_dump()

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
        """Update an invoice item (only before it's attached to a finalized invoice).

        Args:
            invoiceitem: InvoiceItem ID.
            amount: New amount (can be negative).
            description: New description.
            quantity: New quantity.
            period: New service period {start, end}.
            discountable: New discountable flag.
            metadata: New metadata.

        Returns:
            The updated InvoiceItem object as a dict.
        """
        if invoiceitem not in self.config.invoice_items:
            return {"error": f"InvoiceItem {invoiceitem} not found"}
        ii = self.config.invoice_items[invoiceitem]

        # Check if attached to a finalized invoice
        if ii.invoice is not None:
            inv = self.config.invoices.get(ii.invoice)
            if inv and inv.status != "draft":
                return {"error": "Cannot update invoice item attached to a finalized invoice"}

        if amount is not None:
            ii.amount = amount
        if description is not None:
            ii.description = description
        if quantity is not None:
            ii.quantity = quantity
        if period is not None:
            ii.period = period
        if discountable is not None:
            ii.discountable = discountable
        if metadata is not None:
            ii.metadata = metadata

        # Update corresponding line item if attached to a draft invoice
        if ii.invoice is not None:
            for li in self.config.invoice_line_items.values():
                if li.parent.get("id") == ii.id:
                    if amount is not None:
                        li.amount = amount
                    if description is not None:
                        li.description = description
                    if quantity is not None:
                        li.quantity = quantity
                    if period is not None:
                        li.period = period
                    if discountable is not None:
                        li.discountable = discountable
                    # Recalc invoice
                    inv = self.config.invoices.get(ii.invoice)
                    if inv:
                        self._recalculate_invoice(inv)
                    break

        return ii.model_dump()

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
        """List invoice items with filtering and pagination.

        Args:
            customer: Filter by customer ID.
            invoice: Filter by invoice ID.
            limit: Max records (1-100).
            starting_after: Cursor for pagination.
            ending_before: Cursor for reverse pagination.
            created: Filter by creation time range.

        Returns:
            Dict with 'data' list of invoice items and 'has_more'.
        """
        items = list(self.config.invoice_items.values())

        if customer is not None:
            items = [i for i in items if i.customer == customer]
        if invoice is not None:
            items = [i for i in items if i.invoice == invoice]
        if created is not None:
            for op, val in created.items():
                if op == "gt":
                    items = [i for i in items if i.created > val]
                elif op == "gte":
                    items = [i for i in items if i.created >= val]
                elif op == "lt":
                    items = [i for i in items if i.created < val]
                elif op == "lte":
                    items = [i for i in items if i.created <= val]

        items.sort(key=lambda i: i.created, reverse=True)

        if ending_before is not None:
            idx = next((j for j, i in enumerate(items) if i.id == ending_before), -1)
            if idx >= 0:
                items = items[idx + 1:]
        if starting_after is not None:
            idx = next((j for j, i in enumerate(items) if i.id == starting_after), -1)
            if idx >= 0:
                items = items[:idx]

        limit = max(1, min(100, limit))
        has_more = len(items) > limit
        data = [i.model_dump() for i in items[:limit]]

        return {"data": data, "has_more": has_more}

    @tool
    def invoiceitem_delete(self, invoiceitem: str) -> dict:
        """Delete an invoice item (only if not on a finalized invoice).

        Args:
            invoiceitem: InvoiceItem ID.

        Returns:
            Dict with deleted id or error.
        """
        if invoiceitem not in self.config.invoice_items:
            return {"error": f"InvoiceItem {invoiceitem} not found"}
        ii = self.config.invoice_items[invoiceitem]

        if ii.invoice is not None:
            inv = self.config.invoices.get(ii.invoice)
            if inv and inv.status != "draft":
                return {"error": "Cannot delete invoice item attached to a finalized invoice"}

        # Remove corresponding line item
        to_remove = None
        for li_id, li in self.config.invoice_line_items.items():
            if li.parent.get("id") == ii.id:
                to_remove = li_id
                break
        if to_remove:
            inv_id = self.config.invoice_line_items[to_remove].invoice
            del self.config.invoice_line_items[to_remove]
            if inv_id in self.config.invoices:
                self._recalculate_invoice(self.config.invoices[inv_id])

        del self.config.invoice_items[invoiceitem]
        return {"id": invoiceitem, "deleted": True}

    # ------------------------------------------------------------------
    # Credit Note tools
    # ------------------------------------------------------------------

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
        """Issue a credit note to adjust the amount of an open or paid invoice.

        Args:
            invoice: Invoice ID (must be open or paid).
            amount: Total credit amount (alternative to lines).
            reason: Reason: duplicate, fraudulent, order_change, product_unsatisfactory.
            memo: Customer-facing memo, max 500 chars.
            lines: Array of line items: {type, invoice_line_item?, amount?, quantity?, unit_amount?, description?, tax_rates?}.
            credit_amount: Amount to credit to customer balance.
            refund_amount: Amount to refund to payment method.
            out_of_band_amount: Amount credited outside Stripe.
            metadata: Key-value pairs.

        Returns:
            The created CreditNote object as a dict.
        """
        if invoice not in self.config.invoices:
            return {"error": f"Invoice {invoice} not found"}
        inv = self.config.invoices[invoice]
        if inv.status not in ("open", "paid"):
            return {"error": f"Credit notes can only be issued for open or paid invoices, got '{inv.status}'"}

        self.config.cn_counter += 1
        cn_id = f"cn_{self.config.cn_counter:04d}"
        now = self._next_timestamp()

        cn_type = "post_payment" if inv.status == "paid" else "pre_payment"

        # Determine total amount
        total_amount = 0

        # Create line items
        if lines:
            for line in lines:
                self.config.cnli_counter += 1
                cnli_id = f"cnli_{self.config.cnli_counter:04d}"
                li_amount = line.get("amount", 0)
                li_qty = line.get("quantity", 1)
                li_unit = line.get("unit_amount", 0)
                if li_amount == 0 and li_unit > 0:
                    li_amount = li_unit * li_qty

                cnli = CreditNoteLineItem(
                    id=cnli_id,
                    credit_note=cn_id,
                    type=line.get("type", "custom_line_item"),
                    invoice_line_item=line.get("invoice_line_item", ""),
                    amount=li_amount,
                    description=line.get("description", ""),
                    quantity=li_qty,
                    unit_amount=li_unit,
                    tax_rates=line.get("tax_rates", []),
                    discount_amounts=line.get("discount_amounts", []),
                )
                self.config.credit_note_line_items[cnli_id] = cnli
                total_amount += li_amount

        if amount is not None:
            total_amount = amount

        cn = CreditNote(
            id=cn_id,
            invoice=invoice,
            customer=inv.customer,
            currency=inv.currency,
            amount=total_amount,
            status="issued",
            type=cn_type,
            reason=reason or "",
            memo=memo or "",
            refund_amount=refund_amount,
            credit_amount=credit_amount,
            out_of_band_amount=out_of_band_amount,
            subtotal=total_amount,
            total=total_amount,
            number=f"CN-{self.config.cn_counter:04d}",
            pdf=f"https://example.com/credit_note/{cn_id}/pdf",
            metadata=metadata or {},
            created=now,
        )
        self.config.credit_notes[cn_id] = cn

        # Update invoice credit note totals
        if cn_type == "pre_payment":
            inv.pre_payment_credit_notes_amount += total_amount
        else:
            inv.post_payment_credit_notes_amount += total_amount

        return cn.model_dump()

    @tool
    def credit_note_retrieve(self, credit_note: str) -> dict:
        """Retrieve a credit note by ID.

        Args:
            credit_note: CreditNote ID (cn_xxx).

        Returns:
            The CreditNote object as a dict.
        """
        if credit_note not in self.config.credit_notes:
            return {"error": f"CreditNote {credit_note} not found"}
        return self.config.credit_notes[credit_note].model_dump()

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
            metadata: New metadata.
            memo: New memo.

        Returns:
            The updated CreditNote object as a dict.
        """
        if credit_note not in self.config.credit_notes:
            return {"error": f"CreditNote {credit_note} not found"}
        cn = self.config.credit_notes[credit_note]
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
            limit: Max records (1-100).
            starting_after: Cursor for pagination.

        Returns:
            Dict with 'data' list of credit notes and 'has_more'.
        """
        items = list(self.config.credit_notes.values())

        if invoice is not None:
            items = [c for c in items if c.invoice == invoice]
        if customer is not None:
            items = [c for c in items if c.customer == customer]

        items.sort(key=lambda c: c.created, reverse=True)

        if starting_after is not None:
            idx = next((j for j, c in enumerate(items) if c.id == starting_after), -1)
            if idx >= 0:
                items = items[:idx]

        limit = max(1, min(100, limit))
        has_more = len(items) > limit
        data = [c.model_dump() for c in items[:limit]]

        return {"data": data, "has_more": has_more}

    @tool
    def credit_note_void(self, credit_note: str) -> dict:
        """Void a credit note (only works on credit notes for open invoices).

        Args:
            credit_note: CreditNote ID.

        Returns:
            The voided CreditNote object as a dict.
        """
        if credit_note not in self.config.credit_notes:
            return {"error": f"CreditNote {credit_note} not found"}
        cn = self.config.credit_notes[credit_note]
        if cn.status != "issued":
            return {"error": f"Credit note is already '{cn.status}'"}

        inv = self.config.invoices.get(cn.invoice)
        if inv and inv.status != "open":
            return {"error": "Can only void credit notes for open invoices"}

        now = self._next_timestamp()
        cn.status = "void"
        cn.voided_at = now

        # Reverse credit note totals on the invoice
        if inv:
            if cn.type == "pre_payment":
                inv.pre_payment_credit_notes_amount = max(0, inv.pre_payment_credit_notes_amount - cn.amount)
            else:
                inv.post_payment_credit_notes_amount = max(0, inv.post_payment_credit_notes_amount - cn.amount)

        return cn.model_dump()


TOOL_CLASS = StripeInvoicing
