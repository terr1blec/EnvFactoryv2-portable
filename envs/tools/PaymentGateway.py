"""
PaymentGateway — A payment processing environment modeled on the Stripe API.

Handles the full payment lifecycle: customers, payment methods, payment intents,
charges, refunds, disputes, balance transactions, and fraud detection.
"""

from __future__ import annotations

import re
import hashlib
import math
from typing import Any, Dict, List, Optional, Union

from pydantic import BaseModel, Field, field_validator, model_validator
from typing_extensions import Self

from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Helpers (deterministic, no randomness)
# ---------------------------------------------------------------------------

def _luhn_check(num_str: str) -> bool:
    """Validate card number using the Luhn algorithm."""
    if not num_str.isdigit():
        return False
    digits = [int(d) for d in num_str]
    # Double every second digit from the right
    for i in range(len(digits) - 2, -1, -2):
        d = digits[i] * 2
        digits[i] = d - 9 if d > 9 else d
    return sum(digits) % 10 == 0


def _generate_id(prefix: str, next_id: int) -> str:
    """Deterministically generate an object ID like pi_A1b2C3d4E5f6G7h8."""
    raw = f"{prefix}_{next_id}_stripe"
    h = hashlib.sha256(raw.encode()).hexdigest()[:22]
    # Ensure it has at least 14 alphanumeric characters
    return f"{prefix}_{h}"


def _generate_secret(pi_id: str) -> str:
    """Generate a client_secret for a PaymentIntent."""
    h = hashlib.sha256(f"secret_{pi_id}".encode()).hexdigest()[:16]
    return f"{pi_id}_secret_{h}"


def _generate_receipt_number(charge_id: str) -> str:
    """Generate a receipt number for a charge."""
    h = hashlib.sha256(f"receipt_{charge_id}".encode()).hexdigest()[:12]
    return f"rcpt_{h}"


def _generate_fingerprint(card_number: str) -> str:
    """Generate a unique card fingerprint."""
    h = hashlib.sha256(card_number.encode()).hexdigest()[:16]
    return f"fp_{h}"


def _card_brand(num_str: str) -> str:
    """Determine card brand from the first few digits."""
    # Amex: 34, 37
    if num_str.startswith("34") or num_str.startswith("37"):
        return "amex"
    # Discover: 6011, 65, 622126-622925, 644-649
    if (num_str.startswith("6011") or num_str.startswith("65") or
            (len(num_str) >= 6 and 622126 <= int(num_str[:6]) <= 622925) or
            num_str.startswith("644") or num_str.startswith("645") or
            num_str.startswith("646") or num_str.startswith("647") or
            num_str.startswith("648") or num_str.startswith("649")):
        return "discover"
    # Mastercard: 51-55, 2221-2720
    first_two = int(num_str[:2]) if len(num_str) >= 2 else 0
    first_four = int(num_str[:4]) if len(num_str) >= 4 else 0
    if (51 <= first_two <= 55) or (2221 <= first_four <= 2720):
        return "mastercard"
    # Visa: 4
    if num_str.startswith("4"):
        return "visa"
    # Diners: 300-305, 36, 38, 39
    first_three = int(num_str[:3]) if len(num_str) >= 3 else 0
    if (300 <= first_three <= 305) or num_str.startswith("36") or num_str.startswith("38") or num_str.startswith("39"):
        return "diners"
    # JCB: 3528-3589
    first_four = int(num_str[:4]) if len(num_str) >= 4 else 0
    if 3528 <= first_four <= 3589:
        return "jcb"
    # UnionPay: 62
    if num_str.startswith("62"):
        return "unionpay"
    return "unknown"


def _card_country(num_str: str) -> str:
    """Guess card country based on IIN ranges (simplified)."""
    # US ranges dominate test cards
    return "US"


def _card_funding(num_str: str) -> str:
    """Determine funding type based on known test numbers."""
    known_debit = {
        "4000056655665556",
    }
    if num_str in known_debit:
        return "debit"
    return "credit"


def _generate_timestamp(counter: int) -> int:
    """Deterministic 'unix timestamp' derived from counter."""
    return 1700000000 + counter


def _is_valid_email(email: str) -> bool:
    """Simple email format check."""
    if not email or len(email) > 512:
        return False
    return bool(re.match(r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$', email))


def _validate_statement_descriptor(value: str) -> Optional[str]:
    """Validate statement descriptor. Returns error code or None if valid."""
    if len(value) > 22:
        return "parameter_invalid_integer"  # Too long
    if any(ch in value for ch in '<>\'"*'):
        return "parameter_invalid_integer"  # Restricted chars
    if value.isdigit():
        return "parameter_invalid_integer"  # All digits
    return None


def _validate_metadata(metadata: Dict[str, str]) -> Optional[str]:
    """Validate metadata constraints. Returns error code or None."""
    if len(metadata) > 20:
        return "parameter_invalid_integer"
    for k, v in metadata.items():
        if len(k) > 40:
            return "parameter_invalid_integer"
        if len(v) > 500:
            return "parameter_invalid_integer"
    return None


# ---------------------------------------------------------------------------
# Reference Data
# ---------------------------------------------------------------------------

SUPPORTED_CURRENCIES: Dict[str, bool] = {
    "usd": False, "eur": False, "gbp": False, "jpy": True, "cad": False,
    "aud": False, "chf": False, "cny": False, "sek": False, "nok": False,
    "dkk": False, "nzd": False, "inr": False, "brl": False, "hkd": False,
    "sgd": False, "krw": True, "zar": False, "mxn": False, "try": False,
    "rub": False, "pln": False, "thb": False, "idr": False, "myr": False,
    "php": False, "czk": False, "ils": False, "clp": True, "aed": False,
    "vnd": True,
}

# Card test numbers and their behaviors
CARD_BEHAVIORS: Dict[str, Dict[str, Any]] = {
    "4242424242424242": {"brand": "visa", "funding": "credit", "behavior": "success"},
    "4000056655665556": {"brand": "visa", "funding": "debit", "behavior": "success"},
    "5555555555554444": {"brand": "mastercard", "funding": "credit", "behavior": "success"},
    "2223003122003222": {"brand": "mastercard", "funding": "credit", "behavior": "success"},
    "378282246310005": {"brand": "amex", "funding": "credit", "behavior": "success"},
    "371449635398431": {"brand": "amex", "funding": "credit", "behavior": "success"},
    "6011111111111117": {"brand": "discover", "funding": "credit", "behavior": "success"},
    "4000000000000002": {"brand": "visa", "funding": "credit", "behavior": "card_declined", "decline_code": "generic_decline"},
    "4000000000009995": {"brand": "visa", "funding": "credit", "behavior": "insufficient_funds", "decline_code": "insufficient_funds"},
    "4000000000000069": {"brand": "visa", "funding": "credit", "behavior": "expired_card", "decline_code": "expired_card"},
    "4000000000000127": {"brand": "visa", "funding": "credit", "behavior": "incorrect_cvc", "decline_code": "incorrect_cvc"},
    "4000000000000119": {"brand": "visa", "funding": "credit", "behavior": "processing_error", "decline_code": "processing_error"},
    "4000002760003184": {"brand": "visa", "funding": "credit", "behavior": "requires_action", "decline_code": "authentication_required"},
    "4000008260003178": {"brand": "visa", "funding": "credit", "behavior": "disputed", "decline_code": None},
    "4000000000003220": {"brand": "visa", "funding": "credit", "behavior": "cvc_check_failed", "decline_code": "incorrect_cvc"},
    "4000000000003238": {"brand": "visa", "funding": "credit", "behavior": "address_line1_check_failed", "decline_code": "incorrect_address"},
    "4000000000003246": {"brand": "visa", "funding": "credit", "behavior": "address_zip_check_failed", "decline_code": "incorrect_zip"},
    "4000000000003253": {"brand": "visa", "funding": "credit", "behavior": "address_line1_and_zip_check_failed", "decline_code": "incorrect_address"},
    "4000000000002685": {"brand": "visa", "funding": "credit", "behavior": "charge_declined_high_risk", "decline_code": "generic_decline"},
}

# Known decline codes
DECLINE_CODES = [
    "generic_decline", "insufficient_funds", "expired_card", "stolen_card",
    "lost_card", "invalid_cvc", "invalid_expiry_month", "invalid_expiry_year",
    "invalid_number", "incorrect_cvc", "incorrect_number", "incorrect_address",
    "incorrect_zip", "pickup_card", "transaction_not_allowed", "duplicate_transaction",
    "card_not_supported", "currency_not_supported", "call_issuer", "authentication_required",
]

# Dispute reasons
DISPUTE_REASONS = [
    "bank_cannot_process", "check_returned", "credit_not_processed",
    "customer_initiated", "debit_not_authorized", "duplicate", "fraudulent",
    "general", "incorrect_account_details", "insufficient_funds",
    "product_not_received", "product_unacceptable", "subscription_canceled",
    "unrecognized",
]

# Evidence field names
EVIDENCE_FIELDS = [
    "access_activity_log", "billing_address", "cancellation_policy",
    "cancellation_policy_disclosure", "cancellation_rebuttal",
    "customer_communication", "customer_email_address", "customer_name",
    "customer_purchase_ip", "customer_signature",
    "duplicate_charge_documentation", "duplicate_charge_explanation",
    "duplicate_charge_id", "product_description", "receipt", "refund_policy",
    "refund_policy_disclosure", "refund_refusal_explanation", "service_date",
    "service_documentation", "shipping_address", "shipping_carrier",
    "shipping_date", "shipping_documentation", "shipping_tracking_number",
    "uncategorized_file", "uncategorized_text",
]

VALID_PM_TYPES = ["card", "us_bank_account", "sepa_debit", "ideal"]

VALID_TAX_EXEMPT = ["none", "exempt", "reverse"]

VALID_CAPTURE_METHODS = ["automatic", "manual"]
VALID_CONFIRMATION_METHODS = ["automatic", "manual"]
VALID_SETUP_FUTURE_USAGE = ["on_session", "off_session", None]

VALID_CANCELLATION_REASONS = [
    "duplicate", "fraudulent", "requested_by_customer", "abandoned",
    "failed_invoice", "void_invoice", "automatic",
]

VALID_REFUND_REASONS = ["duplicate", "fraudulent", "requested_by_customer", "expired_uncaptured_charge", None]

VALID_REDISPLAY = ["always", "limited", "unspecified"]

PI_STATUSES = [
    "requires_payment_method", "requires_confirmation", "requires_action",
    "processing", "requires_capture", "succeeded", "canceled",
]

REFUND_STATUSES = ["pending", "requires_action", "succeeded", "failed", "canceled"]

DISPUTE_STATUSES = [
    "warning_needs_response", "warning_under_review", "warning_closed",
    "needs_response", "under_review", "won", "lost", "prevented",
]

CHARGE_STATUSES = ["succeeded", "pending", "failed"]

BALANCE_TXN_SOURCE_TYPES = [
    "charge", "refund", "dispute", "payout", "fee", "adjustment", "transfer", "other",
]

BALANCE_TXN_TYPES = [
    "charge", "refund", "dispute", "dispute_reversal", "payout",
    "payout_failure", "fee", "adjustment", "application_fee",
    "transfer", "transfer_reversal",
]

# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class Address(BaseModel):
    """Billing address."""
    line1: Optional[str] = Field(default=None, max_length=500)
    city: Optional[str] = Field(default=None, max_length=256)
    state: Optional[str] = Field(default=None, max_length=256)
    postal_code: Optional[str] = Field(default=None, max_length=60)
    country: Optional[str] = Field(default=None, pattern=r'^[A-Z]{2}$')


class BillingDetails(BaseModel):
    """Billing details for a payment method."""
    name: Optional[str] = Field(default=None, max_length=256)
    email: Optional[str] = Field(default=None, max_length=512)
    phone: Optional[str] = Field(default=None, max_length=20)
    address: Address = Field(default_factory=Address)


class CardDetails(BaseModel):
    """Card-specific details for a payment method."""
    brand: str = Field(..., description="Card brand")
    last4: str = Field(..., pattern=r'^\d{4}$')
    exp_month: int = Field(..., ge=1, le=12)
    exp_year: int = Field(..., ge=2024, le=2044)
    funding: str = Field(default="unknown", pattern=r'^(credit|debit|prepaid|unknown)$')
    country: str = Field(default="US", pattern=r'^[A-Z]{2}$')
    fingerprint: str = Field(default="", description="Unique card fingerprint")
    three_d_secure: Optional[str] = Field(default=None, pattern=r'^(required|optional|not_supported|authenticated|attempted)$')


class Outcome(BaseModel):
    """Charge outcome details."""
    network_status: str = Field(default="approved_by_network",
                                 pattern=r'^(approved_by_network|declined_by_network|not_sent_to_network|reversed_after_approval)$')
    reason: Optional[str] = Field(default=None)
    risk_level: str = Field(default="normal",
                             pattern=r'^(normal|elevated|highest|not_assessed|unknown)$')
    risk_score: Optional[int] = Field(default=None, ge=0, le=100)
    seller_message: Optional[str] = Field(default=None)
    type: str = Field(default="authorization", pattern=r'^(authorization|capture|refund|dispute)$')


class EvidenceDetails(BaseModel):
    """Evidence submission tracking for disputes."""
    due_by: int = Field(default=0, ge=0)
    has_evidence: bool = Field(default=False)
    past_due: bool = Field(default=False)
    submission_count: int = Field(default=0, ge=0)


class FeeDetail(BaseModel):
    """A single fee detail line item."""
    amount: int = Field(..., ge=0)
    currency: str = Field(..., pattern=r'^[a-z]{3}$')
    type: str = Field(default="stripe_fee")
    description: str = Field(default="")


# ---------------------------------------------------------------------------
# Main Entity Models
# ---------------------------------------------------------------------------

class Customer(BaseModel):
    """A buyer who can make payments."""
    customer_id: str = Field(..., description="Unique identifier (cus_...)")
    name: Optional[str] = Field(default=None, max_length=256)
    email: Optional[str] = Field(default=None, max_length=512)
    phone: Optional[str] = Field(default=None, max_length=20)
    description: str = Field(default="", max_length=256)
    balance: int = Field(default=0, description="Credit balance in cents")
    currency: Optional[str] = Field(default=None, pattern=r'^[a-z]{3}$')
    delinquent: bool = Field(default=False)
    preferred_locales: List[str] = Field(default_factory=list, max_length=10)
    tax_exempt: str = Field(default="none", pattern=r'^(none|exempt|reverse)$')
    created_at: int = Field(default=0, ge=0)
    livemode: bool = Field(default=True)
    deleted: bool = Field(default=False)


class PaymentMethod(BaseModel):
    """A payment instrument (card, bank account, etc.)."""
    payment_method_id: str = Field(..., description="Unique identifier (pm_...)")
    customer_id: Optional[str] = Field(default=None)
    type: str = Field(..., pattern=r'^(card|us_bank_account|sepa_debit|ideal)$')
    billing_details: BillingDetails = Field(default_factory=BillingDetails)
    card: Optional[CardDetails] = Field(default=None)
    allow_redisplay: str = Field(default="unspecified", pattern=r'^(always|limited|unspecified)$')
    created_at: int = Field(default=0, ge=0)
    livemode: bool = Field(default=True)


class PaymentIntent(BaseModel):
    """Central object tracking a payment from creation through completion."""
    payment_intent_id: str = Field(..., description="Unique identifier (pi_...)")
    amount: int = Field(..., ge=0, le=99999999)
    amount_capturable: int = Field(default=0, ge=0)
    amount_received: int = Field(default=0, ge=0)
    currency: str = Field(..., pattern=r'^[a-z]{3}$')
    customer_id: Optional[str] = Field(default=None)
    description: str = Field(default="", max_length=256)
    metadata: Dict[str, str] = Field(default_factory=dict)
    payment_method_id: Optional[str] = Field(default=None)
    payment_method_types: List[str] = Field(default_factory=lambda: ["card"])
    capture_method: str = Field(default="automatic", pattern=r'^(automatic|manual)$')
    confirmation_method: str = Field(default="automatic", pattern=r'^(automatic|manual)$')
    setup_future_usage: Optional[str] = Field(default=None, pattern=r'^(on_session|off_session)$')
    statement_descriptor: Optional[str] = Field(default=None, max_length=22)
    statement_descriptor_suffix: Optional[str] = Field(default=None, max_length=22)
    receipt_email: Optional[str] = Field(default=None, max_length=800)
    status: str = Field(default="requires_payment_method",
                        pattern=r'^(requires_payment_method|requires_confirmation|requires_action|processing|requires_capture|succeeded|canceled)$')
    last_payment_error: Optional[Dict[str, Any]] = Field(default=None)
    cancellation_reason: Optional[str] = Field(default=None)
    client_secret: str = Field(default="")
    created_at: int = Field(default=0, ge=0)
    livemode: bool = Field(default=True)
    capture_count: int = Field(default=0, ge=0)
    created_step: int = Field(default=0, ge=0)


class Charge(BaseModel):
    """A successful money movement, created from a PaymentIntent."""
    charge_id: str = Field(..., description="Unique identifier (ch_...)")
    payment_intent_id: Optional[str] = Field(default=None)
    amount: int = Field(..., ge=0)
    amount_captured: int = Field(default=0, ge=0)
    amount_refunded: int = Field(default=0, ge=0)
    captured: bool = Field(default=False)
    currency: str = Field(..., pattern=r'^[a-z]{3}$')
    customer_id: Optional[str] = Field(default=None)
    description: str = Field(default="", max_length=256)
    disputed: bool = Field(default=False)
    failure_code: Optional[str] = Field(default=None)
    failure_message: Optional[str] = Field(default=None)
    fraud_details: Dict[str, str] = Field(default_factory=dict)
    metadata: Dict[str, str] = Field(default_factory=dict)
    outcome: Outcome = Field(default_factory=Outcome)
    paid: bool = Field(default=True)
    payment_method_id: Optional[str] = Field(default=None)
    receipt_email: Optional[str] = Field(default=None, max_length=800)
    receipt_number: Optional[str] = Field(default=None)
    refunded: bool = Field(default=False)
    status: str = Field(default="succeeded",
                        pattern=r'^(succeeded|pending|failed)$')
    created_at: int = Field(default=0, ge=0)


class Refund(BaseModel):
    """A full or partial refund of a captured charge."""
    refund_id: str = Field(..., description="Unique identifier (re_...)")
    charge_id: str = Field(...)
    payment_intent_id: Optional[str] = Field(default=None)
    amount: int = Field(..., ge=0)
    currency: str = Field(..., pattern=r'^[a-z]{3}$')
    description: str = Field(default="", max_length=256)
    metadata: Dict[str, str] = Field(default_factory=dict)
    reason: Optional[str] = Field(default=None, pattern=r'^(duplicate|fraudulent|requested_by_customer|expired_uncaptured_charge)$')
    status: str = Field(default="pending",
                        pattern=r'^(pending|requires_action|succeeded|failed|canceled)$')
    failure_reason: Optional[str] = Field(default=None)
    created_at: int = Field(default=0, ge=0)


class Dispute(BaseModel):
    """A chargeback — when a cardholder questions a charge with their bank."""
    dispute_id: str = Field(..., description="Unique identifier (du_...)")
    charge_id: str = Field(...)
    payment_intent_id: Optional[str] = Field(default=None)
    amount: int = Field(..., ge=0)
    currency: str = Field(..., pattern=r'^[a-z]{3}$')
    reason: str = Field(...)
    status: str = Field(default="needs_response",
                        pattern=r'^(warning_needs_response|warning_under_review|warning_closed|needs_response|under_review|won|lost|prevented)$')
    evidence: Dict[str, str] = Field(default_factory=dict)
    evidence_details: EvidenceDetails = Field(default_factory=EvidenceDetails)
    is_charge_refundable: bool = Field(default=True)
    metadata: Dict[str, str] = Field(default_factory=dict)
    created_at: int = Field(default=0, ge=0)
    created_step: int = Field(default=0, ge=0)


class BalanceEntry(BaseModel):
    """A balance amount entry with source type breakdown."""
    amount: int = Field(default=0)
    source_types: Dict[str, int] = Field(default_factory=dict)


class Balance(BaseModel):
    """Account balance summary for a currency."""
    currency: str = Field(..., pattern=r'^[a-z]{3}$')
    available: List[BalanceEntry] = Field(default_factory=list)
    pending: List[BalanceEntry] = Field(default_factory=list)
    livemode: bool = Field(default=True)


class BalanceTransaction(BaseModel):
    """Individual financial event on the account balance."""
    balance_transaction_id: str = Field(..., description="Unique identifier (txn_...)")
    amount: int = Field(..., description="In cents, negative for debits")
    currency: str = Field(..., pattern=r'^[a-z]{3}$')
    description: Optional[str] = Field(default=None)
    fee: int = Field(default=0, ge=0)
    fee_details: List[FeeDetail] = Field(default_factory=list)
    net: int = Field(default=0)
    source_id: str = Field(default="")
    source_type: str = Field(default="other", pattern=r'^(charge|refund|dispute|payout|fee|adjustment|transfer|other)$')
    status: str = Field(default="pending", pattern=r'^(available|pending)$')
    type: str = Field(default="charge")
    created_at: int = Field(default=0, ge=0)


# ---------------------------------------------------------------------------
# Main State Model
# ---------------------------------------------------------------------------

class PaymentGatewayState(BaseModel):
    """Complete state of the PaymentGateway environment."""
    current_step: int = Field(default=0, ge=0, description="Environment step counter (proxy for time)")
    next_id_counter: int = Field(default=1, ge=1, description="Monotonic counter for ID generation")

    # Resources
    customers: Dict[str, Customer] = Field(default_factory=dict)
    payment_methods: Dict[str, PaymentMethod] = Field(default_factory=dict)
    payment_intents: Dict[str, PaymentIntent] = Field(default_factory=dict)
    charges: Dict[str, Charge] = Field(default_factory=dict)
    refunds: Dict[str, Refund] = Field(default_factory=dict)
    disputes: Dict[str, Dispute] = Field(default_factory=dict)
    balance_transactions: Dict[str, BalanceTransaction] = Field(default_factory=dict)

    # Idempotency store: key -> (parameters_snapshot, result)
    idempotency_keys: Dict[str, Dict[str, Any]] = Field(default_factory=dict)

    # Fraud blocklist: card fingerprints and emails blocked due to fraudulent refunds
    # Use list for JSON-serializability; convert to set for membership checks
    blocked_fingerprints: List[str] = Field(default_factory=list)
    blocked_emails: List[str] = Field(default_factory=list)

    # Lock tracking for concurrent operation protection
    locked_objects: Dict[str, str] = Field(default_factory=dict)  # object_id -> operation_type

    @model_validator(mode='before')
    @classmethod
    def convert_sets(cls, data: Any) -> Any:
        """Handle list fields from dict input."""
        if isinstance(data, dict):
            for field_name in ('blocked_fingerprints', 'blocked_emails'):
                if field_name in data and data[field_name] is not None and not isinstance(data[field_name], list):
                    if isinstance(data[field_name], set):
                        data[field_name] = list(data[field_name])
        return data


# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class PaymentGateway:
    """A payment processing environment modeled on the Stripe API.

    Agents manage customers, payment methods, and the full payment lifecycle
    (authorization, capture, refund, dispute).
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = PaymentGatewayState(**config)

    # -----------------------------------------------------------------------
    # Internal Helpers
    # -----------------------------------------------------------------------

    def _next_id(self, prefix: str) -> str:
        """Generate a unique ID deterministically."""
        nid = self.config.next_id_counter
        self.config.next_id_counter += 1
        return _generate_id(prefix, nid)

    def _timestamp(self) -> int:
        """Return the current simulated timestamp."""
        return _generate_timestamp(self.config.current_step)

    def _now_step(self) -> int:
        """Return the current step."""
        return self.config.current_step

    def _advance_step(self) -> int:
        """Advance the step counter and return the new value."""
        self.config.current_step += 1
        return self.config.current_step

    def _check_idempotency(self, key: str, params: dict) -> Optional[Dict[str, Any]]:
        """Check idempotency key. Returns the result or None if new."""
        if key in self.config.idempotency_keys:
            stored = self.config.idempotency_keys[key]
            # Compare parameters
            if stored["params"] == params:
                return stored["result"]
            else:
                return {"error": "idempotency_key_in_use", "message": "Idempotency key already used with different parameters"}
        return None

    def _store_idempotency(self, key: str, params: dict, result: Any) -> None:
        """Store idempotency result."""
        self.config.idempotency_keys[key] = {"params": params, "result": result}

    def _lock_object(self, obj_id: str, operation: str) -> bool:
        """Try to lock an object. Returns True if locked, False if already locked."""
        if obj_id in self.config.locked_objects:
            return False
        self.config.locked_objects[obj_id] = operation
        return True

    def _unlock_object(self, obj_id: str) -> None:
        """Release a lock on an object."""
        self.config.locked_objects.pop(obj_id, None)

    def _get_customer(self, customer_id: str) -> Optional[Customer]:
        """Get a customer by ID, returning None if not found or deleted."""
        c = self.config.customers.get(customer_id)
        if c is None or c.deleted:
            return None
        return c

    def _get_payment_method(self, pm_id: str) -> Optional[PaymentMethod]:
        """Get a payment method by ID."""
        return self.config.payment_methods.get(pm_id)

    def _get_payment_intent(self, pi_id: str) -> Optional[PaymentIntent]:
        """Get a payment intent by ID."""
        return self.config.payment_intents.get(pi_id)

    def _get_charge(self, charge_id: str) -> Optional[Charge]:
        """Get a charge by ID."""
        return self.config.charges.get(charge_id)

    def _get_refund(self, refund_id: str) -> Optional[Refund]:
        """Get a refund by ID."""
        return self.config.refunds.get(refund_id)

    def _get_dispute(self, dispute_id: str) -> Optional[Dispute]:
        """Get a dispute by ID."""
        return self.config.disputes.get(dispute_id)

    def _create_balance_transaction(
        self,
        amount: int,
        currency: str,
        source_id: str,
        source_type: str,
        txn_type: str,
        description: Optional[str] = None,
        fee: int = 0,
        fee_details: Optional[List[FeeDetail]] = None,
        status: str = "pending",
    ) -> BalanceTransaction:
        """Create and store a BalanceTransaction."""
        txn_id = self._next_id("txn")
        net = amount - fee
        txn = BalanceTransaction(
            balance_transaction_id=txn_id,
            amount=amount,
            currency=currency,
            description=description,
            fee=fee,
            fee_details=fee_details or [],
            net=net,
            source_id=source_id,
            source_type=source_type,
            status=status,
            type=txn_type,
            created_at=self._timestamp(),
        )
        self.config.balance_transactions[txn_id] = txn
        return txn

    def _is_card_blocked(self, fingerprint: str) -> bool:
        """Check if a card fingerprint is blocked."""
        return fingerprint in self.config.blocked_fingerprints

    def _is_email_blocked(self, email: str) -> bool:
        """Check if an email is blocked."""
        return email in self.config.blocked_emails

    def _block_card_fingerprint(self, fingerprint: str) -> None:
        """Add a card fingerprint to the blocklist."""
        if fingerprint not in self.config.blocked_fingerprints:
            self.config.blocked_fingerprints.append(fingerprint)

    def _block_email(self, email: str) -> None:
        """Add an email to the blocklist."""
        if email not in self.config.blocked_emails:
            self.config.blocked_emails.append(email)

    def _resolve_card_from_pm(self, pm_id: str) -> Optional[CardDetails]:
        """Get card details from a payment method, if it's a card type."""
        pm = self._get_payment_method(pm_id)
        if pm and pm.type == "card" and pm.card:
            return pm.card
        return None

    def _paginate(self, items: List[Any], limit: int = 10,
                  starting_after: Optional[str] = None,
                  ending_before: Optional[str] = None,
                  id_field: str = "id") -> Dict[str, Any]:
        """Apply cursor-based pagination to a sorted list of items."""
        # Sort items by ID for deterministic ordering
        sorted_items = sorted(items, key=lambda x: x.get(id_field) if isinstance(x, dict) else getattr(x, id_field, ""))

        if starting_after:
            idx = -1
            for i, item in enumerate(sorted_items):
                item_id = item.get(id_field) if isinstance(item, dict) else getattr(item, id_field, "")
                if item_id == starting_after:
                    idx = i
                    break
            if idx >= 0:
                sorted_items = sorted_items[idx + 1:]

        if ending_before:
            idx = -1
            for i, item in enumerate(sorted_items):
                item_id = item.get(id_field) if isinstance(item, dict) else getattr(item, id_field, "")
                if item_id == ending_before:
                    idx = i
                    break
            if idx >= 0:
                sorted_items = sorted_items[:idx]

        has_more = len(sorted_items) > limit
        page = sorted_items[:limit]

        return {
            "data": [item.model_dump() if hasattr(item, 'model_dump') else item for item in page],
            "has_more": has_more,
        }

    def _check_authorization_expiry(self) -> None:
        """Check and expire authorizations that are past 7 steps."""
        for pi in list(self.config.payment_intents.values()):
            if pi.status == "requires_capture":
                steps_held = self.config.current_step - pi.created_step
                if steps_held >= 7:
                    pi.status = "canceled"
                    pi.cancellation_reason = "abandoned"

    def _check_dispute_deadlines(self) -> None:
        """Check and auto-lose disputes past their evidence deadlines."""
        for dispute in list(self.config.disputes.values()):
            if dispute.status in ("needs_response", "warning_needs_response", "under_review", "warning_under_review"):
                if dispute.evidence_details.due_by > 0:
                    if self.config.current_step >= dispute.evidence_details.due_by:
                        if not dispute.evidence_details.has_evidence or dispute.status in ("needs_response", "warning_needs_response"):
                            dispute.status = "lost"
                            dispute.evidence_details.past_due = True

    # -----------------------------------------------------------------------
    # Customer Tools
    # -----------------------------------------------------------------------

    @tool
    def create_customer(
        self,
        name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        description: str = "",
        balance: int = 0,
        currency: Optional[str] = None,
        preferred_locales: Optional[List[str]] = None,
        tax_exempt: str = "none",
        metadata: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Create a new Customer object.

        Args:
            name: Full name or business name (max 256 chars).
            email: Customer email (must be valid format).
            phone: Phone number.
            description: Arbitrary description.
            balance: Credit balance in cents.
            currency: 3-letter ISO currency code.
            preferred_locales: List of language codes (max 10).
            tax_exempt: Tax exemption status (none, exempt, reverse).
            metadata: Key-value metadata.

        Returns:
            The created Customer object.

        Raises:
            parameter_invalid_empty: If name is blank.
            email_invalid: If email format is invalid or email is blocked.
            parameter_invalid_integer: If metadata constraints violated.
        """
        # Validate name
        if name is not None and name.strip() == "":
            return {"error": "parameter_invalid_empty", "message": "Name cannot be empty"}

        # Validate email format
        if email is not None and email != "":
            if not _is_valid_email(email):
                return {"error": "email_invalid", "message": "Invalid email format"}
            # Check blocklist
            if self._is_email_blocked(email):
                return {"error": "email_invalid", "message": "Email is blocked"}

        # Validate currency if provided
        if currency is not None and currency not in SUPPORTED_CURRENCIES:
            return {"error": "currency_not_supported", "message": f"Currency '{currency}' is not supported"}

        # Validate tax_exempt
        if tax_exempt not in VALID_TAX_EXEMPT:
            return {"error": "parameter_invalid_integer", "message": f"Invalid tax_exempt: {tax_exempt}"}

        # Validate metadata
        meta = metadata or {}
        meta_err = _validate_metadata(meta)
        if meta_err:
            return {"error": meta_err, "message": "Metadata constraints violated"}

        # Create customer
        cid = self._next_id("cus")
        customer = Customer(
            customer_id=cid,
            name=name,
            email=email,
            phone=phone,
            description=description,
            balance=balance,
            currency=currency,
            preferred_locales=preferred_locales or [],
            tax_exempt=tax_exempt,
            created_at=self._timestamp(),
        )
        self.config.customers[cid] = customer
        return customer.model_dump()

    @tool
    def retrieve_customer(self, customer_id: str) -> dict:
        """Retrieve a Customer by ID.

        Args:
            customer_id: ID of the customer to retrieve.

        Returns:
            Customer object.

        Raises:
            resource_missing: If customer not found.
        """
        customer = self._get_customer(customer_id)
        if customer is None:
            return {"error": "resource_missing", "message": f"Customer '{customer_id}' not found"}
        return customer.model_dump()

    @tool
    def update_customer(
        self,
        customer_id: str,
        name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        description: Optional[str] = None,
        balance: Optional[int] = None,
        currency: Optional[str] = None,
        preferred_locales: Optional[List[str]] = None,
        tax_exempt: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
    ) -> dict:
        """Update specified fields on an existing Customer.

        Args:
            customer_id: ID of the customer to update.
            name: New name (max 256 chars).
            email: New email (must be valid format).
            phone: New phone number.
            description: New description.
            balance: New credit balance in cents.
            currency: New 3-letter ISO currency.
            preferred_locales: New preferred locales.
            tax_exempt: New tax exemption status.
            metadata: New metadata (merged with existing).

        Returns:
            Updated Customer object.

        Raises:
            resource_missing: If customer not found.
            email_invalid: If email format is invalid.
            parameter_invalid_empty: If name is blank.
        """
        customer = self._get_customer(customer_id)
        if customer is None:
            return {"error": "resource_missing", "message": f"Customer '{customer_id}' not found"}

        # Validate name
        if name is not None and name.strip() == "":
            return {"error": "parameter_invalid_empty", "message": "Name cannot be empty"}

        # Validate email
        if email is not None:
            if email != "" and not _is_valid_email(email):
                return {"error": "email_invalid", "message": "Invalid email format"}
            if email != "" and self._is_email_blocked(email):
                return {"error": "email_invalid", "message": "Email is blocked"}

        # Validate currency
        if currency is not None and currency not in SUPPORTED_CURRENCIES:
            return {"error": "currency_not_supported", "message": f"Currency '{currency}' is not supported"}

        # Validate tax_exempt
        if tax_exempt is not None and tax_exempt not in VALID_TAX_EXEMPT:
            return {"error": "parameter_invalid_integer", "message": f"Invalid tax_exempt: {tax_exempt}"}

        # Validate metadata
        if metadata is not None:
            meta_err = _validate_metadata(metadata)
            if meta_err:
                return {"error": meta_err, "message": "Metadata constraints violated"}

        # Update fields
        if name is not None:
            customer.name = name
        if email is not None:
            customer.email = email
        if phone is not None:
            customer.phone = phone
        if description is not None:
            customer.description = description
        if balance is not None:
            customer.balance = balance
        if currency is not None:
            customer.currency = currency
        if preferred_locales is not None:
            customer.preferred_locales = preferred_locales[:10]
        if tax_exempt is not None:
            customer.tax_exempt = tax_exempt
        if metadata is not None:
            customer.metadata = metadata

        return customer.model_dump()

    @tool
    def delete_customer(self, customer_id: str) -> dict:
        """Delete a Customer.

        Fails if the customer has any PaymentIntent not in canceled, succeeded,
        or failed status.

        Args:
            customer_id: ID of the customer to delete.

        Returns:
            Confirmation dict: {id: customer_id, deleted: true}

        Raises:
            resource_missing: If customer not found.
            Various validation errors if customer has active resources.
        """
        customer = self._get_customer(customer_id)
        if customer is None:
            return {"error": "resource_missing", "message": f"Customer '{customer_id}' not found"}

        # Check for active PaymentIntents (G5)
        for pi in self.config.payment_intents.values():
            if pi.customer_id == customer_id and pi.status not in ("canceled", "succeeded", "failed"):
                return {"error": "payment_intent_unexpected_state",
                        "message": f"Cannot delete customer with active PaymentIntent '{pi.payment_intent_id}' in status '{pi.status}'"}

        # Detach all payment methods
        for pm in list(self.config.payment_methods.values()):
            if pm.customer_id == customer_id:
                pm.customer_id = None

        # Mark as deleted
        customer.deleted = True

        return {"id": customer_id, "deleted": True}

    @tool
    def list_customers(
        self,
        limit: int = 10,
        starting_after: Optional[str] = None,
        ending_before: Optional[str] = None,
        email: Optional[str] = None,
    ) -> dict:
        """List Customers with cursor-based pagination.

        Args:
            limit: Max results (1-100, default 10).
            starting_after: Cursor for forward pagination.
            ending_before: Cursor for backward pagination.
            email: Filter by email.

        Returns:
            Dict with 'data' (list of Customer objects) and 'has_more' (bool).
        """
        limit = max(1, min(100, limit))

        items = [c for c in self.config.customers.values() if not c.deleted]

        if email is not None:
            items = [c for c in items if c.email == email]

        return self._paginate(items, limit, starting_after, ending_before, "customer_id")

    # -----------------------------------------------------------------------
    # Payment Method Tools
    # -----------------------------------------------------------------------

    @tool
    def create_payment_method(
        self,
        type: str,
        billing_details: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, str]] = None,
        card: Optional[Dict[str, Any]] = None,
        us_bank_account: Optional[Dict[str, Any]] = None,
        sepa_debit: Optional[Dict[str, Any]] = None,
        ideal: Optional[Dict[str, Any]] = None,
        allow_redisplay: str = "unspecified",
    ) -> dict:
        """Create a PaymentMethod.

        For type=card, validates card number (Luhn), exp_month (1-12),
        exp_year (current to current+20). Derives brand, last4, fingerprint,
        country, funding.

        Args:
            type: Payment method type (card, us_bank_account, sepa_debit, ideal).
            billing_details: Billing details dict with name, email, phone, address fields.
            metadata: Key-value metadata.
            card: Card details dict with number, exp_month, exp_year, cvc.
            us_bank_account: US bank account details.
            sepa_debit: SEPA debit details.
            ideal: iDEAL details.
            allow_redisplay: Reuse consent (always, limited, unspecified).

        Returns:
            Created PaymentMethod object (never returns full card number).

        Raises:
            parameter_missing: If type is missing.
            payment_method_unsupported_type: If type is not supported.
            invalid_number: If card number fails Luhn check.
            invalid_expiry_month: If exp_month outside 1-12.
            invalid_expiry_year: If exp_year in far future.
            expired_card: If expiry in past.
            incorrect_cvc: If CVC is not 3-4 digits.
        """
        if type not in VALID_PM_TYPES:
            return {"error": "payment_method_unsupported_type", "message": f"Unsupported payment method type: {type}"}

        # Validate metadata
        meta = metadata or {}
        meta_err = _validate_metadata(meta)
        if meta_err:
            return {"error": meta_err, "message": "Metadata constraints violated"}

        if allow_redisplay not in VALID_REDISPLAY:
            return {"error": "parameter_invalid_integer", "message": f"Invalid allow_redisplay: {allow_redisplay}"}

        pm_id = self._next_id("pm")

        # Parse billing details
        bd = BillingDetails()
        if billing_details:
            bd_kwargs = {}
            if "name" in billing_details:
                bd_kwargs["name"] = billing_details.get("name")
            if "email" in billing_details:
                bd_kwargs["email"] = billing_details.get("email")
            if "phone" in billing_details:
                bd_kwargs["phone"] = billing_details.get("phone")
            if "address" in billing_details and isinstance(billing_details["address"], dict):
                addr = billing_details["address"]
                bd_kwargs["address"] = Address(
                    line1=addr.get("line1"),
                    city=addr.get("city"),
                    state=addr.get("state"),
                    postal_code=addr.get("postal_code"),
                    country=addr.get("country"),
                )
            if bd_kwargs:
                bd = BillingDetails(**bd_kwargs)

        card_details = None

        if type == "card":
            if card is None:
                return {"error": "parameter_missing", "message": "Card details required for type=card"}

            number = str(card.get("number", ""))
            exp_month = card.get("exp_month")
            exp_year = card.get("exp_year")
            cvc = str(card.get("cvc", ""))

            # Validate card number via Luhn
            if not number or not _luhn_check(number):
                return {"error": "invalid_number", "message": "Card number failed Luhn check"}

            # Validate exp_month (1-12)
            if not isinstance(exp_month, int) or exp_month < 1 or exp_month > 12:
                return {"error": "invalid_expiry_month", "message": "Expiry month must be between 1 and 12"}

            # Validate exp_year (current to current+20)
            current_year = 2024  # Simulated current year
            if not isinstance(exp_year, int):
                return {"error": "invalid_expiry_year", "message": "Invalid expiry year"}
            if exp_year < current_year:
                return {"error": "expired_card", "message": "Card has expired"}
            if exp_year > current_year + 20:
                return {"error": "invalid_expiry_year", "message": "Expiry year too far in the future"}

            # Validate CVC (3-4 digits)
            if cvc and not (len(cvc) in (3, 4) and cvc.isdigit()):
                return {"error": "incorrect_cvc", "message": "CVC must be 3 or 4 digits"}

            # Derive brand, last4, fingerprint, country, funding
            brand = _card_brand(number)
            last4 = number[-4:]
            fingerprint = _generate_fingerprint(number)
            country = _card_country(number)
            funding = _card_funding(number)

            # Check if this card fingerprint is blocked
            if self._is_card_blocked(fingerprint):
                return {"error": "card_decline_rate_limit_exceeded", "message": "Card fingerprint is blocked"}

            card_details = CardDetails(
                brand=brand,
                last4=last4,
                exp_month=exp_month,
                exp_year=exp_year,
                funding=funding,
                country=country,
                fingerprint=fingerprint,
            )

        pm = PaymentMethod(
            payment_method_id=pm_id,
            type=type,
            billing_details=bd,
            card=card_details,
            allow_redisplay=allow_redisplay,
            created_at=self._timestamp(),
        )
        self.config.payment_methods[pm_id] = pm
        return pm.model_dump()

    @tool
    def retrieve_payment_method(self, payment_method_id: str) -> dict:
        """Retrieve a PaymentMethod by ID.

        Args:
            payment_method_id: ID of the payment method.

        Returns:
            PaymentMethod object.

        Raises:
            resource_missing: If not found.
        """
        pm = self._get_payment_method(payment_method_id)
        if pm is None:
            return {"error": "resource_missing", "message": f"PaymentMethod '{payment_method_id}' not found"}
        return pm.model_dump()

    @tool
    def update_payment_method(
        self,
        payment_method_id: str,
        billing_details: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, str]] = None,
        allow_redisplay: Optional[str] = None,
    ) -> dict:
        """Update mutable fields on a PaymentMethod.

        Card details cannot be changed after creation.

        Args:
            payment_method_id: ID of the payment method.
            billing_details: Updated billing details.
            metadata: Updated metadata.
            allow_redisplay: Updated reuse consent.

        Returns:
            Updated PaymentMethod object.

        Raises:
            resource_missing: If not found.
            payment_method_invalid_parameter: If invalid parameters.
        """
        pm = self._get_payment_method(payment_method_id)
        if pm is None:
            return {"error": "resource_missing", "message": f"PaymentMethod '{payment_method_id}' not found"}

        if billing_details is not None:
            bd_kwargs = {}
            if "name" in billing_details:
                bd_kwargs["name"] = billing_details["name"]
            if "email" in billing_details:
                bd_kwargs["email"] = billing_details["email"]
            if "phone" in billing_details:
                bd_kwargs["phone"] = billing_details["phone"]
            if "address" in billing_details and isinstance(billing_details["address"], dict):
                addr = billing_details["address"]
                bd_kwargs["address"] = Address(
                    line1=addr.get("line1"),
                    city=addr.get("city"),
                    state=addr.get("state"),
                    postal_code=addr.get("postal_code"),
                    country=addr.get("country"),
                )
            if bd_kwargs:
                pm.billing_details = BillingDetails(**bd_kwargs)

        if metadata is not None:
            meta_err = _validate_metadata(metadata)
            if meta_err:
                return {"error": meta_err, "message": "Metadata constraints violated"}
            pm.metadata = metadata

        if allow_redisplay is not None:
            if allow_redisplay not in VALID_REDISPLAY:
                return {"error": "payment_method_invalid_parameter", "message": f"Invalid allow_redisplay: {allow_redisplay}"}
            pm.allow_redisplay = allow_redisplay

        return pm.model_dump()

    @tool
    def attach_payment_method(self, payment_method_id: str, customer_id: str) -> dict:
        """Attach a PaymentMethod to a Customer.

        If already attached to a different customer, detaches first.

        Args:
            payment_method_id: ID of the payment method.
            customer_id: ID of the customer.

        Returns:
            Updated PaymentMethod with customer_id set.

        Raises:
            resource_missing: If PM or customer not found.
            customer_max_payment_methods: If customer already has 50 PMs.
        """
        pm = self._get_payment_method(payment_method_id)
        if pm is None:
            return {"error": "resource_missing", "message": f"PaymentMethod '{payment_method_id}' not found"}

        customer = self._get_customer(customer_id)
        if customer is None:
            return {"error": "resource_missing", "message": f"Customer '{customer_id}' not found"}

        # Count current PMs for this customer
        current_pms = sum(1 for p in self.config.payment_methods.values() if p.customer_id == customer_id)
        if current_pms >= 50:
            return {"error": "customer_max_payment_methods",
                    "message": "Customer already has the maximum of 50 payment methods"}

        # If already attached to another customer, detach first (G62)
        if pm.customer_id is not None and pm.customer_id != customer_id:
            pm.customer_id = None

        pm.customer_id = customer_id
        return pm.model_dump()

    @tool
    def detach_payment_method(self, payment_method_id: str) -> dict:
        """Detach a PaymentMethod from its Customer.

        Args:
            payment_method_id: ID of the payment method.

        Returns:
            Updated PaymentMethod with customer_id = null.

        Raises:
            resource_missing: If PM not found.
        """
        pm = self._get_payment_method(payment_method_id)
        if pm is None:
            return {"error": "resource_missing", "message": f"PaymentMethod '{payment_method_id}' not found"}

        pm.customer_id = None
        return pm.model_dump()

    @tool
    def list_payment_methods(
        self,
        customer_id: Optional[str] = None,
        type: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
    ) -> dict:
        """List PaymentMethods with optional filters.

        Args:
            customer_id: Filter by customer.
            type: Filter by type.
            limit: Max results (1-100, default 10).
            starting_after: Cursor for pagination.

        Returns:
            Dict with 'data' (list of PaymentMethod objects) and 'has_more'.
        """
        limit = max(1, min(100, limit))

        items = list(self.config.payment_methods.values())

        if customer_id is not None:
            items = [pm for pm in items if pm.customer_id == customer_id]
        if type is not None:
            items = [pm for pm in items if pm.type == type]

        return self._paginate(items, limit, starting_after, id_field="payment_method_id")

    # -----------------------------------------------------------------------
    # PaymentIntent Tools
    # -----------------------------------------------------------------------

    @tool
    def create_payment_intent(
        self,
        amount: int,
        currency: str,
        customer_id: Optional[str] = None,
        payment_method_id: Optional[str] = None,
        payment_method_types: Optional[List[str]] = None,
        capture_method: str = "automatic",
        confirmation_method: str = "automatic",
        setup_future_usage: Optional[str] = None,
        description: str = "",
        statement_descriptor: Optional[str] = None,
        statement_descriptor_suffix: Optional[str] = None,
        receipt_email: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Create a PaymentIntent in requires_payment_method status.

        Args:
            amount: Amount in cents. Min 50 (USD), max 99,999,999.
            currency: 3-letter ISO currency code (lowercase).
            customer_id: Customer ID (optional).
            payment_method_id: Payment method ID (optional).
            payment_method_types: Allowed PM types (default ["card"]).
            capture_method: 'automatic' or 'manual'.
            confirmation_method: 'automatic' or 'manual'.
            setup_future_usage: 'on_session', 'off_session', or null.
            description: Description (max 256 chars).
            statement_descriptor: Text on statement (max 22 chars, no <>'\"*).
            statement_descriptor_suffix: Suffix for card charges.
            receipt_email: Receipt destination.
            metadata: Key-value metadata.
            idempotency_key: Idempotency key (1-255 chars).

        Returns:
            PaymentIntent object.

        Raises:
            parameter_missing: If amount or currency missing.
            amount_too_small: If amount < 50 for standard currencies.
            amount_too_large: If amount > 99,999,999.
            currency_not_supported: If currency not supported.
            resource_missing: If customer or PM not found.
            payment_intent_invalid_parameter: If setup_future_usage without customer.
        """
        # Idempotency check
        if idempotency_key:
            idem_result = self._check_idempotency(idempotency_key, {
                "amount": amount, "currency": currency, "customer_id": customer_id,
                "payment_method_id": payment_method_id,
                "payment_method_types": payment_method_types,
                "capture_method": capture_method, "confirmation_method": confirmation_method,
                "setup_future_usage": setup_future_usage, "description": description,
                "statement_descriptor": statement_descriptor,
                "statement_descriptor_suffix": statement_descriptor_suffix,
                "receipt_email": receipt_email, "metadata": metadata,
            })
            if idem_result is not None:
                return idem_result

        # Validate required params
        if amount is None:
            return {"error": "parameter_missing", "message": "Amount is required"}
        if currency is None:
            return {"error": "parameter_missing", "message": "Currency is required"}

        currency = currency.lower()

        # Validate currency
        if currency not in SUPPORTED_CURRENCIES:
            return {"error": "currency_not_supported", "message": f"Currency '{currency}' is not supported"}

        # Validate amount range (C1) — currency-aware minimum
        is_zero_decimal = SUPPORTED_CURRENCIES.get(currency, False)
        min_amount = 1 if is_zero_decimal else 50
        if amount < min_amount:
            return {"error": "amount_too_small",
                    "message": f"Amount {amount} is below minimum ({min_amount}) for currency {currency}"}
        if amount > 99999999:
            return {"error": "amount_too_large", "message": f"Amount {amount} exceeds maximum (99999999)"}

        # Validate customer if provided
        if customer_id is not None:
            customer = self._get_customer(customer_id)
            if customer is None:
                return {"error": "resource_missing", "message": f"Customer '{customer_id}' not found"}

        # Validate payment method if provided
        if payment_method_id is not None:
            pm = self._get_payment_method(payment_method_id)
            if pm is None:
                return {"error": "resource_missing", "message": f"PaymentMethod '{payment_method_id}' not found"}

        # Validate capture_method
        if capture_method not in VALID_CAPTURE_METHODS:
            return {"error": "payment_intent_invalid_parameter", "message": f"Invalid capture_method: {capture_method}"}

        # Validate confirmation_method
        if confirmation_method not in VALID_CONFIRMATION_METHODS:
            return {"error": "payment_intent_invalid_parameter", "message": f"Invalid confirmation_method: {confirmation_method}"}

        # Validate setup_future_usage requires customer_id (G19)
        if setup_future_usage is not None and setup_future_usage in ("on_session", "off_session"):
            if customer_id is None:
                return {"error": "payment_intent_invalid_parameter",
                        "message": "setup_future_usage requires a customer_id"}
            if setup_future_usage not in ("on_session", "off_session"):
                return {"error": "payment_intent_invalid_parameter",
                        "message": f"Invalid setup_future_usage: {setup_future_usage}"}

        # Validate statement_descriptor (R7)
        if statement_descriptor is not None:
            err = _validate_statement_descriptor(statement_descriptor)
            if err:
                return {"error": err, "message": "Invalid statement descriptor"}

        if statement_descriptor_suffix is not None:
            err = _validate_statement_descriptor(statement_descriptor_suffix)
            if err:
                return {"error": err, "message": "Invalid statement descriptor suffix"}

        # Validate receipt_email
        if receipt_email is not None and receipt_email != "":
            if not _is_valid_email(receipt_email):
                return {"error": "parameter_invalid_integer", "message": "Invalid receipt email format"}

        # Validate metadata
        meta = metadata or {}
        meta_err = _validate_metadata(meta)
        if meta_err:
            return {"error": meta_err, "message": "Metadata constraints violated"}

        # Validate payment_method_types
        pmt = payment_method_types or ["card"]
        for t in pmt:
            if t not in VALID_PM_TYPES:
                return {"error": "payment_intent_invalid_parameter", "message": f"Invalid payment method type: {t}"}

        pi_id = self._next_id("pi")
        client_secret = _generate_secret(pi_id)

        pi = PaymentIntent(
            payment_intent_id=pi_id,
            amount=amount,
            amount_capturable=amount if capture_method == "manual" else 0,
            amount_received=0,
            currency=currency,
            customer_id=customer_id,
            description=description,
            metadata=meta,
            payment_method_id=payment_method_id,
            payment_method_types=pmt,
            capture_method=capture_method,
            confirmation_method=confirmation_method,
            setup_future_usage=setup_future_usage,
            statement_descriptor=statement_descriptor,
            statement_descriptor_suffix=statement_descriptor_suffix,
            receipt_email=receipt_email,
            status="requires_payment_method",
            client_secret=client_secret,
            created_at=self._timestamp(),
            created_step=self._now_step(),
        )
        self.config.payment_intents[pi_id] = pi

        result = pi.model_dump()

        # Store idempotency
        if idempotency_key:
            self._store_idempotency(idempotency_key, {
                "amount": amount, "currency": currency, "customer_id": customer_id,
                "payment_method_id": payment_method_id,
                "payment_method_types": payment_method_types,
                "capture_method": capture_method, "confirmation_method": confirmation_method,
                "setup_future_usage": setup_future_usage, "description": description,
                "statement_descriptor": statement_descriptor,
                "statement_descriptor_suffix": statement_descriptor_suffix,
                "receipt_email": receipt_email, "metadata": metadata,
            }, result)

        return result

    @tool
    def retrieve_payment_intent(self, payment_intent_id: str) -> dict:
        """Retrieve a PaymentIntent by ID.

        Args:
            payment_intent_id: ID of the payment intent.

        Returns:
            PaymentIntent object.

        Raises:
            resource_missing: If not found.
        """
        pi = self._get_payment_intent(payment_intent_id)
        if pi is None:
            return {"error": "resource_missing", "message": f"PaymentIntent '{payment_intent_id}' not found"}
        return pi.model_dump()

    @tool
    def update_payment_intent(
        self,
        payment_intent_id: str,
        amount: Optional[int] = None,
        currency: Optional[str] = None,
        description: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
        payment_method_id: Optional[str] = None,
        payment_method_types: Optional[List[str]] = None,
        capture_method: Optional[str] = None,
        setup_future_usage: Optional[str] = None,
        statement_descriptor: Optional[str] = None,
        statement_descriptor_suffix: Optional[str] = None,
        receipt_email: Optional[str] = None,
    ) -> dict:
        """Update mutable fields on a PaymentIntent.

        Cannot update amount if status is succeeded, processing, canceled, or
        requires_capture (unless reducing amount_capturable).
        Currency cannot be changed after creation.

        Args:
            payment_intent_id: ID of the payment intent.
            amount: New amount.
            currency: Cannot change after creation.
            description: New description.
            metadata: New metadata.
            payment_method_id: New payment method.
            payment_method_types: New PM types.
            capture_method: New capture method.
            setup_future_usage: New setup future usage.
            statement_descriptor: New statement descriptor.
            statement_descriptor_suffix: New suffix.
            receipt_email: New receipt email.

        Returns:
            Updated PaymentIntent object.

        Raises:
            resource_missing: If not found.
            payment_intent_unexpected_state: If status doesn't allow update.
            payment_intent_invalid_parameter: If invalid params.
        """
        pi = self._get_payment_intent(payment_intent_id)
        if pi is None:
            return {"error": "resource_missing", "message": f"PaymentIntent '{payment_intent_id}' not found"}

        # Currency cannot be changed (G55)
        if currency is not None and currency != pi.currency:
            return {"error": "payment_intent_invalid_parameter", "message": "Currency cannot be changed after creation"}

        # Check if status allows updates
        if pi.status in ("succeeded", "processing", "canceled"):
            if amount is not None:
                return {"error": "payment_intent_unexpected_state",
                        "message": f"Cannot update amount in status '{pi.status}'"}
            if currency is not None:
                return {"error": "payment_intent_unexpected_state",
                        "message": f"Cannot update currency in status '{pi.status}'"}

        # Validate amount
        if amount is not None:
            is_zero_decimal = SUPPORTED_CURRENCIES.get(pi.currency, False)
            min_amount = 1 if is_zero_decimal else 50
            if amount < min_amount:
                return {"error": "amount_too_small",
                        "message": f"Amount {amount} is below minimum ({min_amount}) for currency {pi.currency}"}
            if amount > 99999999:
                return {"error": "amount_too_large", "message": f"Amount {amount} exceeds maximum"}
            pi.amount = amount

        # Validate statement descriptor
        if statement_descriptor is not None:
            err = _validate_statement_descriptor(statement_descriptor)
            if err:
                return {"error": err, "message": "Invalid statement descriptor"}
            pi.statement_descriptor = statement_descriptor

        if statement_descriptor_suffix is not None:
            err = _validate_statement_descriptor(statement_descriptor_suffix)
            if err:
                return {"error": err, "message": "Invalid statement descriptor suffix"}
            pi.statement_descriptor_suffix = statement_descriptor_suffix

        # Validate metadata
        if metadata is not None:
            meta_err = _validate_metadata(metadata)
            if meta_err:
                return {"error": meta_err, "message": "Metadata constraints violated"}
            pi.metadata = metadata

        # Update simple fields
        if description is not None:
            pi.description = description
        if payment_method_id is not None:
            pi.payment_method_id = payment_method_id
        if payment_method_types is not None:
            for t in payment_method_types:
                if t not in VALID_PM_TYPES:
                    return {"error": "payment_intent_invalid_parameter", "message": f"Invalid PM type: {t}"}
            pi.payment_method_types = payment_method_types
        if capture_method is not None:
            if capture_method not in VALID_CAPTURE_METHODS:
                return {"error": "payment_intent_invalid_parameter", "message": f"Invalid capture_method: {capture_method}"}
            pi.capture_method = capture_method
        if setup_future_usage is not None:
            if setup_future_usage not in ("on_session", "off_session", None):
                return {"error": "payment_intent_invalid_parameter", "message": f"Invalid setup_future_usage: {setup_future_usage}"}
            if pi.customer_id is None:
                return {"error": "payment_intent_invalid_parameter",
                        "message": "setup_future_usage requires a customer_id"}
            pi.setup_future_usage = setup_future_usage
        if receipt_email is not None:
            if receipt_email != "" and not _is_valid_email(receipt_email):
                return {"error": "parameter_invalid_integer", "message": "Invalid receipt email format"}
            pi.receipt_email = receipt_email

        return pi.model_dump()

    @tool
    def confirm_payment_intent(
        self,
        payment_intent_id: str,
        payment_method_id: Optional[str] = None,
        receipt_email: Optional[str] = None,
        return_url: Optional[str] = None,
        setup_future_usage: Optional[str] = None,
        mandate_data: Optional[Dict[str, Any]] = None,
        off_session: bool = False,
        error_on_requires_action: bool = False,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Confirm a PaymentIntent, transitioning it through the lifecycle.

        If capture_method=automatic, captures immediately and creates a Charge.
        If capture_method=manual, enters requires_capture (authorization hold).
        If 3DS required, returns requires_action unless error_on_requires_action=true.

        Args:
            payment_intent_id: ID of the payment intent.
            payment_method_id: Payment method to use (optional if already set).
            receipt_email: Receipt email destination.
            return_url: URL for 3DS redirect.
            setup_future_usage: Set up for future usage.
            mandate_data: Mandate data.
            off_session: Whether customer is not present.
            error_on_requires_action: If true, fail on 3DS requirement.
            idempotency_key: Idempotency key.

        Returns:
            Updated PaymentIntent object.

        Raises:
            resource_missing: If PI not found.
            payment_intent_unexpected_state: If wrong state.
            card_declined, expired_card, etc.: Card decline errors.
        """
        # Idempotency check
        if idempotency_key:
            idem_result = self._check_idempotency(idempotency_key, {
                "payment_intent_id": payment_intent_id, "payment_method_id": payment_method_id,
                "receipt_email": receipt_email, "return_url": return_url,
                "setup_future_usage": setup_future_usage,
                "off_session": off_session, "error_on_requires_action": error_on_requires_action,
            })
            if idem_result is not None:
                return idem_result

        pi = self._get_payment_intent(payment_intent_id)
        if pi is None:
            return {"error": "resource_missing", "message": f"PaymentIntent '{payment_intent_id}' not found"}

        # Check if PI is in confirmable state
        if pi.status not in ("requires_payment_method", "requires_confirmation"):
            return {"error": "payment_intent_unexpected_state",
                    "message": f"Cannot confirm PaymentIntent in status '{pi.status}'"}

        # Use provided PM or existing one
        pm_id = payment_method_id or pi.payment_method_id
        if pm_id is None:
            return {"error": "payment_intent_unexpected_state",
                    "message": "No payment method provided"}

        # Get the payment method
        pm = self._get_payment_method(pm_id)
        if pm is None:
            return {"error": "resource_missing", "message": f"PaymentMethod '{pm_id}' not found"}

        # Validate PM belongs to same customer (D6, G63)
        if pi.customer_id and pm.customer_id and pm.customer_id != pi.customer_id:
            return {"error": "payment_intent_incompatible_payment_method",
                    "message": "PaymentMethod does not belong to the PaymentIntent's customer"}

        # Advance step (after preconditions)
        self._advance_step()

        # Check for auth expiry
        self._check_authorization_expiry()

        # Attach PM to PI
        pi.payment_method_id = pm_id
        if receipt_email:
            pi.receipt_email = receipt_email

        # Check card fingerprint blocklist
        if pm.type == "card" and pm.card:
            if self._is_card_blocked(pm.card.fingerprint):
                return {"error": "card_decline_rate_limit_exceeded",
                        "message": "Card fingerprint is blocked due to fraudulent refund"}

        # Determine card behavior
        decline_error = None
        requires_3ds = False

        if pm.type == "card" and pm.card:
            # We need to map back to the card number to check behavior
            # Since we only store last4/fingerprint, we check fingerprint
            # Actually, we need to check the known test numbers.
            # The fingerprint is derived from the number, so let's check
            # behaviors by looking up in our test data.
            # For simplicity, we'll check based on the card last4 + brand combination
            # against known behaviors.

            # Find the card number by matching fingerprint
            # Since we derived fingerprint deterministically, we can reverse-lookup
            card_number = None
            for num, info in CARD_BEHAVIORS.items():
                if _generate_fingerprint(num) == pm.card.fingerprint:
                    card_number = num
                    break

            if card_number is not None:
                behavior_info = CARD_BEHAVIORS.get(card_number, {})
                behavior = behavior_info.get("behavior", "success")

                if behavior == "requires_action":
                    requires_3ds = True
                elif behavior != "success":
                    decline_code = behavior_info.get("decline_code", "generic_decline")
                    decline_error = decline_code

        # Handle 3DS / requires_action
        if requires_3ds:
            if error_on_requires_action:
                return {"error": "authentication_required",
                        "message": "This payment requires 3DS authentication",
                        "payment_intent": pi.model_dump()}

            # Handle off_session with 3DS required (R8, G26)
            if off_session:
                return {"error": "authentication_required",
                        "message": "Off-session payment requires 3DS authentication",
                        "payment_intent": pi.model_dump()}

            pi.status = "requires_action"
            result = pi.model_dump()

            if idempotency_key:
                self._store_idempotency(idempotency_key, {
                    "payment_intent_id": payment_intent_id, "payment_method_id": payment_method_id,
                    "receipt_email": receipt_email, "return_url": return_url,
                    "setup_future_usage": setup_future_usage,
                    "off_session": off_session, "error_on_requires_action": error_on_requires_action,
                }, result)
            return result

        # Handle card decline (G24, G25)
        if decline_error:
            pi.status = "requires_payment_method"
            pi.last_payment_error = {
                "type": "card_error",
                "code": decline_error,
                "decline_code": decline_error,
                "message": f"Card was declined: {decline_error}",
            }
            result = pi.model_dump()

            if idempotency_key:
                self._store_idempotency(idempotency_key, {
                    "payment_intent_id": payment_intent_id, "payment_method_id": payment_method_id,
                    "receipt_email": receipt_email, "return_url": return_url,
                    "setup_future_usage": setup_future_usage,
                    "off_session": off_session, "error_on_requires_action": error_on_requires_action,
                }, result)
            return result

        # Payment succeeds - determine capture flow
        charge_id = self._next_id("ch")

        # Check if this card should trigger a dispute after success
        trigger_dispute = False
        if card_number is not None:
            behavior_info = CARD_BEHAVIORS.get(card_number, {})
            if behavior_info.get("behavior") == "disputed":
                trigger_dispute = True

        if pi.capture_method == "automatic":
            # Automatic capture
            charge = Charge(
                charge_id=charge_id,
                payment_intent_id=pi.payment_intent_id,
                amount=pi.amount,
                amount_captured=pi.amount,
                captured=True,
                currency=pi.currency,
                customer_id=pi.customer_id,
                description=pi.description,
                paid=True,
                payment_method_id=pm_id,
                receipt_email=pi.receipt_email,
                receipt_number=_generate_receipt_number(charge_id),
                status="succeeded",
                outcome=Outcome(network_status="approved_by_network"),
                created_at=self._timestamp(),
            )
            self.config.charges[charge_id] = charge

            pi.amount_received = pi.amount
            pi.amount_capturable = 0
            pi.status = "succeeded"

            # Create BalanceTransaction (G57)
            fee = max(1, int(pi.amount * 0.029 + 30))  # 2.9% + $0.30
            self._create_balance_transaction(
                amount=pi.amount,
                currency=pi.currency,
                source_id=charge_id,
                source_type="charge",
                txn_type="charge",
                description=f"Charge for {pi.description or 'payment'}",
                fee=fee,
                fee_details=[FeeDetail(amount=fee, currency=pi.currency)],
                status="available",
            )

        else:
            # Manual capture - authorization only
            charge = Charge(
                charge_id=charge_id,
                payment_intent_id=pi.payment_intent_id,
                amount=pi.amount,
                amount_captured=0,
                captured=False,
                currency=pi.currency,
                customer_id=pi.customer_id,
                description=pi.description,
                paid=False,
                payment_method_id=pm_id,
                receipt_email=pi.receipt_email,
                receipt_number=_generate_receipt_number(charge_id),
                status="pending",
                outcome=Outcome(network_status="approved_by_network"),
                created_at=self._timestamp(),
            )
            self.config.charges[charge_id] = charge

            pi.amount_capturable = pi.amount
            pi.status = "requires_capture"

        # Trigger dispute if this card is known to cause disputes
        if trigger_dispute:
            self._create_dispute_for_charge(charge_id, reason="fraudulent")

        result = pi.model_dump()

        if idempotency_key:
            self._store_idempotency(idempotency_key, {
                "payment_intent_id": payment_intent_id, "payment_method_id": payment_method_id,
                "receipt_email": receipt_email, "return_url": return_url,
                "setup_future_usage": setup_future_usage,
                "off_session": off_session, "error_on_requires_action": error_on_requires_action,
            }, result)

        return result

    @tool
    def capture_payment_intent(
        self,
        payment_intent_id: str,
        amount_to_capture: Optional[int] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Capture funds for a PaymentIntent in requires_capture status.

        If amount_to_capture is null, captures the full amount_capturable.
        Partial capture: reduces amount_capturable, leaves PI in requires_capture
        if remaining > 0. Creates a Charge record.

        Args:
            payment_intent_id: ID of the payment intent.
            amount_to_capture: Amount to capture (null = full remaining).
            idempotency_key: Idempotency key.

        Returns:
            Updated PaymentIntent object.

        Raises:
            resource_missing: If PI not found.
            payment_intent_unexpected_state: If not requires_capture.
            charge_expired_for_capture: If auth expired (7+ steps).
            charge_already_captured: If already captured 10 times.
            amount_too_small: If partial capture below minimum.
        """
        # Idempotency check
        if idempotency_key:
            idem_result = self._check_idempotency(idempotency_key, {
                "payment_intent_id": payment_intent_id,
                "amount_to_capture": amount_to_capture,
            })
            if idem_result is not None:
                return idem_result

        pi = self._get_payment_intent(payment_intent_id)
        if pi is None:
            return {"error": "resource_missing", "message": f"PaymentIntent '{payment_intent_id}' not found"}

        # Check status (D2, G27)
        if pi.status != "requires_capture":
            return {"error": "payment_intent_unexpected_state",
                    "message": f"Cannot capture PaymentIntent in status '{pi.status}'"}

        # Advance step (after preconditions)
        self._advance_step()

        # Check for auth expiry
        self._check_authorization_expiry()

        # Check auth expiry (R1, G29)
        steps_held = self.config.current_step - pi.created_step
        if steps_held >= 7:
            pi.status = "canceled"
            pi.cancellation_reason = "abandoned"
            return {"error": "charge_expired_for_capture",
                    "message": "Authorization has expired (7 step limit)",
                    "payment_intent": pi.model_dump()}

        # Check multicapture limit (C10, G31)
        if pi.capture_count >= 10:
            return {"error": "charge_already_captured",
                    "message": "PaymentIntent has already been captured the maximum of 10 times"}

        # Determine capture amount
        if amount_to_capture is None:
            capture_amount = pi.amount_capturable
        else:
            capture_amount = amount_to_capture

        if capture_amount <= 0:
            return {"error": "amount_too_small", "message": "Capture amount must be positive"}

        if capture_amount > pi.amount_capturable:
            return {"error": "invalid_charge_amount",
                    "message": f"Capture amount {capture_amount} exceeds capturable amount {pi.amount_capturable}"}

        # Perform capture
        pi.amount_capturable -= capture_amount
        pi.amount_received += capture_amount
        pi.capture_count += 1

        # Create/update charge (G64)
        existing_charge = None
        for ch in self.config.charges.values():
            if ch.payment_intent_id == pi.payment_intent_id:
                if not ch.captured or ch.amount_captured < ch.amount:
                    existing_charge = ch
                    break

        if existing_charge is None:
            charge_id = self._next_id("ch")
            charge = Charge(
                charge_id=charge_id,
                payment_intent_id=pi.payment_intent_id,
                amount=pi.amount,
                amount_captured=capture_amount,
                captured=True,
                currency=pi.currency,
                customer_id=pi.customer_id,
                description=pi.description,
                paid=True,
                payment_method_id=pi.payment_method_id,
                receipt_number=_generate_receipt_number(charge_id),
                status="succeeded",
                outcome=Outcome(network_status="approved_by_network"),
                created_at=self._timestamp(),
            )
            self.config.charges[charge_id] = charge
        else:
            existing_charge.amount_captured += capture_amount
            existing_charge.captured = True
            if existing_charge.amount_captured >= existing_charge.amount:
                existing_charge.amount_captured = existing_charge.amount

        # Create BalanceTransaction
        fee = max(1, int(capture_amount * 0.029 + 30))
        self._create_balance_transaction(
            amount=capture_amount,
            currency=pi.currency,
            source_id=charge_id if existing_charge is None else existing_charge.charge_id,
            source_type="charge",
            txn_type="charge",
            description=f"Capture for {pi.description or 'payment'}",
            fee=fee,
            fee_details=[FeeDetail(amount=fee, currency=pi.currency)],
            status="available",
        )

        # Update PI status
        if pi.amount_capturable <= 0:
            pi.status = "succeeded"

        result = pi.model_dump()

        if idempotency_key:
            self._store_idempotency(idempotency_key, {
                "payment_intent_id": payment_intent_id,
                "amount_to_capture": amount_to_capture,
            }, result)

        return result

    @tool
    def cancel_payment_intent(
        self,
        payment_intent_id: str,
        cancellation_reason: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Cancel a PaymentIntent.

        Can only cancel if status is not succeeded, processing, or canceled.

        Args:
            payment_intent_id: ID of the payment intent.
            cancellation_reason: Reason for cancellation.
            idempotency_key: Idempotency key.

        Returns:
            Canceled PaymentIntent object.

        Raises:
            resource_missing: If PI not found.
            payment_intent_unexpected_state: If already in terminal state.
        """
        if idempotency_key:
            idem_result = self._check_idempotency(idempotency_key, {
                "payment_intent_id": payment_intent_id,
                "cancellation_reason": cancellation_reason,
            })
            if idem_result is not None:
                return idem_result

        pi = self._get_payment_intent(payment_intent_id)
        if pi is None:
            return {"error": "resource_missing", "message": f"PaymentIntent '{payment_intent_id}' not found"}

        if pi.status in ("succeeded", "processing", "canceled"):
            return {"error": "payment_intent_unexpected_state",
                    "message": f"Cannot cancel PaymentIntent in status '{pi.status}'"}

        self._advance_step()
        self._check_authorization_expiry()

        pi.status = "canceled"
        if cancellation_reason and cancellation_reason in VALID_CANCELLATION_REASONS:
            pi.cancellation_reason = cancellation_reason
        elif cancellation_reason:
            pi.cancellation_reason = cancellation_reason
        else:
            pi.cancellation_reason = "abandoned"

        result = pi.model_dump()

        if idempotency_key:
            self._store_idempotency(idempotency_key, {
                "payment_intent_id": payment_intent_id,
                "cancellation_reason": cancellation_reason,
            }, result)

        return result

    @tool
    def list_payment_intents(
        self,
        customer_id: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
        ending_before: Optional[str] = None,
    ) -> dict:
        """List PaymentIntents with pagination.

        Args:
            customer_id: Filter by customer.
            limit: Max results (1-100, default 10).
            starting_after: Cursor for forward pagination.
            ending_before: Cursor for backward pagination.

        Returns:
            Dict with 'data' and 'has_more'.
        """
        limit = max(1, min(100, limit))

        items = list(self.config.payment_intents.values())

        if customer_id is not None:
            items = [pi for pi in items if pi.customer_id == customer_id]

        return self._paginate(items, limit, starting_after, ending_before, "payment_intent_id")

    # -----------------------------------------------------------------------
    # Refund Tools
    # -----------------------------------------------------------------------

    @tool
    def create_refund(
        self,
        charge_id: Optional[str] = None,
        payment_intent_id: Optional[str] = None,
        amount: Optional[int] = None,
        reason: Optional[str] = None,
        metadata: Optional[Dict[str, str]] = None,
        idempotency_key: Optional[str] = None,
    ) -> dict:
        """Create a refund against a charge.

        charge_id and payment_intent_id are mutually exclusive.

        Args:
            charge_id: Charge to refund.
            payment_intent_id: PaymentIntent to refund (alternative).
            amount: Amount to refund (null = full remaining).
            reason: Reason (duplicate, fraudulent, requested_by_customer).
            metadata: Key-value metadata.
            idempotency_key: Idempotency key.

        Returns:
            Refund object.

        Raises:
            resource_missing: If charge/PI not found.
            charge_already_refunded: If fully refunded.
            invalid_charge_amount: If amount > remaining.
            refund_disputed_payment: If charge is disputed.
        """
        if idempotency_key:
            idem_result = self._check_idempotency(idempotency_key, {
                "charge_id": charge_id, "payment_intent_id": payment_intent_id,
                "amount": amount, "reason": reason, "metadata": metadata,
            })
            if idem_result is not None:
                return idem_result

        self._advance_step()
        self._check_dispute_deadlines()

        # Validate mutual exclusivity
        if charge_id and payment_intent_id:
            return {"error": "parameter_missing", "message": "Provide either charge_id or payment_intent_id, not both"}
        if not charge_id and not payment_intent_id:
            return {"error": "parameter_missing", "message": "Either charge_id or payment_intent_id is required"}

        # Resolve charge
        target_charge = None
        if charge_id:
            target_charge = self._get_charge(charge_id)
            if target_charge is None:
                return {"error": "resource_missing", "message": f"Charge '{charge_id}' not found"}
        elif payment_intent_id:
            pi = self._get_payment_intent(payment_intent_id)
            if pi is None:
                return {"error": "resource_missing", "message": f"PaymentIntent '{payment_intent_id}' not found"}
            # Find charge for this PI
            for ch in self.config.charges.values():
                if ch.payment_intent_id == payment_intent_id and ch.captured:
                    target_charge = ch
                    break
            if target_charge is None:
                return {"error": "resource_missing", "message": f"No captured charge found for PaymentIntent '{payment_intent_id}'"}

        # Validate charge is captured (D3, G35)
        if not target_charge.captured:
            return {"error": "charge_uncaptured",
                    "message": "Cannot refund an uncaptured charge"}

        # Check if charge is disputed (R3, G38)
        if target_charge.disputed:
            # Check if there's an active dispute
            for dispute in self.config.disputes.values():
                if dispute.charge_id == target_charge.charge_id and dispute.status in (
                    "needs_response", "under_review", "warning_needs_response",
                    "warning_under_review"
                ):
                    return {"error": "refund_disputed_payment",
                            "message": "Cannot refund a disputed charge while dispute is active"}

        # Check if fully refunded (R4, G36)
        remaining = target_charge.amount_captured - target_charge.amount_refunded
        if remaining <= 0:
            return {"error": "charge_already_refunded",
                    "message": "Charge has already been fully refunded"}

        # Determine refund amount
        if amount is None:
            refund_amount = remaining
        else:
            if amount <= 0:
                return {"error": "invalid_charge_amount", "message": "Refund amount must be positive"}
            if amount > remaining:
                return {"error": "invalid_charge_amount",
                        "message": f"Refund amount {amount} exceeds remaining unrefunded {remaining}"}
            refund_amount = amount

        # Validate reason
        if reason is not None and reason not in ("duplicate", "fraudulent", "requested_by_customer", "expired_uncaptured_charge"):
            return {"error": "parameter_invalid_integer", "message": f"Invalid reason: {reason}"}

        # Validate metadata
        meta = metadata or {}
        meta_err = _validate_metadata(meta)
        if meta_err:
            return {"error": meta_err, "message": "Metadata constraints violated"}

        # Create refund
        refund_id = self._next_id("re")
        refund = Refund(
            refund_id=refund_id,
            charge_id=target_charge.charge_id,
            payment_intent_id=target_charge.payment_intent_id,
            amount=refund_amount,
            currency=target_charge.currency,
            metadata=meta,
            reason=reason,
            status="pending",
            created_at=self._timestamp(),
        )
        self.config.refunds[refund_id] = refund

        # Update charge amounts
        target_charge.amount_refunded += refund_amount
        if target_charge.amount_refunded >= target_charge.amount_captured:
            target_charge.refunded = True

        # Create BalanceTransaction (G58)
        self._create_balance_transaction(
            amount=-refund_amount,
            currency=target_charge.currency,
            source_id=refund_id,
            source_type="refund",
            txn_type="refund",
            description=f"Refund for {target_charge.description or 'charge'}",
            fee=0,
            status="available",
        )

        # Handle fraudulent refund blocklist (R10, G49)
        if reason == "fraudulent":
            # Find the card fingerprint from the payment method
            if target_charge.payment_method_id:
                pm = self._get_payment_method(target_charge.payment_method_id)
                if pm and pm.type == "card" and pm.card:
                    self._block_card_fingerprint(pm.card.fingerprint)

            # Block the customer's email
            if target_charge.customer_id:
                customer = self._get_customer(target_charge.customer_id)
                if customer and customer.email:
                    self._block_email(customer.email)

        result = refund.model_dump()

        if idempotency_key:
            self._store_idempotency(idempotency_key, {
                "charge_id": charge_id, "payment_intent_id": payment_intent_id,
                "amount": amount, "reason": reason, "metadata": metadata,
            }, result)

        return result

    @tool
    def retrieve_refund(self, refund_id: str) -> dict:
        """Retrieve a Refund by ID.

        Args:
            refund_id: ID of the refund.

        Returns:
            Refund object.

        Raises:
            resource_missing: If not found.
        """
        refund = self._get_refund(refund_id)
        if refund is None:
            return {"error": "resource_missing", "message": f"Refund '{refund_id}' not found"}
        return refund.model_dump()

    @tool
    def update_refund(self, refund_id: str, metadata: Optional[Dict[str, str]] = None) -> dict:
        """Update metadata on a refund.

        Args:
            refund_id: ID of the refund.
            metadata: New metadata.

        Returns:
            Updated Refund object.

        Raises:
            resource_missing: If not found.
        """
        refund = self._get_refund(refund_id)
        if refund is None:
            return {"error": "resource_missing", "message": f"Refund '{refund_id}' not found"}

        if metadata is not None:
            meta_err = _validate_metadata(metadata)
            if meta_err:
                return {"error": meta_err, "message": "Metadata constraints violated"}
            refund.metadata = metadata

        return refund.model_dump()

    @tool
    def cancel_refund(self, refund_id: str) -> dict:
        """Cancel a pending refund.

        Only works if status is pending.

        Args:
            refund_id: ID of the refund.

        Returns:
            Canceled Refund object.

        Raises:
            resource_missing: If not found.
            status_transition_invalid: If not pending.
        """
        refund = self._get_refund(refund_id)
        if refund is None:
            return {"error": "resource_missing", "message": f"Refund '{refund_id}' not found"}

        if refund.status != "pending":
            return {"error": "status_transition_invalid",
                    "message": f"Cannot cancel refund in status '{refund.status}'"}

        refund.status = "canceled"

        # Revert the charge amounts
        charge = self._get_charge(refund.charge_id)
        if charge:
            charge.amount_refunded -= refund.amount
            if charge.amount_refunded < 0:
                charge.amount_refunded = 0
            charge.refunded = False

        return refund.model_dump()

    @tool
    def list_refunds(
        self,
        charge_id: Optional[str] = None,
        payment_intent_id: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
    ) -> dict:
        """List Refunds with pagination.

        Args:
            charge_id: Filter by charge.
            payment_intent_id: Filter by PaymentIntent.
            limit: Max results (1-100, default 10).
            starting_after: Cursor for pagination.

        Returns:
            Dict with 'data' and 'has_more'.
        """
        limit = max(1, min(100, limit))

        items = list(self.config.refunds.values())

        if charge_id is not None:
            items = [r for r in items if r.charge_id == charge_id]
        if payment_intent_id is not None:
            items = [r for r in items if r.payment_intent_id == payment_intent_id]

        return self._paginate(items, limit, starting_after, id_field="refund_id")

    # -----------------------------------------------------------------------
    # Dispute Tools
    # -----------------------------------------------------------------------

    @tool
    def retrieve_dispute(self, dispute_id: str) -> dict:
        """Retrieve a Dispute by ID.

        Args:
            dispute_id: ID of the dispute.

        Returns:
            Dispute object.

        Raises:
            resource_missing: If not found.
        """
        dispute = self._get_dispute(dispute_id)
        if dispute is None:
            return {"error": "resource_missing", "message": f"Dispute '{dispute_id}' not found"}
        return dispute.model_dump()

    @tool
    def update_dispute(
        self,
        dispute_id: str,
        evidence: Optional[Dict[str, str]] = None,
        metadata: Optional[Dict[str, str]] = None,
        submit: bool = False,
    ) -> dict:
        """Update evidence or metadata on a dispute.

        If evidence is provided, replaces all evidence fields.
        If submit=true, transitions to under_review.

        Args:
            dispute_id: ID of the dispute.
            evidence: Evidence fields (dict of field_name -> value).
            metadata: New metadata.
            submit: If true, submit evidence immediately.

        Returns:
            Updated Dispute object.

        Raises:
            resource_missing: If not found.
            status_transition_invalid: If wrong status.
            parameter_invalid_integer: If evidence too large.
        """
        dispute = self._get_dispute(dispute_id)
        if dispute is None:
            return {"error": "resource_missing", "message": f"Dispute '{dispute_id}' not found"}

        # Check status allows update (G43)
        if dispute.status in ("won", "lost", "prevented", "warning_closed"):
            return {"error": "status_transition_invalid",
                    "message": f"Cannot update dispute in status '{dispute.status}'"}

        if submit and dispute.status not in ("needs_response", "warning_needs_response"):
            return {"error": "status_transition_invalid",
                    "message": f"Cannot submit evidence in status '{dispute.status}'"}

        # Update evidence if provided
        if evidence is not None:
            total_chars = sum(len(v or "") for k, v in evidence.items() if isinstance(v, str))
            if total_chars > 150000:
                return {"error": "parameter_invalid_integer",
                        "message": "Combined evidence exceeds 150,000 character limit"}

            # Validate evidence field names
            for k in evidence:
                if k not in EVIDENCE_FIELDS:
                    return {"error": "parameter_invalid_integer",
                            "message": f"Unknown evidence field: {k}"}

            # Replace evidence
            dispute.evidence = {k: v for k, v in evidence.items() if v is not None}
            dispute.evidence_details.has_evidence = bool(dispute.evidence)

        # Update metadata
        if metadata is not None:
            meta_err = _validate_metadata(metadata)
            if meta_err:
                return {"error": meta_err, "message": "Metadata constraints violated"}
            dispute.metadata = metadata

        # Submit evidence
        if submit:
            dispute.status = "under_review"
            dispute.evidence_details.submission_count += 1

        self._check_dispute_deadlines()
        return dispute.model_dump()

    @tool
    def close_dispute(self, dispute_id: str) -> dict:
        """Accept a dispute and transition to lost.

        Args:
            dispute_id: ID of the dispute.

        Returns:
            Closed Dispute object (status=lost).

        Raises:
            resource_missing: If not found.
            status_transition_invalid: If already resolved.
        """
        dispute = self._get_dispute(dispute_id)
        if dispute is None:
            return {"error": "resource_missing", "message": f"Dispute '{dispute_id}' not found"}

        if dispute.status in ("won", "lost", "prevented", "warning_closed"):
            return {"error": "status_transition_invalid",
                    "message": f"Cannot close dispute in status '{dispute.status}'"}

        dispute.status = "lost"
        return dispute.model_dump()

    @tool
    def list_disputes(
        self,
        limit: int = 10,
        starting_after: Optional[str] = None,
        ending_before: Optional[str] = None,
    ) -> dict:
        """List Disputes with pagination.

        Args:
            limit: Max results (1-100, default 10).
            starting_after: Cursor for forward pagination.
            ending_before: Cursor for backward pagination.

        Returns:
            Dict with 'data' and 'has_more'.
        """
        limit = max(1, min(100, limit))

        items = list(self.config.disputes.values())
        return self._paginate(items, limit, starting_after, ending_before, "dispute_id")

    # -----------------------------------------------------------------------
    # Balance Tools
    # -----------------------------------------------------------------------

    @tool
    def retrieve_balance(self) -> dict:
        """Retrieve the account balance.

        Returns available and pending funds per currency, derived from
        BalanceTransactions.

        Returns:
            List of Balance objects (one per currency with activity).
        """
        # Group balance transactions by currency
        currency_txns: Dict[str, List[BalanceTransaction]] = {}
        for txn in self.config.balance_transactions.values():
            cur = txn.currency
            if cur not in currency_txns:
                currency_txns[cur] = []
            currency_txns[cur].append(txn)

        balances = []
        for currency, txns in sorted(currency_txns.items()):
            available_amount = 0
            pending_amount = 0
            available_sources: Dict[str, int] = {}
            pending_sources: Dict[str, int] = {}

            for txn in txns:
                if txn.status == "available":
                    available_amount += txn.net
                    src = txn.source_type
                    available_sources[src] = available_sources.get(src, 0) + txn.net
                else:
                    pending_amount += txn.net
                    src = txn.source_type
                    pending_sources[src] = pending_sources.get(src, 0) + txn.net

            balance = Balance(
                currency=currency,
                available=[BalanceEntry(amount=available_amount, source_types=available_sources)],
                pending=[BalanceEntry(amount=pending_amount, source_types=pending_sources)],
            )
            balances.append(balance.model_dump())

        return {"data": balances, "object": "balance"}

    @tool
    def list_balance_transactions(
        self,
        payout_id: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
        ending_before: Optional[str] = None,
        type: Optional[str] = None,
    ) -> dict:
        """List BalanceTransactions with pagination.

        Args:
            payout_id: Filter by payout.
            limit: Max results (1-100, default 10).
            starting_after: Cursor for forward pagination.
            ending_before: Cursor for backward pagination.
            type: Filter by transaction type.

        Returns:
            Dict with 'data' and 'has_more'.
        """
        limit = max(1, min(100, limit))

        items = list(self.config.balance_transactions.values())

        if payout_id is not None:
            items = [t for t in items if t.source_id == payout_id]
        if type is not None:
            items = [t for t in items if t.type == type]

        return self._paginate(items, limit, starting_after, ending_before, "balance_transaction_id")

    # -----------------------------------------------------------------------
    # Simulated dispute creation (for testing disputed charges)
    # -----------------------------------------------------------------------

    def _create_dispute_for_charge(self, charge_id: str, reason: str = "fraudulent") -> Optional[Dispute]:
        """Simulate a dispute being created for a charge (background process).

        This is not a tool but an internal method for testing.
        """
        charge = self._get_charge(charge_id)
        if charge is None or not charge.captured:
            return None

        # Check if dispute already exists
        for d in self.config.disputes.values():
            if d.charge_id == charge_id and d.status not in ("won", "lost", "prevented", "warning_closed"):
                return None

        dispute_id = self._next_id("du")
        now_step = self._now_step()

        dispute = Dispute(
            dispute_id=dispute_id,
            charge_id=charge_id,
            payment_intent_id=charge.payment_intent_id,
            amount=charge.amount_captured - charge.amount_refunded,
            currency=charge.currency,
            reason=reason,
            status="needs_response",
            evidence_details=EvidenceDetails(
                due_by=now_step + 7,  # 7 steps deadline (G47)
                has_evidence=False,
                past_due=False,
                submission_count=0,
            ),
            is_charge_refundable=True,
            created_at=self._timestamp(),
            created_step=now_step,
        )
        self.config.disputes[dispute_id] = dispute

        # Mark charge as disputed (G66)
        charge.disputed = True

        # Create balance transaction for dispute fee
        dispute_fee = 1500  # $15.00 dispute fee in cents
        self._create_balance_transaction(
            amount=-dispute_fee,
            currency=charge.currency,
            source_id=dispute_id,
            source_type="dispute",
            txn_type="dispute",
            description=f"Dispute fee for {charge.description or 'charge'}",
            fee=dispute_fee,
            fee_details=[FeeDetail(amount=dispute_fee, currency=charge.currency, type="dispute_fee")],
            status="pending",
        )

        return dispute


# ---------------------------------------------------------------------------
# Module Exports
# ---------------------------------------------------------------------------

DATABASE_SCHEMA = [
    Address, BillingDetails, CardDetails, Outcome, EvidenceDetails, FeeDetail,
    Customer, PaymentMethod, PaymentIntent, Charge, Refund, Dispute,
    BalanceEntry, Balance, BalanceTransaction,
    PaymentGatewayState,
]

TOOL_CLASS = PaymentGateway
