from typing import Dict, List, Optional, Union, Any
from pydantic import BaseModel, Field
from src.utils.decorator import tool

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
SUPPORTED_CURRENCIES: set = {
    "usd", "eur", "gbp", "jpy", "cad", "aud", "chf", "cny", "sek",
    "nok", "dkk", "nzd", "sgd", "hkd", "krw", "inr", "brl", "zar",
    "mxn", "try",
}

ZERO_DECIMAL_CURRENCIES: set = {"jpy", "krw"}

# Test card number -> behaviour
CARD_TEST_DATA: Dict[str, dict] = {
    "4242424242424242": {
        "brand": "visa", "funding": "credit", "result": "success",
    },
    "4000056655665556": {
        "brand": "visa", "funding": "debit", "result": "success",
    },
    "5555555555554444": {
        "brand": "mastercard", "funding": "credit", "result": "success",
    },
    "2223003122003222": {
        "brand": "mastercard", "funding": "credit", "result": "success",
    },
    "378282246310005": {
        "brand": "amex", "funding": "credit", "result": "success",
    },
    "4000000000003220": {
        "brand": "visa", "funding": "credit", "result": "requires_action",
    },
    "4000000000000002": {
        "brand": "visa", "funding": "credit", "result": "declined",
        "failure_code": "card_declined",
        "failure_message": "Your card was declined.",
    },
    "4000000000009995": {
        "brand": "visa", "funding": "credit", "result": "declined",
        "failure_code": "insufficient_funds",
        "failure_message": "Your card has insufficient funds.",
    },
    "4000000000009987": {
        "brand": "visa", "funding": "credit", "result": "declined",
        "failure_code": "lost_card",
        "failure_message": "This card was reported lost.",
    },
    "4000000000009979": {
        "brand": "visa", "funding": "credit", "result": "declined",
        "failure_code": "stolen_card",
        "failure_message": "This card was reported stolen.",
    },
    # Test card that creates a dispute on successful charge
    "4000000000001976": {
        "brand": "visa", "funding": "credit", "result": "success_with_dispute",
    },
}

DISPUTE_REASONS: set = {
    "bank_cannot_process", "check_returned", "credit_not_processed",
    "customer_initiated", "debit_not_authorized", "duplicate", "fraudulent",
    "general", "incorrect_account_details", "insufficient_funds",
    "noncompliant", "product_not_received", "product_unacceptable",
    "subscription_canceled", "unrecognized",
}

CANCELABLE_STATUSES: set = {
    "requires_payment_method", "requires_capture", "requires_confirmation",
    "requires_action",
}

MAX_CONFIRMATION_ATTEMPTS: int = 3

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _determine_card_brand(number: str) -> str:
    """Determine card brand from the first few digits."""
    clean = number.replace(" ", "").replace("-", "")
    if clean.startswith("4"):
        return "visa"
    if clean.startswith(("51", "52", "53", "54", "55")) or clean.startswith("222"):
        return "mastercard"
    if clean.startswith("34") or clean.startswith("37"):
        return "amex"
    if clean.startswith("6011") or clean.startswith("65"):
        return "discover"
    if clean.startswith("36") or clean.startswith("38") or clean.startswith("300"):
        return "diners"
    if clean.startswith("35"):
        return "jcb"
    if clean.startswith("62"):
        return "unionpay"
    return "unknown"


def _validate_metadata(metadata: dict) -> None:
    """Validate metadata constraints. Raises ValueError on violation."""
    if metadata is None:
        return
    if len(metadata) > 50:
        raise ValueError("Metadata can have at most 50 keys.")
    for k, v in metadata.items():
        if not isinstance(k, str) or len(k) > 500:
            raise ValueError("Metadata keys must be strings with max 500 characters.")
        if not isinstance(v, str) or len(v) > 500:
            raise ValueError("Metadata values must be strings with max 500 characters.")


def _validate_currency(currency: str) -> None:
    """Raise ValueError if currency is not supported."""
    if currency not in SUPPORTED_CURRENCIES:
        raise ValueError(f"Unsupported currency '{currency}'.")


def _validate_amount(amount: int, currency: str) -> None:
    """Validate amount constraints. Raises ValueError on violation."""
    if amount <= 0:
        raise ValueError("Amount must be positive.")
    if amount > 99999999:  # 8 digits max
        raise ValueError("Amount exceeds maximum of 8 digits.")
    if currency not in ZERO_DECIMAL_CURRENCIES and amount < 50:
        raise ValueError(
            "Amount must be at least 50 for non-zero-decimal currencies."
        )


def _build_card_details(card_number: str) -> dict:
    """Build card details dict from a test card number (no full PAN)."""
    test_info = CARD_TEST_DATA.get(card_number, {
        "brand": _determine_card_brand(card_number),
        "funding": "credit",
        "result": "success",
    })
    last4 = card_number[-4:]
    brand = test_info["brand"]
    return {
        "brand": brand,
        "country": "US",
        "exp_month": 12,
        "exp_year": 2030,
        "last4": last4,
        "funding": test_info.get("funding", "credit"),
        "networks": {"available": [brand], "preferred": brand},
        "three_d_secure_usage": {"supported": True},
    }


def _lookup_card_test_result(card_details: dict) -> dict:
    """Given a card details dict, return the test result info.

    Because the full PAN is never stored, this relies on the last4
    to look up the test card.  If the last4 is ambiguous or unknown,
    defaults to success.
    """
    last4 = card_details.get("last4", "")
    # Find all test cards with matching last4
    matches = []
    for number, info in CARD_TEST_DATA.items():
        if number[-4:] == last4:
            matches.append(info)
    if len(matches) == 1:
        return matches[0]
    # If none or multiple matches, default to success
    return {"result": "success"}


# ---------------------------------------------------------------------------
# Pydantic Models
# ---------------------------------------------------------------------------

class Customer(BaseModel):
    """A customer you can charge."""
    id: str = Field(..., description="Unique identifier, auto-generated with pattern: cus_ prefix + alphanumeric.")
    name: Optional[str] = Field(default=None, description="Full name or business name, max 256 characters.")
    email: Optional[str] = Field(default=None, description="Email address, max 512 characters.")
    phone: Optional[str] = Field(default=None, description="Phone number, max 20 characters.")
    description: Optional[str] = Field(default=None, description="Arbitrary description, max 500 characters.")
    address: Optional[dict] = Field(default=None, description="Customer's address object.")
    shipping: Optional[dict] = Field(default=None, description="Shipping information.")
    balance: int = Field(default=0, ge=0, description="Credit balance in smallest currency unit.")
    currency: Optional[str] = Field(default=None, description="Three-letter ISO 4217 lowercase currency code.")
    delinquent: bool = Field(default=False, description="Whether the customer has an unpaid invoice.")
    created: int = Field(..., description="Unix timestamp of when this customer was created. Immutable.")
    metadata: dict = Field(default={}, description="Key-value store, up to 50 keys, each key/value max 500 chars.")
    invoice_prefix: str = Field(..., description="Prefix for invoice numbers.")
    tax_exempt: str = Field(default="none", description="Tax exemption status: 'none', 'exempt', or 'reverse'.")


class PaymentIntent(BaseModel):
    """The core payment tracking object."""
    id: str = Field(..., description="Unique identifier, auto-generated with pattern: pi_ prefix + alphanumeric.")
    amount: int = Field(..., ge=0, description="Amount to collect in smallest currency unit.")
    amount_capturable: int = Field(default=0, ge=0, description="Amount still capturable.")
    amount_received: int = Field(default=0, ge=0, description="Amount received so far.")
    currency: str = Field(..., description="Three-letter ISO 4217 lowercase currency code.")
    status: str = Field(default="requires_payment_method", description="Current status in the PaymentIntent state machine.")
    capture_method: str = Field(default="automatic", description="'automatic' or 'manual'.")
    confirmation_method: str = Field(default="automatic", description="'automatic' or 'manual'.")
    client_secret: str = Field(..., description="Secret key for client-side confirmation.")
    customer: Optional[str] = Field(default=None, description="ID of the Customer this PaymentIntent is for.")
    description: Optional[str] = Field(default=None, description="Description, max 500 characters.")
    payment_method: Optional[str] = Field(default=None, description="ID of the PaymentMethod used.")
    payment_method_types: List[str] = Field(default=["card"], description="Allowed payment method types.")
    receipt_email: Optional[str] = Field(default=None, description="Email for receipt, max 800 characters.")
    shipping: Optional[dict] = Field(default=None, description="Shipping information.")
    statement_descriptor: Optional[str] = Field(default=None, description="Statement descriptor, max 22 characters.")
    statement_descriptor_suffix: Optional[str] = Field(default=None, description="Suffix appended to account statement prefix, max 22 characters.")
    last_payment_error: Optional[dict] = Field(default=None, description="Error from last failed payment attempt.")
    latest_charge: Optional[str] = Field(default=None, description="ID of the most recent Charge created.")
    next_action: Optional[dict] = Field(default=None, description="Next action required from the customer.")
    canceled_at: Optional[int] = Field(default=None, description="Unix timestamp of when canceled.")
    cancellation_reason: Optional[str] = Field(default=None, description="Reason for cancellation.")
    created: int = Field(..., description="Unix timestamp of when created. Immutable.")
    metadata: dict = Field(default={}, description="Key-value store.")


class Charge(BaseModel):
    """A single attempt to move money into the account."""
    id: str = Field(..., description="Unique identifier, auto-generated with pattern: ch_ prefix + alphanumeric.")
    amount: int = Field(..., ge=0, description="Amount charged in smallest currency unit.")
    amount_captured: int = Field(default=0, ge=0, description="Amount captured.")
    amount_refunded: int = Field(default=0, ge=0, description="Amount refunded.")
    currency: str = Field(..., description="Three-letter ISO 4217 lowercase currency code.")
    status: str = Field(default="succeeded", description="Payment status: 'succeeded', 'pending', 'failed'.")
    captured: bool = Field(default=True, description="Whether the charge has been captured.")
    paid: bool = Field(default=True, description="Whether payment was successfully completed.")
    refunded: bool = Field(default=False, description="Whether the charge is fully refunded.")
    disputed: bool = Field(default=False, description="Whether the charge has an active dispute.")
    balance_transaction: Optional[str] = Field(default=None, description="ID of the balance transaction.")
    billing_details: dict = Field(default={}, description="Billing information at time of transaction.")
    customer: Optional[str] = Field(default=None, description="ID of the Customer charged.")
    description: Optional[str] = Field(default=None, description="Description, max 500 characters.")
    failure_code: Optional[str] = Field(default=None, description="Error code if failed.")
    failure_message: Optional[str] = Field(default=None, description="Error message if failed.")
    outcome: Optional[dict] = Field(default=None, description="Outcome details.")
    payment_intent: Optional[str] = Field(default=None, description="ID of the parent PaymentIntent.")
    payment_method: Optional[str] = Field(default=None, description="ID of the PaymentMethod used.")
    payment_method_details: Optional[dict] = Field(default=None, description="Payment method details at time of charge.")
    receipt_email: Optional[str] = Field(default=None, description="Email receipt sent to, max 800 characters.")
    receipt_number: Optional[str] = Field(default=None, description="Receipt number.")
    receipt_url: Optional[str] = Field(default=None, description="URL to downloadable receipt.")
    shipping: Optional[dict] = Field(default=None, description="Shipping information.")
    statement_descriptor: Optional[str] = Field(default=None, description="Statement descriptor, max 22 characters.")
    created: int = Field(..., description="Unix timestamp of when created. Immutable.")
    metadata: dict = Field(default={}, description="Key-value store.")


class Refund(BaseModel):
    """Refunds a charge partially or fully."""
    id: str = Field(..., description="Unique identifier, auto-generated with pattern: re_ prefix + alphanumeric.")
    amount: int = Field(..., ge=0, description="Amount refunded in smallest currency unit.")
    currency: str = Field(..., description="Three-letter ISO 4217 lowercase currency code.")
    charge: Optional[str] = Field(default=None, description="ID of the Charge being refunded.")
    payment_intent: Optional[str] = Field(default=None, description="ID of the PaymentIntent being refunded.")
    status: str = Field(default="succeeded", description="Refund status: 'pending', 'requires_action', 'succeeded', 'failed', 'canceled'.")
    reason: Optional[str] = Field(default=None, description="Reason for refund.")
    failure_balance_transaction: Optional[str] = Field(default=None, description="Balance transaction describing failure impact.")
    failure_reason: Optional[str] = Field(default=None, description="Reason refund failed.")
    created: int = Field(..., description="Unix timestamp of when created. Immutable.")
    metadata: dict = Field(default={}, description="Key-value store.")


class Dispute(BaseModel):
    """Occurs when a customer questions a charge with their card issuer."""
    id: str = Field(..., description="Unique identifier, auto-generated with pattern: du_ prefix + alphanumeric.")
    amount: int = Field(..., ge=0, description="Amount disputed in smallest currency unit.")
    currency: str = Field(..., description="Three-letter ISO 4217 lowercase currency code.")
    charge: str = Field(..., description="ID of the Charge being disputed.")
    payment_intent: Optional[str] = Field(default=None, description="ID of the PaymentIntent being disputed.")
    status: str = Field(default="needs_response", description="Current dispute status.")
    reason: str = Field(..., description="Reason given by cardholder for the dispute.")
    evidence: dict = Field(default={}, description="Evidence submitted to contest the dispute.")
    evidence_details: dict = Field(
        default={"due_by": 0, "has_evidence": False, "past_due": False, "submission_count": 0},
        description="Submission status.",
    )
    is_charge_refundable: bool = Field(default=True, description="Whether the charge can still be refunded.")
    created: int = Field(..., description="Unix timestamp of when created. Immutable.")
    metadata: dict = Field(default={}, description="Key-value store.")


class PaymentMethod(BaseModel):
    """Stores payment method details (card, bank account, etc.) securely."""
    id: str = Field(..., description="Unique identifier, auto-generated with pattern: pm_ prefix + alphanumeric.")
    type: str = Field(..., description="Payment method type: 'card', 'us_bank_account', 'link'.")
    customer: Optional[str] = Field(default=None, description="ID of the Customer this PM is saved to.")
    billing_details: dict = Field(default={}, description="Billing information.")
    card: Optional[dict] = Field(default=None, description="Card details, present if type is 'card'.")
    us_bank_account: Optional[dict] = Field(default=None, description="Bank account details, present if type is 'us_bank_account'.")
    created: int = Field(..., description="Unix timestamp of when created. Immutable.")
    metadata: dict = Field(default={}, description="Key-value store.")
    livemode: bool = Field(default=False, description="Live mode flag.")


class StripePaymentsState(BaseModel):
    """Top-level scenario model holding the full Stripe Payments state."""
    current_time: int = Field(default=1700000000, description="Current Unix timestamp, advances with each operation.")
    next_customer_num: int = Field(default=1, ge=1, description="Counter for Customer ID generation.")
    next_pi_num: int = Field(default=1, ge=1, description="Counter for PaymentIntent ID generation.")
    next_ch_num: int = Field(default=1, ge=1, description="Counter for Charge ID generation.")
    next_re_num: int = Field(default=1, ge=1, description="Counter for Refund ID generation.")
    next_du_num: int = Field(default=1, ge=1, description="Counter for Dispute ID generation.")
    next_pm_num: int = Field(default=1, ge=1, description="Counter for PaymentMethod ID generation.")
    customers: Dict[str, Customer] = Field(default={}, description="Customers keyed by Customer ID.")
    payment_intents: Dict[str, PaymentIntent] = Field(default={}, description="PaymentIntents keyed by PaymentIntent ID.")
    charges: Dict[str, Charge] = Field(default={}, description="Charges keyed by Charge ID.")
    refunds: Dict[str, Refund] = Field(default={}, description="Refunds keyed by Refund ID.")
    disputes: Dict[str, Dispute] = Field(default={}, description="Disputes keyed by Dispute ID.")
    payment_methods: Dict[str, PaymentMethod] = Field(default={}, description="PaymentMethods keyed by PaymentMethod ID.")
    # Internal state: maps PI ID -> number of confirmation attempts.
    # Stored in the top-level model so it round-trips via model_dump() but
    # does NOT appear in any PaymentIntent API output.
    confirmation_attempts_map: Dict[str, int] = Field(
        default={},
        description="Internal counter of confirmation attempts per PaymentIntent ID.",
    )


DATABASE_SCHEMA = [Customer, PaymentIntent, Charge, Refund, Dispute, PaymentMethod, StripePaymentsState]

# ---------------------------------------------------------------------------
# Environment Class
# ---------------------------------------------------------------------------

class StripePayments:
    """Faithful reproduction of Stripe's REST API for payment processing."""

    def __init__(self, config: dict):
        """Initialize the environment; ALL state lives in self.config."""
        self.config = StripePaymentsState(**config)

    # -----------------------------------------------------------------------
    # Internal helpers
    # -----------------------------------------------------------------------

    def _advance_time(self) -> int:
        """Advance the current time by 1 and return the new value."""
        self.config.current_time += 1
        return self.config.current_time

    def _next_customer_id(self) -> str:
        n = self.config.next_customer_num
        self.config.next_customer_num += 1
        return f"cus_{n:05d}"

    def _next_pi_id(self) -> str:
        n = self.config.next_pi_num
        self.config.next_pi_num += 1
        return f"pi_{n:05d}"

    def _next_ch_id(self) -> str:
        n = self.config.next_ch_num
        self.config.next_ch_num += 1
        return f"ch_{n:05d}"

    def _next_re_id(self) -> str:
        n = self.config.next_re_num
        self.config.next_re_num += 1
        return f"re_{n:05d}"

    def _next_du_id(self) -> str:
        n = self.config.next_du_num
        self.config.next_du_num += 1
        return f"du_{n:05d}"

    def _next_pm_id(self) -> str:
        n = self.config.next_pm_num
        self.config.next_pm_num += 1
        return f"pm_{n:05d}"

    def _get_customer_or_error(self, customer_id: str) -> Customer:
        """Get customer or raise ValueError with 404."""
        if customer_id not in self.config.customers:
            raise ValueError(f"404: Customer '{customer_id}' not found.")
        return self.config.customers[customer_id]

    def _get_pi_or_error(self, pi_id: str) -> PaymentIntent:
        """Get PaymentIntent or raise ValueError with 404."""
        if pi_id not in self.config.payment_intents:
            raise ValueError(f"404: PaymentIntent '{pi_id}' not found.")
        return self.config.payment_intents[pi_id]

    def _get_charge_or_error(self, charge_id: str) -> Charge:
        """Get Charge or raise ValueError with 404."""
        if charge_id not in self.config.charges:
            raise ValueError(f"404: Charge '{charge_id}' not found.")
        return self.config.charges[charge_id]

    def _get_refund_or_error(self, refund_id: str) -> Refund:
        """Get Refund or raise ValueError with 404."""
        if refund_id not in self.config.refunds:
            raise ValueError(f"404: Refund '{refund_id}' not found.")
        return self.config.refunds[refund_id]

    def _get_dispute_or_error(self, dispute_id: str) -> Dispute:
        """Get Dispute or raise ValueError with 404."""
        if dispute_id not in self.config.disputes:
            raise ValueError(f"404: Dispute '{dispute_id}' not found.")
        return self.config.disputes[dispute_id]

    def _get_pm_or_error(self, pm_id: str) -> PaymentMethod:
        """Get PaymentMethod or raise ValueError with 404."""
        if pm_id not in self.config.payment_methods:
            raise ValueError(f"404: PaymentMethod '{pm_id}' not found.")
        return self.config.payment_methods[pm_id]

    def _apply_metadata(self, metadata: Optional[dict]) -> dict:
        """Validate and return metadata dict (or empty default)."""
        if metadata is None:
            return {}
        _validate_metadata(metadata)
        return dict(metadata)

    # --- confirmation-attempt tracking (stored in separate map) ---

    def _get_confirmation_attempts(self, pi_id: str) -> int:
        """Return the number of confirmation attempts for a PaymentIntent."""
        return self.config.confirmation_attempts_map.get(pi_id, 0)

    def _increment_confirmation_attempts(self, pi_id: str) -> int:
        """Increment and return the new count."""
        cur = self._get_confirmation_attempts(pi_id)
        cur += 1
        self.config.confirmation_attempts_map[pi_id] = cur
        return cur

    # --- charge / dispute helpers ---

    def _create_charge_from_pi(self, pi: PaymentIntent, pm_id: str, captured: bool, now: int) -> Charge:
        """Create a new Charge entity for a PaymentIntent."""
        ch_id = self._next_ch_id()
        bt_id = f"txn_{ch_id}"
        charge = Charge(
            id=ch_id,
            amount=pi.amount,
            amount_captured=pi.amount if captured else 0,
            amount_refunded=0,
            currency=pi.currency,
            status="succeeded",
            captured=captured,
            paid=captured,
            refunded=False,
            disputed=False,
            balance_transaction=bt_id,
            billing_details={},
            customer=pi.customer,
            description=pi.description,
            payment_intent=pi.id,
            payment_method=pm_id,
            receipt_email=pi.receipt_email,
            shipping=pi.shipping,
            statement_descriptor=pi.statement_descriptor,
            created=now,
        )
        pm = self.config.payment_methods.get(pm_id)
        if pm and pm.card:
            charge.payment_method_details = {
                "type": "card",
                "card": {
                    "brand": pm.card.get("brand"),
                    "country": pm.card.get("country"),
                    "exp_month": pm.card.get("exp_month"),
                    "exp_year": pm.card.get("exp_year"),
                    "last4": pm.card.get("last4"),
                    "funding": pm.card.get("funding"),
                },
            }
        self.config.charges[ch_id] = charge
        pi.latest_charge = ch_id
        return charge

    def _maybe_create_dispute(self, pi: PaymentIntent, charge: Charge, now: int) -> None:
        """If the payment method used is a dispute-test card, auto-create a Dispute."""
        pm_id = pi.payment_method
        if pm_id is None:
            return
        pm = self.config.payment_methods.get(pm_id)
        if pm is None or pm.card is None:
            return
        test_info = _lookup_card_test_result(pm.card)
        if test_info.get("result") == "success_with_dispute":
            du_id = self._next_du_id()
            dispute = Dispute(
                id=du_id,
                amount=charge.amount,
                currency=charge.currency,
                charge=charge.id,
                payment_intent=pi.id,
                status="needs_response",
                reason="fraudulent",
                evidence={},
                evidence_details={
                    "due_by": now + 7 * 86400,
                    "has_evidence": False,
                    "past_due": False,
                    "submission_count": 0,
                },
                is_charge_refundable=True,
                created=now,
            )
            self.config.disputes[du_id] = dispute
            charge.disputed = True

    def _confirm_pi_logic(self, pi: PaymentIntent, payment_method: Optional[str],
                          return_url: Optional[str]) -> None:
        """Execute the confirmation logic for a PaymentIntent in-place.

        Assumes pi.status is 'requires_payment_method' or 'requires_confirmation'.
        Mutates pi directly.  Raises ValueError for bad states / declines.
        """
        if pi.status not in ("requires_payment_method", "requires_confirmation"):
            raise ValueError(
                "400: PaymentIntent cannot be confirmed in status "
                f"'{pi.status}'. Must be 'requires_payment_method' or "
                "'requires_confirmation'."
            )

        # Increment confirmation attempts (stored in separate map)
        attempts = self._increment_confirmation_attempts(pi.id)
        if attempts > MAX_CONFIRMATION_ATTEMPTS:
            now_cancel = self._advance_time()
            pi.status = "canceled"
            pi.canceled_at = now_cancel
            raise ValueError(
                "402: Maximum confirmation attempts reached. "
                "PaymentIntent has been canceled."
            )

        # Set payment method if provided
        if payment_method is not None:
            self._get_pm_or_error(payment_method)  # validate exists
            pm = self.config.payment_methods[payment_method]

            # A detached PaymentMethod (customer is None) cannot be used
            # for *any* payment, regardless of whether the PI has a customer.
            if pm.customer is None:
                raise ValueError(
                    "400: This PaymentMethod has been detached and cannot "
                    "be used for payments."
                )

            # If the PI has a customer, the PM must be attached to them.
            if pi.customer is not None and pm.customer != pi.customer:
                raise ValueError(
                    "400: PaymentMethod is not attached to the customer "
                    "of this PaymentIntent."
                )
            pi.payment_method = payment_method

        if pi.payment_method is None:
            raise ValueError(
                "400: This PaymentIntent requires a payment method."
            )

        pm = self.config.payment_methods[pi.payment_method]

        if pm.type == "card" and pm.card:
            test_info = _lookup_card_test_result(pm.card)
            result = test_info.get("result", "success")

            if result in ("success", "success_with_dispute"):
                now = self._advance_time()
                if pi.capture_method == "manual":
                    pi.status = "requires_capture"
                    pi.amount_capturable = pi.amount
                    pi.amount_received = 0
                    charge = self._create_charge_from_pi(pi, pi.payment_method, captured=False, now=now)
                    if result == "success_with_dispute":
                        self._maybe_create_dispute(pi, charge, now)
                else:
                    pi.status = "succeeded"
                    pi.amount_capturable = 0
                    pi.amount_received = pi.amount
                    charge = self._create_charge_from_pi(pi, pi.payment_method, captured=True, now=now)
                    if result == "success_with_dispute":
                        self._maybe_create_dispute(pi, charge, now)

            elif result == "requires_action":
                pi.status = "requires_action"
                pi.next_action = {
                    "type": "redirect_to_url",
                    "redirect_to_url": {
                        "url": "https://payments.stripe.com/3ds/authenticate/start",
                        "return_url": return_url or "https://example.com/return",
                    },
                }

            elif result == "declined":
                pi.status = "requires_payment_method"
                pi.last_payment_error = {
                    "type": "card_error",
                    "code": test_info.get("failure_code", "card_declined"),
                    "decline_code": test_info.get("failure_code", "card_declined"),
                    "message": test_info.get("failure_message", "Your card was declined."),
                    "charge": None,
                    "payment_method": {"id": pm.id, "type": "card"},
                }
                raise ValueError(
                    f"402: {test_info.get('failure_message', 'Your card was declined.')}"
                )
        else:
            now = self._advance_time()
            if pi.capture_method == "manual":
                pi.status = "requires_capture"
                pi.amount_capturable = pi.amount
                pi.amount_received = 0
                self._create_charge_from_pi(pi, pi.payment_method, captured=False, now=now)
            else:
                pi.status = "succeeded"
                pi.amount_capturable = 0
                pi.amount_received = pi.amount
                self._create_charge_from_pi(pi, pi.payment_method, captured=True, now=now)

    def _sync_pi_from_charge(self, charge: Charge) -> None:
        """Synchronise parent PaymentIntent after a legacy charge capture."""
        pi_id = charge.payment_intent
        if pi_id is None:
            return
        pi = self.config.payment_intents.get(pi_id)
        if pi is None:
            return
        uncaptured = charge.amount - charge.amount_captured
        pi.amount_capturable = max(0, uncaptured)
        pi.amount_received = charge.amount_captured
        if charge.captured and charge.amount_captured >= charge.amount:
            pi.status = "succeeded"
            pi.amount_capturable = 0

    # -----------------------------------------------------------------------
    # Customer Tools
    # -----------------------------------------------------------------------

    @tool
    def create_customer(
        self,
        name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        description: Optional[str] = None,
        address: Optional[dict] = None,
        shipping: Optional[dict] = None,
        payment_method: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Creates a new Customer object.

        Args:
            name: Full name or business name, max 256 characters.
            email: Email address, max 512 characters.
            phone: Phone number, max 20 characters.
            description: Arbitrary description, max 500 characters.
            address: Customer address object with fields line1, line2, city,
                     state, postal_code, country.
            shipping: Shipping information object with fields name, phone,
                      address.
            payment_method: PaymentMethod ID to attach to the new customer.
            metadata: Key-value metadata, up to 50 keys, each key/value max
                      500 characters.

        Returns:
            The created Customer object as a dict.
        """
        if name is not None and len(name) > 256:
            raise ValueError("400: name must be at most 256 characters.")
        if email is not None and len(email) > 512:
            raise ValueError("400: email must be at most 512 characters.")
        if phone is not None and len(phone) > 20:
            raise ValueError("400: phone must be at most 20 characters.")
        if description is not None and len(description) > 500:
            raise ValueError("400: description must be at most 500 characters.")

        metadata = self._apply_metadata(metadata)

        now = self._advance_time()
        cust_id = self._next_customer_id()
        invoice_prefix = f"{cust_id[4:]}"

        if payment_method is not None:
            pm = self._get_pm_or_error(payment_method)
            pm.customer = cust_id

        customer = Customer(
            id=cust_id,
            name=name,
            email=email,
            phone=phone,
            description=description,
            address=address,
            shipping=shipping,
            balance=0,
            currency=None,
            delinquent=False,
            created=now,
            metadata=metadata,
            invoice_prefix=invoice_prefix,
            tax_exempt="none",
        )
        self.config.customers[cust_id] = customer
        return customer.model_dump()

    @tool
    def get_customer(self, customer: str) -> dict:
        """Retrieves a Customer by ID.

        Args:
            customer: Customer ID (cus_ prefix).

        Returns:
            The Customer object as a dict.
        """
        c = self._get_customer_or_error(customer)
        return c.model_dump()

    @tool
    def update_customer(
        self,
        customer: str,
        name: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        description: Optional[str] = None,
        address: Optional[dict] = None,
        shipping: Optional[dict] = None,
        balance: Optional[int] = None,
        currency: Optional[str] = None,
        metadata: Optional[dict] = None,
        tax_exempt: Optional[str] = None,
    ) -> dict:
        """Updates an existing Customer's mutable fields.

        Args:
            customer: Customer ID to update.
            name: Full name or business name, max 256 chars.
            email: Email address, max 512 chars.
            phone: Phone number, max 20 chars.
            description: Arbitrary description, max 500 chars.
            address: Customer address object.
            shipping: Shipping information object.
            balance: Credit balance in smallest currency unit, >= 0.
            currency: Three-letter ISO 4217 lowercase currency code.
            metadata: Key-value metadata, up to 50 keys. Replaces existing.
            tax_exempt: Tax exemption status: 'none', 'exempt', or 'reverse'.

        Returns:
            The updated Customer object as a dict.
        """
        c = self._get_customer_or_error(customer)

        if name is not None:
            if len(name) > 256:
                raise ValueError("400: name must be at most 256 characters.")
            c.name = name
        if email is not None:
            if len(email) > 512:
                raise ValueError("400: email must be at most 512 characters.")
            c.email = email
        if phone is not None:
            if len(phone) > 20:
                raise ValueError("400: phone must be at most 20 characters.")
            c.phone = phone
        if description is not None:
            if len(description) > 500:
                raise ValueError("400: description must be at most 500 characters.")
            c.description = description
        if address is not None:
            c.address = address
        if shipping is not None:
            c.shipping = shipping
        if balance is not None:
            if balance < 0:
                raise ValueError("400: balance must be non-negative.")
            c.balance = balance
        if currency is not None:
            _validate_currency(currency)
            c.currency = currency
        if metadata is not None:
            _validate_metadata(metadata)
            c.metadata = dict(metadata)
        if tax_exempt is not None:
            if tax_exempt not in ("none", "exempt", "reverse"):
                raise ValueError(
                    "400: tax_exempt must be 'none', 'exempt', or 'reverse'."
                )
            c.tax_exempt = tax_exempt

        return c.model_dump()

    @tool
    def list_customers(
        self,
        limit: int = 10,
        email: Optional[str] = None,
        starting_after: Optional[str] = None,
    ) -> dict:
        """Lists all customers sorted by creation date (newest first).

        Args:
            limit: Maximum number of customers to return (1-100).
            email: Exact email filter for customers.
            starting_after: Customer ID to start after (for pagination).

        Returns:
            Dict with 'object', 'data' (list of Customer dicts), and
            'has_more' boolean.
        """
        if limit < 1 or limit > 100:
            raise ValueError("400: limit must be between 1 and 100.")

        sorted_list = sorted(
            self.config.customers.values(),
            key=lambda c: c.created,
            reverse=True,
        )
        if email is not None:
            sorted_list = [c for c in sorted_list if c.email == email]

        if starting_after is not None:
            found = False
            filtered = []
            for c in sorted_list:
                if not found and c.id == starting_after:
                    found = True
                    continue
                if found:
                    filtered.append(c)
            sorted_list = filtered

        has_more = len(sorted_list) > limit
        data = [c.model_dump() for c in sorted_list[:limit]]
        return {"object": "list", "data": data, "has_more": has_more}

    @tool
    def delete_customer(self, customer: str) -> dict:
        """Permanently deletes a customer.

        Args:
            customer: Customer ID to delete.

        Returns:
            Dict with id, object, and deleted: true.
        """
        self._get_customer_or_error(customer)
        del self.config.customers[customer]
        return {"id": customer, "object": "customer", "deleted": True}

    # -----------------------------------------------------------------------
    # PaymentIntent Tools
    # -----------------------------------------------------------------------

    @tool
    def create_payment_intent(
        self,
        amount: int,
        currency: str,
        customer: Optional[str] = None,
        description: Optional[str] = None,
        payment_method: Optional[str] = None,
        payment_method_types: Optional[list] = None,
        capture_method: str = "automatic",
        confirm: bool = False,
        receipt_email: Optional[str] = None,
        shipping: Optional[dict] = None,
        statement_descriptor: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Creates a new PaymentIntent.

        Args:
            amount: Amount in smallest currency unit. Minimum $0.50 USD
                    equivalent, max 8 digits.
            currency: Three-letter ISO 4217 lowercase currency code.
            customer: Customer ID to associate.
            description: Description, max 500 characters.
            payment_method: PaymentMethod ID to use.
            payment_method_types: List of allowed payment method type strings.
            capture_method: 'automatic' or 'manual'.
            confirm: If true, confirms the PaymentIntent immediately.
            receipt_email: Email for receipt, max 800 characters.
            shipping: Shipping information.
            statement_descriptor: Text on bank statement, max 22 characters.
            metadata: Key-value metadata.

        Returns:
            The created (and possibly confirmed) PaymentIntent object as a
            dict.
        """
        currency = currency.lower()
        _validate_currency(currency)
        _validate_amount(amount, currency)

        if payment_method_types is None:
            payment_method_types = ["card"]
        if capture_method not in ("automatic", "manual"):
            raise ValueError(
                "400: capture_method must be 'automatic' or 'manual'."
            )
        if description is not None and len(description) > 500:
            raise ValueError("400: description must be at most 500 characters.")
        if receipt_email is not None and len(receipt_email) > 800:
            raise ValueError(
                "400: receipt_email must be at most 800 characters."
            )
        if statement_descriptor is not None and len(statement_descriptor) > 22:
            raise ValueError(
                "400: statement_descriptor must be at most 22 characters."
            )
        if customer is not None:
            self._get_customer_or_error(customer)

        metadata = self._apply_metadata(metadata)

        now = self._advance_time()
        pi_id = self._next_pi_id()
        client_secret = f"{pi_id}_secret_{now}"

        pi = PaymentIntent(
            id=pi_id,
            amount=amount,
            amount_capturable=0,
            amount_received=0,
            currency=currency,
            status="requires_payment_method",
            capture_method=capture_method,
            confirmation_method="automatic",
            client_secret=client_secret,
            customer=customer,
            description=description,
            payment_method=payment_method,
            payment_method_types=payment_method_types,
            receipt_email=receipt_email,
            shipping=shipping,
            statement_descriptor=statement_descriptor,
            created=now,
            metadata=metadata,
        )
        self.config.confirmation_attempts_map[pi_id] = 0
        self.config.payment_intents[pi_id] = pi

        if confirm:
            self._confirm_pi_logic(pi, payment_method, None)

        return pi.model_dump()

    @tool
    def get_payment_intent(self, payment_intent: str) -> dict:
        """Retrieves a PaymentIntent by ID.

        Args:
            payment_intent: PaymentIntent ID (pi_ prefix).

        Returns:
            The PaymentIntent object as a dict.
        """
        pi = self._get_pi_or_error(payment_intent)
        return pi.model_dump()

    @tool
    def update_payment_intent(
        self,
        payment_intent: str,
        amount: Optional[int] = None,
        currency: Optional[str] = None,
        description: Optional[str] = None,
        metadata: Optional[dict] = None,
        receipt_email: Optional[str] = None,
        shipping: Optional[dict] = None,
        payment_method: Optional[str] = None,
        statement_descriptor: Optional[str] = None,
    ) -> dict:
        """Updates an existing PaymentIntent's mutable fields.

        Args:
            payment_intent: PaymentIntent ID to update.
            amount: Updated amount in smallest currency unit.
            currency: Updated currency code.
            description: Updated description, max 500 characters.
            metadata: Replacement key-value metadata.
            receipt_email: Updated receipt email, max 800 characters.
            shipping: Updated shipping information.
            payment_method: Updated PaymentMethod ID.
            statement_descriptor: Updated statement descriptor, max 22 chars.

        Returns:
            The updated PaymentIntent object as a dict.
        """
        pi = self._get_pi_or_error(payment_intent)

        if amount is not None:
            if pi.status not in ("requires_payment_method",):
                raise ValueError(
                    "400: PaymentIntent amount cannot be updated "
                    "after confirmation."
                )
            _validate_amount(
                amount, pi.currency if currency is None else currency
            )
            pi.amount = amount

        if currency is not None:
            currency = currency.lower()
            _validate_currency(currency)
            pi.currency = currency

        if description is not None:
            if len(description) > 500:
                raise ValueError(
                    "400: description must be at most 500 characters."
                )
            pi.description = description

        if metadata is not None:
            _validate_metadata(metadata)
            pi.metadata = dict(metadata)

        if receipt_email is not None:
            if len(receipt_email) > 800:
                raise ValueError(
                    "400: receipt_email must be at most 800 characters."
                )
            pi.receipt_email = receipt_email

        if shipping is not None:
            pi.shipping = shipping

        if payment_method is not None:
            self._get_pm_or_error(payment_method)
            pi.payment_method = payment_method

        if statement_descriptor is not None:
            if len(statement_descriptor) > 22:
                raise ValueError(
                    "400: statement_descriptor must be at most 22 characters."
                )
            pi.statement_descriptor = statement_descriptor

        return pi.model_dump()

    @tool
    def list_payment_intents(
        self,
        limit: int = 10,
        customer: Optional[str] = None,
        starting_after: Optional[str] = None,
    ) -> dict:
        """Lists PaymentIntents sorted by creation date (newest first).

        Args:
            limit: Maximum number to return (1-100).
            customer: Customer ID to filter by.
            starting_after: PaymentIntent ID to start after (for pagination).

        Returns:
            Dict with 'object', 'data' (list of PaymentIntent dicts), and
            'has_more'.
        """
        if limit < 1 or limit > 100:
            raise ValueError("400: limit must be between 1 and 100.")

        sorted_list = sorted(
            self.config.payment_intents.values(),
            key=lambda pi: pi.created,
            reverse=True,
        )
        if customer is not None:
            sorted_list = [pi for pi in sorted_list if pi.customer == customer]

        if starting_after is not None:
            found = False
            filtered = []
            for pi in sorted_list:
                if not found and pi.id == starting_after:
                    found = True
                    continue
                if found:
                    filtered.append(pi)
            sorted_list = filtered

        has_more = len(sorted_list) > limit
        data = [pi.model_dump() for pi in sorted_list[:limit]]
        return {"object": "list", "data": data, "has_more": has_more}

    @tool
    def confirm_payment_intent(
        self,
        payment_intent: str,
        payment_method: Optional[str] = None,
        return_url: Optional[str] = None,
    ) -> dict:
        """Confirms the PaymentIntent with a payment method.

        Args:
            payment_intent: PaymentIntent ID to confirm.
            payment_method: PaymentMethod ID to use for confirmation.
            return_url: URL to redirect back to after handling authentication.

        Returns:
            The PaymentIntent object with updated status.
        """
        pi = self._get_pi_or_error(payment_intent)
        self._confirm_pi_logic(pi, payment_method, return_url)
        return pi.model_dump()

    @tool
    def confirm_payment_after_3ds(self, payment_intent: str) -> dict:
        """Completes 3DS authentication for a PaymentIntent in requires_action.

        Args:
            payment_intent: PaymentIntent ID that completed 3DS auth.

        Returns:
            The PaymentIntent object with updated status.
        """
        pi = self._get_pi_or_error(payment_intent)

        if pi.status != "requires_action":
            raise ValueError(
                f"400: PaymentIntent must be in 'requires_action' status, "
                f"current status: '{pi.status}'."
            )
        if pi.next_action is None:
            raise ValueError(
                "400: PaymentIntent has no pending next_action."
            )

        pi.next_action = None
        now = self._advance_time()

        if pi.capture_method == "manual":
            pi.status = "requires_capture"
            pi.amount_capturable = pi.amount
            pi.amount_received = 0
            charge = self._create_charge_from_pi(
                pi, pi.payment_method, captured=False, now=now
            )
            self._maybe_create_dispute(pi, charge, now)
        else:
            pi.status = "succeeded"
            pi.amount_capturable = 0
            pi.amount_received = pi.amount
            charge = self._create_charge_from_pi(
                pi, pi.payment_method, captured=True, now=now
            )
            self._maybe_create_dispute(pi, charge, now)

        return pi.model_dump()

    @tool
    def capture_payment_intent(
        self,
        payment_intent: str,
        amount_to_capture: Optional[int] = None,
    ) -> dict:
        """Captures funds for a PaymentIntent with capture_method=manual.

        Args:
            payment_intent: PaymentIntent ID to capture.
            amount_to_capture: Amount to capture. Defaults to full
                               amount_capturable.

        Returns:
            The PaymentIntent object with updated status.
        """
        pi = self._get_pi_or_error(payment_intent)

        if pi.status != "requires_capture":
            raise ValueError(
                f"400: PaymentIntent must be in 'requires_capture' status "
                f"to capture, current status: '{pi.status}'."
            )

        capture_amount = (
            amount_to_capture
            if amount_to_capture is not None
            else pi.amount_capturable
        )

        if capture_amount <= 0:
            raise ValueError("400: amount_to_capture must be positive.")
        if capture_amount > pi.amount_capturable:
            raise ValueError(
                "400: amount_to_capture exceeds the available "
                "capturable amount."
            )

        now = self._advance_time()

        charge_id = pi.latest_charge
        if charge_id and charge_id in self.config.charges:
            charge = self.config.charges[charge_id]
            charge.amount_captured += capture_amount
            if charge.amount_captured >= pi.amount:
                charge.captured = True
                charge.status = "succeeded"
                charge.paid = True

        pi.amount_capturable -= capture_amount
        pi.amount_received += capture_amount

        if pi.amount_capturable <= 0:
            pi.status = "succeeded"
            pi.amount_capturable = 0

        return pi.model_dump()

    @tool
    def cancel_payment_intent(
        self,
        payment_intent: str,
        cancellation_reason: Optional[str] = None,
    ) -> dict:
        """Cancels a PaymentIntent.

        Args:
            payment_intent: PaymentIntent ID to cancel.
            cancellation_reason: Reason: 'duplicate', 'fraudulent',
                'requested_by_customer', or 'abandoned'.

        Returns:
            The PaymentIntent object with status 'canceled'.
        """
        pi = self._get_pi_or_error(payment_intent)

        if pi.status not in CANCELABLE_STATUSES:
            raise ValueError(
                f"400: PaymentIntent in status '{pi.status}' cannot be "
                "canceled."
            )

        if cancellation_reason is not None:
            valid_reasons = {
                "duplicate", "fraudulent", "requested_by_customer",
                "abandoned",
            }
            if cancellation_reason not in valid_reasons:
                raise ValueError(
                    f"400: Invalid cancellation_reason "
                    f"'{cancellation_reason}'."
                )

        now = self._advance_time()
        pi.status = "canceled"
        pi.canceled_at = now
        pi.cancellation_reason = cancellation_reason

        if pi.amount_capturable > 0:
            charge_id = pi.latest_charge
            if charge_id and charge_id in self.config.charges:
                charge = self.config.charges[charge_id]
                refund_amount = pi.amount_capturable
                re_id = self._next_re_id()
                refund = Refund(
                    id=re_id,
                    amount=refund_amount,
                    currency=pi.currency,
                    charge=charge_id,
                    payment_intent=pi.id,
                    status="succeeded",
                    reason="requested_by_customer",
                    created=now,
                )
                self.config.refunds[re_id] = refund
                charge.amount_refunded += refund_amount
                if charge.amount_refunded >= charge.amount:
                    charge.refunded = True
                pi.amount_capturable = 0

        return pi.model_dump()

    # -----------------------------------------------------------------------
    # Charge Tools
    # -----------------------------------------------------------------------

    @tool
    def get_charge(self, charge: str) -> dict:
        """Retrieves a Charge by ID.

        Args:
            charge: Charge ID (ch_ prefix).

        Returns:
            The Charge object as a dict.
        """
        ch = self._get_charge_or_error(charge)
        return ch.model_dump()

    @tool
    def list_charges(
        self,
        limit: int = 10,
        customer: Optional[str] = None,
        payment_intent: Optional[str] = None,
        starting_after: Optional[str] = None,
    ) -> dict:
        """Lists charges sorted by creation date (newest first).

        Args:
            limit: Maximum number to return (1-100).
            customer: Customer ID to filter by.
            payment_intent: PaymentIntent ID to filter by.
            starting_after: Charge ID to start after (for pagination).

        Returns:
            Dict with 'object', 'data' (list of Charge dicts), and 'has_more'.
        """
        if limit < 1 or limit > 100:
            raise ValueError("400: limit must be between 1 and 100.")

        sorted_list = sorted(
            self.config.charges.values(),
            key=lambda ch: ch.created,
            reverse=True,
        )
        if customer is not None:
            sorted_list = [
                ch for ch in sorted_list if ch.customer == customer
            ]
        if payment_intent is not None:
            sorted_list = [
                ch for ch in sorted_list
                if ch.payment_intent == payment_intent
            ]

        if starting_after is not None:
            found = False
            filtered = []
            for ch in sorted_list:
                if not found and ch.id == starting_after:
                    found = True
                    continue
                if found:
                    filtered.append(ch)
            sorted_list = filtered

        has_more = len(sorted_list) > limit
        data = [ch.model_dump() for ch in sorted_list[:limit]]
        return {"object": "list", "data": data, "has_more": has_more}

    @tool
    def capture_charge(
        self,
        charge: str,
        amount: Optional[int] = None,
    ) -> dict:
        """(Legacy) Captures an uncaptured charge.

        Also synchronises the parent PaymentIntent's state.

        Args:
            charge: Charge ID to capture.
            amount: Amount to capture in smallest currency unit.

        Returns:
            The updated Charge object as a dict.
        """
        ch = self._get_charge_or_error(charge)

        if ch.captured and ch.amount_captured >= ch.amount:
            raise ValueError(
                "400: Charge has already been fully captured."
            )

        capture_amt = (
            amount if amount is not None else (ch.amount - ch.amount_captured)
        )
        if capture_amt <= 0:
            raise ValueError("400: Capture amount must be positive.")
        if ch.amount_captured + capture_amt > ch.amount:
            raise ValueError(
                "400: Capture amount exceeds remaining uncaptured amount."
            )

        ch.amount_captured += capture_amt
        if ch.amount_captured >= ch.amount:
            ch.captured = True
            ch.status = "succeeded"
            ch.paid = True

        self._sync_pi_from_charge(ch)

        return ch.model_dump()

    # -----------------------------------------------------------------------
    # Refund Tools
    # -----------------------------------------------------------------------

    @tool
    def create_refund(
        self,
        charge: Optional[str] = None,
        payment_intent: Optional[str] = None,
        amount: Optional[int] = None,
        reason: Optional[str] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Refunds a charge (partially or fully).

        Args:
            charge: Charge ID to refund. Mutually exclusive with
                    payment_intent.
            payment_intent: PaymentIntent ID to refund.
            amount: Amount to refund. If omitted, full remaining balance.
            reason: Reason: 'duplicate', 'fraudulent',
                    'requested_by_customer'.
            metadata: Key-value metadata.

        Returns:
            The created Refund object as a dict.
        """
        if charge is None and payment_intent is None:
            raise ValueError(
                "400: Either 'charge' or 'payment_intent' must be specified."
            )
        if charge is not None and payment_intent is not None:
            raise ValueError(
                "400: 'charge' and 'payment_intent' are mutually exclusive."
            )

        if reason is not None and reason not in (
            "duplicate", "fraudulent", "requested_by_customer"
        ):
            raise ValueError(
                "400: reason must be 'duplicate', 'fraudulent', or "
                "'requested_by_customer'."
            )

        metadata = self._apply_metadata(metadata)

        target_charge_id = charge
        target_pi_id = payment_intent
        if payment_intent is not None:
            pi = self._get_pi_or_error(payment_intent)
            target_charge_id = pi.latest_charge
            if (
                target_charge_id is None
                or target_charge_id not in self.config.charges
            ):
                raise ValueError(
                    "400: PaymentIntent has no charge to refund."
                )

        ch = self._get_charge_or_error(target_charge_id)

        if ch.refunded:
            raise ValueError(
                "400: Charge has already been fully refunded."
            )

        remaining = ch.amount - ch.amount_refunded
        refund_amount = amount if amount is not None else remaining

        if refund_amount <= 0:
            raise ValueError("400: Refund amount must be positive.")
        if refund_amount > remaining:
            raise ValueError(
                "400: Refund amount exceeds remaining unrefunded balance "
                f"of {remaining}."
            )

        now = self._advance_time()
        re_id = self._next_re_id()

        refund = Refund(
            id=re_id,
            amount=refund_amount,
            currency=ch.currency,
            charge=target_charge_id,
            payment_intent=target_pi_id,
            status="succeeded",
            reason=reason,
            created=now,
            metadata=metadata,
        )
        self.config.refunds[re_id] = refund

        ch.amount_refunded += refund_amount
        if ch.amount_refunded >= ch.amount:
            ch.refunded = True

        return refund.model_dump()

    @tool
    def get_refund(self, refund: str) -> dict:
        """Retrieves a Refund by ID.

        Args:
            refund: Refund ID (re_ prefix).

        Returns:
            The Refund object as a dict.
        """
        r = self._get_refund_or_error(refund)
        return r.model_dump()

    @tool
    def list_refunds(
        self,
        limit: int = 10,
        charge: Optional[str] = None,
        starting_after: Optional[str] = None,
    ) -> dict:
        """Lists refunds sorted by creation date (newest first).

        Args:
            limit: Maximum number to return (1-100).
            charge: Charge ID to filter by.
            starting_after: Refund ID to start after (for pagination).

        Returns:
            Dict with 'object', 'data' (list of Refund dicts), and 'has_more'.
        """
        if limit < 1 or limit > 100:
            raise ValueError("400: limit must be between 1 and 100.")

        sorted_list = sorted(
            self.config.refunds.values(),
            key=lambda r: r.created,
            reverse=True,
        )
        if charge is not None:
            sorted_list = [
                r for r in sorted_list if r.charge == charge
            ]

        if starting_after is not None:
            found = False
            filtered = []
            for r in sorted_list:
                if not found and r.id == starting_after:
                    found = True
                    continue
                if found:
                    filtered.append(r)
            sorted_list = filtered

        has_more = len(sorted_list) > limit
        data = [r.model_dump() for r in sorted_list[:limit]]
        return {"object": "list", "data": data, "has_more": has_more}

    # -----------------------------------------------------------------------
    # Dispute Tools
    # -----------------------------------------------------------------------

    @tool
    def create_dispute(
        self,
        charge: str,
        reason: str = "fraudulent",
        metadata: Optional[dict] = None,
    ) -> dict:
        """Creates a new Dispute on a charge (simulates a cardholder dispute).

        Args:
            charge: Charge ID to dispute.
            reason: Reason for the dispute — one of the dispute reason enum.
            metadata: Key-value metadata.

        Returns:
            The created Dispute object as a dict.
        """
        ch = self._get_charge_or_error(charge)

        if reason not in DISPUTE_REASONS:
            raise ValueError(
                f"400: Invalid dispute reason '{reason}'. Must be one of: "
                f"{', '.join(sorted(DISPUTE_REASONS))}."
            )

        metadata = self._apply_metadata(metadata)
        now = self._advance_time()
        du_id = self._next_du_id()

        dispute = Dispute(
            id=du_id,
            amount=ch.amount,
            currency=ch.currency,
            charge=charge,
            payment_intent=ch.payment_intent,
            status="needs_response",
            reason=reason,
            evidence={},
            evidence_details={
                "due_by": now + 7 * 86400,
                "has_evidence": False,
                "past_due": False,
                "submission_count": 0,
            },
            is_charge_refundable=True,
            created=now,
            metadata=metadata,
        )
        self.config.disputes[du_id] = dispute
        ch.disputed = True
        return dispute.model_dump()

    @tool
    def get_dispute(self, dispute: str) -> dict:
        """Retrieves a Dispute by ID.

        Args:
            dispute: Dispute ID (du_ prefix).

        Returns:
            The Dispute object as a dict.
        """
        d = self._get_dispute_or_error(dispute)
        return d.model_dump()

    @tool
    def update_dispute(
        self,
        dispute: str,
        evidence: Optional[dict] = None,
        metadata: Optional[dict] = None,
        submit: bool = True,
    ) -> dict:
        """Updates a dispute with evidence and optionally submits it.

        Args:
            dispute: Dispute ID to update.
            evidence: Evidence object with fields for contesting the dispute.
            metadata: Key-value metadata.
            submit: If true, submits the evidence for bank review.
                    Defaults to true.

        Returns:
            The updated Dispute object as a dict.
        """
        d = self._get_dispute_or_error(dispute)

        if evidence is not None:
            for key, value in evidence.items():
                d.evidence[key] = value

        if metadata is not None:
            _validate_metadata(metadata)
            d.metadata = dict(metadata)

        if submit:
            d.status = "under_review"
            d.evidence_details["has_evidence"] = True
            d.evidence_details["submission_count"] += 1
            d.evidence_details["past_due"] = False

        return d.model_dump()

    @tool
    def list_disputes(
        self,
        limit: int = 10,
        charge: Optional[str] = None,
        payment_intent: Optional[str] = None,
        starting_after: Optional[str] = None,
    ) -> dict:
        """Lists disputes sorted by creation date (newest first).

        Args:
            limit: Maximum number to return (1-100).
            charge: Charge ID to filter by.
            payment_intent: PaymentIntent ID to filter by.
            starting_after: Dispute ID to start after (for pagination).

        Returns:
            Dict with 'object', 'data' (list of Dispute dicts), and
            'has_more'.
        """
        if limit < 1 or limit > 100:
            raise ValueError("400: limit must be between 1 and 100.")

        sorted_list = sorted(
            self.config.disputes.values(),
            key=lambda d: d.created,
            reverse=True,
        )
        if charge is not None:
            sorted_list = [
                d for d in sorted_list if d.charge == charge
            ]
        if payment_intent is not None:
            sorted_list = [
                d for d in sorted_list
                if d.payment_intent == payment_intent
            ]

        if starting_after is not None:
            found = False
            filtered = []
            for d in sorted_list:
                if not found and d.id == starting_after:
                    found = True
                    continue
                if found:
                    filtered.append(d)
            sorted_list = filtered

        has_more = len(sorted_list) > limit
        data = [d.model_dump() for d in sorted_list[:limit]]
        return {"object": "list", "data": data, "has_more": has_more}

    @tool
    def close_dispute(self, dispute: str) -> dict:
        """Closes a dispute without submitting evidence (accepting the loss).

        Args:
            dispute: Dispute ID to close.

        Returns:
            The Dispute object with status 'lost'.
        """
        d = self._get_dispute_or_error(dispute)
        d.status = "lost"
        return d.model_dump()

    # -----------------------------------------------------------------------
    # PaymentMethod Tools
    # -----------------------------------------------------------------------

    @tool
    def create_payment_method(
        self,
        type: str,
        card: Optional[dict] = None,
        billing_details: Optional[dict] = None,
        metadata: Optional[dict] = None,
    ) -> dict:
        """Creates a PaymentMethod.

        Args:
            type: Payment method type: 'card', 'us_bank_account', or 'link'.
            card: Card details object when type='card'.
            billing_details: Billing information object.
            metadata: Key-value metadata.

        Returns:
            The created PaymentMethod object as a dict.
        """
        if type not in ("card", "us_bank_account", "link"):
            raise ValueError(
                "400: type must be 'card', 'us_bank_account', or 'link'."
            )

        metadata = self._apply_metadata(metadata)
        now = self._advance_time()
        pm_id = self._next_pm_id()

        card_details = None
        bank_details = None

        if type == "card":
            if card is None or "number" not in card:
                raise ValueError(
                    "400: card details with 'number' are required "
                    "for type 'card'."
                )
            card_details = _build_card_details(card["number"])
        elif type == "us_bank_account":
            bank_details = {
                "bank_name": (
                    card.get("bank_name", "Test Bank") if card else "Test Bank"
                ),
                "last4": (
                    card["number"][-4:]
                    if card and "number" in card
                    else "0000"
                ),
                "routing_number": (
                    card.get("routing_number", "110000000")
                    if card
                    else "110000000"
                ),
                "account_type": (
                    card.get("account_type", "checking")
                    if card
                    else "checking"
                ),
            }

        pm = PaymentMethod(
            id=pm_id,
            type=type,
            customer=None,
            billing_details=billing_details or {},
            card=card_details,
            us_bank_account=bank_details,
            created=now,
            metadata=metadata,
            livemode=False,
        )
        self.config.payment_methods[pm_id] = pm
        return pm.model_dump()

    @tool
    def get_payment_method(self, payment_method: str) -> dict:
        """Retrieves a PaymentMethod by ID.

        Args:
            payment_method: PaymentMethod ID (pm_ prefix).

        Returns:
            The PaymentMethod object as a dict.
        """
        pm = self._get_pm_or_error(payment_method)
        return pm.model_dump()

    @tool
    def attach_payment_method_to_customer(
        self,
        payment_method: str,
        customer: str,
    ) -> dict:
        """Attaches a PaymentMethod to a Customer.

        Args:
            payment_method: PaymentMethod ID to attach.
            customer: Customer ID to attach the payment method to.

        Returns:
            The PaymentMethod with updated customer field.
        """
        pm = self._get_pm_or_error(payment_method)
        self._get_customer_or_error(customer)

        if pm.customer is not None and pm.customer != customer:
            raise ValueError(
                "400: PaymentMethod is already attached to a "
                "different customer."
            )

        pm.customer = customer
        return pm.model_dump()

    @tool
    def detach_payment_method_from_customer(
        self,
        payment_method: str,
    ) -> dict:
        """Detaches a PaymentMethod from a Customer.

        Args:
            payment_method: PaymentMethod ID to detach.

        Returns:
            The PaymentMethod with customer set to null.
        """
        pm = self._get_pm_or_error(payment_method)

        if pm.customer is None:
            raise ValueError(
                "400: PaymentMethod is not attached to any customer."
            )

        pm.customer = None
        return pm.model_dump()

    @tool
    def list_payment_methods(
        self,
        customer: str,
        type: str,
        limit: int = 10,
        starting_after: Optional[str] = None,
    ) -> dict:
        """Lists PaymentMethods for a customer filtered by type.

        Args:
            customer: Customer ID to list payment methods for.
            type: Type of payment methods to list (e.g., 'card').
            limit: Maximum number to return (1-100).
            starting_after: PaymentMethod ID to start after (for pagination).

        Returns:
            Dict with 'object', 'data' (list of PaymentMethod dicts), and
            'has_more'.
        """
        if limit < 1 or limit > 100:
            raise ValueError("400: limit must be between 1 and 100.")

        self._get_customer_or_error(customer)

        matching = [
            pm
            for pm in self.config.payment_methods.values()
            if pm.customer == customer and pm.type == type
        ]
        matching.sort(key=lambda pm: pm.created, reverse=True)

        if starting_after is not None:
            found = False
            filtered = []
            for pm in matching:
                if not found and pm.id == starting_after:
                    found = True
                    continue
                if found:
                    filtered.append(pm)
            matching = filtered

        has_more = len(matching) > limit
        data = [pm.model_dump() for pm in matching[:limit]]
        return {"object": "list", "data": data, "has_more": has_more}


TOOL_CLASS = StripePayments
