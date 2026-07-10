"""
StripePaymentIntents environment.
Simulates the full Stripe payment lifecycle: customers, payment methods,
payment intents, charges, and refunds with state transitions, card testing,
and cross-entity rules.
"""

import re
import random
import string
from typing import Dict, List, Optional, Any
from pydantic import BaseModel, Field, model_validator

from src.utils.decorator import tool


# ---------------------------------------------------------------------------
# Helper utilities
# ---------------------------------------------------------------------------

def _gen_id(prefix: str) -> str:
    """Generate a random Stripe-like ID with the given prefix."""
    suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=14))
    return f"{prefix}{suffix}"


def _now() -> int:
    """Return current Unix epoch seconds (static for reproducibility)."""
    return 1700000000


# Mapping of card numbers to simulation outcomes
# Each value is a dict with keys used during confirmation.
_CARD_OUTCOMES: Dict[str, dict] = {
    "4242424242424242": {"status": "succeeded", "outcome": {"network_status": "approved_by_network", "reason": None, "risk_level": "normal", "risk_score": 30, "seller_message": "Payment complete.", "type": "authorized"}},
    "4000056655665556": {"status": "succeeded", "outcome": {"network_status": "approved_by_network", "reason": None, "risk_level": "normal", "risk_score": 20, "seller_message": "Payment complete.", "type": "authorized"}},
    "5555555555554444": {"status": "succeeded", "outcome": {"network_status": "approved_by_network", "reason": None, "risk_level": "normal", "risk_score": 35, "seller_message": "Payment complete.", "type": "authorized"}},
    "2223003122003222": {"status": "succeeded", "outcome": {"network_status": "approved_by_network", "reason": None, "risk_level": "normal", "risk_score": 40, "seller_message": "Payment complete.", "type": "authorized"}},
    "378282246310005":  {"status": "succeeded", "outcome": {"network_status": "approved_by_network", "reason": None, "risk_level": "normal", "risk_score": 25, "seller_message": "Payment complete.", "type": "authorized"}},
    "4000002500003155": {"status": "requires_action", "outcome": None, "next_action": "use_stripe_sdk"},
    "4000002760003184": {"status": "requires_action", "outcome": None, "next_action": "use_stripe_sdk"},
    "4000000000003220": {"status": "requires_action", "outcome": None, "next_action": "use_stripe_sdk"},
    "4000000000000002": {"status": "failed", "failure_code": "card_declined", "failure_message": "Your card was declined."},
    "4000000000009995": {"status": "failed", "failure_code": "insufficient_funds", "failure_message": "Your card has insufficient funds."},
    "4000000000009987": {"status": "failed", "failure_code": "lost_card", "failure_message": "Your card was declined."},
    "4000000000009979": {"status": "failed", "failure_code": "stolen_card", "failure_message": "Your card was declined."},
    "4000000000000069": {"status": "failed", "failure_code": "expired_card", "failure_message": "Your card has expired."},
    "4000000000000119": {"status": "failed", "failure_code": "processing_error", "failure_message": "An error occurred while processing your card."},
    "4000000000000127": {"status": "failed", "failure_code": "incorrect_cvc", "failure_message": "Your card's security code is incorrect."},
    "4100000000000019": {"status": "failed", "failure_code": "processing_error", "failure_message": "An error occurred while processing your card."},
}

# Card brand detection (first few digits)
_CARD_BRANDS = {
    "4": "visa",
    "5": "mastercard",
    "2": "mastercard",
    "3": "amex",
    "6": "discover",
    "35": "jcb",
    "30": "diners",
    "36": "diners",
    "38": "diners",
    "39": "diners",
    "62": "unionpay",
}

_CARD_FUNDING = {
    "visa": "credit",
    "mastercard": "debit",
    "amex": "credit",
    "discover": "credit",
    "jcb": "credit",
    "diners": "credit",
    "unionpay": "credit",
}


def _detect_card_brand(card_number: str) -> str:
    """Detect card brand from number prefix."""
    for prefix in sorted(_CARD_BRANDS.keys(), key=len, reverse=True):
        if card_number.startswith(prefix):
            return _CARD_BRANDS[prefix]
    return "unknown"


def _last4(card_number: str) -> str:
    """Return last 4 digits."""
    return card_number[-4:]


def _fingerprint(card_number: str) -> str:
    """Simple fingerprint based on card number."""
    import hashlib
    return hashlib.sha256(card_number.encode()).hexdigest()[:16]


def _luhn_check(card_number: str) -> bool:
    """Simple Luhn check (basic)."""
    if not card_number.isdigit():
        return False
    return True  # simplified; just check digits


# ---------------------------------------------------------------------------
# Database Schema – Pydantic models
# ---------------------------------------------------------------------------

class Address(BaseModel):
    """Mailing address fields."""
    city: Optional[str] = Field(default=None, description="City")
    country: Optional[str] = Field(default=None, description="Two-letter country code")
    line1: Optional[str] = Field(default=None, description="Address line 1")
    line2: Optional[str] = Field(default=None, description="Address line 2")
    postal_code: Optional[str] = Field(default=None, description="Postal / ZIP code")
    state: Optional[str] = Field(default=None, description="State / province")


class BillingDetails(BaseModel):
    """Billing information attached to payment methods and charges."""
    address: Address = Field(default_factory=Address, description="Billing address")
    email: Optional[str] = Field(default=None, description="Billing email")
    name: Optional[str] = Field(default=None, description="Billing name")
    phone: Optional[str] = Field(default=None, description="Billing phone")


class CardDetails(BaseModel):
    """Card-specific details when type=card."""
    brand: str = Field(default="visa", description="Card brand")
    last4: str = Field(default="4242", description="Last 4 digits")
    exp_month: int = Field(default=12, ge=1, le=12, description="Expiration month")
    exp_year: int = Field(default=2027, description="Expiration year")
    fingerprint: str = Field(default="", description="Unique fingerprint")
    funding: str = Field(default="credit", description="Funding type")
    country: str = Field(default="US", description="Card country")
    checks: dict = Field(default_factory=lambda: {"address_line1_check": "pass", "address_postal_code_check": "pass", "cvc_check": "pass"}, description="Card check results")


class Outcome(BaseModel):
    """Network outcome for a charge."""
    network_status: Optional[str] = Field(default=None, description="Network status")
    reason: Optional[str] = Field(default=None, description="Reason for outcome")
    risk_level: Optional[str] = Field(default=None, description="Risk level")
    risk_score: Optional[int] = Field(default=None, description="Risk score")
    seller_message: Optional[str] = Field(default=None, description="Seller-facing message")
    type: Optional[str] = Field(default=None, description="Outcome type")


class LastPaymentError(BaseModel):
    """Error from last failed payment attempt."""
    type: Optional[str] = Field(default=None, description="Error type")
    code: Optional[str] = Field(default=None, description="Error code")
    message: Optional[str] = Field(default=None, description="Error message")
    charge: Optional[str] = Field(default=None, description="Charge ID if created")


# ---------------------------------------------------------------------------
# Main entity models
# ---------------------------------------------------------------------------

class Customer(BaseModel):
    """A Stripe customer."""
    id: str = Field(default="", description="Unique identifier, auto-generated with prefix cus_")
    name: Optional[str] = Field(default=None, max_length=500, description="Customer's full name")
    email: Optional[str] = Field(default=None, max_length=512, description="Email address")
    phone: Optional[str] = Field(default=None, max_length=50, description="Phone number")
    description: Optional[str] = Field(default=None, max_length=500, description="Arbitrary description")
    balance: int = Field(default=0, description="Account balance in cents (negative = credit)")
    currency: Optional[str] = Field(default=None, description="Default currency (ISO 4217 lowercase)")
    delinquent: bool = Field(default=False, description="Whether customer has unpaid invoices")
    address: Address = Field(default_factory=Address, description="Mailing address")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value store")
    created: int = Field(default=0, description="Creation time as Unix epoch seconds")
    livemode: bool = Field(default=False, description="Whether in live mode")


class PaymentMethod(BaseModel):
    """A Stripe payment method."""
    id: str = Field(default="", description="Unique identifier, auto-generated with prefix pm_")
    type: str = Field(default="card", description="Type of payment method")
    customer: Optional[str] = Field(default=None, description="Customer ID this PM is saved to")
    billing_details: BillingDetails = Field(default_factory=BillingDetails, description="Billing information")
    card: CardDetails = Field(default_factory=CardDetails, description="Card-specific details when type=card")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value store")
    created: int = Field(default=0, description="Creation time as Unix epoch seconds")
    livemode: bool = Field(default=False, description="Live mode flag")


class PaymentIntent(BaseModel):
    """A Stripe PaymentIntent."""
    id: str = Field(default="", description="Unique identifier, auto-generated with prefix pi_")
    amount: int = Field(default=0, ge=0, description="Amount in smallest currency unit")
    amount_capturable: int = Field(default=0, ge=0, description="Amount still capturable")
    amount_received: int = Field(default=0, ge=0, description="Amount received so far")
    currency: str = Field(default="usd", description="Three-letter ISO 4217 currency code")
    customer: Optional[str] = Field(default=None, description="Customer ID")
    payment_method: Optional[str] = Field(default=None, description="Payment method ID attached")
    status: str = Field(default="requires_payment_method", description="Current status")
    capture_method: str = Field(default="automatic", description="automatic or manual")
    confirmation_method: str = Field(default="automatic", description="automatic or manual")
    description: Optional[str] = Field(default=None, max_length=500, description="Description")
    receipt_email: Optional[str] = Field(default=None, max_length=800, description="Email for receipt")
    statement_descriptor: Optional[str] = Field(default=None, max_length=22, description="Statement descriptor")
    statement_descriptor_suffix: Optional[str] = Field(default=None, max_length=22, description="Statement descriptor suffix")
    last_payment_error: Optional[LastPaymentError] = Field(default=None, description="Error from last failed attempt")
    cancellation_reason: Optional[str] = Field(default=None, description="Why canceled")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value store")
    created: int = Field(default=0, description="Creation time as Unix epoch seconds")
    livemode: bool = Field(default=False, description="Live mode flag")


class Charge(BaseModel):
    """A Stripe charge."""
    id: str = Field(default="", description="Unique identifier, auto-generated with prefix ch_")
    amount: int = Field(default=0, ge=0, description="Amount in smallest currency unit")
    amount_captured: int = Field(default=0, ge=0, description="Amount captured")
    amount_refunded: int = Field(default=0, ge=0, description="Amount refunded")
    currency: str = Field(default="usd", description="Three-letter ISO 4217 currency code")
    customer: Optional[str] = Field(default=None, description="Customer ID")
    payment_intent: Optional[str] = Field(default=None, description="Parent PaymentIntent ID")
    payment_method: Optional[str] = Field(default=None, description="Payment method used")
    description: Optional[str] = Field(default=None, max_length=500, description="An arbitrary string attached to the charge")
    status: str = Field(default="succeeded", description="Status: succeeded, pending, failed")
    captured: bool = Field(default=False, description="Whether charge has been captured")
    paid: bool = Field(default=False, description="Whether charge was paid")
    refunded: bool = Field(default=False, description="Whether fully refunded")
    disputed: bool = Field(default=False, description="Whether disputed")
    billing_details: BillingDetails = Field(default_factory=BillingDetails, description="Billing info at time of transaction")
    outcome: Optional[Outcome] = Field(default=None, description="Network outcome")
    failure_code: Optional[str] = Field(default=None, description="Failure code if failed")
    failure_message: Optional[str] = Field(default=None, description="Failure message if failed")
    receipt_email: Optional[str] = Field(default=None, description="Email receipt was sent to")
    receipt_url: Optional[str] = Field(default=None, description="URL for receipt")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value store")
    created: int = Field(default=0, description="Creation time as Unix epoch seconds")


class Refund(BaseModel):
    """A Stripe refund."""
    id: str = Field(default="", description="Unique identifier, auto-generated with prefix re_")
    amount: int = Field(default=0, ge=0, description="Amount refunded in smallest currency unit")
    charge: Optional[str] = Field(default=None, description="Charge ID being refunded")
    payment_intent: Optional[str] = Field(default=None, description="PaymentIntent ID being refunded")
    currency: str = Field(default="usd", description="Three-letter ISO 4217 currency code")
    status: str = Field(default="succeeded", description="Status: pending, requires_action, succeeded, failed, canceled")
    reason: Optional[str] = Field(default=None, description="Reason: duplicate, fraudulent, requested_by_customer, expired_uncaptured_charge")
    failure_reason: Optional[str] = Field(default=None, description="Why refund failed")
    metadata: Dict[str, str] = Field(default_factory=dict, description="Key-value store")
    created: int = Field(default=0, description="Creation time as Unix epoch seconds")


# ---------------------------------------------------------------------------
# Supported currencies
# ---------------------------------------------------------------------------

_SUPPORTED_CURRENCIES = {
    "usd", "eur", "gbp", "cad", "aud", "jpy", "cny", "inr", "brl", "chf",
    "sek", "nok", "dkk", "nzd", "sgd", "hkd", "krw", "zar", "mxn", "try",
    "rub", "pln", "thb", "idr", "myr", "php", "czk", "ils", "clp", "aed",
    "cop", "sar", "twd", "bgn", "hrk", "huf", "isk", "lkr", "ltl", "lvl",
    "mkd", "ron", "rsd", "sos", "tnd"
}


def _validate_email(email: Optional[str]) -> Optional[str]:
    """Basic email validation. Returns error message or None."""
    if email is None:
        return None
    pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    if not re.match(pattern, email):
        return f"Invalid email: {email}"
    if len(email) > 512:
        return f"Email too long (max 512 chars)"
    return None


def _validate_currency(currency: Optional[str]) -> Optional[str]:
    """Validate currency code."""
    if currency is None:
        return None
    if currency not in _SUPPORTED_CURRENCIES:
        return f"Unsupported currency: {currency}"
    return None


# ---------------------------------------------------------------------------
# Main scenario model
# ---------------------------------------------------------------------------

class StripePaymentIntentsScenario(BaseModel):
    """Top-level scenario model holding the full Stripe state."""
    current_time: str = Field(default="2024-01-01T00:00:00Z", description="Current time as ISO-8601 string")
    customers: Dict[str, Customer] = Field(default_factory=dict, description="Customers keyed by ID")
    payment_methods: Dict[str, PaymentMethod] = Field(default_factory=dict, description="Payment methods keyed by ID")
    payment_intents: Dict[str, PaymentIntent] = Field(default_factory=dict, description="Payment intents keyed by ID")
    charges: Dict[str, Charge] = Field(default_factory=dict, description="Charges keyed by ID")
    refunds: Dict[str, Refund] = Field(default_factory=dict, description="Refunds keyed by ID")


DATABASE_SCHEMA = [
    Address,
    BillingDetails,
    CardDetails,
    Outcome,
    LastPaymentError,
    Customer,
    PaymentMethod,
    PaymentIntent,
    Charge,
    Refund,
    StripePaymentIntentsScenario,
]


# ---------------------------------------------------------------------------
# Environment class
# ---------------------------------------------------------------------------

class StripePaymentIntents:
    """Stripe Payment Intents API environment.

    Simulates the full payment lifecycle: customers, payment methods,
    payment intents, charges, and refunds. Supports state transitions,
    card testing with various outcomes, and cross-entity rules.
    """

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = StripePaymentIntentsScenario(**config)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_customer(self, customer_id: str) -> Customer:
        """Retrieve a customer or raise ValueError."""
        cus = self.config.customers.get(customer_id)
        if cus is None:
            raise ValueError(f"No such customer: '{customer_id}'")
        return cus

    def _get_payment_method(self, pm_id: str) -> PaymentMethod:
        """Retrieve a payment method or raise ValueError."""
        pm = self.config.payment_methods.get(pm_id)
        if pm is None:
            raise ValueError(f"No such payment method: '{pm_id}'")
        return pm

    def _get_payment_intent(self, pi_id: str) -> PaymentIntent:
        """Retrieve a payment intent or raise ValueError."""
        pi = self.config.payment_intents.get(pi_id)
        if pi is None:
            raise ValueError(f"No such payment intent: '{pi_id}'")
        return pi

    def _get_charge(self, charge_id: str) -> Charge:
        """Retrieve a charge or raise ValueError."""
        ch = self.config.charges.get(charge_id)
        if ch is None:
            raise ValueError(f"No such charge: '{charge_id}'")
        return ch

    def _get_refund(self, refund_id: str) -> Refund:
        """Retrieve a refund or raise ValueError."""
        ref = self.config.refunds.get(refund_id)
        if ref is None:
            raise ValueError(f"No such refund: '{refund_id}'")
        return ref

    def _create_charge_from_pi(self, pi: PaymentIntent) -> Charge:
        """Create a Charge object from a confirmed PaymentIntent."""
        ch_id = _gen_id("ch_")
        now = _now()
        pm = self.config.payment_methods.get(pi.payment_method) if pi.payment_method else None

        charge = Charge(
            id=ch_id,
            amount=pi.amount,
            amount_captured=0,
            amount_refunded=0,
            currency=pi.currency,
            customer=pi.customer,
            payment_intent=pi.id,
            payment_method=pi.payment_method,
            description=pi.description,
            status="succeeded",
            captured=(pi.capture_method == "automatic"),
            paid=True,
            refunded=False,
            disputed=False,
            billing_details=pm.billing_details if pm else BillingDetails(),
            outcome=Outcome(
                network_status="approved_by_network",
                reason=None,
                risk_level="normal",
                risk_score=30,
                seller_message="Payment complete.",
                type="authorized",
            ),
            receipt_email=pi.receipt_email,
            receipt_url=f"https://dashboard.stripe.com/receipts/{ch_id}",
            metadata=pi.metadata.copy(),
            created=now,
        )

        if pi.capture_method == "automatic":
            charge.amount_captured = pi.amount
        else:
            charge.amount_captured = 0

        self.config.charges[ch_id] = charge
        return charge

    # ------------------------------------------------------------------
    # Customer tools
    # ------------------------------------------------------------------

    @tool
    def customer_create(
        self,
        name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        description: Optional[str] = None,
        balance: int = 0,
        currency: Optional[str] = None,
        address: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Create a new customer.

        Args:
            name: Customer's full name.
            email: Email address.
            phone: Phone number.
            description: Arbitrary description.
            balance: Initial account balance in cents.
            currency: Default currency (ISO 4217 lowercase).
            address: Mailing address dict (city, country, line1, line2, postal_code, state).
            metadata: Key-value pairs.

        Returns:
            The created customer object as a dict.
        """
        if email is not None:
            err = _validate_email(email)
            if err:
                raise ValueError(err)
        if currency is not None:
            err = _validate_currency(currency)
            if err:
                raise ValueError(err)

        cus_id = _gen_id("cus_")
        addr_obj = Address(**(address or {}))
        meta = {k: str(v) for k, v in (metadata or {}).items()}
        # Validate metadata keys max 40, values max 500
        for k, v in meta.items():
            if len(k) > 40:
                raise ValueError(f"Metadata key too long (max 40 chars): {k}")
            if len(v) > 500:
                raise ValueError(f"Metadata value too long (max 500 chars): {v}")

        customer = Customer(
            id=cus_id,
            name=name,
            email=email,
            phone=phone,
            description=description,
            balance=balance,
            currency=currency,
            address=addr_obj,
            metadata=meta,
            created=_now(),
        )

        self.config.customers[cus_id] = customer
        return customer.model_dump()

    @tool
    def customer_retrieve(self, customer: str) -> dict:
        """Retrieve a customer by ID.

        Args:
            customer: Customer ID (cus_xxx).

        Returns:
            The customer object as a dict.
        """
        cus = self._get_customer(customer)
        return cus.model_dump()

    @tool
    def customer_update(
        self,
        customer: str,
        name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        description: Optional[str] = None,
        balance: Optional[int] = None,
        address: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Update a customer's properties.

        Args:
            customer: Customer ID.
            name: New full name (null = no change).
            email: New email (null = no change).
            phone: New phone (null = no change).
            description: New description (null = no change).
            balance: New balance (null = no change).
            address: New address dict (null = no change).
            metadata: New metadata (null = no change).

        Returns:
            The updated customer object as a dict.
        """
        cus = self._get_customer(customer)

        if email is not None:
            err = _validate_email(email)
            if err:
                raise ValueError(err)
            cus.email = email
        if name is not None:
            cus.name = name
        if phone is not None:
            cus.phone = phone
        if description is not None:
            cus.description = description
        if balance is not None:
            cus.balance = balance
        if address is not None:
            cus.address = Address(**address)
        if metadata is not None:
            meta = {k: str(v) for k, v in metadata.items()}
            for k, v in meta.items():
                if len(k) > 40:
                    raise ValueError(f"Metadata key too long (max 40 chars): {k}")
                if len(v) > 500:
                    raise ValueError(f"Metadata value too long (max 500 chars): {v}")
            cus.metadata = meta

        return cus.model_dump()

    @tool
    def customer_list(
        self,
        limit: int = 10,
        starting_after: Optional[str] = None,
        email: Optional[str] = None,
    ) -> dict:
        """List customers with pagination.

        Args:
            limit: Max records to return (1-100).
            starting_after: Cursor for pagination (customer ID).
            email: Filter by exact email.

        Returns:
            Dict with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        customers = list(self.config.customers.values())

        if email is not None:
            customers = [c for c in customers if c.email == email]

        # Sort by created asc, then id asc for deterministic order
        customers.sort(key=lambda c: (c.created, c.id))

        if starting_after is not None:
            idx = next((i for i, c in enumerate(customers) if c.id == starting_after), -1)
            if idx >= 0:
                customers = customers[idx + 1:]

        has_more = len(customers) > limit
        data = [c.model_dump() for c in customers[:limit]]
        return {"data": data, "has_more": has_more}

    @tool
    def customer_delete(self, customer: str) -> dict:
        """Delete a customer.

        Args:
            customer: Customer ID.

        Returns:
            Dict with id and deleted: True.
        """
        cus = self._get_customer(customer)
        if cus.balance != 0:
            raise ValueError(f"Cannot delete customer '{customer}' because balance is not zero ({cus.balance})")
        del self.config.customers[customer]
        return {"id": customer, "deleted": True}

    # ------------------------------------------------------------------
    # Payment Method tools
    # ------------------------------------------------------------------

    @tool
    def payment_method_create(
        self,
        type: str = "card",
        card_number: Optional[str] = None,
        card_exp_month: Optional[int] = None,
        card_exp_year: Optional[int] = None,
        card_cvc: Optional[str] = None,
        billing_details: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Create a card payment method.

        Args:
            type: Must be 'card'.
            card_number: Card number (e.g., '4242424242424242').
            card_exp_month: Expiration month (1-12).
            card_exp_year: Expiration year (e.g., 2027).
            card_cvc: CVC code.
            billing_details: Billing info dict (address, email, name, phone).
            metadata: Key-value pairs.

        Returns:
            The created payment method object as a dict.
        """
        if type != "card":
            raise ValueError(f"Unsupported payment method type: '{type}'. Only 'card' is supported.")

        if card_number is None:
            card_number = "4242424242424242"
        if card_exp_month is None:
            card_exp_month = 12
        if card_exp_year is None:
            card_exp_year = 2027

        # Check for declined card numbers on creation (some cards should error on create)
        # For now, only certain cards cause errors on creation if they are invalid formats
        if not card_number.isdigit() or len(card_number) < 13:
            raise ValueError("Invalid card number.")

        # Check if card is in the outcome map (simulate known test cards)
        outcome = _CARD_OUTCOMES.get(card_number)
        if outcome and outcome.get("status") == "failed":
            # Cards that are "failed" on payment are still creatable as payment methods
            # Only truly invalid cards should raise errors here
            pass

        brand = _detect_card_brand(card_number)
        last4 = _last4(card_number)
        fp = _fingerprint(card_number)
        funding = _CARD_FUNDING.get(brand, "credit")

        pm_id = _gen_id("pm_")
        bd = BillingDetails(**(billing_details or {}))
        meta = {k: str(v) for k, v in (metadata or {}).items()}
        for k, v in meta.items():
            if len(k) > 40:
                raise ValueError(f"Metadata key too long (max 40 chars): {k}")
            if len(v) > 500:
                raise ValueError(f"Metadata value too long (max 500 chars): {v}")

        card_details = CardDetails(
            brand=brand,
            last4=last4,
            exp_month=card_exp_month,
            exp_year=card_exp_year,
            fingerprint=fp,
            funding=funding,
            country="US",
            checks={"address_line1_check": "pass", "address_postal_code_check": "pass", "cvc_check": "pass"},
        )

        pm = PaymentMethod(
            id=pm_id,
            type="card",
            billing_details=bd,
            card=card_details,
            metadata=meta,
            created=_now(),
        )

        self.config.payment_methods[pm_id] = pm
        return pm.model_dump()

    @tool
    def payment_method_retrieve(self, payment_method: str) -> dict:
        """Retrieve a payment method by ID.

        Args:
            payment_method: PaymentMethod ID (pm_xxx).

        Returns:
            The payment method object as a dict.
        """
        pm = self._get_payment_method(payment_method)
        return pm.model_dump()

    @tool
    def payment_method_attach(self, payment_method: str, customer: str) -> dict:
        """Attach a payment method to a customer.

        Args:
            payment_method: PaymentMethod ID.
            customer: Customer ID.

        Returns:
            The updated payment method object as a dict.
        """
        pm = self._get_payment_method(payment_method)
        cus = self._get_customer(customer)

        if pm.customer is not None and pm.customer != customer:
            raise ValueError(f"Payment method '{payment_method}' is already attached to a different customer.")

        pm.customer = customer
        return pm.model_dump()

    @tool
    def payment_method_detach(self, payment_method: str) -> dict:
        """Detach a payment method from its customer.

        Args:
            payment_method: PaymentMethod ID.

        Returns:
            The updated payment method object as a dict with customer set to null.
        """
        pm = self._get_payment_method(payment_method)
        pm.customer = None
        return pm.model_dump()

    @tool
    def payment_method_list(
        self,
        customer: str,
        type: str = "card",
        limit: int = 10,
    ) -> dict:
        """List payment methods for a customer.

        Args:
            customer: Customer ID.
            type: Filter by type (e.g., 'card').
            limit: Max records (1-100).

        Returns:
            Dict with 'data' list and 'has_more' boolean.
        """
        cus = self._get_customer(customer)
        limit = max(1, min(100, limit))

        methods = [
            pm for pm in self.config.payment_methods.values()
            if pm.customer == customer and pm.type == type
        ]
        methods.sort(key=lambda pm: (pm.created, pm.id))

        has_more = len(methods) > limit
        data = [pm.model_dump() for pm in methods[:limit]]
        return {"data": data, "has_more": has_more}

    # ------------------------------------------------------------------
    # PaymentIntent tools
    # ------------------------------------------------------------------

    @tool
    def payment_intent_create(
        self,
        amount: int,
        currency: str = "usd",
        customer: Optional[str] = None,
        payment_method: Optional[str] = None,
        capture_method: str = "automatic",
        confirmation_method: str = "automatic",
        description: Optional[str] = None,
        receipt_email: Optional[str] = None,
        statement_descriptor: Optional[str] = None,
        statement_descriptor_suffix: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Create a new PaymentIntent.

        Args:
            amount: Amount in smallest currency unit.
            currency: ISO 4217 lowercase currency code.
            customer: Customer ID.
            payment_method: PaymentMethod ID to attach.
            capture_method: 'automatic' or 'manual'.
            confirmation_method: 'automatic' or 'manual'.
            description: Description (max 500 chars).
            receipt_email: Email for receipt.
            statement_descriptor: Max 22 chars.
            statement_descriptor_suffix: Max 22 chars.
            metadata: Key-value pairs.

        Returns:
            The created PaymentIntent object as a dict with status requires_payment_method.
        """
        if amount < 0:
            raise ValueError(f"Invalid amount: {amount}. Amount must be non-negative.")
        if amount > 99999999:
            raise ValueError(f"Amount too large: {amount}.")

        err = _validate_currency(currency)
        if err:
            raise ValueError(err)

        if capture_method not in ("automatic", "manual"):
            raise ValueError(f"Invalid capture_method: '{capture_method}'. Must be 'automatic' or 'manual'.")
        if confirmation_method not in ("automatic", "manual"):
            raise ValueError(f"Invalid confirmation_method: '{confirmation_method}'. Must be 'automatic' or 'manual'.")

        if statement_descriptor is not None and len(statement_descriptor) > 22:
            raise ValueError("statement_descriptor must be at most 22 characters.")
        if statement_descriptor_suffix is not None and len(statement_descriptor_suffix) > 22:
            raise ValueError("statement_descriptor_suffix must be at most 22 characters.")
        if receipt_email is not None:
            err = _validate_email(receipt_email)
            if err:
                raise ValueError(err)
        if description is not None and len(description) > 500:
            raise ValueError("description must be at most 500 characters.")

        if customer is not None:
            self._get_customer(customer)

        if payment_method is not None:
            pm = self._get_payment_method(payment_method)

        meta = {k: str(v) for k, v in (metadata or {}).items()}
        for k, v in meta.items():
            if len(k) > 40:
                raise ValueError(f"Metadata key too long (max 40 chars): {k}")
            if len(v) > 500:
                raise ValueError(f"Metadata value too long (max 500 chars): {v}")

        pi_id = _gen_id("pi_")
        pi = PaymentIntent(
            id=pi_id,
            amount=amount,
            amount_capturable=0,
            amount_received=0,
            currency=currency,
            customer=customer,
            payment_method=payment_method,
            status="requires_payment_method",
            capture_method=capture_method,
            confirmation_method=confirmation_method,
            description=description,
            receipt_email=receipt_email,
            statement_descriptor=statement_descriptor,
            statement_descriptor_suffix=statement_descriptor_suffix,
            metadata=meta,
            created=_now(),
        )

        self.config.payment_intents[pi_id] = pi
        return pi.model_dump()

    @tool
    def payment_intent_retrieve(self, payment_intent: str) -> dict:
        """Retrieve a PaymentIntent by ID.

        Args:
            payment_intent: PaymentIntent ID (pi_xxx).

        Returns:
            The PaymentIntent object as a dict.
        """
        pi = self._get_payment_intent(payment_intent)
        return pi.model_dump()

    @tool
    def payment_intent_update(
        self,
        payment_intent: str,
        amount: Optional[int] = None,
        currency: Optional[str] = None,
        description: Optional[str] = None,
        receipt_email: Optional[str] = None,
        metadata: Optional[dict] = None,
        statement_descriptor: Optional[str] = None,
        statement_descriptor_suffix: Optional[str] = None,
    ) -> dict:
        """Update a PaymentIntent.

        Args:
            payment_intent: PaymentIntent ID.
            amount: New amount (null = no change).
            currency: New currency (null = no change); cannot change after creation.
            description: New description (null = no change).
            receipt_email: New receipt email (null = no change).
            metadata: New metadata (null = no change).
            statement_descriptor: New statement descriptor (null = no change).
            statement_descriptor_suffix: New suffix (null = no change).

        Returns:
            The updated PaymentIntent object as a dict.
        """
        pi = self._get_payment_intent(payment_intent)

        if pi.status in ("succeeded", "canceled"):
            raise ValueError(f"Cannot update PaymentIntent '{payment_intent}' because it is already {pi.status}.")

        if currency is not None and currency != pi.currency:
            raise ValueError("Cannot change currency after creation.")

        if amount is not None:
            if amount < 0:
                raise ValueError(f"Invalid amount: {amount}.")
            pi.amount = amount

        if description is not None:
            if len(description) > 500:
                raise ValueError("description must be at most 500 characters.")
            pi.description = description

        if receipt_email is not None:
            err = _validate_email(receipt_email)
            if err:
                raise ValueError(err)
            pi.receipt_email = receipt_email

        if statement_descriptor is not None:
            if len(statement_descriptor) > 22:
                raise ValueError("statement_descriptor must be at most 22 characters.")
            pi.statement_descriptor = statement_descriptor

        if statement_descriptor_suffix is not None:
            if len(statement_descriptor_suffix) > 22:
                raise ValueError("statement_descriptor_suffix must be at most 22 characters.")
            pi.statement_descriptor_suffix = statement_descriptor_suffix

        if metadata is not None:
            meta = {k: str(v) for k, v in metadata.items()}
            for k, v in meta.items():
                if len(k) > 40:
                    raise ValueError(f"Metadata key too long (max 40 chars): {k}")
                if len(v) > 500:
                    raise ValueError(f"Metadata value too long (max 500 chars): {v}")
            pi.metadata = meta

        return pi.model_dump()

    @tool
    def payment_intent_confirm(
        self,
        payment_intent: str,
        payment_method: Optional[str] = None,
        receipt_email: Optional[str] = None,
    ) -> dict:
        """Confirm the PaymentIntent, attempting to complete payment.

        On success creates a Charge and sets status to succeeded.
        May require 3DS (requires_action) or fail (returns to requires_payment_method).

        Args:
            payment_intent: PaymentIntent ID.
            payment_method: PaymentMethod ID to use (attaches if provided).
            receipt_email: Override receipt email.

        Returns:
            The updated PaymentIntent object as a dict.
        """
        pi = self._get_payment_intent(payment_intent)

        if pi.status in ("succeeded", "canceled"):
            raise ValueError(
                f"Cannot confirm PaymentIntent '{payment_intent}' because it is already {pi.status}."
            )

        if receipt_email is not None:
            err = _validate_email(receipt_email)
            if err:
                raise ValueError(err)
            pi.receipt_email = receipt_email

        # Handle payment method
        pm_obj = None
        if payment_method is not None:
            pm_obj = self._get_payment_method(payment_method)
            pi.payment_method = payment_method
            # Attach to customer if PI has a customer
            if pi.customer is not None and pm_obj.customer is None:
                pm_obj.customer = pi.customer

        if pi.payment_method is None:
            raise ValueError(
                f"Cannot confirm PaymentIntent '{payment_intent}' without a payment method."
            )

        # Get the payment method to look up card number
        if pm_obj is None:
            pm_obj = self._get_payment_method(pi.payment_method)

        card_number = None
        # We need to find what card number maps to this fingerprint
        # Since we don't store the full card number, we look up by the fingerprint
        # Actually, for simplicity, we'll look up based on the card details
        last4 = pm_obj.card.last4
        brand = pm_obj.card.brand

        # Since we don't store the full number, we need to figure out the outcome
        # Let's check by fingerprint - we'll iterate through known cards
        outcome_info = None
        fp = pm_obj.card.fingerprint

        # We'll try to find the card by checking all known test cards
        for test_num, outcome in _CARD_OUTCOMES.items():
            if _fingerprint(test_num) == fp:
                outcome_info = outcome
                card_number = test_num
                break

        # If we didn't find the card, use a default successful outcome
        if outcome_info is None:
            outcome_info = {"status": "succeeded", "outcome": {
                "network_status": "approved_by_network",
                "reason": None,
                "risk_level": "normal",
                "risk_score": 30,
                "seller_message": "Payment complete.",
                "type": "authorized",
            }}

        if outcome_info["status"] == "requires_action":
            # 3DS required
            pi.status = "requires_action"
            pi.last_payment_error = None
            return pi.model_dump()

        elif outcome_info["status"] == "failed":
            # Card declined / error
            pi.last_payment_error = LastPaymentError(
                type="card_error",
                code=outcome_info["failure_code"],
                message=outcome_info["failure_message"],
                charge=None,
            )
            pi.status = "requires_payment_method"
            return pi.model_dump()

        else:
            # Success
            if pi.capture_method == "manual":
                pi.status = "requires_capture"
                pi.amount_capturable = pi.amount
            else:
                pi.status = "succeeded"
                pi.amount_received = pi.amount
                pi.amount_capturable = 0

            # Create charge
            charge = self._create_charge_from_pi(pi)

            # Set payment method billing details if available
            if pm_obj:
                charge.billing_details = pm_obj.billing_details

            pi.last_payment_error = None
            return pi.model_dump()

    @tool
    def payment_intent_cancel(
        self,
        payment_intent: str,
        cancellation_reason: Optional[str] = None,
    ) -> dict:
        """Cancel a PaymentIntent.

        Args:
            payment_intent: PaymentIntent ID.
            cancellation_reason: Why canceled (duplicate, fraudulent, requested_by_customer, abandoned).

        Returns:
            The canceled PaymentIntent object as a dict.
        """
        pi = self._get_payment_intent(payment_intent)

        if pi.status in ("succeeded", "canceled"):
            raise ValueError(f"Cannot cancel PaymentIntent '{payment_intent}' because it is already {pi.status}.")

        if pi.status == "processing":
            # Some payment methods can be canceled while processing
            # For simplicity, allow cancel from processing
            pass

        valid_reasons = {"duplicate", "fraudulent", "requested_by_customer", "abandoned", "failed_invoice"}
        if cancellation_reason is not None and cancellation_reason not in valid_reasons:
            raise ValueError(
                f"Invalid cancellation_reason: '{cancellation_reason}'. "
                f"Must be one of: {', '.join(sorted(valid_reasons))}"
            )

        pi.status = "canceled"
        pi.cancellation_reason = cancellation_reason
        pi.last_payment_error = None
        return pi.model_dump()

    @tool
    def payment_intent_capture(
        self,
        payment_intent: str,
        amount_to_capture: Optional[int] = None,
    ) -> dict:
        """Capture funds from a PaymentIntent in manual capture mode.

        Args:
            payment_intent: PaymentIntent ID.
            amount_to_capture: Amount to capture (partial), null = full amount.

        Returns:
            The updated PaymentIntent object as a dict.
        """
        pi = self._get_payment_intent(payment_intent)

        if pi.status != "requires_capture":
            raise ValueError(
                f"Cannot capture PaymentIntent '{payment_intent}' with status '{pi.status}'. "
                f"Only 'requires_capture' status can be captured."
            )

        capture_amount = amount_to_capture if amount_to_capture is not None else pi.amount

        if capture_amount <= 0:
            raise ValueError("amount_to_capture must be positive.")
        if capture_amount > pi.amount_capturable:
            raise ValueError(
                f"Cannot capture {capture_amount} > amount_capturable {pi.amount_capturable}."
            )

        pi.amount_capturable -= capture_amount
        pi.amount_received += capture_amount

        if pi.amount_received >= pi.amount:
            pi.status = "succeeded"

        # Update the associated charge
        charge = None
        for ch in self.config.charges.values():
            if ch.payment_intent == pi.id:
                charge = ch
                break

        if charge is not None:
            charge.amount_captured += capture_amount
            charge.captured = True
            if pi.status == "succeeded" and charge.amount_captured >= charge.amount:
                charge.status = "succeeded"

        return pi.model_dump()

    @tool
    def payment_intent_list(
        self,
        customer: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
        created: Optional[dict] = None,
    ) -> dict:
        """List all PaymentIntents with filtering and pagination.

        Args:
            customer: Filter by customer ID.
            limit: Max records (1-100).
            starting_after: Cursor for pagination.
            created: Filter by creation time range, e.g., {gt: 1234567890}.

        Returns:
            Dict with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        pis = list(self.config.payment_intents.values())

        if customer is not None:
            pis = [pi for pi in pis if pi.customer == customer]

        if created is not None:
            for op, val in created.items():
                if op == "gt":
                    pis = [pi for pi in pis if pi.created > val]
                elif op == "gte":
                    pis = [pi for pi in pis if pi.created >= val]
                elif op == "lt":
                    pis = [pi for pi in pis if pi.created < val]
                elif op == "lte":
                    pis = [pi for pi in pis if pi.created <= val]

        pis.sort(key=lambda pi: (pi.created, pi.id))

        if starting_after is not None:
            idx = next((i for i, p in enumerate(pis) if p.id == starting_after), -1)
            if idx >= 0:
                pis = pis[idx + 1:]

        has_more = len(pis) > limit
        data = [pi.model_dump() for pi in pis[:limit]]
        return {"data": data, "has_more": has_more}

    # ------------------------------------------------------------------
    # Charge tools
    # ------------------------------------------------------------------

    @tool
    def charge_retrieve(self, charge: str) -> dict:
        """Retrieve a charge by ID.

        Args:
            charge: Charge ID (ch_xxx).

        Returns:
            The charge object as a dict.
        """
        ch = self._get_charge(charge)
        return ch.model_dump()

    @tool
    def charge_list(
        self,
        customer: Optional[str] = None,
        payment_intent: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
        created: Optional[dict] = None,
    ) -> dict:
        """List charges with filtering and pagination.

        Args:
            customer: Filter by customer ID.
            payment_intent: Filter by PaymentIntent ID.
            limit: Max records (1-100).
            starting_after: Cursor for pagination.
            created: Filter by creation time range.

        Returns:
            Dict with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        charges = list(self.config.charges.values())

        if customer is not None:
            charges = [c for c in charges if c.customer == customer]
        if payment_intent is not None:
            charges = [c for c in charges if c.payment_intent == payment_intent]

        if created is not None:
            for op, val in created.items():
                if op == "gt":
                    charges = [c for c in charges if c.created > val]
                elif op == "gte":
                    charges = [c for c in charges if c.created >= val]
                elif op == "lt":
                    charges = [c for c in charges if c.created < val]
                elif op == "lte":
                    charges = [c for c in charges if c.created <= val]

        charges.sort(key=lambda c: (c.created, c.id))

        if starting_after is not None:
            idx = next((i for i, c in enumerate(charges) if c.id == starting_after), -1)
            if idx >= 0:
                charges = charges[idx + 1:]

        has_more = len(charges) > limit
        data = [c.model_dump() for c in charges[:limit]]
        return {"data": data, "has_more": has_more}

    @tool
    def charge_update(
        self,
        charge: str,
        description: Optional[str] = None,
        metadata: Optional[dict] = None,
        receipt_email: Optional[str] = None,
    ) -> dict:
        """Update a charge's metadata/description/receipt_email.

        Args:
            charge: Charge ID.
            description: New description (null = no change).
            metadata: New metadata (null = no change).
            receipt_email: New receipt email (null = no change).

        Returns:
            The updated charge object as a dict.
        """
        ch = self._get_charge(charge)

        if description is not None:
            if len(description) > 500:
                raise ValueError("description must be at most 500 characters.")
            ch.description = description

        if receipt_email is not None:
            err = _validate_email(receipt_email)
            if err:
                raise ValueError(err)
            ch.receipt_email = receipt_email

        if metadata is not None:
            meta = {k: str(v) for k, v in metadata.items()}
            for k, v in meta.items():
                if len(k) > 40:
                    raise ValueError(f"Metadata key too long (max 40 chars): {k}")
                if len(v) > 500:
                    raise ValueError(f"Metadata value too long (max 500 chars): {v}")
            ch.metadata = meta

        return ch.model_dump()

    # ------------------------------------------------------------------
    # Refund tools
    # ------------------------------------------------------------------

    @tool
    def refund_create(
        self,
        charge: Optional[str] = None,
        payment_intent: Optional[str] = None,
        amount: Optional[int] = None,
        reason: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Refund a charge or PaymentIntent (full or partial).

        One of charge or payment_intent must be provided.

        Args:
            charge: Charge ID to refund.
            payment_intent: PaymentIntent ID to refund (alternative to charge).
            amount: Amount to refund in cents, null = full amount.
            reason: duplicate, fraudulent, requested_by_customer.
            metadata: Key-value pairs.

        Returns:
            The created refund object as a dict.
        """
        if charge is None and payment_intent is None:
            raise ValueError("Either 'charge' or 'payment_intent' must be provided.")

        if charge is not None and payment_intent is not None:
            raise ValueError("Provide either 'charge' or 'payment_intent', not both.")

        valid_reasons = {"duplicate", "fraudulent", "requested_by_customer", "expired_uncaptured_charge"}
        if reason is not None and reason not in valid_reasons:
            raise ValueError(
                f"Invalid reason: '{reason}'. Must be one of: {', '.join(sorted(valid_reasons))}"
            )

        target_charge = None
        target_pi = None
        refund_currency = "usd"
        max_refundable = 0

        if charge is not None:
            target_charge = self._get_charge(charge)
            refund_currency = target_charge.currency
            max_refundable = target_charge.amount_captured - target_charge.amount_refunded
            if target_charge.payment_intent:
                target_pi = self.config.payment_intents.get(target_charge.payment_intent)
        else:
            target_pi = self._get_payment_intent(payment_intent)
            refund_currency = target_pi.currency
            # Find charge associated with this PI
            for ch in self.config.charges.values():
                if ch.payment_intent == target_pi.id:
                    target_charge = ch
                    break
            if target_charge:
                max_refundable = target_charge.amount_captured - target_charge.amount_refunded
            else:
                max_refundable = target_pi.amount_received

        refund_amount = amount if amount is not None else max_refundable

        if refund_amount <= 0:
            raise ValueError("Refund amount must be positive.")
        if refund_amount > max_refundable:
            raise ValueError(
                f"Cannot refund {refund_amount}. Maximum refundable amount is {max_refundable}."
            )

        meta = {k: str(v) for k, v in (metadata or {}).items()}
        for k, v in meta.items():
            if len(k) > 40:
                raise ValueError(f"Metadata key too long (max 40 chars): {k}")
            if len(v) > 500:
                raise ValueError(f"Metadata value too long (max 500 chars): {v}")

        refund_id = _gen_id("re_")
        ref = Refund(
            id=refund_id,
            amount=refund_amount,
            charge=target_charge.id if target_charge else None,
            payment_intent=target_pi.id if target_pi else None,
            currency=refund_currency,
            status="succeeded",
            reason=reason,
            metadata=meta,
            created=_now(),
        )

        # Update charge
        if target_charge:
            target_charge.amount_refunded += refund_amount
            if target_charge.amount_refunded >= target_charge.amount_captured:
                target_charge.refunded = True

        # Update PI amount_received
        if target_pi:
            target_pi.amount_received -= refund_amount
            if target_pi.amount_received < 0:
                target_pi.amount_received = 0

        self.config.refunds[refund_id] = ref
        return ref.model_dump()

    @tool
    def refund_retrieve(self, refund: str) -> dict:
        """Retrieve a refund by ID.

        Args:
            refund: Refund ID (re_xxx).

        Returns:
            The refund object as a dict.
        """
        ref = self._get_refund(refund)
        return ref.model_dump()

    @tool
    def refund_update(
        self,
        refund: str,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Update a refund's metadata.

        Args:
            refund: Refund ID.
            metadata: New metadata (null = no change).

        Returns:
            The updated refund object as a dict.
        """
        ref = self._get_refund(refund)

        if metadata is not None:
            meta = {k: str(v) for k, v in metadata.items()}
            for k, v in meta.items():
                if len(k) > 40:
                    raise ValueError(f"Metadata key too long (max 40 chars): {k}")
                if len(v) > 500:
                    raise ValueError(f"Metadata value too long (max 500 chars): {v}")
            ref.metadata = meta

        return ref.model_dump()

    @tool
    def refund_list(
        self,
        charge: Optional[str] = None,
        payment_intent: Optional[str] = None,
        limit: int = 10,
        starting_after: Optional[str] = None,
    ) -> dict:
        """List refunds with filtering and pagination.

        Args:
            charge: Filter by charge ID.
            payment_intent: Filter by PaymentIntent ID.
            limit: Max records (1-100).
            starting_after: Cursor for pagination.

        Returns:
            Dict with 'data' list and 'has_more' boolean.
        """
        limit = max(1, min(100, limit))
        refunds = list(self.config.refunds.values())

        if charge is not None:
            refunds = [r for r in refunds if r.charge == charge]
        if payment_intent is not None:
            refunds = [r for r in refunds if r.payment_intent == payment_intent]

        refunds.sort(key=lambda r: (r.created, r.id))

        if starting_after is not None:
            idx = next((i for i, r in enumerate(refunds) if r.id == starting_after), -1)
            if idx >= 0:
                refunds = refunds[idx + 1:]

        has_more = len(refunds) > limit
        data = [r.model_dump() for r in refunds[:limit]]
        return {"data": data, "has_more": has_more}

    @tool
    def refund_cancel(self, refund: str) -> dict:
        """Cancel a refund with pending status.

        Only works if refund status is pending.

        Args:
            refund: Refund ID.

        Returns:
            The refund object as a dict with status 'canceled'.
        """
        ref = self._get_refund(refund)

        if ref.status != "pending":
            raise ValueError(
                f"Cannot cancel refund '{refund}' with status '{ref.status}'. "
                f"Only 'pending' refunds can be canceled."
            )

        ref.status = "canceled"

        # Revert charge refund amounts
        if ref.charge:
            ch = self.config.charges.get(ref.charge)
            if ch:
                ch.amount_refunded -= ref.amount
                if ch.amount_refunded < 0:
                    ch.amount_refunded = 0
                ch.refunded = ch.amount_refunded >= ch.amount_captured

        # Revert PI amount_received
        if ref.payment_intent:
            pi = self.config.payment_intents.get(ref.payment_intent)
            if pi:
                pi.amount_received += ref.amount

        return ref.model_dump()


TOOL_CLASS = StripePaymentIntents
