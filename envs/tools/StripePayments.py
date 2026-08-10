"""
StripePayments: a deterministic, test-mode simulation of the Stripe Payments REST API.

This module provides a Pydantic v2 database schema plus an environment class
(StripePayments) exposing agent-facing tools that mirror the Stripe API:
Customers, PaymentMethods, PaymentIntents, Charges, Refunds, Disputes, Events
and BalanceTransactions.

The simulation is fully deterministic:
  * all object IDs are derived from monotonically increasing per-prefix counters,
  * time is a simulated Unix timestamp (current_time) that only advances when the
    agent calls advance_time(),
  * asynchronous transitions (3DS authentication, async refunds, disputes,
    uncaptured-intent expiry) are modelled as pending actions that are processed
    when the simulated clock advances past their due time.
"""
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Reference data
# ---------------------------------------------------------------------------

ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ"
ALNUM_UPPER = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"

SUPPORTED_CURRENCIES = (
    "usd", "eur", "gbp", "cad", "aud", "nzd", "sgd", "hkd", "chf",
    "dkk", "nok", "sek", "mxn", "brl", "inr", "jpy", "krw",
)
MIN_AMOUNT = 50
MAX_AMOUNT = 99999999
MAX_CONFIRM_ATTEMPTS = 10
SEVEN_DAYS = 7 * 86400
AUTH_DELAY = 60
DISPUTE_DELAY = 60
REFUND_DELAY = 60

# Card-number -> outcome behavior. Unknown valid numbers default to "success".
CARD_BEHAVIORS = {
    "4242424242424242": "success",
    "4000056655665556": "success",
    "5555555555554444": "success",
    "2223003122003222": "success",
    "378282246310005": "success",
    "6011111111111117": "success",
    "3566002020360505": "success",
    "5200828282828210": "success",
    "6200000000000005": "success",
    "30569309025904": "success",
    "4000000000000002": "decline:generic_decline",
    "4000000000009995": "decline:insufficient_funds",
    "4000000000009987": "decline:lost_card",
    "4000000000009979": "decline:stolen_card",
    "4000000000000069": "expired_card",
    "4000000000000127": "incorrect_cvc",
    "4000000000000119": "processing_error",
    "4242424242424241": "incorrect_number",
    "4000000000006975": "decline:card_velocity_exceeded",
    "4000000000000341": "decline_after_attach:generic_decline",
    "4100000000000019": "radar_blocked",
    "4000000000004954": "highest_risk",
    "4000000000000101": "success:cvc_fail",
    "4000000000000036": "success:postal_fail",
    "4000000000000259": "dispute:fraudulent",
    "4000000000002685": "dispute:product_not_received",
    "4000000000001976": "dispute:inquiry",
    "4000000000005423": "dispute:early_fraud_warning",
    "4000000000007726": "async_refund:succeeded",
    "4000000000005126": "async_refund:failed",
    "4000000000000077": "success",
    "4000000000003220": "3ds:succeeded",
    "4000008400000027": "3ds:succeeded",
    "4000008400001629": "3ds:card_declined",
    "4000008400001280": "3ds_lookup_error",
    "4000002500003155": "3ds:succeeded",
    "4000002760003184": "3ds:succeeded",
    "4000003800000446": "3ds:succeeded",
    "4000008260003178": "3ds:insufficient_funds",
    "4000000032200000": "3ds:succeeded",
    "371449635398431": "3ds:succeeded",
}

# Prepackaged Stripe test PaymentMethods -> (card number, brand override, funding override)
PM_TOKEN_MAP = {
    "pm_card_visa": ("4242424242424242", "visa", None),
    "pm_card_visa_debit": ("4000056655665556", "visa", "debit"),
    "pm_card_mastercard": ("5555555555554444", "mastercard", None),
    "pm_card_mastercard_debit": ("5200828282828210", "mastercard", "debit"),
    "pm_card_amex": ("378282246310005", "amex", None),
    "pm_card_amex_three_d_secure": ("371449635398431", "amex", None),
    "pm_card_discover": ("6011111111111117", "discover", None),
    "pm_card_diners": ("30569309025904", "diners", None),
    "pm_card_jcb": ("3566002020360505", "jcb", None),
    "pm_card_unionpay": ("6200000000000005", "unionpay", None),
    "pm_card_chargeDeclined": ("4000000000000002", "visa", None),
    "pm_card_visa_chargeDeclined": ("4000000000000002", "visa", None),
    "pm_card_declined": ("4000000000000002", "visa", None),
    "pm_card_avsFail": ("4000000000000036", "visa", None),
    "pm_card_cvcCheckFail": ("4000000000000101", "visa", None),
    "pm_card_expired": ("4000000000000069", "visa", None),
    "pm_card_processingError": ("4000000000000119", "visa", None),
    "pm_card_threeDSecure2Required": ("4000008400000027", "visa", None),
}

ATTACH_FORBIDDEN_BEHAVIORS = (
    "decline:generic_decline", "decline:insufficient_funds", "decline:lost_card",
    "decline:stolen_card", "decline:card_velocity_exceeded", "expired_card",
    "incorrect_cvc", "processing_error", "incorrect_number", "radar_blocked",
)

DECLINE_MESSAGES = {
    "generic_decline": "Your card was declined.",
    "insufficient_funds": "Your card has insufficient funds.",
    "lost_card": "Your card has been lost.",
    "stolen_card": "Your card has been stolen.",
    "card_velocity_exceeded": "You've exceeded the card's velocity limit.",
    "expired_card": "Your card has expired.",
    "incorrect_cvc": "Your card's security code is incorrect.",
    "processing_error": "An error occurred while processing your card. Try again later.",
    "incorrect_number": "The card number is incorrect.",
    "fraud": "Your card was declined.",
}


def _default_payment_method_options() -> Dict[str, object]:
    return {
        "card": {
            "installments": None,
            "mandate_options": None,
            "network": None,
            "request_three_d_secure": "automatic",
        },
        "link": {"persistent_token": None},
    }


# ---------------------------------------------------------------------------
# Database schema (Pydantic v2 models)
# ---------------------------------------------------------------------------

class Address(BaseModel):
    """A postal address used by customers, payment methods and shipping info."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    city: Optional[str] = Field(default=None, description="City, district, suburb, town, or village.")
    country: Optional[str] = Field(default=None, description="Two-letter ISO country code.")
    line1: Optional[str] = Field(default=None, description="Address line 1.")
    line2: Optional[str] = Field(default=None, description="Address line 2.")
    postal_code: Optional[str] = Field(default=None, description="ZIP or postal code.")
    state: Optional[str] = Field(default=None, description="State, county, province, or region.")


class Shipping(BaseModel):
    """Shipping information attached to customers and payment intents."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    address: Optional[Address] = Field(default=None, description="Shipping address.")
    carrier: Optional[str] = Field(default=None, description="Shipping carrier.")
    name: Optional[str] = Field(default=None, description="Recipient name.")
    phone: Optional[str] = Field(default=None, description="Recipient phone.")
    tracking_number: Optional[str] = Field(default=None, description="Tracking number.")


class InvoiceSettings(BaseModel):
    """Invoice preferences stored on a customer."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    custom_fields: Optional[str] = Field(default=None, description="Custom fields for invoices.")
    default_payment_method: Optional[str] = Field(default=None, description="Default payment method ID.")
    footer: Optional[str] = Field(default=None, description="Invoice footer text.")
    rendering_options: Optional[str] = Field(default=None, description="Rendering options.")


class Customer(BaseModel):
    """A customer of the business."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(..., description="Unique identifier, 'cus_' + alphanumeric.")
    object: str = Field(default="customer", description="Always 'customer'.")
    address: Optional[Address] = Field(default=None, description="Billing address.")
    balance: int = Field(default=0, description="Account balance in the smallest currency unit.")
    created: int = Field(default=0, ge=0, description="Unix seconds timestamp of creation.")
    currency: Optional[str] = Field(default=None, description="Currency the customer can be charged in.")
    default_source: Optional[str] = Field(default=None, description="Legacy default source ID.")
    delinquent: bool = Field(default=False, description="Whether the customer has failed to pay.")
    description: Optional[str] = Field(default=None, description="Arbitrary merchant string.")
    email: Optional[str] = Field(default=None, description="Customer email (max 512 chars).")
    invoice_prefix: str = Field(default="", description="Auto-generated invoice prefix.")
    invoice_settings: InvoiceSettings = Field(default_factory=InvoiceSettings, description="Invoice preferences.")
    livemode: bool = Field(default=False, description="Test mode flag.")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata.")
    name: Optional[str] = Field(default=None, description="Full name or business name (max 256 chars).")
    next_invoice_sequence: int = Field(default=1, ge=1, description="Next invoice number.")
    phone: Optional[str] = Field(default=None, description="Phone number (max 20 chars).")
    preferred_locales: List[str] = Field(default_factory=list, description="Preferred display languages.")
    shipping: Optional[Shipping] = Field(default=None, description="Shipping information.")
    tax_exempt: str = Field(default="none", description="none | exempt | reverse.")
    test_clock: Optional[str] = Field(default=None, description="Test clock ID (unused in this environment).")


class BillingDetails(BaseModel):
    """Billing details stored on a payment method or charge."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    address: Address = Field(default_factory=Address, description="Billing address.")
    email: Optional[str] = Field(default=None, description="Billing email.")
    name: Optional[str] = Field(default=None, description="Billing name.")
    phone: Optional[str] = Field(default=None, description="Billing phone.")


class CardChecks(BaseModel):
    """Address/CVC check results for a card."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    address_line1_check: Optional[str] = Field(default=None, description="Address line 1 check result.")
    address_postal_code_check: Optional[str] = Field(default=None, description="Postal code check result.")
    cvc_check: Optional[str] = Field(default=None, description="CVC check result.")


class CardNetworks(BaseModel):
    """Networks available for a card."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    available: List[str] = Field(default_factory=list, description="Available networks.")
    preferred: Optional[str] = Field(default=None, description="Preferred network.")


class ThreeDSecureUsage(BaseModel):
    """Whether a card supports 3D Secure."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    supported: bool = Field(default=True, description="Whether 3D Secure is supported.")


class Card(BaseModel):
    """Card details present when payment_method.type is 'card'."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    brand: str = Field(..., description="Card brand (visa, amex, mastercard, discover, jcb, diners, unionpay, unknown).")
    checks: CardChecks = Field(default_factory=CardChecks, description="Card check results.")
    country: str = Field(default="US", description="Two-letter ISO country code.")
    exp_month: int = Field(..., ge=1, le=12, description="Expiration month.")
    exp_year: int = Field(..., ge=1970, description="Expiration year (4 digits).")
    fingerprint: str = Field(..., description="Card fingerprint.")
    funding: str = Field(default="credit", description="Funding type (credit, debit, prepaid, unknown).")
    generated_from: Optional[str] = Field(default=None, description="Generating source.")
    last4: str = Field(..., description="Last four digits of the card.")
    networks: CardNetworks = Field(default_factory=CardNetworks, description="Networks.")
    three_d_secure_usage: ThreeDSecureUsage = Field(default_factory=ThreeDSecureUsage, description="3DS usage.")
    wallet: Optional[str] = Field(default=None, description="Wallet type.")


class PaymentMethod(BaseModel):
    """A reusable payment instrument (card) attachable to a customer."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(..., description="Unique identifier, 'pm_' + alphanumeric.")
    object: str = Field(default="payment_method", description="Always 'payment_method'.")
    billing_details: BillingDetails = Field(default_factory=BillingDetails, description="Billing details.")
    card: Optional[Card] = Field(default=None, description="Card details when type is card.")
    created: int = Field(default=0, ge=0, description="Unix seconds timestamp of creation.")
    customer: Optional[str] = Field(default=None, description="Customer this payment method is saved to.")
    livemode: bool = Field(default=False, description="Test mode flag.")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata.")
    type: str = Field(default="card", description="Payment method type ('card' in this environment).")
    allow_redisplay: str = Field(default="unspecified", description="always | limited | unspecified.")


class PaymentIntent(BaseModel):
    """Guides the collection of a payment from a customer through a documented lifecycle."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(..., description="Unique identifier, 'pi_' + alphanumeric.")
    object: str = Field(default="payment_intent", description="Always 'payment_intent'.")
    amount: int = Field(..., ge=0, description="Amount to collect in the smallest currency unit.")
    amount_capturable: int = Field(default=0, ge=0, description="Amount that can still be captured.")
    amount_details: Dict[str, object] = Field(default_factory=lambda: {"tip": {}}, description="Amount breakdown.")
    amount_received: int = Field(default=0, ge=0, description="Amount collected so far.")
    application: Optional[str] = Field(default=None, description="Connect application ID.")
    application_fee_amount: Optional[int] = Field(default=None, description="Connect application fee amount.")
    automatic_payment_methods: Optional[Dict[str, object]] = Field(default=None, description="Automatic payment methods config.")
    canceled_at: Optional[int] = Field(default=None, description="Unix seconds when canceled.")
    cancellation_reason: Optional[str] = Field(default=None, description="Why the payment intent was canceled.")
    capture_method: str = Field(default="automatic", description="automatic | automatic_async | manual.")
    client_secret: str = Field(default="", description="Secret for client-side completion.")
    confirmation_method: str = Field(default="automatic", description="automatic | manual.")
    created: int = Field(default=0, ge=0, description="Unix seconds timestamp of creation.")
    currency: str = Field(default="usd", description="Lowercase ISO currency code.")
    customer: Optional[str] = Field(default=None, description="Owning Customer ID.")
    description: Optional[str] = Field(default=None, description="Arbitrary string.")
    last_payment_error: Optional[Dict[str, object]] = Field(default=None, description="Error from the last failed confirmation.")
    latest_charge: Optional[str] = Field(default=None, description="Latest Charge ID.")
    livemode: bool = Field(default=False, description="Test mode flag.")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata.")
    next_action: Optional[Dict[str, object]] = Field(default=None, description="Customer action required to complete payment.")
    on_behalf_of: Optional[str] = Field(default=None, description="Connect account on whose behalf the payment runs.")
    payment_method: Optional[str] = Field(default=None, description="PaymentMethod to use.")
    payment_method_options: Dict[str, object] = Field(default_factory=_default_payment_method_options, description="Payment-method-specific options.")
    payment_method_types: List[str] = Field(default_factory=lambda: ["card"], description="Allowed payment method types.")
    processing: Optional[Dict[str, object]] = Field(default=None, description="Processing state for asynchronous payment methods.")
    receipt_email: Optional[str] = Field(default=None, description="Receipt recipient email.")
    review: Optional[str] = Field(default=None, description="Radar review ID.")
    setup_future_usage: Optional[str] = Field(default=None, description="on_session | off_session.")
    shipping: Optional[Shipping] = Field(default=None, description="Shipping information.")
    source: Optional[str] = Field(default=None, description="Legacy source ID.")
    statement_descriptor: Optional[str] = Field(default=None, description="Statement descriptor for non-card charges.")
    statement_descriptor_suffix: Optional[str] = Field(default=None, description="Statement descriptor suffix for card charges.")
    status: str = Field(default="requires_payment_method", description="Lifecycle state of the payment intent.")
    transfer_data: Optional[Dict[str, object]] = Field(default=None, description="Connect transfer data (always null here).")
    transfer_group: Optional[str] = Field(default=None, description="Connect transfer group (always null here).")


class Charge(BaseModel):
    """A single attempt to move money into the Stripe account."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(..., description="Unique identifier, 'ch_' + alphanumeric.")
    object: str = Field(default="charge", description="Always 'charge'.")
    amount: int = Field(..., ge=0, description="Amount attempted in the smallest currency unit.")
    amount_captured: int = Field(default=0, ge=0, description="Captured portion.")
    amount_refunded: int = Field(default=0, ge=0, description="Refunded portion.")
    balance_transaction: Optional[str] = Field(default=None, description="Balance impact ID (txn_...).")
    billing_details: BillingDetails = Field(default_factory=BillingDetails, description="Billing details at transaction time.")
    calculated_statement_descriptor: Optional[str] = Field(default=None, description="Final computed statement descriptor.")
    captured: bool = Field(default=True, description="Whether the charge was captured.")
    created: int = Field(default=0, ge=0, description="Unix seconds timestamp of creation.")
    currency: str = Field(default="usd", description="Lowercase ISO currency code.")
    customer: Optional[str] = Field(default=None, description="Customer ID charged.")
    description: Optional[str] = Field(default=None, description="Arbitrary string.")
    disputed: bool = Field(default=False, description="Whether the charge is disputed.")
    failure_code: Optional[str] = Field(default=None, description="Decline/error code on failed charges.")
    failure_message: Optional[str] = Field(default=None, description="Human-readable failure text.")
    fraud_details: Dict[str, object] = Field(default_factory=dict, description="Radar fraud details.")
    livemode: bool = Field(default=False, description="Test mode flag.")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Copy of PaymentIntent metadata at creation.")
    outcome: Optional[Dict[str, object]] = Field(default=None, description="Authorization outcome.")
    paid: bool = Field(default=False, description="Whether the charge succeeded.")
    payment_intent: Optional[str] = Field(default=None, description="Creating PaymentIntent ID.")
    payment_method: Optional[str] = Field(default=None, description="Payment method used.")
    payment_method_details: Optional[Dict[str, object]] = Field(default=None, description="Payment details at transaction time.")
    receipt_email: Optional[str] = Field(default=None, description="Receipt email.")
    receipt_number: Optional[str] = Field(default=None, description="Receipt number.")
    receipt_url: Optional[str] = Field(default=None, description="Receipt URL.")
    refunded: bool = Field(default=False, description="True only when fully refunded.")
    status: str = Field(default="pending", description="succeeded | pending | failed.")
    statement_descriptor: Optional[str] = Field(default=None, description="Statement descriptor.")
    statement_descriptor_suffix: Optional[str] = Field(default=None, description="Statement descriptor suffix.")


class Refund(BaseModel):
    """A refund of a previously created charge."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(..., description="Unique identifier, 're_' + alphanumeric.")
    object: str = Field(default="refund", description="Always 'refund'.")
    amount: int = Field(..., ge=0, description="Amount refunded in the smallest currency unit.")
    balance_transaction: Optional[str] = Field(default=None, description="Balance impact ID (txn_...).")
    charge: Optional[str] = Field(default=None, description="Charge that was refunded.")
    created: int = Field(default=0, ge=0, description="Unix seconds timestamp of creation.")
    currency: str = Field(default="usd", description="Lowercase ISO currency code.")
    destination_details: Optional[Dict[str, object]] = Field(default=None, description="Destination details.")
    failure_reason: Optional[str] = Field(default=None, description="Why the refund failed.")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata.")
    payment_intent: Optional[str] = Field(default=None, description="Refunded PaymentIntent ID.")
    reason: Optional[str] = Field(default=None, description="Reason for the refund.")
    receipt_number: Optional[str] = Field(default=None, description="Receipt number.")
    source_transfer_reversal: Optional[dict] = Field(default=None, description="Connect source transfer reversal.")
    status: str = Field(default="pending", description="pending | requires_action | succeeded | failed | canceled.")
    transfer_reversal: Optional[dict] = Field(default=None, description="Connect transfer reversal.")


class Evidence(BaseModel):
    """Evidence fields available when responding to a dispute."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    access_activity_log: Optional[str] = Field(default=None, description="Access activity log.")
    billing_address: Optional[str] = Field(default=None, description="Billing address.")
    cancellation_policy: Optional[str] = Field(default=None, description="Cancellation policy.")
    cancellation_policy_disclosure: Optional[str] = Field(default=None, description="Cancellation policy disclosure.")
    cancellation_rebuttal: Optional[str] = Field(default=None, description="Cancellation rebuttal.")
    customer_communication: Optional[str] = Field(default=None, description="Customer communication.")
    customer_email_address: Optional[str] = Field(default=None, description="Customer email address.")
    customer_name: Optional[str] = Field(default=None, description="Customer name.")
    customer_purchase_ip: Optional[str] = Field(default=None, description="Customer purchase IP.")
    customer_signature: Optional[str] = Field(default=None, description="Customer signature.")
    duplicate_charge_documentation: Optional[str] = Field(default=None, description="Duplicate charge documentation.")
    duplicate_charge_explanation: Optional[str] = Field(default=None, description="Duplicate charge explanation.")
    duplicate_charge_id: Optional[str] = Field(default=None, description="Duplicate charge ID.")
    product_description: Optional[str] = Field(default=None, description="Product description.")
    receipt: Optional[str] = Field(default=None, description="Receipt.")
    refund_policy: Optional[str] = Field(default=None, description="Refund policy.")
    refund_policy_disclosure: Optional[str] = Field(default=None, description="Refund policy disclosure.")
    refund_refusal_explanation: Optional[str] = Field(default=None, description="Refund refusal explanation.")
    service_date: Optional[str] = Field(default=None, description="Service date.")
    service_documentation: Optional[str] = Field(default=None, description="Service documentation.")
    shipping_address: Optional[str] = Field(default=None, description="Shipping address.")
    shipping_carrier: Optional[str] = Field(default=None, description="Shipping carrier.")
    shipping_date: Optional[str] = Field(default=None, description="Shipping date.")
    shipping_documentation: Optional[str] = Field(default=None, description="Shipping documentation.")
    shipping_tracking_number: Optional[str] = Field(default=None, description="Shipping tracking number.")
    uncategorized_file: Optional[str] = Field(default=None, description="Uncategorized file.")
    uncategorized_text: Optional[str] = Field(default=None, description="Uncategorized text.")


class Dispute(BaseModel):
    """A dispute occurs when a customer questions a charge with their card issuer."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(..., description="Unique identifier, 'du_' + alphanumeric.")
    object: str = Field(default="dispute", description="Always 'dispute'.")
    amount: int = Field(..., ge=0, description="Disputed amount in the smallest currency unit.")
    balance_transactions: List[str] = Field(default_factory=list, description="Balance impact list.")
    charge: Optional[str] = Field(default=None, description="Disputed charge ID.")
    created: int = Field(default=0, ge=0, description="Unix seconds timestamp of creation.")
    currency: str = Field(default="usd", description="Lowercase ISO currency code.")
    evidence: Evidence = Field(default_factory=Evidence, description="Evidence for response.")
    evidence_details: Dict[str, object] = Field(
        default_factory=lambda: {"due_by": 0, "has_evidence": False, "past_due": False, "submission_count": 0},
        description="Response deadline and status.",
    )
    is_charge_refundable: bool = Field(default=True, description="Whether the charge can be refunded.")
    livemode: bool = Field(default=False, description="Test mode flag.")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value metadata.")
    payment_intent: Optional[str] = Field(default=None, description="Disputed PaymentIntent ID.")
    reason: Optional[str] = Field(default=None, description="Cardholder's stated reason.")
    status: str = Field(default="needs_response", description="Dispute state.")


class EventRequest(BaseModel):
    """The originating request recorded on an event."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(default="", description="Request ID (req_...).")
    idempotency_key: Optional[str] = Field(default=None, description="Idempotency key used for the request.")


class EventData(BaseModel):
    """The payload of a webhook event."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    object: Dict[str, object] = Field(default_factory=dict, description="Snapshot of the changed resource.")
    previous_attributes: Optional[Dict[str, object]] = Field(default=None, description="Previous attribute values that changed.")


class Event(BaseModel):
    """A webhook snapshot of an object change."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(..., description="Unique identifier, 'evt_' + alphanumeric.")
    object: str = Field(default="event", description="Always 'event'.")
    api_version: str = Field(default="2025-03-31.basil", description="API version.")
    created: int = Field(default=0, ge=0, description="Unix seconds timestamp of emission.")
    data: EventData = Field(default_factory=EventData, description="Event payload.")
    livemode: bool = Field(default=False, description="Test mode flag.")
    pending_webhooks: int = Field(default=0, ge=0, description="Pending webhook deliveries.")
    request: EventRequest = Field(default_factory=EventRequest, description="Originating request.")
    type: str = Field(..., description="Event type, e.g. payment_intent.succeeded.")


class BalanceTransaction(BaseModel):
    """The impact of a charge or refund on the account balance."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: str = Field(..., description="Unique identifier, 'txn_' + alphanumeric.")
    object: str = Field(default="balance_transaction", description="Always 'balance_transaction'.")
    amount: int = Field(..., description="Signed impact in the smallest currency unit.")
    currency: str = Field(default="usd", description="Lowercase ISO currency code.")
    created: int = Field(default=0, ge=0, description="Unix seconds timestamp.")
    description: Optional[str] = Field(default=None, description="Optional description.")
    fee: int = Field(default=0, ge=0, description="Fee in the smallest currency unit.")
    net: int = Field(default=0, description="amount - fee.")
    status: str = Field(default="available", description="pending | available.")
    type: str = Field(default="charge", description="charge | refund | payout | other.")


class PendingAction(BaseModel):
    """A scheduled deterministic transition processed by advance_time."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    action_type: str = Field(..., description="Type of scheduled transition.")
    due_time: int = Field(..., ge=0, description="Unix seconds when the transition is due.")
    seq: int = Field(default=0, ge=0, description="Insertion order used for deterministic processing.")
    payment_intent_id: Optional[str] = Field(default=None, description="Target PaymentIntent ID.")
    charge_id: Optional[str] = Field(default=None, description="Target Charge ID.")
    refund_id: Optional[str] = Field(default=None, description="Target Refund ID.")
    dispute_id: Optional[str] = Field(default=None, description="Target Dispute ID.")
    result: Optional[str] = Field(default=None, description="Result to apply when the transition fires.")


class StripeState(BaseModel):
    """Top-level scenario model holding the complete Stripe simulation state."""
    model_config = ConfigDict(arbitrary_types_allowed=True)

    api_version: str = Field(default="2025-03-31.basil", description="API version served by the simulation.")
    current_time: int = Field(default=1680800000, ge=0, description="Simulated Unix seconds; advances via advance_time.")
    id_counters: Dict[str, int] = Field(default_factory=dict, description="Per-prefix counters used to mint deterministic IDs.")
    customers: Dict[str, Customer] = Field(default_factory=dict, description="Customers keyed by ID.")
    payment_methods: Dict[str, PaymentMethod] = Field(default_factory=dict, description="PaymentMethods keyed by ID.")
    payment_intents: Dict[str, PaymentIntent] = Field(default_factory=dict, description="PaymentIntents keyed by ID.")
    charges: Dict[str, Charge] = Field(default_factory=dict, description="Charges keyed by ID.")
    refunds: Dict[str, Refund] = Field(default_factory=dict, description="Refunds keyed by ID.")
    disputes: Dict[str, Dispute] = Field(default_factory=dict, description="Disputes keyed by ID.")
    events: Dict[str, Event] = Field(default_factory=dict, description="Webhook Events keyed by ID.")
    balance_transactions: Dict[str, BalanceTransaction] = Field(default_factory=dict, description="BalanceTransactions keyed by ID.")
    pending_actions: List[PendingAction] = Field(default_factory=list, description="Scheduled asynchronous transitions.")
    payment_method_behaviors: Dict[str, str] = Field(default_factory=dict, description="Card outcome behavior keyed by payment method ID.")
    confirmation_counts: Dict[str, int] = Field(default_factory=dict, description="Confirmation attempt counts keyed by PaymentIntent ID.")
    authenticated_payment_intents: Dict[str, bool] = Field(default_factory=dict, description="PaymentIntents whose 3DS auth already completed.")


DATABASE_SCHEMA = [
    Address,
    Shipping,
    InvoiceSettings,
    Customer,
    BillingDetails,
    CardChecks,
    CardNetworks,
    ThreeDSecureUsage,
    Card,
    PaymentMethod,
    PaymentIntent,
    Charge,
    Refund,
    Evidence,
    Dispute,
    EventRequest,
    EventData,
    Event,
    BalanceTransaction,
    PendingAction,
    StripeState,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class StripePayments:
    """Deterministic test-mode simulation of the Stripe Payments REST API."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = StripeState(**config)

    # ------------------------------------------------------------------
    # Deterministic helpers
    # ------------------------------------------------------------------

    def _err(self, type_: str, code: str, message: str, decline_code: Optional[str] = None,
             charge: Optional[str] = None, payment_intent: Optional[dict] = None) -> dict:
        """Build a Stripe error envelope."""
        error: dict = {"type": type_, "code": code, "message": message}
        if decline_code is not None:
            error["decline_code"] = decline_code
        if charge is not None:
            error["charge"] = charge
        if payment_intent is not None:
            error["payment_intent"] = payment_intent
        return {"error": error}

    def _missing(self, resource: str, id_: str) -> dict:
        """Build a resource_missing error envelope."""
        return self._err("invalid_request_error", "resource_missing", f"No such {resource}: {id_}")

    def _next_id(self, prefix: str) -> str:
        """Mint the next deterministic ID for a resource prefix."""
        counter = self.config.id_counters.get(prefix, 0) + 1
        self.config.id_counters[prefix] = counter
        return f"{prefix}_{self._encode_id(counter)}"

    @staticmethod
    def _encode_id(counter: int) -> str:
        """Encode a counter as a base-62 alphanumeric string."""
        if counter == 0:
            return "0"
        out: List[str] = []
        n = counter
        while n > 0:
            n, rem = divmod(n, 62)
            out.append(ALPHABET[rem])
        return "".join(reversed(out))

    @staticmethod
    def _seed_from_str(value: str) -> int:
        """Deterministic FNV-1a hash of a string (not Python's salted hash)."""
        h = 2166136261
        for ch in value:
            h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
        return h

    @staticmethod
    def _lcg_str(seed: int, length: int, alphabet: str = ALPHABET) -> str:
        """Deterministic pseudo-random-looking string from a seed."""
        x = seed
        out: List[str] = []
        for _ in range(length):
            x = (x * 1103515245 + 12345) & 0x7FFFFFFF
            out.append(alphabet[x % len(alphabet)])
        return "".join(out)

    def _invoice_prefix(self, counter: int) -> str:
        """Deterministic 8-char uppercase alphanumeric invoice prefix."""
        x = counter * 2654435761
        out: List[str] = []
        for _ in range(8):
            x = (x * 1103515245 + 12345) & 0x7FFFFFFF
            out.append(ALNUM_UPPER[x % 36])
        return "".join(out)

    def _fingerprint(self, number: str) -> str:
        """Deterministic 16-char card fingerprint derived from the card number."""
        h = 2166136261
        for ch in number:
            h = ((h ^ ord(ch)) * 16777619) & 0xFFFFFFFF
        out: List[str] = []
        for _ in range(16):
            h = (h * 1103515245 + 12345) & 0x7FFFFFFF
            out.append(ALPHABET[h % 62])
        return "".join(out)

    @staticmethod
    def _luhn_valid(number: str) -> bool:
        """Validate a card number with the Luhn algorithm."""
        total = 0
        for i, ch in enumerate(reversed(number)):
            d = int(ch)
            if i % 2 == 1:
                d *= 2
                if d > 9:
                    d -= 9
            total += d
        return total % 10 == 0

    @staticmethod
    def _brand_for_number(number: str) -> str:
        """Resolve the card brand from the card number."""
        if number.startswith("4"):
            return "visa"
        if number.startswith(("34", "37")):
            return "amex"
        if number.startswith("62"):
            return "unionpay"
        if number.startswith("60") or number.startswith("65") or (
                len(number) >= 3 and number[:3] in ("644", "645", "646", "647", "648", "649")):
            return "discover"
        if number.startswith(("300", "301", "302", "303", "304", "305", "36", "38", "39")):
            return "diners"
        if number.startswith("35") and len(number) >= 4 and 3528 <= int(number[:4]) <= 3589:
            return "jcb"
        if number.startswith("2221") or (
                len(number) >= 6 and 222100 <= int(number[:6]) <= 272099) or (
                len(number) >= 2 and 51 <= int(number[:2]) <= 55):
            return "mastercard"
        return "unknown"

    @staticmethod
    def _ymd(ts: int):
        """Convert a Unix timestamp to (year, month, day)."""
        days = ts // 86400
        z = days + 719468
        era = (z if z >= 0 else z - 146096) // 146097
        doe = z - era * 146097
        yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
        y = yoe + era * 400
        doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
        mp = (5 * doy + 2) // 153
        d = doy - (153 * mp + 2) // 5 + 1
        m = mp + 3 if mp < 10 else mp - 9
        y = y + 1 if m <= 2 else y
        return y, m, d

    def _validate_metadata(self, metadata: Optional[dict]) -> Optional[dict]:
        """Validate metadata constraints; returns an error envelope or None."""
        if metadata is None:
            return None
        if not isinstance(metadata, dict):
            return self._err("invalid_request_error", "invalid_request_error", "Metadata must be an object.")
        if len(metadata) > 50:
            return self._err("invalid_request_error", "invalid_request_error", "You cannot provide more than 50 metadata keys.")
        for key, value in metadata.items():
            if len(key) > 40:
                return self._err("invalid_request_error", "invalid_request_error", "Metadata key is too long (max 40 characters).")
            if "[" in key or "]" in key:
                return self._err("invalid_request_error", "invalid_request_error", "Metadata key cannot contain '[' or ']'.")
            if value is not None and len(str(value)) > 500:
                return self._err("invalid_request_error", "invalid_request_error", "Metadata value is too long (max 500 characters).")
        return None

    def _validate_statement_descriptor(self, descriptor: Optional[str]) -> Optional[dict]:
        """Validate statement descriptor constraints; returns an error envelope or None."""
        if descriptor is None:
            return None
        if not isinstance(descriptor, str):
            return self._err("invalid_request_error", "invalid_request_error", "Statement descriptor must be a string.")
        if len(descriptor) > 22:
            return self._err("invalid_request_error", "invalid_request_error", "Statement descriptor is too long (max 22 characters).")
        for ch in "<>\"'*":
            if ch in descriptor:
                return self._err("invalid_request_error", "invalid_request_error", "Statement descriptor contains forbidden characters.")
        if descriptor.isdigit():
            return self._err("invalid_request_error", "invalid_request_error", "Statement descriptor cannot be all digits.")
        return None

    def _validate_amount(self, amount: Optional[int], currency: Optional[str]) -> Optional[dict]:
        """Validate an amount/currency pair; returns an error envelope or None."""
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            return self._err("invalid_request_error", "invalid_request_error", "Amount must be a positive integer.")
        if currency not in SUPPORTED_CURRENCIES:
            return self._err("invalid_request_error", "invalid_request_error", f"Invalid currency: {currency}")
        if amount < MIN_AMOUNT:
            return self._err("invalid_request_error", "amount_too_small", f"Amount must be at least $0.50 {currency}.")
        if amount > MAX_AMOUNT:
            return self._err("invalid_request_error", "amount_too_large", "Amount must be no more than 8 digits.")
        return None

    @staticmethod
    def _passes_created(created_ts: int, filters: Optional[dict]) -> bool:
        """Apply a created[gt/gte/lt/lte] filter to a timestamp."""
        if not isinstance(filters, dict):
            return True
        for key, val in filters.items():
            if key == "gt" and not (created_ts > val):
                return False
            if key == "gte" and not (created_ts >= val):
                return False
            if key == "lt" and not (created_ts < val):
                return False
            if key == "lte" and not (created_ts <= val):
                return False
        return True

    # ------------------------------------------------------------------
    # Internal resource helpers
    # ------------------------------------------------------------------

    def _build_billing_details(self, billing_details: Optional[dict]) -> BillingDetails:
        """Build a BillingDetails model from a user-supplied dict."""
        if not isinstance(billing_details, dict):
            return BillingDetails()
        addr = None
        if isinstance(billing_details.get("address"), dict):
            addr = Address(**billing_details["address"])
        return BillingDetails(
            address=addr if addr is not None else Address(),
            email=billing_details.get("email"),
            name=billing_details.get("name"),
            phone=billing_details.get("phone"),
        )

    def _get_pm(self, pm_id: str) -> Optional[PaymentMethod]:
        """Return a payment method, materializing pm_card_* tokens on demand."""
        pm = self.config.payment_methods.get(pm_id)
        if pm is not None:
            return pm
        if isinstance(pm_id, str) and pm_id.startswith("pm_card_"):
            return self._materialize_token(pm_id)
        return None

    def _materialize_token(self, pm_id: str) -> Optional[PaymentMethod]:
        """Materialize a prepackaged test payment method."""
        if pm_id not in PM_TOKEN_MAP:
            return None
        number, brand_override, funding_override = PM_TOKEN_MAP[pm_id]
        behavior = CARD_BEHAVIORS.get(number, "success")
        brand = brand_override or self._brand_for_number(number)
        last4 = number[-4:]
        funding = funding_override or ("debit" if number in ("4000056655665556", "5200828282828210") else "credit")
        three_d_supported = behavior.startswith("3ds") or brand != "amex"
        current_year = self._ymd(self.config.current_time)[0]
        pm = PaymentMethod(
            id=pm_id,
            card=Card(
                brand=brand,
                checks=CardChecks(cvc_check="unchecked"),
                country="US",
                exp_month=12,
                exp_year=current_year + 5,
                fingerprint=self._fingerprint(number),
                funding=funding,
                last4=last4,
                networks=CardNetworks(available=[brand], preferred=None),
                three_d_secure_usage=ThreeDSecureUsage(supported=three_d_supported),
            ),
            created=self.config.current_time,
            type="card",
        )
        self.config.payment_methods[pm_id] = pm
        self.config.payment_method_behaviors[pm_id] = behavior
        return pm

    def _behavior_for(self, pm_id: Optional[str]) -> str:
        """Look up the registered card outcome behavior for a payment method."""
        if pm_id is None:
            return "success"
        return self.config.payment_method_behaviors.get(pm_id, "success")

    def _mint_balance_transaction(self, type_: str, amount: int, currency: str, description: Optional[str]) -> str:
        """Mint a balance transaction and return its ID."""
        txn_id = self._next_id("txn")
        status = "available" if type_ == "charge" else "pending"
        txn = BalanceTransaction(
            id=txn_id,
            amount=amount,
            currency=currency,
            created=self.config.current_time,
            description=description,
            fee=0,
            net=amount,
            status=status,
            type=type_,
        )
        self.config.balance_transactions[txn_id] = txn
        return txn_id

    def _emit_event(self, type_: str, data_object: dict, previous_attributes: Optional[dict] = None) -> Event:
        """Record a webhook event snapshot."""
        evt_id = self._next_id("evt")
        req_id = self._next_id("req")
        event = Event(
            id=evt_id,
            created=self.config.current_time,
            data={"object": data_object, "previous_attributes": previous_attributes},
            request={"id": req_id, "idempotency_key": None},
            type=type_,
        )
        self.config.events[evt_id] = event
        return event

    def _schedule(self, action_type: str, due_time: int, result: Optional[str] = None,
                  payment_intent_id: Optional[str] = None, charge_id: Optional[str] = None,
                  refund_id: Optional[str] = None, dispute_id: Optional[str] = None) -> None:
        """Schedule a deterministic asynchronous transition."""
        action = PendingAction(
            action_type=action_type,
            due_time=due_time,
            seq=len(self.config.pending_actions),
            payment_intent_id=payment_intent_id,
            charge_id=charge_id,
            refund_id=refund_id,
            dispute_id=dispute_id,
            result=result,
        )
        self.config.pending_actions.append(action)

    @staticmethod
    def _pi_snapshot(pi: PaymentIntent) -> dict:
        """Full PaymentIntent snapshot."""
        return pi.model_dump()

    @staticmethod
    def _pi_error_snapshot(pi: PaymentIntent) -> dict:
        """Compact PaymentIntent snapshot embedded in decline error envelopes."""
        return {
            "id": pi.id,
            "object": pi.object,
            "status": pi.status,
            "amount": pi.amount,
            "currency": pi.currency,
            "last_payment_error": pi.last_payment_error,
            "latest_charge": pi.latest_charge,
        }

    @staticmethod
    def _calculated_descriptor(pi: PaymentIntent) -> str:
        """Compute the final statement descriptor for a charge."""
        if pi.statement_descriptor:
            return pi.statement_descriptor
        if pi.statement_descriptor_suffix:
            return f"Stripe *{pi.statement_descriptor_suffix}"
        return "Stripe"

    def _create_charge_for_pi(self, pi: PaymentIntent, pm: PaymentMethod, status: str = "succeeded",
                              captured: bool = True, amount_captured: int = 0, mint_balance: bool = True,
                              failure_code: Optional[str] = None,
                              failure_message: Optional[str] = None) -> Charge:
        """Create a Charge object for a PaymentIntent confirmation attempt."""
        ch_id = self._next_id("ch")
        behavior = self._behavior_for(pm.id)
        balance_txn = None
        if mint_balance and status == "succeeded":
            balance_txn = self._mint_balance_transaction("charge", amount_captured if amount_captured else pi.amount, pi.currency, None)

        checks = {"address_line1_check": None, "address_postal_code_check": None, "cvc_check": None}
        if behavior == "success:cvc_fail":
            checks["cvc_check"] = "fail"
        if behavior == "success:postal_fail":
            checks["address_postal_code_check"] = "fail"

        if status == "failed":
            outcome = {
                "network_status": "declined_by_network",
                "reason": None,
                "risk_level": "normal",
                "risk_score": 32,
                "seller_message": failure_message or "Your card was declined.",
                "type": "authorized",
            }
        elif behavior == "highest_risk":
            outcome = {
                "network_status": "approved_by_network",
                "reason": None,
                "risk_level": "highest",
                "risk_score": 99,
                "seller_message": "Payment complete.",
                "type": "manual",
            }
        else:
            outcome = {
                "network_status": "approved_by_network",
                "reason": None,
                "risk_level": "normal",
                "risk_score": 32,
                "seller_message": "Payment complete.",
                "type": "authorized",
            }

        pmd = {
            "type": "card",
            "card": {
                "brand": pm.card.brand,
                "checks": checks,
                "country": pm.card.country,
                "exp_month": pm.card.exp_month,
                "exp_year": pm.card.exp_year,
                "fingerprint": pm.card.fingerprint,
                "funding": pm.card.funding,
                "last4": pm.card.last4,
                "network": pm.card.brand,
                "three_d_secure": None,
                "wallet": None,
            },
        }

        charge = Charge(
            id=ch_id,
            amount=pi.amount,
            amount_captured=amount_captured,
            amount_refunded=0,
            balance_transaction=balance_txn,
            billing_details=BillingDetails(
                address=pm.billing_details.address,
                email=pm.billing_details.email,
                name=pm.billing_details.name,
                phone=pm.billing_details.phone,
            ),
            calculated_statement_descriptor=self._calculated_descriptor(pi),
            captured=captured,
            created=self.config.current_time,
            currency=pi.currency,
            customer=pi.customer,
            description=pi.description,
            disputed=False,
            failure_code=failure_code,
            failure_message=failure_message,
            fraud_details={},
            livemode=False,
            metadata=dict(pi.metadata),
            outcome=outcome,
            paid=(status == "succeeded"),
            payment_intent=pi.id,
            payment_method=pm.id,
            payment_method_details=pmd,
            receipt_email=pi.receipt_email,
            receipt_number=None,
            receipt_url=None,
            refunded=False,
            status=status,
            statement_descriptor=pi.statement_descriptor,
            statement_descriptor_suffix=pi.statement_descriptor_suffix,
        )
        self.config.charges[ch_id] = charge
        return charge

    def _refund_destination_details(self, refund_id: str) -> dict:
        """Deterministic destination_details for a card refund."""
        seed = self._seed_from_str(refund_id)
        reference = str(seed % 10**12).zfill(12)
        return {
            "type": "card",
            "card": {
                "reference": reference,
                "reference_status": "available",
                "reference_type": "acquirer_reference_number",
                "type": "refund",
            },
        }

    def _create_refund_internal(self, charge_id: str, amount: int, reason: Optional[str], metadata: dict) -> Refund:
        """Create a Refund, increment the charge balance, and emit refund events."""
        charge = self.config.charges[charge_id]
        re_id = self._next_id("re")
        txn_id = self._mint_balance_transaction("refund", -amount, charge.currency, None)
        pm_behavior = self._behavior_for(charge.payment_method)
        is_async_success = pm_behavior == "async_refund:succeeded"
        is_async_failure = pm_behavior == "async_refund:failed"
        status = "pending" if is_async_success else "succeeded"

        refund = Refund(
            id=re_id,
            amount=amount,
            balance_transaction=txn_id,
            charge=charge_id,
            created=self.config.current_time,
            currency=charge.currency,
            destination_details=self._refund_destination_details(re_id),
            metadata=metadata,
            payment_intent=charge.payment_intent,
            reason=reason,
            status=status,
        )
        self.config.refunds[re_id] = refund

        old_refunded = charge.amount_refunded
        charge.amount_refunded += amount
        if charge.amount_refunded >= charge.amount:
            charge.refunded = True

        self._emit_event("refund.created", refund.model_dump())
        if is_async_success:
            self._schedule("async_refund", self.config.current_time + REFUND_DELAY, refund_id=re_id, result="succeeded")
        elif is_async_failure:
            self._emit_event("refund.updated", refund.model_dump(), {"status": "succeeded"})
            self._schedule("async_refund", self.config.current_time + REFUND_DELAY, refund_id=re_id, result="failed")
        else:
            self._emit_event("refund.updated", refund.model_dump())
            if charge.refunded:
                self._emit_event("charge.refunded", charge.model_dump(), {
                    "amount_refunded": old_refunded,
                    "refunded": old_refunded >= charge.amount,
                })
        return refund

    def _create_dispute_for_charge(self, charge: Charge, reason_key: str) -> Dispute:
        """Create a Dispute for a charge paid with a dispute-triggering card."""
        du_id = self._next_id("du")
        is_inquiry = reason_key == "inquiry"
        reason_map = {
            "fraudulent": "fraudulent",
            "product_not_received": "product_not_received",
            "inquiry": "general",
        }
        status = "warning_needs_response" if is_inquiry else "needs_response"
        dispute = Dispute(
            id=du_id,
            amount=charge.amount_captured or charge.amount,
            charge=charge.id,
            created=self.config.current_time,
            currency=charge.currency,
            evidence_details={
                "due_by": self.config.current_time + SEVEN_DAYS,
                "has_evidence": False,
                "past_due": False,
                "submission_count": 0,
            },
            payment_intent=charge.payment_intent,
            reason=reason_map.get(reason_key, "general"),
            status=status,
        )
        self.config.disputes[du_id] = dispute
        charge.disputed = True
        self._emit_event("charge.dispute.created", dispute.model_dump())
        return dispute

    def _attach_pm_to_customer_internal(self, pm: PaymentMethod, customer_id: str, emit_event: bool = True) -> PaymentMethod:
        """Set a payment method's customer and emit payment_method.attached."""
        old = pm.customer
        pm.customer = customer_id
        if emit_event and old != customer_id:
            self._emit_event("payment_method.attached", pm.model_dump(), {"customer": old})
        return pm

    def _build_next_action(self, pi: PaymentIntent, use_stripe_sdk: bool, return_url: Optional[str]) -> dict:
        """Build the next_action payload for a 3DS-requiring confirmation."""
        seed = self._seed_from_str(pi.id)
        if use_stripe_sdk:
            return {
                "type": "use_stripe_sdk",
                "use_stripe_sdk": {
                    "type": "three_d_secure_redirect",
                    "stripe_js": "https://js.stripe.com/v3/three_d_secure_2/",
                    "source": "src_" + self._lcg_str(seed, 8),
                },
            }
        return {
            "type": "redirect_to_url",
            "redirect_to_url": {
                "url": "https://hooks.stripe.com/redirect/authenticate/" + self._lcg_str(seed + 7, 16),
                "return_url": return_url or "https://www.example.com",
            },
        }

    def _decline_confirm(self, pi: PaymentIntent, pm: PaymentMethod, decline_code: Optional[str],
                         code: str, message: str) -> dict:
        """Handle a declined confirmation: fail the charge and return the error envelope."""
        old_status = pi.status
        charge = self._create_charge_for_pi(
            pi, pm, status="failed", captured=False, amount_captured=0,
            mint_balance=False, failure_code=code, failure_message=message,
        )
        pi.latest_charge = charge.id
        pi.status = "requires_payment_method"
        error = {"type": "card_error", "code": code, "message": message}
        if decline_code:
            error["decline_code"] = decline_code
        error["charge"] = charge.id
        pi.last_payment_error = dict(error)
        self._emit_event("payment_intent.payment_failed", self._pi_snapshot(pi), {"status": old_status})
        return {"error": dict(error, payment_intent=self._pi_error_snapshot(pi))}

    def _process_confirm(self, pi: PaymentIntent, pm: PaymentMethod, behavior: str,
                         capture: str, return_url: Optional[str], use_stripe_sdk: bool,
                         error_on_requires_action: Optional[bool]) -> dict:
        """Apply a card outcome to a PaymentIntent confirmation attempt."""
        old_status = pi.status

        if behavior.startswith("3ds"):
            if error_on_requires_action:
                pi.status = "requires_payment_method"
                pi.last_payment_error = {
                    "type": "card_error",
                    "code": "authentication_required",
                    "message": "This payment requires authentication.",
                }
                self._emit_event("payment_intent.payment_failed", self._pi_snapshot(pi), {"status": old_status})
                return {"error": {
                    "type": "card_error",
                    "code": "authentication_required",
                    "message": "This payment requires authentication.",
                    "payment_intent": self._pi_error_snapshot(pi),
                }}
            charge = self._create_charge_for_pi(pi, pm, status="pending", captured=False, amount_captured=0, mint_balance=False)
            pi.latest_charge = charge.id
            pi.status = "requires_action"
            pi.next_action = self._build_next_action(pi, use_stripe_sdk, return_url)
            self._emit_event("payment_intent.requires_action", self._pi_snapshot(pi), {"status": old_status})
            result = behavior.split(":", 1)[1] if ":" in behavior else "succeeded"
            self._schedule("complete_3ds", self.config.current_time + AUTH_DELAY, payment_intent_id=pi.id, result=result)
            return self._pi_snapshot(pi)

        if behavior == "radar_blocked":
            return self._decline_confirm(pi, pm, "fraud", "card_declined", DECLINE_MESSAGES["fraud"])
        if behavior == "3ds_lookup_error":
            return self._decline_confirm(pi, pm, "generic_decline", "card_declined", DECLINE_MESSAGES["generic_decline"])
        if behavior.startswith("decline"):
            dc = behavior.split(":", 1)[1]
            return self._decline_confirm(pi, pm, dc, "card_declined", DECLINE_MESSAGES.get(dc, "Your card was declined."))
        if behavior in ("expired_card", "incorrect_cvc", "processing_error", "incorrect_number"):
            return self._decline_confirm(pi, pm, None, behavior, DECLINE_MESSAGES.get(behavior, "Your card was declined."))

        # Success path (including success:cvc_fail, success:postal_fail, highest_risk,
        # dispute:*, and async_refund:* cards).
        if capture == "manual":
            pi.status = "requires_capture"
            pi.amount_capturable = pi.amount
            pi.amount_received = 0
            charge = self._create_charge_for_pi(pi, pm, status="succeeded", captured=False, amount_captured=0, mint_balance=False)
            pi.latest_charge = charge.id
            self._emit_event("charge.succeeded", charge.model_dump())
            self._emit_event("payment_intent.amount_capturable_updated", self._pi_snapshot(pi), {"amount_capturable": 0})
            self._schedule("expire_pi", pi.created + SEVEN_DAYS, payment_intent_id=pi.id)
            return self._pi_snapshot(pi)

        pi.status = "succeeded"
        pi.amount_received = pi.amount
        pi.amount_capturable = 0
        charge = self._create_charge_for_pi(pi, pm, status="succeeded", captured=True, amount_captured=pi.amount, mint_balance=True)
        pi.latest_charge = charge.id
        self._emit_event("charge.succeeded", charge.model_dump())
        self._emit_event("payment_intent.succeeded", self._pi_snapshot(pi), {"status": old_status})
        if pi.setup_future_usage and pi.customer:
            self._attach_pm_to_customer_internal(pm, pi.customer, emit_event=True)
        if behavior.startswith("dispute:"):
            reason = behavior.split(":", 1)[1]
            if reason in ("fraudulent", "product_not_received", "inquiry"):
                self._schedule("create_dispute", self.config.current_time + DISPUTE_DELAY, charge_id=charge.id, result=reason)
        return self._pi_snapshot(pi)

    def _confirm_internal(self, pi_id: str, payment_method: Optional[str] = None, return_url: Optional[str] = None,
                          use_stripe_sdk: bool = False, off_session: Optional[bool] = None,
                          error_on_requires_action: Optional[bool] = None,
                          capture_method: Optional[str] = None, metadata: Optional[dict] = None) -> dict:
        """Shared PaymentIntent confirmation logic."""
        pi = self.config.payment_intents.get(pi_id)
        if pi is None:
            return self._missing("payment_intent", pi_id)
        if pi.status in ("succeeded", "canceled"):
            return self._err("invalid_request_error", "invalid_request_error",
                             f"This PaymentIntent can't be confirmed because it's already {pi.status}.")
        if pi.status == "requires_action":
            return self._pi_snapshot(pi)
        if pi.status == "requires_capture":
            return self._err("invalid_request_error", "invalid_request_error",
                             "This PaymentIntent has already been confirmed.")
        if pi.status == "processing":
            return self._err("invalid_request_error", "invalid_request_error",
                             "This PaymentIntent is already processing.")

        attempts = self.config.confirmation_counts.get(pi_id, 0)
        if attempts >= MAX_CONFIRM_ATTEMPTS:
            self._cancel_pi_internal(pi_id, "abandoned")
            return self._pi_snapshot(self.config.payment_intents[pi_id])

        pm_id = payment_method or pi.payment_method
        if not pm_id:
            return self._err("invalid_request_error", "invalid_request_error", "This PaymentIntent requires a payment method.")
        pm = self._get_pm(pm_id)
        if pm is None:
            return self._missing("payment_method", pm_id)
        if pi.customer and pm.customer is not None and pm.customer != pi.customer:
            return self._err("invalid_request_error", "invalid_request_error",
                             "This PaymentMethod was not attached to this Customer.")

        if metadata is not None:
            err = self._validate_metadata(metadata)
            if err:
                return err
            pi.metadata = metadata
        if capture_method is not None and capture_method not in ("automatic", "automatic_async", "manual"):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid capture_method.")

        self.config.confirmation_counts[pi_id] = attempts + 1
        pi.payment_method = pm.id
        eff_capture = capture_method or pi.capture_method
        behavior = self._behavior_for(pm.id)
        if behavior.startswith("3ds") and self.config.authenticated_payment_intents.get(pi_id, False):
            behavior = "success"
        return self._process_confirm(pi, pm, behavior, eff_capture, return_url, use_stripe_sdk, error_on_requires_action)

    def _cancel_pi_internal(self, pi_id: str, reason: Optional[str]) -> PaymentIntent:
        """Cancel a PaymentIntent, refunding any capturable amount, and emit the event."""
        pi = self.config.payment_intents[pi_id]
        cap = pi.amount_capturable
        pi.status = "canceled"
        pi.canceled_at = self.config.current_time
        pi.cancellation_reason = reason
        pi.amount_capturable = 0
        if cap > 0 and pi.latest_charge:
            charge = self.config.charges.get(pi.latest_charge)
            if charge is not None and charge.amount_refunded < cap:
                self._create_refund_internal(charge.id, cap, None, {})
        self._emit_event("payment_intent.canceled", self._pi_snapshot(pi))
        return pi

    def _process_action(self, action: PendingAction) -> None:
        """Apply one scheduled asynchronous transition."""
        if action.action_type == "complete_3ds":
            self._process_3ds_completion(action)
        elif action.action_type == "async_refund":
            self._process_async_refund(action)
        elif action.action_type == "create_dispute":
            charge = self.config.charges.get(action.charge_id)
            if charge is not None and not charge.disputed:
                self._create_dispute_for_charge(charge, action.result)
        elif action.action_type == "resolve_dispute":
            dispute = self.config.disputes.get(action.dispute_id)
            if dispute is None or dispute.status in ("won", "lost", "warning_closed"):
                return
            old = dispute.status
            dispute.status = action.result
            if action.result == "warning_closed":
                self._emit_event("charge.dispute.closed", dispute.model_dump(), {"status": old})
            else:
                self._emit_event("charge.dispute.updated", dispute.model_dump(), {"status": old})
        elif action.action_type == "expire_pi":
            pi = self.config.payment_intents.get(action.payment_intent_id)
            if pi is not None and pi.status == "requires_capture":
                self._cancel_pi_internal(pi.id, "expired")

    def _process_3ds_completion(self, action: PendingAction) -> None:
        """Complete a simulated 3DS authentication for a PaymentIntent."""
        pi = self.config.payment_intents.get(action.payment_intent_id)
        if pi is None or pi.status != "requires_action":
            return
        charge = self.config.charges.get(pi.latest_charge) if pi.latest_charge else None
        result = action.result

        if result == "succeeded":
            if pi.confirmation_method == "manual":
                pi.status = "requires_confirmation"
                pi.next_action = None
                self.config.authenticated_payment_intents[pi.id] = True
                if charge is not None:
                    charge.status = "failed"
                    charge.paid = False
                    charge.failure_message = "The PaymentIntent was not confirmed after authentication."
            else:
                pi.next_action = None
                if pi.capture_method == "manual":
                    pi.status = "requires_capture"
                    pi.amount_capturable = pi.amount
                    pi.amount_received = 0
                    if charge is not None:
                        charge.status = "succeeded"
                        charge.paid = True
                        charge.captured = False
                        charge.amount_captured = 0
                    if charge is not None:
                        self._emit_event("charge.succeeded", charge.model_dump(), {"status": "pending"})
                    self._emit_event("payment_intent.amount_capturable_updated", self._pi_snapshot(pi), {"amount_capturable": 0})
                    self._schedule("expire_pi", pi.created + SEVEN_DAYS, payment_intent_id=pi.id)
                else:
                    pi.status = "succeeded"
                    pi.amount_received = pi.amount
                    pi.amount_capturable = 0
                    if charge is not None:
                        charge.status = "succeeded"
                        charge.paid = True
                        charge.captured = True
                        charge.amount_captured = pi.amount
                        charge.balance_transaction = self._mint_balance_transaction("charge", pi.amount, pi.currency, None)
                    if charge is not None:
                        self._emit_event("charge.succeeded", charge.model_dump(), {"status": "pending"})
                    self._emit_event("payment_intent.succeeded", self._pi_snapshot(pi), {"status": "requires_action"})
                    if pi.setup_future_usage and pi.customer and pi.payment_method:
                        pm = self._get_pm(pi.payment_method)
                        if pm is not None:
                            self._attach_pm_to_customer_internal(pm, pi.customer, emit_event=True)
                    behavior = self._behavior_for(pi.payment_method)
                    if behavior.startswith("dispute:"):
                        reason = behavior.split(":", 1)[1]
                        if reason in ("fraudulent", "product_not_received", "inquiry"):
                            self._schedule("create_dispute", self.config.current_time + DISPUTE_DELAY, charge_id=charge.id, result=reason)
        else:
            # Decline after successful 3DS (card_declined or insufficient_funds).
            if result == "card_declined":
                decline_code = "generic_decline"
                message = DECLINE_MESSAGES["generic_decline"]
            else:
                decline_code = result
                message = DECLINE_MESSAGES.get(result, "Your card was declined.")
            pi.status = "requires_payment_method"
            pi.next_action = None
            error = {"type": "card_error", "code": "card_declined", "decline_code": decline_code, "message": message}
            if charge is not None:
                error["charge"] = charge.id
                charge.status = "failed"
                charge.paid = False
                charge.failure_code = "card_declined"
                charge.failure_message = message
            pi.last_payment_error = error
            self._emit_event("payment_intent.payment_failed", self._pi_snapshot(pi), {"status": "requires_action"})

    def _process_async_refund(self, action: PendingAction) -> None:
        """Advance an asynchronous refund to its terminal status."""
        refund = self.config.refunds.get(action.refund_id)
        if refund is None or refund.status == "canceled":
            return
        charge = self.config.charges.get(refund.charge) if refund.charge else None
        if action.result == "succeeded":
            refund.status = "succeeded"
            self._emit_event("refund.updated", refund.model_dump(), {"status": "pending"})
            if charge is not None and charge.refunded:
                self._emit_event("charge.refunded", charge.model_dump())
        else:
            refund.status = "failed"
            refund.failure_reason = "expired_or_canceled_card"
            self._emit_event("refund.failed", refund.model_dump(), {"status": "succeeded"})
            if charge is not None:
                charge.amount_refunded -= refund.amount
                if charge.amount_refunded < 0:
                    charge.amount_refunded = 0
                charge.refunded = charge.amount_refunded >= charge.amount

    def _list_envelope_from_models(self, url: str, resource_name: str, models: list,
                                   limit: Optional[int], starting_after: Optional[str],
                                   ending_before: Optional[str]) -> dict:
        """Build a Stripe list envelope from model instances (newest first)."""
        if limit is None:
            limit = 10
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1 or limit > 100:
            return self._err("invalid_request_error", "invalid_request_error", "Invalid limit.")
        if starting_after and ending_before:
            return self._err("invalid_request_error", "invalid_request_error",
                             "You cannot use both starting_after and ending_before.")
        models = sorted(models, key=lambda m: (m.created, m.id), reverse=True)
        ids = [m.id for m in models]
        if starting_after:
            if starting_after not in ids:
                return self._missing(resource_name, starting_after)
            idx = ids.index(starting_after)
            models = models[idx + 1:]
        elif ending_before:
            if ending_before not in ids:
                return self._missing(resource_name, ending_before)
            idx = ids.index(ending_before)
            models = models[:idx]
        has_more = len(models) > limit
        data = [m.model_dump() for m in models[:limit]]
        return {"object": "list", "url": url, "has_more": has_more, "data": data}

    # ------------------------------------------------------------------
    # Customers
    # ------------------------------------------------------------------

    @tool
    def create_customer(self, name: str = None, email: str = None, description: str = None,
                        phone: str = None, address: dict = None, shipping: dict = None,
                        metadata: dict = None, payment_method: str = None, balance: int = None,
                        tax_exempt: str = None) -> dict:
        """Create a Customer.

        Args:
            name: Full name or business name (max 256 chars).
            email: Customer email (max 512 chars).
            description: Arbitrary merchant string.
            phone: Phone number (max 20 chars).
            address: Billing address {line1,line2,city,state,postal_code,country}.
            shipping: Shipping address object.
            metadata: Key-value metadata (max 50 keys).
            payment_method: PaymentMethod ID to attach on create.
            balance: Account balance in the smallest currency unit.
            tax_exempt: none | exempt | reverse.

        Returns:
            The new Customer object, or an error envelope.
        """
        err = self._validate_metadata(metadata)
        if err:
            return err
        if name is not None and len(name) > 256:
            return self._err("invalid_request_error", "invalid_request_error", "Name can be at most 256 characters.")
        if email is not None and len(email) > 512:
            return self._err("invalid_request_error", "invalid_request_error", "Email can be at most 512 characters.")
        if phone is not None and len(phone) > 20:
            return self._err("invalid_request_error", "invalid_request_error", "Phone can be at most 20 characters.")
        if tax_exempt is not None and tax_exempt not in ("none", "exempt", "reverse"):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid tax_exempt value.")
        if balance is not None and (not isinstance(balance, int) or isinstance(balance, bool)):
            return self._err("invalid_request_error", "invalid_request_error", "Balance must be an integer.")

        addr = Address(**address) if isinstance(address, dict) else None
        ship = Shipping(**shipping) if isinstance(shipping, dict) else None

        pm = None
        if payment_method is not None:
            pm = self._get_pm(payment_method)
            if pm is None:
                return self._missing("payment_method", payment_method)
            if pm.customer is not None:
                return self._err("invalid_request_error", "invalid_request_error",
                                 "The payment method is already attached to another customer.")
            if self._behavior_for(pm.id) in ATTACH_FORBIDDEN_BEHAVIORS:
                return self._err("invalid_request_error", "invalid_request_error",
                                 "The card used to create the payment method was declined. You can't attach it to a customer.")

        cid = self._next_id("cus")
        counter = self.config.id_counters["cus"]
        customer = Customer(
            id=cid,
            address=addr,
            balance=balance if balance is not None else 0,
            created=self.config.current_time,
            description=description,
            email=email,
            invoice_prefix=self._invoice_prefix(counter),
            metadata=metadata or {},
            name=name,
            phone=phone,
            shipping=ship,
            tax_exempt=tax_exempt or "none",
        )
        self.config.customers[cid] = customer
        self._emit_event("customer.created", customer.model_dump())
        if pm is not None:
            self._attach_pm_to_customer_internal(pm, cid, emit_event=True)
        return customer.model_dump()

    @tool
    def retrieve_customer(self, id: str) -> dict:
        """Retrieve a Customer by ID.

        Args:
            id: Customer ID (cus_...).

        Returns:
            The Customer object, or a resource_missing error envelope.
        """
        customer = self.config.customers.get(id)
        if customer is None:
            return self._missing("customer", id)
        return customer.model_dump()

    @tool
    def update_customer(self, id: str, name: str = None, email: str = None, description: str = None,
                        phone: str = None, address: dict = None, shipping: dict = None,
                        metadata: dict = None, balance: int = None, tax_exempt: str = None) -> dict:
        """Update a Customer.

        Args:
            id: Customer ID (cus_...).
            name: Full name or business name (max 256 chars).
            email: Customer email (max 512 chars).
            description: Arbitrary merchant string.
            phone: Phone number (max 20 chars).
            address: Billing address {line1,line2,city,state,postal_code,country}.
            shipping: Shipping address object.
            metadata: Key-value metadata (max 50 keys).
            balance: Account balance in the smallest currency unit.
            tax_exempt: none | exempt | reverse.

        Returns:
            The updated Customer object, or an error envelope.
        """
        customer = self.config.customers.get(id)
        if customer is None:
            return self._missing("customer", id)
        err = self._validate_metadata(metadata)
        if err:
            return err
        if name is not None and len(name) > 256:
            return self._err("invalid_request_error", "invalid_request_error", "Name can be at most 256 characters.")
        if email is not None and len(email) > 512:
            return self._err("invalid_request_error", "invalid_request_error", "Email can be at most 512 characters.")
        if phone is not None and len(phone) > 20:
            return self._err("invalid_request_error", "invalid_request_error", "Phone can be at most 20 characters.")
        if tax_exempt is not None and tax_exempt not in ("none", "exempt", "reverse"):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid tax_exempt value.")
        if balance is not None and (not isinstance(balance, int) or isinstance(balance, bool)):
            return self._err("invalid_request_error", "invalid_request_error", "Balance must be an integer.")

        if name is not None:
            customer.name = name
        if email is not None:
            customer.email = email
        if description is not None:
            customer.description = description
        if phone is not None:
            customer.phone = phone
        if address is not None:
            customer.address = Address(**address)
        if shipping is not None:
            customer.shipping = Shipping(**shipping)
        if metadata is not None:
            customer.metadata = metadata
        if balance is not None:
            customer.balance = balance
        if tax_exempt is not None:
            customer.tax_exempt = tax_exempt
        self._emit_event("customer.updated", customer.model_dump())
        return customer.model_dump()

    @tool
    def delete_customer(self, id: str) -> dict:
        """Delete a Customer.

        Args:
            id: Customer ID (cus_...).

        Returns:
            {id, object, deleted}, or a resource_missing error envelope.
        """
        customer = self.config.customers.get(id)
        if customer is None:
            return self._missing("customer", id)
        snapshot = customer.model_dump()
        del self.config.customers[id]
        self._emit_event("customer.deleted", snapshot)
        return {"id": id, "object": "customer", "deleted": True}

    @tool
    def list_customers(self, limit: int = 10, starting_after: str = None, ending_before: str = None,
                       email: str = None, created: dict = None) -> dict:
        """List Customers newest first.

        Args:
            limit: Number of records, 1-100, default 10.
            starting_after: Pagination cursor.
            ending_before: Pagination cursor.
            email: Filter by exact email.
            created: Filter on created timestamp {gt,gte,lt,lte}.

        Returns:
            The list envelope, or an error envelope.
        """
        customers = [c for c in self.config.customers.values()]
        if email is not None:
            customers = [c for c in customers if c.email == email]
        if created is not None:
            customers = [c for c in customers if self._passes_created(c.created, created)]
        return self._list_envelope_from_models("/v1/customers", "customer", customers, limit, starting_after, ending_before)

    # ------------------------------------------------------------------
    # PaymentMethods
    # ------------------------------------------------------------------

    @tool
    def create_payment_method(self, type: str = "card", card: dict = None,
                              billing_details: dict = None, metadata: dict = None) -> dict:
        """Tokenize a card into a PaymentMethod.

        Args:
            type: Payment method type; must be 'card'.
            card: Card hash {number, exp_month, exp_year, cvc}.
            billing_details: Billing details {address, email, name, phone}.
            metadata: Key-value metadata.

        Returns:
            The PaymentMethod object, or an error envelope.
        """
        if type != "card":
            return self._err("invalid_request_error", "invalid_request_error",
                             "Invalid payment method type. Only 'card' is supported.")
        if not isinstance(card, dict):
            return self._err("invalid_request_error", "invalid_request_error", "Missing required param: card.")
        err = self._validate_metadata(metadata)
        if err:
            return err
        number = card.get("number")
        if not isinstance(number, str) or not number:
            return self._err("invalid_request_error", "invalid_request_error", "Missing required param: card[number].")
        if not self._luhn_valid(number):
            return self._err("invalid_request_error", "incorrect_number", "The card number is incorrect.")
        exp_month = card.get("exp_month")
        exp_year = card.get("exp_year")
        if exp_month is None or exp_year is None:
            return self._err("invalid_request_error", "invalid_request_error",
                             "Missing required param: card[exp_month] or card[exp_year].")
        if not isinstance(exp_month, int) or exp_month < 1 or exp_month > 12:
            return self._err("invalid_request_error", "invalid_request_error", "Invalid card expiration month.")
        if not isinstance(exp_year, int):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid card expiration year.")
        if 0 <= exp_year < 100:
            exp_year += 2000
        year, month, _ = self._ymd(self.config.current_time)
        if exp_year < year or (exp_year == year and exp_month < month):
            return self._err("invalid_request_error", "expired_card", "Your card has expired.")

        brand = self._brand_for_number(number)
        cvc = card.get("cvc")
        if cvc is not None:
            expected = 4 if brand == "amex" else 3
            if len(str(cvc)) != expected:
                return self._err("invalid_request_error", "incorrect_cvc", "Your card's security code is incorrect.")

        behavior = CARD_BEHAVIORS.get(number, "success")
        last4 = number[-4:]
        fingerprint = self._fingerprint(number)
        funding = "debit" if number in ("4000056655665556", "5200828282828210") else "credit"
        three_d_supported = behavior.startswith("3ds") or brand != "amex"
        pm_id = self._next_id("pm")

        pm = PaymentMethod(
            id=pm_id,
            billing_details=self._build_billing_details(billing_details),
            card=Card(
                brand=brand,
                checks=CardChecks(cvc_check="unchecked"),
                country="US",
                exp_month=exp_month,
                exp_year=exp_year,
                fingerprint=fingerprint,
                funding=funding,
                last4=last4,
                networks=CardNetworks(available=[brand], preferred=None),
                three_d_secure_usage=ThreeDSecureUsage(supported=three_d_supported),
            ),
            created=self.config.current_time,
            metadata=metadata or {},
            type="card",
        )
        self.config.payment_methods[pm_id] = pm
        self.config.payment_method_behaviors[pm_id] = behavior
        return pm.model_dump()

    @tool
    def retrieve_payment_method(self, id: str) -> dict:
        """Retrieve a PaymentMethod by ID.

        Args:
            id: PaymentMethod ID (pm_... or a pm_card_* token).

        Returns:
            The PaymentMethod object, or a resource_missing error envelope.
        """
        pm = self._get_pm(id)
        if pm is None:
            return self._missing("payment_method", id)
        return pm.model_dump()

    @tool
    def update_payment_method(self, id: str, billing_details: dict = None, metadata: dict = None) -> dict:
        """Update a PaymentMethod.

        Args:
            id: PaymentMethod ID (pm_...).
            billing_details: Billing details {address, email, name, phone}.
            metadata: Key-value metadata.

        Returns:
            The updated PaymentMethod object, or an error envelope.
        """
        pm = self._get_pm(id)
        if pm is None:
            return self._missing("payment_method", id)
        err = self._validate_metadata(metadata)
        if err:
            return err
        if billing_details is not None:
            pm.billing_details = self._build_billing_details(billing_details)
        if metadata is not None:
            pm.metadata = metadata
        return pm.model_dump()

    @tool
    def list_payment_methods(self, type: str = "card", customer: str = None, limit: int = 10,
                             starting_after: str = None, ending_before: str = None) -> dict:
        """List a customer's PaymentMethods newest first.

        Args:
            type: Payment method type to list (default 'card').
            customer: Customer ID whose payment methods to list; required.
            limit: Number of records, 1-100, default 10.
            starting_after: Pagination cursor.
            ending_before: Pagination cursor.

        Returns:
            The list envelope, or an error envelope.
        """
        if customer is None:
            return self._err("invalid_request_error", "invalid_request_error", "customer is required.")
        if customer not in self.config.customers:
            return self._missing("customer", customer)
        pms = [pm for pm in self.config.payment_methods.values() if pm.customer == customer]
        if type is not None:
            pms = [pm for pm in pms if pm.type == type]
        return self._list_envelope_from_models("/v1/payment_methods", "payment_method", pms, limit, starting_after, ending_before)

    @tool
    def attach_payment_method(self, id: str, customer: str) -> dict:
        """Attach a PaymentMethod to a Customer.

        Args:
            id: PaymentMethod ID (pm_...).
            customer: Customer ID to attach to.

        Returns:
            The PaymentMethod with the customer set, or an error envelope.
        """
        pm = self._get_pm(id)
        if pm is None:
            return self._missing("payment_method", id)
        if customer not in self.config.customers:
            return self._missing("customer", customer)
        if pm.customer is not None and pm.customer != customer:
            return self._err("invalid_request_error", "invalid_request_error",
                             "The payment method is already attached to another customer.")
        if self._behavior_for(pm.id) in ATTACH_FORBIDDEN_BEHAVIORS:
            return self._err("invalid_request_error", "invalid_request_error",
                             "The card used to create the payment method was declined. You can't attach it to a customer.")
        self._attach_pm_to_customer_internal(pm, customer, emit_event=True)
        return pm.model_dump()

    @tool
    def detach_payment_method(self, id: str) -> dict:
        """Detach a PaymentMethod from its Customer.

        Args:
            id: PaymentMethod ID (pm_...).

        Returns:
            The PaymentMethod with customer cleared, or a resource_missing error envelope.
        """
        pm = self._get_pm(id)
        if pm is None:
            return self._missing("payment_method", id)
        old = pm.customer
        pm.customer = None
        self._emit_event("payment_method.detached", pm.model_dump(), {"customer": old})
        return pm.model_dump()

    # ------------------------------------------------------------------
    # PaymentIntents
    # ------------------------------------------------------------------

    @tool
    def create_payment_intent(self, amount: int, currency: str, payment_method_types: list = None,
                              automatic_payment_methods: dict = None, capture_method: str = "automatic",
                              confirmation_method: str = "automatic", customer: str = None,
                              description: str = None, metadata: dict = None, receipt_email: str = None,
                              setup_future_usage: str = None, shipping: dict = None,
                              statement_descriptor: str = None, statement_descriptor_suffix: str = None,
                              payment_method: str = None, confirm: bool = False, off_session: bool = None,
                              return_url: str = None, error_on_requires_action: bool = None,
                              use_stripe_sdk: bool = False) -> dict:
        """Create a PaymentIntent.

        Args:
            amount: Amount in the smallest currency unit.
            currency: Lowercase ISO currency code.
            payment_method_types: Allowed payment method types (default ['card']).
            automatic_payment_methods: {enabled, allow_redirects}.
            capture_method: automatic | automatic_async | manual.
            confirmation_method: automatic | manual.
            customer: Owning Customer ID.
            description: Arbitrary string.
            metadata: Key-value metadata.
            receipt_email: Receipt recipient email.
            setup_future_usage: on_session | off_session.
            shipping: Shipping information.
            statement_descriptor: Non-card statement descriptor.
            statement_descriptor_suffix: Card statement suffix.
            payment_method: PaymentMethod ID or pm_card_* token.
            confirm: If true, immediately confirm.
            off_session: Only used when confirm=true.
            return_url: Only used when confirm=true.
            error_on_requires_action: Only used when confirm=true.
            use_stripe_sdk: Only used when confirm=true.

        Returns:
            The PaymentIntent object, or an error envelope.
        """
        if amount is None:
            return self._err("invalid_request_error", "invalid_request_error", "Missing required param: amount.")
        if currency is None:
            return self._err("invalid_request_error", "invalid_request_error", "Missing required param: currency.")
        err = self._validate_amount(amount, currency)
        if err:
            return err
        if capture_method not in ("automatic", "automatic_async", "manual"):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid capture_method.")
        if confirmation_method not in ("automatic", "manual"):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid confirmation_method.")
        if setup_future_usage is not None and setup_future_usage not in ("on_session", "off_session"):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid setup_future_usage.")
        err = self._validate_metadata(metadata)
        if err:
            return err
        err = self._validate_statement_descriptor(statement_descriptor)
        if err:
            return err
        err = self._validate_statement_descriptor(statement_descriptor_suffix)
        if err:
            return err
        if customer is not None and customer not in self.config.customers:
            return self._missing("customer", customer)

        pm = None
        if payment_method is not None:
            pm = self._get_pm(payment_method)
            if pm is None:
                return self._missing("payment_method", payment_method)
            if customer and pm.customer is not None and pm.customer != customer:
                return self._err("invalid_request_error", "invalid_request_error",
                                 "This PaymentMethod was not attached to this Customer.")

        if payment_method_types is not None:
            pm_types = list(payment_method_types)
        elif isinstance(automatic_payment_methods, dict) and automatic_payment_methods.get("enabled"):
            pm_types = ["card", "link"]
        else:
            pm_types = ["card"]

        pi_id = self._next_id("pi")
        counter = self.config.id_counters["pi"]
        secret = f"{pi_id}_secret_{self._lcg_str(counter * 7 + 3, 24)}"
        pi = PaymentIntent(
            id=pi_id,
            amount=amount,
            automatic_payment_methods=automatic_payment_methods,
            capture_method=capture_method,
            client_secret=secret,
            confirmation_method=confirmation_method,
            created=self.config.current_time,
            currency=currency,
            customer=customer,
            description=description,
            metadata=metadata or {},
            payment_method=pm.id if pm is not None else None,
            payment_method_types=pm_types,
            receipt_email=receipt_email,
            setup_future_usage=setup_future_usage,
            shipping=Shipping(**shipping) if isinstance(shipping, dict) else None,
            statement_descriptor=statement_descriptor,
            statement_descriptor_suffix=statement_descriptor_suffix,
            status="requires_payment_method",
        )
        self.config.payment_intents[pi_id] = pi
        self._emit_event("payment_intent.created", self._pi_snapshot(pi))
        if confirm:
            return self._confirm_internal(
                pi_id,
                payment_method=payment_method,
                return_url=return_url,
                use_stripe_sdk=use_stripe_sdk,
                off_session=off_session,
                error_on_requires_action=error_on_requires_action,
                capture_method=None,
                metadata=None,
            )
        return self._pi_snapshot(pi)

    @tool
    def retrieve_payment_intent(self, id: str) -> dict:
        """Retrieve a PaymentIntent by ID.

        Args:
            id: PaymentIntent ID (pi_...).

        Returns:
            The PaymentIntent object, or a resource_missing error envelope.
        """
        pi = self.config.payment_intents.get(id)
        if pi is None:
            return self._missing("payment_intent", id)
        return self._pi_snapshot(pi)

    @tool
    def update_payment_intent(self, id: str, amount: int = None, currency: str = None,
                              description: str = None, metadata: dict = None,
                              payment_method: str = None, receipt_email: str = None,
                              setup_future_usage: str = None, shipping: dict = None,
                              statement_descriptor: str = None,
                              statement_descriptor_suffix: str = None) -> dict:
        """Update a PaymentIntent without confirming.

        Args:
            id: PaymentIntent ID (pi_...).
            amount: New amount in the smallest currency unit.
            currency: New currency code.
            description: Arbitrary string.
            metadata: Key-value metadata.
            payment_method: PaymentMethod to use on the next confirmation.
            receipt_email: Receipt recipient email.
            setup_future_usage: on_session | off_session.
            shipping: Shipping information.
            statement_descriptor: Non-card statement descriptor.
            statement_descriptor_suffix: Card statement suffix.

        Returns:
            The updated PaymentIntent, or an error envelope.
        """
        pi = self.config.payment_intents.get(id)
        if pi is None:
            return self._missing("payment_intent", id)
        if pi.status == "canceled":
            return self._err("invalid_request_error", "invalid_request_error",
                             "This PaymentIntent has already been canceled.")
        if amount is not None:
            err = self._validate_amount(amount, currency or pi.currency)
            if err:
                return err
        if currency is not None and currency not in SUPPORTED_CURRENCIES:
            return self._err("invalid_request_error", "invalid_request_error", f"Invalid currency: {currency}")
        err = self._validate_metadata(metadata)
        if err:
            return err
        err = self._validate_statement_descriptor(statement_descriptor)
        if err:
            return err
        err = self._validate_statement_descriptor(statement_descriptor_suffix)
        if err:
            return err
        if setup_future_usage is not None and setup_future_usage not in ("on_session", "off_session"):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid setup_future_usage.")
        if payment_method is not None:
            pm = self._get_pm(payment_method)
            if pm is None:
                return self._missing("payment_method", payment_method)
            if pi.customer and pm.customer is not None and pm.customer != pi.customer:
                return self._err("invalid_request_error", "invalid_request_error",
                                 "This PaymentMethod was not attached to this Customer.")
            pi.payment_method = pm.id

        if amount is not None:
            pi.amount = amount
        if currency is not None:
            pi.currency = currency
        if description is not None:
            pi.description = description
        if metadata is not None:
            pi.metadata = metadata
        if receipt_email is not None:
            pi.receipt_email = receipt_email
        if setup_future_usage is not None:
            pi.setup_future_usage = setup_future_usage
        if shipping is not None:
            pi.shipping = Shipping(**shipping)
        if statement_descriptor is not None:
            pi.statement_descriptor = statement_descriptor
        if statement_descriptor_suffix is not None:
            pi.statement_descriptor_suffix = statement_descriptor_suffix
        pi.last_payment_error = None
        return self._pi_snapshot(pi)

    @tool
    def list_payment_intents(self, limit: int = 10, starting_after: str = None, ending_before: str = None,
                             customer: str = None, created: dict = None) -> dict:
        """List PaymentIntents newest first.

        Args:
            limit: Number of records, 1-100, default 10.
            starting_after: Pagination cursor.
            ending_before: Pagination cursor.
            customer: Filter by customer ID.
            created: Filter on created timestamp {gt,gte,lt,lte}.

        Returns:
            The list envelope, or an error envelope.
        """
        pis = [pi for pi in self.config.payment_intents.values()]
        if customer is not None:
            pis = [pi for pi in pis if pi.customer == customer]
        if created is not None:
            pis = [pi for pi in pis if self._passes_created(pi.created, created)]
        return self._list_envelope_from_models("/v1/payment_intents", "payment_intent", pis, limit, starting_after, ending_before)

    @tool
    def confirm_payment_intent(self, id: str, payment_method: str = None, return_url: str = None,
                               use_stripe_sdk: bool = False, off_session: bool = None,
                               error_on_requires_action: bool = None, capture_method: str = None,
                               mandate_data: dict = None, metadata: dict = None) -> dict:
        """Attempt payment for a PaymentIntent.

        Args:
            id: PaymentIntent ID (pi_...).
            payment_method: PaymentMethod ID or pm_card_* token.
            return_url: Return URL used in redirect_to_url next_action.
            use_stripe_sdk: True yields use_stripe_sdk next_action.
            off_session: Indicates an off-session payment (accepted for compatibility).
            error_on_requires_action: If true, return authentication_required instead of requires_action.
            capture_method: Overrides capture_method for this confirmation.
            mandate_data: Accepted for compatibility; unused.
            metadata: Metadata for this attempt.

        Returns:
            The resulting PaymentIntent, or an error envelope.
        """
        return self._confirm_internal(
            id,
            payment_method=payment_method,
            return_url=return_url,
            use_stripe_sdk=use_stripe_sdk,
            off_session=off_session,
            error_on_requires_action=error_on_requires_action,
            capture_method=capture_method,
            metadata=metadata,
        )

    @tool
    def cancel_payment_intent(self, id: str, cancellation_reason: str = None) -> dict:
        """Cancel a PaymentIntent.

        Args:
            id: PaymentIntent ID (pi_...).
            cancellation_reason: duplicate | fraudulent | requested_by_customer | abandoned.

        Returns:
            The canceled PaymentIntent, or an error envelope.
        """
        pi = self.config.payment_intents.get(id)
        if pi is None:
            return self._missing("payment_intent", id)
        if pi.status in ("succeeded", "canceled"):
            return self._err("invalid_request_error", "invalid_request_error",
                             "This PaymentIntent can't be canceled because it's already canceled or has succeeded.")
        if cancellation_reason is not None and cancellation_reason not in ("duplicate", "fraudulent", "requested_by_customer", "abandoned"):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid cancellation_reason.")
        self._cancel_pi_internal(id, cancellation_reason)
        return self._pi_snapshot(self.config.payment_intents[id])

    @tool
    def capture_payment_intent(self, id: str, amount_to_capture: int = None,
                               statement_descriptor: str = None, statement_descriptor_suffix: str = None,
                               metadata: dict = None) -> dict:
        """Capture an authorized PaymentIntent.

        Args:
            id: PaymentIntent ID (pi_...).
            amount_to_capture: Amount to capture; defaults to the full capturable amount.
            statement_descriptor: Statement descriptor override.
            statement_descriptor_suffix: Statement descriptor suffix override.
            metadata: Metadata to set on the PaymentIntent.

        Returns:
            The captured PaymentIntent, or an error envelope.
        """
        pi = self.config.payment_intents.get(id)
        if pi is None:
            return self._missing("payment_intent", id)
        if pi.status != "requires_capture":
            return self._err("invalid_request_error", "invalid_request_error",
                             "This PaymentIntent can only be captured if it is in the requires_capture state.")
        err = self._validate_statement_descriptor(statement_descriptor)
        if err:
            return err
        err = self._validate_statement_descriptor(statement_descriptor_suffix)
        if err:
            return err
        err = self._validate_metadata(metadata)
        if err:
            return err
        if amount_to_capture is None:
            amount_to_capture = pi.amount_capturable
        if not isinstance(amount_to_capture, int) or isinstance(amount_to_capture, bool) or amount_to_capture <= 0 or amount_to_capture > pi.amount_capturable:
            return self._err("invalid_request_error", "invalid_request_error",
                             "amount_to_capture must be between 1 and amount_capturable.")

        old_cap = pi.amount_capturable
        pi.amount_capturable = 0
        pi.amount_received = amount_to_capture
        pi.status = "succeeded"
        charge = self.config.charges.get(pi.latest_charge) if pi.latest_charge else None
        if charge is not None:
            charge.captured = True
            charge.amount_captured = amount_to_capture
            charge.balance_transaction = self._mint_balance_transaction("charge", amount_to_capture, pi.currency, None)
        if statement_descriptor is not None:
            pi.statement_descriptor = statement_descriptor
        if statement_descriptor_suffix is not None:
            pi.statement_descriptor_suffix = statement_descriptor_suffix
        if metadata is not None:
            pi.metadata = metadata
        self.config.pending_actions = [
            a for a in self.config.pending_actions
            if not (a.action_type == "expire_pi" and a.payment_intent_id == pi.id)
        ]
        self._emit_event("payment_intent.amount_capturable_updated", self._pi_snapshot(pi), {"amount_capturable": old_cap})
        self._emit_event("payment_intent.succeeded", self._pi_snapshot(pi), {"status": "requires_capture"})
        return self._pi_snapshot(pi)

    # ------------------------------------------------------------------
    # Charges
    # ------------------------------------------------------------------

    @tool
    def retrieve_charge(self, id: str) -> dict:
        """Retrieve a Charge by ID.

        Args:
            id: Charge ID (ch_...).

        Returns:
            The Charge object, or a resource_missing error envelope.
        """
        charge = self.config.charges.get(id)
        if charge is None:
            return self._missing("charge", id)
        return charge.model_dump()

    @tool
    def list_charges(self, customer: str = None, payment_intent: str = None, limit: int = 10,
                     starting_after: str = None, ending_before: str = None, created: dict = None) -> dict:
        """List Charges newest first.

        Args:
            customer: Filter by customer ID.
            payment_intent: Filter by PaymentIntent ID.
            limit: Number of records, 1-100, default 10.
            starting_after: Pagination cursor.
            ending_before: Pagination cursor.
            created: Filter on created timestamp {gt,gte,lt,lte}.

        Returns:
            The list envelope, or an error envelope.
        """
        charges = [c for c in self.config.charges.values()]
        if customer is not None:
            charges = [c for c in charges if c.customer == customer]
        if payment_intent is not None:
            charges = [c for c in charges if c.payment_intent == payment_intent]
        if created is not None:
            charges = [c for c in charges if self._passes_created(c.created, created)]
        return self._list_envelope_from_models("/v1/charges", "charge", charges, limit, starting_after, ending_before)

    # ------------------------------------------------------------------
    # Refunds
    # ------------------------------------------------------------------

    @tool
    def create_refund(self, charge: str = None, payment_intent: str = None, amount: int = None,
                      reason: str = None, metadata: dict = None, instructions_email: str = None) -> dict:
        """Refund a previously successful charge.

        Args:
            charge: Charge ID (ch_...) to refund.
            payment_intent: PaymentIntent ID (pi_...) whose latest charge to refund.
            amount: Amount to refund; defaults to the remaining unrefunded amount.
            reason: duplicate | fraudulent | requested_by_customer.
            metadata: Key-value metadata.
            instructions_email: Instructions email for the customer.

        Returns:
            The Refund object, or an error envelope.
        """
        if (charge is None) == (payment_intent is None):
            return self._err("invalid_request_error", "invalid_request_error",
                             "You must supply exactly one of charge or payment_intent.")
        if charge is None:
            pi = self.config.payment_intents.get(payment_intent)
            if pi is None:
                return self._missing("payment_intent", payment_intent)
            if not pi.latest_charge:
                return self._err("invalid_request_error", "invalid_request_error",
                                 "This PaymentIntent has no charge to refund.")
            charge = pi.latest_charge
        ch = self.config.charges.get(charge)
        if ch is None:
            return self._missing("charge", charge)
        if ch.status != "succeeded" or not ch.captured:
            return self._err("invalid_request_error", "invalid_request_error",
                             "This charge can't be refunded because it hasn't been captured.")
        if reason is not None and reason not in ("duplicate", "fraudulent", "requested_by_customer"):
            return self._err("invalid_request_error", "invalid_request_error", "Invalid refund reason.")
        err = self._validate_metadata(metadata)
        if err:
            return err
        remaining = ch.amount - ch.amount_refunded
        if remaining <= 0:
            return self._err("invalid_request_error", "invalid_request_error", "This charge was already fully refunded.")
        if amount is None:
            amount = remaining
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0 or amount > remaining:
            return self._err("invalid_request_error", "invalid_request_error",
                             "Amount must be positive and no greater than the remaining unrefunded balance.")
        refund = self._create_refund_internal(ch.id, amount, reason, metadata or {})
        return refund.model_dump()

    @tool
    def retrieve_refund(self, id: str) -> dict:
        """Retrieve a Refund by ID.

        Args:
            id: Refund ID (re_...).

        Returns:
            The Refund object, or a resource_missing error envelope.
        """
        refund = self.config.refunds.get(id)
        if refund is None:
            return self._missing("refund", id)
        return refund.model_dump()

    @tool
    def update_refund(self, id: str, metadata: dict = None) -> dict:
        """Update a Refund's metadata.

        Args:
            id: Refund ID (re_...).
            metadata: Key-value metadata.

        Returns:
            The updated Refund object, or an error envelope.
        """
        refund = self.config.refunds.get(id)
        if refund is None:
            return self._missing("refund", id)
        err = self._validate_metadata(metadata)
        if err:
            return err
        if metadata is not None:
            refund.metadata = metadata
        return refund.model_dump()

    @tool
    def list_refunds(self, charge: str = None, payment_intent: str = None, limit: int = 10,
                     starting_after: str = None, ending_before: str = None) -> dict:
        """List Refunds newest first.

        Args:
            charge: Filter by charge ID.
            payment_intent: Filter by PaymentIntent ID.
            limit: Number of records, 1-100, default 10.
            starting_after: Pagination cursor.
            ending_before: Pagination cursor.

        Returns:
            The list envelope, or an error envelope.
        """
        refunds = [r for r in self.config.refunds.values()]
        if charge is not None:
            refunds = [r for r in refunds if r.charge == charge]
        if payment_intent is not None:
            refunds = [r for r in refunds if r.payment_intent == payment_intent]
        return self._list_envelope_from_models("/v1/refunds", "refund", refunds, limit, starting_after, ending_before)

    @tool
    def cancel_refund(self, id: str) -> dict:
        """Cancel a pending refund.

        Args:
            id: Refund ID (re_...).

        Returns:
            The canceled Refund object, or an error envelope.
        """
        refund = self.config.refunds.get(id)
        if refund is None:
            return self._missing("refund", id)
        if refund.status != "pending":
            return self._err("invalid_request_error", "invalid_request_error", "This refund can no longer be canceled.")
        refund.status = "canceled"
        self.config.pending_actions = [
            a for a in self.config.pending_actions
            if not (a.action_type == "async_refund" and a.refund_id == id)
        ]
        charge = self.config.charges.get(refund.charge) if refund.charge else None
        if charge is not None:
            charge.amount_refunded -= refund.amount
            if charge.amount_refunded < 0:
                charge.amount_refunded = 0
            charge.refunded = charge.amount_refunded >= charge.amount
        self._emit_event("refund.updated", refund.model_dump(), {"status": "pending"})
        return refund.model_dump()

    # ------------------------------------------------------------------
    # Disputes
    # ------------------------------------------------------------------

    @tool
    def retrieve_dispute(self, id: str) -> dict:
        """Retrieve a Dispute by ID.

        Args:
            id: Dispute ID (du_...).

        Returns:
            The Dispute object, or a resource_missing error envelope.
        """
        dispute = self.config.disputes.get(id)
        if dispute is None:
            return self._missing("dispute", id)
        return dispute.model_dump()

    @tool
    def update_dispute(self, id: str, evidence: dict = None, submit: bool = True) -> dict:
        """Update dispute evidence and optionally submit it.

        Args:
            id: Dispute ID (du_...).
            evidence: Evidence hash; uncategorized_text drives the simulated outcome
                (winning_evidence, losing_evidence, escalate_inquiry_evidence).
            submit: Whether to submit immediately (default true).

        Returns:
            The updated Dispute object, or an error envelope.
        """
        dispute = self.config.disputes.get(id)
        if dispute is None:
            return self._missing("dispute", id)
        if evidence is not None:
            if not isinstance(evidence, dict):
                return self._err("invalid_request_error", "invalid_request_error", "Evidence must be an object.")
            for key in evidence:
                if key not in Evidence.model_fields:
                    return self._err("invalid_request_error", "invalid_request_error", f"Invalid evidence field: {key}")
            ev = dispute.evidence.model_dump()
            for key, value in evidence.items():
                ev[key] = value
            dispute.evidence = Evidence(**ev)

        if submit:
            old_status = dispute.status
            dispute.evidence_details["has_evidence"] = True
            dispute.evidence_details["submission_count"] += 1
            text = dispute.evidence.uncategorized_text or ""
            is_inquiry = dispute.status.startswith("warning_")
            if is_inquiry and text == "escalate_inquiry_evidence":
                dispute.status = "under_review"
                self._schedule("resolve_dispute", self.config.current_time + DISPUTE_DELAY,
                               dispute_id=dispute.id, result="lost")
            elif is_inquiry:
                dispute.status = "warning_under_review"
                if text == "winning_evidence":
                    result = "warning_closed"
                elif text == "losing_evidence":
                    result = "lost"
                else:
                    result = "warning_closed"
                self._schedule("resolve_dispute", self.config.current_time + DISPUTE_DELAY,
                               dispute_id=dispute.id, result=result)
            else:
                dispute.status = "under_review"
                result = "won" if text == "winning_evidence" else "lost"
                self._schedule("resolve_dispute", self.config.current_time + DISPUTE_DELAY,
                               dispute_id=dispute.id, result=result)
            self._emit_event("charge.dispute.updated", dispute.model_dump(), {"status": old_status})
        return dispute.model_dump()

    @tool
    def list_disputes(self, charge: str = None, payment_intent: str = None, limit: int = 10,
                      starting_after: str = None, ending_before: str = None, created: dict = None) -> dict:
        """List Disputes newest first.

        Args:
            charge: Filter by charge ID.
            payment_intent: Filter by PaymentIntent ID.
            limit: Number of records, 1-100, default 10.
            starting_after: Pagination cursor.
            ending_before: Pagination cursor.
            created: Filter on created timestamp {gt,gte,lt,lte}.

        Returns:
            The list envelope, or an error envelope.
        """
        disputes = [d for d in self.config.disputes.values()]
        if charge is not None:
            disputes = [d for d in disputes if d.charge == charge]
        if payment_intent is not None:
            disputes = [d for d in disputes if d.payment_intent == payment_intent]
        if created is not None:
            disputes = [d for d in disputes if self._passes_created(d.created, created)]
        return self._list_envelope_from_models("/v1/disputes", "dispute", disputes, limit, starting_after, ending_before)

    @tool
    def close_dispute(self, id: str) -> dict:
        """Close an inquiry dispute.

        Args:
            id: Dispute ID (du_...).

        Returns:
            The closed Dispute object, or an error envelope.
        """
        dispute = self.config.disputes.get(id)
        if dispute is None:
            return self._missing("dispute", id)
        if dispute.status != "warning_needs_response":
            return self._err("invalid_request_error", "invalid_request_error", "Only inquiry disputes can be closed.")
        dispute.status = "warning_closed"
        self._emit_event("charge.dispute.closed", dispute.model_dump(), {"status": "warning_needs_response"})
        return dispute.model_dump()

    # ------------------------------------------------------------------
    # Events & Balance
    # ------------------------------------------------------------------

    @tool
    def list_events(self, type: str = None, created: dict = None, limit: int = 10,
                    starting_after: str = None, ending_before: str = None) -> dict:
        """List webhook Events newest first.

        Args:
            type: Filter by exact event type (e.g. payment_intent.succeeded).
            created: Filter on created timestamp {gt,gte,lt,lte}.
            limit: Number of records, 1-100, default 10.
            starting_after: Pagination cursor.
            ending_before: Pagination cursor.

        Returns:
            The list envelope, or an error envelope.
        """
        events = [e for e in self.config.events.values()]
        if type is not None:
            events = [e for e in events if e.type == type]
        if created is not None:
            events = [e for e in events if self._passes_created(e.created, created)]
        return self._list_envelope_from_models("/v1/events", "event", events, limit, starting_after, ending_before)

    @tool
    def retrieve_event(self, id: str) -> dict:
        """Retrieve an Event by ID.

        Args:
            id: Event ID (evt_...).

        Returns:
            The Event object, or a resource_missing error envelope.
        """
        event = self.config.events.get(id)
        if event is None:
            return self._missing("event", id)
        return event.model_dump()

    @tool
    def retrieve_balance_transaction(self, id: str) -> dict:
        """Retrieve a BalanceTransaction by ID.

        Args:
            id: BalanceTransaction ID (txn_...).

        Returns:
            The BalanceTransaction object, or a resource_missing error envelope.
        """
        txn = self.config.balance_transactions.get(id)
        if txn is None:
            return self._missing("balance_transaction", id)
        return txn.model_dump()

    # ------------------------------------------------------------------
    # Simulation clock
    # ------------------------------------------------------------------

    @tool
    def advance_time(self, seconds: int) -> dict:
        """Advance the simulated clock and process due asynchronous transitions.

        This is the environment's replacement for real time passing: 3DS
        challenges complete, async refunds resolve, disputes are created, and
        uncaptured PaymentIntents expire only when the clock is advanced past
        their scheduled due time.

        Args:
            seconds: Number of simulated seconds to advance (non-negative).

        Returns:
            A dict with the new current_time and the list of processed
            transitions, or an error envelope.
        """
        if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds < 0:
            return self._err("invalid_request_error", "invalid_request_error", "Seconds must be a non-negative integer.")
        self.config.current_time += seconds
        processed = []
        while True:
            due = [a for a in self.config.pending_actions if a.due_time <= self.config.current_time]
            if not due:
                break
            due.sort(key=lambda a: (a.due_time, a.seq))
            action = due[0]
            self.config.pending_actions.remove(action)
            self._process_action(action)
            target = action.payment_intent_id or action.charge_id or action.refund_id or action.dispute_id
            processed.append({"type": action.action_type, "target": target, "result": action.result})
        return {"current_time": self.config.current_time, "processed": processed}


TOOL_CLASS = StripePayments
