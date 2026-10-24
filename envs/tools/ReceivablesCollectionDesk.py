"""ReceivablesCollectionDesk.

An accounts-receivable invoice-to-cash collection desk for a single merchant,
reproducing the Stripe Invoicing / Billing / Revenue Recovery object model:
customers with attached payment methods, draft-to-open-to-paid invoices, line
items, invoice payments, payment-intent collection attempts, credit notes, a
dated retry policy and an outbound event ledger.
"""

import copy
import json
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Union

from pydantic import BaseModel, Field

from src.utils.decorator import tool


# --------------------------------------------------------------------------- #
# Small helpers / constants
# --------------------------------------------------------------------------- #

_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

_SEED_TIME = 1704067200  # 2024-01-01T00:00:00Z

_WINDOW_DAYS: Dict[str, int] = {
    "1_week": 7,
    "2_weeks": 14,
    "3_weeks": 21,
    "1_month": 30,
    "2_months": 60,
}

# last4 -> (decline_code, message, hard)
_CARD_DECLINES: Dict[str, tuple] = {
    "0002": ("generic_decline", "Your card was declined.", False),
    "0069": ("expired_card", "Your card's expiration date is invalid.", False),
    "0101": ("incorrect_cvc", "Your card's security code is incorrect.", False),
    "0127": ("incorrect_cvc", "Your card's security code is incorrect.", False),
    "0341": ("do_not_honor", "Your card was declined.", False),
    "3155": ("authentication_required", "This payment requires authentication.", True),
    "9979": ("stolen_card", "Your card was declined.", True),
    "9987": ("lost_card", "Your card was declined.", True),
    "9995": ("insufficient_funds", "Your card has insufficient funds.", False),
}

_SNAPSHOT_KEYS = (
    "id",
    "object",
    "type",
    "status",
    "number",
    "customer",
    "invoice",
    "amount",
    "amount_due",
    "amount_paid",
    "amount_remaining",
    "attempt_count",
    "pre_payment_amount",
    "post_payment_amount",
    "total",
)


def _err(error_type: str, code: str, message: str, param: Optional[str] = None) -> dict:
    """Build a Stripe-shaped error envelope."""
    error: Dict[str, str] = {"type": error_type, "code": code, "message": message}
    if param is not None:
        error["param"] = param
    return {"error": error}


# --------------------------------------------------------------------------- #
# Reference data shipped by get_reference_data
# --------------------------------------------------------------------------- #

REFERENCE_DATA: Dict[str, list] = {
    "invoice_status": [
        {
            "value": "draft",
            "description": "The invoice isn't ready to use. All invoices start in draft status.",
            "allowed_actions": ["Edit any part", "finalize", "delete"],
        },
        {
            "value": "open",
            "description": "The invoice is finalized and awaiting payment.",
            "allowed_actions": [
                "send",
                "edit limited elements",
                "set paid/void/uncollectible",
                "detach payments",
            ],
        },
        {
            "value": "paid",
            "description": "This invoice is paid (terminal).",
            "allowed_actions": ["reopen by unapplying payments", "detach payments"],
        },
        {
            "value": "void",
            "description": "This invoice is canceled (terminal).",
            "allowed_actions": [],
        },
        {
            "value": "uncollectible",
            "description": "The customer is unlikely to pay; treat as bad debt.",
            "allowed_actions": ["set void or paid"],
        },
    ],
    "collection_method": ["charge_automatically", "send_invoice"],
    "credit_note_reason": [
        "duplicate",
        "fraudulent",
        "order_change",
        "product_unsatisfactory",
    ],
    "credit_note_status": ["issued", "void"],
    "credit_note_type": ["pre_payment", "post_payment", "mixed"],
    "invoice_payment_status": ["open", "paid", "canceled"],
    "payment_intent_status": [
        "requires_payment_method",
        "requires_confirmation",
        "requires_action",
        "processing",
        "requires_capture",
        "succeeded",
        "canceled",
    ],
    "decline_code": [
        {"code": "authentication_required", "description": "Transaction requires authentication such as 3D Secure.", "hard": True},
        {"code": "authentication_not_handled", "description": "Customer proceeded without performing the required authentication.", "hard": False},
        {"code": "card_velocity_exceeded", "description": "Customer exceeded balance/credit/transaction limit on the card.", "hard": False},
        {"code": "do_not_honor", "description": "Card declined for an unknown reason.", "hard": False},
        {"code": "expired_card", "description": "The card has expired.", "hard": False},
        {"code": "fraudulent", "description": "Stripe suspects fraud; do not report detail to the customer.", "hard": False},
        {"code": "generic_decline", "description": "Unknown reason or blocked by Radar/Adaptive Acceptance.", "hard": False},
        {"code": "incorrect_cvc", "description": "CVC number is incorrect.", "hard": False},
        {"code": "incorrect_number", "description": "Card number is incorrect.", "hard": True},
        {"code": "insufficient_funds", "description": "Card has insufficient funds.", "hard": False},
        {"code": "invalid_amount", "description": "Amount is invalid or exceeds the allowed amount.", "hard": False},
        {"code": "invoice_not_creditable", "description": "(desk-side) Credit note allocation exceeds the creditable amount.", "hard": None},
        {"code": "issuer_not_available", "description": "Card issuer couldn't be reached.", "hard": False},
        {"code": "lost_card", "description": "Card reported lost.", "hard": True},
        {"code": "not_permitted", "description": "The payment isn't permitted.", "hard": False},
        {"code": "pickup_card", "description": "Card can't be used for this payment (possibly lost/stolen).", "hard": True},
        {"code": "processing_error", "description": "An error occurred while processing the card.", "hard": False},
        {"code": "stolen_card", "description": "Card reported stolen.", "hard": True},
        {"code": "try_again_later", "description": "Declined for an unknown reason; retry.", "hard": False},
        {"code": "withdrawal_count_limit_exceeded", "description": "Exceeded balance or credit limit on the card.", "hard": False},
    ],
    "event_type": [
        {"type": "invoice.created", "emitted_when": "Invoice created and ready to be finalized.", "resulting_status": "draft"},
        {"type": "invoice.finalized", "emitted_when": "Invoice successfully finalized and ready to be paid.", "resulting_status": "open"},
        {"type": "invoice.finalization_failed", "emitted_when": "Invoice couldn't be finalized; inspect last_finalization_error.", "resulting_status": "unchanged"},
        {"type": "invoice.sent", "emitted_when": "Invoice sent to the customer.", "resulting_status": "open"},
        {"type": "invoice.paid", "emitted_when": "Invoice successfully paid.", "resulting_status": "paid"},
        {"type": "invoice.payment_failed", "emitted_when": "A payment attempt failed; attempt_count reports attempts.", "resulting_status": "unchanged"},
        {"type": "invoice.payment_action_required", "emitted_when": "Invoice requires customer authentication.", "resulting_status": "unchanged"},
        {"type": "invoice.marked_uncollectible", "emitted_when": "Invoice marked uncollectible.", "resulting_status": "uncollectible"},
        {"type": "invoice.voided", "emitted_when": "Invoice voided.", "resulting_status": "void"},
        {"type": "invoice.deleted", "emitted_when": "Draft invoice deleted.", "resulting_status": "deleted"},
        {"type": "invoice.overpaid", "emitted_when": "Invoice overpaid; excess credited to the balance.", "resulting_status": "paid"},
        {"type": "invoice.updated", "emitted_when": "Payment succeeded or failed (status may remain open).", "resulting_status": "unchanged"},
        {"type": "invoice.upcoming", "emitted_when": "A few days prior to renewal.", "resulting_status": "unchanged"},
        {"type": "invoice_payment.detached", "emitted_when": "A payment detached from an invoice.", "resulting_status": "open"},
        {"type": "payment_intent.created", "emitted_when": "Payment intent created.", "resulting_status": "unchanged"},
        {"type": "payment_intent.succeeded", "emitted_when": "Payment intent completed.", "resulting_status": "unchanged"},
        {"type": "credit_note.created", "emitted_when": "Credit note issued.", "resulting_status": "issued"},
        {"type": "credit_note.voided", "emitted_when": "Credit note voided.", "resulting_status": "void"},
    ],
    "currency": [
        "usd", "eur", "gbp", "cad", "aud", "nzd", "jpy", "sgd",
        "chf", "sek", "nok", "dkk", "mxn", "brl", "inr", "hkd",
    ],
    "retry_window": ["1_week", "2_weeks", "3_weeks", "1_month", "2_months"],
    "local_payment_method_retry": [
        {"method": "ACH Direct Debit", "retryable_failure": "Insufficient funds", "max_retries": 2, "max_retry_period_days": 40, "mandate": "ACH Direct Debit mandates"},
        {"method": "ACSS Direct Debit", "retryable_failure": "Insufficient funds", "max_retries": 1, "max_retry_period_days": 30, "mandate": "ACSS mandates"},
        {"method": "Australia BECS Direct Debit", "retryable_failure": "Insufficient funds", "max_retries": 4, "max_retry_period_days": 30, "mandate": "AU BECS mandates"},
        {"method": "Bacs Direct Debit", "retryable_failure": "Insufficient funds", "max_retries": 2, "max_retry_period_days": 30, "mandate": "Bacs mandates"},
        {"method": "New Zealand BECS Direct Debit", "retryable_failure": "Insufficient funds", "max_retries": 1, "max_retry_period_days": 30, "mandate": "NZ BECS mandates"},
        {"method": "SEPA Direct Debit", "retryable_failure": "Insufficient funds", "max_retries": 2, "max_retry_period_days": 30, "mandate": "SEPA mandates"},
    ],
}

_KNOWN_EVENT_TYPES = tuple(entry["type"] for entry in REFERENCE_DATA["event_type"])
_KNOWN_CURRENCIES = tuple(REFERENCE_DATA["currency"])
_KNOWN_RETRY_WINDOWS = tuple(REFERENCE_DATA["retry_window"])
_KNOWN_INVOICE_STATUSES = ("draft", "open", "paid", "uncollectible", "void")
_KNOWN_COLLECTION_METHODS = ("charge_automatically", "send_invoice")
_KNOWN_CREDIT_NOTE_REASONS = ("duplicate", "fraudulent", "order_change", "product_unsatisfactory")
_KNOWN_CREDIT_NOTE_STATUSES = ("issued", "void")
_KNOWN_INVOICE_PAYMENT_STATUSES = ("open", "paid", "canceled")
_KNOWN_ATTEMPT_STATUSES = ("succeeded", "processing", "requires_payment_method")


# --------------------------------------------------------------------------- #
# Database schema (Pydantic v2)
# --------------------------------------------------------------------------- #


class Address(BaseModel):
    """A postal address copied onto an invoice and frozen at finalization."""

    city: Optional[str] = Field(default=None, description="City, district, suburb or town.")
    country: Optional[str] = Field(default=None, description="Two-letter country code.")
    line1: Optional[str] = Field(default=None, description="Address line 1 (street address).")
    line2: Optional[str] = Field(default=None, description="Address line 2 (apartment, suite, unit).")
    postal_code: Optional[str] = Field(default=None, description="ZIP or postal code.")
    state: Optional[str] = Field(default=None, description="State, county, province or region.")


class InvoiceSettings(BaseModel):
    """Customer-level defaults rendered onto that customer's invoices."""

    default_payment_method: Optional[str] = Field(
        default=None,
        description="Payment method charged when an invoice is collected automatically (priority 3 in retry ordering).",
    )
    custom_fields: Optional[List[str]] = Field(
        default=None, description="Up to four custom fields rendered on the customer's invoices."
    )
    footer: Optional[str] = Field(
        default=None, description="Footer rendered on the customer's invoices."
    )


class CardDetails(BaseModel):
    """Displayable card details for a card payment method."""

    brand: Optional[str] = Field(default=None, description="Card brand, e.g. visa.")
    last4: Optional[str] = Field(default=None, description="Last four digits of the card number.")
    exp_month: Optional[int] = Field(default=None, ge=1, le=12, description="Two-digit expiration month.")
    exp_year: Optional[int] = Field(default=None, ge=2000, description="Four-digit expiration year.")


class PaymentMethod(BaseModel):
    """A saved instrument the desk may charge."""

    id: str = Field(..., description="Unique identifier for the object, prefix pm_.")
    object: str = Field(default="payment_method", description='Fixed value "payment_method".')
    customer: Optional[str] = Field(default=None, description="ID of the customer this payment method is attached to.")
    type: str = Field(default="card", description="Instrument family: card, us_bank_account, sepa_debit, bacs_debit, acss_debit, au_becs_debit or nz_bank_account.")
    card: CardDetails = Field(default_factory=CardDetails, description="Card display fields {brand,last4,exp_month,exp_year}.")
    retryable: bool = Field(
        default=True,
        description="False once the method triggered a hard decline code; retries cannot execute until a new method is installed.",
    )


class Customer(BaseModel):
    """The billing counterparty that invoices are raised against."""

    id: str = Field(..., description="Unique identifier for the object, prefix cus_.")
    object: str = Field(default="customer", description='Fixed value "customer".')
    address: Optional[Address] = Field(default=None, description="Customer address copied onto the invoice at finalization.")
    balance: int = Field(default=0, description="Current balance in the smallest currency unit; negative means credit.")
    created: int = Field(default=0, ge=0, description="Unix timestamp at which the object was created.")
    currency: Optional[str] = Field(default=None, description="Three-letter ISO currency code, lowercase.")
    default_source: Optional[str] = Field(default=None, description="Legacy default payment instrument (priority 4 in retry ordering).")
    delinquent: bool = Field(default=False, description="True when the customer has an open invoice past its due date.")
    description: Optional[str] = Field(default=None, description="Arbitrary display string.")
    email: Optional[str] = Field(default=None, description="Customer email; copied to invoice.customer_email at finalization.")
    invoice_credit_balance: Dict[str, int] = Field(
        default_factory=dict,
        description="Per-currency credit balance available to apply to future invoices.",
    )
    invoice_prefix: str = Field(default="C11F7E1", description="Prefix used to build the customer's invoice numbers.")
    invoice_settings: InvoiceSettings = Field(
        default_factory=InvoiceSettings, description="Defaults for the customer's invoices."
    )
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value pairs, at most 50 keys.")
    name: Optional[str] = Field(default=None, description="Customer name; copied to invoice.customer_name at finalization.")
    next_invoice_sequence: int = Field(
        default=1, ge=1, description="Sequence number consumed to build the next invoice number at finalization."
    )
    tax_exempt: str = Field(default="none", description="Tax exemption status: none, exempt or reverse.")


class InvoiceLineItem(BaseModel):
    """A billed item that makes up an invoice total."""

    id: str = Field(..., description="Unique identifier for the object, prefix il_.")
    object: str = Field(default="line_item", description='Fixed value "line_item".')
    invoice: Optional[str] = Field(default=None, description="ID of the invoice that contains this line item.")
    amount: int = Field(default=0, description="Total amount of the line (unit amount x quantity) in the smallest currency unit.")
    currency: str = Field(default="usd", description="Three-letter ISO currency code.")
    description: Optional[str] = Field(default=None, description="Arbitrary string displayed on the invoice.")
    discountable: bool = Field(default=True, description="Whether discounts can be applied to this line.")
    quantity: int = Field(default=1, ge=1, description="Number of units billed.")
    period: Optional[Dict[str, int]] = Field(default=None, description="{start,end} period this line item covers.")
    pricing: Dict[str, str] = Field(
        default_factory=dict,
        description="Pricing information {type, unit_amount_decimal}.",
    )
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value pairs.")


class StatusTransitions(BaseModel):
    """Timestamps for each invoice status transition."""

    finalized_at: Optional[int] = Field(default=None, description="When the invoice was finalized.")
    marked_uncollectible_at: Optional[int] = Field(default=None, description="When the invoice was marked uncollectible.")
    paid_at: Optional[int] = Field(default=None, description="When the invoice was paid.")
    voided_at: Optional[int] = Field(default=None, description="When the invoice was voided.")


class PaymentReference(BaseModel):
    """Details of the payment underlying an invoice payment."""

    type: str = Field(default="payment_intent", description='Always "payment_intent".')
    payment_intent: Optional[str] = Field(default=None, description="ID of the payment intent, prefix pi_.")


class PaymentStatusTransitions(BaseModel):
    """Timestamps for each invoice payment transition."""

    canceled_at: Optional[int] = Field(default=None, description="When the payment was canceled.")
    paid_at: Optional[int] = Field(default=None, description="When the payment was paid.")


class InvoicePayment(BaseModel):
    """A payment credited to an invoice."""

    id: str = Field(..., description="Unique identifier for the object, prefix inpay_.")
    object: str = Field(default="invoice_payment", description='Fixed value "invoice_payment".')
    invoice: str = Field(..., description="The invoice that this payment is credited against.")
    amount_requested: int = Field(default=0, description="Amount intended to be paid toward this invoice.")
    amount_paid: Optional[int] = Field(default=None, description="Amount actually paid; null until the payment is paid.")
    created: int = Field(default=0, ge=0, description="Creation timestamp.")
    currency: str = Field(default="usd", description="Three-letter ISO currency code.")
    is_default: bool = Field(default=False, description="True for the payment created at finalization and kept synchronized with amount_remaining.")
    payment: PaymentReference = Field(default_factory=PaymentReference, description="Details of the underlying payment.")
    status: str = Field(default="open", description="open, paid or canceled.")
    status_transitions: PaymentStatusTransitions = Field(
        default_factory=PaymentStatusTransitions, description="{canceled_at, paid_at} timestamps."
    )


class PaymentError(BaseModel):
    """Why a payment attempt failed."""

    code: Optional[str] = Field(default=None, description="Programmatic error code, e.g. card_declined.")
    decline_code: Optional[str] = Field(default=None, description="Decline code explaining the card failure.")
    message: Optional[str] = Field(default=None, description="Human-readable error message.")
    advice_code: Optional[str] = Field(default=None, description="Advice code for the next attempt.")


class NextAction(BaseModel):
    """The next step the customer must handle."""

    type: str = Field(default="use_stripe_sdk", description="Type of the required next action.")


class PaymentAttempt(BaseModel):
    """Record of one collection attempt (a payment intent)."""

    id: str = Field(..., description="Unique identifier for the object, prefix pi_.")
    object: str = Field(default="payment_intent", description='Fixed value "payment_intent".')
    status: str = Field(default="requires_payment_method", description="Payment intent status.")
    amount: int = Field(default=0, description="Amount intended to be collected, in the smallest currency unit.")
    amount_received: int = Field(default=0, description="Amount actually collected.")
    customer: str = Field(..., description="ID of the customer this attempt is for.")
    currency: str = Field(default="usd", description="Three-letter ISO currency code.")
    invoice: Optional[str] = Field(default=None, description="ID of the invoice this attempt relates to.")
    client_secret: str = Field(default="", description="Secret used with the hosted invoice page.")
    last_payment_error: Optional[PaymentError] = Field(default=None, description="Error describing why the attempt failed; null on success.")
    next_action: Optional[NextAction] = Field(default=None, description="The next step the customer must handle.")
    latest_charge: Optional[str] = Field(default=None, description="ID of the most recent charge created by this intent, prefix ch_.")


class Invoice(BaseModel):
    """The receivable and its collection state machine."""

    id: str = Field(..., description="Unique identifier for the object, prefix in_.")
    object: str = Field(default="invoice", description='Fixed value "invoice".')
    status: str = Field(default="draft", description="One of draft, open, paid, uncollectible, void; paid and void are terminal.")
    collection_method: str = Field(default="charge_automatically", description="charge_automatically or send_invoice.")
    auto_advance: bool = Field(default=False, description="Whether the desk performs automatic collection.")
    billing_reason: Optional[str] = Field(default="manual", description="Why the invoice was created.")
    created: int = Field(default=0, ge=0, description="Unix timestamp at which the object was created.")
    currency: str = Field(default="usd", description="Three-letter ISO currency code, lowercase.")
    customer: str = Field(default="", description="ID of the customer to bill.")
    customer_address: Optional[Address] = Field(default=None, description="Copied from the customer at finalization and immutable afterwards.")
    customer_email: Optional[str] = Field(default=None, description="Copied from the customer at finalization and immutable afterwards.")
    customer_name: Optional[str] = Field(default=None, description="Copied from the customer at finalization and immutable afterwards.")
    customer_tax_exempt: str = Field(default="none", description="Copied from the customer at finalization and immutable afterwards.")
    default_payment_method: Optional[str] = Field(default=None, description="Payment instrument to charge for this invoice.")
    description: Optional[str] = Field(default=None, description="Arbitrary memo attached to the object.")
    due_date: Optional[int] = Field(default=None, description="Date the invoice is due; only valid when collection_method=send_invoice.")
    days_until_due: Optional[int] = Field(default=None, ge=0, description="Days from creation until due; the source of due_date.")
    hosted_invoice_url: Optional[str] = Field(default=None, description="Hosted invoice page; null until finalized.")
    invoice_pdf: Optional[str] = Field(default=None, description="PDF download link; null until finalized.")
    last_finalization_error: Optional[Dict[str, str]] = Field(default=None, description="Why finalization failed.")
    lines: List[str] = Field(default_factory=list, description="IDs of the invoice line items in display order.")
    payments: List[str] = Field(default_factory=list, description="IDs of the invoice payments credited to this invoice.")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value pairs, at most 50 keys.")
    next_payment_attempt: Optional[int] = Field(default=None, description="Date of the next scheduled collection attempt.")
    number: Optional[str] = Field(default=None, description="Human-readable invoice number assigned at finalization.")
    period_start: int = Field(default=0, ge=0, description="Earliest timestamp at which invoice items can be associated.")
    period_end: int = Field(default=0, ge=0, description="Latest timestamp at which invoice items can be associated.")
    status_transitions: StatusTransitions = Field(default_factory=StatusTransitions, description="{finalized_at, marked_uncollectible_at, paid_at, voided_at}.")
    amount_due: int = Field(default=0, description="Amount owed in the smallest currency unit.")
    amount_paid: int = Field(default=0, description="Amount credited to the invoice so far.")
    amount_remaining: int = Field(default=0, description="Unpaid balance = total - amount_paid - pre_payment_credit_notes_amount.")
    subtotal: int = Field(default=0, description="Sum of line items before tax.")
    total: int = Field(default=0, description="Final total of the invoice.")
    attempt_count: int = Field(default=0, ge=0, description="Number of collection attempts made so far.")
    attempted: bool = Field(default=False, description="Whether any collection attempt has been made.")
    pre_payment_credit_notes_amount: int = Field(default=0, description="Credit note amounts applied against the balance before payment.")
    post_payment_credit_notes_amount: int = Field(default=0, description="Credit note amounts credited after payment.")
    webhooks_delivered_at: Optional[int] = Field(default=None, description="Timestamp at which webhooks related to this invoice were delivered.")
    statement_descriptor: Optional[str] = Field(default=None, description="Statement descriptor for the receivable.")
    footer: Optional[str] = Field(default=None, description="Footer rendered on the invoice.")


class CreditNoteRefund(BaseModel):
    """A refund attached to a credit note."""

    id: str = Field(..., description="Refund id, prefix re_.")
    amount: int = Field(default=0, description="Amount refunded in the smallest currency unit.")


class CreditNoteLineItem(BaseModel):
    """Itemizes what was credited on a credit note."""

    id: str = Field(..., description="Unique identifier for the object, prefix cnli_.")
    object: str = Field(default="credit_note_line_item", description='Fixed value "credit_note_line_item".')
    amount: int = Field(default=0, description="Gross amount being credited, excluding tax and discounts.")
    description: Optional[str] = Field(default=None, description="Description of the item being credited.")
    invoice_line_item: Optional[str] = Field(default=None, description="ID of the invoice line item being credited.")
    quantity: Optional[int] = Field(default=None, description="Number of units being credited.")
    type: str = Field(default="invoice_line_item", description="invoice_line_item or custom_line_item.")
    unit_amount: Optional[int] = Field(default=None, description="Cost of each unit being credited.")
    unit_amount_decimal: Optional[str] = Field(default=None, description="Decimal string cost per unit.")


class CreditNote(BaseModel):
    """The only sanctioned way to change a finalized invoice amount."""

    id: str = Field(..., description="Unique identifier for the object, prefix cn_.")
    object: str = Field(default="credit_note", description='Fixed value "credit_note".')
    invoice: str = Field(..., description="ID of the invoice being credited.")
    customer: str = Field(..., description="ID of the customer.")
    currency: str = Field(default="usd", description="Three-letter ISO currency code.")
    created: int = Field(default=0, ge=0, description="Creation timestamp.")
    amount: int = Field(default=0, description="Total credited amount in the smallest currency unit.")
    subtotal: int = Field(default=0, description="Subtotal excluding exclusive tax and invoice-level discounts.")
    total: int = Field(default=0, description="Total including tax and all discounts.")
    amount_shipping: int = Field(default=0, description="Shipping amount credited.")
    pre_payment_amount: int = Field(default=0, description="Amount applied against the invoice's remaining balance.")
    post_payment_amount: int = Field(default=0, description="Excess credited after payment.")
    out_of_band_amount: Optional[int] = Field(default=None, description="Amount credited outside of the platform.")
    refund_amount: int = Field(default=0, description="Amount refunded against the invoice's most recent payment.")
    credit_amount: int = Field(default=0, description="Amount credited to the customer balance.")
    customer_balance_transaction: Optional[str] = Field(default=None, description="Credit applied to the customer balance, if any.")
    refunds: List[CreditNoteRefund] = Field(default_factory=list, description="Refunds attached to this credit note.")
    lines: List[str] = Field(default_factory=list, description="IDs of the credit note line items.")
    memo: Optional[str] = Field(default=None, description="Customer-facing text that appears on the credit note PDF.")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value pairs.")
    number: str = Field(default="", description="Credit note number.")
    pdf: str = Field(default="", description="PDF link for the credit note.")
    reason: Optional[str] = Field(default=None, description="duplicate, fraudulent, order_change or product_unsatisfactory.")
    status: str = Field(default="issued", description="issued or void; only issued -> void is possible.")
    type: str = Field(default="pre_payment", description="pre_payment, post_payment or mixed.")
    effective_at: Optional[int] = Field(default=None, description="Effective date of the credit.")
    voided_at: Optional[int] = Field(default=None, description="When the credit note was voided.")


class RetryRule(BaseModel):
    """One custom retry rule."""

    days_after_previous_attempt: int = Field(..., ge=1, description="Days between this retry and the previous attempt.")


class RetryPolicy(BaseModel):
    """The account-level dunning configuration the recovery clock is derived from."""

    mode: str = Field(default="smart_retries", description="smart_retries or custom.")
    retry_count: int = Field(default=8, ge=1, description="Number of retries inside the retry window.")
    retry_window: str = Field(default="2_weeks", description="1_week, 2_weeks, 3_weeks, 1_month or 2_months.")
    custom_rules: List[RetryRule] = Field(default_factory=list, description="At most 3 entries, used only when mode=custom.")
    on_exhaustion: str = Field(default="leave_open", description="mark_uncollectible or leave_open after the final attempt.")
    automatic_email_reminders: bool = Field(default=True, description="Whether the desk emails reminders at the configured days past due.")
    applies_to: str = Field(default="both", description="recurring_invoices, one_off_invoices or both.")
    updated: int = Field(default=0, ge=0, description="Timestamp of the last policy change.")


class AccountConfiguration(BaseModel):
    """Merchant-level collection settings."""

    default_currency: str = Field(default="usd", description="Account currency applied to new invoices when none is supplied.")
    default_collection_method: str = Field(default="charge_automatically", description="Collection method used when create_invoice omits one.")
    email_finalized_invoices: bool = Field(default=True, description="Whether finalized invoices are automatically emailed to customers.")
    retry_policy: RetryPolicy = Field(default_factory=RetryPolicy, description="The retry policy currently in force.")


class EventRequest(BaseModel):
    """The request that caused an event."""

    id: Optional[str] = Field(default=None, description="Request id, prefix req_.")
    idempotency_key: Optional[str] = Field(default=None, description="Idempotency key used, if any.")


class EventData(BaseModel):
    """The object the event concerns."""

    object: Dict[str, Union[str, int, bool]] = Field(
        default_factory=dict, description="Snapshot of the affected object."
    )


class Event(BaseModel):
    """The outbound webhook ledger entry."""

    id: str = Field(..., description="Unique identifier for the event, prefix evt_.")
    object: str = Field(default="event", description='Fixed value "event".')
    api_version: Optional[str] = Field(default="2024-06-20", description="API version used to render data.object.")
    created: int = Field(default=0, ge=0, description="Timestamp at which the event was created.")
    type: str = Field(default="", description="Description of the event, e.g. invoice.finalized.")
    data: EventData = Field(default_factory=EventData, description='{"object": <snapshot of the affected object>}.')
    livemode: bool = Field(default=False, description="Whether the object exists in live mode.")
    pending_webhooks: int = Field(default=1, ge=0, description="Number of webhooks not yet successfully delivered.")
    request: EventRequest = Field(default_factory=EventRequest, description="{id, idempotency_key} of the causing request.")


class IdempotencyRecord(BaseModel):
    """A stored first response replayed for 24 hours."""

    key: str = Field(..., description="The idempotency key.")
    endpoint: str = Field(..., description="The tool that first consumed the key.")
    params: str = Field(default="", description="Canonical fingerprint of the first request's parameters.")
    response: str = Field(default="", description="JSON-encoded first response body.")
    created: int = Field(default=0, ge=0, description="When the first response was stored.")
    expires_at: int = Field(default=0, ge=0, description="When the stored response stops being replayable.")


# --------------------------------------------------------------------------- #
# Seed roster
# --------------------------------------------------------------------------- #

_SEED_CUSTOMERS_RAW: List[dict] = [
    {
        "id": "cus_000001", "name": "Jenny Rosen", "email": "jennyrosen@example.com",
        "currency": "usd", "city": "New York", "country": "US", "state": "NY", "postal_code": "10001",
        "prefix": "C11F7E1", "delinquent": False, "next_seq": 2,
        "pms": [
            {"id": "pm_000001", "type": "card", "brand": "visa", "last4": "4242", "exp_month": 12, "exp_year": 2030},
            {"id": "pm_000002", "type": "card", "brand": "visa", "last4": "9995", "exp_month": 4, "exp_year": 2028},
        ],
    },
    {
        "id": "cus_000002", "name": "Liam Chen", "email": "liam.chen@example.com",
        "currency": "usd", "city": "San Francisco", "country": "US", "state": "CA", "postal_code": "94107",
        "prefix": "A21B8F2", "delinquent": True, "default_pm": "pm_000004",
        "pms": [
            {"id": "pm_000003", "type": "card", "brand": "visa", "last4": "0002", "exp_month": 6, "exp_year": 2029},
            {"id": "pm_000004", "type": "card", "brand": "mastercard", "last4": "3155", "exp_month": 8, "exp_year": 2029},
            {"id": "pm_000005", "type": "us_bank_account"},
        ],
    },
    {
        "id": "cus_000003", "name": "Ava Thompson", "email": "ava.thompson@example.com",
        "currency": "usd", "city": "Austin", "country": "US", "state": "TX", "postal_code": "73301",
        "prefix": "D31C9A3", "delinquent": False,
        "pms": [
            {"id": "pm_000006", "type": "card", "brand": "amex", "last4": "0341", "exp_month": 3, "exp_year": 2027},
        ],
    },
    {
        "id": "cus_000004", "name": "Noah Patel", "email": "noah.patel@example.com",
        "currency": "usd", "city": "Seattle", "country": "US", "state": "WA", "postal_code": "98101",
        "prefix": "E41D0B4", "delinquent": False,
        "pms": [
            {"id": "pm_000007", "type": "card", "brand": "visa", "last4": "0069", "exp_month": 1, "exp_year": 2026},
        ],
    },
    {
        "id": "cus_000005", "name": "Emma Silva", "email": "emma.silva@example.com",
        "currency": "usd", "city": "Chicago", "country": "US", "state": "IL", "postal_code": "60601",
        "prefix": "F51E1C5", "delinquent": True, "default_pm": "pm_000008", "next_seq": 2,
        "pms": [
            {"id": "pm_000008", "type": "card", "brand": "visa", "last4": "9979", "exp_month": 9, "exp_year": 2028},
            {"id": "pm_000009", "type": "card", "brand": "visa", "last4": "4242", "exp_month": 5, "exp_year": 2031},
        ],
    },
    {
        "id": "cus_000006", "name": "Luca Rossi", "email": "luca.rossi@example.com",
        "currency": "eur", "city": "Berlin", "country": "DE", "state": "Berlin", "postal_code": "10115",
        "prefix": "G61F2D6", "delinquent": False,
        "pms": [
            {"id": "pm_000010", "type": "card", "brand": "visa", "last4": "4242", "exp_month": 7, "exp_year": 2030},
        ],
    },
    {
        "id": "cus_000007", "name": "Sofia Mueller", "email": "sofia.mueller@example.com",
        "currency": "eur", "city": "Munich", "country": "DE", "state": "Bavaria", "postal_code": "80331",
        "prefix": "H72A3E7", "delinquent": False,
        "pms": [
            {"id": "pm_000011", "type": "sepa_debit"},
        ],
    },
    {
        "id": "cus_000008", "name": "Mateo Garcia", "email": "mateo.garcia@example.com",
        "currency": "eur", "city": "Madrid", "country": "ES", "state": "Madrid", "postal_code": "28001",
        "prefix": "I83B4F8", "delinquent": False, "default_pm": "pm_000013",
        "pms": [
            {"id": "pm_000012", "type": "card", "brand": "visa", "last4": "0002", "exp_month": 2, "exp_year": 2027},
            {"id": "pm_000013", "type": "card", "brand": "visa", "last4": "4242", "exp_month": 11, "exp_year": 2032},
        ],
    },
    {
        "id": "cus_000009", "name": "Chloe Dubois", "email": "chloe.dubois@example.com",
        "currency": "eur", "city": "Paris", "country": "FR", "state": "Ile-de-France", "postal_code": "75001",
        "prefix": "J94C509", "delinquent": False, "default_pm": "pm_000014",
        "pms": [
            {"id": "pm_000014", "type": "card", "brand": "mastercard", "last4": "3155", "exp_month": 10, "exp_year": 2029},
            {"id": "pm_000015", "type": "card", "brand": "visa", "last4": "4242", "exp_month": 6, "exp_year": 2031},
        ],
    },
    {
        "id": "cus_000010", "name": "Oliver Smith", "email": "oliver.smith@example.com",
        "currency": "gbp", "city": "London", "country": "GB", "state": "England", "postal_code": "EC1A 1BB",
        "prefix": "K15D61A", "delinquent": False,
        "pms": [
            {"id": "pm_000016", "type": "card", "brand": "visa", "last4": "4242", "exp_month": 8, "exp_year": 2030},
        ],
    },
    {
        "id": "cus_000011", "name": "Isla Brown", "email": "isla.brown@example.com",
        "currency": "gbp", "city": "Manchester", "country": "GB", "state": "England", "postal_code": "M1 1AE",
        "prefix": "L26E72B", "delinquent": False, "default_pm": "pm_000018",
        "pms": [
            {"id": "pm_000017", "type": "bacs_debit"},
            {"id": "pm_000018", "type": "card", "brand": "visa", "last4": "9995", "exp_month": 4, "exp_year": 2029},
        ],
    },
    {
        "id": "cus_000012", "name": "Harry Wilson", "email": "harry.wilson@example.com",
        "currency": "gbp", "city": "Bristol", "country": "GB", "state": "England", "postal_code": "BS1 5TR",
        "prefix": "M37F83C", "delinquent": False, "default_pm": "pm_000020",
        "pms": [
            {"id": "pm_000019", "type": "card", "brand": "visa", "last4": "0002", "exp_month": 12, "exp_year": 2028},
            {"id": "pm_000020", "type": "card", "brand": "visa", "last4": "4242", "exp_month": 3, "exp_year": 2032},
        ],
    },
]


def _seed_customers() -> Dict[str, "Customer"]:
    """Build the deterministic seeded customer roster."""
    out: Dict[str, Customer] = {}
    for row in _SEED_CUSTOMERS_RAW:
        pms = row["pms"]
        default_pm = row.get("default_pm", pms[0]["id"])
        out[row["id"]] = Customer(
            id=row["id"],
            address=Address(
                city=row["city"],
                country=row["country"],
                line1="1 Market Street",
                line2="Suite 100",
                postal_code=row["postal_code"],
                state=row["state"],
            ),
            created=_SEED_TIME,
            currency=row["currency"],
            delinquent=bool(row["delinquent"]),
            description=None,
            email=row["email"],
            invoice_credit_balance={},
            invoice_prefix=row["prefix"],
            invoice_settings=InvoiceSettings(default_payment_method=default_pm),
            metadata={},
            name=row["name"],
            next_invoice_sequence=int(row.get("next_seq", 1)),
            tax_exempt="none",
        )
    return out


def _seed_payment_methods() -> Dict[str, "PaymentMethod"]:
    """Build the deterministic seeded payment methods."""
    out: Dict[str, PaymentMethod] = {}
    for row in _SEED_CUSTOMERS_RAW:
        for pm in row["pms"]:
            last4 = pm.get("last4")
            hard = bool(_CARD_DECLINES.get(last4, (None, None, False))[2]) if last4 else False
            out[pm["id"]] = PaymentMethod(
                id=pm["id"],
                customer=row["id"],
                type=pm["type"],
                card=CardDetails(
                    brand=pm.get("brand"),
                    last4=last4,
                    exp_month=pm.get("exp_month"),
                    exp_year=pm.get("exp_year"),
                ),
                retryable=not hard,
            )
    return out


def _seed_payment_attempts() -> Dict[str, "PaymentAttempt"]:
    """Build payments received outside the invoice flow plus one failed retry."""
    out: Dict[str, PaymentAttempt] = {}
    external = [
        ("pi_000001", "cus_000001", "usd", 5000, "ch_000001"),
        ("pi_000002", "cus_000003", "usd", 2500, "ch_000002"),
        ("pi_000003", "cus_000006", "eur", 12000, "ch_000003"),
        ("pi_000004", "cus_000010", "gbp", 3000, "ch_000004"),
    ]
    for pid, customer, currency, amount, charge in external:
        out[pid] = PaymentAttempt(
            id=pid,
            status="succeeded",
            amount=amount,
            amount_received=amount,
            customer=customer,
            currency=currency,
            invoice=None,
            client_secret=f"{pid}_secret",
            last_payment_error=None,
            next_action=None,
            latest_charge=charge,
        )
    out["pi_000005"] = PaymentAttempt(
        id="pi_000005",
        status="requires_payment_method",
        amount=2500,
        amount_received=0,
        customer="cus_000005",
        currency="usd",
        invoice="in_000002",
        client_secret="pi_000005_secret",
        last_payment_error=PaymentError(
            code="card_declined",
            decline_code="stolen_card",
            message="Your card was declined.",
            advice_code=None,
        ),
        next_action=None,
        latest_charge=None,
    )
    return out


def _seed_invoices() -> Dict[str, "Invoice"]:
    """Build one seeded send_invoice receivable and one written-off candidate."""
    invoices: Dict[str, Invoice] = {}
    invoices["in_000001"] = Invoice(
        id="in_000001",
        status="open",
        collection_method="send_invoice",
        auto_advance=False,
        billing_reason="manual",
        created=_SEED_TIME - 120,
        currency="usd",
        customer="cus_000001",
        customer_address=Address(city="New York", country="US", line1="1 Market Street", line2="Suite 100", postal_code="10001", state="NY"),
        customer_email="jennyrosen@example.com",
        customer_name="Jenny Rosen",
        customer_tax_exempt="none",
        default_payment_method=None,
        description="March retainer and onboarding",
        due_date=_SEED_TIME - 100 + 7 * 86400,
        days_until_due=7,
        hosted_invoice_url="https://invoice.stripe.com/i/in_000001",
        invoice_pdf="https://pay.stripe.com/invoice/in_000001/pdf",
        lines=["il_000001", "il_000002"],
        payments=["inpay_000001"],
        metadata={},
        next_payment_attempt=None,
        number="C11F7E1-0001",
        period_start=_SEED_TIME - 120,
        period_end=_SEED_TIME - 120,
        status_transitions=StatusTransitions(finalized_at=_SEED_TIME - 100),
        amount_due=5600,
        amount_paid=0,
        amount_remaining=5600,
        subtotal=5600,
        total=5600,
        attempt_count=0,
        attempted=False,
        webhooks_delivered_at=_SEED_TIME - 100,
    )
    invoices["in_000002"] = Invoice(
        id="in_000002",
        status="open",
        collection_method="send_invoice",
        auto_advance=False,
        billing_reason="manual",
        created=_SEED_TIME - 60,
        currency="usd",
        customer="cus_000005",
        customer_address=Address(city="Chicago", country="US", line1="1 Market Street", line2="Suite 100", postal_code="60601", state="IL"),
        customer_email="emma.silva@example.com",
        customer_name="Emma Silva",
        customer_tax_exempt="none",
        default_payment_method=None,
        description="Annual support",
        due_date=_SEED_TIME - 40 - 3 * 86400,
        days_until_due=None,
        hosted_invoice_url="https://invoice.stripe.com/i/in_000002",
        invoice_pdf="https://pay.stripe.com/invoice/in_000002/pdf",
        lines=["il_000003"],
        payments=["inpay_000002"],
        metadata={},
        next_payment_attempt=_SEED_TIME + 2 * 86400,
        number="F51E1C5-0001",
        period_start=_SEED_TIME - 60,
        period_end=_SEED_TIME - 60,
        status_transitions=StatusTransitions(finalized_at=_SEED_TIME - 40),
        amount_due=2500,
        amount_paid=0,
        amount_remaining=2500,
        subtotal=2500,
        total=2500,
        attempt_count=1,
        attempted=True,
        webhooks_delivered_at=_SEED_TIME - 20,
    )
    return invoices


def _seed_invoice_line_items() -> Dict[str, "InvoiceLineItem"]:
    """Build the seeded invoice line items."""
    return {
        "il_000001": InvoiceLineItem(
            id="il_000001", invoice="in_000001", amount=1100, currency="usd",
            description="March retainer", quantity=1,
            period={"start": _SEED_TIME - 120, "end": _SEED_TIME - 120},
            pricing={"type": "price_details", "unit_amount_decimal": "1100"},
        ),
        "il_000002": InvoiceLineItem(
            id="il_000002", invoice="in_000001", amount=4500, currency="usd",
            description="Onboarding", quantity=1,
            period={"start": _SEED_TIME - 120, "end": _SEED_TIME - 120},
            pricing={"type": "price_details", "unit_amount_decimal": "4500"},
        ),
        "il_000003": InvoiceLineItem(
            id="il_000003", invoice="in_000002", amount=2500, currency="usd",
            description="Annual support", quantity=1,
            period={"start": _SEED_TIME - 60, "end": _SEED_TIME - 60},
            pricing={"type": "price_details", "unit_amount_decimal": "2500"},
        ),
    }


def _seed_invoice_payments() -> Dict[str, "InvoicePayment"]:
    """Build the default invoice payments created at finalization."""
    return {
        "inpay_000001": InvoicePayment(
            id="inpay_000001", invoice="in_000001", amount_requested=5600, amount_paid=None,
            created=_SEED_TIME - 100, currency="usd", is_default=True,
            payment=PaymentReference(payment_intent=None), status="open",
            status_transitions=PaymentStatusTransitions(),
        ),
        "inpay_000002": InvoicePayment(
            id="inpay_000002", invoice="in_000002", amount_requested=2500, amount_paid=None,
            created=_SEED_TIME - 40, currency="usd", is_default=True,
            payment=PaymentReference(payment_intent=None), status="open",
            status_transitions=PaymentStatusTransitions(),
        ),
    }


def _seed_events() -> Dict[str, "Event"]:
    """Build the seeded webhook ledger entries."""
    raw = [
        ("evt_000001", "invoice.created", _SEED_TIME - 120, {"id": "in_000001", "object": "invoice", "status": "draft", "customer": "cus_000001", "amount_due": 0, "amount_paid": 0, "amount_remaining": 0, "attempt_count": 0}),
        ("evt_000002", "invoice.finalized", _SEED_TIME - 100, {"id": "in_000001", "object": "invoice", "status": "open", "number": "C11F7E1-0001", "customer": "cus_000001", "amount_due": 5600, "amount_paid": 0, "amount_remaining": 5600, "attempt_count": 0}),
        ("evt_000003", "invoice.created", _SEED_TIME - 60, {"id": "in_000002", "object": "invoice", "status": "draft", "customer": "cus_000005", "amount_due": 0, "amount_paid": 0, "amount_remaining": 0, "attempt_count": 0}),
        ("evt_000004", "invoice.finalized", _SEED_TIME - 40, {"id": "in_000002", "object": "invoice", "status": "open", "number": "F51E1C5-0001", "customer": "cus_000005", "amount_due": 2500, "amount_paid": 0, "amount_remaining": 2500, "attempt_count": 0}),
        ("evt_000005", "invoice.payment_failed", _SEED_TIME - 20, {"id": "in_000002", "object": "invoice", "status": "open", "number": "F51E1C5-0001", "customer": "cus_000005", "amount_due": 2500, "amount_paid": 0, "amount_remaining": 2500, "attempt_count": 1}),
    ]
    out: Dict[str, Event] = {}
    for eid, etype, created, snapshot in raw:
        out[eid] = Event(
            id=eid,
            created=created,
            type=etype,
            data=EventData(object=snapshot),
            request=EventRequest(id=f"req_{eid[4:]}", idempotency_key=None),
        )
    return out


class CollectionDeskState(BaseModel):
    """Complete state of the receivables collection desk."""

    current_time: str = Field(
        default="2024-01-01T00:00:00Z",
        description="Current desk time as an ISO-8601 UTC string; advanced only by state-changing tools.",
    )
    account: AccountConfiguration = Field(
        default_factory=AccountConfiguration, description="Merchant-level collection configuration."
    )
    customers: Dict[str, Customer] = Field(default_factory=_seed_customers, description="Customers keyed by customer id.")
    payment_methods: Dict[str, PaymentMethod] = Field(
        default_factory=_seed_payment_methods, description="Attached payment methods keyed by payment method id."
    )
    payment_attempts: Dict[str, PaymentAttempt] = Field(
        default_factory=_seed_payment_attempts, description="Payment intent attempts keyed by attempt id."
    )
    invoices: Dict[str, Invoice] = Field(default_factory=_seed_invoices, description="Invoices keyed by invoice id.")
    invoice_line_items: Dict[str, InvoiceLineItem] = Field(
        default_factory=_seed_invoice_line_items, description="Invoice line items keyed by line item id."
    )
    invoice_payments: Dict[str, InvoicePayment] = Field(
        default_factory=_seed_invoice_payments, description="Invoice payments keyed by invoice payment id."
    )
    credit_notes: Dict[str, CreditNote] = Field(default_factory=dict, description="Credit notes keyed by credit note id.")
    credit_note_line_items: Dict[str, CreditNoteLineItem] = Field(
        default_factory=dict, description="Credit note line items keyed by line item id."
    )
    events: Dict[str, Event] = Field(default_factory=_seed_events, description="Outbound webhook ledger keyed by event id.")
    idempotency_records: Dict[str, IdempotencyRecord] = Field(
        default_factory=dict, description="Stored first responses keyed by idempotency key."
    )
    customer_counter: int = Field(default=13, ge=1, description="Next customer id number to issue.")
    payment_method_counter: int = Field(default=21, ge=1, description="Next payment method id number to issue.")
    invoice_counter: int = Field(default=3, ge=1, description="Next invoice id number to issue.")
    line_item_counter: int = Field(default=4, ge=1, description="Next invoice line item id number to issue.")
    invoice_payment_counter: int = Field(default=3, ge=1, description="Next invoice payment id number to issue.")
    payment_attempt_counter: int = Field(default=6, ge=1, description="Next payment attempt id number to issue.")
    credit_note_counter: int = Field(default=1, ge=1, description="Next credit note id number to issue.")
    credit_note_line_counter: int = Field(default=1, ge=1, description="Next credit note line item id number to issue.")
    event_counter: int = Field(default=6, ge=1, description="Next event id number to issue.")


DATABASE_SCHEMA = [
    Address,
    InvoiceSettings,
    CardDetails,
    PaymentMethod,
    Customer,
    InvoiceLineItem,
    StatusTransitions,
    PaymentReference,
    PaymentStatusTransitions,
    InvoicePayment,
    PaymentError,
    NextAction,
    PaymentAttempt,
    Invoice,
    CreditNoteRefund,
    CreditNoteLineItem,
    CreditNote,
    RetryRule,
    RetryPolicy,
    AccountConfiguration,
    EventRequest,
    EventData,
    Event,
    IdempotencyRecord,
    CollectionDeskState,
]


# --------------------------------------------------------------------------- #
# Authoring policy
# --------------------------------------------------------------------------- #

AUTHORING_POLICY: Dict[str, Union[List[str], Dict[str, Dict[str, str]]]] = {
    "seed": [
        "/customers",
        "/payment_methods",
        "/invoices",
        "/invoice_line_items",
        "/invoice_payments",
        "/payment_attempts",
        "/credit_notes",
        "/credit_note_line_items",
        "/events",
        "/account",
    ],
    "advance": [
        "/payment_attempts",
        "/events",
    ],
    "protected": [
        "/current_time",
        "/idempotency_records",
    ],
    "collections": {
        "/customers": {"key": "id", "counter": "/customer_counter", "counter_prefix": "cus_"},
        "/payment_methods": {"key": "id", "counter": "/payment_method_counter", "counter_prefix": "pm_"},
        "/invoices": {"key": "id", "counter": "/invoice_counter", "counter_prefix": "in_"},
        "/invoice_line_items": {"key": "id", "counter": "/line_item_counter", "counter_prefix": "il_"},
        "/invoice_payments": {"key": "id", "counter": "/invoice_payment_counter", "counter_prefix": "inpay_"},
        "/payment_attempts": {"key": "id", "counter": "/payment_attempt_counter", "counter_prefix": "pi_"},
        "/credit_notes": {"key": "id", "counter": "/credit_note_counter", "counter_prefix": "cn_"},
        "/credit_note_line_items": {"key": "id", "counter": "/credit_note_line_counter", "counter_prefix": "cnli_"},
        "/events": {"key": "id", "counter": "/event_counter", "counter_prefix": "evt_"},
    },
}


def validate_authoring(before: dict, after: dict, mode: str) -> None:
    """Validate domain invariants of an authored state transition.

    Raises ValueError for broken links, conflicting identity copies, incomplete
    domain effects or changed committed history. Never mutates its inputs.
    """
    customers = after.get("customers") or {}
    methods = after.get("payment_methods") or {}
    invoices = after.get("invoices") or {}
    lines = after.get("invoice_line_items") or {}
    payments = after.get("invoice_payments") or {}
    credit_notes = after.get("credit_notes") or {}
    credit_lines = after.get("credit_note_line_items") or {}
    attempts = after.get("payment_attempts") or {}

    # --- referential integrity ------------------------------------------- #
    for key, customer in customers.items():
        if customer.get("id") != key:
            raise ValueError(f"customer key {key} does not match its id")
        default_pm = (customer.get("invoice_settings") or {}).get("default_payment_method")
        if default_pm is not None:
            pm = methods.get(default_pm)
            if pm is None:
                raise ValueError(f"customer {key} references unknown payment method {default_pm}")
            if pm.get("customer") != key:
                raise ValueError(f"payment method {default_pm} is not attached to customer {key}")

    for key, pm in methods.items():
        if pm.get("id") != key:
            raise ValueError(f"payment method key {key} does not match its id")
        owner = pm.get("customer")
        if owner is not None and owner not in customers:
            raise ValueError(f"payment method {key} references unknown customer {owner}")

    for key, invoice in invoices.items():
        if invoice.get("id") != key:
            raise ValueError(f"invoice key {key} does not match its id")
        customer_id = invoice.get("customer")
        if customer_id not in customers:
            raise ValueError(f"invoice {key} references unknown customer {customer_id}")
        for line_id in invoice.get("lines") or []:
            line = lines.get(line_id)
            if line is None:
                raise ValueError(f"invoice {key} references unknown line item {line_id}")
            if line.get("invoice") != key:
                raise ValueError(f"line item {line_id} is not attached to invoice {key}")
        for payment_id in invoice.get("payments") or []:
            payment = payments.get(payment_id)
            if payment is None:
                raise ValueError(f"invoice {key} references unknown invoice payment {payment_id}")
            if payment.get("invoice") != key:
                raise ValueError(f"invoice payment {payment_id} is not attached to invoice {key}")

        transitions = invoice.get("status_transitions") or {}
        status = invoice.get("status")
        if status == "open" and transitions.get("finalized_at") is None:
            raise ValueError(f"open invoice {key} has no finalization timestamp")
        if status == "paid" and transitions.get("paid_at") is None:
            raise ValueError(f"paid invoice {key} has no paid_at timestamp")
        if status == "void" and transitions.get("voided_at") is None:
            raise ValueError(f"void invoice {key} has no voided_at timestamp")
        if status == "uncollectible" and transitions.get("marked_uncollectible_at") is None:
            raise ValueError(f"uncollectible invoice {key} has no marked_uncollectible_at timestamp")

        if transitions.get("finalized_at") is not None:
            customer = customers[customer_id]
            if invoice.get("customer_email") != customer.get("email"):
                raise ValueError(f"invoice {key} carries a conflicting customer_email copy")
            if invoice.get("customer_name") != customer.get("name"):
                raise ValueError(f"invoice {key} carries a conflicting customer_name copy")

    for key, line in lines.items():
        if line.get("id") != key:
            raise ValueError(f"line item key {key} does not match its id")
        if line.get("invoice") not in invoices:
            raise ValueError(f"line item {key} references unknown invoice {line.get('invoice')}")

    for key, payment in payments.items():
        if payment.get("id") != key:
            raise ValueError(f"invoice payment key {key} does not match its id")
        if payment.get("invoice") not in invoices:
            raise ValueError(f"invoice payment {key} references unknown invoice {payment.get('invoice')}")

    for key, note in credit_notes.items():
        if note.get("id") != key:
            raise ValueError(f"credit note key {key} does not match its id")
        invoice = invoices.get(note.get("invoice"))
        if invoice is None:
            raise ValueError(f"credit note {key} references unknown invoice {note.get('invoice')}")
        if note.get("customer") != invoice.get("customer"):
            raise ValueError(f"credit note {key} customer does not match its invoice customer")
        for line_id in note.get("lines") or []:
            credit_line = credit_lines.get(line_id)
            if credit_line is None:
                raise ValueError(f"credit note {key} references unknown line {line_id}")

    for key, credit_line in credit_lines.items():
        if credit_line.get("id") != key:
            raise ValueError(f"credit note line key {key} does not match its id")
        ili = credit_line.get("invoice_line_item")
        if credit_line.get("type") == "invoice_line_item" and ili not in lines:
            raise ValueError(f"credit note line {key} references unknown invoice line item {ili}")

    for key, attempt in attempts.items():
        if attempt.get("id") != key:
            raise ValueError(f"payment attempt key {key} does not match its id")
        if attempt.get("customer") not in customers:
            raise ValueError(f"payment attempt {key} references unknown customer {attempt.get('customer')}")
        invoice_id = attempt.get("invoice")
        if invoice_id is not None:
            invoice = invoices.get(invoice_id)
            if invoice is None:
                raise ValueError(f"payment attempt {key} references unknown invoice {invoice_id}")
            if invoice.get("customer") != attempt.get("customer"):
                raise ValueError(f"payment attempt {key} customer does not match its invoice customer")

    # committed history ---------------------------------------------------- #
    if mode == "seed":
        for key in (before.get("invoices") or {}):
            if key not in invoices:
                raise ValueError(f"seeded invoice {key} was removed")

    for key, old in (before.get("invoices") or {}).items():
        new = invoices.get(key)
        if new is None:
            continue
        old_transitions = old.get("status_transitions") or {}
        new_transitions = new.get("status_transitions") or {}
        if old_transitions.get("finalized_at") is not None:
            if new_transitions.get("finalized_at") != old_transitions.get("finalized_at"):
                raise ValueError(f"finalized invoice {key} changed its finalization timestamp")
            if new.get("number") != old.get("number"):
                raise ValueError(f"finalized invoice {key} changed its number")
            if new.get("customer") != old.get("customer"):
                raise ValueError(f"finalized invoice {key} changed its customer")
        if old.get("status") == "void" and new.get("status") != "void":
            raise ValueError(f"void invoice {key} cannot leave the terminal status")


# --------------------------------------------------------------------------- #
# Environment
# --------------------------------------------------------------------------- #


class ReceivablesCollectionDesk:
    """Invoice-to-cash collection desk for a single merchant."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = CollectionDeskState(**config)

    # ------------------------------------------------------------------ time #
    @staticmethod
    def _iso(ts: int) -> str:
        """Render an epoch second as an ISO-8601 UTC string."""
        return (_EPOCH + timedelta(seconds=int(ts))).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _parse_ts(iso: str) -> int:
        """Parse an ISO-8601 UTC string into an epoch second."""
        return int((datetime.fromisoformat(iso.replace("Z", "+00:00")) - _EPOCH).total_seconds())

    def _now(self) -> int:
        """Current desk time in epoch seconds."""
        return self._parse_ts(self.config.current_time)

    def _tick(self) -> int:
        """Advance the desk clock by one second and return the new time."""
        ts = self._now() + 1
        self.config.current_time = self._iso(ts)
        return ts

    # ------------------------------------------------------------------ ids #
    def _new_id(self, prefix: str, counter: str) -> str:
        """Allocate the next deterministic id for a collection."""
        number = getattr(self.config, counter)
        setattr(self.config, counter, number + 1)
        return f"{prefix}{number:06d}"

    # ---------------------------------------------------------- idempotency #
    @staticmethod
    def _fp(params: dict) -> str:
        """Canonical fingerprint of a request's parameters."""
        return json.dumps(params, sort_keys=True, default=str)

    def _idem(self, key: Optional[str], endpoint: str, fingerprint: str) -> Optional[dict]:
        """Replay a stored response, or refuse a conflicting key reuse."""
        if key is None:
            return None
        if not isinstance(key, str) or len(key) > 255:
            return _err("invalid_request_error", "parameter_invalid", "idempotency_key must be at most 255 characters", "idempotency_key")
        record = self.config.idempotency_records.get(key)
        if record is None:
            return None
        if record.expires_at <= self._now():
            return None
        if record.endpoint != endpoint or record.params != fingerprint:
            return _err("idempotency_error", "idempotency_key_reuse", "The idempotency key was reused with different parameters", "idempotency_key")
        return json.loads(record.response)

    def _idem_store(self, key: Optional[str], endpoint: str, fingerprint: str, response: dict) -> None:
        """Store the first response of an idempotent call for 24 hours."""
        if key is None:
            return
        now = self._now()
        self.config.idempotency_records[key] = IdempotencyRecord(
            key=key,
            endpoint=endpoint,
            params=fingerprint,
            response=json.dumps(response, sort_keys=True, default=str),
            created=now,
            expires_at=now + 86400,
        )

    # --------------------------------------------------------------- events #
    @staticmethod
    def _snapshot(obj: BaseModel) -> Dict[str, Union[str, int, bool]]:
        """Build a compact snapshot of an object for the webhook ledger."""
        raw = obj.model_dump()
        out: Dict[str, Union[str, int, bool]] = {}
        for key in _SNAPSHOT_KEYS:
            value = raw.get(key)
            if value is None:
                continue
            if isinstance(value, bool) or isinstance(value, (str, int)):
                out[key] = value
        return out

    def _emit(self, event_type: str, obj: BaseModel, now: int, idempotency_key: Optional[str] = None) -> Event:
        """Append one event to the outbound webhook ledger."""
        event_id = self._new_id("evt_", "event_counter")
        event = Event(
            id=event_id,
            created=now,
            type=event_type,
            data=EventData(object=self._snapshot(obj)),
            request=EventRequest(id=f"req_{event_id[4:]}", idempotency_key=idempotency_key),
        )
        self.config.events[event_id] = event
        return event

    # ------------------------------------------------------------- lookups #
    def _invoice_payment_objs(self, invoice: Invoice) -> List[InvoicePayment]:
        """Resolve an invoice's invoice payment records."""
        return [self.config.invoice_payments[p] for p in invoice.payments if p in self.config.invoice_payments]

    def _open_non_default_payments(self, invoice: Invoice) -> List[InvoicePayment]:
        """Open manually applied payments, which block write-off tools."""
        return [p for p in self._invoice_payment_objs(invoice) if p.status == "open" and not p.is_default]

    def _paid_non_default_payments(self, invoice: Invoice) -> List[InvoicePayment]:
        """Manually applied payments that have been paid."""
        return [p for p in self._invoice_payment_objs(invoice) if p.status == "paid" and not p.is_default]

    @staticmethod
    def _decline_for(payment_method: PaymentMethod) -> Optional[tuple]:  # (code, message, hard)
        """Deterministic decline outcome for a saved instrument."""
        if payment_method.type != "card":
            return None
        return _CARD_DECLINES.get(payment_method.card.last4 or "")

    def _resolve_payment_method(self, invoice: Invoice, customer: Customer) -> Optional[PaymentMethod]:
        """Pick the instrument a retry will charge, skipping non-retryable ones."""
        chain: List[str] = []
        if invoice.default_payment_method:
            chain.append(invoice.default_payment_method)
        if customer.invoice_settings.default_payment_method:
            chain.append(customer.invoice_settings.default_payment_method)
        if customer.default_source:
            chain.append(customer.default_source)
        if not chain:
            attached = sorted(p.id for p in self.config.payment_methods.values() if p.customer == customer.id)
            if attached:
                chain.append(attached[0])
        for pm_id in chain:
            pm = self.config.payment_methods.get(pm_id)
            if pm is not None and pm.retryable:
                return pm
        for pm_id in chain:
            pm = self.config.payment_methods.get(pm_id)
            if pm is not None:
                return pm
        return None

    # ------------------------------------------------------- invoice states #
    def _assign_number(self, invoice: Invoice, customer: Customer) -> None:
        """Assign a unique human-readable invoice number once."""
        if invoice.number is not None:
            return
        used = {
            other.number
            for other in self.config.invoices.values()
            if other.customer == customer.id and other.id != invoice.id and other.number is not None
        }
        while True:
            candidate = f"{customer.invoice_prefix}-{customer.next_invoice_sequence:04d}"
            customer.next_invoice_sequence += 1
            if candidate not in used:
                invoice.number = candidate
                return

    def _recompute_amounts(self, invoice: Invoice) -> None:
        """Recompute invoice totals from its line items and credits."""
        subtotal = 0
        for line_id in invoice.lines:
            line = self.config.invoice_line_items.get(line_id)
            if line is not None:
                subtotal += line.amount
        invoice.subtotal = subtotal
        invoice.total = subtotal
        invoice.amount_due = max(subtotal - invoice.amount_paid - invoice.pre_payment_credit_notes_amount, 0)
        invoice.amount_remaining = invoice.amount_due

    def _sync_default_payment(self, invoice: Invoice, now: int) -> None:
        """Keep exactly one open default invoice payment at amount_remaining."""
        if invoice.status != "open" or invoice.amount_remaining <= 0:
            return
        opens = [p for p in self._invoice_payment_objs(invoice) if p.is_default and p.status == "open"]
        if opens:
            opens[0].amount_requested = invoice.amount_remaining
            for extra in opens[1:]:
                extra.status = "canceled"
                extra.status_transitions.canceled_at = now
            return
        payment_id = self._new_id("inpay_", "invoice_payment_counter")
        self.config.invoice_payments[payment_id] = InvoicePayment(
            id=payment_id,
            invoice=invoice.id,
            amount_requested=invoice.amount_remaining,
            amount_paid=None,
            created=now,
            currency=invoice.currency,
            is_default=True,
            payment=PaymentReference(payment_intent=None),
            status="open",
            status_transitions=PaymentStatusTransitions(),
        )
        invoice.payments.append(payment_id)

    def _on_invoice_paid(self, invoice: Invoice, now: int) -> None:
        """Apply the terminal paid transition to an invoice."""
        invoice.status = "paid"
        invoice.status_transitions.paid_at = now
        invoice.amount_due = 0
        invoice.amount_remaining = 0
        invoice.next_payment_attempt = None
        invoice.auto_advance = False
        for payment in self._invoice_payment_objs(invoice):
            if payment.status == "open":
                payment.status = "paid"
                payment.status_transitions.paid_at = now
                if payment.amount_paid is None:
                    payment.amount_paid = payment.amount_requested

    def _cancel_open_payments(self, invoice: Invoice, now: int) -> None:
        """Cancel every open invoice payment of an invoice."""
        for payment in self._invoice_payment_objs(invoice):
            if payment.status == "open":
                payment.status = "canceled"
                payment.status_transitions.canceled_at = now

    def _retry_delay_days(self, attempt_count: int) -> Optional[int]:
        """Days until the next attempt, or None when the dunning cycle ended."""
        policy = self.config.account.retry_policy
        if policy.mode == "custom":
            rules = policy.custom_rules
            if not rules or attempt_count > len(rules):
                return None
            return int(rules[attempt_count - 1].days_after_previous_attempt)
        window_days = _WINDOW_DAYS.get(policy.retry_window, 14)
        if attempt_count > policy.retry_count:
            return None
        return -(-window_days * attempt_count // policy.retry_count)

    def _schedule_next_attempt(self, invoice: Invoice, now: int) -> None:
        """Set next_payment_attempt from the policy, or end the dunning cycle."""
        delay = self._retry_delay_days(invoice.attempt_count)
        if delay is not None:
            invoice.next_payment_attempt = now + delay * 86400
            return
        invoice.next_payment_attempt = None
        policy = self.config.account.retry_policy
        if policy.on_exhaustion == "mark_uncollectible" and invoice.status in ("open", "uncollectible"):
            self._cancel_open_payments(invoice, now)
            invoice.status = "uncollectible"
            invoice.status_transitions.marked_uncollectible_at = now
            invoice.auto_advance = False
            self._emit("invoice.marked_uncollectible", invoice, now)

    def _refresh_delinquency(self, customer_id: str, now: int) -> None:
        """Recompute the customer's past-due flag from their open invoices."""
        customer = self.config.customers.get(customer_id)
        if customer is None:
            return
        invoices = [i for i in self.config.invoices.values() if i.customer == customer_id]
        if not invoices:
            return
        customer.delinquent = any(
            i.status == "open" and i.due_date is not None and i.due_date < now for i in invoices
        )

    # ---------------------------------------------------------- rendering #
    def _invoice_out(self, invoice: Invoice, expand: Optional[List[str]] = None) -> dict:
        """Render an invoice, expanding lines/payments on request."""
        data = invoice.model_dump()
        data.pop("lines", None)
        data.pop("payments", None)
        if expand:
            if "lines.data" in expand:
                data["lines"] = {
                    "object": "list",
                    "url": f"/v1/invoices/{invoice.id}/lines",
                    "has_more": False,
                    "data": [
                        self.config.invoice_line_items[i].model_dump()
                        for i in invoice.lines
                        if i in self.config.invoice_line_items
                    ],
                }
            if "payments.data" in expand:
                data["payments"] = {
                    "object": "list",
                    "url": "/v1/invoice_payments",
                    "has_more": False,
                    "data": [
                        self.config.invoice_payments[i].model_dump()
                        for i in invoice.payments
                        if i in self.config.invoice_payments
                    ],
                }
        return data

    def _credit_note_out(self, note: CreditNote) -> dict:
        """Render a credit note with its nested lines."""
        data = note.model_dump()
        data["lines"] = {
            "object": "list",
            "has_more": False,
            "url": f"/v1/credit_notes/{note.id}/lines",
            "data": [
                self.config.credit_note_line_items[i].model_dump()
                for i in note.lines
                if i in self.config.credit_note_line_items
            ],
        }
        return data

    @staticmethod
    def _check_metadata(metadata) -> Optional[dict]:
        """Validate a metadata map, returning an error envelope or None."""
        if metadata is None:
            return None
        if not isinstance(metadata, dict):
            return _err("invalid_request_error", "parameter_invalid", "metadata must be a map of strings", "metadata")
        if len(metadata) > 50:
            return _err("invalid_request_error", "parameter_invalid", "metadata supports at most 50 keys", "metadata")
        for key, value in metadata.items():
            if not isinstance(key, str) or len(key) > 40:
                return _err("invalid_request_error", "parameter_invalid", "metadata keys must be strings of at most 40 characters", "metadata")
            if not isinstance(value, str) or len(value) > 500:
                return _err("invalid_request_error", "parameter_invalid", "metadata values must be strings of at most 500 characters", "metadata")
        return None

    @staticmethod
    def _range_filter(value, name: str):
        """Validate a {gte,lte} range parameter, returning (range, error)."""
        if not isinstance(value, dict):
            return None, _err("invalid_request_error", "parameter_invalid", f"{name} must be a map of gte/lte", name)
        for key, bound in value.items():
            if key not in ("gte", "lte"):
                return None, _err("invalid_request_error", "parameter_invalid", f"{name} only accepts gte and lte", name)
            if not isinstance(bound, int) or isinstance(bound, bool):
                return None, _err("invalid_request_error", "parameter_invalid", f"{name}.{key} must be an integer", name)
        if "gte" in value and "lte" in value and value["gte"] > value["lte"]:
            return None, _err("invalid_request_error", "parameter_invalid", f"{name} is inverted", name)
        return value, None

    # ------------------------------------------------------------ invoice #
    @staticmethod
    def _is_int(value) -> bool:
        """True for real integers (booleans excluded)."""
        return isinstance(value, int) and not isinstance(value, bool)

    # ==================================================================== #
    # Tools: discovery / configuration
    # ==================================================================== #

    @tool
    def get_account_configuration(self) -> dict:
        """Load the desk's collection configuration.

        Returns:
            Dictionary with the merchant account configuration, including the
            nested retry policy, default currency and collection method.
        """
        return {"account": self.config.account.model_dump()}

    @tool
    def update_retry_policy(
        self,
        mode: str = "smart_retries",
        retry_count: int = 8,
        retry_window: str = "2_weeks",
        custom_rules: Optional[List[Dict[str, int]]] = None,
        on_exhaustion: str = "leave_open",
        applies_to: str = "both",
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Update the account-level dunning clock.

        Args:
            mode: smart_retries or custom.
            retry_count: Number of retries within the retry window (1-20).
            retry_window: 1_week, 2_weeks, 3_weeks, 1_month or 2_months.
            custom_rules: Up to 3 entries of {days_after_previous_attempt}; used when mode=custom.
            on_exhaustion: mark_uncollectible or leave_open after the final attempt.
            applies_to: recurring_invoices, one_off_invoices or both.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the updated retry_policy, or an error envelope.
        """
        params = {
            "mode": mode,
            "retry_count": retry_count,
            "retry_window": retry_window,
            "custom_rules": custom_rules,
            "on_exhaustion": on_exhaustion,
            "applies_to": applies_to,
        }
        cached = self._idem(idempotency_key, "update_retry_policy", self._fp(params))
        if cached is not None:
            return cached
        if mode not in ("smart_retries", "custom"):
            return _err("invalid_request_error", "parameter_invalid", "mode must be smart_retries or custom", "mode")
        if not self._is_int(retry_count) or retry_count < 1 or retry_count > 20:
            return _err("invalid_request_error", "parameter_invalid", "retry_count must be an integer between 1 and 20", "retry_count")
        if retry_window not in _KNOWN_RETRY_WINDOWS:
            return _err("invalid_request_error", "parameter_invalid", "retry_window is not a supported value", "retry_window")
        if on_exhaustion not in ("mark_uncollectible", "leave_open"):
            return _err("invalid_request_error", "parameter_invalid", "on_exhaustion must be mark_uncollectible or leave_open", "on_exhaustion")
        if applies_to not in ("recurring_invoices", "one_off_invoices", "both"):
            return _err("invalid_request_error", "parameter_invalid", "applies_to is not a supported value", "applies_to")
        parsed_rules: List[RetryRule] = []
        if custom_rules is not None:
            if not isinstance(custom_rules, list):
                return _err("invalid_request_error", "parameter_invalid", "custom_rules must be a list", "custom_rules")
            if len(custom_rules) > 3:
                return _err("invalid_request_error", "parameter_invalid", "custom_rules must contain at most 3 entries", "custom_rules")
            for rule in custom_rules:
                if not isinstance(rule, dict) or "days_after_previous_attempt" not in rule:
                    return _err("invalid_request_error", "parameter_invalid", "each custom rule needs days_after_previous_attempt", "custom_rules")
                days = rule["days_after_previous_attempt"]
                if not self._is_int(days) or days < 1 or days > 90:
                    return _err("invalid_request_error", "parameter_invalid", "days_after_previous_attempt must be between 1 and 90", "custom_rules")
                parsed_rules.append(RetryRule(days_after_previous_attempt=days))
        if mode == "custom" and not parsed_rules:
            return _err("invalid_request_error", "parameter_invalid", "custom_rules is required when mode is custom", "custom_rules")

        now = self._tick()
        policy = self.config.account.retry_policy
        policy.mode = mode
        policy.retry_count = retry_count
        policy.retry_window = retry_window
        policy.custom_rules = parsed_rules
        policy.on_exhaustion = on_exhaustion
        policy.applies_to = applies_to
        policy.updated = now
        result = {"retry_policy": policy.model_dump()}
        self._idem_store(idempotency_key, "update_retry_policy", self._fp(params), result)
        return result

    @tool
    def get_reference_data(self, table: Optional[str] = None) -> dict:
        """Resolve the enum lookup tables used to validate inputs and outputs.

        Args:
            table: One of invoice_status, collection_method, credit_note_reason,
                credit_note_status, credit_note_type, invoice_payment_status,
                payment_intent_status, decline_code, event_type, currency,
                retry_window, local_payment_method_retry; omit for all tables.

        Returns:
            Dictionary with the requested lookup tables, or an error envelope.
        """
        if table is None:
            return {"tables": copy.deepcopy(REFERENCE_DATA)}
        if not isinstance(table, str) or table not in REFERENCE_DATA:
            return _err("invalid_request_error", "parameter_invalid", "Unknown table", "table")
        return {"tables": {table: copy.deepcopy(REFERENCE_DATA[table])}}

    @tool
    def list_customers(
        self,
        email: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
    ) -> dict:
        """List customers, optionally filtered by exact email.

        Args:
            email: Filter to customers with this exact email address.
            limit: Maximum number of objects to return, at most 100.
            starting_after: Customer id cursor; returns objects after this one.

        Returns:
            Dictionary with the paginated list of customer objects, or an error envelope.
        """
        if not self._is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_request_error", "parameter_invalid", "Invalid limit", "limit")
        ids = sorted(self.config.customers.keys())
        if starting_after is not None:
            if starting_after not in self.config.customers:
                return _err("invalid_request_error", "resource_missing", "No such customer", "starting_after")
            ids = [i for i in ids if i > starting_after]
        data = []
        for customer_id in ids:
            customer = self.config.customers[customer_id]
            if email is not None and customer.email != email:
                continue
            data.append(customer.model_dump())
        has_more = len(data) > limit
        return {"object": "list", "url": "/v1/customers", "has_more": has_more, "data": data[:limit]}

    @tool
    def get_customer(self, customer_id: Optional[str] = None) -> dict:
        """Read one customer together with the payment methods attached to it.

        Args:
            customer_id: Customer id from list_customers.

        Returns:
            Dictionary with the customer object plus payment_methods, or an error envelope.
        """
        customer = self.config.customers.get(customer_id) if isinstance(customer_id, str) else None
        if customer is None:
            return _err("invalid_request_error", "resource_missing", "No such customer", "customer_id")
        data = customer.model_dump()
        data["payment_methods"] = [
            pm.model_dump()
            for pm in sorted(self.config.payment_methods.values(), key=lambda p: p.id)
            if pm.customer == customer.id
        ]
        return data

    @tool
    def update_customer_payment_method(
        self,
        customer_id: Optional[str] = None,
        default_payment_method: Optional[str] = None,
        scope: str = "invoice_settings",
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Install a new default payment method after a hard decline.

        Args:
            customer_id: Customer id from list_customers or get_customer.
            default_payment_method: Payment method id from get_customer.payment_methods.
            scope: invoice_settings writes invoice_settings.default_payment_method;
                legacy_source writes default_source.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the updated customer, or an error envelope.
        """
        params = {"customer_id": customer_id, "default_payment_method": default_payment_method, "scope": scope}
        cached = self._idem(idempotency_key, "update_customer_payment_method", self._fp(params))
        if cached is not None:
            return cached
        customer = self.config.customers.get(customer_id) if isinstance(customer_id, str) else None
        if customer is None:
            return _err("invalid_request_error", "resource_missing", "No such customer", "customer_id")
        if scope not in ("invoice_settings", "legacy_source"):
            return _err("invalid_request_error", "parameter_invalid", "scope must be invoice_settings or legacy_source", "scope")
        method = self.config.payment_methods.get(default_payment_method) if isinstance(default_payment_method, str) else None
        if method is None or method.customer != customer.id:
            return _err("invalid_request_error", "parameter_invalid", "The payment method is not attached to this customer", "default_payment_method")

        self._tick()
        if scope == "invoice_settings":
            customer.invoice_settings.default_payment_method = method.id
        else:
            customer.default_source = method.id
        result = customer.model_dump()
        self._idem_store(idempotency_key, "update_customer_payment_method", self._fp(params), result)
        return result

    @tool
    def list_customer_payments(
        self,
        customer_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 10,
    ) -> dict:
        """List the payment attempts belonging to a customer.

        Args:
            customer_id: Customer id from list_customers.
            status: Filter by succeeded, processing or requires_payment_method.
            limit: Maximum number of objects to return.

        Returns:
            Dictionary with the paginated list of payment attempts, or an error envelope.
        """
        customer = self.config.customers.get(customer_id) if isinstance(customer_id, str) else None
        if customer is None:
            return _err("invalid_request_error", "resource_missing", "No such customer", "customer_id")
        if not self._is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_request_error", "parameter_invalid", "Invalid limit", "limit")
        if status is not None and status not in _KNOWN_ATTEMPT_STATUSES:
            return _err("invalid_request_error", "parameter_invalid", "Invalid status", "status")
        data = [
            attempt.model_dump()
            for attempt in sorted(self.config.payment_attempts.values(), key=lambda a: a.id)
            if attempt.customer == customer.id and (status is None or attempt.status == status)
        ]
        has_more = len(data) > limit
        return {"object": "list", "url": "/v1/payment_intents", "has_more": has_more, "data": data[:limit]}

    @tool
    def list_invoices(
        self,
        customer_id: Optional[str] = None,
        status: Optional[str] = None,
        collection_method: Optional[str] = None,
        due_date: Optional[Dict[str, int]] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
    ) -> dict:
        """List invoices, filterable by customer, status, method and due date.

        Args:
            customer_id: Only return invoices for this customer.
            status: draft, open, paid, uncollectible or void.
            collection_method: charge_automatically or send_invoice.
            due_date: {gte, lte} unix timestamps bounding due_date.
            limit: Maximum number of objects to return.
            starting_after: Invoice id cursor; returns objects after this one.

        Returns:
            Dictionary with the paginated list of invoices, or an error envelope.
        """
        if not self._is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_request_error", "parameter_invalid", "Invalid limit", "limit")
        if status is not None and status not in _KNOWN_INVOICE_STATUSES:
            return _err("invalid_request_error", "parameter_invalid", "Invalid status", "status")
        if collection_method is not None and collection_method not in _KNOWN_COLLECTION_METHODS:
            return _err("invalid_request_error", "parameter_invalid", "Invalid collection_method", "collection_method")
        bounds, error = self._range_filter(due_date, "due_date") if due_date is not None else (None, None)
        if error is not None:
            return error
        if starting_after is not None and starting_after not in self.config.invoices:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "starting_after")
        ids = sorted(self.config.invoices.keys())
        if starting_after is not None:
            ids = [i for i in ids if i > starting_after]
        data = []
        for invoice_id in ids:
            invoice = self.config.invoices[invoice_id]
            if customer_id is not None and invoice.customer != customer_id:
                continue
            if status is not None and invoice.status != status:
                continue
            if collection_method is not None and invoice.collection_method != collection_method:
                continue
            if bounds is not None:
                if invoice.due_date is None:
                    continue
                if "gte" in bounds and invoice.due_date < bounds["gte"]:
                    continue
                if "lte" in bounds and invoice.due_date > bounds["lte"]:
                    continue
            data.append(self._invoice_out(invoice))
        has_more = len(data) > limit
        return {"object": "list", "url": "/v1/invoices", "has_more": has_more, "data": data[:limit]}

    @tool
    def get_invoice(self, invoice_id: Optional[str] = None, expand: Optional[List[str]] = None) -> dict:
        """Read one invoice, optionally expanding its lines and payments.

        Args:
            invoice_id: Invoice id from create_invoice or list_invoices.
            expand: Fields to expand: lines.data and/or payments.data.

        Returns:
            Dictionary with the invoice object, or an error envelope.
        """
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if expand is not None:
            if not isinstance(expand, list) or any(
                not isinstance(item, str) or item not in ("lines.data", "payments.data") for item in expand
            ):
                return _err("invalid_request_error", "parameter_invalid", "expand only accepts lines.data and payments.data", "expand")
        return self._invoice_out(invoice, expand)

    @tool
    def list_invoice_line_items(
        self,
        invoice_id: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
    ) -> dict:
        """List the line items of an invoice.

        Args:
            invoice_id: Invoice id from create_invoice or list_invoices.
            limit: Maximum number of objects to return.
            starting_after: Line item id cursor; returns objects after this one.

        Returns:
            Dictionary with the paginated list of line items, or an error envelope.
        """
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if not self._is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_request_error", "parameter_invalid", "Invalid limit", "limit")
        ids = [i for i in invoice.lines if i in self.config.invoice_line_items]
        if starting_after is not None:
            if starting_after not in ids:
                return _err("invalid_request_error", "resource_missing", "No such line item", "starting_after")
            ids = ids[ids.index(starting_after) + 1:]
        data = [self.config.invoice_line_items[i].model_dump() for i in ids[:limit]]
        return {
            "object": "list",
            "url": f"/v1/invoices/{invoice.id}/lines",
            "has_more": len(ids) > limit,
            "data": data,
        }

    # ==================================================================== #
    # Tools: invoice state advancement
    # ==================================================================== #

    @tool
    def create_invoice(
        self,
        customer_id: Optional[str] = None,
        collection_method: str = "charge_automatically",
        auto_advance: bool = False,
        days_until_due: Optional[int] = None,
        due_date: Optional[int] = None,
        description: Optional[str] = None,
        default_payment_method: Optional[str] = None,
        number: Optional[str] = None,
        statement_descriptor: Optional[str] = None,
        footer: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Create a draft invoice for a customer.

        Args:
            customer_id: Customer to bill, from list_customers.
            collection_method: charge_automatically or send_invoice.
            auto_advance: Whether the desk performs automatic collection.
            days_until_due: Days from creation until due; only valid with send_invoice.
            due_date: Unix timestamp the invoice is due; only valid with send_invoice.
            description: Memo attached to the object.
            default_payment_method: Payment method id to charge for this invoice.
            number: Override for the invoice number normally assigned at finalization.
            statement_descriptor: Statement descriptor for the receivable.
            footer: Footer rendered on the invoice.
            metadata: Key-value pairs, at most 50 keys.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the created draft invoice, or an error envelope.
        """
        params = {
            "customer_id": customer_id,
            "collection_method": collection_method,
            "auto_advance": auto_advance,
            "days_until_due": days_until_due,
            "due_date": due_date,
            "description": description,
            "default_payment_method": default_payment_method,
            "number": number,
            "statement_descriptor": statement_descriptor,
            "footer": footer,
            "metadata": metadata,
        }
        cached = self._idem(idempotency_key, "create_invoice", self._fp(params))
        if cached is not None:
            return cached
        customer = self.config.customers.get(customer_id) if isinstance(customer_id, str) else None
        if customer is None:
            return _err("invalid_request_error", "resource_missing", "No such customer", "customer_id")
        if collection_method not in _KNOWN_COLLECTION_METHODS:
            return _err("invalid_request_error", "parameter_invalid", "Invalid collection_method", "collection_method")
        if not isinstance(auto_advance, bool):
            return _err("invalid_request_error", "parameter_invalid", "auto_advance must be a boolean", "auto_advance")
        if collection_method == "charge_automatically":
            if due_date is not None:
                return _err("invalid_request_error", "parameter_invalid", "Received unknown parameter: due_date", "due_date")
            if days_until_due is not None:
                return _err("invalid_request_error", "parameter_invalid", "Received unknown parameter: days_until_due", "days_until_due")
        else:
            if due_date is not None and days_until_due is not None:
                return _err("invalid_request_error", "parameter_invalid", "You cannot provide both due_date and days_until_due", "due_date")
            if due_date is not None and not self._is_int(due_date):
                return _err("invalid_request_error", "parameter_invalid", "due_date must be a unix timestamp", "due_date")
            if days_until_due is not None and (not self._is_int(days_until_due) or days_until_due < 0):
                return _err("invalid_request_error", "parameter_invalid", "days_until_due must be a non-negative integer", "days_until_due")
        if default_payment_method is not None:
            method = self.config.payment_methods.get(default_payment_method)
            if method is None or method.customer != customer.id:
                return _err("invalid_request_error", "parameter_invalid", "The payment method is not attached to this customer", "default_payment_method")
        metadata_error = self._check_metadata(metadata)
        if metadata_error is not None:
            return metadata_error

        now = self._tick()
        invoice_id = self._new_id("in_", "invoice_counter")
        computed_due = None
        if collection_method == "send_invoice":
            computed_due = due_date
            if computed_due is None and days_until_due is not None:
                computed_due = now + days_until_due * 86400
        invoice = Invoice(
            id=invoice_id,
            status="draft",
            collection_method=collection_method,
            auto_advance=auto_advance,
            billing_reason="manual",
            created=now,
            currency=customer.currency or self.config.account.default_currency,
            customer=customer.id,
            customer_address=customer.address,
            customer_email=customer.email,
            customer_name=customer.name,
            customer_tax_exempt=customer.tax_exempt,
            default_payment_method=default_payment_method,
            description=description,
            due_date=computed_due,
            days_until_due=days_until_due if collection_method == "send_invoice" else None,
            metadata=dict(metadata or {}),
            number=number,
            period_start=now,
            period_end=now,
            statement_descriptor=statement_descriptor,
            footer=footer,
        )
        self.config.invoices[invoice_id] = invoice
        self._emit("invoice.created", invoice, now, idempotency_key)
        invoice.webhooks_delivered_at = now
        result = self._invoice_out(invoice)
        self._idem_store(idempotency_key, "create_invoice", self._fp(params), result)
        return result

    @tool
    def add_invoice_line_item(
        self,
        invoice_id: Optional[str] = None,
        amount: Optional[int] = None,
        currency: Optional[str] = None,
        description: Optional[str] = None,
        quantity: int = 1,
        period: Optional[Dict[str, int]] = None,
        metadata: Optional[Dict[str, str]] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Append a line item to a draft invoice.

        Args:
            invoice_id: Draft invoice id from create_invoice.
            amount: Unit amount in the smallest currency unit; negative applies a credit.
            currency: ISO currency code; defaults to the invoice currency.
            description: Text displayed on the invoice for this line.
            quantity: Number of units billed.
            period: {start, end} period the line covers.
            metadata: Key-value pairs.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the created invoice line item, or an error envelope.
        """
        params = {
            "invoice_id": invoice_id,
            "amount": amount,
            "currency": currency,
            "description": description,
            "quantity": quantity,
            "period": period,
            "metadata": metadata,
        }
        cached = self._idem(idempotency_key, "add_invoice_line_item", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status != "draft":
            return _err(
                "invalid_request_error",
                "invoice_not_editable",
                "Updating an invoice's line items is only possible before the invoice is finalized",
                "invoice_id",
            )
        if not self._is_int(amount):
            return _err("invalid_request_error", "parameter_invalid", "amount is required and must be an integer", "amount")
        if not self._is_int(quantity) or quantity < 1:
            return _err("invalid_request_error", "parameter_invalid", "quantity must be an integer of at least 1", "quantity")
        if currency is not None and currency not in _KNOWN_CURRENCIES:
            return _err("invalid_request_error", "parameter_invalid", "Invalid currency", "currency")
        if period is not None:
            if (
                not isinstance(period, dict)
                or not self._is_int(period.get("start"))
                or not self._is_int(period.get("end"))
                or period["end"] < period["start"]
            ):
                return _err("invalid_request_error", "parameter_invalid", "period must be {start, end} with end >= start", "period")
        metadata_error = self._check_metadata(metadata)
        if metadata_error is not None:
            return metadata_error

        now = self._tick()
        line_id = self._new_id("il_", "line_item_counter")
        window = period if period is not None else {"start": now, "end": now}
        line = InvoiceLineItem(
            id=line_id,
            invoice=invoice.id,
            amount=amount * quantity,
            currency=currency or invoice.currency,
            description=description,
            discountable=True,
            quantity=quantity,
            period=window,
            pricing={"type": "price_details", "unit_amount_decimal": str(amount)},
            metadata=dict(metadata or {}),
        )
        self.config.invoice_line_items[line_id] = line
        invoice.lines.append(line_id)
        self._recompute_amounts(invoice)
        result = line.model_dump()
        self._idem_store(idempotency_key, "add_invoice_line_item", self._fp(params), result)
        return result

    @tool
    def update_invoice(
        self,
        invoice_id: Optional[str] = None,
        auto_advance: Optional[bool] = None,
        next_payment_attempt: Optional[int] = None,
        description: Optional[str] = None,
        due_date: Optional[int] = None,
        days_until_due: Optional[int] = None,
        collection_method: Optional[str] = None,
        default_payment_method: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Correct a draft invoice, or adjust collection on an open invoice.

        Args:
            invoice_id: Invoice id from create_invoice or list_invoices.
            auto_advance: Whether the desk performs automatic collection.
            next_payment_attempt: Unix timestamp to re-arm the next collection attempt.
            description: Memo attached to the object.
            due_date: Due date; draft send_invoice invoices only.
            days_until_due: Days until due; draft send_invoice invoices only.
            collection_method: charge_automatically or send_invoice; draft invoices only.
            default_payment_method: Payment method to charge; draft invoices only.
            metadata: Key-value pairs.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the updated invoice, or an error envelope.
        """
        params = {
            "invoice_id": invoice_id,
            "auto_advance": auto_advance,
            "next_payment_attempt": next_payment_attempt,
            "description": description,
            "due_date": due_date,
            "days_until_due": days_until_due,
            "collection_method": collection_method,
            "default_payment_method": default_payment_method,
            "metadata": metadata,
        }
        cached = self._idem(idempotency_key, "update_invoice", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status not in ("draft", "open"):
            return _err("invalid_request_error", "invoice_not_editable", "Invoice is not editable", "invoice_id")
        open_fields = ("auto_advance", "next_payment_attempt", "description", "metadata")
        supplied = {
            "auto_advance": auto_advance,
            "next_payment_attempt": next_payment_attempt,
            "description": description,
            "due_date": due_date,
            "days_until_due": days_until_due,
            "collection_method": collection_method,
            "default_payment_method": default_payment_method,
            "metadata": metadata,
        }
        if invoice.status == "open":
            for field_name, value in supplied.items():
                if value is not None and field_name not in open_fields:
                    return _err("invalid_request_error", "invoice_not_editable", "Invoice is not editable", field_name)
        if auto_advance is not None and not isinstance(auto_advance, bool):
            return _err("invalid_request_error", "parameter_invalid", "auto_advance must be a boolean", "auto_advance")
        if next_payment_attempt is not None and not self._is_int(next_payment_attempt):
            return _err("invalid_request_error", "parameter_invalid", "next_payment_attempt must be a unix timestamp", "next_payment_attempt")
        if due_date is not None and not self._is_int(due_date):
            return _err("invalid_request_error", "parameter_invalid", "due_date must be a unix timestamp", "due_date")
        if days_until_due is not None and (not self._is_int(days_until_due) or days_until_due < 0):
            return _err("invalid_request_error", "parameter_invalid", "days_until_due must be a non-negative integer", "days_until_due")
        if collection_method is not None and collection_method not in _KNOWN_COLLECTION_METHODS:
            return _err("invalid_request_error", "parameter_invalid", "Invalid collection_method", "collection_method")
        if default_payment_method is not None:
            method = self.config.payment_methods.get(default_payment_method)
            if method is None or method.customer != invoice.customer:
                return _err("invalid_request_error", "parameter_invalid", "The payment method is not attached to this customer", "default_payment_method")
        metadata_error = self._check_metadata(metadata)
        if metadata_error is not None:
            return metadata_error
        target_method = collection_method or invoice.collection_method
        if target_method == "charge_automatically":
            if due_date is not None:
                return _err("invalid_request_error", "parameter_invalid", "Received unknown parameter: due_date", "due_date")
            if days_until_due is not None:
                return _err("invalid_request_error", "parameter_invalid", "Received unknown parameter: days_until_due", "days_until_due")

        now = self._tick()
        if auto_advance is not None:
            invoice.auto_advance = auto_advance
        if next_payment_attempt is not None:
            invoice.next_payment_attempt = next_payment_attempt
        if description is not None:
            invoice.description = description
        if metadata is not None:
            invoice.metadata = dict(metadata)
        if collection_method is not None:
            invoice.collection_method = collection_method
        if default_payment_method is not None:
            invoice.default_payment_method = default_payment_method
        if target_method == "send_invoice":
            if due_date is not None:
                invoice.due_date = due_date
            if days_until_due is not None:
                invoice.days_until_due = days_until_due
                invoice.due_date = now + days_until_due * 86400
        result = self._invoice_out(invoice)
        self._idem_store(idempotency_key, "update_invoice", self._fp(params), result)
        return result

    @tool
    def delete_draft_invoice(self, invoice_id: Optional[str] = None, idempotency_key: Optional[str] = None) -> dict:
        """Delete a draft invoice irreversibly.

        Args:
            invoice_id: Draft invoice id from create_invoice.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary confirming the deletion, or an error envelope.
        """
        params = {"invoice_id": invoice_id}
        cached = self._idem(idempotency_key, "delete_draft_invoice", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status != "draft":
            return _err("invalid_request_error", "invoice_not_deletable", "Only draft invoices can be deleted", "invoice_id")

        now = self._tick()
        self._emit("invoice.deleted", invoice, now, idempotency_key)
        for line_id in list(invoice.lines):
            self.config.invoice_line_items.pop(line_id, None)
        for payment_id in list(invoice.payments):
            self.config.invoice_payments.pop(payment_id, None)
        self.config.invoices.pop(invoice.id, None)
        result = {"id": invoice.id, "object": "invoice", "deleted": True}
        self._idem_store(idempotency_key, "delete_draft_invoice", self._fp(params), result)
        return result

    @tool
    def finalize_invoice(
        self,
        invoice_id: Optional[str] = None,
        auto_advance: Optional[bool] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Finalize a draft invoice so it becomes collectible.

        Args:
            invoice_id: Draft invoice id from create_invoice.
            auto_advance: Whether the desk should perform automatic collection after finalization.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the finalized invoice, or an error envelope.
        """
        params = {"invoice_id": invoice_id, "auto_advance": auto_advance}
        cached = self._idem(idempotency_key, "finalize_invoice", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status != "draft":
            return _err(
                "invalid_request_error",
                "invoice_not_finalizable",
                "This invoice can no longer be finalized because it is not a draft",
                "invoice_id",
            )
        if auto_advance is not None and not isinstance(auto_advance, bool):
            return _err("invalid_request_error", "parameter_invalid", "auto_advance must be a boolean", "auto_advance")
        customer = self.config.customers.get(invoice.customer)
        if customer is None:
            return _err("invalid_request_error", "resource_missing", "No such customer", "invoice_id")

        self._recompute_amounts(invoice)
        now = self._tick()
        invoice.customer_address = customer.address
        invoice.customer_email = customer.email
        invoice.customer_name = customer.name
        invoice.customer_tax_exempt = customer.tax_exempt
        self._assign_number(invoice, customer)
        if auto_advance is not None:
            invoice.auto_advance = auto_advance
        invoice.status = "open"
        invoice.status_transitions.finalized_at = now
        invoice.hosted_invoice_url = f"https://invoice.stripe.com/i/{invoice.id}"
        invoice.invoice_pdf = f"https://pay.stripe.com/invoice/{invoice.id}/pdf"
        self._emit("invoice.finalized", invoice, now, idempotency_key)
        invoice.webhooks_delivered_at = now
        if invoice.amount_remaining > 0:
            self._sync_default_payment(invoice, now)
            if invoice.auto_advance:
                invoice.next_payment_attempt = now + 3600
        else:
            self._on_invoice_paid(invoice, now)
            self._emit("invoice.paid", invoice, now, idempotency_key)
        self._refresh_delinquency(invoice.customer, now)
        result = self._invoice_out(invoice)
        self._idem_store(idempotency_key, "finalize_invoice", self._fp(params), result)
        return result

    @tool
    def send_invoice(self, invoice_id: Optional[str] = None, idempotency_key: Optional[str] = None) -> dict:
        """Email an already-finalized invoice to the customer.

        Args:
            invoice_id: Finalized invoice id from list_invoices.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the sent invoice, or an error envelope.
        """
        params = {"invoice_id": invoice_id}
        cached = self._idem(idempotency_key, "send_invoice", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status != "open" or self._open_non_default_payments(invoice):
            return _err(
                "invalid_request_error",
                "invoice_not_sendable",
                "The invoice is not finalized or has open payments",
                "invoice_id",
            )

        now = self._tick()
        if invoice.collection_method == "send_invoice" and invoice.due_date is None:
            invoice.days_until_due = 30
            invoice.due_date = now + 30 * 86400
        self._emit("invoice.sent", invoice, now, idempotency_key)
        invoice.webhooks_delivered_at = now
        result = self._invoice_out(invoice)
        self._idem_store(idempotency_key, "send_invoice", self._fp(params), result)
        return result

    @tool
    def pay_invoice(
        self,
        invoice_id: Optional[str] = None,
        payment_method: Optional[str] = None,
        amount: Optional[int] = None,
        off_session: bool = True,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Attempt collection against a finalized invoice.

        Args:
            invoice_id: Finalized invoice id from list_invoices.
            payment_method: Payment method id to charge; defaults to the invoice then customer default.
            amount: Partial amount to collect, at most amount_remaining.
            off_session: Whether the customer is not present for the attempt.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the resulting invoice and payment attempt; a decline is
            still a successful call and carries last_payment_error.
        """
        params = {
            "invoice_id": invoice_id,
            "payment_method": payment_method,
            "amount": amount,
            "off_session": off_session,
        }
        cached = self._idem(idempotency_key, "pay_invoice", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status not in ("open", "uncollectible"):
            return _err(
                "invalid_request_error",
                "invoice_not_finalized",
                "If an invoice isn't finalized, you can't collect payment",
                "invoice_id",
            )
        if invoice.amount_remaining <= 0:
            return _err("invalid_request_error", "invoice_has_no_balance", "The invoice has no remaining balance", "invoice_id")
        if not isinstance(off_session, bool):
            return _err("invalid_request_error", "parameter_invalid", "off_session must be a boolean", "off_session")
        target_amount = invoice.amount_remaining if amount is None else amount
        if not self._is_int(target_amount) or target_amount < 1 or target_amount > invoice.amount_remaining:
            return _err(
                "invalid_request_error",
                "amount_too_large",
                "The amount exceeds the invoice's amount_remaining",
                "amount",
            )
        customer = self.config.customers.get(invoice.customer)
        if customer is None:
            return _err("invalid_request_error", "resource_missing", "No such customer", "invoice_id")
        if payment_method is not None:
            method = self.config.payment_methods.get(payment_method)
            if method is None or method.customer != customer.id:
                return _err("invalid_request_error", "parameter_invalid", "The payment method is not attached to this customer", "payment_method")
        else:
            method = self._resolve_payment_method(invoice, customer)
            if method is None:
                return _err("invalid_request_error", "resource_missing", "No payment method is available for this customer", "payment_method")

        now = self._tick()
        decline = self._decline_for(method)
        attempt_id = self._new_id("pi_", "payment_attempt_counter")
        if decline is None:
            invoice.amount_paid += target_amount
            invoice.amount_remaining = max(
                invoice.total - invoice.amount_paid - invoice.pre_payment_credit_notes_amount, 0
            )
            invoice.amount_due = invoice.amount_remaining
            invoice.attempt_count += 1
            invoice.attempted = True
            invoice.next_payment_attempt = None
            attempt = PaymentAttempt(
                id=attempt_id,
                status="succeeded",
                amount=target_amount,
                amount_received=target_amount,
                customer=customer.id,
                currency=invoice.currency,
                invoice=invoice.id,
                client_secret=f"{attempt_id}_secret",
                last_payment_error=None,
                next_action=None,
                latest_charge=f"ch_{attempt_id[3:]}",
            )
            self.config.payment_attempts[attempt_id] = attempt
            if invoice.amount_remaining == 0:
                for payment in self._invoice_payment_objs(invoice):
                    if payment.status == "open" and payment.is_default:
                        payment.payment.payment_intent = attempt.id
                self._on_invoice_paid(invoice, now)
                self._emit("invoice.paid", invoice, now, idempotency_key)
            else:
                self._sync_default_payment(invoice, now)
                self._emit("invoice.updated", invoice, now, idempotency_key)
            self._refresh_delinquency(invoice.customer, now)
        else:
            decline_code, message, hard = decline
            if hard:
                method.retryable = False
            invoice.attempt_count += 1
            invoice.attempted = True
            self._schedule_next_attempt(invoice, now)
            status = "requires_payment_method"
            next_action = None
            if decline_code == "authentication_required" and not off_session:
                status = "requires_action"
                next_action = NextAction(type="use_stripe_sdk")
            attempt = PaymentAttempt(
                id=attempt_id,
                status=status,
                amount=target_amount,
                amount_received=0,
                customer=customer.id,
                currency=invoice.currency,
                invoice=invoice.id,
                client_secret=f"{attempt_id}_secret",
                last_payment_error=PaymentError(
                    code="card_declined",
                    decline_code=decline_code,
                    message=message,
                    advice_code=None,
                ),
                next_action=next_action,
                latest_charge=None,
            )
            self.config.payment_attempts[attempt_id] = attempt
            self._emit("invoice.payment_failed", invoice, now, idempotency_key)
            self._refresh_delinquency(invoice.customer, now)
        invoice.webhooks_delivered_at = now
        result = {"invoice": self._invoice_out(invoice), "payment_attempt": attempt.model_dump()}
        self._idem_store(idempotency_key, "pay_invoice", self._fp(params), result)
        return result

    @tool
    def mark_invoice_paid_out_of_band(
        self,
        invoice_id: Optional[str] = None,
        paid_out_of_band: bool = True,
        amount_paid: Optional[int] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Close an invoice the customer paid outside the platform.

        Args:
            invoice_id: Invoice id from list_invoices.
            paid_out_of_band: Marks the invoice paid outside the platform.
            amount_paid: Amount actually received; below the remaining balance only when recording a partial payment.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the updated invoice, or an error envelope.
        """
        params = {"invoice_id": invoice_id, "paid_out_of_band": paid_out_of_band, "amount_paid": amount_paid}
        cached = self._idem(idempotency_key, "mark_invoice_paid_out_of_band", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if paid_out_of_band is not True:
            return _err(
                "invalid_request_error",
                "parameter_invalid",
                "paid_out_of_band must be true; use pay_invoice for platform payments",
                "paid_out_of_band",
            )
        if invoice.status not in ("open", "uncollectible") or self._open_non_default_payments(invoice):
            return _err(
                "invalid_request_error",
                "invoice_not_payable",
                "The invoice has open payments or is not open or uncollectible",
                "invoice_id",
            )
        received = invoice.amount_remaining if amount_paid is None else amount_paid
        if not self._is_int(received) or received < 1 or received > invoice.amount_remaining:
            return _err(
                "invalid_request_error",
                "parameter_invalid",
                "amount_paid must be between 1 and the invoice's amount_remaining",
                "amount_paid",
            )

        now = self._tick()
        invoice.amount_paid += received
        invoice.amount_remaining = max(
            invoice.total - invoice.amount_paid - invoice.pre_payment_credit_notes_amount, 0
        )
        invoice.amount_due = invoice.amount_remaining
        if invoice.amount_remaining == 0:
            self._cancel_open_payments(invoice, now)
            self._on_invoice_paid(invoice, now)
            self._emit("invoice.paid", invoice, now, idempotency_key)
        else:
            self._sync_default_payment(invoice, now)
            self._emit("invoice.updated", invoice, now, idempotency_key)
        self._refresh_delinquency(invoice.customer, now)
        invoice.webhooks_delivered_at = now
        result = self._invoice_out(invoice)
        self._idem_store(idempotency_key, "mark_invoice_paid_out_of_band", self._fp(params), result)
        return result

    @tool
    def void_invoice(self, invoice_id: Optional[str] = None, idempotency_key: Optional[str] = None) -> dict:
        """Void an unpaid receivable while keeping the paper trail.

        Args:
            invoice_id: Invoice id from list_invoices.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the voided invoice, or an error envelope.
        """
        params = {"invoice_id": invoice_id}
        cached = self._idem(idempotency_key, "void_invoice", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status not in ("open", "uncollectible"):
            return _err(
                "invalid_request_error",
                "invoice_not_voidable",
                "The invoice could not be voided due to its current status",
                "invoice_id",
            )
        if self._open_non_default_payments(invoice) or self._paid_non_default_payments(invoice):
            return _err(
                "invalid_request_error",
                "invoice_not_voidable",
                "The invoice could not be voided due to its current status",
                "invoice_id",
            )

        now = self._tick()
        self._cancel_open_payments(invoice, now)
        invoice.status = "void"
        invoice.status_transitions.voided_at = now
        invoice.amount_due = 0
        invoice.amount_remaining = 0
        invoice.next_payment_attempt = None
        invoice.auto_advance = False
        self._emit("invoice.voided", invoice, now, idempotency_key)
        invoice.webhooks_delivered_at = now
        self._refresh_delinquency(invoice.customer, now)
        result = self._invoice_out(invoice)
        self._idem_store(idempotency_key, "void_invoice", self._fp(params), result)
        return result

    @tool
    def mark_invoice_uncollectible(self, invoice_id: Optional[str] = None, idempotency_key: Optional[str] = None) -> dict:
        """Write off likely bad debt.

        Args:
            invoice_id: Open invoice id from list_invoices.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the uncollectible invoice, or an error envelope.
        """
        params = {"invoice_id": invoice_id}
        cached = self._idem(idempotency_key, "mark_invoice_uncollectible", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status != "open":
            return _err(
                "invalid_request_error",
                "invoice_not_uncollectible",
                "When an invoice has open payments, you can't mark it uncollectible",
                "invoice_id",
            )
        if self._open_non_default_payments(invoice):
            return _err(
                "invalid_request_error",
                "invoice_not_uncollectible",
                "When an invoice has open payments, you can't mark it uncollectible",
                "invoice_id",
            )

        now = self._tick()
        self._cancel_open_payments(invoice, now)
        invoice.status = "uncollectible"
        invoice.status_transitions.marked_uncollectible_at = now
        invoice.next_payment_attempt = None
        invoice.auto_advance = False
        self._emit("invoice.marked_uncollectible", invoice, now, idempotency_key)
        invoice.webhooks_delivered_at = now
        self._refresh_delinquency(invoice.customer, now)
        result = self._invoice_out(invoice)
        self._idem_store(idempotency_key, "mark_invoice_uncollectible", self._fp(params), result)
        return result

    # ==================================================================== #
    # Tools: payment application
    # ==================================================================== #

    @tool
    def list_invoice_payments(
        self,
        invoice_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 10,
    ) -> dict:
        """List the invoice payments credited to an invoice.

        Args:
            invoice_id: Invoice id from list_invoices.
            status: open, paid or canceled.
            limit: Maximum number of objects to return.

        Returns:
            Dictionary with the paginated list of invoice payments, or an error envelope.
        """
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if not self._is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_request_error", "parameter_invalid", "Invalid limit", "limit")
        if status is not None and status not in _KNOWN_INVOICE_PAYMENT_STATUSES:
            return _err("invalid_request_error", "parameter_invalid", "Invalid status", "status")
        data = [
            payment.model_dump()
            for payment in self._invoice_payment_objs(invoice)
            if status is None or payment.status == status
        ]
        has_more = len(data) > limit
        return {"object": "list", "url": "/v1/invoice_payments", "has_more": has_more, "data": data[:limit]}

    @tool
    def attach_payment_to_invoice(
        self,
        invoice_id: Optional[str] = None,
        payment_intent_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Apply an already-received payment to an open invoice.

        Args:
            invoice_id: Open invoice id from list_invoices.
            payment_intent_id: Payment intent id from list_customer_payments.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the created invoice payment, or an error envelope.
        """
        params = {"invoice_id": invoice_id, "payment_intent_id": payment_intent_id}
        cached = self._idem(idempotency_key, "attach_payment_to_invoice", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status not in ("open", "uncollectible"):
            return _err("invalid_request_error", "invoice_not_payable", "The invoice is not open", "invoice_id")
        attempt = self.config.payment_attempts.get(payment_intent_id) if isinstance(payment_intent_id, str) else None
        if attempt is None:
            return _err("invalid_request_error", "resource_missing", "No such payment intent", "payment_intent_id")
        if attempt.invoice is not None:
            return _err("invalid_request_error", "payment_already_applied", "This payment is already applied to an invoice", "payment_intent_id")
        if attempt.status != "succeeded":
            return _err("invalid_request_error", "payment_not_succeeded", "The payment has not succeeded", "payment_intent_id")
        if attempt.customer != invoice.customer:
            return _err("invalid_request_error", "customer_mismatch", "The payment belongs to a different customer", "payment_intent_id")
        if attempt.currency != invoice.currency:
            return _err("invalid_request_error", "currency_mismatch", "The payment currency differs from the invoice currency", "payment_intent_id")
        if attempt.amount > invoice.amount_remaining:
            return _err(
                "invalid_request_error",
                "payment_amount_too_large",
                "The payment amount exceeds the invoice's amount_remaining",
                "payment_intent_id",
            )

        now = self._tick()
        payment_id = self._new_id("inpay_", "invoice_payment_counter")
        payment = InvoicePayment(
            id=payment_id,
            invoice=invoice.id,
            amount_requested=attempt.amount,
            amount_paid=attempt.amount,
            created=now,
            currency=invoice.currency,
            is_default=False,
            payment=PaymentReference(payment_intent=attempt.id),
            status="paid",
            status_transitions=PaymentStatusTransitions(canceled_at=None, paid_at=now),
        )
        self.config.invoice_payments[payment_id] = payment
        invoice.payments.append(payment_id)
        attempt.invoice = invoice.id
        invoice.amount_paid += attempt.amount
        invoice.amount_remaining = max(
            invoice.total - invoice.amount_paid - invoice.pre_payment_credit_notes_amount, 0
        )
        invoice.amount_due = invoice.amount_remaining
        if invoice.amount_remaining == 0:
            self._on_invoice_paid(invoice, now)
            self._emit("invoice.paid", invoice, now, idempotency_key)
        else:
            self._sync_default_payment(invoice, now)
            self._emit("invoice.updated", invoice, now, idempotency_key)
        self._refresh_delinquency(invoice.customer, now)
        invoice.webhooks_delivered_at = now
        result = payment.model_dump()
        self._idem_store(idempotency_key, "attach_payment_to_invoice", self._fp(params), result)
        return result

    @tool
    def detach_payment_from_invoice(
        self,
        invoice_id: Optional[str] = None,
        invoice_payment_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Unapply a payment to reopen an invoice.

        Args:
            invoice_id: Invoice id from list_invoices.
            invoice_payment_id: Invoice payment id from list_invoice_payments.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the reopened invoice, or an error envelope.
        """
        params = {"invoice_id": invoice_id, "invoice_payment_id": invoice_payment_id}
        cached = self._idem(idempotency_key, "detach_payment_from_invoice", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        payment = self.config.invoice_payments.get(invoice_payment_id) if isinstance(invoice_payment_id, str) else None
        if payment is None or payment.invoice != invoice.id:
            return _err("invalid_request_error", "resource_missing", "No such invoice payment", "invoice_payment_id")
        if invoice.collection_method != "send_invoice":
            return _err(
                "invalid_request_error",
                "invoice_not_detachable",
                "Payments can only be unapplied from invoices with collection_method=send_invoice",
                "invoice_id",
            )
        if payment.status == "canceled":
            return _err("invalid_request_error", "payment_already_detached", "This invoice payment is already detached", "invoice_payment_id")

        now = self._tick()
        released = payment.amount_paid or 0
        payment.status = "canceled"
        payment.status_transitions.canceled_at = now
        if payment.payment.payment_intent is not None:
            attempt = self.config.payment_attempts.get(payment.payment.payment_intent)
            if attempt is not None:
                attempt.invoice = None
        invoice.amount_paid = max(invoice.amount_paid - released, 0)
        invoice.amount_remaining = max(
            invoice.total - invoice.amount_paid - invoice.pre_payment_credit_notes_amount, 0
        )
        invoice.amount_due = invoice.amount_remaining
        invoice.status = "open"
        invoice.status_transitions.paid_at = None
        invoice.auto_advance = False
        invoice.next_payment_attempt = None
        self._sync_default_payment(invoice, now)
        self._emit("invoice_payment.detached", payment, now, idempotency_key)
        invoice.webhooks_delivered_at = now
        self._refresh_delinquency(invoice.customer, now)
        result = self._invoice_out(invoice)
        self._idem_store(idempotency_key, "detach_payment_from_invoice", self._fp(params), result)
        return result

    # ==================================================================== #
    # Tools: credit notes
    # ==================================================================== #

    def _parse_credit_lines(self, invoice: Invoice, lines):
        """Validate credit note lines, returning (records, total, error)."""
        if not isinstance(lines, list) or not lines:
            return None, 0, _err("invalid_request_error", "parameter_invalid", "lines must be a non-empty list", "lines")
        records: List[dict] = []
        total = 0
        for raw in lines:
            if not isinstance(raw, dict):
                return None, 0, _err("invalid_request_error", "parameter_invalid", "each credit note line must be a map", "lines")
            unknown = [k for k in raw if k not in ("invoice_line_item", "amount", "quantity", "description")]
            if unknown:
                return None, 0, _err("invalid_request_error", "parameter_invalid", f"unknown credit note line field: {unknown[0]}", "lines")
            ili_id = raw.get("invoice_line_item")
            amount = raw.get("amount")
            quantity = raw.get("quantity")
            description = raw.get("description")
            if quantity is not None and (not self._is_int(quantity) or quantity < 1):
                return None, 0, _err("invalid_request_error", "parameter_invalid", "quantity must be an integer of at least 1", "lines")
            if description is not None and not isinstance(description, str):
                return None, 0, _err("invalid_request_error", "parameter_invalid", "description must be a string", "lines")
            if ili_id is not None:
                if not isinstance(ili_id, str):
                    return None, 0, _err("invalid_request_error", "parameter_invalid", "invoice_line_item must be a string", "lines")
                line = self.config.invoice_line_items.get(ili_id)
                if line is None or line.invoice != invoice.id:
                    return None, 0, _err("invalid_request_error", "parameter_invalid", "The invoice line item does not belong to this invoice", "lines")
                unit = line.amount // (line.quantity if line.quantity else 1)
                if amount is None:
                    units = quantity if quantity is not None else (line.quantity or 1)
                    amount = unit * units
                if not self._is_int(amount) or amount < 1:
                    return None, 0, _err("invalid_request_error", "parameter_invalid", "each credit note line needs a positive amount", "lines")
                records.append(
                    {
                        "amount": amount,
                        "description": description if description is not None else line.description,
                        "invoice_line_item": line.id,
                        "quantity": quantity if quantity is not None else (line.quantity or 1),
                        "type": "invoice_line_item",
                        "unit_amount": unit,
                    }
                )
            else:
                if not self._is_int(amount) or amount < 1:
                    return None, 0, _err("invalid_request_error", "parameter_invalid", "a custom credit note line needs a positive amount", "lines")
                records.append(
                    {
                        "amount": amount,
                        "description": description,
                        "invoice_line_item": None,
                        "quantity": quantity if quantity is not None else 1,
                        "type": "custom_line_item",
                        "unit_amount": amount,
                    }
                )
            total += records[-1]["amount"]
        return records, total, None

    def _creditable_error(self, invoice: Invoice, records: List[dict], total: int, param: str):
        """Refuse a credit that exceeds what may still be credited."""
        issued = [
            note for note in self.config.credit_notes.values()
            if note.invoice == invoice.id and note.status == "issued"
        ]
        already = sum(note.total for note in issued)
        if total + already > invoice.total:
            return _err(
                "invalid_request_error",
                "invoice_not_creditable",
                "The credit amount exceeds the creditable amount of the invoice",
                param,
            )
        for record in records:
            ili_id = record["invoice_line_item"]
            if ili_id is None:
                continue
            line = self.config.invoice_line_items.get(ili_id)
            if line is None:
                continue
            credited = 0
            for note in issued:
                for line_id in note.lines:
                    cnli = self.config.credit_note_line_items.get(line_id)
                    if cnli is not None and cnli.invoice_line_item == ili_id:
                        credited += cnli.amount
            if credited + record["amount"] > line.amount:
                return _err(
                    "invalid_request_error",
                    "invoice_not_creditable",
                    "The credit amount exceeds the creditable amount of the invoice line item",
                    "lines",
                )
        return None

    def _split_credit(self, invoice: Invoice, total: int) -> tuple:
        """Split a credit into a balance reduction and a post-payment excess."""
        pre = min(total, max(invoice.amount_remaining, 0))
        return pre, total - pre

    @tool
    def preview_credit_note(
        self,
        invoice_id: Optional[str] = None,
        lines: Optional[List[Dict[str, Union[str, int]]]] = None,
        amount: Optional[int] = None,
    ) -> dict:
        """Preview how a credit note would split without persisting anything.

        Args:
            invoice_id: Finalized invoice id from list_invoices.
            lines: Lines to credit, each {invoice_line_item, amount, quantity}.
            amount: Whole-invoice credit amount; alternative to lines.

        Returns:
            Dictionary with the previewed credit note, or an error envelope.
        """
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status not in ("open", "paid", "uncollectible"):
            return _err("invalid_request_error", "invoice_not_creditable", "The invoice is not in a creditable state", "invoice_id")
        if lines is not None and amount is not None:
            return _err("invalid_request_error", "parameter_invalid", "Provide either lines or amount, not both", "amount")
        if lines is None and amount is None:
            return _err("invalid_request_error", "parameter_invalid", "You must provide either lines or amount", "amount")
        if lines is not None:
            records, total, error = self._parse_credit_lines(invoice, lines)
            if error is not None:
                return error
        else:
            if not self._is_int(amount) or amount < 1:
                return _err("invalid_request_error", "parameter_invalid", "amount must be a positive integer", "amount")
            records, total = [], amount
        error = self._creditable_error(invoice, records, total, "amount")
        if error is not None:
            return error
        pre, post = self._split_credit(invoice, total)
        if pre == 0:
            note_type = "post_payment"
        elif post == 0:
            note_type = "pre_payment"
        else:
            note_type = "mixed"
        return {
            "object": "credit_note",
            "invoice": invoice.id,
            "customer": invoice.customer,
            "currency": invoice.currency,
            "amount": total,
            "subtotal": total,
            "total": total,
            "pre_payment_amount": pre,
            "post_payment_amount": post,
            "out_of_band_amount": None,
            "type": note_type,
            "reason": None,
            "lines": {
                "object": "list",
                "has_more": False,
                "url": "/v1/credit_notes/preview/lines",
                "data": [
                    {
                        "object": "credit_note_line_item",
                        "amount": record["amount"],
                        "description": record["description"],
                        "invoice_line_item": record["invoice_line_item"],
                        "quantity": record["quantity"],
                        "type": record["type"],
                        "unit_amount": record["unit_amount"],
                        "unit_amount_decimal": str(record["unit_amount"]),
                    }
                    for record in records
                ],
            },
        }

    @tool
    def create_credit_note(
        self,
        invoice_id: Optional[str] = None,
        lines: Optional[List[Dict[str, Union[str, int]]]] = None,
        amount: Optional[int] = None,
        reason: Optional[str] = None,
        memo: Optional[str] = None,
        refund_amount: Optional[int] = None,
        credit_amount: Optional[int] = None,
        out_of_band_amount: Optional[int] = None,
        refunds: Optional[List[str]] = None,
        effective_at: Optional[int] = None,
        metadata: Optional[Dict[str, str]] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Issue a credit note against a finalized invoice.

        Args:
            invoice_id: Finalized invoice id from list_invoices.
            lines: Lines to credit, each {invoice_line_item, amount, quantity}; alternative to amount.
            amount: Whole-invoice credit amount; alternative to lines.
            reason: duplicate, fraudulent, order_change or product_unsatisfactory.
            memo: Customer-facing text on the credit note PDF.
            refund_amount: Amount refunded against the invoice's most recent payment.
            credit_amount: Amount credited to the customer balance.
            out_of_band_amount: Amount credited outside the platform.
            refunds: Separately created refunds to link to this credit note.
            effective_at: Effective date of the credit.
            metadata: Key-value pairs.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the created credit note, or an error envelope.
        """
        params = {
            "invoice_id": invoice_id,
            "lines": lines,
            "amount": amount,
            "reason": reason,
            "memo": memo,
            "refund_amount": refund_amount,
            "credit_amount": credit_amount,
            "out_of_band_amount": out_of_band_amount,
            "refunds": refunds,
            "effective_at": effective_at,
            "metadata": metadata,
        }
        cached = self._idem(idempotency_key, "create_credit_note", self._fp(params))
        if cached is not None:
            return cached
        invoice = self.config.invoices.get(invoice_id) if isinstance(invoice_id, str) else None
        if invoice is None:
            return _err("invalid_request_error", "resource_missing", "No such invoice", "invoice_id")
        if invoice.status not in ("open", "paid", "uncollectible"):
            return _err("invalid_request_error", "invoice_not_creditable", "The invoice is not in a creditable state", "invoice_id")
        if reason is not None and reason not in _KNOWN_CREDIT_NOTE_REASONS:
            return _err("invalid_request_error", "parameter_invalid", "Invalid reason", "reason")
        if memo is not None and not isinstance(memo, str):
            return _err("invalid_request_error", "parameter_invalid", "memo must be a string", "memo")
        if effective_at is not None and not self._is_int(effective_at):
            return _err("invalid_request_error", "parameter_invalid", "effective_at must be a unix timestamp", "effective_at")
        if refunds is not None and (not isinstance(refunds, list) or any(not isinstance(r, str) for r in refunds)):
            return _err("invalid_request_error", "parameter_invalid", "refunds must be a list of refund ids", "refunds")
        metadata_error = self._check_metadata(metadata)
        if metadata_error is not None:
            return metadata_error
        if lines is not None and amount is not None:
            return _err("invalid_request_error", "parameter_invalid", "Provide either lines or amount, not both", "amount")
        if lines is None and amount is None:
            return _err("invalid_request_error", "parameter_invalid", "You must provide either lines or amount", "amount")
        allocations = {}
        for name, value in (
            ("refund_amount", refund_amount),
            ("credit_amount", credit_amount),
            ("out_of_band_amount", out_of_band_amount),
        ):
            if value is None:
                allocations[name] = 0
            elif not self._is_int(value) or value < 0:
                return _err("invalid_request_error", "parameter_invalid", f"{name} must be a non-negative integer", name)
            else:
                allocations[name] = value
        if lines is not None:
            records, total, error = self._parse_credit_lines(invoice, lines)
            if error is not None:
                return error
        else:
            if not self._is_int(amount) or amount < 1:
                return _err("invalid_request_error", "parameter_invalid", "amount must be a positive integer", "amount")
            records, total = [], amount
        error = self._creditable_error(invoice, records, total, "amount")
        if error is not None:
            return error
        pre, post = self._split_credit(invoice, total)
        allocated = allocations["refund_amount"] + allocations["credit_amount"] + allocations["out_of_band_amount"]
        if allocated != post:
            return _err(
                "invalid_request_error",
                "credit_note_allocation_error",
                "refund_amount + credit_amount + out_of_band_amount must equal post_payment_amount",
                "refund_amount",
            )
        refund_target = None
        if allocations["refund_amount"] > 0:
            paid_payments = [
                p for p in self._invoice_payment_objs(invoice) if p.status == "paid"
            ]
            paid_payments.sort(key=lambda p: (p.created, p.id))
            if not paid_payments:
                return _err("invalid_request_error", "no_refundable_payment", "The invoice has no payment to refund", "refund_amount")
            refund_target = paid_payments[-1]
            already_refunded = sum(
                note.refund_amount
                for note in self.config.credit_notes.values()
                if note.invoice == invoice.id and note.status == "issued"
            )
            capacity = (refund_target.amount_paid or 0) - already_refunded
            if allocations["refund_amount"] > capacity:
                return _err(
                    "invalid_request_error",
                    "refund_amount_too_large",
                    "The refund amount exceeds the refundable amount of the most recent payment",
                    "refund_amount",
                )

        now = self._tick()
        credit_note_id = self._new_id("cn_", "credit_note_counter")
        suffix = credit_note_id[3:]
        sequence = 1 + len([n for n in self.config.credit_notes.values() if n.invoice == invoice.id])
        refund_entries: List[CreditNoteRefund] = [
            CreditNoteRefund(id=refund_id, amount=0) for refund_id in (refunds or [])
        ]
        if allocations["refund_amount"] > 0:
            refund_entries.append(CreditNoteRefund(id=f"re_{suffix}", amount=allocations["refund_amount"]))
        if pre == 0:
            note_type = "post_payment"
        elif post == 0:
            note_type = "pre_payment"
        else:
            note_type = "mixed"
        note = CreditNote(
            id=credit_note_id,
            invoice=invoice.id,
            customer=invoice.customer,
            currency=invoice.currency,
            created=now,
            amount=total,
            subtotal=total,
            total=total,
            amount_shipping=0,
            pre_payment_amount=pre,
            post_payment_amount=post,
            out_of_band_amount=allocations["out_of_band_amount"] if allocations["out_of_band_amount"] > 0 else None,
            refund_amount=allocations["refund_amount"],
            credit_amount=allocations["credit_amount"],
            customer_balance_transaction=f"cbt_{suffix}" if allocations["credit_amount"] > 0 else None,
            refunds=refund_entries,
            memo=memo,
            metadata=dict(metadata or {}),
            number=f"{invoice.number or invoice.id}-CN-{sequence:02d}",
            pdf=f"https://pay.stripe.com/credit_notes/{credit_note_id}/pdf",
            reason=reason,
            status="issued",
            type=note_type,
            effective_at=effective_at if effective_at is not None else now,
        )
        for record in records:
            line_id = self._new_id("cnli_", "credit_note_line_counter")
            self.config.credit_note_line_items[line_id] = CreditNoteLineItem(
                id=line_id,
                amount=record["amount"],
                description=record["description"],
                invoice_line_item=record["invoice_line_item"],
                quantity=record["quantity"],
                type=record["type"],
                unit_amount=record["unit_amount"],
                unit_amount_decimal=str(record["unit_amount"]),
            )
            note.lines.append(line_id)
        self.config.credit_notes[credit_note_id] = note

        customer = self.config.customers.get(invoice.customer)
        if allocations["credit_amount"] > 0 and customer is not None:
            customer.balance -= allocations["credit_amount"]
            customer.invoice_credit_balance[invoice.currency] = (
                customer.invoice_credit_balance.get(invoice.currency, 0) + allocations["credit_amount"]
            )
        invoice.pre_payment_credit_notes_amount += pre
        invoice.post_payment_credit_notes_amount += post
        invoice.amount_remaining = max(
            invoice.total - invoice.amount_paid - invoice.pre_payment_credit_notes_amount, 0
        )
        invoice.amount_due = invoice.amount_remaining
        self._emit("credit_note.created", note, now, idempotency_key)
        if invoice.status == "open" and invoice.amount_remaining == 0:
            self._on_invoice_paid(invoice, now)
            self._emit("invoice.paid", invoice, now, idempotency_key)
        else:
            self._sync_default_payment(invoice, now)
        invoice.webhooks_delivered_at = now
        self._refresh_delinquency(invoice.customer, now)
        result = self._credit_note_out(note)
        self._idem_store(idempotency_key, "create_credit_note", self._fp(params), result)
        return result

    @tool
    def void_credit_note(self, credit_note_id: Optional[str] = None, idempotency_key: Optional[str] = None) -> dict:
        """Void a mistaken credit note; voiding is irreversible.

        Args:
            credit_note_id: Credit note id from create_credit_note or list_credit_notes.
            idempotency_key: Optional idempotency key of at most 255 characters.

        Returns:
            Dictionary with the voided credit note, or an error envelope.
        """
        params = {"credit_note_id": credit_note_id}
        cached = self._idem(idempotency_key, "void_credit_note", self._fp(params))
        if cached is not None:
            return cached
        note = self.config.credit_notes.get(credit_note_id) if isinstance(credit_note_id, str) else None
        if note is None:
            return _err("invalid_request_error", "resource_missing", "No such credit note", "credit_note_id")
        if note.status != "issued":
            return _err("invalid_request_error", "credit_note_already_void", "This credit note is already void", "credit_note_id")
        if note.refund_amount > 0:
            return _err(
                "invalid_request_error",
                "credit_note_not_voidable",
                "A credit note with a refund applied cannot be voided",
                "credit_note_id",
            )

        now = self._tick()
        note.status = "void"
        note.voided_at = now
        invoice = self.config.invoices.get(note.invoice)
        if invoice is not None:
            invoice.pre_payment_credit_notes_amount = max(
                invoice.pre_payment_credit_notes_amount - note.pre_payment_amount, 0
            )
            invoice.post_payment_credit_notes_amount = max(
                invoice.post_payment_credit_notes_amount - note.post_payment_amount, 0
            )
            invoice.amount_remaining = max(
                invoice.total - invoice.amount_paid - invoice.pre_payment_credit_notes_amount, 0
            )
            invoice.amount_due = invoice.amount_remaining
            if note.credit_amount > 0:
                customer = self.config.customers.get(invoice.customer)
                if customer is not None:
                    customer.balance += note.credit_amount
                    customer.invoice_credit_balance[invoice.currency] = max(
                        customer.invoice_credit_balance.get(invoice.currency, 0) - note.credit_amount, 0
                    )
            if invoice.status == "paid" and invoice.amount_remaining > 0:
                invoice.status = "open"
                invoice.status_transitions.paid_at = None
                invoice.auto_advance = False
                self._sync_default_payment(invoice, now)
            elif invoice.status == "open":
                self._sync_default_payment(invoice, now)
            self._refresh_delinquency(invoice.customer, now)
        self._emit("credit_note.voided", note, now, idempotency_key)
        result = self._credit_note_out(note)
        self._idem_store(idempotency_key, "void_credit_note", self._fp(params), result)
        return result

    @tool
    def list_credit_notes(
        self,
        invoice_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 10,
    ) -> dict:
        """List credit notes with their nested lines.

        Args:
            invoice_id: Only return credit notes for this invoice.
            status: issued or void.
            limit: Maximum number of objects to return.

        Returns:
            Dictionary with the paginated list of credit notes, or an error envelope.
        """
        if not self._is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_request_error", "parameter_invalid", "Invalid limit", "limit")
        if status is not None and status not in _KNOWN_CREDIT_NOTE_STATUSES:
            return _err("invalid_request_error", "parameter_invalid", "Invalid status", "status")
        data = []
        for note in sorted(self.config.credit_notes.values(), key=lambda n: n.id):
            if invoice_id is not None and note.invoice != invoice_id:
                continue
            if status is not None and note.status != status:
                continue
            data.append(self._credit_note_out(note))
        has_more = len(data) > limit
        return {"object": "list", "url": "/v1/credit_notes", "has_more": has_more, "data": data[:limit]}

    # ==================================================================== #
    # Tools: event ledger and dated inventory
    # ==================================================================== #

    @staticmethod
    def _event_concerns(event: Event, invoice_id: str) -> bool:
        """True when an event's snapshot concerns the given invoice."""
        snapshot = event.data.object
        return snapshot.get("id") == invoice_id or snapshot.get("invoice") == invoice_id

    @tool
    def list_events(
        self,
        type: Optional[str] = None,
        invoice_id: Optional[str] = None,
        created: Optional[Dict[str, int]] = None,
        limit: int = 10,
    ) -> dict:
        """List webhook ledger events, newest first.

        Args:
            type: Exact event type, e.g. invoice.payment_failed.
            invoice_id: Only return events whose data.object is this invoice.
            created: {gte, lte} unix timestamps bounding the event creation time.
            limit: Maximum number of objects to return.

        Returns:
            Dictionary with the paginated list of events, or an error envelope.
        """
        if not self._is_int(limit) or limit < 1 or limit > 100:
            return _err("invalid_request_error", "parameter_invalid", "Invalid limit", "limit")
        if type is not None and type not in _KNOWN_EVENT_TYPES:
            return _err("invalid_request_error", "parameter_invalid", "Unknown event type", "type")
        bounds, error = self._range_filter(created, "created") if created is not None else (None, None)
        if error is not None:
            return error
        events = sorted(self.config.events.values(), key=lambda e: (e.created, e.id), reverse=True)
        data = []
        for event in events:
            if type is not None and event.type != type:
                continue
            if invoice_id is not None and not self._event_concerns(event, invoice_id):
                continue
            if bounds is not None:
                if "gte" in bounds and event.created < bounds["gte"]:
                    continue
                if "lte" in bounds and event.created > bounds["lte"]:
                    continue
            data.append(event.model_dump())
        has_more = len(data) > limit
        return {"object": "list", "url": "/v1/events", "has_more": has_more, "data": data[:limit]}

    @tool
    def get_event(self, event_id: Optional[str] = None) -> dict:
        """Read a single event and its data.object snapshot.

        Args:
            event_id: Event id from list_events.

        Returns:
            Dictionary with the event object, or an error envelope.
        """
        event = self.config.events.get(event_id) if isinstance(event_id, str) else None
        if event is None:
            return _err("invalid_request_error", "resource_missing", "No such event", "event_id")
        return event.model_dump()

    def _first_attempt_ts(self, invoice: Invoice) -> Optional[int]:
        """Timestamp of the first recorded failed attempt on an invoice."""
        first = None
        for event in self.config.events.values():
            if event.type != "invoice.payment_failed":
                continue
            if event.data.object.get("id") != invoice.id:
                continue
            if first is None or event.created < first:
                first = event.created
        return first

    @tool
    def list_collection_deadlines(
        self,
        as_of: Optional[int] = None,
        window: Optional[Dict[str, int]] = None,
        customer_id: Optional[str] = None,
    ) -> dict:
        """Show the dated collection queue the desk works each day.

        Args:
            as_of: Unix timestamp the queue is computed from; defaults to the desk clock.
            window: {from, to} timestamps bounding the obligations considered; defaults to the next 14 days.
            customer_id: Only return deadlines for this customer.

        Returns:
            Dictionary with as_of and the deadline rows, or an error envelope.
        """
        if as_of is not None and not self._is_int(as_of):
            return _err("invalid_request_error", "parameter_invalid", "as_of must be a unix timestamp", "as_of")
        reference = self._now() if as_of is None else as_of
        if customer_id is not None and customer_id not in self.config.customers:
            return _err("invalid_request_error", "resource_missing", "No such customer", "customer_id")
        if window is None:
            window_from = reference
            window_to = reference + 14 * 86400
        else:
            if not isinstance(window, dict) or set(window.keys()) != {"from", "to"}:
                return _err("invalid_request_error", "parameter_invalid", "Invalid window", "window")
            if not self._is_int(window["from"]) or not self._is_int(window["to"]):
                return _err("invalid_request_error", "parameter_invalid", "Invalid window", "window")
            if window["to"] < window["from"]:
                return _err("invalid_request_error", "parameter_invalid", "Invalid window", "window")
            window_from = window["from"]
            window_to = window["to"]

        policy = self.config.account.retry_policy
        window_days = _WINDOW_DAYS.get(policy.retry_window, 14)
        rows = []
        for invoice in sorted(self.config.invoices.values(), key=lambda i: i.id):
            if invoice.status not in ("open", "uncollectible"):
                continue
            if customer_id is not None and invoice.customer != customer_id:
                continue
            candidates = []
            if invoice.status == "open" and invoice.due_date is not None:
                candidates.append((invoice.due_date, 1, "due"))
            if invoice.next_payment_attempt is not None:
                candidates.append((invoice.next_payment_attempt, 0, "retry_attempt"))
            first_attempt = self._first_attempt_ts(invoice)
            if first_attempt is not None:
                window_end = first_attempt + window_days * 86400
                if invoice.next_payment_attempt is not None:
                    candidates.append((window_end, 2, "dunning_window_end"))
                elif invoice.status == "open" and policy.on_exhaustion == "leave_open" and invoice.attempt_count > 0:
                    candidates.append((window_end, 3, "uncollectible_decision"))
            in_window = [c for c in candidates if window_from <= c[0] <= window_to]
            if not in_window:
                continue
            at, _, kind = min(in_window, key=lambda c: (c[0], c[1]))
            rows.append(
                {
                    "invoice": {
                        "id": invoice.id,
                        "object": "invoice",
                        "status": invoice.status,
                        "customer": invoice.customer,
                        "number": invoice.number,
                        "amount_remaining": invoice.amount_remaining,
                        "attempt_count": invoice.attempt_count,
                    },
                    "kind": kind,
                    "at": at,
                    "days_until": (at - reference) // 86400,
                }
            )
        rows.sort(key=lambda row: (row["at"], row["invoice"]["id"]))
        return {"as_of": reference, "deadlines": rows}


TOOL_CLASS = ReceivablesCollectionDesk
