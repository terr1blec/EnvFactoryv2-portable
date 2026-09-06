"""BurbankArtsStripePayments — a faithful test-mode reproduction of the Stripe Payments API.

The environment models the Stripe core for the Burbank Arts & Education Foundation's
donation and ticket operations: Customers own attached card PaymentMethods,
PaymentIntents carry the charge lifecycle (create -> confirm -> 3DS requires_action ->
succeed, or decline -> retry), successful charges create immutable Charges, Refunds and
Disputes move funds back, Payouts draw from a Balance that is derived from a
BalanceTransaction ledger, and every state change is mirrored in an Event log. One
deterministic dashboard advisory ties the surfaces together.

All amounts are integer cents; currency is always ``usd``; test mode only.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SEED_TIME = 1789171200  # 2026-09-12T00:00:00Z (fixed simulated clock start)
MIN_AMOUNT = 50
MAX_AMOUNT = 99_999_999
FEE_RATE = 0.029
FEE_FLAT_CENTS = 30
DISPUTE_FEE_CENTS = 1500
REFUND_ASYNC_SECONDS = 2 * 3600
PAYOUT_TRANSIT_SECONDS = 10 * 60
DISPUTE_RESOLUTION_SECONDS = 24 * 3600
DISPUTE_DUE_DAYS = 7
DESCRIPTOR_PREFIX = "BURBANK ARTS"
API_VERSION = "2025-08-27.base"

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# behavior key -> (code, decline_code, message, doc_url)
DECLINE_INFO = {
    "decline_generic": ("card_declined", "generic_decline", "Your card was declined.", "https://docs.stripe.com/declines#generic_decline"),
    "attach_refused": ("card_declined", "generic_decline", "Your card was declined.", "https://docs.stripe.com/declines#generic_decline"),
    "decline_insufficient_funds": ("card_declined", "insufficient_funds", "Your card has insufficient funds.", "https://docs.stripe.com/declines#insufficient_funds"),
    "decline_lost_card": ("card_declined", "lost_card", "Your card was declined.", "https://docs.stripe.com/declines#lost_card"),
    "decline_stolen_card": ("card_declined", "stolen_card", "Your card was declined.", "https://docs.stripe.com/declines#stolen_card"),
    "decline_expired": ("expired_card", "expired_card", "Your card has expired.", "https://docs.stripe.com/declines#expired_card"),
    "decline_incorrect_cvc": ("incorrect_cvc", "incorrect_cvc", "Your card's security code is incorrect.", "https://docs.stripe.com/declines#incorrect_cvc"),
    "decline_processing_error": ("processing_error", "processing_error", "An error occurred while processing your card. Try again in a few minutes.", "https://docs.stripe.com/declines#processing_error"),
}
DECLINE_BEHAVIORS = set(DECLINE_INFO.keys())
THREEDS_BEHAVIORS = {"3ds_success", "3ds_declined", "3ds_error"}

# normalized card number -> (behavior, brand, country, funding)
TEST_CARDS = {
    "4242424242424242": ("success", "visa", "US", "credit"),
    "4000056655665556": ("success", "visa", "US", "debit"),
    "5555555555554444": ("success", "mastercard", "US", "credit"),
    "2223003122003222": ("success", "mastercard", "US", "credit"),
    "378282246310005": ("success", "amex", "US", "credit"),
    "6011111111111117": ("success", "discover", "US", "credit"),
    "4000000000000002": ("decline_generic", "visa", "US", "credit"),
    "4000000000009995": ("decline_insufficient_funds", "visa", "US", "credit"),
    "4000000000009987": ("decline_lost_card", "visa", "US", "credit"),
    "4000000000009979": ("decline_stolen_card", "visa", "US", "credit"),
    "4000000000000069": ("decline_expired", "visa", "US", "credit"),
    "4000000000000127": ("decline_incorrect_cvc", "visa", "US", "credit"),
    "4000000000000004": ("decline_processing_error", "visa", "US", "credit"),
    "4242424242424241": ("luhn_fail", "visa", "US", "credit"),
    "4000000000000341": ("attach_refused", "visa", "US", "credit"),
    "4000002760003184": ("3ds_success", "visa", "IE", "credit"),
    "4000002500003155": ("3ds_declined", "visa", "US", "credit"),
    "4000001840000007": ("3ds_error", "visa", "US", "credit"),
    "4000000000003220": ("3ds_success", "visa", "US", "credit"),
    "4000000000000259": ("dispute_fraudulent", "visa", "US", "credit"),
    "4000000000002685": ("dispute_product_not_received", "visa", "US", "credit"),
    "4000000000001976": ("dispute_inquiry", "visa", "US", "credit"),
    "4000000000005423": ("dispute_multiple", "visa", "US", "credit"),
    "4000000000003238": ("refund_async_success", "visa", "US", "credit"),
    "4000000000004045": ("refund_async_failure", "visa", "US", "credit"),
    "4000000000000077": ("bypass_pending", "visa", "US", "credit"),
}


def _b36(n: int) -> str:
    """Deterministic base-36 encoding of a non-negative integer."""
    if n == 0:
        return "0"
    chars = "0123456789abcdefghijklmnopqrstuvwxyz"
    out = []
    while n > 0:
        out.append(chars[n % 36])
        n //= 36
    return "".join(reversed(out))


def _luhn_valid(digits: str) -> bool:
    """Luhn checksum for a card number."""
    total = 0
    double = False
    for ch in reversed(digits):
        d = int(ch)
        if double:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        double = not double
    return total % 10 == 0


def _detect_brand(digits: str) -> str:
    if digits.startswith("4"):
        return "visa"
    if digits[:2] in ("34", "37"):
        return "amex"
    if digits[:2] in ("51", "52", "53", "54", "55"):
        return "mastercard"
    if len(digits) >= 4 and 2221 <= int(digits[:4]) <= 2720:
        return "mastercard"
    if digits.startswith(("60", "62", "64", "65")):
        return "discover"
    return "visa"


# ---------------------------------------------------------------------------
# Database schema — Pydantic v2 models
# ---------------------------------------------------------------------------


class Address(BaseModel):
    """Postal address used on a Customer or as billing/shipping address."""
    line1: Optional[str] = Field(default=None, description="Address line 1")
    line2: Optional[str] = Field(default=None, description="Address line 2")
    city: Optional[str] = Field(default=None, description="City")
    state: Optional[str] = Field(default=None, description="State / province")
    postal_code: Optional[str] = Field(default=None, description="Postal / ZIP code")
    country: Optional[str] = Field(default=None, description="Two-letter ISO country code")


class InvoiceSettings(BaseModel):
    """Customer invoice settings (always unset in this environment)."""
    custom_fields: Optional[str] = Field(default=None, description="Custom fields")
    default_payment_method: Optional[str] = Field(default=None, description="Default payment method")
    footer: Optional[str] = Field(default=None, description="Footer text")
    rendering_options: Optional[str] = Field(default=None, description="Rendering options")


class Customer(BaseModel):
    """A donor/attendee record that owns saved payment methods."""
    id: str = Field(..., description="Unique customer id, cus_ prefix")
    object: str = Field(default="customer", description="Fixed value \"customer\"")
    address: Optional[Address] = Field(default=None, description="Nullable postal address")
    balance: int = Field(default=0, ge=0, description="Customer credit/debit balance in cents")
    created: int = Field(..., ge=0, description="Unix timestamp of creation")
    currency: Optional[str] = Field(default=None, description="Lowercase ISO currency, null unless balance set")
    default_source: Optional[str] = Field(default=None, description="Legacy default source, always null")
    delinquent: bool = Field(default=False, description="Whether the customer is delinquent")
    description: Optional[str] = Field(default=None, description="Free-text description")
    email: Optional[str] = Field(default=None, description="Contact email (max 512 chars)")
    invoice_prefix: str = Field(..., description="Auto-assigned invoice prefix, e.g. 0759376C")
    invoice_settings: InvoiceSettings = Field(default_factory=InvoiceSettings, description="Invoice settings object")
    livemode: bool = Field(default=False, description="Always false (test mode)")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Free-form key/value string map")
    name: Optional[str] = Field(default=None, description="Display name (max 256 chars)")
    next_invoice_sequence: int = Field(default=1, ge=1, description="Next invoice sequence")
    phone: Optional[str] = Field(default=None, description="Phone number (max 20 chars)")
    preferred_locales: List[str] = Field(default_factory=list, description="Preferred locales")
    shipping: Optional[Dict[str, Optional[str]]] = Field(default=None, description="Nullable shipping object")
    tax_exempt: str = Field(default="none", description="Tax exemption status")
    test_clock: Optional[str] = Field(default=None, description="Test clock reference, always null")
    payment_methods: List[str] = Field(default_factory=list, description="Derived list of attached PaymentMethod ids")


class CardChecks(BaseModel):
    """Card verification checks."""
    address_line1_check: Optional[str] = Field(default=None, description="Address line 1 check result")
    address_postal_code_check: Optional[str] = Field(default=None, description="Postal code check result")
    cvc_check: Optional[str] = Field(default=None, description="CVC check result, e.g. pass")


class CardNetworks(BaseModel):
    """Card network availability."""
    available: List[str] = Field(default_factory=list, description="Available networks")
    preferred: Optional[str] = Field(default=None, description="Preferred network")


class ThreeDSecureUsage(BaseModel):
    """3DS support indicator."""
    supported: bool = Field(default=True, description="Whether the card supports 3DS")


class CardDetails(BaseModel):
    """Card sub-object of a PaymentMethod."""
    brand: str = Field(..., description="Card brand, e.g. visa")
    checks: CardChecks = Field(default_factory=CardChecks, description="Verification checks")
    country: str = Field(..., description="Two-letter ISO country code")
    exp_month: int = Field(..., ge=1, le=12, description="Expiration month")
    exp_year: int = Field(..., ge=2000, description="Expiration year")
    fingerprint: str = Field(..., description="Deterministic card fingerprint")
    funding: str = Field(default="credit", description="Funding type: credit/debit/prepaid/unknown")
    generated_from: Optional[str] = Field(default=None, description="Generated-from reference")
    last4: str = Field(..., description="Last four digits")
    networks: CardNetworks = Field(default_factory=CardNetworks, description="Network information")
    three_d_secure_usage: ThreeDSecureUsage = Field(default_factory=ThreeDSecureUsage, description="3DS usage")
    wallet: Optional[str] = Field(default=None, description="Wallet reference, null")


class BillingAddress(BaseModel):
    """Billing address nested in billing_details."""
    city: Optional[str] = Field(default=None, description="City")
    country: Optional[str] = Field(default=None, description="Two-letter ISO country code")
    line1: Optional[str] = Field(default=None, description="Address line 1")
    line2: Optional[str] = Field(default=None, description="Address line 2")
    postal_code: Optional[str] = Field(default=None, description="Postal / ZIP code")
    state: Optional[str] = Field(default=None, description="State / province")


class BillingDetails(BaseModel):
    """Billing details attached to a PaymentMethod or Charge."""
    address: BillingAddress = Field(default_factory=BillingAddress, description="Billing address")
    email: Optional[str] = Field(default=None, description="Billing email")
    name: Optional[str] = Field(default=None, description="Billing name")
    phone: Optional[str] = Field(default=None, description="Billing phone")


class PaymentMethod(BaseModel):
    """A tokenized card PaymentMethod."""
    id: str = Field(..., description="Unique payment method id, pm_ prefix")
    object: str = Field(default="payment_method", description="Fixed value \"payment_method\"")
    allow_redisplay: str = Field(default="unspecified", description="Redisplay setting")
    billing_details: BillingDetails = Field(default_factory=BillingDetails, description="Billing details")
    card: Optional[CardDetails] = Field(default=None, description="Card details (card type)")
    created: int = Field(..., ge=0, description="Unix timestamp of creation")
    customer: Optional[str] = Field(default=None, description="Customer id once attached, else null")
    livemode: bool = Field(default=False, description="Always false (test mode)")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Free-form key/value string map")
    type: str = Field(default="card", description="Payment method type (only card)")
    behavior: str = Field(default="success", description="Internal test-card behavior key (not part of the public API shape)")


class AmountDetails(BaseModel):
    """PaymentIntent amount details."""
    tip: Dict[str, int] = Field(default_factory=dict, description="Tip breakdown")


class LastPaymentError(BaseModel):
    """Last failed payment attempt error details."""
    charge: Optional[str] = Field(default=None, description="Associated charge id")
    code: str = Field(..., description="Error code")
    decline_code: Optional[str] = Field(default=None, description="Issuer decline code")
    doc_url: Optional[str] = Field(default=None, description="Documentation URL")
    message: str = Field(..., description="Human-readable message")
    param: Optional[str] = Field(default=None, description="Parameter that caused the error")
    payment_method: Optional[str] = Field(default=None, description="Payment method id")
    payment_method_type: Optional[str] = Field(default=None, description="Payment method type")
    type: str = Field(..., description="Error type, e.g. card_error")


class NextAction(BaseModel):
    """Next action required to complete a PaymentIntent."""
    type: str = Field(default="use_stripe_js", description="Action type")
    use_stripe_js: Dict[str, str] = Field(default_factory=dict, description="Stripe.js action payload")


class PaymentIntent(BaseModel):
    """The stateful payment object that tracks a charge from creation to success."""
    id: str = Field(..., description="Unique payment intent id, pi_ prefix")
    object: str = Field(default="payment_intent", description="Fixed value \"payment_intent\"")
    amount: int = Field(..., ge=0, description="Amount to collect in cents")
    amount_capturable: int = Field(default=0, ge=0, description="Amount capturable (automatic capture)")
    amount_details: AmountDetails = Field(default_factory=AmountDetails, description="Amount details")
    amount_received: int = Field(default=0, ge=0, description="Amount received in cents")
    canceled_at: Optional[int] = Field(default=None, description="Cancellation timestamp")
    cancellation_reason: Optional[str] = Field(default=None, description="Cancellation reason")
    capture_method: str = Field(default="automatic", description="Capture method")
    client_secret: str = Field(..., description="Client secret for the client-side flow")
    confirmation_method: str = Field(default="automatic", description="Confirmation method")
    created: int = Field(..., ge=0, description="Unix timestamp of creation")
    currency: str = Field(default="usd", description="Lowercase ISO currency code")
    customer: Optional[str] = Field(default=None, description="Customer id that owns the intent")
    description: Optional[str] = Field(default=None, description="Free-text description")
    last_payment_error: Optional[LastPaymentError] = Field(default=None, description="Last payment error, set on failure")
    latest_charge: Optional[str] = Field(default=None, description="Charge id after success")
    livemode: bool = Field(default=False, description="Always false (test mode)")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Free-form key/value string map")
    next_action: Optional[NextAction] = Field(default=None, description="Next action required")
    payment_method: Optional[str] = Field(default=None, description="Payment method used")
    payment_method_types: List[str] = Field(default_factory=lambda: ["card"], description="Payment method types")
    receipt_email: Optional[str] = Field(default=None, description="Receipt email")
    setup_future_usage: Optional[str] = Field(default=None, description="Setup future usage")
    statement_descriptor_suffix: Optional[str] = Field(default=None, description="Statement descriptor suffix")
    status: str = Field(default="requires_payment_method", description="Lifecycle status")


class ChargeOutcome(BaseModel):
    """Outcome of a charge attempt."""
    network_status: str = Field(default="approved", description="Network status")
    reason: Optional[str] = Field(default=None, description="Reason")
    risk_level: str = Field(default="normal", description="Risk level")
    risk_score: int = Field(default=0, ge=0, description="Risk score")
    seller_message: Optional[str] = Field(default=None, description="Seller-facing message")
    type: str = Field(default="authorized", description="Outcome type")


class PaymentMethodDetailsCard(BaseModel):
    """Card details embedded in a Charge's payment_method_details."""
    brand: str = Field(..., description="Card brand")
    country: str = Field(..., description="Two-letter ISO country code")
    exp_month: int = Field(..., ge=1, le=12, description="Expiration month")
    exp_year: int = Field(..., ge=2000, description="Expiration year")
    fingerprint: str = Field(..., description="Card fingerprint")
    funding: str = Field(..., description="Funding type")
    last4: str = Field(..., description="Last four digits")
    three_d_secure: Optional[str] = Field(default=None, description="3DS result, null")


class PaymentMethodDetails(BaseModel):
    """Payment method details embedded in a Charge."""
    card: PaymentMethodDetailsCard = Field(..., description="Card details")
    type: str = Field(default="card", description="Payment method type")


class Charge(BaseModel):
    """Immutable record of a captured payment."""
    id: str = Field(..., description="Unique charge id, ch_ prefix")
    object: str = Field(default="charge", description="Fixed value \"charge\"")
    amount: int = Field(..., ge=0, description="Charged amount in cents")
    amount_captured: int = Field(..., ge=0, description="Captured amount in cents")
    amount_refunded: int = Field(default=0, ge=0, description="Sum of refunds in cents")
    balance_transaction: str = Field(..., description="Ledger transaction id for the charge")
    billing_details: BillingDetails = Field(default_factory=BillingDetails, description="Billing details snapshot")
    captured: bool = Field(default=True, description="Whether the charge was captured")
    currency: str = Field(default="usd", description="Lowercase ISO currency code")
    customer: Optional[str] = Field(default=None, description="Customer id")
    description: Optional[str] = Field(default=None, description="Description copied from the PaymentIntent")
    disputed: bool = Field(default=False, description="Whether a dispute exists")
    failure_code: Optional[str] = Field(default=None, description="Failure code for failed charges")
    failure_message: Optional[str] = Field(default=None, description="Failure message for failed charges")
    outcome: ChargeOutcome = Field(default_factory=ChargeOutcome, description="Charge outcome")
    paid: bool = Field(default=True, description="Whether the charge was paid")
    payment_intent: str = Field(..., description="Parent PaymentIntent id")
    payment_method: str = Field(..., description="Payment method id")
    payment_method_details: PaymentMethodDetails = Field(..., description="Payment method details")
    receipt_email: Optional[str] = Field(default=None, description="Receipt email")
    receipt_number: Optional[str] = Field(default=None, description="Receipt number")
    refunded: bool = Field(default=False, description="True when fully refunded")
    status: str = Field(default="succeeded", description="Charge status")
    created: int = Field(..., ge=0, description="Unix timestamp of creation")


class RefundCardDetails(BaseModel):
    """Destination card details for a refund."""
    reference: str = Field(default="", description="Acquirer reference number")
    reference_status: str = Field(default="available", description="Reference status")
    reference_type: str = Field(default="acquirer_reference_number", description="Reference type")
    type: str = Field(default="refund", description="Reference type marker")


class DestinationDetails(BaseModel):
    """Destination details for a refund."""
    card: RefundCardDetails = Field(default_factory=RefundCardDetails, description="Card destination details")
    type: str = Field(default="card", description="Destination type")


class Refund(BaseModel):
    """A return of funds for all or part of a Charge."""
    id: str = Field(..., description="Unique refund id, re_ prefix")
    object: str = Field(default="refund", description="Fixed value \"refund\"")
    amount: int = Field(..., ge=0, description="Cents refunded")
    balance_transaction: Optional[str] = Field(default=None, description="Ledger transaction id")
    charge: Optional[str] = Field(default=None, description="Charge id that is refunded")
    created: int = Field(..., ge=0, description="Unix timestamp of creation")
    currency: str = Field(default="usd", description="Lowercase ISO currency code")
    destination_details: DestinationDetails = Field(default_factory=DestinationDetails, description="Destination details")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Free-form key/value string map")
    payment_intent: Optional[str] = Field(default=None, description="Parent PaymentIntent id")
    reason: Optional[str] = Field(default=None, description="Refund reason")
    receipt_number: Optional[str] = Field(default=None, description="Receipt number")
    status: Optional[str] = Field(default=None, description="Refund status")
    failure_reason: Optional[str] = Field(default=None, description="Failure reason when failed")
    instructions_email: Optional[str] = Field(default=None, description="Instructions email")
    pending_reason: Optional[str] = Field(default=None, description="Pending reason, always null")


class Evidence(BaseModel):
    """Response-evidence hash for a Dispute."""
    access_activity_log: Optional[str] = Field(default=None, description="Access activity log")
    billing_address: Optional[str] = Field(default=None, description="Billing address")
    cancellation_policy: Optional[str] = Field(default=None, description="Cancellation policy")
    customer_communication: Optional[str] = Field(default=None, description="Customer communication")
    customer_email_address: Optional[str] = Field(default=None, description="Customer email address")
    customer_name: Optional[str] = Field(default=None, description="Customer name")
    customer_purchase_ip: Optional[str] = Field(default=None, description="Customer purchase IP")
    customer_signature: Optional[str] = Field(default=None, description="Customer signature")
    duplicate_charge_documentation: Optional[str] = Field(default=None, description="Duplicate charge documentation")
    duplicate_charge_explanation: Optional[str] = Field(default=None, description="Duplicate charge explanation")
    duplicate_charge_id: Optional[str] = Field(default=None, description="Duplicate charge id")
    product_description: Optional[str] = Field(default=None, description="Product description")
    receipt: Optional[str] = Field(default=None, description="Receipt")
    refund_policy: Optional[str] = Field(default=None, description="Refund policy")
    refund_policy_disclosure: Optional[str] = Field(default=None, description="Refund policy disclosure")
    refund_refusal_explanation: Optional[str] = Field(default=None, description="Refund refusal explanation")
    service_date: Optional[str] = Field(default=None, description="Service date")
    service_documentation: Optional[str] = Field(default=None, description="Service documentation")
    shipping_address: Optional[str] = Field(default=None, description="Shipping address")
    shipping_carrier: Optional[str] = Field(default=None, description="Shipping carrier")
    shipping_date: Optional[str] = Field(default=None, description="Shipping date")
    shipping_documentation: Optional[str] = Field(default=None, description="Shipping documentation")
    shipping_tracking_number: Optional[str] = Field(default=None, description="Shipping tracking number")
    uncategorized_file: Optional[str] = Field(default=None, description="Uncategorized file")
    uncategorized_text: Optional[str] = Field(default=None, description="Uncategorized text")


class EvidenceDetails(BaseModel):
    """Evidence response details for a Dispute."""
    due_by: int = Field(..., ge=0, description="Unix timestamp by which evidence is due")
    has_evidence: bool = Field(default=False, description="Whether evidence has been submitted")
    past_due: bool = Field(default=False, description="Whether the response is past due")
    submission_count: int = Field(default=0, ge=0, description="Number of evidence submissions")


class Dispute(BaseModel):
    """A chargeback/inquiry against a Charge."""
    id: str = Field(..., description="Unique dispute id, du_ prefix")
    object: str = Field(default="dispute", description="Fixed value \"dispute\"")
    amount: int = Field(..., ge=0, description="Disputed amount in cents")
    balance_transactions: List[str] = Field(default_factory=list, description="Ledger transaction ids")
    charge: str = Field(..., description="Disputed Charge id")
    created: int = Field(..., ge=0, description="Unix timestamp of creation")
    currency: str = Field(default="usd", description="Lowercase ISO currency code")
    evidence: Evidence = Field(default_factory=Evidence, description="Response-evidence hash")
    evidence_details: EvidenceDetails = Field(..., description="Evidence response details")
    is_charge_refundable: bool = Field(default=True, description="Whether the charge is refundable")
    livemode: bool = Field(default=False, description="Always false (test mode)")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Free-form key/value string map")
    payment_intent: Optional[str] = Field(default=None, description="Parent PaymentIntent id")
    reason: str = Field(..., description="Dispute reason")
    status: str = Field(..., description="Dispute status")
    evidence_submitted_at: Optional[int] = Field(default=None, description="Internal: last evidence submission timestamp")
    resolution: Optional[str] = Field(default=None, description="Internal: deterministic resolution key")


class Payout(BaseModel):
    """A transfer of available balance to the account's bank."""
    id: str = Field(..., description="Unique payout id, po_ prefix")
    object: str = Field(default="payout", description="Fixed value \"payout\"")
    amount: int = Field(..., ge=0, description="Payout amount in cents")
    arrival_date: int = Field(..., ge=0, description="Unix timestamp when the payout arrives")
    automatic: bool = Field(default=False, description="Always false for manual payouts")
    balance_transaction: str = Field(..., description="Ledger transaction id")
    created: int = Field(..., ge=0, description="Unix timestamp of creation")
    currency: str = Field(default="usd", description="Lowercase ISO currency code")
    description: Optional[str] = Field(default=None, description="Free-text description")
    destination: str = Field(..., description="Bank account id, ba_ prefix")
    failure_balance_transaction: Optional[str] = Field(default=None, description="Failure ledger transaction id")
    failure_code: Optional[str] = Field(default=None, description="Failure code")
    failure_message: Optional[str] = Field(default=None, description="Failure message")
    livemode: bool = Field(default=False, description="Always false (test mode)")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Free-form key/value string map")
    method: str = Field(default="standard", description="Payout method")
    original_payout: Optional[str] = Field(default=None, description="Original payout for reversals")
    reconciliation_status: str = Field(default="not_applicable", description="Reconciliation status")
    reversed_by: Optional[str] = Field(default=None, description="Reversal reference")
    source_type: str = Field(default="card", description="Source type")
    statement_descriptor: Optional[str] = Field(default=None, description="Statement descriptor")
    status: str = Field(default="pending", description="Payout status")
    type: str = Field(default="bank_account", description="Payout type")


class BalanceTransaction(BaseModel):
    """Ledger entry for every money movement."""
    id: str = Field(..., description="Unique transaction id, txn_ prefix")
    object: str = Field(default="balance_transaction", description="Fixed value \"balance_transaction\"")
    amount: int = Field(..., description="Signed cents: positive in, negative out")
    fee: int = Field(default=0, description="Processing fee in cents (negative in the real object)")
    net: int = Field(..., description="amount + fee")
    type: str = Field(..., description="Transaction type")
    created: int = Field(..., ge=0, description="Unix timestamp")
    currency: str = Field(default="usd", description="Lowercase ISO currency code")
    description: Optional[str] = Field(default=None, description="Free-text description")
    status: str = Field(default="available", description="available | pending")
    source: str = Field(..., description="pi_, ch_, re_, du_, or po_ id that caused the movement")
    payout: Optional[str] = Field(default=None, description="Payout id when payout-related")
    settles_at: Optional[int] = Field(default=None, description="Internal: settlement time for charge/fee entries")


class EventDataObject(BaseModel):
    """Minimal changed-object payload carried by an Event."""
    id: str = Field(..., description="Resource id")
    object: str = Field(..., description="Resource object type")
    status: Optional[str] = Field(default=None, description="Resource status")


class EventData(BaseModel):
    """Event data payload."""
    object: EventDataObject = Field(..., description="The object that changed")


class RequestInfo(BaseModel):
    """Request metadata attached to an Event."""
    id: str = Field(..., description="Request id")
    idempotency_key: Optional[str] = Field(default=None, description="Idempotency key")


class Event(BaseModel):
    """Webhook-style event mirroring a state change."""
    id: str = Field(..., description="Unique event id, evt_ prefix")
    object: str = Field(default="event", description="Fixed value \"event\"")
    api_version: str = Field(default=API_VERSION, description="API version")
    created: int = Field(..., ge=0, description="Unix timestamp of the change")
    data: EventData = Field(..., description="Changed object")
    livemode: bool = Field(default=False, description="Always false (test mode)")
    pending_webhooks: int = Field(default=0, ge=0, description="Pending webhook count")
    request: Optional[RequestInfo] = Field(default=None, description="Request metadata")
    type: str = Field(..., description="Event type")


class Account(BaseModel):
    """The single platform account (Burbank Arts & Education Foundation)."""
    id: str = Field(default="acct_1BurbankArtsEd", description="Account id")
    name: str = Field(default="Burbank Arts & Education Foundation", description="Account name")
    livemode: bool = Field(default=False, description="Always false (test mode)")
    destination: str = Field(default="ba_1BurbankArtsEd", description="Default payout destination bank account")


class BurbankArtsStripePaymentsState(BaseModel):
    """Top-level scenario model holding the complete environment state."""
    current_time: int = Field(default=SEED_TIME, ge=0, description="Simulated clock, unix seconds")
    id_counter: int = Field(default=0, ge=0, description="Deterministic id sequence counter")
    account: Account = Field(default_factory=Account, description="Platform account")
    customers: Dict[str, Customer] = Field(default_factory=dict, description="Customers keyed by id")
    payment_methods: Dict[str, PaymentMethod] = Field(default_factory=dict, description="PaymentMethods keyed by id")
    payment_intents: Dict[str, PaymentIntent] = Field(default_factory=dict, description="PaymentIntents keyed by id")
    charges: Dict[str, Charge] = Field(default_factory=dict, description="Charges keyed by id")
    refunds: Dict[str, Refund] = Field(default_factory=dict, description="Refunds keyed by id")
    disputes: Dict[str, Dispute] = Field(default_factory=dict, description="Disputes keyed by id")
    payouts: Dict[str, Payout] = Field(default_factory=dict, description="Payouts keyed by id")
    balance_transactions: List[BalanceTransaction] = Field(default_factory=list, description="Ledger entries")
    events: List[Event] = Field(default_factory=list, description="Webhook-style event log")
    blocked_cards: List[str] = Field(default_factory=list, description="Fingerprints of cards blocked by fraudulent refunds")


DATABASE_SCHEMA = [
    Address,
    InvoiceSettings,
    Customer,
    CardChecks,
    CardNetworks,
    ThreeDSecureUsage,
    CardDetails,
    BillingAddress,
    BillingDetails,
    PaymentMethod,
    AmountDetails,
    LastPaymentError,
    NextAction,
    PaymentIntent,
    ChargeOutcome,
    PaymentMethodDetailsCard,
    PaymentMethodDetails,
    Charge,
    RefundCardDetails,
    DestinationDetails,
    Refund,
    Evidence,
    EvidenceDetails,
    Dispute,
    Payout,
    BalanceTransaction,
    EventDataObject,
    EventData,
    RequestInfo,
    Event,
    Account,
    BurbankArtsStripePaymentsState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------


class BurbankArtsStripePayments:
    """Faithful test-mode reproduction of the Stripe Payments API."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = BurbankArtsStripePaymentsState(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _b36(n: int) -> str:
        return _b36(n)

    @staticmethod
    def _iso(ts: int) -> str:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    @staticmethod
    def _date(ts: int) -> str:
        return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d")

    def _next_id(self, prefix: str) -> str:
        seq = self.config.id_counter
        self.config.id_counter += 1
        return f"{prefix}{seq:013d}"

    def _add_business_days(self, ts: int, n: int) -> int:
        """Add n business days (Mon-Fri) to a unix timestamp, keeping time-of-day."""
        days = ts // 86400
        rem = ts % 86400
        added = 0
        while added < n:
            days += 1
            dow = (days + 4) % 7  # 0=Sunday, 6=Saturday
            if dow != 0 and dow != 6:
                added += 1
        return days * 86400 + rem

    def _error(self, err_type: str = "invalid_request_error", code: Optional[str] = None,
               message: Optional[str] = None, param: Optional[str] = None,
               decline_code: Optional[str] = None, doc_url: str = "https://docs.stripe.com/api/errors",
               payment_intent: Optional[dict] = None) -> dict:
        err: Dict[str, object] = {"type": err_type, "code": code, "message": message}
        if param is not None:
            err["param"] = param
        if decline_code is not None:
            err["decline_code"] = decline_code
        err["doc_url"] = doc_url
        if payment_intent is not None:
            err["payment_intent"] = payment_intent
        return {"error": err}

    def _validate_metadata(self, metadata: Optional[dict]) -> Optional[dict]:
        if metadata is None:
            return None
        if not isinstance(metadata, dict) or len(metadata) > 50:
            return self._error("invalid_request_error", "invalid_request_error",
                               "Metadata can have up to 50 keys, and keys and values must be at most 500 characters each.",
                               param="metadata")
        for k, v in metadata.items():
            if not isinstance(k, str) or not isinstance(v, str) or len(k) > 500 or len(v) > 500:
                return self._error("invalid_request_error", "invalid_request_error",
                                   "Metadata can have up to 50 keys, and keys and values must be at most 500 characters each.",
                                   param="metadata")
        return None

    def _validate_email(self, email: Optional[str]) -> Optional[dict]:
        if email is None:
            return None
        if len(email) > 512 or not EMAIL_RE.match(email):
            return self._error("invalid_request_error", "parameter_missing",
                               f"Invalid email: {email}", param="email")
        return None

    def _validate_amount(self, amount) -> Optional[dict]:
        if amount is None:
            return self._error("invalid_request_error", "parameter_missing",
                               "Missing required param: amount.", param="amount")
        if isinstance(amount, float) and amount.is_integer():
            amount = int(amount)
        if not isinstance(amount, int):
            return self._error("invalid_request_error", "invalid_request_error",
                               "Amount must be an integer number of cents.", param="amount")
        if amount < MIN_AMOUNT:
            return self._error("invalid_request_error", "amount_too_small",
                               "Amount must be at least 50 cents.", param="amount")
        if amount > MAX_AMOUNT:
            return self._error("invalid_request_error", "amount_too_large",
                               "Amount must be at most 99999999 cents.", param="amount")
        return None

    def _validate_descriptor(self, suffix: Optional[str], param: str = "statement_descriptor_suffix") -> Optional[dict]:
        if suffix is None:
            return None
        if any(ch in suffix for ch in "<>'\"*"):
            return self._error("invalid_request_error", "invalid_request_error",
                               "Statement descriptor cannot contain <, >, ', \", or * characters.", param=param)
        if suffix.isdigit():
            return self._error("invalid_request_error", "invalid_request_error",
                               "Statement descriptor cannot be all digits.", param=param)
        full = f"{DESCRIPTOR_PREFIX}* {suffix}"
        if len(full) > 22:
            return self._error("invalid_request_error", "invalid_request_error",
                               "Statement descriptor is too long (must be at most 22 characters including the prefix).",
                               param=param)
        return None

    def _emit(self, event_type: str, resource, at: Optional[int] = None) -> None:
        created = at if at is not None else self.config.current_time
        seq = self.config.id_counter
        self.config.id_counter += 1
        status = getattr(resource, "status", None)
        data_obj = {"id": resource.id, "object": resource.object}
        if status:
            data_obj["status"] = status
        event = Event(
            id=f"evt_{seq:013d}",
            created=created,
            type=event_type,
            data=EventData(object=EventDataObject(**data_obj)),
            request=RequestInfo(id=f"req_{seq:013d}", idempotency_key=None),
        )
        self.config.events.append(event)

    def _last_payment_error_dict(self, e: LastPaymentError) -> dict:
        return {
            "charge": e.charge,
            "code": e.code,
            "decline_code": e.decline_code,
            "doc_url": e.doc_url,
            "message": e.message,
            "param": e.param,
            "payment_method": e.payment_method,
            "payment_method_type": e.payment_method_type,
            "type": e.type,
        }

    def _address_dict(self, addr: Optional[Address]) -> Optional[dict]:
        if addr is None:
            return None
        return {
            "line1": addr.line1,
            "line2": addr.line2,
            "city": addr.city,
            "state": addr.state,
            "postal_code": addr.postal_code,
            "country": addr.country,
        }

    def _billing_details_dict(self, bd: BillingDetails) -> dict:
        return {
            "address": {
                "city": bd.address.city,
                "country": bd.address.country,
                "line1": bd.address.line1,
                "line2": bd.address.line2,
                "postal_code": bd.address.postal_code,
                "state": bd.address.state,
            },
            "email": bd.email,
            "name": bd.name,
            "phone": bd.phone,
        }

    def _card_dict(self, card: CardDetails) -> dict:
        return {
            "brand": card.brand,
            "checks": {
                "address_line1_check": card.checks.address_line1_check,
                "address_postal_code_check": card.checks.address_postal_code_check,
                "cvc_check": card.checks.cvc_check,
            },
            "country": card.country,
            "exp_month": card.exp_month,
            "exp_year": card.exp_year,
            "fingerprint": card.fingerprint,
            "funding": card.funding,
            "generated_from": card.generated_from,
            "last4": card.last4,
            "networks": {"available": list(card.networks.available), "preferred": card.networks.preferred},
            "three_d_secure_usage": {"supported": card.three_d_secure_usage.supported},
            "wallet": card.wallet,
        }

    def _customer_dict(self, c: Customer) -> dict:
        attached = sorted(
            (pm.id for pm in self.config.payment_methods.values() if pm.customer == c.id),
            key=lambda pid: (self.config.payment_methods[pid].created, pid),
        )
        return {
            "id": c.id,
            "object": "customer",
            "address": self._address_dict(c.address),
            "balance": c.balance,
            "created": c.created,
            "currency": c.currency,
            "default_source": c.default_source,
            "delinquent": c.delinquent,
            "description": c.description,
            "email": c.email,
            "invoice_prefix": c.invoice_prefix,
            "invoice_settings": {
                "custom_fields": c.invoice_settings.custom_fields,
                "default_payment_method": c.invoice_settings.default_payment_method,
                "footer": c.invoice_settings.footer,
                "rendering_options": c.invoice_settings.rendering_options,
            },
            "livemode": c.livemode,
            "metadata": c.metadata,
            "name": c.name,
            "next_invoice_sequence": c.next_invoice_sequence,
            "phone": c.phone,
            "preferred_locales": list(c.preferred_locales),
            "shipping": c.shipping,
            "tax_exempt": c.tax_exempt,
            "test_clock": c.test_clock,
            "payment_methods": attached,
        }

    def _pm_dict(self, pm: PaymentMethod) -> dict:
        return {
            "id": pm.id,
            "object": "payment_method",
            "allow_redisplay": pm.allow_redisplay,
            "billing_details": self._billing_details_dict(pm.billing_details),
            "card": self._card_dict(pm.card) if pm.card else None,
            "created": pm.created,
            "customer": pm.customer,
            "livemode": pm.livemode,
            "metadata": pm.metadata,
            "type": pm.type,
        }

    def _charge_dict(self, ch: Charge) -> dict:
        pmd = ch.payment_method_details
        return {
            "id": ch.id,
            "object": "charge",
            "amount": ch.amount,
            "amount_captured": ch.amount_captured,
            "amount_refunded": ch.amount_refunded,
            "balance_transaction": ch.balance_transaction,
            "billing_details": self._billing_details_dict(ch.billing_details),
            "captured": ch.captured,
            "currency": ch.currency,
            "customer": ch.customer,
            "description": ch.description,
            "disputed": ch.disputed,
            "failure_code": ch.failure_code,
            "failure_message": ch.failure_message,
            "outcome": {
                "network_status": ch.outcome.network_status,
                "reason": ch.outcome.reason,
                "risk_level": ch.outcome.risk_level,
                "risk_score": ch.outcome.risk_score,
                "seller_message": ch.outcome.seller_message,
                "type": ch.outcome.type,
            },
            "paid": ch.paid,
            "payment_intent": ch.payment_intent,
            "payment_method": ch.payment_method,
            "payment_method_details": {
                "card": {
                    "brand": pmd.card.brand,
                    "country": pmd.card.country,
                    "exp_month": pmd.card.exp_month,
                    "exp_year": pmd.card.exp_year,
                    "fingerprint": pmd.card.fingerprint,
                    "funding": pmd.card.funding,
                    "last4": pmd.card.last4,
                    "three_d_secure": pmd.card.three_d_secure,
                },
                "type": pmd.type,
            },
            "receipt_email": ch.receipt_email,
            "receipt_number": ch.receipt_number,
            "refunded": ch.refunded,
            "status": ch.status,
            "created": ch.created,
        }

    def _pi_dict(self, pi: PaymentIntent, include_charges: bool = True) -> dict:
        d = {
            "id": pi.id,
            "object": "payment_intent",
            "amount": pi.amount,
            "amount_capturable": pi.amount_capturable,
            "amount_details": {"tip": dict(pi.amount_details.tip)},
            "amount_received": pi.amount_received,
            "canceled_at": pi.canceled_at,
            "cancellation_reason": pi.cancellation_reason,
            "capture_method": pi.capture_method,
            "client_secret": pi.client_secret,
            "confirmation_method": pi.confirmation_method,
            "created": pi.created,
            "currency": pi.currency,
            "customer": pi.customer,
            "description": pi.description,
            "last_payment_error": self._last_payment_error_dict(pi.last_payment_error) if pi.last_payment_error else None,
            "latest_charge": pi.latest_charge,
            "livemode": pi.livemode,
            "metadata": pi.metadata,
            "next_action": {"type": pi.next_action.type, "use_stripe_js": dict(pi.next_action.use_stripe_js)} if pi.next_action else None,
            "payment_method": pi.payment_method,
            "payment_method_types": list(pi.payment_method_types),
            "receipt_email": pi.receipt_email,
            "setup_future_usage": pi.setup_future_usage,
            "statement_descriptor_suffix": pi.statement_descriptor_suffix,
            "status": pi.status,
        }
        if include_charges and pi.status == "succeeded" and pi.latest_charge and pi.latest_charge in self.config.charges:
            d["charges"] = {
                "object": "list",
                "data": [self._charge_dict(self.config.charges[pi.latest_charge])],
                "has_more": False,
                "url": f"/v1/charges?payment_intent={pi.id}",
            }
        return d

    def _refund_dict(self, r: Refund) -> dict:
        return {
            "id": r.id,
            "object": "refund",
            "amount": r.amount,
            "balance_transaction": r.balance_transaction,
            "charge": r.charge,
            "created": r.created,
            "currency": r.currency,
            "destination_details": {
                "card": {
                    "reference": r.destination_details.card.reference,
                    "reference_status": r.destination_details.card.reference_status,
                    "reference_type": r.destination_details.card.reference_type,
                    "type": r.destination_details.card.type,
                },
                "type": r.destination_details.type,
            },
            "metadata": r.metadata,
            "payment_intent": r.payment_intent,
            "reason": r.reason,
            "receipt_number": r.receipt_number,
            "status": r.status,
            "failure_reason": r.failure_reason,
            "instructions_email": r.instructions_email,
            "pending_reason": r.pending_reason,
        }

    def _dispute_dict(self, d: Dispute) -> dict:
        ev = d.evidence
        return {
            "id": d.id,
            "object": "dispute",
            "amount": d.amount,
            "balance_transactions": list(d.balance_transactions),
            "charge": d.charge,
            "created": d.created,
            "currency": d.currency,
            "evidence": {
                "access_activity_log": ev.access_activity_log,
                "billing_address": ev.billing_address,
                "cancellation_policy": ev.cancellation_policy,
                "customer_communication": ev.customer_communication,
                "customer_email_address": ev.customer_email_address,
                "customer_name": ev.customer_name,
                "customer_purchase_ip": ev.customer_purchase_ip,
                "customer_signature": ev.customer_signature,
                "duplicate_charge_documentation": ev.duplicate_charge_documentation,
                "duplicate_charge_explanation": ev.duplicate_charge_explanation,
                "duplicate_charge_id": ev.duplicate_charge_id,
                "product_description": ev.product_description,
                "receipt": ev.receipt,
                "refund_policy": ev.refund_policy,
                "refund_policy_disclosure": ev.refund_policy_disclosure,
                "refund_refusal_explanation": ev.refund_refusal_explanation,
                "service_date": ev.service_date,
                "service_documentation": ev.service_documentation,
                "shipping_address": ev.shipping_address,
                "shipping_carrier": ev.shipping_carrier,
                "shipping_date": ev.shipping_date,
                "shipping_documentation": ev.shipping_documentation,
                "shipping_tracking_number": ev.shipping_tracking_number,
                "uncategorized_file": ev.uncategorized_file,
                "uncategorized_text": ev.uncategorized_text,
            },
            "evidence_details": {
                "due_by": d.evidence_details.due_by,
                "has_evidence": d.evidence_details.has_evidence,
                "past_due": d.evidence_details.past_due,
                "submission_count": d.evidence_details.submission_count,
            },
            "is_charge_refundable": d.is_charge_refundable,
            "livemode": d.livemode,
            "metadata": d.metadata,
            "payment_intent": d.payment_intent,
            "reason": d.reason,
            "status": d.status,
        }

    def _payout_dict(self, p: Payout) -> dict:
        return {
            "id": p.id,
            "object": "payout",
            "amount": p.amount,
            "arrival_date": p.arrival_date,
            "automatic": p.automatic,
            "balance_transaction": p.balance_transaction,
            "created": p.created,
            "currency": p.currency,
            "description": p.description,
            "destination": p.destination,
            "failure_balance_transaction": p.failure_balance_transaction,
            "failure_code": p.failure_code,
            "failure_message": p.failure_message,
            "livemode": p.livemode,
            "metadata": p.metadata,
            "method": p.method,
            "original_payout": p.original_payout,
            "reconciliation_status": p.reconciliation_status,
            "reversed_by": p.reversed_by,
            "source_type": p.source_type,
            "statement_descriptor": p.statement_descriptor,
            "status": p.status,
            "type": p.type,
        }

    def _bt_dict(self, bt: BalanceTransaction) -> dict:
        status = bt.status
        if bt.settles_at is not None and self.config.current_time >= bt.settles_at:
            status = "available"
        return {
            "id": bt.id,
            "object": "balance_transaction",
            "amount": bt.amount,
            "fee": bt.fee,
            "net": bt.net,
            "type": bt.type,
            "created": bt.created,
            "currency": bt.currency,
            "description": bt.description,
            "status": status,
            "source": bt.source,
            "payout": bt.payout,
        }

    def _event_dict(self, e: Event) -> dict:
        return {
            "id": e.id,
            "object": "event",
            "api_version": e.api_version,
            "created": e.created,
            "data": {
                "object": {
                    "id": e.data.object.id,
                    "object": e.data.object.object,
                    "status": e.data.object.status,
                }
            },
            "livemode": e.livemode,
            "pending_webhooks": e.pending_webhooks,
            "request": {"id": e.request.id, "idempotency_key": e.request.idempotency_key} if e.request else None,
            "type": e.type,
        }

    def _balance_amounts(self) -> tuple:
        """Recompute available/pending funds from the ledger against the clock."""
        available = 0
        pending = 0
        txns = sorted(self.config.balance_transactions, key=lambda bt: (bt.created, bt.id))
        for bt in txns:
            if bt.type in ("charge", "fee"):
                settled = bt.settles_at is not None and self.config.current_time >= bt.settles_at
                if settled:
                    available += bt.net
                else:
                    pending += bt.net
            elif bt.type in ("refund", "dispute"):
                remaining = -bt.net
                take = min(remaining, available)
                available -= take
                remaining -= take
                pending -= remaining
            else:
                available += bt.net
        return available, pending

    def _decline(self, pi: PaymentIntent, pm: PaymentMethod, code: str, decline_code: str,
                 message: str, doc_url: str) -> None:
        """Record an issuer decline on a PaymentIntent and emit payment_failed.

        The PaymentIntent is left at requires_payment_method with last_payment_error
        set so the same intent can be retried with another payment method. Callers
        surface the decline through the PaymentIntent's new state, never as a
        rejected API call.
        """
        pi.status = "requires_payment_method"
        pi.amount_received = 0
        pi.latest_charge = None
        pi.next_action = None
        pi.last_payment_error = LastPaymentError(
            type="card_error", code=code, decline_code=decline_code, message=message,
            doc_url=doc_url, payment_method=pm.id, payment_method_type="card",
        )
        self._emit("payment_intent.payment_failed", pi)

    def _maybe_create_dispute(self, pi: PaymentIntent, pm: PaymentMethod, ch: Charge) -> None:
        behavior = pm.behavior
        reason_map = {
            "dispute_fraudulent": "fraudulent",
            "dispute_product_not_received": "product_not_received",
            "dispute_multiple": "general",
            "dispute_inquiry": "general",
        }
        if behavior not in reason_map:
            return
        now = self.config.current_time
        du_id = self._next_id("du_")
        inquiry = (behavior == "dispute_inquiry")
        due_by = now + DISPUTE_DUE_DAYS * 86400
        dispute = Dispute(
            id=du_id,
            amount=pi.amount,
            charge=ch.id,
            created=now,
            payment_intent=pi.id,
            reason=reason_map[behavior],
            status="warning_needs_response" if inquiry else "needs_response",
            evidence_details=EvidenceDetails(due_by=due_by),
        )
        self.config.disputes[du_id] = dispute
        ch.disputed = True
        self._emit("charge.dispute.created", dispute)
        if not inquiry:
            withdrawal = -(pi.amount + DISPUTE_FEE_CENTS)
            txn_id = self._next_id("txn_")
            self.config.balance_transactions.append(BalanceTransaction(
                id=txn_id, amount=withdrawal, fee=0, net=withdrawal, type="dispute",
                created=now, status="available", source=du_id,
            ))
            dispute.balance_transactions.append(txn_id)
            self._emit("charge.dispute.funds_withdrawn", dispute)

    def _succeed_pi(self, pi: PaymentIntent, pm: PaymentMethod) -> None:
        now = self.config.current_time
        fee = int(round(pi.amount * FEE_RATE + FEE_FLAT_CENTS))
        bypass = (pm.behavior == "bypass_pending")
        settles_at = now if bypass else self._add_business_days(now, 2)
        txn1_id = self._next_id("txn_")
        txn2_id = self._next_id("txn_")
        self.config.balance_transactions.append(BalanceTransaction(
            id=txn1_id, amount=pi.amount, fee=-fee, net=pi.amount - fee, type="charge",
            created=now, status="pending", source=pi.id, settles_at=settles_at,
        ))
        self.config.balance_transactions.append(BalanceTransaction(
            id=txn2_id, amount=-fee, fee=0, net=-fee, type="fee",
            created=now, status="pending", source=pi.id, settles_at=settles_at,
        ))
        ch_id = self._next_id("ch_")
        card = pm.card
        pmd = PaymentMethodDetails(card=PaymentMethodDetailsCard(
            brand=card.brand, country=card.country, exp_month=card.exp_month,
            exp_year=card.exp_year, fingerprint=card.fingerprint, funding=card.funding,
            last4=card.last4,
        ))
        ch = Charge(
            id=ch_id,
            amount=pi.amount,
            amount_captured=pi.amount,
            amount_refunded=0,
            balance_transaction=txn1_id,
            billing_details=pm.billing_details.model_copy(deep=True),
            customer=pi.customer,
            description=pi.description,
            payment_intent=pi.id,
            payment_method=pm.id,
            payment_method_details=pmd,
            receipt_email=pi.receipt_email,
            created=now,
        )
        self.config.charges[ch_id] = ch
        pi.status = "succeeded"
        pi.amount_received = pi.amount
        pi.latest_charge = ch_id
        pi.next_action = None
        pi.last_payment_error = None
        self._emit("charge.succeeded", ch)
        self._emit("payment_intent.succeeded", pi)
        self._maybe_create_dispute(pi, pm, ch)

    def _confirm_pi(self, pi_id: str, payment_method: Optional[str] = None,
                    receipt_email: Optional[str] = None, setup_future_usage: Optional[str] = None) -> Optional[dict]:
        pi = self.config.payment_intents.get(pi_id)
        if pi is None:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payment_intent: '{pi_id}'")
        if pi.status in ("succeeded", "canceled", "processing"):
            return self._error("invalid_request_error", "payment_intent_unexpected_state",
                               f"This PaymentIntent can't be confirmed because it's in a {pi.status} state.")
        if payment_method is not None:
            if payment_method not in self.config.payment_methods:
                return self._error("invalid_request_error", "resource_missing",
                                   f"No such payment_method: '{payment_method}'")
            pm = self.config.payment_methods[payment_method]
            pi.payment_method = payment_method
            if pi.customer and pm.customer != pi.customer:
                if pm.behavior == "attach_refused":
                    code, decline_code, msg, doc = DECLINE_INFO["attach_refused"]
                    self._decline(pi, pm, code, decline_code, msg, doc)
                    return None
                pm.customer = pi.customer
                self._emit("payment_method.attached", pm)
        if receipt_email is not None:
            pi.receipt_email = receipt_email
        if setup_future_usage is not None:
            pi.setup_future_usage = setup_future_usage
        if pi.payment_method is None:
            pi.last_payment_error = None
            return None
        pm = self.config.payment_methods[pi.payment_method]
        if pm.card and pm.card.fingerprint in self.config.blocked_cards:
            code, decline_code, msg, doc = DECLINE_INFO["decline_generic"]
            self._decline(pi, pm, code, decline_code, msg, doc)
            return None
        behavior = pm.behavior
        if behavior in DECLINE_BEHAVIORS:
            code, decline_code, msg, doc = DECLINE_INFO[behavior]
            self._decline(pi, pm, code, decline_code, msg, doc)
            return None
        if behavior in THREEDS_BEHAVIORS:
            pi.status = "requires_action"
            pi.amount_received = 0
            pi.latest_charge = None
            pi.last_payment_error = None
            pi.next_action = NextAction(type="use_stripe_js", use_stripe_js={})
            return None
        self._succeed_pi(pi, pm)
        return None

    # ------------------------------------------------------------------
    # Phase A — Customers & Payment Methods
    # ------------------------------------------------------------------

    @tool
    def create_customer(self, name: Optional[str] = None, email: Optional[str] = None,
                        phone: Optional[str] = None, description: Optional[str] = None,
                        address: Optional[dict] = None, metadata: Optional[dict] = None,
                        payment_method: Optional[str] = None) -> dict:
        """Create a Customer record that owns saved payment methods.

        Args:
            name: Display name (max 256 chars).
            email: Contact email (max 512 chars); invalid emails are refused.
            phone: Phone number (max 20 chars).
            description: Free text.
            address: {line1, line2, city, state, postal_code, country}.
            metadata: Key/value string map (up to 50 keys).
            payment_method: pm_ id to attach on create.

        Returns:
            The full Customer object, or a Stripe error envelope on refusal.
        """
        if name is not None and len(name) > 256:
            return self._error("invalid_request_error", "parameter_missing",
                               "Name must be at most 256 characters.", param="name")
        if phone is not None and len(phone) > 20:
            return self._error("invalid_request_error", "parameter_missing",
                               "Phone must be at most 20 characters.", param="phone")
        email_err = self._validate_email(email)
        if email_err:
            return email_err
        meta_err = self._validate_metadata(metadata)
        if meta_err:
            return meta_err
        if payment_method is not None:
            if payment_method not in self.config.payment_methods:
                return self._error("invalid_request_error", "resource_missing",
                                   f"No such payment_method: '{payment_method}'")
            pm = self.config.payment_methods[payment_method]
            if pm.behavior == "attach_refused":
                return self._error("invalid_request_error", "resource_missing",
                                   "You can't attach cards that simulate issuer declines to a Customer object.",
                                   doc_url="https://docs.stripe.com/testing")
        seq = self.config.id_counter
        self.config.id_counter += 1
        cid = f"cus_{seq:013d}"
        invoice_prefix = f"{((seq * 2654435761) + 0x9E3779B9) & 0xFFFFFFFF:08X}"
        customer = Customer(
            id=cid,
            created=self.config.current_time,
            name=name,
            email=email,
            phone=phone,
            description=description,
            address=Address(**address) if address else None,
            metadata=metadata or {},
            invoice_prefix=invoice_prefix,
        )
        self.config.customers[cid] = customer
        self._emit("customer.created", customer)
        if payment_method is not None:
            pm = self.config.payment_methods[payment_method]
            pm.customer = cid
            self._emit("payment_method.attached", pm)
        return self._customer_dict(customer)

    @tool
    def get_customer(self, customer_id: str) -> dict:
        """Fetch a Customer by id.

        Args:
            customer_id: cus_ id to fetch.

        Returns:
            The full Customer object, or a 404 error envelope.
        """
        if customer_id not in self.config.customers:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such customer: '{customer_id}'")
        return self._customer_dict(self.config.customers[customer_id])

    @tool
    def create_payment_method(self, type: str = "card", card: Optional[dict] = None,
                              billing_details: Optional[dict] = None,
                              metadata: Optional[dict] = None) -> dict:
        """Tokenize a test card number into a PaymentMethod.

        Args:
            type: Only "card" is supported.
            card: {number, exp_month, exp_year, cvc}.
            billing_details: {name, email, phone, address}.
            metadata: Key/value string map.

        Returns:
            The full PaymentMethod object, or a Stripe error envelope.
        """
        if type != "card":
            return self._error("invalid_request_error", "invalid_request_error",
                               "Only card payment methods are supported.", param="type")
        if card is None or not isinstance(card, dict) or not card.get("number"):
            return self._error("invalid_request_error", "parameter_missing",
                               "Missing required param: card.", param="card")
        meta_err = self._validate_metadata(metadata)
        if meta_err:
            return meta_err
        digits = re.sub(r"\D", "", str(card["number"]))
        entry = TEST_CARDS.get(digits)
        # Stripe-listed test numbers are honored even when they deviate from the
        # Luhn checksum (e.g. 4000000000004045, the async-refund-failure card).
        if entry and entry[0] == "luhn_fail":
            return self._error("invalid_request_error", "incorrect_number",
                               "Your card number is incorrect.", param="card[number]",
                               doc_url="https://docs.stripe.com/errors#incorrect-number")
        if not entry and (not digits or not _luhn_valid(digits)):
            return self._error("invalid_request_error", "incorrect_number",
                               "Your card number is incorrect.", param="card[number]",
                               doc_url="https://docs.stripe.com/errors#incorrect-number")
        try:
            exp_month = int(card["exp_month"])
            exp_year = int(card["exp_year"])
        except (KeyError, TypeError, ValueError):
            return self._error("invalid_request_error", "parameter_missing",
                               "Missing required param: card[exp_month] or card[exp_year].",
                               param="card[exp_month]")
        if not (1 <= exp_month <= 12) or exp_year < 2000:
            return self._error("invalid_request_error", "invalid_request_error",
                               "Invalid card expiration date.", param="card[exp_month]")
        cvc = card.get("cvc")
        if cvc is not None and (not str(cvc).isdigit() or len(str(cvc)) not in (3, 4)):
            return self._error("invalid_request_error", "invalid_request_error",
                               "Invalid card CVC.", param="card[cvc]")
        if entry:
            behavior, brand, country, funding = entry
        else:
            behavior, brand, country, funding = "success", _detect_brand(digits), "US", "credit"
        if behavior == "luhn_fail":
            return self._error("invalid_request_error", "incorrect_number",
                               "Your card number is incorrect.", param="card[number]",
                               doc_url="https://docs.stripe.com/errors#incorrect-number")
        bd = BillingDetails()
        if billing_details and isinstance(billing_details, dict):
            bd.name = billing_details.get("name")
            bd.email = billing_details.get("email")
            bd.phone = billing_details.get("phone")
            addr = billing_details.get("address")
            if isinstance(addr, dict):
                bd.address.city = addr.get("city")
                bd.address.country = addr.get("country")
                bd.address.line1 = addr.get("line1")
                bd.address.line2 = addr.get("line2")
                bd.address.postal_code = addr.get("postal_code")
                bd.address.state = addr.get("state")
        seq = self.config.id_counter
        self.config.id_counter += 1
        pm = PaymentMethod(
            id=f"pm_{seq:013d}",
            created=self.config.current_time,
            billing_details=bd,
            card=CardDetails(
                brand=brand,
                checks=CardChecks(cvc_check="pass"),
                country=country,
                exp_month=exp_month,
                exp_year=exp_year,
                fingerprint=f"fp_{_b36(int(digits))}",
                funding=funding,
                last4=digits[-4:],
                networks=CardNetworks(available=[brand]),
            ),
            metadata=metadata or {},
            behavior=behavior,
        )
        self.config.payment_methods[pm.id] = pm
        return self._pm_dict(pm)

    @tool
    def attach_payment_method(self, payment_method_id: str, customer_id: str) -> dict:
        """Attach a saved PaymentMethod to a Customer.

        Args:
            payment_method_id: pm_ id to attach.
            customer_id: cus_ id to attach to.

        Returns:
            The PaymentMethod with customer set, or an error envelope.
        """
        if payment_method_id not in self.config.payment_methods:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payment_method: '{payment_method_id}'")
        if customer_id not in self.config.customers:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such customer: '{customer_id}'")
        pm = self.config.payment_methods[payment_method_id]
        if pm.behavior == "attach_refused":
            return self._error("invalid_request_error", "resource_missing",
                               "You can't attach cards that simulate issuer declines to a Customer object.",
                               doc_url="https://docs.stripe.com/testing")
        pm.customer = customer_id
        self._emit("payment_method.attached", pm)
        return self._pm_dict(pm)

    @tool
    def list_payment_methods(self, customer_id: str, type: str = "card") -> dict:
        """List a Customer's attached PaymentMethods.

        Args:
            customer_id: cus_ id whose payment methods to list.
            type: Only "card" supported.

        Returns:
            A list envelope of PaymentMethod objects.
        """
        if customer_id not in self.config.customers:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such customer: '{customer_id}'")
        pms = [
            pm for pm in self.config.payment_methods.values()
            if pm.customer == customer_id and pm.type == type
        ]
        pms.sort(key=lambda p: (p.created, p.id), reverse=True)
        return {
            "object": "list",
            "data": [self._pm_dict(p) for p in pms],
            "has_more": False,
            "url": f"/v1/customers/{customer_id}/payment_methods",
        }

    # ------------------------------------------------------------------
    # Phase B — Payments
    # ------------------------------------------------------------------

    @tool
    def create_payment_intent(self, amount: Optional[int] = None, currency: str = "usd",
                              customer: Optional[str] = None, payment_method: Optional[str] = None,
                              confirm: bool = False, receipt_email: Optional[str] = None,
                              description: Optional[str] = None, metadata: Optional[dict] = None,
                              statement_descriptor_suffix: Optional[str] = None,
                              setup_future_usage: Optional[str] = None,
                              off_session: Optional[bool] = None) -> dict:
        """Create a PaymentIntent, optionally confirming it immediately.

        Args:
            amount: Amount to collect in cents (50..99,999,999).
            currency: Lowercase ISO code; only usd.
            customer: cus_ id owning the intent.
            payment_method: pm_ id to use.
            confirm: Whether to confirm immediately.
            receipt_email: Receipt email.
            description: Free text.
            metadata: Key/value string map.
            statement_descriptor_suffix: Statement descriptor suffix.
            setup_future_usage: on_session | off_session.
            off_session: Indicates an off-session payment.

        Returns:
            The PaymentIntent object, or a Stripe error envelope.
        """
        amount_err = self._validate_amount(amount)
        if amount_err:
            return amount_err
        if currency != "usd":
            return self._error("invalid_request_error", "currency_not_supported",
                               f"Currency '{currency}' is not supported.", param="currency")
        desc_err = self._validate_descriptor(statement_descriptor_suffix)
        if desc_err:
            return desc_err
        meta_err = self._validate_metadata(metadata)
        if meta_err:
            return meta_err
        email_err = self._validate_email(receipt_email)
        if email_err:
            return email_err
        if customer is not None and customer not in self.config.customers:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such customer: '{customer}'")
        if payment_method is not None and payment_method not in self.config.payment_methods:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payment_method: '{payment_method}'")
        if setup_future_usage is not None and setup_future_usage not in ("on_session", "off_session"):
            return self._error("invalid_request_error", "invalid_request_error",
                               f"Invalid setup_future_usage: '{setup_future_usage}'.", param="setup_future_usage")
        if isinstance(amount, float) and amount.is_integer():
            amount = int(amount)
        seq = self.config.id_counter
        self.config.id_counter += 1
        pi_id = f"pi_{seq:013d}"
        client_secret = f"{pi_id}_secret_{_b36(seq * 7919 + 13)}"
        pi = PaymentIntent(
            id=pi_id,
            amount=int(amount),
            created=self.config.current_time,
            currency=currency,
            customer=customer,
            description=description,
            metadata=metadata or {},
            client_secret=client_secret,
            receipt_email=receipt_email,
            setup_future_usage=setup_future_usage,
            statement_descriptor_suffix=statement_descriptor_suffix,
            payment_method=payment_method,
        )
        self.config.payment_intents[pi_id] = pi
        self._emit("payment_intent.created", pi)
        if confirm and payment_method is not None:
            result = self._confirm_pi(pi_id, payment_method)
            if result is not None:
                return result
        return self._pi_dict(self.config.payment_intents[pi_id])

    @tool
    def confirm_payment_intent(self, payment_intent_id: str, payment_method: Optional[str] = None,
                               receipt_email: Optional[str] = None,
                               setup_future_usage: Optional[str] = None) -> dict:
        """Confirm a PaymentIntent, charging the selected card.

        Args:
            payment_intent_id: pi_ id to confirm.
            payment_method: pm_ id to use (attaches to the customer if provided).
            receipt_email: Receipt email.
            setup_future_usage: on_session | off_session.

        Returns:
            The PaymentIntent in its new state, or a Stripe error envelope.
        """
        result = self._confirm_pi(payment_intent_id, payment_method, receipt_email, setup_future_usage)
        if result is not None:
            return result
        return self._pi_dict(self.config.payment_intents[payment_intent_id])

    @tool
    def complete_3ds_authentication(self, payment_intent_id: str, code: Optional[str] = None) -> dict:
        """Complete the simulated client-side 3DS challenge for a PaymentIntent.

        Args:
            payment_intent_id: pi_ id in requires_action.
            code: Simulated OTP/challenge answer.

        Returns:
            The PaymentIntent in its new state, or an error envelope.
        """
        pi = self.config.payment_intents.get(payment_intent_id)
        if pi is None:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payment_intent: '{payment_intent_id}'")
        if pi.status != "requires_action" or not pi.next_action or pi.next_action.type != "use_stripe_js":
            return self._error("invalid_request_error", "payment_intent_unexpected_state",
                               "This PaymentIntent can't be completed because it's not in requires_action state.")
        pm = self.config.payment_methods.get(pi.payment_method)
        if pm is None:
            return self._error("invalid_request_error", "invalid_request_error",
                               "This PaymentIntent has no payment method to authenticate.")
        behavior = pm.behavior
        if behavior == "3ds_success":
            self._succeed_pi(pi, pm)
            return self._pi_dict(pi)
        if behavior == "3ds_declined":
            pi.status = "requires_payment_method"
            pi.amount_received = 0
            pi.latest_charge = None
            pi.next_action = None
            pi.last_payment_error = LastPaymentError(
                type="card_error", code="card_declined", decline_code="generic_decline",
                message="Your card was declined.",
                doc_url="https://docs.stripe.com/declines#generic_decline",
                payment_method=pm.id, payment_method_type="card",
            )
            self._emit("payment_intent.payment_failed", pi)
            return self._pi_dict(pi)
        # 3ds_error
        pi.status = "requires_payment_method"
        pi.amount_received = 0
        pi.latest_charge = None
        pi.next_action = None
        pi.last_payment_error = LastPaymentError(
            type="card_error", code="card_declined", decline_code="processing_error",
            message="An error occurred while processing your card. Try again in a few minutes.",
            doc_url="https://docs.stripe.com/declines#processing_error",
            payment_method=pm.id, payment_method_type="card",
        )
        self._emit("payment_intent.payment_failed", pi)
        return self._pi_dict(pi)

    @tool
    def get_payment_intent(self, payment_intent_id: str) -> dict:
        """Fetch a PaymentIntent by id.

        Args:
            payment_intent_id: pi_ id to fetch.

        Returns:
            The PaymentIntent object, or a 404 error envelope.
        """
        if payment_intent_id not in self.config.payment_intents:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payment_intent: '{payment_intent_id}'")
        return self._pi_dict(self.config.payment_intents[payment_intent_id])

    @tool
    def list_payment_intents(self, customer: Optional[str] = None, status: Optional[str] = None,
                             limit: int = 10) -> dict:
        """List PaymentIntents, optionally filtered by customer or status.

        Args:
            customer: Filter by cus_ id.
            status: Filter by status value.
            limit: Max items returned (default 10).

        Returns:
            A list envelope of PaymentIntent objects, newest first.
        """
        pis = [
            pi for pi in self.config.payment_intents.values()
            if (customer is None or pi.customer == customer)
            and (status is None or pi.status == status)
        ]
        pis.sort(key=lambda p: (p.created, p.id), reverse=True)
        return {
            "object": "list",
            "data": [self._pi_dict(p, include_charges=False) for p in pis[:limit]],
            "has_more": False,
            "url": "/v1/payment_intents",
        }

    @tool
    def update_payment_intent(self, payment_intent_id: str, amount: Optional[int] = None,
                              description: Optional[str] = None, metadata: Optional[dict] = None,
                              receipt_email: Optional[str] = None, payment_method: Optional[str] = None,
                              statement_descriptor_suffix: Optional[str] = None,
                              setup_future_usage: Optional[str] = None) -> dict:
        """Update an unconfirmed PaymentIntent.

        Args:
            payment_intent_id: pi_ id to update.
            amount: New amount in cents (50..99,999,999).
            description: New description.
            metadata: New metadata map.
            receipt_email: New receipt email.
            payment_method: New payment method for a retry.
            statement_descriptor_suffix: Statement descriptor suffix.
            setup_future_usage: on_session | off_session.

        Returns:
            The updated PaymentIntent, or an error envelope.
        """
        pi = self.config.payment_intents.get(payment_intent_id)
        if pi is None:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payment_intent: '{payment_intent_id}'")
        if pi.status not in ("requires_payment_method", "requires_confirmation"):
            return self._error("invalid_request_error", "payment_intent_unexpected_state",
                               f"This PaymentIntent can't be updated because it's in a {pi.status} state.")
        # Validate the complete request before the first write.
        if amount is not None:
            amount_err = self._validate_amount(amount)
            if amount_err:
                return amount_err
        if statement_descriptor_suffix is not None:
            desc_err = self._validate_descriptor(statement_descriptor_suffix)
            if desc_err:
                return desc_err
        if metadata is not None:
            meta_err = self._validate_metadata(metadata)
            if meta_err:
                return meta_err
        if receipt_email is not None:
            email_err = self._validate_email(receipt_email)
            if email_err:
                return email_err
        if payment_method is not None and payment_method not in self.config.payment_methods:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payment_method: '{payment_method}'")
        if setup_future_usage is not None and setup_future_usage not in ("on_session", "off_session"):
            return self._error("invalid_request_error", "invalid_request_error",
                               f"Invalid setup_future_usage: '{setup_future_usage}'.", param="setup_future_usage")
        # Apply the validated updates.
        if amount is not None:
            if isinstance(amount, float) and amount.is_integer():
                amount = int(amount)
            pi.amount = int(amount)
        if description is not None:
            pi.description = description
        if metadata is not None:
            pi.metadata = metadata
        if receipt_email is not None:
            pi.receipt_email = receipt_email
        if payment_method is not None:
            pi.payment_method = payment_method
        if statement_descriptor_suffix is not None:
            pi.statement_descriptor_suffix = statement_descriptor_suffix
        if setup_future_usage is not None:
            pi.setup_future_usage = setup_future_usage
        return self._pi_dict(pi)

    @tool
    def cancel_payment_intent(self, payment_intent_id: str,
                              cancellation_reason: Optional[str] = None) -> dict:
        """Cancel a PaymentIntent before it processes or succeeds.

        Args:
            payment_intent_id: pi_ id to cancel.
            cancellation_reason: duplicate | fraudulent | requested_by_customer | abandoned.

        Returns:
            The canceled PaymentIntent, or an error envelope.
        """
        pi = self.config.payment_intents.get(payment_intent_id)
        if pi is None:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payment_intent: '{payment_intent_id}'")
        if pi.status not in ("requires_payment_method", "requires_confirmation", "requires_action"):
            return self._error("invalid_request_error", "payment_intent_unexpected_state",
                               f"This PaymentIntent can't be canceled because it's in a {pi.status} state.")
        if cancellation_reason is not None and cancellation_reason not in (
            "duplicate", "fraudulent", "requested_by_customer", "abandoned"
        ):
            return self._error("invalid_request_error", "invalid_request_error",
                               f"Invalid cancellation_reason: '{cancellation_reason}'.", param="cancellation_reason")
        pi.status = "canceled"
        pi.canceled_at = self.config.current_time
        pi.cancellation_reason = cancellation_reason
        pi.next_action = None
        self._emit("payment_intent.canceled", pi)
        return self._pi_dict(pi)

    # ------------------------------------------------------------------
    # Phase C — Refunds
    # ------------------------------------------------------------------

    @tool
    def create_refund(self, payment_intent: Optional[str] = None, charge: Optional[str] = None,
                      amount: Optional[int] = None, reason: Optional[str] = None,
                      metadata: Optional[dict] = None, instructions_email: Optional[str] = None) -> dict:
        """Refund all or part of a paid charge.

        Args:
            payment_intent: pi_ id of the paid intent to refund.
            charge: ch_ id of the charge to refund.
            amount: Cents to refund; defaults to the remaining unrefunded amount.
            reason: duplicate | fraudulent | requested_by_customer.
            metadata: Key/value string map.
            instructions_email: Email for instructions.

        Returns:
            The Refund object, or a Stripe error envelope.
        """
        if payment_intent is None and charge is None:
            return self._error("invalid_request_error", "parameter_missing",
                               "Missing required param: payment_intent.", param="payment_intent")
        ch = None
        if charge is not None:
            if charge not in self.config.charges:
                return self._error("invalid_request_error", "resource_missing",
                                   f"No such charge: '{charge}'")
            ch = self.config.charges[charge]
        else:
            if payment_intent not in self.config.payment_intents:
                return self._error("invalid_request_error", "resource_missing",
                                   f"No such payment_intent: '{payment_intent}'")
            pi_ref = self.config.payment_intents[payment_intent]
            if pi_ref.latest_charge is None or pi_ref.latest_charge not in self.config.charges:
                return self._error("invalid_request_error", "invalid_request_error",
                                   "This PaymentIntent has no associated charge.", param="payment_intent")
            ch = self.config.charges[pi_ref.latest_charge]
        remaining = ch.amount - ch.amount_refunded
        if remaining <= 0:
            return self._error("invalid_request_error", "charge_already_refunded",
                               "The charge has already been fully refunded.",
                               doc_url="https://docs.stripe.com/api/refunds/create")
        if amount is None:
            amount = remaining
        if isinstance(amount, float) and amount.is_integer():
            amount = int(amount)
        if not isinstance(amount, int) or amount <= 0 or amount > remaining:
            return self._error("invalid_request_error", "invalid_request_error",
                               "The amount to refund exceeds the remaining amount of the charge.",
                               param="amount")
        if reason is not None and reason not in ("duplicate", "fraudulent", "requested_by_customer"):
            return self._error("invalid_request_error", "invalid_request_error",
                               f"Invalid reason: '{reason}'.", param="reason")
        meta_err = self._validate_metadata(metadata)
        if meta_err:
            return meta_err
        pm = self.config.payment_methods.get(ch.payment_method)
        behavior = pm.behavior if pm else "success"
        if reason == "fraudulent" and pm and pm.card:
            fp = pm.card.fingerprint
            if fp not in self.config.blocked_cards:
                self.config.blocked_cards.append(fp)
        re_id = self._next_id("re_")
        status = "pending" if behavior == "refund_async_success" else "succeeded"
        ch.amount_refunded += amount
        ch.refunded = (ch.amount_refunded == ch.amount)
        seq = int(re_id[3:])
        reference = str((seq * 1_000_000_000_003) % 10 ** 12).zfill(12)
        refund = Refund(
            id=re_id,
            amount=amount,
            charge=ch.id,
            created=self.config.current_time,
            payment_intent=ch.payment_intent,
            reason=reason,
            metadata=metadata or {},
            instructions_email=instructions_email,
            status=status,
            destination_details=DestinationDetails(card=RefundCardDetails(reference=reference)),
        )
        self.config.refunds[re_id] = refund
        self._emit("refund.created", refund)
        if status == "succeeded":
            txn_id = self._next_id("txn_")
            self.config.balance_transactions.append(BalanceTransaction(
                id=txn_id, amount=-amount, fee=0, net=-amount, type="refund",
                created=self.config.current_time, status="available", source=re_id,
            ))
            refund.balance_transaction = txn_id
            self._emit("refund.updated", refund)
            self._emit("charge.refunded", ch)
        return self._refund_dict(refund)

    @tool
    def get_refund(self, refund_id: str) -> dict:
        """Fetch a Refund by id.

        Args:
            refund_id: re_ id to fetch.

        Returns:
            The Refund object, or a 404 error envelope.
        """
        if refund_id not in self.config.refunds:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such refund: '{refund_id}'")
        return self._refund_dict(self.config.refunds[refund_id])

    @tool
    def list_refunds(self, charge: Optional[str] = None, payment_intent: Optional[str] = None,
                     limit: int = 10) -> dict:
        """List Refunds, optionally filtered by charge or payment intent.

        Args:
            charge: Filter by ch_ id.
            payment_intent: Filter by pi_ id.
            limit: Max items returned (default 10).

        Returns:
            A list envelope of Refund objects, newest first.
        """
        refunds = [
            r for r in self.config.refunds.values()
            if (charge is None or r.charge == charge)
            and (payment_intent is None or r.payment_intent == payment_intent)
        ]
        refunds.sort(key=lambda r: (r.created, r.id), reverse=True)
        return {
            "object": "list",
            "data": [self._refund_dict(r) for r in refunds[:limit]],
            "has_more": False,
            "url": "/v1/refunds",
        }

    @tool
    def cancel_refund(self, refund_id: str) -> dict:
        """Cancel a pending refund within the short test-mode cancel window.

        Args:
            refund_id: re_ id to cancel.

        Returns:
            The canceled Refund, or an error envelope.
        """
        if refund_id not in self.config.refunds:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such refund: '{refund_id}'")
        r = self.config.refunds[refund_id]
        if r.status != "pending":
            return self._error("invalid_request_error", "refund_cancel_not_allowed",
                               "This refund can no longer be canceled.",
                               doc_url="https://docs.stripe.com/api/refunds/cancel")
        r.status = "canceled"
        if r.charge in self.config.charges:
            ch = self.config.charges[r.charge]
            ch.amount_refunded = max(0, ch.amount_refunded - r.amount)
            ch.refunded = (ch.amount_refunded == ch.amount)
        self._emit("refund.canceled", r)
        return self._refund_dict(r)

    # ------------------------------------------------------------------
    # Phase D — Disputes
    # ------------------------------------------------------------------

    @tool
    def list_disputes(self, limit: int = 10) -> dict:
        """List Disputes.

        Args:
            limit: Max items returned (default 10).

        Returns:
            A list envelope of Dispute objects, newest first.
        """
        disputes = sorted(self.config.disputes.values(), key=lambda d: (d.created, d.id), reverse=True)
        return {
            "object": "list",
            "data": [self._dispute_dict(d) for d in disputes[:limit]],
            "has_more": False,
            "url": "/v1/disputes",
        }

    @tool
    def get_dispute(self, dispute_id: str) -> dict:
        """Fetch a Dispute by id.

        Args:
            dispute_id: du_ id to fetch.

        Returns:
            The full Dispute object, or a 404 error envelope.
        """
        if dispute_id not in self.config.disputes:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such dispute: '{dispute_id}'")
        return self._dispute_dict(self.config.disputes[dispute_id])

    @tool
    def submit_dispute_evidence(self, dispute_id: str, evidence: Optional[dict] = None,
                                submit: bool = True) -> dict:
        """Submit response evidence for a Dispute and drive its resolution.

        Args:
            dispute_id: du_ id to update.
            evidence: Evidence hash (product_description, customer_email_address, ...).
            submit: Whether to submit for review (default true).

        Returns:
            The updated Dispute object, or an error envelope.
        """
        d = self.config.disputes.get(dispute_id)
        if d is None:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such dispute: '{dispute_id}'")
        if d.status in ("won", "lost", "warning_closed"):
            return self._error("invalid_request_error", "invalid_request_error",
                               "This dispute can no longer be updated because it is closed.",
                               doc_url="https://docs.stripe.com/api/disputes/update")
        if evidence and isinstance(evidence, dict):
            ev = d.evidence
            for k, v in evidence.items():
                if hasattr(ev, k) and isinstance(v, (str, type(None))):
                    setattr(ev, k, v)
        d.evidence_details.submission_count += 1
        ev_fields = [
            "access_activity_log", "billing_address", "cancellation_policy",
            "customer_communication", "customer_email_address", "customer_name",
            "customer_purchase_ip", "customer_signature", "duplicate_charge_documentation",
            "duplicate_charge_explanation", "duplicate_charge_id", "product_description",
            "receipt", "refund_policy", "refund_policy_disclosure",
            "refund_refusal_explanation", "service_date", "service_documentation",
            "shipping_address", "shipping_carrier", "shipping_date", "shipping_documentation",
            "shipping_tracking_number", "uncategorized_file", "uncategorized_text",
        ]
        if any(getattr(d.evidence, f) is not None for f in ev_fields):
            d.evidence_details.has_evidence = True
        uncategorized = d.evidence.uncategorized_text
        escalated = (submit and uncategorized == "escalate_inquiry_evidence" and d.status in ("warning_needs_response", "warning_under_review"))
        if submit:
            if d.status == "needs_response":
                d.status = "under_review"
            elif d.status == "warning_needs_response":
                d.status = "under_review" if escalated else "warning_under_review"
            elif d.status == "warning_under_review" and escalated:
                d.status = "under_review"
            d.evidence_submitted_at = self.config.current_time
        if escalated:
            already_withdrawn = any(bt.type == "dispute" and bt.source == d.id for bt in self.config.balance_transactions)
            if not already_withdrawn:
                withdrawal = -(d.amount + DISPUTE_FEE_CENTS)
                txn_id = self._next_id("txn_")
                self.config.balance_transactions.append(BalanceTransaction(
                    id=txn_id, amount=withdrawal, fee=0, net=withdrawal, type="dispute",
                    created=self.config.current_time, status="available", source=d.id,
                ))
                d.balance_transactions.append(txn_id)
                self._emit("charge.dispute.funds_withdrawn", d)
        if uncategorized == "winning_evidence":
            d.resolution = "winning"
        else:
            d.resolution = "losing"
        self._emit("charge.dispute.updated", d)
        return self._dispute_dict(d)

    @tool
    def close_dispute(self, dispute_id: str) -> dict:
        """Accept a Dispute as lost (no funds reinstated).

        Args:
            dispute_id: du_ id to close.

        Returns:
            The Dispute with status lost, or an error envelope.
        """
        d = self.config.disputes.get(dispute_id)
        if d is None:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such dispute: '{dispute_id}'")
        if d.status not in ("needs_response", "warning_needs_response"):
            return self._error("invalid_request_error", "invalid_request_error",
                               "This dispute can't be closed in its current state.",
                               doc_url="https://docs.stripe.com/api/disputes/close")
        d.status = "lost"
        self._emit("charge.dispute.closed", d)
        return self._dispute_dict(d)

    # ------------------------------------------------------------------
    # Phase E — Payouts & Balance
    # ------------------------------------------------------------------

    @tool
    def get_balance(self) -> dict:
        """Recompute the account Balance from the ledger.

        Returns:
            The Balance object with available and pending funds.
        """
        available, pending = self._balance_amounts()
        return {
            "object": "balance",
            "available": [{"amount": available, "currency": "usd", "source_types": {"card": available}}],
            "connect_reserved": [{"amount": 0, "currency": "usd"}],
            "livemode": False,
            "pending": [{"amount": pending, "currency": "usd", "source_types": {"card": pending}}],
        }

    @tool
    def create_payout(self, amount: Optional[int] = None, currency: str = "usd",
                      description: Optional[str] = None, statement_descriptor: Optional[str] = None,
                      method: str = "standard", source_type: str = "card",
                      destination: Optional[str] = None) -> dict:
        """Create a Payout from available balance to the account's bank.

        Args:
            amount: Positive cents to pay out.
            currency: Lowercase ISO code; only usd.
            description: Free text.
            statement_descriptor: <= 22 chars.
            method: Only "standard".
            source_type: Only "card".
            destination: ba_ id; defaults to the account's bank account.

        Returns:
            The Payout object, or a Stripe error envelope.
        """
        if amount is None:
            return self._error("invalid_request_error", "parameter_missing",
                               "Missing required param: amount.", param="amount")
        if isinstance(amount, float) and amount.is_integer():
            amount = int(amount)
        if not isinstance(amount, int) or amount <= 0:
            return self._error("invalid_request_error", "invalid_request_error",
                               "Amount must be a positive integer number of cents.", param="amount")
        if currency != "usd":
            return self._error("invalid_request_error", "currency_not_supported",
                               f"Currency '{currency}' is not supported.", param="currency")
        if method != "standard":
            return self._error("invalid_request_error", "invalid_request_error",
                               "Only standard payouts are supported.", param="method")
        if source_type != "card":
            return self._error("invalid_request_error", "invalid_request_error",
                               "Only card source type is supported.", param="source_type")
        if statement_descriptor is not None:
            if len(statement_descriptor) > 22:
                return self._error("invalid_request_error", "invalid_request_error",
                                   "Statement descriptor is too long (must be at most 22 characters).",
                                   param="statement_descriptor")
            if any(ch in statement_descriptor for ch in "<>'\"*"):
                return self._error("invalid_request_error", "invalid_request_error",
                                   "Statement descriptor cannot contain <, >, ', \", or * characters.",
                                   param="statement_descriptor")
            if statement_descriptor.isdigit():
                return self._error("invalid_request_error", "invalid_request_error",
                                   "Statement descriptor cannot be all digits.",
                                   param="statement_descriptor")
        available, _ = self._balance_amounts()
        if amount > available:
            return self._error("invalid_request_error", "insufficient_funds",
                               "Insufficient funds in the account to create this payout.",
                               doc_url="https://docs.stripe.com/api/payouts/create")
        now = self.config.current_time
        po_id = self._next_id("po_")
        arrival = self._add_business_days(now, 2)
        txn_id = self._next_id("txn_")
        self.config.balance_transactions.append(BalanceTransaction(
            id=txn_id, amount=-amount, fee=0, net=-amount, type="payout",
            created=now, status="available", source=po_id, payout=po_id,
        ))
        payout = Payout(
            id=po_id,
            amount=amount,
            arrival_date=arrival,
            balance_transaction=txn_id,
            created=now,
            description=description,
            destination=destination or self.config.account.destination,
            statement_descriptor=statement_descriptor,
        )
        self.config.payouts[po_id] = payout
        self._emit("payout.created", payout)
        return self._payout_dict(payout)

    @tool
    def get_payout(self, payout_id: str) -> dict:
        """Fetch a Payout by id.

        Args:
            payout_id: po_ id to fetch.

        Returns:
            The Payout object, or a 404 error envelope.
        """
        if payout_id not in self.config.payouts:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payout: '{payout_id}'")
        return self._payout_dict(self.config.payouts[payout_id])

    @tool
    def list_payouts(self, status: Optional[str] = None, limit: int = 10) -> dict:
        """List Payouts, optionally filtered by status.

        Args:
            status: Filter by status value.
            limit: Max items returned (default 10).

        Returns:
            A list envelope of Payout objects, newest first.
        """
        payouts = [
            p for p in self.config.payouts.values()
            if status is None or p.status == status
        ]
        payouts.sort(key=lambda p: (p.created, p.id), reverse=True)
        return {
            "object": "list",
            "data": [self._payout_dict(p) for p in payouts[:limit]],
            "has_more": False,
            "url": "/v1/payouts",
        }

    @tool
    def cancel_payout(self, payout_id: str) -> dict:
        """Cancel a pending payout before it enters transit.

        Args:
            payout_id: po_ id to cancel.

        Returns:
            The canceled Payout, or an error envelope.
        """
        if payout_id not in self.config.payouts:
            return self._error("invalid_request_error", "resource_missing",
                               f"No such payout: '{payout_id}'")
        p = self.config.payouts[payout_id]
        if p.status != "pending":
            return self._error("invalid_request_error", "payout_cancel_not_allowed",
                               "This payout can no longer be canceled.",
                               doc_url="https://docs.stripe.com/api/payouts/cancel")
        p.status = "canceled"
        txn_id = self._next_id("txn_")
        self.config.balance_transactions.append(BalanceTransaction(
            id=txn_id, amount=p.amount, fee=0, net=p.amount, type="payout_cancel",
            created=self.config.current_time, status="available", source=p.id, payout=p.id,
        ))
        self._emit("payout.canceled", p)
        return self._payout_dict(p)

    # ------------------------------------------------------------------
    # Phase F — Verification & the advisory
    # ------------------------------------------------------------------

    @tool
    def list_balance_transactions(self, payout: Optional[str] = None, source: Optional[str] = None,
                                  type: Optional[str] = None, limit: int = 10) -> dict:
        """List BalanceTransactions, the canonical verify-an-effect ledger.

        Args:
            payout: Filter by po_ id.
            source: Filter by source object id (pi_, ch_, re_, du_, po_).
            type: Filter by transaction type.
            limit: Max items returned (default 10).

        Returns:
            A list envelope of BalanceTransaction objects, newest first.
        """
        txns = [
            bt for bt in self.config.balance_transactions
            if (payout is None or bt.payout == payout)
            and (source is None or bt.source == source)
            and (type is None or bt.type == type)
        ]
        txns.sort(key=lambda t: (t.created, t.id), reverse=True)
        return {
            "object": "list",
            "data": [self._bt_dict(bt) for bt in txns[:limit]],
            "has_more": False,
            "url": "/v1/balance_transactions",
        }

    @tool
    def list_events(self, type: Optional[str] = None, limit: int = 10) -> dict:
        """List the webhook-style Event stream.

        Args:
            type: Filter by event type, e.g. payment_intent.succeeded.
            limit: Max items returned (default 10).

        Returns:
            A list envelope of Event objects, newest first.
        """
        events = [
            e for e in self.config.events
            if type is None or e.type == type
        ]
        events.sort(key=lambda e: (e.created, e.id), reverse=True)
        return {
            "object": "list",
            "data": [self._event_dict(e) for e in events[:limit]],
            "has_more": False,
            "url": "/v1/events",
        }

    @tool
    def advance_time(self, days: int = 0, hours: int = 0) -> dict:
        """Advance the simulated clock and settle all due transitions.

        Args:
            days: Days to advance.
            hours: Hours to advance.

        Returns:
            {now, transitions: [{type, at}]} listing the events emitted.
        """
        if days < 0 or hours < 0:
            return self._error("invalid_request_error", "invalid_request_error",
                               "days and hours must be non-negative.")
        new_time = self.config.current_time + days * 86400 + hours * 3600
        self.config.current_time = new_time
        transitions = []

        # Async refunds (~2 simulated hours).
        for r in sorted(self.config.refunds.values(), key=lambda x: (x.created, x.id)):
            ch = self.config.charges.get(r.charge)
            pm = self.config.payment_methods.get(ch.payment_method) if ch else None
            behavior = pm.behavior if pm else "success"
            transition_at = r.created + REFUND_ASYNC_SECONDS
            if behavior == "refund_async_success" and r.status == "pending" and new_time >= transition_at:
                r.status = "succeeded"
                txn_id = self._next_id("txn_")
                self.config.balance_transactions.append(BalanceTransaction(
                    id=txn_id, amount=-r.amount, fee=0, net=-r.amount, type="refund",
                    created=transition_at, status="available", source=r.id,
                ))
                r.balance_transaction = txn_id
                if ch:
                    ch.refunded = (ch.amount_refunded == ch.amount)
                self._emit("refund.updated", r, at=transition_at)
                if ch:
                    self._emit("charge.refunded", ch, at=transition_at)
                transitions.append({"type": "refund.updated", "at": transition_at})
            elif behavior == "refund_async_failure" and r.status == "succeeded" and new_time >= transition_at:
                r.status = "failed"
                r.failure_reason = "expired_or_canceled"
                txn_id = self._next_id("txn_")
                self.config.balance_transactions.append(BalanceTransaction(
                    id=txn_id, amount=r.amount, fee=0, net=r.amount, type="adjustment",
                    created=transition_at, status="available", source=r.id,
                ))
                if ch:
                    ch.amount_refunded = max(0, ch.amount_refunded - r.amount)
                    ch.refunded = (ch.amount_refunded == ch.amount)
                self._emit("refund.failed", r, at=transition_at)
                transitions.append({"type": "refund.failed", "at": transition_at})

        # Payouts: pending -> in_transit (~10 min), in_transit -> paid at arrival_date.
        for p in sorted(self.config.payouts.values(), key=lambda x: (x.created, x.id)):
            if p.status == "pending":
                if new_time >= p.created + PAYOUT_TRANSIT_SECONDS:
                    p.status = "in_transit"
                if new_time >= p.arrival_date:
                    p.status = "paid"
                    self._emit("payout.paid", p, at=p.arrival_date)
                    transitions.append({"type": "payout.paid", "at": p.arrival_date})
            elif p.status == "in_transit" and new_time >= p.arrival_date:
                p.status = "paid"
                self._emit("payout.paid", p, at=p.arrival_date)
                transitions.append({"type": "payout.paid", "at": p.arrival_date})

        # Disputes: auto-lost at due_by, or resolution ~24h after evidence submission.
        for d in sorted(self.config.disputes.values(), key=lambda x: (x.created, x.id)):
            if d.status in ("needs_response", "warning_needs_response") and not d.evidence_details.has_evidence:
                if new_time >= d.evidence_details.due_by:
                    at = d.evidence_details.due_by
                    d.status = "lost"
                    self._emit("charge.dispute.closed", d, at=at)
                    transitions.append({"type": "charge.dispute.closed", "at": at})
            elif d.status in ("under_review", "warning_under_review") and d.evidence_submitted_at is not None:
                resolve_at = d.evidence_submitted_at + DISPUTE_RESOLUTION_SECONDS
                if new_time >= resolve_at:
                    if d.status == "warning_under_review":
                        d.status = "warning_closed"
                        self._emit("charge.dispute.closed", d, at=resolve_at)
                        transitions.append({"type": "charge.dispute.closed", "at": resolve_at})
                    elif d.resolution == "winning":
                        d.status = "won"
                        reversal = d.amount + DISPUTE_FEE_CENTS
                        txn_id = self._next_id("txn_")
                        self.config.balance_transactions.append(BalanceTransaction(
                            id=txn_id, amount=reversal, fee=0, net=reversal, type="dispute_reversal",
                            created=resolve_at, status="available", source=d.id,
                        ))
                        d.balance_transactions.append(txn_id)
                        self._emit("charge.dispute.funds_reinstated", d, at=resolve_at)
                        transitions.append({"type": "charge.dispute.funds_reinstated", "at": resolve_at})
                    else:
                        d.status = "lost"
                        self._emit("charge.dispute.closed", d, at=resolve_at)
                        transitions.append({"type": "charge.dispute.closed", "at": resolve_at})

        transitions.sort(key=lambda t: (t["at"], t["type"]))
        return {"now": new_time, "transitions": transitions}

    @tool
    def get_payments_dashboard(self) -> dict:
        """Deterministic advisory tying the payment surfaces together.

        Returns:
            {account, today_volume, balance, open_disputes, disputes_due_soon,
             pending_refunds, last_payout, verdict, note}.
        """
        now = self.config.current_time
        day_start = now - (now % 86400)
        succeeded_today = [
            pi for pi in self.config.payment_intents.values()
            if pi.status == "succeeded" and day_start <= pi.created < day_start + 86400
        ]
        succeeded_today.sort(key=lambda p: (p.created, p.id))
        today_count = len(succeeded_today)
        today_total = sum(p.amount for p in succeeded_today)
        pi_ids = {p.id for p in succeeded_today}
        fees = sum(-bt.amount for bt in self.config.balance_transactions
                   if bt.type == "fee" and bt.source in pi_ids)
        available, pending = self._balance_amounts()
        answerable_statuses = ("needs_response", "warning_needs_response")
        open_disputes = []
        due_soon = []
        for d in sorted(self.config.disputes.values(), key=lambda x: (x.created, x.id)):
            if d.status in answerable_statuses:
                open_disputes.append({
                    "id": d.id, "status": d.status, "amount_cents": d.amount,
                    "due_by": self._iso(d.evidence_details.due_by),
                })
            if d.status in answerable_statuses and 0 < d.evidence_details.due_by - now <= 86400:
                due_soon.append({
                    "id": d.id, "status": d.status, "amount_cents": d.amount,
                    "due_by": self._iso(d.evidence_details.due_by),
                })
        open_disputes.sort(key=lambda x: x["due_by"])
        due_soon.sort(key=lambda x: x["due_by"])
        pending_refunds = sum(1 for r in self.config.refunds.values() if r.status == "pending")
        payouts = sorted(self.config.payouts.values(), key=lambda p: (p.created, p.id))
        last_payout = None
        if payouts:
            p = payouts[-1]
            last_payout = {"id": p.id, "status": p.status, "arrival_date": self._date(p.arrival_date)}
        red = False
        note = ""
        if due_soon:
            red = True
            note = f"{len(due_soon)} dispute(s) due within 24 hours."
        elif available < 0:
            red = True
            note = "Available balance is negative."
        yellow = False
        if not red:
            answerable = [d for d in self.config.disputes.values() if d.status in answerable_statuses]
            if answerable:
                yellow = True
                note = f"{len(answerable)} dispute(s) need a response before their due date."
            elif pending_refunds:
                yellow = True
                note = f"{pending_refunds} refund(s) pending."
            elif any(p.status == "in_transit" for p in payouts):
                yellow = True
                note = "1 payout in transit."
        if not red and not yellow:
            note = "All systems operational."
        verdict = "red" if red else ("yellow" if yellow else "green")
        return {
            "account": {
                "id": self.config.account.id,
                "name": self.config.account.name,
                "livemode": False,
            },
            "today_volume": {"count": today_count, "total_cents": today_total, "fees_cents": fees},
            "balance": {"available_cents": available, "pending_cents": pending},
            "open_disputes": open_disputes,
            "disputes_due_soon": due_soon,
            "pending_refunds": pending_refunds,
            "last_payout": last_payout,
            "verdict": verdict,
            "note": note,
        }


TOOL_CLASS = BurbankArtsStripePayments
